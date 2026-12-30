#!/usr/bin/env bash
set -euo pipefail

# Repeatable installation script for score_omr (Linux x86_64)
# Installs Python virtualenv + dependencies, Audiveris 5.11.0, MuseScore Studio 4.7.8,
# and portable fontconfig libraries when /etc/fonts is absent.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS_DIR="$ROOT_DIR/.tools"
VENV_DIR="$ROOT_DIR/.venv"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
GH_PREFIX="${GH_PREFIX:-https://gh-proxy.com/}"

mkdir -p "$TOOLS_DIR/downloads" "$TOOLS_DIR/audiveris" "$TOOLS_DIR/musescore"

echo "=== 1. Python virtual environment ==="
if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip wheel -i "$PIP_INDEX_URL"
"$VENV_DIR/bin/pip" install -r "$ROOT_DIR/requirements.txt" -i "$PIP_INDEX_URL"
"$VENV_DIR/bin/pip" install --no-build-isolation --no-deps -e "$ROOT_DIR"

echo "=== 2. Audiveris 5.11.0 (Linux x86_64 portable extract) ==="
if [ ! -x "$TOOLS_DIR/audiveris/opt/audiveris/bin/Audiveris" ]; then
  AUD_DEB="$TOOLS_DIR/downloads/audiveris.deb"
  curl -fL -C - --retry 5 -o "$AUD_DEB" \
    "${GH_PREFIX}https://github.com/Audiveris/audiveris/releases/download/5.11.0/Audiveris-5.11.0-ubuntu22.04-x86_64.deb"
  dpkg-deb -x "$AUD_DEB" "$TOOLS_DIR/audiveris"
fi

echo "=== 3. MuseScore Studio 4.7.8 (Linux x86_64 AppImage extract) ==="
if [ ! -x "$TOOLS_DIR/musescore/squashfs-root/bin/mscore4portable" ]; then
  MS_IMG="$TOOLS_DIR/downloads/musescore.AppImage"
  curl -fL -C - --retry 5 -o "$MS_IMG" \
    "${GH_PREFIX}https://github.com/musescore/MuseScore/releases/download/v4.7.8/MuseScore-Studio-4.7.8.261202124-x86_64.AppImage"
  chmod +x "$MS_IMG"
  (cd "$TOOLS_DIR/musescore" && "$MS_IMG" --appimage-extract >/dev/null)
fi

echo "=== 4. Verify environment via score_omr doctor ==="
"$VENV_DIR/bin/python" -m score_omr doctor
