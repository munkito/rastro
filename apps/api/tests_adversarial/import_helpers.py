"""Utilidades de las pruebas adversariales de F4a (importar/exportar), caja negra vía HTTP."""

import io
import json
import re
import socket
import time
import zipfile
import zlib
from urllib.parse import urlparse

from helpers import BASE_URL, COOKIE, CSRF, add_member, case_payload  # noqa: F401

MAX_BYTES = 50 * 1024 * 1024
TERMINAL = ("done", "error", "cancelled")
LEAK_WORDS = (
    "Traceback",
    'File "/',
    "/app/",
    "/usr/",
    "site-packages",
    "sqlalchemy",
    "asyncpg",
    "defusedxml",
    "root:x:",
    "/etc/passwd",
    '.py"',
)
TABLE_CSV = b"dominio,ip\nexample.com,10.0.0.1\nexample.org,10.0.0.2\n"


def table_mapping(**over):
    m = {
        "header": True,
        "columns": [
            {"index": 0, "role": "entity", "type_id": "rastro.Domain"},
            {"index": 1, "role": "entity", "type_id": "rastro.IPv4Address"},
        ],
        "links": [{"source": 0, "target": 1, "label": "resuelve"}],
    }
    m.update(over)
    return m


def upload(api, gid, data, filename="datos.csv", fmt=None, sheet=None, **kw):
    params = {"filename": filename}
    if fmt:
        params["format"] = fmt
    if sheet:
        params["sheet"] = sheet
    return api.post(
        f"/api/graphs/{gid}/imports",
        params=params,
        content=data,
        headers={"Content-Type": "application/octet-stream"},
        **kw,
    )


def imp_obj(resp):
    """El objeto `import` de una respuesta (GET lo devuelve tal cual o envuelto en {"import": ...})."""
    j = resp.json()
    return j["import"] if isinstance(j, dict) and "import" in j else j


def wait_import(api, iid, timeout=90):
    """Sondea GET /api/imports/{id} hasta un estado final. Devuelve el objeto `import`."""
    end = time.time() + timeout
    last = None
    while time.time() < end:
        r = api.get(f"/api/imports/{iid}")
        assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
        last = imp_obj(r)
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.4)
    raise AssertionError(f"la importación {iid} no acabó en {timeout}s: {last}")


def no_leaks(text):
    for w in LEAK_WORDS:
        assert w not in text, f"fuga ({w}): {text[:400]}"


def alive(api):
    """La API sigue respondiendo (no se ha colgado ni caído)."""
    r = api.get("/api/auth/me", timeout=15)
    assert r.status_code == 200, r.text


def start(api, iid, mapping, **kw):
    return api.post(f"/api/imports/{iid}/start", json={"mapping": mapping}, **kw)


def settle(api, gid, data, filename, mapping=None, fmt=None, expect_reject=True, timeout=120):
    """Sube un fichero hostil y lo lleva hasta el final.

    Devuelve ("upload", resp) si la subida lo rechaza (4xx) o ("import", obj) con el estado final.
    Falla ante 5xx, fugas de internals o si la importación acaba en `done` cuando expect_reject.
    """
    r = upload(api, gid, data, filename, fmt=fmt)
    assert r.status_code < 500, f"subida {r.status_code}: {r.text[:300]}"
    no_leaks(r.text)
    if r.status_code != 201:
        assert 400 <= r.status_code < 500, r.text[:300]
        alive(api)
        return "upload", r
    imp = r.json()["import"]
    if imp["status"] == "awaiting_mapping":
        rs = start(api, imp["id"], mapping or table_mapping())
        assert rs.status_code < 500, f"start {rs.status_code}: {rs.text[:300]}"
        no_leaks(rs.text)
        if rs.status_code >= 400:
            alive(api)
            return "upload", rs
    final = wait_import(api, imp["id"], timeout)
    no_leaks(json.dumps(final))
    if expect_reject:
        assert final["status"] == "error", f"debía rechazarse: {json.dumps(final)[:400]}"
        assert final.get("error"), final
    alive(api)
    return "import", final


# ---------------------------------------------------------------- ZIP / XML builders


def make_zip(files: dict, compress=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compress) as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name), data, compress_type=compress)
    return buf.getvalue()


def zero_bomb_zip(name: str, size: int, extra: dict | None = None) -> bytes:
    """ZIP con un fichero de `size` bytes a cero escrito por trozos (se comprime ~1000:1)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n, d in (extra or {}).items():
            z.writestr(n, d)
        with z.open(zipfile.ZipInfo(name), "w", force_zip64=True) as f:
            chunk = bytes(1 << 20)
            for _ in range(size >> 20):
                f.write(chunk)
    return buf.getvalue()


def symlink_zip(files: dict, link: str, target: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
        zi = zipfile.ZipInfo(link)
        zi.create_system = 3
        zi.external_attr = 0o120777 << 16
        z.writestr(zi, target)
    return buf.getvalue()


def encrypted_zip(files: dict) -> bytes:
    """Marca como cifradas (bit 0 del indicador general) las entradas de un ZIP normal."""
    raw = bytearray(make_zip(files))
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = 0
        while (i := raw.find(sig, i)) != -1:
            raw[i + off] |= 0x01
            i += 4
    return bytes(raw)


GRAPHML_NS = "http://graphml.graphdrawing.org/xmlns"


def graphml(body_nodes='<node id="n1"><data key="d0">example.com</data></node>', prolog="", pad=""):
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{prolog}<graphml xmlns="{GRAPHML_NS}">'
        '<key id="d0" for="node" attr.name="value" attr.type="string"/>'
        f'<key id="d1" for="node" attr.name="type" attr.type="string"/>{pad}'
        f'<graph edgedefault="directed">{body_nodes}</graph></graphml>'
    ).encode()


DTD_XXE = '<!DOCTYPE g [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
DTD_PLAIN = "<!DOCTYPE graphml>"
LAUGHS = (
    '<!DOCTYPE g [<!ENTITY a "aaaaaaaaaa">'
    + "".join(
        f'<!ENTITY {c} "{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}'
        f'{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}{"&" + p + ";"}">'
        for p, c in zip("abcdefgh", "bcdefghi", strict=True)
    )
    + "]>"
)
LAUGHS_NODE = '<node id="n1"><data key="d0">&i;</data></node>'


def xlsx(
    sheet_xml=None, shared=None, extra=None, rows=(("dominio", "ip"), ("example.com", "10.0.0.1"))
):
    def cell(ref, v):
        return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'

    body = "".join(
        f'<row r="{i + 1}">'
        + "".join(cell(f"{'ABCDEFGH'[j]}{i + 1}", v) for j, v in enumerate(r))
        + "</row>"
        for i, r in enumerate(rows)
    )
    sheet = sheet_xml or (
        '<?xml version="1.0" encoding="UTF-8"?><worksheet '
        'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{body}</sheetData></worksheet>"
    )
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    )
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Hoja1" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wbrels = (
        '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    )
    files = {
        "[Content_Types].xml": ct,
        "_rels/.rels": rels,
        "xl/workbook.xml": wb,
        "xl/_rels/workbook.xml.rels": wbrels,
        "xl/worksheets/sheet1.xml": sheet,
    }
    if shared is not None:
        files["xl/sharedStrings.xml"] = shared
    files.update(extra or {})
    return make_zip(files)


# ---------------------------------------------------------------- .rastro (a partir de una exportación real)


def unzip(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def rewrite_rastro(data: bytes, replace: dict) -> bytes:
    """Cambia ficheros de un .rastro y arregla en el manifiesto su SHA-256 y tamaño (mejor esfuerzo)."""
    import hashlib

    files = unzip(data)
    man = files["manifest.json"].decode()
    for name, new in replace.items():
        old = files.get(name, b"")
        man = man.replace(hashlib.sha256(old).hexdigest(), hashlib.sha256(new).hexdigest())
        man = re.sub(rf'("size"\s*:\s*){len(old)}\b', rf"\g<1>{len(new)}", man)
        files[name] = new
    files["manifest.json"] = man.encode()
    return make_zip(files)


# ---------------------------------------------------------------- sockets en crudo


def raw_request(path, headers: dict, body: bytes = b"", method="POST", wait=15, close_write=False):
    """Envía una petición HTTP/1.1 escrita a mano (para cabeceras mentirosas). Devuelve (status, texto)."""
    u = urlparse(BASE_URL)
    s = socket.create_connection((u.hostname, u.port or 80), timeout=wait)
    h = {"Host": f"{u.hostname}:{u.port}", "Connection": "close", **headers}
    head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
    try:
        s.sendall(head.encode() + body)
        if close_write:
            s.shutdown(socket.SHUT_WR)
        out = b""
        try:
            while True:
                c = s.recv(65536)
                if not c:
                    break
                out += c
        except TimeoutError:
            pass
    finally:
        s.close()
    if not out:
        return 0, ""
    line = out.split(b"\r\n", 1)[0].decode(errors="replace")
    return int(line.split()[1]), out.decode(errors="replace")


def auth_headers(api, **extra):
    return {
        "Cookie": f"{COOKIE}={api.cookie}",
        **CSRF,
        "Content-Type": "application/octet-stream",
        **extra,
    }


def deflated_size(data: bytes) -> int:
    return len(zlib.compress(data))
