"""Ningún test importa de `conftest` (choque en la CI del 21/12/2026).

El paso «Tests» de la CI pasa pytest sobre todas las carpetas en una sola sesión: el módulo
`conftest` que se importa es el primero que cargó pytest, no el de la carpeta del test. Lo
compartido va en un módulo con nombre propio (aquí, `core_tests_helpers`).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PATTERN = re.compile(r"^\s*(from conftest import|import conftest\b)", re.MULTILINE)


def test_ningun_test_importa_de_conftest() -> None:
    offenders = [
        str(p.relative_to(ROOT))
        for top in ("apps", "packages", "plugins")
        for p in (ROOT / top).rglob("*.py")
        if "node_modules" not in p.parts
        and ".venv" not in p.parts
        and PATTERN.search(p.read_text(encoding="utf-8", errors="replace"))
    ]
    assert offenders == []
