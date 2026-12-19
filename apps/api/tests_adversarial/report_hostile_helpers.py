"""Utilidades de las pruebas adversariales de informes hostiles (F4b-04/06), caja negra vía HTTP."""

import base64
import io
import socket
import struct
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from helpers import BASE_URL

TERMINAL = ("done", "error")
LEAK_WORDS = (
    "Traceback",
    'File "/',
    "/app/",
    "/usr/",
    "site-packages",
    "sqlalchemy",
    "asyncpg",
    "PIL.",
    "weasyprint",
    "Pillow",
    ".py",
)


# ---------------------------------------------------------------- listener «interno»


class Listener:
    """Servidor HTTP en 0.0.0.0 que apunta cada petición recibida: nada debe llegar a él."""

    def __init__(self):
        self.hits: list[str] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _rec(self):
                outer.hits.append(f"{self.command} {self.path}")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"x")

            do_GET = do_POST = do_HEAD = _rec

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("0.0.0.0", 0), H)
        self.port = self.srv.server_address[1]
        self.host = gateway_ip()
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base(self) -> str:
        return f"http://{self.host}:{self.port}"

    def reachable(self) -> bool:
        """Comprueba que el puerto responde en la IP del puente (como lo vería el contenedor)."""
        try:
            with socket.create_connection((self.host, self.port), timeout=3):
                pass
        except OSError:
            return False
        self.hits.clear()
        return True

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def gateway_ip() -> str:
    """IP del anfitrión en la red de la API (la API en a.b.c.4 => puente a.b.c.1)."""
    host = urlparse(BASE_URL).hostname or "127.0.0.1"
    parts = host.split(".")
    if len(parts) == 4 and parts[0] != "127":
        return ".".join(parts[:3] + ["1"])
    return "172.17.0.1"


# ---------------------------------------------------------------- informes


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def request_report(api, gid, fmt="core.pdf", **over):
    body = {"format": fmt, **over}
    return api.post(f"/api/graphs/{gid}/reports", json=body)


def wait_report(api, rid, timeout=150):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        r = api.get(f"/api/reports/{rid}")
        assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
        last = r.json()
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.5)
    raise AssertionError(f"el informe {rid} no acabó en {timeout}s: {last}")


def make_report(api, gid, fmt="core.pdf", **over):
    """Pide un informe, espera a `done` y lo descarga. Devuelve (estado, respuesta del fichero)."""
    r = request_report(api, gid, fmt, **over)
    assert r.status_code == 202, f"{r.status_code}: {r.text[:400]}"
    st = wait_report(api, r.json()["id"])
    assert st["status"] == "done", f"informe en error: {st}"
    f = api.get(f"/api/reports/{st['id']}/file")
    assert f.status_code == 200, f"{f.status_code}: {f.text[:300]}"
    return st, f


def settle_report(api, gid, fmt="core.pdf", **over):
    """Como make_report, pero si la petición se rechaza devuelve (None, respuesta)."""
    r = request_report(api, gid, fmt, **over)
    if r.status_code != 202:
        return None, r
    return wait_report(api, r.json()["id"]), r


def no_leaks(text):
    for w in LEAK_WORDS:
        assert w not in text, f"fuga ({w}): {text[:400]}"


def alive(api):
    r = api.get("/api/auth/me", timeout=15)
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- extracción de texto


def squash(s: str) -> str:
    """Quita todo el espacio en blanco: el PDF parte y recoloca líneas."""
    return "".join(s.split())


def pdf_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader

    rd = PdfReader(io.BytesIO(data))
    # pypdf devuelve NUL entre glifos con ciertas fuentes subconjunto: no son texto del informe.
    return [(p.extract_text() or "").replace("\x00", "") for p in rd.pages]


def docx_doc(data: bytes):
    import docx

    return docx.Document(io.BytesIO(data))


def _table_text(tables) -> list[str]:
    out = []
    for t in tables:
        for row in t.rows:
            for cell in row.cells:
                out.append(cell.text)
                out += _table_text(cell.tables)
    return out


def docx_body_text(data: bytes) -> str:
    d = docx_doc(data)
    return "\n".join([p.text for p in d.paragraphs] + _table_text(d.tables))


def docx_marks(data: bytes) -> list[str]:
    """Texto de cabeceras y pies de cada sección (incluida la primera página y las pares)."""
    d = docx_doc(data)
    out = []
    for s in d.sections:
        for part in (
            s.header,
            s.footer,
            s.first_page_header,
            s.first_page_footer,
            s.even_page_header,
            s.even_page_footer,
        ):
            out.append("\n".join([p.text for p in part.paragraphs] + _table_text(part.tables)))
    return out


def docx_full_text(data: bytes) -> str:
    return docx_body_text(data) + "\n" + "\n".join(docx_marks(data))


def docx_raw_xml(data: bytes) -> str:
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(data))
    return "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))


# ---------------------------------------------------------------- PNG a mano


def chunk(tag: bytes, body: bytes, crc=None) -> bytes:
    c = zlib.crc32(tag + body) if crc is None else crc
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", c)


SIG = b"\x89PNG\r\n\x1a\n"


def ihdr(w, h, depth=8, color=2) -> bytes:
    return chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, color, 0, 0, 0))


def raw_row_bytes(w, depth, color) -> int:
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    return (w * channels * depth + 7) // 8


def idat_zeros(w, h, depth=8, color=2) -> bytes:
    """IDAT con filas a cero, comprimidas por trozos (sin cargar todo en memoria)."""
    row = b"\x00" + bytes(raw_row_bytes(w, depth, color))
    co = zlib.compressobj(9)
    out = bytearray()
    batch = row * min(h, 256)
    full, rest = divmod(h, 256)
    for _ in range(full):
        out += co.compress(batch)
    if rest:
        out += co.compress(row * rest)
    out += co.flush()
    return bytes(out)


def png(w=4, h=4, *, depth=8, color=2, extra=b"", idat=None, trailer=b"", crc_idat=None) -> bytes:
    """PNG válido (filas a cero) con chunks extra antes de IDAT y datos tras IEND."""
    data = idat_zeros(w, h, depth, color) if idat is None else idat
    return (
        SIG
        + ihdr(w, h, depth, color)
        + extra
        + chunk(b"IDAT", data, crc_idat)
        + chunk(b"IEND", b"")
        + trailer
    )


def text_chunk(key: str, value: str) -> bytes:
    return chunk(b"tEXt", key.encode("latin-1") + b"\x00" + value.encode("latin-1"))
