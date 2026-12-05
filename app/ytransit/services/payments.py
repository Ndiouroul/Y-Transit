"""Paiements des coursiers, packages, upgrades et Direct Offers (README §6.4, §9, §11, §20.4).

Paiement → confirmation → effet métier, jamais l'inverse :
- Wave / Orange Money : confirmation serveur à serveur signée (HMAC-SHA256 du corps avec le secret partagé) ;
  sans webhook, vérification manuelle par une personne habilitée ;
- espèces : saisie par l'exploitation, confirmation par une AUTRE personne habilitée (double contrôle).
Accès aux packages : Classic, packages déjà détenus et inférieurs, et le package d'une proposition d'upgrade
acceptée (§9.4) ; le premier package payant est accessible à la fin de la période d'intégration.
"""
import hashlib
import hmac
from datetime import timedelta

from flask import current_app
from sqlalchemy import select

from ..db import Session, lock_row
from ..models import (Commune, Courier, DirectOffersTransaction, PackageSubscription, Payment, QuotaMovement,
                      UpgradeProposal)
from ..utils import Conflict, DomainError, NotFound, money, utcnow
from . import access, quotas, rules
from .common import audit, emit, next_number, notify

METHODS = {"wave": "Wave", "orange_money": "Orange Money", "cash": "Espèces"}
STATUS = {"initiated": "Initié", "under_review": "En vérification", "confirmed": "Confirmé", "failed": "Échoué",
          "cancelled": "Annulé", "refunded": "Remboursé"}


# ------------------------------------------------------------------ accès aux packages
def allowed_packages(courier):
    data = rules.current()
    pk = rules.packages(data)
    codes = [p["code"] for p in pk]
    level = 0
    for sub in Session.scalars(select(PackageSubscription).where(
            PackageSubscription.courier_id == courier.id,
            PackageSubscription.status.in_(("active", "ended", "replaced")))):
        if sub.package_code in codes:
            level = max(level, codes.index(sub.package_code))
    if courier.integration_until and quotas.local_today() >= courier.integration_until:
        level = max(level, 1)
    for up in Session.scalars(select(UpgradeProposal).where(UpgradeProposal.courier_id == courier.id,
                                                            UpgradeProposal.status.in_(("accepted", "activated")))):
        if up.to_package in codes:
            level = max(level, codes.index(up.to_package))
    return [p for i, p in enumerate(pk) if i <= level]


def subscribe(courier, package_code, method, for_next_cycle=False):
    if courier.verification_status != "verified":
        raise DomainError("Profil non vérifié.")
    allowed = {p["code"] for p in allowed_packages(courier)}
    if package_code not in allowed:
        raise DomainError("Ce package n'est pas encore accessible : il nécessite une proposition d'upgrade.")
    if method not in METHODS:
        raise DomainError("Moyen de paiement invalide.")
    current = quotas.active_subscription(courier.id)
    if not for_next_cycle and current and current.package_code == package_code:
        raise Conflict("Ce package est déjà actif sur le cycle en cours.")
    if not for_next_cycle and current and current.price > 0:
        codes = [p["code"] for p in rules.packages()]
        if codes.index(package_code) <= codes.index(current.package_code):
            raise DomainError("Un changement vers un package inférieur prend effet au cycle suivant.")
    upgrade = Session.scalar(select(UpgradeProposal).where(UpgradeProposal.courier_id == courier.id,
                                                           UpgradeProposal.to_package == package_code,
                                                           UpgradeProposal.status == "accepted"))
    sub = quotas.create_paid_subscription(courier, package_code, upgrade, start_today=not for_next_cycle)
    pay = _payment(courier, "subscription", sub.id, sub.price, method)
    sub.payment_id = pay.id
    audit(courier.user_id, "package.subscription_requested", "subscription", sub.id,
          after={"package": package_code, "method": method})
    return sub, pay


def _payment(courier, purpose, target_id, amount, method, quantity=0):
    pay = Payment(reference=next_number("PAY"), courier_id=courier.id, purpose=purpose, target_id=target_id,
                  amount=money(amount), method=method, quantity=quantity,
                  status="initiated" if method != "cash" else "under_review")
    Session.add(pay)
    Session.flush()
    emit("payment.initiated", pay.id, payment_id=pay.id, courier_id=courier.id, amount=pay.amount, method=method)
    return pay


def declare_mobile_payment(courier, payment_id, provider_reference):
    """Le coursier indique la référence de sa transaction mobile ; la vérification reste à faire."""
    pay = Session.get(Payment, payment_id or "")
    if not pay or pay.courier_id != courier.id:
        raise NotFound("Paiement introuvable.")
    if pay.status != "initiated" or pay.method == "cash":
        raise DomainError("Ce paiement n'attend pas de référence.")
    ref = (provider_reference or "").strip()[:64]
    if len(ref) < 4:
        raise DomainError("Référence de transaction invalide.")
    if Session.scalar(select(Payment.id).where(Payment.provider_reference == ref)):
        raise Conflict("Cette référence de transaction a déjà été utilisée.")
    pay.provider_reference, pay.status = ref, "under_review"
    return pay


def cancel(courier, payment_id):
    pay = Session.scalar(lock_row(select(Payment).where(Payment.id == payment_id)))
    if not pay or pay.courier_id != courier.id or pay.status not in ("initiated", "under_review"):
        raise DomainError("Paiement non annulable.")
    pay.status = "cancelled"
    if pay.purpose == "subscription":
        sub = Session.get(PackageSubscription, pay.target_id)
        if sub and sub.status == "pending_payment":
            sub.status, sub.closed_reason = "cancelled", "Paiement annulé"
    return pay


def provider_webhook(provider, raw_body, signature, data):
    """Confirmation signée d'un opérateur (Wave / Orange Money). Idempotente."""
    secret = current_app.config.get({"wave": "WAVE_WEBHOOK_SECRET",
                                     "orange_money": "ORANGE_MONEY_WEBHOOK_SECRET"}.get(provider, ""), "")
    if not secret:
        raise NotFound("Intégration non configurée.")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, (signature or "").removeprefix("sha256=")):
        raise DomainError("Signature invalide.")
    ref = str(data.get("payment_reference") or "")
    pay = Session.scalar(lock_row(select(Payment).where(Payment.reference == ref)))
    if not pay or pay.method != provider:
        raise NotFound("Paiement inconnu.")
    if pay.status == "confirmed":
        return pay
    if data.get("status") != "succeeded":
        pay.status = "failed"
        pay.note = str(data.get("reason") or "")[:255]
        return pay
    if money(data.get("amount")) != pay.amount:
        pay.status, pay.note = "under_review", "Montant reçu différent du montant attendu"
        return pay
    pay.provider_reference = pay.provider_reference or str(data.get("transaction_id") or "")[:64] or None
    _confirm(pay, None, "webhook")
    return pay


def record_cash(actor, courier_id, purpose, target, amount):
    """Paiement en espèces saisi par l'exploitation (devra être confirmé par une autre personne)."""
    access.require(access.has_role(actor, "admin", "accountant", "ops_manager"), "Réservé à l'exploitation.")
    courier = Session.get(Courier, courier_id or "")
    if not courier:
        raise NotFound("Coursier introuvable.")
    if purpose == "subscription":
        sub, pay = subscribe(courier, target, "cash")
    else:
        raise DomainError("Les Direct Offers s'achètent depuis l'espace coursier.")
    if money(amount) != pay.amount:
        raise DomainError(f"Montant attendu : {pay.amount}.")
    pay.recorded_by_id = actor.id
    audit(actor, "payment.cash_recorded", "payment", pay.id, after={"amount": pay.amount})
    return pay


def confirm_manual(actor, payment_id, note=""):
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    pay = Session.scalar(lock_row(select(Payment).where(Payment.id == payment_id)))
    if not pay:
        raise NotFound("Paiement introuvable.")
    if pay.status not in ("under_review", "initiated"):
        raise DomainError("Ce paiement n'est pas à confirmer.")
    if pay.recorded_by_id and pay.recorded_by_id == actor.id:
        raise DomainError("Double contrôle : la confirmation doit être faite par une autre personne.")
    if pay.method != "cash" and not pay.provider_reference:
        raise DomainError("Référence opérateur manquante : vérifiez la transaction avant de confirmer.")
    pay.note = (note or "")[:255]
    _confirm(pay, actor, "manual")
    audit(actor, "payment.confirmed", "payment", pay.id, after={"amount": pay.amount}, reason=note)
    return pay


def reject(actor, payment_id, reason):
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    pay = Session.get(Payment, payment_id or "")
    if not pay or pay.status not in ("under_review", "initiated"):
        raise DomainError("Paiement non rejetable.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    pay.status, pay.note = "failed", reason.strip()[:255]
    if pay.purpose == "subscription":
        sub = Session.get(PackageSubscription, pay.target_id)
        if sub and sub.status == "pending_payment":
            sub.status, sub.closed_reason = "cancelled", "Paiement rejeté"
    courier = Session.get(Courier, pay.courier_id)
    notify(courier.user_id, "payment", "Paiement non validé", reason.strip(), link="/coursier/paiements")
    audit(actor, "payment.rejected", "payment", pay.id, reason=reason)
    return pay


def _confirm(pay, actor, source):
    pay.status, pay.confirmed_at, pay.confirmation_source = "confirmed", utcnow(), source
    pay.confirmed_by_id = getattr(actor, "id", None)
    emit("payment.confirmed", pay.id, payment_id=pay.id, courier_id=pay.courier_id, amount=pay.amount)
    courier = Session.get(Courier, pay.courier_id)
    if pay.purpose == "subscription":
        sub = Session.get(PackageSubscription, pay.target_id)
        if sub.status == "pending_payment":
            if sub.period_start > quotas.local_today():
                sub.status = "active"  # activé à l'avance pour le cycle suivant : quota accordé au 1er
                sub.activated_at = utcnow()
                quotas.grant(sub, sub.monthly_quota, f"grant:{sub.id}", "Quota du cycle (renouvellement anticipé)")
                emit("subscription.activated", sub.id, amount=sub.price, method=pay.method,
                     dims={"party_id": sub.courier_id, "item_id": sub.package_code, "category": "package"})
            else:
                quotas.activate_subscription(sub, pay)
            if sub.upgrade_id:
                up = Session.get(UpgradeProposal, sub.upgrade_id)
                if up:
                    up.status = "activated"
                    emit("upgrade.activated", up.id, courier_id=courier.id, package=up.to_package)
    elif pay.purpose == "direct_offers":
        acc = quotas.direct_offers_account(courier.id, create=True)
        unit = money(pay.amount / pay.quantity) if pay.quantity else money(0)
        Session.add(DirectOffersTransaction(account_id=acc.id, courier_id=courier.id, transaction_type="purchase",
                                            quantity=pay.quantity, amount=pay.amount, unit_price=unit,
                                            reference=f"purchase:{pay.id}", reason=pay.target_id))
        Session.flush()
        emit("direct_offers.purchased", pay.id, amount=pay.amount, method=pay.method, quantity=pay.quantity,
             dims={"party_id": courier.id, "item_id": pay.target_id, "category": "direct_offers"})
        notify(courier.user_id, "payment", "Direct Offers créditées", f"{pay.quantity} crédit(s) ajouté(s).",
               link="/coursier/offres")
        from .couriers import refresh_quota_state
        refresh_quota_state(courier)
    if pay.purpose == "subscription":
        notify(courier.user_id, "payment", "Paiement confirmé", f"{pay.reference} — {pay.amount} FCFA.",
               link="/coursier/paiements")


def refund(actor, payment_id, reason):
    """Remboursement : souscription non encore utilisée, ou crédits Direct Offers non consommés."""
    access.require(access.has_role(actor, "admin", "accountant"), "Réservé à la comptabilité.")
    pay = Session.scalar(lock_row(select(Payment).where(Payment.id == payment_id)))
    if not pay or pay.status != "confirmed":
        raise DomainError("Seul un paiement confirmé est remboursable.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Justification obligatoire (10 caractères minimum).")
    courier = quotas.lock_courier(pay.courier_id)
    amount = pay.amount
    if pay.purpose == "subscription":
        sub = Session.get(PackageSubscription, pay.target_id)
        if sub.status == "active" and quotas.consumed_in(sub) > 0:
            raise DomainError("Des offres ont déjà été présentées sur ce package : remboursement impossible.")
        remaining = quotas.monthly_balance(sub)
        if remaining > 0:
            quotas._add(QuotaMovement,
                        courier_id=courier.id, subscription_id=sub.id, movement_type="expire",
                        quantity=-remaining, reference=f"refund:{sub.id}", reason="Remboursement")
        sub.status, sub.closed_reason, sub.compensation_evaluated = "cancelled", "Remboursé", True
        quotas.ensure_classic(courier)
    else:
        balance = quotas.direct_offers_balance(courier.id)
        bought = pay.quantity
        if balance < bought:
            raise DomainError(f"Crédits déjà consommés : solde {balance} < {bought} achetés.")
        acc = quotas.direct_offers_account(courier.id)
        Session.add(DirectOffersTransaction(account_id=acc.id, courier_id=courier.id, transaction_type="refund",
                                            quantity=-bought, amount=amount, unit_price=money(amount / bought),
                                            reference=f"refund:{pay.id}", reason=reason.strip()[:255],
                                            actor_id=actor.id))
    pay.status, pay.refunded_amount = "refunded", amount
    emit("payment.refunded", pay.id, amount=amount, method=pay.method, purpose=pay.purpose,
         dims={"party_id": courier.id, "category": pay.purpose})
    audit(actor, "payment.refunded", "payment", pay.id, after={"amount": amount}, reason=reason)
    from .couriers import refresh_quota_state
    refresh_quota_state(courier)
    return pay


# ------------------------------------------------------------------ Direct Offers (§11)
def direct_offers_products():
    return rules.current()["direct_offers"]["products"]


def direct_offers_eligibility(courier):
    """Achat possible si la commune est activée ET si le coursier détient le package maximal (§11.2)."""
    data = rules.current()["direct_offers"]
    reasons = []
    commune = Session.get(Commune, courier.commune_id)
    if data.get("require_commune_activation", True) and not commune.direct_offers_enabled:
        reasons.append("Les Direct Offers ne sont pas activées dans votre commune.")
    sub = quotas.active_subscription(courier.id)
    if data.get("require_max_package", True) and not (sub and rules.is_max_package(sub.package_code)):
        reasons.append("Réservé aux coursiers détenant le package maximal.")
    if not data.get("products"):
        reasons.append("Aucun produit Direct Offers n'est encore proposé.")
    return reasons


def buy_direct_offers(courier, product_code, method):
    reasons = direct_offers_eligibility(courier)
    if reasons:
        raise DomainError(" ".join(reasons))
    prod = next((p for p in direct_offers_products() if p["code"] == product_code), None)
    if not prod:
        raise DomainError("Produit inconnu.")
    if method not in ("wave", "orange_money"):
        raise DomainError("Paiement mobile uniquement pour les Direct Offers.")
    if Session.scalar(select(Payment.id).where(Payment.courier_id == courier.id, Payment.purpose == "direct_offers",
                                               Payment.status.in_(("initiated", "under_review")))):
        raise DomainError("Un achat de Direct Offers est déjà en cours.")
    return _payment(courier, "direct_offers", prod["code"], money(prod["price"]), method, int(prod["quantity"]))


def set_direct_offers_commune(actor, commune_id, enabled, reason):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'exploitation.")
    c = Session.get(Commune, commune_id or "")
    if not c:
        raise NotFound("Commune introuvable.")
    if len((reason or "").strip()) < 10:
        raise DomainError("Justification obligatoire (demande excédentaire constatée).")
    before = c.direct_offers_enabled
    c.direct_offers_enabled = bool(enabled)
    audit(actor, "direct_offers.commune_toggled", "commune", c.id, {"enabled": before}, {"enabled": c.direct_offers_enabled},
          reason)


# ------------------------------------------------------------------ propositions d'upgrade (§9)
def respond_upgrade(courier, proposal_id, accept):
    up = Session.get(UpgradeProposal, proposal_id or "")
    if not up or up.courier_id != courier.id:
        raise NotFound("Proposition introuvable.")
    if up.status != "proposed":
        raise DomainError("Cette proposition n'est plus ouverte.")
    if up.expires_at and up.expires_at < utcnow():
        up.status = "expired"
        raise DomainError("Proposition expirée.")
    up.status, up.responded_at = ("accepted" if accept else "refused"), utcnow()
    emit("upgrade.accepted" if accept else "upgrade.refused", up.id, courier_id=courier.id, package=up.to_package)
    return up


def expire_upgrades():
    n = 0
    for up in Session.scalars(select(UpgradeProposal).where(UpgradeProposal.status == "proposed",
                                                            UpgradeProposal.expires_at < utcnow())):
        up.status = "expired"
        n += 1
    return n


def payments_of(courier_id, limit=100):
    return Session.scalars(select(Payment).where(Payment.courier_id == courier_id)
                           .order_by(Payment.created_at.desc()).limit(limit)).all()


def to_review(limit=200):
    return Session.scalars(select(Payment).where(Payment.status.in_(("under_review", "initiated")))
                           .order_by(Payment.created_at).limit(limit)).all()


def recent(limit=200):
    return Session.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(limit)).all()


def cleanup_stale(hours=72):
    """Paiements initiés jamais finalisés : annulés après le délai (la souscription en attente aussi)."""
    limit = utcnow() - timedelta(hours=hours)
    n = 0
    for pay in Session.scalars(select(Payment).where(Payment.status == "initiated", Payment.created_at < limit)):
        pay.status, pay.note = "cancelled", "Non finalisé dans le délai"
        if pay.purpose == "subscription":
            sub = Session.get(PackageSubscription, pay.target_id)
            if sub and sub.status == "pending_payment":
                sub.status, sub.closed_reason = "cancelled", "Paiement non finalisé"
        n += 1
    return n
