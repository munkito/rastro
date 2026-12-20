"""Instalar desde una URL: descarga por el cliente con protección SSRF (F6 · E5)."""

import httpx
import pytest
import respx

from rastro_api.routers import admin_packages
from rastro_api.settings import get_settings
from tests.conftest import AuditReader, Client
from tests.package_fixtures import Signer, trust, zip_of

URL = "https://paquetes.example/acme-1.0.0.zip"


@pytest.fixture
def no_egress(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin redes internas permitidas (el entorno de pruebas permite 127.0.0.1)."""
    monkeypatch.setattr(admin_packages, "egress_allow", lambda: ())


async def from_url(client: Client, **body: object) -> httpx.Response:
    return await client.post("/api/admin/packages/from-url", json=body)


async def test_instala_desde_url(admin: Client, audit_log: AuditReader) -> None:
    with respx.mock() as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=zip_of()))
        r = await from_url(admin, url=URL, allow_unsigned=True)
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "url" and r.json()["url"] == URL
    rows = await audit_log(action="package.installed")
    assert rows[0]["details"]["url"] == URL


async def test_url_con_firma(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    signer = Signer()
    trust(monkeypatch, signer)
    data = zip_of()
    with respx.mock() as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=data))
        mock.get(URL + ".sig").mock(return_value=httpx.Response(200, content=signer.sign(data)))
        r = await from_url(admin, url=URL, sig_url=URL + ".sig")
    assert r.status_code == 201, r.text
    assert r.json()["signer"] == signer.fingerprint


async def test_ssrf_en_la_url_de_la_firma(admin: Client, no_egress: None) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=zip_of()))
        r = await from_url(admin, url=URL, sig_url="http://169.254.169.254/x.sig")
    assert r.status_code == 422 and r.json()["detail"] == "url_blocked"


async def test_url_con_firma_que_no_es_suya(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    signer = Signer()
    trust(monkeypatch, signer)
    with respx.mock() as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=zip_of()))
        mock.get(URL + ".sig").mock(return_value=httpx.Response(200, content=signer.sign(b"otro")))
        r = await from_url(admin, url=URL, sig_url=URL + ".sig", allow_unsigned=True)
    assert r.status_code == 422 and r.json()["detail"] == "signature_invalid"


async def test_la_consulta_de_la_url_no_se_guarda_ni_se_audita(
    admin: Client, audit_log: AuditReader
) -> None:
    secret_url = URL + "?token=SECRETO-DE-DESCARGA-123"
    with respx.mock() as mock:
        mock.get(secret_url).mock(return_value=httpx.Response(200, content=zip_of()))
        r = await from_url(admin, url=secret_url, allow_unsigned=True)
    assert r.status_code == 201, r.text
    assert "SECRETO" not in r.text
    rows = await audit_log()
    assert all("SECRETO" not in str(row) for row in rows)
    listed = (await admin.get("/api/admin/packages")).text
    assert "SECRETO" not in listed


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/acme.zip",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/acme.zip",
        "http://10.0.0.5/acme.zip",
        "http://0x7f000001/acme.zip",
    ],
)
async def test_ssrf_red_interna_bloqueada(admin: Client, no_egress: None, url: str) -> None:
    r = await from_url(admin, url=url, allow_unsigned=True)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "url_blocked"


async def test_ssrf_por_redireccion(admin: Client, no_egress: None) -> None:
    with respx.mock() as mock:
        mock.get(URL).mock(
            return_value=httpx.Response(302, headers={"Location": "http://127.0.0.1/x.zip"})
        )
        r = await from_url(admin, url=URL, allow_unsigned=True)
    assert r.status_code == 422 and r.json()["detail"] == "url_blocked"


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://x.example/a.zip", "https://user:pw@x.example/a.zip", "nada"],
)
async def test_url_no_valida(admin: Client, url: str) -> None:
    r = await from_url(admin, url=url, allow_unsigned=True)
    assert r.status_code == 422, r.text


async def test_descarga_demasiado_grande(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "package_max_bytes", 1024)
    with respx.mock() as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=b"x" * 5000))
        r = await from_url(admin, url=URL, allow_unsigned=True)
    assert r.status_code == 413 and r.json()["detail"] == "package_too_large"


async def test_servidor_responde_error(admin: Client, audit_log: AuditReader) -> None:
    with respx.mock() as mock:
        mock.get(URL).mock(return_value=httpx.Response(404))
        r = await from_url(admin, url=URL, allow_unsigned=True)
    assert r.status_code == 422 and r.json()["detail"] == "download_failed"
    rows = await audit_log(action="package.install_rejected")
    assert rows[0]["details"]["code"] == "download_failed"


async def test_cuerpo_con_campos_de_mas(admin: Client) -> None:
    r = await from_url(admin, url=URL, token="x")
    assert r.status_code == 422
