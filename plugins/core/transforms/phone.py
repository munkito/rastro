"""Teléfono → país, tipo de línea, operador original y formatos (con `phonenumbers`).

Local: no sale a la red. Devuelve la propia entrada con propiedades nuevas, que se funden con ella.
El operador es el que tenía asignado el rango: con la portabilidad, puede no ser el actual.
"""

from typing import Any

import phonenumbers
from phonenumbers import PhoneNumberFormat, PhoneNumberType, carrier, geocoder

from rastro_sdk import transform

from ._common import SourceError

DEFAULT_REGION = "ES"  # el mismo que usa la normalización del grafo
TYPES = {
    PhoneNumberType.MOBILE: "mobile",
    PhoneNumberType.FIXED_LINE: "fixed_line",
    PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_line_or_mobile",
    PhoneNumberType.TOLL_FREE: "toll_free",
    PhoneNumberType.PREMIUM_RATE: "premium_rate",
    PhoneNumberType.SHARED_COST: "shared_cost",
    PhoneNumberType.VOIP: "voip",
    PhoneNumberType.PERSONAL_NUMBER: "personal",
    PhoneNumberType.PAGER: "pager",
    PhoneNumberType.UAN: "uan",
    PhoneNumberType.VOICEMAIL: "voicemail",
}


@transform(
    id="core.phone.parse",
    active=False,
    input="rastro.PhoneNumber",
    outputs=["rastro.PhoneNumber"],
    version="1.0.0",
    source="Local (libphonenumber)",
    display_name="Datos del teléfono",
    description="País, tipo de línea, operador original y formatos, sin consultar a nadie.",
    personal_data=True,
    cache_ttl=0,
)
async def phone_parse(entity: Any, ctx: Any) -> list[Any]:
    raw = entity.value.strip()
    try:
        number = phonenumbers.parse(raw[:64], DEFAULT_REGION)
    except phonenumbers.NumberParseException:
        raise SourceError(f"{raw!r} no es un teléfono") from None
    if not phonenumbers.is_possible_number(number):
        raise SourceError(f"{raw!r} no es un teléfono posible")
    region = phonenumbers.region_code_for_number(number) or ""
    props = {
        "country_code": region,
        "country": geocoder.country_name_for_number(number, "es"),
        "line_type": TYPES.get(phonenumbers.number_type(number), "unknown"),
        "carrier_original": carrier.name_for_number(number, "es"),
        "valid": phonenumbers.is_valid_number(number),
        "e164": phonenumbers.format_number(number, PhoneNumberFormat.E164),
        "international": phonenumbers.format_number(number, PhoneNumberFormat.INTERNATIONAL),
        "national": phonenumbers.format_number(number, PhoneNumberFormat.NATIONAL),
    }
    return [ctx.entity("rastro.PhoneNumber", entity.value, properties=props)]
