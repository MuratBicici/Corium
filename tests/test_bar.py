"""The bar without a screen: the strip it asks Windows for, the order of the pieces, and its QML in Qt's offscreen mode.

Showing the bar and reserving the space need the real screen, so they are tried by hand.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

from iumkit.manifest import Manifest
from PySide6.QtCore import QRect

from corium import bar as bar_module
from corium.appbar import APPBARDATA, band
from corium.bar import BarWindow, Piece, arrange, whole
from corium.main import HERE


def test_strip_along_the_top():
    assert band((0, 0, 2560, 1600), 0, 54) == (0, 0, 2560, 54)
    assert band((-1920, 0, 0, 1080), 40, 36) == (-1920, 40, 0, 76)  # a screen on the left, below another bar
    assert band((0, 0, 800, 30), 0, 54) == (0, 0, 800, 30)  # never past the screen


def test_the_bar_is_a_whole_number_of_screen_pixels_wide(monkeypatch):
    """2560.5 pixels would be stretched over 2561, and every sign in the right capsule would be a little soft."""
    assert [whole(2560, r) for r in (1, 1.25, 1.5, 1.75, 2)] == [2560, 2048, 1708, 1464, 1280]
    assert whole(2560, 1.33) == 0  # none near: today's width stays

    class Window:
        def winId(self): return 1
        def isVisible(self): return False
        def setProperty(self, _name, value): self.over = value
        def setGeometry(self, rect): self.rect = rect

    def placed(area, ratio, *others):
        screen = SimpleNamespace(geometry=lambda: area, devicePixelRatio=lambda: ratio)
        beside = [SimpleNamespace(geometry=lambda o=o: o) for o in others]
        monkeypatch.setattr(bar_module, "QGuiApplication", SimpleNamespace(screens=lambda: [screen, *beside]))
        window = BarWindow(SimpleNamespace(create=Window), screen)
        window.place()
        return window.window.rect.width(), round(window.window.over * ratio, 3)

    here = QRect(0, 0, 1707, 1067)
    assert placed(here, 1.5) == (1708, 2)                                  # 2562 pixels, two of them beyond the edge
    assert placed(here, 1.5, QRect(2560, 0, 1920, 1080)) == (1707, 0)      # there they would show on the other screen
    assert placed(here, 1.5, QRect(-1920, 0, 1920, 1080)) == (1708, 2)     # on the left it is in nobody's way
    assert placed(here, 1.5, QRect(2560, 500, 1920, 1080)) == (1708, 2)    # nor below the bar
    assert placed(QRect(0, 0, 2048, 1280), 1.25) == (2048, 0)


def test_appbardata_has_the_size_windows_expects():
    assert __import__("ctypes").sizeof(APPBARDATA) == (48 if sys.maxsize > 2**32 else 36)


def test_pieces_go_to_their_capsule_in_order():
    pieces = [Piece("b/x", Path("x.qml"), "right", 50), Piece("a/y", Path("y.qml"), "right", 50), Piece("c/z", Path("z.qml"), "right", 10),
              Piece("d/w", Path("w.qml"), "left", 99)]
    placed = arrange(pieces)
    assert [p.key for p in placed["right"]] == ["c/z", "a/y", "b/x"]
    assert [p.key for p in placed["left"]] == ["d/w"] and placed["center"] == []


def test_corium_brings_the_clock_and_the_tasks():
    manifest = Manifest.load(HERE / "module.json")
    assert "bar" in manifest.commands
    assert [(p.id, p.capsule) for p in manifest.bar] == [("button", "left"), ("clock", "center"), ("tasks", "left")]


def test_bar_qml_loads_and_takes_the_pieces(tmp_path):
    """In a process of its own, on Qt's offscreen platform: nothing appears on the screen and the shell is not asked for space."""
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json, time
        from types import SimpleNamespace
        from PySide6.QtCore import QUrl, qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlComponent
        app = QGuiApplication([])
        warnings = []
        qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        from iumkit.theme import Theme
        from corium.bar import Bar, BarWindow
        from corium.main import HERE, pieces_of

        class Host:
            theme = Theme()

        from corium.tasks import Info, Tasks

        class Windows:  # two windows, without asking the real Windows
            u = SimpleNamespace(GetForegroundWindow=lambda: 0)
            open = [2, 1]
            def windows(self): return self.open
            def info(self, h): return Info(True, 0, False, False, f"Window {h}", pid=h)
            def app(self, h, pid): return f"C:/Apps/App{h}.exe"

        class Store:  # the settings Corium keeps for the tasks
            values = {"pinned": [], "order": [], "pins_taken": True}
            def get(self, key): return self.values[key]
            def set(self, key, value): self.values[key] = value

        module = Module(None, Manifest.load(HERE / "module.json"), HERE, host=Host())
        Tasks._icon = lambda self, hwnd: ""
        windows = Windows()
        tasks = Tasks(module.i18n, Store(), win32=windows)
        module.context = lambda: {"tasks": tasks}
        bar = Bar(module.theme, module.i18n)
        window = BarWindow(bar._component, app.primaryScreen())
        window.fill(pieces_of(module), bar._engine, bar._info)
        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
        # Widths of the icons: the Rows around them are laid out only on a shown window, which this one is not
        icons = lambda: [k.width() for k in next(k for k in window.window.property("left").childItems() if k.objectName() == "tasks").childItems() if k.objectName() == "task"]
        tasks.refresh()
        events(0.6)  # they come in by their width
        came = icons()
        windows.open = [2]
        tasks.refresh()
        events(0.6)  # one folds away, then goes
        center = window.window.property("center")
        clock = center.childItems()[0]
        main = QQmlComponent(bar._engine, QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
        result = {"bar": window.ok(), "bar_errors": bar._component.errorString(), "main_errors": main.errorString(),
                  "center": len(center.childItems()), "came": came, "stayed": icons(),
                  "clock": clock.childItems()[0].property("text"), "width": clock.implicitWidth()}
        window.clear()
        result["after"] = len(center.childItems())
        result["warnings"] = [w for w in warnings if "qml" in w.lower()]
        print(json.dumps(result))
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["bar"] and result["bar_errors"] == "" and result["main_errors"] == "", result
    assert result["center"] == 1 and result["after"] == 0
    assert result["came"] == [30, 30] and result["stayed"] == [30]  # two windows, then one
    assert result["warnings"] == [], result["warnings"]
    assert ":" in result["clock"] and result["width"] > 40


def test_icons_slide_to_their_new_place(tmp_path):
    """Offscreen, on a shown window, so the row lays the icons out: one moved to the front, the others slide, none jumps."""
    script = tmp_path / "slide.py"
    script.write_text(textwrap.dedent("""
        import json, time
        from types import SimpleNamespace
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication([])
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        from iumkit.theme import Theme
        from corium.bar import Bar, BarWindow
        from corium.main import HERE, pieces_of
        from corium.tasks import Info, Tasks

        class Host:
            theme = Theme()
        class Windows:
            u = SimpleNamespace(GetForegroundWindow=lambda: 0)
            def windows(self): return [3, 2, 1]
            def info(self, h): return Info(True, 0, False, False, f"Window {h}", pid=h)
            def app(self, h, pid): return f"C:/Apps/App{h}.exe"
        class Store:
            values = {"pinned": [], "order": [], "pins_taken": True}
            def get(self, key): return self.values[key]
            def set(self, key, value): self.values[key] = value

        module = Module(None, Manifest.load(HERE / "module.json"), HERE, host=Host())
        Tasks._icon = lambda self, hwnd: ""
        tasks = Tasks(module.i18n, Store(), win32=Windows())
        module.context = lambda: {"tasks": tasks}
        bar = Bar(module.theme, module.i18n)
        window = BarWindow(bar._component, app.primaryScreen())
        window.fill(pieces_of(module), bar._engine, bar._info)
        window.window.setWidth(800); window.window.setHeight(36)
        window.window.show()
        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
        tasks.refresh(); events(0.5)
        piece = next(k for k in window.window.property("left").childItems() if k.objectName() == "tasks")
        icons = lambda: sorted([k for k in piece.childItems() if k.objectName() == "task"], key=lambda k: k.property("uid"))
        drawn = lambda: [round(k.x() + k.property("slide")) for k in icons()]
        before = drawn()
        tasks.drag("w:3", 0)
        events(0.02)
        first = drawn()
        tasks.drop(); events(0.5)
        bar._windows.append(window)  # where the genie flies to: the icon's place on the screen
        where = {uid: bar.icon_of(uid) for uid in ("w:1", "w:3", "w:9")}
        print(json.dumps({"before": before, "first": first, "after": drawn(), "where": where,
                          "ratio": app.primaryScreen().devicePixelRatio()}))
        window.window.hide()
        window.clear()
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["before"] == [0, 30, 60] and result["after"] == [30, 60, 0], result
    assert all(abs(a - b) < 15 for a, b in zip(result["before"], result["first"], strict=True)), result  # no jump: still near where it was
    one, three, size = result["where"]["w:1"], result["where"]["w:3"], round(16 * result["ratio"])
    assert result["where"]["w:9"] is None and three[2] - three[0] == size and three[3] - three[1] == size
    assert one[0] - three[0] == round(30 * result["ratio"]) and one[1] == three[1]  # the moved icon is first now


def test_the_clock_gives_way_to_a_module_that_fills_the_middle():
    from pathlib import Path

    from corium.bar import Piece
    from corium.main import own_pieces

    mine = [Piece("corium/button", Path("b.qml"), "left", 10), Piece("corium/clock", Path("c.qml"), "center", 50)]
    clock = Piece("kalendium/clock", Path("k.qml"), "center", 50)
    rings = Piece("vitalium/rings", Path("r.qml"), "right", 20)
    assert own_pieces(mine, [rings]) == mine
    assert [p.key for p in own_pieces(mine, [rings, clock])] == ["corium/button"]
    waves = Piece("melodium/waves-left", Path("w.qml"), "center", 40)  # beside the clock, not instead of it
    assert own_pieces(mine, [rings, waves]) == mine
    assert [p.key for p in own_pieces(mine, [waves, clock])] == ["corium/button"]
