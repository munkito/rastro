#!/usr/bin/env python3
# ruff: noqa: E501
"""Regenera THIRD_PARTY_NOTICES.md a partir de lo ya instalado.

Uso (desde la raíz del repositorio, con `.venv` y `apps/web/node_modules`):

    uv run python scripts/third_party_notices.py

No usa la red. Python: paquetes de `uv export --no-dev --all-packages --frozen`,
licencia leída de los metadatos instalados. JS: `npm ls --omit=dev --all`,
licencia leída del package.json de cada paquete.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "apps" / "web"
OUT = ROOT / "THIRD_PARTY_NOTICES.md"

# Licencias que no son GPL-compatibles (o no son libres): se avisan siempre.
INCOMPATIBLE = re.compile(
    r"SSPL|BUSL|BUSINESS SOURCE|CC-BY-NC|JSON LICENSE|RSAL|ELASTIC|COMMONS CLAUSE|PROPRIETARY", re.I
)
# Copyleft débil o doble licencia que merece una nota.
NOTABLE = re.compile(r"MPL|EPL|GPL|CDDL|CC-BY-SA|OFL", re.I)

# Notas fijas para los casos que ya hemos decidido (nombre en minúsculas).
NOTES = {
    "elkjs": "EPL-2.0 OR GPL-3.0: se usa bajo la opción GPL-3.0, compatible con AGPL-3.0.",
    "pyphen": "GPL-2.0+ / LGPL-2.1+ / MPL-1.1: se usa bajo LGPL o MPL (enlace dinámico); GPL-2.0+ también es compatible con AGPL-3.0.",
}

# Licencias que algunos paquetes no declaran bien en sus metadatos; se verificaron
# a mano en su repositorio. Añadir aquí con motivo, no para tapar un UNKNOWN real.
OVERRIDES: dict[tuple[str, str], str] = {}

CLASSIFIER_MAP = {
    "MIT License": "MIT",
    "BSD License": "BSD",
    "Apache Software License": "Apache-2.0",
    "ISC License (ISCL)": "ISC",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.1-or-later",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0",
    "GNU General Public License v2 or later (GPLv2+)": "GPL-2.0-or-later",
    "The Unlicense (Unlicense)": "Unlicense",
    "Historical Permission Notice and Disclaimer (HPND)": "HPND",
}


def norm_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


# ---------------------------------------------------------------- Python


def python_names() -> list[str]:
    out = subprocess.run(
        ["uv", "export", "--no-dev", "--all-packages", "--frozen", "--no-hashes"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    names: list[str] = []
    for line in out.splitlines():
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", line)
        if m:
            names.append(m.group(1))
    return sorted(set(names), key=str.lower)


def short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else "UNKNOWN"


def python_license(dist: metadata.Distribution) -> str:
    md = dist.metadata
    expr = md.get("License-Expression")
    if expr:
        return short(expr)
    classifiers = [
        c.split(" :: ", 2)[-1] for c in md.get_all("Classifier") or [] if c.startswith("License ::")
    ]
    mapped = [CLASSIFIER_MAP.get(c, c) for c in classifiers if c != "OSI Approved"]
    if mapped:
        return " / ".join(dict.fromkeys(mapped))
    lic = md.get("License") or ""
    if lic and lic.strip().upper() != "UNKNOWN":
        return short(lic)
    for f in dist.files or []:
        if re.search(r"(^|/)(LICENSE|LICENCE|COPYING)[^/]*$", str(f), re.I):
            return "UNKNOWN (hay fichero de licencia)"
    return "UNKNOWN"


def python_rows() -> list[tuple[str, str, str]]:
    rows = []
    for name in python_names():
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            rows.append((name, "?", "NO-INSTALADO (solo otra plataforma; sin verificar)"))
            continue
        lic = OVERRIDES.get((norm_name(name), "py")) or python_license(dist)
        rows.append((name, dist.version, lic))
    return rows


# -------------------------------------------------------------------- JS


def js_license(pkg: dict[str, Any]) -> str:
    lic = pkg.get("license")
    if isinstance(lic, dict):
        lic = lic.get("type")
    if not lic and isinstance(pkg.get("licenses"), list):
        lic = " OR ".join(x.get("type", "?") for x in pkg["licenses"] if isinstance(x, dict))
    return short(lic) if lic else "UNKNOWN"


def js_rows() -> list[tuple[str, str, str]]:
    out = subprocess.run(
        ["npm", "ls", "--omit=dev", "--all", "--parseable", "--long"],
        cwd=WEB,
        capture_output=True,
        text=True,
    ).stdout
    seen: dict[tuple[str, str], str] = {}
    for line in out.splitlines():
        path = line.split(":", 1)[0].strip()
        pj = Path(path) / "package.json"
        if not path or Path(path) == WEB or not pj.is_file():
            continue
        pkg = json.loads(pj.read_text(encoding="utf-8"))
        key = (pkg.get("name", Path(path).name), pkg.get("version", "?"))
        seen[key] = OVERRIDES.get((norm_name(key[0]), "js")) or js_license(pkg)
    return [(n, v, seen[(n, v)]) for n, v in sorted(seen, key=lambda k: (k[0].lower(), k[1]))]


# ---------------------------------------------------------------- Salida


def table(rows: list[tuple[str, str, str]]) -> str:
    lines = ["| Paquete | Versión | Licencia |", "|---|---|---|"]
    lines += [f"| {n} | {v} | {lic.replace('|', '/')} |" for n, v, lic in rows]
    return "\n".join(lines)


def flagged(rows: list[tuple[str, str, str]], eco: str) -> list[str]:
    res: list[str] = []
    for n, v, lic in rows:
        low = n.lower()
        if lic.startswith("NO-INSTALADO"):
            res.append(
                f"- {eco} `{n}`: solo se instala en otra plataforma; su licencia no se ha podido leer aquí."
            )
        elif lic.startswith("UNKNOWN"):
            res.append(
                f"- **{eco} `{n}` {v}**: licencia no detectada en los metadatos; revisar a mano."
            )
        elif INCOMPATIBLE.search(lic):
            res.append(f"- **{eco} `{n}` {v}** ({lic}): **no compatible con AGPL-3.0**.")
        elif low in NOTES:
            res.append(f"- {eco} `{n}` {v} ({lic}): {NOTES[low]}")
        elif NOTABLE.search(lic) and "OFL" not in lic:
            res.append(
                f"- {eco} `{n}` {v} ({lic}): copyleft débil o doble licencia; "
                "se usa sin modificar y se cumple al conservar su aviso."
            )
    return res


DOCKER = """\
| Imagen | Uso | Licencia |
|---|---|---|
| `postgres:16-alpine` | Base de datos | PostgreSQL License (permisiva) |
| `redis:7-alpine` | Cola y caché | Ver el aviso de abajo: depende de la versión que se resuelva |
| `caddy:2-alpine` | Proxy inverso y HTTPS | Apache-2.0 |
| `python:3.12-slim` | Base de la API y el worker | PSF-2.0 (Debian y sus paquetes: licencias propias de cada uno) |
| `node:24-alpine` | Solo para compilar la web | MIT (Node.js); no queda en la imagen final |

Rastro **no distribuye** estas imágenes: el despliegue las descarga de sus
registros y cada una se rige por su licencia.

**Aviso sobre Redis.** `redis:7-alpine` es una etiqueta móvil. Redis 7.2 y
anteriores son BSD-3-Clause, pero desde la 7.4 la licencia pasó a RSALv2 / SSPLv1
(no libres y no compatibles con AGPL), y desde la 8 se añadió AGPLv3 como opción.
Quien despliega descarga la imagen, no Rastro, pero conviene **fijar
`redis:7.2-alpine`** o cambiar a **Valkey** (BSD-3-Clause, compatible con el
protocolo). El fichero `docker-compose.yml` no se ha tocado.
"""

FONTS = """\
| Recurso | Paquete | Licencia | Texto |
|---|---|---|---|
| Inter (variable) | `@fontsource-variable/inter` | OFL-1.1 | [licenses/Inter-OFL.txt](licenses/Inter-OFL.txt) |
| JetBrains Mono (variable) | `@fontsource-variable/jetbrains-mono` | OFL-1.1 | [licenses/JetBrainsMono-OFL.txt](licenses/JetBrainsMono-OFL.txt) |
| Iconos Lucide | `lucide-react` y SVG en `plugins/core/icons/` | ISC | [plugins/core/icons/LICENSE-lucide.txt](plugins/core/icons/LICENSE-lucide.txt) |

Las fuentes se incluyen en el empaquetado de la web desde `@fontsource-variable`
(importadas en `apps/web/src/ui/index.css`). La OFL permite incluirlas y
redistribuirlas con el software siempre que se conserve el aviso; no se venden
por separado.
"""


def main() -> int:
    py, js = python_rows(), js_rows()
    flags = flagged(py, "Python") + flagged(js, "JS")
    unknown = [f for f in flags if "no detectada" in f]
    notinst = [f for f in flags if "otra plataforma" in f]
    incompat = [f for f in flags if "no compatible" in f]
    parts = [
        "# Avisos de terceros\n",
        "Rastro se publica con dos licencias (decisión de su propietario, ADR 0019): el núcleo (API, "
        "worker, web y servidor MCP) con AGPL-3.0-only ([LICENSE](LICENSE)), y el SDK "
        "(`packages/sdk-python`) y los paquetes de fuentes (`plugins/`) con Apache-2.0 "
        "([plugins/LICENSE](plugins/LICENSE), [packages/sdk-python/LICENSE](packages/sdk-python/LICENSE)). "
        "Los iconos Lucide de `plugins/core/icons` conservan su licencia ISC. Este fichero lista "
        "las dependencias **de ejecución** (no las de desarrollo) con su licencia, tal como constan "
        "en sus metadatos. Se genera con `uv run python scripts/third_party_notices.py`; no lo edites a mano.\n",
        "## A tener en cuenta\n",
        "\n".join(flags) if flags else "Ninguna dependencia de ejecución requiere aviso especial.",
        "",
        f"Licencias incompatibles con AGPL: {'ver arriba' if incompat else 'ninguna detectada'}. "
        f"Licencias sin detectar: {len(unknown)}; sin instalar aquí: {len(notinst)}.\n",
        f"## Python ({len(py)} paquetes)\n",
        table(py),
        "",
        f"## JavaScript ({len(js)} paquetes)\n",
        table(js),
        "",
        "## Fuentes e iconos\n",
        FONTS,
        "## Imágenes de Docker\n",
        DOCKER,
        "## Datos y fuentes externas\n",
        "Las fuentes de datos que consultan los transforms (APIs, datasets) tienen sus propios términos; "
        "quien despliega Rastro responde de cumplirlos. Ver [docs/fuentes.md](docs/fuentes.md).",
    ]
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"Escrito {OUT.relative_to(ROOT)}: {len(py)} Python, {len(js)} JS, {len(flags)} avisos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
