"""Normalizadores de `value_norm` (docs/api/F1.md §4). Casos límite: IDN, IPv6, teléfono y URL."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rastro_api.core.graph.normalize import NORMALIZERS, normalize


@pytest.mark.parametrize(
    ("kind", "raw", "expected"),
    [
        ("none", "  Hola Mundo  ", "Hola Mundo"),
        ("none", "\tx\n", "x"),
        ("lower", "  JuanPérez ", "juanpérez"),
        ("domain", "Ejemplo.COM.", "ejemplo.com"),
        ("domain", " www.Ejemplo.com ", "www.ejemplo.com"),
        ("domain", "café.es", "xn--caf-dma.es"),
        ("domain", "CAFÉ.ES.", "xn--caf-dma.es"),
        ("domain", "xn--caf-dma.es", "xn--caf-dma.es"),
        ("domain", "bücher.ejemplo.de", "xn--bcher-kva.ejemplo.de"),
        ("domain", "_dmarc.ejemplo.com", "_dmarc.ejemplo.com"),
        ("domain", "ejemplo.com..", "ejemplo.com"),
        ("ip", "192.168.001.010", "192.168.1.10"),
        ("ip", " 10.0.0.1 ", "10.0.0.1"),
        ("ip", "2001:0DB8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
        ("ip", "2001:db8::0:1", "2001:db8::1"),
        ("ip", "::FFFF:1.2.3.4", "::ffff:1.2.3.4"),
        ("ip", "FE80::1", "fe80::1"),
        ("ip", "no-es-ip", "no-es-ip"),
        ("ip", "300.1.1.1", "300.1.1.1"),
        ("email", " Juan.Perez@Ejemplo.COM ", "juan.perez@ejemplo.com"),
        ("phone_e164", "612 34 56 78", "+34612345678"),
        ("phone_e164", "+34 612-345-678", "+34612345678"),
        ("phone_e164", "0034 612 345 678", "+34612345678"),
        ("phone_e164", "+1 (650) 253-0000", "+16502530000"),
        ("phone_e164", "+44 20 7946 0958", "+442079460958"),
        ("phone_e164", "llámame", ""),
        ("phone_e164", "ext. 12", "12"),
        ("phone_e164", "+12", "+12"),
        ("url", "HTTPS://Ejemplo.COM:443/Ruta?Q=1#frag", "https://ejemplo.com/Ruta?Q=1"),
        ("url", "http://ejemplo.com:80", "http://ejemplo.com/"),
        ("url", "http://ejemplo.com:8080/a", "http://ejemplo.com:8080/a"),
        ("url", "https://ejemplo.com:80/a", "https://ejemplo.com:80/a"),
        ("url", "https://Café.es/menú", "https://xn--caf-dma.es/menú"),
        ("url", "http://[2001:DB8::1]:80/x", "http://[2001:db8::1]/x"),
        ("url", "https://User:Pass@Ejemplo.com/", "https://User:Pass@ejemplo.com/"),
        ("url", "  ejemplo.com/ruta  ", "ejemplo.com/ruta"),
        ("hash", " D41D8CD98F00B204E9800998ECF8427E ", "d41d8cd98f00b204e9800998ecf8427e"),
        ("hash", "AB:CD:EF:01", "abcdef01"),
        ("hash", "ab cd-ef", "abcdef"),
    ],
)
def test_normalizers(kind: str, raw: str, expected: str) -> None:
    assert normalize(kind, raw) == expected


def test_unknown_normalizer_behaves_like_none() -> None:
    assert normalize("otro", "  X ") == "X"


def test_every_contract_normalizer_exists() -> None:
    assert set(NORMALIZERS) == {
        "none",
        "lower",
        "domain",
        "ip",
        "email",
        "phone_e164",
        "url",
        "hash",
    }


@pytest.mark.parametrize("raw", ["xn--", "a..b", "-.com", "​.com", "a" * 300 + ".com", "é" * 70])
def test_bad_domains_never_raise(raw: str) -> None:
    out = normalize("domain", raw)
    assert out == out.strip().lower().rstrip(".") or out.startswith("xn--")


@pytest.mark.parametrize("raw", ["http://[::1", "://", "http://:80", "ftp://", "http://a:b:c/"])
def test_bad_urls_never_raise(raw: str) -> None:
    assert isinstance(normalize("url", raw), str)


@given(st.sampled_from(sorted(NORMALIZERS)), st.text(max_size=300))
def test_normalizers_are_total_and_idempotent(kind: str, raw: str) -> None:
    """Nunca lanzan y aplicar dos veces da lo mismo que una."""
    once = normalize(kind, raw)
    assert isinstance(once, str)
    assert normalize(kind, once) == once
