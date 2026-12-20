"""Adversariales F6 · E5: instalar por URL, desinstalar, recarga en caliente, servidores, auditoría."""
# ruff: noqa: E501, RUF012, RUF015

import asyncio
import http.server
import json
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx

from rastro_api.settings import get_settings
from tests.conftest import AuditReader, Client
from tests.f6_e5_adv_support import (
    MIB,
    catalog_types,
    detail,
    ids,
    listing,
    new_key,
    pkg_zip,
    post_zip,
    sig_b64,
)
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok

pytestmark = pytest.mark.filterwarnings("ignore")

HOST = "https://paquetes.example"
URL = f"{HOST}/acme.zip"
FROM = "/api/admin/packages/from-url"


async def from_url(admin: Client, url: Any = URL, **extra: Any) -> httpx.Response:
    return await admin.post(FROM, json={"url": url, "allow_unsigned": True, **extra})


def zip_resp(data: bytes, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=data, headers={"content-type": "application/zip"})


# ---------- URL ----------


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/a.zip", "http://127.1/a.zip", "http://10.0.0.5/a.zip", "http://192.168.1.1/a.zip",
     "http://172.16.0.1/a.zip", "http://169.254.169.254/latest/meta-data", "http://[::1]/a.zip",
     "http://0.0.0.0/a.zip", "http://localhost/a.zip", "http://2130706433/a.zip",
     "http://0x7f000001/a.zip", "http://[::ffff:127.0.0.1]/a.zip", "http://[fd00::1]/a.zip",
     "http://localhost.:80/a.zip", "http://127.0.0.1:1/a.zip"],
)  # fmt: skip
async def test_url_a_red_interna_bloqueada(
    admin: Client, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin respx: el cliente con protección SSRF es el que debe cortar, antes de conectar."""
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "")
    r = await from_url(admin, url)
    assert r.status_code == 422, (url, r.status_code, r.text[:200])
    assert detail(r) in ("url_blocked", "url_invalid"), (url, r.text[:200])
    assert "acme" not in ids(await listing(admin))


class Serve(http.server.BaseHTTPRequestHandler):
    hits: list[str] = []
    zip_bytes = b""

    def do_GET(self) -> None:
        Serve.hits.append(self.path)
        if self.path.startswith("/redir"):
            self.send_response(302)
            self.send_header("location", "http://169.254.169.254/latest/x.zip")
            self.end_headers()
            return
        body = Serve.zip_bytes
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a: Any) -> None:
        pass


@pytest.fixture
def local_server() -> Iterator[str]:
    Serve.hits = []
    Serve.zip_bytes = pkg_zip()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Serve)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


async def test_red_interna_solo_si_esta_en_egress_allow(
    admin: Client, local_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "")
    r = await from_url(admin, f"{local_server}/a.zip")
    assert r.status_code == 422 and detail(r) == "url_blocked", r.text[:200]
    assert Serve.hits == [], "sin permiso no puede ni llegar la petición"
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "127.0.0.1/32")
    r = await from_url(admin, f"{local_server}/a.zip?k=SECRETO789")
    assert r.status_code == 201, r.text[:300]
    assert "SECRETO789" not in r.text and Serve.hits == ["/a.zip?k=SECRETO789"]


async def test_redireccion_permitida_a_red_interna_no_permitida(
    admin: Client, local_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "127.0.0.1/32")
    r = await from_url(admin, f"{local_server}/redir")
    assert r.status_code == 422 and detail(r) in ("url_blocked", "download_failed"), r.text[:200]
    assert "acme" not in ids(await listing(admin))


async def test_sig_url_interna_no_instala_nada(
    admin: Client, local_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "127.0.0.1/32")
    _, pub = new_key()
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", pub)
    r = await from_url(admin, f"{local_server}/a.zip", sig_url="http://169.254.169.254/a.sig")
    assert r.status_code == 422 and detail(r) in ("url_blocked", "url_invalid"), r.text[:200]
    assert "acme" not in ids(await listing(admin))


@pytest.mark.parametrize(
    ("url", "codes"),
    [("ftp://paquetes.example/a.zip", ("url_scheme", "url_invalid")),
     ("file:///etc/passwd", ("url_scheme", "url_invalid")),
     ("gopher://paquetes.example/", ("url_scheme", "url_invalid")),
     ("javascript:alert(1)", ("url_scheme", "url_invalid")),
     ("//paquetes.example/a.zip", ("url_scheme", "url_invalid")),
     ("paquetes.example/a.zip", ("url_scheme", "url_invalid")),
     ("https://", ("url_invalid", "url_scheme")),
     ("https://user:clave@paquetes.example/a.zip", ("url_userinfo",)),
     ("https://paquetes.example@127.0.0.1/a.zip", ("url_userinfo",)),
     ],
)  # fmt: skip
async def test_url_malformada(admin: Client, url: str, codes: tuple[str, ...]) -> None:
    r = await from_url(admin, url)
    assert r.status_code == 422 and detail(r) in codes, (url, r.status_code, r.text[:200])
    assert "clave" not in r.text


async def test_cuerpo_de_from_url_invalido(admin: Client) -> None:
    for body in ({}, {"url": 5}, {"url": None}, {"url": ["https://a.example/x.zip"]},
                 {"url": URL, "sig_url": 7}, {"url": "https://a.example/" + "a" * 100_000}):  # fmt: skip
        r = await admin.post(FROM, json=body)
        assert 400 <= r.status_code < 500, (str(body)[:60], r.status_code)
    r = await admin.post(FROM, content=b"no json", headers={"content-type": "application/json"})
    assert 400 <= r.status_code < 500


async def test_url_publica_instala_y_guarda_sin_consulta(
    admin: Client, audit_log: AuditReader
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{HOST}/acme.zip").mock(return_value=zip_resp(pkg_zip()))
        r = await from_url(admin, URL + "?token=SECRETO123&x=1#frag")
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "url" and r.json()["url"] == URL
    assert "SECRETO123" not in json.dumps(await listing(admin))
    ev = json.dumps(await audit_log())
    assert "SECRETO123" not in ev and "frag" not in ev.replace("fragment", "")
    inst = [e for e in await audit_log() if e["action"] == "package.installed"][0]["details"]
    assert inst["url"] == URL and inst["source"] == "url"


async def test_rechazo_por_url_tambien_va_sin_consulta(
    admin: Client, audit_log: AuditReader
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{HOST}/mal.zip").mock(return_value=zip_resp(b"no es zip"))
        r = await from_url(admin, f"{HOST}/mal.zip?k=SECRETO456")
    assert r.status_code == 422 and "SECRETO456" not in r.text
    assert "SECRETO456" not in json.dumps(await audit_log())


async def test_bucle_de_redirecciones_y_errores_de_red(admin: Client) -> None:
    for name, behaviour in {
        "bucle": httpx.Response(302, headers={"location": URL}),
        "500": httpx.Response(500),
        "404": httpx.Response(404, content=b"no"),
        "204": httpx.Response(204),
        "timeout": httpx.ReadTimeout("lento"),
        "conexion": httpx.ConnectError("caído"),
    }.items():
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(URL)
            if isinstance(behaviour, Exception):
                route.mock(side_effect=behaviour)
            else:
                route.mock(return_value=behaviour)
            r = await from_url(admin)
        assert r.status_code == 422 and detail(r) == "download_failed", (
            name,
            r.status_code,
            r.text[:200],
        )
        assert "acme" not in ids(await listing(admin))


async def test_descarga_que_no_es_zip_y_descarga_gigante(admin: Client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=zip_resp(b"<html>hola</html>"))
        r = await from_url(admin)
        assert r.status_code == 422 and detail(r) == "zip_invalid", r.text[:200]
        mock.get(URL).mock(return_value=zip_resp(b"\x00" * (5 * MIB + 1)))
        r = await from_url(admin)
        assert r.status_code == 413 and detail(r) == "package_too_large", r.text[:200]


async def test_sig_url_rota_o_enorme_no_instala_nada(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, pub = new_key()
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", pub)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=zip_resp(pkg_zip()))
        mock.get(f"{URL}.sig").mock(return_value=httpx.Response(404))
        r = await from_url(admin, sig_url=f"{URL}.sig")
        assert r.status_code == 422 and detail(r) == "download_failed", r.text[:200]
        mock.get(f"{URL}.sig").mock(return_value=httpx.Response(200, content=b"x" * (2 * MIB)))
        r = await from_url(admin, sig_url=f"{URL}.sig")
        assert r.status_code in (413, 422), r.text[:200]
    assert "acme" not in ids(await listing(admin))


async def test_sig_url_valida_firma_el_paquete(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, pub = new_key()
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", pub)
    z = pkg_zip()
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=zip_resp(z))
        mock.get(f"{URL}.sig").mock(return_value=httpx.Response(200, content=sig_b64(key, z)))
        r = await admin.post(
            FROM, json={"url": URL, "sig_url": f"{URL}.sig", "allow_unsigned": False}
        )
        assert r.status_code == 201 and r.json()["signed"] is True, r.text[:200]


# ---------- desinstalar y recarga ----------


async def test_recarga_en_caliente_al_instalar_y_desinstalar(admin: Client) -> None:
    gen0 = (await listing(admin))["generation"]
    assert "acme.Widget" not in await catalog_types(admin)
    assert (await post_zip(admin, pkg_zip())).status_code == 201
    assert "acme.Widget" in await catalog_types(admin)
    assert (await admin.get("/api/catalog/icons/acme.Widget.svg")).status_code == 200
    gen1 = (await listing(admin))["generation"]
    assert gen1 > gen0
    r = await admin.delete("/api/admin/packages/acme")
    assert (
        r.status_code == 200 and r.json()["id"] == "acme" and r.json()["types"] == ["acme.Widget"]
    )
    assert "acme.Widget" not in await catalog_types(admin)
    assert (await admin.get("/api/catalog/icons/acme.Widget.svg")).status_code == 404
    assert (await listing(admin))["generation"] > gen1


async def test_rechazo_no_cambia_la_generacion(admin: Client) -> None:
    gen = (await listing(admin))["generation"]
    await post_zip(admin, b"basura")
    await post_zip(admin, pkg_zip("core"))
    assert (await listing(admin))["generation"] == gen


async def test_desinstalar_con_entidades_409_con_numero_y_luego_ok(admin: Client) -> None:
    assert (await post_zip(admin, pkg_zip())).status_code == 201
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("uno", "dos", type_id="acme.Widget"))
    r = await admin.delete("/api/admin/packages/acme")
    assert (
        r.status_code == 409
        and r.json()["detail"] == "package_in_use"
        and r.json()["entities"] == 2
    )
    assert "acme" in ids(await listing(admin)) and "acme.Widget" in await catalog_types(admin)
    ids_ = list(id_map(res["results"][0]).values())
    assert len(ids_) == 2
    await post_ok(admin, gid, res["version"], op("delete", {"entity_ids": ids_}))
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    assert "acme" not in ids(await listing(admin))


async def test_entidad_de_tipo_desinstalado_no_se_puede_crear(admin: Client) -> None:
    assert (await post_zip(admin, pkg_zip())).status_code == 201
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 0, add("x", type_id="acme.Widget"))
    assert 400 <= r.status_code < 500, r.text[:200]


async def test_desinstalar_casos_borde(admin: Client) -> None:
    r = await admin.delete("/api/admin/packages/core")
    assert r.status_code == 409 and r.json()["detail"] == "package_builtin"
    assert "core" in ids(await listing(admin)) and "rastro.Domain" in await catalog_types(admin)
    assert (await admin.delete("/api/admin/packages/noexiste")).status_code == 404
    for bad in ("Bad Id", "A", "a.b", "a" * 40, "1x"):
        assert (await admin.delete(f"/api/admin/packages/{bad}")).status_code in (404, 422), bad
    for bad in ("..", "%2e%2e", "a%2fb", "%00"):
        r = await admin.delete(f"/api/admin/packages/{bad}")
        assert 400 <= r.status_code < 500, (bad, r.status_code)
    assert (await post_zip(admin, pkg_zip())).status_code == 201
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 404


async def test_instalaciones_concurrentes_del_mismo_id_gana_una(admin: Client) -> None:
    data = pkg_zip("carrera")
    rs = await asyncio.gather(*[post_zip(admin, data) for _ in range(6)])
    codes = sorted(r.status_code for r in rs)
    assert codes.count(201) == 1, codes
    assert all(
        r.status_code == 409 and detail(r) == "package_exists" for r in rs if r.status_code != 201
    )
    assert [p["id"] for p in (await listing(admin))["packages"]].count("carrera") == 1


async def test_instalaciones_concurrentes_de_ids_distintos_ganan_todas(admin: Client) -> None:
    rs = await asyncio.gather(*[post_zip(admin, pkg_zip(f"par{i}")) for i in range(5)])
    assert [r.status_code for r in rs] == [201] * 5, [r.text[:100] for r in rs]
    assert {f"par{i}" for i in range(5)} <= ids(await listing(admin))
    types = await catalog_types(admin)
    assert all(f"par{i}.Widget" in types for i in range(5))


async def test_desinstalar_contra_crear_entidades_no_deja_huerfanas(admin: Client) -> None:
    for n in range(3):
        pid = f"rc{n}"
        assert (await post_zip(admin, pkg_zip(pid))).status_code == 201
        _, gid = await new_graph(admin)
        d, a = await asyncio.gather(
            admin.delete(f"/api/admin/packages/{pid}"),
            post(admin, gid, 0, add("w", type_id=f"{pid}.Widget")),
        )
        assert d.status_code in (200, 409) and a.status_code < 500, (d.text[:100], a.text[:100])
        state = (await admin.get(f"/api/graphs/{gid}/state")).json()
        mine = [e for e in state["entities"] if e["type_id"] == f"{pid}.Widget"]
        if d.status_code == 200:
            assert not mine, "se desinstaló el paquete y quedó una entidad de su tipo"
        else:
            assert d.json()["detail"] == "package_in_use" and len(mine) == d.json()["entities"] == 1
