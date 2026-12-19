# API de F4a: importar y exportar

Todas las rutas exigen sesión (401 sin ella); las de escritura, además, la cabecera `X-Rastro-CSRF: 1` (403 sin
ella). Un grafo o importación sin acceso al caso, o con un id que no es UUID, da 404. Errores con
`{"detail": "<código>", "info": "<texto para la persona>"}`.

## `GET /api/graphs/{graph_id}/export?format=<id>&evidences=0|1` → 200

Descarga el grafo. Solo `analyst` y `admin` con acceso al caso; manda el rol global, así que un `analyst` que en
ese caso es solo lector (`viewer`) también exporta (decisión del usuario, 19/12/2026). Los roles globales `viewer` y
`auditor` reciben 403. `format` es el id de un
exportador: `core.rastro`, `core.graphml` o `core.csv` (404 `unknown_format` si no existe). `evidences=1` solo
cuenta en `core.rastro`. Cabeceras: `Content-Disposition: attachment; filename="<grafo>.<ext>"` (nombre en ASCII),
`X-Rastro-SHA256` y `X-Content-Type-Options: nosniff`. Se audita como `graph.export` (formato, entidades, enlaces,
evidencias, bytes y SHA-256). Más de 120 s generando: 503 `export_timeout`.

## `POST /api/graphs/{graph_id}/imports?filename=<nombre>[&format=<id>][&sheet=<hoja>]` → 201

Cuerpo: el fichero en crudo (`application/octet-stream`). Exige poder escribir en el grafo y base jurídica válida en
el caso (403 `legal_basis_required`), que se vuelve a comprobar al empezar y en el worker. El formato sale de
`format` (id de importador: `core.rastro`, `core.graphml`, `core.csv_pair` para el ZIP de dos CSV, `core.table`,
`core.mtgx`) o de la extensión de `filename` (415 `unsupported_format`). Un `filename`, `format` o `sheet` con
caracteres de control da 422 (`bad_filename`, `bad_sheet`). Más de `RASTRO_IMPORT_MAX_BYTES` (50 MiB): 413 `file_too_large`, cortado al leer. Fichero
vacío: 422 `empty_file`. Otra importación activa en el grafo: 409 `import_running` (`info` = su id). Si la vista
previa no puede leer el fichero: 422 con el código del formato (`zip_bomb`, `xml_forbidden`, `too_many_columns`…).

```json
{"import": {"id": "…", "graph_id": "…", "format": "core.table", "filename": "datos.csv", "size": 1234,
            "status": "awaiting_mapping", "progress": 0, "summary": {}, "error": null,
            "seq_from": null, "seq_to": null, "created_at": "<iso>"},
 "preview": {"columns": ["dominio", "ip"], "rows": [["ejemplo.com", "10.0.0.1"]], "sheets": [], "sheet": null,
             "total_rows": null, "types_found": {}, "suggested": {}}}
```

Los formatos sin mapeo (`core.rastro`, `core.graphml`, `core.csv`) salen ya `queued` y `preview` es `null`. El
`.mtgx` trae en `preview.types_found` los tipos del fichero y en `suggested.types` la equivalencia propuesta.

## `POST /api/imports/{id}/preview?sheet=<hoja>` → 200

Otra hoja del mismo XLSX, sin volver a subirlo. Solo en `awaiting_mapping` (409 si no).

## `POST /api/imports/{id}/start` → 202

`{"mapping": {...}}` (64 KiB como mucho). Solo quien subió el fichero (o un admin) y en `awaiting_mapping`.

- Tablas (`core.table`): `{"header": true, "sheet": "Hoja1", "columns": [{"index": 0, "role": "entity",
  "type_id": "rastro.Domain"}, {"index": 2, "role": "property", "of": 0, "name": "registrar"},
  {"index": 3, "role": "ignore"}], "links": [{"source": 0, "target": 1, "label": "resuelve"}]}`.
- `.mtgx`: `{"types": {"<tipo del fichero>": "rastro.<Tipo>"}}`.

Un mapeo inválido, también con campos desconocidos o de tipo equivocado, deja la importación en `error` con el
motivo.

## `GET /api/imports/{id}` → 200

El mismo objeto `import`. En `running`, `progress` (0–100) es el del worker. Al acabar (`done`), `summary` trae
`entities_created`, `entities_merged`, `links_created`, `links_merged`, `skipped_count`, `skipped` (100 como mucho,
`{"row", "reason"}`, con `code: "invalid_value"`, `type_id` y `value` cuando el valor no vale para su tipo, para
que la web traduzca el motivo; `row` es `null` si no viene de una fila), `warnings` (un enlace cuyo extremo se
saltó va como aviso agregado, no cuenta como saltado), `evidences_kept` y `evidences_dropped`; `seq_from` y `seq_to` son las operaciones
que ocupó, para deshacerla entera. `error` trae el motivo si falló.

## `POST /api/imports/{id}/cancel` → 202

Cancela al instante si aún no ha empezado; si está en marcha, el worker deshace su transacción y la deja en
`cancelled` (no queda nada en el grafo).

## Plantillas de mapeo

- `GET /api/import-templates` → lista del usuario `[{"id", "name", "columns", "mapping", "updated_at"}]`.
- `PUT /api/import-templates` `{"name", "columns", "mapping"}` → 200: crea o sustituye la de ese nombre. 50 por
  usuario (409 `too_many_templates`).
- `DELETE /api/import-templates/{id}` → 204 (404 si es de otra persona).

## Estados

`awaiting_mapping` → `queued` → `running` → `done` | `error` | `cancelled`. Una importación a medias de hace más de
24 h se cancela sola. El fichero se borra de la BD al terminar, sea cual sea el final.
