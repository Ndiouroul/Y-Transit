"""Console d'exploitation (README §21.2, §24, §26) : réseau, coursiers, livraisons, partenaires, règles, régulation,
finances, qualité, comptabilité, audit, équipes et observabilité. Chaque vue est filtrée par le périmètre."""
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func, select

from ..db import Session
from ..models import (ApiRequestLog, AuditLog, Commune, Courier, Delivery, Department, JobRun, OutboxEvent,
                      RegulationDecision, RoleAssignment, WebhookDelivery)
from ..services import (access, accounting_client, compensation, couriers, deliveries, dispatch, forecast, geo,
                        groups, identity, partners, payments, performance, quality, quotas, regulation, rules,
                        webhooks)
from ..utils import DomainError, utcnow
from .helpers import base_url, staff_required

bp = Blueprint("console", __name__, url_prefix="/gestion")


def need(cond, msg="Action non autorisée."):
    access.require(cond, msg)


# ------------------------------------------------------------------ tableau de bord
@bp.route("/")
@staff_required
def home():
    u = g.user
    scope = access.commune_ids_in_scope(u)
    pending_q = select(Courier).where(Courier.verification_status == "pending")
    if scope is not None:
        pending_q = pending_q.where(Courier.commune_id.in_(scope or {""}))
    status_counts = dict(Session.execute(select(Courier.status, func.count()).where(
        Courier.verification_status == "verified",
        *( [Courier.commune_id.in_(scope or {""})] if scope is not None else [])).group_by(Courier.status)).all())
    since = utcnow() - timedelta(days=1)
    return render_template(
        "console/home.html", by_status=deliveries.counts_by_status(u), courier_status=status_counts,
        STATUS=couriers.STATUS_LABELS, LABELS=deliveries.LABELS,
        pending=[c for c in Session.scalars(pending_q.limit(20)) if c.user.state == "active"],
        overview=regulation.network_overview(u), incidents=quality.incidents("open", 10),
        to_review=payments.to_review(10) if access.can_finance(u) else [],
        proposals=regulation.decisions(u, status="proposed", limit=20),
        queued=deliveries.search(u, status="PENDING_DISPATCH", limit=20),
        today=Session.scalar(select(func.count()).select_from(Delivery).where(Delivery.created_at >= since)) or 0,
        paid_subs=regulation.paid_subscriptions_count(), forecasts=forecast.latest(u)[:6])


# ------------------------------------------------------------------ territoire
@bp.route("/territoire", methods=["GET", "POST"])
@staff_required
def territory():
    u, f = g.user, request.form
    if request.method == "POST":
        action = f.get("action")
        if action == "region":
            geo.create_region(u, f.get("name"), f.get("country_code"))
        elif action == "department":
            geo.create_department(u, f.get("region_id"), f.get("name"))
        elif action == "commune":
            c = geo.create_commune(u, f.get("department_id"), f)
            return redirect(url_for("console.commune", commune_id=c.id))
        flash("Enregistré.", "success")
        return redirect(url_for("console.territory"))
    return render_template("console/territory.html", regions=geo.tree(), communes=geo.communes(u),
                           can_admin=access.has_role(u, "admin", "ops_manager"))


@bp.route("/territoire/communes/<commune_id>", methods=["GET", "POST"])
@staff_required
def commune(commune_id):
    u, f = g.user, request.form
    c = Session.get(Commune, commune_id)
    if not c:
        abort(404)
    access.require_commune(u, c.id)
    if request.method == "POST":
        action = f.get("action")
        if action == "update":
            geo.update_commune(u, c.id, f)
        elif action == "sector":
            geo.create_sector(u, c.id, f)
        elif action == "group":
            groups.create(u, c.id, f.get("name"), f.getlist("sectors"), f.get("max_members"), f.get("reason"))
        elif action == "direct_offers":
            payments.set_direct_offers_commune(u, c.id, f.get("enabled") == "1", f.get("reason"))
        elif action == "recruitment":
            need(access.can_regulate(u))
            c.recruitment_open = f.get("open") == "1"
            from ..services.common import audit
            audit(u, "commune.recruitment_toggled", "commune", c.id, after={"open": c.recruitment_open},
                  reason=f.get("reason", ""))
        flash("Enregistré.", "success")
        return redirect(url_for("console.commune", commune_id=c.id))
    from ..models import DensityChange
    return render_template("console/commune.html", c=c, cap=regulation.commune_capacity(c),
                           groups=groups.list_groups(u, c.id), KINDS=geo.SECTOR_KINDS,
                           couriers=couriers.search(u, commune_id=c.id, limit=200),
                           changes=Session.scalars(select(DensityChange).where(DensityChange.commune_id == c.id)
                                                   .order_by(DensityChange.created_at.desc())).all(),
                           STATUS=couriers.STATUS_LABELS, can_admin=access.has_role(u, "admin", "ops_manager"))


# ------------------------------------------------------------------ groupes
@bp.route("/groupes")
@staff_required
def groups_list():
    return render_template("console/groups.html", groups=groups.list_groups(g.user))


@bp.route("/groupes/<group_id>", methods=["GET", "POST"])
@staff_required
def group(group_id):
    u, f = g.user, request.form
    grp = access.require_group(u, group_id)
    if request.method == "POST":
        action = f.get("action")
        if action == "leader":
            groups.change_leader(u, grp.id, f.get("courier_id"), f.get("reason"))
        elif action == "assign":
            groups.assign(u, f.get("courier_id"), grp.id, f.get("reason"))
        elif action == "update":
            groups.update(u, grp.id, f)
        flash("Enregistré.", "success")
        return redirect(url_for("console.group", group_id=grp.id))
    commune_couriers = couriers.search(u, commune_id=grp.commune_id, verification="verified", limit=300)
    return render_template("console/group.html", grp=grp, state=regulation.group_state(grp),
                           members=groups.members(grp), commune_couriers=commune_couriers,
                           STATUS=couriers.STATUS_LABELS)


# ------------------------------------------------------------------ coursiers
@bp.route("/coursiers")
@staff_required
def couriers_list():
    a = request.args
    return render_template("console/couriers.html",
                           items=couriers.search(g.user, a.get("q"), a.get("status") or None, a.get("commune_id"),
                                                 a.get("verification") or None),
                           communes=geo.communes(g.user), STATUS=couriers.STATUS_LABELS, args=a)


@bp.route("/coursiers/<courier_id>", methods=["GET", "POST"])
@staff_required
def courier(courier_id):
    u, f = g.user, request.form
    c = couriers.get(courier_id)
    access.require_commune(u, c.commune_id)
    if request.method == "POST":
        action = f.get("action")
        if action == "verify":
            couriers.verify(u, c.id, f.get("decision"), f.get("note"))
        elif action == "sanction":
            quality.sanction(u, c.id, f.get("type"), f.get("severity"), f.get("reason"), f.get("evidence"),
                             f.get("days"))
        elif action == "contest":
            quality.decide_contest(u, f.get("sanction_id"), f.get("overturn") == "1", f.get("decision"))
        elif action == "quota":
            quotas.adjust_monthly(u, c, f.get("quantity"), f.get("reason"))
        elif action == "account":
            identity.set_account_state(u, c.user_id, f.get("state"), f.get("reason"))
        elif action == "suspend_upgrade":
            regulation.suspend_upgrade(u, f.get("proposal_id"), f.get("reason"))
        flash("Enregistré.", "success")
        return redirect(url_for("console.courier", courier_id=c.id))
    m, s = performance.metrics(c), c.performance_score
    from ..models import UpgradeProposal
    return render_template(
        "console/courier.html", c=c, m=m, score=s, summary=quotas.summary(c), STATUS=couriers.STATUS_LABELS,
        DOCS=couriers.DOCUMENT_KINDS, missing=couriers.missing_documents(c), sanctions=quality.sanctions_of(c.id),
        TYPES=quality.SANCTION_TYPES, SEVERITIES=quality.SEVERITIES, history=couriers.availability_history(c.id, 40),
        ledger=quotas.ledger(c.id, 40), rights=compensation.rights(c.id), sims=compensation.simulations(c.id, 12),
        payments=payments.payments_of(c.id, 20), segments=deliveries.courier_history(c, 30),
        eligibility=regulation.upgrade_eligibility(c) if c.verification_status == "verified" else None,
        proposals=Session.scalars(select(UpgradeProposal).where(UpgradeProposal.courier_id == c.id)
                                  .order_by(UpgradeProposal.created_at.desc())).all())


# ------------------------------------------------------------------ livraisons
@bp.route("/livraisons")
@staff_required
def deliveries_list():
    a = request.args
    return render_template("console/deliveries.html",
                           items=deliveries.search(g.user, status=a.get("status") or None, q=a.get("q"),
                                                   commune_id=a.get("commune_id") or None),
                           LABELS=deliveries.LABELS, TYPES=deliveries.TYPES, args=a, communes=geo.communes(g.user))


@bp.route("/livraisons/<delivery_id>", methods=["GET", "POST"])
@staff_required
def delivery(delivery_id):
    u, f = g.user, request.form
    d = deliveries.get(delivery_id)
    if not (access.covers_commune(u, d.pickup_commune_id) or access.covers_commune(u, d.dropoff_commune_id)):
        abort(404)
    if request.method == "POST":
        action = f.get("action")
        if action == "cancel":
            need(access.can_operate(u))
            deliveries.cancel(d, "staff", u.id, f.get("reason"))
        elif action == "requeue":
            dispatch.manual_requeue(u, d.id, f.get("reason"))
        elif action == "dispute":
            deliveries.dispute(u, d, f.get("reason"))
        elif action == "cod_remit":
            deliveries.remit_cod(u, d.id, f.get("method"))
        elif action == "cod_reverse":
            deliveries.reverse_cod(u, d.id, f.get("method"))
        flash("Enregistré.", "success")
        return redirect(url_for("console.delivery", delivery_id=d.id))
    return render_template("console/delivery.html", d=d, events=deliveries.history(d), offers=dispatch.offers_of(d.id),
                           decisions=dispatch.explain(d.id), points=deliveries.tracking(d, 50),
                           LABELS=deliveries.LABELS, TYPES=deliveries.TYPES, SOURCES=quotas.SOURCES)


# ------------------------------------------------------------------ partenaires
@bp.route("/partenaires", methods=["GET", "POST"])
@staff_required
def partners_list():
    u, f = g.user, request.form
    need(access.has_role(u, "admin", "ops_manager", "accountant", "support"), "Réservé à l'administration.")
    if request.method == "POST":
        p, secret = partners.create(u, f.get("name"), f.get("contact_email"), f.getlist("permissions"),
                                    f.get("rate_limit"))
        session["_one_time_secret"] = secret
        return redirect(url_for("console.partner", partner_id=p.id))
    return render_template("console/partners.html", items=partners.all_partners(), PERMS=partners.PERMISSIONS,
                           can_admin=access.has_role(u, "admin", "ops_manager"))


@bp.route("/partenaires/<partner_id>", methods=["GET", "POST"])
@staff_required
def partner(partner_id):
    u, f = g.user, request.form
    need(access.has_role(u, "admin", "ops_manager", "accountant", "support"), "Réservé à l'administration.")
    p = partners.get(partner_id)
    if request.method == "POST":
        action = f.get("action")
        if action == "rotate":
            session["_one_time_secret"] = partners.rotate_secret(u, p.id)
        elif action == "update":
            partners.update(u, p.id, f)
        elif action == "payment":
            deliveries.record_partner_payment(u, p.id, f.get("amount"), f.get("method"), f.get("reference"))
        elif action == "retry":
            webhooks.retry(u, f.get("wd_id"))
        flash("Enregistré.", "success")
        return redirect(url_for("console.partner", partner_id=p.id))
    secret = session.pop("_one_time_secret", None)  # affiché une seule fois
    return render_template("console/partner.html", p=p, secret=secret, PERMS=partners.PERMISSIONS,
                           hooks=partners.webhooks(p), deliveries_=deliveries.search(partner=p, limit=30),
                           wds=webhooks.history(p.id, 40), LABELS=deliveries.LABELS,
                           can_admin=access.has_role(u, "admin", "ops_manager"), can_finance=access.can_finance(u))


# ------------------------------------------------------------------ règles versionnées
@bp.route("/regles", methods=["GET", "POST"])
@staff_required
def rules_page():
    u = g.user
    if request.method == "POST":
        rv = rules.publish(u, request.form.get("data"), request.form.get("note"))
        flash(f"Version {rv.version} publiée et active.", "success")
        return redirect(url_for("console.rules_page"))
    import json
    cur = rules.current_version()
    return render_template("console/rules.html", versions=rules.versions(), current=cur,
                           data_json=json.dumps(rules.current(), indent=2, ensure_ascii=False),
                           can_edit=access.can_configure(u))


# ------------------------------------------------------------------ paiements, compensations
@bp.route("/paiements", methods=["GET", "POST"])
@staff_required
def payments_page():
    u, f = g.user, request.form
    need(access.has_role(u, "admin", "accountant", "ops_manager"))
    if request.method == "POST":
        action = f.get("action")
        if action == "confirm":
            payments.confirm_manual(u, f.get("payment_id"), f.get("note"))
        elif action == "reject":
            payments.reject(u, f.get("payment_id"), f.get("reason"))
        elif action == "refund":
            payments.refund(u, f.get("payment_id"), f.get("reason"))
        elif action == "cash":
            payments.record_cash(u, f.get("courier_id"), "subscription", f.get("package"), f.get("amount"))
        flash("Enregistré.", "success")
        return redirect(url_for("console.payments_page"))
    return render_template("console/payments.html", review=payments.to_review(), recent=payments.recent(100),
                           METHODS=payments.METHODS, STATUS=payments.STATUS, packages=rules.packages()[1:],
                           can_finance=access.can_finance(u))


@bp.route("/compensations")
@staff_required
def compensations_page():
    need(access.has_role(g.user, "admin", "ops_manager", "accountant"), "Réservé à l'exploitation et à la comptabilité.")
    sims = compensation.simulations(limit=200)
    replay = None
    if request.args.get("rejouer"):
        replay = compensation.replay(request.args["rejouer"])
    return render_template("console/compensations.html", sims=sims, CASES=compensation.CASES, replay=replay)


# ------------------------------------------------------------------ régulation et prévisions
@bp.route("/regulation", methods=["GET", "POST"])
@staff_required
def regulation_page():
    u, f = g.user, request.form
    if request.method == "POST":
        regulation.approve(u, f.get("decision_id"), f.get("approve") == "1", f.get("note"))
        flash("Décision enregistrée.", "success")
        return redirect(url_for("console.regulation_page"))
    a = request.args
    return render_template("console/regulation.html",
                           items=regulation.decisions(u, a.get("type") or None, a.get("status") or None),
                           TYPES=regulation.TYPES, args=a, forecasts=forecast.latest(u),
                           names={c.id: c.name for c in Session.scalars(select(Commune))},
                           can_regulate=access.can_regulate(u))


@bp.route("/regulation/<decision_id>")
@staff_required
def decision(decision_id):
    dec = Session.get(RegulationDecision, decision_id)
    if not dec:
        abort(404)
    return render_template("console/decision.html", dec=dec, TYPES=regulation.TYPES)


# ------------------------------------------------------------------ qualité
@bp.route("/qualite", methods=["GET", "POST"])
@staff_required
def quality_page():
    u, f = g.user, request.form
    if request.method == "POST":
        action = f.get("action")
        if action == "resolve":
            quality.resolve_incident(u, f.get("incident_id"), f.get("resolution"))
        elif action == "moderate":
            quality.moderate(u, f.get("rating_id"), f.get("status"), f.get("note"))
        elif action == "reject_rec":
            quality.reject_recommendation(u, f.get("rec_id"), f.get("note"))
        flash("Enregistré.", "success")
        return redirect(url_for("console.quality_page", tab=request.args.get("tab", "incidents")))
    from ..models import Sanction
    scope = access.commune_ids_in_scope(u)

    def visible(courier_id=None, delivery_id=None, group_id=None):
        """Gestionnaire territorial : uniquement ce qui concerne son territoire."""
        if scope is None:
            return True
        if courier_id:
            c = Session.get(Courier, courier_id)
            return bool(c and c.commune_id in scope)
        if delivery_id:
            d = Session.get(Delivery, delivery_id)
            return bool(d and (d.pickup_commune_id in scope or d.dropoff_commune_id in scope))
        if group_id:
            from ..models import CourierGroup
            grp = Session.get(CourierGroup, group_id)
            return bool(grp and grp.commune_id in scope)
        return False
    incidents = [i for i in quality.incidents(request.args.get("etat", "open") or None, 200)
                 if visible(i.courier_id, i.delivery_id, i.group_id)]
    ratings = [r for r in quality.ratings(limit=200) if visible(r.courier_id)]
    sanctions = [s for s in Session.scalars(select(Sanction).order_by(Sanction.created_at.desc()).limit(200))
                 if visible(s.courier_id)]
    return render_template("console/quality.html", tab=request.args.get("tab", "incidents"), incidents=incidents,
                           ratings=ratings, recs=quality.all_recommendations(u), sanctions=sanctions,
                           KINDS=quality.INCIDENT_KINDS, TYPES=quality.SANCTION_TYPES)


# ------------------------------------------------------------------ comptabilité (service indépendant)
@bp.route("/comptabilite", methods=["GET", "POST"])
@staff_required
def accounting():
    u = g.user
    need(accounting_client.can_view(u), "Accès réservé à la comptabilité.")
    if request.method == "POST":
        need(accounting_client.can_write(u), "Réservé à la comptabilité.")
        f = request.form
        action = f.get("action")
        if action == "reverse":
            accounting_client.call("reverse", {"seq": f.get("seq"), "reason": f.get("reason")}, u)
        elif action == "manual":
            lines = [{"account": a, "debit": d or 0, "credit": c or 0} for a, d, c in
                     zip(f.getlist("account"), f.getlist("debit"), f.getlist("credit")) if a]
            accounting_client.call("manual", {"label": f.get("label"), "lines": lines,
                                              "justification": f.get("justification")}, u)
        elif action == "declare":
            accounting_client.call("declare", {"day": f.get("day"), "account": f.get("account"),
                                               "amount": f.get("amount")}, u)
        elif action == "close":
            accounting_client.call("close", {}, u)
        elif action == "integrity":
            problems = accounting_client.call("integrity", {}, u)["problems"]
            flash(f"Contrôle terminé : {len(problems)} problème(s).", "error" if problems else "success")
            return redirect(url_for("console.accounting", tab="controles"))
        elif action == "resolve":
            accounting_client.call("resolve", {"id": f.get("id"), "status": f.get("status"),
                                               "resolution": f.get("resolution"),
                                               "correction_seq": f.get("correction_seq")}, u)
        flash("Enregistré.", "success")
        return redirect(url_for("console.accounting", tab=request.args.get("tab", "tableau")))
    tab = request.args.get("tab", "tableau")
    params = {"start": request.args.get("start"), "end": request.args.get("end")}
    ctx = {"tab": tab, "args": request.args, "can_write": accounting_client.can_write(u),
           "chart": accounting_client.call("chart", {}, u)}
    if tab == "journal":
        ctx["entries"] = accounting_client.call("journal", {"limit": 200, "before": request.args.get("avant"),
                                                            "type": request.args.get("type")}, u)["entries"]
    elif tab == "controles":
        ctx["anomalies"] = accounting_client.call("anomalies", {}, u)["anomalies"]
        ctx["closures"] = accounting_client.call("closures", {}, u)["closures"]
        ctx["status"] = accounting_client.call("status", {}, u)
    elif tab == "rapport":
        ctx["report"] = accounting_client.call("report", {**params, "group_by": request.args.get("par") or "scope_id"},
                                               u)
        ctx["names"] = {**{c.id: c.name for c in Session.scalars(select(Commune))},
                        **{p.id: p.name for p in partners.all_partners()}}
    else:
        ctx["d"] = accounting_client.call("dashboard", params, u)
    return render_template("console/accounting.html", **ctx)


# ------------------------------------------------------------------ équipes, audit, observabilité
@bp.route("/equipe", methods=["GET", "POST"])
@staff_required
def team():
    u, f = g.user, request.form
    need(access.has_role(u, "admin"), "Réservé à l'administration.")
    if request.method == "POST":
        action = f.get("action")
        if action == "invite":
            expires = None
            if f.get("expires_on"):
                from datetime import datetime
                try:
                    expires = datetime.strptime(f["expires_on"], "%Y-%m-%d")
                except ValueError:
                    raise DomainError("Date d'expiration invalide.")
            identity.invite_staff(u, f.get("email"), f.get("role"), f.get("scope_type") or "global",
                                  f.get("scope_id"), base_url(), expires)
            flash("Invitation envoyée.", "success")
        elif action == "revoke":
            identity.revoke_role(u, f.get("assignment_id"))
            flash("Rôle retiré.", "success")
        elif action == "state":
            identity.set_account_state(u, f.get("user_id"), f.get("state"), f.get("reason"))
            flash("Compte mis à jour.", "success")
        return redirect(url_for("console.team"))
    roles = Session.scalars(select(RoleAssignment).where(RoleAssignment.active.is_(True))
                            .order_by(RoleAssignment.created_at)).all()
    return render_template("console/team.html", roles=roles, ROLES=access.ROLES, communes=geo.communes(),
                           departments=Session.scalars(select(Department).order_by(Department.name)).all(),
                           names={c.id: c.name for c in Session.scalars(select(Commune))} |
                           {d.id: d.name for d in Session.scalars(select(Department))})


@bp.route("/audit")
@staff_required
def audit_log():
    need(access.has_role(g.user, "admin", "accountant", "ops_manager"))
    q = select(AuditLog).order_by(AuditLog.created_at.desc())
    if request.args.get("action"):
        q = q.where(AuditLog.action.ilike(f"%{request.args['action'][:40]}%"))
    if request.args.get("resource"):
        q = q.where(AuditLog.resource_id == request.args["resource"][:32])
    return render_template("console/audit.html", items=Session.scalars(q.limit(300)).all(), args=request.args)


@bp.route("/observabilite", methods=["GET", "POST"])
@staff_required
def observability():
    need(access.has_role(g.user, "admin", "ops_manager", "support"))
    from ..services import platform
    if request.method == "POST":
        if not g.user.is_system:  # sauvegardes : administrateur système (dashwood) uniquement
            abort(403)
        platform.request_action(g.user, request.form.get("action", ""), request.form.get("name", ""))
        flash("Demande transmise au worker de sauvegarde.", "success")
        return redirect(url_for("console.observability"))
    since = utcnow() - timedelta(hours=24)
    api = Session.execute(select(ApiRequestLog.status_code, func.count(), func.avg(ApiRequestLog.duration_ms))
                          .where(ApiRequestLog.created_at >= since).group_by(ApiRequestLog.status_code)).all()
    try:
        acc = accounting_client.call("status", {}, g.user)
    except DomainError as exc:
        acc = {"error": str(exc)}
    last_seq = Session.scalar(select(func.max(OutboxEvent.seq))) or 0
    return render_template("console/observability.html", backups=platform.overview() if g.user.is_system else None, can_run_backups=g.user.is_system, acc_backups=_safe_backups() if g.user.is_system else None, api=api, wh=webhooks.stats(), acc=acc, last_seq=last_seq,
                           jobs=Session.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(20)).all(),
                           failed=Session.scalars(select(WebhookDelivery).where(WebhookDelivery.status == "failed")
                                                  .order_by(WebhookDelivery.created_at.desc()).limit(30)).all(),
                           offers_pending=Session.scalar(select(func.count()).select_from(Delivery).where(
                               Delivery.status.in_(("PENDING_DISPATCH", "OFFERING")))) or 0,
                           recent_api=Session.scalars(select(ApiRequestLog).order_by(ApiRequestLog.id.desc())
                                                      .limit(50)).all())


@bp.route("/notifications", methods=["GET", "POST"])
@staff_required
def notifications():
    from ..models import Notification
    q = select(Notification).where(Notification.user_id == g.user.id)
    if request.method == "POST":
        for n in Session.scalars(q.where(Notification.read_at.is_(None))):
            n.read_at = utcnow()
        return redirect(url_for("console.notifications"))
    return render_template("courier/notifications.html",
                           items=Session.scalars(q.order_by(Notification.created_at.desc()).limit(100)).all())



def _safe_backups():
    try:
        return accounting_client.call("backups", {}, g.user)
    except Exception:
        return None
