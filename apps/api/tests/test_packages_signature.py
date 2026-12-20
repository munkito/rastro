"""Firma de paquetes: válida, inválida y ausente, con y sin «Instalar sin firma» (F6 · E5)."""

import base64

import pytest

from tests.conftest import AuditReader, Client
from tests.package_fixtures import Signer, install_ok, trust, upload, zip_of


async def test_firma_valida_sin_marcar_sin_firma(
    admin: Client, monkeypatch: pytest.MonkeyPatch, audit_log: AuditReader
) -> None:
    signer = Signer()
    trust(monkeypatch, signer)
    data = zip_of()
    out = await install_ok(admin, data, sig=signer.sign(data), allow_unsigned=False)
    assert out["signed"] is True and out["signer"] == signer.fingerprint
    rows = await audit_log(action="package.installed")
    assert rows[0]["details"]["signer"] == signer.fingerprint
    assert (await admin.get("/api/admin/packages")).json()["trusted_keys"] == 1


async def test_firma_en_bruto(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    signer = Signer()
    trust(monkeypatch, signer)
    data = zip_of()
    out = await install_ok(admin, data, sig=signer.raw(data), allow_unsigned=False)
    assert out["signer"] == signer.fingerprint


async def test_sin_firma_y_sin_marcar_se_rechaza(admin: Client) -> None:
    r = await upload(admin, zip_of(), allow_unsigned=False)
    assert r.status_code == 422 and r.json()["detail"] == "signature_required"


async def test_sin_firma_marcando_sin_firma_se_instala(admin: Client) -> None:
    out = await install_ok(admin, zip_of(), allow_unsigned=True)
    assert out["signed"] is False


@pytest.mark.parametrize("allow_unsigned", [False, True])
async def test_firma_de_clave_no_confiable_siempre_se_rechaza(
    admin: Client, monkeypatch: pytest.MonkeyPatch, allow_unsigned: bool
) -> None:
    trusted, other = Signer(), Signer()
    trust(monkeypatch, trusted)
    data = zip_of()
    r = await upload(admin, data, sig=other.sign(data), allow_unsigned=allow_unsigned)
    assert r.status_code == 422 and r.json()["detail"] == "signature_invalid"


@pytest.mark.parametrize("allow_unsigned", [False, True])
async def test_firma_de_otro_zip_se_rechaza(
    admin: Client, monkeypatch: pytest.MonkeyPatch, allow_unsigned: bool
) -> None:
    signer = Signer()
    trust(monkeypatch, signer)
    sig = signer.sign(zip_of())
    tampered = zip_of(version="1.0.1")
    r = await upload(admin, tampered, sig=sig, allow_unsigned=allow_unsigned)
    assert r.status_code == 422 and r.json()["detail"] == "signature_invalid"


@pytest.mark.parametrize("sig", [b"basura", b"A" * 2000, base64.b64encode(b"x" * 63)])
async def test_firma_mal_formada(
    admin: Client, monkeypatch: pytest.MonkeyPatch, sig: bytes
) -> None:
    trust(monkeypatch, Signer())
    r = await upload(admin, zip_of(), sig=sig, allow_unsigned=True)
    assert r.status_code in (413, 422)
    assert r.json()["detail"] in ("signature_invalid", "signature_too_large")


async def test_firma_sin_claves_de_confianza(admin: Client) -> None:
    signer = Signer()
    data = zip_of()
    r = await upload(admin, data, sig=signer.sign(data), allow_unsigned=True)
    assert r.status_code == 422 and r.json()["detail"] == "signature_invalid"
    assert "RASTRO_PACKAGE_TRUSTED_KEYS" in r.json()["info"]


async def test_clave_de_confianza_mal_escrita_se_ignora(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = Signer()
    trust(monkeypatch, signer, extra="no-es-una-clave")
    data = zip_of()
    out = await install_ok(admin, data, sig=signer.sign(data), allow_unsigned=False)
    assert out["signer"] == signer.fingerprint
