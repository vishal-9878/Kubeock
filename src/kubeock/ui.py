"""kubeock-ui - local web UI to manage Docker, PM2 and Kubernetes on many servers over SSH.

Runs on YOUR machine only. Servers need nothing new (just ssh + docker / pm2 / kubectl).
Handles servers where docker / compose files need sudo (with or without password).
sudo passwords are kept only in this process's memory, never written to disk.

    kubeock-ui              -> opens Kubeock in its own window
    kubeock-ui --browser    -> use your web browser instead
    kubeock-ui --server     -> no window; open http://127.0.0.1:8765 yourself (or set KUBEOCK_NO_BROWSER=1)
    KUBEOCK_PORT=9000 kubeock-ui
Servers: ~/.config/kubeock/servers (one ssh host per line), else all Host entries of ~/.ssh/config.

The code lives in modules: core (ssh, sudo, settings), servers (pages, groups), docker, pm2, files, transfer,
tunnels, access (protect, app lock), services (systemd), databases, tools, terminal, k8s, and server (HTTP + app
window). The web page is in web/.
"""
from kubeock.server import main

if __name__ == "__main__":
    main()
