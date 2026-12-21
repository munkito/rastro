"""Adversariales a ciegas del WebSocket de ejecuciones (F5-15; docs/api/F5.md §3): sesión (4401),
Origin (4403), acceso al caso (4404) y que lo primero sea el estado."""

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import Client, MakeClient
from tests.f5adv_runs_support import ONE, PUBLIC_ORIGIN, cookie_header, serving, ws_probe
from tests.machine_run_fixtures import add_member, launched

pytest_plugins = ["tests.machine_run_fixtures"]


@pytest.fixture(autouse=True)
def _demo(reg: TransformRegistry) -> None:
    """Todas las pruebas de este fichero ven los transforms `demo`."""


def _rejected(res: tuple[str, object]) -> bool:
    kind, val = res
    return (kind == "close" and val in (4401, 4403, 4404)) or (kind == "http" and val == 403)


async def test_sin_sesion_4401_y_cookie_falsa(admin: Client) -> None:
    _, run = await launched(admin, ONE)
    async with serving() as port:
        assert await ws_probe(port, run["id"], None) == ("close", 4401)
        assert _rejected(await ws_probe(port, run["id"], "rastro_session=" + "z" * 43))
        assert _rejected(await ws_probe(port, run["id"], "x=1; y=2"))


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://localhost", "https://localhost.evil.example", "null",
     "https://LOCALHOST.evil.example", "https://localhost:8443", None],
)  # fmt: skip
async def test_origin_ajeno_o_ausente(admin: Client, origin: str | None) -> None:
    _, run = await launched(admin, ONE)
    async with serving() as port:
        res = await ws_probe(port, run["id"], cookie_header(admin), origin=origin)
        assert _rejected(res), (origin, res)
        if origin and origin != PUBLIC_ORIGIN:
            assert res == ("close", 4403)


async def test_un_extrano_no_entra_y_no_se_distingue_de_inexistente(
    admin: Client, make_user: MakeClient
) -> None:
    sam = await make_user("sam")
    _, run = await launched(admin, ONE)
    async with serving() as port:
        stranger = await ws_probe(port, run["id"], cookie_header(sam))
        missing = await ws_probe(port, "00000000-0000-4000-8000-000000000000", cookie_header(sam))
        assert stranger == ("close", 4404) and missing == stranger
        for rid in ("no-uuid", "x" * 5000, "..%2f", "0"):
            assert _rejected(await ws_probe(port, rid, cookie_header(admin))), rid


async def test_miembros_ven_el_estado_primero_incluido_un_lector(
    admin: Client, make_user: MakeClient
) -> None:
    vic = await make_user("vic")
    gid, run = await launched(admin, ONE)
    await add_member(admin, gid, "vic", "viewer")
    async with serving() as port:
        for c in (admin, vic):
            kind, msg = await ws_probe(port, run["id"], cookie_header(c))
            assert kind == "msg" and msg["type"] == "snapshot", (kind, msg)
            assert msg["run"]["id"] == run["id"]


async def test_quien_pierde_el_acceso_ya_no_entra(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    gid, run = await launched(admin, ONE)
    await add_member(admin, gid, "ana", "viewer")
    async with serving() as port:
        assert (await ws_probe(port, run["id"], cookie_header(ana)))[0] == "msg"
        cookie = cookie_header(ana)
        assert (await ana.post("/api/auth/logout")).status_code in (200, 204)
        assert _rejected(await ws_probe(port, run["id"], cookie))
