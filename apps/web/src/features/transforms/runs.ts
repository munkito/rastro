import { create } from 'zustand'
import { useGraphStore } from '@/features/graph/store'
import { cancelRun, runSocketUrl, startRun } from './api'
import type { Limit, RunEvent, TransformInfo } from './api'
import { applyEvent, fromRun, isFinal } from './runView'
import type { RunView } from './runView'

/** Ejecuciones que se guardan en el panel; las terminadas más antiguas se descartan. */
export const MAX_RUNS = 30

export interface MenuState {
  x: number
  y: number
  ids: string[]
}

interface RunsStore {
  graphId: string | null
  runs: RunView[]
  panelOpen: boolean
  menu: MenuState | null
  /** Transform cuyo aviso hay que aceptar antes de lanzarlo. */
  pendingDisclaimer: { t: TransformInfo; ids: string[]; limit: Limit } | null
  bind(graphId: string | null): void
  openMenu(m: MenuState): void
  closeMenu(): void
  setPanel(open: boolean): void
  askDisclaimer(p: RunsStore['pendingDisclaimer']): void
  /** Lanza la ejecución y abre su WebSocket. Lanza `ApiError` si la API la rechaza. */
  run(t: TransformInfo, ids: string[], limit: Limit, acceptDisclaimer?: boolean): Promise<void>
  cancel(runId: string): Promise<void>
  dismiss(runId: string): void
  event(runId: string, ev: RunEvent): void
}

/** Fábrica de WebSocket (las pruebas la sustituyen). */
export const sockets: { make: (url: string) => WebSocket } = { make: (url) => new WebSocket(url) }
const open = new Map<string, WebSocket>()

/** Como mucho MAX_RUNS: sobran primero las terminadas más antiguas; las que siguen en curso, nunca. */
export function trim(runs: RunView[]): RunView[] {
  let extra = runs.length - MAX_RUNS
  if (extra <= 0) return runs
  const out = [...runs]
  for (let i = out.length - 1; i >= 0 && extra > 0; i--) {
    if (isFinal(out[i]!.status)) {
      out.splice(i, 1)
      extra--
    }
  }
  return out
}

function closeAll() {
  for (const ws of open.values()) ws.close()
  open.clear()
}

export const useRuns = create<RunsStore>((set, get) => {
  const connect = (runId: string) => {
    const ws = sockets.make(runSocketUrl(runId))
    open.set(runId, ws)
    ws.onmessage = (m) => {
      let ev: unknown
      try {
        ev = JSON.parse(String(m.data))
      } catch {
        return
      }
      // llega de la red: solo objetos con un `type` de texto
      if (typeof ev !== 'object' || ev === null || Array.isArray(ev) || typeof (ev as { type?: unknown }).type !== 'string') return
      get().event(runId, ev as RunEvent)
    }
    ws.onclose = () => {
      if (open.get(runId) !== ws) return
      open.delete(runId)
      // cerró antes de terminar: el panel lo dice en vez de quedarse «en curso» para siempre
      set({ runs: get().runs.map((r) => (r.id === runId && !isFinal(r.status) ? { ...r, stale: true } : r)) })
    }
  }

  return {
    graphId: null,
    runs: [],
    panelOpen: false,
    menu: null,
    pendingDisclaimer: null,

    bind(graphId) {
      if (graphId === get().graphId) return
      closeAll()
      set({ graphId, runs: [], menu: null, pendingDisclaimer: null })
    },
    openMenu: (menu) => set({ menu }),
    closeMenu: () => set({ menu: null }),
    setPanel: (panelOpen) => set({ panelOpen }),
    askDisclaimer: (pendingDisclaimer) => set({ pendingDisclaimer, menu: null }),

    async run(t, ids, limit, acceptDisclaimer = false) {
      const graphId = get().graphId
      if (!graphId) return
      const info = await startRun(graphId, {
        transform_id: t.id, entity_ids: ids, limit, ...(acceptDisclaimer ? { disclaimer_accepted: true } : {}),
      })
      // se cambió de grafo mientras respondía la API, o la respuesta es de otro grafo: no se muestra
      if (get().graphId !== graphId || info.graph_id !== graphId) return
      // el valor de la entrada solo se muestra si es una entidad; con varias, el panel dice cuántas
      const model = useGraphStore.getState().engine?.model
      const first = ids.length === 1 ? (model?.entities.get(ids[0]!)?.value ?? null) : null
      const view = { ...fromRun(info, t.display_name, first), inputCount: ids.length }
      set({ runs: trim([view, ...get().runs]), panelOpen: true })
      connect(info.id)
    },

    async cancel(runId) {
      await cancelRun(runId)
      set({ runs: get().runs.map((r) => (r.id === runId && !isFinal(r.status) ? { ...r, status: 'cancelled' } : r)) })
    },

    dismiss(runId) {
      open.get(runId)?.close()
      open.delete(runId)
      set({ runs: get().runs.filter((r) => r.id !== runId) })
    },

    event(runId, ev) {
      // los resultados ya están en el servidor (ADR 0004): el motor los trae como ops ajenas
      if (ev.type === 'ops') void useGraphStore.getState().refreshFromServer()
      const runs = get().runs.map((r) => (r.id === runId ? applyEvent(r, ev) : r))
      set({ runs })
      const r = runs.find((x) => x.id === runId)
      if (r && isFinal(r.status) && (ev.type === 'done' || ev.type === 'cancelled')) {
        void useGraphStore.getState().refreshFromServer()
        open.get(runId)?.close()
        open.delete(runId)
      }
    },
  }
})
