"""Corium must not use Qt's compiled QML files: names borrowed from a replaced one are lost while it runs."""

import subprocess
import sys

SCRIPT = """
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("QML_DISABLE_DISK_CACHE", None)
if sys.argv[2] == "corium":
    import corium.main
from pathlib import Path
from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
import PySide6.QtQuick
app = QGuiApplication([])
app.setApplicationName(sys.argv[3])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
assert component.create(), component.errorString()
cache = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))
written = list(cache.rglob("*.qmlc"))
for file in written:
    file.unlink()
for folder in (cache / "qmlcache", cache, cache.parent):
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
print("written", len(written), flush=True)
os._exit(0)
"""


def written(tmp_path, who: str) -> str:
    file = tmp_path / "Window.qml"
    file.write_text("import QtQuick\nimport QtQuick.Effects\nItem { MultiEffect {} }\n")
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(file), who, f"ium-test-{tmp_path.name}-{who}"], capture_output=True, text=True, timeout=60, check=False)
    return done.stdout.strip() or done.stderr[-800:]


def test_corium_writes_no_compiled_qml(tmp_path):
    assert written(tmp_path, "plain") == "written 1"  # what Qt does by itself, so that this test can fail
    assert written(tmp_path, "corium") == "written 0"
