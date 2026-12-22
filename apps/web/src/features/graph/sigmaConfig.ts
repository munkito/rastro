import { layerImage, TextureManager } from '@sigma/node-image'
import { useViewStore } from '@/features/analysis/viewStore'
import { installUnboundedLabelGrid, LABEL_DENSITY, LABEL_GRID_CELL, zoomToSizeRatio } from './labelGrid'
import { CHAR_PX } from './paste/detect'
import Sigma from 'sigma'
import { extremityArrow, layerFill, sdfCircle, sdfSquare } from 'sigma/rendering'
import Graph from 'graphology'
import type { Attributes } from 'graphology-types'

/**
 * Configuración de sigma 4 según ADR 0003 (versiones fijas, sin funciones en `styles`, LOD
 * nativo y ningún `setStyles` ni `refresh` durante el zoom). Es la del spike `spikes/render-f1`,
 * con las etiquetas, el aro de selección y la opacidad por atributo.
 */
export type ThemeName = 'dark' | 'light'

/** Estado propio de F3a: marcado (camino, búsqueda, filtro), además de los de sigma. */
export type MarkState = { isMarked: boolean; isCollapsed: boolean }
export type GraphSigma = Sigma<Attributes, Attributes, Attributes, MarkState, MarkState>

const THEMES = {
  dark: { label: '#e6e9ee', halo: '#0a0c10', edge: 'rgba(161,169,182,0.45)', accent: '#4c8dff', mark: '#d29922' },
  light: { label: '#14181f', halo: '#ffffff', edge: 'rgba(75,85,99,0.45)', accent: '#1f6feb', mark: '#9a6700' },
} as const

/** Holgura de la placa (halo) de una etiqueta alrededor del texto, en px de pantalla (DESIGN_SYSTEM §6). */
export const LABEL_BG_PAD_PX = 4
/** Aro de selección o de marcado: lo que sobresale del nodo (`backdropPadding` sin halo de machine). */
export const RING_PX = 3
/**
 * Distancia del borde del nodo al texto. sigma pone la placa a `radio + margen − holgura`: con 8 − 4 empieza 1 px
 * fuera del aro de selección (con el margen de serie, 5, lo tapaba 2 px del lado de la etiqueta).
 */
export const LABEL_MARGIN_PX = 8

/** Solo atributos, constantes y `whenState` de nodo: nada de funciones (ADR 0003, consecuencia 1). */
export function stylesFor(theme: ThemeName) {
  const c = THEMES[theme]
  return {
    nodes: {
      size: { attribute: 'size' },
      color: { attribute: 'color' },
      image: { attribute: 'image', defaultValue: '' },
      shape: { attribute: 'shape', defaultValue: 'circle' },
      opacity: { attribute: 'opacity', defaultValue: 1 },
      label: { attribute: 'label' },
      labelColor: c.label,
      labelSize: 12,
      labelBackgroundColor: c.halo,
      // halo: placa opaca del color del lienzo, 4 px más grande que el texto. sigma la pinta después de todos los
      // enlaces (capas edges y topEdges antes que nodes), así que ningún enlace cruza ni roza el texto (DESIGN_SYSTEM §6)
      labelBackgroundPadding: LABEL_BG_PAD_PX,
      // oculto (ocultar, aislar, filtros de F3a): estado `isHidden`; dentro de una colección (F3b): `isCollapsed`
      visibility: { whenState: 'isHidden', then: 'hidden', else: { whenState: 'isCollapsed', then: 'hidden', else: 'visible' } },
      // lo resaltado (F3a) no fuerza la etiqueta: pasa primero por la rejilla, que no deja que tape otro nodo
      labelVisibility: { whenState: 'isHovered', then: 'visible', else: 'auto' },
      // seleccionado: aro de acento; marcado (camino, búsqueda, filtro): aro `--warn`; con bookmark: aro de su
      // color; si no, sin aro (atributo `ring`). El halo de un paso de machine (atributo `halo`, F5) es un borde de
      // 3 px por fuera de ese aro: con halo, el fondo crece a 6 px y el borde ocupa los 3 de fuera.
      backdropVisibility: {
        whenState: 'isHighlighted',
        then: 'visible',
        else: { whenState: 'isMarked', then: 'visible', else: { whenData: 'ring', then: 'visible', else: { whenData: 'halo', then: 'visible', else: 'hidden' } } },
      },
      backdropArea: 'node',
      backdropColor: {
        whenState: 'isHighlighted',
        then: c.accent,
        else: { whenState: 'isMarked', then: c.mark, else: { whenData: 'ring', then: { attribute: 'ring', defaultValue: c.accent }, else: 'rgba(0,0,0,0)' } },
      },
      backdropShadowBlur: 0,
      backdropPadding: { whenData: 'halo', then: 6, else: RING_PX },
      backdropBorderWidth: { whenData: 'halo', then: 3, else: 0 },
      backdropBorderColor: { attribute: 'halo', defaultValue: 'rgba(0,0,0,0)' },
    },
    edges: {
      // enlace seleccionado: acento; con color propio: ese color; si no, el neutro del tema
      visibility: { whenState: 'isHidden', then: 'hidden', else: { whenState: 'isCollapsed', then: 'hidden', else: 'visible' } },
      color: {
        whenState: 'isHighlighted',
        then: c.accent,
        else: { whenState: 'isMarked', then: c.mark, else: { attribute: 'color', defaultValue: c.edge } },
      },
      size: { whenState: 'isMarked', then: 3, else: { attribute: 'size', defaultValue: 1 } },
      head: { attribute: 'head', defaultValue: 'none' },
      tail: { attribute: 'tail', defaultValue: 'none' },
    },
  } as const
}

interface DragOptions {
  draggable: boolean
  draggedNodes: (node: string) => string[]
  setPosition: (node: string, p: { x: number; y: number }) => void
}

/**
 * Sigma sobre un grafo vacío: compila los shaders y prepara WebGL, que no dependen de los datos.
 * `images`: los iconos que usará el grafo. Si entran en el atlas antes de que llegue el grafo, sigma
 * no tiene que reprocesarlo entero cuando terminan de cargarse (≈ 0,5 s con 50.000 nodos).
 */
function buildSigma(container: HTMLElement, empty: Graph, theme: ThemeName, images: readonly string[]): GraphSigma {
  const tm = new TextureManager({ size: { mode: 'force', value: 64 }, correctCentering: false })
  for (const src of new Set(images)) if (src) void tm.registerImage(src)
  return new Sigma<Attributes, Attributes, Attributes, MarkState, MarkState>(empty, container, {
    primitives: {
      edges: { extremities: [extremityArrow({ lengthRatio: 7, widthRatio: 5 })] },
      nodes: {
        // cuadrado: nodo de colección (F3b-B5)
        shapes: [sdfCircle(), sdfSquare()],
        variables: { image: { type: 'string', default: '' } },
        layers: [layerFill(), layerImage({ drawingMode: 'image', padding: 0.18, textureManager: tm })],
        label: { font: { family: 'Inter Variable, Inter, sans-serif', size: 12 }, margin: LABEL_MARGIN_PX },
      },
    },
    styles: stylesFor(theme),
    // marcado de F3a (camino más corto, búsqueda, filtro): solo vista, como la selección
    customNodeState: { isMarked: false, isCollapsed: false },
    customEdgeState: { isMarked: false, isCollapsed: false },
    settings: {
      // 1 unidad del grafo = 1 px a zoom 1: el mapa no depende del contenido y los nodos nuevos no reencuadran.
      autoRescale: false,
      renderLabels: true,
      // etiquetas: celdas grandes y poca densidad para que no se solapen (F1, revisión de frontend)
      labelDensity: LABEL_DENSITY,
      labelGridCellSize: LABEL_GRID_CELL,
      // ver `labelThreshold`: 0 en grafos pequeños, 6 (punto sin etiqueta) en los grandes
      labelRenderedSizeThreshold: 6,
      enableEdgeEvents: false,
      minNodeSize: 1.2,
      minCameraRatio: 0.02,
      maxCameraRatio: 20,
      zoomToSizeRatioFunction: zoomToSizeRatio,
      itemSizesReference: 'screen',
      enableNodeDrag: false,
    },
  } as ConstructorParameters<typeof Sigma<Attributes, Attributes, Attributes, MarkState, MarkState>>[2])
}

/** Instancia creada mientras se descarga el estado (`prewarmSigma`), a la espera de su lienzo. */
let warm: { sigma: GraphSigma; box: HTMLDivElement; theme: ThemeName } | null = null

/**
 * Crear sigma cuesta ≈ 1,5 s aunque el grafo esté vacío (shaders, texturas, atlas de etiquetas). Se
 * adelanta mientras llega `GET /state`, en un contenedor fuera de la pantalla que `createSigma`
 * mueve después a su sitio (el contexto WebGL sobrevive al cambio de padre). Sin WebGL no hace nada.
 */
export function prewarmSigma(theme: ThemeName, images: readonly string[]): void {
  if (warm) return
  const box = document.createElement('div')
  box.style.cssText = 'position:fixed;left:-10000px;top:0;width:800px;height:600px;visibility:hidden'
  document.body.appendChild(box)
  try {
    warm = { sigma: buildSigma(box, newEmptyGraph(), theme, images), box, theme }
  } catch {
    box.remove()
  }
}

/** Descarta la instancia adelantada si nadie la usó (p. ej. se salió antes de terminar la carga). */
export function releasePrewarmedSigma(): void {
  warm?.sigma.kill()
  warm?.box.remove()
  warm = null
}

const newEmptyGraph = () => new Graph({ type: 'directed', multi: true })

export function createSigma(container: HTMLElement, graph: Graph, theme: ThemeName, opts: DragOptions): GraphSigma {
  let sigma: GraphSigma
  if (warm) {
    const w = warm
    warm = null
    // propiedades sueltas: `cssText` borraría el cursor que sigma pone en su contenedor
    Object.assign(w.box.style, { position: 'absolute', inset: '0', left: '0', top: '0', width: '', height: '', visibility: '' })
    container.appendChild(w.box)
    sigma = w.sigma
    sigma.once('kill', () => w.box.remove())
    sigma.resize(true)
    if (w.theme !== theme) sigma.setStyles(stylesFor(theme))
  } else {
    // Sobre un grafo vacío y el de verdad después de poner la rejilla de etiquetas: así los 150.000
    // elementos se procesan una sola vez (antes, el constructor y el `refresh` de la rejilla nueva).
    sigma = buildSigma(container, graph.emptyCopy(), theme, [])
  }
  try {
    attach(sigma, graph, opts)
  } catch (err) {
    sigma.kill() // sin esto el contexto WebGL queda vivo
    throw err
  }
  return sigma
}

/** Los resaltados del análisis como conjunto, recalculado solo cuando cambia el resaltado. */
const markedCache = new WeakMap<object, ReadonlySet<string>>()
function markedSet(): ReadonlySet<string> | null {
  const m = useViewStore.getState().marked
  if (!m) return null
  let set = markedCache.get(m)
  if (!set) markedCache.set(m, (set = new Set(m.nodes)))
  return set
}

/** Hasta cuántos nodos las etiquetas no dependen del tamaño del icono. */
export const LABEL_ALWAYS_MAX_NODES = 2000

function attach(sigma: GraphSigma, graph: Graph, opts: DragOptions): void {
  sigma.setSettings({
    enableNodeDrag: opts.draggable,
    getDraggedNodes: opts.draggedNodes,
    setNodeDragPosition: opts.setPosition,
    getNodeDragPosition: (n: string) => ({ x: graph.getNodeAttribute(n, 'x') as number, y: graph.getNodeAttribute(n, 'y') as number }),
  } as Parameters<Sigma['setSettings']>[0])
  // En grafos pequeños la rejilla de etiquetas ya decide qué cabe: sin umbral, al encuadrar uno ancho (icono
  // < 6 px) siguen las etiquetas. En los grandes, lejos, un punto sin etiqueta (DESIGN_SYSTEM, «Lejos»).
  let threshold = -1
  const labelThreshold = () => {
    const next = graph.order <= LABEL_ALWAYS_MAX_NODES ? 0 : 6
    // solo al cruzar el tope: una importación de 50.000 no reconfigura sigma 50.000 veces
    if (next !== threshold) sigma.setSetting('labelRenderedSizeThreshold', (threshold = next))
  }
  labelThreshold()
  for (const ev of ['nodeAdded', 'nodeDropped', 'cleared'] as const) graph.on(ev, labelThreshold)
  // ancho aproximado de la etiqueta en pantalla, para no pintar dos etiquetas que se pisan
  installUnboundedLabelGrid(sigma, (key) => String(graph.getNodeAttribute(key, 'label') ?? '').length * CHAR_PX + LABEL_MARGIN_PX + 1, markedSet)
  sigma.setGraph(graph)
  // sigma 4.1.2 no pasa el grafo nuevo de `setGraph` a su gestor de arrastre
  const drag = (sigma as unknown as { internals?: { dragManager?: { graph?: unknown } } }).internals?.dragManager
  if (drag && 'graph' in drag) drag.graph = graph
  else console.warn('sigma: no se encuentra el gestor de arrastre; arrastrar puede usar un grafo viejo')
}
