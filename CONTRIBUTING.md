# Cómo contribuir

*English summary below.*

Gracias por querer mejorar Rastro. Antes de empezar algo grande, abre una issue para hablarlo.

## Reglas del proyecto

- **Todo lo funcional va en paquetes** (`plugins/<paquete>`): una fuente nueva o un tipo de entidad nuevo es un paquete,
  no un cambio en el núcleo. Cada paquete tiene su `package.yaml`, sus pruebas y pasa `uv run rastro-sdk verify
  plugins/<paquete>`. Guía: [docs/desarrollo-transforms.md](docs/desarrollo-transforms.md).
- **Ningún fichero de código pasa de 500 líneas**, pruebas incluidas. Si va a pasar, se divide por responsabilidad.
- **Pruebas primero** en el núcleo (modelo de entidades, fusión, transforms, machines, importación y exportación).
  Los transforms se prueban con respuestas grabadas (respx), nunca con llamadas reales.
- **Documentación al día:** si cambias un requisito, un flujo, un dato o un componente visual, actualiza
  `docs/REQUIREMENTS.md`, `docs/SYSTEM_DESIGN.md`, `docs/ARCHITECTURE.md` o `docs/DESIGN_SYSTEM.md` en el mismo cambio,
  y añade una línea a `docs/CHANGELOG.md`.
- **Decisiones relevantes**, en un ADR: `docs/adr/NNNN-titulo.md`.
- Código e identificadores en inglés; documentación y textos de la interfaz en español, con su traducción al inglés.
- **Nunca** subas secretos, claves de fuentes ni datos personales reales. Usa `example.com`, `192.0.2.0/24` y nombres
  inventados en las pruebas.
- No uses nombres, logotipos, iconos ni textos de otras herramientas comerciales. La compatibilidad de protocolo (TRX,
  `.mtgx`) sí está permitida.

## Preparar el entorno

```bash
uv sync --all-packages
docker run -d --rm --name rastro-testpg -e POSTGRES_USER=rastro -e POSTGRES_PASSWORD=test -e POSTGRES_DB=rastro -p 55432:5432 postgres:16-alpine
docker run -d --rm --name rastro-testredis -p 56379:6379 redis:7.2-alpine
cd apps/web && npm ci
```

## Antes de abrir un pull request

```bash
scripts/check_push.sh
```

Pasa lint, tipos, contratos, tamaño de ficheros, secretos (gitleaks) y todas las pruebas. Para cambios grandes,
`scripts/check_full.sh` añade las pruebas adversariales, el E2E y el banco de rendimiento.

- Commits convencionales (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).
- Un pull request por cambio, con qué hace, por qué y cómo se ha probado.
- Al contribuir, aceptas que tu aportación se publique con la licencia del proyecto (AGPL-3.0-only).

## Seguridad

Las vulnerabilidades no se cuentan en issues: sigue [SECURITY.md](SECURITY.md).

---

## English summary

Open an issue before large changes. Functionality goes into packages under `plugins/`, verified with
`rastro-sdk verify`. No code file over 500 lines. Tests first in the core; transforms are tested with recorded
responses. Keep the docs in `docs/` up to date in the same change. Never commit secrets or real personal data. Run
`scripts/check_push.sh` before opening a pull request. Contributions are licensed under AGPL-3.0-only.
