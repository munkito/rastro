/**
 * Ejecución de machine del grafo abierto (F5-10, F5-11, F5-15): lanzar, seguirla por WebSocket, pausar, reanudar,
 * cancelar, responder preguntas y deshacer el borrado de `delete_unselected`. Un `ops_hint` trae las operaciones
 * nuevas con `refresh()` como mucho una vez por segundo.
 */
import { create } from 'zustand'
import { useGraphStore } from '@/features/graph/store'
import { invertEffects } from '@/features/graph/sync/invert'
import type { OpBody } from '@/features/graph/sync/types'
import { fetchOpsRange } from '@/features/importexport/api'
import { splitInverse } from '@/features/importexport/undoEntry'
import { answerPrompt, controlRun, getMachineRun, isFinalRun, launchMachine, listGraphRuns, machineSocketUrl } from './api'
import type { LaunchBody, MachineRun, MachineRunEvent } from './api'
import { applyMachineEvent, fromMachineRun } from './runState'
import type { MachineRunView } from './runState'
import { placeStepResults } from './placeStep'
import { throttle } from './timing'

export const REFRESH_MS = 1000

export interface UndoEntry {
  inverse: OpBody[]
  count: number
  /** Profundidad de la pila de deshacer justo después de apilarla: si sigue igual, «Deshacer» la saca de ahí. */
  depth: number
  used: boolean
}

export type BottomTab = 'output' | 'machine'

interface State {
  graphId: string | null
  me: string | null
  view: MachineRunView | null
  /** Cuándo terminó (ms), para los colores por paso. */
  finishedAt: number | null
  panelOpen: boolean
  tab: BottomTab
  /** Diálogo de lanzar: machine y entidades. */
  launching: { ref: string; ids: string[] } | null
  promptOpen: boolean
  /** La pregunta que estaba abierta la respondió otra persona (o caducó). */
  answeredElsewhere: boolean
  /** Un paso añadió entidades pero el usuario había movido la vista: se ofrece «Ajustar a la vista». */
  fitOffered: boolean
  undo: Record<number, UndoEntry>
  bind(graphId: string | null, me?: string | null): void
  openLaunch(ref: string, ids: string[]): void
  closeLaunch(): void
  setPanel(open: boolean): void
  setTab(tab: BottomTab): void
  setPromptOpen(open: boolean): void
  /** «Ajustar a la vista»: encuadra el grafo y retira la oferta. */
  fitView(): void
  /** Lanza la machine (lanza `ApiError` si la API la rechaza). */
  launch(body: Omit<LaunchBody, 'entity_ids'> & { entity_ids: string[] }): Promise<MachineRun | null>
  /** Muestra una ejecución ya existente (la activa que impidió lanzar otra). */
  attach(run: MachineRun): Promise<void>
  control(action: 'pause' | 'resume' | 'cancel'): Promise<void>
  answer(answer: 'continue' | 'stop'): Promise<void>
  undoDelete(seq: number): Promise<void>
  event(runId: string, ev: MachineRunEvent): void
}

/** Fábrica de WebSocket y refresco del grafo (las pruebas los sustituyen). */
export const machineDeps: { socket: (url: string) => WebSocket; refresh: () => Promise<void>; place: (ids: string[]) => Promise<void> } = {
  socket: (url) => new WebSocket(url),
  refresh: () => useGraphStore.getState().refreshFromServer(),
  place: placeStepResults,
}

/** Los pasos se colocan de uno en uno, en el orden en que acabaron. */
let placing: Promise<void> = Promise.resolve()

let ws: WebSocket | null = null
/** La pregunta que estamos respondiendo nosotros (su cierre por el WebSocket no es «respondió otra persona»). */
let answering: string | null = null
let refresher = throttle(() => void machineDeps.refresh(), REFRESH_MS)

function closeSocket() {
  refresher.cancel()
  const s = ws
  ws = null
  s?.close()
}

/** Inversa de un `delete_unselected` (sus operaciones `from..to`), lista para apilar en deshacer. */
export async function deleteInverse(graphId: string, from: number, to: number): Promise<OpBody[]> {
  const ops = await fetchOpsRange(graphId, from, to)
  return splitInverse(invertEffects(ops.flatMap((o) => o.effects)))
}

const restored = (inverse: OpBody[]) =>
  inverse.reduce((n, op) => n + (op.type === 'restore' ? op.payload.entities.length : 0), 0)

export const useMachineRuns = create<State>((set, get) => {
  const connect = (runId: string) => {
    closeSocket()
    refresher = throttle(() => void machineDeps.refresh(), REFRESH_MS)
    const s = machineDeps.socket(machineSocketUrl(runId))
    ws = s
    s.onmessage = (m) => {
      let ev: unknown
      try {
        ev = JSON.parse(String(m.data))
      } catch {
        return
      }
      if (typeof ev !== 'object' || ev === null || Array.isArray(ev) || typeof (ev as { type?: unknown }).type !== 'string') return
      get().event(runId, ev as MachineRunEvent)
    }
    s.onclose = () => {
      if (ws !== s) return
      ws = null
      const v = get().view
      if (v && v.run.id === runId && !isFinalRun(v.run.status)) set({ view: { ...v, stale: true } })
    }
  }

  const show = (run: MachineRun, open: boolean) => {
    const view = fromMachineRun(run)
    useGraphStore.setState({ viewMoved: false })
    const final = isFinalRun(run.status)
    set({
      view,
      finishedAt: final ? Date.parse(run.finished_at ?? '') || Date.now() : null,
      undo: {},
      answeredElsewhere: false,
      fitOffered: false,
      promptOpen: !final && run.status === 'waiting_user' && run.prompt !== null && run.created_by?.id === get().me,
      ...(open ? { panelOpen: true, tab: 'machine' as const } : {}),
    })
    if (!final) connect(run.id)
  }

  /** Tras un `delete_unselected`: trae lo borrado y apila una entrada en deshacer que lo devuelve entero. */
  const prepareUndo = async (graphId: string, seq: number, from: number, to: number) => {
    try {
      await machineDeps.refresh()
      const inverse = await deleteInverse(graphId, from, to)
      const engine = useGraphStore.getState().engine
      if (get().graphId !== graphId || !inverse.length || !engine) return
      engine.pushExternalUndo(inverse)
      set({ undo: { ...get().undo, [seq]: { inverse, count: restored(inverse), depth: engine.undoDepth, used: false } } })
    } catch {
      /* sin la inversa no hay botón: el borrado se sigue viendo en el grafo */
    }
  }

  return {
    graphId: null,
    me: null,
    view: null,
    finishedAt: null,
    panelOpen: false,
    tab: 'output',
    launching: null,
    promptOpen: false,
    answeredElsewhere: false,
    fitOffered: false,
    undo: {},

    bind(graphId, me = null) {
      if (graphId === get().graphId && me === get().me) return
      const same = graphId === get().graphId
      set({ me })
      if (same) return
      closeSocket()
      set({ graphId, view: null, finishedAt: null, panelOpen: false, tab: 'output', launching: null, promptOpen: false, answeredElsewhere: false, fitOffered: false, undo: {} })
      if (!graphId) return
      // una ejecución en marcha de antes (otra pestaña, recarga): se retoma
      void (async () => {
        try {
          const [last] = await listGraphRuns(graphId, 1)
          if (!last || isFinalRun(last.status) || get().graphId !== graphId || get().view) return
          const run = await getMachineRun(last.id)
          if (get().graphId === graphId && !get().view) show(run, true)
        } catch {
          /* sin lista no hay nada que retomar */
        }
      })()
    },
    openLaunch: (ref, ids) => set({ launching: { ref, ids } }),
    closeLaunch: () => set({ launching: null }),
    setPanel: (panelOpen) => set({ panelOpen }),
    setTab: (tab) => set({ tab, panelOpen: true }),
    setPromptOpen: (promptOpen) => set({ promptOpen }),
    fitView() {
      useGraphStore.setState((g) => ({ fitRequest: g.fitRequest + 1, viewMoved: false }))
      set({ fitOffered: false })
    },

    async launch(body) {
      const graphId = get().graphId
      if (!graphId) return null
      const run = await launchMachine(graphId, body)
      if (get().graphId !== graphId || run.graph_id !== graphId) return null
      show(run, true)
      set({ launching: null })
      return run
    },

    async attach(run) {
      if (run.graph_id !== get().graphId) return
      show(run, true)
      set({ launching: null })
    },

    async control(action) {
      const v = get().view
      if (!v) return
      const run = await controlRun(v.run.id, action)
      const cur = get().view
      if (!cur || cur.run.id !== v.run.id || isFinalRun(cur.run.status)) return
      // la respuesta trae el estado nuevo; el WebSocket lo confirmará
      if (run && typeof run === 'object' && typeof run.status === 'string') {
        set({ view: applyMachineEvent(cur, { type: 'snapshot', run: { ...run, steps: run.steps ?? cur.run.steps } }) })
      }
      if (action === 'cancel') set({ promptOpen: false })
    },

    async answer(answer) {
      const v = get().view
      const prompt = v?.run.prompt
      if (!v || !prompt) return
      answering = prompt.prompt_id
      try {
        await answerPrompt(v.run.id, prompt.prompt_id, answer)
      } finally {
        answering = null
      }
      const cur = get().view
      set({ promptOpen: false, ...(cur && cur.run.prompt?.prompt_id === prompt.prompt_id ? { view: { ...cur, run: { ...cur.run, prompt: null, status: answer === 'stop' ? cur.run.status : 'running' } } } : {}) })
    },

    async undoDelete(seq) {
      const entry = get().undo[seq]
      const engine = useGraphStore.getState().engine
      if (!entry || entry.used || !engine) return
      set({ undo: { ...get().undo, [seq]: { ...entry, used: true } } })
      // si nadie apiló nada encima, es la última entrada de deshacer: se deshace por ahí (y queda en rehacer)
      if (engine.undoDepth === entry.depth) await engine.undo()
      else engine.submit(entry.inverse)
    },

    event(runId, ev) {
      const v = get().view
      if (!v || v.run.id !== runId) return
      if (ev.type === 'ops_hint') {
        refresher()
        return
      }
      const next = applyMachineEvent(v, ev)
      const patch: Partial<State> = { view: next }
      const hadPrompt = v.run.prompt?.prompt_id
      if (ev.type === 'prompt' && next.run.prompt && next.run.created_by?.id === get().me) patch.promptOpen = true
      // la pregunta abierta se cerró sin nuestra respuesta: otra persona respondió
      if (hadPrompt && get().promptOpen && !next.run.prompt) {
        patch.promptOpen = false
        patch.answeredElsewhere = answering !== hadPrompt && !isFinalRun(next.run.status)
      }
      if (ev.type === 'step_finished' && ev.kind === 'delete_unselected') {
        const st = next.run.steps?.find((s) => s.seq === ev.seq)
        if (st && st.op_seq_from !== null && st.op_seq_to !== null && get().graphId) void prepareUndo(get().graphId!, ev.seq, st.op_seq_from, st.op_seq_to)
      }
      if (ev.type === 'step_finished' && ev.kind !== 'delete_unselected') {
        const ids = next.produced[ev.index] ?? []
        const graphId = get().graphId
        if (ids.length && graphId) {
          placing = placing
            .then(() => machineDeps.place(ids))
            .catch(() => {})
            .then(() => {
              if (get().graphId !== graphId) return
              // si el usuario movió la vista durante la ejecución, no se le quita: se le ofrece encuadrar
              if (useGraphStore.getState().viewMoved) set({ fitOffered: true })
              else useGraphStore.setState((g) => ({ fitRequest: g.fitRequest + 1 }))
            })
        }
      }
      if (isFinalRun(next.run.status) && !isFinalRun(v.run.status)) {
        patch.finishedAt = Date.now()
        closeSocket()
        void machineDeps.refresh()
      }
      set(patch)
    },
  }
})
