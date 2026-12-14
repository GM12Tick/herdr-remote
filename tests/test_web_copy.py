"""Tests for Copy in web/: code blocks and messages in the history, and the file viewer that
fetches a file an agent wrote (read_file) so it can be copied whole.

Skipped, not failed, when playwright or a chromium build is missing.
"""
import json
import os
from pathlib import Path
import unittest


PAGE = (Path(__file__).resolve().parents[1] / "web" / "index.html").as_uri()

# Playwright's own download location. A system chromium works too, hence the env override.
CHROME_CANDIDATES = [
    os.environ.get("HERDR_TEST_CHROME", ""),
    os.path.expanduser("~/.cache/ms-playwright/chromium-1223/chrome-linux64/chrome"),
    "/usr/bin/chromium",
    "/usr/bin/google-chrome",
]


def _chrome():
    for path in CHROME_CANDIDATES:
        if path and os.path.exists(path):
            return path
    return None


try:  # pragma: no cover - environment probe
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


# One browser for the file, for the reason spelled out in test_web_keys.py: `unittest discover` runs
# every test_web_*.py in one process, and concurrent chromiums make `page.goto` time out. A class
# that started its own second playwright instance here was exactly that hazard.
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


CLIPBOARD = """
window.__clip = [];
Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
  writeText: t => { window.__clip.push(t); return Promise.resolve(); }}});
"""


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
@unittest.skipIf(_chrome() is None, "no chromium build available")
class WebCopyTests(unittest.TestCase):
    def setUp(self):
        self.page = _shared["browser"].new_page(viewport={"width": 390, "height": 844})
        self.page.set_default_timeout(5000)
        self.page.add_init_script(CLIPBOARD)
        self.page.goto(PAGE)
        self.page.evaluate("""() => {
          window.__sent = [];
          activePane = 'w1:p1';
          ws = {readyState: 1, send: m => window.__sent.push(JSON.parse(m))};
          document.getElementById('terminalView').classList.add('active');
        }""")

    def tearDown(self):
        self.page.close()

    def open_history(self, turns):
        self.page.evaluate("""turns => {
          toggleHistory();
          receiveHistory({messages: turns, total: turns.length, title: 't'});
        }""", turns)

    def clip(self):
        self.page.wait_for_function("() => window.__clip.length > 0")
        return self.page.evaluate("() => window.__clip")

    def sent(self, kind):
        return self.page.evaluate("k => window.__sent.filter(m => m.type === k)", kind)

    def test_a_code_block_copies_exactly_its_code(self):
        self.open_history([{"uuid": "a", "role": "assistant",
                            "text": "Run this:\n```sql\nSELECT *\nFROM t;\n```\nthen tell me."}])
        self.page.click("#historyContent .code-block .copy-btn")
        self.assertEqual(self.clip(), ["SELECT *\nFROM t;"])

    def test_a_message_copies_its_raw_text(self):
        text = "**bold** and `code`"
        self.open_history([{"uuid": "a", "role": "assistant", "text": text}])
        self.page.click("#historyContent .msg-role .copy-btn")
        self.assertEqual(self.clip(), [text])

    def test_a_written_file_opens_and_copies_whole(self):
        self.open_history([{"uuid": "t", "role": "tool", "tool": "Write",
                            "target": "/data/workspace/p/sql/fix.sql"}])
        self.page.click("#historyContent .tool-head .copy-btn")
        self.assertTrue(self.page.is_visible("#fileSheet"))
        self.assertEqual(self.sent("read_file"), [{"type": "read_file", "pane_id": "w1:p1",
                                                   "path": "/data/workspace/p/sql/fix.sql"}])
        self.assertTrue(self.page.is_disabled("#fileCopy"))
        self.page.evaluate("m => handleMessage(m)", {
            "type": "file_content", "pane_id": "w1:p1", "ok": True,
            "path": "/data/workspace/p/sql/fix.sql", "size": 22, "content": "UPDATE t SET x = 1;\n"})
        self.assertEqual(self.page.text_content("#fileBody"), "UPDATE t SET x = 1;\n")
        self.page.click("#fileCopy")
        self.assertEqual(self.clip(), ["UPDATE t SET x = 1;\n"])

    def test_a_typed_path_is_requested_and_a_refusal_is_shown(self):
        self.page.evaluate("() => openFileViewer()")
        self.page.fill("#filePath", "sql/fix.sql")
        self.page.press("#filePath", "Enter")
        self.assertEqual(self.sent("read_file")[-1]["path"], "sql/fix.sql")
        self.page.evaluate("""() => handleMessage({type: 'file_content', pane_id: 'w1:p1', ok: false,
          path: 'sql/fix.sql', error: 'file is outside the allowed folders'})""")
        self.assertIn("outside the allowed folders", self.page.text_content("#fileStatus"))
        self.assertFalse(self.page.is_visible("#fileBody"))
        self.assertTrue(self.page.is_disabled("#fileCopy"))

    def test_tool_rows_without_a_file_get_no_open_button(self):
        self.open_history([{"uuid": "t", "role": "tool", "tool": "Bash", "target": "ls -la"}])
        self.assertEqual(self.page.eval_on_selector_all("#historyContent .tool-head .copy-btn", "e => e.length"), 0)

    def test_paths_the_conversation_touched_are_suggested(self):
        self.open_history([
            {"uuid": "1", "role": "tool", "tool": "Write", "target": "/w/a.sql"},
            {"uuid": "2", "role": "tool", "tool": "Bash", "target": "psql -f /w/a.sql"},
            {"uuid": "3", "role": "tool", "tool": "Edit", "target": "/w/b.md"},
        ])
        self.page.evaluate("() => openFileViewer()")
        self.assertEqual(self.page.eval_on_selector_all("#filePathList option", "os => os.map(o => o.value)"),
                         ["/w/b.md", "/w/a.sql"])


if __name__ == "__main__":
    unittest.main()
