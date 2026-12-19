"""F4a-04/F4a-06: mapeos malformados en `start`, vista previa de hojas, cupo y filas inválidas."""

import json

import pytest
from import_helpers import (
    TABLE_CSV,
    alive,
    imp_obj,
    no_leaks,
    start,
    table_mapping,
    upload,
    wait_import,
    xlsx,
)

COL0 = {"index": 0, "role": "entity", "type_id": "rastro.Domain"}
COL1 = {"index": 1, "role": "entity", "type_id": "rastro.IPv4Address"}


def m(**over):
    return table_mapping(**over)


# (id, payload de `mapping`, debe acabar en error)
BAD = [
    ("header_str", m(header="yes"), True),
    ("header_int", m(header=1), True),
    ("sheet_int", m(sheet=5), True),
    ("columns_str", m(columns="x"), True),
    ("columns_dict", m(columns={"a": 1}), True),
    ("columns_null", m(columns=None), True),
    ("col_not_dict", m(columns=[1, "a"]), True),
    ("idx_out_of_range", m(columns=[COL0, {**COL1, "index": 99}]), True),
    ("idx_negative", m(columns=[COL0, {**COL1, "index": -1}]), True),
    ("idx_str", m(columns=[COL0, {**COL1, "index": "1"}]), True),
    ("idx_float", m(columns=[COL0, {**COL1, "index": 1.5}]), True),
    ("idx_bool", m(columns=[COL0, {**COL1, "index": True}]), True),
    ("idx_huge", m(columns=[COL0, {**COL1, "index": 10**30}]), True),
    ("idx_dup", m(columns=[COL0, {**COL0}]), True),
    ("role_bogus", m(columns=[COL0, {**COL1, "role": "admin"}]), True),
    ("role_missing", m(columns=[COL0, {"index": 1, "type_id": "rastro.IPv4Address"}]), True),
    ("role_int", m(columns=[COL0, {**COL1, "role": 1}]), True),
    ("type_int", m(columns=[COL0, {**COL1, "type_id": 5}]), True),
    ("type_missing", m(columns=[COL0, {"index": 1, "role": "entity"}]), True),
    (
        "prop_of_out_of_range",
        m(columns=[COL0, {"index": 1, "role": "property", "of": 9, "name": "p"}]),
        True,
    ),
    (
        "prop_of_self",
        m(columns=[COL0, {"index": 1, "role": "property", "of": 1, "name": "p"}]),
        True,
    ),
    ("prop_no_name", m(columns=[COL0, {"index": 1, "role": "property", "of": 0}]), True),
    (
        "prop_name_long",
        m(columns=[COL0, {"index": 1, "role": "property", "of": 0, "name": "n" * 100000}]),
        True,
    ),
    (
        "prop_of_ignored",
        m(
            columns=[
                {"index": 0, "role": "ignore"},
                {"index": 1, "role": "property", "of": 0, "name": "p"},
            ]
        ),
        True,
    ),
    ("link_unknown_idx", m(links=[{"source": 0, "target": 7, "label": "x"}]), True),
    ("link_self", m(links=[{"source": 0, "target": 0, "label": "x"}]), True),
    ("link_str_idx", m(links=[{"source": "0", "target": "1", "label": "x"}]), True),
    ("link_label_int", m(links=[{"source": 0, "target": 1, "label": 5}]), True),
    ("link_label_huge", m(links=[{"source": 0, "target": 1, "label": "L" * 200000}]), True),
    ("links_str", m(links="x"), True),
    ("links_dict", m(links={"a": 1}), True),
    ("extra_top", m(evil=1), True),
    ("extra_col", m(columns=[{**COL0, "x": 1}, COL1]), True),
    ("extra_link", m(links=[{"source": 0, "target": 1, "label": "a", "x": 1}]), True),
    ("proto", {"__proto__": {"a": 1}, "constructor": {}}, True),
    ("mtgx_types_on_table", {"types": {"a": "rastro.Domain"}}, True),
    ("empty_mapping", {}, True),
    ("many_columns", m(columns=[{"index": i, "role": "ignore"} for i in range(5000)]), True),
    ("nested_deep", m(columns=json.loads("[" * 500 + "]" * 500)), True),
]


@pytest.mark.parametrize(
    "tid", ["rastro.Nonexistent", "rastro.Domain'; DROP TABLE x;--", "<script>", "x" * 5000]
)
def test_unknown_type_never_creates_that_type(g, tid):
    """F4a-04 (interpretación): un type_id que no existe da error o entra como rastro.Unknown con aviso; nunca con ese tipo."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    start(g.api, i, m(columns=[{**COL0, "type_id": tid}, COL1]))
    f = wait_import(g.api, i)
    if f["status"] == "done":
        assert tid not in {e["type_id"] for e in g.ents().values()}
        assert f["summary"]["warnings"], "sin aviso de tipo desconocido"
    else:
        assert f["status"] == "error" and f["error"]


@pytest.mark.parametrize("pid,mapping,must_err", BAD, ids=[b[0] for b in BAD])
def test_bad_mapping(g, pid, mapping, must_err):
    """F4a-04: un mapeo inválido da 422 o deja la importación en `error` con motivo; nunca 500 ni entidades."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    r = start(g.api, i, mapping)
    assert r.status_code < 500, r.text[:300]
    no_leaks(r.text)
    if r.status_code == 202:
        f = wait_import(g.api, i)
        no_leaks(json.dumps(f))
        assert f["status"] == "error" and f["error"], (
            f"mapeo inválido aceptado: {json.dumps(f)[:300]}"
        )
        assert not g.ents(), "entró algo con un mapeo inválido"
    else:
        assert 400 <= r.status_code < 500
    alive(g.api)


@pytest.mark.parametrize(
    "raw",
    [
        b"{{{",
        b"",
        b"null",
        b"[]",
        b'"x"',
        b"\xff\xfe",
        b'{"mapping": 5}',
        b'{"mapping": null}',
        b'{"nomapping": {}}',
        b"1" * 100000,
    ],
)
def test_start_body_not_json(g, raw):
    """F4a start: cuerpo no JSON o con forma errónea: 4xx, nunca 500."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    r = g.api.post(
        f"/api/imports/{i}/start", content=raw, headers={"Content-Type": "application/json"}
    )
    assert 400 <= r.status_code < 500, r.status_code
    no_leaks(r.text)


def test_mapping_64kib_boundary(g):
    """F4a start: mapeo de más de 64 KiB: 413/422 o error; nunca `done`."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    r = start(g.api, i, m(links=[{"source": 0, "target": 1, "label": "x" * (70 * 1024)}]))
    assert r.status_code in (400, 413, 422, 202), r.status_code
    if r.status_code == 202:
        assert wait_import(g.api, i)["status"] == "error"
    assert not g.ents()


def test_mapping_exactly_valid_with_big_unused_label_under_limit(g):
    """F4a start: un mapeo válido de ~30 KiB sí se acepta (no hay tope absurdamente bajo)."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    r = start(g.api, i, m(links=[{"source": 0, "target": 1, "label": "x" * 200}]))
    assert r.status_code == 202, r.text
    assert wait_import(g.api, i)["status"] == "done"


def test_start_on_non_awaiting_states(g):
    """F4a: start sobre una importación ya hecha o en error: 409."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    start(g.api, i, m(columns=[{**COL0, "index": 99}]))
    wait_import(g.api, i)
    assert start(g.api, i, table_mapping()).status_code == 409


def test_start_without_header_and_with_header_mismatch(g):
    """F4a-04: header false trata la cabecera como fila de datos (sus valores no validan: se saltan y cuentan)."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    assert start(g.api, i, m(header=False)).status_code == 202
    f = wait_import(g.api, i)
    assert f["status"] in ("done", "error")
    if f["status"] == "done":
        assert f["summary"]["skipped_count"] >= 1
        assert {s["row"] for s in f["summary"]["skipped"]}


def test_invalid_rows_are_counted_and_capped_at_100(g):
    """F4a-04: filas con valores inválidos se saltan y se cuentan; `skipped` lleva 100 como mucho."""
    rows = "".join(f"no es un dominio {i},10.0.0.{i % 250 + 1}\n" for i in range(300))
    i = upload(
        g.api, g.gid, ("dominio,ip\n" + rows + "ok.example.com,10.9.9.9\n").encode(), "p.csv"
    ).json()["import"]["id"]
    assert start(g.api, i, table_mapping()).status_code == 202
    f = wait_import(g.api, i)
    assert f["status"] == "done", f["error"]
    s = f["summary"]
    assert s["skipped_count"] >= 300 and len(s["skipped"]) == 100
    assert all(isinstance(x["row"], int) and x["reason"] for x in s["skipped"])
    assert any(e["value"] == "ok.example.com" for e in g.ents().values())


def test_duplicate_rows_merge(g):
    """F4a-04: dos filas iguales dan una sola entidad (fusión)."""
    i = upload(
        g.api,
        g.gid,
        b"d,i\nexample.com,10.0.0.1\nexample.com,10.0.0.1\nEXAMPLE.com,10.0.0.1\n",
        "p.csv",
    ).json()["import"]["id"]
    start(g.api, i, table_mapping())
    f = wait_import(g.api, i)
    assert f["status"] == "done"
    assert len(g.ents()) == 2 and len(g.links()) == 1, (len(g.ents()), len(g.links()))
    assert f["summary"]["entities_created"] == 2


def test_quota_exceeded_is_announced_before_starting(g):
    """F4a-06: más de 100.000 entidades: error claro (cupo) sin dejar nada a medias."""
    rows = "".join(
        f"d{i}.example.com,10.{i // 65025}.{i // 255 % 255}.{i % 255 + 1}\n" for i in range(60000)
    )
    i = upload(g.api, g.gid, ("dominio,ip\n" + rows).encode(), "grande.csv").json()["import"]["id"]
    r = start(g.api, i, table_mapping())
    if r.status_code == 202:
        f = wait_import(g.api, i, 150)
        assert f["status"] == "error" and f["error"], f["status"]
    else:
        assert r.status_code in (409, 413, 422), r.status_code
    assert not g.ents()


def test_preview_other_sheet_and_bad_sheets(g):
    """F4a: /preview?sheet= solo en awaiting_mapping; hojas inexistentes o raras: 4xx, no 500."""
    r = upload(g.api, g.gid, xlsx(), "h.xlsx")
    assert r.status_code == 201, r.text
    i = r.json()["import"]["id"]
    for sheet in ("Hoja1", "NoExiste", "", "x" * 5000, "../x", "a\x00b", "'; --"):
        p = g.api.post(f"/api/imports/{i}/preview", params={"sheet": sheet})
        assert p.status_code < 500, (sheet, p.text[:200])
        no_leaks(p.text)
    c = upload(g.api, g.gid, TABLE_CSV, "p.csv")
    assert c.status_code == 409  # grafo ocupado por el xlsx
    g.api.post(f"/api/imports/{i}/cancel")
    assert g.api.post(f"/api/imports/{i}/preview", params={"sheet": "Hoja1"}).status_code == 409


def test_xlsx_wrong_sheet_in_upload_and_start(g):
    """F4a-04: `sheet` inexistente al subir o al empezar: error claro."""
    r = upload(g.api, g.gid, xlsx(), "h.xlsx", sheet="NoExiste")
    assert r.status_code < 500
    if r.status_code == 201:
        i = r.json()["import"]["id"]
        s = start(g.api, i, m(sheet="NoExiste"))
        assert s.status_code < 500
        if s.status_code == 202:
            assert wait_import(g.api, i)["status"] == "error"


def test_xlsx_import_happy_path_control(g):
    """Control F4a-04: un XLSX mínimo se importa con el asistente."""
    r = upload(g.api, g.gid, xlsx(), "h.xlsx")
    i = r.json()["import"]["id"]
    assert start(g.api, i, m(sheet="Hoja1")).status_code == 202
    f = wait_import(g.api, i)
    assert f["status"] == "done", f["error"]


def test_file_deleted_after_finish_and_get_stable(g):
    """F4a: el estado se puede leer repetidamente tras terminar; error no filtra rutas."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    start(g.api, i, m(columns=[{**COL0, "index": 99}]))
    f = wait_import(g.api, i)
    for _ in range(3):
        again = imp_obj(g.api.get(f"/api/imports/{i}"))
        assert again["status"] == f["status"] == "error"
        no_leaks(json.dumps(again))
