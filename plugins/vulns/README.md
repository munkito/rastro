# Paquete `vulns` (F6b-1)

Vulnerabilidades sin clave. Todos los transforms son pasivos y sin datos personales.

| Transform | Entrada → salida | Origen | Caché |
|---|---|---|---|
| `vulns.kev.cve` | CVE → `kev`, `kev_added`, `kev_due`, `kev_ransomware` | Conjunto `vulns.kev` (CISA, CC0, cada 6 h) | 0 |
| `vulns.epss.cve` | CVE → `epss`, `epss_percentile`, `epss_date` | api.first.org (atribución a FIRST) | 24 h |
| `vulns.osv.cve` | CVE → `rastro.Package` («ecosistema:nombre») con rangos | api.osv.dev | 7 días |
| `vulns.hashlookup.hash` | Hash MD5/SHA-1/SHA-256 → `rastro.File` | hashlookup.circl.lu (CC-BY) | 7 días |

Notas:

- Un CVE se normaliza (mayúsculas, sin espacios al borde); otra cosa falla sin hacer petición.
- KEV: `kev=false` también se guarda, con `kev_list_at` (fecha de la lista).
- EPSS sin datos del CVE: 0 resultados. 429: error `source_quota` con el `Retry-After`.
- OSV: 404 o sin paquetes por ecosistema da 0 resultados con aviso; tope de 100 paquetes (y de 20 rangos por
  paquete). La licencia del registro depende de su base de datos (tabla `LICENSES` en `transforms/osv.py`, de
  google.github.io/osv.dev/data, 22/12/2026); va en la nota y en `link_properties.license` de cada paquete. La
  base `CGA` (Chainguard) es CC-BY-NC-ND: no redistribuir.
- hashlookup: un 404 es `hashlookup: unknown`, nunca «malicioso»; solo conoce ficheros habituales.
