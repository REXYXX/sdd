const editor = document.querySelector('#sourceEditor');
const preview = document.querySelector('#previewContent');
const emptyPreview = document.querySelector('#emptyPreview');
const cursor = document.querySelector('#renderCursor');
const charCount = document.querySelector('#charCount');
const documentName = document.querySelector('#documentName');
const streamState = document.querySelector('#streamState');
const mcpLabel = document.querySelector('#mcpLabel');
const toast = document.querySelector('#toast');
const specTree = document.querySelector('#specTree');
const specDocumentCount = document.querySelector('#specDocumentCount');
const specCurrentStatus = document.querySelector('#specCurrentStatus');
const saveSpecButton = document.querySelector('#saveSpecButton');
let renderTimer;
let remoteStreamActive = false;
let renderVersion = 0;
let applyingWorkbenchState = false;
let workbenchSyncTimer;
let historyTimer;
let historyReady = false;
let currentHistoryFingerprint = '';
let currentSpecPath = (() => {
  try { return window.localStorage.getItem('spec-workbench-current-spec') || null; } catch (_) { return null; }
})();
let currentSpecRevision = 0;
let specDirty = false;
let specSyncTimer;
let specTreeRequest;
const specDirectoryState = new Map();
let specContextMenu = null;
const undoStack = [];
const redoStack = [];
const HISTORY_LIMIT = 80;

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}

function inlineMarkdown(value) {
  return escapeHtml(value)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
}

function isTableDivider(line) {
  return /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$/.test(line);
}

function tableCells(line) {
  return line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
}

function markdownToHtml(source) {
  const lines = source.split(/\r?\n/);
  let html = '';
  let list = null;
  let index = 0;
  const closeList = () => { if (list) { html += `</${list}>`; list = null; } };

  while (index < lines.length) {
    const line = lines[index];
    if (/^<!--\s*\/?spec-diagram:/.test(line.trim())) {
      closeList();
      index += 1;
      continue;
    }
    if (line.startsWith('```mermaid')) {
      closeList();
      const chart = [];
      index += 1;
      while (index < lines.length && !lines[index].startsWith('```')) chart.push(lines[index++]);
      html += `<div class="mermaid-wrap" data-diagram-zoom="1"><div class="diagram-preview-toolbar" role="group" aria-label="图表缩放"><button class="icon-button" type="button" data-preview-zoom="out" title="缩小图表" aria-label="缩小图表"><i data-lucide="minus"></i></button><button class="diagram-zoom-display" type="button" data-preview-zoom="reset" title="恢复 100%">100%</button><button class="icon-button" type="button" data-preview-zoom="in" title="放大图表" aria-label="放大图表"><i data-lucide="plus"></i></button></div><div class="mermaid-viewport"><div class="mermaid" data-render-state="pending">${escapeHtml(chart.join('\n'))}</div><span class="diagram-render-status">正在渲染图表…</span></div></div>`;
      if (index < lines.length) index += 1;
      continue;
    }
    if (line.startsWith('```')) {
      closeList();
      const language = line.slice(3).trim();
      const code = [];
      index += 1;
      while (index < lines.length && !lines[index].startsWith('```')) code.push(lines[index++]);
      html += `<pre data-language="${escapeHtml(language)}"><code>${escapeHtml(code.join('\n'))}</code></pre>`;
      if (index < lines.length) index += 1;
      continue;
    }
    if (line.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1])) {
      closeList();
      const headers = tableCells(line);
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].includes('|') && lines[index].trim()) rows.push(tableCells(lines[index++]));
      html += `<table><thead><tr>${headers.map(cell => `<th>${inlineMarkdown(cell)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${row.map(cell => `<td>${inlineMarkdown(cell)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
      continue;
    }
    if (/^#{1,3} /.test(line)) {
      closeList();
      const level = line.match(/^#+/)[0].length;
      html += `<h${level}>${inlineMarkdown(line.replace(/^#+ /, ''))}</h${level}>`;
      index += 1;
      continue;
    }
    if (line.startsWith('> ')) {
      closeList();
      html += `<blockquote>${inlineMarkdown(line.slice(2))}</blockquote>`;
      index += 1;
      continue;
    }
    if (/^- /.test(line) || /^\d+\. /.test(line)) {
      const type = /^- /.test(line) ? 'ul' : 'ol';
      if (!list) { html += `<${type}>`; list = type; }
      if (list !== type) { closeList(); html += `<${type}>`; list = type; }
      html += `<li>${inlineMarkdown(line.replace(type === 'ul' ? /^- / : /^\d+\. /, ''))}</li>`;
      index += 1;
      continue;
    }
    closeList();
    if (line.trim()) html += `<p>${inlineMarkdown(line)}</p>`;
    index += 1;
  }
  closeList();
  return html;
}

async function renderMermaid(version) {
  if (version !== renderVersion) return;
  if (!window.mermaid) {
    const retries = Number(preview.dataset.mermaidRetries || 0);
    if (retries < 50) {
      preview.dataset.mermaidRetries = String(retries + 1);
      window.setTimeout(() => renderMermaid(version), 120);
    }
    return;
  }
  delete preview.dataset.mermaidRetries;
  for (const node of preview.querySelectorAll('.mermaid')) {
    const source = node.textContent.trim();
    if (!source) continue;
    try {
      const id = `spec-flow-${version}-${Math.random().toString(36).slice(2)}`;
      const { svg } = await window.mermaid.render(id, source);
      if (version === renderVersion) {
        if (isMermaidErrorSvg(svg)) {
          hideMermaidError(node);
          continue;
        }
        node.innerHTML = svg;
        node.dataset.renderState = 'ready';
        node.closest('.mermaid-viewport')?.querySelector('.diagram-render-status')?.remove();
        simplifySequencePreview(node, source);
        sizeMermaidSvg(node);
      }
    } catch (error) {
      if (version === renderVersion) {
        hideMermaidError(node);
      }
    }
  }
}

function isMermaidErrorSvg(svg) {
  const text = String(svg || '')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .toLowerCase();
  return text.includes('syntax error in text') || text.includes('mermaid version');
}

function hideMermaidError(node) {
  node.dataset.renderState = 'error';
  node.setAttribute('aria-hidden', 'true');
  node.innerHTML = '';
  node.closest('.mermaid-wrap')?.classList.add('diagram-render-error');
  node.closest('.mermaid-viewport')?.querySelector('.diagram-render-status')?.remove();
}

function simplifySequencePreview(container, source) {
  if (!source.startsWith('sequenceDiagram')) return;
  const svg = container.querySelector('svg');
  if (!svg) return;
  const bottomActors = [...svg.querySelectorAll('.actor-bottom')];
  const bottomYs = bottomActors.map(actor => Number(actor.getAttribute('y'))).filter(Number.isFinite);
  const firstBottom = bottomYs.length ? Math.min(...bottomYs) : NaN;
  bottomActors.forEach(actor => actor.parentElement?.remove());
  svg.querySelectorAll('[class^="activation"]').forEach(activation => {
    activation.style.setProperty('fill', '#e8e8e8', 'important');
    activation.style.setProperty('stroke', '#111', 'important');
    activation.style.setProperty('stroke-width', '1.2', 'important');
  });
  const viewBox = (svg.getAttribute('viewBox') || '').trim().split(/\s+/).map(Number);
  if (Number.isFinite(firstBottom) && viewBox.length === 4) {
    const [x, y, width] = viewBox;
    svg.setAttribute('viewBox', `${x} ${y} ${width} ${Math.max(80, firstBottom - y + 10)}`);
  }
}

function sizeMermaidSvg(container) {
  const svg = container.querySelector('svg');
  if (!svg) return;
  const viewBox = (svg.getAttribute('viewBox') || '').trim().split(/\s+/).map(Number);
  if (viewBox.length !== 4 || !Number.isFinite(viewBox[2]) || !Number.isFinite(viewBox[3])) return;
  const [, , width, height] = viewBox;
  if (width > 0 && height > 0) {
    const viewport = container.closest('.mermaid-viewport');
    const availableWidth = viewport?.clientWidth || width;
    const fittedWidth = Math.min(width, availableWidth);
    container.dataset.fittedWidth = String(fittedWidth);
    container.dataset.aspectRatio = String(width / height);
    applyPreviewDiagramSize(container.closest('.mermaid-wrap'));
  }
}

function applyPreviewDiagramSize(wrap) {
  const container = wrap?.querySelector('.mermaid');
  const svg = container?.querySelector('svg');
  if (!container || !svg) return;
  const fittedWidth = Number(container.dataset.fittedWidth || 0);
  const aspectRatio = Number(container.dataset.aspectRatio || 0);
  const zoom = Number(wrap.dataset.diagramZoom || 1);
  if (!(fittedWidth > 0) || !(aspectRatio > 0)) return;
  const displayWidth = fittedWidth * zoom;
  const displayHeight = displayWidth / aspectRatio;
  container.style.width = `${displayWidth}px`;
  container.style.minWidth = `${displayWidth}px`;
  container.style.height = `${displayHeight}px`;
  svg.style.setProperty('width', `${displayWidth}px`, 'important');
  svg.style.setProperty('max-width', 'none', 'important');
  svg.style.setProperty('height', `${displayHeight}px`, 'important');
}

function resizePreviewDiagrams() {
  preview.querySelectorAll('.mermaid').forEach(sizeMermaidSvg);
}

function setSpecStatus(status = currentSpecPath ? currentSpecPath : '未打开文档') {
  if (specCurrentStatus) specCurrentStatus.textContent = status;
  if (saveSpecButton) saveSpecButton.disabled = !currentSpecPath || !specDirty;
}

function rememberSpecPath(path) {
  currentSpecPath = path || null;
  try {
    if (currentSpecPath) window.localStorage.setItem('spec-workbench-current-spec', currentSpecPath);
    else window.localStorage.removeItem('spec-workbench-current-spec');
  } catch (_) {}
}

function flattenSpecDocuments(nodes) {
  return nodes.reduce((count, node) => count + (node.type === 'document' ? 1 : flattenSpecDocuments(node.children || [])), 0);
}

function closeSpecContextMenu() {
  specContextMenu?.remove();
  specContextMenu = null;
}

function showSpecContextMenu(node, event) {
  event.preventDefault();
  event.stopPropagation();
  closeSpecContextMenu();
  const menu = document.createElement('div');
  menu.className = 'spec-context-menu';
  menu.innerHTML = `<button type="button" data-spec-action="move"><i data-lucide="folder-input"></i><span>移动 / 重命名</span></button><button type="button" data-spec-action="delete" class="danger"><i data-lucide="trash-2"></i><span>${node.type === 'directory' ? '删除空目录' : '删除文档'}</span></button>`;
  menu.addEventListener('click', async actionEvent => {
    const action = actionEvent.target.closest('[data-spec-action]')?.dataset.specAction;
    if (!action) return;
    closeSpecContextMenu();
    if (action === 'move') await moveSpecEntry(node);
    if (action === 'delete') await deleteSpecEntry(node);
  });
  document.body.appendChild(menu);
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.7 } });
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(event.clientY, window.innerHeight - height - 8))}px`;
  specContextMenu = menu;
}

function updateMovedSpecPath(oldPath, newPath, type) {
  if (!currentSpecPath) return;
  if (currentSpecPath === oldPath) {
    rememberSpecPath(newPath);
    return;
  }
  if (type === 'directory' && currentSpecPath.startsWith(`${oldPath}/`)) {
    rememberSpecPath(`${newPath}${currentSpecPath.slice(oldPath.length)}`);
  }
}

async function moveSpecEntry(node) {
  const nextPath = window.prompt(
    node.type === 'directory' ? '移动到目录路径（相对 specs/）' : '移动/重命名为（相对 specs/）',
    node.path
  );
  if (!nextPath?.trim() || nextPath.trim() === node.path) return;
  try {
    const response = await fetch('http://127.0.0.1:8765/specs/rename', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ oldPath: node.path, newPath: nextPath.trim() })
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || '移动失败');
    updateMovedSpecPath(node.path, payload.path, node.type);
    setSpecStatus();
    await loadSpecTree();
    showToast(`已移动到 ${payload.path}`);
  } catch (error) {
    showToast(error.message || '移动失败');
  }
}

function clearCurrentSpec() {
  clearTimeout(specSyncTimer);
  rememberSpecPath(null);
  currentSpecRevision = 0;
  specDirty = false;
  applyWorkbenchState({
    markdown: '',
    diagrams: { flow: [], sequence: [], class: [] },
    activeInstanceIds: { flow: null, sequence: null, class: null }
  }, { trackHistory: false, syncSpec: false });
  initializeHistory();
  setSpecStatus();
}

async function deleteSpecEntry(node) {
  const prompt = node.type === 'directory'
    ? `确定删除空目录“${node.path}”吗？`
    : `确定删除文档“${node.path}”吗？`;
  if (!window.confirm(prompt)) return;
  try {
    const endpoint = node.type === 'directory' ? 'directory' : 'document';
    const response = await fetch(`http://127.0.0.1:8765/specs/${endpoint}?path=${encodeURIComponent(node.path)}`, { method: 'DELETE' });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || '删除失败');
    const removedCurrent = currentSpecPath === node.path || (node.type === 'directory' && currentSpecPath?.startsWith(`${node.path}/`));
    if (removedCurrent) {
      clearCurrentSpec();
      await pushWorkbenchState(true);
    }
    await loadSpecTree();
    showToast(`已删除 ${node.path}`);
  } catch (error) {
    showToast(error.message || '删除失败');
  }
}

function renderSpecTree(nodes = []) {
  if (!specTree) return;
  specTree.innerHTML = '';
  const count = flattenSpecDocuments(nodes);
  if (specDocumentCount) specDocumentCount.textContent = String(count);
  if (!nodes.length) {
    specTree.innerHTML = '<div class="document-empty">还没有保存的需求文档</div>';
    return;
  }
  const renderNodes = (items, container, depth = 0) => {
    items.forEach(node => {
      const row = document.createElement('div');
      row.className = `document-tree-row ${node.type}${node.type === 'directory' && specDirectoryState.get(node.path) === false ? ' collapsed' : ''}${node.type === 'document' && node.path === currentSpecPath ? ' active' : ''}`;
      row.setAttribute('role', 'treeitem');
      row.style.paddingLeft = `${7 + Math.min(depth, 8) * 8}px`;
      if (node.type === 'directory') {
        row.innerHTML = `<i class="tree-chevron" data-lucide="chevron-down"></i><i data-lucide="folder"></i><span class="tree-name"></span><button class="tree-actions" type="button" title="目录操作" aria-label="目录操作"><i data-lucide="more-horizontal"></i></button>`;
        row.querySelector('.tree-name').textContent = node.name;
        row.querySelector('.tree-actions').addEventListener('click', event => showSpecContextMenu(node, event));
        row.addEventListener('contextmenu', event => showSpecContextMenu(node, event));
        row.addEventListener('click', event => {
          if (event.target.closest('.tree-actions')) return;
          specDirectoryState.set(node.path, specDirectoryState.get(node.path) === false);
          renderSpecTree(nodes);
        });
        container.appendChild(row);
        if (specDirectoryState.get(node.path) !== false && (node.children || []).length) {
          const children = document.createElement('div');
          children.className = 'document-tree-children';
          children.setAttribute('role', 'group');
          renderNodes(node.children, children, depth + 1);
          container.appendChild(children);
        }
        return;
      }
      row.innerHTML = '<i data-lucide="file-text"></i><span class="tree-name"></span><button class="tree-actions" type="button" title="文档操作" aria-label="文档操作"><i data-lucide="more-horizontal"></i></button>';
      row.querySelector('.tree-name').textContent = node.name;
      row.title = node.path;
      row.querySelector('.tree-actions').addEventListener('click', event => showSpecContextMenu(node, event));
      row.addEventListener('contextmenu', event => showSpecContextMenu(node, event));
      row.addEventListener('click', () => openSpecDocument(node.path));
      container.appendChild(row);
    });
  };
  const list = document.createElement('div');
  list.className = 'document-tree-list';
  renderNodes(nodes, list);
  specTree.appendChild(list);
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.7 } });
}

async function loadSpecTree() {
  if (!specTree) return;
  if (specTreeRequest) return specTreeRequest;
  specTree.classList.add('is-loading');
  specTree.innerHTML = '<div class="document-sidebar-loading">正在读取 specs/…</div>';
  specTreeRequest = fetch('http://127.0.0.1:8765/specs')
    .then(response => {
      if (!response.ok) throw new Error('无法读取 specs 目录');
      return response.json();
    })
    .then(payload => renderSpecTree(payload.tree || []))
    .catch(() => {
      specTree.innerHTML = '<div class="document-empty">暂时无法读取 specs/</div>';
    })
    .finally(() => {
      specTree.classList.remove('is-loading');
      specTreeRequest = null;
    });
  return specTreeRequest;
}

function markSpecDirty() {
  if (!currentSpecPath || applyingWorkbenchState) return;
  specDirty = true;
  setSpecStatus(`${currentSpecPath} · 未保存`);
}

async function saveCurrentSpec(force = false) {
  if (!currentSpecPath) return false;
  if (!force && !specDirty) return true;
  try {
    const state = serializeWorkbenchState();
    const response = await fetch('http://127.0.0.1:8765/specs/document', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: currentSpecPath, markdown: state.markdown, diagrams: state.diagrams, activeInstanceIds: { ...activeInstanceIds }, base_revision: currentSpecRevision || undefined, updated_by: 'workbench' })
    });
    if (!response.ok) {
      if (response.status === 409) {
        specDirty = true;
        setSpecStatus(`${currentSpecPath} · 已被其他 Agent 更新`);
      }
      return false;
    }
    const payload = await response.json();
    rememberSpecPath(payload.path || currentSpecPath);
    currentSpecRevision = Number(payload.metadata?.revision || currentSpecRevision || 1);
    specDirty = false;
    setSpecStatus(currentSpecPath);
    await loadSpecTree();
    return true;
  } catch (_) {
    return false;
  }
}

function scheduleSpecSync() {
  if (!currentSpecPath || applyingWorkbenchState) return;
  markSpecDirty();
  clearTimeout(specSyncTimer);
  specSyncTimer = setTimeout(() => saveCurrentSpec(), 700);
}

async function openSpecDocument(path) {
  if (!path) return;
  if (currentSpecPath && specDirty) await saveCurrentSpec();
  try {
    const response = await fetch(`http://127.0.0.1:8765/specs/document?path=${encodeURIComponent(path)}`);
    if (!response.ok) throw new Error('无法打开需求文档');
    const payload = await response.json();
    rememberSpecPath(payload.path || path);
    currentSpecRevision = Number(payload.metadata?.revision || 1);
    specDirty = false;
    applyWorkbenchState({
      markdown: payload.markdown || '',
      diagrams: payload.diagrams || { flow: [], sequence: [], class: [] },
      activeInstanceIds: payload.activeInstanceIds || { flow: null, sequence: null, class: null }
    }, { trackHistory: false, syncSpec: false });
    initializeHistory();
    setSpecStatus(currentSpecPath);
    renderSpecTree((await (await fetch('http://127.0.0.1:8765/specs')).json()).tree || []);
    showToast(`已打开 ${currentSpecPath}`);
  } catch (_) {
    showToast('打开文档失败');
  }
}

async function createSpecDocument() {
  const path = window.prompt('新建文档路径（相对 specs/，例如 auth/login.md）', currentSpecPath || '需求设计.md');
  if (!path?.trim()) return;
  try {
    const response = await fetch('http://127.0.0.1:8765/specs/document', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: path.trim(), markdown: '', diagrams: { flow: [], sequence: [], class: [] }, activeInstanceIds: { flow: null, sequence: null, class: null } })
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.error || '创建失败');
    }
    const payload = await response.json();
    await loadSpecTree();
    await openSpecDocument(payload.path);
  } catch (error) {
    showToast(error.message || '创建文档失败');
  }
}

async function createSpecDirectory() {
  const path = window.prompt('新建目录路径（相对 specs/，例如 auth/api）', 'docs');
  if (!path?.trim()) return;
  try {
    const response = await fetch('http://127.0.0.1:8765/specs/directory', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: path.trim() })
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.error || '创建目录失败');
    }
    const payload = await response.json();
    specDirectoryState.set(payload.path, true);
    await loadSpecTree();
    showToast(`已创建目录 ${payload.path}`);
  } catch (error) {
    showToast(error.message || '创建目录失败');
  }
}

function updateDocumentMeta(source) {
  charCount.textContent = `${source.length.toLocaleString('zh-CN')} 字符`;
  const title = source.match(/^# (.+)$/m);
  documentName.textContent = title ? title[1].trim() : '未命名需求';
}

function render(source = editor.value) {
  renderVersion += 1;
  const version = renderVersion;
  const hasContent = Boolean(source.trim());
  emptyPreview.hidden = hasContent;
  preview.innerHTML = hasContent ? markdownToHtml(source) : '';
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.7 } });
  updateDocumentMeta(source);
  if (hasContent) renderMermaid(version);
}

function setPreviewDiagramZoom(wrap, value) {
  const zoom = Math.max(.5, Math.min(4, Math.round(value * 20) / 20));
  wrap.dataset.diagramZoom = String(zoom);
  applyPreviewDiagramSize(wrap);
  const display = wrap.querySelector('[data-preview-zoom="reset"]');
  if (display) {
    display.textContent = `${Math.round(zoom * 100)}%`;
    display.title = `恢复 ${Math.round(zoom * 100)}%`;
  }
}

preview.addEventListener('click', event => {
  const button = event.target.closest('[data-preview-zoom]');
  const wrap = button?.closest('.mermaid-wrap');
  if (!button || !wrap) return;
  const current = Number(wrap.dataset.diagramZoom || 1);
  const action = button.dataset.previewZoom;
  setPreviewDiagramZoom(wrap, action === 'in' ? current + .25 : action === 'out' ? current - .25 : 1);
});

preview.addEventListener('wheel', event => {
  if (!event.ctrlKey && !event.metaKey) return;
  const wrap = event.target.closest('.mermaid-wrap');
  if (!wrap) return;
  event.preventDefault();
  const current = Number(wrap.dataset.diagramZoom || 1);
  setPreviewDiagramZoom(wrap, current + (event.deltaY < 0 ? .1 : -.1));
}, { passive: false });

function serializeWorkbenchState() {
  saveCurrentDiagramInstance();
  return { markdown: editor.value, diagrams: diagramInstances };
}

function cloneWorkbenchValue(value) {
  return JSON.parse(JSON.stringify(value));
}

function captureWorkbenchSnapshot() {
  const state = serializeWorkbenchState();
  return cloneWorkbenchValue({ ...state, activeInstanceIds: { ...activeInstanceIds } });
}

function workbenchFingerprint(snapshot) {
  return JSON.stringify({ markdown: snapshot.markdown, diagrams: snapshot.diagrams });
}

function updateHistoryActions() {
  const undoButton = document.querySelector('#undoBtn');
  const redoButton = document.querySelector('#redoBtn');
  if (undoButton) undoButton.disabled = undoStack.length <= 1;
  if (redoButton) redoButton.disabled = redoStack.length === 0;
}

function initializeHistory() {
  clearTimeout(historyTimer);
  const snapshot = captureWorkbenchSnapshot();
  undoStack.splice(0, undoStack.length, snapshot);
  redoStack.splice(0, redoStack.length);
  currentHistoryFingerprint = workbenchFingerprint(snapshot);
  historyReady = true;
  updateHistoryActions();
}

function commitHistorySnapshot() {
  clearTimeout(historyTimer);
  if (!historyReady || applyingWorkbenchState) return;
  const snapshot = captureWorkbenchSnapshot();
  const fingerprint = workbenchFingerprint(snapshot);
  if (fingerprint === currentHistoryFingerprint) return;
  undoStack.push(snapshot);
  if (undoStack.length > HISTORY_LIMIT) undoStack.shift();
  redoStack.splice(0, redoStack.length);
  currentHistoryFingerprint = fingerprint;
  updateHistoryActions();
}

function scheduleHistorySnapshot() {
  if (!historyReady || applyingWorkbenchState) return;
  clearTimeout(historyTimer);
  historyTimer = setTimeout(commitHistorySnapshot, 260);
}

async function pushWorkbenchState(force = false) {
  try {
    const response = await fetch('http://127.0.0.1:8765/state', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...serializeWorkbenchState(), force }) });
    return response.ok;
  } catch (_) {
    return false;
  }
}

function scheduleWorkbenchSync() {
  if (applyingWorkbenchState) return;
  scheduleHistorySnapshot();
  scheduleSpecSync();
  clearTimeout(workbenchSyncTimer);
  workbenchSyncTimer = setTimeout(() => pushWorkbenchState(), 180);
}

function applyWorkbenchState(nextState, options = {}) {
  if (!nextState) return;
  const trackHistory = options.trackHistory !== false;
  if (trackHistory && historyReady) commitHistorySnapshot();
  applyingWorkbenchState = true;
  const nextDiagrams = nextState.diagrams || { flow: [], sequence: [], class: [] };
  diagramInstances.flow.splice(0, diagramInstances.flow.length, ...(nextDiagrams.flow || []).map(instance => ({ ...instance, nodes: instance.nodes || [], edges: instance.edges || [] })));
  diagramInstances.sequence.splice(0, diagramInstances.sequence.length, ...(nextDiagrams.sequence || []).map(instance => ({ ...instance, participants: instance.participants || [], messages: instance.messages || [] }))); 
  diagramInstances.class.splice(0, diagramInstances.class.length, ...(nextDiagrams.class || []).map(instance => ({ ...instance, classes: instance.classes || [], relations: instance.relations || [] }))); 
  editor.value = nextState.markdown || '';
  if (nextState.activeInstanceIds) Object.assign(activeInstanceIds, nextState.activeInstanceIds);
  const active = diagramInstances[diagramMode].find(instance => instance.id === activeInstanceIds[diagramMode]) || diagramInstances[diagramMode][0];
  activeInstanceIds[diagramMode] = active?.id || null;
  loadDiagramInstance(active);
  render(editor.value);
  if (diagramDialog.open) renderDiagram();
  renderDiagramInstanceList();
  applyingWorkbenchState = false;
  if (currentSpecPath && options.syncSpec !== false) scheduleSpecSync();
  if (!historyReady) initializeHistory();
  else if (trackHistory) commitHistorySnapshot();
}

function restoreWorkbenchSnapshot(snapshot) {
  clearTimeout(workbenchSyncTimer);
  clearTimeout(editor.renderDebounce);
  applyWorkbenchState(cloneWorkbenchValue(snapshot), { trackHistory: false });
  currentHistoryFingerprint = workbenchFingerprint(snapshot);
  editor.setSelectionRange(editor.value.length, editor.value.length);
  updateHistoryActions();
}

function undoWorkbench() {
  commitHistorySnapshot();
  if (undoStack.length <= 1) { showToast('没有可撤回的操作'); return; }
  const current = undoStack.pop();
  redoStack.push(current);
  restoreWorkbenchSnapshot(undoStack.at(-1));
  pushWorkbenchState(true);
  showToast('已撤回');
}

function redoWorkbench() {
  commitHistorySnapshot();
  if (!redoStack.length) { showToast('没有可重做的操作'); return; }
  const snapshot = redoStack.pop();
  undoStack.push(snapshot);
  restoreWorkbenchSnapshot(snapshot);
  pushWorkbenchState(true);
  showToast('已重做');
}

async function saveWorkbench() {
  commitHistorySnapshot();
  clearTimeout(workbenchSyncTimer);
  const button = document.querySelector('#saveBtn');
  button.disabled = true;
  if (!currentSpecPath) {
    const suggested = `${(documentName.textContent || '需求设计').replace(/[\\/:*?"<>|]/g, '-').trim() || '需求设计'}.md`;
    const path = window.prompt('保存到 specs/ 的文档路径', suggested);
    if (path?.trim()) {
      rememberSpecPath(path.trim());
      specDirty = true;
    }
  }
  const specSaved = currentSpecPath ? await saveCurrentSpec(true) : true;
  const saved = await pushWorkbenchState(true);
  button.disabled = false;
  showToast(saved && specSaved ? (currentSpecPath ? '已保存到 specs/' : '已保存') : '保存失败，MCP 服务未连接');
}

async function bootstrapWorkbenchState() {
  try {
    const response = await fetch('http://127.0.0.1:8765/state');
    const payload = await response.json();
    if (payload.initialized) applyWorkbenchState(payload.state, { syncSpec: false });
    else { await pushWorkbenchState(true); initializeHistory(); }
    if (currentSpecPath) {
      const savedPath = currentSpecPath;
      const specResponse = await fetch(`http://127.0.0.1:8765/specs/document?path=${encodeURIComponent(savedPath)}`);
      if (specResponse.ok) await openSpecDocument(savedPath);
      else rememberSpecPath(null);
    }
  } catch (_) {
    if (!historyReady) initializeHistory();
  }
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add('show');
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove('show'), 2200);
}

function createMarkdownTable(rowCount, columnCount) {
  const header = `| ${Array.from({ length: columnCount }, (_, index) => `列 ${index + 1}`).join(' | ')} |`;
  const separator = `| ${Array.from({ length: columnCount }, () => '---').join(' | ')} |`;
  const body = Array.from({ length: Math.max(0, rowCount - 1) }, () => `| ${Array.from({ length: columnCount }, () => '').join(' | ')} |`);
  return [header, separator, ...body].join('\n');
}

function insertMarkdown(type, options = {}) {
  const start = editor.selectionStart;
  const end = editor.selectionEnd;
  const selected = editor.value.slice(start, end);
  const templates = {
    h1: { before: '# ', content: selected || '需求标题', after: '\n\n' },
    h2: { before: '## ', content: selected || '章节标题', after: '\n\n' },
    quote: { before: '> ', content: selected || '标注内容', after: '\n\n' },
    code: { before: '```text\n', content: selected || '代码内容', after: '\n```\n\n' },
    table: { before: '', content: createMarkdownTable(options.rows || 3, options.columns || 3), after: '\n\n' },
    flow: { before: '```mermaid\n', content: 'flowchart TD\n    A[开始] --> B{条件}\n    B -- 是 --> C[结果]\n    B -- 否 --> D[其他处理]', after: '\n```\n\n' },
    bold: { before: '**', content: selected || '粗体文本', after: '**' },
    link: { before: '[', content: selected || '链接文字', after: '](https://example.com)' }
  };
  const template = templates[type];
  if (!template) return;
  const needsBreak = start > 0 && editor.value[start - 1] !== '\n' && ['h1', 'h2', 'quote', 'code', 'table', 'flow'].includes(type);
  const prefix = needsBreak ? '\n\n' : '';
  const inserted = `${prefix}${template.before}${template.content}${template.after}`;
  editor.setRangeText(inserted, start, end, 'end');
  const selectionStart = start + prefix.length + template.before.length;
  editor.setSelectionRange(selectionStart, selectionStart + template.content.length);
  editor.focus();
  render(editor.value);
  scheduleWorkbenchSync();
}

function streamRender() {
  clearInterval(renderTimer);
  const source = editor.value;
  if (!source.trim()) { showToast('请先输入内容'); return; }
  let index = 0;
  preview.innerHTML = '';
  emptyPreview.hidden = true;
  cursor.style.display = 'block';
  streamState.classList.add('agent');
  streamState.lastElementChild.textContent = '正在流式预览';
  renderTimer = setInterval(() => {
    index = Math.min(index + Math.max(8, Math.ceil(source.length / 70)), source.length);
    render(source.slice(0, index));
    document.querySelector('#previewScroll').scrollTop = document.querySelector('#previewScroll').scrollHeight;
    if (index >= source.length) {
      clearInterval(renderTimer);
      cursor.style.display = 'none';
      streamState.classList.remove('agent');
      streamState.lastElementChild.textContent = '本地实时渲染';
    }
  }, 30);
}

function connectAgentStream() {
  if (!window.EventSource) return;
  const source = new EventSource('http://127.0.0.1:8765/events');
  source.addEventListener('open', () => { mcpLabel.textContent = 'MCP 已连接'; });
  source.addEventListener('agent_start', event => {
    const data = JSON.parse(event.data);
    remoteStreamActive = true;
    editor.value = '';
    cursor.style.display = 'block';
    streamState.classList.add('agent');
    streamState.lastElementChild.textContent = `Agent 正在生成：${data.title}`;
    render('');
  });
  source.addEventListener('agent_chunk', event => {
    editor.value += JSON.parse(event.data).content;
    render(editor.value);
  });
  source.addEventListener('agent_complete', () => {
    remoteStreamActive = false;
    cursor.style.display = 'none';
    streamState.classList.remove('agent');
    streamState.lastElementChild.textContent = '本地实时渲染';
    scheduleHistorySnapshot();
    scheduleSpecSync();
    showToast('Agent 内容已同步');
  });
  source.addEventListener('workbench_state', event => {
    // Once a specs document is open, the legacy global workspace must not
    // overwrite it or trigger an automatic save back into that file.
    if (currentSpecPath) return;
    applyWorkbenchState(JSON.parse(event.data).state, { syncSpec: false });
  });
  source.addEventListener('specs_changed', event => {
    const path = JSON.parse(event.data || '{}').path;
    loadSpecTree();
    if (path && path === currentSpecPath) {
      if (specDirty) setSpecStatus(`${currentSpecPath} · Agent 已更新，当前有未保存修改`);
      else openSpecDocument(path);
    }
  });
  source.addEventListener('error', () => { mcpLabel.textContent = 'MCP 未连接'; });
  bootstrapWorkbenchState();
}

function downloadMarkdown() {
  if (!editor.value.trim()) { showToast('没有可导出的内容'); return; }
  const blob = new Blob([editor.value], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${documentName.textContent || '需求设计'}.md`;
  link.click();
  URL.revokeObjectURL(url);
}

async function copyText(value, message) {
  try {
    await navigator.clipboard.writeText(value);
  } catch (_) {
    const helper = document.createElement('textarea');
    helper.value = value;
    document.body.appendChild(helper);
    helper.select();
    document.execCommand('copy');
    helper.remove();
  }
  showToast(message);
}

const diagramDialog = document.querySelector('#diagramDialog');
const diagramViewport = document.querySelector('#diagramViewport');
const diagramStage = document.querySelector('#diagramStage');
const diagramStageSpacer = document.querySelector('#diagramStageSpacer');
const diagramItems = document.querySelector('#diagramItems');
const diagramEdgesSvg = document.querySelector('#diagramEdges');
const diagramInspector = document.querySelector('#diagramInspector');
const itemLabelInput = document.querySelector('#itemLabelInput');
const flowEdgeActions = document.querySelector('#flowEdgeActions');
let diagramMode = 'flow';
let diagramZoom = 1;
let diagramSelection = null;
let diagramSelections = [];
let diagramConnectStart = null;
let selectionBoxState = null;
let suppressCanvasClick = false;
let suppressDiagramItemClick = false;
let diagramInsertPosition = 0;
let flowNodeId = 1;
let flowEdgeId = 1;
let flowClipboard = null;
let flowPasteSerial = 0;
let participantId = 1;
let messageId = 1;
let classEntityId = 1;
let classRelationId = 1;
const flowNodes = [];
const flowEdges = [];
const participants = [];
const sequenceMessages = [];
const classEntities = [];
const classRelations = [];
const diagramInstances = { flow: [], sequence: [], class: [] };
const activeInstanceIds = { flow: null, sequence: null, class: null };
const instanceCounters = { flow: 1, sequence: 1, class: 1 };
const SEQUENCE_PARTICIPANT_GAP = 230;
const SEQUENCE_PARTICIPANT_WIDTH = 130;

const shapeNames = { terminal: '开始 / 结束', process: '处理', decision: '判断', data: '数据', document: '文档', note: '便签' };

function createDiagramInstance(mode) {
  const number = instanceCounters[mode]++;
  const modeName = { flow: '流程图', sequence: '时序图', class: '类图' }[mode];
  return { id: `${mode}-${number}`, name: `${modeName} ${number}`, nodes: [], edges: [], participants: [], messages: [], classes: [], relations: [], layoutDirection: mode === 'class' ? 'tree' : undefined };
}

function currentDiagramInstance() {
  return diagramInstances[diagramMode].find(instance => instance.id === activeInstanceIds[diagramMode]) || null;
}

function nextLocalId(items, prefix) {
  return items.reduce((next, item) => {
    const number = Number.parseInt(String(item.id || '').replace(prefix, ''), 10);
    return Number.isFinite(number) ? Math.max(next, number + 1) : next;
  }, 1);
}

function saveCurrentDiagramInstance() {
  const instance = currentDiagramInstance();
  if (!instance) return;
  if (diagramMode === 'flow') {
    instance.nodes = flowNodes.map(item => ({ ...item }));
    instance.edges = flowEdges.map(item => ({ ...item }));
  } else if (diagramMode === 'sequence') {
    instance.participants = participants.map(item => ({ ...item }));
    instance.messages = sequenceMessages.map(item => ({ ...item }));
  } else {
    instance.classes = classEntities.map(item => ({ ...item, attributes: [...(item.attributes || [])], methods: [...(item.methods || [])] }));
    instance.relations = classRelations.map(item => ({ ...item }));
    instance.layoutDirection = 'tree';
  }
}

function loadDiagramInstance(instance) {
  if (!instance) {
    flowNodes.splice(0, flowNodes.length);
    flowEdges.splice(0, flowEdges.length);
    participants.splice(0, participants.length);
    sequenceMessages.splice(0, sequenceMessages.length);
    classEntities.splice(0, classEntities.length);
    classRelations.splice(0, classRelations.length);
    return;
  }
  if (diagramMode === 'flow') {
    flowNodes.splice(0, flowNodes.length, ...instance.nodes.map(item => ({ ...item })));
    flowEdges.splice(0, flowEdges.length, ...instance.edges.map(item => ({ ...item })));
    flowNodeId = nextLocalId(flowNodes, 'N');
    flowEdgeId = nextLocalId(flowEdges, 'E');
  } else if (diagramMode === 'sequence') {
    participants.splice(0, participants.length, ...instance.participants.map(item => ({ ...item })));
    sequenceMessages.splice(0, sequenceMessages.length, ...instance.messages.map(item => ({ ...item })));
    normalizeSequenceParticipantSpacing();
    participantId = nextLocalId(participants, 'P');
    messageId = nextLocalId(sequenceMessages, 'M');
  } else {
    classEntities.splice(0, classEntities.length, ...(instance.classes || []).map(item => ({ ...item, attributes: [...(item.attributes || [])], methods: [...(item.methods || [])] })));
    classRelations.splice(0, classRelations.length, ...(instance.relations || []).map(item => ({ ...item })));
    if (instance.layoutDirection !== 'tree') {
      layoutClassEntitiesTree();
      instance.layoutDirection = 'tree';
    }
    classEntityId = nextLocalId(classEntities, 'C');
    classRelationId = nextLocalId(classRelations, 'R');
  }
}

function ensureDiagramInstance(mode) {
  if (!diagramInstances[mode].length) {
    activeInstanceIds[mode] = null;
    return null;
  }
  if (!activeInstanceIds[mode] || !diagramInstances[mode].some(instance => instance.id === activeInstanceIds[mode])) activeInstanceIds[mode] = diagramInstances[mode][0].id;
  return diagramInstances[mode].find(instance => instance.id === activeInstanceIds[mode]);
}

function ensureEditingInstance() {
  const current = currentDiagramInstance();
  if (current) return current;
  const instance = createDiagramInstance(diagramMode);
  diagramInstances[diagramMode].push(instance);
  activeInstanceIds[diagramMode] = instance.id;
  renderDiagramInstanceList();
  return instance;
}

function renderDiagramInstanceList() {
  const list = document.querySelector('#diagramInstanceList');
  if (!list) return;
  list.innerHTML = diagramInstances[diagramMode].map(instance => `<div class="diagram-instance-row" role="listitem"><button class="diagram-instance-button${instance.id === activeInstanceIds[diagramMode] ? ' active' : ''}" data-instance-id="${instance.id}" title="选择 ${escapeHtml(instance.name)}"><span>${escapeHtml(instance.name)}</span></button><button class="instance-delete" data-delete-instance="${instance.id}" title="删除实例"><i data-lucide="trash-2"></i></button></div>`).join('');
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.7 } });
}

function addDiagramInstance() {
  saveCurrentDiagramInstance();
  const instance = createDiagramInstance(diagramMode);
  diagramInstances[diagramMode].push(instance);
  activeInstanceIds[diagramMode] = instance.id;
  loadDiagramInstance(instance);
  diagramSelection = null;
  diagramSelections = [];
  renderDiagram();
  renderDiagramInstanceList();
  showDiagramToast(`已新建${{ flow: '流程图', sequence: '时序图', class: '类图' }[diagramMode]}实例`);
}

function selectDiagramInstance(id) {
  if (id === activeInstanceIds[diagramMode]) return;
  saveCurrentDiagramInstance();
  const instance = diagramInstances[diagramMode].find(item => item.id === id);
  if (!instance) return;
  activeInstanceIds[diagramMode] = id;
  loadDiagramInstance(instance);
  diagramSelection = null;
  diagramSelections = [];
  diagramConnectStart = null;
  diagramViewport.classList.remove('connecting');
  renderDiagram();
  renderDiagramInstanceList();
}

function deleteDiagramInstance(id) {
  const index = diagramInstances[diagramMode].findIndex(instance => instance.id === id);
  if (index < 0) return;
  const instance = diagramInstances[diagramMode][index];
  const markers = diagramInstanceMarkers(instance);
  const start = editor.value.indexOf(markers.start);
  const endMarker = start >= 0 ? editor.value.indexOf(markers.end, start + markers.start.length) : -1;
  if (start >= 0 && endMarker >= 0) {
    editor.setRangeText('', start, endMarker + markers.end.length, 'end');
    render(editor.value);
  }
  const wasActive = activeInstanceIds[diagramMode] === id;
  diagramInstances[diagramMode].splice(index, 1);
  if (wasActive) {
    const next = diagramInstances[diagramMode][Math.min(index, diagramInstances[diagramMode].length - 1)] || null;
    activeInstanceIds[diagramMode] = next?.id || null;
    loadDiagramInstance(next);
    diagramSelection = null;
    diagramSelections = [];
    renderDiagram();
  }
  renderDiagramInstanceList();
  scheduleWorkbenchSync();
}

function renameDiagramInstance(id) {
  const instance = diagramInstances[diagramMode].find(item => item.id === id);
  if (!instance) return;
  const value = window.prompt('实例名称', instance.name);
  if (!value?.trim()) return;
  instance.name = value.trim();
  renderDiagramInstanceList();
  scheduleWorkbenchSync();
}

function showDiagramToast(message) {
  const notice = document.querySelector('#diagramToast');
  notice.textContent = message;
  notice.classList.add('show');
  clearTimeout(showDiagramToast.timer);
  showDiagramToast.timer = setTimeout(() => notice.classList.remove('show'), 2400);
}

function createSequenceMessage(from, to, label = '消息', type = 'sync', y) {
  if (!from || !to) { showDiagramToast('请选择发送方和接收方'); return false; }
  const nextY = Number.isFinite(y) ? Math.max(130, y) : 155 + sequenceMessages.length * 70;
  sequenceMessages.push({ id: `M${messageId++}`, from, to, label: label.trim() || '消息', type, y: nextY });
  renderDiagram();
  selectDiagramItem('message', sequenceMessages.at(-1).id);
  showDiagramToast(from === to ? '已添加自调用消息' : '消息已添加');
  return true;
}

function activeItems() {
  return diagramMode === 'flow' ? flowNodes : diagramMode === 'sequence' ? participants : classEntities;
}

function selectedDiagramObject() {
  if (!diagramSelection) return null;
  const collections = { node: flowNodes, edge: flowEdges, participant: participants, message: sequenceMessages, class: classEntities, relation: classRelations };
  return collections[diagramSelection.kind]?.find(item => item.id === diagramSelection.id) || null;
}

function updateDiagramEmpty() {
  const empty = activeItems().length === 0;
  document.querySelector('#diagramEmpty').hidden = !empty;
  document.querySelector('#diagramEmptyText').textContent = { flow: '从左侧添加节点', sequence: '从左侧添加参与者', class: '从左侧添加类' }[diagramMode];
}

function updateConnectionPrompt(step = 0) {
  const prompt = document.querySelector('#connectionPrompt');
  const active = diagramViewport.classList.contains('connecting');
  prompt.hidden = !active;
  if (!active) return;
  prompt.querySelector('.prompt-step').textContent = String(step || 1);
  document.querySelector('#connectionPromptText').textContent = diagramMode === 'flow'
    ? (step === 2 ? '请选择目标节点' : '请选择起点节点')
    : diagramMode === 'class'
      ? (step === 2 ? '请选择目标类' : '请选择起点类')
      : (step === 2 ? '请选择消息接收方' : '请选择消息发送方');
}

function updateInspector() {
  const selected = selectedDiagramObject();
  diagramInspector.hidden = !selected;
  document.querySelector('#deleteDiagramItem').disabled = diagramSelections.length === 0;
  if (!selected) return;
  if (diagramSelections.length > 1) {
    diagramInspector.hidden = true;
    return;
  }
  itemLabelInput.value = selected.label || '';
  const isMessage = diagramSelection.kind === 'message';
  const isEdge = diagramSelection.kind === 'edge';
  const isClass = diagramSelection.kind === 'class';
  const isRelation = diagramSelection.kind === 'relation';
  document.querySelector('#messageTypeField').hidden = !isMessage;
  document.querySelector('#edgeDirectionField').hidden = !isEdge;
  document.querySelector('#classAttributesField').hidden = !isClass;
  document.querySelector('#classMethodsField').hidden = !isClass;
  document.querySelector('#classRelationTypeField').hidden = !isRelation;
  if (isMessage) document.querySelector('#messageTypeInput').value = selected.type || 'sync';
  if (isEdge) document.querySelector('#edgeDirectionInput').value = selected.direction || 'forward';
  if (isClass) {
    const attributesInput = document.querySelector('#classAttributesInput');
    const methodsInput = document.querySelector('#classMethodsInput');
    if (document.activeElement !== attributesInput) attributesInput.value = (selected.attributes || []).join('\n');
    if (document.activeElement !== methodsInput) methodsInput.value = (selected.methods || []).join('\n');
  }
  if (isRelation) document.querySelector('#classRelationTypeInput').value = selected.type || 'association';
}

function applyDiagramSelection() {
  diagramItems.querySelectorAll('.diagram-node,.sequence-participant,.uml-class').forEach(item => item.classList.remove('selected'));
  diagramEdgesSvg.querySelectorAll('.edge-line').forEach(item => item.classList.remove('selected'));
  diagramEdgesSvg.querySelectorAll('.class-relation').forEach(item => item.classList.remove('selected'));
  diagramStage.querySelectorAll('.diagram-selection-outline').forEach(item => item.remove());
  diagramItems.querySelectorAll('.class-relation-badge').forEach(item => item.classList.remove('selected'));
  diagramEdgesSvg.querySelectorAll('.message-handle').forEach(item => item.classList.remove('selected'));
  diagramEdgesSvg.querySelectorAll('.activation-bar').forEach(item => item.classList.remove('selected'));
  document.querySelectorAll('.sequence-message-label').forEach(item => item.classList.remove('selected'));
  diagramSelections.forEach(selection => {
    const item = diagramItems.querySelector(`[data-item-kind="${selection.kind}"][data-item-id="${selection.id}"]`);
    const edge = diagramEdgesSvg.querySelector(`[data-edge-kind="${selection.kind}"][data-edge-id="${selection.id}"].edge-line`);
    const relation = diagramEdgesSvg.querySelector(`[data-edge-kind="relation"][data-edge-id="${selection.id}"].class-relation`);
    const label = diagramItems.querySelector(`[data-message-id="${selection.id}"]`);
    const relationBadge = diagramItems.querySelector(`[data-relation-id="${selection.id}"]`);
    item?.classList.add('selected');
    edge?.classList.add('selected');
    relation?.classList.add('selected');
    diagramEdgesSvg.querySelectorAll(`.message-handle[data-message-id="${selection.id}"]`).forEach(handle => handle.classList.add('selected'));
    if (selection.kind === 'message') {
      diagramEdgesSvg.querySelectorAll(`.activation-bar[data-message-id="${selection.id}"]`).forEach(bar => bar.classList.add('selected'));
    }
    label?.classList.add('selected');
    relationBadge?.classList.add('selected');
  });
  renderDiagramSelectionOutline();
  updateFlowEdgeActions();
  updateInspector();
}

function selectDiagramItem(kind, id, options = {}) {
  if (!kind || !id) {
    diagramSelection = null;
    diagramSelections = [];
  } else if (options.additive) {
    const exists = diagramSelections.some(selection => selection.kind === kind && selection.id === id);
    diagramSelections = exists
      ? diagramSelections.filter(selection => !(selection.kind === kind && selection.id === id))
      : [...diagramSelections, { kind, id }];
    diagramSelection = diagramSelections.at(-1) || null;
  } else {
    diagramSelection = { kind, id };
    diagramSelections = [{ kind, id }];
  }
  applyDiagramSelection();
}

function flowEdgeGeometry(edge) {
  const from = flowNodes.find(node => node.id === edge.from);
  const to = flowNodes.find(node => node.id === edge.to);
  if (!from || !to) return null;
  const fromCenter = flowNodeCenter(from);
  const toCenter = flowNodeCenter(to);
  return {
    from: flowNodeAnchor(from, toCenter),
    to: flowNodeAnchor(to, fromCenter)
  };
}

function updateFlowEdgeActions() {
  if (!flowEdgeActions) return;
  const selected = diagramSelection;
  const visible = diagramMode === 'flow'
    && diagramSelections.length === 1
    && selected?.kind === 'edge'
    && flowEdges.some(edge => edge.id === selected.id);
  flowEdgeActions.hidden = !visible;
  if (!visible) return;
  const edge = flowEdges.find(item => item.id === selected.id);
  const geometry = flowEdgeGeometry(edge);
  if (!geometry) {
    flowEdgeActions.hidden = true;
    return;
  }
  flowEdgeActions.style.left = `${(geometry.from.x + geometry.to.x) / 2}px`;
  flowEdgeActions.style.top = `${(geometry.from.y + geometry.to.y) / 2}px`;
  flowEdgeActions.querySelectorAll('[data-flow-edge-direction]').forEach(button => {
    button.classList.toggle('active', button.dataset.flowEdgeDirection === (edge.direction || 'forward'));
  });
}

function setDiagramZoom(value) {
  diagramZoom = Math.max(.5, Math.min(4, Math.round(value * 20) / 20));
  diagramStage.style.transform = `scale(${diagramZoom})`;
  const stageWidth = Number.parseFloat(diagramStage.style.width) || 1600;
  const stageHeight = Number.parseFloat(diagramStage.style.height) || 1000;
  diagramStageSpacer.style.width = `${stageWidth * diagramZoom}px`;
  diagramStageSpacer.style.height = `${stageHeight * diagramZoom}px`;
  document.querySelector('#diagramZoomValue').textContent = `${Math.round(diagramZoom * 100)}%`;
}

function normalizeSequenceParticipantSpacing() {
  if (diagramMode !== 'sequence' || participants.length < 2) return false;
  const ordered = [...participants].sort((left, right) => (Number(left.x) || 0) - (Number(right.x) || 0));
  let changed = false;
  ordered.forEach((participant, index) => {
    const originalX = Number(participant.x);
    const minimumX = index === 0 ? 90 : ordered[index - 1].x + SEQUENCE_PARTICIPANT_GAP;
    const nextX = Number.isFinite(originalX) ? Math.max(minimumX, originalX) : minimumX;
    if (nextX !== originalX) changed = true;
    participant.x = nextX;
  });
  return changed;
}

function sequenceCanvasHeight() {
  const lastMessageY = sequenceMessages.reduce((max, message) => Math.max(max, Number(message.y) || 155), 155);
  return Math.max(1000, lastMessageY + 180);
}

function sequenceCanvasWidth() {
  const rightmostParticipant = participants.reduce(
    (max, participant) => Math.max(max, Number(participant.x) || 0),
    90
  );
  return Math.max(1600, rightmostParticipant + SEQUENCE_PARTICIPANT_WIDTH + 220);
}

function flowCanvasSize() {
  const bounds = flowNodes.reduce((current, node) => {
    const nodeSize = flowNodeCenter(node);
    return {
      width: Math.max(current.width, node.x + nodeSize.width + 180),
      height: Math.max(current.height, node.y + nodeSize.height + 180)
    };
  }, { width: 1600, height: 1000 });
  return bounds;
}

function classEntitySize(entity) {
  const attributeLines = Math.max(1, (entity.attributes || []).length);
  const methodLines = Math.max(1, (entity.methods || []).length);
  return { width: 220, height: 42 + Math.max(34, 14 + attributeLines * 15) + Math.max(34, 14 + methodLines * 15) };
}

function classEntitiesOverlap(entities = classEntities) {
  return entities.some((left, leftIndex) => {
    const leftSize = classEntitySize(left);
    return entities.slice(leftIndex + 1).some(right => {
      const rightSize = classEntitySize(right);
      return left.x < right.x + rightSize.width - 8 && left.x + leftSize.width - 8 > right.x
        && left.y < right.y + rightSize.height - 8 && left.y + leftSize.height - 8 > right.y;
    });
  });
}

function layoutClassEntitiesTree(entities = classEntities, relations = classRelations) {
  if (!entities.length) return false;
  const byId = new Map(entities.map(entity => [entity.id, entity]));
  const children = new Map(entities.map(entity => [entity.id, []]));
  const parentOf = new Map();
  const priority = { inheritance: 0, composition: 1, aggregation: 2, association: 3, dependency: 4 };
  const hierarchyRelations = [...relations].sort((left, right) => (priority[left.type] ?? 5) - (priority[right.type] ?? 5));
  const wouldCycle = (parentId, childId) => {
    let cursor = parentId;
    while (cursor) {
      if (cursor === childId) return true;
      cursor = parentOf.get(cursor);
    }
    return false;
  };
  hierarchyRelations.forEach(relation => {
    if (!byId.has(relation.from) || !byId.has(relation.to)) return;
    const parent = relation.type === 'inheritance' ? relation.to : relation.from;
    const child = relation.type === 'inheritance' ? relation.from : relation.to;
    if (parent === child || parentOf.has(child) || wouldCycle(parent, child)) return;
    parentOf.set(child, parent);
    children.get(parent).push(child);
  });
  const roots = entities.filter(entity => !parentOf.has(entity.id)).map(entity => entity.id);
  const widthGap = 80;
  const levelGap = 90;
  const subtreeWidths = new Map();
  const measure = id => {
    const descendants = children.get(id) || [];
    const ownWidth = classEntitySize(byId.get(id)).width;
    const childWidth = descendants.reduce((sum, childId) => sum + measure(childId), 0) + Math.max(0, descendants.length - 1) * widthGap;
    const width = Math.max(ownWidth, childWidth);
    subtreeWidths.set(id, width);
    return width;
  };
  roots.forEach(measure);
  const depths = new Map();
  const visitDepth = (id, depth) => {
    depths.set(id, Math.max(depths.get(id) || 0, depth));
    (children.get(id) || []).forEach(childId => visitDepth(childId, depth + 1));
  };
  roots.forEach(root => visitDepth(root, 0));
  const levelHeights = [];
  entities.forEach(entity => {
    const depth = depths.get(entity.id) || 0;
    levelHeights[depth] = Math.max(levelHeights[depth] || 0, classEntitySize(entity).height);
  });
  const levelY = [];
  levelHeights.reduce((y, height, depth) => { levelY[depth] = y; return y + height + levelGap; }, 80);
  const place = (id, left) => {
    const entity = byId.get(id);
    const descendants = children.get(id) || [];
    const ownWidth = classEntitySize(entity).width;
    const treeWidth = subtreeWidths.get(id) || ownWidth;
    const childTotal = descendants.reduce((sum, childId) => sum + (subtreeWidths.get(childId) || ownWidth), 0) + Math.max(0, descendants.length - 1) * widthGap;
    if (descendants.length) {
      let childLeft = left + Math.max(0, (treeWidth - childTotal) / 2);
      descendants.forEach(childId => {
        place(childId, childLeft);
        childLeft += (subtreeWidths.get(childId) || ownWidth) + widthGap;
      });
      const first = byId.get(descendants[0]);
      const last = byId.get(descendants[descendants.length - 1]);
      entity.x = ((first.x + classEntitySize(first).width / 2) + (last.x + classEntitySize(last).width / 2)) / 2 - ownWidth / 2;
    } else {
      entity.x = left + (treeWidth - ownWidth) / 2;
    }
    entity.y = levelY[depths.get(id) || 0] || 80;
  };
  let left = 90;
  roots.forEach(root => {
    place(root, left);
    left += (subtreeWidths.get(root) || 220) + widthGap;
  });
  return true;
}

function classCanvasSize() {
  return classEntities.reduce((current, entity) => {
    const size = classEntitySize(entity);
    return { width: Math.max(current.width, entity.x + size.width + 180), height: Math.max(current.height, entity.y + size.height + 180) };
  }, { width: 1600, height: 1000 });
}

function updateDiagramCanvasSize() {
  if (diagramMode === 'sequence') normalizeSequenceParticipantSpacing();
  const size = diagramMode === 'sequence'
    ? { width: sequenceCanvasWidth(), height: sequenceCanvasHeight() }
    : diagramMode === 'class' ? classCanvasSize() : flowCanvasSize();
  diagramStage.style.width = `${size.width}px`;
  diagramStage.style.height = `${size.height}px`;
  diagramStageSpacer.style.width = `${size.width * diagramZoom}px`;
  diagramStageSpacer.style.height = `${size.height * diagramZoom}px`;
  diagramItems.querySelectorAll('.sequence-participant').forEach(element => {
    element.style.height = `${size.height - 45}px`;
  });
}

function edgePath(from, to) {
  return `M ${from.x} ${from.y} L ${to.x} ${to.y}`;
}

function flowTextWidth(text) {
  return Array.from(String(text || '')).reduce((width, character) => {
    return width + (/[^\x00-\xff]/.test(character) ? 1 : 0.58);
  }, 0);
}

function flowNodeSize(node) {
  const isDecision = node.type === 'decision';
  const minWidth = isDecision ? 128 : 150;
  const maxWidth = isDecision ? 280 : 320;
  const padding = isDecision ? 34 : 26;
  const lineHeight = 18;
  const rawLines = String(node.label || '').replace(/\r/g, '').split('\n');
  const preferredWidth = rawLines.reduce((max, line) => Math.max(max, flowTextWidth(line) * 10 + padding), minWidth);
  const width = Math.min(maxWidth, Math.max(minWidth, preferredWidth));
  const availableChars = Math.max(8, (width - padding) / 10);
  const lineCount = rawLines.reduce((count, line) => count + Math.max(1, Math.ceil(flowTextWidth(line) / availableChars)), 0);
  const height = Math.max(isDecision ? 76 : 54, lineCount * lineHeight + (isDecision ? 26 : 18));
  return { width, height };
}

function flowNodeCenter(node) {
  const { width, height } = flowNodeSize(node);
  return { x: node.x + width / 2, y: node.y + height / 2, width, height };
}

function flowNodeAnchor(node, toward) {
  const center = flowNodeCenter(node);
  const dx = toward.x - center.x;
  const dy = toward.y - center.y;
  if (!dx && !dy) return { x: center.x, y: center.y };
  const halfWidth = center.width / 2;
  const halfHeight = center.height / 2;
  const scale = node.type === 'decision'
    ? 1 / (Math.abs(dx) / halfWidth + Math.abs(dy) / halfHeight)
    : 1 / Math.max(Math.abs(dx) / halfWidth, Math.abs(dy) / halfHeight);
  return { x: center.x + dx * scale, y: center.y + dy * scale };
}

function classEntityCenter(entity) {
  const size = classEntitySize(entity);
  return { x: entity.x + size.width / 2, y: entity.y + size.height / 2, ...size };
}

function classEntityAnchor(entity, toward) {
  const center = classEntityCenter(entity);
  const dx = toward.x - center.x;
  const dy = toward.y - center.y;
  if (!dx && !dy) return { x: center.x, y: center.y };
  const scale = 1 / Math.max(Math.abs(dx) / (center.width / 2), Math.abs(dy) / (center.height / 2));
  return { x: center.x + dx * scale, y: center.y + dy * scale };
}

function svgElement(tag, attributes = {}) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  Object.entries(attributes).forEach(([key, value]) => element.setAttribute(key, value));
  return element;
}

function stagePoint(event) {
  const bounds = diagramViewport.getBoundingClientRect();
  return {
    x: (event.clientX - bounds.left + diagramViewport.scrollLeft) / diagramZoom,
    y: (event.clientY - bounds.top + diagramViewport.scrollTop) / diagramZoom
  };
}

function selectionRect(left, top, right, bottom) {
  return {
    x: Math.min(left, right),
    y: Math.min(top, bottom),
    width: Math.abs(right - left),
    height: Math.abs(bottom - top)
  };
}

function rectanglesIntersect(left, right) {
  return left.x <= right.x + right.width
    && left.x + left.width >= right.x
    && left.y <= right.y + right.height
    && left.y + left.height >= right.y;
}

function selectionIntersectsEntry(selectionRect, entry) {
  if (entry.selectionMode === 'lifeline') {
    const xOverlap = selectionRect.x <= entry.rect.x + entry.rect.width
      && selectionRect.x + selectionRect.width >= entry.rect.x;
    const yOverlap = selectionRect.y <= entry.rect.y + entry.rect.height
      && selectionRect.y + selectionRect.height >= entry.rect.y;
    return selectionRect.height >= 140 && xOverlap && yOverlap;
  }
  return rectanglesIntersect(selectionRect, entry.rect);
}

function lineBounds(from, to, padding = 7) {
  return {
    x: Math.min(from.x, to.x) - padding,
    y: Math.min(from.y, to.y) - padding,
    width: Math.abs(to.x - from.x) + padding * 2,
    height: Math.abs(to.y - from.y) + padding * 2
  };
}

function unionRects(rects) {
  if (!rects.length) return null;
  const right = rect => rect.x + rect.width;
  const bottom = rect => rect.y + rect.height;
  const x = Math.min(...rects.map(rect => rect.x));
  const y = Math.min(...rects.map(rect => rect.y));
  return {
    x,
    y,
    width: Math.max(...rects.map(right)) - x,
    height: Math.max(...rects.map(bottom)) - y
  };
}

function sameSelection(left, right) {
  return left.kind === right.kind && left.id === right.id;
}

function selectionMatchesEntry(selection, entry) {
  if (entry.kind === 'activation') return selection.kind === 'message' && selection.id === entry.messageId;
  return sameSelection(selection, entry);
}

function isSelected(kind, id) {
  return diagramSelections.some(selection => selection.kind === kind && selection.id === id);
}

function diagramSelectionEntries() {
  const entries = [];
  if (diagramMode === 'flow') {
    flowNodes.forEach(node => {
      const size = flowNodeCenter(node);
      entries.push({ kind: 'node', id: node.id, rect: { x: node.x, y: node.y, width: size.width, height: size.height } });
    });
    flowEdges.forEach(edge => {
      const from = flowNodes.find(node => node.id === edge.from);
      const to = flowNodes.find(node => node.id === edge.to);
      if (!from || !to) return;
      const fromCenter = flowNodeCenter(from);
      const toCenter = flowNodeCenter(to);
      entries.push({ kind: 'edge', id: edge.id, rect: lineBounds(flowNodeAnchor(from, toCenter), flowNodeAnchor(to, fromCenter)) });
    });
  } else if (diagramMode === 'class') {
    classEntities.forEach(entity => {
      const size = classEntitySize(entity);
      entries.push({ kind: 'class', id: entity.id, rect: { x: entity.x, y: entity.y, width: size.width, height: size.height } });
    });
    classRelations.forEach(relation => {
      const from = classEntities.find(entity => entity.id === relation.from);
      const to = classEntities.find(entity => entity.id === relation.to);
      if (!from || !to) return;
      const fromCenter = classEntityCenter(from);
      const toCenter = classEntityCenter(to);
      entries.push({ kind: 'relation', id: relation.id, rect: lineBounds(classEntityAnchor(from, toCenter), classEntityAnchor(to, fromCenter)) });
    });
  } else {
    participants.forEach(participant => {
      entries.push({ kind: 'participant', id: participant.id, rect: { x: participant.x, y: 45, width: 130, height: 45 }, selectionMode: 'head' });
    });
    sequenceActivationRanges().forEach(range => {
      const participant = participants.find(item => item.id === range.participantId);
      if (!participant) return;
      const x = participant.x + 59 + range.depth * 4;
      const width = Math.max(8, 12 - range.depth * 2);
      entries.push({
        kind: 'activation',
        id: `${range.message.id}:${range.participantId}:${range.start}`,
        messageId: range.message.id,
        rect: { x, y: range.start, width, height: Math.max(36, range.end - range.start) }
      });
    });
    sequenceMessages.forEach(message => {
      const from = participants.find(item => item.id === message.from);
      const to = participants.find(item => item.id === message.to);
      if (!from || !to) return;
      const y = message.y || 155;
      const start = { x: from.x + 65, y };
      const end = { x: to.x + 65, y: message.from === message.to ? y + 38 : y };
      entries.push({ kind: 'message', id: message.id, rect: lineBounds(start, end, 12) });
    });
  }
  return entries;
}

function renderDiagramSelectionOutline() {
  if (diagramSelections.length <= 1 && !(diagramMode === 'sequence' && diagramSelection?.kind === 'message')) return;
  const rects = diagramSelectionEntries()
    .filter(entry => diagramSelections.some(selection => selectionMatchesEntry(selection, entry)))
    .map(entry => entry.rect);
  const bounds = unionRects(rects);
  if (!bounds) return;
  const padding = 10;
  const outline = document.createElement('div');
  outline.className = 'diagram-selection-outline';
  outline.style.left = `${bounds.x - padding}px`;
  outline.style.top = `${bounds.y - padding}px`;
  outline.style.width = `${bounds.width + padding * 2}px`;
  outline.style.height = `${bounds.height + padding * 2}px`;
  outline.addEventListener('pointerdown', beginSelectedGroupDrag);
  diagramStage.appendChild(outline);
}

function beginSelectedGroupDrag(event) {
  if (event.button !== 0 || !diagramSelections.length) return;
  event.preventDefault();
  event.stopPropagation();
  const startX = event.clientX;
  const startY = event.clientY;
  const targets = diagramSelections.map(selection => {
    const collections = { node: flowNodes, participant: participants, message: sequenceMessages, class: classEntities };
    const item = collections[selection.kind]?.find(candidate => candidate.id === selection.id);
    return item ? { kind: selection.kind, item, x: item.x, y: item.y } : null;
  }).filter(Boolean);
  if (!targets.length) return;
  let moved = false;
  const move = moveEvent => {
    const deltaX = (moveEvent.clientX - startX) / diagramZoom;
    const deltaY = (moveEvent.clientY - startY) / diagramZoom;
    if (Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) > 4) moved = true;
    targets.forEach(target => {
      if (target.kind === 'participant') {
        target.item.x = Math.max(8, target.x + deltaX);
      } else if (target.kind === 'message') {
        target.item.y = Math.max(130, target.y + deltaY);
      } else {
        target.item.x = Math.max(8, target.x + deltaX);
        target.item.y = Math.max(8, target.y + deltaY);
      }
    });
    renderDiagram();
  };
  const stop = () => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', stop);
    if (moved) scheduleWorkbenchSync();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', stop, { once: true });
}

function isDiagramBlankTarget(target) {
  if (target === diagramViewport || target === diagramStage || target === diagramItems || target === diagramEdgesSvg) return true;
  return !target.closest('.diagram-node,.uml-class,.sequence-participant,.sequence-message-label,.class-relation-badge,.edge-hit,.edge-line,.edge-arrow-hit,.flow-edge-actions');
}

function renderSelectionBox(rect) {
  if (!selectionBoxState?.element) return;
  selectionBoxState.element.style.left = `${rect.x}px`;
  selectionBoxState.element.style.top = `${rect.y}px`;
  selectionBoxState.element.style.width = `${rect.width}px`;
  selectionBoxState.element.style.height = `${rect.height}px`;
}

function finishSelectionBox(event) {
  const state = selectionBoxState;
  if (!state) return;
  const endClientX = event?.clientX ?? state.startClientX;
  const endClientY = event?.clientY ?? state.startClientY;
  state.element?.remove();
  selectionBoxState = null;
  if (!state.moved) return;
  suppressCanvasClick = true;
  const stageRect = selectionRect(
    state.startStage.x,
    state.startStage.y,
    stagePoint({ clientX: endClientX, clientY: endClientY }).x,
    stagePoint({ clientX: endClientX, clientY: endClientY }).y
  );
  const picked = diagramSelectionEntries()
    .filter(entry => selectionIntersectsEntry(stageRect, entry))
    .map(entry => entry.kind === 'activation'
      ? { kind: 'message', id: entry.messageId }
      : { kind: entry.kind, id: entry.id });
  const uniquePicked = picked.filter((selection, index) => picked.findIndex(item => sameSelection(item, selection)) === index);
  if (state.additive) {
    const merged = [...diagramSelections];
    uniquePicked.forEach(selection => {
      if (!merged.some(item => item.kind === selection.kind && item.id === selection.id)) merged.push(selection);
    });
    diagramSelections = merged;
    diagramSelection = merged.at(-1) || null;
    applyDiagramSelection();
  } else {
    diagramSelections = uniquePicked;
    diagramSelection = uniquePicked.at(-1) || null;
    applyDiagramSelection();
  }
  if (uniquePicked.length) showDiagramToast(`已选中 ${uniquePicked.length} 个对象`);
}

function beginSelectionBox(event) {
  if (event.button !== 0 || diagramViewport.classList.contains('connecting') || !isDiagramBlankTarget(event.target)) return;
  event.preventDefault();
  event.stopPropagation();
  const viewportBounds = diagramViewport.getBoundingClientRect();
  selectionBoxState = {
    pointerId: event.pointerId,
    startClientX: event.clientX,
    startClientY: event.clientY,
    startStage: stagePoint(event),
    viewportBounds,
    additive: event.shiftKey || event.ctrlKey || event.metaKey,
    moved: false,
    element: Object.assign(document.createElement('div'), { className: 'diagram-selection-box' })
  };
  diagramViewport.appendChild(selectionBoxState.element);
  try { diagramViewport.setPointerCapture(event.pointerId); } catch (_) {}
  const move = moveEvent => {
    if (!selectionBoxState) return;
    if (Math.hypot(moveEvent.clientX - selectionBoxState.startClientX, moveEvent.clientY - selectionBoxState.startClientY) > 4) selectionBoxState.moved = true;
    if (!selectionBoxState.moved) return;
    moveEvent.preventDefault();
    renderSelectionBox(selectionRect(
      selectionBoxState.startClientX - viewportBounds.left + diagramViewport.scrollLeft,
      selectionBoxState.startClientY - viewportBounds.top + diagramViewport.scrollTop,
      moveEvent.clientX - viewportBounds.left + diagramViewport.scrollLeft,
      moveEvent.clientY - viewportBounds.top + diagramViewport.scrollTop
    ));
  };
  const stop = stopEvent => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', stop);
    try { diagramViewport.releasePointerCapture(selectionBoxState?.pointerId ?? event.pointerId); } catch (_) {}
    finishSelectionBox(stopEvent);
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', stop, { once: true });
}

function nearestParticipant(x, maxDistance = Infinity) {
  const nearest = participants.reduce((nearest, participant) => {
    if (!nearest || Math.abs(participant.x + 65 - x) < Math.abs(nearest.x + 65 - x)) return participant;
    return nearest;
  }, null);
  return nearest && Math.abs(nearest.x + 65 - x) <= maxDistance ? nearest : null;
}

function participantAtPoint(event) {
  const element = document.elementFromPoint(event.clientX, event.clientY)?.closest('.sequence-participant');
  return element ? participants.find(participant => participant.id === element.dataset.itemId) : null;
}

function selectedItemsForKind(kind, fallback) {
  if (diagramSelections.length <= 1 || !isSelected(kind, fallback.id)) return [fallback];
  const collections = { node: flowNodes, participant: participants, message: sequenceMessages, class: classEntities };
  const selectedIds = new Set(diagramSelections.filter(selection => selection.kind === kind).map(selection => selection.id));
  const items = (collections[kind] || []).filter(item => selectedIds.has(item.id));
  return items.length ? items : [fallback];
}

function diagramDragTargets(kind, fallback) {
  const collections = { node: flowNodes, participant: participants, message: sequenceMessages, class: classEntities };
  const selections = diagramSelections.length > 1
    ? diagramSelections
    : [{ kind, id: fallback.id }];
  const targets = selections.map(selection => {
    const item = collections[selection.kind]?.find(candidate => candidate.id === selection.id);
    return item ? { kind: selection.kind, item } : null;
  }).filter(Boolean);
  if (!targets.some(target => target.kind === kind && target.item.id === fallback.id)) {
    targets.push({ kind, item: fallback });
  }
  return targets;
}

function beginMessageVerticalDrag(event, message) {
  event.preventDefault();
  event.stopPropagation();
  if (!isSelected('message', message.id)) selectDiagramItem('message', message.id);
  const start = stagePoint(event);
  const startClientX = event.clientX;
  const startClientY = event.clientY;
  const targets = diagramDragTargets('message', message).map(target => ({
    ...target,
    x: target.item.x,
    y: target.item.y || 155
  }));
  let moved = false;
  const move = moveEvent => {
    if (Math.hypot(moveEvent.clientX - startClientX, moveEvent.clientY - startClientY) > 4) moved = true;
    const point = stagePoint(moveEvent);
    const deltaX = point.x - start.x;
    const deltaY = point.y - start.y;
    targets.forEach(target => {
      if (target.kind === 'participant') target.item.x = Math.max(8, target.x + deltaX);
      else if (target.kind === 'message') target.item.y = Math.max(130, target.y + deltaY);
    });
    renderDiagramEdges();
  };
  const stop = () => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', stop);
    if (moved) {
      suppressDiagramItemClick = true;
      setTimeout(() => { suppressDiagramItemClick = false; }, 0);
    }
    scheduleWorkbenchSync();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', stop, { once: true });
}

function bindMessageLineDrag(hit, message) {
  hit.addEventListener('pointerdown', event => {
    beginMessageVerticalDrag(event, message);
  });
}

function bindMessageEndpointDrag(handle, message, endpoint) {
  handle.addEventListener('pointerdown', event => {
    event.preventDefault();
    event.stopPropagation();
    selectDiagramItem('message', message.id);
    handle.setPointerCapture(event.pointerId);
    const move = moveEvent => {
      const target = nearestParticipant(stagePoint(moveEvent).x);
      if (!target) return;
      message[endpoint] = target.id;
      renderDiagramEdges();
    };
    const stop = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', stop); scheduleWorkbenchSync(); };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', stop);
  });
}

function addSvgEdge(kind, id, pathData, label, options = {}) {
  const hit = svgElement('path', { d: pathData, class: 'edge-hit', 'data-edge-kind': kind, 'data-edge-id': id });
  hit.addEventListener('click', event => {
    event.stopPropagation();
    if (suppressDiagramItemClick) return;
    selectDiagramItem(kind, id);
  });
  if (options.onPointerDown) hit.addEventListener('pointerdown', options.onPointerDown);
  const line = svgElement('path', { d: pathData, class: `edge-line ${kind === 'edge' ? 'flow-edge' : 'message-edge'}${options.async ? ' async' : ''}${options.returnMessage ? ' dashed' : ''}${options.self ? ' self-message' : ''}`, 'data-edge-kind': kind, 'data-edge-id': id });
  const direction = options.direction || 'forward';
  line.classList.add(`direction-${direction}`);
  const marker = kind === 'edge' ? 'url(#diagram-flow-arrow)' : options.async ? 'url(#diagram-open-arrow)' : 'url(#diagram-arrow)';
  if (direction === 'forward' || direction === 'both') line.setAttribute('marker-end', marker);
  if (direction === 'reverse' || direction === 'both') line.setAttribute('marker-start', marker);
  diagramEdgesSvg.append(hit, line);
  return { hit, line };
}

function sequenceActivationRanges() {
  const ranges = [];
  const openCalls = [];
  const ordered = sequenceMessages
    .map((message, index) => ({ message, index }))
    .sort((a, b) => (a.message.y || 155) - (b.message.y || 155) || a.index - b.index);
  ordered.forEach(({ message }) => {
    if (message.type === 'return') {
      for (let index = openCalls.length - 1; index >= 0; index -= 1) {
        const call = openCalls[index];
        if (call.message.to === message.from && call.message.from === message.to) {
          const end = Math.max(call.start + 34, (message.y || 155) + 3);
          call.ranges.forEach(range => { range.end = end; });
          openCalls.splice(index, 1);
          break;
        }
      }
      return;
    }
    const start = (message.y || 155) + 3;
    const targetRange = { message, participantId: message.to, start, end: start + 59, depth: 0 };
    const rangesForCall = [targetRange];
    if (message.from !== message.to) {
      rangesForCall.push({ message, participantId: message.from, start, end: start + 59, depth: 0, caller: true });
    }
    ranges.push(...rangesForCall);
    openCalls.push({ message, start, ranges: rangesForCall });
  });
  ranges.forEach(range => {
    range.depth = ranges.filter(other =>
      other !== range && other.participantId === range.participantId &&
      other.start < range.start && other.end > range.start
    ).length;
  });
  return ranges;
}

function renderDiagramEdges() {
  updateDiagramCanvasSize();
  diagramItems.querySelectorAll('.sequence-message-label,.class-relation-badge').forEach(item => item.remove());
  diagramEdgesSvg.innerHTML = '<defs><marker id="diagram-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#444"></path></marker><marker id="diagram-open-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto-start-reverse"><path d="M1,1 L8,4.5 L1,8" fill="none" stroke="#444" stroke-width="1.4"></path></marker><marker id="diagram-flow-arrow" markerWidth="7" markerHeight="7" refX="6.5" refY="3.5" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="M1,0.8 L6.2,3.5 L1,6.2" fill="none" stroke="#333" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"></path></marker><marker id="class-triangle" markerWidth="12" markerHeight="12" refX="11" refY="6" orient="auto"><path d="M1,1 L11,6 L1,11 z" fill="#fff" stroke="#333" stroke-width="1.2"></path></marker><marker id="class-open-arrow" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto"><path d="M1,1 L9,5 L1,9" fill="none" stroke="#333" stroke-width="1.3"></path></marker><marker id="class-diamond" markerWidth="14" markerHeight="10" refX="1" refY="5" orient="auto"><path d="M1,5 L7,1 L13,5 L7,9 z" fill="#fff" stroke="#333" stroke-width="1.1"></path></marker><marker id="class-diamond-filled" markerWidth="14" markerHeight="10" refX="1" refY="5" orient="auto"><path d="M1,5 L7,1 L13,5 L7,9 z" fill="#333" stroke="#333"></path></marker></defs>';
  if (diagramMode === 'flow') {
    flowEdges.forEach(edge => {
      const from = flowNodes.find(node => node.id === edge.from);
      const to = flowNodes.find(node => node.id === edge.to);
      if (!from || !to) return;
      const fromCenter = flowNodeCenter(from);
      const toCenter = flowNodeCenter(to);
      const fromPoint = flowNodeAnchor(from, toCenter);
      const toPoint = flowNodeAnchor(to, fromCenter);
      const path = edgePath(fromPoint, toPoint);
      const edgeView = addSvgEdge('edge', edge.id, path, edge.label, { direction: edge.direction || 'forward' });
      const arrowPoints = edge.direction === 'reverse'
        ? [fromPoint]
        : edge.direction === 'both'
          ? [fromPoint, toPoint]
          : [toPoint];
      arrowPoints.forEach(point => {
        const arrowHit = svgElement('circle', {
          cx: point.x,
          cy: point.y,
          r: 10,
          class: 'edge-arrow-hit',
          'data-edge-kind': 'edge',
          'data-edge-id': edge.id
        });
        arrowHit.addEventListener('click', event => {
          event.stopPropagation();
          if (suppressDiagramItemClick) return;
          selectDiagramItem('edge', edge.id);
        });
        diagramEdgesSvg.insertBefore(arrowHit, edgeView.line);
      });
      if (edge.label) {
        const text = svgElement('text', { x: (fromPoint.x + toPoint.x) / 2, y: (fromPoint.y + toPoint.y) / 2 - 7, class: 'edge-label', 'text-anchor': 'middle' });
        text.textContent = edge.label;
        diagramEdgesSvg.appendChild(text);
      }
    });
  } else if (diagramMode === 'class') {
    const relationNames = { association: '关联', inheritance: '继承', aggregation: '聚合', composition: '组合', dependency: '依赖' };
    classRelations.forEach(relation => {
      const from = classEntities.find(entity => entity.id === relation.from);
      const to = classEntities.find(entity => entity.id === relation.to);
      if (!from || !to) return;
      const fromCenter = classEntityCenter(from);
      const toCenter = classEntityCenter(to);
      const fromPoint = classEntityAnchor(from, toCenter);
      const toPoint = classEntityAnchor(to, fromCenter);
      const path = edgePath(fromPoint, toPoint);
      const hit = svgElement('path', { d: path, class: 'edge-hit', 'data-edge-kind': 'relation', 'data-edge-id': relation.id });
      hit.addEventListener('click', event => { event.stopPropagation(); selectDiagramItem('relation', relation.id); });
      const line = svgElement('path', { d: path, class: `class-relation ${relation.type || 'association'}`, 'data-edge-kind': 'relation', 'data-edge-id': relation.id });
      if (relation.type === 'inheritance') line.setAttribute('marker-end', 'url(#class-triangle)');
      else if (relation.type === 'aggregation') line.setAttribute('marker-start', 'url(#class-diamond)');
      else if (relation.type === 'composition') line.setAttribute('marker-start', 'url(#class-diamond-filled)');
      else line.setAttribute('marker-end', 'url(#class-open-arrow)');
      diagramEdgesSvg.append(hit, line);
      const badge = document.createElement('span');
      badge.className = 'class-relation-badge';
      badge.dataset.relationId = relation.id;
      badge.style.left = `${(fromPoint.x + toPoint.x) / 2}px`;
      badge.style.top = `${(fromPoint.y + toPoint.y) / 2}px`;
      badge.textContent = relation.label || relationNames[relation.type || 'association'];
      diagramItems.appendChild(badge);
    });
  } else {
    sequenceActivationRanges().forEach(range => {
      const participant = participants.find(item => item.id === range.participantId);
      if (!participant) return;
      const x = participant.x + 59 + range.depth * 4;
      const width = Math.max(8, 12 - range.depth * 2);
      const height = Math.max(36, range.end - range.start);
      diagramEdgesSvg.appendChild(svgElement('rect', {
        x,
        y: range.start,
        width,
        height,
        class: `activation-bar${range.depth > 0 || range.message.from === range.message.to ? ' nested' : ''}`,
        'data-message-id': range.message.id
      }));
      const activationHit = svgElement('rect', {
        x: x - 7,
        y: range.start - 2,
        width: width + 14,
        height: height + 4,
        class: 'activation-hit',
        'data-message-id': range.message.id
      });
      activationHit.addEventListener('click', event => {
        event.stopPropagation();
        if (suppressDiagramItemClick) return;
        selectDiagramItem('message', range.message.id);
      });
      activationHit.addEventListener('pointerdown', event => beginMessageVerticalDrag(event, range.message));
      diagramEdgesSvg.appendChild(activationHit);
      if (range.message.from === range.message.to && !range.caller) {
        diagramEdgesSvg.appendChild(svgElement('rect', {
          x: x + 3,
          y: range.start + 6,
          width: Math.max(4, width - 6),
          height: Math.max(22, range.end - range.start - 12),
          class: 'activation-bar nested-inner'
        }));
      }
    });
    sequenceMessages.forEach(message => {
      const from = participants.find(item => item.id === message.from);
      const to = participants.find(item => item.id === message.to);
      if (!from || !to) return;
      const y = message.y || 155;
      const start = { x: from.x + 65, y };
      const end = { x: to.x + 65, y };
      const isSelf = from.id === to.id;
      const path = isSelf
        ? `M ${start.x} ${y} C ${start.x + 70} ${y}, ${start.x + 70} ${y + 38}, ${start.x} ${y + 38}`
        : `M ${start.x} ${y} L ${end.x} ${y}`;
      const edge = addSvgEdge('message', message.id, path, message.label, {
        async: message.type === 'async',
        returnMessage: message.type === 'return',
        self: isSelf
      });
      bindMessageLineDrag(edge.hit, message);
      const label = document.createElement('div');
      label.className = 'sequence-message-label';
      label.dataset.messageId = message.id;
      label.style.left = `${isSelf ? start.x + 16 : Math.min(start.x, end.x) + 8}px`;
      label.style.top = `${y - 27}px`;
      label.style.width = `${isSelf ? 70 : Math.max(70, Math.abs(end.x - start.x) - 16)}px`;
      label.textContent = message.label;
      label.addEventListener('click', event => {
        event.stopPropagation();
        if (suppressDiagramItemClick) return;
        selectDiagramItem('message', message.id);
      });
      label.addEventListener('pointerdown', event => {
        beginMessageVerticalDrag(event, message);
      });
      diagramItems.appendChild(label);
    });
  }
  applyDiagramSelection();
}

function updateSelectedLabel(value) {
  const selected = selectedDiagramObject();
  if (!selected) return;
  selected.label = value;
  const itemInput = diagramItems.querySelector(`[data-item-kind="${diagramSelection.kind}"][data-item-id="${diagramSelection.id}"] input, [data-item-kind="${diagramSelection.kind}"][data-item-id="${diagramSelection.id}"] textarea`);
  if (itemInput && itemInput !== document.activeElement) itemInput.value = value;
  if (diagramSelection.kind === 'class') {
    const classElement = diagramItems.querySelector(`.uml-class[data-item-id="${diagramSelection.id}"]`);
    if (classElement) renderClassEntityContents(classElement, selected);
    renderDiagramEdges();
  }
  else renderDiagramEdges();
  scheduleWorkbenchSync();
}

function beginDrag(element, item, event, horizontalOnly = false) {
  const editableParticipantHead = diagramMode === 'sequence'
    && event.currentTarget?.classList.contains('participant-head')
    && isSelected('participant', item.id);
  if (event.target.tagName === 'INPUT' && !event.target.readOnly && !editableParticipantHead) return;
  const kind = diagramMode === 'flow' ? 'node' : diagramMode === 'class' ? 'class' : 'participant';
  if (diagramMode !== 'sequence' && diagramViewport.classList.contains('connecting')) {
    if (event.ctrlKey || event.metaKey) return;
    diagramConnectStart = null;
    diagramViewport.classList.remove('connecting');
    diagramItems.querySelectorAll('.connection-source').forEach(source => source.classList.remove('connection-source'));
    updateConnectionPrompt();
  }
  event.preventDefault();
  if (!isSelected(kind, item.id)) selectDiagramItem(kind, item.id);
  const startX = event.clientX;
  const startY = event.clientY;
  const targets = diagramDragTargets(kind, item).map(target => ({
    ...target,
    element: diagramItems.querySelector(`[data-item-kind="${target.kind}"][data-item-id="${target.item.id}"]`),
    x: target.item.x,
    y: target.item.y
  }));
  let moved = false;
  const captureTarget = event.currentTarget?.setPointerCapture ? event.currentTarget : element;
  try { captureTarget.setPointerCapture(event.pointerId); } catch (_) {}
  const move = moveEvent => {
    if (Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) > 4) {
      moved = true;
      element.dataset.dragged = 'true';
    }
    const deltaX = (moveEvent.clientX - startX) / diagramZoom;
    const deltaY = (moveEvent.clientY - startY) / diagramZoom;
    targets.forEach(target => {
      if (diagramMode === 'sequence') {
        if (target.kind === 'participant') target.item.x = Math.max(8, target.x + deltaX);
        else if (target.kind === 'message') target.item.y = Math.max(130, target.y + deltaY);
      } else {
        target.item.x = Math.max(8, target.x + deltaX);
        if (!horizontalOnly) target.item.y = Math.max(8, target.y + deltaY);
      }
      if (target.element) {
        target.element.style.left = `${target.item.x}px`;
        if (diagramMode !== 'sequence' && !horizontalOnly) target.element.style.top = `${target.item.y}px`;
      }
    });
    renderDiagramEdges();
  };
  const stop = () => {
    captureTarget.removeEventListener('pointermove', move);
    captureTarget.removeEventListener('pointerup', stop);
    if (moved) setTimeout(() => { delete element.dataset.dragged; }, 0);
    if (moved) scheduleWorkbenchSync();
  };
  captureTarget.addEventListener('pointermove', move);
  captureTarget.addEventListener('pointerup', stop);
}

function handleConnectTarget(kind, id) {
  if (diagramMode !== 'sequence' && !diagramConnectStart) {
    diagramConnectStart = id;
    diagramViewport.classList.add('connecting');
    selectDiagramItem(kind, id);
    updateConnectionPrompt(2);
    renderDiagram();
    return;
  }
  if (!diagramViewport.classList.contains('connecting')) { selectDiagramItem(kind, id); return; }
  if (diagramMode !== 'sequence' && diagramConnectStart === id) {
    diagramConnectStart = null;
    diagramViewport.classList.remove('connecting');
    updateConnectionPrompt();
    renderDiagram();
    return;
  }
  if (!diagramConnectStart) {
    diagramConnectStart = id;
    selectDiagramItem(kind, id);
    updateConnectionPrompt(2);
    showDiagramToast(diagramMode === 'flow' ? '已选择起点，请选择目标节点' : diagramMode === 'class' ? '已选择起点，请选择目标类' : '已选择发送方，请选择接收方');
    return;
  }
  if (diagramMode === 'flow') {
    const exists = flowEdges.some(edge => edge.from === diagramConnectStart && edge.to === id);
    if (!exists) flowEdges.push({ id: `E${flowEdgeId++}`, from: diagramConnectStart, to: id, label: '', direction: 'forward' });
    else showDiagramToast('这两个节点已经连接');
  } else if (diagramMode === 'class') {
    const exists = classRelations.some(relation => relation.from === diagramConnectStart && relation.to === id);
    if (!exists) {
      classRelations.push({ id: `R${classRelationId++}`, from: diagramConnectStart, to: id, label: '', type: 'association' });
      layoutClassEntitiesTree();
      const instance = currentDiagramInstance();
      if (instance) instance.layoutDirection = 'tree';
    }
    else showDiagramToast('这两个类已经存在关系');
  } else {
    createSequenceMessage(diagramConnectStart, id, '消息', 'sync');
  }
  diagramConnectStart = null;
  diagramViewport.classList.remove('connecting');
  updateConnectionPrompt();
  renderDiagram();
}

function createFlowNodeElement(node) {
  const element = document.createElement('div');
  const size = flowNodeSize(node);
  element.className = `diagram-node ${node.type}${diagramConnectStart === node.id ? ' connection-source' : ''}`;
  element.dataset.itemKind = 'node';
  element.dataset.itemId = node.id;
  element.style.left = `${node.x}px`;
  element.style.top = `${node.y}px`;
  element.style.width = `${size.width}px`;
  element.style.height = `${size.height}px`;
  element.innerHTML = `<textarea aria-label="节点名称" readonly>${escapeHtml(node.label)}</textarea>`;
  const input = element.querySelector('textarea');
  input.addEventListener('input', () => { node.label = input.value; if (diagramSelection?.id === node.id) itemLabelInput.value = node.label; scheduleWorkbenchSync(); });
  element.addEventListener('pointerdown', event => beginDrag(element, node, event));
  element.addEventListener('click', event => {
    event.stopPropagation();
    if (element.dataset.dragged === 'true') return;
    if (event.ctrlKey || event.metaKey) {
      handleConnectTarget('node', node.id);
      return;
    }
    const wasConnecting = diagramViewport.classList.contains('connecting');
    diagramConnectStart = null;
    diagramViewport.classList.remove('connecting');
    updateConnectionPrompt();
    selectDiagramItem('node', node.id);
    if (wasConnecting) renderDiagram();
  });
  return element;
}

function renderClassEntityContents(element, entity) {
  const attributes = entity.attributes || [];
  const methods = entity.methods || [];
  element.innerHTML = `<div class="uml-class-name">${escapeHtml(entity.label)}</div><div class="uml-class-section${attributes.length ? '' : ' uml-class-empty'}">${attributes.length ? attributes.map(escapeHtml).join('<br>') : '属性'}</div><div class="uml-class-section${methods.length ? '' : ' uml-class-empty'}">${methods.length ? methods.map(escapeHtml).join('<br>') : '方法'}</div>`;
}

function createClassEntityElement(entity) {
  const element = document.createElement('div');
  element.className = `uml-class${diagramConnectStart === entity.id ? ' connection-source' : ''}`;
  element.dataset.itemKind = 'class';
  element.dataset.itemId = entity.id;
  element.style.left = `${entity.x}px`;
  element.style.top = `${entity.y}px`;
  renderClassEntityContents(element, entity);
  element.addEventListener('pointerdown', event => beginDrag(element, entity, event));
  element.addEventListener('click', event => {
    event.stopPropagation();
    if (element.dataset.dragged === 'true') return;
    if (event.ctrlKey || event.metaKey) { handleConnectTarget('class', entity.id); return; }
    const wasConnecting = diagramViewport.classList.contains('connecting');
    diagramConnectStart = null;
    diagramViewport.classList.remove('connecting');
    updateConnectionPrompt();
    selectDiagramItem('class', entity.id);
    if (wasConnecting) renderDiagram();
  });
  return element;
}

function createParticipantElement(participant) {
  const element = document.createElement('div');
  element.className = 'sequence-participant';
  element.dataset.itemKind = 'participant';
  element.dataset.itemId = participant.id;
  element.style.left = `${participant.x}px`;
  element.style.height = `${sequenceCanvasHeight() - 45}px`;
  element.innerHTML = `<div class="participant-head"><input aria-label="参与者名称" value="${escapeHtml(participant.label)}" /></div><div class="lifeline"></div>`;
  const input = element.querySelector('input');
  input.addEventListener('input', () => { participant.label = input.value; if (diagramSelection?.id === participant.id) itemLabelInput.value = participant.label; scheduleWorkbenchSync(); });
  element.querySelector('.participant-head').addEventListener('pointerdown', event => beginDrag(element, participant, event, true));
  element.querySelector('.participant-head').addEventListener('click', event => {
    event.stopPropagation();
    if (element.dataset.dragged === 'true') return;
    handleConnectTarget('participant', participant.id);
  });
  bindMessageCreationDrag(element.querySelector('.lifeline'), participant);
  return element;
}

function bindMessageCreationDrag(element, participant) {
  element.addEventListener('pointerdown', event => {
    if (diagramViewport.classList.contains('connecting')) return;
    const participantSelected = isSelected('participant', participant.id);
    if (participantSelected) {
      beginDrag(element.closest('.sequence-participant'), participant, event, true);
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    const startX = event.clientX;
    const startY = event.clientY;
    let moved = false;
    element.setPointerCapture(event.pointerId);
    const move = moveEvent => {
      if (Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) > 5) moved = true;
      if (moved) diagramViewport.classList.add('message-creating');
    };
    const stop = upEvent => {
      element.removeEventListener('pointermove', move);
      element.removeEventListener('pointerup', stop);
      diagramViewport.classList.remove('message-creating');
      if (!moved) {
        selectDiagramItem('participant', participant.id, { additive: upEvent.shiftKey || upEvent.ctrlKey || upEvent.metaKey });
        return;
      }
      const target = participantAtPoint(upEvent) || nearestParticipant(stagePoint(upEvent).x, 92);
      if (!target) return;
      const y = Math.max(130, stagePoint(upEvent).y);
      const type = participant.id !== target.id && sequenceMessages.some(message =>
        message.type !== 'return' && message.from === target.id && message.to === participant.id
      ) ? 'return' : 'sync';
      const label = type === 'return' ? '返回消息' : participant.id === target.id ? '自调用' : '消息';
      createSequenceMessage(participant.id, target.id, label, type, y);
    };
    element.addEventListener('pointermove', move);
    element.addEventListener('pointerup', stop);
  });
}

function renderDiagram() {
  if (diagramMode === 'sequence') normalizeSequenceParticipantSpacing();
  diagramItems.innerHTML = '';
  if (diagramMode === 'flow') flowNodes.forEach(node => diagramItems.appendChild(createFlowNodeElement(node)));
  else if (diagramMode === 'class') classEntities.forEach(entity => diagramItems.appendChild(createClassEntityElement(entity)));
  else participants.forEach(participant => diagramItems.appendChild(createParticipantElement(participant)));
  updateDiagramCanvasSize();
  updateDiagramEmpty();
  renderDiagramEdges();
  updateDiagramCommitAction();
  scheduleWorkbenchSync();
}

function addFlowNode(type) {
  ensureEditingInstance();
  const visibleX = diagramViewport.scrollLeft / diagramZoom;
  const visibleY = diagramViewport.scrollTop / diagramZoom;
  const offset = flowNodes.length * 24;
  flowNodes.push({ id: `N${flowNodeId++}`, type, label: shapeNames[type], x: visibleX + 90 + offset % 360, y: visibleY + 80 + offset % 240 });
  renderDiagram();
  selectDiagramItem('node', flowNodes.at(-1).id);
}

function copySelectedFlowNodes() {
  if (diagramMode !== 'flow') return false;
  const selectedIds = new Set(diagramSelections.filter(selection => selection.kind === 'node').map(selection => selection.id));
  if (diagramSelection?.kind === 'node') selectedIds.add(diagramSelection.id);
  const nodes = flowNodes.filter(node => selectedIds.has(node.id));
  if (!nodes.length) return false;
  const nodeIds = new Set(nodes.map(node => node.id));
  flowClipboard = {
    nodes: nodes.map(node => ({ ...node })),
    edges: flowEdges.filter(edge => nodeIds.has(edge.from) && nodeIds.has(edge.to)).map(edge => ({ ...edge }))
  };
  flowPasteSerial = 0;
  showDiagramToast(`${nodes.length} 个图形已复制`);
  return true;
}

function pasteFlowNodes() {
  if (diagramMode !== 'flow' || !flowClipboard?.nodes?.length) return false;
  ensureEditingInstance();
  flowPasteSerial += 1;
  const offset = 28 * flowPasteSerial;
  const idMap = new Map();
  const pastedNodes = flowClipboard.nodes.map(node => {
    const id = `N${flowNodeId++}`;
    idMap.set(node.id, id);
    return { ...node, id, x: Math.max(8, node.x + offset), y: Math.max(8, node.y + offset) };
  });
  const pastedEdges = flowClipboard.edges.map(edge => ({
    ...edge,
    id: `E${flowEdgeId++}`,
    from: idMap.get(edge.from),
    to: idMap.get(edge.to)
  })).filter(edge => edge.from && edge.to);
  flowNodes.push(...pastedNodes);
  flowEdges.push(...pastedEdges);
  diagramSelections = pastedNodes.map(node => ({ kind: 'node', id: node.id }));
  diagramSelection = diagramSelections.at(-1) || null;
  renderDiagram();
  applyDiagramSelection();
  scheduleWorkbenchSync();
  showDiagramToast(`${pastedNodes.length} 个图形已粘贴`);
  return true;
}

function addSequenceParticipant() {
  ensureEditingInstance();
  const visibleX = diagramViewport.scrollLeft / diagramZoom;
  participants.push({ id: `P${participantId++}`, label: `参与者 ${participants.length + 1}`, x: visibleX + 80 + participants.length * 190, y: 45 });
  renderDiagram();
  selectDiagramItem('participant', participants.at(-1).id);
}

function addClassEntity() {
  ensureEditingInstance();
  const visibleX = diagramViewport.scrollLeft / diagramZoom;
  const visibleY = diagramViewport.scrollTop / diagramZoom;
  classEntities.push({ id: `C${classEntityId++}`, label: `类 ${classEntities.length + 1}`, attributes: [], methods: [], x: visibleX + 90, y: visibleY + 80 });
  layoutClassEntitiesTree();
  const instance = currentDiagramInstance();
  if (instance) instance.layoutDirection = 'tree';
  renderDiagram();
  selectDiagramItem('class', classEntities.at(-1).id);
}

function deleteDiagramSelection() {
  const selections = diagramSelections.length ? [...diagramSelections] : diagramSelection ? [diagramSelection] : [];
  if (!selections.length) return;
  const ids = new Set(selections.map(selection => selection.id));
  if (diagramMode === 'flow') {
    const nodeIds = new Set(selections.filter(selection => selection.kind === 'node').map(selection => selection.id));
    for (let index = flowNodes.length - 1; index >= 0; index -= 1) if (nodeIds.has(flowNodes[index].id)) flowNodes.splice(index, 1);
    for (let index = flowEdges.length - 1; index >= 0; index -= 1) {
      if (ids.has(flowEdges[index].id) || nodeIds.has(flowEdges[index].from) || nodeIds.has(flowEdges[index].to)) flowEdges.splice(index, 1);
    }
  } else if (diagramMode === 'sequence') {
    const participantIds = new Set(selections.filter(selection => selection.kind === 'participant').map(selection => selection.id));
    for (let index = participants.length - 1; index >= 0; index -= 1) if (participantIds.has(participants[index].id)) participants.splice(index, 1);
    for (let index = sequenceMessages.length - 1; index >= 0; index -= 1) {
      if (ids.has(sequenceMessages[index].id) || participantIds.has(sequenceMessages[index].from) || participantIds.has(sequenceMessages[index].to)) sequenceMessages.splice(index, 1);
    }
  } else {
    const classIds = new Set(selections.filter(selection => selection.kind === 'class').map(selection => selection.id));
    for (let index = classEntities.length - 1; index >= 0; index -= 1) if (classIds.has(classEntities[index].id)) classEntities.splice(index, 1);
    for (let index = classRelations.length - 1; index >= 0; index -= 1) {
      if (ids.has(classRelations[index].id) || classIds.has(classRelations[index].from) || classIds.has(classRelations[index].to)) classRelations.splice(index, 1);
    }
    layoutClassEntitiesTree();
  }
  diagramSelection = null;
  diagramSelections = [];
  renderDiagram();
}

function switchDiagramMode(mode) {
  saveCurrentDiagramInstance();
  diagramMode = mode;
  const instance = ensureDiagramInstance(mode);
  loadDiagramInstance(instance);
  diagramSelection = null;
  diagramSelections = [];
  diagramConnectStart = null;
  diagramViewport.classList.remove('connecting');
  updateConnectionPrompt();
  document.querySelectorAll('.mode-button').forEach(button => button.classList.toggle('active', button.dataset.mode === mode));
  document.querySelector('#flowPalette').hidden = mode !== 'flow';
  document.querySelector('#sequencePalette').hidden = mode !== 'sequence';
  document.querySelector('#classPalette').hidden = mode !== 'class';
  document.querySelector('#diagramTitle').textContent = { flow: '流程图', sequence: 'UML 时序图', class: 'UML 类图' }[mode];
  renderDiagram();
  renderDiagramInstanceList();
}

function openDiagram(mode) {
  diagramInsertPosition = editor.selectionStart;
  switchDiagramMode(mode);
  diagramDialog.showModal();
  requestAnimationFrame(() => diagramViewport.focus());
}

function mermaidLabel(value) {
  return (value || '未命名').replace(/["\n\r]/g, "'").replace(/[\[\]{}]/g, '');
}

function flowMermaidSource() {
  const lines = ['flowchart TD'];
  const noteIds = [];
  flowNodes.forEach(node => {
    const label = mermaidLabel(node.label);
    const syntax = {
      terminal: `([${label}])`,
      process: `[${label}]`,
      decision: `{${label}}`,
      data: `[/${label}/]`,
      document: `@{ shape: doc, label: "${label}" }`,
      note: `["${label}"]`
    }[node.type];
    lines.push(`    ${node.id}${syntax}`);
    if (node.type === 'note') noteIds.push(node.id);
  });
  flowEdges.forEach(edge => {
    const direction = edge.direction || 'forward';
    const label = edge.label ? `|${mermaidLabel(edge.label)}|` : '';
    if (direction === 'reverse') lines.push(`    ${edge.to} -->${label} ${edge.from}`);
    else if (direction === 'both') lines.push(`    ${edge.from} <-->${label} ${edge.to}`);
    else if (direction === 'none') lines.push(`    ${edge.from} ---${label} ${edge.to}`);
    else lines.push(`    ${edge.from} -->${label} ${edge.to}`);
  });
  noteIds.forEach(id => lines.push(`    style ${id} stroke-dasharray: 5 4`));
  return lines.join('\n');
}

function sequenceMermaidSource() {
  const lines = ['sequenceDiagram'];
  participants.forEach(item => lines.push(`    participant ${item.id} as ${mermaidLabel(item.label)}`));
  const activeCalls = [];
  const orderedMessages = sequenceMessages
    .map((message, index) => ({ message, index }))
    .sort((a, b) => (a.message.y || 155) - (b.message.y || 155) || a.index - b.index)
    .map(item => item.message);
  orderedMessages.forEach(message => {
    const currentY = message.y || 155;
    for (let index = activeCalls.length - 1; index >= 0; index -= 1) {
      const call = activeCalls[index];
      if (call.from === call.to && !call.returned && currentY >= call.startY + 59 && call !== message) {
        lines.push(`    deactivate ${call.to}`);
        activeCalls.splice(index, 1);
      }
    }
    const arrow = message.type === 'async' ? '-)' : message.type === 'return' ? '-->>' : '->>';
    lines.push(`    ${message.from}${arrow}${message.to}: ${mermaidLabel(message.label)}`);
    if (message.type === 'return') {
      const callIndex = activeCalls.map(call => call.from === message.to && call.to === message.from).lastIndexOf(true);
      if (callIndex !== -1) {
        const call = activeCalls[callIndex];
        lines.push(`    deactivate ${call.to}`);
        if (call.from !== call.to) lines.push(`    deactivate ${call.from}`);
        activeCalls.splice(callIndex, 1);
      }
    } else {
      if (message.from !== message.to) {
        lines.push(`    activate ${message.from}`);
        activeCalls.push({ from: message.from, to: message.to, startY: currentY, returned: false });
      }
      lines.push(`    activate ${message.to}`);
      if (message.from === message.to) activeCalls.push({ from: message.from, to: message.to, startY: currentY, returned: false });
    }
  });
  activeCalls.slice().reverse().forEach(call => {
    lines.push(`    deactivate ${call.to}`);
    if (call.from !== call.to) lines.push(`    deactivate ${call.from}`);
  });
  return lines.join('\n');
}

function classMermaidSource() {
  const lines = ['classDiagram'];
  classEntities.forEach(entity => {
    lines.push(`    class ${entity.id}["${mermaidLabel(entity.label)}"] {`);
    (entity.attributes || []).filter(Boolean).forEach(attribute => lines.push(`        ${attribute.replace(/[\n\r{}]/g, ' ')}`));
    (entity.methods || []).filter(Boolean).forEach(method => lines.push(`        ${method.replace(/[\n\r{}]/g, ' ')}`));
    lines.push('    }');
  });
  const syntax = { association: '-->', inheritance: '<|--', aggregation: 'o--', composition: '*--', dependency: '..>' };
  classRelations.forEach(relation => {
    const label = relation.label ? ` : ${mermaidLabel(relation.label)}` : '';
    if (relation.type === 'inheritance') lines.push(`    ${relation.to} <|-- ${relation.from}${label}`);
    else lines.push(`    ${relation.from} ${syntax[relation.type] || '-->'} ${relation.to}${label}`);
  });
  return lines.join('\n');
}

function currentDiagramSource() {
  return diagramMode === 'flow' ? flowMermaidSource() : diagramMode === 'sequence' ? sequenceMermaidSource() : classMermaidSource();
}

function diagramInstanceMarkers(instance) {
  return {
    start: `<!-- spec-diagram:${diagramMode}:${instance.id} -->`,
    end: `<!-- /spec-diagram:${diagramMode}:${instance.id} -->`
  };
}

function diagramMarkdownBlock(instance, source) {
  const markers = diagramInstanceMarkers(instance);
  return `${markers.start}\n\`\`\`mermaid\n${source}\n\`\`\`\n${markers.end}`;
}

function findMarkedDiagramRange(instance) {
  const markers = diagramInstanceMarkers(instance);
  const start = editor.value.indexOf(markers.start);
  if (start < 0) return null;
  const endMarker = editor.value.indexOf(markers.end, start + markers.start.length);
  if (endMarker < 0) return null;
  return { start, end: endMarker + markers.end.length };
}

function legacyDiagramRange(instance, source) {
  const previousSource = instance.lastInsertedSource || source;
  const fence = `\`\`\`mermaid\n${previousSource}\n\`\`\``;
  const start = editor.value.indexOf(fence);
  return start < 0 ? null : { start, end: start + fence.length };
}

function currentDiagramBinding() {
  const instance = currentDiagramInstance();
  if (!instance) return null;
  const source = currentDiagramSource();
  return findMarkedDiagramRange(instance) || legacyDiagramRange(instance, source);
}

function updateDiagramCommitAction() {
  const label = document.querySelector('#insertDiagramLabel');
  if (label) label.textContent = currentDiagramBinding() ? '更新 Markdown' : '插入 Markdown';
}

function insertDiagramMarkdown() {
  if (activeItems().length === 0) { showToast({ flow: '请先添加节点', sequence: '请先添加参与者', class: '请先添加类' }[diagramMode]); return; }
  ensureEditingInstance();
  saveCurrentDiagramInstance();
  const instance = currentDiagramInstance();
  const source = currentDiagramSource();
  const markdown = diagramMarkdownBlock(instance, source);
  const existing = findMarkedDiagramRange(instance) || legacyDiagramRange(instance, source);
  if (existing) {
    editor.setRangeText(markdown, existing.start, existing.end, 'end');
  } else {
    const needsBreak = diagramInsertPosition > 0 && editor.value[diagramInsertPosition - 1] !== '\n';
    editor.setRangeText(`${needsBreak ? '\n\n' : ''}${markdown}\n\n`, diagramInsertPosition, diagramInsertPosition, 'end');
  }
  instance.lastInsertedSource = source;
  editor.focus();
  render(editor.value);
  scheduleWorkbenchSync();
  diagramDialog.close();
  showToast(existing ? '图表已更新' : ({ flow: '流程图已插入', sequence: 'UML 时序图已插入', class: 'UML 类图已插入' }[diagramMode]));
}

document.querySelectorAll('[data-diagram]').forEach(button => button.addEventListener('click', () => openDiagram(button.dataset.diagram)));
document.querySelectorAll('[data-shape]').forEach(button => button.addEventListener('click', () => addFlowNode(button.dataset.shape)));
document.querySelectorAll('.mode-button').forEach(button => button.addEventListener('click', () => switchDiagramMode(button.dataset.mode)));
document.querySelector('#addDiagramInstance').addEventListener('click', addDiagramInstance);
document.querySelector('#diagramInstanceList').addEventListener('click', event => {
  const deleteButton = event.target.closest('[data-delete-instance]');
  if (deleteButton) { deleteDiagramInstance(deleteButton.dataset.deleteInstance); return; }
  const selectButton = event.target.closest('[data-instance-id]');
  if (selectButton) selectDiagramInstance(selectButton.dataset.instanceId);
});
document.querySelector('#diagramInstanceList').addEventListener('dblclick', event => {
  const button = event.target.closest('[data-instance-id]');
  if (button) renameDiagramInstance(button.dataset.instanceId);
});
document.querySelector('#addParticipant').addEventListener('click', addSequenceParticipant);
document.querySelector('#addClassEntity').addEventListener('click', addClassEntity);
document.querySelector('#deleteDiagramItem').addEventListener('click', deleteDiagramSelection);
document.querySelector('#diagramZoomOut').addEventListener('click', () => setDiagramZoom(diagramZoom - .25));
document.querySelector('#diagramZoomIn').addEventListener('click', () => setDiagramZoom(diagramZoom + .25));
document.querySelector('#diagramZoomValue').addEventListener('click', () => setDiagramZoom(1));
document.querySelector('#closeDiagram').addEventListener('click', () => diagramDialog.close());
document.querySelector('#insertDiagram').addEventListener('click', insertDiagramMarkdown);
document.querySelector('#closeInspector').addEventListener('click', () => selectDiagramItem(null, null));
flowEdgeActions?.addEventListener('click', event => {
  const directionButton = event.target.closest('[data-flow-edge-direction]');
  if (directionButton) {
    event.stopPropagation();
    const selected = selectedDiagramObject();
    if (diagramMode === 'flow' && diagramSelection?.kind === 'edge' && selected) {
      selected.direction = directionButton.dataset.flowEdgeDirection;
      renderDiagramEdges();
      scheduleWorkbenchSync();
    }
    return;
  }
  if (event.target.closest('#deleteFlowEdge')) {
    event.stopPropagation();
    deleteDiagramSelection();
  }
});
diagramViewport.addEventListener('pointerdown', beginSelectionBox, true);
diagramViewport.addEventListener('click', event => {
  if (suppressCanvasClick) {
    suppressCanvasClick = false;
    return;
  }
  if (event.target !== diagramViewport && event.target !== diagramStage && event.target !== diagramItems) return;
  diagramConnectStart = null;
  diagramViewport.classList.remove('connecting');
  updateConnectionPrompt();
  selectDiagramItem(null, null);
  if (diagramMode !== 'sequence') renderDiagram();
});
diagramItems.addEventListener('click', event => {
  if (!diagramViewport.classList.contains('connecting')) return;
  if (diagramMode !== 'sequence' && !event.ctrlKey && !event.metaKey) return;
  const target = diagramMode === 'flow' ? event.target.closest('.diagram-node') : diagramMode === 'class' ? event.target.closest('.uml-class') : event.target.closest('.sequence-participant');
  if (!target) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  handleConnectTarget(diagramMode === 'flow' ? 'node' : diagramMode === 'class' ? 'class' : 'participant', target.dataset.itemId);
}, true);
diagramEdgesSvg.addEventListener('click', event => { if (event.target === diagramEdgesSvg) selectDiagramItem(null, null); });
diagramViewport.addEventListener('wheel', event => { if (!event.ctrlKey && !event.metaKey) return; event.preventDefault(); setDiagramZoom(diagramZoom + (event.deltaY < 0 ? .25 : -.25)); }, { passive: false });
itemLabelInput.addEventListener('input', () => updateSelectedLabel(itemLabelInput.value));
document.querySelector('#messageTypeInput').addEventListener('change', event => { const selected = selectedDiagramObject(); if (diagramSelection?.kind === 'message' && selected) { selected.type = event.target.value; renderDiagramEdges(); scheduleWorkbenchSync(); } });
document.querySelector('#edgeDirectionInput').addEventListener('change', event => { const selected = selectedDiagramObject(); if (diagramSelection?.kind === 'edge' && selected) { selected.direction = event.target.value; renderDiagramEdges(); updateDiagramCommitAction(); scheduleWorkbenchSync(); } });
document.querySelector('#classAttributesInput').addEventListener('input', event => { const selected = selectedDiagramObject(); if (diagramSelection?.kind === 'class' && selected) { selected.attributes = event.target.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean); const classElement = diagramItems.querySelector(`.uml-class[data-item-id="${selected.id}"]`); if (classElement) renderClassEntityContents(classElement, selected); renderDiagramEdges(); scheduleWorkbenchSync(); } });
document.querySelector('#classMethodsInput').addEventListener('input', event => { const selected = selectedDiagramObject(); if (diagramSelection?.kind === 'class' && selected) { selected.methods = event.target.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean); const classElement = diagramItems.querySelector(`.uml-class[data-item-id="${selected.id}"]`); if (classElement) renderClassEntityContents(classElement, selected); renderDiagramEdges(); scheduleWorkbenchSync(); } });
document.querySelector('#classRelationTypeInput').addEventListener('change', event => { const selected = selectedDiagramObject(); if (diagramSelection?.kind === 'relation' && selected) { selected.type = event.target.value; layoutClassEntitiesTree(); const instance = currentDiagramInstance(); if (instance) instance.layoutDirection = 'tree'; renderDiagram(); selectDiagramItem('relation', selected.id); updateDiagramCommitAction(); scheduleWorkbenchSync(); } });
diagramDialog.addEventListener('cancel', () => { diagramConnectStart = null; diagramViewport.classList.remove('connecting'); updateConnectionPrompt(); });
diagramDialog.addEventListener('keydown', event => {
  const editing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName);
  if ((event.key === 'Delete' || event.key === 'Backspace') && diagramSelection && !editing) { event.preventDefault(); deleteDiagramSelection(); }
});
setDiagramZoom(1);

editor.addEventListener('input', () => {
  if (remoteStreamActive) return;
  updateDocumentMeta(editor.value);
  clearTimeout(editor.renderDebounce);
  editor.renderDebounce = setTimeout(() => render(editor.value), 180);
  scheduleWorkbenchSync();
});
const tablePicker = document.querySelector('#tablePicker');
const tableButton = document.querySelector('[data-insert="table"]');
const tableRowsInput = document.querySelector('#tableRows');
const tableColumnsInput = document.querySelector('#tableColumns');
const tableSizeSummary = document.querySelector('#tableSizeSummary');

function tableSizeValue(input) {
  return Math.min(30, Math.max(1, Number.parseInt(input.value, 10) || 1));
}

function updateTableSizeSummary() {
  tableSizeSummary.textContent = `${tableSizeValue(tableRowsInput)} 行 × ${tableSizeValue(tableColumnsInput)} 列`;
}

function closeTablePicker() {
  tablePicker.hidden = true;
}

function openTablePicker() {
  tablePicker.hidden = false;
  const buttonRect = tableButton.getBoundingClientRect();
  const pickerRect = tablePicker.getBoundingClientRect();
  tablePicker.style.left = `${Math.max(12, Math.min(buttonRect.left, window.innerWidth - pickerRect.width - 12))}px`;
  tablePicker.style.top = `${buttonRect.bottom + 6}px`;
  updateTableSizeSummary();
  tableRowsInput.focus();
  tableRowsInput.select();
}

function insertSelectedTable() {
  const rows = tableSizeValue(tableRowsInput);
  const columns = tableSizeValue(tableColumnsInput);
  tableRowsInput.value = String(rows);
  tableColumnsInput.value = String(columns);
  closeTablePicker();
  insertMarkdown('table', { rows, columns });
}

document.querySelectorAll('[data-insert]').forEach(button => button.addEventListener('click', () => {
  if (button.dataset.insert === 'table') openTablePicker();
  else insertMarkdown(button.dataset.insert);
}));
[tableRowsInput, tableColumnsInput].forEach(input => {
  input.addEventListener('input', updateTableSizeSummary);
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); insertSelectedTable(); }
    if (event.key === 'Escape') { event.preventDefault(); closeTablePicker(); tableButton.focus(); }
  });
});
document.querySelector('#insertTable').addEventListener('click', insertSelectedTable);
document.addEventListener('pointerdown', event => {
  if (!tablePicker.hidden && !tablePicker.contains(event.target) && !tableButton.contains(event.target)) closeTablePicker();
  if (specContextMenu && !specContextMenu.contains(event.target)) closeSpecContextMenu();
});
window.addEventListener('resize', closeTablePicker);
window.addEventListener('resize', () => window.requestAnimationFrame(resizePreviewDiagrams));
document.querySelector('#streamBtn').addEventListener('click', streamRender);
document.querySelector('#exportBtn').addEventListener('click', downloadMarkdown);
document.querySelector('#undoBtn').addEventListener('click', undoWorkbench);
document.querySelector('#redoBtn').addEventListener('click', redoWorkbench);
document.querySelector('#saveBtn').addEventListener('click', saveWorkbench);
document.querySelector('#newSpecDocument')?.addEventListener('click', createSpecDocument);
document.querySelector('#newSpecDirectory')?.addEventListener('click', createSpecDirectory);
saveSpecButton?.addEventListener('click', async () => {
  const saved = await saveCurrentSpec(true);
  showToast(saved ? '需求文档已保存到 specs/' : '保存需求文档失败');
});
const previewFullscreenButton = document.querySelector('#previewFullscreen');
function setPreviewFullscreen(enabled) {
  document.body.classList.toggle('preview-focus', enabled);
  window.requestAnimationFrame(resizePreviewDiagrams);
  const label = enabled ? '退出独占屏幕' : '独占屏幕预览';
  previewFullscreenButton.title = label;
  previewFullscreenButton.setAttribute('aria-label', label);
  previewFullscreenButton.setAttribute('aria-pressed', String(enabled));
  previewFullscreenButton.innerHTML = `<i data-lucide="${enabled ? 'minimize-2' : 'maximize-2'}"></i>`;
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.7 } });
  if (!enabled) previewFullscreenButton.focus({ preventScroll: true });
}
previewFullscreenButton.addEventListener('click', () => setPreviewFullscreen(!document.body.classList.contains('preview-focus')));
document.addEventListener('keydown', event => {
  if (!event.metaKey && !event.ctrlKey) return;
  const key = event.key.toLowerCase();
  const activeElement = document.activeElement;
  const editingField = /^(INPUT|SELECT|TEXTAREA)$/.test(activeElement?.tagName) && !activeElement.readOnly;
  if (diagramDialog.open && diagramMode === 'flow' && !editingField) {
    if (key === 'c' && copySelectedFlowNodes()) {
      event.preventDefault();
      return;
    }
    if (key === 'v' && pasteFlowNodes()) {
      event.preventDefault();
      return;
    }
  }
  if (key === 's') {
    event.preventDefault();
    if (currentSpecPath) {
      saveCurrentSpec(true).then(saved => showToast(saved ? '需求文档已保存' : '保存需求文档失败'));
    } else {
      saveWorkbench();
    }
  } else if (key === 'z') {
    event.preventDefault();
    if (event.shiftKey) redoWorkbench();
    else undoWorkbench();
  } else if (key === 'y') {
    event.preventDefault();
    redoWorkbench();
  }
});
document.addEventListener('keydown', event => { if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') streamRender(); });
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && document.body.classList.contains('preview-focus')) {
    event.preventDefault();
    setPreviewFullscreen(false);
  }
});

const dialog = document.querySelector('#mcpDialog');
document.querySelector('#mcpInfoBtn').addEventListener('click', () => dialog.showModal());
document.querySelector('#closeDialog').addEventListener('click', () => dialog.close());
document.querySelector('#closeDialog2').addEventListener('click', () => dialog.close());
document.querySelector('#copyEndpoint').addEventListener('click', () => copyText('http://127.0.0.1:8765/mcp', 'MCP 地址已复制'));
document.querySelector('#copySnippet').addEventListener('click', () => copyText(JSON.stringify({ name: 'render_requirement_doc', arguments: { title: '需求标题', summary: '需求摘要', mermaid: 'flowchart TD\n A[开始] --> B[结束]', criteria: ['验收标准'] } }, null, 2), '调用示例已复制'));

window.addEventListener('mermaid-ready', () => render(editor.value));
if (window.lucide) lucide.createIcons();
render('');
if (window.mermaid) render(editor.value);
connectAgentStream();
loadSpecTree();
setSpecStatus();
