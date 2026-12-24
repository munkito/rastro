# Sistema de diseño de Rastro

Versión 0.1 · 17/12/2026 · Estado: **aprobada el 17/12/2026**; se ajustará con capturas reales cuando haya interfaz en F1. Los tokens se implementarán en `apps/web/src/ui/tokens.css` y en `tailwind.config.ts`. Este documento se actualiza en el mismo commit que cambie un token.

## 1. Principios

1. **El grafo es el protagonista.** Paneles sobrios y de bajo contraste alrededor; color fuerte solo para los datos y el estado.
2. **Densidad de herramienta profesional.** Mucha información por pantalla, sin perder legibilidad (cuerpo de 14 px en paneles, nunca menos de 12 px).
3. **El color significa algo.** Categoría de entidad, bookmark, estado de una ejecución o error; nunca solo decoración.
4. **Procedencia siempre a mano.** Todo dato muestra de dónde viene en un clic como mucho.
5. **Oscuro por defecto**, porque las sesiones de análisis son largas. El tema claro es completo y no un añadido.

## 2. Color

### 2.1 Superficies y texto

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `--bg` | `#f6f7f9` | `#0e1116` | Fondo de la aplicación |
| `--canvas` | `#ffffff` | `#0a0c10` | Fondo del lienzo del grafo |
| `--panel` | `#ffffff` | `#151a21` | Paneles y barras |
| `--panel-2` | `#eef0f4` | `#1c222b` | Cabeceras de panel y filas alternas |
| `--line` | `#d8dde5` | `#2a313c` | Separadores y bordes de paneles (no de controles) |
| `--line-strong` | `#7d8796` | `#667180` | Bordes de controles (3:1) |
| `--ink` | `#14181f` | `#e6e9ee` | Texto principal (contraste ≥ 12:1) |
| `--ink-2` | `#4b5563` | `#a1a9b6` | Texto secundario (≥ 4.5:1 sobre `--panel`) |
| `--accent` | `#1f6feb` | `#4c8dff` | Acción principal, foco, selección |
| `--accent-ink` | `#ffffff` | `#0a0c10` | Texto sobre `--accent` |

### 2.2 Estado

| Token | Claro | Oscuro | Uso |
|---|---|---|---|
| `--ok` | `#1a7f37` | `#3fb950` | Ejecución terminada, clave validada |
| `--warn` | `#9a6700` | `#d29922` | Cuota cerca del límite, caché, disclaimer, resaltado de análisis en el lienzo (F3a) |
| `--err` | `#cf222e` | `#f85149` | Error, bloqueo SSRF, permiso denegado |
| `--info` | `#0969da` | `#58a6ff` | Mensajes de transforms |

Contraste sobre `--panel-2` (cabeceras, filas sin leer, hover) en el tema claro: `--accent` 4,06:1, `--warn` 4,27:1 y `--ok` 4,45:1, los tres por debajo de 4.5:1. Allí el texto va en `--ink` (subrayado si es un enlace o una acción) y el color se deja para iconos y bordes; `--accent`, `--warn` y `--ok` como color de texto solo sobre `--panel` y `--bg`. `--err` (4,69:1) sí llega.

El estado nunca se transmite solo con color: siempre lleva icono y texto.

### 2.3 Categorías de entidad (nodos del grafo)

Ocho tonos separados en el círculo cromático, con luminosidad ajustada para que se distingan en ambos temas y con daltonismo (verificado con un simulador de deuteranopía en F1).

| Categoría | Token | Color |
|---|---|---|
| Infraestructura | `--cat-infra` | `#3b82f6` |
| Seguridad | `--cat-sec` | `#ef4444` |
| Personal | `--cat-person` | `#f59e0b` |
| Organización | `--cat-org` | `#8b5cf6` |
| Ubicación | `--cat-geo` | `#10b981` |
| Social | `--cat-social` | `#ec4899` |
| Finanzas | `--cat-fin` | `#eab308` |
| Dispositivos | `--cat-device` | `#06b6d4` |

Además del color, cada tipo tiene su icono propio, así que el color nunca es el único rasgo que distingue un tipo.

### 2.4 Bookmarks

`red #e5484d`, `orange #f76b15`, `yellow #ffc53d`, `green #30a46c`, `blue #0090ff` y `purple #8e4ec6`. Se dibujan como un anillo exterior del nodo, separado del color de categoría.

### 2.5 Enlaces

Color base `--ink-2` al 45 % de opacidad. Seleccionado o en camino resaltado: `--accent` al 100 %. Grosor de 1 a 5 px según `thickness`, y el `count` lo escala de forma logarítmica.

## 3. Tipografía

- **Interfaz:** Inter (variable), con fallback `system-ui, sans-serif`.
- **Valores técnicos** (IP, hashes, dominios en tablas y en el detalle): JetBrains Mono, con fallback `ui-monospace, monospace`. Así una `l` y un `1`, o una `O` y un `0`, no se confunden.
- **Escala:** 12 (etiquetas del lienzo, mínimo), 13 (metadatos), 14 (cuerpo de panel), 16 (cuerpo de formularios y diálogos), 18 (título de panel), 24 (título de página) y 32 (portada de caso). Interlineado de 1.45 en el cuerpo y 1.2 en los títulos.
- **Pesos:** 400, 500 y 600. Sin cursivas salvo en citas de notas.
- Textos en sentence case, sin mayúsculas sostenidas.

## 4. Espaciado, radios y sombras

- **Espaciado:** base de 4 px; escala `--s-1` 4, `--s-2` 8, `--s-3` 12, `--s-4` 16, `--s-6` 24 y `--s-8` 32.
- **Radios:** `--r-sm` 4 px (chips, inputs), `--r-md` 6 px (botones, paneles) y `--r-lg` 10 px (diálogos). Los nodos de colección son cuadrados con radio de 2 px.
- **Sombras:** solo en elementos flotantes (menús y diálogos): `0 8px 24px rgb(0 0 0 / .18)` en claro y `0 8px 24px rgb(0 0 0 / .5)` en oscuro. Los paneles acoplados no llevan sombra, solo borde.

## 5. Iconos

- **UI:** Lucide (licencia ISC), 16 px en paneles y 20 px en la barra superior, con trazo de 1.75.
- **Entidades:** SVG de Lucide (ISC) copiados a `plugins/core/icons/` con su aviso de licencia (un tipo puede reutilizar el icono de otro), en una rejilla de 24×24 y trazo de 1.75, rasterizados a un atlas de texturas para sigma. **Nunca iconos ni nombres de Maltego.**
- Cada icono de entidad funciona en monocromo sobre el disco de color de su categoría.

## 6. Movimiento

- Duraciones de 120 ms (hover y foco), 180 ms (paneles y menús) y 300 ms (zoom a selección y resaltado de resultados nuevos).
- Curva `cubic-bezier(.2,.8,.2,1)`.
- Las entidades recién llegadas de un transform hacen un pulso de 600 ms con `--accent`.
- Con `prefers-reduced-motion`: sin pulsos ni zoom animado, y los cambios son instantáneos.

## 7. Componentes y estados

Todos los componentes interactivos tienen los estados: normal, hover, foco visible (anillo de 2 px `--accent` con desplazamiento de 2 px), activo, deshabilitado (opacidad 0.5, sin hover) y, cuando aplica, cargando y error.

| Componente | Notas |
|---|---|
| Botón | Primario (`--accent`), secundario (borde `--line-strong`), fantasma y peligro (`--err`). Alto de 32 px en paneles y 40 px en diálogos; área táctil mínima de 44 px en pantallas táctiles **y por debajo de 1024 px de ancho aunque haya ratón** (la variante `pointer-fine` solo compacta con puntero fino y ≥ 1024 px) |
| Input, select, textarea | Alto de 32 px, borde `--line-strong` y foco `--accent`; el error muestra borde `--err` y el mensaje debajo |
| Panel acoplable | Cabecera de 36 px con título, acciones e icono de cerrar; redimensionable; recuerda tamaño y posición |
| Menú contextual de transforms | Agrupado por set; buscador arriba; transforms heredados marcados con una etiqueta discreta; icono de candado si piden clave, la etiqueta «activo» con huellas (`Footprints`, en `--warn`, con borde como «heredado») si son activos (dejan rastro en el objetivo; va primera) y de escudo si `personal_data`; los remotos llevan el chip «remoto» (`Server`, §16); selector de límite en el pie |
| Tabla virtualizada | Filas de 28 px; cabecera fija; valores técnicos en mono; ordenar y filtrar por columna |
| Chip de bookmark y de estado | Punto de color + texto |
| Toast | Abajo a la derecha, como mucho 3 visibles; los errores no se cierran solos |
| Diálogo | Para confirmaciones destructivas, que siempre nombran lo que se va a borrar. El destructivo (`danger`) empieza con el foco en «Cancelar». Si el cuerpo es solo «cargando», el foco va al propio diálogo (`tabIndex={-1}`, Tab no se escapa) y, cuando llega el formulario, pasa a su primer control o a «Cancelar» |
| Tarjeta de procedencia | Transform y versión, fuente con enlace, fecha, usuario, SHA-256 abreviado con botón de copiar |

## 8. Lienzo del grafo (LOD)

| Zoom | Se dibuja |
|---|---|
| Lejos | Con más de 4.000 nodos a la vista (`LABELS_MAX_IN_VIEW`, fijado con `e2e/bench-fps.mjs`) no se buscan etiquetas: solo las resaltadas (camino, búsqueda). El icono se mantiene: dibujarlo no cuesta fotogramas (medido), y de tan lejos se lee como un punto del color de categoría |
| Medio | Icono sobre disco y anillo de bookmark |
| Cerca | Icono, etiqueta (con detección de colisiones) y overlays |

Etiquetas: Inter de 12 px con halo del color de `--canvas` para que se lean sobre los enlaces (en sigma, la placa de la etiqueta, `labelBackgroundColor` con 4 px de holgura, `labelBackgroundPadding`). sigma pinta la placa, opaca, después de todos los enlaces, así que ningún enlace cruza el texto; la holgura solo deja aire alrededor. El texto va a 8 px del borde del nodo (`primitives.nodes.label.margin`) para que la placa empiece fuera del anillo de selección. Selección: anillo de 3 px `--accent`.

## 9. Disposición

Barra superior de 44 px (casos, pestañas de grafos, búsqueda y usuario). Paleta a la izquierda de 240 px, plegable. Lienzo central. Paneles a la derecha de 360 px por defecto. Línea de tiempo inferior opcional. En pantallas de menos de **1200 px**, los paneles laterales pasan a ser hojas superpuestas (solo una abierta a la vez, cada una con su botón de cerrar), y en ningún ancho hay desplazamiento horizontal de la página (el `body` no oculta `overflow-x`: los desbordes se corrigen en origen).

- **Grupo «Administración» de la barra superior** (`AdminNav`, F6b-2; solo `admin`): a 1360 px la barra cortaba «Mi cuenta». Usuarios, Transforms, Extensiones, Conjuntos de datos y Automatización van tras un botón con chevron que despliega una lista de enlaces (patrón *disclosure* de WAI-ARIA, `aria-expanded`; no es un menú: dentro siguen siendo enlaces). El botón lleva el borde inferior `--accent` cuando la página actual es una de ellas. El panel es `fixed` bajo el botón (la barra se desplaza en horizontal y lo recortaría), 224 px de ancho, `--shadow-float`, filas de 44 px (32 con ratón). El botón abierto lleva fondo `--panel-2`, igual que el de los menús, y el enlace de la página actual también, además del peso medio. Escape cierra y devuelve el foco al botón; un clic fuera, sacar el foco con Tab, navegar (también a la página actual), desplazar la barra o la página y cambiar el ancho de la ventana también cierran (solo el ancho: en el móvil la barra de direcciones y el teclado cambian el alto). Los enlaces de la barra llevan el mismo anillo de foco hacia dentro que el botón.

## 10. Accesibilidad

- Contraste WCAG AA en ambos temas: 4.5:1 para el texto y 3:1 para los componentes y el foco. Se verifica con una prueba automática sobre los tokens.
- Todo se puede hacer con teclado: paneles, menús, tabla y lienzo (flechas para moverse entre vecinos, Intro para abrir el detalle y menú contextual con `Shift+F10`).
- `?` muestra la ayuda de atajos.
- Los paneles laterales son `<aside aria-label>` (complementary) y el orden de encabezados no salta niveles (`h1` página, `h2` panel, `h3` bloque). Los paneles llevan `aria-label`, y la salida de transforms es una región `aria-live="polite"`.

## 11. Tono de los textos

- Español por defecto e inglés completo.
- Frases cortas y directas, en segunda persona y sin jerga innecesaria. Términos técnicos del dominio sin traducir cuando son estándar (DNS, ASN, hash).
- Los errores dicen qué pasó y qué hacer: «crt.sh no respondió en 60 s. Vuelve a intentarlo o reduce el límite».
- Botones con verbo: «Ejecutar», «Cancelar ejecución» o «Borrar 12 entidades».
- Aviso legal y de privacidad claros cuando un transform maneja datos personales o una fuente tiene licencia restringida.

## 12. Lienzo: estados y gestos (B3 de F1)

- **Provisional (ADR 0002).** Una entidad recién creada, o con valor o tipo cambiados, aún sin confirmar por el servidor se dibuja con **opacidad 0.45** (atributo `opacity` del nodo, sin funciones en `styles`). Al llegar la respuesta vuelve a opacidad 1 y conserva la selección. El panel de detalle lo dice con texto (`--warn`), no solo con la opacidad.
- **Selección.** Aro de 3 px `--accent` (backdrop de sigma con `whenState: isHighlighted`; `#4c8dff` en oscuro y `#1f6feb` en claro).
- **Enlaces.** Color `--ink-2` al 45 %; grosor de 1 a 5 px: `thickness` por `1 + 0,5·log2(count)`.
- **Etiquetas.** Inter 12 px, con halo del color de `--canvas`; siempre visibles al pasar el ratón y, si no, según el LOD nativo. sigma usa `UnboundedLabelGrid` (`features/graph/labelGrid.ts`) en lugar de su rejilla, que deja sin etiqueta los nodos fuera del lienzo de zoom 1. Celdas de 120 px (`labelGridCellSize`, igual a la separación mínima del pegado, para que dos entidades pegadas no se quiten la etiqueta) y `labelDensity` 0,35. **Sin solapes:** de las etiquetas candidatas, de mayor a menor, se descarta la que pisaría en pantalla otra ya elegida (ancho ≈ 6,6 px por carácter, alto 16 px); al acercar el zoom vuelven a caber. La rejilla de pegado separa los nodos al menos 120 px, y más (hasta 280 px) si las etiquetas son largas.
- **Valores técnicos** (valor de la entidad en el editor, el detalle y la paleta): JetBrains Mono.
- **Gestos.** Arrastrar un tipo de la paleta (o Intro / doble clic sobre él) crea la entidad; con el lienzo vacío cae donde se suelta. Doble clic en un nodo, o F2: editar el valor (Intro guarda, Escape cancela, perder el foco guarda); el doble clic solo cuenta si las dos pulsaciones caen sobre **el mismo nodo**. Supr: borrar la selección. Clic: seleccionar; Ctrl o Cmd + clic: alternar. Mayús + arrastrar en el fondo: rectángulo. Alt + arrastrar: lazo. Mayús + arrastrar de un nodo a otro: enlazar; alternativa por botón: seleccionar dos entidades y pulsar «Enlazar». Ctrl+Z deshace; Ctrl+Y o Ctrl+Mayús+Z rehace.
- **Gestos y eventos.** Sigma frena `pointermove` en `document` mientras arrastra, así que los gestos propios escuchan `pointermove`, `pointerup` y `pointercancel` en `window` **con `capture`** (y los quitan con la misma opción). Durante un gesto el pan de la cámara está apagado (rectángulo, lazo y enlace) y, tras soltar, se corta la inercia que sigma calcula con un estado previo obsoleto; el «doble clic» que sigma cuenta por el soltar de un arrastre no acerca la vista.
- **Modo selección (táctil).** Botón de la barra (`aria-pressed`, relleno `--accent` cuando está activo, cursor en cruz): con él, arrastrar el fondo dibuja el rectángulo en vez de mover la vista, sin necesitar Mayús. Los nodos se siguen arrastrando.
- **Teclado en el lienzo.** Un «Saltar al lienzo» (visible al recibir el foco) lleva al lienzo. Con el foco en él: flechas pasan a la entidad más cercana en esa dirección (cono de 45°; sin selección, la más cercana al centro) y mueven la vista solo si queda fuera; Intro abre el detalle y le da el foco; F2 edita; `]` y `[` seleccionan el enlace siguiente o anterior de la entidad activa (la activa es la última marcada y se conserva al pasar a un enlace); Escape limpia. Una región `role="status"` anuncia la entidad activa.
- **Atajos de una sola tecla** (`P`, `F`, `Mayús+F`, `L`, `D`, `B`, `O` y, desde F3a, `H` ocultar, `I` aislar y `Mayús+H` mostrar todo; WCAG 2.1.4). Solo actúan con el foco en el lienzo o en la página del grafo, nunca en un campo, un diálogo o la barra superior. Se desactivan con un conmutador en la ayuda `?` (`localStorage['rastro.shortcuts.single']`, `off` los apaga); los de Ctrl y los del lienzo siguen funcionando. `?` no es de este grupo para poder volver a abrir el ajuste.
- **Avisos de pegado.** «Pegado: N entidades nuevas. M se fundieron con entidades existentes. X descartadas, Y repetidas.»; el recuento de fundidas llega con los `id_map` (`merged`) del servidor y actualiza el aviso. Plurales con i18next (`_one`/`_other`) y cifras con `{{n, number}}`.
- **Rectángulo, lazo y enlace** se dibujan con `--accent` (relleno al 12 %; lazo y enlace con trazo discontinuo) en una capa SVG sin eventos de puntero. La selección se calcula al soltar.
- **Barra del grafo.** Deshacer, rehacer, modo selección, ver todo, y — en el menú «Más acciones» por debajo de 768 px — «Ver por», zoom, enlazar, fijar, borrar, pegar, lista y ayuda (el panel se cierra con Escape, que devuelve el foco a «…», con un clic fuera y al elegir un «Ver por»); a la derecha, el estado de guardado («Guardado», «Guardando…» o «Sin conexión», este en `--warn`). A 375 px es **una sola fila**; los recuentos solo se ven desde 768 px. Botones de 32 px con ratón y ≥ 1024 px, y de 44 px en el resto.
- **Disposición.** Paleta de 240 px y detalle de 360 px fijos desde 1200 px; por debajo son hojas superpuestas (una a la vez) que se abren con los botones de la cabecera y se cierran con su propio botón. La lista pasa a filas de 44 px por debajo de 1024 px.


## 13. Paneles del grafo (B4 de F1)

- **Detalle** (360 px, `<aside>` «Detalle»; las propiedades se muestran con nombre legible: «whois_info» → «Whois info», salvo que exista `graph.property.<nombre>`; la propiedad `value` heredada de `rastro.Unknown` no se muestra si el valor sale de otra propiedad). Una entidad: tipo (chip con el color de su categoría), valor en mono, procedencia, botón de fijar, propiedades del tipo, bookmark y peso, overlays y nota, cada bloque con su `h3`. Un enlace: extremos, procedencia, etiqueta, dirección, estilo, grosor (1 a 10) y color. La procedencia va justo debajo de la identidad para verse sin desplazar el panel. Varios elementos: resumen «N entidades, M enlaces» y acciones comunes (bookmark, peso, fijar, borrar). Los campos guardan al salir o con Intro, Escape los deja como estaban, y un valor que no pasa la validación del catálogo se explica debajo del campo (icono + texto en `--err`) sin enviarse. Con rol de lector, todo deshabilitado.
- **Bookmark.** Grupo de radio de 7 opciones (ninguno + los 6 colores de §2.4), botones redondos de 32 px (44 px en táctil) con flechas del teclado. El color nunca va solo: cada opción tiene nombre accesible y la lista lo escribe.
- **Nota.** La cita (`blockquote`) lleva fondo `--panel-2` y esquinas `--r-md`, sin borde lateral. Markdown renderizado sin HTML crudo (sin `rehype-raw`): el HTML sale como texto, las imágenes se quitan y los enlaces solo admiten http, https y mailto, con `rel="noopener noreferrer nofollow"`.
- **Procedencia.** Tarjeta de §7 (transform y versión en mono, fuente con enlace, fecha, usuario, SHA-256 abreviado con botón de copiar). Sin aportaciones: texto explicativo, distinto para una entidad y para un enlace. Con varias, la más reciente se ve y el resto queda plegado en un `<details>` «Ver N procedencias anteriores», con chevron que gira al abrir (sin giro con movimiento reducido).
- **Lienzo.** Aro de bookmark: backdrop de sigma con el color del bookmark (atributo `ring`); la selección lo sustituye por el aro `--accent`. Enlace seleccionado: `--accent` (estado `isHighlighted`). Flechas de dirección: extremidad `arrow` según `head` y `tail`. Enlace con color propio: ese color. Todo por atributos y estados, sin funciones en `styles` (ADR 0003). **No se dibujan en el lienzo** los overlays ni el estilo discontinuo o punteado de los enlaces (se ven y editan en el panel; el LOD de F3 los pinta). Un clic a menos de 6 px de un enlace lo selecciona (Ctrl o Cmd suma).
- **Pin.** Una entidad fijada no se arrastra: se queda quieta y sale un aviso informativo («La entidad está fijada…», se cierra a los 6 s). El nodo lleva `pinned` en graphology para que los layouts la respeten.
- **Lista** (panel inferior de 288 px, región «Lista de entidades»). Tabla virtualizada con `role="grid"`: filas de 28 px, columnas tipo, valor (mono), bookmark (punto + texto), peso, creado y autor; cabecera fija con botón de orden por columna (`aria-sort`) y una fila de filtros. Conmutador «Solo la selección». Teclado: flechas, Inicio, Fin, AvPág y RePág mueven la fila activa (`aria-activedescendant`); Intro o espacio la selecciona y centra el lienzo.
- **Pegar entidades.** Diálogo con textarea en mono y vista previa (recuento y desglose por tipo). El aviso final es un toast informativo. Lo pegado se coloca en rejilla en el centro de la vista y **nunca tapa entidades que ya estaban**: si choca, el bloque entero se aparta al hueco libre más cercano (en anillos alrededor del centro) o, si no hay hueco cerca, debajo de todo el grafo. Cuando se aparta, la cámara lo encuadra para que se vea lo pegado (y la selección pasa a ello). Si hay tipos de paquetes instalados, el análisis va en un worker: pasados 300 ms sale un aviso informativo «Analizando lo pegado…» (abajo a la derecha, mismo sitio que el toast; en el diálogo, tras 200 ms sin teclear —el trabajo anterior se cancela con cada cambio, así nunca hay más de un worker vivo—, «Analizando…» en `--ink-2` en lugar de la vista previa, y «Crear» desactivado; si varios pegados esperan en cola, el indicador no parpadea entre uno y otro). Si la detección de un paquete pasa de 2 s se omite y el toast añade, tras el resultado, «La detección de tipos de un paquete instalado no se pudo completar y se ha omitido en este pegado.» (en: «Type detection from an installed package could not be completed and was skipped for this paste.»; neutra: vale para tiempo agotado, falta de Worker o error); en el diálogo, la misma frase en `--warn` precedida del icono `TriangleAlert` de 16 px (`aria-hidden`), no solo color (contraste de `--warn` sobre `--panel`: 4,87:1 en claro y más de 6:1 en oscuro). Tras agotar una vez el presupuesto, las siguientes vistas previas y pegados con el mismo catálogo van directos a este estado sin esperar otros 2 s. El toast vive en una región `aria-live="polite"` siempre montada. No bloquea ni se queda fijo: se cierra a los 6 s como el resto del toast.
- **Atajos.** Un solo registro (`shortcuts.ts`); `?` abre el diálogo de ayuda generado desde él, con las teclas en `kbd` y el conmutador de los atajos de una tecla. Intro, F2, flechas, `[`, `]` y Escape solo actúan con el foco en el lienzo; ningún atajo actúa al escribir en un campo ni dentro de un diálogo.
- **Paleta.** Tabindex itinerante: un solo tab stop para toda la lista y flechas (Inicio, Fin) para moverse entre tipos; Intro crea. En hojas lleva botón de cerrar.
- **Componentes nuevos.** `CommitField`, `SelectField`, `Section`, `BookmarkPicker`, `WeightField`, `OverlaysEditor`, `Provenance`, `Markdown`, `EntityList`, `PasteDialog` y `ShortcutHelp`, todos con los tokens existentes: no hay tokens nuevos.

## 14. Transforms (B4 de F2)

- **Menú contextual** (`TransformMenu`: contenedor `role="dialog"` con el buscador, un `role="menu"` interno solo con los elementos y el selector de límite en el pie; 352 px o el ancho de la ventana menos 16 px; sombra flotante). Se abre con clic derecho en una entidad (si no estaba seleccionada, pasa a ser la selección), con `Mayús+F10` / tecla de menú sobre la selección, o con el botón «Transforms de la selección» de la barra (la vía táctil, habilitada con selección); nunca en modo lectura. Buscador arriba con el foco al abrir; grupos por set (nombre del set en mono, `--ink-2`) con «Ejecutar los N de este set» cuando el set tiene más de uno; cada transform muestra nombre, fuente y, si procede, «aplica a N de M», la cuota que queda hoy, la etiqueta discreta «heredado» y los iconos de candado (clave de API), la etiqueta visible «activo» con el icono `Footprints` en `--warn` (texto accesible «Activo: deja rastro en el objetivo»; no se usa `Radar`, que ya es «Analizar») y escudo en `--warn` (datos personales), siempre con texto accesible. La descripción aparece al pasar el ratón o con el foco (`aria-describedby`). Sin cuota hoy, el elemento queda `aria-disabled` con «Cuota de hoy agotada» en `--warn`. Pie con el selector de límite (12, 50, 256, 1.000, 10.000). Tabindex itinerante (un solo elemento del menú es tabulable); flechas, Inicio y Fin recorren los elementos; Escape (esté donde esté el foco), un clic fuera o sacar el foco con Tab lo cierran y el foco vuelve al origen. Durante un lanzamiento los elementos van `aria-disabled` (nunca `disabled`, para no perder el foco). Anillo de foco de §7 hacia dentro (`outline-offset: -2px`). Buscador y selector miden 44 px en táctil. Se recoloca para no salirse de la ventana. Un rechazo de la API se explica dentro del menú (qué pasó y qué hacer) sin cerrarlo; si la lista no carga, aviso con «Reintentar».
- **Administración de transforms** (`TransformsAdminPage`). Una tabla por set con las columnas Transform, Fuente, Requisitos y «Habilitado» (el interruptor, con su estado en texto: «Habilitado» o «Deshabilitado»). En Requisitos van chips con icono y texto: «Clave» (`Lock`), «Deja rastro» (`Footprints` en `--warn`, para los transforms activos) y «Datos personales» (`ShieldAlert` en `--warn`). «Activo» se reserva para «deja rastro en el objetivo»; lo que se puede ejecutar se llama «habilitado».
- **Aviso de la fuente** (`DisclaimerDialog`). Diálogo con el texto del transform, el aviso de datos personales si aplica y «Lo aceptas una vez; queda registrado en la auditoría». Botones «Cancelar» y «Aceptar y ejecutar» (primario).
- **Salida de transforms** (`OutputPanel`, panel inferior de 256 px, `section` con `h2`; una región `aria-live="polite"` oculta anuncia solo el estado de la última ejecución, nunca el log; se abre al lanzar, con el botón de la barra o con `O`). Una fila por ejecución, la más reciente arriba: icono y texto de estado (En cola, En curso con giro solo sin movimiento reducido, Terminada `--ok`, Con error `--err`, Cancelada), barra de progreso (`role="progressbar"`, `--accent`, o `--err` si algún job falló), «N de M», resultados, «N de caché» en `--warn` con icono de base de datos y «N con error». Desplegable con el log en mono (icono y nivel accesible por línea; como mucho 500 líneas). «Cancelar ejecución» (con el nombre de la ejecución en su nombre accesible) mientras sigue viva; al terminar, botón para quitarla. Al terminar con errores, el log se despliega solo. Los niveles del log llevan icono propio (debug, info, aviso, error). La fila de datos se parte en varias líneas en pantallas estrechas. Si se corta el WebSocket antes del final, lo dice y qué hacer («Conexión perdida. Recarga la página…»). El aviso de la fuente no se puede cancelar mientras se lanza.
- **Resultados en el lienzo.** Llegan como operaciones del servidor (ADR 0004) y las entidades nuevas se resaltan 600 ms con el estado de selección (`--accent`); con movimiento reducido no se resaltan.
- **Componentes nuevos.** `TransformMenu`, `DisclaimerDialog` y `OutputPanel`, con los tokens existentes: no hay tokens nuevos.

## 15. Análisis del grafo (F3a)

- **Barra.** Dos botones de menú tras «Ver todo», siempre visibles (también a 375 px): «Analizar» (icono `Radar`) y «Distribuir» (icono `LayoutDashboard`, desactivado en solo lectura).
- **Menú de barra** (`MenuButton`, patrón *menu button* de WAI-ARIA). Mide 304 px o el ancho de la ventana menos 16 px y se coloca dentro de la ventana; alto máximo hasta el borde inferior, con desplazamiento. Grupos con `role="group"` y título en 13 px seminegrita `--ink-2`, en minúsculas normales, separados por una línea. Opciones de 44 px (32 px con ratón), con el atajo a la derecha en mono 12 px (`aria-hidden`; el atajo va en `aria-keyshortcuts`). Lo no disponible se puede enfocar, va `aria-disabled` y dice por qué en una línea de 12 px `--ink-2` enlazada con `aria-describedby` («Selecciona 2 entidades (hay 1)»). Las flechas abren el menú desde el botón (↑ al final), recorren las opciones con Inicio y Fin; Escape cierra y devuelve el foco; Tab o un clic fuera cierran. Las opciones de dirección son `menuitemradio` con una marca `Check` en `--accent`; el grupo «Dirección» va primero, con la ayuda «Solo para jerárquico y ortogonal».
- **Resaltado en el lienzo** (camino, búsqueda y filtro). Nodos con aro en `--warn`; su etiqueta se pinta siempre, antes que las demás, y puede tapar el icono de un nodo normal (dos resaltados muy juntos pueden pisarse: el camino se lee también en «Ver los saltos»); enlaces del camino en `--warn` y 3 px. Ocultar no deja rastro (ni el nodo ni sus enlaces). La selección (`--accent`) manda sobre el resaltado: en la búsqueda, la coincidencia actual es la seleccionada (azul) y las demás quedan en `--warn`, como «buscar siguiente» en un editor.
- **Búsqueda** (arriba a la derecha del lienzo, `role="search"`, sombra flotante). Campo, contador («3 coincidencias» antes de saltar, «2 de 3» después, «Sin resultados»; `role="status"`), anterior, siguiente y cerrar (44 px, 32 px con ratón). Intro y Mayús+Intro, o las flechas, saltan; Escape cierra, quita el resaltado y devuelve el foco a donde estaba (o al lienzo). Sin el aspa nativa del campo `search`.
- **Estado del análisis** (abajo a la izquierda del lienzo, como mucho tres avisos apilados, hasta la mitad del ancho desde 768 px para no tocar el aviso de la derecha). 1) el layout: en marcha con barra de avance y «Parar» (orgánico), hecho con «N entidades colocadas. Ctrl+Z lo deshace.» y «Reanudar» (orgánico; se cierra solo a los 12 s), o el error en `--err` con `role="alert"`; 2) la vista: lo resaltado (punto `--warn`) y lo oculto con «Mostrar todo», en un solo aviso (el resaltado de la búsqueda no se repite con la búsqueda abierta); 3) el resultado de la última acción, que se cierra a los 6 s; no se muestra si repite el aviso de lo resaltado (el camino dice «Camino de N saltos resaltado» una sola vez). El aviso del camino lleva «Ver los saltos» (`aria-expanded`), que despliega debajo la lista numerada de sus entidades en orden: el camino se lee aunque alguna etiqueta no quepa en el lienzo. El grupo no es región viva: lo pasajero se anuncia en una región `aria-live="polite"` oculta.
- **Etiquetas y distribuciones.** Salvo lo resaltado, ninguna etiqueta tapa el icono de otro nodo ni otra etiqueta: si no cabe al zoom actual, no se pinta y aparece al acercar (con teclado, el nombre está en el detalle de la selección y en la lista; el del camino, en «Ver los saltos»). Por encima de 5.000 nodos a la vista, los iconos dejan de contar como obstáculo (a ese zoom apenas hay etiquetas). Las distribuciones dejan sitio para icono más etiqueta (≈ 7 unidades por carácter, hasta 48 caracteres), y al terminar se encuadra lo distribuido (todo, o la selección si se aplicó sobre ella). Además, cada distribución separa los nodos lo justo para que, al encuadrarla en el lienzo, se lean todas las etiquetas (`analysis/labelFit.ts`, con la misma cuenta del encuadre que usa el lienzo); el orgánico y el circular se empaquetan para caber cerca de zoom 1. Jerárquico y ortogonal tienen la dirección «Automática» (por defecto): hacia abajo o hacia la derecha, la que se vea más grande. No se aleja más de una escala 3,5; si aun así no cabe todo (unas 50 etiquetas largas en un lienzo estrecho), se ven las que caben y el resto al acercar. Lo resaltado (un camino) lleva siempre etiqueta. El encuadre de «ver todo» usa la misma cuenta y deja libre la franja de abajo que ocupan los avisos; si cambia el ancho del lienzo (abrir o cerrar un panel) y la vista no se había movido a mano, se vuelve a encuadrar.
- **Diálogos.** «Filtrar el grafo» (condiciones numeradas en recuadros con `--line`, «Cumplir: todas (Y) / alguna (O)», «Añadir condición»; arriba, «Filtro guardado» (rellena el diálogo; papelera para borrarlo, sin confirmación pero con «Deshacer» en una línea `role="status"`, que recibe el foco: dentro de un diálogo no se abre otro) y, sobre el pie, «Guardar estas condiciones como» con «Guardar» (Intro guarda; el mismo nombre sustituye y lo dice: «Sustituido «x» por estas condiciones»; 50 como mucho, por grafo y usuario, F3b); pie con Cancelar, Aislar, Seleccionar y Resaltar, este primario e Intro). Con un error, el campo se marca, lo explica y recibe el foco. «Vecinos hasta N saltos» (número de 1 a 10 con error en línea).
- **Atajos:** `Ctrl+F` abre la búsqueda y `Ctrl+Mayús+F` los filtros (grupo «Análisis» de la ayuda `?`).
- **Componentes nuevos:** `MenuButton`, `SearchBar`, `AnalysisStatus`, `FilterDialog`, `HopsDialog`, con los tokens existentes: no hay tokens nuevos.

## 15b. «Ver por» (viewlets, F3b)

- **Barra.** Botón de menú «Ver por» (icono `Gauge`) tras «Distribuir»; por debajo de 768 px, dentro de «Más acciones» (8 botones de 44 px no caben en una fila de 375 px). Grupo «Métricas» (con la ayuda «Sobre lo visible; tamaño y color según el valor»): «Aspecto normal» y las siete métricas como `menuitemradio`. Grupo «Vistas propias»: las del usuario, «Nueva vista…» (como mucho 20) y, con una vista propia activa, «Borrar la vista…», que pide confirmación (botón `danger`), porque no tiene deshacer.
- **Codificación.** Las métricas continuas cambian el **tamaño** (0,6× a 2,5×) **y** el color, nunca solo el color. Bajo «Ver por» se suspende el color de categoría (el icono sigue diciendo el tipo). Rampa de intensidad por tema (`RAMPS` en `viewlets/scale.ts`): en claro `#3b82f6`→`#1e3a8a`, en oscuro `#3b82f6`→`#dbeafe`. El valor alto es siempre el de más contraste con el lienzo, y ningún escalón baja de 3:1. Al cambiar de tema se recolorea en el acto. Las comunidades usan la paleta Okabe-Ito sin el negro (`#0072b2`, `#e69f00`, `#009e73`, `#cc79a7`, `#56b4e9`, `#d55e00`, `#f0e442`), apta para daltonismo y distinta de los colores de categoría. A partir del octavo grupo, `#9ca3af`.
- **Leyenda.** Abajo a la derecha del lienzo, `--panel` con borde `--line` y `shadow-float`, ancho de 18 rem y alto de 176 px como mucho. La cabecera (título y cerrar) queda fija; si hay más comunidades de las que caben, solo se desplaza su lista (`overscroll-contain`: la rueda no pasa al zoom del lienzo), y Tab lleva a la vista la fila enfocada. El 176 vive en `max-h-[176px]` y en `LEGEND_MAX_PX`; una prueba comprueba que coinciden. Título `h3` (el nombre de la métrica o la vista) y cerrar (`X`, «Quitar «Ver por»», que devuelve el foco al lienzo). Para un rango: degradado de la rampa del tema, mínimo y máximo con `tabular-nums`, «Más grande y más intenso, más valor» y, en logarítmica, una línea que lo explica. Para comunidades: rejilla de dos columnas «Comunidad n» con el recuento a la derecha en `--ink-2` y `tabular-nums` (no «grupo»: esa palabra es de las colecciones); cada fila es un botón que selecciona las entidades de esa comunidad (es la alternativa al color). «Calculando…» y el error se anuncian en `aria-live="polite"`; el error lleva «Reintentar». Las capas flotantes del lienzo (avisos y leyenda) llevan `data-canvas-overlay`, y «Ver todo» y las distribuciones les dejan sitio debajo.
- **Nueva vista.** Diálogo con nombre (único, como mucho 80 caracteres), propiedad numérica (también texto que sea un número), escala (lineal o logarítmica, con ayuda) y qué cambia (tamaño, color o los dos; con ninguno, aviso `role="alert"`). Si ninguna entidad tiene propiedades numéricas, lo dice y explica cómo añadir una.
- **Sitio para la leyenda.** Las distribuciones reservan siempre abajo la franja de la leyenda más alta (176 px + 24), esté abierta o no: abrirla después no deja etiquetas sin sitio (`e2e/labels.spec.ts`). Cuentan también el tamaño que da «Ver por» a cada icono; si se cambia a uno que agranda iconos, hay que volver a distribuir.

## 15d. Colecciones (F3b)

- **En el lienzo.** Un nodo **cuadrado** (forma `square` de sigma, 1,8× el tamaño normal) con el icono y el color del tipo, aro del mismo color y la etiqueta «N × Tipo». La forma lo distingue de una entidad sin depender del color. Se coloca en el miembro más cercano al centro del grupo (no en el centro: en una estrella el centro es el nodo del que cuelgan). Sus enlaces se agregan, uno por vecino, más gruesos cuantos más representan. Los miembros y sus enlaces siguen en el grafo con el estado `isCollapsed` (no se ven ni cuentan para encuadrar).
- **Interacción.** Clic, doble clic o clic derecho en la colección abren su panel; no se arrastra, no se enlaza, no se edita y no entra en la selección por área. **Teclado:** con nada seleccionado, el detalle lista «N colecciones en el lienzo» como botones (icono `Boxes`) que abren cada una.
- **Panel** (en el hueco del detalle, que se abre si estaba plegado). Título «N × Tipo» con «Colección» debajo en `--ink-2`, y cerrar; al abrir, el foco va al título y, al cerrar o desagrupar del todo, vuelve al lienzo. Una frase dice qué es («conectadas exactamente a las mismas entidades») y que es solo una vista. «Desagrupar todo» (principal) y «Seleccionar y sacar del grupo», con su efecto escrito debajo (no en `title`); esta cierra el panel y deja el detalle de la selección. «Miembros»: filtro con estado «n de N» o «Ningún miembro coincide» (`role="status"`), «Marcar las n visibles», lista con casillas en orden natural (`.2` antes de `.10`; valor en mono, filas de 44 px; 200 a la vez y «Y N más: fíltralos») y «Sacar del grupo (n)». Al final, plegado, «Ajustes de agrupación»: «Mínimo de entidades iguales» (entero de 5 a 500, para todo el grafo, con «Aplicar» y error en línea) y, si hay desagrupadas, «Volver a agrupar lo desagrupado (n)».
- **Aviso.** Si una selección (buscar, filtrar, camino) saca entidades de una colección, un aviso informativo lo dice.

## 15c. «Buscar» en todos los casos (F3b)

- **Acceso.** Enlace «Buscar» en la barra superior, tras «Casos»; ruta `/search?q=`.
- **Formulario** (`role="search"`). Campo «Valor que buscas» con la ayuda debajo de la fila (alcance, mínimo de 3 caracteres y que cada búsqueda queda en la auditoría) y botón principal «Buscar» con icono `Search`, a lo ancho en móvil. Se busca **al enviar, no al teclear**: cada búsqueda se audita y hay un límite de 30 por minuto. Repetir la misma búsqueda vuelve a preguntar.
- **Resultados.** Un `Panel` por caso · grafo, en el orden de parecido del servidor. Cada fila es un enlace de 44 px con el valor en mono (la coincidencia literal subrayada en `--warn` y en seminegrita, no solo por color) y el tipo a la derecha en `--ink-2`; su nombre accesible incluye caso y grafo. Encima, «N resultados. Ordenados por parecido…» y, si hay más, «afina la búsqueda». «Buscando…» va en una región `aria-live`.
- **Estados.** Vacío con una pista; 429 con «Espera un minuto y vuelve a pulsar «Buscar»»; los errores, en `Alert`.
- **Abrir un resultado.** Abre el grafo con `?entity=`: la entidad queda seleccionada y centrada, y el parámetro se quita. Si ya no está, un aviso informativo lo explica.

## 15e. Importar y exportar (F4a)

- **Menú «Archivo»** (icono `File`, `MenuButton`) en la barra del grafo, antes de «Ver por» (por debajo de 768 px, dentro de «Más acciones»). Grupo «Importar» con «Importar…» (solo si se puede escribir en el grafo) y grupo «Exportar» con «Exportar como .rastro…», «Exportar como GraphML» y «Exportar como CSV» (solo `analyst` y `admin`). Si no hay ninguna opción para el rol, el botón no se pinta.
- **Exportar `.rastro`.** Diálogo estrecho con una frase, la casilla «Incluir respuestas en bruto (evidencias)» **desmarcada** y debajo, en `--warn` con icono `TriangleAlert`, el aviso de que pueden contener datos personales. GraphML y CSV se descargan al elegirlos. El estado de cualquier exportación va en un aviso fijo abajo a la derecha (`Alert`: «Preparando…» informativo, «Descargado «x»» en `--ok`, o el error en `--err` con `role="alert"`) con un botón de cierre de 44 px (32 con ratón).
- **Importar** (`Dialog` ancho, hasta 48 rem; en móvil, relleno `s4`). Sin tamaño de pantalla que desborde: las tablas se desplazan dentro de su caja (`TableWrap`).
  1. *Elegir*: zona de borde discontinuo (`--line-strong`; `--accent` al arrastrar encima) con icono `Upload`, «Arrastra aquí un fichero o» y el botón principal «Elegir fichero» (el `input` de fichero va oculto y fuera del orden de tabulación; el botón lo abre). Los errores 403, 409, 413, 415 y 422 salen en un `Alert` bajo la zona, con el texto de i18n por estado (el 422 añade el motivo de la API; el 409 no, porque su `info` es un id).
  2. *Mapeo de una tabla*: casilla «La primera fila es la cabecera» y, si hay varias, selector «Hoja»; «Plantillas de mapeo» (aplicar, borrar, guardar con nombre; la que tenga exactamente las mismas columnas se aplica sola y se dice en una línea `role="status"`); «Columnas» en tarjetas de dos columnas (una en móvil), cada una con nombre, un ejemplo, el selector «Qué es la columna» (Ignorar, Entidad de tipo…, Propiedad de la columna…) y, según el caso, el selector de tipo con campo de filtro («Filtrar tipos…») o «propiedad de la columna X» más el nombre; «Enlaces» (origen, etiqueta, destino y quitar; con menos de dos columnas-entidad, «Añadir enlace» va desactivado y una línea explica por qué); «Vista previa» con las 20 primeras filas. «Importar» (principal, con «Cancelar» a su lado) valida antes de enviar y, si algo falla, lista los problemas en un `Alert` (`role="alert"`).
  3. *Mapeo `.mtgx`*: lista «tipo del fichero (n entidades)» → selector de tipo de Rastro con la propuesta.
  4. *Progreso*: barra `role="progressbar"` (`--panel-2` de fondo, `--accent` de relleno, 8 px, sin animación con `prefers-reduced-motion`), el porcentaje en `tabular-nums` y «Cancelar importación». Mientras corre, Escape no cierra el diálogo; en el mapeo, cerrar cancela la importación pendiente.
  4b. *Colocación*: en el grafo abierto, lo nuevo se distribuye (orgánico) a la derecha de lo que había, con las etiquetas separadas, y la cámara encuadra todo; lo deshace el mismo «Deshacer» de la importación.
  5. *Resumen*: `Alert` ok «Importación terminada» (y, en el grafo abierto, que un solo «Deshacer» la quita entera), cifras en lista de definición (entidades nuevas y fusionadas, enlaces, filas saltadas, evidencias solo si no son 0), primeros 20 elementos saltados con su motivo (un valor no válido nombra el tipo: «Fila 10: «999.999.1.1» no es válido como Dirección IPv4»), avisos; en `error`, el motivo; cancelada, que el grafo no cambió.
- **«Importar en un grafo nuevo»** (página del caso, junto a «Crear grafo»): crea el grafo con el nombre del fichero sin extensión (con « (2)», « (3)»… si ya existe) y abre el mismo diálogo con el fichero ya subido; al terminar ofrece «Abrir el grafo».
- **Componentes nuevos:** `FileMenu`, `ImportDialog`, `TableMapping`, `ColumnRow`, `LinksEditor`, `TemplatesBar`, `PreviewTable`, `MtgxMapping`, `TypePicker`, `ProgressView`, `SummaryView`, `ExportDialog` y `ExportStatus` (en `features/importexport/`); `Dialog` admite `wide`. Sin tokens nuevos.

## 15f. Imagen e informe (F4b)

- **Menú «Archivo».** Nuevo grupo «Imagen» con «Exportar imagen…», visible para **todos** los roles que ven el grafo (también `viewer` y `auditor`, que antes no tenían menú).
- **Diálogo «Exportar imagen»** (`Dialog` estrecho). Tres grupos de opciones (`RadioGroup` de `ui/`: `fieldset` con `legend` en 13 px `--ink-2`; radios de 20 px con `accent-color: var(--accent)`, filas de 44 px, 32 con ratón; `inline` para grupos cortos; una opción desactivada apunta con `aria-describedby` al texto que lo explica): «Formato» (PNG a doble resolución, SVG), «Qué incluir» (grafo entero sin mover la vista, lo que se ve ahora) y «Fondo» (claro para imprimir, por defecto, o el del tema actual); casilla «Añadir leyenda»; una línea en `--ink-2` que dice que solo sale lo visible y que queda en la auditoría; «Exportar» (principal) y «Cancelar». Con más de 5.000 entidades visibles, SVG va desactivado y una línea en `--warn` con `TriangleAlert` explica que saldrá en PNG. El estado usa el mismo aviso fijo de la exportación (`ExportStatus`).
- **La imagen.** Fondo `--canvas` del tema elegido; nodos con el color de su categoría y el icono blanco del tipo; aro de marcador; etiquetas a la derecha en `--ink`, por encima de los enlaces y sobre una placa del color del fondo (radio 3 px) con halo, para que ningún enlace las tache (hasta 2.000 entidades, y sin pisarse: la de un nodo mayor gana); enlaces sin color propio con el neutro del tema de la imagen; flechas del color del enlace; leyenda debajo del grafo (24 entradas como mucho y «+N»), sin tapar nada.
- **Diálogo «Generar informe»** (`Dialog` estrecho, desde «Generar informe…» del grupo «Exportar», solo `analyst` y `admin`). Los mismos grupos de radios: «Formato» (PDF, Word), «Qué incluir» (el grafo entero con su número de entidades, o la selección «con sus enlaces entre sí»; sin selección, desactivada y dicho), «Idioma del informe» (por defecto, el de la interfaz), «Clasificación en cada página» (Ninguna, Uso interno, **Confidencial** por defecto; Formato, Idioma y Clasificación en fila); casilla «Incluir la imagen del grafo» (marcada); una línea en `--ink-2` (se genera en el servidor, se descarga una vez, queda en la auditoría). Con más de 2.000 entidades, esa línea pasa a `--err` con `role="alert"` y propone una selección o el CSV, y «Generar» se desactiva. Los botones van en un pie fijo (`sticky`, borde `--line`) para que no queden bajo el pliegue en un móvil. El progreso («Generando el informe…», con `Loader2` que gira solo sin `prefers-reduced-motion`) y el resultado van en el aviso fijo de la exportación.
- **El informe** (PDF A4 y DOCX): portada con caso, finalidad, base jurídica, revisión, autor y fecha; marca de clasificación arriba de cada página y pie con caso, fecha y «Página n / N»; resumen por tipo, imagen (fondo claro), tabla de entidades por tipo, notas, marcadores y anexo de procedencia (fuente, transform, fecha, quién, URL y SHA-256). DejaVu Sans; sin nombre de organización.
- **Componentes nuevos:** `RadioGroup` (en `ui/`), `ImageDialog` (en `features/imageexport/`) y `ReportDialog` (en `features/reports/`). Sin tokens nuevos.

## 16. Extensiones: servidores remotos y paquetes (F6 · E6)

- **Página «Extensiones»** (`/admin/extensions`, solo `admin`, en el grupo «Administración» de la barra superior). `h1` y dos pestañas con el componente `Tabs` (`ui/Tabs.tsx`, patrón *tabs* de WAI-ARIA con activación automática): «Servidores remotos» y «Paquetes». Un solo tab stop; flechas, Inicio y Fin cambian de pestaña. Pestaña activa con borde inferior de 2 px `--accent`; las demás en `--ink-2`; 44 px de alto (36 con ratón). El anillo de foco va hacia dentro (`outline-offset` negativo) para que `overflow-x-auto` no lo recorte, y el `tabpanel` es enfocable (`tabIndex=0`). La pestaña va en `?tab=packages` (la de servidores es la de por defecto).
- **Servidores remotos** (`RemoteServersPanel`). `Panel` con «Añadir servidor» (primario, icono `Plus`) en la cabecera y una tabla (`TableWrap`): nombre en mono con chips de tipo («Rastro» o «TRX») y, si lo declaró un paquete, «Del paquete x»; URL en mono; `Switch` con «Activo/Inactivo» en texto; token como icono `KeyRound` + «Con token» / «Sin token» (el valor nunca se muestra); nº de transforms; última lectura con los avisos como lista bajo un encabezado en `--warn` con icono `TriangleAlert`. Acciones en una fila que envuelve: «Leer manifiesto» (Rastro) o «Transforms TRX», «Probar», «Editar» y «Borrar» (fantasma); cada botón lleva el nombre del servidor como texto solo para lectores.
- **Alta y edición** (`RemoteServerDialog`, `Dialog` estrecho). Nombre (mono, con su regla en la ayuda), tipo, URL (mono) y token (`type="password"`, `autoComplete="new-password"`, con la ayuda «no se vuelve a mostrar»). En edición el nombre y el tipo son de solo lectura, el token se llama «Token nuevo» y vacío conserva el actual, y hay una casilla «Servidor activo». Los errores del cliente y los del servidor (`name_taken`, 422 con campo) salen bajo su campo con `aria-invalid` y el foco va al primero. El token nunca pasa por `useMutation` ni por la caché de consultas: se envía con `useAction` (estado local) y el campo se vacía al guardar.
- **Resultado** (`ServerResultDialog`, ancho). «Leer manifiesto»: «N transforms aceptados» (`--ok`, `CheckCircle2`) con su nombre y el id `remote.<servidor>.<id>` en mono, y «N avisos» (`--warn`, `TriangleAlert`) con uno por transform rechazado. «Probar»: `Alert` ok o de error con el estado HTTP. Un error del manifiesto (`manifest_rejected`) sale como `Alert` sobre la tabla con el motivo del servidor.
- **Lista TRX** (`TrxTransformsDialog`, ancho). Textarea en mono de 16 filas con el JSON de la lista guardada (o una plantilla); un JSON roto o que no sea una lista se señala en el campo antes de enviar; el 422 `transforms_invalid` se muestra como `Alert` con una línea «Transform «x»: motivo» por cada transform rechazado, y la lista anterior se conserva.
- **Paquetes** (`PackagesPanel`). Tabla con paquete (nombre e id en mono), versión, origen (chip «Incluido», «Subido» o «URL», con la URL debajo), firma (huella en mono, «sin firma» o «Incluido en Rastro»), SHA-256 de 12 caracteres en mono (completo en `title` y para lectores), tipos y servidores. Un paquete que no carga lleva un encabezado `--err` con `TriangleAlert` y la lista de problemas. «Desinstalar» no sale en los incluidos. Tras instalar o desinstalar, un `Alert` ok sobre la tabla.
- **Instalar** (`InstallPackageDialog`, ancho). `RadioGroup` «Origen del paquete» (subir `.zip` o desde una URL); en subida, dos `input type="file"` con etiqueta visible (el `.zip` obligatorio y la firma opcional); en URL, dos campos en mono. Recuadro con `--line` con la casilla «Instalar sin firma» **desmarcada por defecto** y, enlazado con `aria-describedby`, el aviso del riesgo en `--warn` con `TriangleAlert`. Si la API responde 422 `terms_not_accepted`, no es un error: aparece, con borde `--warn`, el bloque «Términos del paquete» (texto, fuentes con licencia y enlace a su documentación con `rel="noopener noreferrer nofollow"`) y la casilla «Acepto los términos»; sin marcarla no se reintenta. Los demás errores van en un `Alert` con el motivo del servidor y, en `package_invalid`, la lista de problemas.
- **Desinstalar.** Diálogo que nombra el paquete y su versión y avisa de cuántos servidores remotos se borrarán con él; el 409 `package_in_use` dice cuántas entidades usan sus tipos y que hay que borrarlas o cambiarles el tipo.
- **Chip «remoto»** (`RemoteChip`, en `features/transforms/`). Icono `Server` (14 px, trazo 1.75, igual en el menú y en la administración) + «remoto» a 12 px, con borde `--line` y texto `--ink-2` (no es una advertencia, así que no usa `--warn`); nombre accesible «Remoto: servidor <nombre>» (sin `title`: el texto para lectores basta). En el menú de transforms va tras «activo» y antes de «heredado»; en la administración de transforms, en la columna Requisitos. La administración agrupa los remotos en un `Panel` «Servidor remoto <nombre>» con su set `remote.<nombre>`.
- **Estados de las acciones de fila.** «Leer manifiesto» y «Probar conexión» muestran `loading` en el botón pulsado y dejan los demás de la fila y de la tabla con `aria-disabled` (no `disabled`: no pierden el foco ni salen del orden de tabulación) sin actuar. Un `role="status"` sobre la tabla dice «Leyendo el manifiesto de x…» o «Probando la conexión con x…». Al terminar con error, o al cerrar el resultado, el foco vuelve al botón de origen (por ref). Los errores del servidor van tras una explicación en llano, con el detalle técnico plegado bajo «Detalles».
- **Móvil.** Las dos tablas usan `TableWrap cards` con `data-label` en cada celda: por debajo de 640 px cada fila es una tarjeta, sin desplazamiento horizontal.
- **Términos al cambiar el origen.** Cambiar el fichero, la firma, la URL o el modo del diálogo de instalar borra los términos mostrados y la casilla «Acepto los términos», y `accept_terms` solo se envía si hay términos mostrados y marcados: nunca se acepta un paquete por haber aceptado otro. Al aparecer los términos el foco va a la casilla, descrita por el título y el texto. Con 0 claves de confianza un aviso lo dice, y con «Instalar sin firma» marcada el botón de acción se llama «Instalar sin firma». Un campo inválido recibe el foco y su error va en una región `aria-live` enlazada con `aria-describedby`.
- **Token.** Mientras se escribe, un botón «Mostrar»/«Ocultar» (`aria-pressed`) alterna el campo; el valor guardado nunca se muestra. Tras guardar, un `Alert` ok dice el siguiente paso.
- **Editor TRX.** Explica cada campo en llano; el error de `JSON.parse` se traduce a «línea L, columna C» (o a un mensaje genérico); un campo inválido recibe el foco y los 422 se enlazan con `aria-describedby`; con cambios, cancelar o Escape piden confirmación en línea («Seguir editando» / «Descartar cambios»); «Restaurar ejemplo» devuelve la plantilla.
- **Textos en llano.** Cada pestaña abre con una frase que explica qué es (servidor remoto, manifiesto, TRX, paquete, firma). «SSRF», «Ed25519», «Authorization» y `remote.<nombre>.<id>` no salen en la interfaz. «Borrar» y «Desinstalar» van con texto `--err`; borrar un servidor de un paquete avisa de que solo se recupera reinstalándolo. Los `h2` («Servidores registrados», «Paquetes instalados») no repiten el nombre de la pestaña; las pistas son de 13 px.
- **Componentes nuevos:** `Tabs` (en `ui/`), `ExtensionsPage`, `RemoteServersPanel`, `RemoteServerDialog`, `ServerResultDialog`, `TrxTransformsDialog`, `PackagesPanel`, `InstallPackageDialog` y `RemoteChip`. Sin tokens nuevos.
- **Textos** (`remote.*` y `packages.*` en `es.json` y `en.json`): verbos en los botones («Añadir servidor», «Leer manifiesto», «Instalar paquete», «Desinstalar paquete»), errores que dicen qué pasó y qué hacer, y el token siempre descrito como «cifrado y no se vuelve a mostrar».

## 17. Machines (F5, plan en F5-PLAN.md)

Decidido por Claude; revisable. Se implementa en E7 y E8, y la revisión de
frontend de E10 se hace contra esta sección.

### 17.1 Tokens nuevos: colores por paso

Halo de las entidades que produce cada paso de la ejecución abierta. Se usan en orden y vuelven a empezar a partir del
séptimo paso; el panel numera los pasos, así que el color nunca es la única pista. Contraste ≥ 3:1 contra `--canvas`
en los dos temas. Comprobado en E7 con la simulación de deuteranopía de Machado (2009): dos colores consecutivos
cualesquiera se separan con ΔE ≥ 15 en los dos temas. Los tonos iniciales de `--step-2`, `--step-3`, `--step-5` y
`--step-6` se ajustaron de luminosidad para lograrlo (en el oscuro, `--step-4` y `--step-6` se confundían, ΔE 1,1).
La prueba `stepColors.test.ts` comprueba el contraste, la paridad con `tokens.css` y la separación.

| Token | Claro | Oscuro |
|---|---|---|
| `--step-1` | `#0f766e` | `#5eead4` |
| `--step-2` | `#4f46e5` | `#bac5fd` |
| `--step-3` | `#c5420c` | `#fca055` |
| `--step-4` | `#a21caf` | `#df46f7` |
| `--step-5` | `#49760e` | `#a3e635` |
| `--step-6` | `#02527d` | `#3fbff8` |

- **Halo:** anillo de 3 px por fuera del anillo de bookmark (no lo tapa), al 85 % de opacidad. Se pinta por
  `setStyleSource`, como los viewlets, sin operaciones.
- **Duración:** mientras el panel de ejecución está abierto y hasta 60 s después del final, con un fundido de 300 ms
  al quitarlo. Con `prefers-reduced-motion`, sin fundido: el halo aparece y desaparece de golpe (se sigue pintando,
  porque es información y no adorno).
- **Resaltado de un paso:** al pasar o enfocar una fila de paso en el panel, sus entidades usan el resaltado de
  análisis de F3a (`--warn`, motivo `step` en `viewStore`, que no sale en el estado del análisis); al salir, vuelve
  lo que estuviera resaltado. *Desviación E7:* el lienzo no tiene atenuación del resto, así que no se atenúa.
- **Implementación:** `mirror.ts` admite varias fuentes de estilo con clave (`viewlet` y `machine`); el halo es el
  atributo `halo` y `sigmaConfig.ts` lo dibuja como borde del fondo del nodo (relleno 6 px + borde 3 px).

### 17.2 Componentes

- **Página «Machines»** (`MachinesPage`, `/machines`, enlace en la barra superior).
  - `h1` y una frase en llano: «Una machine encadena transforms y filtros y los ejecuta por ti, paso a paso».
  - Tabla (`TableWrap cards` por debajo de 640 px) con nombre (y el id en mono, `--ink-2`), origen (chip «De
    paquete: core» o «Propia»), tipo de entrada con su icono, nº de pasos, chips de requisitos y disponibilidad.
  - Chips de requisitos, los mismos que en la administración de transforms: «Clave» (`Lock`), «Deja rastro»
    (`Footprints` en `--warn`), «Datos personales» (`ShieldAlert` en `--warn`), y además «Trigger» (`Zap`) y
    «Programable» (`CalendarClock`).
  - Una machine no disponible lleva `TriangleAlert` en `--err` con «No disponible: falta <transform>».
  - Acciones: «Nueva machine» (primario, `Plus`) en la cabecera; por fila «Editar» (solo las propias), «Duplicar» y
    «Borrar» (texto `--err`, diálogo que nombra la machine).
- **Editor** (`MachineEditor`, página `/machines/:ref`).
  - A la izquierda, el YAML con CodeMirror 6 en mono de 13 px, números de línea y los colores de `--ink`, `--ink-2`,
    `--accent` y `--info` para claves, valores y comentarios. Cargado bajo demanda; mientras llega, un esqueleto con
    la altura del editor.
  - A la derecha (debajo en móvil), «Problemas»: una lista `role="list"` con «Línea L, columna C: mensaje», que al
    activarla lleva el cursor a esa posición. Encima, un `role="status"` con «Validando…», «Sin problemas» (`--ok`,
    `CheckCircle2`) o «N problemas» (`--err`, `TriangleAlert`).
  - Cada error se subraya en su línea (`--err`) con un marcador en el margen que tiene nombre accesible.
  - Las de paquete se abren de solo lectura, con «Duplicar para editar».
  - «Guardar» (primario) se deshabilita con problemas; un 409 de versión muestra un `Alert` con «Otra persona la ha
    cambiado: recarga para ver su versión».
  - Teclado: Tab sale del editor (sin `indentWithTab`); `Ctrl+]` y `Ctrl+[` sangran; la ayuda del editor lo dice.
    Salir con cambios pide confirmación en línea, como el editor TRX.
- **Menú contextual** (`MachineMenuSection` dentro de `TransformMenu`). Sección «Machines» encima de los sets, con las
  machines cuya entrada acepta la selección. Mismos chips que en la página. Elegir una abre el diálogo de lanzar. No
  aparece en modo lectura.
- **Lanzar** (`LaunchMachineDialog`, ancho).
  - Arriba, nombre, descripción y «Se ejecutará sobre N entidades».
  - Lista numerada de pasos, cada uno con su número en el color de paso, el nombre en llano (el del transform o
    «Filtrar…», «Seleccionar nombres DNS» con el tipo de su filtro en plural y en minúscula, «Preguntar…») y sus chips.
    El plural sale de `machines.type_plural` para los 48 tipos del núcleo; un tipo de otro paquete usa su nombre del
    catálogo con la inicial en minúscula (salvo siglas), porque el catálogo no trae plural.
  - Los disclaimers pendientes, con su texto, y la casilla «Acepto los avisos de las fuentes».
  - La casilla «Confirmo ahora los pasos que gastan cuota o tratan datos personales; no volverá a preguntar»,
    **desmarcada por defecto**, con la lista de esos pasos enlazada con `aria-describedby`.
  - Botones «Cancelar» y «Lanzar machine» (primario).
  - 409 `machine_run_active`: `Alert` con enlace a la ejecución activa.
- **Panel de ejecución** (`MachineRunPanel`). Comparte el panel inferior con «Salida» mediante `Tabs` («Salida» y
  «Machine»), 256 px, `section` con `h2`.
  - Cabecera: nombre de la machine, estado (icono y texto), «Paso n de m», «Transcurrido: mm:ss» y las acciones.
  - Acciones según el estado: «Pausar» (`Pause`), «Reanudar» (`Play`) y «Cancelar machine» (`OctagonX`, botón
    secundario con borde, texto `--err`, con confirmación en línea; nunca `Square`, que parece una casilla).
  - Tras cada paso que añade entidades se colocan con la colocación de la importación (F4a) y se encuadra el grafo.
    Si el usuario movió la vista (rueda, arrastre del fondo o pellizco, botones de zoom, o el teclado al salirse de la
    vista; arrastrar una entidad no cuenta) durante la ejecución, no se le quita: aparece una línea con el
    botón «Ajustar a la vista» (`Maximize2`).
  - Una fila por paso: número en un círculo con su color de paso, nombre, estado, «N entradas → M resultados» y, en
    los `run`, «N de caché» y «N con error» como en «Salida».
  - Tras un `delete_unselected`, la fila ofrece «Deshacer el borrado (N entidades)».
  - Un `aria-live="polite"` anuncia solo los cambios de estado de la ejecución, nunca cada resultado.
- **Estados de la ejecución** (icono + texto, nunca solo color): En cola (`Clock`, `--ink-2`), En curso
  (`Loader2` con giro, sin él con movimiento reducido, `--accent`), En pausa (`Pause`, `--ink-2`), Esperando tu
  respuesta (`MessageCircleQuestion`, `--warn`), Esperando hueco en la cola (`Hourglass`, `--ink-2`, con «Tienes
  muchos transforms en cola; seguirá sola»), Terminada (`CheckCircle2`, `--ok`), Con error (`XCircle`, `--err`,
  con el motivo en llano) y Cancelada (`Ban`, `--ink-2`).
- **Estados de un paso:** Pendiente (`Circle`, `--ink-2`), En curso (como arriba), Hecho (`Check`, `--ok`), Sin
  entradas aplicables (`MinusCircle`, `--ink-2`), Con error (`XCircle`, `--err`), Saltado por cancelación (`Ban`,
  `--ink-2`) y Esperando respuesta (`MessageCircleQuestion`, `--warn`).
- **Pregunta** (`MachinePromptDialog`).
  - Se abre sola para quien lanzó la ejecución si tiene el grafo abierto. Para los demás, la fila del paso muestra
    «Responder» y llega un aviso a la campana.
  - Título «La machine espera tu respuesta». Debajo, el texto de la pregunta (o, si es implícita, «El siguiente paso
    gasta cuota de tu clave de <fuente>» o «…trata datos personales»), el paso siguiente con sus chips y el plazo
    con la hora y una cuenta atrás viva («Se cancelará a las 15:40 (en 2 min) si nadie responde»).
  - Botones «Detener la machine» (secundario, texto `--err`) y «Continuar» (primario). Escape cierra sin responder
    (la pregunta sigue pendiente). El foco empieza en «Continuar».
  - Una respuesta de otra persona cierra el diálogo con un `Alert` «Ya respondió otra persona» (*desviación E7:* los
    eventos de la ejecución no traen quién respondió). Si la respuesta propia llega tarde (409 `prompt_mismatch` o
    `prompt_expired`), el diálogo lo dice: «Ya respondió otra persona o el plazo terminó».
- **Triggers del grafo** (`TriggersPanel`). Un botón nuevo «Automatización» (`Workflow`) en la barra del grafo abre
  un panel derecho de 360 px con `Tabs` «Triggers» y «Programación»; en modo lectura se ve, pero sin controles.
  - Lista de las machines con triggers, cada una con su `Switch` («Activo» o «Inactivo» en texto) y la condición en
    llano, más la expresión en mono.
  - Activar uno que gasta cuota o trata datos personales pide la confirmación en línea.
  - Con el interruptor global apagado, `Alert` en `--warn`: «Un administrador ha pausado los triggers».
  - El aviso de tope alcanzado sale en la campana.
- **Programación** (`SchedulesPanel` y `CronField`).
  - Alta con la machine, las entradas (la selección actual), el cron, la zona horaria (por defecto la del navegador),
    el webhook (si hay alguno) y la confirmación.
  - `CronField`: campo en mono con ayuda en llano («Cada lunes a las 07:00») y las 3 próximas ejecuciones en la zona
    elegida. Un cron no válido muestra el motivo debajo, con borde `--err`. Hay atajos: «Cada día», «Cada lunes» y
    «Cada hora».
  - Lista con próxima y última ejecución, el diff de la última («3 nuevas, 1 desaparecida») y «Pausar» o «Borrar».
- **Campana** (`NotificationsBell`, en `TopBar`).
  - Icono `Bell` con un contador de no leídos (punto `--accent` con número; nombre accesible «Avisos: N sin leer»).
  - Abre un popover de 360 px con la lista (icono por tipo, texto, fecha relativa y enlace al grafo o la ejecución),
    «Marcar todo como leído» y un estado vacío «No tienes avisos».
  - Sin sonido ni animación más allá del cambio de número.
- **Administración › Automatización** (`AutomationPage`, `/admin/automation`, solo `admin`), con `Tabs`:
  - «Límites»: interruptor global de triggers, interruptor de programaciones y tope por grafo y hora.
  - «Webhooks»: tabla y diálogo de alta, como los servidores remotos de §16. El secreto sale una sola vez, en un
    campo de solo lectura en mono, con «Copiar» y «No se volverá a mostrar». Además, «Probar» y «Rotar secreto»
    (con confirmación) y el estado de la última entrega.

**Notas de implementación de E8:**

- El botón «Automatización» de la barra del grafo usa `CalendarClock` y no `Workflow` (que ya es el de «Transforms»). El panel
  ocupa el lugar del detalle (mismo hueco derecho de 360 px) y se carga bajo demanda; al abrir una colección o el detalle se cierra.
- `Switch` admite `disabled` y `stateText` (en triggers, «Activo»/«Inactivo»). Un trigger con transforms que gastan cuota o
  tratan datos personales pide la confirmación en línea (grupo con el foco); un 428 `disclaimer_required` muestra los avisos con
  su casilla. Los avisos que no son errores usan `WarnNote` (`--warn`, icono + texto).
- `CronField` calcula las 3 próximas ejecuciones en el navegador (`cron.ts`, mismo subconjunto que el servidor, con salto y
  repetición de hora en el cambio horario); la programación guardada trae las del servidor. Zona por `datalist` IANA.
- La campana es un trozo perezoso: sondea cada 60 s, su lista es un `dialog` sin modal (Escape y clic fuera la cierran). Un
  aviso enlaza a `/cases/<case_id>/graphs/<graph_id>?machine_run=<id>` (necesita `case_id` en el `payload`); `MachineHost`
  abre esa ejecución y limpia el parámetro.
- El secreto de un webhook vive solo en el estado del diálogo (llamadas con `useAction`, nunca `useMutation`): al cerrar no queda
  en la caché de consultas ni en la de mutaciones.
- Menú de transforms (F6): el encabezado de grupo es el nombre de la fuente (`source`) y se quita si el grupo tiene un solo
  transform; cada marca (rastro, clave, datos personales, heredado) lleva texto accesible y tooltip, y el pie del menú trae
  una leyenda con las marcas visibles. «Salida de transforms» muestra «transform · valor de entrada» (o «N entidades»).

**Notas de implementación de E7:**

- El panel inferior (`BottomPanel`) solo muestra las pestañas cuando hay una ejecución de machine; si no, es el panel
  «Salida» de siempre. Un transform nuevo lleva a «Salida»; lanzar una machine, a «Machine».
- El número de paso (`StepNumber`) lleva el color de paso en el borde del círculo y el número en `--ink`, para que se
  lea en los dos temas (un relleno de color no da contraste con texto en todos los tonos).
- En el editor, los marcadores del margen tienen nombre accesible, pero CodeMirror oculta el margen a los lectores de
  pantalla: la lista «Problemas» es la alternativa accesible.
- La página y el editor de machines son rutas perezosas; CodeMirror va en su propio trozo (`yamlEditor`), que solo
  pide el editor (`editorLoader.ts`). `scripts/check_bundle.mjs` comprueba que no entra en el bundle inicial.
- Elegir una machine no disponible en el menú no hace nada (está `aria-disabled`, con «No disponible» en su texto).

### 17.3 Textos

- Claves `machines.*`, `notifications.*` y `automation.*` en `es.json` y `en.json`. *E7:* `machines.nav` va en
  `es.json`/`en.json`; el resto de `machines.*`, en `i18n/machines/{es,en}.json`, que se registra al cargar el código
  de machines (`features/machines/texts.ts`) para no pesar en el bundle inicial.
- «Machine» se mantiene en los dos idiomas: es el término del producto, como «transform».
- Los errores dicen qué hacer: «La machine se ha parado porque la revisión del caso venció el 12/12. Actualiza la base
  jurídica para seguir».
- No salen en la interfaz «cron» sin explicar, «HMAC», «SSRF», `custom.<uuid>` ni `step_seq`.

### 17.4 Componentes nuevos

`MachinesPage`, `MachineEditor`, `MachineMenuSection`, `LaunchMachineDialog`, `MachineRunPanel` (con `RunStepRow`,
`StepNumber` y `BottomPanel`), `MachinePromptDialog`, `TriggersPanel`, `SchedulesPanel`, `CronField`, `NotificationsBell`, `AutomationPage` y
`WebhooksPanel`. Tokens nuevos: `--step-1` a `--step-6`.

### 17.5 Patrones de la revisión de frontend de F5

- **Secreto de un webhook** (`SecretView`): Escape no lo destruye. Pide en línea «¿Ya lo has copiado?» con «Volver al
  secreto» (foco inicial) y «Cerrar sin copiarlo»; otro Escape vuelve al secreto, y «Ya lo he guardado» sigue siendo
  la salida clara. El secreto nunca pasa por la caché de consultas. El detalle técnico (cabecera
  `X-Rastro-Signature`) va en un `<details>` «Detalles técnicos». Rotar usa el patrón destructivo (`danger`, foco en
  «Cancelar»).
- **Campana de avisos:** una lista sin leer lleva un punto de `--accent` (además del fondo y del texto «Sin leer» para
  lectores de pantalla); la lista se cierra al sacar el foco con Tab; una región `role="status"` anuncia «Tienes N
  avisos nuevos» solo cuando el recuento sube tras la primera carga. El enlace de cada aviso dice qué hace:
  «Responder» (`prompt_pending`), «Ver la ejecución» (`machine_failed`) o «Abrir el grafo», con `?machine_run=<id>`
  cuando hay ejecución. Un aviso de machine fallida dice el motivo con `machines.error.<code>`.
- **Elementos deshabilitados de un menú** (machines y transforms): se atenúan solo el nombre y los iconos o chips
  (`group-aria-disabled:opacity-50`); el motivo («No disponible», cuota agotada) se queda en `--ink-2` al 100 %.
- **Foco tras acciones en línea:** el bloque de confirmación (cancelar machine, activar un trigger, avisos de las
  fuentes) recibe el foco al abrirse y lo devuelve a quien lo abrió al cerrarse; tras un error en la pregunta de la
  machine, el foco vuelve al botón pulsado; al crear una programación, un aviso «Programación creada.» recibe el foco, y
  al cancelar vuelve a «Nueva programación». Pausar y reanudar usan `Button` con `loading` (bloqueado mientras se envía).
- **Paso de ejecución enfocable** (`RunStepRow`): lleva `aria-label` («Paso N: nombre, estado. Al enfocarlo se
  resaltan…»), «Responder» es primario mientras espera, y al enfocar solo cambia el contorno (no el fondo, para que
  `--warn` conserve su contraste).
- **Editor de machines:** «Guardar» (único primario) vive en las acciones de la cabecera de la página. Con cambios sin
  guardar, `beforeunload` pide confirmación al cerrar o recargar la pestaña. *Excepción:* la navegación interna no se
  bloquea (la aplicación usa `BrowserRouter`, sin `useBlocker`); ahí avisa el botón «Volver».
- **Campo de cron:** la vista previa visible se actualiza al instante, pero la región `aria-live` solo anuncia tras
  ≈ 800 ms sin teclear o al salir del campo.
- **Páginas de lista:** el vacío ofrece la llamada a la acción principal («Nueva machine») a quien puede crear; el
  error de carga ofrece «Reintentar»; los filtros usan `ui/Field`.
- **Textos de parada:** toda razón de parada dice qué hacer y tiene un texto de reserva (`stopped.other`) para que
  nunca se vea una clave cruda. Los topes se explican sin «despliegue» ni «operaciones».
- **Botón cargando:** el giro del icono es `motion-safe:animate-spin`.
- **Botón bloqueado sin perder el foco** (`aria-disabled`, F6b-3): `ui/Button` lo pinta igual que `disabled`
  (`opacity-50`, `cursor-not-allowed`) y sin iluminarse ni cambiar de fondo al pasar el ratón, en las cuatro
  variantes, para que no parezca activo. El propio botón ignora el clic (y así Intro y Espacio).
- **Chips de estado** (`ui/Badge`): el texto nunca se parte (`whitespace-nowrap`) ni el chip se encoge en una celda
  estrecha (`shrink-0`). Con textos largos (inglés, nombres de fuente) su contenedor lleva `flex-wrap`.

## 18. Agentes: tokens y aprobaciones (F7, plan en F7-PLAN.md)

Decidido por Claude; revisable. Se implementa en E6 y la revisión de frontend de
E8 se hace contra esta sección. Sin tokens de color nuevos: se reutilizan `--warn`, `--err`, `--ok`, `--accent`,
`--ink-2` y `--line`.

- **Panel «Acceso de agentes (MCP)»** (`AgentTokensPanel`, en «Mi cuenta», tras las claves de API). Abre con una
  frase en llano: qué es un token y que lo que lea el agente sale hacia el proveedor del modelo que uses. Tabla
  (`TableWrap cards` en móvil): nombre, prefijo en mono (`rst_pat_ab12…`), chip de alcance («Solo lectura» o «Lectura
  y escritura»), caduca (fecha relativa y absoluta en `title`), último uso, estado («Activo», «Caducado» o «Revocado»
  en texto, nunca solo color). «Nuevo token» es el único primario. «Revocar» usa el patrón destructivo (`danger`, foco
  en «Cancelar»). Con `RASTRO_MCP_ENABLED=false`, un `Alert` lo dice y el botón queda deshabilitado con el motivo.
- **Crear** (`CreateAgentTokenDialog`, estrecho): nombre, `RadioGroup` de alcance (lectura por defecto; a `viewer` y
  `auditor` solo se les ofrece lectura), `RadioGroup` de caducidad (7, 30 —por defecto— o 90 días) y contraseña actual
  (`type="password"`, `autoComplete="current-password"`). Los errores van bajo su campo con `aria-invalid`.
  Si el usuario tiene el MFA activo (`mfa_enabled` de `/auth/me`) sale desde el principio un campo «Código de
  verificación» (`TextInput` mono, `inputMode="numeric"`, `autoComplete="one-time-code"`, máx. 16). Si no lo tiene y la
  API responde `403 mfa_required`, el campo aparece con el foco, la contraseña se conserva y se reenvía con `totp`; no
  es un error ni cierra la sesión. El código se borra tras cada intento y al cerrar; `invalid_totp` va bajo el campo y
  `rate_limited` con MFA dice 15 minutos (el de la contraseña, 5).
- **Token mostrado una vez:** el patrón `SecretView` de §17.5 (Escape no lo destruye, «¿Ya lo has copiado?»), con el
  token en mono y «Copiar». Debajo, «Cómo conectar» en un `<details>`: el comando de Claude Code y la configuración
  de Claude Desktop con el token ya puesto, y la nota de la CA de Caddy. El token nunca pasa por la caché de consultas
  ni queda en el DOM al cerrar.
- **Página «Solicitudes del agente»** (`AgentRequestsPage`, `/agent-requests`, enlace en el menú de usuario con el
  número de pendientes). Pendientes primero, cada una con transform o machine, grafo, nº de entidades, motivos en chips
  y tiempo restante (`role="timer"` sin anunciar cada segundo; aviso `--warn` en el último minuto). Debajo, el
  historial con su estado en texto. Vacío: «No hay solicitudes pendientes».
- **Diálogo de aprobación** (`AgentRequestDialog`, ancho). Cabecera con lo que se ejecutará; chips de motivo
  (`AgentReasonChip`: «Datos personales», «Gasta cuota», «Activo: deja rastro en el objetivo», «Disclaimer»,
  «Machine»), con icono y texto. Lista de entidades con su valor como texto (como mucho 100, con desplazamiento
  propio), settings y límite; en machines, los pasos que se confirman y los disclaimers. «Motivo que da el agente (sin
  verificar)» en un recuadro `--line` con texto plano en `--ink-2`, nunca como HTML ni enlaces activos. Botones
  «Rechazar» (secundario, **foco inicial**) y «Aprobar y ejecutar» (primario, con `loading`). Tras decidir, un `Alert`
  dice el resultado y el foco vuelve a la fila. Una solicitud que caduca con el diálogo abierto lo cierra con un aviso.
- **Texto del agente a prueba de disfraces (F1, F11 y F14 del escaneo F7).** El diálogo enseña exactamente lo que se
  ejecutará y sobre qué: la lista de entidades (tipo y valor, con su recuento) sale **también en las machines**, y el
  resumen de la lista dice «Machine X sobre N entidades». «Aprobar y ejecutar» queda deshabilitado mientras el detalle
  no ha cargado con su lista de entidades; si falla la carga, no trae la lista o trae menos entidades que su `entity_count`, sigue deshabilitado y un texto
  dice que no se puede aprobar sin verlas. Con `access_lost` (el usuario ya no es miembro del caso) no se dice
  «Ninguna entidad»: un texto explica que no se puede aprobar y que puede rechazarla, y el grafo sale como «No
  disponible», sin enlace. Todo texto que el agente puede influir (valores y tipos de entidad, claves y
  valores de los ajustes, motivo, nombres de transform, machine, grafo y token, pasos y disclaimers) pasa por
  `safeText` (`lib/safeText.ts`): los caracteres de control (C0, DEL, C1), de formato (bidi U+202A–U+202E y
  U+2066–U+2069, U+200E/F, U+061C, ancho cero, U+00AD, U+FEFF…) los que se ignoran al pintar (`Default_Ignorable_Code_Point`: relleno hangul U+3164, selectores de variación
  U+E0100…, salvo U+FE0E/U+FE0F), los separadores de línea y párrafo y, en los valores de una línea, los espacios que
  no son el normal (U+00A0, U+200A…) se escriben
  visibles como `<U+202E>` (el motivo y los disclaimers conservan saltos de línea y tabuladores). `SafeValue` lo
  pinta en un `<span dir="ltr">` con `unicode-bidi: isolate` y, si había alguno, añade el chip `--warn` con icono
  «contiene caracteres ocultos». La campana aplica el mismo escape a los nombres del aviso `agent_request`.
- **Campana:** aviso `agent_request` «El agente propone ejecutar «X» sobre N entidades» con la acción «Revisar», que
  abre el diálogo.
- **Auditoría:** chip «agente» con el nombre del token para `actor_kind = agent`, y filtro por tipo de actor.
- **Textos** (`agents.*` en `es.json` y `en.json`): «token» se explica la primera vez; «MCP» solo aparece entre
  paréntesis en el título del panel; los errores dicen qué pasó y qué hacer (`request_stale`: «El agente debe
  proponerla otra vez»).
- **Componentes nuevos:** `AgentTokensPanel`, `CreateAgentTokenDialog`, `AgentRequestsPage`, `AgentRequestDialog`,
  `AgentReasonChip` y `SafeValue`. Reutiliza `SecretView`, `Dialog`, `Alert`, `TableWrap` y `RadioGroup`.

**Como quedó en E6** (lo que difiere o precisa lo de arriba):

- **Contrato de E3 (E6b).** `GET /api/me/agent-tokens` devuelve `{items, mcp_enabled}`: con `mcp_enabled: false` un `Alert`
  informativo («El acceso de agentes (MCP) está desactivado en este servidor…») va sobre la tabla y «Nuevo token» queda
  deshabilitado, con el aviso como descripción (`aria-describedby`). Las solicitudes enseñan `transform_name` y
  `graph_name` (el enlace al grafo lleva el nombre del grafo; el aviso de la campana, solo `transform_name`). Los pasos de
  una machine son `{id, name, ref, reasons}` y los disclaimers `{id, text}`. Códigos con texto propio: `agent_access_disabled`,
  `case_closed`, `token_inactive` y `request_stale`.
- **Interruptor «Acceso del agente» del caso** (`CaseAgentAccess` en `features/cases`, textos en `cases.agent_access`, en «Datos» del detalle del caso, junto al resto de
  ajustes del caso). Usa el `Switch` de admin (`role="switch"`, 44 px, «Activado»/«Desactivado» en texto) con una línea
  de ayuda en `--ink-2` unida por `aria-describedby`: lo que Claude lea se envía al proveedor del modelo. Apagado por
  defecto. Solo el dueño o un admin puede cambiarlo; para el resto va deshabilitado, con la explicación en la misma línea
  y como `title`. El cambio es optimista y, si el servidor falla, vuelve atrás y un `Alert` dice por qué (403: «No tienes
  permiso…»). El diálogo de crear token y «Cómo conectar» añaden: «Claude solo verá los casos en los que actives «Acceso
  del agente»».
- `SecretView` vive ahora en `ui/SecretView.tsx` y recibe sus textos ya traducidos (`labels`) y la ayuda como `children`;
  la usan el webhook (`WebhookSecret`) y el token. El campo del secreto lleva `useId`, no un `id` fijo.
- El enlace «Solicitudes del agente» va en la barra superior (no hay menú de usuario), con el número de pendientes en un
  chip `--accent` (`aria-hidden`; el recuento va en el nombre accesible). Sus textos están en `nav.*` (bundle inicial);
  el resto de `agents.*` se carga con la página y con el panel, que son trozos bajo demanda.
- Las filas de «Solicitudes del agente» son una lista (`<ul>`) de tarjetas, no una tabla: en 375 px no hay desplazamiento
  horizontal. El botón de cada fila es «Revisar» (pendiente) o «Ver» (historial) y su nombre accesible incluye el resumen.
- El diálogo se abre con `?request=<id>` (también desde la campana, con «Revisar»). Una solicitud que ya no está pendiente
  se ve sin «Rechazar» ni «Aprobar», solo «Cerrar». Un 409 `request_not_pending` cierra el diálogo con el motivo.
- Auditoría: filtro «Tipo de actor» (persona, agente, sistema) y, en las entradas de agente, el chip «Agente» junto al
  nombre del token (`details.agent.token_name`).
- **Revisión de frontend de F7:** `Countdown` con `announce` (solo el diálogo) añade una región `role="status"` que avisa
  una vez al entrar en el último minuto y al caducar, no cada segundo; el diálogo de aprobación dice, bajo el detalle,
  que el resultado lo leerá el agente y saldrá hacia el proveedor del modelo (`agents.requests.approve_note`); los
  bloques de órdenes de «Cómo conectar» llevan nombre accesible; el prefijo del token y el nombre del grafo parten
  línea en 375 px.

## 19. Conjuntos de datos y atribución (F6b-1, plan en F6b-1-PLAN.md)

Decisión de Claude; revisable. Se implementa en E7 y la revisión de frontend de
E8 se hace contra esta sección. Sin tokens de color nuevos.

- **Página «Conjuntos de datos»** (`/admin/datasets`, solo `admin`, enlace junto a «Extensiones»). `h1` y una frase en
  llano: «Listas que Rastro descarga y consulta en local, sin mandar tus datos a la fuente». Tabla (`TableWrap cards`
  en móvil): nombre y id en mono; paquete; estado como chip (`--ok` «Al día», `--warn` «Desactualizado» si pasan tres
  intervalos, `--err` «Error», `--ink-2` «Apagado» o «Sin descargar»; siempre con icono y texto, nunca solo color);
  última actualización correcta y próxima (fecha relativa con la absoluta en `title` y para lectores); registros con
  separador de miles; licencia y atribución en `--ink-2`.
- **Error:** bajo la fila, `Alert` `--err` con el mensaje guardado (p. ej. «La UE cambió el token público…») y la
  acción que lo arregla.
- **Acciones de fila:** «Actualizar ahora» (secundario, `loading` mientras se encola; el 409 se explica en línea),
  «Ajustes» (diálogo estrecho con los settings declarados; el token de la UE como texto en mono, no es secreto),
  `Switch` «Encendido/Apagado» si el conjunto tiene interruptor propio (BORME: al encenderlo, un aviso dice qué datos
  personales guarda) y «Vaciar» con texto `--err` y el patrón destructivo (diálogo que nombra el conjunto y el número
  de registros; foco inicial en «Cancelar»; al cerrar, el foco vuelve a la fila).
- **Falta `RASTRO_CONTACT_EMAIL`:** `Alert` `--warn` sobre la tabla que nombra las fuentes afectadas (SEC, Wikidata,
  Nominatim) y cómo ponerla. También en la ficha de esos transforms.
- **Procedencia:** bajo el nombre de la fuente, la atribución en `--ink-2` a 12 px (p. ej. «Fuente de los datos:
  Agencia Estatal Boletín Oficial del Estado»), y la fecha de los datos si vienen de un conjunto.
- **Cuota agotada (`source_quota`):** en el panel de salida, línea `--warn` con `Clock` y «Cuota agotada en X; vuelve a
  probar en N min».
- **Tipos nuevos:** «Paquete de software» (`package`), «Entrada de lista de sanciones» (`gavel`) y «Filtración»
  (`database-zap`), con los colores de su categoría (§2.3).
- **Componentes nuevos:** `DatasetsPage`, `DatasetRow`, `DatasetSettingsDialog` y `ClearDatasetDialog`.
- **Textos** (`datasets.*` en `es.json` y `en.json`): «conjunto de datos», no «dataset»; «Sanciones» como «posible
  coincidencia», nunca «coincide».
- **Retoques de la revisión de E8:** «en cola» se oculta cuando llega una actualización correcta nueva; el diálogo de un
  conjunto sin ajustes ofrece «Cerrar» (no «Cancelar»); el chip de la administración de transforms dice «Falta correo»;
  id, nombre y licencia parten línea (`break-words`) para no desbordar en 375 px.

## 20. Asistente de claves y condiciones de un paquete (F6b-2, plan en F6b-2-PLAN.md)

Decisión de Claude; revisable. Sin tokens de color nuevos.

- **Sección «Asistente de claves»** en Administración → Transforms, antes de «Claves de API». Una frase en llano y
  una tabla (`TableWrap`): fuente en mono; paquete (con «Paquete desactivado» en `--ink-2` debajo si lo está); estado
  con `Badge` («Clave guardada» `--ok`, «Sin clave» `--ink-2`, y tras comprobar «Vale» `--ok`, «Rechazada» `--err`,
  «Cuota agotada»/«El proveedor no responde» `--warn`, «Sin confirmar» `--ink-2`; siempre texto, nunca solo color), anunciado con
  un único `role="status"` que dice la fuente («abusech: Vale»); carga con texto y error con «Reintentar».
  En móvil la tabla pasa a tarjetas (`TableWrap cards`, `data-label` en cada celda). Acciones: enlace «Conseguir la clave» con `ExternalLink` (solo https, otra pestaña, `noopener
  noreferrer`, y el lector oye «(se abre en otra pestaña)»), «Comprobar la clave guardada» si la hay y «Añadir clave» /
  «Cambiar clave». El nombre accesible de cada acción lleva la fuente.
- **Diálogo de la clave:** licencia y cuota en `--ink-2`; campo de contraseña sin autocompletar; aviso si comprobar
  gasta cuota o si la fuente no se puede comprobar; el veredicto en un `role="status"` en frase completa. «Guardar»
  lleva `aria-disabled` (no `disabled`) y un texto con el motivo hasta comprobar (si se puede) y con una clave
  rechazada; si la comprobación falla por error de red, se puede guardar. Intro comprueba, o guarda si la fuente
  no tiene comprobación. Licencia y cuota en un bloque con `max-h` y desplazamiento propio.
- **Lista de paquetes** (Administración → Transforms → Paquetes): una fila por paquete con el nombre y el id en mono
  a la izquierda (se parten si son largos) y el `Switch` siempre a la derecha con «Habilitado/Deshabilitado» en texto
  de ancho mínimo fijo (`min-w-[7rem]`), para que la pista caiga en el mismo sitio en todas las filas;
  la etiqueta del interruptor va solo para lectores (`hideLabel`), porque repetía el nombre. Filas separadas por `--line`.
- **Diálogo de condiciones al activar un paquete:** mismo patrón que las condiciones al instalar (`border-warn`,
  casilla «He leído las condiciones y las acepto», error en línea si no se marca y foco en la casilla, nota de que
  la aceptación queda en la auditoría). El interruptor no cambia hasta aceptar.


## 21. Panel por tipo y «Consultar esta entidad» (F6c, plan en F6c-PLAN.md)

- **Dónde:** dentro del detalle de una entidad (§13), tras la procedencia y antes de «Fijar». Código en
  `apps/web/src/features/graph/detail/typed/`.
- **«Datos de esta entidad»** (`TypedDetail`): una `Section` con una lista de definición en dos columnas
  (`grid-cols-[minmax(7rem,auto)_1fr]`, `text-13`). Etiqueta en `text-ink-2` y valor en `text-ink`.
  - Sin valor: «sin datos» en `text-ink-2` y, si hay transforms que lo traen, un botón `ghost` «Consultar».
  - Listas de vecinas: botones de texto en `font-mono text-13 text-accent` que seleccionan la vecina, y «y N más».
  - URL: enlace solo si empieza por `http(s)://` (`rel="noopener noreferrer nofollow"`); si no, texto.
  - Sí/no, fechas (`toLocaleDateString`, UTC) y números (`toLocaleString`) según el idioma.
  - El texto de las fuentes se pinta siempre como texto, nunca como HTML.
  - **Procedencia de cada dato** (F8, `origin.ts`): bajo el valor, a todo lo ancho, una línea `text-12 text-ink-2`
    «Fuente: <fuentes>» (separadas por « · »; a partir de 4 muestra las 4 primeras y «+N»; el `title` lleva los ids de todos los transform, un
    complemento para el ratón: el texto no depende de él) o «Añadido a mano o importado».
    Un dato «sin datos» no la lleva.
- **«Conexiones»:** total de enlaces y recuento por tipo (`tabular-nums`), de mayor a menor.
- **Botón «Consultar esta entidad»** (`Button` secundario con icono `Search` 16/1.75): solo si el grafo no es de solo
  lectura y el tipo tiene datos con `from`.
- **Diálogo de consulta** (`Dialog` ancho):
  - Cada transform es una fila con borde (`rounded-md border-line p-s2`), casilla, nombre con sus marcas (§14) y una
    línea `text-13 text-ink-2` con la fuente y la cuota («gasta cuota de X · quedan N hoy»).
  - Línea `text-warn` si es activo o de datos personales. Línea `text-err` con el motivo si está bloqueado: sin clave,
    sin cuota o sin correo de contacto; la casilla va deshabilitada.
  - Arriba, `Alert kind="warn"` solo si alguno de los marcados es activo.
  - Preseleccionados: los que se pueden lanzar y no tratan datos personales.
  - Condiciones sin aceptar: el texto en `bg-panel-2` y una casilla única «Acepto las condiciones…».
  - «Consultar (N)» va con `aria-disabled` y no hace nada si no hay ninguno marcado o faltan las condiciones.
    «Cancelar» no lanza nada.

## 22. Pie con la licencia y el código fuente (F8-09)

- `SourceLink` (`apps/web/src/app/SourceLink.tsx`): una línea centrada `text-12 text-ink-2` (contraste ≥ 7:1 en ambos temas) «Rastro · software libre con licencia
  AGPL-3.0 · Código fuente», bajo el formulario del login y al final de cada página (mismo ancho que `Page`, `max-w-5xl`).
- Es un `<footer>`: en las páginas con sesión es el pie de la página (`contentinfo`); en el login va dentro de `<main>`, sin rol propio.
- El enlace sale de `GET /api/about` (`RASTRO_SOURCE_URL`), solo si es `http(s)://`; subrayado, `target="_blank"` con
  `rel="noopener noreferrer"`. Si la API falla, queda la licencia sin enlace.
- El enlace mide al menos 44 px de alto (`inline-flex min-h-11 items-center`), el objetivo táctil del resto de la interfaz.
