"""F8-04: exportar la auditoría en CSV o JSON Lines, con los filtros de la lista."""

import csv
import io
import json

import pytest

from tests.conftest import Client, MakeClient, case_body


async def test_jsonl_export_with_filters_and_audited(admin: Client, make_user: MakeClient) -> None:
    c = await make_user("exp_ana")
    await c.post("/api/cases", json=case_body())
    r = await admin.get("/api/audit/export", params={"format": "jsonl", "actor": "exp_ana"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    disposition = r.headers["content-disposition"]
    assert "attachment" in disposition and ".jsonl" in disposition
    rows = [json.loads(line) for line in r.text.splitlines() if line]
    assert rows and all(e["actor"] == "exp_ana" for e in rows)
    assert {"case.created"} <= {e["action"] for e in rows}
    cols = {"id", "at", "actor", "actor_kind", "action", "case_id", "target", "details"}
    assert set(rows[0]) == cols
    # la propia exportación queda auditada, con sus filtros y sin datos
    params = {"action": "audit.exported", "limit": 1}
    last = (await admin.get("/api/audit", params=params)).json()[0]
    assert last["details"]["format"] == "jsonl" and last["details"]["filters"]["actor"] == "exp_ana"
    assert last["details"]["rows"] == len(rows)


async def test_csv_export_neutralises_formulas(admin: Client, make_user: MakeClient) -> None:
    c = await make_user("exp_bea")
    # el nombre del caso llega a `target`: si empieza por = no puede ser una fórmula en la hoja
    await c.post("/api/cases", json=case_body(name='=HYPERLINK("http://x")'))
    r = await admin.get("/api/audit/export", params={"format": "csv", "actor": "exp_bea"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    table = list(csv.reader(io.StringIO(r.text)))
    assert table[0] == ["id", "at", "actor", "actor_kind", "action", "case_id", "target", "details"]
    for row in table[1:]:
        for cell in row:
            assert not cell.startswith(("=", "+", "-", "@", "\t", "\r")), cell


async def test_export_only_admin_and_auditor(make_user: MakeClient) -> None:
    for role, code in (("analyst", 403), ("viewer", 403), ("auditor", 200)):
        c = await make_user(f"exp_{role}", role)
        assert (await c.get("/api/audit/export", params={"format": "csv"})).status_code == code


async def test_export_rejects_bad_format_and_limit(admin: Client, anon: Client) -> None:
    assert (await admin.get("/api/audit/export", params={"format": "xml"})).status_code == 422
    assert (await admin.get("/api/audit/export", params={"limit": 100_001})).status_code == 422
    assert (await anon.get("/api/audit/export")).status_code == 401


async def test_export_limit_caps_rows(admin: Client) -> None:
    r = await admin.get("/api/audit/export", params={"format": "jsonl", "limit": 2})
    assert len([x for x in r.text.splitlines() if x]) == 2


async def test_csv_neutraliza_variantes_y_separadores(admin: Client, make_user: MakeClient) -> None:
    """F19 (escaneo del 24/12/2026): espacios delante, anchos completos y tramos tras `;`."""
    c = await make_user("exp_cris")
    names = ["  =1+1", "\u3000=1+1", "\uff1dSUM(A1)", "\uff0bcmd", "Caso;=1+1;", "a\n=2+2", " \t@x"]
    for n in names:
        await c.post("/api/cases", json=case_body(name=n))
    r = await admin.get("/api/audit/export", params={"format": "csv", "actor": "exp_cris"})
    # con todo entrecomillado: ningún `;` ni salto queda fuera de comillas
    assert r.text.splitlines()[0].startswith('"id","at"')
    targets = [row[6] for row in list(csv.reader(io.StringIO(r.text)))[1:]]
    for n in names:
        assert "'" + n in targets, n


def test_cell_solo_toca_lo_peligroso() -> None:
    from rastro_api.routers.audit import _cell

    assert _cell("Juan Pérez") == "Juan Pérez"
    assert _cell(None) == ""
    assert _cell(" =1") == "' =1"
    assert _cell("x;\uff20y") == "'x;\uff20y"
    assert _cell({"q": "a"}) == '{"q": "a"}'


async def test_export_va_por_lotes_sin_perder_ni_repetir(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F20: se lee de la BD por lotes mientras se emite, con las mismas filas y orden de siempre."""
    from rastro_api.routers import audit as audit_mod

    for i in range(7):
        await admin.post("/api/cases", json=case_body(name=f"lotes {i}"))
    monkeypatch.setattr(audit_mod, "_BATCH", 3)
    r = await admin.get("/api/audit/export", params={"format": "jsonl", "limit": 8})
    ids = [json.loads(x)["id"] for x in r.text.splitlines() if x]
    assert len(ids) == 8 and ids == sorted(set(ids), reverse=True)
    last = (await admin.get("/api/audit", params={"action": "audit.exported", "limit": 1})).json()
    assert last[0]["details"]["rows"] == 8
    again = await admin.get("/api/audit/export", params={"format": "csv", "limit": 8})
    assert len(list(csv.reader(io.StringIO(again.text)))) == 1 + 8
