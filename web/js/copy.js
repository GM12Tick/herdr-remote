// ---------------------------------------------------------------- copy + file viewer
//
// Getting text out of the app onto the reader's clipboard: a code block or message in the history,
// or a whole file an agent wrote (an .sql to run by hand, a plan), fetched with `read_file`.

// navigator.clipboard needs a secure context (https, or localhost); a relay opened over plain http
// on a LAN address has none, so fall back to the selection + execCommand route there.
async function copyText(text) {
  text = String(text ?? '');
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (e) { /* fall through to the legacy route */ }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none';
  document.body.appendChild(area);
  area.select();
  area.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  area.remove();
  return ok;
}

// A small button that copies what getText() returns and says so for a moment.
function copyButton(getText, label = 'Copy') {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'copy-btn';
  btn.textContent = label;
  btn.setAttribute('aria-label', label);
  btn.addEventListener('click', async (e) => {
    e.preventDefault();
    e.stopPropagation();  // a copy inside <summary> must not also toggle the <details>
    const ok = await copyText(getText());
    btn.textContent = ok ? 'Copied' : 'Copy failed';
    if (window.cue) cue(ok ? 'success' : 'error');
    setTimeout(() => { btn.textContent = label; }, 1500);
  });
  return btn;
}

// ---- file viewer

const FILE_TOOLS = new Set(['Write', 'Edit', 'MultiEdit', 'Read', 'NotebookEdit']);
let fileView = {path: '', content: '', busy: false};

function openFileViewer(path) {
  if (typeof planReview !== 'undefined' && planReview && planReview.path !== path) endPlanReview();
  document.getElementById('fileSheet').style.display = '';
  navPush('file', hideFileViewer);
  const input = document.getElementById('filePath');
  const list = document.getElementById('filePathList');
  list.replaceChildren(...recentFilePaths().map(p => new Option(p)));
  if (path) { input.value = path; requestFile(path); }
  else { fileShow(null); input.focus(); }
}
function closeFileViewer() { navClose('file', hideFileViewer); }
function hideFileViewer() {
  document.getElementById('fileSheet').style.display = 'none';
  if (typeof endPlanReview === 'function') endPlanReview();
}

// Files this conversation touched, newest first, from whatever history is loaded.
function recentFilePaths() {
  const turns = (typeof history_ !== 'undefined' && history_.turns) || [];
  const seen = new Set();
  const out = [];
  for (let i = turns.length - 1; i >= 0; i -= 1) {
    const t = turns[i];
    if (t.role === 'tool' && FILE_TOOLS.has(t.tool) && t.target && !seen.has(t.target)) {
      seen.add(t.target);
      out.push(t.target);
    }
  }
  return out.slice(0, 30);
}

function requestFile(path) {
  path = String(path || document.getElementById('filePath').value || '').trim();
  if (!path || !activePane || !ws || ws.readyState !== 1) return;
  if (typeof planReview !== 'undefined' && planReview && planReview.path !== path) endPlanReview();
  document.getElementById('fileReview').hidden = true;
  fileView = {path, content: '', busy: true};
  fileShow('Loading…');
  ws.send(JSON.stringify({type: 'read_file', pane_id: activePane, path}));
}

function fileShow(note, isError) {
  const status = document.getElementById('fileStatus');
  status.textContent = note || '';
  status.classList.toggle('qa-error', !!isError);
  const body = document.getElementById('fileBody');
  body.textContent = fileView.content;
  body.hidden = !fileView.content;
  document.getElementById('fileCopy').disabled = !fileView.content;
}

function handleFileMessage(msg) {
  if (msg.type !== 'file_content') return false;
  if (!fileView.busy || msg.pane_id !== activePane) return true;
  fileView.busy = false;
  if (!msg.ok) {
    fileView.content = '';
    fileShow('Cannot open: ' + (msg.error || 'unknown error'), true);
    return true;
  }
  fileView = {path: msg.path, content: msg.content || '', busy: false};
  document.getElementById('filePath').value = msg.path;
  const kb = msg.size >= 1024 ? `${Math.round(msg.size / 1024)} KB` : `${msg.size} bytes`;
  fileShow(`${kb}${msg.content ? '' : ' (empty file)'}`);
  if (typeof renderPlanReview === 'function') renderPlanReview(fileView.content);
  return true;
}

async function copyFile() {
  const btn = document.getElementById('fileCopy');
  const ok = await copyText(fileView.content);
  btn.textContent = ok ? 'Copied' : 'Copy failed';
  if (window.cue) cue(ok ? 'success' : 'error');
  setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
}
