import { useTheme } from '@/app/theme'
import type { TFunction } from 'i18next'
import { api } from '@/lib/api'
import type { EntityType } from '@/lib/catalog.generated'
import { getActiveSigma } from '../graph/activeSigma'
import { useGraphStore } from '../graph/store'
import { saveBlob } from '../importexport/api'
import { useImportExport } from '../importexport/store'
import { useViewletStore } from '../viewlets/store'
import { collectFromSigma } from './collect'
import { typeLegend, viewletLegend } from './legend'
import { sceneToPng } from './png'
import { frame, LABEL_MAX_NODES, type ImageScope, type ImageTheme } from './scene'
import { sceneToSvg } from './svg'

/** Un SVG con más entidades no lo abre bien ningún visor: se ofrece PNG (F4b-02). */
export const SVG_MAX_NODES = 5000
export type ImageFormat = 'png' | 'svg'

export interface ImageOptions {
  format: ImageFormat
  scope: ImageScope
  legend: boolean
  theme: ImageTheme
}

type T = TFunction

/** Entidades que saldrían en la imagen (lo visible), para avisar antes de un SVG demasiado grande. */
export function visibleCount(): number {
  const sigma = getActiveSigma()
  if (!sigma) return 0
  let n = 0
  sigma.getGraph().forEachNode((id) => {
    if (sigma.getNodeDisplayData(id)?.visibility !== 'hidden') n++
  })
  return n
}

const stamp = () => new Date().toISOString().slice(0, 10).replace(/-/g, '')

/**
 * Dibuja la imagen y la descarga. Antes se anuncia a la API (`graph.export_image`); si el anuncio falla,
 * no hay descarga (F4b-03: sin rastro no hay imagen).
 */
export async function runImageExport(graphId: string, o: ImageOptions, ctx: { types: EntityType[]; lang: string; t: T }): Promise<void> {
  const set = useImportExport.getState().set
  set({ exporting: true, exportError: null, exportDone: null })
  try {
    const sigma = getActiveSigma()
    if (!sigma) throw new Error('no_canvas')
    const model = useGraphStore.getState().engine?.model
    const got = collectFromSigma(sigma, o.scope, (id) => model?.entities.get(id)?.type_id)
    const legend = o.legend
      ? (// la rampa del «Ver por» es la del tema de la aplicación, que es con la que están pintados los nodos
        viewletLegend(useViewletStore.getState().active ? useViewletStore.getState().legend : null, useTheme.getState().theme, ctx.lang, ctx.t) ??
        typeLegend(got.typeIds, ctx.types, ctx.lang, ctx.t, got.iconOf))
      : []
    const scene = frame(
      { ...got.raw, legend },
      { scope: o.scope, viewport: got.viewport, scale: o.format === 'png' ? 2 : 1, theme: o.theme, labels: got.raw.nodes.length <= LABEL_MAX_NODES },
    )
    if (o.format === 'svg' && scene.nodes.length > SVG_MAX_NODES) throw new Error('svg_too_big')
    await api(`/graphs/${graphId}/image-exports`, {
      method: 'POST',
      body: { format: o.format, scope: o.scope, entities: scene.nodes.length, legend: o.legend },
    })
    const blob = o.format === 'png' ? await sceneToPng(scene) : new Blob([sceneToSvg(scene)], { type: 'image/svg+xml' })
    const name = `rastro-grafo-${stamp()}.${o.format}`
    saveBlob(blob, name)
    set({ exporting: false, exportDone: name })
  } catch (exportError) {
    set({ exporting: false, exportError })
  }
}
