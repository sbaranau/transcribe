#!/usr/bin/env bash
# Installs a private Python, packages and models for this copy of the application.
set -euo pipefail
MACOS="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$MACOS/.." && pwd)"
APP="$ROOT/app"
export HF_HUB_DISABLE_SYMLINKS_WARNING=1

pause_on_exit() {
    status=$?
    if [ -t 0 ]; then
        printf '\nPress Return to close...'
        read -r _ || true
    fi
    "$MACOS/.internal/close-terminal-window.sh"
    exit "$status"
}
trap pause_on_exit EXIT

if ! command -v uv >/dev/null 2>&1; then
    echo "uv, the Python manager used by this application, is missing."
    printf "Install it from astral.sh now? [y/N] "
    read -r answer
    case "$answer" in
        y|Y) curl -LsSf https://astral.sh/uv/install.sh | sh ;;
    esac
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
command -v uv >/dev/null 2>&1 || {
    echo "Install uv from https://docs.astral.sh/uv/ and run this file again." >&2
    exit 1
}

echo "[1/3] Python 3.12"
uv python install 3.12 --install-dir "$APP/python" --no-bin
PY="$(find "$APP/python" -type f -path '*/bin/python3.12' -perm -111 | head -n 1)"
[ -n "$PY" ] || { echo "Python 3.12 was not found under $APP/python" >&2; exit 1; }

echo "[2/3] Virtual environment and packages"
uv venv "$APP/venv" --python "$PY" --clear
REQUIREMENTS=(-r "$APP/requirements.txt")
if [ "$(uname -m)" = "arm64" ] && [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ]; then
    REQUIREMENTS+=(-r "$APP/requirements-macos-mlx.txt" --override "$APP/overrides-macos-mlx.txt")
fi
uv pip install --python "$APP/venv/bin/python" --only-binary ':all:' "${REQUIREMENTS[@]}"
"$APP/venv/bin/python" -c 'import tkinter' || {
    echo "This Python build has no tkinter support, which the live window needs." >&2
    exit 1
}
# Screen video in the live mode (macOS 15+); without the Command Line Tools it is just not offered.
"$APP/venv/bin/python" "$APP/screen_video.py" --build || true

# The live recognizer; without Rust (cargo) the live text is made by Whisper instead.
if [ "$(uname -m)" = "arm64" ]; then
    "$MACOS/build-tinyasr.sh" "$APP/bin" || echo "TinyASR was not built; live text will use Whisper."
fi

echo "[3/3] Speech models (about 1.7 GB)"
"$APP/venv/bin/python" "$APP/download_models.py"
chmod +x "$MACOS/.internal"/*.sh "$MACOS"/*.command
chmod +x "$MACOS/Live Transcription.app/Contents/MacOS/live-transcription"

USER_APPLICATIONS="$HOME/Applications"
APP_LINK="$USER_APPLICATIONS/Live Transcription.app"
mkdir -p "$USER_APPLICATIONS"
if [ -L "$APP_LINK" ]; then
    rm "$APP_LINK"
fi
if [ -e "$APP_LINK" ] && [ "$(/usr/bin/defaults read "$APP_LINK/Contents/Info" CFBundleIdentifier 2>/dev/null || true)" != "com.sbaranau.transcribe.live" ]; then
    echo "Could not add the app to $USER_APPLICATIONS because an item with the same name already exists."
    echo "You can still open it from $MACOS."
else
    /usr/bin/ditto "$MACOS/Live Transcription.app" "$APP_LINK"
    /usr/libexec/PlistBuddy -c "Delete :TranscribeProjectRoot" "$APP_LINK/Contents/Info.plist" 2>/dev/null || true
    /usr/libexec/PlistBuddy -c "Add :TranscribeProjectRoot string $ROOT" "$APP_LINK/Contents/Info.plist"
    /usr/bin/codesign --force --deep --sign - "$APP_LINK"
    /usr/bin/touch "$APP_LINK"
fi

echo "Setup complete. Open Live Transcription from Applications, Spotlight or $MACOS."
