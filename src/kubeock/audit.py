"""Activity history: every change made from Kubeock (restart, deploy, delete, command run, terminal opened...).

Kept on this computer in CONF/activity.jsonl, one JSON object per line. Only a short, safe summary of each
request is written: an allow-list of fields (server, name, action, command...). Passwords, file contents,
YAML, secret values and database rows are never written. Reads (lists, logs, stats) are not recorded."""
import json
import os
import threading
import time

from kubeock.core import CONF, RemoteError

LOG = os.path.join(CONF, "activity.jsonl")
_LOCK = threading.Lock()
MAX_BYTES = 4 * 1024 * 1024          # then the oldest half is dropped

# routes that change something (requests with a read-only "op" are skipped below)
MUT = {
    "server_add": "Add server", "server_remove": "Remove server", "server_edit": "Edit server", "servers_import": "Import servers",
    "save": "Save compose file", "discard": "Discard compose changes", "action": "Container", "remove": "Remove container",
    "bulk": "Containers (bulk)", "dres_rm": "Remove Docker resource", "dres_bulk": "Docker resources (bulk)", "compose": "Compose",
    "pm2_action": "PM2", "pm2_save": "PM2 save", "cleanup": "Disk cleanup", "cleanup_fleet": "Disk cleanup (many servers)", "bigfiles": "Big files", "alerts": "Alert settings", "monitors": "Monitors", "metrics": "Metrics settings", "backups": "Backups", "kubeconfig": "Kubeconfig", "multirun": "Run command", "cmds": "Saved commands",
    "fwrite": "Edit file", "chmod": "Change permissions", "fop": "Files", "tunnel": "Port forward", "settings": "Settings", "tag": "Server label",
    "protect": "Protection", "xfer": "Copy between servers", "svc_action": "System service", "db_query": "SQL query",
    "db_restore": "Restore database", "db_import": "Import database", "db_rmfile": "Delete backup file", "keep": "Keep connected", "disconnect": "Disconnect / reconnect", "conns": "Connect / disconnect several servers", "mcp": "AI tools (MCP) on / off", "sync": "Export / import setup", "lxfer": "Copy between this computer and a server",
    "k8s_cfg": "Kubernetes clusters", "k8s_apply": "Kubernetes apply", "k8s_action": "Kubernetes", "k8s_helm": "Helm",
    "k8s_pf": "Kubernetes port forward", "k8s_fs": "Pod / node files", "k8s_secret": "Kubernetes secret",
    "workflow": "Workflow", "vault": "Vault", "sshkeys": "SSH keys", "deploy": "Deployment",
}
READ_OPS = {"list", "ls", "get", "history", "manifest", "notes", "values", "ports", "read", "status", "close", "preview",
            "check", "show", "unlock", "lock", "scan", "find", "notify", "summary", "now", "detect", "files", "ping", "expiring", "oldlogs", "grep", "tail",
            "all_status", "inspect", "diff", ""}
SAFE = ("server", "servers", "name", "host", "names", "action", "op", "kind", "cid", "ns", "user", "id", "path", "dest", "src",
        "target", "image", "replicas", "project", "file", "db", "dbn", "cmd", "sql", "group", "tag", "on", "force", "to",
        "from", "arg", "container", "release", "chart", "workflow", "step", "key", "port", "lport", "paths", "ctx", "new", "mode", "before")
NEVER = ("password", "pw", "pass", "secret", "token", "content", "yaml", "data", "value", "values", "body", "env")


def _short(v, n=300):
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + "…"
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        out = []
        for x in v[:20]:
            if isinstance(x, dict):
                x = x.get("name", "…")
            elif isinstance(x, list):
                x = "…"
            out.append(_short(x, 80))
        return out + (["…"] if len(v) > 20 else [])
    return "…"


def summary(d):
    out = {}
    for k in SAFE:
        if k in d and k not in NEVER and not isinstance(d[k], dict):
            out[k] = _short(d[k])
    if isinstance(d.get("items"), list):
        out["items"] = _short(d["items"])
    if isinstance(d.get("set"), dict):                     # settings: which ones changed, not their values
        out["changed"] = sorted(k for k in d["set"] if not any(w in k.lower() for w in NEVER))[:20]
    return out


def write(entry):
    entry.setdefault("t", time.time())
    line = json.dumps(entry, separators=(",", ":"), default=str) + "\n"
    with _LOCK:
        os.makedirs(CONF, exist_ok=True)
        try:
            if os.path.getsize(LOG) > MAX_BYTES:
                with open(LOG, encoding="utf-8", errors="replace") as f:
                    keep = f.readlines()
                keep = keep[len(keep) // 2:]
                with open(LOG, "w", encoding="utf-8") as f:
                    f.writelines(keep)
        except OSError:
            pass
        fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)


def record(path, d, res):
    """Called by the API dispatcher after every request; writes only changes."""
    r = path.rsplit("/", 1)[-1]
    if r not in MUT or not isinstance(d, dict):
        return
    op = d.get("op")
    if op is not None and str(op) in READ_OPS:
        return
    if r == "settings" and not isinstance(d.get("set"), dict):
        return
    if r == "cmds" and op not in ("save", "delete"):
        return
    if r == "tunnel" and op is None:
        return
    if r == "compose" and d.get("cmd") in ("ps", "logs"):
        return
    st = "ok" if res.get("ok") else "asked" if any(k in res for k in ("need_sudo", "protected", "danger")) else "failed"
    if st == "asked":                      # the UI asks (sudo / type the name / dangerous) and sends it again: log that one
        return
    if st == "ok" and isinstance(res.get("rc"), int) and res["rc"] != 0:
        st = "failed"
    e = {"what": MUT[r], "route": r, "status": st, **summary(d)}
    if st == "failed":
        e["error"] = _short(str(res.get("error") or (res.get("output") or "")[-300:] or f"exit {res.get('rc')}"), 300)
    try:
        write(e)
    except OSError:
        pass


def terminal(server, container="", k8s=""):
    try:
        write({"what": "Terminal opened", "route": "terminal", "status": "ok", "server": server or k8s,
               **({"container": container} if container else {})})
    except OSError:
        pass


def r_activity(d):
    if d.get("op") == "clear":
        with _LOCK:
            try:
                os.remove(LOG)
            except FileNotFoundError:
                pass
        return {"items": []}
    lim = max(1, min(int(d.get("limit") or 500), 5000))
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-lim * 4:]
    except FileNotFoundError:
        lines = []
    q = (d.get("q") or "").lower().strip()
    items = []
    for l in reversed(lines):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        if q and q not in l.lower():
            continue
        if d.get("status") and e.get("status") != d["status"]:
            continue
        items.append(e)
        if len(items) >= lim:
            break
    return {"items": items, "file": LOG}


ROUTES = {"/api/activity": r_activity}
