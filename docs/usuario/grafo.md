# El grafo

## Editar

- **Seleccionar:** clic, Ctrl+clic para sumar, o arrastrar para dibujar un rectángulo.
- **Editar:** doble clic en una entidad para cambiar su valor. En el panel **Detalle** editas propiedades, nota
  (admite markdown), marcador, peso y superposiciones, y en un enlace su etiqueta, dirección, estilo y color.
- **Fijar:** una entidad fijada no se mueve cuando recolocas el grafo.
- **Borrar:** quita la selección. Deshacer la devuelve.
- **Fusión:** si añades un valor que ya existe, Rastro lo fusiona con la entidad existente en vez de duplicarla,
  conservando notas y procedencia.
- Lo que haces se guarda solo; al recargar la página todo sigue donde lo dejaste.

La **vista de lista** muestra las entidades en tabla (ordenable y filtrable por columna), útil con miles de ellas.

## Distribuir (layouts)

El menú **Analizar → Distribuir** coloca las entidades visibles, o solo la selección, con uno de estos diseños:
orgánico (se puede parar y reanudar), jerárquico y ortogonal (con dirección), circular y en bloques por tipo. Las
entidades fijadas no se mueven y todo el reparto se deshace de una vez con Ctrl+Z. Jerárquico y ortogonal admiten
hasta 5.000 entidades libres; con más, distribuye una parte.

![Diseño jerárquico](../capturas/F3a/01-jerarquico.png)

## Analizar

En **Analizar**:

- **Seleccionar por relación:** padres, hijos, vecinos y vecinos a N saltos, o todas las del mismo tipo.
- **Camino más corto** entre dos entidades seleccionadas, con o sin respetar la dirección de los enlaces.
- **Ocultar, mostrar y aislar:** solo cambian la vista, no el grafo.
- **Filtrar:** combina condiciones (tipo, propiedad, marcador, peso, transform de origen, fecha de procedencia) con Y/O
  y resalta, selecciona o aísla el resultado. Puedes guardar filtros con nombre.
- **Ver por:** da tamaño y color a las entidades según grado, peso, PageRank, intermediación o comunidades.

![Entidades dimensionadas por PageRank](../capturas/F3b/01-pagerank.png)

![Comunidades](../capturas/F3b/02-comunidades.png)

## Buscar

- **En el grafo:** busca en el valor y las propiedades sin distinguir mayúsculas ni acentos, resalta las coincidencias
  y te lleva de una a otra.
- **En todos tus casos:** el icono **Buscar** de la barra superior busca solo en casos abiertos de los que eres
  miembro. Cada búsqueda queda en la auditoría y hay un límite de 30 por minuto.

![Búsqueda en el grafo](../capturas/F3a/04-busqueda.png)

## Colecciones

Cuando muchas entidades del mismo tipo comparten exactamente los mismos vecinos (a partir de 25 por defecto), Rastro
las agrupa en un solo nodo cuadrado «N × Tipo» con enlaces agregados, para que el grafo siga siendo legible. Puedes
**Sacar del grupo** algunas o **Desagrupar todo**; Rastro lo recuerda para ese grafo. Las entidades fijadas,
seleccionadas u ocultas no se agrupan.

![Una colección en el grafo](../capturas/F3b/07-coleccion.png)
