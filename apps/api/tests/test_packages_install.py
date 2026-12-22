"""Paquetes instalables: ciclo completo, términos, colisiones y espacio de nombres (F6 · E5)."""

from typing import Any

from rastro_sdk.package_archive import pack
from tests.conftest import AuditReader, Client, MakeClient, new_client
from tests.graph_api_helpers import add, id_map, new_graph, op, post_ok
from tests.package_fixtures import ICON, files, install_ok, upload, widget, zip_of


async def types_of(client: Client) -> list[str]:
    r = await client.get("/api/catalog/entity-types")
    assert r.status_code == 200, r.text
    return [t["id"] for t in r.json()["types"]]


async def test_ciclo_completo_instalar_usar_y_desinstalar(admin: Client) -> None:
    out = await install_ok(admin)
    assert out["id"] == "acme" and out["version"] == "1.0.0"
    assert out["signed"] is False and out["signer"] is None and out["types"] == 1
    assert "acme.Widget" in await types_of(admin)
    icon = await admin.get("/api/catalog/icons/acme.Widget.svg")
    assert icon.status_code == 200 and icon.content == ICON
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("W-001", type_id="acme.Widget"))
    eid = next(iter(id_map(res["results"][0]).values()))
    r = await admin.delete("/api/admin/packages/acme")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "package_in_use" and r.json()["entities"] == 1
    assert "acme.Widget" in await types_of(admin)
    await post_ok(admin, gid, res["version"], op("delete", {"entity_ids": [eid]}))
    r = await admin.delete("/api/admin/packages/acme")
    assert r.status_code == 200, r.text
    assert r.json()["types"] == ["acme.Widget"]
    assert "acme.Widget" not in await types_of(admin)
    assert (await admin.get("/api/catalog/icons/acme.Widget.svg")).status_code == 404
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert [p["id"] for p in listed if p["source"] != "builtin"] == []  # solo los de plugins/


async def test_lista_con_nucleo_e_instalados(admin: Client) -> None:
    await install_ok(admin)
    body = (await admin.get("/api/admin/packages")).json()
    by_id = {p["id"]: p for p in body["packages"]}
    assert by_id["core"]["source"] == "builtin" and by_id["core"]["types"] > 40
    acme = by_id["acme"]
    assert acme["source"] == "upload" and len(acme["sha256"]) == 64
    assert acme["type_ids"] == ["acme.Widget"] and acme["servers"] == []
    assert body["trusted_keys"] == 0 and isinstance(body["generation"], int)


async def test_tipo_nuevo_no_valida_valor_fuera_del_catalogo(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await admin.post(
        f"/api/graphs/{gid}/ops",
        json={"base_version": 0, "ops": [add("W-1", type_id="acme.Widget")]},
    )
    assert r.status_code == 422  # sin instalar, el tipo no existe


async def test_terminos_sin_aceptar_422_y_aceptados_201(
    admin: Client, audit_log: AuditReader
) -> None:
    data = zip_of(disclaimer="Uso solo con autorización del titular.")
    r = await upload(admin, data)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["detail"] == "terms_not_accepted"
    assert body["terms"]["disclaimer"].startswith("Uso solo")
    out = await install_ok(admin, data, accept_terms=True)
    assert out["terms_accepted"] is True
    rows = await audit_log(action="package.installed")
    assert rows[0]["details"]["terms_accepted"] is True
    assert len(rows[0]["details"]["terms_sha256"]) == 64


async def test_terminos_de_las_fuentes_tambien_se_aceptan(admin: Client) -> None:
    source = {
        "id": "acmeapi",
        "auth": "none",
        "docs_url": "https://acme.example/docs",
        "license": "Uso no comercial",
        "test_call": "x",
    }
    r = await upload(admin, zip_of(sources=[source]))
    assert r.status_code == 422 and r.json()["terms"]["sources"][0]["license"] == "Uso no comercial"


async def test_auditoria_sin_secretos(admin: Client, audit_log: AuditReader) -> None:
    data = zip_of()
    out = await install_ok(admin, data)
    rows = await audit_log(action="package.installed")
    details = rows[0]["details"]
    assert details["sha256"] == out["sha256"] and details["signer"] == "sin firma"
    assert details["source"] == "upload" and details["types"] == ["acme.Widget"]
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    gone = await audit_log(action="package.uninstalled")
    assert gone[0]["target"] == "acme" and gone[0]["details"]["sha256"] == out["sha256"]


async def test_rechazo_queda_auditado(admin: Client, audit_log: AuditReader) -> None:
    r = await upload(admin, pack({**files(), "transforms/x.py": b"import os"}))
    assert r.status_code == 422 and r.json()["detail"] == "package_file_forbidden"
    rows = await audit_log(action="package.install_rejected")
    assert rows[0]["details"]["code"] == "package_file_forbidden"
    assert len(rows[0]["details"]["sha256"]) == 64


async def test_id_del_nucleo_o_reservado(admin: Client) -> None:
    for pkg in ("core", "rastro", "remote"):
        r = await upload(admin, zip_of(pkg))
        assert r.status_code == 409, (pkg, r.text)
        assert r.json()["detail"] == "package_id_reserved"


async def test_id_ya_instalado(admin: Client) -> None:
    await install_ok(admin)
    r = await upload(admin, zip_of(version="2.0.0"))
    assert r.status_code == 409 and r.json()["detail"] == "package_exists"


async def test_tipos_fuera_de_su_espacio_de_nombres(admin: Client) -> None:
    for tid in ("rastro.Widget", "otro.Widget", "acmex.Widget"):
        bad = widget("acme", id=tid)
        r = await upload(admin, zip_of(types=[bad]))
        assert r.status_code == 422, (tid, r.text)
        assert r.json()["detail"] == "type_namespace"


async def test_tipo_que_no_valida_contra_el_catalogo(admin: Client) -> None:
    cases: list[dict[str, Any]] = [
        widget(base="rastro.NoExiste"),
        widget(icon="icons/falta.svg"),
        widget(regex_detect="^W-\\d+$", detect_priority=30, sample_value="W-1"),
        widget(category="inventada"),
    ]
    for bad in cases:
        r = await upload(admin, zip_of(types=[bad]))
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["detail"] == "package_invalid", r.text
    assert "acme.Widget" not in await types_of(admin)


async def test_hereda_de_un_tipo_del_nucleo(admin: Client) -> None:
    sub = widget(name="Dominio", base="rastro.Domain", value_property="fqdn")
    sub["properties"] = []
    sub["display_property"] = "fqdn"
    sub["sample_value"] = "acme.example"
    await install_ok(admin, zip_of(types=[sub]))
    assert "acme.Dominio" in await types_of(admin)


async def test_solo_admin_y_con_csrf(admin: Client, make_user: MakeClient) -> None:
    analyst = await make_user("ana", "analyst")
    assert (await upload(analyst, zip_of())).status_code == 403
    assert (await analyst.get("/api/admin/packages")).status_code == 403
    assert (await analyst.delete("/api/admin/packages/acme")).status_code == 403
    await analyst.aclose()
    sin_csrf = new_client()
    sin_csrf.headers.pop("X-Rastro-CSRF")
    sin_csrf.cookies = admin.cookies
    r = await sin_csrf.post("/api/admin/packages", files={"file": ("a.zip", zip_of())})
    assert r.status_code == 403
    await sin_csrf.aclose()


async def test_desinstalar_desconocido_nucleo_e_id_raro(admin: Client) -> None:
    assert (await admin.delete("/api/admin/packages/nada")).status_code == 404
    r = await admin.delete("/api/admin/packages/core")
    assert r.status_code == 409 and r.json()["detail"] == "package_builtin"
    assert (await admin.delete("/api/admin/packages/Mal%00")).status_code == 422


async def test_formulario_mal_formado(admin: Client) -> None:
    r = await admin.post("/api/admin/packages", data={"accept_terms": "true"})
    assert r.status_code == 422 and r.json()["detail"] == "file_required"
    r = await upload(admin, zip_of(), accept_terms="quizas")
    assert r.status_code == 422 and r.json()["detail"] == "accept_terms_invalid"
    r = await admin.post(
        "/api/admin/packages",
        content=b"--x\r\nbasura",
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 422
    r = await admin.post(
        "/api/admin/packages",
        files=[("file", ("a.zip", b"1")), ("file", ("b.zip", b"2")), ("sig", ("c", b"3"))],
    )
    assert r.status_code == 422
