"""Ficha de una vulnerabilidad según la API CVE 2.0 del NVD (NIST).

Condiciones (docs/fuentes.md): sin clave 5 peticiones cada 30 s y con clave 50; la clave va en la
cabecera `apiKey`. Devuelve la misma entidad (tipo y valor) con propiedades; el motor fusiona.
"""

import re
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, dedupe, get_json

URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CVE_RE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}", re.IGNORECASE)
# Orden de preferencia de las métricas CVSS.
METRICS = ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2")
MAX_CPE = 20


def _english(descriptions: Any) -> str:
    for d in descriptions or []:
        if isinstance(d, dict) and d.get("lang") == "en" and d.get("value"):
            return str(d["value"])
    return ""


def _cvss(metrics: Any) -> dict[str, Any]:
    if not isinstance(metrics, dict):
        return {}
    for key in METRICS:
        entries = [m for m in metrics.get(key) or [] if isinstance(m, dict)]
        if not entries:
            continue
        # Se prefiere la puntuación primaria (la del NVD) frente a la de un tercero.
        entry = next((m for m in entries if m.get("type") == "Primary"), entries[0])
        data = entry.get("cvssData")
        if not isinstance(data, dict) or data.get("baseScore") is None:
            continue
        # En CVSS 2 la severidad vive en la métrica y no en cvssData.
        severity = data.get("baseSeverity") or entry.get("baseSeverity") or ""
        return {
            "cvss_score": float(data["baseScore"]),
            "cvss_severity": str(severity),
            "cvss_vector": str(data.get("vectorString", "")),
            "cvss_version": str(data.get("version", "")),
        }
    return {}


def _cwes(weaknesses: Any) -> list[str]:
    found = [
        str(d["value"])
        for w in weaknesses or []
        if isinstance(w, dict)
        for d in w.get("description") or []
        if isinstance(d, dict) and d.get("lang") == "en" and d.get("value")
    ]
    return dedupe(found)


def _walk(nodes: Any) -> list[str]:
    out: list[str] = []
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        out += [
            str(m["criteria"])
            for m in node.get("cpeMatch") or []
            if isinstance(m, dict) and m.get("vulnerable") and m.get("criteria")
        ]
        out += _walk(node.get("children"))
    return out


def _cpes(configurations: Any) -> list[str]:
    found: list[str] = []
    for cfg in configurations or []:
        if isinstance(cfg, dict):
            found += _walk(cfg.get("nodes"))
    return dedupe(found)[:MAX_CPE]


@transform(
    id="core.nvd.cve",
    active=False,
    personal_data=False,
    input="rastro.CVE",
    outputs=["rastro.CVE"],
    version="1.0.0",
    source="NVD (NIST)",
    display_name="Ficha de la vulnerabilidad (NVD)",
    description="Descripción, puntuación CVSS, fechas, debilidades (CWE) y productos afectados.",
    optional_api_key="nvd",
    rate_limit="10/m",
    cache_ttl=604800,
)
async def nvd_cve(entity: Any, ctx: Any) -> list[Any]:
    cve_id = entity.value.strip(" ").upper()  # espacios de un pegado sí; saltos de línea no
    if not CVE_RE.fullmatch(cve_id):
        raise SourceError(f"{entity.value!r} no es un identificador CVE")
    headers = {"apiKey": ctx.api_key} if ctx.api_key else None
    data = await get_json(ctx, URL, params={"cveId": cve_id}, headers=headers)
    vulns = data.get("vulnerabilities") if isinstance(data, dict) else None
    cve = next(
        (v["cve"] for v in vulns or [] if isinstance(v, dict) and isinstance(v.get("cve"), dict)),
        None,
    )
    if cve is None:
        ctx.log("info", f"El NVD no tiene {cve_id}")
        return []
    props: dict[str, Any] = {
        "description": _english(cve.get("descriptions")),
        **_cvss(cve.get("metrics")),
        "published": str(cve.get("published", "")),
        "last_modified": str(cve.get("lastModified", "")),
        "cwe": ", ".join(_cwes(cve.get("weaknesses"))),
        "cpe": ", ".join(_cpes(cve.get("configurations"))),
        "vuln_status": str(cve.get("vulnStatus", "")),
    }
    clean = {k: v for k, v in props.items() if v != ""}
    # Las propiedades que ya declara rastro.CVE (summary, cvss) también se rellenan.
    if "description" in clean:
        clean["summary"] = clean["description"]
    if "cvss_score" in clean:
        clean["cvss"] = clean["cvss_score"]
    return [ctx.entity("rastro.CVE", cve_id, properties=clean)]
