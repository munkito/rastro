import { generate } from './data.js';
import { makeBench } from './bench.js';

const q = new URLSearchParams(location.search);
const engineName = q.get('engine') || 'sigma4';
const options = JSON.parse(q.get('opts') || '{}');
const loaders = {
  sigma4: () => import('./engines/sigma4.js'),
  sigma3: () => import('./engines/sigma3.js'),
  cosmos: () => import('./engines/cosmos.js'),
  deck: () => import('./engines/deck.js'),
};
const log = (...a) => { console.log(...a); };

window.bench = {
  async load() {
    const gl = document.createElement('canvas').getContext('webgl2');
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    const renderer = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'n/d';
    const t0 = performance.now();
    const data = generate();
    const tGen = performance.now() - t0;
    const eng = await loaders[engineName]();
    const t1 = performance.now();
    const r = await eng.init({ container: document.getElementById('c'), data, options });
    const total = performance.now() - t1;
    this.eng = eng; this.data = data;
    this.run = makeBench(eng, data, options);
    await new Promise((r) => setTimeout(r, 1500)); // deja cargar texturas y asentar
    const mem = performance.memory ? performance.memory.usedJSHeapSize / 1048576 : null;
    return { engine: engineName, options, renderer, genDataMs: tGen, initMs: total, ...r, heapMB: mem, dpr: devicePixelRatio, w: innerWidth, h: innerHeight };
  },
};
