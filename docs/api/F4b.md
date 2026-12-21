# API de F4b — imagen e informes

Todas las rutas piden sesión y la cabecera CSRF en las peticiones que escriben (como en F0). Sin acceso al caso: `404`.

## 1. Anunciar una imagen

`POST /api/graphs/{graph_id}/image-exports` — cualquiera que vea el grafo (también `viewer` y `auditor`).

```json
{ "format": "png", "scope": "graph", "entities": 120, "legend": true }
```

- `format`: `png` | `svg`; `scope`: `graph` | `view`; `entities`: 0 a 1.000.000; `legend`: booleano. Otro campo: `422`.
- `201 {"ok": true}` y una entrada `graph.export_image` en la auditoría con esos campos y `graph_id`. La imagen la
  dibuja el navegador; sin esta respuesta no la descarga.

## 2. Pedir un informe

`POST /api/graphs/{graph_id}/reports` — `analyst` y `admin` (manda el rol global, como al exportar).

```json
{
  "format": "core.pdf",
  "scope": "selection",
  "entity_ids": ["…uuid…"],
  "lang": "es",
  "classification": "confidential",
  "image_png": "iVBORw0KGgo…"
}
```

| Campo | Valores | Por defecto |
|---|---|---|
| `format` | un informe instalado (`core.pdf`, `core.docx`) | — |
| `scope` | `graph` \| `selection` | `graph` |
| `entity_ids` | con `selection`: ids del grafo (2.000 como mucho) | — |
| `lang` | `es` \| `en` | `es` |
| `classification` | `none` \| `internal` \| `confidential` | `confidential` |
| `image_png` | PNG en base64, 20 MiB, 8.000 px por lado y 16 Mpx en total como mucho (p. ej. 4.000 × 4.000) | sin imagen |

Respuestas:

- `202` con el informe (abajo), en `queued`.
- `403 forbidden` (rol), `403 legal_basis_required` (caso cerrado o revisión vencida).
- `404 unknown_format`.
- `409 report_running` (ya hay uno en marcha de ese usuario; `info` es su id). Se comprueba antes de descodificar la imagen.
- `422 too_many_entities` con `info: {"entities": n, "max": 2000}`: proponer una selección o el CSV.
- El worker, antes de cargar el grafo, estima su tamaño: por encima de 64 MiB el informe pasa a `error` con un mensaje que empieza por `report_too_large` (propone una selección o el CSV).
- `422 unknown_entities` (un id que no es del grafo), `422 empty_selection`, `422 bad_image` (también por superar el tamaño, el lado o los 16 Mpx; el cliente web reencuadra a menor escala para caber).
- `413 body_too_large` por encima de 28 MiB.

## 3. Estado y descarga

`GET /api/reports/{id}` — quien lo pidió o un admin, si sigue viendo el caso (si no, `404`).

```json
{
  "id": "…", "graph_id": "…", "format": "core.pdf", "scope": "graph", "lang": "es",
  "classification": "confidential", "status": "done", "progress": 100, "entities": 2,
  "error": null, "size": 48211, "available": true, "created_at": "…"
}
```

`available` es verdadero si el fichero sigue guardado (sin cargarlo). El anexo de procedencia lee los registros de procedencia de cada entidad y enlace (antes salía vacío). Un informe cancelado pasa a `error`; al arrancar el worker pasa a `error` los que quedaron en curso (un solo worker por despliegue). El worker lee por SQL solo las entidades del alcance, los enlaces entre ellas y su procedencia, y comprueba el tope de 2.000 antes de cargar nada; esperar turno de render tiene tope (300 s). Pendiente en F8: tope de texto total del informe. `status`: `queued` → `running` → `done` | `error` (con `error` en texto). El worker vuelve a comprobar la base jurídica
y el tope al generarlo.

`GET /api/reports/{id}/file` — una sola vez: `200` con el documento (`Content-Disposition` con el nombre del grafo,
`X-Rastro-SHA256`, `Cache-Control: no-store`); después, `410 gone`. Si aún no está, `409 not_ready`. La descarga
queda en la auditoría como `graph.report` (formato, alcance, entidades, clasificación, idioma, SHA-256 y bytes). A
las 24 h se borra lo que no se haya descargado.
