#!/usr/bin/env bash
# Build dist/kubeock-<version>-macos-<arch>.pkg on macOS.
# Needs: python3 with pyinstaller + pywebview, Xcode command line tools.
#   packaging/macos/build-pkg.sh [version]
set -euo pipefail
cd "$(dirname "$0")/../.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/kubeock/__init__.py").read())[1])')}"
VER="${VER#v}"; ARCH=$(uname -m)
B=build/mac; ROOT=$B/root; rm -rf "$B"; mkdir -p "$B" dist

# 1) app icon (.icns) from the 1024 px PNG
ICONSET="$B/kubeock.iconset"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s packaging/icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) packaging/icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$B/kubeock.icns"

# 2) kubeock.app: a real windowed app (Python + pywebview bundled inside)
python3 -m PyInstaller --noconfirm --windowed --name kubeock --icon "$B/kubeock.icns" --exclude-module pkg_resources \
  --osx-bundle-identifier io.github.vishal-9878.kubeock --paths src --add-data "src/kubeock/icon.png:kubeock" --add-data "src/kubeock/web:kubeock/web" \
  --distpath "$B/dist" --workpath "$B/work" packaging/launcher.py
APPB="$B/dist/kubeock.app"
PL="$APPB/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "$PL" 2>/dev/null || true; }
pb "Set :CFBundleShortVersionString $VER"; pb "Add :CFBundleShortVersionString string $VER"
pb "Set :CFBundleVersion $VER"; pb "Add :CFBundleVersion string $VER"
pb "Add :LSApplicationCategoryType string public.app-category.developer-tools"
pb "Add :NSHighResolutionCapable bool true"
pb "Add :NSAppTransportSecurity dict"; pb "Add :NSAppTransportSecurity:NSAllowsLocalNetworking bool true"
codesign --force --deep --sign - "$APPB"          # ad-hoc signature (needed on Apple Silicon after editing the plist)

# 3) payload: /Applications/kubeock.app, /usr/local/bin/{kubeock-ui,kubeock}, /usr/local/lib/kubeock/kubeock.sh
install -d "$ROOT/Applications" "$ROOT/usr/local/lib/kubeock" "$ROOT/usr/local/bin"
cp -R "$APPB" "$ROOT/Applications/"
install -m755 src/kubeock/kubeock.sh "$ROOT/usr/local/lib/kubeock/kubeock.sh"
ln -s /Applications/kubeock.app/Contents/MacOS/kubeock "$ROOT/usr/local/bin/kubeock-ui"
printf '#!/bin/sh\nexec bash /usr/local/lib/kubeock/kubeock.sh "$@"\n' > "$ROOT/usr/local/bin/kubeock"; chmod 755 "$ROOT/usr/local/bin/kubeock"

# 4) installer package (don't relocate the app onto another copy the user may have elsewhere)
pkgbuild --analyze --root "$ROOT" "$B/component.plist" >/dev/null
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" "$B/component.plist"
OUT="dist/kubeock-${VER}-macos-${ARCH}.pkg"
pkgbuild --root "$ROOT" --component-plist "$B/component.plist" --scripts "$B/scripts" --identifier io.github.vishal-9878.kubeock \
  --version "$VER" --install-location / "$OUT" >/dev/null
echo "$OUT"
