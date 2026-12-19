# F3 — Escala y análisis: diseño para aprobar

- Estado: **aprobado por el usuario** (19/12/2026), con F3 dividida en F3a y F3b y la intermediación por muestreo.
  Plan interno de F3a.
- Fuentes: PROMPT §4.3 a §4.8, REQUIREMENTS RNF-04 y §F3, PLAN (fila F3), deudas del CHANGELOG de F1 y el PR #1
  (ADR 0006, efecto `entity_move`), ya fusionado en `main`.

## Para qué

F3 convierte el editor de F1 en una herramienta de **análisis**. Permite encontrar lo importante en un grafo
grande (filtros, búsqueda, métricas, camino más corto) y ordenarlo (layouts, colecciones). Además, sigue fluido con
50.000 entidades, con un benchmark que falla si deja de serlo.

## Qué entra (PROMPT §4.3–4.8)

| Bloque | Contenido |
|---|---|
| Selección avanzada | Padres, hijos, vecinos, vecinos a N saltos, mismo tipo, invertir, ocultar y mostrar, aislar, zoom a la selección |
| Camino más corto | Entre dos entidades, resaltado, con alternativa si no hay camino |
| Layouts | Orgánico (ForceAtlas2, parar y reanudar), jerárquico y ortogonal (ELK), circular y en bloque por tipo; a todo o a la selección; en Web Worker |
| Viewlets | Tamaño y color por grado (entrante, saliente, total), peso, intermediación, PageRank y comunidad (Louvain); vistas propias propiedad → escala |
| Colecciones | Agrupar las del mismo tipo con los mismos vecinos por encima de un umbral (25); las fijadas no se agrupan; nodo cuadrado con contador; desagrupar parcial o total |
| Filtros | Tipo, propiedad (=, ≠, contiene, regex, >, <, fechas), bookmark, peso, transform de origen y fecha de procedencia, combinables |
| Búsqueda | En el grafo, con resaltado. Global, entre todos los grafos de los casos a los que el usuario tiene acceso (`pg_trgm`) |
| Rendimiento | LOD (punto → icono → icono, etiqueta y overlays); benchmark de Playwright con 50k/100k que falla por debajo de 30 fps |
| Deudas de F1 | Etiquetas que aún se pisan en algunos zooms. La apertura: el PR #1 la bajó de 8 a ≈ 3,4 s; F3b la mide en el benchmark y solo actúa si no basta |

## Decisiones que propongo (las cinco primeras son tuyas)

1. **Dividir en F3a y F3b.** F3 sola tiene el tamaño de F1 y F2 juntas.
   - **F3a, analizar:** selección avanzada, camino más corto, filtros, búsqueda en el grafo y layouts.
   - **F3b, escalar:** viewlets y métricas, colecciones, búsqueda global, LOD y benchmark.
   - Cada mitad se cierra con su `check_full.sh`. Alternativa: una sola F3, con el cierre mucho más lejos.
2. **Métricas y layouts en el navegador, en un Web Worker** (graphology y elkjs, ya en la pila).
   - Responden al instante sobre lo que se ve, sin cola.
   - Alternativa: calcularlas en el worker de arq. Sería útil con grafos de millones, pero añade espera y estado en el servidor.
3. **Las colecciones son una vista, no un dato.** Se calculan en el cliente y no cambian el grafo guardado ni la
   procedencia. Agrupar o desagrupar no crea operaciones; solo se guarda el umbral y las desagrupadas, como
   preferencia del grafo.
   - Alternativa: guardarlas como entidades. Complica la fusión, que solo vive en el servidor (ADR 0002), y la exportación.
4. **Un layout se guarda como movimientos.** Las posiciones nuevas se envían como un lote de `entity_move` (el efecto
   compacto del PR #1), con deshacer de una vez.
   - El PR #1 ya está fusionado, así que este efecto está disponible.
5. **Búsqueda global auditada.** Cada búsqueda entre casos deja una entrada en la auditoría (quién, cuándo y el texto
   buscado). Consultar datos de varios casos a la vez es un tratamiento que el RGPD pide poder justificar.
   - Solo devuelve casos abiertos de los que el usuario es miembro.
   - Alternativa: no auditarla. Es más simple, pero deja un hueco en la trazabilidad.
6. Los filtros y vistas propias se guardan **por grafo y usuario**, no se comparten (mi decisión: compartir vistas
   puede llegar con la colaboración, F7).
7. Benchmark en local (`check_full.sh`) y en `full.yml` nocturno si el runner de GitHub tiene GPU suficiente; si no,
   solo en local, con el PC de referencia de F1-01 (mi decisión: el runner sin GPU daría falsos rojos).

ADR previstos: 0007 (métricas y layouts en el cliente), 0008 (colecciones como vista) y 0009 (búsqueda global y su
auditoría). El 0006 es del PR #1.

## Fuera de F3

- Línea de tiempo.
- Exportación de imagen (§4.9).
- Minimapa.
- Colaboración y vistas compartidas.

Pueden entrar en F3b si sobra margen; si no, van a F4 o F7.

## Riesgos

- **ForceAtlas2 sobre 50k en el navegador.** Es lento en convergencia: se hace por pasos y con parar y reanudar, y
  se mide en el benchmark.
- **Louvain e intermediación son caras** en 50k, sobre todo la intermediación exacta. **Decidido (19/12/2026):** la
  intermediación se calcula por muestreo de k fuentes (Brandes con muestreo) y la interfaz dice que es aproximada; la
  exacta solo sobre una selección pequeña, si es barata (F3b).

## Criterios de terminado

- **F3a:**
  - cada selección, filtro y layout tiene pruebas de componente y E2E;
  - el camino más corto es correcto en grafos con y sin camino, con ciclos y con enlaces de doble sentido;
  - un layout de 5.000 nodos no bloquea la interfaz más de 100 ms seguidos.
- **F3b:**
  - el benchmark de 50k/100k va en verde a 30 fps o más en el PC de referencia;
  - las colecciones agrupan y desagrupan correctamente, también al llegar resultados de transforms;
  - la búsqueda global no devuelve nada de un caso ajeno ni cerrado (pruebas adversariales) y queda auditada.
- **Ambas:** revisión de diseño independiente, pruebas adversariales, `check_full.sh` en verde y documentos actualizados.
