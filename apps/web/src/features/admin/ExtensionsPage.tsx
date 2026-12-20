import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { Page } from '@/ui/Page'
import { Tabs } from '@/ui/Tabs'
import { PackagesPanel } from './PackagesPanel'
import { RemoteServersPanel } from './RemoteServersPanel'

type Tab = 'servers' | 'packages'

/** Administración de extensiones (F6 · E6): servidores remotos y paquetes instalables. La pestaña va en `?tab=`. */
export function ExtensionsPage() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const tab: Tab = params.get('tab') === 'packages' ? 'packages' : 'servers'
  return (
    <Page title={t('remote.page_title')}>
      <Tabs
        label={t('remote.tabs')}
        value={tab}
        onChange={(v) => setParams(v === 'servers' ? {} : { tab: v }, { replace: true })}
        tabs={[
          { id: 'servers', label: t('remote.tab_servers') },
          { id: 'packages', label: t('remote.tab_packages') },
        ]}
      >
        {tab === 'servers' ? <RemoteServersPanel /> : <PackagesPanel />}
      </Tabs>
    </Page>
  )
}
