"""Pasada dirigida de F8: `datasets.last_error` solo lleva el mensaje fijo del hijo, nunca lo que
el analizador o sus bibliotecas imprimieran antes (la salida estándar va a stderr y podría llevar
valores de registros)."""

import pytest

from rastro_api.core.datasets.child import EXIT_LIMIT, EXIT_LOAD, EXIT_PARSER, ParseJob, _explain

JOB = ParseJob("p", "datasets/x.py:f", {}, {}, None, "/o", 10, 64, 5, 1024)


@pytest.mark.parametrize(
    ("code", "tail", "expected"),
    [
        (EXIT_PARSER, "el analizador lanzó KeyError", "el analizador lanzó KeyError"),
        (EXIT_PARSER, "el extractor lanzó ValueError", "el extractor lanzó ValueError"),
        (
            EXIT_PARSER,
            "el analizador pasó del tope de memoria",
            "el analizador pasó del tope de memoria",
        ),
        (EXIT_PARSER, "el extractor no dejó el fichero", "el extractor no dejó el fichero"),
        (EXIT_LIMIT, "más de 10 registros", "más de 10 registros"),
        (EXIT_LOAD, "no se pudo cargar el analizador", "no se pudo cargar el analizador"),
    ],
)
def test_solo_el_mensaje_fijo(code: int, tail: str, expected: str) -> None:
    err = f"registro: Juana García, DNI 12345678Z\n{tail}".encode()
    assert _explain(code, err, False, JOB) == expected
    # también si lo impreso no acaba en salto de línea
    assert _explain(code, f"Juana García {tail}".encode(), False, JOB) == expected


def test_sin_mensaje_reconocible_no_copia_stderr() -> None:
    out = _explain(EXIT_PARSER, b"Traceback ... Juana Garcia 12345678Z", False, JOB)
    assert "Juana" not in out and "12345678Z" not in out


def test_urls_for_day_tampoco_copia_lo_impreso() -> None:
    from rastro_api.core.datasets import day_child

    err = b"indice: Juana Garcia 12345678Z\nurls_for_day lanz\xc3\xb3 KeyError"
    assert day_child._explain(day_child.EXIT_FAIL, err) == "urls_for_day lanzó KeyError"
    out = day_child._explain(day_child.EXIT_FAIL, b"Juana Garcia 12345678Z")
    assert "Juana" not in out
