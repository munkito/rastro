# Requisitos de Rastro

Versión 0.1 · 17/12/2026 · Alcance: **MVP = F0 + F1 + F2** (ver el plan interno). Lo posterior aparece al final solo como referencia.
Fuente: la especificación original (no publicada). Si algo de aquí contradice la especificación, manda la especificación y este documento se corrige.

## 1. Para quién y para qué

- **Usuario principal:** el propietario, para uso personal. Es un analista que investiga infraestructura (dominios, DNS, IP, ASN, certificados) con fuentes públicas o gratuitas.
- **Roles previstos:** `admin`, `analyst`, `viewer` y `auditor` (este último solo lee la auditoría). Aunque el uso sea personal, el MVP implementa los roles porque la especificación los exige y condicionan el modelo de datos.
- **Problema que resuelve:** expandir un grafo de entidades consultando fuentes, sabiendo siempre de dónde salió cada dato, sin el límite de unas 5.000 entidades de las herramientas web existentes y con el cumplimiento RGPD integrado.

## 2. Convenciones

- Cada requisito tiene un id (`F0-03`, `RNF-05`…) y un **criterio de aceptación (CA)** que se puede comprobar con una prueba automática o con una prueba manual descrita.
- «Debe» es obligatorio en el MVP. «Puede» es opcional.

## 3. F0 — Base

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F0-01 | Monorepo con la estructura de la especificación (sección 2) | Existen `apps/web`, `apps/api`, `apps/worker`, `packages/sdk-python`, `packages/schema`, `plugins/core`, `plugins/examples`, `mcp`, `scripts` y `docs`; CI comprueba que ningún fichero de código pasa de 550 líneas |
| F0-02 | `docker compose up` levanta api, worker, web, postgres, redis y caddy | En una máquina limpia, con `.env` creado a partir de `.env.example`, `docker compose up -d` deja los 6 servicios sanos (healthcheck) en menos de 3 minutos, y `https://localhost` sirve la web |
| F0-03 | CI con lint, tipos y tests de Python y TypeScript | Un PR con un error de tipos, de lint o un test en rojo falla en CI; uno correcto pasa |
| F0-04 | Usuarios locales con contraseña Argon2id | El hash guardado empieza por `$argon2id$`; un login con la contraseña incorrecta devuelve 401 y no dice si el usuario existe. 10 fallos desde una IP bloquean esa IP para ese usuario (y la IP entera), pero no al usuario desde otras IPs |
| F0-05 | MFA TOTP para usuarios locales | Con MFA activado, el login sin el código o con un código incorrecto falla; con un código válido entra. Un código no se puede reutilizar en la misma ventana. Activar el MFA pide la contraseña actual. Tras 5 códigos incorrectos, el paso TOTP se bloquea 15 min (429); al activar el MFA rige el mismo límite de intentos y los fallos se auditan (`auth.mfa_enable_failed`) |
| F0-06 | Sesiones con rotación | El id de sesión cambia al hacer login y al elevar privilegios; el logout invalida la sesión en el servidor. Cambiar la contraseña, activar el MFA o desactivar al usuario invalida todas sus demás sesiones, incluidas las que ya no estén en el índice. Una sesión no vive más de 7 días aunque se use. Como mucho 20 sesiones por usuario |
| F0-07 | RBAC global y por caso | Un `viewer` no puede modificar un grafo (403); un usuario sin pertenencia a un caso no lo ve en listados ni por id (404); `auditor` solo lee la auditoría |
| F0-08 | Casos con finalidad, base jurídica, retención, fecha de revisión, miembros, etiquetas y estado | No se puede crear un caso sin finalidad ni base jurídica (422). Con «interés legítimo» es obligatorio el texto de ponderación |
| F0-09 | Varios grafos por caso | Se crean, renombran y borran grafos dentro de un caso; borrar un caso pide confirmación y queda en auditoría |
| F0-10 | Registro de auditoría append-only | No existe ruta de API ni opción de UI para editar, borrar o desactivar entradas; la tabla rechaza UPDATE y DELETE a nivel de BD (trigger o permisos); login, creación de casos y cambios de rol quedan registrados con quién, qué, cuándo y caso |
| F0-11 | i18n español e inglés, español por defecto | Todos los textos de la UI salen de ficheros de traducción; una prueba falla si falta una clave en `en` |
| F0-12 | Logs JSON estructurados y métricas Prometheus | `GET /metrics` responde en formato Prometheus; los logs de la API son JSON válido línea a línea y no contienen contraseñas ni tokens (prueba con un secreto de prueba) |

## 4. F1 — Grafo y edición

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F1-01 | **Spike de render con sigma v4** antes del resto de F1 | ADR en `docs/adr/` con fps medidos en el PC de referencia (i7-1355U, Iris Xe, 1920×1080) para 50k nodos y 100k enlaces con iconos y LOD. Si no se llega a 30 fps: entre 25 y 30, se acepta con más simplificación a zoom lejano; por debajo de 25, se para y se propone una alternativa medida |
| F1-02 | Catálogo de tipos de entidad en YAML validado por JSON Schema | Al menos 40 tipos en las 8 categorías de la especificación (3.1); CI valida todos los YAML; un YAML con un `base` inexistente o una herencia circular falla la validación |
| F1-03 | Herencia de tipos | Un transform definido sobre `rastro.DNSName` aparece en `rastro.MXRecord`; uno sobre `rastro.Unknown` aparece en todos |
| F1-04 | Tipos generados para TypeScript | `packages/schema` genera tipos TS desde los YAML; CI falla si los tipos generados no están al día |
| F1-05 | Lienzo con paleta de entidades por categorías y buscador | Arrastrar un tipo al lienzo crea una entidad con su `sample_value` |
| F1-06 | Edición de entidades y enlaces | Crear, editar (doble clic edita el valor), borrar, fijar (pin) y multiselección (rectángulo, lazo, Ctrl+clic) |
| F1-07 | Pegar texto detecta tipos con `regex_detect` | Pegar 1.000 IP, dominios o emails mezclados crea 1.000 entidades del tipo correcto en menos de 3 s en el cliente (NFR de la especificación) |
| F1-08 | **Fusión** como función pura, **solo en el servidor** | Tests que cubren las 5 reglas de la sección 3.2: subtipo conserva el más específico, normalización (dominio en minúsculas sin punto final, IP canónica, email en minúsculas, teléfono E.164), conflictos `strict` que impiden fusionar, propiedades `loose` con historial, notas concatenadas con autor, bookmark más reciente, peso máximo, procedencia acumulada, enlaces reasignados y duplicados con `count` sumado. La función es determinista: mismo orden de entrada, mismo resultado |
| F1-09 | Registro de operaciones append-only | Cada cambio es una operación con id, autor, timestamp y versión del grafo; las tablas `entities` y `links` se reconstruyen a partir de las operaciones y salen idénticas (test) |
| F1-10 | Aplicación optimista (solo de las operaciones que no fusionan) y reconciliación | Crear o pegar entidades las pinta al momento como provisionales (atenuadas) y, al responder el servidor, se sustituyen por el resultado fusionado y la selección se conserva (test E2E); con dos clientes editando el mismo grafo, el que envía con una versión antigua recibe las operaciones pendientes y converge al mismo estado (test de concurrencia); reenviar una operación con el mismo id no la duplica |
| F1-11 | Deshacer y rehacer ilimitado en la sesión | Deshacer N operaciones y rehacerlas deja el grafo igual que antes (test de propiedad) |
| F1-12 | Movimientos agrupados | Arrastrar un nodo durante 2 s genera como mucho una operación `move` por cada ventana de debounce, no una por fotograma |
| F1-13 | Persistencia | Recargar la página conserva entidades, enlaces, posiciones, notas y bookmarks |
| F1-14 | Panel de detalle | Muestra y permite editar propiedades, nota (markdown), bookmark, peso, overlays y la **procedencia** de la entidad o del enlace seleccionado |
| F1-15 | Vista de lista virtualizada | Lista 50.000 entidades con desplazamiento fluido, ordenable y filtrable por columna |
| F1-16 | Atajos de teclado | `?` muestra la ayuda de atajos; todos los paneles y menús se pueden usar con teclado |

## 5. F2 — Motor de transforms

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F2-01 | SDK `rastro-sdk` con el decorador `@transform` de la sección 6.1 | Un transform de ejemplo con todos los campos del decorador se registra y aparece en el catálogo; si falta `id`, `input` o `version`, falla al cargar con un error claro |
| F2-02 | `TransformContext` | Ofrece límite, settings, API key descifrada, cliente HTTP con timeout, reintentos y rate limit, `progress()`, `log()`, `raw()` y cancelación cooperativa. La API key nunca aparece en logs, errores ni procedencia (test con una clave de prueba) |
| F2-03 | Menú contextual de transforms | Clic derecho en una o varias entidades muestra los transforms aplicables (incluidos los heredados), agrupados por set, con selector de límite (12, 50, 256, 1.000, 10.000) y «Ejecutar todos» del set |
| F2-04 | Cola en Redis (arq) y resultados en streaming por WebSocket | Los resultados se ven en el grafo según llegan, con la fusión aplicada; el panel «Salida de transforms» muestra el log en tiempo real |
| F2-05 | Cancelación y timeout | Se puede cancelar una ejecución o un lote; un transform que supera su timeout termina con error visible sin romper el resto del lote |
| F2-06 | Caché por (transform, versión, valor de entrada exacto, settings, caso) con TTL | La segunda ejecución idéntica **en el mismo caso** dentro del TTL no hace petición externa (test con respx) y lo indica en la salida. La caché no se comparte entre casos |
| F2-07 | Cuotas diarias y mensuales por usuario y por API key | Al superar la cuota, la ejecución se rechaza con un mensaje claro; el contador es visible en la UI |
| F2-08 | API keys cifradas con AES-256-GCM | En BD solo hay texto cifrado y el nonce; sin la clave maestra (variable de entorno) no se descifra; rotar la clave maestra se puede hacer con un script |
| F2-09 | Procedencia por nodo y enlace | Cada entidad y enlace creado por un transform guarda los campos de la sección 3.4; el `raw_response_sha256` coincide con el SHA-256 de la respuesta guardada |
| F2-10 | `personal_data=true` exige base jurídica | Un transform marcado así se rechaza en un caso sin base jurídica válida y queda en auditoría |
| F2-11 | Protección SSRF en el cliente HTTP común | Peticiones a 127.0.0.0/8, 10/8, 172.16/12, 192.168/16, 169.254/16 (metadatos de la nube), ::1, fc00::/7 y fe80::/10 se bloquean, también tras una redirección y tras resolver DNS (sin rebinding); el admin puede permitir rangos de forma explícita |
| F2-12 | Transforms 1–6 de la sección 6.4 | DNS (A, AAAA, MX, NS, TXT, CNAME, SOA), PTR, RDAP/WHOIS, crt.sh, Shodan InternetDB y RIPEstat. Cada uno con tests de respuestas grabadas, sin red en CI. Sus condiciones de uso verificadas y anotadas en `docs/fuentes.md` |
| F2-13 | **Criterio de cierre del MVP** | Desde el menú contextual se ejecuta en cadena Domain → IPv4 → AS con streaming, y la procedencia de cada nodo es visible en el panel de detalle |
| F2-14 | Página de administración mínima | Lista los transforms instalados, permite activarlos y desactivarlos, editar settings globales y gestionar API keys (de la organización o del usuario). Los settings marcados `admin_only` (p. ej. `core.dns.resolver`) solo los fija un admin: una ejecución que los traiga da 403 `admin_only_setting` |
| F2-15 | Auditoría de ejecuciones | Cada ejecución registra usuario, caso, transform, versión y entidad de entrada |

## 5b. F3a — Analizar (aprobado el 19/12/2026, ver F3-DISEÑO.md)

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F3a-01 | Selección por relación | Desde la selección: padres, hijos, vecinos y vecinos a N saltos (1 a 10), todos del mismo tipo e invertir. Padres e hijos siguen la dirección del enlace; `both` y `none` valen en los dos sentidos. Sin repetir entidades |
| F3a-02 | Camino más corto | Entre dos entidades seleccionadas, resalta un camino de menos saltos (enlaces y entidades). Se puede respetar la dirección o no. Sin camino, se dice. Con 50.000 entidades responde en menos de 200 ms |
| F3a-03 | Ocultar, mostrar y aislar | Ocultar la selección, mostrar todo y aislar (ocultar lo demás). Solo cambia la vista: no crea operaciones ni se guarda |
| F3a-04 | Zoom a la selección | Encuadra lo seleccionado con margen |
| F3a-05 | Filtros | Por tipo, propiedad (=, ≠, contiene, regex, >, <, entre fechas), bookmark, peso, transform de origen y fecha de procedencia, combinables con Y/O. El resultado se puede resaltar, seleccionar u ocultar el resto. Una regex inválida o de más de 200 caracteres se explica y no se aplica |
| F3a-06 | Búsqueda en el grafo | Busca en valor y propiedades sin distinguir mayúsculas ni acentos. Resalta las coincidencias, las cuenta y permite ir a la siguiente y a la anterior |
| F3a-07 | Layouts | Orgánico (con parar y reanudar), jerárquico (dirección configurable), ortogonal, circular y en bloque por tipo, sobre todo el grafo o la selección. Las fijadas no se mueven. El cálculo no bloquea la interfaz más de 100 ms seguidos, y el resultado se deshace de una vez. Con ≤ 50 entidades en un lienzo de 1440×900, tras cualquier distribución y su encuadre se leen todas las etiquetas sin solapes, también con la leyenda de «Ver por» abierta (`labelFit.test.ts`, `labelFitCapture.test.ts` y, en el navegador, `e2e/labels.spec.ts`); los nodos de un camino resaltado llevan siempre etiqueta |

Decisiones de F3a tras las pruebas adversariales (19/12/2026), verificables:

- **Relaciones.** El resultado no incluye las entidades de partida. Lo oculto no cuenta: ni sale en el resultado ni sirve de paso para vecinos o caminos.
- **Camino.** Sin camino, se avisa y se quita el resaltado anterior. Con dirección, va de la primera seleccionada a la segunda.
- **Aislar** sin nada seleccionado no hace nada (no oculta todo el grafo).
- **Filtros.** «Entre» y «fecha de procedencia» con los límites al revés se entienden como el mismo intervalo. La regex distingue mayúsculas y acentos (es una expresión exacta); «contiene», «=» y «≠» no. Una condición que no sea de los tipos conocidos se rechaza con explicación.
- **Layouts.** Una coordenada rota (NaN, infinita o de más de 10⁷) no desplaza el resto; un tipo de layout desconocido falla con error, no en silencio. Hacia abajo en jerárquico/ortogonal significa padre arriba en pantalla. Jerárquico y ortogonal admiten hasta 5.000 entidades libres; por encima se pide distribuir una parte.

## 5c. F3b — Escalar (plan en F3b-PLAN.md)

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F3b-01 | Vistas guardadas | Filtros, vistas, viewlet y colecciones se guardan por grafo y usuario (`docs/api/F3b.md`). Nadie lee ni escribe las de otro; sin acceso al caso, 404; más de 64 KiB, 413 |
| F3b-02 | Búsqueda global | Solo en casos abiertos de los que el usuario es miembro (también admin). Cada búsqueda auditada. 30 por minuto y usuario; la 31.ª, 429. `%` y `_` no son comodines |
| F3b-05 | Colecciones | Las entidades del mismo tipo con exactamente los mismos vecinos, desde el umbral (25; de 5 a 500), se ven como un solo nodo cuadrado «N × Tipo» con enlaces agregados. Las fijadas, seleccionadas y ocultas no se agrupan. Desagrupar del todo o en parte se recuerda por grafo y usuario. Seleccionar un miembro lo saca y lo dice. Es solo vista: no crea operaciones |
| F3b-03 | «Ver por» (viewlets) | Tamaño y color según grado, peso, PageRank, intermediación o comunidades, calculados sobre lo visible (ocultar cambia el resultado), o según una propiedad numérica en una vista propia. Quitarlo devuelve el aspecto del tipo. Se recuerda por grafo y usuario. Colores con contraste ≥ 3:1 en los dos temas; las comunidades no dependen solo del color |

## 5c-bis. F4a — Importar y exportar datos (aprobado el 19/12/2026, plan en F4a-PLAN.md)

| ID | Requisito | Criterio de aceptación |
|---|---|---|
| F4a-01 | Exportar `.rastro` | Lo pueden `analyst` y `admin` con acceso al caso (manda el rol global: un `analyst` que en el caso es lector también exporta; `viewer` y `auditor`, 403; sin acceso, 404). Exportar, importar en un grafo vacío y volver a exportar da las mismas entidades, enlaces, notas, pesos, marcadores, posiciones y `count`. Sin evidencias salvo que se marque la casilla. Cada exportación queda auditada con su SHA-256 |
| F4a-02 | GraphML | Lo exportado lo lee `networkx.read_graphml` con los mismos nodos, enlaces y atributos. Se importan GraphML de Gephi y yEd |
| F4a-03 | CSV | Exportar da `entities.csv` y `links.csv` en UTF-8 con BOM; toda celda que empiece, o contenga tras `;`, retorno o salto de línea, un `=`, `+`, `-`, `@` (también de ancho completo), tabulador, retorno o apóstrofo lleva un apóstrofo delante de la celda entera, y al importar se quita uno (`un_neutralize`). Todo entrecomillado |
| F4a-04 | Asistente CSV/XLSX | Detecta separador (`,`, `;`, tabulador) y codificación (UTF-8, Latin-1); hoja a elegir; cada columna es entidad de un tipo, propiedad de otra columna o se ignora; enlaces entre columnas. Las filas con valores que no validan se saltan y se cuentan con su fila y motivo. Plantillas por usuario (50) |
| F4a-05 | `.mtgx` | Los tipos se cambian según una tabla editable en el asistente; los desconocidos entran como `rastro.Unknown` con sus propiedades |
| F4a-06 | Importar con seguridad | Exige escribir en el grafo y base jurídica válida al subir, al empezar y al ejecutar (403 o `error`). Más de 50 MiB, 413. Una importación activa por grafo (409) y un número limitado de análisis a la vez (hueco por importación). La vista previa del `.mtgx` se lee en streaming con tope (64 MiB descomprimidos, 2 millones de elementos, 20 s) y solo caben 2 a la vez (429 `preview_busy`). Exportar con evidencias: 48 MiB comprimidos y 64 MiB descomprimidos como mucho (413 `evidences_too_large`), una a la vez por proceso. La procedencia importada se valida y lo inválido se descarta con aviso. Un `.rastro` limita `manifest.json` (8 MiB) y `graph.json` (64 MiB) antes de leerlos, deduplica las referencias de procedencia (100 por objeto y 100.000 por importación) y comparte un único presupuesto de 200 MiB con las evidencias (pendiente en F8: bajarlo a lo que cabe en el worker). Un trabajo cancelado o que quedó en curso al reiniciar el worker pasa a `error`. Exportar: una a la vez por proceso (429 `export_busy`) y estado estimado de más de 48 MiB, 413 `export_too_large` (pendiente en F8: exportar en un proceso hijo que se pueda matar). ZIP bomba, rutas con `..`, enlaces, XML con DTD o entidades y hojas de más de 1.000 columnas o 200.000 filas dan un error claro, nunca memoria agotada. Entra entera o nada; cancelar en marcha no deja nada. Auditada (`graph.import`) |
| F4a-07 | Deshacer una importación | Un solo «Deshacer» la quita entera (también su colocación) y las entidades que se fusionaron vuelven a como estaban |
| F4a-08 | Lo importado se lee | En el grafo abierto, lo nuevo se coloca junto a su par enlazado, sin tapar lo que había, y se encuadra: con ≤ 50 entidades se leen todas las etiquetas, sin solapes. Un valor saltado dice qué tipo esperaba |

## 5c-ter. F4b — Imagen e informes (aprobado el 19/12/2026, plan en F4b-PLAN.md)

| ID | Requisito | Criterio de aceptación |
|---|---|---|
| F4b-01 | Imagen PNG | Del grafo entero (sin mover la cámara del usuario) o de lo que se ve, a 2× y como mucho 8.000 px por lado. Sale solo lo visible: lo oculto o filtrado no aparece. Leyenda opcional |
| F4b-02 | Imagen SVG | SVG válido (se analiza con un parser XML) con posiciones, colores, iconos, etiquetas y flechas; todo valor sale escapado. Con más de 5.000 entidades visibles se ofrece PNG en su lugar |
| F4b-03 | Quién saca imagen | Quien puede ver el grafo (también `viewer` y `auditor`). Cada imagen queda auditada (`graph.export_image`: formato, alcance y entidades); si el registro falla, no se descarga |
| F4b-04 | Informe PDF y DOCX | Portada (caso, finalidad, base jurídica, revisión, autor y fecha), resumen por tipo, imagen, tabla de entidades con propiedades, notas, marcadores y anexo de procedencia (fuente, transform y versión, fecha, quién, URL y SHA-256 de la respuesta, sin extractos). Del grafo o de una selección (lo elegido y los enlaces entre ello). En español o inglés. Marca de clasificación en cada página («Ninguna», «Uso interno», «Confidencial»; por defecto «Confidencial»). Sin nombre de organización |
| F4b-05 | Quién saca informe | `analyst` y `admin` con acceso al caso (manda el rol global, como F4a-01); `viewer` y `auditor`, 403; sin acceso, 404. Exige base jurídica válida. Como mucho 2.000 entidades (más: 422 con un mensaje que propone una selección o CSV). Una generación a la vez por usuario. Se descarga una vez, durante 24 h. Auditado (`graph.report`, con SHA-256) |
| F4b-06 | Informe seguro | Un valor con HTML, CSS, `file://` o una URL interna sale como texto y no se resuelve (sin red ni disco al componer). Un carácter de control no rompe el documento. El anexo de procedencia lista los registros de cada entidad y enlace. Pendiente en F8: tope de texto total del informe. El PNG que manda el navegador: como mucho 20 MiB, 8.000 px por lado y 16 Mpx en total (el cliente reencuadra a menor escala para caber), validado y recodificado; si no, 422. El informe se compone en un proceso hijo con memoria limitada que se mata al vencer el tiempo, cancelar o fallar |

## 5c-quater. F6 — Fuentes nuevas, servidores remotos y paquetes (plan en F6-PLAN.md)

| ID | Requisito | Criterio de aceptación |
|---|---|---|
| F6-01 | Contrato `active` (F6c-03) | `@transform` sin `active`, o con un valor que no sea booleano, falla al cargar el paquete con un error que lo nombra. Las fuentes de F2 y las locales son `active=False`. La API lo devuelve en `GET /api/transforms` y `GET /api/admin/transforms`. El menú marca los activos con un icono y el texto accesible «Activo: deja rastro en el objetivo» |
| F6-02 | Enriquecer la propia entidad | Un resultado con el tipo y el valor de la entrada se funde con ella. Sus propiedades se suman a la entrada, que no se mueve ni se enlaza consigo misma, y la procedencia del transform queda en la entrada |
| F6-03 | Correo → dominio (`core.email.to_domain`) | `ana@Sub.Example.COM` da el dominio `sub.example.com`, y un dominio internacionalizado sale en punycode, como lo normaliza el grafo, con el enlace «dominio». No hace ninguna petición. Un correo sin dominio válido da un error que lo dice |
| F6-04 | Texto → indicadores (`core.parse.phrase`) | De una frase saca, sin repetir: IPv4 e IPv6 válidas, dominios, correos, URL, hashes MD5, SHA-1 y SHA-256, y CVE. Entiende `hxxp://` y `[.]`. No confunde un fichero como `informe.pdf` con un dominio. Respeta el límite y avisa al recortar. Analiza el primer millón de caracteres. Pide base jurídica (`personal_data`, porque puede sacar correos) |
| F6-05 | Teléfono (`core.phone.parse`) | Añade a la propia entrada las propiedades país, tipo de línea, operador original, validez y formatos E.164, internacional y nacional. Sin prefijo, toma España. Un número imposible da un error claro. Pide base jurídica |
| F6-06 | Clave de API opcional | Un transform puede declarar `optional_api_key` (no junto a `requires_api_key`). Sin clave corre igual. Con clave, el worker la usa y gasta su cuota. La fuente acepta clave en la administración. La API lo devuelve en las dos listas de transforms |
| F6-07 | Web del objetivo (`core.web.page`, `core.web.contacts`) | Los dos son `active=True`. Consultan `robots.txt` (RFC 9309: gana la regla más específica) antes de cada petición, también en cada salto de una redirección, y no piden una página prohibida: error que lo dice; un 4xx o un fallo al leerlo cuenta como permitido (con aviso si es fallo). Solo http/https. Analizan como mucho 2 MiB del cuerpo y avisan al recortar. `page` suma a la entrada título, estado, URL final, `Server`, `X-Powered-By`, generador, tipo y la huella SHA-256 del favicon (del mismo host, ≤ 256 KiB), y da los dominios de otros hosts enlazados («enlaza a»). `contacts` (pide base jurídica) da correos de `mailto:` y del texto visible y teléfonos solo de `tel:` («publicado en»); lo que está dentro de `<script>`, `<style>` o comentarios no cuenta. Sin repetir y con el límite |
| F6-08 | Wayback (`core.wayback.domain_to_urls`) | De un dominio da sus URL archivadas («archivada») con primera captura, estado y tipo, sin repetir y con el límite. Sin capturas (cuerpo vacío) da 0 resultados, no un error |
| F6-09 | NVD (`core.nvd.cve`) | Suma al propio CVE el resumen y la descripción en inglés, la puntuación CVSS (prefiere 4.0, luego 3.1, 3.0 y 2), severidad, vector, fechas, CWE y hasta 20 CPE. Usa la clave opcional `nvd` si la hay. Un id que no sea CVE (solo dígitos ASCII, sin saltos de línea) da error sin hacer la petición; un CVE que el NVD no tiene da 0 resultados |
| F6-10 | VirusTotal (`core.virustotal.hash`, `.domain`, `.ip`, `.url`) | Necesitan la clave `virustotal` y muestran el aviso de uso no comercial. Una sola petición por entidad. Suman a la entrada los recuentos del último análisis, la reputación y la fecha; el dominio da sus IP de `last_dns_records` («resuelve (VT)») y la IP su AS («AS (VT)»). 404 da 0 resultados; clave rechazada o cuota agotada dan un error que lo dice. La clave no aparece en registros, propiedades ni errores |
| F6-11 | AbuseIPDB (`core.abuseipdb.ip`) | Necesita la clave `abuseipdb`. Suma a la IP la puntuación de abuso, los reportes y usuarios distintos de 90 días, el último reporte, uso, ISP, dominio, país, si es Tor y si está en lista blanca. Errores de clave, de petición y de cuota explicados |
| F6-12 | Servidores remotos (admin) | Solo `admin` (otros roles 403, sin sesión 401, sin CSRF 403) da de alta, cambia, desactiva y borra servidores `rastro` con nombre `^[a-z0-9_]{1,32}$` único, URL http(s) sin usuario ni consulta (≤ 2.048) y token (16–4.096 caracteres ASCII visibles). El token se guarda cifrado con la clave maestra y no sale en respuestas (solo `has_token`), auditoría, errores ni registros; rotar la clave maestra lo vuelve a cifrar. Cada cambio queda auditado |
| F6-13 | Manifiesto remoto | «Leer manifiesto» pide `GET /manifest` con el token por el cliente con protección SSRF (1 MiB, 15 s). Otro protocolo, más de 200 transforms, más de 1 MiB o JSON roto rechazan todo y conservan el manifiesto anterior; un transform sin `active` o `personal_data` booleanos, con id inválido o repetido, tipos fuera del catálogo, versión no semver, `timeout` > 60 o ajustes mal declarados se rechaza solo él, con aviso guardado. Los tipos de ajuste `int`, `float` y `bool` se tratan como `integer`, `number` y `boolean`. «Probar» informa de estado y error sin guardar nada |
| F6-14 | Transforms remotos en Rastro | Los transforms de un servidor activo salen como `remote.<servidor>.<id>` en `GET /api/transforms` y `GET /api/admin/transforms` con `remote: true` y `server` (los locales, `remote: false`), origen «Remoto: <servidor>» y caché de 1 h. Se lanzan con las mismas comprobaciones que un local (base jurídica si `personal_data`, cuotas, límite, activación por el admin). Un servidor desactivado o borrado los quita de las listas y su lanzamiento da 404 |
| F6-15 | Ejecución remota | El worker llama `POST /run/{id}` con el token, la entidad, los ajustes, el límite y `case_id_hash` (HMAC-SHA256 del caso con una clave derivada de la maestra: estable por caso, distinto del id). Valida la respuesta (≤ 5 MiB; tipos declarados en `outputs`; valores y propiedades válidos; lo demás se descarta con aviso; como mucho `limit` resultados, avisando del recorte) y la aplica con la misma fusión, caché y procedencia que un local; los `messages` van al registro del job. Un 401 da «token del servidor remoto rechazado»; otro 4xx/5xx, el texto de `error` (≤ 500 caracteres). El token no aparece en errores, registros ni evidencias |
| F6-16 | SSRF de los remotos | Un servidor en una dirección interna o reservada se bloquea al leer el manifiesto, al probarlo y al ejecutar («destino bloqueado»), salvo que su red esté en `RASTRO_EGRESS_ALLOW`. Las llamadas a remotos no pasan por las fuentes simuladas del E2E |
| F6-17 | Servidores TRX (admin) | Un `admin` da de alta un servidor de tipo `trx` con nombre, URL y token **opcional** (sin token no se manda `Authorization`; `has_token: false`); los `rastro` siguen exigiendo token (422). Su lista de transforms se escribe a mano con `PUT /api/admin/remote-servers/{id}/transforms`: mismos campos que un manifiesto más `trx_name` (`^[A-Za-z0-9_.-]{1,128}$`, salvo «.» y «..») y `version` opcional; un transform mal declarado rechaza la lista entera (422 `transforms_invalid` con un motivo por transform) y se conserva la anterior. En un servidor `rastro` da 409 `not_trx`; «Leer manifiesto» en un `trx` da 409 `trx_no_manifest`. «Probar» un `trx` hace solo un `GET` de la URL base (alcanzable si responde < 500 y no 401/403). Auditado (`remote_server.transforms_set`) |
| F6-18 | Ejecución TRX | El worker hace `POST <url>/run/<trx_name>` con XML (`text/xml`): una entidad con su tipo TRX, valor, peso y propiedades como campos, `Limits` con el límite y `TransformFields` con los ajustes. La respuesta (≤ 5 MiB) se lee solo con `defusedxml`: DTD, entidades, referencias externas, más de 32 niveles, XML mal formado o UTF-8 inválido, HTML, cuerpo vacío o un mensaje que no es TRX hacen fallar el job con un motivo claro. Los tipos se traducen con la tabla de equivalencias; un tipo desconocido llega como Frase con `trx_type` = tipo original. Se valida como F6-15 (tipos en `outputs`, límite con aviso, valores y propiedades). `Inform`, `PartialError` y `Debug` van al registro como info, aviso y depuración; `FatalError` o un mensaje de excepción TRX hacen fallar el job con su texto. Base jurídica, caché, cuotas, procedencia y SSRF como F6-14 a F6-16 |
| F6-19 | Servidor TRX de prueba | `plugins/examples/trx/` (biblioteca estándar) responde a `DominioAFraseInvertida` y `DominioATipoPropio` y corre como servicio `trx-example` del perfil `examples` (red `backend`, sin puerto publicado, token opcional `TRX_EXAMPLE_TOKEN`). No se carga como plugin del servidor. `docker compose config` funciona con y sin el perfil |
| F6-20 | Paquete instalable, solo declarativo | Un `admin` instala un `.zip` (subido o por URL) con `package.yaml`, `entities/*.yaml`, `icons/*.svg` y, como mucho, `README.md` y licencias. Cualquier otro fichero (`.py`, ejecutables, otro zip, nombres de otra forma) o un manifiesto con `transforms`, `formats` o `reports` se rechaza (422 `package_file_forbidden`, `package_nested_archive`, `package_has_code`). Topes de `safe_io`: 5 MiB el zip (`RASTRO_PACKAGE_MAX_BYTES`, 413 `package_too_large`), 200 ficheros, 20 MiB descomprimidos, proporción ≤ 100, sin rutas que salgan de la carpeta, absolutas ni de Windows, enlaces, nombres repetidos, cifrado ni nombres no UTF-8 (`zip_path`, `zip_link`, `zip_bomb`, `zip_too_many`, `zip_duplicate`, `package_name_encoding`). YAML en UTF-8, sin alias, ≤ 1 MiB (`package_yaml`). SVG como los de `core` más estrictos: ≤ 32 KiB, UTF-8, sin `script`, `foreignObject`, manejadores `on*`, `href` ni `url(...)` externos, `@import` ni DTD (`package_svg`). Nada se instala si algo falla |
| F6-21 | Firma opcional | La firma es Ed25519 sobre el SHA-256 de los bytes del zip, en un fichero aparte (campo `sig` o `sig_url`; base64 o 64 bytes en bruto), comprobada con las claves de `RASTRO_PACKAGE_TRUSTED_KEYS`. Firma válida: se instala y se guarda la huella de la clave. Sin firma: solo con `allow_unsigned: true` («Instalar sin firma»); si no, 422 `signature_required`. Firma presente que no valida (otra clave, otro zip, mal formada o sin claves de confianza): 422 `signature_invalid` **siempre**, también con `allow_unsigned` |
| F6-22 | Términos al instalar | Si el paquete declara `disclaimer` o fuentes (`sources`), sin `accept_terms: true` da 422 `terms_not_accepted` con los términos (texto y licencia de cada fuente) para mostrarlos. Al aceptarlos se guarda su SHA-256 |
| F6-23 | Instalar desde URL | `POST /api/admin/packages/from-url` descarga el zip (y la firma si se da `sig_url`) por el cliente con protección SSRF: solo http(s), sin usuario en la URL, la red interna (también tras una redirección) solo si está en `RASTRO_EGRESS_ALLOW` (422 `url_blocked`), con el tope de tamaño medido al leer (413). Un error del servidor da 422 `download_failed`. La URL que se guarda, se devuelve y se audita va sin consulta ni fragmento |
| F6-24 | Identidad y espacio de nombres | El id del paquete no puede ser uno del núcleo ni reservado (`core`, `rastro`, `remote`, `import`, `transform`, `maltego`: 409 `package_id_reserved`) ni uno ya instalado (409 `package_exists`; para actualizar, desinstalar e instalar). Todo tipo se llama `<paquete>.<Tipo>` (422 `type_namespace`) y valida junto al catálogo en uso: base existente, icono presente, prioridad de detección sin repetir (422 `package_invalid` con los problemas). Sus expresiones (`validation`, `regex_detect`) se evalúan con un motor lineal (RE2) y con un tope de 8.192 caracteres de texto: un patrón como `^(a+)+$` contra un valor hostil de 2.048 caracteres responde en menos de 1 s, y uno con referencias hacia atrás, anticipación o retrospección (salvo `^(?=.{m,n}$)` al principio de una alternativa) se rechaza con 422 `type_regex_unsupported` y la lista de patrones (`patterns`). Sus servidores remotos (`remote_servers`: `rastro` o `trx`, URL y, en `trx`, su lista de transforms) se llaman `<paquete>_…`, no llevan token (el manifiesto lo rechaza) y no chocan con servidores existentes (409 `server_name_taken`). Se dan de alta sin token, marcados con su paquete; el admin pone el token después |
| F6-25 | Desinstalar | `DELETE /api/admin/packages/{id}` da 409 `package_in_use` con el número de entidades si hay alguna de sus tipos en cualquier grafo; si no, borra el paquete, sus ficheros y sus servidores remotos. Un paquete del núcleo da 409 `package_builtin`; uno que no existe, 404 |
| F6-26 | Recarga sin reiniciar | Instalar o desinstalar sube la generación del catálogo en la BD. La instancia que lo hizo recarga en el acto; las demás API y el worker, en su siguiente petición o job (como mucho cada `RASTRO_CATALOG_CHECK_SECONDS`, 2 s). Un job que empezó con el catálogo viejo termina con su transform, pero no escribe tipos que ya no existan (se descartan con aviso) y lo demás se aplica. Un lote de la API validado con otro catálogo se reintenta una vez con el nuevo. Un paquete guardado que deja de cargar no impide arrancar: se salta y sale como `broken` |
| F6-27 | Auditoría de paquetes | `package.installed` (versión, SHA-256 del zip, huella de la firma o «sin firma», origen, URL sin consulta, términos aceptados y su hash, tipos y servidores), `package.install_rejected` (código y SHA-256) y `package.uninstalled`. Nunca un token ni la consulta de la URL |
| F6-28 | Preparar y firmar | `rastro-sdk package build <carpeta>` empaqueta solo los ficheros permitidos (avisa de los demás) y revisa el resultado como la API (también `type_regex_unsupported`); `package sign <zip> --key <clave>` escribe `<zip>.sig`; `package pubkey --key <clave>` da la clave pública para `RASTRO_PACKAGE_TRUSTED_KEYS` |
| F6-29 | Interfaz: servidores remotos | En Administración › Extensiones › «Servidores remotos» el `admin` ve nombre, tipo (Rastro o TRX), URL, interruptor de activación, si hay token (nunca su valor), nº de transforms y la última lectura con sus avisos como lista. Alta con nombre `^[a-z0-9_]{1,32}$`, URL y token (campo de contraseña; obligatorio en Rastro y opcional en TRX); edición de URL, token nuevo y activación; borrado con confirmación que nombra el servidor. El token no queda en pantalla, en ninguna caché de consultas ni de mutaciones tras guardar. `name_taken` y los 422 con campos se pegan al campo. «Leer manifiesto» (Rastro) muestra los transforms aceptados y un aviso por rechazado, y «Probar» el resultado; el 422 `manifest_rejected` se explica. En TRX, un editor JSON de la lista de transforms que muestra cada motivo del 422 `transforms_invalid` junto a su transform. Todo con teclado y con nombres accesibles que nombran el servidor |
| F6-30 | Interfaz: paquetes | En «Paquetes»: lista de incluidos e instalados con id, versión, origen, firmante o «sin firma», SHA-256 corto, nº de tipos, servidores y estado «No carga». Instalar con dos modos (subir `.zip` + `.sig` opcional, o URL + URL de firma opcional) y la casilla «Instalar sin firma» **sin marcar** con aviso del riesgo; el 422 `terms_not_accepted` muestra los términos y exige «Acepto los términos» antes de reintentar. Desinstalar con confirmación; el 409 `package_in_use` dice cuántas entidades lo usan y qué hacer. Los incluidos no se desinstalan |
| F6-31 | Interfaz: origen remoto | El menú de transforms y la administración de transforms marcan los remotos con el chip «remoto» (icono `Server`, nombre accesible «Remoto: servidor <nombre>»), junto a «activo». La administración los agrupa por servidor bajo su set `remote.<servidor>` |
| F6-32 | Un `regex_detect` hostil no cuelga la pestaña | Con un paquete instalado cuyo `regex_detect` es `^(a+)+$`, pegar `aaaa…!` (2.048 caracteres) no bloquea la interfaz más de 2 s: el análisis corre en un Web Worker, pasado el presupuesto se termina, el pegado se repite con los detectores del núcleo y el aviso dice que se omitió la detección del paquete. Las siguientes con el mismo catálogo no esperan otros 2 s, y la vista previa cancela el worker anterior con cada cambio (nunca hay más de uno vivo). Con solo tipos del núcleo no se usa ningún worker. Sin `Worker` se omite igual; nunca se evalúa una expresión de paquete en el hilo principal. Tras 300 ms se ve «Analizando lo pegado…» |
| F6sb-01 | Cliente saliente acotado | El cuerpo de una redirección no se lee; una respuesta gzip/deflate (también apilada) que pasa de `max_bytes` al descomprimir da `ResponseTooLarge` sin reservar más de un trozo de 64 KiB por encima del tope; `br`, `zstd` y codificaciones desconocidas se rechazan. La deuda del rate limit está acotada (`RateLimitBusy` si el hueco queda a más de 120 s) y una espera cancelada devuelve su ficha |
| F6sb-02 | robots.txt hostil | Un `robots.txt` con 5000 líneas `User-agent` repetidas y 5000 reglas se analiza en menos de 1 s y guarda como mucho `MAX_RULES` reglas, una vez cada una; una ruta de 29 000 caracteres con 2000 reglas con `*` se evalúa en menos de 0,5 s |
| F6sb-03 | Páginas y Wayback hostiles | Un `charset` fuera de la lista (punycode, utf-7…) se lee como UTF-8; un host de más de 253 caracteres o con etiqueta de más de 63 no se codifica; una URL archivada de más de 2048 caracteres se omite y el resto del resultado se entrega |
| F6sb-04 | Un job nunca se queda en `running` | Un sustituto UTF-16 suelto en un resultado, en un error o en un log termina el job en `done`/`error` (con U+FFFD en su lugar); cualquier excepción inesperada al aplicar el resultado lo cierra en `error` |
| F6sb-05 | `RASTRO_EGRESS_ALLOW` acotada | Solo el cliente de los transforms de servidores remotos/TRX y de los que declaran `needs_egress=True` alcanza las redes de esa lista; `core.web.page`/`contacts` y los demás locales siguen bloqueando las privadas

## 5d. F6c — Detalle por tipo y consulta manual (aprobado el 19/12/2026, tras F6b)

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| F6c-01 | Panel de detalle por tipo (Dominio, IP, AS, Correo, Persona y Organización; ver PLAN, «Ampliaciones aprobadas») | Muestra solo datos ya guardados por transforms; abrirlo no hace ninguna petición a fuentes (prueba que cuenta las peticiones); lo que falta se indica como «sin datos» con la opción de consultarlo |
| F6c-02 | Consultar una entidad a mano | Un botón lanza los transforms de datos aplicables a esa entidad, tras un aviso con la cuota que gasta; solo si alguno es activo, el aviso dice que deja rastro en el objetivo; cancelar no lanza nada; cada ejecución se audita como las demás |
| F6c-03 | Contrato `active` | Todo transform declara `active: bool` (el verificador del SDK rechaza el que no lo declare, desde F6); la interfaz y la API lo exponen |

## 6. Requisitos no funcionales (aplican al MVP)

| Id | Requisito | Criterio de aceptación |
|---|---|---|
| RNF-01 | Seguridad: OWASP ASVS nivel 2 como referencia | Validación de toda entrada con Pydantic; cabeceras de seguridad (CSP, HSTS en caddy, X-Content-Type-Options, frame-ancestors); límite de tamaño de las peticiones; como mucho 2.000 jobs pendientes por usuario (429 `too_many_pending_jobs`); WebSocket de ejecuciones con tope por usuario y por proceso y reautorización periódica |
| RNF-02 | Rendimiento de la API | p95 < 200 ms en operaciones de grafo de hasta 10.000 entidades (prueba de carga en el PC de referencia) |
| RNF-03 | Rendimiento del cliente | Insertar 10.000 entidades de un transform tarda menos de 3 s en el cliente |
| RNF-04 | Render | Ver F1-01. `e2e/bench-fps.mjs` (en `check_full.sh`) recorre 10 s de zoom y desplazamiento con 50.000 y con 100.000 entidades y falla si el peor tramo baja de 30 fps |
| RNF-05 | Privacidad | Minimización: el usuario elige qué propiedades guardar de un resultado. La purga por retención llega en F8, pero el modelo guarda desde F0 los datos que la harán posible |
| RNF-06 | Accesibilidad | Contraste WCAG AA en tema claro y oscuro; navegación por teclado en paneles y menús |
| RNF-07 | Tamaño del código | Ningún fichero de código pasa de 500 líneas (margen hasta 550), comprobado en CI |
| RNF-08 | Plugins | Toda funcionalidad de transforms vive en paquetes con `package.yaml`; el verificador de contrato común pasa para cada paquete |
| RNF-09 | Secretos | Nada en el repositorio; `.env.example` documenta cada variable; un escáner de secretos se ejecuta en CI |
| RNF-10 | Pruebas adversariales | Por cada funcionalidad, agentes independientes escriben pruebas desde este documento sin ver la implementación |

## 7. Fuera del MVP (referencia)

- **F3:** layouts, viewlets, colecciones, selección avanzada, camino más corto, filtros, búsqueda global y benchmark de 50k.
- **F4:** importar y exportar CSV/XLSX, GraphML, `.rastro`, `.mtgx`, PNG/SVG e informes.
- **F5:** machines en YAML.
- **F6:** transforms 7–12, correo → dominio, paquetes instalables, transforms remotos y adaptador TRX XML (con interfaz preparada para JSON).
- **F6b** (en tres subfases, aprobado el 19/12/2026): **F6b-1**, infraestructura y reputación sin clave (fuentes 13–25, LeakIX, XposedOrNot); **F6b-2**, fuentes con clave y asistente de credenciales que abre URLs y valida; **F6b-3**, personas y organizaciones con datos personales (WHOIS inverso, GitHub, Gravatar, Hunter.io, Have I Been Pwned), revisadas juntas por RGPD.
  - **Correo → filtraciones** (aprobado el 19/12/2026). Criterios de aceptación:
    - usa XposedOrNot (activada por defecto) y Have I Been Pwned (solo con la clave del usuario);
    - es `personal_data=true`: se rechaza en un caso sin base jurídica o con la revisión vencida;
    - el resultado solo trae el nombre de cada filtración y sus fechas, nunca contraseñas ni datos filtrados, lo que se
      comprueba con una respuesta grabada que sí los incluye;
    - cada consulta deja una entrada en la auditoría.
  - **Fuentes añadidas por el usuario el 19/12/2026** (ver PLAN, «Ampliaciones aprobadas», y `docs/fuentes.md`):
    WHOIS inverso, SecurityTrails, GitHub, Gravatar, FOFA, ZoomEye, Netlas, Criminal IP, BinaryEdge, LeakIX, BuiltWith,
    Wappalyzer y Hunter.io. Criterios de aceptación:
    - cada una tiene sus condiciones, cuotas y licencia verificadas en su documentación oficial y anotadas en
      `docs/fuentes.md` antes de implementarla; si ha cerrado o cambiado, se dice y se propone sustituta;
    - Wappalyzer (análisis en directo de la web) declara `active=true`; las demás, `active=false`;
    - Hunter.io, Gravatar, GitHub (correos y personas) y WHOIS inverso por correo o titular son `personal_data=true`;
    - las que necesitan clave vienen desactivadas hasta que el usuario la introduce con el asistente;
    - las de jurisdicción fuera de la UE con especial riesgo (FOFA y ZoomEye, en China) vienen desactivadas por defecto y,
      al activarlas, la administración avisa de que se envían a ese tercero los indicadores de la investigación.
- **Correo → dominio** (F6, aprobado el 19/12/2026). Criterios de aceptación:
  - es local, sin peticiones salientes y `personal_data=false`;
  - `ana@Sub.Example.COM` da el dominio `sub.example.com`;
  - un correo sin `@` válido devuelve un error explicado, sin entidades.
- **F7:** servidor MCP; después, el asistente IA de la UI.
- **F8:** retención y purga, endurecimiento y documentación de usuario.
- **F9:** colaboración en tiempo real.
- **Fuera del producto:** marketplace, facturación, app de escritorio, monitorización social y scraping con login.

## 8. Abierto

Nada abierto. Decidido el 17/12/2026:

- **A1.** OIDC queda fuera del MVP: solo usuarios locales con Argon2id y TOTP. Se podrá añadir como plugin de autenticación.
- **A2.** Caché con TTL de 24 h por defecto, configurable por transform. Sin cuota para las fuentes sin clave, salvo su propio rate limit. Las cuotas por clave se fijan al dar de alta cada clave.
