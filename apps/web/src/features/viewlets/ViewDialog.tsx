import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { create } from 'zustand'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { SelectInput, TextInput } from '@/ui/Field'
import { useGraphStore } from '../graph/store'
import { MAX_NAME, type CustomView } from './prefs'
import { numericProperties, saveViews, setViewlet, useViewletStore } from './store'

export const useViewDialog = create<{ shown: boolean; deleting: string | null; open: () => void; close: () => void; askDelete: (name: string) => void }>(
  (set) => ({
    shown: false,
    deleting: null,
    open: () => set({ shown: true }),
    close: () => set({ shown: false, deleting: null }),
    askDelete: (name) => set({ deleting: name }),
  }),
)

/** Borrar una vista propia no tiene deshacer: se confirma antes. */
export function DeleteViewDialog() {
  const { t } = useTranslation()
  const name = useViewDialog((s) => s.deleting)
  const close = useViewDialog((s) => s.close)
  return (
    <Dialog open={name !== null} title={t('viewlet.dialog.delete_title')} onClose={close}>
      <div className="grid gap-s4">
        <p className="text-14">{t('viewlet.delete_confirm', { name: name ?? '' })}</p>
        <div className="flex justify-end gap-s2">
          <Button onClick={close}>{t('common.cancel')}</Button>
          <Button
            variant="danger"
            onClick={() => {
              const { views, active } = useViewletStore.getState()
              saveViews(views.filter((v) => v.name !== name))
              if (active?.kind === 'view' && active.view === name) void setViewlet(null)
              close()
            }}
          >
            {t('viewlet.delete_ok')}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

/** «Nueva vista»: una propiedad numérica → tamaño y color, con escala lineal o logarítmica. */
export function ViewDialog() {
  const { t } = useTranslation()
  const shown = useViewDialog((s) => s.shown)
  const close = useViewDialog((s) => s.close)
  const views = useViewletStore((s) => s.views)
  const model = useGraphStore((s) => s.engine?.model)
  const props = useMemo(() => (shown && model ? numericProperties(model) : []), [shown, model])
  const [name, setName] = useState('')
  const [property, setProperty] = useState('')
  const [scale, setScale] = useState<'linear' | 'log'>('linear')
  const [size, setSize] = useState(true)
  const [color, setColor] = useState(true)
  const prop = property || props[0] || ''
  const clean = name.trim()
  const taken = views.some((v) => v.name === clean)
  const nameError = clean.length > MAX_NAME ? t('viewlet.dialog.name_long', { max: MAX_NAME }) : taken ? t('viewlet.dialog.name_taken') : undefined
  const ok = clean.length > 0 && !nameError && prop !== '' && (size || color)
  const done = () => {
    setName('')
    setProperty('')
    setScale('linear')
    setSize(true)
    setColor(true)
    close()
  }
  return (
    <Dialog open={shown} title={t('viewlet.dialog.title')} onClose={done}>
      {props.length === 0 ? (
        <div className="grid gap-s4">
          <p className="text-14 text-ink-2">{t('viewlet.dialog.no_props')}</p>
          <div className="flex justify-end">
            <Button onClick={done}>{t('viewlet.dialog.close')}</Button>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-s4"
          onSubmit={(e) => {
            e.preventDefault()
            if (!ok) return
            const v: CustomView = { name: clean, property: prop, scale, size, color }
            saveViews([...views, v])
            void setViewlet({ kind: 'view', view: v.name })
            done()
          }}
        >
          <TextInput label={t('viewlet.dialog.name')} value={name} maxLength={MAX_NAME + 1} error={nameError} onChange={(e) => setName(e.target.value)} />
          <SelectInput label={t('viewlet.dialog.property')} value={prop} onChange={(e) => setProperty(e.target.value)}>
            {props.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </SelectInput>
          <SelectInput label={t('viewlet.dialog.scale')} hint={t('viewlet.dialog.scale_hint')} value={scale} onChange={(e) => setScale(e.target.value as 'linear' | 'log')}>
            <option value="linear">{t('viewlet.scale.linear')}</option>
            <option value="log">{t('viewlet.scale.log')}</option>
          </SelectInput>
          <fieldset className="grid gap-s2" aria-describedby={!size && !color ? 'viewlet-need-one' : undefined}>
            <legend className="mb-s1 text-13 font-medium text-ink">{t('viewlet.dialog.apply_to')}</legend>
            <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0">
              <input type="checkbox" className="accent-accent focus-visible:outline-2 focus-visible:outline-accent" checked={size} onChange={(e) => setSize(e.target.checked)} />
              {t('viewlet.dialog.size')}
            </label>
            <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0">
              <input type="checkbox" className="accent-accent focus-visible:outline-2 focus-visible:outline-accent" checked={color} onChange={(e) => setColor(e.target.checked)} />
              {t('viewlet.dialog.color')}
            </label>
            {!size && !color && <p id="viewlet-need-one" role="alert" className="text-13 text-err">{t('viewlet.dialog.need_one')}</p>}
          </fieldset>
          <div className="flex justify-end gap-s2">
            <Button onClick={done}>{t('common.cancel')}</Button>
            <Button variant="primary" type="submit" disabled={!ok}>
              {t('viewlet.dialog.create')}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}
