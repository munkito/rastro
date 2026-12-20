"""Servidor TRX de prueba de Rastro (F6 · E4). Solo biblioteca estándar.

Implementación propia del formato de cable TRX para probar el adaptador de Rastro: dos transforms
sin red y sin datos personales.

- `POST /run/DominioAFraseInvertida`: dominio → frase con el dominio al revés.
- `POST /run/DominioATipoPropio`: dominio → una entidad de un tipo que Rastro no conoce y un
  mensaje informativo; con el ajuste `fallar` = `true`, responde un error fatal.
- `GET /`: texto plano, para la prueba de conexión de Rastro.

Token opcional: si `TRX_EXAMPLE_TOKEN` tiene valor, se exige `Authorization: Bearer <token>`.
No es un plugin del servidor de Rastro (no hay `package.yaml`): se arranca aparte.
"""

import argparse
import hmac
import os
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 1024 * 1024


def _reverse(value: str, settings: dict[str, str]) -> tuple[list[tuple[str, str, str]], list]:
    return [("maltego.Phrase", value[::-1], "al revés")], []


def _custom(value: str, settings: dict[str, str]) -> tuple[list[tuple[str, str, str]], list]:
    if settings.get("fallar", "").lower() == "true":
        return [], [("FatalError", "fallo pedido con el ajuste fallar")]
    return (
        [("ejemplo.TipoPropio", f"propio:{value}", "tipo propio")],
        [("Inform", f"1 entidad de tipo propio para {value}")],
    )


TRANSFORMS = {"DominioAFraseInvertida": _reverse, "DominioATipoPropio": _custom}


def parse_request(body: bytes) -> tuple[str, str, dict[str, str]]:
    """(tipo, valor, ajustes) de la petición. ValueError si no vale."""
    upper = body.upper()
    # sin NUL: así una codificación de 2 bytes (UTF-16) no esconde un DOCTYPE a la búsqueda
    if len(body) > MAX_BODY or b"\x00" in body or b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError("petición rechazada")
    root = ET.fromstring(body)  # noqa: S314 (sin DTD ni entidades: se rechazan arriba)
    req = root.find("MaltegoTransformRequestMessage")
    entity = None if req is None else req.find("Entities/Entity")
    if req is None or entity is None:
        raise ValueError("falta la entidad")
    settings = {f.get("Name", ""): (f.text or "") for f in req.findall("TransformFields/Field")}
    return entity.get("Type", ""), (entity.findtext("Value") or "").strip(), settings


def build_response(entities: list[tuple[str, str, str]], messages: list) -> bytes:
    root = ET.Element("MaltegoMessage")
    resp = ET.SubElement(root, "MaltegoTransformResponseMessage")
    ents = ET.SubElement(resp, "Entities")
    for kind, value, label in entities:
        e = ET.SubElement(ents, "Entity", Type=kind)
        ET.SubElement(e, "Value").text = value
        ET.SubElement(e, "Weight").text = "100"
        extra = ET.SubElement(e, "AdditionalFields")
        ET.SubElement(
            extra, "Field", Name="link#maltego.link.label", DisplayName="Etiqueta"
        ).text = label
        ET.SubElement(extra, "Field", Name="origen", DisplayName="Origen").text = "ejemplo"
    ui = ET.SubElement(resp, "UIMessages")
    for kind, text in messages:
        ET.SubElement(ui, "UIMessage", MessageType=kind).text = text
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


class Handler(BaseHTTPRequestHandler):
    server_version = "rastro-trx-ejemplo/1.0"

    def log_message(self, format: str, *args: object) -> None:  # sin registro por petición
        return

    def _send(self, status: int, body: bytes, ctype: str = "text/xml; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        token = os.environ.get("TRX_EXAMPLE_TOKEN", "")
        if not token:
            return True
        got = self.headers.get("Authorization", "")
        return hmac.compare_digest(got.encode(), f"Bearer {token}".encode())

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(401, b"no autorizado", "text/plain; charset=utf-8")
            return
        self._send(200, b"servidor TRX de ejemplo", "text/plain; charset=utf-8")

    def do_POST(self) -> None:
        if not self._authorized():
            self._send(401, b"no autorizado", "text/plain; charset=utf-8")
            return
        name = self.path.removeprefix("/run/")
        func = TRANSFORMS.get(name) if self.path.startswith("/run/") else None
        if func is None:
            self._send(404, b"transform desconocido", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(413, b"demasiado grande", "text/plain; charset=utf-8")
            return
        try:
            kind, value, settings = parse_request(self.rfile.read(length))
        except (ValueError, ET.ParseError):
            self._send(400, b"peticion no valida", "text/plain; charset=utf-8")
            return
        if kind != "maltego.Domain" or not value:
            self._send(200, build_response([], [("PartialError", "se espera un dominio")]))
            return
        self._send(200, build_response(*func(value, settings)))


def make_server(host: str = "127.0.0.1", port: int = 8091) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor TRX de prueba de Rastro")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    make_server(args.host, args.port).serve_forever()


if __name__ == "__main__":
    main()
