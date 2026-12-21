"""`safe_yaml`: YAML sin alias, con anidamiento acotado y posiciones (línea, columna) por ruta."""

import pytest

from rastro_sdk.safe_yaml import MAX_YAML_DEPTH, SafeYamlError, check_shape, parse_with_marks


def _err(text: str) -> SafeYamlError:
    with pytest.raises(SafeYamlError) as exc:
        parse_with_marks(text)
    return exc.value


def test_lee_un_documento_y_sus_posiciones() -> None:
    doc = parse_with_marks("id: core.x\nsteps:\n  - run: a.b.c\n    limit: 12\n")
    assert doc.data == {"id": "core.x", "steps": [{"run": "a.b.c", "limit": 12}]}
    assert doc.marks[""].line == 1
    assert (doc.marks["id"].key_line, doc.marks["id"].key_col) == (1, 1)
    assert (doc.marks["id"].line, doc.marks["id"].col) == (1, 5)
    assert (doc.marks["steps/0"].line, doc.marks["steps/0"].col) == (3, 5)
    assert (doc.marks["steps/0/limit"].key_line, doc.marks["steps/0/limit"].key_col) == (4, 5)


def test_desplazamiento_exacto_en_escalares_de_una_linea() -> None:
    doc = parse_with_marks("a: plain\nb: 'quoted'\nc: \"x\\ty\"\nd: >\n  folded\n")
    assert doc.marks["a"].offset == 0
    assert doc.marks["b"].offset == 1
    assert doc.marks["c"].offset is None  # con escapes, la posición no es exacta
    assert doc.marks["d"].offset is None


@pytest.mark.parametrize("text", ['a: &a ["x"]\nb: *a\n', "a: &a 1\nb: [*a]\n", "- &x {}\n- *x\n"])
def test_alias_rechazado_con_su_linea(text: str) -> None:
    err = _err(text)
    assert err.code == "yaml_alias"
    assert err.line == 2
    assert "alias" in err.message


def test_anidamiento_en_el_tope_vale_y_por_encima_no() -> None:
    ok = "[" * MAX_YAML_DEPTH + "]" * MAX_YAML_DEPTH
    assert parse_with_marks(ok).data is not None
    err = _err("[" * (MAX_YAML_DEPTH + 1) + "]" * (MAX_YAML_DEPTH + 1))
    assert err.code == "yaml_depth"
    assert (err.line, err.col) == (1, MAX_YAML_DEPTH + 1)


def test_anidamiento_hostil_no_recursa() -> None:
    assert _err("[" * 50_000 + "]" * 50_000).code == "yaml_depth"


def test_clave_repetida() -> None:
    err = _err("a: 1\nb: 2\na: 3\n")
    assert (err.code, err.line, err.col) == ("duplicate_key", 3, 1)
    assert "«a»" in err.message


def test_sintaxis_invalida_con_posicion() -> None:
    err = _err("a: [1, 2\nb: 3\n")
    assert err.code == "yaml_syntax"
    assert err.line >= 1 and err.col >= 1


def test_varios_documentos_rechazados() -> None:
    assert _err("a: 1\n---\nb: 2\n").code == "yaml_syntax"


def test_etiquetas_de_python_rechazadas() -> None:
    err = _err("a: !!python/object/apply:os.system ['id']\n")
    assert err.code == "yaml_syntax"


def test_claves_no_escalares_rechazadas() -> None:
    assert _err("? [a]\n: 1\n").code == "yaml_syntax"


def test_documento_vacio_es_none() -> None:
    assert parse_with_marks("").data is None


def test_check_shape_con_tope_propio() -> None:
    check_shape("[[1]]", max_depth=2)
    with pytest.raises(SafeYamlError):
        check_shape("[[[1]]]", max_depth=2)


def test_claves_de_fusion_rechazadas() -> None:
    assert _err("a:\n  <<: {b: 1}\n").code == "yaml_syntax"


def test_claves_numericas_rechazadas() -> None:
    assert _err("1: a\n").code == "yaml_syntax"


def test_columna_con_caracteres_no_ascii() -> None:
    doc = parse_with_marks("a: «ñ» x\nb: 'é'\n")
    assert doc.marks["a"].offset == 0 and doc.marks["b"].offset == 1


def test_ruta_escapa_la_barra() -> None:
    doc = parse_with_marks("'a/b': 1\n")
    assert "a~1b" in doc.marks


def test_fecha_imposible_es_error_de_sintaxis() -> None:
    assert _err("a: 2024-02-30\n").code == "yaml_syntax"
