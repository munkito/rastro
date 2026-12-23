"""Genera `apps/web/src/lib/catalog.generated.ts` desde los tipos de entidad de `plugins/*` y el
contrato de machine (`machine.schema.json` y `rastro_sdk.machines.model`).

uv run python packages/schema/gen_ts.py            # escribe el fichero
uv run python packages/schema/gen_ts.py --check    # falla si no está al día (CI)
"""

import argparse
import sys
from pathlib import Path

from rastro_sdk import details_spec
from rastro_sdk.catalog import CATEGORIES, Catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_catalog
from rastro_sdk.machines import model as machine_model

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PLUGINS = ROOT / "plugins"
DEFAULT_OUT = ROOT / "apps" / "web" / "src" / "lib" / "catalog.generated.ts"

NORMALIZERS = ("none", "lower", "domain", "ip", "email", "phone_e164", "url", "hash")
PROPERTY_TYPES = (
    "string", "int", "float", "bool", "date", "datetime", "url", "email", "ip",
    "string[]", "int[]", "json",
)  # fmt: skip

HEADER = """\
// GENERADO por packages/schema/gen_ts.py desde plugins/*/entities/*.yaml, el contrato de machine
// (packages/schema/machine.schema.json) y el de entity_details. No lo edites a mano:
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


MACHINE_INTERFACES = """\
export interface MachineRunStep {
  run: string;
  limit?: TransformLimit;
  settings?: Record<string, string | number | boolean>;
  name?: string;
}

export interface MachineParallelStep {
  /** Como mucho `MACHINE_LIMITS.maxBranches` ramas, sin parallel anidado. */
  parallel: MachineRunStep[];
}

export interface MachineFilterStep {
  filter: { type?: string; where?: string };
}

export interface MachineSelectStep {
  select: { type?: string; where?: string; bookmark?: MachineBookmarkColor };
}

export interface MachineBookmarkStep {
  bookmark: MachineBookmarkColor;
}

export interface MachineDeleteUnselectedStep {
  delete_unselected: true;
}

export interface MachinePromptStep {
  /** Texto, o texto y plazo en segundos (60-86400; 3600 por defecto). */
  prompt_user: string | { text: string; timeout?: number };
}

export interface MachineWaitStep {
  /** Segundos (1-300). */
  wait: number;
}

export type MachineStep =
  | MachineRunStep
  | MachineParallelStep
  | MachineFilterStep
  | MachineSelectStep
  | MachineBookmarkStep
  | MachineDeleteUnselectedStep
  | MachinePromptStep
  | MachineWaitStep;

export interface MachineTrigger {
  when: string;
  run: string;
  limit?: TransformLimit;
}

/** Una machine tal como se escribe en YAML (packages/schema/machine.schema.json). */
export interface MachineDef {
  /** `<paquete>.<nombre>`; en una machine propia lo asigna el servidor (`custom.<uuid>`). */
  id?: string;
  display_name: string;
  display_name_en?: string;
  description?: string;
  /** Uno o varios tipos de entidad; sus hijos también valen. */
  input: string | string[];
  max_entities?: number;
  steps: MachineStep[];
  triggers?: MachineTrigger[];
  /** Cron de 5 campos con el minuto fijo, p. ej. '0 7 * * 1'. */
  schedule?: string | null;
}

/** Un problema de validación de una machine; línea y columna desde 1. */
export interface MachineProblem {
  path: string;
  line: number;
  col: number;
  code: string;
  message: string;
}
"""


def _machine_block() -> str:
    m = machine_model
    limits = " | ".join(str(n) for n in m.LIMITS)
    consts = {
        "maxBytes": m.MAX_MACHINE_BYTES,
        "maxSteps": m.MAX_STEPS,
        "maxBranches": m.MAX_BRANCHES,
        "maxWaitSeconds": m.MAX_WAIT_SECONDS,
        "maxWaitTotal": m.MAX_WAIT_TOTAL,
        "maxEntities": m.MAX_ENTITIES,
        "defaultMaxEntities": m.DEFAULT_MAX_ENTITIES,
        "defaultPromptTimeout": m.DEFAULT_PROMPT_TIMEOUT,
    }
    body = "".join(f"  {k}: {v},\n" for k, v in consts.items())
    nums = "".join(f"  {n},\n" for n in m.LIMITS)
    return (
        f"export type TransformLimit = {limits};\n\n"
        f"export type MachineBookmarkColor =\n{_union(m.BOOKMARK_COLORS)};\n\n"
        f"export type MachineStepKind =\n{_union(m.STEP_KINDS)};\n\n"
        f"{MACHINE_INTERFACES}\n"
        f"export const TRANSFORM_LIMITS: readonly TransformLimit[] = [\n{nums}];\n\n"
        f"{_array('MACHINE_BOOKMARK_COLORS', 'MachineBookmarkColor', m.BOOKMARK_COLORS)}\n"
        f"{_array('MACHINE_STEP_KINDS', 'MachineStepKind', m.STEP_KINDS)}\n"
        f"export const MACHINE_LIMITS = {{\n{body}}} as const;\n"
    )


DETAILS_INTERFACES = """\
/** `neighbors` de un dato: vecinas del tipo, con la etiqueta y el texto que encaja con `match`. */
export interface FactNeighbors {
  types: string[];
  labels?: string[];
  /** Subconjunto seguro (rastro_sdk.details_spec), sobre los FACT_MATCH_WINDOW primeros. */
  match?: string;
  show: FactShow;
  max?: number;
  /** min_max: el mínimo de `property`; el máximo de `property_max` (por defecto, `property`). */
  property?: string;
  property_max?: string;
}

/** Un dato del panel de detalle (`GET /api/catalog/entity-details`, F6c, ADR 0018). */
export interface EntityFact {
  package: string;
  id: string;
  label: string;
  label_en: string;
  /** La primera de la lista que tenga valor. Excluye `neighbors`. */
  property?: string[];
  neighbors?: FactNeighbors;
  format: FactFormat;
  /** Transforms activados que traen el dato. */
  from: string[];
}

/** Por tipo, sus datos y los heredados de sus antepasados. */
export type EntityDetailsResponse = Record<string, EntityFact[]>;
"""


def _details_block() -> str:
    d = details_spec
    return (
        f"export type FactFormat =\n{_union(d.FORMATS)};\n\n"
        f"export type FactShow =\n{_union(d.SHOWS)};\n\n"
        f"{DETAILS_INTERFACES}\n"
        f"export const FACT_MATCH_WINDOW = {d.MATCH_WINDOW};\n"
    )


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
        f"{_array('ENTITY_TYPE_IDS', 'EntityTypeId', ids)}\n"
        f"{_machine_block()}\n"
        f"{_details_block()}"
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
