"""Servidor TRX de prueba (`plugins/examples/trx`) en proceso, con el adaptador de Rastro (F6 · E4).

Se levanta en 127.0.0.1 con un puerto libre, en un hilo, y se le habla con las funciones del
adaptador (`request_body`, `parse_response`) y con un job de verdad (`run_transform`).
"""

import importlib.util
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from rastro_api.core.transforms.trx_run import request_body
from rastro_api.core.transforms.trx_xml import parse_response
from rastro_sdk import InEntity
from rastro_sdk.loader import discover_packages
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_remote_run import ctx, job_of, launch
from tests.trx_fixtures import CORREOS, INVERTIR, trx_with_transforms

ROOT = Path(__file__).parents[3]
EXAMPLE = ROOT / "plugins" / "examples" / "trx"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("trx_ejemplo", EXAMPLE / "server.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


server_mod = _load()


@pytest.fixture
def trx_url() -> Iterator[str]:
    srv = server_mod.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _post(url: str, name: str, entity: InEntity, settings: dict[str, Any] | None = None) -> Any:
    body = request_body(entity, settings or {}, 12)
    r = httpx.post(f"{url}/run/{name}", content=body, headers={"Content-Type": "text/xml"})
    return r


def test_invertir_con_el_adaptador(trx_url: str) -> None:
    r = _post(trx_url, "DominioAFraseInvertida", InEntity("rastro.Domain", "example.com"))
    assert r.status_code == 200
    [e] = parse_response(r.content).entities
    assert (e.type, e.value, e.link_label) == ("maltego.Phrase", "moc.elpmaxe", "al revés")
    assert e.fields == {"origen": "ejemplo"}


def test_tipo_propio_mensaje_y_error_fatal(trx_url: str) -> None:
    r = _post(trx_url, "DominioATipoPropio", InEntity("rastro.Domain", "example.com"))
    got = parse_response(r.content)
    assert [(e.type, e.value) for e in got.entities] == [
        ("ejemplo.TipoPropio", "propio:example.com")
    ]
    assert got.messages == [("Inform", "1 entidad de tipo propio para example.com")]
    r = _post(
        trx_url, "DominioATipoPropio", InEntity("rastro.Domain", "a.example"), {"fallar": True}
    )
    assert parse_response(r.content).messages[0][0] == "FatalError"


def test_peticiones_que_el_ejemplo_rechaza(trx_url: str) -> None:
    assert httpx.post(f"{trx_url}/run/NoExiste", content=b"<a/>").status_code == 404
    bad = b'<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'
    assert httpx.post(f"{trx_url}/run/DominioATipoPropio", content=bad).status_code == 400
    utf16 = bad.decode().encode("utf-16")
    assert httpx.post(f"{trx_url}/run/DominioATipoPropio", content=utf16).status_code == 400
    r = _post(trx_url, "DominioAFraseInvertida", InEntity("rastro.Phrase", "hola"))
    got = parse_response(r.content)
    assert got.entities == [] and got.messages[0][0] == "PartialError"
    assert httpx.get(trx_url).status_code == 200


def test_token_opcional(trx_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRX_EXAMPLE_TOKEN", "t" * 32)
    entity = InEntity("rastro.Domain", "example.com")
    assert _post(trx_url, "DominioAFraseInvertida", entity).status_code == 401
    assert httpx.get(trx_url).status_code == 401
    body = request_body(entity, {}, 12)
    r = httpx.post(
        f"{trx_url}/run/DominioAFraseInvertida",
        content=body,
        headers={"Authorization": f"Bearer {'t' * 32}"},
    )
    assert r.status_code == 200


async def test_job_de_punta_a_punta_contra_el_ejemplo(admin: Client, trx_url: str) -> None:
    custom = {
        **CORREOS,
        "id": "propio",
        "trx_name": "DominioATipoPropio",
        "outputs": ["rastro.Phrase"],
        "personal_data": False,
        "settings": INVERTIR["settings"],
    }
    await trx_with_transforms(admin, "ejemplo", url=trx_url, transforms=[INVERTIR, custom])
    allow = ("127.0.0.1/32",)
    _, gid, run = await launch(admin, "remote.ejemplo.invertir")
    assert await run_transform(ctx(allow), run["jobs"][0]["id"]) == "done"
    _, gid2, run2 = await launch(admin, "remote.ejemplo.propio")
    assert await run_transform(ctx(allow), run2["jobs"][0]["id"]) == "done"
    _, _, run3 = await launch(admin, "remote.ejemplo.propio", settings={"fallar": True})
    assert await run_transform(ctx(allow), run3["jobs"][0]["id"]) == "error"
    values = {e["value"] for e in (await state(admin, gid))["entities"]}
    assert values == {"example.com", "moc.elpmaxe"}
    [ph] = [e for e in (await state(admin, gid2))["entities"] if e["type_id"] == "rastro.Phrase"]
    assert ph["properties"]["trx_type"] == "ejemplo.TipoPropio"
    assert (await job_of(admin, run3))["error"] == "fallo pedido con el ajuste fallar"


def test_el_servidor_no_carga_el_ejemplo_trx_como_plugin() -> None:
    names = {p.name for p in discover_packages(ROOT / "plugins")}
    assert not ({"examples", "trx"} & names)
    assert not (EXAMPLE / "package.yaml").exists()
    assert not (ROOT / "plugins" / "examples" / "package.yaml").exists()
