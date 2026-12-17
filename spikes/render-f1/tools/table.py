import json,sys,glob
for f in sorted(glob.glob('results/*.json')):
    d=json.load(open(f)); i=d['info']
    print('==',f.split('/')[-1],'| renderer:',i['renderer'][:70],'| init',round(i['initMs']),'ms (build',round(i['buildMs']),'+ 1er render',round(i['firstRenderMs']),') heap',round(i['heapMB']),'MB headed' if d['headed'] else '')
    for r in d['results']:
        print(f"  {r['scenario']:14} fps {r.get('fps_mean')!s:>5} p5 {r.get('fps_p5')!s:>5} min {r.get('fps_min')!s:>5} ms_p95 {r.get('ms_p95')!s:>6} max {r.get('ms_max')!s:>6} >50ms {r.get('frames_gt50ms')!s:>3} gpu {r.get('gpu_ms_mean','-')!s:>6}/{round(r['gpu_ms_p95'],1) if 'gpu_ms_p95' in r else '-'} vis {r.get('visible_nodes','')} heap {r.get('heapMB','')} sw {r.get('lod_switch_ms','')}")
