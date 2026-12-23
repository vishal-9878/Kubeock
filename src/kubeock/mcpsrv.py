"""MCP server: lets AI clients (Claude Code, Claude Desktop, Cursor...) use Kubeock's read-only tools.

Off until turned on in Settings. Turning it on writes CONF/mcp.json (mode 0600) with a token of its own; the
`kubeock mcp` command (stdio, started by the AI client) reads that file and asks the running Kubeock app.
The token only works for the read-only tools below, never for the rest of the API, and turning MCP off deletes it.
"""
import hmac
import json
import os
import secrets
import sys
import urllib.request

from kubeock.core import CONF, PORT, RemoteError

MCP_JSON = os.path.join(CONF, "mcp.json")


def _load():
    try:
        v = json.load(open(MCP_JSON))
        return v if v.get("token") else None
    except (OSError, ValueError, AttributeError):
        return None


def _write(v):
    os.makedirs(CONF, exist_ok=True)
    tmp = MCP_JSON + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(v, f)
    os.replace(tmp, MCP_JSON)


def startup():
    """The app may run on another port than last time: keep the file in step (only when MCP is on)."""
    v = _load()
    if v and v.get("port") != PORT:
        v["port"] = PORT
        _write(v)


def tool_names():
    from kubeock.assistant import TOOLS
    return [t["name"] for t in TOOLS]


def check_token(tok):
    v = _load()
    return bool(v and tok and hmac.compare_digest(str(tok), v["token"]))


def call(body):
    """POST /mcp (MCP token, not the page token): {"list": true} or {"name", "args"} - read-only tools only."""
    from kubeock.assistant import TOOLS, tool
    if body.get("list"):
        return {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]} for t in TOOLS]}
    name = body.get("name")
    if name not in tool_names():
        raise RemoteError(f"unknown tool {name}")
    return {"result": tool(name, body.get("args") or {})}


def r_mcp(d):
    """Settings page: op status / enable / disable / rotate."""
    op = d.get("op", "status")
    if op == "enable" or op == "rotate":
        _write({"token": secrets.token_urlsafe(32), "port": PORT})
    elif op == "disable":
        try:
            os.remove(MCP_JSON)
        except FileNotFoundError:
            pass
    elif op != "status":
        raise RemoteError("bad op")
    exe = "kubeock"
    return {"enabled": bool(_load()), "tools": tool_names(), "command": exe, "args": ["mcp"],
            "claude_code": f"claude mcp add kubeock -- {exe} mcp",
            "json": {"mcpServers": {"kubeock": {"command": exe, "args": ["mcp"]}}}}


ROUTES = {"/api/mcp": r_mcp}


# ---------------- `kubeock mcp`: the stdio side, started by the AI client ----------------
PROTO = "2025-06-18"


def _ask(body):
    v = _load()
    if not v:
        raise RuntimeError("MCP is off in Kubeock (Settings › AI tools / MCP)")
    req = urllib.request.Request(f"http://127.0.0.1:{v.get('port', PORT)}/mcp", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Kubeock-MCP": v["token"]})
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=120).read())
    except OSError:
        raise RuntimeError("Kubeock is not running - open the Kubeock app first")
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or "Kubeock refused the request")
    return r


def _reply(i, result=None, error=None):
    m = {"jsonrpc": "2.0", "id": i}
    if error:
        m["error"] = {"code": -32603 if isinstance(error, str) else error[0], "message": error if isinstance(error, str) else error[1]}
    else:
        m["result"] = result
    sys.stdout.write(json.dumps(m) + "\n")
    sys.stdout.flush()


def main():
    from kubeock import __version__
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _reply(None, error=(-32700, "parse error"))
            continue
        i, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if i is None:                      # notifications (initialized, cancelled...) need no answer
            continue
        try:
            if method == "initialize":
                _reply(i, {"protocolVersion": p.get("protocolVersion") or PROTO, "capabilities": {"tools": {}},
                           "serverInfo": {"name": "kubeock", "version": __version__},
                           "instructions": "Read-only view of the user's servers, Docker containers, PM2 processes and Kubernetes "
                                           "clusters as Kubeock sees them. Nothing can be changed through these tools."})
            elif method == "ping":
                _reply(i, {})
            elif method == "tools/list":
                _reply(i, {"tools": _ask({"list": True})["tools"]})
            elif method == "tools/call":
                try:
                    r = _ask({"name": p.get("name"), "args": p.get("arguments") or {}})
                    _reply(i, {"content": [{"type": "text", "text": json.dumps(r["result"], default=str)[:200000]}]})
                except RuntimeError as e:
                    _reply(i, {"content": [{"type": "text", "text": str(e)}], "isError": True})
            else:
                _reply(i, error=(-32601, f"unknown method {method}"))
        except RuntimeError as e:
            _reply(i, error=str(e))
