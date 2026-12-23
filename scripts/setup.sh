#!/usr/bin/env bash
# Sets up the review engine from a fresh clone on an Apple Silicon Mac, or on ARM or x86 Linux (the server).
# Everything goes into vendor/, models/ and .venv/. Safe to run again: finished steps are skipped.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$ROOT/vendor"
LIB="$VENDOR/lib"
MODELS="$ROOT/models"

MORTAL_COMMIT=0cff2b52982be5b1163aa9a62fb01f03ce91e0d2
MIKIRI_COMMIT=ada2a1f42c9b0e01bcd7dc0a29602c396fc17cf5
RUST_VERSION=1.91.1
HF=https://huggingface.co/hhim8826/mortal3-b40c192/resolve/main
MIKIRI_RELEASE=https://github.com/nanomena/mikiri/releases/download/v2612

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'setup: %s\n' "$*" >&2; exit 1; }

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)
    EXT=dylib
    # Python's symbols come from the interpreter that loads the library
    export LIBRIICHI_FLAGS="-C link-arg=-undefined -C link-arg=dynamic_lookup"
    xcode-select -p >/dev/null 2>&1 || die "install Apple's command line tools first: xcode-select --install" ;;
  Linux-aarch64|Linux-x86_64)
    EXT=so
    LIBRIICHI_FLAGS=""
    for tool in git curl cc c++; do
      command -v "$tool" >/dev/null || die "install first: sudo apt install git curl build-essential"
    done ;;
  *) die "this script is for Apple Silicon Macs and Linux on ARM or x86" ;;
esac
command -v uv >/dev/null || die "install uv first: https://docs.astral.sh/uv/"

# checkout DIR URL COMMIT: exactly that commit, without the rest of the history
checkout() {
  local dir=$1 url=$2 commit=$3
  if [[ ! -d "$dir/.git" ]]; then
    [[ ! -e "$dir" ]] || die "$dir exists but is not a git checkout; move it away and try again"
    git init --quiet "$dir"
  fi
  if [[ "$(git -C "$dir" rev-parse --quiet --verify HEAD || true)" == "$commit" ]]; then
    echo "already at $commit: $dir"
    return
  fi
  git -C "$dir" fetch --quiet --depth 1 "$url" "$commit"
  git -C "$dir" checkout --quiet --detach FETCH_HEAD
}

sha_ok() { [[ "$(shasum -a 256 "$1" | cut -d' ' -f1)" == "$2" ]]; }

# model FILE URL SHA256: a file gets its real name only once its checksum matches
model() {
  local file="$MODELS/$1" url=$2 sha=$3
  if [[ -f "$file" ]]; then
    sha_ok "$file" "$sha" || die "$file has the wrong checksum; delete it and try again"
    echo "already there: $1"
    return
  fi
  curl --fail --location --proto '=https' --proto-redir '=https' --retry 2 \
    --output "$file.part" "$url"
  if ! sha_ok "$file.part" "$sha"; then
    rm -f "$file.part"
    die "checksum of $1 does not match; nothing was kept"
  fi
  mv "$file.part" "$file"
}

mkdir -p "$VENDOR" "$LIB" "$MODELS"

say "Python packages"
(cd "$ROOT" && uv sync --frozen)

say "Source code"
# the practice table needs a small hook in Mortal's engine (patches/)
checkout "$VENDOR/Mortal" https://github.com/Equim-chan/Mortal "$MORTAL_COMMIT"
HAND_RS="$VENDOR/Mortal/libriichi/src/arena/hand.rs"
if [[ ! -f "$HAND_RS" ]] || ! grep -q from_board "$HAND_RS"; then  # missing, or before play-outs
  rm -f "$HAND_RS"
  git -C "$VENDOR/Mortal" checkout --quiet -- libriichi/src/arena/mod.rs
  git -C "$VENDOR/Mortal" apply "$ROOT/patches/libriichi-hand.patch"
  rm -f "$LIB/libriichi.so"
fi
checkout "$VENDOR/mikiri" https://github.com/nanomena/mikiri "$MIKIRI_COMMIT"

say "libriichi (Mortal's game engine)"
if [[ -f "$LIB/libriichi.so" ]]; then
  echo "already built"
else
  export RUSTUP_HOME="$VENDOR/toolchain/rustup" CARGO_HOME="$VENDOR/toolchain/cargo"
  if [[ ! -x "$CARGO_HOME/bin/cargo" ]]; then
    mkdir -p "$VENDOR/toolchain"
    curl --fail --silent --show-error --location --proto '=https' \
      --output "$VENDOR/toolchain/rustup-init.sh" https://sh.rustup.rs
    sh "$VENDOR/toolchain/rustup-init.sh" -y --no-modify-path --profile minimal \
      --default-toolchain "$RUST_VERSION"
  fi
  (
    cd "$VENDOR/Mortal"
    PATH="$CARGO_HOME/bin:$PATH" PYO3_PYTHON="$ROOT/.venv/bin/python" \
      RUSTFLAGS="$LIBRIICHI_FLAGS" \
      cargo build -p libriichi --lib --release --locked
  )
  cp "$VENDOR/Mortal/target/release/libriichi.$EXT" "$LIB/libriichi.so.part"
  mv "$LIB/libriichi.so.part" "$LIB/libriichi.so"
fi

say "Mikiri (runs Miai)"
if [[ -f "$LIB/libmikiri_c.$EXT" && -f "$LIB/mikiri.json" ]]; then
  echo "already built"
else
  if command -v cmake >/dev/null; then cmake=(cmake); else cmake=(uvx cmake); fi
  build="$VENDOR/mikiri/build/native"
  "${cmake[@]}" -S "$VENDOR/mikiri" -B "$build" -DCMAKE_BUILD_TYPE=Release
  "${cmake[@]}" --build "$build" --parallel
  cp "$VENDOR/mikiri/mikiri.json" "$LIB/mikiri.json"
  cp "$build/libmikiri_c.$EXT" "$LIB/libmikiri_c.$EXT.part"
  mv "$LIB/libmikiri_c.$EXT.part" "$LIB/libmikiri_c.$EXT"
fi

say "Models (about 150 MB)"
model mortal.pth "$HF/mortal.pth" \
  ec679c428766af25fe2c0520938fffc7047f6c8016e3930f3b6c61fdabe48559
model tenpai.onnx "$HF/tenpai.onnx" \
  50893ddca230bd90c678086bc8e3b9fe229492b5c9f15fe8145149464b8c1cea
model riichi-4p-2612.safetensors "$MIKIRI_RELEASE/riichi-4p-2612.safetensors" \
  00c647edef44bccef45b5df36ee5f2181fc6070bd26253968461dcb3892bae04
model riichi-4p-H-2612.safetensors "$MIKIRI_RELEASE/riichi-4p-H-2612.safetensors" \
  e3dc3a42cfdb15eca6837c9053090e36d111e9603b9b308d05cf6581f870c46d
model MODEL-LICENSE.txt "$MIKIRI_RELEASE/MODEL-LICENSE.txt" \
  b11e4bdff0567412fb02aa0825bf3b4ffed9e3bde3f2703544c394a20b8e2f3b

say "Checking that the judges load"
(cd "$ROOT" && uv run --frozen python -c \
  'from mjtrainer.engine.judges import Miai, Mortal, Reader; Miai(); Mortal(); Reader(); import libriichi')

say "Done. Next: uv run python -m mjtrainer.engine LOG.xml --seat 0"
