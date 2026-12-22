"""Analizador del catálogo CISA KEV (JSON). Función pura: lee el fichero y entrega registros.

Campos del feed: cveID, vendorProject, product, vulnerabilityName, dateAdded, dueDate,
knownRansomwareCampaignUse ("Known"/"Unknown"). Un registro sin `cveID` válido se salta; lo
que falte en los demás se omite en `data`, nunca se inventa.
"""

import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from rastro_sdk.datasets import DatasetRecordIn

CVE_RE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}")
FIELDS = {
    "dateAdded": "added",
    "dueDate": "due",
    "vendorProject": "vendor",
    "product": "product",
    "vulnerabilityName": "title",
}


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    for path in files.values():
        try:
            doc = json.loads(Path(path).read_bytes())
        except ValueError:
            raise ValueError("el catálogo KEV no es JSON válido") from None
        items = doc.get("vulnerabilities") if isinstance(doc, dict) else None
        if not isinstance(items, list):
            raise ValueError("el catálogo KEV no tiene la lista «vulnerabilities»")
        seen: set[str] = set()
        for item in items:
            rec = _record(item)
            if rec is not None and rec.key not in seen:
                seen.add(rec.key)
                yield rec


def _record(item: Any) -> DatasetRecordIn | None:
    if not isinstance(item, dict):
        return None
    cve = str(item.get("cveID") or "").strip().upper()
    if not CVE_RE.fullmatch(cve):
        return None
    data: dict[str, Any] = {
        out: str(item[src])[:300] for src, out in FIELDS.items() if item.get(src)
    }
    data["ransomware"] = str(item.get("knownRansomwareCampaignUse", "")).lower() == "known"
    return DatasetRecordIn(key=cve, name=cve, kind="other", data=data)
