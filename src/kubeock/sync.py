"""Move Kubeock's setup to another computer: one file, encrypted with a password you choose.

Export: servers, groups, tags, protected / always-connected lists, defaults for new servers, settings, saved
commands (snippets), workflows, Kubernetes cluster settings and the vault (which stays locked by its own master
password inside). Not exported: the app lock PIN, AI / alert keys and tokens, history, metrics.
Import: shows what is inside first; the files you pick replace the ones here, and the old ones are kept in
CONF/sync-backup-<date>/. No cloud: carry the file any way you like (USB, chat, mail).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import time

from kubeock.core import CONF, RemoteError
from kubeock.vault import _kdf, chacha20

LABEL = b"kubeock-sync-1"
FILES = {"servers": "Server list", "servers.json": "Servers added in Kubeock", "layout.json": "Groups and page layout",
         "tags.json": "Tags", "protected.json": "Protected servers", "keep.json": "Always-connected servers",
         "defaults.json": "Defaults for new servers", "settings.json": "Settings (theme, connections)",
         "commands.json": "Saved commands / snippets", "workflows.json": "Workflows",
         "k8s.json": "Kubernetes cluster settings", "vault.json": "Vault (still locked by its master password)"}
MAX = 20 * 1024 * 1024


def _b(x):
    return base64.b64encode(x).decode()


def _pw(d):
    pw = str(d.get("password") or "")
    if len(pw) < 8:
        raise RemoteError("use a password of at least 8 characters")
    return pw


def _open_bundle(d):
    raw = d.get("data") or ""
    if not isinstance(raw, str) or len(raw) > MAX * 2:
        raise RemoteError("not a Kubeock sync file")
    try:
        f = json.loads(raw)
        assert f.get("kind") == "kubeock-sync" and f.get("v") == 1
        salt, nonce, ct, mac = (base64.b64decode(f[k]) for k in ("salt", "nonce", "ct", "mac"))
    except Exception:
        raise RemoteError("not a Kubeock sync file")
    ek, mk = _kdf(_pw(d), salt)
    if not hmac.compare_digest(hmac.new(mk, LABEL + salt + nonce + ct, hashlib.sha256).digest(), mac):
        raise RemoteError("wrong password (or the file was changed)")
    return json.loads(chacha20(ek, nonce, ct))


def _summary(name, text):
    try:
        if name == "servers":
            return f"{len([l for l in text.splitlines() if l.strip() and not l.strip().startswith('#')])} servers"
        v = json.loads(text)
        if name == "layout.json":
            return f"{sum(len(p.get('groups', [])) for p in v.values() if isinstance(p, dict))} groups"
        if name == "vault.json":
            return "encrypted"
        if isinstance(v, (list, dict)):
            return f"{len(v)} entries"
    except Exception:
        pass
    return ""


def r_sync(d):
    op = d.get("op", "list")
    if op == "list":
        return {"files": [{"name": n, "label": l, "here": os.path.exists(os.path.join(CONF, n))} for n, l in FILES.items()]}
    if op == "export":
        pw = _pw(d)
        files = {}
        for n in FILES:
            p = os.path.join(CONF, n)
            if os.path.isfile(p) and os.path.getsize(p) <= MAX:
                files[n] = open(p, encoding="utf-8", errors="replace").read()
        if not files:
            raise RemoteError("nothing to export yet")
        from kubeock import __version__
        inner = json.dumps({"files": files, "made": int(time.time()), "from": socket.gethostname()[:60], "version": __version__}).encode()
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        ek, mk = _kdf(pw, salt)
        ct = chacha20(ek, nonce, inner)
        mac = hmac.new(mk, LABEL + salt + nonce + ct, hashlib.sha256).digest()
        out = {"kind": "kubeock-sync", "v": 1, "kdf": "scrypt-n15-r8-p1", "salt": _b(salt), "nonce": _b(nonce), "ct": _b(ct), "mac": _b(mac)}
        return {"data": json.dumps(out), "count": len(files), "name": time.strftime("kubeock-sync-%Y%m%d-%H%M.kbsync")}
    if op == "inspect":
        b = _open_bundle(d)
        return {"made": b.get("made"), "from": b.get("from"), "version": b.get("version"),
                "files": [{"name": n, "label": FILES[n], "info": _summary(n, t), "here": os.path.exists(os.path.join(CONF, n))}
                          for n, t in b.get("files", {}).items() if n in FILES]}
    if op == "import":
        b = _open_bundle(d)
        pick = [n for n in (d.get("files") or []) if n in FILES and n in b.get("files", {})]
        if not pick:
            raise RemoteError("pick what to import")
        bak = os.path.join(CONF, time.strftime("sync-backup-%Y%m%d-%H%M%S"))
        os.makedirs(bak, mode=0o700, exist_ok=True)
        for n in pick:
            p = os.path.join(CONF, n)
            if os.path.exists(p):
                os.replace(p, os.path.join(bak, n))
            fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(b["files"][n])
            os.replace(p + ".tmp", p)
        return {"imported": pick, "backup": bak}
    raise RemoteError("bad op")


ROUTES = {"/api/sync": r_sync}
