"""API de l'application (/api/app) : inscription d'un coursier, vérification, offres acceptées ou refusées."""
import io

from sqlalchemy import select

from ytransit import legacy_target
from ytransit.db import Session
from ytransit.models import User
from ytransit.services import dispatch, identity

from .conftest import PWD


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def _login(client, pseudo, pwd=PWD):
    r = client.post("/api/app/auth/login", json={"identifier": pseudo, "password": pwd})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["data"]["token"]


def _new_courier(client, world, email="awa@test.local", pseudo="awa_moto"):
    # Étape 1 : pseudo + email seulement.
    r = client.post("/api/app/auth/signup", json={"pseudo": pseudo, "email": email})
    assert r.status_code == 201, r.get_json()
    u = Session.scalar(select(User).where(User.email == email))
    assert u.state == "pending_activation" and u.pseudo == pseudo and u.courier is None
    raw = identity.issue_token(u, "activation")
    Session.commit()
    info = client.get(f"/api/app/auth/activation/{raw}").get_json()["data"]
    assert info["courier"] is True and info["pseudo"] == pseudo
    tree = [c["id"] for r in info["regions"] for d in r["departments"] for c in d["communes"]]
    assert world["plt"].id in tree
    # Étape 2 : le lien valide l'email ; nom, prénom, adresse, commune, téléphone, mot de passe.
    r = client.post(f"/api/app/auth/activation/{raw}", json={"first_name": "Awa", "last_name": "Diop",
                                                             "address": "Parcelles U17, près du marché",
                                                             "commune_id": world["plt"].id, "phone": "771234567",
                                                             "password": "abcd1234efgh", "password2": "abcd1234efgh"})
    assert r.status_code == 200, r.get_json()
    tok = r.get_json()["data"]["token"]
    me = client.get("/api/app/courier", headers=_bearer(tok)).get_json()["data"]
    assert me["account_state"] == "active_incomplete" and me["verification_status"] == "pending"
    files = {f"doc_{k}": (io.BytesIO(b"\xff\xd8\xff\xe0" + b"0" * 64), f"{k}.jpg")
             for k in ("id_card", "photo", "license", "vehicle")}
    r = client.post("/api/app/courier/profile", headers=_bearer(tok), content_type="multipart/form-data",
                    data={"phone": "771234567", "transport_type": "moto", "max_load_kg": "20", **files})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["data"]["missing_documents"] == []
    return tok, Session.scalar(select(User).where(User.email == email)).courier


def test_courier_signup_verification_offer_accept_and_reject(client, world):
    tok, courier = _new_courier(client, world)
    # Pas encore vérifié : pas de disponibilité possible.
    r = client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"})
    assert r.status_code == 403
    # L'exploitation vérifie le profil.
    staff = _login(client, "ops")
    pending = client.get("/api/app/staff/couriers?verification=pending", headers=_bearer(staff)).get_json()["data"]
    assert courier.id in [c["id"] for c in pending]
    detail = client.get(f"/api/app/staff/couriers/{courier.id}", headers=_bearer(staff)).get_json()["data"]
    assert detail["document_urls"]["id_card"].startswith("/media/t/")
    r = client.post(f"/api/app/staff/couriers/{courier.id}/verify", headers=_bearer(staff),
                    json={"decision": "verified"})
    assert r.status_code == 200 and r.get_json()["data"]["verification_status"] == "verified"
    # Les coursiers de démonstration de la commune sont mis indisponibles : l'offre vient à Awa.
    from ytransit.models import Courier
    for c in Session.scalars(select(Courier).where(Courier.id != courier.id)):
        c.status = "UNAVAILABLE"
    Session.commit()
    r = client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"})
    assert r.get_json()["data"]["status"] == "AVAILABLE"
    # Livraison d'essai → offre → acceptée.
    r = client.post("/api/app/staff/test-delivery", headers=_bearer(staff), json={"commune_id": world["plt"].id})
    assert r.status_code == 201, r.get_json()
    dispatch.process_queue()
    Session.commit()
    offer = client.get("/api/app/courier/offer", headers=_bearer(tok)).get_json()["data"]["offer"]
    assert offer and offer["seconds_left"] > 0 and offer["distance_km"] > 0
    r = client.post(f"/api/app/courier/offers/{offer['id']}/accept", headers=_bearer(tok))
    seg_id = r.get_json()["data"]["segment_id"]
    seg = client.get(f"/api/app/courier/segments/{seg_id}", headers=_bearer(tok)).get_json()["data"]
    assert seg["status"] == "assigned" and seg["origin"]["contact_phone"]
    # Deuxième livraison pendant la course : pas d'offre ; une fois la course échouée, nouvelle offre refusée.
    r = client.post(f"/api/app/courier/segments/{seg_id}/fail", headers=_bearer(tok),
                    json={"reason": "Expéditeur absent"})
    assert r.status_code == 200, r.get_json()
    client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"})
    r = client.post("/api/app/staff/test-delivery", headers=_bearer(staff), json={"commune_id": world["plt"].id})
    assert r.status_code == 201, r.get_json()
    dispatch.process_queue()
    Session.commit()
    offer = client.get("/api/app/courier/offer", headers=_bearer(tok)).get_json()["data"]["offer"]
    assert offer
    r = client.post(f"/api/app/courier/offers/{offer['id']}/reject", headers=_bearer(tok), json={"reason": "Trop loin"})
    assert r.status_code == 200
    assert client.get("/api/app/courier/offer", headers=_bearer(tok)).get_json()["data"]["offer"] is None


def test_token_revoked_on_logout_and_staff_only_routes(client, world):
    tok, _ = _new_courier(client, world, "bob@test.local", "bob_velo")
    assert client.get("/api/app/staff/couriers", headers=_bearer(tok)).status_code == 403
    assert client.get("/api/app/me", headers=_bearer(tok)).status_code == 200
    client.post("/api/app/auth/logout", headers=_bearer(tok))
    assert client.get("/api/app/me", headers=_bearer(tok)).status_code == 401
    assert client.get("/api/app/me", headers=_bearer("faux")).status_code == 401


def test_legacy_courier_pages_go_to_frontend():
    assert legacy_target("/devenir-coursier") == "/inscription"
    assert legacy_target("/activation/abc") == "/activation/abc"
    assert legacy_target("/coursier/course/seg_1") == "/coursier/course/seg_1"
    assert legacy_target("/coursier/paiements") == "/coursier"
    assert legacy_target("/gestion/coursiers") is None and legacy_target("/connexion") is None


def test_signup_checks_pseudo_and_email_availability(client, world):
    from datetime import timedelta

    from ytransit.models import ActivationToken
    from ytransit.utils import utcnow
    ok = client.get("/api/app/auth/availability?pseudo=awa_moto&email=awa@test.local").get_json()["data"]
    assert ok["pseudo"]["available"] and ok["email"]["available"]
    assert not client.get("/api/app/auth/availability?pseudo=a!").get_json()["data"]["pseudo"]["available"]
    assert client.post("/api/app/auth/signup", json={"pseudo": "awa_moto", "email": "awa@test.local"}).status_code == 201
    taken = client.get("/api/app/auth/availability?pseudo=AWA_MOTO&email=Awa@Test.local").get_json()["data"]
    assert not taken["pseudo"]["available"] and "en cours" in taken["email"]["message"]
    r = client.post("/api/app/auth/signup", json={"pseudo": "awa_moto", "email": "autre@test.local"})
    assert r.status_code == 409 and "pris" in r.get_json()["error"]["message"]
    # Le pseudo d'un compte actif n'est jamais libéré ; l'email d'un compte actif non plus.
    assert not client.get("/api/app/auth/availability?pseudo=ops").get_json()["data"]["pseudo"]["available"]
    assert not client.get("/api/app/auth/availability?pseudo=Dashwood").get_json()["data"]["pseudo"]["available"]
    # Lien expiré sans finalisation : pseudo et email redeviennent libres, la nouvelle inscription les reprend.
    for t in Session.scalars(select(ActivationToken)):
        t.expires_at = utcnow() - timedelta(hours=1)
    Session.commit()
    again = client.get("/api/app/auth/availability?pseudo=awa_moto&email=awa@test.local").get_json()["data"]
    assert again["pseudo"]["available"] and again["email"]["available"]
    r = client.post("/api/app/auth/signup", json={"pseudo": "awa_moto", "email": "nouvelle@test.local"})
    assert r.status_code == 201
    assert Session.scalar(select(User).where(User.email == "awa@test.local")).pseudo is None


def _complete(client, pseudo, email, commune_id, first="Binta"):
    client.post("/api/app/auth/signup", json={"pseudo": pseudo, "email": email})
    u = Session.scalar(select(User).where(User.email == email))
    raw = identity.issue_token(u, "activation")
    Session.commit()
    return raw, {"first_name": first, "last_name": "Sow", "phone": "771112233", "password": "abcd1234efgh",
                 "password2": "abcd1234efgh", "commune_id": commune_id, "address": "Grand Yoff"}


def test_signup_anywhere_goes_to_waitlist_without_offers(client, world):
    """Commune fermée au recrutement : inscription complète quand même, compte en liste d'attente."""
    world["plt"].recruitment_open = False
    Session.commit()
    raw, data = _complete(client, "binta", "binta@test.local", world["plt"].id)
    r = client.post(f"/api/app/auth/activation/{raw}", json={**data, "address": ""})
    assert r.status_code == 400 and "Adresse" in r.get_json()["error"]["message"]
    r = client.post(f"/api/app/auth/activation/{raw}", json=data)
    assert r.status_code == 200, r.get_json()
    tok = r.get_json()["data"]["token"]
    u = Session.scalar(select(User).where(User.email == "binta@test.local"))
    assert u.address == "Grand Yoff" and u.email_verified_at and u.courier and u.state == "active_incomplete"
    assert u.courier.verification_status == "pending"
    me = client.get("/api/app/courier", headers=_bearer(tok)).get_json()["data"]
    assert me["queue_position"] == 1
    # Pas d'activation par l'exploitation : pas de disponibilité, donc aucune offre.
    assert client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"}).status_code == 403
    assert client.post(f"/api/app/auth/activation/{raw}", json=data).status_code == 400  # lien déjà utilisé


def test_waitlist_orders_by_signup_and_shows_demand(client, world):
    from datetime import timedelta
    for i, name in enumerate(("premiere", "deuxieme")):
        raw, data = _complete(client, name, f"{name}@test.local", world["plt"].id, first=name.title())
        assert client.post(f"/api/app/auth/activation/{raw}", json=data).status_code == 200
        c = Session.scalar(select(User).where(User.email == f"{name}@test.local")).courier
        c.joined_at = c.joined_at - timedelta(days=10 - i)  # « premiere » s'est inscrite avant
    Session.commit()
    staff = _login(client, "ops")
    r = client.post("/api/app/staff/test-delivery", headers=_bearer(staff), json={"commune_id": world["plt"].id})
    assert r.status_code == 201
    wl = client.get(f"/api/app/staff/waitlist?commune={world['plt'].id}", headers=_bearer(staff)).get_json()["data"]
    names = [c["pseudo"] for c in wl["couriers"]]
    assert names.index("premiere") < names.index("deuxieme")
    ranks = {c["pseudo"]: c["rank_in_commune"] for c in wl["couriers"]}
    assert ranks["premiere"] < ranks["deuxieme"]
    zone = next(z for z in wl["zones"] if z["commune"]["id"] == world["plt"].id)
    assert zone["waiting"] >= 2 and zone["unserved"] >= 1
    assert wl["zones"][0]["unserved"] >= 1  # les zones qui ont des livraisons en attente d'abord
    # Un coursier ne voit pas la liste d'attente.
    tok, _ = _new_courier(client, world, "zz@test.local", "zz_moto")
    assert client.get("/api/app/staff/waitlist", headers=_bearer(tok)).status_code == 403


def _verified_courier(client, world, staff, email, pseudo, docs=("photo",)):
    """Coursier activé par l'exploitation avec seulement les pièces données."""
    raw, data = _complete(client, pseudo, email, world["plt"].id, first=pseudo.title())
    tok = client.post(f"/api/app/auth/activation/{raw}", json=data).get_json()["data"]["token"]
    files = {f"doc_{k}": (io.BytesIO(b"\xff\xd8\xff\xe0" + b"0" * 64), f"{k}.jpg") for k in docs}
    r = client.post("/api/app/courier/profile", headers=_bearer(tok), content_type="multipart/form-data",
                    data={"phone": "771234567", "transport_type": "moto", "max_load_kg": "20", **files})
    assert r.status_code == 200 and r.get_json()["data"]["missing_documents"] == []
    c = Session.scalar(select(User).where(User.email == email)).courier
    r = client.post(f"/api/app/staff/couriers/{c.id}/verify", headers=_bearer(staff), json={"decision": "verified"})
    assert r.status_code == 200, r.get_json()
    return tok, c


def test_photo_only_courier_gets_small_deliveries_papers_open_big_ones(client, world):
    from ytransit.models import Courier
    from ytransit.services import dispatch
    staff = _login(client, "ops")
    tok, me = _verified_courier(client, world, staff, "moto@test.local", "moto_sans_papiers")
    info = client.get("/api/app/courier", headers=_bearer(tok)).get_json()["data"]
    assert info["papers"]["level"] == "photo" and info["papers"]["max_value"] == 5000
    assert "Permis de conduire" in info["papers"]["missing"]
    for c in Session.scalars(select(Courier).where(Courier.id != me.id)):
        c.status = "UNAVAILABLE"
    Session.commit()
    client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"})

    def offer_for(value):
        r = client.post("/api/app/staff/test-delivery", headers=_bearer(staff),
                        json={"commune_id": world["plt"].id, "declared_value": value})
        assert r.status_code == 201, r.get_json()
        dispatch.process_queue()
        Session.commit()
        return client.get("/api/app/courier/offer", headers=_bearer(tok)).get_json()["data"]["offer"]

    # Livraison de 20 000 F : pas pour un coursier au niveau photo.
    assert offer_for(20000) is None
    # Livraison de 4 000 F : offerte, puis refusée pour libérer le coursier.
    small = offer_for(4000)
    assert small
    client.post(f"/api/app/courier/offers/{small['id']}/reject", headers=_bearer(tok), json={"reason": "Essai"})
    # Papiers envoyés puis vérifiés par l'exploitation : les grosses livraisons s'ouvrent.
    files = {f"doc_{k}": (io.BytesIO(b"\xff\xd8\xff\xe0" + b"1" * 64), f"{k}.jpg") for k in ("id_card", "license", "vehicle")}
    client.post("/api/app/courier/profile", headers=_bearer(tok), content_type="multipart/form-data",
                data={"phone": "771234567", "transport_type": "moto", "max_load_kg": "20", **files})
    assert client.get("/api/app/courier", headers=_bearer(tok)).get_json()["data"]["papers"]["level"] == "submitted"
    r = client.post(f"/api/app/staff/couriers/{me.id}/papers", headers=_bearer(staff), json={"decision": "verified"})
    assert r.status_code == 200 and r.get_json()["data"]["papers"]["level"] == "verified"
    client.post("/api/app/courier/status", headers=_bearer(tok), json={"wanted": "available"})
    assert offer_for(20000)
    # Un papier remplacé : nouvelle vérification nécessaire.
    files = {"doc_id_card": (io.BytesIO(b"\xff\xd8\xff\xe0" + b"2" * 64), "id.jpg")}
    client.post("/api/app/courier/profile", headers=_bearer(tok), content_type="multipart/form-data",
                data={"phone": "771234567", "transport_type": "moto", "max_load_kg": "20", **files})
    assert client.get("/api/app/courier", headers=_bearer(tok)).get_json()["data"]["papers"]["level"] == "submitted"


def test_courier_adds_experiences_and_trainings(client, world):
    tok, _ = _new_courier(client, world, "cv@test.local", "cv_moto")
    h = _bearer(tok)
    r = client.post("/api/app/courier/profile/experiences", headers=h,
                    json={"title": "Livreur", "organization": "", "self_employed": True, "domain": "Livraison",
                          "start_year": 2019, "end_year": ""})
    assert r.status_code == 201, r.get_json()
    exp = r.get_json()["data"]["experiences"][0]
    assert exp["self_employed"] and exp["end_year"] is None and exp["organization"] == ""
    bad = client.post("/api/app/courier/profile/experiences", headers=h,
                      json={"title": "Chauffeur", "start_year": 2020})
    assert bad.status_code == 400 and "Entreprise" in bad.get_json()["error"]["message"]
    bad = client.post("/api/app/courier/profile/experiences", headers=h,
                      json={"title": "Chauffeur", "organization": "Taxi Sarr", "start_year": 2022, "end_year": 2020})
    assert bad.status_code == 400
    r = client.patch(f"/api/app/courier/profile/experiences/{exp['id']}", headers=h,
                     json={**exp, "end_year": 2023})
    assert r.get_json()["data"]["experiences"][0]["end_year"] == 2023
    r = client.post("/api/app/courier/profile/trainings", headers=h,
                    json={"title": "Licence Logistique", "school": "UCAD", "domain": "Logistique", "year": 2018})
    assert r.status_code == 201 and r.get_json()["data"]["trainings"][0]["school"] == "UCAD"
    tr_id = r.get_json()["data"]["trainings"][0]["id"]
    assert client.post("/api/app/courier/profile/trainings", headers=h, json={"title": "X", "year": 2018}).status_code == 400
    # L'exploitation les voit ; un autre coursier ne peut pas les modifier.
    staff = _login(client, "ops")
    cid = Session.scalar(select(User).where(User.email == "cv@test.local")).courier.id
    detail = client.get(f"/api/app/staff/couriers/{cid}", headers=_bearer(staff)).get_json()["data"]
    assert detail["experiences"][0]["title"] == "Livreur" and detail["trainings"][0]["title"] == "Licence Logistique"
    other, _ = _new_courier(client, world, "autre@test.local", "autre_moto")
    assert client.delete(f"/api/app/courier/profile/trainings/{tr_id}", headers=_bearer(other)).status_code == 404
    assert client.delete(f"/api/app/courier/profile/trainings/{tr_id}", headers=h).get_json()["data"]["trainings"] == []
