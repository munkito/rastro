import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '@/lib/api'
import { cancelImport, getImport, previewSheet, startImport, uploadImport } from './api'
import { isTerminal } from './types'
import type { ImportJob, ImportPreview, MtgxMapping, TableMapping } from './types'

export type Stage = 'pick' | 'uploading' | 'mapping' | 'starting' | 'running' | 'finished'

export interface FlowState {
  stage: Stage
  job: ImportJob | null
  preview: ImportPreview | null
  /** Último error de una llamada (subida, vista previa o inicio): se enseña sin perder el paso. */
  error: unknown
}

const POLL_MS = 1000

/**
 * Flujo de una importación: elegir fichero → (mapeo) → progreso → resumen. Mientras está en marcha
 * consulta `GET /imports/{id}` cada segundo. `onFinished` se llama una sola vez, al `done`.
 */
export function useImportFlow(onFinished?: (job: ImportJob) => void) {
  const [state, setState] = useState<FlowState>({ stage: 'pick', job: null, preview: null, error: null })
  const finished = useRef(onFinished)
  finished.current = onFinished
  const jobId = state.job?.id
  const polling = state.stage === 'running'

  const enter = useCallback((job: ImportJob, preview: ImportPreview | null): FlowState => {
    if (job.status === 'awaiting_mapping') return { stage: 'mapping', job, preview, error: null }
    if (isTerminal(job.status)) return { stage: 'finished', job, preview: null, error: null }
    return { stage: 'running', job, preview: null, error: null }
  }, [])

  const upload = useCallback(
    async (file: File, graphId: string) => {
      setState({ stage: 'uploading', job: null, preview: null, error: null })
      try {
        const r = await uploadImport(graphId, file)
        setState(enter(r.import, r.preview))
      } catch (error) {
        setState({ stage: 'pick', job: null, preview: null, error })
      }
    },
    [enter],
  )

  const changeSheet = useCallback(
    async (sheet: string) => {
      if (!jobId) return
      try {
        const r = await previewSheet(jobId, sheet)
        setState((s) => ({ ...s, job: r.import, preview: r.preview, error: null }))
      } catch (error) {
        setState((s) => ({ ...s, error }))
      }
    },
    [jobId],
  )

  const start = useCallback(
    async (mapping: TableMapping | MtgxMapping) => {
      if (!jobId) return
      setState((s) => ({ ...s, stage: 'starting', error: null }))
      try {
        await startImport(jobId, mapping)
        setState((s) => ({ ...s, stage: 'running', job: s.job ? { ...s.job, status: 'queued', progress: 0 } : s.job, preview: null }))
      } catch (error) {
        setState((s) => ({ ...s, stage: 'mapping', error }))
      }
    },
    [jobId],
  )

  /** Cancela (en el mapeo o en marcha). Si falla, el estado real lo dirá el siguiente sondeo. */
  const cancel = useCallback(async () => {
    if (!jobId) return
    try {
      await cancelImport(jobId)
    } catch {
      /* ya terminó o no existe: se verá al sondear */
    }
    setState((s) => (s.stage === 'mapping' ? { stage: 'pick', job: null, preview: null, error: null } : s))
  }, [jobId])

  const reset = useCallback(() => setState({ stage: 'pick', job: null, preview: null, error: null }), [])

  useEffect(() => {
    if (!polling || !jobId) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      let job: ImportJob | null = null
      try {
        job = await getImport(jobId)
      } catch (e) {
        // un fallo de red se reintenta; que no exista o no se pueda ver, no
        if (e instanceof ApiError && (e.status === 404 || e.status === 403)) {
          if (live) setState((s) => ({ ...s, stage: 'pick', error: e }))
          return
        }
      }
      if (!live) return
      if (job && isTerminal(job.status)) {
        setState({ stage: 'finished', job, preview: null, error: null })
        if (job.status === 'done') finished.current?.(job)
        return
      }
      if (job) setState((s) => (s.stage === 'running' ? { ...s, job } : s))
      timer = setTimeout(() => void tick(), POLL_MS)
    }
    timer = setTimeout(() => void tick(), POLL_MS)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [polling, jobId])

  return { state, upload, changeSheet, start, cancel, reset }
}
