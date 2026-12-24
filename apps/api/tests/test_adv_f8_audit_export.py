"""Pruebas adversariales a ciegas de F8-04 (exportar la auditoría), solo desde el contrato."""

import csv
import io
import json
from typing import Any

import pytest

from tests.conftest import AuditReader, Client, MakeClient, case_body

EVIL = ["=1+1", "+SUM(A1)", "-2+3", "@SUM(A1)", "\t=1", "\r=1", '=HYPERLINK("http://x","y")']


async def _cases(admin: Client, names: list[str]) -> list[str]:
    ids = []
    for n in names:
        r = await admin.post("/api/cases", json=case_body(name=n, description=n))
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return ids


def _rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


async def test_formato_invalido_es_422(admin: Client) -> None:
    for fmt in ["xml", "json", "CSV", "", "csv;x", "../x"]:
        r = await admin.get("/api/audit/export", params={"format": fmt})
        assert r.status_code == 422, (fmt, r.status_code, r.text)


async def test_sin_formato_no_es_500(admin: Client) -> None:
    r = await admin.get("/api/audit/export")
    assert r.status_code in (200, 422)


@pytest.mark.parametrize("role", ["analyst", "viewer"])
async def test_otros_roles_403(role: str, make_user: MakeClient) -> None:
    c = await make_user(f"u-{role}", role)
    for fmt in ("csv", "jsonl"):
        r = await c.get("/api/audit/export", params={"format": fmt})
        assert r.status_code == 403, r.text


async def test_sin_sesion_401(anon: Client) -> None:
    r = await anon.get("/api/audit/export", params={"format": "csv"})
    assert r.status_code == 401


async def test_auditor_puede(make_user: MakeClient) -> None:
    c = await make_user("aud", "auditor")
    for fmt in ("csv", "jsonl"):
        r = await c.get("/api/audit/export", params={"format": fmt})
        assert r.status_code == 200, r.text


async def test_403_no_deja_auditoria(make_user: MakeClient, audit_log: AuditReader) -> None:
    c = await make_user("curioso", "analyst")
    await c.get("/api/audit/export", params={"format": "csv"})
    assert not await audit_log(action="audit.exported")


async def test_csv_neutraliza_formulas_en_todas_las_celdas(admin: Client) -> None:
    await _cases(admin, EVIL)
    r = await admin.get("/api/audit/export", params={"format": "csv", "limit": 100000})
    assert r.status_code == 200, r.text
    rows = _rows(r.text)
    assert len(rows) > len(EVIL)
    bad = [c for row in rows for c in row if c[:1] in ("=", "+", "-", "@", "\t", "\r")]
    assert not bad, bad[:5]
    # el contenido hostil sigue ahí (no se pierde, solo se neutraliza)
    assert "SUM(A1)" in r.text and "HYPERLINK" in r.text


async def test_jsonl_no_se_toca(admin: Client) -> None:
    await _cases(admin, ["=1+1"])
    r = await admin.get("/api/audit/export", params={"format": "jsonl"})
    assert r.status_code == 200
    lines = [json.loads(x) for x in r.text.split("\n") if x.strip()]
    assert lines and all(isinstance(x, dict) for x in lines)
    assert any("=1+1" in json.dumps(x) for x in lines)
    assert not any("'=1+1" in json.dumps(x) for x in lines)


async def test_csv_y_jsonl_mismo_numero_de_filas(admin: Client) -> None:
    await _cases(admin, ["uno", "dos", "tres"])
    c = await admin.get("/api/audit/export", params={"format": "csv"})
    j = await admin.get("/api/audit/export", params={"format": "jsonl"})
    n_csv = len(_rows(c.text)) - 1  # sin cabecera
    n_jsonl = len([x for x in j.text.split("\n") if x.strip()])
    # entre una y otra se audita una exportación más
    assert n_jsonl - n_csv in (0, 1), (n_csv, n_jsonl)


async def test_saltos_de_linea_y_unicode_en_csv(admin: Client) -> None:
    name = 'línea1\nlínea2, "comillas" ñ 漢字 😀'
    await _cases(admin, [name])
    r = await admin.get("/api/audit/export", params={"format": "csv"})
    assert r.status_code == 200
    assert "漢字" in r.text and "😀" in r.text
    rows = _rows(r.text)
    width = {len(x) for x in rows}
    assert len(width) == 1, width  # el CSV sigue siendo rectangular
    assert r.headers["content-type"].startswith("text/csv")


async def test_unicode_en_jsonl_es_json_valido(admin: Client) -> None:
    await _cases(admin, ["a\u2028b\nc 😀 x"])
    r = await admin.get("/api/audit/export", params={"format": "jsonl"})
    for line in r.text.split("\n"):
        if line:
            json.loads(line)


async def test_cabeceras_de_descarga(admin: Client) -> None:
    for fmt in ("csv", "jsonl"):
        r = await admin.get("/api/audit/export", params={"format": fmt})
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd and fmt in cd, cd
        assert "\n" not in cd and "\r" not in cd
        assert r.headers.get("x-content-type-options", "nosniff") == "nosniff"


@pytest.mark.parametrize("limit", ["0", "-1", "abc", "1.5", "100001", "99999999999999999999"])
async def test_limit_invalido_es_422_o_acotado(admin: Client, limit: str) -> None:
    r = await admin.get("/api/audit/export", params={"format": "csv", "limit": limit})
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        assert len(_rows(r.text)) - 1 <= 100_000


async def test_limit_pequeno_recorta(admin: Client) -> None:
    await _cases(admin, ["a", "b", "c"])
    r = await admin.get("/api/audit/export", params={"format": "jsonl", "limit": 2})
    if r.status_code == 200:
        assert len([x for x in r.text.split("\n") if x.strip()]) <= 2


async def test_filtros_combinados(admin: Client) -> None:
    ids = await _cases(admin, ["f1", "f2"])
    r = await admin.get(
        "/api/audit/export",
        params={"format": "jsonl", "case_id": ids[0], "actor": "root", "action": "case.created"},
    )
    assert r.status_code == 200
    rows = [json.loads(x) for x in r.text.split("\n") if x.strip()]
    assert rows
    assert all(x["case_id"] == ids[0] and x["actor"] == "root" for x in rows)
    assert all(x["action"] == "case.created" for x in rows)


async def test_filtro_igual_que_la_lista(admin: Client) -> None:
    ids = await _cases(admin, ["g1", "g2"])
    lst = (await admin.get("/api/audit", params={"case_id": ids[1], "limit": 500})).json()
    r = await admin.get("/api/audit/export", params={"format": "jsonl", "case_id": ids[1]})
    got = [json.loads(x) for x in r.text.split("\n") if x.strip()]
    assert {str(e["id"]) for e in got} >= {str(e["id"]) for e in lst}


async def test_resultado_vacio(admin: Client) -> None:
    c = await admin.get(
        "/api/audit/export", params={"format": "csv", "actor": "nadie-con-este-nombre"}
    )
    assert c.status_code == 200
    assert len(_rows(c.text)) <= 1 + 0  # solo cabecera (o nada)
    j = await admin.get(
        "/api/audit/export", params={"format": "jsonl", "actor": "nadie-con-este-nombre"}
    )
    assert j.status_code == 200 and j.text.strip() == ""


async def test_filtros_hostiles_no_rompen(admin: Client) -> None:
    for params in (
        {"case_id": "no-es-uuid"},
        {"case_id": "' OR 1=1 --"},
        {"actor": "%"},
        {"actor": "a" * 5000},
    ):
        r = await admin.get("/api/audit/export", params={"format": "csv", **params})
        assert r.status_code in (200, 400, 404, 422), (params, r.status_code)


async def test_la_exportacion_queda_auditada(admin: Client, audit_log: AuditReader) -> None:
    await _cases(admin, ["x1", "x2"])
    r = await admin.get("/api/audit/export", params={"format": "csv"})
    n = len(_rows(r.text)) - 1
    log = await audit_log(action="audit.exported")
    assert len(log) == 1, log
    e = log[0]
    assert e["actor"] == "root" and e["actor_kind"] == "user"
    d: dict[str, Any] = e["details"] or {}
    assert n in [v for v in d.values() if isinstance(v, int)], (n, d)
    assert "csv" in json.dumps(d).lower()


async def test_auditoria_registra_filtros_y_no_contenido(
    admin: Client, audit_log: AuditReader
) -> None:
    await _cases(admin, ["=SECRETO-DEL-CASO"])
    await admin.get("/api/audit/export", params={"format": "jsonl", "actor": "root"})
    e = (await audit_log(action="audit.exported"))[0]
    assert "SECRETO-DEL-CASO" not in json.dumps(e)
    assert "root" in json.dumps(e["details"])


async def test_dos_exportaciones_dos_entradas(admin: Client, audit_log: AuditReader) -> None:
    for fmt in ("csv", "jsonl"):
        assert (await admin.get("/api/audit/export", params={"format": fmt})).status_code == 200
    log = await audit_log(action="audit.exported")
    assert len(log) == 2


async def test_metodos_no_get_405(admin: Client) -> None:
    for m in ("post", "put", "delete", "patch"):
        r = await getattr(admin, m)("/api/audit/export", params={"format": "csv"})
        assert r.status_code in (404, 405, 422), (m, r.status_code)


async def test_nul_en_filtro_no_es_500(admin: Client) -> None:
    for params in ({"action": "\x00"}, {"actor": "a\x00b"}):
        r = await admin.get("/api/audit/export", params={"format": "csv", **params})
        assert r.status_code < 500, (params, r.status_code)
