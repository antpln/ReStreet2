#!/bin/sh
# Builds the Linux packages players download: an AppImage (any distribution) and a .deb.
#   1. resources: standalone Python with numpy, Pillow, cmake, ninja (fetch_python.sh), the pinned restreet release (stage_restreet.sh)
#   2. tauri build, with the resources added to this build only (resource folder: /usr/lib/ReStreet, or its copy in the AppImage)
# The compiler (Zig's clang++), SDL2 and wgpu-native are downloaded by the launcher's setup (tools/toolchain.py): the player
# installs nothing from the distribution. Result: launcher/dist/ReStreet_<version>_<arch>.AppImage and .deb
#
#   sh scripts/make_linux.sh                    # everything; resources already present are kept (REFRESH=1 fetches again)
#   RESTREET_TAG=HEAD sh scripts/make_linux.sh  # bundle the current commit instead of restreet-tag.txt (testing)
#   BUNDLES=deb sh scripts/make_linux.sh        # only one kind
#
# Needs: Rust, Node, and Tauri's Linux build packages (Ubuntu: libwebkit2gtk-4.1-dev libudev-dev libayatana-appindicator3-dev
# librsvg2-dev patchelf file; https://v2.tauri.app/start/prerequisites/#linux).
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
res="$here/resources"
[ "$(uname -s)" = Linux ] || { echo "make_linux.sh: build on Linux" >&2; exit 1; }
command -v cargo >/dev/null || { echo "Rust is needed: https://rustup.rs" >&2; exit 1; }

# 1. Resources
if [ "${REFRESH:-0}" = 1 ]; then sh "$here/scripts/fetch_python.sh"; else sh "$here/scripts/fetch_python.sh" --if-changed; fi
sh "$here/scripts/stage_restreet.sh" ${RESTREET_TAG:+"$RESTREET_TAG"}

# 2. The packages
cd "$here"
if [ -x node_modules/.bin/tauri ]; then tauri="node_modules/.bin/tauri"
elif command -v cargo-tauri >/dev/null; then tauri="cargo tauri"
else npm install --no-audit --no-fund; tauri="node_modules/.bin/tauri"; fi
config='{"bundle":{"resources":{"../resources/python/":"python/","../resources/restreet/":"restreet/"}}}'
# linuxdeploy (inside Tauri's AppImage step) is itself an AppImage: without FUSE it can still run extracted
APPIMAGE_EXTRACT_AND_RUN=1 NO_STRIP=1 $tauri build ${VERBOSE:+--verbose} --bundles "${BUNDLES:-appimage,deb}" --config "$config"

mkdir -p "$here/dist"
for f in "$here"/src-tauri/target/release/bundle/appimage/*.AppImage "$here"/src-tauri/target/release/bundle/deb/*.deb; do
    [ -f "$f" ] || continue
    cp "$f" "$here/dist/"
    echo "$here/dist/$(basename "$f") ($(du -h "$f" | awk '{print $1}'))"
    sha256sum "$f" | awk '{print $1}'
done
