"""Invariants métier de Y-Transit (README §20, §22, §30)."""
import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ytransit.db import Session
from ytransit.models import (Commune, Courier, Delivery, DeliveryOffer, DeliverySegment, PackageSubscription,
                             QuotaMovement, WebhookDelivery)
from ytransit.services import (compensation, couriers, deliveries, dispatch, geo, partners, payments, quality,
                               quotas, rules)
from ytransit.utils import DomainError, utcnow

from .conftest import auth, delivery_body


def create(client, w, ref="CMD-1", headers=None, **extra):
    h = auth(w) | (headers or {})
    return client.post("/api/v1/deliveries", json=delivery_body(ref, **extra), headers=h)


def dispatch_now(d_id):
    d = Session.get(Delivery, d_id)
    d.next_dispatch_at = utcnow() - timedelta(seconds=1)
    Session.commit()
    dispatch.process_queue()
    return Session.scalar(select(DeliveryOffer).where(DeliveryOffer.delivery_id == d_id,
                                                      DeliveryOffer.status.in_(("created", "presented"))))


# ------------------------------------------------------------------ API partenaire
def test_api_requires_auth_and_isolates_partners(client, world):
    assert client.get("/api/v1/deliveries").status_code == 401
    r = create(client, world)
    assert r.status_code == 201 and r.json["success"] and r.json["data"]["status"] == "searching_courier"
    d_id = r.json["data"]["id"]
    other, key = partners.create(world["owner"], "Autre", "", list(partners.PERMISSIONS))
    Session.commit()
    r2 = client.get(f"/api/v1/deliveries/{d_id}", headers={"Authorization": f"Bearer {key}"})
    assert r2.status_code == 404 and r2.json["success"] is False and r2.json["request_id"]


def test_idempotency_key(client, world):
    h = {"Idempotency-Key": "abc-1"}
    a = create(client, world, headers=h)
    b = create(client, world, headers=h)
    assert a.status_code == 201 and b.status_code == 200 and a.json["data"]["id"] == b.json["data"]["id"]
    c = client.post("/api/v1/deliveries", json=delivery_body("CMD-2"), headers=auth(world) | h)
    assert c.status_code == 409
    assert Session.scalar(select(func.count()).select_from(Delivery)) == 1


def test_permissions_enforced(client, world):
    p, key = partners.create(world["owner"], "Lecture", "", ["deliveries:read"])
    Session.commit()
    r = client.post("/api/v1/deliveries", json=delivery_body("X"), headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403


def test_platform_token_creates_partner(client, world):
    assert client.post("/api/v1/partners", json={"name": "Y-Shops"}).status_code == 401
    r = client.post("/api/v1/partners", json={"name": "Y-Shops"}, headers={"Authorization": "Bearer " + "p" * 40})
    assert r.status_code == 201 and r.json["data"]["api_key"].startswith(r.json["data"]["client_id"])


# ------------------------------------------------------------------ distribution et cycle de vie complet
def test_full_delivery_flow(client, world):
    from .conftest import login
    wh = client.post("/api/v1/webhooks", json={"url": "http://partner.test/hook"}, headers=auth(world))
    assert wh.status_code == 201
    r = create(client, world, cod_amount=None)
    d_id = r.json["data"]["id"]
    pickup_code, delivery_code = r.json["data"]["pickup_code"], r.json["data"]["delivery_code"]
    offer = dispatch_now(d_id)
    assert offer and offer.status == "created"
    courier = Session.get(Courier, offer.courier_id)
    assert courier.status == "OFFER_PENDING"
    before = quotas.summary(courier)["monthly_remaining"]
    # présentation (le navigateur du coursier interroge l'offre courante)
    login(client, courier.user.email)
    j = client.get("/coursier/offre/courante").get_json()
    assert j["offer"]["id"] == offer.id and j["offer"]["seconds_left"] > 0
    Session.expire_all()
    assert quotas.summary(courier)["monthly_remaining"] == before - 1
    client.get("/coursier/offre/courante")  # seconde présentation : pas de double consommation
    Session.expire_all()
    assert quotas.summary(courier)["monthly_remaining"] == before - 1
    assert client.post(f"/coursier/offre/{offer.id}/accepter").status_code == 302
    seg = Session.scalar(select(DeliverySegment).where(DeliverySegment.delivery_id == d_id))
    assert seg.courier_id == courier.id and Session.get(Delivery, d_id).status == "ASSIGNED"
    client.post(f"/coursier/course/{seg.id}/arrivee-retrait")
    bad = client.post(f"/coursier/course/{seg.id}/prise-en-charge", data={"code": "000000x"})
    assert bad.status_code == 302 and Session.get(Delivery, d_id).status == "PICKUP_PENDING"
    client.post(f"/coursier/course/{seg.id}/prise-en-charge", data={"code": pickup_code})
    client.post(f"/coursier/course/{seg.id}/arrivee")
    client.post(f"/coursier/course/{seg.id}/livrer", data={"code": delivery_code})
    Session.expire_all()
    d = Session.get(Delivery, d_id)
    assert d.status == "DELIVERED" and courier.status == "AVAILABLE"
    events = [e.new_status for e in deliveries.history(d)]
    assert events[:3] == ["CREATED", "VALIDATED", "PENDING_DISPATCH"] and events[-1] == "DELIVERED"
    types = set(Session.scalars(select(WebhookDelivery.event_type)))
    assert {"delivery.assigned", "delivery.picked_up", "delivery.completed"} <= types
    # partenaire : statut, historique, profil public
    st = client.get(f"/api/v1/deliveries/{d_id}/status", headers=auth(world)).json["data"]
    assert st["status"] == "delivered"
    prof = client.get(f"/api/v1/deliveries/{d_id}/courier", headers=auth(world)).json["data"]
    assert "email" not in json.dumps(prof) and prof["verified"]
    # évaluation unique
    assert client.post(f"/api/v1/deliveries/{d_id}/rating", json={"score": 5}, headers=auth(world)).status_code == 201
    assert client.post(f"/api/v1/deliveries/{d_id}/rating", json={"score": 4}, headers=auth(world)).status_code == 409
    # comptabilité : la livraison est facturée au partenaire
    from ytransit.services import accounting_client
    dash = accounting_client.call("dashboard", {}, world["owner"])
    assert float(dash["delivery_revenue"]) == float(d.fee) > 0


def test_one_pending_offer_per_courier_db_invariant(client, world):
    r1, r2 = create(client, world, "A"), create(client, world, "B")
    offer = dispatch_now(r1.json["data"]["id"])
    seg2 = Session.scalar(select(DeliverySegment).where(DeliverySegment.delivery_id == r2.json["data"]["id"]))
    with pytest.raises(IntegrityError):
        with Session.begin_nested():
            Session.add(DeliveryOffer(delivery_id=seg2.delivery_id, segment_id=seg2.id, courier_id=offer.courier_id,
                                      present_deadline=utcnow()))
            Session.flush()
    o2 = dispatch_now(r2.json["data"]["id"])
    assert o2.courier_id != offer.courier_id


def test_unpresented_offer_expires_without_quota_and_redispatches(client, world):
    r = create(client, world)
    offer = dispatch_now(r.json["data"]["id"])
    courier = Session.get(Courier, offer.courier_id)
    before = quotas.summary(courier)["monthly_remaining"]
    offer.present_deadline = utcnow() - timedelta(seconds=1)
    Session.commit()
    assert dispatch.expire_offers() == 1
    Session.commit()
    Session.expire_all()
    assert offer.status == "expired" and offer.expiry_cause == "not_presented" and not offer.quota_consumed
    assert quotas.summary(courier)["monthly_remaining"] == before and courier.status == "AVAILABLE"
    o2 = dispatch_now(r.json["data"]["id"])
    assert o2 and o2.courier_id != courier.id  # le coursier déjà sollicité n'est pas resollicité


def test_reject_redispatches_and_keeps_consumption(client, world):
    from .conftest import login
    r = create(client, world)
    offer = dispatch_now(r.json["data"]["id"])
    courier = Session.get(Courier, offer.courier_id)
    login(client, courier.user.email)
    client.get("/coursier/offre/courante")
    client.post(f"/coursier/offre/{offer.id}/refuser", data={"reason": "Trop loin"})
    Session.expire_all()
    assert offer.status == "rejected" and offer.quota_consumed
    assert Session.scalar(select(func.count()).select_from(QuotaMovement).where(
        QuotaMovement.reference == f"offer:{offer.id}")) == 1
    o2 = dispatch_now(r.json["data"]["id"])
    assert o2.courier_id != courier.id


def test_no_candidate_queues_then_escalates(client, world):
    for c in Session.scalars(select(Courier)):
        c.status = "UNAVAILABLE"
    Session.commit()
    r = create(client, world)
    d_id = r.json["data"]["id"]
    data = rules.current()
    for _ in range(int(data["dispatch"]["escalate_after_attempts"])):
        assert dispatch_now(d_id) is None
    d = Session.get(Delivery, d_id)
    assert d.status == "PENDING_DISPATCH" and d.escalated_at and d.queue_reason
    assert dispatch.explain(d_id)[-1].result["queued"]


def test_partner_cancel_before_pickup_releases_courier(client, world):
    r = create(client, world)
    offer = dispatch_now(r.json["data"]["id"])
    resp = client.post(f"/api/v1/deliveries/{r.json['data']['id']}/cancel", json={"reason": "Client absent"},
                       headers=auth(world))
    assert resp.status_code == 200 and resp.json["data"]["status"] == "cancelled"
    Session.expire_all()
    assert offer.status == "cancelled" and Session.get(Courier, offer.courier_id).status == "AVAILABLE"


def test_relay_segmentation_for_long_distance(client, world):
    r = create(client, world, "LONG", dropoff="THS-NRD")
    d = Session.get(Delivery, r.json["data"]["id"])
    assert d.delivery_type == "regional" and len(d.segments) == 2
    assert d.segments[0].status == "pending_dispatch" and d.segments[1].status == "waiting"


def test_out_of_network_address_fails_validation(client, world):
    r = create(client, world, "OUT", dropoff="XXX-NOPE")
    assert r.json["data"]["status"] == "delivery_failed"


# ------------------------------------------------------------------ quotas, packages, paiements
def _courier(world):
    return Session.scalar(select(Courier).where(Courier.commune_id == world["plt"].id).order_by(Courier.number))


def test_paid_subscription_requires_confirmation_by_other_person(client, world):
    c = _courier(world)
    c.integration_until = quotas.local_today()
    pay = payments.record_cash(world["compta"], c.id, "subscription", "p5000", "5000")
    Session.commit()
    with pytest.raises(DomainError):
        payments.confirm_manual(world["compta"], pay.id)
    Session.rollback()
    payments.confirm_manual(world["compta2"], pay.id, "Reçu en caisse")
    Session.commit()
    sub = quotas.active_subscription(c.id)
    assert sub.package_code == "p5000" and sub.rules_version == 1
    s = quotas.summary(c)
    assert s["quota"] == 60 and s["monthly_remaining"] == 60
    old = Session.scalar(select(PackageSubscription).where(PackageSubscription.courier_id == c.id,
                                                           PackageSubscription.package_code == "classic"))
    assert old.status == "replaced"


def test_higher_package_requires_upgrade_authorization(world):
    c = _courier(world)
    with pytest.raises(DomainError):
        payments.subscribe(c, "p10000", "wave")


def test_wave_webhook_signature(client, world):
    c = _courier(world)
    c.integration_until = quotas.local_today()
    sub, pay = payments.subscribe(c, "p5000", "wave")
    Session.commit()
    body = json.dumps({"payment_reference": pay.reference, "status": "succeeded", "amount": "5000",
                       "transaction_id": "WV-1"}).encode()
    bad = client.post("/api/v1/payments/wave/webhook", data=body, headers={"X-Signature": "nope",
                                                                           "Content-Type": "application/json"})
    assert bad.status_code == 400
    sig = hmac.new(b"w" * 40, body, hashlib.sha256).hexdigest()
    ok = client.post("/api/v1/payments/wave/webhook", data=body, headers={"X-Signature": sig,
                                                                          "Content-Type": "application/json"})
    assert ok.status_code == 200 and ok.json["data"]["status"] == "confirmed"
    again = client.post("/api/v1/payments/wave/webhook", data=body, headers={"X-Signature": sig,
                                                                             "Content-Type": "application/json"})
    assert again.status_code == 200
    Session.expire_all()
    assert Session.scalar(select(func.count()).select_from(QuotaMovement).where(
        QuotaMovement.subscription_id == sub.id, QuotaMovement.movement_type == "grant")) == 1


def test_direct_offers_require_activation_and_max_package(world):
    c = _courier(world)
    assert len(payments.direct_offers_eligibility(c)) >= 2
    data = rules.current()
    data["direct_offers"]["products"] = [{"code": "do10", "name": "10 offres", "quantity": 10, "price": 3000}]
    rules.publish(world["owner"], data, "Activation d'un produit Direct Offers")
    with pytest.raises(DomainError):
        payments.buy_direct_offers(c, "do10", "wave")


def test_rules_are_versioned_and_validated(world):
    data = rules.current()
    data["packages"][0]["compensation_cap"] = 3
    with pytest.raises(DomainError):
        rules.publish(world["owner"], data, "Classic compensé ?")
    with pytest.raises(DomainError):
        rules.publish(world["ops"], rules.current(), "Pas admin")
    data = rules.current()
    data["offers"]["response_seconds"] = 120
    rv = rules.publish(world["owner"], data, "Délai de réponse allongé")
    assert rv.version == 2 and rules.current()["offers"]["response_seconds"] == 120
    assert rules.by_version(1)["offers"]["response_seconds"] == 90


# ------------------------------------------------------------------ compensations
def _ended_paid_sub(c, quota=60, cap=5):
    start, end = quotas.cycle_bounds(quotas.local_today() - timedelta(days=40))
    sub = PackageSubscription(courier_id=c.id, package_code="p5000", rules_version=1, price=5000, monthly_quota=quota,
                              compensation_cap=cap, period_start=start, period_end=end, status="ended",
                              activated_at=quotas.utc_bounds(start, end)[0])
    Session.add(sub)
    Session.flush()
    return sub


def test_compensation_formula_and_blocks(world):
    c = _courier(world)
    sub = _ended_paid_sub(c)
    assert compensation.evaluate_ended() == 1
    sim = compensation.simulations(c.id)[0]
    assert sim.calculated_compensation == 5 and sim.case == "B"  # déficit de demande, plafonné à 5
    assert compensation.replay(sim.id)["identical"]
    # libération par bloc seulement quand le quota mensuel est épuisé
    assert compensation.release_blocks() == 0
    cur = quotas.ensure_classic(c)
    quotas._add(QuotaMovement, courier_id=c.id, subscription_id=cur.id, movement_type="adjust",
                quantity=-quotas.monthly_balance(cur), reference="test-drain")
    assert compensation.release_blocks() == 1
    assert quotas.compensation_available(c.id) == 5
    assert sub.compensation_evaluated


def test_classic_never_compensated(world):
    c = _courier(world)
    _ended_paid_sub(c, quota=25, cap=0)
    assert compensation.evaluate_ended() == 0


# ------------------------------------------------------------------ régulation, territoire, sanctions
def test_density_increase_rounding(world):
    c = world["plt"]
    c.density_limit = 8
    change = geo.apply_density_increase(c, world["owner"].id, "Saturation", {})
    assert change.new_limit == 9  # 8 × 1,05 = 8,4 → arrondi supérieur
    c.density_limit = 100
    assert geo.apply_density_increase(c, world["owner"].id, "Saturation", {}).new_limit == 105


def test_territorial_scope(client, world):
    from .conftest import login
    other = Session.scalar(select(Courier).where(Courier.commune_id != world["plt"].id))
    mine = _courier(world)
    login(client, "terr@test.local")
    assert client.get(f"/gestion/coursiers/{mine.id}").status_code == 200
    assert client.get(f"/gestion/coursiers/{other.id}").status_code in (403, 404)


def test_sanction_blocks_offers_and_contest(world):
    c = _courier(world)
    s = quality.sanction(world["ops"], c.id, "offer_suspension", "serious", "Retards répétés constatés", days=3)
    Session.commit()
    assert c.status == "SUSPENDED"
    with pytest.raises(DomainError):
        couriers.declare(c, "available")
    Session.rollback()
    quality.contest(c, s.id, "Les retards étaient dus à une route fermée par la mairie.")
    with pytest.raises(DomainError):
        quality.decide_contest(world["ops"], s.id, True, "Auto-examen interdit")
    quality.decide_contest(world["owner"], s.id, True, "Fermeture de route confirmée")
    assert s.status == "overturned" and c.status == "UNAVAILABLE"


def test_webhook_ssrf_protection(app, world):
    app.config["WEBHOOK_ALLOW_PRIVATE"] = False
    for url in ("http://127.0.0.1/x", "http://10.0.0.5/hook", "http://169.254.169.254/latest", "ftp://a/b",
                "http://user:pw@example.com/"):
        with pytest.raises(DomainError):
            partners.check_url(url)


def test_unavailability_reduces_compensation(world):
    """Cas C : un coursier indisponible pendant des distributions voit sa compensation réduite."""
    from ytransit.models import AvailabilityPeriod, RegulationDecision
    c = _courier(world)
    sub = _ended_paid_sub(c, quota=10, cap=10)
    a, b = quotas.utc_bounds(sub.period_start, sub.period_end)
    Session.add(AvailabilityPeriod(courier_id=c.id, previous_status="AVAILABLE", new_status="UNAVAILABLE",
                                   start_at=a, end_at=b))
    for i in range(6):
        Session.add(RegulationDecision(decision_type="dispatch", scope_type="delivery", scope_id=f"d{i}",
                                       inputs={"origin_commune": c.commune_id, "segment": f"s{i}", "candidates": []},
                                       result={"courier_id": "x"}, reason="test", engine_version="t",
                                       rules_version=1, created_at=a + timedelta(days=1)))
    Session.flush()
    compensation.evaluate_ended()
    sim = compensation.simulations(c.id)[0]
    assert sim.missed_unavailable == 6 and sim.calculated_compensation == 4 and sim.case == "C"


def test_unused_imports_guard():
    assert Commune and hashlib


def test_senegal_referential_and_estimate_without_gps(world):
    """Référentiel national chargé (idempotent) et estimation par commune, sans coordonnées saisies."""
    from sqlalchemy import func, select as _select
    from ytransit.models import Commune as _Commune, Department as _Department, Region as _Region
    from ytransit.services import deliveries, geo
    geo.ensure_senegal()
    Session.commit()
    regions, deps = Session.scalar(_select(func.count()).select_from(_Region)), \
        Session.scalar(_select(func.count()).select_from(_Department))
    communes = Session.scalar(_select(func.count()).select_from(_Commune))
    assert regions >= 14 and deps >= 46 and communes >= 540
    assert geo.ensure_senegal() == 0  # second passage : rien à créer
    assert Session.scalar(_select(_Commune).where(_Commune.code == "KEU-MALIKA")) is not None
    body = {"pickup": {"address": "Rue 1, Mbao", "commune_code": "PIK-MBAO", "contact_name": "A",
                       "contact_phone": "+221770000000"},
            "dropoff": {"address": "Cité Keur Massar", "commune_code": "KEU-KEURMASSARNO",
                        "contact_name": "B", "contact_phone": "+221770000009"}}
    est = deliveries.estimate(world["partner"], body)
    assert est["delivery_type"] == "inter_department" and est["dropoff_commune"] == "KEU-KEURMASSARNO"
    assert geo.territory_tree()


def test_webhook_internal_hosts_allowlist(app):
    """Seuls les hôtes internes déclarés échappent au contrôle anti-SSRF des webhooks."""
    import pytest as _pytest
    from ytransit.services import partners
    from ytransit.utils import DomainError as _DomainError
    app.config.update(WEBHOOK_ALLOW_PRIVATE=False, WEBHOOK_INTERNAL_HOSTS={"y-food"})
    assert partners.check_url("http://y-food:8000/api/v1/webhooks/ytransit")
    with _pytest.raises(_DomainError):
        partners.check_url("http://127.0.0.1:8000/x")
    with _pytest.raises(_DomainError):
        partners.check_url("http://user:pw@y-food:8000/x")
