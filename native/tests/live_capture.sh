#!/bin/sh
# Run from the KUA workspace after building the two injected KIFACEs and proxies.
set -eu
test "${GITHUB_ACTIONS:-}" = true
kua="$(pwd)"
native="$(cd "$(dirname "$0")/.." && pwd)"
build="$kua/build/blocks-capture"
python="$RUNNER_TEMP/kua-venv/bin/python"
"$python" -m pip install uv==0.13.15
uv="$RUNNER_TEMP/kua-venv/bin/uv"
"$uv" venv --python 3.13 --managed-python "$RUNNER_TEMP/blocks-venv"
export PATH="$RUNNER_TEMP/blocks-venv/bin:$PATH"
python="$RUNNER_TEMP/blocks-venv/bin/python"
"$uv" pip install --python "$python" pybind11==3.1.0 -r tools/python-sdk-codegen-requirements.txt \
    -r "$native/../plugin/kicad-blocks/requirements.txt" psutil portalocker pycparser "pillow>=11,<14"
"$python" -c "from kipy import KiCad"
cmake -S "$native" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DBLOCKS_LIVE_CAPTURE=ON -DFETCHCONTENT_SOURCE_DIR_KUA="$kua" \
    -DKUA_WX_BUILD_CONFIG="$kua/.cache/kicad-build/kua-wx-build-config.json" \
    -DPython3_EXECUTABLE="$python"
cmake --build "$build" --parallel 2
xvfb-run -a -s "-screen 0 1920x1080x24" "$python" "$native/tests/live_capture.py" \
    "$kua" "$build" "$kua/build/blocks-preview-images"
