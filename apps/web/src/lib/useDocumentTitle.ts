import { useEffect } from 'react'

export const APP_TITLE = 'Rastro'

/** Pone `<título> · Rastro` en la pestaña mientras la pantalla está montada. */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE
  }, [title])
}
