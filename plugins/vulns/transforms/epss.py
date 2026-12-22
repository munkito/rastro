"""Probabilidad de explotación (EPSS, FIRST) de un CVE. Datos diarios; endpoint en beta."""

from typing import Any

from rastro_sdk import transform

from ._common import SourceError, get_json, normalize_cve

URL = "https://api.first.org/data/v1/epss"


def _num(value: Any) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if 0.0 <= n <= 1.0 else None


@transform(
    id="vulns.epss.cve",
    active=False,
    personal_data=False,
    input="rastro.CVE",
    outputs=["rastro.CVE"],
    version="1.0.0",
    source="FIRST EPSS",
    display_name="Probabilidad de explotación (EPSS)",
    description="Probabilidad (0 a 1) de que se explote en los próximos 30 días y su percentil.",
    source_id="epss",
    rate_limit="5/s",
    cache_ttl=86400,
)
async def epss_cve(entity: Any, ctx: Any) -> list[Any]:
    cve = normalize_cve(entity.value)
    data = await get_json(ctx, URL, "epss", params={"cve": cve})
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("api.first.org devolvió una respuesta inesperada")
    row = next(
        (r for r in rows if isinstance(r, dict) and str(r.get("cve", "")).upper() == cve), None
    )
    score = _num(row.get("epss")) if row else None
    if row is None or score is None:
        ctx.log("info", f"EPSS no tiene datos de {cve}")
        return []
    props: dict[str, Any] = {"epss": score, "epss_date": str(row.get("date", ""))}
    pct = _num(row.get("percentile"))
    if pct is not None:
        props["epss_percentile"] = pct
    return [ctx.entity("rastro.CVE", cve, properties={k: v for k, v in props.items() if v != ""})]
