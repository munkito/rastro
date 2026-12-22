"""Pruebas de propiedades (Hypothesis) del analizador del BORME: nunca lanza y siempre es JSON."""
# ruff: noqa: E501 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

import json
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from registries_tests_helpers import dataset_module

from rastro_sdk.datasets import check_record

P = dataset_module("borme_parse")
A = dataset_module("borme_acts")

PIECES = [
    "Nombramientos", "Ceses/Dimisiones", "Reelecciones", "Revocaciones", "Constitución",
    "Cancelaciones de oficio de nombramientos", "Otros conceptos", "Ampliación de capital",
    "Representan", "Adm. Unico", "Consejero", "Apoderado", "ADM.UNICO", "Datos registrales",
    "T 1 , F 2, S 8, H M 3, I/A 1 (1.02.23)", "Capital: 3.000,00 Euros", "Domicilio",
    ". ", ": ", ";", " ", "SL", "S.L.", "ANA LOPEZ", "JOSÉ-MARÍA", "ñandú", "\x00", "\n", "​", "(", ")",
]  # fmt: skip
text = st.lists(st.sampled_from(PIECES) | st.text(max_size=12), max_size=40).map("".join)


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(title=text, body=text)
def test_parse_announcement_nunca_lanza(title: str, body: str) -> None:
    ann = P.parse_announcement(f"12 - {title}", body)
    if ann is None:
        return
    data = ann.to_dict()
    assert json.loads(json.dumps(data, ensure_ascii=False)) == data
    assert ann.company and len(ann.company) <= 512
    for act in ann.acts:
        assert act.type in {
            "constitution", "appointment", "cessation", "resignation", "reelection",
            "revocation", "appointment_cancellation", "other",
        }  # fmt: skip
        assert len(act.text) <= 1000
        for a in act.appointments:
            assert a.name and a.kind in ("person", "organization") and "\x00" not in a.name


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=300))
def test_title_nunca_lanza(raw: str) -> None:
    got = P.parse_title(raw)
    assert got is None or (got[0] >= 0 and got[1])


@settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(st.lists(st.tuples(text, text), max_size=25))
def test_ida_y_vuelta_por_xml(items: list[tuple[str, str]]) -> None:
    ps = "".join(
        f'<p class="articulo">{i + 1} - {escape(_xml_text(t))}</p>'
        f'<p class="parrafo">{escape(_xml_text(b))}</p>'
        for i, (t, b) in enumerate(items)
    )
    xml = (
        "<documento><metadatos><identificador>BORME-A-2024-1-28</identificador><titulo>X</titulo>"
        f"<fecha_publicacion>20240102</fecha_publicacion></metadatos><texto>{ps}</texto></documento>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "p.xml"
        path.write_text(xml, encoding="utf-8")
        recs = list(A.parse({"u": path}, {}, None))
    assert len(recs) <= len(items)
    keys = [r.key for r in recs]
    assert len(set(keys)) == len(keys)
    assert all(check_record(r) is None for r in recs)


def _xml_text(raw: str) -> str:
    """Los controles C0 no son XML 1.0 válido: el fichero real nunca los trae."""
    return "".join(c for c in raw if c >= " " or c in "\n\t")
