# ADR 0006 — Abrir el grafo grande: estado en filas, sigma adelantado y movimientos compactos

- Estado: propuesta (el usuario puede objetar)
- Fecha: 18/12/2026

## Contexto

En la verificación de F1 (CHANGELOG, «Verificación con capturas») abrir el grafo de 50.000 entidades y 100.000 enlaces
tardaba unos 8 s: `GET /state` 2,6 s y el resto en el cliente. Además, mover las 50.000 entidades respondía con 45 MiB y
dejaba en `graph_ops` 48 MiB de `effects` (5,5 MiB en disco tras la compresión TOAST), porque cada posición iba como un
`entity_upsert` con la entidad entera y su `before` completo.

Medido con `apps/web/e2e/bench-50k.mjs` (Chromium sin interfaz con GPU, i7-1355U; la máquina tenía otra pila de Rastro
en marcha, así que las cifras varían ±15 %), las fases de la apertura eran:

| Fase | Tiempo |
|---|---|
| `GET /state`: servidor (PostgreSQL construye 53 MiB de JSON) | 1,9 s |
| `GET /state`: descarga (8,6 MiB con gzip) | 0,6 s |
| `JSON.parse`, índices y grafo de graphology | 1,0 s |
| Crear sigma (shaders, texturas) **y procesar el grafo dos veces** (constructor y `refresh` de la rejilla de etiquetas) | 2,9 s |
| `setStyles` del tema al montar, que reprocesa los 150.000 elementos | ≈ 1 s |
| Refresco completo cuando terminan de cargar los iconos (tras el primer dibujo) | 0,5 s |

## Decisión

1. **Sigma procesa el grafo una sola vez.** Se crea sobre un grafo vacío, se instala la rejilla de etiquetas propia y
   después `setGraph`. El efecto del tema no repite `setStyles` si sigma ya se creó con ese tema.
2. **Sigma se crea mientras llega el estado** (`prewarmSigma`): en un `div` fuera de la pantalla, con los iconos ya
   registrados en el atlas, y `createSigma` lo mueve al lienzo (el contexto WebGL sobrevive al cambio de padre). Así se
   solapan con la red ≈ 1,5 s de arranque de WebGL y desaparece el refresco por los iconos. Sigma 4.1.2 no pasa el grafo
   de `setGraph` a su gestor de arrastre: se corrige a mano y falla en voz alta si una versión nueva cambia esa pieza.
3. **`GET /state` se pide al entrar en la página**, en paralelo con el caso y el catálogo, y no cuando estos llegan.
4. **`GET /state?format=columns`**: filas de valores con los nombres de los campos una sola vez. PostgreSQL construye
   `json_build_array` en la mitad de tiempo que `json_build_object`, el JSON pesa 30 MiB en vez de 53 y el navegador lo
   lee antes. Los enlaces no se ordenan en este formato. El formato por defecto no cambia (lo usan las pruebas, los
   scripts y quien integre la API).
5. **`move` emite `entity_move`** (`{id, x, y, before: {x, y}}`) en lugar de `entity_upsert`, y `apply_effects` escribe
   las posiciones con un solo `UPDATE … FROM unnest(…)`. Deshacer un `entity_upsert` ya no manda un `update_entity` si
   solo cambió la posición.

Alternativas descartadas:

- **Paginar `/state` o cargar solo lo que se ve**: complica el modelo del cliente (fusión, selección, lista de 50.000
  filas) y no hace falta con estas cifras.
- **Formato binario (MessagePack, Arrow)**: más dependencias en los dos lados para ganar poco sobre las filas con gzip.
- **Comprimir `effects` en el servidor** sin cambiar el formato: TOAST ya lo hace en disco; el problema era la respuesta
  y lo que reciben los demás clientes.

## Consecuencias

- Apertura del grafo de 50.000 entidades, medida A/B en la misma máquina y con la misma carga: **de 5,2 s a 2,7 s**
  hasta el primer dibujo completo (con más carga, de 7,9 s a 3,4 s), y el hilo principal queda libre en ese momento
  (antes, 1,2 s después). Cifras completas en el CHANGELOG.
- Mover 50.000 entidades: **respuesta de 45 MiB a 8 MiB**, `effects` en `graph_ops` de 48 a 8,7 MiB (en disco, de 5,5 a
  3,4 MiB) y de 8,2 s a 3,7 s; deshacerlo es una sola operación `move`.
- Cambio incompatible del contrato (F1.md §9): quien reproduzca `effects` debe aplicar `entity_move`. Las operaciones
  ya registradas siguen siendo `entity_upsert` y se reproducen igual.
- `performance.mark('rastro:…')` en la carga deja ver las fases en el perfil del navegador y en el banco.
- Lo que queda es de sigma: procesar 150.000 elementos en `setGraph` (≈ 1 s). Si hiciera falta bajar de ahí, el
  siguiente paso es no dar a sigma los enlaces a zoom lejano (ADR 0003, consecuencia 3).
