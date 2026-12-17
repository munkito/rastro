// Perfil de CPU del hilo principal durante el hover. Uso: node tools/prof.mjs <engine> <port> <opts>
import { chromium } from 'playwright-core'; import { globSync } from 'node:fs'; import os from 'node:os';
const [engine, port, opts = '{}', phaseName = 'hover'] = process.argv.slice(2);
const exe = globSync(os.homedir()+'/.cache/ms-playwright/chromium-*/chrome-linux64/chrome')[0];
const b = await chromium.launch({executablePath:exe,headless:true,args:['--enable-gpu','--ignore-gpu-blocklist','--use-angle=gl','--window-size=1920,1080'],ignoreDefaultArgs:['--disable-gpu']});
const p = await b.newPage({viewport:{width:1920,height:1080}});
await p.goto(`http://localhost:${port}/?engine=${engine}&opts=${encodeURIComponent(opts)}`);
await p.evaluate(()=>window.bench.load());
await p.evaluate(()=>window.bench.run.api.prepare(6)); await new Promise(r=>setTimeout(r,1500));
const c = await p.context().newCDPSession(p); await c.send('Profiler.enable'); await c.send('Profiler.setSamplingInterval',{interval:500}); await c.send('Profiler.start');
if (phaseName==='hover') for (let i=0;i<250;i++){ await p.mouse.move(200+(i*37)%1500,150+(i*53)%800); await new Promise(r=>setTimeout(r,10)); }
const {profile} = await c.send('Profiler.stop');
const self = new Map(); const byId = new Map(profile.nodes.map(n=>[n.id,n]));
const dt = profile.timeDeltas; profile.samples.forEach((id,i)=>{ const n=byId.get(id); const k=n.callFrame.functionName+' '+n.callFrame.url.split('/').pop()+':'+n.callFrame.lineNumber; self.set(k,(self.get(k)||0)+dt[i]/1000); });
console.log([...self.entries()].sort((a,b)=>b[1]-a[1]).slice(0,14).map(([k,v])=>v.toFixed(0)+'ms '+k).join('\n'));
await b.close();
