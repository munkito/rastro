"""Asistente CSV/XLSX: vista previa y mapeo de columnas a entidades, propiedades y enlaces."""

import io
from typing import Any

import pytest
from fmt_helpers import importer, src
from openpyxl import Workbook

from rastro_sdk.safe_io import FormatError

SPEC = importer("core.table")
CSV = (
    b"dominio,registrador,ip,nota\na.example,ACME,1.1.1.1,x\n"
    b"b.example,,2.2.2.2,y\n,ACME,3.3.3.3,z\n"
)
MAPPING: dict[str, Any] = {
    "header": True,
    "columns": [
        {"index": 0, "role": "entity", "type_id": "rastro.Domain"},
        {"index": 1, "role": "property", "of": 0, "name": "registrar"},
        {"index": 2, "role": "entity", "type_id": "rastro.IPv4Address"},
        {"index": 3, "role": "ignore"},
    ],
    "links": [{"source": 0, "target": 2, "label": "resuelve a"}],
}


def xlsx(sheets: dict[str, list[list[Any]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse(data: bytes, mapping: Any, name: str = "x.csv", **opts: Any) -> Any:
    return SPEC.parse(src(data, name, mapping=mapping, options=opts))


def test_declaracion() -> None:
    assert SPEC.extensions == (".csv", ".tsv", ".txt", ".xlsx") and SPEC.needs_mapping
    assert SPEC.preview_func is not None


def test_vista_previa_con_cabecera() -> None:
    pv = SPEC.preview_func(src(CSV, "x.csv"))  # type: ignore[misc]
    assert pv.columns == ["dominio", "registrador", "ip", "nota"]
    assert len(pv.rows) == 3 and pv.rows[0] == ["a.example", "ACME", "1.1.1.1", "x"]
    assert pv.sheets == [] and pv.sheet is None and pv.suggested == {}


def test_vista_previa_sin_cabecera_y_recorte() -> None:
    data = "\n".join(f"{i},v{i}" for i in range(50)).encode()
    pv = SPEC.preview_func(src(data, "x.csv", options={"header": False}))  # type: ignore[misc]
    assert pv.columns == ["Columna 1", "Columna 2"] and len(pv.rows) == 20
    assert pv.rows[0] == ["0", "v0"]
    pv = SPEC.preview_func(src(data, "x.csv"))  # type: ignore[misc]
    assert pv.columns == ["0", "v0"] and len(pv.rows) == 20 and pv.rows[0] == ["1", "v1"]


def test_mapeo_crea_entidades_propiedades_y_enlaces() -> None:
    g = parse(CSV, MAPPING)
    got = [(e.ref, e.type_id, e.value, e.properties, e.row) for e in g.entities]
    assert got == [
        ("r2c0", "rastro.Domain", "a.example", {"registrar": "ACME"}, 2),
        ("r2c2", "rastro.IPv4Address", "1.1.1.1", {}, 2),
        ("r3c0", "rastro.Domain", "b.example", {}, 3),
        ("r3c2", "rastro.IPv4Address", "2.2.2.2", {}, 3),
        ("r4c2", "rastro.IPv4Address", "3.3.3.3", {}, 4),
    ]
    assert [(ln.source, ln.target, ln.label) for ln in g.links] == [
        ("r2c0", "r2c2", "resuelve a"),
        ("r3c0", "r3c2", "resuelve a"),
    ]
    assert not g.skipped


def test_sin_cabecera_las_filas_empiezan_en_1() -> None:
    m = {**MAPPING, "header": False, "links": []}
    g = parse(b"a.example,ACME,1.1.1.1,x\n", m)
    assert g.entities[0].row == 1


def test_latin1_y_punto_y_coma() -> None:
    data = "nombre;ciudad\nJosé;Málaga\nÁngel;Cádiz\n".encode("latin-1")
    m = {
        "columns": [
            {"index": 0, "role": "entity", "type_id": "rastro.Person"},
            {"index": 1, "role": "property", "of": 0, "name": "ciudad"},
        ]
    }
    g = parse(data, m)
    assert [(e.value, e.properties) for e in g.entities] == [
        ("José", {"ciudad": "Málaga"}),
        ("Ángel", {"ciudad": "Cádiz"}),
    ]
    assert SPEC.preview_func(src(data, "x.csv")).columns == ["nombre", "ciudad"]  # type: ignore[misc]


def test_xlsx_con_dos_hojas() -> None:
    data = xlsx(
        {"Hoja1": [["d", "n"], ["uno.example", 1]], "Datos": [["d", "n"], ["dos.example", 7]]}
    )
    pv = SPEC.preview_func(src(data, "x.xlsx"))  # type: ignore[misc]
    assert pv.sheets == ["Hoja1", "Datos"] and pv.sheet == "Hoja1" and pv.columns == ["d", "n"]
    pv = SPEC.preview_func(src(data, "x.xlsx", options={"sheet": "Datos"}))  # type: ignore[misc]
    assert pv.sheet == "Datos" and pv.rows == [["dos.example", "7"]]
    m = {
        "columns": [
            {"index": 0, "role": "entity", "type_id": "rastro.Domain"},
            {"index": 1, "role": "property", "of": 0, "name": "n"},
        ]
    }
    assert parse(data, m, "x.xlsx").entities[0].properties == {"n": "1"}
    g = parse(data, {**m, "sheet": "Datos"}, "x.xlsx")
    assert [(e.value, e.properties) for e in g.entities] == [("dos.example", {"n": "7"})]
    with pytest.raises(FormatError) as exc:
        parse(data, {**m, "sheet": "No"}, "x.xlsx")
    assert exc.value.code == "sheet_missing"


def col(**kw: Any) -> dict[str, Any]:
    return {"role": "entity", "type_id": "rastro.Domain", **kw}


@pytest.mark.parametrize(
    "mapping",
    [
        None,
        [],
        {"columns": "x"},
        {"columns": []},
        {"columns": [col(index=9)]},
        {"columns": [col(index=-1)]},
        {"columns": [col(index="0")]},
        {"columns": [col(index=True)]},
        {"columns": [col(index=0), col(index=0)]},
        {"columns": [{"index": 0, "role": "otro"}]},
        {"columns": [{"index": 0, "role": "entity"}]},
        {"columns": [col(index=0), {"index": 1, "role": "property", "of": 2, "name": "a"}]},
        {"columns": [col(index=0), {"index": 1, "role": "property", "of": 1, "name": "a"}]},
        {"columns": [col(index=0), {"index": 1, "role": "property", "of": 0}]},
        {
            "columns": [col(index=0), {"index": 1, "role": "ignore"}],
            "links": [{"source": 0, "target": 1}],
        },
        {"columns": [col(index=0)], "links": [{"source": 0, "target": 5}]},
        {"columns": [col(index=0)], "links": "x"},
        {"columns": [col(index=0)], "header": "si"},
    ],
)
def test_mapeos_invalidos(mapping: Any) -> None:
    with pytest.raises(FormatError) as exc:
        parse(CSV, mapping)
    assert exc.value.code == "bad_mapping"


def test_demasiadas_columnas_o_enlaces() -> None:
    wide = ",".join(f"c{i}" for i in range(1001)) + "\n"
    with pytest.raises(FormatError) as exc:
        parse(wide.encode(), {"columns": [col(index=0)]})
    assert exc.value.code == "too_many_columns"
    many = {"columns": [col(index=0), col(index=1)], "links": [{"source": 0, "target": 1}] * 1001}
    with pytest.raises(FormatError) as exc:
        parse(CSV, many)
    assert exc.value.code == "bad_mapping"


def test_filas_cortas_y_vacias() -> None:
    g = parse(b"a,b\nuno\n\n,dos\n", {"columns": [col(index=0), col(index=1)]})
    assert [e.value for e in g.entities] == ["uno", "dos"]


def test_csv_hostil_es_error_de_formato() -> None:
    with pytest.raises(FormatError):
        parse(b"a,b\n" + b"x" * 40000 + b",y\n", {"columns": [col(index=0)]})
    bomb = xlsx({"H": [["a"]]})
    with pytest.raises(FormatError):
        parse(bomb[:50], {"columns": [col(index=0)]}, "x.xlsx")


# --- Auditoría de F4a (F2): el mapeo no multiplica el trabajo ni crea entidades sin tope ---------


def test_tope_de_entidades_al_leer(monkeypatch: pytest.MonkeyPatch) -> None:
    import rastro_sdk.formats as formats

    monkeypatch.setattr(formats, "MAX_PARSED_ENTITIES", 4)
    rows = b"a,b\n" + b"".join(f"x{i}.example,y{i}.example\n".encode() for i in range(3))
    mapping = {
        "header": True,
        "columns": [
            {"index": 0, "role": "entity", "type_id": "rastro.Domain"},
            {"index": 1, "role": "entity", "type_id": "rastro.Domain"},
        ],
        "links": [],
    }
    with pytest.raises(FormatError) as exc:
        parse(rows, mapping)
    assert exc.value.code == "too_many_items"


def test_tope_de_enlaces_al_leer(monkeypatch: pytest.MonkeyPatch) -> None:
    import rastro_sdk.formats as formats

    monkeypatch.setattr(formats, "MAX_PARSED_LINKS", 1)
    with pytest.raises(FormatError) as exc:
        parse(CSV, MAPPING)
    assert exc.value.code == "too_many_items"


def test_muchas_columnas_de_propiedad_van_a_su_entidad() -> None:
    """500 entidades y 500 propiedades por fila: cada propiedad va a la suya."""
    n = 500
    head = ",".join(f"c{i}" for i in range(2 * n)).encode()
    row = ",".join([f"d{i}.example" for i in range(n)] + [f"p{i}" for i in range(n)]).encode()
    cols = [{"index": i, "role": "entity", "type_id": "rastro.Domain"} for i in range(n)]
    cols += [{"index": n + i, "role": "property", "of": i, "name": f"p{i}"} for i in range(n)]
    out = parse(head + b"\n" + row + b"\n", {"header": True, "columns": cols, "links": []})
    assert len(out.entities) == n
    assert all(e.properties == {f"p{i}": f"p{i}"} for i, e in enumerate(out.entities))
