/** UUIDv7 (RFC 9562): 48 bits de milisegundos Unix + 74 bits aleatorios. Ordenable por tiempo. */
let lastMs = 0
let seq = 0

function randomBytes(n: number): Uint8Array {
  const b = new Uint8Array(n)
  if (globalThis.crypto?.getRandomValues) globalThis.crypto.getRandomValues(b)
  else for (let i = 0; i < n; i++) b[i] = Math.floor(Math.random() * 256)
  return b
}

export function uuidv7(now: number = Date.now()): string {
  // Monotonía dentro del mismo milisegundo: se incrementa un contador de 12 bits.
  if (now <= lastMs) {
    now = lastMs
    seq = (seq + 1) & 0xfff
    if (seq === 0) now = ++lastMs
  } else {
    seq = randomBytes(2).reduce((a, v) => (a << 8) | v, 0) & 0x7ff
  }
  lastMs = now
  const b = randomBytes(16)
  const ms = BigInt(now)
  for (let i = 0; i < 6; i++) b[i] = Number((ms >> BigInt(40 - 8 * i)) & 0xffn)
  b[6] = 0x70 | (seq >> 8)
  b[7] = seq & 0xff
  b[8] = 0x80 | (b[8]! & 0x3f)
  const h = Array.from(b, (v) => v.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}
