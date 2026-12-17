import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const css = readFileSync(join(__dirname, 'tokens.css'), 'utf8')

function theme(selector: string): Record<string, string> {
  const block = css.split('}').find((b) => b.includes(selector)) ?? ''
  return Object.fromEntries([...block.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1]!, m[2]!]))
}

const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}
const ratio = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p)
  return (x! + 0.05) / (y! + 0.05)
}

describe.each([
  ['oscuro', ":root[data-theme='dark']"],
  ['claro', ":root[data-theme='light']"],
])('contraste AA, tema %s', (_n, sel) => {
  const t = theme(sel)
  it.each([
    ['ink', 'panel', 4.5],
    ['ink', 'bg', 4.5],
    ['ink-2', 'panel', 4.5],
    ['ink-2', 'bg', 4.5],
    ['accent', 'panel', 4.5],
    ['accent-ink', 'accent', 4.5],
    ['accent-ink', 'err', 4.5],
    ['err', 'panel', 4.5],
    ['ok', 'panel', 4.5],
    ['warn', 'panel', 4.5],
    ['info', 'panel', 4.5],
    ['accent', 'bg', 3],
    ['line', 'panel', 1.2],
    ['line-strong', 'panel', 3],
    ['line-strong', 'bg', 3],
    ['line-strong', 'panel-2', 3],
  ])('%s sobre %s >= %s', (fg, bg, min) => {
    expect(ratio(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(min)
  })
})
