import { state, saveSettings } from './state.js';
import { els } from './dom.js';
import { scheduleRender } from './rendering.js';

let allFontOptions = [];

export function populateFonts() {
  const fallback = [
    { id: 'monospace', label: 'Monospace', brand: 'System', css: 'monospace', cw: 8, ch: 16 }
  ];

  const manifestDiskPath = state.rtl ? 'web/fonts/rtl/fonts.json' : 'web/fonts/fonts.json';
  state.fontsManifestPath = manifestDiskPath;
  const fontsUrl = new URL(state.rtl ? './fonts/rtl/fonts.json' : './fonts/fonts.json', window.location.href).toString();

  fetch(fontsUrl, { cache: 'no-store' })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    })
    .then(list => {
      const arr = Array.isArray(list) ? list : [];
      const base = arr.map(it => {
        const rawLabel = it.label || `${it.series || ''} ${it.brand || ''} ${it.name || ''}`.trim();
        return {
          id: it.id || it.filename,
          label: rawLabel.replace(/^(PxPlus|Px437)\s*/i, '').trim(),
          brand: it.brand || 'Other',
          css: it.family || it.series || 'monospace',
          path: it.path,
          cw: Number(it.width) || 0,
          ch: Number(it.height) || 0,
        };
      });
      const deduped = dedupeFonts(base);
      // Remove generic 'monospace' fallback from the list when we have real fonts
      allFontOptions = deduped.length > 0 ? deduped : fallback;
      reportFontDuplicates(allFontOptions);
      fillFontSelect();
    })
    .catch(err => {
      console.warn('Failed to load fonts.json:', err);
      state.fontsManifestPath = manifestDiskPath;
      fillFontSelect(fallback);
    });
}

function dedupeFonts(list) {
  const seenFile = new Set();
  const seenLabel = new Set();
  const out = [];
  for (const f of list) {
    const file = (f.path || '').toLowerCase();
    const label = (f.label || '').toLowerCase();
    const keyFile = file;
    const keyLabel = `${f.cw}x${f.ch}:${label}`; // allow same label if size differs
    if (seenFile.has(keyFile) || seenLabel.has(keyLabel)) continue;
    seenFile.add(keyFile);
    seenLabel.add(keyLabel);
    out.push(f);
  }
  return out;
}

function reportFontDuplicates(list) {
  try {
    const byLabel = new Map();
    const byFile = new Map();
    for (const f of list) {
      const label = (f.label || '').toLowerCase();
      const file = (f.path || '').split('/').pop()?.toLowerCase() || '';
      if (label) byLabel.set(label, (byLabel.get(label) || 0) + 1);
      if (file) byFile.set(file, (byFile.get(file) || 0) + 1);
    }
    const dupLabels = [...byLabel.entries()].filter(([,c]) => c>1).map(([k,c])=>`${k} ×${c}`);
    const dupFiles = [...byFile.entries()].filter(([,c]) => c>1).map(([k,c])=>`${k} ×${c}`);
    if (dupLabels.length || dupFiles.length) {
      console.warn('Duplicate fonts detected:');
      if (dupLabels.length) console.warn('By label:', dupLabels.join(', '));
      if (dupFiles.length) console.warn('By filename:', dupFiles.join(', '));
      // Show brief summary near the font selector, tooltip holds the details
      const el = document.getElementById('font-dup');
      if (el) {
        const txt = `${dupLabels.length} label dup · ${dupFiles.length} file dup`;
        el.textContent = txt;
        el.title = `Labels: ${dupLabels.join('; ')}\nFiles: ${dupFiles.join('; ')}`;
      }
    }
  } catch {}
}

export function fillFontSelect() {
  const currentValue = state.fontId;
  els.font.innerHTML = '';

  if (els.fontSortSize.checked) {
    const groupedBySize = allFontOptions.reduce((acc, font) => {
      const sizeKey = (font.cw && font.ch) ? `${font.cw}x${font.ch}` : 'Unsized';
      if (!acc[sizeKey]) acc[sizeKey] = [];
      acc[sizeKey].push(font);
      return acc;
    }, {});

    const sortedSizes = Object.keys(groupedBySize).sort((a, b) => {
      if (a === 'Unsized') return 1;
      if (b === 'Unsized') return -1;
      const [aw, ah] = a.split('x').map(Number);
      const [bw, bh] = b.split('x').map(Number);
      if (ah !== bh) return ah - bh;
      return aw - bw;
    });

    for (const size of sortedSizes) {
      const optgroup = document.createElement('optgroup');
      optgroup.label = size;
      const fontsInGroup = groupedBySize[size].sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: 'base' }));
      for (const opt of fontsInGroup) {
        const o = document.createElement('option');
        o.value = opt.id;
        o.textContent = opt.label;
        Object.assign(o.dataset, { css: opt.css, cw: opt.cw, ch: opt.ch });
        if (opt.path) o.dataset.path = opt.path;
        optgroup.appendChild(o);
      }
      els.font.appendChild(optgroup);
    }
  } else {
    const groupedByBrand = allFontOptions.reduce((acc, font) => {
      const brand = font.brand || 'Other';
      if (!acc[brand]) acc[brand] = [];
      acc[brand].push(font);
      return acc;
    }, {});

    const sortedBrands = Object.keys(groupedByBrand).sort((a, b) => {
      if (a === 'System') return -1;
      if (b === 'System') return 1;
      if (a === 'Other') return 1;
      if (b === 'Other') return -1;
      return a.localeCompare(b);
    });

    for (const brand of sortedBrands) {
      const optgroup = document.createElement('optgroup');
      optgroup.label = brand;
      const fontsInBrand = groupedByBrand[brand].sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: 'base' }));
      for (const opt of fontsInBrand) {
        const o = document.createElement('option');
        o.value = opt.id;
        o.textContent = opt.label;
        Object.assign(o.dataset, { css: opt.css, cw: opt.cw, ch: opt.ch });
        if (opt.path) o.dataset.path = opt.path;
        optgroup.appendChild(o);
      }
      els.font.appendChild(optgroup);
    }
  }

  const currentOptionExists = currentValue && [...els.font.options].some(o => o.value === currentValue);
  if (currentValue && currentOptionExists) {
    els.font.value = currentValue;
  } else {
    const cgaOption = [...els.font.options].find(o =>
      /IBM/i.test(o.parentElement.label) && /CGA/i.test(o.textContent) &&
      o.dataset.cw === '8' && o.dataset.ch === '8'
    );

    if (cgaOption) {
      els.font.value = cgaOption.value;
    } else if (els.font.options.length > 0) {
      els.font.value = els.font.options[0].value;
    }
  }

  applySelectedFont();
}

export function applySelectedFont() {
  const sel = els.font.options[els.font.selectedIndex];
  if (!sel) return;

  const cssFamily = sel.dataset.css || 'monospace';
  const path = sel.dataset.path;
  const cw = Number(sel.dataset.cw || 0);
  const ch = Number(sel.dataset.ch || 0);
  const label = sel.textContent || cssFamily;

  state.fontId = sel.value;
  state.fontBaseW = cw;
  state.fontBaseH = ch;

  state.fontPath = path || '';

  if (path) {
    const familyName = `Octa-${label}`.replace(/[^a-zA-Z0-9_-]/g, '_');
    loadFontFace(familyName, path).then(() => {
      state.fontFamily = `'${familyName}', ${cssFamily}`;
      saveSettings();
      scheduleRender();
    });
  } else {
    state.fontFamily = cssFamily;
    saveSettings();
    scheduleRender();
  }
}

async function loadFontFace(label, url) {
  if (state.loadedFonts.has(label) || state.fontLoading) return;

  try {
    state.fontLoading = true;
    const ff = new FontFace(label, `url(${url})`);
    await ff.load();
    document.fonts.add(ff);
    state.loadedFonts.set(label, ff);
    await new Promise(resolve => requestAnimationFrame(resolve));
  } catch (e) {
    console.warn('Font load failed:', e);
  } finally {
    state.fontLoading = false;
  }
}
