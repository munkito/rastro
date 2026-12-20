"""Rechazo de una instalación o desinstalación, con código estable para la API."""

from typing import Any


class Rejected(Exception):
    def __init__(
        self, status: int, code: str, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}

    def body(self) -> dict[str, Any]:
        return {"detail": self.code, "info": self.message, **self.extra}
