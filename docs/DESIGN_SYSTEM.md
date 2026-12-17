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
| `--warn` | `#9a6700` | `#d29922` | Cuota cerca del límite, caché, disclaimer |
| `--err` | `#cf222e` | `#f85149` | Error, bloqueo SSRF, permiso denegado |
| `--info` | `#0969da` | `#58a6ff` | Mensajes de transforms |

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
| Botón | Primario (`--accent`), secundario (borde `--line-strong`), fantasma y peligro (`--err`). Alto de 32 px en paneles y 40 px en diálogos; área táctil mínima de 44 px en pantallas táctiles |
| Input, select, textarea | Alto de 32 px, borde `--line-strong` y foco `--accent`; el error muestra borde `--err` y el mensaje debajo |
| Panel acoplable | Cabecera de 36 px con título, acciones e icono de cerrar; redimensionable; recuerda tamaño y posición |
| Menú contextual de transforms | Agrupado por set; buscador arriba; transforms heredados marcados con una etiqueta discreta; icono de candado si piden clave y de escudo si `personal_data`; selector de límite en el pie |
| Tabla virtualizada | Filas de 28 px; cabecera fija; valores técnicos en mono; ordenar y filtrar por columna |
| Chip de bookmark y de estado | Punto de color + texto |
| Toast | Abajo a la derecha, como mucho 3 visibles; los errores no se cierran solos |
| Diálogo | Para confirmaciones destructivas, que siempre nombran lo que se va a borrar |
| Tarjeta de procedencia | Transform y versión, fuente con enlace, fecha, usuario, SHA-256 abreviado con botón de copiar |

## 8. Lienzo del grafo (LOD)

| Zoom | Se dibuja |
|---|---|
| Lejos | Punto del color de categoría, sin etiqueta |
| Medio | Icono sobre disco y anillo de bookmark |
| Cerca | Icono, etiqueta (con detección de colisiones) y overlays |

Etiquetas: Inter de 12 px con halo del color de `--canvas` para que se lean sobre los enlaces. Selección: anillo de 3 px `--accent`.

## 9. Disposición

Barra superior de 44 px (casos, pestañas de grafos, búsqueda y usuario). Paleta a la izquierda de 240 px, plegable. Lienzo central. Paneles a la derecha de 360 px por defecto. Línea de tiempo inferior opcional. En pantallas de menos de 1024 px, los paneles laterales pasan a ser hojas superpuestas, y en ningún ancho hay desplazamiento horizontal de la página.

## 10. Accesibilidad

- Contraste WCAG AA en ambos temas: 4.5:1 para el texto y 3:1 para los componentes y el foco. Se verifica con una prueba automática sobre los tokens.
- Todo se puede hacer con teclado: paneles, menús, tabla y lienzo (flechas para moverse entre vecinos, Intro para abrir el detalle y menú contextual con `Shift+F10`).
- `?` muestra la ayuda de atajos.
- Las regiones de los paneles llevan `aria-label`, y la salida de transforms es una región `aria-live="polite"`.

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
- **Etiquetas.** Inter 12 px, con halo del color de `--canvas`; siempre visibles al pasar el ratón y, si no, según el LOD nativo.
- **Valores técnicos** (valor de la entidad en el editor, el detalle y la paleta): JetBrains Mono.
- **Gestos.** Arrastrar un tipo de la paleta (o Intro / doble clic sobre él) crea la entidad. Doble clic en un nodo, o Intro / F2: editar el valor (Intro guarda, Escape cancela, perder el foco guarda). Supr: borrar la selección. Clic: seleccionar; Ctrl o Cmd + clic: alternar. Mayús + arrastrar en el fondo: rectángulo. Alt + arrastrar: lazo. Mayús + arrastrar de un nodo a otro: enlazar; alternativa por botón: seleccionar dos entidades y pulsar «Enlazar». Ctrl+Z deshace; Ctrl+Y o Ctrl+Mayús+Z rehace.
- **Rectángulo, lazo y enlace** se dibujan con `--accent` (relleno al 12 %; lazo y enlace con trazo discontinuo) en una capa SVG sin eventos de puntero. La selección se calcula al soltar.
- **Barra del grafo.** Deshacer, rehacer, zoom (acercar, alejar, ver todo), enlazar, fijar y borrar; a la derecha, el estado de guardado («Guardado», «Guardando…» o «Sin conexión», este en `--warn`). Botones de 32 px (44 px en táctil).
- **Disposición.** Paleta de 240 px y detalle de 360 px. Por debajo de 1024 px ambos son hojas superpuestas que se abren con los botones de la cabecera.


## 13. Paneles del grafo (B4 de F1)

- **Detalle** (360 px, región «Detalle»). Una entidad: tipo (chip con el color de su categoría), valor en mono, botón de fijar, propiedades del tipo, bookmark y peso, overlays, nota y procedencia, cada bloque con su `h3`. Un enlace: extremos, etiqueta, dirección, estilo, grosor (1 a 10), color y procedencia. Varios elementos: resumen «N entidades, M enlaces» y acciones comunes (bookmark, peso, fijar, borrar). Los campos guardan al salir o con Intro, Escape los deja como estaban, y un valor que no pasa la validación del catálogo se explica debajo del campo (icono + texto en `--err`) sin enviarse. Con rol de lector, todo deshabilitado.
- **Bookmark.** Grupo de radio de 7 opciones (ninguno + los 6 colores de §2.4), botones redondos de 32 px (44 px en táctil) con flechas del teclado. El color nunca va solo: cada opción tiene nombre accesible y la lista lo escribe.
- **Nota.** Markdown renderizado sin HTML crudo (sin `rehype-raw`): el HTML sale como texto, las imágenes se quitan y los enlaces solo admiten http, https y mailto, con `rel="noopener noreferrer nofollow"`.
- **Procedencia.** Tarjeta de §7 (transform y versión en mono, fuente con enlace, fecha, usuario, SHA-256 abreviado con botón de copiar). Sin aportaciones: texto explicativo.
- **Lienzo.** Aro de bookmark: backdrop de sigma con el color del bookmark (atributo `ring`); la selección lo sustituye por el aro `--accent`. Enlace seleccionado: `--accent` (estado `isHighlighted`). Flechas de dirección: extremidad `arrow` según `head` y `tail`. Enlace con color propio: ese color. Todo por atributos y estados, sin funciones en `styles` (ADR 0003). **No se dibujan en el lienzo** los overlays ni el estilo discontinuo o punteado de los enlaces (se ven y editan en el panel; el LOD de F3 los pinta). Un clic a menos de 6 px de un enlace lo selecciona (Ctrl o Cmd suma).
- **Pin.** Una entidad fijada no se arrastra: se queda quieta y sale un aviso informativo («La entidad está fijada…», se cierra a los 6 s). El nodo lleva `pinned` en graphology para que los layouts la respeten.
- **Lista** (panel inferior de 288 px, región «Lista de entidades»). Tabla virtualizada con `role="grid"`: filas de 28 px, columnas tipo, valor (mono), bookmark (punto + texto), peso, creado y autor; cabecera fija con botón de orden por columna (`aria-sort`) y una fila de filtros. Conmutador «Solo la selección». Teclado: flechas, Inicio, Fin, AvPág y RePág mueven la fila activa (`aria-activedescendant`); Intro o espacio la selecciona y centra el lienzo.
- **Pegar entidades.** Diálogo con textarea en mono y vista previa (recuento y desglose por tipo). El aviso final es un toast informativo.
- **Atajos.** Un solo registro (`shortcuts.ts`); `?` abre el diálogo de ayuda generado desde él, con las teclas en `kbd`. Intro, F2 y Escape solo actúan con el foco en el lienzo; ningún atajo actúa al escribir en un campo ni dentro de un diálogo.
- **Componentes nuevos.** `CommitField`, `SelectField`, `Section`, `BookmarkPicker`, `WeightField`, `OverlaysEditor`, `Provenance`, `Markdown`, `EntityList`, `PasteDialog` y `ShortcutHelp`, todos con los tokens existentes: no hay tokens nuevos.
