"""F6b-2 D2 (F6b2-02), adversarial a ciegas: `accept_terms` al activar un paquete desactivado."""

import hashlib
import re
from typing import Any

import pytest

from tests.conftest import AuditReader, Client, MakeClient

CN = "exposure_cn"


async def pkgs(admin: Client) -> dict[str, dict[str, Any]]:
    r = await admin.get("/api/admin/transforms")
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()["packages"]}


async def put(admin: Client, pid: str, body: dict[str, Any]) -> Any:
    return await admin.put(f"/api/admin/packages/{pid}", json=body)


async def test_sin_accept_terms_no_se_activa(admin: Client, audit_log: AuditReader) -> None:
    before = (await pkgs(admin))[CN]
    assert before["enabled"] is False and before["enabled_by_default"] is False
    for body in ({"enabled": True}, {"enabled": True, "accept_terms": False}):
        r = await put(admin, CN, body)
        assert r.status_code == 422 and r.json()["detail"] == "terms_not_accepted", r.text
        assert "China" in r.text  # lleva el texto, que nombra la jurisdicción
        assert (await pkgs(admin))[CN]["enabled"] is False
    assert await audit_log(action="package.terms_accepted") == []


@pytest.mark.parametrize("bad", ["yes", 2, [], {}, "false"])
async def test_accept_terms_de_tipo_raro(admin: Client, bad: Any) -> None:
    r = await put(admin, CN, {"enabled": True, "accept_terms": bad})
    assert r.status_code == 422, r.text
    assert (await pkgs(admin))[CN]["enabled"] is False


async def test_con_accept_terms_se_activa_y_se_audita_con_el_hash(
    admin: Client, audit_log: AuditReader
) -> None:
    text = (await pkgs(admin))[CN]["disclaimer"]
    assert text and "China" in text
    r = await put(admin, CN, {"enabled": True, "accept_terms": True})
    assert r.status_code == 200, r.text
    assert (await pkgs(admin))[CN]["enabled"] is True
    [e] = await audit_log(action="package.terms_accepted")
    assert e["target"] == CN
    digest = e["details"]["text_sha256"]
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert digest == hashlib.sha256(text.encode()).hexdigest()


async def test_accept_terms_con_enabled_false_no_acepta_nada(
    admin: Client, audit_log: AuditReader
) -> None:
    r = await put(admin, CN, {"enabled": False, "accept_terms": True})
    assert r.status_code == 200, r.text
    assert (await pkgs(admin))[CN]["enabled"] is False
    assert await audit_log(action="package.terms_accepted") == []


async def test_desactivar_no_pide_terminos(admin: Client) -> None:
    await put(admin, CN, {"enabled": True, "accept_terms": True})
    r = await put(admin, CN, {"enabled": False})
    assert r.status_code == 200 and (await pkgs(admin))[CN]["enabled"] is False


async def test_paquete_por_defecto_encendido_no_pide_terminos(
    admin: Client, audit_log: AuditReader
) -> None:
    for body in ({"enabled": True}, {"enabled": True, "accept_terms": True}):
        r = await put(admin, "core", body)
        assert r.status_code == 200, r.text
    assert await audit_log(action="package.terms_accepted") == []  # nada que aceptar


@pytest.mark.parametrize("pid", ["no-existe", "EXPOSURE_CN", "exposure_cn%20", "x" * 300])
async def test_paquete_inexistente(admin: Client, pid: str) -> None:
    r = await put(admin, pid, {"enabled": True, "accept_terms": True})
    assert r.status_code in (404, 422), (pid, r.text)
    assert (await pkgs(admin))[CN]["enabled"] is False


async def test_analista_no_acepta_por_el_admin(
    make_user: MakeClient, admin: Client, audit_log: AuditReader
) -> None:
    for role in ("analyst", "viewer", "auditor"):
        c = await make_user(f"t_{role}", role)
        r = await put(c, CN, {"enabled": True, "accept_terms": True})
        assert r.status_code == 403, r.text
    assert (await pkgs(admin))[CN]["enabled"] is False
    assert await audit_log(action="package.terms_accepted") == []


async def test_anonimo(anon: Client) -> None:
    r = await put(anon, CN, {"enabled": True, "accept_terms": True})
    assert r.status_code == 401


async def test_cada_paquete_restringido_pide_aviso(admin: Client) -> None:
    listing = await pkgs(admin)
    for pid in ("threatintel", "exposure", CN):
        assert listing[pid]["enabled_by_default"] is False and listing[pid]["disclaimer"]
        r = await put(admin, pid, {"enabled": True})
        assert r.status_code == 422 and r.json()["detail"] == "terms_not_accepted", pid


async def test_cuerpo_con_campos_de_mas_o_sin_enabled(admin: Client) -> None:
    for body in ({"accept_terms": True}, {"enabled": None, "accept_terms": True}):
        r = await put(admin, CN, body)
        assert r.status_code in (200, 422), r.text
        assert (await pkgs(admin))[CN]["enabled"] is False
