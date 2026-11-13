"""`adheera` command: runs the bundled Bash CLI (adheera.sh)."""
import os
import shutil
import sys

from adheera import __version__


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-V", "--version"):
        print("adheera", __version__)
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("web", "gui", "ui"):
        from adheera.ui import main as ui_main
        sys.argv = [sys.argv[0]]
        return ui_main()
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "adheera.sh")
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        sys.exit("adheera: the terminal CLI needs bash (Linux, macOS or WSL).\n"
                 "On Windows use the web UI instead:  adheera-ui")
    env = dict(os.environ, ADHEERA_PY=sys.executable)
    os.execve(bash, [bash, script] + sys.argv[1:], env)


if __name__ == "__main__":
    main()
