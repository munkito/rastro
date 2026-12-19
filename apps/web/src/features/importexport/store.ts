import { create } from 'zustand'

/** Diálogos y estado de la exportación de la página del grafo (los abre el menú «Archivo»). */
interface ImportExportState {
  importOpen: boolean
  exportOpen: boolean
  imageOpen: boolean
  reportOpen: boolean
  exporting: boolean
  /** Qué se está preparando, si no es una exportación (p. ej. un informe). */
  exportLabel: string | null
  exportError: unknown
  /** Nombre del último fichero descargado, para el aviso. */
  exportDone: string | null
  set(p: Partial<Omit<ImportExportState, 'set'>>): void
}

export const useImportExport = create<ImportExportState>((set) => ({
  importOpen: false,
  exportOpen: false,
  imageOpen: false,
  reportOpen: false,
  exporting: false,
  exportLabel: null,
  exportError: null,
  exportDone: null,
  set: (p) => set(p),
}))
