"""Tests for the live history panel in web/: new turns arrive while it is open, a reader scrolled up keeps
their place behind a pill, and live and page replies are told apart.

Skipped, not failed, when playwright or a chromium build is missing.
"""
import base64
import json
import os
from pathlib import Path
import unittest


PAGE = (Path(__file__).resolve().parents[1] / "web" / "index.html").as_uri()

CHROME_CANDIDATES = [
    os.environ.get("HERDR_TEST_CHROME", ""),
    os.path.expanduser("~/.cache/ms-playwright/chromium-1223/chrome-linux64/chrome"),
    "/usr/bin/chromium",
    "/usr/bin/google-chrome",
]

PHONE = {"width": 390, "height": 844}
NARROW = {"width": 320, "height": 640}

RELAY = "ws://relay-a.test:8375"
OTHER_RELAY = "ws://relay-b.test:8375"
MAX_BYTES = 20 * 1024 * 1024
CHUNK = 256 * 1024
PATH = "/u/.cache/herdr-remote/uploads/s-0123456789abcdef/a3f9c0de-shot.png"


def _chrome():
    for path in CHROME_CANDIDATES:
        if path and os.path.exists(path):
            return path
    return None


try:  # pragma: no cover - environment probe
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


# One browser for the file, one playwright for the process -- see test_web_keys.py.
_shared = {}


def setUpModule():  # noqa: N802 - unittest's own name
    if sync_playwright is None or _chrome() is None:
        return
    _shared["playwright"] = sync_playwright().start()
    _shared["browser"] = _shared["playwright"].chromium.launch(executable_path=_chrome())


def tearDownModule():  # noqa: N802 - unittest's own name
    if "browser" in _shared:
        _shared["browser"].close()
        _shared["playwright"].stop()
    _shared.clear()


FAKE_SOCKET = """
window.__sockets = [];
class FakeSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.onopen = this.onclose = this.onerror = this.onmessage = null;
    window.__sockets.push(this);
  }
  send(data) { this.sent.push(data); }
  close() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    setTimeout(() => { if (this.onclose) this.onclose({}); }, 0);
  }
}
FakeSocket.CONNECTING = 0; FakeSocket.OPEN = 1; FakeSocket.CLOSING = 2; FakeSocket.CLOSED = 3;
window.WebSocket = FakeSocket;

window.__sock = i => window.__sockets[i];
window.__open = i => { const s = window.__sockets[i]; s.readyState = 1; if (s.onopen) s.onopen({}); };
window.__drop = i => { const s = window.__sockets[i]; s.readyState = 3; if (s.onclose) s.onclose({}); };
window.__msg = (i, payload) => {
  const s = window.__sockets[i];
  if (s.onmessage) s.onmessage({data: JSON.stringify(payload)});
};
window.__uploadsOn = i => window.__sockets[i].sent.map(m => JSON.parse(m))
  .filter(m => m.type.startsWith('upload_'));
window.__uploads = () => window.__uploadsOn(window.__sockets.length - 1);
"""

SEED = (
    "localStorage.setItem('herdr_relay_url', %s);\n"
    "localStorage.removeItem('herdr_relay_token');\n"
    "localStorage.setItem('herdr_sessions', %s);\n"
) % (json.dumps(RELAY), json.dumps(json.dumps([{"name": "A", "url": RELAY}])))







def turns(a, b):
    return [{"uuid": f"u{i}", "role": "assistant" if i % 2 else "user",
             "text": f"turn {i} " + "words " * 40} for i in range(a, b)]


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
@unittest.skipIf(_chrome() is None, "no chromium build available")
class WebLiveHistoryTests(unittest.TestCase):
    def setUp(self):
        self.page = _shared["browser"].new_page(viewport=PHONE)
        self.page.set_default_timeout(5000)
        self.page.add_init_script(SEED)
        self.page.add_init_script(FAKE_SOCKET)
        self.page.goto(PAGE)
        self.page.wait_for_function("() => window.__sockets.length === 1")
        self.page.evaluate("() => __open(0)")
        self.send({"type": "agents", "agents": [
            {"pane_id": "w1:p1", "agent": "claude", "status": "working"},
            {"pane_id": "w1:p2", "agent": "claude", "status": "idle"}]})
        self.page.evaluate("() => { openTerminal('w1:p1'); toggleHistory(); }")
        self.history(turns(0, 30), has_more=True)

    def tearDown(self):
        self.page.close()

    def send(self, payload):
        self.page.evaluate("m => __msg(__sockets.length - 1, m)", payload)

    def history(self, msgs, pane="w1:p1", has_more=False):
        self.send({"type": "history", "pane_id": pane, "messages": msgs, "total": 100, "has_more": has_more})

    def requests(self):
        return self.page.evaluate(
            "() => __sock(__sockets.length - 1).sent.map(m => JSON.parse(m)).filter(m => m.type === 'get_history')")

    def shown(self):
        return self.page.evaluate("() => history_.turns.map(t => t.uuid)")

    def poll(self):
        self.page.evaluate("() => pollHistoryLive()")

    def scroll_up(self):
        self.page.evaluate("""() => { const el = document.getElementById('historyContent');
          el.scrollTop = el.scrollHeight / 2; el.dispatchEvent(new Event('scroll')); }""")

    def at_bottom(self):
        return self.page.evaluate("() => historyAtBottom(document.getElementById('historyContent'))")

    def test_live_poll_asks_for_the_newest_turns(self):
        self.poll()
        self.assertEqual(self.requests()[-1], {"type": "get_history", "pane_id": "w1:p1",
                                               "limit": 50, "include_tools": True})

    def test_one_live_request_at_a_time(self):
        self.poll(); self.poll()
        self.assertEqual(len(self.requests()), 2)  # the page load, then one live poll

    def test_new_turns_appear_for_a_reader_at_the_bottom(self):
        self.poll()
        self.history(turns(20, 32))
        self.assertEqual(self.shown()[-3:], ["u29", "u30", "u31"])
        self.assertEqual(len(self.shown()), 32)
        self.assertTrue(self.at_bottom())
        self.assertFalse(self.page.is_visible("#histNewPill"))

    def test_a_reader_scrolled_up_keeps_their_place_behind_a_pill(self):
        self.scroll_up()
        top = self.page.evaluate("() => document.getElementById('historyContent').scrollTop")
        self.poll()
        self.history(turns(20, 32))
        self.assertEqual(len(self.shown()), 30)
        self.assertEqual(self.page.evaluate("() => document.getElementById('historyContent').scrollTop"), top)
        self.assertTrue(self.page.is_visible("#histNewPill"))
        self.assertEqual(self.page.text_content("#histNewPill"), "\u2193 2 new turns")
        self.page.click("#histNewPill")
        self.assertEqual(len(self.shown()), 32)
        self.assertTrue(self.at_bottom())
        self.assertFalse(self.page.is_visible("#histNewPill"))

    def test_live_and_page_replies_are_told_apart(self):
        self.poll()  # live request in flight
        self.page.evaluate("() => { history_.loading = false; loadOlderHistory(); }")  # then a page request
        self.history(turns(20, 31))                       # the live reply: u30 is new
        self.history(turns(-5, 0), has_more=False)        # the page reply: older turns go in front
        uuids = self.shown()
        self.assertEqual(uuids[:2], ["u-5", "u-4"])
        self.assertEqual(uuids[-1], "u30")

    def test_another_panes_reply_is_dropped_and_does_not_confuse_the_next(self):
        self.poll()
        self.page.evaluate("() => { hideHistory(); openTerminal('w1:p2'); }")
        self.history(turns(20, 31))  # late live reply for w1:p1
        self.assertEqual(self.shown(), [t["uuid"] for t in turns(0, 30)])

    def test_closing_the_panel_stops_polling(self):
        self.page.evaluate("() => hideHistory()")
        self.assertIsNone(self.page.evaluate("() => historyLiveTimer"))


if __name__ == "__main__":
    unittest.main()
