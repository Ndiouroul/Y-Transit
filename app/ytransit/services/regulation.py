"""Moteur de régulation (README §3.5, §3.6, §8, §9, §24).

Cycle quotidien, entièrement explicable (chaque conclusion est une RegulationDecision) :
- capacité et saturation par commune (demande 30 j vs capacité des coursiers actifs) ;
- densité : proposition d'augmentation (+5 %) si saturation soutenue ET densité atteinte → approbation humaine ;
- recrutement : ouverture si capacité insuffisante et densité disponible ; fermeture sinon ;
- ratio commercial (§8) : au moins 1 package payant pour N coursiers actifs par groupe, hors période de grâce ;
- santé des groupes ; propositions d'upgrade aux coursiers qui remplissent les critères (§9.2).
Aucune décision structurante n'est appliquée sans validation : statut « proposed » puis approve/reject.
"""
import math
from datetime import timedelta

from sqlalchemy import func, select

from ..db import Session
from ..models import (Commune, Courier, CourierGroup, Delivery, DeliverySegment, PackageSubscription,
                      RegulationDecision, UpgradeProposal)
from ..utils import DomainError, NotFound, utcnow
from . import access, geo, performance, quotas, rules
from .common import audit, emit, notify

ENGINE = "regulation-1.0"
TYPES = {"dispatch": "Distribution", "density_increase": "Augmentation de densité", "upgrade": "Upgrade",
         "recruitment": "Recrutement", "ratio": "Ratio commercial", "group_health": "Santé du groupe",
         "compensation_block": "Bloc de compensation", "forecast": "Prévision", "escalation": "Escalade",
         "recommendation": "Recommandation"}


def _decision(dtype, scope_type, scope_id, inputs, rules_applied, result, reason, status="info"):
    dec = RegulationDecision(decision_type=dtype, scope_type=scope_type, scope_id=scope_id, inputs=inputs,
                             rules_applied=rules_applied, result=result, reason=reason, status=status,
                             engine_version=ENGINE, rules_version=rules.version_number(),
                             decided_at=utcnow() if status in ("info", "applied") else None)
    Session.add(dec)
    Session.flush()
    return dec


def _open_proposal(dtype, scope_id):
    return Session.scalar(select(RegulationDecision).where(RegulationDecision.decision_type == dtype,
                                                           RegulationDecision.scope_id == scope_id,
                                                           RegulationDecision.status == "proposed"))


# ------------------------------------------------------------------ capacité (§3.5)
def commune_capacity(commune, data=None):
    data = data or rules.current()
    since = utcnow() - timedelta(days=30)
    demand = Session.scalar(select(func.count()).select_from(DeliverySegment).join(
        Delivery, Delivery.id == DeliverySegment.delivery_id).where(
        DeliverySegment.origin_commune_id == commune.id, Delivery.created_at >= since)) or 0
    unassigned = Session.scalar(select(func.count()).select_from(Delivery).where(
        Delivery.pickup_commune_id == commune.id, Delivery.created_at >= since,
        Delivery.escalated_at.is_not(None))) or 0
    active = Session.scalar(select(func.count()).select_from(Courier).where(
        Courier.commune_id == commune.id, Courier.verification_status == "verified",
        Courier.status.notin_(("INACTIVE", "SUSPENDED")))) or 0
    per = int(data["capacity"]["offers_per_courier_month"])
    capacity = active * per
    saturation = round(demand / capacity, 3) if capacity else (1.0 if demand else 0.0)
    return {"demand_30d": demand, "unassigned_30d": unassigned, "active_couriers": active,
            "density_limit": commune.density_limit, "operational_capacity": capacity, "saturation": saturation}


def _commune_cycle(commune, data):
    cap = commune_capacity(commune, data)
    commune.operational_capacity = cap["operational_capacity"]
    commune.saturation_index = cap["saturation"]
    commune.demand_index = round(cap["demand_30d"] / 30, 2)
    threshold = float(data["density"]["min_saturation"])
    at_limit = cap["active_couriers"] >= commune.density_limit
    # recrutement (§10) : ouvert seulement si la demande le justifie et la densité le permet
    want_open = cap["saturation"] >= threshold and not at_limit
    if want_open != commune.recruitment_open:
        commune.recruitment_open = want_open
        _decision("recruitment", "commune", commune.id, cap, [f"min_saturation={threshold}", "density_available"],
                  {"recruitment_open": want_open},
                  ("Recrutement ouvert : saturation " if want_open else "Recrutement fermé : saturation ")
                  + f"{cap['saturation']:.0%}, {cap['active_couriers']}/{commune.density_limit} coursiers.",
                  status="applied")
    # densité (§3.6) : saturation soutenue + densité atteinte → proposition
    if at_limit and cap["saturation"] >= threshold and not _open_proposal("density_increase", commune.id):
        days = int(data["density"]["sustained_days"])
        last = Session.scalar(select(RegulationDecision).where(
            RegulationDecision.decision_type == "density_increase", RegulationDecision.scope_id == commune.id)
            .order_by(RegulationDecision.created_at.desc()))
        if not last or last.created_at < utcnow() - timedelta(days=days):
            new_limit = commune.density_limit * (1 + float(data["density"]["step_percent"]) / 100)
            _decision("density_increase", "commune", commune.id, cap,
                      [f"step_percent={data['density']['step_percent']}", "rounding=ceil", "min +1",
                       f"min_saturation={threshold}"],
                      {"previous": commune.density_limit,
                       "proposed": max(commune.density_limit + 1, math.ceil(round(new_limit, 6)))},
                      f"Densité atteinte ({cap['active_couriers']}/{commune.density_limit}) et saturation "
                      f"{cap['saturation']:.0%} : augmentation proposée.", status="proposed")
    return cap


def approve(actor, decision_id, approve_it, note=""):
    access.require(access.can_regulate(actor), "Réservé aux responsables de la régulation.")
    dec = Session.get(RegulationDecision, decision_id or "")
    if not dec or dec.status != "proposed":
        raise NotFound("Proposition introuvable ou déjà traitée.")
    if dec.scope_type == "commune":
        access.require_commune(actor, dec.scope_id)
    dec.decided_by_id, dec.decided_at = actor.id, utcnow()
    if not approve_it:
        if len((note or "").strip()) < 5:
            raise DomainError("Motif du rejet obligatoire.")
        dec.status = "rejected"
        dec.result = {**dec.result, "note": note.strip()}
        audit(actor, f"regulation.{dec.decision_type}_rejected", "decision", dec.id, reason=note)
        return dec
    if dec.decision_type == "density_increase":
        commune = Session.get(Commune, dec.scope_id)
        change = geo.apply_density_increase(commune, actor.id, note or dec.reason, dec.inputs, dec.id)
        dec.result = {**dec.result, "applied": change.new_limit}
        commune.recruitment_open = True
    dec.status = "approved"
    audit(actor, f"regulation.{dec.decision_type}_approved", "decision", dec.id, reason=note)
    return dec


# ------------------------------------------------------------------ groupes : ratio et santé (§5.5, §8)
def group_state(group, data=None):
    data = data or rules.current()
    members = Session.scalars(select(Courier).where(Courier.group_id == group.id,
                                                    Courier.verification_status == "verified")).all()
    active = [c for c in members if c.status not in ("INACTIVE",)]
    paid = 0
    today = quotas.local_today()
    for c in active:
        sub = quotas.active_subscription(c.id, today)
        if sub and sub.price > 0:
            paid += 1
    ratio_needed = -(-len(active) // int(data["commercial_ratio"]["paid_per_active"]))  # arrondi supérieur
    grace = (utcnow() - group.created_at) < timedelta(days=int(data["commercial_ratio"]["grace_days_new_group"]))
    scores = [float(c.performance_score or 0.7) for c in active]
    reliability = sum(scores) / len(scores) if scores else 0
    available = sum(1 for c in active if c.status in ("AVAILABLE", "OFFER_PENDING", "ON_DELIVERY"))
    since = utcnow() - timedelta(days=30)
    unassigned = Session.scalar(select(func.count()).select_from(Delivery).where(
        Delivery.pickup_commune_id == group.commune_id, Delivery.escalated_at >= since)) or 0
    ratio_ok = paid >= ratio_needed or grace
    health = round(0.4 * reliability + 0.3 * (available / len(active) if active else 0) + 0.3 * (1 if ratio_ok else 0.4)
                   - min(0.3, unassigned * 0.02), 3)
    label = "Bonne" if health >= 0.7 else ("À surveiller" if health >= 0.5 else "Fragile")
    return {"members": len(members), "active": len(active), "paid": paid, "ratio_needed": ratio_needed,
            "ratio_ok": ratio_ok, "grace": grace, "reliability": round(reliability, 3), "available_now": available,
            "unassigned_30d": unassigned, "health": max(0.0, health), "label": label,
            "commercial_capacity": paid * 1}


def _group_cycle(group, data):
    st = group_state(group, data)
    group.health_index, group.health_label, group.health_details = st["health"], st["label"], st
    group.commercial_capacity = st["paid"]
    group.operational_capacity = st["active"] * int(data["capacity"]["offers_per_courier_month"])
    if not st["ratio_ok"]:
        last = Session.scalar(select(RegulationDecision).where(
            RegulationDecision.decision_type == "ratio", RegulationDecision.scope_id == group.id,
            RegulationDecision.created_at >= utcnow() - timedelta(days=7)))
        if not last:
            _decision("ratio", "group", group.id, st, [f"paid_per_active={data['commercial_ratio']['paid_per_active']}"],
                      {"missing_paid": st["ratio_needed"] - st["paid"]},
                      f"Ratio commercial insuffisant : {st['paid']} package(s) payant(s) pour {st['active']} "
                      f"coursier(s) actif(s) (minimum {st['ratio_needed']}). Le recrutement du groupe est gelé.")
            if group.leader_courier_id:
                leader = Session.get(Courier, group.leader_courier_id)
                notify(leader.user_id, "group", "Ratio commercial du groupe",
                       "Le groupe n'atteint pas le ratio requis : les nouvelles recrues sont suspendues.",
                       link="/coursier/groupe", dedup_key=f"ratio:{group.id}:{quotas.local_today()}")
    return st


# ------------------------------------------------------------------ upgrades (§9)
def upgrade_eligibility(courier, data=None):
    data = data or rules.current()
    crit = data["upgrade"]
    sub = quotas.active_subscription(courier.id)
    if not sub:
        return False, ["Aucun package actif."], {}
    nxt = rules.next_package(sub.package_code, data)
    if not nxt:
        return False, ["Package maximal déjà détenu."], {}
    m, s = performance.refresh(courier)
    usage = quotas.consumed_in(sub) / max(1, sub.monthly_quota)
    checks = {
        "deliveries": (m["deliveries"] >= crit["min_deliveries"], m["deliveries"], crit["min_deliveries"]),
        "success_rate": ((m["success_rate"] or 0) >= crit["min_success_rate"], m["success_rate"],
                         crit["min_success_rate"]),
        "on_time_rate": ((m["on_time_rate"] or 0) >= crit["min_on_time_rate"], m["on_time_rate"],
                         crit["min_on_time_rate"]),
        "acceptance_rate": ((m["acceptance_rate"] or 0) >= crit["min_acceptance_rate"], m["acceptance_rate"],
                            crit["min_acceptance_rate"]),
        "reliability": (s >= crit["min_reliability"], s, crit["min_reliability"]),
        "usage": (usage >= crit["min_usage_ratio"], round(usage, 3), crit["min_usage_ratio"]),
        "no_sanction": (not _has_recent_sanction(courier), None, None),
    }
    group = Session.get(CourierGroup, courier.group_id) if courier.group_id else None
    if group and group.health_details and not group.health_details.get("ratio_ok", True):
        checks["group_ratio"] = (False, None, None)
    failed = [k for k, (ok, _, _) in checks.items() if not ok]
    return not failed, failed, {"to": nxt["code"], "from": sub.package_code,
                                "checks": {k: {"ok": ok, "value": v, "min": mn} for k, (ok, v, mn) in checks.items()}}


def _has_recent_sanction(courier):
    from ..models import Sanction
    return bool(Session.scalar(select(Sanction.id).where(Sanction.courier_id == courier.id,
                                                         Sanction.status.in_(("active", "contested")))))


def _upgrade_cycle(courier, data):
    if Session.scalar(select(UpgradeProposal.id).where(UpgradeProposal.courier_id == courier.id,
                                                       UpgradeProposal.status.in_(("proposed", "accepted")))):
        return None
    ok, failed, info = upgrade_eligibility(courier, data)
    if not ok:
        return None
    dec = _decision("upgrade", "courier", courier.id, info, [f"criteria={data['upgrade']}"], {"to": info["to"]},
                    f"Critères d'upgrade remplis : accès proposé à {info['to']}.", status="applied")
    up = UpgradeProposal(courier_id=courier.id, from_package=info["from"], to_package=info["to"], status="proposed",
                         reason=dec.reason, decision_id=dec.id,
                         expires_at=utcnow() + timedelta(days=int(data["upgrade"]["proposal_days"])))
    Session.add(up)
    Session.flush()
    emit("upgrade.proposed", up.id, courier_id=courier.id, package=info["to"])
    notify(courier.user_id, "upgrade", "Proposition d'upgrade",
           f"Votre activité vous ouvre l'accès au package {rules.package(info['to'], data)['name']}.",
           link="/coursier/packages", email=True)
    return up


def suspend_upgrade(actor, proposal_id, reason):
    access.require(access.can_regulate(actor), "Réservé à la régulation.")
    up = Session.get(UpgradeProposal, proposal_id or "")
    if not up or up.status not in ("proposed", "accepted"):
        raise NotFound("Proposition introuvable.")
    up.status = "suspended"
    audit(actor, "upgrade.suspended", "upgrade", up.id, reason=reason)


# ------------------------------------------------------------------ cycle complet
def run_daily():
    data = rules.current()
    out = {"communes": 0, "groups": 0, "upgrades": 0}
    for c in Session.scalars(select(Commune).where(Commune.active.is_(True))).all():
        _commune_cycle(c, data)
        out["communes"] += 1
    for g in Session.scalars(select(CourierGroup).where(CourierGroup.status != "closed")).all():
        _group_cycle(g, data)
        out["groups"] += 1
    for courier in Session.scalars(select(Courier).where(Courier.verification_status == "verified",
                                                         Courier.status.notin_(("INACTIVE", "SUSPENDED")))).all():
        if _upgrade_cycle(courier, data):
            out["upgrades"] += 1
    # fin de période d'intégration
    today = quotas.local_today()
    for courier in Session.scalars(select(Courier).where(Courier.integration_until == today)):
        notify(courier.user_id, "account", "Fin de la période d'intégration",
               "Vous pouvez désormais souscrire au premier package payant.", link="/coursier/packages",
               dedup_key=f"integ:{courier.id}")
    return out


def decisions(user, dtype=None, status=None, limit=300):
    q = select(RegulationDecision).order_by(RegulationDecision.created_at.desc())
    if dtype:
        q = q.where(RegulationDecision.decision_type == dtype)
    if status:
        q = q.where(RegulationDecision.status == status)
    rows = Session.scalars(q.limit(limit)).all()
    scope = access.commune_ids_in_scope(user)
    if scope is None:
        return rows
    return [d for d in rows if d.scope_type != "commune" or d.scope_id in scope]


def network_overview(user):
    out = []
    for c in geo.communes(user):
        out.append({"commune": c, **commune_capacity(c)})
    return out


def paid_subscriptions_count():
    return Session.scalar(select(func.count()).select_from(PackageSubscription).where(
        PackageSubscription.status == "active", PackageSubscription.price > 0)) or 0
