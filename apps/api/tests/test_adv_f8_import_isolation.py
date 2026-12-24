"""Pruebas adversariales a ciegas de F8-07: fichero hostil, error claro, worker libre."""

import asyncio
import io
import time
import zipfile
from collections.abc import Callable
from typing import Any

import openpyxl
import pytest

from rastro_api.settings import get_settings
from rastro_worker.imports import run_import
from tests.conftest import Client
from tests.graph_api_helpers import new_graph
from tests.test_imports_api import CSV, MAPPING, ctx, upload

TABLE = {
    "header": True,
    "columns": [{"index": 0, "role": "entity", "type_id": "rastro.Domain"}],
    "links": [],
}
Env = Callable[..., None]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Env:
    def _set(**kv: Any) -> None:
        for k, v in kv.items():
            monkeypatch.setenv(k, str(v))
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


async def _run(c: Client, body: bytes, name: str, mapping: dict[str, Any], wait: int = 90):
    """Sube, empieza y ejecuta en el worker; devuelve (resultado de run_import, estado, tiempo)."""
    _, gid = await new_graph(c)
    r = await upload(c, gid, body, name)
    if r.status_code != 201:
        return ("rejected", r, 0.0)
    iid = r.json()["import"]["id"]
    if r.json()["import"]["status"] == "awaiting_mapping":
        s = await c.post(f"/api/imports/{iid}/start", json={"mapping": mapping})
        assert s.status_code == 202, s.text
    t0 = time.monotonic()
    res = await asyncio.wait_for(run_import(ctx(), iid), wait)
    job = (await c.get(f"/api/imports/{iid}")).json()
    return (res, job, time.monotonic() - t0)


def _bomb_zip(members: dict[str, int]) -> bytes:
    """ZIP pequeño cuyos miembros se expanden a `n` bytes de ceros."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, n in members.items():
            with z.open(name, "w", force_zip64=True) as f:
                chunk = b"\0" * (1 << 20)
                for _ in range(n >> 20):
                    f.write(chunk)
    return buf.getvalue()


def _xlsx_with_bomb(n: int) -> bytes:
    wb = openpyxl.Workbook()
    wb.active.append(["dominio"])
    wb.active.append(["a.example"])
    out = io.BytesIO()
    wb.save(out)
    src = zipfile.ZipFile(io.BytesIO(out.getvalue()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            z.writestr(i.filename, src.read(i.filename))
        with z.open("xl/sharedStrings.xml", "w", force_zip64=True) as f:
            f.write(b'<?xml version="1.0"?><sst xmlns="x">')
            for _ in range(n >> 20):
                f.write(b"<si><t>" + b"A" * (1 << 20 - 14) + b"</t></si>")
    return buf.getvalue()


# ------------------------------------------------------------------ lo normal sigue yendo


async def test_csv_pequeno_sigue_funcionando(admin: Client) -> None:
    res, job, _ = await _run(admin, CSV.encode("latin-1"), "datos.csv", MAPPING)
    assert res == "done", job
    assert job["status"] == "done" and job["summary"]["entities_created"] >= 2


async def test_csv_pequeno_con_el_tope_de_memoria_minimo(admin: Client, env: Env) -> None:
    env(RASTRO_IMPORT_PARSE_MEM_MB=128)
    res, job, _ = await _run(admin, CSV.encode("latin-1"), "datos.csv", MAPPING)
    assert res == "done", job


async def test_varias_importaciones_seguidas_no_dejan_hijos(admin: Client) -> None:
    import os

    def kids() -> int:
        return len([p for p in os.listdir("/proc") if p.isdigit() and _ppid(p) == os.getpid()])

    before = kids()
    for _ in range(3):
        res, _, _ = await _run(admin, CSV.encode("latin-1"), "datos.csv", MAPPING)
        assert res == "done"
    assert kids() <= before


def _ppid(pid: str) -> int:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return -1


# ------------------------------------------------------------------ ZIP y XML hostiles


async def test_xlsx_con_miembro_que_se_expande_acaba_en_error_limpio(admin: Client) -> None:
    res, job, _ = await _run(admin, _xlsx_with_bomb(600 << 20), "bomba.xlsx", TABLE)
    if res == "rejected":
        assert job.status_code in (413, 415, 422), job.text
        assert job.status_code != 500
        return
    assert res == "error" and job["status"] == "error", job
    assert job["error"] and "Traceback" not in job["error"]


async def test_mtgx_bomba_acaba_en_error_limpio(admin: Client) -> None:
    body = _bomb_zip({"Graphs/Graph1.graphml": 700 << 20})
    res, job, _ = await _run(admin, body, "bomba.mtgx", {"types": {}})
    if res == "rejected":
        assert job.status_code in (413, 415, 422), job.text
        return
    assert res == "error" and job["error"], job
    assert "Traceback" not in job["error"]


async def test_zip_con_tamano_declarado_mentiroso(admin: Client) -> None:
    good = _bomb_zip({"Graphs/Graph1.graphml": 2 << 20})
    # el directorio central declara 8 GiB de descomprimido para el miembro
    ba = bytearray(good)
    cd = ba.rfind(b"PK\x01\x02")
    ba[cd + 24 : cd + 28] = (0xFFFFFFF0).to_bytes(4, "little")
    res, job, _ = await _run(admin, bytes(ba), "mentira.mtgx", {"types": {}})
    if res == "rejected":
        assert job.status_code < 500
    else:
        assert res == "error" and job["error"]


async def test_zip_truncado_y_basura(admin: Client) -> None:
    good = _bomb_zip({"a.xml": 1 << 20})
    for name, body in (
        ("t.xlsx", good[: len(good) // 2]),
        ("g.xlsx", b"PK\x03\x04" + b"\xff" * 5000),
        ("g.mtgx", b"PK\x05\x06" + b"\0" * 18),
    ):
        res, job, _ = await _run(admin, body, name, TABLE)
        if res == "rejected":
            assert job.status_code in (415, 422), (name, job.text)
        else:
            assert res == "error" and job["error"], (name, job)


async def test_xml_con_entidades_anidadas(admin: Client) -> None:
    lol = (
        '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">'
        '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;">]><graphml>&c;</graphml>'
    )
    res, job, el = await _run(admin, lol.encode(), "x.graphml", {})
    if res == "rejected":
        assert job.status_code == 422
    else:
        assert res == "error" and job["error"], job
        assert el < 60


async def test_csv_con_columnas_absurdas(admin: Client) -> None:
    body = ("a;" * 200_000 + "a\n1\n").encode()
    res, job, _ = await _run(admin, body, "ancho.csv", TABLE)
    if res == "rejected":
        assert job.status_code == 422
    else:
        assert res == "error" and job["error"]


# ------------------------------------------------------------------ memoria y plazo


def _wide_csv(rows: int = 190_000, cols: int = 90) -> bytes:
    """CSV ancho (≈ 35 MiB) que se queda por debajo del tope de filas: cuesta memoria y tiempo."""
    head = ";".join(f"c{i}" for i in range(cols))
    row = ";".join("x" * 1 for _ in range(cols - 1))
    return (head + "\n" + "\n".join(f"d{i}.example.com;{row}" for i in range(rows)) + "\n").encode()


async def test_tope_de_memoria_bajo_con_fichero_grande(admin: Client, env: Env) -> None:
    env(RASTRO_IMPORT_PARSE_MEM_MB=128)
    res, job, _ = await _run(admin, _wide_csv(), "grande.csv", TABLE, wait=120)
    if res == "rejected":
        assert job.status_code in (413, 422)
        return
    assert res in ("error", "done"), res
    if res == "error":
        assert job["error"] and "Traceback" not in job["error"]


async def test_plazo_de_un_segundo_termina_pronto_y_con_mensaje(admin: Client, env: Env) -> None:
    env(RASTRO_IMPORT_PARSE_SECONDS=1)
    res, job, el = await _run(admin, _wide_csv(), "lento.csv", TABLE, wait=120)
    if res == "rejected":
        return
    assert el < 60, el  # el plazo se respeta: el hijo se mata, no se espera a que acabe
    assert res in ("error", "done")
    if res == "error":
        assert job["error"] and "Traceback" not in job["error"]


async def test_el_worker_no_se_bloquea_con_un_fichero_malo(admin: Client, env: Env) -> None:
    env(RASTRO_IMPORT_PARSE_SECONDS=1, RASTRO_IMPORT_PARSE_MEM_MB=128)
    _, g1 = await new_graph(admin)
    _, g2 = await new_graph(admin)
    big = _wide_csv()
    r1 = await upload(admin, g1, big, "malo.csv")
    r2 = await upload(admin, g2, CSV.encode("latin-1"), "bueno.csv")
    assert r1.status_code == r2.status_code == 201
    i1, i2 = r1.json()["import"]["id"], r2.json()["import"]["id"]
    assert (
        await admin.post(f"/api/imports/{i1}/start", json={"mapping": TABLE})
    ).status_code == 202
    assert (
        await admin.post(f"/api/imports/{i2}/start", json={"mapping": MAPPING})
    ).status_code == 202
    # la cuota es de un hueco por usuario: se encadenan, como haría el worker
    await asyncio.wait_for(run_import(ctx(), i1), 120)
    await asyncio.wait_for(run_import(ctx(), i2), 120)
    j1 = (await admin.get(f"/api/imports/{i1}")).json()
    j2 = (await admin.get(f"/api/imports/{i2}")).json()
    assert j1["status"] in ("error", "done") and j2["status"] in ("error", "done")
    assert j2["status"] == "done", j2  # el malo no deja atascado el hueco del siguiente


async def test_cancelar_en_marcha_no_deja_en_curso(admin: Client) -> None:
    _, gid = await new_graph(admin)
    body = ("dominio\n" + "\n".join(f"d{i}.example.com" for i in range(600_000))).encode()
    r = await upload(admin, gid, body, "cancelar.csv")
    iid = r.json()["import"]["id"]
    await admin.post(f"/api/imports/{iid}/start", json={"mapping": TABLE})
    task = asyncio.create_task(run_import(ctx(), iid))
    await asyncio.sleep(0.2)
    await admin.post(f"/api/imports/{iid}/cancel")
    await asyncio.wait_for(task, 90)
    st = (await admin.get(f"/api/imports/{iid}")).json()["status"]
    assert st in ("cancelled", "error", "done"), st


async def test_error_no_filtra_valores_del_fichero(admin: Client) -> None:
    secreto = "VALOR-SECRETO-DEL-FICHERO"
    res, job, _ = await _run(admin, secreto.encode() + b"\n" * 3, "x.rastro", {})
    if res == "rejected":
        assert secreto not in job.text
    else:
        assert secreto not in (job["error"] or "")


async def test_el_fichero_se_borra_al_acabar_en_error(admin: Client) -> None:
    from sqlalchemy import text

    from rastro_api.db.base import get_engine

    res, job, _ = await _run(admin, b"\x00\x01\x02garbage", "x.graphml", {})
    if res == "rejected":
        return
    async with get_engine().connect() as conn:
        n = await conn.scalar(
            text("SELECT length(data) FROM import_jobs WHERE id = :i"), {"i": job["id"]}
        )
    assert not n
