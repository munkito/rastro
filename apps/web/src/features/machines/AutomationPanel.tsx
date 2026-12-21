import './automationTexts'
import { useState } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Tabs } from '@/ui/Tabs'
import { SchedulesPanel } from './SchedulesPanel'
import { TriggersPanel } from './TriggersPanel'

type Tab = 'triggers' | 'schedules'

/** Panel derecho «Automatización» del grafo (DESIGN_SYSTEM §17.2): triggers y programaciones. En modo lectura se ve, sin controles. */
export default function AutomationPanel({ graphId, readOnly, onClose }: { graphId: string; readOnly: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const [tab, setTab] = useState<Tab>('triggers')
  return (
    <section aria-labelledby="automation-title" className="flex h-full flex-col">
      <header className="flex min-h-9 shrink-0 items-center gap-s2 border-b border-line bg-panel-2 px-s3">
        <h2 id="automation-title" className="flex-1 text-14 font-semibold">
          {t('automation.title')}
        </h2>
        <button type="button" aria-label={t('automation.close')} onClick={onClose} className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md hover:bg-panel pointer-fine:h-7 pointer-fine:min-h-0 pointer-fine:min-w-7">
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-s3">
        <Tabs
          label={t('automation.tabs')}
          value={tab}
          onChange={setTab}
          tabs={[
            { id: 'triggers', label: t('automation.tab_triggers') },
            { id: 'schedules', label: t('automation.tab_schedules') },
          ]}
        >
          {tab === 'triggers' ? <TriggersPanel graphId={graphId} readOnly={readOnly} /> : <SchedulesPanel graphId={graphId} readOnly={readOnly} />}
        </Tabs>
      </div>
    </section>
  )
}
