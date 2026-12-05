"""Plan comptable et règles d'imputation de Y-Transit.

Dimensions : scope_id = commune, party_id = coursier ou partenaire, item_id = package / livraison,
category = type d'opération.

Flux :
- packages des coursiers : produit du mois à l'activation (paiement confirmé), remboursement en contre-écriture ;
- Direct Offers : crédits prépayés sans expiration → produits constatés d'avance (487), reconnus au fur et à
  mesure de la consommation (une offre présentée = un crédit) ;
- livraisons facturées aux partenaires à la livraison effective (créance 411), règlements reçus ;
- paiement à la livraison (COD) : fonds détenus par le coursier → remis en caisse → reversés au partenaire.
"""
from decimal import Decimal

from ..utils import money

CHART = {
    "101": ("Capital / apports", "equity"),
    "401": ("Fournisseurs", "liability"),
    "411": ("Partenaires — livraisons facturées", "asset"),
    "4191": ("Partenaires — fonds encaissés à reverser", "liability"),
    "4672": ("Coursiers — fonds collectés à remettre", "asset"),
    "487": ("Produits constatés d'avance — Direct Offers", "liability"),
    "521": ("Banque", "asset"),
    "5215": ("Wave — compte société", "asset"),
    "5216": ("Orange Money — compte société", "asset"),
    "571": ("Caisse", "asset"),
    "62": ("Charges d'exploitation", "expense"),
    "6226": ("Commissions des opérateurs de paiement", "expense"),
    "7061": ("Prestations de livraison", "revenue"),
    "7062": ("Abonnements coursiers (packages)", "revenue"),
    "7063": ("Direct Offers consommées", "revenue"),
    "709": ("Remboursements accordés", "revenue"),
}
REVENUE_ACCOUNTS = ("7061", "7062", "7063", "709")
COST_ACCOUNTS = ("6226",)
EXPENSE_ACCOUNTS = ("62",)
TREASURY_ACCOUNTS = ("521", "5215", "5216", "571")
RECEIVABLE_ACCOUNTS = ("411", "4672")
PAYABLE_ACCOUNTS = ("487", "4191", "401")
NON_NEGATIVE_ACCOUNTS = ("571", "487")

METHODS = {"bank": "521", "wave": "5215", "orange_money": "5216", "cash": "571"}

LABELS = {
    "subscription.activated": "Package coursier activé", "payment.refunded": "Remboursement coursier",
    "direct_offers.purchased": "Achat de Direct Offers", "direct_offers.consumed": "Direct Offer consommée",
    "direct_offers.refunded": "Remboursement de Direct Offers",
    "delivery.invoiced": "Livraison facturée", "delivery.fee_cancelled": "Annulation de facturation",
    "partner.payment.received": "Règlement partenaire", "cod.collected": "Encaissement à la livraison",
    "cod.remitted": "Remise des fonds par le coursier", "cod.reversed": "Reversement au partenaire",
    "expense.recorded": "Charge d'exploitation", "manual": "Écriture manuelle autorisée",
    "reversal": "Contre-passation",
}


def pair(debit, credit, amount):
    amount = money(amount)
    if amount == 0 or debit is None or credit is None or debit == credit:
        return []
    if amount < 0:
        debit, credit, amount = credit, debit, -amount
    return [(debit, amount, Decimal("0")), (credit, Decimal("0"), amount)]


def rules(event_type, p):
    amount = Decimal(str(p.get("amount") or 0))
    method = METHODS.get(p.get("method"))
    if event_type == "subscription.activated":
        return pair(method, "7062", amount)
    if event_type == "payment.refunded":
        target = {"subscription": "709", "direct_offers": "487"}.get(p.get("purpose"), "709")
        return pair(target, method, amount)
    if event_type == "direct_offers.purchased":
        return pair(method, "487", amount)
    if event_type == "direct_offers.consumed":
        return pair("487", "7063", amount)
    if event_type == "delivery.invoiced":
        return pair("411", "7061", amount)
    if event_type == "delivery.fee_cancelled":
        return pair("7061", "411", amount)
    if event_type == "partner.payment.received":
        return pair(method, "411", amount)
    if event_type == "cod.collected":
        return pair("4672", "4191", amount)
    if event_type == "cod.remitted":
        return pair(method, "4672", amount)
    if event_type == "cod.reversed":
        return pair("4191", method, amount)
    if event_type == "expense.recorded":
        return pair("6226" if p.get("category") == "payment_fees" else "62", method, amount)
    return []


def extra_dashboard(period, position):
    s = lambda v: str(money(v))  # noqa: E731
    return {
        "delivery_revenue": s(-period["7061"]), "subscription_revenue": s(-period["7062"]),
        "direct_offers_revenue": s(-period["7063"]), "refunds": s(period["709"]),
        "deferred_direct_offers": s(-position["487"]), "cod_held_by_couriers": s(position["4672"]),
        "cod_to_reverse": s(-position["4191"]),
    }
