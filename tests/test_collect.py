"""QML's garbage collection must not be cut into steps (see corium/main.py).

This only looks whether the setting reaches Qt's side of the process. The crash itself needs Windows' real drawing and several
modules on the bar: make the bar again five times, then collect.
"""

import subprocess
import sys


def test_the_collection_is_not_cut_into_steps():
    script = "import corium.main; from PySide6.QtCore import QProcessEnvironment as E; print(E.systemEnvironment().value('QV4_GC_TIMELIMIT'))"
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30, check=False)
    assert done.stdout.strip() == "0", done.stderr[-800:]
