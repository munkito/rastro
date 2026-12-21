"""El evaluador no usa nada que ejecute código: ni `eval`, ni `exec`, ni `compile`, ni
`__import__`, ni `ast`, ni plantillas Jinja (F5-PLAN §1.3)."""

import io
import re
import tokenize
from pathlib import Path

import pytest

import rastro_sdk.machines as machines

BANNED = frozenset(
    {"eval", "exec", "compile", "__import__", "ast", "jinja", "jinja2", "importlib", "__builtins__"}
)
MODULES = [*sorted(Path(machines.__file__).parent.glob("expr_*.py")), Path(machines.__file__)]


def banned_names(source: str) -> list[str]:
    """Nombres prohibidos como símbolos del código (no en comentarios ni textos)."""
    found = [
        tok.string
        for tok in tokenize.generate_tokens(io.StringIO(source).readline)
        if tok.type == tokenize.NAME and tok.string in BANNED
    ]
    if re.search(r"jinja", source, re.IGNORECASE):
        found.append("jinja")
    return found


def test_the_guard_catches_what_it_should() -> None:
    assert banned_names("x = eval('1')") == ["eval"]
    assert banned_names("import ast") == ["ast"]
    assert banned_names("from jinja2 import Template") == ["jinja2", "jinja"]
    assert banned_names("y = re2.compile(p)") == ["compile"]
    assert banned_names("compile_catalog_regex(p)  # evaluate") == []


def test_there_are_modules_to_check() -> None:
    names = {p.name for p in MODULES}
    assert {"expr_lex.py", "expr_parse.py", "expr_eval.py", "__init__.py"} <= names


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_no_code_execution_in_the_evaluator(path: Path) -> None:
    assert banned_names(path.read_text(encoding="utf-8")) == []


def test_evaluate_counted_devuelve_los_nodos_visitados() -> None:
    from rastro_sdk.machines import EntityView, evaluate_counted, parse

    ok, cost = evaluate_counted(parse('value == "a"'), EntityView("t", "a", {}, None))
    assert ok is True and cost == 3
