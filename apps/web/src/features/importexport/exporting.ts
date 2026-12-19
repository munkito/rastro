import { fetchExport, saveBlob } from './api'
import { useImportExport } from './store'
import type { ExportFormat } from './types'

/** Descarga el grafo en el formato dado; el estado (preparando, listo o error) vive en el store para el aviso. */
export async function runExport(graphId: string, format: ExportFormat, evidences = false): Promise<void> {
  const set = useImportExport.getState().set
  set({ exporting: true, exportError: null, exportDone: null })
  try {
    const { blob, filename } = await fetchExport(graphId, format, evidences)
    saveBlob(blob, filename)
    set({ exporting: false, exportDone: filename })
  } catch (exportError) {
    set({ exporting: false, exportError })
  }
}
