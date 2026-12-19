import { useEffect, useMemo, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { useGraphStore } from '../graph/store'
import { type Collection } from './compute'
import {
  collectionLabel,
  openCollection,
  regroupAll,
  setThreshold,
  THRESHOLD_MAX,
  THRESHOLD_MIN,
  ungroupAll,
  ungroupSome,
  useCollections,
} from './store'

/** Miembros que se pintan a la vez; los demás se encuentran filtrando. */
const SHOWN_MAX = 200

/** Al cerrar o desagrupar del todo, el foco vuelve al lienzo (lo que abrió el panel), no al `body`. */
const focusCanvas = () => document.querySelector<HTMLElement>('[data-graph-canvas]')?.focus()

/** Panel de una colección abierta (DESIGN_SYSTEM §15d), en el hueco del detalle. */
export function CollectionPanel() {
  const { t } = useTranslation()
  const key = useCollections((s) => s.open)
  const col = useCollections((s) => (s.open ? s.byKey.get(s.open) : undefined))
  const title = useRef<HTMLHeadingElement>(null)
  // al abrir otra colección, el foco va a su título
  useEffect(() => {
    if (key) title.current?.focus()
  }, [key])
  if (!key) return null
  const close = () => {
    openCollection(null)
    focusCanvas()
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-s2 border-b border-line bg-panel-2 px-s3 py-s2">
        <h2 ref={title} tabIndex={-1} className="min-w-0 break-words text-14 font-semibold outline-none">
          {col ? collectionLabel(col) : t('collections.title')}
          <span className="block text-13 font-normal text-ink-2">{t('collections.title')}</span>
        </h2>
        <button
          type="button"
          aria-label={t('collections.close')}
          title={t('collections.close')}
          onClick={close}
          className="-my-s2 inline-flex size-11 shrink-0 items-center justify-center rounded-md hover:bg-panel focus-visible:outline-2 focus-visible:outline-accent"
        >
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      <div className="grid min-h-0 flex-1 content-start gap-s4 overflow-y-auto p-s3">
        {!col ? (
          <p role="status" className="text-ink-2">
            {t('collections.gone')}
          </p>
        ) : (
          <Members key={col.key} col={col} focusTitle={() => title.current?.focus()} />
        )}
        <Threshold />
      </div>
    </div>
  )
}

function Members({ col, focusTitle }: { col: Collection; focusTitle: () => void }) {
  const { t, i18n } = useTranslation()
  const model = useGraphStore((s) => s.engine?.model)
  const types = useGraphStore((s) => s.types)
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const members = useMemo(() => {
    if (!model) return []
    const needle = q.trim().toLowerCase()
    return col.members
      .map((id) => ({ id, value: model.entities.get(id)?.value ?? id }))
      .filter((m) => !needle || m.value.toLowerCase().includes(needle))
      .sort((a, b) => a.value.localeCompare(b.value, i18n.language, { numeric: true }))
  }, [col, model, q, i18n.language])
  // lo marcado que ya no es miembro (la colección se recalculó) no cuenta
  const live = [...picked].filter((id) => col.members.includes(id))
  const ty = types[col.type]
  const typeName = (i18n.language.startsWith('en') ? ty?.display_name_en : ty?.display_name) ?? col.type
  const shown = members.slice(0, SHOWN_MAX)
  const toggle = (id: string) => setPicked((p) => (p.has(id) ? (p.delete(id), new Set(p)) : new Set(p).add(id)))
  const allShown = shown.length > 0 && shown.every((m) => picked.has(m.id))
  return (
    <>
      <p className="text-14 text-ink-2">{t('collections.summary', { count: col.members.length, type: typeName })}</p>
      <div className="grid gap-s2">
        <div>
          <Button
            variant="primary"
            onClick={() => {
              ungroupAll(col.key)
              focusCanvas()
            }}
          >
            {t('collections.ungroup_all')}
          </Button>
        </div>
        <div className="grid gap-s1">
          <div>
            <Button
              onClick={() => {
                // seleccionadas, salen de la colección: el panel deja paso al detalle de la selección
                useGraphStore.getState().select(col.members)
                openCollection(null)
                focusCanvas()
              }}
            >
              {t('collections.select_all')}
            </Button>
          </div>
          <p className="text-13 text-ink-2">{t('collections.select_all_hint')}</p>
        </div>
      </div>
      <section className="grid gap-s2" aria-labelledby="col-members">
        <h3 id="col-members" className="text-13 font-semibold text-ink-2">
          {t('collections.members')}
        </h3>
        <TextInput label={t('collections.filter')} type="search" value={q} onChange={(e) => setQ(e.target.value)} />
        <p role="status" className="text-13 text-ink-2">
          {members.length === 0
            ? t('collections.no_match', { q: q.trim() })
            : q.trim()
              ? t('collections.matching', { count: members.length, total: col.members.length })
              : null}
        </p>
        {shown.length > 0 && (
          <div>
            <Button variant="ghost" onClick={() => setPicked(allShown ? new Set() : new Set([...picked, ...shown.map((m) => m.id)]))}>
              {allShown ? t('collections.unpick_shown') : t('collections.pick_shown', { count: shown.length })}
            </Button>
          </div>
        )}
        <ul className="grid">
          {shown.map((m) => (
            <li key={m.id}>
              <label className="flex min-h-[44px] items-center gap-s2 rounded-sm px-s1 hover:bg-panel-2">
                <input type="checkbox" className="size-4 accent-accent" checked={picked.has(m.id)} onChange={() => toggle(m.id)} />
                <span className="min-w-0 break-all font-mono text-13">{m.value}</span>
              </label>
            </li>
          ))}
        </ul>
        {members.length > shown.length && (
          <p className="text-13 text-ink-2">{t('collections.more', { count: members.length - shown.length })}</p>
        )}
        <div>
          <Button
            disabled={live.length === 0}
            onClick={() => {
              ungroupSome(live)
              setPicked(new Set())
              focusTitle()
            }}
          >
            {t('collections.ungroup_some', { count: live.length })}
          </Button>
        </div>
      </section>
    </>
  )
}

function Threshold() {
  const { t } = useTranslation()
  const threshold = useCollections((s) => s.threshold)
  const ungrouped = useCollections((s) => s.ungrouped)
  const [thr, setThr] = useState(String(threshold))
  const [bad, setBad] = useState(false)
  useEffect(() => setThr(String(threshold)), [threshold])
  const apply = () => {
    const n = Number(thr)
    if (thr.trim() === '' || !Number.isInteger(n) || n < THRESHOLD_MIN || n > THRESHOLD_MAX) return setBad(true)
    setBad(false)
    if (n !== threshold) setThreshold(n)
  }
  return (
    <details className="border-t border-line pt-s3">
      <summary className="flex min-h-[44px] cursor-pointer items-center text-13 font-semibold text-ink-2 pointer-fine:min-h-8">
        {t('collections.settings')}
      </summary>
      <form
        noValidate
        className="mt-s2 grid gap-s2"
        onSubmit={(e) => {
          e.preventDefault()
          apply()
        }}
      >
        <p className="text-13 text-ink-2">{t('collections.threshold_hint')}</p>
        <div className="flex items-end gap-s2">
          <div className="w-32">
            <TextInput
              label={t('collections.threshold')}
              type="number"
              inputMode="numeric"
              min={THRESHOLD_MIN}
              max={THRESHOLD_MAX}
              value={thr}
              error={bad ? t('collections.threshold_bad', { min: THRESHOLD_MIN, max: THRESHOLD_MAX }) : undefined}
              onChange={(e) => {
                setBad(false)
                setThr(e.target.value)
              }}
            />
          </div>
          <Button type="submit">{t('collections.apply')}</Button>
        </div>
        {ungrouped.length > 0 && (
          <div>
            <Button variant="ghost" onClick={regroupAll}>
              {t('collections.regroup', { count: ungrouped.length })}
            </Button>
          </div>
        )}
      </form>
    </details>
  )
}
