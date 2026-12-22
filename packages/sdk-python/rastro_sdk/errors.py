"""Errores del SDK."""


class CatalogError(Exception):
    """Catálogo o paquete inválido. `problems` lista todos los fallos encontrados."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


class QuotaExhausted(Exception):
    """La fuente dijo que se acabó la cuota (429 o 402) o se agotó la cuota propia por fuente
    (F6b-1 D6). El núcleo lo convierte en el error de job `source_quota`.

    `source` es el id completo de la fuente (`<paquete>.<id>`); `retry_after`, los segundos que
    hay que esperar (`Retry-After`, `millisUntilResourcesAvailable` o el fin del día UTC), o None
    si no se sabe."""

    def __init__(self, source: str, retry_after: float | None = None) -> None:
        self.source = source
        self.retry_after = retry_after
        wait = f"; vuelve a probar en {retry_after:g} s" if retry_after is not None else ""
        super().__init__(f"cuota agotada en {source}{wait}")
