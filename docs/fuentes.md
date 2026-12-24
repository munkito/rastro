# Fuentes de datos

Condiciones de uso de cada fuente, comprobadas en su documentación oficial (F2-12 y PROMPT §6.8). Rastro es software self-hosted: **las condiciones de cada fuente las acepta y debe cumplirlas quien la activa y pone su clave**. Esta tabla se pensó para un uso personal y no comercial (SYSTEM_DESIGN §7); si tu uso es comercial o a gran escala, varias fuentes (marcadas «no comercial») exigen otra licencia. Ver el [aviso legal](AVISO-LEGAL.md). Si una fuente cambia sus condiciones, se actualiza esta tabla y se avisa antes de seguir usándola.

Leídas el 18/12/2026.

## Transforms 1–6 (F2): sin clave

| Fuente | Acceso | Límites | Licencia y uso | Etiqueta que respetamos | Estado | Variable de entorno | Situación |
|---|---|---|---|---|---|---|---|
| DNS público (Cloudflare 1.1.1.1), registros A, AAAA, MX, NS, TXT, CNAME, SOA y PTR | Sin clave | No publica límites | Solo hay compromisos de privacidad: la IP de origen se trunca y los registros se borran en 25 h | Límite propio de 20 consultas/s; resolver configurable | Activo | — | Implementado por DNS sobre HTTPS: `core.dns.*` (A, AAAA, MX, NS, TXT, CNAME, SOA) y `core.dns.ip_to_dnsname` (PTR) |
| RDAP (bootstrap de IANA y servidores de cada registro) | Sin clave | El bootstrap no publica límites; cada registro aplica los suyos y puede responder 429 | Cada registro tiene sus términos de uso. ARIN pide aceptar sus términos de RDAP/Whois al usarlo. Los datos del titular o del contacto pueden ser personales, en dominios y en IP: los dos transforms RDAP se marcan `personal_data=true` (decisión del 18/12/2026) | Respetar 429 y `Retry-After`; caché de 24 h | Activo | — | Implementado: `core.rdap.domain` (además escribe `registered_at`, `expires_at` y `registrar` en el Dominio, F6c) y `core.rdap.ip`, con disclaimer que resume los términos |
| crt.sh (Sectigo) | Sin clave | No publica límites | Sin términos publicados en el sitio | Timeout de 60 s, reintentos con espera creciente y caché larga | **Inestable**: la web respondió 502 dos veces al consultarla, y su foro recoge caídas frecuentes y una renovación en curso | — | Implementado: `core.crtsh.domain_to_subdomains` (timeout 60 s, caché 7 días, 1 petición/s) |
| Shodan InternetDB | Sin clave ni cuenta | No publica límites; los datos se actualizan una vez por semana | Gratis para uso **no comercial**; el comercial pide licencia enterprise. Compatible con el uso personal de Rastro | Sin requisitos | Activo | — | Implementado: `core.internetdb.ip` (1 petición/s) |
| RIPEstat Data API | Sin clave | Sin límite de peticiones, pero pide registrarse si se hacen más de 1.000 al día de forma regular; máximo 8 peticiones simultáneas por IP | Uso para análisis de red, monitorización, depuración e investigación. Prohíbe redistribuir o reempaquetar los datos y el uso comercial sin permiso escrito. Los términos pueden cambiar sin aviso | Parámetro `sourceapp=rastro`, solo HTTPS, como mucho 8 peticiones a la vez y comprobar `data_call_status` de cada llamada | Activo; cada llamada puede quedar obsoleta | — | Implementado: `core.ripestat.ip_to_as` y `core.ripestat.as_to_netblocks` (4 peticiones/s) |

## Transforms 7–12 (F6): condiciones comprobadas el 19/12/2026

| Fuente | Acceso | Límites | Licencia y uso | Etiqueta que respetamos | Estado | Variable de entorno | Situación |
|---|---|---|---|---|---|---|---|
| Web del objetivo (`core.web.page`, `core.web.contacts`) | Sin clave; **activo**: contacta con el sitio | Los del sitio | Los del sitio; se respeta `robots.txt` | User-agent identificable, 2 MiB por página, 1 petición/s, `robots.txt` | Implementado en F6 · E2 | — | Contactos (`core.web.contacts`) con `personal_data=true` |
| Wayback Machine CDX (Internet Archive) | Sin clave | Sin límite publicado; el cliente `wayback`, que sigue las indicaciones del Archive, usa ≈ 24 peticiones/min y espera ante 429 con `Retry-After` | Sin términos específicos de la API; uso respetuoso | 20/min, `Retry-After`, caché de 7 días, tope de filas por consulta | Implementado en F6 · E2 | — | `core.wayback.domain_to_urls`; el servidor CDX limita cada consulta a 150.000 filas |
| Análisis de texto, teléfono y correo (`core.parse.phrase`, `core.phone.parse`, `core.email.to_domain`) | Local | — | `phonenumbers` (Apache 2.0) | Sin peticiones | Implementado en F6 · E1 | — | Texto y teléfono, con `personal_data=true`. El operador del teléfono es el original del rango: con la portabilidad puede no ser el actual |
| VirusTotal API v3 (pública) | Clave gratuita del usuario | 4 peticiones/min y 500/día; 429 al agotarla; se reinicia a las 00:00 UTC | La API pública **no se puede usar en productos o servicios comerciales**; sí para uso personal o académico, y no en flujos de negocio que no aporten ficheros nuevos (uso de Rastro: personal, P8) | 4/min, cuota diaria de la clave 500 | Implementado en F6 · E2, desactivado sin clave | `VIRUSTOTAL_API_KEY` (vía `scripts/credenciales.py`) | `core.virustotal.*` |
| AbuseIPDB API v2 (`/check`) | Clave gratuita del usuario | Cuenta gratuita: 1.000 comprobaciones y reportes al día; 429 con `Retry-After` y cabeceras `X-RateLimit-*` | Términos de AbuseIPDB | Cuota diaria de la clave 1.000, `Retry-After` | Implementado en F6 · E2, desactivado sin clave | `ABUSEIPDB_API_KEY` | `core.abuseipdb.ip` |
| NVD CVE API 2.0 (NIST) | Sin clave; clave opcional | Sin clave: 5 peticiones en 30 s; con clave: 50 en 30 s (cabecera `apiKey`) | Datos públicos del Gobierno de EE. UU. | 5/30 s (o 50/30 s con clave), caché de 7 días | Implementado en F6 · E2 (sin clave, 10/min) | `NVD_API_KEY` (opcional) | `core.nvd.cve` |

## Fuentes 13–25, LeakIX y XposedOrNot (F6b-1): condiciones comprobadas el 22/12/2026

Leídas en la documentación oficial y probadas con peticiones de solo lectura. «Sin verificar» marca lo que no se pudo
leer en una fuente oficial. Ninguna ha cerrado; las que han cambiado respecto a «sin clave y gratis» van en **negrita**.

**Implementadas en F6b-1 (terminada el 22/12/2026)**, en siete paquetes: `infra` (13, 14, 17a, 17b, 18, 19, LeakIX),
`vulns` (15a–15c, 16), `registries` (20, 21, 22a, 22b), `sanctions` (23a–23c), `crypto` (24), `geo` (25) y `breaches`
(XposedOrNot). Las listas (Tor, KEV, tickers de la SEC, sanciones y el índice del BORME) se descargan con el servicio de
conjuntos de datos (ADR 0015); el índice del BORME viene apagado por defecto.

| # | Fuente | Acceso | Límites | Licencia y uso | Situación |
|---|---|---|---|---|---|
| 13 | mnemonic PassiveDNS v3 (`api.mnemonic.no/pdns/v3/<consulta>`) | Sin clave (solo datos TLP white); clave `Argus-API-Key` por correo | **10 peticiones/min y 1.000/día sin clave** (402 con `millisUntilResourcesAvailable`); `limit` ≤ 1.000 | ToS de la API (404 al abrirla; sin verificar el uso comercial). Prohíbe saltarse límites y montar servicios competidores | Sigue sin clave; sin clave da resultados parciales (`partialResult`, fechas a 0) |
| 14 | GreyNoise Community (`api.greynoise.io/v3/community/{ip}`) | Sin clave, o clave gratuita (cabecera `key`; no se admiten correos gratuitos) | **Sin clave, unas pocas consultas al día** (la doc dice 10; la cabecera medida, 25); con cuenta, 50 por semana | Uso comercial sin verificar | **Sin clave solo sirve para probar.** La clave llega con el asistente de F6b-2 |
| 15a | CISA KEV (feed JSON) | Sin clave | Sin límite; se actualiza varias veces al día | CC0 1.0; sin logotipo de CISA ni sugerir aval | Sin cambios |
| 15b | FIRST EPSS (`api.first.org/data/v1/epss?cve=`) | Sin clave | Sin límite declarado; datos diarios (`max-age=86400`); endpoint en beta | Datos públicos y gratuitos; licencia y atribución sin verificar: se cita a FIRST | Sin cambios |
| 15c | OSV.dev (`api.osv.dev/v1/vulns/<id>`) | Sin clave | «Sin límites»; respuesta ≤ 32 MiB en HTTP/1.1 | Licencia por fuente (de CC0 a CC-BY-SA y CC-BY-NC-ND); se atribuye por registro | Sin cambios |
| 16 | CIRCL hashlookup (`hashlookup.circl.lu/lookup/{md5,sha1,sha256}/`) | Sin clave | Sin límites, servicio «best-effort» | CC-BY; uso comercial permitido citando la fuente | Sin cambios. Un 404 es «desconocido», no «malicioso» |
| 17a | Team Cymru IP→ASN por DNS (`origin.asn.cymru.com`, `origin6`, `AS<n>.asn.cymru.com`) | Sin clave | Servicio comunitario; se pide DNS en vez de WHOIS masivo | Uso comercial sin verificar (remiten a soporte) | Sin cambios. El país es el del registro RIR, no geolocalización |
| 17b | PeeringDB (`www.peeringdb.com/api/net?asn=`) | Sin clave, o clave `Api-Key` | **Anónimo: 20/min por IP; 2/min si la petición es idéntica**; con clave, 40/min | Datos con copyright bajo su AUP: sin marketing ni publicidad; sin pasar datos en bloque a terceros | **Límites estrictos:** caché larga y un único consumidor. La clave, en F6b-2 |
| 18 | Nodos de salida Tor (`check.torproject.org/torbulkexitlist`) | Sin clave | Sin límites; se actualiza continuamente | Datos de Tor Metrics CC0; licencia de la lista sin indicar | Sin cambios. Solo IPv4 |
| 18b | Dominios de correo desechable (`raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/disposable_email_blocklist.conf`) | Sin clave | Sin límites; un fichero (~183 KB, ~12.700 líneas) cada día | **CC0 1.0** (dominio público), verificado el 23/12/2026 en la página del repositorio (insignia «Licensed under CC0» y `LICENSE.txt`); uso comercial permitido | Verificado el 23/12/2026 leyendo la página del repositorio (sin descargar el fichero): `disposable_email_blocklist.conf` está en la raíz de la rama `main`, un dominio por línea sin `@`. Conjunto `core.disposable_domains` (encendido) para `core.email.provider_kind`; sin él, `disposable` se omite. La lista de proveedores gratuitos (44) va escrita a mano en `plugins/core/lists/free_providers.txt` |
| 19 | Permutaciones de dominio (cálculo local) + DNS | Local | Las del DNS (1.1.1.1) | Código propio (dnstwist es Apache-2.0, pero lanza hilos y sus extras traen dependencias) | Sin cambios |
| 20 | GLEIF API v1 (`api.gleif.org/api/v1`) | Sin clave | Cifra sin publicar; se usa 1 petición/s | CC0 | Sin cambios |
| 21 | BOE · BORME (`boe.es/datosabiertos/api/borme/sumario/AAAAMMDD` y XML de la sección A por provincia) | Sin clave | Sin límites publicados; el BOE puede cortar a quien incumpla | Reutilización comercial y no comercial **con atribución** («Fuente de los datos: Agencia Estatal Boletín Oficial del Estado»); los nombres de administradores son datos personales (RGPD) | Datos desde 2009. Los actos vienen como texto semiestructurado: hace falta un analizador, y el resultado no es oficial (solo el PDF lo es). **La API contesta 400 si `Accept` no pide `application/xml` o `application/json`** (con `*/*` falla) y 404 el día sin publicación; el sumario trae `url_xml` por provincia en la sección `A` (`/diario_borme/xml.php?id=BORME-A-AAAA-N-PP`), con `<p class="articulo">N - SOCIEDAD.</p>` y su `<p class="parrafo">` |
| 22a | SEC EDGAR (`data.sec.gov/submissions/CIK##########.json`; la lista de empresas, `www.sec.gov/files/company_tickers.json`) | Sin clave | 10 peticiones/s | Sin términos adicionales | **Exige un User-Agent con contacto real** (si no, 403). La búsqueda de texto completo no es una API documentada: no se usa |
| 22b | Wikidata SPARQL (`query.wikidata.org/sparql`) | Sin clave | 60 s de cómputo por minuto, 5 consultas en paralelo por IP | CC0 | **Exige un User-Agent con contacto** |
| 23a | Sanciones UE (lista consolidada FSF, XML y CSV, ~33 MB) | **Token público en la URL**, no documentado oficialmente (sin él, 403) | Sin límite publicado | Sin licencia expresa; solo el DOUE es auténtico | **Frágil:** si la UE cambia el token, la descarga falla (403) y se avisa en la administración; el token está en la URL del manifiesto de `sanctions` (hoy no es un setting). Alternativa: OpenSanctions (solo no comercial) |
| 23b | OFAC SDN y consolidada (`sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/`) | Sin clave | Sin límite publicado | Sin términos publicados (dominio público de EE. UU.) | Redirige a una URL firmada de 1 h: se descarga siguiendo la redirección. Se usan `SDN.XML` y `CONSOLIDATED.XML` (sin fecha de inclusión) |
| 23c | ONU, lista consolidada del Consejo de Seguridad (XML, ~2 MB) | Sin clave | Sin límite publicado | Términos sin encontrar | Redirige a una URL firmada de 1 h, como OFAC |
| 24 | mempool.space y Blockstream Esplora (`/api/address/:a`, `/txs`) | Sin clave | Sin cifras publicadas; 429 y bloqueo si se abusa | Términos sin verificar | Sin cambios. Misma API: un adaptador, mempool.space por defecto y Blockstream de respaldo |
| 25 | Nominatim (`nominatim.openstreetmap.org/search` y `/reverse`) | Sin clave | **1 petición/s para toda la instalación**; caché obligatoria; nada masivo ni periódico | ODbL: atribución a OpenStreetMap | **Exige User-Agent propio.** Solo consultas puntuales; para lotes, una instancia propia |
| — | LeakIX (`leakix.net/host/:ip`, `/domain/:d`) | Sin clave (limitado) o cuenta gratuita con clave | **Anónimo: datos con 30 días de retraso y pocos resultados**; gratis con clave: 3.000 peticiones, 1/s, 15 días de retraso | Uso comercial solo en el plan Enterprise | Sin clave por ahora; la clave, en F6b-2. Solo se guarda el tipo de fuga y la fecha |
| — | XposedOrNot (`api.xposedornot.com/v1/check-email/{correo}`) | Sin clave para correos | **2/s, 25/hora y 100/día por IP** | Gratis solo sin ingresos (código abierto, investigación); **atribución obligatoria**; sin reventa | Se envía el correo en claro a un tercero: `personal_data=true`, base jurídica y auditoría |

**Requisito común nuevo:** SEC, Wikidata y Nominatim piden un User-Agent con un contacto real. Rastro lo construye con
`RASTRO_CONTACT_EMAIL` (configuración del administrador); sin él, esos transforms fallan con un mensaje claro en vez de
enviar un User-Agent genérico.

**Notas de E6 (paquetes `crypto`, `geo` y `breaches`):** XposedOrNot: la doc oficial de `check-email` solo muestra
nombres de filtraciones (`{"breaches": [["Tesco", …]]}`) y un parámetro `details` sin respuesta de ejemplo; Rastro lo
pide con `details=true` y lee con tolerancia tanto nombres como objetos (`breach`, `xposed_date`, `xposed_data`), sin
verificar la forma real. Solo guarda nombre, fecha y clases de datos. Nominatim y XposedOrNot repiten dentro del
transform lo que el núcleo debe aplicar (espaciado de 1 s, cuota diaria de 100, contacto), como defensa en
profundidad; el contacto se lee de `ctx.contact_email` si el contexto lo expone.

**Uso comercial:** varias fuentes son gratuitas solo para uso no comercial o sin ingresos (XposedOrNot, LeakIX,
probablemente GreyNoise, mnemonic y PeeringDB). Rastro es una herramienta autoalojada: cada paquete muestra su licencia
y quien lo instala decide; si el uso es comercial, debe contratar el plan correspondiente.

Fuentes oficiales consultadas (22/12/2026): docs.mnemonic.no (PassiveDNS public API), docs.greynoise.io (Community API),
cisa.gov (KEV y su licencia), first.org/epss y api.first.org, google.github.io/osv.dev (API y datos),
circl.lu/services/hashlookup, team-cymru.com/ip-asn-mapping, docs.peeringdb.com (límites y claves) y peeringdb.com/aup,
support.torproject.org y metrics.torproject.org/onionoo, github.com/elceef/dnstwist, gleif.org (API y datos abiertos),
boe.es/datosabiertos (API, FAQ de BORME) y boe.es/informacion/aviso_legal, sec.gov (APIs de EDGAR y acceso justo),
mediawiki.org (manual de WDQS) y la política de User-Agent de Wikimedia, wikidata.org (licencia),
webgate.ec.europa.eu/fsd/fsf, ofac.treasury.gov (Sanctions List Service), scsanctions.un.org,
mempool.space/docs/api, github.com/Blockstream/esplora (API.md), operations.osmfoundation.org/policies/nominatim,
leakix.net (API y planes), xposedornot.com (API y términos).

## Fuentes con clave (F6b-2): condiciones comprobadas el 23/12/2026

Leídas en la documentación oficial; **sin probar con claves reales** (el propietario las mete con
`scripts/credenciales.py asistente <fuente>` o en Administración → Transforms → «Asistente de claves»). La clave se
comprueba con el `key_check` del manifiesto; «gasta cuota» = la comprobación cuenta como una consulta. Lo marcado
«sin verificar» también lo dice el `license` o el `quota` del `package.yaml`. Rastro nunca crea cuentas ni paga.

| Fuente (paquete) | Clave | Dónde se consigue | Licencia y uso | Cuota | Comprobación |
|---|---|---|---|---|---|
| abuse.ch: URLhaus, ThreatFox, MalwareBazaar (`threatintel`) | cabecera `Auth-Key`, una para las tres | auth.abuse.ch | gratis sin ánimo de lucro, uso razonable, sin recolección masiva | sin cifras | `POST mb-api.abuse.ch/api/v1/` `get_info` con hash inexistente, sin coste |
| AlienVault OTX (`threatintel`) | `X-OTX-API-KEY` | otx.alienvault.com/settings | EULA no comercial, sin redistribución | sin verificar (429) | `GET /api/v1/users/me`, sin coste |
| urlscan.io (`threatintel`) | `API-Key` | urlscan.io/user/profile | clave gratuita quizá no comercial (sin verificar); solo se buscan escaneos existentes, nunca se envían | por cuenta | `GET /api/v1/quotas`, sin coste |
| Hybrid Analysis (`threatintel`) | `api-key` + `User-Agent: Falcon Sandbox` | hybrid-analysis.com/my-account | no comercial; solo consulta por SHA-256, nunca se suben muestras | sin verificar | `GET /api/v2/key/current` (sin verificar) |
| Pulsedive (`threatintel`) | parámetro `key` (no se guarda en la procedencia) | pulsedive.com/account | términos sin verificar | por plan, sin verificar | `GET /api/info.php?indicator=8.8.8.8`, gasta cuota |
| Shodan (`exposure`) | parámetro `key` | account.shodan.io | sin verificar | créditos por plan, 1/s | `GET /api-info`, sin coste |
| Censys Platform API v3 (`exposure`) | `Authorization: Bearer` (token personal) | platform.censys.io | Free limitado; comercial de pago | sin verificar | `GET /v3/global/asset/host/8.8.8.8` |
| SecurityTrails (`exposure`) | `APIKEY` | securitytrails.com (credenciales) | sin verificar | cupo mensual, sin verificar | `GET /v1/ping`, sin coste |
| Netlas (`exposure`) | `Authorization: Bearer` | app.netlas.io/profile | gratis solo personal no comercial | diaria por plan | `GET /api/users/current/` |
| Criminal IP (`exposure`) | `x-api-key` (sin verificar) | criminalip.io | sin verificar: tratada como restringida | sin verificar | `POST /v1/user/me` (sin verificar) |
| FOFA (`exposure_cn`) | parámetro `key` (o `email:clave`) | fofa.info | no comercial; **jurisdicción china** | por cuenta | `GET /api/v1/info/my` (200 con `error: true` si es mala) |
| ZoomEye (`exposure_cn`) | `API-KEY` | zoomeye.ai | sin verificar; **jurisdicción china** | puntos por búsqueda | `POST /v2/userinfo` |
| BuiltWith (`webtech`) | `Authorization: API <clave>` | api.builtwith.com | de pago (1 crédito por consulta); sin revender los datos | 10/s | `GET /usagev2/api.json`, sin coste |
| Etherscan V2 (`crypto`) | parámetro `apikey` (no se guarda en la procedencia) | etherscan.io/myapikey | términos de Etherscan; cadenas de pago excluidas | 3/s y 100 000/día | `stats/ethprice` (`status "0"` = mala) |
| IPinfo Lite (`geo`) | parámetro `token` (no se guarda en la procedencia) | ipinfo.io/signup | CC BY-SA 4.0, atribución obligatoria en cada procedencia | sin límite | `GET api.ipinfo.io/lite/8.8.8.8`, sin coste |
| Companies House (`registries`) | Basic, la clave como usuario | developer.company-information.service.gov.uk | OGL v3 (sin verificar); datos personales bajo UK GDPR | 600 cada 5 min | `GET /company/00000006`, sin coste |
| GreyNoise, LeakIX, mnemonic, PeeringDB (`infra`, opcionales) | `key`, `api-key`, `Argus-API-Key`, `Authorization: Api-Key` | viz.greynoise.io/account, leakix.net/settings/api, por correo a mnemonic, peeringdb.com/profile | como en F6b-1 | con clave, la de la cuenta (abierto: la cuota propia de GreyNoise y mnemonic sigue) | gastan cuota salvo PeeringDB |
| NVD y VirusTotal (`core`) | `apiKey`, `x-apikey` | nvd.nist.gov/developers/request-an-api-key, virustotal.com/gui/my-apikey | NVD dominio público | NVD 50/30 s con clave; VirusTotal 500/día | NVD con un CVE conocido (débil); VirusTotal gasta cuota |

**Wappalyzer con huellas abiertas (`webtech`, sin clave, encendido):** 28 ficheros JSON (~3,5 MB) de
`raw.githubusercontent.com/enthec/webappanalyzer/main/src/`, cada 7 días, en dos conjuntos (`webtech.fingerprints` y
`webtech.fingerprints_rz`, porque un conjunto admite 20 URL). GPL-3.0: no se copian al repositorio y la atribución va
en la procedencia. El transform es activo: pide la portada del sitio y respeta su `robots.txt`.

**BinaryEdge:** cerró en marzo de 2025; no se implementa. **GeoLite2 (MaxMind):** abierto, necesita conjuntos de
datos descargados con clave, que el núcleo aún no tiene (F6b-3).

### Segunda lectura de términos (F6b-3, 23/12/2026)

Releídos en las páginas oficiales los términos que F6b-2 dejó «sin verificar»; el texto de cada `package.yaml` está al día.

| Fuente | Lo que dicen (23/12/2026) | Sigue sin confirmar |
|---|---|---|
| Shodan | 1 petición/s en todos los planes; uso comercial solo desde Freelancer (69 $/mes); integrar la API citando a Shodan; Membership con 100 créditos de consulta al mes | Términos completos (shodan.io/legal no se pudo leer) |
| Censys Free | Prohibido todo uso comercial, también el interno; 100 créditos al mes y 5 acciones al día; atribución obligatoria | Límite por segundo |
| Netlas Community | Solo personal no comercial; 50 peticiones al día | — |
| FOFA (registrado) | Solo no comercial; 300 créditos y 3.000 resultados al mes | — |
| Etherscan Free | Solo personal, no comercial e investigación; 3/s y 100.000/día; atribución «Powered by Etherscan.io APIs» si se muestra | — |
| GreyNoise Community | Solo uso interno o no comercial; 10/día sin clave, 50/semana con cuenta corporativa | — |
| OTX | EULA no comercial y sin redistribución | Cuotas |
| urlscan.io | Uso comercial interno en todos los planes; sin compartir datos en bloque | Cuota de la clave gratuita |
| BuiltWith | Licencia solo para uso interno; sin reventa ni rehacer su base | — |
| Companies House | OGL v3.0 (guía de gov.uk); 600 peticiones / 5 min | — |
| EPSS | Gratis para el público citando la fuente | Uso comercial expreso |
| SecurityTrails, Criminal IP, ZoomEye, Hybrid Analysis, Pulsedive, mnemonic, Team Cymru, mempool.space, Blockstream | Páginas de términos que no cargaron (403, SPA) o que no tratan el uso comercial | Términos y cifras: confirmar con el proveedor o con la clave real |

## Previstas: correo → filtraciones (F6b, aprobado el 19/12/2026)

| Fuente | Acceso | Licencia y uso | Estado | Situación |
|---|---|---|---|---|
| XposedOrNot | Ver la tabla de F6b-1 (verificada el 22/12/2026) | Gratis sin ingresos, con atribución | Activada por defecto | F6b-1 |
| Have I Been Pwned | Suscripción de pago (desde 4,39 $/mes, 10 peticiones/min), clave en `hibp-api-key` | CC BY 4.0, atribución obligatoria; proveedor en Australia (verificado el 23/12/2026) | Desactivada hasta que haya clave | F6b-3 (`breaches.hibp.email` y `breaches.hibp.pastes`) |

Las dos se tratan con `personal_data=true`. El resultado solo guarda el nombre de cada filtración y sus fechas, y
cada consulta se audita. Correo → dominio (F6) es local y no tiene fuente externa.

## Personas y organizaciones (F6b-3): condiciones comprobadas el 23/12/2026

Todas con `personal_data=true` y `active=false`; lo que se guarda de cada una está en la tabla D2 de
el plan interno de F6b-3.

| Fuente | Paquete | Acceso y límites | Condiciones | Proveedor |
|---|---|---|---|---|
| GitHub REST | `people` | Sin token 60/h por IP; con token opcional 5.000/h; `GET /rate_limit` comprueba el token sin gastar | Política de uso aceptable: datos personales solo para el fin autorizado, sin spam ni venta | EE. UU. |
| Gravatar | `people` | Sin clave 100/h; con clave 1.000/h; sin forma de comprobar la clave | Perfil público por SHA-256 del correo; datos de contacto y de pago nunca se guardan | EE. UU. (Automattic) |
| Hunter.io | `contacts` | Gratis 50 créditos/mes; 15/s y 500/min; `/v2/account` comprueba sin gastar | Quien usa la API es responsable del tratamiento | Francia (UE) |
| ViewDNS Reverse WHOIS | `contacts` | 250 consultas de prueba; clave en la query; sin comprobación | Licencia revocable, sin redistribución; términos completos sin leer | Australia |
| WhoisXML Reverse WHOIS | `contacts` | 500 créditos gratis, 1 por consulta; `account-balance` comprueba sin gastar | ToS sin leer: **sin confirmar** | EE. UU. |
| MaxMind GeoLite2 | `geo` | Cuenta gratuita; 30 descargas al día (los `HEAD` no cuentan); clave `id_de_cuenta:clave` | EULA: atribución, uso interno, borrar versiones de más de 30 días, no localizar a personas | EE. UU. |
| Have I Been Pwned | `breaches` | De pago; ver arriba | CC BY 4.0 con atribución | Australia |

## Previstas: añadidas por el usuario (F6b, 19/12/2026)

Nada de esta tabla está verificado todavía: las condiciones, cuotas y licencias se leen en la documentación oficial de
cada fuente al implementarla. «Activo» significa que contacta con el objetivo y deja rastro en sus registros.

| Fuente | Qué aporta | Activo | Datos personales | A vigilar |
|---|---|---|---|---|
| WHOIS inverso (ViewDNS y/o WhoisXML API) | Correo o titular → otros dominios registrados | No | Sí, al buscar por correo o titular | Las dos son de pago o con cuota muy baja |
| SecurityTrails | DNS histórico, subdominios y WHOIS histórico | No | No | El plan gratuito se ha recortado varias veces |
| GitHub (API) | Usuario → perfil, repositorios y correos de los commits | No | Sí | Límite de la API sin y con token |
| Gravatar | Correo → perfil público (hash del correo) | No | Sí | — |
| FOFA | Buscador de servicios expuestos | No | No | **Jurisdicción china**: se envían los indicadores de la investigación a un tercero en China. Desactivada por defecto |
| ZoomEye | Buscador de servicios expuestos | No | No | **Jurisdicción china**, como FOFA. Desactivada por defecto |
| Netlas | Servicios, DNS y WHOIS | No | No | Cuota diaria del plan gratuito |
| Criminal IP | Servicios y reputación de IP y dominio | No | No | Cuota mensual del plan gratuito |
| BinaryEdge | Servicios expuestos | No | No | **Comprobar si sigue ofreciendo API pública**: puede haber cerrado o cambiado de dueño. Si no, se sustituye por LeakIX o Netlas |
| LeakIX | Servicios expuestos y fugas de configuración | No | Puede haberlos en las fugas | Minimizar: solo el tipo de fuga y la fecha. Verificada el 22/12/2026 (tabla de F6b-1) |
| BuiltWith | Tecnologías de una web (desde su base de datos) | No | No | La API gratuita es muy limitada |
| Wappalyzer | Tecnologías de una web | **Sí** si se analiza la web en directo | No | La API oficial es de pago; la alternativa es el análisis local, que es activo |
| Hunter.io | Dominio → correos y personas; verificación de correo | No | Sí | Plan gratuito con cuota mensual baja |

## Condiciones leídas al implementar (18/12/2026)

- **ARIN** (términos de Whois, que se aplican también a RDAP): solo para fines técnicos u operativos de Internet (enrutamiento, coordinación entre operadores, investigación de redes, tratamiento de abusos); cualquier otro uso pide permiso escrito. Prohíbe el uso comercial o de marketing y republicar o revender los datos. No publica límites de peticiones.
- **RIPE Database** (política de uso aceptable, también para RDAP): sin límite de consultas con uso razonable; como mucho 1.000 registros con datos personales por IP cada 24 h y 3 conexiones simultáneas; no se puede copiar una parte significativa de la base de datos.
- **crt.sh**: el sitio volvió a responder 502 y 404; no hay términos ni límites publicados (tampoco en github.com/crtsh). Se limita a 1 petición por segundo con caché de una semana.

## Huecos que siguen abiertos

- **ARIN:** su lista de usos permitidos es cerrada. Una investigación OSINT personal encaja en «tratamiento de abusos» o «investigación» solo si se usa para eso.
- **Shodan:** su página legal (shodan.io/legal) da 404; la condición de uso no comercial sale de la propia página de InternetDB.

## Fuentes oficiales consultadas

- https://internetdb.shodan.io/
- https://stat.ripe.net/docs/data_api
- https://www.ripe.net/about-us/legal/ripestat-service-terms-and-conditions/
- https://groups.google.com/g/crtsh
- https://data.iana.org/rdap/
- https://www.arin.net/resources/registry/whois/rdap/
- https://developers.cloudflare.com/1.1.1.1/privacy/public-dns-resolver/
- https://www.arin.net/resources/registry/whois/tou/
- https://docs.db.ripe.net/RIPE-Database-Acceptable-Use-Policy/
- https://docs.db.ripe.net/How-to-Query-the-RIPE-Database/Registration-Data-Access-Protocol/
- VirusTotal, API pública y diferencias con la premium: https://docs.virustotal.com/reference/public-vs-premium-api y https://docs.virustotal.com/docs/api-overview
- AbuseIPDB, documentación de la API v2: https://docs.abuseipdb.com/
- NVD, primeros pasos y límites: https://nvd.nist.gov/developers/start-here
- Wayback CDX server: https://github.com/internetarchive/wayback/blob/master/wayback-cdx-server/README.md y cliente `wayback`: https://wayback.readthedocs.io/en/latest/usage.html
