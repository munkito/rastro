import { create } from 'zustand'

/** Diálogos y estado de la exportación de la página del grafo (los abre el menú «Archivo»). */
interface ImportExportState {
  importOpen: boolean
  exportOpen: boolean
  imageOpen: boolean
  exporting: boolean
  exportError: unknown
  /** Nombre del último fichero descargado, para el aviso. */
  exportDone: string | null
  set(p: Partial<Omit<ImportExportState, 'set'>>): void
}

export const useImportExport = create<ImportExportState>((set) => ({
  importOpen: false,
  exportOpen: false,
  imageOpen: false,
  exporting: false,
  exportError: null,
  exportDone: null,
  set: (p) => set(p),
}))
