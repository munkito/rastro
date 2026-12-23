"""Pruebas adversariales de F6-03, F6-04 y F6-05 (correo→dominio, texto→indicadores, teléfono).

Escritas contra REQUIREMENTS.md y el contrato, sin ver la implementación.
"""

# ruff: noqa: RUF001

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest
from core_tests_helpers import spec

if TYPE_CHECKING:
    from core_tests_helpers import Run

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

TO_DOMAIN = "core.email.to_domain"
PHRASE = "core.parse.phrase"
PHONE = "core.phone.parse"
BIG = 100  # límite alto para no confundir "recorte" con "no detectado"


async def phrase(run: Run, text: str, limit: int = BIG) -> list[tuple[str, str, str]]:
    out, _ = await run(PHRASE, "rastro.Phrase", text, limit=limit)
    return out


def of(out: list[tuple[str, str, str]], type_id: str) -> list[str]:
    return [v for t, v, _ in out if t == type_id]


# ---------- contrato común ----------


@pytest.mark.parametrize("tid", [TO_DOMAIN, PHRASE, PHONE])
def test_los_tres_son_pasivos_y_sin_clave(tid: str) -> None:
    s = spec(tid)
    assert s.active is False
    assert s.requires_api_key in (None, False, "")


def test_personal_data_solo_en_frase_y_telefono() -> None:
    assert spec(PHRASE).personal_data is True
    assert spec(PHONE).personal_data is True


# ---------- core.email.to_domain ----------


@pytest.mark.parametrize(
    ("email", "dom"),
    [
        ("ana@Sub.Example.COM", "sub.example.com"),
        ("ANA@EXAMPLE.COM", "example.com"),
        ("ana@example.com.", "example.com"),
        ("a+b.c@example.org", "example.org"),
        ("ana@a.b.c.d.example.co.uk", "a.b.c.d.example.co.uk"),
        ("ana@xn--bcher-kva.example", "xn--bcher-kva.example"),
        ('"a@b"@example.com', "example.com"),
    ],
)
async def test_correo_a_dominio_normaliza(run: Run, email: str, dom: str) -> None:
    out, ctx = await run(TO_DOMAIN, "rastro.EmailAddress", email)
    assert out == [("rastro.Domain", dom, "dominio")]
    assert ctx.raws == []


async def test_correo_idn_da_dominio_en_minusculas(run: Run) -> None:
    out, _ = await run(TO_DOMAIN, "rastro.EmailAddress", "ana@BÜCHER.example")
    assert len(out) == 1
    t, v, label = out[0]
    assert t == "rastro.Domain" and label == "dominio"
    assert v == v.lower() and not v.endswith(".")
    assert v in {"bücher.example", "xn--bcher-kva.example"}


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "sin-arroba",
        "ana@",
        "@example.com",
        "ana@exa mple.com",
        "ana@-bad-.com",
        "ana@exa_mple.com",
        "ana@.",
        "ana@..",
        "ana@example..com",
        "ana@" + "a" * 64 + ".com",
        "ana@" + ".".join(["a" * 60] * 5) + ".com",
        "ana@[]",
        "ana@999.999.999.999",
        "ana@\x00example.com",
    ],
)
async def test_correo_sin_dominio_valido_falla_con_mensaje_dominio(run: Run, bad: str) -> None:
    with pytest.raises(Exception, match=r"(?i)dominio"):
        await run(TO_DOMAIN, "rastro.EmailAddress", bad)


async def test_correo_enorme_no_cuelga(run: Run) -> None:
    # Referencia de la misma ejecución: el mismo tamaño con un texto benigno (sin dominio).
    t0 = time.perf_counter()
    with pytest.raises(Exception, match=r"(?i)dominio"):
        await run(TO_DOMAIN, "rastro.EmailAddress", "a" * 1_000_002)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    with pytest.raises(Exception, match=r"(?i)dominio"):
        await run(TO_DOMAIN, "rastro.EmailAddress", "a@" + "b." * 500_000)
    assert time.perf_counter() - t0 < 20 * ref + 0.5


async def test_correo_dominio_largo_valido_no_revienta(run: Run) -> None:
    t0 = time.perf_counter()
    try:
        out, _ = await run(TO_DOMAIN, "rastro.EmailAddress", "a" * 1_000_000 + "@example.com")
        assert out == [("rastro.Domain", "example.com", "dominio")]
    except Exception as exc:  # parte local inválida: debe ser un error limpio
        assert "dominio" in str(exc).lower() or "correo" in str(exc).lower()
    assert time.perf_counter() - t0 < 2


# ---------- core.parse.phrase: detección ----------


async def test_frase_extrae_cada_tipo_sin_repetir(run: Run) -> None:
    md5 = "d41d8cd98f00b204e9800998ecf8427e"
    sha1 = "da39a3ee5e6b4b0d3255bfef95601890afd80709"
    sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    text = (
        f"ip 192.0.2.1 y 192.0.2.1 otra vez, v6 2001:db8::1, correo ana@example.org, "
        f"dominio www.ejemplo.com, url https://sitio.example/a?b=1, {md5} {sha1} {sha256} "
        f"CVE-2021-44228 CVE-2021-44228"
    )
    out = await phrase(run, text)
    assert of(out, "rastro.IPv4Address") == ["192.0.2.1"]
    assert "2001:db8::1" in of(out, "rastro.IPv6Address")
    assert "ana@example.org" in of(out, "rastro.EmailAddress")
    assert "www.ejemplo.com" in of(out, "rastro.Domain")
    assert any(u.startswith("https://sitio.example/a?b=1") for u in of(out, "rastro.URL"))
    assert of(out, "rastro.MD5Hash") == [md5]
    assert of(out, "rastro.SHA1Hash") == [sha1]
    assert of(out, "rastro.SHA256Hash") == [sha256]
    assert of(out, "rastro.CVE") == ["CVE-2021-44228"]
    assert {label for _, _, label in out} == {"mencionado"}
    assert len(out) == len(set(out))


async def test_frase_defanged(run: Run) -> None:
    out = await phrase(run, "hxxp://malo[.]example[.]org/x y 192[.]0[.]2[.]9 y ana@malo[.]example")
    assert "ana@malo.example" in of(out, "rastro.EmailAddress")
    assert "192.0.2.9" in of(out, "rastro.IPv4Address")
    urls = of(out, "rastro.URL")
    assert urls and all(u.startswith("http://") for u in urls) and "malo.example.org" in urls[0]


@pytest.mark.parametrize("name", ["informe.pdf", "foto.JPG", "datos.csv", "script.py", "x.exe"])
async def test_frase_no_confunde_ficheros_con_dominios(run: Run, name: str) -> None:
    out = await phrase(run, f"adjunto {name} y nada más")
    assert of(out, "rastro.Domain") == []


async def test_frase_dominio_real_junto_a_fichero(run: Run) -> None:
    out = await phrase(run, "abre informe.pdf en ejemplo.com")
    assert of(out, "rastro.Domain") == ["ejemplo.com"]


@pytest.mark.parametrize(
    "ip", ["999.1.1.1", "256.256.256.256", "1.2.3", "1.2.3.4.5.6", "01.02.03.04.05", "300.1.1.1"]
)
async def test_frase_ipv4_invalidas_no_salen(run: Run, ip: str) -> None:
    out = await phrase(run, f"ip {ip} fin")
    bad = {"999.1.1.1", "256.256.256.256", "1.2.3", "300.1.1.1"}
    assert not bad & set(of(out, "rastro.IPv4Address"))


async def test_frase_ipv4_valida_con_puntuacion_final(run: Run) -> None:
    out = await phrase(run, "Conecta a 203.0.113.5, luego a (198.51.100.2). Fin: 192.0.2.7.")
    assert set(of(out, "rastro.IPv4Address")) == {"203.0.113.5", "198.51.100.2", "192.0.2.7"}


@pytest.mark.parametrize("v6", ["::1", "2001:db8::ff00:42:8329", "fe80::1"])
async def test_frase_ipv6_validas(run: Run, v6: str) -> None:
    assert v6 in of(await phrase(run, f"host {v6} ok"), "rastro.IPv6Address")


@pytest.mark.parametrize("v6", ["2001:db8:::1", "gggg::1", "12345::1", "1:2:3:4:5:6:7:8:9"])
async def test_frase_ipv6_invalidas_no_salen(run: Run, v6: str) -> None:
    assert v6 not in of(await phrase(run, f"host {v6} ok"), "rastro.IPv6Address")


async def test_frase_hash_dentro_de_hex_mas_largo_no_es_hash(run: Run) -> None:
    run128 = "a" * 128
    out = await phrase(run, f"blob {run128} fin")
    assert of(out, "rastro.MD5Hash") == []
    assert of(out, "rastro.SHA1Hash") == []
    # 128 hex no es un SHA-256 (64): tampoco debe trocearse en dos
    assert of(out, "rastro.SHA256Hash") == []


@pytest.mark.parametrize(
    ("n", "type_id"), [(32, "rastro.MD5Hash"), (40, "rastro.SHA1Hash"), (64, "rastro.SHA256Hash")]
)
async def test_frase_hash_de_longitud_exacta(run: Run, n: int, type_id: str) -> None:
    h = ("0123456789abcdef" * 8)[:n]
    assert of(await phrase(run, f"h={h}."), type_id) == [h]
    assert of(await phrase(run, f"h={h}0"), type_id) == []
    assert of(await phrase(run, f"h={h[:-1]}"), type_id) == []


async def test_frase_hash_en_mayusculas_se_detecta(run: Run) -> None:
    h = "D41D8CD98F00B204E9800998ECF8427E"
    got = of(await phrase(run, f"hash {h}"), "rastro.MD5Hash")
    assert [g.lower() for g in got] == [h.lower()]


async def test_frase_cve_en_minusculas_y_formatos(run: Run) -> None:
    out = of(await phrase(run, "cve-2023-1234 CVE-2023-12345 CVE-23-1 CVE-2023-123"), "rastro.CVE")
    norm = {c.upper() for c in out}
    assert {"CVE-2023-1234", "CVE-2023-12345"} <= norm
    assert "CVE-23-1" not in norm and "CVE-2023-123" not in norm


async def test_frase_cve_mas_larga_no_se_corta(run: Run) -> None:
    norm = {c.upper() for c in of(await phrase(run, "CVE-2024-1234567"), "rastro.CVE")}
    assert "CVE-2024-1234" not in norm and "CVE-2024-123456" not in norm


async def test_frase_indicadores_solapados_no_se_pierden(run: Run) -> None:
    """Una URL con IP/correo/dominio dentro: lo que el requisito promete es que la URL sale."""
    out = await phrase(run, "ver http://192.0.2.1:8080/p?mail=ana@example.org&d=ejemplo.com ya")
    assert any("192.0.2.1" in u for u in of(out, "rastro.URL"))


async def test_frase_correos_unicode_y_mayusculas(run: Run) -> None:
    out = await phrase(run, "Escribe a ANA.Pérez@Example.COM o a bob+tag@sub.ejemplo.org.")
    emails = [e.lower() for e in of(out, "rastro.EmailAddress")]
    assert "bob+tag@sub.ejemplo.org" in emails


async def test_frase_idn_y_punycode_como_dominio(run: Run) -> None:
    out = await phrase(run, "visita xn--bcher-kva.example y también bücher.example")
    doms = of(out, "rastro.Domain")
    assert "xn--bcher-kva.example" in doms
    assert all(d == d.lower() and not d.endswith(".") for d in doms)


async def test_frase_dominio_con_punto_final_de_frase(run: Run) -> None:
    out = await phrase(run, "Mira ejemplo.com. Luego otro.example.org, y www.sitio.net;")
    assert set(of(out, "rastro.Domain")) >= {"ejemplo.com", "otro.example.org", "www.sitio.net"}
    assert all(not d.endswith(".") for d in of(out, "rastro.Domain"))


@pytest.mark.parametrize("text", ["", " ", "\n\t  \n", "sin indicadores aquí", "...", "1.2", "a.b"])
async def test_frase_sin_indicadores_da_lista_vacia(run: Run, text: str) -> None:
    assert await phrase(run, text) == []


async def test_frase_caracteres_raros_no_rompen(run: Run) -> None:
    text = "\x00\x01 ‮ 192.0.2.1 😀 \U0001f600 ejemplo.com ﻿"
    out = await phrase(run, text)
    assert "192.0.2.1" in of(out, "rastro.IPv4Address")


# ---------- core.parse.phrase: límite y rendimiento ----------


async def test_frase_respeta_el_limite_y_avisa(run: Run) -> None:
    text = " ".join(f"10.0.0.{i}" for i in range(1, 60))
    out, ctx = await run(PHRASE, "rastro.Phrase", text, limit=5)
    assert len(out) <= 5
    assert any(lvl in ("warn", "warning", "info") for lvl, _ in ctx.logs) and ctx.logs


async def test_frase_sin_recorte_no_avisa_de_recorte(run: Run) -> None:
    _, ctx = await run(PHRASE, "rastro.Phrase", "ip 192.0.2.1", limit=12)
    assert not any(lvl in ("warn", "warning") for lvl, _ in ctx.logs)


async def test_frase_limite_cero_o_uno(run: Run) -> None:
    out, _ = await run(PHRASE, "rastro.Phrase", "192.0.2.1 192.0.2.2 ejemplo.com", limit=1)
    assert len(out) <= 1


async def test_frase_solo_analiza_el_primer_millon_de_caracteres(run: Run) -> None:
    pad = "x " * 500_000  # exactamente 1.000.000 caracteres
    out = await phrase(run, pad + "fuera.example 192.0.2.99 CVE-2020-0001")
    assert of(out, "rastro.IPv4Address") == []
    assert "fuera.example" not in of(out, "rastro.Domain")
    dentro = await phrase(run, "192.0.2.77 " + pad)
    assert of(dentro, "rastro.IPv4Address") == ["192.0.2.77"]


async def test_frase_un_millon_de_caracteres_acotado_en_tiempo(run: Run) -> None:
    text = ("lorem 192.0.2.1 ana@example.org ejemplo.com hxxp://a[.]b/c " * 20_000)[:1_000_000]
    # Referencia de la misma ejecución: 1 M de caracteres benignos (también calienta).
    benign = "lorem ipsum " * 83_334
    await phrase(run, benign)
    t0 = time.perf_counter()
    await phrase(run, benign)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    out = await phrase(run, text)
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    assert len(out) <= BIG


@pytest.mark.parametrize(
    "evil",
    [
        "a" * 1_000_000,
        "a." * 500_000,
        "a@" * 500_000,
        "1." * 500_000,
        "0" * 1_000_000,
        ":" * 1_000_000,
        "http://" + "a" * 999_000,
        "a-" * 500_000 + ".com",
        "CVE-" * 250_000,
        "[.]" * 333_333,
        "hxxp://" * 140_000,
        "a" * 500_000 + "@" + "b" * 400_000,
        "1" * 100_000 + "." + "1" * 100_000,
        ("a" * 63 + ".") * 15_000,
        "f" * 999_999 + "g",
    ],
    ids=lambda s: f"{s[:12]}…{len(s)}",
)
async def test_frase_patrones_patologicos_acabados_en_tiempo_acotado(run: Run, evil: str) -> None:
    # Referencia de la misma ejecución: texto benigno del mismo tamaño (también calienta).
    benign = "lorem ipsum " * (len(evil) // 12 + 1)
    await phrase(run, benign)
    t0 = time.perf_counter()
    await phrase(run, benign)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    out = await phrase(run, evil)
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    assert len(out) <= BIG


async def test_frase_salida_nunca_supera_el_limite_con_mucho_ruido(run: Run) -> None:
    text = " ".join(f"{i}.{i}.{i}.{i}" for i in range(1, 250))
    out, _ = await run(PHRASE, "rastro.Phrase", text, limit=7)
    assert len(out) <= 7


async def test_frase_no_toca_la_red(run: Run) -> None:
    _, ctx = await run(PHRASE, "rastro.Phrase", "http://ejemplo.com 192.0.2.1")
    assert ctx.raws == []


# ---------- core.phone.parse ----------

PROPS = {
    "country_code",
    "country",
    "line_type",
    "carrier_original",
    "valid",
    "e164",
    "international",
    "national",
}


async def phone(value: str) -> tuple[list[object], FakeContext]:
    import httpx

    s = spec(PHONE)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=12, settings=s.settings_defaults(), http=http)
        out = await s.func(InEntity("rastro.PhoneNumber", value, {}, "e1"), ctx)
    return list(out), ctx


@pytest.mark.parametrize(
    ("value", "e164"),
    [
        ("+34 612 34 56 78", "+34612345678"),
        ("612345678", "+34612345678"),
        ("612 345 678", "+34612345678"),
        ("(+34) 612-345-678", "+34612345678"),
        ("0034612345678", "+34612345678"),
        ("+442079460958", "+442079460958"),
        ("+1 202-555-0143", "+12025550143"),
        ("＋３４６１２３４５６７８", "+34612345678"),
    ],
)
async def test_telefono_formatos_y_region_por_defecto(value: str, e164: str) -> None:
    out, ctx = await phone(value)
    assert len(out) == 1
    r = out[0]
    assert r.type_id == "rastro.PhoneNumber"  # type: ignore[attr-defined]
    assert r.value == value  # type: ignore[attr-defined]  # mismo valor que la entrada, sin normalizar
    props = r.properties  # type: ignore[attr-defined]
    assert set(props) >= PROPS
    assert props["e164"] == e164
    assert props["valid"] is True
    assert ctx.raws == []


async def test_telefono_espana_propiedades(run: Run) -> None:
    out, _ = await phone("+34 612 34 56 78")
    p = out[0].properties  # type: ignore[attr-defined]
    assert p["country_code"] == "ES"
    assert p["country"]
    assert "mobile" in str(p["line_type"]).lower() or "móvil" in str(p["line_type"]).lower()
    assert p["international"].replace(" ", "").startswith("+34")
    assert p["national"]


async def test_telefono_prefijo_explicito_gana_a_la_region(run: Run) -> None:
    out, _ = await phone("+44 20 7946 0958")
    assert out[0].properties["country_code"] == "GB"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "abc",
        "hola mundo",
        "12",
        "+",
        "+0",
        "+999 123",
        "00000000000000000000000",
        "+34 " + "9" * 40,
        "1" * 1_000_000,
        "\x00",
        "+34 612 34 56 78 ext. 12ab",
        "call me maybe",
    ],
    ids=lambda s: f"{s[:14]}…{len(s)}",
)
async def test_telefono_imposible_falla_con_mensaje_telefono(bad: str) -> None:
    with pytest.raises(Exception, match=r"(?i)tel[eé]fono"):
        await phone(bad)


async def test_telefono_letras_vanity_no_inventan_numero() -> None:
    """Vanity con letras: error claro o resultado coherente, nunca un número inventado."""
    try:
        out, _ = await phone("+1 800 FLOWERS")
    except Exception as exc:
        assert "teléfono" in str(exc).lower() or "telefono" in str(exc).lower()
    else:
        assert out[0].properties["e164"].startswith("+1")  # type: ignore[attr-defined]


async def test_telefono_con_extension_no_rompe() -> None:
    try:
        out, _ = await phone("+34 912 34 56 78 ext. 12")
    except Exception as exc:
        assert "teléfono" in str(exc).lower()
    else:
        assert out[0].properties["e164"].startswith("+34")  # type: ignore[attr-defined]


async def test_telefono_valor_enorme_acotado_en_tiempo() -> None:
    # Referencia de la misma ejecución: mismo tamaño con texto benigno (sin dígitos de teléfono).
    t0 = time.perf_counter()
    with pytest.raises(Exception, match=r"(?i)tel[eé]fono"):
        await phone("x" * 1_000_001)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    with pytest.raises(Exception, match=r"(?i)tel[eé]fono"):
        await phone("+" + "3" * 1_000_000)
    assert time.perf_counter() - t0 < 20 * ref + 0.5


async def test_telefono_posible_pero_no_valido_marca_valid_false_o_falla() -> None:
    """Longitud plausible pero numeración inexistente: `valid` no puede ser True."""
    try:
        out, _ = await phone("+34 100 000 000")
    except Exception as exc:
        assert "teléfono" in str(exc).lower()
    else:
        assert out[0].properties["valid"] is False  # type: ignore[attr-defined]


async def test_telefono_no_devuelve_otro_tipo_ni_otro_valor() -> None:
    out, _ = await phone("612345678")
    assert {(r.type_id, r.value) for r in out} == {("rastro.PhoneNumber", "612345678")}  # type: ignore[attr-defined]
