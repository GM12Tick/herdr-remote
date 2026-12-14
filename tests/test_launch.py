import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_herdr_relay import _FakeWebSocket, loaded_relay

LAUNCH_PATH = Path(__file__).resolve().parents[1] / "relay" / "launch.py"
_spec = importlib.util.spec_from_file_location("herdr_remote_launch_test", LAUNCH_PATH)
launch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launch)


def _label(value):
    value = str(value or "").strip()
    return "" if not value or value.startswith("-") else value


class AgentCommandsTests(unittest.TestCase):
    def test_default_launchers(self):
        self.assertEqual(list(launch.agent_commands({})), ["claude", "codex", "pi", "opencode", "omp"])

    def test_name_maps_to_configured_command_line(self):
        cmds = launch.agent_commands(
            {"HERDR_AGENT_COMMANDS": "claude=claude --dangerously-skip-permissions, codex"})
        self.assertEqual(cmds, {"claude": "claude --dangerously-skip-permissions", "codex": "codex"})

    def test_malformed_entries_are_dropped(self):
        cmds = launch.agent_commands({"HERDR_AGENT_COMMANDS": "ok,bad name,=x,new\nline"})
        self.assertEqual(list(cmds), ["ok"])


class ValidateStartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.project = os.path.join(self.root, "proj")
        os.mkdir(self.project)
        self.commands = {"claude": "claude --flag"}

    def tearDown(self):
        self.tmp.cleanup()

    def validate(self, **msg):
        return launch.validate_start(msg, self.commands, [self.root], _label)

    def test_valid_request_resolves_command_server_side(self):
        req = self.validate(agent="claude", cwd=self.project)
        self.assertEqual(req, {"cwd": self.project, "agent": "claude",
                               "command": "claude --flag", "label": "proj"})

    def test_unknown_agent_is_refused(self):
        with self.assertRaisesRegex(ValueError, "agent not allowed"):
            self.validate(agent="bash", cwd=self.project)

    def test_cwd_outside_roots_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside the allowed roots"):
            self.validate(agent="claude", cwd="/")

    def test_dotdot_escape_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside the allowed roots"):
            self.validate(agent="claude", cwd=os.path.join(self.project, "..", ".."))

    def test_sibling_with_root_prefix_is_refused(self):
        sibling = self.root + "-other"
        os.makedirs(sibling, exist_ok=True)
        try:
            with self.assertRaisesRegex(ValueError, "outside the allowed roots"):
                self.validate(agent="claude", cwd=sibling)
        finally:
            os.rmdir(sibling)

    def test_symlink_out_of_root_is_refused(self):
        link = os.path.join(self.project, "out")
        os.symlink("/", link)
        with self.assertRaisesRegex(ValueError, "outside the allowed roots"):
            self.validate(agent="claude", cwd=link)

    def test_missing_directory_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a directory"):
            self.validate(agent="claude", cwd=os.path.join(self.root, "nope"))

    def test_unsafe_label_falls_back_to_directory_name(self):
        self.assertEqual(self.validate(agent="claude", cwd=self.project, label="-x")["label"], "proj")


class StartAgentTests(unittest.TestCase):
    def test_creates_workspace_renames_pane_and_runs_command(self):
        calls = []

        def run_herdr(*args):
            calls.append(args)
            if args[:2] == ("workspace", "create"):
                return json.dumps({"result": {"workspace": {"workspace_id": "w9"}}})
            if args[:2] == ("pane", "list"):
                return json.dumps({"result": {"panes": [{"pane_id": "w9:p1"}]}})
            return ""

        res = launch.start_agent({"cwd": "/x", "label": "proj", "command": "claude --flag"}, run_herdr)
        self.assertEqual(res, {"pane_id": "w9:p1", "workspace_id": "w9"})
        self.assertIn(("pane", "rename", "w9:p1", "proj"), calls)
        self.assertEqual(calls[-1], ("pane", "run", "w9:p1", "claude --flag"))

    def test_failed_create_raises(self):
        with self.assertRaises(RuntimeError):
            launch.start_agent({"cwd": "/x", "label": "p", "command": "c"}, lambda *a: "")


class RelayStartAgentTests(unittest.TestCase):
    def test_handler_starts_audits_and_replies(self):
        with tempfile.TemporaryDirectory() as tmp, loaded_relay() as relay:
            root = os.path.realpath(tmp)
            os.mkdir(os.path.join(root, "proj"))
            env = {"HERDR_AGENT_ROOTS": root, "HERDR_AGENT_COMMANDS": "claude"}
            ws = _FakeWebSocket([json.dumps({"type": "start_agent", "agent": "claude",
                                             "cwd": os.path.join(root, "proj"), "request_id": "r1"})],
                                headers={"X-Herdr-Remote-Command": "1"})
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(relay.launch, "start_agent",
                                   return_value={"pane_id": "w9:p1", "workspace_id": "w9"}) as start, \
                 mock.patch.object(relay, "audit") as audit:
                asyncio.run(relay.handle_client(ws))
            start.assert_called_once()
            audit.assert_called_once()
            self.assertEqual(json.loads(ws.sent[-1]), {
                "type": "agent_started", "request_id": "r1", "ok": True,
                "pane_id": "w9:p1", "workspace_id": "w9", "label": "proj"})

    def test_handler_refuses_without_touching_herdr(self):
        with loaded_relay() as relay:
            ws = _FakeWebSocket([json.dumps({"type": "start_agent", "agent": "bash", "cwd": "/"})],
                                headers={"X-Herdr-Remote-Command": "1"})
            with mock.patch.object(relay.launch, "start_agent") as start:
                asyncio.run(relay.handle_client(ws))
            start.assert_not_called()
            reply = json.loads(ws.sent[-1])
            self.assertEqual((reply["type"], reply["ok"]), ("agent_started", False))

    def test_advert_lists_names_not_command_lines(self):
        with tempfile.TemporaryDirectory() as tmp, loaded_relay() as relay:
            root = os.path.realpath(tmp)
            os.mkdir(os.path.join(root, "proj"))
            os.mkdir(os.path.join(root, ".hidden"))
            env = {"HERDR_AGENT_ROOTS": root, "HERDR_AGENT_COMMANDS": "claude=claude --secret-flag"}
            with mock.patch.dict(os.environ, env):
                advert = relay.launcher_advert()
        self.assertEqual(advert, {"agent_commands": ["claude"], "agent_roots": [root],
                                  "agent_dirs": [os.path.join(root, "proj")]})


if __name__ == "__main__":
    unittest.main()
