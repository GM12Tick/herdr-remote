"""Tests for plan review in web/: a plan path on screen offers a Review bar; the plan opens one row per
line; comments become one line in the reply box.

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






PLAN = "# Migrate the poller\n\n## Step 1\nCopy the table\n## Step 2\nSwap the reader"


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
@unittest.skipIf(_chrome() is None, "no chromium build available")
class WebPlanReviewTests(unittest.TestCase):
    def setUp(self):
        self.page = _shared["browser"].new_page(viewport=PHONE)
        self.page.set_default_timeout(5000)
        self.page.add_init_script(SEED)
        self.page.add_init_script(FAKE_SOCKET)
        self.page.goto(PAGE)
        self.page.wait_for_function("() => window.__sockets.length === 1")
        self.page.evaluate("() => __open(0)")
        self.send({"type": "agents", "agents": [
            {"pane_id": "w1:p1", "agent": "claude", "status": "blocked"},
            {"pane_id": "w1:p2", "agent": "claude", "status": "idle"}]})
        self.page.evaluate("() => openTerminal('w1:p1')")

    def tearDown(self):
        self.page.close()

    def send(self, payload):
        self.page.evaluate("m => __msg(__sockets.length - 1, m)", payload)

    def screen(self, text, pane="w1:p1"):
        self.send({"type": "pane_content", "pane_id": pane, "content": text})

    def sent(self, kind):
        return self.page.evaluate(
            "k => __sock(__sockets.length - 1).sent.map(m => JSON.parse(m)).filter(m => m.type === k)", kind)

    def open_review(self, path="~/.claude/plans/swift-otter.md"):
        self.screen(f"Here is the plan.\nPlan saved to {path}\n\nWould you like to proceed?")
        self.page.click("#planBar button")
        self.send({"type": "file_content", "pane_id": "w1:p1", "ok": True,
                   "path": "/home/u/.claude/plans/swift-otter.md", "size": len(PLAN), "content": PLAN})

    def test_no_bar_without_a_plan(self):
        self.screen("just some output\nREADME mentioned without backticks README.md")
        self.assertFalse(self.page.is_visible("#planBar"))

    def test_plan_path_on_screen_shows_the_bar(self):
        self.screen("Plan saved to ~/.claude/plans/swift-otter.md")
        self.assertTrue(self.page.is_visible("#planBar"))
        self.assertEqual(self.page.text_content("#planName"), "swift-otter.md")

    def test_backticked_md_is_a_plan_too(self):
        self.screen("I wrote the plan to `docs/plan.md`, please review.")
        self.assertEqual(self.page.text_content("#planName"), "plan.md")

    def test_review_requests_the_file_and_shows_one_row_per_line(self):
        self.open_review()
        self.assertEqual(self.sent("read_file")[-1]["path"], "~/.claude/plans/swift-otter.md")
        self.assertEqual(self.page.eval_on_selector_all("#fileReview .plan-line", "e => e.length"), 6)
        self.assertFalse(self.page.is_visible("#fileBody"))
        self.assertTrue(self.page.is_disabled("#planSend"))

    def test_comments_go_into_the_reply_box_as_one_line(self):
        self.open_review()
        self.page.click("#fileReview .plan-line[data-line='3'] .plan-text")
        self.page.fill("#fileReview .plan-line[data-line='3'] .plan-comment", "use COPY INTO")
        self.page.click("#fileReview .plan-line[data-line='0'] .plan-text")
        self.page.fill("#fileReview .plan-line[data-line='0'] .plan-comment", "rename it")
        self.assertEqual(self.page.text_content("#planSend"), "Add 2 comments to reply")
        self.page.click("#planSend")
        self.assertFalse(self.page.is_visible("#fileSheet"))
        self.assertEqual(self.page.input_value("#termInput"),
                         'Plan feedback on swift-otter.md: (line 1 "# Migrate the poller") rename it; '
                         '(line 4 "Copy the table") use COPY INTO')
        self.assertNotIn("\n", self.page.input_value("#termInput"))

    def test_plain_file_viewing_after_review_is_not_a_review(self):
        self.open_review()
        self.page.evaluate("() => closeFileViewer()")
        self.page.evaluate("() => openFileViewer('sql/a.sql')")
        self.send({"type": "file_content", "pane_id": "w1:p1", "ok": True, "path": "/x/sql/a.sql",
                   "size": 9, "content": "SELECT 1;"})
        self.assertFalse(self.page.is_visible("#fileReview"))
        self.assertFalse(self.page.is_visible("#planSend"))
        self.assertEqual(self.page.text_content("#fileBody"), "SELECT 1;")

    def test_bar_follows_the_pane(self):
        self.screen("Plan saved to ~/.claude/plans/swift-otter.md")
        self.page.evaluate("() => openTerminal('w1:p2')")
        self.assertFalse(self.page.is_visible("#planBar"))
        self.screen("plan gone", pane="w1:p2")
        self.page.evaluate("() => openTerminal('w1:p1')")
        self.assertTrue(self.page.is_visible("#planBar"))


if __name__ == "__main__":
    unittest.main()
