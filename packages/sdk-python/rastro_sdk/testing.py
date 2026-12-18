"""Contexto falso para probar transforms sin worker ni red (las peticiones se graban con respx)."""

import hashlib
from dataclasses import dataclass, field
from typing import Any

from rastro_sdk.context import LogLevel
from rastro_sdk.results import OutEntity


@dataclass
class FakeContext:
    limit: int = 12
    settings: dict[str, Any] = field(default_factory=dict)
    api_key: str | None = None
    http: Any = None
    logs: list[tuple[str, str]] = field(default_factory=list)
    progresses: list[tuple[int, int]] = field(default_factory=list)
    raws: list[tuple[str, str]] = field(default_factory=list)
    _cancelled: bool = False

    def log(self, level: LogLevel, message: str) -> None:
        self.logs.append((level, message))

    def progress(self, done: int, total: int) -> None:
        self.progresses.append((done, total))

    def raw(self, body: bytes, url: str) -> str:
        digest = hashlib.sha256(body).hexdigest()
        self.raws.append((digest, url))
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
