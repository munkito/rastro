"""Informes e imagen por la API y el worker (F4b-PLAN §1, F4b-03 a F4b-06)."""

import base64
import io
import threading
from typing import Any

import pytest
from docx import Document

from rastro_api.main import app
from rastro_worker.reports import run_report
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok, state


def ctx() -> dict[str, Any]:
    return {"redis": app.state.redis, "catalog": app.state.catalog, "reports": app.state.reports}


def png_b64(w: int = 30, h: int = 20, fmt: str = "PNG") -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, fmt)
    return base64.b64encode(buf.getvalue()).decode()


def flat_png_b64(w: int, h: int) -> str:
    """Un PNG de 1 bit por píxel: pesa poco aunque tenga muchos píxeles."""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("1", (w, h), 0).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def body(**kw: Any) -> dict[str, Any]:
    return {"format": "core.pdf", "scope": "graph", "lang": "es", **kw}


async def graph_with(c: Client, *values: str) -> tuple[str, str]:
    cid, gid = await new_graph(c)
    await post_ok(c, gid, 0, add(*values))
    return cid, gid


async def generate(c: Client, gid: str, **kw: Any) -> dict[str, Any]:
    r = await c.post(f"/api/graphs/{gid}/reports", json=body(**kw))
    assert r.status_code == 202, r.text
    rep: dict[str, Any] = r.json()
    assert rep["status"] == "queued"
    assert await run_report(ctx(), rep["id"]) == "done"
    return rep


async def test_pdf_completo_se_descarga_una_vez(admin: Client, audit_log: AuditReader) -> None:
    _, gid = await graph_with(admin, "ejemplo.com", "otro.com")
    rep = await generate(admin, gid, image_png=png_b64(), classification="internal")
    st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    assert st["status"] == "done" and st["progress"] == 100 and st["entities"] == 2
    r = await admin.get(f"/api/reports/{rep['id']}/file")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].endswith('.pdf"')
    assert (await admin.get(f"/api/reports/{rep['id']}/file")).status_code == 410
    [entry] = await audit_log(action="graph.report")
    assert entry["details"]["format"] == "core.pdf"
    assert entry["details"]["entities"] == 2 and len(entry["details"]["sha256"]) == 64
    assert entry["details"]["classification"] == "internal"


async def test_seleccion_en_docx(admin: Client) -> None:
    _, gid = await graph_with(admin, "uno.com", "dos.com", "tres.com")
    ids = {e["value"]: e["id"] for e in (await state(admin, gid))["entities"]}
    rep = await generate(
        admin, gid, format="core.docx", scope="selection", entity_ids=[ids["dos.com"]]
    )
    data = (await admin.get(f"/api/reports/{rep['id']}/file")).content
    doc = Document(io.BytesIO(data))
    text = " ".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    assert "dos.com" in text and "uno.com" not in text and "tres.com" not in text


async def test_seleccion_con_ids_ajenos_422(admin: Client) -> None:
    _, gid = await graph_with(admin, "uno.com")
    r = await admin.post(
        f"/api/graphs/{gid}/reports",
        json=body(scope="selection", entity_ids=["00000000-0000-0000-0000-000000000001"]),
    )
    assert r.status_code == 422 and r.json()["detail"] == "unknown_entities"
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(scope="selection", entity_ids=[]))
    assert r.status_code == 422


async def test_tope_de_entidades(admin: Client, monkeypatch: Any) -> None:
    import rastro_api.core.reports.jobs as jobs

    monkeypatch.setattr(jobs, "MAX_REPORT_ENTITIES", 2)
    _, gid = await graph_with(admin, "a.com", "b.com", "c.com")
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body())
    assert r.status_code == 422 and r.json()["detail"] == "too_many_entities"
    assert r.json()["info"] == {"entities": 3, "max": 2}


async def test_imagen_mala_422(admin: Client) -> None:
    _, gid = await graph_with(admin, "a.com")
    for bad in ("no es base64!", base64.b64encode(b"GIF89a....").decode(), png_b64(8001, 2)):
        r = await admin.post(f"/api/graphs/{gid}/reports", json=body(image_png=bad))
        assert r.status_code == 422 and r.json()["detail"] == "bad_image", bad[:20]
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(image_png=png_b64(fmt="JPEG")))
    assert r.status_code == 422


async def test_imagen_tope_de_pixeles_totales_422(admin: Client) -> None:
    _, gid = await graph_with(admin, "a.com")
    for w, h in ((8000, 8000), (4001, 4000), (6000, 3000)):  # F1: caben por lado, no en memoria
        r = await admin.post(f"/api/graphs/{gid}/reports", json=body(image_png=flat_png_b64(w, h)))
        assert r.status_code == 422 and r.json()["detail"] == "bad_image", (w, h)
    r = await admin.post(
        f"/api/graphs/{gid}/reports", json=body(image_png=flat_png_b64(4000, 4000))
    )
    assert r.status_code == 202, r.text


async def test_imagen_se_descodifica_fuera_del_bucle(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.core.reports import image

    real, seen = image.clean_png, []

    def spy(raw: bytes) -> bytes:
        seen.append(threading.current_thread())
        return real(raw)

    monkeypatch.setattr(image, "clean_png", spy)
    _, gid = await graph_with(admin, "a.com")
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(image_png=png_b64()))
    assert r.status_code == 202
    assert seen and all(t is not threading.main_thread() for t in seen)  # F9


async def test_con_informe_en_marcha_no_se_descodifica_la_imagen(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_api.core.reports import image

    _, gid = await graph_with(admin, "a.com")
    first = await admin.post(f"/api/graphs/{gid}/reports", json=body())
    assert first.status_code == 202  # queda en cola: sigue activo

    def boom(raw: bytes) -> bytes:
        raise AssertionError("no debía descodificar")

    monkeypatch.setattr(image, "clean_png", boom)
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(image_png=png_b64()))
    assert r.status_code == 409 and r.json()["detail"] == "report_running"


async def test_campos_desconocidos_o_invalidos_422(admin: Client) -> None:
    _, gid = await graph_with(admin, "a.com")
    for extra in ({"classification": "secreto"}, {"lang": "fr"}, {"x": 1}, {"scope": "todo"}):
        r = await admin.post(f"/api/graphs/{gid}/reports", json=body(**extra))
        assert r.status_code == 422, extra
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(format="core.nada"))
    assert r.status_code == 404 and r.json()["detail"] == "unknown_format"


async def test_permisos_y_base_juridica(admin: Client, make_user: MakeClient) -> None:
    cid, gid = await graph_with(admin, "a.com")
    users: dict[str, str] = {}
    for name, role in (("vie4b", "viewer"), ("aud4b", "auditor")):
        c = await make_user(name, role)
        users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
        await admin.put(f"/api/cases/{cid}/members/{users[name]}", json={"role": "viewer"})
        assert (await c.post(f"/api/graphs/{gid}/reports", json=body())).status_code == 403
    other = await make_user("otro4b")
    assert (await other.post(f"/api/graphs/{gid}/reports", json=body())).status_code == 404
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body())
    assert r.status_code == 403 and r.json()["detail"] == "legal_basis_required"


async def test_solo_el_autor_ve_su_informe(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana4b")
    cid, gid = await graph_with(admin, "a.com")
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await admin.put(f"/api/cases/{cid}/members/{users['ana4b']}", json={"role": "editor"})
    rep = await generate(admin, gid)
    assert (await ana.get(f"/api/reports/{rep['id']}")).status_code == 404
    assert (await ana.get(f"/api/reports/{rep['id']}/file")).status_code == 404


async def test_uno_a_la_vez_por_usuario(admin: Client) -> None:
    _, gid = await graph_with(admin, "a.com")
    assert (await admin.post(f"/api/graphs/{gid}/reports", json=body())).status_code == 202
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body())
    assert r.status_code == 409 and r.json()["detail"] == "report_running"


async def test_base_juridica_al_generar(admin: Client) -> None:
    cid, gid = await graph_with(admin, "a.com")
    rep = (await admin.post(f"/api/graphs/{gid}/reports", json=body())).json()
    await admin.patch(f"/api/cases/{cid}", json={"status": "closed"})
    assert await run_report(ctx(), rep["id"]) == "error"
    st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    assert st["status"] == "error" and st["error"]


async def test_imagen_la_saca_tambien_un_lector_y_queda_auditada(
    admin: Client, make_user: MakeClient, audit_log: AuditReader
) -> None:
    vie = await make_user("vimg4b", "viewer")
    cid, gid = await graph_with(admin, "a.com")
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await admin.put(f"/api/cases/{cid}/members/{users['vimg4b']}", json={"role": "viewer"})
    img = {"format": "svg", "scope": "view", "entities": 1, "legend": True}
    assert (await vie.post(f"/api/graphs/{gid}/image-exports", json=img)).status_code == 201
    [entry] = await audit_log(action="graph.export_image")
    assert entry["actor"] == "vimg4b"
    assert entry["details"] == {"graph_id": gid, **img}
    bad = {**img, "format": "gif"}
    assert (await vie.post(f"/api/graphs/{gid}/image-exports", json=bad)).status_code == 422
    other = await make_user("oimg4b")
    assert (await other.post(f"/api/graphs/{gid}/image-exports", json=img)).status_code == 404


async def test_seleccion_de_mas_de_2000_es_too_many_y_el_anuncio_es_estricto(admin: Client) -> None:
    _, gid = await graph_with(admin, "a.com")
    ids = [f"00000000-0000-0000-0000-{i:012d}" for i in range(2001)]
    r = await admin.post(f"/api/graphs/{gid}/reports", json=body(scope="selection", entity_ids=ids))
    assert r.status_code == 422 and r.json()["detail"] == "too_many_entities"
    assert r.json()["info"] == {"entities": 2001, "max": 2000}
    base = {"format": "png", "scope": "graph", "entities": 1, "legend": False}
    for bad in ({"entities": "5"}, {"entities": True}, {"legend": "yes"}, {"legend": 1}):
        r = await admin.post(f"/api/graphs/{gid}/image-exports", json={**base, **bad})
        assert r.status_code == 422, bad


async def test_cuerpo_por_trozos_se_corta_al_leer(admin: Client, monkeypatch: Any) -> None:
    import rastro_api.routers.reports as rr

    monkeypatch.setattr(rr, "REPORT_MAX_BODY_BYTES", 1000)
    _, gid = await graph_with(admin, "a.com")

    async def chunks() -> Any:
        for _ in range(10):
            yield b" " * 200

    r = await admin.post(
        f"/api/graphs/{gid}/reports", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413 and r.json()["detail"] == "body_too_large"
