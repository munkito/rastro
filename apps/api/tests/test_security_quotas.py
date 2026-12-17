"""Auditoría de seguridad de F0: paginación, cuotas de casos y grafos, y jobs de arq sin pickle.

Hallazgos F6, F14 y F13 (parte del worker) (docs/CHANGELOG.md, «Seguridad (auditoría de F0)»).
"""

import asyncio
import pickle

import pytest

from rastro_api.routers import cases as cases_router
from rastro_api.routers import graphs as graphs_router
from rastro_worker.main import WorkerSettings, job_deserializer, job_serializer
from tests.conftest import Client, MakeClient, case_body


async def _cases(c: Client, n: int) -> list[str]:
    ids = []
    for i in range(n):
        r = await c.post("/api/cases", json=case_body(name=f"Caso {i}"))
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return ids


async def test_cases_are_paginated(make_user: MakeClient) -> None:
    c = await make_user("ana")
    ids = await _cases(c, 3)
    page1 = (await c.get("/api/cases", params={"limit": 2})).json()
    page2 = (await c.get("/api/cases", params={"limit": 2, "offset": 2})).json()
    assert len(page1) == 2 and len(page2) == 1
    assert {x["id"] for x in page1 + page2} == set(ids)
    assert len((await c.get("/api/cases")).json()) == 3


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 501}, {"offset": -1}, {"limit": "x"}, {"offset": "1e9"}]
)
async def test_pagination_bounds(make_user: MakeClient, params: dict[str, object]) -> None:
    c = await make_user("ana")
    cid = (await _cases(c, 1))[0]
    assert (await c.get("/api/cases", params=params)).status_code == 422
    assert (await c.get(f"/api/cases/{cid}/graphs", params=params)).status_code == 422


async def test_graph_quota_and_default_page(make_user: MakeClient) -> None:
    """100 grafos por caso como mucho (el caso nace con «Grafo 1»); la página por defecto es 100."""
    c = await make_user("ana")
    cid = (await _cases(c, 1))[0]
    codes = [
        (await c.post(f"/api/cases/{cid}/graphs", json={"name": f"G{i}"})).status_code
        for i in range(100)
    ]
    assert codes == [201] * 99 + [409]
    graphs = (await c.get(f"/api/cases/{cid}/graphs")).json()
    assert len(graphs) == 100
    assert len((await c.get(f"/api/cases/{cid}/graphs", params={"limit": 500})).json()) == 100


async def test_case_quota_per_user(make_user: MakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cases_router, "MAX_CASES_PER_USER", 2)
    c = await make_user("ana")
    other = await make_user("bea")
    await _cases(c, 2)
    r = await c.post("/api/cases", json=case_body())
    assert r.status_code == 409 and r.json() == {"detail": "quota_exceeded"}
    assert (await other.post("/api/cases", json=case_body())).status_code == 201


async def test_case_quota_under_concurrency(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cases_router, "MAX_CASES_PER_USER", 3)
    c = await make_user("ana")
    rs = await asyncio.gather(*(c.post("/api/cases", json=case_body()) for _ in range(8)))
    assert sorted(r.status_code for r in rs) == [201] * 3 + [409] * 5


async def test_graph_quota_per_case_under_concurrency(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graphs_router, "MAX_GRAPHS_PER_CASE", 4)
    c = await make_user("ana")
    cid = (await _cases(c, 1))[0]  # ya trae «Grafo 1»
    rs = await asyncio.gather(
        *(c.post(f"/api/cases/{cid}/graphs", json={"name": f"G{i}"}) for i in range(8))
    )
    codes = sorted(r.status_code for r in rs)
    assert codes == [201] * 3 + [409] * 5
    assert {r.json()["detail"] for r in rs if r.status_code == 409} == {"quota_exceeded"}
    assert len((await c.get(f"/api/cases/{cid}/graphs")).json()) == 4


def test_worker_uses_json_not_pickle() -> None:
    assert WorkerSettings.job_serializer is job_serializer
    assert WorkerSettings.job_deserializer is job_deserializer
    job = {"t": 1, "f": "ping", "a": [1, "x"], "k": {}, "et": 123}
    assert job_deserializer(job_serializer(job)) == job

    class Boom:
        def __reduce__(self) -> tuple[object, ...]:
            return (print, ("ejecutado",))

    with pytest.raises(ValueError):  # json.JSONDecodeError es un ValueError
        job_deserializer(pickle.dumps(Boom()))


async def test_huge_offset_is_422_not_500(admin: Client) -> None:
    """Hallazgo adversarial: offset mayor que bigint daba 500."""
    assert (await admin.get("/api/cases", params={"offset": 10**30})).status_code == 422
