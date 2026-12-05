"""Packages, souscriptions et registres de consommation (README §6, §11.3, §20).

Trois registres strictement séparés (invariant 6) :
- quota mensuel : QuotaMovement (grant / consume / expire / adjust) rattaché à une souscription ;
- compensations : CompensationMovement (block_granted / consume / expire / adjust) ;
- Direct Offers : DirectOffersTransaction (purchase / consume / refund / adjust), sans expiration.

Une offre présentée consomme exactement UNE unité d'UNE source, choisie selon l'ordre versionné des règles
(§20.3). La référence de mouvement = identifiant de l'offre : une double consommation est impossible.
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import (CompensationMovement, CompensationRight, Courier, DirectOffersAccount, DirectOffersTransaction,
                      PackageSubscription, QuotaMovement)
from ..utils import DomainError, money, utcnow
from . import rules
from .common import audit, emit, notify

SOURCES = {"monthly": "Quota mensuel", "compensation": "Compensation", "direct_offers": "Direct Offers"}


# ------------------------------------------------------------------ cycles
def local_today():
    from zoneinfo import ZoneInfo
    from datetime import datetime
    from flask import current_app
    return datetime.now(ZoneInfo(current_app.config.get("TIMEZONE", "Africa/Dakar"))).date()


def cycle_bounds(day=None):
    """Cycle mensuel calendaire (renouvellement le 1er, §33.1)."""
    day = day or local_today()
    start = day.replace(day=1)
    end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    return start, end


def utc_bounds(start, end):
    """Bornes UTC naïves d'un intervalle de jours locaux (fin incluse)."""
    from zoneinfo import ZoneInfo
    from datetime import datetime, time
    from flask import current_app
    tz = ZoneInfo(current_app.config.get("TIMEZONE", "Africa/Dakar"))
    a = datetime.combine(start, time.min, tzinfo=tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    b = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return a, b


# ------------------------------------------------------------------ mouvements idempotents
def _add(model, **fields):
    try:
        with Session.begin_nested():
            obj = model(**fields)
            Session.add(obj)
            Session.flush()
        return obj, True
    except IntegrityError:
        return Session.scalar(select(model).where(model.reference == fields["reference"])), False


# ------------------------------------------------------------------ souscriptions
def active_subscription(courier_id, day=None):
    day = day or local_today()
    return Session.scalar(select(PackageSubscription).where(
        PackageSubscription.courier_id == courier_id, PackageSubscription.status == "active",
        PackageSubscription.period_start <= day, PackageSubscription.period_end >= day)
        .order_by(PackageSubscription.activated_at.desc()))


def ensure_classic(courier, day=None):
    """Tout coursier vérifié dispose au minimum du Classic sur le cycle courant (§6.3, §8.4)."""
    day = day or local_today()
    sub = active_subscription(courier.id, day)
    if sub:
        return sub
    start, end = cycle_bounds(day)
    data, version = rules.current(), rules.version_number()
    classic = rules.packages(data)[0]
    sub = PackageSubscription(courier_id=courier.id, package_code=classic["code"], rules_version=version,
                              price=Decimal("0"), monthly_quota=int(classic["monthly_quota"]),
                              compensation_cap=0, period_start=start, period_end=end, status="active",
                              activated_at=utcnow())
    Session.add(sub)
    Session.flush()
    grant(sub, int(classic["monthly_quota"]), f"grant:{sub.id}", "Quota du cycle")
    emit("package.activated", sub.id, courier_id=courier.id, package=classic["code"], price="0")
    return sub


def grant(sub, quantity, reference, reason=""):
    return _add(QuotaMovement, courier_id=sub.courier_id, subscription_id=sub.id, movement_type="grant",
                quantity=int(quantity), reference=reference, reason=reason)


def monthly_balance(sub):
    if not sub:
        return 0
    return int(Session.scalar(select(func.coalesce(func.sum(QuotaMovement.quantity), 0))
                              .where(QuotaMovement.subscription_id == sub.id)) or 0)


def consumed_in(sub):
    return -int(Session.scalar(select(func.coalesce(func.sum(QuotaMovement.quantity), 0)).where(
        QuotaMovement.subscription_id == sub.id, QuotaMovement.movement_type == "consume")) or 0)


def create_paid_subscription(courier, package_code, upgrade=None, start_today=True):
    """Souscription payante en attente de paiement (activée seulement après confirmation, §20.4)."""
    data = rules.current()
    pkg = rules.package(package_code, data)
    if not pkg or float(pkg["price"]) <= 0:
        raise DomainError("Package payant inconnu.")
    if Session.scalar(select(PackageSubscription.id).where(PackageSubscription.courier_id == courier.id,
                                                           PackageSubscription.status == "pending_payment")):
        raise DomainError("Une souscription attend déjà un paiement : finalisez-la ou annulez-la.")
    today = local_today()
    if start_today:
        start, end = today, cycle_bounds(today)[1]
    else:  # renouvellement anticipé pour le cycle suivant
        nxt = cycle_bounds(today)[1] + timedelta(days=1)
        start, end = cycle_bounds(nxt)
    sub = PackageSubscription(courier_id=courier.id, package_code=pkg["code"], rules_version=rules.version_number(),
                              price=money(pkg["price"]), monthly_quota=int(pkg["monthly_quota"]),
                              compensation_cap=int(pkg["compensation_cap"]), period_start=start, period_end=end,
                              status="pending_payment", upgrade_id=getattr(upgrade, "id", None))
    Session.add(sub)
    Session.flush()
    return sub


def activate_subscription(sub, payment):
    """Activation après paiement confirmé. En cours de cycle, le nouveau package remplace l'ancien et son quota
    tient compte des offres déjà présentées sur le cycle (pas de double droit, §33.1)."""
    if sub.status != "pending_payment":
        return sub
    today = local_today()
    current = active_subscription(sub.courier_id, max(today, sub.period_start))
    already = 0
    if current and current.id != sub.id and current.period_start <= sub.period_start <= current.period_end:
        already = consumed_in(current)
        remaining = monthly_balance(current)
        if remaining > 0:
            _add(QuotaMovement, courier_id=current.courier_id, subscription_id=current.id, movement_type="expire",
                 quantity=-remaining, reference=f"replaced:{current.id}", reason="Remplacé par un package supérieur")
        current.status, current.replaced_by_id = "replaced", sub.id
        current.closed_reason = f"Remplacé par {sub.package_code}"
        current.compensation_evaluated = True  # le cycle est évalué sur la nouvelle souscription
    sub.status, sub.payment_id, sub.activated_at = "active", payment.id, utcnow()
    grant(sub, max(0, sub.monthly_quota - already), f"grant:{sub.id}",
          f"Quota du cycle ({already} offre(s) déjà présentée(s) ce cycle)" if already else "Quota du cycle")
    emit("package.activated", sub.id, courier_id=sub.courier_id, package=sub.package_code, price=sub.price)
    emit("subscription.activated", sub.id, amount=sub.price, method=payment.method,
         dims={"party_id": sub.courier_id, "item_id": sub.package_code, "category": "package"})
    courier = Session.get(Courier, sub.courier_id)
    notify(courier.user_id, "package", "Package activé",
           f"{rules.package(sub.package_code, rules.by_version(sub.rules_version))['name']} : "
           f"{sub.monthly_quota} offres sur le cycle.", link="/coursier/offres")
    from .couriers import refresh_quota_state
    refresh_quota_state(courier)
    return sub


def renew_cycles(today=None):
    """Fin de cycle : expiration des reliquats, Classic pour le nouveau cycle, souscriptions anticipées activées."""
    today = today or local_today()
    ended = 0
    for sub in Session.scalars(select(PackageSubscription).where(PackageSubscription.status == "active",
                                                                 PackageSubscription.period_end < today)):
        remaining = monthly_balance(sub)
        if remaining > 0:
            _add(QuotaMovement, courier_id=sub.courier_id, subscription_id=sub.id, movement_type="expire",
                 quantity=-remaining, reference=f"expire:{sub.id}", reason="Fin du cycle mensuel")
        sub.status, sub.closed_reason = "ended", "Fin du cycle"
        ended += 1
    for sub in Session.scalars(select(PackageSubscription).where(PackageSubscription.status == "pending_payment",
                                                                 PackageSubscription.period_end < today)):
        sub.status, sub.closed_reason = "cancelled", "Paiement non reçu avant la fin du cycle"
    for courier in Session.scalars(select(Courier).where(Courier.verification_status == "verified",
                                                         Courier.status != "INACTIVE")):
        if not active_subscription(courier.id, today):
            ensure_classic(courier, today)
            from .couriers import refresh_quota_state
            refresh_quota_state(courier)
    return ended


# ------------------------------------------------------------------ compensations et Direct Offers : soldes
def compensation_available(courier_id):
    """Unités de compensation libérées (blocs accordés) non encore consommées ni expirées."""
    return int(Session.scalar(select(func.coalesce(func.sum(CompensationMovement.quantity), 0)).where(
        CompensationMovement.courier_id == courier_id)) or 0)


def compensation_pending(courier_id):
    """Potentiel restant à libérer par blocs (droits non épuisés ni expirés)."""
    total = 0
    for r in Session.scalars(select(CompensationRight).where(CompensationRight.courier_id == courier_id,
                                                             CompensationRight.status.in_(("pending", "active")))):
        released = int(Session.scalar(select(func.coalesce(func.sum(CompensationMovement.quantity), 0)).where(
            CompensationMovement.right_id == r.id, CompensationMovement.movement_type == "block_granted")) or 0)
        total += max(0, r.potential_amount - released)
    return total


def direct_offers_account(courier_id, create=False):
    acc = Session.scalar(select(DirectOffersAccount).where(DirectOffersAccount.courier_id == courier_id))
    if acc is None and create:
        acc = DirectOffersAccount(courier_id=courier_id)
        Session.add(acc)
        Session.flush()
    return acc


def direct_offers_balance(courier_id):
    return int(Session.scalar(select(func.coalesce(func.sum(DirectOffersTransaction.quantity), 0)).where(
        DirectOffersTransaction.courier_id == courier_id)) or 0)


def summary(courier):
    sub = active_subscription(courier.id)
    return {"subscription": sub, "package": rules.package(sub.package_code, rules.by_version(sub.rules_version))
            if sub else None,
            "quota": sub.monthly_quota if sub else 0, "consumed": consumed_in(sub) if sub else 0,
            "monthly_remaining": monthly_balance(sub), "compensation_available": compensation_available(courier.id),
            "compensation_pending": compensation_pending(courier.id),
            "direct_offers": direct_offers_balance(courier.id)}


def available_sources(courier):
    sub = active_subscription(courier.id)
    return {"monthly": monthly_balance(sub) > 0, "compensation": compensation_available(courier.id) > 0,
            "direct_offers": direct_offers_balance(courier.id) > 0}


def has_capacity(courier):
    return any(available_sources(courier).values())


# ------------------------------------------------------------------ consommation à la présentation (§6.5)
def consume_for_offer(courier, offer):
    """Consomme une unité d'une seule source pour une offre présentée. Appelée sous verrou du coursier."""
    if offer.quota_consumed:
        return offer.quota_source
    order = rules.current()["consumption_order"]
    sources = available_sources(courier)
    ref = f"offer:{offer.id}"
    for source in order:
        if not sources.get(source):
            continue
        if source == "monthly":
            sub = active_subscription(courier.id)
            mv, _ = _add(QuotaMovement, courier_id=courier.id, subscription_id=sub.id, movement_type="consume",
                         quantity=-1, reference=ref, reason=f"Offre {offer.id}")
        elif source == "compensation":
            right = Session.scalar(select(CompensationRight).where(CompensationRight.courier_id == courier.id,
                                                                   CompensationRight.status == "active")
                                   .order_by(CompensationRight.created_at))
            if right is None:
                continue
            mv, _ = _add(CompensationMovement, right_id=right.id, courier_id=courier.id, movement_type="consume",
                         quantity=-1, reference=ref, reason=f"Offre {offer.id}")
            from .compensation import refresh_right
            refresh_right(right)
        else:
            acc = direct_offers_account(courier.id, create=True)
            unit = _direct_unit_price(courier.id)
            mv, _ = _add(DirectOffersTransaction, account_id=acc.id, courier_id=courier.id, transaction_type="consume",
                         quantity=-1, unit_price=unit, amount=unit, reference=ref, reason=f"Offre {offer.id}")
            if unit > 0:
                emit("direct_offers.consumed", offer.id, amount=unit,
                     dims={"party_id": courier.id, "scope_id": courier.commune_id, "category": "direct_offers"})
        offer.quota_source, offer.quota_consumed, offer.quota_reference_id = source, True, mv.id
        emit("quota.consumed", offer.id, courier_id=courier.id, source=source, offer_id=offer.id)
        _low_quota_alert(courier)
        return source
    raise DomainError("Aucune source de quota disponible.")


def _direct_unit_price(courier_id):
    """Prix unitaire des crédits consommés (FIFO sur les achats) pour la reconnaissance du produit."""
    purchases = Session.scalars(select(DirectOffersTransaction).where(
        DirectOffersTransaction.courier_id == courier_id, DirectOffersTransaction.transaction_type == "purchase")
        .order_by(DirectOffersTransaction.created_at)).all()
    used = -int(Session.scalar(select(func.coalesce(func.sum(DirectOffersTransaction.quantity), 0)).where(
        DirectOffersTransaction.courier_id == courier_id,
        DirectOffersTransaction.transaction_type.in_(("consume", "refund")))) or 0)
    for p in purchases:
        if used < p.quantity:
            return money(p.unit_price)
        used -= p.quantity
    return Decimal("0")


def _low_quota_alert(courier):
    s = summary(courier)
    total = s["monthly_remaining"] + s["compensation_available"] + s["direct_offers"]
    sub = s["subscription"]
    if total == 0:
        notify(courier.user_id, "quota", "Quota épuisé",
               "Vous ne recevrez plus d'offres avant le renouvellement de votre quota.", link="/coursier/offres",
               dedup_key=f"quota0:{sub.id if sub else courier.id}")
    elif total <= 3:
        notify(courier.user_id, "quota", "Quota bientôt épuisé", f"Il vous reste {total} offre(s).",
               link="/coursier/offres", dedup_key=f"quota3:{sub.id if sub else courier.id}")


def adjust_monthly(actor, courier, quantity, reason):
    """Ajustement administratif justifié (mouvement compensatoire, jamais de modification)."""
    from . import access
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'exploitation.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Justification obligatoire (10 caractères minimum).")
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        raise DomainError("Quantité invalide.")
    sub = active_subscription(courier.id)
    if not sub or quantity == 0 or abs(quantity) > 500:
        raise DomainError("Ajustement impossible.")
    if monthly_balance(sub) + quantity < 0:
        raise DomainError("Le solde ne peut pas devenir négatif.")
    mv, _ = _add(QuotaMovement, courier_id=courier.id, subscription_id=sub.id, movement_type="adjust",
                 quantity=quantity, reference=f"adj:{utcnow().timestamp()}:{courier.id}", reason=reason.strip(),
                 actor_id=actor.id)
    audit(actor, "quota.adjusted", "courier", courier.id, after={"quantity": quantity}, reason=reason)
    from .couriers import refresh_quota_state
    refresh_quota_state(courier)
    return mv


def ledger(courier_id, limit=200):
    q = select(QuotaMovement).where(QuotaMovement.courier_id == courier_id).order_by(QuotaMovement.created_at.desc())
    return Session.scalars(q.limit(limit)).all()


def lock_courier(courier_id):
    return Session.scalar(lock_row(select(Courier).where(Courier.id == courier_id)))


def first_day_next_cycle(day=None):
    return cycle_bounds(day)[1] + timedelta(days=1)


def is_cycle_start(day):
    return isinstance(day, date) and day.day == 1
