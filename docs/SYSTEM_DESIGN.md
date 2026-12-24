# Diseño del sistema de Rastro

Versión 0.1 · 17/12/2026 · Alcance: MVP (F0–F2). Requisitos en [REQUIREMENTS.md](REQUIREMENTS.md) y estructura del código en [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Vista general

```
Navegador (React + sigma v4)
   │  HTTPS (REST)            │  WebSocket (operaciones y resultados)
   ▼                          ▼
 caddy (TLS, cabeceras) ──► api (FastAPI) ──► PostgreSQL 16
                               │   ▲
                       arq jobs│   │eventos (Redis pub/sub)
                               ▼   │
                             Redis 7 ◄── worker (arq) ──► fuentes externas
                                                          (DNS, RDAP, crt.sh, InternetDB, RIPEstat)
```

- **api:** autenticación, RBAC, casos, grafos, registro de operaciones, catálogo de tipos y transforms, encolado y WebSocket.
- **worker:** ejecuta transforms cargados desde los paquetes y publica los resultados en Redis.
- **web:** SPA que mantiene una copia local del grafo (graphology) y la dibuja con sigma v4.

## 2. Flujos principales

### 2.1 Login
1. El usuario envía usuario y contraseña. **Antes** de mirar la BD, la API cuenta el intento en Redis (INCR atómico) contra dos contadores: el del par (usuario, IP) y el de la IP (las IPv6 por su /64). Si el valor devuelto pasa de 10 en 5 min, responde 429. Así nadie puede bloquear una cuenta para todos, y una ráfaga simultánea no se cuela entre comprobar y contar.
2. La API verifica Argon2id en un hilo aparte, como mucho 4 a la vez, sin bloquear el event loop.
3. Si falla, se audita `auth.login_failed`. El actor es el usuario si existe y `unknown` si no: el texto recibido no se guarda.
4. Si tiene MFA y falta el código, se devuelve `mfa_required` y se audita `auth.login_mfa_required` con la IP. El intento no cuenta como fallo.
5. El código TOTP tiene su propio contador por usuario: 5 fallos bloquean ese paso 15 min y se audita `auth.mfa_failed`. Activar el MFA comparte ese límite y audita sus fallos como `auth.mfa_enable_failed`. Un código válido se marca como usado en su ventana.
6. Se crea una sesión nueva: cookie `HttpOnly`, `Secure`, `SameSite=Strict` y id rotado. Un login correcto pone a cero el par y devuelve la plaza de la IP. Toda petición que cambia estado lleva la cabecera `X-Rastro-CSRF: 1`.
7. Se audita `auth.login` (sin la contraseña).

### 2.1.1 Sesiones
- Viven en Redis: la cookie lleva un token aleatorio y Redis guarda su SHA-256 con `user_id` y `created`.
- Caducan a las 12 h sin uso (deslizante) y, como mucho, a los 7 días de crearse (`RASTRO_SESSION_MAX_AGE`), aunque se usen sin parar.
- Cada usuario tiene una marca `valid_after:<id>` en Redis, sin caducidad. Una sesión con `created` anterior a la marca no vale. Cambiar la contraseña, activar el MFA, cambiar el rol, desactivar al usuario y `reset-mfa` mueven la marca. Esto no depende de ningún índice que pueda caducar.
- Versión de credenciales (`users.credential_version`, `core/auth/credentials.py`; F3 y F4 del escaneo CLAUDE-SECURITY-20261222-003033): los mismos hechos que mueven la marca la suben con un `UPDATE … RETURNING` en la transacción del cambio. La sesión guarda (`cv`) la versión leída en el login con el hash y el MFA verificados, y `deps.session_user` (rutas y WebSocket) la rechaza si ya no coincide. Cierra la carrera de un login que leyó la contraseña o el MFA viejos y crea su sesión después de la marca. Las sesiones anteriores a la columna cuentan como versión 0.
- Al cambiar la contraseña se conserva la sesión actual: se renueva con un `created` posterior a la marca y la versión nueva.
- El índice `usidx:<id>` (ordenado por fecha) limita a 20 las sesiones de un usuario: al crear una se podan las que ya no existen y se cierran las más antiguas. También sirve para borrar las claves al cerrar todas, como limpieza.

### 2.1.2 Re-autenticación
- Cambiar la contraseña y empezar a activar el MFA (`mfa/setup`) piden la contraseña actual. Así, quien robe una sesión no puede atar su propio TOTP.
- Los fallos se auditan (`auth.reauth_failed`) y comparten un límite por usuario: 5 en 5 min. El 5.º cierra la sesión que lo intenta y, hasta que pase la ventana, la respuesta es 429. Cada intento se cuenta antes de verificar; para que varias re-autenticaciones correctas a la vez no llenen el contador, las de un mismo usuario se atienden de una en una (cerrojo `pg_advisory_xact_lock`).
- Si alguien pierde su TOTP o un tercero lo ató a su cuenta, un operador lo borra con `python -m rastro_api.cli reset-mfa <usuario>`, que además cierra sus sesiones.

### 2.2 Crear caso y grafo
1. Formulario con finalidad, base jurídica (y texto de ponderación si es interés legítimo), retención y revisión.
2. La API valida y crea `case` y un `graph` inicial. Se añaden dos entradas de auditoría.

### 2.3 Editar el grafo (registro de operaciones)
1. El cliente genera la operación (`op_id` UUIDv7, `type`, `payload`, `base_version`).
   - Las que **no pueden provocar fusión** (`move`, `update_entity` de nota, bookmark, peso, overlays o estilo, `delete`, `add_link` manual) se **aplican en local** de forma optimista.
   - Las que **crean entidades o cambian su valor o tipo** (`add_entities`, pegado, editar el valor) se pintan al momento **como provisionales** (estilo atenuado), sin fusionar. Cuando llega la respuesta del servidor, que es la única implementación de la fusión, las provisionales se **sustituyen** por el resultado: las que se fusionaron desaparecen y la selección se traslada a la entidad resultante usando el mapa `id provisional → id definitivo` que devuelve el servidor. Ver [ADR 0002](adr/0002-fusion-solo-en-servidor.md).
2. La envía en lote con `POST /api/graphs/{id}/ops` (en F1; el WebSocket para difundir llega en F2). La API, en una transacción con el grafo bloqueado (`SELECT … FOR UPDATE`):
   - comprueba el permiso;
   - si hay operaciones posteriores a `base_version` que no son de esta petición, responde 409 con ellas. El cliente deshace sus operaciones pendientes, aplica las del servidor y vuelve a aplicar y enviar las suyas (rebase). Si una ya no es válida, por ejemplo porque edita una entidad borrada, se descarta y se avisa;
   - si no, carga solo lo que el lote necesita (las candidatas a fusión de todas las altas en una consulta), ejecuta las operaciones en memoria en orden, todo o nada (422 con `loc: ["ops", i, …]`), comprueba las cuotas, escribe `entities` y `links` **aplicando los `effects` calculados**, añade cada operación a `graph_ops` con `seq` consecutivos y pone `graphs.version` al último. Se audita `graph.ops`.
3. `op_id` es idempotente: si llega repetida, se responde con la confirmación original (sus `effects` y su `seq`), también con una `base_version` antigua. Solo para la misma clase de autor (`author_kind`): un `op_id` que ya aplicó otra da 422 `op_id_taken`, para que un editor no plante los `op_id` predecibles (uuid5 del id de la ejecución) de una machine o un transform (pista del escaneo de F8).
4. Los `move` se agrupan en el cliente (debounce de 500 ms por nodo) y se envían como una operación con varias posiciones.
5. **Deshacer** genera la operación inversa a partir de los `before` de los `effects` (no borra del registro). Rehacer vuelve a aplicar la operación original. `restore` no fusiona, para que deshacer deje el grafo como estaba, y solo recrea estados que el registro del grafo conoce (`before` de `entity_delete`, `link_delete` y `link_upsert`): el servidor toma de ellos autor, fechas, valor, `count` y extremos, y rechaza con 422 `not_restorable` lo que no coincide (F1-09, F1.md §3.1).
6. `GET /state` y `GET /ops?since=` leen versión y datos en una sola sentencia SQL, así que son coherentes aunque otro escriba a la vez. El JSON de `/state` lo construye Postgres y, si pasa de 128 MiB, responde 413 `graph_too_large`. `GET /ops` pagina también por bytes (16 MiB), con `more` en la respuesta, y el 409 corta igual. En `POST /ops`, los relanzados del lote se acotan por su peso (entre 4 y 50; más, 422 `batch_too_complex`) y cada intento corre en un hilo. `display_overrides` admite 16 KiB y las propiedades de un enlace 64 KiB (422 `too_large`, en bytes UTF-8). Escaneo de F8: el resultado de una fusión cumple los mismos topes de propiedades (100 y 64 KiB); cada intento cuenta los bytes de JSON que mide al validar (256 MiB por petición, sumados entre intentos; más, `batch_too_complex`), y cambiar solo peso, nota o similares no revalida las propiedades ni un enlace repetido sin propiedades vuelve a medir las suyas; los `effects` de una petición tienen tope de 64 MiB (422 `effects_too_large`; la purga, autor `system`, no), el reenvío de `op_id` conocidos 80 MiB medidos en PostgreSQL (422 `replay_too_large`) y `restore` lee del registro solo los 50 estados más recientes de cada id que no exista, con 64 MiB en total (422 `restore_too_large`). El `op_id` repetido se busca en tiempo lineal antes del cerrojo y `find_link` no ordena los enlaces del origen. Pasada dirigida: cada candidata con el mismo `value_norm` que se recorre cuenta 128 bytes en ese presupuesto (ficheros con el mismo nombre y distinto sha256 hacían el lote cuadrático), y una procedencia sin nada nuevo no se copia en cada alta repetida.

### 2.4 Pegar texto
El cliente recorre las expresiones `regex_detect` del catálogo, ordenadas de más específica a más general (el orden lo define el YAML con `detect_priority`: **se prueba primero el número más alto**, así que una URL (90) va antes que un email (88), un hash SHA-256 (75) y un dominio (30). Dos tipos detectables no pueden repetir prioridad). Los de tipos de paquetes instalados no se evalúan en el hilo de la interfaz (ver §5: worker con presupuesto de 2 s). Crea las entidades en una sola operación por lotes `add_entities` y las pinta como provisionales. El servidor aplica la fusión y devuelve el resultado, que sustituye a las provisionales.

### 2.5 Ejecutar un transform (cadena Domain → IP → AS)
1. Clic derecho, elegir transform y límite. El cliente llama a `POST /runs` con las entidades, el transform y los settings.
2. La API comprueba permisos (escritura en el caso), que el transform esté activo y aplique al tipo de cada entidad, los settings, el límite (12, 50, 256, 1000 o 10 000), el disclaimer aceptado (una vez por usuario, transform y texto, auditado; 428 si falta), `personal_data` frente a la base jurídica del caso (403 `legal_basis_required`, auditado), la clave de API (409 si falta; con `optional_api_key` no se exige y el worker la usa si la hay) y la cuota del usuario (429). Antes de la cuota se comprueba que los jobs en cola y en marcha del usuario (últimas 24 h) no pasen de 2.000 con los nuevos (429 `too_many_pending_jobs`). Un setting `admin_only` que traiga un usuario no admin da 403 `admin_only_setting`. Crea `transform_runs` (estado `queued`) y un `transform_jobs` por entidad, audita `transform.run` y encola un job arq por entidad, con el id del job como id de arq.
3. El worker consulta la caché (PostgreSQL, TTL 24 h por defecto) por (transform, versión, tipo y valor exacto de la entidad, hash canónico de todas sus propiedades, hash de settings, caso; las propiedades entran porque transforms como GLEIF, SEC o Nominatim consultan por LEI, CIK o coordenadas): la caché es por caso y no se comparte entre casos. Si acierta, devuelve el resultado guardado y lo marca como `cached`.
4. Si no acierta, ejecuta el transform con su `TransformContext`. El cliente HTTP aplica la protección SSRF, el rate limit y los reintentos. `ctx.raw()` calcula el SHA-256 y, si el caso conserva evidencias, guarda la respuesta comprimida.
   Transforms activos (F6-07): la web del objetivo sigue las redirecciones a mano (como mucho 5) y, antes de cada salto, consulta `robots.txt` de ese host con las reglas de la RFC 9309 (la regla más larga gana; si empatan, la que permite; `*` y `$`; un 4xx cuenta como permitido y un 5xx o fallo de red también, con aviso), así que no llega a pedir una página prohibida. El cliente saliente admite `follow_redirects=False` y `read_at_most`, que deja de leer pasado ese tamaño: la página se lee hasta 2 MiB y el favicon hasta 256 KiB, sin descargar el resto. El texto de elementos distintos se separa para no pegar correos. Lo que va en `<script>`, `<style>`, `<noscript>`, `<template>` o comentarios no cuenta como contacto publicado.
5. Antes de aplicar, el worker comprueba cada resultado contra su tipo del catálogo (`check_value` y `check_properties`, los mismos del motor) y descarta con aviso en el registro del job los que el grafo rechazaría (un TXT en blanco, un valor de más de 2.048 caracteres, una propiedad que no cumple su validación); el límite cuenta solo los válidos. Como el alta es todo o nada, uno malo, que suele publicar el investigado, ya no tumba el job entero. El worker aplica cada lote con el motor de operaciones (`add_entities` y `add_links`, autor `transform:{id}@{versión}`, fusión en el servidor) y escribe la `provenance` en la misma transacción. La procedencia de una entidad o enlace es una lista de registros (con id); el motor guarda como mucho 1.000 por objeto (los más recientes; todos siguen en la tabla `provenance`). Primero añade las entidades y después los enlaces, para no unir una entidad consigo misma cuando un resultado se funde con la entrada. Así se **enriquece la propia entidad** (F6-02): un transform que devuelve el tipo y el valor de la entrada, como `core.phone.parse`, le suma propiedades y procedencia sin crear nada nuevo ni moverla. La procedencia no lleva settings `admin_only` en `parameters` (el resolvedor DoH del admin puede llevar credenciales) y el `source_url` de una consulta por resolvedor se reduce a `esquema://host`. Después publica los efectos en el canal Redis `run:{run_id}:events` y la API los retransmite por `GET /api/ws/runs/{id}` (cookie de sesión y `Origin` del sitio; primero un `snapshot` del estado y luego `job`, `log`, `progress`, `ops` y `done`). Como mucho 32 conexiones por usuario (cierre 4429) y 512 por proceso (4503), con arrendamientos en Redis de 90 s. Cada 10 s se reautoriza (sesión, usuario activo y pertenencia al caso; cierre 4401 o 4404) sin alargar la sesión ([ADR 0004](adr/0004-el-worker-aplica-resultados.md)).
6. El cliente inserta según llegan. El panel de salida muestra el progreso, los logs y los errores.
7. Cancelar pone una marca en Redis, cancela los jobs aún en cola y los quita también de la cola de arq (entrada y ficha); borrar un grafo o un caso hace lo mismo con sus jobs en cola, para que el tope de jobs pendientes (que cuenta en la BD) no se evada dejando entradas huérfanas en Redis (F13, F24). El worker la vigila mientras corre el transform (cancelación cooperativa, `ctx.cancelled()`) y no aplica lo que devuelva. Al vencer el timeout, el job termina con error sin afectar a los demás del lote.

   Reparto del worker (auditoría F6, F38, F39, F14, F27; decidido por Claude; revisable). Un usuario tiene en marcha a la vez, como mucho, 3 jobs de transform (de los 10 huecos del worker): al empezar un job, el worker toma un cerrojo por usuario, cuenta sus jobs «en curso» de los últimos 30 min y, si ya son 3, lo devuelve a la cola con una espera de 15 a 30 s (`arq.Retry`; `run_transform` admite 5.000 intentos) y pasan los de otros usuarios. arq no guarda el resultado de ningún job (`keep_result = 0`): nada lo lee, el estado vive en la BD, y guardarlo llenaba el Redis de 200 MB. La posición de los resultados (`fan_positions`) usa una rejilla de celdas de `MIN_GAP`, de modo que cada hueco mira solo las celdas vecinas; desde F6b-2 también salta un hueco cuya etiqueta (a la derecha del icono) pisaría la de otra entidad: a menos de `LABEL_BAND` (40) de altura y `LABEL_WIDTH` (260) de ancho, porque el lienzo ocultaba una de las dos; tiene en cuenta como mucho las 5.000 entidades más cercanas a la entrada y se calcula en un hilo, no en el bucle de eventos del worker. Al empezar cada job el worker vuelve a comprobar que su autor sigue activo y puede escribir en el caso (pudo desactivarse o perder el rol mientras esperaba en la cola); si no, el job acaba en `error` sin llamar a la fuente. Un transform `personal_data` vuelve a comprobar también la base jurídica (F2-10: caso abierto y revisión no vencida), por si el caso se cerró o venció mientras esperaba (también los pasos de machine, que corren por el mismo job): el job acaba en `error` con `error_code` `legal_basis_required`, sin ninguna petición a la fuente, y se audita `transform.rejected` como al lanzar (`details.stage = "worker"`). Cancelar o borrar quita los jobs de la cola de arq después de confirmar la BD; si Redis falla en ese paso se registra y no se devuelve un 500. Las evidencias de un `.rastro` importado se comprimen en un hilo.

### 2.5.1 Límites del cliente saliente y de los transforms web (F6, correcciones de seguridad · lote b)
Decidido por Claude; revisable.
- **Redirecciones (F2):** `SafeClient` las sigue él mismo (httpx no las sigue). El cuerpo de un salto 3xx **no se lee**: se cierra la conexión. Tope de saltos = `max_redirects`; cada salto pasa por el anzuelo SSRF.
- **Descompresión (F12):** se leen los bytes crudos y se descomprimen a trozos de 64 KiB como mucho (`decompress(data, max_length)`), contando contra `max_bytes` cada trozo. Solo `gzip` y `deflate` (`Accept-Encoding: gzip, deflate`); una sola codificación: `br`, `zstd`, desconocidas o varias apiladas dan `httpx.DecodingError`. Se acota el **trabajo**, no solo la salida (auditoría 22/12, F1 y F4): los bytes crudos y la salida de cada etapa gastan de un presupuesto de 4 veces el límite efectivo (`max_bytes` o `read_at_most`) más 256 KiB, y pasarlo da `httpx.DecodingError`; así, los bloques deflate vacíos o un servidor que no para de mandar no leen sin fin. Los datos tras el final del flujo comprimido también dan `httpx.DecodingError`, y el bucle cede al event loop cada 8 trozos para que salten los plazos.
- **Rate limit (F50):** la espera de una reserva está acotada por `RATE_MAX_WAIT` (120 s); si el hueco queda más lejos, `RateLimitBusy` y no se toma ficha (no hay deuda). Una espera cancelada o vencida devuelve su ficha.
- **robots.txt (F4, F6, F26):** se lee hasta 512 KiB y se analiza una vez por texto (caché). Una regla se guarda **una vez** por grupo (no por agente); máximo 20 `user-agent` por grupo, 1000 en todo el fichero y 10 000 reglas; patrón ≤ 1024 caracteres; la ruta que se compara ≤ 2048. Cada `allowed()` tiene un presupuesto de coste (20 M): lo que no cabe se ignora.
- **Páginas (F22, F25, F49):** el `charset=` del sitio solo se usa si está en una lista (UTF-8/16, ISO-8859-x, cp125x, KOI8, GBK, Big5, Shift_JIS, EUC…); si no (punycode, idna, utf-7, unicode-escape…) se lee como UTF-8. Un host de más de 253 caracteres o con una etiqueta de más de 63 se descarta antes de codificarlo a IDNA. Wayback omite las URL archivadas de más de 2048 caracteres (con aviso) en lugar de fallar el lote.
- **Texto en la base de datos (F40, F46):** los sustitutos UTF-16 sueltos de los resultados, de los mensajes de error y de los eventos pasan a U+FFFD antes de llegar a Postgres o Redis, y cualquier excepción inesperada al aplicar cierra el job en `error`: nunca se queda en `running`.
- **`RASTRO_EGRESS_ALLOW` (F23):** solo se aplica al cliente de los transforms de servidores remotos y TRX y a los que declaran `needs_egress=True` en `@transform`. Los transforms del núcleo con URL del usuario (`core.web.page`, `core.web.contacts`…) conservan el bloqueo de redes privadas. Un paquete que declara `needs_egress` lo hace con el visto bueno del admin que lo instala.

### 2.6 Analizar el grafo (F3a)

Todo ocurre en el navegador, sobre el modelo que ya tiene el cliente: el servidor no cambia.

1. **Seleccionar, buscar, filtrar, camino.** Funciones puras sobre las entidades y enlaces cargados (BFS para el camino, índice de relaciones por dirección). El resultado es una selección nueva o un *resaltado* (estado de la vista, `useViewStore`).
2. **Ocultar y aislar.** También estado de la vista: sigma lo aplica con los estados `isHidden`/`isMarked`. No crea operaciones, no se guarda y se pierde al recargar o cambiar de grafo.
3. **Distribuir.** Se toma lo visible (o la selección de 2 o más) sin las fijadas, se calcula en un Web Worker con el tamaño del lienzo (la distribución separa los nodos para que al encuadrar se lean todas las etiquetas: cuenta el tamaño de icono de «Ver por» y deja libre abajo la franja de la leyenda más alta, abierta o no; en las de capas se prueban las dos direcciones ya separadas y gana la que deja leer más) y, al volver, las posiciones que cambian se envían como operaciones `move` de hasta 5.000 posiciones, todas en un mismo `submit`: un solo deshacer. Si el grafo cambió mientras tanto, se aplica sobre el estado actual (lo que ya no está se ignora).

### 2.7 Búsqueda global (F3b)

`GET /api/search` busca en las entidades de los casos abiertos de los que el usuario es miembro (también un admin: si
no es miembro, no ve nada). Usa el índice trigram `ix_entities_value_norm_trgm` y, en las propiedades, una subcadena
sobre los grafos ya autorizados. Cada búsqueda queda en la auditoría (`search.global`: texto, número de resultados y
casos tocados), porque consultar varios casos a la vez es un tratamiento que el RGPD pide justificar. Límite de 30 por
minuto y usuario en Redis, como el del login. Contrato en `docs/api/F3b.md`.

### 2.8 Importar y exportar (F4a)

Exportar (`GET /api/graphs/{id}/export`) estima antes con SQL el tamaño del estado y después la BD mide el JSON ya construido, con su escapado (más de 24 MiB, 413 `export_too_large`; F5 del 24/12/2026), admite dos exportaciones a la vez por proceso y una por usuario (429 `export_busy`; así uno solo no ocupa los huecos de todos, F47), genera el fichero en un hilo de la API con el estado del grafo (pendiente en F8: en un proceso hijo que se pueda matar) y lo audita
(`graph.export`, con SHA-256). Importar: el navegador sube el fichero en crudo, la API lo guarda en `import_jobs` y,
si pide mapeo (CSV/XLSX, `.mtgx`), devuelve la vista previa (el `.mtgx` en streaming y con tope; 2 a la vez como mucho, 429 `preview_busy`); con el mapeo, el worker (`run_import`; cuota de 1 hueco por usuario de los 2 del worker, cerrojo en Redis `imports:slots:user:<id>`, que el worker suelta al arrancar con los de `imports:slots`; antes de aplicar vuelve a comprobar que el autor sigue activo con escritura en el caso, y la API limita por usuario a 3 importaciones en cola o en marcha y 200 MiB guardados, S5e; topes decididos por Claude; revisables) lo analiza con el
plugin del formato en un proceso hijo con plazo y tope de memoria (F8-07, ver «Worker» más abajo), valida y aplica todo con `submit_ops` en una transacción, y lo audita (`graph.import`, con formato, SHA-256, bytes y recuentos, sin el nombre del fichero; `graph.import_failed` con el motivo, y de un `FormatError` solo su código, porque su texto puede citar el fichero: la auditoría sobrevive a la purga). El
navegador consulta el estado, coloca las entidades nuevas (layout orgánico solo de ellas, a la derecha de lo que
había y con las etiquetas separadas; sus movimientos no entran en deshacer, modo `quiet` del motor), encuadra todo y
apila en deshacer la inversa de las operaciones que ocupó. Un `.rastro` limita `manifest.json` (8 MiB) y `graph.json` (64 MiB) antes de leerlos y deduplica las referencias de procedencia (100 por objeto, 100.000 por importación y 16 MiB de JSON en total, contando cada referencia aparte), limita `entities-schema.yaml` a 1 MiB, lo lee con `rastro_sdk.safe_yaml` (sin alias ni claves repetidas; si no, se ignora con un aviso; la exportación no escribe alias; escaneo de F8, F27) y `graph.json` a 2 millones de `[` y `{`; las evidencias comparten el presupuesto único del ZIP (200 MiB en el hijo; el worker solo admite 64 MiB de evidencias, ver «Worker»). Exige base jurídica
válida en el caso, como un transform: al subir (otra vez bajo el cerrojo del grafo, tras recibir el cuerpo), al repetir la vista previa (403 `legal_basis_required`, 409 `case_purged`), al empezar y al ejecutar. La exportación GraphML escribe el XML sobre la marcha, sin construir un árbol en memoria (pasada dirigida de F8). Contrato en `docs/api/F4a.md`; decisiones en ADR 0010 y 0011.


**Topes de la importación (auditoría F6 · lote a; «Decidido por Claude; revisable»).**
- **ZIP** (`safe_guard`, `safe_io.open_zip`): antes de que `zipfile` cree un `ZipInfo` por registro se lee el EOCD (y el ZIP64) y se rechaza si declara más de `zip_max_files` entradas o un directorio central de más de `zip_max_files` KiB (`zip_too_many`). Solo se admiten los métodos STORED y DEFLATED (`zip_method`): BZIP2 y LZMA se expanden sin tope por lectura.
- **XML** (`parse_xml`, partes de XLSX, vista previa de `.mtgx`): se mide antes de construir nada el número de marcas `<` (1.000.000), el de `=` como cota de atributos (2.000.000) y los `=` entre dos `<` seguidos, es decir, por etiqueta (10.000); `xml_too_big`. En XLSX, las hojas (que openpyxl lee en streaming) admiten 12 millones de marcas pero no más de 16.384 celdas por fila (`too_many_columns`) ni 1.048.576 filas; el resto de partes (cadenas compartidas, estilos), el tope normal.
- **CSV**: una línea con más de `max_columns × 100` separadores se rechaza antes de que `csv` cree su lista de campos.
- **GraphML y `.mtgx`**: los datos de cada nodo se leen con un recorrido acotado (6 niveles, sin entrar en nodos, enlaces ni grafos anidados), así que el coste es lineal aunque se aniden nodos.
- **Saneado de propiedades** (`build`): más de 1.000 claves en bruto por entidad o enlace se salta (`too_many_properties`) sin sanear; el saneado es lineal (un solo conjunto de nombres y un contador por nombre base) y `build` corre en un hilo, no en el bucle de eventos del worker.
- **Reparto entre usuarios** (`core/imports/limits.py`, 429 `import_busy`): una vista previa viva por usuario, 2 subidas a la vez por usuario que juntas no reservan más de un fichero entero (`RASTRO_IMPORT_MAX_BYTES`; escaneo de F8, F7), presupuesto de bytes en vuelo de 2 × `RASTRO_IMPORT_MAX_BYTES` (se reserva el `Content-Length`, o el tope entero si no viene), plazo para recibir el cuerpo de `RASTRO_IMPORT_UPLOAD_SECONDS` (300 s; si no, 408 `upload_too_slow`) sin transacción abierta mientras llega, 3 importaciones sin terminar (`awaiting_mapping`) por usuario y 3 en cola o en marcha, que se cuentan también al empezar una con mapeo (F17), todo bajo el bloqueo de su fila. Los contadores son del proceso de la API. El 409 `import_running` solo da el id de la otra importación a su dueño o a un administrador (F22).
- **Vista previa en un proceso hijo** (escaneo de F8, F6): la de la subida y la de `POST /api/imports/{id}/preview` corren en `parse_child` (modo `preview`, `parse_run.preview_isolated`) con plazo de 30 s, `RLIMIT_AS` `RASTRO_IMPORT_PREVIEW_MEM_MB` (256 MiB) y 4 MiB de salida: si se pasa, el hijo muere y la subida da 422 (`preview_timeout` o `unreadable` con el motivo), sin tocar la memoria de la API. La de XLSX descomprime como mucho 64 MiB (F33). La vista previa repetida lee el fichero sin bloquear la fila, suelta la conexión mientras dura y solo al guardar la hoja bloquea y comprueba que sigue esperando mapeo (F14).
- **Worker, análisis en un proceso aparte** (F8-07, F8-PLAN D4): el importador corre en un proceso hijo (`core/imports/parse_child.py`, lanzado por `parse_run.parse_isolated` con `core/childproc.py`, el mismo patrón que los conjuntos de datos) con plazo de reloj `RASTRO_IMPORT_PARSE_SECONDS` (120 s), `RLIMIT_AS` `RASTRO_IMPORT_PARSE_MEM_MB` (1024 MiB; 512 en Docker Compose), `RLIMIT_CPU` de respaldo y `RLIMIT_FSIZE` sobre su salida (`parse_run.output_cap`: lo que admite el padre, unos 214 MiB, no un múltiplo de la subida). El padre (el worker, compartido) corta en cuanto lo leído pasa de un presupuesto (`parse_wire`, escaneo de F8, F1 y F27): 100.000 entidades y 200.000 enlaces, 1 MiB por línea, 128 MiB de texto en total, 2,5 millones de elementos (cada objeto, propiedad con lo anidado, procedencia, aviso o fila saltada), 64 MiB de evidencias (el tope de la exportación) y 2.000 tipos; los nombres de propiedad repetidos se comparten. Al pasarlo, la importación termina en `error` con el motivo. Recibe el trabajo en una línea JSON y el fichero por la entrada estándar y devuelve el `ParsedGraph` en JSON Lines (`parse_wire.py`; nunca pickle; evidencias en base64), que el padre lee en un hilo y valida campo a campo. Al vencer el plazo, al cancelar la importación o al pasar un tope, el hijo se mata y la importación termina en `error` con «El fichero tarda demasiado en leerse» o «El fichero necesita demasiada memoria para leerse» (auditado `graph.import_failed`); un `FormatError` llega con su código y mensaje, como antes, y un fallo inesperado solo con el tipo de la excepción. Todos los hijos (importación, vista previa, conjuntos de datos y `urls_for_day`) arrancan con un entorno mínimo (`childproc.child_env`: `PATH`, `HOME`, idioma, zona horaria, `TMPDIR` y `PYTHONPATH`; nunca `RASTRO_MASTER_KEY` ni las URL de la BD y de Redis) y reservan su `RLIMIT_AS` de un presupuesto de 640 MiB por proceso (`childproc.BUDGET`): si no cabe, esperan turno fuera de su plazo; uno que pide más que el total corre solo. En el worker de 1 GiB quedan unos 384 MiB para el propio worker (pasada dirigida de F8). Temporales en una carpeta propia dentro de `RASTRO_DATASET_TMP_DIR`, borrada siempre; las que deja un worker muerto a mitad se borran al empezar la siguiente importación, pasadas 6 h sin cambios (`core/tmpsweep.py`; igual las `rastro-ds-*` de los conjuntos de datos). El hueco de importación se suelta cuando el hijo está muerto, y con `MAX_PARALLEL` análisis vivos no se arranca otro (se aplaza); `build`, en su hilo, cuenta igual: si arq cancela la importación durante `build`, el hueco sigue cogido hasta que el hilo acaba.
- **Procedencia importada**: lo que trae un `.rastro` se conserva pero no como registro del servidor. Cada registro entra con el actor, la fecha, el transform y el hash de la importación (quien subió el fichero), con `source_name` precedido de «Declarado en el fichero importado: » y lo que dice el fichero en `parameters.declared_in_file` (texto, nunca resuelto a un usuario local).

### 2.9 Imagen e informes (F4b)

**Memoria de la API (auditoría F6, F15 y F35; decidido por Claude; revisable).** `GET /api/graphs/{id}/state` (hasta 128 MiB por respuesta) admite dos a la vez por proceso y una por usuario; sin hueco tras 3 s, 429 `state_busy`. `POST /api/graphs/{id}/reports` comprueba el rol global antes de leer el cuerpo (403), lo lee con un plazo de 60 s (408 `body_timeout`) y admite dos a la vez por proceso y una por usuario (429 `report_busy`, tras 3 s de espera). Los huecos son de `core/slots.py` (`UserSlots`). **Presupuesto común (F12, escaneo del 24/12/2026):** los 512 MiB de la API se reparten en 128 de base, 256 de fondo común (`core/membudget.py`, `POOL`) y 128 para subidas (2 × 50 MiB) y vistas previas (2 hilos, con tope propio). `/state` reserva del fondo 128 MiB (`STATE_MAX_BYTES`) y una exportación su peor caso: 5 × 24 MiB (`EXPORT_MAX_STATE_BYTES`) = 120 MiB, más 3 × 24 MiB (`MAX_EVIDENCE_BYTES`) = 72 MiB con evidencias (16 MiB comprimidas como mucho); sin sitio, 429 `state_busy` o `export_busy`. Así `/state` y una exportación caben a la vez (248 MiB) y una con evidencias cabe sola (192 MiB), y la suma nunca pasa de 512. La web reintenta un `state_busy` tras 1, 2 y 4 s (abrir el grafo en dos pestañas) antes de mostrar el error.

**Imagen.** La dibuja el navegador (`features/imageexport/`): `collect.ts` lee de sigma lo visible (lo oculto,
filtrado o plegado en una colección se queda fuera) con la cámara del usuario («lo que se ve») o con la de reposo
(«grafo entero», sin mover la del usuario); `scene.ts` lo encuadra y escala (PNG a 2×, como mucho 8.000 px por lado;
etiquetas hasta 2.000 entidades); `svg.ts` y `png.ts` (Canvas 2D aparte, no WebGL) la pintan. Leyenda opcional: la del
«Ver por» activo o los tipos presentes. Antes de descargar se anuncia en `POST /api/graphs/{id}/image-exports`
(`graph.export_image`); si falla, no hay descarga. Un SVG con más de 5.000 entidades visibles no se ofrece.

**Informe.** `POST /api/graphs/{id}/reports` comprueba, por este orden, rol (`analyst`/`admin`), base jurídica, que no haya
ya un informe en marcha (409 `report_running`, antes de descodificar) y el tope de 2.000 entidades; luego descodifica la
imagen (Pillow, en un hilo y de una en una; 20 MiB, 8.000 px por lado y 16 Mpx) y deja el pedido en `report_jobs`. El worker
(`run_report`) vuelve a comprobar base jurídica y tope, reúne los datos (`core/reports/gather.py`, la misma consulta que la
exportación) y compone el documento en un proceso hijo (`python -m rastro_worker.report_child`) con la memoria limitada
(`RASTRO_REPORT_MEM_MB`, 768 por defecto) y el entorno mínimo de `childproc.child_env` más `RASTRO_PLUGINS_DIR`
y `RASTRO_REPORT_MEM_MB` (sin secretos; no lee `get_settings()`): se mata al vencer los 300 s, al cancelar o al fallar, y el job pasa a error solo
con el hijo muerto. Un informe a la vez por worker. El worker lee por SQL solo las entidades del alcance, los enlaces entre ellas y su procedencia, y comprueba el tope de 2.000 entidades y un presupuesto de 64 MiB de JSON estimado por SQL (`estimate_report_bytes`; `report_too_large`) antes de cargar nada; el padre serializa para el hijo solo con el turno y suelta los datos al hacerlo (una sola copia a la vez); esperar turno de render tiene tope (300 s). Un informe o importación cancelados pasan a error, y al arrancar el worker pasa a error los que quedaron en curso (supone un solo worker por despliegue). El fichero se descarga una vez (`GET /api/reports/{id}/file`, auditado
como `graph.report` con su SHA-256) y se borra; a las 24 h se borra lo que quede. Contrato en `docs/api/F4b.md`;
decisión en ADR 0012.

### 2.10 Transforms remotos (F6 · E3)
1. Un `admin` da de alta el servidor (`/api/admin/remote-servers`, [API](api/F6.md)): nombre, URL y token, que se
   cifra con la clave maestra (como las claves de API) y no vuelve a salir. «Leer manifiesto» pide `GET /manifest`
   con el token por el cliente con protección SSRF, lo valida ([protocolo](api/remotos.md)) y guarda solo los
   transforms aceptados; los rechazados quedan como avisos en `manifest_error`. Si la lectura falla, se conserva el
   manifiesto anterior.
2. La API no registra los remotos al arrancar: en cada lista y lanzamiento suma al registro local los transforms de
   los servidores activos con manifiesto (`with_remotes`), como `remote.<servidor>.<id>`. Desde ahí siguen el mismo
   camino que un local (§2.5): activación y ajustes del admin, base jurídica, cuotas y límite.
3. El worker resuelve el transform igual, por job, y descifra solo el token de ese servidor. Su `func` hace
   `POST /run/{id}` con la entidad, los ajustes, el límite y `case_id_hash` (HMAC-SHA256 del id del caso con una
   clave derivada de la maestra, para que el servidor agrupe por caso sin conocerlo), por el mismo cliente con
   protección SSRF (5 MiB como mucho, sin fuentes simuladas).
4. La respuesta se valida (Pydantic): tipos entre los `outputs` declarados, valor y propiedades dentro de los topes
   del grafo; lo demás se descarta con aviso y lo que pase del límite también. Los `messages` van al registro del
   job. Un 401 se explica como token rechazado; otro error, con su texto (500 caracteres). El token se tacha de todo
   lo que sale. Lo válido se aplica con la caché (1 h por defecto), la fusión y la procedencia de §2.5 (fuente
   «Remoto: <servidor>», URL `/run/{id}`).

### 2.11 Servidores TRX (F6 · E4)
Compatibilidad con el protocolo XML TRX, detrás de la misma interfaz que los remotos de §2.10 (un `RemoteSpec` con
otra `func`). Solo compatibilidad de protocolo: no se usa ningún fichero, icono, texto ni nombre de la marca; los
nombres de elemento y de tipo del formato de cable solo aparecen dentro del adaptador y sus pruebas.

1. Un `admin` da de alta el servidor con `kind: "trx"`, URL y token opcional (muchos servidores TRX no tienen). TRX no
   tiene listado estándar: el admin escribe la lista de transforms (`PUT …/transforms`, [API](api/F6.md)) con los
   campos del manifiesto más `trx_name`; se valida con las mismas reglas y se guarda en `manifest` con la misma forma.
   A diferencia del manifiesto leído, la lista la escribe una persona: un error la rechaza entera, con los motivos.
2. «Probar» solo comprueba que la URL base responde (`GET`): lanzar un transform de prueba tendría efectos (consultas
   a terceros) que nadie ha pedido.
3. El worker resuelve el transform como en §2.10. Su `func` (`trx_run.py`) traduce la entidad de entrada al tipo TRX,
   construye la petición con `xml.etree` y hace `POST <url>/run/<trx_name>` por el cliente con protección SSRF
   (5 MiB como mucho). Sin token no manda `Authorization`. No se manda `case_id_hash`: TRX no tiene ese campo.
4. La respuesta se lee **solo** con `defusedxml` (sin DTD, entidades ni referencias externas), tras comprobar el
   tamaño y antes de recorrerla se comprueba la profundidad (32 niveles). `DisplayInformation` e iconos se ignoran.
   La etiqueta del enlace sale del campo de etiqueta de enlace TRX; el resto de campos son propiedades. Después se
   valida con los mismos helpers que `rastro-remote/1` (tipos entre los `outputs`, topes del grafo, límite).
5. Mensajes: `Inform` → info, `PartialError` → aviso, `Debug` → depuración; `FatalError` y el mensaje de excepción TRX
   hacen fallar el job con su texto (sin el token, ≤ 500 caracteres).

**Equivalencias de tipos (`trx_types.py`).** Tabla «tipo TRX X» ↔ `rastro.X` para los tipos comunes que existen en
`plugins/core`: AS, Alias, Banner, Company, DNSName, Device, Document, Domain, EmailAddress, File, Hash, IPv4Address,
IPv6Address, Image, Location, MXRecord, NSRecord, Netblock, Organization, Person, PhoneNumber, Phrase, Port, Service,
URL y Website. Al salir, además, los subtipos sin tipo TRX propio: hashes MD5/SHA-1/SHA-256 → Hash, Username → Alias,
Computer y MobilePhone → Device, Address y Country → Location.
- **Entrante sin equivalencia** (o con equivalencia fuera del catálogo): Frase con la propiedad `trx_type` = tipo
  original. Como cualquier resultado, solo se acepta si `rastro.Phrase` está entre los `outputs` declarados.
- **Saliente sin equivalencia:** se manda como la Frase de TRX con el campo `rastro_type` = tipo de Rastro. Motivo:
  casi todos los servidores TRX aceptan una frase y el campo les deja distinguir; inventar un tipo TRX que el
  servidor no declara haría fallar la petición sin explicación.

### 2.12 Paquetes instalables (F6 · E5)
Un paquete que se instala desde Administración es **solo declarativo**: tipos de entidad, iconos y declaraciones de
servidores remotos. Nunca código: ejecutar Python subido por la web daría ejecución remota a quien suba el fichero.
El código sigue entrando como carpeta en `plugins/` al desplegar. API en [api/F6.md §6](api/F6.md).

1. **Entrada.** `POST /api/admin/packages` (multipart: `file`, `sig` opcional, `accept_terms`, `allow_unsigned`) o
   `POST /api/admin/packages/from-url` (`url`, `sig_url` opcional), que descarga por el cliente con protección SSRF.
   El cuerpo se lee con tope (`RASTRO_PACKAGE_MAX_BYTES` + 64 KiB) antes de partir el multipart.
2. **Firma.** Ed25519 sobre el SHA-256 de los bytes del zip, en un fichero aparte (base64 o 64 bytes en bruto),
   contra `RASTRO_PACKAGE_TRUSTED_KEYS`. Sin firma solo con «Instalar sin firma»; una firma presente que no vale,
   nunca. Se comprueba primero: no se abre un zip con una firma mala.
3. **Zip.** `rastro_sdk.package_archive.read_package`: `safe_io.open_zip` con topes propios (200 ficheros, 20 MiB,
   proporción 100), lista blanca de rutas, nada que sea otro archivo comprimido, YAML sin alias y SVG con
   `svg_bytes_problems`. Admite una carpeta raíz única (`acme-1.0.0/package.yaml`).
4. **Identidad y términos.** Id no reservado ni del núcleo; tipos `<paquete>.<Tipo>`; `disclaimer` y licencias de
   `sources` aceptados.
5. **Con la generación bloqueada** (`UPDATE catalog_state … RETURNING`, que pone en fila instalaciones y
   desinstalaciones): que no esté instalado, que el catálogo resultante (núcleo + instalados + el nuevo) valide y
   que sus servidores remotos valgan. Se guardan el paquete, sus ficheros y sus servidores (sin token) y se audita,
   todo en una transacción.
6. **Recarga.** Esta instancia recarga en el acto; las demás API y el worker, cuando ven otra generación.

**Recarga en caliente.** `CatalogRuntime` (API en `app.state`, worker en `ctx`) mira la generación como mucho cada
`RASTRO_CATALOG_CHECK_SECONDS` (2 s): un middleware antes de cada petición `/api/*` y el worker al empezar cada job.
Si cambió, lee los paquetes de la BD, los copia a una carpeta temporal, carga el catálogo con el cargador de
siempre (las mismas validaciones que `core`), deja los iconos en memoria y borra la carpeta. El registro de
transforms locales no se vuelve a importar (`with_catalog`): un paquete instalable no trae código.

**Carrera con lo que está en marcha.** Toda escritura en un grafo (`submit_ops`: ediciones, transforms e
importaciones) lee la generación con `FOR SHARE` en su transacción. Si no es la del catálogo con el que validó, lanza
`CatalogChanged`: la API recarga y reintenta una vez; un transform recarga, descarta los resultados de tipos que ya no
existen (con aviso) y aplica el resto; una importación falla pidiendo relanzarla. El bloqueo compartido dura hasta
el commit, así que una desinstalación (que bloquea la fila en exclusiva y luego cuenta entidades) o ve las entidades
nuevas y se niega, o el lote ve la generación nueva. Un job sigue con el transform que tomó al empezar.

**Desinstalar.** Con la generación bloqueada, cuenta las entidades de sus tipos en todos los grafos (409 con el
número si hay); si no hay, borra el paquete (sus ficheros en cascada) y sus servidores remotos.

**Actualizar.** No hay actualización en sitio: se desinstala y se instala la versión nueva (lo que exige que no haya
entidades de sus tipos). Motivo: una actualización que quite tipos en uso o cambie servidores con token necesita
reglas propias; se deja para cuando haga falta.

### 2.13 Machines (F5, plan interno de F5, ADR 0013)

Decidido por Claude; revisable. API en `docs/api/F5.md` (E3).

**Origen de las machines.** El registro (`core/machines/registry.py`) junta tres fuentes:
- `plugins/*/machines/*.yaml`, al arrancar;
- los paquetes instalados, recargados con la generación del catálogo;
- las machines propias de la BD (`machines`).

Cada machine se valida con el mismo cargador y validador del SDK. Su disponibilidad se calcula contra el registro de
transforms habilitados.

Concreción de E3 (decidido por Claude; revisable):
- el registro lee las de disco al arrancar y relee las de los paquetes instalados cuando cambia la generación del
  catálogo (`CatalogRuntime.installed`, sin los paquetes rotos); una machine de paquete que no carga se salta y se
  registra. La disponibilidad no se guarda: se calcula en cada consulta (`core/machines/validation.py`);
- el `id` del YAML de una machine propia es opcional y se ignora (su ref es siempre `custom.<uuid>`); «Duplicar»
  quita la línea del `id` y conserva el resto del texto. `custom` es un id de paquete reservado;
- borrar una machine propia borra también sus activaciones de triggers; sus programaciones quedan detenidas con
  `machine_missing` y aviso (`schedule_fire.stop_for_machine`); las ejecuciones en marcha siguen con su definición
  congelada;
- instalar un paquete valida sus machines con el catálogo resultante y los transforms en uso, en un hilo
  (`asyncio.to_thread`, como `/api/machines/validate`), con 64 machines por paquete como mucho (422
  `package_invalid`) y 422 `package_machine_invalid` con los problemas por fichero. Desinstalarlo las quita; sus programaciones quedan
  detenidas por E6 (`machine_missing`).

**Lanzar** (`POST /api/graphs/{id}/machine-runs`):
1. Comprueba escritura en el caso, base jurídica, que la machine esté disponible, que las entradas sean del grafo y
   de su tipo, los disclaimers y que no haya otra ejecución activa del usuario en el grafo. Si el cliente manda la
   huella que revisó (`definition_sha256` del detalle) y ya no es la actual, `409 machine_changed`: la confirmación
   y los disclaimers aceptados eran para otra versión (hallazgo F13 del 21/12/2026).
2. Congela la definición (JSON y SHA-256) en `machine_runs`, apunta las entradas en `machine_run_entities` (con el
   conjunto de trabajo inicial) y audita `machine.run`.
3. Encola `advance_machine`.

**Avanzar** (`advance_machine`, worker):
1. Bloquea la fila (`FOR UPDATE`). Si el estado no es `queued` o `running`, o el `step_seq` del job no es el actual,
   no hace nada: así es idempotente.
2. Comprueba los topes y el plazo. Vuelve a comprobar el autor (activo, escritura y base jurídica).
3. Ejecuta el paso:
   - `run` y `parallel` crean ejecuciones de transform con `origin` (`machine_run_id`, paso) y las encolan; el paso
     queda «en curso»;
   - `filter`, `select` y `bookmark` se resuelven en la misma transacción (con `submit_ops`, autor `machine:<ref>`,
     `author_kind = machine`);
   - `delete_unselected` hace un `delete` de C \ W y guarda su intervalo de operaciones;
   - `prompt_user` y la confirmación implícita pasan a `waiting_user` con `prompt_id` y plazo;
   - `wait` fija `resume_at`.
4. Publica el evento en `machine_run:<id>:events`.

**Al terminar una ejecución hija** (`finish()` de `execute.py`):
- antes, al aplicar los resultados, cada job apunta en `machine_run_entities` los ids que tocó y si los creó
  (`id_map.merged = false`), en la misma transacción;
- cuando la ejecución hija cierra, si es la última del paso, se encola `advance_machine` con el id `mr:<id>:<step_seq>`;
- cada job aplicado publica `ops_hint` en el canal de la machine, y la web hace `refresh()` como mucho una vez por
  segundo.

**Barrido** (`machine_tick`, cron de arq cada 15 s, `pg_try_advisory_lock`): continúa ejecuciones con todos los hijos
terminados y sin avance encolado, reanuda las esperas cumplidas, cancela las preguntas caducadas, cierra las que
pasan de 24 h, reintenta `waiting_capacity` y llama a `triggers_tick` y `schedule_tick`.

**Recuperación.** Al arrancar, el worker pasa a error los jobs de transform «en curso» (un worker por despliegue): sus
ejecuciones cierran y la machine sigue.

**Pausa, reanudar, cancelar y responder.** Son peticiones a la API que exigen escritura en el caso:
- pausar marca `pause_requested` y el avance no empieza el siguiente paso;
- reanudar vuelve a comprobar y encola;
- cancelar usa `cancel_run` en cada hija, quita sus jobs de arq y cierra en `cancelled`;
- responder comprueba el `prompt_id` y el plazo y encola.

Concreción de E4 (decidido por Claude; revisable):
- **Motor puro.** `core/machines/engine.py`: `step(state, event) -> (state, actions)`, sin E/S ni reloj. Eventos:
  `Advance` (con `perm` del autor y si quedan hijas), `StepDone` (tamaño de S), `StepFailed`, `CapacityFull`,
  `Pause`, `Resume`, `Cancel`, `Answer` y `Tick`. Acciones: `StartStep`, `FinishStep`, `Ask`, `Emit`,
  `CancelChildren`, `Enqueue` y `Failed`. Un control que el estado no admite lanza `Rejected` (409). El adaptador
  (`advance.py`) bloquea la fila, aplica los eventos que devuelven los ejecutores y guarda el estado en una sola
  transacción; tras el `commit` publica, encola los jobs de las hijas, quita de arq los cancelados y encola el avance.
- **Estado «paso en curso»**: una fila de `machine_run_steps` con `seq = step_seq` y `status = running` (`run`,
  `parallel`, `wait` y `prompt_user`). `filter`, `select`, `bookmark` y `delete_unselected` acaban en el mismo
  avance, que sigue con el paso siguiente. `parallel` escribe una fila por rama (`path` `i.j`).
- **Pausa** en `queued`, `running` o `waiting_user` marca `pause_requested` (actúa antes del paso siguiente); en
  `waiting_capacity` es inmediata; en `paused` o un estado final, 409. Reanudar antes de que la pausa actúe solo
  retira la marca.
- **Preguntas.** `prompt_id` es `<step_seq>.<índice>`; la implícita (antes de un paso con clave o datos personales)
  no crea fila de paso y caduca a 1 h. Las dos avisan al autor (`prompt_pending`), y un error, `machine_failed`
  (fila en `notifications`; el webhook es de E6).
- **Alcance.** `machine_run_entities` lleva `step_seq` = último paso que devolvió la entidad; una fila recién
  apuntada por un job tiene `ws_gen = -1` hasta que su paso cierra. `created` solo se vuelve verdadero (OR).
- **Paso `run` sin `limit`**: 12, como `POST /api/graphs/{id}/runs`. Un paso con más entradas aplicables que el
  tope de jobs pendientes del usuario (2.000) termina en `max_jobs` en vez de esperar para siempre en
  `waiting_capacity`. Lo que `create_run` rechaza a mitad de la ejecución es su error: `transform_unavailable`,
  `quota_exceeded`, `api_key_missing` o `legal_basis_required`.
- **Reparto entre usuarios (S5c)**: `launch` rechaza con 429 `machine_runs_limit` al usuario con 5 ejecuciones activas (cerrojo consultivo por usuario hasta el `commit`); `set_trigger`, con 429 `trigger_limit` a 50 activaciones por usuario (también al tomar una fila de otra persona) o 20 por grafo, y a más de 200 filas por grafo; canonicaliza la referencia propia (`custom.<uuid>`) antes de bloquear y buscar, y al activar compara la `definition_sha256` revisada con la actual (`409 machine_changed`). El alta o la reactivación de una programación se rechaza con 429 `schedule_limit` a 200 activas por usuario (cerrojo consultivo por usuario hasta el `commit`); el alta y el `PATCH` aceptan la huella revisada (`definition_sha256`) y responden 409 `machine_changed` si ya no es la actual (hallazgos F10 y F14 del 21/12/2026). La primera operación de un barrido de triggers se evalúa entera aunque pase del presupuesto, pero el tope vuelve para las siguientes. El barrido de programaciones elige las vencidas con `row_number()` por dueño (`PER_OWNER` = 10; nuevas antes que las que reintentan, luego por antigüedad) y las ordena por turno (lote de 100); el de triggers toma 200 filas (`SWEEP_BATCH`) por orden (grafo, machine) con un cursor en Redis (`trigger_sweep_cursor`) y retoma ahí. Un rechazo `machine_runs_limit` al disparar una programación se reintenta como `machine_run_active`. Decidido por Claude; revisable.
- **Ids de job** de `advance_machine` (arq no encola dos veces el mismo id mientras exista): `mr:<id>:<seq>` al
  lanzar, reanudar y responder; `mr:<id>:<seq>t` del barrido; `mr:<id>:<seq>:<hex de la hija>` al terminar cada
  hija, para que dos hijas que acaban a la vez no se pisen.
- **Barrido**: cron de arq en los segundos múltiplos de `RASTRO_MACHINE_TICK_SECONDS` (si es ≥ 60, en minutos),
  también al arrancar, con `pg_try_advisory_lock` en una conexión propia; salta las filas bloqueadas
  (`SKIP LOCKED`).

**Triggers** (`triggers_tick`). Por cada fila activa de `graph_triggers`, con el interruptor global encendido:
1. lee `graph_ops` desde `cursor_seq`, en páginas de 1.000;
2. toma las entidades creadas (`id_map.merged = false` de `add_entities`);
3. calcula su profundidad: 0 si la operación no es de un transform; si no, el `trigger_depth` de la ejecución que la
   creó (el `_provenance` de la propia operación), que ya es la profundidad de su entrada + 1 si la lanzó un
   trigger y 0 si no;
4. descarta las de profundidad ≥ 3, las creadas por ejecuciones del propio trigger y las que no cumplen `when`;
5. consume el tope por hora del grafo (Lua, como las cuotas);
6. crea una ejecución por trigger y profundidad (≤ 1.000 entradas) como quien lo activó;
7. avanza el cursor en la misma transacción.

Un cursor más de 24 h atrasado salta a lo más reciente, con aviso.

Concreción de E5 (decidido por Claude; revisable):
- `core/machines/trigger_fire.py` procesa una fila con `FOR UPDATE SKIP LOCKED`, cada una en su transacción; el worker
  encola los jobs tras confirmar. Quien lo activó se comprueba en cada barrido (activo y con escritura): si no, la
  fila se desactiva con `access_lost`, auditado y con aviso. Una machine que ya no existe, `machine_missing`.
- Sin base jurídica, con la machine no disponible o sin la confirmación que ahora pide, no dispara y el cursor
  avanza (no se acumula trabajo). Cada `create_run` va en un `SAVEPOINT`: lo que rechace se salta.
- Sin auto-disparo por machine: `transform_runs.trigger_ref` guarda el `machine_ref` (100 caracteres), así que un
  trigger tampoco dispara sobre lo que crearon los otros triggers de su misma machine.
- Interruptor global: se lee en cada barrido (variable y `machine_settings`), sin reiniciar. Apagado, nada dispara ni
  avanza y se apunta `machine_triggers:off_since` en Redis (también al apagarlo desde la API). Al encender, cada
  trigger descarta lo anterior a la última hora y avisa (`trigger_skipped`, `resumed`).
- Tope por hora: contador `trigger_rate:<grafo>:<hora UTC>`; lo que no cabe se salta. `trigger.throttled` y el aviso
  `trigger_throttled`, una vez por hora y grafo (`trigger_throttled:<grafo>`, `SET NX EX 3600`).
- Como mucho 100 páginas de 20 operaciones (2.000 operaciones) por trigger y barrido, y se para al reunir 20.000
  entidades nuevas (memoria acotada: una página a la vez; el cursor llega solo hasta lo leído). La página solo trae
  los `seq`; las altas (`id` del `id_map` no fundido y `run_id` del primer `_provenance` de su elemento) se sacan en
  la BD (`trigger_scan._NEW_SQL`, con `jsonb_array_elements`): ni `payload` ni `effects` enteros llegan al worker
  (auditoría 21/12, F4).
- Las vistas de las entidades nuevas se leen por tandas (`ViewWindow`, `core/machines/view_batches.py`: 4 MiB de JSON
  de propiedades o 500 entidades, medidos con `octet_length` en la BD) y como mucho 128 MiB por barrido; si la tanda
  siguiente no cabe, se corta en esa operación como con el presupuesto de nodos (`trigger.props_budget` en el log;
  la primera operación se lee entera).
- Pasos de machine (auditoría 21/12, F2): `scope.views` ya no lee `properties` (`run`, `parallel`, `bookmark`);
  `filter`/`select` filtran primero por tipo y bookmark y, si hay `where`, leen las propiedades de las que quedan por
  tandas (las mismas de 4 MiB o 500), con un tope de 128 MiB por paso medido antes de leer nada (`props_too_large`).
  El peor caso de memoria de una tanda es unas 20 veces su JSON (~80 MiB), lejos del 1 GB del worker.
- Presupuesto de evaluación compartido (`core/machines/expr_budget.py`): 1.000.000 de nodos por paso `filter`/`select`
  (`expr_cost` si se pasa) y 1.000.000 por barrido de trigger (al agotarse, se corta entre operaciones: el cursor queda antes de la primera sin evaluar y el resto va en el barrido siguiente, sin perder entidades; la primera operación se evalúa entera para garantizar avance; aviso en el log); el bucle cede cada 256
  evaluaciones. Decidido por Claude; revisable. Las operaciones de texto cuestan
  según sus operandos (1 por cada 1.024 caracteres comparados en el peor caso; hallazgo F9 del 21/12/2026), así que
  el presupuesto también acota el tiempo de las búsquedas de subcadena.

**Programación** (`schedule_tick`, E6; lógica en `core/machines/{schedule,schedule_fire,diff}.py`). Reloj
inyectable (`ctx["clock"]`); todo en UTC.
1. Cierra las ejecuciones programadas terminadas (`done`, `diff IS NULL`), cada una con su fila bloqueada:
   - lo producido es S (también lo fundido con una entidad que ya estaba) que sigue en el grafo, menos las entradas;
   - diff contra la última `done` de la misma programación; es línea base (sin marcas) si no hay ninguna o si
     cambiaron la machine o las entradas (`inputs_sha`);
   - marca `watch_status` (`new`/`gone`) y `watch_seen_at` con `update_entity` de autor `machine:<ref>` sobre las
     propiedades actuales (una entidad que no admite la marca se salta); nunca borra;
   - trabajo acotado (hallazgo F12 del 21/12/2026): una marca que pasaría de 100 propiedades o de 64 KiB se salta
     sin enviarla; un lote rechazado quita la operación que señala el error (o se parte si no señala ninguna); cada
     cierre hace como mucho `diff.MAX_SUBMITS_PER_CLOSE` (64) envíos de operaciones y el barrido deja de cerrar al
     gastar `TICK_SUBMITS` (256): las demás esperan al siguiente, sin retener el barrido de todos;
   - guarda `{new, gone, produced, baseline, inputs_sha, unmarked}` en `machine_runs.diff` y, si hubo cambios, avisa
     por los canales de la programación (`schedule_diff`).
2. Con las programaciones encendidas (variable y `machine_settings`), toma las vencidas (`enabled`,
   `next_run_at <= ahora`, como mucho 100, `FOR UPDATE SKIP LOCKED`, una transacción cada una):
   - se detiene con aviso (`enabled = false`, `stopped_reason`) si la base jurídica venció (con la fecha del reloj),
     el autor perdió la escritura, o `launch` rechaza por machine ausente (`machine_missing`), no disponible,
     entradas (`input_missing`) o un disclaimer nuevo (`disclaimer_required`);
   - si la huella de la definición (`core/machines/fingerprint.py`, SHA-256 de la definición congelada) ya no es
     la guardada al confirmar, quita `confirmed`, audita `schedule.machine_changed` y avisa una vez
     (`schedule_machine_changed`); una fila sin huella la adopta (hallazgos F2 y F16 del 21/12/2026);
   - lanza como en «Lanzar», con origen `schedule`, la confirmación guardada, la huella comprobada (si cambia entre
     medias, reintenta en el barrido siguiente) y `cache_not_before` = final de la ejecución anterior de la
     programación;
   - si el autor ya tiene otra activa en el grafo (programada o manual), pone `retry_until = ahora + 1 h` y
     reintenta en cada barrido; pasado el plazo la salta (`schedule_skipped`, auditado `schedule.skipped`);
   - calcula el siguiente `next_run_at` con el cron y la zona después de ahora: las ejecuciones perdidas (worker
     parado, interruptor apagado) se juntan en una.

**Avisos** (`core/machines/notify.py`). Interfaz de canales: `in_app` (fila en `notifications`, para el autor de
la programación) y `webhook` (job de arq `deliver_webhook`, `rastro_worker/webhook_job.py`, encolado tras confirmar):
- envía con `SafeClient` y `allow = RASTRO_EGRESS_ALLOW`, sin seguir redirecciones y sin reintentos propios;
- 10 s por lectura y 15 s en total por intento (`asyncio.timeout`; «tiempo agotado»), 3 reintentos (30 s, 2 min y 10 min), cada uno un job aplazado con id `wh:<entrega>:<intento>`;
- cuerpo `{event, schedule_id, machine_run_id, graph_id, machine_ref, counts: {new, gone, produced}, reason,
  links: {run, graph}, at}` (JSON compacto, claves ordenadas), firmado con HMAC-SHA256 (clave: el secreto en
  UTF-8) sobre `"<timestamp>.<cuerpo>"`;
- la última entrega queda en la fila (`last_status`, `last_error` corto sin la URL, `last_at`); no se audita.

El correo queda pendiente, como un canal más en un plugin posterior.

### 2.14 Servidor MCP (F7, plan interno de F7, ADR 0014)

Decidido por Claude; revisable.

1. **Token.** En «Mi cuenta», el usuario crea un token (`POST /api/me/agent-tokens` con nombre, alcance, caducidad y su
   contraseña). La API genera `rst_pat_…` (256 bits), guarda su SHA-256 y lo devuelve una sola vez.
2. **Conexión.** El cliente (Claude Code, o Claude Desktop con `mcp-remote`) llama a `https://<host>/mcp` con
   `Authorization: Bearer`. Caddy lo pasa a la API, que monta `rastro_mcp` (Streamable HTTP sin estado, JSON). El
   middleware `BearerAuth` ignora las cookies, comprueba `Host` y `Origin`, cuenta los fallos por IP, busca el token por
   su hash (vigente, sin revocar, de un usuario activo y posterior a `valid_after:<uid>`), aplica los límites del token
   y pone en el contexto el `Principal` y el actor de auditoría.
3. **Lectura.** Cada herramienta refresca el catálogo, comprueba permisos como su ruta REST (`load_case`,
   `load_graph`), llama al servicio del núcleo, marca los datos de entidades como `untrusted`, corta la respuesta a
   256 KiB y audita `agent.call` (y la acción de dominio, como agente).
4. **Escritura.** `add_entities`, `add_link` y `annotate` (F7 · E5, `tools_write.py`) bloquean el grafo, leen su
   versión y llaman a `submit_ops` con autor `agent:<usuario>` y `author_kind = agent`, en una sola operación (todo o
   nada; `op_id` idempotente). Solo añaden: `annotate` agrega la nota al final con el prefijo `[agente] `. Un cambio de
   catálogo o un conflicto se reintentan hasta 3 veces (`version_conflict`). Auditan `graph.ops` como agente.
   Las entidades que añade el agente **no disparan triggers** (`trigger_scan` ignora `author_kind = agent`; F10, auditoría
   22/12); las que crea un transform lanzado desde una solicitud aprobada sí.
   `export_graph` (`tools_run.py`) llama a `export_service.export_graph` y devuelve el fichero como recurso embebido
   (texto o base64) si cabe en 1 MiB; si no, `export_too_large` (la exportación ya quedó auditada).
5. **Proponer.** Solo en casos con `agent_access` encendido (desactivado por defecto; lo enciende el dueño del caso,
   auditado `case.agent_access_changed`; si no, `agent_access_disabled`). `run_transform` y `run_machine` crean una fila en `agent_requests` con los parámetros congelados y la
   comprobación en seco de `create_run` o `launch`. Si no pide aprobación (F7-PLAN §1.4), nace `approved` (`auto`) y se
   crea la ejecución, cuyos jobs se encolan **después** de confirmar la transacción; si la pide, queda `pending`, se
   crea el aviso `agent_request` y la herramienta devuelve `request_id`, `approve_url`, `expires_at` y un `message`
   que dice que una persona debe aprobarla en `/agent-requests`. El agente sigue el estado con `get_agent_request`.
6. **Aprobar.** Lo aprobado debe seguir siendo lo que se ejecutaría (versión y disclaimer del transform; huella,
   pasos que confirmar y disclaimers de la machine; si no, `request_stale`), el token vigente, el caso con
   `agent_access` y abierto. El disclaimer mostrado lo acepta la persona (auditado como suyo). El dueño abre el aviso o «Solicitudes del agente» y aprueba (`POST /api/agent-requests/{id}/approve`,
   sesión + CSRF). La API bloquea la fila (`FOR UPDATE`), comprueba que sigue `pending` y vigente, vuelve a comprobar
   todo con `create_run` o `launch` (con el contexto de agente: `transform.run` o `machine.run` salen como agente con
   `approved_by`), encola y deja `approved` con el id de la ejecución, o `failed` con el código. Rechazar deja
   `rejected`.
7. **Esperar.** El agente llama a `get_agent_request` cada `retry_after_seconds` hasta que la ejecución termina, y lee
   el resultado con `get_entity` o `get_graph_summary`. `agent_tick` (en el barrido de `machine_tick`) caduca las
   pendientes vencidas.
8. **Revocar.** El dueño o un `admin` revocan un token (`revoked_at`, motivo, `agent_token.revoked` y sus solicitudes
   pendientes pasan a `cancelled`). Todo cierre de todas las sesiones de un usuario revoca también sus tokens en la
   misma transacción: cambiar la contraseña (`password_change`), desactivarlo (`user_disabled`) y activar el MFA,
   cambiarle el rol o `cli reset-mfa` (`sessions_closed`). Además, un token creado antes de la marca
   `valid_after:<uid>` no vale (`created_at` se fija en Python para compararlo con ella), ni uno cuya
   `credential_version` no sea la actual del usuario: el alta la relee con la fila bloqueada y se niega si cambió desde
   que se verificó la contraseña (F4). Con MFA, el alta pide también un código TOTP (F13), con el contador y la
   anti-reutilización del login. La lista propia devuelve los activos y los revocados o caducados de los últimos 30
   días, 50 como mucho (F5).
9. **Auditoría como agente.** `core/audit/context.py` guarda el actor del agente en un `ContextVar`; `record()` convierte
   en `actor_kind = agent` las entradas de usuario escritas dentro de `agent_actor(...)` y añade `details.agent`
   (`token_id`, `token_name`, `tool`, `request_id`). `GET /api/audit` filtra por `actor_kind` y `token_id`.

### 2.15 Conjuntos de datos y fuentes sin clave (F6b-1, plan interno de F6b-1, ADR 0015)

Decisiones de Claude; revisables.

1. Un paquete de `plugins/` declara conjuntos en `package.yaml` (`datasets`). Al arrancar, el worker los registra
   (fila en `datasets` si no existe).
2. Cada 5 min, `datasets_tick` (cron de arq, cerrojo consultivo) busca los conjuntos de paquetes activos, encendidos y
   vencidos y encola `refresh_dataset`. «Actualizar ahora» en la administración encola lo mismo (409 si ya corre).
3. `refresh_dataset` descarga por `SafeClient` (solo `https`, hosts declarados, redirecciones solo a `https`, tope de
   bytes contado al leer, 10 min en total) a un temporal. Con el mismo `ETag`/`Last-Modified`, termina `unchanged`.
4. Un proceso hijo con `RLIMIT_AS` (`RASTRO_DATASET_PARSE_MEM_MB`), `RLIMIT_CPU` y plazo ejecuta el analizador del
   paquete y escribe JSON Lines. El padre valida cada registro y lo carga por tandas de 5.000 en la generación nueva.
5. `snapshot`: una transacción cambia `datasets.generation` y la generación anterior se borra después. `daily` (BORME):
   cada día se sustituye entero en una transacción y `dataset_partitions` apunta el estado; el relleno va en tandas de
   7 días por job. Un fallo borra lo escrito a medias, guarda `last_error` (solo el mensaje fijo del hijo, nunca lo que el paquete imprimiera) y deja la generación vigente. Al empezar
   cada actualización se borra toda generación que no sea la vigente (restos de cortes), y el borrado de la
   sustituida va protegido de la cancelación.
   En `daily`, `urls_for_day` corre en un proceso hijo con límites: cuando pide una URL, el padre la descarga por
   `SafeClient` (tope de 2 MiB para el índice) y le pasa el cuerpo; el resultado se recorta a 50 URL. Los ficheros
   de un día suman como mucho `max_bytes` y se borran nada más cargarlo; un job descarga como mucho 4 × `max_bytes`
   y deja el resto de días al siguiente. Los temporales van a `RASTRO_DATASET_TMP_DIR` (vacía: `/tmp`).
   Escaneo de seguridad del 22/12/2026, F2, F4, F8.
8. Reserva «en curso» (escaneo del 22/12/2026, F1): se suelta en cualquier salida, también si arq cancela el job
   (escritura protegida con `asyncio.shield`). El job espera su turno 20 min como mucho (si no, acaba `busy` y el
   barrido lo vuelve a encolar) y su plazo en arq es la espera más los 10 min de la actualización y 5 de margen.
   El barrido pasa a `failed` lo que lleva «en curso» más de 20 min y, al arrancar, el worker pasa a `failed` lo
   que quedó a medias; en los dos casos el siguiente intento espera (una hora como mucho), para que un conjunto
   que tumba el worker no lo haga en bucle.
6. Un transform lee con `ctx.datasets.search/get/status` (solo los conjuntos que declara), sin red: `pg_trgm` sobre
   `dataset_names.name_norm` (nombre normalizado: sin acentos, minúsculas, sin puntuación y palabras ordenadas;
   lo calcula el proceso hijo y se recorta a 2.048 caracteres, F5).
7. Cada resultado lleva en la procedencia la fuente, su atribución (`provenance.attribution`) y la fecha de los datos.

**Fuentes con contacto y cuotas.** Las fuentes con `user_agent: contact` (SEC, Wikidata, Nominatim) mandan
`Rastro/<versión> (+https://github.com/munkito/Rastro; <RASTRO_CONTACT_EMAIL>)`; sin la variable fallan antes de la
petición. Los transforms con `source_id` comparten el cubo de límite, la cuota diaria (Redis,
`quota:source:<paquete>.<id>:d:AAAAMMDD`) y el semáforo de su fuente. Un 429 o 402 de la fuente, o la cuota propia
agotada, dan el error de job `source_quota` con el tiempo de espera.

### 2.16 Fuentes con clave y asistente de credenciales (F6b-2, plan interno de F6b-2, ADR 0016)

Decisiones de Claude; revisables.

1. **Conseguir la clave.** El asistente (Administración → Transforms → «Asistente de claves», o
   `scripts/credenciales.py asistente [fuente]`) lista las fuentes con clave y abre su `key_url` en el navegador
   (en la terminal, el script del host la abre antes de entrar en el contenedor). Rastro nunca crea cuentas ni paga.
2. **Comprobarla.** `POST /api/admin/api-keys/{fuente}/check` hace la petición del `key_check` del manifiesto con la
   clave enviada (sin guardarla) o con la de la organización. Resultado: `valid`, `rejected` (código de `rejected` o
   `json_error` con 2xx), `quota` (429), `unreachable` (red, IP bloqueada, 5xx o cualquier fallo del cliente) o
   `unknown` (lo demás, también las 3xx). La clave admite hasta 4096 caracteres ASCII imprimibles, sin espacios (el
   mismo tope que al guardarla). 10 comprobaciones por minuto y administrador; auditado como `api_key.checked` con el resultado y el coste,
   nunca la clave. No se guarda el último resultado en la BD (desviación del plan: sin migración; la auditoría basta).
3. **Guardarla.** La interfaz y la terminal no guardan una clave `rejected`; con `quota`, `unreachable` o `unknown`
   la guardan solo si se confirma. Una fuente sin `key_check` se guarda sin comprobar, avisando.
4. **Activar un paquete con condiciones.** `PUT /api/admin/packages/{id}` con `enabled: true` en un paquete
   `enabled_by_default: false` con `disclaimer` exige `accept_terms: true`, booleano estricto (si no, 422
   `terms_not_accepted` con el texto en `terms`), y audita
   `package.terms_accepted` con el SHA-256 del texto aceptado. Apagarlo no pide nada.
5. **Claves opcionales.** GreyNoise, LeakIX, mnemonic y PeeringDB funcionan sin clave como en F6b-1; con clave, la
   envían en su cabecera. Abierto: la `daily_quota` propia de GreyNoise (10) y mnemonic (1000) sigue aplicándose con
   clave.
6. GeoLite2 (MaxMind) llega en F6b-3 con los conjuntos con clave y en fichero (§2.17, ADR 0017).

### 2.17 Personas y organizaciones; conjuntos con clave y en fichero (F6b-3, plan interno de F6b-3, ADR 0017)

Decisión de Claude; revisable.

1. **Conjunto con clave y en fichero (GeoLite2).** El barrido encola la actualización como siempre. Con
   `auth: source_key`, `file_refresh.py` lee la clave de la organización de la fuente (`keys.org_secret`), exige la
   forma `id_de_cuenta:clave` y la manda en Basic; sin ella falla sin pedir nada. Con generación y fichero, un `HEAD`
   compara `Last-Modified` (no gasta las 30 descargas diarias). Si cambió: descarga por `SafeClient` (la redirección a
   otro host no lleva la cabecera), el extractor del paquete saca el `.mmdb` en el proceso hijo, `files.validate` lo
   abre con `maxminddb`, se instala como `gen-<n>.mmdb` en `RASTRO_DATASET_FILES_DIR` (volumen `dataset_files`), se
   cambia de generación y se borra el anterior.
2. **Lectura.** `ctx.datasets.lookup(id, ip)` abre el fichero vigente (caché de 8 lectores) y devuelve el registro
   de la red. Si el fichero falta, el conjunto queda sin generación y se vuelve a descargar.
3. **30 días.** El barrido borra el fichero de un conjunto en fichero sin comprobación correcta en 30 días, lo deja
   «sin datos» y audita `dataset.expired` (EULA de GeoLite2).
4. **Fuentes de personas** (`people`: GitHub y Gravatar, con clave opcional; `contacts`: Hunter.io, ViewDNS y
   WhoisXML; `breaches`: Have I Been Pwned, de pago). Todas `personal_data` y `active=false`; cada una guarda solo lo
   de la tabla D2 del plan y su aviso dice adónde sale el dato. La base jurídica, la auditoría y la minimización son
   las de siempre (F2-10, RNF-05); la revisión conjunta está en el plan, §4.

### 2.18 Detalle por tipo: contrato y API (F6c · E1, plan interno de F6c, ADR 0018)

Decisión de Claude; revisable.

1. **Contrato.** Cada paquete de `plugins/` declara en `package.yaml`, por tipo, los datos que enseña el panel
   (`entity_details`, ver ARCHITECTURE §2). El verificador los comprueba; la API vuelve a comprobar tipos y `match`
   al cargar y guarda los datos de cada paquete en `registry.package_info[<paquete>]["entity_facts"]`.
2. **`GET /api/catalog/entity-details`** (sesión iniciada, cualquier rol). Responde
   `{type_id: [{package, id, label, label_en, property | neighbors, format, from}]}`. Por cada tipo, sus datos y
   luego los de sus antepasados, sin repetir `(package, id)`; solo de los paquetes activados; `from` solo con los
   transforms activados. Ejemplo: Company recibe los de Organization; si se apaga `threatintel`, sus datos
   desaparecen y sus transforms salen de los `from` de los demás.
3. **`GET /api/transforms`** añade `has_api_key`: el usuario tiene la clave (suya o de la organización) de la fuente
   de `requires_api_key` u `optional_api_key`. Una sola consulta por listado (`confirm.key_sources`).
4. **Sin peticiones al abrir (F6c-01).** El panel solo lee el grafo cargado y estas dos respuestas, que son del
   propio Rastro y van en la caché de TanStack Query. `match` se evalúa en el navegador sobre los primeros 512
   caracteres de cada valor.

### 2.19 Retención y purga (F8 · E2, plan interno de F8 D1; F8-02 y F8-03)

1. **Barrido diario** del worker (`rastro_worker/retention_tick.py`, cron de arq a las 03:40 UTC, con cerrojo
   consultivo): primero los avisos, después las purgas, un caso por transacción y con un presupuesto de tiempo
   cada uno (`CASE_BUDGET_S`, 300 s): uno que falla o no cabe se deshace, no para a los demás y se reintenta al día
   siguiente. Repetirlo no hace nada nuevo.
2. **Avisos** (`core/cases/retention.py`): a los dueños del caso (`case_members.role = owner`), en la aplicación
   (`notifications.kind = retention_warning`), 30 y 7 días antes de `retention_until` y el día que vence
   (`RASTRO_RETENTION_WARN_DAYS`). Cada día cuenta solo la etapa más cercana (un caso que entra a 5 días recibe la
   de 7, no también la de 30). Cada aviso sale una vez por caso, etapa y fecha (`case_retention_notices`, con
   `ON CONFLICT DO NOTHING`). El aviso lleva solo `case_id`, etapa, días, `retention_until` y `purge_on`; nunca el
   nombre del caso. Se audita `case.retention_warned` (etapa, días y número de dueños) con actor
   `system:retention` y `actor_kind = system`.
3. **Prorrogar** es cambiar `retention_until` con `PATCH /api/cases/{id}` (dueño o editor, fecha futura; un caso
   vencido también se prorroga). Además de `case.updated`, se audita `case.retention_changed` con las dos fechas.
   Con la fecha nueva, sus avisos vuelven a salir.
4. **Purga** (`core/cases/purge.py`), a los `RASTRO_RETENTION_GRACE_DAYS` (7) de vencer y sin `purged_at`:
   - bloquea los grafos y el caso (mismo orden que el borrado del caso), **relee los grafos con el caso ya
     bloqueado** (`create_graph` necesita ese bloqueo: uno creado mientras se esperaba entra en la purga) y repite
     la comprobación: una prórroga que llegue a la vez gana. Un caso purgado no admite grafos nuevos (409);
   - borra de cada grafo las entidades cuyo tipo es de categoría `personal` **o ya no está en el catálogo** (un
     paquete desinstalado: ante la duda, se trata como personal) con la operación normal `delete` (autor
     `system:retention`, `author_kind = system`): sus enlaces caen con ellas y los clientes conectados lo reciben
     como cualquier otra operación;
   - **tacha el registro de operaciones** (`core/cases/purge_redact.py`, migración 0020): en las operaciones de
     las entidades purgadas, de las que alguna vez tuvieron en el registro un tipo personal o desconocido (una
     persona borrada antes o cambiada de tipo) y de los enlaces que tocaron alguna, el valor, `value_norm`, las
     propiedades, la nota, los ajustes de presentación, los overlays, la etiqueta, la procedencia y los `tmp_id`
     del cliente pasan a `[redacted]`, `{}`, `""` o `[]`, en el payload y en los efectos (también el `before` del
     `delete`), con `"redacted": true`. Es la única excepción al append-only: se registran los ids en
     `graph_ops_redactions` (solo ids y fecha; coste lineal en los elementos de cada operación: el mapa `tmp_id` → id
   se construye una vez por operación) y el trigger de `graph_ops` deja un UPDATE que no cambia nada más
     que `payload` y `effects`, **rehaciéndolos él** desde la fila anterior con las funciones `graph_ops_redact_*`
     (lo que traiga el UPDATE se ignora: por esa vía solo se borra, nunca se escribe). DELETE y TRUNCATE siguen
     prohibidos. `restore` de algo tachado da 422 `purged`;
   - borra la historia (`entity_history`) de esos ids y su procedencia si ya no están en el grafo, las evidencias
     (respuestas en bruto) de sus grafos y su caché de transforms (`transform_cache.case_id`);
   - borra las importaciones (`import_jobs`, con el fichero subido), los informes (`report_jobs`, con la imagen y
     el fichero) y las preferencias (`graph_prefs`) de sus grafos, cancela las propuestas pendientes del agente y
     vacía el texto libre del agente (`reason_text`) en las del caso, y sustituye por `[redacted]` el `error` de los
   trabajos de transform del caso (`transform_jobs.error`: puede llevar el valor de entrada o lo que devuelva un
   servidor remoto; el código del error se conserva) y vacía los ajustes de sus ejecuciones
     (`transform_runs.settings`). No hay ficheros en disco: subidas e
     informes viven en la BD y las exportaciones se generan al vuelo. El índice `pg_trgm` es de `entities`: las
     filas borradas salen de él (físicamente, tras el VACUUM);
   - deja el caso `archived` con `purged_at` y audita `case.retention_purged` con recuentos (`graphs`, `entities`,
     `links`, `evidence`, `cache`, `provenance`, `history`, `ops_redacted`, `imports`, `reports`, `prefs`,
     `agent_requests`, `job_errors`) y `trigger` (`auto` o `manual`), sin valores.
   No toca casos sin vencer, prorrogados, ya purgados ni las entidades de otras categorías.
   **Después, el caso es de solo lectura** (409 `case_purged`): `submit_ops` lo comprueba bajo el cerrojo del grafo
   (que la purga toma antes que el del caso), así que tampoco entra lo que ya estaba en cola o en marcha: el job
   de transform termina en error `case_purged` (sin consultar la fuente si aún no empezó; uno sin resultados, que no
   pasa por `submit_ops`, mira `purged_at` con el caso en compartido antes de confirmar su caché, y un error que se
   escribe tras la purga queda `[redacted]`: `rastro_worker/purge_guard.py`), la importación en
   error y la machine falla con `case_purged`. También lo rechazan al lanzar transforms, machines,
   importaciones, propuestas del agente (API y MCP; la propuesta vuelve a mirarlo con grafo y caso bloqueados en
   compartido antes de guardarse) y `PATCH /api/cases/{id}`.
5. **Administración** (`admin`): `GET /api/admin/retention` lista los vencidos sin purgar (el más antiguo primero,
   con `purge_on` y `due`) y `POST /api/admin/retention/{id}/purge?confirm=<nombre del caso>` purga uno ya vencido
   aunque siga en la gracia (400 `confirm_mismatch`, 404, 409 `not_expired` o `already_purged`). Ver
   [api/F8.md](api/F8.md).
6. **Lo que la purga no borra:** el registro de auditoría (append-only: recuentos e ids, nunca valores, salvo lo que
   un usuario escribiera en el nombre o la descripción del caso, que se conservan), las notificaciones ya enviadas,
   las referencias de cliente (`tmp_id`) en operaciones `move` o `delete` (el cliente web usa uuids) y las copias
   de seguridad de la BD que existan fuera de la aplicación.

### 2.20 Límite general de peticiones y cabeceras (F8 · E4, F8-05)

- **Límite** (`rastro_api/ratelimit.py`, middleware HTTP y `WebSocketRateLimit` para `/api/ws/*`): ventana fija de un minuto en Redis (`INCR` + `EXPIRE`), con
  dos contadores por petición a `/api/`: uno por IP (`client_ip`, la misma regla de proxies que el login) y otro por
  sesión (SHA-256 de la cookie, sin ir a la BD). Si pasa de cualquiera, 429 `too_many_requests` con `Retry-After` (los
  segundos que quedan de la ventana). `GET /api/health` no cuenta; por eso agrupa sus comprobaciones de BD y Redis (una a la vez, con el resultado válido 1 s): un aluvión no agota el pool. La IP se agrupa como en el inicio de sesión (IPv6 por /64). Un handshake de WebSocket de `/api/ws/*` cuenta en los mismos contadores y, pasado el tope, se acepta y se cierra con 4429 (F24, 24/12/2026). Si Redis falla, deja pasar y lo registra. El de
  los tokens del agente (F7) y el de intentos de login siguen aparte.
- **Cabeceras** (Caddy): además de HSTS, CSP, `nosniff`, `DENY` y `no-referrer`, `Cross-Origin-Opener-Policy` y
  `Cross-Origin-Resource-Policy` `same-origin`, `object-src 'none'` y `Permissions-Policy` sin pago ni USB.
- **Dependencias:** `check_full` falla con una vulnerabilidad alta o crítica de `npm audit`, y pasa `pip-audit` y
  Semgrep cuando están instalados.

## 3. Datos (PostgreSQL)

| Tabla | Campos clave | Notas |
|---|---|---|
| `users` | id, username, password_hash, mfa_secret (cifrado), role, locale, credential_version, created_at | `credential_version` (0017): sube con cada cambio de credenciales; sesiones y tokens la llevan |
| `cases` | id, name, description, purpose, legal_basis (enum), balancing_text, review_date, retention_until, status, tags[], keep_evidence, agent_access (F7, migración 0016: desactivado por defecto; solo el dueño lo enciende), created_by, purged_at (F8, 0019: purgado por retención) | `balancing_text` es obligatorio si `legal_basis = legitimate_interest` (CHECK) |
| `case_members` | case_id, user_id, role | Permisos por caso |
| `case_retention_notices` | case_id (en cascada), stage (días antes del vencimiento; 0 el día que vence), retention_until, sent_at | F8 (0019). Avisos de retención ya enviados; PK (case_id, stage, retention_until) |
| `graph_ops_redactions` | graph_id (en cascada), subject_id (id de entidad o enlace purgado), redacted_at | F8 (0020). Lo que la purga tachó en `graph_ops`; el trigger append-only solo deja tachar los valores de estos ids (ver §2.19) |
| `graphs` | id, case_id, name, version (bigint) | |
| `graph_ops` | graph_id, seq, op_id, type, payload (JSONB), effects (JSONB), author, author_kind (user/transform/import/machine/agent/system), created_at | Append-only: trigger que rechaza UPDATE y TRUNCATE, y DELETE salvo en cascada al borrar su grafo o su caso. PK (graph_id, seq); único (graph_id, op_id). `effects` es el resultado resuelto de la operación. Índice GIN sobre `graph_ops_restorable_ids(effects)` (ids con estado anterior restaurable, migración 0003) para que `restore` encuentre esos estados sin recorrer el registro |

| `entity_history` | id, graph_id, entity_id, property, old_value (JSONB), replaced_at, op_id | Valores `loose` sustituidos al fusionar |
| `links` | id, graph_id, source_id, target_id, label, properties, direction, style, thickness, color, count, manual, provenance (JSONB) | Único (graph_id, source_id, target_id, label), diferido a fin de transacción. FK a `entities` en cascada |
| `provenance` | id, graph_id, subject_kind (entity/link), subject_id, transform_id, transform_version, run_id, input_entity_id, parameters (sin secretos), executed_by, executed_at, source_name, source_url, raw_response_sha256, raw_response_ref | Una fila por aportación, inmutable (la escriben los transforms desde F2). `entities.provenance` y `links.provenance` llevan copia de sus registros; al restaurar, el servidor la toma de esta tabla, no del cliente |
| `entity_types` | id, yaml (texto), source (package/custom), version | Los tipos de paquete se cargan al arrancar; los personalizados se guardan aquí |
| `packages` | id, enabled, updated_at | Solo si el admin cambia la activación; sin fila vale `enabled_by_default` del manifiesto. La aceptación de licencias llega con F6b |
| `transform_settings` | transform_id, enabled, settings (JSONB), cache_ttl, timeout, user_daily_quota, user_monthly_quota | Ajustes del admin; sin fila valen los del decorador |
| `api_keys` | id, source_id, owner_user_id (vacío = de la organización), ciphertext, daily_quota, monthly_quota, created_by | AES-256-GCM con la clave maestra; el id va como dato asociado (el cifrado de una fila no vale en otra). Una por fuente y dueño (índices únicos parciales) |
| `transform_runs` | id, graph_id, case_id, transform_id, transform_version, settings (sin secretos), limit, status, total, finished, failed, created_by, created_at, finished_at | |
| `transform_jobs` | id, run_id, input_entity_id, status, cached, results, error, started_at, finished_at | Un job de arq por entidad de entrada |
| `transform_cache` | key (sha256 de transform, versión, valor exacto, settings y caso), transform_id, case_id (F8, 0019: para purgar la caché del caso; nulo en las filas anteriores; el barrido diario de la retención borra toda fila caducada), results (JSONB `{results, raws}`), created_at, expires_at | Guarda la salida del transform y el SHA-256 y la URL de cada respuesta (para que lo cacheado conserve su procedencia), nunca la respuesta en bruto. TTL 24 h por defecto |
| `disclaimer_acceptances` | user_id, transform_id, text_sha256, accepted_at | Disclaimer aceptado por un usuario (PROMPT §6.1). Si cambia el texto, cambia el hash y se vuelve a pedir |
| `evidence` | id, graph_id, run_id, sha256, url, body_gz, created_at | Solo si el caso tiene `keep_evidence` (desactivado por defecto). Se borra en cascada con el grafo |

Las cuotas (F2-07) son contadores en Redis por ámbito y por día o mes de calendario UTC (`quota:<ámbito>:d:AAAAMMDD`), con caducidad; se comprueban y suman en un solo paso (script Lua), así que un lote que no cabe no gasta nada.
| `graph_prefs` | graph_id, user_id, data (JSONB ≤ 64 KiB), updated_at | F3b. Filtros, vistas, viewlet y colecciones de cada usuario en cada grafo; no son operaciones ni se auditan. PK (graph_id, user_id); en cascada con el grafo y el usuario |
| `import_jobs` | id, graph_id, user_id, username, format_id, filename, size, sha256, data (bytea), status, mapping, options, summary, progress, error, seq_from, seq_to, created_at, finished_at | F4a. El fichero subido vive aquí hasta que la importación acaba (24 h como mucho); `seq_from`/`seq_to` son las operaciones que ocupó. En cascada con el grafo |
| `report_jobs` | id, graph_id, user_id, username, format_id, scope, entity_ids, lang, classification, image (bytea), status, progress, entities, error, file (bytea), size, sha256, info, created_at, finished_at, downloaded_at | F4b. `image` y `file` son columnas diferidas (el sondeo de estado no las carga; `has_file` da `available`), igual que `import_jobs.data`. Un informe por pedido: la imagen se borra al generarlo y el fichero al descargarlo (24 h como mucho). En cascada con el grafo |
| `import_templates` | id, user_id, name, columns, mapping, updated_at | F4a. Plantillas de mapeo del asistente, 50 por usuario, nombre único por usuario |
| `remote_servers` | id, name (único, `^[a-z0-9_]{1,32}$`), kind (`rastro` o `trx`), url, token_enc, enabled, manifest (JSONB), manifest_read_at, manifest_error, created_by, created_at | F6 · E3. El token va cifrado (AES-256-GCM, id como dato asociado) y se vuelve a cifrar al rotar la clave maestra. `manifest` guarda solo los transforms aceptados, ya normalizados. En `trx` (F6 · E4) el token es opcional (`token_enc` vacío) y `manifest` es la lista escrita por el admin, con `trx_name`. `package_id` (F6 · E5): paquete que lo declaró; se borra con él |
| `installed_packages` | id (`^[a-z][a-z0-9_]{0,31}$`), version, name, sha256, size, signer (huella o vacío), source (`upload`/`url`), source_url (sin consulta), terms_sha256, manifest (JSONB), type_ids[], installed_by, installed_at | F6 · E5. Paquetes instalados desde la web. Los ficheros, ya revisados, en `installed_package_files` (package_id, path, data), en cascada: la API y el worker los comparten sin volumen común |
| `catalog_state` | id (= 1), generation | F6 · E5. Una fila; sube al instalar o desinstalar. La API y el worker la comparan para recargar el catálogo y toda escritura en un grafo la lee con `FOR SHARE` |
| `machines` | id (uuid; ref `custom.<id>`), name, yaml (≤ 64 KiB, también con un CHECK), definition (JSONB validado), contract (versión del contrato con la que se validó), version, created_by (en cascada), created_at, updated_at | F5 · E3. Solo las machines propias; las de paquete viven en el paquete. 200 por usuario |
| `machine_runs` | id, graph_id, case_id, machine_ref, definition (JSONB congelado), definition_sha256, origin (`manual`/`schedule`/`trigger`), schedule_id, status, step_index, step_seq, ws_gen, pause_requested, confirmed, prompt (JSONB: prompt_id, texto, plazo), resume_at, deadline_at, cache_not_before (programadas: caché solo posterior), jobs, error (JSONB `{code, message}`), diff (JSONB), created_by, created_at, updated_at, finished_at | F5 · E3. Índice único parcial (graph_id, created_by) con estado activo: una ejecución activa por grafo y usuario; índice parcial por `status` de las activas para el barrido. En cascada con el grafo |
| `machine_run_steps` | run_id, seq, path (p. ej. `3` o `2.1`), index, kind, status, transform_run_ids[], inputs, outputs, op_seq_from, op_seq_to, note, started_at, finished_at | F5 · E3. PK (run_id, seq, path). Avance paso a paso; `op_seq_*` permite deshacer `delete_unselected` |
| `machine_run_entities` | run_id, entity_id, step_seq, created (bool), ws_gen | F5 · E3. Alcance S (todas), creadas C (`created`) y conjunto de trabajo W (`ws_gen` = el de la ejecución). PK (run_id, entity_id). Como mucho `max_entities` + un paso |
| `graph_triggers` | graph_id, machine_ref, enabled, enabled_by, confirmed, definition_sha256 (huella al activar; F5 · 0014), cursor_seq, disabled_reason (`access_lost`, `machine_missing`), updated_at | F5 · E3. Activación de los triggers de una machine en un grafo. PK (graph_id, machine_ref) |
| `machine_schedules` | id, graph_id, machine_ref, cron, tz, input_entity_ids[], enabled, confirmed, definition_sha256 (huella al confirmar; F5 · 0014), webhook_id, next_run_at, last_run_id (sin FK, para no hacer un ciclo con `machine_runs.schedule_id`), retry_until, stopped_reason, created_by, created_at, updated_at | F5 · E3. Índice parcial por `next_run_at` con `enabled` |
| `machine_settings` | id (= 1), triggers_enabled, triggers_per_graph_hour (null: la variable), schedules_enabled, updated_by (nombre de usuario, sin FK), updated_at | F5 · E3. Interruptores del `admin`; la migración crea la fila y, si falta, todo está encendido. Las variables de entorno mandan sobre ellos |
| `notifications` | id, user_id, kind, payload (JSONB: ids, recuentos y enlaces), created_at, read_at | F5 · E3. Avisos en la aplicación. En cascada con el usuario; la purga por antigüedad llega en F8 |
| `notification_webhooks` | id, name, url, secret_enc, enabled, last_status, last_error, last_at, created_by, created_at | F5 · E3. Secreto AES-256-GCM (id como dato asociado), recifrado al rotar la clave maestra; nunca sale en respuestas |
| `transform_runs` (columnas de F5) | machine_run_id (FK con `SET NULL`), machine_step (`step_seq` del avance), trigger_depth (0 por defecto), trigger_ref | F5 · E3. Origen de la ejecución (`create_run(origin=RunOrigin(…))`, auditado en `transform.run`). `trigger_depth` da la profundidad de lo que crea |
| `agent_tokens` | id, user_id (en cascada), name, prefix (12 caracteres), token_sha256 (único), scope (`read`/`read_write`), expires_at, created_at, last_used_at, last_used_ip (bloque), revoked_at, revoked_reason, credential_version (0017) | F7 · E1. Tokens personales del MCP; el token nunca se guarda. Como mucho 10 activos por usuario |
| `agent_requests` | id, token_id, user_id, graph_id, case_id (en cascada), kind (`transform`/`machine`), params (JSONB congelado: transform y versión, o machine y huella; entidades, settings, límite), reasons[], reason_text (≤ 500, del agente, sin verificar), status (`pending`/`approved`/`rejected`/`expired`/`failed`/`cancelled`), auto, decided_by (`SET NULL`), decided_at, expires_at, run_id y machine_run_id (`SET NULL`), error_code, created_at | F7 · E1. Propuestas de ejecución del agente; índice parcial de pendientes por usuario y por token |
| `machine_runs` (F7) | origin admite `agent` | F7 · E1 (migración 0015) |
| `datasets` | id (`<paquete>.<nombre>`), package_id, enabled (interruptor propio; null = `enabled_by_default`), settings (JSONB, solo admin), generation, generation_at (cuándo se cargó la vigente; null = nunca), status (`idle`/`running`/`failed`), started_at (inicio de la actualización en curso), records, last_success_at, last_error, last_error_at, etag, last_modified, next_refresh_at, updated_at | F6b-1 (0018). Una fila por conjunto declarado. El estado que ve la administración |
| `dataset_records` | id, dataset_id (en cascada), generation, partition (día en `daily`, vacío en `snapshot`), key, name, kind (`person`/`organization`/`other`), aliases (≤ 50), data (JSONB ≤ 16 KiB) | F6b-1 (0018). Único (dataset_id, generation, partition, key) |
| `dataset_names` | record_id (en cascada), dataset_id, generation, name_norm | F6b-1 (0018). Nombre y alias normalizados; índice GIN `gin_trgm_ops` sobre `name_norm` e índice (dataset_id, generation) |
| `dataset_partitions` | dataset_id (en cascada), partition, status (`pending`/`running`/`ok`/`empty`/`failed`), records, fetched_at, error | F6b-1 (0018). Días del modo `daily` (BORME) y su relleno. PK (dataset_id, partition) |
| `provenance` (F6b-1) | attribution (texto ≤ 500, nulo) | F6b-1 (0018). Atribución de la fuente de cada aportación; OSV añade la licencia del registro |
| `transform_jobs` (F6b-1) | error_code (`source_quota` o nulo), retry_after (segundos o nulo) | F6b-1 (0018). Error de cuota por fuente con su tiempo de espera (`docs/api/F6b-1.md` §4) |
| `audit_log` | id, at, actor, actor_kind, action, case_id, target, details (JSONB) | Append-only: rol de BD sin UPDATE/DELETE y trigger que los rechaza |

Toda clave foránea tiene un índice que empieza por su columna (migración 0004 y `tests/test_db_fk_indexes.py`), para que los borrados en cascada no recorran tablas enteras.

- Las evidencias (respuestas en bruto) se guardan comprimidas en la tabla `evidence`, no en un volumen: así se borran con su grafo o caso en la misma transacción (RGPD). `raw_response_ref` es `evidence:<id>`.
- Las migraciones se hacen con Alembic. No se edita a mano una migración aplicada.

## 4. Integraciones externas (MVP)

| Fuente | Uso | Acceso | Límites a respetar |
|---|---|---|---|
| DNS público (dnspython) | A, AAAA, MX, NS, TXT, CNAME, SOA y PTR | Sin clave | Resolver configurable (por defecto 1.1.1.1); rate limit propio de 20/s |
| RDAP (bootstrap IANA) | Domain → registrante y fechas; IP → Netblock y AS | Sin clave | Respetar 429 y Retry-After |
| crt.sh | Domain → subdominios y certificados | Sin clave | Lento e inestable: timeout de 60 s, caché larga, reintentos con backoff |
| Shodan InternetDB | IP → puertos, CVE, hostnames y tags | Sin clave | Uso no comercial; personal, así que es compatible |
| RIPEstat Data API | IP → AS, prefijo y país; AS → prefijos | Sin clave | Parámetro `sourceapp=rastro` |

Desde F6b-1, las fuentes 13–25, LeakIX y XposedOrNot (condiciones, límites y licencias en `docs/fuentes.md`, sección
«Fuentes 13–25, LeakIX y XposedOrNot»), en siete paquetes (`infra`, `vulns`, `registries`, `sanctions`, `crypto`,
`geo`, `breaches`), todas sin clave. Cinco se descargan como conjuntos de datos (§2.15): Tor, CISA KEV, tickers de la
SEC, BORME y las listas de sanciones UE, OFAC y ONU.

Desde F5 hay además una salida que no es una fuente: los **webhooks de aviso** de las programaciones. Sus URL las da
de alta un `admin`; se llaman por `SafeClient` (las redes privadas solo con `RASTRO_EGRESS_ALLOW`), firmadas con
HMAC-SHA256 y sin datos personales.

Las condiciones de cada fuente se **verifican en su documentación oficial al implementarla** y se anotan en `docs/fuentes.md` (F2-12). Si alguna ha cambiado, se avisa y se propone una sustituta.

## 5. Decisiones y su motivo

| Decisión | Motivo |
|---|---|
| sigma v4 en lugar de v3 | Es la línea mantenida y los plugins oficiales actuales (`@sigma/node-image` 4.x y `@sigma/export-image` 4.x) piden `sigma ^4`. Decidido por el usuario; el spike de F1 lo valida |
| Registro de operaciones como fuente de verdad, con tablas materializadas | Da deshacer, historial, auditoría y colaboración futura sin un segundo mecanismo; las tablas materializadas mantienen las lecturas rápidas (p95 < 200 ms) |
| **La fusión solo existe en el servidor** (Python). El cliente pinta las altas como provisionales y las sustituye por el resultado del servidor ([ADR 0002](adr/0002-fusion-solo-en-servidor.md)) | Decidido por el usuario el 17/12/2026: una sola implementación de las reglas de fusión y ningún riesgo de que cliente y servidor diverjan |
| WebSocket único por grafo para operaciones y resultados | Menos conexiones y un solo orden de llegada |
| arq sobre Redis | Async nativo, encaja con FastAPI y es ligero para un equipo con 15 GiB |
| Sesión por cookie en lugar de JWT en localStorage | Revocación inmediata, rotación y nada expuesto a XSS |
| Sin OIDC en el MVP | Uso personal; queda opcional (abierto A1) |
| Evidencias en el sistema de ficheros, no en BD | Las respuestas grandes no inflan PostgreSQL; el hash en la procedencia garantiza integridad |
| Caché de transforms en PostgreSQL | Sobrevive a reinicios de Redis; las respuestas pagadas no se pierden |
| Paquetes instalables solo declarativos, guardados en la BD (F6 · E5) | Sin código no hay ejecución remota por subir un fichero; en la BD, la API y el worker los comparten sin un volumen común y se borran en la misma transacción que los desinstala |
| Firma Ed25519 aparte del zip, sobre su SHA-256 (F6 · E5) | Firmar los bytes exactos evita canonizar el contenido del zip; ir aparte deja el zip intacto. `cryptography` ya era dependencia. Revisable: el aviso de diciembre de 2026 sobre criptografía poscuántica sugiere ML-DSA a medio plazo |
| Las expresiones del catálogo (`validation`, `regex_detect`, del núcleo y de paquetes) se evalúan con **RE2** (`google-re2`), no con `re`; lo que RE2 no compila se rechaza al construir el catálogo, en `package build` y al instalar (422 `type_regex_unsupported`). Única traducción: `^(?=.{m,n}$)` al principio de una alternativa pasa a comprobación de longitud (lo usan el dominio y el nombre DNS del núcleo), y `\s`/`\S` a la clase de espacios de JavaScript. Texto de más de 8.192 caracteres: no encaja. Decidido por Claude; revisable | Hallazgo de seguridad (CWE-1333): un paquete subido o por URL, quizá sin firmar, podía traer `^(a+)+$` y congelar el bucle de eventos de la API al validar un valor de 2.048 caracteres, o la instalación (con el bloqueo del catálogo) al probar `sample_value`. RE2 es lineal y tiene ruedas para Python 3.12 en Linux; cubrirlo todo con el mismo motor evita dos comportamientos. Se descartó un detector estático de cuantificadores anidados con tiempo límite fuera del bucle: deja pasar variantes y añade hilos. Queda la web: el navegador evalúa los patrones con `RegExp` de JavaScript al pegar |
| `regex_detect` de paquetes instalados en el navegador: solo en un Web Worker de módulo con 2 s de presupuesto; si se pasa, se termina el worker y se repite el pegado con los detectores del núcleo y un aviso (F6 · E5, CWE-1333). Son «del núcleo» los tipos cuyo id está en el catálogo estático (`catalog.generated.ts`): un paquete no puede declarar ids ajenos (`type_namespace`) ni repetir el del núcleo (`package_exists`). La API no expone el paquete de cada tipo. Una vez agotado el presupuesto con un catálogo, no se reintenta con él. La vista previa espera 200 ms y cancela el worker anterior al cambiar la entrada. Sin `Worker` (navegadores sin soporte) se degrada igual: nunca se evalúa una expresión de paquete en el hilo principal | RE2 en el servidor es lineal, pero el navegador compila con `RegExp` (retroceso) y `^(a+)+$` sobre 2.048 caracteres puede colgar la pestaña minutos. Decidido por Claude; revisable |
| Topes de un paquete instalable: 500 tipos (`MAX_TYPES`, 422 `package_too_many_types`), 16 niveles de herencia (`MAX_INHERITANCE_DEPTH`, 422 `package_invalid`), 256 KiB por YAML (`MAX_YAML_BYTES`) y anidamiento ≤ 64 medido sobre los eventos del analizador. `read_package` corre en un hilo (`asyncio.to_thread`), y en el mismo hilo la revisión de los patrones: antes de compilar nada se rechazan (422 `package_invalid`) los de más de 512 (`validation`) o 1.024 caracteres (`regex_detect`), los topes del esquema, y más de 256 patrones por paquete (el núcleo usa unos 40) y usa `CSafeLoader` si PyYAML trae libyaml; los alias se rechazan antes de cargar, sobre los eventos. Decidido por Claude; revisable | F21: 10.000 tipos encadenados daban n²/2 antepasados y GB de JSON al construir el catálogo (el núcleo tiene unos 48 tipos y 4 niveles). F51: parsear hasta 20 MiB de YAML con PyYAML puro paraba el bucle de la API |
| La descarga de un paquete (y su firma) por URL tiene un plazo total de 60 s (`FETCH_DEADLINE`, `asyncio.timeout`), además de los 30 s por conexión/lectura. Decidido por Claude; revisable | F41: un host que manda un byte cada 25 s no agotaba nunca los tiempos por lectura y retenía la petición y una conexión de BD. Queda sin plazo total el resto de peticiones salientes del administrador (manifiesto remoto, sonda TRX) |
| Cambiar la URL de un servidor remoto borra su token cifrado salvo que la misma petición traiga uno nuevo (cualquier cambio de URL, también solo de host). Sin token no se manda `Authorization`. La interfaz ya lo soporta: `has_token: false` muestra «Sin token» y el diálogo ofrece escribir uno. Decidido por Claude; revisable | F43: el cifrado solo ata el token a la fila, no a la URL; un admin podía apuntar el servidor a su host y leer el token en la cabecera |
| `X-Forwarded-For` solo se toma si el peer TCP directo está en `RASTRO_TRUSTED_PROXIES` (por defecto, y en Compose, `172.16.0.0/12,10.0.0.0/8,192.168.0.0/16`: las redes de la pila solo tienen contenedores propios y Caddy es el único con puertos al host). uvicorn arranca con `--no-proxy-headers` para que `request.client` sea el peer real y no la cabecera. Una lista mal escrita impide arrancar. Decidido por Claude; revisable | F52: cualquier proceso en la red backend/edge podía elegir su IP en el límite de login y en la auditoría. Los rangos por defecto son amplios (incluyen la red backend). No se fija la subred de `edge`: fijarla chocaba con redes ya creadas en el host y la pila no arrancaba. Desde F6b-3 (escaneo, F1), para que un peer de esos rangos no fuerce una contraseña con una IP nueva en cada intento, hay además un tope por usuario en todas las IP (`USER_LIMIT_FACTOR` = 5 veces `RASTRO_LOGIN_MAX_FAILURES` en la ventana) y el último salto solo se usa si es una IP. Riesgo que queda: ese peer aún puede poner una IP falsa en la auditoría |
| Generación del catálogo en la BD, comprobada como mucho cada 2 s (F6 · E5); si otra petición ya está recargando, se sigue con el catálogo cargado sin esperar (F8: esperar con una conexión cogida agotaba el pool) | Recarga sin reiniciar con una consulta barata; el `FOR SHARE` al escribir cierra la carrera con una desinstalación sin bloquear las escrituras entre sí |
| Machines como contenido declarativo de plugin (YAML en `machines/`, también en paquetes instalables) y machines propias en la BD (F5, ADR 0013). Decidido por Claude; revisable | Un solo contrato y validador para el núcleo, los paquetes y el editor; sin código, instalar una machine no abre ejecución remota |
| Ejecución en el servidor como máquina de estados persistida, avanzada por arq y un barrido de 15 s; cada `run` es una ejecución de transform normal. Decidido por Claude; revisable | Sobrevive a cerrar la pestaña y a reiniciar el worker, permite programar y triggers, y reutiliza caché, cuotas, reparto justo, base jurídica, procedencia y auditoría sin un segundo camino a las fuentes |
| Corre como su autor, con base jurídica válida exigida antes de **cada** paso (no solo en los de `personal_data`). Decidido por Claude; revisable | Es automatización sin supervisión: un caso cerrado o vencido no debe seguir consultando fuentes |
| Conjunto de trabajo W, alcance S y creadas C; `select` elige de S; `delete_unselected` borra solo C \ W. Decidido por Claude; revisable | La especificación no fija la semántica; así se puede volver a las IP tras mirar sus puertos y no se borra nunca un dato del usuario |
| Gramática con `entity.ip_scope` (calculado con `ipaddress`) y `entity.bookmark`, además de lo acordado. Decidido por Claude; revisable | El ejemplo de la especificación filtra IP internas con `properties.internal`, y ningún transform la escribe |
| Triggers evaluados por un cursor sobre `graph_ops` en el barrido del worker, en vez de un gancho en `submit_ops`. Decidido por Claude; revisable | No añade trabajo ni fallos a la ruta caliente de las escrituras, cubre a todos los que escriben, es idempotente y sobrevive a reinicios. Cuesta hasta 15 s de latencia |
| Confirmación implícita omitida si el paso anterior ya es un `prompt_user`; en programaciones y triggers se confirma al crearlos. Decidido por Claude; revisable | Evita preguntar dos veces seguidas; una ejecución desatendida no puede esperar una respuesta en cada repetición |
| Diff con propiedades `watch_status`/`watch_seen_at`; primera ejecución como línea base; caché solo posterior a la ejecución anterior. Decidido por Claude; revisable | Los overlays pisarían los del usuario; las propiedades se filtran y colorean con «Ver por». Marcar todo como nuevo la primera vez no informa. Con la caché de 24 h, una programación horaria no vería cambios |
| Cron de 5 campos con minuto fijo y zona horaria por programación. Decidido por Claude; revisable | El minuto fijo garantiza el intervalo mínimo de 1 h por construcción; la zona horaria evita que «a las 7» cambie con el horario de verano |
| Webhook solo del `admin`, secreto generado por el servidor y mostrado una vez, sin datos personales; correo pendiente. Decidido por Claude; revisable | Una URL por analista abriría SSRF y fuga de datos; el cuerpo con ids y recuentos basta para enlazar. La especificación pide «correo o webhook»: el correo queda como plugin posterior |
| MCP como plugin de interfaz (`/mcp/rastro_mcp`) montado en el proceso de la API, Streamable HTTP sin estado con el SDK oficial; servicios de lectura sacados de los routers al núcleo (F7, ADR 0014). Decidido por Claude; revisable | Reutiliza RBAC, auditoría, catálogo y motor sin duplicarlos ni aceptar tokens en `/api/*`; sin estado no hay sesiones MCP que perder; un contenedor más no compensa en 15 GiB |
| Token personal solo por `Authorization: Bearer` y solo en `/mcp`; `/mcp` ignora las cookies (F7). Decidido por Claude; revisable | El token no salta el CSRF de `/api/*` y una sesión web no sirve para hablar MCP |
| Aprobación humana en la web (solicitudes con parámetros congelados), no elicitation ni un parámetro `confirm` (F7). Decidido por Claude; revisable | El agente no puede aprobarse a sí mismo: la aprobación exige la sesión del dueño |
| `actor_kind = agent` por un `ContextVar` que lee `record()` (F7). Decidido por Claude; revisable | Todo lo que audita el núcleo durante una llamada MCP sale como agente sin cambiar la firma de los servicios |
| Conjuntos de datos como servicio del núcleo: el paquete declara y analiza (función pura en un proceso hijo con límites), el núcleo descarga, valida, guarda por generaciones y planifica (F6b-1, ADR 0015). Decisión de Claude; revisable | Cinco fuentes no tienen API por entidad y piden indexar en local; un servicio común evita repetir descarga, topes y estado en cada paquete y deja ver los fallos al admin. Solo paquetes de `plugins/`: el analizador es código |
| Siete paquetes por familia de fuentes; los tipos nuevos (`rastro.Package`, `rastro.SanctionsEntry`, `rastro.Breach`) en `core` (F6b-1). Decisión de Claude; revisable | Apagar un grupo de fuentes sin tocar los demás; el espacio `rastro.` es del núcleo y apagar un paquete no deja entidades de un tipo inexistente |
| Límite, cuota diaria y concurrencia por fuente (`source_id`), no por transform (F6b-1). Decisión de Claude; revisable | mnemonic, LeakIX y Nominatim tienen dos transforms que deben compartir el límite de la fuente; Nominatim lo exige para toda la instalación |
| `RASTRO_CONTACT_EMAIL` solo en el User-Agent de las fuentes que lo piden; sin él, fallan antes de la petición (F6b-1). Decisión de Claude; revisable | SEC, Wikidata y Nominatim lo exigen (SEC da 403); no se reparte el correo a las demás |
| Atribución por fuente en `package.yaml`, guardada en cada procedencia y listada en los informes (F6b-1). Decisión de Claude; revisable | BOE, OSM/ODbL, CIRCL, XposedOrNot, FIRST y OSV la piden; en la procedencia viaja con el dato |
| Coincidencias de sanciones por `pg_trgm` sobre nombres normalizados, umbral 85, siempre «posible coincidencia» y sin fundir (F6b-1). Decisión de Claude; revisable | Ya está `pg_trgm`; normalizar acentos y orden cubre las variantes habituales; afirmar identidad sería un falso positivo con consecuencias |

## 6. Configuración (variables de entorno)

En F0: `DATABASE_URL`, `REDIS_URL`, `RASTRO_MASTER_KEY` (32 bytes en base64), `RASTRO_PUBLIC_URL`, `RASTRO_TRUST_PROXY` (solo detrás de caddy; se toma el último salto de `X-Forwarded-For`, y solo si el peer directo está en `RASTRO_TRUSTED_PROXIES`), `RASTRO_SESSION_TTL` (12 h, deslizante), `RASTRO_SESSION_MAX_AGE` (7 días, vida absoluta de una sesión), `RASTRO_LOGIN_MAX_FAILURES` (10, por usuario e IP y por IP; desde F6b-3, 50 por usuario en todas las IP) y `RASTRO_LOGIN_WINDOW` (300 s), `RASTRO_BOOTSTRAP_ADMIN_USER` y `RASTRO_BOOTSTRAP_ADMIN_PASSWORD` (primer admin si no hay usuarios), `RASTRO_MAX_BODY_BYTES` (1 MiB) y `RASTRO_LOG_LEVEL`. Desde F4a, `RASTRO_IMPORT_MAX_BYTES` (50 MiB, tope de un fichero a importar). Desde F6 · E5, `RASTRO_PACKAGE_TRUSTED_KEYS` (claves públicas Ed25519 en base64, por comas; una mal escrita se ignora con aviso), `RASTRO_PACKAGE_MAX_BYTES` (5 MiB) y `RASTRO_CATALOG_CHECK_SECONDS` (2). Desde F5 (E3): `RASTRO_MACHINE_TRIGGERS`
(`on` u `off`; `off` manda sobre el interruptor del `admin`), `RASTRO_TRIGGER_MAX_PER_HOUR` (200),
`RASTRO_MACHINE_SCHEDULES` (`on` u `off`) y `RASTRO_MACHINE_TICK_SECONDS` (15; 2 en el E2E). En Compose: `POSTGRES_PASSWORD`, `REDIS_PASSWORD` (Redis arranca con `--requirepass`; va dentro de `REDIS_URL`, así que debe ser URL-safe), `RASTRO_SITE_ADDRESS`, `RASTRO_TLS` (`internal` por defecto: CA local de Caddy, solo para probar en localhost; con un dominio real, el correo de contacto, y Caddy pide el certificado público por ACME), `RASTRO_HTTP_PORT` y `RASTRO_HTTPS_PORT`. Previstas para F2: `RASTRO_EVIDENCE_DIR`, `RASTRO_ALLOW_PRIVATE_RANGES` y `RASTRO_HTTP_USER_AGENT`. Todas están en `.env.example`.

F7: `RASTRO_MCP_ENABLED` (`false` por defecto), `RASTRO_MCP_ALLOWED_ORIGINS` (vacía), `RASTRO_MCP_MAX_RESULT_BYTES`
(262144), `RASTRO_PAT_MAX_DAYS` (90), `RASTRO_AGENT_RATE_PER_MIN` (60), `RASTRO_AGENT_WRITE_RATE_PER_MIN` (20),
`RASTRO_AGENT_MAX_PENDING` (5 por token; 20 por usuario, fijo) y `RASTRO_AGENT_REQUEST_TTL_MINUTES` (15, entre 1 y 60).

F6b-1: `RASTRO_CONTACT_EMAIL` (vacía; correo del User-Agent de SEC, Wikidata y Nominatim), `RASTRO_DATASET_MAX_BYTES`
(techo de los topes de los conjuntos, 64 MiB; como mucho 256 MiB), `RASTRO_DATASET_PARSE_MEM_MB` (512, memoria del
proceso hijo que analiza) y `RASTRO_DATASETS` (`on` u `off`; `off` para el barrido y «Actualizar ahora» sin borrar
datos). Los settings de cada conjunto (token público de la UE, `backfill_days` del BORME) se cambian en la
administración, no por variables.

F8: `RASTRO_RETENTION_WARN_DAYS` (`30,7`; días antes de `retention_until` en que se avisa, hasta 10 entre 1 y 365;
el aviso del día que vence va siempre) y `RASTRO_RETENTION_GRACE_DAYS` (7, entre 0 y 365). `RASTRO_API_RATE_PER_MIN` (1200 por minuto y sesión) y
`RASTRO_API_RATE_PER_IP_MIN` (3000 por minuto e IP): límite general de la API; `0` lo apaga (así va en el E2E y en las
pruebas). `RASTRO_SOURCE_URL` (URL `http(s)` del código fuente que enlaza la interfaz; AGPL-3.0 §13). `RASTRO_IMPORT_PARSE_SECONDS` (120, entre 1 y 900; plazo del proceso hijo que analiza un fichero importado) y `RASTRO_IMPORT_PARSE_MEM_MB` (1024, entre 128 y 8192; su memoria virtual): al pasar de cualquiera se mata y la importación termina en error (F8-07).

Las sesiones no usan un secreto de firma: la cookie es un token aleatorio de 256 bits y Redis guarda su SHA-256.

Cuotas fijas en el código (F0): 1.000 casos por usuario y 100 grafos por caso (409 `quota_exceeded`); los listados de casos y grafos se paginan con `limit` (100 por defecto, 500 como máximo) y `offset`. Los jobs de arq se serializan en JSON, no con pickle.

## 7. Calidad de la web pública

Rastro es una **herramienta self-hosted, sin acceso público**; desde F8 su código es público (AGPL-3.0, ADR 0019), pero
cada despliegue es privado de quien lo instala. De la lista de calidad web solo aplican accesibilidad, móvil (uso en pantallas pequeñas sin desplazamiento horizontal en paneles) y rendimiento. Lo legal (aviso legal, cookies), SEO, analítica, sitemap y conversión no aplican. Si algún día se expone en Internet, se revisa este punto. El README explica qué hacer antes de exponerlo en una red y
[AVISO-LEGAL.md](AVISO-LEGAL.md) recoge el uso responsable, el RGPD y las condiciones de las fuentes.

## Catálogo de tipos (decisiones de F1)

| Decisión | Motivo |
|---|---|
| 48 tipos: los 45 de la especificación más `MD5Hash`, `SHA1Hash` y `SHA256Hash` (hijos de `Hash`) | Detectar cada algoritmo por longitud y que una búsqueda por hash cubra los tres |
| `DNSName` es el padre de `Domain`, `Website`, `MXRecord` y `NSRecord` | Un transform sobre `DNSName` (resolver, WHOIS de nombre) se aplica a todos, que es lo que pide F1-03 |
| Los hijos heredan propiedades; `File` es padre de `Document` e `Image`, `Organization` de `Company`, `Location` de `Address` y `Country`, `Device` de `Computer` y `MobilePhone` | Menos YAML y una sola definición de la propiedad de valor por familia |
| `IBAN` solo admite formato enmascarado (`ES91****************1332`) y su `regex_detect` no reconoce un IBAN completo | La especificación pide guardar solo el IBAN enmascarado; un IBAN completo pegado no se convierte en entidad `IBAN` |
| `regex_detect` y `validation` usan la sintaxis común de JavaScript y RE2, sin banderas en línea | El cliente detecta al pegar (JS) y el servidor valida (RE2) con el mismo texto; el verificador rechaza lo que no sea portable o que RE2 no admita |
| Iconos: SVG de Lucide (ISC), uno por tipo o reutilizado, con su aviso de licencia en `plugins/core/icons/LICENSE-lucide.txt` | Licencia libre y trazo coherente (DESIGN_SYSTEM §5) |
| El id de icono de un tipo es el propio id del tipo: `GET /api/catalog/icons/rastro.Domain.svg` | El cliente no necesita saber en qué paquete ni carpeta está el fichero |
