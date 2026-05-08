import { state, updateStateAndRender } from './state.js';
import { els } from './dom.js';
import { applySelectedFont } from './fonts.js';

function generateId() {
  return Date.now().toString(36) + Math.random().toString(36).substring(2);
}

export function initCollections() {
  if (!state.fontCollections || state.fontCollections.length === 0) {
    state.fontCollections = [{ id: 'default', name: 'My Favorites', fonts: [] }];
    state.activeCollectionId = 'default';
  }
  renderCollections();
}

export function addCurrentFont() {
  const selectedFontOption = els.font.options[els.font.selectedIndex];
  if (!selectedFontOption) return;

  const activeCollection = state.fontCollections.find(c => c.id === state.activeCollectionId);
  if (!activeCollection) return;

  const fontInfo = {
    id: selectedFontOption.value,
    label: selectedFontOption.textContent,
  };

  if (activeCollection.fonts.some(f => f.id === fontInfo.id)) {
    alert(`Font "${fontInfo.label}" is already in this list.`);
    return;
  }

  activeCollection.fonts.push(fontInfo);
  updateStateAndRender({}); // This will save and re-render
  renderCollections();
}

export function createNewList() {
  const name = prompt("Enter a name for the new list:", "New Font List");
  if (!name || name.trim() === '') return;

  const newList = {
    id: generateId(),
    name: name.trim(),
    fonts: [],
  };

  state.fontCollections.push(newList);
  state.activeCollectionId = newList.id;
  updateStateAndRender({});
  renderCollections();
}

export function renameList() {
  const activeCollection = state.fontCollections.find(c => c.id === state.activeCollectionId);
  if (!activeCollection) return;

  const newName = prompt("Enter a new name for this list:", activeCollection.name);
  if (!newName || newName.trim() === '') return;

  activeCollection.name = newName.trim();
  updateStateAndRender({});
  renderCollections();
}

export function deleteList() {
    if (state.fontCollections.length <= 1) {
        alert("You cannot delete the last list.");
        return;
    }
    const activeCollection = state.fontCollections.find(c => c.id === state.activeCollectionId);
    if (!activeCollection) return;

    if (!confirm(`Are you sure you want to delete the list "${activeCollection.name}"?`)) {
        return;
    }

    state.fontCollections = state.fontCollections.filter(c => c.id !== state.activeCollectionId);
    state.activeCollectionId = state.fontCollections[0].id;
    updateStateAndRender({});
    renderCollections();
}

export function selectList() {
    state.activeCollectionId = els.collectionSelector.value;
    updateStateAndRender({});
    renderCollections();
}

function removeFontFromList(fontId) {
    const activeCollection = state.fontCollections.find(c => c.id === state.activeCollectionId);
    if (!activeCollection) return;

    activeCollection.fonts = activeCollection.fonts.filter(f => f.id !== fontId);
    updateStateAndRender({});
    renderCollections();
}

export function renderCollections() {
  els.collectionSelector.innerHTML = '';
  state.fontCollections.forEach(collection => {
    const option = document.createElement('option');
    option.value = collection.id;
    option.textContent = collection.name;
    option.selected = collection.id === state.activeCollectionId;
    els.collectionSelector.appendChild(option);
  });

  els.collectionDisplay.innerHTML = '';
  const activeCollection = state.fontCollections.find(c => c.id === state.activeCollectionId);
  if (activeCollection && activeCollection.fonts.length > 0) {
    activeCollection.fonts.forEach(font => {
      const fontItem = document.createElement('div');
      fontItem.className = 'collection-font-item';
      fontItem.innerHTML = `<span>${font.label}</span><button title="Remove from list">×</button>`;
      fontItem.querySelector('span').onclick = () => { els.font.value = font.id; applySelectedFont(); };
      fontItem.querySelector('button').onclick = () => removeFontFromList(font.id);
      els.collectionDisplay.appendChild(fontItem);
    });
  } else {
    els.collectionDisplay.innerHTML = '<p class="mini">This list is empty. Add fonts using the [+] button.</p>';
  }
}