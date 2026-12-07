"""Connexion, inscription des coursiers (lien email), activation, mot de passe, appareils."""
from flask import current_app, Blueprint, abort, flash, g, redirect, render_template, request, session, url_for

from ..services import identity
from ..utils import DomainError
from .helpers import auth_limiter, base_url, client_ip, login_account_limiter, login_ip_limiter, safe_next

bp = Blueprint("auth", __name__)


def login_session(user):
    session.clear()
    session.permanent = True
    s = identity.open_session(user, client_ip(), request.headers.get("User-Agent"))
    session["uid"], session["sid"], session["pwd"] = user.id, s.id, user.password_hash[-16:]


def home_for(user):
    from ..services import access
    if access.is_staff(user):
        return url_for("console.home")
    if user.courier:
        return url_for("courier.home") if user.state == "active" else url_for("courier.profile")
    return url_for("public.home")


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user))
    if request.method == "POST":
        ip = client_ip()
        account_key = f"{ip}:{(request.form.get('identifier') or '').strip().lower()[:120]}"
        if login_ip_limiter.blocked(ip) or login_account_limiter.blocked(account_key):
            abort(429)
        try:
            user = identity.authenticate(request.form.get("identifier"), request.form.get("password"))
        except DomainError:
            login_ip_limiter.hit(ip)
            login_account_limiter.hit(account_key)
            raise
        login_account_limiter.reset(account_key)
        login_session(user)
        flash(f"Bienvenue, {user.first_name or user.pseudo} !", "success")
        return redirect(safe_next(request.form.get("next")) or home_for(user))
    return render_template("auth/login.html", next=request.args.get("next", ""))


@bp.route("/deconnexion", methods=["POST"])
def logout():
    if g.user and session.get("sid"):
        try:
            identity.revoke_session(g.user, session["sid"])
        except DomainError:
            pass
    session.clear()
    flash("Vous êtes déconnecté.", "info")
    return redirect(url_for("public.home"))


@bp.route("/devenir-coursier", methods=["GET", "POST"])
def signup():
    """Étapes 1–2 : email + commune → lien de validation (§10, recrutement justifié)."""
    invitation = request.values.get("invitation") or ""
    if request.method == "POST":
        auth_limiter.check(f"signup:{client_ip()}")
        identity.start_courier_signup(request.form.get("email"), request.form.get("first_name"),
                                      request.form.get("last_name"), request.form.get("commune_id"), base_url(),
                                      invitation=invitation or None)
        return render_template("auth/check_email.html", signup=True)
    return render_template("auth/signup.html", communes=identity.open_communes(), invitation=invitation,
                           email=request.args.get("email", ""))


@bp.route("/activation/<token>", methods=["GET", "POST"])
def activate(token):
    try:
        _, user = identity.get_activation(token)
    except DomainError as exc:
        return render_template("auth/link_invalid.html", message=str(exc), resend_token=token), 400
    if request.method == "POST":
        auth_limiter.check(f"activate:{client_ip()}")
        user = identity.activate(token, request.form.get("pseudo"), request.form.get("password"),
                                 request.form.get("password2"), request.form.get("phone"))
        login_session(user)
        flash("Compte activé.", "success")
        if user.courier:
            flash("Complétez votre profil coursier : moyen de transport, secteurs et pièces justificatives.", "info")
        return redirect(home_for(user))
    return render_template("auth/activate.html", email=user.email, courier=bool(user.courier))


RESEND_MESSAGE = ("Si un compte en attente d'activation correspond, un nouveau lien vient d'être envoyé à son adresse "
                  "email. Pensez à vérifier les courriers indésirables.")


@bp.route("/activation/<token>/nouveau-lien", methods=["POST"])
def activation_resend_token(token):
    """Lien expiré ou remplacé : un nouveau lien est envoyé à l'adresse du compte."""
    auth_limiter.check(f"resend:{client_ip()}")
    identity.resend_from_token(token, base_url())
    flash(RESEND_MESSAGE, "info")
    return redirect(url_for("auth.login"))


@bp.route("/activation/renvoyer", methods=["GET", "POST"])
def activation_resend():
    """« Je n'ai pas reçu mon lien d'activation » : nouvel envoi à partir de l'adresse email."""
    if request.method == "POST":
        auth_limiter.check(f"resend:{client_ip()}")
        identity.resend_by_email(request.form.get("email"), base_url())
        flash(RESEND_MESSAGE, "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/activation_resend.html")


@bp.route("/mot-de-passe/oublie", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        auth_limiter.check(f"reset:{client_ip()}")
        identity.request_password_reset(request.form.get("identifier"), base_url())
        return render_template("auth/check_email.html")
    return render_template("auth/forgot.html")


@bp.route("/mot-de-passe/reinitialiser/<token>", methods=["GET", "POST"])
def reset(token):
    if request.method == "POST":
        auth_limiter.check(f"reset-do:{client_ip()}")
        try:
            identity.reset_password(token, request.form.get("password"), request.form.get("password2"))
        except DomainError as exc:
            if "lien" in str(exc):
                return render_template("auth/link_invalid.html", message=str(exc)), 400
            raise
        session.clear()
        flash("Mot de passe modifié. Vous pouvez vous connecter.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset.html")


@bp.route("/compte/securite", methods=["GET", "POST"])
def security():
    if not g.user:
        return redirect(url_for("auth.login", next=request.path))
    if request.method == "POST":
        action = request.form.get("action")
        if action == "password":
            identity.change_password(g.user, request.form.get("current"), request.form.get("password"),
                                     request.form.get("password2"))
            flash("Mot de passe modifié.", "success")
        elif action == "revoke":
            identity.revoke_session(g.user, request.form.get("session_id"))
            flash("Appareil déconnecté.", "success")
        elif action == "regional":
            identity.set_regional(g.user, request.form.get("language"), request.form.get("timezone"),
                                  current_app.config.get("LANGUAGES"))
            flash("Préférences enregistrées.", "success")
        return redirect(url_for("auth.security"))
    from ..socle import regional
    return render_template("auth/security.html", sessions=identity.sessions(g.user), current_sid=session.get("sid"),
                           languages={c: regional.LANGUAGE_NAMES.get(c, c) for c in
                                      regional.available(current_app.config.get("LANGUAGES"))},
                           timezones=identity.TIMEZONES)
