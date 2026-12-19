# ADR 0008 — Las colecciones son una vista, no operaciones

- Estado: propuesta (el usuario puede objetar)
- Fecha: 19/12/2026

## Contexto

Un dominio de hosting con cientos de IP, o una IP con cientos de dominios, llena el lienzo de nodos iguales (PROMPT
§4.6). Hace falta agruparlos sin perder la procedencia de cada entidad ni romper deshacer, la sincronización entre
usuarios o la fusión del servidor (ADR 0002).

## Decisión

1. **Solo en el cliente y solo vista.** Agrupar no crea operaciones ni cambia el grafo del servidor. Lo que el usuario
   elige (umbral y desagrupadas) se guarda en sus preferencias del grafo (`graph_prefs`, F3b-01).
2. **Criterio exacto.** Mismo tipo y exactamente los mismos vecinos con el mismo sentido, desde el umbral (25; 5 a
   500). Quedan fuera las fijadas, las seleccionadas y las ocultas. La clave de la colección es un hash de su firma, así
   que no cambia al entrar o salir un miembro y la desagrupación se recuerda.
3. **En el lienzo.** Se añade a graphology un nodo `col:<hash>` (cuadrado) y enlaces agregados `cole:`; los miembros y
   sus enlaces se quedan con el estado de sigma `isCollapsed`. Así seleccionar, buscar, filtrar o un camino siguen
   actuando sobre entidades reales: lo seleccionado sale de su colección y se avisa.
4. **Recalcular** con 500 ms de espera cuando cambia el número de entidades o enlaces (también por transforms), al
   instante con la selección o lo oculto, y solo recolocar al mover miembros.

## Consecuencias

- Deshacer y rehacer no saben de colecciones: actúan sobre entidades y las colecciones se recalculan después.
- Todo lo que recorre el grafo del lienzo debe ignorar los ids `col:` (selección, área, enlazar, arrastrar, encuadrar).
  `select` los filtra en el almacén.
- Otro usuario ve sus propias colecciones; no se comparten.
- Las métricas y las distribuciones trabajan con el modelo, no con el grafo del lienzo: no ven las colecciones.

## Alternativas descartadas

- **Operaciones de agrupación en el servidor**: harían de una preferencia visual un cambio auditado del grafo, con
  conflictos entre usuarios.
- **Quitar los miembros del grafo de graphology**: rompería seleccionar, buscar y caminos sobre ellos.
