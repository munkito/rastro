"""Topes de reparto de la importación entre usuarios (auditoría F6: F7, F16, F17).

Decididos por Claude; revisables. Cada exceso devuelve
429 `import_busy`. Los contadores son del proceso de la API: acotan lo que un usuario retiene
en esta réplica (cuerpos en memoria, huecos de vista previa); el tope de pendientes va en BD.
"""

from collections import Counter


class ImportRejected(Exception):
    def __init__(self, status: int, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.status, self.code, self.detail = status, code, detail


# Vistas previas por usuario que pueden estar vivas a la vez. Cuenta el hilo que ya dio
# `preview_timeout` pero sigue trabajando, así un usuario no se queda con todos los huecos.
MAX_PREVIEWS_PER_USER = 1
# Subidas por usuario que pueden estar leyendo su cuerpo o procesándolo a la vez.
MAX_UPLOADS_PER_USER = 2
# Bytes de subidas en curso en todo el proceso, como múltiplo del tope de un fichero
# (`import_max_bytes`): con 50 MiB, 100 MiB en vuelo caben en los 512 MiB de la API.
UPLOAD_BUDGET_FACTOR = 2
# Importaciones esperando mapeo (con su fichero en Postgres hasta 24 h) por usuario.
MAX_PENDING_PER_USER = 3
# Importaciones en cola o en marcha (no acabadas) por usuario: cada una guarda su fichero (hasta
# 50 MiB) en Postgres hasta que el worker la acaba (auditoría S5e, F10).
MAX_QUEUED_PER_USER = 3
# Bytes de ficheros que un usuario puede tener guardados a la vez en importaciones sin acabar,
# esperando mapeo, en cola o en marcha: 4 ficheros del tope de 50 MiB.
MAX_STORED_BYTES_PER_USER = 200 * 1024 * 1024


def busy(detail: str) -> ImportRejected:
    return ImportRejected(429, "import_busy", detail)


class Gate:
    def __init__(self) -> None:
        self.bytes = 0
        self.uploads: Counter[str] = Counter()
        self.user_bytes: Counter[str] = Counter()
        self.previews: Counter[str] = Counter()

    def start_upload(
        self, user: str, nbytes: int, budget: int, user_cap: int | None = None
    ) -> None:
        """`user_cap`: bytes que un mismo usuario puede tener reservados a la vez. La API da el
        tope de un fichero: con dos subidas enteras un usuario ya no llena el presupuesto de
        todos (escaneo de F8, F7)."""
        if self.uploads[user] >= MAX_UPLOADS_PER_USER:
            raise busy("Ya tienes subidas en curso: espera a que acaben")
        if user_cap is not None and self.user_bytes[user] + nbytes > user_cap:
            raise busy("Ya tienes subidas en curso: espera a que acaben")
        if self.bytes + nbytes > budget:
            raise busy("Hay demasiados ficheros subiéndose ahora mismo")
        self.uploads[user] += 1
        self.user_bytes[user] += nbytes
        self.bytes += nbytes

    def end_upload(self, user: str, nbytes: int) -> None:
        self.uploads[user] -= 1
        if self.uploads[user] <= 0:
            del self.uploads[user]
        self.user_bytes[user] -= nbytes
        if self.user_bytes[user] <= 0:
            del self.user_bytes[user]
        self.bytes = max(0, self.bytes - nbytes)

    def start_preview(self, user: str) -> None:
        if self.previews[user] >= MAX_PREVIEWS_PER_USER:
            raise busy("Ya tienes una vista previa en curso")
        self.previews[user] += 1

    def end_preview(self, user: str) -> None:
        self.previews[user] -= 1
        if self.previews[user] <= 0:
            del self.previews[user]


gate = Gate()
