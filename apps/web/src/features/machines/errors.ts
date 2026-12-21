import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'

/** Como `errorText`, pero con los códigos propios de machines (`machine_readonly`: una de paquete no se edita ni se borra). */
export function machineErrorText(t: TFunction, e: unknown): string {
  if (e instanceof ApiError && e.code === 'machine_readonly') return t('machines.error.machine_readonly')
  return errorText(t, e)
}
