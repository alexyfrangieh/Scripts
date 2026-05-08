import { state, updateStateAndRender } from './state.js';
import { els } from './dom.js';
import { RESOLUTIONS, STORAGE_KEY } from './config.js';
import { setCanvasSize, computeFitZoom, setZoom, computeVisibleMetrics } from './view.js';
import { applySelectedFont, fillFontSelect } from './fonts.js';
import { populateFonts } from './fonts.js';
import { addCurrentFont, createNewList, renameList, deleteList, selectList } from './collections.js';
import { genStory } from './utils.js';
import { initFileListeners } from './files.js';
import { initExportListeners } from './export.js';
import { exportModeChanged } from './export.js';
import { scheduleRender } from './rendering.js';

export function initEventListeners() {
  initCanvasControlListeners();
  initTextControlListeners();
  initCollectionListeners();
  initFileListeners();
  initLayoutControlListeners();
  initTabControlListeners();
  initExportListeners();
  initPreviewAlphaListeners();
  initPageControls();
  initReelsControls();
  initProjectNameSync();
  initUtilListeners();
}

function initUtilListeners() {
  const hardReload = document.getElementById('hardReload');
  if (hardReload) {
    hardReload.addEventListener('click', async () => {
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
        } catch {} // Ignore errors during DB cleanup

        // 4) Clear local/session storage
        try { localStorage?.clear?.(); } catch {} // Ignore errors during storage cleanup
        try { sessionStorage?.clear?.(); } catch {} // Ignore errors during storage cleanup
      } catch {} // Ignore errors during service worker unregistration

      // 5) Cache-busting reload
      const base = window.location.pathname.replace(/\/$/, '/index.html');
      const u = new URL(base, window.location.origin);
      u.searchParams.set('v', String(Date.now()));
      window.location.replace(u.toString());
    });
  }

  // Optional: trigger purge via URL param ?nuke
  try {
    const sp = new URLSearchParams(window.location.search);
    if (sp.has('nuke') && hardReload) setTimeout(()=>hardReload.click(), 0);
  } catch {} // Ignore errors parsing URL params
}

function initProjectNameSync() {
  const bc = ('BroadcastChannel' in window) ? new BroadcastChannel('octane-sync') : null;

  if (bc) {
    bc.onmessage = (ev) => {
      const m = ev.data || {};
      if (m.type === 'setProjectName' && typeof m.name === 'string') {
        if (els.projectName && els.projectName.value !== m.name) {
          updateStateAndRender({ projectName: m.name });
        }
      }
    };
  }

  if (els.projectName) {
    els.projectName.addEventListener('input', () => {
      const newName = (els.projectName.value || '').trim();
      if (bc) {
        try {
          bc.postMessage({ type: 'setProjectName', name: newName });
        } catch (e) {
          console.error('BroadcastChannel postMessage failed', e);
        }
      }
    });
  }
}

function initCanvasControlListeners() {
  els.preset.addEventListener('change', () => {
    const v = els.preset.value;
    const isCustom = v === 'custom';
    els.customBox.classList.toggle('hidden', !isCustom);
    if (!isCustom && RESOLUTIONS[v]) {
      const r = RESOLUTIONS[v];
      const w = state.vertical ? r.h : r.w;
      const h = state.vertical ? r.w : r.h;
      setCanvasSize(w, h);
      els.preset.value = v;
    }
  });

  els.applyCustom.addEventListener('click', () => {
    const w = Math.max(16, Math.floor(+els.customW.value || 1920));
    const h = Math.max(16, Math.floor(+els.customH.value || 1080));
    setCanvasSize(state.vertical ? h : w, state.vertical ? w : h);
    els.preset.value = 'custom';
    els.customBox.classList.remove('hidden');
  });

  els.zoom.addEventListener('input', () => {
    const pct = Math.max(10, Math.min(1000, +els.zoom.value || 100));
    setZoom(pct / 100);
  });

  // System-wide preview FPS
  els.previewFps?.addEventListener('input', () => {
    const fps = Math.max(1, Math.min(120, Math.floor(+els.previewFps.value || state.fps)));
    els.previewFps.value = String(fps);
    state.fps = fps;
  });

  els.fit.addEventListener('change', () => {
    state.fit = !!els.fit.checked;
    if (state.fit) computeFitZoom();
    else {
      els.zoom.value = '100';
      setZoom(1);
    }
  });

  window.addEventListener('resize', () => {
    if (state.fit) computeFitZoom();
  });

  try {
    const ro = new ResizeObserver(() => { if (state.fit) computeFitZoom(); });
    ro.observe(els.canvasWrap);
  } catch (e) { console.warn('ResizeObserver not available'); }

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') scheduleRender();
  });
}

function initTextControlListeners() {
  els.applyText.addEventListener('click', () => {
    const sample = els.textInput.value;
    if (state.autoRtl) {
      const hasArabic = /[؀-ۿݐ-ݿࢠ-ࣿ]/.test(sample || '');
      if (hasArabic !== state.rtl) {
        state.rtl = hasArabic;
        populateFonts();
        if (els.textInput) {
          els.textInput.dir = state.rtl ? 'rtl' : 'ltr';
          els.textInput.style.textAlign = state.rtl ? 'right' : 'left';
        }
      }
    }
    updateStateAndRender({ sample });
  });

  els.font.addEventListener('change', applySelectedFont);
  els.fontSortSize.addEventListener('change', fillFontSelect);
  els.arToggle?.addEventListener('change', () => {
    state.rtl = !!els.arToggle.checked;
    // Switch fonts catalog to RTL or default
    populateFonts();
    // Adjust text input direction for convenience
    if (els.textInput) {
      els.textInput.dir = state.rtl ? 'rtl' : 'ltr';
      els.textInput.style.textAlign = state.rtl ? 'right' : 'left';
    }
    updateStateAndRender({});
  });

  // Add circular keyboard navigation to the font dropdown
  els.font.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') {
      return;
    }
    e.preventDefault(); // Prevent default browser behavior

    const options = els.font.options;
    const currentIndex = els.font.selectedIndex;
    let nextIndex = currentIndex;

    if (e.key === 'ArrowDown') {
      nextIndex = (currentIndex + 1) % options.length;
    } else if (e.key === 'ArrowUp') {
      nextIndex = (currentIndex - 1 + options.length) % options.length;
    }

    els.font.selectedIndex = nextIndex;
    els.font.dispatchEvent(new Event('change')); // Trigger font update
  });

  els.scale.addEventListener('input', () => {
    const v = Math.max(1, Math.min(40, Math.floor(+els.scale.value || state.scale)));
    els.scale.value = String(v);
    updateStateAndRender({ scale: v });
  });

  els.wrapMode?.addEventListener('change', () => {
    const mode = (els.wrapMode.value === 'word') ? 'word' : 'force';
    updateStateAndRender({ wrapMode: mode });
  });

  els.insertSample?.addEventListener('click', () => {
    const vm = computeVisibleMetrics();
    const words = Math.max(120, Math.floor(vm.visibleChars * 1.5));
    const sample = genStory(words);
    if (els.textInput) els.textInput.value = sample;
    updateStateAndRender({ sample });
  });
}

function initCollectionListeners() {
  els.addFontToList.addEventListener('click', addCurrentFont);
  els.newCollectionBtn.addEventListener('click', createNewList);
  els.renameCollectionBtn.addEventListener('click', renameList);
  els.deleteCollectionBtn.addEventListener('click', deleteList);
  els.collectionSelector.addEventListener('change', selectList);
}

const setChromaSelects = (value) => {
  if (els.aliasing && els.aliasing.value !== value) {
    els.aliasing.value = value;
  }
  if (els.slotsChroma && els.slotsChroma.value !== value) {
    els.slotsChroma.value = value;
  }
};

let alphaCheckboxSync = false;

function setAlphaCheckboxes(fgOn, bgOn) {
  alphaCheckboxSync = true;
  if (els.previewFgAlpha) els.previewFgAlpha.checked = fgOn;
  if (els.previewBgAlpha) els.previewBgAlpha.checked = bgOn;
  if (els.slotsFgAlpha) els.slotsFgAlpha.checked = fgOn;
  if (els.slotsBgAlpha) els.slotsBgAlpha.checked = bgOn;
  alphaCheckboxSync = false;
}

function applyAlphaMode(mode) {
  if (mode === 'fg') {
    updateStateAndRender({ alphaBG: true, hollowBG: false, alphaFG: false });
  } else if (mode === 'bg') {
    updateStateAndRender({ hollowBG: true, alphaBG: false, alphaFG: false });
  } else {
    updateStateAndRender({ alphaBG: false, hollowBG: false, alphaFG: false });
  }
  updateAlphaStatus();
}

function initLayoutControlListeners() {
  els.fg?.addEventListener('input', () => updateStateAndRender({ fgColor: els.fg.value }));
  els.bg?.addEventListener('input', () => updateStateAndRender({ bgColor: els.bg.value }));
  els.grid?.addEventListener('change', () => updateStateAndRender({ showGrid: !!els.grid.checked }));
  els.padAll?.addEventListener('change', () => updateStateAndRender({ padAllOn: !!els.padAll.checked }));
  els.columns?.addEventListener('input', () => updateStateAndRender({ columns: Math.max(1, Math.floor(+els.columns.value || 1)) }));
  els.gutter?.addEventListener('input', () => updateStateAndRender({ gutterCols: Math.max(0, Math.floor(+els.gutter.value || 0)) }));
  els.vspace?.addEventListener('input', () => updateStateAndRender({ vspacePx: Math.max(0, Math.floor(+els.vspace.value || 0)) }));
  els.aliasing?.addEventListener('change', () => {
    const value = els.aliasing.value;
    setChromaSelects(value);
    updateStateAndRender({ aliasMode: value });
  });
  els.slotsChroma?.addEventListener('change', () => {
    const value = els.slotsChroma.value;
    setChromaSelects(value);
    updateStateAndRender({ aliasMode: value });
  });
  els.truncateLines?.addEventListener('input', () => updateStateAndRender({ truncateLines: Math.max(0, Math.floor(+els.truncateLines.value || 0)) }));

  setChromaSelects(state.aliasMode || 'pixel');
}

function initPreviewAlphaListeners() {
  // Simulate alpha modes in preview; mutually exclusive
  els.previewFgAlpha?.addEventListener('change', () => {
    if (alphaCheckboxSync) return;
    applyAlphaMode(els.previewFgAlpha.checked ? 'fg' : 'none');
  });

  els.previewBgAlpha?.addEventListener('change', () => {
    if (alphaCheckboxSync) return;
    applyAlphaMode(els.previewBgAlpha.checked ? 'bg' : 'none');
  });

  els.slotsFgAlpha?.addEventListener('change', () => {
    if (alphaCheckboxSync) return;
    applyAlphaMode(els.slotsFgAlpha.checked ? 'fg' : 'none');
  });

  els.slotsBgAlpha?.addEventListener('change', () => {
    if (alphaCheckboxSync) return;
    applyAlphaMode(els.slotsBgAlpha.checked ? 'bg' : 'none');
  });
  // Initial state
  setAlphaCheckboxes(state.alphaBG, state.hollowBG);
  toggleCheckerboard();
  updateAlphaStatus();
}

function toggleCheckerboard() {
  const on = !!(state.alphaBG || state.hollowBG);
  els.canvasWrap.classList.toggle('checkerboard', on);
}

function updateAlphaStatus() {
  if (!els.alphaStatus) return;
  setAlphaCheckboxes(state.alphaBG, state.hollowBG);
  toggleCheckerboard();
  if (state.alphaBG) {
    els.alphaStatus.textContent = '⚠ FG α (text-only)';
    els.alphaStatus.classList.remove('hidden');
    els.alphaStatus.title = 'Foreground alpha is active: background is transparent; BG color changes won\'t show.';
  } else if (state.hollowBG) {
    els.alphaStatus.textContent = '⚠ BG α (hollow)';
    els.alphaStatus.classList.remove('hidden');
    els.alphaStatus.title = 'Background hollow mode: text punches holes; FG color may be less visible.';
  } else {
    els.alphaStatus.classList.add('hidden');
  }
}

function initPageControls() {
  const setEnabled = (on) => {
    const toDisable = [els.pageInput, els.pagePrev, els.pageNext, els.pagePrev10, els.pageNext10];
    toDisable.forEach(el => { if (el) el.disabled = !on; });
  };
  // Enable in Block mode only
  setEnabled(!state.reelsEnabled);
  const clampPage = (p) => {
    // Compute slides from current metrics and text
    const vmColsRows = computeVisibleMetrics();
    const totalChars = (state.sample || '').length;
    const slides = Math.max(1, Math.ceil(totalChars / Math.max(1, vmColsRows.visibleChars || (vmColsRows.colWidthCols * vmColsRows.rows * vmColsRows.colCount))));
    return Math.max(1, Math.min(slides, p));
  };

  els.pageInput?.addEventListener('change', () => {
    const p = clampPage(Math.floor(+els.pageInput.value || 1));
    updateStateAndRender({ page: p });
  });

  els.pagePrev?.addEventListener('click', () => {
    updateStateAndRender({ page: clampPage(state.page - 1) });
  });
  els.pageNext?.addEventListener('click', () => {
    updateStateAndRender({ page: clampPage(state.page + 1) });
  });
  els.pagePrev10?.addEventListener('click', () => {
    updateStateAndRender({ page: clampPage(state.page - 10) });
  });
  els.pageNext10?.addEventListener('click', () => {
    updateStateAndRender({ page: clampPage(state.page + 10) });
  });
}

// --- Reels (slot machine) controls ---
let reelsRaf = 0;
let lastReelTick = 0;

function ensureReelsSize() {
  const colCount = Math.max(1, Math.floor(state.columns || 1));
  while (state.reels.length < colCount) {
    const id = state.reels.length;
    state.reels.push({ id, lines: [], fileName: '', startLine: 0, resolvedStart: null, offset: 0, speed: 1, dir: 'up', align: 'left' });
  }
  if (state.reels.length > colCount) state.reels.length = colCount;
}

// Removed old inline Reels config from Text tab (strict mode separation)

function resolveRandomStarts() {
  state.reels.forEach(r => {
    if (r.resolvedStart == null) {
      const n = r.lines?.length || 0;
      r.resolvedStart = (r.startLine === 'random' && n > 0) ? Math.floor(Math.random() * n) : Math.max(0, Number(r.startLine) || 0);
      r.offset = 0;
    }
  });
}

function stepReelsOnce() {
  if (!state.reelsEnabled) return;
  ensureReelsSize();
  const sampleLines = (state.reelsUseSample && state.sample) ? state.sample.split('\n') : null;
  state.reels.forEach(r => {
    const n = sampleLines ? sampleLines.length : (r.lines?.length || 0);
    if (n <= 0) return;
    // Flip mapping per request: Up moves toward earlier lines; Down toward later lines
    const delta = (r.dir === 'down' ? 1 : -1) * Math.max(0, r.speed || 0);
    if (!delta) return;
    r.offset = ((r.offset || 0) + delta) % n;
    if (r.offset < 0) r.offset += n;
  });
}

function reelsTick() {
  if (!state.reelsPlaying || !state.reelsEnabled) { reelsRaf = 0; return; }
  const now = performance.now();
  const frameMs = 1000 / Math.max(1, state.fps || 25);
  if (!lastReelTick) lastReelTick = now;
  let steps = Math.floor((now - lastReelTick) / frameMs);
  steps = Math.min(steps, 5); // prevent spiral-of-death on long pauses
  if (steps >= 1) {
    for (let i = 0; i < steps; i++) stepReelsOnce();
    lastReelTick += steps * frameMs;
    scheduleRender();
  }
  reelsRaf = requestAnimationFrame(reelsTick);
}

export function initReelsControls() {
  els.slotsPlay?.addEventListener('click', () => {
    if (!state.reelsEnabled) return;
    state.reelsPlaying = !state.reelsPlaying;
    if (state.reelsPlaying) {
      resolveRandomStarts();
      lastReelTick = 0;
      if (!reelsRaf) reelsRaf = requestAnimationFrame(reelsTick);
    }
  });

  const onCols = () => { if (state.reelsEnabled) renderColumnsTracks(); };
  els.columns?.addEventListener('input', onCols);

  renderColumnsTracks();

  // Slots parent settings
  // Apply button now only applies track count; gutter updates live
  els.slotsApply?.addEventListener('click', () => {
    const tracks = Math.max(1, Math.min(16, Math.floor(+els.slotsTracks.value || state.columns)));
    state.columns = tracks;
    ensureReelsSize();
    renderColumnsTracks();
    scheduleRender();
  });

  // Live gutter update while tweaking
  els.slotsGutter?.addEventListener('input', () => {
    const gutter = Math.max(0, Math.min(8, Math.floor(+els.slotsGutter.value || state.gutterCols)));
    state.gutterCols = gutter;
    scheduleRender();
  });

  // Use Text sample for all tracks
  els.slotsUseSample?.addEventListener('change', () => {
    const on = !!els.slotsUseSample.checked;
    state.reelsUseSample = on;
    if (on) {
      // If the Text sample is empty, seed it from the first non-empty track
      const first = (state.reels || []).find(r => Array.isArray(r.lines) && r.lines.length > 0);
      if ((!state.sample || state.sample.trim() === '') && first) {
        const sample = first.lines.join('\n');
        if (els.textInput) els.textInput.value = sample;
        updateStateAndRender({ sample });
        return; // updateStateAndRender triggers render
      }
    }
    renderColumnsTracks();
    scheduleRender();
  });
}

// Export helper used by export.js
// Export stepping for reels is handled in reels.js to avoid import cycles.

function renderColumnsTracks() {
  const wrap = els.columnsTracks;
  if (!wrap) return;
  ensureReelsSize();
  if (els.slotsTracks) els.slotsTracks.value = String(state.columns);
  wrap.innerHTML = '';
  // Compute per-track max character capacity (cells) using the same math as renderer
  const w = els.preview?.width || 0;
  const lineH = Math.max(1, Math.round(state.cellH + state.vspacePx));
  const cols = Math.floor(w / state.cellW);
  const padVal = state.padAllOn ? 1 : 0;
  const colCount = Math.max(1, Math.floor(state.columns || 1));
  const gutterCols = (colCount > 1) ? Math.max(0, Math.floor(state.gutterCols || 0)) : 0;
  const gutters = gutterCols * Math.max(0, colCount - 1);
  const contentCols = Math.max(0, cols - (padVal * 2) - gutters);
  const baseColWidthCols = Math.max(1, Math.floor(contentCols / colCount));
  const remainder = Math.max(0, contentCols - baseColWidthCols * colCount);
  const widthFor = (idx) => idx === colCount - 1 ? baseColWidthCols + remainder : baseColWidthCols;
  state.reels.forEach((reel, idx) => {
    const card = document.createElement('div');
    card.className = 'track';
    const title = document.createElement('h5');
    const baseName = state.reelsUseSample && state.reelsSampleName
      ? state.reelsSampleName
      : (reel.fileName || '').replace(/\.[^/.]+$/, '');
    title.textContent = baseName ? baseName : `Column ${idx+1}`;
    title.title = 'A reel mapped to this column. Configure its source and behavior.';
    card.appendChild(title);

    // Capacity badge
    const cap = document.createElement('div');
    cap.className = 'mini';
    const maxChars = widthFor(idx);
    cap.textContent = `max ${maxChars} chars`;
    cap.title = 'Maximum characters per line at current font size and layout.';
    card.appendChild(cap);

    const lineCountDisplay = document.createElement('div');
    lineCountDisplay.className = 'mini';
    lineCountDisplay.style.display = 'none';
    card.appendChild(lineCountDisplay);

    // File
    const row1 = document.createElement('div'); row1.className='row';
    const file = document.createElement('input'); file.type='file'; file.accept='.txt';
    file.title = 'Choose a .txt file for this column. The text loops seamlessly.';
    file.addEventListener('change', async () => {
      const f = file.files?.[0];
      if (!f) return;

      const o = document.getElementById('loader-overlay'); if (o) o.classList.remove('hidden');
      const m = document.getElementById('loader-message'); if (m) m.textContent = `Uploading ${f.name}...`;
      const p = document.getElementById('loader-progress'); if (p) p.removeAttribute('value'); // Indeterminate

      try {
        const formData = new FormData();
        formData.append('file', f);

        const response = await fetch('/api/upload-file', {
          method: 'POST',
          body: formData,
        });

        if (!response.ok) {
          throw new Error('File upload failed');
        }

        const result = await response.json();
        const text = result.content;
        const lineCount = result.lineCount;

        reel.fileName = f.name;
        lineCountDisplay.textContent = `${lineCount} lines`;
        lineCountDisplay.style.display = '';

        const lines = text.split(/\r?\n/);

        if (state.reelsUseSample && els.slotsUseSample?.checked) {
          if (els.textInput) els.textInput.value = text;
          const base = (f.name || '').replace(/\.[^/.]+$/, '');
          updateStateAndRender({ sample: text, reelsSampleName: base });
        } else {
          reel.lines = lines;
          reel.offset = 0;
          reel.resolvedStart = null;
        }

        const baseName2 = state.reelsUseSample && els.slotsUseSample?.checked
          ? ((f.name || '').replace(/\.[^/.]+$/, ''))
          : ((reel.fileName || '').replace(/\.[^/.]+$/, ''));
        title.textContent = baseName2 ? baseName2 : `Column ${idx+1}`;

        const testLines = lines.slice(0, 200);
        const over = testLines.some(line => (line?.length || 0) > maxChars);
        cap.style.color = over ? '#ff6b6b' : '';
        scheduleRender();
      } catch (err) {
        console.error('File handling failed:', err);
        title.textContent = 'Import Error';
        lineCountDisplay.textContent = 'Failed to load';
        lineCountDisplay.style.display = '';
      } finally {
        if (o) o.classList.add('hidden');
        if (p) p.setAttribute('value', '0'); // Reset progress bar
        file.value = '';
      }
    });
    row1.appendChild(file);
    card.appendChild(row1);

    // Start/speed row
    const row2 = document.createElement('div'); row2.className='row inline';
    const start = document.createElement('input'); start.type='text'; start.placeholder="0 or 'random'"; start.value=String(reel.startLine);
    start.title = "Starting line at top of reel. Integer or 'random' (picked once on play/export).";
    start.addEventListener('input', ()=>{ const v=start.value.trim().toLowerCase(); reel.startLine=(v==='random')?'random':Math.max(0, Math.floor(+v||0)); reel.resolvedStart=null; });
    row2.appendChild(start);

    const speed = document.createElement('select');
    [-5,-4,-3,-2,-1,1,2,3,4,5,6].forEach(s=>{ const o=document.createElement('option'); o.value=String(s); o.textContent = s<0? `Pause ${Math.abs(s)}` : `×${s}`; speed.appendChild(o); });
    speed.value=String(reel.speed??1);
    speed.title='Positive: lines per tick (×N). Negative: pause N ticks, then advance 1 line.';
    speed.addEventListener('change', ()=>{ const v=Math.floor(+speed.value||1); reel.speed=Math.max(-5, Math.min(6, v===0?1:v)); });
    row2.appendChild(speed);
    card.appendChild(row2);

    // Dir/align row
    const row3 = document.createElement('div'); row3.className='row inline';
    const dir = document.createElement('select'); [{v:'up',l:'Up'},{v:'down',l:'Down'}].forEach(d=>{const o=document.createElement('option'); o.value=d.v; o.textContent=d.l; dir.appendChild(o);});
    dir.value=reel.dir; dir.title='Scroll direction.'; dir.addEventListener('change',()=>{ reel.dir = dir.value==='down'?'down':'up'; });
    row3.appendChild(dir);
    const align=document.createElement('select'); ['left','center','right'].forEach(a=>{const o=document.createElement('option'); o.value=a; o.textContent=a; align.appendChild(o);});
    align.value=reel.align||'left'; align.title='Horizontal placement within column. Center is grid-based.';
    align.addEventListener('change',()=>{ reel.align=align.value; scheduleRender(); });
    row3.appendChild(align);
    card.appendChild(row3);

    wrap.appendChild(card);
  });
}

function initTabControlListeners() {
  els.bottomPanel?.addEventListener('click', (e) => {
    if (!e.target.matches('button[role="tab"]')) return;
    const tab = e.target;
    const panelId = tab.getAttribute('aria-controls');
    const panel = document.getElementById(panelId);

    els.bottomPanel.querySelectorAll('button[role="tab"]').forEach(t => t.setAttribute('aria-selected', 'false'));
    tab.setAttribute('aria-selected', 'true');

    els.bottomPanel.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
    if (panel) panel.classList.add('active');

    if (panelId === 'slots-panel') {
      state.reelsEnabled = true;
      // Disable paginator in Slot Machine mode
      const toDisable = [els.pageInput, els.pagePrev, els.pageNext, els.pagePrev10, els.pageNext10];
      toDisable.forEach(el => { if (el) el.disabled = true; });
      try { exportModeChanged(); } catch {} // Ignore errors during export mode change
    } else if (panelId === 'text-panel') {
      state.reelsEnabled = false;
      state.reelsPlaying = false;
      // Clear previously uploaded Reels files from UI/state and storage
      try {
        // Reset per-reel state
        if (Array.isArray(state.reels)) {
          state.reels.forEach(r => { if (r) { r.fileName=''; r.lines=[]; r.resolvedStart=null; } });
        }
        // Clear any file inputs in the reels area
        const reelInputs = document.querySelectorAll('#columns-tracks input[type="file"]');
        reelInputs.forEach(inp => { try { inp.value=''; } catch {} });
        // Clear stored reelsSampleName from localStorage
        try {
          const raw = localStorage.getItem(STORAGE_KEY);
          if (raw) {
            const data = JSON.parse(raw);
            if (data && data.reelsSampleName) { data.reelsSampleName=''; }
            localStorage.setItem(STORAGE_KEY, JSON.stringify(data||{}));
          }
        } catch {}
        state.reelsSampleName = '';
      } catch {}
      // Re-enable paginator in Block mode
      const toEnable = [els.pageInput, els.pagePrev, els.pageNext, els.pagePrev10, els.pageNext10];
      toEnable.forEach(el => { if (el) el.disabled = false; });
      try { exportModeChanged(); } catch {} // Ignore errors during export mode change
    }
    scheduleRender();
  });
}
