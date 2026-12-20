# Ejemplos

- `remote/`: servidor remoto de ejemplo (protocolo `rastro-remote/1`, docs/api/remotos.md). Dos transforms
  pasivos y sin red. **No es un plugin del servidor**: Rastro solo carga las carpetas directas de `plugins/`
  que tienen `package.yaml`, y `plugins/examples/` no lo tiene.
- `trx/`: servidor TRX de prueba (biblioteca estándar, F6 · E4), servicio `trx-example` del mismo perfil. Ver
  [trx/README.md](trx/README.md).

## Ejecutarlo

```bash
export RASTRO_REMOTE_TOKEN=$(openssl rand -hex 32)   # al menos 32 caracteres
uv run --extra serve rastro-sdk serve plugins/examples/remote --port 8090
curl -H "Authorization: Bearer $RASTRO_REMOTE_TOKEN" http://127.0.0.1:8090/manifest
```

Con Docker Compose (perfil `examples`; el servicio `remote-example` no publica ningún puerto):

```bash
RASTRO_REMOTE_TOKEN=... docker compose --profile examples up -d remote-example
```

Para que el worker lo alcance, el admin lo registra en Rastro con la URL `http://remote-example:8090` y ese
token. Como es una dirección de la red interna, **hay que permitir su subred en `RASTRO_EGRESS_ALLOW`** (la
protección SSRF la bloquea si no).

## Transforms

| id remoto | entrada | salida |
|---|---|---|
| `dominio_a_saludo` | `rastro.Domain` | `rastro.Phrase` («Hola example.com»; ajuste `prefijo`) |
| `frase_a_palabras` | `rastro.Phrase` | la misma frase, con la propiedad `palabras` |
