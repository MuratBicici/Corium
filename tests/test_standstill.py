"""The windows must not depend on Qt's thread that waits for the screen (see corium/main.py).

This only looks whether the setting reaches Qt's side of the process. The standstill itself needs Windows' real drawing: two
windows, IDXGIFactory1::IsCurrent answering no for a moment, then one of the windows closed.
"""

import os
import subprocess
import sys


def test_no_thread_waits_for_the_screen():
    script = "import corium.main; from PySide6.QtCore import QProcessEnvironment as E; print(E.systemEnvironment().value('QT_D3D_NO_VBLANK_THREAD'))"
    env = {key: value for key, value in os.environ.items() if key != "QT_D3D_NO_VBLANK_THREAD"}
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30, check=False, env=env)
    assert done.stdout.strip() == "1", done.stderr[-800:]
