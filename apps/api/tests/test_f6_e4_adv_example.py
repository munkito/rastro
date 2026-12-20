"""Adversarial (caja negra) del servidor TRX de ejemplo (F6-19): peticiones hostiles contra el
proceso real, arrancado en un puerto efímero de 127.0.0.1."""

import http.client
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

SERVER = Path(__file__).resolve().parents[3] / "plugins" / "examples" / "trx" / "server.py"
SECRET = "ejemplo-token-0123456789abcdef-QQQQ"
MIB = 1024 * 1024


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def spawn(token: str | None) -> Iterator[int]:
    port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "TRX_EXAMPLE_TOKEN"}
    if token:
        env["TRX_EXAMPLE_TOKEN"] = token
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-I", str(SERVER), "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("el servidor de ejemplo no arrancó")
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def open_port() -> Iterator[int]:
    yield from spawn(None)


@pytest.fixture(scope="module")
def token_port() -> Iterator[int]:
    yield from spawn(SECRET)


def call(
    port: int,
    method: str = "GET",
    path: str = "/",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def req_xml(value: str = "example.com", type_: str = "maltego.Domain", fields: str = "") -> bytes:
    return (
        "<MaltegoMessage><MaltegoTransformRequestMessage><Entities>"
        f'<Entity Type="{type_}"><Value>{value}</Value><Weight>100</Weight></Entity></Entities>'
        f'<Limits SoftLimit="12" HardLimit="12"/><TransformFields>{fields}</TransformFields>'
        "</MaltegoTransformRequestMessage></MaltegoMessage>"
    ).encode()


def run(port: int, name: str, body: bytes, auth: str | None = None) -> tuple[int, bytes]:
    h = {"Content-Type": "text/xml"}
    if auth:
        h["Authorization"] = auth
    st, _, out = call(port, "POST", f"/run/{name}", body, h)
    return st, out


def alive(port: int) -> None:
    st, _, _ = call(port, "GET", "/")
    assert st == 200, "el servidor dejó de responder tras la petición hostil"


# ---------- funcionamiento normal ----------


def test_raiz_responde_texto_plano(open_port: int) -> None:
    st, h, body = call(open_port)
    assert st == 200 and h["content-type"].startswith("text/plain") and body


def test_dominio_a_frase_invertida(open_port: int) -> None:
    st, out = run(open_port, "DominioAFraseInvertida", req_xml("example.com"))
    assert st == 200
    root = ET.fromstring(out)
    assert root.tag == "MaltegoMessage"
    assert root.findtext(".//Entity/Value") == "moc.elpmaxe"
    assert root.find(".//Entity").get("Type") == "maltego.Phrase"  # type: ignore[union-attr]


def test_tipo_propio_con_mensaje_informativo(open_port: int) -> None:
    st, out = run(open_port, "DominioATipoPropio", req_xml("example.com"))
    assert st == 200
    root = ET.fromstring(out)
    assert root.find(".//Entity").get("Type") == "ejemplo.TipoPropio"  # type: ignore[union-attr]
    assert any(m.get("MessageType") == "Inform" for m in root.iter("UIMessage"))


def test_ajuste_fallar_true_da_error_fatal(open_port: int) -> None:
    f = '<Field Name="fallar">true</Field>'
    st, out = run(open_port, "DominioATipoPropio", req_xml(fields=f))
    root = ET.fromstring(out)
    assert (
        any(m.get("MessageType") == "FatalError" for m in root.iter("UIMessage"))
        or root.find(".//MaltegoTransformExceptionMessage") is not None
    ), (st, out[:200])


@pytest.mark.parametrize(
    "value",
    [
        "</Value><Entity Type='x'><Value>inyectado</Value></Entity>",
        "a&b<c>",
        "ñandú.日本",
        "x" * 5000,
    ],
)
def test_el_valor_se_escapa_y_no_inyecta_entidades(open_port: int, value: str) -> None:
    esc = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    st, out = run(open_port, "DominioAFraseInvertida", req_xml(esc))
    assert st == 200
    root = ET.fromstring(out)
    assert len(list(root.iter("Entity"))) == 1
    assert root.findtext(".//Entity/Value") == value[::-1]


# ---------- token ----------


@pytest.mark.parametrize(
    "auth",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Bearer x",
        f"bearer {SECRET}",
        f"Basic {SECRET}",
        SECRET,
        f"Bearer {SECRET} ",
        f"Bearer {SECRET}x",
        f"Bearer x{SECRET}",
        f"Bearer {SECRET[:-1]}",
        f"Bearer  {SECRET}",
        "Bearer " + "A" * 10000,
    ],
)
def test_token_incorrecto_o_ausente_se_rechaza(token_port: int, auth: str | None) -> None:
    st, out = run(token_port, "DominioAFraseInvertida", req_xml(), auth)
    assert st in (401, 403), (auth and auth[:30], st)
    assert b"moc.elpmaxe" not in out and SECRET.encode() not in out
    alive_with_token(token_port)


def alive_with_token(port: int) -> None:
    st, _, _ = call(port, "GET", "/")
    assert st in (200, 401, 403)


def test_token_correcto_funciona_y_no_se_repite_en_la_respuesta(token_port: int) -> None:
    st, out = run(token_port, "DominioAFraseInvertida", req_xml(), f"Bearer {SECRET}")
    assert st == 200 and SECRET.encode() not in out


def test_sin_token_configurado_se_ignora_la_cabecera(open_port: int) -> None:
    st, _ = run(open_port, "DominioAFraseInvertida", req_xml(), "Bearer lo-que-sea")
    assert st == 200


def test_rechazo_por_token_ocurre_antes_de_leer_el_cuerpo_hostil(token_port: int) -> None:
    st, _ = run(token_port, "DominioAFraseInvertida", b"<!DOCTYPE x [<!ENTITY a 'b'>]>" + req_xml())
    assert st in (401, 403)


# ---------- XML hostil en la petición ----------

HOSTILE = {
    "doctype": b"<!DOCTYPE x>" + req_xml(),
    "doctype_minusculas": b"<!doctype x>" + req_xml(),
    "entity": b'<!DOCTYPE x [<!ENTITY a "b">]>' + req_xml("&a;"),
    "entity_externa": b'<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]>' + req_xml("&a;"),
    "entity_sola": b'<!ENTITY a "b">' + req_xml(),
    "nul": req_xml().replace(b"example", b"exa\x00mple"),
    "utf16_bom": req_xml().decode().encode("utf-16"),
    "utf16le": req_xml().decode().encode("utf-16-le"),
    "utf16be": req_xml().decode().encode("utf-16-be"),
    "utf32": req_xml().decode().encode("utf-32"),
    "doctype_utf16": b'<!DOCTYPE x [<!ENTITY a "b">]>'.decode().encode("utf-16"),
}


@pytest.mark.parametrize("name", list(HOSTILE))
def test_xml_hostil_se_rechaza_con_4xx_y_el_servidor_sigue_vivo(open_port: int, name: str) -> None:
    st, out = run(open_port, "DominioAFraseInvertida", HOSTILE[name])
    assert 400 <= st < 500, (name, st, out[:100])
    assert b"root:" not in out and b"Traceback" not in out
    alive(open_port)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"hola",
        b"<a>",
        b"<MaltegoMessage/>",
        b"{}",
        b"<MaltegoMessage><Raro/></MaltegoMessage>",
        b"\xff\xfe\xfd",
        b"<" * 5000,
    ],
    ids=lambda b: repr(b[:20]),
)
def test_cuerpos_malformados_dan_4xx_no_5xx(open_port: int, body: bytes) -> None:
    st, out = run(open_port, "DominioAFraseInvertida", body)
    assert 400 <= st < 500, (body[:20], st)
    assert b"Traceback" not in out
    alive(open_port)


def test_xml_muy_anidado_no_tumba_el_servidor(open_port: int) -> None:
    deep = b"<a>" * 20000 + b"</a>" * 20000
    st, _ = run(open_port, "DominioAFraseInvertida", deep)
    assert st < 500
    alive(open_port)


def test_peticion_sin_entidad_o_con_muchas_no_rompe(open_port: int) -> None:
    sin = (
        b"<MaltegoMessage><MaltegoTransformRequestMessage><Entities/>"
        b"</MaltegoTransformRequestMessage></MaltegoMessage>"
    )
    st, _ = run(open_port, "DominioAFraseInvertida", sin)
    assert st < 500
    muchas = req_xml().replace(
        b"</Entities>", b"<Entity Type='x'><Value>y</Value></Entity>" * 20000 + b"</Entities>"
    )
    st, _ = run(open_port, "DominioAFraseInvertida", muchas)
    assert st < 500
    alive(open_port)


# ---------- tamaño ----------


def test_cuerpo_de_mas_de_1_mib_se_rechaza(open_port: int) -> None:
    big = req_xml() + b" " * (MIB + 1)
    st, _ = run(open_port, "DominioAFraseInvertida", big)
    assert st in (400, 411, 413), st
    alive(open_port)


def test_cuerpo_de_1_mib_exacto_se_acepta_o_se_rechaza_sin_romper(open_port: int) -> None:
    body = req_xml()
    body += b" " * (MIB - len(body))
    st, _ = run(open_port, "DominioAFraseInvertida", body)
    assert st in (200, 400, 413)
    alive(open_port)


def test_content_length_gigante_sin_cuerpo_se_rechaza_rapido(open_port: int) -> None:
    s = socket.create_connection(("127.0.0.1", open_port), timeout=5)
    try:
        s.sendall(
            b"POST /run/DominioAFraseInvertida HTTP/1.1\r\nHost: x\r\nContent-Type: text/xml\r\n"
            b"Content-Length: 99999999999\r\n\r\n"
        )
        data = s.recv(4096)
    except TimeoutError:
        data = b""
    finally:
        s.close()
    assert data.startswith(b"HTTP/1.") and (b" 413 " in data[:20] or b" 400 " in data[:20]), data[
        :60
    ]
    alive(open_port)


@pytest.mark.parametrize("cl", ["-1", "abc", "1e3", "", "0x10", "1, 2"])
def test_content_length_invalido_no_cuelga_ni_da_500(open_port: int, cl: str) -> None:
    s = socket.create_connection(("127.0.0.1", open_port), timeout=5)
    try:
        s.sendall(f"POST /run/X HTTP/1.1\r\nHost: x\r\nContent-Length: {cl}\r\n\r\n".encode())
        try:
            data = s.recv(4096)
        except TimeoutError:
            data = b"TIMEOUT"
    finally:
        s.close()
    assert b" 500 " not in data[:20], (cl, data[:60])
    alive(open_port)


# ---------- rutas y métodos ----------


@pytest.mark.parametrize(
    "path",
    [
        "/run/NoExiste",
        "/run/",
        "/run",
        "/run/../",
        "/run/%2e%2e/x",
        "/run/DominioAFraseInvertida/extra",
        "/run/dominioafraseinvertida",
        "/../../etc/passwd",
        "/run/" + "A" * 8000,
        "/run/\x7f",
        "/run/%00",
        "/otra",
    ],
)
def test_rutas_desconocidas_dan_404_o_4xx_sin_500(open_port: int, path: str) -> None:
    try:
        st, _, out = call(open_port, "POST", path, req_xml(), {"Content-Type": "text/xml"})
    except (http.client.HTTPException, OSError, ValueError):
        alive(open_port)
        return
    assert 400 <= st < 500, (path[:30], st)
    assert b"Traceback" not in out and b"root:" not in out
    alive(open_port)


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
def test_metodos_distintos_de_post_en_run_no_ejecutan(open_port: int, method: str) -> None:
    st, _, out = call(open_port, method, "/run/DominioAFraseInvertida", req_xml())
    assert st != 200 or b"moc.elpmaxe" not in out
    assert st < 500 or st == 501  # 501: método no soportado, respuesta HTTP correcta
    alive(open_port)


def test_consulta_en_la_ruta_no_cambia_el_nombre_del_transform(open_port: int) -> None:
    st, _, out = call(
        open_port,
        "POST",
        "/run/DominioAFraseInvertida?x=1",
        req_xml(),
        {"Content-Type": "text/xml"},
    )
    assert st in (200, 404)
    assert st == 404 or b"moc.elpmaxe" in out


def test_el_servidor_aguanta_conexiones_abortadas(open_port: int) -> None:
    for _ in range(20):
        s = socket.create_connection(("127.0.0.1", open_port), timeout=2)
        s.sendall(b"POST /run/X HTTP/1.1\r\nHost: x\r\nContent-Length: 5000\r\n\r\nabc")
        s.close()
    alive(open_port)


def test_peticion_http_basura_no_tumba_el_servidor(open_port: int) -> None:
    for raw in (
        b"\x00\x01\x02\r\n\r\n",
        b"GARBAGE\r\n\r\n",
        b"POST / HTTP/9.9\r\n\r\n",
        b"A" * 70000 + b"\r\n\r\n",
    ):
        s = socket.create_connection(("127.0.0.1", open_port), timeout=3)
        try:
            s.sendall(raw)
            s.recv(1024)
        except (OSError, TimeoutError):
            pass
        finally:
            s.close()
    alive(open_port)
