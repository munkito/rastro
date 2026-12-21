import './texts'
import { useEffect, useId, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CheckCircle2, Copy, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { canCreateCase, useMe } from '@/features/auth/useAuth'
import { ApiError } from '@/lib/api'
import type { MachineProblem } from '@/lib/catalog.generated'
import { machineErrorText } from './errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Page } from '@/ui/Page'
import { createMachine, duplicateMachine, getMachine, updateMachine } from './api'
import type { MachineDetail } from './api'
import { CodeEditor } from './CodeEditor'
import type { CodeEditorApi } from './CodeEditor'
import { machineName, MACHINES_KEY } from './MachinesPage'
import { useLiveValidation } from './useLiveValidation'

/** Plantilla de una machine nueva: un ejemplo que valida con los transforms de `core`. */
export const TEMPLATE = `display_name: Mi machine
description: Resuelve un dominio y marca sus IP públicas.
input: rastro.Domain
steps:
  - run: core.dns.domain_to_ipv4
  - filter:
      where: entity.ip_scope == 'public'
  - bookmark: blue
`

/** Editor de una machine (`/machines/new` o `/machines/:ref`), DESIGN_SYSTEM §17.2. */
export function MachineEditor() {
  const { ref = 'new' } = useParams()
  const isNew = ref === 'new'
  const q = useQuery({ queryKey: ['machine', ref], queryFn: () => getMachine(ref), enabled: !isNew })
  const me = useMe()
  const { t } = useTranslation()
  // sin saber el rol no se sabe si se puede editar: se espera a la sesión y al detalle
  if ((!isNew && !q.data) || me.isPending) {
    return (
      <Page title={t('machines.title')}>
        {q.error ? <Alert>{machineErrorText(t, q.error)}</Alert> : <p role="status" className="text-14 text-ink-2">{t('common.loading')}</p>}
      </Page>
    )
  }
  return <EditorBody key={`${ref}:${q.data?.version ?? ''}`} detail={q.data ?? null} onReload={() => void q.refetch()} />
}

function EditorBody({ detail, onReload }: { detail: MachineDetail | null; onReload: () => void }) {
  const { t, i18n } = useTranslation()
  const nav = useNavigate()
  const qc = useQueryClient()
  const canWrite = canCreateCase(useMe().data?.role)
  const readOnly = detail ? !detail.editable : !canWrite
  const [yaml, setYaml] = useState(detail?.yaml ?? TEMPLATE)
  const [saved, setSaved] = useState(detail?.yaml ?? null)
  const [serverProblems, setServerProblems] = useState<MachineProblem[] | null>(null)
  const [leaving, setLeaving] = useState(false)
  const [okMsg, setOkMsg] = useState(false)
  const editor = useRef<CodeEditorApi>(null)
  const helpId = useId()
  const live = useLiveValidation(yaml, !readOnly)
  const dirty = !readOnly && yaml !== (saved ?? TEMPLATE)

  // la validación nueva manda sobre los problemas que devolvió el último intento de guardar
  useEffect(() => setServerProblems(null), [yaml])

  const result = live.phase === 'done' ? live.result : live.phase === 'idle' ? null : live.last
  const problems = serverProblems ?? (readOnly ? (detail?.problems ?? []) : (result?.problems ?? []))
  // hasta la primera respuesta no se dice «Sin problemas»
  const validating = !readOnly && (live.phase === 'validating' || live.phase === 'idle')
  const canSave = !readOnly && live.phase === 'done' && live.result.valid && !serverProblems?.length

  const save = useMutation({
    mutationFn: () => (detail ? updateMachine(detail.ref, yaml, detail.version ?? 0) : createMachine(yaml)),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: MACHINES_KEY })
      qc.setQueryData(['machine', d.ref], d)
      setSaved(yaml)
      setOkMsg(true)
      if (!detail) nav(`/machines/${encodeURIComponent(d.ref)}`, { replace: true })
    },
    onError: (e) => {
      const ps = e instanceof ApiError ? (e.data as { problems?: MachineProblem[] } | undefined)?.problems : undefined
      if (Array.isArray(ps)) setServerProblems(ps)
    },
  })
  const dup = useMutation({
    mutationFn: () => duplicateMachine(detail!.ref),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: MACHINES_KEY })
      nav(`/machines/${encodeURIComponent(d.ref)}`)
    },
  })
  useEffect(() => {
    if (dirty) setOkMsg(false)
  }, [dirty])
  // con cambios sin guardar, cerrar o recargar la pestaña pide confirmación (el router no admite bloquear la navegación interna: ahí avisa «Volver»)
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const back = () => (dirty ? setLeaving(true) : nav('/machines'))
  const saveError = save.error instanceof ApiError ? save.error : null
  const title = detail ? machineName(detail, i18n.language) : t('machines.editor.title_new')

  return (
    <Page
      title={title}
      actions={
        <div className="flex flex-wrap items-center gap-s2">
          <Button variant="ghost" onClick={back}>
            <ArrowLeft size={16} strokeWidth={1.75} aria-hidden />
            {t('machines.editor.back')}
          </Button>
          {!readOnly && (
            <Button variant="primary" loading={save.isPending} disabled={!canSave} onClick={() => save.mutate()}>
              {t('machines.editor.save')}
            </Button>
          )}
        </div>
      }
    >
      {leaving && (
        <div role="alert" className="mb-s4 flex flex-wrap items-center gap-s2 rounded-md border border-warn px-s3 py-s2 text-14">
          <TriangleAlert size={16} strokeWidth={1.75} aria-hidden className="text-warn" />
          <span className="flex-1">{t('machines.editor.dirty_title')}</span>
          <Button onClick={() => setLeaving(false)}>{t('machines.editor.keep')}</Button>
          <Button variant="ghost" className="text-err" onClick={() => nav('/machines')}>
            {t('machines.editor.discard')}
          </Button>
        </div>
      )}
      {readOnly && detail && (
        <div className="mb-s4 flex flex-wrap items-center gap-s3">
          <p className="text-14 text-ink-2">{t('machines.editor.readonly')}</p>
          {canWrite && (
            <Button loading={dup.isPending} onClick={() => dup.mutate()}>
              <Copy size={16} strokeWidth={1.75} aria-hidden />
              {t('machines.editor.duplicate_to_edit')}
            </Button>
          )}
        </div>
      )}
      {dup.error ? <Alert className="mb-s4">{machineErrorText(t, dup.error)}</Alert> : null}
      {saveError?.code === 'version_conflict' && (
        <Alert className="mb-s4">
          <span className="mr-s2">{t('machines.editor.conflict')}</span>
          <Button variant="secondary" onClick={onReload}>
            {t('machines.editor.reload')}
          </Button>
        </Alert>
      )}
      {saveError && saveError.code !== 'version_conflict' && (
        <Alert className="mb-s4">
          {saveError.code === 'machine_invalid' ? t('machines.editor.invalid') : saveError.code === 'quota_exceeded' ? t('machines.editor.quota') : machineErrorText(t, saveError)}
        </Alert>
      )}
      {okMsg && <Alert kind="ok" className="mb-s4">{t('machines.editor.saved')}</Alert>}
      <div className="grid min-w-0 gap-s4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0">
          <CodeEditor ref={editor} value={yaml} readOnly={readOnly} label={t('machines.editor.label')} describedBy={helpId} problems={problems} onChange={setYaml} />
          <p id={helpId} className="mt-s2 text-13 text-ink-2">
            {t('machines.editor.help')}
          </p>
        </div>
        <section aria-labelledby={`${helpId}-p`} className="min-w-0">
          <h2 id={`${helpId}-p`} className="mb-s2 text-14 font-semibold">
            {t('machines.editor.problems')}
          </h2>
          <ValidationStatus validating={validating} failed={live.phase === 'error'} count={problems.length} />
          {problems.length > 0 && (
            <ul role="list" className="mt-s2 flex flex-col gap-s1">
              {problems.map((p, i) => (
                <li key={`${p.path}:${p.line}:${p.col}:${i}`}>
                  <button
                    type="button"
                    onClick={() => editor.current?.goTo(p.line, p.col)}
                    className="min-h-[44px] w-full rounded-sm px-s2 py-s1 text-left text-13 hover:bg-panel-2 pointer-fine:min-h-0"
                  >
                    <span className="text-err">{t('machines.editor.problem_at', { line: p.line, col: p.col, message: p.message })}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {!readOnly && result?.valid && !result.available && <p className="mt-s2 text-13 text-warn">{t('machines.editor.unavailable_note')}</p>}
        </section>
      </div>
    </Page>
  )
}

function ValidationStatus({ validating, failed, count }: { validating: boolean; failed: boolean; count: number }) {
  const { t } = useTranslation()
  return (
    <p role="status" className="flex items-center gap-s1 text-13">
      {validating ? (
        <span className="text-ink-2">{t('machines.editor.validating')}</span>
      ) : failed ? (
        <span className="text-warn">{t('machines.editor.validate_error')}</span>
      ) : count === 0 ? (
        <span className="inline-flex items-center gap-s1 text-ok">
          <CheckCircle2 size={16} strokeWidth={1.75} aria-hidden />
          {t('machines.editor.valid')}
        </span>
      ) : (
        <span className="inline-flex items-center gap-s1 text-err">
          <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />
          {t('machines.editor.problems_count', { count })}
        </span>
      )}
    </p>
  )
}
