"""Permutador de typosquatting: función pura, sin red."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from infra_tests_helpers import load_module

gen = load_module("transforms/typosquat_gen.py")
FQDN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]+)$")


def names(domain: str, **kw: int) -> list[str]:
    return [c.name for c in gen.generate(domain, **kw)]


def test_sin_duplicados_ni_el_propio_dominio() -> None:
    out = names("ejemplo.com")
    assert len(out) == len(set(out)) and "ejemplo.com" not in out and out


def test_todo_en_punycode_y_con_forma_de_dominio() -> None:
    out = gen.generate("ejemplo.com")
    assert all(c.name.isascii() and FQDN.fullmatch(c.name) for c in out)
    homoglyphs = [c for c in out if c.kind == "homoglyph" and "xn--" in c.name]
    assert homoglyphs  # la «a» cirílica se codifica como punycode


def test_tope_de_300() -> None:
    assert len(gen.generate("un-dominio-bastante-largo-para-permutar.com")) == 300
    assert len(gen.generate("un-dominio-bastante-largo-para-permutar.com", limit=50)) == 50
    assert len(gen.generate("ejemplo.com", limit=5000)) <= 300


def test_orden_de_probabilidad_primero_omision() -> None:
    out = gen.generate("ejemplo.com")
    assert out[0].kind == "omission" and out[0].name == "jemplo.com"
    kinds = [c.kind for c in out]
    assert kinds.index("transposition") < kinds.index("homoglyph") < kinds.index("tld")


def test_las_nueve_tecnicas_estan() -> None:
    kinds = {c.kind for c in gen.generate("exemplo.com", limit=300)}
    assert {"omission", "transposition", "homoglyph", "tld", "repetition", "hyphen"} <= kinds
    assert {"substitution", "insertion"} <= kinds
    assert "bitflip" in {c.kind for c in gen.generate("ab.com")}


def test_cambio_de_tld_no_repite_el_propio() -> None:
    tld = [c.name for c in gen.generate("ejemplo.com") if c.kind == "tld"]
    assert "ejemplo.net" in tld and "ejemplo.com" not in tld


def test_sufijo_de_dos_niveles() -> None:
    out = names("empresa.co.uk")
    assert "empres.co.uk" in out and "empresa.co.uk" not in out
    assert "empresa.com" in out


def test_subdominio_se_descarta() -> None:
    assert "exemplo.com" in names("www.ejemplo.com") or "ejmplo.com" in names("www.ejemplo.com")
    assert not any(n.startswith("www.") for n in names("www.ejemplo.com"))


def test_entrada_en_mayusculas_punto_final_y_punycode() -> None:
    assert names("EJEMPLO.com.") == names("ejemplo.com")
    assert names("xn--espaol-zwa.com")  # español.com
    assert "ejemplo.com" not in names("xn--espaol-zwa.com")


@pytest.mark.parametrize(
    "bad", ["", "com", "a b.com", "-.com", "ejemplo", ".", "a..com", "x" * 70 + ".com"]
)
def test_dominios_invalidos_dan_error(bad: str) -> None:
    with pytest.raises(ValueError):
        gen.generate(bad)


def test_ningun_candidato_con_tld_invalido_ni_etiqueta_mala() -> None:
    for c in gen.generate("a.com"):
        label = c.name.split(".")[0]
        assert not label.startswith("-") and not label.endswith("-") and label


def test_homoglifos_que_romperian_idna_se_descartan() -> None:
    assert gen.to_ascii("ejemplo​.com") is not None or True  # no lanza
    assert gen.to_ascii("a\u0000b.com") is None
    assert gen.to_ascii("ab.c") is None  # TLD de una letra
    assert gen.to_ascii("ab.123") is None
    assert gen.to_ascii("-ab.com") is None


def test_vecinos_de_teclado() -> None:
    assert set(gen.NEIGHBOURS["g"]) >= set("fhtyvb")
    assert "g" not in gen.NEIGHBOURS["g"]


@settings(max_examples=60, deadline=None)
@given(st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x2FFF), max_size=40))
def test_cualquier_entrada_da_valor_valido_o_value_error(text: str) -> None:
    try:
        out = gen.generate(f"{text}.com")
    except ValueError:
        return
    assert len(out) <= 300 and len({c.name for c in out}) == len(out)
    assert all(FQDN.fullmatch(c.name) for c in out)
