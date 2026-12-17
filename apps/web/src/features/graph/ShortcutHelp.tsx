import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { formatCombo, SHORTCUTS } from './shortcuts'
import type { Shortcut } from './shortcuts'

const GROUPS: Shortcut['group'][] = ['selection', 'edit', 'view', 'help']

/** Ayuda de atajos (`?`): sale del registro, así que no puede quedarse desfasada. */
export function ShortcutHelp({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  return (
    <Dialog open={open} title={t('graph.shortcuts.title')} onClose={onClose}>
      <div className="grid gap-s4">
        {GROUPS.map((g) => (
          <section key={g} aria-labelledby={`sc-${g}`}>
            <h3 id={`sc-${g}`} className="mb-s1 text-13 font-semibold text-ink-2">
              {t(`graph.shortcuts.group.${g}`)}
            </h3>
            <dl className="grid gap-s1 text-14">
              {SHORTCUTS.filter((s) => s.group === g).map((s) => (
                <div key={s.id} className="flex items-baseline justify-between gap-s3">
                  <dt>{t(`graph.shortcuts.${s.id}`)}</dt>
                  <dd className="flex shrink-0 gap-s1">
                    {s.combos.map((c) => (
                      <kbd key={c} className="rounded-sm border border-line-strong bg-panel-2 px-s2 py-px font-mono text-13">
                        {formatCombo(c, i18n.language)}
                      </kbd>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
        <p className="text-13 text-ink-2">{t('graph.shortcuts.mouse')}</p>
        <div className="flex justify-end">
          <Button onClick={onClose}>{t('graph.shortcuts.close')}</Button>
        </div>
      </div>
    </Dialog>
  )
}
