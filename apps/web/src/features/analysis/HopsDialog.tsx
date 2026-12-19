import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { selectRelation } from './actions'
import { usePanels } from './panels'

export const MAX_HOPS = 10

/** «Vecinos a N saltos» (F3a-01): N entre 1 y 10. */
export function HopsDialog() {
  const { t } = useTranslation()
  const open = usePanels((s) => s.hops)
  const set = usePanels((s) => s.set)
  const [n, setN] = useState('2')
  const v = Number(n)
  const ok = Number.isInteger(v) && v >= 1 && v <= MAX_HOPS
  return (
    <Dialog open={open} title={t('analysis.hops.title')} onClose={() => set({ hops: false })}>
      <form
        className="grid gap-s4"
        onSubmit={(e) => {
          e.preventDefault()
          if (!ok) return
          set({ hops: false, note: { code: 'selected', count: selectRelation('neighbors', v) } })
        }}
      >
        <TextInput
          label={t('analysis.hops.label')}
          type="number"
          inputMode="numeric"
          min={1}
          max={MAX_HOPS}
          step={1}
          value={n}
          error={ok || n === '' ? undefined : t('analysis.hops.error', { max: MAX_HOPS })}
          onChange={(e) => setN(e.target.value)}
        />
        <div className="flex justify-end gap-s2">
          <Button onClick={() => set({ hops: false })}>{t('common.cancel')}</Button>
          <Button variant="primary" type="submit" disabled={!ok}>
            {t('analysis.hops.apply')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
