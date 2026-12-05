"""Espace coursier (README §4, §6, §9–§12, §14) : disponibilité, offres, courses, quotas, packages, paiements."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select

from ..db import Session
from ..models import DeliverySegment, DirectOffersTransaction, Notification, Sector, UpgradeProposal
from ..services import (compensation, couriers, deliveries, dispatch, groups, payments, performance, quality,
                        quotas, rules)
from ..utils import DomainError, utcnow
from .helpers import base_url, client_ip, courier_required

bp = Blueprint("courier", __name__, url_prefix="/coursier")


def me():
    return g.user.courier


def _operational():
    c = me()
    if g.user.state != "active" or c.verification_status != "verified":
        flash("Votre profil doit être complet et vérifié par l'exploitation.", "info")
        return redirect(url_for("courier.profile"))
    return None


@bp.route("/")
@courier_required
def home():
    blocked = _operational()
    if blocked:
        return blocked
    c = me()
    if c.status not in ("INACTIVE", "SUSPENDED"):
        quotas.ensure_classic(c)
    return render_template("courier/home.html", courier=c, summary=quotas.summary(c),
                           segments=deliveries.courier_active_segments(c), STATUS=couriers.STATUS_LABELS,
                           sanction=couriers.blocking_sanction(c.id),
                           proposals=Session.scalars(select(UpgradeProposal).where(
                               UpgradeProposal.courier_id == c.id, UpgradeProposal.status == "proposed")).all())


@bp.route("/statut", methods=["POST"])
@courier_required
def set_status():
    couriers.declare(me(), request.form.get("wanted"), g.user)
    flash("Statut mis à jour.", "success")
    return redirect(url_for("courier.home"))


# ------------------------------------------------------------------ offres (interrogées par le navigateur)
@bp.route("/offre/courante")
@courier_required
def current_offer():
    """Interrogé toutes les quelques secondes : l'affichage de l'offre vaut présentation (preuve horodatée)."""
    c = me()
    offer = dispatch.pending_offer(c)
    data = {"status": c.status, "status_label": couriers.STATUS_LABELS.get(c.status), "offer": None}
    if offer:
        try:
            offer = dispatch.present(c, offer.id, {"channel": "web", "ip": client_ip(),
                                                   "agent": request.headers.get("User-Agent", "")})
        except DomainError as exc:
            Session.commit()  # l'expiration « non présentée » est conservée
            data["message"] = str(exc)
            return jsonify(data)
        d, seg = offer.delivery, Session.get(DeliverySegment, offer.segment_id)
        data["offer"] = {
            "id": offer.id, "number": d.number, "type": deliveries.TYPES.get(d.delivery_type),
            "origin": seg.origin.get("address"), "destination": seg.destination.get("address"),
            "distance_km": seg.distance_km, "duration_min": seg.estimated_duration_min,
            "weight_kg": (d.parcel or {}).get("weight_kg"), "fragile": (d.parcel or {}).get("fragile"),
            "cod": str(d.cod_amount) if d.cod_amount else None, "relay": seg.sequence > 1 or len(d.segments) > 1,
            "seconds_left": max(0, int((offer.expires_at - utcnow()).total_seconds())),
            "source": quotas.SOURCES.get(offer.quota_source)}
        data["status_label"] = couriers.STATUS_LABELS["OFFER_PENDING"]
    return jsonify(data)


@bp.route("/offre/<offer_id>/<action>", methods=["POST"])
@courier_required
def answer_offer(offer_id, action):
    if action == "accepter":
        offer = dispatch.accept(me(), offer_id)
        flash("Course acceptée : rendez-vous au point de retrait.", "success")
        return redirect(url_for("courier.course", segment_id=offer.segment_id))
    if action == "refuser":
        dispatch.reject(me(), offer_id, request.form.get("reason"))
        flash("Offre refusée.", "info")
        return redirect(url_for("courier.home"))
    abort(404)


# ------------------------------------------------------------------ courses
@bp.route("/course/<segment_id>")
@courier_required
def course(segment_id):
    seg = Session.get(DeliverySegment, segment_id)
    if not seg or seg.courier_id != me().id:
        abort(404)
    d = seg.delivery
    relay_code = None
    if seg.status == "handover_pending":
        relay_code = deliveries.relay_code_for(me(), seg.id)
    return render_template("courier/course.html", seg=seg, d=d, relay_code=relay_code, LABELS=deliveries.LABELS,
                           last=seg.sequence == max(s.sequence for s in d.segments))


@bp.route("/course/<segment_id>/<step>", methods=["POST"])
@courier_required
def course_step(segment_id, step):
    f, c = request.form, me()
    pos = (f.get("lat"), f.get("lng"))
    if step == "arrivee-retrait":
        deliveries.arrive_pickup(c, segment_id, *pos)
    elif step == "prise-en-charge":
        deliveries.pickup(c, segment_id, f.get("code"), *pos)
        flash("Colis pris en charge.", "success")
    elif step == "arrivee":
        deliveries.arrive_destination(c, segment_id, *pos)
    elif step == "livrer":
        deliveries.deliver(c, segment_id, f.get("code"), f.get("recipient"), f.get("cod_collected") or None, *pos)
        flash("Livraison confirmée. Merci !", "success")
        return redirect(url_for("courier.home"))
    elif step == "echec":
        deliveries.fail(c, segment_id, f.get("reason"))
        flash("Échec signalé : l'exploitation et le partenaire sont informés.", "info")
        return redirect(url_for("courier.home"))
    else:
        abort(404)
    return redirect(url_for("courier.course", segment_id=segment_id))


@bp.route("/position", methods=["POST"])
@courier_required
def position():
    data = request.get_json(silent=True) or {}
    c = me()
    segs = deliveries.courier_active_segments(c)
    if segs:
        deliveries.track(c, segs[0].id, data.get("lat"), data.get("lng"))
    elif c.status == "AVAILABLE":
        couriers.update_position(c, data.get("lat"), data.get("lng"))
    return jsonify({"ok": True})


# ------------------------------------------------------------------ quotas, compensations, Direct Offers
@bp.route("/offres")
@courier_required
def quota_page():
    c = me()
    return render_template("courier/quotas.html", courier=c, summary=quotas.summary(c),
                           ledger=quotas.ledger(c.id, 100), rights=compensation.rights(c.id),
                           comp_moves=compensation.movements(c.id, 100),
                           simulations=compensation.simulations(c.id, 12), SOURCES=quotas.SOURCES,
                           CASES=compensation.CASES, do_reasons=payments.direct_offers_eligibility(c),
                           do_products=payments.direct_offers_products(),
                           do_history=Session.scalars(select(DirectOffersTransaction).where(
                               DirectOffersTransaction.courier_id == c.id)
                               .order_by(DirectOffersTransaction.created_at.desc()).limit(50)).all())


@bp.route("/direct-offers/acheter", methods=["POST"])
@courier_required
def buy_direct_offers():
    pay = payments.buy_direct_offers(me(), request.form.get("product"), request.form.get("method"))
    flash(f"Achat enregistré ({pay.reference}) : réglez {pay.amount:.0f} FCFA puis indiquez la référence.", "info")
    return redirect(url_for("courier.payments_page"))


# ------------------------------------------------------------------ packages et upgrades
@bp.route("/packages", methods=["GET", "POST"])
@courier_required
def packages_page():
    c = me()
    if request.method == "POST":
        if request.form.get("action") == "upgrade":
            up = payments.respond_upgrade(c, request.form.get("proposal_id"), request.form.get("answer") == "yes")
            flash("Proposition acceptée : souscrivez maintenant au package." if up.status == "accepted"
                  else "Proposition refusée.", "info")
        else:
            sub, pay = payments.subscribe(c, request.form.get("package"), request.form.get("method"),
                                          for_next_cycle=request.form.get("when") == "next")
            flash(f"Souscription créée ({pay.reference}). Elle sera activée après confirmation du paiement.", "info")
            return redirect(url_for("courier.payments_page"))
        return redirect(url_for("courier.packages_page"))
    allowed = {p["code"] for p in payments.allowed_packages(c)}
    return render_template("courier/packages.html", courier=c, packages=rules.packages(), allowed=allowed,
                           summary=quotas.summary(c), METHODS=payments.METHODS,
                           proposals=Session.scalars(select(UpgradeProposal).where(UpgradeProposal.courier_id == c.id)
                                                     .order_by(UpgradeProposal.created_at.desc())).all())


@bp.route("/paiements", methods=["GET", "POST"])
@courier_required
def payments_page():
    c = me()
    if request.method == "POST":
        if request.form.get("action") == "cancel":
            payments.cancel(c, request.form.get("payment_id"))
            flash("Paiement annulé.", "info")
        else:
            payments.declare_mobile_payment(c, request.form.get("payment_id"), request.form.get("provider_reference"))
            flash("Référence transmise : le paiement sera vérifié.", "success")
        return redirect(url_for("courier.payments_page"))
    return render_template("courier/payments.html", payments=payments.payments_of(c.id), METHODS=payments.METHODS,
                           STATUS=payments.STATUS)


# ------------------------------------------------------------------ performance, sanctions, évaluations
@bp.route("/performance", methods=["GET", "POST"])
@courier_required
def performance_page():
    c = me()
    if request.method == "POST":
        quality.contest_rating(c, request.form.get("rating_id"), request.form.get("text"))
        flash("Contestation transmise à la modération.", "success")
        return redirect(url_for("courier.performance_page"))
    m, s = performance.refresh(c)
    return render_template("courier/performance.html", courier=c, m=m, score=s,
                           ratings=quality.ratings(courier_id=c.id, limit=50))


@bp.route("/sanctions", methods=["GET", "POST"])
@courier_required
def sanctions_page():
    c = me()
    if request.method == "POST":
        quality.contest(c, request.form.get("sanction_id"), request.form.get("text"))
        flash("Contestation enregistrée.", "success")
        return redirect(url_for("courier.sanctions_page"))
    return render_template("courier/sanctions.html", sanctions=quality.sanctions_of(c.id), TYPES=quality.SANCTION_TYPES)


@bp.route("/recommandations", methods=["GET", "POST"])
@courier_required
def recommendations_page():
    c = me()
    if request.method == "POST":
        quality.recommend(c, request.form, base_url())
        flash("Invitation envoyée au candidat.", "success")
        return redirect(url_for("courier.recommendations_page"))
    return render_template("courier/recommendations.html", recs=quality.recommendations_of(c.id),
                           reasons=quality.can_recommend(c), reasons_exc=quality.can_recommend(c, True),
                           transports=couriers.TRANSPORTS)


@bp.route("/groupe", methods=["GET", "POST"])
@courier_required
def group_page():
    c = me()
    if request.method == "POST":
        groups.report_problem(c, request.form.get("description"), request.form.get("kind"))
        flash("Signalement transmis à l'exploitation.", "success")
        return redirect(url_for("courier.group_page"))
    group = c.group
    return render_template("courier/group.html", courier=c, group=group,
                           members=groups.leader_view(group) if group else [],
                           is_leader=bool(group and group.leader_courier_id == c.id),
                           leader=couriers.leader_of(c))


@bp.route("/historique")
@courier_required
def history():
    c = me()
    return render_template("courier/history.html", segments=deliveries.courier_history(c, 200),
                           availability=couriers.availability_history(c.id, 60), STATUS=couriers.STATUS_LABELS)


@bp.route("/profil", methods=["GET", "POST"])
@courier_required
def profile():
    c = me()
    if request.method == "POST":
        missing = couriers.complete_profile(c, request.form, request.files)
        if missing:
            flash("Profil enregistré. Pièces encore manquantes : " + ", ".join(missing), "info")
        else:
            flash("Profil complet : l'exploitation va vérifier vos informations.", "success")
        return redirect(url_for("courier.profile"))
    sectors = Session.scalars(select(Sector).where(Sector.commune_id == c.commune_id).order_by(Sector.name)).all()
    return render_template("courier/profile.html", courier=c, sectors=sectors, transports=couriers.TRANSPORTS,
                           DOCS=couriers.DOCUMENT_KINDS, missing=couriers.missing_documents(c),
                           mine={s.sector_id for s in c.sectors})


@bp.route("/notifications", methods=["GET", "POST"])
@courier_required
def notifications():
    q = select(Notification).where(Notification.user_id == g.user.id)
    if request.method == "POST":
        for n in Session.scalars(q.where(Notification.read_at.is_(None))):
            n.read_at = utcnow()
        return redirect(url_for("courier.notifications"))
    return render_template("courier/notifications.html",
                           items=Session.scalars(q.order_by(Notification.created_at.desc()).limit(100)).all())
