"""Servicios y certificados de una IP según Censys Platform API v3 (token personal, una petición).

`GET /v3/global/asset/host/{ip}` con `Authorization: Bearer`. La API v2 se retira en 2026: solo
v3. La forma exacta de la respuesta (`result.resource.services[]`) no se ha probado en real.
"""

from typing import Any

from rastro_sdk import transform

from ._common import (
    MAX_OUT,
    as_dict,
    call,
    ip_target,
    name,
    require_key,
    rows,
    service_entities,
    text,
)
from ._meta import IP_INPUT, common

BASE = "https://api.platform.censys.io/v3/global/asset/host"
DISCLAIMER = (
    "Censys Platform: el plan gratuito (Free) tiene funciones y cuota limitadas y su uso "
    "comercial exige un plan de pago; la API v2 está retirada y solo se usa la v3."
)
MAX_CERTS = 10


def _certificate(ctx: Any, service: dict[str, Any]) -> Any | None:
    cert = as_dict(service.get("cert") or service.get("certificate"))
    fp = cert.get("fingerprint_sha256") or cert.get("fingerprint")
    fp = fp.strip().lower() if isinstance(fp, str) else ""
    if not (len(fp) == 64 and all(c in "0123456789abcdef" for c in fp)):
        return None
    parsed = as_dict(cert.get("parsed"))
    props = {
        "fingerprint": fp,
        "subject": text(parsed.get("subject_dn"), 200),
        "issuer": text(parsed.get("issuer_dn"), 200),
    }
    return ctx.entity(
        "rastro.Certificate",
        fp,
        link_label="certificado",
        properties={k: v for k, v in props.items() if v},
    )


@transform(
    id="exposure.censys.host",
    input=IP_INPUT,
    outputs=["rastro.Port", "rastro.Service", "rastro.Certificate"],
    display_name="Servicios y certificados de la IP (Censys)",
    description=(
        "Puertos, servicios y certificados de la IP según Censys Platform API v3. Hasta 50 "
        "resultados. La forma de la respuesta no está verificada en real."
    ),
    **common("Censys", "censys", "1/s", DISCLAIMER),
)
async def host(entity: Any, ctx: Any) -> list[Any]:
    ip = ip_target(entity)
    data = await call(
        ctx,
        "GET",
        f"{BASE}/{ip}",
        source="censys",
        label="Censys",
        headers={
            "Authorization": f"Bearer {require_key(ctx, 'Censys')}",
            "Accept": "application/json",
        },
    )
    if data is None:
        ctx.log("info", f"Censys no tiene información de {ip}")
        return []
    resource = as_dict(as_dict(data.get("result")).get("resource"))
    services = rows(resource.get("services"))
    found = []
    certs: dict[str, Any] = {}
    for svc in services:
        transport = svc.get("transport_protocol")
        found.append(
            {
                "port": svc.get("port"),
                "proto": transport.lower() if isinstance(transport, str) else "tcp",
                "product": name(svc.get("protocol") or svc.get("service_name")),
            }
        )
        if (cert := _certificate(ctx, svc)) is not None and len(certs) < MAX_CERTS:
            certs.setdefault(cert.value, cert)
    out = service_entities(ctx, found) + list(certs.values())
    return out[: max(0, min(int(ctx.limit), MAX_OUT))]
