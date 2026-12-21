import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import enBase from './en.json'
import esBase from './es.json'
import enMachines from './machines/en.json'
import esMachines from './machines/es.json'
import enAutomation from './automation/en.json'
import esAutomation from './automation/es.json'
import enNotifications from './notifications/en.json'
import esNotifications from './notifications/es.json'
import enAgents from './agents/en.json'
import esAgents from './agents/es.json'

// los textos de machines van en su propio fichero (se cargan con su trozo, F5-23): cuentan como `machines.*`
// igual `automation.*` (triggers, programaciones y administración) y `notifications.*` (la campana)
const es = { ...esBase, machines: { ...esBase.machines, ...esMachines }, automation: { ...esBase.automation, ...esAutomation }, notifications: esNotifications, agents: esAgents }
const en = { ...enBase, machines: { ...enBase.machines, ...enMachines }, automation: { ...enBase.automation, ...enAutomation }, notifications: enNotifications, agents: enAgents }

function flatten(o: unknown, prefix = ''): string[] {
  if (typeof o !== 'object' || o === null) return [prefix]
  return Object.entries(o).flatMap(([k, v]) => flatten(v, prefix ? `${prefix}.${k}` : k))
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) return n === 'test' ? [] : sources(p)
    return /\.(ts|tsx)$/.test(n) && !/\.test\.tsx?$/.test(n) ? [p] : []
  })
}

const SRC = join(__dirname, '..')

describe('paridad de i18n', () => {
  it('toda clave de es existe en en, y al revés', () => {
    const a = new Set(flatten(es))
    const b = new Set(flatten(en))
    expect([...a].filter((k) => !b.has(k))).toEqual([])
    expect([...b].filter((k) => !a.has(k))).toEqual([])
  })

  it('ninguna traducción está vacía', () => {
    for (const k of [...flatten(es), ...flatten(en)]) expect(k).toBeTruthy()
    const empty = (o: unknown): boolean =>
      typeof o === 'string' ? o.trim() === '' : Object.values(o as object).some(empty)
    expect(empty(es)).toBe(false)
    expect(empty(en)).toBe(false)
  })

  it('las claves usadas con t("...") existen', () => {
    const known = new Set(flatten(es))
    const missing: string[] = []
    for (const f of sources(SRC)) {
      const text = readFileSync(f, 'utf8')
      for (const m of text.matchAll(/\bt\(\s*'([a-z_.]+)'/g)) {
        // las claves con plural (`x_one`, `x_other`) se piden sin sufijo
        if (!known.has(m[1]!) && !known.has(`${m[1]}_one`) && !known.has(`${m[1]}_other`)) missing.push(`${f}: ${m[1]}`)
      }
    }
    expect(missing).toEqual([])
  })
})

describe('textos sin traducir en JSX (heurística)', () => {
  it('no hay literales visibles en componentes', () => {
    const offenders: string[] = []
    const text = /<[A-Za-z][^<>]*>\s*([^<>{}\s][^<>{}]*[A-Za-zÁ-ú][^<>{}]*)\s*<\//g
    const attr = /\b(?:placeholder|aria-label|title|alt|label)="([^"{}]*[A-Za-zÁ-ú][^"{}]*)"/g
    for (const f of sources(SRC).filter((p) => p.endsWith('.tsx'))) {
      const code = readFileSync(f, 'utf8')
      for (const m of code.matchAll(text)) offenders.push(`${f}: ${m[1]!.trim()}`)
      for (const m of code.matchAll(attr)) offenders.push(`${f}: ${m[0]}`)
    }
    expect(offenders).toEqual([])
  })
})
