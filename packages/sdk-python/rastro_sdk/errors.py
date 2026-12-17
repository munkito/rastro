"""Errores del SDK."""


class CatalogError(Exception):
    """Catálogo o paquete inválido. `problems` lista todos los fallos encontrados."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))
