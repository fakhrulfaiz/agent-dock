#!/usr/bin/env bash
# Builds the Windows installer from Linux. Needs uv, npm and Docker. See docs/desktop.md.
set -euo pipefail
cd "$(dirname "$0")"
HERE=$PWD ROOT=$(dirname "$PWD")
export DOCK_BUILD_DIR=${DOCK_BUILD_DIR:-$HOME/agent-dock-build}
PYTHON=3.12.12 UV=0.12.15 GIT=2.56.1.2 GIT_TAG=v2.56.1.windows.2
UV_SHA=477bd99a84e34891f2bd4c9152ddeb74e971accccbc59c0f0301f11f08a32d46
GIT_SHA=e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28
CACHE=$DOCK_BUILD_DIR/cache OUT=$DOCK_BUILD_DIR/resources
mkdir -p "$CACHE"

fetch() { # file, address, checksum
  [ -f "$CACHE/$1" ] || curl -fsSL -o "$CACHE/$1" "$2"
  echo "$3  $CACHE/$1" | sha256sum -c --quiet
}
fetch uv.zip "https://github.com/astral-sh/uv/releases/download/$UV/uv-x86_64-pc-windows-msvc.zip" $UV_SHA
fetch mingit.zip "https://github.com/git-for-windows/git/releases/download/$GIT_TAG/MinGit-$GIT-64-bit.zip" $GIT_SHA
UV_PYTHON_INSTALL_DIR=$DOCK_BUILD_DIR/python uv python install --quiet --no-bin "cpython-$PYTHON-windows-x86_64-none"

rm -rf "$OUT"
mkdir -p "$OUT/uv" "$OUT/git" "$OUT/examples" "$OUT/licenses"
cp -r "$DOCK_BUILD_DIR/python/cpython-$PYTHON-windows-x86_64-none" "$OUT/python"
find "$OUT/python" -type l -delete  # uv adds them for Linux, and the installer cannot hold them
rm -f "$OUT/python/Lib/EXTERNALLY-MANAGED"
python3 -I -m zipfile -e "$CACHE/uv.zip" "$OUT/uv"
python3 -I -m zipfile -e "$CACHE/mingit.zip" "$OUT/git"

# The service and its packages, of the versions in uv.lock.
SITE=$OUT/python/Lib/site-packages
WINDOWS=(--quiet --python-platform x86_64-pc-windows-msvc --python-version 3.12 --target "$SITE")
uv export --quiet --project "$ROOT" --no-dev --no-emit-project --frozen -o "$DOCK_BUILD_DIR/requirements.txt"
uv pip install "${WINDOWS[@]}" --only-binary :all: --require-hashes -r "$DOCK_BUILD_DIR/requirements.txt"
uv build --quiet --wheel --project "$ROOT" -o "$DOCK_BUILD_DIR/wheel" "$ROOT"
uv pip install "${WINDOWS[@]}" --no-deps --reinstall "$DOCK_BUILD_DIR"/wheel/agent_dock-*.whl

# uv does what pip does, and nothing uses these. Small unsigned programs make antivirus programs suspicious. Those in Lib/venv stay: uv makes environments with them.
rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info "$OUT/python/Lib/ensurepip" "$OUT/python/Scripts" "$SITE/bin" "$SITE/pythonwin" "$SITE/win32/pythonservice.exe"

# Two agents to begin with, which need no key.
for one in approve-expense trip-planner; do
  git -C "$ROOT" ls-files -z "agents/$one" | (cd "$ROOT" && xargs -0 cp --parents -t "$DOCK_BUILD_DIR/")
  mv "$DOCK_BUILD_DIR/agents/$one" "$OUT/examples/"
done
rm -r "$DOCK_BUILD_DIR/agents"
cp "$ROOT/LICENSE" "$OUT/licenses/agent-dock.txt"

[ -d node_modules ] || npm install --no-audit --no-fund
rm -rf "$DOCK_BUILD_DIR/dist"
npx electron-builder --config electron-builder.config.mjs --win dir
[ "${1:-}" = unpacked ] && exit
docker run --rm -v "$HERE:/project" -v "$DOCK_BUILD_DIR:$DOCK_BUILD_DIR" -v "$HOME/.cache/electron-builder:/cache" -e ELECTRON_BUILDER_CACHE=/cache -e DOCK_BUILD_DIR="$DOCK_BUILD_DIR" -w /project \
  electronuserland/builder:wine npx electron-builder --config electron-builder.config.mjs --win nsis --prepackaged "$DOCK_BUILD_DIR/dist/win-unpacked"
ls -la "$DOCK_BUILD_DIR"/dist/*.exe
