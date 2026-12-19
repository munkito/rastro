"""Utilidades de las pruebas adversariales de F4b (imagen e informes), solo contrato `docs/api/F4b.md`."""

import base64
import hashlib
import io
import json
import struct
import time
import uuid
import zlib

import pytest
from graph_helpers import add_ents, ent
from helpers import add_member, audit_entries

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
TERMINAL = ("done", "error")
MAX_ENTITIES = 2000
SLOW = 300  # segundos de espera para informes grandes
MiB = 1024 * 1024


def detail(r):
    """`detail` de una respuesta JSON de error (o None si no es JSON)."""
    try:
        return r.json().get("detail")
    except Exception:
        return None


def err_code(r):
    """Código de error: `detail` en texto o `detail.code`/`detail.error` si es un objeto."""
    d = detail(r)
    if isinstance(d, dict):
        return d.get("code") or d.get("error") or d.get("detail")
    return d


def err_info(r):
    """`info` del error 409/422 (puede ir en la raíz o dentro de `detail`)."""
    j = r.json()
    if "info" in j:
        return j["info"]
    d = j.get("detail")
    return d.get("info") if isinstance(d, dict) else None


# --- PNG ---


def tiny_png(w=4, h=4, mode="RGB", color=None) -> bytes:
    from PIL import Image

    im = Image.new(mode, (w, h), color if color is not None else (30, 120, 200))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def png_b64(**kw) -> str:
    return b64(tiny_png(**kw))


def _chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def padded_png(total: int) -> bytes:
    """PNG válido de exactamente `total` bytes (relleno en un trozo tEXt antes de IDAT)."""
    base = tiny_png()
    head, rest = base[:33], base[33:]  # firma + IHDR
    overhead = 12 + len(b"pad\x00")
    pad = _chunk(b"tEXt", b"pad\x00" + b"x" * (total - len(base) - overhead))
    out = head + pad + rest
    assert len(out) == total
    return out


def huge_dims_png(w: int, h: int) -> bytes:
    """PNG de 1 bit con dimensiones enormes (bomba de descompresión) y pocos bytes."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    im = Image.new("1", (w, h), 0)
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=9)
    return buf.getvalue()


# --- peticiones ---


def post_report(api, gid, body=None, **kw):
    body = {"format": "core.pdf"} if body is None else body
    return api.post(f"/api/graphs/{gid}/reports", json=body, **kw)


def post_image(api, gid, **over):
    body = {"format": "png", "scope": "graph", "entities": 3, "legend": True}
    body.update(over)
    return api.post(f"/api/graphs/{gid}/image-exports", json=body)


def get_report(api, rid, **kw):
    return api.get(f"/api/reports/{rid}", **kw)


def get_file(api, rid, **kw):
    return api.get(f"/api/reports/{rid}/file", **kw)


def wait_report(api, rid, timeout=120):
    """Espera a `done` o `error`; devuelve el cuerpo del estado."""
    end = time.time() + timeout
    last = None
    while time.time() < end:
        r = get_report(api, rid)
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.5)
    pytest.fail(f"el informe {rid} no termina en {timeout}s: {last}")


def request_ok(api, gid, body=None, timeout=120):
    """Pide un informe (202), espera a que termine y exige `done`."""
    r = post_report(api, gid, body)
    assert r.status_code == 202, r.text
    rep = wait_report(api, r.json()["id"], timeout)
    assert rep["status"] == "done", rep
    return rep


def settle(api, r, timeout=120):
    """Si la petición creó un informe (202), espera a que acabe para liberar el cupo del usuario."""
    if r.status_code == 202:
        return wait_report(api, r.json()["id"], timeout)
    return None


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- datos ---


def seed(g, n=3):
    """n entidades de texto en el grafo; devuelve la lista de ids (en orden)."""
    tmps = [f"e{i}" for i in range(n)]
    ids, _ = g.add(*[ent(t, "rastro.Phrase", f"valor {t}") for t in tmps])
    return [ids[t] for t in tmps]


def fill(g, n, chunk=500):
    """n entidades en bloques; devuelve la lista de ids."""
    out = []
    for start in range(0, n, chunk):
        tmps = [f"b{i}" for i in range(start, min(n, start + chunk))]
        body = g.ok([add_ents(*[ent(t, "rastro.Phrase", f"v{t}") for t in tmps])])
        for e in body["results"][0]["effects"]:
            if e["kind"] == "id_map":
                out.append(e["id"])
    return out


def member(make_user, owner, case_id, role="editor", global_role="analyst"):
    u = make_user(global_role)
    add_member(owner.api, case_id, u.id, role)
    return u


def audit_dump(admin, case_id, action):
    return audit_entries(admin, case_id=case_id, action=action)


class AuditMark:
    """Marca las entradas ya existentes de una acción; `new()` devuelve solo las posteriores."""

    def __init__(self, admin, case_id, action):
        self.admin, self.case_id, self.action = admin, case_id, action
        self.seen = {e["id"] for e in audit_dump(admin, case_id, action)}

    def new(self):
        return [
            e for e in audit_dump(self.admin, self.case_id, self.action) if e["id"] not in self.seen
        ]


def entries_text(entries) -> str:
    return json.dumps(entries)


def rand_uuid() -> str:
    return str(uuid.uuid4())
