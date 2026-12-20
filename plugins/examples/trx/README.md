# Servidor TRX de prueba

Servidor propio, solo con la biblioteca estándar de Python, que habla el formato de cable TRX (XML) para probar
el adaptador TRX de Rastro (F6 · E4). Es compatibilidad de protocolo: no usa ningún fichero, icono ni texto de
terceros. **No es un plugin del servidor**: no tiene `package.yaml` y Rastro no lo carga; se arranca aparte.

## Transforms

| nombre TRX | entrada | salida |
|---|---|---|
| `DominioAFraseInvertida` | dominio | una frase con el dominio al revés (`example.com` → `moc.elpmaxe`), enlace «al revés» |
| `DominioATipoPropio` | dominio | una entidad de un tipo que Rastro no conoce (`ejemplo.TipoPropio`) y un mensaje informativo; con el ajuste `fallar` = `true`, un error fatal |

Rastro convierte el tipo desconocido en una Frase con el tipo original en la propiedad `trx_type`.
`GET /` responde un texto plano: lo usa la prueba de conexión de la administración.

## Ejecutarlo

```bash
python3 plugins/examples/trx/server.py --port 8091          # sin token
TRX_EXAMPLE_TOKEN=$(openssl rand -hex 32) python3 plugins/examples/trx/server.py --port 8091   # con token
```

Con Docker Compose (perfil `examples`; el servicio `trx-example` no publica ningún puerto):

```bash
docker compose --profile examples up -d trx-example
```

## Registrarlo en Rastro

1. `POST /api/admin/remote-servers` con `{"name": "trx_ejemplo", "kind": "trx", "url": "http://trx-example:8091"}`
   (y `"token"` si se arrancó con `TRX_EXAMPLE_TOKEN`).
2. `PUT /api/admin/remote-servers/{id}/transforms` con la lista (TRX no tiene listado estándar):

```json
{"transforms": [
  {"id": "invertir", "trx_name": "DominioAFraseInvertida", "display_name": "Dominio al revés",
   "input": ["rastro.Domain"], "outputs": ["rastro.Phrase"], "active": false, "personal_data": false},
  {"id": "propio", "trx_name": "DominioATipoPropio", "input": ["rastro.Domain"],
   "outputs": ["rastro.Phrase"], "active": false, "personal_data": false,
   "settings": {"fallar": {"type": "bool", "default": false}}}
]}
```

Como `trx-example` es una dirección de la red interna, **hay que permitir su subred en `RASTRO_EGRESS_ALLOW`**
(la protección SSRF la bloquea si no).

## Seguridad del ejemplo

Lee peticiones de como mucho 1 MiB y rechaza, antes de leerlo, cualquier XML con `<!DOCTYPE`, `<!ENTITY` o bytes nulos (que delatan una codificación de 2 bytes). Es un
servidor de pruebas: no lo expongas a Internet.
