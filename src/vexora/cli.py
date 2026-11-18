"""`vexora` command: runs the bundled Bash CLI (vexora.sh)."""
import os
import shutil
import sys

from vexora import __version__


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-V", "--version"):
        print("vexora", __version__)
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("web", "gui", "ui"):
        from vexora.ui import main as ui_main
        sys.argv = [sys.argv[0]]
        return ui_main()
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vexora.sh")
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        sys.exit("vexora: the terminal CLI needs bash (Linux, macOS or WSL).\n"
                 "On Windows use the web UI instead:  vexora-ui")
    env = dict(os.environ, VEXORA_PY=sys.executable)
    os.execve(bash, [bash, script] + sys.argv[1:], env)


if __name__ == "__main__":
    main()
