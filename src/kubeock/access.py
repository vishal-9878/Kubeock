"""Protected servers, always-connected servers and the app lock (PIN)."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (CONF, KEEP, RemoteError, _write_json, guard, probe, protected, save_keep, save_protected, servers,
    ssh_close)


def r_protect(d):
    s, on = d.get("server"), bool(d.get("on"))
    if s not in servers():
        raise RemoteError("unknown server")
    p = protected()
    if not on and s in p:
        guard(d, s, "turn off protection")
    (p.add if on else p.discard)(s)
    save_protected(p)
    return {"on": on}


def r_keep(d):
    s, on = d.get("server"), bool(d.get("on"))
    if s not in servers():
        raise RemoteError("unknown server")
    (KEEP.add if on else KEEP.discard)(s)
    save_keep()
    ssh_close(s)             # the open connection was made with the old setting
    if on:
        threading.Thread(target=probe, args=(s,), daemon=True).start()
    return {"on": on}


def r_disconnect(d):
    """Close the SSH connection of one server and forget what Kubeock remembers about it (sudo password, status,
    host details), so the next action connects from scratch. reconnect=1 connects again right away."""
    from .core import HOSTS, INFO, SUDO_PW, ssh_close
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    ssh_close(s)
    had_pw = SUDO_PW.pop(s, None) is not None
    INFO.pop(s, None)
    HOSTS.pop(s, None)
    res = {"forgot_sudo": had_pw}
    if d.get("reconnect"):
        t0 = time.time()
        probe(s)
        i = INFO.get(s, {})
        res.update(state=i.get("state"), error=i.get("error", ""), ms=int((time.time() - t0) * 1000))
    from .core import server_list
    res["entry"] = next((x for x in server_list() if x["name"] == s), None)
    return res


def _is_open(s):
    """Is the shared SSH connection of this server open? Asks the local control socket only (no network)."""
    from .core import IS_WIN, SSH, target
    if IS_WIN:
        return False
    try:
        return subprocess.run(SSH + ["-O", "check"] + target(s), capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def r_conns(d):
    """Several servers at once. op=status: which have an open connection (local check, nothing is sent to them).
    op=disconnect: close and forget like r_disconnect. op=connect: connect to each (8 at a time)."""
    from concurrent.futures import ThreadPoolExecutor
    from .core import HOSTS, INFO, SUDO_PW, ssh_close
    known = servers()
    op = d.get("op") or "status"
    if op in ("all_status", "all_off"):
        return _everything(known, op == "all_off")
    names = [s for s in (d.get("servers") or []) if s in known]
    if op == "status":
        with ThreadPoolExecutor(16) as ex:
            return {"connected": [s for s, ok in zip(names, ex.map(_is_open, names)) if ok]}
    if len(names) > 500:
        raise RemoteError("too many servers (max 500)")
    if op == "disconnect":
        def one(s):
            ssh_close(s)
            SUDO_PW.pop(s, None)
            INFO.pop(s, None)
            HOSTS.pop(s, None)
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(one, names))
        return {"closed": len(names)}
    if op == "connect":
        def one(s):
            try:
                probe(s)
            except Exception as e:
                INFO[s] = {"state": "unreachable", "error": str(e)}
            i = INFO.get(s, {})
            return {"name": s, "state": i.get("state"), "error": i.get("error", "")}
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(one, names))
        bad = [r for r in res if r["state"] in (None, "unreachable", "error")]
        return {"results": res, "ok": len(res) - len(bad), "failed": bad}
    raise RemoteError("unknown op")


def _everything(known, off):
    """The 'Disconnect everything' button. all_status: what is open now (local checks only, nothing is sent).
    all_off: close every server's SSH connection (clusters reached over SSH included), stop every Kubernetes
    port forward and every server tunnel, and forget sudo passwords / host details."""
    from concurrent.futures import ThreadPoolExecutor
    from .core import HOSTS, INFO, SUDO_PW, ssh_close
    from . import k8s, tunnels
    with ThreadPoolExecutor(16) as ex:
        open_ = [s for s, ok in zip(known, ex.map(_is_open, known)) if ok]
    pfs = [e for e in k8s.pf_list() if not e.get("dead")]
    with tunnels.TUN_LOCK:
        tun = [i for i, t in tunnels.TUNNELS.items() if t["proc"].poll() is None]
    if not off:
        with tunnels.TUN_LOCK:
            tl = [tunnels._tun_pub(i, tunnels.TUNNELS[i]) for i in tun if i in tunnels.TUNNELS]
        return {"servers": open_, "tunnels": tl,
                "forwards": [{k: e.get(k) for k in ("id", "cid", "kind", "ns", "name", "port", "local", "pname")} for e in pfs]}
    with k8s.PF_LOCK:                                    # port forwards first: they hold their own ssh / kubectl
        stopped = list(k8s.PF.values())
        k8s.PF.clear()
    for e in stopped:
        k8s._kill(e["proc"])
    with tunnels.TUN_LOCK:
        gone = list(tunnels.TUNNELS.values())
        tunnels.TUNNELS.clear()
    for t in gone:
        if t["proc"].poll() is None:
            t["proc"].terminate()

    def one(s):
        ssh_close(s)
        SUDO_PW.pop(s, None)
        INFO.pop(s, None)
        HOSTS.pop(s, None)
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(one, open_))
    for s in known:                                      # forgotten even when the connection had already closed
        SUDO_PW.pop(s, None)
    k8s.KMODE.clear()
    return {"servers": len(open_), "forwards": len(pfs), "tunnels": len(tun)}


# ---- app lock: a PIN asked when Kubeock starts and after some idle minutes ----
LOCK_JSON = os.path.join(CONF, "lock.json")


def _load_lock():
    try:
        v = json.load(open(LOCK_JSON))
        return v if v.get("hash") and v.get("salt") else None
    except (OSError, ValueError, AttributeError):
        return None


APPLOCK = _load_lock()
LOCKED = APPLOCK is not None
LOCK_FAIL = {"n": 0, "until": 0.0}


def _pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def _pin_ok(pin):
    return bool(APPLOCK) and hmac.compare_digest(_pin_hash(str(pin or ""), APPLOCK["salt"]), APPLOCK["hash"])


def _pin_check(pin):
    """Wrong PINs: after 5 in a row, wait 30 s (doubling)."""
    now = time.time()
    if LOCK_FAIL["until"] > now:
        raise RemoteError(f"too many wrong PINs - try again in {int(LOCK_FAIL['until'] - now) + 1}s")
    if _pin_ok(pin):
        LOCK_FAIL["n"] = 0
        return
    LOCK_FAIL["n"] += 1
    if LOCK_FAIL["n"] >= 5:
        LOCK_FAIL["until"] = now + 30 * 2 ** min(6, LOCK_FAIL["n"] - 5)
    time.sleep(.6)
    raise RemoteError("wrong PIN")


def r_lock(d):
    global APPLOCK, LOCKED
    op = d.get("op", "status")
    if op == "unlock":
        if LOCKED:
            _pin_check(d.get("pin"))
            LOCKED = False
    elif op == "lock":
        if APPLOCK:
            LOCKED = True
    elif op in ("set", "off"):
        if LOCKED:
            raise RemoteError("locked")
        if APPLOCK:                   # changing or turning off needs the current PIN
            _pin_check(d.get("old"))
        if op == "off":
            APPLOCK = None
            try:
                os.remove(LOCK_JSON)
            except OSError:
                pass
        else:
            pin = str(d.get("pin") or "")
            if not re.fullmatch(r"\S{4,32}", pin):
                raise RemoteError("PIN: 4-32 characters, no spaces")
            try:
                idle = int(d.get("idle") if d.get("idle") is not None else (APPLOCK or {}).get("idle", 10))
            except (TypeError, ValueError):
                raise RemoteError("idle minutes must be a number")
            if not 0 <= idle <= 1440:
                raise RemoteError("idle minutes: 0-1440")
            salt = secrets.token_hex(16)
            APPLOCK = {"salt": salt, "hash": _pin_hash(pin, salt), "idle": idle}
            _write_json(LOCK_JSON, APPLOCK)
            os.chmod(LOCK_JSON, 0o600)
    elif op == "idle":
        if LOCKED or not APPLOCK:
            raise RemoteError("locked" if LOCKED else "app lock is off")
        idle = int(d.get("idle") or 0)
        if not 0 <= idle <= 1440:
            raise RemoteError("idle minutes: 0-1440")
        APPLOCK["idle"] = idle
        _write_json(LOCK_JSON, APPLOCK)
    return {"enabled": bool(APPLOCK), "locked": LOCKED, "idle": (APPLOCK or {}).get("idle", 10), "file": LOCK_JSON}
