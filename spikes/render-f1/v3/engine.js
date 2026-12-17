// Motor sigma 3.0.3 + @sigma/node-image 3.0.0 (comparación)
import Graph from 'graphology';
import Sigma from 'sigma';
import { createNodeImageProgram } from '@sigma/node-image';
import { CATS, TYPES, label } from '../src/data.js';
import { iconUrl } from '../src/icons.js';

export const name = 'sigma3';
const rc = { n: 0, cpu: 0, t0: 0 };
export const renderStats = () => ({ n: rc.n, cpuMs: rc.cpu });
export const lodSwitch = [];
let sigma, graph, data, lod = 'far', opts = {};

export async function init({ container, data: d, options = {} }) {
  data = d; opts = options; const t0 = performance.now();
  graph = new Graph({ type: 'directed', multi: true });
  for (let i = 0; i < data.N; i++) { const t = data.type[i];
    graph.addNode(String(i), { x: data.x[i], y: data.y[i], size: 3.5, color: CATS[TYPES[t].cat].color, type: 'image', image: iconUrl(TYPES[t].id), label: label(i, t) }); }
  const E = opts.noEdges ? 0 : Math.floor(data.E * (opts.edgeFrac ?? 1));
  for (let e = 0; e < E; e++) graph.addEdge(String(data.src[e]), String(data.dst[e]), { size: 0.5, color: 'rgba(120,130,150,0.35)' });
  const tGraph = performance.now();
  sigma = new Sigma(graph, container, {
    nodeProgramClasses: { image: createNodeImageProgram({ drawingMode: 'background', padding: 0.18, size: { mode: 'force', value: opts.iconSize || 64 }, correctCentering: false, keepWithinCircle: true }) },
    renderLabels: true, labelDensity: 0.6, labelGridCellSize: 120, labelRenderedSizeThreshold: 6, labelColor: { color: '#e6e8ee' },
    hideEdgesOnMove: !!opts.hideEdgesOnMove, hideLabelsOnMove: !!opts.hideLabelsOnMove,
    enableEdgeEvents: false, minCameraRatio: 0.001, maxCameraRatio: 2, minNodeSize: 1.2,
    zoomToSizeRatioFunction: (r) => Math.sqrt(r),
    nodeReducer: opts.noRefreshLOD ? undefined : (k, a) => (lod === 'far' ? { ...a, type: 'circle', label: '' } : lod === 'mid' ? { ...a, label: '' } : a),
  });
  sigma.on('beforeRender', () => { rc.t0 = performance.now(); }); sigma.on('afterRender', () => { rc.n++; rc.cpu += performance.now() - rc.t0; });
  await new Promise((r) => setTimeout(r, 0));
  sigma.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1 }); sigma.refresh();
  return { buildMs: tGraph - t0, firstRenderMs: performance.now() - tGraph };
}
export function setView(scale, wx, wy) {
  const p = sigma.graphToViewport({ x: wx, y: wy }); // no sirve para cámara; usamos normalización
  const n = sigma.normalizationFunction({ x: wx, y: wy });
  sigma.getCamera().setState({ x: n.x, y: n.y, ratio: 1 / scale });
}
export function setLOD(l) {
  if (opts.noRefreshLOD || l === lod) return; lod = l;
  const t = performance.now(); sigma.refresh({ skipIndexation: true }); lodSwitch.push(performance.now() - t);
}
export function glSync() { const gl = sigma.getCanvases().webgl.getContext('webgl2') || sigma.getCanvases().webgl.getContext('webgl'); const b = new Uint8Array(4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, b); }
export function countVisible() { let n = 0; const W = innerWidth, H = innerHeight; for (let i = 0; i < data.N; i++) { const p = sigma.graphToViewport({ x: data.x[i], y: data.y[i] }); if (p.x >= 0 && p.x <= W && p.y >= 0 && p.y <= H) n++; } return n; }
export function destroy() { sigma?.kill(); }
