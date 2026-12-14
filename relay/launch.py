"""Start a new agent session from a client: validate the request, then drive herdr.

Stdlib only. The relay owns the wiring (audit, locks, broadcast); this module owns the rules.

What a client may start is decided here, never by the client: it names a launcher from
`HERDR_AGENT_COMMANDS` and a directory under one of `HERDR_AGENT_ROOTS`, and the relay types the
configured command line into a fresh workspace. A client cannot send a command of its own.

    HERDR_AGENT_COMMANDS  comma-separated launchers. `name` runs `name`; `name=command line` runs
                          that line, e.g. `claude=claude --dangerously-skip-permissions`.
                          Default: claude,codex,pi,opencode,omp
    HERDR_AGENT_ROOTS     comma-separated directories a session may start in (default: ~)
"""
import json
import os
import re

DEFAULT_AGENT_COMMANDS = "claude,codex,pi,opencode,omp"
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


def agent_commands(env=None):
    """Ordered {name: command line} from HERDR_AGENT_COMMANDS. Malformed entries are dropped."""
    env = os.environ if env is None else env
    out = {}
    for entry in env.get("HERDR_AGENT_COMMANDS", DEFAULT_AGENT_COMMANDS).split(","):
        name, _, command = entry.strip().partition("=")
        name, command = name.strip(), command.strip() or name.strip()
        if _NAME_RE.match(name) and not any(ch in command for ch in "\r\n\x00"):
            out[name] = command
    return out


def agent_roots(env=None):
    """Real paths of the HERDR_AGENT_ROOTS directories that exist."""
    env = os.environ if env is None else env
    roots = []
    for raw in env.get("HERDR_AGENT_ROOTS", "~").split(","):
        raw = raw.strip()
        if not raw:
            continue
        path = os.path.realpath(os.path.expanduser(raw))
        if os.path.isdir(path) and path not in roots:
            roots.append(path)
    return roots


def under_roots(path, roots):
    return any(path == root or path.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def validate_start(msg, commands, roots, clean_label):
    """{cwd, agent, command, label} for a start request, or ValueError saying what is wrong."""
    agent = str(msg.get("agent") or "").strip()
    if agent not in commands:
        raise ValueError("agent not allowed")
    raw_cwd = str(msg.get("cwd") or "").strip()
    if not raw_cwd:
        raise ValueError("cwd required")
    cwd = os.path.realpath(os.path.expanduser(raw_cwd))
    if not under_roots(cwd, roots):
        raise ValueError("cwd is outside the allowed roots")
    if not os.path.isdir(cwd):
        raise ValueError("cwd is not a directory")
    label = clean_label(msg.get("label") or "") or clean_label(os.path.basename(cwd)) or "session"
    return {"cwd": cwd, "agent": agent, "command": commands[agent], "label": label}


def start_agent(req, run_herdr):
    """Create a workspace at req['cwd'], name its pane, and run the launcher in it."""
    raw = run_herdr("workspace", "create", "--cwd", req["cwd"], "--label", req["label"], "--no-focus")
    workspace_id = find_key(raw, "workspace_id")
    if not workspace_id:
        raise RuntimeError(f"workspace create failed: {raw[:200] or 'no output'}")
    pane_id = find_key(raw, "pane_id") or find_key(
        run_herdr("pane", "list", "--workspace", workspace_id), "pane_id")
    if not pane_id:
        raise RuntimeError(f"no pane in new workspace {workspace_id}")
    run_herdr("pane", "rename", pane_id, req["label"])
    run_herdr("pane", "run", pane_id, req["command"])
    return {"pane_id": pane_id, "workspace_id": workspace_id}


def find_key(raw, key):
    """First string value of `key` anywhere in herdr's JSON output, breadth first."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    queue = [data]
    while queue:
        cur = queue.pop(0)
        if isinstance(cur, dict):
            if isinstance(cur.get(key), str) and cur[key]:
                return cur[key]
            queue.extend(cur.values())
        elif isinstance(cur, list):
            queue.extend(cur)
    return None
