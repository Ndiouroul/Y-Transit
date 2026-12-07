"""Coursiers (README §4) : profil, vérification, états opérationnels contrôlés, disponibilités historisées.

États (§4.2) : AVAILABLE, OFFER_PENDING, ON_DELIVERY, UNAVAILABLE, QUOTA_EXHAUSTED, SUSPENDED, INACTIVE.
Le coursier ne choisit qu'entre « disponible » et « indisponible », et seulement hors opération en cours ;
tous les autres états sont posés par le système (offre, livraison, quota, sanction, vérification).
"""
from datetime import timedelta

from sqlalchemy import func, select

from ..db import Session
from ..models import (AvailabilityPeriod, Courier, CourierGroup, CourierSector, Sanction, Sector,
                      User)
from ..utils import DomainError, NotFound, clean_phone, utcnow
from . import access, quotas, rules, storage
from .common import audit, emit, next_number, notify

STATUS_LABELS = {"AVAILABLE": "Disponible", "OFFER_PENDING": "Offre en attente", "ON_DELIVERY": "En livraison",
                 "UNAVAILABLE": "Indisponible", "QUOTA_EXHAUSTED": "Quota épuisé", "SUSPENDED": "Suspendu",
                 "INACTIVE": "Inactif"}
TRANSPORTS = {"foot": "À pied", "bicycle": "Vélo", "moto": "Moto", "car": "Voiture", "van": "Camionnette"}
DOCUMENT_KINDS = {"id_card": "Pièce d'identité", "license": "Permis de conduire", "vehicle": "Carte grise",
                  "photo": "Photo"}
BLOCKING_SANCTIONS = ("offer_suspension", "admin_suspension", "exclusion")


def create_pending_profile(user, commune, recommendation=None):
    courier = Courier(user_id=user.id, number=next_number("CR"), commune_id=commune.id, status="INACTIVE",
                      transport_type=(recommendation.transport_type if recommendation else "moto"),
                      recommended_by_id=recommendation.recommending_courier_id if recommendation else None)
    Session.add(courier)
    Session.flush()
    return courier


def get(courier_id):
    c = Session.get(Courier, courier_id or "")
    if not c:
        raise NotFound("Coursier introuvable.")
    return c


def for_user(user):
    return user.courier if user else None


# ------------------------------------------------------------------ profil
def complete_profile(courier, form, files):
    """Complétion du profil par le coursier (étape 3 de l'inscription)."""
    user = courier.user
    phone = clean_phone(form.get("phone"), required=True)
    transport = form.get("transport_type")
    if transport not in TRANSPORTS:
        raise DomainError("Moyen de transport invalide.")
    data = rules.current()
    try:
        load = float(form.get("max_load_kg") or data["transport"][transport]["max_kg"])
    except ValueError:
        raise DomainError("Charge maximale invalide.")
    load = max(1.0, min(load, float(data["transport"][transport]["max_kg"])))
    sector_ids = [s for s in (form.getlist("sectors") if hasattr(form, "getlist") else form.get("sectors", [])) if s]
    valid = {s.id for s in Session.scalars(select(Sector).where(Sector.commune_id == courier.commune_id))}
    if any(s not in valid for s in sector_ids):
        raise DomainError("Secteur hors de votre commune.")
    user.phone = phone
    courier.transport_type, courier.max_load_kg = transport, load
    courier.public_bio = (form.get("public_bio") or "").strip()[:280]
    for s in list(courier.sectors):
        if s.sector_id not in sector_ids:
            Session.delete(s)
    have = {s.sector_id for s in courier.sectors}
    for sid in sector_ids:
        if sid not in have:
            Session.add(CourierSector(courier_id=courier.id, sector_id=sid))
    docs = dict(courier.documents or {})
    for kind in DOCUMENT_KINDS:
        f = files.get(f"doc_{kind}") if files else None
        if f and f.filename:
            docs[kind] = storage.save_upload(f, f"couriers/{courier.id}", allowed=storage.DOC_EXT, max_mb=6)
    if docs != (courier.documents or {}):
        courier.ai_review = {}  # nouvelles pièces : nouvelle analyse par l'IA
    courier.documents = docs
    required = {"id_card", "photo"} | ({"license", "vehicle"} if transport in ("moto", "car", "van") else set())
    missing = [DOCUMENT_KINDS[k] for k in required if k not in docs]
    if user.state == "active_incomplete" and not missing:
        user.state = "active"
    audit(user, "courier.profile_completed", "courier", courier.id, after={"transport": transport})
    return missing


def missing_documents(courier):
    required = {"id_card", "photo"} | ({"license", "vehicle"} if courier.transport_type in ("moto", "car", "van")
                                       else set())
    return [DOCUMENT_KINDS[k] for k in sorted(required) if k not in (courier.documents or {})]


def verify(actor, courier_id, decision, note):
    """Vérification de l'identité, des pièces, de la zone et de la capacité (§10.4)."""
    courier = get(courier_id)
    access.require(access.can_operate(actor) and access.covers_commune(actor, courier.commune_id),
                   "Hors de votre périmètre.")
    if courier.verification_status != "pending":
        raise DomainError("Ce profil a déjà été examiné.")
    if decision == "verified":
        if missing_documents(courier):
            raise DomainError("Pièces manquantes : " + ", ".join(missing_documents(courier)))
        if courier.user.state != "active":
            raise DomainError("Le coursier doit d'abord activer et compléter son compte.")
        active = active_count(courier.commune_id)
        if active >= courier.commune.density_limit:
            raise DomainError(f"Densité autorisée atteinte dans {courier.commune.name} "
                              f"({active}/{courier.commune.density_limit}) : la régulation doit d'abord l'augmenter.")
        courier.verification_status = "verified"
        courier.integration_until = quotas.local_today() + timedelta(days=int(rules.current()["integration"]["days"]))
        set_status(courier, "UNAVAILABLE", "Profil vérifié", actor_id=actor.id)
        quotas.ensure_classic(courier)
        from . import groups, quality as recommendations
        groups.place_new_courier(courier, actor)
        recommendations.on_courier_verified(courier, actor)
        notify(courier.user_id, "account", "Profil vérifié",
               "Bienvenue dans le réseau Y-Transit : passez « disponible » pour recevoir des offres.",
               link="/coursier", email=True)
        emit("courier.approved", courier.id, courier_id=courier.id, commune_id=courier.commune_id)
    elif decision == "rejected":
        if len((note or "").strip()) < 5:
            raise DomainError("Motif du refus obligatoire.")
        courier.verification_status = "rejected"
        notify(courier.user_id, "account", "Profil non retenu", note.strip(), link="/coursier/profil", email=True)
    else:
        raise DomainError("Décision invalide.")
    courier.verification_note = (note or "").strip()
    audit(actor, f"courier.{decision}", "courier", courier.id, reason=note)
    return courier


def active_count(commune_id):
    return Session.scalar(select(func.count()).select_from(Courier).where(
        Courier.commune_id == commune_id, Courier.verification_status == "verified",
        Courier.status.notin_(("INACTIVE",)))) or 0


# ------------------------------------------------------------------ états (§4.2–4.4)
def set_status(courier, new_status, reason="", actor_id=None):
    if new_status not in STATUS_LABELS:
        raise DomainError("État inconnu.")
    if courier.status == new_status:
        return courier
    now = utcnow()
    current = Session.scalar(select(AvailabilityPeriod).where(AvailabilityPeriod.courier_id == courier.id,
                                                              AvailabilityPeriod.end_at.is_(None))
                             .order_by(AvailabilityPeriod.start_at.desc()))
    if current:
        current.end_at = now
    Session.add(AvailabilityPeriod(courier_id=courier.id, previous_status=courier.status, new_status=new_status,
                                   start_at=now, reason=reason[:255], actor_id=actor_id))
    old = courier.status
    courier.status, courier.status_changed_at = new_status, now
    if new_status == "UNAVAILABLE" and old != "UNAVAILABLE":
        emit("courier.unavailable", courier.id, courier_id=courier.id, previous=old)
    elif new_status == "AVAILABLE":
        emit("courier.available", courier.id, courier_id=courier.id, previous=old)
    Session.flush()
    return courier


def blocking_sanction(courier_id):
    now = utcnow()
    return Session.scalar(select(Sanction).where(
        Sanction.courier_id == courier_id, Sanction.status.in_(("active", "contested")),
        Sanction.sanction_type.in_(BLOCKING_SANCTIONS),
        (Sanction.end_at.is_(None)) | (Sanction.end_at > now)).limit(1))


def declare(courier, wanted, actor=None):
    """Déclaration volontaire du coursier : disponible / indisponible (§4.3)."""
    courier = quotas.lock_courier(courier.id)
    if courier.verification_status != "verified" or courier.status in ("INACTIVE", "SUSPENDED"):
        raise DomainError("Votre profil n'est pas opérationnel.")
    if courier.status in ("OFFER_PENDING", "ON_DELIVERY"):
        raise DomainError("Impossible pendant une offre ou une livraison en cours.")
    if wanted == "unavailable":
        set_status(courier, "UNAVAILABLE", "Indisponibilité déclarée", actor_id=getattr(actor, "id", None))
    elif wanted == "available":
        quotas.ensure_classic(courier)
        if blocking_sanction(courier.id):
            raise DomainError("Une sanction active vous empêche de recevoir des offres.")
        set_status(courier, "AVAILABLE" if quotas.has_capacity(courier) else "QUOTA_EXHAUSTED",
                   "Disponibilité déclarée", actor_id=getattr(actor, "id", None))
    else:
        raise DomainError("Choix invalide.")
    return courier


def refresh_quota_state(courier):
    """Réévalue QUOTA_EXHAUSTED ↔ AVAILABLE après une consommation, un renouvellement ou un achat."""
    if courier.status == "QUOTA_EXHAUSTED" and quotas.has_capacity(courier):
        set_status(courier, "AVAILABLE", "Quota disponible")
    elif courier.status == "AVAILABLE" and not quotas.has_capacity(courier):
        set_status(courier, "QUOTA_EXHAUSTED", "Quota épuisé")
    return courier


def after_offer_resolved(courier):
    """Offre refusée / expirée / annulée : le coursier redevient éligible selon son état réel."""
    if courier.status != "OFFER_PENDING":
        return
    if blocking_sanction(courier.id):
        set_status(courier, "SUSPENDED", "Sanction active")
    else:
        set_status(courier, "AVAILABLE" if quotas.has_capacity(courier) else "QUOTA_EXHAUSTED", "Offre résolue")


def after_delivery(courier, stay_available=True):
    """Fin effective d'un segment : réévaluation de la disponibilité (§4.4)."""
    if courier.status != "ON_DELIVERY":
        return
    from ..models import DeliverySegment
    busy = Session.scalar(select(func.count()).select_from(DeliverySegment).where(
        DeliverySegment.courier_id == courier.id,
        DeliverySegment.status.in_(("assigned", "picked_up", "in_transit", "handover_pending"))))
    if busy:
        return
    if blocking_sanction(courier.id):
        set_status(courier, "SUSPENDED", "Sanction active")
    elif not stay_available:
        set_status(courier, "UNAVAILABLE", "Indisponible après livraison (déclaré)")
    else:
        set_status(courier, "AVAILABLE" if quotas.has_capacity(courier) else "QUOTA_EXHAUSTED", "Livraison terminée")


def update_position(courier, lat, lng):
    from . import geo
    lat, lng = geo.coords({"lat": lat, "lng": lng})
    if lat is None:
        raise DomainError("Position invalide.")
    courier.last_lat, courier.last_lng, courier.last_position_at = lat, lng, utcnow()


def public_profile(courier):
    """Profil visible par les partenaires : aucune donnée personnelle non nécessaire (§17.4)."""
    from .performance import public_metrics
    first = (courier.user.first_name or courier.user.pseudo or "Coursier").split()[0]
    return {"id": courier.id, "display_name": f"{first} {(courier.user.last_name or ' ')[0]}.".strip(),
            "transport_type": courier.transport_type, "verified": courier.verification_status == "verified",
            "group": courier.group.name if courier.group else None, "photo": bool((courier.documents or {}).get("photo")),
            **public_metrics(courier)}


def search(user, q=None, status=None, commune_id=None, verification=None, limit=300):
    stmt = select(Courier).join(User, User.id == Courier.user_id).order_by(Courier.joined_at.desc())
    scope = access.commune_ids_in_scope(user)
    if scope is not None:
        stmt = stmt.where(Courier.commune_id.in_(scope or {""}))
    if commune_id:
        stmt = stmt.where(Courier.commune_id == commune_id)
    if status:
        stmt = stmt.where(Courier.status == status)
    if verification:
        stmt = stmt.where(Courier.verification_status == verification)
    if q:
        like = f"%{q.strip().lower()[:60]}%"
        stmt = stmt.where(func.lower(User.email).like(like) | func.lower(User.first_name).like(like)
                          | func.lower(User.last_name).like(like) | func.lower(Courier.number).like(like))
    return Session.scalars(stmt.limit(limit)).all()


def availability_history(courier_id, limit=100):
    return Session.scalars(select(AvailabilityPeriod).where(AvailabilityPeriod.courier_id == courier_id)
                           .order_by(AvailabilityPeriod.start_at.desc()).limit(limit)).all()


def group_members(group_id):
    return Session.scalars(select(Courier).where(Courier.group_id == group_id).order_by(Courier.joined_at)).all()


def leader_of(courier):
    if not courier.group_id:
        return None
    g = Session.get(CourierGroup, courier.group_id)
    return Session.get(Courier, g.leader_courier_id) if g and g.leader_courier_id else None
