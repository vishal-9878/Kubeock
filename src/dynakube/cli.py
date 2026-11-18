"""`dynakube` command: runs the bundled Bash CLI (dynakube.sh)."""
import os
import shutil
import sys

from dynakube import __version__


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-V", "--version"):
        print("dynakube", __version__)
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("web", "gui", "ui"):
        from dynakube.ui import main as ui_main
        sys.argv = [sys.argv[0]]
        return ui_main()
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dynakube.sh")
    bash = shutil.which("bash")
    if os.name == "nt" or not bash:
        sys.exit("dynakube: the terminal CLI needs bash (Linux, macOS or WSL).\n"
                 "On Windows use the web UI instead:  dynakube-ui")
    env = dict(os.environ, DYNAKUBE_PY=sys.executable)
    os.execve(bash, [bash, script] + sys.argv[1:], env)


if __name__ == "__main__":
    main()
