"""Servers, pages and groups: the home page layout, adding / editing / importing / removing servers."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (ondemand, CACHE_DIR, CONF, CONTAINERS, HOME, HOSTS, INFO, IS_WIN, JUMP_RE, KEEP, LOCK, RemoteError, SETTINGS, SSH,
    SUDO_PW, TAGS, TAG_COLORS, _clean_tag, added_servers, drun, guard, host_of, probe, protected, q, run,
    save_added, save_keep, save_protected, save_tags, scan_one, server_list, servers, snapshot, ssh_close,
    target_for)


# ---------------- API ----------------
def r_scan(d):
    targets = [d["server"]] if d.get("server") else (d.get("servers") or servers())
    targets = [t for t in targets if t in servers()]
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(scan_one, targets))
    return snapshot()


# ---------------- pages & groups (layout) ----------------
LAYOUT_JSON = os.path.join(CONF, "layout.json")
PAGES = ("docker", "pm2")
LAYOUT_LOCK = threading.Lock()


def load_layout():
    try:
        lay = json.load(open(LAYOUT_JSON))
    except (OSError, ValueError):
        return None
    for pg in PAGES:
        lay.setdefault(pg, {}).setdefault("ungrouped", [])
        lay[pg].setdefault("groups", [])
        P = lay[pg]
        by = {g["name"]: g for g in P["groups"]}
        for g in P["groups"]:      # a subgroup needs an existing parent, no loops, at most GROUP_DEPTH deep
            n, seen = g.get("parent"), [g["name"]]
            while n and n in by and n not in seen and len(seen) <= GROUP_DEPTH:
                seen.append(n); n = by[n].get("parent")
            if g.get("parent") and n:      # walk did not end at a top-level group
                g.pop("parent", None)
    dup = [x for x in page_servers(lay, "pm2") if x in page_servers(lay, "docker")]
    if dup:                       # one page per server: it was put on PM2 because PM2 runs there - keep it there
        for x in dup:
            _detach(lay["docker"], x)
        save_layout(lay)
    return lay


def save_layout(lay):
    os.makedirs(CONF, exist_ok=True)
    tmp = LAYOUT_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lay, f, indent=2)
    os.replace(tmp, LAYOUT_JSON)


def page_servers(lay, pg):
    P = lay[pg]
    return P["ungrouped"] + [x for g in P["groups"] for x in g["servers"]]


def ensure_layout():
    """First run: put servers with docker on the Docker page and servers with PM2 on the PM2 page."""
    lay = load_layout()
    if lay is not None:
        return lay
    names = servers()
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(probe, [n for n in names if n not in INFO]))
    lay = {pg: {"ungrouped": [], "groups": []} for pg in PAGES}
    for n in names:
        i = INFO.get(n, {}); m = i.get("m") or {}
        if m.get("pm2") and not m.get("hasdocker", True):
            lay["pm2"]["ungrouped"].append(n)
        else:
            lay["docker"]["ungrouped"].append(n)
    save_layout(lay)
    return lay


def _detach(P, server):
    if server in P["ungrouped"]:
        P["ungrouped"].remove(server)
    for g in P["groups"]:
        if server in g["servers"]:
            g["servers"].remove(server)


GROUP_DEPTH = 10


def _gpath(P, name):
    """[top, ..., name]: the chain of parents of a group (stops on a broken/looping parent)."""
    out, by = [], {g["name"]: g for g in P["groups"]}
    while name and name in by and name not in out:
        out.insert(0, name); name = by[name].get("parent")
    return out


def _group(P, name, create=False, parent=""):
    for g in P["groups"]:
        if g["name"] == name:
            return g
    if not create:
        raise RemoteError(f"group '{name}' not found")
    if not re.fullmatch(r"[^<>\n]{1,40}", name):
        raise RemoteError("group name: 1-40 characters")
    g = {"name": name, "servers": []}
    if parent:
        _group(P, parent, create=True)
        if len(_gpath(P, parent)) >= GROUP_DEPTH:
            raise RemoteError(f"groups can be nested at most {GROUP_DEPTH} levels deep")
        g["parent"] = parent
    P["groups"].append(g)
    return g


def place(lay, pg, server, group, parent=""):
    for other in PAGES:           # a server is on exactly one page
        _detach(lay[other], server)
    P = lay[pg]
    (_group(P, group, create=True, parent=parent)["servers"] if group else P["ungrouped"]).append(server)


def r_layout(d):
    pg, op = d.get("page"), d.get("op")
    if pg not in PAGES:
        raise RemoteError("bad page")
    with LAYOUT_LOCK:
        lay = ensure_layout(); P = lay[pg]
        srv, grp = d.get("server", ""), (d.get("group") or "").strip()
        if op in ("add", "move"):
            if srv not in servers():
                raise RemoteError("unknown server")
            place(lay, pg, srv, grp)
        elif op in ("move_many", "remove_many"):       # bulk select on the home page
            many = d.get("servers")
            if not isinstance(many, list) or not many or len(many) > 1000:
                raise RemoteError("no servers selected")
            known = set(servers())
            if grp:
                _group(P, grp, create=True)
            for x in many:
                if x not in known:
                    continue
                if op == "move_many":
                    place(lay, pg, x, grp)
                else:
                    _detach(P, x)
        elif op == "group_style":                      # colour + emoji shown on the group tile
            g = _group(P, grp)
            c, ico = d.get("color") or "", str(d.get("icon") or "").strip()
            if c and c not in TAG_COLORS:
                raise RemoteError("bad colour")
            if len(ico) > 8 or re.search(r"[<>&\"'\s\w]", ico):
                raise RemoteError("icon: one emoji")
            for k, v in (("color", c), ("icon", ico)):
                if v:
                    g[k] = v
                else:
                    g.pop(k, None)
        elif op == "group_move":                       # drag & drop: put a group before another one of the same level
            g = _group(P, grp); before = (d.get("before") or "").strip()
            P["groups"].remove(g)
            if before:
                b = _group(P, before)
                if b.get("parent") != g.get("parent"):
                    P["groups"].append(g)
                    raise RemoteError("groups can only be reordered within the same level")
                P["groups"].insert(P["groups"].index(b), g)
            else:
                P["groups"].append(g)
        elif op == "group_parent":                     # move a group (with its subgroups) into another group, or to the top level
            g = _group(P, grp); to = (d.get("parent") or "").strip()
            if to:
                _group(P, to)
                if to == grp or grp in _gpath(P, to):
                    raise RemoteError("a group can't go inside itself or one of its own subgroups")
                def height(n, seen=()):
                    return 1 + max([height(c["name"], seen + (n,)) for c in P["groups"] if c.get("parent") == n and c["name"] not in seen] or [0])
                if len(_gpath(P, to)) + height(grp) > GROUP_DEPTH:
                    raise RemoteError(f"groups can be nested at most {GROUP_DEPTH} levels deep")
                g["parent"] = to
            else:
                g.pop("parent", None)
            P["groups"].remove(g); P["groups"].append(g)      # last among its new siblings
        elif op == "remove":
            _detach(P, srv)
        elif op == "group_add":
            if any(g["name"] == grp for g in P["groups"]):
                raise RemoteError("a group with this name already exists")
            _group(P, grp, create=True, parent=(d.get("parent") or "").strip() and _group(P, d["parent"].strip())["name"])
        elif op == "group_rename":
            to = (d.get("to") or "").strip()
            if any(g["name"] == to for g in P["groups"]):
                raise RemoteError("a group with this name already exists")
            if not re.fullmatch(r"[^<>\n]{1,40}", to):
                raise RemoteError("group name: 1-40 characters")
            _group(P, grp)["name"] = to
            for g in P["groups"]:
                if g.get("parent") == grp:
                    g["parent"] = to
        elif op == "group_delete":
            g = _group(P, grp)        # servers go one level up: to the parent group, or to Ungrouped
            dest = _group(P, g["parent"])["servers"] if g.get("parent") else P["ungrouped"]
            dest += [x for x in g["servers"] if x not in dest]
            for c in P["groups"]:      # its subgroups move one level up too
                if c.get("parent") == grp:
                    if g.get("parent"):
                        c["parent"] = g["parent"]
                    else:
                        c.pop("parent")
            P["groups"].remove(g)
        elif op == "group_up":         # swap with the previous group at the same level
            g = _group(P, grp); i = P["groups"].index(g)
            prev = [j for j in range(i) if P["groups"][j].get("parent") == g.get("parent")]
            if prev:
                j = prev[-1]; P["groups"][j], P["groups"][i] = g, P["groups"][j]
        else:
            raise RemoteError("bad op")
        save_layout(lay)
    return page_payload(pg, probe_new=True)


def page_payload(pg, probe_new=False):
    lay = ensure_layout()
    known = servers()
    for x in [x for x in page_servers(lay, pg) if x not in known]:   # server deleted from ssh config
        _detach(lay[pg], x)
    names = page_servers(lay, pg)
    if probe_new:
        todo = [n for n in names if n not in INFO]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(probe, todo))
    for n in known:
        if n not in HOSTS:
            HOSTS[n] = host_of(n)
    sl = {x["name"]: x for x in server_list()}
    return {"layout": lay[pg], "servers": [sl[n] for n in names if n in sl],
            "known": [{"name": n, "host": HOSTS.get(n, ""), "pages": [pg2 for pg2 in PAGES if n in page_servers(lay, pg2)]}
                      for n in known]}


def r_servers(d):
    pg = d.get("page") if d.get("page") in PAGES else "docker"
    names = page_servers(ensure_layout(), pg)
    if d.get("only") in names:          # a server tab: no need to check the whole page
        names = [d["only"]]
    elif ondemand():                    # connect only to the server the user opens
        names = []
    elif not SETTINGS["homecheck"] and not d.get("check"):
        names = [n for n in names if n in KEEP]     # status check off: only servers that are connected anyway
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(probe, names))
    return {**page_payload(pg), "homecheck": SETTINGS["homecheck"] and not ondemand(), "ondemand": ondemand()}


def _pct(v):
    try:
        return float(v.strip().rstrip("%"))
    except (ValueError, AttributeError):
        return 0.0


def r_stats(d):
    s = d["server"]
    rc, out, err = drun(s, "$D stats --no-stream --format "
                        + q(r"{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}"), timeout=45)
    if rc != 0:
        raise RemoteError(err.strip() or "docker stats failed")
    st = {}
    for line in out.decode("utf-8", "replace").splitlines():
        f = line.split("\t")
        if len(f) >= 5:
            st[f[0]] = {"cpu": _pct(f[1]), "mem": f[2].strip(), "memp": _pct(f[3]), "net": f[4].strip()}
    return {"server": s, "stats": st}


HIST_SCRIPT = r"""for f in "$HOME/.bash_history" "$HOME/.zsh_history"; do [ -r "$f" ] && tail -n 3000 "$f"; done 2>/dev/null; true"""


def r_hist(d):
    """Shell history of the login user, used only to suggest commands in the web terminal (kept in memory)."""
    rc, out, err = run(d["server"], HIST_SCRIPT, timeout=20)
    seen, res = set(), []
    for line in reversed(out.decode("utf-8", "replace").splitlines()):
        if line.startswith(": ") and ";" in line[:24]:          # zsh extended history ": 1700000000:0;cmd"
            line = line.split(";", 1)[1]
        line = line.strip()
        if not line or line.startswith("#") or len(line) > 400 or line in seen:
            continue
        seen.add(line); res.append(line)
        if len(res) >= 3000:
            break
    return {"server": d["server"], "hist": res}          # newest first


def ensure_pubkey(key=None):
    if key:
        kp = os.path.expanduser(key)
        if os.path.exists(kp + ".pub"):
            return open(kp + ".pub").read().strip()
        return subprocess.run(["ssh-keygen", "-y", "-f", kp], capture_output=True, text=True, check=True).stdout.strip()
    for n in ("id_ed25519", "id_rsa", "id_ecdsa"):
        p = f"{HOME}/.ssh/{n}.pub"
        if os.path.exists(p) and os.path.exists(p[:-4]):
            return open(p).read().strip()
    kp = f"{HOME}/.ssh/id_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "kubeock", "-f", kp], check=True)
    return open(kp + ".pub").read().strip()


def install_key(tgt, pw, pub):
    """Log in once with the password (via SSH_ASKPASS, no extra tools) and add our public key."""
    if IS_WIN:
        raise RemoteError("adding a server with a password is not supported on Windows yet. "
                          "Copy your SSH public key to the server's ~/.ssh/authorized_keys, then add it without a password.")
    askpass = os.path.join(CACHE_DIR, "askpass.sh")
    if not os.path.exists(askpass):
        with open(askpass, "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "$KUBEOCK_SSHPASS"\n')
        os.chmod(askpass, 0o700)
    env = dict(os.environ, SSH_ASKPASS=askpass, SSH_ASKPASS_REQUIRE="force",
               DISPLAY=os.environ.get("DISPLAY", ":0"), KUBEOCK_SSHPASS=pw)
    cmd = ('umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && '
           f'{{ grep -qxF {q(pub)} ~/.ssh/authorized_keys || printf "%s\\n" {q(pub)} >> ~/.ssh/authorized_keys; }}')
    opts = ["-o", "ConnectTimeout=8", "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "PubkeyAuthentication=no", "-o", "PreferredAuthentications=password,keyboard-interactive",
            "-o", "NumberOfPasswordPrompts=1"]
    try:
        p = subprocess.run(["ssh"] + opts + tgt + ["sh -c " + q(cmd)], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=40, start_new_session=True)
    except subprocess.TimeoutExpired:
        raise RemoteError("password login timed out")
    if p.returncode != 0:
        last = (p.stderr.strip().splitlines() or ["login failed"])[-1]
        raise RemoteError("password login failed: " + ("wrong user or password" if "denied" in last else last))


def _server_entry(d, old=None):
    """Validate the Add/Edit server form. `old` is the current name when editing (it may keep that name)."""
    name, host = d.get("name", "").strip(), d.get("host", "").strip()
    user, key = d.get("user", "").strip(), d.get("key", "").strip()
    try:
        port = int(d.get("port") or 22)
    except ValueError:
        raise RemoteError("port must be a number")
    if not 0 < port < 65536:
        raise RemoteError("port must be 1-65535")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
        raise RemoteError("Name: use letters, numbers, . _ - (no spaces)")
    if name != old and name in servers():
        raise RemoteError(f"a server named '{name}' already exists")
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", host):
        raise RemoteError("Host: enter an IP or hostname")
    if user and not re.fullmatch(r"[A-Za-z0-9._@\\-]+", user):
        raise RemoteError("invalid user name")
    if key and not os.path.isfile(os.path.expanduser(key)):
        raise RemoteError(f"key file not found on this computer: {key}")
    jump = d.get("jump", "").strip()
    if jump and not (any(a["name"] == jump for a in added_servers()) or JUMP_RE.fullmatch(jump)):
        raise RemoteError("Jump host: use a server name from kubeock or ~/.ssh/config, or user@host:port")
    if jump in (name, old):
        raise RemoteError("a server can't be its own jump host")
    if old and jump:                       # no loops: the jump host must not go through this server
        seen, j = set(), jump
        while j and j not in seen:
            seen.add(j)
            if j == old:
                raise RemoteError(f"{jump} is itself reached through {old} - pick another jump host")
            j = next((a.get("jump") for a in added_servers() if a["name"] == j), None)
    entry = {"name": name, "host": host, "user": user, "port": port, "key": key}
    if jump:
        entry["jump"] = jump
    return entry


def _test_connect(entry, pw):
    """Install our key with the password (if given), then check a password-less login works."""
    tgt = target_for(entry)
    jump = entry.get("jump")
    if pw:
        install_key(tgt, pw, ensure_pubkey(entry.get("key") or None))
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ControlMaster=no",
                        "-o", "ControlPath=none"] + tgt + ["true"], capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        lines = p.stderr.strip().splitlines() or ["ssh failed"]
        last = lines[-1]
        if jump and len(lines) > 1 and re.search(r"UNKNOWN port|kex_exchange_identification|closed by remote host", last):
            last = f"jump host {jump}: {lines[-2]}"          # the error came from the jump connection
        hint = "" if pw else " — if this server uses a password, choose 'Password' so Kubeock can install your SSH key"
        if jump:
            hint += f" (check that `ssh {jump}` works without a password)"
        raise RemoteError(f"could not connect: {last}{hint}")


def r_server_add(d):
    name = (d.get("name") or "").strip()
    if name in servers():
        # known already: if it was only removed from the pages, adding it again brings it back (no "already exists")
        on = [pg for pg in PAGES if name in page_servers(ensure_layout(), pg)]
        if on:
            where = "this page" if d.get("page") in on else f"the {'PM2' if on[0] == 'pm2' else 'Docker'} page"
            raise RemoteError(f"'{name}' is already on {where}" + ("" if d.get("page") in on else
                              " - use Add server › From my servers to move it here"))
        lst = added_servers()
        if any(a["name"] == name for a in lst):        # added in Kubeock before: take the new details from the form
            entry = _server_entry(d, old=name)
            _test_connect(entry, d.get("password", ""))
            save_added([entry if a["name"] == name else a for a in lst])
            ssh_close(name); INFO.pop(name, None); HOSTS.pop(name, None)
        probe(name)                                     # a ~/.ssh/config host keeps its settings from that file
    else:
        entry = _server_entry(d)
        _test_connect(entry, d.get("password", ""))
        lst = added_servers(); lst.append(entry); save_added(lst)
        probe(name)
    if d.get("page") in PAGES:
        with LAYOUT_LOCK:
            lay = ensure_layout(); place(lay, d["page"], name, (d.get("group") or "").strip()); save_layout(lay)
    return {"server": name}


DEFAULTS_JSON = os.path.join(CONF, "defaults.json")   # pre-filled SSH user / key / port for new servers


def load_defaults():
    try:
        d = json.load(open(DEFAULTS_JSON))
        return {k: str(d.get(k) or "") for k in ("user", "key", "port")}
    except (OSError, ValueError, AttributeError):
        return {"user": "", "key": "", "port": ""}


def r_defaults(d):
    if d.get("set"):
        new = {k: str(d.get(k) or "").strip() for k in ("user", "key", "port")}
        if new["user"] and not re.fullmatch(r"[A-Za-z0-9._@\\-]+", new["user"]):
            raise RemoteError("invalid user name")
        if new["port"] and not (new["port"].isdigit() and 0 < int(new["port"]) < 65536):
            raise RemoteError("port must be 1-65535")
        if new["key"] and not os.path.isfile(os.path.expanduser(new["key"])):
            raise RemoteError(f"key file not found on this computer: {new['key']}")
        os.makedirs(CONF, exist_ok=True)
        with open(DEFAULTS_JSON, "w") as f:
            json.dump(new, f, indent=2)
    return {"defaults": load_defaults()}


# ---- import / export of the server list (connection details + page/group; never passwords) ----
DEFAULT_KEYS = {"id_rsa", "id_ecdsa", "id_ecdsa_sk", "id_ed25519", "id_ed25519_sk", "id_dsa", "id_xmss"}


def _ssh_g(name):
    """Resolve a ~/.ssh/config Host with `ssh -G` so it can be exported as plain host/user/port/key."""
    try:
        out = subprocess.run(["ssh", "-G", name], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    c = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        if k == "identityfile":
            c.setdefault("keys", []).append(v)
        else:
            c.setdefault(k, v)
    home = os.path.expanduser("~")
    keys = [k.replace(home, "~", 1) if k.startswith(home) else k for k in c.get("keys", [])
            if os.path.basename(k) not in DEFAULT_KEYS and os.path.isfile(os.path.expanduser(k))]
    e = {"name": name, "host": c.get("hostname", name), "user": c.get("user", ""), "port": int(c.get("port", 22) or 22),
         "key": keys[0] if keys else ""}
    if c.get("proxyjump", "none") != "none":
        e["jump"] = c["proxyjump"].split(",")[0]
    return e


def export_servers():
    lay = load_layout() or {pg: {"ungrouped": [], "groups": []} for pg in PAGES}
    where = {}
    for pg in PAGES:
        P = lay[pg]
        for x in P["ungrouped"]:
            where[x] = (pg, "", [])
        for g in P["groups"]:
            for x in g["servers"]:
                where[x] = (pg, g["name"], _gpath(P, g["name"]))
    added = {a["name"]: a for a in added_servers()}
    prot = protected()
    names = list(where) + [n for n in added if n not in where]
    with ThreadPoolExecutor(8) as ex:
        resolved = dict(zip(names, ex.map(lambda n: dict(added[n]) if n in added else _ssh_g(n), names)))
    out = []
    for n in names:
        e = resolved.get(n)
        if not e:
            continue
        e = {k: e[k] for k in ("name", "host", "user", "port", "key", "jump") if e.get(k)}
        pg, grp, path = (where.get(n, ("docker", "")) + ([],))[:3]
        e["page"], e["group"] = pg, grp
        if len(path) > 1:
            e["parent"] = path[-2]        # older Kubeock versions read only this
        if len(path) > 2:
            e["path"] = path              # top group › … › group
        if n in prot:
            e["protected"] = True
        if n in TAGS:
            e["tag"] = TAGS[n]
        out.append(e)
    return {"kubeock": "servers", "version": 1, "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "servers": out}


def _imp_key(key):
    """A key path from another computer: use it if it exists here, else the same file name in ~/.ssh."""
    if not key or os.path.isfile(os.path.expanduser(key)):
        return key, ""
    alt = "~/.ssh/" + os.path.basename(key.replace("\\", "/"))
    if os.path.isfile(os.path.expanduser(alt)):
        return alt, f"key found as {alt}"
    return None, f"key file not found on this computer: {key} (copy it to ~/.ssh/ and import again)"


def r_servers_import(d):
    """check=True: report what would happen per server. Otherwise add the ticked ones (no connection test;
    they show up offline if unreachable). Existing names are skipped, never overwritten."""
    items, pick = d.get("servers"), set(d.get("pick") or [])
    if not isinstance(items, list) or not items:
        raise RemoteError("no servers in this file")
    if len(items) > 1000:
        raise RemoteError("too many servers (max 1000)")
    have = set(servers())
    res, adds, itags = [], [], {}
    for raw in items:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        r = {"name": name, "host": str(raw.get("host") or ""), "user": str(raw.get("user") or ""), "status": "new", "note": ""}
        res.append(r)
        if name in have:
            r["status"], r["note"] = "exists", "a server with this name already exists - skipped"
            continue
        key, note = _imp_key(str(raw.get("key") or "").strip())
        if key is None:
            r["status"], r["note"] = "error", note
            continue
        r["note"] = note
        try:
            e = _server_entry({"name": name, "host": r["host"], "user": r["user"], "port": raw.get("port") or 22,
                               "key": key, "jump": "" if raw.get("jump") in (None, "") else str(raw["jump"])})
        except RemoteError as ex:
            r["status"], r["note"] = "error", str(ex)
            continue
        pg = raw.get("page") if raw.get("page") in PAGES else (d.get("page") if d.get("page") in PAGES else "docker")
        grp = str(raw.get("group") or "").strip()
        if grp and not re.fullmatch(r"[^<>\n]{1,40}", grp):
            grp = ""
        par = str(raw.get("parent") or "").strip() if grp else ""
        if par == grp or not re.fullmatch(r"[^<>\n]{1,40}", par):
            par = ""
        path = [str(x).strip() for x in raw.get("path")] if grp and isinstance(raw.get("path"), list) else []
        if not (2 < len(path) <= GROUP_DEPTH and path[-1] == grp and len(set(path)) == len(path)
                and all(re.fullmatch(r"[^<>\n]{1,40}", x) for x in path)):
            path = [par, grp] if par else ([grp] if grp else [])
        par = path[-2] if len(path) > 1 else ""
        r["page"], r["group"], r["parent"], r["path"] = pg, grp, par, path
        have.add(name)
        if not d.get("check") and name in pick:
            adds.append((e, pg, grp, bool(raw.get("protected")), path))
            if _clean_tag(raw.get("tag")):
                itags[e["name"]] = _clean_tag(raw.get("tag"))
    if d.get("check"):
        return {"result": res}
    if adds:
        lst = added_servers(); lst += [e for e, *_ in adds]; save_added(lst)
        with LAYOUT_LOCK:
            lay = ensure_layout()
            for e, pg, grp, _, path in adds:
                try:                   # make the chain of groups top › … › group (existing ones stay where they are)
                    for i, n in enumerate(path[:-1]):
                        _group(lay[pg], n, create=True, parent=path[i - 1] if i else "")
                    place(lay, pg, e["name"], grp, path[-2] if len(path) > 1 else "")
                except RemoteError:    # too deep here: just use the group
                    place(lay, pg, e["name"], grp)
            save_layout(lay)
        p = protected()
        if any(a[3] for a in adds):
            save_protected(p | {a[0]["name"] for a in adds if a[3]})
        if itags:
            TAGS.update(itags); save_tags()
        names = [e["name"] for e, *_ in adds]
        for n in ([] if ondemand() else names):   # in the background: the list shows each one as it answers
            threading.Thread(target=probe, args=(n,), daemon=True).start()
    return {"added": [e["name"] for e, *_ in adds]}


def r_server_get(d):
    a = next((x for x in added_servers() if x["name"] == d.get("name")), None)
    if not a:
        raise RemoteError("only servers added from kubeock can be edited here - for others edit ~/.ssh/config")
    return {k: a.get(k, "") for k in ("name", "host", "user", "port", "key", "jump")}


def r_server_edit(d):
    old = d.get("old")
    lst = added_servers()
    i = next((n for n, a in enumerate(lst) if a["name"] == old), None)
    if i is None:
        raise RemoteError("only servers added from kubeock can be edited here - for others edit ~/.ssh/config")
    guard(d, old, "edit the connection details")
    entry = _server_entry(d, old)
    name, prev = entry["name"], lst[i]
    conn = lambda a: tuple(a.get(k) or "" for k in ("host", "user", "port", "key", "jump"))
    changed = conn(prev) != conn(entry)
    if changed or d.get("password"):
        _test_connect(entry, d.get("password", ""))
    if changed and not IS_WIN:             # drop the shared connection that still uses the old details
        try:
            subprocess.run(SSH + ["-O", "exit"] + target_for(prev), capture_output=True, timeout=5)
        except Exception:
            pass
    lst = added_servers()
    for n, a in enumerate(lst):
        if a["name"] == old:
            lst[n] = entry
        elif a.get("jump") == old and name != old:
            a["jump"] = name               # servers reached through this one follow the rename
    save_added(lst)
    if name != old and old in KEEP:
        KEEP.discard(old); KEEP.add(name); save_keep()
    if name != old and old in TAGS:
        TAGS[name] = TAGS.pop(old); save_tags()
    if name != old:
        with LAYOUT_LOCK:
            lay = load_layout()
            if lay:
                for pg in PAGES:
                    P = lay[pg]
                    for arr in [P["ungrouped"]] + [g["servers"] for g in P["groups"]]:
                        arr[:] = [name if x == old else x for x in arr]
                save_layout(lay)
        p = protected()
        if old in p:
            p.discard(old); p.add(name); save_protected(p)
        if old in SUDO_PW and not changed:
            SUDO_PW[name] = SUDO_PW[old]
    if changed or name != old:
        for m in (INFO, SUDO_PW, HOSTS):
            m.pop(old, None)
        HOSTS.pop(name, None)
        with LOCK:
            for k in [k for k in CONTAINERS if k[0] == old]:
                del CONTAINERS[k]
        probe(name)
    return {"server": name, "renamed": name != old}


def r_server_remove(d):
    name = d.get("name")
    lst = added_servers()
    if not any(a["name"] == name for a in lst):
        raise RemoteError("only servers added from this UI can be removed here (others come from ~/.ssh/config)")
    users = [a["name"] for a in lst if a.get("jump") == name]
    if users:
        raise RemoteError(f"{name} is the jump host for {', '.join(users)} - forget those first")
    ssh_close(name)
    save_added([a for a in lst if a["name"] != name])
    if name in KEEP:
        KEEP.discard(name); save_keep()
    if name in TAGS:
        TAGS.pop(name); save_tags()
    with LAYOUT_LOCK:
        lay = load_layout()
        if lay:
            for pg in PAGES:
                _detach(lay[pg], name)
            save_layout(lay)
    p = protected()
    if name in p:
        p.discard(name); save_protected(p)
    INFO.pop(name, None); SUDO_PW.pop(name, None); HOSTS.pop(name, None)
    with LOCK:
        for k in [k for k in CONTAINERS if k[0] == name]:
            del CONTAINERS[k]
    return {}
