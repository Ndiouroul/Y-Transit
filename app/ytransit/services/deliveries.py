"""Livraisons (README §13) : création par un partenaire, segmentation, cycle de vie, preuves, paiement à la livraison.

États (§13.3) : CREATED → VALIDATED → PENDING_DISPATCH → OFFERING → ASSIGNED → PICKUP_PENDING → PICKED_UP →
IN_TRANSIT → (RELAY_PENDING → RELAYED →) DELIVERY_PENDING → DELIVERED, avec FAILED, CANCELLED, DISPUTED.

Segmentation : une livraison dont l'origine et la destination sont dans des communes différentes et au-delà
de la distance maximale d'un segment passe par le point de relais de la commune de destination : un premier
coursier (commune d'origine) dépose au relais, un second (commune de destination) termine. La remise au relais
est confirmée par le coursier suivant (code de remise) : une seule affectation active par segment.
"""
import hashlib
import json
import secrets
from datetime import timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import (Courier, Delivery, DeliveryEvent, DeliveryOffer, DeliverySegment, IdempotencyKey, Partner,
                      TrackingPoint)
from ..utils import Conflict, DomainError, Forbidden, NotFound, money, sha256, token, utcnow
from . import geo, rules
from .common import audit, emit, next_number, notify

LABELS = {"CREATED": "Créée", "VALIDATED": "Validée", "PENDING_DISPATCH": "En attente d'un coursier",
          "OFFERING": "Offre en cours", "ASSIGNED": "Coursier affecté", "PICKUP_PENDING": "Coursier au retrait",
          "PICKED_UP": "Colis pris en charge", "IN_TRANSIT": "En route", "RELAY_PENDING": "Au point de relais",
          "RELAYED": "Relais effectué", "DELIVERY_PENDING": "Coursier à destination", "DELIVERED": "Livrée",
          "FAILED": "Échec", "CANCELLED": "Annulée", "DISPUTED": "Litige"}
TYPES = {"intra_department": "Intradépartementale", "inter_department": "Interdépartementale",
         "regional": "Régionale"}
FINAL = ("DELIVERED", "FAILED", "CANCELLED")
BEFORE_PICKUP = ("CREATED", "VALIDATED", "PENDING_DISPATCH", "OFFERING", "ASSIGNED", "PICKUP_PENDING")
ACTIVE_SEGMENT = ("assigned", "picked_up", "in_transit", "handover_pending")


# ------------------------------------------------------------------ helpers
def _code():
    return f"{secrets.randbelow(10 ** 6):06d}"


def _text(data, key, maxlen, required=False):
    value = str(data.get(key) or "").strip()[:maxlen]
    if required and not value:
        raise DomainError(f"Champ obligatoire : {key}.")
    return value


def _place(data, label):
    if not isinstance(data, dict):
        raise DomainError(f"{label} : objet attendu.")
    lat, lng = geo.coords(data)
    place = {"name": _text(data, "name", 120), "address": _text(data, "address", 240, required=True),
             "commune_code": _text(data, "commune_code", 20).upper(), "lat": lat, "lng": lng,
             "contact_name": _text(data, "contact_name", 120, required=True),
             "contact_phone": _text(data, "contact_phone", 30, required=True),
             "instructions": _text(data, "instructions", 500), "window": _text(data, "window", 80)}
    if data.get("sector_id"):
        place["sector_id"] = _text(data, "sector_id", 32)
    return place


def _parcel(data):
    data = data or {}
    if not isinstance(data, dict):
        raise DomainError("parcel : objet attendu.")
    try:
        count = int(data.get("count") or 1)
        weight = float(data.get("weight_kg") or 1)
        cod = money(data.get("cod_amount") or 0)
        declared = money(data.get("declared_value") or 0)
    except (TypeError, ValueError):
        raise DomainError("Colis : valeurs numériques invalides.")
    if not 1 <= count <= 50 or not 0 < weight <= 800 or cod < 0 or declared < 0 or cod > Decimal("5000000"):
        raise DomainError("Colis : valeurs hors limites.")
    return {"count": count, "weight_kg": weight, "description": _text(data, "description", 240),
            "fragile": bool(data.get("fragile")), "cod_amount": str(cod), "declared_value": str(declared)}


def fee_for(partner, dtype, distance):
    grid = dict(rules.current()["delivery_fees"])
    grid.update((partner.delivery_fee_plan or {}))
    plan = grid.get(dtype) or grid["intra_department"]
    return money(Decimal(str(plan["base"])) + Decimal(str(plan["per_km"])) * Decimal(str(distance)))


def estimate(partner, data):
    """Estimation sans création (§17.4 « estimation »)."""
    pickup, dropoff = _place(data.get("pickup") or {}, "pickup"), _place(data.get("dropoff") or {}, "dropoff")
    pc, ps = geo.resolve(pickup)
    dc, ds = geo.resolve(dropoff)
    a, b = geo.point_of(pickup, pc), geo.point_of(dropoff, dc)
    distance = geo.distance_km(*a, *b) or 0
    dtype = geo.delivery_type(pc, dc)
    return {"delivery_type": dtype, "distance_km": distance, "fee": str(fee_for(partner, dtype, distance)),
            "estimated_duration_min": geo.estimate_minutes(distance, "moto", ds),
            "pickup_commune": pc.code, "dropoff_commune": dc.code}


# ------------------------------------------------------------------ création (API partenaire)
def create(partner, data, idempotency_key=None):
    """Crée une livraison. Idempotent : même clé + même corps → même livraison ; corps différent → conflit."""
    if not isinstance(data, dict):
        raise DomainError("Corps JSON invalide.")
    body_hash = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
    idem = None
    if idempotency_key:
        key = str(idempotency_key)[:80]
        idem = Session.scalar(select(IdempotencyKey).where(IdempotencyKey.partner_id == partner.id,
                                                           IdempotencyKey.key == key))
        if idem and idem.expires_at > utcnow():
            if idem.request_hash != body_hash:
                raise Conflict("Clé d'idempotence déjà utilisée avec un contenu différent.")
            if idem.delivery_id:
                return Session.get(Delivery, idem.delivery_id), False
        elif idem:
            Session.delete(idem)
            Session.flush()
            idem = None
    ext = _text(data, "external_reference", 80, required=True)
    existing = Session.scalar(select(Delivery).where(Delivery.partner_id == partner.id,
                                                     Delivery.external_reference == ext))
    if existing:
        raise Conflict(f"Référence externe déjà utilisée : {ext} ({existing.number}).")
    pickup, dropoff = _place(data.get("pickup") or {}, "pickup"), _place(data.get("dropoff") or {}, "dropoff")
    parcel = _parcel(data.get("parcel"))
    constraints = data.get("constraints") or {}
    if not isinstance(constraints, dict):
        raise DomainError("constraints : objet attendu.")
    constraints = {"transport": [t for t in (constraints.get("transport") or []) if t in rules.current()["transport"]],
                   "priority": "express" if constraints.get("priority") == "express" else "standard",
                   "notes": str(constraints.get("notes") or "")[:300]}
    metadata = data.get("metadata") or {}
    if not isinstance(metadata, dict) or len(json.dumps(metadata, default=str)) > 2000:
        raise DomainError("metadata : objet de 2 Ko maximum.")
    d = Delivery(number=next_number("YT"), partner_id=partner.id, external_reference=ext,
                 correlation_id=_text(data, "correlation_id", 64), pickup=pickup, dropoff=dropoff, parcel=parcel,
                 constraints=constraints, metadata_=metadata, status="CREATED",
                 cod_amount=money(parcel["cod_amount"]), pickup_code=_code(), delivery_code=_code())
    Session.add(d)
    try:
        Session.flush()
    except IntegrityError:
        raise Conflict("Référence externe déjà utilisée.")
    _event(d, "", "CREATED", "partner", partner.id, "Demande reçue", source="api")
    emit("delivery.created", d.id, delivery_id=d.id, partner_id=partner.id)
    if idempotency_key:
        Session.add(IdempotencyKey(partner_id=partner.id, key=str(idempotency_key)[:80], request_hash=body_hash,
                                   delivery_id=d.id, expires_at=utcnow() + timedelta(
                                       hours=current_app.config["IDEMPOTENCY_TTL_HOURS"])))
    validate(d)
    return d, True


def validate(d):
    """Contrôles métier (§13.4) : adresses dans le réseau, commune active, capacité de transport plausible."""
    try:
        pc, ps = geo.resolve(d.pickup)
        dc, ds = geo.resolve(d.dropoff)
    except DomainError as exc:
        set_status(d, "FAILED", "system", "", f"Validation : {exc}")
        d.failure_reason = str(exc)[:255]
        return d
    data = rules.current()
    a, b = geo.point_of(d.pickup, pc), geo.point_of(d.dropoff, dc)
    distance = geo.distance_km(*a, *b) or 0
    d.pickup_commune_id, d.pickup_sector_id = pc.id, getattr(ps, "id", None)
    d.dropoff_commune_id, d.dropoff_sector_id = dc.id, getattr(ds, "id", None)
    d.delivery_type = geo.delivery_type(pc, dc)
    d.distance_km = distance
    d.fee = fee_for(d.partner or Session.get(Partner, d.partner_id), d.delivery_type, distance)
    weight = float(d.parcel.get("weight_kg") or 1)
    if not any(float(t["max_kg"]) >= weight for t in data["transport"].values()):
        set_status(d, "FAILED", "system", "", "Colis trop lourd pour le réseau")
        return d
    max_leg = float(data["routing"]["max_leg_km"])
    if pc.id != dc.id and distance > max_leg and dc.relay_lat is not None:
        relay = {"name": f"Relais {dc.name}", "address": dc.relay_address or f"Relais {dc.name}",
                 "lat": dc.relay_lat, "lng": dc.relay_lng, "commune_code": dc.code}
        d1 = geo.distance_km(*a, dc.relay_lat, dc.relay_lng) or 0
        d2 = geo.distance_km(dc.relay_lat, dc.relay_lng, *b) or 0
        _segment(d, 1, d.pickup, relay, pc, ps, dc, d1)
        _segment(d, 2, relay, d.dropoff, dc, None, dc, d2)
        d.estimated_duration_min = geo.estimate_minutes(d1, "moto", ps) + geo.estimate_minutes(d2, "moto", ds) + 15
    else:
        _segment(d, 1, d.pickup, d.dropoff, pc, ps, dc, distance)
        d.estimated_duration_min = geo.estimate_minutes(distance, "moto", ds)
    d.validated_at = utcnow()
    set_status(d, "VALIDATED", "system", "", "Demande validée")
    _webhook(d, "delivery.validated")
    set_status(d, "PENDING_DISPATCH", "system", "", "En attente de distribution")
    d.next_dispatch_at = utcnow()
    first = d.segments[0] if d.segments else Session.scalar(select(DeliverySegment).where(
        DeliverySegment.delivery_id == d.id, DeliverySegment.sequence == 1))
    first.status = "pending_dispatch"
    _webhook(d, "delivery.dispatching")
    return d


def _segment(d, seq, origin, dest, oc, os_, dc, distance):
    s = DeliverySegment(delivery_id=d.id, sequence=seq, origin=origin, destination=dest, origin_commune_id=oc.id,
                        origin_sector_id=getattr(os_, "id", None), destination_commune_id=dc.id,
                        distance_km=distance, estimated_duration_min=geo.estimate_minutes(distance, "moto", os_))
    Session.add(s)
    Session.flush()
    Session.expire(d, ["segments"])
    return s


# ------------------------------------------------------------------ transitions
def _event(d, old, new, actor_type, actor_id, reason="", segment_id=None, data=None, source="system"):
    Session.add(DeliveryEvent(delivery_id=d.id, segment_id=segment_id, old_status=old or "", new_status=new,
                              actor_type=actor_type, actor_id=actor_id or "", reason=(reason or "")[:255],
                              data=data or {}, source=source))


def set_status(d, new, actor_type, actor_id, reason="", segment_id=None, source="system", data=None):
    old = d.status
    if old == new:
        return d
    if old in FINAL:
        raise Conflict(f"Livraison déjà clôturée ({LABELS[old]}).")
    d.status = new
    _event(d, old, new, actor_type, actor_id, reason, segment_id, data, source)
    emit("delivery.status_changed", d.id, delivery_id=d.id, old=old, new=new, partner_id=d.partner_id)
    if new not in ("VALIDATED",):
        _webhook(d, "delivery.status_changed", {"previous_status": webhook_status(old)})
    return d


def webhook_status(status):
    from .webhooks import PARTNER_STATUS
    return PARTNER_STATUS.get(status, status.lower())


def _webhook(d, event_type, extra=None):
    from . import webhooks
    webhooks.enqueue(d, event_type, extra)


def get_for_partner(partner, delivery_id):
    """Isolation stricte (§21.3) : une livraison d'un autre partenaire est « introuvable »."""
    d = Session.scalar(select(Delivery).where(Delivery.partner_id == partner.id,
                                              (Delivery.id == delivery_id) | (Delivery.number == delivery_id)
                                              | (Delivery.external_reference == delivery_id)))
    if not d:
        raise NotFound("Livraison introuvable.")
    return d


def get(delivery_id):
    d = Session.get(Delivery, delivery_id or "")
    if not d:
        raise NotFound("Livraison introuvable.")
    return d


def lock(delivery_id):
    d = Session.scalar(lock_row(select(Delivery).where(Delivery.id == delivery_id)))
    if not d:
        raise NotFound("Livraison introuvable.")
    return d


def current_segment(d):
    for s in d.segments:
        if s.status not in ("completed", "cancelled", "failed"):
            return s
    return None


# ------------------------------------------------------------------ actions du coursier
def _my_segment(courier, segment_id):
    seg = Session.scalar(lock_row(select(DeliverySegment).where(DeliverySegment.id == segment_id)))
    if not seg or seg.courier_id != courier.id:
        raise NotFound("Course introuvable.")
    d = lock(seg.delivery_id)
    return seg, d


def arrive_pickup(courier, segment_id, lat=None, lng=None):
    seg, d = _my_segment(courier, segment_id)
    if seg.status != "assigned":
        raise DomainError("Étape déjà franchie.")
    _track(d, courier, lat, lng, "arrived_pickup")
    if seg.sequence == 1:
        set_status(d, "PICKUP_PENDING", "courier", courier.id, "Coursier au point de retrait", seg.id, "web")
    return seg


def pickup(courier, segment_id, code, lat=None, lng=None):
    """Prise en charge confirmée par le code remis par l'expéditeur (segment 1) ou par le coursier précédent
    au point de relais (segments suivants) — preuve de passation (§13.2)."""
    seg, d = _my_segment(courier, segment_id)
    if seg.status != "assigned":
        raise DomainError("Prise en charge impossible à cette étape.")
    expected = d.pickup_code if seg.sequence == 1 else _relay_code(d, seg.sequence)
    if not secrets.compare_digest(str(code or "").strip(), expected):
        raise DomainError("Code de prise en charge incorrect.")
    now = utcnow()
    seg.status, seg.started_at = "picked_up", now
    if seg.sequence == 1:
        d.picked_up_at = now
        set_status(d, "PICKED_UP", "courier", courier.id, "Colis pris en charge", seg.id, "web")
        _webhook(d, "delivery.picked_up")
    else:
        prev = next(s for s in d.segments if s.sequence == seg.sequence - 1)
        prev.status, prev.completed_at, prev.handover_confirmed_by_id = "completed", now, courier.id
        prev.actual_duration_min = int((now - (prev.started_at or now)).total_seconds() // 60)
        set_status(d, "RELAYED", "courier", courier.id, "Passation au relais confirmée", seg.id, "web")
        from .couriers import after_delivery
        prev_courier = Session.get(Courier, prev.courier_id)
        if prev_courier:
            after_delivery(prev_courier)
    seg.status = "in_transit"
    set_status(d, "IN_TRANSIT", "courier", courier.id, "En route", seg.id, "web")
    _track(d, courier, lat, lng, "picked_up")
    return seg


def _relay_code(d, sequence):
    return hashlib.sha256(f"{d.id}:{sequence}:{d.delivery_code}".encode()).hexdigest()[:6].upper()


def relay_code_for(courier, segment_id):
    """Code à transmettre au coursier suivant lors du dépôt au relais (visible du seul coursier déposant)."""
    seg, d = _my_segment(courier, segment_id)
    nxt = [s for s in d.segments if s.sequence == seg.sequence + 1]
    return _relay_code(d, seg.sequence + 1) if nxt else None


def arrive_destination(courier, segment_id, lat=None, lng=None):
    seg, d = _my_segment(courier, segment_id)
    if seg.status != "in_transit":
        raise DomainError("Étape impossible.")
    _track(d, courier, lat, lng, "arrived_destination")
    last = seg.sequence == max(s.sequence for s in d.segments)
    if last:
        set_status(d, "DELIVERY_PENDING", "courier", courier.id, "Coursier à destination", seg.id, "web")
    else:
        seg.status = "handover_pending"
        set_status(d, "RELAY_PENDING", "courier", courier.id, "Colis déposé au relais", seg.id, "web")
        nxt = next(s for s in d.segments if s.sequence == seg.sequence + 1)
        nxt.status = "pending_dispatch"
        d.next_dispatch_at = utcnow()
    return seg


def deliver(courier, segment_id, code, recipient_name="", cod_collected=None, lat=None, lng=None):
    """Livraison confirmée par le code communiqué au destinataire (preuve de remise, §13.4)."""
    seg, d = _my_segment(courier, segment_id)
    if d.status != "DELIVERY_PENDING" or seg.status != "in_transit":
        raise DomainError("Signalez d'abord votre arrivée à destination.")
    if not secrets.compare_digest(str(code or "").strip(), d.delivery_code):
        raise DomainError("Code de livraison incorrect.")
    now = utcnow()
    seg.status, seg.completed_at = "completed", now
    seg.actual_duration_min = int((now - (seg.started_at or now)).total_seconds() // 60)
    d.completed_at = now
    d.actual_duration_min = int((now - (d.picked_up_at or d.created_at)).total_seconds() // 60)
    raw_rating = token(18)
    d.rating_token_hash = sha256(raw_rating)
    set_status(d, "DELIVERED", "courier", courier.id, "Livraison effectuée", seg.id, "web",
               data={"recipient": (recipient_name or "")[:80]})
    _track(d, courier, lat, lng, "delivered")
    if d.fee > 0:
        emit("delivery.invoiced", d.id, amount=d.fee, dims={"party_id": d.partner_id, "item_id": d.id,
                                                             "scope_id": d.pickup_commune_id,
                                                             "category": d.delivery_type})
    if d.cod_amount > 0:
        if cod_collected is not None and money(cod_collected) != d.cod_amount:
            from .quality import record
            record("business", "cod.mismatch", f"Montant encaissé {cod_collected} ≠ attendu {d.cod_amount}.",
                   delivery_id=d.id, courier_id=courier.id)
        emit("cod.collected", d.id, amount=d.cod_amount, dims={"party_id": d.partner_id, "item_id": d.id,
                                                               "category": "cod"}, courier_id=courier.id)
    _webhook(d, "delivery.completed", {"rating_url": f"{_base()}/evaluer/{d.id}/{raw_rating}"})
    emit("delivery.completed", d.id, delivery_id=d.id, courier_id=courier.id, partner_id=d.partner_id)
    from .couriers import after_delivery
    after_delivery(courier, stay_available=courier.status == "ON_DELIVERY")
    return d


def _base():
    return current_app.config.get("PUBLIC_BASE_URL") or ""


def fail(courier, segment_id, reason):
    """Échec signalé par le coursier (destinataire absent, adresse introuvable…) : incident + retour partenaire."""
    seg, d = _my_segment(courier, segment_id)
    if seg.status not in ACTIVE_SEGMENT:
        raise DomainError("Course non active.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    seg.status, seg.completed_at = "failed", utcnow()
    d.failure_reason = reason.strip()[:255]
    set_status(d, "FAILED", "courier", courier.id, reason, seg.id, "web")
    from .quality import record
    record("operational", "delivery.failed", reason.strip(), delivery_id=d.id, courier_id=courier.id,
           reporter=("courier", courier.id))
    _webhook(d, "delivery.failed", {"reason": reason.strip()[:255]})
    from .couriers import after_delivery
    after_delivery(courier)
    return d


def _track(d, courier, lat, lng, milestone=""):
    try:
        la, ln = geo.coords({"lat": lat, "lng": lng})
    except DomainError:
        la = ln = None
    if la is None:
        return
    Session.add(TrackingPoint(delivery_id=d.id, courier_id=courier.id, lat=la, lng=ln, milestone=milestone))
    courier.last_lat, courier.last_lng, courier.last_position_at = la, ln, utcnow()


def track(courier, segment_id, lat, lng):
    seg, d = _my_segment(courier, segment_id)
    if seg.status not in ACTIVE_SEGMENT:
        raise DomainError("Course non active.")
    _track(d, courier, lat, lng)


# ------------------------------------------------------------------ annulation
def cancel(d, actor_type, actor_id, reason):
    """Annulation (partenaire avant prise en charge ; exploitation à tout moment avec motif)."""
    d = lock(d.id)
    if d.status in FINAL:
        raise Conflict("Livraison déjà clôturée.")
    if actor_type == "partner" and d.status not in BEFORE_PICKUP:
        raise Forbidden("Le colis est déjà pris en charge : contactez l'exploitation Y-Transit.")
    if len((reason or "").strip()) < 3:
        raise DomainError("Motif d'annulation obligatoire.")
    from .couriers import after_delivery, after_offer_resolved
    for o in Session.scalars(select(DeliveryOffer).where(DeliveryOffer.delivery_id == d.id,
                                                         DeliveryOffer.status.in_(("created", "presented")))):
        o.status, o.expiry_cause, o.responded_at = "cancelled", "delivery_cancelled", utcnow()
        c = Session.get(Courier, o.courier_id)
        after_offer_resolved(c)
    busy = []
    for s in d.segments:
        if s.status not in ("completed", "failed"):
            if s.status in ACTIVE_SEGMENT and s.courier_id:
                busy.append(s.courier_id)
            s.status = "cancelled"
    d.cancel_reason = reason.strip()[:255]
    set_status(d, "CANCELLED", actor_type, actor_id, reason, source="api" if actor_type == "partner" else "web")
    for cid in busy:
        c = Session.get(Courier, cid)
        after_delivery(c)
        notify(c.user_id, "delivery", "Course annulée", f"{d.number} : {reason.strip()[:120]}", link="/coursier")
    _webhook(d, "delivery.cancelled", {"reason": reason.strip()[:255]})
    audit(actor_id, "delivery.cancelled", "delivery", d.id, reason=reason,
          actor_type="partner" if actor_type == "partner" else None)
    return d


def dispute(actor, d, reason):
    if d.status != "DELIVERED" and d.status not in ("PICKED_UP", "IN_TRANSIT", "DELIVERY_PENDING"):
        raise DomainError("Litige possible pour une livraison en cours ou livrée.")
    from .quality import record
    inc = record("business", "delivery.dispute", reason, delivery_id=d.id, dispute=True,
                 reporter=("partner", actor.id) if isinstance(actor, Partner) else ("user", actor.id))
    _webhook(d, "delivery.incident", {"incident_id": inc.id})
    return inc


# ------------------------------------------------------------------ fonds encaissés (COD) — exploitation
def remit_cod(actor, delivery_id, method):
    from . import access
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    d = get(delivery_id)
    if d.status != "DELIVERED" or d.cod_amount <= 0:
        raise DomainError("Aucun fonds à remettre pour cette livraison.")
    if (d.metadata_ or {}).get("_cod_remitted"):
        raise Conflict("Fonds déjà remis.")
    if method not in ("cash", "wave", "orange_money", "bank"):
        raise DomainError("Moyen invalide.")
    d.metadata_ = {**(d.metadata_ or {}), "_cod_remitted": utcnow().isoformat()}
    emit("cod.remitted", d.id, amount=d.cod_amount, method=method,
         dims={"party_id": d.partner_id, "item_id": d.id, "category": "cod"})
    audit(actor, "cod.remitted", "delivery", d.id, after={"amount": d.cod_amount, "method": method})


def reverse_cod(actor, delivery_id, method):
    from . import access
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    d = get(delivery_id)
    meta = d.metadata_ or {}
    if not meta.get("_cod_remitted") or meta.get("_cod_reversed"):
        raise DomainError("Reversement impossible (fonds non remis ou déjà reversés).")
    if method not in ("wave", "orange_money", "bank", "cash"):
        raise DomainError("Moyen invalide.")
    d.metadata_ = {**meta, "_cod_reversed": utcnow().isoformat()}
    emit("cod.reversed", d.id, amount=d.cod_amount, method=method,
         dims={"party_id": d.partner_id, "item_id": d.id, "category": "cod"})
    audit(actor, "cod.reversed", "delivery", d.id, after={"amount": d.cod_amount, "method": method})


def record_partner_payment(actor, partner_id, amount, method, reference):
    from . import access
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    p = Session.get(Partner, partner_id or "")
    amount = money(amount)
    if not p or amount <= 0 or method not in ("wave", "orange_money", "bank", "cash"):
        raise DomainError("Règlement invalide.")
    if len((reference or "").strip()) < 3:
        raise DomainError("Référence du règlement obligatoire.")
    emit("partner.payment.received", p.id, amount=amount, method=method, reference=reference.strip()[:64],
         dims={"party_id": p.id, "category": "partner_payment"})
    audit(actor, "partner.payment_recorded", "partner", p.id, after={"amount": amount, "method": method},
          reason=reference)


# ------------------------------------------------------------------ lecture
def serialize(d, for_partner=False):
    seg = current_segment(d) or (d.segments[-1] if d.segments else None)
    courier = Session.get(Courier, seg.courier_id) if seg and seg.courier_id else None
    out = {"id": d.id, "number": d.number, "external_reference": d.external_reference,
           "status": webhook_status(d.status) if for_partner else d.status, "internal_status": d.status,
           "status_label": LABELS.get(d.status, d.status), "delivery_type": d.delivery_type,
           "distance_km": d.distance_km, "estimated_duration_min": d.estimated_duration_min,
           "actual_duration_min": d.actual_duration_min, "fee": str(d.fee), "cod_amount": str(d.cod_amount),
           "pickup": {k: d.pickup.get(k) for k in ("name", "address", "commune_code", "lat", "lng")},
           "dropoff": {k: d.dropoff.get(k) for k in ("name", "address", "commune_code", "lat", "lng")},
           "segments": [{"sequence": s.sequence, "status": s.status, "distance_km": s.distance_km} for s in d.segments],
           "courier": None, "created_at": d.created_at.isoformat() + "Z",
           "picked_up_at": d.picked_up_at.isoformat() + "Z" if d.picked_up_at else None,
           "completed_at": d.completed_at.isoformat() + "Z" if d.completed_at else None,
           "cancel_reason": d.cancel_reason or None, "failure_reason": d.failure_reason or None,
           "correlation_id": d.correlation_id or None, "metadata": {k: v for k, v in (d.metadata_ or {}).items()
                                                                    if not k.startswith("_")}}
    if for_partner:
        out["pickup_code"] = d.pickup_code  # à remettre par l'expéditeur au coursier
        out["delivery_code"] = d.delivery_code  # à communiquer au destinataire
    if courier:
        out["courier"] = {"id": courier.id, "transport_type": courier.transport_type,
                          "display_name": (courier.user.first_name or "Coursier")}
    return out


def history(d):
    return Session.scalars(select(DeliveryEvent).where(DeliveryEvent.delivery_id == d.id)
                           .order_by(DeliveryEvent.created_at)).all()


def tracking(d, limit=200):
    pts = Session.scalars(select(TrackingPoint).where(TrackingPoint.delivery_id == d.id)
                          .order_by(TrackingPoint.created_at.desc()).limit(limit)).all()
    return list(reversed(pts))


def search(user=None, partner=None, status=None, q=None, commune_id=None, limit=300, offset=0):
    stmt = select(Delivery).order_by(Delivery.created_at.desc())
    if partner is not None:
        stmt = stmt.where(Delivery.partner_id == partner.id)
    if user is not None:
        from . import access
        scope = access.commune_ids_in_scope(user)
        if scope is not None:
            stmt = stmt.where(Delivery.pickup_commune_id.in_(scope or {""})
                              | Delivery.dropoff_commune_id.in_(scope or {""}))
    if status:
        stmt = stmt.where(Delivery.status == status)
    if commune_id:
        stmt = stmt.where(Delivery.pickup_commune_id == commune_id)
    if q:
        like = f"%{q.strip()[:60]}%"
        stmt = stmt.where(Delivery.number.ilike(like) | Delivery.external_reference.ilike(like))
    return Session.scalars(stmt.offset(max(0, offset)).limit(min(limit, 500))).all()


def courier_active_segments(courier):
    return Session.scalars(select(DeliverySegment).where(DeliverySegment.courier_id == courier.id,
                                                         DeliverySegment.status.in_(ACTIVE_SEGMENT))
                           .order_by(DeliverySegment.assigned_at)).all()


def courier_history(courier, limit=100):
    return Session.scalars(select(DeliverySegment).where(DeliverySegment.courier_id == courier.id,
                                                         DeliverySegment.status.in_(("completed", "failed",
                                                                                     "cancelled")))
                           .order_by(DeliverySegment.completed_at.desc().nullslast()).limit(limit)).all()


def counts_by_status(user=None):
    stmt = select(Delivery.status, func.count()).group_by(Delivery.status)
    if user is not None:
        from . import access
        scope = access.commune_ids_in_scope(user)
        if scope is not None:
            stmt = stmt.where(Delivery.pickup_commune_id.in_(scope or {""}))
    return dict(Session.execute(stmt).all())
