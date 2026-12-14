"""Tests for the '+' new-session sheet in web/: shown only when the relay advertises launchers,
sends start_agent, and opens the new pane once a snapshot lists it.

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



ADVERT = {"agent_commands": ["claude", "codex"], "agent_roots": ["/data/workspace"],
          "agent_dirs": ["/data/workspace/a", "/data/workspace/b"]}


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
@unittest.skipIf(_chrome() is None, "no chromium build available")
class WebLaunchTests(unittest.TestCase):
    def setUp(self):
        self.page = _shared["browser"].new_page(viewport=PHONE)
        self.page.set_default_timeout(5000)
        self.page.add_init_script(SEED)
        self.page.add_init_script(FAKE_SOCKET)
        self.page.goto(PAGE)
        self.page.wait_for_function("() => window.__sockets.length === 1")
        self.page.evaluate("() => __open(0)")

    def tearDown(self):
        self.page.close()

    def send(self, payload):
        self.page.evaluate("m => __msg(__sockets.length - 1, m)", payload)

    def snapshot(self, panes=("w1:p1",), advert=True):
        msg = {"type": "agents", "agents": [
            {"pane_id": p, "agent": "claude", "status": "idle", "cwd": "/data/workspace/a"} for p in panes]}
        if advert:
            msg.update(ADVERT)
        self.send(msg)

    def starts(self):
        return self.page.evaluate(
            "() => __sock(__sockets.length - 1).sent.map(m => JSON.parse(m)).filter(m => m.type === 'start_agent')")

    def test_button_hidden_without_advert(self):
        self.snapshot(advert=False)
        self.assertFalse(self.page.is_visible("#launchBtn"))

    def test_button_shown_with_advert_and_kept_by_later_polls(self):
        self.snapshot()
        self.assertTrue(self.page.is_visible("#launchBtn"))
        self.send({"type": "agents", "agents": []})  # a poll broadcast carries no advert
        self.assertTrue(self.page.is_visible("#launchBtn"))

    def test_sheet_offers_advertised_agents_and_folders(self):
        self.snapshot()
        self.page.click("#launchBtn")
        self.assertTrue(self.page.is_visible("#launchSheet"))
        self.assertEqual(self.page.eval_on_selector_all("#launchAgent option", "os => os.map(o => o.value)"),
                         ["claude", "codex"])
        dirs = self.page.eval_on_selector_all("#launchDirList option", "os => os.map(o => o.value)")
        self.assertEqual(dirs[0], "/data/workspace/a")  # where an agent already runs comes first
        self.assertIn("/data/workspace/b", dirs)

    def test_submit_sends_start_agent(self):
        self.snapshot()
        self.page.click("#launchBtn")
        self.page.select_option("#launchAgent", "codex")
        self.page.fill("#launchDir", "/data/workspace/b")
        self.page.fill("#launchLabel", "fix it")
        self.page.click("#launchGo")
        self.assertEqual(self.starts(), [{"type": "start_agent", "agent": "codex",
                                          "cwd": "/data/workspace/b", "label": "fix it"}])

    def test_refusal_is_shown_and_sheet_stays(self):
        self.snapshot()
        self.page.click("#launchBtn")
        self.page.click("#launchGo")
        self.send({"type": "agent_started", "ok": False, "error": "cwd is outside the allowed roots"})
        self.assertTrue(self.page.is_visible("#launchSheet"))
        self.assertIn("outside the allowed roots", self.page.text_content("#launchStatus"))
        self.assertFalse(self.page.is_disabled("#launchGo"))

    def test_started_pane_opens_once_listed(self):
        self.snapshot()
        self.page.click("#launchBtn")
        self.page.click("#launchGo")
        self.send({"type": "agent_started", "ok": True, "pane_id": "w2:p1", "workspace_id": "w2", "label": "b"})
        self.assertFalse(self.page.is_visible("#launchSheet"))
        self.assertFalse(self.page.is_visible("#terminalView"))
        self.snapshot(panes=("w1:p1", "w2:p1"), advert=False)
        self.page.wait_for_function("() => activePane === 'w2:p1'")


if __name__ == "__main__":
    unittest.main()
