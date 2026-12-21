import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, PanelLeft, PanelRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { useMe } from '@/features/auth/useAuth'
import { getCase, listGraphs } from '@/features/cases/api'
import { canEditCase } from '@/features/cases/permissions'
import { errorText } from '@/lib/errors'
import { useDocumentTitle } from '@/lib/useDocumentTitle'
import { Alert } from '@/ui/Alert'
import { cn } from '@/ui/cn'
import { Canvas } from './Canvas'
import type { CanvasApi } from './Canvas'
import { loadIcons, useCatalog } from './catalog'
import { DetailPanel } from './detail/DetailPanel'
import { EntityList } from './list/EntityList'
import { NoticeToast } from './Notice'
import { PasteDialog } from './paste/PasteDialog'
import { Palette } from './Palette'
import { ShortcutHelp } from './ShortcutHelp'
import { useGraphStore } from './store'
import { prewarmSigma, releasePrewarmedSigma } from './sigmaConfig'
import { httpTransport, prefetchState } from './sync/transport'
import { useTheme } from '@/app/theme'
import { Toolbar } from './Toolbar'
import { AnalysisStatus } from '@/features/analysis/AnalysisStatus'
import { FilterDialog } from '@/features/analysis/FilterDialog'
import { HopsDialog } from '@/features/analysis/HopsDialog'
import { useViewlets } from '@/features/viewlets/useViewlets'
import { CollectionPanel } from '@/features/collections/CollectionPanel'
import { useCollections } from '@/features/collections/store'
import { useCollectionsSync } from '@/features/collections/useCollections'
import { DeleteViewDialog, ViewDialog } from '@/features/viewlets/ViewDialog'
import { ViewletLegend } from '@/features/viewlets/ViewletLegend'
import { SearchBar } from '@/features/analysis/SearchBar'
import { useLayoutStore } from '@/features/analysis/actions'
import { usePanels } from '@/features/analysis/panels'
import { useViewStore } from '@/features/analysis/viewStore'
import { useGraphShortcuts } from './useGraphShortcuts'
import { DisclaimerDialog } from '@/features/transforms/DisclaimerDialog'
import { TransformMenu } from '@/features/transforms/TransformMenu'
import { useRuns } from '@/features/transforms/runs'
import { ImportExportHost } from '@/features/importexport/ImportExportHost'
import { BottomPanel, closeBottom, useBottomOpen } from '@/features/machines/BottomPanel'
import { MachineHost } from '@/features/machines/MachineHost'
import { useMachineRuns } from '@/features/machines/useMachineRuns'

// la automatización (triggers y programaciones) va en su propio trozo: solo se pide al abrir el panel
const AutomationPanel = lazy(() => import('@/features/machines/AutomationPanel'))

const toggle =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md hover:bg-panel-2 pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8 min-[1200px]:hidden'

/** Desde este ancho (px) las paletas y el detalle van fijos a los lados; por debajo son hojas sobre el lienzo. */
const WIDE = 1200

/** Espacio de trabajo del grafo: paleta, lienzo y hueco de paneles (DESIGN_SYSTEM §9). */
export function GraphPage() {
  const { caseId = '', graphId = '' } = useParams()
  useViewlets(graphId)
  useCollectionsSync(graphId)
  const collectionOpen = useCollections((s) => s.open !== null)
  const { t } = useTranslation()
  const me = useMe()
  const role = me.data?.role
  const c = useQuery({ queryKey: ['case', caseId], queryFn: () => getCase(caseId) })
  const graphs = useQuery({ queryKey: ['graphs', caseId], queryFn: () => listGraphs(caseId) })
  const cat = useCatalog()
  const types = cat.data?.types
  const icons = useQuery({
    queryKey: ['catalog-icons', cat.data?.version],
    enabled: Boolean(types),
    queryFn: () => loadIcons(types!),
    staleTime: Infinity,
  })
  const phase = useGraphStore((s) => s.phase)
  const readOnly = useGraphStore((s) => s.readOnly)
  const api = useRef<CanvasApi | null>(null)
  // desde «Buscar» (F3b-02): ?entity=<id> la selecciona y la centra al abrir, una sola vez
  const [params, setParams] = useSearchParams()
  const wanted = params.get('entity')
  useEffect(() => {
    if (phase !== 'ready' || !wanted) return
    const st = useGraphStore.getState()
    if (st.graph?.hasNode(wanted)) {
      st.select([wanted])
      requestAnimationFrame(() => api.current?.focus([wanted]))
    } else st.flash({ code: 'entity_missing' })
    setParams((p) => (p.delete('entity'), p), { replace: true })
  }, [phase, wanted, setParams])
  const [automation, setAutomation] = useState(false)
  const [left, setLeftOpen] = useState(() => window.innerWidth >= WIDE)
  const [right, setRightOpen] = useState(() => window.innerWidth >= WIDE)
  // por debajo de WIDE son hojas que se tapan entre sí: abrir una cierra la otra
  const setLeft = (open: boolean | ((v: boolean) => boolean)) => {
    const v = typeof open === 'function' ? open(left) : open
    setLeftOpen(v)
    if (v && window.innerWidth < WIDE) setRightOpen(false)
  }
  const setRight = (open: boolean | ((v: boolean) => boolean)) => {
    const v = typeof open === 'function' ? open(right) : open
    setRightOpen(v)
    if (v && window.innerWidth < WIDE) setLeftOpen(false)
  }
  // abrir una colección (clic en su nodo) muestra su panel también cuando el detalle está plegado
  useEffect(() => {
    if (!collectionOpen) return
    setRightOpen(true)
    setAutomation(false)
    if (window.innerWidth < WIDE) setLeftOpen(false)
  }, [collectionOpen])
  const [list, setList] = useState(false)
  const [help, setHelp] = useState(false)
  const [paste, setPaste] = useState(false)
  const output = useRuns((s) => s.panelOpen)
  const bottom = useBottomOpen()
  // «Salida» abre el panel inferior en su pestaña; cerrarla cierra el panel entero (también la de machine)
  const setOutput = (v: boolean) => (v ? (useRuns.getState().setPanel(true), useMachineRuns.getState().setTab('output')) : closeBottom())
  // las ejecuciones son de este grafo: al cambiar de grafo se cierran sus WebSocket
  useEffect(() => {
    useRuns.getState().bind(graphId)
    return () => useRuns.getState().bind(null)
  }, [graphId])
  const openTransforms = (ids: string[], at: { x: number; y: number }) => {
    if (ids.length && !useGraphStore.getState().readOnly) useRuns.getState().openMenu({ ...at, ids })
  }
  const root = useRef<HTMLDivElement>(null)
  const detail = useRef<HTMLElement>(null)
  const name = graphs.data?.find((g) => g.id === graphId)?.name ?? t('graph.canvas')
  useDocumentTitle(name)

  // sin el rol, `editable` podría cambiar después y volver a abrir el grafo (perdiendo el adelanto)
  const ready = Boolean(c.data && types && icons.data && (me.data || me.isError))
  const editable = c.data ? canEditCase(c.data, role) : false
  // El estado se pide ya, a la vez que el caso y el catálogo, y no cuando estos llegan.
  useEffect(() => prefetchState(graphId), [graphId])
  // lo oculto, lo marcado y los paneles de análisis son de la vista de este grafo (F3a-03)
  useEffect(() => {
    useViewStore.getState().reset()
    usePanels.getState().set({ search: false, filter: false, hops: false, note: null })
    setAutomation(false)
  }, [graphId])
  // tras distribuir, encuadrar lo distribuido: si no, parte del grafo puede quedar fuera de la vista
  useEffect(
    () =>
      useLayoutStore.subscribe((s, prev) => {
        const last = s.last
        if (!last || last === prev.last || !last.moved) return
        requestAnimationFrame(() => (last.scope ? api.current?.focus(last.scope) : api.current?.fit()))
      }),
    [],
  )
  useEffect(() => {
    if (!ready) return
    void useGraphStore.getState().open({
      transport: httpTransport(graphId),
      types: types!,
      icons: icons.data!,
      readOnly: !editable,
    })
    // mientras llega el estado, sigma prepara WebGL (≈ 1,5 s que ya no se suman al final)
    prewarmSigma(useTheme.getState().theme, Object.values(icons.data!))
    return () => {
      useGraphStore.getState().close()
      releasePrewarmedSigma()
    }
  }, [ready, graphId, editable, types, icons.data])

  useGraphShortcuts(root, {
    api: () => api.current,
    toggleList: () => setList((v) => !v),
    toggleDetail: () => setRight((v) => !v),
    togglePalette: () => setLeft((v) => !v),
    openHelp: () => setHelp(true),
    openPaste: () => !useGraphStore.getState().readOnly && setPaste(true),
    openTransforms,
    toggleOutput: () => !useGraphStore.getState().readOnly && setOutput(!useRuns.getState().panelOpen),
    // Intro con una entidad activa: el detalle se abre (si estaba cerrado) y recibe el foco
    openDetail: () => {
      setRight(true)
      setAutomation(false)
      requestAnimationFrame(() => detail.current?.focus({ preventScroll: true }))
    },
  })

  const failed = c.error ?? cat.error ?? (phase === 'error' ? new Error('load') : null)
  // si la carga falla no habrá lienzo que use la instancia adelantada
  useEffect(() => {
    if (phase === 'error') releasePrewarmedSigma()
  }, [phase])
  const create = (typeId: string) => {
    const p = api.current?.center() ?? { x: 0, y: 0 }
    const j = () => (Math.random() - 0.5) * 60
    useGraphStore.getState().create(typeId, p.x + j(), p.y + j())
  }

  return (
    <div ref={root} className="flex h-[calc(100dvh-5.5rem)] min-h-96 flex-col sm:h-[calc(100dvh-2.75rem)]">
      <a
        href="#graph-canvas"
        onClick={(e) => {
          e.preventDefault()
          document.querySelector<HTMLElement>('[data-graph-canvas]')?.focus()
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-s2 focus:top-s2 focus:z-50 focus:rounded-md focus:bg-panel focus:px-s3 focus:py-s2 focus:text-ink focus:shadow-float"
      >
        {t('graph.skip')}
      </a>
      <div className="flex items-center gap-s2 border-b border-line bg-panel px-s2">
        <button type="button" aria-label={t('graph.palette.title')} aria-pressed={left} onClick={() => setLeft(!left)} className={toggle}>
          <PanelLeft size={16} strokeWidth={1.75} aria-hidden />
        </button>
        <Link
          to={`/cases/${caseId}`}
          className="inline-flex min-h-[44px] items-center gap-s1 rounded-md px-s2 text-14 text-ink-2 hover:bg-panel-2 hover:text-ink pointer-fine:min-h-8"
        >
          <ArrowLeft size={16} strokeWidth={1.75} aria-hidden />
          {t('graph.back')}
        </Link>
        <h1 className="min-w-0 flex-1 truncate text-16 font-semibold">{name}</h1>
        {readOnly && <span className="hidden text-13 text-ink-2 sm:inline">{t('graph.readonly')}</span>}
        <button type="button" aria-label={t('graph.detail.title')} aria-pressed={right} onClick={() => setRight(!right)} className={toggle}>
          <PanelRight size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      {failed ? (
        <Alert className="m-s4">{c.error || cat.error ? errorText(t, failed) : t('graph.load_error')}</Alert>
      ) : phase !== 'ready' ? (
        <p className="p-s6" role="status" aria-live="polite">
          {t('graph.loading')}
        </p>
      ) : (
        <>
          <Toolbar
            graphId={graphId}
            api={() => api.current}
            list={list}
            onList={() => setList(!list)}
            onHelp={() => setHelp(true)}
            onPaste={() => setPaste(true)}
            output={output}
            onOutput={readOnly ? undefined : () => setOutput(!output)}
            onTransforms={readOnly ? undefined : (at) => openTransforms(useGraphStore.getState().selection, at)}
            automation={automation}
            onAutomation={() => {
              setAutomation(!automation)
              if (!automation) setRight(true)
            }}
          />
          <div className="relative flex min-h-0 flex-1">
            <aside
              aria-label={t('graph.palette.title')}
              className={cn(
                'z-20 w-60 max-w-full shrink-0 border-r border-line bg-panel min-[1200px]:static min-[1200px]:block',
                left ? 'absolute inset-y-0 left-0 block' : 'hidden min-[1200px]:block',
                !left && 'min-[1200px]:hidden',
              )}
            >
              <Palette types={types!} disabled={readOnly} onCreate={create} onClose={() => setLeft(false)} />
            </aside>
            <div data-canvas-area className="relative min-w-0 flex-1">
              <Canvas apiRef={api} onNodeMenu={openTransforms} />
              <SearchBar go={(id) => api.current?.reveal(id)} />
              <AnalysisStatus />
              <ViewletLegend />
              <NoticeToast />
            </div>
            <aside
              ref={detail}
              tabIndex={-1}
              aria-label={t('graph.detail.title')}
              className={cn(
                'z-20 w-[22.5rem] max-w-full shrink-0 border-l border-line bg-panel outline-none min-[1200px]:static min-[1200px]:block',
                right ? 'absolute inset-y-0 right-0 block' : 'hidden min-[1200px]:block',
                !right && 'min-[1200px]:hidden',
              )}
            >
              {automation ? (
                <Suspense fallback={<p className="p-s3 text-14 text-ink-2">{t('common.loading')}</p>}>
                  <AutomationPanel graphId={graphId} readOnly={readOnly} onClose={() => setAutomation(false)} />
                </Suspense>
              ) : collectionOpen ? (
                <CollectionPanel />
              ) : (
                <DetailPanel onClose={() => setRight(false)} />
              )}
            </aside>
          </div>
          {list && (
            <div className="h-72 shrink-0 border-t border-line bg-panel">
              <EntityList focusOn={(ids) => api.current?.focus(ids)} onClose={() => setList(false)} />
            </div>
          )}
          {bottom && (
            <div className="h-64 shrink-0 border-t border-line bg-panel">
              <BottomPanel />
            </div>
          )}
          <TransformMenu />
          <MachineHost graphId={graphId} me={me.data?.id ?? null} />
          <ImportExportHost graphId={graphId} />
          <FilterDialog />
          <HopsDialog />
          <ViewDialog />
          <DeleteViewDialog />
          <DisclaimerDialog />
          <PasteDialog open={paste} onClose={() => setPaste(false)} center={() => api.current?.center() ?? { x: 0, y: 0 }} />
        </>
      )}
      <ShortcutHelp open={help} onClose={() => setHelp(false)} />
    </div>
  )
}
