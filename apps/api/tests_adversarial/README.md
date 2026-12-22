# Pruebas adversariales de la API F0 (caja negra)

Escritas solo a partir de `docs/api/F0.md`, `docs/REQUIREMENTS.md` y `docs/SYSTEM_DESIGN.md` (RNF-10). Hablan por HTTP directamente con la API (no con caddy) e intentan romperla.

## Ejecutar

```bash
export RASTRO_TEST_BASE_URL=http://localhost:8000      # por defecto
export RASTRO_TEST_ADMIN_USER=admin
export RASTRO_TEST_ADMIN_PASSWORD='...'                 # contraseña del admin inicial
uv run --with pytest --with httpx --with pyotp --with anyio pytest apps/api/tests_adversarial -q
```

- Solo recoger: añade `--collect-only -q`. Un área: `pytest apps/api/tests_adversarial/test_rbac.py`.
- Cada prueba nombra en su docstring el requisito que ataca (F0-xx, RNF-xx).
- Una prueba que falla es un fallo de la implementación: se corrige el código, no la prueba (si la prueba está mal, se explica antes de tocarla).

## Qué hay

| Fichero | Área |
|---|---|
| `test_auth.py` | Login, enumeración y tiempos, fixación de sesión, logout, cookie, CSRF |
| `test_mfa_password.py` | TOTP (reuso, ventanas), rotación, cambio de contraseña, usuario desactivado |
| `test_users.py` | Alta y validación de usuarios, RBAC global, admin sin autodegradación |
| `test_rbac.py` | RBAC por caso (404 vs 403), matriz de roles, miembros, último owner, grafos, IDOR |
| `test_cases.py` | Validación de casos (límites, tipos, JSON roto), asignación masiva, borrado con `confirm` |
| `test_audit.py` | Append-only (405), entradas y actores, ausencia de secretos, filtros y paginación |
| `test_concurrency.py` | Carreras: altas duplicadas, último owner, logins, TOTP, borrados |
| `test_leaks.py` | Hashes/secretos en salidas, eco en 422, errores sin trazas, `/metrics` |
| `test_transforms_launch.py` | F2: `POST /api/graphs/{id}/runs`: límites, ids de entidad (IDOR, duplicados, enormes), transform inexistente/desactivado/no aplicable, settings, JSON roto o profundo, campos extra, concurrencia |
| `test_transforms_perms.py` | F2: lanzar, leer y cancelar ejecuciones según rol (viewer, auditor, no miembro, otro caso, sin sesión), 404 vs 403 |
| `test_transforms_ws.py` | F2: WebSocket `/api/ws/runs/{id}`: sin cookie, Origin ajeno o ausente, otro caso, flujo `snapshot` y fin |
| `test_transforms_legal.py` | F2-10: base jurídica (caso cerrado, revisión vencida) y su auditoría; disclaimer (428, una vez por usuario, auditado) |
| `test_transforms_cancel.py` | F2-05: cancelar dos veces, una terminada, carreras concurrentes, borrar un caso con ejecución activa |
| `test_transforms_admin.py` | F2-14/F2-07: rutas de admin por rol, validación de ajustes (rangos, tipos, atomicidad), paquetes, cuotas por usuario |
| `test_transforms_apikeys.py` | F2-14/F2-08: claves de API: el secreto nunca vuelve (respuestas, errores 422, auditoría), validación, `/api/me/*` aislado por usuario |
| `test_transforms_audit.py` | F2-15: cada ejecución deja usuario, caso, transform, versión y entidad; los rechazos no dejan `transform.run` |
| `test_prefs.py` | F3b-01: `GET/PUT /api/graphs/{id}/prefs`: 401/403/404 (IDOR), roles (viewer y auditor guardan lo suyo), aislamiento por usuario y grafo, sustitución total, última escritura gana, carreras de PUT, sin auditoría ni operaciones |
| `test_prefs_limits.py` | F3b-01: límites (50 filtros, 20 vistas, nombres 0/1/80/81, umbral 4/5/500/501, `ungrouped` 1000/1001 y 200/201), tipos estrictos, campos extra sin eco, 64 KiB y 128 KiB (413), profundidad 32 (422), JSON roto |
| `test_search.py` | F3b-02: `GET /api/search`: longitud de `q` (2/3/200/201 tras recortar), NUL, `%` `_` `\\` literales, inyección, valor/propiedades, forma y orden de resultados, Unicode |
| `test_search_scope.py` | F3b-02: solo casos abiertos y miembro (admin incluido), caso cerrado/archivado/borrado, fugas entre usuarios, tope de 50 y `truncated` |
| `test_search_audit.py` | F3b-02: `search.global` por búsqueda (q, results, cases), 429 en la 31.ª, límite por usuario, atómico bajo concurrencia |
| `test_imports_perms.py` | F4a: permisos de subir y exportar (viewer, auditor, case-viewer, ajeno 404, sin sesión, sin CSRF), IDOR de `/api/imports/{id}` (status, start, cancel, preview), base jurídica (cerrado, revisión vencida, cierre entre subir y empezar) y plantillas (aislamiento, límite 50, malformadas) |
| `test_imports_hostile.py` | F4a-06: ZIP bomba, rutas `..`/absolutas/`\\`, symlink, 10.001 ficheros, cifrado; DTD, XXE y billion laughs en GraphML, `.mtgx` y `.xlsx`; CSV con 1.001 columnas, celda de 32.769, NUL y BOM raros; `.rastro` con hash cambiado, versión desconocida, JSON profundo, tipos desconocidos |
| `test_imports_limits.py` | F4a-06: 50 MiB exactos vs +1 (413), chunked, `Content-Length` mentiroso, vacío, nombres de fichero, 5 subidas simultáneas (una 201), start dos veces, start tras cancelar, cancelar en marcha, auditoría `graph.import` |
| `test_imports_mapping.py` | F4a-04: 40 mapeos malformados en `start`, cuerpos no JSON, 64 KiB, tipo desconocido, filas inválidas (tope 100), fusión, cupo de 100.000 entidades, hojas XLSX |
| `test_imports_export.py` | F4a-01/02/03/07: neutralización de fórmulas CSV, ida y vuelta `.rastro`/CSV/GraphML, cabeceras y `Content-Disposition` hostil, SHA-256, auditoría `graph.export`/`graph.import`, rango `seq_from..seq_to` |
| `test_ratelimit.py` | Límite por par (usuario, IP) y por IP (se ejecutan siempre al final) |

## Pruebas de transforms (F2)

Escritas solo desde `docs/api/F2.md`, `docs/REQUIREMENTS.md` (F2-01…F2-15), `SYSTEM_DESIGN.md` y `ARCHITECTURE.md`. Usan transforms reales del paquete core (`core.dns.domain_to_ipv4` sobre `example.com`, `core.rdap.domain` para `personal_data`), pero solo miran la API y los estados: valen aunque el worker no tenga red (si una ejecución tiene que acabar, esperan con timeout y aceptan `done` o `error`).

```bash
# Desde la raíz del repo; la API de compose no publica el puerto 8000: usa la IP del contenedor
# (docker inspect rastro-api-1 --format '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}').
set -a; . ./.env; set +a
export RASTRO_TEST_BASE_URL=http://<ip-del-contenedor-api>:8000
export RASTRO_TEST_ADMIN_USER="$RASTRO_BOOTSTRAP_ADMIN_USER" RASTRO_TEST_ADMIN_PASSWORD="$RASTRO_BOOTSTRAP_ADMIN_PASSWORD"
# RASTRO_TEST_ORIGIN (por defecto https://localhost) debe coincidir con RASTRO_PUBLIC_URL (WebSocket).
uv run --with pytest --with httpx --with pyotp --with anyio --with websockets \
  pytest apps/api/tests_adversarial/test_transforms_*.py -q 2>&1 | grep -vi "password\|cookie"
```

- Necesitan además `websockets` (cliente WebSocket síncrono).
- Cada prueba crea su propio caso, grafo y tres entidades (`transform_fixtures.py`), cancela sus ejecuciones al acabar y borra el caso. Las pruebas de administración devuelven a su valor por defecto el transform `core.dns.domain_to_ns`, el paquete `core` y las claves de la primera fuente de `/api/me/api-key-sources`.
- El disclaimer es por usuario y persiste entre pruebas: las que necesitan ver el 428 usan un usuario nuevo.
- `transform_fixtures.py` cierra el keep-alive a 1 s y reintenta una vez ante un reset de conexión (los 5 s de uvicorn y los `sleep` de los WebSocket lo provocaban).
- Interpretaciones del contrato que pueden ser matices y no fallos: el código de cancelar (200 o 202), el orden validación/permiso (se exige 404/403 antes que 422), «Origin ausente» como rechazo, la revisión «de hoy» como no vencida, y los códigos WebSocket 4401/4403/4404 frente a un 403 de handshake.

## Notas operativas

- Las pruebas crean usuarios y casos con nombres aleatorios (repetibles); los casos se borran al terminar. Los usuarios y la auditoría quedan (no se pueden borrar).
- **Límite de intentos (10 fallos/5 min por par usuario-IP y por IP; desde la auditoría de seguridad del 17/12/2026 ya no hay bloqueo global por usuario):** `login(..., xff="<ip>")` fija la IP de una serie de intentos; `test_ratelimit.py` lo usa para comprobar el bloqueo del par. los logins fallidos envían un `X-Forwarded-For` aleatorio por si la API confía en él. Si no confía, todos cuentan contra la misma IP: una prueba que reciba un 429 inesperado se salta (`skip`) y `test_ratelimit.py` bloquea la IP 5 min al final. Espera 5 min o reinicia Redis entre ejecuciones completas.
- Los usuarios de cada rol (analyst, analyst2, viewer, auditor) se crean y abren sesión al inicio, antes de cualquier fallo.
- El flag `Secure` impide que un cliente httpx con cookie jar reenvíe la cookie por http, así que las pruebas gestionan la cookie `rastro_session` a mano.
- Las pruebas TOTP usan la ventana siguiente para evitar el código ya gastado al activar el MFA; si hace falta esperan al cambio de ventana (hasta 30 s).
- Antes de cada pasada completa conviene vaciar la base de Redis de pruebas (`redis-cli -n 2 flushdb`).
- Algunas aserciones son de interpretación estricta del contrato y pueden ser hallazgos menores: degradar al último owner (409), `setup` de MFA con MFA activo, valores de `X-Rastro-CSRF` distintos de «1».

## Pruebas de importar y exportar (F4a)

Escritas solo desde `docs/REQUIREMENTS.md` (F4a-01…07), `docs/api/F4a.md` y el plan interno de F4a §1.4–1.5. Fabrican ellas mismas los ficheros hostiles (`import_helpers.py`) y sondean `GET /api/imports/{id}` (el worker debe estar en marcha). Usan la IP del contenedor de la API como en F2 (`RASTRO_TEST_BASE_URL`). Necesitan 30-60 s por fichero (la de 50 MiB y la de 250 MiB descomprimidos son las más lentas).

```bash
uv run --with pytest --with httpx --with pyotp --with anyio pytest apps/api/tests_adversarial/test_imports_*.py -q
```
| `test_reports_perms.py` | F4b-03/05: informes e imagen por rol (viewer y auditor: imagen sí, informe 403), IDOR del estado y del fichero, admin, descarga única (también con 8 a la vez), 409 antes de terminar, base jurídica, auditoría con SHA-256 |
| `test_reports_limits.py` | F4b-05: tope de 2.000 (grafo y selección), ids ajenos o vacíos, tipos y campos extra, 413 con y sin Content-Length, uno a la vez por usuario (también con POST simultáneos) |
| `test_reports_png.py` | F4b-06: PNG del navegador (falso, roto, bombas, 8.000 px y 20 MiB exactos) y anuncio de imagen estricto |
| `test_reports_hostile.py` | F4b-04/06: HTML, CSS, `file://`, URLs internas, controles y textos largos en valores, propiedades, notas, enlaces y caso: salen como texto en PDF y DOCX, sin ninguna petición; marca por página e idioma; selección |
| `test_reports_hostile_png.py` | F4b-06: ataques a `image_png` (formatos, bombas, chunks de texto y datos tras IEND, tipos JSON) |

## Pruebas de MCP, tokens y aprobaciones (F7)

Escritas a ciegas desde `docs/REQUIREMENTS.md` (F7-01…F7-19), `docs/api/F7.md`, `docs/api/F7-mcp.md`, `SYSTEM_DESIGN.md` §2.14 y `F7-PLAN.md` §1 y §6, sin mirar la implementación. Hablan con la API REST (cookie + CSRF) y con `/mcp` por JSON-RPC sobre Streamable HTTP con httpx (`f7_helpers.py`), con `Authorization: Bearer`.

| Fichero | Área |
|---|---|
| `test_f7_auth_tokens.py` | F7-01/04/05: formato y alta de tokens (nombre, alcance, caducidad, tope de 10, carreras), re-autenticación, 401 idéntico para formatos malos (truncado, otro prefijo, Unicode, enorme), token como cookie/query/otra cabecera, token en `/api/*`, sesión web en `/mcp`, `Origin` y `Host` ajenos |
| `test_f7_auth_revoke.py` | F7-02/03/16: revocar (dueño, admin, ajeno), revocación por cambio de contraseña, desactivar, cambio de rol y MFA, permisos por llamada, `last_used_at`, el token nunca en listas ni auditoría |
| `test_f7_approvals.py` | F7-08…13/17: aprobación automática o pendiente, aprobar la de otro (404), con Bearer, sin CSRF, carreras (una sola ejecución), 409 tras rechazar/revocar, base jurídica y `agent_access` entre proponer y aprobar, topes de 5/20 pendientes, avisos |
| `test_f7_tools.py` | F7-06/15/17: las 12 herramientas con entradas límite, campos de más o de menos, tipos, NUL, JSON-RPC roto o profundo, datos no fiables bajo `untrusted`, control, cortes de 2.000, cursores (manipulados, de otro token o herramienta), paginación completa |
| `test_f7_tools_write.py` | F7-03/07/17/18: alcance `read` en escrituras, `agent_access` apagado, no miembro, viewer, `add_entities` (500/501, atómico, `op_id`), `add_link` entre grafos, `annotate` (añade, tope), `export_graph` (formatos, sha256, 1 MiB) |
| `test_f7_limits_secrets.py` | F7-14/16/17: 60/min y 20 de escritura/min por token, 30/min de búsqueda, bloqueo por IP (`ip_lockout`, al final), tamaño de respuesta, `agent.call` por llamada sin valores, claves centinela (usuario y organización), errores sin eco ni trazas |

```bash
# El MCP tiene que estar encendido: RASTRO_MCP_ENABLED=true en el despliegue (con false, /mcp da 404).
# La API valida `Host` contra RASTRO_PUBLIC_URL: las pruebas lo mandan solo (RASTRO_TEST_ORIGIN, o RASTRO_TEST_MCP_HOST si el host público lleva puerto).
uv run --with pytest --with httpx --with pyotp --with anyio pytest apps/api/tests_adversarial/test_f7_*.py -q
```

- Cada prueba crea su propio usuario (tope de tokens, de pendientes y de búsquedas por usuario) y su caso con `agent_access` encendido; los casos se borran al acabar. Son lentas (límites de 60/min, bloqueo por IP, espera de 429).
- Los fallos de autenticación de las pruebas cuentan contra el límite de 10/min por IP: cada petición lleva un `X-Forwarded-For` aleatorio y, si la API no se fía, `f7_helpers.mcp_http` los espacia y reintenta tras un 429 (usa `Retry-After`).
- Las pruebas de aprobaciones descubren transforms con `list_transforms` (uno con `personal_data` y uno sin motivos); si no hay, se saltan. Las machines, la clave centinela de usuario/organización, el cambio de contraseña, `PATCH` de fecha de revisión y el cierre del caso usan rutas que el contrato F7 no fija: si no existen, la prueba se salta.
- Interpretaciones que pueden ser matices y no fallos: el orden entre `scope_insufficient`/`agent_access_disabled`/`not_found` y la validación; `invalid_input` frente a un error JSON-RPC en entradas rotas; quitar también los controles C1 (0x80-0x9F); `status` 422 o 200 en el filtro de admin; que las rechazadas por tope sigan contando para el 60/min.
