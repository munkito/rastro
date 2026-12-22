"""Servidores remotos declarados por un paquete: sin token, con su espacio de nombres y fuera al
desinstalar (F6 · E5)."""

from typing import Any

from tests.conftest import Client
from tests.package_fixtures import install_ok, upload, zip_of
from tests.remote_fixtures import create_server

TRX_ITEM: dict[str, Any] = {
    "id": "widget_a_frase",
    "trx_name": "WidgetToPhrase",
    "input": ["acme.Widget"],
    "outputs": ["rastro.Phrase"],
    "active": False,
    "personal_data": False,
}


def trx(name: str = "acme_trx", **over: Any) -> dict[str, Any]:
    return {"name": name, "kind": "trx", "url": "https://trx.acme.example", **over}


def rastro(name: str = "acme_remoto", **over: Any) -> dict[str, Any]:
    return {"name": name, "kind": "rastro", "url": "https://remoto.acme.example", **over}


async def servers(admin: Client) -> dict[str, dict[str, Any]]:
    r = await admin.get("/api/admin/remote-servers")
    assert r.status_code == 200, r.text
    return {s["name"]: s for s in r.json()}


async def test_trx_y_rastro_se_dan_de_alta_sin_token(admin: Client) -> None:
    data = zip_of(remote_servers=[trx(transforms=[TRX_ITEM]), rastro()])
    out = await install_ok(admin, data)
    assert [s["name"] for s in out["servers"]] == ["acme_remoto", "acme_trx"]
    got = await servers(admin)
    assert got["acme_trx"]["has_token"] is False
    assert got["acme_trx"]["transforms"] == ["widget_a_frase"]
    assert got["acme_remoto"]["has_token"] is False and got["acme_remoto"]["manifest"] is None
    listed = (await admin.get("/api/admin/transforms")).json()["transforms"]
    assert "remote.acme_trx.widget_a_frase" in {t["id"] for t in listed}


async def test_el_admin_pone_el_token_despues(admin: Client) -> None:
    await install_ok(admin, zip_of(remote_servers=[rastro()]))
    sid = (await servers(admin))["acme_remoto"]["id"]
    r = await admin.patch(
        f"/api/admin/remote-servers/{sid}", json={"token": "TOKEN-de-prueba-0123456789"}
    )
    assert r.status_code == 200 and r.json()["has_token"] is True
    assert "TOKEN-de-prueba" not in r.text


async def test_desinstalar_borra_sus_servidores(admin: Client) -> None:
    await create_server(admin, "ajeno")
    await install_ok(admin, zip_of(remote_servers=[trx(transforms=[TRX_ITEM]), rastro()]))
    r = await admin.delete("/api/admin/packages/acme")
    assert r.status_code == 200, r.text
    assert r.json()["servers"] == ["acme_remoto", "acme_trx"]
    assert set(await servers(admin)) == {"ajeno"}


async def test_servidor_con_token_en_el_paquete_se_rechaza(admin: Client) -> None:
    r = await upload(admin, zip_of(remote_servers=[rastro(token="SECRETO-0123456789abcdef")]))
    assert r.status_code == 422 and r.json()["detail"] == "package_manifest"
    assert "SECRETO" not in r.text


async def test_nombre_fuera_del_espacio_del_paquete(admin: Client) -> None:
    r = await upload(admin, zip_of(remote_servers=[rastro("otro_servidor")]))
    assert r.status_code == 422 and r.json()["detail"] == "server_namespace"


async def test_nombre_ya_usado(admin: Client) -> None:
    await create_server(admin, "acme_remoto")
    r = await upload(admin, zip_of(remote_servers=[rastro()]))
    assert r.status_code == 409 and r.json()["detail"] == "server_name_taken"
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert [p["id"] for p in listed if p["source"] != "builtin"] == []  # solo los de plugins/


async def test_servidor_repetido_en_el_paquete(admin: Client) -> None:
    r = await upload(admin, zip_of(remote_servers=[rastro(), rastro()]))
    assert r.status_code == 422 and r.json()["detail"] == "server_duplicate"


async def test_url_del_servidor_no_valida(admin: Client) -> None:
    for url in ("ftp://x.example", "https://u:p@x.example", "https://x.example/?a=1"):
        r = await upload(admin, zip_of(remote_servers=[rastro(url=url)]))
        assert r.status_code == 422 and r.json()["detail"] == "server_url", url


async def test_transforms_trx_mal_declarados(admin: Client) -> None:
    bad = {**TRX_ITEM, "input": ["otro.Tipo"]}
    r = await upload(admin, zip_of(remote_servers=[trx(transforms=[bad])]))
    assert r.status_code == 422 and r.json()["detail"] == "server_transforms"
    r = await upload(admin, zip_of(remote_servers=[trx()]))
    assert r.status_code == 422 and r.json()["detail"] == "server_transforms"
    r = await upload(admin, zip_of(remote_servers=[rastro(transforms=[TRX_ITEM])]))
    assert r.status_code == 422 and r.json()["detail"] == "server_transforms"
