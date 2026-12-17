// Escenarios de medida. scale: 1 = grafo entero encajado; N = N veces más cerca.
export function makeBench(eng, data, options) {
  // punto más denso (centro del cluster con más nodos en radio 60)
  const grid = new Map();
  for (let i = 0; i < data.N; i++) { const k = Math.floor(data.x[i] / 60) + ',' + Math.floor(data.y[i] / 60); grid.set(k, (grid.get(k) || 0) + 1); }
  let best = null, bn = 0; for (const [k, n] of grid) if (n > bn) { bn = n; best = k; }
  const [gx, gy] = best.split(',').map(Number);
  const C = { x: gx * 60 + 30, y: gy * 60 + 30 };
  const lodFor = (s) => (s < 3 ? 'far' : s < 20 ? 'mid' : 'near');
  const S = { far: 1, mid: 6, near: 40 };
  const visibleNodes = (scale) => {
    const hw = 2400 / scale / 2, hh = hw * (1080 / 1920); let n = 0;
    for (let i = 0; i < data.N; i++) if (Math.abs(data.x[i] - C.x) < hw && Math.abs(data.y[i] - C.y) < hh) n++; return n; };
  const scenarios = {
    full: { desc: 'vista completa (zoom lejano) con LOD', init: () => { eng.setLOD('far'); eng.setView(1, 1000, 1000); }, step: (t, i) => { eng.setView(1 + (i % 2) * 1e-4, 1000, 1000); }, scale: 1 },
    full_nolod: { desc: 'vista completa SIN LOD (iconos y etiquetas)', init: () => { eng.setLOD('near'); eng.setView(1, 1000, 1000); }, step: (t, i) => { eng.setView(1 + (i % 2) * 1e-4, 1000, 1000); }, scale: 1 },
    mid: { desc: 'zoom medio con iconos', init: () => { eng.setLOD('mid'); eng.setView(S.mid, C.x, C.y); }, step: (t, i) => { eng.setView(S.mid * (1 + (i % 2) * 1e-4), C.x, C.y); }, scale: S.mid },
    near: { desc: 'zoom cercano con iconos y etiquetas', init: () => { eng.setLOD('near'); eng.setView(S.near, C.x, C.y); }, step: (t, i) => { eng.setView(S.near * (1 + (i % 2) * 1e-4), C.x, C.y); }, scale: S.near },
    pan: { desc: 'pan continuo animado (zoom medio)', init: () => { eng.setLOD('mid'); eng.setView(S.mid, C.x, C.y); }, step: (t) => { const a = t / 10000 * 2 * Math.PI; eng.setView(S.mid, C.x + Math.cos(a) * 350, C.y + Math.sin(a) * 200); }, scale: S.mid },
    zoom: { desc: 'zoom continuo animado (1x-40x)', init: () => { eng.setLOD('far'); eng.setView(1, C.x, C.y); }, step: (t) => { const k = 0.5 - 0.5 * Math.cos(t / 10000 * 2 * Math.PI); const s = Math.exp(Math.log(40) * k); eng.setLOD(lodFor(s)); eng.setView(s, C.x, C.y); }, scale: 'var' },
  };
  const rec = { on: false, ts: [], last: null };
  const recLoop = (now) => { if (!rec.on) return; if (rec.last !== null) rec.ts.push(now - rec.last); rec.last = now; requestAnimationFrame(recLoop); };
  const stats = (ts) => { const sorted = [...ts].sort((a, b) => a - b); const q = (p) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))]; const mean = ts.reduce((a, b) => a + b, 0) / ts.length;
    return { frames: ts.length, fps_mean: +(1000 / mean).toFixed(1), fps_p5: +(1000 / q(0.95)).toFixed(1), fps_min: +(1000 / sorted[sorted.length - 1]).toFixed(1), ms_p95: +q(0.95).toFixed(1), ms_max: +sorted[sorted.length - 1].toFixed(1), frames_gt50ms: ts.filter((d) => d > 50).length }; };
  const api = {
    prepare: (scale) => { eng.setLOD(lodFor(scale)); eng.setView(scale, C.x, C.y); },
    startRec: () => { rec.on = true; rec.ts = []; rec.last = null; requestAnimationFrame(recLoop); },
    stopRec: () => { rec.on = false; return stats(rec.ts); },
  };
  const run = async function run(name, seconds = 10, sync = false) {
    const sc = scenarios[name]; sc.init();
    await new Promise((r) => setTimeout(r, 1200));
    if (eng.lodSwitch) eng.lodSwitch.length = 0;
    const ts = [], work = []; const rs0 = eng.renderStats ? eng.renderStats() : null;
    const t0 = performance.now(); let i = 0, last = null;
    await new Promise((resolve) => {
      const tick = (now) => {
        const w0 = performance.now();
        if (sync) eng.glSync();
        const t = now - t0;
        if (t > seconds * 1000) return resolve();
        sc.step(t, i++);
        work.push(performance.now() - w0);
        if (last !== null) ts.push(now - last);
        last = now; requestAnimationFrame(tick);
      };
      requestAnimationFrame((n) => { last = null; tick(n); });
    });
    const rs1 = eng.renderStats ? eng.renderStats() : null;
    const sorted = [...ts].sort((a, b) => a - b);
    const q = (p) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))];
    const mean = ts.reduce((a, b) => a + b, 0) / ts.length;
    const longFrames = ts.filter((d) => d > 50).length;
    return {
      scenario: name, desc: sc.desc, sync, frames: ts.length,
      fps_mean: +(1000 / mean).toFixed(1), fps_p5: +(1000 / q(0.95)).toFixed(1), fps_min: +(1000 / sorted[sorted.length - 1]).toFixed(1),
      ms_mean: +mean.toFixed(1), ms_p50: +q(0.5).toFixed(1), ms_p95: +q(0.95).toFixed(1), ms_max: +sorted[sorted.length - 1].toFixed(1), frames_gt50ms: longFrames,
      renders: rs1 ? rs1.n - rs0.n : null, render_cpu_ms: rs1 ? +((rs1.cpuMs - rs0.cpuMs) / Math.max(1, rs1.n - rs0.n)).toFixed(2) : null,
      js_ms_mean: +(work.reduce((a, b) => a + b, 0) / work.length).toFixed(2),
      visible_nodes: eng.countVisible ? eng.countVisible() : null,
      lod_switch_ms: eng.lodSwitch ? eng.lodSwitch.map((x) => Math.round(x)) : null,
      heapMB: performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(0) : null,
    };
  };
  run.api = api;
  return run;
}
