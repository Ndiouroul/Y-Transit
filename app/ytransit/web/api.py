"""API partenaires versionnée /api/v1 (README §17).

Enveloppe unique : {success, code, message, data, error, request_id}.
Authentification : « Authorization: Bearer <client_id>.<secret> » ; création de partenaires réservée au jeton de
plateforme. Idempotence : en-tête « Idempotency-Key » sur la création de livraison. Limite de débit par partenaire.
Isolation : toute ressource d'un autre partenaire est « introuvable ».
"""
import hmac
import time
import uuid

from flask import Blueprint, abort, current_app, g, jsonify, request
from sqlalchemy import select

from ..db import Session
from ..models import ApiRequestLog, Courier, Delivery, DeliverySegment
from ..services import couriers, deliveries, partners, payments, quality, webhooks
from ..utils import DomainError, NotFound
from .helpers import RateLimiter, client_ip

bp = Blueprint("api", __name__, url_prefix="/api/v1")
partner_limiter = RateLimiter("partner", limit=10_000, window=60)
anon_limiter = RateLimiter("api_anon", limit=60, window=60)


def _rid():
    if not getattr(g, "request_id", None):
        g.request_id = "req_" + uuid.uuid4().hex[:20]
    return g.request_id


def envelope(data=None, code="ok", message="", status=200):
    body = {"success": status < 400, "code": code, "message": message, "data": data, "error": None,
            "request_id": _rid()}
    return jsonify(body), status


def envelope_error(status, code, message, details=None):
    body = {"success": False, "code": code, "message": message, "data": None,
            "error": {"code": code, "message": message, "details": details or {}}, "request_id": _rid()}
    resp = jsonify(body)
    resp.status_code = status
    return resp


@bp.before_request
def authenticate():
    g.t0 = time.monotonic()
    _rid()
    g.partner = None
    public = request.endpoint in ("api.health", "api.provider_webhook", "api.create_partner", "api.metrics")
    if public:
        if anon_limiter.blocked(client_ip()):
            abort(429)
        anon_limiter.hit(client_ip())
        return None
    partner = partners.authenticate(request.headers.get("Authorization"))
    if not partner:
        if anon_limiter.blocked(client_ip()):
            abort(429)
        anon_limiter.hit(client_ip())
        return envelope_error(401, "unauthorized", "Identifiants partenaire invalides.")
    if partner.status != "active":
        return envelope_error(403, "partner_inactive", "Application partenaire suspendue ou révoquée.")
    if partner_limiter.count(partner.id) >= partner.rate_limit_per_min:
        return envelope_error(429, "rate_limited", "Limite de requêtes atteinte.")
    partner_limiter.hit(partner.id)
    g.partner = partner
    return None


@bp.after_request
def log_request(resp):
    resp.headers["X-Request-ID"] = _rid()
    resp.headers["Cache-Control"] = "no-store"
    try:
        Session.add(ApiRequestLog(request_id=_rid(), partner_id=getattr(g.get("partner"), "id", None),
                                  method=request.method, path=request.path[:160], status_code=resp.status_code,
                                  duration_ms=int((time.monotonic() - g.get("t0", time.monotonic())) * 1000)))
        Session.commit()
    except Exception:
        Session.rollback()
    return resp


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise DomainError("Corps JSON (objet) attendu.")
    return data


def perm(name):
    partners.require_permission(g.partner, name)


# ------------------------------------------------------------------ santé, plateforme
@bp.route("/health")
def health():
    Session.execute(select(1))
    return envelope({"status": "ok", "version": "v1"})


@bp.route("/metrics")
def metrics():
    """Exposition Prometheus (readme_cons §27) : jeton de service (YTRANSIT_SERVICE_TOKEN), jamais public."""
    import hmac
    from flask import Response
    from sqlalchemy import func, select
    from ..db import Session
    from ..models import OutboxEvent
    from ..services import platform
    expected = current_app.config.get("SERVICE_TOKEN") or ""
    given = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        return envelope_error(401, "unauthorized", "Jeton de service invalide.")
    lines = [f'ytransit_deliveries_total{{status="{st}"}} {n}' for st, n in
             Session.execute(select(Delivery.status, func.count()).group_by(Delivery.status))]
    lines.append(f"ytransit_outbox_events_total {Session.scalar(select(func.count()).select_from(OutboxEvent)) or 0}")
    return Response(platform.metrics(lines), mimetype="text/plain; version=0.0.4")


@bp.route("/partners", methods=["POST"])
def create_partner():
    """Enregistrement d'une application partenaire par la plateforme Cons (jeton de plateforme)."""
    expected = current_app.config.get("PLATFORM_TOKEN") or ""
    given = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    if not expected or not hmac.compare_digest(expected, given):
        return envelope_error(401, "unauthorized", "Jeton de plateforme invalide.")
    data = body()
    p, secret = partners.create(None, data.get("name"), data.get("contact_email"), data.get("permissions") or
                                list(partners.PERMISSIONS), data.get("rate_limit_per_min") or 120,
                                actor_type="platform")
    return envelope({"id": p.id, "client_id": p.client_id, "api_key": secret, "permissions": p.permissions},
                    "partner_created", "Conservez la clé : elle ne sera plus affichée.", 201)


@bp.route("/partners/me", methods=["GET", "PATCH"])
def partner_me():
    p = g.partner
    if request.method == "PATCH":
        partners.update(None, p.id, body(), self_service=True)
    return envelope({"id": p.id, "name": p.name, "client_id": p.client_id, "status": p.status,
                     "permissions": p.permissions, "rate_limit_per_min": p.rate_limit_per_min,
                     "contact_email": p.contact_email})


@bp.route("/permissions")
def permissions():
    return envelope({"granted": g.partner.permissions, "available": partners.PERMISSIONS})


# ------------------------------------------------------------------ livraisons
@bp.route("/deliveries/estimate", methods=["POST"])
def estimate():
    perm("deliveries:create")
    return envelope(deliveries.estimate(g.partner, body()))


@bp.route("/deliveries", methods=["POST"])
def create_delivery():
    perm("deliveries:create")
    d, created = deliveries.create(g.partner, body(), request.headers.get("Idempotency-Key"))
    Session.commit()
    return envelope(deliveries.serialize(d, for_partner=True), "delivery_created" if created else "idempotent_replay",
                    "Livraison enregistrée." if created else "Requête déjà traitée.", 201 if created else 200)


@bp.route("/deliveries")
def list_deliveries():
    perm("deliveries:read")
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(100, int(request.args.get("per_page", 50))))
    except ValueError:
        raise DomainError("Pagination invalide.")
    status = request.args.get("status")
    rows = deliveries.search(partner=g.partner, status=status.upper() if status else None,
                             q=request.args.get("q"), limit=size, offset=(page - 1) * size)
    return envelope({"items": [deliveries.serialize(d, for_partner=True) for d in rows], "page": page,
                     "per_page": size})


@bp.route("/deliveries/<delivery_id>")
def get_delivery(delivery_id):
    perm("deliveries:read")
    return envelope(deliveries.serialize(deliveries.get_for_partner(g.partner, delivery_id), for_partner=True))


@bp.route("/deliveries/<delivery_id>/status")
def delivery_status(delivery_id):
    perm("deliveries:read")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    return envelope({"id": d.id, "status": deliveries.webhook_status(d.status), "internal_status": d.status,
                     "label": deliveries.LABELS.get(d.status)})


@bp.route("/deliveries/<delivery_id>/history")
def delivery_history(delivery_id):
    perm("deliveries:read")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    return envelope([{"at": e.created_at.isoformat() + "Z", "from": deliveries.webhook_status(e.old_status)
                      if e.old_status else None, "to": deliveries.webhook_status(e.new_status),
                      "internal": e.new_status, "actor_type": e.actor_type, "reason": e.reason}
                     for e in deliveries.history(d)])


@bp.route("/deliveries/<delivery_id>/tracking")
def delivery_tracking(delivery_id):
    perm("deliveries:read")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    return envelope({"status": deliveries.webhook_status(d.status),
                     "points": [{"lat": p.lat, "lng": p.lng, "at": p.created_at.isoformat() + "Z",
                                 "milestone": p.milestone or None} for p in deliveries.tracking(d)]})


@bp.route("/deliveries/<delivery_id>/courier")
def delivery_courier(delivery_id):
    perm("couriers:read")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    seg = deliveries.current_segment(d) or (d.segments[-1] if d.segments else None)
    if not seg or not seg.courier_id:
        raise NotFound("Aucun coursier affecté.")
    return envelope(couriers.public_profile(Session.get(Courier, seg.courier_id)))


@bp.route("/deliveries/<delivery_id>/cancel", methods=["POST"])
def cancel_delivery(delivery_id):
    perm("deliveries:cancel")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    reason = (request.get_json(silent=True) or {}).get("reason") or ""
    d = deliveries.cancel(d, "partner", g.partner.id, reason)
    return envelope(deliveries.serialize(d, for_partner=True), "delivery_cancelled")


@bp.route("/deliveries/<delivery_id>/rating", methods=["POST"])
def rate_delivery(delivery_id):
    perm("ratings:create")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    data = body()
    r = quality.rate(d, data.get("score"), data.get("comment"), "partner")
    return envelope({"id": r.id, "score": r.score, "status": r.status}, "rating_created", status=201)


@bp.route("/deliveries/<delivery_id>/dispute", methods=["POST"])
def dispute_delivery(delivery_id):
    perm("deliveries:read")
    d = deliveries.get_for_partner(g.partner, delivery_id)
    reason = str(body().get("reason") or "").strip()
    if len(reason) < 10:
        raise DomainError("Décrivez le litige (10 caractères minimum).")
    inc = deliveries.dispute(g.partner, d, reason)
    return envelope({"incident_id": inc.id}, "dispute_opened", status=201)


@bp.route("/couriers/<courier_id>/public-profile")
def courier_profile(courier_id):
    """Seulement pour un coursier ayant pris en charge une livraison de CE partenaire."""
    perm("couriers:read")
    linked = Session.scalar(select(DeliverySegment.id).join(Delivery, Delivery.id == DeliverySegment.delivery_id)
                            .where(Delivery.partner_id == g.partner.id, DeliverySegment.courier_id == courier_id)
                            .limit(1))
    if not linked:
        raise NotFound("Coursier introuvable.")
    return envelope(couriers.public_profile(Session.get(Courier, courier_id)))


# ------------------------------------------------------------------ webhooks
@bp.route("/webhooks", methods=["GET", "POST"])
def webhooks_list():
    perm("webhooks:manage")
    if request.method == "POST":
        data = body()
        wh, secret = partners.add_webhook(g.partner, data.get("url"), data.get("events"))
        return envelope({"id": wh.id, "url": wh.url, "events": wh.events, "secret": secret}, "webhook_created",
                        "Conservez le secret de signature : il ne sera plus affiché.", 201)
    return envelope([{"id": w.id, "url": w.url, "events": w.events or list(partners.WEBHOOK_EVENTS)}
                     for w in partners.webhooks(g.partner)])


@bp.route("/webhooks/<webhook_id>", methods=["DELETE"])
def webhook_delete(webhook_id):
    perm("webhooks:manage")
    partners.remove_webhook(g.partner, webhook_id)
    return envelope(None, "webhook_deleted")


@bp.route("/webhooks/deliveries")
def webhook_deliveries():
    perm("webhooks:manage")
    return envelope([{"event_id": w.event_id, "type": w.event_type, "status": w.status, "attempts": w.attempts,
                      "last_status_code": w.last_status_code, "created_at": w.created_at.isoformat() + "Z"}
                     for w in webhooks.history(g.partner.id, 100)])


@bp.route("/webhooks/events")
def webhook_events():
    return envelope(partners.WEBHOOK_EVENTS)


# ------------------------------------------------------------------ confirmations des opérateurs de paiement
@bp.route("/payments/<provider>/webhook", methods=["POST"])
def provider_webhook(provider):
    if provider not in ("wave", "orange_money"):
        abort(404)
    raw = request.get_data(cache=True)
    pay = payments.provider_webhook(provider, raw, request.headers.get("X-Signature"),
                                    request.get_json(silent=True) or {})
    return envelope({"reference": pay.reference, "status": pay.status})
