"""Lo que el núcleo ofrece a un transform mientras se ejecuta (F2-02)."""

from typing import Any, Literal, Protocol

from rastro_sdk.datasets import DatasetReader
from rastro_sdk.results import OutEntity

LogLevel = Literal["debug", "info", "warning", "error"]


class TransformContext(Protocol):
    """La API key no se registra nunca: ni en `log`, ni en errores, ni en la procedencia."""

    limit: int
    settings: dict[str, Any]
    api_key: str | None
    http: Any  # cliente HTTP común con SSRF, timeout, reintentos y rate limit
    # F6b-1 (ADR 0015): lectura local de los conjuntos que el transform declara en
    # `@transform(datasets=[...])`; leer otro lanza `DatasetAccessError`
    datasets: DatasetReader

    def log(self, level: LogLevel, message: str) -> None: ...
    def progress(self, done: int, total: int) -> None: ...
    def raw(self, body: bytes, url: str) -> str:
        """Registra la respuesta en bruto y devuelve su SHA-256 (se guarda si el caso lo pide)."""
        ...

    def cancelled(self) -> bool: ...
    def entity(
        self,
        type_id: str,
        value: str,
        *,
        link_label: str = "",
        properties: dict[str, Any] | None = None,
    ) -> OutEntity: ...
