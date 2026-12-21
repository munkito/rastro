"""Transforms locales de F6 (sin red): correo → dominio, texto → indicadores y teléfono."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from core_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

if TYPE_CHECKING:
    from core_tests_helpers import Run


async def props(tid: str, type_id: str, value: str) -> list[tuple[str, str, dict]]:  # type: ignore[type-arg]
    ctx = FakeContext(limit=50, settings={}, http=None)  # type: ignore[arg-type]
    out = await spec(tid).func(InEntity(type_id, value, {}, "e1"), ctx)
    return [(r.type_id, r.value, dict(r.properties or {})) for r in out]


# ------------------------------------------------------------------ correo → dominio


@pytest.mark.parametrize(
    ("email", "domain"),
    [
        ("ana@Sub.Example.COM", "sub.example.com"),
        ("  bob@ejemplo.es.  ", "ejemplo.es"),
        ('"raro@x"@ejemplo.org', "ejemplo.org"),
    ],
)
async def test_correo_a_dominio(run: Run, email: str, domain: str) -> None:
    out, ctx = await run("core.email.to_domain", "rastro.EmailAddress", email)
    assert out == [("rastro.Domain", domain, "dominio")]
    assert ctx.raws == []  # local: no sale a la red


@pytest.mark.parametrize("bad", ["sin-arroba", "a@", "a@localhost", "a@-x.com", "a@x..com"])
async def test_correo_sin_dominio_valido_falla_claro(run: Run, bad: str) -> None:
    with pytest.raises(Exception, match="dominio"):
        await run("core.email.to_domain", "rastro.EmailAddress", bad)


# ------------------------------------------------------------------ texto → indicadores

TEXT = (
    "Contacto: Ana@Ejemplo.com. Panel en https://panel.ejemplo.net/login?x=1 y "
    "hxxp://malo[.]example[.]org/a "
    "desde 192.0.2.7 y 2001:db8::5; también 999.1.1.1 (no es IP). Dominio suelto: cdn.ejemplo.io, "
    "fichero informe.pdf. Hashes: d41d8cd98f00b204e9800998ecf8427e, "
    "da39a3ee5e6b4b0d3255bfef95601890afd80709, "
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855. "
    "Ver CVE-2024-3094 y cve-2021-44228. "
    "Repetido: 192.0.2.7"
)


async def test_frase_detecta_y_deduplica_indicadores(run: Run) -> None:
    out, ctx = await run("core.parse.phrase", "rastro.Phrase", TEXT, limit=50)
    got = {(t, v) for t, v, _ in out}
    assert got == {
        ("rastro.EmailAddress", "ana@ejemplo.com"),
        ("rastro.URL", "https://panel.ejemplo.net/login?x=1"),
        ("rastro.URL", "http://malo.example.org/a"),
        ("rastro.IPv4Address", "192.0.2.7"),
        ("rastro.IPv6Address", "2001:db8::5"),
        ("rastro.Domain", "cdn.ejemplo.io"),
        ("rastro.MD5Hash", "d41d8cd98f00b204e9800998ecf8427e"),
        ("rastro.SHA1Hash", "da39a3ee5e6b4b0d3255bfef95601890afd80709"),
        ("rastro.SHA256Hash", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
        ("rastro.CVE", "CVE-2024-3094"),
        ("rastro.CVE", "CVE-2021-44228"),
    }
    assert len(out) == len(got)  # sin repetidos
    assert all(label == "mencionado" for _, _, label in out)
    assert ctx.raws == []


async def test_frase_respeta_el_limite_y_lo_avisa(run: Run) -> None:
    text = " ".join(f"198.51.100.{i}" for i in range(1, 40))
    out, ctx = await run("core.parse.phrase", "rastro.Phrase", text, limit=5)
    assert len(out) == 5
    assert any("límite" in m for _, m in ctx.logs)


async def test_frase_sin_indicadores_no_devuelve_nada(run: Run) -> None:
    out, _ = await run(
        "core.parse.phrase", "rastro.Phrase", "Nada que ver aquí, solo texto. v1.2.3"
    )
    assert out == []


async def test_frase_enorme_no_se_cuelga(run: Run) -> None:
    out, _ = await run(
        "core.parse.phrase", "rastro.Phrase", "a" * 2_000_000 + " 192.0.2.1", limit=5
    )
    assert out == [] or out == [("rastro.IPv4Address", "192.0.2.1", "mencionado")]


def test_frase_declara_datos_personales_y_no_activo() -> None:
    s = spec("core.parse.phrase")
    assert s.personal_data is True and s.active is False


# ------------------------------------------------------------------ teléfono


async def test_telefono_enriquece_la_propia_entrada() -> None:
    out = await props("core.phone.parse", "rastro.PhoneNumber", "+34 600 12 34 56")
    assert len(out) == 1
    type_id, value, p = out[0]
    assert (type_id, value) == ("rastro.PhoneNumber", "+34 600 12 34 56")  # mismo valor: se funde
    assert p["country_code"] == "ES"
    assert p["line_type"] == "mobile"
    assert p["e164"] == "+34600123456"
    assert p["valid"] is True
    assert p["international"] == "+34 600 12 34 56"
    assert "carrier_original" in p


async def test_telefono_sin_prefijo_usa_espana() -> None:
    ((_, _, p),) = await props("core.phone.parse", "rastro.PhoneNumber", "912345678")
    assert p["e164"] == "+34912345678" and p["line_type"] == "fixed_line"


@pytest.mark.parametrize("bad", ["hola", "+1", "12"])
async def test_telefono_imposible_falla_claro(bad: str) -> None:
    with pytest.raises(Exception, match="teléfono"):
        await props("core.phone.parse", "rastro.PhoneNumber", bad)


def test_los_tres_son_locales_y_pasivos() -> None:
    for tid in ("core.email.to_domain", "core.parse.phrase", "core.phone.parse"):
        s = spec(tid)
        assert s.active is False and s.requires_api_key is None
    assert spec("core.phone.parse").personal_data is True
    assert spec("core.email.to_domain").personal_data is False
