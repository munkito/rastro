"""`TransformContext` real del worker (F2-02).

La clave de API se tacha en todo lo que sale de aquí (log y errores). `log` y `progress` se
publican en el canal de la ejecución sin bloquear al transform; `cancelled()` lee una marca que
otra tarea refresca desde Redis (cancelación cooperativa).
"""

import asyncio
import hashlib
import json
from collections.abc import Callable, Coroutine
from typing import Any
from urllib.parse import quote, quote_plus

from rastro_api.core.transforms.apply import RawResponse
from rastro_api.core.transforms.http import SafeClient
from rastro_sdk import OutEntity
from rastro_sdk.context import LogLevel
from rastro_sdk.datasets import NoDatasets
from rastro_worker.sanitize import clean_text

MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
MAX_LOG_CHARS = 2000
MAX_LOG_LINES = 500

Publish = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


def redact(text: str, secret: str | None) -> str:
    """Tacha la clave tal cual y en sus formas codificadas para URL (`+`, `/`, `=`, espacios…)."""
    if not secret:
        return text
    forms = {secret, quote(secret, safe=""), quote_plus(secret, safe=""), quote(secret)}
    forms |= {f.lower() for f in forms if "%" in f}  # %2b además de %2B
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, "***")
    return text


class WorkerContext:
    def __init__(
        self,
        *,
        limit: int,
        settings: dict[str, Any],
        api_key: str | None,
        http: SafeClient,
        keep_evidence: bool,
        publish: Publish,
        job_id: str,
        datasets: Any = None,
        contact_email: str | None = None,
    ) -> None:
        self.limit = limit
        self.settings = dict(settings)
        self.api_key = api_key
        self.http = http
        # F6b-1: lector de los conjuntos declarados (`ctx.datasets`) y correo de contacto
        # (`RASTRO_CONTACT_EMAIL`, None si falta o es inválido)
        self.datasets = datasets if datasets is not None else NoDatasets()
        self.contact_email = contact_email
        self.raws: list[RawResponse] = []
        self._keep = keep_evidence
        self._publish = publish
        self._job_id = job_id
        self._cancelled = False
        self._tasks: set[asyncio.Task[None]] = set()
        self._lines = 0

    def _emit(self, event: dict[str, Any]) -> None:
        task = asyncio.get_running_loop().create_task(
            self._publish({**event, "job_id": self._job_id})
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def log(self, level: LogLevel, message: str) -> None:
        if self._lines >= MAX_LOG_LINES:
            return
        self._lines += 1
        text = redact(str(message), self.api_key).replace("\x00", "")[:MAX_LOG_CHARS]
        self._emit(
            {
                "type": "log",
                "level": level if level in ("debug", "info", "warning", "error") else "info",
                "message": text,
            }
        )

    def progress(self, done: int, total: int) -> None:
        self._emit({"type": "progress", "done": int(done), "total": int(total)})

    def raw(self, body: bytes, url: str) -> str:
        digest = hashlib.sha256(body).hexdigest()
        keep = self._keep and len(body) <= MAX_EVIDENCE_BYTES
        self.raws.append(RawResponse(digest, redact(url, self.api_key), body if keep else None))
        return digest

    def cancel(self) -> None:
        self._cancelled = True

    def cancelled(self) -> bool:
        return self._cancelled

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

    async def flush(self) -> None:
        """Espera a que salgan los mensajes pendientes."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


def event_json(event: dict[str, Any]) -> str:
    text = json.dumps(event, separators=(",", ":"), ensure_ascii=False, default=str)
    return clean_text(text)  # Redis no admite sustitutos sueltos (F6 seg. F40)
