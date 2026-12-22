"""Paquetes afectados por un CVE según OSV.dev, con la licencia del registro.

Sin clave ni límites declarados. La licencia depende de la base de datos que originó el
registro (prefijo del id); se guarda en la nota, en el enlace de cada paquete y en la
atribución de su procedencia («… · Licencia del registro: CC-BY-4.0 (GHSA-…)»).
"""

from dataclasses import replace
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, get_json, normalize_cve

URL = "https://api.osv.dev/v1/vulns/{id}"
MAX_PACKAGES = 100
MAX_RANGES = 20
# Licencia por base de datos (prefijo del id) según google.github.io/osv.dev/data (22/12/2026).
LICENSES: dict[str, str] = {
    "GHSA": "CC-BY-4.0",
    "PYSEC": "CC-BY-4.0",
    "GO": "CC-BY-4.0",
    "RUSTSEC": "CC0-1.0",
    "GSD": "CC0-1.0",
    "OSV": "CC-BY-4.0",
    "OSEC": "CC-BY-4.0",
    "DRUPAL": "MIT",
    "RLSA": "BSD",
    "RLBA": "BSD",
    "RXSA": "BSD",
    "ALSA": "MIT",
    "ALBA": "MIT",
    "ALEA": "MIT",
    "HSEC": "CC0-1.0",
    "RSEC": "Apache-2.0",
    "MAL": "Apache-2.0",
    "BIT": "Apache-2.0",
    "UBUNTU": "CC-BY-SA-4.0",
    "USN": "CC-BY-SA-4.0",
    "LSN": "CC-BY-SA-4.0",
    "EEF": "CC-BY-4.0",
    "ASB": "CC-BY-4.0",
    "PUB": "CC-BY-4.0",
    "CURL": "MIT",
    "JLSEC": "CC-BY-4.0",
    "OESA": "CC-BY-4.0",
    "RHSA": "CC-BY-4.0",
    "RHBA": "CC-BY-4.0",
    "RHEA": "CC-BY-4.0",
    "SUSE": "CC-BY-4.0",
    "OPENSUSE": "CC-BY-4.0",
    "DSA": "CC-BY-4.0",
    "DLA": "CC-BY-4.0",
    "DTSA": "CC-BY-4.0",
    "ALPINE": "CC-BY-SA-4.0",
    "CVE": "CC-BY-4.0",  # NVD y CVEListV5 convertidos
    "CGA": "CC-BY-NC-ND-4.0",  # Chainguard / Wolfi
    "V8": "Apache-2.0",
}
UNKNOWN_LICENSE = "sin verificar"


def license_for(osv_id: str) -> str:
    prefix = osv_id.split("-", 1)[0].upper()
    return LICENSES.get(prefix, UNKNOWN_LICENSE)


def _ranges(affected: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for r in affected.get("ranges") or []:
        if not isinstance(r, dict):
            continue
        intro, fixed = [], []
        for ev in r.get("events") or []:
            if isinstance(ev, dict):
                if ev.get("introduced") is not None:
                    intro.append(str(ev["introduced"]))
                if ev.get("fixed") is not None:
                    fixed.append(str(ev["fixed"]))
                if ev.get("last_affected") is not None:
                    fixed.append(f"<={ev['last_affected']}")
        text = f"{r.get('type', '')}: desde {', '.join(intro) or '?'}"
        if fixed:
            text += f" hasta {', '.join(fixed)}"
        out.append(text[:200])
    return out[:MAX_RANGES]


@transform(
    id="vulns.osv.cve",
    active=False,
    personal_data=False,
    input="rastro.CVE",
    outputs=["rastro.Package"],
    version="1.0.0",
    source="OSV.dev",
    display_name="Paquetes afectados (OSV)",
    description=(
        "Paquetes de software afectados por el CVE, con sus rangos de versiones. OSV no tiene "
        "todos los CVE ni siempre indica paquetes. La licencia varía según la base de datos."
    ),
    source_id="osv",
    rate_limit="5/s",
    cache_ttl=604800,
)
async def osv_cve(entity: Any, ctx: Any) -> list[Any]:
    cve = normalize_cve(entity.value)
    data = await get_json(ctx, URL.format(id=cve), "osv", missing_ok=True)
    if data is None:
        ctx.log("warning", f"OSV no tiene {cve}")
        return []
    if not isinstance(data, dict):
        raise SourceError("api.osv.dev devolvió una respuesta inesperada")
    osv_id = str(data.get("id") or cve)
    lic = license_for(osv_id)
    packages: dict[str, dict[str, Any]] = {}
    affected = data.get("affected")
    if affected is not None and not isinstance(affected, list):
        ctx.log("warning", f"OSV devolvió «affected» con un formato inesperado para {cve}")
        affected = []
    for aff in affected or []:
        pkg = aff.get("package") if isinstance(aff, dict) else None
        if not isinstance(pkg, dict) or not pkg.get("name") or not pkg.get("ecosystem"):
            continue
        eco, name = str(pkg["ecosystem"]), str(pkg["name"])
        entry = packages.setdefault(f"{eco}:{name}", {"ecosystem": eco, "name": name, "ranges": []})
        entry["ranges"] = [*entry["ranges"], *_ranges(aff)][:MAX_RANGES]
    if not packages:
        ctx.log("warning", f"OSV tiene {cve} pero sin paquetes por ecosistema")
        return []
    cap = min(MAX_PACKAGES, ctx.limit)
    if len(packages) > cap:
        ctx.log(
            "warning", f"{cve} afecta a {len(packages)} paquetes; se devuelven los primeros {cap}"
        )
    note = f"Licencia del registro: {lic} ({osv_id})"
    return [
        replace(
            ctx.entity(
                "rastro.Package",
                key,
                link_label="afecta a",
                properties={**p, "osv_id": osv_id, "osv_license": lic},
            ),
            note=note,
            attribution=note,  # F6b1-12: tras la atribución de OSV en la procedencia
            link_properties={"license": lic, "osv_id": osv_id},
        )
        for key, p in list(packages.items())[:cap]
    ]
