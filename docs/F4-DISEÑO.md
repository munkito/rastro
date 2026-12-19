# F4 — Importar, exportar e informes: diseño para aprobar

- Estado: **aprobado** por el usuario el 19/12/2026, con las decisiones 1 a 3 tal como se proponen. Plan de la
  primera mitad: el plan interno de F4a.
- Fuentes: PROMPT §4.9 y §5, PLAN (fila F4: «ida y vuelta de `.rastro` sin pérdida; el GraphML abre en Gephi»),
  ADR 0001 (todo es plugin), ADR 0002 (la fusión solo en el servidor).

## Para qué

Hoy un grafo solo nace dentro de Rastro, a mano o con consultas. F4 permite:

- **traer** lo que ya existe: hojas de cálculo, exportaciones de Gephi o yEd, y grafos de Maltego;
- **sacar** el trabajo: copias de seguridad sin pérdida, ficheros para otras herramientas y un informe con
  la cadena de custodia, para entregar o archivar.

## Qué entra

| Bloque | Contenido |
|---|---|
| `.rastro` | ZIP con `graph.json` versionado, `entities-schema.yaml` de los tipos usados, iconos propios, evidencias opcionales y `manifest.json` con SHA-256 de cada fichero. Exportar e importar; ida y vuelta sin pérdida (prueba de igualdad) |
| GraphML | Exportar e importar, compatible con Gephi y yEd (se abre en Gephi como prueba de aceptación) |
| CSV | Nodos y enlaces, exportar e importar |
| CSV/XLSX con asistente | Vista previa, columna → tipo o propiedad, enlaces entre columnas, deduplicación con las reglas de fusión, plantillas de mapeo guardadas |
| `.mtgx` | Importar (ZIP con GraphML): `maltego.X` → `rastro.X` con una tabla de equivalencias editable; lo desconocido entra como `rastro.Unknown` con sus propiedades |
| Imagen | PNG y SVG del grafo entero o de lo que se ve, con leyenda opcional |
| Informe | PDF y DOCX del grafo o la selección: portada del caso (finalidad, base jurídica), imagen, tabla de entidades, notas, marcadores y anexo de procedencia |

## Decisiones (las tres primeras, del usuario)

1. **Dividir en F4a y F4b**, como F3.
   - **F4a, datos:** `.rastro`, GraphML, CSV, asistente CSV/XLSX y `.mtgx`.
   - **F4b, salida visual:** PNG/SVG e informes PDF/DOCX. Usa la imagen de F4a y la procedencia.
   - Cada mitad cierra con su `check_full.sh`. Alternativa: una sola F4, con el cierre mucho más lejos.
2. **Quién exporta y qué rastro deja.** Exportar saca datos (a veces personales) fuera de Rastro.
   - Propuesta: exportan `analyst` y `admin`. Un `viewer` puede sacar imagen, no datos ni informes.
   - Cada exportación queda en la auditoría: quién, qué grafo, formato y cuántas entidades.
   - Alternativa: que el `viewer` también exporte datos, o no auditar las imágenes.
3. **Evidencias dentro del `.rastro`:** desactivadas por defecto. Una casilla las incluye, con aviso de que pueden
   llevar datos personales en bruto. Solo existe si el caso conserva evidencias.
4. **Todo formato es un plugin** (`plugins/core/formats/`), con un contrato nuevo de importador y exportador en el
   SDK y su verificador, como los transforms.
5. **Importar pasa por el servidor**: el fichero se sube, se analiza en el worker y entra como operaciones normales
   (`add_entities`, `add_links`) con procedencia «importado de <fichero>». Así fusiona con las mismas reglas
   (ADR 0002) y se deshace de una vez. Se importa a un grafo existente o a uno nuevo.
   - La vista previa y el mapeo del asistente se hacen en el navegador, sobre las primeras filas. El servidor
     revalida todo.
6. **La imagen la dibuja el navegador** (sigma ya lo pinta), y el informe lo compone el servidor:
   - PDF con WeasyPrint (HTML y CSS, con los tokens del sistema de diseño);
   - DOCX con python-docx;
   - la imagen del grafo la manda el navegador.
   - Alternativa: el informe entero en el navegador. Descartada: el anexo de procedencia y las evidencias viven en el
     servidor, y un PDF con tablas largas se maneja mejor allí.
7. **Límites y defensas de la subida** (zona sensible; se cierra con auditoría de seguridad):
   - 50 MB por fichero y 100.000 entidades por importación;
   - ZIP: sin rutas que salgan de la carpeta, sin enlaces, con tope de tamaño descomprimido y de proporción de
     compresión (bomba ZIP);
   - XML con `defusedxml` (sin entidades externas ni expansión);
   - CSV y XLSX exportados con las fórmulas neutralizadas (`=`, `+`, `-`, `@` al principio);
   - nada del fichero se ejecuta: XLSX sin macros, y SVG importado nunca.

## Fuera de F4

- Exportar a Maltego (`.mtgx` de salida): no lo pide la especificación.
- Plantillas de informe editables por el usuario: el informe tiene un diseño fijo.
- Formatos de otras herramientas (i2, Neo4j): no se piden.

## Riesgos

- **WeasyPrint** trae dependencias del sistema (Pango, Cairo) a la imagen de la API: más peso. Se mide.
- **`.mtgx` sin documentación pública estable:** se prueba con ficheros de ejemplo propios, generados a mano. No se
  usa ningún fichero, icono ni texto de Maltego.
- **Importaciones grandes** compiten con los transforms en el worker: van a su propia cola.
