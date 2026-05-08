import { state, updateStateAndRender } from './state.js';
import { els } from './dom.js';

export async function readTextFileWithProgress(file, onProgress) {
  // Prefer streaming reader to avoid UI hangs
  if (file.stream && typeof file.stream === 'function') {
    const reader = file.stream().getReader();
    const decoder = new TextDecoder('utf-8');
    let received = 0;
    let chunks = [];
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      received += value.byteLength;
      chunks.push(decoder.decode(value, { stream: true }));
      onProgress?.(Math.min(100, Math.round((received / file.size) * 100)));
    }
    chunks.push(decoder.decode());
    return chunks.join('');
  }
  // Fallback: chunked FileReader slices
  const chunkSize = 512 * 1024; // 512KB
  let offset = 0;
  let text = '';
  while (offset < file.size) {
    const slice = file.slice(offset, offset + chunkSize);
    const chunkText = await new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = reject;
      fr.readAsText(slice);
    });
    text += chunkText;
    offset += chunkSize;
    onProgress?.(Math.min(100, Math.round((offset / file.size) * 100)));
  }
  return text;
}

function showLoader(message) {
  const o = document.getElementById('loader-overlay');
  const m = document.getElementById('loader-message');
  if (o) o.classList.remove('hidden');
  if (m) m.textContent = message || 'Loading...';
  const p = document.getElementById('loader-progress');
  if (p) p.value = 0;
}
function updateLoaderProgress(pct) {
  const p = document.getElementById('loader-progress');
  if (p) p.value = pct;
}
function hideLoader() {
  const o = document.getElementById('loader-overlay');
  if (o) o.classList.add('hidden');
}

const MAX_FILE_SIZE_MB = 50;
const MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024;

export function initFileListeners() {
  els.fileImport?.addEventListener('change', handleFileUpload);
}

async function handleFileUpload(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  if (file.size > MAX_FILE_SIZE_BYTES) {
    alert(
      `File is too large (${(file.size / 1024 / 1024).toFixed(1)} MB).\n` +
      `Please select a file smaller than ${MAX_FILE_SIZE_MB} MB.`
    );
    // Clear the file input so the same file can be selected again if needed
    event.target.value = '';
    return;
  }

  showLoader(`Loading ${file.name}...`);
  try {
    const text = await readTextFileWithProgress(file, updateLoaderProgress);
    if (els.textInput) {
      els.textInput.value = text;
    }
    updateStateAndRender({ sample: text, sourceType: 'text', fileMeta: { name: file.name, size: file.size } });
  } catch (e) {
    alert('Failed to read file.');
  } finally {
    hideLoader();
    event.target.value = '';
  }
}
