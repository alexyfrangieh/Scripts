// Gonia UI: export flow + preview with smooth frame-advance, Strobos-like header bits
import { RESOLUTIONS, STORAGE_KEY } from './config.js';
import { runExportJob } from './exporter.js';

const APP_PREFIX = 'gonia';
const EXPORT_SAVE_BASE = '/mnt/raid0/octane/exports/gonia';

function el(id){ return document.getElementById(id); }
const statusEl = () => el('status');
let currentFontId = '';
let currentScale = 2;
let previewEnabled = true;
let pvAbortCtrl = null;
let builtPalette = [];
let paletteUseLab = true;
let headerFontFamily = '';
// Stabilize recenter across frames
let _recenterPrevCX = NaN;
// Lookahead prediction cache
let _horizonStatusTS = 0;
async function syncFromGlyphsSettings(){
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw||'{}');
    if (!saved) return;
    // Colors
    if (saved.fgColor) { const f = el('fg'); if (f) f.value = saved.fgColor; }
    if (saved.bgColor) { const b = el('bg'); if (b) b.value = saved.bgColor; }
    // Font + cell metrics
    currentScale = Math.max(1, parseInt(saved.scale||'2',10)||2);
    const fontId = saved.fontId || '';
    currentFontId = fontId;
    if (fontId){
      // Lookup base metrics from fonts manifest
      const url = new URL('/fonts/fonts.json', window.location.href);
      const r = await fetch(url.toString(), { cache: 'no-store' });
      if (r.ok){
        const list = await r.json();
        const info = Array.isArray(list) ? list.find(f=>f.id===fontId) : null;
        const baseW = info ? parseInt(info.width||info.w||'8',10)||8 : 8;
        const baseH = info ? parseInt(info.height||info.h||'16',10)||16 : 16;
        const cw = Math.max(1, baseW*currentScale);
        const ch = Math.max(1, baseH*currentScale);
        const sync = !!el('syncCell')?.checked;
        if (sync) {
          if (el('cellW')) el('cellW').value = String(cw);
          if (el('cellH')) el('cellH').value = String(ch);
          if (el('cellW_hdr')) el('cellW_hdr').value = String(cw);
          if (el('cellH_hdr')) el('cellH_hdr').value = String(ch);
        }
        if (el('fontHdr')) {
          await populateHeaderFonts(list, fontId);
        }
      }
    }
  } catch {}
}

async function populateHeaderFonts(listOpt=null, selectedId=''){
  try {
    const sel = el('fontHdr'); if (!sel) return;
    let list = listOpt;
    if (!list) {
      const r = await fetch(new URL('/fonts/fonts.json', window.location.href).toString(), { cache:'no-store' });
      if (!r.ok) return;
      list = await r.json();
    }
    sel.innerHTML = '';
    const arr = Array.isArray(list) ? list : [];
    // Normalize label similar to Glyphs (strip PxPlus/Px437 prefixes)
    const items = arr
      .map(it=>{
        const raw = (it.label || `${it.series||''} ${it.brand||''} ${it.name||''}`).trim();
        const nice = raw.replace(/^(PxPlus|Px437)\s*/i, '').trim();
        return { id: it.id||it.filename, label: nice, w: Number(it.width)||0, h: Number(it.height)||0 };
      })
      .filter(it=> it.id && it.id.toLowerCase() !== 'monospace');

    // Group by size WxH and sort sizes by H then W; sort labels alphabetically within each group
    const bySize = new Map();
    for (const it of items){
      const key = `${it.w}x${it.h}`;
      if (!bySize.has(key)) bySize.set(key, []);
      bySize.get(key).push(it);
    }
    const sizes = [...bySize.keys()].sort((a,b)=>{
      const [aw,ah] = a.split('x').map(Number);
      const [bw,bh] = b.split('x').map(Number);
      if (ah!==bh) return ah-bh; return aw-bw;
    });
    for (const size of sizes){
      const grp = document.createElement('optgroup');
      grp.label = size;
      const opts = bySize.get(size).sort((a,b)=> a.label.localeCompare(b.label, undefined, { sensitivity:'base' }));
      for (const f of opts){
        const o = document.createElement('option');
        o.value = f.id;
        o.textContent = f.label || f.id;
        o.dataset.w = String(f.w||0);
        o.dataset.h = String(f.h||0);
        grp.appendChild(o);
      }
      sel.appendChild(grp);
    }
    if (selectedId && [...sel.options].some(o=>o.value===selectedId)) sel.value = selectedId;
    // Ensure we have a current font ID and update cell sizes immediately
    if (sel.options.length > 0) {
      if (!currentFontId) currentFontId = sel.value;
      const opt = sel.options[sel.selectedIndex];
      const baseW = parseInt(opt?.dataset?.w||'8',10)||8;
      const baseH = parseInt(opt?.dataset?.h||'16',10)||16;
      const cw = Math.max(1, baseW*currentScale);
      const ch = Math.max(1, baseH*currentScale);
      if (el('syncCell')?.checked) {
        if (el('cellW')) el('cellW').value = String(cw);
        if (el('cellH')) el('cellH').value = String(ch);
        if (el('cellW_hdr')) el('cellW_hdr').value = String(cw);
        if (el('cellH_hdr')) el('cellH_hdr').value = String(ch);
      }
    }
    sel.addEventListener('change', ()=>{
      const opt = sel.options[sel.selectedIndex]; if (!opt) return;
      currentFontId = opt.value;
      const baseW = parseInt(opt.dataset.w||'8',10)||8;
      const baseH = parseInt(opt.dataset.h||'16',10)||16;
      const cw = Math.max(1, baseW*currentScale);
      const ch = Math.max(1, baseH*currentScale);
      if (el('cellW')) el('cellW').value = String(cw);
      if (el('cellH')) el('cellH').value = String(ch);
      if (el('cellW_hdr')) el('cellW_hdr').value = String(cw);
      if (el('cellH_hdr')) el('cellH_hdr').value = String(ch);
      previewFrame(pvFrame);
    });
  } catch {}
}
// ASCII ramp presets used in ASCII mode
const ASCII_RAMPS = {
  classic: " .:-=+*#%@",
  blocks:  " ░▒▓█",
  bars:    "▁▂▃▄▅▆▇█",
  dots:    " .oO@",
  dense:   " .,:;i1tfLCG08@",
  inverse: "@%#*+=-:. "
};
function currentAsciiRamp(){
  const key = el('asciiPattern')?.value || 'classic';
  return ASCII_RAMPS[key] || ASCII_RAMPS.classic;
}

async function startExport() {
  el('start').disabled = true;
  el('cancel').disabled = false;
  statusEl().textContent = 'Starting export...';

  const w = parseInt(el('w').value,10)||1280;
  const h = parseInt(el('h').value,10)||720;
  const cellW = parseInt(el('cellW').value,10)||8;
  const cellH = parseInt(el('cellH').value,10)||16;
  const fgColor = el('fg').value || '#00ff00';
  const bgColor = el('bg').value || '#000000';
  const cx = parseFloat(el('cx').value)||-0.743643887037151;
  const cy = parseFloat(el('cy').value)||0.13182590420533;
  const spanRaw = parseFloat(el('span').value);
  const spanBase = Number.isFinite(spanRaw) ? spanRaw : 2.5;
  const spanMin = 1e-6;
  const span0 = Math.max(spanMin, spanBase);
  const maxIter = parseInt(el('maxIter').value,10)||80;
  // Palette and hue shift may be defined in center pane only (palette2/hueShift2)
  const palette = (el('palette')?.value) ?? (el('palette2')?.value) ?? 'rainbow';
  const hueShift = parseInt((el('hueShift')?.value ?? el('hueShift2')?.value ?? '0'),10)||0;
  const autoZoom = el('autoZoom').value === '1';
  let zoomFac = parseFloat(el('zoomFac').value);
  if (!Number.isFinite(zoomFac)) zoomFac = 0.985;
  zoomFac = Math.min(0.9999, Math.max(0.90, zoomFac));
  const from = parseInt(el('from').value,10)||1;
  const to = parseInt(el('to').value,10)||1;
  const normalizeSubdir = (value) => {
    const clean = (value || '').trim().replace(/^\/+/, '').replace(/\/+$/, '');
    if (!clean) return `${APP_PREFIX}/project/run001`;
    const parts = clean.split('/').filter(Boolean);
    if (parts[0] !== APP_PREFIX) {
      parts.unshift(APP_PREFIX);
    }
    return parts.join('/');
  };
  let subdir = normalizeSubdir(el('subdir').value || '');
  if (el('subdir')) el('subdir').value = subdir;
  if (el('subdir2')) el('subdir2').value = subdir;
  const prefix = el('prefix').value || 'frame';
  const pad = parseInt(el('pad').value,10)||6;
  const workers = (()=>{
    const raw = parseInt(el('workers')?.value ?? '15', 10);
    const clamped = Number.isFinite(raw) ? Math.max(1, Math.min(16, raw)) : 15;
    if (el('workers')) el('workers').value = String(clamped);
    if (el('workers2')) el('workers2').value = String(clamped);
    return clamped;
  })();
  const mode = (el('mode')?.value)||'image';
  const asciiRamp = currentAsciiRamp();
  const asciiLevels = parseInt(el('asciiLevels')?.value||'0',10)||0;
  const useLabEl = el('useLab');
  const paletteBuiltSel = el('paletteBuilt');
  let paletteColors = [];
  if (paletteBuiltSel && paletteBuiltSel.options.length>0 && paletteBuiltSel.selectedIndex>=0){
    // palette will be resolved by preview path after Load Palettes; for export just ignore here (server will still use rainbow/gray/fire unless colors provided in preview)
  }

  const payload = {
    path: EXPORT_SAVE_BASE,
    workers,
    out: { subdir, prefix, pad },
    exportSettings: { frameFrom: from, frameTo: to, path: EXPORT_SAVE_BASE },
    renderState: { w, h, cellW, cellH, fgColor, bgColor },
    gen: { name: 'mandelbrot', params: { cx, cy, span, maxIter, autoZoom, zoomFac, palette, hueShift, mode, asciiRamp, asciiLevels, fontId: currentFontId, paletteColors: builtPalette, useLab: !!el('useLab')?.checked, recenter: !!el('recenter')?.checked, excludeBlack: !!el('excludeBlack')?.checked, trimPercent: Math.max(0, Math.min(20, parseFloat(el('trimPct')?.value||'0')||0)), levels: Math.max(0, Math.min(256, parseInt(el('levels')?.value||'0',10)||0)), paletteMinLuma: Math.max(0, Math.min(100, parseFloat(el('palMinLuma')?.value||'0')||0)) } }
  };

  try {
    const totalFrames = Math.max(1, to - from + 1);
    await runExportJob({
      type: 'gonia-mandelbrot',
      payload,
      pollInterval: 400,
      shouldCancel: () => false,
      onQueued: (jobId) => {
        statusEl().textContent = `Queued (job ${jobId})...`;
      },
      onStatus: (st) => {
        const pct = st.total ? Math.min(100, Math.floor((st.done/st.total)*100)) : 0;
        statusEl().textContent = `${st.state} – ${st.done||0}/${st.total||0} (${pct}%)`;
      },
      onTerminal: (st) => {
        if (st.state === 'done') {
          statusEl().textContent = `Done: ${st.saved||st.total} frame(s) saved to ${subdir}`;
        } else if (st.state === 'cancelled') {
          statusEl().textContent = 'Cancelled';
        } else if (st.state === 'error') {
          statusEl().textContent = `Error: ${st.error||'unknown'}`;
        }
      }
    });
  } catch (e) {
    statusEl().textContent = `Error: ${e.message}`;
  } finally {
    el('start').disabled = false;
    el('cancel').disabled = true;
  }
}

el('start').addEventListener('click', startExport);

// Populate presets and wire selection
async function loadPresets(){
  try {
    const r = await fetch('./presets.json', { cache:'no-store' });
    const list = await r.json();
    const sel = el('preset');
    sel.innerHTML = '';
    for (const p of list){
      const opt = document.createElement('option');
      opt.value = p.id; opt.textContent = p.label; opt.dataset.cx = p.cx; opt.dataset.cy = p.cy; opt.dataset.span = p.span;
      sel.appendChild(opt);
    }
    sel.addEventListener('change', ()=>{
      const o = sel.selectedOptions[0]; if(!o) return;
      el('cx').value = o.dataset.cx || el('cx').value;
      el('cy').value = o.dataset.cy || el('cy').value;
      el('span').value = o.dataset.span || el('span').value;
      previewFrame(pvFrame);
    });
  } catch {}
}
// Defer loading presets until DOM is ready so #preset exists

// Optional: hook preview using the single-frame API
async function previewFrame(frame=0){
  if (!previewEnabled) { const s = el('pvStatus'); if (s) s.textContent = 'Preview off'; return; }
  console.log(`previewFrame called for frame ${frame}.`);
  const pv = el('preview');
  if (!pv) {
    console.error('Error: #preview element not found in previewFrame.');
    return;
  }
  const wEl = el('w');
  if (!wEl) {
    console.error('Error: #w element not found in previewFrame. It is null.');
    return;
  }
  const w = parseInt(wEl.value,10)||1280;
  const h = parseInt(el('h').value,10)||720;
  const cellW = parseInt(el('cellW').value,10)||8;
  const cellH = parseInt(el('cellH').value,10)||16;
  const fgColor = el('fg').value || '#00ff00';
  const bgColor = el('bg').value || '#000000';
  const cx = parseFloat(el('cx').value)||-0.743643887037151;
  const cy = parseFloat(el('cy').value)||0.13182590420533;
  const spanRaw = parseFloat(el('span').value);
  const spanBase = Number.isFinite(spanRaw) ? spanRaw : 2.5;
  const spanMin = 1e-6;
  const span0 = Math.max(spanMin, spanBase);
  const maxIter = parseInt(el('maxIter').value,10)||80;
  // Palette and hue shift may be defined in center pane only (palette2/hueShift2)
  const palette = (el('palette')?.value) ?? (el('palette2')?.value) ?? 'rainbow';
  const hueShift = parseInt((el('hueShift')?.value ?? el('hueShift2')?.value ?? '0'),10)||0;
  const autoZoom = el('autoZoom').value === '1';
  let zoomFac = parseFloat(el('zoomFac').value);
  if (!Number.isFinite(zoomFac)) zoomFac = 0.985;
  zoomFac = Math.min(0.9999, Math.max(0.90, zoomFac));
  const excludeBlack = !!el('excludeBlack')?.checked;
  const trimPct = Math.max(0, Math.min(20, parseFloat(el('trimPct')?.value||'0')||0));
  const levels = Math.max(0, Math.min(256, parseInt(el('levels')?.value||'0',10)||0));
  const palMinLuma = Math.max(0, Math.min(100, parseFloat(el('palMinLuma')?.value||'0')||0));
  const mode = (el('mode')?.value)||'image';
  const asciiRamp = currentAsciiRamp();
  const asciiLevels = parseInt(el('asciiLevels')?.value||'0',10)||0;
  const c = pv; const ctx = c.getContext('2d'); c.width = w; c.height = h; ctx.clearRect(0,0,w,h); ctx.fillStyle = bgColor; ctx.fillRect(0,0,w,h);
  const spanNow = autoZoom ? Math.max(spanMin, span0 * Math.pow(zoomFac, frame)) : span0;
  const aspect = h / w;
  // Optional recentering along the X axis only (keep CY fixed)
  let cxUse = cx, cyUse = cy;
  if (el('recenter')?.checked) {
    try {
      const halfW = spanNow/2;
      const samples = 201; // denser scan for stability
      let sumWX = 0, sumW = 0;
      const gamma = 6; // bias weight toward near-escape samples
      for (let ix=0; ix<samples; ix++){
        const t = ix/(samples-1);
        const cr = (cx - halfW) + t*(2*halfW);
        const it = iterate(cr, cy, maxIter);
        if (it>0 && it<maxIter){
          const rel = it/(maxIter-1);
          const w = Math.pow(rel, gamma);
          sumWX += cr * w; sumW += w;
        }
      }
      if (sumW>0) {
        const cxTarget = sumWX / sumW;
        const alpha = 0.5; // smoothing
        if (!Number.isFinite(_recenterPrevCX)) {
          cxUse = cxTarget; _recenterPrevCX = cxTarget;
        } else {
          cxUse = (1-alpha)*_recenterPrevCX + alpha*cxTarget;
          _recenterPrevCX = cxUse;
        }
      }
    } catch {}
  } else {
    _recenterPrevCX = NaN;
  }
  const xmin = cxUse - spanNow/2;
  const xmax = cxUse + spanNow/2;
  const ymin = cyUse - (spanNow*aspect)/2;
  const ymax = cyUse + (spanNow*aspect)/2;
  // Effective palette after luma threshold
  const palEff = (()=>{
    try{
      if (!builtPalette || builtPalette.length===0 || palMinLuma<=0) return builtPalette;
      const thr = palMinLuma/100;
      const f = builtPalette.filter(([r,g,b])=>{
        const y = 0.2126*(r/255) + 0.7152*(g/255) + 0.0722*(b/255);
        return y >= thr;
      });
      return f.length>0 ? f : builtPalette;
    }catch{return builtPalette}
  })();
  if (mode === 'ascii' || mode === 'semi') {
    await ensureHeaderFontLoaded(el('fontHdr')?.options[el('fontHdr')?.selectedIndex||0]);
    const cols = Math.max(1, Math.floor(w / cellW));
    const rows = Math.max(1, Math.floor(h / cellH));
    const ramp = [...(asciiRamp||' .:-=+*#%@')];
    ctx.setTransform(1,0,0,1,0,0);
    ctx.textBaseline = 'alphabetic';
    // Use a base font and scale to fit exact cellW/cellH to avoid drift/bloat
    const basePx = 64;
    ctx.font = `${basePx}px ${headerFontFamily||'monospace'}`;
    const m = ctx.measureText('M');
    const mh = (m.actualBoundingBoxAscent||basePx*0.8) + (m.actualBoundingBoxDescent||basePx*0.2);
    const mw = m.width || basePx*0.6;
    const scaleX = cellW / mw;
    const scaleY = cellH / mh;
    // Optional histogram pass for normalization over ASCII samples
    let lo=0, hi=maxIter-1;
    if (excludeBlack || trimPct>0 || levels>1){
      const hist = new Array(maxIter).fill(0);
      let total=0;
      for (let r=0;r<rows;r++){
        const py0 = r*cellH + Math.floor(cellH/2);
        const ci0 = ymax - (py0/(h-1))*(ymax-ymin);
        for (let cix=0;cix<cols;cix++){
          const px0 = cix*cellW + Math.floor(cellW/2);
          const cr0 = xmin + (px0/(w-1))*(xmax-xmin);
          const it0 = iterate(cr0, ci0, maxIter);
          if (it0>=0 && it0<maxIter){ hist[it0]++; total++; }
        }
      }
      let cut = Math.round(total * (trimPct/100));
      let acc=0; lo=0; while(lo<maxIter-1 && acc+hist[lo] <= cut){ acc+=hist[lo]; lo++; }
      acc=0; hi=maxIter-1; while(hi>lo && acc+hist[hi] <= cut){ acc+=hist[hi]; hi--; }
      if (hi<=lo){ lo=0; hi=maxIter-1; }
    }

    for (let r=0;r<rows;r++){
      const py = r*cellH + Math.floor(cellH/2);
      const ci = ymax - (py/(h-1))*(ymax-ymin);
      for (let cix=0;cix<cols;cix++){
        const px = cix*cellW + Math.floor(cellW/2);
        const cr = xmin + (px/(w-1))*(xmax-xmin);
        const it = iterate(cr, ci, maxIter);
        let rel = relFromIter(it, lo, hi, maxIter, levels);
        if (asciiLevels>1) { const steps=asciiLevels-1; rel = Math.round(rel*steps)/steps; }
        const idx = Math.max(0, Math.min(ramp.length-1, Math.floor(rel*(ramp.length-1)+1e-6)));
        if (mode==='semi'){
          const ciTop = ymax - ((r*cellH + Math.floor(cellH/4))/(h-1))*(ymax-ymin);
          const ciBot = ymax - ((r*cellH + Math.floor(3*cellH/4))/(h-1))*(ymax-ymin);
          const itTop = iterate(cr, ciTop, maxIter); const itBot = iterate(cr, ciBot, maxIter);
          const itTopEq = Math.max(0, Math.min(maxIter-1, Math.round(relFromIter(itTop, lo, hi, maxIter, levels)*(maxIter-1))));
          const itBotEq = Math.max(0, Math.min(maxIter-1, Math.round(relFromIter(itBot, lo, hi, maxIter, levels)*(maxIter-1))));
          const top = mapPalette(colorFor(itTopEq, maxIter, palette, hueShift), palEff, !!el('useLab')?.checked);
          const bot = mapPalette(colorFor(itBotEq, maxIter, palette, hueShift), palEff, !!el('useLab')?.checked);
          ctx.fillStyle = `rgb(${bot[0]},${bot[1]},${bot[2]})`; ctx.fillRect(cix*cellW, r*cellH, cellW, cellH);
          ctx.fillStyle = `rgb(${top[0]},${top[1]},${top[2]})`; ctx.fillRect(cix*cellW, r*cellH, cellW, Math.floor(cellH/2));
        } else {
          const itEq = Math.max(0, Math.min(maxIter-1, Math.round(rel*(maxIter-1))));
          const col = mapPalette(colorFor(itEq, maxIter, palette, hueShift), palEff, !!el('useLab')?.checked);
          ctx.fillStyle = `rgb(${col[0]},${col[1]},${col[2]})`;
          ctx.save();
          ctx.translate(cix*cellW, r*cellH + mh*scaleY);
          ctx.scale(scaleX, scaleY);
          ctx.fillText(ramp[idx], 0, 0);
          ctx.restore();
        }
      }
    }
  } else {
    // Build histogram on a downsampled grid if requested, to get lo/hi
    let lo = 0, hi = maxIter-1;
    if (excludeBlack || trimPct>0 || levels>1){
      const hist = new Array(maxIter).fill(0);
      let total=0;
      const stride = (w*h>400000) ? 3 : 1;
      for (let y=0; y<h; y+=stride){
        const ci0 = ymax - (y/(h-1))*(ymax-ymin);
        for (let x=0; x<w; x+=stride){
          const cr0 = xmin + (x/(w-1))*(xmax-xmin);
          const it0 = iterate(cr0, ci0, maxIter);
          if (it0>=0 && it0<maxIter){ hist[it0]++; total++; }
        }
      }
      let cut = Math.round(total * (trimPct/100));
      let acc=0; lo=0; while(lo<maxIter-1 && acc+hist[lo] <= cut){ acc+=hist[lo]; lo++; }
      acc=0; hi=maxIter-1; while(hi>lo && acc+hist[hi] <= cut){ acc+=hist[hi]; hi--; }
      if (hi<=lo){ lo=0; hi=maxIter-1; }
    }
    const img = ctx.createImageData(w,h);
    let p=0;
    for (let y=0;y<h;y++){
      const ci = ymax - (y/(h-1))*(ymax-ymin);
      for (let x=0;x<w;x++){
        const cr = xmin + (x/(w-1))*(xmax-xmin);
        const it = iterate(cr, ci, maxIter);
        const rel = relFromIter(it, lo, hi, maxIter, levels);
        const itEq = Math.max(0, Math.min(maxIter-1, Math.round(rel*(maxIter-1))));
        const rgb = mapPalette(colorFor(itEq, maxIter, palette, hueShift), palEff, !!el('useLab')?.checked);
        img.data[p++]=rgb[0]; img.data[p++]=rgb[1]; img.data[p++]=rgb[2]; img.data[p++]=255;
      }
    }
    ctx.putImageData(img,0,0);
  }
  // Optional axes overlay aligned to grid cells, origin at canvas center
  if (el('showAxes')?.checked) {
    try {
      ctx.save();
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 1;
      ctx.strokeStyle = '#ffffff';
      // Snap axes to nearest grid lines
      const xAxis = Math.round((w/2)/cellW)*cellW;
      const yAxis = Math.round((h/2)/cellH)*cellH;
      // Draw axes
      ctx.beginPath();
      ctx.moveTo(0, yAxis + 0.5);
      ctx.lineTo(w, yAxis + 0.5);
      ctx.moveTo(xAxis + 0.5, 0);
      ctx.lineTo(xAxis + 0.5, h);
      ctx.stroke();
      // Labels (+/-) near origin and ends
      ctx.fillStyle = '#ffffff';
      ctx.font = '12px system-ui, sans-serif';
      ctx.textBaseline = 'top';
      // +X and -X
      ctx.fillText('+', Math.min(w-12, xAxis + cellW*2), Math.max(0, yAxis + 2));
      ctx.fillText('−', Math.max(0, xAxis - cellW*2), Math.max(0, yAxis + 2));
      // +Y (up) and −Y (down); canvas Y grows downwards, so invert labels
      ctx.textBaseline = 'alphabetic';
      ctx.fillText('+', Math.max(0, xAxis + 2), Math.max(12, yAxis - cellH*2));
      ctx.fillText('−', Math.max(0, xAxis + 2), Math.min(h-2, yAxis + cellH*2));
      ctx.restore();
    } catch {}
  }
  el('pvStatus').textContent = `Frame ${frame}`;
}

// Header: format select
function populateFormats(){
  const sel = el('format'); if (!sel) return;
  sel.innerHTML = '';
  for (const key of Object.keys(RESOLUTIONS)){
    const opt = document.createElement('option');
    opt.value = key; opt.textContent = RESOLUTIONS[key].label;
    sel.appendChild(opt);
  }
  sel.value = 'hd';
  const hd = RESOLUTIONS.hd; el('w').value = String(hd.w); el('h').value = String(hd.h);
  sel.addEventListener('change', ()=>{
    const k = sel.value; const r = RESOLUTIONS[k]; if (!r) return; el('w').value = String(r.w); el('h').value = String(r.h); previewFrame(pvFrame);
  });
}

// Frame controls
let pvFrame = 0, playing = false, playHandle = 0;
async function playLoop(){
  if (!playing || !previewEnabled) return;
  pvFrame++;
  // Await preview to finish so we don't endlessly abort in-flight fetches
  await previewFrame(pvFrame);
  if (!playing || !previewEnabled) return;
  playHandle = setTimeout(()=>requestAnimationFrame(playLoop), 1000/25);
}

function bindPreviewControls(){
  const pv = el('preview');
  pv.addEventListener('click', async ()=>{ pvFrame++; await previewFrame(pvFrame); });
  el('prev').addEventListener('click', async ()=>{ pvFrame = Math.max(0, pvFrame-1); await previewFrame(pvFrame); });
  el('next').addEventListener('click', async ()=>{ pvFrame++; await previewFrame(pvFrame); });
  el('force').addEventListener('click', async ()=>{ await previewFrame(pvFrame); });
  el('restart').addEventListener('click', async ()=>{ pvFrame = 0; await previewFrame(pvFrame); });
  el('savePng').addEventListener('click', async ()=>{
    try {
      const w = parseInt(el('w').value,10)||1280;
      const h = parseInt(el('h').value,10)||720;
      const cellW = parseInt(el('cellW').value,10)||8;
      const cellH = parseInt(el('cellH').value,10)||16;
      const fgColor = el('fg').value || '#00ff00';
      const bgColor = el('bg').value || '#000000';
      const cx = parseFloat(el('cx').value)||-0.743643887037151;
      const cy = parseFloat(el('cy').value)||0.13182590420533;
      const spanRaw = parseFloat(el('span').value);
      const spanBase = Number.isFinite(spanRaw) ? spanRaw : 2.5;
      const span0 = Math.max(1e-6, spanBase);
      const maxIter = parseInt(el('maxIter').value,10)||80;
      const autoZoom = el('autoZoom').value === '1';
      let zoomFac = parseFloat(el('zoomFac').value); if (!Number.isFinite(zoomFac)) zoomFac = 0.985; zoomFac = Math.min(0.9999, Math.max(0.90, zoomFac));
      const payload = {
        master: { w, h, cellW, cellH, fgColor, bgColor },
        gen: {
          name: 'mandelbrot',
          params: {
            cx, cy, span: span0, maxIter, autoZoom, zoomFac,
            palette: (el('palette')?.value) ?? (el('palette2')?.value) ?? 'rainbow',
            hueShift: parseInt((el('hueShift')?.value ?? el('hueShift2')?.value ?? '0'),10)||0,
            mode: (el('mode')?.value)||'image',
            asciiRamp: currentAsciiRamp(),
            asciiLevels: parseInt(el('asciiLevels')?.value||'0',10)||0,
            fontId: currentFontId,
            paletteColors: builtPalette,
            useLab: !!el('useLab')?.checked,
            recenter: !!el('recenter')?.checked,
            excludeBlack: !!el('excludeBlack')?.checked,
            trimPercent: Math.max(0, Math.min(20, parseFloat(el('trimPct')?.value||'0')||0)),
            levels: Math.max(0, Math.min(256, parseInt(el('levels')?.value||'0',10)||0)),
            paletteMinLuma: Math.max(0, Math.min(100, parseFloat(el('palMinLuma')?.value||'0')||0))
          }
        },
        frame: pvFrame
      };
      const resp = await fetch('/api/render-generator-frame', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload) });
      if (!resp.ok) throw new Error(await resp.text());
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `frame${String(pvFrame).padStart(3,'0')}.png`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(()=> URL.revokeObjectURL(url), 1000);
    } catch (e) { console.error('Save PNG failed:', e); }
  });
  // Predict when center falls into black (iter reaches max)
  el('checkHorizon').addEventListener('click', async ()=>{
    try{
      const w = parseInt(el('w').value,10)||1280;
      const h = parseInt(el('h').value,10)||720;
      const cellW = parseInt(el('cellW').value,10)||8;
      const cellH = parseInt(el('cellH').value,10)||16;
      const cx0 = parseFloat(el('cx').value)||-0.743643887037151;
      const cy0 = parseFloat(el('cy').value)||0.13182590420533;
      const spanRaw = parseFloat(el('span').value); const spanBase = Number.isFinite(spanRaw)?spanRaw:2.5; const spanMin=1e-6; const spanStart=Math.max(spanMin, spanBase);
      const maxIter = parseInt(el('maxIter').value,10)||80;
      const autoZoom = el('autoZoom').value === '1';
      let zoomFac = parseFloat(el('zoomFac').value); if(!Number.isFinite(zoomFac)) zoomFac=0.985; zoomFac = Math.min(0.9999, Math.max(0.90, zoomFac));
      const recenterOn = !!el('recenter')?.checked;
      const aspect = h / w;
      const startF = pvFrame;
      const look = 2000;
      let cxPrev = _recenterPrevCX; let hasPrev = Number.isFinite(cxPrev);
      let cxUse = cx0;
      for (let f=0; f<look; f++){
        const frame = startF + f;
        const spanNow = autoZoom ? Math.max(spanMin, spanStart * Math.pow(zoomFac, frame)) : spanStart;
        if (recenterOn){
          // Weighted recenter along X at y=cy0 (same as preview)
          const halfW = spanNow/2; const samples = 201; let sumWX=0, sumW=0;
          for (let ix=0; ix<samples; ix++){
            const t = ix/(samples-1); const cr=(cx0-halfW)+t*(2*halfW); const it=iterate(cr, cy0, maxIter);
            if (it>0 && it<maxIter){ const rel=it/(maxIter-1); const wgt=Math.pow(rel,6); sumWX+=cr*wgt; sumW+=wgt; }
          }
          if (sumW>0){ const cxT=sumWX/sumW; const alpha=0.5; if (!hasPrev){ cxUse=cxT; cxPrev=cxT; hasPrev=true; } else { cxUse=(1-alpha)*cxPrev + alpha*cxT; cxPrev=cxUse; } }
        } else { cxUse = cx0; }
        // Center pixel corresponds to (cxUse, cy0)
        const itC = iterate(cxUse, cy0, maxIter);
        if (itC >= maxIter){ const msg = `Black in ${f} frame(s)`; const hs = document.getElementById('horizonStatus'); if (hs) hs.textContent = msg; _horizonStatusTS = Date.now(); return; }
      }
      const hs = document.getElementById('horizonStatus'); if (hs) hs.textContent = `Clear for 2000 frames`;
      _horizonStatusTS = Date.now();
    }catch(e){ console.error('checkHorizon failed:', e); }
  });
  el('play').addEventListener('click', ()=>{
    playing = !playing;
    el('play').textContent = playing ? 'Pause' : 'Play';
    if (playing){ if (previewEnabled) playLoop(); } else { clearTimeout(playHandle); }
  });
  // Header: preview toggle kill switch
  el('pvToggle')?.addEventListener('click', ()=>{
    previewEnabled = !previewEnabled;
    el('pvToggle').textContent = `Preview: ${previewEnabled ? 'On' : 'Off'}`;
    if (!previewEnabled) {
      playing = false; el('play').textContent = 'Play';
      if (playHandle) clearTimeout(playHandle);
      if (pvAbortCtrl) { try { pvAbortCtrl.abort(); } catch {} }
      const s = el('pvStatus'); if (s) s.textContent = 'Preview off';
    } else {
      previewFrame(pvFrame);
    }
  });
  // ASCII controls
  el('asciiPattern')?.addEventListener('change', ()=>{ const m=el('mode'); if (m && m.value!=='ascii'){ m.value='ascii'; } previewFrame(pvFrame); });
  el('asciiLevels')?.addEventListener('input', ()=> previewFrame(pvFrame));
  el('excludeBlack')?.addEventListener('change', ()=> previewFrame(pvFrame));
  el('trimPct')?.addEventListener('input', ()=> previewFrame(pvFrame));
  el('levels')?.addEventListener('input', ()=> previewFrame(pvFrame));
  el('palMinLuma')?.addEventListener('input', ()=> previewFrame(pvFrame));
  // Reset view
  el('resetView')?.addEventListener('click', async ()=>{
    el('cx').value = String(-0.743643887037151);
    el('cy').value = String(0.13182590420533);
    el('span').value = String(2.5);
    el('maxIter').value = String(80);
    el('autoZoom').value = '1';
    el('zoomFac').value = String(0.985);
    pvFrame = 0;
    await previewFrame(pvFrame);
  });
  // Keyboard shortcuts: ← → Space
  window.addEventListener('keydown', async (e)=>{
    if (e.key === 'ArrowRight') { pvFrame++; await previewFrame(pvFrame); e.preventDefault(); }
    else if (e.key === 'ArrowLeft') { pvFrame = Math.max(0, pvFrame-1); await previewFrame(pvFrame); e.preventDefault(); }
    else if (e.key === ' ') { e.preventDefault(); el('play').click(); }
  });
  // Tabs in lower pane
  const tabs = [ ['tab-palette','pane-palette'], ['tab-export','pane-export'], ['tab-queue','pane-queue'] ];
  for (const [tb, pn] of tabs) {
    const btn = el(tb), pane = el(pn);
    btn?.addEventListener('click', ()=>{
      for (const [tb2, pn2] of tabs) { el(tb2)?.classList.remove('active'); el(pn2).style.display = pn2===pn ? '' : 'none'; }
      btn.classList.add('active');
    });
  }
  // Palette sync
  const pal2 = el('palette2'); const hs2 = el('hueShift2');
  pal2?.addEventListener('change', ()=> previewFrame(pvFrame));
  hs2?.addEventListener('input', ()=> previewFrame(pvFrame));
  el('showAxes')?.addEventListener('change', ()=> previewFrame(pvFrame));
  // Built palettes (Strobos library)
  el('loadPalettes')?.addEventListener('click', async ()=>{
    try {
      const r = await fetch('/palettes/palettes.json', { cache:'no-store' });
      if (!r.ok) return;
      const db = await r.json();
      const sel = el('paletteBuilt'); if (!sel) return;
      sel.innerHTML = '';
      db.sort((a,b)=>((a.palette||'').localeCompare(b.palette||'')));
      db.forEach((rec, i)=>{
        const opt = document.createElement('option');
        const count = rec.colors ? rec.colors.length : 0;
        const name = ((rec.system? (rec.system + ' / ') : '') + (rec.palette||`Palette ${i}`)).trim();
        opt.value = String(i);
        opt.textContent = `${name} (${count})`;
        sel.appendChild(opt);
      });
      sel.onchange = ()=>{
        const idx = parseInt(sel.value,10)||0;
        const rec = db[idx];
        builtPalette = Array.isArray(rec?.colors) ? rec.colors.map(c=> hexToRgbTriplet(c.hex)) : [];
        renderPaletteSwatches(builtPalette);
        previewFrame(pvFrame);
      };
      if (db.length>0) { sel.selectedIndex = 0; builtPalette = db[0].colors.map(c=> hexToRgbTriplet(c.hex)); renderPaletteSwatches(builtPalette); }
      previewFrame(pvFrame);
    } catch {}
  });
  el('useLab')?.addEventListener('change', ()=>{ paletteUseLab = !!el('useLab').checked; previewFrame(pvFrame); });
  // Export controls in pane mirror main
  const map = [['from2','from'], ['to2','to'], ['subdir2','subdir'], ['prefix2','prefix'], ['pad2','pad'], ['workers2','workers']];
  map.forEach(([a,b])=>{ const A=el(a),B=el(b); if(A&&B){ A.addEventListener('input', ()=>{ B.value=A.value; }); B.addEventListener('input', ()=>{ A.value=B.value; }); }});
  el('start2')?.addEventListener('click', ()=> el('start')?.click());
  el('cancel2')?.addEventListener('click', ()=> el('cancel')?.click());
  // Header cell size mirrors
  const map2 = [['cellW_hdr','cellW'], ['cellH_hdr','cellH']];
  map2.forEach(([a,b])=>{ const A=el(a),B=el(b); if(A&&B){ A.addEventListener('input', ()=>{ B.value=A.value; previewFrame(pvFrame); }); B.addEventListener('input', ()=>{ A.value=B.value; }); }});
  // Sync toggle: when turned on, re-pull values from Glyphs settings
  el('syncCell')?.addEventListener('change', ()=>{ if (el('syncCell').checked) { syncFromGlyphsSettings().then(()=>previewFrame(pvFrame)); } });
}

document.addEventListener('DOMContentLoaded', () => {
  console.log('DOMContentLoaded fired. Initializing Gonia.');
  populateFormats();
  bindPreviewControls();
  loadPresets();
  // Sync cell size and colors from Glyphs saved settings
  syncFromGlyphsSettings().then(()=>{
    console.log('Synced master from Glyphs settings.');
  }).catch(()=>{});
  // Populate header font selector (fallback if no glyphs state yet)
  populateHeaderFonts().catch(()=>{});
  console.log('Calling previewFrame(0) from DOMContentLoaded.');
  previewFrame(0);
});

function hexToRgbTriplet(hex){
  try {
    const s = String(hex||'').trim();
    const h = s[0]==='#' ? s.slice(1) : s;
    const norm = h.length===3 ? h.split('').map(ch=>ch+ch).join('') : h;
    const v = parseInt(norm, 16);
    return [ (v>>16)&255, (v>>8)&255, v&255 ];
  } catch { return [255,255,255]; }
}

function renderPaletteSwatches(colors){
  try {
    const host = el('paletteSwatches'); if (!host) return;
    host.innerHTML = '';
    const arr = Array.isArray(colors) ? colors : [];
    for (const c of arr){
      const [r,g,b] = c;
      const sw = document.createElement('div');
      sw.title = `rgb(${r},${g},${b})`;
      sw.style.cssText = 'width:16px;height:16px;border-radius:3px;border:1px solid #cbd5e1;';
      sw.style.background = `rgb(${r},${g},${b})`;
      host.appendChild(sw);
    }
  } catch {}
}

// --- Client-side Mandelbrot helpers ---
function relFromIter(it, lo, hi, maxIter, levels){
  if (it>=maxIter){ return 0; }
  if (hi>lo){ let rel = (it - lo) / (hi - lo); if (levels>1){ const steps=levels-1; rel = Math.round(rel*steps)/steps; } return Math.max(0, Math.min(1, rel)); }
  return maxIter>1 ? Math.max(0, Math.min(1, it/(maxIter-1))) : 0;
}
function iterate(cr, ci, maxIter){ let zr=0.0, zi=0.0, it=0; while((zr*zr+zi*zi)<=4.0 && it<maxIter){ const tmp = zr*zr - zi*zi + cr; zi = 2.0*zr*zi + ci; zr = tmp; it++; } return it; }
function hsvToRgb(h,s,v){ if(s<=0) { const c=Math.round(v*255); return [c,c,c]; } const h6=h*6; const i=Math.floor(h6); const f=h6-i; const p=v*(1-s); const q=v*(1-s*f); const t=v*(1-s*(1-f)); let r,g,b; switch(i%6){ case 0: r=v; g=t; b=p; break; case 1: r=q; g=v; b=p; break; case 2: r=p; g=v; b=t; break; case 3: r=p; g=q; b=v; break; case 4: r=t; g=p; b=v; break; default: r=v; g=p; b=q; } return [Math.round(r*255),Math.round(g*255),Math.round(b*255)]; }
function colorFor(iter, maxIter, palette, hueShift){ if (iter>=maxIter) return [0,0,0]; const cyc=180; const idx=(iter + (hueShift|0)) % cyc; if (palette==='gray'||palette==='grayscale'){ const v = Math.round(idx*255/(cyc-1)); return [v,v,v]; } if(palette==='fire'){ if(idx<cyc/2){ const t = idx/(cyc/2); const r=Math.round(80+100*t), g=Math.round(0+40*t), b=0; return [r,g,b]; } const t=(idx-cyc/2)/(cyc/2); const r=Math.round(180+75*t), g=Math.round(60+140*t), b=0; return [r,g,b]; } const h = idx/cyc; return hsvToRgb(h,1,1); }
const paletteLabCache = new WeakMap();
function mapPalette(rgb, pal, useLab){
  if (!pal || pal.length===0) return rgb;
  const [r, g, b] = rgb;
  if (!useLab) {
    let bestI = 0; let bestD = 1e18;
    for (let i=0;i<pal.length;i++){
      const c = pal[i]; const dr=r-c[0], dg=g-c[1], db=b-c[2];
      const d = dr*dr + dg*dg + db*db;
      if (d < bestD){ bestD = d; bestI = i; if (d === 0) break; }
    }
    return pal[bestI];
  }
  const palLab = (()=>{
    let cached = paletteLabCache.get(pal);
    if (!cached) {
      cached = pal.map(([pr, pg, pb])=> rgbToLab(pr, pg, pb));
      paletteLabCache.set(pal, cached);
    }
    return cached;
  })();
  const [L,a,b2] = rgbToLab(r, g, b);
  let best = 0; let bestDist = Infinity;
  for (let i=0;i<palLab.length;i++){
    const [pL, pA, pB] = palLab[i];
    const dL = L - pL;
    const dA = a - pA;
    const dB = b2 - pB;
    const dist = dL*dL + dA*dA + dB*dB;
    if (dist < bestDist){ bestDist = dist; best = i; if (dist === 0) break; }
  }
  return pal[best];
}
function rgbToLab(r, g, b){
  const R = srgbToLinear(r);
  const G = srgbToLinear(g);
  const B = srgbToLinear(b);
  const X = R*0.4124564 + G*0.3575761 + B*0.1804375;
  const Y = R*0.2126729 + G*0.7151522 + B*0.0721750;
  const Z = R*0.0193339 + G*0.1191920 + B*0.9503041;
  const Xn = 0.95047, Yn = 1.0, Zn = 1.08883;
  const fx = labPivot(X / Xn);
  const fy = labPivot(Y / Yn);
  const fz = labPivot(Z / Zn);
  const L = 116*fy - 16;
  const a = 500 * (fx - fy);
  const b2 = 200 * (fy - fz);
  return [L, a, b2];
}
function srgbToLinear(c){
  const cs = c / 255;
  return cs <= 0.04045 ? cs / 12.92 : Math.pow((cs + 0.055) / 1.055, 2.4);
}
function labPivot(t){
  const e = 0.008856;
  const k = 903.3;
  return t > e ? Math.cbrt(t) : (k * t + 16) / 116;
}
async function ensureHeaderFontLoaded(opt){ try{ if(!opt) return; const path=opt.dataset.path; if(!path) return; const family = `GoniaHdr_${(opt.dataset.label||opt.value||'font').replace(/[^a-zA-Z0-9_-]/g,'_')}`; if (headerFontFamily===family) return; const ff = new FontFace(family, `url(${path})`); await ff.load(); document.fonts.add(ff); headerFontFamily = `'${family}', monospace`; }catch(e){ headerFontFamily='monospace'; }}
