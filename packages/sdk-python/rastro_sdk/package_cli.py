"""`rastro-sdk package build|sign|pubkey`: preparar y firmar un paquete instalable (F6 · E5)."""

import argparse
import sys
from pathlib import Path
from typing import Any

from rastro_sdk.catalog_regex import unsupported_patterns
from rastro_sdk.package_archive import ALLOWED, PackageError, pack, read_package

SKIP_DIRS = {"tests", "__pycache__", ".git", ".venv", "node_modules"}
# Las mismas reglas de identidad que aplica la API al instalar (F6-24).
# `custom` es el espacio de nombres de las machines propias (`custom.<uuid>`, F5)
RESERVED_IDS = frozenset({"core", "rastro", "remote", "import", "transform", "maltego", "custom"})


def identity_problems(pkg_id: str, type_ids: list[str]) -> list[str]:
    """Lo que la API rechazaría por el id del paquete o el espacio de nombres de sus tipos."""
    out = []
    if pkg_id in RESERVED_IDS:
        out.append(f"package_id_reserved: el id {pkg_id!r} es del núcleo o reservado")
    bad = [t for t in type_ids if not t.startswith(f"{pkg_id}.")]
    if bad:
        out.append(f"type_namespace: los tipos deben empezar por {pkg_id}. ({', '.join(bad[:5])})")
    return out


def collect(root: Path) -> tuple[dict[str, bytes], list[str]]:
    """Los ficheros permitidos de la carpeta y la lista de los que se dejan fuera."""
    files: dict[str, bytes] = {}
    skipped: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_dir() or SKIP_DIRS & set(rel.parts) or rel.parts[0].startswith("."):
            continue
        name = rel.as_posix()
        if path.is_symlink() or not ALLOWED.fullmatch(name):
            skipped.append(name)
            continue
        files[name] = path.read_bytes()
    return files, skipped


def _build(args: argparse.Namespace) -> int:
    root = Path(args.path)
    if not (root / "package.yaml").is_file():
        print(f"ERROR {root}: falta package.yaml", file=sys.stderr)
        return 1
    files, skipped = collect(root)
    data = pack(files)
    try:
        pkg = read_package(data)
    except PackageError as exc:
        print(f"ERROR {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    problems = identity_problems(pkg.id, [str(t.get("id", "")) for t in pkg.types])
    problems += [
        f"type_regex_unsupported: {where} (RE2 no admite referencias hacia atrás ni anticipación)"
        for t in pkg.types
        for where in unsupported_patterns(t)
    ]
    for problem in problems:
        print(f"ERROR {problem}", file=sys.stderr)
    if problems:
        return 1
    out = Path(args.output) if args.output else Path(f"{pkg.id}-{pkg.version}.zip")
    out.write_bytes(data)
    for name in skipped:
        print(f"AVISO fuera del paquete: {name}", file=sys.stderr)
    print(
        f"OK {out}: {pkg.id} {pkg.version}, {len(files)} ficheros, {len(pkg.types)} tipos, "
        f"{len(pkg.machines)} machines"
    )
    return 0


def _sign_mod() -> Any:
    try:
        from rastro_sdk import package_sign
    except ImportError:
        print("ERROR falta el extra: pip install 'rastro-sdk[sign]'", file=sys.stderr)
        return None
    return package_sign


def _sign(args: argparse.Namespace) -> int:
    mod = _sign_mod()
    if mod is None:
        return 2
    try:
        key = mod.load_private_key(Path(args.key))
    except (mod.SignatureFormatError, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    zip_path = Path(args.zip)
    out = Path(args.output) if args.output else zip_path.with_name(zip_path.name + ".sig")
    try:
        data = zip_path.read_bytes()
    except OSError as exc:
        print(f"ERROR no se pudo leer {zip_path}: {type(exc).__name__}", file=sys.stderr)
        return 1
    out.write_bytes(mod.sign(data, key))
    pub = key.public_key()
    print(f"OK {out}: firmado con {mod.fingerprint(pub)} (clave pública {mod.public_text(pub)})")
    return 0


def _pubkey(args: argparse.Namespace) -> int:
    mod = _sign_mod()
    if mod is None:
        return 2
    try:
        key = mod.load_private_key(Path(args.key))
    except (mod.SignatureFormatError, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    print(mod.public_text(key.public_key()))
    return 0


def add_parser(sub: Any) -> None:
    p = sub.add_parser("package", help="prepara y firma un paquete instalable (solo declarativo)")
    psub = p.add_subparsers(dest="package_command", required=True)
    b = psub.add_parser("build", help="empaqueta la carpeta en un .zip y lo revisa")
    b.add_argument("path", help="carpeta del paquete (la que tiene package.yaml)")
    b.add_argument("-o", "--output", help="fichero de salida (<id>-<versión>.zip)")
    b.set_defaults(func=_build)
    s = psub.add_parser("sign", help="firma el .zip con Ed25519 (escribe <zip>.sig)")
    s.add_argument("zip", help="el .zip del paquete")
    s.add_argument("--key", required=True, help="clave privada Ed25519 (PEM o semilla base64)")
    s.add_argument("-o", "--output", help="fichero de la firma (<zip>.sig)")
    s.set_defaults(func=_sign)
    k = psub.add_parser(
        "pubkey", help="muestra la clave pública (para RASTRO_PACKAGE_TRUSTED_KEYS)"
    )
    k.add_argument("--key", required=True, help="clave privada Ed25519 (PEM o semilla base64)")
    k.set_defaults(func=_pubkey)
