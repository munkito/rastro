import { chromium } from 'playwright-core';
import { globSync } from 'node:fs';
import os from 'node:os';
const exe = globSync(os.homedir()+'/.cache/ms-playwright/chromium-*/chrome-linux64/chrome')[0];
const variants = {
  headless_gl: {headless:true,args:['--enable-gpu','--ignore-gpu-blocklist','--use-angle=gl','--window-size=1920,1080']},
  headless_gl_egl: {headless:true,args:['--enable-gpu','--ignore-gpu-blocklist','--use-gl=angle','--use-angle=gl-egl','--window-size=1920,1080']},
  headless_vulkan: {headless:true,args:['--enable-gpu','--ignore-gpu-blocklist','--use-angle=vulkan','--enable-features=Vulkan','--window-size=1920,1080']},
  headed_gl: {headless:false,args:['--enable-gpu','--ignore-gpu-blocklist','--use-angle=gl','--window-size=1920,1080']},
};
const which = process.argv[2];
for (const [k,v] of Object.entries(variants)) {
  if (which && k!==which) continue;
  try {
    const b = await chromium.launch({executablePath:exe, ...v, ignoreDefaultArgs:['--disable-gpu']});
    const p = await b.newPage();
    const r = await p.evaluate(()=>{const c=document.createElement('canvas');const g=c.getContext('webgl2');if(!g)return 'no webgl2';const e=g.getExtension('WEBGL_debug_renderer_info');return e?g.getParameter(e.UNMASKED_RENDERER_WEBGL)+' | '+g.getParameter(e.UNMASKED_VENDOR_WEBGL):'noext'});
    console.log(k, '->', r);
    await b.close();
  } catch(e){ console.log(k,'ERR',e.message.split('\n')[0]); }
}
