"""MySQL / MariaDB: databases, export / import, backups, read-only SQL runner."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (Danger, INFO, RemoteError, danger_check, dk, guard, need_docker_root, q, run, servers, srun)
from .files import _upname


# ---- MySQL / MariaDB: list databases, export to a .sql.gz on the server, import a .sql / .sql.gz ----
# Database passwords stay in memory only and reach mysql through stdin + MYSQL_PWD, never on a command line.
DB_CREDS = {}     # (server, inst) -> {"user", "pw", "host", "port", "sudo"}
DB_JOBS = {}      # export job id -> (server, partial file path) for progress
DB_DIR = "vexora-db-backups"            # in the ssh user's home on the server
# backups made before the renames (~/adheera-db-backups, ~/dctl-db-backups) move to the new folder the first time a server is opened
DB_MIG = "".join(f'[ -d "$HOME/{o}-db-backups" ] && [ ! -L "$HOME/{o}-db-backups" ] && [ ! -e "$HOME/{DB_DIR}" ] && mv "$HOME/{o}-db-backups" "$HOME/{DB_DIR}" 2>/dev/null; '
                 for o in ("dynakube", "adheera", "dctl"))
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
