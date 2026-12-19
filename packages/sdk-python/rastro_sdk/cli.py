"""CLI `rastro-sdk`."""

import argparse
import sys
from pathlib import Path

from rastro_sdk import __version__
from rastro_sdk.verify import verify_package


def _verify(args: argparse.Namespace) -> int:
    report = verify_package(Path(args.path), [Path(p) for p in args.with_packages])
    if report.ok and report.package is not None:
        pkg = report.package
        print(
            f"OK {pkg.id} {pkg.version}: {report.types} tipos de entidad, "
            f"{report.transforms} transforms, {report.formats} formatos, {report.reports} informes"
        )
        return 0
    for problem in report.problems:
        print(f"ERROR {problem}", file=sys.stderr)
    return 1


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
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
