"""Escaneo de F8 (F27): el esquema de tipos de un `.rastro` se lee sin alias YAML (una bomba de
alias se expandía en el hijo y llegaba entera al worker) y la exportación no los escribe."""

import yaml
from fmt_helpers import exporter, importer, read_zip, sample_graph, src
from test_rastro_security import rebuilt

from rastro_sdk.formats import ExportGraph

W = exporter("core.rastro").write
P = importer("core.rastro").parse

BOMB = b"""a: &a ["x","x","x","x","x","x","x","x","x","x"]
b: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a,*a]
c: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b,*b]
d: &d [*c,*c,*c,*c,*c,*c,*c,*c,*c,*c]
e: [*d,*d,*d,*d,*d,*d,*d,*d,*d,*d]
"""


def test_un_esquema_con_alias_se_ignora_sin_expandirlo() -> None:
    files = read_zip(W(sample_graph()))
    files["entities-schema.yaml"] = b"- " + BOMB.replace(b"\n", b"\n  ")
    got = P(src(rebuilt(files), "x.rastro"))
    assert got.types_schema == []
    assert any("entities-schema.yaml" in w for w in got.warnings)
    assert got.entities  # el resto del fichero sí entra


def test_un_alias_pequeno_tambien_se_rechaza() -> None:
    files = read_zip(W(sample_graph()))
    files["entities-schema.yaml"] = b"- &t {id: x.T}\n- *t\n"
    assert P(src(rebuilt(files), "x.rastro")).types_schema == []


def test_la_exportacion_no_escribe_alias_y_vuelve_a_entrar() -> None:
    g = sample_graph()
    shared = {"kind": "text"}
    types = {"x.A": {"id": "x.A", "p": shared}, "x.B": {"id": "x.B", "p": shared}}
    g2 = ExportGraph(**{**g.__dict__, "types": types})
    body = read_zip(W(g2))["entities-schema.yaml"]
    assert b"&" not in body and b"*" not in body
    assert yaml.safe_load(body) == sorted(types.values(), key=lambda t: t["id"])
    assert {t["id"] for t in P(src(W(g2), "x.rastro")).types_schema} == {"x.A", "x.B"}
