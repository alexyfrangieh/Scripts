import { STORAGE_KEY, RESOLUTIONS } from './modules/config.js';
import { state, loadSettings } from './modules/state.js';
import { els } from './modules/dom.js';
import { initEventListeners } from './modules/listeners.js';
import { populateFonts } from './modules/fonts.js';
import { setCanvasSize, setZoom, computeFitZoom } from './modules/view.js';
import { initCollections } from './modules/collections.js';
import { scheduleRender } from './modules/rendering.js';

function applySettings(saved) {
  const w = Math.max(16, Math.floor(saved.w || state.w));
  const h = Math.max(16, Math.floor(saved.h || state.h));
  state.w = w;
  state.h = h;

  state.fit = !!saved.fit;
  els.fit.checked = state.fit;

  const z = Math.max(0.01, Math.min(10, Number(saved.zoom) || 1));
  state.scale = Math.max(1, Math.min(40, Math.floor(saved.scale || state.scale)));
  els.scale.value = String(state.scale);

  state.sample = ''; // Always start with a blank sample
  state.showGrid = !!saved.showGrid;
  if (els.grid) els.grid.checked = state.showGrid;
  state.columns = Math.max(1, Math.min(16, Math.floor(saved.columns || state.columns || 3)));
  if (els.columns) els.columns.value = String(state.columns);
  if (els.slotsTracks) els.slotsTracks.value = String(state.columns);
  state.fgColor = saved.fgColor || state.fgColor;
  state.bgColor = saved.bgColor || state.bgColor;
  if (els.fg) els.fg.value = state.fgColor;
  if (els.bg) els.bg.value = state.bgColor;
  // Alpha flags: controlled from Text tab preview; default OFF
  state.alphaFG = false;
  state.alphaBG = false;
  if (els.previewFgAlpha) els.previewFgAlpha.checked = false;
  if (els.previewBgAlpha) els.previewBgAlpha.checked = false;
  state.hollowBG = false;
  state.padAllOn = saved.padAllOn !== undefined ? !!saved.padAllOn : state.padAllOn;
  if (els.padAll) els.padAll.checked = state.padAllOn;
  state.gutterCols = Math.max(0, Math.min(8, Math.floor(saved.gutterCols || state.gutterCols)));
  if (els.gutter) els.gutter.value = String(state.gutterCols);
  state.vspacePx = Math.max(0, Math.min(32, Math.floor(saved.vspacePx || state.vspacePx)));
  if (els.vspace) els.vspace.value = String(state.vspacePx);
  state.aliasMode = saved.aliasMode || state.aliasMode;
  if (els.aliasing) els.aliasing.value = state.aliasMode;
  state.wrapMode = saved.wrapMode || state.wrapMode;
  if (els.wrapMode) els.wrapMode.value = state.wrapMode;
  state.truncateLines = Math.max(0, Math.floor(saved.truncateLines || 0));
  if (els.truncateLines) els.truncateLines.value = String(state.truncateLines);
  state.fps = Math.max(1, Math.min(120, Math.floor(saved.fps || state.fps || 25)));
  if (els.previewFps) els.previewFps.value = String(state.fps);
  // Project name
  if (typeof saved.projectName === 'string' && els.projectName) {
    state.projectName = saved.projectName;
    els.projectName.value = saved.projectName;
  }
  state.reelsUseSample = !!saved.reelsUseSample;
  state.reelsSampleName = saved.reelsSampleName || state.reelsSampleName || '';
  state.rtl = !!saved.rtl;
  if (els.arToggle) els.arToggle.checked = state.rtl;
  state.autoRtl = !!saved.autoRtl;
  if (els.autoRtl) els.autoRtl.checked = state.autoRtl;

  // Load font collections, ensuring backward compatibility
  if (saved.fontCollections) state.fontCollections = saved.fontCollections;
  if (saved.activeCollectionId) state.activeCollectionId = saved.activeCollectionId;
  // Set the active font from saved settings
  if (saved.fontId) state.fontId = saved.fontId;

  setCanvasSize(w, h);
  if (state.fit) {
    requestAnimationFrame(computeFitZoom);
  } else {
    setZoom(z);
  }
}

// Initialization
function init() {
  const saved = loadSettings(STORAGE_KEY);
  if (saved) {
    // Do not persist previously uploaded reels sample names across sessions
    if (saved.reelsSampleName) saved.reelsSampleName = '';
    // Ensure wrap default of 'none' if not set
    if (!saved.wrapMode) saved.wrapMode = 'none';
    applySettings(saved);
  } else {
    // Set default values for a fresh session
    setCanvasSize(state.w, state.h);
    setZoom(1);
    els.scale.value = String(state.scale);
    els.grid.checked = state.showGrid;
    if (els.columns) els.columns.value = String(state.columns);
    if (els.slotsTracks) els.slotsTracks.value = String(state.columns);
    els.fg.value = state.fgColor;
    els.bg.value = state.bgColor;
    if (els.wrapMode) els.wrapMode.value = state.wrapMode;
    if (els.truncateLines) els.truncateLines.value = String(state.truncateLines);
    if (els.previewFps) els.previewFps.value = String(state.fps);
  }

  initEventListeners();
  populateFonts();
  initCollections();
  // Persist project name on change
  if (els.projectName) {
    els.projectName.addEventListener('input', ()=>{
      state.projectName = (els.projectName.value||'').trim();
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        const data = raw ? JSON.parse(raw) : {};
        data.projectName = state.projectName;
        localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
      } catch {}
    });
  }

  // Pull default export base path from server env and set UI
  try {
    fetch('/api/save-base', { cache: 'no-store' })
      .then(r => r.ok ? r.json() : null)
      .then(data => {
        if (data && data.basePath && els.exportPath) {
          els.exportPath.value = data.basePath;
        }
      }).catch(()=>{});
  } catch {}

  scheduleRender();
}

init();
