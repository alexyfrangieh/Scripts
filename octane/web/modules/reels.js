import { state } from './state.js';

function resolveRandomStarts() {
  state.reels?.forEach(r => {
    if (r.resolvedStart == null) {
      const n = r.lines?.length || 0;
      r.resolvedStart = (r.startLine === 'random' && n > 0)
        ? Math.floor(Math.random() * n)
        : Math.max(0, Number(r.startLine) || 0);
      r.offset = 0;
    }
  });
}

export function stepReelsForExportFrame() {
  if (!state.reelsEnabled) return;
  resolveRandomStarts();
  const colCount = Math.max(1, Math.floor(state.columns || 1));
  const sampleLines = state.reelsUseSample && state.sample ? state.sample.split('\n') : null;
  for (let i = 0; i < colCount; i++) {
    const r = state.reels?.[i];
    if (!r) continue;
    const n = sampleLines ? sampleLines.length : (r.lines?.length || 0);
    if (n <= 0) continue;
    // Speed semantics aligned with preview
    const s = Math.floor(r.speed || 1);
    let step = 0;
    if (s > 0) step = s; else if (s < 0) { r._dwell = (r._dwell || 0) + 1; if (r._dwell >= Math.min(5, Math.abs(s))) { step = 1; r._dwell = 0; } }
    if (step <= 0) continue;
    const delta = (r.dir === 'down' ? 1 : -1) * step;
    r.offset = ((r.offset || 0) + delta) % n;
    if (r.offset < 0) r.offset += n;
  }
}
