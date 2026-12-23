# Paquete `threatintel`

Inteligencia de amenazas con clave del usuario (F6b-2, plan interno de F6b-2, D1 y D6; etapa E3).
Viene **desactivado** (`enabled_by_default: false`) y con un `disclaimer` que se acepta al activarlo: licencias no
comerciales o restringidas, consultas que salen al proveedor y responsabilidad del usuario. Todos los transforms
son pasivos (`active=False`), piden clave y no llevan datos personales. **Nunca se envía nada que se haga público:
ni escaneos a urlscan.io ni muestras a Hybrid Analysis.** Fuentes verificadas el 23/12/2026; ninguna probada en real.

| Transform | Entrada → salida | Fuente (clave) |
|---|---|---|
| `threatintel.urlhaus.host` | Dominio/IP → URL maliciosas (y `urlhaus_url_count` en la entrada) | abuse.ch (`Auth-Key`) |
| `threatintel.urlhaus.url` | URL → Malware (firmas de los ficheros) | abuse.ch |
| `threatintel.threatfox.ioc` | Dominio/IP/URL/Hash → Indicator y Malware | abuse.ch |
| `threatintel.malwarebazaar.hash` | Hash → File y Malware | abuse.ch |
| `threatintel.otx.indicator` | Dominio/IP/URL/Hash → Campaign (pulsos) y reputación en la entrada | OTX (`X-OTX-API-KEY`) |
| `threatintel.otx.passive_dns` | Dominio/IP → IP/DNSName con primera y última vez | OTX |
| `threatintel.urlscan.search` | Dominio/IP → URL ya escaneadas e IP que las sirvieron (≤ 50) | urlscan.io (`API-Key`) |
| `threatintel.hybrid.hash` | SHA-256 → veredicto, puntuación y Malware | Hybrid Analysis (`api-key`) |
| `threatintel.pulsedive.indicator` | Dominio/IP/URL → riesgo, ThreatActor y Malware | Pulsedive (`key` en la URL) |

Notas:

- Una petición por transform; a lo sumo 50 entidades. Un 429 da `QuotaExhausted` (`source_quota`); 401/403, «clave rechazada»
  con texto propio (el cuerpo de la fuente no se repite nunca).
- La clave solo va en cabecera, salvo Pulsedive (parámetro `key`): a `ctx.raw()` se le pasa la URL sin ella.
- Hybrid Analysis solo se consulta por SHA-256 (`/overview/{sha256}`); la búsqueda por MD5/SHA-1 queda sin verificar.
- `transforms/_common.py` es una copia adaptada de `infra`/`core`: un paquete no importa a otro.
- Pruebas (respx, sin red): `plugins/threatintel/tests`.
