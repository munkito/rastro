"""Texto → indicadores: IP, dominios, correos, URL, hashes y CVE que aparecen en una frase.

Local: no sale a la red. Entiende las formas «desactivadas» habituales en inteligencia de amenazas
(`hxxp://`, `[.]`, `(.)`). Puede sacar correos, así que pide base jurídica (`personal_data`).
"""

import contextlib
import ipaddress
import re
from typing import Any

from rastro_sdk import transform

MAX_CHARS = 1_000_000  # lo que se analiza de una frase; el resto se ignora con aviso
LABEL = "mencionado"
TLD_NOT_DOMAIN = {  # extensiones de fichero que parecen TLD
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "txt", "csv", "exe", "dll", "zip", "rar", "png",
    "jpg", "jpeg", "gif", "json", "xml", "html", "htm", "js", "py", "sh", "bat", "log", "tmp",
}  # fmt: skip

DEFANG = [
    (re.compile(r"\bhxxp(s?)://", re.IGNORECASE), r"http\1://"),
    (re.compile(r"\[\.\]|\(\.\)|\{\.\}|\[dot\]", re.IGNORECASE), "."),
    (re.compile(r"\[@\]|\[at\]", re.IGNORECASE), "@"),
]
URL_RE = re.compile(r"\bhttps?://[^\s<>\"'`]{1,2000}", re.IGNORECASE)
EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63})*\.[A-Za-z]{2,63}\b"
)
DOMAIN_RE = re.compile(
    r"(?<![\w@.\-])(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}(?![\w\-]|\.\w)"
)
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
IPV6_RE = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])")
HASH_RE = re.compile(
    r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{64}|[0-9A-Fa-f]{40}|[0-9A-Fa-f]{32})(?![0-9A-Fa-f])"
)
CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
HASH_TYPES = {32: "rastro.MD5Hash", 40: "rastro.SHA1Hash", 64: "rastro.SHA256Hash"}
TRAILING = ".,;:!?)]}'\""


def refang(text: str) -> str:
    for pattern, repl in DEFANG:
        text = pattern.sub(repl, text)
    return text


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """Tapa con espacios lo ya reconocido para no volver a sacarlo como otra cosa."""
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)


def indicators(text: str) -> list[tuple[str, str]]:
    """(tipo, valor) en orden de aparición por clase y sin repetidos."""
    text = refang(text)
    found: list[tuple[str, str]] = []
    spans: list[tuple[int, int]] = []
    for m in URL_RE.finditer(text):
        url = m.group(0).rstrip(TRAILING)
        found.append(("rastro.URL", url))
        spans.append((m.start(), m.start() + len(url)))
    text = _blank(text, spans)
    spans = []
    for m in EMAIL_RE.finditer(text):
        found.append(("rastro.EmailAddress", m.group(0).lower()))
        spans.append(m.span())
    for m in CVE_RE.finditer(text):
        found.append(("rastro.CVE", m.group(0).upper()))
        spans.append(m.span())
    for m in HASH_RE.finditer(text):
        found.append((HASH_TYPES[len(m.group(0))], m.group(0).lower()))
        spans.append(m.span())
    for m in IPV4_RE.finditer(text):
        with contextlib.suppress(ValueError):
            found.append(("rastro.IPv4Address", str(ipaddress.IPv4Address(m.group(0)))))
        spans.append(m.span())
    for m in IPV6_RE.finditer(text):
        try:
            found.append(("rastro.IPv6Address", str(ipaddress.IPv6Address(m.group(0)))))
            spans.append(m.span())
        except ValueError:
            pass
    text = _blank(text, spans)
    for m in DOMAIN_RE.finditer(text):
        domain = m.group(0).lower()
        if domain.rsplit(".", 1)[1] not in TLD_NOT_DOMAIN:
            found.append(("rastro.Domain", domain))
    return list(dict.fromkeys(found))


@transform(
    id="core.parse.phrase",
    active=False,
    input="rastro.Phrase",
    outputs=[
        "rastro.IPv4Address",
        "rastro.IPv6Address",
        "rastro.Domain",
        "rastro.EmailAddress",
        "rastro.URL",
        "rastro.MD5Hash",
        "rastro.SHA1Hash",
        "rastro.SHA256Hash",
        "rastro.CVE",
    ],
    version="1.0.0",
    source="Local",
    display_name="Indicadores del texto",
    description="IP, dominios, correos, URL, hashes y CVE que aparecen en el texto.",
    personal_data=True,
    cache_ttl=0,
)
async def parse_phrase(entity: Any, ctx: Any) -> list[Any]:
    text = entity.value
    if len(text) > MAX_CHARS:
        ctx.log(
            "warning", f"Solo se analizan los primeros {MAX_CHARS:,} caracteres".replace(",", ".")
        )
        text = text[:MAX_CHARS]
    found = indicators(text)
    if len(found) > ctx.limit:
        ctx.log("info", f"{len(found)} indicadores; se devuelven {ctx.limit} por el límite")
    return [ctx.entity(t, v, link_label=LABEL) for t, v in found[: ctx.limit]]
