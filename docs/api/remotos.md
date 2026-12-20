# Protocolo de transforms remotos `rastro-remote/1` (F6 · E3)

Un servidor remoto expone transforms por HTTP. Rastro lo llama desde el worker con el cliente saliente común
(protección SSRF; la red interna solo si el operador la añade a `RASTRO_EGRESS_ALLOW`). Decidido por Claude; revisable.

## Autenticación

Cabecera `Authorization: Bearer <token>` en todas las peticiones. El token lo guarda Rastro cifrado con la clave
maestra (como las claves de API) y no vuelve a salir por la API. Sin token válido el servidor responde 401. mTLS
queda para F8.

## `GET /manifest`

```json
{
  "protocol": "rastro-remote/1",
  "server": {"name": "ejemplo", "version": "1.0.0"},
  "transforms": [
    {
      "id": "dominio_a_saludo",
      "display_name": "Saludo al dominio",
      "description": "Ejemplo: devuelve una frase con el dominio",
      "input": ["rastro.Domain"],
      "outputs": ["rastro.Phrase"],
      "version": "1.0.0",
      "active": false,
      "personal_data": false,
      "settings": {"prefijo": {"type": "string", "default": "Hola"}},
      "timeout": 30
    }
  ]
}
```

- `protocol` tiene que ser `rastro-remote/1`; otro valor se rechaza.
- `id`: `^[a-z0-9_]{1,64}$`. En Rastro se registra como `remote.<servidor>.<id>`, donde `<servidor>` es el nombre
  que le da el admin (`^[a-z0-9_]{1,32}$`).
- `active` y `personal_data` son obligatorios y booleanos (como en `@transform`); un transform que no los declare se
  rechaza con el resto del manifiesto aceptado y un aviso.
- `input` y `outputs` tienen que ser tipos del catálogo; los que no existan hacen que ese transform se rechace.
- `settings` sigue el formato de `@transform` (`type`: `string`, `int`, `float`, `bool`; `default`; sin
  `admin_only`). Rastro los guarda con los nombres de `@transform` (`int` → `integer`, `float` → `number`,
  `bool` → `boolean`; también acepta esos nombres) y valida los ajustes de un remoto igual que los de un local. Un
  tipo desconocido rechaza ese transform.
- `timeout` en segundos, como mucho 60 (por defecto 30). La caché de Rastro para un remoto es de 1 h (el admin
  la cambia por transform).
- El manifiesto pesa como mucho 1 MiB y lista como mucho 200 transforms.

## `POST /run/{id}`

Petición:

```json
{
  "entity": {"type": "rastro.Domain", "value": "example.com", "properties": {}},
  "settings": {"prefijo": "Hola"},
  "limit": 12,
  "case_id_hash": "9f2c…"
}
```

- `case_id_hash` es HMAC-SHA256 (hex) del id del caso con una clave derivada de la clave maestra: el servidor
  puede agrupar por caso sin conocer el id real.

Respuesta 200:

```json
{
  "entities": [
    {"type": "rastro.Phrase", "value": "Hola example.com", "properties": {}, "link_label": "saludo"}
  ],
  "messages": [{"level": "info", "text": "1 resultado"}]
}
```

- Cada entidad se une a la de entrada con un enlace (de la entrada a ella) con `link_label`. Una entidad con el
  mismo tipo y valor que la entrada se funde con ella (F6-02).
- `level` es `debug`, `info`, `warning` o `error`; los mensajes van al registro del job (como `ctx.log`).
- Rastro valida la respuesta igual que la de un transform local: tipos del catálogo y entre los `outputs`
  declarados, valores y propiedades válidos, como mucho `limit` entidades (el resto se descarta con aviso) y
  como mucho 5 MiB de cuerpo.
- Error del transform: un 4xx o 5xx con `{"error": "texto"}`; el job falla con ese texto (recortado a 500
  caracteres). Un 401 se explica como token rechazado.

## `rastro-sdk serve`

`rastro-sdk serve <carpeta del paquete> --host 0.0.0.0 --port 8090` levanta este protocolo con los transforms
`@transform` del paquete (extra opcional `rastro-sdk[serve]`: Starlette y uvicorn). El token sale de la variable
`RASTRO_REMOTE_TOKEN` (obligatoria, al menos 32 caracteres) y se compara en tiempo constante. Las peticiones
salientes de esos transforms usan un cliente `httpx` normal: quien despliega el servidor responde de su red.

## Servidores TRX (F6 · E4)

Rastro también llama a servidores que hablan el protocolo XML TRX (compatibilidad de protocolo; detalle en
`docs/SYSTEM_DESIGN.md` §2.11). Diferencias con `rastro-remote/1`:

- Sin `GET /manifest`: la lista de transforms la escribe el admin (`PUT …/transforms`, [F6.md §5](F6.md)), con
  `trx_name`.
- `POST <url>/run/<trx_name>` con un cuerpo XML (`Content-Type: text/xml`): la entidad con su tipo TRX (tabla de
  equivalencias; un tipo de Rastro sin equivalencia sale como frase con el campo `rastro_type`), su valor, su peso
  y sus propiedades como campos; `Limits` con el límite; `TransformFields` con los ajustes (booleanos como
  `true`/`false`). Sin `case_id_hash`.
- `Authorization: Bearer <token>` solo si el servidor tiene token.
- La respuesta se lee solo con `defusedxml` (sin DTD ni entidades, ≤ 5 MiB, ≤ 32 niveles). Un tipo TRX desconocido
  llega como `rastro.Phrase` con la propiedad `trx_type`. La etiqueta del enlace sale del campo de etiqueta de
  enlace TRX; el resto de campos son propiedades; la información de presentación se ignora.
- Mensajes de interfaz: `Inform` → `info`, `PartialError` → `warning`, `Debug` → `debug`. `FatalError` o un mensaje
  de excepción TRX hacen fallar el job con su texto.
- Servidor de prueba: `plugins/examples/trx/` ([README](../../plugins/examples/trx/README.md)).
