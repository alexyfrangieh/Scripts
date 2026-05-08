// TODO: refactor export.js into payload builders, job runner, fallback, and UI wiring modules.
import { state, updateStateAndRender } from './state.js';
import { els } from './dom.js';
import { computeVisibleMetrics } from './view.js';
import { scheduleRender } from './rendering.js';
import { suggestNextSubdir } from './export-utils.js';
import { runExportJob } from './exporter.js';

const APP_PREFIX = 'glyphs';
const DEFAULT_BASE_PATH = '/mnt/raid0/octane/exports/glyphs';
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

const ensureScopedSubdir = (value, project, mode) => {
  const clean = (value || '').trim().replace(/^\/+/, '').replace(/\/+$/, '');
  const parts = clean ? clean.split('/').filter(Boolean) : [];
  if (parts.length > 0) {
    const firstLower = parts[0].toLowerCase();
    const projectLower = project.toLowerCase();
    const prefixLower = `${APP_PREFIX}-`;
    if (firstLower === projectLower || firstLower.startsWith(prefixLower)) {
      parts.shift();
    }
  }
  const re = new RegExp(`^${mode}(\\d+)$`, 'i');
  let suffix = '001';
  if (parts.length > 0) {
    const match = parts[0].match(re);
    if (match) {
      const num = parseInt(match[1], 10);
      if (Number.isFinite(num) && num > 0) {
        suffix = String(num).padStart(3, '0');
      }
    }
  }
  return `${project}/${mode}${suffix}`;
};

let isExporting = false;
let cancelExport = false;
let lastExport = { subdir: null, path: null };

export function initExportListeners() {
  els.startExport?.addEventListener('click', startExport);
  els.cancelExport?.addEventListener('click', () => {
    if (isExporting) {
      cancelExport = true;
      updateStatus('Cancelling...');
      els.cancelExport.disabled = true;
    }
  });

  els.exportCalcFrames?.addEventListener('click', calculateScrollFrames);
  // Download zip of last export
  els.downloadZip?.addEventListener('click', async () => {
    const subdir = lastExport.subdir;
    const base = lastExport.path || els.exportPath?.value || '';
    if (!subdir || !base) { alert('No previous export to zip.'); return; }
    try {
      els.downloadZip.disabled = true;
      updateStatus('Preparing zip...');
      const body = JSON.stringify({ subdir, path: base });
      const resp = await fetch('/api/zip-dir', { method:'POST', headers:{ 'Content-Type':'application/json' }, body });
      if (!resp.ok) throw new Error('Zip failed');
      const blob = await resp.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      const leaf = subdir.replace(/\/+$/, '').split('/').pop();
      a.download = `${leaf}.zip`;
      document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); }, 1500);
      updateStatus('Zip ready.');
    } catch (e) {
      updateStatus('Zip failed');
      alert('Zip failed');
    } finally {
      els.downloadZip.disabled = false;
    }
  });
  const updateDuration = () => {
    const from = parseInt(els.exportFrameFrom.value, 10) || 1;
    const to = parseInt(els.exportFrameTo.value, 10) || 1;
    const totalFrames = Math.max(0, to - from + 1);
    const fps = parseInt(els.exportFps.value, 10) || 25;
    const duration = totalFrames / fps;

    if (els.exportTotalFrames) {
      els.exportTotalFrames.textContent = `(${totalFrames} frames)`;
    }
    if (els.exportDuration) {
      els.exportDuration.textContent = `~${duration.toFixed(1)}s`;
    }
  };

  els.exportFrameFrom?.addEventListener('input', updateDuration);
  els.exportFrameTo?.addEventListener('input', updateDuration);
  els.exportFps?.addEventListener('input', updateDuration);
  updateDuration();

  // Mode-specific controls visibility
  exportModeChanged();

  // Reels chroma control
  const reelsAliasing = document.getElementById('export-reels-aliasing');
  if (reelsAliasing) {
    reelsAliasing.value = state.aliasMode || 'pixel';
    reelsAliasing.addEventListener('change', () => {
      const v = reelsAliasing.value;
      // Accept only known modes
      const mode = (v === 'quant' || v === 'smooth' || v === 'smooth+quant') ? v : 'pixel';
      updateStateAndRender({ aliasMode: mode });
    });
  }
}

export function exportModeChanged() {
  const isSlots = state.reelsEnabled;
  const blk = document.getElementById('export-block-controls');
  const slt = document.getElementById('export-slots-hint');
  if (blk) blk.style.display = isSlots ? 'none' : '';
  if (slt) slt.style.display = isSlots ? '' : 'none';
}

function calculateScrollFrames() {
  const linesPerFrame = parseInt(els.exportLinesPerFrame.value, 10) || 1;
  if (linesPerFrame <= 0) return;

  const totalLines = (state.sample || '').split('\n').length;
  const visibleMetrics = computeVisibleMetrics();
  const visibleRows = visibleMetrics.rows;

  // For a perfect loop, we need to scroll until the first line is back at the top.
  // This means scrolling through the total number of lines.
  // We add 'visibleRows' if we want the text to scroll completely OUT before looping, 
  // but standard practice is usually a 'wrap-around' where frame 1 matches frame (N+1).
  const requiredFrames = Math.ceil(totalLines / linesPerFrame);

  els.exportFrameFrom.value = '1';
  els.exportFrameTo.value = String(requiredFrames);
  els.exportFrameTo.dispatchEvent(new Event('input')); // Trigger duration update
  
  updateStatus(`Loop calculated: ${requiredFrames} frames for ${totalLines} lines.`);
}

function updateStatus(message, progress) {
  if (els.exportStatus) els.exportStatus.textContent = `Status: ${message}`;
  if (els.exportProgress) {
    if (progress === undefined) {
      els.exportProgress.removeAttribute('value');
    } else {
      els.exportProgress.value = progress;
    }
  }
}

async function startExport() {
  if (isExporting) {
    alert('An export is already in progress.');
    return;
  }

  isExporting = true;
  cancelExport = false;
  els.startExport.disabled = true;
  els.cancelExport.disabled = false;
  updateStatus('Starting export...', 0);

  const cleanup = () => {
    isExporting = false;
    cancelExport = false;
    els.startExport.disabled = false;
    els.cancelExport.disabled = true;
    if (lastExport.subdir && els.downloadZip) els.downloadZip.disabled = false;
    scheduleRender(); // Redraw to unlock any visual indicators
  };

  const basePathInput = (els.exportPath?.value || DEFAULT_BASE_PATH).trim();
  const basePath = basePathInput === '' ? DEFAULT_BASE_PATH : basePathInput;
  if (els.exportPath) {
    els.exportPath.value = basePath;
  }

  const exportSettings = {
    prefix: els.exportPrefix.value || 'frame',
    scrollMode: (document.querySelector('input[name="scroll-mode"]:checked')?.value) || 'none',
    linesPerFrame: parseInt(els.exportLinesPerFrame.value, 10) || 1,
    frameFrom: parseInt(els.exportFrameFrom.value, 10) || 1,
    frameTo: parseInt(els.exportFrameTo.value, 10) || 100,
    path: basePath,
  };

  const visibleMetrics = computeVisibleMetrics();
  const totalFrames = Math.max(0, exportSettings.frameTo - exportSettings.frameFrom + 1);

  if (exportSettings.scrollMode !== 'none' && totalFrames < visibleMetrics.rows) {
    if (!confirm(`The export sequence (${totalFrames} frames) is shorter than the number of visible rows (${visibleMetrics.rows}). This may not produce a noticeable scroll effect. Continue anyway?`)) {
      updateStatus('Export cancelled by user.');
      cleanup();
      return;
    }
  }

  // Force Block mode export to be independent from Reels.
  // Use distinct directory prefixes for block vs reels exports so they no longer collide.
  const modeBase = state.reelsEnabled ? 'reel' : 'block';
  const rawProject = (els.projectName?.value || 'project').trim();
  const slug = slugifyProject(rawProject);
  const project = `${APP_PREFIX}-${slug}`;
  const root = basePath.replace(/\/+$/, '');

  const suggested = await suggestNextSubdir(project, modeBase, root);
  const confirmed = window.prompt('Confirm export directory (relative to Save Path):', suggested);
  if (!confirmed) { updateStatus('Export cancelled.'); cleanup(); return; }
  let subdir = ensureScopedSubdir(confirmed, project, modeBase);
  lastExport = { subdir, path: exportSettings.path };
  if (els.downloadZip) { els.downloadZip.disabled = true; }

  const workers = (() => {
    const raw = parseInt(els.exportWorkers?.value ?? '15', 10);
    const clamped = Number.isFinite(raw) ? Math.max(1, Math.min(16, raw)) : 15;
    if (els.exportWorkers) {
      els.exportWorkers.value = String(clamped);
    }
    return clamped;
  })();

  try {
    updateStatus('Sending job to server...');

    const out = { subdir, prefix: exportSettings.prefix || 'frame', pad: 6 };
    // Build a minimized, compartmentalized renderState for Block export.
    // Explicitly ignore Reels layout by forcing single column and no gutter.
    const renderState = {
      w: state.w,
      h: state.h,
      sample: state.sample,
      fgColor: state.fgColor,
      bgColor: state.bgColor,
      cellW: state.cellW,
      cellH: state.cellH,
      columns: 1,
      padAllOn: !!state.padAllOn,
      gutterCols: 0,
      vspacePx: state.vspacePx|0,
      wrapMode: state.wrapMode,
      fontId: state.fontId,
      fontPath: state.fontPath || '',
      fontManifest: state.fontsManifestPath || '',
      alphaBG: !!state.alphaBG,
      hollowBG: !!state.hollowBG,
      alphaFG: !!state.alphaFG,
    };

    const type = state.reelsEnabled ? 'glyphs-reel' : 'glyphs-block';
    const payload = {
      path: basePath,
      workers,
      out,
      exportSettings,
      renderState
    };

    if (state.reelsEnabled) {
      payload.reelsState = {
        Columns: state.columns,
        GutterCols: state.gutterCols,
        UseSample: state.reelsUseSample,
        SampleLines: (state.sample || '').split('\n'),
        Tracks: state.reels.map(r => ({
          Lines: r.lines || [],
          Start: r.startLine || 0,
          Offset: r.offset || 0,
          Speed: r.speed || 0,
          Dir: r.dir || 'down',
          Align: r.align || 'left'
        }))
      };
    }

    const qwin = document.getElementById('export-queue-window');
    const fmt = (s)=>{
      const m = Math.floor(s/60), ss = s%60; return `${m}:${String(ss).padStart(2,'0')}`;
    };
    let lastDone = 0; let lastT = Date.now(); let avgFps = 0;

    try {
      await runExportJob({
        type,
        payload,
        pollInterval: 400,
        shouldCancel: () => cancelExport,
        onQueued: (jobId, data) => {
          if (data?.subdir) {
            subdir = data.subdir;
            lastExport.subdir = subdir;
          }
          lastDone = 0;
          lastT = Date.now();
          avgFps = 0;
          const total = Math.max(0, exportSettings.frameTo - exportSettings.frameFrom + 1);
          updateStatus(`queued – 0/${total}`, 0);
          if (qwin) qwin.textContent = `queued • total ${total}`;
        },
        onStatus: (st) => {
          const pct = st.total ? Math.min(100, Math.floor((st.done / st.total) * 100)) : 0;
          const now = Date.now();
          const dt = Math.max(1, (now - lastT) / 1000);
          const df = Math.max(0, (st.done|0) - (lastDone|0));
          const inst = df / dt;
          avgFps = avgFps === 0 ? inst : (avgFps * 0.7 + inst * 0.3);
          lastDone = st.done|0; lastT = now;
          const remaining = Math.max(0, (st.total|0) - (st.done|0));
          const eta = avgFps > 0.1 ? Math.round(remaining / avgFps) : 0;
          if (st.state === 'queued') {
            const pos = (st.position|0) > 0 ? ` (#${st.position})` : '';
            updateStatus(`queued${pos} – 0/${st.total}`, 0);
            if (qwin) qwin.textContent = `queued${pos} • total ${st.total}`;
          } else {
            const extra = `~${(avgFps||0).toFixed(1)} fps • ETA ${fmt(eta)}`;
            updateStatus(`${st.state} – ${st.done}/${st.total} (${extra})`, pct);
            if (qwin) qwin.textContent = `job ${st.id||''} • ${st.state} • ${st.done}/${st.total} • ${extra}`;
          }
        },
        onTerminal: (st) => {
          if (st.state === 'done') {
            updateStatus(`Export complete. ${st.saved || st.total} frames saved to ${subdir}.`, 100);
          } else if (st.state === 'cancelled') {
            updateStatus('Export cancelled.');
          } else if (st.state === 'error') {
            const msg = st.error || 'unknown';
            console.error('Export job error:', msg);
            updateStatus(`Export error: ${msg}`);
            alert(`Export failed: ${msg}`);
          }
        }
      });
    } catch (err) {
      if (err.response && (err.response.status === 404 || err.response.status === 405)) {
        const legacy = await fetch('/api/batch-export', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ type: 'glyphs', ...payload })
        });
        if (legacy.ok) {
          const data = await legacy.json();
          updateStatus(`Export complete. ${data.saved || totalFrames} frames saved to ${subdir}.`, 100);
          return;
        }
        await fallbackGlyphsClientSide({ subdir, exportSettings, renderState: state });
        updateStatus(`Export complete. ${totalFrames} frames saved to ${subdir}.`, 100);
        return;
      }
      throw err;
    }

  } catch (error) {
    console.error('Export failed:', error);
    updateStatus(`Error: ${error.message}`);
    alert(`Export failed: ${error.message}`);
  } finally {
    cleanup();
  }
}

// Final fallback when async/legacy server exports are unavailable.
async function fallbackGlyphsClientSide(cfg) {
  const { subdir, exportSettings, renderState } = cfg;
  const from = Math.max(1, exportSettings.frameFrom|0);
  const to = Math.max(from, exportSettings.frameTo|0);
  const total = to - from + 1;
  const qwin = document.getElementById('export-queue-window');
  const pad = 6;
  const nameFor = (i)=> `${exportSettings.prefix||'frame'}_${String(i).padStart(pad,'0')}.png`;
  const started = Date.now();
  let done = 0;
  for (let i=from; i<=to; i++) {
    if (cancelExport) break;
    const scrollPos = (i - from) * (exportSettings.linesPerFrame || 1);
    const req = {
      width: renderState.w,
      height: renderState.h,
      text: renderState.sample,
      fgColorHex: renderState.fgColor,
      bgColorHex: renderState.bgColor,
      scrollPos,
      cellW: renderState.cellW,
      cellH: renderState.cellH,
      columns: renderState.columns,
      padAllOn: renderState.padAllOn,
      gutterCols: renderState.gutterCols,
      vSpacePx: renderState.vspacePx,
      wrapMode: renderState.wrapMode,
      fontId: renderState.fontId,
      fontPath: renderState.fontPath || '',
      fontManifest: renderState.fontManifest || '',
      alphaBG: !!renderState.alphaBG,
      hollowBG: !!renderState.hollowBG,
    };
    // Render server-side
    const r = await fetch('/api/render-glyph-frame', { method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify(req) });
    if (!r.ok) throw new Error('render-glyph-frame failed');
    const blob = await r.blob();
    // Convert to data URL
    const dataUrl = await new Promise((res, rej)=>{ const fr = new FileReader(); fr.onload = ()=>res(fr.result); fr.onerror = rej; fr.readAsDataURL(blob); });
    // Save via server
    const fname = nameFor(i);
    const savePayload = { filename: fname, subdir, dataType: 'png', data: String(dataUrl), path: exportSettings.path };
    const s = await fetch('/api/save-file', { method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify(savePayload) });
    if (!s.ok) throw new Error('save-file failed');
    done++;
    const pct = Math.min(100, Math.floor((done/total)*100));
    const dt = Math.max(1, (Date.now()-started)/1000);
    const fps = done/dt;
    const rem = total - done; const eta = fps>0.1 ? Math.round(rem/fps) : 0;
    const fmt = (s)=>{ const m=Math.floor(s/60), ss=s%60; return `${m}:${String(ss).padStart(2,'0')}`; };
    updateStatus(`fallback – ${done}/${total} (~${fps.toFixed(1)} fps, ETA ${fmt(eta)})`, pct);
    if (qwin) qwin.textContent = `fallback • ${done}/${total} • ~${fps.toFixed(1)} fps • ETA ${fmt(eta)}`;
  }
}
