"""AI assistant (optional, off by default): ask questions about your infrastructure in plain language -
"which pods restarted today?", "which servers have a disk over 85%?", "why does the api container crash?".

Read-only: the model can only call the read tools below (servers, containers, PM2, Kubernetes pods, logs,
metrics, monitors, activity); it cannot restart, delete or change anything. What those tools return (names,
statuses, log lines) is sent to Anthropic's API, so the user turns it on explicitly. Uses the official
`anthropic` Python package when it is installed (pip install anthropic); credentials come from the saved key
(CONF/assistant.json, mode 0600) or the SDK's normal sources (ANTHROPIC_API_KEY, `ant auth login`).
Conversations live in memory only."""
import json
import os
import secrets
import threading
import time

from kubeock.core import CONF, CONTAINERS, INFO, LOCK, RemoteError, servers

CFG_JSON = os.path.join(CONF, "assistant.json")
MODEL = "claude-opus-5-5"
MAX_ROUNDS = 8
CONV = {}                         # conversation id -> {"messages": [...], "t": time}
_LOCK = threading.Lock()

SYSTEM = """You are the assistant inside Kubeock, a desktop dashboard that manages the user's servers over SSH: Docker containers, PM2 processes and Kubernetes clusters.
Answer questions about their infrastructure using the read-only tools. Look things up rather than guessing; call several tools in parallel when they are independent.
You cannot change anything: no restarts, deletes, deploys or commands. When the user asks for a change, explain what to do and where in Kubeock (for example the Restart button of a container, the Pod troubleshooter, Deployments, Disk cleanup), or give the exact command for them to run.
Keep answers short and concrete: name the servers, containers, pods and numbers you found. Use short lists or a small table when it helps. If a tool fails or a server is unreachable, say so plainly."""


def _obj(props, req=()):
    return {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}


TOOLS = [
    {"name": "list_servers", "description": "All servers with state (ok / unreachable / ...), CPU %, memory %, disk %, uptime and running containers.",
     "input_schema": _obj({})},
    {"name": "list_containers", "description": "Docker containers (from the last check) with status, image, ports and compose project. Optionally only one server, or only problems (stopped, crashed, restarting, unhealthy).",
     "input_schema": _obj({"server": {"type": "string", "description": "server name; empty for all"}, "problems_only": {"type": "boolean"}}, ["server", "problems_only"])},
    {"name": "list_pm2", "description": "PM2 processes with status, restart count and unstable restarts. Optionally one server.",
     "input_schema": _obj({"server": {"type": "string"}}, ["server"])},
    {"name": "list_clusters", "description": "Kubernetes clusters Kubeock knows, with their ids (needed by the other Kubernetes tools).",
     "input_schema": _obj({})},
    {"name": "k8s_problems", "description": "Unhealthy pods of a cluster with the diagnosis (CrashLoopBackOff, OOMKilled, image pull errors, unschedulable, ...), restart counts and suggested fixes.",
     "input_schema": _obj({"cluster_id": {"type": "string"}, "namespace": {"type": "string", "description": "empty for all"}}, ["cluster_id", "namespace"])},
    {"name": "k8s_overview", "description": "Cluster overview: nodes (ready, CPU/memory use), pods per namespace (ok / warning / failing), workloads.",
     "input_schema": _obj({"cluster_id": {"type": "string"}}, ["cluster_id"])},
    {"name": "search_logs", "description": "Search logs on servers (Docker containers, PM2, system journal) or in a cluster's pods. Returns the newest matching lines.",
     "input_schema": _obj({"query": {"type": "string", "description": "text to find; empty for the latest lines"},
                           "sources": {"type": "array", "items": {"type": "string", "enum": ["docker", "pm2", "journal", "k8s"]}},
                           "servers": {"type": "array", "items": {"type": "string"}, "description": "empty for all servers"},
                           "cluster_id": {"type": "string", "description": "for the k8s source"},
                           "minutes": {"type": "integer", "description": "how far back, 1-10080"},
                           "level": {"type": "string", "enum": ["", "warn", "error"]},
                           "name": {"type": "string", "description": "only containers / processes / pods whose name contains this"}},
                          ["query", "sources", "servers", "cluster_id", "minutes", "level", "name"])},
    {"name": "metrics", "description": "CPU / memory / disk history of servers over the last 24 h (averages, maxima) and the disk-full forecast.",
     "input_schema": _obj({})},
    {"name": "monitors", "description": "Uptime monitors (websites, APIs, SSL certificates): status, uptime %, response time, errors, days until certificates expire.",
     "input_schema": _obj({})},
    {"name": "activity", "description": "Recent changes made through Kubeock (restarts, deploys, edits, cleanups) - who did what, when, and whether it worked.",
     "input_schema": _obj({"limit": {"type": "integer"}}, ["limit"])},
]
for t in TOOLS:
    t["strict"] = True


def cfg():
    try:
        v = json.load(open(CFG_JSON))
        return {"on": bool(v.get("on")), "key": v.get("key") or "", "model": v.get("model") or MODEL}
    except (OSError, ValueError):
        return {"on": False, "key": "", "model": MODEL}


def save_cfg(c):
    os.makedirs(CONF, exist_ok=True)
    tmp = CFG_JSON + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(c, f)
    os.replace(tmp, CFG_JSON)


def sdk():
    try:
        import anthropic
        return anthropic
    except ImportError:
        return None


def client(c):
    a = sdk()
    if a is None:
        raise RemoteError("the AI assistant needs the anthropic Python package: pip install anthropic (then restart Kubeock)")
    return a.Anthropic(api_key=c["key"]) if c["key"] else a.Anthropic()


# ---------------- read-only tools ----------------
def _cut(v, n=60000):
    s = json.dumps(v, default=str)
    return s if len(s) <= n else s[:n] + ' …(cut)'


def tool(name, a):
    if name == "list_servers":
        out = []
        for s in servers():
            i = INFO.get(s) or {}
            m = i.get("m") or {}
            out.append({"server": s, "state": i.get("state", "not checked"), "error": i.get("error") or None,
                        "cpu_pct": round(m["load"] / m["nproc"] * 100) if m.get("load") is not None and m.get("nproc") else None,
                        "mem_pct": m.get("mem"), "disk_pct": m.get("disk"), "uptime_h": round(m["uptime"] / 3600, 1) if m.get("uptime") else None,
                        "containers_running": m.get("run"), "containers_all": m.get("all")})
        return out
    if name == "list_containers":
        with LOCK:
            cs = list(CONTAINERS.values())
        cs = [c for c in cs if (not a.get("server") or c["server"] == a["server"]) and not c["name"].startswith("k8s_")]
        if a.get("problems_only"):
            cs = [c for c in cs if not c["running"] or "unhealthy" in c["status"] or c["status"].startswith("Restarting")]
        return [{k: c.get(k) for k in ("server", "name", "status", "image", "ports", "project", "service")} for c in cs[:400]]
    if name == "list_pm2":
        from kubeock.pm2 import PM2
        out = []
        for s, dd in PM2.items():
            if a.get("server") and s != a["server"]:
                continue
            for dm in dd.get("daemons", []):
                for p in dm.get("procs", []):
                    out.append({"server": s, "user": dm.get("user"), "name": p.get("name"), "status": p.get("status"),
                                "restarts": p.get("restarts"), "unstable_restarts": p.get("unstable"), "cpu": p.get("cpu"), "memory": p.get("mem")})
        return out[:400]
    if name == "list_clusters":
        from kubeock import k8s as K8S
        return [{"cluster_id": c["id"], "name": c["name"]} for c in K8S.r_clusters({}).get("clusters", []) if not c.get("hidden")]
    if name == "k8s_problems":
        from kubeock.k8sdiag import r_k8s_diag
        r = r_k8s_diag({"cid": a["cluster_id"], "ns": a.get("namespace", "")})
        return {"pods_checked": r["total"], "unhealthy": [{"pod": f"{p['ns']}/{p['name']}", "restarts": p["restarts"],
                                                            "problems": [{**{k: x[k] for k in ("title", "why", "evidence")}, "fix": x["fixes"][0]} for x in p["problems"]]} for p in r["pods"][:60]]}
    if name == "k8s_overview":
        from kubeock import k8s as K8S
        r = K8S.r_overview({"cid": a["cluster_id"], "ns": ""})
        return {k: r.get(k) for k in ("nodes", "ready", "pods", "phase", "workloads", "namespaces", "nodelist")}
    if name == "search_logs":
        from kubeock.logsx import r_logsearch
        src = [s for s in a.get("sources") or [] if s in ("docker", "pm2", "journal", "k8s")] or ["docker", "pm2"]
        r = r_logsearch({"q": a.get("query", ""), "sources": src, "servers": a.get("servers") or servers(), "cid": a.get("cluster_id", ""),
                         "since": a.get("minutes") or 60, "level": a.get("level", ""), "name": a.get("name", ""), "limit": 50})
        return {"total": r["total"], "notes": r["notes"], "lines": [{"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(h["t"])) if h["t"] else None,
                                                                       "where": f"{h['server']} {h['src']} {h['name']}", "line": h["line"][:400]} for h in r["hits"][:150]]}
    if name == "metrics":
        from kubeock.metrics import r_metrics
        return [{k: s[k] for k in ("server", "last", "cpu24", "mem24", "full_in", "slope")} for s in r_metrics({"op": "summary"})["servers"]]
    if name == "monitors":
        from kubeock.monitors import r_monitors
        return [{"name": m["name"], "target": m.get("url") or f"{m.get('host')}:{m.get('port')}", "type": m["type"], "ok": (m.get("last") or {}).get("ok"),
                 "error": (m.get("last") or {}).get("err"), "uptime_24h": m.get("uptime"), "avg_ms": m.get("avg_ms"),
                 "ssl_days_left": (m.get("last") or {}).get("days")} for m in r_monitors({"op": "list"})["monitors"]]
    if name == "activity":
        from kubeock.audit import r_activity
        return r_activity({"limit": max(1, min(int(a.get("limit") or 30), 200))}).get("items", [])
    raise RemoteError(f"unknown tool {name}")


# ---------------- conversation ----------------
def ask(cid, question, c, make_client=client):
    """one user turn: the manual tool loop (read-only tools), up to MAX_ROUNDS model calls"""
    cl = make_client(c)
    with _LOCK:
        conv = CONV.setdefault(cid, {"messages": [], "t": time.time()})
    msgs = conv["messages"]
    start = len(msgs)
    msgs.append({"role": "user", "content": question})
    try:
        return _loop(cl, c, msgs)
    except Exception:
        del msgs[start:]          # a failed turn is dropped whole, so the next question starts from a complete history
        raise


def _loop(cl, c, msgs):
    calls, text = [], ""
    for _ in range(MAX_ROUNDS):
        r = cl.beta.messages.create(
            model=c["model"], max_tokens=16000, system=SYSTEM, tools=TOOLS, messages=msgs,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",    # a refusal is retried on a suitable model
        )
        msgs.append({"role": "assistant", "content": r.content})            # whole content, thinking blocks included, unchanged
        if r.stop_reason == "refusal":
            return {"text": "The model declined to answer this request.", "calls": calls, "stop": "refusal"}
        if r.stop_reason == "pause_turn":
            continue
        uses = [b for b in r.content if b.type == "tool_use"]
        text = "\n".join(b.text for b in r.content if b.type == "text").strip()
        if r.stop_reason != "tool_use" or not uses:
            return {"text": text or "(no answer)", "calls": calls, "stop": r.stop_reason}
        results = []
        for u in uses:                                                     # every result in one user message
            t0 = time.time()
            try:
                out, err = _cut(tool(u.name, u.input or {})), False
            except Exception as e:                                         # noqa: BLE001 - the model is told and can try something else
                out, err = f"Error: {e}", True
            calls.append({"tool": u.name, "input": u.input, "ok": not err, "ms": int((time.time() - t0) * 1000)})
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": out, **({"is_error": True} if err else {})})
        msgs.append({"role": "user", "content": results})
    return {"text": (text + "\n\n" if text else "") + "(stopped after too many lookups - ask a narrower question)", "calls": calls, "stop": "rounds"}


def r_assistant(d):
    op = d.get("op", "status")
    c = cfg()
    if op == "status":
        return {"on": c["on"], "sdk": sdk() is not None, "has_key": bool(c["key"]) or bool(os.environ.get("ANTHROPIC_API_KEY")), "model": c["model"]}
    if op == "cfg":
        n = {"on": bool(d.get("on")), "key": c["key"], "model": str(d.get("model") or c["model"] or MODEL)[:80]}
        if d.get("key") is not None and str(d.get("key")).strip():
            n["key"] = str(d["key"]).strip()
        if d.get("forget_key"):
            n["key"] = ""
        save_cfg(n)
        return {"on": n["on"], "has_key": bool(n["key"]) or bool(os.environ.get("ANTHROPIC_API_KEY")), "model": n["model"]}
    if op == "new":
        cid = secrets.token_hex(6)
        CONV[cid] = {"messages": [], "t": time.time()}
        return {"id": cid}
    if op == "forget":
        CONV.pop(d.get("id"), None)
        return {}
    if op == "ask":
        if not c["on"]:
            raise RemoteError("the AI assistant is off - turn it on first")
        q = str(d.get("q") or "").strip()[:4000]
        if not q:
            raise RemoteError("ask a question")
        cid = d.get("id") if d.get("id") in CONV else secrets.token_hex(6)
        a = sdk()
        try:
            res = ask(cid, q, c)
        except RemoteError:
            raise
        except Exception as e:                                             # noqa: BLE001 - SDK errors, typed below when the package is there
            if a is not None and isinstance(e, a.AuthenticationError):
                raise RemoteError("the API key was rejected - check it in the assistant settings")
            if a is not None and isinstance(e, a.RateLimitError):
                raise RemoteError("rate limited by the API - try again in a minute")
            if a is not None and isinstance(e, a.APIConnectionError):
                raise RemoteError("cannot reach the Anthropic API - check the internet connection")
            if a is not None and isinstance(e, a.APIStatusError):
                raise RemoteError(f"API error {e.status_code}: {getattr(e, 'message', e)}")
            raise RemoteError(str(e))
        return {"id": cid, **res}
    raise RemoteError("bad op")


ROUTES = {"/api/assistant": r_assistant}
