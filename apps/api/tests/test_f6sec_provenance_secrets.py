"""F6 (seguridad): los settings `admin_only` no llegan a la procedencia ni a su `source_url`.

La procedencia la leen visores, exportaciones y agentes MCP; el resolvedor DoH que fija el admin
puede llevar credenciales, un perfil privado o un host interno."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_transforms_runs_api import graph_with, start
from tests.test_worker_execute import ctx, launch
from tests.transform_fixtures import demo_registry

PRIVATE = "https://usuario:CLAVE-9f3c@8.8.8.8:8443/dns-query/PERFIL-PRIVADO?token=TOKEN-SECRETO"
LEAKS = ("usuario", "CLAVE-9f3c", "PERFIL-PRIVADO", "TOKEN-SECRETO", "dns-query")


def _doh(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={"Status": 0, "Answer": [{"name": "x.", "type": 1, "TTL": 5, "data": "192.0.2.7"}]},
    )


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = demo_registry(tmp_path)
    yield r
    app.state.transforms = old


async def _provenance(admin: Client, gid: str) -> list[dict[str, Any]]:
    st = await state(admin, gid)
    return [p for e in st["entities"] for p in e.get("provenance", [])]


async def test_resolver_del_admin_no_sale_en_la_procedencia(admin: Client) -> None:
    r = await admin.put(
        "/api/admin/transforms/core.dns.domain_to_ipv4", json={"settings": {"resolver": PRIVATE}}
    )
    assert r.status_code == 200, r.text
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    run = (await start(admin, gid, "core.dns.domain_to_ipv4", ids)).json()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(host="8.8.8.8").mock(side_effect=_doh)
        assert await run_transform(ctx(app.state.transforms), run["jobs"][0]["id"]) == "done"
    prov = await _provenance(admin, gid)
    assert prov and all("resolver" not in p["parameters"] for p in prov)
    assert {p["source_url"] for p in prov} == {"https://8.8.8.8:8443"}
    dump = json.dumps(prov)
    assert not [s for s in LEAKS if s in dump]


async def test_parametros_publicos_se_conservan(admin: Client, reg: TransformRegistry) -> None:
    gid, run = await launch(
        admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"), settings={"n": 3}
    )
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    prov = await _provenance(admin, gid)
    assert prov and all(p["parameters"].get("n") == 3 for p in prov)
