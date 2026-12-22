"""Ayudas de las pruebas de integración del paquete `sanctions` (F6b-1 · E5).

Sirve los ficheros de ejemplo del paquete (nombres inventados, estructura real) por las URL de
`package.yaml` con `respx`, como las sirven las fuentes reales: OFAC y la ONU contestan 302 a una
URL firmada de otro host, y la UE lleva el token público en la URL.
"""

from pathlib import Path

import respx

from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from tests.transform_fixtures import ROOT

FIXTURES = ROOT / "sanctions" / "tests" / "fixtures"
IDS = ("sanctions.eu_fsf", "sanctions.ofac_sdn", "sanctions.ofac_cons", "sanctions.un_sc")
FILES = {
    "sanctions.eu_fsf": "eu_fsf.xml",
    "sanctions.ofac_sdn": "ofac_sdn.xml",
    "sanctions.ofac_cons": "ofac_cons.xml",
    "sanctions.un_sc": "un_sc.xml",
}
SIGNED = {
    "sanctions.ofac_sdn": "https://sls-signed.s3.amazonaws.example/exports/SDN.XML?X-Amz-Signature=abc",
    "sanctions.ofac_cons": "https://sls-signed.s3.amazonaws.example/exports/CONS.XML?X-Amz-Signature=def",
    "sanctions.un_sc": "https://unsc-signed.blob.core.windows.example/consolidated.xml?sig=ghi",
}


def registry() -> DatasetRegistry:
    return load_dataset_registry(ROOT)


def url_of(reg: DatasetRegistry, dataset_id: str) -> str:
    entry = reg.get(dataset_id)
    assert entry is not None
    return entry.spec.urls[0]


def serve(
    mock: respx.MockRouter,
    reg: DatasetRegistry,
    dataset_id: str,
    body: bytes | Path | None = None,
    *,
    status: int = 200,
) -> None:
    """Responde la URL del conjunto (por redirección si la fuente real la hace)."""
    if isinstance(body, Path):
        body = body.read_bytes()
    if body is None:
        body = (FIXTURES / FILES[dataset_id]).read_bytes()
    url = url_of(reg, dataset_id)
    if status != 200:
        mock.get(url).respond(status)
    elif dataset_id in SIGNED:
        mock.get(url).respond(302, headers={"Location": SIGNED[dataset_id]})
        mock.get(SIGNED[dataset_id]).respond(200, content=body)
    else:
        mock.get(url).respond(200, content=body)
