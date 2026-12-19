import { LayoutDashboard, Radar } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '../graph/store'
import { formatCombo, SHORTCUTS, type ShortcutId } from '../graph/shortcuts'
import { clearMark, hideSelection, isolateSelection, layout, markPath, selectRelation, showAll, useLayoutStore, type RelationKind } from './actions'
import type { Direction, LayoutKind } from './layoutCompute'
import { MenuButton, type MenuGroup, type MenuItem } from './MenuButton'
import { usePanels } from './panels'
import { useViewStore } from './viewStore'

const ic = { size: 16, strokeWidth: 1.75, 'aria-hidden': true } as const

/** Atajo visible y su forma ARIA («Control+Shift+F»). */
function useShortcut() {
  const { i18n } = useTranslation()
  return (id: ShortcutId): Pick<MenuItem, 'hint' | 'keys'> => {
    const c = SHORTCUTS.find((s) => s.id === id)?.combos[0]
    if (!c) return {}
    const keys = c
      .split('+')
      .map((k) => ({ mod: 'Control', shift: 'Shift', alt: 'Alt' })[k] ?? k.toUpperCase())
      .join('+')
    return { hint: formatCombo(c, i18n.language), keys }
  }
}

/** Menú «Analizar» de la barra: seleccionar por relación, camino, vista, buscar y filtrar (F3a). */
export function AnalysisMenu({ onFocusSelection }: { onFocusSelection: () => void }) {
  const { t } = useTranslation()
  const nSel = useGraphStore((s) => s.selection.length)
  const hidden = useViewStore((s) => s.hidden.size)
  const marked = useViewStore((s) => s.marked !== null)
  const set = usePanels((s) => s.set)
  const sc = useShortcut()
  const needOne = nSel === 0 ? t('analysis.reason.need_one') : undefined
  const rel = (kind: RelationKind): MenuItem => ({
    kind: 'item',
    key: kind,
    label: t(`analysis.select.${kind}`),
    disabled: kind !== 'invert' && nSel === 0,
    reason: needOne,
    onSelect: () => set({ note: { code: 'selected', count: selectRelation(kind) } }),
  })
  const path = (directed: boolean): MenuItem => ({
    kind: 'item',
    key: directed ? 'path_directed' : 'path',
    label: t(directed ? 'analysis.path.directed' : 'analysis.path.any'),
    disabled: nSel !== 2,
    reason: t('analysis.reason.need_two', { count: nSel }),
    onSelect: () => {
      const hops = markPath(directed)
      set({ note: hops === null ? { code: 'no_path' } : { code: 'path', hops } })
    },
  })
  const groups: MenuGroup[] = [
    {
      key: 'select',
      label: t('analysis.group.select'),
      items: [
        rel('parents'),
        rel('children'),
        rel('neighbors'),
        { kind: 'item', key: 'hops', label: t('analysis.select.hops'), disabled: nSel === 0, reason: needOne, onSelect: () => set({ hops: true }) },
        rel('sameType'),
        rel('invert'),
      ],
    },
    { key: 'path', label: t('analysis.group.path'), items: [path(false), path(true)] },
    {
      key: 'view',
      label: t('analysis.group.view'),
      items: [
        { kind: 'item', key: 'hide', label: t('analysis.view.hide'), disabled: nSel === 0, reason: needOne, ...sc('hide'), onSelect: hideSelection },
        { kind: 'item', key: 'isolate', label: t('analysis.view.isolate'), disabled: nSel === 0, reason: needOne, ...sc('isolate'), onSelect: isolateSelection },
        { kind: 'item', key: 'show', label: t('analysis.view.show_all', { count: hidden }), disabled: hidden === 0, reason: t('analysis.reason.none_hidden'), ...sc('showAll'), onSelect: showAll },
        { kind: 'item', key: 'focus', label: t('analysis.view.focus'), disabled: nSel === 0, reason: needOne, ...sc('center'), onSelect: onFocusSelection },
        { kind: 'item', key: 'unmark', label: t('analysis.view.clear_mark'), disabled: !marked, reason: t('analysis.reason.none_marked'), onSelect: clearMark },
      ],
    },
    {
      key: 'find',
      label: t('analysis.group.find'),
      items: [
        { kind: 'item', key: 'search', label: t('analysis.search.open'), ...sc('search'), onSelect: () => set({ search: true }) },
        { kind: 'item', key: 'filter', label: t('analysis.filter.open'), ...sc('filter'), onSelect: () => set({ filter: true }) },
      ],
    },
  ]
  return <MenuButton label={t('analysis.menu')} icon={<Radar {...ic} />} groups={groups} />
}

const KINDS: LayoutKind[] = ['organic', 'hierarchical', 'orthogonal', 'circular', 'block']
const DIRS: Direction[] = ['AUTO', 'DOWN', 'UP', 'RIGHT', 'LEFT']

/** Menú «Distribuir»: layouts sobre la selección (2 o más) o sobre todo lo visible (F3a-07). */
export function LayoutMenu() {
  const { t } = useTranslation()
  const readOnly = useGraphStore((s) => s.readOnly)
  const nSel = useGraphStore((s) => s.selection.length)
  const busy = useLayoutStore((s) => s.job !== null)
  const direction = usePanels((s) => s.direction)
  const set = usePanels((s) => s.set)
  const scope = nSel >= 2 ? t('analysis.layout.scope_selection', { count: nSel }) : t('analysis.layout.scope_all')
  const groups: MenuGroup[] = [
    {
      key: 'dir',
      label: t('analysis.layout.direction'),
      hint: t('analysis.layout.direction_hint'),
      items: DIRS.map((d) => ({ kind: 'radio', key: d, label: t(`analysis.layout.dir_${d.toLowerCase()}`), checked: d === direction, onSelect: () => set({ direction: d }) })),
    },
    {
      key: 'kind',
      label: scope,
      items: KINDS.map((k): MenuItem => ({ kind: 'item', key: k, label: t(`analysis.layout.${k}`), disabled: busy, reason: t('analysis.reason.busy'), onSelect: () => void layout(k, direction) })),
    },
  ]
  return <MenuButton label={t('analysis.layout.menu')} icon={<LayoutDashboard {...ic} />} groups={groups} disabled={readOnly} />
}
