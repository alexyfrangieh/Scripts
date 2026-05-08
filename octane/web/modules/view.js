import { state, saveSettings } from './state.js';
import { els } from './dom.js';
import { VERSION, STORAGE_KEY } from './config.js';
import { scheduleRender } from './rendering.js';

export function setCanvasSize(w, h) {
  state.w = w;
  state.h = h;
  els.preview.width = w;
  els.preview.height = h;

  els.customW.value = String(w);
  els.customH.value = String(h);

  if (state.fit) computeFitZoom();
  saveSettings();
  scheduleRender();
}

export function computeFitZoom() {
  const pad = 24;
  const rect = els.canvasWrap.getBoundingClientRect();
  const cw = rect.width - pad;
  const ch = rect.height - pad;
  if (cw <= 0 || ch <= 0) return;

  const scale = Math.max(0.01, Math.min(cw / state.w, ch / state.h));
  setZoom(scale, { fromFit: true });
}

export function setZoom(scale, opts = {}) {
  const clampedScale = Math.max(0.01, Math.min(10, scale));
  state.zoom = clampedScale;
  const pct = Math.round(clampedScale * 100);
  els.zoom.value = String(pct);
  els.zoomLabel.textContent = pct + '%';

  els.preview.style.width = `${state.w * clampedScale}px`;
  els.preview.style.height = `${state.h * clampedScale}px`;

  if (!opts.fromFit) {
    state.fit = false;
    els.fit.checked = false;
  }
  saveSettings();
}

export function updateGridInfo() {
  const m = computeVisibleMetrics();
  const totalTexels = m.cols * m.rows;
  const totalChars = (state.sample || '').length;
  const slides = Math.max(1, Math.ceil(totalChars / Math.max(1, m.visibleChars)));

  if (els.pagesTotal) els.pagesTotal.textContent = String(slides);
  if (els.pageInput) {
    els.pageInput.min = '1';
    els.pageInput.max = String(slides);
    els.pageInput.value = String(state.page);
  }

  const alpha = state.alphaFG ? 'FG' : (state.alphaBG ? 'BG' : 'none');
  els.gridInfo.textContent = `${VERSION} • texels ${m.cols}×${m.rows} | ${totalTexels} • unit ${m.cellX}×${m.cellY}px • cols ${m.colCount}→${m.colWidthCols}`;
  // Broadcast unit size and colors so the sandbox can link mosaic cell size and key overlay BG
  try {
    if ('BroadcastChannel' in window) {
      (updateGridInfo._bc || (updateGridInfo._bc = new BroadcastChannel('octane-sync')))
        .postMessage({ type: 'gridInfo', unitW: m.cellX, unitH: m.cellY, w: state.w, h: state.h, version: VERSION, fgColor: state.fgColor, bgColor: state.bgColor });
    }
  } catch {}
  if (els.hdrRemainder) {
    els.hdrRemainder.innerHTML = `rem ${m.remX}×${m.remY} px`;
  }
}

// Sandbox overlay support: respond with a still of the preview canvas
let __bc;
try {
  if ('BroadcastChannel' in window) {
    __bc = new BroadcastChannel('octane-sync');
    __bc.onmessage = (ev) => {
      const msg = ev.data || {};
      if (msg.type === 'requestPreview' && els && els.preview) {
        try {
          const dataUrl = els.preview.toDataURL('image/png');
          __bc.postMessage({ type: 'previewShot', dataUrl });
        } catch {}
      }
    };
  }
} catch {}

export function computeVisibleMetrics() {
  const w = els.preview.width, h = els.preview.height;
  const lineH = Math.max(1, Math.round(state.cellH + state.vspacePx));
  const cols = Math.max(1, Math.floor(w / state.cellW));
  const rows = Math.max(1, Math.floor(h / lineH));
  const cellX = Math.round(state.cellW);
  const cellY = Math.round(lineH);
  const colCount = state.reelsEnabled ? Math.max(1, Math.floor(state.columns || 1)) : 1;
  const pad = state.padAllOn ? 1 : 0;
  const gutterCols = (state.reelsEnabled && colCount > 1) ? Math.max(0, Math.floor(state.gutterCols || 0)) : 0;
  const contentCols = Math.max(0, cols - (pad*2) - gutterCols * (colCount-1));
  const colWidthCols = Math.max(1, Math.floor(contentCols / Math.max(1, colCount)));
  const visibleChars = Math.max(1, colWidthCols * rows * colCount);
  const remX = Math.max(0, Math.round(w - cols * state.cellW));
  const remY = Math.max(0, Math.round(h - rows * lineH));
  return { w, h, cols, rows, cellX, cellY, colCount, pad, gutterCols, contentCols, colWidthCols, visibleChars, remX, remY };
}

export function measureCell() {
  // This function determines the final grid cell size (state.cellW, state.cellH).
  // It follows a two-step process:
  // 1. Ensure we have the font's "base" (unscaled) dimensions.
  // 2. Apply the user's scale multiplier to get the final cell size.
  // If export has locked metrics, use them verbatim to avoid line shifting.
  if (state.lockCellMetrics && state.lockCellW > 0 && state.lockCellH > 0) {
    state.cellW = state.lockCellW;
    state.cellH = state.lockCellH;
    return;
  }

  // Step 1: Determine base dimensions.
  // The primary source is fonts.json (via state.fontBaseW/H). If that data is missing (i.e., 0),
  // we perform a one-time measurement as a fallback.
  if (state.fontBaseW <= 0 || state.fontBaseH <= 0) {
    const canvas = document.createElement('canvas');
    canvas.width = 128;
    canvas.height = 128;
    const ctx = canvas.getContext('2d');
    
    const referenceSize = 16; // A standard size for measurement.
    ctx.font = `${referenceSize}px ${state.fontFamily}, monospace`;
    ctx.textBaseline = 'top';

    const m = ctx.measureText('M');
    const w = m.width || referenceSize * 0.6;
    const ascent = m.actualBoundingBoxAscent || referenceSize * 0.8;
    const descent = m.actualBoundingBoxDescent || referenceSize * 0.2;
    const h = ascent + descent;

    // Store the measured dimensions as the base for this font.
    state.fontBaseW = w;
    state.fontBaseH = h;
  }

  // Step 2: Calculate the final, scaled cell size for rendering.
  state.cellW = Math.max(1, Math.round(state.fontBaseW * state.scale));
  state.cellH = Math.max(1, Math.round(state.fontBaseH * state.scale));
}
