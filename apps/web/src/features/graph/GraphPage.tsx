import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, PanelLeft, PanelRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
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
import { httpTransport } from './sync/transport'
import { Toolbar } from './Toolbar'
import { useGraphShortcuts } from './useGraphShortcuts'

const toggle =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md hover:bg-panel-2 pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8 lg:hidden'

/** Espacio de trabajo del grafo: paleta, lienzo y hueco de paneles (DESIGN_SYSTEM §9). */
export function GraphPage() {
  const { caseId = '', graphId = '' } = useParams()
  const { t } = useTranslation()
  const role = useMe().data?.role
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
  const [left, setLeft] = useState(() => window.innerWidth >= 1024)
  const [right, setRight] = useState(() => window.innerWidth >= 1024)
  const [list, setList] = useState(false)
  const [help, setHelp] = useState(false)
  const [paste, setPaste] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const name = graphs.data?.find((g) => g.id === graphId)?.name ?? t('graph.canvas')
  useDocumentTitle(name)

  const ready = Boolean(c.data && types && icons.data)
  const editable = c.data ? canEditCase(c.data, role) : false
  useEffect(() => {
    if (!ready) return
    void useGraphStore.getState().open({
      transport: httpTransport(graphId),
      types: types!,
      icons: icons.data!,
      readOnly: !editable,
    })
    return () => useGraphStore.getState().close()
  }, [ready, graphId, editable, types, icons.data])

  useGraphShortcuts(root, {
    api: () => api.current,
    toggleList: () => setList((v) => !v),
    toggleDetail: () => setRight((v) => !v),
    togglePalette: () => setLeft((v) => !v),
    openHelp: () => setHelp(true),
    openPaste: () => !useGraphStore.getState().readOnly && setPaste(true),
  })

  const failed = c.error ?? cat.error ?? (phase === 'error' ? new Error('load') : null)
  const create = (typeId: string) => {
    const p = api.current?.center() ?? { x: 0, y: 0 }
    const j = () => (Math.random() - 0.5) * 60
    useGraphStore.getState().create(typeId, p.x + j(), p.y + j())
  }

  return (
    <div ref={root} className="flex h-[calc(100dvh-2.75rem)] min-h-96 flex-col">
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
        <p className="p-s6">{t('graph.loading')}</p>
      ) : (
        <>
          <Toolbar api={() => api.current} list={list} onList={() => setList(!list)} onHelp={() => setHelp(true)} onPaste={() => setPaste(true)} />
          <div className="relative flex min-h-0 flex-1">
            <aside
              className={cn(
                'z-20 w-60 shrink-0 border-r border-line bg-panel lg:static lg:block',
                left ? 'absolute inset-y-0 left-0 block' : 'hidden lg:block',
                !left && 'lg:hidden',
              )}
            >
              <Palette types={types!} disabled={readOnly} onCreate={create} />
            </aside>
            <div className="relative min-w-0 flex-1">
              <Canvas apiRef={api} />
              <NoticeToast />
            </div>
            <aside
              className={cn(
                'z-20 w-[22.5rem] max-w-full shrink-0 border-l border-line bg-panel lg:static lg:block',
                right ? 'absolute inset-y-0 right-0 block' : 'hidden lg:block',
                !right && 'lg:hidden',
              )}
            >
              <DetailPanel />
            </aside>
          </div>
          {list && (
            <div className="h-72 shrink-0 border-t border-line bg-panel">
              <EntityList focusOn={(ids) => api.current?.focus(ids)} onClose={() => setList(false)} />
            </div>
          )}
          <PasteDialog open={paste} onClose={() => setPaste(false)} center={() => api.current?.center() ?? { x: 0, y: 0 }} />
        </>
      )}
      <ShortcutHelp open={help} onClose={() => setHelp(false)} />
    </div>
  )
}
