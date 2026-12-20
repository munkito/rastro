"""F4a-06: tamaño, Content-Length, vacío, nombre de fichero, concurrencia y ciclo de vida de la importación."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from helpers import audit_entries
from import_helpers import (
    MAX_BYTES,
    TABLE_CSV,
    alive,
    auth_headers,
    graphml,
    imp_obj,
    raw_request,
    start,
    table_mapping,
    upload,
    wait_import,
)


def detail(r):
    try:
        return r.json().get("detail")
    except Exception:
        return None


def padded_graphml(total):
    base = graphml(pad="<!--")
    tail = b"-->"
    # graphml con un comentario de relleno hasta `total` bytes exactos
    doc = graphml(pad="<!--PAD-->")
    fill = total - len(doc) + 3
    return doc.replace(b"<!--PAD-->", b"<!--" + b"A" * fill + b"-->") if fill >= 0 else base + tail


def test_exactly_50_mib_is_accepted(g):
    """F4a-06: 50 MiB exactos se aceptan (201)."""
    data = padded_graphml(MAX_BYTES)
    assert len(data) == MAX_BYTES
    r = upload(g.api, g.gid, data, "tope.graphml")
    assert r.status_code == 201, r.text[:300]
    wait_import(g.api, r.json()["import"]["id"], 150)


def test_50_mib_plus_one_is_413(g):
    """F4a-06: 50 MiB + 1 byte: 413 file_too_large."""
    r = upload(g.api, g.gid, padded_graphml(MAX_BYTES + 1), "tope.graphml")
    assert r.status_code == 413 and detail(r) == "file_too_large", r.text[:300]
    alive(g.api)


def test_chunked_oversize_is_cut_while_reading(g):
    """F4a-06: cuerpo chunked (sin Content-Length) de 52 MiB: 413, cortado al leer."""

    def gen():
        for _ in range(52):
            yield b"a,b\n" * (1 << 18)

    r = g.api.post(
        f"/api/graphs/{g.gid}/imports",
        params={"filename": "c.csv"},
        content=gen(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 413, r.status_code
    alive(g.api)


def test_content_length_lies_huge(g):
    """F4a-06: Content-Length de 1 GiB con pocos bytes: 413/4xx rápido, nunca 500 ni colgado."""
    h = auth_headers(g.api, **{"Content-Length": str(1 << 30)})
    t = time.time()
    st, txt = raw_request(
        f"/api/graphs/{g.gid}/imports?filename=x.csv", h, b"a,b\n1,2\n", wait=20, close_write=True
    )
    assert st in (0, 400, 408, 413), (st, txt[:200])
    assert time.time() - t < 25
    alive(g.api)


def test_content_length_lies_small(g):
    """F4a-06: Content-Length menor que el cuerpo real: no entra más de lo declarado ni da 500."""
    body = b"a,b\n" + b"x,y\n" * 1000
    h = auth_headers(g.api, **{"Content-Length": "8"})
    st, txt = raw_request(
        f"/api/graphs/{g.gid}/imports?filename=x.csv", h, body, wait=10, close_write=True
    )
    assert st < 500, txt[:300]
    alive(g.api)


@pytest.mark.parametrize("cl", ["-1", "abc", "1e9", "99999999999999999999", "8, 8"])
def test_content_length_garbage(g, cl):
    """F4a-06: Content-Length malformado: 400/413, nunca 500."""
    h = auth_headers(g.api, **{"Content-Length": cl})
    st, txt = raw_request(
        f"/api/graphs/{g.gid}/imports?filename=x.csv", h, b"a,b\n", wait=10, close_write=True
    )
    assert st < 500, (cl, txt[:300])
    alive(g.api)


def test_slow_body_does_not_block_others(g):
    """F4a-06: un cuerpo que no termina no bloquea al resto de peticiones."""
    h = auth_headers(g.api, **{"Content-Length": "1000"})
    t = threading.Thread(
        target=lambda: raw_request(
            f"/api/graphs/{g.gid}/imports?filename=x.csv", h, b"a,b\n", wait=6
        )
    )
    t.start()
    time.sleep(1)
    t0 = time.time()
    alive(g.api)
    assert time.time() - t0 < 5
    t.join()


def test_empty_body(g):
    """F4a-06: cuerpo vacío: 422 empty_file."""
    r = upload(g.api, g.gid, b"", "v.csv")
    assert r.status_code == 422 and detail(r) == "empty_file", r.text


def test_no_body_at_all(g):
    """F4a-06: POST sin cuerpo ni Content-Type: 4xx."""
    r = g.api.post(f"/api/graphs/{g.gid}/imports", params={"filename": "v.csv"})
    assert 400 <= r.status_code < 500, r.text


@pytest.mark.parametrize(
    "name",
    [
        "",
        "a",
        "sin_extension",
        "x.exe",
        "x.csv.exe",
        ".csv",
        "x.CSV",
        "x.CsV",
        "../../etc/passwd.csv",
        "a\\b.csv",
        "x\x00.csv",
        "x\r\nSet-Cookie: a=b.csv",
        "ñandú ☃.csv",
        "x" * 5000 + ".csv",
        " .csv",
        "x.csv ",
        "x.csv\n",
        "'; DROP TABLE import_jobs;--.csv",
        "<script>.csv",
    ],
)
def test_filenames(g, name):
    """F4a-06: nombres de fichero hostiles: 201/415/422, nunca 500; el nombre no se refleja sin escapar en cabeceras."""
    r = upload(g.api, g.gid, TABLE_CSV, name)
    assert r.status_code < 500, (name, r.text[:200])
    assert "Traceback" not in r.text and "site-packages" not in r.text
    assert "\n" not in "".join(r.headers.values())
    if r.status_code == 201:
        assert len(imp_obj_filename(r)) <= 5000


def imp_obj_filename(r):
    return r.json()["import"]["filename"]


def test_unsupported_extension_and_format_param(g):
    """F4a-06: extensión desconocida 415 unsupported_format; format explícito inexistente: 4xx."""
    r = upload(g.api, g.gid, TABLE_CSV, "x.bin")
    assert r.status_code == 415 and detail(r) == "unsupported_format", r.text
    for fmt in ("core.nope", "", "../x", "core.rastro" * 100, "core.csv\x00"):
        r = upload(g.api, g.gid, TABLE_CSV, "x.csv", fmt=fmt or None)
        assert r.status_code < 500, (fmt, r.text[:200])
    r = upload(g.api, g.gid, b"hola", "x.csv", fmt="core.graphml")
    assert r.status_code < 500


def test_five_parallel_uploads_one_wins(g):
    """F4a-06: 5 subidas simultáneas al mismo grafo: una sola 201 y el resto 409 import_running."""
    bar = threading.Barrier(5)

    def go(_):
        bar.wait()
        return upload(g.api, g.gid, TABLE_CSV, "p.csv")

    with ThreadPoolExecutor(5) as ex:
        rs = list(ex.map(go, range(5)))
    codes = sorted(r.status_code for r in rs)
    # Una sola gana. Las demás se rechazan por grafo ocupado (409 import_running) o, desde la
    # auditoría F6 (F16), por el tope de 2 subidas a la vez por usuario (429 import_busy).
    assert codes[0] == 201 and all(c in (409, 429) for c in codes[1:]), codes
    for r in rs:
        if r.status_code == 409:
            assert detail(r) == "import_running", r.text
        elif r.status_code == 429:
            assert detail(r) == "import_busy", r.text
    assert all(detail(r) == "import_running" for r in rs if r.status_code == 409)
    win = next(r for r in rs if r.status_code == 201).json()["import"]["id"]
    assert all(r.json().get("info") == win for r in rs if r.status_code == 409)


def test_other_graph_is_not_blocked(g, g2):
    """F4a-06: una importación activa en un grafo no bloquea a otro grafo."""
    assert upload(g.api, g.gid, TABLE_CSV, "p.csv").status_code == 201
    assert upload(g2.api, g2.gid, TABLE_CSV, "p.csv").status_code == 201


def test_slot_freed_after_cancel_and_finish(g):
    """F4a-06: cancelar o terminar libera el grafo para otra importación."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    assert g.api.post(f"/api/imports/{i}/cancel").status_code == 202
    assert imp_obj(g.api.get(f"/api/imports/{i}"))["status"] == "cancelled"
    j = upload(g.api, g.gid, TABLE_CSV, "p.csv")
    assert j.status_code == 201, j.text
    assert start(g.api, j.json()["import"]["id"], table_mapping()).status_code == 202
    wait_import(g.api, j.json()["import"]["id"])
    assert upload(g.api, g.gid, TABLE_CSV, "p.csv").status_code == 201


def test_start_twice(g):
    """F4a start: empezar dos veces: 202 y luego 409; la importación no se duplica."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    assert start(g.api, i, table_mapping()).status_code == 202
    r = start(g.api, i, table_mapping())
    assert r.status_code == 409, r.text
    f = wait_import(g.api, i)
    assert f["status"] == "done" and f["summary"]["entities_created"] == 4, f
    assert len(g.ents()) == 4


def test_start_parallel_only_one(g):
    """F4a start: 5 starts simultáneos: uno solo da 202 y entra una sola vez."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    bar = threading.Barrier(5)

    def go(_):
        bar.wait()
        return start(g.api, i, table_mapping())

    with ThreadPoolExecutor(5) as ex:
        codes = sorted(r.status_code for r in ex.map(go, range(5)))
    assert codes == [202, 409, 409, 409, 409], codes
    f = wait_import(g.api, i)
    assert f["status"] == "done" and len(g.ents()) == 4


def test_start_after_cancel(g):
    """F4a: start tras cancelar: 409 y no entra nada."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    assert g.api.post(f"/api/imports/{i}/cancel").status_code == 202
    assert start(g.api, i, table_mapping()).status_code == 409
    assert not g.ents()


def test_cancel_twice_and_after_done(g):
    """F4a cancel: dos veces o tras acabar no da 500 ni cambia un `done`."""
    i = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    assert g.api.post(f"/api/imports/{i}/cancel").status_code == 202
    assert g.api.post(f"/api/imports/{i}/cancel").status_code < 500
    j = upload(g.api, g.gid, TABLE_CSV, "p.csv").json()["import"]["id"]
    start(g.api, j, table_mapping())
    wait_import(g.api, j)
    assert g.api.post(f"/api/imports/{j}/cancel").status_code < 500
    assert imp_obj(g.api.get(f"/api/imports/{j}"))["status"] == "done"


def test_cancel_while_running_leaves_nothing(g):
    """F4a-06: cancelar en marcha: acaba `cancelled` sin nada en el grafo (o `done` si ganó la carrera)."""
    rows = "".join(
        f"d{i}.example.com,10.{i // 65025 % 250}.{i // 255 % 255}.{i % 255 + 1}\n"
        for i in range(40000)
    )
    i = upload(g.api, g.gid, ("dominio,ip\n" + rows).encode(), "grande.csv").json()["import"]["id"]
    assert start(g.api, i, table_mapping()).status_code == 202
    time.sleep(0.3)
    assert g.api.post(f"/api/imports/{i}/cancel").status_code == 202
    f = wait_import(g.api, i, 150)
    assert f["status"] in ("cancelled", "done"), (f["status"], f["error"], f["progress"])
    if f["status"] == "cancelled":
        assert not g.ents() and not g.links(), "quedaron datos tras cancelar"
        assert f["seq_from"] is None or g.version_now() == 0
    else:
        assert len(g.ents()) == f["summary"]["entities_created"]


def test_upload_blocks_manual_writes_or_stays_consistent(g):
    """F4a-06: escribir a mano mientras se importa no corrompe el grafo (versiones coherentes)."""
    from graph_helpers import ent

    rows = "".join(f"h{i}.example.com,10.1.{i // 255 % 255}.{i % 255 + 1}\n" for i in range(20000))
    i = upload(g.api, g.gid, ("dominio,ip\n" + rows).encode(), "g.csv").json()["import"]["id"]
    start(g.api, i, table_mapping())
    for n in range(5):
        g.post(
            [
                {
                    "op_id": __import__("graph_helpers").uuid7(),
                    "type": "add_entities",
                    "payload": {"entities": [ent(f"t{n}", "rastro.Phrase", f"manual {n}")]},
                }
            ]
        )
    f = wait_import(g.api, i, 150)
    assert f["status"] == "done", f
    ops, v = g.committed(0)
    assert v == g.version_now() and [o["seq"] for o in ops] == list(range(1, v + 1))


def test_import_done_is_audited_once(g, gcase, admin):
    """F4a-06: cada importación terminada deja una entrada graph.import."""
    before = len(audit_entries(admin, case_id=gcase["id"], action="graph.import"))
    i = upload(g.api, g.gid, TABLE_CSV, "a.csv").json()["import"]["id"]
    start(g.api, i, table_mapping())
    wait_import(g.api, i)
    time.sleep(1)
    es = audit_entries(admin, case_id=gcase["id"], action="graph.import")
    assert len(es) == before + 1, es[:2]
    assert any(i in str(e) or "a.csv" in str(e) for e in es)
