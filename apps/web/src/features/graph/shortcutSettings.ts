import { useSyncExternalStore } from 'react'

const KEY = 'rastro.shortcuts.single'
const EVENT = 'rastro:shortcuts-setting'

/** ¿Están activos los atajos de una sola tecla (P, F, L, D, B)? Por defecto sí (WCAG 2.1.4). */
export function singleKeyEnabled(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'off'
  } catch {
    return true
  }
}

export function setSingleKeyEnabled(on: boolean): void {
  try {
    if (on) localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, 'off')
  } catch {
    /* almacenamiento bloqueado: el ajuste dura lo que la página */
  }
  window.dispatchEvent(new Event(EVENT))
}

const subscribe = (cb: () => void) => {
  window.addEventListener(EVENT, cb)
  window.addEventListener('storage', cb)
  return () => {
    window.removeEventListener(EVENT, cb)
    window.removeEventListener('storage', cb)
  }
}

export function useSingleKey(): [boolean, (on: boolean) => void] {
  return [useSyncExternalStore(subscribe, singleKeyEnabled, () => true), setSingleKeyEnabled]
}
