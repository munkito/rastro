// GENERADO por packages/schema/gen_ts.py desde plugins/*/entities/*.yaml. No lo edites a mano:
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
  | 'rastro.Person'
  | 'rastro.PhoneNumber'
  | 'rastro.Phrase'
  | 'rastro.Port'
  | 'rastro.Post'
  | 'rastro.SHA1Hash'
  | 'rastro.SHA256Hash'
  | 'rastro.Service'
  | 'rastro.SocialProfile'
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
  'rastro.Person',
  'rastro.PhoneNumber',
  'rastro.Phrase',
  'rastro.Port',
  'rastro.Post',
  'rastro.SHA1Hash',
  'rastro.SHA256Hash',
  'rastro.Service',
  'rastro.SocialProfile',
  'rastro.ThreatActor',
  'rastro.URL',
  'rastro.Unknown',
  'rastro.Username',
  'rastro.Website',
];
