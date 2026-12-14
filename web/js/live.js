// ---------------------------------------------------------------- live history
//
// While the history panel is open it asks for the newest turns every HISTORY_LIVE_MS. A reader at
// the bottom sees them arrive; a reader scrolled up keeps their place, and the new turns wait in
// `historyHeld` behind a '↓ N new' pill until they tap it or scroll down.
//
// Live replies and page replies are both `history` messages, and the relay answers a socket's
// requests in order, so each request records what it was (per pane) and the reply takes the
// oldest record for its pane. A record that never got its reply -- the relay refused the request
// -- expires instead of mislabelling every reply after it.

const HISTORY_LIVE_MS = 5000;
const HISTORY_LIVE_LIMIT = 50;
const HISTORY_EXPECT_TTL_MS = 30000;
let historyExpect = [];     // [{kind: 'page'|'live', pane, at}]
let historyHeld = [];       // new turns waiting for a reader who scrolled up
let historyLiveTimer = null;

function expectHistory(kind) {
  const now = Date.now();
  historyExpect = historyExpect.filter(e => now - e.at < HISTORY_EXPECT_TTL_MS);
  historyExpect.push({kind, pane: activePane, at: now});
}

function takeHistoryExpect(pane) {
  const i = historyExpect.findIndex(e => e.pane === pane);
  return i < 0 ? 'page' : historyExpect.splice(i, 1)[0].kind;
}

function routeHistory(msg) {
  const kind = takeHistoryExpect(msg.pane_id);
  if (msg.pane_id !== activePane) return;
  if (kind === 'live') mergeLiveHistory(msg); else receiveHistory(msg);
}

function startHistoryLive() {
  stopHistoryLive();
  historyLiveTimer = setInterval(pollHistoryLive, HISTORY_LIVE_MS);
}

function stopHistoryLive() {
  clearInterval(historyLiveTimer);
  historyLiveTimer = null;
  resetHeldHistory();
}

function resetHeldHistory() {
  historyHeld = [];
  updateHistoryPill();
}

function pollHistoryLive() {
  if (document.getElementById('termHistory').style.display === 'none') { stopHistoryLive(); return; }
  if (!ws || ws.readyState !== WebSocket.OPEN || !activePane) return;
  if (history_.loading || history_.unavailable || !history_.turns.length) return;
  const now = Date.now();
  if (historyExpect.some(e => e.pane === activePane && now - e.at < HISTORY_EXPECT_TTL_MS)) return;
  expectHistory('live');
  ws.send(JSON.stringify({type: 'get_history', pane_id: activePane, limit: HISTORY_LIVE_LIMIT,
                          include_tools: history_.tools}));
}

function historyAtBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 60;
}

function mergeLiveHistory(msg) {
  // Appending at the end is independent of an older page loading at the front; only a panel
  // reloading from empty (Tools toggled, which also changes what a page holds) skips it.
  if (msg.unavailable || !history_.turns.length) return;
  const incoming = (msg.messages || []).filter(Boolean);
  const shown = new Map(history_.turns.map((t, i) => [t.uuid, i]));
  const held = new Map(historyHeld.map((t, i) => [t.uuid, i]));
  let changed = false;
  const fresh = [];
  for (const turn of incoming) {
    if (shown.has(turn.uuid)) {
      // A turn can still change after it first appears (a tool call gets its result).
      const i = shown.get(turn.uuid);
      if (JSON.stringify(history_.turns[i]) !== JSON.stringify(turn)) { history_.turns[i] = turn; changed = true; }
    } else if (held.has(turn.uuid)) {
      historyHeld[held.get(turn.uuid)] = turn;
    } else {
      fresh.push(turn);
    }
  }
  if (msg.total) history_.total = msg.total;
  const el = document.getElementById('historyContent');
  if (fresh.length && !historyHeld.length && historyAtBottom(el)) {
    history_.turns = history_.turns.concat(fresh);
    renderHistory();
    el.scrollTop = el.scrollHeight;
  } else {
    historyHeld = historyHeld.concat(fresh);
    if (changed) {
      const top = el.scrollTop;
      renderHistory();
      el.scrollTop = top;
    }
  }
  updateHistoryPill();
}

function showHeldHistory() {
  const el = document.getElementById('historyContent');
  if (historyHeld.length) {
    history_.turns = history_.turns.concat(historyHeld);
    historyHeld = [];
    renderHistory();
  }
  el.scrollTop = el.scrollHeight;
  updateHistoryPill();
}

function updateHistoryPill() {
  const pill = document.getElementById('histNewPill');
  if (!pill) return;
  const n = historyHeld.length;
  pill.hidden = !n;
  pill.textContent = `↓ ${n} new turn${n === 1 ? '' : 's'}`;
}
