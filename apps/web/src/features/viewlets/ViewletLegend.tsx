import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useTheme } from '@/app/theme'
import { Button } from '@/ui/Button'
import { useGraphStore } from '../graph/store'
import { RAMPS } from './scale'
import { recompute, setViewlet, useViewletStore } from './store'

const fmt = (v: number, lang: string) => new Intl.NumberFormat(lang, { maximumSignificantDigits: 3 }).format(v)

/** Leyenda del viewlet activo, abajo a la derecha del lienzo (DESIGN_SYSTEM §15). El encuadre le deja sitio. */
export function ViewletLegend() {
  const { t, i18n } = useTranslation()
  const theme = useTheme((s) => s.theme)
  const active = useViewletStore((s) => s.active)
  const legend = useViewletStore((s) => s.legend)
  const busy = useViewletStore((s) => s.busy)
  const error = useViewletStore((s) => s.error)
  if (!active) return null
  const title = active.kind === 'view' ? active.view : t(`viewlet.metric.${active.kind}`)
  return (
    <section
      data-canvas-overlay
      aria-label={t('viewlet.legend', { name: title })}
      // alto máximo = LEGEND_MAX_PX (legendSize.ts), lo que reservan las distribuciones; solo la lista se desplaza
      className="absolute bottom-s4 right-s4 z-20 flex max-h-[176px] w-[min(18rem,calc(100%-2rem))] flex-col gap-s2 overflow-hidden rounded-md border border-line bg-panel p-s3 text-13 text-ink shadow-float"
    >
      <div className="flex min-w-0 shrink-0 items-center justify-between gap-s2">
        <h3 className="min-w-0 break-words font-medium">{title}</h3>
        <button
          type="button"
          onClick={() => {
            void setViewlet(null)
            // la leyenda desaparece con el foco dentro: vuelve al lienzo
            document.querySelector<HTMLElement>('[data-graph-canvas]')?.focus()
          }}
          aria-label={t('viewlet.clear')}
          title={t('viewlet.clear')}
          className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-sm text-ink-2 hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-accent pointer-fine:size-8 pointer-fine:min-h-0 pointer-fine:min-w-0"
        >
          <X size={14} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      <div aria-live="polite" className="empty:hidden text-ink-2">
        {busy ? t('viewlet.busy') : error ? t('viewlet.error') : null}
      </div>
      {!busy && error && (
        <div>
          <Button onClick={() => void recompute()}>{t('viewlet.retry')}</Button>
        </div>
      )}
      {!busy && legend?.kind === 'empty' && <p className="text-ink-2">{t('viewlet.empty')}</p>}
      {!busy && legend?.kind === 'range' && (
        <div className="grid gap-s1">
          <div aria-hidden className="h-2 rounded-sm" style={{ background: `linear-gradient(to right, ${RAMPS[theme].join(', ')})` }} />
          <div className="flex justify-between tabular-nums text-ink-2">
            <span>{fmt(legend.min, i18n.language)}</span>
            <span>{fmt(legend.max, i18n.language)}</span>
          </div>
          <p className="text-ink-2">{t('viewlet.range_hint')}</p>
          {legend.scale === 'log' && <p className="text-ink-2">{t('viewlet.log_hint')}</p>}
        </div>
      )}
      {!busy && legend?.kind === 'groups' && (
        <ul className="-m-s1 grid min-h-0 grid-cols-2 gap-x-s2 gap-y-s1 overflow-y-auto overscroll-contain p-s1" aria-label={t('viewlet.groups_label')}>
          {legend.groups.map((g, i) => (
            <li key={g.color}>
              <button
                type="button"
                onClick={() => useGraphStore.getState().select(g.ids)}
                title={t('viewlet.group_select')}
                aria-label={t('viewlet.group_item', { n: i + 1, count: g.count })}
                className="flex min-h-[44px] w-full items-center gap-s2 rounded-sm px-s1 text-left hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-accent pointer-fine:min-h-8"
              >
                <span aria-hidden className="size-3 shrink-0 rounded-full" style={{ background: g.color }} />
                <span aria-hidden className="min-w-0 truncate">
                  {t('viewlet.group_short', { n: i + 1 })}
                </span>
                <span aria-hidden className="ml-auto tabular-nums text-ink-2">
                  {g.count}
                </span>
              </button>
            </li>
          ))}
          {legend.other > 0 && <li className="col-span-2 text-ink-2">{t('viewlet.group_other', { count: legend.other })}</li>}
        </ul>
      )}
    </section>
  )
}
