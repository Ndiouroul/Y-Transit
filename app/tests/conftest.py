import os

import pytest
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from ytransit import create_app
from ytransit.db import Session
from ytransit.models import Commune, RoleAssignment, User
from ytransit.utils import utcnow

PWD = "motdepasse-test-2026"


# Facultatif : exécuter la suite sur PostgreSQL (contraintes de longueur, index partiels, verrous réels).
# TEST_PG_URL=postgresql+psycopg://u:p@h/ops TEST_PG_ACC_URL=postgresql+psycopg://u:p@h/acc
PG_URL, PG_ACC_URL = os.getenv("TEST_PG_URL"), os.getenv("TEST_PG_ACC_URL")


def _reset_pg(url):
    from sqlalchemy import create_engine, text
    eng = create_engine(url)
    with eng.begin() as cx:
        cx.execute(text("DROP SCHEMA public CASCADE"))
        cx.execute(text("CREATE SCHEMA public"))
    eng.dispose()


@pytest.fixture
def app(tmp_path):
    if PG_URL:
        _reset_pg(PG_URL)
        _reset_pg(PG_ACC_URL)
        from ytransit.services import accounting_client
        accounting_client._local_ready["url"] = None
    app = create_app(
        TESTING=True, ENV="testing", SECRET_KEY="t" * 40, WTF_CSRF_ENABLED=False,
        DATABASE_URL=PG_URL or f"sqlite:///{tmp_path}/ops.sqlite3",
        ACCOUNTING_DATABASE_URL=PG_ACC_URL or f"sqlite:///{tmp_path}/acc.sqlite3", ACCOUNTING_URL="",
        STORAGE_PATH=str(tmp_path / "storage"), PUBLIC_BASE_URL="http://test.local",
        OWNER_EMAIL="direction@test.local", OWNER_PSEUDO="direction", OWNER_PASSWORD=PWD, OWNER_NAME="Awa",
        PLATFORM_TOKEN="p" * 40, WAVE_WEBHOOK_SECRET="w" * 40, REDIS_URL="", WEBHOOK_ALLOW_PRIVATE=True,
    )
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ.pop("DEMO_PASSWORD", None)
    from ytransit.web.helpers import LIMITERS
    from ytransit.web.api import anon_limiter, partner_limiter
    with app.app_context():
        for limiter in (*LIMITERS, anon_limiter, partner_limiter):
            limiter.reset()
        yield app
        Session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def make_staff(email, role, scope_type="global", scope_id=None):
    user = User(email=email, pseudo=email.split("@")[0].replace(".", "_"), password_hash=generate_password_hash(PWD),
                state="active", email_verified_at=utcnow(), first_name="Staff", last_name=role)
    Session.add(user)
    Session.flush()
    Session.add(RoleAssignment(user_id=user.id, role=role, scope_type=scope_type, scope_id=scope_id))
    Session.flush()
    Session.refresh(user)
    return user


DEMO_PWD = "demo-coursier-2026"


def login(client, identifier):
    pwd = DEMO_PWD if identifier.endswith("@demo.ytransit.local") else PWD
    if "@" in identifier:  # la connexion se fait par pseudo uniquement : on retrouve celui du compte
        from sqlalchemy import func, select
        from ytransit.db import Session
        from ytransit.models import User
        identifier = Session.scalar(select(User.pseudo).where(func.lower(User.email) == identifier.lower())) or identifier
    if identifier == "direction":  # le propriétaire est promu compte système « dashwood » au bootstrap
        identifier = "dashwood"
    r = client.post("/connexion", data={"identifier": identifier, "password": pwd})
    assert r.status_code == 302 and "/connexion" not in r.headers["Location"]
    return r


@pytest.fixture
def world(app):
    """Référentiel de démonstration + partenaire + équipes."""
    from ytransit.seed import seed_demo
    from ytransit.services import partners
    seed_demo()
    owner = Session.scalar(select(User).where(User.email == "direction@test.local"))
    plt = Session.scalar(select(Commune).where(Commune.code == "DKR-PLT"))
    partner, key = partners.create(owner, "Boutique Test", "ops@boutique.test", list(partners.PERMISSIONS), 1000)
    w = {"owner": owner, "plt": plt, "partner": partner, "key": key,
         "ops": make_staff("ops@test.local", "ops_manager"), "compta": make_staff("compta@test.local", "accountant"),
         "compta2": make_staff("compta2@test.local", "accountant"),
         "terr": make_staff("terr@test.local", "territorial_manager", "commune", plt.id)}
    Session.commit()
    return w


def auth(w):
    return {"Authorization": f"Bearer {w['key']}"}


def delivery_body(ref="CMD-1", pickup="DKR-PLT", dropoff="DKR-PLT", **extra):
    body = {"external_reference": ref,
            "pickup": {"address": "Rue 1, Plateau", "commune_code": pickup, "lat": 14.6712, "lng": -17.4370,
                       "contact_name": "Boutique", "contact_phone": "+221770000000"},
            "dropoff": {"address": "Rue 9, Plateau", "commune_code": dropoff, "contact_name": "Client",
                        "contact_phone": "+221770000009"},
            "parcel": {"weight_kg": 2, "description": "Colis"}}
    body.update(extra)
    return body
