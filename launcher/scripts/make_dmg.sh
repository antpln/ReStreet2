#!/bin/sh
# Builds ReStreet.app and the DMG players download.
#   1. resources: standalone Python (fetch_python.sh), SDL2 (fetch_sdl2.sh), the pinned restreet release (stage_restreet.sh)
#   2. tauri build (Apple Silicon only)
#   3. resources copied into ReStreet.app/Contents/Resources with ditto (keeps links, modes and signatures)
#   4. ad-hoc signature (no Apple Developer ID): every Mach-O inside, then the app (`codesign --force --deep -s -`)
#   5. hdiutil DMG: the app, a link to Applications, and the "Open Anyway" guide
# Result: launcher/dist/ReStreet-<version>-arm64.dmg
#
#   sh scripts/make_dmg.sh                 # everything; resources already present are kept (Python is fetched again when
#                                          fetch_python.sh or its version changed; REFRESH=1 fetches everything again)
#   RESTREET_TAG=HEAD sh scripts/make_dmg.sh   # bundle the current commit instead of restreet-tag.txt (testing)
#   DMG_FORMAT=ULFO sh scripts/make_dmg.sh     # quicker compression, a little bigger (testing)
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
res="$here/resources"
target="aarch64-apple-darwin"
version="$(sed -n 's/^  "version": "\(.*\)",$/\1/p' "$here/src-tauri/tauri.conf.json" | head -n 1)"
[ -n "$version" ] || { echo "no version in tauri.conf.json" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || { echo "make_dmg.sh: build on an Apple Silicon Mac" >&2; exit 1; }
command -v cargo >/dev/null || { echo "Rust is needed: https://rustup.rs (then: rustup target add $target)" >&2; exit 1; }

# 1. Resources
if [ "${REFRESH:-0}" = 1 ]; then sh "$here/scripts/fetch_python.sh"; else sh "$here/scripts/fetch_python.sh" --if-changed; fi
if [ "${REFRESH:-0}" = 1 ] || [ ! -d "$res/sdl2/SDL2.framework" ]; then sh "$here/scripts/fetch_sdl2.sh"; fi
sh "$here/scripts/stage_restreet.sh" ${RESTREET_TAG:+"$RESTREET_TAG"}

# 2. The app
cd "$here"
if [ -x node_modules/.bin/tauri ]; then tauri="node_modules/.bin/tauri"
elif command -v cargo-tauri >/dev/null; then tauri="cargo tauri"
else npm install --no-audit --no-fund; tauri="node_modules/.bin/tauri"; fi
$tauri build --target "$target" --bundles app
app="$here/src-tauri/target/$target/release/bundle/macos/ReStreet.app"
[ -d "$app" ] || { echo "no $app" >&2; exit 1; }

# 3. Resources into the app
for part in python sdl2 restreet; do
    rm -rf "$app/Contents/Resources/$part"
    ditto "$res/$part" "$app/Contents/Resources/$part"
done
xattr -cr "$app"

# 4. Ad-hoc signature, inside out
find "$app/Contents/Resources" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print | while IFS= read -r f; do
    if file -b "$f" | grep -q 'Mach-O'; then codesign --force --sign - "$f" 2>/dev/null || echo "could not sign $f" >&2; fi
done
codesign --force --sign - "$app/Contents/Resources/sdl2/SDL2.framework" 2>/dev/null || true
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"

# 5. DMG
mkdir -p "$here/dist"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
ditto "$app" "$stage/ReStreet.app"
ln -s /Applications "$stage/Applications"
mkdir -p "$stage/If macOS blocks ReStreet"
cp "$here/docs/open-anyway.md" "$stage/If macOS blocks ReStreet/Open Anyway.md"
dmg="$here/dist/ReStreet-$version-arm64.dmg"
rm -f "$dmg"
hdiutil create -quiet -volname "ReStreet" -srcfolder "$stage" -fs HFS+ -format "${DMG_FORMAT:-UDZO}" -ov "$dmg"
echo "$dmg ($(du -h "$dmg" | awk '{print $1}'))"
shasum -a 256 "$dmg"
