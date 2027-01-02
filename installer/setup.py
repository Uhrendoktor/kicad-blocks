"""KiCad IPC action. Verify the bundled setup payload before loading any of it."""

import hashlib
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

DIGEST = "@SHA256@"
SYSTEM = "/usr/bin/python3"


def extract(payload, destination):
    data = payload.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("The setup package is damaged. Reinstall it from the original PCM ZIP.")
    with ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(destination)


def main():
    launcher = Path(__file__).resolve()
    # Use the same distribution Python as the packaged native host. exec keeps
    # the parent KiCad PID for KUA discovery, independent of the IPC virtualenv.
    if not sys.flags.isolated or sys.executable != SYSTEM:
        os.execv(SYSTEM, [SYSTEM, "-I", "-B", str(launcher), *sys.argv[1:]])
    with tempfile.TemporaryDirectory(prefix="blocks-setup-") as work:
        root = Path(work)
        extract(launcher.with_name("blocks.zip"), root)
        sys.path.insert(0, work)
        from deploy import apply, discover, finish, show

        if len(sys.argv) == 3 and sys.argv[1] == "--apply":
            apply(sys.argv[2])
            return
        if os.geteuid() == 0:
            raise RuntimeError("Run KiCad Blocks Setup from KiCad as your desktop user.")
        try:
            if len(sys.argv) == 3 and sys.argv[1] == "--wait":
                finish(launcher, sys.argv[2])
                return
            if len(sys.argv) != 1:
                raise ValueError("Unexpected setup arguments.")
            request = discover()
            if request:
                # The editor may close as soon as the action returns. Hand the
                # verified host identities to a detached, unprivileged process.
                subprocess.Popen(
                    [SYSTEM, "-I", "-B", str(launcher), "--wait", request],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                )
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
            show("error", str(error))


if __name__ == "__main__":
    main()
