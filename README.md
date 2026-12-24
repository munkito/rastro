# Rastro

*[English version](README.en.md)*

[![Licencia: AGPL-3.0](https://img.shields.io/badge/licencia-AGPL--3.0-blue.svg)](LICENSE)
[![SDK y paquetes: Apache-2.0](https://img.shields.io/badge/SDK%20y%20paquetes-Apache--2.0-green.svg)](plugins/LICENSE)

> **Estado del proyecto:** versión inicial (0.1.0), desarrollada por una sola persona. Por ahora no hay integración
> continua pública: todas las comprobaciones (unitarias, adversariales, E2E y rendimiento) se pasan en local con
> `scripts/check_full.sh`. Úsalo bajo tu responsabilidad y lee el [aviso legal](docs/AVISO-LEGAL.md) antes de investigar.

Plataforma self-hosted de análisis de vínculos e investigación OSINT. Un grafo de entidades tipadas (dominios, IP,
correos, personas, organizaciones…) que se amplía consultando fuentes de datos, guarda la procedencia de cada dato y
trae integrado el cumplimiento del RGPD: finalidad y base jurídica por caso, retención con purga y auditoría de todo.

![Grafo con PageRank](docs/capturas/F3b/01-pagerank.png)

## Qué hace

- **Grafo** en el navegador con 50.000 entidades o más, deshacer y rehacer, y varios diseños (orgánico, jerárquico…).
- **Transforms:** consultas a fuentes (DNS, RDAP, certificados, reputación, registros mercantiles, sanciones,
  filtraciones…) que añaden entidades y enlaces con su procedencia. Cada fuente es un paquete que se activa o desactiva.
- **Panel por tipo:** lo que ya se sabe de cada entidad, con la fuente de cada dato, sin lanzar consultas al abrirla.
- **Machines:** cadenas de transforms en YAML, con pausa, triggers y programación.
- **Análisis:** caminos, comunidades, centralidad, búsqueda y filtros.
- **Importar y exportar:** CSV y XLSX con asistente, GraphML, `.mtgx` y formato propio; imagen PNG o SVG e informes
  PDF o DOCX.
- **Servidor MCP** opcional para asistentes IA, con aprobación humana de cada acción.
- **Seguridad y cumplimiento:** roles (admin, analyst, viewer, auditor), MFA, claves cifradas, peticiones salientes
  protegidas contra SSRF, retención y auditoría exportable.

| | |
|---|---|
| ![Datos de una entidad con su fuente](docs/capturas/F8/procedencia-dato-transform.png) | ![Menú de transforms](docs/capturas/F2/01-menu-transforms.png) |
| ![Editor de machines](docs/capturas/F5/machines-lista.png) | ![Asistente de importación](docs/capturas/F4a/02-asistente-mapeo.png) |

## Fuentes incluidas

55 fuentes en 14 paquetes, con 60 transforms. Cada paquete se activa o desactiva desde *Administración → Paquetes*, y
una fuente con clave no se consulta hasta que pones la suya.

| Paquete | Fuentes | Sin clave | Clave opcional | Clave gratuita | De pago | Al instalar |
|---|---|---:|---:|---:|---:|---|
| `core` | DNS, RDAP, crt.sh, Shodan InternetDB, RIPEstat, correo desechable, NVD, VirusTotal, AbuseIPDB | 6 | 1 | 2 | — | Activado |
| `infra` | Team Cymru, nodos de salida de Tor, permutaciones de dominio, mnemonic PassiveDNS, PeeringDB, LeakIX, GreyNoise | 3 | 4 | — | — | Activado |
| `vulns` | CISA KEV, FIRST EPSS, OSV.dev, CIRCL hashlookup | 4 | — | — | — | Activado |
| `registries` | GLEIF, SEC EDGAR, Wikidata, BOE · BORME, Companies House | 4 | — | 1 | — | Activado; el índice del BORME, apagado |
| `sanctions` | Listas de sanciones de la UE, OFAC y ONU (copia local) | 3 | — | — | — | Activado |
| `crypto` | mempool.space, Blockstream Esplora, Etherscan | 2 | — | 1 | — | Activado |
| `geo` | Nominatim, IPinfo Lite, MaxMind GeoLite2 | 1 | — | 2 | — | Activado; GeoLite2, apagado |
| `breaches` | XposedOrNot, Have I Been Pwned | 1 | — | — | 1 | Activado |
| `people` | GitHub, Gravatar | — | 2 | — | — | Activado |
| `contacts` | Hunter.io, ViewDNS, WhoisXML API | — | — | 3 | — | Activado |
| `webtech` | Huellas abiertas de Wappalyzer, BuiltWith | 1 | — | — | 1 | Activado |
| `threatintel` | abuse.ch, AlienVault OTX, urlscan.io, Hybrid Analysis, Pulsedive | — | — | 5 | — | **Apagado** |
| `exposure` | Shodan, Censys, SecurityTrails, Netlas, Criminal IP | — | — | 4 | 1 | **Apagado** |
| `exposure_cn` | FOFA, ZoomEye (proveedores bajo jurisdicción china) | — | — | 2 | — | **Apagado** |
| **Total** | 55 | **25** | **7** | **20** | **3** | |

- **Clave opcional:** funciona sin clave, con menos cuota o menos datos.
- **Clave gratuita:** pide registrarse. Muchas solo permiten uso personal o no comercial, y algunas (ViewDNS, WhoisXML)
  dan muy poca cuota gratis.
- **De pago:** Have I Been Pwned (suscripción), BuiltWith (créditos) y la API de Shodan (plan de pago).
- **Apagados al instalar:** los paquetes `threatintel`, `exposure` y `exposure_cn`, que piden aceptar sus condiciones
  al activarlos, y los conjuntos de datos del índice del BORME y de GeoLite2.

Las condiciones de uso, los límites y la fecha en que se comprobó cada fuente están en [docs/fuentes.md](docs/fuentes.md).

## Requisitos

- Docker con **Compose v2**.
- **Memoria:** 4 GiB libres como mínimo. Los límites del `docker-compose.yml` suman unos 2,75 GiB (API 512 MiB,
  worker 1 GiB, PostgreSQL 1 GiB y Redis 256 MiB), más Caddy y la web, que gastan poco. Para construir las imágenes
  conviene tener 8 GiB.
- **Disco:** unos 3 GB para las imágenes, más lo que ocupen tus casos.
- **Equipo de referencia:** donde se desarrolla y se prueba, un PC con Ubuntu, 12 hilos y 15 GiB de RAM. El banco de
  rendimiento abre ahí un grafo de 100.000 entidades a más de 40 fps.

## Arrancar

```bash
cp .env.example .env    # rellena POSTGRES_PASSWORD, REDIS_PASSWORD, RASTRO_MASTER_KEY y RASTRO_BOOTSTRAP_ADMIN_PASSWORD
openssl rand -base64 32 # genera RASTRO_MASTER_KEY (32 bytes en base64)
docker compose up -d --build
```

Abre https://localhost (el certificado es interno: acepta el aviso del navegador) y entra con el administrador que
pusiste en `.env`. Si el puerto 80 o el 443 están ocupados, cambia `RASTRO_HTTP_PORT` y `RASTRO_HTTPS_PORT`.

- **`RASTRO_CONTACT_EMAIL`:** pon un correo de contacto. Algunas fuentes públicas (SEC, Wikidata, Nominatim) exigen
  identificarse y, sin él, no se consultan.
- **Claves de las fuentes:** desde *Administración → Transforms* o con `scripts/credenciales.py set <fuente>`. Nunca
  en el repositorio.
- **Guarda `RASTRO_MASTER_KEY`:** si se pierde, no se pueden descifrar las claves ni los secretos MFA.

### Actualizar

```bash
git pull
docker compose up -d --build
```

Las migraciones de la base de datos se aplican solas al arrancar la API (`alembic upgrade head`). Antes de actualizar,
haz una copia de la base de datos y de `.env`.

### Antes de exponerlo en una red

Por defecto Rastro escucha en los puertos 80 y 443 de todas las interfaces, con un certificado interno pensado para
probar en local. Para dar acceso a otras personas:

1. Pon tu dominio en `RASTRO_SITE_ADDRESS` y `RASTRO_PUBLIC_URL`, y tu correo en `RASTRO_TLS`: Caddy pedirá un
   certificado público por ACME (los puertos 80 y 443 deben llegarle). Sin `RASTRO_TLS` usa su certificado interno,
   que los navegadores no reconocen: cualquiera en la red podría suplantarlo.
2. Limita el acceso con un cortafuegos o una VPN; no hace falta que sea público en Internet.
3. Activa MFA para las cuentas y crea usuarios con el rol mínimo que necesiten.
4. Haz copias de seguridad de la base de datos y de `.env` (sobre todo de `RASTRO_MASTER_KEY`).
5. Si va detrás de otro proxy, ajusta `RASTRO_TRUSTED_PROXIES`.

## Servidor MCP (para asistentes IA)

Rastro trae un servidor MCP para que un asistente IA (Claude Code, Claude Desktop u otro cliente MCP) consulte tus casos
y proponga acciones que una persona aprueba. **Viene apagado por defecto.** Para usarlo:

1. Pon `RASTRO_MCP_ENABLED=true` en `.env` y reinicia la API (`docker compose up -d api`).
2. Crea un token de agente en *Mi cuenta → Acceso de agentes (MCP)*. Se muestra una sola vez.
3. En cada caso que quieras abrir al agente, activa **«Acceso del agente»** (también viene apagado; solo lo cambia el
   dueño del caso o un admin).
4. Conecta el cliente a `https://<host>/mcp` con la cabecera `Authorization: Bearer <token>`.

Cómo conectar cada cliente, las herramientas y el certificado local: [mcp/README.md](mcp/README.md).

## Uso responsable

Rastro sirve para investigar con un fin legítimo y documentado. Lee el [aviso legal y de uso responsable](docs/AVISO-LEGAL.md)
antes de usarlo. En resumen:

- Quien lo despliega y lo usa es responsable de tener una **base jurídica** para tratar datos personales (RGPD) y de
  respetar la finalidad y el plazo de retención de cada caso.
- Está prohibido usarlo para acosar, perseguir o vigilar a personas de forma ilegal.
- Cada fuente tiene sus propias condiciones de uso (algunas solo permiten uso personal o no comercial). Quien activa
  una fuente y pone su clave las acepta y debe cumplirlas. Ver [docs/fuentes.md](docs/fuentes.md).

## Desarrollo

```bash
uv sync --all-packages                  # Python 3.12
uv run pytest                           # necesita Postgres en :55432 y Redis en :56379
cd apps/web && npm ci && npm run dev    # interfaz con proxy a la API en :8000
scripts/check_push.sh                   # comprobaciones antes de subir cambios
```

Cómo contribuir: [CONTRIBUTING.md](CONTRIBUTING.md). Documentación: [usuario](docs/usuario/README.md),
[requisitos](docs/REQUIREMENTS.md), [diseño](docs/SYSTEM_DESIGN.md), [arquitectura](docs/ARCHITECTURE.md),
[sistema de diseño](docs/DESIGN_SYSTEM.md), [crear transforms](docs/desarrollo-transforms.md) y
[changelog](docs/CHANGELOG.md).

## Hoja de ruta

- **Asistente IA en la interfaz:** un panel de chat con un modelo configurable y las mismas herramientas que el servidor
  MCP. Resumirá la investigación, responderá preguntas sobre el grafo, propondrá los siguientes transforms (que el
  usuario aprueba antes de ejecutarlos) y ayudará a limpiar duplicados. Se podrá desactivar por caso y avisará de que el
  contenido se envía al proveedor del modelo.

## Seguridad

Para avisar de una vulnerabilidad, sigue [SECURITY.md](SECURITY.md). No abras una issue pública.

## Licencia

- **Núcleo** (API, worker, interfaz web y servidor MCP): [GNU Affero General Public License v3.0](LICENSE)
  (`AGPL-3.0-only`). Si ofreces Rastro modificado como servicio en red, tienes que ofrecer a sus usuarios el código
  fuente de tu versión; la interfaz enlaza al código fuente (`RASTRO_SOURCE_URL`).
- **SDK** (`packages/sdk-python`) **y paquetes de fuentes** (`plugins/`): [Apache-2.0](plugins/LICENSE). Puedes
  escribir paquetes propios para Rastro, incluso cerrados, sin quedar sujeto a la AGPL.

Las licencias de las dependencias están en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Rastro no está afiliado, patrocinado ni respaldado por ningún fabricante de otras herramientas de análisis de
vínculos. Los nombres de productos y fuentes de terceros que aparecen en la documentación y el código (por ejemplo, para
la compatibilidad con el protocolo TRX y el formato `.mtgx`) son marcas de sus propietarios y se usan solo para
identificarlos.
