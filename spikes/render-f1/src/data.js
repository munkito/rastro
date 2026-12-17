// Grafo sintético determinista: 50.000 nodos, 100.000 enlaces, 8 categorías, 20 iconos.
export const CATS = [
  { id: 'infra', color: '#3b82f6' }, { id: 'sec', color: '#ef4444' },
  { id: 'person', color: '#f59e0b' }, { id: 'org', color: '#8b5cf6' },
  { id: 'geo', color: '#10b981' }, { id: 'social', color: '#ec4899' },
  { id: 'fin', color: '#eab308' }, { id: 'device', color: '#06b6d4' },
];
// 20 tipos (iconos); cada tipo pertenece a una categoría.
export const TYPES = [
  ['domain', 0], ['ip', 0], ['server', 0], ['url', 0],
  ['malware', 1], ['cve', 1], ['hash', 1],
  ['person', 2], ['email', 2], ['phone', 2],
  ['company', 3], ['team', 3],
  ['city', 4], ['pin', 4],
  ['profile', 5], ['chat', 5],
  ['wallet', 6], ['card', 6],
  ['phone_dev', 7], ['camera', 7],
].map(([id, cat]) => ({ id, cat }));

export function mulberry32(a) {
  return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
function gauss(r) { return Math.sqrt(-2 * Math.log(r() || 1e-9)) * Math.cos(2 * Math.PI * r()); }

export function generate(N = 50000, E = 100000, K = 250, seed = 42) {
  const r = mulberry32(seed);
  const cx = new Float32Array(K), cy = new Float32Array(K), cs = new Float32Array(K);
  for (let k = 0; k < K; k++) { const a = r() * 6.2832, d = Math.sqrt(r()) * 1000; cx[k] = 1000 + Math.cos(a) * d; cy[k] = 1000 + Math.sin(a) * d; cs[k] = 18 + r() * 30; }
  const x = new Float32Array(N), y = new Float32Array(N), type = new Uint8Array(N), cluster = new Uint16Array(N);
  const members = Array.from({ length: K }, () => []);
  for (let i = 0; i < N; i++) {
    const k = Math.floor(r() * K); cluster[i] = k; members[k].push(i);
    x[i] = cx[k] + gauss(r) * cs[k]; y[i] = cy[k] + gauss(r) * cs[k];
    // el tipo depende del cluster con algo de ruido (clusters casi homogéneos en categoría)
    type[i] = r() < 0.7 ? (k * 7 + Math.floor(r() * 3)) % TYPES.length : Math.floor(r() * TYPES.length);
  }
  const src = new Uint32Array(E), dst = new Uint32Array(E);
  for (let e = 0; e < E; e++) {
    const s = Math.floor(r() * N); src[e] = s;
    if (r() < 0.85) { const m = members[cluster[s]]; dst[e] = m[Math.floor(r() * m.length)]; }
    else { // inter-cluster, preferentemente cercano
      let best = -1, bd = 1e18;
      for (let t = 0; t < 3; t++) { const j = Math.floor(r() * N); const d = (x[j] - x[s]) ** 2 + (y[j] - y[s]) ** 2; if (d < bd) { bd = d; best = j; } }
      dst[e] = best;
    }
    if (dst[e] === s) dst[e] = (s + 1) % N;
  }
  return { N, E, x, y, type, src, dst, cluster, K, cx, cy };
}
export const label = (i, t) => `${TYPES[t].id}-${i}`;
