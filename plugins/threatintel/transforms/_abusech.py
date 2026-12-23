"""Piezas comunes de las tres API de abuse.ch (URLhaus, ThreatFox y MalwareBazaar).

Una sola clave `Auth-Key` (auth.abuse.ch) vale para las tres; viaja solo en la cabecera.
"""

from typing import Any

from ._common import SourceError, request, require_key

SOURCE = "abusech"
LABEL = "abuse.ch"
DISCLAIMER = (
    "abuse.ch (URLhaus, ThreatFox y MalwareBazaar) es gratuito solo para uso sin ánimo de lucro y "
    "con uso razonable: sin recolección masiva y sin redistribución comercial. Cada consulta sale "
    "a abuse.ch con tu clave Auth-Key y puede quedar registrada. Eres responsable de cumplir sus "
    "términos."
)
COMMON: dict[str, Any] = {
    "version": "1.0.0",
    "active": False,
    "source": "abuse.ch",
    "source_id": SOURCE,
    "rate_limit": "2/s",
    "cache_ttl": 86400,
    "personal_data": False,
    "requires_api_key": SOURCE,
    "disclaimer": DISCLAIMER,
}
ERRORS = {
    "illegal_search_term": "abuse.ch no acepta ese término de búsqueda",
    "illegal_hash": "abuse.ch no acepta ese hash",
    "invalid_host": "abuse.ch no acepta ese host",
    "invalid_url": "abuse.ch no acepta esa URL",
}


def headers(ctx: Any) -> dict[str, str]:
    return {"Auth-Key": require_key(ctx, LABEL), "Accept": "application/json"}


async def call(
    ctx: Any,
    url: str,
    *,
    form: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """POST a la API; devuelve el objeto JSON o lanza `SourceError`/`QuotaExhausted`."""
    data = await request(
        ctx,
        "POST",
        url,
        source=SOURCE,
        label=LABEL,
        headers=headers(ctx),
        form=form,
        json_body=json_body,
    )
    assert data is not None  # sin `missing_ok`, un 404 ya es un error
    return data


def status_of(data: dict[str, Any]) -> str:
    """`query_status` de la respuesta; cualquier error propio de abuse.ch se dice con texto fijo."""
    status = data.get("query_status")
    if not isinstance(status, str):
        raise SourceError("abuse.ch devolvió una respuesta inesperada")
    if status in ERRORS:
        raise SourceError(ERRORS[status])
    return status
