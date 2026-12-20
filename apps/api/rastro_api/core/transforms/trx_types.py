"""Equivalencias de tipos entre TRX y Rastro (F6 · E4, docs/SYSTEM_DESIGN.md §TRX).

Compatibilidad de protocolo: los identificadores `maltego.*` son los nombres de tipo del formato
de cable TRX y solo aparecen en el adaptador (`trx_*.py`) y sus pruebas.

- Entrante (respuesta TRX → Rastro): un tipo de la tabla pasa a su `rastro.*`; uno desconocido
  se convierte en `rastro.Phrase` con el tipo original en la propiedad `trx_type`.
- Saliente (entidad de entrada → petición TRX): la inversa de la tabla más unas equivalencias de
  subtipos (`rastro.MD5Hash` → `maltego.Hash`…). Un tipo sin equivalencia sale como
  `maltego.Phrase` con el tipo de Rastro en el campo `rastro_type`: un servidor TRX acepta casi
  siempre una frase y así sabe de qué se trataba.
"""

from collections.abc import Container

UNKNOWN_TYPE_PROPERTY = "trx_type"
OUTGOING_TYPE_FIELD = "rastro_type"
FALLBACK_RASTRO = "rastro.Phrase"
FALLBACK_TRX = "maltego.Phrase"
MAX_TRX_TYPE_CHARS = 200

# TRX → Rastro (solo tipos de Rastro que existen en plugins/core/entities).
TRX_TO_RASTRO: dict[str, str] = {
    f"maltego.{name}": f"rastro.{name}"
    for name in (
        "AS",
        "Alias",
        "Banner",
        "Company",
        "DNSName",
        "Device",
        "Document",
        "Domain",
        "EmailAddress",
        "File",
        "Hash",
        "IPv4Address",
        "IPv6Address",
        "Image",
        "Location",
        "MXRecord",
        "NSRecord",
        "Netblock",
        "Organization",
        "Person",
        "PhoneNumber",
        "Phrase",
        "Port",
        "Service",
        "URL",
        "Website",
    )
}

# Rastro → TRX: la inversa de la tabla y los subtipos que en TRX no tienen tipo propio.
RASTRO_TO_TRX: dict[str, str] = {
    **{r: t for t, r in TRX_TO_RASTRO.items()},
    "rastro.MD5Hash": "maltego.Hash",
    "rastro.SHA1Hash": "maltego.Hash",
    "rastro.SHA256Hash": "maltego.Hash",
    "rastro.Username": "maltego.Alias",
    "rastro.Computer": "maltego.Device",
    "rastro.MobilePhone": "maltego.Device",
    "rastro.Address": "maltego.Location",
    "rastro.Country": "maltego.Location",
}


def to_rastro(trx_type: str, catalog: Container[str] | None = None) -> tuple[str, dict[str, str]]:
    """(tipo de Rastro, propiedades extra). Desconocido → Frase con `trx_type`.

    Con `catalog`, un tipo de la tabla que no esté en el catálogo también cae a Frase."""
    mapped = TRX_TO_RASTRO.get(trx_type)
    if mapped is not None and (catalog is None or mapped in catalog):
        return mapped, {}
    return FALLBACK_RASTRO, {UNKNOWN_TYPE_PROPERTY: trx_type[:MAX_TRX_TYPE_CHARS]}


def to_trx(rastro_type: str) -> tuple[str, dict[str, str]]:
    """(tipo TRX, campos extra). Sin equivalencia → `maltego.Phrase` con `rastro_type`."""
    mapped = RASTRO_TO_TRX.get(rastro_type)
    if mapped is not None:
        return mapped, {}
    return FALLBACK_TRX, {OUTGOING_TYPE_FIELD: rastro_type}
