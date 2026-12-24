# Rastro

*[English version](README.en.md)*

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
| ![Datos de una entidad con su fuente](docs/capturas/F6c/detalle-dominio-claro.png) | ![Menú de transforms](docs/capturas/F2/01-menu-transforms.png) |
| ![Editor de machines](docs/capturas/F5/machines-lista.png) | ![Asistente de importación](docs/capturas/F4a/02-asistente-mapeo.png) |

## Arrancar

Requisitos: Docker con Compose v2.

```bash
cp .env.example .env    # rellena POSTGRES_PASSWORD, REDIS_PASSWORD, RASTRO_MASTER_KEY y RASTRO_BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
```

Abre https://localhost (el certificado es interno: acepta el aviso del navegador) y entra con el administrador que
pusiste en `.env`. Si el puerto 80 o el 443 están ocupados, cambia `RASTRO_HTTP_PORT` y `RASTRO_HTTPS_PORT`.

- **`RASTRO_CONTACT_EMAIL`:** pon un correo de contacto. Algunas fuentes públicas (SEC, Wikidata, Nominatim) exigen
  identificarse y, sin él, no se consultan.
- **Claves de las fuentes:** desde *Administración → Transforms* o con `scripts/credenciales.py set <fuente>`. Nunca
  en el repositorio.
- **Guarda `RASTRO_MASTER_KEY`:** si se pierde, no se pueden descifrar las claves ni los secretos MFA.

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
