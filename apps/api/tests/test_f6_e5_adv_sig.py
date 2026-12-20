"""Adversariales F6 · E5: firma, términos, multipart y permisos (F6-21, F6-22, F6-27). Caja negra."""
# ruff: noqa: E501, RUF015

import base64
import hashlib
import json
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from rastro_api.main import app
from rastro_api.settings import get_settings
from tests.conftest import CSRF, AuditReader, Client, MakeClient
from tests.f6_e5_adv_support import (
    detail,
    ids,
    listing,
    manifest,
    new_key,
    pkg_zip,
    post_zip,
    rejects,
    sig_b64,
    sign,
)

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.fixture
def trusted(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    key, pub = new_key()
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", pub)
    return key


# ---------- firma ----------


async def test_firma_valida_en_base64_y_en_bruto(admin: Client, trusted: Ed25519PrivateKey) -> None:
    z1, z2 = pkg_zip("uno"), pkg_zip("dos")
    r = await post_zip(admin, z1, sig=sig_b64(trusted, z1), allow_unsigned=False)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["signed"] is True and str(body["signer"]).startswith("ed25519:")
    assert len(body["signer"]) == len("ed25519:") + 16
    r = await post_zip(admin, z2, sig=sign(trusted, z2), allow_unsigned=False)
    assert r.status_code == 201, r.text
    assert r.json()["signer"] == body["signer"]


async def test_firma_base64_con_saltos_y_espacios(
    admin: Client, trusted: Ed25519PrivateKey
) -> None:
    z = pkg_zip("nl")
    r = await post_zip(admin, z, sig=sig_b64(trusted, z) + b"\n", allow_unsigned=False)
    assert r.status_code == 201, r.text
    z = pkg_zip("wr")
    b64 = sig_b64(trusted, z)
    wrapped = b64[:40] + b"\n" + b64[40:]
    r = await post_zip(admin, z, sig=wrapped, allow_unsigned=False)
    assert r.status_code in (201, 422), r.text
    if r.status_code == 422:
        assert r.json()["detail"] == "signature_invalid"
    z = pkg_zip("sp")
    r = await post_zip(admin, z, sig=b"  " + sig_b64(trusted, z) + b" \r\n", allow_unsigned=False)
    assert r.status_code in (201, 422) and r.status_code < 500


async def test_firma_de_otro_zip_o_zip_alterado(admin: Client, trusted: Ed25519PrivateKey) -> None:
    a, b = pkg_zip("aa"), pkg_zip("bb")
    for allow in (False, True):
        await rejects(
            admin, b, 422, "signature_invalid", sig=sig_b64(trusted, a), allow_unsigned=allow
        )
    flipped = bytearray(a)
    flipped[len(flipped) // 2] ^= 1
    await rejects(admin, bytes(flipped), 422, "signature_invalid", sig=sig_b64(trusted, a))
    await rejects(admin, a + b"\x00", 422, "signature_invalid", sig=sig_b64(trusted, a))


async def test_firma_de_clave_ajena_o_sin_claves_de_confianza(
    admin: Client, trusted: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    z = pkg_zip("aj")
    other, _ = new_key()
    for allow in (False, True):
        await rejects(
            admin, z, 422, "signature_invalid", sig=sig_b64(other, z), allow_unsigned=allow
        )
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", "")
    await rejects(admin, z, 422, "signature_invalid", sig=sig_b64(trusted, z), allow_unsigned=True)
    assert (await listing(admin))["trusted_keys"] == 0


async def test_firma_firmando_los_bytes_y_no_el_hash_no_vale(
    admin: Client, trusted: Ed25519PrivateKey
) -> None:
    z = pkg_zip("raw")
    bad = [
        trusted.sign(z),
        trusted.sign(hashlib.sha256(z).hexdigest().encode()),
        trusted.sign(hashlib.sha512(z).digest()),
    ]
    for s in bad:
        await rejects(admin, z, 422, "signature_invalid", sig=base64.b64encode(s))


@pytest.mark.parametrize("n", [0, 1, 32, 63, 65, 66, 128])
async def test_firma_de_longitud_rara(admin: Client, trusted: Ed25519PrivateKey, n: int) -> None:
    z = pkg_zip("lon")
    s = (sign(trusted, z) * 3)[:n]
    for blob in (s, base64.b64encode(s)):
        for allow in (False, True):
            r = await post_zip(admin, z, sig=blob, allow_unsigned=allow)
            if (
                n == 0 and r.status_code == 201
            ):  # fichero vacío: ambiguo en los docs; nunca «firmado»
                assert r.json()["signed"] is False and allow
                await admin.delete("/api/admin/packages/lon")
                continue
            assert r.status_code == 422, (n, allow, r.text[:200])
            assert r.json()["detail"] in ("signature_invalid", "signature_required")
    assert "lon" not in ids(await listing(admin))


@pytest.mark.parametrize(
    "blob", [b"!!!no-es-base64!!!", b"\xff" * 64, b"=" * 88, b"A" * 87, "ñ".encode() * 40]
)
async def test_firma_basura(admin: Client, trusted: Ed25519PrivateKey, blob: bytes) -> None:
    await rejects(admin, pkg_zip("bas"), 422, "signature_invalid", sig=blob, allow_unsigned=True)


async def test_firma_mala_se_mira_antes_que_el_zip(
    admin: Client, trusted: Ed25519PrivateKey
) -> None:
    body = await rejects(admin, b"esto no es un zip", 422, sig=b"x" * 64, allow_unsigned=True)
    assert body["detail"] == "signature_invalid"


async def test_firma_enorme(admin: Client, trusted: Ed25519PrivateKey) -> None:
    r = await post_zip(admin, pkg_zip("big"), sig=b"A" * (2 * 1024 * 1024))
    assert r.status_code in (413, 422) and r.status_code < 500
    if r.status_code == 413:
        assert r.json()["detail"] in ("signature_too_large", "package_too_large")


async def test_sin_firma_exige_allow_unsigned(admin: Client, trusted: Ed25519PrivateKey) -> None:
    await rejects(admin, pkg_zip("sf"), 422, "signature_required", allow_unsigned=False)
    await rejects(admin, pkg_zip("sf"), 422, "signature_required", allow_unsigned=None)
    r = await post_zip(admin, pkg_zip("sf"), allow_unsigned=True)
    assert r.status_code == 201 and r.json()["signed"] is False and r.json()["signer"] is None


async def test_claves_de_confianza_mal_formadas_no_rompen(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, pub = new_key()
    junk = ",".join(
        [
            "",
            "   ",
            "abc",
            "!!!!",
            base64.b64encode(b"x" * 31).decode(),
            base64.b64encode(b"x" * 33).decode(),
            pub,
            pub,
        ]
    )
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", junk)
    z = pkg_zip("kk")
    lst = await listing(admin)
    assert lst["trusted_keys"] in (1, 2)
    r = await post_zip(admin, z, sig=sig_b64(key, z), allow_unsigned=False)
    assert r.status_code == 201, r.text
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", ",,abc,\n,")
    assert (await listing(admin))["trusted_keys"] == 0


async def test_dos_claves_cualquiera_vale(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    k1, p1 = new_key()
    k2, p2 = new_key()
    monkeypatch.setattr(get_settings(), "package_trusted_keys_raw", f"{p1}, {p2}")
    assert (await listing(admin))["trusted_keys"] == 2
    for k, n in ((k1, "ka"), (k2, "kb")):
        z = pkg_zip(n)
        assert (
            await post_zip(admin, z, sig=sig_b64(k, z), allow_unsigned=False)
        ).status_code == 201


async def test_auditoria_de_firma_y_rechazo(
    admin: Client, trusted: Ed25519PrivateKey, audit_log: AuditReader
) -> None:
    z = pkg_zip("au")
    sig = sig_b64(trusted, z)
    await post_zip(admin, pkg_zip("au2"), sig=sig, allow_unsigned=True)  # firma de otro zip
    r = await post_zip(admin, z, sig=sig, allow_unsigned=False)
    assert r.status_code == 201
    ev = await audit_log()
    text = json.dumps(ev)
    assert sig.decode() not in text
    inst = [e for e in ev if e["action"] == "package.installed"]
    rej = [e for e in ev if e["action"] == "package.install_rejected"]
    assert inst and inst[0]["details"]["sha256"] == hashlib.sha256(z).hexdigest()
    assert str(inst[0]["details"]["signer"]).startswith("ed25519:")
    assert rej and rej[0]["details"]["code"] == "signature_invalid"
    assert len(str(rej[0]["details"]["sha256"])) == 64


# ---------- términos ----------

SOURCES = [
    {
        "id": "fuente_a",
        "auth": "none",
        "docs_url": "https://docs.example/a",
        "license": "CC-BY-4.0",
        "test_call": "x",
    }
]


def with_terms(pkg: str = "ter", **over: Any) -> bytes:
    return pkg_zip(pkg, man=manifest(pkg, disclaimer="Solo con autorización del titular.", **over))


async def test_terminos_faltantes_dan_422_con_los_terminos(admin: Client) -> None:
    for accept in (None, False):
        body = await rejects(admin, with_terms(), 422, "terms_not_accepted", accept_terms=accept)
        assert body["terms"]["disclaimer"] == "Solo con autorización del titular."
    body = await rejects(admin, with_terms(sources=SOURCES), 422, "terms_not_accepted")
    assert body["terms"]["sources"] == [
        {"id": "fuente_a", "license": "CC-BY-4.0", "docs_url": "https://docs.example/a"}
    ]


async def test_terminos_solo_sources_sin_disclaimer(admin: Client) -> None:
    z = pkg_zip("src", man=manifest("src", sources=SOURCES))
    await rejects(admin, z, 422, "terms_not_accepted")
    r = await post_zip(admin, z, accept_terms=True)
    assert r.status_code == 201 and r.json()["terms_accepted"] is True


@pytest.mark.parametrize("val", ["maybe", "si", "tru", "2", "null", "[]"])
async def test_accept_terms_basura_es_422_invalido(admin: Client, val: str) -> None:
    body = await rejects(admin, with_terms(), 422, accept_terms=val)
    assert body["detail"] == "accept_terms_invalid"


@pytest.mark.parametrize("val", ["1", "yes", "on", "TRUE", "True", " true"])
async def test_accept_terms_formas_alternativas_nunca_5xx(admin: Client, val: str) -> None:
    r = await post_zip(admin, with_terms(), accept_terms=val)
    assert r.status_code in (201, 422), r.text[:200]
    if r.status_code == 422:
        assert r.json()["detail"] in ("accept_terms_invalid", "terms_not_accepted")


@pytest.mark.parametrize("val", ["maybe", "2", "si", "[]"])
async def test_allow_unsigned_basura(admin: Client, val: str) -> None:
    body = await rejects(admin, pkg_zip("al"), 422, allow_unsigned=val)
    assert body["detail"] == "allow_unsigned_invalid"


async def test_terminos_aceptados_se_auditan_con_hash(
    admin: Client, audit_log: AuditReader
) -> None:
    r = await post_zip(admin, with_terms("aud"), accept_terms=True)
    assert r.status_code == 201 and r.json()["disclaimer"]
    ev = [e for e in await audit_log() if e["action"] == "package.installed"][0]["details"]
    assert ev["terms_accepted"] is True and len(str(ev["terms_sha256"])) == 64
    assert (await post_zip(admin, with_terms("aud"), accept_terms=True)).status_code == 409


async def test_aceptar_terminos_sin_que_haya_no_estorba(admin: Client) -> None:
    r = await post_zip(admin, pkg_zip("snt"), accept_terms=True)
    assert r.status_code == 201, r.text[:200]


# ---------- multipart ----------


async def test_sin_fichero_o_fichero_como_texto(admin: Client) -> None:
    r = await post_zip(admin, None)
    assert r.status_code == 422 and detail(r) in ("file_required", "multipart_invalid")
    r = await admin.post("/api/admin/packages", data={"file": "texto", "allow_unsigned": "true"})
    assert r.status_code == 422, r.text[:200]
    r = await admin.post(
        "/api/admin/packages",
        files={"otro": ("x.zip", pkg_zip("zz"))},
        data={"allow_unsigned": "true"},
    )
    assert r.status_code == 422 and detail(r) == "file_required"


async def test_dos_ficheros_no_instalan_dos_paquetes(admin: Client) -> None:
    r = await admin.post(
        "/api/admin/packages",
        data={"allow_unsigned": "true"},
        files=[("file", ("a.zip", pkg_zip("dosa"))), ("file", ("b.zip", pkg_zip("dosb")))],
    )
    assert r.status_code < 500, r.text[:200]
    got = ids(await listing(admin)) & {"dosa", "dosb"}
    assert len(got) <= 1


async def test_campos_enormes_o_muchos(admin: Client) -> None:
    r = await post_zip(admin, pkg_zip("camp"), extra={"x" * 100_000: "1"})
    assert r.status_code < 500
    r = await post_zip(admin, pkg_zip("camp2"), extra={f"f{i}": "1" for i in range(3000)})
    assert r.status_code < 500
    r = await post_zip(admin, pkg_zip("camp3"), extra={"allow_unsigned": "true" * 50_000})
    assert r.status_code in (413, 422)


async def test_contenido_que_no_es_multipart(admin: Client) -> None:
    for kw in ({"json": {"file": "x"}}, {"content": b"zip", "headers": {"content-type": "application/zip"}},
               {"content": b"--x\r\nbasura", "headers": {"content-type": "multipart/form-data; boundary=x"}},
               {"content": b"x", "headers": {"content-type": "multipart/form-data"}}):  # fmt: skip
        r = await admin.post("/api/admin/packages", **kw)
        assert 400 <= r.status_code < 500, (kw.get("headers"), r.status_code)
    assert (await listing(admin))["packages"]


async def test_nombre_de_fichero_hostil_no_importa(admin: Client) -> None:
    r = await post_zip(admin, pkg_zip("nom"), fname="../../etc/passwd\x00.zip")
    assert r.status_code in (201, 422), r.text[:200]


# ---------- permisos ----------

ROUTES = [
    ("GET", "/api/admin/packages"),
    ("POST", "/api/admin/packages"),
    ("POST", "/api/admin/packages/from-url"),
    ("DELETE", "/api/admin/packages/acme"),
]


async def call(c: httpx.AsyncClient, method: str, url: str) -> httpx.Response:
    if url.endswith("from-url"):
        return await c.request(method, url, json={"url": "https://paquetes.example/a.zip"})
    if method == "POST":
        return await c.post(
            url, files={"file": ("p.zip", pkg_zip("perm"))}, data={"allow_unsigned": "true"}
        )
    return await c.request(method, url)


@pytest.mark.parametrize(("method", "url"), ROUTES)
async def test_sin_sesion_401(anon: Client, method: str, url: str) -> None:
    assert (await call(anon, method, url)).status_code == 401


@pytest.mark.parametrize("role", ["analyst", "viewer", "auditor"])
async def test_otros_roles_403_y_nada_se_instala(
    admin: Client, make_user: MakeClient, role: str
) -> None:
    c = await make_user(f"u_{role}", role)
    assert (await post_zip(admin, pkg_zip("rol"), allow_unsigned=True)).status_code == 201
    for method, url in ROUTES:
        r = await call(c, method, url.replace("acme", "rol"))
        assert r.status_code == 403, (role, method, url, r.status_code)
    assert "rol" in ids(await listing(admin))
    await c.aclose()


async def test_sin_cabecera_csrf_se_rechaza(admin: Client) -> None:
    c = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test", cookies=admin.cookies
    )
    assert CSRF
    for method, url in ROUTES[1:]:
        r = await call(c, method, url)
        assert r.status_code in (400, 403), (method, url, r.status_code)
    assert "perm" not in ids(await listing(admin))
    await c.aclose()
