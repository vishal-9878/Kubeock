"""`kubeock` command: runs the bundled Bash CLI (kubeock.sh)."""
import os
import shutil
import sys

from kubeock import __version__


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-V", "--version"):
        print("kubeock", __version__)
        return
    if len(sys.argv) > 1 and sys.argv[1] == "mcp":       # stdio MCP server for AI clients (Claude Code...)
        from kubeock.mcpsrv import main as mcp_main
        return mcp_main()
    if len(sys.argv) > 1 and sys.argv[1] in ("web", "gui", "ui"):
        from kubeock.ui import main as ui_main
        sys.argv = [sys.argv[0]]
        return ui_main()
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kubeock.sh")
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        sys.exit("kubeock: the terminal CLI needs bash (Linux, macOS or WSL).\n"
                 "On Windows use the web UI instead:  kubeock-ui")
    env = dict(os.environ, KUBEOCK_PY=sys.executable)
    os.execve(bash, [bash, script] + sys.argv[1:], env)


if __name__ == "__main__":
    main()
