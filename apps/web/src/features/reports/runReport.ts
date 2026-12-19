import type { TFunction } from 'i18next'
import { api, apiRaw } from '@/lib/api'
import type { EntityType } from '@/lib/catalog.generated'
import { getActiveSigma } from '../graph/activeSigma'
import { useGraphStore } from '../graph/store'
import { filenameOf, saveBlob } from '../importexport/api'
import { useImportExport } from '../importexport/store'
import { collectFromSigma } from '../imageexport/collect'
import { typeLegend } from '../imageexport/legend'
import { sceneToPng } from '../imageexport/png'
import { frame, LABEL_MAX_NODES, type FrameOptions, type RawScene, type Scene } from '../imageexport/scene'

export type ReportFormat = 'core.pdf' | 'core.docx'
export type Classification = 'none' | 'internal' | 'confidential'

export interface ReportOptions {
  format: ReportFormat
  scope: 'graph' | 'selection'
  lang: 'es' | 'en'
  classification: Classification
  image: boolean
}

export interface ReportJob {
  id: string
  status: 'queued' | 'running' | 'done' | 'error'
  progress: number
  error: string | null
}

/** Cada cuánto se pregunta por el informe; el de 2.000 entidades tarda ~30 s. */
export const POLL_MS = 1000
const MAX_WAIT_MS = 6 * 60_000

/** El worker no pudo generarlo: `message` es su motivo, ya en texto para el usuario. */
export class ReportFailed extends Error {}

/** Lo máximo que acepta el servidor de la imagen del informe (píxeles totales, no solo por lado). */
export const REPORT_MAX_PIXELS = 16_000_000

/** Encuadra la escena y, si pasa de 16 Mpx, la vuelve a encuadrar a una escala que quepa. */
export function frameWithinPixels(raw: RawScene, opts: FrameOptions): Scene {
  const scene = frame(raw, opts)
  const px = scene.width * scene.height
  if (px <= REPORT_MAX_PIXELS) return scene
  // el área crece con el cuadrado de la escala; el margen cubre el redondeo de cada lado
  return frame(raw, { ...opts, scale: opts.scale * Math.sqrt(REPORT_MAX_PIXELS / px) * 0.99 })
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

async function pngBase64(ids: ReadonlySet<string> | undefined, types: EntityType[], lang: string, t: TFunction): Promise<string | undefined> {
  const sigma = getActiveSigma()
  if (!sigma) return undefined
  const model = useGraphStore.getState().engine?.model
  const got = collectFromSigma(sigma, 'graph', (id) => model?.entities.get(id)?.type_id, ids)
  const scene = frameWithinPixels(
    { ...got.raw, legend: typeLegend(got.typeIds, types, lang, t, got.iconOf) },
    { scope: 'graph', viewport: got.viewport, scale: 1, theme: 'light', labels: got.raw.nodes.length <= LABEL_MAX_NODES },
  )
  const bytes = new Uint8Array(await (await sceneToPng(scene)).arrayBuffer())
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(bin)
}

/** Pide el informe, espera al worker y lo descarga (una vez). El aviso de la exportación cuenta cómo va. */
export async function runReport(graphId: string, o: ReportOptions, ctx: { selection: string[]; types: EntityType[]; t: TFunction }): Promise<void> {
  const set = useImportExport.getState().set
  set({ exporting: true, exportError: null, exportDone: null, exportLabel: ctx.t('report.preparing') })
  try {
    const ids = o.scope === 'selection' ? ctx.selection : undefined
    const image_png = o.image ? await pngBase64(ids ? new Set(ids) : undefined, ctx.types, o.lang, ctx.t) : undefined
    let job = await api<ReportJob>(`/graphs/${graphId}/reports`, {
      method: 'POST',
      body: { format: o.format, scope: o.scope, lang: o.lang, classification: o.classification, ...(ids ? { entity_ids: ids } : {}), ...(image_png ? { image_png } : {}) },
    })
    const start = Date.now()
    while (job.status === 'queued' || job.status === 'running') {
      if (Date.now() - start > MAX_WAIT_MS) throw new Error('report_timeout')
      await sleep(POLL_MS)
      job = await api<ReportJob>(`/reports/${job.id}`)
    }
    if (job.status === 'error') throw new ReportFailed(job.error ?? '')
    const res = await apiRaw(`/reports/${job.id}/file`)
    const name = filenameOf(res, `informe${o.format === 'core.pdf' ? '.pdf' : '.docx'}`)
    saveBlob(await res.blob(), name)
    set({ exporting: false, exportDone: name, exportLabel: null })
  } catch (exportError) {
    set({ exporting: false, exportError, exportLabel: null })
  }
}
