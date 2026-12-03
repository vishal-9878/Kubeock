"""Kubeconfig manager: see, add, update and remove the clusters of this computer's kubeconfig without editing YAML.

* Every file kubectl reads is shown (the KUBECONFIG list, or ~/.kube/config) plus the files of the managed folder
  (~/.kube/configs, or KUBEOCK_KUBE_DIR): one file per cluster, so adding, updating or deleting one cluster never
  touches the others. Kubeock adds that folder to the KUBECONFIG of its own kubectl (and of the kubectl terminals it
  opens); the page shows the line that does the same in your shell.
* For each context: server, user, how it logs in, and when the client certificate / CA expire. Names used in more than
  one file are flagged, because kubectl silently uses the first one (a second "kubernetes-admin" user is ignored).
* All writes go through kubectl itself (it owns the YAML format); nothing parses YAML here. Before every change the
  file is copied to CONF/kube-backups (last 15 per file), and any backup can be restored.
* Certificates, keys and tokens are never sent to the page: only names, URLs and expiry dates are.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time

from kubeock.core import CONF

ORIG_ENV = os.environ.get("KUBECONFIG")           # what the user's environment said, before we add the folder
BK_DIR = os.path.join(CONF, "kube-backups")
KEEP = 15
_LOCK = threading.Lock()
_CERTS = {}                                       # sha1(pem) -> cert info
_LIST = {"t": 0, "v": None}


class KCErr(Exception):
    pass


def kubectl():
    k = shutil.which("kubectl")
    if not k:
        raise KCErr("kubectl is not installed on this computer")
    return k


def managed_dir():
    return os.path.expanduser(os.environ.get("KUBEOCK_KUBE_DIR") or "~/.kube/configs")


def _managed_files():
    d = managed_dir()
    try:
        return sorted(os.path.join(d, f) for f in os.listdir(d)
                      if f.endswith((".yaml", ".yml", ".conf", ".config")) and not f.startswith(".")
                      and os.path.isfile(os.path.join(d, f)))
    except OSError:
        return []


def _base_files():
    if ORIG_ENV:
        return [os.path.expanduser(p) for p in ORIG_ENV.split(os.pathsep) if p.strip()]
    return [os.path.expanduser("~/.kube/config")]


def chain():
    out = []
    for p in _base_files() + _managed_files():
        a = os.path.abspath(p)
        if a not in out:
            out.append(a)
    return out


def apply_env():
    """Let Kubeock's kubectl (and the kubectl terminals it opens) also read the managed folder."""
    if _managed_files():
        os.environ["KUBECONFIG"] = os.pathsep.join(chain())
    elif ORIG_ENV is not None:
        os.environ["KUBECONFIG"] = ORIG_ENV
    else:
        os.environ.pop("KUBECONFIG", None)
    try:
        from kubeock import k8s as K8S
        K8S._CTX["v"] = None
    except Exception:
        pass
    _LIST["v"] = None


def shell_line():
    d = managed_dir().replace(os.path.expanduser("~"), "$HOME", 1)
    base = ":".join(p.replace(os.path.expanduser("~"), "$HOME", 1) for p in _base_files())
    return (f'export KUBECONFIG="{base}$(find "{d}" -maxdepth 1 -type f \\( -name \'*.yaml\' -o -name \'*.yml\' \\) '
            f'2>/dev/null | sort | sed \'s/^/:/\' | tr -d \'\\n\')"')


# ---------------- kubectl helpers ----------------
def _kc(args, path=None, timeout=20, env=None):
    cmd = [kubectl()] + (["--kubeconfig", path] if path else []) + args
    e = dict(os.environ, **(env or {}))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=e)
    except subprocess.TimeoutExpired:
        raise KCErr("kubectl took too long")
    if p.returncode != 0:
        raise KCErr((p.stderr or p.stdout or "kubectl failed").strip().splitlines()[-1][:400])
    return p.stdout


def _raw(path):
    """The file as JSON (with the secrets: stays in this process)."""
    j = json.loads(_kc(["config", "view", "--raw", "-o", "json"], path) or "{}")
    for k in ("clusters", "users", "contexts"):
        j[k] = j.get(k) or []
    return j


def _by(lst, name):
    return next((x for x in lst if x.get("name") == name), None)


def _tmpdir():
    os.makedirs(CONF, exist_ok=True)
    return tempfile.mkdtemp(prefix="kc-", dir=CONF)


def _write_tmp(d, name, text):
    p = os.path.join(d, name)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return p


def _atomic_write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".vxtmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def _yaml_of(cfg_json):
    """kubectl turns a JSON config into its normal YAML (and embeds any certificate given as a file path)."""
    d = _tmpdir()
    try:
        p = _write_tmp(d, "in.json", json.dumps(cfg_json))
        return _kc(["config", "view", "--raw", "--flatten"], p)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------- certificates ----------------
def _cert_info(pem):
    if not pem:
        return None
    h = hashlib.sha1(pem.encode() if isinstance(pem, str) else pem).hexdigest()
    if h in _CERTS:
        return _CERTS[h]
    txt = pem.decode("utf-8", "replace") if isinstance(pem, bytes) else pem
    m = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", txt, re.S)
    info = None
    if m:
        d = _tmpdir()
        try:
            p = _write_tmp(d, "c.pem", m.group(0) + "\n")
            na, subj = None, ""
            try:
                c = ssl._ssl._test_decode_cert(p)
                na = c.get("notAfter")
                subj = ", ".join(f"{k}={v}" for rdn in c.get("subject", ()) for k, v in rdn)
            except Exception:
                try:
                    o = subprocess.run(["openssl", "x509", "-noout", "-enddate", "-subject", "-in", p],
                                       capture_output=True, text=True, timeout=10).stdout
                    mm = re.search(r"notAfter=(.+)", o)
                    na = mm and mm.group(1).strip()
                    ms = re.search(r"subject=\s*(.+)", o)
                    subj = ms.group(1).strip() if ms else ""
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if na:
                t = ssl.cert_time_to_seconds(na)
                info = {"not_after": int(t), "days": round((t - time.time()) / 86400, 1), "subject": subj[:200]}
        except Exception:
            info = None
        finally:
            shutil.rmtree(d, ignore_errors=True)
    _CERTS[h] = info
    return info


def _pem_of(obj, data_key, file_key, base):
    v = obj.get(data_key)
    if v:
        try:
            return base64.b64decode(v).decode("utf-8", "replace")
        except Exception:
            return None
    f = obj.get(file_key)
    if f:
        f = f if os.path.isabs(f) else os.path.join(base, f)
        try:
            return open(f).read()
        except OSError:
            return None
    return None


def _auth(u):
    if u.get("exec"):
        c = os.path.basename(str(u["exec"].get("command") or "exec"))
        return {"kind": "exec", "label": f"command: {c}", "renews": True}
    if u.get("auth-provider"):
        return {"kind": "provider", "label": f"auth provider: {u['auth-provider'].get('name', '?')}", "renews": True}
    if u.get("client-certificate-data") or u.get("client-certificate"):
        return {"kind": "cert", "label": "client certificate"}
    if u.get("token") or u.get("tokenFile"):
        return {"kind": "token", "label": "token" + (" file" if u.get("tokenFile") else "")}
    if u.get("username"):
        return {"kind": "basic", "label": "username / password"}
    return {"kind": "none", "label": "no credentials"}


# ---------------- listing ----------------
def _file_view(path, cur_ctx):
    out = {"path": path, "managed": os.path.dirname(path) == os.path.abspath(managed_dir()), "exists": os.path.exists(path),
           "writable": os.access(path if os.path.exists(path) else os.path.dirname(path) or ".", os.W_OK),
           "contexts": [], "clusters": [], "users": [], "error": ""}
    if not out["exists"]:
        return out
    try:
        j = _raw(path)
    except Exception as e:
        out["error"] = str(e)
        return out
    base = os.path.dirname(path)
    hs = lambda x: hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()
    out["_h"] = {k: {x.get("name"): hs(x) for x in j[k]} for k in ("clusters", "users", "contexts")}
    out["clusters"] = [c.get("name") for c in j["clusters"]]
    out["users"] = [u.get("name") for u in j["users"]]
    out["file_current"] = j.get("current-context") or ""
    for c in j["contexts"]:
        cx = c.get("context") or {}
        cl = (_by(j["clusters"], cx.get("cluster")) or {}).get("cluster")
        us = (_by(j["users"], cx.get("user")) or {}).get("user")
        row = {"name": c.get("name"), "cluster": cx.get("cluster", ""), "user": cx.get("user", ""),
               "namespace": cx.get("namespace", ""), "current": c.get("name") == cur_ctx,
               "server": (cl or {}).get("server", ""), "missing": []}
        if cl is None:
            row["missing"].append("cluster")
        else:
            row["insecure"] = bool(cl.get("insecure-skip-tls-verify"))
            row["ca"] = _cert_info(_pem_of(cl, "certificate-authority-data", "certificate-authority", base))
        if us is None:
            row["missing"].append("user")
            row["auth"] = {"kind": "none", "label": "user missing"}
        else:
            row["auth"] = _auth(us)
            if row["auth"]["kind"] == "cert":
                row["cert"] = _cert_info(_pem_of(us, "client-certificate-data", "client-certificate", base))
        row["shared_cluster"] = sum(1 for x in j["contexts"] if (x.get("context") or {}).get("cluster") == row["cluster"]) > 1
        row["shared_user"] = sum(1 for x in j["contexts"] if (x.get("context") or {}).get("user") == row["user"]) > 1
        out["contexts"].append(row)
    return out


def listing(force=False):
    if not force and _LIST["v"] is not None and time.time() - _LIST["t"] < 30:
        return _LIST["v"]
    kubectl()
    try:
        cur = _kc(["config", "current-context"], timeout=10).strip()
    except KCErr:
        cur = ""
    files = [_file_view(p, cur) for p in chain()]
    # names defined in more than one file: kubectl uses the first one only
    seen = {"contexts": {}, "clusters": {}, "users": {}}
    for f in files:
        for kind in ("clusters", "users"):
            for n in f[kind]:
                seen[kind].setdefault(n, []).append(f["path"])
        for c in f["contexts"]:
            seen["contexts"].setdefault(c["name"], []).append(f["path"])
    for f in files:
        for c in f["contexts"]:
            sh = []
            for kind, n in (("contexts", c["name"]), ("clusters", c["cluster"]), ("users", c["user"])):
                owners = seen[kind].get(n) or []
                win = next((x for x in files if x["path"] == (owners or [""])[0]), None)
                same = win and win.get("_h", {}).get(kind, {}).get(n) == f.get("_h", {}).get(kind, {}).get(n)
                if len(owners) > 1 and owners[0] != f["path"] and not same:
                    sh.append({"kind": kind[:-1], "name": n, "winner": owners[0]})
            c["shadowed"] = sh
    exp = []
    for f in files:
        for c in f["contexts"]:
            for k, lbl in (("cert", "client certificate"), ("ca", "CA certificate")):
                ci = c.get(k)
                if ci and ci["days"] < 30:
                    exp.append({"ctx": c["name"], "path": f["path"], "what": lbl, "days": ci["days"]})
    for f in files:
        f.pop("_h", None)
    v = {"files": files, "current": cur, "dir": managed_dir(), "dir_in_use": bool(_managed_files()),
         "shell": shell_line(), "env": ORIG_ENV or "", "expiring": exp}
    _LIST.update(t=time.time(), v=v)
    return v


# ---------------- backups ----------------
def _bkey(path):
    return hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:10]


def backup(path, why):
    if not os.path.exists(path):
        return None
    d = os.path.join(BK_DIR, _bkey(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    dst = os.path.join(d, ts + ".yaml")
    shutil.copyfile(path, dst)
    os.chmod(dst, 0o600)
    meta_p = os.path.join(d, "meta.json")
    try:
        meta = json.load(open(meta_p))
    except (OSError, ValueError):
        meta = {"path": os.path.abspath(path), "items": {}}
    meta["items"][ts] = why[:160]
    names = sorted(meta["items"])
    for old in names[:-KEEP]:
        meta["items"].pop(old, None)
        try:
            os.remove(os.path.join(d, old + ".yaml"))
        except OSError:
            pass
    _atomic_write(meta_p, json.dumps(meta, indent=1))
    return ts


def backups():
    out = []
    try:
        keys = os.listdir(BK_DIR)
    except OSError:
        return out
    for k in keys:
        try:
            meta = json.load(open(os.path.join(BK_DIR, k, "meta.json")))
        except (OSError, ValueError):
            continue
        for ts, why in meta.get("items", {}).items():
            if os.path.exists(os.path.join(BK_DIR, k, ts + ".yaml")):
                out.append({"id": f"{k}/{ts}", "path": meta["path"], "ts": ts, "why": why,
                            "gone": not os.path.exists(meta["path"])})
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out[:200]


def restore(bid):
    m = re.fullmatch(r"([0-9a-f]{10})/([0-9-]{19})", str(bid or ""))
    if not m:
        raise KCErr("bad backup id")
    d = os.path.join(BK_DIR, m.group(1))
    meta = json.load(open(os.path.join(d, "meta.json")))
    src = os.path.join(d, m.group(2) + ".yaml")
    if not os.path.exists(src):
        raise KCErr("that backup is gone")
    path = meta["path"]
    backup(path, f"before restoring the backup of {m.group(2)}")
    _atomic_write(path, open(src).read())
    return path


# ---------------- changes ----------------
def _known(path):
    path = os.path.abspath(str(path or ""))
    if path not in chain():
        raise KCErr("that file is not one of your kubeconfig files")
    return path


def _ctx_in(path, ctx):
    j = _raw(path)
    c = _by(j["contexts"], ctx)
    if not c:
        raise KCErr(f"context {ctx} is not in {path}")
    return j, c.get("context") or {}


def _check_pem(text, what):
    text = (text or "").strip()
    if what == "key":
        if not re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
            raise KCErr("that does not look like a private key (-----BEGIN … PRIVATE KEY-----)")
        return text + "\n"
    if not _cert_info(text):
        raise KCErr(f"that {what} is not a readable PEM certificate (-----BEGIN CERTIFICATE-----)")
    return text + "\n"


def _key_matches(cert, key):
    """True / False when openssl can tell, None when it can't."""
    d = _tmpdir()
    try:
        c = _write_tmp(d, "c.pem", cert)
        k = _write_tmp(d, "k.pem", key)
        a = subprocess.run(["openssl", "x509", "-noout", "-pubkey", "-in", c], capture_output=True, timeout=10)
        b = subprocess.run(["openssl", "pkey", "-pubout", "-in", k], capture_output=True, timeout=10)
        if a.returncode or b.returncode:
            return None
        return a.stdout.strip() == b.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def update(path, ctx, d):
    path = _known(path)
    j, cx = _ctx_in(path, ctx)
    cl, us = cx.get("cluster"), cx.get("user")
    # check everything first, so a bad field never leaves the context half updated
    srv = (d.get("server") or "").strip()
    if srv and not re.match(r"^https?://[^\s]+$", srv):
        raise KCErr("the server URL must look like https://host:6443")
    ca = _check_pem(d["ca"], "CA certificate") if (d.get("ca") or "").strip() else ""
    cert = key = ""
    if (d.get("cert") or "").strip() or (d.get("key") or "").strip():
        if not ((d.get("cert") or "").strip() and (d.get("key") or "").strip()):
            raise KCErr("give both the new client certificate and its private key")
        cert, key = _check_pem(d["cert"], "client certificate"), _check_pem(d["key"], "key")
        if _key_matches(cert, key) is False:
            raise KCErr("that private key does not belong to that certificate")
    tok = (d.get("token") or "").strip()
    if tok and re.search(r"\s", tok):
        raise KCErr("a token has no spaces")
    ns = d.get("namespace")
    if ns is not None:
        ns = ns.strip()
        if ns == cx.get("namespace", ""):
            ns = None
        elif ns and not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", ns):
            raise KCErr("not a valid namespace name")
    if (srv or ca) and not cl:
        raise KCErr("this context has no cluster entry")
    if (cert or tok) and not us:
        raise KCErr("this context has no user entry")
    if not (srv or ca or cert or tok or ns is not None):
        raise KCErr("nothing to change")
    done = []
    tmp = _tmpdir()
    try:
        with _LOCK:
            backup(path, f"before updating {ctx}")
            if srv:
                _kc(["config", "set-cluster", cl, f"--server={srv}"], path)
                done.append("server URL")
            if ca:
                p = _write_tmp(tmp, "ca.pem", ca)
                if _insecure(path, cl):        # a CA and "skip TLS verify" together are refused by kubectl
                    _kc(["config", "unset", f"clusters.{cl}.insecure-skip-tls-verify"], path)
                _kc(["config", "set-cluster", cl, f"--certificate-authority={p}", "--embed-certs=true"], path)
                done.append("CA certificate")
            if cert:
                pc, pk = _write_tmp(tmp, "c.pem", cert), _write_tmp(tmp, "k.pem", key)
                _kc(["config", "set-credentials", us, f"--client-certificate={pc}", f"--client-key={pk}", "--embed-certs=true"], path)
                done.append("client certificate")
            if tok:
                # replace the whole user entry with one that has only the token (kept off the command line:
                # a small config listed first wins the merge, kubectl writes the result)
                pt = _write_tmp(tmp, "t.json", json.dumps({"apiVersion": "v1", "kind": "Config",
                                                           "users": [{"name": us, "user": {"token": tok}}]}))
                y = _kc(["config", "view", "--raw", "--flatten"], env={"KUBECONFIG": pt + os.pathsep + path})
                _atomic_write(path, y)
                done.append("token")
            if ns is not None:
                if ns:
                    _kc(["config", "set-context", ctx, f"--namespace={ns}"], path)
                else:
                    _kc(["config", "unset", f"contexts.{ctx}.namespace"], path)
                done.append("default namespace")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return done


def _insecure(path, cl):
    try:
        return bool(((_by(_raw(path)["clusters"], cl) or {}).get("cluster") or {}).get("insecure-skip-tls-verify"))
    except Exception:
        return False


def rename(path, ctx, new):
    path = _known(path)
    new = (new or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,120}", new):
        raise KCErr("use letters, digits and - _ . : @ / for the name")
    names = {c["name"] for f in listing(True)["files"] for c in f["contexts"]}
    if new in names:
        raise KCErr(f"a context named {new} already exists")
    _ctx_in(path, ctx)
    with _LOCK:
        backup(path, f"before renaming {ctx} to {new}")
        _kc(["config", "rename-context", ctx, new], path)
    try:                                   # keep Kubeock's own settings for that cluster
        from kubeock import k8s as K8S
        from kubeock import core
        c = K8S.load_cfg()
        c["hidden"] = ["ctx:" + new if h == "ctx:" + ctx else h for h in c["hidden"]]
        K8S.save_cfg(c)
        p = core.protected()
        if ctx in p:
            p.discard(ctx)
            p.add(new)
            core.save_protected(p)
    except Exception:
        pass


def delete(path, ctx):
    path = _known(path)
    j, cx = _ctx_in(path, ctx)
    others = [(c.get("context") or {}) for c in j["contexts"] if c.get("name") != ctx]
    removed_file = False
    with _LOCK:
        backup(path, f"before deleting {ctx}")
        if os.path.dirname(path) == os.path.abspath(managed_dir()) and not others:
            os.remove(path)                # its own file: the backup keeps it
            removed_file = True
        else:
            _kc(["config", "delete-context", ctx], path)
            if cx.get("cluster") and _by(j["clusters"], cx["cluster"]) and not any(o.get("cluster") == cx["cluster"] for o in others):
                _kc(["config", "delete-cluster", cx["cluster"]], path)
            if cx.get("user") and _by(j["users"], cx["user"]) and not any(o.get("user") == cx["user"] for o in others):
                _kc(["config", "unset", f"users.{cx['user']}"], path)
            if j.get("current-context") == ctx:
                _kc(["config", "unset", "current-context"], path)
        try:                               # it was the current context (set in another file)
            if _kc(["config", "current-context"], timeout=10).strip() == ctx:
                apply_env()
                _kc(["config", "unset", "current-context"])
        except KCErr:
            pass
    return removed_file


def use(ctx):
    names = {c["name"] for f in listing(True)["files"] for c in f["contexts"]}
    if ctx not in names:
        raise KCErr("unknown context")
    _kc(["config", "use-context", ctx])


def ping(path, ctx):
    """Talk to the cluster with only that file (so a shadowed entry is tested as written)."""
    path = _known(path)
    t = time.time()
    try:
        o = _kc(["--context", ctx, "--request-timeout=8s", "get", "--raw", "/version"], path, timeout=25)
        v = json.loads(o or "{}").get("gitVersion", "")
        return {"ok": True, "version": v, "ms": int((time.time() - t) * 1000)}
    except KCErr as e:
        msg = str(e)
        if re.search(r"forbidden|Forbidden", msg):        # logged in, just not allowed /version
            return {"ok": True, "version": "", "ms": int((time.time() - t) * 1000), "note": "connected (no access to /version)"}
        return {"ok": False, "error": msg}
    except ValueError:
        return {"ok": True, "version": "", "ms": int((time.time() - t) * 1000)}


# ---------------- adding ----------------
def _safe_name(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", s).strip("-.")[:80] or "cluster"


def inspect(content, renames=None):
    """Read a pasted kubeconfig; returns the parsed JSON (internal) and what the page shows."""
    content = (content or "").strip()
    if not content:
        raise KCErr("paste a kubeconfig, or choose its file")
    if len(content) > 2_000_000:
        raise KCErr("that file is too big for a kubeconfig")
    d = _tmpdir()
    try:
        p = _write_tmp(d, "in.yaml", content + "\n")
        try:
            j = json.loads(_kc(["config", "view", "--raw", "-o", "json"], p) or "{}")
        except KCErr as e:
            raise KCErr("this is not a valid kubeconfig: " + re.sub(r'error loading config file "[^"]*": ', "", str(e).replace(p, "the pasted text")))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    for k in ("clusters", "users", "contexts"):
        j[k] = j.get(k) or []
    if not j["contexts"]:
        raise KCErr("this kubeconfig has no contexts")
    renames = {k: v.strip() for k, v in (renames or {}).items() if isinstance(v, str) and v.strip()}
    for old, new in renames.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,120}", new):
            raise KCErr(f"bad name: {new}")
        c = _by(j["contexts"], old)
        if c:
            c["name"] = new
    have = {"contexts": set(), "clusters": set(), "users": set()}
    for f in listing(True)["files"]:
        have["clusters"].update(f["clusters"])
        have["users"].update(f["users"])
        have["contexts"].update(c["name"] for c in f["contexts"])
    # a cluster / user name that already exists elsewhere would be ignored by kubectl (first one wins): rename it
    # after the context, so the new context really uses its own server and credentials
    auto = []
    for kind, ref in (("clusters", "cluster"), ("users", "user")):
        for item in j[kind]:
            n = item.get("name")
            if n in have[kind]:
                ctxs = [c for c in j["contexts"] if (c.get("context") or {}).get(ref) == n]
                base = _safe_name(ctxs[0]["name"] if ctxs else n)
                nn = base if ref == "cluster" else base + "-user"
                cand, i = nn, 1
                while cand in have[kind] or (cand != n and _by(j[kind], cand)):
                    i += 1
                    cand = f"{nn}-{i}"
                nn = cand
                item["name"] = nn
                for c in ctxs:
                    c["context"][ref] = nn
                auto.append({"kind": ref, "old": n, "new": nn})
    rows = []
    for c in j["contexts"]:
        cx = c.get("context") or {}
        cl = (_by(j["clusters"], cx.get("cluster")) or {}).get("cluster") or {}
        us = (_by(j["users"], cx.get("user")) or {}).get("user")
        rows.append({"name": c["name"], "server": cl.get("server", ""), "cluster": cx.get("cluster", ""), "user": cx.get("user", ""),
                     "auth": _auth(us)["label"] if us is not None else "user missing",
                     "cert": _cert_info(_pem_of(us or {}, "client-certificate-data", "client-certificate", "/")) if us else None,
                     "exists": c["name"] in have["contexts"]})
    return j, {"contexts": rows, "auto": auto, "conflicts": [r["name"] for r in rows if r["exists"]]}


def add(content, mode, renames, fname):
    j, view = inspect(content, renames)
    if view["conflicts"]:
        raise KCErr(f"a context named {view['conflicts'][0]} already exists: give it another name")
    j.pop("current-context", None)
    with _LOCK:
        if mode == "merge":
            target = chain()[0]
            backup(target, "before adding " + ", ".join(r["name"] for r in view["contexts"]))
            d = _tmpdir()
            try:
                p = _write_tmp(d, "new.json", json.dumps(j))
                env = {"KUBECONFIG": (target + os.pathsep + p) if os.path.exists(target) else p}
                y = _kc(["config", "view", "--raw", "--flatten"], env=env)
            finally:
                shutil.rmtree(d, ignore_errors=True)
            _atomic_write(target, y)
        else:
            y = _yaml_of(j)
            md = managed_dir()
            os.makedirs(md, mode=0o700, exist_ok=True)
            base = _safe_name(fname or view["contexts"][0]["name"])
            target, i = os.path.join(md, base + ".yaml"), 2
            while os.path.exists(target):
                target = os.path.join(md, f"{base}-{i}.yaml")
                i += 1
            _atomic_write(target, y)
    apply_env()
    return {"path": target, "contexts": [r["name"] for r in view["contexts"]], "auto": view["auto"]}


def split(path):
    """Move each context of a big file into its own file in the managed folder (the big file is backed up first)."""
    path = _known(path)
    if os.path.dirname(path) == os.path.abspath(managed_dir()):
        raise KCErr("that file is already in the managed folder")
    j = _raw(path)
    if not j["contexts"]:
        raise KCErr("that file has no contexts")
    md = managed_dir()
    os.makedirs(md, mode=0o700, exist_ok=True)
    made = []
    with _LOCK:
        backup(path, "before splitting it into one file per cluster")
        # every file must use its own cluster / user names: kubectl takes the first entry of a name across all
        # files, so two files sharing "kubernetes-admin" would really share one (and updating one would do nothing)
        taken = {"clusters": set(), "users": set()}
        for f in chain():
            if f != path and os.path.exists(f):
                try:
                    r = _raw(f)
                    taken["clusters"].update(x.get("name") for x in r["clusters"])
                    taken["users"].update(x.get("name") for x in r["users"])
                except KCErr:
                    pass
        uses = {"cluster": {}, "user": {}}
        for c in j["contexts"]:
            for ref in ("cluster", "user"):
                v = (c.get("context") or {}).get(ref)
                uses[ref][v] = uses[ref].get(v, 0) + 1
        for c in j["contexts"]:
            n = c.get("name")
            mj = json.loads(_kc(["config", "view", "--raw", "--minify", "--flatten", "--context", n, "-o", "json"], path))
            cx = (mj.get("contexts") or [{}])[0].setdefault("context", {})
            for kind, ref in (("clusters", "cluster"), ("users", "user")):
                old = cx.get(ref)
                if not old:
                    continue
                new = old
                if uses[ref].get(old, 0) > 1 or old in taken[kind]:
                    new = _safe_name(n) if ref == "cluster" else _safe_name(n) + "-user"
                    i, base_n = 1, new
                    while new in taken[kind]:
                        i += 1
                        new = f"{base_n}-{i}"
                    for item in mj.get(kind) or []:
                        if item.get("name") == old:
                            item["name"] = new
                    cx[ref] = new
                taken[kind].add(new)
            mj.pop("current-context", None)
            y = _yaml_of(mj)
            base = _safe_name(n)
            t, i = os.path.join(md, base + ".yaml"), 2
            while os.path.exists(t):
                t = os.path.join(md, f"{base}-{i}.yaml")
                i += 1
            _atomic_write(t, y)
            made.append({"ctx": n, "file": t})
        # what is left: the current context and preferences only (clusters / users / contexts moved)
        keep = {"apiVersion": "v1", "kind": "Config", "clusters": [], "users": [], "contexts": [], "preferences": j.get("preferences") or {}}
        if j.get("current-context"):
            keep["current-context"] = j["current-context"]
        _atomic_write(path, json.dumps(keep, indent=2) + "\n")
        try:
            _atomic_write(path, _kc(["config", "view", "--raw"], path))     # back to YAML
        except KCErr:
            pass
    apply_env()
    return made


# ---------------- route ----------------
def r_kubeconfig(d):
    op = d.get("op") or "list"
    if op == "list":
        return listing(bool(d.get("force")))
    if op == "expiring":
        try:
            return {"expiring": listing()["expiring"]}
        except KCErr:
            return {"expiring": []}
    if op == "check":
        _, v = inspect(d.get("content"), d.get("renames"))
        return v
    if op == "add":
        r = add(d.get("content"), d.get("mode") or "file", d.get("renames"), d.get("name"))
        return r
    if op == "ping":
        return ping(d.get("path"), d.get("ctx"))
    if op == "history":
        return {"backups": backups()}
    try:
        if op == "update":
            return {"done": update(d.get("path"), d.get("ctx"), d)}
        if op == "rename":
            rename(d.get("path"), d.get("ctx"), d.get("new"))
            return {}
        if op == "delete":
            return {"removed_file": delete(d.get("path"), d.get("ctx"))}
        if op == "use":
            use(d.get("ctx"))
            return {}
        if op == "split":
            return {"made": split(d.get("path"))}
        if op == "restore":
            return {"path": restore(d.get("id"))}
    finally:
        apply_env()
    raise KCErr("bad op")


ROUTES = {"/api/kubeconfig": r_kubeconfig}
apply_env()
