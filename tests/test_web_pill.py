"""Tests for the '↓ new output' pill in web/: shown when output changes under a reader who scrolled up,
never while following the bottom, and gone once they are back at the bottom.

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





def lines(n, tag="line"):
    return "\n".join(f"{tag} {i}" for i in range(n))


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
@unittest.skipIf(_chrome() is None, "no chromium build available")
class WebNewOutputPillTests(unittest.TestCase):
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
        self.page.evaluate("() => openTerminal('w1:p1')")
        self.content(lines(300))

    def tearDown(self):
        self.page.close()

    def send(self, payload):
        self.page.evaluate("m => __msg(__sockets.length - 1, m)", payload)

    def content(self, text, pane="w1:p1"):
        self.send({"type": "pane_content", "pane_id": pane, "content": text})

    def scroll_to(self, top):
        self.page.evaluate("""t => { const el = document.getElementById('termContent');
          el.scrollTop = t; el.dispatchEvent(new Event('scroll')); }""", top)

    def pill(self):
        return self.page.is_visible("#newOutputPill")

    def distance_from_bottom(self):
        return self.page.evaluate("""() => { const el = document.getElementById('termContent');
          return el.scrollHeight - el.scrollTop - el.clientHeight; }""")

    def test_no_pill_while_following(self):
        self.content(lines(310))
        self.assertFalse(self.pill())
        self.assertLess(self.distance_from_bottom(), 2)

    def test_pill_when_output_changes_while_scrolled_up(self):
        self.scroll_to(200)
        self.assertFalse(self.pill())
        self.content(lines(310))
        self.assertTrue(self.pill())
        self.assertGreater(self.distance_from_bottom(), 50)  # the reader was not moved

    def test_tapping_the_pill_goes_to_the_bottom(self):
        self.scroll_to(200)
        self.content(lines(310))
        self.page.click("#newOutputPill")
        self.assertFalse(self.pill())
        self.assertLess(self.distance_from_bottom(), 2)
        self.content(lines(320))  # following again: new output scrolls, no pill
        self.assertFalse(self.pill())

    def test_scrolling_back_down_clears_the_pill(self):
        self.scroll_to(200)
        self.content(lines(310))
        self.scroll_to(10 ** 6)
        self.assertFalse(self.pill())

    def test_switching_pane_clears_the_pill(self):
        self.scroll_to(200)
        self.content(lines(310))
        self.page.evaluate("() => openTerminal('w1:p2')")
        self.assertFalse(self.pill())


if __name__ == "__main__":
    unittest.main()
