"""Pulsedive: riesgo y amenazas de un indicador conocido.

Una única petición GET a `/api/info.php`. La clave va en el parámetro `key` de la URL (así lo
exige Pulsedive): a `ctx.raw()` solo se le pasa la URL sin ella.
"""

from typing import Any
from urllib.parse import quote

from rastro_sdk import transform

from ._common import (
    IP_TYPES,
    SourceError,
    cap,
    classify,
    compact,
    dedupe,
    dict_rows,
    request,
    require_key,
    text,
    text_list,
)

SOURCE = "pulsedive"
LABEL = "Pulsedive"
API = "https://pulsedive.com/api/info.php"
DISCLAIMER = (
    "Pulsedive: sus términos de uso no se han verificado y la clave gratuita tiene límites por "
    "minuto y por día; trátala como no comercial hasta leerlos. La clave viaja en la URL de la "
    "consulta (así lo exige Pulsedive) y cada consulta sale a Pulsedive y puede quedar "
    "registrada. Eres responsable de cumplir sus términos."
)
ACTOR_CATEGORIES = {"apt", "actor", "threat actor"}
MALWARE_CATEGORIES = {
    "malware",
    "ransomware",
    "botnet",
    "trojan",
    "rat",
    "backdoor",
    "stealer",
    "loader",
    "miner",
    "rootkit",
}


def _error_text(data: dict[str, Any]) -> str:
    return str(data.get("error", "")).lower()


@transform(
    id="threatintel.pulsedive.indicator",
    input=["rastro.Domain", "rastro.URL", *IP_TYPES],
    outputs=["rastro.Domain", "rastro.URL", *IP_TYPES, "rastro.ThreatActor", "rastro.Malware"],
    display_name="Riesgo y amenazas (Pulsedive)",
    description=(
        "Nivel de riesgo, factores de riesgo, feeds y amenazas (actores y malware) que Pulsedive "
        "asocia a un dominio, IP o URL. Una petición; necesita la clave de Pulsedive (términos "
        "sin verificar)."
    ),
    version="1.0.0",
    active=False,
    source=LABEL,
    source_id=SOURCE,
    rate_limit="20/m",
    cache_ttl=86400,
    personal_data=False,
    requires_api_key=SOURCE,
    disclaimer=DISCLAIMER,
    transform_set="threatintel.pulsedive",
)
async def pulsedive_indicator(entity: Any, ctx: Any) -> list[Any]:
    _, value = classify(entity)
    data = await request(
        ctx,
        "GET",
        API,
        source=SOURCE,
        label=LABEL,
        headers={"Accept": "application/json"},
        params={"indicator": value, "key": require_key(ctx, LABEL)},
        raw_url=f"{API}?indicator={quote(value, safe='')}",
        missing_ok=True,
    )
    if data is None:
        ctx.log("info", "Pulsedive no conoce el indicador")
        return []
    if "indicator" not in data and "error" in data:
        err = _error_text(data)
        if "not found" in err:
            ctx.log("info", "Pulsedive no conoce el indicador")
            return []
        if any(w in err for w in ("api key", "apikey", "invalid key", "unauthorized")):
            raise SourceError("clave de Pulsedive rechazada")
        raise SourceError("Pulsedive devolvió un error")
    threats = dict_rows(data.get("threats"))
    props = compact(
        {
            "pulsedive_risk": text(data.get("risk"), 32),
            "pulsedive_last_seen": text(data.get("stamp_seen"), 32),
            "pulsedive_risk_factors": text_list(
                [r.get("description") for r in dict_rows(data.get("riskfactors"))],
                limit=200,
            ),
            "pulsedive_feeds": text_list([f.get("name") for f in dict_rows(data.get("feeds"))]),
            "pulsedive_threats": text_list([t.get("name") for t in threats]),
        }
    )
    out: list[Any] = [ctx.entity(entity.type_id, entity.value, properties=props)] if props else []
    for t in dedupe(threats, key=lambda t: str(t.get("name")).lower()):
        name = text(t.get("name"), 128)
        category = (text(t.get("category"), 32) or "").lower()
        if not name:
            continue
        risk = text(t.get("risk"), 32)
        if category in ACTOR_CATEGORIES:
            etype, label = "rastro.ThreatActor", "actor (Pulsedive)"
        elif category in MALWARE_CATEGORIES:
            etype, label = "rastro.Malware", "malware (Pulsedive)"
        else:
            continue
        out.append(
            ctx.entity(
                etype,
                name,
                link_label=label,
                properties=compact({"name": name, "pulsedive_risk": risk}),
            )
        )
    return out[: cap(ctx)]
