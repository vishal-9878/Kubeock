#!/usr/bin/env bash
# Build dist/dynakube_<version>_all.deb  (Ubuntu / Debian). Needs: dpkg-deb.
#   packaging/build-deb.sh [version]
set -euo pipefail
cd "$(dirname "$0")/.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/dynakube/__init__.py").read())[1])')}"
VER="${VER#v}"
ROOT=$(mktemp -d); chmod 755 "$ROOT"; trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/dynakube/dynakube" "$ROOT/usr/share/applications" "$ROOT/usr/share/doc/dynakube"
install -m644 src/dynakube/*.py src/dynakube/icon.png "$ROOT/usr/lib/dynakube/dynakube/"
cp -r src/dynakube/web "$ROOT/usr/lib/dynakube/dynakube/web"; chmod -R u=rwX,go=rX "$ROOT/usr/lib/dynakube/dynakube/web"
# bundle pywebview (pure Python on Linux; it drives the system GTK / WebKitGTK through python3-gi)
python3 -m pip install --quiet --no-compile --no-deps --target "$ROOT/usr/lib/dynakube/vendor" \
  "pywebview==6.1" "bottle==0.13.2" "proxy_tools==0.1.0" "typing_extensions==4.12.2"
rm -rf "$ROOT/usr/lib/dynakube/vendor/bin" "$ROOT"/usr/lib/dynakube/vendor/*.dist-info/RECORD
install -m755 src/dynakube/dynakube.sh "$ROOT/usr/lib/dynakube/dynakube/"
sed -i "s/^__version__ = .*/__version__ = \"$VER\"/" "$ROOT/usr/lib/dynakube/dynakube/__init__.py"

cat > "$ROOT/usr/bin/dynakube-ui" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/dynakube:/usr/lib/dynakube/vendor exec python3 -m dynakube.ui "$@"
S
cat > "$ROOT/usr/bin/dynakube" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/dynakube:/usr/lib/dynakube/vendor exec python3 -m dynakube.cli "$@"
S
chmod 755 "$ROOT/usr/bin/dynakube-ui" "$ROOT/usr/bin/dynakube"
for o in adheera dctl; do ln -s dynakube "$ROOT/usr/bin/$o"; ln -s dynakube-ui "$ROOT/usr/bin/$o-ui"; done   # old names (dctl -> Adheera -> DynaKube)

cat > "$ROOT/usr/share/applications/dynakube.desktop" <<'S'
[Desktop Entry]
Type=Application
Name=DynaKube
GenericName=Docker, PM2 & Kubernetes dashboard
Comment=Manage Docker, PM2 and Kubernetes on many servers over SSH
Exec=dynakube-ui
Icon=dynakube
Terminal=false
StartupWMClass=dynakube
StartupNotify=true
Categories=System;Monitor;
Keywords=docker;pm2;kubernetes;k8s;helm;ssh;servers;containers;adheera;
S
for s in 16 24 32 48 64 128 256 512; do
  install -Dm644 "packaging/icons/$s.png" "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps/dynakube.png"
done
install -m644 README.md "$ROOT/usr/share/doc/dynakube/README.md"
install -m644 LICENSE "$ROOT/usr/share/doc/dynakube/copyright"

SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<S
Package: dynakube
Version: $VER
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), openssh-client, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Recommends: fzf
Replaces: adheera (<< $VER), dctl (<< $VER)
Breaks: adheera (<< $VER), dctl (<< $VER)
Installed-Size: $SIZE
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/dynakube
Description: Agentless Docker, PM2 & Kubernetes dashboard for many servers over SSH
 DynaKube (formerly Adheera) runs on your machine and manages Docker containers, compose files,
 PM2 processes, files, disk space and systemd services on many servers.
 The servers need nothing new: only SSH and the Docker / PM2 they already have.
 Open "DynaKube" from the applications menu (or run "dynakube-ui"), or use the
 "dynakube" command line tool.
S

mkdir -p dist
OUT="dist/dynakube_${VER}_all.deb"
dpkg-deb --build --root-owner-group "$ROOT" "$OUT" >/dev/null
echo "$OUT"

# transitional packages: machines that have the old adheera / dctl package move to dynakube on the next apt upgrade
T=$(mktemp -d); chmod 755 "$T"; trap 'rm -rf "$ROOT" "$T"' EXIT
for OLD in adheera dctl; do
  rm -rf "$T"/*; install -d "$T/DEBIAN" "$T/usr/share/doc/$OLD"
  install -m644 LICENSE "$T/usr/share/doc/$OLD/copyright"
  cat > "$T/DEBIAN/control" <<S
Package: $OLD
Version: $VER
Section: oldlibs
Priority: optional
Architecture: all
Depends: dynakube (>= $VER)
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/dynakube
Description: transitional package - $OLD is now DynaKube
 $OLD was renamed to DynaKube. This package installs dynakube and can be removed.
S
  dpkg-deb --build --root-owner-group "$T" "dist/${OLD}_${VER}_all.deb" >/dev/null
  echo "dist/${OLD}_${VER}_all.deb"
done
