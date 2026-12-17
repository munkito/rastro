import type { Config, PluginAPI } from 'tailwindcss/types/config'

const v = (name: string) => `var(--${name})`

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: v('bg'),
        canvas: v('canvas'),
        panel: v('panel'),
        'panel-2': v('panel-2'),
        line: v('line'),
        'line-strong': v('line-strong'),
        ink: v('ink'),
        'ink-2': v('ink-2'),
        accent: v('accent'),
        'accent-ink': v('accent-ink'),
        ok: v('ok'),
        warn: v('warn'),
        err: v('err'),
        info: v('info'),
      },
      fontFamily: {
        sans: ['"Inter Variable"', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono Variable"', 'JetBrains Mono', 'ui-monospace', 'monospace'],
      },
      fontSize: {
        '12': ['12px', '1.45'],
        '13': ['13px', '1.45'],
        '14': ['14px', '1.45'],
        '16': ['16px', '1.45'],
        '18': ['18px', '1.2'],
        '24': ['24px', '1.2'],
        '32': ['32px', '1.2'],
      },
      spacing: { s1: '4px', s2: '8px', s3: '12px', s4: '16px', s6: '24px', s8: '32px' },
      borderRadius: { sm: '4px', md: '6px', lg: '10px' },
      boxShadow: { float: 'var(--shadow-float)' },
      transitionDuration: { fast: '120ms', base: '180ms', slow: '300ms' },
      transitionTimingFunction: { rastro: 'cubic-bezier(.2,.8,.2,1)' },
    },
  },
  plugins: [
    ({ addVariant }: PluginAPI) => // Compacto solo con puntero fino y pantalla ancha: a 375 px los objetivos miden 44 px aunque haya ratón.
    addVariant('pointer-fine', '@media (pointer: fine) and (min-width: 1024px)'),
  ],
} satisfies Config
