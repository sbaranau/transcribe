#!/usr/bin/env bash
# Builds the single-file macOS download published on GitHub Releases.
set -euo pipefail

MACOS="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$MACOS/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
BUILD="$ROOT/build/macos-release"
DIST="$ROOT/dist"
APP="$BUILD/Live Transcription.app"
RESOURCES="$APP/Contents/Resources"
DMG="$DIST/Live-Transcription-macOS-Apple-Silicon-v$VERSION.dmg"

case "$BUILD" in "$ROOT/build/"*) ;; *) echo "Unsafe build path: $BUILD" >&2; exit 1;; esac
rm -rf "$BUILD"
mkdir -p "$BUILD" "$DIST"

/usr/bin/ditto "$MACOS/Live Transcription.app" "$APP"
rm -rf "$APP/Contents/_CodeSignature"
cp "$MACOS/release/launcher" "$APP/Contents/MacOS/live-transcription"
chmod +x "$APP/Contents/MacOS/live-transcription"
rm -f "$RESOURCES/project-root" "$RESOURCES/project-root.txt"
mkdir -p "$RESOURCES/app"
rsync -a --delete \
    --exclude '__pycache__' --exclude '*.local.ini' --exclude 'models' \
    --exclude 'python' --exclude 'venv' --exclude 'bin' "$ROOT/app/" "$RESOURCES/app/"
# The screen video helper (app/screen_video.py), built fresh for the release.
mkdir -p "$RESOURCES/app/bin"
/usr/bin/swiftc -O -swift-version 5 -target arm64-apple-macos15.0 \
    "$MACOS/screen-recorder/main.swift" -o "$RESOURCES/app/bin/screen-recorder"
# The live recognizer (app/live_tiny.py).
"$MACOS/build-tinyasr.sh" "$RESOURCES/app/bin"
cp "$ROOT/VERSION" "$ROOT/LICENSE" "$RESOURCES/"

command -v uv >/dev/null 2>&1 || {
    echo "uv is required: https://docs.astral.sh/uv/" >&2
    exit 1
}
uv python install 3.12 --install-dir "$RESOURCES/python" --no-bin
PY="$(find "$RESOURCES/python" -type f -path '*/bin/python3.12' -perm -111 | head -n 1)"
[ -n "$PY" ] || { echo "Bundled Python was not created." >&2; exit 1; }
uv venv --relocatable "$RESOURCES/venv" --python "$PY"
VENV_PY="$RESOURCES/venv/bin/python"
MACOSX_DEPLOYMENT_TARGET=14.0 uv pip install --python "$VENV_PY" --only-binary ':all:' \
    --python-platform aarch64-apple-darwin \
    -r "$ROOT/app/requirements.txt" -r "$ROOT/app/requirements-macos-mlx.txt" \
    --override "$ROOT/app/overrides-macos-mlx.txt"
if [ -d "$("$VENV_PY" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/torch" ]; then
    echo "PyTorch was bundled; see app/overrides-macos-mlx.txt." >&2
    exit 1
fi
"$VENV_PY" -c 'import tkinter, faster_whisper, sherpa_onnx, soundcard, onnxruntime, tokenizers, mlx_whisper'
# uv keeps convenience links to the build path. Absolute links are not allowed in a signed app
# bundle and would also break after the user drags it to Applications.
find "$RESOURCES/python" -maxdepth 1 -type l -delete
PY_DISTRIBUTION="$(basename "$(dirname "$(dirname "$PY")")")"
rm "$RESOURCES/venv/bin/python"
ln -s "../../python/$PY_DISTRIBUTION/bin/python3.12" "$RESOURCES/venv/bin/python"

/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Delete :TranscribeProjectRoot" "$APP/Contents/Info.plist" 2>/dev/null || true

SIGN_IDENTITY="${MACOS_SIGN_IDENTITY:--}"
# Programs and libraries among the resources are not signed by --deep; they are signed first.
for HELPER in "$RESOURCES/app/bin/screen-recorder" "$RESOURCES/app/bin/libtinyasr.dylib"; do
    if [ "$SIGN_IDENTITY" = "-" ]; then
        /usr/bin/codesign --force --sign - "$HELPER"
    else
        /usr/bin/codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$HELPER"
    fi
done
if [ "$SIGN_IDENTITY" = "-" ]; then
    /usr/bin/codesign --force --deep --sign - "$APP"
else
    /usr/bin/codesign --force --deep --options runtime --timestamp --sign "$SIGN_IDENTITY" "$APP"
fi
/usr/bin/codesign --verify --deep --strict "$APP"

STAGE="$BUILD/dmg"
mkdir -p "$STAGE"
/usr/bin/ditto "$APP" "$STAGE/Live Transcription.app"
ln -s /Applications "$STAGE/Applications"
/usr/bin/ditto "$MACOS/release/First Launch - Первый запуск.html" \
    "$STAGE/First Launch - Первый запуск.html"
rm -f "$DMG"
/usr/bin/hdiutil create -volname "Live Transcription" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

if [ -n "${APPLE_NOTARY_PROFILE:-}" ]; then
    /usr/bin/xcrun notarytool submit "$DMG" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
    /usr/bin/xcrun stapler staple "$DMG"
fi

echo "$DMG"
