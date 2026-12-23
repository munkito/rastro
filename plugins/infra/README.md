# Paquete `infra`

Infraestructura y reputación sin clave (F6b-1, plan interno de F6b-1, D1 y E2). Todos los transforms
son pasivos (`active=False`), no llevan datos personales y no piden clave. Las fuentes, con su licencia y sus
límites, están en `package.yaml` (`sources`) y en `docs/fuentes.md`.

| Transform | Entrada → salida | Fuente | Caché |
|---|---|---|---|
| `infra.mnemonic.dns_history` | DNSName → IPv4, IPv6, DNSName (primera y última vez vistos y tipo de registro en el enlace) | mnemonic PassiveDNS | 24 h |
| `infra.mnemonic.ip_history` | IPv4/IPv6 → DNSName | mnemonic PassiveDNS | 24 h |
| `infra.cymru.ip_to_as` | IPv4/IPv6 → AS (`prefix`, `rir_country`, `registry`, `allocated`) | Team Cymru (TXT por DoH) | 24 h |
| `infra.cymru.as_info` | AS → `as_name`, `country` y Organización | Team Cymru (TXT por DoH) | 7 días |
| `infra.peeringdb.as_network` | AS → Organización y sus IX (Organización con `kind: ix`) | PeeringDB | 7 días |
| `infra.tor.ip_exit` | IP → `tor_exit` (true/false) y `tor_list_at` en la propia IP | Conjunto `infra.tor_exits` | 0 |
| `infra.typosquat.domain` | Dominio → Dominios parecidos registrados (`permutation`, `ips`, `ns`) | Cálculo local + DoH | 24 h |
| `infra.leakix.host` / `.domain` | IPv4 / Dominio → Port por servicio y `leaks` (solo `{type, date}`) | LeakIX anónimo | 24 h |
| `infra.greynoise.ip` | IPv4 → `noise`, `riot`, `classification`, `name`, `last_seen` | GreyNoise Community | 24 h |

Notas:

- Un 402 o 429 de la fuente (o la cuota propia) lanza `QuotaExhausted` (`source_quota`).
- `transforms/_common.py` y `transforms/_doh.py` son copias adaptadas de `core`: un paquete no importa a otro.
- `transforms/typosquat_gen.py` es una función pura (hasta 300 candidatos, en punycode, sin duplicados).
- `datasets/tor.py` es el analizador de `torbulkexitlist` (función pura, solo IPv4).
- LeakIX nunca guarda el contenido de una fuga: solo el tipo y la fecha.
- Pruebas (respx, sin red): `plugins/infra/tests`. Respuestas del E2E: `scripts/e2e/stub_data/infra_*.json`.

## Claves opcionales (F6b-2)

GreyNoise (`key`), LeakIX (`api-key`), mnemonic (`Argus-API-Key`) y PeeringDB (`Authorization: Api-Key …`) admiten una
clave opcional (`optional_api_key`): con ella se manda la cabecera y un 401/403 es «clave rechazada»; sin ella todo
sigue como antes. Sus fuentes declaran `key_url` y `key_check`.
