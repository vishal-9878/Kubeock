"""Alert channels and maintenance mode.

Channels: Telegram (bot token + chat id), Slack / Discord incoming webhooks, or any webhook (JSON POST). New alerts
found by the page (smart alerts, monitors) are sent here by the page; servers in maintenance are left out.
Secrets (bot token, webhook URLs) stay in CONF/alerts.json (mode 0600), go to the page only masked and are never
written to the activity history."""
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from kubeock.core import CONF, RemoteError, servers

ALERTS_JSON = os.path.join(CONF, "alerts.json")
TYPES = ("telegram", "slack", "discord", "webhook")
_LOCK = threading.Lock()


def load():
    try:
        v = json.load(open(ALERTS_JSON))
        if isinstance(v, dict):
            v.setdefault("channels", [])
            v.setdefault("maint", {})
            return v
    except (OSError, ValueError):
        pass
    return {"channels": [], "maint": {}}


def save(v):
    os.makedirs(CONF, exist_ok=True)
    tmp = ALERTS_JSON + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(v, f, indent=2)
    os.replace(tmp, ALERTS_JSON)


def maint_now(v=None):
    v = v or load()
    now = time.time()
    return {s: t for s, t in v["maint"].items() if t > now}


def _mask(c):
    m = {k: c.get(k) for k in ("id", "type", "name", "on", "min", "chat")}
    if c.get("url"):
        u = urllib.parse.urlparse(c["url"])
        m["url"] = f"{u.scheme}://{u.netloc}/…" + (c["url"][-4:] if len(c["url"]) > 12 else "")
    if c.get("token"):
        m["token"] = "••••" + c["token"][-4:]
    return m


def _check_url(t, url):
    u = urllib.parse.urlparse(url or "")
    if u.scheme not in ("https", "http") or not u.netloc:
        raise RemoteError("enter the full webhook URL (https://…)")
    if t == "slack" and not (u.scheme == "https" and u.netloc == "hooks.slack.com"):
        raise RemoteError("a Slack webhook URL starts with https://hooks.slack.com/")
    if t == "discord" and not (u.scheme == "https" and u.netloc in ("discord.com", "discordapp.com") and u.path.startswith("/api/webhooks/")):
        raise RemoteError("a Discord webhook URL starts with https://discord.com/api/webhooks/")


def _text(alerts, title="Kubeock"):
    icon = {"bad": "⛔", "warn": "⚠️", "info": "ℹ️", "ok": "✅"}
    lines = [f"{icon.get(a.get('lv'), '•')} {a.get('t', '')}" + (f" — {a['s']}" if a.get("s") else "") for a in alerts[:15]]
    if len(alerts) > 15:
        lines.append(f"…and {len(alerts) - 15} more")
    return f"{title}\n" + "\n".join(lines)


def _post(url, body, timeout=8):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "Kubeock"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        raise RemoteError(f"HTTP {e.code}: {e.read(300).decode('utf-8', 'replace').strip()}")
    except (urllib.error.URLError, OSError) as e:
        raise RemoteError(str(getattr(e, "reason", e)))


def send(c, alerts, title="Kubeock"):
    txt = _text(alerts, title)
    if c["type"] == "telegram":
        return _post(f"https://api.telegram.org/bot{c['token']}/sendMessage",
                     {"chat_id": c["chat"], "text": txt, "disable_web_page_preview": True})
    if c["type"] == "slack":
        return _post(c["url"], {"text": txt})
    if c["type"] == "discord":
        return _post(c["url"], {"content": txt[:1900]})
    return _post(c["url"], {"source": "kubeock", "title": title, "text": txt,
                            "alerts": [{k: a.get(k) for k in ("lv", "t", "s")} for a in alerts[:50]]})


def r_alerts(d):
    op = d.get("op", "get")
    with _LOCK:
        v = load()
        if op == "get":
            return {"channels": [_mask(c) for c in v["channels"]], "maint": maint_now(v)}
        if op == "save_channel":
            t = d.get("type")
            if t not in TYPES:
                raise RemoteError("choose a channel type")
            old = next((c for c in v["channels"] if c["id"] == d.get("id")), None) if d.get("id") else None
            c = {"id": old["id"] if old else secrets.token_hex(4), "type": t, "name": str(d.get("name") or t.capitalize())[:60],
                 "on": d.get("on", True) is not False, "min": "bad" if d.get("min") == "bad" else "warn"}
            if t == "telegram":
                c["token"] = str(d.get("token") or (old or {}).get("token") or "").strip()
                c["chat"] = str(d.get("chat") or "").strip()
                if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", c["token"]):
                    raise RemoteError("the bot token looks like 123456789:AA… (from @BotFather)")
                if not re.fullmatch(r"-?\d{3,}|@[A-Za-z0-9_]{4,}", c["chat"]):
                    raise RemoteError("chat id: a number like 123456789 / -100… or @channelname")
            else:
                c["url"] = str(d.get("url") or (old or {}).get("url") or "").strip()
                _check_url(t, c["url"])
            v["channels"] = [x for x in v["channels"] if x["id"] != c["id"]] + [c]
            save(v)
            return {"channel": _mask(c)}
        if op == "delete_channel":
            v["channels"] = [x for x in v["channels"] if x["id"] != d.get("id")]
            save(v)
            return {}
        if op == "maint_set":
            s = d.get("server")
            if s not in servers():
                raise RemoteError("unknown server")
            mins = max(0, min(int(d.get("minutes") or 0), 30 * 24 * 60))
            v["maint"] = maint_now(v)
            if mins:
                v["maint"][s] = time.time() + mins * 60
            else:
                v["maint"].pop(s, None)
            save(v)
            return {"maint": v["maint"]}
        chans = list(v["channels"])
    if op == "test":
        c = next((x for x in chans if x["id"] == d.get("id")), None)
        if not c:
            raise RemoteError("channel not found")
        send(c, [{"lv": "info", "t": "Test message from Kubeock", "s": "alerts reach this channel"}], "Kubeock test")
        return {"sent": True}
    if op == "notify":
        m = maint_now()
        al = [a for a in (d.get("alerts") or []) if isinstance(a, dict) and a.get("server") not in m][:50]
        res = []
        for c in chans:
            if not c.get("on"):
                continue
            mine = [a for a in al if a.get("lv") == "bad" or (c.get("min") != "bad" and a.get("lv") == "warn")]
            if not mine:
                continue
            try:
                send(c, mine)
                res.append({"id": c["id"], "ok": True, "n": len(mine)})
            except RemoteError as e:
                res.append({"id": c["id"], "ok": False, "error": str(e)[:200]})
        return {"sent": res}
    raise RemoteError("bad op")


ROUTES = {"/api/alerts": r_alerts}
