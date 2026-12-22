import './texts'
import { useTranslation } from 'react-i18next'

/** Instrucciones de conexión (F7-PLAN §1.2). El token se pone en las órdenes solo si se acaba de crear. */
export function ConnectHelp({ token }: { token?: string }) {
  const { t } = useTranslation()
  const value = token ?? t('agents.tokens.connect_placeholder')
  const host = typeof window === 'undefined' ? 'https://localhost' : window.location.origin
  const code = `claude mcp add --transport http rastro ${host}/mcp \\\n  --header "Authorization: Bearer ${value}"`
  const desktop = JSON.stringify(
    { mcpServers: { rastro: { command: 'npx', args: ['mcp-remote', `${host}/mcp`, '--header', 'Authorization: Bearer ${RASTRO_TOKEN}'], env: { RASTRO_TOKEN: value } } } },
    null,
    2,
  )
  const pre = 'mt-s1 overflow-x-auto whitespace-pre rounded-sm border border-line bg-panel-2 p-s2 font-mono text-13'
  return (
    <details className="text-13 text-ink-2">
      <summary className="inline-flex min-h-[44px] cursor-pointer items-center text-ink underline pointer-fine:min-h-6">{t('agents.tokens.connect')}</summary>
      <div className="mt-s1 flex flex-col gap-s2">
        <p>{t('agents.tokens.case_scope')}</p>
        <p className="font-medium text-ink">{t('agents.tokens.connect_code')}</p>
        <pre tabIndex={0} aria-label={t('agents.tokens.connect_code')} className={pre}>
          {code}
        </pre>
        <p className="font-medium text-ink">{t('agents.tokens.connect_desktop')}</p>
        <pre tabIndex={0} aria-label={t('agents.tokens.connect_desktop')} className={pre}>
          {desktop}
        </pre>
        <p>{t('agents.tokens.connect_ca')}</p>
      </div>
    </details>
  )
}
