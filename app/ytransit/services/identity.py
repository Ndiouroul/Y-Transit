"""Identité (Cons §4.1) : inscription par lien de validation, connexion, réinitialisation, appareils, rôles.

Parcours d'inscription d'un coursier (recrutement justifié, README §10) :
1. soumission de l'email (commune en recrutement ouvert, ou invitation issue d'une recommandation) ;
2. inscription en attente + lien de validation temporaire envoyé par email ;
3. vérification de l'email → complétion (pseudo, mot de passe, téléphone, moyen de transport, pièces) ;
4. le profil coursier est créé « à vérifier » : il ne reçoit aucune offre avant validation par l'exploitation.
"""
import re
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, or_, select
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import Session
from ..models import ActivationToken, Commune, LoginSession, Recommendation, RoleAssignment, User
from ..utils import Conflict, DomainError, NotFound, clean_email, clean_phone, sha256, token, utcnow
from . import access, mailer
from .common import audit, emit

PSEUDO_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,30}$")
STATES = {"pending_activation": "En attente d'activation", "active_incomplete": "Profil incomplet",
          "active": "Actif", "suspended": "Suspendu", "disabled": "Désactivé", "closed": "Clôturé"}


def validate_password(pwd, pwd2):
    pwd = pwd or ""
    if len(pwd) < 8 or not re.search(r"[A-Za-z]", pwd) or not re.search(r"\d", pwd):
        raise DomainError("Le mot de passe doit contenir au moins 8 caractères, dont des lettres et des chiffres.")
    if pwd != pwd2:
        raise DomainError("Les deux mots de passe ne correspondent pas.")


def user_by_login(identifier):
    ident = (identifier or "").strip().lower()
    if not ident:
        return None
    return Session.scalar(select(User).where(or_(func.lower(User.email) == ident, func.lower(User.pseudo) == ident)))


def issue_token(user, purpose, hours=None):
    raw = token(32)
    hours = hours or (current_app.config.get("ACTIVATION_TTL_HOURS", 72) if purpose == "activation" else 2)
    for old in Session.scalars(select(ActivationToken).where(ActivationToken.user_id == user.id,
                                                             ActivationToken.purpose == purpose,
                                                             ActivationToken.used_at.is_(None))):
        old.used_at = utcnow()  # un seul lien valide à la fois
    Session.add(ActivationToken(user_id=user.id, purpose=purpose, token_hash=sha256(raw),
                                expires_at=utcnow() + timedelta(hours=hours)))
    return raw


def get_token(raw, purpose):
    tok = Session.scalar(select(ActivationToken).where(ActivationToken.token_hash == sha256(raw or ""),
                                                       ActivationToken.purpose == purpose))
    if not tok or tok.used_at or tok.expires_at < utcnow():
        raise DomainError("Ce lien est invalide, déjà utilisé ou expiré. Demandez un nouveau lien.")
    return tok


def _send_link(user, raw, base_url, subject, intro):
    link = f"{base_url}/activation/{raw}"
    mailer.send_email(user.email, subject, "activation", link=link, role=intro, text=f"{subject} : {link}")


# ------------------------------------------------------------------ inscription coursier
def geo_tree():
    """Régions → départements → communes actives, pour le choix en cascade à l'inscription."""
    from ..models import Department, Region
    rows = Session.execute(select(Region, Department, Commune).join(Department, Department.region_id == Region.id)
                           .join(Commune, Commune.department_id == Department.id).where(Commune.active.is_(True))
                           .order_by(Region.name, Department.name, Commune.name)).all()
    regions = {}
    for r, d, c in rows:
        reg = regions.setdefault(r.id, {"id": r.id, "name": r.name, "departments": {}})
        dep = reg["departments"].setdefault(d.id, {"id": d.id, "name": d.name, "communes": []})
        dep["communes"].append({"id": c.id, "name": c.name})
    return [{**r, "departments": list(r["departments"].values())} for r in regions.values()]


def open_communes():
    return Session.scalars(select(Commune).where(Commune.active.is_(True), Commune.recruitment_open.is_(True))
                           .order_by(Commune.name)).all()


def start_courier_signup(email, first_name, last_name, commune_id, base_url, invitation=None):
    """Étapes 1–2 : inscription en attente + lien de validation. Ne révèle pas si l'email existe déjà."""
    email = clean_email(email)
    first_name, last_name = (first_name or "").strip()[:80], (last_name or "").strip()[:80]
    if len(first_name) < 2 or len(last_name) < 2:
        raise DomainError("Prénom et nom requis.")
    rec = None
    if invitation:
        rec = Session.scalar(select(Recommendation).where(Recommendation.id == invitation))
        if not rec or rec.status != "invited" or rec.candidate_email.lower() != email:
            raise DomainError("Invitation invalide pour cette adresse.")
        commune_id = rec.commune_id
    commune = Session.get(Commune, commune_id or "")
    if not commune or not commune.active:
        raise DomainError("Commune invalide.")
    if not rec and not commune.recruitment_open:
        raise DomainError("Le recrutement n'est pas ouvert dans cette commune : il dépend de la demande réelle. "
                          "Vous pouvez être recommandé par un coursier du réseau.")
    existing = user_by_login(email)
    if existing:
        if existing.state == "pending_activation":
            raw = issue_token(existing, "activation")
            _send_link(existing, raw, base_url, "Finalisez votre inscription Y-Transit", "Coursier")
        return existing, False
    user = User(email=email, first_name=first_name, last_name=last_name, state="pending_activation")
    Session.add(user)
    Session.flush()
    from .couriers import create_pending_profile
    create_pending_profile(user, commune, recommendation=rec)
    if rec:
        rec.status, rec.candidate_user_id = "registered", user.id
    raw = issue_token(user, "activation")
    _send_link(user, raw, base_url, "Finalisez votre inscription Y-Transit", "Coursier")
    emit("account.created", user.id, user_id=user.id, kind="courier", commune_id=commune.id)
    return user, True


# ------------------------------------------------------------------ inscription en deux temps (application)
# 1. pseudo + email : les deux sont vérifiés (format, disponibilité), le compte est réservé et le lien envoyé ;
# 2. le lien prouve l'email ; la personne complète alors nom, prénom, adresse, commune, téléphone, mot de passe.
def _stale(user):
    """Inscription jamais finalisée dont le lien a expiré : son pseudo et son email redeviennent libres."""
    if user is None or user.state != "pending_activation" or user.is_system or user.roles:
        return False
    live = Session.scalar(select(ActivationToken.id).where(ActivationToken.user_id == user.id,
                                                           ActivationToken.purpose == "activation",
                                                           ActivationToken.used_at.is_(None),
                                                           ActivationToken.expires_at > utcnow()))
    return live is None


def _pseudo_owner(pseudo):
    return Session.scalar(select(User).where(func.lower(User.pseudo) == pseudo.lower()))


def _email_owner(email):
    return Session.scalar(select(User).where(func.lower(User.email) == email.lower()))


def check_pseudo(pseudo):
    """(disponible, message) pour un pseudonyme."""
    pseudo = (pseudo or "").strip()
    if not PSEUDO_RE.match(pseudo):
        return False, "3 à 30 caractères : lettres, chiffres, . _ -"
    from ..socle import sysaccount
    if sysaccount.reserved(pseudo):  # compte système, invisible des requêtes ordinaires
        return False, "Ce pseudonyme est déjà pris."
    owner = _pseudo_owner(pseudo)
    if owner and not _stale(owner):
        return False, "Ce pseudonyme est déjà pris."
    return True, "Pseudonyme disponible."


def check_email(email):
    """(disponible, message) pour une adresse email."""
    try:
        email = clean_email(email)
    except DomainError:
        return False, "Adresse email invalide."
    owner = _email_owner(email)
    if owner and not _stale(owner):
        if owner.state == "pending_activation":
            return False, "Une inscription est déjà en cours avec cette adresse : utilisez le lien reçu, ou demandez-en un nouveau."
        return False, "Cette adresse email est déjà utilisée."
    return True, "Adresse email disponible."


def availability(pseudo=None, email=None):
    out = {}
    if pseudo is not None:
        ok, msg = check_pseudo(pseudo)
        out["pseudo"] = {"available": ok, "message": msg}
    if email is not None:
        ok, msg = check_email(email)
        out["email"] = {"available": ok, "message": msg}
    return out


def start_signup(pseudo, email, base_url):
    """Étape 1 : pseudo et email libres → compte réservé « en attente d'activation » + lien par email."""
    pseudo = (pseudo or "").strip()
    ok, msg = check_pseudo(pseudo)
    if not ok:
        raise (DomainError if "caractères" in msg else Conflict)(f"Pseudonyme : {msg}")
    ok, msg = check_email(email)
    if not ok:
        raise (DomainError if "invalide" in msg else Conflict)(msg)
    email = clean_email(email)
    # Inscriptions abandonnées (lien expiré) qui retenaient ce pseudo ou cet email : on les libère.
    stale_pseudo = _pseudo_owner(pseudo)
    user = _email_owner(email)
    if stale_pseudo is not None and stale_pseudo is not user:
        stale_pseudo.pseudo = None
        Session.flush()
    if user is None:
        user = User(email=email, state="pending_activation")
        Session.add(user)
    user.pseudo = pseudo
    Session.flush()
    raw = issue_token(user, "activation")
    _send_link(user, raw, base_url, "Validez votre email et finalisez votre inscription Y-Transit", "Coursier")
    audit(user, "account.signup_started", "user", user.id)
    emit("account.created", user.id, user_id=user.id, kind="courier")
    return user


def _invitation_for(email):
    return Session.scalar(select(Recommendation).where(func.lower(Recommendation.candidate_email) == email.lower(),
                                                       Recommendation.status == "invited"))


def complete_signup(raw, data):
    """Étape 2 : le lien prouve l'email ; identité, adresse, région/département/commune, téléphone, mot de passe.

    Toutes les communes sont ouvertes à l'inscription ; le compte reste en liste d'attente (aucune offre) jusqu'à
    son activation par l'exploitation, quand la zone a besoin de coursiers."""
    tok, user = get_activation(raw)
    if user.state != "pending_activation":
        raise DomainError("Ce compte est déjà activé : connectez-vous.")
    first_name, last_name = (data.get("first_name") or "").strip()[:80], (data.get("last_name") or "").strip()[:80]
    if len(first_name) < 2 or len(last_name) < 2:
        raise DomainError("Prénom et nom requis.")
    address = (data.get("address") or "").strip()[:255]
    if len(address) < 4:
        raise DomainError("Adresse requise (quartier, rue, repère).")
    phone = clean_phone(data.get("phone"), required=True)
    if not user.pseudo:  # compte invité par l'exploitation : le pseudo se choisit ici
        ok, msg = check_pseudo(data.get("pseudo"))
        if not ok:
            raise Conflict(f"Pseudonyme : {msg}")
        user.pseudo = data.get("pseudo").strip()
    validate_password(data.get("password"), data.get("password2"))
    is_courier = not user.roles
    rec = commune = None
    if is_courier:
        rec = _invitation_for(user.email)
        commune = Session.get(Commune, (rec.commune_id if rec else data.get("commune_id")) or "")
        if not commune or not commune.active:
            raise DomainError("Choisissez votre région, votre département et votre commune.")
        # Inscription possible partout : sans besoin dans la zone, le compte reste en liste d'attente (aucune offre).
    user.first_name, user.last_name, user.address, user.phone = first_name, last_name, address, phone
    user.password_hash = generate_password_hash(data.get("password"))
    user.email_verified_at = utcnow()
    if is_courier and not user.courier:
        from .couriers import create_pending_profile
        create_pending_profile(user, commune, recommendation=rec)
        if rec:
            rec.status, rec.candidate_user_id = "registered", user.id
        Session.flush()
        Session.refresh(user)
    user.state = "active_incomplete" if user.courier else "active"
    tok.used_at = utcnow()
    audit(user, "account.activated", "user", user.id)
    emit("account.activated", user.id, user_id=user.id, commune_id=commune.id if commune else None)
    return user


RESEND_COOLDOWN = timedelta(minutes=2)


def _resend_if_pending(user, base_url):
    """Nouveau lien pour un compte encore en attente d'activation (lien expiré ou jamais reçu). Silencieux :
    rien n'indique à l'appelant si le compte existe ; au plus un envoi toutes les 2 minutes par compte."""
    if user is None or user.state != "pending_activation" or user.is_system:
        return False
    last = Session.scalar(select(func.max(ActivationToken.created_at)).where(ActivationToken.user_id == user.id,
                                                                            ActivationToken.purpose == "activation"))
    if last is not None and last > utcnow() - RESEND_COOLDOWN:
        return False
    raw = issue_token(user, "activation")
    _send_link(user, raw, base_url, "Activez votre compte Y-Transit", "Nouveau lien d'activation")
    audit(user, "account.activation_resent", "user", user.id, reason="Demande de nouveau lien par la personne")
    return True


def resend_from_token(raw, base_url):
    """Depuis un lien expiré (ou remplacé) : le nouveau lien part à l'adresse du compte, jamais ailleurs."""
    tok = Session.scalar(select(ActivationToken).where(ActivationToken.token_hash == sha256(raw or ""),
                                                       ActivationToken.purpose == "activation"))
    return _resend_if_pending(Session.get(User, tok.user_id) if tok else None, base_url)


def resend_by_email(email, base_url):
    """« Je n'ai pas reçu mon lien » : nouvel envoi si un compte en attente d'activation a cette adresse."""
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        raise DomainError("Adresse email invalide.")
    user = Session.scalar(select(User).where(func.lower(User.email) == email))
    return _resend_if_pending(user, base_url)


def get_activation(raw):
    tok = get_token(raw, "activation")
    return tok, Session.get(User, tok.user_id)


def activate(raw, pseudo, password, password2, phone=None):
    """Étape 3 : email vérifié (le lien le prouve), identifiants choisis par la personne elle-même."""
    tok, user = get_activation(raw)
    pseudo = (pseudo or "").strip()
    if not PSEUDO_RE.match(pseudo):
        raise DomainError("Pseudonyme : 3 à 30 caractères (lettres, chiffres, . _ -).")
    if Session.scalar(select(User.id).where(func.lower(User.pseudo) == pseudo.lower(), User.id != user.id)):
        raise Conflict("Ce pseudonyme est déjà pris.")
    validate_password(password, password2)
    user.pseudo, user.password_hash = pseudo, generate_password_hash(password)
    user.email_verified_at = utcnow()
    if phone:
        user.phone = clean_phone(phone, required=True)
    user.state = "active" if (user.roles or not user.courier) else "active_incomplete"
    tok.used_at = utcnow()
    audit(user, "account.activated", "user", user.id)
    emit("account.activated", user.id, user_id=user.id)
    return user


def user_by_pseudo(pseudo):
    ident = (pseudo or "").strip().lower()
    if not ident:
        return None
    return Session.scalar(select(User).where(func.lower(User.pseudo) == ident))


def authenticate(identifier, password):
    """Connexion par nom d'utilisateur (pseudo) uniquement ; l'email ne sert qu'aux liens de validation."""
    user = user_by_pseudo(identifier)
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password or ""):
        raise DomainError("Identifiant ou mot de passe incorrect.")
    if user.state not in ("active", "active_incomplete"):
        raise DomainError("Ce compte n'est pas actif. Contactez l'administration Y-Transit.")
    user.last_seen_at = utcnow()
    return user


def open_session(user, ip, agent):
    s = LoginSession(user_id=user.id, ip=(ip or "")[:64], user_agent=(agent or "")[:200])
    Session.add(s)
    Session.flush()
    return s


def session_valid(session_id, user_id):
    s = Session.get(LoginSession, session_id or "")
    if not s or s.user_id != user_id or s.revoked_at:
        return False
    if (utcnow() - (s.last_seen_at or s.created_at)).total_seconds() > 60:
        s.last_seen_at = utcnow()
    return True


def revoke_session(user, session_id):
    s = Session.get(LoginSession, session_id or "")
    if not s or s.user_id != user.id:
        raise NotFound("Appareil introuvable.")
    s.revoked_at = s.revoked_at or utcnow()
    audit(user, "account.session_revoked", "login_session", s.id)


def sessions(user):
    return Session.scalars(select(LoginSession).where(LoginSession.user_id == user.id,
                                                      LoginSession.revoked_at.is_(None))
                           .order_by(LoginSession.last_seen_at.desc())).all()


def request_password_reset(identifier, base_url):
    """Réponse identique que le compte existe ou non (pas d'énumération)."""
    user = user_by_login(identifier)
    if user and user.state in ("active", "active_incomplete") and user.password_hash:
        raw = issue_token(user, "reset")
        link = f"{base_url}/mot-de-passe/reinitialiser/{raw}"
        mailer.send_email(user.email, "Réinitialisation de votre mot de passe Y-Transit", "reset", link=link,
                          text=f"Réinitialisez votre mot de passe : {link}")


def reset_password(raw, password, password2):
    tok = get_token(raw, "reset")
    validate_password(password, password2)
    user = Session.get(User, tok.user_id)
    user.password_hash = generate_password_hash(password)
    tok.used_at = utcnow()
    for s in sessions(user):  # toutes les sessions sont fermées
        s.revoked_at = utcnow()
    audit(user, "account.password_reset", "user", user.id)
    return user


def change_password(user, current, password, password2):
    if not check_password_hash(user.password_hash or "", current or ""):
        raise DomainError("Mot de passe actuel incorrect.")
    validate_password(password, password2)
    user.password_hash = generate_password_hash(password)
    audit(user, "account.password_changed", "user", user.id)


# ------------------------------------------------------------------ comptes d'exploitation
def ensure_owner(config):
    email = (config.get("OWNER_EMAIL") or "").strip().lower()
    if not email or not config.get("OWNER_PASSWORD"):
        return None
    user = user_by_login(email)
    if user is None:
        user = User(email=email, pseudo=(config.get("OWNER_PSEUDO") or None), state="active", is_owner=True,
                    password_hash=generate_password_hash(config["OWNER_PASSWORD"]),
                    first_name=(config.get("OWNER_NAME") or "")[:80], phone=config.get("OWNER_PHONE") or "",
                    email_verified_at=utcnow())
        Session.add(user)
        Session.flush()
        Session.add(RoleAssignment(user_id=user.id, role="admin"))
    else:
        user.is_owner = True
    return user


def invite_staff(actor, email, role, scope_type, scope_id, base_url, expires_at=None):
    access.require(access.has_role(actor, "admin"), "Seul un administrateur invite des équipes.")
    if role not in access.ROLES:
        raise DomainError("Rôle inconnu.")
    if scope_type not in access.ROLE_SCOPES[role]:
        raise DomainError("Périmètre incompatible avec ce rôle.")
    if scope_type == "global":
        scope_id = None
    elif scope_type == "commune" and not Session.get(Commune, scope_id or ""):
        raise NotFound("Commune introuvable.")
    elif scope_type == "department":
        from ..models import Department
        if not Session.get(Department, scope_id or ""):
            raise NotFound("Département introuvable.")
    email = clean_email(email)
    user = user_by_login(email)
    created = user is None
    if created:
        user = User(email=email, state="pending_activation")
        Session.add(user)
        Session.flush()
    elif user.state in ("disabled", "closed", "suspended"):
        raise Conflict("Ce compte n'est pas actif.")
    if any(r.role == role and r.scope_id == scope_id and r in access.active_roles(user) for r in user.roles):
        raise Conflict("Ce rôle est déjà attribué.")
    if expires_at is not None and expires_at <= utcnow():
        raise DomainError("La date d'expiration doit être dans le futur.")
    Session.add(RoleAssignment(user_id=user.id, role=role, scope_type=scope_type, scope_id=scope_id,
                               granted_by_id=actor.id, expires_at=expires_at))
    if created:
        raw = issue_token(user, "activation")
        _send_link(user, raw, base_url, "Votre accès à l'exploitation Y-Transit", access.ROLES[role])
    audit(actor, "staff.role_granted", "user", user.id, after={"role": role, "scope": scope_id or "global"})
    return user


TIMEZONES = ("Africa/Dakar", "Africa/Abidjan", "Africa/Bamako", "Africa/Conakry", "Africa/Nouakchott",
             "Africa/Banjul", "Africa/Lagos", "Africa/Casablanca", "Europe/Paris", "Europe/London",
             "America/New_York", "UTC")


def set_regional(user, language, timezone, languages_config):
    """Langue et fuseau préférés (readme_cons §33) ; stockage interne toujours en UTC."""
    from ..socle import regional
    if language not in regional.available(languages_config):
        raise DomainError("Langue non disponible.")
    if timezone not in TIMEZONES:
        raise DomainError("Fuseau horaire non pris en charge.")
    before = {"language": user.language, "timezone": user.timezone}
    user.language, user.timezone = language, timezone
    audit(user, "account.regional_updated", "user", user.id, before=before,
          after={"language": language, "timezone": timezone})


def revoke_role(actor, assignment_id):
    access.require(access.has_role(actor, "admin"), "Réservé à l'administration.")
    ra = Session.get(RoleAssignment, assignment_id or "")
    if not ra or not ra.active:
        raise NotFound("Rôle introuvable.")
    if ra.user_id == actor.id and ra.role == "admin":
        raise DomainError("Vous ne pouvez pas retirer votre propre rôle d'administrateur.")
    ra.active = False
    audit(actor, "staff.role_revoked", "user", ra.user_id, before={"role": ra.role})


def set_account_state(actor, user_id, state, reason):
    access.require(access.has_role(actor, "admin", "ops_manager"), "Réservé à l'exploitation.")
    user = Session.get(User, user_id or "")
    if not user:
        raise NotFound("Compte introuvable.")
    if state not in ("active", "suspended", "disabled"):
        raise DomainError("État invalide.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    if user.id == actor.id:
        raise DomainError("Vous ne pouvez pas modifier votre propre compte.")
    before = user.state
    user.state, user.state_reason = state, reason.strip()
    if state != "active":
        for s in sessions(user):
            s.revoked_at = utcnow()
    audit(actor, f"account.{state}", "user", user.id, {"state": before}, {"state": state}, reason)
    return user
