import { state } from './state.js';
import { els } from './dom.js';
import { hexToRgb } from './utils.js';
import { computeVisibleMetrics, measureCell, updateGridInfo } from './view.js';

let rafId = 0;
export function scheduleRender() {
  if (rafId) {
    cancelAnimationFrame(rafId);
  }
  rafId = requestAnimationFrame(() => {
    rafId = 0;
    render();
  });
}

// Renders one frame and resolves after the draw has completed and
// state.renderPending has returned to false. Useful for export flows.
export function renderFrame() {
  return new Promise((resolve) => {
    let seenPending = false;
    let settled = false;

    const settle = () => {
      if (settled) return;
      settled = true;
      resolve();
    };

    // Fallback: in background tabs RAF may be throttled or paused.
    const fallbackId = setTimeout(() => {
      // If we haven't even started a render by now, force one.
      if (!seenPending) {
        forceRenderNow();
      }
      // Give the draw a microtask to complete, then settle.
      setTimeout(settle, 0);
    }, 300);

    const tick = () => {
      // If we have not yet seen a render begin, ensure one is scheduled.
      if (!seenPending && !state.renderPending) {
        scheduleRender();
      }
      // Track when a render cycle is in progress.
      if (state.renderPending) {
        seenPending = true;
      }
      // Resolve once a render cycle has started and finished.
      if (seenPending && !state.renderPending) {
        clearTimeout(fallbackId);
        settle();
        return;
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}

// Force a synchronous render without waiting for requestAnimationFrame.
export function forceRenderNow() {
  render();
}

function render() {
  if (state.renderPending) return;
  state.renderPending = true;

  try {
  const canvas = els.preview;
  // Hint to the browser that we will read back pixels (getImageData) during export.
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
    const { width: w, height: h } = canvas;

    // First, always determine the correct cell size for the current font and scale.
    measureCell();

    if (ctx.imageSmoothingEnabled !== undefined) {
      ctx.imageSmoothingEnabled = state.aliasMode.startsWith('smooth');
    }

    drawBackground(ctx, w, h);
    updateGridInfo();
    drawTextContent(ctx, w, h); // This no longer needs to measure the cell itself.

  } finally {
    state.renderPending = false;
  }
}

function drawBackground(ctx, w, h) {
  // Start with a clear canvas
  ctx.clearRect(0, 0, w, h);
  const bg = hexToRgb(state.bgColor || '#0d47a1');
  // If background alpha is enabled, do not paint the background at all.
  if (state.alphaBG) {
    return; // Leave fully transparent background for export compositing
  }
  ctx.fillStyle = `rgb(${bg.r}, ${bg.g}, ${bg.b})`;
  ctx.fillRect(0, 0, w, h);

  const lineH = Math.max(1, Math.round(state.cellH + state.vspacePx));
  const cols = Math.floor(w / state.cellW);
  const rows = Math.floor(h / lineH);
  const fullW = Math.max(0, Math.floor(cols * state.cellW));
  const fullH = Math.max(0, Math.floor(rows * lineH));

  if (state.showGrid) {
    const sX = Math.max(1, Math.round(state.cellW));
    const sY = Math.max(1, Math.round(lineH));
    const c1 = '#f9fafb';
    const c2 = '#dde1e6';
    for (let y = 0, ry = 0; y < fullH; y += sY, ry++) {
      const evenRow = (ry % 2) === 0;
      for (let x = 0, rx = 0; x < fullW; x += sX, rx++) {
        const evenCol = (rx % 2) === 0;
        ctx.fillStyle = (evenRow ? (evenCol ? c1 : c2) : (evenCol ? c2 : c1));
        ctx.fillRect(x, y, Math.min(sX, fullW - x), Math.min(sY, fullH - y));
      }
    }
  }

  ctx.fillStyle = `rgb(${bg.r}, ${bg.g}, ${bg.b})`;
  if (fullW < w) ctx.fillRect(fullW, 0, w - fullW, h);
  if (fullH < h) ctx.fillRect(0, fullH, w, h - fullH);

  if (state.showGrid) {
    ctx.save();
    const sX = Math.max(1, Math.round(state.cellW));
    const sY = Math.max(1, Math.round(state.cellH));
    ctx.strokeStyle = 'rgba(255,255,255,0.15)';
    ctx.lineWidth = 1;
    for (let x = sX; x < fullW; x += sX) {
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, fullH);
      ctx.stroke();
    }
    for (let y = sY; y < fullH; y += sY) {
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(fullW, y + 0.5);
      ctx.stroke();
    }
    ctx.restore();
  }
}

function drawTextContent(ctx, w, h) {
  const lineH = Math.max(1, Math.round(state.cellH + state.vspacePx));
  const cols = Math.floor(w / state.cellW);
  const rows = Math.floor(h / lineH);
  const padVal = state.padAllOn ? 1 : 0;
  const contentCols = Math.max(0, cols - (padVal * 2));
  const contentRows = Math.max(0, rows - (padVal * 2));
  const ctxFontPx = state.cellH;

  ctx.fillStyle = state.fgColor;
  ctx.font = `${ctxFontPx}px ${state.fontFamily}, monospace`;
  ctx.textBaseline = 'top';
  ctx.direction = state.rtl ? 'rtl' : 'ltr';

  if (contentCols > 0 && contentRows > 0) {
    // Apply page offset by approximate character pages (standard mode only)
    const vm = computeVisibleMetrics();
    const visibleChars = Math.max(1, vm.visibleChars || (vm.colWidthCols * rows * Math.max(1, Math.floor(state.columns || 1))));
    const startChar = Math.max(0, (Math.max(1, state.page) - 1) * visibleChars);
    let sampleSrc = state.sample || '';
    if (state.truncateLines > 0) {
      sampleSrc = sampleSrc.split('\n').slice(0, state.truncateLines).join('\n');
    }
    const sampleForPage = sampleSrc.slice(startChar);
    // Auto RTL detection for Block mode rendering without toggling state
    const useRtl = state.rtl || (state.autoRtl && /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/.test(sampleForPage));

    const layer = document.createElement('canvas');
    layer.width = w;
    layer.height = h;
    // Quantization reads back pixels; request an optimized context.
    const lctx = layer.getContext('2d', { willReadFrequently: true });
    lctx.fillStyle = state.fgColor || '#00ff00';
    if (lctx.imageSmoothingEnabled !== undefined) {
      lctx.imageSmoothingEnabled = state.aliasMode.startsWith('smooth');
    }
    lctx.font = `${ctxFontPx}px ${state.fontFamily}, monospace`;
    lctx.textBaseline = 'top';
    lctx.direction = state.rtl ? 'rtl' : 'ltr';
    lctx.textAlign = state.rtl ? 'right' : 'left';

    // Use full line height for padding to avoid vertical underfill
    const startY = padVal * lineH;
    const colsCount = state.reelsEnabled ? Math.max(1, Math.floor(state.columns)) : 1;
    const gutterCols = state.reelsEnabled && (colsCount > 1) ? Math.max(0, Math.floor(state.gutterCols || 0)) : 0;
    const gutters = gutterCols * Math.max(0, colsCount - 1);
    const usableCols = Math.max(0, contentCols - gutters);
    // Base column width; last column will absorb any remainder
    const baseColWidthCols = Math.max(1, Math.floor(usableCols / colsCount));

    if (state.reelsEnabled) {
      // Per-reel drawing without wrapping across columns
      for (let c = 0; c < colsCount; c++) {
        const isLast = (c === colsCount - 1);
        const widthCols = isLast ? Math.max(1, usableCols - baseColWidthCols * (colsCount - 1)) : baseColWidthCols;
        const colStartX = (padVal + c * (baseColWidthCols + gutterCols)) * state.cellW;

        const reel = state.reels[c] || { lines: [], resolvedStart: 0, offset: 0, dir: 'up', align: 'left' };
        let srcLines = [];
        if (state.reelsUseSample) {
          srcLines = state.sample ? state.sample.split('\n') : [];
        } else {
          srcLines = (reel.lines && reel.lines.length > 0) ? reel.lines : (state.sample ? state.sample.split('\n') : []);
        }
        if (state.truncateLines > 0) srcLines = srcLines.slice(0, state.truncateLines);
        const n = srcLines.length;
        if (n === 0) continue;
        // Avoid mixing nullish coalescing with || without parentheses
        const baseStart = ((reel.resolvedStart ?? Number(reel.startLine)) || 0);
        // Offset accumulates direction; apply directly without an extra sign
        const startBase = (((baseStart + (reel.offset || 0)) % n) + n) % n;

        for (let r = 0; r < contentRows; r++) {
          const li = (startBase + r) % n;
          const raw = String(srcLines[li] ?? '');
          const maxChars = widthCols;
          const visible = raw.length > maxChars ? raw.slice(0, maxChars) : raw;
          let padCells = 0;
          if (reel.align === 'right') {
            padCells = Math.max(0, widthCols - visible.length);
          } else if (reel.align === 'center') {
            padCells = Math.max(0, Math.floor((widthCols - visible.length) / 2));
            if (widthCols % 2 === 1) padCells += 1; // pseudo-center
          }
          const x = colStartX + padCells * state.cellW;
          const y = startY + r * lineH;
          if (state.rtl) {
            const rightX = colStartX + widthCols * state.cellW;
            lctx.fillText(visible, Math.round(rightX), Math.round(y));
          } else {
            for (let k = 0; k < visible.length; k++) {
              lctx.fillText(visible[k], Math.round(x + k * state.cellW), Math.round(y));
            }
          }
        }
      }
    } else if (state.sample) {
      if (useRtl) {
        // RTL Block mode: draw per line right-aligned, fixed-width clipping by cells
        let idxChar = 0;
        const src = sampleForPage;
        const len = src.length;
        for (let c = 0; c < colsCount; c++) {
          const isLast = (c === colsCount - 1);
          const widthCols = isLast ? Math.max(1, usableCols - baseColWidthCols * (colsCount - 1)) : baseColWidthCols;
          const rightX = (padVal + c * (baseColWidthCols + gutterCols) + widthCols) * state.cellW;
          for (let r = 0; r < contentRows; r++) {
            if (idxChar >= len) break;
            let s = '';
            let taken = 0;
            // Grapheme-aware clipping if supported
            const seg = (typeof Intl !== 'undefined' && Intl.Segmenter) ? new Intl.Segmenter('ar', { granularity: 'grapheme' }).segment(src.slice(idxChar)) : null;
            if (seg) {
              for (const { segment } of seg) {
                if (segment === '\n') break;
                if ((taken + 1) > widthCols) break;
                s += segment; taken++;
              }
              // Advance idxChar by consumed length
              idxChar += s.length + (src[idxChar + s.length] === '\n' ? 1 : 0);
            } else {
              while (idxChar < len && taken < widthCols) {
                const ch = src[idxChar++];
                if (ch === '\n') break;
                s += ch; taken++;
              }
            }
            const y = startY + r * lineH;
            lctx.fillText(s, Math.round(rightX), Math.round(y));
          }
          if (idxChar >= len) break;
        }
      } else {
        // Standard LTR token flow with wrapping
        const tokens = sampleForPage.match(/\s+|\S+/g) || [];
        let idxFlow = 0;
        for (let c = 0; c < colsCount; c++) {
          const isLast = (c === colsCount - 1);
          const widthCols = isLast ? Math.max(1, usableCols - baseColWidthCols * (colsCount - 1)) : baseColWidthCols;
          const startX = (padVal + c * (baseColWidthCols + gutterCols)) * state.cellW;
          idxFlow = drawTokens(lctx, tokens, idxFlow, startX, startY, widthCols * state.cellW, lineH, contentRows);
          if (idxFlow >= tokens.length) break;
        }
      }
    }

    // If requested, hollow the background by erasing where text pixels exist
    if (state.hollowBG) {
      ctx.save();
      ctx.globalCompositeOperation = 'destination-out';
      ctx.drawImage(layer, 0, 0);
      ctx.restore();
    } else {
      if (state.aliasMode.includes('quant')) {
        applyChromaQuantize(lctx, w, h);
        if (state.alphaFG) {
          // In quant mode we already normalize text pixels; apply alpha on the layer only
          applyAlphaForForeground(lctx, w, h);
        }
      } else if (state.alphaFG) {
        // Non-quant mode: apply alpha on the text layer only to avoid wiping background
        applyAlphaForForeground(lctx, w, h);
      }
      ctx.drawImage(layer, 0, 0);
    }
  }
}

function drawTokens(ctx, tokens, sIdx, x, y, maxWidth, lineHeight, maxLines) {
  let cx = x;
  const xEnd = x + maxWidth;
  let linesUsed = 1;

  for (let i = sIdx; i < tokens.length; i++) {
    const tok = tokens[i];
    const isSpaces = /^\s+$/.test(tok);
    const tokWidth = state.cellW * tok.length;

    // If current token overflows the line
    if (cx > x && cx + tokWidth > xEnd) {
      // In force-wrap mode, break long tokens across lines at character boundaries
      if (!isSpaces && state.wrapMode === 'force') {
        let k = 0; // index within token
        while (k < tok.length) {
          // Start a new line if needed
          if (cx >= xEnd && cx > x) {
            y += lineHeight;
            cx = x;
            linesUsed += 1;
            if (linesUsed > maxLines) return i; // resume from this token next frame/column
          }
          const remainingPx = xEnd - cx;
          const maxChars = Math.max(0, Math.floor(remainingPx / state.cellW));
          if (maxChars <= 0 && cx > x) {
            // no room on this line, force newline
            y += lineHeight;
            cx = x;
            linesUsed += 1;
            if (linesUsed > maxLines) return i;
            continue;
          }
          const sliceLen = Math.max(1, maxChars || (cx === x ? 1 : 0));
          const end = Math.min(tok.length, k + sliceLen);
          for (let kk = k; kk < end; kk++) {
            ctx.fillText(tok[kk], Math.round(cx + (kk - k) * state.cellW), Math.round(y));
          }
          cx += (end - k) * state.cellW;
          k = end;
          if (k < tok.length) {
            // Wrap for remaining characters
            y += lineHeight;
            cx = x;
            linesUsed += 1;
            if (linesUsed > maxLines) return i;
          }
        }
        sIdx = i + 1;
        continue; // move to next token
      } else {
        // word-wrap behavior: move entire token to next line
        y += lineHeight;
        cx = x;
        linesUsed += 1;
        if (linesUsed > maxLines) return i;
      }
    }

    if (cx === x && isSpaces) continue;

    if (isSpaces) {
      // Future: space drawing logic can go here
    } else {
      for (let k = 0; k < tok.length; k++) {
        ctx.fillText(tok[k], Math.round(cx + k * state.cellW), Math.round(y));
      }
    }
    cx += tokWidth;
    sIdx = i + 1;
  }
  return sIdx;
}

function applyChromaQuantize(ctx, w, h) {
  try {
    const img = ctx.getImageData(0, 0, w, h);
    const d = img.data;
    const fg = hexToRgb(state.fgColor);
    const bg = hexToRgb(state.bgColor);

    for (let i = 0; i < d.length; i += 4) {
      const a = d[i + 3];
      if (a < 8) {
        d[i + 3] = 0;
        continue;
      }

      // Simple threshold: if it's not transparent, it's foreground
      d[i] = fg.r;
      d[i+1] = fg.g;
      d[i+2] = fg.b;
      d[i+3] = 255;

      if (state.alphaFG) d[i+3] = 0;
    }
    ctx.putImageData(img, 0, 0);
  } catch (e) {
    console.warn('Quantization failed', e);
  }
}

// Make any non-transparent pixel in the provided context fully transparent.
// Call this on the text layer context to avoid affecting background.
function applyAlphaForForeground(ctx, w, h) {
  try {
    const img = ctx.getImageData(0, 0, w, h);
    const d = img.data;
    for (let i = 0; i < d.length; i += 4) {
      if (d[i + 3] > 0) d[i + 3] = 0;
    }
    ctx.putImageData(img, 0, 0);
  } catch (e) {
    console.warn('Alpha FG adjust failed', e);
  }
}
