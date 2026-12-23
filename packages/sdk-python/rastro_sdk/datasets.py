"""Contrato de los conjuntos de datos (F6b-1, ADR 0015).

Un paquete de `plugins/` declara en `package.yaml` conjuntos que el worker descarga cada cierto
tiempo (`datasets`). El paquete solo aporta funciones puras:

- `parse(files, settings, partition) -> Iterator[DatasetRecordIn]` (`ParseFunc`): lee los ficheros
  descargados (`files`: URL declarada → ruta local del fichero ya descargado) con
  `rastro_sdk.safe_io` y entrega registros. No abre red ni escribe. Corre en un proceso hijo con
  límites de memoria, CPU y tiempo. `partition` es el día (`AAAA-MM-DD`) en modo `daily` y `None`
  en `snapshot`.
- en modo `daily`, `urls_for_day(day, fetch) -> list[str]` (`UrlsForDay`, asíncrona): recibe la
  fecha y una función `fetch(url) -> bytes` del núcleo (solo a los `hosts` declarados, con sus
  topes) y devuelve las URL de ese día (vacía si no hay publicación).

Los transforms leen en local con `ctx.datasets` (`DatasetReader`), solo los conjuntos que
declaran en `@transform(datasets=[...])`.
"""

import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, get_args

RecordKind = Literal["person", "organization", "other"]
KINDS: tuple[str, ...] = get_args(RecordKind)
MAX_KEY = 256
MAX_NAME = 512
MAX_ALIASES = 50
MAX_DATA_BYTES = 16 * 1024
MAX_SEARCH_LIMIT = 100
DEFAULT_MIN_SCORE = 85
RECORD_FIELDS = frozenset({"key", "name", "kind", "aliases", "data"})

# Controles C0 y DEL, y los marcadores bidireccionales de sobrescritura y aislamiento, que
# permiten disfrazar un nombre al pintarlo (U+202A a U+202E, U+2066 a U+2069).
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
_APOSTROPHES = frozenset("'`\u2019\u02bc\u00b4\u2018")  # apóstrofos y comillas simples
# letras latinas que NFKD no descompone
_LATIN_FOLD = {
    "ø": "o",
    "đ": "d",
    "ð": "d",
    "ł": "l",
    "æ": "ae",
    "œ": "oe",
    "þ": "th",
    "\u0131": "i",  # i sin punto
    "ħ": "h",
}


class DatasetRecordError(ValueError):
    """Registro mal formado. El mensaje empieza por el campo."""


class DatasetError(Exception):
    """Error al leer un conjunto desde un transform. El mensaje es para el analista."""

    def __init__(self, dataset_id: str, message: str) -> None:
        self.dataset_id = dataset_id
        super().__init__(message)


class DatasetNotReady(DatasetError):
    """El conjunto nunca se descargó (o se vació): no hay generación que leer."""

    def __init__(self, dataset_id: str) -> None:
        super().__init__(dataset_id, f"el conjunto de datos {dataset_id} aún no se ha descargado")


class DatasetAccessError(DatasetError):
    """El transform no declaró el conjunto, o su paquete está desactivado."""

    def __init__(self, dataset_id: str, reason: str = "el transform no lo declara") -> None:
        super().__init__(
            dataset_id, f"no se puede leer el conjunto de datos {dataset_id}: {reason}"
        )


@dataclass(frozen=True)
class DatasetRecordIn:
    """Lo que entrega un analizador. `data` es JSON (≤ 16 KiB serializado)."""

    key: str
    name: str
    kind: RecordKind = "other"
    aliases: tuple[str, ...] = ()
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DatasetRecord:
    """Un registro leído de la generación vigente."""

    key: str
    name: str
    kind: RecordKind
    aliases: tuple[str, ...]
    data: Mapping[str, Any]
    generation_at: datetime | None
    partition: str | None = None


@dataclass(frozen=True)
class DatasetHit:
    """Resultado de `search`: `score` 0-100 es la similitud del mejor nombre o alias."""

    key: str
    name: str
    score: int
    data: Mapping[str, Any]
    generation_at: datetime | None
    kind: RecordKind = "other"
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetStatus:
    """Estado de un conjunto. `generation_at`: cuándo se cargó la generación vigente (None: nunca);
    `stale`: lleva más de tres intervalos sin actualizarse."""

    id: str
    status: str  # idle | running | failed
    generation_at: datetime | None
    records: int
    refresh_seconds: int
    last_error: str | None = None
    stale: bool = False

    @property
    def ready(self) -> bool:
        return self.generation_at is not None


class DatasetReader(Protocol):
    """Lectura local de conjuntos desde un transform (`ctx.datasets`). Sin red.

    `search` y `get` lanzan `DatasetNotReady` si el conjunto nunca se descargó y
    `DatasetAccessError` si el transform no lo declara."""

    async def search(
        self,
        dataset_id: str,
        text: str,
        *,
        kind: RecordKind | None = None,
        limit: int = 10,
        min_score: int = DEFAULT_MIN_SCORE,
    ) -> list[DatasetHit]: ...

    async def get(self, dataset_id: str, key: str) -> DatasetRecord | None: ...

    async def status(self, dataset_id: str) -> DatasetStatus: ...

    async def lookup(self, dataset_id: str, ip: str) -> dict[str, Any] | None:
        """Conjunto en fichero (`mode: file`, F6b-3): el registro de la red que contiene `ip`, o
        None. `ValueError` si `ip` no es una IP."""
        ...


ParseFunc = Callable[[Mapping[str, Path], Mapping[str, Any], str | None], Iterator[DatasetRecordIn]]
DayFetch = Callable[[str], Awaitable[bytes]]
UrlsForDay = Callable[[date, DayFetch], Awaitable[list[str]]]


# --- nombres ----------------------------------------------------------------------------------


def _is_latin(ch: str) -> bool:
    return unicodedata.name(ch, "").startswith("LATIN")


def normalize_name(text: str) -> str:
    """Nombre comparable: sin acentos en letras latinas (ñ → n, ç → c), en minúsculas, sin
    puntuación ni símbolos (los apóstrofos se quitan sin dejar hueco), con espacios simples y las
    palabras ordenadas, para que «Pérez García, Ana» y «Ana Perez Garcia» coincidan. Las letras de
    otros alfabetos se conservan tal cual (sin transcribir ni quitar sus marcas)."""
    out: list[str] = []
    prev_latin = False
    for ch in unicodedata.normalize("NFKD", text.casefold()):
        cat = unicodedata.category(ch)
        if cat == "Mn":
            if not prev_latin:
                out.append(ch)
            continue
        prev_latin = False
        if ch.isspace():
            out.append(" ")
            continue
        if ch in _APOSTROPHES or cat in ("Cc", "Cf", "Co", "Cs", "Cn"):
            continue
        if cat[0] in "PSZ":
            out.append(" ")
            continue
        prev_latin = _is_latin(ch)
        out.append(_LATIN_FOLD.get(ch, ch))
    words = unicodedata.normalize("NFC", "".join(out)).casefold().split()
    return " ".join(sorted(words))


def _trigrams(text: str) -> set[str]:
    grams: set[str] = set()
    for word in text.split():
        padded = f"  {word} "
        grams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return grams


def trigram_similarity(a: str, b: str) -> float:
    """Similitud de trigramas como `similarity()` de `pg_trgm` sobre textos ya normalizados."""
    ga, gb = _trigrams(a), _trigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def name_score(query: str, names: Sequence[str]) -> int:
    """`round(100 * máx. similitud)` entre la consulta y los nombres, todo normalizado."""
    q = normalize_name(query)
    if not q:
        return 0
    best = max((trigram_similarity(q, normalize_name(n)) for n in names), default=0.0)
    return round(100 * best)


# --- registros --------------------------------------------------------------------------------


def _text_problem(name: str, value: object, limit: int) -> str | None:
    if not isinstance(value, str) or not value:
        return f"{name}: debe ser texto no vacío"
    if len(value) > limit:
        return f"{name}: más de {limit} caracteres"
    if _CONTROL.search(value):
        return f"{name}: lleva caracteres de control"
    return None


def _data_size(data: object) -> int:
    try:
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return -1
    return len(raw.encode("utf-8"))


def check_record(rec: DatasetRecordIn) -> str | None:
    """Primer problema del registro (`campo: motivo`) o None si vale."""
    for name, value, limit in (("key", rec.key, MAX_KEY), ("name", rec.name, MAX_NAME)):
        if problem := _text_problem(name, value, limit):
            return problem
    if rec.kind not in KINDS:
        return f"kind: {rec.kind!r} no es uno de {', '.join(KINDS)}"
    if not isinstance(rec.aliases, tuple) or len(rec.aliases) > MAX_ALIASES:
        return f"aliases: como mucho {MAX_ALIASES}"
    for alias in rec.aliases:
        if problem := _text_problem("aliases", alias, MAX_NAME):
            return problem
    if not isinstance(rec.data, Mapping):
        return "data: debe ser un objeto JSON"
    size = _data_size(dict(rec.data))
    if size < 0:
        return "data: no es JSON (o lleva NaN o infinito)"
    if size > MAX_DATA_BYTES:
        return f"data: ocupa {size} bytes (máximo {MAX_DATA_BYTES})"
    return None


def record_to_dict(rec: DatasetRecordIn) -> dict[str, Any]:
    """Forma JSON del registro (una línea del JSON Lines que escribe el proceso hijo)."""
    return {
        "key": rec.key,
        "name": rec.name,
        "kind": rec.kind,
        "aliases": list(rec.aliases),
        "data": dict(rec.data),
    }


def record_from_dict(raw: object) -> DatasetRecordIn:
    """Registro desde su forma JSON, validado. Lanza `DatasetRecordError`."""
    if not isinstance(raw, dict):
        raise DatasetRecordError("registro: debe ser un objeto")
    extra = set(raw) - RECORD_FIELDS
    if extra:
        raise DatasetRecordError(f"registro: campos no admitidos {sorted(extra)}")
    aliases = raw.get("aliases", [])
    if not isinstance(aliases, list):
        raise DatasetRecordError("aliases: debe ser una lista")
    data = raw.get("data", {})
    if not isinstance(data, dict):
        raise DatasetRecordError("data: debe ser un objeto JSON")
    rec = DatasetRecordIn(
        key=raw.get("key"),  # type: ignore[arg-type]  # lo comprueba check_record
        name=raw.get("name"),  # type: ignore[arg-type]
        kind=raw.get("kind", "other"),
        aliases=tuple(aliases),
        data=data,
    )
    if problem := check_record(rec):
        raise DatasetRecordError(problem)
    return rec


def check_search_args(limit: int, min_score: int) -> None:
    """Rangos de `search`, iguales en el lector real y en el falso."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_SEARCH_LIMIT:
        raise ValueError(f"limit: entre 1 y {MAX_SEARCH_LIMIT}")
    if isinstance(min_score, bool) or not isinstance(min_score, int) or not 0 <= min_score <= 100:
        raise ValueError("min_score: entre 0 y 100")


class NoDatasets:
    """Lector para contextos sin conjuntos (servidor remoto de `rastro-sdk serve`): todo falla con
    `DatasetAccessError`."""

    def __init__(self, reason: str = "este contexto no tiene conjuntos de datos") -> None:
        self.reason = reason

    async def search(
        self,
        dataset_id: str,
        text: str,
        *,
        kind: RecordKind | None = None,
        limit: int = 10,
        min_score: int = DEFAULT_MIN_SCORE,
    ) -> list[DatasetHit]:
        raise DatasetAccessError(dataset_id, self.reason)

    async def get(self, dataset_id: str, key: str) -> DatasetRecord | None:
        raise DatasetAccessError(dataset_id, self.reason)

    async def status(self, dataset_id: str) -> DatasetStatus:
        raise DatasetAccessError(dataset_id, self.reason)

    async def lookup(self, dataset_id: str, ip: str) -> dict[str, Any] | None:
        raise DatasetAccessError(dataset_id, self.reason)
