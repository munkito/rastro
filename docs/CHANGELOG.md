# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

## [F0] — 17/12/2026

### Añadido
- Monorepo: `apps/api`, `apps/worker`, `apps/web`, `packages/sdk-python`, `packages/schema`, `plugins/core`, `plugins/examples`, `mcp`, `scripts` y `docs`. El workspace de Python se gestiona con uv y el frontend con npm.
- Docker Compose con 6 servicios (caddy, web, api, worker, postgres y redis) y healthchecks. Caddy pone TLS interno, HSTS, CSP y cabeceras de seguridad, y no expone `/metrics`.
- API (FastAPI):
  - Usuarios locales con Argon2id y MFA TOTP de un solo uso, con el secreto cifrado con AES-256-GCM.
  - Sesiones en Redis con rotación al hacer login y al activar el MFA, e invalidación al cerrar sesión, cambiar la contraseña, cambiar el rol o desactivar el usuario.
  - Límite de intentos de login por usuario y por IP, y protección CSRF por cabecera.
  - RBAC global (admin, analyst, viewer, auditor) y por caso (owner, editor, viewer). Un caso ajeno da 404.
  - Casos con finalidad, base jurídica (la ponderación es obligatoria con interés legítimo) y retención; grafos vacíos.
  - Registro de auditoría append-only: un trigger en PostgreSQL rechaza UPDATE, DELETE y TRUNCATE.
  - Logs JSON, métricas Prometheus y `/api/health`. Admin inicial por variables de entorno o CLI.
- Worker arq con un job de prueba.
- Web (React 19, Vite, Tailwind, TanStack Query, i18next): login con MFA, casos, grafos, miembros, usuarios, auditoría y mi cuenta. Tema oscuro y claro, español e inglés.
- CI en GitHub Actions: ruff, mypy, import-linter, migraciones arriba y abajo, pytest, pruebas adversariales contra la API en marcha, ESLint, typecheck, Vitest, build, tamaño de ficheros y gitleaks.
- Contrato de la API en `docs/api/F0.md`. ADR 0001 (plugins) y ADR 0002 (fusión solo en el servidor).

### Corregido (revisión de interfaz por un agente separado)
- Crear un caso sin descripción daba 422: el cliente enviaba `null`.
- Inter y JetBrains Mono no se cargaban (nombre de familia equivocado).
- Token `--line-strong` para los bordes de los controles, con contraste de 3:1 o más (antes era 1.3:1).
- Errores del servidor traducidos, foco en el primer campo con error, título por pantalla y foco en el contenido al navegar.
- Móvil: navegación en dos filas, áreas táctiles de 44 px, y tablas de casos y auditoría como tarjetas.
- Estado del caso con color, miembros añadidos por nombre de usuario y diálogos con el fondo inerte.

### Seguridad (hallazgos de las pruebas adversariales, ya corregidos)
- `before_id` mayor que bigint en `/api/audit` daba 500; ahora da 422.
- Los 422 ya no devuelven el valor enviado (podía incluir una contraseña).
- El carácter nulo en textos se rechaza con 422 en vez de llegar a PostgreSQL.
- `mfa/setup` ya no puede sustituir un MFA activo.
- `X-Forwarded-For` solo se tiene en cuenta detrás del proxy (`RASTRO_TRUST_PROXY`), y se toma el último salto.
