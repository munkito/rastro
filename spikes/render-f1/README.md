# Spike de render del grafo (F1-01)

Mide si sigma.js puede pintar **50.000 nodos y 100.000 enlaces con iconos y LOD** a 30 fps o más en el PC de
referencia (i7-1355U, Intel Iris Xe, 1920×1080, Ubuntu en Wayland). El resultado y la decisión están en
`ADR-0003-render-del-grafo.md`.

## Qué hay

| Ruta | Para qué |
|---|---|
| `src/data.js` | Grafo sintético determinista (semilla 42): 50.000 nodos en 250 clusters, 100.000 enlaces (85 % dentro del cluster), 8 categorías, 20 tipos |
| `src/icons.js` | 20 pictogramas SVG propios (rejilla 24×24, trazo 1,75, blanco sobre disco de color de categoría) |
| `src/engines/sigma4.js` | sigma 4.1.2 + `@sigma/node-image` 4.0.3 (`styles`, `primitives`, `layerImage`) |
| `v3/engine.js` | sigma 3.0.3 + `@sigma/node-image` 3.0.0 (comparación). Tiene su propio `package.json` y servidor de Vite |
| `src/bench.js` | Escenarios y medición con `requestAnimationFrame` |
| `tools/gputimer.js` | Mide el tiempo de GPU de cada fotograma con `EXT_disjoint_timer_query_webgl2` (vale para cualquier motor) |
| `run.mjs` | Lanza Chromium con GPU real, comprueba el renderer y ejecuta los escenarios |
| `run-all.sh` | Todas las medidas del ADR, una detrás de otra |
| `results/*.json` | Cifras crudas de la ejecución que está en el ADR |

## Reproducir

```bash
cd spike
npm install                       # sigma 4, node-image 4, graphology, vite, playwright-core
(cd v3 && npm install)            # sigma 3.0.3 + node-image 3.0.0 (Vite se toma del directorio padre)
npx vite --config vite.config.js &            # puerto 5199 (sigma 4)
(cd v3 && npx vite --config vite.config.js &) # puerto 5198 (sigma 3)
./run-all.sh                      # ≈ 25 min; deja los JSON en results/
```

Una sola medida:

```bash
node run.mjs sigma4 --gputimer --seconds 10 \
  --opts '{"noRefreshLOD":true,"iconsAlways":true}' --interactive --shots shots --out results/x.json
```

Opciones de `run.mjs`: `--headed` (ventana visible), `--angle gl|vulkan`, `--scen full,mid,...`, `--gputimer`,
`--interactive` (ratón real de Playwright: arrastre, rueda y hover), `--phases arrastre,rueda,hover`,
`--shots dir` (capturas), `--port` (5198 para sigma 3). Necesita el Chromium de Playwright en
`~/.cache/ms-playwright/chromium-*`.

Opciones del motor (`--opts`, JSON): `noRefreshLOD` (sin LOD por estilos), `iconsAlways`, `noEdges`,
`edgeFrac` (fracción de enlaces), `hideEdgesFar`, `hideEdgesOnMove`, `settings` (ajustes de sigma), `gpuTimer`.

## Cómo se mide (y qué no mide)

- **Renderer real.** Antes de medir se lee `WEBGL_debug_renderer_info`. Si dice SwiftShader o llvmpipe, `run.mjs`
  aborta (la medida no valdría). Flags: `--enable-gpu --ignore-gpu-blocklist --use-angle=gl`, ventana 1920×1080, DPR 1.
- **Escenarios** (10 s cada uno, `requestAnimationFrame`): `full` (vista completa con LOD), `full_nolod` (vista
  completa con iconos y etiquetas), `mid` (zoom 6×, iconos), `near` (zoom 40×, iconos y etiquetas), `pan` (la
  cámara se mueve en cada fotograma) y `zoom` (zoom continuo 1×–40×, con cambios de LOD).
- En los escenarios estáticos la cámara se mueve una milésima en cada fotograma para obligar a repintar siempre.
- Se anotan media, percentil 5 de fps (los fotogramas lentos), tiempo de fotograma (media, p95, máximo), fotogramas
  de más de 50 ms y el heap de JS.
- **Tiempo de GPU por fotograma** (`gpu_ms_*`): el navegador limita a 60 fps por vsync, así que un 60 no dice cuánto
  margen hay. El tiempo de GPU sí: `1000 / gpu_ms` es el máximo teórico si no hubiera límite.
- **Entrada real** (`--interactive`): arrastre, rueda y hover con el ratón de Playwright, que pasa por los captors
  de sigma. Es lo que destapó el problema de las funciones en `styles` (ver el ADR).
- Límites: la pantalla es de 60 Hz; la medida no incluye la interfaz de la aplicación (paneles, React); el layout
  es sintético y no ForceAtlas2 (no afecta al coste de render).
