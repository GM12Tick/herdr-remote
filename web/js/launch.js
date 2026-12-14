// ---------------------------------------------------------------- new session ('+')
//
// The relay advertises what may be started (`agent_commands`, names only) and where
// (`agent_roots`, plus `agent_dirs` one level under them) on its connect snapshot. Without that
// advert -- an older relay, the demo worker -- the '+' button stays hidden. The relay re-checks
// everything; the sheet only offers what it was told.

let launchAdvert = null;   // {commands, roots, dirs} from the last snapshot that carried it
let launchPending = null;  // {pane_id, until}: a started pane to open once a snapshot lists it
let launchBusy = false;
const LAUNCH_OPEN_WAIT_MS = 30000;

function noteLaunchAdvert(msg) {
  if (!Array.isArray(msg.agent_commands)) return;
  launchAdvert = msg.agent_commands.length ? {
    commands: msg.agent_commands,
    roots: Array.isArray(msg.agent_roots) ? msg.agent_roots : [],
    dirs: Array.isArray(msg.agent_dirs) ? msg.agent_dirs : [],
  } : null;
  document.getElementById('launchBtn').hidden = !launchAdvert;
}

// Directories to offer: where agents already run first (most likely wanted), then the rest.
function launchDirChoices() {
  const seen = new Set();
  const out = [];
  const add = d => { if (d && !seen.has(d)) { seen.add(d); out.push(d); } };
  agents.forEach(a => add(a.cwd));
  (launchAdvert?.dirs || []).forEach(add);
  (launchAdvert?.roots || []).forEach(add);
  return out;
}

function openLaunchSheet() {
  if (!launchAdvert) return;
  const agentSel = document.getElementById('launchAgent');
  agentSel.replaceChildren(...launchAdvert.commands.map(name => new Option(name, name)));
  const list = document.getElementById('launchDirList');
  list.replaceChildren(...launchDirChoices().map(d => new Option(d)));
  const dir = document.getElementById('launchDir');
  if (!dir.value) dir.value = launchDirChoices()[0] || '';
  launchStatus('');
  document.getElementById('launchSheet').style.display = '';
  navPush('launch', hideLaunchSheet);
}
function closeLaunchSheet() { navClose('launch', hideLaunchSheet); }
function hideLaunchSheet() { document.getElementById('launchSheet').style.display = 'none'; }

function launchStatus(text, isError) {
  const el = document.getElementById('launchStatus');
  el.textContent = text;
  el.classList.toggle('qa-error', !!isError);
}

function submitLaunch() {
  if (launchBusy || !ws || ws.readyState !== 1) return;
  const cwd = document.getElementById('launchDir').value.trim();
  if (!cwd) { launchStatus('Pick a folder.', true); return; }
  launchBusy = true;
  document.getElementById('launchGo').disabled = true;
  launchStatus('Starting…');
  ws.send(JSON.stringify({
    type: 'start_agent',
    agent: document.getElementById('launchAgent').value,
    cwd,
    label: document.getElementById('launchLabel').value.trim(),
  }));
}

// Returns true when the message was this module's to handle.
function handleLaunchMessage(msg) {
  if (msg.type !== 'agent_started') return false;
  launchBusy = false;
  document.getElementById('launchGo').disabled = false;
  if (!msg.ok) { launchStatus('Could not start: ' + (msg.error || 'unknown error'), true); return true; }
  document.getElementById('launchLabel').value = '';
  closeLaunchSheet();
  if (window.cue) cue('page');
  launchPending = {pane_id: msg.pane_id, until: Date.now() + LAUNCH_OPEN_WAIT_MS};
  openLaunchedPane();
  return true;
}

// The new pane is a shell until herdr notices the agent in it, so it may take a snapshot or two
// to be listed. Open it then; give up quietly after LAUNCH_OPEN_WAIT_MS.
function openLaunchedPane() {
  const p = launchPending;
  if (!p) return;
  if (Date.now() > p.until) { launchPending = null; return; }
  if (agents.some(a => a.pane_id === p.pane_id) || shellPane(p.pane_id)) {
    launchPending = null;
    openTerminal(p.pane_id);
  }
}
