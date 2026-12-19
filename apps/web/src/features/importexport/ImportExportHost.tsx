import { ExportDialog } from './ExportDialog'
import { ExportStatus } from './ExportStatus'
import { runExport } from './exporting'
import { ImportDialog } from './ImportDialog'
import { useImportExport } from './store'
import { applyImportToOpenGraph } from './undoEntry'

/** Diálogos de importar y exportar de la página del grafo, abiertos desde el menú «Archivo». */
export function ImportExportHost({ graphId }: { graphId: string }) {
  const { importOpen, exportOpen, set } = useImportExport()
  return (
    <>
      <ImportDialog open={importOpen} graphId={graphId} onClose={() => set({ importOpen: false })} onFinished={applyImportToOpenGraph} />
      <ExportDialog open={exportOpen} onClose={() => set({ exportOpen: false })} onExport={(ev) => void runExport(graphId, 'core.rastro', ev)} />
      <ExportStatus />
    </>
  )
}
