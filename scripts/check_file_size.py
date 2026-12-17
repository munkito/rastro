"""Falla si un fichero de código pasa de 550 líneas (500 + 10 % de margen).

No cuentan los generados (migraciones, clientes) ni los de datos (JSON, YAML, lockfiles).
"""

import subprocess
import sys
from pathlib import Path

LIMIT = 550
CODE = {".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".sh"}
EXCLUDED_PARTS = {"migrations", "node_modules", "dist", ".venv"}


def tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [Path(p) for p in out.splitlines()]


def main() -> int:
    too_long = []
    for path in tracked_files():
        if path.suffix not in CODE or EXCLUDED_PARTS & set(path.parts) or not path.exists():
            continue
        lines = sum(1 for _ in path.open(encoding="utf-8", errors="replace"))
        if lines > LIMIT:
            too_long.append((lines, path))
    for lines, path in sorted(too_long, reverse=True):
        print(f"{path}: {lines} líneas (máximo {LIMIT})")
    return 1 if too_long else 0


if __name__ == "__main__":
    sys.exit(main())
