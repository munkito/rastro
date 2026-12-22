"""Regex de un paquete instalado desde la web: no pueden colgar la API (CWE-1333, F6 · E5)."""

import time
from typing import Any

from tests.conftest import Client
from tests.graph_api_helpers import new_graph, op, post, post_ok
from tests.package_fixtures import install_ok, upload, widget, zip_of

HOSTILE = "^(a+)+$"
HOSTILE_VALUE = "a" * 2047 + "!"
# Con retroceso catastrófico, 2048 caracteres tardarían años; sin él, lo mismo que una entrada
# corta. Se compara con una referencia de la misma ejecución (CLAUDE.md: sin umbrales absolutos),
# con margen para una máquina cargada.
SLACK = 5


async def timed(call: Any) -> tuple[float, Any]:
    start = time.perf_counter()
    result = await call
    return time.perf_counter() - start, result


def add(value: str) -> dict[str, Any]:
    entity = {"tmp_id": "t1", "type_id": "acme.Widget", "value": value}
    return op("add_entities", {"entities": [entity]})


def hostile_widget(**over: Any) -> dict[str, Any]:
    t = widget(**{"regex_detect": HOSTILE, "detect_priority": 77, "sample_value": "aaaa", **over})
    t["properties"][0]["validation"] = HOSTILE
    return t


async def test_patron_que_re2_no_admite_se_rechaza(admin: Client) -> None:
    backref = widget(sample_value="xx")
    backref["properties"][0]["validation"] = r"^(x)\1$"
    lookbehind = widget(regex_detect="^(?<=a)b$", detect_priority=78)
    for bad, where in [
        (backref, "acme.Widget.serial.validation"),
        (lookbehind, "acme.Widget.regex_detect"),
    ]:
        r = await upload(admin, zip_of(types=[bad]))
        assert r.status_code == 422, r.text
        body = r.json()
        assert body["detail"] == "type_regex_unsupported", body
        assert body["patterns"] == [where]
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert [p["id"] for p in listed if p["source"] != "builtin"] == []  # solo los de plugins/


async def test_patron_catastrofico_instalado_es_inofensivo(admin: Client) -> None:
    await install_ok(admin, zip_of(types=[hostile_widget()]))
    _, gid = await new_graph(admin)
    ref, short = await timed(post(admin, gid, 0, add("a!")))
    assert short.status_code == 422, short.text
    elapsed, r = await timed(post(admin, gid, 0, add(HOSTILE_VALUE)))
    assert elapsed < SLACK * ref + 0.5, (elapsed, ref)
    assert r.status_code == 422, r.text
    await post_ok(admin, gid, 0, add("a" * 2048))


async def test_sample_value_hostil_no_cuelga_la_instalacion(admin: Client) -> None:
    ref, short = await timed(upload(admin, zip_of(types=[hostile_widget(sample_value="a!")])))
    assert short.status_code == 422, short.text
    hostile = zip_of(types=[hostile_widget(sample_value=HOSTILE_VALUE)])
    elapsed, r = await timed(upload(admin, hostile))
    assert elapsed < SLACK * ref + 0.5, (elapsed, ref)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "package_invalid"
