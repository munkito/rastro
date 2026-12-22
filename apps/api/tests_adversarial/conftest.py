"""Fixtures de las pruebas adversariales (habla directamente con la API, sin caddy)."""

import os

import pytest
from helpers import ADMIN_PASSWORD, ADMIN_USER, Api, case_payload, create_user, enable_mfa, login

pytest_plugins = ["graph_fixtures", "transform_fixtures", "report_fixtures", "f7_fixtures"]


def pytest_collection_modifyitems(items):
    # Las pruebas que bloquean la IP de pruebas van al final.
    items.sort(key=lambda i: 1 if i.get_closest_marker("ip_lockout") else 0)


@pytest.fixture(scope="session")
def admin() -> Api:
    if not ADMIN_PASSWORD:
        pytest.fail("Define RASTRO_TEST_ADMIN_USER y RASTRO_TEST_ADMIN_PASSWORD", pytrace=False)
    r, api = login(ADMIN_USER, ADMIN_PASSWORD, xff=False)
    if r.status_code != 200:
        pytest.fail(f"No se puede entrar como admin: {r.status_code} {r.text}", pytrace=False)
    return api


@pytest.fixture(scope="session")
def admin_me(admin):
    return admin.get("/api/auth/me").json()


@pytest.fixture(scope="session", autouse=True)
def _dns_resolver(admin):
    """Con RASTRO_TEST_DOH, los transforms DNS resuelven contra ese DoH (la CI usa `doh_stub.py`)."""
    url = os.environ.get("RASTRO_TEST_DOH")
    if not url:
        return
    r = admin.get("/api/admin/transforms")
    assert r.status_code == 200, r.text
    for t in r.json()["transforms"]:
        if t["id"].startswith("core.dns."):
            put = admin.put(
                f"/api/admin/transforms/{t['id']}", json={"settings": {"resolver": url}}
            )
            assert put.status_code == 200, put.text


@pytest.fixture(scope="session", autouse=True)
def _users(admin):
    """Crea y abre sesión de todos los roles antes de que ningún intento fallido bloquee la IP."""
    return {
        k: create_user(admin, k.rstrip("2")) for k in ("analyst", "analyst2", "viewer", "auditor")
    }


@pytest.fixture(scope="session")
def analyst(_users):
    return _users["analyst"]


@pytest.fixture(scope="session")
def analyst2(_users):
    return _users["analyst2"]


@pytest.fixture(scope="session")
def viewer(_users):
    return _users["viewer"]


@pytest.fixture(scope="session")
def auditor(_users):
    return _users["auditor"]


@pytest.fixture
def make_user(admin):
    def _make(role="analyst", **kw):
        return create_user(admin, role, **kw)

    return _make


@pytest.fixture
def mfa_user(admin):
    return enable_mfa(create_user(admin, "analyst"))


@pytest.fixture
def make_case(admin):
    """Crea casos como `owner` (Ctx) y los borra al final con el admin (mejor esfuerzo)."""
    created = []

    def _make(owner, **over):
        payload = case_payload(**over)
        r = owner.api.post("/api/cases", json=payload)
        assert r.status_code == 201, r.text
        case = r.json()
        created.append((case["id"], case["name"]))
        return case

    yield _make
    for cid, name in created:
        r = admin.get(f"/api/cases/{cid}")
        if r.status_code == 200:
            # Borrar un caso con un grafo de 20.000 entidades puede pasar de 60 s si coincide con un
            # checkpoint de Postgres (diagnóstico en CHANGELOG, 20/12); el arreglo de verdad, borrar
            # en segundo plano o por lotes, va en F8. Aquí solo se da más margen a la limpieza.
            admin.delete(f"/api/cases/{cid}", params={"confirm": r.json()["name"]}, timeout=300)
