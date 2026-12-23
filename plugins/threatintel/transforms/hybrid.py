"""Hybrid Analysis (CrowdStrike Falcon Sandbox): veredicto de un hash que ya fue analizado.

Una única petición GET a `/api/v2/overview/{sha256}`. Nunca se sube ni se envía una muestra
(`/submit/*`): solo se consulta lo que ya existe. La clave va en la cabecera `api-key` y la API
exige el `User-Agent: Falcon Sandbox`. La consulta por MD5 o SHA-1 no está soportada (sin
verificar un endpoint de búsqueda de solo lectura): hace falta el SHA-256.
"""

from typing import Any

from rastro_sdk import transform

from ._common import (
    HASH_TYPES,
    SourceError,
    classify,
    compact,
    hash_text,
    number,
    request,
    require_key,
    text,
    text_list,
)

SOURCE = "hybrid"
LABEL = "Hybrid Analysis"
BASE = "https://hybrid-analysis.com/api/v2/overview"
DISCLAIMER = (
    "Hybrid Analysis (CrowdStrike): los términos de uso no se han verificado enteros; la clave "
    "gratuita está pensada para uso no comercial y con cuotas por minuto y por hora. Este "
    "transform solo CONSULTA informes que ya existen; nunca sube muestras. Cada consulta sale a "
    "Hybrid Analysis con tu clave y puede quedar registrada. Eres responsable de cumplir sus "
    "términos."
)
SHA256_LEN = 64


@transform(
    id="threatintel.hybrid.hash",
    # solo SHA-256: un MD5Hash o un SHA1Hash no se ofrecen (siempre fallarían)
    input=["rastro.Hash", "rastro.SHA256Hash"],
    outputs=[*HASH_TYPES, "rastro.Malware"],
    display_name="Veredicto del hash (Hybrid Analysis)",
    description=(
        "Veredicto, puntuación de amenaza y familia que Hybrid Analysis tiene de un SHA-256 ya "
        "analizado. Solo consulta; nunca sube muestras. Una petición; necesita la clave de "
        "Hybrid Analysis (términos sin verificar)."
    ),
    version="1.0.0",
    active=False,
    source=LABEL,
    source_id=SOURCE,
    rate_limit="3/s",
    cache_ttl=86400,
    personal_data=False,
    requires_api_key=SOURCE,
    disclaimer=DISCLAIMER,
    transform_set="threatintel.hybrid",
)
async def hybrid_hash(entity: Any, ctx: Any) -> list[Any]:
    _, value = classify(entity)
    sha256, algo = hash_text(value)
    if algo != "sha256":
        raise SourceError("Hybrid Analysis solo se consulta por SHA-256 (no por MD5 ni SHA-1)")
    data = await request(
        ctx,
        "GET",
        f"{BASE}/{sha256}",
        source=SOURCE,
        label=LABEL,
        headers={
            "api-key": require_key(ctx, LABEL),
            "User-Agent": "Falcon Sandbox",
            "Accept": "application/json",
        },
        missing_ok=True,
    )
    if data is None:
        ctx.log("info", "Hybrid Analysis no conoce el hash")
        return []
    props = compact(
        {
            "ha_verdict": text(data.get("verdict"), 64),
            "ha_threat_score": number(data.get("threat_score"), 0, 100),
            "ha_av_detect": number(data.get("multiscan_result"), 0, 100),
            "ha_family": text(data.get("vx_family"), 128),
            "ha_type": text(data.get("type"), 128),
            "ha_size": number(data.get("size")),
            "ha_tags": text_list(data.get("tags")),
        }
    )
    out: list[Any] = [ctx.entity(entity.type_id, entity.value, properties=props)] if props else []
    family = text(data.get("vx_family"), 128)
    if family:
        out.append(
            ctx.entity(
                "rastro.Malware",
                family,
                link_label="familia (Hybrid Analysis)",
                properties={"name": family},
            )
        )
    return out[: max(ctx.limit, 0)]
