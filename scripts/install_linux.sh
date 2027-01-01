#!/usr/bin/env bash
# Build and install KiCad Blocks for the validated stock KiCad package.
# KiCad and all build dependencies must already be installed.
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
  install_linux.sh             Check prerequisites, build and install KiCad Blocks
  install_linux.sh --check     Check prerequisites without changing files
  install_linux.sh --uninstall Remove KiCad Blocks, leaving shared KUA proxies
  install_linux.sh --help      Show this help

Supported target:
  Ubuntu 26.04 x86_64
  KiCad Nightly 202612241626+984d9ebb91
  wxWidgets 3.4.0 built for that KiCad package

KiCad must already be installed. This installer does not install KiCad,
system packages, Python packages, compilers or build tools. It checks all
requirements first and prints the complete missing-dependency list at once.

After the checks pass, it downloads pinned source code, builds the matching
native components, and installs only KiCad Blocks/KUA extension files. Sudo
is requested only for the final write into KiCad's existing plugin directory.

Set KICAD_BLOCKS_PYTHON to select a Python 3.12+ interpreter/environment when
the default python3 does not contain the required KiCad IPC and build modules.
EOF
}

MODE="install"
if [[ "$#" -gt 0 ]]; then
  case "$1" in
    --check ) MODE="check" ;;
    --uninstall ) MODE="uninstall" ;;
    --help|-h ) usage; exit 0 ;;
    * ) usage; die "Unknown argument: $1" ;;
  esac
fi
[[ "$#" -le 1 ]] || die "Only one argument is supported."

if [[ -f /etc/os-release ]]; then
  source /etc/os-release
else
  ID="unknown"
  VERSION_ID="unknown"
  PRETTY_NAME="$(uname -s)"
fi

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
PYTHON="${KICAD_BLOCKS_PYTHON:-$(command -v python3 || true)}"
if [[ -n "$PYTHON" && -x "$PYTHON" ]]; then
  PYTHON_SCRIPTS="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("scripts"))' 2>/dev/null || true)"
  if [[ -n "$PYTHON_SCRIPTS" && -d "$PYTHON_SCRIPTS" ]]; then PATH="$PYTHON_SCRIPTS:$PATH"; fi
fi
export PATH

MISSING=""
add_missing() {
  if [[ -z "$MISSING" ]]; then
    MISSING="$1"
  else
    MISSING="$MISSING"$'\n'"$1"
  fi
}

need_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    add_missing "Command: $1"
  fi
}

package_installed() {
  dpkg -s "$1" 2>/dev/null | grep -q '^Status: install ok installed'

assert_kicad_closed() {
  local process
  for process in kicad kicad-nightly eeschema pcbnew; do
    if pgrep -x "$process" >/dev/null 2>&1; then
      add_missing "Close the running KiCad process: $process"
    fi
  done
}

check_python_environment() {
  if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
    add_missing "Python: a runnable CPython 3.12+ interpreter (or set KICAD_BLOCKS_PYTHON)"
    return
  fi

  local report
  if report="$("$PYTHON" - <<'PY' 2>&1
from importlib import import_module, metadata
from pathlib import Path
import sys
import sysconfig

missing = []
if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
    missing.append(f"CPython 3.12+ required; found {sys.implementation.name} {sys.version.split()[0]}")

modules = (
    "kipy",
    "platformdirs",
    "lark",
    "tomlkit",
    "pygments",
    "litgen",
    "srcml_caller",
    "pybind11",
)
for name in modules:
    try:
        import_module(name)
    except Exception as error:
        missing.append(f"Python module {name}: {error}")

versions = {
    "kicad-python": "0.9.0.dev0",
    "litgen": "0.23.0",
    "srcml-caller": "0.6.1",
    "pybind11": "3.1.0",
    "uv": "0.13.15",
}
for distribution, expected in versions.items():
    try:
        actual = metadata.version(distribution)
    except metadata.PackageNotFoundError:
        missing.append(f"Python distribution {distribution}=={expected}")
    else:
        if actual != expected:
            missing.append(f"Python distribution {distribution}: expected {expected}, found {actual}")

header = Path(sysconfig.get_path("include") or "") / "Python.h"
if not header.is_file():
    missing.append(f"Python development header: {header}")

libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
library_name = sysconfig.get_config_var("LDLIBRARY") or sysconfig.get_config_var("LIBRARY") or ""
if not library_name or not (libdir / library_name).exists():
    missing.append(f"Python development/embed library: {libdir / library_name}")

if missing:
    print("Selected Python environment is incomplete:")
    for item in missing:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"Selected Python environment is ready: {sys.executable} ({sys.version.split()[0]})")
PY
  )"; then
    log "$report"
  else
    add_missing "$report"
  fi
}

check_prerequisites() {
  local pretty_name="${PRETTY_NAME:-unknown}"
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "26.04" ]]; then
    add_missing "Supported operating system: Ubuntu 26.04 x86_64 (found $pretty_name)"
  fi
  if [[ "$(uname -m)" != "x86_64" ]]; then
    add_missing "Supported architecture: x86_64 (found $(uname -m))"
  fi

  for command_name in dpkg dpkg-query grep find git cmake ninja c++ nm readelf wx-config pkg-config pgrep sudo sha256sum sed head uv; do
    need_command "$command_name"
  done
  if command -v uv >/dev/null 2>&1; then
    local uv_version
    uv_version="$(uv --version 2>/dev/null || true)"
    if [[ "$uv_version" != "uv 0.13.15" ]]; then
      add_missing "uv command: expected version 0.13.15 (found ${uv_version:-unavailable})"
    fi
  fi

  if command -v dpkg-query >/dev/null 2>&1; then
    local actual_kicad
    actual_kicad="$(package_version kicad-nightly)"
    if [[ "$actual_kicad" != "$KICAD_PACKAGE_VERSION" ]]; then
      local stable_kicad
      stable_kicad="$(package_version kicad)"
      if [[ -n "$actual_kicad" ]]; then
        add_missing "KiCad Nightly package: expected $KICAD_PACKAGE_VERSION, found $actual_kicad"
      elif [[ -n "$stable_kicad" ]]; then
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION is required; found stable KiCad package $stable_kicad. The installed KiCad will not be replaced."
      else
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION must already be installed. KiCad will not be installed by this script."
      fi
    fi

    local package
    local build_packages="
build-essential
cmake
ninja-build
git
gettext
pkg-config
glslang-tools
libbz2-dev
libcairo2-dev
libglu1-mesa-dev
libgl1-mesa-dev
libglew-dev
libx11-dev
mesa-common-dev
libboost-locale-dev
libglm-dev
libcurl4-openssl-dev
libgtk-3-dev
libngspice0-dev
ngspice-dev
libocct-modeling-algorithms-dev
libocct-modeling-data-dev
libocct-data-exchange-dev
libocct-visualization-dev
libocct-foundation-dev
libocct-ocaf-dev
unixodbc-dev
zlib1g-dev
shared-mime-info
libgit2-dev
libsecret-1-dev
libnng-dev
libprotobuf-dev
protobuf-compiler
swig
libzstd-dev
libspnav-dev
libpoppler-glib-dev
libsqlite3-dev
"
    while IFS= read -r package; do
      [[ -n "$package" ]] || continue
      if ! package_installed "$package"; then
        add_missing "System development package: $package"
      fi
    done <<< "$build_packages"

    local wx_package
    for wx_package in libwxgtk3.4-0 libwxgtk3.4-dev libwxgtk-webview3.4-dev wx3.4-headers; do
      local wx_package_version
      wx_package_version="$(package_version "$wx_package")"
      if [[ "$wx_package_version" != "$WX_SOURCE_VERSION" ]]; then
        add_missing "Matching wxWidgets package: $wx_package version $WX_SOURCE_VERSION (found ${wx_package_version:-not installed})"
      fi
    done
  fi

  if command -v wx-config >/dev/null 2>&1; then
    local wx_version wx_config wx_flags
    wx_version="$(wx-config --version 2>/dev/null || true)"
    wx_config="$(wx-config --selected-config 2>/dev/null || true)"
    wx_flags="$(wx-config --cxxflags 2>/dev/null || true)"
    if [[ "$wx_version" != "3.4.0" ]]; then
      add_missing "wx-config must report wxWidgets 3.4.0 (found ${wx_version:-unavailable})"
    fi
    if [[ "$wx_config" != *gtk3* || "$wx_config" != *unicode* || "$wx_config" != *3.4* ]]; then
      add_missing "wx-config must select the matching GTK3/Unicode wxWidgets 3.4 build (found ${wx_config:-unavailable})"
    fi
    if [[ "$wx_flags" != *"/wx-3.4"* ]]; then
      add_missing "wx-config must use the wxWidgets 3.4 headers from the installed KiCad build"
    fi
  fi

  if command -v find >/dev/null 2>&1; then
    local eeschema_kiface pcbnew_kiface
    eeschema_kiface="$(installed_kiface _eeschema.kiface)"
    pcbnew_kiface="$(installed_kiface _pcbnew.kiface)"
    if [[ -z "$eeschema_kiface" ]]; then
      add_missing "Installed KiCad Eeschema module: _eeschema.kiface"
    fi
    if [[ -z "$pcbnew_kiface" ]]; then
      add_missing "Installed KiCad PCB Editor module: _pcbnew.kiface"
    fi
    if [[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" \
       && "$(dirname "$eeschema_kiface")" != "$(dirname "$pcbnew_kiface")" ]]; then
      add_missing "Eeschema and PCB Editor KIFACE modules must be in the same KiCad installation directory"
    fi
  fi

  if command -v pgrep >/dev/null 2>&1; then
    assert_kicad_closed
  fi

  check_python_environment

  if [[ -z "$MISSING" ]]; then
    log "All prerequisites are present."
    return 0
  fi

  printf '\nKiCad Blocks has not changed your system.\n' >&2
  printf 'The following prerequisites are missing or incompatible:\n' >&2
  printf '%s\n' "$MISSING" | sed 's/^/  - /' >&2
  printf '\nInstall or provide these dependencies manually, then run the same installer again.\n' >&2
  printf 'This installer does not run apt, install KiCad, create a Python environment, or install Python packages.\n' >&2
  return 1
}

if [[ "$MODE" == "uninstall" ]]; then
  [[ -s "$STATE_FILE" ]] || die "No KiCad Blocks installation record was found."
  command -v sudo >/dev/null 2>&1 || die "The sudo command is required to remove the extension from KiCad's installation directory."
  command -v pgrep >/dev/null 2>&1 || die "The pgrep command is required to check whether KiCad is running."
  assert_kicad_closed
  if [[ -n "$MISSING" ]]; then
    printf '%s\n' "$MISSING" >&2
    die "Close the listed running applications before uninstalling."
  fi
  KIFACE_DIR="$(sed -n '1p' "$STATE_FILE")"
  PYTHON="$(sed -n '2p' "$STATE_FILE")"
  KUA_SOURCE="$(sed -n '3p' "$STATE_FILE")"
  [[ -d "$KIFACE_DIR" ]] || die "The recorded KiCad plugin directory no longer exists: $KIFACE_DIR"
  [[ -x "$PYTHON" ]] || die "The Python interpreter used during installation is missing: $PYTHON"
  [[ -f "$KUA_SOURCE/kicad_unstable_api/_plugin_installation.py" ]] || die "The cached KUA source needed for safe removal is missing: $KUA_SOURCE"
  log "Removing KiCad Blocks from the existing KiCad installation"
  sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" - "$KIFACE_DIR" "$EXTENSION_ID" <<'PY'
import sys
from kicad_unstable_api._plugin_installation import uninstall_plugin

print(uninstall_plugin(sys.argv[1], sys.argv[2], uninstall_kua=False))
PY
  rm -f "$STATE_FILE"
  log "KiCad Blocks has been removed. Shared KUA proxies were left installed for other extensions."
  exit 0
fi

if ! check_prerequisites; then
  exit 1
fi

if [[ "$MODE" == "check" ]]; then
  log "Preflight completed. No files were changed."
  exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
  die "Run this installer as your normal desktop user, not as root."
fi

log "Fetching the pinned source revisions"
mkdir -p "$BUILD_ROOT" "$STATE_DIR"

if [[ -d "$SOURCE_DIR/.git" ]]; then
  git -C "$SOURCE_DIR" fetch --depth=1 origin main
  git -C "$SOURCE_DIR" checkout --detach FETCH_HEAD
elif [[ -e "$SOURCE_DIR" ]]; then
  die "The source cache path exists but is not a Git checkout: $SOURCE_DIR"
else
  git clone --depth=1 --branch main "$REPO_URL" "$SOURCE_DIR"
fi

KUA_COMMIT="$(sed -nE 's/^[[:space:]]*GIT_TAG[[:space:]]+([0-9a-f]{40}).*/\1/p' "$SOURCE_DIR/native/CMakeLists.txt" | head -n1)"
[[ "$KUA_COMMIT" == "$KUA_DEFAULT_COMMIT" ]] || die "The repository's KUA source pin changed. Review the installer compatibility pins before using this installer."

fetch_pinned_source() {
  local directory="$1"
  local url="$2"
  local commit="$3"
  if [[ ! -d "$directory/.git" ]]; then
    if [[ -e "$directory" ]]; then
      die "The source cache path exists but is not a Git checkout: $directory"
    fi
    mkdir -p "$directory"
    git -C "$directory" init
    git -C "$directory" remote add origin "$url"
  fi
  git -C "$directory" fetch --depth=1 origin "$commit"
  git -C "$directory" checkout --detach FETCH_HEAD
  [[ "$(git -C "$directory" rev-parse HEAD)" == "$commit" ]] || die "Source checkout did not match the pinned commit: $directory"
}

fetch_pinned_source "$KUA_SOURCE" "$KUA_URL" "$KUA_COMMIT"
fetch_pinned_source "$KICAD_SOURCE" "$KICAD_SOURCE_URL" "$KICAD_SOURCE_SHA"

log "Building matching KUA proxies"
export CMAKE_BUILD_PARALLEL_LEVEL=2
rm -rf "$PROXY_DIR"
mkdir -p "$PROXY_DIR"
"$PYTHON" "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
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

log "Exporting the matching wxWidgets build configuration"
"$PYTHON" "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$WX_BUILD_CONFIG"

log "Building the KiCad Blocks native extension"
cmake -S "$SOURCE_DIR/native" -B "$BLOCKS_BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$PYTHON" \
  -DFETCHCONTENT_SOURCE_DIR_KUA="$KUA_SOURCE"
cmake --build "$BLOCKS_BUILD" --parallel 2

manifest="$BLOCKS_BUILD/plugins/kicad_blocks_native/kua-plugin.toml"
extensions="$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions"
[[ -s "$manifest" ]] || die "The native extension manifest was not produced."
[[ -s "$extensions/kicad_blocks_native.so" ]] || die "The compiled KiCad Blocks extension module is missing."
[[ -s "$extensions/kicad_blocks_native.python.zip" ]] || die "The packaged KiCad Blocks Python archive is missing."
[[ -s "$extensions/kua_python_host.so" ]] || die "The embedded KUA Python host is missing."

eeschema_kiface="$(installed_kiface _eeschema.kiface)"
pcbnew_kiface="$(installed_kiface _pcbnew.kiface)"
[[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" ]] || die "Could not locate both installed KiCad editor modules."
KIFACE_DIR="$(dirname "$eeschema_kiface")"
[[ "$(dirname "$pcbnew_kiface")" == "$KIFACE_DIR" ]] || die "The two KiCad editor modules are not in the same installation directory."
[[ -s "$PROXY_DIR/_eeschema.kiface" && -s "$PROXY_DIR/_pcbnew.kiface" ]] || die "The matching KUA proxy pair is incomplete."

log "Installing KiCad Blocks into the existing KiCad installation"
sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" "$SOURCE_DIR/scripts/install_native.py" \
  --install-dir "$KIFACE_DIR" \
  --proxy-dir "$PROXY_DIR" \
  --manifest "$manifest"
printf '%s\n%s\n%s\n' "$KIFACE_DIR" "$PYTHON" "$KUA_SOURCE" > "$STATE_FILE"

log "Installation complete"
cat <<EOF
KiCad Blocks is installed into the existing KiCad Nightly installation.

Launch KiCad Nightly, enable the KiCad API in Preferences → Plugins in each
editor you use, restart the editor, and open View → Functional Block Library.

To remove KiCad Blocks later, run:
  bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall

No system dependencies or Python packages were installed by this installer.
EOF

}

package_version() {
  if package_installed "$1"; then
    dpkg-query -W -f='%v' "$1" 2>/dev/null || true
  fi
}

installed_kiface() {
  local pattern
  case "$1" in
    _eeschema.kiface) pattern='/_eeschema[.]kiface
  local process
  for process in kicad kicad-nightly eeschema pcbnew; do
    if pgrep -x "$process" >/dev/null 2>&1; then
      add_missing "Close the running KiCad process: $process"
    fi
  done
}

check_python_environment() {
  if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
    add_missing "Python: a runnable CPython 3.12+ interpreter (or set KICAD_BLOCKS_PYTHON)"
    return
  fi

  local report
  if report="$("$PYTHON" - <<'PY' 2>&1
from importlib import import_module, metadata
from pathlib import Path
import sys
import sysconfig

missing = []
if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
    missing.append(f"CPython 3.12+ required; found {sys.implementation.name} {sys.version.split()[0]}")

modules = (
    "kipy",
    "platformdirs",
    "lark",
    "tomlkit",
    "pygments",
    "litgen",
    "srcml_caller",
    "pybind11",
    "uv",
)
for name in modules:
    try:
        import_module(name)
    except Exception as error:
        missing.append(f"Python module {name}: {error}")

versions = {
    "kicad-python": "0.9.0.dev0",
    "litgen": "0.23.0",
    "srcml-caller": "0.6.1",
    "pybind11": "3.1.0",
    "uv": "0.13.15",
}
for distribution, expected in versions.items():
    try:
        actual = metadata.version(distribution)
    except metadata.PackageNotFoundError:
        missing.append(f"Python distribution {distribution}=={expected}")
    else:
        if actual != expected:
            missing.append(f"Python distribution {distribution}: expected {expected}, found {actual}")

header = Path(sysconfig.get_path("include") or "") / "Python.h"
if not header.is_file():
    missing.append(f"Python development header: {header}")

libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
library_name = sysconfig.get_config_var("LDLIBRARY") or sysconfig.get_config_var("LIBRARY") or ""
if not library_name or not (libdir / library_name).exists():
    missing.append(f"Python development/embed library: {libdir / library_name}")

if missing:
    print("Selected Python environment is incomplete:")
    for item in missing:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"Selected Python environment is ready: {sys.executable} ({sys.version.split()[0]})")
PY
  )"; then
    log "$report"
  else
    add_missing "$report"
  fi
}

check_prerequisites() {
  local pretty_name="${PRETTY_NAME:-unknown}"
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "26.04" ]]; then
    add_missing "Supported operating system: Ubuntu 26.04 x86_64 (found $pretty_name)"
  fi
  if [[ "$(uname -m)" != "x86_64" ]]; then
    add_missing "Supported architecture: x86_64 (found $(uname -m))"
  fi

  for command_name in dpkg-query find git cmake ninja c++ nm readelf wx-config pkg-config pgrep sudo sha256sum sed head uv; do
    need_command "$command_name"
  done
  if command -v uv >/dev/null 2>&1; then
    local uv_version
    uv_version="$(uv --version 2>/dev/null | awk '{print $2}' || true)"
    if [[ "$uv_version" != "0.13.15" ]]; then
      add_missing "uv command: expected version 0.13.15 (found ${uv_version:-unavailable})"
    fi
  fi

  if command -v dpkg-query >/dev/null 2>&1; then
    local actual_kicad
    actual_kicad="$(package_version kicad-nightly)"
    if [[ "$actual_kicad" != "$KICAD_PACKAGE_VERSION" ]]; then
      local stable_kicad
      stable_kicad="$(package_version kicad)"
      if [[ -n "$actual_kicad" ]]; then
        add_missing "KiCad Nightly package: expected $KICAD_PACKAGE_VERSION, found $actual_kicad"
      elif [[ -n "$stable_kicad" ]]; then
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION is required; found stable KiCad package $stable_kicad. The installed KiCad will not be replaced."
      else
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION must already be installed. KiCad will not be installed by this script."
      fi
    fi

    local package
    local build_packages="
build-essential
cmake
ninja-build
git
gettext
pkg-config
glslang-tools
libbz2-dev
libcairo2-dev
libglu1-mesa-dev
libgl1-mesa-dev
libglew-dev
libx11-dev
mesa-common-dev
libboost-locale-dev
libglm-dev
libcurl4-openssl-dev
libgtk-3-dev
libngspice0-dev
ngspice-dev
libocct-modeling-algorithms-dev
libocct-modeling-data-dev
libocct-data-exchange-dev
libocct-visualization-dev
libocct-foundation-dev
libocct-ocaf-dev
unixodbc-dev
zlib1g-dev
shared-mime-info
libgit2-dev
libsecret-1-dev
libnng-dev
libprotobuf-dev
protobuf-compiler
swig
libzstd-dev
libspnav-dev
libpoppler-glib-dev
libsqlite3-dev
"
    while IFS= read -r package; do
      [[ -n "$package" ]] || continue
      if ! package_installed "$package"; then
        add_missing "System development package: $package"
      fi
    done <<< "$build_packages"

    local wx_package
    for wx_package in libwxgtk3.4-0 libwxgtk3.4-dev libwxgtk-webview3.4-dev wx3.4-headers; do
      local wx_package_version
      wx_package_version="$(package_version "$wx_package")"
      if [[ "$wx_package_version" != "$WX_SOURCE_VERSION" ]]; then
        add_missing "Matching wxWidgets package: $wx_package version $WX_SOURCE_VERSION (found ${wx_package_version:-not installed})"
      fi
    done
  fi

  if command -v wx-config >/dev/null 2>&1; then
    local wx_version wx_config wx_flags
    wx_version="$(wx-config --version 2>/dev/null || true)"
    wx_config="$(wx-config --selected-config 2>/dev/null || true)"
    wx_flags="$(wx-config --cxxflags 2>/dev/null || true)"
    if [[ "$wx_version" != "3.4.0" ]]; then
      add_missing "wx-config must report wxWidgets 3.4.0 (found ${wx_version:-unavailable})"
    fi
    if [[ "$wx_config" != *gtk3* || "$wx_config" != *unicode* || "$wx_config" != *3.4* ]]; then
      add_missing "wx-config must select the matching GTK3/Unicode wxWidgets 3.4 build (found ${wx_config:-unavailable})"
    fi
    if [[ "$wx_flags" != *"/wx-3.4"* ]]; then
      add_missing "wx-config must use the wxWidgets 3.4 headers from the installed KiCad build"
    fi
  fi

  if command -v find >/dev/null 2>&1; then
    local eeschema_kiface pcbnew_kiface
    eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
    pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
    if [[ -z "$eeschema_kiface" ]]; then
      add_missing "Installed KiCad Eeschema module: _eeschema.kiface"
    fi
    if [[ -z "$pcbnew_kiface" ]]; then
      add_missing "Installed KiCad PCB Editor module: _pcbnew.kiface"
    fi
    if [[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" \
       && "$(dirname "$eeschema_kiface")" != "$(dirname "$pcbnew_kiface")" ]]; then
      add_missing "Eeschema and PCB Editor KIFACE modules must be in the same KiCad installation directory"
    fi
  fi

  if command -v pgrep >/dev/null 2>&1; then
    assert_kicad_closed
  fi

  check_python_environment

  if [[ -z "$MISSING" ]]; then
    log "All prerequisites are present."
    return 0
  fi

  printf '\nKiCad Blocks has not changed your system.\n' >&2
  printf 'The following prerequisites are missing or incompatible:\n' >&2
  printf '%s\n' "$MISSING" | sed 's/^/  - /' >&2
  printf '\nInstall or provide these dependencies manually, then run the same installer again.\n' >&2
  printf 'This installer does not run apt, install KiCad, create a Python environment, or install Python packages.\n' >&2
  return 1
}

if [[ "$MODE" == "uninstall" ]]; then
  [[ -s "$STATE_FILE" ]] || die "No KiCad Blocks installation record was found."
  command -v sudo >/dev/null 2>&1 || die "The sudo command is required to remove the extension from KiCad's installation directory."
  command -v pgrep >/dev/null 2>&1 || die "The pgrep command is required to check whether KiCad is running."
  assert_kicad_closed
  if [[ -n "$MISSING" ]]; then
    printf '%s\n' "$MISSING" >&2
    die "Close the listed running applications before uninstalling."
  fi
  KIFACE_DIR="$(sed -n '1p' "$STATE_FILE")"
  PYTHON="$(sed -n '2p' "$STATE_FILE")"
  KUA_SOURCE="$(sed -n '3p' "$STATE_FILE")"
  [[ -d "$KIFACE_DIR" ]] || die "The recorded KiCad plugin directory no longer exists: $KIFACE_DIR"
  [[ -x "$PYTHON" ]] || die "The Python interpreter used during installation is missing: $PYTHON"
  [[ -f "$KUA_SOURCE/kicad_unstable_api/_plugin_installation.py" ]] || die "The cached KUA source needed for safe removal is missing: $KUA_SOURCE"
  log "Removing KiCad Blocks from the existing KiCad installation"
  sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" - "$KIFACE_DIR" "$EXTENSION_ID" <<'PY'
import sys
from kicad_unstable_api._plugin_installation import uninstall_plugin

print(uninstall_plugin(sys.argv[1], sys.argv[2], uninstall_kua=False))
PY
  rm -f "$STATE_FILE"
  log "KiCad Blocks has been removed. Shared KUA proxies were left installed for other extensions."
  exit 0
fi

if ! check_prerequisites; then
  exit 1
fi

if [[ "$MODE" == "check" ]]; then
  log "Preflight completed. No files were changed."
  exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
  die "Run this installer as your normal desktop user, not as root."
fi

log "Fetching the pinned source revisions"
mkdir -p "$BUILD_ROOT" "$STATE_DIR"

if [[ -d "$SOURCE_DIR/.git" ]]; then
  git -C "$SOURCE_DIR" fetch --depth=1 origin main
  git -C "$SOURCE_DIR" checkout --detach FETCH_HEAD
elif [[ -e "$SOURCE_DIR" ]]; then
  die "The source cache path exists but is not a Git checkout: $SOURCE_DIR"
else
  git clone --depth=1 --branch main "$REPO_URL" "$SOURCE_DIR"
fi

KUA_COMMIT="$(sed -nE 's/^[[:space:]]*GIT_TAG[[:space:]]+([0-9a-f]{40}).*/\1/p' "$SOURCE_DIR/native/CMakeLists.txt" | head -n1)"
[[ "$KUA_COMMIT" == "$KUA_DEFAULT_COMMIT" ]] || die "The repository's KUA source pin changed. Review the installer compatibility pins before using this installer."

fetch_pinned_source() {
  local directory="$1"
  local url="$2"
  local commit="$3"
  if [[ ! -d "$directory/.git" ]]; then
    if [[ -e "$directory" ]]; then
      die "The source cache path exists but is not a Git checkout: $directory"
    fi
    mkdir -p "$directory"
    git -C "$directory" init
    git -C "$directory" remote add origin "$url"
  fi
  git -C "$directory" fetch --depth=1 origin "$commit"
  git -C "$directory" checkout --detach FETCH_HEAD
  [[ "$(git -C "$directory" rev-parse HEAD)" == "$commit" ]] || die "Source checkout did not match the pinned commit: $directory"
}

fetch_pinned_source "$KUA_SOURCE" "$KUA_URL" "$KUA_COMMIT"
fetch_pinned_source "$KICAD_SOURCE" "$KICAD_SOURCE_URL" "$KICAD_SOURCE_SHA"

log "Building matching KUA proxies"
export CMAKE_BUILD_PARALLEL_LEVEL=2
rm -rf "$PROXY_DIR"
mkdir -p "$PROXY_DIR"
"$PYTHON" "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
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

log "Exporting the matching wxWidgets build configuration"
"$PYTHON" "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$WX_BUILD_CONFIG"

log "Building the KiCad Blocks native extension"
cmake -S "$SOURCE_DIR/native" -B "$BLOCKS_BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$PYTHON" \
  -DFETCHCONTENT_SOURCE_DIR_KUA="$KUA_SOURCE"
cmake --build "$BLOCKS_BUILD" --parallel 2

manifest="$BLOCKS_BUILD/plugins/kicad_blocks_native/kua-plugin.toml"
extensions="$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions"
[[ -s "$manifest" ]] || die "The native extension manifest was not produced."
[[ -s "$extensions/kicad_blocks_native.so" ]] || die "The compiled KiCad Blocks extension module is missing."
[[ -s "$extensions/kicad_blocks_native.python.zip" ]] || die "The packaged KiCad Blocks Python archive is missing."
[[ -s "$extensions/kua_python_host.so" ]] || die "The embedded KUA Python host is missing."

eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
[[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" ]] || die "Could not locate both installed KiCad editor modules."
KIFACE_DIR="$(dirname "$eeschema_kiface")"
[[ "$(dirname "$pcbnew_kiface")" == "$KIFACE_DIR" ]] || die "The two KiCad editor modules are not in the same installation directory."
[[ -s "$PROXY_DIR/_eeschema.kiface" && -s "$PROXY_DIR/_pcbnew.kiface" ]] || die "The matching KUA proxy pair is incomplete."

log "Installing KiCad Blocks into the existing KiCad installation"
sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" "$SOURCE_DIR/scripts/install_native.py" \
  --install-dir "$KIFACE_DIR" \
  --proxy-dir "$PROXY_DIR" \
  --manifest "$manifest"
printf '%s\n%s\n%s\n' "$KIFACE_DIR" "$PYTHON" "$KUA_SOURCE" > "$STATE_FILE"

log "Installation complete"
cat <<EOF
KiCad Blocks is installed into the existing KiCad Nightly installation.

Launch KiCad Nightly, enable the KiCad API in Preferences → Plugins in each
editor you use, restart the editor, and open View → Functional Block Library.

To remove KiCad Blocks later, run:
  bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall

No system dependencies or Python packages were installed by this installer.
EOF
 ;;
    _pcbnew.kiface) pattern='/_pcbnew[.]kiface
  local process
  for process in kicad kicad-nightly eeschema pcbnew; do
    if pgrep -x "$process" >/dev/null 2>&1; then
      add_missing "Close the running KiCad process: $process"
    fi
  done
}

check_python_environment() {
  if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
    add_missing "Python: a runnable CPython 3.12+ interpreter (or set KICAD_BLOCKS_PYTHON)"
    return
  fi

  local report
  if report="$("$PYTHON" - <<'PY' 2>&1
from importlib import import_module, metadata
from pathlib import Path
import sys
import sysconfig

missing = []
if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
    missing.append(f"CPython 3.12+ required; found {sys.implementation.name} {sys.version.split()[0]}")

modules = (
    "kipy",
    "platformdirs",
    "lark",
    "tomlkit",
    "pygments",
    "litgen",
    "srcml_caller",
    "pybind11",
    "uv",
)
for name in modules:
    try:
        import_module(name)
    except Exception as error:
        missing.append(f"Python module {name}: {error}")

versions = {
    "kicad-python": "0.9.0.dev0",
    "litgen": "0.23.0",
    "srcml-caller": "0.6.1",
    "pybind11": "3.1.0",
    "uv": "0.13.15",
}
for distribution, expected in versions.items():
    try:
        actual = metadata.version(distribution)
    except metadata.PackageNotFoundError:
        missing.append(f"Python distribution {distribution}=={expected}")
    else:
        if actual != expected:
            missing.append(f"Python distribution {distribution}: expected {expected}, found {actual}")

header = Path(sysconfig.get_path("include") or "") / "Python.h"
if not header.is_file():
    missing.append(f"Python development header: {header}")

libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
library_name = sysconfig.get_config_var("LDLIBRARY") or sysconfig.get_config_var("LIBRARY") or ""
if not library_name or not (libdir / library_name).exists():
    missing.append(f"Python development/embed library: {libdir / library_name}")

if missing:
    print("Selected Python environment is incomplete:")
    for item in missing:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"Selected Python environment is ready: {sys.executable} ({sys.version.split()[0]})")
PY
  )"; then
    log "$report"
  else
    add_missing "$report"
  fi
}

check_prerequisites() {
  local pretty_name="${PRETTY_NAME:-unknown}"
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "26.04" ]]; then
    add_missing "Supported operating system: Ubuntu 26.04 x86_64 (found $pretty_name)"
  fi
  if [[ "$(uname -m)" != "x86_64" ]]; then
    add_missing "Supported architecture: x86_64 (found $(uname -m))"
  fi

  for command_name in dpkg-query find git cmake ninja c++ nm readelf wx-config pkg-config pgrep sudo sha256sum sed head uv; do
    need_command "$command_name"
  done
  if command -v uv >/dev/null 2>&1; then
    local uv_version
    uv_version="$(uv --version 2>/dev/null | awk '{print $2}' || true)"
    if [[ "$uv_version" != "0.13.15" ]]; then
      add_missing "uv command: expected version 0.13.15 (found ${uv_version:-unavailable})"
    fi
  fi

  if command -v dpkg-query >/dev/null 2>&1; then
    local actual_kicad
    actual_kicad="$(package_version kicad-nightly)"
    if [[ "$actual_kicad" != "$KICAD_PACKAGE_VERSION" ]]; then
      local stable_kicad
      stable_kicad="$(package_version kicad)"
      if [[ -n "$actual_kicad" ]]; then
        add_missing "KiCad Nightly package: expected $KICAD_PACKAGE_VERSION, found $actual_kicad"
      elif [[ -n "$stable_kicad" ]]; then
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION is required; found stable KiCad package $stable_kicad. The installed KiCad will not be replaced."
      else
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION must already be installed. KiCad will not be installed by this script."
      fi
    fi

    local package
    local build_packages="
build-essential
cmake
ninja-build
git
gettext
pkg-config
glslang-tools
libbz2-dev
libcairo2-dev
libglu1-mesa-dev
libgl1-mesa-dev
libglew-dev
libx11-dev
mesa-common-dev
libboost-locale-dev
libglm-dev
libcurl4-openssl-dev
libgtk-3-dev
libngspice0-dev
ngspice-dev
libocct-modeling-algorithms-dev
libocct-modeling-data-dev
libocct-data-exchange-dev
libocct-visualization-dev
libocct-foundation-dev
libocct-ocaf-dev
unixodbc-dev
zlib1g-dev
shared-mime-info
libgit2-dev
libsecret-1-dev
libnng-dev
libprotobuf-dev
protobuf-compiler
swig
libzstd-dev
libspnav-dev
libpoppler-glib-dev
libsqlite3-dev
"
    while IFS= read -r package; do
      [[ -n "$package" ]] || continue
      if ! package_installed "$package"; then
        add_missing "System development package: $package"
      fi
    done <<< "$build_packages"

    local wx_package
    for wx_package in libwxgtk3.4-0 libwxgtk3.4-dev libwxgtk-webview3.4-dev wx3.4-headers; do
      local wx_package_version
      wx_package_version="$(package_version "$wx_package")"
      if [[ "$wx_package_version" != "$WX_SOURCE_VERSION" ]]; then
        add_missing "Matching wxWidgets package: $wx_package version $WX_SOURCE_VERSION (found ${wx_package_version:-not installed})"
      fi
    done
  fi

  if command -v wx-config >/dev/null 2>&1; then
    local wx_version wx_config wx_flags
    wx_version="$(wx-config --version 2>/dev/null || true)"
    wx_config="$(wx-config --selected-config 2>/dev/null || true)"
    wx_flags="$(wx-config --cxxflags 2>/dev/null || true)"
    if [[ "$wx_version" != "3.4.0" ]]; then
      add_missing "wx-config must report wxWidgets 3.4.0 (found ${wx_version:-unavailable})"
    fi
    if [[ "$wx_config" != *gtk3* || "$wx_config" != *unicode* || "$wx_config" != *3.4* ]]; then
      add_missing "wx-config must select the matching GTK3/Unicode wxWidgets 3.4 build (found ${wx_config:-unavailable})"
    fi
    if [[ "$wx_flags" != *"/wx-3.4"* ]]; then
      add_missing "wx-config must use the wxWidgets 3.4 headers from the installed KiCad build"
    fi
  fi

  if command -v find >/dev/null 2>&1; then
    local eeschema_kiface pcbnew_kiface
    eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
    pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
    if [[ -z "$eeschema_kiface" ]]; then
      add_missing "Installed KiCad Eeschema module: _eeschema.kiface"
    fi
    if [[ -z "$pcbnew_kiface" ]]; then
      add_missing "Installed KiCad PCB Editor module: _pcbnew.kiface"
    fi
    if [[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" \
       && "$(dirname "$eeschema_kiface")" != "$(dirname "$pcbnew_kiface")" ]]; then
      add_missing "Eeschema and PCB Editor KIFACE modules must be in the same KiCad installation directory"
    fi
  fi

  if command -v pgrep >/dev/null 2>&1; then
    assert_kicad_closed
  fi

  check_python_environment

  if [[ -z "$MISSING" ]]; then
    log "All prerequisites are present."
    return 0
  fi

  printf '\nKiCad Blocks has not changed your system.\n' >&2
  printf 'The following prerequisites are missing or incompatible:\n' >&2
  printf '%s\n' "$MISSING" | sed 's/^/  - /' >&2
  printf '\nInstall or provide these dependencies manually, then run the same installer again.\n' >&2
  printf 'This installer does not run apt, install KiCad, create a Python environment, or install Python packages.\n' >&2
  return 1
}

if [[ "$MODE" == "uninstall" ]]; then
  [[ -s "$STATE_FILE" ]] || die "No KiCad Blocks installation record was found."
  command -v sudo >/dev/null 2>&1 || die "The sudo command is required to remove the extension from KiCad's installation directory."
  command -v pgrep >/dev/null 2>&1 || die "The pgrep command is required to check whether KiCad is running."
  assert_kicad_closed
  if [[ -n "$MISSING" ]]; then
    printf '%s\n' "$MISSING" >&2
    die "Close the listed running applications before uninstalling."
  fi
  KIFACE_DIR="$(sed -n '1p' "$STATE_FILE")"
  PYTHON="$(sed -n '2p' "$STATE_FILE")"
  KUA_SOURCE="$(sed -n '3p' "$STATE_FILE")"
  [[ -d "$KIFACE_DIR" ]] || die "The recorded KiCad plugin directory no longer exists: $KIFACE_DIR"
  [[ -x "$PYTHON" ]] || die "The Python interpreter used during installation is missing: $PYTHON"
  [[ -f "$KUA_SOURCE/kicad_unstable_api/_plugin_installation.py" ]] || die "The cached KUA source needed for safe removal is missing: $KUA_SOURCE"
  log "Removing KiCad Blocks from the existing KiCad installation"
  sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" - "$KIFACE_DIR" "$EXTENSION_ID" <<'PY'
import sys
from kicad_unstable_api._plugin_installation import uninstall_plugin

print(uninstall_plugin(sys.argv[1], sys.argv[2], uninstall_kua=False))
PY
  rm -f "$STATE_FILE"
  log "KiCad Blocks has been removed. Shared KUA proxies were left installed for other extensions."
  exit 0
fi

if ! check_prerequisites; then
  exit 1
fi

if [[ "$MODE" == "check" ]]; then
  log "Preflight completed. No files were changed."
  exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
  die "Run this installer as your normal desktop user, not as root."
fi

log "Fetching the pinned source revisions"
mkdir -p "$BUILD_ROOT" "$STATE_DIR"

if [[ -d "$SOURCE_DIR/.git" ]]; then
  git -C "$SOURCE_DIR" fetch --depth=1 origin main
  git -C "$SOURCE_DIR" checkout --detach FETCH_HEAD
elif [[ -e "$SOURCE_DIR" ]]; then
  die "The source cache path exists but is not a Git checkout: $SOURCE_DIR"
else
  git clone --depth=1 --branch main "$REPO_URL" "$SOURCE_DIR"
fi

KUA_COMMIT="$(sed -nE 's/^[[:space:]]*GIT_TAG[[:space:]]+([0-9a-f]{40}).*/\1/p' "$SOURCE_DIR/native/CMakeLists.txt" | head -n1)"
[[ "$KUA_COMMIT" == "$KUA_DEFAULT_COMMIT" ]] || die "The repository's KUA source pin changed. Review the installer compatibility pins before using this installer."

fetch_pinned_source() {
  local directory="$1"
  local url="$2"
  local commit="$3"
  if [[ ! -d "$directory/.git" ]]; then
    if [[ -e "$directory" ]]; then
      die "The source cache path exists but is not a Git checkout: $directory"
    fi
    mkdir -p "$directory"
    git -C "$directory" init
    git -C "$directory" remote add origin "$url"
  fi
  git -C "$directory" fetch --depth=1 origin "$commit"
  git -C "$directory" checkout --detach FETCH_HEAD
  [[ "$(git -C "$directory" rev-parse HEAD)" == "$commit" ]] || die "Source checkout did not match the pinned commit: $directory"
}

fetch_pinned_source "$KUA_SOURCE" "$KUA_URL" "$KUA_COMMIT"
fetch_pinned_source "$KICAD_SOURCE" "$KICAD_SOURCE_URL" "$KICAD_SOURCE_SHA"

log "Building matching KUA proxies"
export CMAKE_BUILD_PARALLEL_LEVEL=2
rm -rf "$PROXY_DIR"
mkdir -p "$PROXY_DIR"
"$PYTHON" "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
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

log "Exporting the matching wxWidgets build configuration"
"$PYTHON" "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$WX_BUILD_CONFIG"

log "Building the KiCad Blocks native extension"
cmake -S "$SOURCE_DIR/native" -B "$BLOCKS_BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$PYTHON" \
  -DFETCHCONTENT_SOURCE_DIR_KUA="$KUA_SOURCE"
cmake --build "$BLOCKS_BUILD" --parallel 2

manifest="$BLOCKS_BUILD/plugins/kicad_blocks_native/kua-plugin.toml"
extensions="$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions"
[[ -s "$manifest" ]] || die "The native extension manifest was not produced."
[[ -s "$extensions/kicad_blocks_native.so" ]] || die "The compiled KiCad Blocks extension module is missing."
[[ -s "$extensions/kicad_blocks_native.python.zip" ]] || die "The packaged KiCad Blocks Python archive is missing."
[[ -s "$extensions/kua_python_host.so" ]] || die "The embedded KUA Python host is missing."

eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
[[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" ]] || die "Could not locate both installed KiCad editor modules."
KIFACE_DIR="$(dirname "$eeschema_kiface")"
[[ "$(dirname "$pcbnew_kiface")" == "$KIFACE_DIR" ]] || die "The two KiCad editor modules are not in the same installation directory."
[[ -s "$PROXY_DIR/_eeschema.kiface" && -s "$PROXY_DIR/_pcbnew.kiface" ]] || die "The matching KUA proxy pair is incomplete."

log "Installing KiCad Blocks into the existing KiCad installation"
sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" "$SOURCE_DIR/scripts/install_native.py" \
  --install-dir "$KIFACE_DIR" \
  --proxy-dir "$PROXY_DIR" \
  --manifest "$manifest"
printf '%s\n%s\n%s\n' "$KIFACE_DIR" "$PYTHON" "$KUA_SOURCE" > "$STATE_FILE"

log "Installation complete"
cat <<EOF
KiCad Blocks is installed into the existing KiCad Nightly installation.

Launch KiCad Nightly, enable the KiCad API in Preferences → Plugins in each
editor you use, restart the editor, and open View → Functional Block Library.

To remove KiCad Blocks later, run:
  bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall

No system dependencies or Python packages were installed by this installer.
EOF
 ;;
    *) return 2 ;;
  esac
  dpkg -L kicad-nightly 2>/dev/null | grep -E "$pattern" | head -n1 || true
}

assert_kicad_closed() {
  local process
  for process in kicad kicad-nightly eeschema pcbnew; do
    if pgrep -x "$process" >/dev/null 2>&1; then
      add_missing "Close the running KiCad process: $process"
    fi
  done
}

check_python_environment() {
  if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
    add_missing "Python: a runnable CPython 3.12+ interpreter (or set KICAD_BLOCKS_PYTHON)"
    return
  fi

  local report
  if report="$("$PYTHON" - <<'PY' 2>&1
from importlib import import_module, metadata
from pathlib import Path
import sys
import sysconfig

missing = []
if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
    missing.append(f"CPython 3.12+ required; found {sys.implementation.name} {sys.version.split()[0]}")

modules = (
    "kipy",
    "platformdirs",
    "lark",
    "tomlkit",
    "pygments",
    "litgen",
    "srcml_caller",
    "pybind11",
    "uv",
)
for name in modules:
    try:
        import_module(name)
    except Exception as error:
        missing.append(f"Python module {name}: {error}")

versions = {
    "kicad-python": "0.9.0.dev0",
    "litgen": "0.23.0",
    "srcml-caller": "0.6.1",
    "pybind11": "3.1.0",
    "uv": "0.13.15",
}
for distribution, expected in versions.items():
    try:
        actual = metadata.version(distribution)
    except metadata.PackageNotFoundError:
        missing.append(f"Python distribution {distribution}=={expected}")
    else:
        if actual != expected:
            missing.append(f"Python distribution {distribution}: expected {expected}, found {actual}")

header = Path(sysconfig.get_path("include") or "") / "Python.h"
if not header.is_file():
    missing.append(f"Python development header: {header}")

libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
library_name = sysconfig.get_config_var("LDLIBRARY") or sysconfig.get_config_var("LIBRARY") or ""
if not library_name or not (libdir / library_name).exists():
    missing.append(f"Python development/embed library: {libdir / library_name}")

if missing:
    print("Selected Python environment is incomplete:")
    for item in missing:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"Selected Python environment is ready: {sys.executable} ({sys.version.split()[0]})")
PY
  )"; then
    log "$report"
  else
    add_missing "$report"
  fi
}

check_prerequisites() {
  local pretty_name="${PRETTY_NAME:-unknown}"
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "26.04" ]]; then
    add_missing "Supported operating system: Ubuntu 26.04 x86_64 (found $pretty_name)"
  fi
  if [[ "$(uname -m)" != "x86_64" ]]; then
    add_missing "Supported architecture: x86_64 (found $(uname -m))"
  fi

  for command_name in dpkg-query find git cmake ninja c++ nm readelf wx-config pkg-config pgrep sudo sha256sum sed head uv; do
    need_command "$command_name"
  done
  if command -v uv >/dev/null 2>&1; then
    local uv_version
    uv_version="$(uv --version 2>/dev/null | awk '{print $2}' || true)"
    if [[ "$uv_version" != "0.13.15" ]]; then
      add_missing "uv command: expected version 0.13.15 (found ${uv_version:-unavailable})"
    fi
  fi

  if command -v dpkg-query >/dev/null 2>&1; then
    local actual_kicad
    actual_kicad="$(package_version kicad-nightly)"
    if [[ "$actual_kicad" != "$KICAD_PACKAGE_VERSION" ]]; then
      local stable_kicad
      stable_kicad="$(package_version kicad)"
      if [[ -n "$actual_kicad" ]]; then
        add_missing "KiCad Nightly package: expected $KICAD_PACKAGE_VERSION, found $actual_kicad"
      elif [[ -n "$stable_kicad" ]]; then
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION is required; found stable KiCad package $stable_kicad. The installed KiCad will not be replaced."
      else
        add_missing "KiCad Nightly $KICAD_PACKAGE_VERSION must already be installed. KiCad will not be installed by this script."
      fi
    fi

    local package
    local build_packages="
build-essential
cmake
ninja-build
git
gettext
pkg-config
glslang-tools
libbz2-dev
libcairo2-dev
libglu1-mesa-dev
libgl1-mesa-dev
libglew-dev
libx11-dev
mesa-common-dev
libboost-locale-dev
libglm-dev
libcurl4-openssl-dev
libgtk-3-dev
libngspice0-dev
ngspice-dev
libocct-modeling-algorithms-dev
libocct-modeling-data-dev
libocct-data-exchange-dev
libocct-visualization-dev
libocct-foundation-dev
libocct-ocaf-dev
unixodbc-dev
zlib1g-dev
shared-mime-info
libgit2-dev
libsecret-1-dev
libnng-dev
libprotobuf-dev
protobuf-compiler
swig
libzstd-dev
libspnav-dev
libpoppler-glib-dev
libsqlite3-dev
"
    while IFS= read -r package; do
      [[ -n "$package" ]] || continue
      if ! package_installed "$package"; then
        add_missing "System development package: $package"
      fi
    done <<< "$build_packages"

    local wx_package
    for wx_package in libwxgtk3.4-0 libwxgtk3.4-dev libwxgtk-webview3.4-dev wx3.4-headers; do
      local wx_package_version
      wx_package_version="$(package_version "$wx_package")"
      if [[ "$wx_package_version" != "$WX_SOURCE_VERSION" ]]; then
        add_missing "Matching wxWidgets package: $wx_package version $WX_SOURCE_VERSION (found ${wx_package_version:-not installed})"
      fi
    done
  fi

  if command -v wx-config >/dev/null 2>&1; then
    local wx_version wx_config wx_flags
    wx_version="$(wx-config --version 2>/dev/null || true)"
    wx_config="$(wx-config --selected-config 2>/dev/null || true)"
    wx_flags="$(wx-config --cxxflags 2>/dev/null || true)"
    if [[ "$wx_version" != "3.4.0" ]]; then
      add_missing "wx-config must report wxWidgets 3.4.0 (found ${wx_version:-unavailable})"
    fi
    if [[ "$wx_config" != *gtk3* || "$wx_config" != *unicode* || "$wx_config" != *3.4* ]]; then
      add_missing "wx-config must select the matching GTK3/Unicode wxWidgets 3.4 build (found ${wx_config:-unavailable})"
    fi
    if [[ "$wx_flags" != *"/wx-3.4"* ]]; then
      add_missing "wx-config must use the wxWidgets 3.4 headers from the installed KiCad build"
    fi
  fi

  if command -v find >/dev/null 2>&1; then
    local eeschema_kiface pcbnew_kiface
    eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
    pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
    if [[ -z "$eeschema_kiface" ]]; then
      add_missing "Installed KiCad Eeschema module: _eeschema.kiface"
    fi
    if [[ -z "$pcbnew_kiface" ]]; then
      add_missing "Installed KiCad PCB Editor module: _pcbnew.kiface"
    fi
    if [[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" \
       && "$(dirname "$eeschema_kiface")" != "$(dirname "$pcbnew_kiface")" ]]; then
      add_missing "Eeschema and PCB Editor KIFACE modules must be in the same KiCad installation directory"
    fi
  fi

  if command -v pgrep >/dev/null 2>&1; then
    assert_kicad_closed
  fi

  check_python_environment

  if [[ -z "$MISSING" ]]; then
    log "All prerequisites are present."
    return 0
  fi

  printf '\nKiCad Blocks has not changed your system.\n' >&2
  printf 'The following prerequisites are missing or incompatible:\n' >&2
  printf '%s\n' "$MISSING" | sed 's/^/  - /' >&2
  printf '\nInstall or provide these dependencies manually, then run the same installer again.\n' >&2
  printf 'This installer does not run apt, install KiCad, create a Python environment, or install Python packages.\n' >&2
  return 1
}

if [[ "$MODE" == "uninstall" ]]; then
  [[ -s "$STATE_FILE" ]] || die "No KiCad Blocks installation record was found."
  command -v sudo >/dev/null 2>&1 || die "The sudo command is required to remove the extension from KiCad's installation directory."
  command -v pgrep >/dev/null 2>&1 || die "The pgrep command is required to check whether KiCad is running."
  assert_kicad_closed
  if [[ -n "$MISSING" ]]; then
    printf '%s\n' "$MISSING" >&2
    die "Close the listed running applications before uninstalling."
  fi
  KIFACE_DIR="$(sed -n '1p' "$STATE_FILE")"
  PYTHON="$(sed -n '2p' "$STATE_FILE")"
  KUA_SOURCE="$(sed -n '3p' "$STATE_FILE")"
  [[ -d "$KIFACE_DIR" ]] || die "The recorded KiCad plugin directory no longer exists: $KIFACE_DIR"
  [[ -x "$PYTHON" ]] || die "The Python interpreter used during installation is missing: $PYTHON"
  [[ -f "$KUA_SOURCE/kicad_unstable_api/_plugin_installation.py" ]] || die "The cached KUA source needed for safe removal is missing: $KUA_SOURCE"
  log "Removing KiCad Blocks from the existing KiCad installation"
  sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" - "$KIFACE_DIR" "$EXTENSION_ID" <<'PY'
import sys
from kicad_unstable_api._plugin_installation import uninstall_plugin

print(uninstall_plugin(sys.argv[1], sys.argv[2], uninstall_kua=False))
PY
  rm -f "$STATE_FILE"
  log "KiCad Blocks has been removed. Shared KUA proxies were left installed for other extensions."
  exit 0
fi

if ! check_prerequisites; then
  exit 1
fi

if [[ "$MODE" == "check" ]]; then
  log "Preflight completed. No files were changed."
  exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
  die "Run this installer as your normal desktop user, not as root."
fi

log "Fetching the pinned source revisions"
mkdir -p "$BUILD_ROOT" "$STATE_DIR"

if [[ -d "$SOURCE_DIR/.git" ]]; then
  git -C "$SOURCE_DIR" fetch --depth=1 origin main
  git -C "$SOURCE_DIR" checkout --detach FETCH_HEAD
elif [[ -e "$SOURCE_DIR" ]]; then
  die "The source cache path exists but is not a Git checkout: $SOURCE_DIR"
else
  git clone --depth=1 --branch main "$REPO_URL" "$SOURCE_DIR"
fi

KUA_COMMIT="$(sed -nE 's/^[[:space:]]*GIT_TAG[[:space:]]+([0-9a-f]{40}).*/\1/p' "$SOURCE_DIR/native/CMakeLists.txt" | head -n1)"
[[ "$KUA_COMMIT" == "$KUA_DEFAULT_COMMIT" ]] || die "The repository's KUA source pin changed. Review the installer compatibility pins before using this installer."

fetch_pinned_source() {
  local directory="$1"
  local url="$2"
  local commit="$3"
  if [[ ! -d "$directory/.git" ]]; then
    if [[ -e "$directory" ]]; then
      die "The source cache path exists but is not a Git checkout: $directory"
    fi
    mkdir -p "$directory"
    git -C "$directory" init
    git -C "$directory" remote add origin "$url"
  fi
  git -C "$directory" fetch --depth=1 origin "$commit"
  git -C "$directory" checkout --detach FETCH_HEAD
  [[ "$(git -C "$directory" rev-parse HEAD)" == "$commit" ]] || die "Source checkout did not match the pinned commit: $directory"
}

fetch_pinned_source "$KUA_SOURCE" "$KUA_URL" "$KUA_COMMIT"
fetch_pinned_source "$KICAD_SOURCE" "$KICAD_SOURCE_URL" "$KICAD_SOURCE_SHA"

log "Building matching KUA proxies"
export CMAKE_BUILD_PARALLEL_LEVEL=2
rm -rf "$PROXY_DIR"
mkdir -p "$PROXY_DIR"
"$PYTHON" "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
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

log "Exporting the matching wxWidgets build configuration"
"$PYTHON" "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$WX_BUILD_CONFIG"

log "Building the KiCad Blocks native extension"
cmake -S "$SOURCE_DIR/native" -B "$BLOCKS_BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$PYTHON" \
  -DFETCHCONTENT_SOURCE_DIR_KUA="$KUA_SOURCE"
cmake --build "$BLOCKS_BUILD" --parallel 2

manifest="$BLOCKS_BUILD/plugins/kicad_blocks_native/kua-plugin.toml"
extensions="$BLOCKS_BUILD/plugins/kicad_blocks_native/native/extensions"
[[ -s "$manifest" ]] || die "The native extension manifest was not produced."
[[ -s "$extensions/kicad_blocks_native.so" ]] || die "The compiled KiCad Blocks extension module is missing."
[[ -s "$extensions/kicad_blocks_native.python.zip" ]] || die "The packaged KiCad Blocks Python archive is missing."
[[ -s "$extensions/kua_python_host.so" ]] || die "The embedded KUA Python host is missing."

eeschema_kiface="$(find /usr/lib /usr/local/lib -name _eeschema.kiface -print -quit 2>/dev/null || true)"
pcbnew_kiface="$(find /usr/lib /usr/local/lib -name _pcbnew.kiface -print -quit 2>/dev/null || true)"
[[ -n "$eeschema_kiface" && -n "$pcbnew_kiface" ]] || die "Could not locate both installed KiCad editor modules."
KIFACE_DIR="$(dirname "$eeschema_kiface")"
[[ "$(dirname "$pcbnew_kiface")" == "$KIFACE_DIR" ]] || die "The two KiCad editor modules are not in the same installation directory."
[[ -s "$PROXY_DIR/_eeschema.kiface" && -s "$PROXY_DIR/_pcbnew.kiface" ]] || die "The matching KUA proxy pair is incomplete."

log "Installing KiCad Blocks into the existing KiCad installation"
sudo env "PYTHONPATH=$KUA_SOURCE" "$PYTHON" "$SOURCE_DIR/scripts/install_native.py" \
  --install-dir "$KIFACE_DIR" \
  --proxy-dir "$PROXY_DIR" \
  --manifest "$manifest"
printf '%s\n%s\n%s\n' "$KIFACE_DIR" "$PYTHON" "$KUA_SOURCE" > "$STATE_FILE"

log "Installation complete"
cat <<EOF
KiCad Blocks is installed into the existing KiCad Nightly installation.

Launch KiCad Nightly, enable the KiCad API in Preferences → Plugins in each
editor you use, restart the editor, and open View → Functional Block Library.

To remove KiCad Blocks later, run:
  bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall

No system dependencies or Python packages were installed by this installer.
EOF
