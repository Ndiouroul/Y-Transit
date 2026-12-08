"""API de l'application Y-Transit (front-end Vue, application mobile) : /api/app.

Même enveloppe que l'API partenaires ({success, code, message, data, error, request_id}). Authentification par
jeton « Authorization: Bearer <jeton> » délivré à la connexion : il est lié à un appareil (LoginSession,
révocable) et au mot de passe (changer le mot de passe invalide tous les jetons). Aucune logique métier ici :
tout passe par les services (identity, couriers, dispatch, deliveries…).
"""
from flask import Blueprint, abort, current_app, g, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select

from ..db import Session
from ..models import Commune, DeliverySegment, Notification, Partner, Sector, User
from ..services import access, couriers, deliveries, dispatch, identity, quotas
from ..utils import DomainError, Forbidden, NotFound, utcnow
from .api import envelope
from .helpers import auth_limiter, availability_limiter, client_ip, login_account_limiter, login_ip_limiter

bp = Blueprint("app_api", __name__, url_prefix="/api/app")
TOKEN_DAYS = 30


# ------------------------------------------------------------------ jetons
def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="ytransit-app-token")


def issue_token(user):
    s = identity.open_session(user, client_ip(), request.headers.get("User-Agent"))
    return _serializer().dumps({"u": user.id, "s": s.id, "p": user.password_hash[-16:]})


def user_from_token(raw):
    """Utilisateur du jeton, ou None (jeton expiré, appareil révoqué, mot de passe changé, compte inactif)."""
    try:
        data = _serializer().loads(raw, max_age=TOKEN_DAYS * 86400)
    except BadSignature:
        return None, None
    user = Session.get(User, data.get("u") or "")
    if not user or user.state not in ("active", "active_incomplete") or not user.password_hash \
            or data.get("p") != user.password_hash[-16:] or not identity.session_valid(data.get("s"), user.id):
        return None, None
    return user, data.get("s")


@bp.before_request
def authenticate():
    g.app_sid = None
    header = request.headers.get("Authorization") or ""
    if header.startswith("Bearer "):
        user, sid = user_from_token(header[7:].strip())
        if user:
            g.user, g.app_sid = user, sid


def _json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _form():
    return request.form if request.form else _json()


def _user():
    if not g.get("user"):
        abort(401)
    return g.user


def _courier():
    c = _user().courier
    if not c:
        raise Forbidden("Espace réservé aux coursiers.")
    return c


def _operational(c):
    if c.user.state != "active" or c.verification_status != "verified":
        raise Forbidden("Votre profil doit être complet et vérifié par l'exploitation.")


def _staff():
    u = _user()
    if not access.can_operate(u):
        raise Forbidden("Réservé à l'exploitation.")
    return u


def front_url():
    return (current_app.config.get("FRONTEND_BASE_URL") or current_app.config.get("PUBLIC_BASE_URL")
            or request.url_root).rstrip("/")


def _doc_url(key):
    if not key or key == "demo":
        return ""
    from ..socle import medialink
    return medialink.url("", "/media/t", current_app.config["SECRET_KEY"], key, ttl=1800)


# ------------------------------------------------------------------ sérialisation
def user_json(u):
    c = u.courier
    return {"id": u.id, "pseudo": u.pseudo, "email": u.email, "first_name": u.first_name, "last_name": u.last_name,
            "phone": u.phone, "address": u.address, "state": u.state, "is_staff": access.is_staff(u), "can_operate": access.can_operate(u),
            "roles": sorted(access.role_names(u)), "courier": bool(c),
            "unread": Session.scalar(select(Notification.id).where(Notification.user_id == u.id,
                                                                   Notification.read_at.is_(None)).limit(1)) is not None}


def courier_json(c, full=True):
    u = c.user
    data = {"id": c.id, "number": c.number, "name": f"{u.first_name} {u.last_name}".strip(), "pseudo": u.pseudo,
            "email": u.email, "phone": u.phone, "account_state": u.state,
            "commune": {"id": c.commune_id, "name": c.commune.name if c.commune else ""},
            "transport_type": c.transport_type, "transport_label": couriers.TRANSPORTS.get(c.transport_type, ""),
            "max_load_kg": c.max_load_kg, "public_bio": c.public_bio, "status": c.status,
            "status_label": couriers.STATUS_LABELS.get(c.status, c.status),
            "verification_status": c.verification_status, "verification_note": c.verification_note,
            "missing_documents": couriers.missing_documents(c),
            "documents": {k: bool(v) for k, v in (c.documents or {}).items()},
            "sectors": [s.sector_id for s in c.sectors], "joined_at": c.joined_at.isoformat() if c.joined_at else None,
            "address": u.address, "queue_position": couriers.queue_position(c),
            "papers": {"level": couriers.papers_level(c), "missing": couriers.missing_papers(c),
                       "max_value": couriers.max_delivery_value(c), "note": c.papers_note,
                       "required": [couriers.DOCUMENT_KINDS[k] for k in couriers.required_papers(c)]},
            "experiences": [couriers.experience_json(e) for e in c.experiences],
            "trainings": [couriers.training_json(t) for t in c.trainings]}
    if full:
        sanction = couriers.blocking_sanction(c.id)
        s = quotas.summary(c) if c.verification_status == "verified" else None
        data.update({
            "sanction": {"type": sanction.sanction_type, "reason": sanction.reason} if sanction else None,
            "quota": {"package": (s["package"] or {}).get("name") if s and s["package"] else None,
                      "quota": s["quota"], "consumed": s["consumed"], "monthly_remaining": s["monthly_remaining"],
                      "compensation": s["compensation_available"], "direct_offers": s["direct_offers"]} if s else None,
            "active_segments": [segment_json(x) for x in deliveries.courier_active_segments(c)]})
    return data


def _place(p, contact=True):
    p = p or {}
    out = {"name": p.get("name") or "", "address": p.get("address") or "", "lat": p.get("lat"), "lng": p.get("lng"),
           "instructions": p.get("instructions") or ""}
    if contact:
        out.update({"contact_name": p.get("contact_name") or "", "contact_phone": p.get("contact_phone") or ""})
    return out


def segment_json(seg, detail=False):
    d = seg.delivery
    last = seg.sequence == max(s.sequence for s in d.segments)
    data = {"id": seg.id, "sequence": seg.sequence, "segments": len(d.segments), "status": seg.status,
            "delivery_number": d.number, "delivery_status": d.status,
            "delivery_status_label": deliveries.LABELS.get(d.status, d.status),
            "origin": _place(seg.origin, detail), "destination": _place(seg.destination, detail),
            "distance_km": round(seg.distance_km or 0, 1), "duration_min": seg.estimated_duration_min, "last": last,
            "assigned_at": seg.assigned_at.isoformat() if seg.assigned_at else None,
            "completed_at": seg.completed_at.isoformat() if seg.completed_at else None}
    if detail:
        parcel = d.parcel or {}
        data.update({"parcel": {"count": parcel.get("count"), "weight_kg": parcel.get("weight_kg"),
                                "fragile": parcel.get("fragile"), "description": parcel.get("description") or ""},
                     "cod": float(d.cod_amount) if d.cod_amount and last else 0,
                     "relay_code": deliveries.relay_code_for(seg.courier, seg.id)
                     if seg.status == "handover_pending" and seg.courier else None})
    return data


# ------------------------------------------------------------------ configuration et authentification
@bp.route("/config")
def config():
    return envelope({"communes": [{"id": c.id, "name": c.name, "code": c.code} for c in identity.open_communes()],
                     "transports": couriers.TRANSPORTS, "documents": couriers.DOCUMENT_KINDS,
                     "statuses": couriers.STATUS_LABELS,
                     "console_url": current_app.config.get("CONSOLE_URL") or "/gestion"})


@bp.route("/auth/login", methods=["POST"])
def login():
    d = _json()
    ip = client_ip()
    key = f"{ip}:{str(d.get('identifier') or '').strip().lower()[:120]}"
    if login_ip_limiter.blocked(ip) or login_account_limiter.blocked(key):
        abort(429)
    try:
        user = identity.authenticate(d.get("identifier"), d.get("password"))
    except DomainError:
        login_ip_limiter.hit(ip)
        login_account_limiter.hit(key)
        raise
    login_account_limiter.reset(key)
    return envelope({"token": issue_token(user), "user": user_json(user)})


@bp.route("/auth/logout", methods=["POST"])
def logout():
    if g.get("user") and g.app_sid:
        try:
            identity.revoke_session(g.user, g.app_sid)
        except DomainError:
            pass
    return envelope({"ok": True})


@bp.route("/auth/availability")
def availability():
    """Disponibilité du pseudo et/ou de l'email, vérifiée pendant la saisie."""
    availability_limiter.check(client_ip())
    return envelope(identity.availability(request.args.get("pseudo"), request.args.get("email")))


@bp.route("/auth/signup", methods=["POST"])
def signup():
    """Étape 1 : pseudo + email (vérifiés disponibles) → lien de validation envoyé par email."""
    auth_limiter.check(f"signup:{client_ip()}")
    d = _json()
    user = identity.start_signup(d.get("pseudo"), d.get("email"), front_url())
    return envelope({"sent": True, "email": user.email}, status=201)


@bp.route("/auth/activation/<token>")
def activation_info(token):
    """Le lien est valide : on affiche le formulaire de finalisation (pseudo réservé, email validé à l'envoi)."""
    _, user = identity.get_activation(token)
    is_courier = not user.roles
    rec = identity._invitation_for(user.email) if is_courier else None
    return envelope({"email": user.email, "pseudo": user.pseudo or "", "needs_pseudo": not user.pseudo,
                     "first_name": user.first_name, "last_name": user.last_name, "courier": is_courier,
                     "invited_commune": rec.commune_id if rec else None, "regions": identity.geo_tree()})


@bp.route("/auth/activation/<token>", methods=["POST"])
def activation(token):
    """Étape 2 : l'email est validé et l'inscription finalisée (nom, prénom, adresse, commune, téléphone…)."""
    auth_limiter.check(f"activate:{client_ip()}")
    user = identity.complete_signup(token, _json())
    Session.flush()
    return envelope({"token": issue_token(user), "user": user_json(user)})


@bp.route("/auth/activation/resend", methods=["POST"])
def activation_resend():
    auth_limiter.check(f"resend:{client_ip()}")
    d = _json()
    if d.get("token"):
        identity.resend_from_token(d["token"], front_url())
    else:
        identity.resend_by_email(d.get("email"), front_url())
    return envelope({"sent": True})


@bp.route("/auth/password/forgot", methods=["POST"])
def forgot():
    auth_limiter.check(f"reset:{client_ip()}")
    identity.request_password_reset(_json().get("identifier"), front_url())
    return envelope({"sent": True})


@bp.route("/auth/password/reset/<token>", methods=["POST"])
def reset(token):
    auth_limiter.check(f"reset-do:{client_ip()}")
    d = _json()
    identity.reset_password(token, d.get("password"), d.get("password2"))
    return envelope({"ok": True})


@bp.route("/me")
def me():
    return envelope(user_json(_user()))


@bp.route("/me/password", methods=["POST"])
def change_password():
    d = _json()
    u = _user()
    identity.change_password(u, d.get("current"), d.get("password"), d.get("password2"))
    Session.flush()
    return envelope({"token": issue_token(u)})


@bp.route("/notifications")
def notifications():
    q = select(Notification).where(Notification.user_id == _user().id)
    return envelope([{"id": n.id, "title": n.title, "body": n.body, "link": n.link, "read": bool(n.read_at),
                      "at": n.created_at.isoformat()} for n in
                     Session.scalars(q.order_by(Notification.created_at.desc()).limit(100))])


@bp.route("/notifications/read", methods=["POST"])
def notifications_read():
    for n in Session.scalars(select(Notification).where(Notification.user_id == _user().id,
                                                        Notification.read_at.is_(None))):
        n.read_at = utcnow()
    return envelope({"ok": True})


# ------------------------------------------------------------------ espace coursier
@bp.route("/courier")
def courier_home():
    c = _courier()
    if c.verification_status == "verified" and c.status not in ("INACTIVE", "SUSPENDED"):
        quotas.ensure_classic(c)
    sectors = Session.scalars(select(Sector).where(Sector.commune_id == c.commune_id).order_by(Sector.name)).all()
    return envelope({**courier_json(c), "available_sectors": [{"id": s.id, "name": s.name} for s in sectors]})


@bp.route("/courier/profile", methods=["POST"])
def courier_profile():
    c = _courier()
    missing = couriers.complete_profile(c, _form(), request.files)
    return envelope({**courier_json(c), "missing_documents": missing})


@bp.route("/courier/profile/<kind>", methods=["POST"])
def courier_entry_add(kind):
    """Ajouter une expérience ou une formation au profil."""
    c = _courier()
    if kind == "experiences":
        couriers.save_experience(c, _json())
    elif kind == "trainings":
        couriers.save_training(c, _json())
    else:
        abort(404)
    return envelope(courier_json(c, full=False), status=201)


@bp.route("/courier/profile/<kind>/<entry_id>", methods=["PATCH", "DELETE"])
def courier_entry_edit(kind, entry_id):
    c = _courier()
    if kind not in ("experiences", "trainings"):
        abort(404)
    if request.method == "DELETE":
        couriers.delete_entry(c, kind, entry_id)
    elif kind == "experiences":
        couriers.save_experience(c, _json(), entry_id)
    else:
        couriers.save_training(c, _json(), entry_id)
    return envelope(courier_json(c, full=False))


@bp.route("/courier/status", methods=["POST"])
def courier_status():
    c = _courier()
    _operational(c)
    c = couriers.declare(c, _json().get("wanted"), _user())
    return envelope(courier_json(c))


@bp.route("/courier/offer")
def courier_offer():
    """Interrogé toutes les quelques secondes : l'affichage de l'offre vaut présentation (preuve horodatée)."""
    c = _courier()
    offer = dispatch.pending_offer(c) if c.verification_status == "verified" else None
    data = {"status": c.status, "status_label": couriers.STATUS_LABELS.get(c.status), "offer": None}
    if offer:
        try:
            offer = dispatch.present(c, offer.id, {"channel": "app", "ip": client_ip(),
                                                   "agent": request.headers.get("User-Agent", "")})
        except DomainError as exc:
            Session.commit()  # l'expiration « non présentée » est conservée
            data["message"] = str(exc)
            return envelope(data)
        d, seg = offer.delivery, Session.get(DeliverySegment, offer.segment_id)
        parcel = d.parcel or {}
        data["offer"] = {
            "id": offer.id, "number": d.number, "type": deliveries.TYPES.get(d.delivery_type),
            "origin": seg.origin.get("address"), "destination": seg.destination.get("address"),
            "distance_km": round(seg.distance_km or 0, 1), "duration_min": seg.estimated_duration_min,
            "weight_kg": parcel.get("weight_kg"), "fragile": parcel.get("fragile"),
            "cod": float(d.cod_amount) if d.cod_amount else 0, "relay": seg.sequence > 1 or len(d.segments) > 1,
            "seconds_left": max(0, int((offer.expires_at - utcnow()).total_seconds())),
            "source": quotas.SOURCES.get(offer.quota_source)}
        data["status_label"] = couriers.STATUS_LABELS["OFFER_PENDING"]
    return envelope(data)


@bp.route("/courier/offers/<offer_id>/accept", methods=["POST"])
def offer_accept(offer_id):
    offer = dispatch.accept(_courier(), offer_id)
    return envelope({"segment_id": offer.segment_id})


@bp.route("/courier/offers/<offer_id>/reject", methods=["POST"])
def offer_reject(offer_id):
    dispatch.reject(_courier(), offer_id, _json().get("reason"))
    return envelope({"ok": True})


def _my_segment(segment_id):
    seg = Session.get(DeliverySegment, segment_id)
    if not seg or seg.courier_id != _courier().id:
        raise NotFound("Course introuvable.")
    return seg


@bp.route("/courier/segments/<segment_id>")
def segment(segment_id):
    return envelope(segment_json(_my_segment(segment_id), detail=True))


STEPS = ("arrive_pickup", "pickup", "arrive", "deliver", "fail")


@bp.route("/courier/segments/<segment_id>/<step>", methods=["POST"])
def segment_step(segment_id, step):
    c, d = _courier(), _json()
    _my_segment(segment_id)
    pos = (d.get("lat"), d.get("lng"))
    if step == "arrive_pickup":
        deliveries.arrive_pickup(c, segment_id, *pos)
    elif step == "pickup":
        deliveries.pickup(c, segment_id, d.get("code"), *pos)
    elif step == "arrive":
        deliveries.arrive_destination(c, segment_id, *pos)
    elif step == "deliver":
        deliveries.deliver(c, segment_id, d.get("code"), d.get("recipient"), d.get("cod_collected") or None, *pos)
    elif step == "fail":
        deliveries.fail(c, segment_id, d.get("reason"))
    else:
        raise NotFound("Étape inconnue.")
    Session.flush()
    return envelope(segment_json(Session.get(DeliverySegment, segment_id), detail=True))


@bp.route("/courier/position", methods=["POST"])
def position():
    c, d = _courier(), _json()
    segs = deliveries.courier_active_segments(c)
    if segs:
        deliveries.track(c, segs[0].id, d.get("lat"), d.get("lng"))
    elif c.status == "AVAILABLE":
        couriers.update_position(c, d.get("lat"), d.get("lng"))
    return envelope({"ok": True})


@bp.route("/courier/history")
def history():
    c = _courier()
    return envelope({"segments": [segment_json(s) for s in deliveries.courier_history(c, 200)],
                     "availability": [{"from": a.previous_status, "to": a.new_status,
                                       "at": a.start_at.isoformat() if a.start_at else None, "reason": a.reason}
                                      for a in couriers.availability_history(c.id, 60)]})


# ------------------------------------------------------------------ exploitation (essais : recrutement, vérification)
@bp.route("/staff/communes")
def staff_communes():
    u = _staff()
    scope = access.commune_ids_in_scope(u)
    q = select(Commune).where(Commune.active.is_(True)).order_by(Commune.name)
    rows = [c for c in Session.scalars(q) if scope is None or c.id in scope]
    return envelope([{"id": c.id, "name": c.name, "code": c.code, "recruitment_open": c.recruitment_open,
                      "density_limit": c.density_limit, "active_couriers": couriers.active_count(c.id)}
                     for c in rows])


@bp.route("/staff/communes/<commune_id>/recruitment", methods=["POST"])
def staff_recruitment(commune_id):
    from ..services import geo
    c = geo.set_recruitment(_staff(), commune_id, bool(_json().get("open")), _json().get("reason") or "")
    return envelope({"id": c.id, "recruitment_open": c.recruitment_open})


@bp.route("/staff/couriers")
def staff_couriers():
    u = _staff()
    rows = couriers.search(u, q=request.args.get("q"), verification=request.args.get("verification") or None,
                           limit=200)
    return envelope([courier_json(c, full=False) for c in rows])


@bp.route("/staff/waitlist")
def staff_waitlist():
    """Liste d'attente : zones (livraisons sans coursier d'abord) et inscrits du plus ancien au plus récent."""
    u = _staff()
    a = request.args
    rows = couriers.waitlist(u, region_id=a.get("region") or None, department_id=a.get("department") or None,
                             commune_id=a.get("commune") or None)
    out = []
    for c in rows:
        out.append({**courier_json(c, full=False), "rank_in_commune": couriers.queue_position(c),
                    "complete": not couriers.missing_documents(c) and c.user.state == "active",
                    "department": c.commune.department.name if c.commune else "",
                    "region": c.commune.department.region.name if c.commune else ""})
    return envelope({"zones": couriers.waitlist_zones(u), "couriers": out, "regions": identity.geo_tree()})


@bp.route("/staff/couriers/<courier_id>")
def staff_courier(courier_id):
    u = _staff()
    c = couriers.get(courier_id)
    access.require_commune(u, c.commune_id)
    return envelope({**courier_json(c, full=False),
                     "document_urls": {k: _doc_url(v) for k, v in (c.documents or {}).items()},
                     "document_labels": couriers.DOCUMENT_KINDS, "ai_review": c.ai_review or {}})


@bp.route("/staff/couriers/<courier_id>/verify", methods=["POST"])
def staff_verify(courier_id):
    d = _json()
    c = couriers.verify(_staff(), courier_id, d.get("decision"), d.get("note") or "")
    return envelope(courier_json(c, full=False))


@bp.route("/staff/couriers/<courier_id>/papers", methods=["POST"])
def staff_papers(courier_id):
    """Vérification des papiers : ouvre les livraisons de plus grande valeur."""
    d = _json()
    c = couriers.verify_papers(_staff(), courier_id, d.get("decision"), d.get("note") or "")
    return envelope(courier_json(c, full=False))


@bp.route("/staff/test-delivery", methods=["POST"])
def staff_test_delivery():
    """Livraison d'essai (exploitation) : passe par le même circuit qu'une demande partenaire, pour vérifier la
    distribution des offres aux coursiers disponibles d'une commune."""
    u = _staff()
    from ..services import partners
    d = _json()
    commune = Session.get(Commune, d.get("commune_id") or "")
    if not commune:
        raise DomainError("Commune invalide.")
    access.require_commune(u, commune.id)
    partner = Session.scalar(select(Partner).where(Partner.name == "Essais exploitation"))
    if not partner:
        partner, _key = partners.create(None, "Essais exploitation", "", list(partners.PERMISSIONS),
                                        actor_type="platform")
        Session.flush()
    lat, lng = commune.center_lat or 14.69, commune.center_lng or -17.44
    import secrets
    stamp = utcnow().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(2).upper()
    body = {"external_reference": f"ESSAI-{stamp}",
            "pickup": {"name": "Point de retrait (essai)", "address": d.get("pickup_address") or f"Centre, {commune.name}",
                       "commune_code": commune.code, "lat": lat, "lng": lng,
                       "contact_name": "Expéditeur essai", "contact_phone": "+221770000000"},
            "dropoff": {"name": "Destinataire (essai)", "address": d.get("dropoff_address") or f"Quartier, {commune.name}",
                        "commune_code": commune.code, "lat": lat + 0.008, "lng": lng + 0.006,
                        "contact_name": "Destinataire essai", "contact_phone": "+221770000001"},
            "parcel": {"count": 1, "description": "Colis d'essai", "weight_kg": float(d.get("weight_kg") or 2),
                       "declared_value": d.get("declared_value") or 0}}
    delivery, _ = deliveries.create(partner, body)
    Session.flush()
    return envelope({"id": delivery.id, "number": delivery.number, "status": delivery.status,
                     "status_label": deliveries.LABELS.get(delivery.status), "pickup_code": delivery.pickup_code,
                     "delivery_code": delivery.delivery_code, "failure_reason": delivery.failure_reason or ""},
                    status=201)


@bp.route("/staff/deliveries")
def staff_deliveries():
    u = _staff()
    rows = deliveries.search(user=u, limit=50)
    return envelope([{"id": d.id, "number": d.number, "status": d.status,
                      "status_label": deliveries.LABELS.get(d.status, d.status),
                      "pickup": (d.pickup or {}).get("address"), "dropoff": (d.dropoff or {}).get("address"),
                      "pickup_code": d.pickup_code if d.external_reference.startswith("ESSAI-") else None,
                      "delivery_code": d.delivery_code if d.external_reference.startswith("ESSAI-") else None,
                      "created_at": d.created_at.isoformat() if d.created_at else None}
                     for d in rows])

