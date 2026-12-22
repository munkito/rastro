"""¿Está la vulnerabilidad en el catálogo CISA KEV? Lectura local del conjunto `vulns.kev`."""

from typing import Any

from rastro_sdk import transform
from rastro_sdk.datasets import DatasetError

from ._common import SourceError, normalize_cve

DATASET = "vulns.kev"


@transform(
    id="vulns.kev.cve",
    active=False,
    personal_data=False,
    input="rastro.CVE",
    outputs=["rastro.CVE"],
    version="1.0.0",
    source="CISA KEV",
    display_name="¿Explotada? (CISA KEV)",
    description="Indica si CISA tiene la vulnerabilidad en su catálogo de explotadas, con fechas.",
    source_id="kev",
    datasets=[DATASET],
    cache_ttl=0,
)
async def kev_cve(entity: Any, ctx: Any) -> list[Any]:
    cve = normalize_cve(entity.value)
    try:
        rec = await ctx.datasets.get(DATASET, cve)
        status = await ctx.datasets.status(DATASET)
    except DatasetError as exc:
        raise SourceError(str(exc)) from None
    at = status.generation_at.isoformat() if status.generation_at else ""
    if status.stale and status.generation_at:
        ctx.log("warning", f"la lista KEV está desactualizada (datos del {at[:10]})")
    if rec is None:
        # «no está» también se guarda, con la fecha de la lista: no es lo mismo que «no consultado»
        props: dict[str, Any] = {"kev": False, "kev_list_at": at}
    else:
        d = rec.data
        props = {
            "kev": True,
            "kev_added": d.get("added", ""),
            "kev_due": d.get("due", ""),
            "kev_ransomware": bool(d.get("ransomware", False)),
            "kev_vendor": d.get("vendor", ""),
            "kev_product": d.get("product", ""),
            "kev_list_at": at,
        }
    return [ctx.entity("rastro.CVE", cve, properties={k: v for k, v in props.items() if v != ""})]
