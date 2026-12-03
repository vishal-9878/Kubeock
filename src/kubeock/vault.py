"""Secrets & SSH vault.

Secrets (passwords, tokens, .env files, certificates, notes) are kept encrypted in CONF/vault.json with a master
password that is never stored: scrypt(master) -> 64 bytes = ChaCha20 key + HMAC-SHA256 key (encrypt-then-MAC,
fresh random nonce on every save). Only the Python standard library is used (ChaCha20 per RFC 8439, checked
against its test vector in the tests). While unlocked the key lives in memory only; it is forgotten on Lock,
after VAULT_IDLE seconds without use, and when Kubeock quits. Values go to the page only when you reveal / copy one.

SSH keys: lists the public keys in ~/.ssh, makes new ed25519 keys, and adds a public key to a server's
authorized_keys. Private keys are never read or sent anywhere."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import subprocess
import threading
import time

from kubeock.core import CONF, HOME, RemoteError, guard, q, servers, ssh

VAULT_JSON = os.path.join(CONF, "vault.json")
VAULT_IDLE = 15 * 60
V = {"key": None, "items": None, "t": 0}
_LOCK = threading.Lock()
KINDS = ("secret", "env", "cert", "note", "login")


# ---------------- ChaCha20 (RFC 8439) ----------------
def _rotl(v, c):
    return ((v << c) & 0xffffffff) | (v >> (32 - c))


def _qr(s, a, b, c, d):
    s[a] = (s[a] + s[b]) & 0xffffffff; s[d] = _rotl(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & 0xffffffff; s[b] = _rotl(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b]) & 0xffffffff; s[d] = _rotl(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & 0xffffffff; s[b] = _rotl(s[b] ^ s[c], 7)


def _block(key, counter, nonce):
    st = [0x61707865, 0x3320646e, 0x79622d32, 0x6b206574] + list(struct.unpack("<8L", key)) + [counter] + list(struct.unpack("<3L", nonce))
    w = st[:]
    for _ in range(10):
        _qr(w, 0, 4, 8, 12); _qr(w, 1, 5, 9, 13); _qr(w, 2, 6, 10, 14); _qr(w, 3, 7, 11, 15)
        _qr(w, 0, 5, 10, 15); _qr(w, 1, 6, 11, 12); _qr(w, 2, 7, 8, 13); _qr(w, 3, 4, 9, 14)
    return struct.pack("<16L", *((w[i] + st[i]) & 0xffffffff for i in range(16)))


def chacha20(key, nonce, data, counter=1):
    out = bytearray()
    for i in range(0, len(data), 64):
        ks = _block(key, counter + i // 64, nonce)
        out += bytes(x ^ y for x, y in zip(data[i:i + 64], ks))
    return bytes(out)


# ---------------- vault file ----------------
def _kdf(pw, salt):
    k = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=64)
    return k[:32], k[32:]


def _b(x):
    return base64.b64encode(x).decode()


def _ub(x):
    return base64.b64decode(x)


def _seal(key, salt, items):
    ek, mk = key
    nonce = secrets.token_bytes(12)
    ct = chacha20(ek, nonce, json.dumps(items).encode())
    mac = hmac.new(mk, b"vexora-vault-1" + salt + nonce + ct, hashlib.sha256).digest()
    return {"v": 1, "kdf": "scrypt-n15-r8-p1", "salt": _b(salt), "nonce": _b(nonce), "ct": _b(ct), "mac": _b(mac)}


def _open(key, f):
    ek, mk = key
    salt, nonce, ct = _ub(f["salt"]), _ub(f["nonce"]), _ub(f["ct"])
    mac = hmac.new(mk, b"vexora-vault-1" + salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, _ub(f["mac"])):
        raise RemoteError("wrong master password (or the vault file was changed)")
    return json.loads(chacha20(ek, nonce, ct))


def _read():
    try:
        return json.load(open(VAULT_JSON))
    except FileNotFoundError:
        return None
    except ValueError:
        raise RemoteError("the vault file is damaged")


def _write(f):
    os.makedirs(CONF, exist_ok=True)
    tmp = VAULT_JSON + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(f, fh)
    os.replace(tmp, VAULT_JSON)


def _lock_now():
    V.update(key=None, items=None, t=0, salt=None)


def _need():
    if V["key"] and time.time() - V["t"] > VAULT_IDLE:
        _lock_now()
    if not V["key"]:
        raise RemoteError("vault is locked")
    V["t"] = time.time()


def _save():
    _write(_seal(V["key"], V["salt"], V["items"]))


def _pub(it):
    return {**{k: it.get(k) for k in ("id", "name", "kind", "tags", "user", "url", "t")}, "size": len(it.get("value") or "")}


def r_vault(d):
    op = d.get("op", "status")
    with _LOCK:
        f = _read()
        if op == "status":
            if V["key"] and time.time() - V["t"] > VAULT_IDLE:
                _lock_now()
            return {"exists": f is not None, "unlocked": bool(V["key"]), "idle": VAULT_IDLE}
        if op == "create":
            if f is not None:
                raise RemoteError("a vault already exists")
            pw = d.get("password") or ""
            if len(pw) < 8:
                raise RemoteError("use at least 8 characters for the master password")
            salt = secrets.token_bytes(16)
            V.update(key=_kdf(pw, salt), salt=salt, items=[], t=time.time())
            _save()
            return {"unlocked": True}
        if op == "unlock":
            if f is None:
                raise RemoteError("no vault yet")
            salt = _ub(f["salt"])
            key = _kdf(d.get("password") or "", salt)
            items = _open(key, f)
            V.update(key=key, salt=salt, items=items, t=time.time())
            return {"unlocked": True}
        if op == "lock":
            _lock_now()
            return {"unlocked": False}
        _need()
        if op == "list":
            return {"items": [_pub(i) for i in sorted(V["items"], key=lambda i: i["name"].lower())]}
        if op == "get":
            it = next((i for i in V["items"] if i["id"] == d.get("id")), None)
            if not it:
                raise RemoteError("not found")
            return {"item": {**_pub(it), "value": it.get("value", "")}}
        if op == "save":
            name = str(d.get("name") or "").strip()[:100]
            if not name:
                raise RemoteError("give it a name")
            kind = d.get("kind") if d.get("kind") in KINDS else "secret"
            val = str(d.get("value") if d.get("value") is not None else "")
            if len(val) > 200000:
                raise RemoteError("too long (max 200 KB)")
            iid = d.get("id") or secrets.token_hex(6)
            old = next((i for i in V["items"] if i["id"] == iid), None)
            it = {"id": iid, "name": name, "kind": kind, "tags": [str(t)[:30] for t in (d.get("tags") or [])][:10],
                  "user": str(d.get("user") or "")[:200], "url": str(d.get("url") or "")[:300], "t": time.time(),
                  "value": val if (d.get("value") is not None or not old) else old.get("value", "")}
            V["items"] = [i for i in V["items"] if i["id"] != iid] + [it]
            _save()
            return {"item": _pub(it)}
        if op == "delete":
            V["items"] = [i for i in V["items"] if i["id"] != d.get("id")]
            _save()
            return {}
        if op == "passwd":
            if len(d.get("new") or "") < 8:
                raise RemoteError("use at least 8 characters for the new master password")
            _open(_kdf(d.get("password") or "", V["salt"]), f)     # the current one must be right
            salt = secrets.token_bytes(16)
            V.update(key=_kdf(d["new"], salt), salt=salt)
            _save()
            return {}
        raise RemoteError("bad op")


# ---------------- SSH keys ----------------
SSHDIR = os.path.join(HOME, ".ssh")
KEYNAME = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _fp(path):
    try:
        p = subprocess.run(["ssh-keygen", "-lf", path], capture_output=True, text=True, timeout=10)
        return p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def r_sshkeys(d):
    op = d.get("op", "list")
    if op == "list":
        keys = []
        try:
            names = sorted(os.listdir(SSHDIR))
        except FileNotFoundError:
            names = []
        for n in names:
            if not n.endswith(".pub"):
                continue
            p = os.path.join(SSHDIR, n)
            try:
                pub = open(p).read().strip()
            except OSError:
                continue
            parts = pub.split()
            fp = _fp(p).split()
            keys.append({"name": n[:-4], "type": parts[0] if parts else "", "comment": " ".join(parts[2:]) if len(parts) > 2 else "",
                         "public": pub, "bits": fp[0] if fp else "", "fingerprint": fp[1] if len(fp) > 1 else "",
                         "private": os.path.exists(p[:-4]), "t": os.path.getmtime(p)})
        return {"keys": keys, "dir": SSHDIR}
    if op == "generate":
        name = str(d.get("name") or "")
        if not KEYNAME.fullmatch(name):
            raise RemoteError("key name: letters, digits, . _ - only")
        path = os.path.join(SSHDIR, name)
        if os.path.exists(path) or os.path.exists(path + ".pub"):
            raise RemoteError(f"{path} already exists - pick another name")
        os.makedirs(SSHDIR, mode=0o700, exist_ok=True)
        comment = re.sub(r"[^\w@.\- ]", "", str(d.get("comment") or "kubeock"))[:80] or "kubeock"
        pw = d.get("passphrase") or ""
        try:
            p = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-f", path, "-N", pw, "-C", comment],
                               capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        except OSError:
            raise RemoteError("ssh-keygen is not installed on this computer")
        if p.returncode != 0:
            raise RemoteError(p.stderr.strip() or "ssh-keygen failed")
        return {"name": name, "public": open(path + ".pub").read().strip()}
    if op == "install":
        srv, name = d.get("server"), str(d.get("name") or "")
        if srv not in servers():
            raise RemoteError("unknown server")
        if not KEYNAME.fullmatch(name):
            raise RemoteError("bad key name")
        pub = open(os.path.join(SSHDIR, name + ".pub")).read().strip()
        if not re.fullmatch(r"(ssh-|ecdsa-|sk-)[\w@.-]+ [A-Za-z0-9+/=]+( [^\n]*)?", pub):
            raise RemoteError("that does not look like a public key")
        guard(d, srv, f"add an SSH key to {srv}")
        script = ("umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
                  f"if grep -qF {q(pub.split()[1])} ~/.ssh/authorized_keys; then echo already there; "
                  f"else printf '%s\\n' {q(pub)} >> ~/.ssh/authorized_keys && echo added; fi")
        rc, out, err = ssh(srv, "sh -c " + q(script), timeout=30)
        if rc != 0:
            raise RemoteError(err.strip() or "ssh failed")
        return {"output": out.decode("utf-8", "replace").strip()}
    raise RemoteError("bad op")


ROUTES = {"/api/vault": r_vault, "/api/sshkeys": r_sshkeys}
