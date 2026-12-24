# Avisos de terceros

Rastro se publica con dos licencias (decisión de su propietario, ADR 0019): el núcleo (API, worker, web y servidor MCP) con AGPL-3.0-only ([LICENSE](LICENSE)), y el SDK (`packages/sdk-python`) y los paquetes de fuentes (`plugins/`) con Apache-2.0 ([plugins/LICENSE](plugins/LICENSE), [packages/sdk-python/LICENSE](packages/sdk-python/LICENSE)). Los iconos Lucide de `plugins/core/icons` conservan su licencia ISC. Este fichero lista las dependencias **de ejecución** (no las de desarrollo) con su licencia, tal como constan en sus metadatos. Se genera con `uv run python scripts/third_party_notices.py`; no lo edites a mano.

## A tener en cuenta

- Python `brotlicffi`: solo se instala en otra plataforma; su licencia no se ha podido leer aquí.
- Python `certifi` 2026.11.20 (MPL-2.0): copyleft débil o doble licencia; se usa sin modificar y se cumple al conservar su aviso.
- Python `httpx2-jsfetch`: solo se instala en otra plataforma; su licencia no se ha podido leer aquí.
- Python `pyphen` 0.19.0 (GPL-2.0-or-later OR LGPL-2.1-or-later OR MPL-1.1): GPL-2.0+ / LGPL-2.1+ / MPL-1.1: se usa bajo LGPL o MPL (enlace dinámico); GPL-2.0+ también es compatible con AGPL-3.0.
- Python `pywin32`: solo se instala en otra plataforma; su licencia no se ha podido leer aquí.
- JS `elkjs` 0.12.2 (EPL-2.0 OR GPL-3.0-or-later): EPL-2.0 OR GPL-3.0: se usa bajo la opción GPL-3.0, compatible con AGPL-3.0.

Licencias incompatibles con AGPL: ninguna detectada. Licencias sin detectar: 0; sin instalar aquí: 3.

## Python (77 paquetes)

| Paquete | Versión | Licencia |
|---|---|---|
| alembic | 1.20.1 | MIT |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| argon2-cffi | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.2.0 | MIT |
| arq | 0.28.0 | MIT |
| asyncpg | 0.32.0 | Apache-2.0 |
| attrs | 26.1.0 | MIT |
| brotli | 1.2.1 | MIT |
| brotlicffi | ? | NO-INSTALADO (solo otra plataforma; sin verificar) |
| certifi | 2026.11.20 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| cssselect2 | 0.10.1 | BSD |
| defusedxml | 0.7.1 | PSF-2.0 |
| et-xmlfile | 2.0.0 | MIT |
| fastapi | 0.168.2 | MIT |
| fonttools | 4.69.1 | MIT |
| google-re2 | 1.1.20261208 | BSD |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT |
| hiredis | 3.5.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| httpx2-jsfetch | ? | NO-INSTALADO (solo otra plataforma; sin verificar) |
| idna | 3.22 | BSD-3-Clause |
| jinja2 | 3.1.6 | BSD |
| jsonschema | 4.26.0 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| lxml | 6.2.1 | BSD-3-Clause |
| mako | 1.4.3 | MIT |
| markupsafe | 3.0.4 | BSD-3-Clause |
| maxminddb | 3.3.0 | Apache-2.0 |
| mcp | 2.4.0 | MIT |
| mcp-types | 2.4.0 | MIT |
| openpyxl | 3.1.5 | MIT |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| phonenumbers | 9.0.45 | Apache-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| prometheus-client | 0.27.0 | Apache-2.0 AND BSD-2-Clause |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| pydantic-settings | 2.16.4 | MIT |
| pydyf | 0.13.0 | BSD |
| pyjwt | 2.15.1 | MIT |
| pyotp | 2.12.5 | MIT |
| pyphen | 0.19.0 | GPL-2.0-or-later OR LGPL-2.1-or-later OR MPL-1.1 |
| python-docx | 1.2.0 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-multipart | 0.0.37 | Apache-2.0 |
| pywin32 | ? | NO-INSTALADO (solo otra plataforma; sin verificar) |
| pyyaml | 6.0.5 | MIT |
| redis | 5.3.1 | MIT |
| referencing | 0.37.0 | MIT |
| rpds-py | 2026.9.1 | MIT |
| sqlalchemy | 2.1.10 | MIT |
| sse-starlette | 4.0.1 | BSD-3-Clause |
| starlette | 1.10.0 | BSD-3-Clause |
| structlog | 26.1.0 | MIT OR Apache-2.0 |
| tinycss2 | 1.5.1 | BSD |
| tinyhtml5 | 2.1.0 | MIT |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| uvicorn | 0.58.0 | BSD-3-Clause |
| uvloop | 0.24.0 | Apache-2.0 / MIT |
| watchfiles | 1.3.0 | MIT |
| weasyprint | 70.0 | BSD |
| webencodings | 0.6.1 | BSD |
| websockets | 17.4 | BSD-3-Clause |
| zopfli | 0.4.3 | Apache-2.0 |

## JavaScript (134 paquetes)

| Paquete | Versión | Licencia |
|---|---|---|
| @codemirror/autocomplete | 6.20.4 | MIT |
| @codemirror/commands | 6.11.2 | MIT |
| @codemirror/lang-yaml | 6.1.4 | MIT |
| @codemirror/language | 6.13.1 | MIT |
| @codemirror/state | 6.7.6 | MIT |
| @codemirror/streamparser | 6.0.0 | MIT |
| @codemirror/view | 6.44.3 | MIT |
| @fontsource-variable/inter | 5.3.2 | OFL-1.1 |
| @fontsource-variable/jetbrains-mono | 5.3.1 | OFL-1.1 |
| @lezer/common | 1.5.7 | MIT |
| @lezer/highlight | 1.2.5 | MIT |
| @lezer/lr | 1.4.14 | MIT |
| @lezer/yaml | 1.1.0 | MIT |
| @marijn/find-cluster-break | 1.0.4 | MIT |
| @sigma/node-image | 4.0.3 | MIT |
| @tanstack/query-core | 5.108.8 | MIT |
| @tanstack/react-query | 5.108.8 | MIT |
| @tanstack/react-virtual | 3.15.3 | MIT |
| @tanstack/virtual-core | 3.22.1 | MIT |
| @types/debug | 4.1.13 | MIT |
| @types/estree | 1.0.11 | MIT |
| @types/estree-jsx | 1.0.5 | MIT |
| @types/hast | 3.0.5 | MIT |
| @types/mdast | 4.0.4 | MIT |
| @types/ms | 2.1.0 | MIT |
| @types/react | 19.3.4 | MIT |
| @types/unist | 2.0.11 | MIT |
| @types/unist | 3.0.3 | MIT |
| @ungap/structured-clone | 1.4.0 | ISC |
| @yomguithereal/helpers | 1.1.1 | MIT |
| bail | 2.0.2 | MIT |
| ccount | 2.0.1 | MIT |
| character-entities | 2.0.2 | MIT |
| character-entities-html4 | 2.1.0 | MIT |
| character-entities-legacy | 3.0.0 | MIT |
| character-reference-invalid | 2.0.1 | MIT |
| comma-separated-tokens | 2.0.3 | MIT |
| cookie | 1.1.1 | MIT |
| crelt | 1.0.7 | MIT |
| csstype | 3.2.4 | MIT |
| debug | 4.4.3 | MIT |
| decode-named-character-reference | 1.3.0 | MIT |
| dequal | 2.0.3 | MIT |
| devlop | 1.1.0 | MIT |
| elkjs | 0.12.2 | EPL-2.0 OR GPL-3.0-or-later |
| estree-util-is-identifier-name | 3.0.0 | MIT |
| events | 3.3.0 | MIT |
| extend | 3.0.2 | MIT |
| graphology | 0.26.0 | MIT |
| graphology-communities-louvain | 2.0.2 | MIT |
| graphology-indices | 0.17.1 | MIT |
| graphology-layout-forceatlas2 | 0.10.1 | MIT |
| graphology-metrics | 2.4.2 | MIT |
| graphology-shortest-path | 2.1.0 | MIT |
| graphology-types | 0.24.8 | MIT |
| graphology-utils | 2.5.2 | MIT |
| hast-util-to-jsx-runtime | 2.3.7 | MIT |
| hast-util-whitespace | 3.0.0 | MIT |
| html-parse-stringify | 4.0.1 | MIT |
| html-url-attributes | 3.0.1 | MIT |
| i18next | 27.2.13 | MIT |
| inline-style-parser | 0.2.9 | MIT |
| is-alphabetical | 2.0.1 | MIT |
| is-alphanumerical | 2.0.1 | MIT |
| is-decimal | 2.0.1 | MIT |
| is-hexadecimal | 2.0.1 | MIT |
| is-plain-obj | 4.1.0 | MIT |
| longest-streak | 3.1.0 | MIT |
| lucide-react | 1.94.0 | ISC |
| mdast-util-from-markdown | 2.1.0 | MIT |
| mdast-util-mdx-expression | 2.0.1 | MIT |
| mdast-util-mdx-jsx | 3.2.2 | MIT |
| mdast-util-mdxjs-esm | 2.0.1 | MIT |
| mdast-util-phrasing | 4.1.0 | MIT |
| mdast-util-to-hast | 13.2.2 | MIT |
| mdast-util-to-markdown | 2.2.6 | MIT |
| mdast-util-to-string | 4.0.0 | MIT |
| micromark | 4.0.3 | MIT |
| micromark-core-commonmark | 2.0.4 | MIT |
| micromark-factory-destination | 2.0.1 | MIT |
| micromark-factory-label | 2.0.1 | MIT |
| micromark-factory-space | 2.1.0 | MIT |
| micromark-factory-title | 2.0.1 | MIT |
| micromark-factory-whitespace | 2.0.1 | MIT |
| micromark-util-character | 2.1.1 | MIT |
| micromark-util-chunked | 2.0.1 | MIT |
| micromark-util-classify-character | 2.0.1 | MIT |
| micromark-util-combine-extensions | 2.0.1 | MIT |
| micromark-util-decode-numeric-character-reference | 2.0.2 | MIT |
| micromark-util-decode-string | 2.0.1 | MIT |
| micromark-util-edit-map | 1.0.0 | MIT |
| micromark-util-encode | 2.0.1 | MIT |
| micromark-util-html-tag-name | 2.0.1 | MIT |
| micromark-util-normalize-identifier | 2.0.1 | MIT |
| micromark-util-resolve-all | 2.0.1 | MIT |
| micromark-util-sanitize-uri | 2.0.1 | MIT |
| micromark-util-subtokenize | 2.1.0 | MIT |
| micromark-util-symbol | 2.0.1 | MIT |
| micromark-util-types | 2.0.3 | MIT |
| mnemonist | 0.39.8 | MIT |
| ms | 2.1.3 | MIT |
| obliterator | 2.0.5 | MIT |
| pandemonium | 2.4.1 | MIT |
| parse-entities | 4.0.2 | MIT |
| property-information | 7.2.0 | MIT |
| react | 19.3.1 | MIT |
| react-dom | 19.3.1 | MIT |
| react-i18next | 18.0.3 | MIT |
| react-markdown | 10.1.0 | MIT |
| react-router | 7.18.8 | MIT |
| react-router-dom | 7.18.8 | MIT |
| remark-parse | 11.0.0 | MIT |
| remark-rehype | 11.1.2 | MIT |
| scheduler | 0.28.0 | MIT |
| set-cookie-parser | 2.7.3 | MIT |
| sigma | 4.1.2 | MIT |
| space-separated-tokens | 2.0.2 | MIT |
| stringify-entities | 4.0.5 | MIT |
| style-mod | 4.1.5 | MIT |
| style-to-object | 2.0.2 | MIT |
| trim-lines | 3.0.1 | MIT |
| trough | 2.2.0 | MIT |
| typescript | 6.0.3 | Apache-2.0 |
| unified | 11.0.5 | MIT |
| unist-util-is | 6.0.1 | MIT |
| unist-util-position | 5.0.0 | MIT |
| unist-util-stringify-position | 4.0.0 | MIT |
| unist-util-visit | 5.2.0 | MIT |
| unist-util-visit-parents | 6.1.0 | MIT |
| vfile | 6.0.3 | MIT |
| vfile-message | 4.0.4 | MIT |
| w3c-keyname | 2.2.8 | MIT |
| zustand | 5.1.0 | MIT |
| zwitch | 2.0.4 | MIT |

## Fuentes e iconos

| Recurso | Paquete | Licencia | Texto |
|---|---|---|---|
| Inter (variable) | `@fontsource-variable/inter` | OFL-1.1 | [licenses/Inter-OFL.txt](licenses/Inter-OFL.txt) |
| JetBrains Mono (variable) | `@fontsource-variable/jetbrains-mono` | OFL-1.1 | [licenses/JetBrainsMono-OFL.txt](licenses/JetBrainsMono-OFL.txt) |
| Iconos Lucide | `lucide-react` y SVG en `plugins/core/icons/` | ISC | [plugins/core/icons/LICENSE-lucide.txt](plugins/core/icons/LICENSE-lucide.txt) |

Las fuentes se incluyen en el empaquetado de la web desde `@fontsource-variable`
(importadas en `apps/web/src/ui/index.css`). La OFL permite incluirlas y
redistribuirlas con el software siempre que se conserve el aviso; no se venden
por separado.

## Imágenes de Docker

| Imagen | Uso | Licencia |
|---|---|---|
| `postgres:16-alpine` | Base de datos | PostgreSQL License (permisiva) |
| `redis:7-alpine` | Cola y caché | Ver el aviso de abajo: depende de la versión que se resuelva |
| `caddy:2-alpine` | Proxy inverso y HTTPS | Apache-2.0 |
| `python:3.12-slim` | Base de la API y el worker | PSF-2.0 (Debian y sus paquetes: licencias propias de cada uno) |
| `node:24-alpine` | Solo para compilar la web | MIT (Node.js); no queda en la imagen final |

Rastro **no distribuye** estas imágenes: el despliegue las descarga de sus
registros y cada una se rige por su licencia.

**Aviso sobre Redis.** `redis:7-alpine` es una etiqueta móvil. Redis 7.2 y
anteriores son BSD-3-Clause, pero desde la 7.4 la licencia pasó a RSALv2 / SSPLv1
(no libres y no compatibles con AGPL), y desde la 8 se añadió AGPLv3 como opción.
Quien despliega descarga la imagen, no Rastro, pero conviene **fijar
`redis:7.2-alpine`** o cambiar a **Valkey** (BSD-3-Clause, compatible con el
protocolo). El fichero `docker-compose.yml` no se ha tocado.

## Datos y fuentes externas

Las fuentes de datos que consultan los transforms (APIs, datasets) tienen sus propios términos; quien despliega Rastro responde de cumplirlos. Ver [docs/fuentes.md](docs/fuentes.md).
