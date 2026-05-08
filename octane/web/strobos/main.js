// Sandbox image/video processor: grayscale -> levels -> mosaic -> posterize -> palette
import { STORAGE_KEY, RESOLUTIONS } from '../modules/config.js';
import { suggestNextSubdir } from '../modules/export-utils.js';
import { runExportJob } from '../modules/exporter.js';

const APP_PREFIX = 'strobos';
const EXPORT_SAVE_BASE = '/mnt/raid0/octane/exports/strobos';
const FOOTAGE_PREFIX = 'footage_';
const FOOTAGE_PAD = 6;

function formatFootageFilename(frame) {
  return `${FOOTAGE_PREFIX}${String(frame).padStart(FOOTAGE_PAD, '0')}.png`;
}

const slugifyProject = (value) => {
  const raw = (value || '').trim();
  let slug = raw.replace(/\s+/g, '-').replace(/[^a-zA-Z0-9_-]/g, '') || 'project';
  if (slug.toLowerCase().startsWith(`${APP_PREFIX}-`)) {
    slug = slug.slice(APP_PREFIX.length + 1) || 'project';
  } else if (slug.toLowerCase() === APP_PREFIX) {
    slug = 'project';
  }
  return slug.toLowerCase();
};

const getScopedProjectName = () => `${APP_PREFIX}-${slugifyProject(els.projectNameHdr?.value || 'project')}`;

const ensureScopedSubdir = (subdir) => {
  const clean = (subdir || '').trim().replace(/^\/+/, '').replace(/\/+$/, '');
  const scopedProject = getScopedProjectName();
  if (!clean) {
    return `${scopedProject}/footage001`;
  }

  const parts = clean.split('/').filter(Boolean);
  const first = (parts[0] || '').toLowerCase();
  const scopedLower = scopedProject.toLowerCase();
  const prefixLower = `${APP_PREFIX}-`;

  if (first === scopedLower) {
    parts.shift();
  } else if (first.startsWith(prefixLower)) {
    parts.shift();
  }

  const re = /^footage(\d+)$/i;
  let suffix = '001';
  if (parts.length) {
    const match = parts[0].match(re);
    if (match) {
      const num = parseInt(match[1], 10);
      if (Number.isFinite(num) && num > 0) {
        suffix = String(num).padStart(3, '0');
      }
    }
  }
  return `${scopedProject}/footage${suffix}`;
};

const els = {
  file: document.getElementById('file'),
  pick: document.getElementById('pick'),
  drop: document.getElementById('drop'),
  outW: document.getElementById('outW'),
  outH: document.getElementById('outH'),
  fit: document.getElementById('fit'),
  align: document.getElementById('align'),
  doGray: document.getElementById('doGray'),
  doLevels: document.getElementById('doLevels'),
  lvlB: document.getElementById('lvlB'),
  lvlG: document.getElementById('lvlG'),
  lvlW: document.getElementById('lvlW'),
  invert: document.getElementById('invert'),
  blkW: document.getElementById('blkW'),
  blkH: document.getElementById('blkH'),
  doMosaic: document.getElementById('doMosaic'),
  linkUnit: document.getElementById('linkUnit'),
  unitInfo: document.getElementById('unitInfo'),
  postL: document.getElementById('postL'),
  doPoster: document.getElementById('doPoster'),
  palMode: document.getElementById('palMode'),
  doPalette: document.getElementById('doPalette'),
  // Solo/Mute toggles per DSP
  soloLevels: document.getElementById('soloLevels'),
  muteLevels: document.getElementById('muteLevels'),
  soloMosaic: document.getElementById('soloMosaic'),
  muteMosaic: document.getElementById('muteMosaic'),
  soloPoster: document.getElementById('soloPoster'),
  mutePoster: document.getElementById('mutePoster'),
  soloPalette: document.getElementById('soloPalette'),
  mutePalette: document.getElementById('mutePalette'),
  useLab: document.getElementById('useLab'),
  addColor: document.getElementById('addColor'),
  clearColors: document.getElementById('clearColors'),
  colors: document.getElementById('colors'),
  builtPal: document.getElementById('builtPal'),
  customPal: document.getElementById('customPal'),
  builtSelect: document.getElementById('builtSelect'),
  loadPalettes: document.getElementById('loadPalettes'),
  palCount: document.getElementById('palCount'),
  builtPreviewWrap: document.getElementById('builtPreviewWrap'),
  builtPreviewTitle: document.getElementById('builtPreviewTitle'),
  builtPreview: document.getElementById('builtPreview'),
  palRangeLow: document.getElementById('palRangeLow'),
  palRangeHigh: document.getElementById('palRangeHigh'),
  saveSnapshot: document.getElementById('saveSnapshot'),
  savePNG: document.getElementById('savePNG'),
  exportSeq: document.getElementById('exportSeq'),
  cancelExport: document.getElementById('cancelExport'),
  scaleOut: document.getElementById('scaleOut'),
  serverDir: document.getElementById('serverDir'),
  rangeFrom: document.getElementById('rangeFrom'),
  rangeTo: document.getElementById('rangeTo'),
  gotoFrame: document.getElementById('gotoFrame'),
  totalFrames: document.getElementById('totalFrames'),
  cropOn: document.getElementById('cropOn'),
  cropRatio: document.getElementById('cropRatio'),
  cropAnchor: document.getElementById('cropAnchor'),
  sbPreset: document.getElementById('sbPreset'),
  sbAddPreset: document.getElementById('sbAddPreset'),
  stage: document.getElementById('stage'),
  zoom: document.getElementById('zoom'),
  zoomLabel: document.getElementById('zoomLabel'),
  zoomReset: document.getElementById('zoomReset'),
  vid: document.getElementById('vid'),
  play: document.getElementById('play'),
  pause: document.getElementById('pause'),
  navBack1: document.getElementById('navBack1'),
  navBack10: document.getElementById('navBack10'),
  navBack100: document.getElementById('navBack100'),
  navFwd1: document.getElementById('navFwd1'),
  navFwd10: document.getElementById('navFwd10'),
  navFwd100: document.getElementById('navFwd100'),
  frameInfo: document.getElementById('frameInfo'),
  importStatus: document.getElementById('importStatus'),
  exportStatus: document.getElementById('exportStatus'),
  exportProgress: document.getElementById('exportProgress'),
  workers: document.getElementById('workers'),
  meta: document.getElementById('meta'),
  overlayOn: document.getElementById('overlayOn'),
  overlayRefresh: document.getElementById('overlayRefresh'),
  overlayKey: document.getElementById('overlayKey'),
  overlayKeyColor: document.getElementById('overlayKeyColor'),
  overlayTol: document.getElementById('overlayTol'),
  projectNameHdr: document.getElementById('projectNameHdr'),
  // Order controls
  orderLevels: document.getElementById('orderLevels'),
  orderMosaic: document.getElementById('orderMosaic'),
  orderPoster: document.getElementById('orderPoster'),
  orderPalette: document.getElementById('orderPalette'),
  // Force refresh
  forceRefresh: document.getElementById('forceRefresh'),
  nukePage: document.getElementById('nukePage'),
  // Server source controls
  useServerFrames: document.getElementById('useServerFrames'),
  serverRoot: document.getElementById('serverRoot'),
  serverDirSelect: document.getElementById('serverDirSelect'),
  srvRangeAll: document.getElementById('srvRangeAll'),
  srvFrom: document.getElementById('srvFrom'),
  srvTo: document.getElementById('srvTo'),
  srvRefresh: document.getElementById('srvRefresh'),
  srvStatus: document.getElementById('srvStatus'),
  srvBusy: document.getElementById('srvBusy'),
  srvProgWrap: document.getElementById('srvProgWrap'),
  srvProgBar: document.getElementById('srvProgBar'),
  srvProgText: document.getElementById('srvProgText'),
};

const ctx = els.stage.getContext('2d', { willReadFrequently: true });
const work = document.createElement('canvas');
const wctx = work.getContext('2d', { willReadFrequently: true });
const WORKER_DEFAULT = 15;
const WORKER_MAX = 16;
const getWorkerCount = () => {
  const raw = parseInt(els.workers?.value ?? WORKER_DEFAULT, 10);
  const clamped = Number.isFinite(raw) ? Math.max(1, Math.min(WORKER_MAX, raw)) : WORKER_DEFAULT;
  if (els.workers) {
    els.workers.value = String(clamped);
  }
  return clamped;
};

const state = {
  srcType: null, // 'image'|'video'
  img: null,
  video: els.vid,
  duration: 0,
  fps: 30,
  palettesDb: null, // loaded JSON array
  builtPalette: null, // array of [r,g,b]
  currentPalette: null,
  posterManualLevels: null,
  zoomMode: 'auto',
  zoomScale: 1,
  snapshotSubdir: null,
  unitW: 0,
  unitH: 0,
  overlayImg: null,
  ids: null, // Uint8Array of palette indices for latest render
  serverMode: false,
  serverTotal: 0,
  isExporting: false,
  cancelExport: false,
};

// Sync canvas size from main app settings (localStorage).
function syncCanvasSizeFromMain() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const data = JSON.parse(raw);
    const w = (data && data.w)|0;
    const h = (data && data.h)|0;
    if (w > 0 && h > 0) {
      els.outW.value = String(w);
      els.outH.value = String(h);
      render();
    }
  } catch {}
}
window.addEventListener('storage', (e)=>{
  if (e.key === STORAGE_KEY) {
    syncCanvasSizeFromMain();
  }
});

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function hexToRgb(h) {
  if (!h) return [0,0,0];
  const s = h.startsWith('#') ? h.slice(1) : h;
  const v = s.length === 3 ? s.split('').map(c => c + c).join('') : s;
  const n = parseInt(v, 16);
  return [(n>>16)&255, (n>>8)&255, n&255];
}

function setCanvasSize(w, h) {
  els.stage.width = w|0; els.stage.height = h|0;
}

function fitRect(sw, sh, tw, th, mode, align='top-left') {
  if (mode === 'none') return { w: sw, h: sh, dx: 0, dy: 0, dw: sw, dh: sh };
  if (mode === 'stretch') return { w: tw, h: th, dx: 0, dy: 0, dw: tw, dh: th };
  const s = sw / sh;
  const t = tw / th;
  let dw, dh;
  if (mode === 'cover' ? s < t : s > t) {
    // width-bound for contain; height-bound for cover
    dw = mode === 'cover' ? tw : th * s;
    dh = mode === 'cover' ? tw / s : th;
  } else {
    dw = mode === 'cover' ? th * s : tw;
    dh = mode === 'cover' ? th : tw / s;
  }
  // Align within target rect
  let dx = 0, dy = 0;
  const ax = align.includes('left') ? 'left' : align.includes('right') ? 'right' : (align==='top' || align==='bottom' ? 'center' : align==='center' ? 'center' : 'center');
  const ay = align.includes('top') ? 'top' : align.includes('bottom') ? 'bottom' : (align==='left' || align==='right' ? 'center' : align==='center' ? 'center' : 'center');
  dx = ax==='left' ? 0 : ax==='right' ? (tw - dw) : (tw - dw)/2;
  dy = ay==='top' ? 0 : ay==='bottom' ? (th - dh) : (th - dh)/2;
  return { w: tw, h: th, dx, dy, dw, dh };
}

function ensureWork(w, h) {
  if (work.width !== w || work.height !== h) {
    work.width = w; work.height = h;
  }
}

function getCustomPalette() {
  const inputs = [...els.colors.querySelectorAll('input[type="color"]')];
  return inputs.map(i => hexToRgb(i.value));
}

function getBuiltPalette() {
  return state.builtPalette || [];
}

function currentPalette() {
  const mode = els.palMode.value;
  if (mode === 'custom') return getCustomPalette();
  if (mode === 'built') return getBuiltPalette();
  return [];
}

function activePalette() {
  const base = currentPalette();
  if (!base || base.length === 0) return base;
  const len = base.length;
  const { start, end, count } = getPaletteRangeSettings(len);
  if (count <= 0) return [];
  if (count >= len) return base.slice();
  if (start <= end) return base.slice(start, end + 1);
  const first = base.slice(start);
  const second = base.slice(0, end + 1);
  return first.concat(second);
}

function applyGrayLevels(imgData, doGray, b, gamma, w) {
  const d = imgData.data;
  const g = clamp(gamma/100, 0.1, 3.0);
  const inv = 1 / (w - b || 1);
  for (let i=0; i<d.length; i+=4) {
    let r=d[i], gch=d[i+1], bch=d[i+2];
    let L = doGray ? (0.299*r + 0.587*gch + 0.114*bch)|0 : null;
    if (doGray) { r = gch = bch = L; }
    // Levels: normalize, gamma, expand
    r = clamp(((r - b) * inv), 0, 1);
    gch = clamp(((gch - b) * inv), 0, 1);
    bch = clamp(((bch - b) * inv), 0, 1);
    r = Math.pow(r, 1/g) * 255;
    gch = Math.pow(gch, 1/g) * 255;
    bch = Math.pow(bch, 1/g) * 255;
    d[i]=r; d[i+1]=gch; d[i+2]=bch;
  }
}

function invertImage(imgData) {
  const d = imgData.data;
  for (let i=0; i<d.length; i+=4) {
    d[i] = 255 - d[i];
    d[i+1] = 255 - d[i+1];
    d[i+2] = 255 - d[i+2];
  }
}

function parseRatio(str, outW, outH) {
  if (!str || str === 'output') return outW / outH;
  const [a,b] = String(str).split(':').map(Number);
  if (a>0 && b>0) return a/b;
  return outW / outH;
}

function computeCrop(sw, sh, ratio, anchor='top-left') {
  const srcRatio = sw / sh;
  if (Math.abs(srcRatio - ratio) < 1e-3) return { sx:0, sy:0, sw, sh };
  if (srcRatio > ratio) {
    // too wide -> crop width
    const cw = Math.round(sh * ratio);
    let sx;
    if (anchor.includes('left')) sx = 0; else if (anchor.includes('right')) sx = sw - cw; else sx = Math.round((sw - cw)/2);
    return { sx, sy:0, sw:cw, sh };
  } else {
    // too tall -> crop height
    const ch = Math.round(sw / ratio);
    let sy;
    if (anchor.includes('top')) sy = 0; else if (anchor.includes('bottom')) sy = sh - ch; else sy = Math.round((sh - ch)/2);
    return { sx:0, sy, sw, sh:ch };
  }
}

function pixelateRegion(ctx, sx, sy, regionW, regionH, blockW, blockH) {
  const bw = Math.max(1, blockW|0);
  const bh = Math.max(1, blockH|0);
  const rw = Math.max(1, regionW|0);
  const rh = Math.max(1, regionH|0);
  if (rw <= 0 || rh <= 0) return;
  const img = ctx.getImageData(sx, sy, rw, rh);
  const d = img.data;
  const stride = rw * 4;
  for (let y=0; y<rh; y+=bh) {
    const blockHActual = Math.min(bh, rh - y);
    for (let x=0; x<rw; x+=bw) {
      const blockWActual = Math.min(bw, rw - x);
      let r=0, g=0, b=0, a=0, count=0;
      for (let yy=0; yy<blockHActual; yy++) {
        let offset = ((y + yy) * rw + x) * 4;
        for (let xx=0; xx<blockWActual; xx++) {
          r += d[offset];
          g += d[offset + 1];
          b += d[offset + 2];
          a += d[offset + 3];
          count++;
          offset += 4;
        }
      }
      const ar = Math.round(r / count);
      const ag = Math.round(g / count);
      const ab = Math.round(b / count);
      const aa = Math.round(a / count);
      for (let yy=0; yy<blockHActual; yy++) {
        let offset = ((y + yy) * rw + x) * 4;
        for (let xx=0; xx<blockWActual; xx++) {
          d[offset] = ar;
          d[offset + 1] = ag;
          d[offset + 2] = ab;
          d[offset + 3] = aa;
          offset += 4;
        }
      }
    }
  }
  ctx.putImageData(img, sx, sy);
}

function posterize(imgData, levels) {
  const d = imgData.data;
  const n = clamp(levels|0, 2, 256);
  const inv = (n - 1) / 255;
  const step = 255 / (n - 1);
  const EPS = 1e-6;
  for (let i=0; i<d.length; i+=4) {
    const rIdx = Math.min(n - 1, Math.floor(d[i] * inv + EPS));
    const gIdx = Math.min(n - 1, Math.floor(d[i+1] * inv + EPS));
    const bIdx = Math.min(n - 1, Math.floor(d[i+2] * inv + EPS));
    d[i]   = clamp(rIdx === n - 1 ? 255 : Math.round(rIdx * step), 0, 255);
    d[i+1] = clamp(gIdx === n - 1 ? 255 : Math.round(gIdx * step), 0, 255);
    d[i+2] = clamp(bIdx === n - 1 ? 255 : Math.round(bIdx * step), 0, 255);
  }
}

function paletteMap(imgData, palette) {
  if (!palette || palette.length === 0) return;
  const d = imgData.data;
  // Precompute for speed
  const pals = palette.map(([r,g,b]) => [r|0,g|0,b|0]);
  const useLab = isChecked(els.useLab, false);
  let palsLab = null;
  if (useLab) {
    palsLab = pals.map(([r,g,b]) => rgbToLab(r,g,b));
  }
  const w = imgData.width, h = imgData.height;
  const ids = new Uint8Array(w*h);
  for (let i=0; i<d.length; i+=4) {
    let r=d[i], g=d[i+1], b=d[i+2];
    let best = 0, bd = 1e9;
    if (!useLab) {
      for (let j=0; j<pals.length; j++) {
        const pr=pals[j][0], pg=pals[j][1], pb=pals[j][2];
        const dr=r-pr, dg=g-pg, db=b-pb;
        const dist = dr*dr + dg*dg + db*db;
        if (dist < bd) { bd = dist; best = j; if (bd === 0) break; }
      }
    } else {
      const pl = rgbToLab(r,g,b);
      for (let j=0; j<palsLab.length; j++) {
        const Ld = pl[0]-palsLab[j][0];
        const ad = pl[1]-palsLab[j][1];
        const bd2 = pl[2]-palsLab[j][2];
        const dist = Ld*Ld + ad*ad + bd2*bd2; // CIE76
        if (dist < bd) { bd = dist; best = j; if (bd === 0) break; }
      }
    }
    const p = pals[best];
    d[i]=p[0]; d[i+1]=p[1]; d[i+2]=p[2];
    ids[i>>2] = best & 0xff;
  }
  state.ids = ids;
}

// sRGB [0..255] -> CIELAB (D65)
function rgbToLab(r, g, b) {
  // sRGB to [0,1]
  let R = r/255, G = g/255, B = b/255;
  // linearize
  R = R <= 0.04045 ? R/12.92 : Math.pow((R+0.055)/1.055, 2.4);
  G = G <= 0.04045 ? G/12.92 : Math.pow((G+0.055)/1.055, 2.4);
  B = B <= 0.04045 ? B/12.92 : Math.pow((B+0.055)/1.055, 2.4);
  // to XYZ (D65)
  const X = R*0.4124564 + G*0.3575761 + B*0.1804375;
  const Y = R*0.2126729 + G*0.7151522 + B*0.0721750;
  const Z = R*0.0193339 + G*0.1191920 + B*0.9503041;
  // Normalize by reference white (D65)
  const Xn = 0.95047, Yn = 1.00000, Zn = 1.08883;
  let x = X / Xn, y = Y / Yn, z = Z / Zn;
  const e = 0.008856, k = 903.3;
  const fx = x > e ? Math.cbrt(x) : (k*x + 16)/116;
  const fy = y > e ? Math.cbrt(y) : (k*y + 16)/116;
  const fz = z > e ? Math.cbrt(z) : (k*z + 16)/116;
  const L = 116*fy - 16;
  const a = 500*(fx - fy);
  const b2 = 200*(fy - fz);
  return [L, a, b2];
}

function isChecked(inputEl, defaultVal=true) {
  return inputEl ? !!inputEl.checked : defaultVal;
}

function render() {
  if (!state.srcType) return;
  const src = state.srcType === 'image' ? state.img : state.video;
  const sw = src.videoWidth || src.naturalWidth || src.width;
  const sh = src.videoHeight || src.naturalHeight || src.height;
  const tw = Math.max(1, +els.outW.value|0);
  const th = Math.max(1, +els.outH.value|0);
  const fit = els.fit.value;
  const align = els.align ? els.align.value : 'top-left';
  const blkW = Math.max(1, +els.blkW.value|0);
  const blkH = Math.max(1, +els.blkH.value|0);
  const doGray = !!els.doGray.checked;
  const lvlB = clamp(+els.lvlB.value|0, 0, 255);
  const lvlW = clamp(+els.lvlW.value|0, 0, 255);
  const lvlG = +els.lvlG.value|0;
  const postL = +els.postL.value|0;
  state.currentPalette = null;

  // Optional crop before fit
  let sx=0, sy=0, sW=sw, sH=sh;
  if (isChecked(els.cropOn, false)) {
    const ratio = parseRatio(els.cropRatio.value, tw, th);
    const c = computeCrop(sw, sh, ratio, els.cropAnchor ? els.cropAnchor.value : 'top-left');
    sx=c.sx; sy=c.sy; sW=c.sw; sH=c.sh;
  }

  const { w, h, dx, dy, dw, dh } = fitRect(sW, sH, tw, th, fit, align);
  setCanvasSize(w, h);
  ensureWork(w, h);
  // Step 1: draw source into work (fit)
  wctx.clearRect(0,0,w,h);
  wctx.drawImage(src, sx, sy, sW, sH, dx, dy, dw, dh);
  // Build ordered pipeline with Solo/Mute logic
  const defaultOrder = { levels: 1, mosaic: 2, poster: 3, palette: 4 };
  const orderLevels = +(els.orderLevels?.value||defaultOrder.levels)|0;
  const orderMosaic = +(els.orderMosaic?.value||defaultOrder.mosaic)|0;
  const orderPoster = +(els.orderPoster?.value||defaultOrder.poster)|0;
  const orderPalette = +(els.orderPalette?.value||defaultOrder.palette)|0;

  const doL = isChecked(els.doLevels,false), doM = isChecked(els.doMosaic,false), doP = isChecked(els.doPoster,false), doPa = isChecked(els.doPalette,false);
  const sL = isChecked(els.soloLevels,false), sM = isChecked(els.soloMosaic,false), sP = isChecked(els.soloPoster,false), sPa = isChecked(els.soloPalette,false);
  const mL = isChecked(els.muteLevels,false), mM = isChecked(els.muteMosaic,false), mP = isChecked(els.mutePoster,false), mPa = isChecked(els.mutePalette,false);
  const anySolo = sL || sM || sP || sPa;
  const enL = anySolo ? sL : (doL && !mL);
  const enM = anySolo ? sM : (doM && !mM);
  const enP = anySolo ? sP : (doP && !mP);
  const enPa = anySolo ? sPa : (doPa && !mPa);
  const pipeline = [
    { key:'levels', enabled: enL, order: orderLevels },
    { key:'mosaic', enabled: enM, order: orderMosaic },
    { key:'poster', enabled: enP, order: orderPoster },
    { key:'palette', enabled: enPa, order: orderPalette },
  ].filter(step=>step.enabled).sort((a,b)=>a.order-b.order);

  for (const step of pipeline) {
    switch (step.key) {
      case 'levels': {
        let img = wctx.getImageData(0,0,w,h);
        const b = Math.min(lvlB, lvlW-1);
        const wht = Math.max(lvlW, lvlB+1);
        applyGrayLevels(img, doGray, b, lvlG, wht);
        if (isChecked(els.invert, false)) invertImage(img);
        wctx.putImageData(img, 0, 0);
        break;
      }
      case 'mosaic': {
        const link = !!(els.linkUnit && els.linkUnit.checked);
        if (link) {
          // Snap mosaic region to integer multiples of block size, anchored top-left
          let regionW = w;
          let regionH = h;
          if (w >= blkW) regionW = Math.floor(w / blkW) * blkW; // else keep full width
          if (h >= blkH) regionH = Math.floor(h / blkH) * blkH; // else keep full height
          if (regionW > 0 && regionH > 0) {
            pixelateRegion(wctx, 0, 0, regionW, regionH, blkW, blkH);
          }
          // Any remainder strip at right/bottom stays as-rendered from previous steps
        } else {
          pixelateRegion(wctx, 0, 0, w, h, blkW, blkH);
        }
        break;
      }
      case 'poster': {
        const lock = isChecked(els.lockToPalette, false);
        if (!lock && els.postL) {
          state.posterManualLevels = clamp(+els.postL.value|0, 2, 256);
        }
        let levels = clamp(postL, 2, 256);
        if (lock) {
          const pal = activePalette();
          if (pal && pal.length >= 2) {
            levels = pal.length;
            if (els.postL) {
              els.postL.value = String(levels);
              els.postL.disabled = true;
            }
            if (els.lockInfo) els.lockInfo.textContent = `(${pal.length} colors)`;
          } else {
            levels = clamp(state.posterManualLevels ?? levels, 2, 256);
            if (els.lockInfo) els.lockInfo.textContent = '(no palette)';
            if (els.postL) els.postL.disabled = true;
          }
        } else {
          if (els.lockInfo) els.lockInfo.textContent = '';
          const manual = clamp(state.posterManualLevels ?? levels, 2, 256);
          levels = manual;
          if (els.postL) {
            els.postL.disabled = false;
            if ((+els.postL.value|0) !== manual) {
              els.postL.value = String(manual);
            }
          }
        }
        let img2 = wctx.getImageData(0,0,w,h);
        posterize(img2, levels);
        wctx.putImageData(img2,0,0);
        break;
      }
      case 'palette': {
        const pal = activePalette();
        if (pal && pal.length) {
          let img3 = wctx.getImageData(0,0,w,h);
          state.currentPalette = pal;
          paletteMap(img3, pal);
          wctx.putImageData(img3,0,0);
        } else {
          state.currentPalette = null;
        }
        break;
      }
    }
  }
  // Present
  ctx.clearRect(0,0,w,h);
  ctx.drawImage(work, 0, 0);
  // Overlay Octane preview (topmost)
  if (isChecked(els.overlayOn, false) && state.overlayImg) {
    ctx.imageSmoothingEnabled = false;
    drawOverlay(ctx, w, h);
  }
}

function downloadCanvasPNG(canvas, name) {
  const scale = clamp((+els.scaleOut.value||100)/100, 0.1, 8);
  const out = document.createElement('canvas');
  out.width = Math.max(1, Math.round(canvas.width * scale));
  out.height = Math.max(1, Math.round(canvas.height * scale));
  const octx = out.getContext('2d');
  octx.imageSmoothingEnabled = false;
  octx.drawImage(canvas, 0, 0, out.width, out.height);
  out.toBlob((blob)=>{
    if (!blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name.endsWith('.png') ? name : name + '.png';
    document.body.appendChild(a);
    a.click();
    setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  }, 'image/png');
}

function arrayBufferToBase64(buffer) {
  let binary = '';
  const bytes = new Uint8Array(buffer);
  const chunk = 0x8000;
  for (let i=0; i<bytes.length; i+=chunk) {
    const slice = bytes.subarray(i, i + chunk);
    binary += String.fromCharCode.apply(null, slice);
  }
  return btoa(binary);
}

async function saveSnapshot() {
  if (!els.stage) return;
  try {
    let idx = 0;
    if (state.serverMode) {
      idx = +(els.gotoFrame?.value||0)|0;
    } else if (state.srcType === 'video') {
      idx = Math.floor((els.vid.currentTime||0) * state.fps);
    }
    const frameStr = String(Math.max(0, idx)).padStart(6, '0');
    const project = getScopedProjectName();
    const exportRoot = EXPORT_SAVE_BASE.replace(/\/+$/, '');
    if (!state.snapshotSubdir) {
      try {
        state.snapshotSubdir = await suggestNextSubdir(project, 'snapshots', exportRoot);
      } catch {
        state.snapshotSubdir = `${project}/snapshots001`;
      }
    }
    const filename = `snap${frameStr}.png`;
    await saveCanvasToServer(els.stage, state.snapshotSubdir, filename);
    if (els.exportStatus) {
      els.exportStatus.textContent = `Snapshot saved: ${state.snapshotSubdir}/${filename}`;
    }
  } catch (e) {
    console.error('snapshot save failed', e);
    if (els.exportStatus) els.exportStatus.textContent = 'Snapshot failed';
  }
}

async function saveCanvasToServer(canvas, subdir, filename) {
  return new Promise((resolve, reject) => {
    canvas.toBlob(async (blob)=>{
      try {
        const dataUrl = await new Promise(res=>{ const r = new FileReader(); r.onload = ()=>res(r.result); r.readAsDataURL(blob); });
        const body = JSON.stringify({ data: dataUrl, filename, subdir: (subdir||'').trim(), path: EXPORT_SAVE_BASE });
        const resp = await fetch('/api/save-png', { method:'POST', headers:{ 'Content-Type':'application/json' }, body });
        if (!resp.ok) throw new Error('server save failed');
        resolve(true);
      } catch (e) { reject(e); }
    }, 'image/png');
  });
}
async function saveJsonToServer(subdir, filename, jsonString) {
  try {
    const body = JSON.stringify({ filename, subdir: (subdir||'').trim(), data: jsonString, path: EXPORT_SAVE_BASE });
    const resp = await fetch('/api/save-file', { method:'POST', headers:{ 'Content-Type':'application/json' }, body });
    if (!resp.ok) throw new Error('save json failed');
    return true;
  } catch (e) { return false; }
}

function getPaletteRangeSettings(len) {
  const safeLen = Math.max(0, (len|0) || 0);
  if (safeLen === 0) return { start: 0, end: 0, count: 0 };
  const rawLow = els.palRangeLow ? (+els.palRangeLow.value || 0) : 0;
  const rawHigh = els.palRangeHigh ? (+els.palRangeHigh.value || 0) : 0;
  const start = clamp(rawLow|0, 0, safeLen - 1);
  const end = clamp(rawHigh|0, 0, safeLen - 1);
  let count;
  if (start <= end) {
    count = end - start + 1;
  } else {
    count = (safeLen - start) + (end + 1);
  }
  count = Math.min(count, safeLen);
  return { start, end, count };
}

function buildExportSettings(from=0, to=0) {
  const basePalette = currentPalette() || [];
  const pal = state.currentPalette || activePalette() || [];
  const range = getPaletteRangeSettings(basePalette.length);
  // Compute Solo/Mute effective enables for settings snapshot
  const anySolo = isChecked(els.soloLevels,false)||isChecked(els.soloMosaic,false)||isChecked(els.soloPoster,false)||isChecked(els.soloPalette,false);
  const enLevels = anySolo ? isChecked(els.soloLevels,false) : (isChecked(els.doLevels,false) && !isChecked(els.muteLevels,false));
  const enMosaic = anySolo ? isChecked(els.soloMosaic,false) : (isChecked(els.doMosaic,false) && !isChecked(els.muteMosaic,false));
  const enPoster = anySolo ? isChecked(els.soloPoster,false) : (isChecked(els.doPoster,false) && !isChecked(els.mutePoster,false));
  const enPalette = anySolo ? isChecked(els.soloPalette,false) : (isChecked(els.doPalette,false) && !isChecked(els.mutePalette,false));
  return {
    timestamp: new Date().toISOString(),
    serverMode: !!state.serverMode,
    server: {
      root: els.serverRoot?.value||'',
      dir: els.serverDirSelect?.value||'',
      prefix: 'frame_', pad: 5,
      range: { from, to },
    },
    canvas: { width: +els.outW.value|0, height: +els.outH.value|0, fit: els.fit.value, align: els.align?.value||'top-left' },
    crop: { on: isChecked(els.cropOn,false), ratio: els.cropRatio?.value||'output', anchor: els.cropAnchor?.value||'top-left' },
    levels: { enabled: enLevels, doGray: isChecked(els.doGray,false), black:+els.lvlB.value|0, white:+els.lvlW.value|0, gamma:+els.lvlG.value|0, invert: isChecked(els.invert,false) },
    mosaic: { enabled: enMosaic, blockW:+els.blkW.value|0, blockH:+els.blkH.value|0, linkUnit: isChecked(els.linkUnit,false) },
    posterize: { enabled: enPoster, levels:+els.postL.value|0, lockToPalette: isChecked(els.lockToPalette,false) },
    palette: {
      enabled: enPalette,
      useLab: isChecked(els.useLab,true),
      colors: pal,
      baseColors: basePalette,
      rangeStart: range.start,
      rangeEnd: range.end,
      rangeCount: range.count,
    },
  };
}

function loadImageFile(file) {
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    if (els.importStatus) els.importStatus.textContent = '';
    state.srcType = 'image';
    state.img = img;
    if (els.play) els.play.disabled = true;
    if (els.pause) els.pause.disabled = true;
    for (const id of ['navBack1','navBack10','navBack100','navFwd1','navFwd10','navFwd100']) {
      if (els[id]) els[id].disabled = true;
    }
    els.savePNG.disabled = false;
    if (els.saveSnapshot) els.saveSnapshot.disabled = false;
    els.exportSeq.disabled = false;
    els.meta.textContent = `${file.name} — ${img.naturalWidth}×${img.naturalHeight}`;
    render();
    URL.revokeObjectURL(url);
  };
  img.onerror = () => { if (els.importStatus) els.importStatus.textContent = 'Failed to load image'; URL.revokeObjectURL(url); };
  img.src = url;
}

function loadVideoFile(file) {
  const url = URL.createObjectURL(file);
  const v = els.vid;
  v.onloadedmetadata = () => {
    if (els.importStatus) els.importStatus.textContent = '';
    state.srcType = 'video';
    state.duration = v.duration || 0;
    // fps heuristic - use 30 unless we can refine later
    state.fps = 30;
    if (els.play) els.play.disabled = false;
    if (els.pause) els.pause.disabled = false;
    for (const id of ['navBack1','navBack10','navBack100','navFwd1','navFwd10','navFwd100']) { if (els[id]) els[id].disabled = false; }
    els.savePNG.disabled = false;
    if (els.saveSnapshot) els.saveSnapshot.disabled = false;
    if (els.exportSeq) els.exportSeq.disabled = false;
    const total = Math.max(1, Math.floor((v.duration||0) * state.fps));
    if (els.totalFrames) els.totalFrames.textContent = `/${total}`;
    if (els.rangeFrom) { els.rangeFrom.min = '0'; els.rangeFrom.max = String(total-1); els.rangeFrom.value = '0'; }
    if (els.rangeTo) { els.rangeTo.min = '0'; els.rangeTo.max = String(total-1); els.rangeTo.value = String(total-1); }
    if (els.gotoFrame) { els.gotoFrame.min = '0'; els.gotoFrame.max = String(total-1); els.gotoFrame.value = '0'; }
    els.meta.textContent = `${file.name} — ${v.videoWidth}×${v.videoHeight}, ${state.duration.toFixed(2)}s`;
    render();
    updateFrameInfo();
  };
  v.onseeked = () => { render(); updateFrameInfo(); };
  v.onloadeddata = () => { render(); updateFrameInfo(); };
  v.onplay = () => loopVideo();
  v.onpause = () => {/* no-op */};
  v.src = url;
  v.muted = true;
  v.playsInline = true;
}

function updateFrameInfo() {
  if (state.srcType !== 'video') { els.frameInfo.textContent = ''; return; }
  const t = els.vid.currentTime;
  const frame = Math.floor(t * state.fps);
  els.frameInfo.textContent = `t=${t.toFixed(2)}s • f=${frame}`;
}

function loopVideo() {
  if (state.srcType !== 'video') return;
  const v = els.vid;
  if ('requestVideoFrameCallback' in v) {
    const cb = (now, meta) => {
      if (v.paused || v.ended) return;
      render();
      updateFrameInfo();
      v.requestVideoFrameCallback(cb);
    };
    v.requestVideoFrameCallback(cb);
  } else {
    // Fallback render loop
    const raf = () => {
      if (v.paused || v.ended) return;
      render();
      updateFrameInfo();
      requestAnimationFrame(raf);
    };
    requestAnimationFrame(raf);
  }
}

function once(el, name) {
  return new Promise(res => {
    const h = ()=>{ el.removeEventListener(name, h); res(); };
    el.addEventListener(name, h);
  });
}
function sleep(ms){ return new Promise(r=>setTimeout(r,ms)); }

// UI wiring
els.pick.addEventListener('click', () => els.file.click());
els.file.addEventListener('change', (e)=>{
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  if (f.type.startsWith('image/')) loadImageFile(f);
  else if (f.type.startsWith('video/')) loadVideoFile(f);
});
function debounce(fn, ms){ let t; return (...a)=>{ clearTimeout(t); t=setTimeout(()=>fn(...a), ms); }; }
for (const id of ['outW','outH','fit','align','doGray','lvlB','lvlG','lvlW','invert','blkW','blkH','postL','palMode','palRangeLow','palRangeHigh','doLevels','doMosaic','doPoster','doPalette','useLab','lockToPalette','cropOn','cropRatio','cropAnchor']) {
  if (!els[id]) continue;
  const handler = ()=>{
    updatePalettePanelsAndPreview();
    // link/disabling for mosaic
    const link = !!(els.linkUnit && els.linkUnit.checked);
    if (els.blkW) els.blkW.disabled = link; if (els.blkH) els.blkH.disabled = link;
    // Enforce core mode when palette mapping is active
    const mode = els.palMode ? els.palMode.value : 'none';
    if (id === 'doPalette' && els.doPalette.checked && mode === 'none') {
      if (els.palMode) els.palMode.value = 'built';
      if (!state.palettesDb) fetchPalettesOnDemand();
    }
    if ((mode==='built' || mode==='custom') && els.doPalette && els.doPalette.checked) {
      if (els.doGray) els.doGray.checked = false; // keep RGB
      if (els.useLab) els.useLab.checked = true;  // perceptual
    }
    render();
  };
  // Debounce for number inputs; immediate for others. Also listen to 'change' for selects.
  const isNumber = (els[id].type === 'number');
  els[id].addEventListener('input', isNumber ? debounce(handler, 250) : handler);
  els[id].addEventListener('change', handler);
}

// Helper: update palette panels + preview
function updatePalettePanelsAndPreview() {
  const mode = els.palMode ? els.palMode.value : 'none';
  if (els.customPal) els.customPal.style.display = mode==='custom' ? '' : 'none';
  if (els.builtPal) els.builtPal.style.display = mode==='built' ? '' : 'none';
  // Built-in preview
  const showPreview = (mode==='built') && !!state.palettesDb && !!state.builtPalette && state.builtPalette.length>0;
  if (els.builtPreviewWrap) els.builtPreviewWrap.style.display = showPreview ? '' : 'none';
  if (showPreview && els.builtPreview) {
    // Title
    if (els.builtPreviewTitle) {
      const idx = +(els.builtSelect?.value||0)|0;
      const rec = state.palettesDb[idx];
      const name = ((rec?.system ? (rec.system+ ' / ') : '') + (rec?.palette||'Palette')).trim();
      const count = rec?.colors ? rec.colors.length : (state.builtPalette?.length||0);
      els.builtPreviewTitle.textContent = `${name} (${count})`;
    }
    // Swatches
    els.builtPreview.innerHTML = '';
    const frag = document.createDocumentFragment();
    (state.builtPalette||[]).forEach(([r,g,b])=>{
      const sw = document.createElement('div');
      sw.style.width = '100%';
      sw.style.height = '24px';
      sw.style.border = '1px solid var(--border)';
      sw.style.background = `rgb(${r}, ${g}, ${b})`;
      frag.appendChild(sw);
    });
    els.builtPreview.appendChild(frag);
  }
  const base = currentPalette() || [];
  const len = base.length;
  if (els.palRangeLow) {
    els.palRangeLow.max = String(len > 0 ? len - 1 : 0);
    const v = +els.palRangeLow.value|0;
    if (len === 0) {
      els.palRangeLow.value = '0';
    } else if (v < 0 || v >= len) {
      els.palRangeLow.value = String(clamp(v, 0, len - 1));
    }
  }
  if (els.palRangeHigh) {
    els.palRangeHigh.max = String(len > 0 ? len - 1 : 0);
    const v = +els.palRangeHigh.value|0;
    if (len === 0) {
      els.palRangeHigh.value = '0';
    } else if (v < 0 || v >= len) {
      els.palRangeHigh.value = String(clamp(v, 0, len - 1));
    }
  }
}
// Order controls trigger render on change
for (const id of ['orderLevels','orderMosaic','orderPoster','orderPalette','soloLevels','muteLevels','soloMosaic','muteMosaic','soloPoster','mutePoster','soloPalette','mutePalette']) {
  if (!els[id]) continue;
  els[id].addEventListener('change', ()=>{ render(); });
}
['dragenter','dragover'].forEach(t=>{
  els.drop.addEventListener(t, (e)=>{ e.preventDefault(); e.dataTransfer.dropEffect='copy'; });
});
els.drop.addEventListener('drop', (e)=>{
  e.preventDefault();
  const f = e.dataTransfer.files && e.dataTransfer.files[0];
  if (!f) { if (els.importStatus) els.importStatus.textContent = 'No file in drop'; return; }
  if (f.type.startsWith('image/')) loadImageFile(f);
  else if (f.type.startsWith('video/')) loadVideoFile(f);
  else if (els.importStatus) els.importStatus.textContent = 'Unsupported file type';
});

// Nav buttons wiring for stepping frames
function stepFrames(delta) {
  if (state.serverMode) {
    const total = state.serverTotal||0; if (total<=0) return;
    const cur = +(els.gotoFrame?.value||0)|0; let f = cur + delta;
    f = Math.max(0, Math.min(total-1, f));
    if (els.gotoFrame) els.gotoFrame.value = String(f);
    loadServerFrame(f);
  } else if (state.srcType==='video') {
    const dt = delta / (state.fps||30);
    els.vid.pause();
    let t = (els.vid.currentTime||0) + dt;
    t = Math.max(0, Math.min(state.duration||0, t));
    els.vid.currentTime = t;
  }
}
if (els.navBack100) els.navBack100.addEventListener('click', ()=>stepFrames(-100));
if (els.navBack10) els.navBack10.addEventListener('click', ()=>stepFrames(-10));
if (els.navBack1) els.navBack1.addEventListener('click', ()=>stepFrames(-1));
if (els.navFwd1) els.navFwd1.addEventListener('click', ()=>stepFrames(1));
if (els.navFwd10) els.navFwd10.addEventListener('click', ()=>stepFrames(10));
if (els.navFwd100) els.navFwd100.addEventListener('click', ()=>stepFrames(100));

els.addColor.addEventListener('click', ()=>{
  const c = document.createElement('input'); c.type='color'; c.value = '#ffffff';
  els.colors.appendChild(c); render();
});
els.clearColors.addEventListener('click', ()=>{ els.colors.innerHTML=''; render(); });

async function fetchPalettesOnDemand() {
  if (state.palettesDb) return; // already loaded
  if (els.loadPalettes) { els.loadPalettes.disabled = true; els.loadPalettes.textContent = 'Loading…'; }
  try {
    const resp = await fetch('../palettes/palettes.json');
    const data = await resp.json();
    // Sort by palette name (case-insensitive)
    data.sort((a,b)=>{
      const an = (a.palette||'').toLowerCase();
      const bn = (b.palette||'').toLowerCase();
      if (an<bn) return -1; if (an>bn) return 1; return 0;
    });
    state.palettesDb = data;
    if (els.builtSelect) {
      els.builtSelect.innerHTML = '';
      data.forEach((p, i)=>{
        const count = p.colors ? p.colors.length : 0;
        const name = ((p.system? (p.system + ' / ') : '') + (p.palette||`Palette ${i}`)).trim();
        const opt = document.createElement('option');
        opt.value = String(i); opt.textContent = `${name} (${count})`;
        els.builtSelect.appendChild(opt);
      });
      // Auto-select the first palette and apply core mode defaults
      if (data.length > 0 && els.builtSelect.selectedIndex === -1) {
        els.builtSelect.selectedIndex = 0;
      }
      const rec = data[els.builtSelect.selectedIndex || 0];
      if (rec && rec.colors) {
        state.builtPalette = rec.colors.map(c => hexToRgb(c.hex));
      }
    }
    if (els.palCount) els.palCount.textContent = `${data.length} palettes`;
    // Core defaults: keep all DSP off initially
    if (els.palMode) els.palMode.value = 'built';
    if (els.doPalette) els.doPalette.checked = false;
    if (els.useLab) els.useLab.checked = true;
    if (els.doGray) els.doGray.checked = false;
    if (els.doPoster) els.doPoster.checked = false;
    if (els.builtSelect && els.builtSelect.options.length>0) {
      if (els.builtSelect.selectedIndex === -1) els.builtSelect.selectedIndex = 0;
      const rec = state.palettesDb[els.builtSelect.selectedIndex];
      if (rec && rec.colors) {
        state.builtPalette = rec.colors.map(c => hexToRgb(c.hex));
      }
    }
    updatePalettePanelsAndPreview();
    render();
  } catch (e) {
    console.error(e);
    if (els.palCount) els.palCount.textContent = 'Failed to load';
  } finally {
    if (els.loadPalettes) { els.loadPalettes.textContent = 'Reload Palettes'; els.loadPalettes.disabled = false; }
  }
}

if (els.loadPalettes) {
  els.loadPalettes.addEventListener('click', fetchPalettesOnDemand);
}

els.builtSelect.addEventListener('change', ()=>{
  const idx = +els.builtSelect.value|0;
  const rec = state.palettesDb && state.palettesDb[idx];
  if (rec && rec.colors) {
    state.builtPalette = rec.colors.map(c => hexToRgb(c.hex));
  } else {
    state.builtPalette = null;
  }
  // Do not auto-enable palette; user controls DSP explicitly
  if (els.useLab) els.useLab.checked = true;
  if (els.doGray) els.doGray.checked = false;
  updatePalettePanelsAndPreview();
  render();
});

els.play.addEventListener('click', ()=>{ if (state.srcType==='video') els.vid.play(); });
els.pause.addEventListener('click', ()=>{ if (state.srcType==='video') els.vid.pause(); });

els.savePNG.addEventListener('click', ()=>{
  const name = state.srcType==='image' ? 'output' : `frame_${String(Math.floor(els.vid.currentTime*state.fps)).padStart(5,'0')}`;
  downloadCanvasPNG(els.stage, name);
});

if (els.saveSnapshot) {
  els.saveSnapshot.addEventListener('click', ()=>{
    saveSnapshot();
  });
}

function updateExportProgress(current, total) {
  if (!els.exportStatus || !els.exportProgress) return;
  if (total > 0) {
    const pct = Math.round((current / total) * 100);
    els.exportStatus.textContent = `Exporting ${current} / ${total} (${pct}%)`;
    els.exportProgress.style.width = `${pct}%`;
  } else {
    els.exportStatus.textContent = `Exporting frame ${current}...`;
    els.exportProgress.style.width = '0%';
  }
}

function getExportTotalFrames() {
  if (state.serverMode) {
    return Math.max(1, state.serverTotal | 0);
  }
  if (state.srcType === 'video') {
    const duration = els.vid?.duration || 0;
    return Math.max(1, Math.floor(duration * (state.fps || 30)));
  }
  return 1;
}

function resolveExportRange(total) {
  const fromRaw = els.rangeFrom?.value === '' ? 0 : +(els.rangeFrom?.value || 0) | 0;
  const toRaw = els.rangeTo?.value === '' ? total - 1 : +(els.rangeTo?.value || 0) | 0;
  let from = clamp(fromRaw, 0, total - 1);
  let to = clamp(toRaw, 0, total - 1);
  if (to < from) {
    [from, to] = [to, from];
  }
  return { from, to };
}

async function promptForExportSubdir(project, exportRoot) {
  let suggestion = `${project}/footage001`;
  try {
    suggestion = await suggestNextSubdir(project, 'footage', exportRoot);
  } catch (err) {
    console.warn('suggestNextSubdir failed, using fallback', err);
  }
  const confirmed = window.prompt('Confirm export directory (relative to Save Path):', suggestion);
  if (!confirmed) return null;
  return ensureScopedSubdir(confirmed);
}

function getServerSourceDir() {
  const root = (els.serverRoot?.value || '').trim();
  const dirName = (els.serverDirSelect?.value || '').trim();
  if (!root || !dirName) return '';
  const cleanRoot = root.replace(/\/+$/, '');
  const cleanDir = dirName.replace(/^\/+/, '');
  return `${cleanRoot}/${cleanDir}`;
}

function buildExportConfigs(range) {
  const settings = buildExportSettings(range.from, range.to);
  const gammaRaw = settings.levels?.gamma || 100;
  const gamma = (typeof gammaRaw === 'number' ? gammaRaw : parseFloat(gammaRaw)) || 100;
  const pipeline = {
    levels: {
      enabled: !!settings.levels?.enabled,
      doGray: !!settings.levels?.doGray,
      black: settings.levels?.black | 0,
      white: settings.levels?.white | 0,
      gamma: Math.max(0.01, gamma / 100),
      invert: !!settings.levels?.invert,
    },
    mosaic: {
      enabled: !!settings.mosaic?.enabled,
      blockW: settings.mosaic?.blockW | 0,
      blockH: settings.mosaic?.blockH | 0,
    },
    posterize: {
      enabled: !!settings.posterize?.enabled,
      levels: settings.posterize?.levels | 0,
    },
    palette: {
      enabled: !!settings.palette?.enabled,
      useLab: !!settings.palette?.useLab,
      colors: settings.palette?.colors || [],
      baseColors: settings.palette?.baseColors || [],
      rangeStart: settings.palette?.rangeStart ?? 0,
      rangeEnd: settings.palette?.rangeEnd ?? 0,
      rangeCount: settings.palette?.rangeCount ?? 0,
    },
  };
  return { settings, pipeline };
}

function buildServerExportPayload({ dir, workers, range, hardSubdir, pipeline, settings }) {
  return {
    path: EXPORT_SAVE_BASE,
    dir,
    prefix: 'frame_',
    pad: 5,
    width: +els.outW.value | 0,
    height: +els.outH.value | 0,
    range,
    out: { subdir: hardSubdir, prefix: 'footage', pad: FOOTAGE_PAD },
    levels: pipeline.levels,
    mosaic: pipeline.mosaic,
    posterize: pipeline.posterize,
    palette: pipeline.palette,
    pipeline,
    workers,
    settings,
  };
}

async function runLocalCanvasExport({ range, hardSubdir, settings }) {
  const total = range.to - range.from + 1;
  updateExportProgress(0, total);
  try {
    await saveJsonToServer(hardSubdir, 'settings.json', JSON.stringify(settings, null, 2));
  } catch (err) {
    console.warn('settings save failed', err);
  }

  const v = els.vid;
  const isVideo = state.srcType === 'video';
  const prevPaused = isVideo ? v.paused : true;
  const fps = state.fps || 30;
  if (isVideo) v.pause();

  for (let frame = range.from; frame <= range.to; frame += 1) {
    if (state.cancelExport) break;
    if (isVideo) {
      v.currentTime = frame / fps;
      await once(v, 'seeked');
    }
    render();
    const filename = formatFootageFilename(frame);
    try {
      await saveCanvasToServer(els.stage, hardSubdir, filename);
    } catch (err) {
      console.error('saveCanvasToServer failed', err);
    }
    updateExportProgress(frame - range.from + 1, total);
    await sleep(10);
  }

  if (isVideo && !prevPaused) v.play();
  if (els.exportStatus) {
    const count = Math.max(0, Math.min(total, range.to - range.from + 1));
    els.exportStatus.textContent = `Done: ${count} frame(s) to /mnt/raid0/octane/exports/${hardSubdir}`;
  }
}

async function runServerExport({ range, hardSubdir, pipeline, settings }) {
  const dir = getServerSourceDir();
  const workers = getWorkerCount();
  const payload = buildServerExportPayload({ dir, workers, range, hardSubdir, pipeline, settings });
  const qwin = document.getElementById('sbQueueWindow');
  const fmtTime = (seconds) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${String(secs).padStart(2, '0')}`;
  };
  let lastDone = 0;
  let lastT = Date.now();
  let avgFps = 0;
  let resolvedSubdir = hardSubdir;

  const fallbackToClient = async (reason, err) => {
    const log = reason === 'not-implemented' ? console.info : console.warn;
    log('[strobos] server export unavailable, using client fallback', err);
    await fallbackBatchExportClientSide({
      range,
      hardSubdir: resolvedSubdir,
      pipeline,
      payload,
      settings,
    });
    return resolvedSubdir;
  };

  try {
    const status = await runExportJob({
      type: 'strobos-footage',
      payload,
      shouldCancel: () => state.cancelExport,
      pollInterval: 600,
      onQueued: (jobId, data) => {
        if (data?.subdir) resolvedSubdir = data.subdir;
        lastDone = 0;
        lastT = Date.now();
        avgFps = 0;
        if (els.exportStatus) els.exportStatus.textContent = 'Queued…';
        if (qwin) {
          const totalFrames = payload.range.to - payload.range.from + 1;
          qwin.textContent = `queued • total ${totalFrames}`;
        }
      },
      onStatus: (st) => {
        const pct = st.total ? Math.min(100, Math.floor((st.done / st.total) * 100)) : 0;
        if (els.exportProgress) els.exportProgress.style.width = `${pct}%`;
        const now = Date.now();
        const dt = Math.max(1, (now - lastT) / 1000);
        const df = Math.max(0, (st.done | 0) - (lastDone | 0));
        const inst = df / dt;
        avgFps = avgFps === 0 ? inst : (avgFps * 0.7 + inst * 0.3);
        lastDone = st.done | 0;
        lastT = now;
        const rem = Math.max(0, (st.total | 0) - (st.done | 0));
        const eta = avgFps > 0.1 ? Math.round(rem / avgFps) : 0;
        if (els.exportStatus) {
          if (st.state === 'queued') {
            const pos = (st.position | 0) > 0 ? ` (#${st.position})` : '';
            els.exportStatus.textContent = `Queued${pos} – 0/${st.total}`;
            if (qwin) qwin.textContent = `queued${pos} • total ${st.total}`;
          } else {
            const extra = `~${(avgFps || 0).toFixed(1)} fps • ETA ${fmtTime(eta)}`;
            els.exportStatus.textContent = `${st.state} – ${st.done}/${st.total} (${extra})`;
            if (qwin) {
              qwin.textContent = `job ${st.id || ''} • ${st.state} • ${st.done}/${st.total} • ${extra}`;
            }
          }
        }
      },
      onTerminal: (st) => {
        if (!els.exportStatus) return;
        if (st.state === 'done') {
          els.exportStatus.textContent = `Done: ${st.saved || st.total} frame(s) to /mnt/raid0/octane/exports/${resolvedSubdir}`;
        } else if (st.state === 'cancelled') {
          els.exportStatus.textContent = 'Cancelled';
        } else if (st.state === 'error') {
          els.exportStatus.textContent = `Error: ${st.error || 'unknown'}`;
        }
      },
    });
    if (status?.subdir) {
      resolvedSubdir = status.subdir;
    }
    if (status.state === 'error') {
      const message = status.error || '';
      const normalized = message.toLowerCase();
      if (normalized.includes('not implemented')) {
        return fallbackToClient('not-implemented', message || 'server export not implemented');
      }
      const err = new Error(message || 'strobos export failed');
      err.jobStatus = status;
      throw err;
    }
    return resolvedSubdir;
  } catch (err) {
    return fallbackToClient('request-failed', err);
  }
}

if (els.exportSeq) {
  els.exportSeq.addEventListener('click', async () => {
    if (state.isExporting) return;
    state.isExporting = true;
    state.cancelExport = false;
    els.exportSeq.disabled = true;
    if (els.cancelExport) els.cancelExport.classList.remove('hidden');
    let finalStatusMessage = 'Done.';
    const cleanup = () => {
      const wasCancelled = state.cancelExport;
      state.isExporting = false;
      state.cancelExport = false;
      els.exportSeq.disabled = false;
      if (els.cancelExport) els.cancelExport.classList.add('hidden');
      if (els.exportStatus) {
        const message = wasCancelled ? 'Cancelled' : finalStatusMessage;
        if (message) {
          els.exportStatus.textContent = message;
        }
      }
      if (els.exportProgress) els.exportProgress.style.width = '0%';
    };

    try {
      const total = getExportTotalFrames();
      const range = resolveExportRange(total);
      const project = getScopedProjectName();
      const exportRoot = EXPORT_SAVE_BASE.replace(/\/+$/, '');
      const requestedSubdir = await promptForExportSubdir(project, exportRoot);
      if (!requestedSubdir) {
        finalStatusMessage = 'Cancelled';
        return;
      }

      let hardSubdir = requestedSubdir;
      const { settings, pipeline } = buildExportConfigs(range);

      if (state.serverMode) {
        hardSubdir = await runServerExport({ range, hardSubdir, pipeline, settings }) || hardSubdir;
      } else {
        await runLocalCanvasExport({ range, hardSubdir, settings });
      }
    } catch (err) {
      console.error('export sequence failed', err);
      finalStatusMessage = `Error: ${err.message || 'unknown'}`;
    } finally {
      cleanup();
    }
  });
}


if (els.cancelExport) {
  els.cancelExport.addEventListener('click', () => {
    if (state.isExporting) {
      state.cancelExport = true;
    }
  });
}

// Fallback client-side batch export for server frames when /api/batch-export is unavailable
async function fallbackBatchExportClientSide({ range, hardSubdir, payload, pipeline, settings }) {
  const { from, to } = range;
  const total = to - from + 1;
  const settingsSnapshot = settings || buildExportSettings(from, to);
  try {
    await saveJsonToServer(hardSubdir, 'settings.json', JSON.stringify(settingsSnapshot, null, 2));
  } catch (err) {
    console.warn('settings save failed (fallback)', err);
  }
  const effectivePipeline = pipeline || payload?.pipeline;
  updateExportProgress(0, total);
  for (let i = from; i <= to; i += 1) {
    if (state.cancelExport) break;
    try {
      const framePayload = {
        ...payload,
        pipeline: JSON.parse(JSON.stringify(effectivePipeline || {})),
        range: { from: i, to: i },
        index: i,
        workers: 1,
      };
      const r = await fetch('/api/process-frame', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(framePayload) });
      if (!r.ok) throw new Error('process failed');
      const blob = await r.blob();
      const arrayBuffer = await blob.arrayBuffer();
      const base64 = arrayBufferToBase64(arrayBuffer);
      const savePayload = {
        filename: formatFootageFilename(i),
        subdir: hardSubdir,
        data: `data:image/png;base64,${base64}`
      };
      const s = await fetch('/api/save-file', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(savePayload) });
      if (!s.ok) throw new Error('save failed');
      updateExportProgress(i - from + 1, total);
    } catch (e) {
      console.error('client export error', e);
      if (els.exportStatus) els.exportStatus.textContent = `Error at ${i}`;
      break;
    }
    await sleep(5);
  }
}

// Paginator: go to frame
if (els.gotoFrame) {
  const handler = debounce(()=>{
    const f = Math.max(0, +(els.gotoFrame.value||0)|0);
    if (state.serverMode) {
      loadServerFrame(f);
    } else if (state.srcType==='video') {
      const fps = state.fps; const total = Math.max(1, Math.floor((els.vid.duration||0) * fps));
      const ff = Math.max(0, Math.min(total-1, f));
      els.vid.pause(); els.vid.currentTime = ff / fps;
    }
  }, 250);
  els.gotoFrame.addEventListener('input', handler);
}



// ---- Server source wiring ----
async function fetchServerDirs() {
  const root = (els.serverRoot?.value||'/mnt/raid0/octane/sources/pink_panther_frames').trim();
  try {
    if (els.srvBusy) els.srvBusy.classList.remove('hidden');
    if (els.useServerFrames) els.useServerFrames.disabled = true;
    if (els.srvStatus) els.srvStatus.textContent = `checking dirs… (${root})`;
    const resp = await fetch(`/api/list-dirs?root=${encodeURIComponent(root)}`, { cache:'no-store' });
    const data = await resp.json();
    const dirs = data && data.dirs || [];
    const statsArr = Array.isArray(data?.stats) ? data.stats : [];
    const stats = new Map(statsArr.map(s => [s.name, s.total]));
    if (els.serverDirSelect) {
      els.serverDirSelect.innerHTML = '';
      dirs.forEach(name=>{
        const o=document.createElement('option');
        const total = stats.has(name) ? stats.get(name) : undefined;
        o.value=name;
        o.textContent = (typeof total==='number') ? `${name} (${total})` : name;
        els.serverDirSelect.appendChild(o);
      });
    }
    if (dirs.length === 0) {
      if (els.srvStatus) els.srvStatus.textContent = `0 dirs (check path)`;
      console.warn('Server dirs: no directories at root', root);
    } else {
      if (els.srvStatus) els.srvStatus.textContent = `${dirs.length} dirs`;
    }
  } catch (e) {
    if (els.srvStatus) els.srvStatus.textContent = 'dirs failed';
    console.error('list-dirs failed for root', root, e);
  }
  finally {
    if (els.srvBusy) els.srvBusy.classList.add('hidden');
    if (els.useServerFrames) els.useServerFrames.disabled = false;
  }
}

async function fetchServerFilesCount() {
  const root = (els.serverRoot?.value||'/mnt/raid0/octane/sources/pink_panther_frames').trim();
  const dirName = els.serverDirSelect?.value || '';
  if (!dirName) return 0;
  const dir = root.replace(/\/$/, '') + '/' + dirName;
  try {
    if (els.srvBusy) els.srvBusy.classList.remove('hidden');
    const resp = await fetch(`/api/list-files?dir=${encodeURIComponent(dir)}`, { cache:'no-store' });
    const data = await resp.json();
    const total = data && data.total || 0;
    state.serverTotal = total;
    if (els.totalFrames) els.totalFrames.textContent = `/${total}`;
    // enable or disable nav buttons based on availability
    const en = total > 0;
    for (const id of ['navBack1','navBack10','navBack100','navFwd1','navFwd10','navFwd100']) { if (els[id]) els[id].disabled = !en; }
    if (els.rangeFrom) { els.rangeFrom.min='0'; els.rangeFrom.max=String(Math.max(0,total-1)); }
    if (els.rangeTo) { els.rangeTo.min='0'; els.rangeTo.max=String(Math.max(0,total-1)); }
    if (els.gotoFrame) { els.gotoFrame.min='0'; els.gotoFrame.max=String(Math.max(0,total-1)); }
    if (els.exportSeq) els.exportSeq.disabled = total<=0;
    if (els.srvStatus) els.srvStatus.textContent = `${total} files`;
    return total;
  } catch (e) { if (els.srvStatus) els.srvStatus.textContent = 'files failed'; console.error('list-files failed for dir', dir, e); return 0; }
  finally { if (els.srvBusy) els.srvBusy.classList.add('hidden'); }
}

// Streaming progress for counting files using SSE
let countES = null;
function startCountFilesProgress() {
  return new Promise((resolve) => {
    const root = (els.serverRoot?.value||'/mnt/raid0/octane/sources/pink_panther_frames').trim();
    const dirName = els.serverDirSelect?.value || '';
    if (!dirName) { resolve(0); return; }
    const dir = root.replace(/\/$/, '') + '/' + dirName;
    try { if (countES) { countES.close(); countES = null; } } catch {}
    if (els.srvBusy) els.srvBusy.classList.remove('hidden');
    if (els.srvStatus) els.srvStatus.textContent = 'scanning…';
    if (els.srvProgWrap) els.srvProgWrap.classList.remove('hidden');
    if (els.srvProgBar) els.srvProgBar.style.width = '0%';
    if (els.srvProgText) els.srvProgText.textContent = '';
    let lastTotal = 0;
    countES = new EventSource(`/api/count-files?dir=${encodeURIComponent(dir)}`);
    countES.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data||'{}');
        if (typeof data.totalEntries === 'number' && typeof data.count === 'number') {
          const pct = Math.max(0, Math.min(100, Math.round((data.count/(data.totalEntries||1))*100)));
          if (els.totalFrames) els.totalFrames.textContent = `/${data.count}`;
          if (els.srvStatus) els.srvStatus.textContent = `scanning…`;
          if (els.srvProgBar) els.srvProgBar.style.width = pct + '%';
          if (els.srvProgText) els.srvProgText.textContent = `${data.count}/${data.totalEntries} (${pct}%)`;
        }
        if (data.done) {
          lastTotal = data.total|0;
          if (els.totalFrames) els.totalFrames.textContent = `/${lastTotal}`;
          if (els.srvStatus) els.srvStatus.textContent = `${lastTotal} files`;
          if (els.srvProgBar) els.srvProgBar.style.width = '100%';
          if (els.srvProgText) els.srvProgText.textContent = `${lastTotal} files`;
          state.serverTotal = lastTotal;
          // Auto-load frame 0 when done and nothing is shown yet
          try { if (lastTotal>0 && (!state.srcType || !state.img)) { if (els.gotoFrame) els.gotoFrame.value='0'; loadServerFrame(0); } } catch {}
          try { countES.close(); } catch {}
          countES = null;
          if (els.srvBusy) els.srvBusy.classList.add('hidden');
          setTimeout(()=>{ if (els.srvProgWrap) els.srvProgWrap.classList.add('hidden'); }, 600);
          resolve(lastTotal);
        }
      } catch (e) { /* ignore parse errors */ }
    };
    countES.onerror = () => {
      // fallback to non-streaming count
      try { countES.close(); } catch {}
      countES = null;
      fetchServerFilesCount().then((t)=>{ if (els.srvProgWrap) els.srvProgWrap.classList.add('hidden'); resolve(t); });
    };
  });
}

async function loadServerFrame(index) {
  if (state.isNavigating) return;
  state.isNavigating = true;
  const navButtons = ['navBack1','navBack10','navBack100','navFwd1','navFwd10','navFwd100'];
  navButtons.forEach(id => { if (els[id]) els[id].disabled = true; });

  const root = (els.serverRoot?.value||'/mnt/raid0/octane/sources/pink_panther_frames').trim();
  const dirName = els.serverDirSelect?.value || '';
  if (!dirName) { state.isNavigating = false; return; }
  const dir = root.replace(/\/$/, '') + '/' + dirName;
  const basePalette = currentPalette() || [];
  const palette = state.currentPalette || activePalette();
  const range = getPaletteRangeSettings(basePalette.length);
  const w = Math.max(1, (+els.outW.value|0));
  const h = Math.max(1, (+els.outH.value|0));
  const body = {
    dir,
    index: Math.max(0, index|0),
    // Use explicit scheme: frame_00000.png (pad 5)
    prefix: 'frame_',
    pad: 5,
    width: w,
    height: h,
    levels: { doGray: !!els.doGray.checked, black:+els.lvlB.value|0, white:+els.lvlW.value|0, gamma:+els.lvlG.value/100, invert: !!(els.invert&&els.invert.checked) },
    mosaic: { enabled: !!(els.doMosaic&&els.doMosaic.checked), blockW:+els.blkW.value|0, blockH:+els.blkH.value|0 },
    posterize: { enabled: !!(els.doPoster&&els.doPoster.checked), levels:+els.postL.value|0 },
    palette: {
      enabled: !!(els.doPalette&&els.doPalette.checked),
      useLab: !!(els.useLab&&els.useLab.checked),
      colors: (palette||[]),
      baseColors: basePalette,
      rangeStart: range.start,
      rangeEnd: range.end,
      rangeCount: range.count,
    }
  };
  try {
    if (els.srvBusy) els.srvBusy.classList.remove('hidden');
    if (els.srvStatus) els.srvStatus.textContent = 'processing…';
    const resp = await fetch('/api/process-frame', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error('process failed');
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = ()=>{
      URL.revokeObjectURL(url);
      state.srcType='image';
      state.img=img;
      if (els.saveSnapshot) els.saveSnapshot.disabled = false;
      render();
      if (els.srvStatus) els.srvStatus.textContent = `frame ${index}`;
    };
    img.onerror = ()=>{ URL.revokeObjectURL(url); if (els.srvStatus) els.srvStatus.textContent = 'img error'; };
    img.src = url;
  } catch (e) {
    if (els.srvStatus) els.srvStatus.textContent = 'server error';
    console.error('process-frame failed', e);
  }
  finally {
    if (els.srvBusy) els.srvBusy.classList.add('hidden');
    state.isNavigating = false;
    navButtons.forEach(id => { if (els[id]) els[id].disabled = false; });
  }
}

async function initServerMode() {
  state.serverMode = !!(els.useServerFrames && els.useServerFrames.checked);
  if (!state.serverMode) return;
  await fetchServerDirs();
  const total = await fetchServerFilesCount();
  if (total > 0) { if (els.gotoFrame) els.gotoFrame.value = '0'; await loadServerFrame(0); }
}

if (els.srvRefresh) els.srvRefresh.addEventListener('click', ()=>{
  fetchServerDirs().then(()=>{
    startCountFilesProgress().then(total=>{ if (total>0) { if (els.gotoFrame) els.gotoFrame.value='0'; loadServerFrame(0); } });
  });
});
if (els.serverDirSelect) els.serverDirSelect.addEventListener('change', ()=>{
  startCountFilesProgress().then(total=>{ if (total>0) { if (els.gotoFrame) els.gotoFrame.value='0'; loadServerFrame(0); } });
});
if (els.useServerFrames) els.useServerFrames.addEventListener('change', ()=>{ initServerMode(); });

// Debug: draw server frame directly (bypass processing pipeline)
async function drawRawServerFrame(index) {
  const root = (els.serverRoot?.value||'/mnt/raid0/octane/sources/pink_panther_frames').trim();
  const dirName = els.serverDirSelect?.value || '';
  if (!dirName) return;
  const dir = root.replace(/\/$/, '') + '/' + dirName;
  const w = Math.max(1, (+els.outW.value|0));
  const h = Math.max(1, (+els.outH.value|0));
  const body = { dir, index: Math.max(0, index|0), prefix:'frame_', pad:5, width:w, height:h };
  try {
    if (els.srvBusy) els.srvBusy.classList.remove('hidden');
    if (els.srvStatus) els.srvStatus.textContent = 'raw…';
    const resp = await fetch('/api/process-frame', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error('process failed');
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = ()=>{
      URL.revokeObjectURL(url);
      setCanvasSize(w, h);
      ctx.clearRect(0,0,w,h);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(img, 0, 0, w, h);
      if (els.srvStatus) els.srvStatus.textContent = `raw ${index}`;
    };
    img.onerror = ()=>{ URL.revokeObjectURL(url); if (els.srvStatus) els.srvStatus.textContent = 'raw img error'; };
    img.src = url;
  } catch (e) {
    if (els.srvStatus) els.srvStatus.textContent = 'raw server error';
    console.error('raw process-frame failed', e);
  } finally {
    if (els.srvBusy) els.srvBusy.classList.add('hidden');
  }
}

const rawBtn = document.getElementById('showRaw');
if (rawBtn) rawBtn.addEventListener('click', ()=>{
  const idx = +(els.gotoFrame?.value||0)|0; drawRawServerFrame(idx);
});

// Export ID map (grayscale indices) and palette JSON
if (els.saveIndex) {
  els.saveIndex.addEventListener('click', ()=>{
    const ids = state.ids; const pal = state.currentPalette;
    if (!ids || !pal) { if (els.exportStatus) els.exportStatus.textContent = 'No IDs/palette to export'; return; }
    const w = els.stage.width, h = els.stage.height;
    const c = document.createElement('canvas'); c.width=w; c.height=h;
    const cctx = c.getContext('2d');
    const img = cctx.createImageData(w,h);
    const d = img.data;
    for (let i=0, p=0; i<ids.length; i++, p+=4) {
      const v = ids[i]; d[p]=v; d[p+1]=v; d[p+2]=v; d[p+3]=255;
    }
    cctx.putImageData(img, 0, 0);
    c.toBlob((blob)=>{
      if (!blob) return;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'indices.png';
      document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 1500);
    }, 'image/png');
  });
}
if (els.savePalette) {
  els.savePalette.addEventListener('click', ()=>{
    const pal = state.currentPalette || activePalette();
    if (!pal || pal.length===0) { if (els.exportStatus) els.exportStatus.textContent = 'No palette selected'; return; }
    const data = pal.map(([r,g,b],i)=>({ index:i, r, g, b, hex:'#'+((1<<24)|(r<<16)|(g<<8)|b).toString(16).slice(1) }));
    const blob = new Blob([JSON.stringify({ colors:data }, null, 2)], { type:'application/json' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'palette.json';
    document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  });
}

// Zoom controls
if (els.zoom && els.zoomLabel) {
  const stageSection = document.getElementById('stageSection');
  const stageWrap = document.getElementById('stageWrap');

  const applyZoom = (scale, { updateSlider=true }={}) => {
    const clamped = Math.max(0.1, Math.min(8, scale));
    state.zoomScale = clamped;
    if (els.stage) {
      els.stage.style.transformOrigin = 'center center';
      els.stage.style.transform = `scale(${clamped})`;
    }
    const pct = Math.round(clamped * 100);
    if (updateSlider && els.zoom) els.zoom.value = String(pct);
    els.zoomLabel.textContent = `${pct}%`;
  };

  const autoFit = () => {
    if (!stageWrap) return;
    const hdrH = (document.querySelector('header')?.getBoundingClientRect().height) || 0;
    const botEl = document.getElementById('sbBottom');
    const botH = botEl ? botEl.getBoundingClientRect().height : 0;
    const availHViewport = Math.max(1, Math.floor(window.innerHeight - hdrH - botH));
    if (stageSection) {
      stageSection.style.height = `${availHViewport}px`;
      stageSection.style.paddingBottom = botH ? `${Math.max(0, botH - 8)}px` : '0';
    }
    if (stageWrap) {
      stageWrap.style.paddingBottom = botH ? `${Math.max(16, botH)}px` : '16px';
    }
    const cw = els.stage.width || 1;
    const ch = els.stage.height || 1;
    const availW = Math.max(1, (stageSection?.clientWidth || stageWrap.clientWidth));
    const availH = Math.max(1, (stageSection?.clientHeight || stageWrap.clientHeight));
    const s = Math.max(0.1, Math.min(availW / cw, availH / ch));
    if (state.zoomMode === 'auto') {
      applyZoom(s, { updateSlider: true });
    }
  };

  const rafAuto = () => requestAnimationFrame(autoFit);

  els.zoom.disabled = false;
  els.zoom.addEventListener('input', () => {
    const pct = Math.max(10, Math.min(800, +els.zoom.value || 100));
    state.zoomMode = 'manual';
    applyZoom(pct / 100);
  });

  if (els.zoomReset) els.zoomReset.addEventListener('click', () => {
    state.zoomMode = 'manual';
    applyZoom(1);
  });

  const fitBtn = document.getElementById('zoomFit');
  if (fitBtn) fitBtn.addEventListener('click', () => {
    state.zoomMode = 'auto';
    rafAuto();
  });

  window.addEventListener('resize', rafAuto);

  const ob = new ResizeObserver(() => {
    rafAuto();
  });
  if (stageWrap) ob.observe(stageWrap);
  const sb = document.getElementById('sbBottom'); if (sb) ob.observe(sb);
  const hd = document.querySelector('header'); if (hd) ob.observe(hd);

  // Initial fit
  state.zoomMode = 'auto';
  autoFit();
}

// Mosaic <-> Octane unit linking via BroadcastChannel

// ----- Presets: HD / 4K / 8K / Custom + user-defined -----
const SB_PRESET_KEY = 'sbSizePresetsV1';
function loadSbPresets() {
  try { return JSON.parse(localStorage.getItem(SB_PRESET_KEY)) || []; } catch { return []; }
}
function saveSbPresets(v){ try { localStorage.setItem(SB_PRESET_KEY, JSON.stringify(v)); } catch {} }
function populateSbPresets() {
  const sel = els.sbPreset; if (!sel) return;
  const customs = loadSbPresets();
  const defs = [
    { id:'hd', label: RESOLUTIONS.hd.label, w:RESOLUTIONS.hd.w, h:RESOLUTIONS.hd.h },
    { id:'4k', label: RESOLUTIONS['4k'].label, w:RESOLUTIONS['4k'].w, h:RESOLUTIONS['4k'].h },
    { id:'8k', label: RESOLUTIONS['8k'].label, w:RESOLUTIONS['8k'].w, h:RESOLUTIONS['8k'].h },
  ];
  sel.innerHTML = '';
  for (const p of defs) {
    const o = document.createElement('option'); o.value = JSON.stringify({w:p.w,h:p.h}); o.textContent = p.label; sel.appendChild(o);
  }
  if (customs.length) {
    const g = document.createElement('optgroup'); g.label = 'Custom';
    for (const c of customs) { const o=document.createElement('option'); o.value=JSON.stringify({w:c.w,h:c.h}); o.textContent=c.name+` (${c.w}×${c.h})`; g.appendChild(o); }
    sel.appendChild(g);
  }
  const oc = document.createElement('option'); oc.value = 'custom'; oc.textContent = 'Cstm…'; sel.appendChild(oc);
  sel.value = JSON.stringify({w:+els.outW.value|0, h:+els.outH.value|0});
}
if (els.sbPreset) {
  populateSbPresets();
  els.sbPreset.addEventListener('change', ()=>{
    const v = els.sbPreset.value;
    if (v === 'custom') return; // keep current fields
    try {
      const {w,h} = JSON.parse(v);
      if (w>0 && h>0) {
        els.outW.value = String(w);
        els.outH.value = String(h);
        setCanvasSize(w,h);
        render();
      }
    } catch {}
  });
}
if (els.sbAddPreset) {
  els.sbAddPreset.addEventListener('click', ()=>{
    const w = +els.outW.value|0, h = +els.outH.value|0;
    if (!(w>0 && h>0)) return;
    const name = (prompt('Preset name (e.g., 2K Landscape):','')||'').trim();
    if (!name) return;
    const list = loadSbPresets();
    // Replace if same name
    const idx = list.findIndex(p=>p.name===name);
    if (idx>=0) list[idx] = { name, w, h }; else list.push({ name, w, h });
    saveSbPresets(list);
    populateSbPresets();
    try { els.sbPreset.value = JSON.stringify({w,h}); } catch {}
  });
}
const bc = ('BroadcastChannel' in window) ? new BroadcastChannel('octane-sync') : null;
if (bc) {
  bc.onmessage = (ev) => {
    const m = ev.data || {};
    if (m.type === 'gridInfo' && typeof m.unitW === 'number' && typeof m.unitH === 'number') {
      state.unitW = Math.max(1, Math.round(m.unitW));
      state.unitH = Math.max(1, Math.round(m.unitH));
      els.unitInfo.textContent = `unit ${state.unitW}×${state.unitH}px`;
      if (els.linkUnit.checked) {
        els.blkW.value = String(state.unitW);
        els.blkH.value = String(state.unitH);
        render();
      }
      if (m.bgColor && els.overlayKeyColor) {
        els.overlayKeyColor.value = m.bgColor;
      }
    }
    if (m.type === 'previewShot' && typeof m.dataUrl === 'string') {
      const img = new Image();
      img.onload = ()=>{ state.overlayImg = img; render(); };
      img.onerror = ()=>{};
      img.src = m.dataUrl;
    }
    if (m.type === 'setProjectName' && typeof m.name === 'string') {
      if (els.projectNameHdr && els.projectNameHdr.value !== m.name) {
        els.projectNameHdr.value = m.name;
        try { localStorage.setItem(PN_KEY, m.name); } catch {} // Persist the received name
      }
    }
  };
}

els.linkUnit.addEventListener('change', ()=>{
  const link = !!els.linkUnit.checked;
  els.blkW.disabled = link; els.blkH.disabled = link;
  if (link && state.unitW && state.unitH) {
    els.blkW.value = String(state.unitW);
    els.blkH.value = String(state.unitH);
  }
  render();
});

function requestOverlay() {
  if (!bc) { if (els.importStatus) els.importStatus.textContent = 'Overlay requires BroadcastChannel'; return; }
  try { bc.postMessage({ type: 'requestPreview' }); } catch {}
}

if (els.overlayRefresh) {
  els.overlayRefresh.addEventListener('click', ()=>{ requestOverlay(); });
}
if (els.overlayOn) {
  els.overlayOn.addEventListener('change', ()=>{ if (els.overlayOn.checked && !state.overlayImg) requestOverlay(); render(); });
}
if (els.overlayKey) els.overlayKey.addEventListener('change', ()=>{ render(); });
if (els.overlayKeyColor) els.overlayKeyColor.addEventListener('input', ()=>{ render(); });
if (els.overlayTol) els.overlayTol.addEventListener('input', ()=>{ render(); });

// Force refresh: re-render or reload current server frame
if (els.forceRefresh) {
  els.forceRefresh.addEventListener('click', ()=>{
    if (state.serverMode) {
      const idx = +(els.gotoFrame?.value||0)|0;
      loadServerFrame(idx);
    } else {
      render();
    }
  });
}

function drawOverlay(ctx, w, h) {
  if (!state.overlayImg) return;
  const keyOn = isChecked(els.overlayKey, false);
  if (!keyOn) {
    ctx.drawImage(state.overlayImg, 0, 0, w, h);
    return;
  }
  const keyHex = (els.overlayKeyColor && els.overlayKeyColor.value) || '#000000';
  const tol = Math.max(0, Math.min(64, +(els.overlayTol && els.overlayTol.value || 8)));
  const iw = state.overlayImg.naturalWidth || state.overlayImg.width;
  const ih = state.overlayImg.naturalHeight || state.overlayImg.height;
  const ov = document.createElement('canvas'); ov.width = iw; ov.height = ih;
  const octx = ov.getContext('2d', { willReadFrequently: true });
  octx.drawImage(state.overlayImg, 0, 0);
  const img = octx.getImageData(0,0,iw,ih);
  const d = img.data;
  const [kr,kg,kb] = hexToRgb(keyHex);
  const t2 = tol*tol;
  for (let i=0;i<d.length;i+=4) {
    const dr=d[i]-kr, dg=d[i+1]-kg, db=d[i+2]-kb;
    if (dr*dr + dg*dg + db*db <= t2) d[i+3]=0;
  }
  octx.putImageData(img, 0, 0);
  ctx.drawImage(ov, 0, 0, w, h);
}

// Public integration hook for future linking
window.SANDBOX = {
  setState(updates) {
    const map = {
      outW: 'outW', outH: 'outH', fit: 'fit', doGray: 'doGray',
      lvlB: 'lvlB', lvlG: 'lvlG', lvlW: 'lvlW', blkW: 'blkW', blkH: 'blkH',
      postL: 'postL', palMode: 'palMode', palRangeLow: 'palRangeLow', palRangeHigh: 'palRangeHigh', scaleOut: 'scaleOut'
    };
    Object.entries(updates||{}).forEach(([k,v])=>{
      const id = map[k]; if (!id || !els[id]) return;
      if (els[id].type === 'checkbox') els[id].checked = !!v; else els[id].value = v;
    });
    render();
  },
  getState() {
    return {
      outW: +els.outW.value|0, outH: +els.outH.value|0, fit: els.fit.value,
      doGray: !!els.doGray.checked, lvlB: +els.lvlB.value|0, lvlG: +els.lvlG.value|0, lvlW: +els.lvlW.value|0,
      blkW: +els.blkW.value|0, blkH: +els.blkH.value|0, postL: +els.postL.value|0,
      palMode: els.palMode.value,
      palRangeLow: +els.palRangeLow.value|0,
      palRangeHigh: +els.palRangeHigh.value|0,
      scaleOut: +els.scaleOut.value|0
    };
  },
  loadImageFile,
  loadVideoFile,
  render: ()=>render(),
  getCanvas: ()=>els.stage,
  getIndexBuffer: ()=>state.ids,
  getPalette: ()=>state.currentPalette || activePalette(),
};

// Initial UI state
els.customPal.style.display = 'none';
els.builtPal.style.display = 'none';
els.blkW.disabled = false; els.blkH.disabled = false;
// Pull size from main app if available
syncCanvasSizeFromMain();
// Preload palettes on load
fetchPalettesOnDemand().catch(()=>{});

// Hardcoded default server source and range on load
(async function initServerDefaults(){
  try {
    if (els.useServerFrames) els.useServerFrames.checked = true;
    if (els.serverRoot) els.serverRoot.value = '/mnt/raid0/octane/sources/pink_panther_frames';
    state.serverMode = true;
    if (els.srvStatus) els.srvStatus.textContent = `init… (${els.serverRoot.value})`;
    await fetchServerDirs();
    // Prefer '003' directory if available, else first
    if (els.serverDirSelect && els.serverDirSelect.options.length > 0) {
      const opts = [...els.serverDirSelect.options];
      const wanted = opts.find(o=>o.value==='003');
      if (wanted) els.serverDirSelect.value = '003'; else els.serverDirSelect.selectedIndex = 0;
    }
    await fetchServerFilesCount();
    if (els.gotoFrame) els.gotoFrame.value = '0';
    await loadServerFrame(0);
  } catch {}
})();

render();

// Move fieldsets into bottom tab panes and hide aside (to mimic main app bottom layout)
(function setupBottomTabs(){
  const aside = document.getElementById('sbAside');
  const panes = {
    sources: document.getElementById('sb-pane-sources'),
    calib: document.getElementById('sb-pane-calib'),
    process: document.getElementById('sb-pane-process'),
    palettes: document.getElementById('sb-pane-palettes'),
    export: document.getElementById('sb-pane-export'),
  };
  if (!aside || !panes.sources) return;
  const mapLegendToCat = (name)=>{
    const t = String(name||'').toLowerCase();
    if (/(view|import|crop|canvas|overlay|server)/.test(t)) return 'sources';
    if (/levels/.test(t)) return 'process';
    if (/(mosaic|posterize)/.test(t)) return 'process';
    if (/palette/.test(t)) return 'palettes';
    if (/export/.test(t)) return 'export';
    return 'sources';
  };
  const sets = [...aside.querySelectorAll('fieldset')];
  sets.forEach(fs=>{
    const lg = fs.querySelector('legend');
    const cat = mapLegendToCat(lg ? lg.textContent : '');
    const host = panes[cat];
    if (host) host.appendChild(fs);
  });
  // Ensure fieldsets are visible inside their panes by removing any inline display styles
  sets.forEach(fs=>{ fs.style.display = ''; });
  // Hide the original aside now that controls are moved into bottom panes
  aside.style.display = 'none';
  // Collapse the grid to a single column so the preview can use full width
  const main = document.querySelector('main');
  if (main) main.style.gridTemplateColumns = '1fr';
  // Safety: force the Palette Preview module into Palettes pane if not already moved
  try {
    const previewFs = document.getElementById('builtPreviewWrap')?.closest('fieldset');
    if (previewFs && panes.palettes && previewFs.parentElement !== panes.palettes) {
      panes.palettes.appendChild(previewFs);
    }
  } catch {}
  // Initial auto-fit after panes are laid out
  try { requestAnimationFrame(()=>{ window.dispatchEvent(new Event('resize')); }); } catch {}
  // Wire bottom tab buttons
  const tabs = [
    { btn:'sb-btn-sources', pane:'sb-pane-sources' },
    { btn:'sb-btn-calib', pane:'sb-pane-calib' },
    { btn:'sb-btn-process', pane:'sb-pane-process' },
    { btn:'sb-btn-palettes', pane:'sb-pane-palettes' },
    { btn:'sb-btn-export', pane:'sb-pane-export' },
  ];
  const show = (paneId)=>{
    tabs.forEach(t=>{
      const btn = document.getElementById(t.btn);
      const pane = document.getElementById(t.pane);
      const on = (t.pane===paneId);
      if (btn) btn.setAttribute('aria-selected', on ? 'true' : 'false');
      if (pane) pane.style.display = on ? '' : 'none';
    });
    // Nudge auto-fit after layout changes so preview fits between header and tabs
    try { requestAnimationFrame(()=>{ window.dispatchEvent(new Event('resize')); }); } catch {}
  };
  tabs.forEach(t=>{
    const b = document.getElementById(t.btn);
    if (b) b.addEventListener('click', ()=>show(t.pane));
  });
  show('sb-pane-sources');
})();

// Header overlay mirror and portrait toggle
(function setupHeaderControls(){
  const hdrOverlay = document.getElementById('overlayOnHdr');
  if (hdrOverlay && els.overlayOn) {
    hdrOverlay.checked = !!els.overlayOn.checked;
    hdrOverlay.addEventListener('change', ()=>{
      els.overlayOn.checked = !!hdrOverlay.checked;
      if (hdrOverlay.checked && !state.overlayImg) { try { requestOverlay(); } catch {} }
      render();
    });
  }
  const hdrRefresh = document.getElementById('forceRefresh');
  if (hdrRefresh) {
    hdrRefresh.addEventListener('click', ()=>{
      if (hdrOverlay && hdrOverlay.checked) { try { requestOverlay(); } catch {} }
      if (state.serverMode) {
        const idx = +(els.gotoFrame?.value||0)|0; loadServerFrame(idx);
      } else {
        render();
      }
    });
  }
  const portrait = document.getElementById('portrait');
  if (portrait && els.outW && els.outH) {
    // Portrait disabled for now per request; reserve for merge
    portrait.style.display = 'none';
  }
  // Panels collapse toggle with persistence
  const COLLAPSE_KEY = 'sbPanelsCollapsed';
  const btnPanels = document.getElementById('togglePanels');
  const applyCollapsed = (on) => {
    document.body.classList.toggle('collapsed', !!on);
    try { localStorage.setItem(COLLAPSE_KEY, on ? '1' : '0'); } catch {}
  };
  if (btnPanels) {
    btnPanels.addEventListener('click', ()=>{
      const on = !document.body.classList.contains('collapsed');
      applyCollapsed(on);
      requestAnimationFrame(()=>{ const e=new Event('resize'); window.dispatchEvent(e); });
    });
  }
  try { const saved = localStorage.getItem(COLLAPSE_KEY); if (saved==='1') applyCollapsed(true); } catch {}
  // Project name persistence
  const PN_KEY = 'sbProjectName';
  if (els.projectNameHdr) {
    try { const p = localStorage.getItem(PN_KEY)||''; if (p) els.projectNameHdr.value = p; } catch {}
    els.projectNameHdr.addEventListener('input', debounce(()=>{
      const newName = (els.projectNameHdr.value||'').trim();
      try { localStorage.setItem(PN_KEY, newName); } catch {}
      state.snapshotSubdir = null;
      if (bc) {
        try { bc.postMessage({ type: 'setProjectName', name: newName }); } catch {}
      }
    }, 300));
  }
  const hardReload = document.getElementById('hardReload');
  const nukeBtn = els.nukePage;
  const purgeAndReload = async (mode='reload') => {
    const btn = mode === 'nuke' ? nukeBtn : hardReload;
    const label = btn?.textContent;
    if (btn) {
      btn.disabled = true;
      btn.textContent = mode === 'nuke' ? 'Nuking…' : 'Reloading…';
    }
    try {
      // 1) Unregister all service workers
      if (navigator.serviceWorker?.getRegistrations) {
        const regs = await navigator.serviceWorker.getRegistrations();
        await Promise.all(regs.map(r => r.unregister().catch(()=>{})));
      }
      // 2) Clear CacheStorage
      if (window.caches?.keys) {
        const keys = await caches.keys();
        await Promise.all(keys.map(k => caches.delete(k).catch(()=>{})));
      }
      // 3) Clear IndexedDB (best-effort)
      try {
        const dbList = await (indexedDB?.databases ? indexedDB.databases() : Promise.resolve([]));
        if (Array.isArray(dbList)) {
          await Promise.all(dbList.map(db => db?.name ? new Promise(res => {
            const req = indexedDB.deleteDatabase(db.name);
            req.onsuccess = req.onerror = req.onblocked = () => res();
          }) : Promise.resolve()));
        }
      } catch {}
      // 4) Clear local/session storage
      try { localStorage?.clear?.(); } catch {}
      try { sessionStorage?.clear?.(); } catch {}
    } catch (err) {
      console.warn('purgeAndReload encountered an issue', err);
    }

    const url = new URL(window.location.href);
    if (mode === 'nuke') {
      url.searchParams.set('_nuke', Date.now().toString(36));
      url.searchParams.delete('nuke');
    } else {
      url.searchParams.delete('_nuke');
      url.searchParams.delete('nuke');
      url.searchParams.set('v', Date.now().toString(36));
    }
    window.location.replace(url.toString());
    if (btn && label) btn.textContent = label;
  };

  if (hardReload) hardReload.addEventListener('click', ()=>{ purgeAndReload('reload'); });
  if (nukeBtn) nukeBtn.addEventListener('click', ()=>{ purgeAndReload('nuke'); });

  // Optional: trigger purge via URL param ?nuke
  try {
    const sp = new URLSearchParams(window.location.search);
    if (sp.has('nuke')) {
      setTimeout(()=>purgeAndReload('reload'), 0);
    }
  } catch {}
})();
