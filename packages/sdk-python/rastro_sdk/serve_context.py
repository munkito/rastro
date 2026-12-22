"""Contexto real de `rastro-sdk serve`: lo que ve un transform que corre en un servidor remoto."""

import hashlib
from typing import Any

import httpx

from rastro_sdk.context import LogLevel
from rastro_sdk.datasets import NoDatasets
from rastro_sdk.results import OutEntity

USER_AGENT = "rastro-remote/1 (rastro-sdk serve)"
MIN_TOKEN_CHARS = 32
MAX_MESSAGES = 200
MAX_MESSAGE_CHARS = 1000


def make_http_client() -> httpx.AsyncClient:
    """Cliente `httpx` normal: quien despliega el servidor responde de su red (sin SSRF)."""
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(20.0, connect=5.0),
        follow_redirects=True,
    )


class ServeContext:
    """Un contexto por petición. Los mensajes de `log` vuelven en la respuesta."""

    def __init__(self, *, limit: int, settings: dict[str, Any], http: httpx.AsyncClient) -> None:
        self.limit = limit
        self.settings = settings
        self.api_key: str | None = None
        self.http = http
        self.datasets = NoDatasets()  # los conjuntos solo existen en el worker
        self.messages: list[dict[str, str]] = []

    def log(self, level: LogLevel, message: str) -> None:
        if len(self.messages) < MAX_MESSAGES:
            self.messages.append({"level": level, "text": str(message)[:MAX_MESSAGE_CHARS]})

    def progress(self, done: int, total: int) -> None:
        return None

    def raw(self, body: bytes, url: str) -> str:
        """No se guarda: el servidor remoto no tiene caso. Devuelve el SHA-256."""
        return hashlib.sha256(body).hexdigest()

    def cancelled(self) -> bool:
        return False

    def entity(
        self,
        type_id: str,
        value: str,
        *,
        link_label: str = "",
        properties: dict[str, Any] | None = None,
    ) -> OutEntity:
        return OutEntity(
            type_id=type_id, value=value, properties=dict(properties or {}), link_label=link_label
        )
