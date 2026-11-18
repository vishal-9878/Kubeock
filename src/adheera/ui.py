"""adheera-ui - local web UI to manage Docker and PM2 on many servers over SSH.

Runs on YOUR machine only. Servers need nothing new (just ssh + docker).
Handles servers where docker / compose files need sudo (with or without password).
sudo passwords are kept only in this process's memory, never written to disk.

    adheera-ui              -> opens Adheera in its own window
    adheera-ui --browser    -> use your web browser instead
    adheera-ui --server     -> no window; open http://127.0.0.1:8765 yourself (or set ADHEERA_NO_BROWSER=1)
    ADHEERA_PORT=9000 adheera-ui
Servers: ~/.config/adheera/servers (one ssh host per line), else all Host entries of ~/.ssh/config.
"""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser
IS_WIN = os.name == "nt"
if not IS_WIN:                     # web terminal needs a Unix pseudo-terminal
    import fcntl, pty, termios
import socket
import urllib.parse
from urllib.parse import urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = int(os.environ.get("ADHEERA_PORT", 8765))
HOME = os.path.expanduser("~")
CONF = os.environ.get("ADHEERA_CONF", f"{HOME}/.config/adheera")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME", f"{HOME}/.cache"), "adheera")
os.makedirs(CACHE_DIR, exist_ok=True)
SSH = ["ssh", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=15", "-o", "BatchMode=yes"]
if not IS_WIN:                     # Windows OpenSSH has no connection sharing
    SSH += ["-o", "ControlMaster=auto", "-o", f"ControlPath={CACHE_DIR}/cm-%C"]
PRELUDE = ('D=docker; if $D compose version >/dev/null 2>&1; then C="$D compose"; '
           'elif command -v docker-compose >/dev/null 2>&1; then C=docker-compose; else C="$D compose"; fi; ')
FORMAT = (r'{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Label "com.docker.compose.project"}}\t'
          r'{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}\t'
          r'{{.Label "com.docker.compose.project.config_files"}}\t{{.Ports}}')
TOKEN = secrets.token_urlsafe(24)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

SUDO_PW = {}      # server -> password (memory only)
INFO = {}         # server -> {"docker": bool, "sudo": nopass|pass|none, "state": str, "error": str}
CONTAINERS = {}   # (server, name) -> dict
LOCK = threading.Lock()


class NeedSudo(Exception): pass
class RemoteError(Exception): pass

class NoDocker(Exception):
    pass



def q(s): return shlex.quote(str(s))


SERVERS_JSON = os.path.join(CONF, "servers.json")   # servers added from the UI


def added_servers():
    try:
        return json.load(open(SERVERS_JSON))
    except (OSError, ValueError):
        return []


def save_added(lst):
    os.makedirs(CONF, exist_ok=True)
    tmp = SERVERS_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lst, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, SERVERS_JSON)


PROTECT_JSON = os.path.join(CONF, "protected.json")   # servers that need the name typed before any change


def protected():
    try:
        return set(json.load(open(PROTECT_JSON)))
    except (OSError, ValueError, TypeError):
        return set()


def save_protected(names):
    os.makedirs(CONF, exist_ok=True)
    tmp = PROTECT_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(names), f, indent=2)
    os.replace(tmp, PROTECT_JSON)


WRITE_LOCK = threading.Lock()


def _write_json(path, data):
    """Atomic write; parallel requests (e.g. theme + accent clicked quickly) don't trip over one temp file."""
    with WRITE_LOCK:
        os.makedirs(CONF, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)


KEEP_JSON = os.path.join(CONF, "keep.json")   # servers whose SSH connection stays open all the time


def _load_keep():
    try:
        return {x for x in json.load(open(KEEP_JSON)) if isinstance(x, str)}
    except (OSError, ValueError, TypeError):
        return set()


KEEP = _load_keep()


def save_keep():
    _write_json(KEEP_JSON, sorted(KEEP))


SETTINGS_JSON = os.path.join(CONF, "settings.json")
THEMES = ("dark", "light", "system", "nord", "dracula", "tokyo", "catppuccin", "gruvbox", "solarized", "solarized-light")
ACCENTS = ("violet", "blue", "green", "orange", "pink", "teal", "theme")
SETTINGS_DEF = {"theme": "dark", "accent": "violet", "idle": 20, "homecheck": True}


def load_settings():
    st = dict(SETTINGS_DEF)
    try:
        v = json.load(open(SETTINGS_JSON))
        if v.get("theme") in THEMES:
            st["theme"] = v["theme"]
        if v.get("accent") in ACCENTS:
            st["accent"] = v["accent"]
        if isinstance(v.get("idle"), int) and 5 <= v["idle"] <= 3600:
            st["idle"] = v["idle"]
        if isinstance(v.get("homecheck"), bool):
            st["homecheck"] = v["homecheck"]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return st


SETTINGS = load_settings()
IDLE_CLOSE = SETTINGS["idle"]


def r_settings(d):
    global IDLE_CLOSE
    new = d.get("set")
    if isinstance(new, dict):
        if "theme" in new and new["theme"] not in THEMES:
            raise RemoteError("unknown theme")
        if "accent" in new and new["accent"] not in ACCENTS:
            raise RemoteError("unknown accent colour")
        if "idle" in new:
            try:
                new["idle"] = int(new["idle"])
            except (TypeError, ValueError):
                raise RemoteError("idle time must be a number of seconds")
            if not 5 <= new["idle"] <= 3600:
                raise RemoteError("idle time must be 5 - 3600 seconds")
        if "homecheck" in new:
            new["homecheck"] = bool(new["homecheck"])
        SETTINGS.update({k: new[k] for k in ("theme", "accent", "idle", "homecheck") if k in new})
        IDLE_CLOSE = SETTINGS["idle"]
        _write_json(SETTINGS_JSON, SETTINGS)
    return {"settings": SETTINGS, "keep": sorted(KEEP), "conf": CONF,
            "version": getattr(__import__("adheera"), "__version__", "")}


TAGS_JSON = os.path.join(CONF, "tags.json")       # server -> {"c": colour, "l": short label}
TAG_COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "gray")


def _clean_tag(t):
    if not isinstance(t, dict):
        return None
    c = t.get("c") if t.get("c") in TAG_COLORS else ""
    l = re.sub(r"[^\w .:+#/-]", "", str(t.get("l") or ""), flags=re.UNICODE).strip()[:14]
    return {"c": c, "l": l} if c or l else None


def _load_tags():
    try:
        v = json.load(open(TAGS_JSON))
        return {k: t for k, t in ((k, _clean_tag(t)) for k, t in v.items()) if t and isinstance(k, str)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


TAGS = _load_tags()


def save_tags():
    _write_json(TAGS_JSON, TAGS)


def r_tag(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    t = _clean_tag({"c": d.get("c"), "l": d.get("l")})
    if t:
        TAGS[s] = t
    else:
        TAGS.pop(s, None)
    save_tags()
    return {"tag": TAGS.get(s)}


def ssh_argv(server):
    """ssh + options + target. Kept servers hold one connection open all the time;
    the others connect when needed and close IDLE_CLOSE seconds after the last command."""
    if IS_WIN:
        return SSH + target(server)
    return SSH + ["-o", "ControlPersist=" + ("yes" if server in KEEP else str(IDLE_CLOSE))] + target(server)


def ssh_close(server):
    """Close the shared connection of a server now (running commands and terminals keep going)."""
    if IS_WIN:
        return
    try:
        subprocess.run(SSH + ["-O", "exit"] + target(server), capture_output=True, timeout=5)
    except Exception:
        pass


def _keeper():
    """Re-open the connection of kept servers when it drops (network change, server reboot...)."""
    retry = {}
    while True:
        now = time.time()
        for s in list(KEEP):
            if retry.get(s, 0) > now or s not in servers():
                continue
            try:
                ok = subprocess.run(SSH + ["-O", "check"] + target(s), capture_output=True, timeout=5).returncode == 0
                if not ok:
                    ok = subprocess.run(ssh_argv(s) + ["true"], capture_output=True, timeout=25).returncode == 0
            except Exception:
                ok = False
            retry[s] = now + (60 if ok else 300)
        time.sleep(30)


class Protected(Exception):
    def __init__(self, server, what):
        super().__init__(f"{server} is a protected server")
        self.server, self.what = server, what


class Danger(Exception):
    def __init__(self, reasons):
        super().__init__("dangerous command: " + "; ".join(reasons))
        self.reasons = reasons


# commands that can wipe a server, its data or its containers in one go: asked again with a typed confirmation
DANGER_SH = [
    (r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*(--no-preserve-root\s+)?(/|/\*|~|~/\*?|\$HOME/?\*?|\.\.?/?\*?|/(bin|boot|etc|home|lib\w*|opt|root|sbin|srv|usr|var)/?\*?)(\s|;|&|\||$)",
     "rm -r on /, home or a system folder"),
    (r"\b(mkfs(\.\w+)?|wipefs|fdisk|sfdisk|parted)\b", "formats or repartitions a disk"),
    (r"\bdd\b[^;|&]*\bof=/dev/(sd|nvme|xvd|vd|hd|mmcblk)", "dd onto a disk device"),
    (r">\s*/dev/(sd|nvme|xvd|vd|hd)[a-z0-9]*\b", "writes over a disk device"),
    (r"\bdocker\s+(system|volume|image|container|network|builder)\s+prune\b", "docker prune deletes containers / images / volumes"),
    (r"\bdocker\s+(rm|rmi)\b[^;|&]*\$\(\s*docker\b", "deletes all containers / images"),
    (r"\bdocker[\s-]+compose\b[^;|&]*\bdown\b[^;|&]*(-v\b|--volumes|--rmi)", "compose down with volumes / images"),
    (r"(?:^|[;&|(]|\bsudo|\bsystemctl)\s*(shutdown|poweroff|halt|reboot|init\s+[06])(?![\w./-])", "shuts down or reboots the server"),
    (r"\brm\s+(-[a-zA-Z]+\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*/var/lib/(docker|mysql|postgresql|mongodb|containerd)/?(\s|;|&|\||$)",
     "rm -r on a database / docker data folder"),
    (r"\bchmod\s+(-[a-zA-Z]*\s+)*-?[a-zA-Z]*R[a-zA-Z]*\s+\S+\s+/(\s|$)|\bchown\s+(-[a-zA-Z]*\s+)*-?[a-zA-Z]*R[a-zA-Z]*\s+\S+\s+/(\s|$)", "changes permissions of the whole disk"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "fork bomb"),
    (r"\biptables\s+(-F|--flush)\b|\bufw\s+(disable|reset)\b", "removes firewall rules"),
    (r"\b(DROP|TRUNCATE)\s+(DATABASE|SCHEMA|TABLE)\b", "SQL: drops / empties a database or table"),
]
DANGER_SQL = [
    (r"^\s*(DROP)\s+(DATABASE|SCHEMA)\b", "drops a whole database"),
    (r"^\s*DROP\s+TABLE\b", "drops a table"),
    (r"^\s*TRUNCATE\b", "empties a table"),
    (r"^\s*(DELETE|UPDATE)\b(?![\s\S]*\bWHERE\b)", "DELETE / UPDATE without WHERE changes every row"),
    (r"^\s*ALTER\s+TABLE\b[\s\S]*\bDROP\b", "removes a column / index"),
    (r"^\s*(DROP\s+USER|REVOKE|GRANT)\b", "changes database users / permissions"),
]


DANGER_JSON = json.dumps({"sh": DANGER_SH, "sql": DANGER_SQL}).replace("</", "<\\/")


def danger_check(d, text, sql=False):
    """Raise Danger unless the user already confirmed (danger_ok) this exact text."""
    if d.get("danger_ok"):
        return
    found = []
    for pat, why in (DANGER_SQL if sql else DANGER_SH):
        if re.search(pat, text, re.I | re.M) and why not in found:
            found.append(why)
    if found:
        raise Danger(found)


def guard(d, server, what):
    """Protected servers: the UI must send the server name typed by the user (confirm_server) for any change."""
    if server in protected() and server not in (d.get("confirm_server") or "").split(","):
        raise Protected(server, what)


def servers():
    env = os.environ.get("ADHEERA_SERVERS")
    if env:
        return [s for s in re.split(r"[,\s]+", env) if s]
    out = []
    f = os.path.join(CONF, "servers")
    if os.path.exists(f) and os.path.getsize(f):
        out = [l.split()[0] for l in open(f) if l.strip() and not l.strip().startswith("#")]
    else:
        try:
            for l in open(f"{HOME}/.ssh/config"):
                p = l.split()
                if p and p[0].lower() == "host":
                    out += [h for h in p[1:] if not re.search(r"[*?!]", h) and h not in out]
        except OSError:
            pass
    for a in added_servers():
        if a["name"] not in out:
            out.append(a["name"])
    return out


JUMP_RE = re.compile(r"(?:([A-Za-z0-9._@\\-]+)@)?([A-Za-z0-9._-]+)(?::(\d{1,5}))?")


def _jump_opts(jump, depth=0):
    """ssh options to reach a server through a jump host (bastion). `jump` is a server added in Adheera,
    a Host from ~/.ssh/config, or [user@]host[:port]. Always non-interactive (BatchMode), so a password
    typed for the target is never offered to the jump host."""
    if not jump:
        return []
    if depth > 3:
        raise RemoteError("jump host chain is too long (max 3)")
    a = next((x for x in added_servers() if x["name"] == jump), None)
    hop = target_for(a, depth + 1) if a else None
    if hop is None:
        m = JUMP_RE.fullmatch(jump)
        if not m:
            raise RemoteError(f"bad jump host: {jump}")
        hop = (["-l", m[1]] if m[1] else []) + (["-p", m[3]] if m[3] else []) + [m[2]]
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-W", "%h:%p"] + [x.replace("%", "%%") for x in hop]
    return ["-o", "ProxyCommand=" + (subprocess.list2cmdline(argv) if IS_WIN else shlex.join(argv))]


def target_for(a, depth=0):
    t = _jump_opts(a.get("jump"), depth) + ["-p", str(a.get("port") or 22), "-o", "StrictHostKeyChecking=accept-new"]
    if a.get("key"):
        t += ["-i", os.path.expanduser(a["key"]), "-o", "IdentitiesOnly=yes"]
    if a.get("user"):
        t += ["-l", a["user"]]
    return t + [a["host"]]


def target(server):
    for a in added_servers():
        if a["name"] == server:
            return target_for(a)
    return [server]


def host_of(server):
    for a in added_servers():
        if a["name"] == server:
            return (f'{a.get("user") or ""}@{a["host"]}' + ("" if int(a.get("port") or 22) == 22 else f':{a["port"]}')
                    + (f' via {a["jump"]}' if a.get("jump") else ""))
    try:
        kv = {}
        for l in subprocess.run(["ssh", "-G", server], capture_output=True, text=True, timeout=5).stdout.splitlines():
            k, _, v = l.partition(" ")
            kv.setdefault(k, v)
        port = kv.get("port", "22")
        return f'{kv.get("user", "")}@{kv.get("hostname", server)}' + ("" if port == "22" else f":{port}")
    except Exception:
        return server


def ssh(server, cmd, stdin=None, timeout=60):
    try:
        p = subprocess.run(ssh_argv(server) + [cmd], input=stdin, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RemoteError(f"{server}: timed out after {timeout}s")
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def _noshell(server, rc, err):
    if rc != 0 and re.search(r"not allowed to execute '\S*/(ba|da)?sh ", err):
        INFO.setdefault(server, {})["noshell"] = True
        raise RemoteError(f"{server}: sudo here does not allow running a shell (sudoers has !/bin/sh). "
                          "Put sudo inside the command instead, e.g.  sudo docker ps  /  sudo systemctl restart nginx")


def run(server, script, elevate=False, stdin=None, timeout=60):
    """Run a POSIX sh script on server; with elevate=True run it as root via sudo."""
    body = "sh -c " + q(PRELUDE + script)
    if not elevate:
        return ssh(server, body, stdin, timeout)
    mode = INFO.get(server, {}).get("sudo")
    if mode == "nopass":
        rc, out, err = ssh(server, "sudo -n " + body, stdin, timeout)
        _noshell(server, rc, err)
        return rc, out, err
    if mode == "pass":
        pw = SUDO_PW.get(server)
        if pw is None:
            raise NeedSudo(server)
        assert stdin is None, "stdin not supported with password sudo"
        rc, out, err = ssh(server, "sudo -k -S -p '' " + body, (pw + "\n").encode(), timeout)
        if rc != 0 and re.search(r"incorrect password|Sorry, try again|no password was provided", err):
            SUDO_PW.pop(server, None)
            raise NeedSudo(server)
        _noshell(server, rc, err)
        return rc, out, err
    raise RemoteError(f"{server}: permission denied, and your user has no sudo rights here. "
                      "Ask the admin to add you to the 'docker' group or give sudo access.")


def _sudo_pre(server, lazy=False):
    """Shell preamble that sets $S (a sudo prefix, or empty) plus the stdin bytes it needs (the password line)."""
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    mode = INFO.get(server, {}).get("sudo")
    pw = SUDO_PW.get(server)
    if mode == "pass" and pw is None:
        if not lazy:
            raise NeedSudo(server)
        mode = None          # sudo not needed for this call; run without it
    if mode == "nopass":
        return 'S="sudo -n"; ', None
    if mode == "pass":
        return ('IFS= read -r P; printf "%s\\n" "$P" | sudo -S -p "" -v 2>/dev/null; unset P; '
                'if sudo -n true 2>/dev/null; then S="sudo -n"; else echo @@SUDOFAIL; S=; fi; '), (pw + "\n").encode()
    return 'S=; ', None


def srun(server, script, timeout=90, lazy=False, data=b""):
    """Run script as the normal user; inside it, $S is a sudo prefix for single commands and $DK is docker
    (with sudo if needed). Works on servers whose sudoers forbid shells (!/bin/sh) - only plain commands get sudo."""
    pre, stdin = _sudo_pre(server, lazy)
    pre += 'if docker info </dev/null >/dev/null 2>&1; then DK=docker; else DK="$S docker"; fi; '
    if data:
        stdin = (stdin or b"") + data
    rc, out, err = ssh(server, "sh -c " + q(PRELUDE + pre + script), stdin, timeout)
    if b"@@SUDOFAIL" in out:
        SUDO_PW.pop(server, None)
        raise NeedSudo(server)
    return rc, out, err


def need_docker_root(server):
    if server not in INFO or "docker" not in INFO[server]:
        probe(server)
    return not INFO[server]["docker"]


DK_PRE = ('D="$DK"; if $D compose version >/dev/null 2>&1; then C="$D compose"; '
          'elif command -v docker-compose >/dev/null 2>&1; then C="$S docker-compose"; else C="$D compose"; fi; ')


def drun(server, script, timeout=60):
    """Run a docker-related script, elevating only if this user can't use docker directly.
    On servers whose sudoers forbid shells, falls back to putting sudo on each docker command."""
    if not need_docker_root(server):
        return run(server, script, timeout=timeout)
    if not INFO.get(server, {}).get("noshell"):
        try:
            return run(server, script, elevate=True, timeout=timeout)
        except RemoteError:
            if not INFO.get(server, {}).get("noshell"):
                raise
    return srun(server, DK_PRE + script, timeout=timeout)


def dk(server, script, timeout=120):
    """srun for docker commands: $DK is docker (with sudo only when this user needs it)."""
    return srun(server, script, timeout=timeout, lazy=not need_docker_root(server))


def text(b): return ANSI.sub("", b.decode("utf-8", "replace"))


PROBE = r'''X=; if docker ps -q >/dev/null 2>&1; then echo DOCKER=1; X=docker; else echo DOCKER=0; sudo -n docker ps -q >/dev/null 2>&1 && X="sudo -n docker"; fi
e=$(sudo -n true 2>&1) && echo SUDO=nopass || { case "$e" in *assword*) echo SUDO=pass;; *) echo SUDO=none;; esac; }
if [ -n "$X" ]; then echo RUN=$($X ps -q | wc -l | tr -d ' ') ALL=$($X ps -aq | wc -l | tr -d ' ') VER=$($X version --format '{{.Server.Version}}' 2>/dev/null); fi
echo LOAD=$(cut -d' ' -f1 /proc/loadavg) NPROC=$(nproc 2>/dev/null || echo 1) UPTIME=$(cut -d. -f1 /proc/uptime)
echo MEM=$(awk '/^MemTotal/{t=$2}/^MemAvailable/{a=$2}END{if(t)printf "%d",(t-a)*100/t}' /proc/meminfo)
echo DISK=$(df -P / | awk 'NR==2{gsub("%","",$5);print $5}')
[ -r /etc/os-release ] && . /etc/os-release && echo OS=${ID}-${VERSION_ID}
command -v docker >/dev/null 2>&1 && echo HASD=1 || echo HASD=0
echo PM2=$(ps -eo args= 2>/dev/null | grep -c '^PM2 v.*God Daemon')
true'''


def _num(v, f=int):
    try:
        return f(v)
    except (TypeError, ValueError):
        return None


def probe(server):
    rc, out, err = ssh(server, "sh -c " + q(PROBE), timeout=20)
    if rc != 0:
        INFO[server] = {"state": "unreachable", "error": (err.strip().splitlines() or ["ssh failed"])[-1]}
        return False
    kv = dict(l.split("=", 1) for l in out.decode("utf-8", "replace").split() if "=" in l)
    dk, su = kv.get("DOCKER") == "1", kv.get("SUDO", "none")
    hasd = kv.get("HASD", "1") == "1"
    st = ("ok" if dk or not hasd else "sudo" if su == "nopass" or (su == "pass" and server in SUDO_PW)
          else "need_password" if su == "pass" else "no_access")
    m = {"load": _num(kv.get("LOAD"), float), "nproc": _num(kv.get("NPROC")), "uptime": _num(kv.get("UPTIME")),
         "mem": _num(kv.get("MEM")), "disk": _num(kv.get("DISK")), "run": _num(kv.get("RUN")),
         "all": _num(kv.get("ALL")), "ver": kv.get("VER") or None, "os": kv.get("OS") or None,
         "pm2": _num(kv.get("PM2")) or 0, "hasdocker": hasd}
    INFO[server] = {"docker": dk, "hasdocker": hasd, "sudo": su, "state": st, "error": "", "m": m}
    return True


def scan_one(server):
    found = []
    try:
        if probe(server):
            i = INFO[server]
            if not i.get("hasdocker", True):
                raise NoDocker()
            rc, out, err = drun(server, f"$D ps -a --format {q(FORMAT)}")
            if rc != 0:
                raise RemoteError(err.strip().splitlines()[-1] if err.strip() else "docker ps failed")
            for line in out.decode("utf-8", "replace").splitlines():
                f = line.split("\t")
                if len(f) < 8:
                    continue
                name, image, status, proj, svc, wd, cfg, ports = f[:8]
                files = [(x if x.startswith("/") else f"{wd}/{x}") for x in cfg.split(",") if x]
                found.append({"server": server, "name": name, "image": image, "status": status,
                              "running": status.startswith("Up"), "project": proj, "service": svc,
                              "workdir": wd, "files": files, "ports": ports})
            i["state"] = "ok" if i["docker"] else "sudo"
    except NoDocker:
        pass
    except NeedSudo:
        INFO[server]["state"] = "need_password"
    except RemoteError as e:
        INFO[server].update(state="no_access" if "sudo" in str(e) else "error", error=str(e))
    with LOCK:
        for k in [k for k in CONTAINERS if k[0] == server]:
            del CONTAINERS[k]
        for c in found:
            CONTAINERS[(server, c["name"])] = c


HOSTS = {}


def server_list():
    names = servers()
    added = {a["name"] for a in added_servers()}
    prot = protected()
    with LOCK:
        counts = {}
        for (s, _), c in CONTAINERS.items():
            counts[s] = counts.get(s, 0) + 1
    out = []
    for s in names:
        if s not in HOSTS:
            HOSTS[s] = host_of(s)
        out.append({"name": s, "host": HOSTS[s], "added": s in added, "count": counts.get(s),
                    "unlocked": s in SUDO_PW, "protected": s in prot, "keep": s in KEEP, "tag": TAGS.get(s), **INFO.get(s, {"state": "unknown"})})
    return out


def snapshot():
    order = servers()
    sv = server_list()
    with LOCK:
        cs = sorted(CONTAINERS.values(), key=lambda c: (order.index(c["server"]) if c["server"] in order else 99,
                                                         c["project"] or "~", c["name"]))
    return {"servers": sv, "containers": cs}


def get_c(d):
    c = CONTAINERS.get((d.get("server"), d.get("name")))
    if not c:
        raise RemoteError("container not found - rescan")
    return c


def compose_prefix(c, files=None, project_dir=False):
    # cd may fail when the project folder belongs to another user and sudo is only allowed per command
    # (sudo docker still reads it); --project-directory keeps relative paths and .env right either way
    return (f"cd {q(c['workdir'])} 2>/dev/null; $C --project-directory {q(c['workdir'])} -p {q(c['project'])} "
            + " ".join("-f " + q(f) for f in (files or c["files"])))


def check_file(c, path):
    if not c["files"]:
        raise RemoteError("this container was not started by docker compose")
    if path not in c["files"]:
        raise RemoteError("file is not a compose file of this container")


def file_run(server, script, per_cmd=None):
    """Try as normal user; exit 77 from the script means 'no permission' -> retry with sudo.
    Servers whose sudoers forbid shells (!/bin/sh) get `per_cmd` instead: the same steps with $S on each command."""
    rc, out, err = run(server, script)
    elevated = False
    if rc == 77:
        elevated = True
        if per_cmd and INFO.get(server, {}).get("noshell"):
            rc, out, err = srun(server, per_cmd)
        else:
            try:
                rc, out, err = run(server, script, elevate=True)
            except RemoteError:
                if not (per_cmd and INFO.get(server, {}).get("noshell")):
                    raise
                rc, out, err = srun(server, per_cmd)
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
    return rc, out, err, elevated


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
    elif not SETTINGS["homecheck"] and not d.get("check"):
        names = [n for n in names if n in KEEP]     # status check off: only servers that are connected anyway
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(probe, names))
    return {**page_payload(pg), "homecheck": SETTINGS["homecheck"]}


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
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "adheera", "-f", kp], check=True)
    return open(kp + ".pub").read().strip()


def install_key(tgt, pw, pub):
    """Log in once with the password (via SSH_ASKPASS, no extra tools) and add our public key."""
    if IS_WIN:
        raise RemoteError("adding a server with a password is not supported on Windows yet. "
                          "Copy your SSH public key to the server's ~/.ssh/authorized_keys, then add it without a password.")
    askpass = os.path.join(CACHE_DIR, "askpass.sh")
    if not os.path.exists(askpass):
        with open(askpass, "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "$ADHEERA_SSHPASS"\n')
        os.chmod(askpass, 0o700)
    env = dict(os.environ, SSH_ASKPASS=askpass, SSH_ASKPASS_REQUIRE="force",
               DISPLAY=os.environ.get("DISPLAY", ":0"), ADHEERA_SSHPASS=pw)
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
        raise RemoteError("Jump host: use a server name from adheera or ~/.ssh/config, or user@host:port")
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
        hint = "" if pw else " — if this server uses a password, choose 'Password' so Adheera can install your SSH key"
        if jump:
            hint += f" (check that `ssh {jump}` works without a password)"
        raise RemoteError(f"could not connect: {last}{hint}")


def r_server_add(d):
    entry = _server_entry(d)
    name = entry["name"]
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
            e["parent"] = path[-2]        # older Adheera versions read only this
        if len(path) > 2:
            e["path"] = path              # top group › … › group
        if n in prot:
            e["protected"] = True
        if n in TAGS:
            e["tag"] = TAGS[n]
        out.append(e)
    return {"adheera": "servers", "version": 1, "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "servers": out}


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
        for n in names:                    # in the background: the list shows each one as it answers
            threading.Thread(target=probe, args=(n,), daemon=True).start()
    return {"added": [e["name"] for e, *_ in adds]}


def r_server_get(d):
    a = next((x for x in added_servers() if x["name"] == d.get("name")), None)
    if not a:
        raise RemoteError("only servers added from adheera can be edited here - for others edit ~/.ssh/config")
    return {k: a.get(k, "") for k in ("name", "host", "user", "port", "key", "jump")}


def r_server_edit(d):
    old = d.get("old")
    lst = added_servers()
    i = next((n for n, a in enumerate(lst) if a["name"] == old), None)
    if i is None:
        raise RemoteError("only servers added from adheera can be edited here - for others edit ~/.ssh/config")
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


def r_sudo(d):
    s, pw = d["server"], d.get("password", "")
    rc, _, err = ssh(s, "sudo -k -S -p '' true", (pw + "\n").encode(), timeout=20)
    if rc != 0:
        if "tty" in err:
            raise RemoteError("this server's sudo requires a TTY (requiretty); ask admin to disable it for your user")
        raise RemoteError("wrong password" if re.search(r"incorrect|Sorry", err) else (err.strip() or "sudo failed"))
    SUDO_PW[s] = pw
    INFO.setdefault(s, {})["sudo"] = "pass"
    return {}


def r_file(d):
    c = get_c(d); check_file(c, d["path"])
    rc, out, err, elev = file_run(c["server"], f'f={q(d["path"])}; [ -r "$f" ] || exit 77; cat "$f"',
                                  f'f={q(d["path"])}; $S cat -- "$f"')
    if rc != 0:
        raise RemoteError(err.strip() or "cannot read file")
    return {"content": out.decode("utf-8", "replace"), "sha": hashlib.sha256(out).hexdigest(), "elevated": elev}


def r_validate(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    content = d["content"]
    diff = "".join(difflib.unified_diff(d.get("orig", "").splitlines(True), content.splitlines(True),
                                        f"{c['server']}:{path} (current)", "edited"))
    if not diff:
        return {"diff": "", "valid": True, "output": "", "tmp": None}
    rc, out, err = ssh(c["server"], 'sh -c ' + q('t=$(mktemp /tmp/adheera.XXXXXXXX) && cat > "$t" && echo "$t"'),
                       content.encode())
    if rc != 0:
        raise RemoteError("upload to /tmp failed: " + err)
    tmp = out.decode().strip()
    files = [tmp if f == path else f for f in c["files"]]
    rc, out, err = drun(c["server"], compose_prefix(c, files, project_dir=True) + " config -q 2>&1")
    return {"diff": diff, "valid": rc == 0, "output": text(out) + err, "tmp": tmp}


def r_save(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    tmp = d["tmp"]
    if not re.fullmatch(r"/tmp/adheera\.[A-Za-z0-9]+", tmp or ""):
        raise RemoteError("bad temp file")
    guard(d, c["server"], f"save {path}")
    script = (f'f={q(path)}; t={q(tmp)}; '
              'if [ "$(id -u)" != 0 ] && { [ ! -w "$f" ] || [ ! -r "$f" ] || [ ! -w "$(dirname "$f")" ]; }; then exit 77; fi; '
              f'[ "$(sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
              'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; cp -p "$f" "$b" && cat "$t" > "$f" && rm -f "$t" && echo "$b" && sha256sum "$f" | cut -d" " -f1')
    per_cmd = (f'f={q(path)}; t={q(tmp)}; '
               f'[ "$($S sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
               'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; $S cp -p "$f" "$b" && $S tee "$f" < "$t" > /dev/null && rm -f "$t" '
               '&& echo "$b" && $S sha256sum "$f" | cut -d" " -f1')
    rc, out, err, elev = file_run(c["server"], script, per_cmd)
    if rc == 75:
        raise RemoteError("the file was changed on the server by someone else after you opened it. Reload and redo your edit.")
    if rc != 0:
        raise RemoteError(err.strip() or f"save failed (exit {rc})")
    backup, sha = (out.decode().split() + ["", ""])[:2]
    return {"backup": backup, "sha": sha, "elevated": elev}


def r_discard(d):
    tmp = d.get("tmp") or ""
    if re.fullmatch(r"/tmp/adheera\.[A-Za-z0-9]+", tmp):
        ssh(d["server"], "rm -f " + q(tmp), timeout=15)
    return {}


def out_of(rc, out, err):
    return {"rc": rc, "output": (text(out) + ANSI.sub("", err)).strip()}


def r_action(d):
    c = get_c(d); a = d["action"]
    if a not in ("restart", "stop", "start"):
        raise RemoteError("bad action")
    guard(d, c["server"], f"{a} container {c['name']}")
    return out_of(*drun(c["server"], f"$D {a} {q(c['name'])}", timeout=180))


def r_remove(d):
    """docker rm a container. Must type the exact name; running containers need force=True."""
    c = get_c(d)
    if d.get("confirm") != c["name"]:
        raise RemoteError("confirmation name does not match")
    if c["running"] and not d.get("force"):
        raise RemoteError("container is running - stop it first or tick 'force'")
    guard(d, c["server"], f"remove container {c['name']}")
    flags = (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    rc, out, err = dk(c["server"], f"$DK rm{flags} {q(c['name'])} 2>&1")
    if rc == 0:
        CONTAINERS.pop((c["server"], c["name"]), None)
    return out_of(rc, out, err)


def r_bulk(d):
    """restart/stop/start/remove many containers; one ssh call per server, servers in parallel."""
    a = d.get("action")
    if a not in ("restart", "stop", "start", "remove"):
        raise RemoteError("bad action")
    items = [get_c(x) for x in (d.get("items") or [])[:300]]
    if not items:
        raise RemoteError("nothing selected")
    for sv in dict.fromkeys(c["server"] for c in items):
        guard(d, sv, f"{a} {sum(c['server'] == sv for c in items)} container(s)")
    if a == "remove":
        if d.get("confirm") != "delete":
            raise RemoteError("type delete to confirm")
        if any(c["running"] for c in items) and not d.get("force"):
            raise RemoteError("some selected containers are running - tick 'force'")
        cmd = "$D rm" + (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    else:
        cmd = "$D " + a
    by = {}
    for c in items:
        by.setdefault(c["server"], []).append(c["name"])
    results = []

    def one(sv, names):
        script = ("for n in " + " ".join(q(n) for n in names) + '; do printf "@@C %s\\n" "$n"; '
                  + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
        try:
            if a == "remove":
                rc, out, err = dk(sv, script.replace("$D ", "$DK "), timeout=300)
            else:
                rc, out, err = drun(sv, script, timeout=300)
        except NeedSudo:
            return [{"server": sv, "name": n, "rc": -1, "output": "sudo password needed - unlock this server first"} for n in names]
        except RemoteError as e:
            return [{"server": sv, "name": n, "rc": -1, "output": str(e)} for n in names]
        res, cur = [], None
        for line in text(out).splitlines():
            if line.startswith("@@C "):
                cur = {"server": sv, "name": line[4:], "rc": -1, "output": ""}
                res.append(cur)
            elif line.startswith("@@RC ") and cur:
                cur["rc"] = int(line[5:] or 1)
            elif cur:
                cur["output"] += line + "\n"
        if not res:
            res = [{"server": sv, "name": n, "rc": rc or 1, "output": err.strip() or "failed"} for n in names]
        return res

    ths, outs = [], {}
    for sv, names in by.items():
        t = threading.Thread(target=lambda sv=sv, names=names: outs.__setitem__(sv, one(sv, names)))
        t.start(); ths.append(t)
    for t in ths:
        t.join()
    for sv in by:
        results += outs.get(sv, [])
    if a == "remove":
        with LOCK:
            for r in results:
                if r["rc"] == 0:
                    CONTAINERS.pop((r["server"], r["name"]), None)
    return {"results": results}


# ---- images / volumes / networks ----
_USED = ('ids=$($DK ps -aq); if [ -n "$ids" ]; then $DK inspect --format '
         + q('{{.Image}}\t{{.Name}}\t{{.State.Running}}\t{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}')
         + ' $ids; fi')


def _parse_used(lines):
    used = []
    for l in lines:
        f = l.split("\t")
        if len(f) >= 3:
            used.append({"image": f[0], "name": f[1].lstrip("/"), "running": f[2] == "true",
                         "vols": (f[3] if len(f) > 3 else "").split()})
    return used


def _human(sz):
    m = re.match(r"([\d.]+)\s*([kKMGT]?B)", sz or "")
    if not m:
        return 0
    return int(float(m.group(1)) * {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}.get(m.group(2), 1))


def r_dres(d):
    s, kind = d.get("server"), d.get("kind")
    if s not in servers():
        raise RemoteError("unknown server")
    if kind == "images":
        script = ("$DK images --no-trunc --format " + q("{{.ID}}\t{{.Repository}}\t{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}")
                  + "; echo @@USED; " + _USED)
    elif kind == "volumes":
        script = "$DK volume ls --format " + q("{{.Name}}\t{{.Driver}}") + "; echo @@USED; " + _USED
        if d.get("sizes"):
            script += "; echo @@DF; $DK system df -v 2>/dev/null"
    elif kind == "networks":
        script = ('n=$($DK network ls -q); [ -n "$n" ] && $DK network inspect --format '
                  + q("{{.Name}}\t{{.Driver}}\t{{.Scope}}\t{{range .IPAM.Config}}{{.Subnet}} {{end}}\t{{range .Containers}}{{.Name}} {{end}}")
                  + ' $n')
    else:
        raise RemoteError("bad kind")
    rc, out, err = dk(s, script, timeout=240 if d.get("sizes") else 60)
    secs, cur = {"main": [], "used": [], "df": []}, "main"
    for l in text(out).splitlines():
        if l == "@@USED":
            cur = "used"
        elif l == "@@DF":
            cur = "df"
        else:
            secs[cur].append(l)
    if rc != 0 and not secs["main"]:
        raise RemoteError(err.strip() or f"docker failed (exit {rc})")
    used, items = _parse_used(secs["used"]), []
    if kind == "images":
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                by = [u for u in used if u["image"] == f[0]]
                items.append({"id": f[0], "repo": f[1], "tag": f[2], "size": f[3], "bytes": _human(f[3]), "created": f[4],
                              "used": [u["name"] for u in by], "running": any(u["running"] for u in by)})
    elif kind == "volumes":
        sizes, on = {}, False
        for l in secs["df"]:
            if l.startswith("Local Volumes space usage"):
                on = True
            elif on and l.strip() and not l.startswith("VOLUME NAME"):
                f = l.split()
                if len(f) >= 3:
                    sizes[f[0]] = f[-1]
            elif on and not l.strip() and sizes:
                on = False
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 2:
                by = [u for u in used if f[0] in u["vols"]]
                items.append({"name": f[0], "driver": f[1], "used": [u["name"] for u in by], "running": any(u["running"] for u in by),
                              "size": sizes.get(f[0]), "bytes": _human(sizes.get(f[0]))})
    else:
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                items.append({"name": f[0], "driver": f[1], "scope": f[2], "subnet": f[3].strip(), "used": f[4].split(),
                              "builtin": f[0] in ("bridge", "host", "none")})
    return {"items": items}


def r_dres_rm(d):
    s, kind, ident = d.get("server"), d.get("kind"), d.get("id") or ""
    if s not in servers():
        raise RemoteError("unknown server")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@<>-]{0,300}", ident) or "<none>" in ident:
        raise RemoteError("bad name")
    guard(d, s, f"delete {str(kind).rstrip('s')} {ident}")
    if kind == "images":
        cmd = "$DK rmi " + q(ident)
    elif kind == "volumes":
        if d.get("confirm") != ident:
            raise RemoteError("confirmation name does not match")
        cmd = "$DK volume rm " + q(ident)
    elif kind == "networks":
        if ident in ("bridge", "host", "none"):
            raise RemoteError("built-in network cannot be removed")
        cmd = "$DK network rm " + q(ident)
    else:
        raise RemoteError("bad kind")
    return out_of(*dk(s, cmd + " 2>&1", timeout=180))


def r_dres_bulk(d):
    """delete many images / volumes / networks on one server in one ssh call."""
    s, kind, ids = d.get("server"), d.get("kind"), [str(x) for x in (d.get("ids") or [])][:300]
    if s not in servers():
        raise RemoteError("unknown server")
    if not ids:
        raise RemoteError("nothing selected")
    guard(d, s, f"delete {len(ids)} {kind}")
    if d.get("confirm") != "delete":
        raise RemoteError("type delete to confirm")
    for i in ids:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,300}", i):
            raise RemoteError(f"bad name: {i}")
    if kind == "networks" and any(i in ("bridge", "host", "none") for i in ids):
        raise RemoteError("built-in networks cannot be removed")
    cmd = {"images": "$DK rmi", "volumes": "$DK volume rm", "networks": "$DK network rm"}.get(kind)
    if not cmd:
        raise RemoteError("bad kind")
    script = ("for n in " + " ".join(q(i) for i in ids) + '; do printf "@@C %s\\n" "$n"; '
              + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
    rc, out, err = dk(s, script, timeout=300)
    res, cur = [], None
    for line in text(out).splitlines():
        if line.startswith("@@C "):
            cur = {"id": line[4:], "rc": -1, "output": ""}
            res.append(cur)
        elif line.startswith("@@RC ") and cur:
            cur["rc"] = int(line[5:] or 1)
        elif cur:
            cur["output"] += line + "\n"
    if not res:
        raise RemoteError(err.strip() or f"failed (exit {rc})")
    return {"results": res}

def r_compose(d):
    c = get_c(d)
    if not c["files"]:
        raise RemoteError("not a docker compose container")
    p = compose_prefix(c)
    cmd = {"up": f"{p} up -d", "pull": f"{p} pull && $C -p {q(c['project'])} " + " ".join("-f " + q(f) for f in c["files"]) + " up -d",
           "ps": f"{p} ps", "restart-svc": f"{p} restart {q(c['service'])}"}.get(d["cmd"])
    if d["cmd"] == "rebuild":           # up -d with options, for this service or the whole project
        o = d.get("opts") or {}
        svc = f" {q(c['service'])}" if o.get("service", True) and c.get("service") else ""
        if svc and o.get("nodeps"):
            svc = " --no-deps" + svc
        flags = (" --build" if o.get("build", True) else "") + (" --force-recreate" if o.get("recreate", True) else "")
        cmd = (f"{p} build --no-cache{svc.replace(' --no-deps', '')} && " if o.get("nocache") else "") + f"{p} up -d{flags}{svc}"
        what = f"docker compose up -d{flags}{svc} ({c['project']})"
    else:
        what = f"docker compose {d['cmd']} ({c['project']})"
    if d["cmd"] != "ps":
        guard(d, c["server"], what)
    if not cmd:
        raise RemoteError("bad compose command")
    return out_of(*drun(c["server"], cmd + " 2>&1", timeout=3600 if d["cmd"] == "rebuild" else 900))


def r_logs(d):
    c = get_c(d); tail = max(10, min(int(d.get("tail", 300)), 20000))
    rc, out, err = drun(c["server"], f"$D logs --tail {tail} {q(c['name'])} 2>&1", timeout=60)
    return {"output": text(out) + err}


def r_inspect(d):
    c = get_c(d)
    rc, out, err = drun(c["server"], f"$D inspect {q(c['name'])}")
    if rc != 0:
        raise RemoteError(err)
    return {"output": json.dumps(json.loads(out), indent=2)}


def r_exec(d):
    c = get_c(d)
    danger_check(d, d.get("cmd") or "")
    guard(d, c["server"], f"run a command in container {c['name']}")
    return out_of(*drun(c["server"], f"$D exec {q(c['name'])} sh -c {q(d['cmd'])} 2>&1", timeout=120))


# ---------------- PM2 ----------------
PM2 = {}   # server -> {"me": user, "daemons": [ {user, home, pid, mine, locked, error, procs} ]}

# Finds node + pm2 for a running daemon (uses the daemon's own node, so nvm installs work) and runs
# pm2 as the daemon's owner. As root: sudo -u <owner>. Secrets never leave the server: jlist is
# filtered on the server with node, env vars are dropped.
PM2_SH = r"""
pm2res() { N=$(readlink /proc/$1/exe 2>/dev/null); [ -x "$N" ] || N=$(command -v node || command -v nodejs)
  [ -n "$N" ] || { echo "node not found on PATH"; return 70; }
  ND=$(dirname "$N"); B=
  for c in "$ND/pm2" "$ND/../lib/node_modules/pm2/bin/pm2" "$(command -v pm2)" /usr/local/bin/pm2 /usr/bin/pm2 \
           /usr/local/lib/node_modules/pm2/bin/pm2 /usr/lib/node_modules/pm2/bin/pm2; do
    [ -n "$c" ] && [ -e "$c" ] && { B=$c; break; }; done
  [ -n "$B" ] || { echo "pm2 binary not found"; return 70; }; }
pm2x() { u=$1 h=$2; shift 2
  if [ "$u" = "$(id -un)" ]; then HOME=$(dirname "$h") PM2_HOME=$h PATH="$ND:$PATH" "$N" "$B" "$@"
  else sudo -n -u "$u" env HOME="$(dirname "$h")" PM2_HOME="$h" PATH="$ND:$PATH" "$N" "$B" "$@"; fi; }
pm2list() { echo "@@PM2 $1 $3"; R=$(pm2res "$2") || { echo "{\"error\":\"$R\"}"; return; }
  pm2res "$2"; pm2x "$1" "$3" jlist 2>&1 | "$N" -e "$F"; }
"""
PM2_FILTER = r"""let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{let a=null;
for(const l of s.split("\n")){if(/^\[(\{|\])/.test(l)){try{a=JSON.parse(l);break}catch(e){}}}
if(!a){console.log(JSON.stringify({error:s.replace(/\x1b\[[0-9;]*m/g,"").trim().slice(-400)||"no output from pm2"}));return}
console.log(JSON.stringify(a.map(p=>{const e=p.pm2_env||{},m=p.monit||{};return{name:p.name,id:p.pm_id,pid:p.pid,
status:e.status,cpu:m.cpu,mem:m.memory,uptime:e.pm_uptime,created:e.created_at,restarts:e.restart_time,unstable:e.unstable_restarts,
mode:e.exec_mode,instances:e.instances,version:e.version,script:e.pm_exec_path,cwd:e.pm_cwd,interp:e.exec_interpreter,
node:e.node_version,args:Array.isArray(e.args)?e.args.join(" "):(e.args||""),out:e.pm_out_log_path,err:e.pm_err_log_path,
watch:!!e.watch,autorestart:e.autorestart!==false,maxmem:e.max_memory_restart||null,cron:e.cron_restart||null}})))})"""
PM2_DISCOVER = r"""echo "@@ME $(id -un)"; ps -eo user:40=,pid=,args= 2>/dev/null | grep 'PM2 v.*God Daemon' | grep -v grep"""


def _pm2_script(body):
    return f"F={q(PM2_FILTER)}\n" + PM2_SH + body


def _pm2_parse(out):
    res, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@PM2 "):
            _, u, h = line.split(" ", 2)
            cur = (u, h)
        elif cur and line.strip():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            res[cur] = v
            cur = None
    return res


def pm2_scan(server):
    rc, out, err = ssh(server, "sh -c " + q(PM2_DISCOVER), timeout=20)
    if rc not in (0, 1):
        raise RemoteError(err.strip() or "ssh failed")
    me, daemons = "", []
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ME "):
            me = line[5:].strip()
            continue
        m = re.match(r"\s*(\S+)\s+(\d+)\s+PM2 v(\S+): God Daemon \((.+)\)\s*$", line)
        if m:
            daemons.append({"user": m[1], "pid": int(m[2]), "pm2ver": m[3], "home": m[4], "procs": [],
                            "locked": False, "error": ""})
    sel = ((load_layout() or {}).get("pm2users") or {}).get(server)   # None = automatic
    for dm in daemons:
        dm["mine"] = dm["user"] == me
        dm["skip"] = bool(sel) and dm["user"] not in sel   # not selected: don't even read it
    # own daemons without sudo, other users' daemons with sudo (one call each)
    for mine in (True, False):
        grp = [dm for dm in daemons if dm["mine"] == mine and not dm["skip"]]
        if not grp:
            continue
        body = "\n".join(f"pm2list {q(dm['user'])} {dm['pid']} {q(dm['home'])}" for dm in grp)
        try:
            if not mine and INFO.get(server, {}).get("sudo") is None:
                probe(server)
            rc, o, e = run(server, _pm2_script(body), elevate=not mine, timeout=90)
            got = _pm2_parse(o)
            for dm in grp:
                v = got.get((dm["user"], dm["home"]))
                if isinstance(v, list):
                    dm["procs"] = v
                else:
                    dm["error"] = (v or {}).get("error") or (e.strip() or "could not read pm2 list")
        except NeedSudo:
            for dm in grp:
                dm["locked"] = True
        except RemoteError as ex:
            for dm in grp:
                dm["error"] = str(ex)
    PM2[server] = {"me": me, "daemons": daemons, "users": sel or None}
    return PM2[server]


def r_pm2_users(d):
    s, users = d.get("server"), d.get("users")
    if s not in servers():
        raise RemoteError("unknown server")
    if users is not None and (not isinstance(users, list) or not all(isinstance(u, str) and re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", u) for u in users)):
        raise RemoteError("bad user list")
    with LAYOUT_LOCK:
        lay = ensure_layout(); pu = lay.setdefault("pm2users", {})
        if users:
            pu[s] = users
        else:
            pu.pop(s, None)
        save_layout(lay)
    return {"pm2": pm2_scan(s)}


def get_pm2(d):
    s = d.get("server")
    for dm in PM2.get(s, {}).get("daemons", []):
        if dm["user"] == d.get("user") and dm["home"] == d.get("home"):
            for p in dm["procs"]:
                if p.get("id") == d.get("id"):
                    return s, dm, p
            raise RemoteError("process not found - refresh")
    raise RemoteError("pm2 daemon not found - refresh")


def pm2_run(s, dm, args, timeout=120):
    script = _pm2_script(f"R=$(pm2res {dm['pid']}) || {{ echo \"$R\"; exit 70; }}\npm2res {dm['pid']}\n"
                         f"pm2x {q(dm['user'])} {q(dm['home'])} {args} 2>&1")
    return run(s, script, elevate=not dm["mine"], timeout=timeout)


def r_pm2(d):
    return {"pm2": pm2_scan(d["server"]), "servers": server_list()}


def r_pm2_action(d):
    s, dm, p = get_pm2(d)
    a = d.get("action")
    if a not in ("restart", "reload", "stop", "start", "flush"):
        raise RemoteError("bad action")
    guard(d, s, f"pm2 {a} {p.get('name', '')}")
    rc, out, err = pm2_run(s, dm, f"{a} {int(p['id'])}")
    out = "\n".join(l for l in text(out).splitlines() if not re.search("[\u2500-\u257f]", l)).encode()
    if a in ("stop", "start", "restart", "reload"):
        try:
            pm2_scan(s)
        except Exception:
            pass
    return {**out_of(rc, out, err), "pm2": PM2.get(s)}


def r_pm2_save(d):
    s = d.get("server")
    dm = next((x for x in PM2.get(s, {}).get("daemons", []) if x["user"] == d.get("user") and x["home"] == d.get("home")), None)
    if not dm:
        raise RemoteError("pm2 daemon not found - refresh")
    return out_of(*pm2_run(s, dm, "save"))


def r_pm2_logs(d):
    s, dm, p = get_pm2(d)
    n = max(10, min(int(d.get("tail", 300)), 20000))
    parts = []
    for label, path in (("stdout", p.get("out")), ("stderr", p.get("err"))):
        if path and path != "/dev/null":
            parts.append(f"echo '@@LOG {label} '{q(path)}; tail -n {n} {q(path)} 2>&1")
    if not parts:
        return {"logs": []}
    rc, out, err = run(s, "\n".join(parts), elevate=not dm["mine"], timeout=60)
    logs, cur = [], None
    for line in text(out).splitlines(keepends=True):
        if line.startswith("@@LOG "):
            _, lab, path = line.rstrip("\n").split(" ", 2)
            cur = {"name": lab, "path": path, "text": ""}
            logs.append(cur)
        elif cur is not None:
            cur["text"] += line
    return {"logs": logs}


# ---------------- elevation helper ----------------
def can_elevate(server):
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    m = INFO.get(server, {}).get("sudo")
    return m == "nopass" or (m == "pass")      # 'pass' raises NeedSudo until unlocked -> UI asks once


# ---------------- disk analysis & cleanup ----------------
DISK_SH = r"""
echo @@DF; df -PB1 / /var/lib/docker /home 2>/dev/null | awk 'NR>1{print $6"\t"$2"\t"$3"\t"$4}' | sort -u
if $DK info >/dev/null 2>&1; then
  echo @@DOCKER; $DK system df --format '{{.Type}}\t{{.TotalCount}}\t{{.Active}}\t{{.Size}}\t{{.Reclaimable}}' 2>/dev/null
  echo @@CNAMES; $DK ps -a --no-trunc --format '{{.ID}}\t{{.Names}}' 2>/dev/null
fi
echo @@CLOGS; $S find /var/lib/docker/containers -name '*-json.log' -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '{print $1*512"\t"$2}' | sort -rn | head -20
echo @@JOURNAL; $S journalctl --disk-usage 2>/dev/null | grep -o '[0-9.]*[KMGT]\?B\?' | head -1
echo @@VARLOG; $S du -s -B1 /var/log 2>/dev/null | cut -f1
echo @@ROTATED; $S find /var/log -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -printf '%b\n' 2>/dev/null | awk '{s+=$1*512;n++}END{print s+0"\t"n+0}'
echo @@BIGLOGS; $S find /var/log -type f -size +50M -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '$1*512>50000000{print $1*512"\t"$2}' | sort -rn | head -10
echo @@PM2; $S du -s -B1 /root/.pm2/logs /home/*/.pm2/logs 2>/dev/null
echo @@TOPDIRS; $S timeout 45 du -x -B1 -d1 --exclude=/var/lib/docker --exclude=/var/lib/containerd /var /var/lib /home /opt /srv /root /tmp /usr/local 2>/dev/null | sort -rn | awk '!seen[$2]++' | head -20
true
"""


def _sz(v):
    m = re.match(r"([\d.]+)\s*([KMGT]?)B?", v or "")
    if not m:
        return 0
    return int(float(m[1]) * {"": 1, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m[2]])


def r_disk(d):
    s = d["server"]
    rc, out, err = srun(s, DISK_SH, timeout=150)
    el = INFO.get(s, {}).get("sudo") in ("nopass", "pass")
    sec, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@"):
            cur = line[2:].strip(); sec[cur] = []
        elif cur and line.strip():
            sec[cur].append(line.split("\t"))
    names = {r[0]: r[1] for r in sec.get("CNAMES", []) if len(r) > 1}
    res = {"elevated": el,
           "df": [{"mount": r[0], "size": int(r[1]), "used": int(r[2]), "free": int(r[3])} for r in sec.get("DF", []) if len(r) == 4],
           "docker": [{"type": r[0], "total": r[1], "active": r[2], "size": _sz(r[3]), "reclaim": _sz(r[4]),
                       "reclaim_txt": r[4]} for r in sec.get("DOCKER", []) if len(r) >= 5],
           "has_docker": "DOCKER" in sec,
           "clogs": [{"size": int(r[0]), "path": r[1], "name": names.get(r[1].split("/")[-2], r[1].split("/")[-2][:12])}
                     for r in sec.get("CLOGS", []) if len(r) == 2 and r[0].isdigit()],
           "journal": _sz((sec.get("JOURNAL") or [[""]])[0][0]),
           "varlog": int((sec.get("VARLOG") or [["0"]])[0][0] or 0),
           "rotated": dict(zip(("size", "count"), map(int, (sec.get("ROTATED") or [["0", "0"]])[0][:2]))) if sec.get("ROTATED") else {"size": 0, "count": 0},
           "biglogs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("BIGLOGS", []) if len(r) == 2 and r[0].isdigit()],
           "pm2": [{"size": int(r[0] or 0), "path": r[1]} for r in sec.get("PM2", []) if len(r) == 2],
           "topdirs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("TOPDIRS", []) if len(r) == 2 and r[0].isdigit()]}
    return res


CLEAN = {
    "docker_dangling": ("$DK image prune -f", ""),
    "docker_images": ("$DK image prune -a -f", ""),
    "docker_builder": ("$DK builder prune -f", ""),
    "docker_containers": ("$DK container prune -f", ""),
    "clogs_big": ("$S find /var/lib/docker/containers -name '*-json.log' -size +100M -exec truncate -s 0 {} + && echo done", ""),
    "journal": ("$S journalctl --vacuum-size=200M", ""),
    "rotated": ("$S find /var/log -type f \\( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \\) -print -delete | wc -l | sed 's/$/ files deleted/'", ""),
}


def r_cleanup(d):
    s, a, arg = d["server"], d.get("action"), d.get("arg", "")
    guard(d, s, "disk cleanup")
    if a in CLEAN:
        cmd = CLEAN[a][0]
    elif a == "clog" and re.fullmatch(r"/var/lib/docker/containers/[0-9a-f]{64}/[0-9a-f]{64}-json\.log", arg):
        cmd = f"$S truncate -s 0 {q(arg)} && echo emptied {q(arg)}"
    elif a == "pm2logs" and re.fullmatch(r"(/root|/home/[A-Za-z0-9._-]+)/\.pm2/logs", arg):
        cmd = (f"$S find {q(arg)} -type f -name '*__*.log' -delete; "          # pm2-logrotate old files
               f"$S find {q(arg)} -type f -name '*.log' -exec truncate -s 0 {{}} + ; echo emptied PM2 logs in {q(arg)}")
    else:
        raise RemoteError("bad cleanup action")
    rc, out, err = srun(s, f"df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'; {cmd} 2>&1; df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'",
                        timeout=600)
    t = text(out)
    fr = re.findall(r"@@FREE (\d+)", t)
    freed = int(fr[-1]) - int(fr[0]) if len(fr) == 2 else None
    return {"rc": rc, "output": re.sub(r"@@FREE \d+\n?", "", t + err).strip(), "freed": freed}


# ---------------- run a command on many servers ----------------
def r_multirun(d):
    srvs, cmd, sudo = d.get("servers") or [], (d.get("cmd") or "").strip(), bool(d.get("sudo"))
    if not cmd:
        raise RemoteError("enter a command")
    known = servers()
    srvs = [x for x in srvs if x in known][:50]
    danger_check(d, cmd)
    for sv in srvs:
        guard(d, sv, "run a command")
    tmo = max(5, min(int(d.get("timeout") or 120), 900))

    def one(sv):
        t0 = time.time()
        try:
            rc, out, err = run(sv, cmd, elevate=sudo, timeout=tmo)
            return {"server": sv, "rc": rc, "output": (text(out) + ANSI.sub("", err)).rstrip()[-200000:], "ms": int((time.time() - t0) * 1000)}
        except NeedSudo:
            return {"server": sv, "rc": None, "need_sudo": True, "output": "sudo password needed - unlock this server first"}
        except Exception as e:
            return {"server": sv, "rc": None, "output": str(e)}
    with ThreadPoolExecutor(16) as ex:
        return {"results": list(ex.map(one, srvs))}


# ---------------- saved commands (runbooks) ----------------
CMDS_JSON = os.path.join(CONF, "commands.json")


def load_cmds():
    try:
        return json.load(open(CMDS_JSON))
    except (OSError, ValueError):
        return [{"id": "disk", "name": "Disk usage", "cmd": "df -h / && echo && du -xsh /var/log /var/lib/docker 2>/dev/null", "sudo": False},
                {"id": "docker-ps", "name": "Docker containers", "cmd": "docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'", "sudo": False},
                {"id": "pm2", "name": "PM2 list", "cmd": "pm2 list", "sudo": False},
                {"id": "mem", "name": "Memory & load", "cmd": "uptime && free -h", "sudo": False},
                {"id": "top-cpu", "name": "Top CPU processes", "cmd": "ps -eo pid,user,%cpu,%mem,etime,cmd --sort=-%cpu | head -15", "sudo": False}]


def r_cmds(d):
    op = d.get("op", "list")
    lst = load_cmds()
    if op == "save":
        name, cmd = (d.get("name") or "").strip()[:60], (d.get("cmd") or "").strip()
        if not name or not cmd:
            raise RemoteError("name and command are required")
        cid = d.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-" + secrets.token_hex(2)
        lst = [c for c in lst if c["id"] != cid] + [{"id": cid, "name": name, "cmd": cmd, "sudo": bool(d.get("sudo"))}]
    elif op == "delete":
        lst = [c for c in lst if c["id"] != d.get("id")]
    if op in ("save", "delete"):
        os.makedirs(CONF, exist_ok=True)
        json.dump(lst, open(CMDS_JSON, "w"), indent=2)
    return {"cmds": lst}


# ---------------- global search index ----------------
INDEX = {"t": 0}


def r_index(d):
    if d.get("force") or time.time() - INDEX["t"] > 90:
        lay = ensure_layout()
        dk, pm = page_servers(lay, "docker"), page_servers(lay, "pm2")
        if not SETTINGS["homecheck"]:       # only what is connected anyway; others show what was seen last
            dk, pm = [x for x in dk if x in KEEP], [x for x in pm if x in KEEP]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(scan_one, dk))

            def ps(sv):
                try:
                    pm2_scan(sv)
                except Exception:
                    pass
            list(ex.map(ps, pm))
        INDEX["t"] = time.time()
    lay = ensure_layout()
    pm = page_servers(lay, "pm2")
    procs = []
    for sv in pm:
        dd = PM2.get(sv)
        if not dd:
            continue
        for dm in dd["daemons"]:
            procs += [{"server": sv, "user": dm["user"], "home": dm["home"], "id": p.get("id"), "name": p.get("name"),
                       "status": p.get("status"), "script": p.get("script") or "", "cwd": p.get("cwd") or ""} for p in dm["procs"]]
    with LOCK:
        cs = list(CONTAINERS.values())
    return {"containers": cs, "pm2": procs, "pages": {"docker": page_servers(lay, "docker"), "pm2": pm}, "servers": server_list()}


ROUTES = {"/api/servers": r_servers, "/api/server_add": r_server_add, "/api/server_remove": r_server_remove,
          "/api/server_get": r_server_get, "/api/defaults": r_defaults, "/api/servers_import": r_servers_import, "/api/server_edit": r_server_edit,
          "/api/scan": r_scan, "/api/stats": r_stats, "/api/hist": r_hist,"/api/sudo": r_sudo, "/api/file": r_file, "/api/validate": r_validate,
          "/api/save": r_save, "/api/discard": r_discard, "/api/action": r_action, "/api/remove": r_remove, "/api/bulk": r_bulk, "/api/dres": r_dres, "/api/dres_rm": r_dres_rm, "/api/dres_bulk": r_dres_bulk, "/api/compose": r_compose,
          "/api/logs": r_logs, "/api/inspect": r_inspect, "/api/exec": r_exec,
          "/api/pm2": r_pm2, "/api/disk": r_disk, "/api/cleanup": r_cleanup, "/api/multirun": r_multirun, "/api/cmds": r_cmds, "/api/index": r_index, "/api/pm2_users": r_pm2_users, "/api/layout": r_layout, "/api/layout_get": lambda d: {"layout": ensure_layout()[d.get("page") if d.get("page") in PAGES else "docker"]}, "/api/pm2_action": r_pm2_action, "/api/pm2_save": r_pm2_save, "/api/pm2_logs": r_pm2_logs}


# ---------------- web terminal (WebSocket <-> pty running `ssh -tt server`) ----------------
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WS:
    def __init__(self, sock):
        self.sock, self.lock = sock, threading.Lock()

    def _read(self, n):
        b = b""
        while len(b) < n:
            c = self.sock.recv(n - len(b))
            if not c:
                raise EOFError
            b += c
        return b

    def recv(self):
        """Returns (opcode, payload) of a complete message."""
        data, op0 = b"", None
        while True:
            h = self._read(2)
            fin, op, masked, ln = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            if ln > 1 << 22:
                raise EOFError
            mask = self._read(4) if masked else b"\0\0\0\0"
            pl = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(ln)))
            if op >= 8:                      # control frame
                if op == 9:
                    self.send(pl, 0xA)
                    continue
                if op == 0xA:
                    continue
                return op, pl
            if op0 is None:
                op0 = op
            data += pl
            if fin:
                return op0, data

    def send(self, data, op=2):
        n = len(data)
        h = bytes([0x80 | op]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                  else bytes([127]) + struct.pack(">Q", n))
        with self.lock:
            self.sock.sendall(h + data)


def terminal(handler, server, container=None, remote_cmd=None, answer=None, argv=None):
    req = handler.headers
    key = req.get("Sec-WebSocket-Key", "")
    acc = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
    handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
    handler.wfile.flush()
    ws = WS(handler.connection)
    pid, fd = pty.fork()
    if pid == 0:                                         # child: the ssh session
        os.environ["TERM"] = "xterm-256color"
        if argv:                                         # e.g. kubectl exec -it … (Kubernetes page)
            try:
                os.execvp(argv[0], argv)
            finally:
                os._exit(127)
        cmd = ssh_argv(server)
        i = cmd.index("BatchMode=yes"); del cmd[i - 1:i + 1]   # allow interactive prompts (passwords, host keys)
        remote = []
        if container:   # interactive shell inside a container (sudo asks its password in the terminal if needed)
            dk = "docker" if INFO.get(server, {}).get("docker", True) else "sudo docker"
            remote = [f"{dk} exec -it {q(container)} sh -c " + q("command -v bash >/dev/null && exec bash || exec sh")]
        if remote_cmd:
            remote = [remote_cmd]
        try:
            os.execvp("ssh", cmd[:-len(target(server))] + ["-tt"] + target(server) + remote)
        finally:
            os._exit(127)
    alive = True
    ans = {"want": answer, "buf": b"", "until": time.time() + 120}   # answer one prompt (the mysql password) once

    def pump():                                          # pty -> browser
        nonlocal alive
        try:
            while alive:
                r, _, _ = select.select([fd], [], [], 0.5)
                if r:
                    try:
                        b = os.read(fd, 65536)
                    except OSError:
                        b = b""
                    if not b:
                        break
                    ws.send(b)
                    if ans["want"]:
                        ans["buf"] = (ans["buf"] + b)[-256:]
                        if ans["want"][0] in ans["buf"]:
                            os.write(fd, ans["want"][1] + b"\r")
                            ans["want"] = None
                        elif time.time() > ans["until"]:
                            ans["want"] = None
        except Exception:
            pass
        alive = False
        try:
            ws.send(b"\r\n\x1b[2m[session closed]\x1b[0m\r\n")
            ws.send(b"", 8)
        except Exception:
            pass

    t = threading.Thread(target=pump, daemon=True); t.start()
    try:
        while alive:
            op, pl = ws.recv()
            if op == 8:
                break
            if not pl:
                continue
            if pl[:1] == b"\x01":                         # resize: \x01{"c":cols,"r":rows}
                try:
                    j = json.loads(pl[1:]); fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(j["r"]), int(j["c"]), 0, 0))
                except (ValueError, KeyError, OSError):
                    pass
            else:                                        # keystrokes
                os.write(fd, pl[1:] if pl[:1] == b"\x00" else pl)
    except (EOFError, OSError, ConnectionError):
        pass
    finally:
        alive = False
        try:
            os.killpg(pid, signal.SIGHUP)        # the whole session (pty.fork made the child a group leader), e.g. kubectl under sh
        except OSError:
            try:
                os.kill(pid, signal.SIGHUP)
            except OSError:
                pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        handler.close_connection = True


# ---------------- file browser / download ----------------
def _clean_path(p):
    p = (p or "").strip() or "~"
    if "\0" in p or "\n" in p or len(p) > 1024:
        raise RemoteError("bad path")
    return p


def _rpath(p):
    """shell expression for a remote path; ~ expands to the login user's home"""
    if p == "~" or p.startswith("~/"):
        return '"$HOME"' + (q(p[1:]) if len(p) > 1 else "")
    return q(p)


def r_ls(d):
    s, p = d["server"], _clean_path(d.get("path"))
    P = _rpath(p)
    script = (f'P={P}; if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file or folder"; exit 0; fi; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then K=dir; else K=file; fi; '
              'cd / ; R=$(readlink -f "$P" 2>/dev/null || $S readlink -f "$P"); echo "@@PATH $R"; echo "@@KIND $K"; '
              'if [ "$K" = dir ]; then if [ -r "$P" ] && [ -x "$P" ]; then F=; else F=$S; echo @@SUDO; fi; '
              '$F find "$P" -mindepth 1 -maxdepth 1 -printf "%y\\t%s\\t%T@\\t%u\\t%g\\t%m\\t%f\\n" 2>/dev/null | head -2000; '
              'else if [ -r "$P" ]; then :; else echo @@SUDO; fi; $S stat --printf "f\\t%s\\t%Y\\t%U\\t%G\\t%a\\t%n\\n" "$P" 2>/dev/null || stat --printf "f\\t%s\\t%Y\\t%U\\t%G\\t%a\\t%n\\n" "$P"; fi')
    rc, out, err = srun(s, script, timeout=40, lazy=True)       # try without sudo first
    if b"@@SUDO" in out and _sudo_locked(s):
        raise NeedSudo(s)                                          # this folder/file needs sudo: ask, then the UI retries
    res = {"path": p, "kind": "dir", "items": [], "sudo": False}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line.startswith("@@KIND "):
            res["kind"] = line[7:]
        elif line == "@@SUDO":
            res["sudo"] = True
        else:
            f = line.split("\t", 6)
            if len(f) == 7:
                try:
                    res["items"].append({"type": {"d": "dir", "l": "link"}.get(f[0], "file"), "size": int(f[1]),
                                         "mtime": int(float(f[2])), "owner": f[3], "group": f[4], "mode": f[5],
                                         "name": f[6].split("/")[-1]})
                except ValueError:
                    pass
    res["items"].sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return res


ROUTES["/api/ls"] = r_ls

# ---- edit a text file on the server ----
EDIT_MAX = 5 * 1024 * 1024


def r_fread(d):
    s, p = d["server"], _clean_path(d.get("path"))
    script = ('P=' + _rpath(p) + '; '
              'if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file"; exit 0; fi; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then echo "@@ERR this is a folder"; exit 0; fi; '
              'if [ -r "$P" ]; then F=; elif [ -n "$S" ] && $S test -r "$P"; then F=$S; echo @@SUDO; '
              'else echo "@@ERR you have no permission to read this file"; exit 0; fi; '
              'echo "@@PATH $(readlink -f "$P" 2>/dev/null || echo "$P")"; '
              'echo "@@SIZE $($F stat -c %s "$P")"; '
              'if [ -w "$P" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo "@@W?"; fi; '
              f'[ "$($F stat -c %s "$P")" -le {EDIT_MAX} ] || exit 0; '
              'echo @@DATA; $F base64 -w0 "$P"; echo')
    rc, out, err = srun(s, script, timeout=60, lazy=True)       # try without sudo first
    if b"@@ERR you have no permission" in out and _sudo_locked(s):
        raise NeedSudo(s)                                          # ask for the password, then the UI retries
    res, data = {"path": p, "sudo": False, "writable": "no", "size": 0}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if data is not None:
            data += line
        elif line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        elif line.startswith("@@PATH "):
            res["path"] = line[7:]
        elif line.startswith("@@SIZE "):
            res["size"] = int(line[7:] or 0)
        elif line == "@@SUDO":
            res["sudo"] = True
        elif line == "@@W":
            res["writable"] = "yes"
        elif line == "@@WSUDO":
            res["writable"] = "sudo"
        elif line == "@@W?" and _sudo_locked(s):
            res["writable"] = "sudo"                               # sudo not unlocked yet; saving will ask for it
        elif line == "@@DATA":
            data = ""
    if res["size"] > EDIT_MAX:
        raise RemoteError(f"this file is {res['size'] / 1048576:.1f} MB; editing works up to {EDIT_MAX // 1048576} MB. Download it instead.")
    if data is None:
        raise RemoteError((err.strip() or "could not read the file")[-300:])
    raw = base64.b64decode(data)
    if b"\0" in raw[:65536]:
        raise RemoteError("this looks like a binary file, so it can't be edited here. Download it instead.")
    try:
        res["content"] = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RemoteError("this file is not UTF-8 text, so it can't be edited here. Download it instead.")
    res["sha"] = hashlib.sha256(raw).hexdigest()
    return res


def _sudo_locked(server):
    """sudo needs a password here and it hasn't been entered yet."""
    return INFO.get(server, {}).get("sudo") == "pass" and server not in SUDO_PW


def r_fdiff(d):
    a, b, name = d.get("orig", ""), d.get("content", ""), d.get("name", "file")
    return {"diff": "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), f"{name} (on server)", f"{name} (edited)"))}


def r_fwrite(d):
    s, p, sha = d["server"], _clean_path(d.get("path")), d.get("sha") or ""
    data = (d.get("content") or "").encode("utf-8")
    if len(data) > EDIT_MAX:
        raise RemoteError("too large to save from the editor")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise RemoteError("missing file version - reopen the file")
    guard(d, s, f"save {p}")
    script = ('P=' + _rpath(p) + '; B=' + ("1" if d.get("backup", True) else "0") + '; '
              'T=$(mktemp "${TMPDIR:-/tmp}/adheera.XXXXXX") || exit 70; cat > "$T"; '
              'D=$(dirname "$P"); '
              'if [ -w "$P" ] && { [ "$B" = 0 ] || [ -w "$D" ]; }; then F=; elif [ -n "$S" ]; then F=$S; else rm -f "$T"; exit 77; fi; '
              'cur=$($F sha256sum "$P" | cut -d" " -f1); [ "$cur" = ' + q(sha) + ' ] || { rm -f "$T"; exit 75; }; '
              'if [ "$B" = 1 ]; then BK="$P.bak.$(date +%Y%m%d-%H%M%S)"; $F cp -p "$P" "$BK" || { rm -f "$T"; exit 74; }; echo "@@BAK $BK"; fi; '
              '$F tee "$P" < "$T" > /dev/null; rc=$?; rm -f "$T"; [ $rc = 0 ] || exit 73; '
              '[ -n "$F" ] && echo @@SUDO; echo "@@SHA $($F sha256sum "$P" | cut -d" " -f1)"')
    rc, out, err = srun(s, script, timeout=120, data=data, lazy=True)
    if rc == 77 and _sudo_locked(s):
        raise NeedSudo(s)
    msg = {75: "the file was changed on the server after you opened it. Reload it (copy your edits first) and try again.",
           77: "you have no permission to write this file, and no sudo on this server.",
           74: "could not create the backup copy, so nothing was saved.",
           73: "writing the file failed.", 70: "could not create a temporary file on the server."}
    if rc != 0:
        raise RemoteError(msg.get(rc, "") + (" " + err.strip()[-300:] if err.strip() else "") or f"save failed (exit {rc})")
    res = {"backup": None, "sha": None, "sudo": False}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@BAK "):
            res["backup"] = line[6:]
        elif line.startswith("@@SHA "):
            res["sha"] = line[6:]
        elif line == "@@SUDO":
            res["sudo"] = True
    if res["sha"] != hashlib.sha256(data).hexdigest():
        raise RemoteError("saved, but the file on the server doesn't match what was sent - please reload and check it.")
    return res


def _compose_target(s, path):
    """The compose project a file belongs to: the running/stopped project that was started with it
    (same project name and all its -f files), else a new project in the file's folder."""
    rc, out, err = run(s, "readlink -f " + _rpath(path) + " 2>/dev/null || echo " + _rpath(path), timeout=20)
    ap = out.decode("utf-8", "replace").strip() or path
    rc, out, err = drun(s, f"$D ps -a --format {q(FORMAT)}", timeout=60)
    if rc == 0:
        names = {}
        for line in out.decode("utf-8", "replace").splitlines():
            f = line.split("\t")
            if len(f) >= 7 and f[3] and ap in f[6].split(","):
                names.setdefault((f[3], f[5], f[6]), []).append(f[0])
        if names:
            (proj, wd, files), cs = next(iter(names.items()))
            return {"path": ap, "project": proj, "workdir": wd or os.path.dirname(ap), "files": files.split(","), "containers": sorted(cs)}
    return {"path": ap, "project": None, "workdir": os.path.dirname(ap) or "/", "files": [ap], "containers": []}


def r_fcompose(d):
    s, op = d["server"], d.get("op")
    t = _compose_target(s, _clean_path(d.get("path")))
    pre = (f"cd {q(t['workdir'])} 2>/dev/null; $C --project-directory {q(t['workdir'])} " + (f"-p {q(t['project'])} " if t["project"] else "")
           + " ".join("-f " + q(f) for f in t["files"]))
    shown = pre.replace("$C", "docker compose")
    if op == "info":
        return {**t, "cmd": shown}
    if op == "check":
        rc, out, err = drun(s, pre + " config -q 2>&1", timeout=120)
        return {**t, "cmd": shown, "valid": rc == 0, "output": (text(out) + err).strip()}
    if op not in ("up", "pull"):
        raise RemoteError("bad compose command")
    guard(d, s, f"docker compose {'pull + ' if op == 'pull' else ''}up -d ({t['project'] or t['workdir']})")
    cmd = f"{pre} config -q 2>&1 && " + (f"{pre} pull 2>&1 && " if op == "pull" else "") + f"{pre} up -d 2>&1; r=$?; {pre} ps 2>&1; exit $r"
    return {**t, "cmd": shown, **out_of(*drun(s, cmd, timeout=900))}


ROUTES.update({"/api/fread": r_fread, "/api/fdiff": r_fdiff, "/api/fwrite": r_fwrite, "/api/fcompose": r_fcompose})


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


# ---- port forwarding: a remote port of a server on localhost (ssh -L), while Adheera runs ----
TUNNELS = {}      # id -> {"server", "lport", "rhost", "rport", "proc", "err", "started"}
TUN_LOCK = threading.Lock()


def _port_free(p):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p))
        return s.getsockname()[1]
    except OSError:
        return 0
    finally:
        s.close()


def _tun_pub(i, t):
    alive = t["proc"].poll() is None
    return {"id": i, "server": t["server"], "lport": t["lport"], "rhost": t["rhost"], "rport": t["rport"],
            "alive": alive, "err": "" if alive else (t["err"].strip().splitlines() or ["stopped"])[-1], "started": t["started"]}


def _tun_start(server, lport, rhost, rport):
    # its own connection (not the shared one): it must not keep the shared connection open, nor die with it
    argv = (["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none"] + SSH[1:] +
            ["-N", "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{lport}:{'[' + rhost + ']' if ':' in rhost else rhost}:{rport}"] + target(server))
    pr = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = {"server": server, "lport": lport, "rhost": rhost, "rport": rport, "proc": pr, "err": "", "started": time.time()}

    def drain():
        for line in pr.stderr:
            t["err"] = (t["err"] + line.decode("utf-8", "replace"))[-2000:]
    threading.Thread(target=drain, daemon=True).start()
    for _ in range(40):            # up to ~8 s: wait until the local port answers or ssh gives up
        if pr.poll() is not None:
            time.sleep(.1)
            raise RemoteError(f"{server}: " + ((t["err"].strip().splitlines() or ["ssh exited"])[-1]))
        c = socket.socket(); c.settimeout(.2)
        try:
            c.connect(("127.0.0.1", lport)); c.close(); return t
        except OSError:
            c.close(); time.sleep(.2)
    pr.kill()
    raise RemoteError(f"{server}: the tunnel did not come up (timed out)")


def tunnels_close():
    for t in list(TUNNELS.values()):
        if t["proc"].poll() is None:
            t["proc"].terminate()


def r_tunnel(d):
    op = d.get("op", "list")
    if op == "list":
        with TUN_LOCK:
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    if op in ("stop", "forget"):
        with TUN_LOCK:
            t = TUNNELS.get(d.get("id"))
            if not t:
                raise RemoteError("no such tunnel")
            if t["proc"].poll() is None:
                t["proc"].terminate()
                try:
                    t["proc"].wait(3)
                except subprocess.TimeoutExpired:
                    t["proc"].kill()
            if op == "forget":
                TUNNELS.pop(d["id"], None)
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    server = d.get("server")
    if server not in servers():
        raise RemoteError("unknown server")
    if op == "ports":              # what listens on the server, to pick from
        rc, out, err = ssh(server, "ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null", timeout=20)
        ports = {}
        for line in out.decode("utf-8", "replace").splitlines():
            f = line.split()
            for i in range(len(f) - 1):        # local address = the field before the peer address (…:* )
                m = re.fullmatch(r"\[?(.*?)\]?:(\d{1,5})", f[i])
                if m and re.fullmatch(r".*:(\d+|\*)", f[i + 1]):
                    a, pnum = m.group(1).split("%")[0], int(m.group(2))
                    if pnum not in ports or a in ("127.0.0.1", "::1", "localhost"):
                        ports[pnum] = a
                    break
        return {"ports": [{"port": k, "addr": v} for k, v in sorted(ports.items()) if k < 32768]}   # not client-side ephemeral ports
    if op != "start":
        raise RemoteError("bad op")
    try:
        rport, lport = int(d.get("rport") or 0), int(d.get("lport") or 0)
    except (TypeError, ValueError):
        raise RemoteError("ports must be numbers")
    rhost = str(d.get("rhost") or "127.0.0.1").strip()
    if not 0 < rport < 65536 or not 0 <= lport < 65536:
        raise RemoteError("port must be 1-65535")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", rhost):
        raise RemoteError("remote host: an IP or hostname")
    with TUN_LOCK:
        for i, t in TUNNELS.items():
            if t["proc"].poll() is None and (t["server"], t["rhost"], t["rport"]) == (server, rhost, rport) and lport in (0, t["lport"]):
                return {"tunnel": _tun_pub(i, t), "existed": True}
    if lport:
        if lport < 1024:
            raise RemoteError("local port: use 1024 or higher")
        if not _port_free(lport):
            raise RemoteError(f"local port {lport} is already in use on this computer")
    else:                          # the same number if it is free here, else any free port
        lport = (rport >= 1024 and _port_free(rport)) or _port_free(0)
    t = _tun_start(server, lport, rhost, rport)
    with TUN_LOCK:
        i = secrets.token_hex(4)
        TUNNELS[i] = t
        return {"tunnel": _tun_pub(i, t)}


# ---- app lock: a PIN asked when Adheera starts and after some idle minutes ----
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


# ---- upload files from this computer into a folder on the server ----
UPLOADS = {}      # ticket -> {"server", "dir", "exp"}: issued by /api/upcheck after the permission + protection checks


def _upname(n):
    n = str(n or "")
    if n in ("", ".", "..") or "/" in n or "\0" in n or "\n" in n or len(n.encode()) > 255:
        raise RemoteError(f"bad file name: {n[:60]!r}")
    return n


def _relpath(r):
    parts = str(r or "").split("/")
    return "/".join(_upname(x) for x in parts)


def r_upcheck(d):
    s, p = d["server"], _clean_path(d.get("dir"))
    names = [_upname(n) for n in (d.get("names") or [])][:500]
    mk = [_relpath(x) for x in (d.get("mkdirs") or [])][:5000]
    if not names and not mk:
        raise RemoteError("no files")
    guard(d, s, f"upload {len(names)} file{'s' if len(names) > 1 else ''} to {p}" if not mk else f"upload a folder to {p}")
    if mk:                         # folder upload: make the sub-folders first (owned like the target folder when sudo is used)
        script = (f'D={_rpath(p)}; [ -d "$D" ] || $S test -d "$D" 2>/dev/null || {{ echo "@@ERR not a folder"; exit 0; }}; '
                  'if [ -w "$D" ] && [ -x "$D" ]; then F=; elif [ -n "$S" ]; then F=$S; else echo @@WNO; exit 0; fi; '
                  'O=$($F stat -c %U:%G "$D"); while IFS= read -r N; do $F mkdir -p -- "$D/$N" || echo "@@BAD $N"; '
                  '[ -n "$F" ] && $F chown "$O" -- "$D/$N"; done; echo @@OK')
        rc, out, err = srun(s, script, timeout=120, lazy=True, data=("\n".join(mk) + "\n").encode())
        t = out.decode("utf-8", "replace")
        if "@@WNO" in t:
            if _sudo_locked(s):
                raise NeedSudo(s)
            raise RemoteError(f"you have no permission to write in {p}, and no sudo on this server")
        if "@@ERR" in t:
            raise RemoteError(f"{p}: not a folder")
        bad = [l[6:] for l in t.splitlines() if l.startswith("@@BAD ")]
        if bad or "@@OK" not in t:
            raise RemoteError("could not create: " + ", ".join(bad[:5]) if bad else (err.strip()[-300:] or "could not create the folders"))
        if not names:
            return {"made": len(mk)}
    script = (f'D={_rpath(p)}; if [ -d "$D" ] || $S test -d "$D" 2>/dev/null; then :; else echo "@@ERR not a folder"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$D" 2>/dev/null || $S readlink -f "$D")"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo @@WNO; fi; '
              'while IFS= read -r N; do if [ -e "$D/$N" ] || $S test -e "$D/$N" 2>/dev/null; then '
              'if [ -d "$D/$N" ] || $S test -d "$D/$N" 2>/dev/null; then echo "@@DIR $N"; else echo "@@EX $N"; fi; fi; done')
    rc, out, err = srun(s, script, timeout=40, lazy=True, data=("\n".join(names) + "\n").encode())
    res = {"path": p, "exists": [], "dirs": [], "sudo": False}
    w = None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line in ("@@W", "@@WSUDO", "@@WNO"):
            w = line
        elif line.startswith("@@EX "):
            res["exists"].append(line[5:])
        elif line.startswith("@@DIR "):
            res["dirs"].append(line[6:])
    if w is None:
        raise RemoteError(err.strip()[-300:] or f"could not check {p}")
    if w == "@@WNO":
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"you have no permission to write in {res['path']}, and no sudo on this server")
    res["sudo"] = w == "@@WSUDO"
    now = time.time()
    for k in [k for k, v in UPLOADS.items() if v["exp"] < now]:
        del UPLOADS[k]
    res["ticket"] = secrets.token_urlsafe(18)
    UPLOADS[res["ticket"]] = {"server": s, "dir": res["path"], "exp": now + 3600}
    return res


def r_chmod(d):
    """Permissions / owner of a file or folder (optionally recursive). Uses sudo only when the plain command is refused."""
    s, p = d["server"], _clean_path(d.get("path"))
    mode, owner, group = str(d.get("mode") or ""), str(d.get("owner") or "").strip(), str(d.get("group") or "").strip()
    rec, web = bool(d.get("recursive")), bool(d.get("web"))
    if mode and not re.fullmatch(r"[0-7]{3,4}", mode):
        raise RemoteError("mode: 3 or 4 octal digits, e.g. 644 or 0755")
    for v in (owner, group):
        if v and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@ -]{0,63}\$?", v):      # also AD / domain names (user@domain, "domain users")
            raise RemoteError(f"bad user / group name: {v[:40]}")
    if not (mode or owner or group or web):
        raise RemoteError("nothing to change")
    R = "-R " if rec else ""
    desc = " ".join(x for x in [f"chmod {R}{mode}" if mode else "", f"chown {R}{owner}:{group}" if owner or group else "",
                               "folders 755 / files 644" if web else ""] if x) + f" {p}"
    danger_check(d, f"chmod {R}{mode or 755} {p}" if (mode or web) else f"chown {R}{owner} {p}")
    if rec and p.rstrip("/") in ("", "/bin", "/boot", "/etc", "/lib", "/lib64", "/proc", "/sbin", "/sys", "/usr", "/var", "/dev", "/run"):
        raise RemoteError(f"refusing a recursive change on {p}")
    guard(d, s, desc)
    P = _rpath(p)
    cmds = []
    if web:
        cmds.append(f'@ find {P} -type d -exec chmod 755 {{}} + && @ find {P} -type f -exec chmod 644 {{}} +')
    if mode:
        cmds.append(f"@ chmod {R}{mode} -- {P}")
    if owner or group:
        cmds.append(f"@ chown {R}{q(owner + (':' + group if group else ''))} -- {P}")
    plain, sudo = (" && ".join(cmds).replace("@ ", x) for x in ("", "$S "))
    script = (f'if E=$( {{ {plain}; }} 2>&1 ); then echo @@OK; elif [ -n "$S" ]; then {{ {sudo}; }} && echo @@OK; '
              'else printf "%s\\n" "$E" >&2; fi')
    rc, out, err = srun(s, script, timeout=300, lazy=True)
    if b"@@OK" not in out:
        if _sudo_locked(s) and ("not permitted" in err or "Permission denied" in err or not err.strip()):
            raise NeedSudo(s)
        raise RemoteError((err.strip()[-400:] or "change failed"))
    return {"done": desc}


def upload(handler, tk, name, overwrite, length):
    """Stream the request body into DIR/.NAME.adheera-up.PID on the server (sudo only if the folder needs it),
    check size + sha256, then move it into place keeping the owner and mode of a replaced file."""
    s, D = tk["server"], tk["dir"]
    pre, stdin = _sudo_pre(s, lazy=True)
    script = (f'D={q(D)}; N={q(name)}; L={int(length)}; O={1 if overwrite else 0}; P="$D/$N"; T="$D/.$N.adheera-up.$$"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then F=; elif [ -n "$S" ]; then F=$S; else exit 77; fi; '
              'if [ -e "$P" ] || $F test -e "$P" 2>/dev/null; then [ "$O" = 1 ] || exit 76; '
              '{ [ -d "$P" ] || $F test -d "$P"; } && exit 78; fi; '
              '$F tee "$T" > /dev/null || { $F rm -f "$T"; exit 73; }; '
              '[ "$($F stat -c %s "$T")" = "$L" ] || { $F rm -f "$T"; exit 72; }; '
              'echo "@@SHA $($F sha256sum "$T" | cut -d" " -f1)"; [ -n "$F" ] && echo @@SUDO; echo "@@TMP $T"')
    proc = subprocess.Popen(ssh_argv(s) + ["sh -c " + q(PRELUDE + pre + script)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    h, left, broken = hashlib.sha256(), length, False
    try:
        if stdin:
            proc.stdin.write(stdin)
        while left > 0:
            chunk = handler.rfile.read(min(262144, left))
            if not chunk:
                break
            left -= len(chunk)
            h.update(chunk)
            if not broken:
                try:
                    proc.stdin.write(chunk)
                except (BrokenPipeError, OSError):
                    broken = True          # remote stopped early (keep reading the body so the browser gets our answer)
    except (BrokenPipeError, OSError):
        pass
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    out, err = proc.stdout.read(), proc.stderr.read()
    proc.wait()
    out, err = out.decode("utf-8", "replace"), err.decode("utf-8", "replace").strip()
    info = dict(l[2:].split(" ", 1) for l in out.splitlines() if l.startswith("@@") and " " in l)
    tmp = info.get("TMP", "")
    if "@@SUDOFAIL" in out:
        SUDO_PW.pop(s, None)
    msg = {77: "you have no permission to write in this folder.", 76: "a file with this name already exists.",
           78: "a folder with this name already exists.", 73: "writing the file on the server failed (disk full?).",
           72: "the upload was incomplete."}
    if left > 0:
        raise RemoteError("the upload was interrupted")
    if proc.returncode != 0 or not tmp:
        raise RemoteError(msg.get(proc.returncode, "") + (" " + err[-300:] if err else "") or f"upload failed (exit {proc.returncode})")
    sudo = "@@SUDO" in out
    finish = (f'T={q(tmp)}; P={q(D + "/" + name)}; F={"$S" if sudo else ""}; '
              'if [ -e "$P" ] || $F test -e "$P" 2>/dev/null; then $F chown --reference="$P" "$T" 2>/dev/null; $F chmod --reference="$P" "$T" 2>/dev/null; '
              'elif [ -n "$F" ]; then $F chown --reference="$(dirname "$P")" "$T" 2>/dev/null; $F chmod 644 "$T"; fi; '
              '$F mv -f "$T" "$P" || { $F rm -f "$T"; exit 71; }')
    abort = f'F={"$S" if sudo else ""}; $F rm -f {q(tmp)}'
    if info.get("SHA") != h.hexdigest():
        srun(s, abort, timeout=30, lazy=True)
        raise RemoteError("the file on the server did not match what was sent, so it was not saved. Try again.")
    try:
        rc, _, err = srun(s, finish, timeout=60, lazy=True)
    except Exception:
        rc, err = -1, ""
    if rc != 0:
        try:
            srun(s, abort, timeout=30, lazy=True)
        except Exception:
            pass
        raise RemoteError("could not move the file into place. " + err.strip()[-300:])
    return {"path": D.rstrip("/") + "/" + name, "size": length, "sudo": sudo}


ROUTES.update({"/api/chmod": r_chmod, "/api/lock": r_lock, "/api/tunnel": r_tunnel, "/api/settings": r_settings, "/api/tag": r_tag, "/api/keep": r_keep, "/api/protect": r_protect, "/api/upcheck": r_upcheck})


# ---- copy a file or folder from one server to another, streamed through this computer (tar | tar) ----
XFERS = {}        # job -> {"src","path","dst","dir","name","total","done","state","error","procs","cancel","t0"}


def _xfer_src_info(s, p):
    """kind, apparent size and readability of a path on the source server."""
    script = (f'P={_rpath(p)}; if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file or folder"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$P" 2>/dev/null || $S readlink -f "$P")"; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then echo "@@KIND dir"; else echo "@@KIND file"; fi; '
              'if [ -r "$P" ] && { [ ! -d "$P" ] || [ -x "$P" ]; }; then F=; echo @@R; elif [ -n "$S" ]; then F=$S; echo @@RSUDO; else F=; echo @@RNO; fi; '
              'echo "@@SIZE $($F du -sb "$P" 2>/dev/null | cut -f1)"; '
              'command -v tar >/dev/null 2>&1 || echo @@NOTAR')
    rc, out, err = srun(s, script, timeout=60, lazy=True)
    kv = {}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{s}: {p}: {line[6:]}")
        if line.startswith("@@") and " " in line:
            k, _, v = line[2:].partition(" "); kv[k] = v
        elif line.startswith("@@"):
            kv[line[2:]] = True
    if "PATH" not in kv:
        raise RemoteError(err.strip()[-300:] or f"{s}: could not check {p}")
    if "NOTAR" in kv:
        raise RemoteError(f"{s} has no tar command")
    if "RNO" in kv:
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"{s}: you have no permission to read {kv['PATH']}, and no sudo there")
    return {"path": kv["PATH"], "kind": kv.get("KIND", "file"), "sudo": "RSUDO" in kv,
            "size": int(kv["SIZE"]) if (kv.get("SIZE") or "").isdigit() else None}


def _xfer_dst_info(s, d, name):
    script = (f'D={_rpath(d)}; if [ -d "$D" ] || $S test -d "$D" 2>/dev/null; then :; else echo "@@ERR folder does not exist"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$D" 2>/dev/null || $S readlink -f "$D")"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo @@WNO; fi; '
              f'N={q(name)}; if [ -e "$D/$N" ] || $S test -e "$D/$N" 2>/dev/null; then '
              'if [ -d "$D/$N" ] || $S test -d "$D/$N" 2>/dev/null; then echo "@@EXISTS dir"; else echo "@@EXISTS file"; fi; fi; '
              'echo "@@FREE $(df -PB1 "$D" 2>/dev/null | awk "NR==2{print \\$4}")"; '
              'command -v tar >/dev/null 2>&1 || echo @@NOTAR')
    rc, out, err = srun(s, script, timeout=40, lazy=True)
    kv = {}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{s}: {d}: {line[6:]}")
        if line.startswith("@@") and " " in line:
            k, _, v = line[2:].partition(" "); kv[k] = v
        elif line.startswith("@@"):
            kv[line[2:]] = True
    if "PATH" not in kv:
        raise RemoteError(err.strip()[-300:] or f"{s}: could not check {d}")
    if "NOTAR" in kv:
        raise RemoteError(f"{s} has no tar command")
    if "WNO" in kv:
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"{s}: you have no permission to write in {kv['PATH']}, and no sudo there")
    return {"path": kv["PATH"], "sudo": "WSUDO" in kv, "exists": kv.get("EXISTS"),
            "free": int(kv["FREE"]) if (kv.get("FREE") or "").isdigit() else None}


def _xfer_args(d):
    src, dst = d.get("server"), d.get("dst")
    known = servers()
    if src not in known or dst not in known:
        raise RemoteError("unknown server")
    c = d.get("c") or None
    p = _cpath(d.get("path")) if c else _clean_path(d.get("path"))
    return src, p, dst, _clean_path(d.get("dir") or "~"), c


def r_xcheck(d):
    src, p, dst, ddir, c = _xfer_args(d)
    if c:                                   # out of a container: docker cp streams it as tar (works when stopped too)
        get_c({"server": src, "name": c})
        if need_docker_root(src) and _sudo_locked(src):
            raise NeedSudo(src)
        si = {"path": p.rstrip("/") or "/", "kind": "dir" if d.get("kind") == "dir" else "file",
              "sudo": need_docker_root(src), "size": d.get("size") if isinstance(d.get("size"), int) else None}
    else:
        si = _xfer_src_info(src, p)
    name = si["path"].rstrip("/").rsplit("/", 1)[-1]
    if not name:
        raise RemoteError("can't copy the whole / folder")
    di = _xfer_dst_info(dst, ddir, name)
    if not c and src == dst and (di["path"].rstrip("/") + "/").startswith(si["path"].rstrip("/") + "/"):
        raise RemoteError("the target folder is inside what you are copying")
    if not c and src == dst and di["path"].rstrip("/") == si["path"].rsplit("/", 1)[0]:
        raise RemoteError("that is the folder it is already in")
    return {"src": si, "dst": di, "name": name, "c": c}


def _xfer_run(job):
    j = XFERS[job]
    src, dst, sp, dd, name = j["src"], j["dst"], j["path"], j["dir"], j["name"]
    parent = sp.rsplit("/", 1)[0] or "/"
    spre, sin = _sudo_pre(src, lazy=True)
    dpre, din = _sudo_pre(dst, lazy=True)
    sscript = (f'cd {q(parent)} || exit 70; N={q(name)}; '
               'if [ -r "$N" ] && { [ ! -d "$N" ] || [ -x "$N" ]; }; then F=; else F=$S; fi; '
               'exec $F tar -cf - -- "$N"')
    if j.get("c"):
        sscript = ('if docker info </dev/null >/dev/null 2>&1; then DK=docker; else DK="$S docker"; fi; '
                   f'exec $DK cp {q(j["c"] + ":" + sp)} -')
    # root extracts with --no-same-owner, then hands the copy to the owner of the target folder
    dscript = (f'cd {q(dd)} || exit 70; N={q(name)}; '
               'if [ -w . ] && [ -x . ]; then F=; elif [ -n "$S" ]; then F=$S; else exit 77; fi; '
               '$F tar -xf - --no-same-owner || exit $?; '
               'if [ -n "$F" ]; then $F chown -R "$(stat -c %u:%g .)" -- "$N" 2>/dev/null; fi; echo @@DONE')
    ps = pd = None
    try:
        ps = subprocess.Popen(ssh_argv(src) + ["sh -c " + q(PRELUDE + spre + sscript)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        pd = subprocess.Popen(ssh_argv(dst) + ["sh -c " + q(PRELUDE + dpre + dscript)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        j["procs"] = [ps, pd]
        bufs = {}
        def drain(k, f):
            bufs[k] = f.read()
        th = [threading.Thread(target=drain, args=(k, f), daemon=True)
              for k, f in (("se", ps.stderr), ("do", pd.stdout), ("de", pd.stderr))]
        for t in th:
            t.start()
        if sin:
            ps.stdin.write(sin)
        ps.stdin.close()
        if din:
            pd.stdin.write(din)
        broken = False
        while True:
            chunk = ps.stdout.read1(262144) if hasattr(ps.stdout, "read1") else ps.stdout.read(262144)
            if not chunk or j["cancel"]:
                break
            try:
                pd.stdin.write(chunk)
            except (BrokenPipeError, OSError):
                broken = True
                break
            j["done"] += len(chunk)
        try:
            pd.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        if j["cancel"] or broken:
            ps.kill()
        ps.wait(); pd.wait()
        for t in th:
            t.join(10)
        serr, dout, derr = (bufs.get(k, b"").decode("utf-8", "replace") for k in ("se", "do", "de"))
        for srv, o in ((src, serr), (dst, dout)):
            if "@@SUDOFAIL" in o:
                SUDO_PW.pop(srv, None)
        if j["cancel"]:
            j["state"], j["error"] = "cancelled", "cancelled - part of it may already be on " + dst
        elif ps.returncode != 0 or pd.returncode != 0 or "@@DONE" not in dout:
            why = ((serr.strip() if ps.returncode not in (0, None) else "") or derr.strip() or serr.strip()).splitlines()[-3:]
            if pd.returncode == 77:
                why = [f"no permission to write in {dd}"]
            j["state"] = "error"
            j["error"] = ("; ".join(why) or f"copy failed (exit {ps.returncode}/{pd.returncode})")[-400:]
            if ps.returncode not in (0, None) and pd.returncode == 0 and "@@DONE" in dout:
                j["error"] = "some files could not be read on " + src + ": " + j["error"]
        else:
            j["state"] = "done"
    except Exception as e:
        j["state"], j["error"] = "error", str(e)[-400:]
        for pr in (ps, pd):
            if pr and pr.poll() is None:
                pr.kill()
    j["procs"] = []
    j["t1"] = time.time()


def r_xfer(d):
    src, p, dst, ddir, c = _xfer_args(d)
    chk = r_xcheck(d)
    guard(d, dst, f"copy {chk['name']} into {chk['dst']['path']}")
    if chk["dst"]["exists"] and not d.get("overwrite"):
        raise RemoteError(f"{chk['name']} already exists in {chk['dst']['path']} on {dst}")
    if chk["dst"]["exists"] and chk["dst"]["exists"] != chk["src"]["kind"]:
        raise RemoteError(f"a {chk['dst']['exists']} named {chk['name']} is already there - it can't be replaced by a {chk['src']['kind']}")
    now = time.time()
    for k in [k for k, v in XFERS.items() if v.get("t1") and v["t1"] < now - 3600]:
        del XFERS[k]
    job = secrets.token_urlsafe(12)
    XFERS[job] = {"src": src, "c": c, "path": chk["src"]["path"], "dst": dst, "dir": chk["dst"]["path"], "name": chk["name"],
                  "total": chk["src"]["size"], "done": 0, "state": "running", "error": "", "procs": [], "cancel": False, "t0": now}
    threading.Thread(target=_xfer_run, args=(job,), daemon=True).start()
    return {"job": job, "name": chk["name"], "to": chk["dst"]["path"]}


def r_xfer_status(d):
    j = XFERS.get(str(d.get("job") or "")[:64])
    if not j:
        raise RemoteError("unknown copy job")
    if d.get("cancel") and j["state"] == "running":
        j["cancel"] = True
        for pr in j["procs"]:
            try:
                pr.kill()
            except Exception:
                pass
    return {k: j.get(k) for k in ("src", "c", "dst", "path", "dir", "name", "total", "done", "state", "error", "t0", "t1")}


ROUTES.update({"/api/xcheck": r_xcheck, "/api/xfer": r_xfer, "/api/xfer_status": r_xfer_status})


# ---- files inside a container (docker exec for listing, docker cp for download) ----
CLS_SH = r"""P="$1"
if [ -d "$P" ]; then cd "$P" || exit 3; echo "@@PATH $(pwd)"; echo "@@KIND dir"
  if command -v stat >/dev/null 2>&1; then stat -c '%F/%s/%Y/%n' -- .* * 2>/dev/null | head -3000
  else ls -1Ap | head -3000 | sed 's|^|?/0/0/|'; fi
elif [ -e "$P" ]; then echo "@@PATH $P"; echo "@@KIND file"; stat -c '%F/%s/%Y/%n' -- "$P" 2>/dev/null || echo "regular file/0/0/$P"
else echo "@@ERR no such file or folder"; fi"""


def _cpath(p):
    p = _clean_path(p or "/")
    if p.startswith("~"):
        p = "/" + p[1:].lstrip("/")
    if not p.startswith("/"):
        p = "/" + p
    return p


def r_cls(d):
    c = get_c(d)
    p = _cpath(d.get("path"))
    res = {"path": p, "kind": "dir", "items": [], "stopped": not c["running"]}
    if not c["running"]:
        return res
    rc, out, err = dk(c["server"], f"$DK exec {q(c['name'])} sh -c {q(CLS_SH)} sh {q(p)} 2>&1", timeout=40)
    o = text(out)
    if rc != 0 and "@@KIND" not in o:
        raise RemoteError((o.strip() or err.strip() or f"exit {rc}")[-400:] +
                          ("" if "executable file not found" not in o else "  (this image has no shell - type a file path and use Download)"))
    return parse_cls(o, res)


def parse_cls(o, res):
    """Parse the output of CLS_SH into res {path, kind, items}."""
    p = res["path"]
    for line in o.splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line.startswith("@@KIND "):
            res["kind"] = line[7:]
        else:
            f = line.split("/", 3)
            if len(f) == 4:
                name = f[3].rstrip("/").split("/")[-1] if res["kind"] == "file" else f[3]
                typ = "dir" if f[0] == "directory" or name.endswith("/") else "link" if f[0] == "symbolic link" else "file"
                name = name.rstrip("/")
                if name in (".", "..", "", "*", ".*"):
                    continue
                try:
                    res["items"].append({"type": typ, "size": int(f[1]), "mtime": int(f[2]), "owner": "", "name": name})
                except ValueError:
                    pass
    res["items"].sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return res


def download_c(handler, server, cname, path, kind, inline=False):
    """Stream a file (or a folder as .tar) out of a container with docker cp - works for stopped containers too."""
    if (server, cname) not in CONTAINERS:
        return handler._send(404, "container not found - rescan", "text/plain")
    path = _cpath(path)
    root = need_docker_root(server)
    mode, stdin, pre = INFO.get(server, {}).get("sudo"), None, ""
    if root:
        if mode == "nopass":
            pre = 'S="sudo -n"; '
        elif mode == "pass" and server in SUDO_PW:
            pre = 'IFS= read -r PW; printf "%s\\n" "$PW" | sudo -S -p "" -v 2>/dev/null; unset PW; S="sudo -n"; '
            stdin = (SUDO_PW[server] + "\n").encode()
        else:
            return handler._send(403, "unlock sudo for this server first", "text/plain")
    cp = f'$S docker cp {q(cname + ":" + path)} -'
    body = pre + (f"exec {cp}" if kind == "dir" else f"{cp} | tar -xOf -")
    proc = subprocess.Popen(ssh_argv(server) + ["sh -c " + q(body)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if stdin:
        proc.stdin.write(stdin)
    proc.stdin.close()
    first = proc.stdout.read(65536)
    if not first:
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        proc.wait()
        if proc.returncode != 0:
            err = "\n".join(l for l in err.splitlines() if not l.startswith("tar:"))
            return handler._send(404, f"could not read {path}: {err or 'not found'}", "text/plain; charset=utf-8")
    name = (os.path.basename(path.rstrip("/")) or "root") + (".tar" if kind == "dir" else "")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8" if inline else "application/octet-stream")
    handler.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + urllib.parse.quote(name))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        while first:
            handler.wfile.write(first)
            first = proc.stdout.read(65536)
    except (BrokenPipeError, ConnectionError):
        proc.kill()
    proc.wait()


# ---- systemd services ----
UNIT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:\\-]{0,200}\.service")


def r_svc(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, "systemctl list-units --type=service --all --no-legend --no-pager --plain 2>&1; echo @@FILES; "
                           "systemctl list-unit-files --type=service --no-legend --no-pager 2>/dev/null", timeout=40, lazy=True)
    o = text(out)
    if "@@FILES" not in o or (rc != 0 and not o.split("@@FILES")[0].strip()):
        raise RemoteError("systemctl not available on this server: " + (o + err).strip()[:300])
    units, files = o.split("@@FILES", 1)
    en = {}
    for l in files.splitlines():
        f = l.split()
        if len(f) >= 2:
            en[f[0]] = f[1]
    items, seen = [], set()
    for l in units.splitlines():
        f = l.split(None, 4)
        if len(f) >= 4 and f[0].endswith(".service"):
            if f[1] == "not-found" and f[2] != "failed":
                continue
            seen.add(f[0])
            items.append({"unit": f[0], "load": f[1], "active": f[2], "sub": f[3], "desc": f[4] if len(f) > 4 else "",
                          "enabled": en.get(f[0], "")})
    for u, e in en.items():   # enabled units that are not loaded (never started)
        if u not in seen and "@" not in u and e == "enabled":
            items.append({"unit": u, "load": "loaded", "active": "inactive", "sub": "dead", "desc": "", "enabled": e})
    return {"items": items, "sudo": INFO.get(s, {}).get("sudo")}


def r_svc_action(d):
    s, u, a = d.get("server"), d.get("unit") or "", d.get("action")
    if s not in servers():
        raise RemoteError("unknown server")
    if not UNIT_RE.fullmatch(u):
        raise RemoteError("bad service name")
    if a in ("start", "stop", "restart", "reload"):
        guard(d, s, f"{a} service {u}")
        cmd = f"$S systemctl {a} {q(u)} 2>&1; r=$?; echo \"now: $(systemctl is-active {q(u)})\"; exit $r"
        lazy = False
    elif a == "status":
        cmd = f"SYSTEMD_COLORS=0 systemctl status {q(u)} --no-pager -l -n 0 2>&1; true"
        lazy = True
    elif a == "logs":
        n = max(20, min(int(d.get("tail", 300)), 10000))
        cmd = f"$S journalctl -u {q(u)} -n {n} --no-pager 2>&1"
        lazy = False     # full journal needs sudo; asks for the password if not unlocked yet
    else:
        raise RemoteError("bad action")
    return out_of(*srun(s, cmd, timeout=120, lazy=lazy))


ROUTES.update({"/api/cls": r_cls, "/api/svc": r_svc, "/api/svc_action": r_svc_action})


# ---- MySQL / MariaDB: list databases, export to a .sql.gz on the server, import a .sql / .sql.gz ----
# Database passwords stay in memory only and reach mysql through stdin + MYSQL_PWD, never on a command line.
DB_CREDS = {}     # (server, inst) -> {"user", "pw", "host", "port", "sudo"}
DB_JOBS = {}      # export job id -> (server, partial file path) for progress
DB_DIR = "adheera-db-backups"            # in the ssh user's home on the server
# backups made before the rename (~/dctl-db-backups) move to the new folder the first time a server is opened
DB_MIG = (f'[ -d "$HOME/dctl-db-backups" ] && [ ! -e "$HOME/{DB_DIR}" ] && mv "$HOME/dctl-db-backups" "$HOME/{DB_DIR}" 2>/dev/null; ')
DB_IMG_RE = re.compile(r"(mysql|mariadb|percona)(-server)?(:|@|$)")
DB_CNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
DB_NAME_RE = re.compile(r"[^`\x00-\x1f/\\-][^`\x00-\x1f/\\]{0,63}")
DB_SYSTEM = {"mysql", "information_schema", "performance_schema", "sys"}
# inside the container, with no login saved: use the root password the image was started with
DB_AUTO = ('if [ -z "$U" ]; then U=root; P="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}"; '
           'for f in "$MYSQL_ROOT_PASSWORD_FILE" "$MARIADB_ROOT_PASSWORD_FILE"; do '
           'if [ -z "$P" ] && [ -n "$f" ] && [ -r "$f" ]; then P=$(cat "$f"); fi; done; '
           'if [ -z "$P" ] && [ -z "$MYSQL_ALLOW_EMPTY_PASSWORD$MARIADB_ALLOW_EMPTY_ROOT_PASSWORD" ] && [ -n "$MYSQL_USER$MARIADB_USER" ]; then '
           'U="${MYSQL_USER:-$MARIADB_USER}"; P="${MYSQL_PASSWORD:-$MARIADB_PASSWORD}"; fi; fi; ')
DB_CLIENT = ('if [ -n "$P" ]; then MYSQL_PWD="$P"; export MYSQL_PWD; fi; unset P; '
             'M=$(command -v mysql || command -v mariadb); MD=$(command -v mysqldump || command -v mariadb-dump); '
             'if [ -z "$M" ]; then echo "no mysql client (mysql or mariadb) found" >&2; exit 69; fi; '
             'set -- ${U:+"-u$U"} ${H:+"-h$H"} ${PT:+"-P$PT"}; ')
DB_LIST_OP = ('$X "$M" "$@" -N -B -e "SELECT \'@@V\', VERSION(), CURRENT_USER(); '
              'SELECT s.schema_name, COALESCE(SUM(t.data_length + t.index_length), 0), COUNT(t.table_name) '
              'FROM information_schema.schemata s LEFT JOIN information_schema.tables t ON t.table_schema = s.schema_name '
              'GROUP BY s.schema_name ORDER BY s.schema_name"')


def _db_inst(d):
    s, inst = d.get("server"), str(d.get("inst") or "")
    if s not in servers():
        raise RemoteError("unknown server")
    if inst != "host" and not (inst.startswith("c:") and DB_CNAME_RE.fullmatch(inst[2:])):
        raise RemoteError("unknown database")
    return s, inst


def _db_name(n, what="database"):
    n = str(n or "")
    if not DB_NAME_RE.fullmatch(n) or n != n.strip():
        raise RemoteError(f"bad {what} name: {n[:70]!r}")
    return n


def _db_run(s, inst, op, feed="", outer="", timeout=120, extra=b""):
    """Run `op` where mysql lives (in the container, or on the server) with the login set up.
    The password goes as the first stdin line, then whatever `feed` prints (the .sql to import)."""
    c = DB_CREDS.get((s, inst))
    inner = (f"IFS= read -r P; U={q((c or {}).get('user', ''))}; H={q((c or {}).get('host', ''))}; "
             f"PT={q((c or {}).get('port', ''))}; " + ("" if c or inst == "host" else DB_AUTO) + DB_CLIENT + op)
    src = '{ printf "%s\\n" "$DBPW"; ' + (feed + "; " if feed else "") + "}"
    if inst == "host":
        run = ('X="$S" ' if c and c.get("sudo") else "X= ") + "sh -c " + q(inner)
        lazy = not (c and c.get("sudo"))
    else:
        run = f"$DK exec -i {q(inst[2:])} env X= sh -c {q(inner)}"
        lazy = not need_docker_root(s)
    script = f'IFS= read -r DBPW; {DB_MIG}B="$HOME"/{DB_DIR}; ' + (outer or "@@PIPE").replace("@@PIPE", f"{src} | {run}")
    return srun(s, script, timeout=timeout, lazy=lazy, data=(((c or {}).get("pw") or "") + "\n").encode() + extra)


def _db_err(err, out=b""):
    t = (err.decode("utf-8", "replace") if isinstance(err, bytes) else err).strip()
    lines = [l for l in t.splitlines() if l.strip() and "Using a password on the command line" not in l
             and "Deprecated program name" not in l and not l.startswith("@@")]
    return "\n".join(lines[-12:])


def _db_list(s, inst):
    rc, out, err = _db_run(s, inst, DB_LIST_OP, timeout=60)
    res = {"inst": inst, "ok": False, "dbs": [], "version": "", "user": ""}
    if rc != 0:
        e = _db_err(err)
        res["error"] = e or f"mysql exited with {rc}"
        res["need_login"] = rc != 69 and ("ERROR 1045" in e or "ERROR 1698" in e or "Access denied" in e
                                         or "ERROR 2002" in e or "ERROR 2003" in e or "ERROR 1044" in e)
        return res
    for line in out.decode("utf-8", "replace").splitlines():
        f = line.split("\t")
        if f[0] == "@@V" and len(f) >= 3:
            res["version"], res["user"] = f[1], f[2]
        elif len(f) == 3:
            try:
                res["dbs"].append({"name": f[0], "size": int(f[1]), "tables": int(f[2]), "system": f[0].lower() in DB_SYSTEM})
            except ValueError:
                pass
    res["ok"] = True
    return res


def r_db_list(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, DB_MIG + 'C=$(command -v mysql || command -v mariadb); echo "@@CLI $C"; '
                           'if [ -S /var/run/mysqld/mysqld.sock ] || [ -S /run/mysqld/mysqld.sock ] || [ -S /var/lib/mysql/mysql.sock ] '
                           '|| systemctl is-active --quiet mysql mysqld mariadb 2>/dev/null; then echo @@SRV; fi; '
                           f'echo "@@DIR $HOME/{DB_DIR}"; '
                           'command -v docker >/dev/null 2>&1 && $DK ps --format "{{.Names}}\t{{.Image}}" 2>/dev/null',
                        timeout=40, lazy=not need_docker_root(s) if INFO.get(s, {}).get("hasdocker", True) else True)
    txt = out.decode("utf-8", "replace")
    cli, srv, bdir, found = "", False, "", []
    for line in txt.splitlines():
        if line.startswith("@@CLI"):
            cli = line[6:].strip()
        elif line == "@@SRV":
            srv = True
        elif line.startswith("@@DIR "):
            bdir = line[6:]
        elif "\t" in line:
            name, img = line.split("\t", 1)
            if DB_IMG_RE.match(img.rsplit("/", 1)[-1]) and DB_CNAME_RE.fullmatch(name):
                found.append({"inst": "c:" + name, "label": name, "image": img, "kind": "container"})
    if cli and (srv or (s, "host") in DB_CREDS):
        found.append({"inst": "host", "label": "MySQL on this server", "image": cli, "kind": "host"})
    with ThreadPoolExecutor(4) as ex:
        lists = list(ex.map(lambda i: _db_list(s, i["inst"]), found))
    for i, l in zip(found, lists):
        i.update(l)
        c = DB_CREDS.get((s, i["inst"]))
        i["login"] = ({"user": c.get("user", ""), "host": c.get("host", ""), "port": c.get("port", ""), "sudo": bool(c.get("sudo"))}
                      if c else None)
    return {"instances": found, "hostcli": bool(cli), "dir": bdir}


def r_db_login(d):
    s, inst = _db_inst(d)
    if d.get("forget"):
        DB_CREDS.pop((s, inst), None)
        return {}
    c = {k: str(d.get(k) or "").strip() for k in ("user", "host", "port")}
    c["pw"], c["sudo"] = str(d.get("pw") or ""), bool(d.get("sudo")) and inst == "host"
    if any("\n" in v or "\0" in v for v in c.values() if isinstance(v, str)):
        raise RemoteError("line breaks are not allowed in the login")
    if c["port"] and not c["port"].isdigit():
        raise RemoteError("the port must be a number")
    if c["host"] and not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", c["host"]):
        raise RemoteError("bad database host")
    old = DB_CREDS.get((s, inst))
    DB_CREDS[(s, inst)] = c
    r = _db_list(s, inst)
    if not r["ok"]:
        if old:
            DB_CREDS[(s, inst)] = old
        else:
            DB_CREDS.pop((s, inst), None)
        raise RemoteError(r.get("error") or "login failed")
    return {}


def db_shell_cmd(s, inst, dbn=""):
    """Interactive mysql client for the web terminal, with the same login as the Databases dialog.
    A saved password is typed into mysql's own "Enter password:" prompt (never on a command line or in the env of ssh)."""
    s, inst = _db_inst({"server": s, "inst": inst})
    c = DB_CREDS.get((s, inst))
    db = (" " + q(_db_name(dbn))) if dbn else ""
    pw = (c or {}).get("pw") or ""
    inner = (f"X=; P=; U={q((c or {}).get('user', ''))}; H={q((c or {}).get('host', ''))}; PT={q((c or {}).get('port', ''))}; "
             + ("" if c or inst == "host" else DB_AUTO) + DB_CLIENT
             + 'exec $X "$M" "$@"' + (" -p" if pw else "") + db)
    if inst == "host":
        cmd = "sh -c " + q(inner.replace("X=; ", "X=sudo; ", 1) if c and c.get("sudo") else inner)
    else:   # sudo asks its own password in the terminal when docker needs root
        dk = "docker" if INFO.get(s, {}).get("docker", True) else "sudo docker"
        cmd = f"{dk} exec -it {q(inst[2:])} sh -c {q(inner)}"
    return cmd, ((b"Enter password:", pw.encode()) if pw else None)


def _db_fname(label, db):
    safe = lambda x: re.sub(r"[^A-Za-z0-9_.-]+", "_", x).strip("._") or "db"
    return f"{safe(db) if db else 'all-databases'}-{safe(label)}-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"


def _db_dump(s, inst, db, label, job=None):
    name = _db_fname(label, db)
    # "all" = every database except the system ones (mysql holds users/passwords: restoring it elsewhere would replace them)
    what = q(db) if db else ('--events --databases $($X "$M" "$@" -N -B -e "SELECT schema_name FROM information_schema.schemata '
                             'WHERE schema_name NOT IN (\'mysql\',\'information_schema\',\'performance_schema\',\'sys\')")')
    # --no-tablespaces: MySQL 8 needs the PROCESS privilege otherwise; GTID lines would break importing elsewhere
    op = ('G=; "$MD" --help 2>/dev/null | grep -q -- --set-gtid-purged && G=--set-gtid-purged=OFF; '
          '$X "$MD" "$@" $G --single-transaction --quick --routines --triggers --hex-blob --no-tablespaces '
          f'--default-character-set=utf8mb4 {what}; echo "@@RC $?" >&2')
    outer = (f'mkdir -p "$B" && chmod 700 "$B" || exit 75; F="$B"/{q(name)}; T="$B"/.{q(name)}.part; '
             f'echo "@@PATH $F"; (@@PIPE) 2>"$T.err" | gzip -c > "$T"; '
             'if grep -q "^@@RC 0$" "$T.err" && [ -s "$T" ]; then mv -f "$T" "$F"; chmod 600 "$F"; echo "@@SIZE $(stat -c %s "$F")"; '
             'grep -v "^@@RC" "$T.err" >&2; rm -f "$T.err"; else grep -v "^@@RC" "$T.err" >&2; rm -f "$T" "$T.err"; exit 1; fi')
    if job:
        DB_JOBS[str(job)[:64]] = (s, name)
    try:
        rc, out, err = _db_run(s, inst, op, outer=outer, timeout=6 * 3600)
    finally:
        if job:
            DB_JOBS.pop(str(job)[:64], None)
    info = dict(l[2:].split(" ", 1) for l in out.decode("utf-8", "replace").splitlines() if l.startswith("@@") and " " in l)
    if rc == 75:
        raise RemoteError(f"could not create ~/{DB_DIR} on the server")
    if rc != 0 or "SIZE" not in info:
        raise RemoteError("export failed: " + (_db_err(err) or f"exit {rc}"))
    return {"path": info.get("PATH", ""), "name": name, "size": int(info["SIZE"]), "warn": _db_err(err)}


def r_db_export(d):
    s, inst = _db_inst(d)
    db = _db_name(d["db"]) if d.get("db") else ""
    return _db_dump(s, inst, db, inst[2:] if inst != "host" else s, d.get("job"))


def r_db_progress(d):
    j = DB_JOBS.get(str(d.get("job") or "")[:64])
    if not j:
        return {"size": None}
    rc, out, err = srun(j[0], f'stat -c %s "$HOME"/{DB_DIR}/.{q(j[1])}.part 2>/dev/null', timeout=20, lazy=True)
    t = out.decode().strip()
    return {"size": int(t) if t.isdigit() else 0}


def r_db_files(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, f'B="$HOME"/{DB_DIR}; if [ "{1 if d.get("mk") else 0}" = 1 ]; then mkdir -p "$B" && chmod 700 "$B"; fi; '
                           'echo "@@DIR $B"; [ -d "$B" ] && cd "$B" && for f in *.sql *.sql.gz; do [ -f "$f" ] && '
                           'printf "%s\\t%s\\t%s\\n" "$(stat -c %s "$f")" "$(stat -c %Y "$f")" "$f"; done; true', timeout=30, lazy=True)
    res = {"dir": "", "files": []}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@DIR "):
            res["dir"] = line[6:]
        else:
            f = line.split("\t", 2)
            if len(f) == 3 and f[0].isdigit():
                res["files"].append({"size": int(f[0]), "mtime": int(f[1]), "name": f[2]})
    res["files"].sort(key=lambda x: -x["mtime"])
    return res


def r_db_rmfile(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    n = _upname(d.get("name"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("only .sql / .sql.gz files can be deleted here")
    guard(d, s, f"delete the backup file {n}")
    rc, out, err = srun(s, f'rm -f -- "$HOME"/{DB_DIR}/{q(n)}', timeout=30, lazy=True)
    if rc != 0:
        raise RemoteError(err.decode("utf-8", "replace").strip()[-300:] or "delete failed")
    return {}


def r_db_import(d):
    s, inst = _db_inst(d)
    db, n = _db_name(d.get("db")), _upname(d.get("file"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("choose a .sql or .sql.gz file")
    F = f'"$HOME"/{DB_DIR}/{q(n)}'
    unz = "gzip -dc" if n.endswith(".gz") else "cat"
    if d.get("check"):
        rc, out, err = srun(s, f'F={F}; [ -f "$F" ] || {{ echo "@@ERR not found"; exit 0; }}; echo "@@SIZE $(stat -c %s "$F")"; '
                               f'{unz} < "$F" 2>/dev/null | head -c 4000000 | grep -m3 -aiE "^(USE |CREATE DATABASE)" | cut -c1-200', timeout=60, lazy=True)
        t = out.decode("utf-8", "replace").splitlines()
        if any(l.startswith("@@ERR") for l in t):
            raise RemoteError(f"{n} is not in ~/{DB_DIR} on the server")
        size = next((int(l[7:]) for l in t if l.startswith("@@SIZE ")), 0)
        return {"size": size, "switches": [l for l in t if not l.startswith("@@")]}
    guard(d, s, f"import {n} into the database {db}")
    backup = None
    if d.get("backup") and not d.get("create"):
        backup = _db_dump(s, inst, db, (inst[2:] if inst != "host" else s) + "-before-import")
    pre = (f'$X "$M" "$@" -e {q("CREATE DATABASE IF NOT EXISTS `" + db + "`")} || exit $?; ' if d.get("create") else "")
    op = pre + f'exec $X "$M" "$@" --default-character-set=utf8mb4 --database={q(db)}'
    t0 = time.time()
    rc, out, err = _db_run(s, inst, op, feed=f'{unz} < {F}', timeout=6 * 3600)
    if rc != 0:
        raise RemoteError("the import stopped at this error (statements before it were applied, nothing after it):\n" + (_db_err(err) or f"exit {rc}")
                          + (f"\n\nA backup from before the import is on the server: {backup['path']}" if backup else ""))
    return {"secs": round(time.time() - t0, 1), "backup": backup, "warn": _db_err(err)}



# ---- SQL query runner: read-only by default (only SELECT/SHOW/... and inside a READ ONLY transaction) ----
SQL_RO = {"select", "show", "desc", "describe", "explain", "with", "help"}
SQL_WRITE_COUNT = {"insert", "update", "delete", "replace"}
XML_BAD = re.compile("[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def sql_split(sql):
    """Split on ; outside quotes and comments. Returns the statements without comments-only parts."""
    out, cur, i, n = [], [], 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`":
            j = i + 1
            while j < n and sql[j] != c:
                j += 2 if sql[j] == "\\" and c != "`" else 1
            cur.append(sql[i:j + 1]); i = j + 1; continue
        if c == "#" or (c == "-" and sql[i:i + 2] == "--" and (i + 2 >= n or sql[i + 2] in " \t\r\n")):
            j = sql.find("\n", i); j = n if j < 0 else j
            cur.append(" "); i = j; continue
        if c == "/" and sql[i:i + 2] == "/*":
            j = sql.find("*/", i + 2); j = n if j < 0 else j + 2
            cur.append(" "); i = j; continue
        if c == ";":
            out.append("".join(cur)); cur = []; i += 1; continue
        cur.append(c); i += 1
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def _sql_kw(st):
    m = re.match(r"[\s(]*([A-Za-z]+)", st)
    return m.group(1).lower() if m else ""


def _sql_parse(xml_text, maxrows):
    import xml.etree.ElementTree as ET
    body = re.sub(r"<\?xml[^>]*\?>", "", XML_BAD.sub("�", xml_text))
    p = ET.XMLPullParser(events=("start", "end"))
    res, cur, row, truncated = [], None, None, False
    try:
        p.feed("<all>" + body + "</all>")
        p.close()
    except ET.ParseError:
        truncated = True

    def events():                  # stops quietly where the XML breaks (output cut off)
        nonlocal truncated
        try:
            yield from p.read_events()
        except ET.ParseError:
            truncated = True
    for ev, el in events():
        tag = el.tag.split("}")[-1]
        if ev == "start" and tag == "resultset":
            cur = {"statement": (el.get("statement") or "")[:500], "cols": [], "rows": [], "more": 0}
            res.append(cur)
        elif ev == "start" and tag == "row" and cur is not None:
            row = []
        elif ev == "end" and tag == "field" and row is not None:
            name = el.get("name") or ""
            if len(cur["rows"]) == 0 and name not in cur["cols"]:
                cur["cols"].append(name)
            nil = any(k.endswith("nil") and v == "true" for k, v in el.attrib.items())
            row.append(None if nil else (el.text or ""))
            el.clear()
        elif ev == "end" and tag == "row" and cur is not None and row is not None:
            if len(cur["rows"]) < maxrows:
                cur["rows"].append([v if v is None or len(v) <= 4000 else v[:4000] + "…" for v in row])
            else:
                cur["more"] += 1
            row = None
    return res, truncated


def r_db_query(d):
    s, inst = _db_inst(d)
    db = _db_name(d["db"]) if d.get("db") else ""
    sql = str(d.get("sql") or "")
    if len(sql) > 500_000:
        raise RemoteError("the SQL is too long (max 500 KB here; import a .sql file instead)")
    stmts = sql_split(sql)
    if not stmts:
        raise RemoteError("nothing to run")
    if len(stmts) > 200:
        raise RemoteError("too many statements (max 200 here; import a .sql file instead)")
    write = bool(d.get("write"))
    maxrows = max(1, min(int(d.get("limit") or 1000), 10000))
    if not write:
        for st in stmts:
            k = _sql_kw(st)
            if (k not in SQL_RO or re.search(r"\binto\s+(outfile|dumpfile)\b", st, re.I)
                    or (k == "with" and re.search(r"\b(update|delete|insert|replace)\b", st, re.I))):
                raise RemoteError(f"Read-only mode runs only SELECT, SHOW, DESCRIBE and EXPLAIN. "
                                  f"Turn on “Allow changes” to run: {st[:120]}")
        body = "SET SESSION TRANSACTION READ ONLY;\nSTART TRANSACTION READ ONLY;\n" + ";\n".join(stmts) + ";\nROLLBACK;\n"
    else:
        for st in stmts:
            danger_check(d, st, sql=True)
        guard(d, s, "run SQL that can change data" + (f" in {db}" if db else ""))
        body = "".join(st + ";\n" + (f"SELECT ROW_COUNT() AS `rows affected`;\n" if _sql_kw(st) in SQL_WRITE_COUNT else "")
                       for st in stmts)
    cap = 40_000_000
    op = (f'{{ $X "$M" "$@" --xml --quick --default-character-set=utf8mb4 {("--database=" + q(db)) if db else ""}; '
          f'echo "@@RC $?" >&2; }} | head -c {cap}')
    tmo = max(5, min(int(d.get("timeout") or 120), 3600))
    t0 = time.time()
    rc, out, err = _db_run(s, inst, op, feed="cat", timeout=tmo, extra=body.encode())
    ms = int((time.time() - t0) * 1000)
    errt = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
    m = re.search(r"^@@RC (\d+)$", errt, re.M)
    mrc = int(m.group(1)) if m else rc
    results, broken = _sql_parse(out.decode("utf-8", "replace"), maxrows)
    error = re.sub(r" at line \d+", "", _db_err(errt)) if mrc != 0 else ""   # line numbers count our own wrapper lines
    if mrc == 141 or len(out) >= cap:
        error = (error + "\n" if error else "") + "output too big - stopped after 40 MB; add a LIMIT"
    return {"results": results, "error": error, "ms": ms, "write": write, "statements": len(stmts),
            "truncated": broken and not error}


def r_db_restore(d):
    """A whole dump with its own CREATE DATABASE / USE lines (e.g. an "all databases" export): run it as it is."""
    s, inst = _db_inst(d)
    n = _upname(d.get("file"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("choose a .sql or .sql.gz file")
    guard(d, s, f"restore {n} (every database in the file)")
    if not d.get("danger_ok"):
        raise Danger([f"restores every database that is in {n}: tables in it replace the ones with the same name"])
    backup = _db_dump(s, inst, "", (inst[2:] if inst != "host" else s) + "-before-restore") if d.get("backup") else None
    unz = "gzip -dc" if n.endswith(".gz") else "cat"
    t0 = time.time()
    rc, out, err = _db_run(s, inst, 'exec $X "$M" "$@" --default-character-set=utf8mb4',
                           feed=f'{unz} < "$HOME"/{DB_DIR}/{q(n)}', timeout=6 * 3600)
    if rc != 0:
        raise RemoteError("the restore stopped at this error (statements before it were applied, nothing after it):\n" + (_db_err(err) or f"exit {rc}")
                          + (f"\n\nA backup from before the restore is on the server: {backup['path']}" if backup else ""))
    return {"secs": round(time.time() - t0, 1), "backup": backup, "warn": _db_err(err)}


ROUTES.update({"/api/db_query": r_db_query, "/api/db_restore": r_db_restore, "/api/db_list": r_db_list, "/api/db_login": r_db_login, "/api/db_export": r_db_export, "/api/db_progress": r_db_progress,
               "/api/db_files": r_db_files, "/api/db_rmfile": r_db_rmfile, "/api/db_import": r_db_import})


def download(handler, server, path, inline=False):
    """Stream a remote file to the browser (sudo used automatically if the file isn't readable)."""
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    mode, stdin = INFO.get(server, {}).get("sudo"), None
    if mode == "nopass":
        pre = 'S="sudo -n"; '
    elif mode == "pass" and server in SUDO_PW:
        pre = ('IFS= read -r PW; S="sudo -n"; ')
        stdin = (SUDO_PW[server] + "\n").encode()
    else:
        pre = 'S=; '
    P = _rpath(path)
    cat = (f'P={P}; if [ -r "$P" ]; then exec cat -- "$P"; fi; '
           + ('printf "%s\\n" "$PW" | sudo -S -p "" -v 2>/dev/null; unset PW; ' if stdin else '')
           + 'exec $S cat -- "$P"')
    proc = subprocess.Popen(ssh_argv(server) + ["sh -c " + q(pre + cat)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if stdin:
        proc.stdin.write(stdin)
    proc.stdin.close()
    first = proc.stdout.read(65536)
    if not first:
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        proc.wait()
        if proc.returncode != 0:
            return handler._send(404, f"could not read {path}: {err or 'error'}", "text/plain; charset=utf-8")
    name = os.path.basename(path.rstrip("/")) or "file"
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8" if inline else "application/octet-stream")
    handler.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + urllib.parse.quote(name))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        while first:
            handler.wfile.write(first)
            first = proc.stdout.read(65536)
    except (BrokenPipeError, ConnectionError):
        proc.kill()
    proc.wait()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden", "text/plain")
        if urlparse(self.path).path in ("/", "/index.html"):        # "/?embed=1&server=…" = a server tab
            return self._send(200, HTML.replace("__TOKEN__", TOKEN).replace("__THEME__", SETTINGS["theme"]).replace("__ACCENT__", SETTINGS["accent"]).replace("__HC__", "1" if SETTINGS["homecheck"] else "0").replace("__NOPTY__", "true" if IS_WIN else "false").replace("__DANGER__", DANGER_JSON), "text/html; charset=utf-8")
        u = urlparse(self.path)
        if u.path in ("/icon.png", "/favicon.ico"):
            try:
                data = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"), "rb").read()
            except OSError:
                return self._send(404, "no icon", "text/plain")
            self.send_response(200); self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=86400"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if LOCKED and u.path in ("/export_servers", "/dl", "/ws/term"):
            return self._send(423, "Adheera is locked - unlock it first", "text/plain")
        if u.path == "/export_servers":
            if parse_qs(u.query).get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            body = json.dumps(export_servers(), indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Disposition", f'attachment; filename="adheera-servers-{time.strftime("%Y%m%d")}.json"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            sv = qs.get("server", [""])[0]
            if sv not in servers():
                return self._send(404, "unknown server", "text/plain")
            try:
                if qs.get("c"):
                    return download_c(self, sv, qs["c"][0], qs.get("path", ["/"])[0], qs.get("k", ["file"])[0],
                                      inline=qs.get("inline", ["0"])[0] == "1")
                return download(self, sv, _clean_path(qs.get("path", [""])[0]), inline=qs.get("inline", ["0"])[0] == "1")
            except RemoteError as e:
                return self._send(400, str(e), "text/plain")
        if u.path == "/k8s_dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            return K8S.fs_download(self, qs)
        if u.path == "/ws/term":
            if IS_WIN:
                return self._send(501, "the web terminal needs Linux, macOS or WSL", "text/plain")
            qs = parse_qs(u.query)
            origin = self.headers.get("Origin", "")
            if (qs.get("t", [""])[0] != TOKEN or origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
                    or self.headers.get("Upgrade", "").lower() != "websocket"):
                return self._send(403, "forbidden", "text/plain")
            if qs.get("k8s"):
                try:
                    if qs.get("node"):
                        argv = K8S.node_shell_argv(qs["k8s"][0], qs["node"][0], qs.get("confirm", [""])[0])
                    else:
                        argv = K8S.exec_argv(qs["k8s"][0], qs.get("ns", [""])[0], qs.get("pod", [""])[0], qs.get("c", [""])[0])
                except Exception as e:
                    return self._send(400, str(e), "text/plain")
                return terminal(self, None, argv=argv)
            server = qs.get("server", [""])[0]
            if server not in servers():
                return self._send(404, "unknown server", "text/plain")
            if qs.get("db"):
                try:
                    cmd, ans = db_shell_cmd(server, qs["db"][0], qs.get("dbn", [""])[0])
                except RemoteError as e:
                    return self._send(400, str(e), "text/plain")
                return terminal(self, server, None, cmd, ans)
            ctr = qs.get("container", [""])[0] or None
            if ctr and (server, ctr) not in CONTAINERS:
                return self._send(404, "unknown container", "text/plain")
            return terminal(self, server, ctr)
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Adheera") != TOKEN:
            return self._send(403, "forbidden", "text/plain")
        u = urlparse(self.path)
        if LOCKED and u.path != "/api/lock":
            return self._send(200, json.dumps({"ok": False, "locked": True}), "application/json")
        if u.path == "/upload":
            qs = parse_qs(u.query)
            try:
                tk = UPLOADS.get(qs.get("ticket", [""])[0])
                if not tk or tk["exp"] < time.time():
                    raise RemoteError("upload expired - please try again")
                n = int(self.headers.get("Content-Length", -1))
                if n < 0:
                    raise RemoteError("missing file size")
                res = {"ok": True, **upload(self, tk, _upname(qs.get("name", [""])[0]), qs.get("overwrite", ["0"])[0] == "1", n)}
            except NeedSudo as e:
                res = {"ok": False, "need_sudo": str(e)}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        if u.path == "/k8s_up":
            n = int(self.headers.get("Content-Length", -1))
            res = K8S.fs_upload(self, parse_qs(u.query), max(n, 0)) if n >= 0 else {"ok": False, "error": "missing file size"}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        fn = ROUTES.get(self.path)
        if not fn:
            return self._send(404, "not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(n) or b"{}")
            res = {"ok": True, **fn(d)}
        except NeedSudo as e:
            res = {"ok": False, "need_sudo": str(e)}
        except Protected as e:
            res = {"ok": False, "protected": e.server, "what": e.what}
        except Danger as e:
            res = {"ok": False, "danger": e.reasons}
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        self._send(200, json.dumps(res), "application/json")


HTML = r"""<!doctype html>
<html lang="en" data-theme="__THEME__" data-accent="__ACCENT__" data-hc="__HC__"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Adheera</title>
<link rel="icon" type="image/png" href="/icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.css">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/theme/material-darker.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/yaml/yaml.min.js"></script>
<style>
:root{color-scheme:dark;
  --bg:#06070c;--bg2:#0b0d15;--glass:rgba(20,23,36,.62);--glass2:rgba(30,34,52,.55);--line:rgba(255,255,255,.07);--line2:rgba(255,255,255,.12);
  --fg:#eceef6;--mut:#8a8fa8;--dim:#5d627a;
  --a1:#7c5cff;--a2:#00d4ff;--grad:linear-gradient(135deg,#7c5cff 0%,#4f8bff 50%,#00d4ff 100%);
  --a1rgb:124,92,255;--a2rgb:0,212,255;--amid:79,139,255;--at:#b3a6ff;--wx:255,255,255;--dx:8,10,18;--pn:16,18,28;--ov:3,4,8;--glow:#141833;--badt:#ff8aa0;
  --ok:#22e3a1;--bad:#ff4d6d;--warn:#ffb020;
  --sans:Inter,system-ui,-apple-system,Segoe UI,sans-serif;--mono:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;
  --r:14px;--shadow:0 10px 40px -10px rgba(0,0,0,.6);
}
:root[data-accent=violet]{--a1:#7c5cff;--a1rgb:124,92,255;--a2:#00d4ff;--a2rgb:0,212,255;--amid:79,139,255;--at:#b3a6ff;--grad:linear-gradient(135deg,#7c5cff 0%,rgb(79,139,255) 50%,#00d4ff 100%)}
:root[data-accent=blue]{--a1:#3b82f6;--a1rgb:59,130,246;--a2:#22d3ee;--a2rgb:34,211,238;--amid:56,170,250;--at:#9cc3ff;--grad:linear-gradient(135deg,#3b82f6 0%,rgb(56,170,250) 50%,#22d3ee 100%)}
:root[data-accent=green]{--a1:#10b981;--a1rgb:16,185,129;--a2:#a3e635;--a2rgb:163,230,53;--amid:74,208,90;--at:#7ee2b8;--grad:linear-gradient(135deg,#10b981 0%,rgb(74,208,90) 50%,#a3e635 100%)}
:root[data-accent=orange]{--a1:#f97316;--a1rgb:249,115,22;--a2:#facc15;--a2rgb:250,204,21;--amid:250,160,20;--at:#fdba74;--grad:linear-gradient(135deg,#f97316 0%,rgb(250,160,20) 50%,#facc15 100%)}
:root[data-accent=pink]{--a1:#ec4899;--a1rgb:236,72,153;--a2:#a855f7;--a2rgb:168,85,247;--amid:210,80,200;--at:#f9a8d4;--grad:linear-gradient(135deg,#ec4899 0%,rgb(210,80,200) 50%,#a855f7 100%)}
:root[data-accent=teal]{--a1:#14b8a6;--a1rgb:20,184,166;--a2:#3b82f6;--a2rgb:59,130,246;--amid:40,150,210;--at:#7fe0d4;--grad:linear-gradient(135deg,#14b8a6 0%,rgb(40,150,210) 50%,#3b82f6 100%)}
:root[data-theme=light]{color-scheme:light;--bg:#eef0f6;--bg2:#ffffff;--glass:rgba(255,255,255,.78);--glass2:rgba(255,255,255,.62);--line:rgba(20,24,40,.09);--line2:rgba(20,24,40,.16);--fg:#161925;--mut:#555b72;--dim:#878ca3;--ok:#0e9f6e;--bad:#e0244a;--warn:#b86e00;--badt:#c81e43;--wx:20,24,40;--dx:255,255,255;--pn:255,255,255;--ov:30,34,50;--glow:color-mix(in srgb,var(--a1) 14%,transparent);--at:color-mix(in srgb,var(--a1) 80%,#000);--shadow:0 10px 30px -12px rgba(20,24,40,.25)}
@media (prefers-color-scheme: light){:root[data-theme=system]{color-scheme:light;--bg:#eef0f6;--bg2:#ffffff;--glass:rgba(255,255,255,.78);--glass2:rgba(255,255,255,.62);--line:rgba(20,24,40,.09);--line2:rgba(20,24,40,.16);--fg:#161925;--mut:#555b72;--dim:#878ca3;--ok:#0e9f6e;--bad:#e0244a;--warn:#b86e00;--badt:#c81e43;--wx:20,24,40;--dx:255,255,255;--pn:255,255,255;--ov:30,34,50;--glow:color-mix(in srgb,var(--a1) 14%,transparent);--at:color-mix(in srgb,var(--a1) 80%,#000);--shadow:0 10px 30px -12px rgba(20,24,40,.25)}}
:root[data-theme=light] .bg i,:root[data-theme=system] .bg i{opacity:.1}
@media (prefers-color-scheme: dark){:root[data-theme=system] .bg i{opacity:.3}}
:root[data-theme=light] .btn.primary,:root[data-theme=light] .tag{color:#fff}
/* theme gallery: full palettes (with data-accent=theme they use their own accent colours) */
:root[data-theme=nord]{color-scheme:dark;--bg:#242933;--bg2:#2e3440;--glass:rgba(46,52,64,.66);--glass2:rgba(57,63,75,.58);--line:rgba(236,239,244,.08);--line2:rgba(236,239,244,.14);--fg:#eceff4;--mut:#a7b1c2;--dim:#6b7589;--ok:#a3be8c;--bad:#bf616a;--warn:#ebcb8b;--badt:#bf616a;--wx:236,239,244;--dx:27,31,38;--pn:46,52,64;--ov:18,20,26;--glow:color-mix(in srgb,var(--a1) 18%,#242933)}
:root[data-theme=nord][data-accent=theme]{--a1:#88c0d0;--a1rgb:136,192,208;--a2:#81a1c1;--a2rgb:129,161,193;--amid:132,176,200;--at:color-mix(in srgb,#88c0d0 70%,#fff);--grad:linear-gradient(135deg,#88c0d0 0%,rgb(132,176,200) 50%,#81a1c1 100%)}
:root[data-theme=dracula]{color-scheme:dark;--bg:#1d1e26;--bg2:#282a36;--glass:rgba(40,42,54,.66);--glass2:rgba(52,54,65,.58);--line:rgba(248,248,242,.08);--line2:rgba(248,248,242,.14);--fg:#f8f8f2;--mut:#b4b8d4;--dim:#6272a4;--ok:#50fa7b;--bad:#ff5555;--warn:#f1fa8c;--badt:#ff5555;--wx:248,248,242;--dx:22,22,28;--pn:40,42,54;--ov:14,15,19;--glow:color-mix(in srgb,var(--a1) 18%,#1d1e26)}
:root[data-theme=dracula][data-accent=theme]{--a1:#bd93f9;--a1rgb:189,147,249;--a2:#ff79c6;--a2rgb:255,121,198;--amid:222,134,224;--at:color-mix(in srgb,#bd93f9 70%,#fff);--grad:linear-gradient(135deg,#bd93f9 0%,rgb(222,134,224) 50%,#ff79c6 100%)}
:root[data-theme=tokyo]{color-scheme:dark;--bg:#13131a;--bg2:#1a1b26;--glass:rgba(26,27,38,.66);--glass2:rgba(36,38,50,.58);--line:rgba(192,202,245,.08);--line2:rgba(192,202,245,.14);--fg:#c0caf5;--mut:#9aa5ce;--dim:#565f89;--ok:#9ece6a;--bad:#f7768e;--warn:#e0af68;--badt:#f7768e;--wx:192,202,245;--dx:14,14,20;--pn:26,27,38;--ov:10,10,13;--glow:color-mix(in srgb,var(--a1) 18%,#13131a)}
:root[data-theme=tokyo][data-accent=theme]{--a1:#7aa2f7;--a1rgb:122,162,247;--a2:#bb9af7;--a2rgb:187,154,247;--amid:154,158,247;--at:color-mix(in srgb,#7aa2f7 70%,#fff);--grad:linear-gradient(135deg,#7aa2f7 0%,rgb(154,158,247) 50%,#bb9af7 100%)}
:root[data-theme=catppuccin]{color-scheme:dark;--bg:#11111b;--bg2:#1e1e2e;--glass:rgba(30,30,46,.66);--glass2:rgba(40,41,58,.58);--line:rgba(205,214,244,.08);--line2:rgba(205,214,244,.14);--fg:#cdd6f4;--mut:#a6adc8;--dim:#6c7086;--ok:#a6e3a1;--bad:#f38ba8;--warn:#f9e2af;--badt:#f38ba8;--wx:205,214,244;--dx:13,13,20;--pn:30,30,46;--ov:8,8,14;--glow:color-mix(in srgb,var(--a1) 18%,#11111b)}
:root[data-theme=catppuccin][data-accent=theme]{--a1:#cba6f7;--a1rgb:203,166,247;--a2:#89b4fa;--a2rgb:137,180,250;--amid:170,173,248;--at:color-mix(in srgb,#cba6f7 70%,#fff);--grad:linear-gradient(135deg,#cba6f7 0%,rgb(170,173,248) 50%,#89b4fa 100%)}
:root[data-theme=gruvbox]{color-scheme:dark;--bg:#1d2021;--bg2:#282828;--glass:rgba(40,40,40,.66);--glass2:rgba(52,51,48,.58);--line:rgba(235,219,178,.08);--line2:rgba(235,219,178,.14);--fg:#ebdbb2;--mut:#bdae93;--dim:#7c6f64;--ok:#b8bb26;--bad:#fb4934;--warn:#fabd2f;--badt:#fb4934;--wx:235,219,178;--dx:22,24,25;--pn:40,40,40;--ov:14,16,16;--glow:color-mix(in srgb,var(--a1) 18%,#1d2021)}
:root[data-theme=gruvbox][data-accent=theme]{--a1:#fe8019;--a1rgb:254,128,25;--a2:#fabd2f;--a2rgb:250,189,47;--amid:252,158,36;--at:color-mix(in srgb,#fe8019 70%,#fff);--grad:linear-gradient(135deg,#fe8019 0%,rgb(252,158,36) 50%,#fabd2f 100%)}
:root[data-theme=solarized]{color-scheme:dark;--bg:#00212b;--bg2:#002b36;--glass:rgba(0,43,54,.66);--glass2:rgba(14,54,63,.58);--line:rgba(228,221,200,.08);--line2:rgba(228,221,200,.14);--fg:#e4ddc8;--mut:#93a1a1;--dim:#5f747b;--ok:#859900;--bad:#dc322f;--warn:#b58900;--badt:#dc322f;--wx:228,221,200;--dx:0,25,32;--pn:0,43,54;--ov:0,16,22;--glow:color-mix(in srgb,var(--a1) 18%,#00212b)}
:root[data-theme=solarized][data-accent=theme]{--a1:#268bd2;--a1rgb:38,139,210;--a2:#2aa198;--a2rgb:42,161,152;--amid:40,150,181;--at:color-mix(in srgb,#268bd2 70%,#fff);--grad:linear-gradient(135deg,#268bd2 0%,rgb(40,150,181) 50%,#2aa198 100%)}
:root[data-theme=solarized-light]{color-scheme:light;--bg:#f4ecd6;--bg2:#fdf6e3;--glass:rgba(253,246,227,.82);--glass2:rgba(253,246,227,.65);--line:rgba(7,54,66,.10);--line2:rgba(7,54,66,.18);--fg:#073642;--mut:#586e75;--dim:#93a1a1;--ok:#5f7a00;--bad:#c0261f;--warn:#946f00;--badt:#c0261f;--wx:7,54,66;--dx:253,246,227;--pn:253,246,227;--ov:7,54,66;--glow:color-mix(in srgb,var(--a1) 14%,transparent);--shadow:0 10px 30px -12px rgba(7,54,66,.25)}
:root[data-theme=solarized-light][data-accent=theme]{--a1:#268bd2;--a1rgb:38,139,210;--a2:#2aa198;--a2rgb:42,161,152;--amid:40,150,181;--at:color-mix(in srgb,#268bd2 80%,#000);--grad:linear-gradient(135deg,#268bd2 0%,rgb(40,150,181) 50%,#2aa198 100%)}
:root[data-theme=solarized-light] .bg i{opacity:.1}
:root[data-theme=solarized-light] .btn.primary,:root[data-theme=solarized-light] .tag{color:#fff}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:13.5px/1.5 var(--sans);overflow:hidden;display:flex;flex-direction:column;-webkit-font-smoothing:antialiased}
::selection{background:rgba(var(--a1rgb),.4)}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-thumb{background:rgba(var(--wx),.08);border-radius:10px;border:2px solid transparent;background-clip:padding-box}
::-webkit-scrollbar-thumb:hover{background-color:rgba(var(--wx),.16)}::-webkit-scrollbar-track{background:transparent}

/* animated background */
.bg{position:fixed;inset:0;z-index:-1;overflow:hidden;background:radial-gradient(1200px 600px at 50% -10%,var(--glow) 0%,transparent 60%),var(--bg)}
.bg::after{content:"";position:absolute;inset:0;background-image:linear-gradient(rgba(var(--wx),.025) 1px,transparent 1px),linear-gradient(90deg,rgba(var(--wx),.025) 1px,transparent 1px);background-size:44px 44px;mask-image:radial-gradient(ellipse at 50% 0%,#000 30%,transparent 75%)}
.bg i{position:absolute;border-radius:50%;filter:blur(90px);opacity:.35;animation:float 22s ease-in-out infinite}
.bg i:nth-child(1){width:520px;height:520px;background:var(--a1);top:-160px;left:-120px}
.bg i:nth-child(2){width:460px;height:460px;background:var(--a2);top:20%;right:-160px;animation-delay:-7s;opacity:.22}
.bg i:nth-child(3){width:420px;height:420px;background:#ff3d9a;bottom:-200px;left:30%;animation-delay:-14s;opacity:.14}
/* interactive layer: the animation is drawn on the canvas, plus a soft glow that follows the mouse */
.bg canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
.bg em{position:absolute;inset:0;pointer-events:none;opacity:var(--mo,0);transition:opacity .6s}
.bg em{background:radial-gradient(520px circle at var(--mx,-999px) var(--my,-999px),rgba(var(--a1rgb),.2),rgba(var(--a2rgb),.08) 45%,transparent 70%)}
body.nofx .bg canvas,body.nofx .bg em{display:none}
@keyframes float{0%,100%{transform:translate(0,0) scale(1)}33%{transform:translate(60px,40px) scale(1.08)}66%{transform:translate(-40px,30px) scale(.95)}}

/* generic */
.hidden{display:none!important}.grow{flex:1}.mut{color:var(--mut)}.dim{color:var(--dim)}.mono{font-family:var(--mono)}.small{font-size:11.5px}
.ic{flex:none;vertical-align:-3px}
button,input,select{font:inherit;color:inherit}
.btn{display:inline-flex;align-items:center;gap:7px;padding:8px 14px;border-radius:10px;border:1px solid var(--line2);background:var(--glass2);cursor:pointer;font-weight:500;transition:.18s;white-space:nowrap}
.btn:hover:not(:disabled){border-color:rgba(var(--a1rgb),.6);background:rgba(var(--a1rgb),.12);transform:translateY(-1px)}
.btn:disabled{opacity:.4;cursor:not-allowed}
.btn.primary{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 24px -6px rgba(var(--amid),.7)}
.btn.primary:hover:not(:disabled){filter:brightness(1.1);box-shadow:0 8px 30px -6px rgba(var(--amid),.9)}
.btn.ghost{background:transparent}
#mrm{color:var(--badt);border-color:rgba(255,77,109,.45)}
.btn.danger:hover:not(:disabled){border-color:var(--bad);background:rgba(255,77,109,.12);color:var(--badt)}
.icon-btn{display:inline-grid;place-items:center;width:34px;height:34px;border-radius:10px;border:1px solid var(--line);background:var(--glass2);cursor:pointer;color:var(--mut);transition:.15s;flex:none}
.icon-btn:hover{color:var(--fg);border-color:var(--line2)}
input[type=text],input[type=password],input[type=number],input:not([type]),select{background:rgba(var(--dx),.7);border:1px solid var(--line2);border-radius:10px;padding:8px 12px;outline:none;transition:.15s}
input:focus,select:focus{border-color:var(--a1);box-shadow:0 0 0 3px rgba(var(--a1rgb),.2)}
select{-webkit-appearance:none;appearance:none;color:var(--fg);padding-right:34px;cursor:pointer;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%238a8fa8' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");background-repeat:no-repeat;background-position:right 12px center}
select option{background:var(--bg2);color:var(--fg)}
input[type=checkbox]{-webkit-appearance:none;appearance:none;width:16px;height:16px;flex:none;margin:0;padding:0;border:1.5px solid rgba(var(--wx),.28);border-radius:5px;background:rgba(var(--dx),.7);cursor:pointer;display:inline-grid;place-content:center;vertical-align:-3px;transition:.15s}
input[type=checkbox]:hover{border-color:var(--a1)}
input[type=checkbox]:checked{background:var(--grad);border-color:transparent}
input[type=checkbox]:checked::after{content:"";width:4px;height:8px;border:solid #fff;border-width:0 2px 2px 0;transform:translateY(-1px) rotate(45deg)}
input[type=checkbox]:indeterminate{background:var(--grad);border-color:transparent}
input[type=checkbox]:indeterminate::after{content:"";width:8px;height:2px;background:#fff}
input[type=checkbox]:disabled{opacity:.35;cursor:not-allowed}
kbd{font:500 10.5px var(--mono);padding:2px 6px;border-radius:5px;border:1px solid var(--line2);background:rgba(var(--wx),.04);color:var(--mut)}
.spin{display:inline-block;width:12px;height:12px;border:2px solid rgba(var(--wx),.25);border-top-color:#fff;border-radius:50%;animation:rot .7s linear infinite;vertical-align:-2px}
@keyframes rot{to{transform:rotate(360deg)}}
.gt{background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}

/* top bar */
.top{display:flex;align-items:center;gap:16px;padding:12px 22px;border-bottom:1px solid var(--line);background:rgba(var(--dx),.55);backdrop-filter:blur(16px);position:relative;z-index:5}
.brand{display:flex;align-items:center;gap:10px;font-weight:800;font-size:17px;letter-spacing:.3px;cursor:pointer;user-select:none}
.logo-img{width:34px;height:34px;margin:-2px 0;filter:drop-shadow(0 4px 12px rgba(var(--amid),.45))}
.logo-ico{width:32px;height:32px;border-radius:9px;background:var(--grad);display:grid;place-items:center;color:#fff;box-shadow:0 4px 18px -4px rgba(var(--amid),.8)}
#crumb{display:flex;align-items:center;gap:8px;color:var(--mut);font-weight:500}
#crumb a{cursor:pointer;color:var(--mut)}#crumb a:hover{color:var(--fg)}#crumb b{color:var(--fg)}
.kbtn{display:flex;align-items:center;gap:10px;padding:7px 10px 7px 12px;border-radius:10px;border:1px solid var(--line2);background:rgba(var(--dx),.6);color:var(--mut);cursor:pointer;min-width:260px;transition:.15s}
.kbtn:hover{border-color:rgba(var(--a1rgb),.6);color:var(--fg)}.kbtn span{flex:1;text-align:left;white-space:nowrap}

/* views */
.view{flex:1;overflow:auto;min-height:0}
#home{padding:34px clamp(16px,4vw,48px) 60px}
.hero{display:flex;align-items:flex-end;gap:20px;flex-wrap:wrap;margin-bottom:26px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;font:600 11px var(--sans);letter-spacing:1.6px;text-transform:uppercase;color:var(--at);padding:5px 10px;border-radius:20px;background:rgba(var(--a1rgb),.12);border:1px solid rgba(var(--a1rgb),.25)}
.eyebrow .live{width:6px;height:6px;border-radius:50%;background:var(--ok);box-shadow:0 0 0 0 rgba(34,227,161,.7);animation:pulse 1.8s infinite}
.hero h1{font-size:clamp(28px,3.4vw,42px);line-height:1.1;margin:14px 0 8px;font-weight:800;letter-spacing:-1px}
.hero p{margin:0}
.hero-actions{display:flex;gap:10px;margin-left:auto}

.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin-bottom:34px}
.kpi{position:relative;overflow:hidden;padding:18px 20px;border-radius:var(--r);background:var(--glass);border:1px solid var(--line);backdrop-filter:blur(12px);animation:rise .6s both}
.kpi:nth-child(2){animation-delay:.06s}.kpi:nth-child(3){animation-delay:.12s}.kpi:nth-child(4){animation-delay:.18s}
.kpi-top{display:flex;align-items:center;justify-content:space-between;color:var(--mut);font-weight:500}
.kpi-ico{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;background:rgba(var(--wx),.05);color:var(--c)}
.kpi-v{font-size:34px;font-weight:800;letter-spacing:-1px;margin-top:10px;line-height:1}
.kpi-v small{font-size:14px;color:var(--mut);font-weight:500;margin-left:6px;letter-spacing:0}
.kpi-s{color:var(--dim);font-size:12px;margin-top:6px}
.kpi::after{content:"";position:absolute;right:-40px;top:-40px;width:140px;height:140px;border-radius:50%;background:var(--c);opacity:.12;filter:blur(30px)}
.kpi .spark{position:absolute;left:0;right:0;bottom:0;height:3px;background:linear-gradient(90deg,transparent,var(--c),transparent);opacity:.7}
.tone-acc{--c:var(--at)}.tone-ok{--c:var(--ok)}.tone-bad{--c:var(--bad)}.tone-cy{--c:var(--a2)}

.sechead{display:flex;align-items:baseline;gap:14px;margin:0 0 14px;flex-wrap:wrap}.sechead h2{margin:0;font-size:18px;font-weight:700}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:16px}
.scard{position:relative;border-radius:var(--r);padding:18px;background:var(--glass);border:1px solid var(--line);backdrop-filter:blur(12px);cursor:pointer;
  transition:transform .22s,border-color .22s,box-shadow .22s;animation:rise .55s both;animation-delay:var(--d,0ms);display:flex;flex-direction:column;gap:14px;min-height:220px}
.scard::before{content:"";position:absolute;inset:-1px;border-radius:inherit;padding:1px;background:var(--grad);-webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask-composite:exclude;opacity:0;transition:.25s}
.scard:hover{transform:translateY(-4px);box-shadow:0 20px 50px -18px rgba(var(--amid),.45)}
.scard:hover::before{opacity:1}
.scard.off{opacity:.72}.scard.off:hover{box-shadow:0 20px 50px -18px rgba(255,77,109,.35)}.scard.off::before{background:linear-gradient(135deg,#ff4d6d,#ff9a4d)}
@keyframes rise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.sc-top{display:flex;align-items:flex-start;gap:12px}
.sc-name{font-weight:700;font-size:15.5px;word-break:break-all}
.sc-host{font:12px var(--mono);color:var(--mut);word-break:break-all;margin-top:2px}
.pulse{width:10px;height:10px;border-radius:50%;margin-top:6px;flex:none;background:var(--c,var(--mut));box-shadow:0 0 0 0 var(--c);animation:pulse 2s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 color-mix(in srgb,var(--c,#22e3a1) 70%,transparent)}70%{box-shadow:0 0 0 9px transparent}100%{box-shadow:0 0 0 0 transparent}}
.st-ok{--c:var(--ok)}.st-sudo{--c:#5fa8ff}.st-need_password{--c:var(--warn)}.st-unreachable,.st-no_access,.st-error{--c:var(--bad)}.st-unknown{--c:var(--dim)}
.tag{display:inline-flex;align-items:center;gap:4px;font:600 10.5px var(--sans);letter-spacing:.6px;text-transform:uppercase;padding:4px 8px;border-radius:20px;color:var(--c);background:color-mix(in srgb,var(--c) 14%,transparent);border:1px solid color-mix(in srgb,var(--c) 30%,transparent);flex:none}
.scard .x{width:30px;height:30px;opacity:.75;transition:.15s;flex:none}.scard:hover .x{opacity:1}.scard .x:hover{color:var(--fg);border-color:var(--a1);background:rgba(var(--a1rgb),.15)}
.rings{display:flex;justify-content:space-between;gap:8px}
.ring{position:relative;width:76px;text-align:center}
.ring svg{width:64px;height:64px;transform:rotate(-90deg);display:block;margin:0 auto}
.ring .trk{fill:none;stroke:rgba(var(--wx),.07);stroke-width:5}
.ring .val{fill:none;stroke-width:5;stroke-linecap:round;animation:draw 1.2s cubic-bezier(.2,.8,.2,1) both;filter:drop-shadow(0 0 6px currentColor)}
@keyframes draw{from{stroke-dashoffset:var(--c0)}}
.ring b{position:absolute;top:21px;left:0;right:0;font-size:15px;font-weight:700}.ring b small{font-size:9px;color:var(--mut);font-weight:500}
.ring span{display:block;font:600 10px var(--sans);letter-spacing:1.2px;color:var(--mut);margin-top:4px}
.cbar{height:6px;border-radius:6px;background:rgba(255,77,109,.35);overflow:hidden}
.cbar i{display:block;height:100%;background:linear-gradient(90deg,#16c88c,#22e3a1);border-radius:6px;box-shadow:0 0 12px rgba(34,227,161,.6);animation:grow 1.1s cubic-bezier(.2,.8,.2,1) both}
.cbar.none{background:rgba(var(--wx),.06)}
@keyframes grow{from{width:0}}
.sc-foot{display:flex;gap:14px;color:var(--mut);font-size:12.5px;margin-top:-6px}.sc-foot b{color:var(--fg)}
.sc-meta{display:flex;gap:6px;flex-wrap:wrap;margin-top:auto}
.pill{font:500 11px var(--mono);padding:3px 8px;border-radius:7px;background:rgba(var(--wx),.04);border:1px solid var(--line);color:var(--mut)}
.sc-err{font:12px var(--mono);color:var(--badt);background:rgba(255,77,109,.08);border:1px solid rgba(255,77,109,.2);padding:10px 12px;border-radius:10px;word-break:break-word}
.scard.all{background:linear-gradient(160deg,rgba(var(--a1rgb),.18),rgba(var(--a2rgb),.06) 70%),var(--glass)}
.scard.add{border:1.5px dashed rgba(var(--a1rgb),.4);background:transparent;align-items:center;justify-content:center;color:var(--at);gap:10px}
.scard.add:hover{background:rgba(var(--a1rgb),.06)}
.scard.add.mini{min-height:150px}
.ptabs{display:flex;gap:4px;padding:3px;border-radius:11px;background:rgba(var(--dx),.6);border:1px solid var(--line2);margin-left:6px}
.ptabs a{display:flex;align-items:center;gap:7px;padding:6px 14px;border-radius:8px;cursor:pointer;color:var(--mut);font-weight:600;font-size:13px;transition:.15s}
.ptabs a:hover{color:var(--fg)}.ptabs a.on{background:linear-gradient(135deg,rgba(var(--a1rgb),.35),rgba(34,211,238,.18));color:var(--fg);box-shadow:inset 0 0 0 1px rgba(var(--a1rgb),.45)}
.ptabs .mi{display:inline-flex}
.gsec{margin-bottom:26px}
.thd{display:flex;align-items:center;gap:10px;margin:4px 0 12px;color:var(--mut);font-weight:600;font-size:13.5px}.thd .gcount{font-weight:500}
.tgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:12px}
.gtile,.stile{position:relative;display:flex;align-items:center;gap:12px;min-width:0;padding:12px 14px;border-radius:12px;background:var(--glass);border:1px solid var(--line);
  cursor:pointer;transition:transform .15s,border-color .15s,background .15s;animation:rise .35s both;animation-delay:var(--d,0ms)}
.gtile:hover,.stile:hover{transform:translateY(-2px);border-color:rgba(var(--a1rgb),.55);background:rgba(var(--a1rgb),.07)}
.tic{width:38px;height:38px;border-radius:50%;display:grid;place-items:center;flex:none;color:var(--c,var(--mut));background:color-mix(in srgb,var(--c,#888) 15%,transparent);border:1px solid color-mix(in srgb,var(--c,#888) 35%,transparent)}
.gtile .tic{--c:#22d3ee;border-radius:11px}
.tbody2{flex:1;min-width:0}
.tname{font-weight:650;font-size:14px;display:flex;align-items:center;flex-wrap:wrap;gap:2px 6px;line-height:1.25}
.tname .tn{min-width:0;overflow-wrap:anywhere}
.tsub{font-size:12px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
.tsub .ok{color:var(--ok)}.tsub .bad{color:var(--bad)}.tsub .warn{color:var(--warn)}
.tmeters{display:flex;gap:4px;align-items:stretch;height:30px;flex:none}
.tmeters i{width:6px;border-radius:3px;background:rgba(var(--wx),.08);position:relative;overflow:hidden}
.tmeters i b{position:absolute;left:0;right:0;bottom:0;border-radius:3px}
/* the ⋯ menu button sits on the tile's corner (shown on hover), so the server name gets that space */
.stile .x{position:absolute;top:-9px;right:-9px;width:26px;height:26px;border-radius:50%;background:var(--pn);border:1px solid var(--line2);box-shadow:0 4px 12px rgba(0,0,0,.3);opacity:0;pointer-events:none;transition:.15s;z-index:2}
.stile:hover .x,.stile .x:focus-visible{opacity:1;pointer-events:auto}.stile .x:hover{color:var(--at);border-color:rgba(var(--a1rgb),.6)}
.stile .kp{width:28px;height:28px;flex:none;color:var(--dim);opacity:.45;transition:.15s}.stile:hover .kp{opacity:.85}
.stile .kp.on{color:var(--ok);opacity:1;background:rgba(52,211,153,.12)}.stile .kp:hover{opacity:1}
.xfbox{position:fixed;left:18px;bottom:18px;width:min(380px,calc(100vw - 32px));z-index:70;padding:12px 14px;border-radius:12px;
  background:var(--bg2);border:1px solid var(--line2);box-shadow:0 12px 40px rgba(0,0,0,.45)}
.xfbox .mbar{width:100%;height:6px}.xfbox .mbar i{background:var(--grad)}
.gtile.tg::before,.stile.tg::before{content:"";position:absolute;left:0;top:9px;bottom:9px;width:3px;border-radius:0 3px 3px 0;background:var(--tg)}
.tlabel{display:inline-block;margin-left:7px;padding:0 6px;border-radius:5px;font:600 10px/16px var(--sans);letter-spacing:.5px;text-transform:uppercase;vertical-align:2px;
  color:var(--tg);background:color-mix(in srgb,var(--tg) 16%,transparent);border:1px solid color-mix(in srgb,var(--tg) 40%,transparent)}
.tlabel.dot{width:9px;height:9px;padding:0;border-radius:50%;background:var(--tg);vertical-align:1px}
.wt .tgd{width:7px;height:7px;border-radius:50%;background:var(--tg);flex:none}
.sset .seg{flex-wrap:wrap}
#mbox.fbdrop{outline:2px dashed var(--a1);outline-offset:-6px}
#mbox.fbdrop .fbdroptxt{display:block}
.fbdroptxt{display:none;position:sticky;bottom:8px;margin:8px auto 0;width:max-content;max-width:90%;padding:8px 14px;border-radius:10px;background:var(--a1);color:#fff;font-weight:600;font-size:12.5px;pointer-events:none;z-index:5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fbrow.fbdropin{outline:2px solid var(--a1);outline-offset:-2px;background:rgba(var(--a1rgb),.14)!important}
.ptab{border-collapse:collapse;width:100%}.ptab th{font-size:11.5px;color:var(--mut);font-weight:500;padding:4px 8px;text-align:center}.ptab th:first-child{text-align:left}
.ptab td{padding:6px 8px;border-top:1px solid var(--line);text-align:center}.ptab td:first-child{text-align:left}.ptab input{width:16px;height:16px;cursor:pointer}
.fbmode{font-weight:500;color:var(--mut)}
.kgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}@media(max-width:1100px){.kgrid{grid-template-columns:1fr 1fr}}@media(max-width:760px){.kgrid{grid-template-columns:1fr}}
.ksec{border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:rgba(var(--wx),.02)}.ksh{font-weight:600;margin-bottom:6px}
.krow{display:flex;align-items:center;gap:10px;justify-content:space-between;padding:5px 0;border-top:1px solid var(--line);font-size:12.5px}.krow:first-of-type{border-top:0}
.kk{white-space:nowrap;color:var(--mut)}kbd{font-family:var(--mono);font-size:11.5px;padding:1px 6px;border-radius:5px;border:1px solid var(--line2);border-bottom-width:2px;background:var(--glass2);color:var(--fg)}
.kbtn2{font-family:var(--mono);min-width:34px;padding:3px 9px;border-radius:6px;border:1px solid var(--line2);border-bottom-width:2px;background:var(--glass2);color:var(--fg);cursor:pointer}.kbtn2:hover{border-color:var(--a1)}.kbtn2.wait{border-color:var(--a1);color:var(--at)}
.wnlist{max-height:60vh;overflow:auto}.wnv{padding:10px 0;border-top:1px solid var(--line)}.wnv:first-child{border-top:0}.wnh{font-size:14px;display:flex;gap:8px;align-items:center}
.wnv ul{margin:6px 0 0;padding-left:20px}.wnv li{margin:3px 0;line-height:1.5}
.thgal{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:8px;margin-bottom:6px}
.thc{border:1.5px solid var(--line2);background:none;border-radius:11px;padding:6px;cursor:pointer;color:var(--fg);display:flex;flex-direction:column;gap:5px;text-align:left;transition:.12s}
.thc:hover{border-color:rgba(var(--a1rgb),.6)}.thc.on{border-color:var(--a1);box-shadow:0 0 0 2px rgba(var(--a1rgb),.3)}
.thp{display:block;height:46px;border-radius:7px;padding:7px;position:relative;overflow:hidden;border:1px solid rgba(128,128,128,.25)}
.thp i{display:flex;flex-direction:column;gap:4px;height:100%;border-radius:5px;padding:5px 6px}
.thp b{display:block;height:4px;width:65%;border-radius:2px}.thp em{display:block;height:6px;width:50%;border-radius:3px;margin-top:auto}
.thn{font-size:11.5px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sw.thsw{background:var(--tg)}
.wgrow{display:grid;grid-template-columns:repeat(3,minmax(150px,1fr)) minmax(260px,1.6fr);gap:12px;margin:0 0 22px}
@media(max-width:900px){.wgrow{grid-template-columns:1fr 1fr}}
.wg{padding:12px 14px;border-radius:12px;background:var(--glass);border:1px solid var(--line);backdrop-filter:blur(10px);min-width:0;display:flex;flex-direction:column;gap:4px}
.wg[data-wst]{cursor:pointer}.wg[data-wst]:hover{border-color:rgba(var(--a1rgb),.5)}
.wg.wbad{border-color:color-mix(in srgb,var(--bad) 45%,transparent);background:color-mix(in srgb,var(--bad) 7%,var(--glass))}
.wgl{font-size:11.5px;color:var(--mut);display:flex;align-items:center;gap:6px;font-weight:500}
.wgv{display:flex;align-items:baseline;gap:6px}.wgv b{font-size:24px;line-height:1.15;font-weight:700;display:flex;align-items:center}
.wgs{font-size:11.5px;color:var(--dim)}.wgs a{color:var(--at);cursor:pointer}.wgs a:hover{text-decoration:underline}
.wgm{display:grid;grid-template-columns:34px 1fr auto;align-items:center;gap:2px 8px;font-size:12px;cursor:pointer;padding:2px 0;border-radius:6px}
.wgm:hover b{color:var(--at)}.wgm b{font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wgm i{grid-column:2/4;height:3px;border-radius:2px;background:rgba(var(--wx),.08);overflow:hidden}.wgm u{display:block;height:100%;border-radius:2px}
.swrow{display:flex;gap:7px;flex-wrap:wrap;align-items:center}
.sw{width:24px;height:24px;border-radius:50%;border:2px solid transparent;cursor:pointer;background:var(--tg);padding:0;outline:none;transition:.12s}
.sw:hover{transform:scale(1.12)}.sw.on{border-color:var(--fg);box-shadow:0 0 0 2px var(--bg2) inset}
.sw.none{background:transparent;border:2px dashed var(--line2)}.sw.none.on{border-style:solid;border-color:var(--fg)}
.sset{border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-top:12px;background:rgba(var(--wx),.02)}
.sset h4{margin:0 0 10px;font-size:13px;display:flex;align-items:center;gap:8px}.sset .srow{display:flex;align-items:center;gap:12px;margin-top:10px;flex-wrap:wrap}
.sset .srow>span:first-child{min-width:150px;color:var(--mut)}
.sset .toggle{display:inline-flex;margin:0;font-size:13px;color:var(--mut)}
.kplist{max-height:180px;overflow:auto;border:1px solid var(--line);border-radius:10px;margin-top:8px}
.kplist label{display:flex;align-items:center;gap:10px;padding:6px 10px;border-bottom:1px solid var(--line);cursor:pointer;margin:0;font-size:12.5px;color:var(--fg)}
.kplist label:last-child{border-bottom:0}
.stile.off{opacity:.68}.stile.off .tic{--c:var(--bad)}
.ttile-add{border-style:dashed;border-color:rgba(var(--a1rgb),.4);background:transparent;color:var(--at);justify-content:center}
.gchev{color:var(--dim);flex:none;display:inline-flex}
.ghead{display:flex;align-items:center;gap:12px;margin:0 0 16px;flex-wrap:wrap}.ghead h2{margin:0;font-size:19px;display:flex;align-items:center;gap:8px}
.gpar{color:var(--mut);font-weight:500;cursor:pointer}.gpar:hover{color:var(--at);text-decoration:underline}.gsep{color:var(--dim);font-weight:400}
.ghead .gacts{display:flex;gap:6px}
.hfilter{max-width:340px;margin:0 0 18px}
.lmon{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;padding:4px clamp(16px,3vw,32px) 10px}
.lmon:empty{display:none}
.mcard{border-radius:12px;background:var(--glass);border:1px solid var(--line);padding:12px 14px;display:flex;align-items:center;gap:12px;min-width:0}
.mcard .ring{width:68px;flex:none}.mcard .ring svg{width:58px;height:58px}.mcard .ring b{top:19px}.mcard .ring .val{animation:none}.mcard .ring span{display:none}
.mcard h5{margin:0;font:600 10.5px var(--sans);letter-spacing:1.1px;color:var(--mut);text-transform:uppercase}
.mcard .big{font-size:22px;font-weight:800;margin-top:2px}.mcard .sm2{font-size:12px;color:var(--mut);margin-top:2px}
.mcard .kv2{display:grid;grid-template-columns:auto 1fr;gap:3px 12px;font-size:12.5px;min-width:0}.mcard .kv2 span{color:var(--mut)}.mcard .kv2 b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mcard .cbar{margin:8px 0 0}
.gsh{display:flex;align-items:center;gap:10px;margin:0 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.gsh b{font-size:15px}.gsh .gacts{display:flex;gap:6px;opacity:.55;transition:.15s}.gsh:hover .gacts{opacity:1}
.icon-btn.sm{width:28px;height:28px}.icon-btn.x2:hover{color:var(--bad);border-color:var(--bad)}
.gsh .chev{display:inline-flex;transition:transform .15s}.gsh .chev.open{transform:rotate(90deg)}
.msep{height:1px;background:var(--line);margin:14px 0}
.pick{display:flex;flex-direction:column;gap:6px;max-height:260px;overflow:auto;margin-top:4px}
.form .pk,.pk{display:flex!important;flex-direction:row!important;align-items:center;gap:12px;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:rgba(var(--wx),.02);cursor:pointer;margin:0!important;text-transform:none!important;letter-spacing:0!important}
.pk:hover{border-color:var(--line2);background:rgba(var(--a1rgb),.06)}.form .pk input,.pk input{width:18px!important;height:18px;flex:none;margin:0;padding:0;accent-color:var(--a1)}
.pk div{display:flex;flex-direction:column;flex:1;min-width:0}.pk b{color:var(--fg);font-size:13.5px}.pk span.mono{font-size:11.5px;color:var(--mut)}
@media (max-width:640px){.ptabs a{padding:6px 10px}.hero-actions{flex-wrap:wrap}}
.addic{width:52px;height:52px;border-radius:16px;display:grid;place-items:center;background:rgba(var(--a1rgb),.14);border:1px solid rgba(var(--a1rgb),.35)}
.bigic{width:44px;height:44px;border-radius:13px;display:grid;place-items:center;background:var(--grad);color:#fff;box-shadow:0 8px 24px -8px rgba(var(--amid),.9)}

/* skeleton */
.sk{background:linear-gradient(90deg,rgba(var(--wx),.04) 25%,rgba(var(--wx),.09) 37%,rgba(var(--wx),.04) 63%);background-size:400% 100%;animation:sh 1.4s ease infinite;border-radius:var(--r)}
@keyframes sh{0%{background-position:100% 50%}100%{background-position:0 50%}}

/* list view */
#listv{display:flex;flex-direction:column;overflow:hidden}
.lhead{display:flex;align-items:center;gap:16px;padding:22px clamp(16px,3vw,32px) 8px;flex-wrap:wrap}
.lhead h2{margin:0;font-size:24px;font-weight:800;letter-spacing:-.5px;display:flex;align-items:center;gap:10px}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{display:flex;align-items:center;gap:8px;padding:7px 12px;border-radius:10px;background:var(--glass);border:1px solid var(--line);font-size:12px;color:var(--mut)}
.chip b{color:var(--fg);font-weight:600}
.mbar{width:46px;height:5px;border-radius:5px;background:rgba(var(--wx),.08);overflow:hidden}.mbar i{display:block;height:100%;border-radius:5px}
.toolbar{display:flex;align-items:center;gap:10px;padding:10px clamp(16px,3vw,32px) 14px;flex-wrap:wrap}
.search{display:flex;align-items:center;gap:8px;flex:1;min-width:240px;padding:0 12px;border-radius:10px;border:1px solid var(--line2);background:rgba(var(--dx),.6);color:var(--mut);transition:.15s}
.search:focus-within{border-color:var(--a1);box-shadow:0 0 0 3px rgba(var(--a1rgb),.2)}
.search input{flex:1;border:0;background:none;padding:9px 0;box-shadow:none!important}
.seg{display:flex;padding:3px;border-radius:11px;background:rgba(var(--dx),.6);border:1px solid var(--line2)}
.seg button{border:0;background:none;padding:6px 12px;border-radius:8px;cursor:pointer;color:var(--mut);font-weight:500;display:flex;gap:6px;align-items:center}
.seg button.on{background:var(--glass2);color:var(--fg);box-shadow:inset 0 0 0 1px var(--line2)}
.seg button span{font:500 10.5px var(--mono);padding:1px 6px;border-radius:6px;background:rgba(var(--wx),.06)}
.toggle{display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--mut);user-select:none;font-weight:500}
.toggle input{display:none}
.toggle span{width:34px;height:20px;border-radius:20px;background:rgba(var(--wx),.1);position:relative;transition:.2s;flex:none}
.toggle span::after{content:"";position:absolute;top:3px;left:3px;width:14px;height:14px;border-radius:50%;background:#fff;transition:.2s}
.toggle input:checked+span{background:var(--grad)}.toggle input:checked+span::after{left:17px}
.toggle:has(input:checked){color:var(--fg)}
.lwrap{flex:1;overflow:auto;padding:0 clamp(16px,3vw,32px) 40px}
.grp{margin-bottom:14px;border-radius:var(--r);background:var(--glass);border:1px solid var(--line);backdrop-filter:blur(12px);overflow:hidden}.grp.anim{animation:rise .4s both}
.ghead{display:flex;align-items:center;gap:10px;padding:11px 16px;cursor:pointer;user-select:none;background:rgba(var(--wx),.015);border-bottom:1px solid var(--line)}
.ghead:hover{background:rgba(var(--wx),.035)}
.ghead b{font-weight:650}
.chev{transition:transform .2s;color:var(--mut);display:inline-block}.chev.open{transform:rotate(90deg)}
.gcount{display:flex;align-items:center;gap:6px;font:500 12px var(--mono);color:var(--mut)}
.gico{width:26px;height:26px;border-radius:8px;display:grid;place-items:center;background:rgba(var(--a1rgb),.14);color:var(--at)}
.crow{display:grid;grid-template-columns:118px minmax(220px,2.2fr) minmax(120px,1fr) 130px minmax(170px,1.1fr);gap:14px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line);cursor:pointer;transition:background .12s;position:relative}
.crow:last-child{border-bottom:0}
.crow:hover{background:rgba(var(--a1rgb),.07)}
.crow.sel{background:rgba(var(--a1rgb),.13)}.crow.sel::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--grad)}
.c-name{min-width:0}.c-name b{display:block;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.c-name span{display:block;font:11.5px var(--mono);color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.c-up{font-size:12px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.spill{display:inline-flex;align-items:center;gap:7px;padding:4px 10px 4px 8px;border-radius:20px;font:600 11px var(--sans);letter-spacing:.3px}
.spill i{width:7px;height:7px;border-radius:50%;background:currentColor;box-shadow:0 0 8px currentColor}
.spill.run{color:var(--ok);background:rgba(34,227,161,.1);border:1px solid rgba(34,227,161,.22)}
.spill.run i{animation:blink 2.4s infinite}
.spill.stop{color:var(--badt);background:rgba(255,77,109,.1);border:1px solid rgba(255,77,109,.22)}
@keyframes blink{50%{opacity:.35}}
.hb{font-size:10.5px;padding:1px 6px;border-radius:5px;margin-left:6px}
.hb.ok{color:var(--ok);background:rgba(34,227,161,.12)}.hb.bad{color:var(--bad);background:rgba(255,77,109,.14)}
.ports{display:flex;gap:5px;flex-wrap:wrap}
.port{font:500 11px var(--mono);padding:2px 7px;border-radius:6px;background:rgba(var(--a2rgb),.08);border:1px solid rgba(var(--a2rgb),.2);color:#7fe6ff}
.bars{display:flex;flex-direction:column;gap:5px}
.bar{display:grid;grid-template-columns:30px 1fr 52px;gap:8px;align-items:center;font:500 10.5px var(--mono);color:var(--mut)}
.bar .t{height:5px;border-radius:5px;background:rgba(var(--wx),.07);overflow:hidden}
.bar .t i{display:block;height:100%;border-radius:5px;transition:width .6s cubic-bezier(.2,.8,.2,1)}
.bar em{font-style:normal;text-align:right;color:var(--fg)}
.empty{padding:60px 20px;text-align:center;color:var(--mut)}
#mseg .mi{display:inline-flex}#mseg .mi svg{width:14px;height:14px}
.urole{font:600 10px var(--sans);letter-spacing:.5px;text-transform:uppercase;padding:2px 7px;border-radius:6px;background:rgba(var(--a1rgb),.14);color:var(--at);border:1px solid rgba(var(--a1rgb),.3)}
.urole.me{background:rgba(34,227,161,.1);color:var(--ok);border-color:rgba(34,227,161,.25)}
.urole.root{background:rgba(255,159,26,.12);color:var(--warn);border-color:rgba(255,159,26,.3)}
.crow.dk{grid-template-columns:22px 118px minmax(220px,2.2fr) minmax(120px,1fr) 130px minmax(170px,1.1fr)}
.crow.picked{background:rgba(var(--a1rgb),.07)}
.ck{width:16px;height:16px;accent-color:var(--at);cursor:pointer;margin:0}
.ghead .ck{margin-right:2px}
#bulkbar{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:40;display:flex;align-items:center;gap:8px;padding:9px 12px 9px 16px;border-radius:14px;
  background:rgba(var(--pn),.96);border:1px solid var(--line2);box-shadow:0 18px 50px rgba(0,0,0,.5);max-width:calc(100vw - 32px);flex-wrap:wrap}
#bulkbar b{margin-right:6px}
.dtabs{display:flex;gap:2px;padding:0 clamp(16px,3vw,32px);border-bottom:1px solid var(--line);overflow-x:auto}
.dtabs a{padding:9px 14px;cursor:pointer;color:var(--mut);font-weight:550;display:flex;align-items:center;gap:7px;border-bottom:2px solid transparent;margin-bottom:-1px;white-space:nowrap}
.dtabs a:hover{color:var(--fg)}.dtabs a.on{color:var(--fg);border-bottom-color:var(--at)}
.dtabs a span{font:500 10.5px var(--mono);padding:1px 6px;border-radius:6px;background:rgba(var(--wx),.06)}
.rsum{display:flex;align-items:center;gap:14px;padding:10px 16px;border-bottom:1px solid var(--line);color:var(--mut);font-size:12.5px;flex-wrap:wrap}
.rrow{display:grid;grid-template-columns:22px minmax(200px,2fr) 120px 90px minmax(160px,1.6fr) 96px;gap:14px;align-items:center;padding:9px 16px;border-bottom:1px solid var(--line);font-size:13px}
.rrow.h{color:var(--mut);font-size:11px;text-transform:uppercase;letter-spacing:.05em;padding:7px 16px;background:rgba(var(--wx),.015)}
.rrow .nm{min-width:0}.rrow .nm b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}.rrow .nm span{display:block;color:var(--mut);font:500 11px var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.uchips{display:flex;gap:5px;flex-wrap:wrap;min-width:0}.uchip{font:500 11px var(--mono);padding:2px 7px;border-radius:6px;background:rgba(var(--wx),.05);border:1px solid var(--line);max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.uchip.run{border-color:rgba(34,227,161,.35);color:var(--ok)}
.tag{font-size:10.5px;padding:2px 7px;border-radius:6px;font-weight:600}.tag.free{color:var(--warn);background:rgba(255,184,77,.12)}.tag.use{color:var(--ok);background:rgba(34,227,161,.1)}.tag.mut{color:var(--mut);background:rgba(var(--wx),.05)}
@media (max-width:800px){.rrow{grid-template-columns:22px 1fr auto}.rrow>*:nth-child(3),.rrow>*:nth-child(4),.rrow>*:nth-child(5){display:none}}
.rrow.picked{background:rgba(var(--a1rgb),.07)}.ck:disabled{opacity:.3;cursor:not-allowed}
.svrow{display:grid;grid-template-columns:14px minmax(180px,1.3fr) minmax(120px,2fr) 84px 230px;gap:12px;align-items:center;padding:8px 12px;border-bottom:1px solid var(--line);font-size:13px;cursor:pointer}
.dbrow{display:grid;grid-template-columns:minmax(160px,1fr) 80px 150px auto;gap:12px;align-items:center;padding:7px 12px;border-bottom:1px solid var(--line);font-size:13px}.dbrow:last-child{border-bottom:0}.dbrow:hover{background:rgba(var(--a1rgb),.05)}
.dbrow>span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:flex;gap:6px;align-items:center}.dbacts{display:flex;gap:6px;justify-content:flex-end}
.dbinst{margin-top:10px;padding:12px;border:1px solid var(--line);border-radius:12px;background:rgba(var(--wx),.015)}.dbsec{margin-top:12px}
.svrow:hover{background:rgba(var(--wx),.03)}.svrow.on{background:rgba(var(--a1rgb),.08)}
.svrow .d{width:9px;height:9px;border-radius:50%;background:var(--mut)}.svrow .d.active{background:var(--ok)}.svrow .d.failed{background:var(--bad)}.svrow .d.activating,.svrow .d.reloading{background:var(--warn)}
.svrow b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.svrow .ds{color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.svacts{display:flex;gap:6px;justify-content:flex-end}
@media (max-width:800px){.svrow{grid-template-columns:14px 1fr auto}.svrow>*:nth-child(3),.svrow>*:nth-child(4){display:none}}
mark{background:rgba(255,214,10,.35);color:inherit;border-radius:2px}
.lockrow{display:flex;align-items:center;gap:12px;padding:16px;color:var(--mut);flex-wrap:wrap}
.lockrow svg{color:var(--warn)}
.spill.err{color:var(--warn);background:rgba(255,159,26,.1);border:1px solid rgba(255,159,26,.25)}
.hidnote{display:flex;align-items:center;gap:8px;padding:12px 16px;color:var(--mut);font-size:13px}.hidnote a{color:var(--at);cursor:pointer;font-weight:600}.hidnote a:hover{text-decoration:underline}
#termp{position:fixed;inset:0;z-index:60;background:rgba(var(--ov),.55);backdrop-filter:blur(3px);display:flex;align-items:flex-end;justify-content:center;padding:70px 24px 24px}
#termp.hidden{display:none}
.tsg{position:absolute;pointer-events:none;white-space:pre;overflow:hidden;color:#5c6378;z-index:5;display:none}
.tauto{font-size:12.5px;margin:0 6px;white-space:nowrap}.tauto span{transform:scale(.85)}
.tpbox{width:min(1400px,100%);height:min(78vh,900px);display:flex;flex-direction:column;border-radius:14px;overflow:hidden;border:1px solid var(--line2);background:#05060a;box-shadow:0 30px 80px -20px rgba(0,0,0,.8),0 0 0 1px rgba(var(--a1rgb),.15);animation:rise .25s both}
#termp.full{padding:0}#termp.full .tpbox{width:100%;height:100%;border-radius:0}
.tphead{display:flex;align-items:center;gap:8px;padding:8px 10px;background:rgba(var(--wx),.03);border-bottom:1px solid var(--line)}
#ttabs{display:flex;gap:4px;overflow-x:auto;min-width:0}
.ttab{display:flex;align-items:center;gap:8px;padding:6px 8px 6px 12px;border-radius:8px;cursor:pointer;color:var(--mut);font:500 12.5px var(--mono);white-space:nowrap;border:1px solid transparent}
.ttab:hover{color:var(--fg)}.ttab.on{background:rgba(var(--a1rgb),.14);color:var(--fg);border-color:rgba(var(--a1rgb),.35)}
.ttab .tx{display:inline-flex;padding:2px;border-radius:5px;opacity:.6}.ttab .tx:hover{opacity:1;background:rgba(255,77,109,.2);color:var(--badt)}
.tdot{width:7px;height:7px;border-radius:50%;background:var(--warn)}.tdot.open{background:var(--ok);box-shadow:0 0 8px var(--ok)}.tdot.closed{background:var(--bad)}
.btn.sm{padding:5px 10px;font-size:12px}
#tbodies{flex:1;position:relative;min-height:0}
.tsplit{padding:2px}.tsplit button{padding:4px 7px}
#tbodies.split{display:grid;gap:6px;padding:6px}
#tbodies.split.l2{grid-template-columns:1fr 1fr}#tbodies.split.l2v{grid-template-rows:1fr 1fr}#tbodies.split.l4{grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr}
#tbodies.split .tbody{position:relative;inset:auto;min-width:0;min-height:0;border:1px solid var(--line);border-radius:8px;overflow:hidden;padding:6px 2px 2px 8px}
#tbodies.split .tbody.focus{border-color:rgba(var(--a1rgb),.65);box-shadow:0 0 0 1px rgba(var(--a1rgb),.25)}
.tplabel{display:none;position:absolute;top:4px;right:10px;z-index:6;font:500 11px var(--mono);color:var(--mut);background:rgba(5,6,10,.85);padding:1px 8px;border-radius:6px;pointer-events:none;max-width:60%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#tbodies.split .tplabel{display:block}#tbodies.split .tbody.focus .tplabel{color:var(--at)}
.tempty{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;border:1px dashed var(--line2);border-radius:8px;color:var(--mut);font-size:12.5px;padding:12px;min-width:0;min-height:0}

.tbody{position:absolute;inset:0;padding:8px 4px 4px 10px;display:none}.tbody.on{display:block}
.tbody .xterm{height:100%}.tbody .xterm-viewport{background:#05060a!important}
#termbtn i{display:inline-flex}
.box.xl{width:min(1180px,96vw);max-height:92vh;overflow:auto}
.dkdfs{display:flex;flex-direction:column;gap:8px;margin:10px 0 14px}
.dkdf{display:grid;grid-template-columns:140px 1fr auto;gap:12px;align-items:center;font-size:12.5px}
.dkdf .t{height:8px;border-radius:5px;background:rgba(var(--wx),.06);overflow:hidden}.dkdf .t i{display:block;height:100%;border-radius:5px}
.dkgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px}
.dksec{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:rgba(var(--wx),.015)}
.dksec h4{margin:0 0 8px;font-size:13px;display:flex;gap:8px;align-items:center;color:var(--at)}
.dkrow{display:flex;align-items:center;gap:10px;padding:7px 0;border-top:1px solid var(--line);font-size:13px}.dkrow:first-of-type{border-top:0}
.dkrow b.mono{font-size:12px;white-space:nowrap}
.rwrap{display:grid;grid-template-columns:240px 1fr;gap:16px;margin-top:10px}
.rleft{border-right:1px solid var(--line);padding-right:12px;max-height:64vh;overflow:auto}
.rg{margin-bottom:10px}.rgh{display:flex;gap:7px;align-items:center;font-size:11.5px;font-weight:600;color:var(--mut);text-transform:uppercase;letter-spacing:.5px;padding:4px 0;cursor:pointer}
.rs{display:flex;gap:8px;align-items:center;padding:5px 6px 5px 18px;border-radius:7px;cursor:pointer;font:500 12.5px var(--mono)}.rs:hover{background:rgba(var(--a1rgb),.08)}
.rg input,.rs input{accent-color:var(--a1);width:auto}
.rright{display:flex;flex-direction:column;gap:10px;min-width:0}
.rcmds{display:flex;flex-wrap:wrap;gap:6px}
.rc{display:inline-flex;align-items:center;gap:6px;padding:5px 6px 5px 10px;border-radius:8px;border:1px solid var(--line2);background:rgba(var(--wx),.03);font-size:12px;cursor:pointer}
.rc:hover{border-color:rgba(var(--a1rgb),.6);background:rgba(var(--a1rgb),.1)}.rc i{display:inline-flex;opacity:.4;padding:2px;border-radius:4px}.rc i:hover{opacity:1;color:var(--badt)}
#rcmd{min-height:84px;font:13px/1.5 var(--mono);resize:vertical;width:100%;background:#05060a;color:#d7dbea;border:1px solid var(--line2);border-radius:10px;padding:10px 12px;outline:none}#rcmd:focus{border-color:rgba(var(--a1rgb),.6)}
.rsum{display:flex;gap:12px;align-items:center;font-size:12.5px;padding:6px 2px}
.rr{border:1px solid var(--line);border-radius:10px;margin-top:8px;background:rgba(var(--wx),.015)}
.rr summary{display:flex;gap:10px;align-items:center;padding:9px 12px;cursor:pointer;list-style:none;font-size:13px}
.rr summary::-webkit-details-marker{display:none}.rr .term{margin:0 10px 10px;max-height:340px}
.palnote{padding:8px 14px;color:var(--mut);font-size:12px;display:flex;gap:8px;align-items:center}
@media (max-width:800px){.rwrap{grid-template-columns:1fr}.rleft{border-right:0;max-height:200px}.dkgrid{grid-template-columns:1fr}}
.fblist{margin-top:10px;border:1px solid var(--line);border-radius:12px;max-height:58vh;overflow-y:auto;overflow-x:hidden}.fbown{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fbrow{display:grid;grid-template-columns:22px minmax(140px,1fr) 64px 70px 130px 376px;gap:12px;align-items:center;padding:7px 12px;border-bottom:1px solid var(--line);cursor:pointer;font-size:13px}
.fbrow:hover{background:rgba(var(--a1rgb),.07)}.fbrow:last-child{border-bottom:0}
.fbrow.dir .fbic{color:var(--at)}.fbrow.file .fbic{color:var(--mut)}.fbrow .fbic{display:inline-flex}
.fbname{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:var(--mono);font-size:12.5px}.fbrow.dir .fbname{font-weight:600;color:var(--fg)}
.fbacts{display:flex;gap:6px;justify-content:flex-end;opacity:.55}.fbrow:hover .fbacts{opacity:1}
@media (max-width:800px){.fbrow{grid-template-columns:22px 1fr auto}.fbrow>span:nth-child(3),.fbrow>span:nth-child(4),.fbrow>span:nth-child(5){display:none}}
.memtxt{font:500 11.5px var(--mono);color:var(--mut)}
.empty .bigic{margin:0 auto 14px}

/* drawer */
.cmfind{position:absolute;top:8px;right:18px;z-index:9;display:flex;flex-direction:column;gap:5px;padding:6px 7px;background:#1b1e2b;border:1px solid rgba(255,255,255,.14);border-radius:10px;box-shadow:0 10px 30px rgba(0,0,0,.45);font:12px var(--sans,Inter,system-ui);color:#d6d9e6}
.cmfind .cfrow{display:flex;align-items:center;gap:4px}.cmfind .cfrep{display:none}.cmfind.rep .cfrep{display:flex}
.cmfind input{width:190px;padding:4px 8px;font:12px var(--mono);background:#11131c;border:1px solid rgba(255,255,255,.12);border-radius:6px;color:#e8eaf2;outline:none}
.cmfind input:focus{border-color:rgba(var(--a1rgb),.8)}
.cmfind .cfb{min-width:24px;height:24px;padding:0 6px;border:1px solid transparent;border-radius:6px;background:none;color:#aab0c4;cursor:pointer;font:600 11.5px var(--mono);display:inline-grid;place-items:center}
.cmfind .cfb:hover{background:rgba(255,255,255,.08);color:#fff}.cmfind .cfb.on{background:rgba(var(--a1rgb),.28);border-color:rgba(var(--a1rgb),.7);color:#fff}
.cmfind .cf1,.cmfind .cfa{font-family:inherit;font-weight:500;padding:0 9px;border-color:rgba(255,255,255,.12)}
.cmfind .cft,.cmfind .cft0{width:16px;display:inline-grid;place-items:center;cursor:pointer;color:#8a90a6;transition:transform .15s}.cmfind.rep .cft{transform:rotate(90deg)}.cmfind .cft0{cursor:default}
.cmfind .cfn{min-width:64px;text-align:center;color:#8a90a6;font-size:11.5px;white-space:nowrap}.cmfind .cfn.bad{color:#ff7a8a}
.CodeMirror div.CodeMirror-selected{background:rgba(var(--a1rgb),.32)!important}.CodeMirror-focused div.CodeMirror-selected{background:rgba(var(--a1rgb),.48)!important}
.CodeMirror-line::selection,.CodeMirror-line>span::selection,.CodeMirror-line>span>span::selection{background:rgba(var(--a1rgb),.48)!important}
.CodeMirror-line::-moz-selection,.CodeMirror-line>span::-moz-selection,.CodeMirror-line>span>span::-moz-selection{background:rgba(var(--a1rgb),.48)!important}
.cm-selsame{background:rgba(var(--a2rgb),.18);border-bottom:1px solid rgba(var(--a2rgb),.6)}
.cm-fm{background:rgba(255,196,0,.22);border-radius:2px}.cm-fc{background:rgba(255,150,0,.6)!important;box-shadow:0 0 0 1px #ffb347;border-radius:2px}
@media (max-width:640px){.cmfind{left:8px;right:8px}.cmfind input{width:auto;flex:1;min-width:0}}
#wtabs{display:flex;gap:3px;align-items:flex-end;padding:6px 14px 0;border-bottom:1px solid var(--line);background:rgba(var(--dx),.45);overflow-x:auto;flex:none;position:relative;z-index:4;scrollbar-width:none}
#wtabs .wt{display:flex;align-items:center;gap:7px;padding:6px 8px 7px 12px;border:1px solid transparent;border-bottom:0;border-radius:10px 10px 0 0;color:var(--mut);cursor:pointer;font-size:12.5px;white-space:nowrap;max-width:230px;flex:none;user-select:none}
#wtabs .wt:hover{color:var(--fg);background:rgba(var(--wx),.03)}#wtabs .wt.on{color:var(--fg);background:rgba(var(--a1rgb),.10);border-color:var(--line2)}
#wtabs .wt b{font-weight:600;overflow:hidden;text-overflow:ellipsis}#wtabs .wt .d{width:7px;height:7px;border-radius:50%;background:var(--ok);flex:none}#wtabs .wt .d.off{background:var(--bad)}
#wtabs .wt .x{display:inline-grid;place-items:center;width:18px;height:18px;border-radius:5px;opacity:.55}#wtabs .wt .x:hover{opacity:1;background:rgba(var(--wx),.08)}
#wtabs .wtno{font-size:10px;font-weight:700;min-width:15px;height:15px;padding:0 4px;border-radius:8px;display:inline-grid;place-items:center;background:rgba(var(--a1rgb),.22);color:var(--fg);flex:none}
.wtmenu{position:fixed;z-index:200;min-width:210px;padding:5px;background:var(--pn);border:1px solid var(--line2);border-radius:10px;box-shadow:0 12px 32px rgba(0,0,0,.4);backdrop-filter:blur(12px)}
.wtmenu button{display:flex;align-items:center;gap:8px;width:100%;padding:7px 10px;border:0;border-radius:7px;background:none;color:var(--fg);font:13px inherit;font-family:inherit;text-align:left;cursor:pointer}
.wtmenu button:hover:not([disabled]){background:rgba(var(--a1rgb),.14)}.wtmenu button[disabled]{opacity:.4;cursor:default}
.wtmenu kbd{margin-left:auto;font-size:10.5px;opacity:.6}.wtmenu .wtsep{height:1px;background:var(--line);margin:4px 2px}
#wtabs .wtadd{padding:5px 9px;margin-bottom:3px;border-radius:8px;color:var(--mut);cursor:pointer;flex:none}#wtabs .wtadd:hover{color:var(--fg);background:rgba(var(--wx),.05)}
#wframes{flex:1;min-height:0;position:relative}#wframes iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:transparent}
body.intab #home,body.intab #listv,body.intab #detail,body.intab #scrim,body.intab #bulkbar,body.intab #k8v,body.intab #k8d,body.intab #k8bulk,body.intab #selbar{display:none!important}
body.embed>.top,body.embed>.bg,body.embed #backhome,body.embed #topnewtab{display:none!important}body.embed{background:transparent}
#scrim{position:fixed;inset:0;background:rgba(var(--ov),.35);z-index:19;animation:fade .2s}
#detail{position:fixed;top:0;right:0;bottom:0;width:min(860px,100vw);z-index:20;background:rgba(var(--pn),.92);backdrop-filter:blur(22px);border-left:1px solid var(--line2);
  box-shadow:-30px 0 80px -20px rgba(0,0,0,.8);display:flex;flex-direction:column;animation:slide .32s cubic-bezier(.2,.8,.2,1)}
@keyframes slide{from{transform:translateX(40px);opacity:0}}
@keyframes fade{from{opacity:0}}
.dr-head{display:flex;gap:14px;align-items:flex-start;padding:22px 24px 12px}
.dr-ico{width:48px;height:48px;border-radius:14px;display:grid;place-items:center;flex:none}
.dr-ico.run{background:rgba(34,227,161,.12);color:var(--ok);box-shadow:0 0 30px -6px rgba(34,227,161,.5)}
.dr-ico.stop{background:rgba(255,77,109,.12);color:var(--bad)}
.dr-head h2{margin:0 0 6px;font-size:19px;font-weight:750;word-break:break-all;letter-spacing:-.3px}
.dr-sub{display:flex;gap:12px;flex-wrap:wrap;align-items:center;color:var(--mut);font-size:12.5px}
.dr-sub>span{display:inline-flex;align-items:center;gap:5px}
.dr-actions{display:flex;gap:8px;flex-wrap:wrap;padding:6px 24px 12px}
.act{display:flex;align-items:center;gap:7px;padding:8px 12px;border-radius:10px;border:1px solid var(--line2);background:var(--glass2);cursor:pointer;font-weight:500;transition:.15s}
.act:hover:not(:disabled){transform:translateY(-1px);border-color:rgba(var(--a1rgb),.6);background:rgba(var(--a1rgb),.12)}
.act:disabled{opacity:.35;cursor:not-allowed}
.act.danger:hover:not(:disabled){border-color:var(--bad);background:rgba(255,77,109,.12);color:var(--badt)}
.act.accent{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 20px -8px rgba(var(--amid),.9)}
.act.accent:hover:not(:disabled){filter:brightness(1.12);background:var(--grad)}
.vsep{width:1px;background:var(--line2);margin:4px 4px}
.dgauges{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;padding:0 24px 12px}
.g{padding:12px 14px;border-radius:12px;background:var(--glass);border:1px solid var(--line)}
.g .l{font:600 10px var(--sans);letter-spacing:1.2px;color:var(--mut);text-transform:uppercase}
.g .v{font-size:20px;font-weight:750;margin-top:4px;letter-spacing:-.4px}.g .v small{font-size:11px;color:var(--mut);font-weight:500;margin-left:4px}
.g .t{height:4px;border-radius:4px;background:rgba(var(--wx),.07);margin-top:8px;overflow:hidden}.g .t i{display:block;height:100%;border-radius:4px;transition:width .6s}
.tabs{display:flex;gap:4px;padding:0 24px;border-bottom:1px solid var(--line);position:relative}
.tabs a{padding:10px 14px;cursor:pointer;color:var(--mut);font-weight:550;display:flex;align-items:center;gap:7px;transition:color .15s}
.tabs a:hover{color:var(--fg)}.tabs a.on{color:var(--fg)}
.ink{position:absolute;bottom:-1px;height:2px;background:var(--grad);border-radius:2px;transition:left .25s cubic-bezier(.2,.8,.2,1),width .25s;box-shadow:0 0 12px rgba(var(--amid),.8)}
#tabbody{flex:1;overflow:auto;padding:16px 24px 24px;display:flex;flex-direction:column;gap:12px;min-height:0}
.term{margin:0;font:12px/1.6 var(--mono);background:#05060a;border:1px solid var(--line);border-radius:12px;padding:14px 16px;overflow:auto;white-space:pre-wrap;word-break:break-all;color:#c9cde0;box-shadow:inset 0 1px 0 rgba(var(--wx),.03)}
.term.chrome{padding-top:38px;position:relative}
.term.chrome::before{content:"";position:absolute;top:13px;left:14px;width:10px;height:10px;border-radius:50%;background:#ff5f57;box-shadow:16px 0 #febc2e,32px 0 #28c840}
#out{margin:0 24px 12px;max-height:240px;flex:none}
.term .e{color:var(--badt)}.term .w{color:#ffcc66}.term .ts{color:#596080}.term .ok{color:var(--ok)}.term .p{color:var(--at)}
.kv{display:grid;grid-template-columns:140px 1fr;gap:0;border-radius:12px;overflow:hidden;border:1px solid var(--line)}
.kv>div{padding:10px 14px;border-bottom:1px solid var(--line)}.kv>div:nth-child(odd){color:var(--mut);background:rgba(var(--wx),.02)}
.kv>div:nth-last-child(-n+2){border-bottom:0}
.kv code,code{font:12px var(--mono);word-break:break-all}
.copy{cursor:pointer;margin-left:8px;color:var(--dim)}.copy:hover{color:var(--fg)}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.end{justify-content:flex-end}
.note{padding:11px 14px;border-radius:11px;background:var(--glass);border:1px solid var(--line);border-left:3px solid var(--a1)}
.note.warn{border-left-color:var(--warn)}.note.bad{border-left-color:var(--bad);background:rgba(255,77,109,.06)}.note.good{border-left-color:var(--ok);background:rgba(34,227,161,.06)}
#editor{flex:1;min-height:360px;display:flex}
#editor .CodeMirror,#editor textarea{flex:1;height:auto;min-height:360px;border:1px solid var(--line2);border-radius:12px;font:12.5px/1.6 var(--mono)}
#edwrap .CodeMirror{height:62vh;border:1px solid var(--line2);border-radius:12px;font:12.5px/1.6 var(--mono);background:#05060a}
#edwrap .CodeMirror-gutters{background:#05060a;border-right:1px solid var(--line)}
#edrev pre.diff{max-height:56vh;overflow:auto}
#editor .CodeMirror{background:#05060a}#editor .CodeMirror-gutters{background:#05060a;border-right:1px solid var(--line)}
#editor textarea{width:100%;background:#05060a;color:#d7dbea;padding:12px;resize:none;outline:none}
.diff .a{color:var(--ok);background:rgba(34,227,161,.07);display:inline-block;width:100%}.diff .d{color:var(--badt);background:rgba(255,77,109,.07);display:inline-block;width:100%}.diff .h{color:#7fb4ff}

/* modal / palette / toasts */
#modal2{position:fixed;inset:0;background:rgba(var(--ov),.55);backdrop-filter:blur(3px);display:flex;align-items:center;justify-content:center;z-index:90;animation:fade .15s}
.shield{color:#7dd3fc}.tag.prot{--c:#7dd3fc}
.fbdrop{outline:2px dashed var(--a2);outline-offset:-6px;background:rgba(var(--a2rgb),.05)}
.upl{display:grid;grid-template-columns:minmax(120px,1fr) 160px 90px;gap:10px;align-items:center;font-size:12.5px;padding:3px 0}
.upl .mbar{width:100%}.upl b{font-weight:500;font-family:var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#modal,#pal{position:fixed;inset:0;background:rgba(var(--ov),.6);backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;z-index:70;animation:fade .15s}
#pal{align-items:flex-start;padding-top:12vh}
.box{background:rgba(var(--pn),.96);border:1px solid var(--line2);border-radius:18px;padding:24px;width:min(460px,92vw);box-shadow:var(--shadow);animation:pop .22s cubic-bezier(.2,.8,.2,1)}
.box.wide{width:min(540px,94vw)}.box.stall{width:min(600px,94vw);max-height:92vh;overflow:auto}
@keyframes pop{from{transform:scale(.96) translateY(6px);opacity:0}}
.box h3{margin:0 0 6px;font-size:17px;display:flex;align-items:center;gap:10px}
.box p{margin:6px 0 14px;color:var(--mut)}
.form label{display:block;color:var(--mut);margin:12px 0 5px;font-size:12px;font-weight:500}
.form input:not([type=checkbox]){width:100%}
.form .two{display:grid;grid-template-columns:1fr 96px;gap:10px}
.err{color:var(--badt);min-height:18px}
.palbox{width:min(640px,94vw);background:rgba(var(--pn),.97);border:1px solid var(--line2);border-radius:16px;box-shadow:var(--shadow);overflow:hidden;animation:pop .2s}
.palbox .search{border:0;border-bottom:1px solid var(--line);border-radius:0;background:none;padding:6px 18px;box-shadow:none!important}
.palbox .search input{font-size:16px;padding:12px 0}
#palres{max-height:52vh;overflow:auto;padding:6px}
.pi{display:flex;align-items:center;gap:12px;padding:9px 12px;border-radius:10px;cursor:pointer}
.pi.on{background:rgba(var(--a1rgb),.16)}
.pi .pic{width:30px;height:30px;border-radius:9px;display:grid;place-items:center;background:rgba(var(--wx),.05);flex:none}
.pi b{font-weight:600}.pi .sub{font:11.5px var(--mono);color:var(--dim)}
.palfoot{padding:9px 16px;border-top:1px solid var(--line);color:var(--dim);font-size:11.5px;display:flex;gap:14px}

.gemo{font-size:19px;line-height:1}.gico .gemo{font-size:15px}
.dropok{outline:2px dashed var(--a1)!important;outline-offset:3px;background:rgba(var(--a1rgb),.12)!important}
section.gsec.dropok{border-radius:12px}
body.dnd .gtile,body.dnd .stile{transition:none}body.dnd .stile:hover,body.dnd .gtile:hover{transform:none}
#home.selmode .stile{cursor:pointer}
#home.selmode .stile:not(.ttile-add)::after{content:"";position:absolute;top:-6px;left:-6px;width:18px;height:18px;border-radius:50%;border:1.5px solid var(--line2);background:var(--bg2);display:grid;place-items:center;font-size:11px;color:#fff;font-weight:700}
#home.selmode .stile.picked{border-color:var(--a1);background:rgba(var(--a1rgb),.12)}
#home.selmode .stile.picked::after{content:"✓";background:var(--a1);border-color:var(--a1)}
#selbar{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:center;max-width:calc(100vw - 32px);padding:10px 14px;border-radius:14px;background:rgba(var(--pn),.96);border:1px solid var(--line2);box-shadow:var(--shadow);backdrop-filter:blur(14px);z-index:60}
#selbar .sep{width:1px;height:22px;background:var(--line2)}#selbar select{width:auto;padding:6px 10px}#selbar .sw{width:18px;height:18px}
#lockscr{position:fixed;inset:0;z-index:300;display:grid;place-items:center;background:rgba(var(--ov),.78);backdrop-filter:blur(22px)}
.lkbox{width:340px;max-width:calc(100vw - 32px);text-align:center;padding:28px;border-radius:18px;background:rgba(var(--pn),.96);border:1px solid var(--line2);box-shadow:var(--shadow)}
.lkic{width:56px;height:56px;margin:0 auto 12px;border-radius:16px;display:grid;place-items:center;background:var(--grad);color:#fff}
.lkbox h2{margin:0;font-size:19px}
#toptun{color:var(--ok)}#toptun.dead{color:var(--warn)}
.tports{display:flex;flex-wrap:wrap;gap:6px}
.pchip{border:1px solid var(--line2);background:var(--glass2);color:var(--fg);border-radius:8px;padding:4px 9px;cursor:pointer;font-family:var(--mono);font-size:12px}.pchip:hover{border-color:var(--a1)}
.tunrow{display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--line);border-radius:10px;margin-top:6px;background:rgba(var(--wx),.02)}
.tunrow .tdot{width:8px;height:8px;border-radius:50%;background:var(--ok);flex:none;box-shadow:0 0 8px var(--ok)}
.tunrow.dead .tdot{background:var(--bad);box-shadow:none}.tunrow a{color:var(--at)}
.emgrid{display:flex;flex-wrap:wrap;gap:6px}
.emb{width:36px;height:36px;border-radius:9px;border:1px solid var(--line2);background:var(--glass2);font-size:18px;cursor:pointer;display:grid;place-items:center;color:var(--mut);padding:0}
.emb.on{border-color:var(--a1);box-shadow:0 0 0 2px rgba(var(--a1rgb),.35)}

.dqwrite{border-color:var(--warn)!important;box-shadow:0 0 0 1px rgba(255,176,32,.25)}
.dqbox{margin-top:10px;border:1px solid var(--line);border-radius:10px;padding:8px 10px;background:rgba(var(--wx),.02)}
.dqwrap{overflow:auto;max-height:45vh;margin-top:6px;border-radius:8px;border:1px solid var(--line)}
.qtable{border-collapse:collapse;font-family:var(--mono);font-size:12px;min-width:100%}
.qtable th{position:sticky;top:0;background:var(--bg2);text-align:left;padding:6px 10px;border-bottom:1px solid var(--line2);white-space:nowrap;font-weight:600}
.qtable td{padding:4px 10px;border-bottom:1px solid var(--line);white-space:pre;max-width:420px;overflow:hidden;text-overflow:ellipsis;vertical-align:top}
.qtable tr:hover td{background:rgba(var(--a1rgb),.06)}.qtable .qnull{color:var(--dim);font-style:italic}
#toasts{position:fixed;right:20px;bottom:20px;display:flex;flex-direction:column;gap:10px;z-index:80}
.toast{display:flex;align-items:center;gap:10px;padding:12px 16px;border-radius:12px;background:rgba(var(--pn),.95);border:1px solid var(--line2);box-shadow:var(--shadow);backdrop-filter:blur(12px);animation:tin .3s cubic-bezier(.2,.8,.2,1);max-width:420px}
.toast.ok{border-left:3px solid var(--ok)}.toast.bad{border-left:3px solid var(--bad)}.toast.info{border-left:3px solid var(--a1)}
.toast.out{animation:tout .25s forwards}
@keyframes tin{from{transform:translateX(30px);opacity:0}}@keyframes tout{to{transform:translateX(30px);opacity:0}}

@media (max-width:1000px){.crow{grid-template-columns:100px 1fr 120px}.crow .c-ports,.crow .c-up{display:none}.dgauges{grid-template-columns:repeat(2,1fr)}.kbtn{min-width:0}.kbtn span{display:none}}
@media (max-width:640px){.crow{grid-template-columns:1fr}.crow .bars{display:none}.top{padding:10px 14px}#crumb{display:none}}
/*K8S_CSS*/
</style></head><body>
<div class="bg"><i></i><i></i><i></i><canvas id="fx"></canvas><em></em></div>
<header class="top">
  <div class="brand" id="logo"><img src="/icon.png" alt="" class="logo-img"><span>Adheera</span></div>
  <nav class="ptabs" id="ptabs"><a data-pg="docker"><span class="mi" data-i="box"></span>Docker</a><a data-pg="pm2"><span class="mi" data-i="bolt"></span>PM2</a><a data-pg="k8s"><span class="mi" data-i="k8s"></span>Kubernetes</a></nav>
  <nav id="crumb"></nav>
  <span class="grow"></span>
  <button class="btn ghost sm hidden" id="toptun" title="Open port forwards (tunnels)"></button>
  <button class="icon-btn hidden" id="toplock" title="Lock Adheera now (asks the PIN to open again)"></button>
  <button class="icon-btn" id="topset" title="Settings"><svg class="ic" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg></button>
  <button class="btn ghost" id="toprun" title="Run a command on one or many servers"></button>
  <button class="btn ghost hidden" id="termbtn" title="Show open terminals"><i id="tbtnic"></i><span>Terminal</span></button>
  <button class="kbtn" id="openpal"><span id="kbtnic"></span><span>Search servers, containers, PM2, ports…</span><kbd>Ctrl K</kbd></button>
</header>
<nav id="wtabs" class="hidden"></nav>
<div id="wframes" class="hidden"></div>

<section id="home" class="view"></section>

<section id="listv" class="view hidden">
  <div class="lhead">
    <button class="icon-btn" id="backhome" title="Back to servers"></button>
    <div class="grow" style="min-width:200px"><h2 id="ltitle"></h2><div id="lsub" class="mut mono small"></div></div>
    <div class="seg" id="mseg"><button data-m="docker" class="on"><span class="mi" data-i="box"></span>Containers <span id="m-docker">·</span></button><button data-m="pm2"><span class="mi" data-i="bolt"></span>PM2 <span id="m-pm2">·</span></button></div>
    <div id="lmetrics" class="chips"></div>
    <button class="btn ghost" id="topfiles" title="Browse files, download or copy them"></button>
    <button class="btn ghost" id="topdisk" title="See what uses disk space and clean it up"></button>
    <button class="btn ghost" id="topsvc" title="systemd services: status, restart, logs"></button>
    <button class="btn ghost" id="topdb" title="MySQL / MariaDB: export or import databases"></button>
    <button class="btn ghost" id="toprun2" title="Run a command on this server"></button>
    <button class="btn primary" id="topterm" title="Open a shell on this server"></button>
    <button class="btn ghost" id="topnewtab" title="Open this server in its own tab (or Ctrl+click / middle-click a server)"></button>
    <button class="btn ghost" id="srvopt" title="Move to group / remove this server from the page"></button>
  </div>
  <div id="lmon" class="lmon"></div>
  <nav class="dtabs hidden" id="dtabs"><a data-dt="containers" class="on">Containers <span id="dt-containers">·</span></a><a data-dt="images">Images <span id="dt-images">·</span></a><a data-dt="volumes">Volumes <span id="dt-volumes">·</span></a><a data-dt="networks">Networks <span id="dt-networks">·</span></a></nav>
  <div class="toolbar">
    <div class="search"><span id="sic"></span><input id="q" placeholder="Filter containers, images, projects…" autocomplete="off"><kbd>/</kbd></div>
    <div class="seg" id="fseg"><button data-f="all" class="on">All <span id="c-all">0</span></button><button data-f="run">Running <span id="c-run">0</span></button><button data-f="stop">Stopped <span id="c-stop">0</span></button></div>
    <label class="toggle" id="lcomp"><input type="checkbox" id="fcomp"><span></span>Compose only</label>
    <label class="toggle" id="llive" title="Refresh CPU/memory every 5s and container status every 10s (remembered)"><input type="checkbox" id="flive"><span></span>Live stats</label>
    <button class="btn ghost hidden" id="pmlogs" title="Watch the logs of many PM2 processes together"></button>
    <button class="btn ghost hidden" id="pmusers" title="Choose which users' PM2 to show"></button>
    <button class="btn ghost" id="rescan"></button>
  </div>
  <div class="lwrap"><div id="rows"></div></div>
</section>

<section id="k8v" class="view hidden"></section>
<div id="k8bulk" class="hidden"></div><aside id="k8d" class="hidden"></aside>
<div id="scrim" class="hidden"></div>
<aside id="detail" class="hidden"></aside>
<div id="bulkbar" class="hidden"></div>
<div id="modal" class="hidden"><div class="box" id="mbox"></div></div>
<div id="modal2" class="hidden"><div class="box" id="mbox2"></div></div>
<div id="pal" class="hidden"><div class="palbox"><div class="search"><span id="palic"></span><input id="palq" placeholder="Search servers, containers, PM2 processes, ports (e.g. 6015)…" autocomplete="off"></div><div id="palres"></div>
  <div class="palfoot"><span><kbd>↑</kbd> <kbd>↓</kbd> navigate</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div></div></div>
<div id="termp" class="hidden"><div class="tpbox">
  <div class="tphead"><div id="ttabs"></div><span class="grow"></span>
    <button class="btn ghost sm hidden" id="trecon">Reconnect</button>
    <button class="btn ghost sm" id="tfiles" title="Browse / download files of this server">Files</button>
    <button class="btn ghost sm" id="tsudo" title="Become root on this server (asks your sudo password in the terminal)">sudo -i</button>
    <label class="toggle tauto" title="Selected text is copied to the clipboard automatically. Ctrl+Shift+C copies, Ctrl+Shift+V or right-click pastes."><input type="checkbox" id="tauto"><span></span>Copy on select</label>
    <label class="toggle tauto" title="Suggest commands from your history as you type (like zsh-autosuggestions). Press → or End to accept, Ctrl+→ for one word. Nothing is installed on the server."><input type="checkbox" id="tsugg"><span></span>Suggestions</label>
<span class="seg tsplit" id="tsplit" title="Split: see several terminals at once"><button data-sp="1" title="One terminal"><svg width="15" height="13" viewBox="0 0 15 13" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1" y="1" width="13" height="11" rx="1.5"/></svg></button><button data-sp="2" title="Two side by side"><svg width="15" height="13" viewBox="0 0 15 13" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1" y="1" width="13" height="11" rx="1.5"/><path d="M7.5 1v11"/></svg></button><button data-sp="2v" title="Two, one above the other"><svg width="15" height="13" viewBox="0 0 15 13" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1" y="1" width="13" height="11" rx="1.5"/><path d="M1 6.5h13"/></svg></button><button data-sp="4" title="Four (2 × 2)"><svg width="15" height="13" viewBox="0 0 15 13" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1" y="1" width="13" height="11" rx="1.5"/><path d="M7.5 1v11M1 6.5h13"/></svg></button></span>
    <button class="btn ghost sm" id="tnew" title="Another session on this server">+ New</button>
    <button class="btn ghost sm" id="tfull" title="Full screen">⤢</button>
    <button class="btn ghost sm" id="tmin" title="Hide — sessions keep running">Minimize</button></div>
  <div id="tbodies"></div></div></div>
<div id="toasts"></div>

<script>
const TOKEN="__TOKEN__",NOPTY=__NOPTY__;
try{if(!localStorage.getItem('adheera.migrated')){const ks=[];for(let i=0;i<localStorage.length;i++)ks.push(localStorage.key(i));   // renamed from dctl: keep tabs, shortcuts, history…
  ks.filter(k=>k&&k.startsWith('dctl.')).forEach(k=>{const n='adheera.'+k.slice(5);if(localStorage.getItem(n)===null)localStorage.setItem(n,localStorage.getItem(k))});localStorage.setItem('adheera.migrated','1')}}catch(_){}
const S={picked:new Set(),rpicked:new Set(),dtab:'containers',res:{},view:'home',fleet:[],containers:[],stats:{},sel:null,tab:'overview',file:null,orig:'',sha:'',tmp:null,cm:null,ta:null,
  logTimer:null,liveTimer:null,mode:'docker',pm2:{},page:(()=>{try{const p=localStorage.getItem('adheera.page');return p==='pm2'||p==='k8s'?p:'docker'}catch(_){return'docker'}})(),layout:null,layoutPage:null,known:[],gcol:{},fserver:'',filter:'all',collapsed:{},lastCheck:null,palI:0,palItems:[]};
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const OFF=['unreachable','no_access','error'];
const STATE={ok:'Online',sudo:'Online · sudo',need_password:'Locked',no_access:'No access',unreachable:'Offline',error:'Error',unknown:'Checking'};

// ---------- icons ----------
const P={k8s:'<path d="M12 2.5l8.5 4.1 2.1 9.2-5.9 7.4H7.3l-5.9-7.4 2.1-9.2z"/><circle cx="12" cy="12.5" r="2.6"/><path d="M12 6.5v3.4M12 15.1v3.4M6.6 10.2l3 1.2M14.4 13.6l3 1.2M17.4 10.2l-3 1.2M9.6 13.6l-3 1.2"/>',layers:'<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',link:'<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
 box:'<path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
 server:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
 play:'<path d="M7 4l13 8-13 8z" fill="currentColor"/>',stop:'<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
 restart:'<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',up:'<path d="M12 19V5M5 12l7-7 7 7"/>',
 download:'<path d="M12 3v12M6 11l6 6 6-6M4 21h16"/>',list:'<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
 edit:'<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',term:'<path d="M4 17l6-5-6-5M12 19h8"/>',
 globe:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',plus:'<path d="M12 5v14M5 12h14"/>',
 lock:'<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',x:'<path d="M18 6L6 18M6 6l12 12"/>',
 search:'<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',back:'<path d="M15 18l-6-6 6-6"/>',
 bolt:'<path d="M13 2L3 14h9l-1 8 10-12h-9z"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
 file:'<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
 logs:'<path d="M4 6h16M4 10h16M4 14h10M4 18h7"/>',code:'<path d="M16 18l6-6-6-6M8 6l-6 6 6 6"/>',
 cpu:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
 trash:'<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6"/>',check:'<path d="M20 6L9 17l-5-5"/>',alert:'<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
 copy:'<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',chev:'<path d="M9 18l6-6-6-6"/>',more:'<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>',
 disk:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
 folder:'<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
 plug:'<path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',send:'<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',cog:'<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',tagi:'<path d="M20.6 13.4L13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',shield:'<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/>',upload:'<path d="M12 16V4M6 9l6-6 6 6M4 21h16"/>',
};
const ic=(n,s=16)=>`<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${P[n]||''}</svg>`;
$('#kbtnic').innerHTML=ic('search',15);$('#sic').innerHTML=ic('search',15);$('#palic').innerHTML=ic('search',18);
$('#home').addEventListener('auxclick',e=>{const op=e.button===1&&e.target.closest('[data-open]');if(op&&!EMBED){e.preventDefault();wtOpen(op.dataset.open,S.page,false)}});
$('#topnewtab').innerHTML=ic('plus',15)+' Open in tab';$('#topnewtab').onclick=()=>{const n=S.fserver;if(n){wtOpen(n);if(S.view==='list')goHome()}};
$('#backhome').innerHTML=ic('back',18);$('#srvopt').innerHTML=ic('more',16);$('#srvopt').onclick=()=>S.fserver&&serverMenu(S.fserver);$('#rescan').innerHTML=ic('restart',15)+' Refresh';

// ---------- api / ui primitives ----------
const DANGER=__DANGER__;
let LOCKUI=false,LOCKHIT=false,LOCKCFG={enabled:false,idle:10},lastAct=Date.now();
async function raw(path,data){
  const r=await fetch(path,{method:'POST',headers:{'X-Adheera':TOKEN,'Content-Type':'application/json'},body:JSON.stringify(data||{})});
  if(!r.ok) throw new Error('HTTP '+r.status+' — restart adheera-ui and reload this page');
  const j=await r.json();
  if(j.ok===false&&j.locked){showLock();throw new Error('Adheera is locked')}
  return j;
}
async function api(path,data){
  const j=await raw(path,data);
  if(j.need_sudo){ if(await askSudo(j.need_sudo)) return api(path,data); throw new Error('sudo password needed for '+j.need_sudo); }
  if(j.danger){ if(await dangerConfirm(j.danger)) return api(path,{...data,danger_ok:true});
    throw new Error('Cancelled — the dangerous command was not run'); }
  if(j.protected){ if(await protectConfirm(j.protected,j.what))
      return api(path,{...data,confirm_server:[data&&data.confirm_server,j.protected].filter(Boolean).join(',')});
    throw new Error(`Cancelled — ${j.protected} is a protected server`); }
  if(!j.ok) throw new Error(j.error);
  return j;
}
function toast(msg,type='info',ms=3800){
  if(LOCKUI||(EMBED&&LOCKHIT))return;
  const t=document.createElement('div');t.className='toast '+type;
  t.innerHTML=ic(type==='ok'?'check':type==='bad'?'alert':'info',16)+`<div>${msg}</div>`;
  t.querySelector('svg').style.color=type==='ok'?'var(--ok)':type==='bad'?'var(--bad)':'var(--at)';
  $('#toasts').appendChild(t);setTimeout(()=>{t.classList.add('out');setTimeout(()=>t.remove(),260)},ms);
}
function modal(h,wide){const mb=$('#mbox');mb.ondragenter=mb.ondragover=mb.ondragleave=mb.ondrop=null;$('#mbox').className='box'+(wide===true?' wide':wide?' '+wide:'');$('#mbox').innerHTML=h;$('#modal').classList.remove('hidden')}
function closeModal(){$('#modal').classList.add('hidden');if(S.homeDirty&&S.view==='home'){S.homeDirty=false;renderHome(true)}}
function confirmBox(msg,ok='Confirm',danger){return new Promise(res=>{
  modal(`<h3>${ic(danger?'alert':'info',20)} Are you sure?</h3><p>${msg}</p><div class="row end"><button class="btn ghost" id="mno">Cancel</button><button class="btn ${danger?'danger':'primary'}" id="myes">${esc(ok)}</button></div>`);
  $('#mno').onclick=()=>{closeModal();res(false)};$('#myes').onclick=()=>{closeModal();res(true)};$('#myes').focus();
})}
// second layer above the main window, so a question never replaces what is open (editor, files, …)
function dlg2(h){$('#mbox2').className='box wide';$('#mbox2').innerHTML=h;$('#modal2').classList.remove('hidden')}
function closeDlg2(){$('#modal2').classList.add('hidden');$('#mbox2').innerHTML=''}
function confirm2(msg,ok='Confirm'){return new Promise(res=>{   // like confirmBox, but on top of an open window (editor, files…)
  dlg2(`<h3>${ic('info',20)} Are you sure?</h3><p>${msg}</p><div class="row end"><button class="btn ghost" id="c2no">Cancel</button><button class="btn primary" id="c2yes">${esc(ok)}</button></div>`);
  $('#c2no').onclick=()=>{closeDlg2();res(false)};$('#c2yes').onclick=()=>{closeDlg2();res(true)};$('#c2yes').focus()})}
function dangerIn(text,sql){const why=[],cands=[text];let m;const re=/[$#>%]\s+/g;while((m=re.exec(text)))cands.push(text.slice(m.index+m[0].length));
  for(const [p,w] of [...DANGER.sh,...(sql?DANGER.sql:[])]){let r;try{r=new RegExp(p,'im')}catch(_){continue}if(!why.includes(w)&&cands.some(c=>r.test(c)))why.push(w)}return why}
function dangerConfirm(reasons,term){return new Promise(res=>{
  dlg2(`<h3 style="color:var(--bad)">${ic('alert',20)} Dangerous command</h3>
   <p style="margin:4px 0 8px">This ${term?'line':'command'} can do damage that can't be undone:</p>
   <ul style="margin:0 0 10px;padding-left:20px">${reasons.map(r=>`<li><b>${esc(r)}</b></li>`).join('')}</ul>
   <div class="form"><label>Type <code>yes</code> to run it anyway</label><input id="d2in" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn danger" id="d2yes" disabled>${ic('alert',14)} Run it</button></div>`);
  $('#d2in').oninput=()=>{$('#d2yes').disabled=$('#d2in').value.trim().toLowerCase()!=='yes'};
  $('#d2in').onkeydown=e=>{if(e.key==='Enter'&&!$('#d2yes').disabled)$('#d2yes').click();if(e.key==='Escape')$('#d2no').click()};
  $('#d2no').onclick=()=>{closeDlg2();res(false)};$('#d2yes').onclick=()=>{closeDlg2();res(true)};setTimeout(()=>$('#d2in').focus(),30)})}
function termLine(term){const b=term.buffer.active;let y=b.baseY+b.cursorY,l=b.getLine(y);while(l&&l.isWrapped&&y>0){y--;l=b.getLine(y)}
  let s='';for(let k=y;;k++){const ln=b.getLine(k);if(!ln||(k>y&&!ln.isWrapped))break;s+=ln.translateToString(true)}return s}
function protectConfirm(server,what){return new Promise(res=>{
  dlg2(`<h3>${ic('shield',20)} ${esc(server)} is protected</h3>
   <p>You are about to <b>${esc(what||'make a change')}</b> on a protected server.</p>
   <div class="form"><label>Type the server name <code>${esc(server)}</code> to continue</label><input id="d2in" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn danger" id="d2yes" disabled>${ic('shield',14)} Continue</button></div>`);
  $('#d2in').oninput=()=>{$('#d2yes').disabled=$('#d2in').value.trim()!==server};
  $('#d2in').onkeydown=e=>{if(e.key==='Enter'&&!$('#d2yes').disabled)$('#d2yes').click()};
  $('#d2no').onclick=()=>{closeDlg2();res(false)};$('#d2yes').onclick=()=>{closeDlg2();res(true)};setTimeout(()=>$('#d2in').focus(),30)})}
function choose2(title,html,btns){return new Promise(res=>{   // btns: [[key,label,cls]]
  dlg2(`<h3>${title}</h3>${html}<div class="row end" style="margin-top:12px;flex-wrap:wrap"><button class="btn ghost" id="d2no">Cancel</button>${btns.map(([k,l,c])=>`<button class="btn ${c||''}" data-d2="${k}">${l}</button>`).join('')}</div>`);
  $('#d2no').onclick=()=>{closeDlg2();res(null)};$$('#mbox2 [data-d2]').forEach(b=>b.onclick=()=>{closeDlg2();res(b.dataset.d2)})})}
function askSudo(server){return new Promise(res=>{
  dlg2(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('lock',18)}</span> Unlock ${esc(server)}</h3>
  <p>Your user needs <b>sudo</b> on this server for Docker / compose files. The password stays only in Adheera's memory — never written to disk.</p>
  <div class="form"><input type="password" id="d2pw" placeholder="sudo password"></div><div id="d2err" class="err" style="margin-top:8px"></div>
  <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${ic('lock',14)} Unlock</button></div>`);
  const go=async()=>{$('#d2yes').disabled=true;$('#d2err').innerHTML='<span class="spin"></span>';
    try{const j=await raw('/api/sudo',{server,password:$('#d2pw').value});if(!j.ok){$('#d2err').textContent=j.error;$('#d2yes').disabled=false;return}
      closeDlg2();toast(`${esc(server)} unlocked`,'ok');res(true)}catch(e){$('#d2err').textContent=e.message;$('#d2yes').disabled=false}};
  $('#d2yes').onclick=go;$('#d2pw').onkeydown=e=>{if(e.key==='Enter')go()};$('#d2no').onclick=()=>{closeDlg2();res(false)};
  setTimeout(()=>$('#d2pw').focus(),30);
})}
async function busy(btn,fn){const t=btn?.innerHTML;if(btn){btn.disabled=true;btn.innerHTML='<span class="spin"></span> '+(btn.textContent.trim()||'')}
  try{return await fn()}finally{if(btn&&btn.isConnected){btn.disabled=false;btn.innerHTML=t}}}
const clamp=p=>Math.max(0,Math.min(100,Math.round(p||0)));
const pcol=p=>p>=85?'var(--bad)':p>=65?'var(--warn)':'var(--ok)';
const pgrad=p=>p>=85?'linear-gradient(90deg,#ff4d6d,#ff7d93)':p>=65?'linear-gradient(90deg,#ff9f1a,#ffc94d)':'linear-gradient(90deg,#16c88c,#22e3a1)';
function ring(p,label){p=clamp(p);const r=26,c=+(2*Math.PI*r).toFixed(1);
  return `<div class="ring"><svg viewBox="0 0 64 64"><circle cx="32" cy="32" r="${r}" class="trk"/><circle cx="32" cy="32" r="${r}" class="val" style="color:${pcol(p)};stroke:${pcol(p)};--c0:${c};stroke-dasharray:${c};stroke-dashoffset:${(c*(1-p/100)).toFixed(1)}"/></svg><b>${p}<small>%</small></b><span>${label}</span></div>`}
function fmtUp(s){if(!s)return'';const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return d?`${d}d ${h}h`:h?`${h}h ${m}m`:`${m}m`}
function countUp(root){(root||document).querySelectorAll('[data-to]').forEach(el=>{const to=+el.dataset.to,t0=performance.now(),dur=900;
  const f=t=>{const k=Math.min(1,(t-t0)/dur),e=1-Math.pow(1-k,3);el.textContent=Math.round(to*e);if(k<1)requestAnimationFrame(f)};requestAnimationFrame(f)})}
function cpuPct(m){return m&&m.nproc&&m.load!=null?m.load/m.nproc*100:null}
function counts(s){const m=s.m||{};if(m.all!=null)return{run:m.run,all:m.all};
  const cs=S.containers.filter(c=>c.server===s.name);return cs.length?{run:cs.filter(c=>c.running).length,all:cs.length}:null}

// ---------- views / nav ----------
function setView(v){const was=S.view;S.view=v;if(v!=='home'&&S.sel){S.sel=null}setTimeout(selBar);$('#home').classList.toggle('hidden',v!=='home');$('#listv').classList.toggle('hidden',v!=='list');
  $('#k8v').classList.toggle('hidden',v!=='k8s');if(was==='k8s'&&v!=='k8s'&&window.k8Leave)k8Leave();
  if(v!=='list')stopLive();renderCrumb();renderBulk()}
function renderCrumb(){$('#crumb').innerHTML=S.view==='list'?`<span class="dim">/</span><a id="cr-home">${PGT[S.page]} servers</a><span class="dim">/</span><b>${esc(S.fserver||'All servers')}</b>`:'';
  $('#cr-home')&&($('#cr-home').onclick=goHome)}
async function goHome(){if(!await closeDetail())return;if(S.view==='k8s'&&window.k8CloseD&&!await k8CloseD())return;loadHome()}
$('#logo').onclick=()=>{if(!EMBED&&WT.cur)return wtShow(null);goHome()};$('#backhome').onclick=goHome;

// ---------- server tabs: each tab is this same app in an iframe, opened on one server ----------
const EMBED=new URLSearchParams(location.search).get('embed')==='1';
// ---------- interactive background: drifting particles that the mouse pulls into an orbit; a click sends a ripple ----------
// Runs only in the main window; server tabs (iframes) forward their mouse here. Pauses when hidden, slows down when idle.
const FX=EMBED?null:(()=>{
  const cv=$('#fx'),bg=document.querySelector('.bg'),cx=cv&&cv.getContext('2d');
  let COLS=['124,92,255','79,139,255','0,212,255','0,212,255','255,61,154'];
  function recolor(){const cs=getComputedStyle(document.documentElement),g=k=>cs.getPropertyValue(k).trim().replace(/\s/g,'');
    const a=g('--a1rgb'),m=g('--amid'),b=g('--a2rgb');if(a&&m&&b){COLS=[a,m,b,b,'255,61,154'];for(const arr of [P,ST,BB,FF,FL,GX])for(const p of arr)p.c=rc();SPR={};if(mode==='flow')cx.clearRect(0,0,W,H)}}
  const rc=()=>COLS[Math.random()*COLS.length|0];
  const MODES=['network','stars','bubbles','aurora','fireflies','flow','galaxy','solar','planet'];
  let mode=(()=>{try{const v=localStorage.getItem('adheera.fxs');return MODES.includes(v)?v:'network'}catch(_){return 'network'}})();
  let FDT=1,ST=[],BB=[],FF=[],FL=[],GX=[],SS=[],CM=[],PA={},SPR={},warp=0,spin=0,ox=0,oy=0,wt=0,tick=0;
  const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  let on=(()=>{try{return localStorage.getItem('adheera.fx')!=='0'}catch(_){return true}})();
  let W=0,H=0,dpr=1,P=[],R=[],raf=0,last=0,idle=0,odd=false;
  const m={x:-999,y:-999,tx:-999,ty:-999,in:false,t:0};
  function size(){dpr=Math.min(devicePixelRatio||1,mode==='planet'?2:1.5);W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;cx.setTransform(dpr,0,0,dpr,0,0);
    init();if(!raf)draw(performance.now(),true)}
  function init(){
    if(mode==='network'){const n=Math.max(40,Math.min(150,Math.round(W*H/12000)));
      while(P.length<n){const a=Math.random()*6.283,v=.08+Math.random()*.22;
        P.push({x:Math.random()*W,y:Math.random()*H,vx:0,vy:0,bx:Math.cos(a)*v,by:Math.sin(a)*v,r:.7+Math.random()*1.6,c:rc(),tw:Math.random()*6.283})}
      P.length=n}
    else if(mode==='stars'){const n=Math.round(Math.max(160,Math.min(450,W*H/4500)));ox=W/2;oy=H/2;
      while(ST.length<n)ST.push(star(true));ST.length=n}
    else if(mode==='bubbles'){const n=Math.round(Math.max(18,Math.min(60,W*H/28000)));BB=BB.filter(b=>!b.pop);
      while(BB.length<n)BB.push(bub(true));BB.length=n}
    else if(mode==='fireflies'){const n=Math.round(Math.max(30,Math.min(80,W*H/18000)));while(FF.length<n)FF.push(fly());FF.length=n}
    else if(mode==='flow'){const n=Math.round(Math.max(250,Math.min(700,W*H/2200)));while(FL.length<n)FL.push(flp());FL.length=n;cx.clearRect(0,0,W,H)}
    else if(mode==='galaxy'){const n=Math.round(Math.max(1200,Math.min(2600,W*H/450)));ox=W/2;oy=H/2;while(GX.length<n)GX.push(gstar());GX.length=n}
    if(mode==='solar'||mode==='planet'){const n=Math.round(Math.max(120,Math.min(380,W*H/5000)));SS=[];for(let i=0;i<n;i++)SS.push({x:Math.random()*W,y:Math.random()*H,r:Math.random()<.08?1.6:Math.random()*1.1+.3,tw:Math.random()*6.283,f:.02+Math.random()*.04,d:Math.random()});
      ox=W/2;oy=H/2;CM=[];if(mode==='planet'){JS=[];NEB=null}if(mode==='solar'&&!PL[0].a)PL.forEach((p,i)=>p.a=Math.random()*6.283)}}
  // ---- network: drifting points joined by lines, swirling around the mouse
  function netStep(dt){const RA=260,mx=m.x,my=m.y,near=m.in;
    for(const p of P){
      if(near){const dx=mx-p.x,dy=my-p.y,d=Math.hypot(dx,dy)||1;
        if(d<RA){const f=(1-d/RA);
          const pull=d<46?-.9:.55;                                  // pulled in, but kept off the cursor itself
          p.vx+=(dx/d*pull - dy/d*.75)*f*.09*dt;p.vy+=(dy/d*pull + dx/d*.75)*f*.09*dt}}   // + a sideways push = a swirl
      for(const r of R){const dx=p.x-r.x,dy=p.y-r.y,d=Math.hypot(dx,dy)||1,w=Math.abs(d-r.rad);
        if(w<40){const f=(1-w/40)*r.a*.8*dt;p.vx+=dx/d*f;p.vy+=dy/d*f}}
      p.vx*=Math.pow(.955,dt);p.vy*=Math.pow(.955,dt);
      p.x+=(p.vx+p.bx)*dt;p.y+=(p.vy+p.by)*dt;p.tw+=.03*dt;
      if(p.x<-20)p.x=W+20;else if(p.x>W+20)p.x=-20;if(p.y<-20)p.y=H+20;else if(p.y>H+20)p.y=-20}}
  function netRender(){const L=118,L2=L*L,mx=m.x,my=m.y,near=m.in;
    cx.lineWidth=1;
    for(let i=0;i<P.length;i++){const a=P[i];
      for(let j=i+1;j<P.length;j++){const b=P[j],dx=a.x-b.x,dy=a.y-b.y,d2=dx*dx+dy*dy;if(d2>L2)continue;
        let al=(1-Math.sqrt(d2)/L)*.16;
        if(near){const md=Math.hypot((a.x+b.x)/2-mx,(a.y+b.y)/2-my);if(md<220)al+= (1-md/220)*.32}
        cx.strokeStyle=`rgba(${a.c},${al.toFixed(3)})`;cx.beginPath();cx.moveTo(a.x,a.y);cx.lineTo(b.x,b.y);cx.stroke()}}
    if(near)for(const p of P){const d=Math.hypot(p.x-mx,p.y-my);if(d<200){
      cx.strokeStyle=`rgba(${p.c},${((1-d/200)*.6).toFixed(3)})`;cx.beginPath();cx.moveTo(p.x,p.y);cx.lineTo(mx,my);cx.stroke()}}
    for(const p of P){const tw=.55+.45*Math.sin(p.tw),boost=near?Math.max(0,1-Math.hypot(p.x-mx,p.y-my)/200):0;
      cx.fillStyle=`rgba(${p.c},${(.06+.1*boost)*tw+.03})`;cx.beginPath();cx.arc(p.x,p.y,p.r*4+boost*3,0,6.283);cx.fill();
      cx.fillStyle=`rgba(${p.c},${Math.min(1,.45*tw+.25+boost*.5).toFixed(3)})`;cx.beginPath();cx.arc(p.x,p.y,p.r+boost*.8,0,6.283);cx.fill()}}
  // ---- stars: flying through a starfield; the mouse steers, a click is a short warp
  function star(any){return{x:(Math.random()-.5)*W*2.4,y:(Math.random()-.5)*H*2.4,z:any?1+Math.random()*W:W,pz:0,c:rc()}}
  function starStep(dt){ox+=((m.in?W/2-(m.x-W/2)*.35:W/2)-ox)*.04*dt;oy+=((m.in?H/2-(m.y-H/2)*.35:H/2)-oy)*.04*dt;
    const sp=(1.6+warp*26)*dt;for(const s of ST){s.pz=s.z;s.z-=sp;if(s.z<1){Object.assign(s,star(false));s.pz=s.z}}warp*=Math.pow(.94,dt)}
  function starRender(){const k=W*.5;cx.lineCap='round';
    for(const s of ST){const x=ox+s.x/s.z*k,y=oy+s.y/s.z*k;if(x<-50||x>W+50||y<-50||y>H+50)continue;
      const px=ox+s.x/s.pz*k,py=oy+s.y/s.pz*k,f=1-s.z/W,a=Math.min(1,.3+f*1.1);
      cx.strokeStyle=`rgba(${s.c},${(a*.75).toFixed(3)})`;cx.lineWidth=.6+f*2.4;cx.beginPath();cx.moveTo(px,py);cx.lineTo(x,y);cx.stroke();
      cx.fillStyle=`rgba(${s.c},${a.toFixed(3)})`;cx.beginPath();cx.arc(x,y,.6+f*1.6,0,6.283);cx.fill();
      if(f>.55){cx.fillStyle=`rgba(${s.c},${((f-.55)*.3).toFixed(3)})`;cx.beginPath();cx.arc(x,y,f*6,0,6.283);cx.fill()}}}
  // ---- bubbles: soft bubbles rising; the mouse pushes them away, a click blows a few small ones
  function bub(any,x,y){const r=6+Math.random()**2*44;return{x:x??Math.random()*W,y:y??(any?Math.random()*H:H+r+Math.random()*60),r,vx:0,vy:0,
    sp:.18+Math.random()*.3+(r<14?.25:0),ph:Math.random()*6.283,c:rc()}}
  function bubStep(dt){const mx=m.x,my=m.y;
    for(const b of BB){b.ph+=.015*dt;
      if(m.in){const dx=b.x-mx,dy=b.y-my,d=Math.hypot(dx,dy)||1,RA=b.r+150;if(d<RA){const f=(1-d/RA)*.35*dt;b.vx+=dx/d*f;b.vy+=dy/d*f}}
      b.vx*=Math.pow(.95,dt);b.vy*=Math.pow(.95,dt);b.x+=(b.vx+Math.sin(b.ph)*.3)*dt;b.y+=(b.vy-b.sp)*dt;
      if(b.x<-b.r-20)b.x=W+b.r;else if(b.x>W+b.r+20)b.x=-b.r}
    BB=BB.filter(b=>{if(b.y>-b.r-20)return true;if(b.pop)return false;Object.assign(b,bub(false));return true})}
  function bubRender(){for(const b of BB){const near=m.in?Math.max(0,1-Math.hypot(b.x-m.x,b.y-m.y)/(b.r+160)):0;
    const g=cx.createRadialGradient(b.x-b.r*.35,b.y-b.r*.35,b.r*.05,b.x,b.y,b.r);
    g.addColorStop(0,`rgba(${b.c},${(.22+near*.2).toFixed(3)})`);g.addColorStop(.7,`rgba(${b.c},${(.07+near*.08).toFixed(3)})`);g.addColorStop(1,`rgba(${b.c},0)`);
    cx.fillStyle=g;cx.beginPath();cx.arc(b.x,b.y,b.r,0,6.283);cx.fill();
    cx.strokeStyle=`rgba(${b.c},${(.22+near*.35).toFixed(3)})`;cx.lineWidth=1;cx.beginPath();cx.arc(b.x,b.y,b.r,0,6.283);cx.stroke();
    cx.fillStyle=`rgba(255,255,255,${(.12+near*.2).toFixed(3)})`;cx.beginPath();cx.arc(b.x-b.r*.4,b.y-b.r*.4,Math.max(1,b.r*.14),0,6.283);cx.fill()}}
  // ---- aurora: glowing curtains of light that sway; they bend towards the mouse and light up under it
  function auroraRender(){const st=8;
    for(let k=0;k<3;k++){const c=COLS[[0,2,1][k]],base=H*(.28+k*.16),amp=38+k*14,pts=[];
      for(let x=-st;x<=W+st;x+=st){let y=base+Math.sin(x*.0019+wt*(.55+k*.18)+k*2.1)*amp+Math.sin(x*.0047-wt*.8+k)*amp*.45;
        if(m.in){const dx=x-m.x;y+=(Math.max(base-160,Math.min(base+160,m.y))-y)*.35*Math.exp(-dx*dx/45000)}
        for(const r of R){const w=Math.abs(Math.hypot(x-r.x,y-r.y)-r.rad);if(w<60)y-=(1-w/60)*r.a*26}
        const near=m.in?Math.max(0,1-Math.hypot(x-m.x,(y-m.y)*.6)/260):0;
        const h=70+(Math.sin(x*.006+wt*1.3+k*4)*.5+.5)*(Math.sin(x*.0023-wt*.5+k)*.5+.5)*170+k*18+near*70;
        pts.push([x,y,h,near])}
      const g=cx.createLinearGradient(0,base-amp-260,0,base+amp+14);
      g.addColorStop(0,`rgba(${c},0)`);g.addColorStop(.5,`rgba(${c},.08)`);g.addColorStop(.88,`rgba(${c},.26)`);g.addColorStop(1,`rgba(${c},0)`);
      cx.fillStyle=g;cx.beginPath();pts.forEach(([x,y,h],i)=>i?cx.lineTo(x,y-h):cx.moveTo(x,y-h));
      for(let i=pts.length-1;i>=0;i--)cx.lineTo(pts[i][0],pts[i][1]+8);cx.closePath();cx.fill();
      cx.strokeStyle=g;cx.lineWidth=1.2;                         // fine vertical rays for the curtain texture
      for(let i=0;i<pts.length;i++){const [x,y,h,near]=pts[i],f=.5+.5*Math.sin(i*1.7+wt*2.2+k*3);
        cx.globalAlpha=Math.min(.9,.25+f*.45+near*.4);cx.beginPath();cx.moveTo(x+(f-.5)*4,y-h*(.55+f*.45));cx.lineTo(x,y+4);cx.stroke()}
      cx.globalAlpha=1;cx.beginPath();pts.forEach(([x,y],i)=>i?cx.lineTo(x,y):cx.moveTo(x,y));cx.strokeStyle=`rgba(${c},.32)`;cx.lineWidth=1.5;cx.stroke()}}
  // ---- fireflies: soft glowing dots that wander and blink; they gather around the mouse, a click scatters them
  function sprite(c){if(SPR[c])return SPR[c];const o=document.createElement('canvas');o.width=o.height=64;const g2=o.getContext('2d'),gr=g2.createRadialGradient(32,32,0,32,32,32);
    gr.addColorStop(0,`rgba(255,255,255,.95)`);gr.addColorStop(.12,`rgba(${c},.9)`);gr.addColorStop(.4,`rgba(${c},.25)`);gr.addColorStop(1,`rgba(${c},0)`);g2.fillStyle=gr;g2.fillRect(0,0,64,64);return SPR[c]=o}
  function fly(){return{x:Math.random()*W,y:Math.random()*H,vx:0,vy:0,a:Math.random()*6.283,s:.25+Math.random()*.45,ph:Math.random()*6.283,f:.02+Math.random()*.03,r:5+Math.random()*9,c:Math.random()<.35?'255,206,92':rc()}}
  function flyStep(dt){for(const p of FF){p.a+=(Math.random()-.5)*.25*dt;p.ph+=p.f*dt;
      let ax=Math.cos(p.a)*p.s*.06,ay=Math.sin(p.a)*p.s*.06;
      if(m.in){const dx=m.x-p.x,dy=m.y-p.y,d=Math.hypot(dx,dy)||1;if(d<320){const f=(1-d/320);ax+=(dx/d*(d<70?-.6:.35)-dy/d*.5)*f*.05;ay+=(dy/d*(d<70?-.6:.35)+dx/d*.5)*f*.05}}
      for(const r of R){const dx=p.x-r.x,dy=p.y-r.y,d=Math.hypot(dx,dy)||1;if(Math.abs(d-r.rad)<50){ax+=dx/d*r.a*.5;ay+=dy/d*r.a*.5}}
      p.vx=(p.vx+ax*dt)*Math.pow(.96,dt);p.vy=(p.vy+ay*dt)*Math.pow(.96,dt);p.x+=(p.vx+Math.cos(p.a)*p.s*.4)*dt;p.y+=(p.vy+Math.sin(p.a)*p.s*.4)*dt;
      if(p.x<-30)p.x=W+30;else if(p.x>W+30)p.x=-30;if(p.y<-30)p.y=H+30;else if(p.y>H+30)p.y=-30}}
  function flyRender(){for(const p of FF){const b=Math.pow(.5+.5*Math.sin(p.ph),2),near=m.in?Math.max(0,1-Math.hypot(p.x-m.x,p.y-m.y)/260):0,
      sz=p.r*(1.4+b*1.6+near*1.2);cx.globalAlpha=Math.min(1,.15+b*.75+near*.3);cx.drawImage(sprite(p.c),p.x-sz,p.y-sz,sz*2,sz*2)}cx.globalAlpha=1}
  // ---- flow: thousands of fine trails following an invisible current; the current swirls around the mouse
  function flp(x,y){return{x:x??Math.random()*W,y:y??Math.random()*H,px:0,py:0,life:60+Math.random()*240,v:.8+Math.random()*1.2,c:rc()}}
  function flowStep(dt){for(const p of FL){p.px=p.x;p.py=p.y;
      let a=Math.sin(p.x*.0024+wt*.35)*Math.cos(p.y*.0029-wt*.25)*2.4+Math.sin((p.x+p.y)*.0011+wt*.2)*1.4;
      let vx=Math.cos(a)*p.v,vy=Math.sin(a)*p.v;
      if(m.in){const dx=p.x-m.x,dy=p.y-m.y,d=Math.hypot(dx,dy)||1;if(d<260){const f=(1-d/260)*2.2;vx+=(-dy/d)*f-dx/d*f*.25;vy+=(dx/d)*f-dy/d*f*.25}}
      p.x+=vx*dt;p.y+=vy*dt;p.life-=dt;
      if(p.life<0||p.x<-5||p.x>W+5||p.y<-5||p.y>H+5){Object.assign(p,flp());p.px=p.x;p.py=p.y}}}
  function flowRender(){cx.globalCompositeOperation='destination-out';cx.fillStyle='rgba(0,0,0,.075)';cx.fillRect(0,0,W,H);cx.globalCompositeOperation='source-over';
    cx.lineWidth=1.1;cx.lineCap='round';const by={};for(const p of FL)(by[p.c]=by[p.c]||[]).push(p);
    for(const c in by){cx.strokeStyle=`rgba(${c},.55)`;cx.beginPath();for(const p of by[c]){cx.moveTo(p.px,p.py);cx.lineTo(p.x,p.y)}cx.stroke()}}
  // ---- galaxy: a slowly turning spiral galaxy; its centre drifts towards the mouse, a click gives it a spin
  function gstar(){const arm=Math.random()*2|0,r=Math.pow(Math.random(),1.35),sc=(Math.random()-.5)*(.75-.45*r)+(Math.random()-.5)*.25;
    return{r,a:arm*Math.PI+r*5.6+sc*1.9,z:Math.random(),c:r<.14?'255,236,205':rc(),s:Math.random()<.04?3:Math.random()<.3?1.6:1}}
  function galStep(dt){ox+=((m.in?W/2+(m.x-W/2)*.3:W/2)-ox)*.03*dt;oy+=((m.in?H/2+(m.y-H/2)*.3:H/2)-oy)*.03*dt;wt+=spin*.03*dt;spin*=Math.pow(.96,dt)}
  function galRender(){const Rm=Math.min(W,H)*.68,t=wt*.6,tilt=.5,rot=-.35;
    const g=cx.createRadialGradient(ox,oy,0,ox,oy,Rm*.45);g.addColorStop(0,`rgba(255,240,222,.35)`);g.addColorStop(.18,`rgba(${COLS[1]},.16)`);g.addColorStop(.6,`rgba(${COLS[0]},.05)`);g.addColorStop(1,`rgba(${COLS[0]},0)`);
    cx.fillStyle=g;cx.beginPath();cx.ellipse(ox,oy,Rm*.45,Rm*.45*tilt,rot,0,6.283);cx.fill();
    const ca=Math.cos(rot),sa=Math.sin(rot),big=[];
    for(const p of GX){const ang=p.a+t*(1.7-p.r*1.15),x0=Math.cos(ang)*p.r*Rm,y0=Math.sin(ang)*p.r*Rm*tilt,x=ox+x0*ca-y0*sa,y=oy+x0*sa+y0*ca;
      if(x<-6||x>W+6||y<-6||y>H+6)continue;
      if(p.s>2){big.push(p,x,y);continue}
      cx.fillStyle=`rgba(${p.c},${(.3+p.z*.65).toFixed(2)})`;cx.fillRect(x,y,p.s*1.2,p.s*1.2)}
    for(let i=0;i<big.length;i+=3){const p=big[i],sz=4+p.z*6;cx.globalAlpha=.55+p.z*.45;cx.drawImage(sprite(p.c),big[i+1]-sz,big[i+2]-sz,sz*2,sz*2)}cx.globalAlpha=1}
  // ---- shared for the space styles: twinkling stars with parallax, comets / shooting stars
  function spaceStars(par){for(const s of SS){s.tw+=s.f;const x=s.x-(m.in?(m.x-W/2)*par*s.d:0),y=s.y-(m.in?(m.y-H/2)*par*s.d:0),a=.25+.55*(.5+.5*Math.sin(s.tw));
      cx.fillStyle=`rgba(${s.r>1.4?'255,236,200':'220,228,255'},${a.toFixed(2)})`;cx.fillRect(x,y,s.r,s.r)}}
  function comet(x,y,ang){const a=ang??(Math.PI*.15+Math.random()*Math.PI*.2),v=9+Math.random()*6;CM.push({x,y,vx:Math.cos(a)*v,vy:Math.sin(a)*v,life:1})}
  function comets(dt){for(const c of CM){c.x+=c.vx*dt;c.y+=c.vy*dt;c.life-=.012*dt;
      const g=cx.createLinearGradient(c.x,c.y,c.x-c.vx*9,c.y-c.vy*9);g.addColorStop(0,`rgba(255,255,255,${(c.life*.95).toFixed(2)})`);g.addColorStop(.3,`rgba(${COLS[2]},${(c.life*.45).toFixed(2)})`);g.addColorStop(1,`rgba(${COLS[0]},0)`);
      cx.strokeStyle=g;cx.lineWidth=2;cx.lineCap='round';cx.beginPath();cx.moveTo(c.x,c.y);cx.lineTo(c.x-c.vx*9,c.y-c.vy*9);cx.stroke();
      cx.fillStyle=`rgba(255,255,255,${c.life.toFixed(2)})`;cx.beginPath();cx.arc(c.x,c.y,1.8,0,6.283);cx.fill()}
    CM=CM.filter(c=>c.life>0&&c.x>-200&&c.x<W+200&&c.y>-200&&c.y<H+200);
    if(Math.random()<.004*dt&&CM.length<3)comet(Math.random()*W*.7,-20)}
  function sphere(x,y,r,col,lx,ly,dark){const g=cx.createRadialGradient(x+lx*r*.45,y+ly*r*.45,r*.08,x,y,r);
    g.addColorStop(0,`rgba(255,255,255,.55)`);g.addColorStop(.18,col);g.addColorStop(.75,col);g.addColorStop(1,`rgba(0,0,0,${dark??.75})`);
    cx.fillStyle=g;cx.beginPath();cx.arc(x,y,r,0,6.283);cx.fill()}
  // ---- solar system: the sun and eight planets on tilted orbits; hover a planet for its name, a click sends a comet
  const PL=[{n:'Mercury',r:.11,s:3,c:'#a7a39d',sp:2.4},{n:'Venus',r:.16,s:5,c:'#e7c47c',sp:1.6},{n:'Earth',r:.22,s:5.6,c:'#4a8ee6',sp:1.25,moon:1},
    {n:'Mars',r:.28,s:4.2,c:'#d2643d',sp:1},{n:'Jupiter',r:.39,s:12,c:'#d8a270',sp:.55,bands:1},{n:'Saturn',r:.5,s:10,c:'#e2c88e',sp:.42,ring:1},
    {n:'Uranus',r:.6,s:7,c:'#8bd6dd',sp:.3,ring:2},{n:'Neptune',r:.69,s:7,c:'#4c6fe2',sp:.24}];
  function solarRender(dt){spaceStars(.012);const tilt=.36,Rx=Math.min(W*.68,H*1.55);
    ox+=((m.in?W/2-(m.x-W/2)*.06:W/2)-ox)*.03*dt;oy+=((m.in?H*.52-(m.y-H/2)*.06:H*.52)-oy)*.03*dt;
    cx.lineWidth=1;for(const p of PL){cx.strokeStyle=`rgba(${COLS[1]},.10)`;cx.beginPath();cx.ellipse(ox,oy,p.r*Rx,p.r*Rx*tilt,0,0,6.283);cx.stroke()}
    const pos=PL.map(p=>{p.a+=.0016*p.sp*dt*(1+spin*6);const x=ox+Math.cos(p.a)*p.r*Rx,y=oy+Math.sin(p.a)*p.r*Rx*tilt,z=Math.sin(p.a);return{p,x,y,z,s:p.s*1.55*(Math.min(W,H)/850)*(.8+.3*(z+1)/2)}});
    spin*=Math.pow(.97,dt);
    const drawP=o=>{const {p,x,y,s}=o,dx=ox-x,dy=oy-y,dl=Math.hypot(dx,dy)||1,lx=dx/dl,ly=dy/dl;
      if(p.ring){cx.strokeStyle=p.ring===1?'rgba(226,200,142,.55)':'rgba(160,220,230,.4)';cx.lineWidth=p.ring===1?s*.35:1.2;cx.beginPath();cx.ellipse(x,y,s*2.1,s*2.1*.32,-.35,Math.PI,2*Math.PI);cx.stroke()}
      sphere(x,y,s,p.c,lx,ly);
      if(p.bands){cx.save();cx.beginPath();cx.arc(x,y,s,0,6.283);cx.clip();for(let i=-3;i<=3;i++){cx.fillStyle=i%2?'rgba(120,70,40,.28)':'rgba(255,240,220,.12)';cx.fillRect(x-s,y+i*s*.26-s*.08,s*2,s*.16)}cx.restore()}
      if(p.ring){cx.strokeStyle=p.ring===1?'rgba(240,220,170,.75)':'rgba(170,230,240,.55)';cx.lineWidth=p.ring===1?s*.35:1.2;cx.beginPath();cx.ellipse(x,y,s*2.1,s*2.1*.32,-.35,0,Math.PI);cx.stroke()}
      if(p.moon){const ma=p.a*12,mx=x+Math.cos(ma)*s*2.4,my=y+Math.sin(ma)*s*2.4*.45;sphere(mx,my,Math.max(1.2,s*.27),'#c9c9c9',(ox-mx)/dl,(oy-my)/dl)}
      if(m.in&&Math.hypot(m.x-x,m.y-y)<s+16){cx.font='600 12px Inter,system-ui,sans-serif';cx.fillStyle='rgba(255,255,255,.9)';cx.fillText(p.n,x+s+6,y-s-4)}};
    pos.filter(o=>o.z<0).sort((a,b)=>a.z-b.z).forEach(drawP);
    const sr=Math.min(W,H)*.045,pul=1+Math.sin(wt*3)*.04,g=cx.createRadialGradient(ox,oy,0,ox,oy,sr*6*pul);
    g.addColorStop(0,'rgba(255,250,225,1)');g.addColorStop(.12,'rgba(255,214,110,.95)');g.addColorStop(.3,'rgba(255,160,60,.35)');g.addColorStop(1,'rgba(255,120,40,0)');
    cx.fillStyle=g;cx.beginPath();cx.arc(ox,oy,sr*6*pul,0,6.283);cx.fill();
    pos.filter(o=>o.z>=0).sort((a,b)=>a.z-b.z).forEach(drawP);
    comets(dt)}
  // ---- space journey (mode 'planet'): the app is a spaceship flying through the galaxy; new planets come towards it
  // and pass by. Planet surfaces are generated (value-noise textures, lighting, atmosphere, rings) at 512 px for a sharp look.
  const HP=new Uint8Array(512);(()=>{const p=[...Array(256).keys()];for(let i=255;i>0;i--){const j=Math.random()*(i+1)|0;[p[i],p[j]]=[p[j],p[i]]}for(let i=0;i<512;i++)HP[i]=p[i&255]})();
  function vn(x,y){const xi=Math.floor(x),yi=Math.floor(y),xf=x-xi,yf=y-yi,u=xf*xf*(3-2*xf),v=yf*yf*(3-2*yf),h=(i,j)=>HP[(HP[i&255]+(j&255))&511]/255;
    const a=h(xi,yi),b=h(xi+1,yi),c=h(xi,yi+1),d=h(xi+1,yi+1);return a+(b-a)*u+(c-a)*v+(a-b-c+d)*u*v}
  function fbm(x,y,o){let s=0,a=.5,f=1;for(let i=0;i<o;i++){s+=a*vn(x*f,y*f);f*=2.03;a*=.5}return s}
  const mixc=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t];
  const PTYPES=['gas','earth','rock','ice','lava','gas','alien'];
  function makePlanet(type){const S=512,ring=type==='gas'&&Math.random()<.65||type==='ice'&&Math.random()<.3,D=ring?Math.round(S*.42):Math.round(S*.78),r=D/2;   // glow (1.22 r) and rings (2.25 r) stay inside the sprite
    const body=document.createElement('canvas');body.width=body.height=D;const bx=body.getContext('2d'),img=bx.createImageData(D,D),px=img.data;
    const ox2=Math.random()*100,oy2=Math.random()*100,L=[-.62,-.48,.62],ll=Math.hypot(...L);L[0]/=ll;L[1]/=ll;L[2]/=ll;
    const pal={gas:[[214,170,120],[160,100,70],[236,214,176],[120,80,60],[200,150,110]],gas2:[[120,150,220],[70,90,170],[180,200,240],[50,60,130],[150,170,230]],
      rock:[[120,104,92],[205,185,160]],ice:[[210,236,250],[140,195,230]],alien:[[150,90,220],[60,200,200]]};
    const g2=Math.random()<.5?pal.gas:pal.gas2,tilt=(Math.random()-.5)*.5,ct=Math.cos(tilt),st=Math.sin(tilt);
    const craters=[];if(type==='rock'||type==='ice')for(let i=0;i<26;i++)craters.push([Math.random()*2-1,Math.random()*2-1,.03+Math.random()**2*.16]);
    for(let y=0;y<D;y++)for(let x=0;x<D;x++){let nx=(x+.5)/r-1,ny=(y+.5)/r-1;const d2=nx*nx+ny*ny;if(d2>1)continue;const nz=Math.sqrt(1-d2);
      const tx=nx*ct-ny*st,ty=nx*st+ny*ct,u=tx/(nz+.7)*1.7+ox2,v=ty/(nz+.7)*1.7+oy2;let c,emit=0,spec=0;
      if(type==='gas'){const t=ty*7+fbm(u*1.6,v*6,5)*2.2+fbm(u*4,v*14,3)*.6,k=(Math.sin(t*1.7)*.5+.5),k2=(Math.sin(t*3.1+1)*.5+.5);c=mixc(mixc(g2[0],g2[2],k),mixc(g2[1],g2[3],k2),.45);
        const sx=u-ox2-.4,sy=v-oy2+.5;if(sx*sx*3+sy*sy*14<.05)c=mixc(c,[200,90,60],.6)}
      else if(type==='earth'){const h=fbm(u*1.4,v*1.4,6);if(h>.53){const t=fbm(u*5+9,v*5,4);c=mixc([70,120,60],[170,150,100],Math.min(1,(h-.53)*6+t*.4));if(Math.abs(ty)>.82)c=[235,240,245]}
        else{c=mixc([10,40,110],[30,90,170],h/.53);spec=1}const cl=fbm(u*2.2+40,v*3,5);if(cl>.55)c=mixc(c,[250,250,252],Math.min(1,(cl-.55)*4))}
      else if(type==='rock'||type==='ice'){const P=type==='rock'?pal.rock:pal.ice,h=fbm(u*2.5,v*2.5,6);c=mixc(P[0],P[1],h);
        for(const [cx2,cy2,cr] of craters){const dd=Math.hypot(tx-cx2,ty-cy2)/cr;if(dd<1){c=mixc(c,P[0].map(z=>z*.55),(1-dd)*.55);if(dd>.82)c=mixc(c,P[1].map(z=>Math.min(255,z*1.15)),.5)}}
        if(type==='ice'&&Math.abs(fbm(u*3,v*3,4)-.5)<.012)c=mixc(c,[90,150,190],.6)}
      else if(type==='lava'){const h=fbm(u*2.2,v*2.2,6);c=mixc([30,20,20],[70,50,45],h);const cr=Math.abs(fbm(u*3.5+3,v*3.5,5)-.5);if(cr<.035){emit=1-cr/.035}}
      else{const t=fbm(u*1.8,v*1.8,6),k=Math.sin(t*9)*.5+.5;c=mixc(pal.alien[0],pal.alien[1],k)}
      const dif=Math.max(0,nx*L[0]+ny*L[1]+nz*L[2]),sh=.1+1.05*Math.pow(dif,.7),limb=.62+.38*nz;
      let R=c[0]*sh*limb,G=c[1]*sh*limb,B=c[2]*sh*limb;
      if(spec){const hx=nx-L[0],hy=ny-L[1],hz=nz-L[2]+1,hl=Math.hypot(hx,hy,hz)||1,sp=Math.pow(Math.max(0,hz/hl),60)*.6;R+=255*sp;G+=255*sp;B+=255*sp}
      if(emit){R=R*(1-emit)+255*emit;G=G*(1-emit)+(120+80*emit)*emit;B=B*(1-emit)+40*emit}
      const o=(y*D+x)*4,edge=Math.min(1,(1-Math.sqrt(d2))*r*.9);px[o]=R;px[o+1]=G;px[o+2]=B;px[o+3]=255*edge}
    bx.putImageData(img,0,0);
    const cv2=document.createElement('canvas');cv2.width=cv2.height=S;const sx=cv2.getContext('2d'),C=S/2;
    const atm={gas:'255,210,160',earth:'120,180,255',rock:'200,200,210',ice:'170,230,255',lava:'255,120,60',alien:'190,140,255'}[type];
    const ag=sx.createRadialGradient(C,C,r*.92,C,C,r*1.22);ag.addColorStop(0,`rgba(${atm},${type==='rock'?.22:.55})`);ag.addColorStop(1,`rgba(${atm},0)`);
    sx.fillStyle=ag;sx.beginPath();sx.arc(C,C,r*1.22,0,6.283);sx.fill();
    const rt=-.38+Math.random()*.25,rings=ring?[...Array(9)].map((_,i)=>[1.35+i*.11,.08+Math.random()*.06,Math.random()]):[];
    const drawRings=(a0,a1)=>{for(const [k,w,b] of rings){sx.strokeStyle=`rgba(${type==='ice'?'200,225,240':'225,205,165'},${(.18+b*.4).toFixed(2)})`;sx.lineWidth=r*w;sx.beginPath();sx.ellipse(C,C,r*k,r*k*.28,rt,a0,a1);sx.stroke()}};
    if(ring)drawRings(Math.PI,2*Math.PI);
    sx.drawImage(body,C-r,C-r);
    if(ring)drawRings(0,Math.PI);
    return {img:cv2,br:r/S}}
  let JS=[],JP=[],NEB=null,jboost=0,jnext=0,jq=[];
  function jInit(){const n=Math.round(Math.max(500,Math.min(1100,W*H/1700)));JS=[];for(let i=0;i<n;i++)JS.push(jstar(true));NEB=null;
    if(!JP.length){jq=[];spawnPlanet(.9,true)}jnext=240}
  function jstar(any){return{x:(Math.random()-.5)*3,y:(Math.random()-.5)*3,z:any?Math.random()*1+.02:1,pz:0,t:Math.random()<.15?1:0}}
  let jlast='';
  function spawnPlanet(z,now){let type;do{type=PTYPES[Math.random()*PTYPES.length|0]}while(type===jlast);jlast=type;
    const side=Math.random()<.5?-1:1,zz=z??1.6,p={type,z:zz,x:side*(.16+Math.random()*.42)*zz,y:(Math.random()-.5)*.5*zz,r:.07+Math.random()*.13,sp:null,a:0};
    JP.push(p);const go=()=>{p.sp=makePlanet(type)};now?go():setTimeout(go,30)}
  function nebula(){const c2=document.createElement('canvas'),w=Math.ceil(W/3),h=Math.ceil(H/3);c2.width=w;c2.height=h;const g=c2.getContext('2d');
    for(let i=0;i<7;i++){const x=Math.random()*w,y=Math.random()*h,rr=(.25+Math.random()*.45)*Math.max(w,h),cc=COLS[i%3],gr=g.createRadialGradient(x,y,0,x,y,rr);
      gr.addColorStop(0,`rgba(${cc},${(.10+Math.random()*.08).toFixed(2)})`);gr.addColorStop(.5,`rgba(${cc},.04)`);gr.addColorStop(1,`rgba(${cc},0)`);g.fillStyle=gr;g.fillRect(0,0,w,h)}
    const id=g.getImageData(0,0,w,h),d=id.data;for(let y=0;y<h;y++)for(let x=0;x<w;x++){const n=fbm(x/90,y/90,5),k=Math.max(0,n-.42)*1.9,o=(y*w+x)*4;d[o+3]=Math.min(255,d[o+3]*(.35+k*1.6))}
    g.putImageData(id,0,0);return c2}
  function planetRender(dt){if(!JS.length)jInit();if(!NEB)NEB=nebula();
    const F=W*.62,v=.0024*(1+jboost*12)*dt;jboost*=Math.pow(.965,dt);
    ox+=((m.in?W/2-(m.x-W/2)*.18:W/2)-ox)*.035*dt;oy+=((m.in?H/2-(m.y-H/2)*.18:H/2)-oy)*.035*dt;
    cx.globalAlpha=.9;cx.drawImage(NEB,(ox-W/2)*.15-W*.05,(oy-H/2)*.15-H*.05,W*1.1,H*1.1);cx.globalAlpha=1;
    cx.lineCap='round';
    for(const s of JS){s.pz=s.z;s.z-=v;if(s.z<.02){Object.assign(s,jstar(false));s.pz=s.z;continue}
      const x=ox+s.x/s.z*F,y=oy+s.y/s.z*F;if(x<-20||x>W+20||y<-20||y>H+20){if(s.z<.5){Object.assign(s,jstar(false));s.pz=s.z}continue}
      const px=ox+s.x/s.pz*F,py=oy+s.y/s.pz*F,f=Math.min(1,.28+(1-s.z)*1.1),w=.5+f*1.7;
      cx.strokeStyle=s.t?`rgba(255,226,190,${(f*.95).toFixed(2)})`:`rgba(215,228,255,${(f*.9).toFixed(2)})`;cx.lineWidth=w;cx.beginPath();cx.moveTo(px,py);cx.lineTo(x,y);cx.stroke()}
    JP.sort((a,b)=>b.z-a.z);
    for(const p of JP){p.z-=v*.55;if(!p.sp)continue;const sr=p.r/p.z*F,x=ox+p.x/p.z*F,y=oy+p.y/p.z*F,size=sr/p.sp.br;
      if(x+size<-50||x-size>W+50||y+size<-50||y-size>H+50){p.gone=p.z<.6;continue}
      cx.globalAlpha=Math.min(1,(1.75-p.z)*3);cx.drawImage(p.sp.img,x-size/2,y-size/2,size,size);cx.globalAlpha=1}
    JP=JP.filter(p=>!p.gone&&p.z>p.r*1.1);
    jnext-=dt*(1+jboost*6);if(jnext<=0&&JP.length<3){spawnPlanet();jnext=260+Math.random()*380}
    const vg=cx.createRadialGradient(W/2,H/2,Math.min(W,H)*.35,W/2,H/2,Math.max(W,H)*.75);vg.addColorStop(0,'rgba(0,0,0,0)');vg.addColorStop(1,'rgba(0,0,0,.45)');cx.fillStyle=vg;cx.fillRect(0,0,W,H);
    comets(dt)}
  function step(dt){
    if(mode==='network')netStep(dt);else if(mode==='stars')starStep(dt);else if(mode==='bubbles')bubStep(dt);
    else if(mode==='aurora')wt+=.01*dt;else if(mode==='fireflies')flyStep(dt);else if(mode==='flow'){wt+=.01*dt;flowStep(dt)}else if(mode==='galaxy'){wt+=.004*dt;galStep(dt)}else if(mode==='solar'||mode==='planet'){wt+=.01*dt;FDT=dt}
    tick++;for(const r of R){r.rad+=6*dt;r.a*=Math.pow(.955,dt)}R=R.filter(r=>r.a>.02)}
  function render(){if(mode==='flow')return flowRender();cx.clearRect(0,0,W,H);
    if(mode==='network')netRender();else if(mode==='stars')starRender();else if(mode==='bubbles')bubRender();else if(mode==='aurora')auroraRender();else if(mode==='fireflies')flyRender();else if(mode==='solar')solarRender(FDT);else if(mode==='planet')planetRender(FDT);else galRender();
    if(mode!=='aurora')for(const r of R){cx.strokeStyle=`rgba(${COLS[0]},${(r.a*.5).toFixed(3)})`;cx.lineWidth=1.5;cx.beginPath();cx.arc(r.x,r.y,r.rad,0,6.283);cx.stroke()}}
  function draw(t,once){
    if(!on||document.hidden){raf=0;return}
    const dt=Math.min(3,(t-(last||t))/16.67)||1;last=t;
    idle=m.in||R.length?0:idle+dt;odd=!odd;
    if(!(idle>300&&odd)){                                       // after ~5 s without the mouse: every other frame
      if(!reduce)step(odd&&idle>300?dt*2:dt);
      m.x+=(m.tx-m.x)*.18;m.y+=(m.ty-m.y)*.18;
      bg.style.setProperty('--mx',m.x.toFixed(1)+'px');bg.style.setProperty('--my',m.y.toFixed(1)+'px');
      render()}
    raf=(reduce||once)?0:requestAnimationFrame(draw)}
  function kick(){if(on&&!raf&&!reduce&&!document.hidden){last=0;raf=requestAnimationFrame(draw)}}
  function move(x,y){if(!m.in&&m.x<-900){m.x=x;m.y=y}m.tx=x;m.ty=y;m.in=true;bg.style.setProperty('--mo','1');kick();if(reduce)draw(performance.now(),true)}
  function leave(){m.in=false;bg.style.setProperty('--mo','0')}
  function click(x,y){if(!on||reduce)return;R.push({x,y,rad:4,a:1});if(R.length>4)R.shift();
    if(mode==='stars')warp=1;
    if(mode==='galaxy'||mode==='solar')spin=1;
    if(mode==='solar')comet(x,y,Math.atan2(H/2-y,W/2-x)+(Math.random()-.5)*.6);
    if(mode==='planet')jboost=1;
    if(mode==='flow')for(const p of FL.slice(0,60)){Object.assign(p,flp(x+(Math.random()-.5)*30,y+(Math.random()-.5)*30));p.px=p.x;p.py=p.y}
    if(mode==='bubbles')for(let i=0;i<6&&BB.length<120;i++){const b=bub(false,x,y),a=Math.random()*6.283;b.r=3+Math.random()*7;b.vx=Math.cos(a)*3;b.vy=Math.sin(a)*3;b.pop=1;BB.push(b)}
    kick()}
  function setMode(v){if(!MODES.includes(v))return;const hd=(v==='planet')!==(mode==='planet');mode=v;cx.clearRect(0,0,W,H);try{localStorage.setItem('adheera.fxs',v)}catch(_){}if(on){if(hd)size();else init();if(!raf)draw(performance.now(),true)}}
  function set(v){on=v;document.body.classList.toggle('nofx',!on);try{localStorage.setItem('adheera.fx',on?'1':'0')}catch(_){}
    if(on){size();kick()}else{cancelAnimationFrame(raf);raf=0}}
  if(!cx)return {move(){},leave(){},click(){},recolor(){},set(){},setMode(){},modes:MODES};
  addEventListener('resize',()=>on&&size());
  addEventListener('mousemove',e=>move(e.clientX,e.clientY),{passive:true});
  document.addEventListener('mouseleave',leave);
  addEventListener('pointerdown',e=>click(e.clientX,e.clientY),{passive:true});
  document.addEventListener('visibilitychange',kick);
  set(on);recolor();
  return {move,leave,click,recolor,set,setMode,modes:MODES,get on(){return on},get mode(){return mode}}})();
window.FX=FX;
if(EMBED){   // a server tab: hand the mouse to the main window's background
  const at=e=>{const r=frameElement.getBoundingClientRect();return [e.clientX+r.left,e.clientY+r.top]};
  addEventListener('mousemove',e=>{try{parent.FX&&parent.FX.move(...at(e))}catch(_){}},{passive:true});
  addEventListener('pointerdown',e=>{try{parent.FX&&parent.FX.click(...at(e))}catch(_){}},{passive:true});
  document.addEventListener('mouseleave',()=>{try{parent.FX&&parent.FX.leave()}catch(_){}})}

// ---------- app lock ----------
function showLock(){
  if(EMBED){LOCKHIT=true;try{parent.showLock()}catch(_){}return}
  if(LOCKUI)return;LOCKUI=true;document.body.classList.add('locked');
  let el=$('#lockscr');if(!el){el=document.createElement('div');el.id='lockscr';document.body.appendChild(el)}
  el.innerHTML=`<div class="lkbox"><div class="lkic">${ic('lock',26)}</div><h2>Adheera is locked</h2><p class="mut small" style="margin:2px 0 16px">Enter your PIN to continue</p>
    <input id="lkpin" type="password" autocomplete="off" placeholder="PIN" style="width:100%;box-sizing:border-box;text-align:center;letter-spacing:4px;font-size:16px"><div id="lkerr" class="err" style="min-height:18px;margin:8px 0"></div>
    <button class="btn primary" id="lkgo" style="width:100%;justify-content:center">${ic('lock',14)} Unlock</button>
    <p class="dim small" style="margin-top:16px">Forgot the PIN? Quit Adheera, delete <code>lock.json</code> in <code>~/.config/adheera</code> and start it again.</p></div>`;
  el.classList.remove('hidden');
  const pin=$('#lkpin'),go=async()=>{if(!pin.value)return;$('#lkgo').disabled=true;$('#lkerr').textContent='';
    try{const j=await api('/api/lock',{op:'unlock',pin:pin.value});LOCKCFG=j;unlocked()}
    catch(e){$('#lkerr').textContent=e.message;pin.select()}finally{$('#lkgo')&&($('#lkgo').disabled=false)}};
  $('#lkgo').onclick=go;pin.onkeydown=e=>{if(e.key==='Enter')go()};
  const keep=()=>{if(LOCKUI&&document.activeElement!==pin)pin.focus()};pin.focus();el.onpointerdown=()=>setTimeout(keep);
  if(document.activeElement&&document.activeElement.tagName==='IFRAME')document.activeElement.blur();
  setTimeout(keep,50)}
function unlocked(){LOCKUI=false;lastAct=Date.now();lockBtn();document.body.classList.remove('locked');const el=$('#lockscr');if(el){el.classList.add('hidden');el.innerHTML=''}
  document.querySelectorAll('iframe').forEach(f=>{try{f.contentWindow.__adheeraUnlocked&&f.contentWindow.__adheeraUnlocked()}catch(_){}});
  if(S.view==='home')loadHome();else if($('#rescan'))$('#rescan').click();tunRefresh()}
async function lockNow(){try{await api('/api/lock',{op:'lock'})}catch(_){}showLock()}
function lockBtn(){const b=$('#toplock');if(b){b.innerHTML=ic('lock',16);b.classList.toggle('hidden',!LOCKCFG.enabled);b.onclick=lockNow}}
if(EMBED){window.__adheeraUnlocked=()=>{if(LOCKHIT)location.reload()};
  let t=0;['mousemove','keydown','pointerdown','wheel'].forEach(ev=>addEventListener(ev,()=>{const n=Date.now();if(n-t>2000){t=n;try{parent.__adheeraAct&&parent.__adheeraAct()}catch(_){}}},{passive:true,capture:true}))}
else{window.__adheeraAct=()=>{lastAct=Date.now()};
  ['mousemove','keydown','pointerdown','wheel','touchstart'].forEach(ev=>addEventListener(ev,()=>{if(!LOCKUI)lastAct=Date.now()},{passive:true,capture:true}));
  setInterval(()=>{if(LOCKCFG.enabled&&LOCKCFG.idle>0&&!LOCKUI&&Date.now()-lastAct>LOCKCFG.idle*60000)lockNow()},10000);
  raw('/api/lock',{}).then(j=>{if(j.ok){LOCKCFG=j;lockBtn();if(j.locked)showLock()}}).catch(()=>{})}

// ---------- port forwarding (tunnels) ----------
let TUN=[];
async function tunRefresh(){if(EMBED)return;try{TUN=(await api('/api/tunnel',{op:'list'})).tunnels}catch(_){return}tunBtn()}
function tunBtn(){const b=$('#toptun');if(!b)return;const on=TUN.filter(t=>t.alive).length;
  b.innerHTML=`${ic('link',14)} ${on} tunnel${on==1?'':'s'}`;b.classList.toggle('hidden',!TUN.length);b.classList.toggle('dead',TUN.length>on);b.onclick=()=>openTunnel(null)}
if(!EMBED)setInterval(()=>{if(TUN.length&&!LOCKUI)tunRefresh()},15000);
function tunRows(server){const ls=TUN.filter(t=>!server||t.server===server);
  if(!ls.length)return `<div class="dim small" style="padding:10px 2px">No tunnels${server?' for this server':''} yet.</div>`;
  return ls.map(t=>`<div class="tunrow ${t.alive?'':'dead'}"><span class="tdot"></span>
    <div class="grow" style="min-width:0">${server?'':`<b>${esc(t.server)}</b> · `}<a href="http://localhost:${t.lport}" target="_blank" rel="noopener" class="mono">localhost:${t.lport}</a> <span class="dim">→</span> <span class="mono">${esc(t.rhost)}:${t.rport}</span>
      ${t.alive?'':`<div class="small" style="color:var(--bad)">${esc(t.err||'stopped')}</div>`}</div>
    <button class="btn ghost sm" data-tcopy="localhost:${t.lport}" title="Copy address">${ic('copy',13)}</button>
    ${t.alive?`<button class="btn ghost sm" data-tstop="${t.id}">${ic('stop',12)} Stop</button>`:`<button class="btn ghost sm" data-tre="${t.id}">${ic('restart',12)} Start again</button><button class="btn ghost sm" data-tdel="${t.id}" title="Remove from the list">${ic('x',12)}</button>`}</div>`).join('')}
async function openTunnel(server){await tunRefresh();
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('link',18)}</span> Port forward${server?` · ${esc(server)}`:'s'}</h3>
    <p class="small mut" style="margin:-4px 0 10px">Opens a port of the server on <b>this computer</b> (like <code>ssh -L</code>), e.g. a database or an admin page that is not open to the internet. Only this computer can use it; it closes when Adheera quits.</p>
    ${server?`<label>Listening on ${esc(server)}</label><div id="tports" class="tports"><span class="dim small">loading…</span></div>
    <div class="two" style="grid-template-columns:110px 1fr 130px;margin-top:6px"><div><label>Remote port</label><input id="t_rport" placeholder="5432"></div>
      <div><label>Remote host <span class="dim">(as seen from the server)</span></label><input id="t_rhost" value="127.0.0.1"></div>
      <div><label>Local port</label><input id="t_lport" placeholder="same if free"></div></div>
    <div class="row end" style="margin-top:8px"><span id="t_err" class="err grow"></span><button class="btn primary" id="t_go">${ic('link',14)} Start</button></div>
    <div class="msep"></div>`:''}
    <div id="tlist">${tunRows(server)}</div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div></div>`,'wide');
  $('#mno').onclick=closeModal;
  const redraw=()=>{if($('#tlist'))$('#tlist').innerHTML=tunRows(server);tunBtn()};
  const start=async(sv,rport,rhost,lport,btn)=>{if(btn)btn.disabled=true;$('#t_err')&&($('#t_err').textContent='');
    try{const j=await api('/api/tunnel',{op:'start',server:sv,rport,rhost,lport});await tunRefresh();redraw();
      toast(`${j.existed?'Already open':'Tunnel open'}: <b>localhost:${j.tunnel.lport}</b> → ${esc(sv)} ${esc(j.tunnel.rhost)}:${j.tunnel.rport}`,'ok',6000)}
    catch(e){if($('#t_err'))$('#t_err').textContent=e.message;else toast(esc(e.message),'bad')}finally{if(btn)btn.disabled=false}};
  if(server){
    $('#t_go').onclick=e=>{const rp=$('#t_rport').value.trim();if(!rp){$('#t_rport').focus();return}start(server,rp,$('#t_rhost').value.trim(),$('#t_lport').value.trim(),e.currentTarget)};
    $('#t_rport').onkeydown=e=>{if(e.key==='Enter')$('#t_go').click()};$('#t_rport').focus();
    api('/api/tunnel',{op:'ports',server}).then(j=>{const el=$('#tports');if(!el)return;
      el.innerHTML=j.ports.length?j.ports.map(p=>`<button class="pchip" data-pp="${p.port}" data-pa="${esc(p.addr)}" title="listening on ${esc(p.addr)}:${p.port}">${p.port}${PORTN[p.port]?` <span class="dim">${PORTN[p.port]}</span>`:''}</button>`).join(''):'<span class="dim small">nothing found (ss / netstat not available?) — type the port below</span>';
      el.onclick=e=>{const b=e.target.closest('[data-pp]');if(!b)return;const a=b.dataset.pa;$('#t_rport').value=b.dataset.pp;
        $('#t_rhost').value=['0.0.0.0','::','*',''].includes(a)?'127.0.0.1':a;$('#t_go').focus()}}).catch(e=>{const el=$('#tports');if(el)el.innerHTML=`<span class="dim small">${esc(e.message)}</span>`})}
  $('#tlist').onclick=async e=>{const c=e.target.closest('[data-tcopy]'),st=e.target.closest('[data-tstop]'),re=e.target.closest('[data-tre]'),dl=e.target.closest('[data-tdel]');
    if(c){try{await navigator.clipboard.writeText(c.dataset.tcopy);toast('Copied '+esc(c.dataset.tcopy),'ok')}catch(_){}}
    else if(st||dl){try{TUN=(await api('/api/tunnel',{op:dl?'forget':'stop',id:(st||dl).dataset[st?'tstop':'tdel']})).tunnels}catch(err){toast(esc(err.message),'bad')}redraw()}
    else if(re){const t=TUN.find(x=>x.id===re.dataset.tre);if(!t)return;try{TUN=(await api('/api/tunnel',{op:'forget',id:t.id})).tunnels}catch(_){}
      await start(t.server,t.rport,t.rhost,t.lport,re)}}}
const PORTN={22:'ssh',80:'http',443:'https',3000:'web',3306:'mysql',5432:'postgres',6379:'redis',8080:'web',8000:'web',9000:'web',27017:'mongo',5672:'rabbitmq',15672:'rabbitmq ui',9200:'elastic',5601:'kibana',9090:'prometheus',3100:'loki',8443:'https',11211:'memcached',2375:'docker',2376:'docker',9443:'portainer',1433:'mssql',1521:'oracle',53:'dns',25:'smtp'};
if(!EMBED)tunRefresh();

// ---------- keyboard shortcuts ----------
const KDEF={filter:'/',refresh:'r',add:'n',settings:'s',lock:'l',help:'?'};
const KACT={filter:['Filter servers / containers / resources on this page',()=>{const el=S.view==='home'?$('#hq'):S.view==='k8s'?$('#k8q'):$('#q');if(el){el.focus();el.select&&el.select()}}],
  refresh:['Refresh (check the servers / cluster again)',()=>{const b=S.view==='home'?$('#hrefresh'):S.view==='k8s'?$('#k8ref'):$('#rescan');b&&b.click()}],
  add:['Add a server (Kubernetes: create from YAML)',()=>{if(S.view==='home')addServer(S.hgroup||'');else if(S.view==='k8s'){const b=$('#k8new')||$('#k8add');b&&b.click()}}],
  settings:['Open Settings',()=>openSettings()],
  lock:['Lock Adheera (when app lock is on)',()=>{if(LOCKCFG.enabled)lockNow();else toast('App lock is off — turn it on in Settings','info')}],
  help:['Show this list',()=>openKeys()]};
function keymap(){try{return {...KDEF,...JSON.parse(localStorage.getItem('adheera.keys')||'{}')}}catch(_){return {...KDEF}}}
let gPend=0;
function appKey(key){   // true = handled
  if(gPend&&Date.now()-gPend<1200){gPend=0;const k=key.toLowerCase(),tab=pg=>{const t=document.querySelector(`#ptabs [data-pg="${pg}"]`);t&&t.click()};
    if(k==='h'){tab(S.page);return true}if(k==='d'){tab('docker');return true}if(k==='p'){tab('pm2');return true}if(k==='k'){tab('k8s');return true}return false}
  if(key==='g'){gPend=Date.now();return true}
  for(const [act,k] of Object.entries(keymap()))if(key===k&&KACT[act]){KACT[act][1]();return true}
  return false}
function keyFree(e){const a=document.activeElement;
  if(e.ctrlKey||e.metaKey||e.altKey||LOCKUI)return false;
  if(a&&(a.closest?.('#termp')||/INPUT|TEXTAREA|SELECT/.test(a.tagName)||a.isContentEditable||a.closest?.('.CodeMirror')||a.closest?.('.xterm')))return false;
  return $('#modal').classList.contains('hidden')&&$('#modal2').classList.contains('hidden')&&(!$('#pal')||$('#pal').classList.contains('hidden'))}
document.addEventListener('keydown',e=>{if(!keyFree(e))return;
  if(EMBED){if(e.key.length===1){try{if(parent.__adheeraKey&&parent.__adheeraKey(e.key))e.preventDefault()}catch(_){}}return}
  if(e.key.length===1&&appKey(e.key))e.preventDefault()});
if(!EMBED)window.__adheeraKey=k=>{if(!$('#modal').classList.contains('hidden')||!$('#modal2').classList.contains('hidden')||LOCKUI)return false;return appKey(k)};
function openKeys(){const km=keymap(),K=k=>`<kbd>${esc(k)}</kbd>`;
  const sec=(t,rows)=>`<div class="ksec"><div class="ksh">${t}</div>${rows.map(([k,d])=>`<div class="krow"><span>${d}</span><span class="kk">${k}</span></div>`).join('')}</div>`;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px"><b style="font-size:17px">?</b></span> Keyboard shortcuts</h3>
   <div class="kgrid">
    <div class="ksec"><div class="ksh">Adheera <span class="dim small" style="font-weight:400">· click a key to change it</span></div>
      ${Object.entries(KACT).map(([a,[d]])=>`<div class="krow"><span>${d}</span><button class="kbtn2" data-kch="${a}" title="Change this key">${esc(km[a])}</button></div>`).join('')}
      <div class="row end" style="margin-top:6px"><button class="btn ghost sm" id="kreset">Reset to defaults</button></div></div>
    ${sec('Go to',[[`${K('g')} ${K('h')}`,'Home page'],[`${K('g')} ${K('d')}`,'Docker servers'],[`${K('g')} ${K('p')}`,'PM2 servers'],[`${K('g')} ${K('k')}`,'Kubernetes clusters'],[`${K('Ctrl')} ${K('K')}`,'Search servers, containers, PM2, ports'],[K('Esc'),'Close the window / search']])}
    ${sec('Home page',[[`${K('Ctrl')} + click`,'Open a server in a new tab without switching'],['middle-click','Same as Ctrl + click'],['drag a tile','Move a server into a group / reorder groups'],[K('Esc'),'End “Select” mode']])}
    ${sec('Tabs',[[`${K('Ctrl')} ${K('Shift')} ${K('D')}`,'Duplicate the current tab (same server twice)'],['right-click a tab','Duplicate / close other tabs / close to the right'],['middle-click a tab','Close it']])}
    ${sec('Terminal',[[`${K('Ctrl')} ${K('Shift')} ${K('C')}`,'Copy'],[`${K('Ctrl')} ${K('Shift')} ${K('V')}`,'Paste'],[`${K('Ctrl')} ${K('C')}`,'Copy when text is selected, otherwise stop the command'],[`${K('→')} / ${K('End')}`,'Accept the grey suggestion'],[`${K('Ctrl')} ${K('→')}`,'Accept one word of it']])}
    ${sec('Editors & SQL',[[`${K('Ctrl')} ${K('S')}`,'Review the changes and save'],[`${K('Ctrl')} ${K('F')}`,'Find in the editor (Enter / Shift+Enter: next / previous)'],[`${K('Ctrl')} ${K('H')}`,'Find and replace'],[K('Tab'),'Indent (compose editor)'],[`${K('Ctrl')} ${K('Enter')}`,'Run the SQL query']])}
   </div>
   <div class="row end" style="margin-top:12px"><button class="btn primary" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  $('#kreset').onclick=()=>{try{localStorage.removeItem('adheera.keys')}catch(_){}openKeys();toast('Shortcuts reset','ok')};
  $$('[data-kch]').forEach(b=>b.onclick=()=>{const act=b.dataset.kch;b.textContent='press a key…';b.classList.add('wait');
    const h=ev=>{ev.preventDefault();ev.stopPropagation();removeEventListener('keydown',h,true);
      if(ev.key==='Escape'||ev.key.length!==1||ev.key===' '||ev.key==='g'){if(ev.key==='g')toast('g is used for “go to” shortcuts','info');openKeys();return}
      const cur=keymap(),clash=Object.keys(cur).find(x=>x!==act&&cur[x]===ev.key);if(clash)cur[clash]=cur[act];cur[act]=ev.key;
      const diff={};for(const k in cur)if(cur[k]!==KDEF[k])diff[k]=cur[k];try{localStorage.setItem('adheera.keys',JSON.stringify(diff))}catch(_){}
      openKeys();toast(`${esc(KACT[act][0])}: <kbd>${esc(ev.key)}</kbd>${clash?` (swapped with “${esc(KACT[clash][0])}”)`:''}`,'ok')};
    addEventListener('keydown',h,true)})}

// ---------- what's new ----------
const WHATSNEW=[
  {v:'0.6.9',items:['<b>Move a group</b> into another group (or back to the top level): open the group → <b>Move to…</b>. Its servers and subgroups go with it']},
  {v:'0.6.8',items:['Kubernetes <b>node shell</b> fixed: it no longer fails with “container … is not available” (the helper pod now starts first, then the shell connects to it, like Lens)']},
  {v:'0.6.7',items:['Servers are <b>sorted by name</b> automatically (A→Z, web-2 before web-10)']},
  {v:'0.6.6',items:['<b>Subgroups inside subgroups</b>: nest groups up to 10 levels deep (Production › India › Mumbai …); the header shows the full path and Move to… shows the whole tree','Server tiles show the <b>full server name</b> (long names wrap instead of being cut off); the ⋯ menu now appears on the tile corner']},
  {v:'0.6.5',items:['Select servers → <b>Move to…</b> is now a proper menu: it no longer jumps into whatever group the mouse passes over (the page refresh used to break the open dropdown)']},
  {v:'0.6.4',items:['<b>Kubernetes namespaces</b>: search the namespace list, and tick <b>several namespaces</b> at once (click a name for just that one)','Code editors: the <b>selection is clearly visible</b> now, and the same text elsewhere in the file gets a soft highlight']},
  {v:'0.6.3',items:['<b>Kubernetes: Files</b> tab for pods and nodes — browse, <b>drag &amp; drop</b> files and folders to upload, download, rename, delete, and <b>copy / cut / paste</b> (<kbd>Ctrl</kbd> <kbd>C</kbd> / <kbd>X</kbd> / <kbd>V</kbd>, or drag onto a folder); <kbd>Ctrl</kbd> <kbd>V</kbd> with a file or screenshot uploads it']},
  {v:'0.6.2',items:['<b>Find &amp; replace</b> in the compose editor, file editor and Kubernetes YAML: <kbd>Ctrl</kbd> <kbd>F</kbd> (Enter / Shift+Enter jump between matches, match case, regex), <kbd>Ctrl</kbd> <kbd>H</kbd> to replace one or all','<b>Duplicate tab</b>: open the same server (or cluster) in two or more tabs to do two things side by side — right-click a tab → Duplicate, <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>D</kbd>, or <b>Another tab</b> in the + picker; right-click also closes other tabs / tabs to the right']},
  {v:'0.6.0',items:['<b>dctl is now Adheera</b> — new name, same app. Your servers, settings, tabs, shortcuts and database backups carry over automatically','The <code>adheera</code> and <code>adheera-ui</code> commands replace <code>dctl</code> / <code>dctl-ui</code>; the old commands and <code>DCTL_*</code> variables still work','Installers upgrade an existing dctl install (apt, Homebrew, Windows setup, install script)']},
  {v:'0.5.3',items:['<b>Cluster tabs</b>: open several Kubernetes clusters at once, each in its own tab like servers (click a cluster; Ctrl+click or middle-click opens it in the background; <b>+</b> on the tab bar lists clusters)']},
  {v:'0.5.2',items:['New background: <b>Space journey</b> — Adheera is a spaceship flying through the galaxy while new planets (ringed gas giants, earth-like, icy, rocky, lava, alien) come by; it replaces the Planet style',
    'The bright grid that followed the mouse is gone']},
  {v:'0.5.1',items:['Kubernetes <b>node shell</b>: a root shell on any node (a short-lived privileged pod, deleted when you exit), like Lens',
    'New background animations: <b>Solar system</b> and <b>Planet</b> (Settings → Appearance)']},
  {v:'0.5.0',items:['<b>Kubernetes page</b> (Lens-like): clusters from your kubeconfig or from servers over SSH (kubectl / k3s / microk8s)',
    'Overview, all resource kinds and CRDs, describe, YAML edit, events, pod logs and <b>shell into pods</b>, scale, rollout restart, CronJob run, node cordon / drain',
    'Port forwarding, <b>Helm</b> releases (values, history, rollback), create from YAML, protected clusters','Shortcut <kbd>g</kbd> <kbd>k</kbd> opens it']},
  {v:'0.4.26',items:['<b>Theme gallery</b>: Nord, Dracula, Tokyo Night, Catppuccin, Gruvbox, Solarized Dark / Light (Settings → Appearance)',
    '<b>Home widgets</b>: servers online, servers that need attention, containers, the busiest servers',
    '<b>Files</b>: drop files or whole folders anywhere on the Files window (or onto a folder); new <b>Folder</b> upload button',
    '<b>Files</b>: permissions & owner editor (🔒 on each row) with presets, recursive and “web server” mode',
    '<b>Keyboard shortcuts</b>: press <kbd>?</kbd> to see them; change the single-key ones',
    '<b>Split terminal</b>: see 2 or 4 terminals at once (buttons at the top of the terminal panel)','This <b>What\'s new</b> window (also in Settings → About)']},
  {v:'0.4.25',items:['New background animations: <b>Aurora, Fireflies, Flow, Galaxy</b>']},
  {v:'0.4.24',items:['<b>SQL query runner</b> in Databases (read-only unless you allow changes)','<b>Restore</b> a backup into its database, or a whole dump','<b>Dangerous command guard</b> in Run command, terminal and SQL']},
  {v:'0.4.23',items:['Group <b>colour & emoji</b>','<b>Drag & drop</b> servers into groups, reorder groups','<b>Select</b> several servers and change them together','<b>Port forward</b> (tunnels) from the server menu','<b>App lock</b> with a PIN']},
  {v:'0.4.22',items:['Choose the <b>background animation</b> style in Settings']},
  {v:'0.4.21',items:['<b>Subgroups</b> inside groups']},
];
function openWhatsNew(list,manual){if(!list.length)return;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('bolt',18)}</span> What's new in Adheera</h3>
   <div class="wnlist">${list.map((r,i)=>`<div class="wnv"><div class="wnh"><b>v${esc(r.v)}</b>${i===0&&!manual?' <span class="tag">new</span>':''}</div><ul>${r.items.map(x=>`<li>${x}</li>`).join('')}</ul></div>`).join('')}</div>
   <div class="row end" style="margin-top:12px"><button class="btn primary" id="mno">Got it</button></div>`,'wide');
  $('#mno').onclick=closeModal;try{localStorage.setItem('adheera.seen',WHATSNEW[0].v)}catch(_){}}
if(!EMBED)setTimeout(function wn(){let seen;try{seen=localStorage.getItem('adheera.seen')}catch(_){return}
  if(seen===WHATSNEW[0].v)return;
  if(LOCKUI||!$('#modal').classList.contains('hidden')){setTimeout(wn,3000);return}
  const i=WHATSNEW.findIndex(r=>r.v===seen);openWhatsNew(WHATSNEW.slice(0,i<0?1:Math.min(i,4)))},2500);
const WT={tabs:[],cur:null,n:0};
function wtSave(){try{localStorage.setItem('adheera.tabs',JSON.stringify({tabs:WT.tabs.map(t=>({server:t.server,page:t.page})),cur:WT.tabs.findIndex(t=>t.id===WT.cur)}))}catch(_){}}
function wtOpen(server,page,activate=true,go,dup){if(EMBED)return parent.wtOpen(server,page||S.page,activate,go,dup);page=page||S.page;
  let t=dup?null:WT.tabs.find(x=>x.server===server&&x.page===page);
  if(!t){t={id:++WT.n,server,page,frame:null,go};const after=dup&&WT.tabs.map(x=>x.server===server&&x.page===page).lastIndexOf(true);
    if(after>=0&&after!==false)WT.tabs.splice(after+1,0,t);else WT.tabs.push(t);wtSave()}
  else if(go){if(t.frame){try{t.frame.contentWindow.wtGoto(go)}catch(_){}}else t.go=go}
  if(activate)wtShow(t.id);else{wtRender();toast(`Opened <b>${esc(server)}</b> in a new tab`,'ok',2000)}return t}
function wtShow(id){const t=WT.tabs.find(x=>x.id===id)||null;WT.cur=t?t.id:null;
  if(t&&!t.frame){t.frame=document.createElement('iframe');
    t.frame.src=`/?embed=1&page=${t.page}&server=${encodeURIComponent(t.server)}`+Object.entries(t.go||{}).map(([k,v])=>`&${k}=${encodeURIComponent(v)}`).join('');t.go=null;$('#wframes').appendChild(t.frame)}
  WT.tabs.forEach(x=>{if(!x.frame)return;x.frame.style.display=x===t?'':'none';try{x.frame.contentWindow.wtActive&&x.frame.contentWindow.wtActive(x===t)}catch(_){}});
  document.body.classList.toggle('intab',!!t);$('#wframes').classList.toggle('hidden',!t);
  if(t)stopLive();else if(S.view==='list'&&$('#flive').checked&&!S.liveTimer)startLive();
  wtRender();wtSave();if(t)setTimeout(()=>{try{t.frame.focus()}catch(_){}},30)}
async function wtClose(id){const i=WT.tabs.findIndex(x=>x.id===id);if(i<0)return;const t=WT.tabs[i];
  try{const w=t.frame&&t.frame.contentWindow;if(w&&w.dirty&&(w.dirty()||w.edDirty())&&!await confirmBox(`The <b>${esc(t.server)}</b> tab has unsaved changes. Close it anyway?`,'Close tab',true))return}catch(_){}
  if(t.frame)t.frame.remove();WT.tabs.splice(i,1);
  if(WT.cur===id){const n=WT.tabs[i]||WT.tabs[i-1];wtShow(n?n.id:null)}else{wtRender();wtSave()}}
// a second (third…) tab of the same server, so two things can be done on it side by side
function wtDup(id){const t=WT.tabs.find(x=>x.id===id);if(!t)return;const n={id:++WT.n,server:t.server,page:t.page,frame:null};
  WT.tabs.splice(WT.tabs.indexOf(t)+1,0,n);wtShow(n.id)}
function wtCloseMany(keep,right){const i=WT.tabs.findIndex(x=>x.id===keep);if(i<0)return;
  (async()=>{for(const t of WT.tabs.filter((x,j)=>x.id!==keep&&(!right||j>i)))await wtClose(t.id);wtShow(keep)})()}
function wtMenu(id,x,y){document.querySelector('.wtmenu')?.remove();const t=WT.tabs.find(v=>v.id===id);if(!t)return;
  const i=WT.tabs.indexOf(t),m=document.createElement('div');m.className='wtmenu';
  m.innerHTML=`<button data-m="dup">${ic('copy',13)} Duplicate tab <kbd>Ctrl Shift D</kbd></button><div class="wtsep"></div>
    <button data-m="close">${ic('x',13)} Close tab</button><button data-m="others" ${WT.tabs.length<2?'disabled':''}>Close other tabs</button>
    <button data-m="right" ${i>=WT.tabs.length-1?'disabled':''}>Close tabs to the right</button>`;
  document.body.appendChild(m);const r=m.getBoundingClientRect();m.style.left=Math.min(x,innerWidth-r.width-8)+'px';m.style.top=Math.min(y,innerHeight-r.height-8)+'px';
  const off=e=>{if(!m.contains(e.target)){m.remove();removeEventListener('pointerdown',off,true)}};setTimeout(()=>addEventListener('pointerdown',off,true));
  m.onclick=e=>{const b=e.target.closest('[data-m]');if(!b||b.disabled)return;m.remove();removeEventListener('pointerdown',off,true);
    ({dup:()=>wtDup(id),close:()=>wtClose(id),others:()=>wtCloseMany(id),right:()=>wtCloseMany(id,true)})[b.dataset.m]()}}
window.wtDupFrame=w=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t)wtDup(t.id)};
window.wtCloseFrame=w=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t)wtClose(t.id)};
window.wtLabel=(w,server,page)=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t&&server&&(t.server!==server||t.page!==page)){t.server=server;t.page=page;wtRender();wtSave()}};
function wtRender(){const el=$('#wtabs');el.classList.toggle('hidden',!WT.tabs.length);if(!WT.tabs.length){el.innerHTML='';return}
  const st=n=>{const f=S.fleet.find(x=>x.name===n);return f&&OFF.includes(f.state)?'off':''},kn=c=>{const n=String(c).replace(/^(ctx|ssh):/,'');return n.startsWith('arn:')?n.split('/').pop():n.startsWith('gke_')?n.split('_').pop():n};
  el.innerHTML=`<div class="wt ${WT.cur?'':'on'}" data-wt="0" title="All servers">${ic('server',13)}<b>Servers</b></div>`
    +WT.tabs.map(t=>{const same=WT.tabs.filter(x=>x.server===t.server&&x.page===t.page),no=same.length>1?same.indexOf(t)+1:0;return `<div class="wt ${t.id===WT.cur?'on':''}" data-wt="${t.id}" title="${esc(t.page==='k8s'?kn(t.server):t.server)}${no?' #'+no:''} · ${PGT[t.page]} (right-click: duplicate / close others · middle-click closes)"><span class="d ${t.page==='k8s'?'':st(t.server)}"></span>${ic(t.page==='pm2'?'bolt':t.page==='k8s'?'k8s':'box',12)}<b>${esc(t.page==='k8s'?kn(t.server):t.server)}</b>${(fleetTag(t.server)||{}).c?`<span class="tgd" style="--tg:${tagCol(fleetTag(t.server))}" title="${esc(fleetTag(t.server).l||fleetTag(t.server).c)}"></span>`:''}${no?`<span class="wtno">${no}</span>`:''}<span class="x" data-wx="${t.id}">${ic('x',11)}</span></div>`}).join('')
    +`<span class="wtadd" id="wtadd" title="Open a server in a new tab">${ic('plus',14)}</span>`}
$('#wtabs').addEventListener('click',e=>{const x=e.target.closest('[data-wx]');if(x){e.stopPropagation();return wtClose(+x.dataset.wx)}
  if(e.target.closest('#wtadd'))return wtPick();const t=e.target.closest('[data-wt]');if(t)wtShow(+t.dataset.wt||null)});
$('#wtabs').addEventListener('contextmenu',e=>{const t=e.target.closest('[data-wt]');if(t&&+t.dataset.wt){e.preventDefault();wtMenu(+t.dataset.wt,e.clientX,e.clientY)}});
$('#wtabs').addEventListener('auxclick',e=>{const t=e.button===1&&e.target.closest('[data-wt]');if(t&&+t.dataset.wt){e.preventDefault();wtClose(+t.dataset.wt)}});
async function wtPick(){if(S.page==='k8s'&&!EMBED)return wtPickK8s();let list=S.fleet;if(S.layoutPage!==S.page||!list.length){try{const j=await api('/api/servers',{page:S.page});applyPage(j);list=S.fleet}catch(e){toast(esc(e.message),'bad');return}}
  modal(`<h3>${ic('plus',18)} Open a server in a new tab</h3><div class="search" style="margin:8px 0"><span>${ic('search',14)}</span><input id="wtq" placeholder="Filter servers…" autocomplete="off"></div>
    <div id="wtl" class="fblist" style="max-height:50vh"></div><div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`);
  const draw=()=>{const q=$('#wtq').value.toLowerCase();$('#wtl').innerHTML=list.filter(s=>!q||(s.name+' '+(s.host||'')).toLowerCase().includes(q)).map(s=>
    `<div class="dbrow" data-pick="${esc(s.name)}" style="cursor:pointer;grid-template-columns:14px minmax(140px,1fr) auto"><span class="d" style="width:8px;height:8px;border-radius:50%;background:${OFF.includes(s.state)?'var(--bad)':'var(--ok)'}"></span><span><b>${esc(s.name)}</b> <span class="dim small mono">${esc(s.host||'')}</span></span>${WT.tabs.some(t=>t.server===s.name&&t.page===S.page)?`<button class="btn ghost sm" data-dup="${esc(s.name)}" title="Open one more tab of this server">${ic('plus',12)} Another tab</button>`:'<span></span>'}</div>`).join('')||'<div class="mut small" style="padding:12px">No servers</div>'};
  draw();$('#wtq').oninput=draw;$('#wtq').focus();$('#mno').onclick=closeModal;
  $('#wtq').onkeydown=e=>{if(e.key==='Enter'){const f=$('#wtl [data-pick]');if(f)f.click()}};
  $('#wtl').onclick=e=>{const d=e.target.closest('[data-dup]');if(d){e.stopPropagation();closeModal();return wtOpen(d.dataset.dup,S.page,true,null,true)}
    const r=e.target.closest('[data-pick]');if(r){closeModal();wtOpen(r.dataset.pick)}}}
async function wtPickK8s(){let cl;try{cl=(await api('/api/k8s_clusters')).clusters.filter(c=>!c.hidden)}catch(e){toast(esc(e.message),'bad');return}
  const kn=n=>n.startsWith('arn:')?n.split('/').pop():n.startsWith('gke_')?n.split('_').pop():n;
  modal(`<h3>${ic('plus',18)} Open a cluster in a new tab</h3><div class="search" style="margin:8px 0"><span>${ic('search',14)}</span><input id="wtq" placeholder="Filter clusters…" autocomplete="off"></div>
    <div id="wtl" class="fblist" style="max-height:50vh"></div><div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`);
  const draw=()=>{const q=$('#wtq').value.toLowerCase();$('#wtl').innerHTML=cl.filter(c=>!q||(c.name+' '+c.sub).toLowerCase().includes(q)).map(c=>
    `<div class="dbrow" data-pick="${esc(c.id)}" style="cursor:pointer;grid-template-columns:18px minmax(140px,1fr) auto">${ic('k8s',14)}<span><b>${esc(kn(c.name))}</b> <span class="dim small">${esc(c.sub)}</span></span>${WT.tabs.some(t=>t.page==='k8s'&&t.server===c.id)?`<button class="btn ghost sm" data-dup="${esc(c.id)}" title="Open one more tab of this cluster">${ic('plus',12)} Another tab</button>`:'<span></span>'}</div>`).join('')||'<div class="dim" style="padding:14px">No clusters</div>'};
  draw();$('#wtq').oninput=draw;$('#wtq').focus();$('#mno').onclick=closeModal;
  $('#wtl').onclick=e=>{const d=e.target.closest('[data-dup]');if(d){e.stopPropagation();closeModal();return wtOpen(d.dataset.dup,'k8s',true,null,true)}
    const r=e.target.closest('[data-pick]');if(r){closeModal();wtOpen(r.dataset.pick,'k8s')}}}
function wtRestore(){let v;try{v=JSON.parse(localStorage.getItem('adheera.tabs'))}catch(_){}if(!v||!Array.isArray(v.tabs))return;
  v.tabs.forEach(t=>{if(t&&t.server)WT.tabs.push({id:++WT.n,server:String(t.server),page:['pm2','k8s'].includes(t.page)?t.page:'docker',frame:null})});
  wtRender();const c=WT.tabs[v.cur];if(c)wtShow(c.id)}

const TAGC={red:'#ff4d6d',orange:'#ff9a4d',yellow:'#f5c518',green:'#22c98e',blue:'#4f8bff',purple:'#a855f7',gray:'#8a8fa8'};
function tagCol(t){return t&&t.c?TAGC[t.c]:'var(--mut)'}
function tagChip(t){if(!t||(!t.c&&!t.l))return'';return t.l?`<span class="tlabel" style="--tg:${tagCol(t)}">${esc(t.l)}</span>`:`<span class="tlabel dot" style="--tg:${tagCol(t)}"></span>`}
function fleetTag(n){const f=S.fleet.find(x=>x.name===n);return f&&f.tag}

// ---------- home ----------
let HC=document.documentElement.dataset.hc!=='0';   // check every server when the home page opens
const notChecked=s=>!HC&&s.state==='unknown';
async function loadHome(check){
  if(S.page==='k8s')return k8Home();
  setView('home');renderPTabs();const pg=S.page;
  if(!S.layout||S.layoutPage!==pg)$('#home').innerHTML=`<div class="hero" style="margin-bottom:22px"><div><h1 style="font-size:24px;margin:0">${PGT[pg]} servers</h1><p class="mut small" style="margin-top:4px">${HC?'<span class="spin"></span> checking servers…':'loading…'}</p></div></div>
    <div class="grid">${'<div class="sk" style="height:230px"></div>'.repeat(3)}</div>`;
  try{const j=await api('/api/servers',{page:pg,check:!!check});if(S.page!==pg)return;applyPage(j);if(j.homecheck!=null)HC=j.homecheck;if(HC||check)S.lastCheck=new Date()}catch(e){toast(esc(e.message),'bad');return}
  renderHome();bgScan(check);
}
const PGT={docker:'Docker',pm2:'PM2',k8s:'Kubernetes'};
function applyPage(j){S.layout=j.layout;S.layoutPage=S.page;S.known=(j.known||[]).sort((a,b)=>byName(a.name,b.name));S.fleet=(j.servers||[]).sort((a,b)=>byName(a.name,b.name))}
function mergeFleet(list){const by=Object.fromEntries((list||[]).map(x=>[x.name,x]));S.fleet=S.fleet.map(x=>by[x.name]||x)}
function renderPTabs(){$$('#ptabs a').forEach(a=>a.classList.toggle('on',a.dataset.pg===S.page))}
$('#ptabs').onclick=async e=>{const a=e.target.closest('[data-pg]');if(!a)return;if(!EMBED&&WT.cur)wtShow(null);
  if(a.dataset.pg===S.page&&(S.view==='home'||S.view==='k8s'&&!K.cid))return;if(!await closeDetail())return;if(S.view==='k8s'&&!await k8CloseD())return;
  S.page=a.dataset.pg;S.hgroup=null;S.hq='';S.sel=null;S.hstate=null;try{localStorage.setItem('adheera.page',S.page)}catch(_){}S.fleet=[];S.layout=null;loadHome()};
let scanning=false;
async function bgScan(check){const pg=S.page,may=s=>HC||check||s.keep;   // status check off: leave the other servers alone
  const names=S.fleet.filter(s=>s.state!=='unreachable'&&s.state!=='unknown'&&may(s)).map(s=>s.name);if(!names.length)return;
  if(pg==='pm2'){await Promise.all(S.fleet.filter(s=>s.state!=='unreachable'&&s.m&&s.m.pm2&&may(s)).map(async s=>{
      try{const j=await raw('/api/pm2',{server:s.name});if(j.ok){S.pm2[s.name]=j.pm2;if(S.view==='home'&&S.page==='pm2')renderHome(true)}}catch(_){}}));return}
  if(scanning)return;scanning=true;
  try{const j=await api('/api/scan',{servers:names});S.containers=j.containers;mergeFleet(j.servers);if(S.view==='home'&&S.page===pg)renderHome(true)}catch(e){}
  scanning=false}
function pmSum(n){const d=S.pm2[n];if(!d)return null;const v=pmVisible(d),ps=v.flatMap(x=>x.procs);
  return{on:ps.filter(pRun).length,all:ps.length,locked:v.filter(x=>x.locked).length}}
function renderHome(quiet){
  if(quiet&&(S.drag||!$('#modal').classList.contains('hidden'))){S.homeDirty=true;return}
  const L=S.layout||{ungrouped:[],groups:[]},by=Object.fromEntries(S.fleet.map(s=>[s.name,s]));
  const t=S.lastCheck?S.lastCheck.toLocaleTimeString():'';let i=0;
  const hadFocus=document.activeElement&&document.activeElement.id==='hq',caret=hadFocus?document.activeElement.selectionStart:0;
  if(S.hgroup&&!L.groups.some(g=>g.name===S.hgroup))S.hgroup=null;
  const tiles=(names,g)=>`<div class="tgrid">${names.filter(n=>by[n]).sort(byName).map(n=>stile(by[n],++i)).join('')}
      ${g!==null?`<div class="stile ttile-add" data-addg="${esc(g)}" style="--d:${(++i)*25}ms">${ic('plus',16)} <b>Add server${g?` to ${esc(g)}`:''}</b></div>`:''}</div>`;
  const online=names=>names.filter(n=>by[n]&&!OFF.includes(by[n].state)&&!notChecked(by[n])).length;
  const empty=!L.ungrouped.length&&!L.groups.length,q=(S.hq||'').toLowerCase().trim();
  let body;
  const SF={off:['offline',s=>OFF.includes(s.state)&&!notChecked(s)],locked:['locked (sudo password needed)',s=>s.state==='need_password'],nc:['not checked',s=>notChecked(s)]};
  if(S.hstate&&SF[S.hstate]&&!q){const [lbl,f]=SF[S.hstate],all=[...L.ungrouped,...L.groups.flatMap(g=>g.servers)].filter(n=>by[n]&&f(by[n]));
    body=`<div class="thd" style="display:flex;align-items:center;gap:8px">${all.length} ${lbl} server${all.length==1?'':'s'} <button class="btn ghost sm" data-hclr>${ic('x',12)} Show all</button></div>${all.length?tiles(all,null):''}`}
  else if(q){const all=[...L.ungrouped,...L.groups.flatMap(g=>g.servers)].filter(n=>by[n]&&(n.toLowerCase().includes(q)||(by[n].host||'').toLowerCase().includes(q)));
    body=`<div class="thd">${all.length} server${all.length==1?'':'s'} matching “${esc(S.hq)}”</div>${all.length?tiles(all,null):''}`}
  else if(S.hgroup){const gi=L.groups.findIndex(g=>g.name===S.hgroup),g=L.groups[gi],subs=subsOf(L,g.name),all=gAll(L,g);
    const first=!L.groups.slice(0,gi).some(x=>(x.parent||'')===(g.parent||''));
    body=`<div class="ghead"><button class="icon-btn" data-gback="${esc(g.parent||'')}" title="${g.parent?'Back to '+esc(g.parent):'Back to all groups'}">${ic('back',16)}</button>
      <h2><span class="gico" ${g.color?`style="background:color-mix(in srgb,${TAGC[g.color]} 18%,transparent);color:${TAGC[g.color]}"`:''}>${g.icon?`<span class="gemo">${esc(g.icon)}</span>`:ic('folder',16)}</span>${gPath(L,g.parent).map(p=>`<span class="gpar" data-opg="${esc(p)}" title="Open ${esc(p)}">${esc(p)}</span><span class="gsep">›</span>`).join('')}<span class="gnm">${esc(g.name)}</span></h2><span class="gcount"><span style="color:var(--ok)">●</span> ${online(all)}/${all.length} online</span><span class="grow"></span>
      <span class="gacts">${first?'':`<button class="btn ghost sm" data-gact="up" data-g="${esc(g.name)}" title="Show this group earlier in the list">${ic('up',13)} Move up</button>`}
      ${gPath(L,g.name).length>=GDEPTH?'':`<button class="btn ghost sm" data-gact="sub" data-g="${esc(g.name)}" title="Make a group inside ${esc(g.name)}">${ic('folder',13)} New subgroup</button>`}
      <button class="btn ghost sm" data-gact="gmove" data-g="${esc(g.name)}" title="Put ${esc(g.name)} (with its servers and subgroups) inside another group, or make it a top-level group">${ic('folder',13)} Move to…</button>
      <button class="btn ghost sm" data-gact="run" data-g="${esc(g.name)}" title="Run a command on all servers of this group${subs.length?' and its subgroups':''}">${ic('play',12)} Run on all</button>
      <button class="btn ghost sm" data-gact="style" data-g="${esc(g.name)}" title="Colour and icon of this group">${ic('tagi',13)} Colour & icon</button>
      <button class="btn ghost sm" data-gact="ren" data-g="${esc(g.name)}">${ic('edit',13)} Rename</button>
      <button class="btn ghost sm" data-gact="del" data-g="${esc(g.name)}">${ic('x',13)} Delete ${g.parent?'subgroup':'group'}</button></span></div>
      ${subs.length?`<section class="gsec"><div class="thd">Subgroups <span class="gcount">${subs.length}</span></div><div class="tgrid">${subs.map(x=>gtile(x,by,++i)).join('')}</div></section>
      <section class="gsec"><div class="thd">${g.servers.length?'Servers directly in '+esc(g.name):'Servers'} <span class="gcount">${g.servers.length}</span></div>${tiles(g.servers,g.name)}</section>`:tiles(g.servers,g.name)}`}
  else{const top=L.groups.filter(g=>!g.parent);body=`${homeWidgets(L,by)}${top.length?`<section class="gsec"><div class="thd">Groups <span class="gcount">${top.length}</span></div><div class="tgrid">${top.map(g=>gtile(g,by,++i)).join('')}</div></section>`:''}
    ${L.ungrouped.length||!L.groups.length?`<section class="gsec" data-dropg=""><div class="thd">${L.groups.length?'Servers not in a group':'Servers'} <span class="gcount">${L.ungrouped.length}</span></div>${tiles(L.ungrouped,'')}</section>`:''}`}
  $('#home').innerHTML=`
  <div class="hero" style="align-items:center;margin-bottom:18px"><div>
      <h1 style="font-size:24px;margin:0;letter-spacing:-.4px;display:flex;align-items:center;gap:10px">${ic(S.page==='pm2'?'bolt':'box',22)} ${PGT[S.page]} servers</h1>
      <p class="mut small" style="margin-top:4px">${S.hgroup?'Click a server to open it in its own tab':'Click a group to see its servers, or a server to open it in a tab'}${HC?(t?' · last checked '+t:''):` · <span title="Turn it on in Settings → Connections">${ic('plug',11)} status check is off — servers connect only when you open them</span>`}</p></div>
    <div class="hero-actions"><button class="btn ghost" id="hrefresh" title="${HC?'Check all servers again':'Status check is off: this checks all servers once (SSH to each)'}">${ic('restart',15)} ${HC?'Refresh':'Check all now'}</button><button class="btn ghost" id="hio" title="Export your server list to a file, or import servers from a file / pasted list">${ic('upload',15)} Import / Export</button><button class="btn ${S.sel?'primary':'ghost'}" id="hsel" title="Select several servers to move, label, connect or remove them together">${ic('check',15)} ${S.sel?'Done':'Select'}</button><button class="btn" id="hgroup">${ic('folder',15)} New group</button><button class="btn primary" id="hadd">${ic('plus',15)} Add server</button></div></div>
  ${empty?`<div class="empty" style="border:1.5px dashed var(--line2);border-radius:var(--r)"><div class="bigic">${ic(S.page==='pm2'?'bolt':'box',22)}</div><b>No servers on the ${PGT[S.page]} page yet</b>
      <div style="margin:6px 0 16px">Add a server from your SSH config, or a new one.</div><button class="btn primary" data-addg="">${ic('plus',15)} Add server</button></div>`
    :`<div class="search hfilter"><span>${ic('search',15)}</span><input id="hq" placeholder="Filter servers by name or address…" autocomplete="off" value="${esc(S.hq||'')}"></div>${body}`}`;
  const hq=$('#hq');if(hq){hq.oninput=()=>{S.hq=hq.value;renderHome(true)};if(hadFocus){hq.focus();hq.setSelectionRange(caret,caret)}}
  $('#hrefresh').onclick=e=>busy(e.currentTarget,()=>loadHome(true));$('#hadd').onclick=()=>addServer(S.hgroup||'');$('#hio').onclick=openServerIO;$('#hgroup').onclick=newGroup;
  $('#hsel').onclick=()=>selMode(!S.sel);$('#home').classList.toggle('selmode',!!S.sel);selBar();
}
// servers are always shown A→Z, numbers in natural order (web-2 before web-10)
function byName(a,b){return (byName.c||(byName.c=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'}))).compare(a,b)}
const subsOf=(L,n)=>L.groups.filter(g=>g.parent===n),
  gAll=(L,g,seen=new Set())=>seen.has(g.name)?[]:(seen.add(g.name),[...g.servers,...subsOf(L,g.name).flatMap(x=>gAll(L,x,seen))]),
  gPath=(L,n)=>{const out=[];while(n&&!out.includes(n)){const g=L.groups.find(x=>x.name===n);if(!g)break;out.unshift(n);n=g.parent}return out},
  // every group as a tree, depth-first: [{g,depth}]
  gTree=L=>{const out=[],walk=(p,d)=>L.groups.filter(g=>(g.parent||'')===p).forEach(g=>{if(out.some(o=>o.g===g))return;out.push({g,depth:d});walk(g.name,d+1)});walk('',0);return out},
  GDEPTH=10;

// ---------- widgets at the top of the home page ----------
function widgetsOn(){try{return localStorage.getItem('adheera.widgets')!=='0'}catch(_){return true}}
function homeWidgets(L,by){if(!widgetsOn())return'';
  const all=[...new Set([...L.ungrouped,...L.groups.flatMap(g=>g.servers)])].map(n=>by[n]).filter(Boolean);if(!all.length)return'';
  const pm=S.page==='pm2',nc=all.filter(notChecked),ck=all.filter(s=>!notChecked(s)),off=ck.filter(s=>OFF.includes(s.state)),lock=ck.filter(s=>s.state==='need_password'),up=ck.filter(s=>!OFF.includes(s.state));
  let run=0,tot=0,stp=0;
  if(pm){for(const s of up){const p=pmSum(s.name);if(p){run+=p.on;tot+=p.all}}}else{for(const s of up){const c=counts(s);if(c){run+=c.run;tot+=c.all}}}stp=tot-run;
  const top=(f)=>up.map(s=>[s,f(s.m||{})]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1])[0];
  const disk=top(m=>m.disk),cpu=top(m=>cpuPct(m)),mem=top(m=>m.mem);
  const meter=(x,l)=>x?`<div class="wgm" data-open="${esc(x[0].name)}" title="Open ${esc(x[0].name)}"><span class="dim">${l}</span><b class="grow">${esc(x[0].name)}</b><span style="color:${pcol(clamp(x[1]))}">${Math.round(clamp(x[1]))}%</span><i><u style="width:${clamp(x[1])}%;background:${pcol(clamp(x[1]))}"></u></i></div>`:'';
  const bad=off.length+lock.length;
  return `<section class="wgrow">
    <div class="wg"><div class="wgl">${ic('server',14)} Servers</div><div class="wgv"><b style="color:var(--ok)">${up.length}</b><span class="dim">/ ${all.length} online</span></div>
      <div class="wgs">${nc.length?`<a data-wst="nc">${nc.length} not checked</a>`:'all checked'}</div></div>
    <div class="wg ${bad?'wbad':''}" ${off.length?'data-wst="off"':lock.length?'data-wst="locked"':''}><div class="wgl">${ic('alert',14)} Needs attention</div>
      <div class="wgv">${bad?`<b style="color:var(--bad)">${bad}</b><span class="dim">server${bad==1?'':'s'}</span>`:`<b style="color:var(--ok)">${ic('check',18)}</b><span class="dim">all good</span>`}</div>
      <div class="wgs">${off.length?`<a data-wst="off">${off.length} offline</a>`:''}${off.length&&lock.length?' · ':''}${lock.length?`<a data-wst="locked">${lock.length} locked</a>`:''}${bad?'':(ck.length?'every checked server answers':'nothing checked yet')}</div></div>
    <div class="wg"><div class="wgl">${ic(pm?'bolt':'box',14)} ${pm?'PM2 processes':'Containers'}</div><div class="wgv"><b>${run}</b><span class="dim">/ ${tot} running</span></div>
      <div class="wgs">${stp?`<span style="color:var(--warn)">${stp} stopped</span>`:tot?'all running':'—'}</div></div>
    <div class="wg wide"><div class="wgl">${ic('cpu',14)} Busiest servers</div>${meter(disk,'Disk')}${meter(cpu,'CPU')}${meter(mem,'RAM')}${disk||cpu||mem?'':'<div class="wgs">no data yet</div>'}</div>
  </section>`}
function gtile(g,by,i){const L=S.layout,sub=subsOf(L,g.name).length,ss=gAll(L,g).map(n=>by[n]).filter(Boolean),nc=ss.filter(notChecked).length,on=ss.filter(s=>!OFF.includes(s.state)&&!notChecked(s)).length,off=ss.length-on-nc;
  const lock=ss.filter(s=>s.state==='need_password').length,run=S.page==='pm2'?null:ss.reduce((a,s)=>a+((counts(s)||{}).run||0),0);
  const gc=g.color?TAGC[g.color]:'';
  return `<div class="gtile ${gc?'tg':''}" draggable="true" data-dg="${esc(g.name)}" data-opg="${esc(g.name)}" style="--d:${i*25}ms;--tg:${gc||'transparent'}" title="Drag a server here to move it into ${esc(g.name)}; drag the group to change the order"><span class="tic" ${gc?`style="--c:${gc}"`:''}>${g.icon?`<span class="gemo">${esc(g.icon)}</span>`:ic('folder',17)}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(g.name)}</span></div><div class="tsub">${sub?`${sub} subgroup${sub==1?'':'s'} · `:''}${ss.length} server${ss.length==1?'':'s'} · ${nc===ss.length&&ss.length?'<span class="dim">not checked</span>':`<span class="ok">${on} online</span>`}${off?` · <span class="bad">${off} offline</span>`:''}${lock?` · <span class="warn">${lock} locked</span>`:''}${run?` · ${run} running`:''}</div></div>
    <span class="gchev">${ic('chev',16)}</span></div>`}
function stile(s,i){
  const pm=S.page==='pm2',st=pm&&s.state!=='unreachable'?'ok':s.state,off=pm?s.state==='unreachable':OFF.includes(s.state),m=s.m||{},c=counts(s),ps=pm?pmSum(s.name):null;
  let sub;
  if(notChecked(s))return `<div class="stile st-unknown ${s.tag&&s.tag.c?'tg':''} ${S.sel&&S.sel.has(s.name)?'picked':''}" draggable="true" data-ds="${esc(s.name)}" data-open="${esc(s.name)}" style="--d:${i*25}ms;--tg:${tagCol(s.tag)}" title="${esc(s.name)} · ${esc(s.host||'')} · not checked">
    <span class="tic">${ic('server',17)}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(s.name)}</span>${tagChip(s.tag)}${s.protected?`<span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',12)}</span>`:''}</div><div class="tsub dim">Not checked · click to open</div></div>
    <button class="icon-btn kp ${s.keep?'on':''}" data-keep="${esc(s.name)}" title="${s.keep?'Always connected':'Click to keep it connected all the time'}">${ic('plug',15)}</button>
    <button class="icon-btn x" data-menu="${esc(s.name)}" title="Edit, move to group, protect, remove">${ic('more',15)}</button></div>`;
  if(off)sub=`<span class="bad">${esc(STATE[st]||st)}</span> · ${esc(s.error||'not reachable')}`;
  else if(st==='need_password')sub=`<span class="warn">${ic('lock',11)} Locked</span> · click to unlock with sudo`;
  else if(pm)sub=ps?`<span class="ok">${ps.on} online</span> · ${ps.all-ps.on} stopped${ps.locked?` · <span class="warn">${ps.locked} locked</span>`:''}`:m.pm2?'loading…':'No PM2 running';
  else sub=c?`<span class="ok">${c.run} running</span> · ${c.all-c.run} stopped`:m.hasdocker===false?'Docker not installed':'loading…';
  const bar=(p,l)=>{if(p==null)return'';p=clamp(p);return `<i title="${l} ${p}%"><b style="height:${p}%;background:${pcol(p)}"></b></i>`};
  return `<div class="stile st-${st} ${off?'off':''} ${s.tag&&s.tag.c?'tg':''} ${S.sel&&S.sel.has(s.name)?'picked':''}" draggable="true" data-ds="${esc(s.name)}" data-open="${esc(s.name)}" style="--d:${i*25}ms;--tg:${tagCol(s.tag)}" title="${esc(s.name)} · ${esc(s.host||'')}">
    <span class="tic">${ic('server',17)}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(s.name)}</span>${tagChip(s.tag)}${s.protected?`<span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',12)}</span>`:''}</div><div class="tsub">${sub}</div></div>
    ${off?'':`<span class="tmeters" title="CPU · Memory · Disk">${bar(cpuPct(m),'CPU')}${bar(m.mem,'Memory')}${bar(m.disk,'Disk')}</span>`}
    <button class="icon-btn kp ${s.keep?'on':''}" data-keep="${esc(s.name)}" title="${s.keep?'Always connected: the SSH connection stays open all the time (fast). Click to connect only when needed':'Connects only when needed and closes 20s after. Click to keep it connected all the time'}">${ic('plug',15)}</button>
    <button class="icon-btn x" data-menu="${esc(s.name)}" title="Edit, move to group, protect, remove">${ic('more',15)}</button></div>`}
function card(s,i){
  const pm=S.page==='pm2',st=pm&&s.state!=='unreachable'?'ok':s.state;
  const off=pm?s.state==='unreachable':OFF.includes(s.state),m=s.m||{},c=counts(s),cpu=cpuPct(m),ps=pm?pmSum(s.name):null;
  const meta=[m.os&&esc(m.os),pm?(m.pm2&&'pm2 ×'+m.pm2):(m.ver&&'docker '+esc(m.ver)),m.nproc&&m.nproc+' vCPU',m.uptime&&'up '+fmtUp(m.uptime)].filter(Boolean);
  let foot;
  if(pm)foot=ps&&!ps.all&&!ps.locked?`<div class="cbar none"></div><div class="sc-foot"><span>No PM2 processes</span></div>`:ps?`<div class="cbar"><i style="width:${ps.all?ps.on/ps.all*100:0}%"></i></div><div class="sc-foot"><span><b>${ps.on}</b> online</span><span><b>${ps.all-ps.on}</b> stopped</span>${ps.locked?`<span style="color:var(--warn)">${ic('lock',12)} ${ps.locked} locked</span>`:''}</div>`
    :`<div class="cbar none"></div><div class="sc-foot"><span>${m.pm2?`<b>${m.pm2}</b> PM2 daemon${m.pm2==1?'':'s'} · loading…`:'No PM2 running'}</span></div>`;
  else foot=c?`<div class="cbar"><i style="width:${c.all?c.run/c.all*100:0}%"></i></div><div class="sc-foot"><span><b>${c.run}</b> running</span><span><b>${c.all-c.run}</b> stopped</span></div>`
    :m.hasdocker===false?`<div class="cbar none"></div><div class="sc-foot"><span>Docker not installed</span></div>`
    :`<div class="cbar none"></div><div class="sc-foot">${s.state==='need_password'?`<span style="color:var(--warn)">${ic('lock',13)} Click to unlock with sudo password</span>`:'<span>container counts loading…</span>'}</div>`;
  return `<div class="scard st-${st} ${off?'off':''}" data-open="${esc(s.name)}" style="--d:${i*55}ms">
    <div class="sc-top"><span class="pulse"></span><div class="grow" style="min-width:0"><div class="sc-name">${esc(s.name)}${s.protected?` <span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',13)}</span>`:''}</div><div class="sc-host">${esc(s.host||'')}</div></div>
      <span class="tag">${st==='need_password'?ic('lock',11):''}${STATE[st]||st}</span>
      <button class="icon-btn x" data-menu="${esc(s.name)}" title="Move to group / remove server">${ic('more',16)}</button></div>
    ${off?`<div class="sc-err">${esc(s.error||'Not reachable')}</div><div class="mut small">Check VPN / firewall / SSH</div>`:`
    <div class="rings">${ring(cpu,'CPU')}${ring(m.mem,'MEMORY')}${ring(m.disk,'DISK')}</div>${foot}`}
    ${meta.length?`<div class="sc-meta">${meta.map(x=>`<span class="pill">${x}</span>`).join('')}</div>`:''}
  </div>`}
let menuAt=0;
$('#home').addEventListener('pointerdown',e=>{const mn=e.target.closest('[data-menu]');if(!mn||e.button!==0)return;
  e.preventDefault();e.stopPropagation();menuAt=Date.now();serverMenu(mn.dataset.menu)},true);
$('#home').addEventListener('click',async e=>{
  if(Date.now()-menuAt<1500){e.stopPropagation();return}
  const kp=e.target.closest('[data-keep]');if(kp){e.stopPropagation();return toggleKeep(kp.dataset.keep)}
  const mn=e.target.closest('[data-menu]'),ga=e.target.closest('[data-gact]'),ad=e.target.closest('[data-addg]'),op=e.target.closest('[data-open]');
  if(mn){e.stopPropagation();return serverMenu(mn.dataset.menu)}
  const og=e.target.closest('[data-opg]');if(og){S.hgroup=og.dataset.opg;S.hq='';renderHome(true);window.scrollTo(0,0);return}
  const ws=e.target.closest('[data-wst]');if(ws&&!e.target.closest('[data-open]')){S.hstate=ws.dataset.wst;renderHome(true);return}
  if(e.target.closest('[data-hclr]')){S.hstate=null;renderHome(true);return}
  const gb=e.target.closest('[data-gback]');if(gb){S.hgroup=gb.dataset.gback||null;renderHome(true);return}
  if(ga){const g=ga.dataset.g,a=ga.dataset.gact;
    if(a==='col'){S.gcol[S.page+':'+g]=!S.gcol[S.page+':'+g];renderHome(true)}
    else if(a==='up')layoutOp('group_up',{group:g});
    else if(a==='add')addServer(g);
    else if(a==='run'){const G=S.layout.groups.find(x=>x.name===g);openRun(G?gAll(S.layout,G):[])}
    else if(a==='sub')newGroup(g);
    else if(a==='gmove')groupMoveMenu(ga,g);
    else if(a==='style')styleGroup(g);
    else if(a==='ren')renameGroup(g);
    else if(a==='del'){const G=S.layout.groups.find(x=>x.name===g)||{},ns=subsOf(S.layout,g).length;
      if(await confirmBox(`Delete ${G.parent?'subgroup':'group'} <b>${esc(g)}</b>? Its servers move to <b>${esc(G.parent||'Ungrouped')}</b>${ns?` and its ${ns} subgroup${ns==1?'':'s'} ${G.parent?`move${ns==1?'s':''} into <b>${esc(G.parent)}</b>`:`become${ns==1?'s a':''} normal group${ns==1?'':'s'}`}`:''} — nothing changes on the servers.`,'Delete '+(G.parent?'subgroup':'group'),true)){
        await layoutOp('group_delete',{group:g}).catch(()=>{});if(S.hgroup===null||S.hgroup===g){S.hgroup=G.parent||null;renderHome(true)}}}
    return}
  if(ad)return addServer(ad.dataset.addg);
  if(S.sel&&op){e.preventDefault();e.stopPropagation();const n=op.dataset.open;S.sel.has(n)?S.sel.delete(n):S.sel.add(n);op.classList.toggle('picked',S.sel.has(n));selBar();return}
  if(op&&(e.ctrlKey||e.metaKey)&&!EMBED){e.preventDefault();return wtOpen(op.dataset.open)}
  if(op){const s=S.fleet.find(x=>x.name===op.dataset.open);
    if(S.page==='pm2'){if(s&&s.state==='unreachable'){toast(`<b>${esc(s.name)}</b>: ${esc(s.error||'offline')}`,'bad',6000);return}return wtOpen(op.dataset.open)}
    if(s&&OFF.includes(s.state)){toast(`<b>${esc(s.name)}</b>: ${esc(s.error||STATE[s.state])}`,'bad',6000);return}
    if(s&&s.state==='need_password'&&!s.unlocked&&!await askSudo(s.name))return;
    wtOpen(op.dataset.open)}
});
async function toggleKeep(name){const s=S.fleet.find(x=>x.name===name);if(!s)return;const on=!s.keep;
  try{await api('/api/keep',{server:name,on});for(const x of S.fleet)if(x.name===name)x.keep=on;renderHome(true);
    toast(on?`${ic('plug',14)} <b>${esc(name)}</b> stays connected all the time`:`<b>${esc(name)}</b> connects only when needed now`,'ok')}catch(e){toast(esc(e.message),'bad')}}

// ---------- group colour & icon ----------
const GEMO=['🚀','🔥','🟢','🟡','🔴','🔵','🧪','🛠️','💾','🌐','☁️','🏢','🏠','🔒','⚡','📦','🐳','🧩','💼','🎯','⭐','🛒','📊','🇮🇳'];
function styleGroup(name){const g=(S.layout.groups||[]).find(x=>x.name===name);if(!g)return;let c=g.color||'',icn=g.icon||'';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('tagi',18)}</span> Colour & icon · ${esc(name)}</h3>
    <label>Colour</label><div class="swrow" id="gs_c">${['',...Object.keys(TAGC)].map(k=>`<button class="sw ${k?'':'none'} ${k===c?'on':''}" data-c="${k}" style="--tg:${k?TAGC[k]:'transparent'}" title="${k||'No colour'}"></button>`).join('')}</div>
    <label>Icon</label><div class="emgrid" id="gs_e"><button class="emb ${icn?'':'on'}" data-e="" title="Folder (default)">${ic('folder',16)}</button>${GEMO.map(x=>`<button class="emb ${x===icn?'on':''}" data-e="${x}">${x}</button>`).join('')}</div>
    <div class="row" style="margin-top:10px;gap:8px;align-items:center"><span class="small dim">or type / paste any emoji:</span><input id="gs_cu" maxlength="8" style="width:80px;flex:none" value="${icn&&!GEMO.includes(icn)?esc(icn):''}"></div>
    <div class="row end" style="margin-top:10px"><span id="gs_err" class="err grow"></span><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',14)} Save</button></div></div>`);
  $$('#gs_c [data-c]').forEach(b=>b.onclick=()=>{c=b.dataset.c;$$('#gs_c [data-c]').forEach(x=>x.classList.toggle('on',x===b))});
  $$('#gs_e [data-e]').forEach(b=>b.onclick=()=>{icn=b.dataset.e;$('#gs_cu').value='';$$('#gs_e [data-e]').forEach(x=>x.classList.toggle('on',x===b))});
  $('#gs_cu').oninput=e=>{icn=e.target.value.trim();$$('#gs_e [data-e]').forEach(x=>x.classList.toggle('on',x.dataset.e===icn))};
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{try{const j=await api('/api/layout',{page:S.page,op:'group_style',group:name,color:c,icon:icn});applyPage(j);closeModal();renderHome(true)}catch(e){$('#gs_err').textContent=e.message}}}

// ---------- drag & drop on the home page ----------
let dropEl=null;
function dropTarget(e){const d=S.drag;if(!d||!S.layout)return null;
  const g=e.target.closest('[data-dg]'),bk=e.target.closest('[data-gback]'),ug=e.target.closest('[data-dropg]');
  if(d.t==='s'){if(g)return{el:g,group:g.dataset.dg};if(bk)return{el:bk,group:bk.dataset.gback||''};if(ug)return{el:ug,group:''};return null}
  if(!g||g.dataset.dg===d.name)return null;
  const G=S.layout.groups,a=G.find(x=>x.name===d.name),b=G.find(x=>x.name===g.dataset.dg);
  if(!a||!b||(a.parent||'')!==(b.parent||''))return null;
  const lvl=G.filter(x=>(x.parent||'')===(a.parent||'')),ia=lvl.indexOf(a),ib=lvl.indexOf(b);
  return{el:g,before:ia<ib?((lvl[ib+1]||{}).name||''):b.name}}
function dndEnd(){S.drag=null;document.body.classList.remove('dnd');if(dropEl){dropEl.classList.remove('dropok');dropEl=null}
  if(S.homeDirty&&$('#modal').classList.contains('hidden')){S.homeDirty=false;renderHome(true)}}
$('#home').addEventListener('dragstart',e=>{const sv=e.target.closest('[data-ds]'),gg=e.target.closest('[data-dg]');
  if(sv){const n=sv.dataset.ds;S.drag={t:'s',names:S.sel&&S.sel.has(n)?[...S.sel]:[n]}}else if(gg)S.drag={t:'g',name:gg.dataset.dg};else return;
  e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text/plain',S.drag.names?S.drag.names.join(','):S.drag.name)}catch(_){}
  setTimeout(()=>document.body.classList.add('dnd'))});
$('#home').addEventListener('dragover',e=>{const t=dropTarget(e);if(dropEl&&(!t||t.el!==dropEl)){dropEl.classList.remove('dropok');dropEl=null}
  if(!t)return;e.preventDefault();e.dataTransfer.dropEffect='move';if(!dropEl){dropEl=t.el;dropEl.classList.add('dropok')}});
$('#home').addEventListener('drop',async e=>{const t=dropTarget(e),d=S.drag;if(!t||!d)return dndEnd();e.preventDefault();dndEnd();
  if(d.t==='g')return layoutOp('group_move',{group:d.name,before:t.before}).catch(()=>{});
  const L=S.layout,inG=n=>t.group?((L.groups.find(x=>x.name===t.group)||{servers:[]}).servers.includes(n)):L.ungrouped.includes(n),names=d.names.filter(n=>!inG(n));
  if(!names.length)return;
  try{await layoutOp('move_many',{servers:names,group:t.group});if(S.sel)S.sel.clear();renderHome(true);
    toast(`${names.length>1?names.length+' servers':esc(names[0])} → <b>${esc(t.group||'Ungrouped')}</b>`,'ok')}catch(_){}});
$('#home').addEventListener('dragend',dndEnd);

// ---------- select several servers on the home page ----------
function selMode(on){S.sel=on?new Set():null;renderHome(true);selBar()}
addEventListener('keydown',e=>{if(e.key==='Escape'&&!e.defaultPrevented&&S.sel&&$('#modal').classList.contains('hidden')&&!LOCKUI)selMode(false)});
function selBar(){let b=$('#selbar');if(EMBED||!S.sel||S.view!=='home'){if(b)b.remove();$('#sbmm')?._close();return}
  if(!b){b=document.createElement('div');b.id='selbar';document.body.appendChild(b)}
  const n=S.sel.size,L=S.layout||{groups:[]},dis=n?'':'disabled',names=[...S.sel];
  b.innerHTML=`<span class="small"><b style="font-size:14px">${n}</b> selected</span><span class="sep"></span>
    <button class="btn ghost sm" id="sb_move" ${dis} title="Move the selected servers to a group">${ic('folder',13)} Move to… ▾</button>
    <button class="btn ghost sm" id="sb_kon" ${dis} title="Keep their SSH connection open all the time">${ic('plug',13)} Always connected</button>
    <button class="btn ghost sm" id="sb_koff" ${dis} title="Connect only when needed">Connect when needed</button>
    <span class="swrow" id="sb_tag" title="Colour label">${['',...Object.keys(TAGC)].map(c=>`<button class="sw ${c?'':'none'}" data-tc="${c}" style="--tg:${c?TAGC[c]:'transparent'}" title="${c?'Colour label: '+c:'Remove colour label'}" ${dis}></button>`).join('')}</span>
    <button class="btn ghost sm" id="sb_rm" style="color:var(--bad)" ${dis}>${ic('x',13)} Remove from page</button><span class="sep"></span>
    <button class="btn ghost sm" id="sb_all">Select all</button><button class="btn primary sm" id="sb_done">Done</button>`;
  const after=(msg)=>{renderHome(true);toast(msg,'ok')};
  $('#sb_done').onclick=()=>selMode(false);
  $('#sb_all').onclick=()=>{const vis=$$('#home [data-ds]').map(x=>x.dataset.ds);const all=vis.every(x=>S.sel.has(x));vis.forEach(x=>all?S.sel.delete(x):S.sel.add(x));renderHome(true)};
  $('#sb_move').onclick=e=>sbMoveMenu(e.currentTarget);
  const keep=async on=>{let ok=0;for(const x of names){try{await api('/api/keep',{server:x,on});ok++;for(const f of S.fleet)if(f.name===x)f.keep=on}catch(err){toast(esc(err.message),'bad')}}
    after(on?`${ok} server${ok==1?'':'s'} always connected`:`${ok} server${ok==1?'':'s'} connect only when needed`)};
  $('#sb_kon').onclick=()=>keep(true);$('#sb_koff').onclick=()=>keep(false);
  $$('#sb_tag [data-tc]').forEach(x=>x.onclick=async()=>{const c=x.dataset.tc;for(const nm of names){const f=S.fleet.find(z=>z.name===nm)||{};
      try{const j=await api('/api/tag',{server:nm,c,l:(f.tag&&f.tag.l)||''});for(const z of S.fleet)if(z.name===nm)z.tag=j.tag}catch(err){toast(esc(err.message),'bad')}}
    if(typeof wtRender==='function')wtRender();after(c?`Colour label set on ${names.length} server${names.length==1?'':'s'}`:'Colour label removed')});
  $('#sb_rm').onclick=async()=>{if(!await confirmBox(`Remove <b>${names.length}</b> server${names.length==1?'':'s'} from the ${PGT[S.page]} page? Nothing changes on the servers — you can add them back any time.`,'Remove',true))return;
    try{await layoutOp('remove_many',{servers:names});S.sel.clear();after(`${names.length} server${names.length==1?'':'s'} removed from the ${PGT[S.page]} page`)}catch(_){}}}
// a real menu (not a native <select>): the bar is rebuilt on every refresh, which broke an open dropdown
// and picked whatever group the mouse was over
function sbMoveMenu(btn){treeMenu(btn,'Ungrouped',null,async g=>{const names=[...(S.sel||[])];if(!names.length)return;
  try{await layoutOp('move_many',{servers:names,group:g});S.sel&&S.sel.clear();renderHome(true);toast(`${names.length} server${names.length==1?'':'s'} → <b>${esc(g||'Ungrouped')}</b>`,'ok')}catch(_){}})}
// "Move to…" of a group: every group except itself and its own subgroups
function groupMoveMenu(btn,name){const L=S.layout||{groups:[]},cur=(L.groups.find(x=>x.name===name)||{}).parent||'';
  treeMenu(btn,'Top level (no parent group)',g=>g.name!==name&&!gPath(L,g.name).includes(name),async to=>{if(to===cur)return;
    try{await layoutOp('group_parent',{group:name,parent:to});S.hgroup=name;renderHome(true);toast(`<b>${esc(name)}</b> → ${to?`inside <b>${esc(gPath(S.layout,to).join(' › '))}</b>`:'top level'}`,'ok')}catch(_){}},cur)}
function treeMenu(btn,rootLabel,filt,pick,cur){if($('#sbmm')){$('#sbmm')._close();return}const L=S.layout||{groups:[]};
  const m=document.createElement('div');m.className='wtmenu';m.id='sbmm';m.style.cssText='max-height:min(60vh,420px);overflow:auto';
  const o=(v,t,d)=>`<button data-g="${esc(v)}" style="padding-left:${10+(d||0)*16}px${cur!=null&&v===cur?';color:var(--at);font-weight:650':''}" title="${esc(gPath(L,v).join(' › ')||rootLabel)}">${ic('folder',13)} ${t}${cur!=null&&v===cur?' <span class="dim small" style="margin-left:auto">current</span>':''}</button>`;
  const tr=gTree(L).filter(({g})=>!filt||filt(g));
  m.innerHTML=o('',rootLabel)+(tr.length?'<div class="wtsep"></div>':'')+tr.map(({g,depth})=>o(g.name,esc(g.name),depth)).join('');
  document.body.appendChild(m);const r=btn.getBoundingClientRect(),mr=m.getBoundingClientRect();
  m.style.left=Math.max(8,Math.min(r.left,innerWidth-mr.width-8))+'px';m.style.top=(r.top-mr.height-6>=8?r.top-mr.height-6:Math.min(r.bottom+6,innerHeight-mr.height-8))+'px';
  const close=()=>{m.remove();removeEventListener('pointerdown',off,true);removeEventListener('keydown',esc_,true)};
  m._close=close;const off=e=>{if(!m.contains(e.target)&&!btn.contains(e.target))close()};
  const esc_=e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close()}};
  setTimeout(()=>{addEventListener('pointerdown',off,true);addEventListener('keydown',esc_,true)});
  m.onclick=e=>{const b=e.target.closest('[data-g]');if(!b)return;close();pick(b.dataset.g)}}
async function layoutOp(op,extra){
  try{const j=await api('/api/layout',{page:S.page,op,...extra});applyPage(j);renderHome(true);return j}
  catch(e){toast(esc(e.message),'bad');throw e}}
function groupSelect(sel){const L=S.layout||{groups:[]};
  const o=({g,depth})=>`<option value="${esc(g.name)}" ${g.name===sel?'selected':''}>${'\u00a0\u00a0\u00a0'.repeat(depth)}${depth?'› ':''}${esc(g.name)}</option>`;
  return `<select id="as_group" style="width:100%"><option value="">Ungrouped</option>${gTree(L).map(o).join('')}<option value="__new">+ New group…</option></select>
    <input id="as_gnew" class="hidden" placeholder="New group name, e.g. Production" style="margin-top:8px">`}
function wireGroupSelect(){$('#as_group').onchange=e=>{$('#as_gnew').classList.toggle('hidden',e.target.value!=='__new');if(e.target.value==='__new')$('#as_gnew').focus()}}
function groupValue(){const v=$('#as_group').value;return v==='__new'?$('#as_gnew').value.trim():v}
function nameModal(title,label,val,okTxt){return new Promise(res=>{
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('folder',18)}</span> ${title}</h3>
    <label>${label}</label><input id="gname" value="${esc(val||'')}" placeholder="e.g. Production, Staging, Clients"><div id="gerr" class="err" style="margin-top:8px"></div>
    <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${okTxt}</button></div></div>`);
  const go=()=>{const v=$('#gname').value.trim();if(!v){$('#gerr').textContent='Enter a name';return}closeModal();res(v)};
  $('#myes').onclick=go;$('#gname').onkeydown=e=>{if(e.key==='Enter')go()};$('#mno').onclick=()=>{closeModal();res(null)};$('#gname').focus();$('#gname').select()})}
async function newGroup(parent){parent=typeof parent==='string'?parent:'';
  const n=await nameModal(parent?`New subgroup in ${esc(parent)}`:`New group on ${PGT[S.page]} page`,parent?'Subgroup name':'Group name','',parent?'Create subgroup':'Create');
  if(n){try{await layoutOp('group_add',{group:n,parent})}catch(_){return}toast(`${parent?'Subgroup':'Group'} <b>${esc(n)}</b> created${parent?` in <b>${esc(parent)}</b>`:''} — open it and use <b>+</b> to add servers`,'ok')}}
async function renameGroup(g){const n=await nameModal('Rename group','New name',g,'Rename');if(n&&n!==g)layoutOp('group_rename',{group:g,to:n}).catch(()=>{})}
function serverMenu(name){
  const s=S.fleet.find(x=>x.name===name)||{name},L=S.layout||{groups:[],ungrouped:[]},cur=(L.groups.find(g=>g.servers.includes(name))||{}).name||'';
  const other=S.page==='pm2'?'docker':'pm2',k=(S.known||[]).find(x=>x.name===name),onOther=k&&k.pages.includes(other);
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('server',18)}</span> ${esc(name)}</h3>
    <div class="row" style="margin-top:-6px;gap:8px;align-items:center"><p class="mono small grow" style="margin:0">${esc(s.host||'')}</p>
      ${s.added?`<button class="btn sm" id="medit" title="Change host, user, port, key, jump host or name">${ic('edit',13)} Edit</button>`:`<span class="dim small" title="This server comes from ~/.ssh/config">edit in ~/.ssh/config</span>`}</div>
    <div class="row" style="gap:8px;margin-top:4px"><button class="btn primary" id="mterm" style="flex:1;justify-content:center">${ic('term',15)} Terminal</button>${EMBED?'':`<button class="btn" id="mtab" style="flex:1;justify-content:center" title="Open this server in its own tab">${ic('plus',15)} Open in new tab</button>`}
      <button class="btn" id="mrun" style="flex:1;justify-content:center">${ic('play',13)} Run command</button><button class="btn" id="mdisk" style="flex:1;justify-content:center">${ic('disk',15)} Disk cleanup</button></div>
    <div class="row" style="gap:8px;margin-top:8px"><button class="btn" id="mfiles" style="flex:1;justify-content:center">${ic('folder',15)} Files</button><button class="btn" id="msvc" style="flex:1;justify-content:center">${ic('cpu',15)} Services</button><button class="btn" id="mdb" style="flex:1;justify-content:center">${ic('disk',15)} Databases</button><button class="btn" id="mtun" style="flex:1;justify-content:center" title="Open a port of this server on this computer (ssh -L)">${ic('link',15)} Port forward</button></div>
    <div class="row" style="gap:10px;margin-top:12px;align-items:center"><span class="shield">${ic('shield',18)}</span>
      <div class="grow small">${s.protected?'<b>Protected.</b> Restart, stop, delete, edit, cleanup… ask you to type the server name first.':'<b>Protect this server</b> (e.g. production): every change asks you to type its name first.'}</div>
      <button class="btn sm" id="mprot">${s.protected?'Remove protection':'Protect'}</button></div>
    <div class="row" style="gap:10px;margin-top:12px;align-items:center;flex-wrap:wrap"><span style="color:var(--mut)">${ic('tagi',16)}</span><span class="small" style="min-width:70px">Colour label</span>
      <div class="swrow" id="mtagc">${['',...Object.keys(TAGC)].map(c=>`<button class="sw ${c?'':'none'} ${(s.tag&&s.tag.c||'')===c?'on':''}" data-tc="${c}" style="--tg:${c?TAGC[c]:'transparent'}" title="${c||'No colour'}"></button>`).join('')}</div>
      <input id="mtagl" maxlength="14" placeholder="label, e.g. PROD" value="${esc((s.tag&&s.tag.l)||'')}" style="width:150px;flex:none"><button class="btn sm" id="mtags">${ic('check',13)} Save</button></div>
    <label>Group on ${PGT[S.page]} page</label>${groupSelect(cur)}
    <div class="row end" style="margin-top:4px"><button class="btn primary" id="mmove">${ic('check',14)} Move</button></div>
    <div class="msep"></div>
    <div class="row" style="flex-wrap:wrap;gap:8px">
      <button class="btn" id="mother">${ic(other==='pm2'?'bolt':'box',14)} Move to ${PGT[other]} page</button>
      <span class="grow"></span><button class="btn danger" id="mrm">${ic('x',14)} Remove from ${PGT[S.page]} page</button></div>
    ${s.added?`<div class="row end" style="margin-top:8px"><button class="btn ghost" id="mforget" style="color:var(--bad)">Forget this server completely</button></div>`:''}
    <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div></div>`);
  wireGroupSelect();$('#mno').onclick=closeModal;$('#mterm').onclick=()=>{closeModal();openTerm(name)};if($('#mtab'))$('#mtab').onclick=()=>{closeModal();wtOpen(name)};$('#mrun').onclick=()=>{closeModal();openRun([name])};$('#mdisk').onclick=()=>{closeModal();openDisk(name)};$('#mfiles').onclick=()=>{closeModal();openFiles(name)};$('#msvc').onclick=()=>{closeModal();openSvc(name)};$('#mdb').onclick=()=>{closeModal();openDb(name)};$('#mtun').onclick=()=>{closeModal();openTunnel(name)};
  let tc=(s.tag&&s.tag.c)||'';
  const saveTag=async()=>{try{const j=await api('/api/tag',{server:name,c:tc,l:$('#mtagl').value});for(const x of S.fleet)if(x.name===name)x.tag=j.tag;s.tag=j.tag;
      if(S.view==='home')renderHome(true);else renderLHead();if(typeof wtRender==='function')wtRender();toast(j.tag?`Label saved for <b>${esc(name)}</b>`:`Label removed from <b>${esc(name)}</b>`,'ok')}catch(e){toast(esc(e.message),'bad')}};
  $$('#mtagc [data-tc]').forEach(b=>b.onclick=()=>{tc=b.dataset.tc;$$('#mtagc [data-tc]').forEach(x=>x.classList.toggle('on',x===b));saveTag()});
  $('#mtags').onclick=saveTag;$('#mtagl').onkeydown=e=>{if(e.key==='Enter')saveTag()};
  $('#mprot').onclick=async()=>{const on=!s.protected;try{await api('/api/protect',{server:name,on});s.protected=on;
      for(const x of S.fleet)if(x.name===name)x.protected=on;closeModal();toast(on?`${ic('shield',14)} <b>${esc(name)}</b> is now protected`:`Protection removed from <b>${esc(name)}</b>`,'ok');
      if(S.view==='home')renderHome(true);else renderLHead()}catch(e){toast(esc(e.message),'bad')}};
  $('#mmove').onclick=async()=>{const g=groupValue();if($('#as_group').value==='__new'&&!g){$('#as_gnew').focus();return}closeModal();
    await layoutOp('move',{server:name,group:g}).catch(()=>{});toast(`${esc(name)} → <b>${esc(g||'Ungrouped')}</b>`,'ok')};
  $('#mrm').onclick=async()=>{closeModal();if(!await confirmBox(`Remove <b>${esc(name)}</b> from the ${PGT[S.page]} page? Nothing changes on the server — you can add it back any time.`,'Remove',true))return;
    await layoutOp('remove',{server:name}).catch(()=>{});toast(`${esc(name)} removed from ${PGT[S.page]} page`,'ok');if(S.view==='list')goHome()};
  $('#mother').onclick=async()=>{try{await api('/api/layout',{page:other,op:'add',server:name,group:''});closeModal();toast(`${esc(name)} moved to the <b>${PGT[other]}</b> page`,'ok');
    if(S.view==='list'){goHome();return}const j=await api('/api/servers',{page:S.page});applyPage(j);renderHome(true)}catch(e){toast(esc(e.message),'bad')}};
  $('#medit')&&($('#medit').onclick=()=>{closeModal();editServer(name)});
  $('#mforget')&&($('#mforget').onclick=async()=>{closeModal();
    if(await confirmBox(`Forget <b>${esc(name)}</b>? It is removed from all pages and from adheera. Nothing changes on the server itself.`,'Forget',true)){
      try{await api('/api/server_remove',{name});toast(`${esc(name)} removed`,'ok')}catch(err){toast(esc(err.message),'bad')}loadHome()}});
}
async function editServer(name){
  let a;try{a=await api('/api/server_get',{name})}catch(e){toast(esc(e.message),'bad');return}
  let auth='key';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('edit',18)}</span> Edit ${esc(name)}</h3>
    <div class="two"><div><label>Host / IP</label><input id="es_host" value="${esc(a.host)}"></div><div><label>Port</label><input id="es_port" value="${esc(a.port||22)}"></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Display name</label><input id="es_name" value="${esc(a.name)}"></div><div><label>SSH user</label><input id="es_user" value="${esc(a.user)}" placeholder="ubuntu"></div></div>
    <label>Authentication</label>
    <div class="seg" style="width:100%"><button data-auth="key" class="on" style="flex:1;justify-content:center">${ic('lock',14)} SSH key</button><button data-auth="pw" style="flex:1;justify-content:center">${ic('term',14)} Password</button></div>
    <div id="es_key_box"><label>Private key file (optional — your default keys are used if empty)</label><input id="es_key" value="${esc(a.key)}" placeholder="~/.ssh/my-server.pem"></div>
    <div id="es_pw_box" class="hidden"><label>SSH password</label><input id="es_pw" type="password">
      <div class="note" style="margin-top:10px;font-size:12.5px">Used <b>once</b> to add your SSH public key to the server. The password is never stored.</div></div>
    <label>Jump host <span class="dim">(optional)</span></label>
    <input id="es_jump" list="es_jumps" value="${esc(a.jump)}" placeholder="bastion   or   user@bastion.example.com:22" autocomplete="off">
    <datalist id="es_jumps">${(S.known||[]).filter(k=>k.name!==name).map(k=>`<option value="${esc(k.name)}">${esc(k.host||'')}</option>`).join('')}</datalist>
    <div class="note" style="margin-top:12px;font-size:12.5px">If you change the connection, Adheera tests it before saving. Nothing changes on the server.</div>
    <div id="es_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Save</button></div></div>`,true);
  $$('#mbox [data-auth]').forEach(b=>b.onclick=()=>{auth=b.dataset.auth;$$('#mbox [data-auth]').forEach(x=>x.classList.toggle('on',x===b));
    $('#es_key_box').classList.toggle('hidden',auth!=='key');$('#es_pw_box').classList.toggle('hidden',auth!=='pw')});
  $('#mno').onclick=closeModal;$('#es_host').focus();
  const go=async()=>{
    const d={old:name,name:$('#es_name').value.trim(),host:$('#es_host').value.trim(),port:$('#es_port').value.trim(),user:$('#es_user').value.trim(),
             key:auth==='key'?$('#es_key').value.trim():(a.key||''),password:auth==='pw'?$('#es_pw').value:'',jump:$('#es_jump').value.trim()};
    if(auth==='pw'&&!d.password){$('#es_err').textContent='Enter the SSH password';return}
    $('#myes').disabled=true;$('#es_err').innerHTML='<span class="spin"></span> <span class="mut">checking…</span>';
    try{const j=await api('/api/server_edit',d);closeModal();
      toast(j.renamed?`<b>${esc(name)}</b> renamed to <b>${esc(j.server)}</b>`:`<b>${esc(j.server)}</b> saved`,'ok');
      if(S.view==='list'&&S.fserver===name){if(j.renamed)goHome();else openServer(name)}else await loadHome();
    }catch(e){$('#es_err').textContent=e.message;$('#myes').disabled=false}};
  $('#myes').onclick=go;$$('#mbox input').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')go()});
}
let AS_DEF={user:'',key:'',port:''};
// ---------- import / export the server list ----------
function ioParse(txt,df){   // one server per line: name host [user] [port] [key]  (spaces or commas; user@host:port works)
  return txt.split(/\r?\n/).map(l=>l.trim()).filter(l=>l&&!l.startsWith('#')).map(l=>{
    const f=l.split(/\s*,\s*|\s+/).filter(Boolean);let [name,host,user,port,key]=f;
    if(f.length===1)host=name;
    const m=/^(?:([^@\s]+)@)?([^:\s]+)(?::(\d+))?$/.exec(host||'');
    if(m){host=m[2];if(m[1]&&!user)user=m[1];if(m[3]&&!port)port=m[3]}
    if(port&&!/^\d+$/.test(port)&&!key){key=port;port=''}                            // "name host user ~/.ssh/k.pem" / "name host 22 ~/k.pem"
    if(user&&/^\d+$/.test(user)&&!port){port=user;user=''}                           // "name host 2222"
    if(user&&/(\.pem|\.key|^~|\/)/.test(user)&&!key){key=user;user=''}               // "name host ~/.ssh/k.pem"
    if(f.length===1)name=host.split('.')[0];
    return {name,host,user:user||df.user,port:+(port||df.port||22),key:key||df.key}})}
function openServerIO(){let items=null,checked=null;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('upload',18)}</span> Import / Export servers</h3>
    <div class="dbsec"><b>Export</b><p class="small mut" style="margin:4px 0 10px">Every server with its host, user, port, key file path, jump host, page and group, as one <code>.json</code> file. Servers from <code>~/.ssh/config</code> are included too. Passwords are never in it; key files are referenced by path only, so copy them to <code>~/.ssh/</code> on the other computer yourself.</p>
      <a class="btn primary" id="io_exp" style="text-decoration:none" href="/export_servers?t=${encodeURIComponent(TOKEN)}" download>${ic('download',15)} Download servers file</a></div>
    <div class="dbsec" style="margin-top:12px"><b>Import</b><p class="small mut" style="margin:4px 0 10px">A file exported from adheera, or paste one server per line: <code>name host [user] [port] [key]</code> (spaces or commas; <code>user@host:port</code> works too). Empty user / port / key use your defaults. Servers whose name already exists are skipped.</p>
      <div class="row" style="gap:8px;flex-wrap:wrap"><label class="btn" style="cursor:pointer">${ic('folder',15)} Choose file…<input type="file" id="io_file" accept=".json,.txt,.csv,application/json,text/plain" class="hidden"></label><span class="dim small" id="io_fname"></span></div>
      <textarea id="io_paste" spellcheck="false" placeholder="prod-api   10.0.0.12   ubuntu   22   ~/.ssh/prod.pem&#10;staging    deploy@10.0.0.20:2222&#10;web-1, 10.0.1.5" style="width:100%;min-height:96px;margin-top:10px;font:12.5px var(--mono);background:rgba(8,10,18,.7);border:1px solid var(--line2);border-radius:10px;padding:8px 12px;color:var(--fg);resize:vertical"></textarea>
      <div id="io_prev" style="margin-top:10px"></div></div>
    <div id="io_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Close</button><button class="btn" id="io_check">${ic('search',15)} Check</button><button class="btn primary hidden" id="myes">${ic('check',15)} Import</button></div></div>`,true);
  $('#mno').onclick=closeModal;
  const err=t=>{$('#io_err').textContent=t||''};
  const read=async()=>{
    const txt=$('#io_paste').value.trim();if(!txt)throw new Error('Choose a file or paste some servers first');
    if(/^[\[{]/.test(txt)){let j;try{j=JSON.parse(txt)}catch(_){throw new Error('This is not a valid Adheera servers file (bad JSON)')}
      const a=Array.isArray(j)?j:j.servers;if(!Array.isArray(a))throw new Error('No "servers" list in this file');return a}
    return ioParse(txt,(await api('/api/defaults',{})).defaults)};
  const count=()=>{const k=$$('#io_prev input:checked').length;$('#myes').innerHTML=ic('check',15)+` Import ${k} server${k===1?'':'s'}`;$('#myes').disabled=!k};
  const check=async()=>{err('');try{items=await read()}catch(e){err(e.message);return}
    $('#io_prev').innerHTML='<span class="spin"></span> <span class="mut">checking…</span>';
    try{checked=(await api('/api/servers_import',{servers:items,check:1,page:S.page})).result}catch(e){$('#io_prev').innerHTML='';err(e.message);return}
    const n=checked.filter(r=>r.status==='new').length;
    $('#io_prev').innerHTML=`<div class="fblist" style="max-height:34vh">${checked.map((r,i)=>`<div class="dbrow" style="grid-template-columns:22px minmax(110px,1fr) minmax(120px,1fr) minmax(150px,1.4fr)">
        <input type="checkbox" data-i="${i}" ${r.status==='new'?'checked':'disabled'}><span class="mono" title="${esc(r.name)}"><b>${esc(r.name||'(no name)')}</b></span>
        <span class="mono dim small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc((r.user?r.user+'@':'')+r.host)}">${esc((r.user?r.user+'@':'')+r.host)}</span>
        <span class="small" style="white-space:normal;color:${r.status==='error'?'var(--bad)':r.status==='exists'?'var(--dim)':'var(--mut)'}">${r.status==='new'?esc((r.page==='pm2'?'PM2':'Docker')+(r.path&&r.path.length?' › '+r.path.join(' › '):(r.parent?' › '+r.parent:'')+(r.group?' › '+r.group:''))+(r.note?' · '+r.note:'')):esc(r.note)}</span></div>`).join('')}</div>
      <div class="small dim" style="margin-top:6px">${n} new · ${checked.filter(r=>r.status==='exists').length} already there · ${checked.filter(r=>r.status==='error').length} with problems. Connections are not tested now; unreachable servers show as offline.</div>`;
    $('#myes').classList.toggle('hidden',!n);count();
    $$('#io_prev input[type=checkbox]').forEach(c=>c.onchange=count)};
  $('#io_file').onchange=async e=>{const f=e.target.files[0];if(!f)return;if(f.size>2e6){err('File is too big');return}
    $('#io_fname').textContent=f.name;$('#io_paste').value=await f.text();check()};
  $('#io_paste').oninput=()=>{$('#myes').classList.add('hidden');$('#io_prev').innerHTML=''};
  $('#io_check').onclick=check;
  $('#myes').onclick=async()=>{const pick=$$('#io_prev input:checked').map(c=>checked[+c.dataset.i].name);if(!pick.length)return;
    $('#myes').disabled=true;err('');
    try{const j=await api('/api/servers_import',{servers:items,pick,page:S.page});closeModal();
      toast(`${j.added.length} server${j.added.length===1?'':'s'} imported`,'ok');await loadHome()}
    catch(e){err(e.message);$('#myes').disabled=false}}}

function addServer(group){
  let mode='existing',auth='key';
  const avail=(S.known||[]).filter(k=>!k.pages.includes(S.page));
  if(!avail.length)mode='new';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('server',18)}</span> Add server to ${PGT[S.page]} page</h3>
    <div class="seg" style="width:100%"><button data-mode="existing" class="${mode==='existing'?'on':''}" style="flex:1;justify-content:center">${ic('list',14)} From my servers <span>${avail.length}</span></button><button data-mode="new" class="${mode==='new'?'on':''}" style="flex:1;justify-content:center">${ic('plus',14)} New server</button></div>
    <div id="as_ex" class="${mode==='existing'?'':'hidden'}">
      ${avail.length?`<label>Server <span class="dim">(from ~/.ssh/config or added before)</span></label>
      <div class="pick" id="as_pick">${avail.map((k,i)=>`<label class="pk"><input type="checkbox" value="${esc(k.name)}"><div><b>${esc(k.name)}</b><span class="mono">${esc(k.host||'')}</span></div>${k.pages.length?`<span class="pill" title="Adding it here removes it from the ${k.pages.map(p=>PGT[p]).join(', ')} page">moves from ${k.pages.map(p=>PGT[p]).join(', ')}</span>`:''}</label>`).join('')}</div>`
      :`<div class="note" style="margin-top:12px">All your servers are already on this page. Use <b>New server</b>.</div>`}
    </div>
    <div id="as_new" class="${mode==='new'?'':'hidden'}">
    <div class="two"><div><label>Host / IP</label><input id="as_host" placeholder="10.0.0.12"></div><div><label>Port</label><input id="as_port" value="22"></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Display name</label><input id="as_name" placeholder="prod-api"></div><div><label>SSH user</label><input id="as_user" placeholder="ubuntu"></div></div>
    <label>Authentication</label>
    <div class="seg" style="width:100%"><button data-auth="key" class="on" style="flex:1;justify-content:center">${ic('lock',14)} SSH key</button><button data-auth="pw" style="flex:1;justify-content:center">${ic('term',14)} Password</button></div>
    <div id="as_key_box"><label>Private key file (optional — your default keys are used if empty)</label><input id="as_key" placeholder="~/.ssh/my-server.pem"></div>
    <label class="small" style="display:flex;gap:8px;align-items:center;margin-top:10px;cursor:pointer;text-transform:none;letter-spacing:0"><input type="checkbox" id="as_def"> Remember this user, port and key for the next new server</label>
    <div id="as_pw_box" class="hidden"><label>SSH password</label><input id="as_pw" type="password">
      <div class="note" style="margin-top:10px;font-size:12.5px">Used <b>once</b> to add your SSH public key to the server (like <code>ssh-copy-id</code>). Afterwards no password is needed. The password is never stored.</div></div>
    <label>Jump host <span class="dim">(optional: only if this server is reachable just through another server / bastion)</span></label>
    <input id="as_jump" list="as_jumps" placeholder="bastion   or   user@bastion.example.com:22" autocomplete="off">
    <datalist id="as_jumps">${(S.known||[]).map(k=>`<option value="${esc(k.name)}">${esc(k.host||'')}</option>`).join('')}</datalist>
    </div>
    <label>Group</label>${groupSelect(group)}
    <div id="as_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Add</button></div></div>`,true);
  wireGroupSelect();
  $$('#mbox [data-mode]').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;$$('#mbox [data-mode]').forEach(x=>x.classList.toggle('on',x===b));
    $('#as_ex').classList.toggle('hidden',mode!=='existing');$('#as_new').classList.toggle('hidden',mode!=='new');$('#myes').innerHTML=ic('check',15)+(mode==='new'?' Test &amp; add':' Add');if(mode==='new')$('#as_host').focus()});
  $$('#mbox [data-auth]').forEach(b=>b.onclick=()=>{auth=b.dataset.auth;$$('#mbox [data-auth]').forEach(x=>x.classList.toggle('on',x===b));
    $('#as_key_box').classList.toggle('hidden',auth!=='key');$('#as_pw_box').classList.toggle('hidden',auth!=='pw')});
  $('#mno').onclick=closeModal;
  if(mode==='new')$('#myes').innerHTML=ic('check',15)+' Test &amp; add';
  api('/api/defaults',{}).then(j=>{const df=j.defaults;if(!$('#as_user'))return;   // pre-fill the saved defaults
    if(df.user&&!$('#as_user').value)$('#as_user').value=df.user;if(df.key&&!$('#as_key').value)$('#as_key').value=df.key;
    if(df.port&&$('#as_port').value==='22')$('#as_port').value=df.port;AS_DEF=df;$('#as_def').checked=!(df.user||df.key||df.port)}).catch(()=>{});
  const go=async()=>{
    const g=groupValue();if($('#as_group').value==='__new'&&!g){$('#as_err').textContent='Enter the new group name';return}
    if(mode==='existing'){const picked=$$('#as_pick input:checked').map(x=>x.value);if(!picked.length){$('#as_err').textContent='Tick at least one server';return}
      $('#myes').disabled=true;$('#as_err').innerHTML='<span class="spin"></span>';
      try{let j;for(const n of picked)j=await api('/api/layout',{page:S.page,op:'add',server:n,group:g});applyPage(j);closeModal();
        toast(`${picked.length} server${picked.length>1?'s':''} added${g?` to <b>${esc(g)}</b>`:''}`,'ok');renderHome();bgScan()}
      catch(e){$('#as_err').textContent=e.message;$('#myes').disabled=false}return}
    const d={name:$('#as_name').value,host:$('#as_host').value,port:$('#as_port').value,user:$('#as_user').value,
             key:auth==='key'?$('#as_key').value:'',password:auth==='pw'?$('#as_pw').value:'',jump:$('#as_jump').value.trim(),page:S.page,group:g};
    if(auth==='pw'&&!d.password){$('#as_err').textContent='Enter the SSH password';return}
    $('#myes').disabled=true;$('#as_err').innerHTML='<span class="spin"></span> <span class="mut">connecting…</span>';
    try{const j=await raw('/api/server_add',d);
      if(!j.ok){$('#as_err').textContent=j.error;$('#myes').disabled=false;return}
      if($('#as_def').checked){const pt=String(d.port||'').trim(),nd={user:d.user.trim(),key:auth==='pw'?(AS_DEF.key||''):d.key.trim(),port:pt==='22'?'':pt};
        try{await api('/api/defaults',{set:1,...nd})}catch(e){toast('Defaults not saved: '+esc(e.message),'bad')}}
      closeModal();toast(`<b>${esc(j.server)}</b> added`,'ok');await loadHome();
    }catch(e){$('#as_err').textContent=e.message;$('#myes').disabled=false}};
  $('#myes').onclick=go;$$('#as_new input').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')go()});
}

// ---------- container list ----------
function openServer(name,thenSelect){
  if(S.sel&&name&&S.sel.server!==name)forceCloseDetail();
  if(thenSelect&&S.page!=='docker'){S.page='docker';renderPTabs()}
  if(S.fserver!==name){S.picked.clear();S.rpicked.clear();if(S.dtab!=='containers'){S.dtab='containers';$$('#dtabs a').forEach(x=>x.classList.toggle('on',x.dataset.dt==='containers'));['#fseg','#llive'].forEach(x=>$(x).classList.remove('hidden'))}}
  applyMode(S.page);
  S.fserver=name;syncDtabs();setView('list');$('#q').value='';renderLHead();renderRows();
  if(S.mode==='pm2'){if(name)pm2Scan();if($('#flive').checked)startLive();return}
  scan(name||undefined).then(()=>{if(thenSelect){const c=S.containers.find(x=>x.server===thenSelect.server&&x.name===thenSelect.name);if(c&&(!S.sel||S.sel.name!==c.name))select(c)}});
  if(thenSelect)select(thenSelect);
  if($('#flive').checked)startLive();
}
function monPanel(s){const m=s.m||{},cpu=cpuPct(m),pm=S.mode==='pm2';
  const rc=(p,label,sub)=>p==null?'':`<div class="mcard">${ring(p,label)}<div style="min-width:0"><h5>${label}</h5><div class="sm2">${sub}</div></div></div>`;
  let work;
  if(pm){const ps=pmSum(s.name);work=`<div class="mcard" style="display:block"><h5>PM2 processes</h5>${ps?`<div class="big">${ps.on}<span class="sm2"> online</span></div><div class="sm2">${ps.all-ps.on} stopped${ps.locked?` · ${ps.locked} locked`:''}</div><div class="cbar"><i style="width:${ps.all?ps.on/ps.all*100:0}%"></i></div>`:'<div class="sm2">loading…</div>'}</div>`}
  else{const cs=S.containers.filter(c=>c.server===s.name),run=cs.length?cs.filter(c=>c.running).length:m.run,all=cs.length||m.all;
    work=`<div class="mcard" style="display:block"><h5>Containers</h5>${all!=null?`<div class="big">${run}<span class="sm2"> running</span></div><div class="sm2">${all-run} stopped · ${all} total</div><div class="cbar"><i style="width:${all?run/all*100:0}%"></i></div>`:`<div class="sm2">${m.hasdocker===false?'Docker not installed':'loading…'}</div>`}</div>`}
  const kv=[['OS',m.os],['Uptime',m.uptime&&fmtUp(m.uptime)],['Docker',!pm&&m.ver],['Address',s.host]].filter(x=>x[1]);
  return rc(cpu,'CPU',m.load!=null?`load ${m.load} on ${m.nproc} vCPU`:'')+rc(m.mem,'Memory','RAM in use')+rc(m.disk,'Disk','root filesystem (/)')+work
    +(kv.length?`<div class="mcard"><div class="kv2">${kv.map(([k,v])=>`<span>${k}</span><b title="${esc(v)}">${esc(v)}</b>`).join('')}</div></div>`:'')}
function renderLHead(){
  const s=S.fleet.find(x=>x.name===S.fserver);
  $('#ltitle').innerHTML=S.fserver?`<span class="pulse st-${s?.state||'ok'}" style="margin:0"></span>${esc(S.fserver)}${tagChip(s&&s.tag)}${s?.protected?` <span class="tag prot" title="Changes ask you to type the server name">${ic('shield',11)} protected</span>`:''}`:`${ic('globe',22)} All servers`;
  $('#lsub').textContent=S.fserver?(s?.host||''):`${S.fleet.filter(x=>!OFF.includes(x.state)).length} servers online`;
  const m=s?.m||{},chip=(l,p)=>p==null?'':`<div class="chip">${l} <div class="mbar"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div><b>${clamp(p)}%</b></div>`;
  $('#lmetrics').innerHTML='';void chip;
  $('#lmon').innerHTML=S.fserver&&s?monPanel(s):'';
  modeCounts();
}
async function scan(server){
  const b=$('#rescan');b.disabled=true;b.innerHTML='<span class="spin"></span> Scanning';
  if(!S.containers.some(c=>!server||c.server===server))$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:52px;margin:8px;border-radius:10px"></div>'.repeat(6)}</div>`;
  try{const j=await api('/api/scan',{server});mergeFleet(j.servers);S.containers=j.containers;
    const ks=new Set(S.containers.map(c=>c.server+'/'+c.name));[...S.picked].forEach(k=>ks.has(k)||S.picked.delete(k))}
  catch(e){toast(esc(e.message),'bad')}
  finally{b.disabled=false;b.innerHTML=ic('restart',15)+' Refresh'}
  renderLHead();renderRows();
  if(S.sel&&S.sel.kind!=='pm2'){const c=S.containers.find(c=>c.server===S.sel.server&&c.name===S.sel.name);if(c){S.sel=c;renderHead()}}
}
function scoped(){return S.containers.filter(c=>!S.fserver||c.server===S.fserver)}
function filtered(){
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  return scoped().filter(c=>(S.filter==='all'||(S.filter==='run')===c.running)&&(!$('#fcomp').checked||c.files.length)
    &&q.every(w=>(c.server+' '+c.name+' '+c.image+' '+c.project+' '+c.workdir+' '+c.ports).toLowerCase().includes(w)));
}
function shortStatus(st){let m;
  if((m=st.match(/^Up (.+?)( \((healthy|unhealthy|health: starting)\))?$/)))return{t:'up '+m[1].replace('About ','~'),h:m[3]};
  if((m=st.match(/^Exited \((\d+)\) (.+)$/)))return{t:`exit ${m[1]} · ${m[2]}`};return{t:st}}
function portsOf(p){const out=[],seen=new Set();for(const m of (p||'').matchAll(/:(\d+)->(\d+)\/(tcp|udp)/g)){const k=m[1]+'>'+m[2];if(!seen.has(k)){seen.add(k);out.push(`:${m[1]}→${m[2]}`)}}return out}
function bar(l,p,txt){const w=clamp(p);return `<div class="bar"><span>${l}</span><div class="t"><i style="width:${Math.max(w,p>0?2:0)}%;background:${pgrad(w)}"></i></div><em>${txt??(p.toFixed(1)+'%')}</em></div>`}
function groupItems(k){return filtered().filter(c=>(S.fserver?'':c.server+'  ›  ')+(c.project||'Standalone containers')===k)}
function renderRows(quiet){
  renderBulk();
  if(S.mode==='pm2')return renderPm2Rows(quiet);
  if(S.dtab!=='containers')return renderRes();
  const sc=scoped();$('#c-all').textContent=sc.length;$('#dt-containers').textContent=sc.length;$('#c-run').textContent=sc.filter(c=>c.running).length;$('#c-stop').textContent=sc.filter(c=>!c.running).length;
  const rows=filtered(),groups=new Map();
  rows.forEach(c=>{const k=(S.fserver?'':c.server+'  ›  ')+(c.project||'Standalone containers');if(!groups.has(k))groups.set(k,[]);groups.get(k).push(c)});
  if(!rows.length){$('#rows').innerHTML=sc.length||!scanning?`<div class="empty"><div class="bigic">${ic('search',22)}</div><b>No containers match</b><div>Try a different filter.</div></div>`:'';return}
  $('#rows').innerHTML=[...groups].map(([k,arr],gi)=>{const run=arr.filter(c=>c.running).length,col=S.collapsed[k];
    const allp=arr.every(c=>S.picked.has(c.server+'/'+c.name));
    return `<div class="grp ${quiet?'':'anim'}" style="animation-delay:${Math.min(gi,8)*40}ms"><div class="ghead" data-g="${esc(k)}"><input type="checkbox" class="ck" data-gpick="${esc(k)}" ${allp?'checked':''} title="Select all in this group"><span class="chev ${col?'':'open'}">${ic('chev',14)}</span><span class="gico">${ic(arr[0].project?'box':'term',14)}</span>
      <b>${esc(k)}</b><span class="dim mono small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0">${esc(arr[0].project?arr[0].workdir:'')}</span><span class="grow"></span>
      <span class="gcount"><span style="color:var(--ok)">●</span> ${run}/${arr.length}</span></div>
      ${col?'':arr.map(row).join('')}</div>`}).join('');
}
function row(c){
  const st=S.stats[c.server+'/'+c.name],ss=shortStatus(c.status),ports=portsOf(c.ports),sel=S.sel&&S.sel.server===c.server&&S.sel.name===c.name;
  const pk=c.server+'/'+c.name;
  return `<div class="crow dk ${sel?'sel':''} ${S.picked.has(pk)?'picked':''}" data-s="${esc(c.server)}" data-n="${esc(c.name)}">
    <div><input type="checkbox" class="ck" data-pick="${esc(pk)}" ${S.picked.has(pk)?'checked':''} title="Select"></div>
    <div><span class="spill ${c.running?'run':'stop'}"><i></i>${c.running?'RUNNING':'STOPPED'}</span></div>
    <div class="c-name"><b title="${esc(c.name)}">${esc(c.name)}</b><span title="${esc(c.image)}">${esc(c.image)}</span></div>
    <div class="c-ports ports">${ports.slice(0,3).map(p=>`<span class="port">${p}</span>`).join('')}${ports.length>3?`<span class="dim small">+${ports.length-3}</span>`:''}</div>
    <div class="c-up">${esc(ss.t)}${ss.h==='healthy'?'<span class="hb ok">healthy</span>':ss.h==='unhealthy'?'<span class="hb bad">unhealthy</span>':''}</div>
    <div class="bars">${st?bar('CPU',st.cpu)+bar('MEM',st.memp,st.mem.split('/')[0].trim()):c.running&&S.liveTimer?'<span class="dim small"><span class="spin" style="width:9px;height:9px"></span> stats…</span>':''}</div>
  </div>`}
$('#rows').addEventListener('click',e=>{
  if(S.mode!=='docker'||S.dtab!=='containers')return;
  const pk=e.target.closest('[data-pick]');if(pk){e.stopPropagation();S.picked.has(pk.dataset.pick)?S.picked.delete(pk.dataset.pick):S.picked.add(pk.dataset.pick);renderRows(true);return}
  const gp=e.target.closest('[data-gpick]');if(gp){e.stopPropagation();const arr=groupItems(gp.dataset.gpick),all=arr.every(c=>S.picked.has(c.server+'/'+c.name));
    arr.forEach(c=>all?S.picked.delete(c.server+'/'+c.name):S.picked.add(c.server+'/'+c.name));renderRows(true);return}
  const g=e.target.closest('[data-g]');if(g){S.collapsed[g.dataset.g]=!S.collapsed[g.dataset.g];renderRows();return}
  const r=e.target.closest('.crow');if(r){const c=S.containers.find(x=>x.server===r.dataset.s&&x.name===r.dataset.n);if(c)select(c)}
});
$('#q').addEventListener('input',renderRows);$('#fcomp').addEventListener('change',renderRows);
$('#fseg').onclick=e=>{const b=e.target.closest('[data-f]');if(!b)return;S.filter=b.dataset.f;$$('#fseg button').forEach(x=>x.classList.toggle('on',x===b));renderRows()};
$('#rescan').onclick=()=>S.mode==='pm2'?pm2Scan():S.dtab!=='containers'?loadRes(S.dtab):scan(S.fserver||undefined);

// ---------- PM2 ----------
$$('#mseg .mi,#ptabs .mi').forEach(x=>x.innerHTML=ic(x.dataset.i,14));
const fmtB=b=>{if(b==null)return'–';const u=['B','KB','MB','GB','TB'];let i=0;while(b>=1024&&i<4){b/=1024;i++}return (i?b.toFixed(b<10?1:0):b)+' '+u[i]};
const pRun=p=>p.status==='online'||p.status==='launching';
const pKey=p=>p.user+'|'+p.home+'|'+p.id;
function applyMode(m){S.mode=m;$$('#mseg button').forEach(b=>b.classList.toggle('on',b.dataset.m===m));
  $('#lcomp').classList.toggle('hidden',m==='pm2');$('#pmusers').classList.toggle('hidden',m!=='pm2');$('#pmlogs').classList.toggle('hidden',m!=='pm2');
  if(m==='pm2'&&S.dtab!=='containers')setDtab('containers');$('#dtabs').classList.toggle('hidden',m!=='docker'||!S.fserver);renderBulk();
  $('#q').placeholder=m==='pm2'?'Filter PM2 processes, users, scripts…':'Filter containers, images, projects…';
  const s2=S.fleet.find(x=>x.name===S.fserver);if(s2&&S.view==='list')$('#lmon').innerHTML=monPanel(s2)}
$('#mseg').onclick=async e=>{const b=e.target.closest('[data-m]');if(!b||b.dataset.m===S.mode)return;
  if(S.sel&&!await closeDetail())return;applyMode(b.dataset.m);renderRows();
  if(S.mode==='pm2'&&!S.pm2[S.fserver])pm2Scan()};
function pm2Data(){return S.pm2[S.fserver]}
// which users' PM2 to show: chosen list, or automatic = users that have processes (+ locked/error ones, count unknown)
function pmVisible(d){return d.daemons.filter(dm=>d.users?d.users.includes(dm.user):(dm.procs.length||dm.locked||dm.error))}
function pm2Procs(){const d=pm2Data();if(!d)return[];
  return pmVisible(d).flatMap(dm=>dm.procs.map(p=>({...p,server:S.fserver,user:dm.user,home:dm.home,mine:dm.mine})))}
function modeCounts(){const d=pm2Data(),sv=S.fleet.find(x=>x.name===S.fserver);
  $('#m-docker').textContent=S.fserver?scoped().length:'·';
  $('#m-pm2').textContent=d?pm2Procs().length:(sv?.m?.pm2?'…':'0');
  $('#mseg').classList.add('hidden')}
async function pm2Scan(quiet){const srv=S.fserver;if(!srv)return;const b=$('#rescan'),mine=S.mode==='pm2'&&!quiet;
  if(mine){b.disabled=true;b.innerHTML='<span class="spin"></span> Scanning'}
  try{const j=await raw('/api/pm2',{server:srv});if(!j.ok)throw new Error(j.error);S.pm2[srv]=j.pm2;if(j.servers)mergeFleet(j.servers)}
  catch(e){if(S.mode==='pm2'&&!quiet)toast(esc(e.message),'bad');if(!S.pm2[srv])S.pm2[srv]={me:'',daemons:[],error:e.message}}
  finally{if(mine){b.disabled=false;b.innerHTML=ic('restart',15)+' Refresh'}}
  if(S.fserver!==srv)return;modeCounts();
  if(S.mode==='pm2'&&S.view==='list'){renderRows(quiet);const s2=S.fleet.find(x=>x.name===srv);if(s2)$('#lmon').innerHTML=monPanel(s2);pRefreshSel();
    if(S.pendingP){const p=pm2Procs().find(x=>x.user===S.pendingP.user&&x.name===S.pendingP.name);S.pendingP=null;if(p)pselect(p)}}}
function pRefreshSel(){if(!S.sel||S.sel.kind!=='pm2')return;const p=pm2Procs().find(x=>pKey(x)===pKey(S.sel));if(p){S.sel={...p,kind:'pm2'};renderPHead();updPGauges()}}
function role(dm){return dm.mine?'<span class="urole me">you</span>':dm.user==='root'?'<span class="urole root">root · sudo</span>':'<span class="urole">via sudo</span>'}
function renderPm2Rows(quiet){
  const d=pm2Data(),all=pm2Procs();
  $('#c-all').textContent=all.length;$('#c-run').textContent=all.filter(pRun).length;$('#c-stop').textContent=all.filter(p=>!pRun(p)).length;modeCounts();
  if(!d){$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:52px;margin:8px;border-radius:10px"></div>'.repeat(4)}</div>`;return}
  if(d.error&&!d.daemons.length){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('alert',22)}</div><b>Could not check PM2</b><div>${esc(d.error)}</div></div>`;return}
  if(!d.daemons.length){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('bolt',22)}</div><b>No PM2 running on this server</b><div>No PM2 daemon found for any user.</div></div>`;return}
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const ok=p=>(S.filter==='all'||(S.filter==='run')===pRun(p))&&q.every(w=>(p.name+' '+p.user+' '+(p.script||'')+' '+(p.cwd||'')+' '+p.status).toLowerCase().includes(w));
  const vis=pmVisible(d),hid=d.daemons.length-vis.length;
  $('#rows').innerHTML=vis.map((dm,gi)=>{const k='pm2:'+dm.user+dm.home,col=S.collapsed[k];
    const procs=dm.procs.map(p=>({...p,server:S.fserver,user:dm.user,home:dm.home,mine:dm.mine})),shown=procs.filter(ok);
    if(q.length&&!shown.length&&!dm.locked&&!dm.error)return'';
    let body='';
    if(dm.locked)body=`<div class="lockrow">${ic('lock',16)}<span>PM2 of <b>${esc(dm.user)}</b> needs your <b>sudo</b> password to view.</span><button class="btn primary" data-unlock="1">${ic('lock',14)} Unlock</button></div>`;
    else if(dm.error)body=`<div class="lockrow">${ic('alert',16)}<span>${esc(dm.error)}</span></div>`;
    else if(!procs.length)body=`<div class="lockrow"><span>No processes in this PM2.</span></div>`;
    else body=shown.map(prow).join('')||`<div class="lockrow"><span>No processes match.</span></div>`;
    return `<div class="grp ${quiet?'':'anim'}" style="animation-delay:${Math.min(gi,8)*40}ms"><div class="ghead" data-g="${esc(k)}"><span class="chev ${col?'':'open'}">${ic('chev',14)}</span><span class="gico">${ic(dm.user==='root'?'lock':'bolt',14)}</span>
      <b>${esc(dm.user)}</b>${role(dm)}<span class="dim mono small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0">${esc(dm.home)} · pm2 ${esc(dm.pm2ver)}</span><span class="grow"></span>
      ${dm.locked?'':`<span class="gcount"><span style="color:var(--ok)">●</span> ${procs.filter(pRun).length}/${procs.length}</span>`}</div>
      ${col?'':body}</div>`}).join('')+(hid?`<div class="hidnote">${ic('info',14)} ${hid} PM2 user${hid>1?'s':''} hidden (${d.daemons.filter(x=>!vis.includes(x)).map(x=>esc(x.user)).join(', ')}) — ${d.users?'not selected':'no processes'} · <a data-pmusers="1">Manage users</a></div>`:'')
    ||`<div class="empty"><div class="bigic">${ic('search',22)}</div><b>No processes match</b><div>Try a different filter.</div></div>`;
}
function pStatus(p){const r=pRun(p),e=p.status==='errored';return `<span class="spill ${r?'run':e?'err':'stop'}"><i></i>${esc((p.status||'?').toUpperCase())}</span>`}
function pUp(p){return pRun(p)&&p.uptime?'up '+fmtUp((Date.now()-p.uptime)/1000):esc(p.status||'')}
function prow(p){const sel=S.sel&&S.sel.kind==='pm2'&&pKey(S.sel)===pKey(p),cl=(p.mode||'').startsWith('cluster');
  return `<div class="crow ${sel?'sel':''}" data-pk="${esc(pKey(p))}">
    <div>${pStatus(p)}</div>
    <div class="c-name"><b title="${esc(p.name)}">${esc(p.name)} <span class="dim small">#${p.id}</span></b><span title="${esc(p.script)}">${esc(p.script||'')}</span></div>
    <div class="c-ports ports"><span class="port">${cl?'cluster':'fork'}</span>${p.pid?`<span class="dim small">pid ${p.pid}</span>`:''}</div>
    <div class="c-up">${pUp(p)}${p.restarts?`<span class="hb ${p.restarts>20?'bad':''}" title="restarts">↺ ${p.restarts}</span>`:''}</div>
    <div class="bars">${pRun(p)?bar('CPU',p.cpu||0)+`<div class="bar"><span>MEM</span><em class="memtxt" style="text-align:left">${fmtB(p.mem)}</em></div>`:''}</div>
  </div>`}
$('#rows').addEventListener('click',async e=>{if(S.mode!=='pm2')return;
  if(e.target.closest('[data-pmusers]')){e.stopPropagation();return pmUsers()}
  if(e.target.closest('[data-unlock]')){e.stopPropagation();if(await askSudo(S.fserver))pm2Scan();return}
  const r=e.target.closest('[data-pk]');if(r){const p=pm2Procs().find(x=>pKey(x)===r.dataset.pk);if(p)pselect(p)}},true);

$('#pmusers').innerHTML=ic('lock',15)+' PM2 users';$('#pmusers').onclick=()=>pmUsers();
function pmUsers(){const d=pm2Data();if(!d||!d.daemons.length){toast('No PM2 found on this server','info');return}
  let auto=!d.users;
  const info=dm=>dm.skip?'<span class="dim">not loaded</span>':dm.locked?`<span style="color:var(--warn)">${ic('lock',12)} locked</span>`:dm.error?'<span style="color:var(--bad)">error</span>':`<b>${dm.procs.length}</b> process${dm.procs.length==1?'':'es'}`;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('lock',18)}</span> PM2 users on ${esc(S.fserver)}</h3>
    <p style="margin-top:-4px">Choose whose PM2 to show. You log in as <b>${esc(d.me||'you')}</b>; other users are read with sudo.</p>
    <div class="seg" style="width:100%"><button data-um="auto" class="${auto?'on':''}" style="flex:1;justify-content:center">Automatic</button><button data-um="pick" class="${auto?'':'on'}" style="flex:1;justify-content:center">Only selected users</button></div>
    <div id="um_note" class="mut small" style="margin-top:8px"></div>
    <div class="pick" id="um_pick" style="margin-top:8px">${d.daemons.map(dm=>`<label class="pk"><input type="checkbox" value="${esc(dm.user)}" ${(d.users?d.users.includes(dm.user):(dm.procs.length||dm.locked||dm.error))?'checked':''}>
      <div><b>${esc(dm.user)} ${dm.mine?'<span class="urole me">you</span>':''}</b><span class="mono">${esc(dm.home)}</span></div><span class="small">${info(dm)}</span></label>`).join('')}</div>
    <div id="um_err" class="err" style="margin-top:8px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Save</button></div></div>`);
  const upd=()=>{$$('#mbox [data-um]').forEach(b=>b.classList.toggle('on',(b.dataset.um==='auto')===auto));
    $('#um_note').textContent=auto?'Shows users that have PM2 processes. Empty PM2s are hidden.':'Only the ticked users are shown and read — the others are not touched (no sudo needed for them).';
    $$('#um_pick input').forEach(i=>i.disabled=auto);$('#um_pick').style.opacity=auto?.55:1};
  $$('#mbox [data-um]').forEach(b=>b.onclick=()=>{auto=b.dataset.um==='auto';upd()});upd();
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{const users=auto?null:$$('#um_pick input:checked').map(i=>i.value);
    if(!auto&&!users.length){$('#um_err').textContent='Tick at least one user, or choose Automatic';return}
    $('#myes').disabled=true;$('#um_err').innerHTML='<span class="spin"></span>';
    try{const j=await api('/api/pm2_users',{server:S.fserver,users});S.pm2[S.fserver]=j.pm2;closeModal();renderRows();toast(auto?'Showing users that have processes':`Showing ${users.map(esc).join(', ')}`,'ok')}
    catch(e){$('#um_err').textContent=e.message;$('#myes').disabled=false}};
}
function pselect(p){stopLogs();S.sel={...p,kind:'pm2'};S.file=null;S.tab='overview';
  $('#detail').classList.remove('hidden');$('#scrim').classList.remove('hidden');renderRows(true);renderPDetail()}
function renderPDetail(){
  $('#detail').innerHTML=`<div class="dr-head"><div class="dr-ico"></div><div class="grow" id="dh" style="min-width:0"></div>
      <button class="icon-btn" id="dclose" title="Close (Esc)">${ic('x',18)}</button></div>
    <div class="dr-actions">
      <button class="act" data-p="restart">${ic('restart',15)}<span>Restart</span></button>
      <button class="act" data-p="reload" title="zero-downtime reload (cluster mode)">${ic('bolt',15)}<span>Reload</span></button>
      <button class="act danger" data-p="stop">${ic('stop',13)}<span>Stop</span></button>
      <button class="act" data-p="start">${ic('play',13)}<span>Start</span></button>
      <span class="vsep"></span>
      <button class="act" data-p="flush">${ic('x',14)}<span>Flush logs</span></button>
      <button class="act accent" id="psave" title="pm2 save — restore this list on reboot">${ic('download',15)}<span>pm2 save</span></button>
    </div>
    <div class="dgauges" id="dg"></div>
    <pre id="out" class="term hidden"></pre>
    <nav class="tabs">${[['overview','info'],['logs','logs']].map(([t,i])=>`<a data-t="${t}" class="${t===S.tab?'on':''}">${ic(i,14)} ${t[0].toUpperCase()+t.slice(1)}</a>`).join('')}<i class="ink"></i></nav>
    <div id="tabbody"></div>`;
  renderPHead();updPGauges();
  $('#dclose').onclick=()=>closeDetail();
  $$('#detail [data-p]').forEach(b=>b.onclick=()=>pAction(b,b.dataset.p));
  $('#psave').onclick=e=>pSave(e.currentTarget);
  $$('#detail .tabs a').forEach(a=>a.onclick=()=>{stopLogs();S.tab=a.dataset.t;$$('#detail .tabs a').forEach(x=>x.classList.toggle('on',x===a));moveInk();pTab()});
  requestAnimationFrame(moveInk);pTab();
}
function pTab(){({overview:pOverview,logs:pLogs})[S.tab]($('#tabbody'),S.sel)}
function renderPHead(){const p=S.sel,dh=$('#dh');if(!dh)return;
  dh.innerHTML=`<h2>${esc(p.name)} <span class="dim" style="font-weight:500">#${p.id}</span></h2><div class="dr-sub">${pStatus(p)}<span>${pUp(p)}</span><span>${ic('server',13)} ${esc(p.server)}</span><span>${ic('lock',13)} ${esc(p.user)}</span></div>`;
  const ico=$('#detail .dr-ico');if(ico){ico.className='dr-ico '+(pRun(p)?'run':'stop');ico.innerHTML=ic('bolt',24)}}
function updPGauges(){const p=S.sel,dg=$('#dg');if(!dg)return;
  const g=(l,v,suf,pc)=>`<div class="g"><div class="l">${l}</div><div class="v">${v}<small>${suf}</small></div>${pc!=null?`<div class="t"><i style="width:${clamp(pc)}%;background:${pgrad(pc)}"></i></div>`:''}</div>`;
  const [mv,mu]=fmtB(p.mem).split(' ');
  dg.innerHTML=(pRun(p)?g('CPU',(p.cpu||0).toFixed(1),'%',p.cpu||0)+g('Memory',mv,' '+(mu||'')):'')+g('Restarts',p.restarts||0,p.unstable?` · ${p.unstable} unstable`:'')+g(pRun(p)?'Uptime':'Status',pRun(p)?fmtUp((Date.now()-p.uptime)/1000):esc(p.status),'')}
function pArgs(p){return{server:p.server,user:p.user,home:p.home,id:p.id}}
async function pAction(btn,a){const p=S.sel;
  if(a!=='start'&&!await confirmBox(`<b>pm2 ${a}</b> <code>${esc(p.name)}</code> (user <b>${esc(p.user)}</b>) on <b>${esc(p.server)}</b>?`,a[0].toUpperCase()+a.slice(1),a==='stop'||a==='flush'))return;
  const head=`<span class="p">$ pm2 ${a} ${p.id}</span>  <span class="ts">${esc(p.user)}@${esc(p.server)}</span>\n`;out(head+'<span class="spin"></span> running…');
  await busy(btn,async()=>{try{const j=await api('/api/pm2_action',{...pArgs(p),action:a});
      if(j.pm2)S.pm2[p.server]=j.pm2;
      out(head+colorize(j.output||'')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
      toast(`${esc(p.name)}: ${a} ${j.rc?'failed':'done'}`,j.rc?'bad':'ok')}
    catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  renderRows(true);pRefreshSel();if(S.tab==='logs')pTab()}
async function pSave(btn){const p=S.sel;
  if(!await confirmBox(`Run <code>pm2 save</code> for user <b>${esc(p.user)}</b> on <b>${esc(p.server)}</b>?<br><br><span class="dim">Saves the current process list (online + stopped) so PM2 restores it after a reboot.</span>`,'Save'))return;
  await busy(btn,async()=>{try{const j=await api('/api/pm2_save',pArgs(p));out(`<span class="p">$ pm2 save</span>\n${colorize(j.output||'')}`);toast('pm2 list saved','ok')}
    catch(e){toast(esc(e.message),'bad')}})}
function pOverview(b,p){
  const cp=v=>`<span class="copy" data-copy="${esc(v)}" title="copy">${ic('copy',13)}</span>`;
  const pm=p.mine?`pm2`:`sudo -u ${p.user} PM2_HOME=${p.home} pm2`;
  const term=`ssh -t ${p.server} "${pm} logs ${p.id}"`;
  const row=(k,v)=>v===''||v==null?'':`<div>${k}</div><div>${v}</div>`;
  b.innerHTML=`<div class="kv">
   ${row('Script',p.script?`<code>${esc(p.script)}</code>${cp(p.script)}`:'')}
   ${row('Directory',p.cwd?`<code>${esc(p.cwd)}</code>${cp(p.cwd)}`:'')}
   ${row('Arguments',p.args?`<code>${esc(p.args)}</code>`:'')}
   ${row('Runs as',`<b>${esc(p.user)}</b> <span class="dim">· PM2_HOME</span> <code>${esc(p.home)}</code>`)}
   ${row('Mode',`${esc((p.mode||'').replace('_mode',''))}${p.instances>1?` · ${p.instances} instances`:''} <span class="dim">· pid</span> ${p.pid||'–'}`)}
   ${row('Interpreter',`${esc(p.interp||'')}${p.node?` <span class="dim">· node</span> ${esc(p.node)}`:''}`)}
   ${row('Version',p.version&&p.version!=='N/A'?esc(p.version):'')}
   ${row('Auto restart',(p.autorestart?'yes':'no')+(p.maxmem?` <span class="dim">· max memory</span> ${fmtB(+p.maxmem||0)}`:'')+(p.cron?` <span class="dim">· cron</span> <code>${esc(p.cron)}</code>`:'')+(p.watch?' <span class="dim">· watching files</span>':''))}
   ${row('Started',p.created?new Date(p.created).toLocaleString():'')}
   ${row('Out log',p.out?`<code>${esc(p.out)}</code>${cp(p.out)}`:'')}
   ${row('Error log',p.err?`<code>${esc(p.err)}</code>${cp(p.err)}`:'')}
   ${row('Terminal',`<code>${esc(term)}</code>${cp(term)}`)}
  </div>
  <div class="row"><button class="btn primary" id="golog">${ic('logs',15)} View logs</button></div>`;
  b.querySelectorAll('[data-copy]').forEach(x=>x.onclick=()=>{navigator.clipboard?.writeText(x.dataset.copy).then(()=>toast('Copied to clipboard','ok',1500),()=>toast('Copy failed','bad'))});
  $('#golog').onclick=()=>$('#detail [data-t=logs]').click();
}
function pLogs(b,p){
  b.innerHTML=`<div class="row"><div class="seg" id="lstream"><button data-s="all" class="on">Both</button><button data-s="stdout">Out</button><button data-s="stderr">Error</button></div>
   <select id="ltail"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option><option value="5000">Last 5000</option></select>
   <div class="search" style="min-width:140px"><span>${ic('search',14)}</span><input id="lgrep" placeholder="Filter lines…"></div>
   <label class="toggle" title="show only lines that look like errors"><input type="checkbox" id="lerr"><span></span>Errors only</label>
   <label class="toggle"><input type="checkbox" id="lauto"><span></span>Follow</label><button class="btn" id="lref">${ic('restart',14)}</button></div>
   <pre id="logs" class="term chrome" style="flex:1;min-height:340px"><span class="spin"></span></pre>`;
  let L=[],stream='all';
  const show=()=>{const g=$('#lgrep')?.value.toLowerCase(),el=$('#logs');if(!el)return;const atBottom=el.scrollHeight-el.scrollTop-el.clientHeight<60;
    const parts=L.filter(l=>stream==='all'||l.name===stream).sort((a,b)=>(a.name==='stderr'?0:1)-(b.name==='stderr'?0:1));
    if(!parts.length){el.innerHTML='<span class="dim">(no log files)</span>';return}
    const eo=$('#lerr')?.checked;
    el.innerHTML=parts.map(l=>{let t=l.text.replace(/\n$/,'');if(g||eo)t=t.split('\n').filter(x=>(!g||x.toLowerCase().includes(g))&&(!eo||ERR_RE.test(x))).join('\n');
      return `<span class="p">── ${l.name==='stderr'?'error':'out'} · ${esc(l.path)} ──</span>\n${t?colorHL(t,$('#lgrep').value,l.name==='stderr'):'<span class="dim">(nothing'+(g||eo?' matching':'')+')</span>'}`}).join('\n\n');
    if(atBottom||!el.dataset.init){el.scrollTop=el.scrollHeight;el.dataset.init=1}};
  const load=async()=>{try{const j=await api('/api/pm2_logs',{...pArgs(p),tail:$('#ltail').value});L=j.logs||[];show()}catch(e){const el=$('#logs');if(el)el.innerHTML=`<span class="e">${esc(e.message)}</span>`}};
  $('#lstream').onclick=e=>{const x=e.target.closest('[data-s]');if(!x)return;stream=x.dataset.s;$$('#lstream button').forEach(y=>y.classList.toggle('on',y===x));show()};
  $('#lref').onclick=load;$('#ltail').onchange=load;$('#lgrep').oninput=show;$('#lerr').onchange=show;
  $('#lauto').onchange=e=>{stopLogs();if(e.target.checked){S.logTimer=setInterval(load,3000);load()}};
  load();
}

// ---------- shared helpers ----------
const ERR_RE=/\b(error|err!|fatal|panic|exception|failed|unhandled|refused|denied|ECONN\w*|ETIMEDOUT|EADDRINUSE|TypeError|ReferenceError|SyntaxError)\b/i;
function colorHL(t,g,allErr){const re=g?new RegExp(esc(g).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi'):null;
  return t.split('\n').map(l=>{let e=esc(l);if(re)e=e.replace(re,m=>`<mark>${m}</mark>`);
    if(allErr||ERR_RE.test(l))return`<span class="e">${e}</span>`;if(/\b(warn|warning|deprecated)\b/i.test(l))return`<span class="w">${e}</span>`;
    return e.replace(/^(\d{4}-\d\d-\d\d[T ][\d:.,]+Z?)/,'<span class="ts">$1</span>')}).join('\n')}
const fmtD=b=>{if(!b)return'–';const u=['B','kB','MB','GB','TB'];let i=0;while(b>=1000&&i<4){b/=1000;i++}return (i?b.toFixed(b<10?1:0):b)+' '+u[i]};
function typeConfirm(title,html,word,okLabel){return new Promise(res=>{
  modal(`<h3>${ic('alert',20)} ${title}</h3>${html}<div class="form"><label>Type <code>${esc(word)}</code> to confirm</label><input id="tcn" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} ${esc(okLabel)}</button></div>`);
  $('#tcn').oninput=()=>{$('#myes').disabled=$('#tcn').value!==word};$('#tcn').focus();
  $('#tcn').onkeydown=e=>{if(e.key==='Enter'&&!$('#myes').disabled)$('#myes').click()};
  $('#mno').onclick=()=>{closeModal();res(false)};$('#myes').onclick=()=>{closeModal();res(true)}})}
function errModal(title,body){modal(`<h3>${ic('alert',20)} ${title}</h3><pre class="term" style="max-height:55vh;overflow:auto;white-space:pre-wrap">${body}</pre><div class="row end"><button class="btn" id="mno">Close</button></div>`);$('#mno').onclick=closeModal}

// ---------- bulk select (containers) ----------
function renderBulk(){const b=$('#bulkbar');if(!b)return;
  const res=S.view==='list'&&S.mode==='docker'&&S.dtab!=='containers'&&S.rpicked.size>0;
  const on=S.view==='list'&&S.mode==='docker'&&S.dtab==='containers'&&S.picked.size>0;
  if(!on&&!res){b.classList.add('hidden');return}
  if(b.dataset.busy)return;
  b.classList.remove('hidden');
  if(res){const n=S.rpicked.size,w={images:'image',volumes:'volume',networks:'network'}[S.dtab];
    b.innerHTML=`<b>${n} ${w}${n>1?'s':''} selected</b><button class="btn sm danger" data-ba="rdel">${ic('trash',13)} Delete</button><button class="btn ghost sm" data-ba="rclear">${ic('x',13)} Clear</button>`;return}
  b.innerHTML=`<b>${S.picked.size} selected</b><button class="btn sm" data-ba="restart">${ic('restart',13)} Restart</button><button class="btn sm" data-ba="stop">${ic('stop',12)} Stop</button>
    <button class="btn sm" data-ba="start">${ic('play',12)} Start</button><button class="btn sm danger" data-ba="remove">${ic('trash',13)} Remove</button>
    <button class="btn ghost sm" data-ba="clear" title="Clear selection">${ic('x',13)} Clear</button>`}
$('#bulkbar').onclick=e=>{const x=e.target.closest('[data-ba]');if(!x||$('#bulkbar').dataset.busy)return;
  if(x.dataset.ba==='clear'){S.picked.clear();renderRows(true);return}
  if(x.dataset.ba==='rclear'){S.rpicked.clear();renderRows(true);return}
  if(x.dataset.ba==='rdel')return resBulk();bulkDo(x.dataset.ba)};
async function resBulk(){const t=S.dtab,sv=S.fserver,r=S.res[sv+'|'+t];if(!r||!r.items)return;
  const items=r.items.filter(i=>S.rpicked.has(rkey(t,i))&&rcan(t,i)),ids=[...new Set(items.map(i=>rkey(t,i)))];if(!ids.length){S.rpicked.clear();renderRows(true);return}
  const w={images:'image',volumes:'volume',networks:'network'}[t]+(ids.length>1?'s':'');
  const warn=t==='volumes'?'<b>All data inside these volumes is lost forever.</b>':t==='images'?'Images used by stopped containers will be refused by docker until those containers are removed.':'';
  const list=`<div class="uchips" style="max-height:170px;overflow:auto;margin:10px 0">${ids.map(k=>`<span class="uchip" title="${esc(k)}">${esc(k.startsWith('sha256:')?k.slice(7,19):k)}</span>`).join('')}</div>`;
  if(!await typeConfirm(`Delete ${ids.length} ${w}`,`<p>Delete these ${w} on <b>${esc(sv)}</b>? This cannot be undone. ${warn}</p>${list}`,'delete',`Delete ${ids.length}`))return;
  const bb=$('#bulkbar');bb.dataset.busy=1;bb.innerHTML=`<span class="spin"></span> <b>Deleting ${ids.length} ${w}…</b>`;
  try{const j=await api('/api/dres_bulk',{server:sv,kind:t,ids,confirm:'delete'});const bad=j.results.filter(x=>x.rc!==0),good=j.results.length-bad.length;
    j.results.filter(x=>x.rc===0).forEach(x=>S.rpicked.delete(x.id));
    if(!bad.length)toast(`Deleted ${good} ${w}`,'ok');
    else errModal(`${good} deleted, ${bad.length} refused`,bad.map(x=>`<span class="e">✗ ${esc(x.id)}</span>\n${esc(x.output.trim())}`).join('\n\n'))}
  catch(e){toast(esc(e.message),'bad')}
  delete bb.dataset.busy;await loadRes(t);renderBulk()}
async function bulkDo(a){
  const items=[...S.picked].map(k=>S.containers.find(c=>c.server+'/'+c.name===k)).filter(Boolean);
  if(!items.length){S.picked.clear();renderRows(true);return}
  const n=items.length,pl=n>1?'s':'',run=items.filter(c=>c.running).length;
  const list=`<div class="uchips" style="max-height:150px;overflow:auto;margin:10px 0">${items.map(c=>`<span class="uchip ${c.running?'run':''}">${S.fserver?'':esc(c.server)+' › '}${esc(c.name)}</span>`).join('')}</div>`;
  let extra={};
  if(a==='remove'){
    const ok=await new Promise(res=>{
      modal(`<h3>${ic('alert',20)} Remove ${n} container${pl}</h3><p>These containers will be deleted. This cannot be undone. Images and named volumes stay.</p>${list}
       <div class="form">${run?`<label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmf" style="width:auto!important"> ${run} of them ${run>1?'are':'is'} <b>running</b>: force (stop + remove)</label>`:''}
       <label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmv" style="width:auto!important"> Also delete their anonymous volumes (<code>-v</code>)</label>
       <label>Type <code>delete</code> to confirm</label><input id="rmn" autocomplete="off" spellcheck="false"></div>
       <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} Remove ${n}</button></div>`);
      const chk=()=>{$('#myes').disabled=!($('#rmn').value.trim()==='delete'&&(!run||$('#rmf').checked))};
      $('#rmn').oninput=chk;if($('#rmf'))$('#rmf').onchange=chk;$('#rmn').focus();
      $('#mno').onclick=()=>{closeModal();res(false)};
      $('#myes').onclick=()=>{extra={confirm:'delete',force:!!($('#rmf')&&$('#rmf').checked),volumes:$('#rmv').checked};closeModal();res(true)}});
    if(!ok)return;
  }else if(!await confirmBox(`<b>${a}</b> these ${n} container${pl}?${list}`,a[0].toUpperCase()+a.slice(1)+' '+n,a==='stop'))return;
  const bb=$('#bulkbar');bb.dataset.busy=1;bb.innerHTML=`<span class="spin"></span> <b>${a}: ${n} container${pl}…</b>`;
  try{const j=await api('/api/bulk',{action:a,items:items.map(c=>({server:c.server,name:c.name})),...extra});
    const bad=j.results.filter(r=>r.rc!==0),good=j.results.length-bad.length;
    if(a==='remove')j.results.filter(r=>r.rc===0).forEach(r=>S.picked.delete(r.server+'/'+r.name));
    if(!bad.length)toast(`${a}: ${good} container${good>1?'s':''} done`,'ok');
    else errModal(`${a}: ${good} done, ${bad.length} failed`,bad.map(r=>`<span class="e">✗ ${esc(r.server)} › ${esc(r.name)}</span>\n${esc(r.output.trim())}`).join('\n\n'));
  }catch(e){toast(esc(e.message),'bad')}
  delete bb.dataset.busy;await scan(S.fserver||undefined);renderBulk()}

// ---------- images / volumes / networks tabs ----------
$('#dtabs').onclick=async e=>{const a=e.target.closest('[data-dt]');if(!a||a.dataset.dt===S.dtab)return;if(S.sel&&!await closeDetail())return;setDtab(a.dataset.dt)};
function setDtab(t){S.dtab=t;S.rpicked.clear();$$('#dtabs a').forEach(x=>x.classList.toggle('on',x.dataset.dt===t));
  const c=t==='containers';$('#fseg').classList.toggle('hidden',!c);$('#llive').classList.toggle('hidden',!c);$('#lcomp').classList.toggle('hidden',!c||S.mode==='pm2');
  $('#q').value='';$('#q').placeholder=c?(S.mode==='pm2'?'Filter PM2 processes, users, scripts…':'Filter containers, images, projects…'):`Filter ${t}…`;
  if(!c&&S.fserver&&!S.res[S.fserver+'|'+t])loadRes(t);renderRows()}
function syncDtabs(){const show=S.mode==='docker'&&!!S.fserver;$('#dtabs').classList.toggle('hidden',!show);
  if(!show&&S.dtab!=='containers')setDtab('containers');
  ['images','volumes','networks'].forEach(t=>{const r=S.res[S.fserver+'|'+t];$('#dt-'+t).textContent=r&&r.items?r.items.length:'·'})}
async function loadRes(t,o={}){const sv=S.fserver,k=sv+'|'+t,prev=S.res[k]||{};
  if(prev.sizes&&o.sizes==null)o.sizes=1;
  S.res[k]={...prev,loading:true,error:null};if(S.dtab===t)renderRows(true);
  try{const j=await api('/api/dres',{server:sv,kind:t,...o});S.res[k]={items:j.items,sizes:!!o.sizes};
    if(S.fserver===sv&&S.dtab===t){const ok=new Set(j.items.filter(i=>rcan(t,i)).map(i=>rkey(t,i)));[...S.rpicked].forEach(x=>ok.has(x)||S.rpicked.delete(x))}}catch(e){S.res[k]={...prev,loading:false,error:e.message}}
  if(S.fserver===sv){$('#dt-'+t).textContent=S.res[k].items?S.res[k].items.length:'·';if(S.dtab===t)renderRows(true)}}
function chips(arr,run){return arr.length?`<div class="uchips">${arr.slice(0,4).map(x=>`<span class="uchip" title="${esc(x)}">${esc(x)}</span>`).join('')}${arr.length>4?`<span class="dim small">+${arr.length-4}</span>`:''}</div>`:'<span class="dim small">—</span>'}
function rkey(t,i){return t==='images'?((i.repo!=='<none>'&&i.tag!=='<none>')?i.repo+':'+i.tag:i.id):i.name}
function rcan(t,i){return t==='images'?!i.running:t==='volumes'?!i.used.length:!i.builtin&&!i.used.length}
function rck(t,i){const k=rkey(t,i),ok=rcan(t,i);return `<div><input type="checkbox" class="ck" data-rpick="${esc(k)}" ${S.rpicked.has(k)?'checked':''} ${ok?'':'disabled title="in use — can\'t delete"'}></div>`}
function renderRes(){const t=S.dtab,r=S.res[S.fserver+'|'+t];
  if(!r||(r.loading&&!r.items)){$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:44px;margin:8px;border-radius:10px"></div>'.repeat(5)}</div>`;return}
  if(r.error&&!r.items){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('alert',22)}</div><b>Could not load ${t}</b><div>${esc(r.error)}</div></div>`;return}
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean),all=r.items;
  const its=all.map((x,i)=>[x,i]).filter(([x])=>q.every(w=>JSON.stringify(x).toLowerCase().includes(w)));
  const spin=r.loading?'<span class="spin"></span>':'';
  let sum='',head='',rows='';
  if(t==='images'){const free=all.filter(i=>!i.used.length),tb=all.reduce((a,i)=>a+i.bytes,0),fb=free.reduce((a,i)=>a+i.bytes,0);
    sum=`<span><b>${all.length}</b> images · ${fmtD(tb)}</span><span><span class="tag free">${free.length} unused</span> ${fmtD(fb)}</span>${spin}<span class="grow"></span><span class="dim small">Delete all unused at once from <a data-disk="1" style="cursor:pointer;color:var(--at)">Disk cleanup</a></span>`;
    head=['Image','Size','Created','Used by containers',''];
    rows=its.map(([i,ix])=>{const nm=i.repo==='<none>'?'<untagged>':i.repo+':'+i.tag;
      return `<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b title="${esc(nm)}">${esc(nm)}</b><span>${esc(i.id.replace('sha256:','').slice(0,12))}</span></div><span class="mono small">${esc(i.size)}</span><span class="dim small">${esc(i.created)}</span>
       <div>${i.used.length?chips(i.used):'<span class="tag free">unused</span>'}</div>
       <div style="text-align:right"><button class="btn sm danger" data-rm="${esc(i.id)}" data-kind="images" ${r.loading?'disabled':''} ${i.running?'disabled title="a running container uses this image"':''}>${ic('trash',13)} Delete</button></div></div>`}).join('')}
  else if(t==='volumes'){const free=all.filter(i=>!i.used.length);
    sum=`<span><b>${all.length}</b> volumes</span><span><span class="tag free">${free.length} not attached</span></span>${r.sizes?`<span>${fmtD(all.reduce((a,i)=>a+i.bytes,0))} total</span>`:`<button class="btn sm" data-sizes="1" ${r.loading?'disabled':''}>${ic('disk',13)} Show sizes</button>`}${spin}`;
    head=['Volume','Size','Status','Attached to',''];
    rows=its.map(([i,ix])=>`<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b title="${esc(i.name)}">${esc(i.name.length>40?i.name.slice(0,12)+'…'+i.name.slice(-8):i.name)}</b><span>${esc(i.driver)}</span></div>
       <span class="mono small">${r.sizes?esc(i.size||'–'):'<span class="dim">–</span>'}</span><span>${i.used.length?(i.running?'<span class="tag use">in use</span>':'<span class="tag mut">stopped ctr</span>'):'<span class="tag free">not attached</span>'}</span>
       <div>${chips(i.used)}</div><div style="text-align:right"><button class="btn sm danger" data-rm="${esc(i.name)}" data-kind="volumes" ${r.loading?'disabled':''} ${i.used.length?'disabled title="attached to a container — remove the container first"':''}>${ic('trash',13)} Delete</button></div></div>`).join('')}
  else{sum=`<span><b>${all.length}</b> networks</span><span class="dim small">bridge, host and none are built in and can't be deleted</span>${spin}`;
    head=['Network','Subnet','Status','Containers',''];
    rows=its.map(([i,ix])=>`<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b>${esc(i.name)}</b><span>${esc(i.driver)} · ${esc(i.scope)}</span></div><span class="mono small">${esc(i.subnet||'–')}</span>
       <span>${i.builtin?'<span class="tag mut">built-in</span>':i.used.length?'<span class="tag use">in use</span>':'<span class="tag free">unused</span>'}</span><div>${chips(i.used)}</div>
       <div style="text-align:right">${i.builtin?'':`<button class="btn sm danger" data-rm="${esc(i.name)}" data-kind="networks" ${r.loading?'disabled':''} ${i.used.length?'disabled title="containers are connected"':''}>${ic('trash',13)} Delete</button>`}</div></div>`).join('')}
  $('#rows').innerHTML=`<div class="grp"><div class="rsum">${sum}</div>${r.error?`<div class="note warn" style="margin:10px 16px">${esc(r.error)}</div>`:''}<div class="rrow h"><div>${(()=>{const ks=its.filter(([i])=>rcan(t,i)).map(([i])=>rkey(t,i));return ks.length?`<input type="checkbox" class="ck" data-rall="1" title="Select all that can be deleted" ${ks.every(k=>S.rpicked.has(k))?'checked':''}>`:''})()}</div>${head.map(h=>`<span>${h}</span>`).join('')}</div>${rows||`<div class="dim" style="padding:24px;text-align:center">Nothing ${q.length?'matches':'here'}</div>`}</div>`}
$('#rows').addEventListener('click',e=>{if(S.mode!=='docker'||S.dtab==='containers')return;
  if(e.target.closest('[data-disk]'))return openDisk(S.fserver);
  if(e.target.closest('[data-sizes]'))return loadRes(S.dtab,{sizes:1});
  const rp=e.target.closest('[data-rpick]');if(rp){e.stopPropagation();if(rp.disabled)return;const k=rp.dataset.rpick;S.rpicked.has(k)?S.rpicked.delete(k):S.rpicked.add(k);renderRows(true);return}
  if(e.target.closest('[data-rall]')){const r=S.res[S.fserver+'|'+S.dtab];if(!r||!r.items)return;const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const ks=r.items.filter(i=>rcan(S.dtab,i)&&q.every(w=>JSON.stringify(i).toLowerCase().includes(w))).map(i=>rkey(S.dtab,i)),all=ks.every(k=>S.rpicked.has(k));
    ks.forEach(k=>all?S.rpicked.delete(k):S.rpicked.add(k));renderRows(true);return}
  const b=e.target.closest('[data-rm]');if(!b||b.disabled)return;const k=b.dataset.kind,r=S.res[S.fserver+'|'+k];if(!r||r.loading||k!==S.dtab)return;
  const it=r.items.find(i=>(k==='images'?i.id:i.name)===b.dataset.rm);if(it)resRm(k,it)});
async function resRm(t,i){const sv=S.fserver;let id,confirm;
  if(t==='images'){id=(i.repo!=='<none>'&&i.tag!=='<none>')?i.repo+':'+i.tag:i.id;
    if(!await confirmBox(`Delete image <code>${esc(i.repo==='<none>'?i.id.slice(7,19):id)}</code> (${esc(i.size)}) from <b>${esc(sv)}</b>?${i.used.length?`<br><br><span class="dim">Stopped container(s) ${i.used.map(esc).join(', ')} still use it, so docker will refuse until they are removed.</span>`:''}`,'Delete image',true))return}
  else if(t==='volumes'){id=confirm=i.name;
    if(!await typeConfirm('Delete volume',`<p>Delete volume <code>${esc(i.name)}</code> on <b>${esc(sv)}</b>? <b>All data inside it is lost forever.</b></p>`,i.name,'Delete volume'))return}
  else{id=i.name;if(!await confirmBox(`Delete network <code>${esc(i.name)}</code> on <b>${esc(sv)}</b>?`,'Delete network',true))return}
  try{const j=await api('/api/dres_rm',{server:sv,kind:t,id,confirm});
    if(j.rc)errModal('Docker refused',esc(j.output||('exit '+j.rc)));else toast(`Deleted ${esc(id.length>40?id.slice(0,40)+'…':id)}`,'ok')}
  catch(e){toast(esc(e.message),'bad')}
  loadRes(t)}

// ---------- MySQL / MariaDB: export, import ----------
const DB={};
function openDb(server){Object.assign(DB,{server,data:null,files:null,sys:false,busy:false});
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Databases · ${esc(server)}</h3>
   <p class="small mut" style="margin:2px 0 0">MySQL / MariaDB in Docker containers or installed on the server. Export makes a <code>.sql.gz</code> backup on the server that you can download; import loads a <code>.sql</code> or <code>.sql.gz</code> file.</p>
   <div id="dbbody" style="margin-top:10px"><div class="mut" style="padding:24px;text-align:center"><span class="spin"></span> looking for databases…</div></div>
   <div id="dbpane"></div>
   <div class="dbsec"><div class="row" style="gap:8px"><b>${ic('folder',14)} Backup files on the server</b><span class="dim small mono" id="dbdir" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:rtl;text-align:left"></span><span class="grow"></span>
     <button class="btn sm" id="dbup" title="Upload a .sql or .sql.gz file from this computer, then import it">${ic('upload',13)} Upload .sql…</button><input type="file" id="dbfile" accept=".sql,.gz" class="hidden">
     <button class="btn sm" id="dbref" title="Refresh">${ic('restart',13)}</button></div><div id="dbfiles" class="fblist" style="max-height:30vh"></div></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=async()=>{if(DB.busy&&!await confirm2('An export or import is still running. Close this window anyway? It keeps running on the server.','Close'))return;closeModal()};
  $('#dbref').onclick=()=>{dbLoad();dbFiles()};
  $('#dbup').onclick=()=>$('#dbfile').click();
  $('#dbfile').onchange=e=>{const f=e.target.files[0];e.target.value='';if(f)dbImportForm(null,null,{local:f})};
  $('#dbbody').onclick=dbClick;$('#dbfiles').onclick=dbClick;
  dbLoad();dbFiles()}
async function dbLoad(){try{DB.data=await api('/api/db_list',{server:DB.server})}
  catch(e){if($('#dbbody'))$('#dbbody').innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  dbRender()}
async function dbFiles(){try{const j=await api('/api/db_files',{server:DB.server});DB.files=j.files;if($('#dbdir'))$('#dbdir').textContent=j.dir}
  catch(e){if($('#dbfiles'))$('#dbfiles').innerHTML=`<div class="note bad" style="margin:10px">${esc(e.message)}</div>`;return}
  const el=$('#dbfiles');if(!el)return;
  el.innerHTML=DB.files.length?DB.files.map(f=>`<div class="dbrow" data-file="${esc(f.name)}"><span class="mono" title="${esc(f.name)}">${esc(f.name)}</span>
     <span class="dim small">${fmtB(f.size)}</span><span class="dim small">${new Date(f.mtime*1000).toLocaleString()}</span>
     <span class="dbacts"><button class="btn sm primary" data-da="dl">${ic('download',13)} Download</button><button class="btn sm" data-da="rest" title="Put this backup back into its database">${ic('restart',13)} Restore…</button><button class="btn sm ghost" data-da="imp" title="Import into any database">${ic('upload',13)} Import…</button><button class="btn sm" data-da="rm" title="Delete this file from the server">${ic('x',13)}</button></span></div>`).join('')
   :'<div class="mut small" style="padding:14px">No backups yet. Exports are saved here.</div>'}
const dbInst=id=>(DB.data&&DB.data.instances.find(i=>i.inst===id));
function dbRender(){const el=$('#dbbody');if(!el||!DB.data)return;const d=DB.data;
  if(!d.instances.length){el.innerHTML=`<div class="note warn">No MySQL or MariaDB found on ${esc(DB.server)}: no running container from a mysql / mariadb / percona image, and no MySQL server installed on the host.
     ${d.hostcli?`<div class="row" style="margin-top:8px"><button class="btn sm" data-da="login" data-inst="host">${ic('lock',13)} Connect to a MySQL server…</button><span class="dim small">e.g. a managed database (RDS) reachable from this server</span></div>`:''}</div>`;return}
  el.innerHTML=d.instances.map(i=>{const dbs=i.dbs.filter(x=>DB.sys||!x.system),hid=i.dbs.length-dbs.length;
    return `<div class="dbinst" data-inst="${esc(i.inst)}"><div class="row" style="gap:8px;flex-wrap:wrap">
      <b>${esc(i.label)}</b><span class="tag mut">${i.kind==='host'?'on the server':'container'}</span>
      <span class="dim small mono" title="${esc(i.image)}">${esc(i.version?(/mariadb/i.test(i.version)?'MariaDB ':'MySQL ')+i.version.replace(/-.*$/,''):i.image)}${i.user?' · '+esc(i.user):''}</span>
      <span class="grow"></span>
      ${i.ok?`<button class="btn sm" data-da="query" title="Run SQL here and see the results as a table (read-only unless you allow changes)">${ic('code',13)} Query</button><button class="btn sm" data-da="shell" title="Open the mysql command line in the terminal">${ic('term',13)} SQL shell</button><button class="btn sm" data-da="expall" title="All databases in one file">${ic('download',13)} Export all</button><button class="btn sm" data-da="imp">${ic('upload',13)} Import…</button>`:''}
      <button class="btn sm ghost" data-da="login" title="Use a different MySQL user">${ic('lock',13)} ${i.login?'Login: '+esc(i.login.sudo&&!i.login.user?'sudo':i.login.user||'default'):'Log in…'}</button></div>
     ${i.ok?`<div class="fblist" style="margin-top:8px;max-height:34vh">${dbs.map(x=>`<div class="dbrow" data-db="${esc(x.name)}"><span class="mono" title="${esc(x.name)}">${ic('disk',13)} ${esc(x.name)}${x.system?' <span class="tag mut">system</span>':''}</span>
        <span class="dim small">${fmtB(x.size)}</span><span class="dim small">${x.tables} table${x.tables===1?'':'s'}</span>
        <span class="dbacts"><button class="btn sm ghost" data-da="query" title="Run SQL on this database">${ic('code',13)} Query</button><button class="btn sm ghost" data-da="shell" title="mysql command line with this database selected">${ic('term',13)}</button><button class="btn sm primary" data-da="exp">${ic('download',13)} Export</button><button class="btn sm" data-da="imp">${ic('upload',13)} Import…</button></span></div>`).join('')
        ||'<div class="mut small" style="padding:12px">No databases yet. Use Import… to create one from a file.</div>'}</div>
        ${hid||DB.sys?`<label class="small dim" style="display:flex;gap:6px;align-items:center;margin-top:6px;cursor:pointer"><input type="checkbox" data-da="sys" ${DB.sys?'checked':''}> show system databases (${i.dbs.filter(x=>x.system).length})</label>`:''}`
      :`<div class="note ${i.need_login?'warn':'bad'}" style="margin-top:8px">${i.need_login?'Could not log in automatically. ':''}<span class="mono small" style="white-space:pre-wrap">${esc(i.error)}</span>
        ${i.need_login?`<div style="margin-top:8px"><button class="btn sm primary" data-da="login">${ic('lock',13)} Log in…</button></div>`:''}</div>`}</div>`}).join('')
   +(d.hostcli&&!d.instances.some(i=>i.inst==='host')?`<div class="row" style="margin-top:8px"><button class="btn sm ghost" data-da="login" data-inst="host">${ic('lock',13)} Connect to another MySQL server…</button></div>`:'')}
function dbClick(e){const b=e.target.closest('[data-da]');if(!b)return;const a=b.dataset.da;
  if(a==='sys'){DB.sys=b.checked;dbRender();return}
  const box=b.closest('[data-inst]'),inst=b.dataset.inst||(box&&box.dataset.inst),row=b.closest('[data-db]'),fr=b.closest('[data-file]');
  if(a==='login')return dbLoginForm(inst);
  if(a==='query')return dbQuery(inst,row?row.dataset.db:'');
  if(a==='rest')return dbRestoreFile(fr.dataset.file);
  if(a==='shell'){const i=dbInst(inst);closeModal();openTerm(DB.server,{db:inst,dbn:row?row.dataset.db:'',dbl:i?i.label:'mysql'});return}
  if(a==='exp'||a==='expall')return dbExport(inst,a==='exp'?row.dataset.db:'');
  if(a==='imp')return dbImportForm(fr?null:inst,row?row.dataset.db:null,fr?{file:fr.dataset.file}:{});
  if(a==='dl'){const x=document.createElement('a');x.href=dlUrl(DB.server,$('#dbdir').textContent+'/'+fr.dataset.file);x.download=fr.dataset.file;document.body.appendChild(x);x.click();x.remove();return}
  if(a==='rm')return dbRm(fr.dataset.file)}
function dbPane(h){const p=$('#dbpane');if(!p)return null;p.innerHTML=h?`<div class="dbsec note">${h}</div>`:'';if(h)p.scrollIntoView({block:'nearest',behavior:'smooth'});return p}
function dbLoginForm(inst){const i=dbInst(inst)||{inst:'host',label:'MySQL server',kind:'host'},l=i.login||{},host=inst==='host';
  dbPane(`<b>${ic('lock',14)} Log in to ${esc(i.label)}</b>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr"><div><label>MySQL user</label><input id="dbu" value="${esc(l.user||(host?'':'root'))}" placeholder="${host?'empty = your ~/.my.cnf':'root'}" autocomplete="off" spellcheck="false"></div>
     <div><label>Password</label><input id="dbp" type="password" autocomplete="off"></div></div>
     ${host?`<div class="two"><div><label>Database host <span class="dim">(empty = this server)</span></label><input id="dbh" value="${esc(l.host||'')}" placeholder="e.g. mydb.xxxx.rds.amazonaws.com" spellcheck="false"></div><div><label>Port</label><input id="dbpt" value="${esc(l.port||'')}" placeholder="3306"></div></div>
     <label style="display:flex;gap:8px;align-items:center;cursor:pointer"><input type="checkbox" id="dbsu" ${l.sudo?'checked':''}> Run mysql with sudo <span class="dim">(Ubuntu/Debian: root logs in through the socket, no password)</span></label>`:''}</div>
   <p class="small dim" style="margin:8px 0 0">${ic('lock',11)} The password stays in Adheera's memory only (forgotten when Adheera closes) and is passed to mysql without appearing in any command line.</p>
   <div class="row end" style="gap:8px;margin-top:8px">${i.login?'<button class="btn ghost" id="dbfg">Forget login</button>':''}<button class="btn ghost" id="dbcx">Cancel</button><button class="btn primary" id="dbgo">${ic('check',14)} Log in</button></div>`);
  $('#dbcx').onclick=()=>dbPane('');
  if($('#dbfg'))$('#dbfg').onclick=async()=>{await api('/api/db_login',{server:DB.server,inst,forget:true}).catch(()=>{});dbPane('');dbLoad()};
  $('#dbp').onkeydown=e=>{if(e.key==='Enter')$('#dbgo').click()};setTimeout(()=>($('#dbu').value?$('#dbp'):$('#dbu')).focus(),30);
  $('#dbgo').onclick=async()=>{const b=$('#dbgo');b.disabled=true;b.innerHTML='<span class="spin"></span> Checking…';
    try{await api('/api/db_login',{server:DB.server,inst,user:$('#dbu').value,pw:$('#dbp').value,host:host?$('#dbh').value:'',port:host?$('#dbpt').value:'',sudo:host&&$('#dbsu').checked});
      dbPane('');toast('Logged in','ok');dbLoad()}
    catch(e){b.disabled=false;b.innerHTML=ic('check',14)+' Log in';toast(esc(e.message).replace(/\n/g,'<br>'),'bad',8000)}}}
async function dbExport(inst,db){if(DB.busy){toast('Wait for the running export or import to finish','info');return}
  const i=dbInst(inst),job=Math.random().toString(36).slice(2),what=db?`<code>${esc(db)}</code>`:'all databases';
  DB.busy=true;dbPane(`<b><span class="spin"></span> Exporting ${what} from ${esc(i.label)}…</b><div class="small dim" id="dbprog" style="margin-top:6px">starting mysqldump</div>`);
  const t0=Date.now(),tm=setInterval(async()=>{try{const j=await api('/api/db_progress',{job});if(j.size!=null&&$('#dbprog'))$('#dbprog').textContent=`${fmtB(j.size)} written (compressed) · ${Math.round((Date.now()-t0)/1000)}s`}catch(_){}},1500);
  try{const r=await api('/api/db_export',{server:DB.server,inst,db,job});clearInterval(tm);DB.busy=false;
    dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Exported ${what}</b><span class="dim small">${fmtB(r.size)} in ${Math.round((Date.now()-t0)/1000)}s</span><span class="grow"></span>
      <button class="btn sm primary" id="dbdl">${ic('download',13)} Download to this computer</button><button class="btn sm ghost" id="dbok">OK</button></div>
      <div class="small dim mono" style="margin-top:6px">Saved on the server: ${esc(r.path)}</div>${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbdl').onclick=()=>{const x=document.createElement('a');x.href=dlUrl(DB.server,r.path);x.download=r.name;document.body.appendChild(x);x.click();x.remove()};
    $('#dbok').onclick=()=>dbPane('');dbFiles()}
  catch(e){clearInterval(tm);DB.busy=false;dbPane(`<b style="color:var(--bad)">${ic('alert',14)} Export failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin-top:8px">${esc(e.message)}</pre><div class="row end"><button class="btn sm ghost" id="dbok">OK</button></div>`);$('#dbok').onclick=()=>dbPane('')}}
function dbImportForm(inst,db,src){const ins=(DB.data?DB.data.instances:[]).filter(i=>i.ok);
  if(!ins.length){toast('No database you are logged in to on this server','info');return}
  inst=inst&&dbInst(inst)&&dbInst(inst).ok?inst:ins[0].inst;
  const files=DB.files||[];
  dbPane(`<b>${ic('upload',14)} Import a .sql file</b>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr">
    <div><label>File</label><select id="disrc" style="width:100%">${src.local?`<option value="@local" selected>From this computer: ${esc(src.local.name)} (${fmtB(src.local.size)})</option>`:''}
      ${files.map(f=>`<option value="${esc(f.name)}" ${src.file===f.name?'selected':''}>${esc(f.name)} · ${fmtB(f.size)}</option>`).join('')}<option value="@pick">Choose a file on this computer…</option></select></div>
    <div><label>Into</label><select id="diinst" style="width:100%">${ins.map(i=>`<option value="${esc(i.inst)}" ${i.inst===inst?'selected':''}>${esc(i.label)}</option>`).join('')}</select></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Database</label><select id="didb" style="width:100%"></select></div>
     <div id="dinewbox" class="hidden"><label>New database name</label><input id="dinew" placeholder="e.g. shop_staging" spellcheck="false" autocomplete="off"></div></div>
    <label style="display:flex;gap:8px;align-items:center;cursor:pointer" id="dibkl"><input type="checkbox" id="dibk" checked> Back up this database first <span class="dim">(saved with the other backups, so you can go back)</span></label></div>
   <div id="dichk" class="small" style="margin-top:8px"></div>
   <div class="row end" style="gap:8px;margin-top:8px"><button class="btn ghost" id="dicx">Cancel</button><button class="btn primary" id="digo">${ic('upload',14)} Import</button></div>`);
  let local=src.local||null;
  const fill=()=>{const i=dbInst($('#diinst').value),cur=$('#didb').value||db;
    $('#didb').innerHTML=i.dbs.filter(x=>!x.system).map(x=>`<option value="${esc(x.name)}" ${x.name===cur?'selected':''}>${esc(x.name)}</option>`).join('')+'<option value="@new">+ New database…</option><option value="@whole">Every database in the file (as the file says)</option>';
    if(!i.dbs.some(x=>!x.system&&x.name===cur))$('#didb').value=i.dbs.some(x=>!x.system)?$('#didb').options[0].value:'@new';side()};
  const side=()=>{const nw=$('#didb').value==='@new',wh=$('#didb').value==='@whole';$('#dinewbox').classList.toggle('hidden',!nw);$('#dibk').disabled=nw;$('#dibkl').style.opacity=nw?.5:1;if(nw)setTimeout(()=>$('#dinew').focus(),20);
    $('#dibkl').lastChild.textContent=wh?' (all databases are backed up into one file first)':' (saved with the other backups, so you can go back)';
    $('#dibkl').childNodes[1].textContent=wh?' Back up all databases first ':' Back up this database first '};
  $('#diinst').onchange=fill;$('#didb').onchange=side;fill();
  $('#disrc').onchange=()=>{if($('#disrc').value!=='@pick')return;const inp=document.createElement('input');inp.type='file';inp.accept='.sql,.gz';
    inp.onchange=()=>{const f=inp.files[0];if(!f){$('#disrc').selectedIndex=0;return}local=f;const o=$('#disrc').querySelector('option[value="@local"]')||document.createElement('option');
      o.value='@local';o.textContent=`From this computer: ${f.name} (${fmtB(f.size)})`;$('#disrc').prepend(o);$('#disrc').value='@local'};inp.click()};
  $('#dicx').onclick=()=>dbPane('');
  $('#digo').onclick=()=>dbImport(local)}
async function dbImport(local){if(DB.busy){toast('Wait for the running export or import to finish','info');return}
  const srcv=$('#disrc').value,inst=$('#diinst').value,i=dbInst(inst),nw=$('#didb').value==='@new',db=nw?$('#dinew').value.trim():$('#didb').value,backup=!nw&&$('#dibk').checked;
  if(srcv==='@pick'||(srcv==='@local'&&!local)){toast('Choose a file first','info');return}
  if(!db){toast('Type a name for the new database','info');$('#dinew').focus();return}
  const fname=srcv==='@local'?local.name:srcv;
  if(!/\.sql(\.gz)?$/i.test(fname)){toast('Only .sql or .sql.gz files can be imported','bad');return}
  if(db==='@whole')return dbWhole(local,srcv,inst,$('#dibk').checked);
  if(nw&&i.dbs.some(x=>x.name===db)){toast(`A database named ${esc(db)} already exists — pick it from the list instead`,'bad');return}
  const st=h=>{if($('#dichk'))$('#dichk').innerHTML=h},btn=$('#digo');DB.busy=true;btn.disabled=true;
  try{let name=fname;
    if(srcv==='@local'){const dir=(await api('/api/db_files',{server:DB.server,mk:1})).dir;
      let chk=await api('/api/upcheck',{server:DB.server,dir,names:[name]}),over=false;
      if(chk.exists.length){DB.busy=false;if(!await confirm2(`<code>${esc(name)}</code> is already in <code>${esc(chk.path)}</code>. Replace it with the file from this computer?`,'Replace'))throw new Error('');DB.busy=true;over=true}
      st(`<div class="upl"><b>${esc(name)}</b><div class="mbar"><i id="dibar" style="width:0%;background:var(--a1)"></i></div><span class="dim mono" id="dipct">uploading</span></div>`);
      await upOne(chk.ticket,local,over,p=>{if($('#dibar'))$('#dibar').style.width=(p*100).toFixed(1)+'%';if($('#dipct'))$('#dipct').textContent=p>=1?'checking…':Math.round(p*100)+'%'});dbFiles()}
    st('<span class="spin"></span> checking the file…');
    const c=await api('/api/db_import',{server:DB.server,inst,db,file:name,check:true});
    const sw=c.switches.length?`<div class="note warn" style="margin-top:8px"><b>This file picks its own database</b>, so its data may go there instead of <code>${esc(db)}</code>:<pre class="term" style="margin:6px 0 0">${c.switches.map(esc).join('\n')}</pre></div>`:'';
    st('');DB.busy=false;
    if(!await confirm2(`Import <code>${esc(name)}</code> (${fmtB(c.size)}) into ${nw?'the new database':'the database'} <b>${esc(db)}</b> on <b>${esc(i.label)}</b>?
       ${nw?'':`<br><br>Tables in the file <b>replace</b> the tables with the same name in <b>${esc(db)}</b>. ${backup?'A backup is made first.':'<b style="color:var(--warn)">No backup will be made.</b>'}`}${sw}`,'Import'))throw new Error('');
    DB.busy=true;const t0=Date.now();st(`<span class="spin"></span> ${backup?'backing up '+esc(db)+', then ':''}importing… <span id="ditm"></span>`);
    const tm=setInterval(()=>{if($('#ditm'))$('#ditm').textContent=Math.round((Date.now()-t0)/1000)+'s'},1000);
    let r;try{r=await api('/api/db_import',{server:DB.server,inst,db,file:name,create:nw,backup})}finally{clearInterval(tm)}
    DB.busy=false;dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Imported ${esc(name)} into ${esc(db)}</b><span class="dim small">${r.secs}s</span><span class="grow"></span><button class="btn sm ghost" id="dbok">OK</button></div>
      ${r.backup?`<div class="small dim mono" style="margin-top:6px">Backup from before: ${esc(r.backup.path)} (${fmtB(r.backup.size)})</div>`:''}${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbok').onclick=()=>dbPane('');toast(`Imported into <b>${esc(db)}</b>`,'ok');dbLoad();dbFiles()}
  catch(e){DB.busy=false;if(btn)btn.disabled=false;if(!e.message){st('');return}
    st(`<div class="note bad"><b>Import failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin:6px 0 0;white-space:pre-wrap">${esc(e.message)}</pre></div>`);dbLoad()}}

// ---------- restore an Adheera backup / a whole dump ----------
function dbRestoreFile(file){const ins=(DB.data?DB.data.instances:[]).filter(i=>i.ok);
  if(!ins.length){toast('No database you are logged in to on this server','info');return}
  const safe=x=>x.replace(/[^A-Za-z0-9_.-]+/g,'_').replace(/^[._]+|[._]+$/g,'')||'db';
  const pre=file.replace(/-\d{8}-\d{6}\.sql(\.gz)?$/i,'');let inst=ins[0].inst,db=null;
  for(const i of ins){const L=safe(i.kind==='host'?DB.server:i.label);
    for(const suf of [L,L+'-before-import',L+'-before-restore'])if(pre.endsWith('-'+suf)){inst=i.inst;db=pre.slice(0,-suf.length-1);break}if(db)break}
  if(db==='all-databases'){dbImportForm(inst,null,{file});$('#didb').value='@whole';$('#didb').onchange();return}
  const i=dbInst(inst),hit=db&&i.dbs.find(x=>!x.system&&safe(x.name)===db);
  dbImportForm(inst,hit?hit.name:null,{file});
  if(db&&!hit){$('#didb').value='@new';$('#didb').onchange();$('#dinew').value=db}}
async function dbWhole(local,srcv,inst,backup){const i=dbInst(inst),st=h=>{if($('#dichk'))$('#dichk').innerHTML=h},btn=$('#digo');
  let name=srcv==='@local'?local.name:srcv;DB.busy=true;btn.disabled=true;
  try{if(srcv==='@local'){const dir=(await api('/api/db_files',{server:DB.server,mk:1})).dir;
      let chk=await api('/api/upcheck',{server:DB.server,dir,names:[name]}),over=false;
      if(chk.exists.length){DB.busy=false;if(!await confirm2(`<code>${esc(name)}</code> is already in <code>${esc(chk.path)}</code>. Replace it with the file from this computer?`,'Replace'))throw new Error('');DB.busy=true;over=true}
      st(`<div class="upl"><b>${esc(name)}</b><div class="mbar"><i id="dibar" style="width:0%;background:var(--a1)"></i></div><span class="dim mono" id="dipct">uploading</span></div>`);
      await upOne(chk.ticket,local,over,p=>{if($('#dibar'))$('#dibar').style.width=(p*100).toFixed(1)+'%';if($('#dipct'))$('#dipct').textContent=p>=1?'done':Math.round(p*100)+'%'});dbFiles()}
    DB.busy=false;
    if(!await confirm2(`Restore <code>${esc(name)}</code> on <b>${esc(i.label)}</b> exactly as the file says?<br><br>Every database in the file is created if missing, and its tables <b>replace</b> the tables with the same name. ${backup?'All databases are backed up first.':'<b style="color:var(--warn)">No backup will be made.</b>'}`,'Restore'))throw new Error('');
    DB.busy=true;const t0=Date.now();st(`<span class="spin"></span> ${backup?'backing up all databases, then ':''}restoring… <span id="ditm"></span>`);
    const tm=setInterval(()=>{if($('#ditm'))$('#ditm').textContent=Math.round((Date.now()-t0)/1000)+'s'},1000);
    let r;try{r=await api('/api/db_restore',{server:DB.server,inst,file:name,backup})}finally{clearInterval(tm)}
    DB.busy=false;dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Restored ${esc(name)}</b><span class="dim small">${r.secs}s</span><span class="grow"></span><button class="btn sm ghost" id="dbok">OK</button></div>
      ${r.backup?`<div class="small dim mono" style="margin-top:6px">Backup from before: ${esc(r.backup.path)} (${fmtB(r.backup.size)})</div>`:''}${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbok').onclick=()=>dbPane('');toast('Restored '+esc(name),'ok');dbLoad();dbFiles()}
  catch(e){DB.busy=false;if(btn)btn.disabled=false;if(!e.message){st('');return}
    st(`<div class="note bad"><b>Restore failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin:6px 0 0;white-space:pre-wrap">${esc(e.message)}</pre></div>`);dbLoad()}}

// ---------- SQL query runner ----------
function sqlHist(){try{return JSON.parse(localStorage.getItem('adheera.sqlhist')||'[]')}catch(_){return[]}}
function dbQuery(inst,db){const i=dbInst(inst);if(!i||!i.ok){toast('Log in to this database first','info');return}
  const H=sqlHist();
  dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap;align-items:center"><b>${ic('code',14)} SQL query · ${esc(i.label)}</b><span class="grow"></span>
     <select id="dqdb" title="Database the query runs in"><option value="">(no database)</option>${i.dbs.map(x=>`<option value="${esc(x.name)}" ${x.name===db?'selected':''}>${esc(x.name)}${x.system?' (system)':''}</option>`).join('')}</select>
     <select id="dqlim" title="Rows shown per result"><option value="100">100 rows</option><option value="1000" selected>1,000 rows</option><option value="5000">5,000 rows</option></select>
     ${H.length?`<select id="dqhist" style="max-width:200px" title="Recent queries"><option value="">Recent…</option>${H.map((h,k)=>`<option value="${k}">${esc(h.sql.replace(/\s+/g,' ').slice(0,70))}</option>`).join('')}</select>`:''}
     <label class="toggle" title="Off: only SELECT / SHOW / DESCRIBE / EXPLAIN, inside a read-only transaction"><input type="checkbox" id="dqw"><span></span>Allow changes</label></div>
   <textarea id="dqsql" class="mono" rows="6" spellcheck="false" placeholder="SELECT * FROM users ORDER BY id DESC LIMIT 20;      (Ctrl+Enter runs)" style="width:100%;box-sizing:border-box;margin-top:8px;resize:vertical;font-size:12.5px"></textarea>
   <div class="row" style="gap:8px;margin-top:6px;align-items:center"><span id="dqinfo" class="small dim grow">Read-only: nothing can be changed. Several statements: separate them with ;</span>
     <button class="btn ghost sm" id="dqcx">Close</button><button class="btn primary sm" id="dqgo">${ic('play',12)} Run <span class="dim" style="font-weight:400">Ctrl+Enter</span></button></div>
   <div id="dqres"></div>`);
  const ta=$('#dqsql'),w=$('#dqw');setTimeout(()=>ta.focus(),30);
  w.onchange=()=>{ta.classList.toggle('dqwrite',w.checked);$('#dqinfo').innerHTML=w.checked?`<span style="color:var(--warn)">${ic('alert',12)} Changes are saved right away — there is no undo.</span> Risky statements (DROP, TRUNCATE, DELETE without WHERE…) ask again.`:'Read-only: nothing can be changed. Several statements: separate them with ;'};
  if($('#dqhist'))$('#dqhist').onchange=e=>{const h=H[+e.target.value];if(h){ta.value=h.sql;if(h.db!=null&&[...$('#dqdb').options].some(o=>o.value===h.db))$('#dqdb').value=h.db}e.target.value='';ta.focus()};
  ta.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();$('#dqgo').click()}};
  $('#dqcx').onclick=()=>dbPane('');
  $('#dqgo').onclick=async()=>{const sql=ta.value.trim();if(!sql){ta.focus();return}const b=$('#dqgo'),res=$('#dqres');b.disabled=true;
    res.innerHTML='<div class="small dim" style="margin-top:8px"><span class="spin"></span> running…</div>';
    try{const r=await api('/api/db_query',{server:DB.server,inst,db:$('#dqdb').value,sql,write:w.checked,limit:+$('#dqlim').value});
      const h=sqlHist().filter(x=>x.sql!==sql);h.unshift({sql,db:$('#dqdb').value});try{localStorage.setItem('adheera.sqlhist',JSON.stringify(h.slice(0,30)))}catch(_){}
      DB.qres=r.results;
      res.innerHTML=`<div class="small dim" style="margin-top:8px">${r.statements} statement${r.statements==1?'':'s'} · ${r.ms} ms${r.write?' · <span style="color:var(--warn)">changes allowed</span>':' · read-only'}${r.truncated?' · <span style="color:var(--warn)">output was cut off</span>':''}</div>`
        +(r.error?`<div class="note bad" style="margin-top:8px"><b>Error</b>${r.results.length?' (the statements before it ran)':''}<pre class="term" style="margin:6px 0 0;white-space:pre-wrap">${esc(r.error)}</pre></div>`:'')
        +r.results.map((t,k)=>`<div class="dqbox"><div class="row" style="gap:8px;align-items:center"><span class="mono small dim grow" title="${esc(t.statement)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(t.statement)}</span>
            <span class="small"><b>${t.rows.length+t.more}</b> row${t.rows.length+t.more==1?'':'s'}${t.more?` <span class="dim">(showing ${t.rows.length})</span>`:''}</span>
            ${t.rows.length?`<button class="btn ghost sm" data-qcsv="${k}" title="Copy as CSV">${ic('copy',12)} CSV</button><button class="btn ghost sm" data-qdl="${k}" title="Download as .csv">${ic('download',12)}</button>`:''}</div>
          ${t.cols.length?`<div class="dqwrap"><table class="qtable"><thead><tr>${t.cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${t.rows.map(rw=>`<tr>${rw.map(v=>v===null?'<td class="qnull">NULL</td>':`<td title="${esc(v.length>60?v.slice(0,1000):'')}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:'<div class="small dim" style="padding:6px 2px">No rows.</div>'}</div>`).join('')
        +(!r.error&&!r.results.length?'<div class="small" style="margin-top:8px;color:var(--ok)">'+ic('check',13)+' Done. No rows returned.</div>':'');
      res.onclick=async e=>{const c=e.target.closest('[data-qcsv]'),d=e.target.closest('[data-qdl]');if(!c&&!d)return;const t=DB.qres[+(c||d).dataset[c?'qcsv':'qdl']];
        const cell=v=>v===null?'':/[",\n\r]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v,csv=[t.cols,...t.rows].map(r=>r.map(cell).join(',')).join('\n');
        if(c){try{await navigator.clipboard.writeText(csv);toast(`Copied ${t.rows.length} rows as CSV`,'ok')}catch(_){toast('Could not copy','bad')}}
        else{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.download=`query-${new Date().toISOString().slice(0,19).replace(/[T:]/g,'-')}.csv`;document.body.appendChild(a);a.click();a.remove()}}}
    catch(e){res.innerHTML=e.message.startsWith('Cancelled')?'':`<div class="note bad" style="margin-top:8px"><pre class="term" style="margin:0;white-space:pre-wrap">${esc(e.message)}</pre></div>`}
    finally{b.disabled=false}}}
async function dbRm(name){if(!await confirm2(`Delete the backup file <code>${esc(name)}</code> from the server? This can't be undone.`,'Delete'))return;
  try{await api('/api/db_rmfile',{server:DB.server,name});toast('Deleted '+esc(name),'ok')}catch(e){toast(esc(e.message),'bad')}dbFiles()}

// ---------- systemd services ----------
const SV={timer:null};
function openSvc(server){Object.assign(SV,{server,f:'run',q:'',sel:null,mode:'status',items:null});clearInterval(SV.timer);
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('cpu',18)}</span> Services · ${esc(server)}</h3>
   <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap"><div class="search" style="flex:1;min-width:180px"><span>${ic('search',14)}</span><input id="svq" placeholder="Filter services… nginx, mysql, php-fpm"></div>
    <div class="seg" id="svf"><button data-f="run" class="on">Running <span id="sv-run">·</span></button><button data-f="failed">Failed <span id="sv-failed">·</span></button><button data-f="all">All <span id="sv-all">·</span></button></div>
    <button class="btn sm" id="svref" title="Refresh">${ic('restart',13)}</button></div>
   <div id="svlist" class="fblist" style="max-height:40vh"></div><div id="svpane"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=()=>{clearInterval(SV.timer);closeModal()};$('#svref').onclick=svLoad;
  $('#svq').oninput=e=>{SV.q=e.target.value.toLowerCase();svRender()};$('#svq').focus();
  $('#svf').onclick=e=>{const b=e.target.closest('[data-f]');if(!b)return;SV.f=b.dataset.f;$$('#svf button').forEach(x=>x.classList.toggle('on',x===b));svRender()};
  $('#svlist').onclick=e=>{const r=e.target.closest('[data-u]');if(!r)return;const a=e.target.closest('[data-sa]');
    if(a){e.stopPropagation();a.dataset.sa==='logs'?svShow(r.dataset.u,'logs'):svAct(r.dataset.u,a.dataset.sa,a)}else svShow(r.dataset.u,'status')};
  svLoad()}
const svRun=i=>i.active==='active'||i.active==='activating'||i.active==='reloading';
async function svLoad(){const el=$('#svlist');if(!el)return;if(!SV.items)el.innerHTML='<div class="mut" style="padding:24px;text-align:center"><span class="spin"></span></div>';
  try{SV.items=(await api('/api/svc',{server:SV.server})).items}catch(e){if($('#svlist'))$('#svlist').innerHTML=`<div class="note warn" style="margin:10px">${esc(e.message)}</div>`;return}
  const f=SV.items.filter(i=>i.active==='failed').length;
  if($('#sv-run')){$('#sv-run').textContent=SV.items.filter(svRun).length;$('#sv-failed').textContent=f;$('#sv-failed').style.color=f?'var(--bad)':'';$('#sv-all').textContent=SV.items.length}
  svRender()}
function svRender(){const el=$('#svlist');if(!el||!SV.items)return;
  const its=SV.items.filter(i=>(SV.f==='all'||(SV.f==='failed'?i.active==='failed':svRun(i)))&&(!SV.q||(i.unit+' '+i.desc).toLowerCase().includes(SV.q)))
    .sort((a,b)=>(a.active==='failed'?0:1)-(b.active==='failed'?0:1)||a.unit.localeCompare(b.unit));
  el.innerHTML=its.map(i=>`<div class="svrow ${SV.sel===i.unit?'on':''}" data-u="${esc(i.unit)}"><span class="d ${esc(i.active)}" title="${esc(i.active)} (${esc(i.sub)})"></span>
     <b title="${esc(i.unit)}">${esc(i.unit.replace(/\.service$/,''))}</b><span class="ds" title="${esc(i.desc)}">${esc(i.desc)}</span>
     <span><span class="tag ${i.enabled==='enabled'?'use':'mut'}" title="starts at boot?">${esc(i.enabled||'–')}</span></span>
     <span class="svacts"><button class="btn sm" data-sa="restart">${ic('restart',12)} Restart</button>${svRun(i)?`<button class="btn sm" data-sa="stop">${ic('stop',11)}</button>`:`<button class="btn sm" data-sa="start">${ic('play',11)}</button>`}<button class="btn sm" data-sa="logs">${ic('logs',12)} Logs</button></span></div>`).join('')
    ||`<div class="dim" style="padding:20px;text-align:center">${SV.f==='failed'&&!SV.q?'No failed services 👍':'No services match'}</div>`}
function svShow(u,mode){SV.sel=u;SV.mode=mode;clearInterval(SV.timer);svRender();
  $('#svpane').innerHTML=`<div class="row" style="margin-top:12px;gap:8px;flex-wrap:wrap"><b class="mono">${esc(u)}</b><div class="seg" id="svm"><button data-m="status" class="${mode==='status'?'on':''}">Status</button><button data-m="logs" class="${mode==='logs'?'on':''}">Logs</button></div>
    <span class="grow"></span><select id="svtail" class="${mode==='logs'?'':'hidden'}"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option></select>
    <div class="search ${mode==='logs'?'':'hidden'}" style="min-width:150px"><span>${ic('search',14)}</span><input id="svgrep" placeholder="Filter lines…"></div>
    <label class="toggle ${mode==='logs'?'':'hidden'}"><input type="checkbox" id="svfol"><span></span>Follow</label><button class="btn sm" id="svpref">${ic('restart',13)}</button></div>
   <pre id="svout" class="term chrome" style="max-height:36vh;min-height:160px;overflow:auto;margin-top:8px"><span class="spin"></span></pre>`;
  let txt='';const show=()=>{const o=$('#svout');if(!o)return;const g=($('#svgrep')||{}).value||'';const atB=o.scrollHeight-o.scrollTop-o.clientHeight<60;
    o.innerHTML=colorHL(g?txt.split('\n').filter(l=>l.toLowerCase().includes(g.toLowerCase())).join('\n'):txt,g);if(mode==='logs'&&(atB||!o.dataset.init)){o.scrollTop=o.scrollHeight;o.dataset.init=1}};
  const load=async()=>{if(!$('#svout')){clearInterval(SV.timer);return}
    try{const j=await api('/api/svc_action',{server:SV.server,unit:u,action:mode,tail:($('#svtail')||{}).value});txt=j.output||'(empty)'}catch(e){txt='ERROR: '+e.message}show()};
  $('#svm').onclick=e=>{const b=e.target.closest('[data-m]');if(b&&b.dataset.m!==mode)svShow(u,b.dataset.m)};
  $('#svpref').onclick=load;if($('#svtail'))$('#svtail').onchange=load;if($('#svgrep'))$('#svgrep').oninput=show;
  $('#svfol').onchange=e=>{clearInterval(SV.timer);if(e.target.checked){SV.timer=setInterval(load,3000);load()}};
  load();setTimeout(()=>$('#svpane').scrollIntoView({block:'nearest',behavior:'smooth'}),50)}
async function svAct(u,a,btn){
  if(a!=='start'&&!await new Promise(res=>{const prev=$('#mbox').innerHTML;   // inline confirm inside the services window
      const bar=document.createElement('div');bar.className='note warn';bar.style.margin='10px 0';
      bar.innerHTML=`<b>${a}</b> <code>${esc(u)}</code> on <b>${esc(SV.server)}</b>? ${a==='stop'?'It stays stopped until started again.':'It will be briefly unavailable.'}
        <span style="float:right;display:flex;gap:6px"><button class="btn ghost sm" id="svno">Cancel</button><button class="btn sm ${a==='stop'?'danger':'primary'}" id="svyes">${a[0].toUpperCase()+a.slice(1)}</button></span>`;
      $('#svlist').before(bar);$('#svyes').focus();
      $('#svno').onclick=()=>{bar.remove();res(false)};$('#svyes').onclick=()=>{bar.remove();res(true)}}))return;
  if(btn){btn.disabled=true;btn.innerHTML='<span class="spin"></span>'}
  try{const j=await api('/api/svc_action',{server:SV.server,unit:u,action:a});
    toast(`${esc(u)}: ${a} ${j.rc?'failed':'done'} — ${esc((j.output.match(/now: (\S+)/)||[])[1]||'')}`,j.rc?'bad':'ok');
    if(j.rc&&$('#svlist')){SV.sel=u;svShow(u,'status');setTimeout(()=>{const o=$('#svout');if(o)o.insertAdjacentHTML('afterbegin',`<span class="e">$ systemctl ${a} ${esc(u)}\n${esc(j.output)}</span>\n\n`)},900)}}
  catch(e){toast(esc(e.message),'bad')}
  await svLoad();if(SV.sel===u&&!$('#svout'))svShow(u,'status')}

// ---------- PM2: watch many processes' logs together ----------
const PL={timer:null};
function pmAllLogs(){const procs=pm2Procs();if(!procs.length){toast('No PM2 processes here','info');return}
  clearInterval(PL.timer);PL.procs=procs;PL.data={};
  const def=procs.filter(p=>p.status==='errored'||(p.restarts||0)>0);PL.pick=new Set((def.length?def:procs).slice(0,12).map(pKey));
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('logs',18)}</span> PM2 logs · ${esc(S.fserver)}</h3>
   <div class="rwrap"><div class="rleft" style="max-height:62vh;overflow:auto"><div class="row" style="gap:10px;margin-bottom:6px"><b class="small">Processes</b><span class="grow"></span><a id="plall" class="small" style="cursor:pointer;color:var(--at)">All</a><a id="plnone" class="small" style="cursor:pointer;color:var(--at)">None</a></div><div id="plist"></div></div>
   <div style="min-width:0;display:flex;flex-direction:column;gap:8px"><div class="row" style="gap:8px;flex-wrap:wrap">
     <div class="seg" id="plstream"><button data-s="all" class="on">Both</button><button data-s="stdout">Out</button><button data-s="stderr">Error</button></div>
     <label class="toggle" title="show only lines that look like errors"><input type="checkbox" id="plerr"><span></span>Errors only</label>
     <div class="search" style="flex:1;min-width:140px"><span>${ic('search',14)}</span><input id="plgrep" placeholder="Search in logs…"></div>
     <select id="pltail"><option value="50">Last 50</option><option value="200" selected>Last 200</option><option value="1000">Last 1000</option></select>
     <label class="toggle"><input type="checkbox" id="plfol" checked><span></span>Follow</label><button class="btn sm" id="plref">${ic('restart',13)}</button></div>
    <pre id="plout" class="term chrome" style="height:56vh;overflow:auto;margin:0"><span class="spin"></span></pre></div></div>
   <div class="row end" style="margin-top:10px"><span class="dim small grow" id="plinfo"></span><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  const renderList=()=>{$('#plist').innerHTML=PL.procs.map(p=>`<label style="display:flex;gap:8px;align-items:center;padding:5px 2px;cursor:pointer;font-size:12.5px">
     <input type="checkbox" class="ck" data-pl="${esc(pKey(p))}" ${PL.pick.has(pKey(p))?'checked':''}><span class="pulse st-${pRun(p)?'ok':'error'}" style="margin:0"></span>
     <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.name)} <span class="dim">#${p.id} · ${esc(p.user)}</span></span>${p.restarts?`<span class="hb ${p.restarts>20?'bad':''}">↺${p.restarts}</span>`:''}</label>`).join('')};
  let stream='all';
  const show=()=>{const o=$('#plout');if(!o)return;const g=$('#plgrep').value,gl=g.toLowerCase(),eo=$('#plerr').checked,atB=o.scrollHeight-o.scrollTop-o.clientHeight<60;
    const sel=PL.procs.filter(p=>PL.pick.has(pKey(p)));
    if(!sel.length){o.innerHTML='<span class="dim">Tick processes on the left.</span>';return}
    let hits=0;
    o.innerHTML=sel.map(p=>{const d=PL.data[pKey(p)];let body;
      if(!d)body='<span class="spin"></span>';else if(d.error)body=`<span class="e">${esc(d.error)}</span>`;
      else{const parts=d.logs.filter(l=>stream==='all'||l.name===stream);
        body=parts.map(l=>{let ls=l.text.replace(/\n$/,'').split('\n').filter(Boolean);
          if(eo)ls=ls.filter(x=>ERR_RE.test(x));if(gl)ls=ls.filter(x=>x.toLowerCase().includes(gl));hits+=ls.length;
          return ls.length?`<span class="ts">${l.name==='stderr'?'· error log':'· out log'}</span>\n${colorHL(ls.join('\n'),g,l.name==='stderr')}`:''}).filter(Boolean).join('\n')||'<span class="dim">(nothing'+(eo||gl?' matching':'')+')</span>'}
      return `<span class="p">━━ ${esc(p.name)} #${p.id} · ${esc(p.user)} ━━</span>\n${body}`}).join('\n\n');
    $('#plinfo').textContent=(eo||gl)?`${hits} matching line${hits===1?'':'s'}`:`${sel.length} process${sel.length>1?'es':''} · refreshes every 4s while Follow is on`;
    if(atB||!o.dataset.init){o.scrollTop=o.scrollHeight;o.dataset.init=1}};
  const load=async()=>{if(!$('#plout')){clearInterval(PL.timer);return}
    const sel=PL.procs.filter(p=>PL.pick.has(pKey(p)));
    await Promise.all(sel.map(async p=>{try{const j=await api('/api/pm2_logs',{...pArgs(p),tail:$('#pltail').value});PL.data[pKey(p)]={logs:j.logs||[]}}catch(e){PL.data[pKey(p)]={error:e.message}}}));show()};
  const follow=()=>{clearInterval(PL.timer);if($('#plfol').checked)PL.timer=setInterval(load,4000)};
  renderList();
  $('#plist').onchange=e=>{const k=e.target.dataset.pl;if(!k)return;e.target.checked?PL.pick.add(k):PL.pick.delete(k);
    if(PL.pick.size>20){PL.pick.delete(k);e.target.checked=false;toast('Up to 20 processes at once','info');return}show();if(e.target.checked&&!PL.data[k])load()};
  $('#plall').onclick=()=>{PL.pick=new Set(PL.procs.slice(0,20).map(pKey));renderList();load()};$('#plnone').onclick=()=>{PL.pick.clear();renderList();show()};
  $('#plstream').onclick=e=>{const x=e.target.closest('[data-s]');if(!x)return;stream=x.dataset.s;$$('#plstream button').forEach(y=>y.classList.toggle('on',y===x));show()};
  $('#plerr').onchange=show;$('#plgrep').oninput=show;$('#pltail').onchange=load;$('#plref').onclick=load;$('#plfol').onchange=follow;
  $('#mno').onclick=()=>{clearInterval(PL.timer);closeModal()};
  load();follow()}
$('#pmlogs').innerHTML=ic('logs',15)+' All logs';$('#pmlogs').onclick=()=>pmAllLogs();
$('#topsvc').innerHTML=ic('cpu',15)+' Services';$('#topsvc').onclick=()=>S.fserver&&openSvc(S.fserver);
$('#topdb').innerHTML=ic('disk',15)+' Databases';$('#topdb').onclick=()=>S.fserver&&openDb(S.fserver);

// ---------- web terminal ----------
const T={tabs:[],cur:null,seq:0,lib:null};
function loadTermLib(){if(T.lib)return T.lib;
  const add=(tag,attrs)=>new Promise((res,rej)=>{const e=document.createElement(tag);Object.assign(e,attrs);e.onload=res;e.onerror=()=>rej(new Error('could not load terminal library (internet needed for cdn.jsdelivr.net)'));document.head.appendChild(e)});
  T.lib=Promise.all([add('link',{rel:'stylesheet',href:'https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.min.css'}),
    add('script',{src:'https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.min.js'})]).then(()=>add('script',{src:'https://cdn.jsdelivr.net/npm/xterm-addon-fit@0.8.0/lib/xterm-addon-fit.min.js'}));
  T.lib.catch(()=>{T.lib=null});return T.lib}
async function openTerm(server,opts){opts=opts||{};
  if(NOPTY){toast('The web terminal needs Linux, macOS or WSL. Everything else works on Windows.','bad',6000);return}
  try{await loadTermLib()}catch(e){toast(esc(e.message),'bad');return}
  const id=++T.seq,el=document.createElement('div');el.className='tbody';$('#tbodies').appendChild(el);
  const term=new Terminal({cursorBlink:true,fontFamily:'"JetBrains Mono",ui-monospace,monospace',fontSize:13,lineHeight:1.15,scrollback:10000,allowProposedApi:true,
    theme:{background:'#05060a',foreground:'#d7dbea',cursor:'#9d8bff',selectionBackground:'rgba(124,92,255,.35)',black:'#1b1e2b',brightBlack:'#5c6378',
      red:'#ff5c7a',green:'#22e3a1',yellow:'#ffc94d',blue:'#7aa2ff',magenta:'#c49bff',cyan:'#22d3ee',white:'#d7dbea'}});
  const fit=new FitAddon.FitAddon();term.loadAddon(fit);term.open(el);
  const tab={id,server,container:opts.container||'',k8s:opts.k8s||null,db:opts.db||'',dbn:opts.dbn||'',dbl:opts.dbl||'',el,term,fit,ws:null,state:'connecting',sg:{pending:true,y:null,x:0,suf:''}};T.tabs.push(tab);
  tab.sg.el=document.createElement('div');tab.sg.el.className='tsg';el.appendChild(tab.sg.el);
  tab.lbl=document.createElement('div');tab.lbl.className='tplabel';el.appendChild(tab.lbl);
  const focusPane=()=>{if(T.split>1&&T.cur!==id){T.cur=id;layoutTerms(false);renderTermTabs()}};
  el.addEventListener('mousedown',focusPane,true);term.textarea&&term.textarea.addEventListener('focus',focusPane);
  showTermPanel();activateTerm(id);connectTerm(tab);
  term.onData(d=>{if(!tab.db)sgKey(tab,d);if(!(tab.ws&&tab.ws.readyState===1))return;
    if(d.includes('\r')&&term.buffer.active.type==='normal'){const why=dangerIn(termLine(term)+(d.length>1?'\n'+d:''),!!tab.db);
      if(why.length){dangerConfirm(why,true).then(ok=>{if(ok&&tab.ws&&tab.ws.readyState===1)tab.ws.send('\x00'+d);term.focus()});return}}   // dangerous line: Enter waits for a typed "yes"
    tab.ws.send('\x00'+d)});   // no shell-history suggestions inside mysql
  if(!tab.db){term.onRender(()=>sgSoon(tab));term.onScroll(()=>sgSoon(tab))}
  if(!tab.container&&!tab.db&&!tab.k8s)histRemote(server);
  term.attachCustomKeyEventHandler(e=>{
    if(e.type==='keydown'&&!e.altKey&&!e.metaKey&&!e.shiftKey&&tab.sg.suf&&((!e.ctrlKey&&(e.key==='ArrowRight'||e.key==='End'))||(e.ctrlKey&&e.key==='ArrowRight'))){
      if(sgAccept(tab,e.ctrlKey)){e.preventDefault();return false}}
    if(e.type!=='keydown'||!e.ctrlKey||e.altKey||e.metaKey)return true;const k=e.key.toLowerCase();
    if(e.shiftKey&&k==='c'){e.preventDefault();termCopy(term);return false}                 // Ctrl+Shift+C: copy
    if(e.shiftKey&&k==='v'){e.preventDefault();termPaste(term);return false}                // Ctrl+Shift+V: paste
    if(!e.shiftKey&&k==='c'&&term.hasSelection()){e.preventDefault();termCopy(term);term.clearSelection();return false}  // Ctrl+C with a selection copies, otherwise it interrupts
    return true});
  el.addEventListener('mouseup',e=>{if(e.button===0&&termAuto())setTimeout(()=>{if(term.hasSelection())termCopy(term,true)},0)});
  el.addEventListener('contextmenu',e=>{e.preventDefault();if(term.hasSelection()){termCopy(term);term.clearSelection()}else termPaste(term)});
  term.onResize(({cols,rows})=>{if(tab.ws&&tab.ws.readyState===1)tab.ws.send('\x01'+JSON.stringify({c:cols,r:rows}))});
}
function connectTerm(tab){
  tab.term.write(`\x1b[2mConnecting to ${tab.server}${tab.container?' › container '+tab.container:''}${tab.db?' › '+tab.dbl+(tab.dbn?' › '+tab.dbn:''):''}…\x1b[0m\r\n`);tab.state='connecting';renderTermTabs();
  const k=tab.k8s,qs=k?(k.node?`k8s=${encodeURIComponent(k.cid)}&node=${encodeURIComponent(k.node)}&confirm=${encodeURIComponent(k.confirm||'')}`:`k8s=${encodeURIComponent(k.cid)}&ns=${encodeURIComponent(k.ns)}&pod=${encodeURIComponent(k.pod)}&c=${encodeURIComponent(k.c||'')}`)
    :`server=${encodeURIComponent(tab.server)}${tab.container?'&container='+encodeURIComponent(tab.container):''}${tab.db?'&db='+encodeURIComponent(tab.db)+'&dbn='+encodeURIComponent(tab.dbn):''}`;
  const ws=new WebSocket(`ws://${location.host}/ws/term?${qs}&t=${encodeURIComponent(TOKEN)}`);
  ws.binaryType='arraybuffer';tab.ws=ws;
  ws.onopen=()=>{tab.state='open';renderTermTabs();try{tab.fit.fit()}catch(_){}ws.send('\x01'+JSON.stringify({c:tab.term.cols,r:tab.term.rows}));if(T.cur===tab.id)tab.term.focus()};
  ws.onmessage=e=>tab.term.write(new Uint8Array(e.data));
  ws.onclose=()=>{if(tab.ws!==ws)return;tab.state='closed';renderTermTabs();tab.term.write('\r\n\x1b[33mDisconnected.\x1b[0m Press \x1b[1mReconnect\x1b[0m to start a new session.\r\n')};
}
function curTab(){return T.tabs.find(t=>t.id===T.cur)}
// ---- command suggestions from history (zsh-autosuggestions style, all in the browser) ----
// The typed command is read from the screen (from where the prompt ended to the end of the line), so tab completion,
// history recall and line editing by the remote shell are all taken into account, and text that is not echoed
// (passwords) is never seen or stored.
T.sugg=(()=>{try{return localStorage.getItem('adheera.suggest')!=='0'}catch(_){return true}})();
T.hist=(()=>{try{return JSON.parse(localStorage.getItem('adheera.hist')||'{}')||{}}catch(_){return{}}})();   // {"server" or "server›container": [old … new]}
T.rhist={};     // server -> its own shell history (newest first), memory only
function histKey(tab){return tab.server+(tab.container?'›'+tab.container:'')}
function histAdd(tab,cmd){if(!cmd||cmd.length>400||/^\s/.test(cmd))return;const k=histKey(tab),a=(T.hist[k]||[]).filter(x=>x!==cmd);a.push(cmd);T.hist[k]=a.slice(-500);
  clearTimeout(T.histSave);T.histSave=setTimeout(()=>{try{localStorage.setItem('adheera.hist',JSON.stringify(T.hist))}catch(_){}},400)}
async function histRemote(server){if(T.rhist[server])return;T.rhist[server]=[];
  try{const j=await raw('/api/hist',{server});if(j.ok&&j.hist)T.rhist[server]=j.hist}catch(_){}}
function sgFind(tab,cur){
  const hit=a=>{for(let i=a.length-1;i>=0;i--){const c=a[i];if(c.length>cur.length&&c.startsWith(cur))return c}return null};
  const mine=hit(T.hist[histKey(tab)]||[]);if(mine)return mine;
  const r=T.rhist[tab.server]||[];for(const c of r)if(c.length>cur.length&&c.startsWith(cur))return c;
  for(const k in T.hist){const c=hit(T.hist[k]);if(c)return c}return null}
function sgText(tab,y,x){   // text from (row y, column x) to the end of that line and the lines it wraps into
  const b=tab.term.buffer.active;let s='';
  for(let i=0;i<=20;i++,y++){const l=b.getLine(y);if(!l)return null;s+=l.translateToString(false,i?0:x);const n=b.getLine(y+1);if(!n||!n.isWrapped)break}
  return s.replace(/\s{4,}\S.*$/,'').trimEnd()}    // drop a right-side prompt (zsh RPROMPT)
function sgFlush(tab){const r=tab.sg.rec;if(!r)return;tab.sg.rec=null;clearTimeout(r.t);
  if(tab.term.buffer.active.type!=='normal')return;const c=sgText(tab,r.y,r.x);
  histAdd(tab,c&&c.startsWith(r.now)?c:r.now)}     // later text only if it just completes what was on screen at Enter
function sgRead(tab){   // {text, atEnd} of the command being typed, or null when unknown
  const a=tab.sg,t=tab.term,b=t.buffer.active;if(a.pending||a.y==null||b.type!=='normal')return null;
  const cy=b.baseY+b.cursorY;if(cy<a.y||cy-a.y>20)return null;
  const text=sgText(tab,a.y,a.x);if(text===null)return null;
  const off=(cy-a.y)*t.cols+b.cursorX-a.x;return{text,atEnd:off===text.length}}
function sgKey(tab,d){const a=tab.sg,b=tab.term.buffer.active;sgFlush(tab);
  if(a.pending&&b.type==='normal'){a.y=b.baseY+b.cursorY;a.x=b.cursorX;a.pending=false}
  if(d.includes('\r')||d.includes('\n')){   // remember the command a moment later, once the shell has echoed every typed character
    const now=b.type==='normal'&&!a.pending?sgText(tab,a.y,a.x):'';    // nothing on screen (e.g. a password that is not echoed) -> nothing remembered
    if(now)a.rec={y:a.y,x:a.x,now,t:setTimeout(()=>sgFlush(tab),600)};a.pending=true}
  else if(d==='\x03'||d==='\x04'||d==='\x0c')a.pending=true;
  sgHide(tab)}
function sgHide(tab){tab.sg.suf='';tab.sg.el.style.display='none'}
function sgSoon(tab){if(tab.sg.raf)return;tab.sg.raf=requestAnimationFrame(()=>{tab.sg.raf=0;sgShow(tab)})}
function sgShow(tab){const a=tab.sg,t=tab.term,b=t.buffer.active;
  if(!T.sugg||tab.state!=='open'||b.viewportY!==b.baseY)return sgHide(tab);
  const r=sgRead(tab);if(!r||!r.atEnd||!r.text.trim())return sgHide(tab);
  const full=sgFind(tab,r.text);if(!full)return sgHide(tab);
  const room=t.cols-b.cursorX;if(room<1)return sgHide(tab);
  const scr=tab.el.querySelector('.xterm-screen');if(!scr)return sgHide(tab);
  const cw=scr.clientWidth/t.cols,ch=scr.clientHeight/t.rows,sr=scr.getBoundingClientRect(),er=tab.el.getBoundingClientRect();
  a.suf=full.slice(r.text.length);const e=a.el;e.textContent=a.suf.slice(0,room).replace(/\n.*/s,'');
  Object.assign(e.style,{display:'block',left:(sr.left-er.left+b.cursorX*cw)+'px',top:(sr.top-er.top+b.cursorY*ch)+'px',height:ch+'px',lineHeight:ch+'px',
    maxWidth:(room*cw)+'px',fontFamily:t.options.fontFamily,fontSize:t.options.fontSize+'px'})}
function sgAccept(tab,word){const a=tab.sg;if(!a.suf||!tab.ws||tab.ws.readyState!==1)return false;
  const part=word?(a.suf.match(/^\s*\S+/)||[a.suf])[0]:a.suf;tab.ws.send('\x00'+part);sgHide(tab);return true}
T.auto=(()=>{try{return localStorage.getItem('adheera.autocopy')!=='0'}catch(_){return true}})();
function termAuto(){return T.auto}
async function clipWrite(txt){
  try{await navigator.clipboard.writeText(txt);return true}catch(_){}
  const a=document.createElement('textarea');a.value=txt;a.style.cssText='position:fixed;top:-1000px;opacity:0';document.body.appendChild(a);a.select();
  let ok=false;try{ok=document.execCommand('copy')}catch(_){}a.remove();return ok}
async function termCopy(term,quiet){const txt=term.getSelection();if(!txt)return;const ok=await clipWrite(txt);term.focus();
  if(!ok)return toast('Could not copy to the clipboard','bad');
  const n=txt.split('\n').length;toast(n>1?`Copied ${n} lines`:'Copied','ok',1200)}
async function clipRead(){
  try{const t=await navigator.clipboard.readText();if(t)return t}catch(_){}
  const a=document.createElement('textarea');a.style.cssText='position:fixed;top:-1000px;opacity:0';document.body.appendChild(a);a.focus();   // app window (WebKitGTK): readText comes back empty, execCommand works
  let t=null;try{if(document.execCommand('paste'))t=a.value}catch(_){}a.remove();return t}
async function termPaste(term){const txt=await clipRead();term.focus();
  if(txt===null)return toast('Could not read the clipboard','bad');if(txt)term.paste(txt)}
function activateTerm(id){const prev=T.cur;T.cur=id;
  if(T.split>1&&!T.panes.includes(id)){let k=T.slotWant!=null?T.slotWant:T.panes.indexOf(null);if(k<0)k=Math.max(0,T.panes.indexOf(prev));T.panes[k]=id}
  T.slotWant=null;layoutTerms(true);renderTermTabs();
  const t=curTab();if(t)requestAnimationFrame(()=>t.term.focus())}
// ---------- split view: 1, 2 side by side, 2 stacked or 4 terminals at once ----------
const SPLITN={'1':1,'2':2,'2v':2,'4':4};
T.layout=(()=>{try{const v=localStorage.getItem('adheera.tsplit');return SPLITN[v]?v:'1'}catch(_){return '1'}})();T.split=SPLITN[T.layout];T.panes=[];
function setSplit(l){T.layout=l;T.split=SPLITN[l];try{localStorage.setItem('adheera.tsplit',l)}catch(_){}
  const keep=[T.cur,...T.panes].filter((x,i,a)=>x!=null&&a.indexOf(x)===i&&T.tabs.some(t=>t.id===x));
  for(const t of T.tabs)if(keep.length<T.split&&!keep.includes(t.id))keep.push(t.id);
  T.panes=Array.from({length:T.split},(_,k)=>keep[k]??null);layoutTerms(true);renderTermTabs();const t=curTab();if(t)t.term.focus()}
function layoutTerms(refit){const B=$('#tbodies');B.className=T.split>1?'split l'+T.layout:'';
  $$('#tsplit [data-sp]').forEach(b=>b.classList.toggle('on',b.dataset.sp===T.layout));
  $$('#tbodies .tempty').forEach(x=>x.remove());
  if(T.split===1){T.tabs.forEach(t=>{t.el.classList.toggle('on',t.id===T.cur);t.el.classList.remove('focus');t.el.style.order=''})}
  else{T.panes=T.panes.slice(0,T.split).map(x=>T.tabs.some(t=>t.id===x)?x:null);while(T.panes.length<T.split)T.panes.push(null);
    if(T.cur!=null&&!T.panes.includes(T.cur)&&T.tabs.some(t=>t.id===T.cur)){const k=T.panes.indexOf(null);T.panes[k<0?0:k]=T.cur}
    T.tabs.forEach(t=>{const k=T.panes.indexOf(t.id);t.el.classList.toggle('on',k>=0);t.el.classList.toggle('focus',t.id===T.cur);t.el.style.order=k;
      if(t.lbl)t.lbl.textContent=t.server+(t.container?' › '+t.container:'')+(t.db?' › '+(t.dbn||t.dbl):'')});
    T.panes.forEach((x,k)=>{if(x!=null)return;const e=document.createElement('div');e.className='tempty';e.style.order=k;
      const others=T.tabs.filter(t=>!T.panes.includes(t.id)),cur=curTab(),names=[...new Set([...(S.known||[]).map(n=>n.name),...S.fleet.map(f=>f.name),...T.tabs.map(t=>t.server)])];
      e.innerHTML=`<div class="dim">Empty pane</div>${others.length?`<div class="row" style="gap:6px;flex-wrap:wrap;justify-content:center">${others.map(t=>`<button class="btn sm" data-tput="${t.id}">${esc(t.server)}${t.container?' › '+esc(t.container):''}</button>`).join('')}</div><div class="dim small">or</div>`:''}
        <div class="row" style="gap:6px"><select data-tsrv style="width:auto;max-width:220px">${names.map(n=>`<option ${cur&&cur.server===n?'selected':''}>${esc(n)}</option>`).join('')}</select><button class="btn primary sm" data-topen>${ic('term',13)} Open terminal</button></div>`;
      e.onclick=ev=>{const pt=ev.target.closest('[data-tput]');if(pt){T.panes[k]=+pt.dataset.tput;activateTerm(+pt.dataset.tput);return}
        if(ev.target.closest('[data-topen]')){T.slotWant=k;openTerm(e.querySelector('[data-tsrv]').value)}};
      B.appendChild(e)})}
  if(refit)requestAnimationFrame(()=>T.tabs.forEach(t=>{if(t.el.isConnected&&t.el.classList.contains('on')&&t.el.offsetWidth)try{t.fit.fit()}catch(_){}}))}
function renderTermTabs(){
  $('#ttabs').innerHTML=T.tabs.map(t=>`<a class="ttab ${t.id===T.cur?'on':''}" data-tid="${t.id}"><i class="tdot ${t.state}"></i>${esc(t.server)}${t.container?` <span class="dim">›</span> ${esc(t.container)}`:''}${t.db?` <span class="dim">›</span> ${ic('disk',12)} ${esc(t.dbn||t.dbl)}`:''}<span class="tx" data-tclose="${t.id}" title="Close session">${ic('x',12)}</span></a>`).join('');
  const n=T.tabs.length;$('#termbtn').classList.toggle('hidden',!n);$('#termbtn span').textContent=n>1?`Terminal · ${n}`:'Terminal';
  const t=curTab();$('#trecon').classList.toggle('hidden',!t||t.state!=='closed');$('#tsudo').classList.toggle('hidden',!!(t&&(t.db||t.k8s)));$('#tfiles').classList.toggle('hidden',!!(t&&t.k8s))}
function showTermPanel(){$('#termp').classList.remove('hidden');layoutTerms(true);const t=curTab();if(t)requestAnimationFrame(()=>t.term.focus())}
function hideTermPanel(){$('#termp').classList.add('hidden')}
function closeTerm(id){const t=T.tabs.find(x=>x.id===id);if(!t)return;const ws=t.ws;t.ws=null;try{ws&&ws.close()}catch(_){}t.term.dispose();t.el.remove();
  T.tabs=T.tabs.filter(x=>x!==t);T.panes=T.panes.map(x=>x===id?null:x);
  if(T.cur===id)T.cur=(T.split>1?T.panes.find(x=>x!=null):undefined)??(T.tabs.length?T.tabs[T.tabs.length-1].id:null);
  if(!T.tabs.length)hideTermPanel();else activateTerm(T.cur);renderTermTabs()}
$('#ttabs').onclick=async e=>{const c=e.target.closest('[data-tclose]');if(c){e.stopPropagation();const t=T.tabs.find(x=>x.id==c.dataset.tclose);
    if(t&&t.state==='open'&&!await confirmBox(`Close the terminal session on <b>${esc(t.server)}</b>? Anything running in it is stopped.`,'Close session',true))return;return closeTerm(+c.dataset.tclose)}
  const a=e.target.closest('[data-tid]');if(a)activateTerm(+a.dataset.tid)};
$('#tmin').onclick=hideTermPanel;$('#tfiles').onclick=()=>{const t=curTab();if(t){hideTermPanel();openFiles(t.server)}};$('#termbtn').onclick=showTermPanel;
$('#tnew').onclick=()=>{const t=curTab();if(t)openTerm(t.server,{container:t.container,db:t.db,dbn:t.dbn,dbl:t.dbl,k8s:t.k8s})};
$('#trecon').onclick=()=>{const t=curTab();if(t){t.term.reset();connectTerm(t)}};
$('#tsudo').onclick=()=>{const t=curTab();if(t&&t.ws&&t.ws.readyState===1){t.ws.send('\x00sudo -i\r');t.term.focus()}};
$('#tsugg').checked=T.sugg;$('#tsugg').onchange=e=>{T.sugg=e.target.checked;try{localStorage.setItem('adheera.suggest',T.sugg?'1':'0')}catch(_){}
  T.tabs.forEach(t=>T.sugg?sgSoon(t):sgHide(t));const t=curTab();if(t)t.term.focus()};
$('#tauto').checked=termAuto();$('#tauto').onchange=e=>{T.auto=e.target.checked;try{localStorage.setItem('adheera.autocopy',e.target.checked?'1':'0')}catch(_){}
  toast(e.target.checked?'Selected text is copied automatically':'Copy on select is off — use Ctrl+Shift+C','info',2200);const t=curTab();if(t)t.term.focus()};
$('#tfull').onclick=()=>{$('#termp').classList.toggle('full');setTimeout(()=>layoutTerms(true),60)};
window.addEventListener('resize',()=>{if(!$('#termp').classList.contains('hidden'))layoutTerms(true)});
$$('#tsplit [data-sp]').forEach(b=>b.onclick=()=>setSplit(b.dataset.sp));
window.addEventListener('beforeunload',e=>{if(T.tabs.some(t=>t.state==='open')){e.preventDefault();e.returnValue=''}});
$('#tbtnic').innerHTML=ic('term',15);$('#toprun').innerHTML=ic('play',13)+' Run';$('#toprun').onclick=()=>openRun();
$('#topfiles').innerHTML=ic('folder',15)+' Files';$('#topfiles').onclick=()=>S.fserver&&openFiles(S.fserver);
$('#topdisk').innerHTML=ic('disk',15)+' Disk';$('#topdisk').onclick=()=>S.fserver&&openDisk(S.fserver);
$('#toprun2').innerHTML=ic('play',13)+' Run';$('#toprun2').onclick=()=>S.fserver&&openRun([S.fserver]);$('#topterm').innerHTML=ic('term',16)+' Terminal';$('#topterm').onclick=()=>S.fserver&&openTerm(S.fserver);
// ---------- disk cleanup ----------
const hb=b=>fmtB(b);
async function openDisk(server){
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Disk cleanup · ${esc(server)}</h3><div id="dkbody"><div class="mut" style="padding:30px 0;text-align:center"><span class="spin"></span> Analysing disk usage… <span class="dim">(up to ~30s)</span></div></div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  let d;try{d=await api('/api/disk',{server})}catch(e){if($('#dkbody'))$('#dkbody').innerHTML=`<div class="note warn">${esc(e.message)}</div>`;return}
  if(!$('#dkbody'))return;renderDisk(server,d);
}
function renderDisk(server,d){
  const btn=(a,label,danger,arg)=>`<button class="btn sm ${danger?'danger':''}" data-clean="${a}" data-arg="${esc(arg||'')}">${label}</button>`;
  const dbar=f=>{const p=f.used/f.size*100;return `<div class="dkdf"><b class="mono">${esc(f.mount)}</b><div class="t"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div><span><b>${clamp(p)}%</b> · ${hb(f.used)} of ${hb(f.size)} · <b style="color:var(--ok)">${hb(f.free)} free</b></span></div>`};
  const dk=Object.fromEntries(d.docker.map(x=>[x.type,x]));
  const sec=(title,icon,body)=>`<section class="dksec"><h4>${ic(icon,15)} ${title}</h4>${body}</section>`;
  const row=(label,size,actions,sub)=>`<div class="dkrow"><div class="grow" style="min-width:0"><div>${label}</div>${sub?`<div class="dim small mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${sub}</div>`:''}</div><b class="mono">${size}</b>${actions||''}</div>`;
  let h=`${d.elevated?'':'<div class="note warn" style="margin-bottom:10px">Running without sudo — some folders could not be read, numbers may be incomplete.</div>'}
  <div class="dkdfs">${d.df.map(dbar).join('')}</div><div class="dkgrid">`;
  if(d.has_docker){const im=dk.Images||{},bc=dk['Build Cache']||{},ct=dk.Containers||{},vo=dk['Local Volumes']||{};
    h+=sec('Docker','box',
      row(`Images <span class="dim">· ${esc(im.total||0)} total, ${esc(im.active||0)} in use</span>`,`${hb(im.size)} <span class="dim">· ${hb(im.reclaim)} free-able</span>`,btn('docker_dangling','Dangling')+btn('docker_images','All unused',1))
      +row('Build cache',hb(bc.size),bc.size?btn('docker_builder','Clear'):'')
      +row(`Stopped containers <span class="dim">· ${esc((+ct.total||0)-(+ct.active||0))} stopped</span>`,hb(ct.reclaim),(+ct.total||0)>(+ct.active||0)?btn('docker_containers','Remove stopped',1):'')
      +row(`Volumes <span class="dim">· not touched (may hold data)</span>`,hb(vo.size),''));
    const big=d.clogs.filter(c=>c.size>100e6);
    h+=sec('Container logs','logs',(d.clogs.length?d.clogs.slice(0,8).map(c=>row(esc(c.name),hb(c.size),c.size>1e6?btn('clog','Empty',0,c.path):'')).join(''):'<div class="dim small">No container log files found.</div>')
      +(big.length?`<div class="row end" style="margin-top:8px">${btn('clogs_big',`Empty all &gt; 100 MB (${big.length})`)}</div>`:''));}
  h+=sec('System logs','file',row('systemd journal',hb(d.journal),d.journal>250e6?btn('journal','Shrink to 200 MB'):'')
    +row(`/var/log <span class="dim">· total</span>`,hb(d.varlog),'')
    +row(`Old rotated logs <span class="dim">· ${d.rotated.count} files (*.gz, *.1)</span>`,hb(d.rotated.size),d.rotated.count?btn('rotated','Delete'):'')
    +d.biglogs.slice(0,5).map(b=>row(`<span class="dim">big file</span>`,hb(b.size),'',esc(b.path))).join(''));
  if(d.pm2.length)h+=sec('PM2 logs','bolt',d.pm2.map(p=>row(esc(p.path.replace('/.pm2/logs','')),hb(p.size),p.size>1e6?btn('pm2logs','Empty',0,p.path):'',esc(p.path))).join(''));
  h+=sec('Biggest folders','folder',d.topdirs.filter(t=>!['/var','/var/lib','/home','/opt','/srv','/root','/tmp','/usr/local'].includes(t.path)).slice(0,10).map(t=>row(`<span class="mono">${esc(t.path)}</span>`,hb(t.size),'')).join('')||'<div class="dim small">—</div>');
  h+='</div>';
  $('#dkbody').innerHTML=h;
  $$('#dkbody [data-clean]').forEach(b=>b.onclick=async()=>{const a=b.dataset.clean,arg=b.dataset.arg;
    const what={docker_dangling:'remove dangling (untagged) Docker images',docker_images:'remove <b>ALL Docker images not used by a container</b> (they will be pulled again when needed)',
      docker_builder:'clear the Docker build cache',docker_containers:'<b>delete all STOPPED containers</b> (their compose/run config is gone; compose projects can recreate them with up -d)',
      clogs_big:'empty every container log file bigger than 100 MB',clog:`empty the log file of this container`,journal:'shrink the systemd journal to 200 MB',
      rotated:'delete old rotated log files in /var/log (*.gz, *.1, *.old)',pm2logs:`empty all PM2 log files in <code>${esc(arg)}</code>`}[a];
    closeModal();const ok=await confirmBox(`On <b>${esc(server)}</b>: ${what}?<br><br><span class="dim">This cannot be undone.</span>`,'Clean up',/images|containers/.test(a));
    if(!ok)return openDiskCached(server,d);
    openDiskCached(server,d,true);
    try{const j=await api('/api/cleanup',{server,action:a,arg});toast(j.rc?`Cleanup finished with errors`:`Freed <b>${j.freed!=null?hb(Math.max(0,j.freed)):'space'}</b> on ${esc(server)}`,j.rc?'bad':'ok',6000)}
    catch(e){toast(esc(e.message),'bad')}
    openDisk(server)});
}
function openDiskCached(server,d,busyNote){modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Disk cleanup · ${esc(server)}</h3><div id="dkbody"></div>
  <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');$('#mno').onclick=closeModal;
  if(busyNote){$('#dkbody').innerHTML='<div class="mut" style="padding:30px 0;text-align:center"><span class="spin"></span> Cleaning up…</div>'}else renderDisk(server,d)}

// ---------- run command on servers + saved commands ----------
const R={sel:new Set(),cmds:[],last:null};
async function openRun(pre){
  if(pre)R.sel=new Set(pre);
  let idx;try{idx=await ensureIndex(false)}catch(_){}
  try{R.cmds=(await api('/api/cmds',{})).cmds}catch(_){R.cmds=[]}
  const lay=await getLayouts();
  const grp=(pg)=>{const L=lay[pg];if(!L)return'';const blocks=[];if(L.ungrouped.length)blocks.push(['',[...L.ungrouped].sort(byName)]);L.groups.forEach(g=>g.servers.length&&blocks.push([gPath(L,g.name).join(' › ')||g.name,[...g.servers].sort(byName)]));
    return blocks.map(([g,arr])=>`<div class="rg"><label class="rgh"><input type="checkbox" data-rgall="${esc(arr.join(','))}"> ${ic(pg==='pm2'?'bolt':'box',13)} ${esc(PGT[pg])}${g?` · ${esc(g)}`:''}</label>
      ${arr.map(n=>`<label class="rs"><input type="checkbox" value="${esc(n)}" ${R.sel.has(n)?'checked':''}>${esc(n)}</label>`).join('')}</div>`).join('')};
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('term',18)}</span> Run command on servers</h3>
   <div class="rwrap"><div class="rleft"><div class="small mut" style="margin-bottom:6px">Servers</div><div id="rsrv">${grp('docker')}${grp('pm2')}</div></div>
   <div class="rright">
     <div class="small mut">Saved commands</div><div id="rcmds" class="rcmds"></div>
     <textarea id="rcmd" spellcheck="false" placeholder="e.g.  df -h /   ·   docker ps   ·   pm2 list   ·   systemctl status nginx"></textarea>
     <div class="row" style="flex-wrap:wrap;gap:10px">
       <label class="toggle"><input type="checkbox" id="rsudo"><span></span>Run with sudo</label>
       <select id="rtmo"><option value="30">30s timeout</option><option value="120" selected>2 min timeout</option><option value="600">10 min timeout</option></select>
       <span class="grow"></span><button class="btn" id="rsave">${ic('download',14)} Save command</button><button class="btn primary" id="rgo">${ic('play',13)} Run</button></div>
     <div id="rres"></div></div></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  const upd=()=>{R.sel=new Set($$('#rsrv .rs input:checked').map(i=>i.value));$('#rgo').innerHTML=`${ic('play',13)} Run on ${R.sel.size} server${R.sel.size==1?'':'s'}`;
    $$('#rsrv [data-rgall]').forEach(g=>{const a=g.dataset.rgall.split(',');g.checked=a.every(n=>R.sel.has(n));g.indeterminate=!g.checked&&a.some(n=>R.sel.has(n))})};
  $('#rsrv').onchange=e=>{const g=e.target.closest('[data-rgall]');if(g){const a=g.dataset.rgall.split(',');$$('#rsrv .rs input').forEach(i=>{if(a.includes(i.value))i.checked=g.checked})}upd()};
  renderCmds();upd();
  $('#rsave').onclick=saveCmd;$('#rgo').onclick=()=>runCmd();
  $('#rcmd').onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();runCmd()}};
  $('#rcmd').focus();
  if(R.last)showResults(R.last);
}
async function getLayouts(){const out={};for(const pg of ['docker','pm2']){try{out[pg]=(await api('/api/layout_get',{page:pg})).layout}catch(_){}}return out}
function renderCmds(){$('#rcmds').innerHTML=R.cmds.map(c=>`<span class="rc" data-cid="${esc(c.id)}" title="${esc(c.cmd)}">${c.sudo?ic('lock',11):''}${esc(c.name)}<i data-cdel="${esc(c.id)}" title="Delete">${ic('x',11)}</i></span>`).join('')||'<span class="dim small">None yet — type a command and press Save.</span>';
  $('#rcmds').onclick=async e=>{const del=e.target.closest('[data-cdel]');
    if(del){e.stopPropagation();try{R.cmds=(await api('/api/cmds',{op:'delete',id:del.dataset.cdel})).cmds;renderCmds();toast('Command deleted','ok',1500)}catch(er){toast(esc(er.message),'bad')}return}
    const c=R.cmds.find(x=>x.id===e.target.closest('[data-cid]')?.dataset.cid);if(c){$('#rcmd').value=c.cmd;$('#rsudo').checked=c.sudo;$('#rcmd').focus()}}}
async function saveCmd(){const cmd=$('#rcmd').value.trim();if(!cmd){toast('Type a command first','info');return}
  const box=$('#rres');const prev=box.innerHTML;
  box.innerHTML=`<div class="form" style="margin-top:6px"><label>Name for this command</label><div class="row"><input id="rname" placeholder="e.g. Restart nginx" style="flex:1"><button class="btn primary" id="rnok">Save</button><button class="btn ghost" id="rncancel">Cancel</button></div></div>`;
  $('#rname').focus();const back=()=>{box.innerHTML=prev};$('#rncancel').onclick=back;
  const go=async()=>{const name=$('#rname').value.trim();if(!name)return;try{R.cmds=(await api('/api/cmds',{op:'save',name,cmd,sudo:$('#rsudo').checked})).cmds;renderCmds();back();toast(`Saved <b>${esc(name)}</b>`,'ok')}catch(e){toast(esc(e.message),'bad')}};
  $('#rnok').onclick=go;$('#rname').onkeydown=e=>{if(e.key==='Enter')go()}}
async function runCmd(only){const cmd=$('#rcmd').value.trim(),sudo=$('#rsudo').checked,servers=only||[...R.sel];
  if(!cmd){toast('Type a command','info');return}if(!servers.length){toast('Tick at least one server','info');return}
  if(!only&&servers.length>1){const box=$('#rres');box.innerHTML=`<div class="note" style="margin-top:6px">Run <code>${esc(cmd)}</code>${sudo?' <b>with sudo</b>':''} on <b>${servers.length}</b> servers?
     <div class="row end" style="margin-top:8px"><button class="btn ghost" id="rcx">Cancel</button><button class="btn primary" id="rcy">Yes, run</button></div></div>`;
    const ok=await new Promise(r=>{$('#rcy').onclick=()=>r(true);$('#rcx').onclick=()=>r(false)});if(!ok){box.innerHTML='';return}}
  const res=only&&R.last?R.last:{cmd,results:[]};res.cmd=cmd;
  servers.forEach(s=>{res.results=res.results.filter(r=>r.server!==s);res.results.push({server:s,pending:true})});R.last=res;showResults(res);
  try{const j=await api('/api/multirun',{servers,cmd,sudo,timeout:$('#rtmo').value});
    j.results.forEach(r=>{const i=res.results.findIndex(x=>x.server===r.server);res.results[i]=r});}
  catch(e){res.results.forEach(r=>{if(r.pending){r.pending=false;r.output=e.message;r.rc=null}})}
  if($('#rres'))showResults(res)}
function showResults(res){const box=$('#rres');if(!box)return;
  const ok=res.results.filter(r=>r.rc===0).length,bad=res.results.filter(r=>!r.pending&&r.rc!==0).length;
  box.innerHTML=`<div class="rsum"><code>${esc(res.cmd)}</code><span class="grow"></span>${ok?`<span style="color:var(--ok)">✓ ${ok}</span>`:''}${bad?`<span style="color:var(--bad)">✗ ${bad}</span>`:''}</div>`+
   res.results.map(r=>`<details class="rr" ${res.results.length<=3||r.rc!==0?'open':''}><summary><b>${esc(r.server)}</b>${r.pending?'<span class="spin"></span>':r.rc===0?'<span class="hb ok">exit 0</span>':r.need_sudo?'<span class="hb bad">locked</span>':`<span class="hb bad">${r.rc==null?'error':'exit '+r.rc}</span>`}
     ${r.ms!=null?`<span class="dim small">${(r.ms/1000).toFixed(1)}s</span>`:''}<span class="grow"></span>${r.need_sudo?`<button class="btn sm" data-unl="${esc(r.server)}">${ic('lock',12)} Unlock &amp; retry</button>`:''}</summary>
     ${r.pending?'':`<pre class="term">${colorize(r.output||'(no output)')}</pre>`}</details>`).join('');
  $$('#rres [data-unl]').forEach(b=>b.onclick=async e=>{e.preventDefault();const s=b.dataset.unl;const keep=$('#mbox').innerHTML;
    const st={cmd:$('#rcmd').value,sudo:$('#rsudo').checked,sel:[...R.sel]};
    if(await askSudo(s)){await openRun(st.sel);$('#rcmd').value=st.cmd;$('#rsudo').checked=st.sudo;runCmd([s])}else openRun(st.sel).then(()=>{$('#rcmd').value=st.cmd;$('#rsudo').checked=st.sudo})});
}

// ---------- global search index ----------
async function ensureIndex(force){
  if(!force&&S.idx&&Date.now()-S.idx.t<90000)return S.idx;
  if(S.idxP)return S.idxP;
  S.idxP=api('/api/index',{force}).then(j=>{S.idx={...j,t:Date.now()};S.idxP=null;return S.idx}).catch(e=>{S.idxP=null;throw e});
  return S.idxP}
// ---------- file browser ----------
const FB={server:'',path:'',data:null,q:''};
function pathKey(){return FB.c?'adheera.cpath.'+FB.server+'/'+FB.c:'adheera.path.'+FB.server}
function lastPath(){try{return localStorage.getItem(pathKey())||(FB.c?'/':'~')}catch(_){return FB.c?'/':'~'}}
function dlUrl(server,path,inline,c,k){return `/dl?server=${encodeURIComponent(server)}&path=${encodeURIComponent(path)}&t=${encodeURIComponent(TOKEN)}${inline?'&inline=1':''}${c?`&c=${encodeURIComponent(c)}&k=${k||'file'}`:''}`}
function openFiles(server,path,o={}){FB.server=server;FB.q='';FB.c=o.container||null;FB.data=null;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic(FB.c?'box':'folder',18)}</span> ${FB.c?`Files in container <code>${esc(FB.c)}</code> · ${esc(server)}`:'Files · '+esc(server)}</h3>
   <div class="row" style="gap:8px;margin-top:6px"><button class="btn sm" id="fbup" title="Parent folder">${ic('up',13)}</button><button class="btn sm" id="fbhome" title="Home folder">~</button>
     <input id="fbpath" class="mono" style="flex:1;font-size:12.5px" spellcheck="false" placeholder="/var/www/html  or a file path"><button class="btn primary sm" id="fbgo">Go</button></div>
   <div class="row" style="gap:8px;margin-top:8px"><div class="search" style="flex:1;min-width:0"><span>${ic('search',14)}</span><input id="fbq" placeholder="Filter in this folder…"></div><span id="fbinfo" class="dim small"></span>
     ${FB.c?'':`<button class="btn sm" id="fbupl" title="Upload files from this computer into this folder (or drop files / folders anywhere on this window)">${ic('upload',13)} Upload</button><button class="btn sm" id="fbupd" title="Upload a whole folder with its sub-folders">${ic('folder',13)} Folder</button><input type="file" id="fbfile" multiple class="hidden"><input type="file" id="fbdir" webkitdirectory multiple class="hidden">`}</div>
   <div id="fbprog" class="hidden" style="margin-top:10px"></div>
   <div id="fblist" class="fblist"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  $('#fbgo').onclick=()=>fbLoad($('#fbpath').value);$('#fbpath').onkeydown=e=>{if(e.key==='Enter')fbLoad($('#fbpath').value)};
  if(FB.c){$('#fbhome').textContent='/';$('#fbhome').title='Container root'}
  $('#fbhome').onclick=()=>fbLoad(FB.c?'/':'~');$('#fbup').onclick=()=>{const p=(FB.data&&FB.data.path)||FB.path;fbLoad(p.replace(/\/[^\/]+\/?$/,'')||'/')};
  $('#fbq').oninput=e=>{FB.q=e.target.value.toLowerCase();fbRender()};
  if(!FB.c){$('#fbupl').onclick=()=>$('#fbfile').click();$('#fbfile').onchange=e=>{const f=[...e.target.files];e.target.value='';fbUpload(f)};
    $('#fbupd').onclick=()=>$('#fbdir').click();$('#fbdir').onchange=e=>{const f=[...e.target.files];e.target.value='';fbUpload(f)};
    fbDropWire()}
  $('#fblist').onclick=e=>{const a=e.target.closest('[data-fa]');const r=e.target.closest('[data-fn]');if(!r)return;
    const it=FB.data.items[+r.dataset.fn],full=FB.data.kind==='file'?FB.data.path:FB.data.path.replace(/\/$/,'')+'/'+it.name;
    if(a){e.stopPropagation();return fbAct(a.dataset.fa,full,it)}
    if(it.type==='dir'||it.type==='link')fbLoad(full);else fbAct('dl',full,it)};
  fbLoad(path||lastPath());
}
async function fbLoad(p){FB.path=p;$('#fbpath').value=p;$('#fblist').innerHTML='<div class="mut" style="padding:24px;text-align:center"><span class="spin"></span></div>';
  try{FB.data=FB.c?await api('/api/cls',{server:FB.server,name:FB.c,path:p}):await api('/api/ls',{server:FB.server,path:p})}catch(e){$('#fblist').innerHTML=`<div class="note warn" style="margin:10px">${esc(e.message)}</div>`;return}
  if(FB.data.stopped){$('#fbpath').value=FB.data.path;$('#fbinfo').textContent='';
    $('#fblist').innerHTML=`<div class="note warn" style="margin:10px">This container is <b>stopped</b>, so its folders can't be listed. You can still download: type the full path above, then
      <div class="row" style="gap:8px;margin-top:10px"><button class="btn sm primary" id="fbsf">${ic('download',13)} Download file</button><button class="btn sm" id="fbsd">${ic('download',13)} Download folder (.tar)</button></div>
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn sm" id="fbxf">${ic('send',13)} Copy file to a server</button><button class="btn sm" id="fbxd">${ic('send',13)} Copy folder to a server</button></div></div>`;
    const go=k=>{const pth=$('#fbpath').value.trim();if(!pth||pth==='/'&&k==='file'){toast('Type the file path first','info');return}fbAct(k==='dir'?'tar':'dl',pth,{name:pth.split('/').pop()||'root',size:null})};
    $('#fbsf').onclick=()=>go('file');$('#fbsd').onclick=()=>go('dir');
    const gx=k=>{const pth=$('#fbpath').value.trim().replace(/\/+$/,'');if(!pth){toast('Type the path first','info');return}xferOpen(FB.server,pth,{name:pth.split('/').pop(),type:k,size:null},FB.c)};
    $('#fbxf').onclick=()=>gx('file');$('#fbxd').onclick=()=>gx('dir');return}
  if(FB.data.kind==='file'){FB.data.items=FB.data.items.slice(0,1)}
  else try{localStorage.setItem(pathKey(),FB.data.path)}catch(_){}
  $('#fbpath').value=FB.data.path;fbRender()}
function fbRender(){const d=FB.data;if(!d)return;
  const when=t=>{const s=(Date.now()/1000-t);return s<3600?Math.max(1,Math.round(s/60))+'m ago':s<86400?Math.round(s/3600)+'h ago':s<86400*60?Math.round(s/86400)+'d ago':new Date(t*1000).toLocaleDateString()};
  const rows=d.items.map((it,i)=>[it,i]).filter(([it])=>!FB.q||it.name.toLowerCase().includes(FB.q));
  $('#fbinfo').innerHTML=(d.sudo?`${ic('lock',12)} read with sudo · `:'')+(FB.c?'inside container · ':'')+(d.kind==='dir'?`${d.items.length} items`:'file');
  $('#fblist').innerHTML=rows.map(([it,i])=>`<div class="fbrow ${it.type}" data-fn="${i}">
     <span class="fbic">${ic(it.type==='dir'?'folder':it.type==='link'?'chev':'file',15)}</span>
     <span class="fbname" title="${esc(it.name)}">${esc(it.name)}</span>
     <span class="dim small mono">${it.type==='dir'?'':fmtB(it.size)}</span><span class="dim small">${when(it.mtime)}</span><span class="dim small mono fbown" title="${esc((it.mode?modeStr(it.mode,it.type)+'  ':'')+it.owner+(it.group?':'+it.group:''))}">${it.mode?`<b class="fbmode">${esc(it.mode)}</b> `:''}${esc(it.owner)}</span>
     <span class="fbacts">${!FB.c&&it.type!=='link'?`<button class="btn sm ghost" data-fa="perm" title="Permissions and owner (chmod / chown)">${ic('lock',13)}</button>`:''}${it.type==='file'?`${!FB.c&&it.size<=5*1048576?`<button class="btn sm" data-fa="edit" title="Edit this file">${ic('edit',13)} Edit</button>`:''}${it.size<=50e6?`<button class="btn sm" data-fa="copy" title="Copy file content to clipboard">${ic('copy',13)} Copy</button>`:''}<button class="btn sm" data-fa="view" title="Open in a new browser tab">${ic('file',13)}</button><button class="btn sm primary" data-fa="dl">${ic('download',13)} Download</button><button class="btn sm" data-fa="xfer" title="Copy this file to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)}</button>`:it.type==='dir'?`${FB.c?`<button class="btn sm" data-fa="tar" title="Download this whole folder as a .tar file">${ic('download',13)} .tar</button>`:''}<button class="btn sm" data-fa="xfer" title="Copy this folder to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)} Copy to server</button>`:''}</span></div>`).join('')
   ||'<div class="dim" style="padding:20px;text-align:center">Empty folder</div>'}

// ---------- drop files / folders anywhere on the Files window ----------
function fbDropWire(){const box=$('#mbox');let cnt=0,rowEl=null;
  const isF=e=>e.dataTransfer&&[...e.dataTransfer.types].includes('Files');
  const row=e=>{const r=e.target.closest&&e.target.closest('.fbrow.dir');return r&&r.dataset.fn!=null?r:null};
  const setRow=r=>{if(rowEl&&rowEl!==r)rowEl.classList.remove('fbdropin');rowEl=r;if(r)r.classList.add('fbdropin')};
  const end=()=>{cnt=0;box.classList.remove('fbdrop');setRow(null)};
  box.ondragenter=e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();cnt++;box.classList.add('fbdrop')};
  box.ondragover=e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();e.dataTransfer.dropEffect='copy';setRow(row(e));
    const t=$('#fbdroptxt');if(t){const r=rowEl&&FB.data.items[+rowEl.dataset.fn];t.textContent='Drop to upload into '+(r?FB.data.path.replace(/\/$/,'')+'/'+r.name:FB.data.path)}};
  box.ondragleave=e=>{if(!isF(e))return;if(--cnt<=0)end()};
  box.ondrop=async e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();const r=rowEl&&FB.data.items[+rowEl.dataset.fn],base=FB.data&&FB.data.path;end();
    const items=await dropEntries(e.dataTransfer);if(!items.length)return;
    fbUpload(items,r?base.replace(/\/$/,'')+'/'+r.name:null)};
  box.onclick=null;
  if(!$('#fbdroptxt')){const t=document.createElement('div');t.id='fbdroptxt';t.className='fbdroptxt';box.appendChild(t)}}
async function dropEntries(dt){   // files and whole folders (with sub-folders) from a drop: [{file, rel}]
  const out=[],ents=[...(dt.items||[])].map(i=>i.webkitGetAsEntry&&i.webkitGetAsEntry()).filter(Boolean);
  if(!ents.length)return [...(dt.files||[])].map(f=>({file:f,rel:f.name}));
  const fileOf=en=>new Promise((res,rej)=>en.file(res,rej));
  const readAll=dir=>new Promise(res=>{const r=dir.createReader(),acc=[];const next=()=>r.readEntries(b=>{if(!b.length)return res(acc);acc.push(...b);next()},()=>res(acc));next()});
  const walk=async(en,pre)=>{if(out.length>20000)return;
    if(en.isFile){try{out.push({file:await fileOf(en),rel:pre+en.name})}catch(_){}}
    else if(en.isDirectory){const kids=await readAll(en);if(!kids.length)out.push({dir:true,rel:pre+en.name});for(const k of kids)await walk(k,pre+en.name+'/')}};
  for(const en of ents)await walk(en,'');
  return out}
// ---------- upload files into the open folder ----------
function upOne(ticket,f,overwrite,onp,name){return new Promise((res,rej)=>{const x=new XMLHttpRequest();
  x.open('POST',`/upload?ticket=${encodeURIComponent(ticket)}&name=${encodeURIComponent(name||f.name)}&overwrite=${overwrite?1:0}`);
  x.setRequestHeader('X-Adheera',TOKEN);x.setRequestHeader('Content-Type','application/octet-stream');
  x.upload.onprogress=e=>{if(e.lengthComputable)onp(e.loaded/e.total)};
  x.onload=()=>{try{const j=JSON.parse(x.responseText);j.ok?res(j):rej(new Error(j.need_sudo?'sudo password needed':j.error))}catch(_){rej(new Error('HTTP '+x.status))}};
  x.onerror=()=>rej(new Error('connection to Adheera lost'));x.send(f)})}
async function fbUpload(items,dirArg){
  items=(items||[]).map(x=>x instanceof File?{file:x,rel:x.webkitRelativePath||x.name}:x).filter(x=>x&&x.rel);
  if(!items.length)return;const dir=dirArg||(FB.data&&FB.data.kind==='dir'&&FB.data.path);if(!dir){toast('Open a folder first','info');return}
  if(FB.up){toast('An upload is already running','info');return}
  const server=FB.server,prot=(S.fleet.find(x=>x.name===server)||{}).protected,cs=()=>prot?{confirm_server:server}:{};
  const groups=new Map(),dirs=new Set();
  for(const it of items){const i=it.rel.lastIndexOf('/'),sub=i<0?'':it.rel.slice(0,i);
    const parts=it.rel.split('/');for(let k=1;k<(it.dir?parts.length+1:parts.length);k++)dirs.add(parts.slice(0,k).join('/'));
    if(!it.dir){if(!groups.has(sub))groups.set(sub,[]);groups.get(sub).push({file:it.file,name:it.rel.slice(i+1)})}}
  const topFiles=(groups.get('')||[]).map(f=>f.name),tops=[...new Set([...dirs].map(d=>d.split('/')[0]))];
  let chk;try{chk=await api('/api/upcheck',{server,dir,names:[...topFiles,...tops].slice(0,500)})}catch(e){if(!e.message.startsWith('Cancelled'))toast(esc(e.message),'bad');return}
  const base=chk.path,blockedDirs=chk.exists.filter(n=>tops.includes(n)),blockedFiles=chk.dirs.filter(n=>topFiles.includes(n));
  if(blockedDirs.length||blockedFiles.length)toast(`Skipped ${[...blockedDirs,...blockedFiles].map(esc).join(', ')} — a ${blockedDirs.length?'file':'folder'} with that name is already there`,'bad',7000);
  const skipTop=n=>blockedDirs.includes(n.split('/')[0]);
  const exFiles=chk.exists.filter(n=>topFiles.includes(n)),merge=chk.dirs.filter(n=>tops.includes(n)&&!blockedDirs.includes(n));
  let policy='over';
  if(exFiles.length||merge.length){
    const a=await choose2(`${ic('alert',20)} Some of this is already there`,
      `<p>In <code>${esc(base)}</code>:</p><pre class="term" style="max-height:30vh;overflow:auto">${[...merge.map(n=>n+'/   (folder: files inside are merged)'),...exFiles].map(esc).join('\n')}</pre><p class="small mut">Replacing keeps each file's owner and permissions.</p>`,
      [['skip','Keep existing files'],['over','Replace','danger']]);
    if(!a)return;policy=a}
  const mk=[...dirs].filter(d=>!skipTop(d));
  try{if(mk.length)await api('/api/upcheck',{server,dir:base,mkdirs:mk,...cs()})}catch(e){toast(esc(e.message),'bad');return}
  const todo=[];for(const [sub,fs] of groups){if(sub&&skipTop(sub))continue;for(const f of fs){if(!sub&&blockedFiles.includes(f.name))continue;todo.push({...f,sub})}}
  if(!todo.length){toast(mk.length?`Created ${mk.length} folder${mk.length==1?'':'s'}`:'Nothing to upload','info');fbLoad(FB.data.path);return}
  FB.up=true;const P=$('#fbprog');P.classList.remove('hidden');
  const total=todo.reduce((a,t)=>a+t.file.size,0);let doneB=0,ok=0,skip=0;const bad=[];
  P.innerHTML=`<div class="note"><div class="row" style="margin-bottom:6px;gap:8px"><b>${ic('upload',14)} Uploading to <code>${esc(base)}</code></b><span class="grow"></span><span class="dim small mono" id="upcnt"></span></div>
    <div class="mbar"><i id="upbar" style="width:0%"></i></div><div class="dim small mono" id="upcur" style="margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div><div id="upbad"></div></div>`;
  const ui=(cur)=>{const b=$('#upbar');if(b)b.style.width=(total?doneB/total*100:100).toFixed(1)+'%';const c=$('#upcnt');if(c)c.textContent=`${ok+skip+bad.length} / ${todo.length} files · ${fmtB(doneB)} / ${fmtB(total)}`;const u=$('#upcur');if(u&&cur!=null)u.textContent=cur};
  const tickets={};
  for(const [sub,fs] of [...new Set(todo.map(t=>t.sub))].map(sb=>[sb,todo.filter(t=>t.sub===sb)])){
    const d=sub?base.replace(/\/$/,'')+'/'+sub:base;let tk,ex=[],exd=[];
    try{for(let k=0;k<fs.length;k+=500){const c=await api('/api/upcheck',{server,dir:d,names:fs.slice(k,k+500).map(f=>f.name),...cs()});tk=c.ticket;ex.push(...c.exists);exd.push(...c.dirs)}}
    catch(e){for(const f of fs){bad.push((sub?sub+'/':'')+f.name+': '+e.message);doneB+=f.file.size}ui();continue}
    for(const f of fs){const rel=(sub?sub+'/':'')+f.name;
      if(exd.includes(f.name)){bad.push(rel+': a folder with this name is already there');doneB+=f.file.size;ui();continue}
      if(ex.includes(f.name)&&policy==='skip'){skip++;doneB+=f.file.size;ui();continue}
      const b0=doneB;
      try{await upOne(tk,f.file,ex.includes(f.name),p=>{doneB=b0+f.file.size*p;ui(rel)},f.name);ok++}
      catch(e){bad.push(rel+': '+e.message)}doneB=b0+f.file.size;ui(rel)}}
  FB.up=false;const bar=$('#upbar');if(bar)bar.style.background=bad.length?'var(--warn)':'var(--ok)';
  ui(bad.length?'':`done${skip?` · ${skip} kept as they were`:''}`);
  if(bad.length){const el=$('#upbad');if(el)el.innerHTML=`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px;color:var(--bad)">${bad.slice(0,200).map(esc).join('\n')}</pre>`;toast(`${ok} uploaded, ${bad.length} failed`,'bad',8000)}
  else toast(`${ok} file${ok==1?'':'s'} uploaded to <b>${esc(base)}</b>${skip?` (${skip} kept)`:''}`,'ok');
  if($('#fblist')&&FB.server===server){if(FB.data)fbLoad(FB.data.path);setTimeout(()=>{if(!FB.up&&$('#fbprog')&&!bad.length)$('#fbprog').classList.add('hidden')},3000)}}
function modeStr(m,t){m=String(m).slice(-3);return (t==='dir'?'d':'-')+[...m].map(d=>{d=+d;return (d&4?'r':'-')+(d&2?'w':'-')+(d&1?'x':'-')}).join('')}
function fbPerm(full,it){const orig=String(it.mode||'644').padStart(3,'0').slice(-3),dir=it.type==='dir';
  const who=[['Owner',it.owner||'owner'],['Group',it.group||'group'],['Others','everyone else']],bits=[[4,'Read'],[2,'Write'],[1,dir?'Open':'Run']];
  dlg2(`<h3>${ic('lock',20)} Permissions · <span class="mono" style="font-size:15px">${esc(it.name)}</span></h3>
   <p class="small dim mono" style="margin:-4px 0 10px;word-break:break-all">${esc(full)}</p>
   <table class="ptab"><thead><tr><th></th>${bits.map(b=>`<th>${b[1]}</th>`).join('')}</tr></thead><tbody>
    ${who.map((w,i)=>`<tr><td><b>${w[0]}</b> <span class="dim small mono">${esc(w[1])}</span></td>${bits.map(b=>`<td><input type="checkbox" data-pb="${i}:${b[0]}"></td>`).join('')}</tr>`).join('')}</tbody></table>
   <div class="row" style="gap:8px;align-items:center;margin-top:10px;flex-wrap:wrap"><label class="small" style="margin:0">Number</label><input id="pr_oct" class="mono" maxlength="4" style="width:70px;flex:none" value="${orig}">
     <span class="mono dim small" id="pr_str"></span><span class="grow"></span>
     ${[['644','files'],['755',dir?'folders':'scripts'],['600','private'],['700','private, runnable'],['664','group can write'],['775','group can write']].map(([m,t])=>`<button class="btn ghost sm" data-pm="${m}" title="${t}">${m}</button>`).join('')}</div>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr;margin-top:8px"><div><label>Owner</label><input id="pr_own" class="mono" value="${esc(it.owner||'')}" spellcheck="false"></div><div><label>Group</label><input id="pr_grp" class="mono" value="${esc(it.group||'')}" spellcheck="false"></div></div></div>
   ${dir?`<label style="display:flex;gap:8px;align-items:center;cursor:pointer;margin-top:8px"><input type="checkbox" id="pr_rec"> Also everything inside this folder (recursive)</label>
     <label style="display:flex;gap:8px;align-items:center;cursor:pointer;margin-top:6px"><input type="checkbox" id="pr_web"> <span>Web server style: all folders inside <b>755</b>, all files <b>644</b> <span class="dim small">(instead of the number above)</span></span></label>`:''}
   <p class="small dim" style="margin:10px 0 0">${ic('lock',11)} Uses sudo only if the change is refused without it.</p>
   <div id="pr_err" class="err" style="margin-top:6px"></div>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${ic('check',14)} Apply</button></div>`);
  const cbs=$$('#mbox2 [data-pb]'),oct=$('#pr_oct');
  const fromBoxes=()=>{const v=[0,0,0];cbs.forEach(c=>{if(c.checked){const [i,b]=c.dataset.pb.split(':');v[+i]+= +b}});oct.value=v.join('');$('#pr_str').textContent=modeStr(oct.value,it.type)};
  const toBoxes=()=>{const m=oct.value.trim();if(!/^[0-7]{3,4}$/.test(m)){$('#pr_str').textContent='?';return}const d=m.slice(-3);cbs.forEach(c=>{const [i,b]=c.dataset.pb.split(':');c.checked=!!(+d[+i]&+b)});$('#pr_str').textContent=modeStr(m,it.type)};
  cbs.forEach(c=>c.onchange=fromBoxes);oct.oninput=toBoxes;toBoxes();
  $$('#mbox2 [data-pm]').forEach(b=>b.onclick=()=>{oct.value=b.dataset.pm;toBoxes()});
  if($('#pr_web'))$('#pr_web').onchange=e=>{oct.disabled=e.target.checked;cbs.forEach(c=>c.disabled=e.target.checked)};
  $('#d2no').onclick=closeDlg2;
  $('#d2yes').onclick=async()=>{const m=oct.value.trim(),own=$('#pr_own').value.trim(),grp=$('#pr_grp').value.trim(),rec=!!($('#pr_rec')&&$('#pr_rec').checked),web=!!($('#pr_web')&&$('#pr_web').checked);
    const body={server:FB.server,path:full,recursive:rec,web};
    if(!web&&(m!==orig||rec))body.mode=m;if(own!==(it.owner||'')||grp!==(it.group||'')){body.owner=own;body.group=grp}
    if(!body.mode&&!body.owner&&!web){closeDlg2();return}
    const b=$('#d2yes');b.disabled=true;$('#pr_err').textContent='';
    try{const j=await api('/api/chmod',body);closeDlg2();toast(`Done: <code>${esc(j.done)}</code>`,'ok',5000);if(FB.data)fbLoad(FB.data.path)}
    catch(e){if($('#pr_err')){$('#pr_err').textContent=e.message;b.disabled=false}}}}
async function fbAct(a,full,it){
  if(a==='perm')return fbPerm(full,it);
  if(a==='edit')return fbEdit(full,it);
  if(a==='xfer')return xferOpen(FB.server,full,it,FB.c);
  if(a==='dl'||a==='tar'){const x=document.createElement('a');x.href=dlUrl(FB.server,full,false,FB.c,a==='tar'?'dir':'file');x.download=it.name+(a==='tar'?'.tar':'');document.body.appendChild(x);x.click();x.remove();
    toast(`Downloading <b>${esc(it.name)}${a==='tar'?'.tar':''}</b>${it.size!=null&&a==='dl'?` (${fmtB(it.size)})`:''}`,'ok');return}
  if(a==='view'){window.open(dlUrl(FB.server,full,true,FB.c),'_blank');return}
  if(a==='copy'){try{const r=await fetch(dlUrl(FB.server,full,true,FB.c));if(!r.ok)throw new Error(await r.text());const t=await r.text();
      await navigator.clipboard.writeText(t);toast(`Copied <b>${esc(it.name)}</b> — ${t.split('\n').length.toLocaleString()} lines`,'ok')}
    catch(e){toast('Copy failed: '+esc(e.message),'bad')}}}

// ---------- settings ----------
const THEMES=[{"id": "dark", "name": "Dark", "light": false, "bg": "#06070c", "pn": "#141724", "fg": "#eceef6", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "light", "name": "Light", "light": true, "bg": "#eef0f6", "pn": "#ffffff", "fg": "#161925", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "system", "name": "Same as system", "light": false, "bg": "#06070c", "pn": "#eef0f6", "fg": "#8a8fa8", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "nord", "name": "Nord", "light": false, "bg": "#242933", "pn": "#2e3440", "fg": "#eceff4", "a1": "#88c0d0", "a2": "#81a1c1", "pal": true}, {"id": "dracula", "name": "Dracula", "light": false, "bg": "#1d1e26", "pn": "#282a36", "fg": "#f8f8f2", "a1": "#bd93f9", "a2": "#ff79c6", "pal": true}, {"id": "tokyo", "name": "Tokyo Night", "light": false, "bg": "#13131a", "pn": "#1a1b26", "fg": "#c0caf5", "a1": "#7aa2f7", "a2": "#bb9af7", "pal": true}, {"id": "catppuccin", "name": "Catppuccin", "light": false, "bg": "#11111b", "pn": "#1e1e2e", "fg": "#cdd6f4", "a1": "#cba6f7", "a2": "#89b4fa", "pal": true}, {"id": "gruvbox", "name": "Gruvbox", "light": false, "bg": "#1d2021", "pn": "#282828", "fg": "#ebdbb2", "a1": "#fe8019", "a2": "#fabd2f", "pal": true}, {"id": "solarized", "name": "Solarized Dark", "light": false, "bg": "#00212b", "pn": "#002b36", "fg": "#e4ddc8", "a1": "#268bd2", "a2": "#2aa198", "pal": true}, {"id": "solarized-light", "name": "Solarized Light", "light": true, "bg": "#f4ecd6", "pn": "#fdf6e3", "fg": "#073642", "a1": "#268bd2", "a2": "#2aa198", "pal": true}];
const ACCC={violet:'#7c5cff',blue:'#3b82f6',green:'#10b981',orange:'#f97316',pink:'#ec4899',teal:'#14b8a6'};
function applyLook(theme,accent){const R=document.documentElement;if(theme)R.dataset.theme=theme;if(accent)R.dataset.accent=accent;
  document.querySelectorAll('iframe').forEach(f=>{try{const d=f.contentDocument.documentElement;if(theme)d.dataset.theme=theme;if(accent)d.dataset.accent=accent}catch(_){}});
  if(window.FX&&FX.recolor)setTimeout(()=>FX.recolor(),30)}

async function lockSettings(){const el=$('#st_lock');if(!el)return;
  try{LOCKCFG=await api('/api/lock',{})}catch(_){}lockBtn();const L=LOCKCFG;
  const idleIn=`<input id="lk_idle" type="number" min="0" max="1440" value="${L.idle}" style="width:80px"> <span class="dim small">minutes without using Adheera (0 = only when Adheera starts)</span>`;
  if(!L.enabled){el.innerHTML=`<div class="dim small">Off. With a PIN, Adheera asks for it when it starts, after some idle minutes, and when you press the ${ic('lock',11)} button in the header.</div>
    <div class="two" style="grid-template-columns:1fr 1fr;margin-top:6px"><div><label>New PIN</label><input id="lk_p1" type="password" autocomplete="new-password" placeholder="4 or more characters"></div><div><label>Repeat PIN</label><input id="lk_p2" type="password" autocomplete="new-password"></div></div>
    <div class="srow"><span>Lock after</span>${idleIn}</div>
    <div class="row end" style="margin-top:8px"><span id="lk_err" class="err grow"></span><button class="btn sm primary" id="lk_set">${ic('lock',13)} Turn on app lock</button></div>`;
    $('#lk_set').onclick=async()=>{const a=$('#lk_p1').value,b=$('#lk_p2').value;$('#lk_err').textContent='';
      if(a!==b){$('#lk_err').textContent='The two PINs are different';return}
      try{LOCKCFG=await api('/api/lock',{op:'set',pin:a,idle:+$('#lk_idle').value});lastAct=Date.now();toast(`${ic('lock',14)} App lock is on`,'ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
    return}
  el.innerHTML=`<div class="small"><span style="color:var(--ok)">●</span> <b>On.</b> <span class="dim">PIN hash in <code>${esc(L.file||'lock.json')}</code></span></div>
    <div class="srow"><span>Lock after</span>${idleIn}</div>
    <div class="two" style="grid-template-columns:1fr 1fr 1fr;margin-top:6px"><div><label>Current PIN</label><input id="lk_old" type="password" autocomplete="current-password"></div>
      <div><label>New PIN <span class="dim">(to change)</span></label><input id="lk_p1" type="password" autocomplete="new-password"></div><div><label>Repeat new PIN</label><input id="lk_p2" type="password" autocomplete="new-password"></div></div>
    <div class="row end" style="margin-top:8px;gap:8px"><span id="lk_err" class="err grow"></span><button class="btn sm ghost" id="lk_off" style="color:var(--bad)">Turn off</button><button class="btn sm" id="lk_chg">${ic('check',13)} Change PIN</button><button class="btn sm" id="lk_now">${ic('lock',13)} Lock now</button></div>`;
  let it;$('#lk_idle').oninput=e=>{clearTimeout(it);it=setTimeout(async()=>{const v=+e.target.value;if(v>=0&&v<=1440){try{LOCKCFG=await api('/api/lock',{op:'idle',idle:v})}catch(err){toast(esc(err.message),'bad')}}},600)};
  $('#lk_chg').onclick=async()=>{const a=$('#lk_p1').value,b=$('#lk_p2').value;$('#lk_err').textContent='';
    if(!a){$('#lk_p1').focus();return}if(a!==b){$('#lk_err').textContent='The two new PINs are different';return}
    try{LOCKCFG=await api('/api/lock',{op:'set',old:$('#lk_old').value,pin:a,idle:+$('#lk_idle').value});toast('PIN changed','ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
  $('#lk_off').onclick=async()=>{$('#lk_err').textContent='';if(!$('#lk_old').value){$('#lk_err').textContent='Type the current PIN to turn it off';$('#lk_old').focus();return}
    try{LOCKCFG=await api('/api/lock',{op:'off',old:$('#lk_old').value});toast('App lock is off','ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
  $('#lk_now').onclick=()=>{closeModal();lockNow()}}
async function openSettings(){
  let j,df;try{[j,df]=await Promise.all([api('/api/settings',{}),api('/api/defaults',{})])}catch(e){toast(esc(e.message),'bad');return}
  const st=j.settings,d=df.defaults||{},keep=new Set(j.keep);
  let names=[...new Set([...(S.known||[]).map(k=>k.name),...S.fleet.map(s=>s.name)])];
  if(!names.length){try{const r=await api('/api/servers',{page:S.page});names=(r.known||[]).map(k=>k.name)}catch(_){}}
  const seg=(id,cur,opts)=>`<div class="seg" id="${id}">${opts.map(([v,l])=>`<button data-v="${v}" class="${v===cur?'on':''}">${l}</button>`).join('')}</div>`;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('cog',18)}</span> Settings</h3>
    <div class="sset"><h4>${ic('cog',15)} Appearance</h4>
      <div class="small mut" style="margin:2px 0 6px">Theme</div>
      <div class="thgal" id="st_theme">${THEMES.map(t=>`<button class="thc ${t.id===st.theme?'on':''}" data-v="${t.id}" title="${esc(t.name)}">
        <span class="thp" style="background:${t.id==='system'?`linear-gradient(135deg,${t.bg} 50%,${t.pn} 50%)`:t.bg}"><i style="background:${t.id==='system'?'transparent':t.pn}"><b style="background:${t.fg}"></b><b style="background:${t.fg};width:40%;opacity:.5"></b><em style="background:linear-gradient(90deg,${t.a1},${t.a2})"></em></i></span>
        <span class="thn">${esc(t.name)}</span></button>`).join('')}</div>
      <div class="srow"><span>Accent colour</span><div class="swrow" id="st_acc"><button class="sw thsw ${st.accent==='theme'?'on':''} ${(THEMES.find(t=>t.id===st.theme)||{}).pal?'':'hidden'}" data-acc="theme" title="The theme's own colours" style="--tg:linear-gradient(135deg,${(THEMES.find(t=>t.id===st.theme)||THEMES[0]).a1},${(THEMES.find(t=>t.id===st.theme)||THEMES[0]).a2})"></button>${Object.entries(ACCC).map(([k,c])=>`<button class="sw ${k===st.accent?'on':''}" data-acc="${k}" style="--tg:${c}" title="${k}"></button>`).join('')}</div></div>
      <div class="srow"><span>Background animation</span>${seg('st_fx',window.FX&&FX.on?FX.mode:'off',[['off','Off'],['network','Network'],['stars','Starfield'],['bubbles','Bubbles'],['aurora','Aurora'],['fireflies','Fireflies'],['flow','Flow'],['galaxy','Galaxy'],['solar','Solar system'],['planet','Space journey']])}</div>
      <div class="dim small" style="margin-top:4px">All of them react to the mouse; click anywhere for a ripple.</div>
      <div class="srow"><span>Home widgets</span><label class="toggle"><input type="checkbox" id="st_wg" ${widgetsOn()?'checked':''}><span></span>servers online, problems, containers and the busiest servers at the top of the home page</label></div></div>
    <div class="sset"><h4>${ic('plus',15)} Defaults for new servers</h4>
      <div class="dim small">Pre-filled in <b>Add server → New server</b>.</div>
      <div class="two" style="grid-template-columns:1fr 2fr 90px;margin-top:6px"><div><label>SSH user</label><input id="st_user" value="${esc(d.user||'')}" placeholder="ubuntu"></div>
        <div><label>Private key file</label><input id="st_key" value="${esc(d.key||'')}" placeholder="~/.ssh/my-key.pem"></div><div><label>Port</label><input id="st_port" value="${esc(d.port||'')}" placeholder="22"></div></div>
      <div class="row end" style="margin-top:8px"><span id="st_derr" class="err grow"></span><button class="btn sm" id="st_dsave">${ic('check',13)} Save defaults</button></div></div>
    <div class="sset"><h4>${ic('plug',15)} Connections</h4>
      <div class="srow" style="margin-top:0"><span>Check servers on the home page</span><label class="toggle"><input type="checkbox" id="st_hc" ${st.homecheck?'checked':''}><span></span>SSH to every server to show its status</label></div>
      <div class="dim small" style="margin-top:4px">Off: no server is touched until you open it (or press <b>Check all now</b>). Tiles show “Not checked”; search (Ctrl+K) only knows servers you opened.</div>
      <div class="srow"><span>Close unused connections after</span><input id="st_idle" type="number" min="5" max="3600" value="${st.idle}" style="width:90px"> <span class="dim small">seconds (servers that are not “Always connected”)</span></div>
      <div class="srow" style="margin-top:12px"><span>Always connected</span><span class="dim small grow">these keep one SSH connection open all the time</span>
        <a class="small" id="st_kall" style="cursor:pointer;color:var(--at)">All</a><a class="small" id="st_knone" style="cursor:pointer;color:var(--at)">None</a></div>
      <div class="kplist" id="st_keep">${names.map(n=>`<label><input type="checkbox" data-kp="${esc(n)}" ${keep.has(n)?'checked':''}> <b>${esc(n)}</b>${tagChip(fleetTag(n))}</label>`).join('')||'<div class="dim small" style="padding:10px">No servers yet</div>'}</div></div>
    <div class="sset"><h4>${ic('lock',15)} App lock</h4><div id="st_lock"></div></div>
    <div class="sset"><h4>${ic('info',15)} About</h4><div class="small">Adheera <b>${esc(j.version||'')}</b> · settings in <code>${esc(j.conf)}</code></div>
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn sm" id="st_new">${ic('bolt',13)} What's new</button><button class="btn sm" id="st_keys"><kbd style="font-size:11px">?</kbd> Keyboard shortcuts</button></div></div>
    <div class="row end" style="margin-top:14px"><button class="btn primary" id="mno">Done</button></div></div>`,'stall');
  const save=async(set)=>{try{await api('/api/settings',{set})}catch(e){toast(esc(e.message),'bad')}};
  $$('#st_theme [data-v]').forEach(b=>b.onclick=()=>{$$('#st_theme [data-v]').forEach(x=>x.classList.toggle('on',x===b));const t=THEMES.find(x=>x.id===b.dataset.v),cur=document.documentElement.dataset.accent;
    const acc=t.pal?'theme':(cur==='theme'?'violet':null),tsw=$('#st_acc .thsw');tsw.classList.toggle('hidden',!t.pal);if(t.pal)tsw.style.setProperty('--tg',`linear-gradient(135deg,${t.a1},${t.a2})`);
    if(acc)$$('#st_acc [data-acc]').forEach(x=>x.classList.toggle('on',x.dataset.acc===acc));
    applyLook(b.dataset.v,acc);save(acc?{theme:b.dataset.v,accent:acc}:{theme:b.dataset.v})});
  $$('#st_acc [data-acc]').forEach(b=>b.onclick=()=>{$$('#st_acc [data-acc]').forEach(x=>x.classList.toggle('on',x===b));applyLook(null,b.dataset.acc);save({accent:b.dataset.acc})});
  $$('#st_fx [data-v]').forEach(b=>b.onclick=()=>{$$('#st_fx [data-v]').forEach(x=>x.classList.toggle('on',x===b));if(!window.FX)return;
    if(b.dataset.v==='off')FX.set(false);else{FX.setMode(b.dataset.v);if(!FX.on)FX.set(true)}});
  lockSettings();
  $('#st_new').onclick=()=>{closeModal();openWhatsNew(WHATSNEW.slice(0,6),true)};$('#st_keys').onclick=()=>{closeModal();openKeys()};
  $('#st_wg').onchange=e=>{try{localStorage.setItem('adheera.widgets',e.target.checked?'1':'0')}catch(_){}if(S.view==='home')renderHome(true)};
  $('#st_hc').onchange=async e=>{HC=e.target.checked;await save({homecheck:HC});document.documentElement.dataset.hc=HC?'1':'0';
    toast(HC?'Home page checks all servers again':'Home page no longer connects to servers by itself','ok');if(S.view==='home'){S.layout=null;loadHome()}};
  let it;$('#st_idle').oninput=e=>{clearTimeout(it);it=setTimeout(()=>{const v=+e.target.value;if(v>=5&&v<=3600)save({idle:v})},600)};
  $('#st_dsave').onclick=async()=>{$('#st_derr').textContent='';try{await api('/api/defaults',{set:true,user:$('#st_user').value.trim(),key:$('#st_key').value.trim(),port:$('#st_port').value.trim()});
      toast('Defaults saved — new servers start with these','ok')}catch(e){$('#st_derr').textContent=e.message}};
  const setKeep=async(n,on)=>{try{await api('/api/keep',{server:n,on});for(const x of S.fleet)if(x.name===n)x.keep=on}catch(e){toast(esc(e.message),'bad')}};
  $('#st_keep').onchange=async e=>{const c=e.target.closest('[data-kp]');if(c){await setKeep(c.dataset.kp,c.checked);if(S.view==='home')renderHome(true)}};
  const bulk=async on=>{for(const c of $$('#st_keep [data-kp]'))if(c.checked!==on){c.checked=on;await setKeep(c.dataset.kp,on)}if(S.view==='home')renderHome(true)};
  $('#st_kall').onclick=()=>bulk(true);$('#st_knone').onclick=()=>bulk(false);
  $('#mno').onclick=closeModal}
if(!EMBED)$('#topset').onclick=openSettings;

// ---------- copy a file / folder to another server ----------
const XF={job:null,timer:null};
function xferOpen(src,full,it,ctr){
  if(XF.job){toast('A copy is already running — wait for it or cancel it','info');return}
  const names=[...new Set([...(S.known||[]).map(k=>k.name),...S.fleet.map(s=>s.name)])];
  let last;try{last=JSON.parse(localStorage.getItem('adheera.xfer')||'{}')}catch(_){last={}}
  const dst0=ctr?(last.dst&&names.includes(last.dst)?last.dst:src):last.dst&&names.includes(last.dst)&&last.dst!==src?last.dst:(names.find(n=>n!==src)||src);
  const dirFor=n=>{try{return (last.dirs||{})[n]||localStorage.getItem('adheera.path.'+n)||'~'}catch(_){return '~'}};
  dlg2(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('send',18)}</span> ${ctr?'Copy out of the container':'Copy to another server'}</h3>
    <div class="form"><div class="note small" style="margin:0 0 4px"><b>${ic(it.type==='dir'?'folder':'file',13)} ${esc(it.name)}</b>${it.type==='dir'?' (whole folder)':it.size!=null?` · ${fmtB(it.size)}`:''}<br><span class="mono dim">${esc(src)}${ctr?` › ${ic('box',11)} ${esc(ctr)}`:''}:${esc(full)}</span></div>
    <label>To server</label><select id="xf_dst" style="width:100%">${names.map(n=>`<option ${n===dst0?'selected':''}>${esc(n)}</option>`).join('')}</select>
    <label>Into folder</label><input id="xf_dir" class="mono" spellcheck="false" value="${esc(dirFor(dst0))}" placeholder="~/backups   or   /var/www">
    <div id="xf_info" class="small" style="margin-top:10px;min-height:20px"></div>
    <div class="note small" style="margin-top:8px">${ctr?`Any server works, also <b>${esc(src)}</b> itself (container → host folder). `:''}Data goes <b>${esc(src)} → this computer → server</b>, nothing is stored on this computer. Owner and permissions follow the target folder; file modes are kept.</div></div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn" id="xf_chk">Check</button><button class="btn primary" id="xf_go" disabled>${ic('send',14)} Copy</button></div>`);
  let chk=null,seq=0;
  const check=async()=>{const me=++seq,dst=$('#xf_dst').value,dir=$('#xf_dir').value.trim()||'~';chk=null;$('#xf_go').disabled=true;
    $('#xf_info').innerHTML='<span class="spin"></span> checking both servers…';
    try{const j=await api('/api/xcheck',{server:src,path:full,dst,dir,c:ctr||'',kind:it.type,size:it.type==='file'?it.size:null});if(me!==seq||!$('#xf_info'))return;chk=j;
      const big=j.src.size!=null&&j.dst.free!=null&&j.src.size>j.dst.free;
      $('#xf_info').innerHTML=`<div>${ic('check',13)} <b>${esc(j.name)}</b> ${j.src.size!=null?`(${fmtB(j.src.size)})`:''} → <span class="mono">${esc(dst)}:${esc(j.dst.path.replace(/\/$/,''))}/${esc(j.name)}</span></div>
        ${j.src.sudo||j.dst.sudo?`<div class="dim">${ic('lock',11)} uses sudo on ${[j.src.sudo&&esc(src),j.dst.sudo&&esc(dst)].filter(Boolean).join(' and ')}</div>`:''}
        ${j.dst.free!=null?`<div class="${big?'bad':'dim'}">${fmtB(j.dst.free)} free there${big?' — not enough space':''}</div>`:''}
        ${j.dst.exists?`<div class="warn" style="color:var(--warn)">${ic('alert',13)} ${j.dst.exists===j.src.kind?(j.src.kind==='dir'?'A folder with this name is already there — copying <b>merges</b> into it and replaces files with the same name.':'A file with this name is already there — it will be <b>replaced</b>.'):`A ${j.dst.exists} with this name is already there, so this can't be copied.`}</div>`:''}`;
      $('#xf_go').disabled=big||(j.dst.exists&&j.dst.exists!==j.src.kind);
      $('#xf_go').innerHTML=j.dst.exists?`${ic('send',14)} ${j.src.kind==='dir'?'Merge':'Replace'}`:`${ic('send',14)} Copy`;
      $('#xf_go').classList.toggle('danger',!!j.dst.exists);$('#xf_go').classList.toggle('primary',!j.dst.exists)}
    catch(e){if(me===seq&&$('#xf_info'))$('#xf_info').innerHTML=`<span style="color:var(--bad)">${esc(e.message)}</span>`}};
  $('#xf_dst').onchange=()=>{$('#xf_dir').value=dirFor($('#xf_dst').value);check()};
  let t;$('#xf_dir').oninput=()=>{clearTimeout(t);chk=null;$('#xf_go').disabled=true;t=setTimeout(check,700)};
  $('#xf_dir').onkeydown=e=>{if(e.key==='Enter'){clearTimeout(t);check()}};
  $('#xf_chk').onclick=check;$('#d2no').onclick=closeDlg2;
  $('#xf_go').onclick=async()=>{if(!chk)return;const dst=$('#xf_dst').value,dir=chk.dst.path;
    try{last.dst=dst;last.dirs=Object.assign(last.dirs||{},{[dst]:dir});localStorage.setItem('adheera.xfer',JSON.stringify(last))}catch(_){}
    $('#xf_go').disabled=true;
    try{const j=await api('/api/xfer',{server:src,path:full,dst,dir,c:ctr||'',kind:it.type,size:it.type==='file'?it.size:null,overwrite:!!chk.dst.exists});closeDlg2();xferWatch(j.job,ctr?src+' › '+ctr:src,dst)}
    catch(e){if($('#xf_info'))$('#xf_info').innerHTML=`<span style="color:var(--bad)">${esc(e.message)}</span>`;if($('#xf_go'))$('#xf_go').disabled=false}};
  check()}
function xferWatch(job,src,dst){XF.job=job;
  const box=()=>{let b=$('#xfbox');if(!b){b=document.createElement('div');b.id='xfbox';b.className='xfbox';document.body.appendChild(b)}return b};
  const draw=j=>{if(j.total&&j.done>j.total)j.done=j.state==='running'?Math.min(j.done,j.total*.99):j.total;   // tar adds headers
    const pct=j.total?Math.min(100,j.done/j.total*100):null,sec=Math.max(1,((j.t1||Date.now()/1000)-j.t0)),rate=j.done/sec;
    const left=j.total&&rate>0&&j.state==='running'?Math.max(0,(j.total-j.done)/rate):null;
    box().innerHTML=`<div class="row" style="gap:8px;align-items:center"><b class="grow" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${ic('send',13)} ${esc(j.name)}</b>
      ${j.state==='running'?`<button class="btn ghost sm" id="xfcan">Cancel</button>`:`<button class="icon-btn" id="xfx" title="Close">${ic('x',14)}</button>`}</div>
      <div class="dim small mono" style="margin:2px 0 6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(src)} → ${esc(dst)}:${esc(j.dir)}</div>
      <div class="mbar"><i style="width:${pct==null?100:pct.toFixed(1)}%;${j.state==='done'?'background:var(--ok)':j.state==='running'?'':'background:var(--bad)'}"></i></div>
      <div class="small" style="margin-top:6px">${j.state==='running'?`${fmtB(j.done)}${j.total?' of '+fmtB(j.total):''} · ${fmtB(rate)}/s${left!=null?` · ~${left<60?Math.round(left)+'s':Math.round(left/60)+'m'} left`:''}`
        :j.state==='done'?`<span style="color:var(--ok)">${ic('check',12)} Copied ${fmtB(j.done)} in ${Math.round(sec)}s</span>`:`<span style="color:var(--bad)">${esc(j.error)}</span>`}</div>`;
    const c=$('#xfcan');if(c)c.onclick=()=>api('/api/xfer_status',{job,cancel:true}).catch(()=>{});
    const x=$('#xfx');if(x)x.onclick=()=>box().remove()};
  const tick=async()=>{let j;try{j=await api('/api/xfer_status',{job})}catch(e){clearInterval(XF.timer);XF.job=null;return}
    draw(j);if(j.state!=='running'){clearInterval(XF.timer);XF.job=null;
      if(j.state==='done'){toast(`<b>${esc(j.name)}</b> copied to <b>${esc(dst)}</b>`,'ok');setTimeout(()=>{const b=$('#xfbox');if(b&&!XF.job)b.remove()},8000)}
      else if(j.state==='error')toast(`Copy failed: ${esc(j.error)}`,'bad',9000)}};
  clearInterval(XF.timer);XF.timer=setInterval(tick,1000);tick()}

// ---------- edit a file on the server ----------
const CM_BASE='https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/';
const CM_EXT={yml:'yaml',yaml:'yaml',json:'javascript',js:'javascript',mjs:'javascript',cjs:'javascript',ts:'javascript',
  sh:'shell',bash:'shell',zsh:'shell',env:'shell',py:'python',conf:'nginx',xml:'xml',svg:'xml',html:'xml',css:'css',sql:'sql',
  ini:'properties',cfg:'properties',properties:'properties',toml:'toml',md:'markdown',service:'properties',timer:'properties'};
const CM_DEPS={dockerfile:['addon/mode/simple.min.js']};
const cmLoaded={yaml:true};
function cmMode(name,path){const n=name.toLowerCase();
  if(n==='dockerfile'||n.startsWith('dockerfile.')||n.endsWith('.dockerfile'))return'dockerfile';
  if(/^\.(bashrc|bash_profile|profile|zshrc|bash_logout|bash_aliases)$/.test(n)||n.startsWith('.env')||n==='crontab')return'shell';
  if(/\/nginx\//.test(path)||/\/(sites-available|sites-enabled|conf\.d)\//.test(path))return'nginx';
  if(n==='.gitconfig'||n==='.gitmodules')return'properties';
  return CM_EXT[n.includes('.')?n.split('.').pop():'']||null}
// find / replace bar in every code editor (compose, file editor, Kubernetes YAML): Ctrl+F, Ctrl+H, Enter / Shift+Enter, F3, Esc
function cmFind(cm){
  let bar=null,ms=[],cur=-1,marks=[],curMark=null,tm=0,rep=false;
  const clear=()=>{marks.forEach(m=>m.clear());marks=[];if(curMark){curMark.clear();curMark=null}};
  const rx=()=>{const q=bar.querySelector('.cfq').value;if(!q)return null;const cs=bar.querySelector('.cfc').classList.contains('on'),re=bar.querySelector('.cfr').classList.contains('on');
    try{return new RegExp(re?q:q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'g'+(cs?'':'i')+'m')}catch(_){return false}};
  const count=()=>{const el=bar.querySelector('.cfn');const r=rx();
    el.textContent=r===false?'bad regex':!bar.querySelector('.cfq').value?'':ms.length?`${cur+1} of ${ms.length}${ms.length>=5000?'+':''}`:'no results';
    el.classList.toggle('bad',r===false||(!!bar.querySelector('.cfq').value&&!ms.length))};
  const run=(scroll=true)=>{clear();ms=[];const r=rx();
    if(r){const t=cm.getValue();let m;while((m=r.exec(t))&&ms.length<5000){if(!m[0].length){r.lastIndex++;continue}ms.push([m.index,m.index+m[0].length])}}
    const pos=ms.map(([a,b])=>({from:cm.posFromIndex(a),to:cm.posFromIndex(b)}));ms=pos;
    if(ms.length<=2000)cm.operation(()=>ms.forEach(p=>marks.push(cm.markText(p.from,p.to,{className:'cm-fm'}))));
    if(!ms.length){cur=-1;return count()}
    const at=cm.indexFromPos(cm.getCursor('from'));cur=ms.findIndex(p=>cm.indexFromPos(p.from)>=at);go(cur<0?0:cur,false,scroll)};
  const go=(i,sel=true,scroll=true)=>{if(!ms.length)return count();cur=(i+ms.length)%ms.length;const p=ms[cur];if(curMark)curMark.clear();
    curMark=cm.markText(p.from,p.to,{className:'cm-fc'});if(sel)cm.setSelection(p.from,p.to);if(scroll)cm.scrollIntoView({from:p.from,to:p.to},90);count()};
  const step=d=>{if(!bar)return open(false);if(!ms.length)run();else go(cur+d)};
  const replOne=()=>{if(cm.getOption('readOnly')||!ms.length)return;const r=rx();if(!r)return;const p=ms[cur],txt=cm.getRange(p.from,p.to);
    const nr=new RegExp(r.source,r.flags.replace('g',''));const at=cm.indexFromPos(p.from);
    cm.replaceRange(txt.replace(nr,bar.querySelector('.cfw').value),p.from,p.to,'+find');run();if(ms.length){const n=ms.findIndex(q=>cm.indexFromPos(q.from)>=at);go(n<0?0:n)}};
  const replAll=()=>{if(cm.getOption('readOnly')||!ms.length)return;const r=rx();if(!r)return;const w=bar.querySelector('.cfw').value,nr=new RegExp(r.source,r.flags.replace('g',''));const n=ms.length;
    cm.operation(()=>{for(let i=ms.length-1;i>=0;i--){const p=ms[i];cm.replaceRange(cm.getRange(p.from,p.to).replace(nr,w),p.from,p.to,'+find')}});run();
    toast(`Replaced ${n} match${n===1?'':'es'}`,'ok',1800)};
  function close(){if(!bar)return;clear();bar.remove();bar=null;ms=[];cm.focus()}
  function open(withRep){const ro=cm.getOption('readOnly'),fresh=!bar;rep=withRep&&!ro;
    if(!bar){bar=document.createElement('div');bar.className='cmfind';
      bar.innerHTML=`<div class="cfrow"><span class="cft" title="Replace (Ctrl+H)">${ic('chev',12)}</span><input class="cfq" placeholder="Find" spellcheck="false">
        <button class="cfb cfc" title="Match case">Aa</button><button class="cfb cfr" title="Regular expression">.*</button><span class="cfn"></span>
        <button class="cfb cfp" title="Previous (Shift+Enter)">↑</button><button class="cfb cfx" title="Next (Enter)">↓</button><button class="cfb cfz" title="Close (Esc)">${ic('x',12)}</button></div>
        <div class="cfrow cfrep"><span class="cft0"></span><input class="cfw" placeholder="Replace" spellcheck="false"><button class="cfb cf1" title="Replace this one (Enter)">Replace</button><button class="cfb cfa" title="Replace all (Ctrl+Alt+Enter)">All</button></div>`;
      cm.getWrapperElement().appendChild(bar);
      const q=bar.querySelector('.cfq'),w=bar.querySelector('.cfw');
      q.oninput=()=>{clearTimeout(tm);tm=setTimeout(()=>run(),ms.length>2000?200:60)};
      q.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();step(e.shiftKey?-1:1)}else if(e.key==='Escape'){e.preventDefault();close()}
        else if((e.ctrlKey||e.metaKey)&&(e.key==='f'||e.key==='h')){e.preventDefault();open(e.key==='h')}};
      w.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();(e.ctrlKey&&e.altKey?replAll:replOne)()}else if(e.key==='Escape'){e.preventDefault();close()}
        else if((e.ctrlKey||e.metaKey)&&e.key==='f'){e.preventDefault();open(false)}};
      bar.querySelector('.cfx').onclick=()=>step(1);bar.querySelector('.cfp').onclick=()=>step(-1);bar.querySelector('.cfz').onclick=close;
      bar.querySelectorAll('.cfc,.cfr').forEach(b=>b.onclick=()=>{b.classList.toggle('on');run();q.focus()});
      bar.querySelector('.cft').onclick=()=>open(!bar.classList.contains('rep'));
      bar.querySelector('.cf1').onclick=replOne;bar.querySelector('.cfa').onclick=replAll}
    bar.classList.toggle('rep',rep);bar.querySelector('.cft').style.visibility=ro?'hidden':'';
    const q=bar.querySelector('.cfq'),sel=cm.getSelection();if(fresh&&sel&&!sel.includes('\n')&&sel.length<200)q.value=sel;   // only when opening: keeps a regex typed earlier
    run();if(rep&&q.value)bar.querySelector('.cfw').focus();else{q.focus();q.select()}}
  cm.on('changes',(_,ch)=>{if(bar&&!ch.every(c=>c.origin==='+find')){clearTimeout(tm);tm=setTimeout(()=>{if(bar){const c=cur;run(false);if(c>=0&&ms.length)go(Math.min(c,ms.length-1),false,false)}},150)}});
  cm.addKeyMap({'Ctrl-F':()=>open(false),'Cmd-F':()=>open(false),'Ctrl-H':()=>open(true),'Cmd-Alt-F':()=>open(true),
    'F3':()=>step(1),'Shift-F3':()=>step(-1),'Ctrl-G':()=>step(1),'Cmd-G':()=>step(1),'Shift-Ctrl-G':()=>step(-1),'Shift-Cmd-G':()=>step(-1),
    'Esc':c=>{if(bar)close();else return CodeMirror.Pass}})}
function cmSelSame(cm){let marks=[],t=null;   // other places with the same text as the selection get a soft highlight
  const clear=()=>{marks.forEach(m=>m.clear());marks=[]};
  const run=()=>{clear();if(cm.listSelections().length!==1)return;const q=cm.getSelection();
    if(q.length<2||q.length>200||q.includes('\n')||!q.trim())return;
    const from=cm.getCursor('from'),lc=cm.lineCount();let n=0;
    cm.operation(()=>{for(let l=0;l<lc&&n<500;l++){const tx=cm.getLine(l);let i=tx.indexOf(q);
      while(i>=0&&n<500){if(!(l===from.line&&i===from.ch))marks.push(cm.markText({line:l,ch:i},{line:l,ch:i+q.length},{className:'cm-selsame'}));n++;i=tx.indexOf(q,i+q.length)}}})};
  cm.on('cursorActivity',()=>{clearTimeout(t);t=setTimeout(run,120)})}
if(window.CodeMirror){CodeMirror.defineInitHook(cmFind);CodeMirror.defineInitHook(cmSelSame)}
function cmLoad(mode){if(!mode||!window.CodeMirror)return Promise.resolve(null);if(cmLoaded[mode])return Promise.resolve(mode);
  const add=src=>new Promise((res,rej)=>{const e=document.createElement('script');e.src=CM_BASE+src;e.onload=res;e.onerror=rej;document.head.appendChild(e)});
  return (CM_DEPS[mode]||[]).reduce((p,d)=>p.then(()=>add(d)),Promise.resolve()).then(()=>add(`mode/${mode}/${mode}.min.js`))
    .then(()=>{cmLoaded[mode]=true;return mode}).catch(()=>null)}
function edDirty(){return !!(FB.ed&&FB.ed.cm&&FB.ed.cm.getValue()!==FB.ed.orig)}
async function edLeave(){return !edDirty()||await new Promise(res=>{
  const bar=document.createElement('div');bar.className='note warn';bar.style.margin='10px 0';
  bar.innerHTML=`You have <b>unsaved changes</b>. Leave and lose them?<span style="float:right;display:flex;gap:6px"><button class="btn ghost sm" id="lvno">Keep editing</button><button class="btn danger sm" id="lvyes">Discard</button></span>`;
  const host=$('#edwrap');if(!host){res(true);return}host.before(bar);$('#lvno').focus();
  $('#lvno').onclick=()=>{bar.remove();res(false)};$('#lvyes').onclick=()=>{bar.remove();res(true)}})}
function fbEdit(full,it){const dir=full.replace(/\/[^\/]*$/,'')||'/';
  FB.ed={path:full,name:it.name,dir,cm:null,orig:'',sha:'',writable:'no'};
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('edit',18)}</span> <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">Edit <code>${esc(full)}</code></span> <span class="dim" style="font-weight:500">· ${esc(FB.server)}</span></h3>
   <div class="row" style="gap:8px;margin-top:4px;flex-wrap:wrap"><button class="btn sm" id="edback">${ic('back',13)} Files</button>
     <span id="ednote" class="dim small grow"></span>
     <label class="toggle" title="Before saving, copy the current file to ${esc(it.name)}.bak.<date> next to it"><input type="checkbox" id="edbak" checked><span></span>Keep backup</label>
     <button class="btn sm hidden" id="edapply" title="Run docker compose up -d with this file (asks first)">${ic('play',12)} Apply compose</button>
     <button class="btn sm" id="edreload" title="Load the file again from the server">${ic('restart',13)} Reload</button>
     <button class="btn sm primary" id="edreview" disabled>${ic('check',13)} Review &amp; save</button></div>
   <div id="edwrap" style="margin-top:10px"><div class="sk" style="height:62vh;border-radius:12px"></div></div>
   <div id="edrev" class="hidden" style="margin-top:10px"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=async()=>{if(await edLeave()){FB.ed=null;closeModal()}};
  $('#edback').onclick=async()=>{if(await edLeave()){FB.ed=null;openFiles(FB.server,dir)}};
  $('#edreload').onclick=async()=>{if(await edLeave())edLoad()};
  $('#edreview').onclick=()=>edReview();
  $('#edapply').onclick=async()=>{if(edDirty()){toast('Save your changes first, then apply them','info');return}composePanel()};
  edLoad()}
function isCompose(name,content){return /(^|[-_.])compose[^\/]*\.ya?ml$/i.test(name)||(/\.ya?ml$/i.test(name)&&/^services:\s*$/m.test(content||''))}
async function composePanel(){const E=FB.ed;if(!E)return;const server=FB.server;
  const r=$('#edrev');$('#edwrap').classList.add('hidden');r.classList.remove('hidden');
  r.innerHTML=`<div class="mut" style="padding:20px 0;text-align:center"><span class="spin"></span> Looking for the compose project of this file…</div>`;
  let t;try{t=await api('/api/fcompose',{server,path:E.path,op:'info'})}catch(e){r.innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  if(FB.ed!==E)return;
  r.innerHTML=`<div class="note ${t.project?'good':'warn'}">${t.project?`This file belongs to compose project <b>${esc(t.project)}</b> (${t.containers.length} container${t.containers.length==1?'':'s'}: ${t.containers.map(esc).join(', ')}).
      ${t.files.length>1?`It was started with ${t.files.length} files; all of them are used.`:''}`:`No container was started from this file yet, so <b>up -d</b> starts a new project in <code>${esc(t.workdir)}</code>.`}</div>
    <div class="mut small" style="margin:8px 0 4px">Command</div><pre class="term chrome" style="white-space:pre-wrap">${esc(t.cmd)} up -d</pre>
    <div id="cpout"></div>
    <div class="row end" style="margin-top:8px;gap:8px;flex-wrap:wrap"><button class="btn ghost" id="cpback">${ic('back',14)} Back to editor</button>
      <button class="btn" id="cpcheck">${ic('check',14)} Check file</button>
      <button class="btn" id="cppull" title="Pull newer images, then up -d">${ic('download',14)} Pull &amp; apply</button>
      <button class="btn primary" id="cpup">${ic('play',13)} Apply (up -d)</button></div>`;
  const out=(ok,title,txt)=>{$('#cpout').innerHTML=`<div class="note ${ok?'good':'bad'}" style="margin-top:8px">${title}</div>${txt?`<pre class="term chrome" style="max-height:40vh;overflow:auto;white-space:pre-wrap">${esc(txt)}</pre>`:''}`};
  $('#cpback').onclick=()=>{r.classList.add('hidden');$('#edwrap').classList.remove('hidden');E.cm.refresh();E.cm.focus()};
  $('#cpcheck').onclick=e=>busy(e.currentTarget,async()=>{try{const j=await api('/api/fcompose',{server,path:E.path,op:'check'});
      out(j.valid,j.valid?`${ic('check',14)} The compose file is valid.`:`${ic('alert',14)} The compose file has errors:`,j.valid?'':j.output)}catch(er){out(false,esc(er.message))}});
  const go=op=>async e=>{
    if(!await confirm2(`Run <b>docker compose ${op==='pull'?'pull + ':''}up -d</b> on <b>${esc(server)}</b>?<br><span class="mut small">${op==='pull'?'Newer images are pulled first. ':''}Containers whose settings or image changed are recreated; the others keep running. The file is checked first and nothing runs if it has errors.</span>`,op==='pull'?'Pull & apply':'Apply'))return;
    await busy(e.currentTarget,async()=>{try{const j=await api('/api/fcompose',{server,path:E.path,op});
      out(j.rc===0,j.rc===0?`${ic('check',14)} Applied. Current state:`:`${ic('alert',14)} docker compose failed (exit ${j.rc}):`,j.output);
      if(j.rc===0){toast(`Applied <b>${esc(E.name)}</b> on <b>${esc(server)}</b>`,'ok');if(S.view==='list'&&S.fserver===server)scan(server)}}
    catch(er){out(false,esc(er.message))}})};
  $('#cpup').onclick=go('up');$('#cppull').onclick=go('pull')}
async function edLoad(){const E=FB.ed;if(!E)return;$('#edrev').classList.add('hidden');const w=$('#edwrap');w.classList.remove('hidden');
  w.innerHTML='<div class="sk" style="height:62vh;border-radius:12px"></div>';$('#edreview').disabled=true;
  let j;try{j=await api('/api/fread',{server:FB.server,path:E.path})}catch(e){w.innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  if(FB.ed!==E)return;
  E.orig=j.content;E.sha=j.sha;E.writable=j.writable;E.path=j.path||E.path;E.compose=isCompose(E.name,j.content);$('#edapply').classList.toggle('hidden',!E.compose);
  const mode=await cmLoad(cmMode(E.name,E.path));
  const ro=j.writable==='no';
  const note=()=>{$('#ednote').innerHTML=[edDirty()&&'<b style="color:var(--warn)">● unsaved changes</b>',j.sudo&&`${ic('lock',12)} read with sudo`,
    ro?'<b>read-only</b>: you have no permission to save this file':j.writable==='sudo'&&'saves with sudo',
    '<kbd>Ctrl</kbd> <kbd>F</kbd> find',!ro&&'<kbd>Ctrl</kbd> <kbd>S</kbd> to review'].filter(Boolean).join(' · ')};
  w.innerHTML='';
  if(window.CodeMirror){E.cm=CodeMirror(w,{value:j.content,mode:mode||null,theme:'material-darker',lineNumbers:true,readOnly:ro,indentUnit:2,tabSize:4,
      lineSeparator:j.content.includes('\r\n')?'\r\n':null,extraKeys:{'Ctrl-S':()=>edReview(),'Cmd-S':()=>edReview()}});
    E.cm.on('change',()=>{$('#edreview').disabled=ro||!edDirty();note()});setTimeout(()=>{E.cm&&E.cm.refresh();E.cm&&E.cm.focus()},30)}
  else{const ta=document.createElement('textarea');ta.spellcheck=false;ta.value=j.content;ta.readOnly=ro;ta.style.cssText='width:100%;height:62vh;font:12.5px/1.6 var(--mono)';w.appendChild(ta);
    E.cm={getValue:()=>ta.value,refresh(){},focus:()=>ta.focus()};ta.oninput=()=>{$('#edreview').disabled=ro||!edDirty();note()};
    ta.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();edReview()}}}
  note()}
async function edReview(){const E=FB.ed;if(!E||!E.cm||E.writable==='no')return;const content=E.cm.getValue();
  if(content===E.orig){toast('No changes to save','info',2000);return}
  let j;try{j=await api('/api/fdiff',{orig:E.orig,content,name:E.name})}catch(e){toast(esc(e.message),'bad');return}
  const r=$('#edrev');$('#edwrap').classList.add('hidden');r.classList.remove('hidden');const bak=$('#edbak').checked;
  r.innerHTML=`<div class="mut small" style="font-weight:600;letter-spacing:1px">CHANGES</div><pre class="term chrome diff">${diffHtml(j.diff)}</pre>
    <div class="note ${bak?'good':'warn'}" style="margin-top:8px">${bak?`A backup of the current file is saved next to it as <code>${esc(E.name)}.bak.&lt;date&gt;</code>.`:'<b>No backup</b> will be made (the "Keep backup" switch is off).'}${E.writable==='sudo'?' The file is saved with sudo; its owner and permissions stay the same.':' Its owner and permissions stay the same.'}</div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="edback2">${ic('back',14)} Back to editor</button><button class="btn primary" id="edsave">${ic('check',15)} Save to server</button></div>`;
  $('#edback2').onclick=()=>{r.classList.add('hidden');$('#edwrap').classList.remove('hidden');E.cm.refresh();E.cm.focus()};
  $('#edsave').onclick=e=>edSave(e.currentTarget,content)}
async function edSave(btn,content){const E=FB.ed;if(!E)return;
  await busy(btn,async()=>{try{const j=await api('/api/fwrite',{server:FB.server,path:E.path,content,sha:E.sha,backup:$('#edbak').checked});
      E.orig=content;E.sha=j.sha;toast(`Saved <b>${esc(E.name)}</b>`,'ok');$('#edreview').disabled=true;$('#ednote').innerHTML='';
      $('#edrev').innerHTML=`<div class="note good">${ic('check',15)} <b>Saved</b> <code>${esc(FB.server)}:${esc(E.path)}</code>${j.sudo?' <span class="mut">(with sudo)</span>':''}
        ${j.backup?`<br><span class="mut small">Backup: <code>${esc(j.backup)}</code></span>`:''}</div>
        <div class="row" style="margin-top:8px;gap:8px">${E.compose?`<button class="btn primary" id="edapply2">${ic('play',13)} Apply with docker compose</button>`:''}<button class="btn ${E.compose?'':'primary'}" id="edmore">${ic('edit',14)} Continue editing</button><button class="btn ghost" id="edfiles">${ic('back',14)} Back to files</button></div>`;
      if(E.compose)$('#edapply2').onclick=()=>composePanel();
      $('#edmore').onclick=()=>{$('#edrev').classList.add('hidden');$('#edwrap').classList.remove('hidden');$('#edreview').disabled=true;E.cm.refresh();E.cm.focus();$('#ednote').innerHTML=''};
      $('#edfiles').onclick=()=>{FB.ed=null;openFiles(FB.server,E.dir)}}
    catch(e){$('#edrev').insertAdjacentHTML('afterbegin',`<div class="note bad" style="margin-bottom:8px">${esc(e.message)}</div>`)}})}
// live stats
async function fetchStats(servers){
  await Promise.all(servers.map(async s=>{try{const j=await raw('/api/stats',{server:s});if(j.ok)for(const[n,v] of Object.entries(j.stats))S.stats[s+'/'+n]=v}catch(e){}}));
}
function liveServers(){return S.fserver?[S.fserver]:[...new Set(S.containers.map(c=>c.server))]}
async function scanQuiet(server){   // live mode: pick up containers that started, stopped or restarted, without the spinner
  try{const j=await api('/api/scan',{server});if(!S.liveTimer||S.fserver!==server)return;mergeFleet(j.servers);S.containers=j.containers;
    const ks=new Set(S.containers.map(c=>c.server+'/'+c.name));[...S.picked].forEach(k=>ks.has(k)||S.picked.delete(k));renderLHead();
    if(S.sel&&S.sel.kind!=='pm2'){const c=S.containers.find(c=>c.server===S.sel.server&&c.name===S.sel.name);if(c){S.sel=c;renderHead()}}}catch(_){}}
async function liveTick(){if(S.mode==='pm2')return pm2Scan(true);S.liveN=(S.liveN||0)+1;
  await Promise.all([fetchStats(liveServers()),S.fserver&&S.liveN%2===0?scanQuiet(S.fserver):null]);if(S.view==='list'&&S.liveTimer){renderRows(true);updGauges()}}
function startLive(){stopLive();S.liveTimer=setInterval(liveTick,5000);renderRows();liveTick()}
function stopLive(){clearInterval(S.liveTimer);S.liveTimer=null}
$('#flive').checked=(()=>{try{return localStorage.getItem('adheera.live')!=='0'}catch(_){return true}})();
$('#flive').onchange=e=>{try{localStorage.setItem('adheera.live',e.target.checked?'1':'0')}catch(_){}if(e.target.checked){startLive();toast('Live stats on — refreshing every 5s','info',2500)}else{stopLive();renderRows()}};

// ---------- detail drawer ----------
function dirty(){return S.file&&edVal()!==null&&edVal()!==S.orig}
async function closeDetail(){if(!S.sel)return true;
  if(dirty()&&!await confirmBox('You have unsaved compose changes. Discard them?','Discard',true))return false;
  forceCloseDetail();return true}
function forceCloseDetail(){discardTmp();stopLogs();S.sel=null;S.file=null;S.cm=null;S.ta=null;$('#detail').classList.add('hidden');$('#scrim').classList.add('hidden');if(S.view==='list')renderRows()}
$('#scrim').onclick=()=>closeDetail();
async function select(c){
  if(S.sel&&!(S.sel.server===c.server&&S.sel.name===c.name)&&dirty()&&!await confirmBox('You have unsaved compose changes. Discard them?','Discard',true))return;
  discardTmp();stopLogs();S.sel=c;S.file=null;S.cm=null;S.ta=null;S.tab='overview';
  $('#detail').classList.remove('hidden');$('#scrim').classList.remove('hidden');renderRows();renderDetail();
  if(c.running&&!S.stats[c.server+'/'+c.name])fetchStats([c.server]).then(updGauges);
}
function renderDetail(){
  const c=S.sel,dis=c.files.length?'':'disabled title="not a docker compose container"';
  $('#detail').innerHTML=`<div class="dr-head"><div class="dr-ico ${c.running?'run':'stop'}">${ic('box',24)}</div><div class="grow" id="dh" style="min-width:0"></div>
      <button class="icon-btn" id="dclose" title="Close (Esc)">${ic('x',18)}</button></div>
    <div class="dr-actions">
      <button class="act" data-a="restart">${ic('restart',15)}<span>Restart</span></button>
      <button class="act danger" data-a="stop">${ic('stop',13)}<span>Stop</span></button>
      <button class="act" data-a="start">${ic('play',13)}<span>Start</span></button>
      <button class="act danger" id="crm" title="Delete this container">${ic('trash',14)}<span>Remove</span></button>
      <span class="vsep"></span>
      <button class="act accent" data-c="up" ${dis}>${ic('up',15)}<span>Compose up -d</span></button>
      <button class="act" data-c="pull" ${dis}>${ic('download',15)}<span>Pull &amp; up</span></button>
      <button class="act" id="crebuild" ${dis} title="Rebuild / recreate this service: up -d --build --force-recreate ${esc(c.service||'')}">${ic('restart',15)}<span>Rebuild…</span></button>
      <button class="act" data-c="ps" ${dis}>${ic('list',15)}<span>Compose ps</span></button>
      <span class="vsep"></span>
      <button class="act accent" id="cshell" ${c.running?'':'disabled title="container is not running"'}>${ic('term',15)}<span>Shell</span></button>
      <button class="act" id="cfiles" title="Browse files inside this container and download them">${ic('folder',15)}<span>Files</span></button>
    </div>
    <div class="dgauges" id="dg"></div>
    <pre id="out" class="term hidden"></pre>
    <nav class="tabs">${[['overview','info'],['compose','file'],['logs','logs'],['exec','term'],['inspect','code']].map(([t,i])=>`<a data-t="${t}" class="${t===S.tab?'on':''}">${ic(i,14)} ${t[0].toUpperCase()+t.slice(1)}</a>`).join('')}<i class="ink"></i></nav>
    <div id="tabbody"></div>`;
  renderHead();updGauges();
  $('#dclose').onclick=()=>closeDetail();
  $$('#detail [data-a]').forEach(b=>b.onclick=()=>doAction(b,b.dataset.a));
  $$('#detail [data-c]').forEach(b=>b.onclick=()=>doCompose(b,b.dataset.c));
  $('#cshell').onclick=()=>openTerm(c.server,{container:c.name});if(c.files.length)$('#crebuild').onclick=()=>rebuildDlg(c,$('#crebuild'));
  $('#crm').onclick=()=>removeC(c);$('#cfiles').onclick=()=>openFiles(c.server,null,{container:c.name,running:c.running});
  $$('#detail .tabs a').forEach(a=>a.onclick=async()=>{
    if(S.tab==='compose'&&a.dataset.t!=='compose'&&dirty()&&!await confirmBox('Leave the editor? Unsaved changes will be lost.','Leave',true))return;
    if(S.tab==='compose'&&a.dataset.t!=='compose'){discardTmp();S.file=null;S.cm=null;S.ta=null}
    stopLogs();S.tab=a.dataset.t;$$('#detail .tabs a').forEach(x=>x.classList.toggle('on',x===a));moveInk();renderTab()});
  requestAnimationFrame(moveInk);renderTab();
}
function moveInk(){const a=$('#detail .tabs a.on'),ink=$('#detail .ink');if(a&&ink){ink.style.left=a.offsetLeft+'px';ink.style.width=a.offsetWidth+'px'}}
function renderHead(){const c=S.sel,dh=$('#dh');if(!dh)return;const ss=shortStatus(c.status);
  dh.innerHTML=`<h2>${esc(c.name)}</h2><div class="dr-sub"><span class="spill ${c.running?'run':'stop'}"><i></i>${c.running?'RUNNING':'STOPPED'}</span>
    <span>${esc(ss.t)}</span><span>${ic('server',13)} ${esc(c.server)}</span>${c.project?`<span>${ic('box',13)} ${esc(c.project)}</span>`:''}</div>`;
  const ico=$('#detail .dr-ico');if(ico)ico.className='dr-ico '+(c.running?'run':'stop')}
function updGauges(){const c=S.sel,dg=$('#dg');if(!c||!dg)return;if(c.kind==='pm2')return updPGauges();
  const st=S.stats[c.server+'/'+c.name];
  if(!c.running){dg.innerHTML='';dg.style.display='none';return}dg.style.display='';
  const g=(l,v,suf,p)=>`<div class="g"><div class="l">${l}</div><div class="v">${v}<small>${suf}</small></div>${p!=null?`<div class="t"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div>`:''}</div>`;
  dg.innerHTML=st?g('CPU',st.cpu.toFixed(1),'%',st.cpu)+g('Memory',st.memp.toFixed(1),'%',st.memp)+g('Mem used',esc(st.mem.split('/')[0].trim()),'/ '+esc((st.mem.split('/')[1]||'').trim()))+g('Net I/O',esc(st.net.split('/')[0].trim()),'↓ '+esc((st.net.split('/')[1]||'').trim())+' ↑')
    :['CPU','Memory','Mem used','Net I/O'].map(l=>`<div class="g"><div class="l">${l}</div><div class="v"><span class="spin"></span></div></div>`).join('');
}
function out(html){const o=$('#out');o.classList.remove('hidden');o.innerHTML=html;o.scrollTop=o.scrollHeight}
async function doAction(btn,a){const c=S.sel;
  if(a!=='start'&&!await confirmBox(`<b>${a}</b> container <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>?`,a[0].toUpperCase()+a.slice(1),a==='stop'))return;
  await busy(btn,async()=>{try{const j=await api('/api/action',{server:c.server,name:c.name,action:a});
    out(`<span class="p">$ docker ${a} ${esc(c.name)}</span>\n${esc(j.output)}\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ failed':'✓ done'}</span>`);
    toast(`${esc(c.name)}: ${a} ${j.rc?'failed':'done'}`,j.rc?'bad':'ok')}catch(e){out(`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  await scan(c.server);delete S.stats[c.server+'/'+c.name];if(S.sel&&S.sel.running)fetchStats([c.server]).then(updGauges);updGauges()}
function removeC(c){
  modal(`<h3>${ic('alert',20)} Remove container</h3>
   <p>Delete <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>. This cannot be undone. The image and named volumes stay.</p>
   ${c.project?`<p class="dim">This container belongs to compose project <b>${esc(c.project)}</b>. Running <i>Compose up -d</i> later will create it again.</p>`:''}
   <div class="form">
    ${c.running?`<label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmf" style="width:auto!important"> It is <b>running</b>: force (stop + remove)</label>`:''}
    <label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmv" style="width:auto!important"> Also delete its anonymous volumes (<code>-v</code>)</label>
    <label>Type <code>${esc(c.name)}</code> to confirm</label><input id="rmn" autocomplete="off" spellcheck="false"></div>
   <div id="rmerr" class="err" style="margin-top:8px"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} Remove</button></div>`);
  const ok=()=>{$('#myes').disabled=!($('#rmn').value===c.name&&(!c.running||$('#rmf').checked))};
  $('#rmn').oninput=ok;if($('#rmf'))$('#rmf').onchange=ok;$('#rmn').focus();
  $('#rmn').onkeydown=e=>{if(e.key==='Enter'&&!$('#myes').disabled)$('#myes').click()};
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{const b=$('#myes');b.disabled=true;b.innerHTML='<span class="spin"></span> Removing…';
    const force=!!($('#rmf')&&$('#rmf').checked),volumes=$('#rmv').checked;
    try{const j=await api('/api/remove',{server:c.server,name:c.name,confirm:$('#rmn').value,force,volumes});
      if(j.rc){$('#rmerr').textContent=j.output||('failed (exit '+j.rc+')');b.disabled=false;b.innerHTML=ic('trash',14)+' Remove';return}
      closeModal();toast(`${esc(c.name)} removed from ${esc(c.server)}`,'ok');
      if(S.sel&&S.sel.server===c.server&&S.sel.name===c.name)closeDetail();await scan(c.server)}
    catch(e){$('#rmerr').textContent=e.message;b.disabled=false;b.innerHTML=ic('trash',14)+' Remove'}};
}
async function doCompose(btn,cmd){const c=S.sel;
  const label={up:'docker compose up -d',pull:'docker compose pull && up -d',ps:'docker compose ps'}[cmd];
  if(cmd!=='ps'&&!await confirmBox(`Run <code>${label}</code> for project <b>${esc(c.project)}</b> on <b>${esc(c.server)}</b>?<br><br><span class="dim">${esc(c.workdir)}<br>Only services whose config or image changed get recreated.</span>`,'Run'))return;
  const head=`<span class="p">$ ${label}</span>  <span class="ts">${esc(c.server)}:${esc(c.workdir)}</span>\n`;
  out(head+'<span class="spin"></span> running…');
  await busy(btn,async()=>{try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd});
      out(head+colorize(j.output||'(no output)')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
      if(cmd!=='ps')toast(`${esc(c.project)}: ${label} ${j.rc?'failed':'completed'}`,j.rc?'bad':'ok')}
    catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  if(cmd!=='ps')scan(c.server)}
// up -d with options (fresh container for one service, rebuild its image, …)
const RB=(()=>{try{return JSON.parse(localStorage.getItem('adheera.rebuild'))||{}}catch(_){return{}}})();
function rebuildDlg(c,btn){const o={service:true,build:true,recreate:true,nodeps:false,nocache:false,...RB},svc=c.service||'';
  const cmdOf=()=>{const s=o.service&&svc?' '+svc:'';return (o.nocache?`docker compose build --no-cache${s} && `:'')+`docker compose up -d${o.build?' --build':''}${o.recreate?' --force-recreate':''}${s&&o.nodeps?' --no-deps':''}${s}`};
  const opt=(k,l,d)=>`<label class="pk" style="margin-top:8px!important"><input type="checkbox" data-o="${k}" ${o[k]?'checked':''}><div><b>${l}</b><div class="small dim">${d}</div></div></label>`;
  modal(`<h3>${ic('restart',20)} Rebuild / recreate</h3>
   <p class="small mut" style="margin:0 0 6px">Project <b>${esc(c.project)}</b> on <b>${esc(c.server)}</b> · <span class="mono">${esc(c.workdir)}</span></p>
   <div class="seg" id="rbs" style="margin:6px 0 4px"><button data-s="1" class="${o.service?'on':''}" ${svc?'':'disabled'}>Only ${esc(svc||'this service')}</button><button data-s="0" class="${o.service?'':'on'}">Whole project</button></div>
   ${opt('build','Build the image','<code>--build</code>: rebuild from the Dockerfile first (no effect for services that only use an image)')}
   ${opt('recreate','Fresh container','<code>--force-recreate</code>: replace the container even if nothing changed')}
   <div id="rbnd">${opt('nodeps','Leave dependencies alone','<code>--no-deps</code>: don\'t start or touch the services this one depends on')}</div>
   ${opt('nocache','Build without cache','<code>build --no-cache</code> first: slower, but every step of the Dockerfile runs again')}
   <pre class="term" id="rbcmd" style="margin-top:12px;white-space:pre-wrap"></pre>
   <div class="row end"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="rbgo">${ic('play',13)} Run</button></div>`);
  const upd=()=>{$('#rbcmd').textContent='$ '+cmdOf();$('#rbnd').style.display=o.service&&svc?'':'none';
    $$('#rbs button').forEach(b=>b.classList.toggle('on',(b.dataset.s==='1')===o.service))};upd();
  $('#rbs').onclick=e=>{const b=e.target.closest('[data-s]');if(!b||b.disabled)return;o.service=b.dataset.s==='1';upd()};
  $$('#mbox [data-o]').forEach(i=>i.onchange=()=>{o[i.dataset.o]=i.checked;upd()});
  $('#mno').onclick=closeModal;
  $('#rbgo').onclick=async()=>{closeModal();Object.assign(RB,o);try{localStorage.setItem('adheera.rebuild',JSON.stringify(RB))}catch(_){}
    const label=cmdOf(),head=`<span class="p">$ ${esc(label)}</span>  <span class="ts">${esc(c.server)}:${esc(c.workdir)}</span>\n`;
    out(head+'<span class="spin"></span> running… (a build can take a few minutes)');
    await busy(btn,async()=>{try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd:'rebuild',opts:o});
        out(head+colorize(j.output||'(no output)')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
        toast(`${esc(o.service&&svc?svc:c.project)}: ${j.rc?'rebuild failed':'rebuilt'}`,j.rc?'bad':'ok')}
      catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
    scan(c.server)}}
function colorize(t){return t.split('\n').map(l=>{const e=esc(l);
  if(/\b(error|fatal|panic|exception|failed|refused|denied)\b/i.test(l))return`<span class="e">${e}</span>`;
  if(/\b(warn|warning|deprecated)\b/i.test(l))return`<span class="w">${e}</span>`;
  return e.replace(/^(\d{4}-\d\d-\d\d[T ][\d:.,]+Z?)/,'<span class="ts">$1</span>')}).join('\n')}

function renderTab(){({overview,compose,logs,exec,inspect})[S.tab]($('#tabbody'),S.sel)}
function overview(b,c){
  const ssh=c.workdir?`ssh -t ${c.server} "cd '${c.workdir}' && exec \\$SHELL -l"`:`ssh ${c.server}`;
  const ports=portsOf(c.ports);
  const cp=v=>`<span class="copy" data-copy="${esc(v)}" title="copy">${ic('copy',13)}</span>`;
  b.innerHTML=`<div class="kv">
   <div>Image</div><div><code>${esc(c.image)}</code>${cp(c.image)}</div>
   <div>Status</div><div>${esc(c.status)}</div>
   <div>Ports</div><div class="ports">${ports.length?ports.map(p=>`<span class="port">${p}</span>`).join(''):`<span class="dim">${esc(c.ports||'none')}</span>`}</div>
   ${c.files.length?`<div>Project</div><div><b>${esc(c.project)}</b> <span class="dim">· service</span> ${esc(c.service)}</div>
   <div>Directory</div><div><code>${esc(c.workdir)}</code>${cp(c.workdir)}</div>
   <div>Compose file</div><div>${c.files.map(f=>`<code>${esc(f)}</code>${cp(f)}`).join('<br>')}</div>`
   :`<div>Compose</div><div class="dim">Not started by docker compose (plain docker run / Portainer) — no compose file to edit.</div>`}
   <div>Terminal</div><div><code>${esc(ssh)}</code>${cp(ssh)}</div>
  </div>
  ${c.files.length?`<div class="row"><button class="btn primary" id="goedit">${ic('edit',15)} Edit compose file</button><button class="btn" id="golog">${ic('logs',15)} View logs</button></div>`:''}`;
  b.querySelectorAll('[data-copy]').forEach(x=>x.onclick=()=>{navigator.clipboard?.writeText(x.dataset.copy).then(()=>toast('Copied to clipboard','ok',1500),()=>toast('Copy failed','bad'))});
  $('#goedit')&&($('#goedit').onclick=()=>$('#detail [data-t=compose]').click());
  $('#golog')&&($('#golog').onclick=()=>$('#detail [data-t=logs]').click());
}
// --- compose editor ---
function edVal(){return S.cm?S.cm.getValue():S.ta?S.ta.value:null}
function discardTmp(){if(S.tmp&&S.sel){raw('/api/discard',{server:S.sel.server,tmp:S.tmp}).catch(()=>{});S.tmp=null}}
function compose(b,c){
  if(!c.files.length){b.innerHTML='<div class="note warn">This container was not started with docker compose, so there is no compose file to edit.</div>';return}
  S.file=S.file||c.files[0];
  b.innerHTML=`<div class="row"><select id="fsel" style="max-width:100%;flex:1;font-family:var(--mono);font-size:12px">${c.files.map(f=>`<option ${f===S.file?'selected':''}>${esc(f)}</option>`).join('')}</select>
    <button class="btn" id="freload">${ic('restart',14)} Reload</button><button class="btn primary" id="freview" disabled>${ic('check',14)} Review &amp; save</button></div>
    <div id="fnote" class="dim small"></div>
    <div id="editor"><div class="sk" style="flex:1;min-height:360px"></div></div><div id="review" class="hidden" style="display:flex;flex-direction:column;gap:12px"></div>`;
  $('#fsel').onchange=async e=>{if(dirty()&&!await confirmBox('Discard unsaved changes?','Discard',true)){e.target.value=S.file;return}S.file=e.target.value;loadFile()};
  $('#freload').onclick=async()=>{if(dirty()&&!await confirmBox('Discard unsaved changes and reload from the server?','Reload',true))return;loadFile()};
  $('#freview').onclick=e=>review(e.currentTarget);
  loadFile();
}
async function loadFile(){const c=S.sel;discardTmp();S.cm=null;S.ta=null;
  $('#editor').innerHTML='<div class="sk" style="flex:1;min-height:360px"></div>';$('#review').classList.add('hidden');$('#editor').classList.remove('hidden');
  try{const j=await api('/api/file',{server:c.server,name:c.name,path:S.file});S.orig=j.content;S.sha=j.sha;
    $('#fnote').innerHTML=(j.elevated?`${ic('lock',12)} opened with sudo · `:'')+'<kbd>Ctrl</kbd> <kbd>S</kbd> to review · <kbd>Ctrl</kbd> <kbd>F</kbd> find · a backup is kept on every save';
    $('#editor').innerHTML='';
    if(window.CodeMirror){S.cm=CodeMirror($('#editor'),{value:j.content,mode:'yaml',theme:'material-darker',lineNumbers:true,indentUnit:2,tabSize:2,
      extraKeys:{Tab:cm=>cm.replaceSelection('  '),'Ctrl-S':()=>$('#freview').click(),'Cmd-S':()=>$('#freview').click()}});setTimeout(()=>S.cm&&S.cm.refresh(),20)}
    else{S.ta=document.createElement('textarea');S.ta.spellcheck=false;S.ta.value=j.content;$('#editor').appendChild(S.ta);
      S.ta.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();$('#freview').click()}}}
    $('#freview').disabled=false;
  }catch(e){$('#editor').innerHTML=`<div class="note bad" style="flex:1">${esc(e.message)}</div>`}}
function diffHtml(d){return d.split('\n').map(l=>`<span class="${l.startsWith('+++')||l.startsWith('---')||l.startsWith('@@')?'h':l.startsWith('+')?'a':l.startsWith('-')?'d':''}">${esc(l)}</span>`).join('\n')}
async function review(btn){const c=S.sel,content=edVal();discardTmp();
  await busy(btn,async()=>{let j;try{j=await api('/api/validate',{server:c.server,name:c.name,path:S.file,content,orig:S.orig})}
    catch(e){toast(esc(e.message),'bad');return}
    if(!j.diff){toast('No changes to save','info',2000);return}
    S.tmp=j.tmp;
    $('#editor').classList.add('hidden');const r=$('#review');r.classList.remove('hidden');
    r.innerHTML=`<div class="note ${j.valid?'good':'bad'}">${j.valid?`${ic('check',15)} <b>Valid compose file</b> <span class="mut">— checked with docker compose config on ${esc(c.server)}</span>`:`${ic('alert',15)} <b>docker compose says this file is invalid</b>`}</div>
      ${j.output.trim()?`<pre class="term">${colorize(j.output.trim())}</pre>`:''}
      <div class="mut small" style="font-weight:600;letter-spacing:1px">CHANGES</div><pre class="term chrome diff">${diffHtml(j.diff)}</pre>
      ${j.valid?'':'<label class="toggle"><input type="checkbox" id="anyway"><span></span>Save anyway</label>'}
      <div class="row end"><button class="btn ghost" id="back">${ic('back',14)} Back to editor</button><button class="btn primary" id="dosave" ${j.valid?'':'disabled'}>${ic('check',15)} Save to server</button></div>`;
    $('#anyway')&&($('#anyway').onchange=e=>$('#dosave').disabled=!e.target.checked);
    $('#back').onclick=()=>{discardTmp();r.classList.add('hidden');$('#editor').classList.remove('hidden');S.cm&&S.cm.refresh()};
    $('#dosave').onclick=e=>save(e.currentTarget,content);
  })}
async function save(btn,content){const c=S.sel;
  await busy(btn,async()=>{try{const j=await api('/api/save',{server:c.server,name:c.name,path:S.file,tmp:S.tmp,sha:S.sha});
      S.tmp=null;S.orig=content;S.sha=j.sha;toast('Compose file saved','ok');
      $('#review').innerHTML=`<div class="note good">${ic('check',15)} <b>Saved</b> <code>${esc(c.server)}:${esc(S.file)}</code>${j.elevated?' <span class="mut">(with sudo)</span>':''}<br><span class="mut small">Backup: <code>${esc(j.backup)}</code></span></div>
        <div class="note warn">Changes go live only when containers are recreated.</div>
        <div class="row"><button class="btn primary" id="apply">${ic('up',15)} Apply now · compose up -d</button><button class="btn ghost" id="back2">Continue editing</button></div>`;
      $('#apply').onclick=e=>doCompose(e.currentTarget,'up');
      $('#back2').onclick=()=>{$('#review').classList.add('hidden');$('#editor').classList.remove('hidden');S.cm&&S.cm.refresh()};
    }catch(e){toast(esc(e.message),'bad',7000);$('#review').insertAdjacentHTML('afterbegin',`<div class="note bad">${esc(e.message)}</div>`)}})}
// --- logs ---
function stopLogs(){clearInterval(S.logTimer);S.logTimer=null}
function logs(b,c){
  b.innerHTML=`<div class="row"><select id="ltail"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option><option value="5000">Last 5000</option></select>
   <div class="search" style="min-width:160px"><span>${ic('search',14)}</span><input id="lgrep" placeholder="Filter lines…"></div>
   <label class="toggle"><input type="checkbox" id="lauto"><span></span>Follow</label><button class="btn" id="lref">${ic('restart',14)}</button></div>
   <pre id="logs" class="term chrome" style="flex:1;min-height:340px"><span class="spin"></span></pre>`;
  let text='';
  const show=()=>{const g=$('#lgrep')?.value.toLowerCase(),el=$('#logs');if(!el)return;const atBottom=el.scrollHeight-el.scrollTop-el.clientHeight<60;
    const lines=g?text.split('\n').filter(l=>l.toLowerCase().includes(g)).join('\n'):text;el.innerHTML=colorHL(lines,$('#lgrep').value);
    if(atBottom||!el.dataset.init){el.scrollTop=el.scrollHeight;el.dataset.init=1}};
  const load=async()=>{try{const j=await api('/api/logs',{server:c.server,name:c.name,tail:$('#ltail').value});text=j.output||'(no logs)';show()}catch(e){text='ERROR: '+e.message;show()}};
  $('#lref').onclick=load;$('#ltail').onchange=load;$('#lgrep').oninput=show;
  $('#lauto').onchange=e=>{stopLogs();if(e.target.checked){S.logTimer=setInterval(load,3000);load()}};
  load();
}
// --- exec ---
function exec(b,c){
  b.innerHTML=`<div class="dim small">Runs a one-off command inside the container (non-interactive). For a full shell use <code>adheera sh ${esc(c.name)}</code> in a terminal.</div>
   <div class="search"><span class="p mono" style="color:#9d8bff">$</span><input id="xcmd" placeholder="env | sort      ls -la /app      cat /etc/hosts"><button class="btn primary" id="xrun" style="margin:4px -8px 4px 0;padding:6px 12px">${ic('play',12)} Run</button></div>
   <pre id="xout" class="term chrome" style="flex:1;min-height:260px"><span class="ts">output appears here</span></pre>`;
  const hist=[];
  const go=()=>busy($('#xrun'),async()=>{const cmd=$('#xcmd').value.trim();if(!cmd)return;
    try{const j=await api('/api/exec',{server:c.server,name:c.name,cmd});hist.push(`<span class="p">$ ${esc(cmd)}</span>\n${colorize(j.output)}${j.rc?`\n<span class="e">✗ exit ${j.rc}</span>`:''}`)}
    catch(e){hist.push(`<span class="p">$ ${esc(cmd)}</span>\n<span class="e">${esc(e.message)}</span>`)}
    $('#xout').innerHTML=hist.join('\n\n');$('#xout').scrollTop=1e9;$('#xcmd').select()});
  $('#xrun').onclick=go;$('#xcmd').onkeydown=e=>{if(e.key==='Enter')go()};$('#xcmd').focus();
}
// --- inspect ---
async function inspect(b,c){b.innerHTML='<pre id="ins" class="term" style="flex:1"><span class="spin"></span></pre>';
  try{const j=await api('/api/inspect',{server:c.server,name:c.name});
    $('#ins').innerHTML=esc(j.output).replace(/(&quot;[^&]*?&quot;)(\s*:)/g,'<span class="p">$1</span>$2').replace(/:\s(&quot;.*?&quot;)/g,': <span class="ok">$1</span>')}
  catch(e){$('#ins').textContent=e.message}}

// ---------- command palette ----------
function openPal(){$('#pal').classList.remove('hidden');$('#palq').value='';S.palI=0;palRender();$('#palq').focus();setTimeout(()=>$('#palq').focus(),20);
  if(!S.idx||Date.now()-S.idx.t>90000){S.palLoading=true;palRender();ensureIndex(false).then(()=>{S.palLoading=false;if(!$('#pal').classList.contains('hidden'))palRender()}).catch(()=>{S.palLoading=false;palRender()})}}
function closePal(){$('#pal').classList.add('hidden')}
function palRender(){
  const raw=$('#palq').value.trim(),q=raw.toLowerCase().split(/\s+/).filter(Boolean),hit=s=>q.every(w=>s.toLowerCase().includes(w));
  const port=/^:?\d{2,5}$/.test(raw)?raw.replace(':',''):null;
  const I=S.idx||{containers:S.containers,pm2:[],pages:{docker:[],pm2:[]},servers:S.fleet};
  const pageOf=n=>I.pages.pm2.includes(n)?'pm2':I.pages.docker.includes(n)?'docker':null;
  const items=[];
  (I.servers||[]).filter(s=>pageOf(s.name)&&hit(s.name+' '+(s.host||''))).forEach(s=>items.push({k:'s',s,label:s.name,sub:(s.host||'')+' · '+PGT[pageOf(s.name)]+' page',icon:'server'}));
  const cm=port?I.containers.filter(c=>new RegExp(`:${port}->|->${port}/`).test(c.ports)):I.containers.filter(c=>hit(c.name+' '+c.server+' '+c.image+' '+c.project+' '+c.ports));
  cm.slice(0,60).forEach(c=>{const pp=port?(portsOf(c.ports).find(x=>x.includes(port))||''):'';items.push({k:'c',c,label:c.name,sub:(pp?pp+' · ':'')+c.server+' · '+(c.project||'standalone')+' · '+c.image,icon:'box'})});
  if(!port)(I.pm2||[]).filter(p=>hit(p.name+' '+p.server+' '+p.user+' '+p.script+' '+p.cwd)).slice(0,40).forEach(p=>items.push({k:'p',p,label:p.name,sub:`${p.server} · user ${p.user} · ${p.status} · ${p.script}`,icon:'bolt'}));
  S.palItems=items.slice(0,80);S.palI=Math.min(S.palI,Math.max(0,S.palItems.length-1));
  const col=it=>it.k==='s'?'#9d8bff':it.k==='c'?(it.c.running?'var(--ok)':'var(--bad)'):(it.p.status==='online'?'var(--ok)':'var(--bad)');
  $('#palres').innerHTML=(S.palLoading?`<div class="palnote"><span class="spin"></span> indexing all servers…</div>`:'')+(port?`<div class="palnote">${ic('search',13)} containers publishing port <b>${esc(port)}</b></div>`:'')+
    S.palItems.map((it,i)=>`<div class="pi ${i===S.palI?'on':''}" data-i="${i}"><div class="pic" style="color:${col(it)}">${ic(it.icon,15)}</div>
    <div style="min-width:0;flex:1"><b>${esc(it.label)}</b><div class="sub" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(it.sub)}</div></div><span class="dim small">${{s:'server',c:'container',p:'pm2'}[it.k]}</span></div>`).join('')
    ||(S.palLoading?'':`<div class="empty" style="padding:30px">No matches</div>`);
  $('#palres .pi.on')?.scrollIntoView({block:'nearest'});
}
function setPage(pg){if(S.page!==pg){S.page=pg;try{localStorage.setItem('adheera.page',pg)}catch(_){}S.layout=null}renderPTabs();if(S.idx)S.fleet=S.idx.servers}
async function palGo(i){const it=S.palItems[i];if(!it)return;closePal();if(!await closeDetail())return;
  if(it.k==='s'){const I=S.idx;setPage(I&&I.pages.pm2.includes(it.s.name)?'pm2':'docker');
    if(S.page==='docker'&&it.s.state==='need_password'&&!it.s.unlocked&&!await askSudo(it.s.name))return;wtOpen(it.s.name,S.page)}
  else if(it.k==='c'){setPage('docker');wtOpen(it.c.server,'docker',true,{c:it.c.name})}
  else{setPage('pm2');wtOpen(it.p.server,'pm2',true,{pu:it.p.user,pn:it.p.name})}}
$('#palq').oninput=()=>{S.palI=0;palRender()};
$('#palq').onkeydown=e=>{if(e.key==='ArrowDown'){e.preventDefault();S.palI=Math.min(S.palI+1,S.palItems.length-1);palRender()}
  else if(e.key==='ArrowUp'){e.preventDefault();S.palI=Math.max(S.palI-1,0);palRender()}else if(e.key==='Enter')palGo(S.palI)};
$('#palres').onclick=e=>{const p=e.target.closest('.pi');if(p)palGo(+p.dataset.i)};
$('#pal').onclick=e=>{if(e.target.id==='pal')closePal()};
$('#openpal').onclick=openPal;

document.addEventListener('keydown',e=>{
  if(document.activeElement&&document.activeElement.closest&&document.activeElement.closest('#termp'))return;
  const typing=/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)||document.activeElement.closest?.('.CodeMirror');
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('#pal').classList.contains('hidden')?openPal():closePal();return}
  if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.key.toLowerCase()==='d'){e.preventDefault();if(EMBED){try{parent.wtDupFrame(window)}catch(_){}}else if(WT.cur)wtDup(WT.cur);else toast('Open a server tab first, then Ctrl+Shift+D duplicates it','info');return}
  if(e.key==='Escape'&&!e.defaultPrevented){   // (an editor's find bar handles its own Esc)
    if(!$('#modal2').classList.contains('hidden')){$('#d2no')?.click();return}
    if(!$('#modal').classList.contains('hidden')){$('#mno')?.click();return}
    if(!$('#pal').classList.contains('hidden')){closePal();return}
    if(S.sel&&!document.activeElement.closest?.('.CodeMirror')){closeDetail();return}}
});
window.addEventListener('resize',moveInk);
window.addEventListener('beforeunload',e=>{if(dirty()||edDirty()||(!EMBED&&WT.tabs.some(t=>{try{const w=t.frame&&t.frame.contentWindow;return w&&(w.dirty()||w.edDirty())}catch(_){return false}}))){e.preventDefault();e.returnValue=''}});
//K8S_JS
if(EMBED&&new URLSearchParams(location.search).get('page')==='k8s'){document.body.classList.add('embed');      // a cluster tab
  const cid=new URLSearchParams(location.search).get('server');S.page='k8s';
  openTerm=(...a)=>parent.openTerm(...a);goHome=async()=>{if(await k8CloseD())parent.wtCloseFrame(window)};
  window.wtActive=on=>{if(!on)kStop();else if(K.cid){kStart();k8Load(true)}};
  (async()=>{setView('k8s');try{const j=await api('/api/k8s_clusters');Object.assign(K,{clusters:j.clusters,kubectl:j.kubectl,helm:j.helm,known:j.known})}catch(e){toast(esc(e.message),'bad')}
    if(!K.clusters.some(c=>c.id===cid)){$('#k8v').innerHTML=`<div class="k8home"><div class="note warn">This cluster is not in your kubeconfig / Adheera any more.</div></div>`;return}
    k8Open(cid)})()}
else if(EMBED){document.body.classList.add('embed');const P=new URLSearchParams(location.search),srv=P.get('server');
  S.page=P.get('page')==='pm2'?'pm2':'docker';
  openTerm=(...a)=>parent.openTerm(...a);           // one terminal panel for all tabs, in the main window
  goHome=async()=>{if(await closeDetail())parent.wtCloseFrame(window)};
  const os=openServer;openServer=(n,t)=>{os(n,t);try{parent.wtLabel(window,n,S.page)}catch(_){}};
  window.wtGoto=g=>{if(g.pu){S.pendingP={user:g.pu,name:g.pn};if(S.mode==='pm2'){const p=pm2Procs().find(x=>x.user===g.pu&&x.name===g.pn);if(p){S.pendingP=null;pselect(p)}else pm2Scan()}}
    if(g.c)scan(srv).then(()=>{const x=S.containers.find(y=>y.server===srv&&y.name===g.c);if(x&&(!S.sel||S.sel.name!==x.name))select(x)})};
  window.wtActive=on=>{if(!on)stopLive();else if(S.view==='list'&&$('#flive').checked&&!S.liveTimer)startLive()};
  (async()=>{const ld=pg=>api('/api/servers',{page:pg,only:srv});
    try{const j=await ld(S.page);if(!j.servers.some(x=>x.name===srv)){const e=(await ld(S.page==='pm2'?'docker':'pm2')).servers.find(x=>x.name===srv);if(e)j.servers.push(e)}
      if(P.get('pu'))S.pendingP={user:P.get('pu'),name:P.get('pn')};
      applyPage(j);openServer(srv);if(P.get('c'))wtGoto({c:P.get('c')})}catch(e){toast(esc(e.message),'bad')}})();
}else{loadHome().then(()=>wtRender());wtRestore()}
</script></body></html>"""

import sys as _sys
from adheera import k8s as K8S, k8s_web as _k8w          # Kubernetes page (Lens-like)
K8S.init(_sys.modules[__name__])
ROUTES.update(K8S.ROUTES)
HTML = HTML.replace("/*K8S_CSS*/", _k8w.K8S_CSS).replace("//K8S_JS", _k8w.K8S_JS)


def _icon_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
    return p if os.path.exists(p) else None


def _find_chromium():
    """A Chrome / Edge / Chromium / Brave binary, for its chromeless --app window."""
    import shutil, sys
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
              "microsoft-edge-stable", "brave-browser", "msedge", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    cands = []
    if IS_WIN:
        for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    elif sys.platform == "darwin":
        cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    return next((c for c in cands if c and os.path.exists(c)), None)


def open_window(url):
    """Show the dashboard in its own application window and block until it is closed.
    Returns False if no window could be shown (caller falls back to the normal browser)."""
    import sys
    try:
        import webview                       # pywebview: native window (WebKitGTK / WebKit / Edge WebView2)
    except Exception:
        webview = None
    if webview is not None:
        try:
            if sys.platform.startswith("linux"):
                try:                         # so the taskbar matches adheera.desktop (StartupWMClass=adheera)
                    import gi
                    from gi.repository import GLib
                    GLib.set_prgname("adheera"); GLib.set_application_name("Adheera")
                except Exception:
                    pass
            for k, v in (("ALLOW_DOWNLOADS", True), ("OPEN_EXTERNAL_LINKS_IN_BROWSER", True)):
                try:
                    webview.settings[k] = v
                except Exception:
                    pass
            webview.create_window("Adheera", url, width=1440, height=920, min_size=(960, 620), text_select=True,
                                  background_color="#0b0d18")
            kw = {"private_mode": False, "storage_path": os.path.join(CONF, "webview")}
            if _icon_path():
                kw["icon"] = _icon_path()
            if IS_WIN:
                kw["gui"] = "edgechromium"
            try:
                webview.start(**kw)
            except TypeError:                # older pywebview without some options
                webview.start()
            return True
        except Exception as e:
            print(f"adheera-ui: native window not available ({e}); trying a browser app window", flush=True)
    exe = _find_chromium()
    if exe:
        prof = os.path.join(CONF, "appwindow")   # own profile, so the process lives exactly as long as the window
        t0 = time.time()
        try:
            subprocess.run([exe, f"--app={url}", f"--user-data-dir={prof}", "--class=adheera", "--window-size=1440,920",
                            "--no-first-run", "--no-default-browser-check"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        if time.time() - t0 < 3:                 # browser handed the window to another process: keep serving
            print("adheera-ui: the app window runs in your browser; press Ctrl+C here to stop Adheera", flush=True)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
        return True
    return False


def main():
    import sys
    args = sys.argv[1:]
    if args[:1] in (["-V"], ["--version"]):
        print("adheera-ui", __import__("adheera").__version__); return
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__.strip()); return
    mode = "window"
    if "--browser" in args or os.environ.get("ADHEERA_BROWSER"):
        mode = "browser"
    if "--server" in args or os.environ.get("ADHEERA_NO_BROWSER"):
        mode = "server"
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        try:                       # already running (e.g. opened again from the app menu)? just show it
            import urllib.request
            if re.search(rb"adheera|dctl", urllib.request.urlopen(url, timeout=3).read(4096), re.I):
                print(f"Adheera is already running at {url}", flush=True)
                if mode == "window" and not open_window(url):
                    webbrowser.open(url)
                elif mode == "browser":
                    webbrowser.open(url)
                return
        except Exception:
            pass
        raise SystemExit(f"adheera-ui: cannot listen on 127.0.0.1:{PORT} ({e.strerror}). "
                         f"Another program uses this port. Start on another one with ADHEERA_PORT=9000 adheera-ui")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not IS_WIN:
        threading.Thread(target=_keeper, daemon=True).start()

        def _term(*_):             # `kill` / logout: clean up like Ctrl+C (close tunnels and kept connections)
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, _term)
    print(f"Adheera running at {url}", flush=True)
    try:
        if mode == "window":
            if open_window(url):
                return             # window closed -> quit
            print("adheera-ui: no app window available, opening your browser", flush=True)
            mode = "browser"
        if mode == "browser":
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        print("Press Ctrl+C to stop.", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        for k in list(KEEP):         # kept connections live only while Adheera runs
            ssh_close(k)
        tunnels_close()


if __name__ == "__main__":
    main()
