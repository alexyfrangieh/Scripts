import { state, updateStateAndRender } from './state.js';
import { els } from './dom.js';
import { computeVisibleMetrics, measureCell } from './view.js';
import { scheduleRender, renderFrame } from './rendering.js';

let isExporting = false;
let cancelExport = false;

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
}

function calculateScrollFrames() {
  const linesPerFrame = parseInt(els.exportLinesPerFrame.value, 10) || 1;
  if (linesPerFrame <= 0) return;

  const totalLines = (state.sample || '').split('\n').length;
  const visibleMetrics = computeVisibleMetrics();
  const visibleRows = visibleMetrics.rows;

  // For a perfect loop, we just need to scroll through the text's length once.
  const requiredFrames = Math.ceil(totalLines / linesPerFrame);

  els.exportFrameFrom.value = '1';
  els.exportFrameTo.value = String(requiredFrames);
  els.exportFrameTo.dispatchEvent(new Event('input')); // Trigger duration update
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

  const exportSettings = {
    prefix: els.exportPrefix.value || 'frame',
    scrollMode: document.querySelector('input[name="scroll-mode"]:checked').value,
    linesPerFrame: parseInt(els.exportLinesPerFrame.value, 10) || 1,
    frameFrom: parseInt(els.exportFrameFrom.value, 10) || 1,
    frameTo: parseInt(els.exportFrameTo.value, 10) || 100,
    alphaFG: els.exportFgAlpha.checked,
    alphaBG: els.exportBgAlpha.checked,
    path: els.exportPath.value || '/mnt/raid0/octane/exports',
  };

  const visibleMetrics = computeVisibleMetrics();
  const totalFrames = Math.max(0, exportSettings.frameTo - exportSettings.frameFrom + 1);

  // Add a check to ensure the scroll sequence is meaningful
  if (exportSettings.scrollMode !== 'none' && totalFrames < visibleMetrics.rows) {
    if (!confirm(`The export sequence (${totalFrames} frames) is shorter than the number of visible rows (${visibleMetrics.rows}). This may not produce a noticeable scroll effect. Continue anyway?`)) {
      isExporting = false;
      els.startExport.disabled = false;
      els.cancelExport.disabled = true;
      updateStatus('Export cancelled by user.');
      return;
    }
  }

  const dims = `${visibleMetrics.cols}x${visibleMetrics.rows}`;
  const scrollDir = exportSettings.scrollMode;
  const subdir = `export_${new Date().toISOString().replace(/[:.]/g, '_')}_${dims}_${scrollDir}`;

  const allLines = (state.sample || '').split('\n');
  if (allLines.length === 0) {
    alert("There is no text to export.");
    cleanup();
    return;
  }

  try {
    // 1. Save settings snapshot
    updateStatus('Saving settings snapshot...');
    const settingsToSave = { ...state };
    delete settingsToSave.sample;
    const settingsBlob = JSON.stringify(settingsToSave, null, 4);
    await saveFile(settingsBlob, '00_settings.json', subdir, exportSettings.path);

    // 2. Render and save frames
    const framesSaved = await runExportOnMainThread(exportSettings, visibleMetrics, allLines, subdir);
    if (cancelExport) {
      updateStatus('Export cancelled by user.');
    } else {
      updateStatus(`Export complete. ${framesSaved} frames saved.`, 100);
    }
  } catch (error) {
    console.error('Export failed:', error);
    updateStatus(`Error: ${error.message}`);
    alert(`Export failed: ${error.message}`);
  } finally {
    // Unlock metrics and restore UI state
    state.lockCellMetrics = false;
    state.lockCellW = 0;
    state.lockCellH = 0;
    isExporting = false;
    cancelExport = false;
    els.startExport.disabled = false;
    els.cancelExport.disabled = true;
  }
}

async function runExportOnMainThread(exportSettings, visibleMetrics, allLines, subdir) {
  const totalFrames = Math.max(0, exportSettings.frameTo - exportSettings.frameFrom + 1);
  const loopingAllLines = [...allLines, ...allLines];
  const originalSample = state.sample;
  let framesSaved = 0;

  for (let i = 0; i < totalFrames; i++) {
    if (cancelExport) break;
    const currentFrameNumber = exportSettings.frameFrom + i;
    const progress = ((i + 1) / totalFrames) * 100;
    updateStatus(`Rendering frame ${currentFrameNumber} of ${exportSettings.frameTo}`, progress);

    const textForFrame = getTextForFrame(currentFrameNumber, exportSettings, allLines, loopingAllLines, visibleMetrics);

    Object.assign(state, { sample: textForFrame, alphaFG: exportSettings.alphaFG, alphaBG: exportSettings.alphaBG });
    await renderFrame(); // This renders the frame and waits for it to be painted.
    if (cancelExport) break;

    const dataUrl = els.preview.toDataURL('image/png');
    const filename = `${exportSettings.prefix}_${String(currentFrameNumber).padStart(6, '0')}.png`;
    await saveFile(dataUrl, filename, subdir, exportSettings.path);
    framesSaved++;
  }

  state.sample = originalSample;
  scheduleRender();
  return framesSaved;
}

function getTextForFrame(frameNumber, exportSettings, allLines, loopingAllLines, visibleMetrics) {
  let textForFrame;
  const renderLineCount = visibleMetrics.rows + 5;

  if (exportSettings.scrollMode !== 'none') {
    const lineOffset = (frameNumber - 1) * exportSettings.linesPerFrame;
    const wrappedOffset = lineOffset % allLines.length;

    if (exportSettings.scrollMode === 'up') {
      textForFrame = loopingAllLines.slice(wrappedOffset, wrappedOffset + renderLineCount).join('\n');
    } else { // 'down'
      const endLine = allLines.length - wrappedOffset;
      const startLine = endLine - renderLineCount;
      textForFrame = loopingAllLines.slice(startLine + allLines.length, endLine + allLines.length).join('\n');
    }
  } else {
    textForFrame = allLines.join('\n');
  }
  return textForFrame;
}

async function saveFile(data, filename, subdir, path) {
  const isPng = typeof data === 'string' && data.startsWith('data:image/png');
  const dataType = isPng ? 'png' : 'json';

  let requestBody;

  if (isPng) {
    requestBody = { filename, subdir, dataType, data, path };
  } else {
    requestBody = { filename, subdir, dataType, data, path };
  }

  // Add a timeout and allow cooperative cancellation to avoid hangs.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  if (cancelExport) controller.abort();

  const response = await fetch('/api/save-file', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(requestBody),
    signal: controller.signal,
    cache: 'no-store',
  }).finally(() => clearTimeout(timer));

  if (!response.ok) {
  // Lock cell metrics to avoid line shifting during export
  measureCell();
  state.lockCellMetrics = true;
  state.lockCellW = state.cellW;
  state.lockCellH = state.cellH;
    const errorText = await response.text();
    throw new Error(`Server failed to save ${filename}: ${errorText}`);
  }
}
