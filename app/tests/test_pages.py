"""Toutes les pages s'affichent pour les rôles autorisés ; les périmètres sont respectés."""
from sqlalchemy import select

from ytransit.db import Session
from ytransit.models import Courier, CourierGroup, Delivery, RegulationDecision

from .conftest import auth, delivery_body, login


def test_public_pages(client, world):
    for url in ("/", "/connexion", "/devenir-coursier", "/mot-de-passe/oublie", "/sante", "/api/v1/health"):
        assert client.get(url).status_code == 200, url
    r = client.get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"] and b"Y-Transit" in r.data


def test_console_pages_render(client, world):
    client.post("/api/v1/deliveries", json=delivery_body("P-1"), headers=auth(world))
    d = Session.scalar(select(Delivery))
    c = Session.scalar(select(Courier))
    g = Session.scalar(select(CourierGroup))
    from ytransit.services import regulation
    regulation.run_daily()
    Session.commit()
    dec = Session.scalar(select(RegulationDecision))
    login(client, "direction")
    urls = ["/gestion/", "/gestion/territoire", f"/gestion/territoire/communes/{world['plt'].id}", "/gestion/groupes",
            f"/gestion/groupes/{g.id}", "/gestion/coursiers", f"/gestion/coursiers/{c.id}", "/gestion/livraisons",
            f"/gestion/livraisons/{d.id}", "/gestion/partenaires", f"/gestion/partenaires/{world['partner'].id}",
            "/gestion/regles", "/gestion/paiements", "/gestion/compensations", "/gestion/regulation",
            "/gestion/qualite", "/gestion/qualite?tab=evaluations", "/gestion/qualite?tab=sanctions",
            "/gestion/qualite?tab=recommandations", "/gestion/comptabilite", "/gestion/comptabilite?tab=journal",
            "/gestion/comptabilite?tab=controles", "/gestion/comptabilite?tab=rapport", "/gestion/equipe",
            "/gestion/audit", "/gestion/observabilite", "/gestion/notifications", "/compte/securite"]
    if dec:
        urls.append(f"/gestion/regulation/{dec.id}")
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)


def test_courier_pages_render(client, world):
    c = Session.scalar(select(Courier).order_by(Courier.number))
    login(client, c.user.email)
    for url in ("/coursier/", "/coursier/offres", "/coursier/packages", "/coursier/paiements", "/coursier/performance",
                "/coursier/sanctions", "/coursier/recommandations", "/coursier/groupe", "/coursier/historique",
                "/coursier/profil", "/coursier/notifications", "/compte/securite"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
    assert client.get("/gestion/").status_code == 403


def test_courier_cannot_reach_other_files(client, world):
    a, b = Session.scalars(select(Courier).order_by(Courier.number).limit(2)).all()
    b.documents = {"id_card": f"couriers/{b.id}/f_x.png"}
    Session.commit()
    login(client, a.user.email)
    assert client.get(f"/fichiers/couriers/{b.id}/f_x.png").status_code == 404


def test_accountant_cannot_publish_rules_or_manage_team(client, world):
    login(client, "compta@test.local")
    assert client.get("/gestion/comptabilite").status_code == 200
    assert client.get("/gestion/equipe").status_code == 403
    r = client.post("/gestion/regles", data={"data": "{}", "note": "tentative"})
    assert r.status_code in (302, 403)
    from ytransit.services import rules
    assert rules.version_number() == 1


def test_signup_flow(client, world):
    from ytransit.models import User
    r = client.post("/devenir-coursier", data={"email": "nouveau@test.local", "first_name": "Moussa",
                                                "last_name": "Fall", "commune_id": world["plt"].id})
    assert r.status_code == 200
    u = Session.scalar(select(User).where(User.email == "nouveau@test.local"))
    assert u and u.state == "pending_activation" and u.courier.status == "INACTIVE"
    from ytransit.services import identity
    raw = identity.issue_token(u, "activation")
    Session.commit()
    r = client.post(f"/activation/{raw}", data={"pseudo": "moussa", "password": "abcd1234efgh",
                                                "password2": "abcd1234efgh", "phone": "+221771234567"})
    assert r.status_code == 302 and "/coursier/profil" in r.headers["Location"]
    Session.expire_all()
    assert u.state == "active_incomplete" and u.courier.verification_status == "pending"
