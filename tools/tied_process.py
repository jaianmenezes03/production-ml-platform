"""Runs a command that never outlives the one who started it, not even one that was killed.

The one who starts it holds the other end of the input. When that end closes, the command and its
children are killed, without a signal that they can handle.
"""

import os
import signal
import subprocess
import sys
import threading
from contextlib import suppress


def kill_with_children(process: "subprocess.Popen[bytes]") -> None:
    if sys.platform == "win32":
        command = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
        subprocess.run(command, capture_output=True, check=False)
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


def main() -> int:
    process = subprocess.Popen(
        sys.argv[1:],
        stdin=subprocess.DEVNULL,
        # A group of its own, so that the children can be killed with it.
        start_new_session=sys.platform != "win32",
    )

    def wait_for_the_end_of_the_input() -> None:
        # Not `sys.stdin`, whose lock would break the end of Python if this is still reading.
        while os.read(0, 1024):
            pass
        kill_with_children(process)

    threading.Thread(target=wait_for_the_end_of_the_input, daemon=True).start()
    try:
        return process.wait()
    finally:
        kill_with_children(process)


if __name__ == "__main__":
    raise SystemExit(main())
