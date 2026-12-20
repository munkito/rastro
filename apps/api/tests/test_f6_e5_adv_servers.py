"""Adversariales F6 · E5: servidores remotos declarados por el paquete y auditoría. Caja negra."""
# ruff: noqa: E501

import json
from typing import Any

import pytest

from tests.conftest import AuditReader, Client
from tests.f6_e5_adv_support import detail, ids, listing, manifest, pkg_zip, post_zip

pytestmark = pytest.mark.filterwarnings("ignore")

# ---------- servidores remotos del paquete ----------

RX = {"name": "acme_remoto", "kind": "rastro", "url": "https://remoto.acme.example"}
TRX = {"name": "acme_trx", "kind": "trx", "url": "https://trx.acme.example",
       "transforms": [{"id": "widget_a_frase", "trx_name": "WidgetToPhrase", "input": ["acme.Widget"],
                       "outputs": ["rastro.Phrase"], "active": False, "personal_data": False}]}  # fmt: skip


def srv_pkg(*servers: dict[str, Any], pkg: str = "acme") -> bytes:
    return pkg_zip(pkg, man=manifest(pkg, remote_servers=list(servers)))


async def test_servidores_validos_sin_token_y_se_van_al_desinstalar(admin: Client) -> None:
    r = await post_zip(admin, srv_pkg(RX, TRX))
    assert r.status_code == 201, r.text[:300]
    got = {s["name"]: s for s in r.json()["servers"]}
    assert set(got) == {"acme_remoto", "acme_trx"} and all(
        s["has_token"] is False for s in got.values()
    )
    assert got["acme_trx"]["transforms"] == 1
    lst = (await admin.get("/api/admin/remote-servers")).json()
    assert {s["name"]: s.get("package") for s in lst} == {"acme_remoto": "acme", "acme_trx": "acme"}
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    assert (await admin.get("/api/admin/remote-servers")).json() == []


@pytest.mark.parametrize(
    ("server", "codes"),
    [
        ({**RX, "name": "otro_remoto"}, ("server_namespace",)),
        ({**RX, "name": "acme"}, ("server_namespace",)),
        ({**RX, "name": "acmex_remoto"}, ("server_namespace",)),
        ({**RX, "name": "ACME_remoto"}, ("server_namespace", "package_manifest")),
        ({**RX, "url": "ftp://remoto.acme.example"}, ("server_url", "package_manifest")),
        ({**RX, "url": "https://u:p@remoto.acme.example"}, ("server_url", "package_manifest")),
        ({**RX, "url": "https://remoto.acme.example/x?t=1"}, ("server_url", "package_manifest")),
        ({**RX, "kind": "otro"}, ("package_manifest", "server_invalid")),
        ({**RX, "transforms": TRX["transforms"]}, ("server_transforms", "package_manifest")),
        ({**TRX, "transforms": None}, ("server_transforms", "package_manifest")),
        ({k: v for k, v in TRX.items() if k != "transforms"}, ("server_transforms", "package_manifest")),
        ({**TRX, "transforms": [{"id": "x"}]}, ("server_transforms", "package_manifest")),
    ],
)  # fmt: skip
async def test_servidores_mal_declarados(
    admin: Client, server: dict[str, Any], codes: tuple[str, ...]
) -> None:
    r = await post_zip(admin, srv_pkg(server))
    assert r.status_code == 422 and detail(r) in codes, (server, r.status_code, r.text[:300])
    assert "acme" not in ids(await listing(admin))
    assert (await admin.get("/api/admin/remote-servers")).json() == []


async def test_servidor_con_token_se_rechaza_y_no_se_repite_el_valor(
    admin: Client, audit_log: AuditReader
) -> None:
    secret = "TOKEN-DEL-PAQUETE-0123456789abcdef"
    for key in ("token", "api_key", "authorization"):
        r = await post_zip(admin, srv_pkg({**RX, key: secret}))
        assert r.status_code == 422, (key, r.status_code, r.text[:200])
        assert secret not in r.text
    assert secret not in json.dumps(await audit_log())
    assert (await admin.get("/api/admin/remote-servers")).json() == []


async def test_servidores_duplicados_y_nombre_ocupado(admin: Client) -> None:
    r = await post_zip(admin, srv_pkg(RX, RX))
    assert r.status_code == 422 and detail(r) in ("server_duplicate", "package_manifest")
    mk = await admin.post(
        "/api/admin/remote-servers",
        json={
            "name": "acme_remoto",
            "kind": "rastro",
            "url": "https://x.example",
            "token": "t" * 20,
        },
    )
    assert mk.status_code == 201
    r = await post_zip(admin, srv_pkg(RX))
    assert r.status_code == 409 and detail(r) == "server_name_taken", r.text[:200]
    assert "acme" not in ids(await listing(admin))
    assert len((await admin.get("/api/admin/remote-servers")).json()) == 1
    assert (await admin.delete(f"/api/admin/remote-servers/{mk.json()['id']}")).status_code == 204
    assert (await post_zip(admin, srv_pkg(RX))).status_code == 201


async def test_servidor_trx_con_transforms_de_otro_tipo_inexistente(admin: Client) -> None:
    bad = {**TRX, "transforms": [{**TRX["transforms"][0], "input": ["noexiste.Tipo"]}]}
    r = await post_zip(admin, srv_pkg(bad))
    assert r.status_code == 422 and detail(r) in ("server_transforms", "package_invalid"), r.text[
        :300
    ]


# ---------- auditoría ----------


async def test_auditoria_completa_sin_secretos(admin: Client, audit_log: AuditReader) -> None:
    assert (await post_zip(admin, pkg_zip("audi"))).status_code == 201
    await post_zip(admin, pkg_zip("audi"))
    await post_zip(admin, b"PK\x03\x04basura")
    assert (await admin.delete("/api/admin/packages/audi")).status_code == 200
    ev = await audit_log()
    acts = [e["action"] for e in ev]
    assert {"package.installed", "package.install_rejected", "package.uninstalled"} <= set(acts)
    rej = [e["details"] for e in ev if e["action"] == "package.install_rejected"]
    assert {d["code"] for d in rej} >= {"package_exists"} and all(
        len(str(d["sha256"])) == 64 for d in rej if d.get("sha256")
    )
