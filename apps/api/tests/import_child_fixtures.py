"""Paquete de prueba con un importador hostil (F8-07): su comportamiento lo elige el contenido del
fichero. Vive en una carpeta de paquetes temporal, como los de `dataset_fixtures`: no hay ningún
gancho en el código de producción."""

from pathlib import Path

import yaml

IMPORTER = """
import math
import time

from rastro_sdk.formats import (
    ParsedEntity, ParsedGraph, ParsedLink, Preview, Skipped, importer,
)
from rastro_sdk.read_errors import FormatError


@importer(id="ftest.hostil", display_name="Hostil", extensions=[".hostil"])
def parse(src):
    what = src.data.split(b"\\n", 1)[0].decode()
    if what == "hang":
        while True:
            time.sleep(0.05)
    if what == "spin":
        while True:
            pass
    if what == "oom":
        hog = []
        while True:
            hog.append(bytearray(64 * 1024 * 1024))
    if what == "crash":
        raise KeyError("valor secreto del fichero")
    if what == "format":
        raise FormatError("zip_bomb", "El fichero se descomprime en demasiado")
    if what == "noise":
        while True:
            print("x" * 4096)
    out = ParsedGraph(warnings=["aviso"], skipped=[Skipped(row=3, reason="mal")])
    out.entities.append(
        ParsedEntity(ref="a", type_id="rastro.Domain", value="a.example", x=math.nan,
                     properties={"n": 1, "f": 1.5, "l": [1, "x"]}, row=1, bookmark="red")
    )
    out.entities.append(ParsedEntity(ref="b", type_id="rastro.Domain", value="b.example"))
    out.links.append(ParsedLink(source="a", target="b", label="ab", count=3))
    out.evidences["0" * 64] = b"\\x00\\xffcuerpo"
    out.types_schema.append({"id": "x.Tipo"})
    return out


@parse.preview
def preview(src):
    what = src.data.split(b"\\n", 1)[0].decode()
    if what == "hang":
        while True:
            time.sleep(0.05)
    if what == "oom":
        hog = []
        while True:
            hog.append(bytearray(64 * 1024 * 1024))
    if what == "crash":
        raise KeyError("valor secreto del fichero")
    if what == "format":
        raise FormatError("zip_bomb", "El fichero se descomprime en demasiado")
    if what == "huge":
        return Preview(columns=["a"], rows=[["x" * 1000]] * 20000)
    return Preview(columns=["a", "b"], rows=[["1", "2"]], sheets=["h"], sheet="h")
"""


def write_format_package(root: Path) -> Path:
    path = root / "ftest"
    (path / "formats").mkdir(parents=True)
    (path / "formats" / "__init__.py").write_text("")
    (path / "formats" / "hostil.py").write_text(IMPORTER)
    manifest = {
        "id": "ftest",
        "version": "0.1.0",
        "contract": 1,
        "name": "Importador hostil de prueba",
        "author": "Rastro",
        "license": "MIT",
        "depends": [],
        "formats": ["formats/hostil.py"],
    }
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return root
