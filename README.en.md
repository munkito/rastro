# Rastro

*[Versión en español](README.md)*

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
| ![Entity facts with their source](docs/capturas/F6c/detalle-dominio-claro.png) | ![Transforms menu](docs/capturas/F2/01-menu-transforms.png) |
| ![Machines](docs/capturas/F5/machines-lista.png) | ![Import wizard](docs/capturas/F4a/02-asistente-mapeo.png) |

## Quick start

Requirements: Docker with Compose v2.

```bash
cp .env.example .env    # fill in POSTGRES_PASSWORD, REDIS_PASSWORD, RASTRO_MASTER_KEY and RASTRO_BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
```

Open https://localhost (internal certificate: accept the browser warning) and sign in with the admin account from
`.env`. If port 80 or 443 is taken, change `RASTRO_HTTP_PORT` and `RASTRO_HTTPS_PORT`.

- **`RASTRO_CONTACT_EMAIL`:** set a contact address. Some public sources (SEC, Wikidata, Nominatim) require clients to
  identify themselves and are skipped without it.
- **Source API keys:** in *Administración → Transforms* or with `scripts/credenciales.py set <source>`. Never in the
  repository.
- **Keep `RASTRO_MASTER_KEY` safe:** without it, stored keys and MFA secrets cannot be decrypted.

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
