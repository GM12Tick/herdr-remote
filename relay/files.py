"""Read a text file an agent wrote, for a client to view and copy. Stdlib only.

A client names a pane and a path (absolute, or relative to the pane's cwd). The file is served
only if its real path sits under one of `HERDR_FILE_ROOTS` (default: `HERDR_AGENT_ROOTS`, then
`~`), no path component under the root is hidden (except `.claude/plans`, where plan mode writes),
it does not look like a key or credential, it is at most MAX_BYTES, and it is text.

The relay is reachable from a phone, so this is the line between "show me the SQL it wrote" and
"show me ~/.ssh". Keep refusals boring and specific; never follow the client's word on any of it.
"""
import os
import re

MAX_BYTES = 1024 * 1024
ALLOWED_HIDDEN = ((".claude", "plans"),)
SECRET_SUFFIXES = (".pem", ".key", ".p8", ".p12", ".pfx", ".jks", ".kdbx", ".keystore")
SECRET_NAME_RE = re.compile(r"(secret|credential|password|passwd|token|id_rsa|id_ed25519|kubeconfig)",
                            re.IGNORECASE)


def file_roots(env=None):
    env = os.environ if env is None else env
    raw = env.get("HERDR_FILE_ROOTS") or env.get("HERDR_AGENT_ROOTS") or "~"
    roots = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        path = os.path.realpath(os.path.expanduser(item))
        if os.path.isdir(path) and path not in roots:
            roots.append(path)
    return roots


def _hidden_ok(parts):
    for i, part in enumerate(parts):
        if not part.startswith("."):
            continue
        if not any(tuple(parts[i:i + len(allowed)]) == allowed for allowed in ALLOWED_HIDDEN):
            return False
    return True


def resolve(path, cwd, roots):
    """Real path of a servable file, or ValueError saying why not."""
    path = str(path or "").strip()
    if not path or "\x00" in path:
        raise ValueError("path required")
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        if not cwd:
            raise ValueError("relative path but the pane has no known folder")
        path = os.path.join(cwd, path)
    real = os.path.realpath(path)
    root = next((r for r in roots if real == r or real.startswith(r.rstrip(os.sep) + os.sep)), None)
    if root is None:
        raise ValueError("file is outside the allowed folders")
    rel_parts = os.path.relpath(real, root).split(os.sep)
    if not _hidden_ok(rel_parts):
        raise ValueError("hidden files are not served")
    name = rel_parts[-1]
    if name.lower().endswith(SECRET_SUFFIXES) or SECRET_NAME_RE.search(name):
        raise ValueError("that looks like a secret; not served")
    if not os.path.isfile(real):
        raise ValueError("no such file")
    return real


def read_text(real):
    """(text, size) of a resolved file, or ValueError for one too big or not text."""
    size = os.path.getsize(real)
    if size > MAX_BYTES:
        raise ValueError(f"file is {size // 1024} KB; the limit is {MAX_BYTES // 1024} KB")
    with open(real, "rb") as f:
        data = f.read(MAX_BYTES + 1)
    if b"\x00" in data[:8192]:
        raise ValueError("binary file")
    return data.decode("utf-8", errors="replace"), size
