import './texts'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { safeText } from '@/lib/safeText'

/** Aviso de que un texto del agente traía caracteres ocultos (DESIGN_SYSTEM §18). */
export function HiddenCharsChip() {
  const { t } = useTranslation()
  return (
    <span title={t('agents.requests.hidden_chars_hint')} className="ml-s1 inline-flex items-center gap-s1 rounded-sm border border-warn px-s2 py-px align-middle font-sans text-12 font-medium text-warn">
      <TriangleAlert size={12} strokeWidth={2} aria-hidden className="shrink-0" />
      {t('agents.requests.hidden_chars')}
    </span>
  )
}

/**
 * Texto escrito por el agente, a prueba de disfraces: los caracteres de control, bidi y de ancho cero salen escritos
 * como `<U+202E>`, el texto va en un contenedor LTR aislado y, si había alguno, un aviso lo dice.
 */
export function SafeValue({ value, multiline, className }: { value: unknown; multiline?: boolean; className?: string }) {
  const { text, hidden } = safeText(value, { multiline })
  return (
    <>
      <span dir="ltr" style={{ unicodeBidi: 'isolate' }} className={className}>
        {text}
      </span>
      {hidden && <HiddenCharsChip />}
    </>
  )
}
