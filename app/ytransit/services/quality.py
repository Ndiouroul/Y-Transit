"""Qualité : sanctions graduées, incidents, évaluations, recommandations (README §10, §14, §25).

Sanctions (§14.5) : avertissement → restriction → suspension des offres → suspension administrative → exclusion.
Toute sanction est motivée, datée, attribuée à une autorité, contestable par le coursier, et levée à échéance.
Évaluations : une seule par livraison effectivement livrée, par le partenaire (API) ou par lien signé.
Recommandations : réservées aux coursiers fiables ; exception motivée possible ; refusées si le groupe ne
respecte pas le ratio commercial ou si la commune a atteint sa densité.
"""
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, select

from ..db import Session
from ..models import Courier, CourierGroup, Delivery, Incident, Rating, Recommendation, Sanction, User
from ..utils import Conflict, DomainError, NotFound, clean_email, clean_phone, sha256, utcnow
from . import access, mailer, rules
from .common import audit, emit, notify, notify_many

SANCTION_TYPES = {"warning": "Avertissement", "restriction": "Restriction temporaire",
                  "offer_suspension": "Suspension des offres", "admin_suspension": "Suspension administrative",
                  "exclusion": "Exclusion"}
SEVERITIES = {"minor": "Mineure", "serious": "Sérieuse", "grave": "Grave"}
INCIDENT_KINDS = {"business": "Métier", "technical": "Technique", "communication": "Communication",
                  "operational": "Opérationnel", "security": "Sécurité"}
BLOCKING = ("offer_suspension", "admin_suspension", "exclusion")


# ------------------------------------------------------------------ incidents (§25)
def record(kind, code, description, delivery_id=None, courier_id=None, group_id=None, dispute=False,
           reporter=("system", "")):
    if kind not in INCIDENT_KINDS:
        kind = "operational"
    inc = Incident(kind=kind, code=code[:40], description=(description or "")[:2000], delivery_id=delivery_id,
                   courier_id=courier_id, group_id=group_id, is_dispute=dispute, reported_by_type=reporter[0],
                   reported_by_id=reporter[1] or "")
    Session.add(inc)
    Session.flush()
    emit("incident.opened", inc.id, incident_id=inc.id, kind=kind, code=code, delivery_id=delivery_id)
    return inc


def resolve_incident(actor, incident_id, resolution):
    access.require(access.has_role(actor, "admin", "ops_manager", "territorial_manager", "support"),
                   "Réservé à l'exploitation.")
    inc = Session.get(Incident, incident_id or "")
    if not inc or inc.status != "open":
        raise NotFound("Incident introuvable ou déjà résolu.")
    if access.commune_ids_in_scope(actor) is not None:
        courier = Session.get(Courier, inc.courier_id) if inc.courier_id else None
        delivery = Session.get(Delivery, inc.delivery_id) if inc.delivery_id else None
        commune = courier.commune_id if courier else (delivery.pickup_commune_id if delivery else None)
        access.require(commune is not None and access.covers_commune(actor, commune), "Hors de votre périmètre.")
    if len((resolution or "").strip()) < 5:
        raise DomainError("Décrivez la résolution.")
    inc.status, inc.resolution, inc.resolved_by_id, inc.resolved_at = "resolved", resolution.strip(), actor.id, utcnow()
    audit(actor, "incident.resolved", "incident", inc.id, reason=resolution)
    return inc


def incidents(status="open", limit=300):
    q = select(Incident).order_by(Incident.created_at.desc())
    if status:
        q = q.where(Incident.status == status)
    return Session.scalars(q.limit(limit)).all()


# ------------------------------------------------------------------ sanctions (§14.5)
def sanction(actor, courier_id, stype, severity, reason, evidence="", days=None):
    access.require(access.can_operate(actor), "Réservé à l'exploitation.")
    courier = Session.get(Courier, courier_id or "")
    if not courier:
        raise NotFound("Coursier introuvable.")
    access.require_commune(actor, courier.commune_id)
    if stype not in SANCTION_TYPES or severity not in SEVERITIES:
        raise DomainError("Type ou gravité invalide.")
    if stype in ("admin_suspension", "exclusion"):
        access.require(access.has_role(actor, "admin", "ops_manager"), "Sanction réservée au responsable opérationnel.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Motif obligatoire (10 caractères minimum).")
    if stype == "exclusion" and severity != "grave":
        raise DomainError("L'exclusion est réservée aux faits graves.")
    default_days = rules.current()["sanctions"]["default_days"].get(stype)
    try:
        days = int(days) if days not in (None, "") else default_days
    except ValueError:
        raise DomainError("Durée invalide.")
    end = utcnow() + timedelta(days=days) if days and stype != "exclusion" else None
    s = Sanction(courier_id=courier.id, sanction_type=stype, severity=severity, reason=reason.strip(),
                 evidence=(evidence or "").strip()[:2000], end_at=end, authority_id=actor.id)
    Session.add(s)
    Session.flush()
    if stype in BLOCKING and courier.status not in ("ON_DELIVERY",):
        from .couriers import set_status
        if courier.status == "OFFER_PENDING":
            from .dispatch import pending_offer, reject
            off = pending_offer(courier)
            if off:
                reject(courier, off.id, "Sanction")
        set_status(courier, "INACTIVE" if stype == "exclusion" else "SUSPENDED", SANCTION_TYPES[stype], actor.id)
    if stype == "exclusion":
        courier.user.state = "disabled"
        courier.user.state_reason = reason.strip()
    emit("sanction.applied", s.id, courier_id=courier.id, type=stype)
    notify(courier.user_id, "sanction", SANCTION_TYPES[stype], reason.strip()[:300], link="/coursier/sanctions",
           email=True)
    audit(actor, "sanction.applied", "courier", courier.id, after={"type": stype, "severity": severity}, reason=reason)
    return s


def contest(courier, sanction_id, text):
    s = Session.get(Sanction, sanction_id or "")
    if not s or s.courier_id != courier.id:
        raise NotFound("Sanction introuvable.")
    if s.status not in ("active", "ended") or s.contest_text:
        raise DomainError("Cette sanction ne peut plus être contestée.")
    if len((text or "").strip()) < 20:
        raise DomainError("Expliquez votre contestation (20 caractères minimum).")
    s.contest_text, s.status = text.strip()[:2000], "contested"
    staff = Session.scalars(select(User.id).where(User.id == s.authority_id)).all()
    notify_many(staff, "sanction", "Sanction contestée", f"{courier.number} conteste une sanction.",
                link=f"/gestion/coursiers/{courier.id}")
    return s


def decide_contest(actor, sanction_id, overturn, decision):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé au responsable opérationnel.")
    s = Session.get(Sanction, sanction_id or "")
    if not s or s.status != "contested":
        raise NotFound("Contestation introuvable.")
    if actor.id == s.authority_id and not access.has_role(actor, "admin"):
        raise DomainError("La contestation doit être examinée par une autre personne que l'autorité initiale.")
    if len((decision or "").strip()) < 10:
        raise DomainError("Motivez la décision.")
    s.contest_decision = decision.strip()
    courier = Session.get(Courier, s.courier_id)
    if overturn:
        s.status, s.end_at = "overturned", utcnow()
        _lift(courier, s, actor.id)
    else:
        s.status = "active" if (s.end_at is None or s.end_at > utcnow()) else "ended"
    notify(courier.user_id, "sanction", "Décision sur votre contestation",
           ("Sanction annulée : " if overturn else "Sanction maintenue : ") + decision.strip()[:200],
           link="/coursier/sanctions", email=True)
    audit(actor, "sanction.contest_decided", "sanction", s.id, after={"overturned": overturn}, reason=decision)
    return s


def _lift(courier, s, actor_id=None):
    if s.sanction_type == "exclusion" and courier.user.state == "disabled":
        courier.user.state, courier.user.state_reason = "active", ""
    if courier.status in ("SUSPENDED", "INACTIVE") and courier.verification_status == "verified":
        from .couriers import blocking_sanction, set_status
        if not blocking_sanction(courier.id):
            set_status(courier, "UNAVAILABLE", "Fin de sanction", actor_id)


def expire_sanctions():
    now = utcnow()
    n = 0
    for s in Session.scalars(select(Sanction).where(Sanction.status == "active", Sanction.end_at.is_not(None),
                                                    Sanction.end_at <= now)).all():
        s.status = "ended"
        _lift(Session.get(Courier, s.courier_id), s)
        n += 1
    return n


def sanctions_of(courier_id):
    return Session.scalars(select(Sanction).where(Sanction.courier_id == courier_id)
                           .order_by(Sanction.created_at.desc())).all()


# ------------------------------------------------------------------ évaluations (§14.4)
def rate(delivery, score, comment, channel, raw_token=None):
    if delivery.status != "DELIVERED":
        raise DomainError("Seule une livraison effectuée peut être évaluée.")
    if channel == "link":
        if not raw_token or not delivery.rating_token_hash or sha256(raw_token) != delivery.rating_token_hash:
            raise NotFound("Lien d'évaluation invalide.")
    window = int(rules.current()["ratings"]["window_days"])
    if delivery.completed_at and delivery.completed_at < utcnow() - timedelta(days=window):
        raise DomainError("Délai d'évaluation dépassé.")
    try:
        score = int(score)
    except (TypeError, ValueError):
        raise DomainError("Note invalide.")
    if not 1 <= score <= 5:
        raise DomainError("La note doit être comprise entre 1 et 5.")
    if Session.scalar(select(Rating.id).where(Rating.delivery_id == delivery.id)):
        raise Conflict("Cette livraison a déjà été évaluée.")
    last = delivery.segments[-1] if delivery.segments else None
    if not last or not last.courier_id:
        raise DomainError("Aucun coursier à évaluer.")
    comment = (comment or "").strip()[:500]
    r = Rating(delivery_id=delivery.id, courier_id=last.courier_id, score=score, comment=comment, channel=channel,
               status="flagged" if _suspicious(comment) else "published")
    Session.add(r)
    delivery.rating_token_hash = ""  # lien à usage unique
    Session.flush()
    emit("rating.created", r.id, courier_id=r.courier_id, score=score)
    return r


def _suspicious(text):
    lowered = text.lower()
    return any(w in lowered for w in ("http://", "https://", "www.")) or len(set(lowered)) < 3 < len(lowered)


def moderate(actor, rating_id, status, note):
    access.require(access.has_role(actor, "admin", "ops_manager", "support"), "Réservé à la modération (exploitation centrale).")
    r = Session.get(Rating, rating_id or "")
    if not r or status not in ("published", "hidden"):
        raise DomainError("Modération invalide.")
    if len((note or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    r.status, r.moderation_note = status, note.strip()[:255]
    audit(actor, "rating.moderated", "rating", r.id, after={"status": status}, reason=note)
    return r


def contest_rating(courier, rating_id, text):
    r = Session.get(Rating, rating_id or "")
    if not r or r.courier_id != courier.id:
        raise NotFound("Évaluation introuvable.")
    if r.contested:
        raise DomainError("Déjà contestée.")
    if len((text or "").strip()) < 20:
        raise DomainError("Expliquez votre contestation (20 caractères minimum).")
    r.contested, r.contest_text, r.status = True, text.strip()[:500], "flagged"
    return r


def ratings(status=None, courier_id=None, limit=300):
    q = select(Rating).order_by(Rating.created_at.desc())
    if status:
        q = q.where(Rating.status == status)
    if courier_id:
        q = q.where(Rating.courier_id == courier_id)
    return Session.scalars(q.limit(limit)).all()


# ------------------------------------------------------------------ recommandations (§10)
def can_recommend(courier, exceptional=False):
    data = rules.current()["recommendation"]
    reasons = []
    if courier.verification_status != "verified" or courier.status in ("SUSPENDED", "INACTIVE"):
        reasons.append("Profil non opérationnel.")
    r = courier.reliability or {}
    min_rel = data["exceptional_min_reliability"] if exceptional else data["min_reliability"]
    if float(courier.performance_score or 0) < min_rel:
        reasons.append(f"Fiabilité insuffisante ({courier.performance_score:.2f} < {min_rel}).")
    if not exceptional and int(r.get("deliveries") or 0) < data["min_deliveries"]:
        reasons.append(f"Au moins {data['min_deliveries']} livraisons réussies sont nécessaires.")
    if courier.group_id:
        g = Session.get(CourierGroup, courier.group_id)
        if g and g.health_details and not g.health_details.get("ratio_ok", True):
            reasons.append("Le ratio commercial de votre groupe gèle les nouvelles recrues.")
    from .couriers import active_count
    if active_count(courier.commune_id) >= courier.commune.density_limit:
        reasons.append("La densité autorisée de votre commune est atteinte.")
    return reasons


def recommend(courier, form, base_url):
    exceptional = bool(form.get("exceptional"))
    reasons = can_recommend(courier, exceptional)
    if reasons:
        raise DomainError(" ".join(reasons))
    name = (form.get("candidate_name") or "").strip()[:120]
    email = clean_email(form.get("candidate_email"))
    phone = clean_phone(form.get("candidate_phone"), required=True)
    transport = form.get("transport_type") or "moto"
    if len(name) < 3 or transport not in rules.current()["transport"]:
        raise DomainError("Nom du candidat et moyen de transport requis.")
    if exceptional and len((form.get("justification") or "").strip()) < 20:
        raise DomainError("Une recommandation exceptionnelle doit être justifiée (20 caractères minimum).")
    if Session.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise Conflict("Cette personne possède déjà un compte.")
    if Session.scalar(select(Recommendation.id).where(func.lower(Recommendation.candidate_email) == email,
                                                      Recommendation.status.in_(("invited", "registered")))):
        raise Conflict("Une invitation est déjà en cours pour cette adresse.")
    month_ago = utcnow() - timedelta(days=30)
    if (Session.scalar(select(func.count()).select_from(Recommendation).where(
            Recommendation.recommending_courier_id == courier.id, Recommendation.created_at >= month_ago)) or 0) >= 5:
        raise DomainError("5 recommandations par mois au maximum.")
    rec = Recommendation(recommending_courier_id=courier.id, candidate_name=name, candidate_email=email,
                         candidate_phone=phone, transport_type=transport, commune_id=courier.commune_id,
                         exceptional=exceptional, review_note=(form.get("justification") or "").strip()[:1000])
    Session.add(rec)
    Session.flush()
    link = f"{base_url}/devenir-coursier?invitation={rec.id}&email={email}"
    mailer.send_email(email, "Invitation à rejoindre Y-Transit", "notification",
                      title=f"{courier.user.first_name or 'Un coursier'} vous recommande comme coursier Y-Transit",
                      body="Votre inscription sera examinée par l'exploitation (identité, pièces, zone).",
                      link=link, text=f"Inscription : {link}")
    emit("recommendation.created", rec.id, courier_id=courier.id, commune_id=courier.commune_id)
    return rec


def on_courier_verified(courier, actor=None):
    rec = Session.scalar(select(Recommendation).where(Recommendation.candidate_user_id == courier.user_id))
    if rec and rec.status in ("registered", "invited"):
        rec.status, rec.reviewed_by_id = "approved", getattr(actor, "id", None)
        rec_by = Session.get(Courier, rec.recommending_courier_id)
        if rec_by:
            notify(rec_by.user_id, "recommendation", "Recommandation validée",
                   f"{rec.candidate_name} a rejoint le réseau.", link="/coursier/recommandations")


def reject_recommendation(actor, rec_id, note):
    access.require(access.can_operate(actor), "Réservé à l'exploitation.")
    rec = Session.get(Recommendation, rec_id or "")
    if not rec or rec.status not in ("invited", "registered"):
        raise NotFound("Recommandation introuvable.")
    access.require_commune(actor, rec.commune_id)
    if len((note or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    rec.status, rec.review_note, rec.reviewed_by_id = "rejected", note.strip(), actor.id
    audit(actor, "recommendation.rejected", "recommendation", rec.id, reason=note)
    return rec


def expire_recommendations(days=30):
    n = 0
    for rec in Session.scalars(select(Recommendation).where(Recommendation.status == "invited",
                                                            Recommendation.created_at < utcnow() - timedelta(days=days))):
        rec.status = "expired"
        n += 1
    return n


def recommendations_of(courier_id):
    return Session.scalars(select(Recommendation).where(Recommendation.recommending_courier_id == courier_id)
                           .order_by(Recommendation.created_at.desc())).all()


def all_recommendations(user, limit=300):
    q = select(Recommendation).order_by(Recommendation.created_at.desc())
    scope = access.commune_ids_in_scope(user)
    if scope is not None:
        q = q.where(Recommendation.commune_id.in_(scope or {""}))
    return Session.scalars(q.limit(limit)).all()


def delivery_by_id(delivery_id):
    return Session.get(Delivery, delivery_id or "")


def _cfg():
    return current_app.config
