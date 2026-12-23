// GENERADO por packages/schema/gen_ts.py desde plugins/*/entities/*.yaml, el contrato de machine
// (packages/schema/machine.schema.json) y el de entity_details. No lo edites a mano:
//   uv run python packages/schema/gen_ts.py
// La CI falla si no está al día (`--check`).

export type EntityCategory =
  | 'infrastructure'
  | 'security'
  | 'personal'
  | 'organization'
  | 'location'
  | 'social'
  | 'finance'
  | 'device';

export type Normalizer =
  | 'none'
  | 'lower'
  | 'domain'
  | 'ip'
  | 'email'
  | 'phone_e164'
  | 'url'
  | 'hash';

export type PropertyType =
  | 'string'
  | 'int'
  | 'float'
  | 'bool'
  | 'date'
  | 'datetime'
  | 'url'
  | 'email'
  | 'ip'
  | 'string[]'
  | 'int[]'
  | 'json';

export type EntityTypeId =
  | 'rastro.AS'
  | 'rastro.Address'
  | 'rastro.Alias'
  | 'rastro.BankEntity'
  | 'rastro.Banner'
  | 'rastro.Brand'
  | 'rastro.Breach'
  | 'rastro.CVE'
  | 'rastro.Campaign'
  | 'rastro.Certificate'
  | 'rastro.Company'
  | 'rastro.Computer'
  | 'rastro.Country'
  | 'rastro.CryptoTransaction'
  | 'rastro.CryptoWallet'
  | 'rastro.DNSName'
  | 'rastro.Device'
  | 'rastro.Document'
  | 'rastro.Domain'
  | 'rastro.EmailAddress'
  | 'rastro.File'
  | 'rastro.Hash'
  | 'rastro.IBAN'
  | 'rastro.IPv4Address'
  | 'rastro.IPv6Address'
  | 'rastro.Image'
  | 'rastro.Indicator'
  | 'rastro.Location'
  | 'rastro.MD5Hash'
  | 'rastro.MXRecord'
  | 'rastro.Malware'
  | 'rastro.MobilePhone'
  | 'rastro.NSRecord'
  | 'rastro.Netblock'
  | 'rastro.Organization'
  | 'rastro.Package'
  | 'rastro.Person'
  | 'rastro.PhoneNumber'
  | 'rastro.Phrase'
  | 'rastro.Port'
  | 'rastro.Post'
  | 'rastro.SHA1Hash'
  | 'rastro.SHA256Hash'
  | 'rastro.SanctionsEntry'
  | 'rastro.Service'
  | 'rastro.SocialProfile'
  | 'rastro.Technology'
  | 'rastro.ThreatActor'
  | 'rastro.URL'
  | 'rastro.Unknown'
  | 'rastro.Username'
  | 'rastro.Website';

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

export const ENTITY_CATEGORIES: readonly EntityCategory[] = [
  'infrastructure',
  'security',
  'personal',
  'organization',
  'location',
  'social',
  'finance',
  'device',
];

export const ENTITY_TYPE_IDS: readonly EntityTypeId[] = [
  'rastro.AS',
  'rastro.Address',
  'rastro.Alias',
  'rastro.BankEntity',
  'rastro.Banner',
  'rastro.Brand',
  'rastro.Breach',
  'rastro.CVE',
  'rastro.Campaign',
  'rastro.Certificate',
  'rastro.Company',
  'rastro.Computer',
  'rastro.Country',
  'rastro.CryptoTransaction',
  'rastro.CryptoWallet',
  'rastro.DNSName',
  'rastro.Device',
  'rastro.Document',
  'rastro.Domain',
  'rastro.EmailAddress',
  'rastro.File',
  'rastro.Hash',
  'rastro.IBAN',
  'rastro.IPv4Address',
  'rastro.IPv6Address',
  'rastro.Image',
  'rastro.Indicator',
  'rastro.Location',
  'rastro.MD5Hash',
  'rastro.MXRecord',
  'rastro.Malware',
  'rastro.MobilePhone',
  'rastro.NSRecord',
  'rastro.Netblock',
  'rastro.Organization',
  'rastro.Package',
  'rastro.Person',
  'rastro.PhoneNumber',
  'rastro.Phrase',
  'rastro.Port',
  'rastro.Post',
  'rastro.SHA1Hash',
  'rastro.SHA256Hash',
  'rastro.SanctionsEntry',
  'rastro.Service',
  'rastro.SocialProfile',
  'rastro.Technology',
  'rastro.ThreatActor',
  'rastro.URL',
  'rastro.Unknown',
  'rastro.Username',
  'rastro.Website',
];

export type TransformLimit = 12 | 50 | 256 | 1000 | 10000;

export type MachineBookmarkColor =
  | 'red'
  | 'orange'
  | 'yellow'
  | 'green'
  | 'blue'
  | 'purple';

export type MachineStepKind =
  | 'run'
  | 'parallel'
  | 'filter'
  | 'select'
  | 'bookmark'
  | 'delete_unselected'
  | 'prompt_user'
  | 'wait';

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

export const TRANSFORM_LIMITS: readonly TransformLimit[] = [
  12,
  50,
  256,
  1000,
  10000,
];

export const MACHINE_BOOKMARK_COLORS: readonly MachineBookmarkColor[] = [
  'red',
  'orange',
  'yellow',
  'green',
  'blue',
  'purple',
];

export const MACHINE_STEP_KINDS: readonly MachineStepKind[] = [
  'run',
  'parallel',
  'filter',
  'select',
  'bookmark',
  'delete_unselected',
  'prompt_user',
  'wait',
];

export const MACHINE_LIMITS = {
  maxBytes: 65536,
  maxSteps: 50,
  maxBranches: 8,
  maxWaitSeconds: 300,
  maxWaitTotal: 1800,
  maxEntities: 10000,
  defaultMaxEntities: 5000,
  defaultPromptTimeout: 3600,
} as const;

export type FactFormat =
  | 'text'
  | 'number'
  | 'date'
  | 'bool'
  | 'url'
  | 'list';

export type FactShow =
  | 'count'
  | 'list'
  | 'exists'
  | 'min_max';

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

export const FACT_MATCH_WINDOW = 512;
