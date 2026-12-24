# Rastro

*[Versión en español](README.md)*

[![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-blue.svg)](LICENSE)
[![SDK and packages: Apache-2.0](https://img.shields.io/badge/SDK%20and%20packages-Apache--2.0-green.svg)](plugins/LICENSE)

> **Project status:** initial release (0.1.0), built by one person. There is no public continuous integration for now:
> every check (unit, adversarial, E2E and performance) runs locally with `scripts/check_full.sh`. Use it at your own
> risk and read the [legal notice](docs/AVISO-LEGAL.md) before investigating anyone.

Self-hosted link-analysis and OSINT investigation platform. A graph of typed entities (domains, IPs, emails, people,
organisations…) that grows by querying data sources, keeps the provenance of every fact and has GDPR compliance built
in: purpose and legal basis per case, retention with purge, and an audit trail of everything.

The interface and most documentation are in Spanish, with an English translation of the interface.

![Graph with PageRank](docs/capturas/F3b/01-pagerank.png)

## Features

- **Graph** in the browser with 50,000+ entities, undo/redo and several layouts (organic, hierarchical…).
- **Transforms:** queries to sources (DNS, RDAP, certificates, reputation, company registries, sanctions, breaches…)
  that add entities and links with their provenance. Each source is a package you can enable or disable.
- **Per-type panel:** what is already known about an entity, with the source of each fact, without querying anything
  when you open it.
- **Machines:** chains of transforms in YAML, with pause, triggers and schedules.
- **Analysis:** paths, communities, centrality, search and filters.
- **Import and export:** CSV and XLSX with a mapping wizard, GraphML, `.mtgx` and a native format; PNG or SVG images
  and PDF or DOCX reports.
- Optional **MCP server** for AI assistants, with human approval of every action.
- **Security and compliance:** roles (admin, analyst, viewer, auditor), MFA, encrypted keys, SSRF-protected outbound
  requests, retention and an exportable audit log.

| | |
|---|---|
| ![Entity facts with their source](docs/capturas/F8/procedencia-dato-transform.png) | ![Transforms menu](docs/capturas/F2/01-menu-transforms.png) |
| ![Machines](docs/capturas/F5/machines-lista.png) | ![Import wizard](docs/capturas/F4a/02-asistente-mapeo.png) |

## Included sources

55 sources in 14 packages, with 60 transforms. Each package is enabled or disabled in *Administración → Paquetes*, and
a source that needs a key is not queried until you add yours.

| Package | Sources | No key | Optional key | Free key | Paid | On install |
|---|---|---:|---:|---:|---:|---|
| `core` | DNS, RDAP, crt.sh, Shodan InternetDB, RIPEstat, disposable email, NVD, VirusTotal, AbuseIPDB | 6 | 1 | 2 | — | Enabled |
| `infra` | Team Cymru, Tor exit nodes, domain permutations, mnemonic PassiveDNS, PeeringDB, LeakIX, GreyNoise | 3 | 4 | — | — | Enabled |
| `vulns` | CISA KEV, FIRST EPSS, OSV.dev, CIRCL hashlookup | 4 | — | — | — | Enabled |
| `registries` | GLEIF, SEC EDGAR, Wikidata, BOE · BORME, Companies House | 4 | — | 1 | — | Enabled; BORME index off |
| `sanctions` | EU, OFAC and UN sanctions lists (local copy) | 3 | — | — | — | Enabled |
| `crypto` | mempool.space, Blockstream Esplora, Etherscan | 2 | — | 1 | — | Enabled |
| `geo` | Nominatim, IPinfo Lite, MaxMind GeoLite2 | 1 | — | 2 | — | Enabled; GeoLite2 off |
| `breaches` | XposedOrNot, Have I Been Pwned | 1 | — | — | 1 | Enabled |
| `people` | GitHub, Gravatar | — | 2 | — | — | Enabled |
| `contacts` | Hunter.io, ViewDNS, WhoisXML API | — | — | 3 | — | Enabled |
| `webtech` | Open Wappalyzer fingerprints, BuiltWith | 1 | — | — | 1 | Enabled |
| `threatintel` | abuse.ch, AlienVault OTX, urlscan.io, Hybrid Analysis, Pulsedive | — | — | 5 | — | **Off** |
| `exposure` | Shodan, Censys, SecurityTrails, Netlas, Criminal IP | — | — | 4 | 1 | **Off** |
| `exposure_cn` | FOFA, ZoomEye (providers under Chinese jurisdiction) | — | — | 2 | — | **Off** |
| **Total** | 55 | **25** | **7** | **20** | **3** | |

- **Optional key:** works without one, with less quota or less data.
- **Free key:** needs an account. Many allow only personal or non-commercial use, and some (ViewDNS, WhoisXML) give
  very little free quota.
- **Paid:** Have I Been Pwned (subscription), BuiltWith (credits) and the Shodan API (paid plan).
- **Off on install:** the `threatintel`, `exposure` and `exposure_cn` packages, which ask you to accept their terms
  when you enable them, and the BORME index and GeoLite2 datasets.

Terms of use, limits and the date each source was checked are in [docs/fuentes.md](docs/fuentes.md) (in Spanish).

## Requirements

- Docker with **Compose v2**.
- **Memory:** at least 4 GiB free. The limits in `docker-compose.yml` add up to about 2.75 GiB (API 512 MiB, worker
  1 GiB, PostgreSQL 1 GiB and Redis 256 MiB), plus Caddy and the web server, which use little. Building the images is
  more comfortable with 8 GiB.
- **Disk:** about 3 GB for the images, plus your cases.
- **Reference machine:** where it is developed and tested, a PC with Ubuntu, 12 threads and 15 GiB of RAM. The
  performance bench opens a 100,000-entity graph there at over 40 fps.

## Quick start

```bash
cp .env.example .env    # fill in POSTGRES_PASSWORD, REDIS_PASSWORD, RASTRO_MASTER_KEY and RASTRO_BOOTSTRAP_ADMIN_PASSWORD
openssl rand -base64 32 # generates RASTRO_MASTER_KEY (32 bytes, base64)
docker compose up -d --build
```

Open https://localhost (internal certificate: accept the browser warning) and sign in with the admin account from
`.env`. If port 80 or 443 is taken, change `RASTRO_HTTP_PORT` and `RASTRO_HTTPS_PORT`.

- **`RASTRO_CONTACT_EMAIL`:** set a contact address. Some public sources (SEC, Wikidata, Nominatim) require clients to
  identify themselves and are skipped without it.
- **Source API keys:** in *Administración → Transforms* or with `scripts/credenciales.py set <source>`. Never in the
  repository.
- **Keep `RASTRO_MASTER_KEY` safe:** without it, stored keys and MFA secrets cannot be decrypted.

### Updating

```bash
git pull
docker compose up -d --build
```

Database migrations run by themselves when the API starts (`alembic upgrade head`). Back up the database and `.env`
before updating.

### Before exposing it on a network

By default Rastro listens on ports 80 and 443 on all interfaces, with an internal certificate meant for local testing.
To give other people access:

1. Put your domain in `RASTRO_SITE_ADDRESS` and `RASTRO_PUBLIC_URL`, and your contact email in `RASTRO_TLS`: Caddy
   will get a public certificate through ACME (ports 80 and 443 must reach it). Without `RASTRO_TLS` it uses its
   internal certificate, which browsers do not trust: anyone on the network could impersonate it.
2. Restrict access with a firewall or a VPN; it does not need to be on the public Internet.
3. Turn on MFA and give each user the least privileged role they need.
4. Back up the database and `.env` (above all `RASTRO_MASTER_KEY`).
5. Behind another proxy, set `RASTRO_TRUSTED_PROXIES`.

## MCP server (for AI assistants)

Rastro ships an MCP server so an AI assistant (Claude Code, Claude Desktop or any other MCP client) can read your cases
and propose actions that a person approves. **It is off by default.** To use it:

1. Set `RASTRO_MCP_ENABLED=true` in `.env` and restart the API (`docker compose up -d api`).
2. Create an agent token in *Mi cuenta → Acceso de agentes (MCP)* (*My account → Agent access (MCP)* in English). It
   is shown only once.
3. In each case you want to open to the agent, turn on **«Acceso del agente»** (*Agent access*; also off by default,
   and only the case owner or an admin can change it).
4. Point the client at `https://<host>/mcp` with the header `Authorization: Bearer <token>`.

How to connect each client, the tools and the local certificate: [mcp/README.md](mcp/README.md) (in Spanish).

## Responsible use

Rastro is for investigations with a legitimate, documented purpose. Read the
[legal and responsible-use notice](docs/AVISO-LEGAL.md) (in Spanish, summary below) before using it:

- Whoever deploys and uses it must have a **legal basis** to process personal data (GDPR) and respect the purpose and
  retention period of each case.
- Using it to harass, stalk or unlawfully surveil people is forbidden.
- Every source has its own terms of use (some allow only personal or non-commercial use). Whoever enables a source and
  adds its key accepts them and must comply. See [docs/fuentes.md](docs/fuentes.md).

## Development

```bash
uv sync --all-packages                  # Python 3.12
uv run pytest                           # needs Postgres on :55432 and Redis on :56379
cd apps/web && npm ci && npm run dev    # UI proxying the API on :8000
scripts/check_push.sh                   # checks to run before pushing
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [user guide](docs/usuario/README.md).

## Roadmap

- **AI assistant in the interface:** a chat panel with a configurable model and the same tools as the MCP server. It
  will summarise the investigation, answer questions about the graph, propose the next transforms (which the user
  approves before they run) and help clean up duplicates. It can be turned off per case and warns that content is sent
  to the model provider.

## Security

To report a vulnerability, follow [SECURITY.md](SECURITY.md). Please do not open a public issue.

## Licence

- **Core** (API, worker, web interface and MCP server): [GNU Affero General Public License v3.0](LICENSE)
  (`AGPL-3.0-only`). If you offer a modified Rastro as a network service, you must offer its users the source code of
  your version; the interface links to the source code (`RASTRO_SOURCE_URL`).
- **SDK** (`packages/sdk-python`) **and source packages** (`plugins/`): [Apache-2.0](plugins/LICENSE). You can write
  your own packages for Rastro, even closed-source ones, without being bound by the AGPL.

Dependency licences are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Rastro is not affiliated with, sponsored or endorsed by the vendor of any other link-analysis tool. Third-party product
and source names used in the docs and code (for example for TRX protocol and `.mtgx` format compatibility) are
trademarks of their owners and are used only to identify them.
