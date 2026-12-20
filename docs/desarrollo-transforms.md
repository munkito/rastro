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
subred del servicio en `RASTRO_EGRESS_ALLOW`. Esa lista solo vale para los servidores remotos/TRX y para los
transforms locales que declaran `needs_egress=True`; los transforms del núcleo que reciben una URL del usuario
(`core.web.page`, `core.web.contacts`) no la usan y siguen bloqueando las redes privadas.

## Paquete instalable (sin código)

Un paquete que el admin instala desde Administración (F6 · E5, formato en `docs/api/F6.md` §6) lleva solo
`package.yaml`, `entities/*.yaml`, `icons/*.svg` y, si quieres, `README.md` y licencias. Sus tipos se llaman
`<paquete>.<Tipo>` y sus servidores remotos `<paquete>_…`, sin token. Los transforms en Python no se instalan así:
van como carpeta en `plugins/` al desplegar, o en un servidor remoto (sección anterior) que el paquete declara.

```bash
rastro-sdk verify mi_paquete --with plugins/core   # contrato (pide tests/, que no entra en el zip)
rastro-sdk package build mi_paquete -o mi_paquete-1.0.0.zip   # solo los ficheros permitidos, revisados
```

`build` avisa de lo que deja fuera y falla si el resultado no lo aceptaría la API.

Las expresiones de los tipos (`validation` y `regex_detect`) se evalúan con **RE2**, un motor de tiempo lineal, para
que un patrón como `^(a+)+$` no pueda colgar la API. RE2 no admite referencias hacia atrás (`\1`) ni anticipación o
retrospección (`(?=…)`, `(?!…)`, `(?<=…)`); la única excepción es una longitud total al principio de una alternativa,
`^(?=.{1,254}$)…`, como la del dominio del núcleo. `build` y la API rechazan lo demás con `type_regex_unsupported`.
Además, como la web usa los mismos patrones, deben ser portables a JavaScript: sin banderas en línea ni grupos con
nombre de Python. `\d` y `\w` son ASCII y `\s` son los espacios de JavaScript.

### Firmar

La firma es Ed25519 sobre el SHA-256 de los bytes del `.zip` y va en un fichero aparte (`<zip>.sig`, base64).

```bash
pip install 'rastro-sdk[sign]'                       # cryptography
openssl genpkey -algorithm ed25519 -out clave.pem    # guárdala fuera del repositorio
rastro-sdk package sign mi_paquete-1.0.0.zip --key clave.pem    # escribe mi_paquete-1.0.0.zip.sig
rastro-sdk package pubkey --key clave.pem            # la clave pública, para RASTRO_PACKAGE_TRUSTED_KEYS
```

El operador añade la clave pública a `RASTRO_PACKAGE_TRUSTED_KEYS` (varias, separadas por comas). Un paquete con una
firma válida se instala sin marcar «Instalar sin firma»; con una firma que no valida no se instala nunca. Sin el
SDK, el mismo `.sig` sale así:

```python
import base64, hashlib, pathlib
from cryptography.hazmat.primitives.serialization import load_pem_private_key

key = load_pem_private_key(pathlib.Path("clave.pem").read_bytes(), password=None)
data = pathlib.Path("mi_paquete-1.0.0.zip").read_bytes()
sig = key.sign(hashlib.sha256(data).digest())
pathlib.Path("mi_paquete-1.0.0.zip.sig").write_bytes(base64.b64encode(sig) + b"\n")
```

Para publicarlo por URL, sirve el `.zip` y el `.sig` por HTTPS e indica las dos URL al instalar. Para actualizar un
paquete instalado, se desinstala (no puede haber entidades de sus tipos) y se instala la versión nueva.
