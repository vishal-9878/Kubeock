"""Web terminal: a WebSocket bridged to a pty running ssh -tt."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
if os.name != "nt":
    import fcntl, pty, termios
from .core import INFO, dk, q, ssh_argv, target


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
