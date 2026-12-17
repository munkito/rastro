import { useState } from 'react'

/** Borrador local de un campo: se reinicia cuando el valor externo cambia (otra selección, deshacer…). */
export function useDraft<T>(external: T) {
  const [draft, setDraft] = useState(external)
  const [seen, setSeen] = useState(external)
  if (seen !== external) {
    setSeen(external)
    setDraft(external)
  }
  return [draft, setDraft] as const
}
