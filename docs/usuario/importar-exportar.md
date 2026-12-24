# Importar y exportar

Todo está en el menú **Archivo** del grafo.

![Menú Archivo](../capturas/F4a/01-menu-archivo.png)

## Importar

**Archivo → Importar…** acepta:

- **CSV y XLSX** con un asistente: detecta separador y codificación, eliges la hoja y dices qué es cada columna
  (entidad de un tipo, propiedad de otra columna, o ignorar) y qué columnas se enlazan. Las filas que no validan se
  saltan y se cuentan, con su fila y el motivo.
- **GraphML** (también el de Gephi o yEd), **`.mtgx`** (con una tabla de equivalencia de tipos editable) y **`.rastro`**
  (el formato propio).

Importar exige poder escribir en el grafo y una base jurídica válida en el caso. El límite es de 50 MiB por fichero y
solo puede haber una importación activa por grafo. Lo importado se fusiona con lo que ya hay, se coloca junto a sus
enlazadas y **un solo Deshacer lo quita entero**.

![Asistente de mapeo de columnas](../capturas/F4a/02-asistente-mapeo.png)

## Exportar datos

- **`.rastro`:** el grafo entero con tipos, notas, marcadores y procedencia. Puedes incluir las respuestas en bruto
  (evidencias), pero pueden contener datos personales: inclúyelas solo si hace falta.
- **GraphML** y **CSV** (`entities.csv` y `links.csv`).

Exportar lo pueden hacer los analistas y administradores con acceso al caso.

## Imagen

**Archivo → Exportar imagen…** genera un PNG (a doble resolución) o un SVG de lo que se ve, o del grafo entero, con
leyenda opcional. Lo oculto o filtrado no sale. Con más de 5.000 entidades visibles se ofrece PNG. Cada imagen queda
en la auditoría.

![Diálogo de imagen](../capturas/F4b/02-dialogo-imagen.png)

## Informe

**Archivo → Generar informe…** crea un PDF o un DOCX con portada (caso, finalidad, base jurídica, revisión, autor y
fecha), resumen por tipo, imagen, tabla de entidades, notas, marcadores y un anexo de procedencia. Pueden generarlo
analistas y administradores, en casos con base jurídica válida y hasta 2.000 entidades; con más, propone elegir una
selección.

![Diálogo de informe](../capturas/F4b/04-dialogo-informe.png)
