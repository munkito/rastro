"""SEC EDGAR: CIK, tickers, SIC y últimas presentaciones de una empresa.

El nombre pasa a CIK con el conjunto de datos `registries.sec_tickers` (`company_tickers.json`,
24 h; búsqueda difusa con umbral 90), así que ese fichero no se descarga en cada consulta. Luego
`data.sec.gov/submissions/CIK##########.json` (10 peticiones/s como mucho). La SEC exige un
User-Agent con contacto real (si no, 403): lo pone el núcleo con `RASTRO_CONTACT_EMAIL` porque la
fuente declara `user_agent: contact`, y sin el correo el job falla antes de la petición. La búsqueda
de texto completo no es una API documentada y no se usa.
"""

import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, check_min_score, compact, entity_name, get_json

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
DATASET = "registries.sec_tickers"
CIK_RE = re.compile(r"^\d{1,10}$")
MAX_FILINGS = 20
ERRORS = {
    403: (
        "la SEC rechazó la petición (403): exige un User-Agent con un contacto real; "
        "revisa RASTRO_CONTACT_EMAIL"
    ),
    404: "la SEC no tiene ese CIK",
}


def recent_filings(data: dict[str, Any], cik: int) -> list[dict[str, str]]:
    """Resumen de las últimas presentaciones (`filings.recent` son columnas paralelas)."""
    recent = (
        (data.get("filings") or {}).get("recent") if isinstance(data.get("filings"), dict) else None
    )
    if not isinstance(recent, dict):
        return []
    cols = {k: recent.get(k) for k in ("form", "filingDate", "accessionNumber", "primaryDocument")}
    if not all(isinstance(v, list) for v in cols.values()):
        return []
    out = []
    for form, day, acc, doc in zip(*cols.values(), strict=False):
        if not all(isinstance(v, str) and v for v in (form, day, acc)):
            continue
        item = {"form": form[:20], "date": day[:10], "accession": acc}
        if (
            isinstance(doc, str)
            and re.fullmatch(r"[\w.\-]{1,120}", doc)
            and re.fullmatch(r"[\d-]{10,24}", acc)
        ):
            item["url"] = ARCHIVE.format(cik=cik, acc=acc.replace("-", ""), doc=doc)
        out.append(item)
        if len(out) >= MAX_FILINGS:
            break
    return out


async def resolve_cik(entity: Any, ctx: Any) -> tuple[str, dict[str, Any]]:
    """CIK de la empresa: el de la propiedad `cik` o el del conjunto de tickers (difuso)."""
    given = str(entity.properties.get("cik", "")).strip() if entity.properties else ""
    if given:
        if not CIK_RE.fullmatch(given):
            raise SourceError(f"{given!r} no es un CIK (hasta 10 dígitos)")
        return f"{int(given):010d}", {}
    name = entity_name(entity)
    hits = await ctx.datasets.search(
        DATASET, name, kind="organization", limit=5, min_score=check_min_score(ctx)
    )
    if not hits:
        ctx.log(
            "info",
            f"«{name}» no está en la lista de empresas de la SEC (umbral {check_min_score(ctx)})",
        )
        return "", {}
    best = hits[0]
    tied = [h for h in hits if h.score == best.score and h.key != best.key]
    if tied:
        ctx.log(
            "warning",
            f"{len(tied) + 1} empresas de la SEC puntúan {best.score}; "
            f"se usa {best.name} (CIK {best.key})",
        )
    return best.key, {"sec_match": best.name, "sec_match_score": best.score}


@transform(
    id="registries.sec.organization",
    active=False,
    input=["rastro.Organization", "rastro.Company"],
    outputs=["rastro.Organization", "rastro.Company"],
    version="1.0.0",
    source="SEC EDGAR (data.sec.gov)",
    source_id="sec",
    display_name="Empresa en la SEC (EDGAR)",
    description=(
        "CIK, tickers, bolsa, código SIC y las últimas 20 presentaciones de una empresa que "
        "cotiza en "
        "EE. UU. El nombre se busca en la lista de empresas de la SEC con umbral 90. Exige "
        "RASTRO_CONTACT_EMAIL (la SEC pide un User-Agent con contacto)."
    ),
    settings={"min_score": {"type": "integer", "default": 90}},
    datasets=[DATASET],
    rate_limit="10/s",
    cache_ttl=86400,
    personal_data=False,
    timeout=60,
)
async def sec_organization(entity: Any, ctx: Any) -> list[Any]:
    cik, match = await resolve_cik(entity, ctx)
    if not cik:
        return []
    data = await get_json(
        ctx,
        SUBMISSIONS.format(cik=cik),
        source="sec",
        headers={"Accept": "application/json"},
        errors=ERRORS,
    )
    if not isinstance(data, dict):
        raise SourceError("la SEC devolvió una respuesta inesperada")
    tickers = [t for t in data.get("tickers") or [] if isinstance(t, str)][:20]
    exchanges = [e for e in data.get("exchanges") or [] if isinstance(e, str)][:20]
    props = compact(
        {
            **match,
            "cik": cik,
            "sec_name": data.get("name") if isinstance(data.get("name"), str) else None,
            "tickers": tickers,
            "exchanges": exchanges,
            "sic": str(data.get("sic") or ""),
            "sic_description": data.get("sicDescription"),
            "state_of_incorporation": data.get("stateOfIncorporation"),
            "fiscal_year_end": data.get("fiscalYearEnd"),
            "recent_filings": recent_filings(data, int(cik)),
        }
    )
    return [ctx.entity(entity.type_id, entity.value, properties=props)]
