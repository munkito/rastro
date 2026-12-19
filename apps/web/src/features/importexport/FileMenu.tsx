import { File } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useMe } from '../auth/useAuth'
import { MenuButton, type MenuGroup } from '../analysis/MenuButton'
import { useGraphStore } from '../graph/store'
import { runExport } from './exporting'
import { useImportExport } from './store'

/** Menú «Archivo»: Importar (si se puede escribir), Exportar (analistas y administradores) e Imagen (todos). */
export function FileMenu({ graphId }: { graphId: string }) {
  const { t } = useTranslation()
  const role = useMe().data?.role
  const readOnly = useGraphStore((s) => s.readOnly)
  const set = useImportExport((s) => s.set)
  const canExport = role === 'analyst' || role === 'admin'
  const groups: MenuGroup[] = []
  if (!readOnly) {
    groups.push({
      key: 'import',
      label: t('importexport.group_import'),
      items: [{ kind: 'item', key: 'import', label: t('importexport.menu_import'), onSelect: () => set({ importOpen: true }) }],
    })
  }
  if (canExport) {
    groups.push({
      key: 'export',
      label: t('importexport.group_export'),
      items: [
        { kind: 'item', key: 'rastro', label: t('importexport.export_rastro'), onSelect: () => set({ exportOpen: true }) },
        { kind: 'item', key: 'graphml', label: t('importexport.export_graphml'), onSelect: () => void runExport(graphId, 'core.graphml') },
        { kind: 'item', key: 'csv', label: t('importexport.export_csv'), onSelect: () => void runExport(graphId, 'core.csv') },
        { kind: 'item', key: 'report', label: t('importexport.export_report'), onSelect: () => set({ reportOpen: true }) },
      ],
    })
  }
  // la imagen la saca quien ve el grafo, también un lector o un auditor (F4b-03)
  groups.push({
    key: 'image',
    label: t('importexport.group_image'),
    items: [{ kind: 'item', key: 'image', label: t('importexport.export_image'), onSelect: () => set({ imageOpen: true }) }],
  })
  return <MenuButton label={t('importexport.menu')} icon={<File size={16} strokeWidth={1.75} aria-hidden />} groups={groups} />
}
