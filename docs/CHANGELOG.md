# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [F8 · portada y copia pública] — 24/12/2026

- **README en español e inglés:** insignias de licencia (AGPL-3.0; Apache-2.0 para el SDK y los paquetes), estado del proyecto (versión inicial, una sola persona, sin CI pública: `scripts/check_full.sh` en local), «Fuentes incluidas» (55 fuentes en 14 paquetes y 60 transforms, contadas en los `package.yaml`: 25 sin clave, 7 con clave opcional, 20 con clave gratuita y 3 de pago; `threatintel`, `exposure` y `exposure_cn` apagados al instalar, y los conjuntos del índice del BORME y de GeoLite2 también), requisitos (Compose v2, 4 GiB libres según los límites del compose, unos 3 GB de disco, equipo de referencia), cómo crear `RASTRO_MASTER_KEY` y cómo actualizar (las migraciones se aplican al arrancar la API), una sección «Servidor MCP» con sus cuatro pasos (viene apagado: `RASTRO_MCP_ENABLED`, token en «Mi cuenta», «Acceso del agente» en cada caso y `https://<host>/mcp`), hoja de ruta (asistente IA de la interfaz) y la captura de un dato traído por un transform en lugar de la de F6c.
- **`CLAUDE.md` breve para contribuidores** (reglas, stack, estructura, comandos y convenciones). El diario de trabajo pasa a `interno/DIARIO.md`, que no va a la copia pública, con las herramientas que la regeneran (`interno/publicar/`).
- **Notas de trabajo fuera del texto:** en comentarios y documentos se quitan las referencias a quién pidió cada decisión y cuándo, y los enlaces a los planes internos pasan a texto («el plan interno de F5»). Las mismas reglas limpian el historial de la copia pública.
- **Escaneos de dependencias y de código sobre `main`:** pip-audit encuentra una vulnerabilidad, en Pillow 13.0.0 (CVE-2026-137940, `ImageMath`), sin versión corregida todavía; Rastro no usa `ImageMath` (solo abre, limita y vuelve a guardar PNG en `core/reports/image.py`), así que no es alcanzable. Semgrep (`p/default`, `p/python`, `p/typescript`) da 52 avisos en ficheros del repositorio, ninguno real tras revisarlos uno a uno: SQL con texto constante y parámetros enlazados (incluidas dos migraciones), un módulo propio llamado `requests`, pickle solo hacia un proceso hijo que lanza el propio worker, Jinja2 con `autoescape=True`, expresiones regulares del catálogo con sus barreras contra el retroceso (ADR 0018) o con tope de longitud, importaciones dinámicas de módulos declarados en los manifiestos, acciones de GitHub sin fijar en los workflows desactivados y caracteres bidireccionales solo en pruebas adversariales.

## [F8 · remates] — 24/12/2026

Decisiones revisables.

- **Redis fijado en `redis:7.2-alpine`**, la última versión con licencia BSD-3-Clause (desde la 7.4, RSALv2/SSPLv1), en `docker-compose.yml`, los workflows de referencia, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md` y ADR 0019. Redis no guarda nada en disco en Rastro, así que bajar de 7.4 a 7.2 no pierde datos (solo las sesiones abiertas).
- **Límites de la purga aceptados y documentados** en el aviso legal y en la guía de administración: la auditoría guarda recuentos y el nombre y la descripción del caso, los avisos ya enviados y las copias de seguridad no se purgan, y la atribución de un dato a un transform en el panel es una regla de 60 s de la web.
- **Captura nueva `docs/capturas/F8/procedencia-dato-transform.png`:** el registrador de un dominio traído por RDAP, con «Fuente: RDAP (bootstrap de IANA)» bajo el dato (las demás capturas solo enseñaban un dato añadido a mano). La toma `apps/web/e2e/capturas-f8.mjs` contra las fuentes simuladas del E2E, sin consultas a Internet.
- **Repositorios:** el privado de trabajo pasa a `munkito/rastro-dev` (`origin` cambiado) y la copia con historial limpio va a `munkito/rastro` (privado). `RASTRO_SOURCE_URL`, el User-Agent y el enlace del pie apuntan a `https://github.com/munkito/rastro`, en minúsculas.
- **Tokens `rst_pat_` de las capturas de F7:** comprobado que las capturas solo muestran el prefijo (el token entero aparece como `rst_pat_…`) y que los cinco tokens cuyos prefijos se ven ya estaban revocados en la pila local. No hace falta revocar nada más.

## [Seguridad] — 24/12/2026: escaneo de F8

- **F5, F12, F19, F20, F24** (exportación, memoria y límites): el tope de la exportación mide el JSON real escapado, `/state` y exportar reservan de un presupuesto de memoria común (`core/membudget.py`; topes de exportación a 24 MiB de estado y 24/16 MiB de evidencias), el CSV de auditoría neutraliza espacios, anchos completos y tramos tras `;` y va entrecomillado, la exportación de auditoría lee por lotes sin guardar las filas y los WebSocket de `/api/ws/*` cuentan para el límite de peticiones (cierre 4429).
- **F2, F4, F8, F9, F10, F11, F15, F25** (trabajo y memoria de `POST /ops`): una fusión ya no salta el tope de 100 propiedades y 64 KiB; `find_link` no ordena los enlaces del origen en cada alta; el `op_id` repetido se busca en tiempo lineal antes del cerrojo; topes de 64 MiB a los `effects` de una petición (`effects_too_large`), de 80 MiB al reenvío de `op_id` conocidos (`replay_too_large`) y, en `restore`, 50 estados por id y 64 MiB (`restore_too_large`), sin leer el historial de lo que ya existe; un enlace repetido sin propiedades y un cambio de peso no vuelven a medir las propiedades, y el relanzado cuenta los bytes medidos (256 MiB, `batch_too_complex`).
- **F3, F13, F16, F21, F23** (TLS, purga y procedencia): Caddy ya no fija `tls internal`: `RASTRO_TLS` (por defecto `internal`, para localhost) acepta el correo de contacto y entonces pide un certificado público por ACME; el tachado del registro de la migración 0020 es lineal (el mapa `tmp_id` → id se construye una vez por operación) y el barrido da a cada caso un presupuesto de 300 s para que uno enorme no bloquee los siguientes; la purga también sustituye `transform_jobs.error` por `[redacted]` y relee los grafos con el caso bloqueado (un grafo creado durante la purga ya no sobrevive; un caso purgado no admite grafos nuevos); la línea de origen de un dato de propiedad deja de atribuirlo a un transform si la entidad se tocó después de su última aportación.
- **F1, F27, F6, F7, F14, F17, F18, F22** (importación): el worker deja de rehacer sin tope lo que lee el hijo (`parse_wire.decode` corta por entidades, enlaces, 1 MiB por línea, 128 MiB de texto, 2,5 millones de elementos, 64 MiB de evidencias y 2.000 tipos; la salida del hijo, a unos 214 MiB) y el esquema de un `.rastro` se lee sin alias YAML; la vista previa corre en un proceso hijo con 256 MiB y 30 s (la de XLSX, con 64 MiB de ZIP); un usuario no reserva más de un fichero de subidas y el cuerpo tiene 300 s para llegar (408 `upload_too_slow`); la vista previa repetida no bloquea la fila; empezar una importación con mapeo respeta el tope de cola; la segunda comprobación del autor relee usuario y caso; los op_ids de la importación son aleatorios y el 409 `import_running` solo da el id a su dueño.

### Pasada dirigida

- Importación (`pasada_imports.md`): la exportación GraphML escribe el XML sobre la marcha; el ElementTree que construía ocupaba ~28 veces el estado que mide el tope (24 MiB de estado, ~700 MB en la API de 512 MiB). Salida idéntica byte a byte.
- Importación: repetir la vista previa exige base jurídica (403 `legal_basis_required`, 409 `case_purged`), y subir la vuelve a comprobar bajo el cerrojo del grafo tras recibir el cuerpo (un caso cerrado o purgado mientras llegaba ya no guarda el fichero).
- Importación: si arq cancela la importación durante `build`, el hueco sigue cogido hasta que el hilo acaba, y ese hilo cuenta para `MAX_PARALLEL`.
- Importación: la auditoría (`graph.import`, `graph.import_failed`), que sobrevive a la purga, ya no guarda el nombre del fichero ni el texto de un `FormatError` (solo su código).
- Temporales: las carpetas `rastro-import-*` y `rastro-ds-*` que deja un worker muerto a mitad en el volumen de temporales se borran al empezar la siguiente importación o descarga, pasadas 6 h sin cambios (`core/tmpsweep.py`).
- Conjuntos de datos: `datasets.last_error` solo guarda el mensaje fijo del proceso hijo, nunca lo que el analizador o `urls_for_day` imprimieran antes (podía llevar valores de registros).
- Procesos hijos (`core/childproc.py`): arrancan con un entorno mínimo (`child_env`), sin `RASTRO_MASTER_KEY` ni las URL de la BD y de Redis con su contraseña; y reservan su tope de memoria de un presupuesto de 640 MiB por proceso (esperan turno si no cabe). En Docker, `RASTRO_IMPORT_PARSE_MEM_MB` baja a 512: dos hijos de 1 GiB no cabían en el worker de 1 GiB.
- Grafo (`pasada_graph.md`): un `op_id` ya aplicado por otra clase de autor da 422 `op_id_taken`; un editor podía plantar los `op_id` uuid5 de una machine o un transform (derivados del id de la ejecución) y suprimir sus marcas y pasos o hacer que el transform adoptara entidades ajenas.
- Grafo: cada candidata con el mismo `value_norm` cuenta 128 bytes en el presupuesto de trabajo (`batch_too_complex`); miles de ficheros con el mismo nombre y distinto sha256 hacían el lote cuadrático (2.000 altas, 6 s; un cuerpo de 5 MiB, decenas de minutos con el grafo bloqueado).
- Grafo: una procedencia sin nada nuevo ya no se copia (hasta 1.000 registros) en cada alta repetida de un enlace o una entidad.
- Grafo: el agente (`append_only`) ya no funde un tipo personal más específico (`rastro.Document`) en una entidad no personal (`rastro.File`), donde quedaba con tipo no personal y sin purgar: se crea aparte (F1.md §4, regla 8).
- Worker: un job de transform sin resultados que termina tras la purga ya no deja su fila de caché (no pasaba por `submit_ops`), y un error escrito después de la purga queda `[redacted]` (`purge_guard.py`).
- Pista 1 (pistas restantes, `pasada_rest.md`): la barrera de expresiones del panel ya no se salta con `\\[]`: la clase vacía se mira en el recorrido, que sabe qué barra escapa a qué.
- Pista 5: `/api/health` agrupa sus comprobaciones (una a la vez, válida 1 s): un aluvión sin límite ya no toma una conexión del pool por petición.
- Pista 14: el worker suelta al arrancar los huecos de importación que dejó un proceso muerto (antes bloqueaban todas las importaciones hasta 20 min).
- Pista 23: el barrido diario borra la caché de transforms caducada; nadie la borraba (tampoco la anterior a 0019, sin caso).
- Pistas 19 y 29: `PATCH /api/cases/{id}` de un caso purgado da 409 `case_purged`.
- Pista 28: una propuesta del agente que coincide con la purga vuelve a mirar `purged_at` con grafo y caso bloqueados en compartido y ya no queda, con su texto, en el caso purgado.
- Pista 35: el límite general por IP agrupa IPv6 por /64, como el de inicio de sesión.
- Purga: vacía también los ajustes de cada ejecución de transform (`transform_runs.settings`), que pueden llevar texto
  del analista.
- Catálogo: una petición que ve otra recarga en curso sigue con el catálogo cargado en vez de esperar su cerrojo.
  Las llamadas MCP piden la recarga con su conexión ya cogida: con muchas a la vez, el pool se agotaba y daban 500 a
  los 30 s (lo encontró la adversarial F7-17 en `check_full`; venía de F6).
- Pie de la licencia: el enlace «Código fuente» medía 15 px de alto; ahora tiene el objetivo táctil de 44 px (lo
  encontró la E2E a 375 px de `check_full`, ya con la web de F8 en la pila).
- Revisión de frontend: lanzar un transform con 429 `too_many_requests` o 409 `case_purged`, y una solicitud del
  agente con esos códigos, dan su texto en vez del genérico.
- `check_full`: la batería adversarial corre sin el límite general de peticiones de F8 (miles desde una sola IP); su
  prueba está en las unitarias. La prueba de escala del tachado compara el mejor de 3 por tamaño.
- Informes: el proceso hijo que los compone arranca con el entorno mínimo y solo recibe `RASTRO_PLUGINS_DIR` y
  `RASTRO_REPORT_MEM_MB`; ya no lee la configuración completa (`get_settings()`), que necesitaba los secretos.

## [Seguridad] — 23/12/2026: escaneo de código de F6b-3

Escaneo de código (claude-security, esfuerzo medio, 29 min) de los 25 ficheros de F6b-3: 2 hallazgos verificados,
los dos bajos, corregidos con TDD. Informe en `CLAUDE-SECURITY-20261223-155230/` (fuera del repositorio).

- **F1** Los rangos privados de `RASTRO_TRUSTED_PROXIES` dejan que un peer que no es Caddy (el host, otro contenedor)
  elija su IP: con una nueva en cada intento, el límite de login no frenaba nunca. Ahora hay también un tope por
  usuario en todas las IP (5 veces el del par) y el último salto de `X-Forwarded-For` solo vale si es una IP. Fijar la
  IP de Caddy sigue descartado (chocaba con redes ya creadas); ese peer aún puede poner una IP falsa en la auditoría.
- **F2** La comprobación de una clave solo tenía el plazo de 10 s por operación: una fuente que goteaba un byte cada
  9 s retenía la petición y su conexión a la BD días. Ahora tiene un plazo total de 20 s.
- Pasada dirigida a las 5 pistas sin seguimiento (informes, carga de conjuntos, TRX, servidores remotos y límites por
  fuente): ninguna era un fallo.

## [F8] — 24/12/2026: retención, endurecimiento, documentación y preparación para repositorio público

- **Licencia AGPL-3.0**: `LICENSE` y campo `license` en los `pyproject.toml` y
  en `apps/web/package.json`.
- **Auditoría de repositorio público** (solo lectura, ADR 0019): 0 secretos en todo el historial; ninguna dependencia
  incompatible con AGPL; ninguna persona real en pruebas ni capturas.
- **`RASTRO_CONTACT_EMAIL` llega a la API y al worker** con `docker-compose.yml` (antes solo con el de E2E: ponerla en
  `.env` no servía).
- Los informes `CLAUDE-SECURITY-*` quedan fuera de git también desde el `.gitignore` raíz.
- **SDK y paquetes con Apache-2.0**: `plugins/LICENSE`, `packages/sdk-python/LICENSE` y
  `license: Apache-2.0` en los 15 `package.yaml`; la única prueba de un paquete que importaba el núcleo pasa a la API.
- **Importación en un proceso aparte** (F8-07, D4): el importador corre en un hijo con plazo
  (`RASTRO_IMPORT_PARSE_SECONDS`, 120 s) y tope de memoria (`RASTRO_IMPORT_PARSE_MEM_MB`, 1024 MiB); al pasarse se mata
  y la importación acaba en error con mensaje claro. Resultado en JSON Lines, nunca pickle; `core/childproc.py` lo
  comparte con los conjuntos de datos.
- **Procedencia de cada dato del panel por tipo** (F8-01): «Fuente: …» (hasta 4 y «+N») o «Añadido a mano o importado».
- **Exportar la auditoría** (F8-04): `GET /api/audit/export?format=csv|jsonl` con los filtros de la lista, hasta 100.000
  filas, celdas de fórmula neutralizadas en CSV y la exportación auditada (`audit.exported`); enlaces en la página.
- **Límite general de peticiones a la API** (F8-05): por minuto y sesión (1200) y por IP (3000), con 429 y
  `Retry-After`; `RASTRO_API_RATE_PER_MIN` y `RASTRO_API_RATE_PER_IP_MIN` (0 lo apaga). Caddy añade COOP, CORP y
  `object-src 'none'`. `check_full` pasa `npm audit` (0 vulnerabilidades hoy) y, si están instalados, pip-audit y
  Semgrep.
- **Enlace al código fuente** (F8-09, AGPL-3.0 §13): `GET /api/about` (sin sesión) y un pie con la licencia y el enlace
  en el login y en cada página; `RASTRO_SOURCE_URL` (por defecto, el repositorio del proyecto).
- Ficheros para el repositorio público: README en español e inglés, SECURITY, CONTRIBUTING, código de conducta,
  plantillas de issue y PR, aviso legal y de uso responsable, `THIRD_PARTY_NOTICES.md` (con su generador) y guía de
  usuario en `docs/usuario/`.
- **E2, retención y purga (D1; F8-02 y F8-03):** barrido diario del worker (`retention_tick`, 03:40 UTC) que avisa a
  los dueños 30 y 7 días antes de `retention_until` y el día que vence (una vez por etapa y fecha) y, a los 7 días de
  vencer, borra las entidades `personal` y sus enlaces (operación `delete` de autor `system:retention`), su
  procedencia e historia, las evidencias y la caché del caso; lo archiva con `purged_at` y audita
  `case.retention_purged` con recuentos. Prorrogar audita `case.retention_changed`. Admin: `GET /api/admin/retention`
  y purga a mano con `?confirm=<nombre>`. Migración 0019; `RASTRO_RETENTION_WARN_DAYS` y `RASTRO_RETENTION_GRACE_DAYS`.
- **La purga borra de verdad (revisión de F8-03):** tacha los valores personales en el registro de operaciones
  (payload y efectos, también el `before` del `delete` y lo que se borró antes; migración 0020 con
  `graph_ops_redactions` y un trigger que solo deja tachar), `restore` de lo purgado da 422 `purged`; borra
  importaciones, informes y preferencias de sus grafos y cancela las propuestas pendientes del agente; un tipo
  que ya no está en el catálogo cuenta como personal; y el caso queda de solo lectura (409 `case_purged`), también
  para lo que estaba en cola o en marcha.

## [F6c] — 24/12/2026: detalle por tipo de entidad y consulta manual

- **E1, contrato `entity_details` (ADR 0018):** cada paquete declara qué datos se ven de cada tipo (`property` o
  `neighbors` con `count`, `list`, `exists` o `min_max`, y `from` con los transforms que los traen). El verificador
  rechaza tipos desconocidos, ids repetidos, `from` ajenos y expresiones `match` fuera de un subconjunto seguro (sin
  referencias, aserciones ni repeticiones anidadas; 200 caracteres como mucho). `GET /api/catalog/entity-details` los
  une por tipo, con herencia, solo de paquetes activados. `GET /api/transforms` añade `has_api_key`.
- **E3, panel por tipo:** «Datos de esta entidad» y «Conexiones» en el detalle, que solo leen el grafo cargado (ninguna
  petición a fuentes al abrirlo); «sin datos» con «Consultar». 54 datos en `core`, `infra`, `geo`, `threatintel`,
  `registries`, `sanctions`, `breaches`, `people` y `contacts`.
- **E4, «Consultar esta entidad»:** diálogo con la cuota que gasta cada fuente, aviso de rastro solo si alguna marcada es
  activa, datos personales sin preseleccionar, bloqueadas con su motivo y condiciones que aceptar. Cancelar no lanza
  nada; cada transform marcado es una ejecución normal, auditada.
- **Pruebas a ciegas** (307) **y revisión de pantallas** (11 hallazgos), corregidos:
  - el verificador rompía con `{1,99999999999}` (OverflowError) en vez de informar;
  - el navegador ejecutaba un `match` con retroceso exponencial (`^(a|aa)+$` tardó 333 s): ahora comprueba el mismo
    subconjunto seguro antes de compilarlo;
  - un doble clic lanzaba cada consulta dos veces; tras un fallo, reintentar solo lanza las que fallaron;
  - valores objeto con formato fecha salían como `[object Object]`;
  - zonas táctiles de 44 px, foco visible, avisos con icono y el motivo del botón desactivado en una región viva.
- **Escaneo de seguridad** (`CLAUDE-SECURITY-20261223-213057/`, 4 hallazgos: 1 medio, 3 bajos) **y pasada dirigida a sus 4
  pistas** (`CLAUDE-SECURITY-20261223-221412/`, 2 bajos), todos corregidos con TDD:
  - F3 y la pasada: el `validation` de un tipo de un paquete instalado ya no se ejecuta en el navegador (podía tener
    retroceso exponencial; un filtro estático del cliente tenía huecos con `[]`, `[^]` y `(.|..){40}`); lo valida solo el
    servidor, con RE2. El subconjunto seguro de `match` rechaza además `[]`, `[^]`, grupos con repetición dentro
    repetidos un número fijo de veces y más de 8 alternativas, en el SDK y en el cliente.
- **`check_push.sh` y `check_full.sh`:** gitleaks no revisaba nada desde un worktree (no encontraba el historial); ahora
  monta también el `.git` principal.
- **E2, huecos de datos en `core`:**
  - `core.rdap.domain` 1.1.0 escribe `registered_at`, `expires_at` (ISO 8601 UTC) y `registrar` en el Dominio; la
    vecina Organization se mantiene.
  - `core.dns.domain_to_txt` 1.1.0 pide también `_dmarc.<dominio>` y lo emite como Phrase con etiqueta `TXT _dmarc`
    (sin error si falta).
  - `core.crtsh.domain_to_subdomains` 1.1.0 pone `first_seen` y `last_seen` (mínimo y máximo de `not_before`) en cada
    DNSName.
  - Transform nuevo `core.email.provider_kind` (pasivo, sin red, sin datos personales): `free_provider` (lista corta
    del paquete) y `disposable` (conjunto nuevo `core.disposable_domains`, lista CC0 `disposable-email-domains`, diario,
    encendido por defecto; sin el conjunto, se omite).
- **Seguridad** (escaneo `CLAUDE-SECURITY-20261223-213057/`, corregidos con TDD):
  - F1 (medio): instalar un paquete compilaba sus patrones (`validation`, `regex_detect`) con `re` de Python en el
    bucle de eventos y antes de los topes del esquema; uno de 250 KiB podía congelar la API. Ahora la revisión corre en
    el mismo hilo que `read_package` y rechaza antes de compilar los de más de 512/1.024 caracteres y más de 256
    patrones por paquete (422 `package_invalid`).
  - F4 (bajo): la validación de las machines de un paquete corría en el bucle con la generación del catálogo
    bloqueada. Ahora va en un hilo (`asyncio.to_thread`) y un paquete trae como mucho 64 machines. Sigue tras
    `generation.bump`, porque necesita el catálogo resultante.
  - F2 (bajo): un TXT en blanco o de más de 2.048 caracteres hacía fallar todo `core.dns.domain_to_txt`
    («resultado no válido»), porque el alta es todo o nada. El worker comprueba ya cada resultado con
    `check_value`/`check_properties` y descarta con aviso los inválidos, y `domain_to_txt` omite los TXT en blanco y
    recorta los largos a 2.048.
- **E2E de F6b-1:** la prueba y el guion de capturas encendían el índice del BORME y no lo volvían a apagar (por eso salía
  «Encendido» en las capturas de F6b-3, aunque va apagado por defecto, Q1). Ahora apagan lo que encendieron.
- **Capturas** en `docs/capturas/F6c/` (`apps/web/e2e/capturas-f6c.mjs`, datos de documentación, sin consultar fuentes).
- **Comprobación (`check_full`, 24/12/2026, equipo cargado por otro proyecto):** calidad, secretos (gitleaks) y
  8.044 + 12.516 pruebas (una, `test_threatfox_huge_list_is_capped_and_texts_clipped`, falló por `MemoryError` con el
  tope de memoria que le puse al proceso y pasa sola); web 1.804 (una de tiempo de `AgentRequestsPage`, que F6c no
  toca, falló con la carga y pasa sola), rendimiento, build y bundle; adversariales 2.821, todo en verde. **Pendientes
  los pasos 4 (E2E) y 5 (fps)** hasta que el equipo esté en calma, como los de F6b-3.

## [F6b-3] — 23/12/2026: personas y organizaciones con datos personales

- **Comprobación (`check_full`):** calidad, secretos y 7.740 + 12.146 pruebas; web 1.709; adversariales 2.821, todo en
  verde. E2E 47 de 48 en dos pasadas: cada vez falla una distinta (la pausa de «Huella de dominio», que seguía en cola;
  el lazo del grafo), y las dos pasan solas. Banco de fps: 50.000 entidades a 51 fps; 100.000 a 25 (mínimo 30). El
  equipo estaba a carga 15–26 por otro proyecto; F6b-3 no toca el grafo ni las machines. Hay que repetir los pasos 4 y 5
  con el equipo en calma.
- **Pruebas corregidas (no el código):** 24 adversariales de F7 elegían el primer transform con datos personales, que
  ahora es uno con clave (Hunter, WhoisXML) y devuelve `api_key_required` antes de la aprobación; ahora eligen uno que se
  pueda ejecutar. F2-05 comprobaba `finished + failed <= total`, pero `finished` ya incluye los fallidos: ahora
  `failed <= finished <= total`.
- **Capturas:** `docs/capturas/F6b-3/` (`apps/web/e2e/capturas-f6b3.mjs`).

- **Núcleo (ADR 0017):** conjuntos `mode: file` (MMDB) y `auth: source_key` (clave de la fuente en Basic), con `HEAD`
  de `Last-Modified`, extractor en el proceso hijo, validación con `maxminddb`, ficheros por generación en el volumen
  `dataset_files`, `ctx.datasets.lookup(id, ip)` y borrado a los 30 días sin comprobar (`dataset.expired`).
- **`geo`:** GeoLite2 City y ASN (apagados hasta la clave `maxmind`) y `geo.geolite2.ip`.
- **Paquetes nuevos:** `people` (GitHub, Gravatar) y `contacts` (Hunter.io, ViewDNS, WhoisXML); **`breaches`** añade
  Have I Been Pwned. Todos `personal_data` y apagados.
- **Comprobar claves:** `basic_pair` (`id:clave`) y `HEAD` sin seguir la redirección.
- **Corregido:** la comprobación de una clave tiraba la query de la URL del manifiesto
  (`httpx.URL(url, params=None)`); afectaba a cualquier `key_check` con `?` en la URL.
- **Pruebas a ciegas** (731) y revisión de interfaz: corregidos `lookup` con el fichero vigente sustituido (basura,
  vacío, carpeta o enlace simbólico, también a otro MMDB: ahora «sin datos» y nueva descarga), el borrado de una
  generación que es carpeta, la doble decodificación de la descripción de HIBP, y los botones `aria-disabled` que
  se iluminaban o aceptaban el clic y los interruptores de paquetes que no caían en la misma columna.
- **F6b-2 pendiente:** «Guardar» se ve desactivado hasta comprobar la clave; interruptores de paquetes alineados;
  «Sin clave» en una línea; segunda lectura de los términos de las fuentes «sin verificar».

## [Seguridad] — 23/12/2026: escaneo de código de F6b-2

Escaneo de código (claude-security, esfuerzo medio, 33 min) de los 46 ficheros de F6b-2: 5 hallazgos verificados,
todos bajos, corregidos con TDD. Informe en `CLAUDE-SECURITY-20261223-082918/` (fuera del repositorio).

- **F1** `core.virustotal.url` enviaba a VirusTotal el usuario y la contraseña de la URL (`u:p@`, en base64): ahora se
  quitan antes, como en `threatintel`.
- **F2** Wappalyzer comparaba las huellas y analizaba el HTML de una página hostil en el bucle de eventos del worker,
  parando los demás trabajos hasta 10 s: ahora va en un hilo (`asyncio.to_thread`).
- **F3** Los textos de las fuentes de amenazas conservaban marcas bidi, de anchura cero y C1 (un fichero
  «report + U+202E + fdp.exe» se veía «reportexe.pdf»): `text()` las quita.
- **F4** «destino bloqueado: <host>» decía al analista qué nombres resuelven a direcciones internas: ahora es
  «no se pudo contactar con <host>», salvo en servidores remotos y TRX, que solo configura un administrador.
- **F5** `is_url` aceptaba URL de las fuentes con salto de línea final o caracteres ocultos: ahora no.
- Pasada dirigida a las 7 pistas sin seguimiento: los textos de `exposure` y `exposure_cn` tenían el mismo hueco que
  F3 y ahora quitan las marcas bidi y de anchura cero. Las demás no dieron nada: las URL guardadas con `ctx.raw` ya van
  sin credenciales, `_robots` limita su coste, y el resto (SafeClient, Dockerfile, diálogo de instalar paquetes) es
  anterior a F6b-2 y ya se escaneó en F6.

## [F6b-2] — 23/12/2026 (23/12/2026): fuentes con clave y asistente de credenciales

Plan interno de F6b-2, [ADR 0016](adr/0016-validacion-de-claves.md); condiciones de cada fuente en
[fuentes.md](fuentes.md). Ninguna clave se ha probado en real: todo va con respuestas grabadas.

- **Pendientes de F6b-1:** propiedades traducidas («Fecha de nacimiento», «Nacionalidad»…), etiqueta de sanciones
  visible, menú superior agrupado en «Administración» (no se corta a 1360 px) y la prueba de F3a contra una
  referencia de la misma ejecución. 17 ficheros de pruebas de tiempo pasan a referencias relativas.
- **SDK:** `key_url` y `key_check` en `sources` del manifiesto, con su verificador (https, sin IP ni nombres
  locales ni credenciales en la URL); tipo `rastro.Technology`.
- **Comprobar una clave:** `POST /api/admin/api-keys/{fuente}/check` (valid, rejected, quota, unreachable, unknown),
  10 por minuto, auditado sin la clave; `GET /api/admin/key-sources`.
- **Condiciones al activar:** un paquete apagado por defecto con aviso pide `accept_terms: true` (422 con el texto)
  y audita `package.terms_accepted` con el SHA-256.
- **Asistente:** `scripts/credenciales.py asistente [fuente]` (abre la URL, pide la clave oculta, la comprueba y la
  guarda) y la sección «Asistente de claves» en Administración → Transforms, con su diálogo y el de condiciones.
- **Paquetes nuevos:** `threatintel` (abuse.ch, OTX, urlscan, Hybrid Analysis, Pulsedive), `exposure` (Shodan,
  Censys, SecurityTrails, Netlas, Criminal IP), `exposure_cn` (FOFA, ZoomEye; jurisdicción china) —los tres
  apagados con aviso— y `webtech` (Wappalyzer con huellas abiertas, encendido; BuiltWith con clave).
- **Más fuentes:** Etherscan (`crypto`), IPinfo Lite (`geo`), Companies House (`registries`), NVD con clave y
  VirusTotal comprobable (`core`); claves opcionales para GreyNoise, LeakIX, mnemonic y PeeringDB (`infra`).
- **Pruebas a ciegas** (dos agentes, 2127 pruebas): corregidos clave en blanco aceptada, JSON muy anidado sin
  controlar, límite negativo, valores con salto de línea o zona IPv6, credenciales de URL reenviadas, Hybrid
  Analysis con MD5/SHA-1, `accept_terms` no estricto, 422 sin el texto y tope de clave distinto al guardar y al
  comprobar. Sus respuestas enormes bajan de 100 000 a 5 000 elementos: con 100 000 el proceso llegó a 12 GB y el
  sistema lo mató.
- **Abierto:** GeoLite2 (F6b-3) y la cuota propia de GreyNoise y mnemonic con clave.

- Cierre (check_full): faltaba el plural de `rastro.Technology` en las machines; la prueba de pausar una programación
  tenía una carrera de tiempo (respuesta con 50 ms fijos) y ahora la respuesta la suelta la prueba; y el bundle inicial
  pasaba en 7,8 KiB el presupuesto de 5 KiB (ya antes de F6b-2): las páginas de administración (transforms, usuarios,
  auditoría y extensiones) se cargan aparte y el bundle queda 0,9 KiB por debajo de la línea base.

## [F6b-1] — terminada (22/12/2026): fuentes sin clave

- **Plan y decisiones:** el plan interno de F6b-1 y ADR 0015 (servicio de conjuntos de datos); fuentes verificadas en su
  documentación oficial (`docs/fuentes.md`, ninguna cerrada). Índice del BORME
  apagado por defecto. Decisiones de Claude, revisables: token público de la UE en la URL del manifiesto de
  `sanctions`; aviso legal en «Persona en Wikidata», como en Nominatim; Nominatim solo bajo demanda (regla
  `source_on_demand_only` en machines y triggers).
- **Núcleo:** contratos, tipos `rastro.Package`, `rastro.SanctionsEntry` y `rastro.Breach`, migración 0018 (E1a,
  `8206320`); servicio de conjuntos de datos (descarga por `SafeClient`, analizador en proceso hijo con límites,
  generaciones con cambio atómico o particiones diarias, búsqueda con pg_trgm, `datasets_tick`), límites por fuente
  (`rate_limits`, `daily_quota`, `concurrency`, error `source_quota` con `retry_after`), User-Agent con contacto
  (`RASTRO_CONTACT_EMAIL`) y atribución en la procedencia (E1b, `e3c1a9b`).
- **Paquetes:** `infra` (mnemonic, Team Cymru, PeeringDB, Tor, dominios parecidos, LeakIX, GreyNoise; E2, `b2aff82`),
  `vulns` (KEV, EPSS, OSV, CIRCL hashlookup; E3, `e52cd0b`), `registries` (GLEIF, SEC, Wikidata, BORME; E4, `e241ba3`,
  `898c987`), `sanctions` (UE, OFAC y ONU como posible coincidencia; E5, `d51de47`), `crypto`, `geo` y `breaches`
  (Esplora, Nominatim, XposedOrNot; E6, `a85fe33`, `5be021b`).
- **Interfaz:** página de administración «Conjuntos de datos», atribución en el panel Detalle y aviso de cuota
  agotada (E7, `11975f6`), con su revisión de frontend (`bd4adef`).
- **Pruebas adversariales a ciegas:** infra y vulns (39 fallos, `65e3890`), registries y sanctions (5, `fedd1a8`),
  conjuntos de datos (1, `fad10e5`: marcadores bidireccionales en los nombres) y datos personales (2: el worker vuelve
  a comprobar la base jurídica, `74df6a0`; licencia de cada registro de OSV en la atribución, `44e9b60`). Todos
  corregidos en el código.
- **E2E:** fuentes simuladas para las 17 fuentes nuevas, `e2e/f6b1.spec.ts` y capturas (`0dab3cd`).
- **Despliegue:** el worker guarda las descargas temporales en el volumen en disco `dataset_tmp`
  (`RASTRO_DATASET_TMP_DIR`), no en el `/tmp` en RAM (`869c9fc`). Gitleaks admite solo el token público de la UE
  (`b6fbeb6`, `0df83fe`).
- **Seguridad:** ver «[Seguridad] — 22/12/2026: escaneo de código de F6b-1».
- **Validación local (`check_full.sh`, 22–23/12):** 4.720 pruebas de paquetes y 8.661 de la API, 1.691 web y 13 de
  rendimiento, 2.821 adversariales, E2E 46 de 46 con las imágenes reconstruidas y banco de fps (100.000 entidades, peor
  tramo 39 fps). Lo que destapó, corregido: una prueba de regex con umbral fijo (`87a1e20`), la página de conjuntos de
  datos en el bundle inicial (+8,1 KiB; ahora diferida, `6ef83aa`), una adversarial de F2 que daba por hecho un solo
  paquete (`2bb9667`) y tres E2E (nombres de menú, cuota y clic durante la animación; `8dafd44`, `1179a85`, `1ced8df`).
  Capturas en `docs/capturas/F6b-1/` (`e2e/capturas-f6b1.mjs`).

## [Seguridad] — 22/12/2026: escaneo de código de F6b-1

Escaneo de las carpetas de F6b-1 (`CLAUDE-SECURITY-20261222-185229/`): 10 hallazgos verificados, todos bajos, todos
corregidos con TDD. Pasada dirigida a las 11 pistas sin seguimiento y a los ficheros reescritos
(`CLAUDE-SECURITY-20261222-195307/`): 6 hallazgos (2 medios, 4 bajos), también corregidos.

- Escaneo, F1, F8 (`5eb2d1d`): un refresco cancelado dejaba el conjunto «en curso» para siempre; ahora la reserva se
  suelta en toda salida, la espera de turno tiene tope, el barrido falla las reservas atascadas y se borran las
  generaciones huérfanas.
- Escaneo, F2, F4, F5 (`5eb2d1d`): el modo diario acumulaba descargas en RAM y analizaba el índice del día y
  normalizaba nombres fuera del proceso con límites; ahora cada día se borra al cargarlo, hay tope por día y por job,
  el índice va a otro proceso hijo con tope de 2 MiB y los nombres se normalizan en el hijo.
- Escaneo, F3, F7, F9, F10 (`18a0a14`): contrapartes de bitcoin sin coste cuadrático, sanciones con defusedxml (la
  comprobación de DTD se podía saltar), `Retry-After` no finito rechazado y espera de Nominatim con tope.
- Escaneo, F6 (`a875b31`): los ajustes solo de administrador (el resolvedor DoH) ya no llegan a la procedencia.
- Pasada dirigida, F1 y F4, medio (`2af129f`): la compresión apilada inflaba gigas sin contarlos; ahora se cuenta
  todo el trabajo de descompresión, una sola codificación, datos tras el final son error y el bucle cede el turno.
- Pasada dirigida, F2 y F3, medio y bajo (`3847d5c`): las credenciales del resolvedor salían en los mensajes de error.
- Pasada dirigida, F5 y F6, bajos (`3847d5c`): la caché distingue tipo y propiedades de la entidad; GLEIF acota los
  nombres.
- Pendiente: `trx_probe` y la lectura de manifiestos remotos no tienen plazo total (pistas sin seguimiento de la
  pasada dirigida); las procedencias guardadas antes con un resolvedor privado lo conservan.

## [F7] — terminada (22/12/2026): servidor MCP

- **Plan y decisiones:** el plan interno de F7 y ADR 0014. Respuestas a Q1–Q3: Q1 sí; Q2 el acceso del
  agente está **desactivado por defecto en cada caso** y solo lo activa el dueño (o un admin); Q3 no.
- **Etapas:** núcleo de agentes con tokens personales `rst_pat_`, contexto de auditoría «agente», topes y migración
  0015 (E1, `7788514`); servicios de búsqueda, transforms, exportación y casos reutilizables (E2, `dc945da`);
  solicitudes del agente con aprobación humana, rutas de tokens y aprobaciones, `agent_tick` y acceso por caso
  (migración 0016) (E3, `6278581`); servidor MCP con autenticación, envoltorio y herramientas de lectura (E4,
  `9b90af7`); herramientas que escriben, proponen y exportan (E5, `601ed0e`, `2d97c64`); interfaz de tokens,
  solicitudes y «Acceso del agente» (E6, `6eded01`, `99fa1b9`); pruebas de contrato del MCP y E2E desde un cliente MCP
  real (E7, `67e20dc`), que encontró y corrigió que el enlace de aprobación no abría la solicitud.
- **Pruebas adversariales a ciegas:** 386 (`fdc62e6`). De 8 fallos, 4 eran del código (re-autenticación en serie,
  tipos estrictos en la entrada del MCP, cursor vacío; `7bf879a`) y 4 de pruebas que contradecían el contrato
  (`4b77c9f`, con el motivo en el commit).
- **Inyección de instrucciones** (`mcp/tests/test_injection.py`): el texto hostil de las fuentes vuelve siempre dentro
  de `untrusted`, tras el aviso fijo, sin caracteres de control ni invisibles, recortado y con su procedencia (ahora
  también `executed_by`); un agente que insiste por cualquier vía nunca consigue una ejecución sin la aprobación de una
  persona por la web.
- **Revisión de frontend** (`90ee0a2`, `70ecdcc`), con sus correcciones.
- **Seguridad:** ver «[Seguridad] — 22/12/2026».
- **`check_full.sh`:** ahora sincroniza el entorno antes de mypy (`34022be`), activa MCP en las adversariales
  (`a303d29`) y vacía la BD 2 de Redis de prueba antes de ellas (`b690013`). Ojo: su paso E2E no reconstruye las
  imágenes; hay que hacer `docker compose build api worker web` antes.
- **Validación local:** `check_push.sh` en verde en `f1ab969` (2.910 + 6.386 pruebas Python, 1.672 web y 13 de
  rendimiento, gitleaks sin fugas); `check_full.sh` con 2.821 adversariales en verde y el E2E 39 de 39 con las imágenes
  reconstruidas desde `main` (banco de 100.000 entidades a 48 fps). Capturas en `docs/capturas/F7/`
  (`e2e/capturas-f7.mjs`).

## [Seguridad] — 22/12/2026: escaneo de código de F7

Escaneo de las carpetas de F7 (`CLAUDE-SECURITY-20261222-003033/`): 14 hallazgos verificados (5 medios, 9 bajos),
todos corregidos con TDD.

- F1 (medio): el diálogo de aprobación de una machine no enseñaba sus entidades. Ahora las lista con su número, y
  «Aprobar» no se activa hasta tenerlas todas, ni si has perdido el acceso al caso (`68fee82`, `70ecdcc`).
- F2 (medio): los nombres de herramienta desconocidos no contaban para el límite por token y llenaban la auditoría.
  Ahora cuentan, los de más de 128 caracteres se rechazan y la auditoría guarda «unknown» (`198e8f3`).
- F3 y F4 (medios): un inicio de sesión o un alta de token en plena carrera con un cambio de contraseña, la activación
  de MFA o la desactivación del usuario sobrevivía al cambio. Ahora sesiones y tokens van ligados a una versión de
  credenciales (migración 0017) (`415b4de`).
- F5 (medio): la lista de tokens no tenía tope. Ahora da los activos y los revocados o caducados de los últimos 30
  días, como mucho 50 (`415b4de`).
- F6 y F7 (bajos): `truncated` de la búsqueda y la paginación de casos dejaban deducir casos ocultos al agente. El
  filtro va ahora en la consulta (`198e8f3`).
- F8 (bajo): el detalle de una solicitud no volvía a comprobar el acceso al caso. Sin acceso, se devuelve sin valores
  ni nombre de grafo (`f6b032c`).
- F9 (bajo): `add_entities` podía sobrescribir propiedades y tipo de entidades existentes. Ahora solo añade
  (`198e8f3`).
- F10 (bajo): las entidades del agente disparaban triggers. Ya no; lo que produce una ejecución aprobada por una
  persona sí los dispara (`f6b032c`).
- F11 y F14 (bajos): valores y ajustes del agente con caracteres bidi o invisibles. Se muestran escapados y marcados
  con «contiene caracteres ocultos» (`68fee82`, `70ecdcc`).
- F12 (bajo): el `op_id` del agente podía coincidir con el de un paso de machine. Ahora se deriva por token
  (`198e8f3`).
- F13 (bajo): crear un token pedía solo la contraseña. Con MFA activado pide también el código (`415b4de`,
  `e2c063c`).

## [F5] — 22/12/2026: defectos de pantalla de las machines

Vistos en las capturas de F5 y corregidos con pruebas (`4849187`, revisión `70ecdcc`): lo que añade un paso se coloca
junto a su origen y la vista se reencuadra (o se ofrece «Ajustar a la vista» si la has movido); las etiquetas del
lienzo no quedan tachadas por los enlaces; los pasos dicen qué seleccionan («Seleccionar nombres DNS»); «Cancelar
machine» es un botón; y la pregunta dice «Se cancelará a las HH:MM (en N min)» junto a «Transcurrido». El plazo por
defecto de una pregunta es de 1 hora (`DEFAULT_PROMPT_TIMEOUT`); no se ha cambiado. Capturas rehechas en
`docs/capturas/F5/`.

## [F5] — terminada (21/12/2026): machines, triggers y programación

- **Plan y decisiones:** el plan interno de F5 y ADR 0013; decisiones de Claude,
  revisables. Las machines son contenido de plugin (YAML) o propias del usuario; se ejecutan en el servidor (worker)
  con un evaluador de expresiones restringido (nunca `eval`).
- **Etapas:** evaluador de expresiones (E1, `f795727`), contrato de machine (E2, `7d59c3d`), persistencia y API
  (E3, `8f65ef6`), motor de ejecución con pausa, reanudar, cancelar y pregunta (E4, `fa9b9e1`), triggers (E5,
  `9a48676`), programación con diff, avisos y webhooks (E6, `4d2aff1`), interfaz de lista, editor YAML, lanzar y panel
  de ejecución (E7, `31f5c45`), interfaz de triggers, programación, campana y administración (E8, `0692830`) y las 5
  machines de ejemplo (E9, `71bf893`, `4658eba`).
- **Pruebas adversariales a ciegas** (ejecuciones, triggers, programación y webhooks) y **revisión de frontend**,
  con sus correcciones (`aedb1d5`, `6221715`, `acb168d`, `d80882c`).
- **Seguridad:** escaneo de código de las carpetas de F5 (`CLAUDE-SECURITY-20261221-064133/`, 15 hallazgos) y escaneo
  dirigido a sus 14 pistas sin seguimiento y a la tanda del worker que se perdió (`CLAUDE-SECURITY-20261221-181541/`,
  17 hallazgos, 12 medios y 5 bajos). Todos corregidos con TDD (ver las entradas «[Seguridad] — 21/12/2026»).
- **E2E:** dos pruebas de `e2e/machines.spec.ts` comprobaban mal: «Huella de dominio» esperaba 9 pasos y la machine
  tiene 8 de primer nivel (el `parallel` es uno); las de móvil a 375 px no iniciaban sesión y medían el formulario de
  entrada. Corregidas para que comprueben lo que dicen (`91ea968`).
- **Validación local** (sin CI de GitHub desde el 21/12): `check_push.sh` en verde en `a8f2f16` (2.910 + 6.157
  pruebas Python, 1.526 web y 13 de rendimiento, gitleaks); `check_full.sh` en `be2bc83` con unitarias, web y 2.439
  adversariales en verde, y el E2E completo repetido tras las correcciones en la pila reconstruida: 36 de 36 en verde
  (1 `@live` aparte). Capturas en `docs/capturas/F5/` (`e2e/capturas-f5.mjs`).

## [Seguridad] — 21/12/2026: escaneo dirigido de F5 (pistas y worker)

- F1 (medio): un `.rastro` podía reutilizar un registro de procedencia grande hasta 100.000 veces y hundir el worker al
  guardarlo. Ahora las referencias tienen además un presupuesto de 16 MiB de JSON en total (se cuenta el tamaño de cada
  referencia); lo que pasa se descarta con aviso.
- F5 (medio): `entities-schema.yaml` iba a PyYAML sin tope. Ahora se rechaza con `member_too_large` por encima de 1 MiB,
  antes de parsearlo.
- F6 (medio): `graph.json` (hasta 64 MiB) podía multiplicar su memoria con millones de `[]`. Antes de parsear se cuentan
  los `[` y `{`; más de 2 millones da `member_too_large`.
- F17 (bajo): sumar enlaces repetidos de un `.rastro` pasaba del tope por enlace y podía llegar al límite del entero de
  la base de datos. La suma queda en 1.000.000.000.
- F10 (medio): las programaciones solo tenían tope por grafo (100), así que un usuario podía acumular miles repartidas
  en sus grafos y saturar el barrido. Ahora hay un tope de 200 activas por usuario (por encima del de 100 por grafo, que así sigue alcanzable) (429 `schedule_limit`, con cerrojo
  consultivo por usuario); crear o reactivar por encima del tope se rechaza, las desactivadas no cuentan.
- F14 (medio): confirmar una programación no estaba ligado a la definición revisada. `POST` y `PATCH` aceptan
  `definition_sha256` (la del detalle de la machine) y, si ya no es la actual, responden `409 machine_changed` sin
  crear ni cambiar nada. La web la manda al crear y, ante el 409, avisa, quita las confirmaciones y recarga la machine.
- F3: desactivar un trigger con otra grafía del UUID de una machine propia insertaba una fila nueva por grafía y el
  listado no tenía tope. Ahora la referencia se canonicaliza (`custom.<uuid>` en minúsculas y con guiones) en la
  frontera de la API, hay como mucho 200 filas por grafo (429 `trigger_limit`, `scope: rows`) y el listado las limita.
- F13: tomar la fila que había activado otra persona se saltaba el tope de 50 triggers por usuario; ahora cuenta.
- F16: activar un trigger acepta la `definition_sha256` revisada; si ya no es la actual, `409 machine_changed`, igual
  que al lanzar. La web la manda (la de la lista, o la del detalle si la machine no tenía fila), avisa, recarga y
  descarta la confirmación.
- F8: el barrido de triggers dejaba su presupuesto de expresiones en `sys.maxsize` tras la primera operación; ahora
  el tope vuelve para las siguientes y lo que no cabe se aplaza al barrido siguiente.
- F7 (medio): un informe cargaba en el worker de 1 GB todo lo que pesara el grafo (notas y propiedades enormes, muchos
  enlaces) y además lo serializaba en una segunda copia, antes incluso de tener el turno de render. Ahora el worker
  estima por SQL el tamaño de lo que va a cargar (entidades pedidas, enlaces entre ellas y procedencia,
  `estimate_report_bytes`) y por encima de `MAX_REPORT_BYTES` (64 MiB) el informe termina en `error` con el código
  `report_too_large` y un mensaje que propone una selección o el CSV, sin traer nada. El render serializa solo cuando
  tiene el turno y suelta los datos al hacerlo: no quedan dos copias completas en el worker.
- F15 (bajo): la pregunta de confirmación de una machine enseñaba el paso siguiente según la definición actual y
  editable de la machine, no la congelada que se ejecuta. `prompt` (en la ejecución y en el evento `prompt`) trae ahora
  `next_step: {index, step}` sacado de la definición congelada y la web lo usa en vez de pedir la machine
  (`docs/api/F5.md` §2.2).
- F2 (medio): un paso `filter`, `select`, `bookmark`, `run` o `parallel` cargaba de golpe las propiedades de todo el
  conjunto de trabajo (hasta 64 KiB de JSON hostil por entidad) y podía tumbar el worker por memoria. Ahora solo
  `filter`/`select` con `where` leen propiedades, solo de las entidades que pasan tipo y bookmark, por tandas de 4 MiB
  o 500 entidades (`core/machines/view_batches.py`), y con 128 MiB por paso como tope medido en la BD antes de leer:
  si se pasa, el paso falla con `props_too_large`.
- F4 (con F19, medio): el barrido de triggers traía 20 operaciones `add_entities` enteras (`payload` y `effects`) y las
  propiedades de todas las entidades nuevas a la vez. Ahora las altas se extraen en la BD (solo `seq`, `id` y
  `run_id`) y las vistas se leen por tandas, con 128 MiB por barrido: si no caben, el barrido se corta entre
  operaciones y el resto va en el siguiente, sin perder entidades.
- Topes decididos por Claude; revisables.
- F9 (medio): el tope de coste de las expresiones cobraba 1 nodo por una búsqueda de subcadena de cualquier
  tamaño, y una aguja de 99 caracteres contra 29.999 hacía ~3 millones de comparaciones por nodo en el bucle del
  worker. Ahora las operaciones de texto suman 1 por cada 1.024 caracteres comparados en el peor caso (`in` y
  `contains`: posiciones × largo de la aguja; `==`, `!=`, `<`…, `startswith` y `endswith`: el texto más corto).
  Esa búsqueda pasa del tope (`expr_cost`) y lo más caro que cabe tarda por unidad lo mismo, en orden de
  magnitud, que una expresión corriente (prueba contra una referencia de la misma ejecución).
- F11 (medio): `GET /api/machines` volvía a validar (analizar expresiones, compilar regex) todas las machines
  listadas en cada petición. La validación se guarda en caché (`core/machines/check_cache.py`, 2.048 entradas) por
  huella de la definición, versión del catálogo y huella de los transforms en uso; cambiar cualquiera de las tres
  da el resultado actual.
- F12 (medio): el cierre de una ejecución programada, dentro del barrido global, partía un lote de marcas que
  fallaba hasta operaciones sueltas (2n-1 envíos) sin tope. Ahora una marca que no cabe en la entidad se salta sin
  enviarla, un lote rechazado quita la operación que señala el error, cada cierre hace como mucho 64 envíos y el
  barrido deja de cerrar al gastar 256 (las demás, al siguiente). `diff.unmarked` cuenta lo que quedó sin marcar.

## [Seguridad] — 21/12/2026: la confirmación de una machine vale para la versión confirmada

- F2 (con F16, medio): al editar una machine compartida, las programaciones y los triggers de otras personas seguían
  con `confirmed` y corrían la versión nueva como su dueño sin volver a confirmarla. Ahora guardan la huella de la
  definición (`definition_sha256`, SHA-256 de la definición congelada; migración `0014`) al crearse o confirmarse; si
  al disparar ya no coincide, pierden `confirmed` (vuelve la pregunta implícita de F5-11), se audita
  `schedule.machine_changed` / `trigger.machine_changed` y su dueño recibe un aviso una vez
  (`schedule_machine_changed`, también por webhook, o `trigger_machine_changed`). Un `PATCH` de la programación tras
  el cambio pide `confirm: true` otra vez. Las filas anteriores adoptan la huella actual en el primer barrido.
- F13 (bajo): `confirm` y `disclaimers_accepted` de un lanzamiento manual valían para la versión que hubiera al
  lanzar. El detalle de la machine trae `definition_sha256`, la web la manda al lanzar y una huella que ya no es la
  actual da `409 machine_changed` (el diálogo lo explica, quita la confirmación y recarga la versión nueva).

## [Seguridad] — 21/12/2026: importación, hallazgos F10, F12 y F15 (S5e)

- F10: como mucho 3 importaciones en cola o en marcha y 200 MiB de ficheros guardados por usuario (429 `import_busy`);
  al acabar o cancelar, el fichero se borra de Postgres.
- F12: el worker comprueba otra vez, antes de aplicar, que el autor sigue activo y con escritura en el caso; si no,
  la importación acaba en `error` sin escribir.
- F15: un usuario ocupa como mucho 1 de los 2 huecos del worker (`MAX_PER_USER`).
- Topes decididos por Claude; revisables.

## [Proceso] — 21/12/2026: sin CI de GitHub

- los workflows de GitHub Actions `ci.yml` y `full.yml` quedan
  desactivados y ya no se consultan; los ficheros siguen en el repo como referencia.
- Nuevo `scripts/check_push.sh`, obligatorio antes de cada push: los mismos comandos que `ci.yml`, desde las mismas
  carpetas y en un entorno limpio (sin `.env` ni variables locales), más gitleaks sobre lo que se va a subir.
  `scripts/check_full.sh` pasa gitleaks sobre todo el historial.
- Los dos fallos que tenía la CI al desactivarla están corregidos:
  - `test_stub_data.py` importaba de `conftest` (choque en una sola sesión de pytest); ahora una prueba impide que
    ningún test vuelva a importar de `conftest`;
  - las pruebas de tiempo de las expresiones (fuzz y regex) usaban umbrales absolutos (10 y 100 ms) que fallaban en
    un runner o con la máquina cargada; ahora miden contra una referencia de la misma ejecución, con la mejor de
    varias medidas. Lo que protege de verdad contra la explosión sigue siendo el tope de coste y RE2.

## [Seguridad] — 20/12/2026: escaneo de código de F6 y correcciones

- Se escanearon las carpetas que toca F6 (claude-security, `--mode scan`, esfuerzo medio, `--scope`). El informe es
  `CLAUDE-SECURITY-20261220-141242/`: 105 ficheros, 83 investigadores, 2 rondas de verificación (la primera se cortó
  por el límite de uso y se reanudó), estado verificado. Dio 45 hallazgos (32 medios, 13 bajos), todos para tumbar o
  saturar el servicio desde una cuenta autenticada o desde un sitio investigado; ninguno de fuga de datos ni de toma de
  control.
- Los 45 están corregidos con TDD (pruebas `test_f6sec_*`):
  - **Importación (F1, F3, F5, F7–F10, F16–F19, F36, F37, F48):**
    - los ZIP con BZIP2 o LZMA, o con más entradas declaradas que el tope, se rechazan antes de abrirlos;
    - el XML y el XLSX tienen topes de elementos y atributos antes de reservar memoria;
    - el CSV tiene un tope de separadores por línea;
    - GraphML y `.mtgx` se recorren en tiempo lineal;
    - límites por usuario: 1 vista previa, 2 subidas y 3 importaciones pendientes (429 `import_busy`), y un
      presupuesto global de bytes en vuelo;
    - el hueco del worker no se suelta hasta que acaba el hilo de análisis;
    - la procedencia de un `.rastro` entra marcada como declarada en el fichero, con el importador como actor.
  - **SafeClient y transforms web (F2, F4, F6, F12, F22, F23, F25, F26, F40, F46, F49, F50):**
    - las redirecciones no leen el cuerpo de cada salto;
    - la descompresión está acotada (solo gzip y deflate);
    - el rate limit no acumula deuda;
    - robots.txt tiene topes y se compara en tiempo lineal;
    - el charset de la página sale de una lista permitida;
    - los hosts demasiado largos se saltan;
    - un sustituto UTF-16 suelto ya no deja un job en «en curso»;
    - `RASTRO_EGRESS_ALLOW` solo vale para servidores remotos y TRX y para los transforms que declaran
      `needs_egress`.
  - **Cola, worker y memoria de la API (F13–F15, F24, F27, F35, F38, F39, F44, F45, F47):**
    - cancelar y borrar quitan los jobs de la cola de arq;
    - un usuario tiene como mucho 3 jobs en marcha;
    - arq no guarda resultados;
    - la colocación de resultados es casi lineal;
    - `/state`, los informes y la exportación tienen huecos globales y por usuario (429 `*_busy`); la web reintenta
      `state_busy`;
    - TRX y rastro-remote acotan sus entidades y analizan fuera del bucle de eventos.
  - **Paquetes, administración y proxy (F21, F41, F43, F51, F52):**
    - un paquete tiene como mucho 500 tipos y 16 niveles de herencia;
    - instalar desde una URL tiene un plazo total de 60 s;
    - cambiar la URL de un servidor remoto borra su token;
    - el YAML se analiza en un hilo, con un tope de 256 KiB por fichero;
    - `X-Forwarded-For` solo se acepta de los proxies de `RASTRO_TRUSTED_PROXIES`; uvicorn deja de reescribir la
      IP del cliente (`--no-proxy-headers`). Se probó a fijar la subred de la red `edge` para acotar la lista a Caddy,
      pero chocaba con redes ya creadas en el host y la pila no arrancaba: la lista queda en los rangos privados de
      Docker.
  - **Regex de paquetes (F11, F20, F42):** ver la entrada anterior (RE2 y Web Worker).
- Pasada a las 32 pistas que nadie siguió (el informe nombra 20):
  - 4 se revisaron dentro del lote de paquetes, sin fallo;
  - de las otras 14: 2 reales (bajas), 4 repetían hallazgos y 8 no eran fallo;
  - corregidas las 2 reales: el worker vuelve a comprobar al empezar cada job que su autor sigue activo y puede
    escribir en el caso, y las evidencias de un `.rastro` se comprimen fuera del bucle de eventos.
- Decisiones tomadas por Claude, revisables:
  - **Límites:** todos los nuevos (cifras en SYSTEM_DESIGN).
  - **Contadores por proceso:** los de importación cuentan por proceso de la API, así que con varias réplicas
    valen por réplica.
  - **Análisis desbocado:** un análisis de importación que se pasa de tiempo sigue vivo hasta acabar, aunque ya no
    puede apilarse.
  - **Token borrado:** un servidor remoto cuyo token se borra sigue activo y falla con 401 hasta tener uno nuevo; la
    UI no avisa de que se borró.
  - **XLSX:** se rechaza si cualquier hoja tiene una fila de más de 16.384 celdas, no solo la elegida.
- De paso: la retención de un caso se comparaba con la fecha local del contenedor y la base jurídica con la UTC; cerca de
  medianoche un caso válido se rechazaba con 422. Ahora las dos usan UTC (salió en `check_full.sh` al cruzar medianoche).
- Al cerrar, el E2E Domain → IPv4 → AS no llegaba al simulador de fuentes: desde F23 los transforms locales no
  reciben `RASTRO_EGRESS_ALLOW`. Con `RASTRO_SOURCE_STUB` (solo E2E) toda petición va al stub, así que en ese modo sí
  la reciben: es lo único que alcanzan.
- `check_full.sh` en verde: estáticos; unitarias 1.602 + 3.990; web 1.288 + 13; adversariales 2.439; E2E 32, más 1
  `@live` saltado; fps (peor tramo) 59,5 con 50.000 entidades y 40,6 con 100.000. Las etapas 1 a 3 corrieron antes de
  los dos últimos arreglos (subred de Docker y simulador), que se probaron con lint, tipos, sus pruebas y el E2E.
- Pendiente: el manifiesto remoto y la prueba de conexión TRX siguen sin plazo total. Un paquete con mucha herencia
  aún puede tardar unos 2 s en construir el catálogo (acotado por los topes).

## [Seguridad] — 20/12/2026: las regex de los paquetes ya no pueden colgar la API

- Las `validation` y `regex_detect` del catálogo (núcleo y paquetes) se evalúan con RE2, que es lineal: `^(a+)+$` contra
  un valor hostil de 2.048 caracteres responde en milisegundos (CWE-1333).
- Un patrón que RE2 no admite (referencias hacia atrás, anticipación, retrospección) se rechaza al instalar con
  422 `type_regex_unsupported`, en `rastro-sdk package build` y al construir el catálogo. Los patrones del núcleo dan
  el mismo resultado que antes (prueba de equivalencia con `re`).
- La web ya no evalúa en el hilo principal el `regex_detect` de un paquete instalado (F6-32): corre en un Web Worker con
  2 s de presupuesto; si se pasa, se termina y el pegado sigue con los detectores del núcleo y un aviso. Los del núcleo
  siguen en el hilo principal. La vista previa del diálogo «Pegar» usa el mismo camino.

## [Pruebas] — 20/12/2026: el E2E de transforms ya no depende de la red

- El E2E Domain → IPv4 → AS corre ahora con las fuentes simuladas.
  - `docker-compose.e2e.yml` añade `sources-stub` en una red aislada. Ese servicio da respuestas fijas de DoH y de
    RIPEstat, con valores de documentación: 203.0.113.10 y AS64500.
  - Con `RASTRO_SOURCE_STUB`, el worker manda toda fuente a ese servicio, y las reglas SSRF siguen valiendo.
  - `check_full.sh` levanta el worker así antes del E2E y lo deja como estaba al acabar.
- La misma cadena contra Cloudflare y RIPEstat reales es la prueba `@live`. Solo corre con `RASTRO_E2E_LIVE=1`,
  fuera de `check_full.sh`.
- El 4.º `check_full.sh` del 20/12 falló en este E2E: no se vio la procedencia del AS en 15 s. Con fuentes en directo,
  la red es la causa más probable, pero no está demostrada.
  - Con el simulador ha pasado 5 de 5 veces.
  - La prueba `@live` ha pasado 1 de 1.
- `check_full.sh` en verde con el E2E simulado: estáticos; unitarias 789 + 2.002; web 1.210 + 13; adversariales 2.439;
  E2E 32, más 1 `@live` saltado; fps (peor tramo) 60,0 con 50.000 entidades y 41,3 con 100.000.
- La pasada anterior dio 1 error en una adversarial (`test_upload_blocks_manual_writes_or_stays_consistent`):
  - el fallo no fue la prueba, sino su limpieza: el borrado del grafo de 20.000 entidades pasó de 60 s;
  - suelto, ese borrado tarda 1,4 s, pero en la pasada en verde Postgres registró un `DELETE FROM graphs` de 34 s;
  - borrar un grafo grande dentro de la petición es lento bajo carga: queda **pendiente para F8** hacerlo en segundo
    plano o por lotes.
  - Diagnóstico de la pasada en verde, con `log_lock_waits` activado y `deadlock_timeout` de 1 s:
    - **no es una espera de bloqueo:** Postgres no registró ninguna;
    - **no falta ningún índice:** `test_db_fk_indexes.py` recorre todas las claves foráneas del esquema, incluidas
      las de F4a y F4b, y todas tienen índice;
    - el trigger append-only de `graph_ops` solo hace una búsqueda por clave primaria en cada fila;
    - **coincidió con un checkpoint de Postgres** que escribió durante 269 s. Lo más probable es que el borrado en
      cascada de unas 20.000 filas de cada tabla del grafo, con el disco ocupado, sea lo que tarda.
- De paso: el worker ya no lanza un `AssertionError` si se borra el grafo mientras corre un transform; el job
  termina como `missing`.

## [Seguridad] — 20/12/2026: escaneo de código de F4b y sus correcciones

- **Auditoría** (aprobada de antemano por el propietario para todas las fases; informe fuera de git en
  `CLAUDE-SECURITY-20261219-215559/`). Escaneo de código de claude-security con esfuerzo medio, con `--scope` sobre las
  carpetas de F4b y su entorno:
  - qué se leyó: `core/reports`, todos los routers, el worker, `plugins/core/reports`, el SDK y la web de imagen e
    informes, 70 ficheros;
  - cómo: 8 componentes, 44 investigadores y panel de verificación;
  - cuánto: 43 min, 138 agentes sin errores;
  - resultado: **22 hallazgos verificados**, 13 medios y 9 bajos, sin críticos ni altos.
  - Sustituye a la revisión de cambios del 19/12, que no se dio por válida.
- **Corregidos los 22 con TDD**, en cinco grupos en paralelo (cada uno en su worktree y con su BD de prueba; Opus en
  grafo y WebSocket, Sonnet en el resto):
  - **Informes:**
    - imagen de 16 Mpx como máximo; se descodifica fuera del bucle, de una en una, y después del 409 `report_running`;
    - el informe se compone en un proceso hijo con 768 MB, que se mata al vencer el plazo; un informe a la vez;
    - `clean_text` quita U+FFFE, U+FFFF y los sustitutos sueltos.
  - **Importar y exportar:**
    - columnas de ficheros diferidas: los sondeos de estado no cargan el fichero;
    - la vista previa del `.mtgx` va en streaming, con topes y como mucho 2 a la vez;
    - exportar con evidencias: 64 MiB como máximo, una a la vez;
    - la procedencia importada se valida;
    - las entradas ZIP con nombre de carpeta cuentan para los topes;
    - topes de elementos XML y de entidades mientras se construye;
    - los huecos de importación caducan si el worker muere;
    - el CSV se neutraliza por tramo y va entrecomillado.
  - **Grafo, cola y WebSocket:**
    - 2.000 jobs pendientes por usuario;
    - topes de bytes: `display_overrides` 16 KiB, propiedades de enlace 64 KiB y `/state` 128 MiB (413);
    - `/ops` se pagina por bytes (campo `more`);
    - los relanzados de un lote están acotados (422 `batch_too_complex`);
    - WebSocket: 32 por usuario y 512 por proceso, con reautorización cada 10 s.
  - **Transforms y cuentas:**
    - los ajustes `admin_only` (el `resolver` DNS) solo los pone un admin;
    - la caché es por caso: ni se envenena ni revela consultas de otro caso;
    - activar el MFA tiene el mismo límite de intentos que el login, y los fallos se auditan.
- **Las 16 pistas sin revisor de seguimiento** se revisaron en una pasada dirigida (Opus, solo lectura):
  - resultado: 5 confirmadas (3 medias), 3 ya corregidas por lo anterior y 8 descartadas;
  - corregidas con TDD:
    - `.rastro` tiene topes de tamaño antes de leer el JSON, un presupuesto único con las evidencias y la procedencia
      deduplicada y acotada (100 por objeto y 100.000 por importación; 1.000 por objeto en el motor);
    - exportar: una a la vez y 413 por encima de 48 MiB;
    - el informe lee solo lo que necesita;
    - los trabajos cancelados pasan a error y el worker limpia al arrancar lo que quedó en curso.
- **Fallo funcional encontrado de paso y corregido:**
  - el anexo de procedencia de los informes salía vacío;
  - la ida y vuelta por `.rastro` perdía las entidades con procedencia;
  - las pruebas no lo veían porque sus datos usaban otra forma de la procedencia; ahora usan la del motor.
- **Primer `check_full.sh` con todo fusionado:** 3 adversariales en rojo.
  - Un fallo real: con `{"resolver", "extra"}`, la clave `admin_only` daba 403 antes del 422 de la desconocida.
  - Dos fallos de las pruebas (explicado): calculaban «ayer» con la fecha local, y entre la medianoche de Madrid y la
    de UTC la revisión aún no había vencido para el servidor, que fecha en UTC. Ahora usan UTC.
- **Segundo y tercer `check_full.sh`:** adversariales de exportación en rojo, todos por 429 `rate_limited`.
  - Causa: el tope de exportaciones por usuario (primero 10 y luego 60 cada 5 min). Una tanda normal de pruebas lo
    pasa, igual que un uso intenso legítimo.
  - Decisión: se quita ese tope. La memoria ya la acotan el hueco único de exportación (429 `export_busy`) y la
    estimación de tamaño (413); acaparar el hueco solo retrasa las exportaciones de otros, que reintentan.
- **Cuarto `check_full.sh`:**
  - en verde: estáticos; unitarias 789 + 1993; web 1210 + 13; adversariales 2439;
  - E2E: 31 de 32. Falló el de Domain → IPv4 → AS, que llama a RIPEstat en directo: con la caché ya por caso, la
    consulta va a la red y pasó del plazo de 15 s. Repetido, pasan los 32;
  - banco de fps: con 50.000 entidades, el peor tramo da 59,3; con 100.000, 40,3 (el mínimo es 30).
- **Cambios de comportamiento a tener en cuenta:**
  - la caché de transforms ya no se comparte entre casos (F2-06);
  - una imagen de informe de más de 16 Mpx se reencuadra en el cliente;
  - lanzar «todos los transforms» sobre muchas entidades puede dar 429.
- **Pendiente para F8:**
  - exportar en un proceso hijo que se pueda matar;
  - bajar el presupuesto total de importación (200 MiB) a lo que cabe en el worker;
  - un tope del texto total del informe;
  - colas separadas para importaciones, informes y transforms;
  - un tope de bytes acumulado por grafo al escribir;
  - borrar los grafos grandes en segundo plano o por lotes.

## [F4b] — terminada (19/12/2026): imagen del grafo e informes PDF/DOCX

- **Decisiones del usuario (19/12/2026):** como mucho 2.000 entidades por informe (más: selección o CSV); marca de
  clasificación en cada página, elegida al generar (Ninguna, Uso interno, Confidencial por defecto), sin nombre de
  organización; anexo de procedencia con SHA-256 y URL de cada respuesta, sin extractos. Plan interno de F4b.
- **C2** (`d13e9c1`): contrato de informes en el SDK (`@report_writer`, `ReportData` congelado, `clean_text`),
  cargador `reports:` y verificador. ADR 0012.
- **C3** (`f115c1f`): plugins `core.pdf` (WeasyPrint sin red ni disco, Jinja con autoescape, cabecera y pie como
  elementos «running») y `core.docx` (python-docx). Pango y DejaVu en la imagen Docker. Un PDF de 2.000 entidades
  tarda ~28 s (783 KiB).
- **C4** (`38253b3`): `report_jobs` (migración 0009), `POST /api/graphs/{id}/reports`, estado y descarga única
  auditada (`graph.report` con SHA-256), `run_report` en el worker (base jurídica y tope otra vez, 300 s), PNG del
  navegador validado y recodificado con Pillow, `POST /api/graphs/{id}/image-exports` (`graph.export_image`).
  Contrato en `docs/api/F4b.md`.
- **C1** (`2333bb7`): imagen PNG (2×, 8.000 px como mucho, lienzo 2D aparte) y SVG (serializador puro con TDD)
  del grafo entero sin mover la cámara o de la vista; solo lo visible; leyenda opcional; anuncio auditado antes de
  descargar; también para `viewer` y `auditor`. Se evaluó `@sigma/export-image` y se descartó (ADR 0012).
- **C5** (`507f757`): diálogo «Generar informe» con progreso en el aviso de exportación y descarga única.
- **Revisión de diseño** (agente Sonnet con ui-ux-pro-max e impeccable): 19 puntos; corregidos los de P1 y P2
  (colores de enlace del tema de la imagen, error con icono, sin mensajes crudos, filas de 32 px con ratón,
  etiquetas sin pisarse, flechas a escala, leyenda medida y con icono, pie fijo en móvil, `aria-describedby`,
  textos) y varios P3 (idioma al abrir, `role="img"`, spinner). Quedan: icono blanco sobre amarillo, como en el
  lienzo.
- **Pruebas adversariales** (tres agentes Sonnet a ciegas, `1104b06`, `5919e73`): 278 del SVG y 370 de la API
  (permisos, límites, PNG y contenido hostil en PDF/DOCX). Encontraron 32 fallos, todos corregidos en el código:
  números no finitos en la escena (26), cuerpo por trozos sin tope al leer, selección de más de 2.000 con el 422
  genérico y tipos laxos en el anuncio de imagen. Una prueba del SVG con 50.000 nodos sube su tiempo a 20 s: lo lento
  es el DOMParser de jsdom, no el código (encuadre y SVG, ~0,5 s).
- **E2E** (`e2e/f4b.spec.ts`): PNG sin mover la cámara, SVG con leyenda y escapado, PDF y Word descargados y
  auditados. Capturas en `docs/capturas/F4b/` (`e2e/capturas-f4b.mjs`), sin desplazamiento horizontal a 375 px.
- **Tras revisar las capturas**: las etiquetas de la imagen van sobre una placa del color del
  lienzo, encima de los enlaces (antes un enlace las tachaba); la tabla del informe no repite la propiedad principal
  del tipo y omite la columna de peso cuando toda la tabla vale 0.
- **`check_full.sh` en verde** (19/12/2026, tras la auditoría, en `8f81d69`): unitarias 747 + API 1883, web 1204 + 13 de
  rendimiento, adversariales 2439, E2E 32.
- **Decisiones del usuario (19/12/2026, 22:54):** seguir con las fases siguientes sin esperar confirmación
  (F6 → F5 → F7 → F6b-1 → F6b-2 → F6b-3 → F6c → F8 → F9) y auditorías de seguridad aprobadas de antemano para todas
  las fases (claude-security, esfuerzo medio, sobre los cambios de cada fase).
- **Auditoría de seguridad** (19/12/2026; `f1e2a35..8f81d69`, 12 commits y 96 ficheros,
  claude-security, esfuerzo medio, 5 investigadores; informe fuera de git en `CLAUDE-SECURITY-20261219-213309/`):
  **0 hallazgos**, estado «verified». **No se da por válida:** la revisión tardó 77 s y cada investigador hizo entre 4
  y 8 llamadas; recibieron el diff, pero no leyeron a fondo la API, el worker ni la web. Se repitió como escaneo de
  código (ver «[Seguridad] — 20/12/2026»).

## [F4a] — terminada (19/12/2026): importar y exportar datos

- **Auditoría de seguridad** (19/12/2026; `2d161ce..464c2f3`, claude-security, esfuerzo
  medio, 7 investigadores y panel; informe fuera de git en `CLAUDE-SECURITY-20261219-180442/`): 2 hallazgos
  verificados, los dos corregidos con TDD:
  - **Medio (CWE-409):** un XLSX podía esconder una bomba ZIP en una parte que no acaba en `.xml` (openpyxl la
    busca por `[Content_Types].xml`); ahora los topes de descompresión y el veto a DTD valen para todas las partes.
  - **Bajo (CWE-407):** el mapeo de tablas recorría todas las columnas por cada celda y no tenía tope de
    entidades; ahora agrupa las propiedades una vez y para en `MAX_PARSED_ENTITIES`/`MAX_PARSED_LINKS`.
  - Pendiente, apuntado en F8: el tope de 5 min del worker no puede parar el hilo del análisis (iría en un
    proceso que se pueda matar); con los topes de arriba el trabajo ya está acotado.
- **Cobertura dudosa de esa auditoría (anotado el 19/12/2026):** fue una revisión de cambios, como la de F4b, que
  se quedó corta. No se repite aparte: el escaneo de código de F4b cubre la importación y la exportación (routers,
  `core/imports`, worker y `safe_io`), y encontró ahí fallos nuevos.
- **Rojo de `check_full.sh` al cerrar, corregido con TDD:** desde 464c2f3 el resumen de una fila saltada traía el
  valor tal cual, y un valor con NUL no cabe en el JSONB de Postgres: la importación se quedaba «en curso». El valor
  que se enseña va ahora sin caracteres de control, y si el resumen no se puede guardar el worker la pasa a error
  (no se queda colgada).
- **`check_full.sh` en verde** (19/12/2026): unitarias 708 + API 1831, web 899 + 11 de rendimiento, adversariales 2168,
  E2E 30 (el de RIPEstat en directo falló una vez por la red y pasó al repetirlo).

- **Decisiones del usuario (19/12/2026):** F4 en dos mitades (F4a datos, F4b imagen e informes); exportan datos
  `analyst` y `admin`, todo auditado; el `.rastro` va sin evidencias salvo casilla, con aviso de datos personales.
- **B1** (`a4e5859`): contrato de formatos en el SDK (`@importer`, `@exporter`) y lectores seguros `safe_io`
  (ZIP, XML con defusedxml, CSV, XLSX, neutralizar fórmulas). ADR 0010.
- **B2** (`e985c10`, agente Sonnet; revisado por mí): `.rastro`, GraphML, par de CSV, asistente CSV/XLSX y `.mtgx`
  como plugins de `core`. Un apóstrofo inicial también se protege, para que la ida y vuelta CSV sea exacta.
- **B3** (`4397603`): subida en crudo con tope de 50 MiB contado al leer (Caddy, igual), vista previa, `run_import`
  en el worker en una transacción, cancelación, plantillas, exportación auditada con SHA-256; migración 0008,
  ADR 0011, contrato `docs/api/F4a.md`. Importar exige base jurídica válida, como un transform.
- **B4** (`d16ce8b`, agente Sonnet): menú Archivo, asistente de mapeo con plantillas, progreso y resumen, deshacer
  la importación entera, «Importar en un grafo nuevo». Revisión de diseño por otro agente (Sonnet, con
  ui-ux-pro-max e impeccable): 3 hallazgos leves corregidos.
- **Pruebas adversariales** (`39002c8`): dos agentes Sonnet a ciegas, 694 pruebas (262 contra la API en marcha y 432
  contra lectores y formatos). Encontraron 30 fallos, todos corregidos en el código:
  - ZIP con deflate roto o versión rara, nombres repetidos o con NUL; XML con codificación no admitida; XLSX sin
    hojas; CSV con BOM falso; un CSV con una celda de 50 MiB ya no cuadruplica la memoria;
  - coordenadas NaN o infinitas, ids repetidos en GraphML, caracteres de control en las claves, tabulador y retorno
    iniciales que GraphML perdía; el mapeo de tablas rechaza campos desconocidos;
  - nombre de fichero con caracteres de control (daba 500; ahora 422) y base jurídica comprobada también al empezar
    y en el worker.
- Se probó que un `analyst` que en el caso es
  lector no exportara; el propietario lo descartó: manda el rol global (`analyst` y `admin` exportan datos, el `viewer` solo
  imagen en F4b, todo auditado). REQUIREMENTS F4a-01, `api/F4a.md` y las pruebas, también las adversariales, al día.
- **Revisión de las capturas** (coordinación): lo importado se coloca con un layout orgánico solo de lo nuevo, a la
  derecha de lo que había y con las etiquetas separadas, y se encuadra todo (F4a-08; modo `quiet` del motor: el mismo
  «Deshacer» lo quita); un valor saltado nombra su tipo en es/en; un enlace de una entidad saltada va como aviso y
  no cuenta dos veces.
  Revisión de diseño por otro agente (Sonnet, ui-ux-pro-max e impeccable): 6 hallazgos corregidos (la importación
  se apila en deshacer antes de colocar, una colocación fallida no avisa, el encuadre es animado y respeta
  `prefers-reduced-motion`, comillas «» y “”, y el motivo se traduce aunque falte el catálogo).

## [F3b] — terminada (19/12/2026): escalar

- **Auditoría de seguridad de F2 y F3b** (19/12/2026, aprobada por el usuario). Claude Security, revisión de los
  cambios `2651e4f..618e88f` (45 commits, 301 ficheros), esfuerzo medio, 13 investigadores y panel de 3
  verificadores por candidato. Resultado verificado: **0 hallazgos**. Dos candidatos de gravedad baja descartados
  2 a 1: un analista puede cambiar en una ejecución el resolvedor DNS que fijó el administrador, pero el cliente
  anti-SSRF solo deja salir a direcciones públicas (sin lista de excepciones por defecto), así que no alcanza nada
  interno. Informe local en `CLAUDE-SECURITY-20261219-140321/` (fuera de git).
  - **Cobertura dudosa (anotado el 19/12/2026):** fue una revisión de cambios, el mismo método que se quedó corto en
    F4b. No se repite aparte: el escaneo de código de F4b (`CLAUDE-SECURITY-20261219-215559/`) cubre todos los
    routers, el worker y el SDK, y encontró en ese código fallos que esta revisión no vio (por ejemplo, el ajuste
    `resolver` del DNS con `RASTRO_EGRESS_ALLOW`).
- Números del menú de transforms con el idioma de la aplicación (`toLocaleString(i18n.language)`).

- **Tras el cierre: etiquetas que faltaban con la leyenda de «Ver por».** En la captura `02-comunidades.png` un
  correo salía sin etiqueta. Causa: la distribución se calculaba para el lienzo sin leyenda y, al abrirla, «Ver todo»
  alejaba más; además no contaba los iconos agrandados por «Ver por». La prueba anterior (`labelFit.test.ts`) solo
  miraba la cuenta del layout, no lo que dibuja sigma. Corregido:
  - las distribuciones reservan siempre la franja de la leyenda (alto máximo 176 px, con desplazamiento dentro);
  - el layout cuenta el tamaño de cada icono, el aire de 3 px de la rejilla de etiquetas y deja 7 px entre cajas;
  - la rejilla de etiquetas mide el icono como lo dibuja sigma al alejar;
  - jerárquico y ortogonal en AUTO eligen la dirección después de separar, no antes.
  - Pruebas nuevas: `e2e/labels.spec.ts` (5 distribuciones, con la leyenda de Comunidades y con PageRank; 30 de 30
    en verde, antes fallaba) y `labelFitCapture.test.ts` (el grafo de la captura con 8 órdenes de id).
  - Quitado `RASTRO_BENCH=0`: el banco de fps corre siempre en `check_full.sh`. 100.000 entidades queda al límite
    (30–32 fps en el peor tramo): riesgo apuntado para F8.

- **B7, cierre.**
  - **Pruebas adversariales de caja negra.** Las escribieron dos agentes (Sonnet) que veían el contrato y no el código.
    - API (`tests_adversarial/test_prefs*.py` y `test_search*.py`): 288 casos.
    - Web (`*/adversarial/*.adv.test.ts`): 198 casos.
  - **Fallos encontrados y corregidos en el código:**
    - `PUT /prefs` con el carácter NUL daba 500; ahora da 422.
    - Sin acceso, `PUT /prefs` validaba antes de comprobar el acceso; ahora da 404, como `/ops`.
    - El 422 devolvía el nombre del campo que sobraba; ahora señala solo el objeto que lo contiene.
    - El nodo de colección heredaba NaN de un miembro mal colocado.
    - La escala de «Ver por» desbordaba con ±1e308.
    - Recortar el nombre de un filtro partía un emoji.
    - PageRank y las comunidades fallaban con ids como `constructor`: graphology usa objetos planos, así que dentro
      de él los nodos se llaman `n0`, `n1`….
  - **Revisión de diseño de conjunto** (Sonnet, `ui-ux-pro-max` e `impeccable`). Corregido:
    - Borrar un filtro guardado deja «Deshacer» con el foco, en vez de borrar sin vuelta atrás.
    - Guardar con un nombre que ya existe lo dice («Sustituido»).
    - Quitar «Ver por» devuelve el foco al lienzo.
    - «Más acciones» se cierra con Escape (el foco vuelve a «…»), con un clic fuera y al elegir un «Ver por».
    - En la leyenda, «Comunidad n» sustituye a «Grupo n» (esa palabra es de las colecciones), con el recuento en su
      columna.
    - Singular de «Marcar las n visibles».
  - **Regresión corregida.** A 375 px la barra del grafo se desbordaba: con «Ver por» eran 8 botones de 44 px. Por
    debajo de 768 px, «Ver por» va dentro de «Más acciones».
  - **E2E.** `e2e/f3b.spec.ts` añade 4 pruebas:
    - «Ver por» recordado al recargar;
    - colección abierta por teclado, sacar una y desagrupar, recordado;
    - un miembro buscado sale de su colección;
    - «Buscar» abre la entidad.

    En total, 21 de 21. Capturas regeneradas en `docs/capturas/F3b/`.
  - **`check_full.sh` en verde.** 1.224 unitarias de API, 821 web, 1.906 adversariales, 21 E2E y el banco de fps.
    - 50.000: peor tramo 56 fps.
    - 100.000: peor tramo 30–32,5 fps, con poco margen (media 37–40). En B6, medido en frío, daba 44.
    - Los fotogramas lejanos, por separado, tardan 17 ms. Las caídas llegan tras el tramo cercano, que genera mucha
      basura que se recoge en el lejano. Bajar el tope de etiquetas a 2.000 no lo mejora, así que sigue en 4.000.
    - El plan pide una mediana de 30 fps; el banco exige más, el peor tramo.
  - **Pendiente.** La auditoría de seguridad de F2 y F3b, a la espera de la aprobación del usuario.
- **B6, nivel de detalle y banco de fps** (`e2e/bench-fps.mjs`, en `check_full.sh`). Recorrido de 10 s (acercarse,
  desplazarse, alejarse) en Chromium con la GPU del equipo (Iris Xe). Con 50.000 entidades el tramo lejano iba a
  **12 fps**: el 42 % del tiempo era la rejilla de etiquetas buscando sitio entre todo lo visible. Con más de 4.000
  nodos a la vista ya no se buscan etiquetas (solo las resaltadas): **60 fps** en los tres tramos con 50.000 y
  **44–53 fps** con 100.000. Las colecciones se calculan 0,3 s después de abrir, no antes del primer dibujo. Apertura
  de 50.000 (mediana de 3, ya en caché): **4,3 s** hasta el contador (servidor 1,2 s, descarga 0,5 s, sigma 1,2 s);
  la primera en frío, 6 s; 100.000, 8,8 s. Pasa del objetivo de 4 s; el usuario lo acepta (tarjeta de decisión,
  19/12/2026) y la carga por partes va a F8.
- **B5, colecciones** (`apps/web/src/features/collections`, ADR 0008): las entidades del mismo tipo con los mismos
  vecinos (25 o más, configurable de 5 a 500) se ven como un nodo cuadrado «N × Tipo» con enlaces agregados; su panel
  permite desagrupar del todo o en parte y se recuerda por grafo y usuario. Solo vista: no crea operaciones. «Ver
  todo» deja fuera lo oculto y lo agrupado. Pruebas: cálculo (50.000 entidades en < 1,5 s), capa, almacén, panel,
  llegada de entidades nuevas, deshacer y rehacer; capturas 07–09. Revisada por un agente separado (Sonnet, con
  ui-ux-pro-max e impeccable): corregidos los tres P1 (ruta de teclado desde el detalle, foco al abrir, cerrar y
  desagrupar, y «Seleccionar y sacar del grupo» con su efecto a la vista) y los P2 (orden natural, filtro sin
  resultados, umbral con «Aplicar» y error, marcas obsoletas, «Marcar las visibles», textos más claros). Quedan como
  P3: una acción «Volver a agrupar» en el aviso.
- **B2, filtros guardados** (`analysis/savedFilters.ts`, `SavedFilters.tsx`): el diálogo de filtros guarda las
  condiciones con nombre (50 como mucho) por grafo y usuario y las vuelve a cargar; lo que vuelve del servidor se
  revisa antes de usarlo.
- **B2 y B3, servidor** (0939ac8). Vistas guardadas por grafo y usuario (`graph_prefs`, migración 0007) y búsqueda
  global auditada con límite de 30 por minuto (`docs/api/F3b.md`). Las implementó un agente (Sonnet) con 61 pruebas;
  revisadas y pasadas de nuevo aquí.
- **B3, página «Buscar»** (`apps/web/src/features/search`): busca al enviar en todos los casos abiertos del usuario,
  agrupa por caso y grafo y abre la entidad seleccionada y centrada en su grafo (`?entity=`). Revisada por un agente
  separado (Sonnet, con ui-ux-pro-max e impeccable): sin P1; corregidos los P2 y P3 (repetir búsqueda tras un 429,
  ayuda fuera de la fila, «Buscando…», aviso si la entidad ya no está, coincidencia subrayada, nombre accesible con
  caso y grafo, campo sincronizado con Atrás).
- **Corregido:** al salir del grafo justo después de cambiar el tema, sigma lanzaba «Container has no width» desde el
  `ResizeObserver` del lienzo; ahora no redimensiona un contenedor sin tamaño.
- **B4, «Ver por»** en `apps/web/src/features/viewlets`:
  - tamaño y color según una métrica (sobre lo visible) o una vista propia con una propiedad numérica, con leyenda;
  - se recuerda por grafo y usuario en `graph_prefs` (B2 conectado en pantalla);
  - rampa por tema y paleta Okabe-Ito para comunidades; la leyenda selecciona cada grupo;
  - corregido de paso: «Ver todo» no veía los avisos flotantes (buscaba en el contenedor equivocado), así que el
    encuadre de F3a no les dejaba sitio; ahora los busca en `data-canvas-area`;
  - revisión de diseño por un agente separado (Sonnet, con ui-ux-pro-max e impeccable): corregidos los P1 (contraste
    de la rampa en oscuro, leyenda sobre nodos, comunidades solo por color con rojo y verde) y los P2 y P3 salvo
    mostrar los nombres legibles de las propiedades en el diálogo;
  - capturas en `docs/capturas/F3b/`.
- **B1, métricas** en `apps/web/src/features/metrics`, con TDD:
  - grado de entrada, de salida y total, peso, PageRank, intermediación (Brandes exacta hasta 2.000 nodos; por
    encima, 200 orígenes con semilla fija) y comunidades (Louvain con semilla, numeración estable);
  - corren en un Web Worker;
  - con 50.000 entidades, cada una tarda menos de 0,7 s (`metrics.perf.test.ts`).
  - Dependencias nuevas, MIT y con versión fija: `graphology-metrics` 2.4.2 y `graphology-communities-louvain` 2.0.2.

## F3a — todas las etiquetas legibles al distribuir (19/12/2026)

Criterio: con ≤ 50 entidades en un lienzo de 1440×900, tras cualquier distribución y su encuadre,
todas las etiquetas sin solapes; los nodos de un camino, siempre con etiqueta. Revisión independiente (Sonnet,
`ui-ux-pro-max` e `impeccable`): 3 P1 y 4 P2, corregidos.

- `analysis/labelFit.ts`: la cuenta del encuadre (la misma en el lienzo y en las distribuciones) y una separación que
  deja sitio a cada etiqueta a la escala con que se verá; orgánico y circular se empaquetan cerca de zoom 1. Con un
  presupuesto de trabajo fijo (repetible) y hasta 2.000 nodos. Prueba del criterio en `labelFit.test.ts`.
- Jerárquico y ortogonal: dirección «Automática» (por defecto), hacia abajo o hacia la derecha según cuál se vea más
  grande (las dos solo hasta 500 nodos).
- La rejilla de etiquetas ofrece más candidatas por celda (tope 60) y decide por solapes; lo resaltado se pinta
  siempre. En grafos de hasta 2.000 nodos, las etiquetas no dependen del tamaño del icono.
- El encuadre deja libre la franja de los avisos y se repite al cambiar el ancho del lienzo si no se había movido.
- Límite conocido: unas 50 etiquetas de ~25 caracteres no caben en un lienzo de 840 px; ahí se ven las que caben.

## F3a — arreglo de las distribuciones y las etiquetas (19/12/2026)

Defectos vistos en la captura del camino sobre el jerárquico; revisión independiente (Sonnet, `ui-ux-pro-max` e
`impeccable`): un P1 y cuatro P2, corregidos.

- **Sin solapes en las distribuciones.** Jerárquico, ortogonal, en bloque y circular reservan sitio para el icono y su
  etiqueta (≈ 7 unidades por carácter, hasta 48), no solo para el icono.
- **Encuadre tras distribuir**, de todo o de la selección. El encuadre cuenta la etiqueta de la derecha.
- **Etiquetas que no tapan nodos.** La rejilla de etiquetas trata los iconos a la vista como obstáculos (hasta 5.000) y
  deja 3 px de aire. Lo resaltado elige primero y puede tapar un icono normal, pero no otro resaltado; ya no se fuerza
  su etiqueta.
- **Un solo aviso para el camino** («Camino de N saltos resaltado»), con «Ver los saltos»: la lista de sus entidades
  como texto, que también sirve con teclado y lector de pantalla.

## [F3a] — terminada (19/12/2026): analizar el grafo

Diseño en `docs/F3-DISEÑO.md`, plan interno de F3a, requisitos F3a-01..07 (REQUIREMENTS §5b) y contrato público en
`docs/F3a-CONTRATO.md`. Todo en el cliente (`apps/web/src/features/analysis`): el servidor no cambia.

- **Seleccionar por relación:** padres, hijos, vecinos, vecinos hasta N saltos (1 a 10), todas las del mismo tipo e invertir.
- **Camino más corto** entre las 2 seleccionadas, con o sin dirección, resaltado en `--warn` (BFS; 50.000 entidades < 200 ms).
- **Ocultar, aislar y mostrar todo** (`H`, `I`, `Mayús+H`) y **encuadrar la selección**: estado de la vista, sin operaciones.
- **Búsqueda en el grafo** (`Ctrl+F`): sin mayúsculas ni acentos, cuenta y salta de una coincidencia a otra.
- **Filtros** (`Ctrl+Mayús+F`): tipo, propiedad (=, ≠, contiene, regex acotada a 200 caracteres, >, <, entre), marcador,
  peso, transform de origen y fecha de procedencia, con Y/O; resaltar, seleccionar o aislar.
- **Distribuir:** orgánico (ForceAtlas2 con parar y reanudar), jerárquico y ortogonal (ELK, cuatro direcciones), circular y
  en bloques por tipo, sobre lo visible o la selección; respeta las fijadas y se deshace de una vez (`move` en un solo
  `submit`). Cálculo en un Web Worker; ELK (~1,5 MB) se descarga solo al usarlo.
- **Arreglos encontrados al probar en la app real:** el jerárquico salía al revés (ELK cuenta la y hacia abajo y sigma
  hacia arriba); elkjs se instalaba como `onmessage` del worker y lo dejaba mudo tras el primer layout por capas; Ctrl y
  dos clics rápidos en nodos distintos sustituían la selección (afectaba a todo el lienzo, no solo a F3a); Intro justo
  después de escribir en la búsqueda saltaba a los resultados de la búsqueda anterior.
- **Pruebas:** 542 passed unitarias y de componentes en web (entre ellas 155 passed adversariales de un agente aparte, Sonnet,
  escritas sin ver el código; 4 fallaron y se corrigieron en el código: «entre» con límites al revés, condición o layout
  de tipo desconocido devolvían `undefined`, una coordenada NaN contaminaba las demás), 4 de tiempo que corren aparte
  (`npm run test:perf`, también en CI y en `check_full.sh`) y 2 E2E (`e2e/analysis.spec.ts`). Capturas en
  `docs/capturas/F3a/` (`e2e/capturas-f3a.mjs`).
- **Cierre:** `check_full.sh` en verde: 1.163 de API, 542 de web más 4 de tiempo, 1.618 adversariales de API y 17 E2E.
- **Revisión de frontend:** agente aparte (Sonnet) con las skills `ui-ux-pro-max` e `impeccable` contra DESIGN_SYSTEM.
  Sin P0; los 8 P1 corregidos salvo uno decidido: menú dentro de la ventana, opciones no disponibles enfocables y con el
  motivo, grupos en minúsculas normales con `role="group"`, foco devuelto al cerrar la búsqueda, región viva solo para lo
  pasajero y `role="alert"` en errores, avisos agrupados (máximo tres) y sin solaparse con el aviso de la derecha, sin
  aspa nativa en la búsqueda. El P1 «el resaltado no se ve en la coincidencia actual» se mantiene a propósito: la actual
  se muestra seleccionada (azul) y el resto en `--warn`, como «buscar siguiente» (DESIGN_SYSTEM §15). De los P2 se
  aplicaron dirección primero con marca, textos más claros, flechas que abren el menú, foco visible explícito, contador
  «N coincidencias» y foco al campo con error; quedan `fieldset` en el diálogo de filtros y búsqueda por letra en el menú.

## Rendimiento: abrir el grafo de 50.000 entidades (18/12/2026)

Decisiones en el ADR 0006; contrato F1 0.4 (`GET /state?format=columns` y el efecto `entity_move`, F1.md §9).

- **Apertura más rápida.** `GET /state` se pide nada más entrar (sin esperar al caso ni al catálogo) y en formato de
  filas (30 MiB en vez de 53 MiB sin comprimir). Sigma prepara WebGL y los iconos mientras llega el estado y procesa
  el grafo una sola vez (antes, dos, más un `setStyles` del tema y un refresco al cargar los iconos).
- **Mover sin inflar el registro.** Mover emite `entity_move` (id, x, y y la posición de antes) en vez de la entidad
  entera, y deshacer un movimiento es una sola operación `move`. Las operaciones antiguas se reproducen igual.
- **Banco** `apps/web/e2e/bench-50k.mjs` (apertura y movimiento) y marcas `performance.mark('rastro:…')` por fase.
- **Pruebas:** 58 adversariales nuevas (`tests_adversarial/test_graph_state_move.py`, sin fallos de la implementación)
  y la revisión de frontend arregló un salto del nodo arrastrado al llegar la confirmación de un movimiento anterior,
  un contexto WebGL que podía quedar vivo si fallaba el montaje y el aviso de carga sin `role="status"`.

Medición A/B, mediana de 5 aperturas, misma máquina y misma carga:

| Medida | Antes | Después |
|---|---|---|
| Hasta el primer dibujo completo | 5,18 s | 2,71 s |
| Hilo principal libre | 6,40 s | 2,66 s |
| `GET /state` (servidor + descarga) | 1,09 + 0,38 s | 0,68 + 0,31 s |
| Mover 50.000 entidades | 8,2 s, respuesta 44,9 MiB | 3,7 s, respuesta 8,1 MiB |
| `effects` de ese movimiento en `graph_ops` | 48,4 MiB (5,5 MiB en disco) | 8,7 MiB (3,4 MiB en disco) |

## [F2] — terminada (18/12/2026): transforms

Plan interno de F2; decisiones en los ADR 0004 (el worker aplica los resultados) y 0005 (normalizadores
en el núcleo).

### B5 Cierre: pruebas adversariales (18/12/2026)

Tres agentes separados, sin ver la implementación, escribieron pruebas a partir de REQUIREMENTS y los contratos:

- **API, caja negra** (Sonnet): 415 pruebas en `apps/api/tests_adversarial/test_transforms_*.py`. Fallaban 10. Corregido:
  un NUL en el id de fuente al borrar una clave daba 500 (ahora 422); altas concurrentes de la misma clave daban 500 (se
  serializan con un bloqueo consultivo); lista de entidades vacía devuelve `invalid_entity_count`; el WebSocket cierra
  con 4401/4403/4404 tras aceptar (antes el navegador solo veía un HTTP 403) y exige `Origin`; borrar un caso con un
  transform en curso podía interbloquearse (se bloquea primero el grafo, como el worker). Dos pruebas se relajaron con
  su motivo: con un cuerpo mal formado la validación va antes que el permiso (422), igual que en el grafo de F1, sin
  revelar nada.
- **SSRF y secretos** (Opus): 216 pruebas nuevas en `apps/api/tests/test_adversarial_ssrf_{egress,secrets,crypto}.py`.
  La protección anti-SSRF aguantó todo. Corregido: el logger de httpx escribía la URL con la clave en INFO (ahora
  WARNING); la clave codificada para URL (`+`, `/`, `=`) se escapaba en procedencia, logs y errores (se tachan también
  sus formas codificadas); `encrypt`/`decrypt` exigen una clave de 32 bytes.
- **Cliente web** (Sonnet): 40 pruebas en `features/transforms/adversarial.test.ts`. Corregido: snapshot tardío o
  roto, JSON que no es objeto, niveles de log desconocidos, jobs `__proto__`, respuesta de otro grafo y la carrera al
  cambiar de grafo mientras responde la API.

Verificación con capturas (`docs/capturas/F2/`, script `apps/web/e2e/capturas-f2.mjs`) y 15/15 E2E. Arreglado lo que
mostraron: un resultado podía caer encima de una entidad existente (el anillo de resultados ahora salta los huecos a
menos de 110 px de otra entidad y sigue en el anillo siguiente); la propiedad `name` se muestra como «Nombre».

**Auditoría de seguridad aplazada** por decisión del usuario (18/12/2026). La norma pide hacerla al cerrar la fase,
porque F2 toca peticiones salientes, claves y datos personales. Riesgo aceptado: lo cubierto hasta ahora son las
pruebas adversariales (SSRF, secretos, permisos, WebSocket), sin revisión independiente del código. Queda pendiente
sobre `2651e4f..HEAD`, antes de cualquier despliegue.

**Tras el cierre** (19/12/2026):
- Procedencia visible sin desplazar: va justo debajo del valor (entidad) o de los extremos (enlace). La más reciente
  se ve y las anteriores quedan plegadas. Revisión independiente (Sonnet, leyendo el código contra DESIGN_SYSTEM; no
  llegó a invocar las skills `ui-ux-pro-max` ni `impeccable`): 5 hallazgos, todos corregidos (docs, foco con
  desplazamiento, chevron del desplegable, sangrado y textos).
- CI, opción 2 aprobada por el usuario: `ci.yml` ligera en cada push; `full.yml` con las adversariales (API, worker arq
  y DoH local de respuestas fijas, sin Internet) cada noche y a mano; `scripts/check_full.sh` en local, obligatorio
  antes de cerrar fase (unitarias 1155, web 309, adversariales 1560 y E2E 15, todo en verde).

### B4 Interfaz (18/12/2026)

- Menú contextual de transforms: clic derecho en una entidad, `Mayús+F10` o tecla de menú. Muestra los transforms aplicables
  (también por herencia, con la marca «heredado»), agrupados por set con «Ejecutar los N», buscador, límite
  12/50/256/1.000/10.000, clave de API, datos personales y cuota restante. Los rechazos de la API se explican en el menú.
- Aviso de la fuente: se acepta una vez por usuario, transform y versión del texto, y queda en la auditoría.
- Panel «Salida de transforms» (botón de la barra o `O`): estado, progreso, resultados, «de caché», errores, log y cancelar.
  Un WebSocket por ejecución; los resultados llegan como operaciones del servidor (`engine.refresh()`) y las entidades
  nuevas se resaltan 600 ms (sin resalte con movimiento reducido).
- Administración (`/admin/transforms`, solo admin): activar o desactivar paquetes y transforms, ajustes, TTL de caché y
  timeout; claves de API de la organización con cuotas. «Mis claves de API» en la cuenta. Rutas `/api/admin/transforms`,
  `/api/admin/packages/{id}`, `/api/admin/transforms/{id}`, `/api/admin/api-keys` y `/api/me/api-keys`, todas auditadas
  sin valores secretos. La parte de administración la implementó un subagente (Sonnet).
- E2E `e2e/transforms.spec.ts`: cadena Domain → IPv4 → AS desde el menú, con procedencia en el detalle.
- Revisión de frontend por un agente separado (Sonnet, criterios de `ui-ux-pro-max` e `impeccable` aplicados a mano contra
  DESIGN_SYSTEM): 31 hallazgos, 0 P0 y 8 P1. Corregidos: foco visible y tabindex itinerante en el menú, `aria-disabled` en
  vez de `disabled`, Escape y Tab cierran, objetivos de 44 px, error de carga con «Reintentar», cuota agotada marcada,
  botón «Transforms de la selección» en la barra (vía táctil), panel sin desbordar a 375 px, anuncios `aria-live` acotados,
  cancelar con nombre, icono propio por nivel de log; en administración, interruptor real con estado visible, bloqueo
  por fila, validación de cuotas, etiquetas de ajustes legibles y «Set» como término único. Sin cambiar: el estado
  `aria-pressed` de los botones de la barra sigue el patrón existente de «Lista» (`bg-panel-2`).
- Corregido: lo que salía de la caché perdía el SHA-256 y la URL de la procedencia. La caché guarda ahora la huella
  de cada respuesta (nunca el cuerpo), con formato `{"results", "raws"}`; el formato anterior se sigue leyendo.

### B1 Núcleo (18/12/2026)

- SDK: decorador `@transform` que valida la especificación al importar (id `paquete.fuente.accion`, entrada, salidas,
  versión semver, settings tipados, rate limit, timeout y TTL de caché), `OutEntity`, `TransformContext` y
  `FakeContext` para las pruebas de los paquetes. El manifiesto declara sus módulos (`transforms:`) y
  `rastro-sdk verify` los importa y comprueba sus tipos.
- Cliente HTTP común `SafeClient` (F2-11): fija la conexión a la IP comprobada (sin DNS rebinding), revisa cada
  redirección, bloquea rangos privados y sus formas incrustadas (IPv4 mapeada, NAT64, 6to4), ignora los proxies del
  entorno, limita el tamaño de la respuesta y nunca pone cabeceras en los errores. Lo implementó un agente (modelo
  opus) con TDD; otro agente (modelo sonnet), sin ver el código, escribió 240 pruebas adversariales. Pasan todas.
- Claves de API cifradas (F2-08) con rotación de la clave maestra; `scripts/credenciales.py set|list|delete|rotate-master`
  pide los secretos con entrada oculta.
- Caché de salidas en PostgreSQL (F2-06) y cuotas diarias y mensuales en Redis (F2-07).
- Registro de transforms y activación por paquete y por transform (base de F2-14).
- Migración 0005: `packages`, `transform_settings`, `api_keys`, `transform_runs`, `transform_jobs`,
  `transform_cache`, `evidence` y `cases.keep_evidence`.

### B3 Transforms 1–6 (18/12/2026)

- 14 transforms en el paquete `core` (F2-12): DNS por DNS sobre HTTPS (A, AAAA, MX, NS, TXT, CNAME, SOA y PTR, con
  resolvedor configurable), RDAP de dominio y de IP con el bootstrap de IANA (`personal_data` y disclaimer con los
  términos de los registros), subdominios por crt.sh, puertos, CVE y nombres de Shodan InternetDB, y AS y prefijos de
  RIPEstat (`sourceapp=rastro`, aviso si la llamada está obsoleta).
- Pruebas con respuestas grabadas (respx, sin red) de cada fuente y de la cadena Domain → IPv4 → AS de punta a punta
  (API, worker, grafo y procedencia).
- El disclaimer de un transform se acepta una vez por usuario y versión del texto (PROMPT §6.1), con auditoría
  `transform.disclaimer_accepted` (migración 0006).
- `docs/fuentes.md`: términos de ARIN, de la base de datos de RIPE y estado de crt.sh.

### B2 Ejecución, cola y WebSocket (18/12/2026)

- `POST /api/graphs/{id}/runs`, `GET /api/runs/{id}`, `POST /api/runs/{id}/cancel` y `GET /api/transforms?type=…`
  (aplicables por herencia de tipos). Comprueba permisos, aplicabilidad, settings, límite, disclaimer, base jurídica
  de los transforms con datos personales (F2-10, rechazo auditado), clave de API y cuota del usuario. Audita
  `transform.run` con versión, límite y entidades de entrada (F2-15).
- Worker `run_transform`: caché, clave y su cuota, timeout, cancelación cooperativa, recorte al límite, aplicación con
  procedencia (ADR 0004) e idempotencia por job. Un error termina solo ese job y nunca incluye la clave de API.
- Las operaciones del grafo admiten procedencia interna (`_provenance`), solo desde el worker: los enlaces que crea un
  transform no son manuales y, si se repiten, suman su procedencia.
- WebSocket `/api/ws/runs/{id}` que retransmite los eventos de la ejecución, con sesión y comprobación de `Origin`.
- Red `egress` solo para el worker y `RASTRO_EGRESS_ALLOW` para los rangos privados que permita el admin.

## [F1] — 18/12/2026: grafo y edición

### Verificación con capturas (18/12/2026)

- Capturas de la prueba manual de F1 en `docs/capturas/F1/`, generadas con `apps/web/e2e/capturas-f1.mjs`.
- Corregido: el pegado colocaba su rejilla encima de entidades que ya estaban (en el centro del lienzo),
  tapando su icono y su etiqueta. Ahora la rejilla se desplaza en bloque hasta quedar libre (`avoidOverlap`).
- Corregido: borrar un caso con 50.000 entidades y 100.000 enlaces tardaba unos 150 s, porque cuatro claves
  foráneas no tenían índice (`links.source_id`, `entity_history.graph_id`, `case_members.user_id`,
  `cases.created_by`). Migración 0004; ahora tarda unos 2 s. Una prueba comprueba que toda clave foránea tiene
  índice, y la CI ejecuta `alembic check`.
- Corregido: con el zoom cercano, el grafo de 50.000 entidades no mostraba ninguna etiqueta. La rejilla de etiquetas
  de sigma 4.1.2 solo tiene celdas dentro del lienzo a zoom 1 y, con `autoRescale: false`, los nodos alejados del centro
  se quedaban sin etiqueta. Se sustituye por `UnboundedLabelGrid` (`labelGrid.ts`), también cuando sigma la recrea.
- Corregido: dos entidades pegadas a 120–170 px compartían celda de etiqueta y una se quedaba sin ella. La celda pasa de
  190 a 120 px, la separación mínima del pegado.
- Revisión de interfaz de estos arreglos por un agente separado (modelo sonnet, con el encargo de usar las skills
  ui-ux-pro-max e impeccable contra DESIGN_SYSTEM.md): 3 hallazgos medios y 5 bajos, corregidos:
  - el pegado que se apartaba podía quedar fuera de la vista: ahora busca el hueco más cercano en anillos alrededor
    del centro (o debajo de todo el grafo, siempre libre) y la cámara lo encuadra (`paste/placement.ts`, `focusRequest`);
  - la celda de 120 px evitaba perder etiquetas pero no que se pisaran: se descartan las que solaparían en pantalla;
  - coste por fotograma con 50.000 nodos: claves de celda numéricas y celdas con su fila y columna;
  - posiciones no finitas ignoradas y DESIGN_SYSTEM.md al día.
- Medido: abrir el grafo de 50.000 entidades en el navegador tarda unos 8 s (`GET /state` 2,6 s, de ellos 1,9 s en el
  servidor; el resto es montar el grafo en el cliente). F1 no tenía objetivo para esto; queda como deuda de F3.

### Seguridad (auditoría de F1)

Auditoría de seguridad de los cambios de F1 (7 commits desde `9b75ce2`, 242 ficheros) el 18/12/2026, sobre `0a41ce0`, con esfuerzo medio: **0 hallazgos**, estado verificado. Antes, las pruebas adversariales ya habían encontrado y corregido 7 fallos (ver «pruebas adversariales de la API del grafo»), entre ellos la autoría falseable con `restore` y los 500 con JSON muy anidado.


### F1 — Bloque B1: catálogo de tipos de entidad

- **Paquete `plugins/core`** (`package.yaml`, `entities/*.yaml`, `icons/`, `tests/`): 48 tipos en 8 categorías (infraestructura 16, seguridad 10, personal 7, organización 3, ubicación 3, social 2, finanzas 4, dispositivos 3), con herencia (`Unknown` → `DNSName` → `Domain`, `Website`, `MXRecord`, `NSRecord`; `Hash` → `MD5Hash`, `SHA1Hash`, `SHA256Hash`; `File` → `Document`, `Image`; y otros), 15 tipos detectables con `regex_detect` y `detect_priority`, y 46 iconos Lucide (ISC).
- **`packages/schema`:** `entity-type.schema.json` y `package.schema.json` (JSON Schema 2020-12) y `gen_ts.py`, que genera `apps/web/src/lib/catalog.generated.ts` (`EntityTypeId`, `EntityType`); `--check` falla si no está al día.
- **`rastro-sdk`:** cargador y validador de catálogo (`load_catalog`), resolución de `ancestors`, detección por prioridad y CLI `rastro-sdk verify <paquete> [--with <paquete>]`. Dependencias nuevas: `jsonschema` y `pyyaml`.
- **API:** servicio `rastro_api.core.catalog` (carga `RASTRO_PLUGINS_DIR` al arrancar, `is_ancestor`, `applicable_types`, `transform_applies`) y rutas `GET /api/catalog/entity-types` (con `ETag`) y `GET /api/catalog/icons/{type_id}.svg`. `Dockerfile.python` copia `plugins/` y `packages/schema/` a la imagen.
- **CI:** `rastro-sdk verify plugins/core`, `gen_ts.py --check` y los tests de `packages` y `plugins`.
- Desviación: `Domain` es hijo de `DNSName` (y no al revés); ver SYSTEM_DESIGN, «Catálogo de tipos».

### F1 — Bloque B2: núcleo del grafo en el servidor

- **Migración 0002:** `graph_ops` (append-only, con trigger), `entities`, `entity_history`, `links` y `provenance`, con cascada al borrar el grafo o el caso.
- **Normalizadores** de dominio, IP, email, teléfono E.164, URL y hash, con `idna` y `phonenumbers`.
- **Fusión como función pura** (`core/graph/merge.py`), escrita con TDD: subtipos, `Unknown`, conflicto de propiedades `strict`, `loose` con historial, notas con autor, enlaces reasignados y deduplicados sumando `count`.
- **Motor de operaciones:** bloqueo del grafo, 409 con las operaciones pendientes, idempotencia por `op_id`, todo o nada (422) y `effects` con `before` e `id_map`. Rutas `GET /state`, `GET /ops?since=` y `POST /ops`, con un límite de 5 MiB solo en esta ruta, también en caddy.
- Reproducir los `effects` del registro reconstruye las tablas idénticas (F1-09). Dos clientes convergen tras un 409 (F1-10).
- Rendimiento: 5.000 altas con la mitad fusionándose en 0,69 s; `GET /state` con 50.000 entidades y 100.000 enlaces en 1,75 s.

### F1 — Bloque B3: lienzo del grafo

- Página del grafo con paleta por categorías, lienzo sigma 4.1.2 con iconos y barra de deshacer, rehacer y zoom.
- Sincronización sin React: cola de operaciones, rebase tras un 409, reintentos con el mismo `op_id`, y altas provisionales atenuadas que pasan a definitivas con `id_map`, conservando la selección.
- Deshacer y rehacer ilimitados con operaciones inversas, con test de propiedades (fast-check). `move` con debounce de 500 ms.
- Edición del valor (doble clic, Intro o F2), borrado, enlaces (Mayús y arrastrar), pin, y multiselección con rectángulo, lazo y Ctrl+clic.

### F1: revisión de interfaz y E2E

- Revisión independiente del grafo contra la API real: 20.000 entidades y 30.000 enlaces a 56–60 fps, sin errores de consola, y contraste AA en los dos temas. Corregidos sus 16 hallazgos, entre ellos:
  - **Gestos rotos.** Rectángulo, lazo y Mayús+arrastrar para enlazar no se dibujaban ni funcionaban: sigma detiene `pointermove`, así que ahora se escucha en fase de captura.
  - **Lienzo en blanco** al abrir la lista o redimensionar.
  - **Primera entidad fuera de pantalla** en un grafo vacío.
  - Teclado: tabindex itinerante en la paleta, «Saltar al lienzo», flechas entre vecinos, Intro abre el detalle y `[` `]` recorren los enlaces. Los atajos de una tecla solo actúan en el lienzo y se pueden desactivar (WCAG 2.1.4).
  - Móvil: «Modo selección», barra en una fila, cierre en las hojas y objetivos de 44 px. Etiquetas sin solapes, plurales y textos en inglés.
- **E2E con Playwright** (`apps/web/e2e`, `npm run e2e`, contra la pila en marcha): 13 escenarios, entre ellos pegar 1.000 líneas en menos de 3 s (medido: 0,4–0,9 s), persistencia tras recargar, fusión y gestos con ratón real.

### F1: pruebas adversariales de la API del grafo

- 751 casos de caja negra (permisos, fusión, límites, aislamiento, concurrencia y autoría). Corregido lo que encontraron:
  - **JSON muy anidado daba 500** (`RecursionError`). Ahora 422 `json_too_deep` en toda la API (más de 32 niveles) y en valores de propiedades (más de 8).
  - **`GET /ops?since=2**70` daba 500.** `since` y `base_version` acotados a 2⁶³−1.
  - **Autoría falseable con `restore`.** Solo se restauran estados registrados en el grafo (migración 0003, índice GIN) y autor, fechas, `count` y procedencia salen del registro. Un id que nunca existió da 422 `not_restorable`.
  - Validación estricta de tipos (sin `"5"` ni `"yes"`), color `#` con 3, 4, 6 u 8 dígitos y `fullmatch` en lugar de `$` (nombres de propiedad y `validation` del catálogo).
  - Más de 5.000 operaciones: el contrato pasa a 422 `too_long` (v0.3).
- 4 pruebas adversariales ajustadas al contrato v0.3, cada una con su «Ajuste explicado».

### F1 — Bloque B4: paneles del grafo

- Pegar texto (Ctrl+V o botón): detecta el tipo con `regex_detect` por `detect_priority`, coloca las entidades en rejilla y un deshacer quita el pegado entero. 1.000 valores mezclados en 11 ms en el cliente. Lo que no casa con ningún tipo se guarda como `rastro.Phrase`.
- Panel de detalle de entidad, enlace y selección múltiple: propiedades validadas con el catálogo, nota en markdown sin HTML crudo, bookmark, peso, overlays y procedencia.
- Selección de enlaces en el lienzo, flechas de dirección y aro de bookmark. Las entidades fijadas no se arrastran.
- Lista virtualizada (50.000 filas), ordenable y filtrable por columna.
- Un único registro de atajos y ayuda con `?`.

### Seguridad (auditoría de F0)

Auditoría de seguridad del 17/12/2026 sobre el commit `2ab32cf`: 14 hallazgos (6 medios y 8 bajos), todos corregidos con su prueba en `apps/api/tests/test_security_*.py` y, en la web, con Vitest.

- **F1 (medio). Cualquiera podía bloquear el login de cualquier cuenta, admin incluido**, con 10 fallos cada 5 min; además, comprobar y contar no era atómico. Ahora el límite es por par (usuario, IP) y por IP (las IPv6 por su /64). El intento se cuenta con un INCR atómico antes de la BD y del hash, y un login correcto pone el par a cero.
- **F2 (medio). Con una sesión robada se podía activar un MFA propio** y dejar fuera al dueño. `POST /api/auth/mfa/setup` pide `{password}` (401 `invalid_credentials` si no es correcta). Nuevo comando `python -m rastro_api.cli reset-mfa <usuario>`, que borra el MFA, cierra las sesiones y audita con actor `cli`. Las sesiones tienen una vida absoluta de 7 días (`RASTRO_SESSION_MAX_AGE`), además de la deslizante.
- **F3 (medio). La contraseña actual se podía adivinar sin límite** en `POST /api/auth/password`. Los fallos de `current_password` y de `password` en `mfa/setup` se auditan (`auth.reauth_failed`) y comparten un límite por usuario: 5 en 5 min. El 5.º cierra la sesión y después la respuesta es 429.
- **F4 (medio). Cambiar la contraseña, activar el MFA o desactivar al usuario podía dejar viva una sesión robada**, porque el índice de sesiones caducaba. Ahora hay una marca `valid_after` por usuario en Redis, sin caducidad, y `lookup()` rechaza las sesiones anteriores. La sesión que se conserva al cambiar la contraseña se renueva. El borrado por índice queda como limpieza.
- **F5 (medio). Argon2id bloqueaba el event loop.** El hash y la verificación se ejecutan en hilos (`anyio.to_thread.run_sync`) con un `CapacityLimiter` de 4.
- **F6 (medio). Casos sin límite y `GET /api/cases` sin paginar** (podía agotar la memoria de la API). `limit` (100 por defecto, 500 como máximo) y `offset`, y 1.000 casos por usuario como mucho (409 `quota_exceeded`, con la fila del usuario bloqueada).
- **F7 (bajo). `mfa_required` confirmaba la contraseña sin dejar rastro.** Se audita `auth.login_mfa_required` con la IP. La respuesta no cambia.
- **F8 (bajo). El nombre de usuario de un login fallido se guardaba tal cual** (a menudo, una contraseña tecleada en el campo equivocado). Si el usuario no existe, el actor es `unknown`.
- **F9 (bajo). Sesiones sin límite por usuario** que podían llenar Redis. Como mucho 20: al crear una se podan las que ya no existen y se cierran las más antiguas. Redis arranca con `--maxmemory 200mb --maxmemory-policy noeviction`.
- **F10 (bajo). El TOTP se podía adivinar a lo largo de semanas.** Contador propio por usuario: 5 fallos bloquean el paso TOTP 15 min (429) y se audita `auth.mfa_failed`.
- **F11 (bajo). Tras un 401, la web conservaba en caché los datos del usuario anterior.** El manejador del 401 vacía la caché (mutaciones y todas las consultas salvo la de sesión, que pasa a `null`) y el login la vacía antes de guardar el usuario nuevo.
- **F12 (bajo). Todos los clientes IPv6 compartían el contador de login** (llegaban con la IP de la pasarela de Docker). Caddy publica sus puertos solo en IPv4.
- **F13 (bajo). Redis sin contraseña** permitía falsificar sesiones y, con los jobs en pickle, ejecutar código en el worker. Redis lleva `--requirepass ${REDIS_PASSWORD}` y la contraseña va en `REDIS_URL`. Postgres y Redis están en una red `internal: true` a la que solo se unen api y worker; caddy y web van en otra. El worker de arq serializa los jobs en JSON.
- **F14 (bajo). Grafos por caso sin límite y `GET .../graphs` sin paginar.** Como mucho 100 por caso (409 `quota_exceeded`, con el caso bloqueado `FOR UPDATE`) y la misma paginación que los casos.

Otros cambios que traen estas correcciones:
- La web pide la contraseña («Confirma tu contraseña») para empezar a activar el MFA, con el error en el propio campo y el foco en el código al continuar. Un 401 `invalid_credentials` ya no cierra la sesión en la interfaz, y en Mi cuenta ese error habla solo de la contraseña actual. Nuevo texto genérico para `quota_exceeded`. Revisado por un agente separado contra `DESIGN_SYSTEM.md`.
- Limitación conocida: la lista de casos de la web pide los 100 primeros y aún no tiene «cargar más». Un usuario con más de 100 casos visibles no ve los más antiguos en la lista hasta que se añada la paginación en la interfaz.
- Pruebas adversariales adaptadas al nuevo comportamiento, cada una con su «Ajuste explicado»: el bloqueo por usuario se comprueba desde una IP fija, `mfa/setup` lleva contraseña y la auditoría de un usuario inexistente usa `unknown`. Nueva prueba: `mfa/setup` sin contraseña no da secreto.
- `.env.example` y la CI incluyen `REDIS_PASSWORD`. La CI usa Redis sin contraseña, que es lo esperado.

## [Sin publicar] — F1

### Añadido
- Spike de render (F1-01) en `spikes/render-f1/`: sigma 4.1.2 da 60 fps con 50.000 nodos, 100.000 enlaces e iconos en la Iris Xe de referencia. Decisión y cifras en el ADR 0003.

## [F0] — 17/12/2026

### Añadido
- Monorepo: `apps/api`, `apps/worker`, `apps/web`, `packages/sdk-python`, `packages/schema`, `plugins/core`, `plugins/examples`, `mcp`, `scripts` y `docs`. El workspace de Python se gestiona con uv y el frontend con npm.
- Docker Compose con 6 servicios (caddy, web, api, worker, postgres y redis) y healthchecks. Caddy pone TLS interno, HSTS, CSP y cabeceras de seguridad, y no expone `/metrics`.
- API (FastAPI):
  - Usuarios locales con Argon2id y MFA TOTP de un solo uso, con el secreto cifrado con AES-256-GCM.
  - Sesiones en Redis con rotación al hacer login y al activar el MFA, e invalidación al cerrar sesión, cambiar la contraseña, cambiar el rol o desactivar el usuario.
  - Límite de intentos de login por usuario y por IP, y protección CSRF por cabecera.
  - RBAC global (admin, analyst, viewer, auditor) y por caso (owner, editor, viewer). Un caso ajeno da 404.
  - Casos con finalidad, base jurídica (la ponderación es obligatoria con interés legítimo) y retención; grafos vacíos.
  - Registro de auditoría append-only: un trigger en PostgreSQL rechaza UPDATE, DELETE y TRUNCATE.
  - Logs JSON, métricas Prometheus y `/api/health`. Admin inicial por variables de entorno o CLI.
- Worker arq con un job de prueba.
- Web (React 19, Vite, Tailwind, TanStack Query, i18next): login con MFA, casos, grafos, miembros, usuarios, auditoría y mi cuenta. Tema oscuro y claro, español e inglés.
- CI en GitHub Actions: ruff, mypy, import-linter, migraciones arriba y abajo, pytest, pruebas adversariales contra la API en marcha, ESLint, typecheck, Vitest, build, tamaño de ficheros y gitleaks.
- Contrato de la API en `docs/api/F0.md`. ADR 0001 (plugins) y ADR 0002 (fusión solo en el servidor).

### Corregido (revisión de interfaz por un agente separado)
- Crear un caso sin descripción daba 422: el cliente enviaba `null`.
- Inter y JetBrains Mono no se cargaban (nombre de familia equivocado).
- Token `--line-strong` para los bordes de los controles, con contraste de 3:1 o más (antes era 1.3:1).
- Errores del servidor traducidos, foco en el primer campo con error, título por pantalla y foco en el contenido al navegar.
- Móvil: navegación en dos filas, áreas táctiles de 44 px, y tablas de casos y auditoría como tarjetas.
- Estado del caso con color, miembros añadidos por nombre de usuario y diálogos con el fondo inerte.

### Seguridad (hallazgos de las pruebas adversariales, ya corregidos)
- `before_id` mayor que bigint en `/api/audit` daba 500; ahora da 422.
- Los 422 ya no devuelven el valor enviado (podía incluir una contraseña).
- El carácter nulo en textos se rechaza con 422 en vez de llegar a PostgreSQL.
- `mfa/setup` ya no puede sustituir un MFA activo.
- `X-Forwarded-For` solo se tiene en cuenta detrás del proxy (`RASTRO_TRUST_PROXY`), y se toma el último salto.
