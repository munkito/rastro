#!/usr/bin/env node
/**
 * Presupuesto del bundle (F5-23, F5-PLAN §1.8). Se ejecuta tras `npm run build`:
 *   node scripts/check_bundle.mjs            comprueba
 *   node scripts/check_bundle.mjs --baseline  apunta el tamaño actual del bundle inicial como línea base
 * Comprueba que:
 *   1. CodeMirror no está en el bundle inicial (el `<script>` de entrada y sus `modulepreload`);
 *   2. el trozo del editor (`yamlEditor-*.js` y lo que solo él importa) no pasa de 250 KiB gzip;
 *   3. el bundle inicial no crece más de 5 KiB gzip sobre la línea base (`bundle-baseline.json`).
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'

const HERE = dirname(fileURLToPath(import.meta.url))
const DIST = join(HERE, '..', 'dist')
const ASSETS = join(DIST, 'assets')
const BASELINE = join(HERE, 'bundle-baseline.json')
const KIB = 1024
const EDITOR_MAX = 250 * KIB
const GROWTH_MAX = 5 * KIB
/** Huellas de CodeMirror en el código minificado (nombres de clase de su CSS, que no se minifican). */
const CM_MARKERS = ['cm-gutters', 'cm-activeLine', 'cm-scroller']

const gz = (file) => gzipSync(readFileSync(join(ASSETS, file)), { level: 9 }).length
const fmt = (n) => `${(n / KIB).toFixed(1)} KiB`

if (!existsSync(join(DIST, 'index.html'))) {
  console.error('check_bundle: falta dist/index.html; ejecuta antes `npm run build`')
  process.exit(2)
}
const html = readFileSync(join(DIST, 'index.html'), 'utf8')
const initial = [...html.matchAll(/(?:src|href)="\/assets\/([^"]+\.js)"/g)].map((m) => m[1])
if (!initial.length) {
  console.error('check_bundle: no encuentro el script de entrada en dist/index.html')
  process.exit(2)
}
const js = readdirSync(ASSETS).filter((f) => f.endsWith('.js'))
const code = Object.fromEntries(js.map((f) => [f, readFileSync(join(ASSETS, f), 'utf8')]))
const hasCm = (f) => CM_MARKERS.some((m) => code[f].includes(m))

/** Imports estáticos de un trozo (`from"./x.js"` o `import"./x.js"`), sin repetir. */
const importsOf = (f) => [...code[f].matchAll(/(?:from|import)\s*"\.\/([^"]+\.js)"/g)].map((m) => m[1]).filter((x) => x in code)
const closure = (roots) => {
  const seen = new Set()
  const stack = [...roots]
  while (stack.length) {
    const f = stack.pop()
    if (seen.has(f)) continue
    seen.add(f)
    stack.push(...importsOf(f))
  }
  return seen
}
const initialSet = closure(initial)
const initialGz = [...initialSet].reduce((n, f) => n + gz(f), 0)

const problems = []
for (const f of initialSet) if (hasCm(f)) problems.push(`CodeMirror está en el bundle inicial (${f})`)

const editorRoots = js.filter((f) => /^yamlEditor-/.test(f))
let editorGz = 0
if (!editorRoots.length) problems.push('no encuentro el trozo del editor (yamlEditor-*.js)')
else {
  const own = [...closure(editorRoots)].filter((f) => !initialSet.has(f))
  editorGz = own.reduce((n, f) => n + gz(f), 0)
  if (!own.some(hasCm)) problems.push('el trozo del editor no lleva CodeMirror: ¿cambió el nombre del trozo?')
  if (editorGz > EDITOR_MAX) problems.push(`el trozo del editor pesa ${fmt(editorGz)} gzip (máximo ${fmt(EDITOR_MAX)})`)
  console.log(`trozo del editor: ${own.join(', ')} → ${fmt(editorGz)} gzip`)
}
console.log(`bundle inicial: ${[...initialSet].join(', ')} → ${fmt(initialGz)} gzip`)

if (process.argv.includes('--baseline')) {
  writeFileSync(BASELINE, `${JSON.stringify({ initialGzipBytes: initialGz, note: 'bundle inicial antes de F5 · E7 (gzip nivel 9)' }, null, 2)}\n`)
  console.log(`línea base apuntada: ${fmt(initialGz)}`)
  process.exit(0)
}
if (existsSync(BASELINE)) {
  const base = JSON.parse(readFileSync(BASELINE, 'utf8')).initialGzipBytes
  const growth = initialGz - base
  console.log(`crecimiento del bundle inicial: ${fmt(growth)} (máximo ${fmt(GROWTH_MAX)})`)
  if (growth > GROWTH_MAX) problems.push(`el bundle inicial creció ${fmt(growth)} gzip (máximo ${fmt(GROWTH_MAX)})`)
} else problems.push('falta scripts/bundle-baseline.json')

if (problems.length) {
  for (const p of problems) console.error(`✗ ${p}`)
  process.exit(1)
}
console.log('✓ presupuesto del bundle en orden')
