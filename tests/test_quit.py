"""Quit in Corium's window: a real click, with the program's own event loop. Its own process, without a screen."""

import json
import os
import subprocess
import sys
import textwrap

SCRIPT = """
    import json, sys
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    import iumkit.hotkey, iumkit.outside
    iumkit.hotkey.Hotkey.use = lambda self, text: None
    iumkit.outside.OutsideClicks.start = lambda self: None
    from iumkit.paths import module_root
    from iumkit.store import write_json
    write_json(module_root("corium") / "settings.json", {"bar": False, "arrived": True, "welcomed": True, "shortcut": ""})
    from corium.main import Corium
    corium = Corium(app)
    corium.handle("show")
    def tree(item):
        yield item
        for child in item.childItems():
            yield from tree(child)
    def click():
        button = next(i for i in tree(corium.window.root()) if i.objectName() == "quitButton" and i.isVisible())
        QTest.mouseClick(corium.window.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint())
    QTimer.singleShot(900, click)
    QTimer.singleShot(8000, lambda: app.exit(7))  # the click did nothing
    print(json.dumps(app.exec()), flush=True)
"""


def test_quit_from_the_window(tmp_path):
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent(SCRIPT), encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium"), "PYTHONUTF8": "1"}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout.splitlines()[-1]) == 0
