#!/bin/sh
# Run from the KUA workspace with stock KiCad and the KUA test proxies.
set -eu
test "${GITHUB_ACTIONS:-}" = true
kua="$(pwd)"
native="$(cd "$(dirname "$0")/.." && pwd)"
build="$kua/build/blocks-capture"
python="$RUNNER_TEMP/kua-venv/bin/python"
"$python" -m pip install uv==0.13.15
uv="$RUNNER_TEMP/kua-venv/bin/uv"
"$uv" venv --python /usr/bin/python3 "$RUNNER_TEMP/blocks-venv"
export PATH="$RUNNER_TEMP/blocks-venv/bin:$RUNNER_TEMP/kua-venv/bin:$PATH"
python="$RUNNER_TEMP/blocks-venv/bin/python"
"$uv" pip install --python "$python" pybind11==3.1.0 -r tools/python-sdk-codegen-requirements.txt \
    -r "$native/requirements.txt" psutil portalocker pycparser jsonschema "pillow>=11,<14"
"$python" -c "from kipy import KiCad"
# Compile against the distribution interpreter. A runner venv is only
# used to supply build tools, never as the installed worker executable.
build_libs="$("$python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
export PYTHONPATH="$build_libs"
cmake -S "$native" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DBLOCKS_LIVE_CAPTURE=ON -DFETCHCONTENT_SOURCE_DIR_KUA="$kua" \
    -DKUA_WX_BUILD_CONFIG="$kua/.cache/kicad-build/kua-wx-build-config.json" \
    -DPython3_EXECUTABLE=/usr/bin/python3
cmake --build "$build" --parallel 2
unset PYTHONPATH
xvfb-run -a -s "-screen 0 1920x1080x24" "$python" "$native/tests/live_capture.py" \
    "$kua" "$build" "$kua/build/blocks-preview-images"

# Exercise the installer generated for the exact extension used by the editors.
PYTHONPATH="$build_libs" cmake --build "$build" --target kicad_blocks_native_ipc_installer --parallel 2
/usr/bin/python3 -I -B -S "$native/tests/verify_pcm.py" "$build/pcm/kicad_blocks_native.zip"
