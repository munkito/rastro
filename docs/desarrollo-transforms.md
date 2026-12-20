# Desarrollo de transforms

Un transform es una función `async (entity, ctx)` marcada con `@transform` en un paquete de `plugins/`. La referencia
del decorador y del contexto está en `packages/sdk-python/rastro_sdk/transform.py` y `context.py`; `rastro-sdk verify
<carpeta>` comprueba el contrato de un paquete.

## Servidor remoto

El mismo paquete puede servirse por HTTP con el protocolo `rastro-remote/1` (contrato en `docs/api/remotos.md`):

```bash
export RASTRO_REMOTE_TOKEN=$(openssl rand -hex 32)       # obligatorio, al menos 32 caracteres
pip install 'rastro-sdk[serve]'                          # Starlette y uvicorn
rastro-sdk serve <carpeta del paquete> --host 127.0.0.1 --port 8090
```

- Sin token válido el servidor no arranca (error claro y código de salida distinto de 0). Se compara en tiempo
  constante. Por defecto escucha solo en `127.0.0.1`: para otros equipos usa `--host 0.0.0.0` y, mejor, HTTPS delante.
- **Id remoto**: la parte local del id del transform (`ejemplo.saludo.dominio_a_saludo` se publica como
  `dominio_a_saludo`). Tiene que cumplir `^[a-z0-9_]{1,64}$` y no repetirse en el paquete; si no, el servidor se
  niega a arrancar.
- Los tipos de ajuste del manifiesto usan los nombres del protocolo: `string`, `int`, `float` y `bool` (el
  `@transform` usa `integer`, `number` y `boolean`; el servidor los traduce). El `timeout` se limita a 60 s.
- `ctx.http` es un `httpx.AsyncClient` normal (sin protección SSRF): quien despliega responde de su red. `ctx.raw()`
  no guarda nada y `ctx.api_key` es `None`, así que un transform con clave de API no sirve para esto.
- Errores: 401 (token), 404 (id desconocido), 413 (cuerpo de más de 1 MiB), 422 (entrada fuera de `input`, `limit`
  fuera de 1..10000, ajuste desconocido o de tipo erróneo), 500 (excepción del transform: `{"error": "Tipo: texto"}`,
  máximo 500 caracteres y sin traceback) y 504 (el transform superó su `timeout`).
- Los resultados se recortan a `limit`.

Ejemplo completo y listo para ejecutar: `plugins/examples/remote/` (ver su README y el servicio `remote-example`
del perfil `examples` de Docker Compose). Rastro lo alcanza desde el worker, así que el operador debe permitir la
subred del servicio en `RASTRO_EGRESS_ALLOW`.
