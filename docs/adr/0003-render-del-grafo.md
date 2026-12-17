# ADR 0003 — Render del grafo: sigma v4 frente a v3

- Estado: aceptado. Se fija sigma v4, como decidió el usuario en P2 (PLAN §5)
- Fecha: 17/12/2026
- Cierra: F1-01 y los riesgos R2 y R3 del plan

## Contexto

F1-01 pide demostrar, antes del resto de F1, que el lienzo aguanta **50.000 nodos y 100.000 enlaces con iconos y LOD** a 30 fps o más en el PC de referencia. Entre 25 y 30 fps se acepta simplificando más a zoom lejano; por debajo de 25 se para y se mide una alternativa. R2 pide medir sigma v3 y v4 y decidir aquí qué versión se fija.

El spike está en `spikes/render-f1/` (README con la forma de reproducirlo, cifras crudas en `spikes/render-f1/results/`).

**Banco de pruebas**

- PC de referencia: i7-1355U, Intel Iris Xe, 1920×1080, DPR 1, Ubuntu en Wayland, 60 Hz.
- Chrome for Testing 156 con GPU real: `--enable-gpu --ignore-gpu-blocklist --use-angle=gl`. Renderer comprobado en cada ejecución: `ANGLE (Intel, Mesa Intel(R) Iris(R) Xe Graphics (RPL-U), OpenGL ES 3.2)`. Con SwiftShader o llvmpipe el script aborta.
- Grafo sintético determinista: 50.000 nodos en 250 clusters, 100.000 enlaces (85 % dentro del cluster), 8 categorías con los colores de `DESIGN_SYSTEM.md` §2.3 y 20 iconos SVG propios (pictograma blanco sobre disco de color, atlas de texturas de 64 px).
- Medida: `requestAnimationFrame` durante 10 s por escenario. Se anota la media de fps, el percentil 5 de fps (los fotogramas lentos) y el tiempo de GPU por fotograma (`EXT_disjoint_timer_query_webgl2`). El navegador limita a 60 fps, así que **el tiempo de GPU es lo que dice cuánto margen hay**: `1000 / ms` es el máximo teórico sin límite.
- Escenarios: 1 vista completa con LOD (`full`), 2 zoom medio 6× con iconos (`mid`), 3 zoom cercano 40× con iconos y etiquetas (`near`), 4 pan continuo (`pan`), 5 zoom continuo 1×–40× con cambios de LOD (`zoom`). Además `full_nolod`: vista completa con iconos y etiquetas encendidos. Nodos en pantalla: 50.000 (completa), 5.200 (medio) y 440 (cerca).

## Opciones medidas

1. **sigma 4.1.2 + `@sigma/node-image` 4.0.3** (`primitives` + `styles` + `layerImage`).
2. **sigma 3.0.3 + `@sigma/node-image` 3.0.0** (`createNodeImageProgram`), como comparación.
3. cosmos.gl, `@cosmograph/cosmos` y deck.gl: **no se midieron**. El criterio se cumple con las dos primeras (el plan B de R3 solo se activa por debajo de 25 fps).

Para sigma v4 se midieron dos formas de hacer el LOD:

- **Nativa** (sin LOD por estilos): iconos siempre puestos, etiquetas recortadas por tamaño y densidad (`labelRenderedSizeThreshold`, `labelDensity`), `minNodeSize`, tamaño de nodo con la raíz del zoom.
- **Por umbrales** con `sigma.setStyles(...)`: a zoom lejano sin icono y sin etiqueta; desde zoom medio con iconos; las etiquetas solo desde zoom cercano.

## Cifras

Formato: **fps media / p5 de fps / ms de GPU por fotograma**. Tiempo de fotograma p95: 16,7–16,8 ms en todas las filas salvo las indicadas. Medido en headless con GPU real.

### sigma 4.1.2, LOD nativo (configuración propuesta)

| Escenario | Headless | Con ventana visible |
|---|---|---|
| Vista completa con LOD | 60 / 59,9 / 11,5 | 60 / 59,5 / 12,1 |
| Vista completa sin LOD (iconos y etiquetas) | 59,9 / 59,9 / 11,3 | 60 / 59,5 / 11,8 |
| Zoom medio con iconos | 59,8 / 59,5 / 9,1 | 59,5 / 59,5 / 10,8 |
| Zoom cercano con iconos y etiquetas | 60 / 59,5 / 9,3 | 59,7 / 59,5 / 11,0 |
| Pan continuo | 59,7 / 59,5 / 9,2 | 60 / 59,5 / 10,5 |
| Zoom continuo | 60 / 59,9 / 9,6 | 59,6 / 59,5 / 10,4 |
| Entrada real: arrastre | 60 / 59,9 | 60 / 59,5 |
| Entrada real: rueda | 59,4 / 59,5 (un fotograma de 67 ms) | 60 / 59,9 |
| Entrada real: hover | 59,6 / 59,9 | 60 / 59,9 |

### sigma 4.1.2, LOD por umbrales con `setStyles`

| Escenario | fps media / p5 / GPU ms | Observación |
|---|---|---|
| Vista completa con LOD | 57,1 / 59,5 / 11,8 | 3 fotogramas de más de 50 ms |
| Zoom medio | 59,9 / 59,5 / 9,1 | |
| Zoom cercano | 59,8 / 59,9 / 9,1 | |
| Pan continuo | 59,8 / 59,5 / 9,4 | |
| **Zoom continuo** | **48,2 / 59,5 / 10,5** | **cada cambio de LOD bloquea 446–525 ms** (4 por ciclo); mínimo 1,9 fps, 5 fotogramas de más de 50 ms |

### sigma 3.0.3 (LOD nativo; entre paréntesis, LOD con `nodeReducer`)

| Escenario | fps media / p5 / GPU ms |
|---|---|
| Vista completa con LOD | 60 / 59,9 / 3,6 (60 / 59,5 / 3,4) |
| Vista completa sin LOD | 60 / 59,9 / 3,8 (59 / 59,5 / 3,7) |
| Zoom medio | 60 / 59,5 / 3,1 (59,9 / 59,9 / 2,6) |
| Zoom cercano | 59,3 / 59,9 / 2,6 (59,5 / 59,5 / 2,7) |
| Pan continuo | 59,9 / 59,5 / 2,7 (59,3 / 59,5 / 2,9) |
| Zoom continuo | 59,8 / 59,5 / 2,8 (55,1 / 59,5 / 2,8; cada cambio de LOD bloquea 155–185 ms) |
| Entrada real: arrastre / rueda / hover | 59,9 / 59,6 / 60 (p5 entre 59,5 y 59,9) |

### Otras cifras

| Medida | sigma 4.1.2 | sigma 3.0.3 |
|---|---|---|
| Carga inicial (crear grafo + primer render) | 2,0 s (0,38 + 1,64) | 1,0 s (0,37 + 0,68) |
| Heap de JS tras cargar | 161 MB | 67 MB |
| Heap de JS durante los escenarios | 150–230 MB | 70–150 MB |
| GPU máxima en la vista completa | 11,5 ms (≈ 87 fps teóricos) | 3,6 ms (≈ 275 fps teóricos) |

Pruebas sueltas con sigma 4 (vista completa / zoom medio / zoom cercano, ms de GPU):

- Con solo el 25 % de los enlaces: 8,1 / 6,6 / 7,4 (baja un 30 %).
- Sin enlaces (medida exploratoria, no está en `results/`): 3,7 / 2,6 / 3,1. **Los enlaces son unos 8 de los 11,5 ms.** El coste es casi constante aunque en pantalla haya solo 440 nodos: sigma 4 no recorta enlaces por viewport.
- Backend ANGLE sobre Vulkan: 17,5 ms en vista completa (53,6 fps, 2 fotogramas de más de 50 ms) y 12,3–14,0 ms en el resto. Peor que GL; se usa GL.
- Sin antialiasing de enlaces o de nodos, o con `minEdgeThickness` menor: sin cambio medible.

### Un fallo que casi pasa desapercibido

La primera versión de la configuración de sigma 4 usaba **funciones en `styles`** (por ejemplo `labelVisibility: () => ...`). Con las medidas del programa, 60 fps. Con **ratón real** (rueda y hover) bajó a **25–27 fps, con percentil 5 de 6 fps y fotogramas de 167 ms**. Sigma trata una función de valor como dependiente del estado del grafo y reprocesa los 150.000 elementos en cada cambio de hover o de zoom (`refreshEdgeState` y `refreshNodeState` en el perfil). Con estilos sin funciones (solo atributos, constantes y `whenState` de nodo) vuelve a 60 fps. Por eso el spike incluye entrada real y no solo cámara programática.

## Decisión

**Fijar sigma v4: `sigma` 4.1.2 y `@sigma/node-image` 4.0.3, sin rangos (`^`).** El criterio de F1-01 se cumple con holgura: 60 fps (el límite del monitor) en los seis escenarios y con entrada real, y un máximo de 12 ms de GPU por fotograma, es decir, unos 2,9 veces el mínimo de 30 fps. No hace falta la alternativa de R3.

Motivos para v4 frente a v3, aunque v3 sea más ligero:

- Los paquetes que el plan quiere usar piden v4 (`@sigma/node-image` 4, `@sigma/export-image` 4); v3 nos deja en plugins antiguos (R2).
- Cabe en el presupuesto: 11,5 ms de 16,7 ms a 60 Hz.

El coste de elegir v4 es real: **consume unas 3,2 veces más GPU, 2 veces más memoria y 2 veces más tiempo de carga que v3** con el mismo grafo. Si el usuario prefiere el margen a la novedad, **sigma 3.0.3 + `@sigma/node-image` 3.0.0 también cumple** y deja 275 fps teóricos. El usuario ya eligió v4 (P2); si más adelante prefiere el margen, el resto del ADR vale para las dos.

## Consecuencias

**LOD que hace falta con sigma v4**

1. **Estilos sin funciones.** Prohibido `() => ...` en `styles` y en reducers de nodos y enlaces; solo atributos, constantes y `whenState` de nodo. Una prueba de F1 debe medir hover y rueda con el ratón real (RNF-04).
2. **LOD nativo, sin refresco por umbral.** Etiquetas por tamaño y densidad; iconos siempre puestos (a zoom lejano cuestan menos del 5 % y no se ven); `minNodeSize`. Cambiar estilos con `setStyles` o `refresh` a 150.000 elementos bloquea unos 0,5 s, así que no se hace en medio de un zoom. Si F3 exige LOD duro (iconos fuera a zoom lejano, tal como pide `DESIGN_SYSTEM.md` §8), debe hacerse cuando la cámara se detiene, o con `partialGraph`, y medirse de nuevo.
3. **Enlaces: es donde está el coste.** Con 100.000 enlaces la GPU gasta unos 8 ms aunque no se vean. La válvula de seguridad, si hace falta más margen (equipos más débiles, más capas de nodo, curvas): reducir enlaces a zoom lejano (el 25 % baja un 30 %), ocultarlos mientras se mueve la cámara (`hideEdgesOnMove`, no medido con entrada real) y, con más de 100.000 enlaces, cargar solo los del viewport.
4. **Atlas de iconos.** 20 iconos de 64 px caben en una textura. Con los paquetes de F6 hay que medir otra vez con cientos de iconos y respetar el límite de textura (el gestor ya reduce el atlas al máximo de la GPU).

**Para el equipo**

- Fijar las versiones exactas en `package.json` y en el lockfile. Cada subida de sigma pasa por esta batería de medidas.
- `spikes/render-f1/` queda como base del benchmark automático de Playwright de F3 (RNF-04).
- El backend gráfico por defecto de Chrome en Linux (ANGLE sobre GL) es el que se mide; con Vulkan va peor.

**Qué no se midió (límites)**

- Una sola máquina, 60 Hz, DPR 1; ninguna medida con la interfaz de la aplicación encima (paneles, React), con ForceAtlas2 (el layout no cuesta en render) ni con datos reales (etiquetas largas, grafos más densos).
- No se midieron selección con lazo, enlaces con eventos (`enableEdgeEvents` queda apagado), curvas (`@sigma/edge-curve`), flechas, anillos de bookmark (más capas de nodo) ni overlays. Cada capa extra de fragmento gasta GPU y el margen de v4 es de 1,45× a 60 Hz.
- Cada configuración se ejecutó una vez (10 s por escenario); las repeticiones sueltas durante el desarrollo variaron en ±0,5 ms de GPU y ±1 fps.
- cosmos.gl y deck.gl no se midieron porque no hizo falta; cosmos.gl, además, no trae iconos de serie, así que la comparación con iconos no sería directa.
