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
| `test_ratelimit.py` | Límite por par (usuario, IP) y por IP (se ejecutan siempre al final) |

## Notas operativas

- Las pruebas crean usuarios y casos con nombres aleatorios (repetibles); los casos se borran al terminar. Los usuarios y la auditoría quedan (no se pueden borrar).
- **Límite de intentos (10 fallos/5 min por par usuario-IP y por IP; desde la auditoría de seguridad del 17/12/2026 ya no hay bloqueo global por usuario):** `login(..., xff="<ip>")` fija la IP de una serie de intentos; `test_ratelimit.py` lo usa para comprobar el bloqueo del par. los logins fallidos envían un `X-Forwarded-For` aleatorio por si la API confía en él. Si no confía, todos cuentan contra la misma IP: una prueba que reciba un 429 inesperado se salta (`skip`) y `test_ratelimit.py` bloquea la IP 5 min al final. Espera 5 min o reinicia Redis entre ejecuciones completas.
- Los usuarios de cada rol (analyst, analyst2, viewer, auditor) se crean y abren sesión al inicio, antes de cualquier fallo.
- El flag `Secure` impide que un cliente httpx con cookie jar reenvíe la cookie por http, así que las pruebas gestionan la cookie `rastro_session` a mano.
- Las pruebas TOTP usan la ventana siguiente para evitar el código ya gastado al activar el MFA; si hace falta esperan al cambio de ventana (hasta 30 s).
- Antes de cada pasada completa conviene vaciar la base de Redis de pruebas (`redis-cli -n 2 flushdb`).
- Algunas aserciones son de interpretación estricta del contrato y pueden ser hallazgos menores: degradar al último owner (409), `setup` de MFA con MFA activo, valores de `X-Rastro-CSRF` distintos de «1».
