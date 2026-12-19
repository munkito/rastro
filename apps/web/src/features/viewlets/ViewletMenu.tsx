import { Gauge } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { MenuButton, type MenuGroup, type MenuItem, type MenuRadio } from '../analysis/MenuButton'
import { METRIC_KINDS } from '../metrics/metrics'
import { MAX_VIEWS } from './prefs'
import { setViewlet, useViewletStore } from './store'
import { useViewDialog } from './ViewDialog'

const ic = { size: 16, strokeWidth: 1.75, 'aria-hidden': true } as const

/** Menú «Ver por» (F3b-B4): tamaño y color de cada entidad según una métrica o una vista propia. */
export function ViewletMenu() {
  const { t } = useTranslation()
  const active = useViewletStore((s) => s.active)
  const views = useViewletStore((s) => s.views)
  const openDialog = useViewDialog((s) => s.open)
  const askDelete = useViewDialog((s) => s.askDelete)
  const radio = (key: string, label: string, checked: boolean, onSelect: () => void): MenuRadio => ({ kind: 'radio', key, label, checked, onSelect })
  const groups: MenuGroup[] = [
    {
      key: 'metric',
      label: t('viewlet.group.metric'),
      hint: t('viewlet.group.metric_hint'),
      items: [
        radio('none', t('viewlet.none'), active === null, () => void setViewlet(null)),
        ...METRIC_KINDS.map((k) => radio(k, t(`viewlet.metric.${k}`), active?.kind === k, () => void setViewlet({ kind: k, view: null }))),
      ],
    },
    {
      key: 'views',
      label: t('viewlet.group.views'),
      items: [
        ...views.map((v) => radio(`view:${v.name}`, v.name, active?.kind === 'view' && active.view === v.name, () => void setViewlet({ kind: 'view', view: v.name }))),
        {
          kind: 'item',
          key: 'new',
          label: t('viewlet.new'),
          disabled: views.length >= MAX_VIEWS,
          reason: t('viewlet.reason.max_views', { max: MAX_VIEWS }),
          onSelect: openDialog,
        } satisfies MenuItem,
        ...(active?.kind === 'view'
          ? [
              {
                kind: 'item',
                key: 'delete',
                label: t('viewlet.delete', { name: active.view }),
                onSelect: () => askDelete(active.view!),
              } satisfies MenuItem,
            ]
          : []),
      ],
    },
  ]
  return <MenuButton label={t('viewlet.menu')} icon={<Gauge {...ic} />} groups={groups} />
}
