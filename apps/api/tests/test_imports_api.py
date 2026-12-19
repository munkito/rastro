"""Importar y exportar por la API y el worker (F4a-PLAN §1.2, §1.3 y §3)."""

import io
import json
import zipfile
from typing import Any

from rastro_api.main import app
from rastro_worker.imports import run_import
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, new_graph, op, post_ok, state

CSV = (
    "dominio;ip;registrador\nejemplo.com;10.0.0.1;ACME\nejemplo.com;10.0.0.2;ACME\n"
    "mal dominio!;x;\n"
)
MAPPING = {
    "header": True,
    "columns": [
        {"index": 0, "role": "entity", "type_id": "rastro.Domain"},
        {"index": 1, "role": "entity", "type_id": "rastro.IPv4Address"},
        {"index": 2, "role": "property", "of": 0, "name": "registrar"},
    ],
    "links": [{"source": 0, "target": 1, "label": "resuelve"}],
}


def ctx() -> dict[str, Any]:
    return {"redis": app.state.redis, "catalog": app.state.catalog, "formats": app.state.formats}


async def upload(c: Client, gid: str, body: bytes, filename: str, **params: str) -> Any:
    return await c.post(
        f"/api/graphs/{gid}/imports",
        params={"filename": filename, **params},
        content=body,
        headers={"Content-Type": "application/octet-stream"},
    )


async def import_csv(c: Client, gid: str) -> dict[str, Any]:
    r = await upload(c, gid, CSV.encode("latin-1"), "datos.csv")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["import"]["status"] == "awaiting_mapping"
    assert body["preview"]["columns"] == ["dominio", "ip", "registrador"]
    iid = body["import"]["id"]
    r = await c.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    assert r.status_code == 202, r.text
    assert await run_import(ctx(), iid) == "done"
    job: dict[str, Any] = (await c.get(f"/api/imports/{iid}")).json()
    return job


async def test_csv_con_asistente_fusiona_y_cuenta_lo_saltado(
    admin: Client, audit_log: AuditReader
) -> None:
    _, gid = await new_graph(admin)
    job = await import_csv(admin, gid)
    assert job["status"] == "done" and job["progress"] == 100
    s = job["summary"]
    assert (s["entities_created"], s["entities_merged"]) == (3, 1)  # ejemplo.com dos veces
    assert s["skipped_count"] == 2  # en la fila 4: dominio e IP; su enlace va como aviso
    assert {x["row"] for x in s["skipped"]} == {4}
    st = await state(admin, gid)
    dom = next(e for e in st["entities"] if e["type_id"] == "rastro.Domain")
    assert dom["properties"]["registrar"] == "ACME" and len(dom["provenance"]) == 2
    assert len(st["links"]) == 2
    assert job["seq_from"] == 1 and job["seq_to"] == st["version"]
    [entry] = await audit_log(action="graph.import")
    assert entry["details"]["entities_created"] == 3


async def test_rastro_ida_y_vuelta_por_la_api(admin: Client, audit_log: AuditReader) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com", "b.com", note="nota", weight=7, bookmark="red"))
    a, b = (f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map")
    link = {"tmp_id": "l", "source_id": a, "target_id": b, "label": "x", "style": "dashed"}
    await post_ok(admin, gid, 1, op("add_links", {"links": [link]}))
    first = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
    assert first.status_code == 200, first.text
    assert first.headers["content-disposition"].endswith('.rastro"')
    _, gid2 = await new_graph(admin)
    r = await upload(admin, gid2, first.content, "copia.rastro")
    assert r.status_code == 201 and r.json()["import"]["status"] == "queued"
    assert await run_import(ctx(), r.json()["import"]["id"]) == "done"
    second = await admin.get(f"/api/graphs/{gid2}/export", params={"format": "core.rastro"})

    def comparable(raw: bytes) -> list[Any]:
        g = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("graph.json"))
        ents = sorted(
            (e["type_id"], e["value"], e["note"], e["weight"], e["bookmark"], e["x"], e["y"])
            for e in g["entities"]
        )
        lnks = sorted((lk["label"], lk["style"], lk["count"]) for lk in g["links"])
        return [ents, lnks]

    assert comparable(first.content) == comparable(second.content)
    assert len(await audit_log(action="graph.export")) == 2


async def test_viewer_y_auditor_no_exportan_ni_importan(
    admin: Client, make_user: MakeClient
) -> None:
    for name, role in (("vie", "viewer"), ("aud", "auditor")):
        c = await make_user(name, role)
        cid, gid = await new_graph(admin)
        users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
        await admin.put(f"/api/cases/{cid}/members/{users[name]}", json={"role": "viewer"})
        r = await c.get(f"/api/graphs/{gid}/export", params={"format": "core.graphml"})
        assert r.status_code == 403, (role, r.text)
        assert (await upload(c, gid, b"a\n1\n", "x.csv")).status_code == 403


async def test_sin_acceso_al_caso_404(admin: Client, make_user: MakeClient) -> None:
    other = await make_user("otro")
    _, gid = await new_graph(admin)
    assert (
        await other.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    ).status_code == 404
    assert (await upload(other, gid, b"a\n", "x.csv")).status_code == 404
    job = (await upload(admin, gid, b"a\n1\n", "x.csv")).json()["import"]
    assert (await other.get(f"/api/imports/{job['id']}")).status_code == 404


async def test_tope_de_tamano(admin: Client, monkeypatch: Any) -> None:
    from rastro_api.settings import get_settings

    monkeypatch.setattr(get_settings(), "import_max_bytes", 100)
    _, gid = await new_graph(admin)
    assert (await upload(admin, gid, b"x" * 100, "a.csv")).status_code == 201
    _, gid2 = await new_graph(admin)
    assert (await upload(admin, gid2, b"x" * 101, "a.csv")).status_code == 413


async def test_una_importacion_a_la_vez_y_cancelar(admin: Client) -> None:
    _, gid = await new_graph(admin)
    job = (await upload(admin, gid, b"a\n1\n", "x.csv")).json()["import"]
    r = await upload(admin, gid, b"a\n1\n", "y.csv")
    assert r.status_code == 409 and r.json()["detail"] == "import_running"
    r = await admin.post(f"/api/imports/{job['id']}/cancel")
    assert r.json()["status"] == "cancelled"
    assert (await upload(admin, gid, b"a\n1\n", "y.csv")).status_code == 201
    assert await run_import(ctx(), job["id"]) == "skipped"


async def test_formato_desconocido_y_fichero_malo(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, b"x", "virus.exe")
    assert r.status_code == 415
    r = await upload(admin, gid, b"no es un zip", "x.rastro")
    job = r.json()["import"]
    assert await run_import(ctx(), job["id"]) == "error"
    out = (await admin.get(f"/api/imports/{job['id']}")).json()
    assert out["status"] == "error" and "ZIP" in out["error"]


async def test_base_juridica_vencida(admin: Client) -> None:
    cid, gid = await new_graph(admin)
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    r = await upload(admin, gid, b"a\n", "x.csv")
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"


async def test_plantillas(admin: Client, make_user: MakeClient) -> None:
    body = {"name": "Dominios", "columns": ["dominio"], "mapping": MAPPING}
    assert (await admin.put("/api/import-templates", json=body)).status_code == 200
    body["columns"] = ["dominio", "ip"]
    tpl = (await admin.put("/api/import-templates", json=body)).json()
    assert tpl["columns"] == ["dominio", "ip"]
    assert len((await admin.get("/api/import-templates")).json()) == 1
    other = await make_user("otra")
    assert (await other.get("/api/import-templates")).json() == []
    assert (await other.delete(f"/api/import-templates/{tpl['id']}")).status_code == 404
    assert (await admin.delete(f"/api/import-templates/{tpl['id']}")).status_code == 204


async def test_exportar_csv_neutraliza_formulas(admin: Client) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("=HYPERLINK(1)", type_id="rastro.Phrase"))
    r = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.csv"})
    text = zipfile.ZipFile(io.BytesIO(r.content)).read("entities.csv").decode("utf-8-sig")
    assert "'=HYPERLINK(1)" in text


async def test_nombre_con_control_422(admin: Client) -> None:
    _, gid = await new_graph(admin)
    assert (await upload(admin, gid, b"a\n1\n", "x\x00.csv")).status_code == 422
    assert (await upload(admin, gid, b"a\n1\n", "x\n.csv")).status_code == 422


async def test_base_juridica_tambien_al_empezar_y_al_ejecutar(admin: Client) -> None:
    cid, gid = await new_graph(admin)
    job = (await upload(admin, gid, CSV.encode(), "datos.csv")).json()["import"]
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    r = await admin.post(f"/api/imports/{job['id']}/start", json={"mapping": MAPPING})
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"
    await admin.patch(f"/api/cases/{cid}", json={"status": "open"})
    assert (
        await admin.post(f"/api/imports/{job['id']}/start", json={"mapping": MAPPING})
    ).status_code == 202
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    assert await run_import(ctx(), job["id"]) == "error"
    assert (await state(admin, gid))["entities"] == []


async def test_analista_exporta_aunque_en_el_caso_sea_lector(
    admin: Client, make_user: MakeClient
) -> None:
    c = await make_user("lec")
    cid, gid = await new_graph(admin)
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await admin.put(f"/api/cases/{cid}/members/{users['lec']}", json={"role": "viewer"})
    # decisión tomada (19/12/2026): manda el rol global; exportar queda auditado
    r = await c.get(f"/api/graphs/{gid}/export", params={"format": "core.graphml"})
    assert r.status_code == 200


async def test_valor_con_nul_acaba_y_se_cuenta_como_saltado(admin: Client) -> None:
    """Regresión: el resumen guardaba el valor con NUL y Postgres no lo admite en JSONB."""
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, b"a,b\nex\x00ample.com,1\n", "raro.csv")
    iid = r.json()["import"]["id"]
    mapping = {
        "header": True,
        "columns": [{"index": 0, "role": "entity", "type_id": "rastro.Domain"}],
    }
    assert (
        await admin.post(f"/api/imports/{iid}/start", json={"mapping": mapping})
    ).status_code == 202
    assert await run_import(ctx(), iid) == "done"
    job = (await admin.get(f"/api/imports/{iid}")).json()
    assert job["status"] == "done" and job["summary"]["skipped_count"] == 1


async def test_si_no_se_puede_guardar_el_final_queda_en_error(
    admin: Client, monkeypatch: Any
) -> None:
    """Un fallo al guardar el resumen no deja la importación «en curso» para siempre."""
    import rastro_worker.imports as worker

    async def bad_apply(*_: Any) -> dict[str, Any]:
        return {"skipped": [{"reason": "\x00"}]}

    monkeypatch.setattr(worker, "_apply", bad_apply)
    _, gid = await new_graph(admin)
    r = await upload(admin, gid, CSV.encode("latin-1"), "datos.csv")
    iid = r.json()["import"]["id"]
    assert (
        await admin.post(f"/api/imports/{iid}/start", json={"mapping": MAPPING})
    ).status_code == 202
    assert await run_import(ctx(), iid) == "error"
    job = (await admin.get(f"/api/imports/{iid}")).json()
    assert job["status"] == "error" and job["error"]
