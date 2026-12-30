#!/usr/bin/env bash
# Builds the TinyASR library for live transcription (app/live_tiny.py): build-tinyasr.sh <folder>
# Needs Rust (https://rustup.rs), or a private copy of it in build/rust.
set -euo pipefail

ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/app/bin}"
SOURCE="$ROOT/build/tinyasr"
REPOSITORY="https://github.com/dkaraush/tinyasr.git"
# The first commits were under GPL-3.0; this one is under Apache-2.0.
COMMIT="c2e03f26442ab2e4b9e14c3919a85eede2f86d84"

if [ -x "$ROOT/build/rust/cargo/bin/cargo" ]; then
    export RUSTUP_HOME="$ROOT/build/rust/rustup" CARGO_HOME="$ROOT/build/rust/cargo"
    export PATH="$CARGO_HOME/bin:$PATH"
fi
command -v cargo >/dev/null 2>&1 || { echo "Rust (cargo) is missing: https://rustup.rs" >&2; exit 1; }

if [ ! -d "$SOURCE/.git" ]; then
    mkdir -p "$ROOT/build"
    git clone --quiet --filter=blob:none --no-checkout "$REPOSITORY" "$SOURCE"
    git -C "$SOURCE" sparse-checkout set --no-cone '/*' '!/models/' '!/web/'
fi
git -C "$SOURCE" cat-file -e "$COMMIT^{commit}" 2>/dev/null || git -C "$SOURCE" fetch --quiet origin
git -C "$SOURCE" checkout --quiet --detach "$COMMIT"

(cd "$SOURCE" && MACOSX_DEPLOYMENT_TARGET=14.0 \
    cargo rustc --release --lib --features c-api --crate-type cdylib)
mkdir -p "$OUT"
cp "$SOURCE/target/release/libtinyasr.dylib" "$OUT/libtinyasr.dylib"
/usr/bin/install_name_tool -id @rpath/libtinyasr.dylib "$OUT/libtinyasr.dylib"
/usr/bin/codesign --force --sign - "$OUT/libtinyasr.dylib"
