import { Footprints, Lock, Mail, ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { TransformInfo } from './api'

/** Heredado: no declara ninguno de los tipos seleccionados, solo un tipo base suyo. */
export const isInherited = (t: TransformInfo) => t.applies_to.every((ty) => !t.inputs.includes(ty))

const chip = 'inline-flex shrink-0 items-center gap-s1 rounded-sm border border-line px-s1 text-12'

/**
 * Marcas de un transform en el menú (F6): «deja rastro», «necesita clave», «datos personales» y «heredado». Cada
 * icono lleva nombre accesible (texto solo para lectores de pantalla) y tooltip, y la leyenda del pie del menú
 * explica las mismas (`TransformLegend`).
 */
export function TransformMarks({ tr }: { tr: TransformInfo }) {
  const { t } = useTranslation()
  return (
    <>
      {tr.active && (
        <span className={`${chip} text-warn`} title={t('transforms.active')}>
          <Footprints size={14} strokeWidth={1.75} aria-hidden />
          <span aria-hidden>{t('transforms.active_chip')}</span>
          <span className="sr-only">{t('transforms.active')}</span>
        </span>
      )}
      {isInherited(tr) && (
        <span className={`${chip} text-ink-2`} title={t('transforms.legend.inherited')}>
          <span aria-hidden>{t('transforms.inherited')}</span>
          <span className="sr-only">{t('transforms.legend.inherited')}</span>
        </span>
      )}
      {tr.requires_api_key && (
        <span className="shrink-0 text-ink-2" title={t('transforms.needs_key')}>
          <Lock size={16} strokeWidth={1.75} aria-hidden />
          <span className="sr-only">{t('transforms.needs_key')}</span>
        </span>
      )}
      {tr.contact_email_required && tr.contact_email_missing && (
        <span className="shrink-0 text-warn" title={t('transforms.contact_email_missing')}>
          <Mail size={16} strokeWidth={1.75} aria-hidden />
          <span className="sr-only">{t('transforms.contact_email_missing')}</span>
        </span>
      )}
      {tr.personal_data && (
        <span className="shrink-0 text-warn" title={t('transforms.personal_data')}>
          <ShieldAlert size={16} strokeWidth={1.75} aria-hidden />
          <span className="sr-only">{t('transforms.personal_data')}</span>
        </span>
      )}
    </>
  )
}

/** Leyenda breve al pie del menú: solo las marcas que salen en la lista que se ve. */
export function TransformLegend({ list }: { list: TransformInfo[] }) {
  const { t } = useTranslation()
  const rows = [
    { show: list.some((x) => x.requires_api_key), icon: <Lock size={14} strokeWidth={1.75} aria-hidden />, text: t('transforms.needs_key') },
    { show: list.some((x) => x.contact_email_required && x.contact_email_missing), icon: <Mail size={14} strokeWidth={1.75} aria-hidden className="text-warn" />, text: t('transforms.contact_email_missing') },
    { show: list.some((x) => x.personal_data), icon: <ShieldAlert size={14} strokeWidth={1.75} aria-hidden className="text-warn" />, text: t('transforms.personal_data') },
    { show: list.some((x) => x.active), icon: <Footprints size={14} strokeWidth={1.75} aria-hidden className="text-warn" />, text: t('transforms.active') },
    { show: list.some(isInherited), icon: <span aria-hidden className="rounded-sm border border-line px-s1">{t('transforms.inherited')}</span>, text: t('transforms.legend.inherited') },
  ].filter((r) => r.show)
  if (!rows.length) return null
  return (
    <ul aria-label={t('transforms.legend.title')} className="m-0 flex list-none flex-col gap-s1 border-t border-line px-s3 py-s2 text-12 text-ink-2">
      {rows.map((r) => (
        <li key={r.text} className="flex items-start gap-s2">
          <span className="mt-px inline-flex shrink-0 items-center">{r.icon}</span>
          <span>{r.text}</span>
        </li>
      ))}
    </ul>
  )
}
