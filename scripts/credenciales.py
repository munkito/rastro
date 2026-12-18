#!/usr/bin/env python3
"""Claves de las fuentes desde el host: ejecuta `rastro_api.credentials_cli` en el contenedor `api`.

    scripts/credenciales.py set shodan            # pide la clave sin mostrarla
    scripts/credenciales.py set virustotal --usuario ana --diaria 500
    scripts/credenciales.py list
    scripts/credenciales.py delete shodan
    scripts/credenciales.py rotate-master         # pide la nueva clave maestra

Nunca pegues una clave en el chat ni en un fichero del repositorio.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    cmd = ["docker", "compose", "exec", "api", "python", "-m", "rastro_api.credentials_cli"]
    return subprocess.call([*cmd, *sys.argv[1:]], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
