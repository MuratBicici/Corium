"""The lights around the new year: when they are there, where they hang, and that a window gets them. On Qt's offscreen platform."""

import os
import subprocess
import sys
import textwrap
from datetime import date

import pytest

from corium.lights import in_season


@pytest.mark.parametrize(("day", "there"), [((12, 14), False), ((12, 15), True), ((12, 31), True), ((1, 1), True), ((1, 6), True), ((1, 7), False), ((7, 1), False)])
def test_the_season(day, there):
    assert in_season(date(2026, *day)) is there


def run(tmp_path, text: str) -> None:
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent(text), encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "home")}
    done = subprocess.run([sys.executable, str(script), str(tmp_path)], capture_output=True, text=True, timeout=60, check=False, env=env)
    assert done.stdout.strip().endswith("done"), done.stdout[-1500:] + done.stderr[-1500:]


COMMON = """
    import sys
    from datetime import date
    from pathlib import Path
    from PySide6.QtCore import QObject, QUrl, Signal
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from corium.lights import QML, Lights
    class Settings(QObject):
        changed = Signal(str)
        def __init__(self): super().__init__(); self.on = True
        def get(self, key): return self.on
    day = [date(2026, 12, 31)]
    settings = Settings()
    lights = Lights(settings, today=lambda: day[0])
    def tree(item):
        yield item
        for child in item.childItems(): yield from tree(child)
    def pictures(item): return [i for i in tree(item) if i.inherits("QQuickImage")]
"""


def test_the_bulbs_and_the_calendar(tmp_path):
    run(tmp_path, COMMON + """
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    engine, said = QQmlEngine(), []
    engine.warnings.connect(lambda found: said.extend(w.toString() for w in found))
    engine.rootContext().setContextProperty("lamps", lights)
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(QML)))
    item = component.create(); assert item, component.errorString()
    from PySide6.QtQuick import QQuickItem
    place = QQuickItem(); item.setParentItem(place)  # an item without a place is never visible again once it was hidden
    item.setWidth(840); item.setHeight(36); app.processEvents()
    assert len(pictures(item)) == 10 + 30 * 2  # ten pieces of wire; every bulb dark, and its light
    item.setProperty("rope", True); app.processEvents()  # one bow: a bulb about every 28
    assert len(pictures(item)) == 1 + 30 * 2, len(pictures(item))
    item.setWidth(420); app.processEvents(); assert len(pictures(item)) == 1 + 30 * 2  # it gives way first
    import time
    end = time.monotonic() + 0.4
    while time.monotonic() < end: app.processEvents()
    assert len(pictures(item)) == 1 + 15 * 2  # and then has fewer bulbs
    item.setProperty("room", False); assert not item.isVisible()
    item.setProperty("room", True); assert item.isVisible()
    settings.on = False; settings.changed.emit("lights"); app.processEvents()
    assert not item.isVisible() and not pictures(item)
    settings.on = True; settings.changed.emit("lights"); app.processEvents(); assert item.isVisible() and pictures(item)
    day[0] = date(2027, 1, 7); lights.look(); app.processEvents(); assert not item.isVisible() and not lights.season
    assert not said, said
    print("done")
    """)


def test_a_window_gets_its_lights_when_it_is_made(tmp_path):
    run(tmp_path, COMMON + """
    from iumkit.window import OverlayWindow
    file = Path(sys.argv[1]) / "Main.qml"
    file.write_text('import QtQuick\\nItem { Item { objectName: "card"; x: 10; y: 8; width: 400; height: 300 } }')
    before = OverlayWindow.load
    lights.start(); window = OverlayWindow("Trial", file, {}); assert window.load()
    hung = [i for i in tree(window.root()) if i.metaObject().className().startswith("Lights")]
    assert len(hung) == 1 and (hung[0].x(), hung[0].y(), hung[0].width()) == (10, 8, 400) and pictures(hung[0])
    assert window.load() and len([i for i in tree(window.root()) if i.metaObject().className().startswith("Lights")]) == 1  # only once
    window.unload(); assert window.load()  # made again
    lights.stop(); assert OverlayWindow.load is before
    window.unload(); print("done")
    """)
