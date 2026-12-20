"""Defensas comunes para leer ficheros que sube un usuario (F4a-PLAN §1.5).

Todo formato pasa por aquí, para que ninguno olvide una defensa:

- `open_zip`: sin rutas que salgan de la carpeta ni enlaces; topes de ficheros, de tamaño
  descomprimido y de proporción de compresión, medidos **mientras se descomprime** (la cabecera
  puede mentir). Nada va a disco.
- `parse_xml`: `defusedxml`, sin DTD ni entidades (XXE y «billion laughs»).
- `read_csv` y `read_xlsx`: topes de columnas, filas y longitud de celda, comprobados al leer.
- `neutralize`: neutraliza las celdas que una hoja de cálculo tomaría por fórmula (al exportar).
"""

import codecs
import csv
import io
import re
import stat
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from rastro_sdk import safe_guard
from rastro_sdk.read_errors import FormatError as FormatError

CHUNK = 64 * 1024
FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\uff1d", "\uff0b", "\uff0d", "\uff20")
# cada tramo (tras `;`, `\r` o `\n`) cuenta como una celda: Excel parte por `;` en es-ES
_SEGMENT = re.compile("(?:^|[;\r\n])[=+\\-@\t\r'\uff1d\uff0b\uff0d\uff20]")
_BAD_PART = re.compile(r"^[A-Za-z]:")
_ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


@dataclass(frozen=True)
class Limits:
    zip_max_files: int = 10_000
    zip_max_total: int = 200 * 1024 * 1024
    zip_max_ratio: int = 100
    max_columns: int = 1_000
    max_rows: int = 200_000
    max_cell: int = 32_768


DEFAULT_LIMITS = Limits()


# --- ZIP -------------------------------------------------------------------------------------


def _check_name(name: str) -> None:
    parts = name.replace("\\", "/").split("/")
    if (
        "\\" in name
        or name.startswith("/")
        or _BAD_PART.match(name)
        or ".." in parts
        or "\x00" in name
    ):
        raise FormatError("zip_path", f"Ruta no permitida dentro del ZIP: {name[:200]!r}")


class SafeZip:
    """Un ZIP ya revisado. `read` descomprime con los topes; lleva la cuenta del total leído."""

    def __init__(self, zf: zipfile.ZipFile, limits: Limits) -> None:
        self._zf = zf
        self._limits = limits
        self._total = 0
        # un «directorio» con datos también se lee (y pasa por los topes): openpyxl abre las
        # partes por el nombre de [Content_Types].xml, sin mirar si acaba en «/»
        self._infos = {
            i.filename: i
            for i in zf.infolist()
            if not i.is_dir() or i.file_size > 0 or i.compress_size > 2
        }

    def names(self) -> list[str]:
        return list(self._infos)

    def entries(self) -> list[zipfile.ZipInfo]:
        """Todas las entradas tal como vienen (directorios incluidos), ya revisadas."""
        return self._zf.infolist()

    def read(self, name: str) -> bytes:
        info = self._infos.get(name)
        if info is None:
            raise FormatError("zip_missing", f"Falta {name!r} en el ZIP")
        lim = self._limits
        budget = max(info.compress_size, 1) * lim.zip_max_ratio
        out = io.BytesIO()
        try:
            with self._zf.open(info) as fh:
                while chunk := fh.read(CHUNK):
                    out.write(chunk)
                    self._total += len(chunk)
                    if out.tell() > budget or self._total > lim.zip_max_total:
                        raise FormatError(
                            "zip_bomb", "El ZIP se expande demasiado al descomprimirlo"
                        )
        except FormatError:
            raise
        # deflate roto (zlib.error), versión de cabecera rara (NotImplementedError), CRC, etc.
        except (zipfile.BadZipFile, EOFError, ValueError, zlib.error, NotImplementedError, OSError):
            raise FormatError("zip_invalid", "El ZIP está dañado") from None
        return out.getvalue()


def open_zip(data: bytes, limits: Limits = DEFAULT_LIMITS) -> SafeZip:
    # antes de `ZipFile`, que crea un ZipInfo por cada registro del directorio central (F9)
    safe_guard.check_zip_directory(data, limits.zip_max_files)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError, EOFError):
        raise FormatError("zip_invalid", "No es un ZIP válido") from None
    infos = zf.infolist()
    if len(infos) > limits.zip_max_files:
        raise FormatError("zip_too_many", f"El ZIP tiene más de {limits.zip_max_files} ficheros")
    seen: set[str] = set()
    for info in infos:
        _check_name(
            info.orig_filename
        )  # zipfile corta el nombre en el NUL; el original lo conserva
        _check_name(info.filename)
        if info.filename in seen:  # la segunda tapaba a la primera: así se esconde contenido
            raise FormatError(
                "zip_duplicate", f"Nombre repetido en el ZIP: {info.filename[:200]!r}"
            )
        seen.add(info.filename)
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise FormatError("zip_link", f"El ZIP contiene un enlace: {info.filename[:200]!r}")
        # BZIP2 y LZMA se expanden sin tope por llamada de lectura (F3): solo los dos básicos
        if info.compress_type not in _ZIP_METHODS:
            raise FormatError("zip_method", "El ZIP usa un método de compresión no admitido")
        if info.flag_bits & 0x1:
            raise FormatError("zip_encrypted", "El ZIP está cifrado")
    return SafeZip(zf, limits)


# --- XML -------------------------------------------------------------------------------------


MAX_XML_ELEMENTS = safe_guard.MAX_XML_ELEMENTS


def parse_xml(data: bytes) -> Element:
    safe_guard.check_xml_budget(data)  # elementos y atributos, antes de construir el árbol
    try:
        return fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise FormatError("xml_forbidden", "El XML declara DTD o entidades") from None
    except ParseError as exc:
        raise FormatError("xml_invalid", f"XML mal formado ({exc})") from None
    except (ValueError, LookupError):  # codificación declarada que expat no admite o no existe
        raise FormatError("xml_invalid", "El XML declara una codificación no admitida") from None


# --- Tablas ----------------------------------------------------------------------------------


@dataclass
class Table:
    rows: list[list[str]]
    truncated: bool = False
    delimiter: str = ","
    encoding: str = "utf-8"
    sheets: list[str] = field(default_factory=list)


def _decode(data: bytes) -> tuple[str, str]:
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data[3:].decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            raise FormatError("csv_invalid", "Dice ser UTF-8 (BOM) pero no lo es") from None
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def _lines(text: str, delimiter: str, max_delims: int) -> Iterator[str]:
    """Líneas con su fin, sin copiar el texto entero (StringIO lo cuadruplica en memoria). Una
    línea con más separadores que `max_delims` se rechaza antes de que `csv` cree su lista de
    campos (F19)."""
    start, size = 0, len(text)
    while start < size:
        end = text.find("\n", start)
        end = size if end < 0 else end + 1
        if text.count(delimiter, start, end) > max_delims:
            raise FormatError("too_many_columns", "Una línea tiene demasiadas columnas")
        yield text[start:end]
        start = end


def _sniff(text: str) -> str:
    head = text[:65536].split("\n", 1)[0]
    counts = {d: head.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def _check_row(row: list[str], n: int, limits: Limits) -> None:
    if len(row) > limits.max_columns:
        raise FormatError("too_many_columns", f"Fila {n}: más de {limits.max_columns} columnas")
    for cell in row:
        if len(cell) > limits.max_cell:
            raise FormatError(
                "cell_too_long", f"Fila {n}: celda de más de {limits.max_cell} caracteres"
            )


def _check_count(n: int, limits: Limits) -> None:
    if n > limits.max_rows:
        raise FormatError("too_many_rows", f"Más de {limits.max_rows} filas")


def read_csv(data: bytes, limits: Limits = DEFAULT_LIMITS, *, max_rows: int | None = None) -> Table:
    """Filas como texto. Con `max_rows` (vista previa) deja de leer ahí y marca `truncated`."""
    text, encoding = _decode(data)
    delimiter = _sniff(text)
    csv.field_size_limit(limits.max_cell + 1)
    rows: list[list[str]] = []
    try:
        for n, row in enumerate(
            csv.reader(_lines(text, delimiter, limits.max_columns * 100), delimiter=delimiter), 1
        ):
            if max_rows is not None and len(rows) >= max_rows:
                return Table(rows, True, delimiter, encoding)
            _check_row(row, n, limits)
            _check_count(n, limits)
            rows.append(row)
    except csv.Error as exc:
        if "field larger" in str(exc):
            raise FormatError(
                "cell_too_long", f"Celda de más de {limits.max_cell} caracteres"
            ) from None
        raise FormatError("csv_invalid", f"CSV mal formado ({exc})") from None
    return Table(rows, False, delimiter, encoding)


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime | date | time):
        return v.isoformat()
    return str(v)


def _xml_members_safe(z: SafeZip) -> None:
    """Todas las partes, con cualquier nombre: openpyxl las busca por [Content_Types].xml, así
    que una `xl/ss.bin` puede ser las cadenas compartidas. Cada una pasa por los topes de
    descompresión de `SafeZip` (y entre todas, por el total), y la que parezca XML no puede
    declarar DTD ni entidades."""
    for name in z.names():
        body = z.read(name)
        head = body[:512].lstrip()
        looks_xml = name.endswith((".xml", ".rels", ".vml")) or head.startswith(b"<")
        if body[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) or (
            looks_xml and re.search(rb"<!(DOCTYPE|ENTITY)", body, re.IGNORECASE)
        ):
            raise FormatError("xml_forbidden", f"{name}: el XML declara DTD o entidades")
        if looks_xml:  # elementos, atributos y celdas por fila, antes de que openpyxl los cargue
            safe_guard.check_xlsx_part(body)


def read_xlsx(
    data: bytes,
    limits: Limits = DEFAULT_LIMITS,
    *,
    sheet: str | None = None,
    max_rows: int | None = None,
) -> Table:
    """Una hoja (la primera si no se dice) como texto. Revisa el ZIP y su XML antes de abrirlo."""
    from openpyxl import load_workbook

    z = open_zip(data, limits)
    _xml_members_safe(z)
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Exception:  # openpyxl lanza de todo con un fichero raro
        raise FormatError("xlsx_invalid", "No es un XLSX válido") from None
    try:
        names = list(wb.sheetnames)
        if not names:
            raise FormatError("xlsx_invalid", "El libro no tiene hojas")
        if sheet is not None and sheet not in names:
            raise FormatError("sheet_missing", f"No hay ninguna hoja {sheet!r}")
        ws = wb[sheet or names[0]]
        rows: list[list[str]] = []
        for n, raw in enumerate(ws.iter_rows(values_only=True), 1):
            if max_rows is not None and len(rows) >= max_rows:
                return Table(rows, True, sheets=names)
            if len(raw) > limits.max_columns:
                raise FormatError(
                    "too_many_columns", f"Fila {n}: más de {limits.max_columns} columnas"
                )
            row = [_cell(v) for v in raw]
            while row and row[-1] == "":
                row.pop()
            _check_row(row, n, limits)
            _check_count(n, limits)
            rows.append(row)
        while rows and not rows[-1]:
            rows.pop()
        return Table(rows, False, sheets=names)
    except FormatError:
        raise
    except Exception:  # openpyxl al recorrer una hoja dañada
        raise FormatError("xlsx_invalid", "La hoja está dañada") from None
    finally:
        wb.close()


# --- Exportar --------------------------------------------------------------------------------


def _dangerous(cell: str) -> bool:
    return _SEGMENT.search(cell) is not None


def neutralize(cell: str) -> str:
    """Un apóstrofo delante de la celda si algún tramo suyo se tomaría por fórmula.

    No basta mirar el primer carácter: según la configuración regional, Excel parte la línea por
    `;` y un salto de línea abre otra fila, así que cada tramo se revisa. Lo que empieza por
    apóstrofo también lo lleva, para que al importar se quite uno solo. El CSV se escribe además
    con todo entrecomillado, que es lo que impide esas particiones."""
    return "'" + cell if _dangerous(cell) else cell


def un_neutralize(cell: str) -> str:
    """Inverso de `neutralize`."""
    return cell[1:] if cell.startswith("'") and _dangerous(cell[1:]) else cell
