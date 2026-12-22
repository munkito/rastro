"""Nombre conocido de un hash según CIRCL hashlookup (NSRL y otras listas de ficheros benignos).

Un 404 significa «desconocido», nunca «malicioso»: la lista solo conoce ficheros habituales.
"""

import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, get_json

URL = "https://hashlookup.circl.lu/lookup/{kind}/{value}"
KINDS = {32: "md5", 40: "sha1", 64: "sha256"}
HEX_RE = re.compile(r"[A-Fa-f0-9]+")
MAX_NAME = 255
HASH_TYPES = ["rastro.Hash", "rastro.MD5Hash", "rastro.SHA1Hash", "rastro.SHA256Hash"]


def _trust(value: Any) -> int | float | None:
    """Confianza entre 0 y 100; cualquier otra cosa (texto, NaN, fuera de rango) se ignora."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if 0 <= value <= 100 else None  # NaN no cumple la comparación


def _product(doc: dict[str, Any]) -> str:
    code = doc.get("ProductCode")
    if isinstance(code, dict):
        return str(code.get("ProductName") or "")
    return ""


@transform(
    id="vulns.hashlookup.hash",
    active=False,
    personal_data=False,
    input=HASH_TYPES,
    outputs=["rastro.File", *HASH_TYPES],
    version="1.0.0",
    source="CIRCL hashlookup",
    display_name="Fichero conocido (CIRCL hashlookup)",
    description=(
        "Nombre y producto de un fichero conocido y benigno. Si el hash no está, queda como "
        "«desconocido»: no significa que sea malicioso."
    ),
    source_id="hashlookup",
    rate_limit="5/s",
    cache_ttl=604800,
)
async def hashlookup_hash(entity: Any, ctx: Any) -> list[Any]:
    value = entity.value.strip(" ").lower()
    kind = KINDS.get(len(value)) if HEX_RE.fullmatch(value) else None
    if kind is None:
        raise SourceError(f"{entity.value!r} no es un hash MD5, SHA-1 ni SHA-256 válido")
    doc = await get_json(ctx, URL.format(kind=kind, value=value), "hashlookup", missing_ok=True)
    if doc is None:
        ctx.log("info", f"hashlookup no conoce {value}")
        return [ctx.entity(entity.type_id, value, properties={"hashlookup": "unknown"})]
    if not isinstance(doc, dict):
        raise SourceError("hashlookup.circl.lu devolvió una respuesta inesperada")
    name = str(doc.get("FileName") or "").strip()[:MAX_NAME]
    trust = _trust(doc.get("hashlookup:trust"))
    marks: dict[str, Any] = {"hashlookup": "known"}
    if trust is not None:
        marks["hashlookup_trust"] = trust
    out = [ctx.entity(entity.type_id, value, properties=marks)]
    if not name:
        return out
    props: dict[str, Any] = {
        "name": name,
        "product": _product(doc),
        "source": str(doc.get("source", "")),
    }
    if trust is not None:
        props["trust"] = trust
    size = str(doc.get("FileSize", ""))
    if size.isdigit():
        props["size"] = int(size)
    sha256 = str(doc.get("SHA-256", "")).lower()
    if len(sha256) == 64 and HEX_RE.fullmatch(sha256):
        props["sha256"] = sha256
    out.append(
        ctx.entity(
            "rastro.File",
            name,
            link_label="nombre conocido",
            properties={k: v for k, v in props.items() if v != ""},
        )
    )
    return out[: ctx.limit]
