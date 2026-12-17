import Graph from 'graphology';
import Sigma from 'sigma';
import { sdfCircle, layerFill } from 'sigma/rendering';
import { layerImage, TextureManager } from '@sigma/node-image';
import { CATS, TYPES, label } from '../data.js';
import { iconUrl } from '../icons.js';

export const name = 'sigma4';
const rc = { n: 0, cpu: 0, t0: 0 };
export const renderStats = () => ({ n: rc.n, cpuMs: rc.cpu });
let sigma, graph, data, lod = 'far', opts = {};
const catOf = (t) => TYPES[t].cat;

// Estilos SIN funciones opacas: una función de valor se considera dependiente del estado del grafo y
// hace que cada hover o zoom reprocese los 150k elementos. Solo atributos, constantes y whenState de ítem.
function stylesFor(l) {
  const far = l === 'far' && !opts.iconsAlways;
  return {
    nodes: {
      size: { attribute: 'size' }, color: { attribute: 'color' },
      image: far ? '' : { attribute: 'image', defaultValue: '' },
      label: { attribute: 'label' }, labelColor: '#e6e8ee', labelSize: 12,
      labelVisibility: opts.noRefreshLOD ? 'auto' : (l === 'near' ? 'auto' : 'hidden'),
    },
    edges: {
      color: opts.edgeColor || 'rgba(120,130,150,0.35)', size: { attribute: 'size', defaultValue: 1 },
      visibility: l === 'far' && opts.hideEdgesFar ? 'hidden' : 'visible',
    },
  };
}
export async function init({ container, data: d, options = {} }) {
  data = d; opts = options;
  const t0 = performance.now();
  graph = new Graph({ type: 'directed', multi: true });
  const nodes = new Array(data.N);
  for (let i = 0; i < data.N; i++) {
    const t = data.type[i];
    nodes[i] = { key: String(i), attributes: { x: data.x[i], y: data.y[i], size: 3.5, color: CATS[catOf(t)].color, image: iconUrl(TYPES[t].id), label: label(i, t) } };
  }
  graph.import({ nodes, edges: Array.from({ length: opts.noEdges ? 0 : Math.floor(data.E * (opts.edgeFrac ?? 1)) }, (_, e) => ({ source: String(data.src[e]), target: String(data.dst[e]), attributes: { size: 0.5 } })) });
  const tm = globalThis.__tm = new TextureManager({ size: { mode: 'force', value: opts.iconSize || 64 }, correctCentering: false });
  const tGraph = performance.now();
  sigma = new Sigma(graph, container, {
    primitives: { nodes: {
      shapes: [sdfCircle()],
      variables: { image: { type: 'string', default: '' } },
      layers: [layerFill(), layerImage({ drawingMode: 'image', padding: 0.18, textureManager: tm })],
      label: { font: { family: 'Inter, sans-serif', size: 12 } },
    } },
    styles: stylesFor(lod),
    settings: {
      renderLabels: true, labelDensity: 0.6, labelGridCellSize: 120, labelRenderedSizeThreshold: 6,
      hideEdgesOnMove: !!opts.hideEdgesOnMove, hideLabelsOnMove: !!opts.hideLabelsOnMove,
      enableEdgeEvents: false, ...(opts.settings || {}), DEBUG_gpuTimerQueries: !!opts.gpuTimer, minCameraRatio: 0.001, maxCameraRatio: 2, minNodeSize: 1.2,
      zoomToSizeRatioFunction: (r) => Math.sqrt(r), itemSizesReference: 'screen',
    },
  });
  sigma.on('beforeRender', () => { rc.t0 = performance.now(); }); sigma.on('afterRender', () => { rc.n++; rc.cpu += performance.now() - rc.t0; });
  await new Promise((r) => setTimeout(r, 0));
  sigma.getCamera().setState({ x: 0.5, y: 0.5, ratio: 1 });
  sigma.refresh();
  return { buildMs: tGraph - t0, firstRenderMs: performance.now() - tGraph };
}
const bbox = () => sigma.getBBox();
export function setView(scale, wx, wy) {
  const p = sigma.graphToFramedGraph({ x: wx, y: wy });
  sigma.getCamera().setState({ x: p.x, y: p.y, ratio: 1 / scale });
}
export function getView() { const s = sigma.getCamera().getState(); return { ratio: s.ratio, x: s.x, y: s.y }; }
export function setLOD(l) {
  if (opts.noRefreshLOD || l === lod) return; lod = l;
  const t = performance.now();
  sigma.setStyles(stylesFor(l)); // recompila y reprocesa todo el grafo (~0,5 s con 150k elementos)
  lodSwitch.push(performance.now() - t);
}
export const lodSwitch = [];
export function renderNow() { sigma.render ? sigma.refresh({ skipIndexation: true, schedule: false }) : 0; }
export function frame() { sigma.scheduleRender(); }
export function glSync() { const gl = sigma.getStageCanvas().getContext('webgl2'); const b = new Uint8Array(4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, b); }
export function destroy() { sigma?.kill(); }
export function countVisible() { let n = 0; const W = innerWidth, H = innerHeight; for (let i = 0; i < data.N; i++) { const a = graph.getNodeAttributes(String(i)); const p = sigma.graphToViewport({ x: a.x, y: a.y }); if (p.x >= 0 && p.x <= W && p.y >= 0 && p.y <= H) n++; } return n; }
export const canvas = () => sigma.getStageCanvas();
