// Se inyecta antes que la página: mide el tiempo de GPU de cada callback de rAF con EXT_disjoint_timer_query_webgl2.
(() => {
  const all = []; let ctx = null, ext = null; const pending = []; window.__gpu = [];
  const orig = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, ...r) {
    const c = orig.call(this, type, ...r);
    if (c && type === 'webgl2') all.push([this, c]);
    return c;
  };
  const poll = () => {
    while (pending.length) {
      const q = pending[0];
      if (!ctx.getQueryParameter(q, ctx.QUERY_RESULT_AVAILABLE)) break;
      pending.shift();
      if (!ctx.getParameter(ext.GPU_DISJOINT_EXT)) window.__gpu.push(ctx.getQueryParameter(q, ctx.QUERY_RESULT) / 1e6);
      ctx.deleteQuery(q);
    }
  };
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => raf((t) => {
    if (!window.__gpuOn) return cb(t);
    if (!ctx) { const hit = all.find(([cv]) => cv.isConnected && cv.width * cv.height > 100000); if (hit) { ctx = hit[1]; ext = ctx.getExtension('EXT_disjoint_timer_query_webgl2'); window.__gpuExt = !!ext; } }
    if (!ctx || !ext) return cb(t);
    poll(); const q = ctx.createQuery(); ctx.beginQuery(ext.TIME_ELAPSED_EXT, q);
    try { cb(t); } finally { ctx.endQuery(ext.TIME_ELAPSED_EXT, q); pending.push(q); }
  });
})();
