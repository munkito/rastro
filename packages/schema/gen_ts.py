"""Genera `apps/web/src/lib/catalog.generated.ts` desde los tipos de entidad de `plugins/*`.

uv run python packages/schema/gen_ts.py            # escribe el fichero
uv run python packages/schema/gen_ts.py --check    # falla si no está al día (CI)
"""

import argparse
import sys
from pathlib import Path

from rastro_sdk.catalog import CATEGORIES, Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_catalog

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PLUGINS = ROOT / "plugins"
DEFAULT_OUT = ROOT / "apps" / "web" / "src" / "lib" / "catalog.generated.ts"

NORMALIZERS = ("none", "lower", "domain", "ip", "email", "phone_e164", "url", "hash")
PROPERTY_TYPES = (
    "string", "int", "float", "bool", "date", "datetime", "url", "email", "ip",
    "string[]", "int[]", "json",
)  # fmt: skip

HEADER = """\
// GENERADO por packages/schema/gen_ts.py desde plugins/*/entities/*.yaml. No lo edites a mano:
//   uv run python packages/schema/gen_ts.py
// La CI falla si no está al día (`--check`).
"""

INTERFACES = """\
export interface EntityProperty {
  name: string;
  type: PropertyType;
  required: boolean;
  matching: 'strict' | 'loose';
  validation: string | null;
}

/** Un tipo de entidad ya resuelto, tal como lo devuelve GET /api/catalog/entity-types. */
export interface EntityType {
  id: EntityTypeId;
  display_name: string;
  display_name_en: string;
  category: EntityCategory;
  base: EntityTypeId | null;
  /** Del padre a la raíz (`rastro.Unknown`). */
  ancestors: EntityTypeId[];
  value_property: string;
  display_property: string;
  normalizer: Normalizer;
  /** Con las propiedades heredadas ya incluidas. */
  properties: EntityProperty[];
  sample_value: string;
  regex_detect: string | null;
  /** Se prueba primero el número más alto. */
  detect_priority: number;
  /** Id del tipo: el SVG está en GET /api/catalog/icons/{icon}.svg. */
  icon: string;
}

export interface CatalogResponse {
  version: string;
  types: EntityType[];
}
"""


def _union(values: tuple[str, ...] | list[str]) -> str:
    return "\n".join(f"  | '{v}'" for v in values)


def _array(name: str, type_name: str, values: tuple[str, ...] | list[str]) -> str:
    body = "".join(f"  '{v}',\n" for v in values)
    return f"export const {name}: readonly {type_name}[] = [\n{body}];\n"


def render(catalog: Catalog) -> str:
    ids = sorted(catalog.ids())
    return (
        f"{HEADER}\n"
        f"export type EntityCategory =\n{_union(CATEGORIES)};\n\n"
        f"export type Normalizer =\n{_union(NORMALIZERS)};\n\n"
        f"export type PropertyType =\n{_union(PROPERTY_TYPES)};\n\n"
        f"export type EntityTypeId =\n{_union(ids)};\n\n"
        f"{INTERFACES}\n"
        f"{_array('ENTITY_CATEGORIES', 'EntityCategory', CATEGORIES)}\n"
        f"{_array('ENTITY_TYPE_IDS', 'EntityTypeId', ids)}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera los tipos TypeScript del catálogo")
    parser.add_argument("--check", action="store_true", help="falla si el fichero no está al día")
    parser.add_argument("--plugins", type=Path, default=DEFAULT_PLUGINS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(discover_packages(args.plugins))
    except CatalogError as exc:
        print("\n".join(f"ERROR {p}" for p in exc.problems), file=sys.stderr)
        return 1
    text = render(catalog)
    current = args.out.read_text(encoding="utf-8") if args.out.exists() else None
    if args.check:
        if current == text:
            return 0
        print(
            f"{args.out} no está al día. Ejecuta: uv run python packages/schema/gen_ts.py",
            file=sys.stderr,
        )
        return 1
    if current != text:
        args.out.write_text(text, encoding="utf-8")
        print(f"escrito {args.out} ({len(catalog)} tipos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
