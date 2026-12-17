"""Normalizadores de `value_norm` (docs/api/F1.md §4).

Son funciones totales: nunca lanzan. Si un valor no se puede interpretar, devuelven una forma
básica y la validación del tipo decide si es aceptable. Todas son idempotentes.
"""

import ipaddress
import re
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

import idna
import phonenumbers

DEFAULT_PHONE_REGION = "ES"
_IPV4_LEADING_ZEROS = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")  # con fullmatch
_HASH_SEPARATORS = re.compile(r"[\s:\-]")
_DEFAULT_PORTS = {"http": 80, "https": 443, "ftp": 21, "ws": 80, "wss": 443}


def _none(value: str) -> str:
    return value.strip()


def _lower(value: str) -> str:
    return value.strip().lower()


def _domain(value: str) -> str:
    """Minúsculas, sin punto final e IDN a punycode (IDNA 2008 con UTS 46)."""
    host = value.strip().lower().rstrip(".")
    if host.isascii():
        return host
    try:
        return idna.encode(host, uts46=True).decode("ascii")
    except (idna.IDNAError, UnicodeError, ValueError):
        return host


def _ip(value: str) -> str:
    raw = value.strip()
    if _IPV4_LEADING_ZEROS.fullmatch(raw):
        # 010.001.002.003 se interpreta en decimal (no en octal) y se quitan los ceros.
        raw = ".".join(str(int(part)) for part in raw.split("."))
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return raw.lower()


def _email(value: str) -> str:
    return value.strip().lower()


def _phone(value: str) -> str:
    raw = value.strip()
    try:
        number = phonenumbers.parse(raw, DEFAULT_PHONE_REGION)
        if phonenumbers.is_possible_number(number):
            return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    digits = "".join(c for c in raw if c.isascii() and c.isdigit())
    return f"+{digits}" if raw.startswith("+") and digits else digits


def _url(value: str) -> str:
    """Esquema y host en minúsculas (IDN a punycode), sin puerto por defecto ni fragmento."""
    raw = value.strip()
    try:
        parts = urlsplit(raw)
        if not parts.scheme or not parts.netloc:
            return raw
        scheme = parts.scheme.lower()
        userinfo = parts.netloc.rpartition("@")[0]
        host, port = parts.hostname, parts.port
    except ValueError:
        return raw
    if host is None:
        return raw
    host = f"[{_ip(host)}]" if ":" in host else _domain(host)
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        host = f"{host}:{port}"
    netloc = f"{userinfo}@{host}" if userinfo else host
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def _hash(value: str) -> str:
    """Minúsculas, sin espacios ni separadores (`:` y `-`). La validación exige hexadecimal."""
    return _HASH_SEPARATORS.sub("", value.strip().lower())


NORMALIZERS: dict[str, Callable[[str], str]] = {
    "none": _none,
    "lower": _lower,
    "domain": _domain,
    "ip": _ip,
    "email": _email,
    "phone_e164": _phone,
    "url": _url,
    "hash": _hash,
}


def normalize(kind: str, value: str) -> str:
    """`value_norm` de un valor con el normalizador `kind` (uno desconocido equivale a `none`)."""
    return NORMALIZERS.get(kind, _none)(value)
