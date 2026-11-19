<p align="center"><img src="docs/logo.png" width="132" alt="Vexora logo"></p>

<h1 align="center">Vexora</h1>

<p align="center"><b>One desktop app for Docker, PM2 and Kubernetes on all your servers — agentless, only SSH.</b></p>

<p align="center">
  <a href="https://github.com/vishal-9878/vexora/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/vishal-9878/vexora?color=4b3be6&label=release"></a>
  <img alt="Platforms" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-3f7cf7">
  <img alt="Python" src="https://img.shields.io/badge/python-3.8%2B-1ea7ff">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-4b3be6"></a>
</p>

<p align="center"><img src="docs/screenshots/dashboard.png" alt="Vexora dashboard: servers, containers, clusters and PM2 at a glance" width="900"></p>

Vexora runs on *your* machine. The servers need nothing new: no agent, no daemon, no open ports, no package to install. If you can `ssh` into a server and it has Docker, PM2 or Kubernetes, Vexora can manage it.

> **Formerly Adheera (and before that dctl).** Updating keeps everything — servers, groups, settings, tabs and shortcuts move to `~/.config/vexora` on the first start, and the old commands and environment variables still work. See [Coming from Adheera or dctl](#coming-from-adheera-or-dctl).

## Highlights

| | |
|---|---|
| **Docker** | Containers of every server in one place, compose editing with validation and diff, logs, exec, files, images / volumes / networks |
| **PM2** | Every PM2 daemon of every Linux user, restarts, logs of many processes together |
| **Kubernetes** | Lens-like cluster view: workloads, pods, logs, shells, node shells, files in pods, Helm, port forwards, several namespaces at once |
| **Servers** | Groups and nested subgroups, tags, protected servers, server tabs, a web terminal with split view, file browser, server-to-server copy, tunnels |
| **Databases & tools** | MySQL / MariaDB export / import and a read-only SQL runner, disk cleanup, systemd services, run a command on many servers |
| **Dashboard** | Everything at a glance: trends, CPU / RAM / disk across servers, busiest servers, recent actions, alerts |
| **Safe by default** | Listens on 127.0.0.1 only, passwords kept in memory only, typed confirmation for destructive actions, optional PIN lock |

It is a good fit when:

- you look after many servers but are not allowed to install tools on them;
- you log in as a normal user and use `sudo` only when needed;
- PM2 processes run as different Linux users (root, app users), and you can only log in as yourself;
- some servers have restrictive sudoers rules, for example shells are not allowed through sudo.

Vexora is a **desktop app** with its own window (Linux, macOS, Windows), plus a Bash CLI (`vexora`). It is written in Python using only the standard library, and shows its interface in a native window through [pywebview](https://pywebview.flowrl.com/).

<table>
<tr><td><img src="docs/screenshots/kubernetes.png" alt="Kubernetes clusters with provider, version, nodes and status"></td><td><img src="docs/screenshots/welcome.png" alt="Welcome page on first start"></td></tr>
<tr><td align="center"><sub>Kubernetes clusters</sub></td><td align="center"><sub>First start</sub></td></tr>
<tr><td colspan="2"><img src="docs/screenshots/home-light.png" alt="Light theme"></td></tr>
<tr><td colspan="2" align="center"><sub>Light theme (10 themes and 8 accent colours)</sub></td></tr>
</table>

---

## Features

### Docker
- **Containers across all servers** in one list: status, ports, uptime, live CPU and memory.
- **Server tabs:** every server you open (click, or Ctrl+K search) gets its own tab, so you can switch between several servers; **Servers** (or Docker / PM2) goes back to the list. Middle-click opens a server in the background. **Duplicate a tab** (right-click a tab → Duplicate, `Ctrl+Shift+D`, or **Another tab** in the + picker) to have the same server open twice, e.g. logs in one tab and files in the other; right-click also closes other tabs / tabs to the right. Each tab keeps its own view; terminals from all tabs share one panel; open tabs come back the next time.
- **Interactive background:** pick a style in **Settings → Background animation**: *Network* (particles that orbit the mouse), *Starfield* (the mouse steers, a click warps), *Bubbles* (pushed away by the mouse, a click blows small ones), *Aurora* (northern-light curtains that bend and glow under the mouse), *Fireflies* (blinking lights that gather around the mouse; a click scatters them), *Flow* (fine trails following a current that swirls around the mouse) or *Galaxy* (a turning spiral galaxy whose centre follows the mouse; a click spins it), *Solar system* (the sun and eight planets on their orbits; hover a planet for its name, a click sends a comet) or *Space journey* (Vexora is a spaceship flying through a nebula while new planets — gas giants with rings, earth-like, rocky, icy, lava, alien — come towards it and pass by; generated textures, sharp on HiDPI screens; a click jumps to hyperspace), or *Off*. A click sends a ripple; it pauses when the window is hidden and slows down when the mouse is idle.
- **Start / stop / restart / remove**, for one container or many at once (checkbox selection).
- **Docker Compose:** finds the compose file of any container, lets you edit it in the browser with validation, a diff review and an automatic backup, then runs `up -d` / `pull` / `ps`. All code editors (compose, file editor, Kubernetes YAML) have **find & replace**: `Ctrl+F` (Enter / Shift+Enter for next / previous, match case, regex), `Ctrl+H` to replace one or all. **Rebuild…** recreates one service: `up -d --build --force-recreate <service>`, optional `--no-deps` and `build --no-cache`.
- **Logs** (follow, filter, highlight), **exec**, **inspect**.
- **Interactive shell inside a container** (real terminal in the browser).
- **Files inside a container:** browse and download files, or whole folders as `.tar`. This also works for stopped containers.
- **Images, Volumes, Networks** tabs: see what each is used by, find unused items, delete one or many.

### PM2
- Finds **every PM2 daemon on the server, for every user** (root, app users, …) and shows their processes together.
- Runs PM2 commands as the process owner through `sudo -u`, so you can manage other users' PM2 while logged in as yourself.
- Restart / reload / stop / start / flush / save.
- **Logs**: per process, or **many processes together** with "errors only", search highlight and follow.
- Choose which users' PM2 to show per server.

### Kubernetes (Lens-like)
- Clusters from your **local kubeconfig** (every context shows up automatically) and from **servers over SSH** that run `kubectl`, **k3s** or **microk8s**: nothing is installed in the cluster or on the server.
- **Namespaces**: a searchable picker; click one namespace, or tick several to see them together (or *All namespaces*). The choice is remembered per cluster.
- **Overview**: nodes, pods, CPU / memory usage vs requests and limits, workload health, recent warning events.
- **Workloads**: Pods (status, restarts, CPU / memory, node), Deployments, DaemonSets, StatefulSets, ReplicaSets, Jobs, CronJobs.
- **Config, Network, Storage, Access control**: ConfigMaps, Secrets (values hidden until you press *Show*), Resource Quotas, Limit Ranges, HPA, PDB, Priority Classes, Services, Endpoints, Ingresses, Network Policies, PVC, PV, Storage Classes, Service Accounts, Roles and Bindings, Nodes, Namespaces, Events, and **Custom Resources** (any CRD).
- Per resource: **describe**, **YAML view and edit** (`kubectl replace`, so a stale edit fails instead of overwriting), events, and actions: delete (also many at once), **scale**, **rollout restart**, CronJob *run now* / suspend / resume, node **cordon / uncordon / drain**.
- **Cluster tabs**: each cluster opens in its own tab next to the server tabs, so several clusters stay open at once (Ctrl+click or middle-click opens one in the background; **+** on the tab bar lists your clusters). Open tabs come back when Vexora restarts.
- **Pod logs** (per container, previous container, timestamps, follow, filter, download) and a **shell into the pod** in the web terminal.
- **Node shell**: a root shell on a node, like Lens: Vexora starts a short-lived privileged pod (`busybox`, in `kube-system`, host PID / network) on that node that enters the node with `nsenter`; the pod is deleted when you exit or close the terminal. Protected clusters ask for the name first.
- **Files in a pod or on a node** (*Files* tab): browse folders (pick the container if the pod has several), **drag & drop** files or whole folders from your computer to upload (onto the list or onto a folder), upload / download (folders as `.tar`), new folder, rename, delete. **Copy / cut / paste** like a file manager: select with click, Ctrl+click or Shift+click, then `Ctrl+C` / `Ctrl+X` and `Ctrl+V` in another folder, or drag rows onto a folder (hold Ctrl to copy). `Ctrl+V` with a file or screenshot in your clipboard uploads it. Everything goes through `kubectl exec` (the container needs `sh`; `tar` for folder downloads). Node files use the same short-lived privileged helper pod as the node shell, deleted when you leave the tab. Protected clusters ask for the name before any change.
- **Port forwarding** for pods, services and deployments, opened on `127.0.0.1` of your computer (also for clusters reached over SSH).
- **Helm**: releases, values, manifest, notes, history, **roll back** and uninstall.
- **Create from YAML** with templates, namespace filter, sorting, live refresh, and **protected clusters** (type the name before any change).
- **Split terminal, themes, shortcuts** and the other app features work on this page too: `g k` opens it, `/` filters, `r` refreshes.

### Servers
- **Web terminal**: a full SSH shell to any server in the browser, with tabs. Minimised terminals stay open.
  - **Command suggestions** as you type, from your history and the server's own shell history (like zsh-autosuggestions). Press → or End to accept, Ctrl+→ for one word. Nothing is installed on the server.
  - **Copy on select**, Ctrl+Shift+C / Ctrl+Shift+V, and right-click to paste.
- **Files**: browse any folder; view, copy, download or **edit** a file (with a diff review and backup); **upload** files from your computer (button or drag and drop). It uses sudo automatically, only where you need it.
- **Copy to another server** (Files): send a file or a whole folder from one server to another. It is streamed through your computer (`tar | tar` over SSH, nothing stored locally), with a check first (free space, permissions, what already exists), live progress and cancel. Existing folders are merged and existing files replaced only after you confirm; the copy gets the owner of the target folder and keeps file modes. Works from **inside a container** too (also stopped ones, via `docker cp`), into any server folder, the same server's host included.
- **Protected servers**: mark production servers as protected. Then every change there (restart, stop, delete, edit, upload, cleanup, …) asks you to type the server name first.
- **Disk cleanup**: shows what is using space (Docker images, build cache, container logs, journald, rotated logs, PM2 logs, big folders) and cleans it with one click, showing how much space was freed.
- **systemd services**: running and failed services, restart / stop / start, status and journal logs.
- **MySQL / MariaDB**: finds databases in mysql / mariadb / percona containers (logs in with the container's own root password) or installed on the server. Export a database (or all of them) to a `.sql.gz` backup on the server and download it; import a `.sql` / `.sql.gz` from your computer or from a backup, into an existing or a new database, with an automatic backup first. **SQL shell** opens the `mysql` command line in the terminal with the same login (the per-database button selects that database). Database passwords stay in memory only.
- **SQL query runner** (Databases → **Query**): type SQL, Ctrl+Enter, and see the results as tables (NULL shown as NULL, several statements at once, copy or download each result as CSV, recent queries remembered in this browser). It is **read-only by default**: only SELECT / SHOW / DESCRIBE / EXPLAIN run, and inside a READ ONLY transaction. Turn on **Allow changes** to run anything else; INSERT / UPDATE / DELETE show how many rows they changed, protected servers ask for the server name, and risky statements ask again (below).
- **Restore** (Databases → backup file → **Restore…**): puts an Vexora backup back into the database it came from (picked for you from the file name), with a backup of the current data first. An *all databases* dump is restored as the file says (every database in it), after backing up all databases.
- **Dangerous command guard:** before running something that can't be undone — `rm -rf /` (or home, or a system / docker / mysql data folder), `docker system|volume|image prune`, `docker compose down -v`, `mkfs`, `dd` onto a disk, `reboot` / `shutdown`, `chmod -R … /`, firewall flush, SQL `DROP DATABASE|TABLE`, `TRUNCATE`, `DELETE` / `UPDATE` without `WHERE`, `GRANT` / `REVOKE` — Vexora shows what it would do and asks you to type `yes`. Works in **Run command**, container commands, the SQL query runner and the **terminal** (Enter waits for the confirmation; full-screen programs like vim are not checked).
- **Run a command on many servers at once**, with saved commands.
- **Global search** (`Ctrl K`) over servers, containers, PM2 processes and ports.
- **Pages and groups**: separate Docker and PM2 pages, with your own groups (Production, Staging, …). A group can have **subgroups**, and subgroups their own subgroups, up to 10 levels (e.g. Production › India › Mumbai): open the group and click **New subgroup**. The group tile and **Run on all** include the servers of all its subgroups; deleting a subgroup moves its servers and subgroups up to the parent group. To put a group inside another one (or back to the top level), open it and click **Move to…**; its servers and subgroups go with it. Export / import keeps the full group path.
- **Group colour & icon:** open a group → **Colour & icon** to give it a colour stripe and an emoji (🚀, 🐳, 🇮🇳, or any emoji you paste).
- **Drag & drop:** drag a server tile onto a group or subgroup tile to move it there, onto *Servers not in a group* to take it out, or onto the ← back button to move it one level up. Drag a group tile onto another group to change the order.
- **Select several servers:** **Select** on the home page, click the tiles you want (or *Select all*), then move them to a group, turn *Always connected* on/off, set a colour label or remove them from the page in one go. Dragging one selected tile moves all of them. Esc ends it.
- Add servers from the UI (host, user, port, key or one-time password, optional **jump host / bastion**), or just use your `~/.ssh/config`. Made a typo? Open the server menu and press **Edit** to change any of it, including the name (Vexora tests the new details before saving).
- **Defaults for new servers:** tick *Remember this user, port and key* once, and the Add server form comes pre-filled with them next time. You can also set them any time in **Settings**.
- **Always connected (per server):** the plug button on each server tile. On: Vexora keeps one SSH connection open to that server all the time and re-opens it if it drops (fast, good for servers you use all day). Off (default): Vexora connects only when it needs to and closes the connection 20 s after the last command. Kept connections are closed when Vexora quits.
- **Colour labels:** give a server a colour and a short label (e.g. red *PROD*, yellow *STAGING*) from its ⋯ menu. It shows as a stripe and a chip on the tile, on its tab and on the server page; included in export / import.
- **Settings** (gear button, top right): theme gallery (Dark, Light, Same as system, plus full palettes: Nord, Dracula, Tokyo Night, Catppuccin, Gruvbox, Solarized Dark and Light, each with its own accent colours or any accent you pick), accent colour, home widgets, background animation, defaults for new servers, how long unused connections stay open, and which servers are always connected.
- **Home widgets:** at the top of the home page: servers online, servers that need attention (offline / locked; click to list just those), running containers or PM2 processes, and the busiest servers by disk, CPU and RAM (click one to open it). Turn them off in Settings → Appearance.
- **Upload folders:** in the Files window, drop files or whole folders (with all their sub-folders) anywhere on the window, or onto a folder row to upload into that folder; or use **Folder**. If a folder is already there, its files are merged and you choose to keep or replace files with the same name.
- **Permissions & owner:** the 🔒 button on each file / folder: read / write / run checkboxes and the number (644, 755…) kept in sync, presets, owner and group, *recursive*, and a *web server* mode (folders 755, files 644). Uses sudo only when the change is refused without it; recursive changes on `/` and system folders are refused.
- **Split terminal:** the layout buttons at the top of the terminal panel show 1, 2 side by side, 2 stacked or 4 terminals at once. Click a pane to work in it; clicking a session tab puts it into the selected pane; an empty pane offers the other open sessions or a new terminal on any server.
- **Keyboard shortcuts:** press `?` for the list. `/` filter, `r` refresh, `n` add server, `s` settings, `l` lock, `g h` / `g d` / `g p` to go home / Docker / PM2; click a key in the list to change it.
- **What's new:** after an update Vexora shows what changed (once); also in Settings → About.
- **Port forward (tunnels):** server ⋯ menu → **Port forward** opens a port of the server on this computer, like `ssh -L`: pick one of the ports the server listens on (or type one), and Vexora gives you `localhost:<port>` (the same number if it is free). Good for a database or an admin page that is not open to the internet. It listens on 127.0.0.1 only, the header shows how many tunnels are open, and they all close when Vexora quits.
- **App lock** (Settings → App lock): set a PIN and Vexora asks for it when it starts, after some idle minutes (you choose; 0 = only at start) and when you press the lock button in the header. While locked, the server refuses every request, not only the screen. 5 wrong PINs in a row = wait 30 s. Forgot it? Quit Vexora and delete `~/.config/vexora/lock.json`.
- **Home page status check** (Settings → Connections): on by default, the home page connects to every server once to show its status. Turn it off and Vexora touches a server only when you open it; tiles say *Not checked*, **Check all now** checks every server once, and always-connected servers still show live status.
- **Import / Export** (Servers page): download every server (host, user, port, key path, jump host, page, group; servers from `~/.ssh/config` too, never passwords) as one `.json` file, and import it on another computer. Import also takes a pasted list, one server per line: `name host [user] [port] [key]`; a preview shows what will be added, what already exists and what has a problem (e.g. a key file missing on this computer) before anything is saved.

---

## Requirements

**On your machine**
- Linux, macOS, or Windows 10/11 (WSL recommended, see below)
- Python **3.8+** (standard library only, no other dependencies)
- OpenSSH client (8.4+ if you want "add server with password", which needs Linux or macOS)
- For the Kubernetes page over SSH: `kubectl`, k3s or microk8s already working there (local kubeconfig clusters need only `kubectl` on your computer; Helm features need `helm`)
- For the `vexora` CLI: Bash, and optionally [`fzf`](https://github.com/junegunn/fzf) for the interactive picker
- A modern browser. The web terminal loads `xterm.js` from `cdn.jsdelivr.net`.

**On each server**
- `ssh` access
- Docker and/or PM2, as they already are
- `sudo` is optional; it is used only when your user can't do something directly

---

## Install

You get the **Vexora** app (in your applications menu) plus two commands: `vexora-ui` (opens the app) and `vexora` (terminal CLI).

### Download an installer

Get the latest file from the **[Releases page](https://github.com/vishal-9878/vexora/releases/latest)**:

| OS | File | How to install |
|---|---|---|
| Ubuntu / Debian | `vexora_<version>_all.deb` | `sudo apt install ./vexora_<version>_all.deb` |
| Windows 10/11 | `vexora-<version>-windows-setup.exe` | Double-click. No admin rights needed. |
| macOS (Apple Silicon) | `vexora-<version>-macos-arm64.pkg` | Double-click. |
| macOS (Intel) | `vexora-<version>-macos-x86_64.pkg` | Double-click. |

After installing, open **Vexora** from your applications menu / Start menu / Applications folder, or run `vexora-ui` in a terminal. Vexora opens in its own window; closing the window stops it.

The Windows and macOS installers include their own Python, so nothing else is needed. The `.deb` uses the system `python3` and WebKitGTK (installed automatically by apt).
Windows uses the Edge WebView2 runtime, which Windows 10/11 already have.

> **First launch warning:** the installers are not code-signed yet.
> - **Windows** may show "Windows protected your PC". Click **More info → Run anyway**.
> - **macOS** may say the package "cannot be opened". **Right-click the .pkg → Open**, or go to **System Settings → Privacy & Security → Open Anyway**.

### Ubuntu / Debian: APT repository (automatic updates)

```bash
curl -fsSL https://vishal-9878.github.io/vexora/vexora.gpg | sudo tee /usr/share/keyrings/vexora.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/vexora.gpg] https://vishal-9878.github.io/vexora/apt ./" | sudo tee /etc/apt/sources.list.d/vexora.list
sudo apt update && sudo apt install vexora
```

New versions then arrive with `sudo apt upgrade`.

### macOS: Homebrew

```bash
brew tap vishal-9878/vexora https://github.com/vishal-9878/vexora
brew install --cask vexora
```

Update with `brew upgrade --cask vexora`.

### Install script (no sudo / admin)

#### Linux and macOS

```bash
curl -fsSL https://raw.githubusercontent.com/vishal-9878/vexora/main/install.sh | sh
```

#### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/vishal-9878/vexora/main/install.ps1 | iex
```

> On native Windows the **web terminal** and the bash **`vexora` CLI** are not available, and each action opens a new SSH connection (Windows OpenSSH has no connection sharing). Everything else in the dashboard works.
> For the full experience, install inside **WSL** with the Linux command above.

#### With pipx (any OS)

```bash
pipx install "https://github.com/vishal-9878/vexora/archive/refs/heads/main.tar.gz"
```

The installers use pipx when it is available. Otherwise they create a private virtualenv (`~/.local/share/vexora` or `%LOCALAPPDATA%\vexora`), so your system Python is not touched.

### Coming from Adheera or dctl

Vexora was called **Adheera** until v0.6.9, and **dctl** before v0.6.0. Update the way you installed it and everything carries over:

- **APT:** the project lives in a new GitHub repository (`vishal-9878/vexora`), and its APT repository with it. Run the two lines from [APT repository](#ubuntu--debian-apt-repository-automatic-updates) (they point to the new address), then `sudo apt update && sudo apt upgrade`. The old `adheera` / `dctl` package is replaced by `vexora`. Remove the old source: `sudo rm /etc/apt/sources.list.d/adheera.list /usr/share/keyrings/adheera.gpg` (or `dctl.list` / `dctl.gpg`).
- **Homebrew:** `brew uninstall --cask adheera && brew untap vishal-9878/adheera`, then `brew tap vishal-9878/vexora https://github.com/vishal-9878/vexora && brew install --cask vexora`.
- **Windows setup / macOS .pkg / install script:** install the new version; it replaces the old app.
- Servers, groups, settings, open tabs, shortcuts and history move from `~/.config/adheera` (or `~/.config/dctl`) to `~/.config/vexora` on the first start; the old paths are left as links. Database backups on servers move to `~/vexora-db-backups` the first time you open Databases there.
- `adheera`, `adheera-ui`, `dctl` and `dctl-ui` keep working as aliases of `vexora` and `vexora-ui`, and `ADHEERA_*` / `DCTL_*` environment variables are still read.

To update: `sudo apt upgrade` (APT repository), `brew upgrade --cask vexora` (Homebrew), or install the newer release file / run the install command again.

To uninstall:

| Installed with | Uninstall |
|---|---|
| `.deb` or APT repository | `sudo apt remove vexora` (APT repository: also `sudo rm /etc/apt/sources.list.d/vexora.list /usr/share/keyrings/vexora.gpg`) |
| Homebrew | `brew uninstall --cask vexora` |
| Windows setup `.exe` | Settings → Apps → **Vexora** → Uninstall |
| macOS `.pkg` | `sudo rm -rf /Applications/vexora.app /usr/local/lib/vexora /usr/local/bin/vexora /usr/local/bin/vexora-ui && sudo pkgutil --forget io.github.vishal-9878.vexora` |
| pipx | `pipx uninstall vexora` |
| install script (Linux/macOS) | `rm -rf ~/.local/share/vexora ~/.local/bin/vexora ~/.local/bin/vexora-ui` |
| install script (Windows) | delete `%LOCALAPPDATA%\vexora` and remove its `bin` folder from your user PATH |

Your settings in `~/.config/vexora` are kept; delete that folder too for a clean removal.

### Run from a clone (for development)

```bash
git clone https://github.com/vishal-9878/vexora.git
cd vexora
./vexora-ui        # or: ./vexora ls
```

## Quick start

1. Make sure you can `ssh <server>` without typing a password (SSH keys).
   Servers are read from `~/.ssh/config` (every `Host` entry without wildcards).
2. Open **Vexora** from your applications menu, or run:

   ```bash
   vexora-ui              # own app window
   vexora-ui --browser    # in your web browser instead
   vexora-ui --server     # no window; open http://127.0.0.1:8765 yourself (e.g. over an SSH tunnel)
   ```

   If no native window is available, Vexora uses a Chrome/Edge app window, and as a last resort your normal browser.
3. Click **Add server**, or pick servers you already have in `~/.ssh/config`.

### Choosing servers

Vexora looks for servers in this order:

1. `VEXORA_SERVERS` environment variable, e.g. `VEXORA_SERVERS="web1 web2 db1"`
2. `~/.config/vexora/servers`: one SSH host name per line
3. `~/.ssh/config`: every `Host` entry without wildcards

Servers added from the UI are stored in `~/.config/vexora/servers.json` and are always included.

---

## CLI

```text
vexora                  interactive picker (all containers on all servers, needs fzf)
vexora ls [text]        list containers on all servers (optionally filtered)
vexora where <name>     show server + compose file path of a container
vexora edit <name>      edit its compose file (download -> $EDITOR -> diff -> validate -> backup -> upload)
vexora up <name>        docker compose up -d for its project
vexora logs <name>      tail + follow logs
vexora sh <name>        shell inside the container
vexora cd <name>        ssh into the server, inside the compose directory
vexora inspect <name>   docker inspect
vexora restart|stop|start <name>
vexora ps <name>        docker compose ps for its project
vexora servers          show configured servers
vexora web              open the web UI
```

`<name>` can be partial (`api`), or `server:name` to be exact.

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `VEXORA_PORT` | `8765` | Port of the web UI |
| `VEXORA_NO_BROWSER` | unset | Set to `1` to start without any window (same as `--server`) |
| `VEXORA_BROWSER` | unset | Set to `1` to always use the web browser (same as `--browser`) |
| `VEXORA_SERVERS` | unset | Space- or comma-separated server list (overrides files) |
| `VEXORA_CONF` | `~/.config/vexora` | Config folder |
| `VEXORA_TAIL` | `200` | Default number of log lines in the CLI |

Files in `~/.config/vexora/`:

| File | What it holds |
|---|---|
| `servers` | Optional list of SSH hosts, one per line |
| `servers.json` | Servers added from the UI (mode `600`) |
| `layout.json` | Which server is on which page and group (with group colours / icons), and PM2 user choices |
| `lock.json` | App lock: a salted hash of the PIN (never the PIN itself) and the idle minutes |
| `protected.json` | Servers and clusters marked as protected |
| `k8s.json` | Clusters added from servers over SSH, hidden kubeconfig contexts |
| `commands.json` | Saved commands for "Run on many servers" |

---

## How it works

- Every action is a short POSIX `sh` script sent over SSH. SSH connection sharing (`ControlMaster`) keeps it fast.
- **Docker:** uses `docker` directly if your user is allowed to, otherwise `sudo docker`. If the server's sudoers forbids shells through sudo (`!/bin/sh`), Vexora puts `sudo` on each single command instead.
- **PM2:** finds each PM2 "God Daemon" with `ps`, resolves that daemon's own `node` and `pm2` binaries, and runs `pm2` as the owning user with `sudo -u`. Process environment variables are stripped on the server, so secrets never leave it.
- **Web terminal:** a small WebSocket server in the standard library connects your browser to `ssh -tt` running in a local pseudo-terminal.
- **Kubernetes:** runs your own `kubectl` / `helm` with `--context` for kubeconfig clusters. For servers over SSH it finds how kubectl works there (`kubectl`, `k3s kubectl`, `microk8s kubectl`, with `sudo` only if needed) and runs it the same way as Docker commands. Port forwards run `kubectl port-forward` locally, or on the server behind an `ssh -L` tunnel.

## Security

- The web UI listens on **127.0.0.1 only** and every request needs a random token that is created at each start. Requests from other origins are rejected.
- **sudo and SSH passwords are kept in memory only** and are never written to disk. They are forgotten when vexora-ui stops.
- Nothing is installed or left running on your servers.
- Destructive actions ask for confirmation. Deleting volumes, or many items at once, requires typing a word or the item's name.
- On **protected** servers and clusters, every change needs the name typed first. The check is done by the Vexora backend, not only by the page.
- Vexora can do anything your SSH user (and its sudo rights) can do. Treat access to your machine running vexora-ui like access to your servers.

To use the UI from another computer, use an SSH tunnel instead of exposing the port:

```bash
ssh -L 8765:127.0.0.1:8765 your-workstation
```

---

## Troubleshooting

| Problem | What to do |
|---|---|
| Server shows "no access" | `ssh <server>` must work without a password prompt. Check your key and `~/.ssh/config`. |
| Asked for a sudo password | Your user needs sudo for Docker there. Enter it once; it stays in memory until vexora-ui stops. |
| "sudo here does not allow running a shell" | The server forbids shells through sudo. Vexora works around it; use `sudo` inside commands you run yourself. |
| Terminal doesn't open | Vexora must be able to reach `cdn.jsdelivr.net` to load xterm.js. |
| App opens in the browser instead of its own window | Linux: install `gir1.2-webkit2-4.1` and `python3-gi` (the `.deb` does this). Windows: install the [WebView2 runtime](https://developer.microsoft.com/microsoft-edge/webview2/). |
| Server behind a bastion / jump host | When adding it, fill in **Jump host** (a server already in Vexora, a `Host` from `~/.ssh/config`, or `user@host:port`). `ssh <jump host>` must work without a password. |
| PM2 of another user is locked | Your user needs `sudo -u <that user>` rights, or the sudo password. |

---

## Project layout

```
src/vexora/
  ui.py           entry point (vexora-ui)        server.py    local HTTP server, routes, app window
  core.py         settings, SSH, sudo, helpers      servers.py   pages, groups, add / edit / import servers
  docker.py       containers, compose, resources    pm2.py       PM2 daemons and processes
  files.py        file browser, editor, upload      transfer.py  server-to-server copy
  terminal.py     web terminal (WebSocket + pty)    tunnels.py   port forwarding
  databases.py    MySQL / MariaDB                   services.py  systemd
  access.py       protected servers, app lock       tools.py     disk cleanup, run on many, search
  k8s.py          Kubernetes page backend           vexora.sh  the Bash CLI
  web/            index.html, css/, js/ (one file per feature, joined in order), logo.svg
packaging/        installers (deb, macOS pkg, Windows setup, Homebrew cask, APT repo), make_icon.py
```

The web page is built from `web/` when Vexora starts and again whenever a file there changes, so UI work needs no restart. The logo and all icons are drawn by `packaging/make_icon.py`.

## Building the installers

GitHub Actions builds all installers (`.github/workflows/release.yml`). To publish a release:

1. Set the new version in `src/vexora/__init__.py`, then commit.
2. Tag and push:

   ```bash
   git tag v1.0.0
   git push origin main v1.0.0
   ```

The workflow builds the `.deb` on Ubuntu, the setup `.exe` on Windows (PyInstaller + Inno Setup) and the `.pkg` on macOS (arm64 and Intel), then attaches them to a GitHub Release.
You can also start it by hand from the **Actions** tab ("Run workflow") to get the files as artifacts without making a release.

After the release, two more jobs run:

- **APT repository:** builds a signed APT repository from the `.deb` and publishes it on the `gh-pages` branch (GitHub Pages).
- **Homebrew:** updates `Casks/vexora.rb` on `main` with the new version and checksums. Run `git pull` afterwards.

One-time setup for the APT repository (needed again for a new repository):

1. Create the signing key: `packaging/apt/make-key.sh` (writes `vexora-apt-signing-key.asc`).
2. GitHub → repo **Settings → Secrets and variables → Actions → New repository secret**: name `APT_GPG_PRIVATE_KEY`, value = the whole file. Then delete the file.
3. After the next release: **Settings → Pages → Build and deployment**: *Deploy from a branch*, branch `gh-pages`, folder `/ (root)`.

Without the secret, the APT job is skipped with a warning; everything else still works.

To build the `.deb` locally: `packaging/build-deb.sh` (writes to `dist/`).

---

## License

[MIT](LICENSE)
