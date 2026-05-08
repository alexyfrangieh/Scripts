import { RESOLUTIONS, STORAGE_KEY } from './config.js';
import { scheduleRender } from './rendering.js';

export const state = {
  w: RESOLUTIONS.hd.w,
  h: RESOLUTIONS.hd.h,
  zoom: 1,
  fit: false,
  fontFamily: 'monospace',
  scale: 2,
  cellW: 8,
  cellH: 16,
  fontBaseW: 8,
  fontId: 'monospace',
  fontBaseH: 16,
  fontsManifestPath: 'web/fonts/fonts.json',
  fontPath: '',
  sample: '',
  loadedFonts: new Map(), // name -> FontFace
  showSpaces: false,
  showGrid: false,
  renderPending: false,
  fontLoading: false,
  columns: 3,
  fgColor: '#00ff00',
  bgColor: '#0d47a1',
  vertical: false,
  alphaFG: false,
  alphaBG: false,
  padAllOn: true,
  gutterCols: 1,
  vspacePx: 0,
  // Wrapping mode: 'force' (character-level), 'word' (space-delimited)
  wrapMode: 'none',
  // For testing: truncate text sources to first N lines (0 = off)
  truncateLines: 0,
  // Reels (slot machine) mode
  reelsEnabled: false,
  reelsPlaying: false,
  reels: [], // populated to match columns; each: { id, lines, fileName, startLine, resolvedStart, offset, speed, dir, align }
  // When true, all tracks render using the Text tab sample (ignores per-track files)
  reelsUseSample: false,
  // Preview FPS for animations (system-wide)
  fps: 25,
  // Right-to-left (Arabic) mode
  rtl: false,
  // Auto-detect RTL for Block mode (does not affect Slot Machine layout)
  autoRtl: false,
  // Display name for global sample source (used in Slot Machine labels)
  reelsSampleName: '',
  fixedTxlOn: false,
  fixedCols: 240,
  page: 1,
  aliasMode: 'pixel', // 'pixel' | 'quant' | 'smooth' | 'smooth+quant'
  // Export-time rendering lock to avoid line shifting
  lockCellMetrics: false,
  lockCellW: 0,
  lockCellH: 0,
  // Transient rendering mode: punch text-shaped holes in background
  hollowBG: false,
  fontCollections: [
    { id: 'default', name: 'My Favorites', fonts: [] }
  ],
  activeCollectionId: 'default',
  // Project metadata
  projectName: '',
};

export function loadSettings(STORAGE_KEY) {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    // Validate loaded data structure
    if (typeof parsed !== 'object' || parsed === null) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function saveSettings() {
  try {
    const data = {
      w: state.w,
      h: state.h,
      zoom: state.zoom,
      fit: state.fit,
      fontId: state.fontId,
      fontFamily: state.fontFamily,
      fontsManifestPath: state.fontsManifestPath,
      fontPath: state.fontPath,
      scale: state.scale,
      showSpaces: state.showSpaces,
      showGrid: state.showGrid,
      columns: state.columns,
      fgColor: state.fgColor,
      bgColor: state.bgColor,
      alphaFG: state.alphaFG,
      alphaBG: state.alphaBG,
      hollowBG: state.hollowBG,
      padAllOn: state.padAllOn,
      gutterCols: state.gutterCols,
      vspacePx: state.vspacePx,
      wrapMode: state.wrapMode,
      truncateLines: state.truncateLines,
      fps: state.fps,
      reelsUseSample: state.reelsUseSample,
      reelsSampleName: state.reelsSampleName,
      rtl: state.rtl,
      fontCollections: state.fontCollections,
      activeCollectionId: state.activeCollectionId,
      projectName: state.projectName,
    };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
  } catch {}
}

export function updateStateAndRender(updates) {
  Object.assign(state, updates);
  saveSettings();
  scheduleRender();
}
