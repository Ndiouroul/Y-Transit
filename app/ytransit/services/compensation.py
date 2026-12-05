"""Compensations contrefactuelles (README §7).

Pour un cycle payant terminé :
    Q = quota contractuel, A = offres effectivement présentées sur le cycle,
    I = offres que le coursier aurait probablement reçues pendant ses indisponibilités volontaires,
    S = idem pendant ses suspensions (cas D), E = idem pendant son inéligibilité propre (quota non en cause),
    déficit imputable à la demande = max(0, Q − A − I − S − E),
    compensation = min(plafond du package, déficit).

Estimation d'une offre manquée : pour chaque segment distribué dans la commune du coursier pendant une de ses
périodes d'indisponibilité, sa part probable = 1 / (nombre de candidats éligibles à ce moment + 1).
La simulation est versionnée et rejouable : toutes ses entrées sont enregistrées.

Libération : par blocs (5 par défaut), uniquement lorsque le coursier n'a plus d'offres mensuelles ni de bloc
ouvert ; les droits non utilisés expirent après la durée de validité (mouvement d'expiration conservé).
"""
from datetime import timedelta

from sqlalchemy import func, select

from ..db import Session
from ..models import (AvailabilityPeriod, CompensationMovement, CompensationRight, CompensationSimulation, Courier,
                      DeliveryOffer, DeliverySegment, PackageSubscription, RegulationDecision)
from ..utils import utcnow
from . import quotas, rules
from .common import emit, notify

SIM_VERSION = "cf-1.0"
CASES = {"A": "Aucun déficit : quota atteint", "B": "Déficit imputable à la demande",
         "C": "Déficit partiellement dû aux indisponibilités", "D": "Déficit dû à une suspension",
         "E": "Déficit dû à une inéligibilité propre au coursier"}


def _periods(courier_id, statuses, a, b):
    rows = Session.scalars(select(AvailabilityPeriod).where(
        AvailabilityPeriod.courier_id == courier_id, AvailabilityPeriod.new_status.in_(statuses),
        AvailabilityPeriod.start_at < b,
        (AvailabilityPeriod.end_at.is_(None)) | (AvailabilityPeriod.end_at > a))).all()
    return [(max(p.start_at, a), min(p.end_at or b, b)) for p in rows]


def _missed(courier, periods, a, b):
    """Part probable des offres distribuées dans la commune pendant les périodes données."""
    if not periods:
        return 0.0, 0
    decisions = Session.scalars(select(RegulationDecision).where(
        RegulationDecision.decision_type == "dispatch", RegulationDecision.created_at >= a,
        RegulationDecision.created_at < b)).all()
    total, count = 0.0, 0
    seen = set()
    for dec in decisions:
        inp = dec.inputs or {}
        if inp.get("origin_commune") != courier.commune_id or not dec.result.get("courier_id"):
            continue
        if not any(s <= dec.created_at < e for s, e in periods):
            continue
        key = inp.get("segment")
        if key in seen:
            continue
        seen.add(key)
        n = len(inp.get("candidates") or [])
        total += 1.0 / (n + 1)
        count += 1
    return round(total, 2), count


def simulate(sub):
    courier = Session.get(Courier, sub.courier_id)
    a, b = quotas.utc_bounds(sub.period_start, sub.period_end)
    if sub.activated_at and sub.activated_at > a:
        a = sub.activated_at  # en cours de cycle : seule la période couverte par le package compte
    q = sub.monthly_quota
    actual = Session.scalar(select(func.count()).select_from(DeliveryOffer).where(
        DeliveryOffer.courier_id == courier.id, DeliveryOffer.quota_consumed.is_(True),
        DeliveryOffer.presented_at >= quotas.utc_bounds(sub.period_start, sub.period_end)[0],
        DeliveryOffer.presented_at < b)) or 0
    unavailable = _periods(courier.id, ("UNAVAILABLE",), a, b)
    suspended = _periods(courier.id, ("SUSPENDED",), a, b)
    ineligible = _periods(courier.id, ("INACTIVE",), a, b)
    i, ni = _missed(courier, unavailable, a, b)
    s, ns = _missed(courier, suspended, a, b)
    e, ne = _missed(courier, ineligible, a, b)
    deficit = max(0, q - actual)
    shortfall = max(0, int(q - actual - i - s - e))
    comp = min(int(sub.compensation_cap), shortfall)
    if deficit == 0:
        case = "A"
    elif s >= max(i, e) and s > 0 and shortfall == 0:
        case = "D"
    elif e > 0 and shortfall == 0 and e >= i:
        case = "E"
    elif i > 0:
        case = "C"
    else:
        case = "B"
    sim = CompensationSimulation(
        courier_id=courier.id, subscription_id=sub.id, period_start=sub.period_start, period_end=sub.period_end,
        contractual_quota=q, actual_offers=actual, missed_unavailable=i, missed_suspended=s, missed_ineligible=e,
        demand_shortfall=shortfall, compensation_cap=sub.compensation_cap, calculated_compensation=comp, case=case,
        inputs={"window": [a.isoformat(), b.isoformat()], "unavailable_periods": len(unavailable),
                "suspended_periods": len(suspended), "ineligible_periods": len(ineligible),
                "decisions_unavailable": ni, "decisions_suspended": ns, "decisions_ineligible": ne,
                "formula": "min(cap, max(0, Q - A - I - S - E))"},
        simulation_version=SIM_VERSION, rules_version=sub.rules_version)
    Session.add(sim)
    Session.flush()
    return sim


def evaluate_ended(limit=200):
    """Évalue les souscriptions payantes terminées non encore évaluées (une seule fois chacune)."""
    data = rules.current()
    subs = Session.scalars(select(PackageSubscription).where(
        PackageSubscription.status == "ended", PackageSubscription.compensation_evaluated.is_(False))
        .limit(limit)).all()
    created = 0
    for sub in subs:
        sub.compensation_evaluated = True
        if sub.compensation_cap <= 0:  # Classic : jamais de compensation (invariant 7)
            continue
        if Session.scalar(select(CompensationSimulation.id).where(CompensationSimulation.subscription_id == sub.id)):
            continue
        sim = simulate(sub)
        emit("compensation.calculated", sim.id, courier_id=sub.courier_id, amount=sim.calculated_compensation,
             case=sim.case)
        courier = Session.get(Courier, sub.courier_id)
        if sim.calculated_compensation > 0:
            right = CompensationRight(courier_id=sub.courier_id, subscription_id=sub.id, simulation_id=sim.id,
                                      potential_amount=sim.calculated_compensation, status="pending",
                                      expires_at=utcnow() + timedelta(days=int(data["compensation"]["validity_days"])))
            Session.add(right)
            Session.flush()
            notify(courier.user_id, "compensation", "Compensation accordée",
                   f"{sim.calculated_compensation} offre(s) compensée(s) au titre du cycle se terminant le "
                   f"{sub.period_end:%d/%m/%Y}. Elles seront libérées par blocs.", link="/coursier/offres")
            created += 1
        else:
            notify(courier.user_id, "compensation", "Bilan du cycle", CASES[sim.case] + ".", link="/coursier/offres")
    _cap_carryover()
    return created


def _cap_carryover():
    """Plafond de report des compensations non libérées (§7.7)."""
    cap = int(rules.current()["compensation"]["carryover_cap"])
    for courier_id in set(Session.scalars(select(CompensationRight.courier_id).where(
            CompensationRight.status.in_(("pending", "active"))))):
        excess = quotas.compensation_pending(courier_id) - cap
        if excess <= 0:
            continue
        for r in Session.scalars(select(CompensationRight).where(
                CompensationRight.courier_id == courier_id, CompensationRight.status.in_(("pending", "active")))
                .order_by(CompensationRight.created_at)):
            released = _released(r)
            room = r.potential_amount - released
            cut = min(room, excess)
            if cut > 0:
                r.potential_amount -= cut
                excess -= cut
                if r.potential_amount == released:
                    refresh_right(r)
            if excess <= 0:
                break


def _released(right):
    return int(Session.scalar(select(func.coalesce(func.sum(CompensationMovement.quantity), 0)).where(
        CompensationMovement.right_id == right.id, CompensationMovement.movement_type == "block_granted")) or 0)


def _available(right):
    return int(Session.scalar(select(func.coalesce(func.sum(CompensationMovement.quantity), 0)).where(
        CompensationMovement.right_id == right.id)) or 0)


def refresh_right(right):
    released, available = _released(right), _available(right)
    if right.status in ("expired",):
        return right
    if available > 0:
        right.status = "active"
    elif released >= right.potential_amount:
        right.status = "exhausted"
    else:
        right.status = "pending"
    return right


def release_blocks():
    """Libère un bloc lorsque le coursier n'a plus d'offres mensuelles ni d'unités de compensation (§7.6)."""
    data = rules.current()
    block = int(data["compensation"]["block_size"])
    n = 0
    for right in Session.scalars(select(CompensationRight).where(CompensationRight.status == "pending")
                                 .order_by(CompensationRight.created_at)).all():
        courier = quotas.lock_courier(right.courier_id)
        if quotas.compensation_available(courier.id) > 0:
            continue
        sub = quotas.active_subscription(courier.id)
        if quotas.monthly_balance(sub) > 0:
            continue
        if courier.status in ("SUSPENDED", "INACTIVE") or courier.verification_status != "verified":
            continue
        qty = min(block, right.potential_amount - _released(right))
        if qty <= 0:
            refresh_right(right)
            continue
        count = Session.scalar(select(func.count()).select_from(CompensationMovement).where(
            CompensationMovement.right_id == right.id, CompensationMovement.movement_type == "block_granted")) or 0
        dec = RegulationDecision(decision_type="compensation_block", scope_type="courier", scope_id=courier.id,
                                 inputs={"right": right.id, "released": _released(right),
                                         "potential": right.potential_amount, "monthly_remaining": 0},
                                 rules_applied=[f"block_size={block}", "release_when_monthly_exhausted"],
                                 result={"quantity": qty}, reason=f"Bloc de {qty} compensation(s) libéré : "
                                 "quota mensuel épuisé.", status="applied", engine_version="comp-1.0",
                                 rules_version=rules.version_number(), decided_at=utcnow())
        Session.add(dec)
        Session.flush()
        Session.add(CompensationMovement(right_id=right.id, courier_id=courier.id, movement_type="block_granted",
                                         quantity=qty, reference=f"block:{right.id}:{count + 1}",
                                         reason=f"Bloc {count + 1}", decision_id=dec.id))
        Session.flush()
        refresh_right(right)
        emit("compensation.block_released", right.id, courier_id=courier.id, quantity=qty)
        notify(courier.user_id, "compensation", "Bloc de compensation libéré",
               f"{qty} offre(s) supplémentaire(s) disponibles.", link="/coursier/offres")
        from .couriers import refresh_quota_state
        refresh_quota_state(courier)
        n += 1
    return n


def expire_rights():
    """Expiration des droits arrivés à échéance : le solde restant est annulé par un mouvement tracé."""
    now = utcnow()
    n = 0
    for right in Session.scalars(select(CompensationRight).where(
            CompensationRight.status.in_(("pending", "active")), CompensationRight.expires_at < now)).all():
        remaining = _available(right)
        if remaining > 0:
            Session.add(CompensationMovement(right_id=right.id, courier_id=right.courier_id, movement_type="expire",
                                             quantity=-remaining, reference=f"expire:{right.id}",
                                             reason="Fin de validité"))
        right.status = "expired"
        emit("compensation.expired", right.id, courier_id=right.courier_id, quantity=remaining,
             unreleased=right.potential_amount - _released(right))
        n += 1
    return n


def rights(courier_id):
    return Session.scalars(select(CompensationRight).where(CompensationRight.courier_id == courier_id)
                           .order_by(CompensationRight.created_at.desc())).all()


def simulations(courier_id=None, limit=200):
    q = select(CompensationSimulation).order_by(CompensationSimulation.created_at.desc())
    if courier_id:
        q = q.where(CompensationSimulation.courier_id == courier_id)
    return Session.scalars(q.limit(limit)).all()


def movements(courier_id, limit=200):
    return Session.scalars(select(CompensationMovement).where(CompensationMovement.courier_id == courier_id)
                           .order_by(CompensationMovement.created_at.desc()).limit(limit)).all()


def replay(sim_id):
    """Rejoue une simulation avec les mêmes entrées : le résultat doit être identique (audit, §7.5)."""
    sim = Session.get(CompensationSimulation, sim_id or "")
    sub = Session.get(PackageSubscription, sim.subscription_id)
    q, a = sim.contractual_quota, sim.actual_offers
    shortfall = max(0, int(q - a - sim.missed_unavailable - sim.missed_suspended - sim.missed_ineligible))
    return {"stored": sim.calculated_compensation, "replayed": min(sub.compensation_cap, shortfall),
            "identical": sim.calculated_compensation == min(sub.compensation_cap, shortfall)}


def segments_in(commune_id, a, b):
    return Session.scalar(select(func.count()).select_from(DeliverySegment).where(
        DeliverySegment.origin_commune_id == commune_id, DeliverySegment.assigned_at >= a,
        DeliverySegment.assigned_at < b)) or 0
