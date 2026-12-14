import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_herdr_relay import _FakeWebSocket, loaded_relay

FILES_PATH = Path(__file__).resolve().parents[1] / "relay" / "files.py"
_spec = importlib.util.spec_from_file_location("herdr_remote_files_test", FILES_PATH)
files = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(files)


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.proj = os.path.join(self.root, "proj")
        os.makedirs(os.path.join(self.proj, "sql"))
        self.sql = os.path.join(self.proj, "sql", "fix.sql")
        Path(self.sql).write_text("SELECT 1;\n")

    def tearDown(self):
        self.tmp.cleanup()

    def resolve(self, path, cwd=None):
        return files.resolve(path, self.proj if cwd is None else cwd, [self.root])

    def write(self, rel, text="x"):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(text)
        return path

    def test_relative_path_resolves_against_pane_cwd(self):
        self.assertEqual(self.resolve("sql/fix.sql"), self.sql)

    def test_absolute_path_inside_root(self):
        self.assertEqual(self.resolve(self.sql, cwd=""), self.sql)

    def test_outside_root_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.resolve("/etc/hosts")

    def test_dotdot_escape_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.resolve("../../../etc/hosts")

    def test_symlink_out_of_root_is_refused(self):
        os.symlink("/etc/hosts", os.path.join(self.proj, "hosts.txt"))
        with self.assertRaisesRegex(ValueError, "outside"):
            self.resolve("hosts.txt")

    def test_hidden_paths_are_refused(self):
        for rel in (".env", "proj/.git/config", ".ssh/config", ".kube/cfg"):
            with self.subTest(rel=rel):
                path = self.write(rel)
                with self.assertRaisesRegex(ValueError, "hidden"):
                    self.resolve(path)

    def test_claude_plans_are_allowed(self):
        plan = self.write(".claude/plans/fix-the-thing.md", "# plan")
        self.assertEqual(self.resolve(plan), plan)

    def test_secret_looking_files_are_refused(self):
        for rel in ("proj/server.pem", "proj/rsa_key.p8", "proj/db_password.txt", "proj/api-token.json"):
            with self.subTest(rel=rel):
                path = self.write(rel)
                with self.assertRaisesRegex(ValueError, "secret"):
                    self.resolve(path)

    def test_missing_file(self):
        with self.assertRaisesRegex(ValueError, "no such file"):
            self.resolve("sql/nope.sql")

    def test_relative_path_without_cwd(self):
        with self.assertRaisesRegex(ValueError, "no known folder"):
            self.resolve("fix.sql", cwd="")

    def test_read_text_limits(self):
        self.assertEqual(files.read_text(self.sql), ("SELECT 1;\n", 10))
        binary = self.write("proj/blob.bin")
        Path(binary).write_bytes(b"ab\x00cd")
        with self.assertRaisesRegex(ValueError, "binary"):
            files.read_text(binary)
        with mock.patch.object(files, "MAX_BYTES", 4):
            with self.assertRaisesRegex(ValueError, "limit"):
                files.read_text(self.sql)

    def test_roots_default_to_agent_roots(self):
        self.assertEqual(files.file_roots({"HERDR_AGENT_ROOTS": self.root}), [self.root])
        self.assertEqual(files.file_roots({"HERDR_FILE_ROOTS": self.proj, "HERDR_AGENT_ROOTS": self.root}),
                         [self.proj])


class RelayReadFileTests(unittest.TestCase):
    def run_client(self, relay, msg, remote=None):
        ws = _FakeWebSocket([json.dumps(msg)], headers={"X-Herdr-Remote-Command": "1"})
        relay.pane_remote_map["w1:p1"] = remote
        asyncio.run(relay.handle_client(ws))
        return json.loads(ws.sent[-1])

    def test_serves_a_file_and_audits(self):
        with tempfile.TemporaryDirectory() as tmp, loaded_relay() as relay:
            root = os.path.realpath(tmp)
            Path(root, "q.sql").write_text("SELECT 2;")
            relay.known_panes.add("w1:p1")
            relay.agent_cache["w1:p1"] = {"cwd": root}
            with mock.patch.dict(os.environ, {"HERDR_FILE_ROOTS": root}), \
                 mock.patch.object(relay, "audit") as audit:
                reply = self.run_client(relay, {"type": "read_file", "pane_id": "w1:p1",
                                                "path": "q.sql", "request_id": "r"})
            audit.assert_called_once()
        self.assertEqual(reply, {"type": "file_content", "pane_id": "w1:p1", "request_id": "r",
                                 "ok": True, "path": os.path.join(root, "q.sql"), "size": 9,
                                 "content": "SELECT 2;"})

    def test_refuses_unknown_pane_and_remote_pane(self):
        with loaded_relay() as relay:
            reply = self.run_client(relay, {"type": "read_file", "pane_id": "nope", "path": "x"})
            self.assertEqual((reply["ok"], reply["error"]), (False, "unknown pane_id"))
            relay.known_panes.add("w1:p1")
            reply = self.run_client(relay, {"type": "read_file", "pane_id": "w1:p1", "path": "x"},
                                    remote="otherhost")
            self.assertFalse(reply["ok"])
            self.assertIn("remote", reply["error"])

    def test_refusal_carries_the_reason(self):
        with tempfile.TemporaryDirectory() as tmp, loaded_relay() as relay:
            relay.known_panes.add("w1:p1")
            relay.agent_cache["w1:p1"] = {"cwd": tmp}
            with mock.patch.dict(os.environ, {"HERDR_FILE_ROOTS": tmp}):
                reply = self.run_client(relay, {"type": "read_file", "pane_id": "w1:p1",
                                                "path": "/etc/hosts"})
        self.assertFalse(reply["ok"])
        self.assertIn("outside", reply["error"])


if __name__ == "__main__":
    unittest.main()
