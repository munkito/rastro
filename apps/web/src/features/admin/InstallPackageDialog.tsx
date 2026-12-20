import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { RadioGroup } from '@/ui/RadioGroup'
import { ApiError } from '@/lib/api'
import { useAction } from '@/lib/useAction'
import { installFromUrl, installUpload, PACKAGES_KEY } from './packagesApi'
import type { Terms } from './packagesApi'
import { SERVERS_KEY } from './remoteApi'
import { errorInfo, remoteErrorText } from './remoteErrors'
import { urlProblem } from './RemoteServerDialog'

type Mode = 'upload' | 'url'

/** Términos del 422 `terms_not_accepted`, con la forma defensiva (el servidor puede omitir campos). */
export function termsOf(data: Record<string, unknown>): Terms {
  const raw = (typeof data.terms === 'object' && data.terms !== null ? data.terms : {}) as Record<string, unknown>
  const sources = Array.isArray(raw.sources) ? raw.sources : []
  return {
    disclaimer: typeof raw.disclaimer === 'string' ? raw.disclaimer : null,
    sources: sources
      .filter((s): s is Record<string, unknown> => typeof s === 'object' && s !== null)
      .map((s) => ({ id: String(s.id ?? ''), license: typeof s.license === 'string' ? s.license : null, docs_url: typeof s.docs_url === 'string' ? s.docs_url : null })),
  }
}

const fileCls =
  'block w-full min-h-[44px] rounded-sm border border-line-strong bg-panel text-14 file:mr-s3 file:min-h-[44px] file:cursor-pointer file:border-0 file:bg-panel-2 file:px-s3 file:text-14 file:text-ink pointer-fine:min-h-8 pointer-fine:file:min-h-8'

/** Instalar un paquete: `.zip` (con `.sig` opcional) o URL (con URL de firma opcional). */
export function InstallPackageDialog({ onClose, onInstalled }: { onClose: () => void; onInstalled: (name: string) => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [mode, setMode] = useState<Mode>('upload')
  const [file, setFile] = useState<File | null>(null)
  const [sig, setSig] = useState<File | null>(null)
  const [url, setUrl] = useState('')
  const [sigUrl, setSigUrl] = useState('')
  const [unsigned, setUnsigned] = useState(false)
  const [terms, setTerms] = useState<Terms | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [errs, setErrs] = useState<{ file?: string; url?: string; sigUrl?: string; terms?: string }>({})
  const fileRef = useRef<HTMLInputElement>(null)
  const install = useAction(async () => {
    const flags = { accept_terms: accepted, allow_unsigned: unsigned }
    return mode === 'upload' ? installUpload(file!, sig, flags) : installFromUrl(url.trim(), sigUrl.trim(), flags)
  })

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    install.reset()
    const found: typeof errs = {}
    if (mode === 'upload' && !file) found.file = t('packages.install.file_required')
    if (mode === 'url') {
      const up = urlProblem(url)
      if (up) found.url = t(up === 'required' ? 'packages.install.url_required' : 'remote.form.url_invalid')
      if (sigUrl.trim() && urlProblem(sigUrl)) found.sigUrl = t('remote.form.url_invalid')
    }
    if (terms && !accepted) found.terms = t('packages.install.terms_required')
    setErrs(found)
    if (Object.keys(found).length > 0) return
    const r = await install.run()
    if (r.ok) {
      void qc.invalidateQueries({ queryKey: PACKAGES_KEY })
      void qc.invalidateQueries({ queryKey: SERVERS_KEY })
      onInstalled(r.value.name)
      onClose()
    }
  }
  // El 422 con términos no es un fallo: se muestran y se espera «Acepto los términos» para reintentar.
  const err = install.error
  const info = errorInfo(err)
  const needTerms = err instanceof ApiError && err.code === 'terms_not_accepted'
  useEffect(() => {
    if (err instanceof ApiError && err.code === 'terms_not_accepted') setTerms(termsOf(errorInfo(err).data))
  }, [err])
  const problems = [info.data.problems, info.data.types].flatMap((x) => (Array.isArray(x) ? x.map(String) : []))

  return (
    <Dialog open wide title={t('packages.install.title')} onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-s3">
        <RadioGroup
          legend={t('packages.install.source')}
          name="pkg-mode"
          value={mode}
          inline
          onChange={(m) => {
            setMode(m)
            setErrs({})
          }}
          options={[
            { v: 'upload', label: t('packages.install.mode_upload') },
            { v: 'url', label: t('packages.install.mode_url') },
          ]}
        />
        {mode === 'upload' ? (
          <>
            <div className="flex flex-col gap-s1">
              <label htmlFor="pkg-file" className="text-13 font-medium">
                {t('packages.install.file')}
                <span aria-hidden className="text-err">{' *'}</span>
              </label>
              <input
                id="pkg-file"
                ref={fileRef}
                type="file"
                accept=".zip,application/zip"
                aria-invalid={errs.file ? true : undefined}
                aria-describedby={errs.file ? 'pkg-file-err' : undefined}
                className={fileCls}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
              {errs.file && (
                <p id="pkg-file-err" className="text-13 text-err">
                  {errs.file}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-s1">
              <label htmlFor="pkg-sig" className="text-13 font-medium">
                {t('packages.install.sig')}
              </label>
              <input id="pkg-sig" type="file" accept=".sig" className={fileCls} onChange={(e) => setSig(e.target.files?.[0] ?? null)} />
              <p className="text-12 text-ink-2">{t('packages.install.sig_hint')}</p>
            </div>
          </>
        ) : (
          <>
            <TextInput label={t('packages.install.url')} hint={t('packages.install.url_hint')} error={errs.url} required type="url" spellCheck={false} className="font-mono" value={url} onChange={(e) => setUrl(e.target.value)} />
            <TextInput label={t('packages.install.sig_url')} hint={t('packages.install.sig_hint')} error={errs.sigUrl} type="url" spellCheck={false} className="font-mono" value={sigUrl} onChange={(e) => setSigUrl(e.target.value)} />
          </>
        )}
        <div className="rounded-md border border-line p-s3">
          <label className="flex min-h-[44px] items-center gap-s2 text-14 font-medium pointer-fine:min-h-8">
            <input type="checkbox" checked={unsigned} onChange={(e) => setUnsigned(e.target.checked)} aria-describedby="pkg-unsigned-warn" className="h-4 w-4 accent-[var(--accent)]" />
            {t('packages.install.unsigned')}
          </label>
          <p id="pkg-unsigned-warn" className="mt-s1 flex items-start gap-s1 text-13 text-warn">
            <TriangleAlert size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
            <span>{t('packages.install.unsigned_warn')}</span>
          </p>
        </div>
        {terms && (
          <section aria-labelledby="pkg-terms" className="rounded-md border border-warn p-s3">
            <h3 id="pkg-terms" className="mb-s2 text-14 font-semibold">
              {t('packages.install.terms_title')}
            </h3>
            {terms.disclaimer && <p className="mb-s2 whitespace-pre-line text-14">{terms.disclaimer}</p>}
            {terms.sources.length > 0 && (
              <ul className="mb-s2 list-disc pl-s4 text-13">
                {terms.sources.map((s) => (
                  <li key={s.id}>
                    <span className="font-mono">{s.id}</span>
                    {s.license && ` · ${t('packages.install.license', { license: s.license })}`}
                    {s.docs_url && (
                      <>
                        {' · '}
                        <a href={s.docs_url} target="_blank" rel="noopener noreferrer nofollow" className="text-accent underline">
                          {t('packages.install.docs')}
                          {' '}
                          <span className="sr-only">{s.id}</span>
                        </a>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <label className="flex min-h-[44px] items-center gap-s2 text-14 font-medium pointer-fine:min-h-8">
              <input
                type="checkbox"
                checked={accepted}
                aria-invalid={errs.terms ? true : undefined}
                aria-describedby={errs.terms ? 'pkg-terms-err' : undefined}
                onChange={(e) => setAccepted(e.target.checked)}
                className="h-4 w-4 accent-[var(--accent)]"
              />
              {t('packages.install.accept')}
            </label>
            {errs.terms && (
              <p id="pkg-terms-err" className="text-13 text-err">
                {errs.terms}
              </p>
            )}
            <p className="mt-s1 text-12 text-ink-2">{t('packages.install.terms_audit')}</p>
          </section>
        )}
        {err && !needTerms ? (
          <Alert>
            <p>{remoteErrorText(t, err)}</p>
            {info.detail === 'signature_required' && <p className="text-13">{t('packages.install.signature_help')}</p>}
            {info.info.map((i) => (
              <p key={i} className="text-13">
                {i}
              </p>
            ))}
            {problems.length > 0 && (
              <ul className="list-disc pl-s4 text-13">
                {problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            )}
          </Alert>
        ) : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={onClose}>
            {t('remote.cancel')}
          </Button>
          <Button type="submit" variant="primary" loading={install.pending}>
            {t('packages.install.action')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
