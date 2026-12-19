import { ScanSearch, LayoutDashboard } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '../graph/store'
import { formatCombo, SHORTCUTS, type ShortcutId } from '../graph/shortcuts'
import { clearMark, hideSelection, isolateSelection, layout, markPath, selectRelation, showAll, useLayoutStore, type RelationKind } from './actions'
import type { Direction, LayoutKind } from './layoutCompute'
import { MenuButton, type MenuEntry } from './MenuButton'
import { usePanels } from './panels'
import { useViewStore } from './viewStore'

const ic = { size: 16, strokeWidth: 1.75, 'aria-hidden': true } as const

/** Menú «Analizar» de la barra: seleccionar por relación, camino, vista, buscar y filtrar (F3a). */
export function AnalysisMenu({ onFocusSelection }: { onFocusSelection: () => void }) {
  const { t, i18n } = useTranslation()
  const nSel = useGraphStore((s) => s.selection.length)
  const hidden = useViewStore((s) => s.hidden.size)
  const marked = useViewStore((s) => s.marked !== null)
  const set = usePanels((s) => s.set)
  /** Atajo visible y su forma ARIA («Control+Shift+F»). */
  const sc = (id: ShortcutId) => {
    const c = SHORTCUTS.find((s) => s.id === id)?.combos[0]
    if (!c) return {}
    const aria = c
      .split('+')
      .map((k) => ({ mod: 'Control', shift: 'Shift', alt: 'Alt' })[k] ?? k.toUpperCase())
      .join('+')
    return { hint: formatCombo(c, i18n.language), keys: aria }
  }
  const rel = (kind: RelationKind): MenuEntry => ({
    kind: 'item',
    key: kind,
    label: t(`analysis.select.${kind}`),
    disabled: kind === 'invert' ? false : nSel === 0,
    onSelect: () => set({ note: { code: 'selected', count: selectRelation(kind) } }),
  })
  const path = (directed: boolean): MenuEntry => ({
    kind: 'item',
    key: directed ? 'path_directed' : 'path',
    label: t(directed ? 'analysis.path.directed' : 'analysis.path.any'),
    disabled: nSel !== 2,
    onSelect: () => {
      const hops = markPath(directed)
      set({ note: hops === null ? { code: 'no_path' } : { code: 'path', hops } })
    },
  })
  const entries: MenuEntry[] = [
    { kind: 'group', key: 'g-select', label: t('analysis.group.select') },
    rel('parents'),
    rel('children'),
    rel('neighbors'),
    { kind: 'item', key: 'hops', label: t('analysis.select.hops'), disabled: nSel === 0, onSelect: () => set({ hops: true }) },
    rel('sameType'),
    rel('invert'),
    { kind: 'group', key: 'g-path', label: t('analysis.group.path') },
    path(false),
    path(true),
    { kind: 'group', key: 'g-view', label: t('analysis.group.view') },
    { kind: 'item', key: 'hide', label: t('analysis.view.hide'), disabled: nSel === 0, ...sc('hide'), onSelect: hideSelection },
    { kind: 'item', key: 'isolate', label: t('analysis.view.isolate'), disabled: nSel === 0, ...sc('isolate'), onSelect: isolateSelection },
    { kind: 'item', key: 'show', label: t('analysis.view.show_all', { count: hidden }), disabled: hidden === 0, ...sc('showAll'), onSelect: showAll },
    { kind: 'item', key: 'focus', label: t('analysis.view.focus'), disabled: nSel === 0, ...sc('center'), onSelect: onFocusSelection },
    { kind: 'item', key: 'unmark', label: t('analysis.view.clear_mark'), disabled: !marked, onSelect: clearMark },
    { kind: 'group', key: 'g-find', label: t('analysis.group.find') },
    { kind: 'item', key: 'search', label: t('analysis.search.open'), ...sc('search'), onSelect: () => set({ search: true }) },
    { kind: 'item', key: 'filter', label: t('analysis.filter.open'), ...sc('filter'), onSelect: () => set({ filter: true }) },
  ]
  return <MenuButton label={t('analysis.menu')} icon={<ScanSearch {...ic} />} entries={entries} />
}

const KINDS: LayoutKind[] = ['organic', 'hierarchical', 'orthogonal', 'circular', 'block']
const DIRS: Direction[] = ['DOWN', 'UP', 'RIGHT', 'LEFT']

/** Menú «Distribuir»: layouts sobre la selección (2 o más) o sobre todo lo visible (F3a-07). */
export function LayoutMenu() {
  const { t } = useTranslation()
  const readOnly = useGraphStore((s) => s.readOnly)
  const nSel = useGraphStore((s) => s.selection.length)
  const busy = useLayoutStore((s) => s.job !== null)
  const direction = usePanels((s) => s.direction)
  const set = usePanels((s) => s.set)
  const scope = nSel >= 2 ? t('analysis.layout.scope_selection', { count: nSel }) : t('analysis.layout.scope_all')
  const entries: MenuEntry[] = [
    { kind: 'group', key: 'g-kind', label: scope },
    ...KINDS.map((k): MenuEntry => ({ kind: 'item', key: k, label: t(`analysis.layout.${k}`), disabled: busy, onSelect: () => void layout(k, direction) })),
    { kind: 'group', key: 'g-dir', label: t('analysis.layout.direction') },
    ...DIRS.map((d): MenuEntry => ({ kind: 'radio', key: d, label: t(`analysis.layout.dir_${d.toLowerCase()}`), checked: d === direction, onSelect: () => set({ direction: d }) })),
  ]
  return <MenuButton label={t('analysis.layout.menu')} icon={<LayoutDashboard {...ic} />} entries={entries} disabled={readOnly} />
}
