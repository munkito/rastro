// Uso: node run.mjs <engine> [--opts '{"..."}'] [--headed] [--sync] [--seconds 10] [--scen a,b] [--gl angle-gl|vulkan] [--shots dir] [--out file]
import { chromium } from 'playwright-core';
import { globSync, writeFileSync, mkdirSync } from 'node:fs';
import os from 'node:os';
const a = process.argv.slice(2); const flag = (n, d) => { const i = a.indexOf('--' + n); return i < 0 ? d : (a[i + 1] && !a[i + 1].startsWith('--') ? a[i + 1] : true); };
const engine = a[0]; const opts = flag('opts', '{}'); const headed = !!flag('headed', false); const sync = !!flag('sync', false);
const seconds = +flag('seconds', 10); const scen = flag('scen', 'full,full_nolod,mid,near,pan,zoom').split(',');
const angle = flag('angle', 'gl'); const shots = flag('shots', null); const out = flag('out', null); const port = flag('port', 5199);
const exe = globSync(os.homedir() + '/.cache/ms-playwright/chromium-*/chrome-linux64/chrome')[0];
const args = ['--enable-gpu', '--ignore-gpu-blocklist', `--use-angle=${angle}`, '--window-size=1920,1080', '--enable-precise-memory-info', '--enable-unsafe-swiftshader=false', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows'];
const uncapped = !!flag('uncapped', false); if (uncapped) args.push('--disable-frame-rate-limit', '--disable-gpu-vsync');
if (angle === 'vulkan') args.push('--enable-features=Vulkan');
const b = await chromium.launch({ executablePath: exe, headless: !headed, args, ignoreDefaultArgs: ['--disable-gpu'] });
const p = await b.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
let gpu = [];
p.on('console', (m) => { const g = /GPU time = ([\d.]+)ms/.exec(m.text()); if (g) { gpu.push(+g[1]); return; } if (['error', 'warning'].includes(m.type())) console.log('[page]', m.type(), m.text().slice(0, 300)); });
const gt = !!flag('gputimer', false);
if (gt) await p.addInitScript({ path: new URL('./tools/gputimer.js', import.meta.url).pathname });
p.on('pageerror', (e) => console.log('[pageerror]', e.message.slice(0, 400)));
await p.goto(`http://localhost:${port}/?engine=${engine}&opts=${encodeURIComponent(opts)}`);
const info = await p.evaluate(() => window.bench.load());
console.log(JSON.stringify(info));
if (/swiftshader|llvmpipe/i.test(info.renderer)) { console.log('RENDERER NO VALIDO (software)'); await b.close(); process.exit(2); }
const results = [];
if (shots) mkdirSync(shots, { recursive: true });
for (const s of scen) {
  gpu = []; if (gt) await p.evaluate(() => { window.__gpu = []; window.__gpuOn = true; });
  const r = await p.evaluate(([s, sec, sy]) => window.bench.run(s, sec, sy), [s, seconds, sync]);
  await new Promise((r) => setTimeout(r, 500));
  if (gt) { gpu = await p.evaluate(() => { window.__gpuOn = false; return window.__gpu; }); gpu = gpu.filter((x) => x > 0.15); }
  if (gpu.length) { const g = [...gpu].sort((x, y) => x - y); r.gpu_ms_mean = +(g.reduce((x, y) => x + y, 0) / g.length).toFixed(2); r.gpu_ms_p95 = g[Math.floor(g.length * 0.95)]; r.gpu_ms_max = g[g.length - 1]; r.gpu_samples = g.length; }
  results.push(r); console.log(JSON.stringify(r));
  if (shots) await p.screenshot({ path: `${shots}/${engine}-${s}.png` });
}
if (flag('interactive', false)) {
  // Entrada real: arrastre, rueda y hover con el ratón de Playwright (pasa por los captors de sigma).
  const cx = 960, cy = 540;
  const phase = async (name, scale, fn) => {
    await p.evaluate((sc) => window.bench.run.api.prepare(sc), scale); await new Promise((r) => setTimeout(r, 1500));
    await p.evaluate(() => window.bench.run.api.startRec()); const t0 = Date.now(); await fn();
    const r = await p.evaluate(() => window.bench.run.api.stopRec()); r.scenario = 'real_' + name; r.seconds = +((Date.now() - t0) / 1000).toFixed(1);
    results.push(r); console.log(JSON.stringify(r));
  };
  const ph = String(flag('phases', 'arrastre,rueda,hover')).split(',');
  if (ph.includes('arrastre')) await phase('arrastre', 6, async () => { await p.mouse.move(cx, cy); await p.mouse.down(); for (let i = 0; i < 360; i++) { const a = i / 360 * 6.283 * 2; await p.mouse.move(cx + Math.cos(a) * 300, cy + Math.sin(a) * 200); await new Promise((r) => setTimeout(r, 12)); } await p.mouse.up(); });
  if (ph.includes('rueda')) await phase('rueda', 1, async () => { await p.mouse.move(cx, cy); for (let i = 0; i < 40; i++) { await p.mouse.wheel(0, -120); await new Promise((r) => setTimeout(r, 120)); } for (let i = 0; i < 40; i++) { await p.mouse.wheel(0, 120); await new Promise((r) => setTimeout(r, 120)); } });
  if (ph.includes('hover')) await phase('hover', 6, async () => { for (let i = 0; i < 400; i++) { await p.mouse.move(200 + (i * 37) % 1500, 150 + (i * 53) % 800); await new Promise((r) => setTimeout(r, 10)); } });
}
if (out) writeFileSync(out, JSON.stringify({ info, results, headed, sync, uncapped, angle, opts }, null, 1));
await b.close();
