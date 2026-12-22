"""Fixtures de las pruebas adversariales de F7 (usuarios nuevos, casos con acceso del agente)."""

import pytest
from f7_helpers import Env


@pytest.fixture
def owner(make_user):
    """Un analyst nuevo por prueba: así no comparten tope de tokens, de pendientes ni de búsquedas."""
    return make_user("analyst")


@pytest.fixture
def other(make_user):
    return make_user("analyst")


@pytest.fixture
def env(owner, make_case, admin):
    """Caso del `owner` con el acceso del agente encendido, un token read_write y su grafo."""
    case = make_case(owner, agent_access=True)
    return Env(owner, case, admin)


@pytest.fixture
def make_env(make_case, admin, make_user):
    def _make(owner=None, **over):
        owner = owner or make_user("analyst")
        over.setdefault("agent_access", True)
        case = make_case(owner, **over)
        if not case.get("agent_access", False) and over["agent_access"]:
            owner.api.patch(f"/api/cases/{case['id']}", json={"agent_access": True})
        return Env(owner, case, admin)

    return _make
