#!/usr/bin/env bash
# One-command installer for the currently validated KiCad Blocks target.
# Run as the desktop user, not with sudo:
#   curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh | bash
set -Eeuo pipefail

readonly REPO_URL="https://github.com/Uhrendoktor/kicad-blocks.git"
readonly KUA_URL="https://github.com/Uhrendoktor/kicad-unstable-api.git"
readonly KICAD_SOURCE_URL="https://github.com/KiCad/kicad-source-mirror.git"
readonly KICAD_SOURCE_SHA="984d9ebb915cfca766b15527c391174a8afaab23"
readonly KICAD_PACKAGE_VERSION="202612241626+984d9ebb91~194~ubuntu26.04.1"
readonly WX_SOURCE_VERSION="3.4.0+dfsg-2~kicad26.04.1"
readonly EXTENSION_ID="org.uhrendoktor.kicadblocks"
readonly KUA_DEFAULT_COMMIT="0596d2d934fd480e51c6fbdece58335cd1165f01"

log() { printf '\n[kicad-blocks] %s\n' "$*"; }
die() { printf '\n[kicad-blocks] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
KiCad Blocks installer

Usage:
  install_linux.sh             Install or update KiCad Blocks
  install_linux.sh --uninstall Remove KiCad Blocks and restore its owned files
  install_linux.sh --help      Show this help

Supported target:
  Ubuntu 26.04, x86_64, KiCad nightly 202612241626+984d9ebb91

The installer builds the matching KUA proxies and Blocks extension locally.
It needs an internet connection, sudo access, a C++ build toolchain and a
substantial amount of temporary disk space. Run it as your normal desktop user;
it will ask sudo only when system packages or KiCad editor files need changes.
EOF
}

MODE="install"
if [[ "$#" -gt 0 ]]; then
  case "$1" in
    --uninstall ) MODE="uninstall" ;;
    --help|-h ) usage; exit 0 ;;
    * ) usage; die "Unknown argument: $1" ;;
  esac
fi
[[ "$#" -le 1 ]] || die "Only one argument is supported."
[[ "$(id -u)" -ne 0 ]] || die "Do not run the installer with sudo. Run it as your normal desktop user."
command -v sudo >/dev/null 2>&1 || die "sudo is required to install system packages and KiCad editor modules."

source /etc/os-release
[[ "$ID" == "ubuntu" && "$VERSION_ID" == "26.04" ]] \
  || die "This installer supports Ubuntu 26.04 only. Detected $PRETTY_NAME."
[[ "$(uname -m)" == "x86_64" ]] || die "This installer supports x86_64 only."

DATA_HOME="$HOME/.local/share"
if [[ -v XDG_DATA_HOME && -n "$XDG_DATA_HOME" ]]; then DATA_HOME="$XDG_DATA_HOME"; fi
BUILD_ROOT="$HOME/.cache/kicad-blocks-installer"
if [[ -v KICAD_BLOCKS_BUILD_DIR && -n "$KICAD_BLOCKS_BUILD_DIR" ]]; then BUILD_ROOT="$KICAD_BLOCKS_BUILD_DIR"; fi
STATE_DIR="$DATA_HOME/kicad-blocks"
STATE_FILE="$STATE_DIR/install-dir"
SOURCE_DIR="$BUILD_ROOT/source"
KUA_SOURCE="$BUILD_ROOT/kua-source"
KICAD_SOURCE="$BUILD_ROOT/kicad-source"
KUA_BUILD="$BUILD_ROOT/kua-build"
PROXY_DIR="$BUILD_ROOT/kua-proxies"
BLOCKS_BUILD="$BUILD_ROOT/blocks-build"
WX_BUILD_CONFIG="$KUA_BUILD/kua-wx-build-config.json"
RUNTIME_DIR="$DATA_HOME/kicad-blocks/runtime"
PYTHON="$RUNTIME_DIR/bin/python"

as_root() { sudo "$@"; }

assert_kicad_closed() {
  local process
  for process in kicad eeschema pcbnew; do
    if pgrep -x "$process" >/dev/null 2>&1; then
      die "Close all KiCad project manager, Eeschema and PCB Editor windows, then run the installer again."
    fi
  done
}

if [[ "$MODE" == "uninstall" ]]; then
  [[ -s "$STATE_FILE" ]] || die "No KiCad Blocks installation record was found."
  [[ -x "$PYTHON" ]] || die "The managed Python environment is missing at $PYTHON."
  assert_kicad_closed
  KIFACE_DIR="$(cat "$STATE_FILE")"
  [[ -d "$KIFACE_DIR" ]] || die "The recorded KiCad plugin directory no longer exists: $KIFACE_DIR"
  log "Removing KiCad Blocks from $KIFACE_DIR"
  as_root "$PYTHON" - "$KIFACE_DIR" "$EXTENSION_ID" <<'PY'
import sys
from kicad_unstable_api._plugin_installation import uninstall_plugin

result = uninstall_plugin(sys.argv[1], sys.argv[2], uninstall_kua=False)
print(result)
PY
  rm -f "$STATE_FILE"
  log "KiCad Blocks has been removed. The shared KUA proxies were left installed so other KUA extensions are not broken."
  exit 0
fi

assert_kicad_closed
mkdir -p "$BUILD_ROOT" "$STATE_DIR"

log "Installing build prerequisites"
as_root apt-get update
as_root apt-get install -y --no-install-recommends \
  ca-certificates curl software-properties-common build-essential cmake ninja-build git ccache \
  gettext pkg-config glslang-tools libbz2-dev libcairo2-dev libglu1-mesa-dev \
  libgl1-mesa-dev libglew-dev libx11-dev mesa-common-dev python3-dev python3-venv python3-pip \
  libboost-locale-dev libglm-dev libcurl4-openssl-dev libgtk-3-dev libngspice0-dev ngspice-dev \
  libocct-modeling-algorithms-dev libocct-modeling-data-dev libocct-data-exchange-dev \
  libocct-visualization-dev libocct-foundation-dev libocct-ocaf-dev unixodbc-dev zlib1g-dev \
  shared-mime-info libgit2-dev libsecret-1-dev libnng-dev libprotobuf-dev protobuf-compiler \
  swig libzstd-dev libspnav-dev libpoppler-glib-dev libsqlite3-dev dpkg-dev

log "Enabling KiCad's official nightly package source"
as_root add-apt-repository --yes --enable-source ppa:kicad/kicad-dev-nightly
as_root apt-get update

installed_kicad_version="$(dpkg-query -W -f='%{Version}' kicad-nightly 2>/dev/null || true)"
if [[ "$installed_kicad_version" != "$KICAD_PACKAGE_VERSION" ]]; then
  if [[ -n "$installed_kicad_version" ]]; then
    die "KiCad nightly $installed_kicad_version is installed, but this installer is built for $KICAD_PACKAGE_VERSION. It will not replace an existing KiCad version."
  fi
  log "Installing the tested KiCad nightly package"
  kicad_deb="$BUILD_ROOT/kicad-nightly_$KICAD_PACKAGE_VERSION""_amd64.deb"
  curl --fail --location --retry 3 --retry-delay 2 \
    "https://deb.kicad.org/kicad-dev-nightly/ubuntu/pool/main/k/kicad/$(basename "$kicad_deb")" \
    --output "$kicad_deb"
  [[ "$(dpkg-deb --field "$kicad_deb" Package)" == "kicad-nightly" ]] || die "Downloaded KiCad package has an unexpected package name."
  [[ "$(dpkg-deb --field "$kicad_deb" Version)" == "$KICAD_PACKAGE_VERSION" ]] || die "Downloaded KiCad package has an unexpected version."
  [[ "$(dpkg-deb --field "$kicad_deb" Architecture)" == "amd64" ]] || die "Downloaded KiCad package is not amd64."
  as_root apt-get install -y --no-install-recommends "$kicad_deb"
fi
[[ "$(dpkg-query -W -f='%{Version}' kicad-nightly)" == "$KICAD_PACKAGE_VERSION" ]] \
  || die "The installed KiCad nightly package does not match the tested version."

log "Checking Python and installing matching wxWidgets 3.4 development files"
python3 - <<'PY'
import sys
if sys.version_info < (3, 12):
    raise SystemExit(f"Python 3.12 or newer is required; found {sys.version.split()[0]}")
print(f"Using CPython {sys.version.split()[0]}")
PY

if [[ "$(dpkg-query -W -f='%{Version}' libwxgtk3.4-dev 2>/dev/null || true)" != "$WX_SOURCE_VERSION" \
   || "$(dpkg-query -W -f='%{Version}' libwxgtk-webview3.4-dev 2>/dev/null || true)" != "$WX_SOURCE_VERSION" \
   || "$(dpkg-query -W -f='%{Version}' wx3.4-headers 2>/dev/null || true)" != "$WX_SOURCE_VERSION" ]]; then
  as_root apt-get build-dep -y "wxwidgets3.4=$WX_SOURCE_VERSION"
  wx_work="$BUILD_ROOT/wxwidgets3.4"
  mkdir -p "$wx_work"
  if ! compgen -G "$wx_work/wxwidgets3.4-*" >/dev/null; then
    (cd "$wx_work" && apt-get source "wxwidgets3.4=$WX_SOURCE_VERSION")
  fi
  wx_source_dir="$(find "$wx_work" -mindepth 1 -maxdepth 1 -type d -name 'wxwidgets3.4-*' -print -quit)"
  [[ -n "$wx_source_dir" ]] || die "Could not locate the matching wxWidgets source package."
  (cd "$wx_source_dir" && dpkg-buildpackage -b -us -uc -j2)
  as_root apt-get remove -y libwxgtk3.2-dev libwxgtk-webview3.2-dev || true
  as_root apt-get install -y --no-install-recommends \
    "$wx_work/wx3.4-headers_$WX_SOURCE_VERSION""_all.deb" \
    "$wx_work/libwxgtk3.4-dev_$WX_SOURCE_VERSION""_amd64.deb" \
    "$wx_work/libwxgtk-webview3.4-dev_$WX_SOURCE_VERSION""_amd64.deb"
fi
[[ "$(wx-config --version)" == "3.4.0" ]] || die "wx-config must select the KiCad-matched wxWidgets 3.4.0 development files."

log "Fetching the pinned KiCad and KUA source revisions"
if [[ ! -d "$SOURCE_DIR/.git" ]]; then
  git clone --depth=1 --branch main "$REPO_URL" "$SOURCE_DIR"
else
  git -C "$SOURCE_DIR" fetch --depth=1 origin main
  git -C "$SOURCE_DIR" checkout -B main origin/main
fi

if [[ ! -d "$KICAD_SOURCE/.git" ]]; then
  mkdir -p "$KICAD_SOURCE"
  git -C "$KICAD_SOURCE" init
  git -C "$KICAD_SOURCE" remote add origin "$KICAD_SOURCE_URL"
fi
git -C "$KICAD_SOURCE" fetch --depth=1 origin "$KICAD_SOURCE_SHA"
git -C "$KICAD_SOURCE" checkout --detach FETCH_HEAD
[[ "$(git -C "$KICAD_SOURCE" rev-parse HEAD)" == "$KICAD_SOURCE_SHA" ]] || die "KiCad source checkout did not match the pinned revision."

KUA_COMMIT="$(sed -nE 's/^[[:space:]]*GIT_TAG[[:space:]]+([0-9a-f]{40}).*/\1/p' "$SOURCE_DIR/native/CMakeLists.txt" | head -n1)"
[[ "$KUA_COMMIT" == "$KUA_DEFAULT_COMMIT" ]] || die "The repository's KUA pin changed. Review the installer compatibility pins before using this installer."
if [[ ! -d "$KUA_SOURCE/.git" ]]; then
  mkdir -p "$KUA_SOURCE"
  git -C "$KUA_SOURCE" init
  git -C "$KUA_SOURCE" remote add origin "$KUA_URL"
fi
git -C "$KUA_SOURCE" fetch --depth=1 origin "$KUA_COMMIT"
git -C "$KUA_SOURCE" checkout --detach FETCH_HEAD
[[ "$(git -C "$KUA_SOURCE" rev-parse HEAD)" == "$KUA_COMMIT" ]] || die "KUA source checkout did not match the pinned revision."

log "Building matching KUA editor proxies (this is the longest step)"
# The KUA proxy builder deliberately requires an empty staging directory.
rm -rf "$PROXY_DIR"
mkdir -p "$PROXY_DIR"
export CMAKE_BUILD_PARALLEL_LEVEL=2
export CCACHE_DIR="$BUILD_ROOT/ccache"
export CCACHE_MAXSIZE=2G
cmake -S "$KICAD_SOURCE" -B "$KUA_BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
  -DKICAD_USE_CMAKE_FINDPROTOBUF=ON \
  -DKICAD_USE_PCH=OFF \
  -DKICAD_SCRIPTING_WXPYTHON=OFF \
  -DKICAD_BUILD_QA_TESTS=OFF \
  -DKICAD_BUILD_I18N=OFF \
  -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
  -DKUA_TEST_SCHEMATIC_TOOLS=ON \
  -DCMAKE_PROJECT_INCLUDE="$KUA_SOURCE/cmake/kua-stock-proxies.cmake"
python3 "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
  --kicad-source "$KICAD_SOURCE" \
  --kicad-build "$KUA_BUILD" \
  --output-dir "$PROXY_DIR" \
  --expected-source-sha "$KICAD_SOURCE_SHA"
(
  cd "$PROXY_DIR"
  sha256sum _eeschema.kiface _pcbnew.kiface > SHA256SUMS
  printf 'KiCad package %s\nKiCad source %s\nKUA %s\n' \
    "$KICAD_PACKAGE_VERSION" "$KICAD_SOURCE_SHA" "$KUA_COMMIT" > BUILD.txt
)
python3 "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$WX_BUILD_CONFIG"

log "Preparing the private Python worker environment"
if [[ ! -x "$PYTHON" ]]; then
  mkdir -p "$RUNTIME_DIR"
  python3 -m venv "$RUNTIME_DIR"
fi
"$PYTHON" -m pip install uv==0.13.15 pybind11==3.1.0
"$PYTHON" -m pip install -r "$SOURCE_DIR/native/requirements.txt"
"$PYTHON" -m pip install -r "$KUA_SOURCE/tools/python-sdk-codegen-requirements.txt"
"$PYTHON" -m pip install "$KUA_SOURCE"
"$PYTHON" -c "from kipy import KiCad; import platformdirs, lark, tomlkit, pygments; print('KiCad IPC worker dependencies are ready')"

log "Building the KiCad Blocks native extension"
cmake -S "$SOURCE_DIR/native" -B "$BLOCKS_BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$PYTHON" \
  -DFETCHCONTENT_SOURCE_DIR_KUA="$KUA_SOURCE"
cmake --build "$BLOCKS_BUILD" --parallel 2

manifest="$BLOCKS_BUILD/plugins/kicad_blocks_native/kua-plugin.toml"
[[ -s "$manifest" ]] || die "The native extension manifest was not produced."
[[ -s "$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions/kicad_blocks_native.so" ]] \
  || die "The compiled KiCad Blocks extension module is missing."
[[ -s "$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions/kicad_blocks_native.python.zip" ]] \
  || die "The packaged KiCad Blocks Python archive is missing."
[[ -s "$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions/kua_python_host.so" ]] \
  || die "The embedded KUA Python host is missing."

eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -path '*kicad-nightly*' -print -quit)"
pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -path '*kicad-nightly*' -print -quit)"
[[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" ]] || die "Could not find both KiCad nightly editor modules."
KIFACE_DIR="$(dirname "$eeschema_kiface")"
[[ "$(dirname "$pcbnew_kiface")" == "$KIFACE_DIR" ]] || die "Eeschema and PCB Editor KIFACE modules are not in the same directory."
[[ -s "$PROXY_DIR/_eeschema.kiface" && -s "$PROXY_DIR/_pcbnew.kiface" ]] || die "The matching KUA proxy pair is incomplete."

log "Installing KiCad Blocks into $KIFACE_DIR"
as_root "$PYTHON" "$SOURCE_DIR/scripts/install_native.py" \
  --install-dir "$KIFACE_DIR" \
  --proxy-dir "$PROXY_DIR" \
  --manifest "$manifest"
printf '%s\n' "$KIFACE_DIR" > "$STATE_FILE"

log "Installation complete"
cat <<EOF
KiCad Blocks is installed for:
  Ubuntu 26.04 x86_64
  KiCad nightly $KICAD_PACKAGE_VERSION

The Python worker environment is kept at:
  $RUNTIME_DIR

Launch KiCad nightly. To remove KiCad Blocks later, run:
  bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall

The uninstaller removes Blocks but leaves the shared KUA proxies in place
so another KUA extension is not accidentally disabled.
EOF
