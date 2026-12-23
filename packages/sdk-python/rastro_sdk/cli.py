"""CLI `rastro-sdk`."""

import argparse
import os
import sys
from pathlib import Path

from rastro_sdk import __version__
from rastro_sdk.package_cli import add_parser as add_package_parser
from rastro_sdk.serve_context import MIN_TOKEN_CHARS
from rastro_sdk.verify import verify_package


def _verify(args: argparse.Namespace) -> int:
    report = verify_package(Path(args.path), [Path(p) for p in args.with_packages])
    if report.ok and report.package is not None:
        pkg = report.package
        print(
            f"OK {pkg.id} {pkg.version}: {report.types} tipos de entidad, "
            f"{report.transforms} transforms, {report.formats} formatos, "
            f"{report.reports} informes, {report.machines} machines, "
            f"{report.datasets} conjuntos de datos, {report.details} datos por tipo"
        )
        return 0
    for problem in report.problems:
        print(f"ERROR {problem}", file=sys.stderr)
    return 1


def _serve(args: argparse.Namespace) -> int:
    token = os.environ.get("RASTRO_REMOTE_TOKEN", "")
    if len(token) < MIN_TOKEN_CHARS:
        print(
            f"ERROR define RASTRO_REMOTE_TOKEN con al menos {MIN_TOKEN_CHARS} caracteres",
            file=sys.stderr,
        )
        return 2
    try:
        import uvicorn

        from rastro_sdk.serve import ServeError, create_app
    except ImportError:
        print("ERROR falta el extra: pip install 'rastro-sdk[serve]'", file=sys.stderr)
        return 2
    try:
        app = create_app(Path(args.path), token)
    except ServeError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rastro-sdk")
    parser.add_argument("--version", action="version", version=f"rastro-sdk {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("verify", help="verifica un paquete (manifiesto, tipos, iconos)")
    v.add_argument("path", help="carpeta del paquete (la que tiene package.yaml)")
    v.add_argument(
        "--with",
        dest="with_packages",
        action="append",
        default=[],
        metavar="RUTA",
        help="paquete del que depende, para resolver sus tipos base (repetible)",
    )
    v.set_defaults(func=_verify)
    s = sub.add_parser("serve", help="sirve los transforms de un paquete (rastro-remote/1)")
    s.add_argument("path", help="carpeta del paquete (la que tiene package.yaml)")
    s.add_argument("--host", default="127.0.0.1", help="dirección de escucha (127.0.0.1)")
    s.add_argument("--port", type=int, default=8090, help="puerto (8090)")
    s.set_defaults(func=_serve)
    add_package_parser(sub)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
