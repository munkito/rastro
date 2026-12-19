# API de F3b: vistas guardadas y búsqueda global

Todas las rutas exigen sesión (401 sin ella). Las de escritura exigen además la cabecera `X-Rastro-CSRF: 1` (403 sin ella).

## `GET /api/graphs/{graph_id}/prefs`

Preferencias del usuario en ese grafo: `{"data": {...}, "updated_at": "<iso>"}`. Si no ha guardado nada:
`{"data": {}, "updated_at": null}`. Puede leerlas cualquier miembro del caso, también *viewer* y *auditor*, porque
no cambian el grafo. 404 si el id no es un UUID, el grafo no existe o no hay acceso (como el resto de rutas de grafos).

## `PUT /api/graphs/{graph_id}/prefs` → 200

Sustituye todo; gana la última escritura (sin versión). Responde lo guardado. Esquema estricto (campos extra → 422),
todos opcionales:

```json
{"filters": [{"name": "Solo IPs", "filter": {"mode": "and", "conds": []}}],
 "views": [{"name": "Riesgo", "property": "risk", "scale": "log", "size": true, "color": true}],
 "viewlet": {"kind": "pagerank", "view": null},
 "collections": {"threshold": 25, "ungrouped": ["<firma>"]}}
```

| Campo | Límite |
|---|---|
| `filters` | hasta 50; `name` de 1 a 80 |
| `views` | hasta 20; `name` de 1 a 80, `property` hasta 100, `scale` `linear` o `log` |
| `viewlet.kind` | `degree_in`, `degree_out`, `degree`, `weight`, `pagerank`, `betweenness`, `community` o `view` |
| `collections` | `threshold` de 5 a 500 (25 por defecto); `ungrouped` hasta 1.000 textos de hasta 200 |

Errores:
- 413 `body_too_large`: más de 64 KiB una vez serializado, o un `Content-Length` de más de 128 KiB;
- 404 sin acceso, antes que cualquier 422 (sin acceso no se valida el cuerpo);
- 422 `json_too_deep` (más de 32 niveles), `json_invalid`, un texto con el carácter NUL (`\u0000`, que PostgreSQL no
  guarda) o de validación, sin eco de la entrada: un campo que sobra se señala por el objeto que lo contiene, no por su
  nombre.

No crea operaciones ni procedencia y no se audita.

## `GET /api/search?q=<texto>`

Búsqueda entre casos:
- `q` de 3 a 200 caracteres tras recortar, sin byte NUL (422 si no);
- solo busca en casos **abiertos** de los que el usuario es **miembro**, sea cual sea su rol global: un admin que no
  es miembro no ve nada;
- coincide por similitud de trigramas o subcadena en el valor normalizado, y por subcadena en las propiedades; `%`,
  `_` y `\` se tratan como texto.

Respuesta, como mucho 50 ordenados por similitud:

```json
{"results": [{"case_id": "…", "case_name": "…", "graph_id": "…", "graph_name": "…",
              "entity_id": "…", "type_id": "rastro.Domain", "value": "example.com", "score": 0.82}],
 "truncated": false}
```

- Cada búsqueda respondida se audita como `search.global` con `details = {q, results, cases}`, también sin resultados.
- Límite de 30 por minuto y usuario: la 31.ª da 429 `rate_limited`.
