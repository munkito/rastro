import { create } from 'zustand'

export type Theme = 'dark' | 'light'
const KEY = 'rastro_theme'

function initial(): Theme {
  try {
    const saved = localStorage.getItem(KEY)
    if (saved === 'dark' || saved === 'light') return saved
  } catch {
    /* sin almacenamiento */
  }
  // Oscuro por defecto; claro solo si el sistema lo pide expresamente.
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: light)').matches) {
    return 'light'
  }
  return 'dark'
}

function apply(t: Theme): void {
  document.documentElement.dataset.theme = t
}

interface ThemeState {
  theme: Theme
  toggle: () => void
}

export const useTheme = create<ThemeState>((set, get) => ({
  theme: initial(),
  toggle: () => {
    const next: Theme = get().theme === 'dark' ? 'light' : 'dark'
    try {
      localStorage.setItem(KEY, next)
    } catch {
      /* sin almacenamiento */
    }
    apply(next)
    set({ theme: next })
  },
}))

apply(useTheme.getState().theme)
