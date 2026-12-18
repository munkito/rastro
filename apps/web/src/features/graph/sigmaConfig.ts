import { layerImage, TextureManager } from '@sigma/node-image'
import { installUnboundedLabelGrid, LABEL_DENSITY, LABEL_GRID_CELL } from './labelGrid'
import { CHAR_PX } from './paste/detect'
import Sigma from 'sigma'
import { extremityArrow, layerFill, sdfCircle } from 'sigma/rendering'
import type Graph from 'graphology'

/**
 * Configuración de sigma 4 según ADR 0003 (versiones fijas, sin funciones en `styles`, LOD
 * nativo y ningún `setStyles` ni `refresh` durante el zoom). Es la del spike `spikes/render-f1`,
 * con las etiquetas, el aro de selección y la opacidad por atributo.
 */
export type ThemeName = 'dark' | 'light'

const THEMES = {
  dark: { label: '#e6e9ee', halo: '#0a0c10', edge: 'rgba(161,169,182,0.45)', accent: '#4c8dff' },
  light: { label: '#14181f', halo: '#ffffff', edge: 'rgba(75,85,99,0.45)', accent: '#1f6feb' },
} as const

/** Solo atributos, constantes y `whenState` de nodo: nada de funciones (ADR 0003, consecuencia 1). */
export function stylesFor(theme: ThemeName) {
  const c = THEMES[theme]
  return {
    nodes: {
      size: { attribute: 'size' },
      color: { attribute: 'color' },
      image: { attribute: 'image', defaultValue: '' },
      opacity: { attribute: 'opacity', defaultValue: 1 },
      label: { attribute: 'label' },
      labelColor: c.label,
      labelSize: 12,
      labelBackgroundColor: c.halo,
      labelBackgroundPadding: 1,
      labelVisibility: { whenState: 'isHovered', then: 'visible', else: 'auto' },
      // seleccionado: aro de acento; con bookmark: aro de su color; si no, sin aro (atributo `ring`)
      backdropVisibility: { whenState: 'isHighlighted', then: 'visible', else: { whenData: 'ring', then: 'visible', else: 'hidden' } },
      backdropArea: 'node',
      backdropColor: { whenState: 'isHighlighted', then: c.accent, else: { attribute: 'ring', defaultValue: c.accent } },
      backdropShadowBlur: 0,
      backdropPadding: 3,
    },
    edges: {
      // enlace seleccionado: acento; con color propio: ese color; si no, el neutro del tema
      color: { whenState: 'isHighlighted', then: c.accent, else: { attribute: 'color', defaultValue: c.edge } },
      size: { attribute: 'size', defaultValue: 1 },
      head: { attribute: 'head', defaultValue: 'none' },
      tail: { attribute: 'tail', defaultValue: 'none' },
    },
  } as const
}

export function createSigma(
  container: HTMLElement,
  graph: Graph,
  theme: ThemeName,
  opts: {
    draggable: boolean
    draggedNodes: (node: string) => string[]
    setPosition: (node: string, p: { x: number; y: number }) => void
  },
): Sigma {
  const tm = new TextureManager({ size: { mode: 'force', value: 64 }, correctCentering: false })
  const sigma = new Sigma(graph, container, {
    primitives: {
      edges: { extremities: [extremityArrow({ lengthRatio: 7, widthRatio: 5 })] },
      nodes: {
        shapes: [sdfCircle()],
        variables: { image: { type: 'string', default: '' } },
        layers: [layerFill(), layerImage({ drawingMode: 'image', padding: 0.18, textureManager: tm })],
        label: { font: { family: 'Inter Variable, Inter, sans-serif', size: 12 } },
      },
    },
    styles: stylesFor(theme),
    settings: {
      // 1 unidad del grafo = 1 px a zoom 1: el mapa no depende del contenido y los nodos nuevos no reencuadran.
      autoRescale: false,
      renderLabels: true,
      // etiquetas: celdas grandes y poca densidad para que no se solapen (F1, revisión de frontend)
      labelDensity: LABEL_DENSITY,
      labelGridCellSize: LABEL_GRID_CELL,
      labelRenderedSizeThreshold: 6,
      enableEdgeEvents: false,
      minNodeSize: 1.2,
      minCameraRatio: 0.02,
      maxCameraRatio: 20,
      zoomToSizeRatioFunction: (r: number) => Math.sqrt(r),
      itemSizesReference: 'screen',
      enableNodeDrag: opts.draggable,
      getDraggedNodes: opts.draggedNodes,
      setNodeDragPosition: opts.setPosition,
      getNodeDragPosition: (n: string) => ({ x: graph.getNodeAttribute(n, 'x') as number, y: graph.getNodeAttribute(n, 'y') as number }),
    },
  } as ConstructorParameters<typeof Sigma>[2])
  // ancho aproximado de la etiqueta en pantalla, para no pintar dos etiquetas que se pisan
  installUnboundedLabelGrid(sigma, (key) => String(graph.getNodeAttribute(key, 'label') ?? '').length * CHAR_PX + 6)
  sigma.refresh()
  return sigma
}
