"""Dominio → correos y personas (Hunter.io domain-search) y verificación de un correo.

Hunter está en Francia (UE) y quien usa su API responde del tratamiento. Minimización: de cada
resultado solo se guardan el correo, la confianza, el tipo, el cargo, el estado de verificación
y el **número** de fuentes. Nunca el teléfono, el LinkedIn, el Twitter ni las URL de las fuentes:
ni en entidades ni en `ctx.raw` (recibe solo el resumen). La clave va en `X-API-KEY`.
"""

from typing import Any

from rastro_sdk import transform

from ._common import (
    SourceError,
    body_json,
    call,
    dict_rows,
    domain,
    email,
    number,
    record,
    require_key,
    text,
)

BASE = "https://api.hunter.io/v2"
LABEL = "Hunter"
MAX_LIMIT = 100
VERIFY_STATUS = {"valid", "invalid", "accept_all", "webmail", "disposable", "unknown"}
TYPES = {"personal", "generic"}
DISCLAIMER = (
    "El dominio (o el correo, al verificar) se envía a Hunter.io, un tercero con sede en Francia "
    "(UE); quien usa su API es responsable del tratamiento de los datos personales que obtiene. "
    "La búsqueda gasta 1 crédito cada 10 correos y la verificación 0,5 (50 créditos al mes en el "
    "plan gratis). Se guardan correo, nombre, cargo, confianza, tipo y estado de verificación; "
    "nunca teléfono, LinkedIn, Twitter ni las URL de las fuentes."
)


def _row(item: dict[str, Any]) -> dict[str, Any] | None:
    addr = email(item.get("value"))
    if addr is None:
        return None
    sources = item.get("sources")
    verification = item.get("verification")
    status = text(verification.get("status"), 20) if isinstance(verification, dict) else None
    kind = text(item.get("type"), 20)
    name = " ".join(
        p for p in (text(item.get("first_name"), 60), text(item.get("last_name"), 60)) if p
    )
    props = {
        "confidence": number(item.get("confidence")),
        "type": kind if kind in TYPES else None,
        "position": text(item.get("position"), 120),
        "sources_count": len(sources) if isinstance(sources, list) else 0,
        "verification_status": status if status in VERIFY_STATUS else None,
    }
    return {
        "email": addr,
        "name": name or None,
        "props": {k: v for k, v in props.items() if v is not None},
    }


@transform(
    id="contacts.hunter.domain",
    active=False,
    input="rastro.Domain",
    outputs=["rastro.EmailAddress", "rastro.Person"],
    version="1.0.0",
    source="Hunter.io",
    source_id="hunter",
    requires_api_key="hunter",
    display_name="Correos y personas del dominio (Hunter)",
    description=(
        "Correos que Hunter.io conoce de un dominio, con la persona, el cargo y la confianza. "
        "Necesita la clave de Hunter; gasta 1 crédito cada 10 correos."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="15/s",
    cache_ttl=86400,
)
async def domain_search(entity: Any, ctx: Any) -> list[Any]:
    name = domain(entity.value)
    if name is None:
        raise SourceError("la entrada no es un nombre de dominio válido")
    key = require_key(ctx, LABEL)
    limit = max(1, min(int(ctx.limit), MAX_LIMIT))
    resp = await call(
        ctx,
        "GET",
        f"{BASE}/domain-search",
        source="hunter",
        label=LABEL,
        headers={"X-API-KEY": key},
        params={"domain": name, "limit": str(limit)},
    )
    data = body_json(resp, LABEL)
    inner = data.get("data") if isinstance(data, dict) else None
    items = dict_rows(inner.get("emails")) if isinstance(inner, dict) else []
    rows: dict[str, dict[str, Any]] = {}
    for item in items:
        row = _row(item)
        if row and row["email"] not in rows and len(rows) < limit:
            rows[row["email"]] = row
    record(ctx, list(rows.values()), f"{BASE}/domain-search?domain={{dominio}}")
    out: list[Any] = []
    for row in rows.values():
        out.append(
            ctx.entity(
                "rastro.EmailAddress",
                row["email"],
                link_label="correo de Hunter",
                properties=row["props"],
            )
        )
        if row["name"]:
            out.append(
                ctx.entity(
                    "rastro.Person",
                    row["name"],
                    link_label="persona de Hunter",
                    properties={"email": row["email"]},
                )
            )
    ctx.log("info", f"{len(rows)} correos")
    return out


@transform(
    id="contacts.hunter.verify",
    active=False,
    input="rastro.EmailAddress",
    outputs=["rastro.EmailAddress"],
    version="1.0.0",
    source="Hunter.io",
    source_id="hunter",
    requires_api_key="hunter",
    display_name="Verificar un correo (Hunter)",
    description=(
        "Estado (valid, invalid, accept_all, webmail, disposable o unknown) y puntuación de un "
        "correo según Hunter. Necesita la clave de Hunter; gasta 0,5 créditos."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="15/s",
    cache_ttl=86400,
)
async def verify(entity: Any, ctx: Any) -> list[Any]:
    addr = email(entity.value)
    if addr is None:
        raise SourceError("la entrada no es una dirección de correo válida")
    key = require_key(ctx, LABEL)
    resp = await call(
        ctx,
        "GET",
        f"{BASE}/email-verifier",
        source="hunter",
        label=LABEL,
        headers={"X-API-KEY": key},
        params={"email": addr},
        ok=(200, 202, 222),
    )
    if resp.status_code == 202:
        raise SourceError("Hunter sigue verificando el correo (202): reintenta más tarde")
    if resp.status_code == 222:
        raise SourceError("Hunter no pudo terminar la verificación (222): reintenta más tarde")
    data = body_json(resp, LABEL)
    inner = data.get("data") if isinstance(data, dict) else None
    inner = inner if isinstance(inner, dict) else {}
    status = text(inner.get("status"), 20)
    if status not in VERIFY_STATUS:
        raise SourceError("Hunter no devolvió un estado de verificación reconocible")
    props: dict[str, Any] = {"hunter_status": status}
    if (score := number(inner.get("score"))) is not None:
        props["hunter_score"] = score
    record(ctx, props, f"{BASE}/email-verifier?email={{correo}}")
    return [ctx.entity("rastro.EmailAddress", str(entity.value).strip(), properties=props)]
