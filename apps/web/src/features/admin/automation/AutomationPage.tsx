import '@/features/machines/automationTexts'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { Page } from '@/ui/Page'
import { Tabs } from '@/ui/Tabs'
import { LimitsPanel } from './LimitsPanel'
import { WebhooksPanel } from './WebhooksPanel'

type Tab = 'limits' | 'webhooks'

/** Administración › Automatización (F5 · E8, solo `admin`): límites de triggers y programaciones, y webhooks de aviso. La pestaña va en `?tab=`. */
export function AutomationPage() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const tab: Tab = params.get('tab') === 'webhooks' ? 'webhooks' : 'limits'
  return (
    <Page title={t('automation.page_title')}>
      <Tabs
        label={t('automation.admin_tabs')}
        value={tab}
        onChange={(v) => setParams(v === 'limits' ? {} : { tab: v }, { replace: true })}
        tabs={[
          { id: 'limits', label: t('automation.tab_limits') },
          { id: 'webhooks', label: t('automation.tab_webhooks') },
        ]}
      >
        {tab === 'limits' ? <LimitsPanel /> : <WebhooksPanel />}
      </Tabs>
    </Page>
  )
}
