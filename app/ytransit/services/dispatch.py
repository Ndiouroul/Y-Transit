"""Distribution des offres (README §12) — moteur explicable.

Invariants garantis :
1. une offre n'a qu'un destinataire ;
2. un coursier n'a qu'une offre en attente (index unique partiel + verrou du coursier) ;
3. un segment n'a qu'une offre en attente et une seule acceptée (index uniques partiels) ;
4. le quota n'est consommé qu'à la présentation effective et confirmée (preuve horodatée) ;
5. une offre non présentée dans le délai expire sans consommer de quota (cause « not_presented ») ;
6. chaque choix de distribution produit une RegulationDecision (candidats, scores, règle, version).

Classement (§12.4) : distance, équité (offres déjà reçues rapportées au quota contractuel), fiabilité,
capacité restante. Le package n'est jamais un critère prioritaire : il n'entre que par le quota contractuel,
qui norme l'équité. Le responsable de groupe n'a aucune priorité (option « dernier recours » possible).
"""
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import (Commune, Courier, CourierGroup, Delivery, DeliveryOffer, DeliverySegment, RegulationDecision,
                      Sanction)
from ..utils import DomainError, NotFound, utcnow
from . import couriers, geo, quotas, rules
from .common import emit, notify

ENGINE = "dispatch-1.0"


# ------------------------------------------------------------------ éligibilité
def _eligible_communes(segment, data):
    origin = Session.get(Commune, segment.origin_commune_id)
    ids = [origin.id]
    if data["dispatch"].get("allow_neighbour_communes"):
        radius = float(data["dispatch"]["neighbour_radius_km"])
        for c in Session.scalars(select(Commune).where(Commune.department_id == origin.department_id,
                                                       Commune.id != origin.id, Commune.active.is_(True))):
            d = geo.haversine_km(origin.center_lat, origin.center_lng, c.center_lat, c.center_lng)
            if d is not None and d <= radius + (c.radius_km or 0):
                ids.append(c.id)
    return origin, ids


def delivery_value(delivery):
    """Valeur en jeu : valeur déclarée des marchandises ou montant à encaisser (le plus élevé)."""
    p = delivery.parcel or {}
    vals = []
    for v in (p.get("declared_value"), p.get("cod_amount"), delivery.cod_amount):
        try:
            vals.append(float(v or 0))
        except (TypeError, ValueError):
            pass
    return max(vals or [0])


def _excluded(segment):
    """Coursiers ayant déjà refusé ou laissé expirer une offre pour ce segment."""
    return set(Session.scalars(select(DeliveryOffer.courier_id).where(DeliveryOffer.segment_id == segment.id)))


def candidates(segment, delivery, data=None):
    """Retourne (candidats éligibles classés, rejetés avec motif) pour un segment."""
    data = data or rules.current()
    origin, commune_ids = _eligible_communes(segment, data)
    weight = float((delivery.parcel or {}).get("weight_kg") or 1)
    value = delivery_value(delivery)
    allowed_transport = (delivery.constraints or {}).get("transport") or []
    long_haul = (segment.distance_km or 0) > float(data["routing"]["max_leg_km"]) * 0.6
    excluded = _excluded(segment)
    now = utcnow()
    sanctioned = set(Session.scalars(select(Sanction.courier_id).where(
        Sanction.status.in_(("active", "contested")),
        Sanction.sanction_type.in_(("offer_suspension", "admin_suspension", "exclusion", "restriction")),
        or_(Sanction.end_at.is_(None), Sanction.end_at > now))))
    pool = Session.scalars(select(Courier).where(Courier.commune_id.in_(commune_ids),
                                                 Courier.verification_status == "verified",
                                                 Courier.status == "AVAILABLE")).all()
    o_lat, o_lng = segment.origin.get("lat"), segment.origin.get("lng")
    if o_lat is None:
        o_lat, o_lng = origin.center_lat, origin.center_lng
    eligible, rejected = [], []
    for c in pool:
        reason = None
        tr = data["transport"].get(c.transport_type) or {}
        if c.id in excluded:
            reason = "déjà sollicité pour ce segment"
        elif c.id in sanctioned:
            reason = "sanction active"
        elif allowed_transport and c.transport_type not in allowed_transport:
            reason = "moyen de transport non demandé"
        elif value and 0 < couriers.max_delivery_value(c, data) < value:
            reason = "valeur trop élevée pour son niveau (papiers non vérifiés)"
        elif weight > min(float(c.max_load_kg or 0), float(tr.get("max_kg", 0))):
            reason = "charge trop lourde"
        elif long_haul and not tr.get("long_haul"):
            reason = "distance trop longue pour ce moyen"
        elif c.group_id:
            g = Session.get(CourierGroup, c.group_id)
            if g and g.status == "closed":
                reason = "groupe fermé"
            elif g and c.commune_id == origin.id and segment.origin_sector_id and g.sectors and \
                    segment.origin_sector_id not in {gs.sector_id for gs in g.sectors} and \
                    segment.origin_sector_id not in {cs.sector_id for cs in c.sectors}:
                reason = "secteur non couvert"
        if reason is None and not quotas.has_capacity(c):
            reason = "quota épuisé"
        if reason:
            rejected.append({"courier_id": c.id, "reason": reason})
            continue
        eligible.append(c)
    return _rank(eligible, segment, origin, o_lat, o_lng, data), rejected


def _rank(couriers, segment, origin, o_lat, o_lng, data):
    if not couriers:
        return []
    w = data["dispatch"]["weights"]
    start, end = quotas.cycle_bounds()
    a, b = quotas.utc_bounds(start, end)
    leaders = set(Session.scalars(select(CourierGroup.leader_courier_id).where(
        CourierGroup.leader_courier_id.is_not(None))))
    scored = []
    for c in couriers:
        lat, lng = c.last_lat, c.last_lng
        stale = not c.last_position_at or (utcnow() - c.last_position_at) > timedelta(hours=2)
        if lat is None or stale:
            lat, lng = origin.center_lat, origin.center_lng
        dist = geo.distance_km(lat, lng, o_lat, o_lng, data)
        dist = 3.0 if dist is None else dist
        sub = quotas.active_subscription(c.id)
        contractual = max(1, sub.monthly_quota if sub else 1)
        received = Session.scalar(select(func.count()).select_from(DeliveryOffer).where(
            DeliveryOffer.courier_id == c.id, DeliveryOffer.quota_consumed.is_(True),
            DeliveryOffer.presented_at >= a, DeliveryOffer.presented_at < b)) or 0
        s = quotas.summary(c)
        remaining = s["monthly_remaining"] + s["compensation_available"] + s["direct_offers"]
        dist_score = 1 / (1 + dist / 2)  # 1 à 0 km, 0,5 à 2 km…
        fairness = max(0.0, 1 - received / contractual)
        reliability = float(c.performance_score or 0.5)
        capacity = min(1.0, remaining / 10)
        if c.commune_id != origin.id:
            dist_score *= 0.8  # commune voisine : léger désavantage
        score = (w["distance"] * dist_score + w["fairness"] * fairness + w["reliability"] * reliability
                 + w["capacity"] * capacity)
        scored.append({"courier": c, "score": round(score, 4), "distance_km": round(dist, 2),
                       "fairness": round(fairness, 3), "reliability": round(reliability, 3),
                       "capacity": round(capacity, 3), "received": received, "contractual": contractual,
                       "is_leader": c.id in leaders})
    if data["dispatch"].get("leader_fallback_only"):
        non_leaders = [s for s in scored if not s["is_leader"]]
        if non_leaders:
            scored = non_leaders
    scored.sort(key=lambda s: (-s["score"], s["distance_km"], s["courier"].joined_at))
    return scored[: int(data["dispatch"]["max_candidates"])]


# ------------------------------------------------------------------ distribution
def dispatch_segment(segment_id):
    """Crée une offre individuelle pour le meilleur candidat ; sinon file d'attente + escalade."""
    seg = Session.scalar(lock_row(select(DeliverySegment).where(DeliverySegment.id == segment_id)))
    if not seg or seg.status != "pending_dispatch":
        return None
    d = Session.scalar(lock_row(select(Delivery).where(Delivery.id == seg.delivery_id)))
    if d.status in ("DELIVERED", "FAILED", "CANCELLED"):
        return None
    data = rules.current()
    ranked, rejected = candidates(seg, d, data)
    d.dispatch_attempts += 1
    inputs = {"segment": seg.id, "sequence": seg.sequence, "origin_commune": seg.origin_commune_id,
              "origin_sector": seg.origin_sector_id, "attempt": d.dispatch_attempts,
              "candidates": [{k: v for k, v in s.items() if k != "courier"} | {"courier_id": s["courier"].id}
                             for s in ranked], "rejected": rejected[:50]}
    rules_applied = ["eligibility:status=AVAILABLE,verified,no_sanction,quota>0,transport,load,sector",
                     f"weights:{data['dispatch']['weights']}", "one_offer_per_courier", "one_offer_per_segment"]
    if data["dispatch"].get("leader_fallback_only"):
        rules_applied.append("leader_fallback_only")
    for choice in ranked:
        courier = quotas.lock_courier(choice["courier"].id)
        if courier.status != "AVAILABLE":
            continue  # changé depuis le classement : candidat suivant
        decision = _decision("dispatch", "delivery", d.id, inputs, rules_applied,
                             {"courier_id": courier.id, "score": choice["score"]},
                             f"Coursier retenu : meilleur score ({choice['score']}) parmi {len(ranked)} éligible(s) ; "
                             f"distance {choice['distance_km']} km, équité {choice['fairness']}, "
                             f"fiabilité {choice['reliability']}.", data)
        offer = _create_offer(seg, d, courier, decision, data)
        if offer is None:
            continue
        return offer
    # aucun candidat
    seg.status = "pending_dispatch"
    retry = int(data["dispatch"]["retry_seconds"])
    d.next_dispatch_at = utcnow() + timedelta(seconds=retry)
    d.queue_reason = "Aucun coursier éligible disponible" if not ranked else "Candidats devenus indisponibles"
    if d.status != "PENDING_DISPATCH":
        from .deliveries import set_status
        set_status(d, "PENDING_DISPATCH", "system", "", d.queue_reason)
    _decision("dispatch", "delivery", d.id, inputs, rules_applied, {"courier_id": None, "queued": True},
              f"{d.queue_reason} ({len(rejected)} écarté(s)) : nouvelle tentative dans {retry} s.", data)
    if d.dispatch_attempts >= int(data["dispatch"]["escalate_after_attempts"]) and not d.escalated_at:
        d.escalated_at = utcnow()
        from .quality import record
        record("operational", "dispatch.no_courier", f"Livraison {d.number} sans coursier après "
               f"{d.dispatch_attempts} tentatives.", delivery_id=d.id)
        from .webhooks import enqueue
        enqueue(d, "delivery.incident", {"reason": "no_courier_available"})
    return None


def _create_offer(seg, d, courier, decision, data):
    now = utcnow()
    attempt = (Session.scalar(select(func.count()).select_from(DeliveryOffer).where(
        DeliveryOffer.segment_id == seg.id)) or 0) + 1
    try:
        with Session.begin_nested():
            offer = DeliveryOffer(delivery_id=d.id, segment_id=seg.id, courier_id=courier.id, attempt=attempt,
                                  present_deadline=now + timedelta(seconds=int(data["offers"]["present_seconds"])),
                                  decision_id=decision.id)
            Session.add(offer)
            Session.flush()
    except IntegrityError:
        return None  # offre concurrente : l'index unique a protégé les invariants
    seg.status = "offering"
    from .couriers import set_status as set_courier
    set_courier(courier, "OFFER_PENDING", f"Offre {offer.id}")
    if d.status != "OFFERING":
        from .deliveries import set_status
        set_status(d, "OFFERING", "system", "", "Offre envoyée à un coursier", seg.id)
    d.queue_reason = ""
    emit("offer.created", offer.id, offer_id=offer.id, courier_id=courier.id, delivery_id=d.id)
    notify(courier.user_id, "offer", "Nouvelle offre de livraison", f"{d.number} — répondez rapidement.",
           link="/coursier", sms=False)
    return offer


def _decision(dtype, scope_type, scope_id, inputs, rules_applied, result, reason, data, status="applied"):
    dec = RegulationDecision(decision_type=dtype, scope_type=scope_type, scope_id=scope_id, inputs=inputs,
                             rules_applied=rules_applied, result=result, reason=reason, status=status,
                             engine_version=ENGINE, rules_version=rules.version_number(), decided_at=utcnow())
    Session.add(dec)
    Session.flush()
    return dec


# ------------------------------------------------------------------ côté coursier
def pending_offer(courier):
    return Session.scalar(select(DeliveryOffer).where(DeliveryOffer.courier_id == courier.id,
                                                      DeliveryOffer.status.in_(("created", "presented"))))


def present(courier, offer_id, proof):
    """Présentation confirmée : l'offre est affichée au coursier (preuve horodatée). Consomme UNE unité."""
    courier = quotas.lock_courier(courier.id)
    offer = Session.scalar(lock_row(select(DeliveryOffer).where(DeliveryOffer.id == offer_id)))
    if not offer or offer.courier_id != courier.id:
        raise NotFound("Offre introuvable.")
    if offer.status == "presented":
        return offer
    if offer.status != "created":
        raise DomainError("Cette offre n'est plus disponible.")
    now = utcnow()
    if now > offer.present_deadline:
        _expire(offer, "not_presented")
        raise DomainError("Offre expirée avant affichage : aucun quota n'a été consommé.")
    quotas.consume_for_offer(courier, offer)
    data = rules.current()
    offer.status, offer.presented_at = "presented", now
    offer.expires_at = now + timedelta(seconds=int(data["offers"]["response_seconds"]))
    offer.presentation_proof = {"channel": (proof or {}).get("channel", "web"), "at": now.isoformat() + "Z",
                                "ip": (proof or {}).get("ip", "")[:64], "agent": (proof or {}).get("agent", "")[:120]}
    emit("offer.presented", offer.id, offer_id=offer.id, courier_id=courier.id, source=offer.quota_source)
    return offer


def accept(courier, offer_id):
    courier = quotas.lock_courier(courier.id)
    offer = Session.scalar(lock_row(select(DeliveryOffer).where(DeliveryOffer.id == offer_id)))
    if not offer or offer.courier_id != courier.id:
        raise NotFound("Offre introuvable.")
    if offer.status != "presented":
        raise DomainError("Cette offre ne peut plus être acceptée.")
    if utcnow() > offer.expires_at:
        _expire(offer, "no_response")
        raise DomainError("Délai de réponse dépassé.")
    seg = Session.scalar(lock_row(select(DeliverySegment).where(DeliverySegment.id == offer.segment_id)))
    d = Session.scalar(lock_row(select(Delivery).where(Delivery.id == offer.delivery_id)))
    if seg.status != "offering" or d.status in ("CANCELLED", "FAILED", "DELIVERED"):
        offer.status, offer.expiry_cause = "cancelled", "segment_unavailable"
        from .couriers import after_offer_resolved
        after_offer_resolved(courier)
        raise DomainError("Livraison annulée entre-temps.")
    now = utcnow()
    offer.status, offer.responded_at = "accepted", now
    seg.status, seg.courier_id, seg.group_id, seg.assigned_at = "assigned", courier.id, courier.group_id, now
    from .couriers import set_status as set_courier
    set_courier(courier, "ON_DELIVERY", f"Offre {offer.id} acceptée")
    from .deliveries import _webhook, set_status
    d.assigned_at = d.assigned_at or now
    if seg.sequence == 1:
        _webhook(d, "delivery.courier_accepted")
        set_status(d, "ASSIGNED", "courier", courier.id, "Offre acceptée", seg.id, "web")
        _webhook(d, "delivery.assigned")
    else:
        _webhook(d, "delivery.courier_accepted", {"segment": seg.sequence})
    emit("offer.accepted", offer.id, offer_id=offer.id, courier_id=courier.id, delivery_id=d.id)
    return offer


def reject(courier, offer_id, reason=""):
    courier = quotas.lock_courier(courier.id)
    offer = Session.scalar(lock_row(select(DeliveryOffer).where(DeliveryOffer.id == offer_id)))
    if not offer or offer.courier_id != courier.id:
        raise NotFound("Offre introuvable.")
    if offer.status not in ("presented", "created"):
        raise DomainError("Cette offre n'est plus en attente.")
    offer.status, offer.responded_at = "rejected", utcnow()
    offer.rejection_reason = (reason or "").strip()[:255]
    emit("offer.rejected", offer.id, offer_id=offer.id, courier_id=courier.id)
    _release(offer, courier)
    return offer


def _expire(offer, cause):
    offer.status, offer.expiry_cause, offer.responded_at = "expired", cause, utcnow()
    emit("offer.expired", offer.id, offer_id=offer.id, courier_id=offer.courier_id, cause=cause,
         quota_consumed=offer.quota_consumed)
    _release(offer, Session.get(Courier, offer.courier_id))


def _release(offer, courier):
    from .couriers import after_offer_resolved
    after_offer_resolved(courier)
    seg = Session.get(DeliverySegment, offer.segment_id)
    if seg and seg.status == "offering":
        seg.status = "pending_dispatch"
        d = Session.get(Delivery, seg.delivery_id)
        d.next_dispatch_at = utcnow()  # redistribution immédiate (§12.7)


def expire_offers():
    """Tâche périodique : offres non présentées / sans réponse dans le délai."""
    now = utcnow()
    n = 0
    for o in Session.scalars(select(DeliveryOffer).where(DeliveryOffer.status == "created",
                                                         DeliveryOffer.present_deadline < now)).all():
        _expire(o, "not_presented")
        n += 1
    for o in Session.scalars(select(DeliveryOffer).where(DeliveryOffer.status == "presented",
                                                         DeliveryOffer.expires_at < now)).all():
        _expire(o, "no_response")
        n += 1
    return n


def process_queue(limit=50):
    """Tâche périodique : distribue les segments en attente dont l'heure de tentative est passée."""
    now = utcnow()
    segs = Session.scalars(select(DeliverySegment).join(Delivery, Delivery.id == DeliverySegment.delivery_id).where(
        DeliverySegment.status == "pending_dispatch",
        or_(Delivery.next_dispatch_at.is_(None), Delivery.next_dispatch_at <= now))
        .order_by(Delivery.created_at).limit(limit)).all()
    made = 0
    for seg in segs:
        if dispatch_segment(seg.id):
            made += 1
        Session.commit()
    return made


def explain(delivery_id):
    return Session.scalars(select(RegulationDecision).where(RegulationDecision.scope_type == "delivery",
                                                            RegulationDecision.scope_id == delivery_id)
                           .order_by(RegulationDecision.created_at)).all()


def offers_of(delivery_id):
    return Session.scalars(select(DeliveryOffer).where(DeliveryOffer.delivery_id == delivery_id)
                           .order_by(DeliveryOffer.created_at)).all()


def manual_requeue(actor, delivery_id, reason):
    """L'exploitation relance la distribution d'une livraison bloquée (jamais d'affectation forcée)."""
    from . import access
    from .common import audit
    d = Session.get(Delivery, delivery_id or "")
    if not d:
        raise NotFound("Livraison introuvable.")
    access.require(access.can_operate(actor) and access.covers_commune(actor, d.pickup_commune_id),
                   "Hors de votre périmètre.")
    d.next_dispatch_at, d.dispatch_attempts, d.escalated_at = utcnow(), 0, None
    audit(actor, "dispatch.requeued", "delivery", d.id, reason=reason)
    return d
