# Arquitectura de Rastro

Versión 0.1 · 17/12/2026 · Alcance: MVP (F0–F2). Flujos y datos en [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md). Decisión de plugins en [adr/0001-arquitectura-de-plugins.md](adr/0001-arquitectura-de-plugins.md).

## 1. Principio: núcleo pequeño y todo lo demás como plugins

El **núcleo** solo:
1. carga paquetes y valida su manifiesto y su contrato;
2. define los contratos (tipo de entidad, transform y, más adelante, machine, importador, exportador y adaptador remoto);
3. ofrece servicios comunes: autenticación y RBAC, registro de operaciones, fusión, auditoría, cliente HTTP seguro, secretos, caché, cuotas, cola y eventos.

**Toda funcionalidad de dominio va en un paquete**: los tipos de entidad, los transforms de `core` y, en fases posteriores, las machines, los importadores y exportadores, el adaptador TRX y las fuentes con licencia. Una funcionalidad nueva es un paquete nuevo, no un cambio en el núcleo.

## 2. Contrato de paquete

```
plugins/<paquete>/
  package.yaml          # manifiesto
  entities/*.yaml       # tipos de entidad (opcional)
  icons/*.svg           # iconos propios (opcional)
  transforms/*.py       # transforms con @transform (opcional)
  formats/*.py          # importadores y exportadores con @importer / @exporter (opcional, ADR 0010)
  reports/*.py          # generadores de informe con @report_writer (opcional, ADR 0012)
  machines/*.yaml       # machines declarativas, una por fichero (opcional, F5, ADR 0013)
  datasets/*.py         # analizadores de conjuntos de datos, funciones puras (opcional, F6b-1, ADR 0015)
  tests/                # obligatorio: tests propios + cassettes respx
```

`package.yaml` (validado por `packages/schema/package.schema.json`):

```yaml
id: core
version: 1.0.0                 # semver
contract: 1                    # versión del contrato del núcleo que implementa
name: Transforms integrados
author: Rastro
license: MIT
depends: []                    # [{id, version: "^1.0"}]
sources:                       # una por fuente de datos externa
  - id: crtsh
    auth: none                 # none | api_key | account
    signup_url: null
    docs_url: https://crt.sh/
    license: "…"
    quota: "…"
    test_call: core.ct.domain_to_subdomains
disclaimer: null               # texto que el admin acepta al instalar
enabled_by_default: true       # false en las fuentes con licencia restringida
```

**Verificador de contrato común** (`rastro-sdk verify <ruta>`, que se ejecuta en CI para cada paquete):
- el manifiesto es válido y `contract` es compatible con el núcleo;
- cada tipo de entidad pasa el JSON Schema y su `base` existe;
- cada transform tiene `id` con el prefijo del paquete, `version`, `input` y `outputs` que existen en el catálogo, y no captura secretos en `parameters`;
- cada fuente declara `auth`, `docs_url`, `license` y `test_call`;
- un setting de un transform puede llevar `admin_only` (SDK): solo lo fija un admin y una ejecución que lo traiga da 403 `admin_only_setting` (`core.dns.resolver` lo es);
- cada formato tiene id con el prefijo del paquete y extensiones, y lo declarado en `formats:` existe. Los formatos leen
  ficheros solo con `rastro_sdk.safe_io` (ZIP, XML con defusedxml, CSV y XLSX con topes; `parse_xml` rechaza con `xml_too_big` por encima de `MAX_XML_ELEMENTS`, 1.000.000; `neutralize` y su inverso `un_neutralize` para el CSV; `check_cap` para que un plugin de formato aplique `MAX_PARSED_ENTITIES`/`MAX_PARSED_LINKS` mientras construye);
- cada informe tiene id con el prefijo del paquete, extensión y tipo MIME, y lo declarado en `reports:` existe. Un
  generador recibe un `ReportData` congelado (caso, grafo, autor, fecha, imagen PNG ya limpia, clasificación, idioma
  y alcance) y devuelve los bytes del documento; no abre red ni disco (`rastro_sdk.reports`, ADR 0012);
- cada machine (`machines/*.yaml`, F5) cumple `packages/schema/machine.schema.json` y el validador semántico del SDK
  (`rastro_sdk.machines`): id `<paquete>.<nombre>`, tipos de entrada del catálogo, transforms del paquete o de los de
  `--with`, `limit` y `settings` válidos (nunca `admin_only`), expresiones que analiza el evaluador restringido, cron
  del subconjunto admitido y los topes de pasos, ramas y esperas;
- existe al menos un test por transform y todos pasan sin red (respx en modo estricto);
- ningún fichero pasa de 550 líneas.

Activar o desactivar un paquete es un cambio de estado en BD (`packages.enabled`) que el worker recarga sin tocar el código de otros paquetes.

**Fuentes con clave (F6b-2, ADR 0016).** Decisión de Claude; revisable.

- Una fuente con `auth: api_key` o `account` puede declarar `key_url` (dónde se consigue la clave, https) y
  `key_check` (petición barata que dice si la clave vale: `method`, `url`, `auth {in, name, prefix, username}`,
  `params`, `headers`, `form` o `json`, `ok`, `rejected`, `json_error`, `cost`). La forma la valida el JSON Schema y el
  resto el verificador (`rastro_sdk/verify_keys.py`: https, host con nombre público, sin credenciales en la URL).
- El núcleo comprueba la clave en el API (`core/secrets/key_check.py`) por `SafeClient`: solo https, sin redirecciones
  ni reintentos, 10 s y 64 KiB. `core/secrets/key_sources.py` lista las fuentes con clave de los paquetes cargados; lo
  usan el router `admin_key_check` y el asistente de la terminal (`credentials_wizard.py`, `credentials_cli asistente`).
- Un paquete con `enabled_by_default: false` y `disclaimer` solo se activa con `accept_terms` (D2).
- Paquetes nuevos: `threatintel`, `exposure`, `exposure_cn` (apagados con aviso) y `webtech`; `crypto`, `geo`,
  `registries`, `infra` y `core` ganan fuentes o claves opcionales. Tipo nuevo en `core`: `rastro.Technology`.

**Fuentes y conjuntos de datos (F6b-1, ADR 0015).** Decisión de Claude; revisable.

- Cada entrada de `sources` puede declarar además `attribution` (y `attribution_required`), `user_agent: contact`,
  `rate_limits`, `daily_quota` y `concurrency`. Un transform se enlaza con su fuente con `@transform(source_id=…)`:
  el núcleo usa la fuente para la atribución de la procedencia, el User-Agent con `RASTRO_CONTACT_EMAIL` y los
  límites compartidos.
- Un paquete de `plugins/` puede declarar `datasets` (id, fuente, modo `snapshot`/`daily`, URL, `hosts`, `refresh`,
  `max_bytes`, `max_records`, `parser`, `settings`, `enabled_by_default`). El analizador es una función pura del
  paquete (`rastro_sdk.datasets`): recibe los ficheros descargados y devuelve registros; no abre red ni escribe.
  Un transform declara los conjuntos que lee (`@transform(datasets=[…])`) y los consulta con `ctx.datasets`.
- El verificador comprueba que la fuente de cada transform existe, que los conjuntos que lee son de su paquete o de
  sus `depends`, que el analizador existe y que la atribución está si es obligatoria. Un paquete instalable desde la
  web no puede declarar `datasets` (el analizador es código).
- Desde F6b-3 (ADR 0017) un conjunto puede ser `mode: file` (`format: mmdb`, una URL, extractor
  `extract(files, settings, out)`, techo de 128 MiB) y `auth: source_key` (la clave de su fuente `api_key`, en Basic).
  Se lee con `ctx.datasets.lookup(id, ip)`; en pruebas, `FakeDatasets.load_networks`.
- Una dependencia que no se pasa con `--with` se busca en la carpeta hermana con su id: `rastro-sdk verify
  plugins/infra` encuentra `plugins/core` (los siete paquetes de F6b-1 dependen de `core`).

**Datos por tipo de entidad (F6c, ADR 0018).** Decisión de Claude; revisable.

- Un paquete de `plugins/` puede declarar `entity_details`: por tipo, los datos (`facts`) que enseña el panel de
  detalle. Cada dato tiene `id`, `label`, `label_en`, `format` (`text`, `number`, `date`, `bool`, `url`, `list`),
  `from` (transforms que lo traen) y una sola clase: `property` (la primera con valor) o `neighbors` (`types`,
  `labels`, `match`, `show`: `count`, `list` con `max` de 1 a 50, `exists` o `min_max` con `property` y, opcional,
  `property_max`).
- El verificador (`verify_details.py`) comprueba que los tipos existen, que el `id` no se repite para su tipo, que
  cada `from` es un transform del paquete o de sus `depends` y que `match` es del subconjunto seguro de
  `rastro_sdk.details_spec` (sin referencias hacia atrás, aserciones ni cuantificadores anidados). Un paquete
  instalable desde la web no puede declarar `entity_details`.
- El núcleo los junta por tipo, con los heredados, en `GET /api/catalog/entity-details`
  (`core/catalog/entity_details.py`); el núcleo no sabe qué escribe cada fuente.

**Paquetes instalables (F6 · E5).** Además de las carpetas de `plugins/`, un `admin` puede instalar desde la web un
paquete **solo declarativo**: `package.yaml`, `entities/*.yaml`, `icons/*.svg` (más `README.md` y licencias) y, en el
manifiesto, `remote_servers` (servidores `rastro` o `trx` sin token; los `trx` con su lista de transforms). No puede
declarar `transforms`, `formats` ni `reports`, ni traer ningún otro fichero. Sus tipos se llaman `<paquete>.<Tipo>`
y sus servidores `<paquete>_…`. Se guarda en la BD y se carga junto a los de `plugins/` con el mismo cargador y las
mismas validaciones. Se prepara y firma con `rastro-sdk package build|sign|pubkey` (`docs/desarrollo-transforms.md`).
Desde F5 también puede traer `machines/*.yaml`, que siguen siendo declarativas y pasan el mismo validador.

**Contrato de machine (F5, ADR 0013).** Decidido por Claude; revisable. Una
machine es un YAML sin código. El mismo contrato vale para paquetes, paquetes instalables y machines propias (BD,
`custom.<uuid>`):

```yaml
id: core.domain_footprint          # <paquete>.<nombre>; en el editor lo asigna el servidor
display_name: Huella de dominio
display_name_en: Domain footprint
description: Subdominios, IP públicas, puertos y RDAP de un dominio.
input: rastro.Domain               # un tipo o una lista; los hijos también valen
max_entities: 5000                 # ≤ 10.000
steps:
  - run: core.crtsh.domain_to_subdomains
    limit: 256                     # 12 | 50 | 256 | 1000 | 10000
  - select: {type: rastro.DNSName}  # de todo lo tocado por la ejecución
  - parallel:                      # ≤ 8 ramas, sin anidar
      - run: core.dns.domain_to_ipv4
      - run: core.dns.domain_to_mx
  - filter: {type: rastro.IPv4Address, where: "entity.ip_scope == 'public'"}
  - run: core.internetdb.ip
  - prompt_user: {text: "¿Consultar RDAP? Trae datos personales", timeout: 3600}
  - select: {type: rastro.Domain}
  - run: core.rdap.domain
triggers:                          # se activan por grafo; nunca solos
  - when: "entity.type == 'rastro.SHA256Hash'"
    run: core.virustotal.hash
schedule: null                     # o un cron propuesto, p. ej. '0 7 * * 1' (minuto fijo)
```

- **Pasos:** `run`, `parallel`, `filter`, `select`, `bookmark`, `delete_unselected`, `prompt_user` y `wait`, con la
  semántica de conjunto de trabajo de `F5-PLAN.md` §1.4.
- **Expresiones:** gramática cerrada de `F5-PLAN.md` §1.3, evaluada por `rastro_sdk.machines` (tokenizador y
  analizador propios, RE2 en `matches`, topes de longitud, tokens, profundidad y coste; las operaciones de texto
  cuestan según la longitud de sus operandos, `CHARS_PER_UNIT`). Nunca `eval`.
- **Validación:** `load_machine` (YAML seguro: sin alias, ≤ 64 KiB) → JSON Schema → `validate_machine` contra el
  catálogo y el registro de transforms. La usan `rastro-sdk verify`, la instalación de paquetes y
  `POST /api/machines/validate`.
  - El YAML seguro (`rastro_sdk/safe_yaml.py`) también rechaza claves repetidas (`duplicate_key`), claves de
    fusión (`<<`) y claves que no sean texto. Cada problema es `{path, line, col, code, message}`; todos impiden
    guardar salvo `disabled_transform` (`model.blocking`).
  - Topes de forma del schema, además de los de F5-03: como mucho 8 triggers y 16 tipos de entrada;
    `display_name` ≤ 128 caracteres, `description` ≤ 2.000 y el texto de `prompt_user` ≤ 500.
  - El trigger cuyo `when` es exactamente `entity.type == '<tipo>'` comprueba que ese tipo existe y que su
    transform se le aplica; con otro `when` solo se analiza la expresión.
  - `read_package` ya carga las machines de un paquete instalable (forma, espacio de nombres e ids únicos) y
    lanza `PackageMachineError` (`package_machine_invalid`, con los problemas por fichero). La validación
    contra el catálogo y los transforms instalados queda para la instalación.
  - `cron.next_fire` devuelve la hora en UTC.
  - Al listar y ver machines, el resultado se guarda en caché (`core/machines/check_cache.py`) por huella de la
    definición, versión del catálogo y huella de los transforms en uso (hallazgo F11 del 21/12/2026).
- **Versión del contrato:** la del paquete (`contract: 1`); una machine propia guarda la versión del contrato con la que
  se validó.

## 3. Módulos

### 3.1 Backend (`apps/api`, `apps/worker`)

```
apps/api/rastro_api/
  main.py               # creación de la app y montaje de routers
  settings.py
  core/                 # núcleo: no importa nada de plugins/
    auth/               # login, MFA, sesiones, RBAC (dependencias FastAPI)
    audit/              # escritura append-only; context.py (F7): actor del agente en un ContextVar que lee record()
    agents/             # F7: tokens personales (tokens.py), Principal, límites por token, solicitudes del agente
                        # F7 · E3: requests.py (proponer con comprobación en seco, auto-aprobar, aprobar con
                        # FOR UPDATE y recomprobación, rechazar, caducar, cancelar; `agent_allowed`),
                        # requests_run.py (precheck y ejecución con `agent_actor`, `dispatch` tras confirmar),
                        # requests_view.py (forma REST y la de `get_agent_request`) y notify.py (aviso `agent_request`)
                        #     (requests.py, requests_run.py) y su aviso
    search/             # F7 · E2: service.py, `search_entities` (filtros caso, grafo y tipo que solo restan a
                        #     la pertenencia; deja `search.global`); lo usan la ruta REST y el MCP
    cases/              # casos y grafos; listing.py (F7 · E2): `list_cases(db, user, status, limit, offset)`
                        #     F8 · E2: retention.py (etapas y avisos de retención, casos vencidos) y purge.py
                        #     (purga de un caso: `delete` del grafo como `system:retention`, procedencia,
                        #     evidencias y caché; archiva, marca y audita con recuentos), purge_redact.py
                        #     (tachado del registro de operaciones, migración 0020) y purge_extra.py
                        #     (importaciones, informes, preferencias y propuestas del agente del caso)
    graph/              # núcleo del grafo (F1, B2): normalizadores, fusión pura y motor de operaciones (§9)
    catalog/            # servicio de catálogo: carga plugins/*, herencia, aplicabilidad de transforms, iconos;
                        #     entity_details.py (F6c, ADR 0018): datos del panel por tipo, con los heredados
    plugins/            # cargador de paquetes y verificador
    imports/            # importar y exportar; export_service.py (F7 · E2): `export_graph` (permisos, formato,
                        #     hueco y auditoría `graph.export`) para la ruta REST y el MCP
                        #     F8-07: parse_child.py (proceso hijo que analiza con límites), parse_run.py
                        #     (el padre: plazo, mata y traduce errores) y parse_wire.py (ParsedGraph en
                        #     JSON Lines); core/childproc.py, límites y espera de hijos, común con datasets
    secrets/            # AES-256-GCM (crypto.py) y claves de API de las fuentes con rotación (keys.py)
    transforms/         # F7 · E2: listing.py (`spec_out`, `transform_card` con cuota, `list_transforms`).
                        # F7 · E3: confirm.py (la regla de «pide confirmación» de F5 y F7); runs.py gana
                        # `check_run(dry_run=)` y `quota_fits`; machines/launch.py, `plan_launch` (en seco)
                        #     F2: registro de transforms de los paquetes y su activación (registry.py),
                        #     cliente HTTP seguro (http.py: rate limit, reintentos, tope de tamaño; F6b-1:
                        #     https_only, gate por fuente y download a fichero; SSRF sin rebinding en
                        #     http_ssrf.py; límites, cuota diaria, semáforo y User-Agent con contacto por
                        #     fuente en source_limits.py), caché (cache.py), cuotas (quota.py), alta y cancelación de
                        #     ejecuciones (runs.py), cola arq en JSON (queue.py) y aplicación de
                        #     resultados con procedencia (apply.py). F6 · E3, transforms remotos:
                        #     manifiesto rastro-remote/1 (remote_manifest.py), llamada POST /run y
                        #     validación de la respuesta (remote_run.py), registro local + remotos de la
                        #     BD (remote.py, `with_remotes`), lectura y prueba del manifiesto
                        #     (remote_servers.py) y token cifrado (remote_tokens.py). F6 · E4, TRX:
                        #     XML de petición y lectura con defusedxml (trx_xml.py), equivalencias
                        #     de tipos (trx_types.py), ejecución (trx_run.py), lista escrita por el
                        #     admin (trx_manifest.py) y prueba de alcance (trx_probe.py)
    packages/           # F6 · E5, paquetes instalables: instalar y desinstalar (install.py), firma contra
                        #     RASTRO_PACKAGE_TRUSTED_KEYS (signature.py), descarga por URL con SafeClient
                        #     (fetch.py), servidores que declara (servers.py), ficheros en la BD (stored.py)
                        #     y catálogo en uso con recarga por generación (runtime.py: CatalogRuntime,
                        #     refresh_state para la API, refresh_ctx para el worker). La generación y
                        #     `CatalogChanged` viven en catalog/generation.py (las usa graph/ops.py)
    datasets/           # F6b-1 (ADR 0015): conjuntos declarados por los paquetes activos (registry.py), descarga
                        #     por SafeClient con hosts, https y topes (fetch.py), análisis en proceso hijo con
                        #     RLIMIT_AS/CPU y plazo (child.py; urls_for_day en day_child.py), validación, carga
                        #     por tandas y cambio de generación o de día (load.py), piezas comunes (base.py),
                        #     modo daily (daily.py), una actualización entera (refresh.py), estado efectivo
                        #     (state.py), lectura con pg_trgm para ctx.datasets (reader.py) y servicio de la
                        #     administración (admin.py); F6b-3 (ADR 0017): modo file (file_refresh.py), ficheros
                        #     MMDB por generación y su lectura (files.py) y borrado a los 30 días (file_expire.py)
    machines/           # F5 (ADR 0013): registro de machines de disco, paquetes instalados y BD (registry.py),
                        #     CRUD de las propias (definitions.py), validación contra el catálogo y los
                        #     transforms en uso, confirmaciones, disclaimers y definición congelada
                        #     (validation.py; la usa también packages/install.py), transición pura de la máquina de estados
                        #     (engine.py) con su estado, eventos y acciones puros (state.py), el adaptador a
                        #     la BD (advance.py) y sus puntos de entrada (control.py: avanzar, barrer,
                        #     controlar), alcance S, creadas C y conjunto W (scope.py), ejecutores de pasos
                        #     (steps_run.py, steps_select.py, steps_misc.py; deps.py), lanzar (launch.py),
                        #     permisos del autor antes de cada paso (perms.py), topes (caps.py), canal y
                        #     encolado de advance_machine (events.py), salida de la API (views.py), triggers:
                        #     activar por grafo (triggers.py: referencia canónica, topes y huella revisada), leer graph_ops por cursor (trigger_scan.py),
                        #     propiedades por tandas acotadas en bytes (view_batches.py),
                        #     disparar una fila (trigger_fire.py) e interruptores y tope por hora en Redis
                        #     (trigger_settings.py), cron y programación (schedule.py; disparo y cierre en
                        #     schedule_fire.py), diff (diff.py), caché de validación (check_cache.py), canales de
                        #     aviso (notify.py) y webhooks firmados por SafeClient (webhooks.py)
  routers/              # una capa fina por recurso, sin lógica de negocio (catalog.py: /api/catalog/*,
                        #     runs.py: /api/transforms y /api/runs, ws.py: WebSocket de una ejecución,
                        #     prefs.py: vistas guardadas por grafo y usuario, search.py: búsqueda global auditada,
                        #     admin_remote.py: /api/admin/remote-servers;
                        #     admin_remote_trx.py: PUT …/transforms de los servidores TRX;
                        #     admin_packages.py: /api/admin/packages, listar, instalar y desinstalar;
                        #     F5: machines.py, machine_runs.py, ws_machines.py (WebSocket de una ejecución de
                        #     machine, con el mismo `relay` que ws.py), machine_triggers.py, machine_schedules.py (tope por usuario `schedule_limit` y huella revisada `machine_changed`),
                        #     notifications.py, admin_machines.py y admin_webhooks.py; F6b-1: admin_datasets.py;
                        #     F8: admin_retention.py, casos vencidos y purga a mano)
  db/                   # modelos SQLAlchemy (models.py, graph_models.py, transform_models.py, remote_models.py,
                        #     package_models.py; F5: machine_models.py y notification_models.py; F6b-1: dataset_models.py) y migraciones
  credentials_cli.py    # claves de las fuentes desde la terminal (scripts/credenciales.py lo llama en el contenedor)
apps/worker/rastro_worker/
  main.py               # WorkerSettings de arq: carga catálogo, registro y clave maestra al arrancar
  execute.py            # job run_transform: caché, clave y su cuota, timeout, cancelación, aplicar y publicar
  machines.py           # F5: job advance_machine (avance idempotente por step_seq)
  machine_tick.py       # F5: barrido cada RASTRO_MACHINE_TICK_SECONDS (cron de arq, cerrojo consultivo), que llama a
                        #     triggers_tick.py y schedule_tick.py (ganchos `run(ctx)` de E5 y E6); machine_hooks.py:
                        #     apuntar entidades, publicar ops_hint y encolar el avance al terminar una ejecución
                        #     hija (llamado desde execute.py); recovery.py: al arrancar, los jobs de transform
                        #     «en curso» pasan a error con `finish()` (y su machine sigue); webhook_job.py: job
                        #     deliver_webhook (una entrega firmada, reintentos aplazados 30 s/2 min/10 min)
  agent_tick.py         # F7: gancho del barrido que caduca las solicitudes del agente vencidas
  datasets_tick.py      # F6b-1: cron de 5 min que encola las actualizaciones vencidas (cerrojo consultivo)
  retention_tick.py     # F8 · E2: cron diario (03:40 UTC, cerrojo consultivo): avisos de retención y purgas vencidas
  datasets_job.py       # F6b-1: job refresh_dataset (descarga, hijo, carga, generación; relleno del BORME por tandas)
  transform_sources.py  # F6b-1: fuente del transform (User-Agent, límites, atribución), ctx.datasets y source_quota
  context.py            # implementación de TransformContext (tacha la clave de API, también codificada para URL, en logs, errores y procedencia; los loggers de httpx van a WARNING)
packages/sdk-python/rastro_sdk/
  schemas.py, catalog.py, catalog_build.py, loader.py, svg.py, verify.py, cli.py   # F1: catálogo y verificador
  transform.py (@transform), results.py, context.py, testing.py (FakeContext), transforms_loader.py   # F2
  datasets.py (F6b-1): DatasetRecordIn, DatasetHit, DatasetStatus, normalize_name y forma de parse/urls_for_day;
  errors.py gana QuotaExhausted (cuota de la fuente agotada, con tiempo de espera)
  serve.py (F6)
  package_archive.py (zip declarativo revisado), package_sign.py (Ed25519), package_cli.py (F6 · E5)
  safe_yaml.py (F5: YAML sin alias y con anidamiento y tamaño acotados, sacado de package_archive)
  machines/ (F5): expr_lex.py, expr_parse.py, expr_eval.py (evaluador restringido), model.py, load.py,
  validate.py (contrato de machine) y cron.py (subconjunto de 5 campos y siguiente disparo con zona horaria)
mcp/rastro_mcp/ (F7, ADR 0014)   # plugin de interfaz: la API lo monta en /mcp solo con RASTRO_MCP_ENABLED
  mount.py (gestor Streamable HTTP del SDK `mcp` 2.x sin estado y JSON, ruta exacta /mcp), server.py (`Server` de
  bajo nivel: el SDK solo pone protocolo y transporte), auth.py (BearerAuth: Host/Origin, límite por IP, solo bearer,
  sin cookies), envelope.py (`@tool`, catálogo, sesión, permisos por llamada, topes, errores {code, info},
  agent.call, corte de tamaño), cursor.py (cursor firmado), untrusted.py (limpieza y corte de datos no fiables),
  access.py (permisos + `agent_access` por caso, con la regla de `core/agents/requests.py`), schemas.py,
  schemas_write.py, tools_read.py, tools_graph.py, tools_write.py (add_entities, add_link, annotate por
  `submit_ops` como agente), tools_run.py (run_transform, run_machine y get_agent_request por
  `core/agents/requests*.py`; export_graph por `export_service`)
```

Reglas de dependencia: `routers` → `core`; `core` no conoce `routers` ni `plugins/`; los paquetes solo importan `rastro_sdk`, nunca `rastro_api`. Desde F7, `rastro_mcp` → `rastro_api.core` (nunca `routers`), y `core` no importa `rastro_mcp`; `main.py` lo carga con `importlib`. Una prueba de arquitectura (import-linter) lo comprueba en CI.

### 3.2 Frontend (`apps/web`)

```
apps/web/src/
  app/                  # rutas, proveedores (TanStack Query, i18n, tema)
  features/
    auth/  cases/  admin/
    graph/
      store/            # Zustand: selección, paneles, cola de operaciones pendientes
      model/            # graphology + aplicar operaciones + entidades provisionales + deshacer (sin fusión: la hace el servidor)
      render/           # sigma v4, programas de nodo con atlas de iconos, LOD
      canvas/           # interacción: arrastre, lazo, menú contextual, pegar
      panels/           # detalle, lista virtualizada, salida de transforms
      sync/             # operaciones, rebase y refresh() de las operaciones ajenas (resultados de transforms)
    transforms/         # menú contextual, aviso de la fuente, panel de salida y estado de las ejecuciones
                        # (Zustand `useRuns`, un WebSocket por ejecución en /api/ws/runs/{id})
    admin/              # usuarios, auditoría y administración de transforms, paquetes y claves de API;
                        # F5: automation/ (interruptor de triggers, tope por hora y webhooks)
    machines/           # F5: lista, editor YAML (CodeMirror 6 en un trozo aparte, cargado con import()), lanzar,
                        # panel de ejecución (Zustand `useMachineRuns`, WebSocket /api/ws/machine-runs/{id}), pregunta,
                        # colores por paso (stepColors.ts, por setStyleSource como los viewlets), triggers y programación
    notifications/      # F5: campana de avisos en TopBar
    analysis/           # F3a: relaciones y camino (BFS), filtros y búsqueda (funciones puras); estado de la vista
                        # (Zustand `useViewStore`: oculto y resaltado, sin operaciones); layouts en un Web Worker
                        # (labelFit.ts: encuadre y separación para que se lean las etiquetas, también en el lienzo)
    metrics/            # F3b: métricas puras (grados, peso, PageRank, intermediación exacta ≤ 2.000 o con 200
                        # orígenes y semilla fija, Louvain repetible) y su Web Worker (runMetric)
    collections/        # F3b: colecciones (ADR 0008). compute.ts (firma tipo + vecinos con sentido, umbral), layer.ts
                        # (nodos `col:` y enlaces `cole:` en el grafo de graphology; miembros con estado `isCollapsed`),
                        # store.ts (umbral, desagrupadas, panel; recálculo con 500 ms de espera) y CollectionPanel
    search/             # F3b: página «Buscar» (GET /api/search al enviar; resultados por caso · grafo, abren ?entity=)
    viewlets/           # F3b: «Ver por». scale.ts (valores → tamaño y color), store.ts (viewlet activo, cálculo sobre
                        # lo visible), prefs.ts (GET/PUT /graphs/{id}/prefs con espera de 600 ms) y la leyenda; el
                        # aspecto llega al lienzo por setStyleSource + restyle de graph/mirror.ts, sin operaciones
                        # (`layout.worker.ts`: ForceAtlas2 por pasos con parar, ELK cargado bajo demanda, circular y
                        # por tipo) aplicados como un único `engine.submit` de `move` (un deshacer); menús y paneles.
                        # Contrato público en docs/F3a-CONTRATO.md
  ui/                   # tokens.css y componentes propios (estilo shadcn) según DESIGN_SYSTEM
  i18n/es.json, en.json
```

El trabajo pesado (detección al pegar en lotes grandes y los layouts de F3a) va en Web Workers. El worker de layouts es un módulo ES (`worker.format: 'es'` en Vite) para que ELK (~1,5 MB) quede en su propio trozo; escucha con `addEventListener` porque elkjs se instala como `onmessage` al cargarse.

### 3.3 Paquetes de datos

- `packages/schema`: JSON Schemas (`entity-type`, `package`, `machine` desde F5 y, en F2, `transform-manifest`) y `gen_ts.py`, que escribe `apps/web/src/lib/catalog.generated.ts` (`EntityTypeId`, `EntityType`) y falla en CI con `--check` si no está al día. Los YAML de los tipos no viven aquí, sino en el paquete que los define.
- `plugins/core`: los tipos de entidad base (48 en F1, con iconos Lucide) y sus transforms: los 14 de F2, en `transforms/dns.py`, `rdap.py`, `crtsh.py`, `internetdb.py` y `ripestat.py`, y los locales de F6 (sin red): `email.py` (correo → dominio), `parse.py` (texto → indicadores) y `phone.py` (teléfono, con `phonenumbers`), y las fuentes de F6 · E2: `web.py` y `web_contacts.py` (activos, con `_web.py`: `robots.txt` y análisis del HTML con `html.parser`), `wayback.py`, `nvd.py`, `virustotal.py` y `abuseipdb.py` (con `_keyed.py` para las de clave). Todos declaran `active` (deja rastro en el objetivo; obligatorio desde F6, el SDK rechaza el transform que no lo declare). Comparten `_common.py` (GET con registro de la respuesta en bruto). Solo usan `rastro_sdk` y `ctx.http`; el DNS va por DNS sobre HTTPS para pasar por el cliente anti-SSRF. Sus pruebas (respx, sin red) están en `plugins/core/tests`.
- `plugins/core/machines` (F5): las cinco machines de ejemplo (`domain_footprint`, `ip_pivot`, `hash_analysis`,
  `cert_inventory` y `exposed_surface`), solo con transforms de `core`.
- **Paquetes de fuentes de F6b-1** (todos sin clave, activados por defecto; plan en `F6b-1-PLAN.md`): `plugins/infra`
  (mnemonic, Team Cymru, PeeringDB, Tor, typosquatting, LeakIX, GreyNoise), `plugins/vulns` (KEV, EPSS, OSV, CIRCL
  hashlookup), `plugins/registries` (GLEIF, SEC, Wikidata, BORME), `plugins/sanctions` (UE, OFAC, ONU),
  `plugins/crypto` (mempool.space y Blockstream), `plugins/geo` (Nominatim) y `plugins/breaches` (XposedOrNot). Cada
  uno con sus transforms, sus analizadores en `datasets/` si los tiene y sus pruebas sin red. No se importan entre sí:
  lo común (DoH) se copia. Los tipos nuevos (`rastro.Package`, `rastro.SanctionsEntry`, `rastro.Breach`) están en
  `plugins/core/entities`.
- `plugins/examples`: ejemplos que **no son plugins del servidor** (no hay `package.yaml` en `plugins/examples/`, y el cargador solo mira las carpetas directas de `plugins/`). `remote/` es un paquete de dos transforms pasivos y sin red que sirve `rastro-sdk serve` (F6 · E3), en el servicio `remote-example` de Docker Compose (perfil `examples`, red `backend`, sin puerto publicado; el operador permite su subred en `RASTRO_EGRESS_ALLOW`). `trx/` es un servidor TRX de prueba propio (F6 · E4, `server.py`, solo biblioteca estándar, sin `package.yaml`), en el servicio `trx-example` del mismo perfil y con las mismas condiciones de red; token opcional en `TRX_EXAMPLE_TOKEN`.
- `rastro-sdk serve <paquete>` (`rastro_sdk/serve.py`, extra opcional `serve` con Starlette y uvicorn): servidor del protocolo `rastro-remote/1` (`docs/api/remotos.md`) con token en `RASTRO_REMOTE_TOKEN` (≥ 32 caracteres, comparación en tiempo constante). Guía en `docs/desarrollo-transforms.md`.

## 4. Despliegue

Docker Compose con 6 servicios en tres redes:

- `edge`: caddy, web y api. Es la única con salida al exterior.
- `backend` (`internal: true`, sin salida a Internet ni acceso desde el host): postgres, redis, api y worker. La api está en las dos; caddy y web no llegan a la BD ni a Redis.
- `egress`: solo el worker, para que los transforms consulten las fuentes. Toda petición pasa por `SafeClient`; los rangos privados están bloqueados salvo los de `RASTRO_EGRESS_ALLOW`.

Caddy publica 443 y 80 **solo en IPv4** (`0.0.0.0:…`). Sin IPv6 en la red de Docker, `docker-proxy` haría que todos los clientes IPv6 llegasen con la IP de la pasarela y compartiesen el mismo contador de login. Si algún día se publica por IPv6, hay que activar IPv6 en la red para que la IP real llegue a la API.

| Servicio | Imagen | Expone | Notas |
|---|---|---|---|
| caddy | caddy:2 | 443 (y 80 → 443) | TLS interno en localhost, HSTS, CSP y cabeceras. `/api/*` y `/mcp*` (F7) van a la api |
| web | build multi-etapa → estáticos servidos por caddy | — | |
| api | python:3.12-slim + uv | 8000 (solo red interna) | Usuario no root, FS de solo lectura salvo `/tmp` |
| worker | misma imagen que api | — | Límite de memoria de 1 GiB. En `backend` y `egress`. Jobs de arq en JSON, no pickle, con `max_tries = 1` (un job que falla no se repite solo) |
| postgres | postgres:16 | — | Volumen `pgdata`, `pg_trgm` |
| redis | redis:7.2 (la última BSD-3-Clause) | — | Con contraseña (`REDIS_PASSWORD`, `--requirepass`), `--maxmemory 200mb` y `noeviction` (si se llena, las escrituras fallan en vez de perder sesiones o jobs en silencio). Sin persistencia (las sesiones se pierden al reiniciar, que es aceptable) |

Volúmenes: `pgdata` y `evidence`. Límites de memoria pensados para el PC de referencia (15 GiB): postgres 1 GiB, redis 256 MiB (con `maxmemory` de 200 MiB), api 512 MiB y worker 1 GiB.

## 5. Límites de seguridad

| Frontera | Amenaza | Control |
|---|---|---|
| Navegador → caddy | XSS, clickjacking, robo de sesión | CSP estricta sin `unsafe-inline` en scripts, `frame-ancestors 'none'`, cookie HttpOnly + Secure + SameSite=Strict, todo el contenido de usuario renderizado como texto |
| caddy → api | Peticiones abusivas | Límite de tamaño del cuerpo (2 MB en caddy y 1 MiB en la API; 5 MiB solo en `POST /api/graphs/{id}/ops`, contado también al leer el cuerpo). Cuotas de 100.000 entidades y 200.000 enlaces por grafo. 2.000 jobs pendientes por usuario (429 `too_many_pending_jobs`). `GET /state` de hasta 128 MiB (413 `graph_too_large`) y `GET /ops` paginado por bytes (16 MiB). WebSocket de ejecuciones: 32 por usuario y 512 por proceso, con reautorización cada 10 s. Login: límite atómico por (usuario, IP) y por IP (IPv6 por /64), y límite propio del paso TOTP por usuario. Re-autenticación limitada por usuario. Argon2id en hilos con concurrencia 4. Paginación de listados y cuotas de casos y grafos. Rate limit de ejecuciones en F8 |
| Sesiones | Robo de sesión, sesiones que sobreviven | Vida deslizante (12 h) y absoluta (7 días); marca `valid_after` por usuario que invalida todas las anteriores al cambiar la contraseña, activar MFA, cambiar el rol o desactivar; 20 sesiones por usuario como mucho; activar el MFA pide la contraseña; `reset-mfa` por CLI. Desde F7, esos mismos cierres revocan los tokens personales del MCP del usuario (`core/agents/tokens.revoke_all`). Además suben `users.credential_version` (`core/auth/credentials.py`) en la misma transacción: una sesión o un token con otra versión no vale, aunque se creara en carrera después de la marca (F3, F4 del escaneo CLAUDE-SECURITY-20261222-003033). Crear un token pide la contraseña y, con MFA, el TOTP (F13) |
| api/worker → postgres y redis | Acceso desde otros contenedores o el host, ejecución de código vía la cola | Red `backend` interna; Redis con contraseña; jobs de arq en JSON, nunca pickle |
| api → BD | Inyección y elevación | SQLAlchemy con parámetros; rol de BD de la app sin permisos de DDL; auditoría sin UPDATE/DELETE |
| api/worker → Internet | SSRF y DNS rebinding | Cliente HTTP único: resuelve, comprueba la IP contra la lista de bloqueo, conecta a esa IP y vuelve a comprobar en cada redirección |
| Paquetes → núcleo | Código de terceros | El código (transforms, formatos, informes) solo entra como carpeta de `plugins/` al desplegar. Desde la web (F6 · E5) solo se instalan paquetes **declarativos**: lista blanca de rutas (sin `.py`, ejecutables ni archivos anidados), manifiesto sin `transforms`/`formats`/`reports`, `safe_io` (rutas, enlaces, nombres repetidos o no UTF-8, 200 ficheros, 20 MiB, proporción ≤ 100), YAML sin alias, SVG sin contenido activo ni referencias externas (y servidos con CSP `sandbox`), 5 MiB. Firma Ed25519 opcional contra `RASTRO_PACKAGE_TRUSTED_KEYS` (una firma mala se rechaza siempre; sin firma solo marcándolo); términos aceptados; tipos y servidores con el espacio de nombres del paquete y sin tocar los del núcleo; servidores sin token (lo pone el admin). Por URL, por el cliente con protección SSRF. Solo `admin`, con CSRF y auditado (SHA-256, huella o «sin firma») |
| Secretos | Fuga de claves | AES-256-GCM con clave maestra en variable de entorno; las claves nunca salen en logs, errores, procedencia ni respuestas de API (solo los últimos 4 caracteres) |
| Ficheros importados | ZIP bomba, rutas con `..`, XXE, hojas enormes, fórmulas | 50 MiB por fichero (Caddy y la API, contado al leer); ZIP con topes de ficheros, tamaño total y proporción comprobados al descomprimir, sin rutas ni enlaces (cuentan también las entradas con nombre de carpeta que traen datos) (en un XLSX, en **todas** sus partes, se llamen como se llamen: openpyxl las busca por `[Content_Types].xml`); XML sin DTD ni entidades (defusedxml); CSV/XLSX con topes de filas, columnas y celda; XML de hasta 1.000.000 de elementos (`MAX_XML_ELEMENTS`); un importador (graphml, mtgx, `.rastro`) para al pasar de `MAX_PARSED_ENTITIES`/`MAX_PARSED_LINKS` (SDK) mientras construye, antes de llenar la memoria, y `.rastro` limita `manifest.json` a 8 MiB y `graph.json` a 64 MiB antes de leer el JSON (`member_too_large`), deduplica las referencias de procedencia (100 por objeto, 100.000 por importación y 16 MiB de JSON en total, contando cada referencia aparte), limita `entities-schema.yaml` a 1 MiB y `graph.json` a 2 millones de `[` y `{` y sus evidencias comparten el presupuesto único del ZIP, 200 MiB (pendiente en F8 bajarlo a lo que cabe en el worker); vista previa del `.mtgx` en streaming (64 MiB descomprimidos, 2 millones de elementos, 20 s, 2 a la vez); exportar: estado estimado por SQL de hasta 48 MiB (413 `export_too_large`), una a la vez por proceso de cualquier formato (429 `export_busy`), y con evidencias 48 MiB comprimidos y 64 MiB descomprimidos (pendiente en F8: exportar en un proceso hijo que se pueda matar); trabajos cancelados o que quedaron en curso al reiniciar el worker pasan a error (un solo worker por despliegue); un número limitado de análisis a la vez (conjunto `imports:slots` con caducidad y script Lua atómico); procedencia importada validada; análisis en el worker en un **proceso hijo** que se mata al pasar de su plazo (`RASTRO_IMPORT_PARSE_SECONDS`, 120 s) o de su memoria (`RASTRO_IMPORT_PARSE_MEM_MB`, 1 GiB; 512 MiB en Docker Compose, y los hijos de un proceso comparten 640 MiB y esperan turno) con un entorno mínimo, sin secretos, y solo devuelve JSON Lines, validadas por el padre (F8-07); todo valida como una edición manual; el CSV exportado neutraliza fórmulas (cada tramo tras `;`, retorno o salto de línea, también con signos de ancho completo) y se escribe entrecomillado; nada del fichero se ejecuta ni se sirve |
| Informes e imagen (F4b) | HTML/CSS o rutas `file://` en un valor que el motor del PDF resuelva, PNG malicioso o gigante, documento de un grafo enorme | WeasyPrint con un `URLFetcher` que solo admite `data:` (ni red ni disco) y plantilla Jinja con autoescape; el texto del usuario nunca va dentro del CSS (cabecera y pie como elementos «running»); caracteres de control fuera y celdas de 2.000 caracteres como mucho; el PNG del navegador: 20 MiB, 8.000 px por lado y 16 Mpx como mucho (28 MiB de cuerpo en Caddy y la API), Pillow lo valida antes de descomprimir y lo recodifica en un hilo y de una en una; `clean_text` quita también U+FFFE, U+FFFF y sustitutos sueltos (también en el autor del DOCX); 2.000 entidades por informe, 300 s por generación, una a la vez por usuario y por worker, con espera de turno acotada (300 s) y lectura por SQL solo del alcance (tope de 2.000 antes de cargar y presupuesto de 64 MiB estimado por SQL, `report_too_large`; el padre serializa solo con el turno y suelta los datos); el documento se compone en un proceso hijo (`rastro_worker.report_child`) con `RLIMIT_AS` de `RASTRO_REPORT_MEM_MB` (768 por defecto), que se mata al vencer, cancelar o fallar; el fichero se descarga una vez y se borra (24 h como mucho). La imagen la dibuja el navegador desde la escena (sin WebGL): todo valor sale escapado en el SVG y solo iconos `data:` del catálogo |
| api/worker → servidores remotos (F6 · E3) | Servidor remoto malicioso o caído: SSRF a la red interna, respuestas enormes o mal formadas, robo del token | Solo los da de alta un `admin` (auditado). Token cifrado con la clave maestra, solo en la cabecera `Authorization`, tachado de errores y registros; nunca en respuestas, auditoría ni evidencias. Las llamadas van por el cliente con protección SSRF (red interna solo con `RASTRO_EGRESS_ALLOW`) y sin fuentes simuladas; manifiesto ≤ 1 MiB y 200 transforms, respuesta ≤ 5 MiB, validadas con Pydantic; tipos solo del catálogo y de los `outputs` declarados; `timeout` ≤ 60 s. El servidor recibe `case_id_hash`, no el id del caso. mTLS: F8 |
| worker → servidores TRX (F6 · E4) | XML hostil (bombas de entidades, entidades externas, DTD, anidado sin fin, enorme o mal codificado), SSRF, tipos inesperados | Las mismas barreras que los remotos (alta solo por `admin`, cliente con protección SSRF, 5 MiB, `outputs` y topes del grafo). El XML ajeno **solo** se lee con `defusedxml` (`forbid_dtd`, `forbid_entities`, `forbid_external`), con el tamaño comprobado antes de leer y la profundidad (≤ 32) antes de recorrer; `xml.etree` solo construye la petición. Un tipo desconocido se convierte en Frase (no se crean tipos). El token, opcional, solo va en `Authorization` y se tacha de errores y registros |
| Datos personales | Uso sin base jurídica | `personal_data=true` bloquea transforms sin base válida; auditoría de cada ejecución |
| worker → descargas de conjuntos de datos (F6b-1, ADR 0015) | SSRF, ficheros enormes o comprimidos hostiles, redirecciones a `http` o a la red interna, XML con entidades, analizador que se come la memoria o no termina, carga a medias | Solo `SafeClient`; host inicial de la lista `hosts` del manifiesto; solo `https`, también en las redirecciones (5 como mucho); tope de bytes por conjunto (≤ `RASTRO_DATASET_MAX_BYTES`, 64 MiB) contado al leer y descomprimir; plazo total de 10 min; temporal borrado siempre. El analizador corre en un **proceso hijo** con `RLIMIT_AS` (`RASTRO_DATASET_PARSE_MEM_MB`), `RLIMIT_CPU` y plazo, lee con `safe_io` (defusedxml, CSV y JSON con topes) y solo devuelve JSON Lines; el padre valida cada registro (`key` ≤ 256, `name` ≤ 512, 50 alias, `data` ≤ 16 KiB, `max_records`) antes de cargarlo. Los nombres normalizados también los calcula el hijo (recortados a 2.048 caracteres); el padre solo comprueba su forma y tamaño. En `daily`, `urls_for_day` corre en otro proceso hijo con límites (`day_child.py`; la red la pone el padre), el índice del día tiene tope propio (2 MiB), los ficheros de un día suman como mucho `max_bytes` y se borran al cargarlo, y un job descarga como mucho 4 × `max_bytes` (el resto pasa al job siguiente). Temporales en `RASTRO_DATASET_TMP_DIR`; en Docker Compose es el volumen en disco `dataset_tmp` (`/var/lib/rastro/tmp`), no el `/tmp` en RAM. Generación nueva aparte y cambio atómico: un fallo nunca deja el conjunto vacío ni a medias; al empezar cada actualización se borran las generaciones que no son la vigente. Una actualización a la vez, con espera de turno acotada (20 min) y plazo del job que la cubre; la reserva «en curso» se suelta también si el job se cancela, el barrido falla las que pasan de 20 min y, tras un reinicio, el conjunto interrumpido espera una hora (sin bucle de caídas). Solo paquetes de `plugins/` declaran conjuntos. Modo `file` (F6b-3, ADR 0017): el extractor del paquete lee el `tar.gz` en el hijo (solo miembros regulares `.mmdb`, nunca con sus rutas); el núcleo valida el MMDB antes de instalarlo en el volumen `dataset_files` (carpeta con el id validado, `0700`); la clave de `auth: source_key` va en Basic, no se reenvía a otro host y nunca sale en errores ni auditoría |
| Transforms → conjuntos de datos (F6b-1) | Un paquete que lee datos de otro, escrituras desde un transform | `ctx.datasets` es de solo lectura y solo da los conjuntos que el transform declara, de su paquete o de sus dependencias |
| worker → fuentes con contacto o cuota (F6b-1) | Bloqueo por User-Agent genérico, fuga del correo de contacto, agotar la cuota de la instalación | `RASTRO_CONTACT_EMAIL` solo en las fuentes con `user_agent: contact` (sin él, 0 peticiones); límite, cuota diaria y concurrencia por fuente; 429/402 respetados sin reintentos que gasten cuota |
| Administración de conjuntos (F6b-1) | Cambios sin permiso, abuso de «Actualizar ahora» | Solo `admin` con CSRF; una actualización por minuto y conjunto (409 si corre); auditoría `dataset.*` sin valores de registros |
| Machines → núcleo (F5) | YAML o expresiones hostiles (ejecución de código, ReDoS, bombas de alias, anidamiento), una machine de paquete que esconda código | YAML sin alias, ≤ 64 KiB y anidamiento acotado; evaluador propio con gramática cerrada, topes de longitud, tokens, profundidad y coste, y `matches` solo con literales en RE2; nunca `eval`, `exec`, `ast` ni plantillas. Las machines de paquetes instalables pasan el mismo validador y solo son YAML |
| Automatización desatendida (F5) | Gasto de cuota o tratamiento de datos personales que nadie decidió, bucles, ejecuciones eternas, escalada a través de la machine de otro | Corre como su autor, con usuario activo, escritura en el caso y base jurídica comprobados **en el worker antes de cada paso**; confirmación explícita o implícita antes de gastar cuota de una clave o tratar datos personales; topes de pasos, entidades, jobs y duración; memoria del worker acotada al leer propiedades y operaciones (tandas de 4 MiB, 128 MiB por paso o barrido, `props_too_large`); una ejecución activa por grafo y usuario; triggers con profundidad 3, sin auto-disparo, tope por hora e interruptor global; `delete_unselected` solo sobre lo creado por la propia ejecución. Todo auditado |
| worker → webhooks (F5) | SSRF, fuga de datos personales, falsificación de avisos | URL solo del `admin`; `POST` por `SafeClient` (redes privadas solo con `RASTRO_EGRESS_ALLOW`); cuerpo con ids, recuentos y enlaces, sin valores ni nombres; HMAC-SHA256 con marca de tiempo; secreto generado por el servidor, cifrado con la clave maestra y mostrado una vez |
| WebSocket de machines (F5) | Escucha desde otra web o tras perder el acceso | Igual que el de ejecuciones: `Origin`, cookie de sesión, recomprobación periódica y topes por usuario y proceso |
| Cliente MCP → api (F7) | Token robado o filtrado, CSRF con el token, agente que se aprueba a sí mismo, DNS rebinding, abuso de llamadas | Token `rst_pat_` de 256 bits guardado como SHA-256, con caducidad, alcance y revocación (también al cambiar la contraseña); permisos del usuario leídos en cada llamada; **solo** `Authorization: Bearer` y **solo** en `/mcp` (que ignora cookies), nunca en `/api/*`; `Host` y `Origin` comprobados, sin CORS; aprobación de lo que gasta cuota, trata datos personales o lanza una machine solo por el dueño en la web (sesión + CSRF), con recomprobación; límites por token e IP y respuestas acotadas; todo auditado como `agent` |
| api → modelo del agente (F7) | Prompt injection con datos de entidades, fuga de secretos | Valores de entidades bajo `untrusted`, sin caracteres de control y cortados; descripciones que los declaran datos; nada que gaste o trate datos personales sin aprobación humana; ninguna salida con claves, tokens o secretos (prueba de centinelas) |

## 6. Límites del código

- Ningún fichero de código pasa de 500 líneas (margen hasta 550). CI lo comprueba con un script en `scripts/check_file_size.py`.
- Las piezas con más riesgo de crecer (`graph/`, `render/`, `runs/`) se dividen por responsabilidad desde el principio: aplicación de operaciones, reconciliación e historial van en ficheros distintos.

## 7. Pruebas

- **Núcleo (TDD):** fusión (solo en Python), operaciones y reconciliación, normalizadores, cifrado, SSRF, caché y cuotas.
- **Transforms:** respx con cassettes grabadas; nunca red en CI.
- **Contrato:** `rastro-sdk verify` sobre cada paquete.
- **Frontend:** Vitest + Testing Library; E2E con Playwright (`--trace off`).
- **E2E sin red:** `check_full.sh` levanta el worker con `docker-compose.e2e.yml`, que añade `sources-stub`
  (`scripts/e2e/sources_stub.py`, respuestas fijas en `scripts/e2e/stub_data/*.json`: DoH, RIPEstat, crt.sh, InternetDB, RDAP, NVD y VirusTotal) en la red aislada `e2e-stub` (10.213.0.0/29) y fija
  `RASTRO_SOURCE_STUB`: `SafeClient` reescribe toda petición a `<stub>/<host original>/<ruta>`, con las reglas SSRF de
  siempre. Al acabar, el worker vuelve a su configuración. Nunca en producción. La prueba contra las fuentes reales
  (`@live`) solo corre con `RASTRO_E2E_LIVE=1`, fuera de `check_full.sh`.
- **Adversariales:** agentes que no ven la implementación escriben pruebas desde REQUIREMENTS.md.

## 8. Catálogo de tipos de entidad (F1, bloque B1)

- **Un fichero YAML por categoría** en `plugins/<paquete>/entities/*.yaml`; cada fichero es una lista de tipos validados por `packages/schema/entity-type.schema.json` (JSON Schema 2020-12). El id lleva espacio de nombres (`rastro.Domain`).
- **Herencia simple** con `base`. `rastro.Unknown` es la raíz (`base: null`) y la única que puede serlo. Un tipo hereda las `properties` de su base y puede redefinir una por nombre (`MXRecord` hereda `fqdn` de `DNSName` y añade `priority`). `value_property`, `display_property` y `normalizer` los declara cada tipo.
- **`rastro-sdk` carga y valida** (`rastro_sdk.loader.load_catalog`, reutilizado por la API): schema, ids únicos entre paquetes, `base` existente, sin ciclos, `value_property` y `display_property` presentes, expresiones compilables con RE2 (motor lineal, sin retroceso catastrófico) y portables a JavaScript, `regex_detect` anclado y que acepta su `sample_value`, `detect_priority` sin empates entre tipos detectables e iconos SVG seguros (sin scripts, sin referencias externas, máximo 32 KiB).
- **`rastro-sdk verify <paquete> [--with <paquete-del-que-depende>]`** comprueba hoy: manifiesto y `contract`, tipos, iconos, presencia de `tests/` y el tope de 550 líneas. Transforms y fuentes llegan en F2.
- **API:** `rastro_api.core.catalog.CatalogService` se carga al arrancar desde `RASTRO_PLUGINS_DIR` (por defecto, la carpeta `plugins` del repo o de la imagen) y falla pronto si algo no valida. Expone `ancestors`, `is_ancestor` (estricto), `applicable_types(tipo)` y `transform_applies(entrada, tipo)`, que implementan la herencia de transforms de F1-03. Rutas: `GET /api/catalog/entity-types` (con `ETag` y `If-None-Match`) y `GET /api/catalog/icons/{type_id}.svg`; ambas exigen sesión. Los SVG se sirven con CSP `default-src 'none'; sandbox` y `nosniff`.
- **Todavía no hay** activación o desactivación de paquetes en BD (`packages.enabled`) ni `enabled_by_default`: en B1 se cargan todos los paquetes de la carpeta.

## 9. Núcleo del grafo (F1, bloque B2)

`apps/api/rastro_api/core/graph/`, un módulo por responsabilidad:

| Módulo | Qué hace |
|---|---|
| `model.py` | Forma en memoria de `Entity` y `Link` (diccionarios JSON, inmutables por convención), límites y formato de fechas |
| `normalize.py` | Normalizadores de `value_norm` (`idna`, `ipaddress`, `phonenumbers`, `urllib`). Totales e idempotentes |
| `typeinfo.py` | Vista del catálogo para fusión y validación: `same_lineage`, `most_specific`, `matching` de cada propiedad |
| `validate.py` | Valor (1 a 2.048 caracteres, validación del tipo sobre el valor normalizado) y propiedades (tipo, expresión, nombre, tamaño). Lanza `Problem(loc, msg, type)` |
| `merge.py` | **Fusión pura y determinista** (reglas 1 a 6 de F1.md §4): `can_merge`, `pick_target`, `merge`, `merge_note`, `reassign_links` |
| `state.py` | `GraphState`: estado de trabajo de un lote, en memoria, con índices por `value_norm`, por extremo y por (origen, destino, etiqueta). Emite los `effects`. Si le falta un dato lanza `NeedMore` |
| `ops_entities.py`, `ops_links.py`, `ops_misc.py` | Una función por tipo de operación, puras sobre `GraphState` |
| `restore.py` | `restore` solo de estados registrados en `graph_ops` (índice GIN de la migración 0003); todo se toma del registro, el cliente solo elige el estado |
| `core/jsonlimits.py` + middleware `JsonDepthLimit` | Rechaza en toda la API cuerpos JSON con más de 32 niveles (422 `json_too_deep`), sin recursión y en tiempo lineal |
| `runner.py` | Ejecuta un lote en orden, todo o nada, y antepone `["ops", i]` al `loc` de los errores |
| `prefetch.py` | Deduce del `payload` qué cargar antes de ejecutar (una consulta por clase de dato: candidatas por `value_norm`, entidades, enlaces, procedencia) |
| `store.py` | Carga desde la BD y `apply_effects`, **único camino de escritura** de `entities` y `links` |
| `oplog.py` | `graph_ops` (append-only; solo la purga por retención tacha valores, migración 0020), `entity_history` y lectura de operaciones en JSON hecho por PostgreSQL |
| `ops.py` | Motor: bloqueo `FOR UPDATE`, versión (409), idempotencia por `op_id`, ejecución con recargas, cuotas y escritura |
| `read.py` | `GET /state` en una sola sentencia SQL que construye el JSON, en objetos o en filas (`format=columns`, el del cliente web; ADR 0006); si pasa de 128 MiB, 413 `graph_too_large` |
| `schemas.py` | Pydantic de `POST /ops` (unión discriminada por `type`) |
| `merge.py` / `model.py` | La procedencia de una entidad o enlace es una lista de registros (con id); `MAX_PROVENANCE_PER_OBJECT` = 1.000 por objeto: al pasarse quedan los más recientes en el objeto y todos siguen en la tabla `provenance` |

Flujo de `POST /ops`: el router (`routers/graph_ops.py`) comprueba RBAC, lee el cuerpo con límite y valida el esquema; `ops.submit_ops` bloquea el grafo, decide 409 o idempotencia, carga lo necesario, ejecuta el lote en memoria (si falta algo, lo carga y repite: el lote es determinista), comprueba cuotas y escribe con `apply_effects`, `graph_ops` y `entity_history`; el router audita `graph.ops` y confirma. Los relanzados se acotan por el peso del lote (entre 4 y 50; más, 422 `batch_too_complex`) y cada intento corre en un hilo.

Como las tablas solo se escriben aplicando `effects`, reproducir los del registro las reconstruye (F1-09, `tests/test_graph_rebuild.py`). La lógica de las operaciones no toca la BD, así que se prueba sin ella (`tests/test_graph_ops_pure.py`, `tests/test_graph_merge.py`).
