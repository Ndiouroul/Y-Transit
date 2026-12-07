"""Pages publiques : accueil, devenir coursier, évaluation d'une livraison, fichiers privés contrôlés, santé."""
from flask import Blueprint, abort, current_app, g, render_template, request, send_file
from sqlalchemy import func, select

from ..db import Session
from ..models import Commune, Courier, Delivery, Partner
from ..services import access, quality, storage
from ..utils import DomainError
from .helpers import auth_limiter, client_ip

bp = Blueprint("public", __name__)


@bp.route("/")
def home():
    stats = {"communes": Session.scalar(select(func.count()).select_from(Commune).where(Commune.active.is_(True))) or 0,
             "couriers": Session.scalar(select(func.count()).select_from(Courier).where(
                 Courier.verification_status == "verified")) or 0,
             "delivered": Session.scalar(select(func.count()).select_from(Delivery).where(
                 Delivery.status == "DELIVERED")) or 0,
             "partners": Session.scalar(select(func.count()).select_from(Partner).where(
                 Partner.status == "active")) or 0}
    from ..services import rules
    return render_template("public/home.html", stats=stats, packages=rules.packages(),
                           open_communes=Session.scalars(select(Commune).where(Commune.recruitment_open.is_(True))
                                                         .order_by(Commune.name)).all(), body_class="landing")


@bp.route("/evaluer/<delivery_id>/<token>", methods=["GET", "POST"])
def rate(delivery_id, token):
    """Évaluation par lien signé à usage unique (§14.4)."""
    d = Session.get(Delivery, delivery_id)
    if not d:
        abort(404)
    done = False
    if request.method == "POST":
        auth_limiter.check(f"rate:{client_ip()}")
        quality.rate(d, request.form.get("score"), request.form.get("comment"), "link", token)
        done = True
    elif not d.rating_token_hash:
        done = True
    return render_template("public/rate.html", delivery=d, done=done)


@bp.route("/fichiers/<path:key>")
def media(key):
    """Pièces justificatives : jamais publiques. Le coursier propriétaire ou l'exploitation habilitée seulement."""
    user = g.get("user")
    if not user or ".." in key:
        abort(404)
    parts = key.split("/")
    if len(parts) < 3 or parts[0] != "couriers":
        abort(404)
    courier = Session.get(Courier, parts[1])
    if not courier:
        abort(404)
    own = user.courier and user.courier.id == courier.id
    if not own and not (access.can_operate(user) and access.covers_commune(user, courier.commune_id)):
        abort(404)
    if key not in (courier.documents or {}).values():
        abort(404)
    try:
        stream, mimetype = storage.open_stream(key)
    except (DomainError, FileNotFoundError):
        abort(404)
    if stream is None:
        abort(404)
    resp = send_file(stream, mimetype=mimetype)
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["Content-Disposition"] = "inline"
    return resp


@bp.route("/media/t/<path:key>")
def media_signed(key):
    """Accès temporaire à UN fichier pour le serveur GPU (readme_cons §11.5) : lien signé, expirant, sans session."""
    from ..socle import medialink
    if ".." in key or not medialink.check(current_app.config["SECRET_KEY"], key, request.args.get("exp"),
                                          request.args.get("sig")):
        abort(404)
    try:
        stream, mimetype = storage.open_stream(key)
    except (DomainError, FileNotFoundError):
        abort(404)
    if stream is None:
        abort(404)
    resp = send_file(stream, mimetype=mimetype)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.route("/sante")
def health():
    Session.execute(select(1))
    return {"status": "ok"}
