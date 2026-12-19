"""Límites de tamaño y de trabajo del grafo (auditoría de seguridad, F8, F11 y F13).

- F8: `display_overrides` y las propiedades de un enlace tienen tope en bytes al escribir, y
  `GET /state` no carga en la API un estado mayor que su presupuesto (413 `graph_too_large`).
- F11: `GET /ops` corta la página por bytes además de por número y lo dice con `more`.
- F13: un lote que obliga a recargar muchas veces se corta pronto (422 `batch_too_complex`) y se
  ejecuta fuera del bucle de eventos.
"""

import threading
import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph import oplog, read
from rastro_api.core.graph import ops as ops_mod
from rastro_api.core.graph.model import MAX_DISPLAY_OVERRIDES_BYTES, MAX_PROPERTIES_BYTES
from rastro_api.db.base import get_engine
from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok


def _detail(r: Any) -> dict[str, Any]:
    d: dict[str, Any] = r.json()["detail"][0]
    return d


async def _two_linked(client: Client) -> tuple[str, list[str], str]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add("a.com", "b.com"))
    ids = list(id_map(res["results"][0]).values())
    link = op("add_links", {"links": [{"tmp_id": "l", "source_id": ids[0], "target_id": ids[1]}]})
    lres = await post_ok(client, gid, 1, link)
    return gid, ids, id_map(lres["results"][0])["l"]


# --- F8: topes al escribir -------------------------------------------------------------------


async def test_display_overrides_have_a_byte_cap(admin: Client) -> None:
    gid, ids, _ = await _two_linked(admin)
    ok = {"a": "x" * (MAX_DISPLAY_OVERRIDES_BYTES - 100)}
    await post_ok(
        admin, gid, 2, op("update_entity", {"id": ids[0], "set": {"display_overrides": ok}})
    )
    big = {"a": "x" * (MAX_DISPLAY_OVERRIDES_BYTES + 1)}
    r = await post(
        admin, gid, 3, op("update_entity", {"id": ids[0], "set": {"display_overrides": big}})
    )
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "too_large"
    # en bytes UTF-8, no en caracteres: 4 bytes por carácter fuera del plano básico
    astral = {"a": "\U0001f600" * (MAX_DISPLAY_OVERRIDES_BYTES // 4 + 1)}
    r = await post(
        admin, gid, 3, op("update_entity", {"id": ids[0], "set": {"display_overrides": astral}})
    )
    assert r.status_code == 422 and _detail(r)["type"] == "too_large"


async def test_link_properties_have_a_byte_cap(admin: Client) -> None:
    gid, ids, lid = await _two_linked(admin)
    big = {"a": "x" * (MAX_PROPERTIES_BYTES + 1)}
    r = await post(admin, gid, 2, op("update_link", {"id": lid, "set": {"properties": big}}))
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "too_large"
    new = {"tmp_id": "n", "source_id": ids[1], "target_id": ids[0], "properties": big}
    r = await post(admin, gid, 2, op("add_links", {"links": [new]}))
    assert r.status_code == 422 and _detail(r)["type"] == "too_large"
    # tampoco sumando en la fusión de un enlace repetido: la suma pasa del tope
    half = {"tmp_id": "m", "source_id": ids[0], "target_id": ids[1]}
    await post_ok(
        admin, gid, 2, op("add_links", {"links": [{**half, "properties": {"a": "x" * 40_000}}]})
    )
    r = await post(
        admin, gid, 3, op("add_links", {"links": [{**half, "properties": {"b": "y" * 40_000}}]})
    )
    assert r.status_code == 422 and _detail(r)["type"] == "too_large"


# --- F8: presupuesto de GET /state -----------------------------------------------------------


@pytest.mark.parametrize("fmt", ["objects", "columns"])
async def test_state_over_budget_is_413(
    admin: Client, monkeypatch: pytest.MonkeyPatch, fmt: str
) -> None:
    gid, _, _ = await _two_linked(admin)
    r = await admin.get(f"/api/graphs/{gid}/state", params={"format": fmt})
    assert r.status_code == 200
    size = len(r.content)
    monkeypatch.setattr(read, "STATE_MAX_BYTES", size)
    assert (await admin.get(f"/api/graphs/{gid}/state", params={"format": fmt})).status_code == 200
    monkeypatch.setattr(read, "STATE_MAX_BYTES", size - 1)
    r = await admin.get(f"/api/graphs/{gid}/state", params={"format": fmt})
    assert r.status_code == 413, r.text
    assert r.json()["detail"] == "graph_too_large"


async def test_state_json_returns_bytes_built_by_postgres(admin: Client) -> None:
    """Sin copia intermedia en `str`: PostgreSQL entrega ya los bytes UTF-8."""
    gid, _, _ = await _two_linked(admin)
    async with AsyncSession(get_engine()) as db:
        body = await read.state_json(db, uuid.UUID(gid))
    assert isinstance(body, bytes) and body.startswith(b"{")


# --- F11: páginas de GET /ops por bytes ------------------------------------------------------


async def _noted_graph(client: Client, n: int) -> str:
    _, gid = await new_graph(client)
    for i in range(n):
        await post_ok(client, gid, i, add(f"n{i}.com", note="z" * 2000))
    return gid


async def test_ops_page_is_cut_by_bytes(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    gid = await _noted_graph(admin, 5)
    full = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 0})).json()
    assert len(full["ops"]) == 5 and full["version"] == 5 and full["more"] is False
    monkeypatch.setattr(oplog, "OPS_PAGE_MAX_BYTES", 3000)
    seen: list[int] = []
    since = 0
    for _ in range(10):
        page = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": since})).json()
        assert 1 <= len(page["ops"]) < 5  # al menos una, aunque ella sola pase del presupuesto
        seen += [o["seq"] for o in page["ops"]]
        assert page["version"] == seen[-1]
        since = page["version"]
        if not page["more"]:
            break
    assert seen == [1, 2, 3, 4, 5]


async def test_ops_page_cut_by_count_says_more(admin: Client) -> None:
    gid = await _noted_graph(admin, 3)
    page = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 0, "limit": 2})).json()
    assert [o["seq"] for o in page["ops"]] == [1, 2] and page["version"] == 2 and page["more"]
    page = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 2, "limit": 2})).json()
    assert [o["seq"] for o in page["ops"]] == [3] and page["more"] is False
    empty = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 3})).json()
    assert empty == {"version": 3, "ops": [], "more": False}


async def test_version_conflict_is_cut_by_bytes(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid = await _noted_graph(admin, 4)
    monkeypatch.setattr(oplog, "OPS_PAGE_MAX_BYTES", 3000)
    r = await post(admin, gid, 0, add("otro.com"))
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["more"] is True and 1 <= len(body["ops"]) < 4
    assert body["version"] == body["ops"][-1]["seq"]


# --- F13: relanzar un lote tiene un tope de trabajo ------------------------------------------


async def _many(client: Client, n: int) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add(*[f"e{i}.com" for i in range(n)]))
    return gid, list(id_map(res["results"][0]).values())


def _rerun_batch(ids: list[str], k: int) -> list[dict[str, Any]]:
    """Un `move` de todas y `k` cambios de valor: cada uno pide una carga nueva (`NeedMore`)."""
    move = op("move", {"positions": [{"id": i, "x": 1.0, "y": 2.0} for i in ids]})
    changes = [
        op("update_entity", {"id": ids[j], "set": {"value": f"nuevo{j}.com"}}) for j in range(k)
    ]
    return [move, *changes]


async def test_rerun_work_is_bounded(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    gid, ids = await _many(admin, 200)
    calls: list[int] = []
    real = ops_mod.run_batch

    def counting(st: Any, fresh: Any) -> Any:
        calls.append(threading.get_ident())
        return real(st, fresh)

    monkeypatch.setattr(ops_mod, "run_batch", counting)
    monkeypatch.setattr(ops_mod, "RERUN_WORK_BUDGET", 900)
    r = await post(admin, gid, 1, *_rerun_batch(ids, 30))
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "batch_too_complex"
    # peso ≈ 231 (200 posiciones + 31 operaciones): 900 // 231 < MIN_RERUNS
    assert len(calls) <= ops_mod.MIN_RERUNS
    # nada escrito
    assert (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 1})).json()["ops"] == []


async def test_small_batches_can_still_reload(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, ids = await _many(admin, 3)
    calls: list[int] = []
    real = ops_mod.run_batch

    def counting(st: Any, fresh: Any) -> Any:
        calls.append(threading.get_ident())
        return real(st, fresh)

    monkeypatch.setattr(ops_mod, "run_batch", counting)
    res = await post_ok(admin, gid, 1, *_rerun_batch(ids, 3))
    assert res["version"] == 5 and len(calls) == 4
    # el trabajo de CPU va en otro hilo: el bucle de eventos sigue atendiendo a los demás
    assert all(t != threading.get_ident() for t in calls)
