import { useTranslation } from 'react-i18next'
import { useCatalog } from '../graph/catalog'
import { useGraphStore } from '../graph/store'
import { ReportDialog } from '../reports/ReportDialog'
import { runReport } from '../reports/runReport'
import { runImageExport, visibleCount } from '../imageexport/exportImage'
import { ImageDialog } from '../imageexport/ImageDialog'
import { ExportDialog } from './ExportDialog'
import { ExportStatus } from './ExportStatus'
import { runExport } from './exporting'
import { ImportDialog } from './ImportDialog'
import { useImportExport } from './store'
import { applyImportToOpenGraph } from './undoEntry'

/** Diálogos de importar, exportar, imagen e informe de la página del grafo, abiertos desde el menú «Archivo». */
export function ImportExportHost({ graphId }: { graphId: string }) {
  const { importOpen, exportOpen, imageOpen, reportOpen, set } = useImportExport()
  const selection = useGraphStore((s) => s.selection)
  const total = useGraphStore((s) => s.entityCount)
  const { t, i18n } = useTranslation()
  const types = useCatalog().data?.types ?? []
  return (
    <>
      <ImportDialog open={importOpen} graphId={graphId} onClose={() => set({ importOpen: false })} onFinished={applyImportToOpenGraph} />
      <ExportDialog open={exportOpen} onClose={() => set({ exportOpen: false })} onExport={(ev) => void runExport(graphId, 'core.rastro', ev)} />
      <ImageDialog
        open={imageOpen}
        visible={imageOpen ? visibleCount() : 0}
        onClose={() => set({ imageOpen: false })}
        onExport={(o) => void runImageExport(graphId, o, { types, lang: i18n.language, t })}
      />
      <ReportDialog
        open={reportOpen}
        selected={selection.length}
        total={total}
        onClose={() => set({ reportOpen: false })}
        onGenerate={(o) => void runReport(graphId, o, { selection, types, t })}
      />
      <ExportStatus />
    </>
  )
}
