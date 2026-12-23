#!/usr/bin/env python3
"""Claves de las fuentes desde el host: ejecuta `rastro_api.credentials_cli` en el contenedor `api`.

    scripts/credenciales.py set shodan            # pide la clave sin mostrarla
    scripts/credenciales.py set virustotal --usuario ana --diaria 500
    scripts/credenciales.py list
    scripts/credenciales.py delete shodan
    scripts/credenciales.py rotate-master         # pide la nueva clave maestra
    scripts/credenciales.py asistente [fuente]    # abre la página, comprueba y guarda la clave

Nunca pegues una clave en el chat ni en un fichero del repositorio.
"""

import re
import subprocess
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


CMD = ["docker", "compose", "exec", "api", "python", "-m", "rastro_api.credentials_cli"]
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def open_key_page(source: str) -> None:
    """Abre en el navegador del host la página donde se consigue la clave (solo https)."""
    out = subprocess.run(
        [*CMD[:3], "-T", *CMD[3:], "url", source], cwd=ROOT, capture_output=True, text=True
    )
    url = out.stdout.strip()
    if out.returncode == 0 and re.fullmatch(r"https://[^\s]+", url):
        print(f"Abriendo {url}")
        webbrowser.open(url)


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["asistente"] and len(args) > 1 and SOURCE_RE.match(args[1]):
        open_key_page(args[1])
    return subprocess.call([*CMD, *args], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
