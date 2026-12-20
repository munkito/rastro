"""Paquete instalable desde la web: un zip solo declarativo (F6 · E5, docs/api/F6.md).

Lleva `package.yaml`, tipos de entidad (`entities/*.yaml`), iconos (`icons/*.svg`) y, como mucho,
`README.md` y licencias. **Nunca código**: cualquier otro fichero se rechaza, igual que un
manifiesto que declare `transforms`, `formats` o `reports`. El zip pasa por `safe_io.open_zip`
(rutas, enlaces, nombres repetidos, cifrado, número de ficheros y bombas, medidas al
descomprimir), los YAML se leen sin alias (bombas de alias) y los SVG con `svg_bytes_problems`.

Los tipos de entidad no se validan aquí contra el catálogo: eso lo hace quien instala, con el
catálogo en uso (espacio de nombres, herencia, prioridades de detección).
"""

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any

import yaml

from rastro_sdk.loader import SUPPORTED_CONTRACT
from rastro_sdk.safe_io import FormatError, Limits, open_zip
from rastro_sdk.schemas import schema_problems
from rastro_sdk.svg import svg_bytes_problems

MAX_PACKAGE_BYTES = 5 * 1024 * 1024
MAX_FILES = 200
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_RATIO = 100
MAX_TEXT_BYTES = 1024 * 1024
# Tope de cada YAML (package.yaml y entities/*.yaml): 256 KiB bastan para cientos de tipos y
# acotan el coste de analizarlo (F51). Decidido por Claude.
MAX_YAML_BYTES = 256 * 1024
# Tipos de entidad por paquete (F21): el catálogo reparte antepasados y propiedades por tipo, así
# que un paquete con decenas de miles de tipos encadenados agotaría memoria y CPU al construirlo.
MAX_TYPES = 500
# Anidamiento máximo de un YAML. Se mide sobre los eventos, sin recursión (el cargador en C
# no comprueba la pila de Python).
MAX_YAML_DEPTH = 64
LIMITS = Limits(zip_max_files=MAX_FILES, zip_max_total=MAX_TOTAL_BYTES, zip_max_ratio=MAX_RATIO)
CODE_KEYS = ("transforms", "formats", "reports")
ALLOWED = re.compile(
    r"^(?:package\.yaml|README\.md|LICENSE(?:\.txt|\.md)?"
    r"|entities/[a-z0-9][a-z0-9_-]*\.yaml|icons/[a-z0-9][a-z0-9_-]*\.svg"
    r"|icons/LICENSE[A-Za-z0-9_.-]*\.txt)$"
)
ALLOWED_TEXT = "package.yaml, entities/*.yaml, icons/*.svg, README.md y LICENSE"
_ARCHIVE_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"7z\xbc\xaf", b"Rar!", b"BZh")
_DATE = (2020, 1, 1, 0, 0, 0)


class PackageError(FormatError):
    """El paquete no vale. `code` es estable (API y pruebas)."""


@dataclass(frozen=True)
class PackageArchive:
    manifest: dict[str, Any]
    files: dict[str, bytes]  # ruta relativa → contenido, solo las permitidas
    types: list[dict[str, Any]]  # todos los tipos de `entities/*.yaml`, sin validar

    @property
    def id(self) -> str:
        return str(self.manifest["id"])

    @property
    def version(self) -> str:
        return str(self.manifest["version"])


# Con libyaml (C) es mucho más rápido; sin él, el cargador en Python puro.
YAML_LOADER: type = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_STARTS = (yaml.MappingStartEvent, yaml.SequenceStartEvent)
_ENDS = (yaml.MappingEndEvent, yaml.SequenceEndEvent)


def _check_shape(text: str) -> None:
    """Rechaza alias (`*ancla` repetido multiplica la memoria: bomba de alias) y exceso de
    anidamiento, mirando solo los eventos del analizador: no construye nada y no recurre."""
    depth = 0
    for event in yaml.parse(text, Loader=YAML_LOADER):
        if isinstance(event, yaml.AliasEvent):
            raise yaml.YAMLError("el YAML usa alias (*ancla), no permitidos en un paquete")
        if isinstance(event, _STARTS):
            depth += 1
            if depth > MAX_YAML_DEPTH:
                raise RecursionError
        elif isinstance(event, _ENDS):
            depth -= 1


def load_yaml(name: str, raw: bytes) -> Any:
    """YAML de un paquete: UTF-8, sin NUL ni alias, con tope de tamaño y de anidamiento."""
    if len(raw) > MAX_YAML_BYTES:
        raise PackageError("package_yaml", f"{name}: pesa más de {MAX_YAML_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PackageError("package_yaml", f"{name}: no está en UTF-8") from None
    if "\x00" in text:
        raise PackageError("package_yaml", f"{name}: contiene el carácter nulo")
    try:
        _check_shape(text)
        return yaml.load(text, Loader=YAML_LOADER)  # noqa: S506 - SafeLoader, ya sin alias
    except RecursionError:
        raise PackageError("package_yaml", f"{name}: demasiado anidado") from None
    except (yaml.YAMLError, ValueError) as exc:
        msg = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        raise PackageError("package_yaml", f"{name}: YAML ilegible ({msg})") from None


def _prefix(names: list[str]) -> str:
    """La carpeta raíz única que envuelve el paquete (`acme-1.0.0/`), o "" si no la hay."""
    if "package.yaml" in names:
        return ""
    tops = {n.split("/", 1)[0] for n in names}
    if len(tops) == 1 and all("/" in n for n in names):
        top = tops.pop() + "/"
        if top + "package.yaml" in names:
            return top
    return ""


def _check_names(entries: list[zipfile.ZipInfo]) -> None:
    for info in entries:
        if not info.flag_bits & 0x800 and not info.filename.isascii():
            raise PackageError(
                "package_name_encoding", f"Nombre que no está en UTF-8: {info.filename[:200]!r}"
            )


def _read_files(data: bytes) -> dict[str, bytes]:
    z = open_zip(data, LIMITS)
    entries = z.entries()
    _check_names(entries)
    names = z.names()
    prefix = _prefix(names)
    out: dict[str, bytes] = {}
    for name in names:
        body = z.read(name)
        if name.endswith("/"):
            if body:
                raise PackageError(
                    "package_file_forbidden", f"Directorio con datos: {name[:200]!r}"
                )
            continue
        rel = name[len(prefix) :] if prefix and name.startswith(prefix) else name
        if not ALLOWED.match(rel):
            raise PackageError(
                "package_file_forbidden",
                f"Fichero no permitido en un paquete: {rel[:200]!r}. Solo se admiten "
                f"{ALLOWED_TEXT}; un paquete instalable no lleva código.",
            )
        if body.startswith(_ARCHIVE_MAGIC):
            raise PackageError("package_nested_archive", f"{rel}: es un archivo comprimido")
        out[rel] = body
    return out


def _check_manifest(raw: bytes) -> dict[str, Any]:
    try:
        data = load_yaml("package.yaml", raw)
    except PackageError as exc:
        raise PackageError("package_manifest", exc.message) from None
    problems = schema_problems("package", data)
    if not problems and data["contract"] != SUPPORTED_CONTRACT:
        problems.append(f"contract: el núcleo admite {SUPPORTED_CONTRACT}")
    if problems:
        raise PackageError("package_manifest", "package.yaml: " + "; ".join(problems[:10]))
    code = [k for k in CODE_KEYS if data.get(k)]
    if code:
        raise PackageError(
            "package_has_code",
            f"package.yaml declara {', '.join(code)}: un paquete instalable no lleva código "
            "(el código entra como carpeta en plugins/ al desplegar)",
        )
    return dict(data)


def read_package(data: bytes, *, max_bytes: int = MAX_PACKAGE_BYTES) -> PackageArchive:
    """Lee y revisa un paquete instalable. Lanza `PackageError` con el primer problema (los de
    `safe_io` conservan su código: `zip_path`, `zip_bomb`...)."""
    if len(data) > max_bytes:
        raise PackageError("package_too_large", f"El paquete pesa más de {max_bytes} bytes")
    try:
        files = _read_files(data)
    except PackageError:
        raise
    except FormatError as exc:  # los de `safe_io`, con su mismo código
        raise PackageError(exc.code, exc.message) from None
    if "package.yaml" not in files:
        raise PackageError("package_manifest", "Falta package.yaml en la raíz del paquete")
    manifest = _check_manifest(files["package.yaml"])
    types: list[dict[str, Any]] = []
    for name in sorted(files):
        body = files[name]
        if name.startswith("icons/") and name.endswith(".svg"):
            problems = svg_bytes_problems(name, body)
            if problems:
                raise PackageError("package_svg", problems[0])
        elif name.startswith("entities/"):
            items = load_yaml(name, body)
            if items is None:
                continue
            if not isinstance(items, list) or not all(isinstance(t, dict) for t in items):
                raise PackageError("package_yaml", f"{name}: debe ser una lista de tipos")
            if len(types) + len(items) > MAX_TYPES:
                raise PackageError(
                    "package_too_many_types",
                    f"el paquete define más de {MAX_TYPES} tipos de entidad",
                )
            types.extend(items)
        elif name != "package.yaml":
            try:
                body.decode("utf-8")
            except UnicodeDecodeError:
                raise PackageError("package_text", f"{name}: no está en UTF-8") from None
    return PackageArchive(manifest, files, types)


def pack(files: dict[str, bytes]) -> bytes:
    """Zip determinista (orden y fechas fijos) con estos ficheros."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[name])
    return buf.getvalue()
