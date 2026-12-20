"""Error de las defensas de lectura (aparte para que safe_io y safe_guard no se importen)."""


class FormatError(ValueError):
    """El fichero no se puede leer. `code` es estable (API y pruebas); el mensaje, para personas."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
