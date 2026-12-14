// ---------------------------------------------------------------- plan review
//
// When an agent's screen names a plan file -- `~/.claude/plans/<name>.md`, or any backticked
// `*.md` -- a bar offers to review it. The plan opens in the file viewer (read_file) as one row per
// line; tapping a row attaches a comment to it, and "Add to reply" turns the comments into one
// line in the reply box, sent with the ordinary send button (which already knows how to answer a
// plan-approval prompt). One line, because the box is single-line and a newline would submit.

const PLAN_PATH_RE = /((?:~|\/[\w.@-]+(?:\/[\w.@-]+)*)\/\.claude\/plans\/[\w.-]+\.md)|`([^`\s]+\.md)`/g;
const PLAN_SCAN_LINES = 60;
const planByPane = {};
let planReview = null;  // {path, lines, comments: Map(index -> text)} while reviewing

// The last plan path on the bottom of the screen, or null.
function detectPlan(content) {
  const tail = String(content || '').split('\n').slice(-PLAN_SCAN_LINES).join('\n');
  let found = null;
  for (const m of tail.matchAll(PLAN_PATH_RE)) found = m[1] || m[2];
  return found;
}

function notePlan(paneId, content) {
  const path = detectPlan(content);
  if (path) planByPane[paneId] = path;
  else delete planByPane[paneId];
  if (paneId === activePane) updatePlanBar();
}

function updatePlanBar() {
  const bar = document.getElementById('planBar');
  const path = activePane && planByPane[activePane];
  bar.hidden = !path;
  if (path) document.getElementById('planName').textContent = path.split('/').pop();
}

function openPlanReview() {
  const path = activePane && planByPane[activePane];
  if (!path) return;
  planReview = {path, lines: [], comments: new Map()};
  openFileViewer(path);
}

// Called by the file viewer once the plan's text is in. Returns true when it took over the body.
function renderPlanReview(content) {
  if (!planReview) return false;
  planReview.lines = String(content).split('\n');
  const box = document.getElementById('fileReview');
  const out = document.createDocumentFragment();
  planReview.lines.forEach((line, i) => out.appendChild(planLineNode(line, i)));
  box.replaceChildren(out);
  box.hidden = false;
  document.getElementById('fileBody').hidden = true;
  updatePlanSend();
  return true;
}

function planLineNode(line, i) {
  const row = document.createElement('div');
  row.className = 'plan-line' + (/^#{1,6}\s/.test(line) ? ' plan-heading' : '');
  row.dataset.line = String(i);
  const text = document.createElement('div');
  text.className = 'plan-text';
  text.textContent = line || ' ';
  row.appendChild(text);
  text.addEventListener('click', () => togglePlanComment(row, i));
  return row;
}

function togglePlanComment(row, i) {
  let input = row.querySelector('.plan-comment');
  if (input) { input.focus(); return; }
  input = document.createElement('input');
  input.type = 'text';
  input.className = 'plan-comment';
  input.placeholder = 'Comment on this line…';
  input.setAttribute('aria-label', `Comment on line ${i + 1}`);
  input.value = planReview.comments.get(i) || '';
  input.addEventListener('input', () => {
    const v = input.value.trim();
    if (v) planReview.comments.set(i, v); else planReview.comments.delete(i);
    row.classList.toggle('commented', !!v);
    updatePlanSend();
  });
  row.appendChild(input);
  input.focus();
}

function updatePlanSend() {
  const btn = document.getElementById('planSend');
  const n = planReview ? planReview.comments.size : 0;
  btn.hidden = !planReview;
  btn.disabled = !n;
  btn.textContent = n ? `Add ${n} comment${n === 1 ? '' : 's'} to reply` : 'Tap a line to comment';
}

function planFeedbackText() {
  const name = planReview.path.split('/').pop();
  const parts = [...planReview.comments.entries()].sort((a, b) => a[0] - b[0]).map(([i, c]) => {
    const line = (planReview.lines[i] || '').trim().replace(/\s+/g, ' ');
    const quote = line.length > 50 ? line.slice(0, 49) + '…' : line;
    return `(line ${i + 1}${quote ? ` "${quote}"` : ''}) ${c}`;
  });
  return `Plan feedback on ${name}: ${parts.join('; ')}`;
}

function addPlanCommentsToReply() {
  if (!planReview || !planReview.comments.size) return;
  const input = document.getElementById('termInput');
  const text = planFeedbackText();
  input.value = input.value ? `${input.value} ${text}` : text;
  input.dispatchEvent(new Event('input'));
  planReview = null;
  closeFileViewer();
  input.focus();
}

// Leaving review: the viewer is shared with plain file viewing.
function endPlanReview() {
  planReview = null;
  document.getElementById('fileReview').hidden = true;
  document.getElementById('planSend').hidden = true;
}
