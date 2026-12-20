"""Topes que se miden sobre los bytes ANTES de que zipfile, expat u openpyxl reserven memoria
(auditoría F6: F1, F9, F10, F36, F37). Decidido por Claude;
revisable.

- `check_zip_directory`: cuántas entradas declara el ZIP (EOCD y ZIP64), sin construir un
  `ZipInfo` por cada una.
- `check_xml_budget`: elementos, atributos en total y atributos por etiqueta de un XML.
- `check_xlsx_part`: lo mismo para las partes de un XLSX, más celdas por fila.
"""

import itertools
import re
import struct

from rastro_sdk.read_errors import FormatError

# XML: `<` cuenta cada marca (apertura y cierre); `=` es cota superior de atributos (un `=` en
# texto cuenta de más: es lo que se prefiere a contar de menos).
MAX_XML_ELEMENTS = 1_000_000
MAX_XML_ATTRS = 2_000_000
# Atributos en una sola etiqueta (se mide de un `<` al siguiente: en un valor de atributo no
# puede haber `<`, así que no se esconden atributos tras un `>`).
MAX_TAG_ATTRS = 10_000
# XLSX: una parte de hoja se lee en streaming (solo vive una fila), así que admite más marcas;
# el resto (cadenas compartidas, estilos...) openpyxl lo carga entero y va con el tope normal.
XLSX_MAX_ELEMENTS = MAX_XML_ELEMENTS
XLSX_MAX_SHEET_MARKUP = 12_000_000
XLSX_MAX_ROWS = 1_048_576  # filas máximas de Excel
XLSX_MAX_CELLS_PER_ROW = 16_384  # columnas máximas de Excel
_MARKUP_PER_CELL = 8  # `<c>`, `<v>`, `<is>`, `<t>` y sus cierres

_SHEET = re.compile(rb"<(?:[\w.-]+:)?worksheet[\s>]")
_ROW = re.compile(rb"<(?:[\w.-]+:)?row[\s>/]")

_EOCD = b"PK\x05\x06"
_LOCATOR64 = b"PK\x06\x07"
_EOCD64 = b"PK\x06\x06"


def _too_many(limit: int) -> FormatError:
    return FormatError("zip_too_many", f"El ZIP tiene más de {limit} ficheros")


def check_zip_directory(data: bytes, max_files: int) -> None:
    """Rechaza el ZIP si declara más de `max_files` entradas, o un directorio central mayor del
    que caben esas entradas, leyendo solo el EOCD. Los registros ZIP64 se miran igual."""
    pos = data.rfind(_EOCD, max(0, len(data) - 65_557))  # como zipfile: el último EOCD
    if pos < 0 or len(data) - pos < 22:
        return  # zipfile lo rechazará como ZIP no válido
    entries = struct.unpack_from("<H", data, pos + 10)[0]
    cd_size = struct.unpack_from("<I", data, pos + 12)[0]
    z64 = pos - 20 - 56
    if z64 >= 0 and data[pos - 20 : pos - 16] == _LOCATOR64 and data[z64 : z64 + 4] == _EOCD64:
        n64, size64 = struct.unpack_from("<QQ", data, z64 + 32)
        entries, cd_size = max(entries, n64), max(cd_size, size64)
    # 46 bytes de cabecera + nombre + extra + comentario: 1 KiB por entrada sobra de largo
    if entries > max_files or cd_size > max_files * 1024:
        raise _too_many(max_files)


def check_xml_budget(
    data: bytes,
    *,
    max_markup: int | None = None,
    max_attrs: int | None = None,
    max_tag_attrs: int | None = None,
) -> None:
    """Elementos (marcas `<`), atributos en total y atributos por etiqueta. Lineal."""
    max_markup = MAX_XML_ELEMENTS if max_markup is None else max_markup
    max_attrs = MAX_XML_ATTRS if max_attrs is None else max_attrs
    max_tag_attrs = MAX_TAG_ATTRS if max_tag_attrs is None else max_tag_attrs
    # en UTF-16 el `<` lleva un byte nulo, pero `count(b"<")` lo cuenta igual
    if data.count(b"<") > max_markup:
        raise FormatError("xml_too_big", f"El XML tiene más de {max_markup} elementos")
    if data.count(b"=") > max_attrs:
        raise FormatError("xml_too_big", f"El XML tiene más de {max_attrs} atributos")
    start = data.find(b"<")
    while start >= 0:
        end = data.find(b"<", start + 1)
        if data.count(b"=", start, end if end >= 0 else len(data)) > max_tag_attrs:
            raise FormatError("xml_too_big", f"Una etiqueta tiene más de {max_tag_attrs} atributos")
        start = end


def check_xlsx_part(body: bytes) -> None:
    """Una parte XML de un XLSX. Las hojas (streaming) se miden por fila; las demás, enteras."""
    if not _SHEET.search(body[:4096]):
        check_xml_budget(body, max_markup=XLSX_MAX_ELEMENTS)
        return
    check_xml_budget(body, max_markup=XLSX_MAX_SHEET_MARKUP, max_attrs=XLSX_MAX_SHEET_MARKUP)
    starts = [m.start() for m in _ROW.finditer(body)]
    if len(starts) > XLSX_MAX_ROWS:
        raise FormatError("too_many_rows", f"Más de {XLSX_MAX_ROWS} filas")
    starts.append(len(body))
    per_row = XLSX_MAX_CELLS_PER_ROW * _MARKUP_PER_CELL
    for a, b in itertools.pairwise(starts):
        if body.count(b"<", a, b) > per_row:
            raise FormatError(
                "too_many_columns", f"Una fila tiene más de {XLSX_MAX_CELLS_PER_ROW} celdas"
            )
