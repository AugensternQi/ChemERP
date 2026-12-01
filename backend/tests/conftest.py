import os
import uuid

os.environ.setdefault("CHEMERP_ATTACHMENT_DIR", "/tmp/chemerp-test-attachments")
os.environ.setdefault("CHEMERP_DATABASE_URL", "postgresql+psycopg://chemerp:chemerp@localhost:5432/chemerp_test")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import FinanceAccount, Tenant, User, Warehouse  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "test-pass-123"
_PW_HASH = hash_password(PASSWORD)


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    assert "test" in str(engine.url.database), "refusing to run tests against a non-test database"
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.upgrade(cfg, "head")
    yield


class Api:
    def __init__(self, client: TestClient, token: str | None):
        self.c, self.token = client, token

    def _h(self, idem=None):
        h = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if idem:
            h["Idempotency-Key"] = idem
        return h

    def get(self, url, **params):
        return self.c.get(url, params=params, headers=self._h())

    def post(self, url, json=None, idem=None):
        return self.c.post(url, json=json or {}, headers=self._h(idem))

    def put(self, url, json=None):
        return self.c.put(url, json=json or {}, headers=self._h())

    def ok(self, method, url, *args, **kw):
        r = getattr(self, method)(url, *args, **kw)
        assert r.status_code < 300, f"{method.upper()} {url} -> {r.status_code}: {r.text}"
        return r.json()


@pytest.fixture
def client():
    return TestClient(app)


def make_tenant(client: TestClient) -> dict:
    """Create an isolated tenant with one user per role, a warehouse and a bank account."""
    code = "t" + uuid.uuid4().hex[:10]
    db = SessionLocal()
    t = Tenant(code=code, name=f"测试化工{code}", settings={})
    db.add(t)
    db.flush()
    for role in ("admin", "manager", "sales", "purchaser", "warehouse", "finance"):
        db.add(User(tenant_id=t.id, username=role, display_name=f"{role}用户", role=role, password_hash=_PW_HASH))
    db.add(User(tenant_id=t.id, username="sales2", display_name="销售二", role="sales", password_hash=_PW_HASH))
    wh = Warehouse(tenant_id=t.id, code="WH1", name="主仓库")
    wh2 = Warehouse(tenant_id=t.id, code="WH2", name="二号仓")
    acct = FinanceAccount(tenant_id=t.id, name="基本户", account_type="bank")
    db.add_all([wh, wh2, acct])
    db.commit()
    apis = {}
    for role in ("admin", "manager", "sales", "purchaser", "warehouse", "finance", "sales2"):
        r = client.post("/api/auth/login", json={"tenant_code": code, "username": role, "password": PASSWORD})
        assert r.status_code == 200, r.text
        apis[role] = Api(client, r.json()["token"])
    out = {"code": code, "tenant_id": t.id, "wh": wh.id, "wh2": wh2.id, "acct": acct.id, **apis}
    db.close()
    return out


@pytest.fixture
def T(client):
    return make_tenant(client)


@pytest.fixture
def T2(client):
    return make_tenant(client)


def idem() -> str:
    return uuid.uuid4().hex
