"""Reglas del verificador de F6b-2 (ADR 0016): `key_url` y `key_check` de las fuentes con clave.

La forma la comprueba el JSON Schema; aquí van las reglas que el esquema no expresa:

- solo una fuente con clave (`auth: api_key` o `account`) declara `key_url` o `key_check`;
- la URL de `key_check` va a un nombre de host público: ni IP literal, ni `localhost`, ni
  credenciales en la URL;
- `header` y `query` nombran dónde va la clave;
- `form` y `json` no van a la vez.
"""

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk.loader import Package

KEYED = {"api_key", "account"}
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def url_problem(url: str) -> str | None:
    """Por qué una URL de `key_check` no vale, o None. También la usa el API antes de pedirla."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018 - un puerto que no es número lanza ValueError
    except ValueError:
        return "URL mal formada"
    if parts.scheme != "https":
        return "debe ser https"
    if parts.username is not None or parts.password is not None:
        return "no puede llevar usuario ni contraseña"
    if not host or "." not in host:
        return "necesita un nombre de host público"
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        return "no puede ser una dirección IP"
    if host == "localhost" or host.endswith(LOCAL_SUFFIXES):
        return "no puede ser un nombre local"
    return None


def _check_problems(prefix: str, check: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if (why := url_problem(str(check.get("url", "")))) is not None:
        problems.append(f"{prefix}.url: {why}")
    auth = check.get("auth") or {}
    if auth.get("in") in {"header", "query"} and not auth.get("name"):
        problems.append(f"{prefix}.auth.name: obligatorio con auth.in {auth.get('in')}")
    if "form" in check and "json" in check:
        problems.append(f"{prefix}: form y json no pueden ir juntos")
    return problems


def key_problems(pkg: Package) -> list[str]:
    problems: list[str] = []
    for s in pkg.manifest.get("sources", []):
        prefix = f"{pkg.id}: sources/{s.get('id')}"
        keyed = s.get("auth") in KEYED
        for field in ("key_url", "key_check"):
            if field in s and not keyed:
                why = f"la fuente no tiene clave (auth: {s.get('auth')})"
                problems.append(f"{prefix}: {field}: {why}")
        if keyed and isinstance(s.get("key_check"), dict):
            problems += _check_problems(f"{prefix}: key_check", s["key_check"])
    return problems
