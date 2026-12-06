"""Rôles et périmètres (README §5.4, §21.2).

Rôles d'exploitation : admin, ops_manager, territorial_manager (département ou commune), accountant, support.
Le coursier et le responsable de groupe ne sont pas des rôles d'exploitation : ils découlent du profil
coursier (Courier) et de la désignation du groupe ; le responsable n'a aucun pouvoir sur la distribution.
"""
from sqlalchemy import select

from ..db import Session
from ..models import Commune, CourierGroup
from ..utils import Forbidden, utcnow

ROLES = {
    "admin": "Administrateur global",
    "ops_manager": "Responsable opérationnel",
    "territorial_manager": "Gestionnaire territorial",
    "accountant": "Comptable",
    "support": "Support",
}
ROLE_SCOPES = {"admin": ("global",), "ops_manager": ("global",), "accountant": ("global",), "support": ("global",),
               "territorial_manager": ("department", "commune")}


def active_roles(user):
    if not user:
        return []
    now = utcnow()
    return [r for r in (user.roles or []) if r.active and (r.expires_at is None or r.expires_at > now)]


def role_names(user):
    names = {r.role for r in active_roles(user)}
    if user and user.is_owner:
        names.add("admin")
    return names


def has_role(user, *roles):
    return bool(role_names(user) & set(roles))


def is_staff(user):
    return bool(role_names(user))


def require(condition, message="Action non autorisée."):
    if not condition:
        raise Forbidden(message)


def commune_ids_in_scope(user):
    """None = tout le réseau ; sinon l'ensemble des communes gérées par l'utilisateur."""
    if has_role(user, "admin", "ops_manager", "accountant", "support"):
        return None
    ids = set()
    for r in active_roles(user):
        if r.role != "territorial_manager":
            continue
        if r.scope_type == "commune":
            ids.add(r.scope_id)
        elif r.scope_type == "department":
            ids |= set(Session.scalars(select(Commune.id).where(Commune.department_id == r.scope_id)))
    return ids


def covers_commune(user, commune_id):
    scope = commune_ids_in_scope(user)
    return scope is None or commune_id in scope


def require_commune(user, commune_id):
    require(covers_commune(user, commune_id), "Ce territoire ne fait pas partie de votre périmètre.")


def require_group(user, group_id):
    group = Session.get(CourierGroup, group_id or "")
    require(group is not None and covers_commune(user, group.commune_id),
            "Ce groupe ne fait pas partie de votre périmètre.")
    return group


def can_operate(user):
    return has_role(user, "admin", "ops_manager", "territorial_manager")


def can_regulate(user):
    """Approuver densité, upgrades, recrutements : responsables opérationnels et territoriaux."""
    return has_role(user, "admin", "ops_manager", "territorial_manager")


def can_finance(user):
    return has_role(user, "admin", "accountant")


def can_configure(user):
    """Modifier les règles commerciales / opérationnelles versionnées."""
    return has_role(user, "admin")
