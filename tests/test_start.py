"""The bar before the modules and before Explorer: pieces that come in one after another, and a taskbar that comes late.

Explorer is made up here: a list of what it was asked, and a work area that follows. Nothing is asked of the real one.
"""

import json
import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

from corium import appbar
from corium.bar import TRIES, Bar, BarWindow


class Shell:
    """Explorer as the bar sees it. `there`: its taskbar's window, 0 for none. `deaf`: it accepts the bar but gives it no room."""

    def __init__(self):
        self.there, self.deaf, self.top, self.asked = 0, False, 0, []

    def SHAppBarMessage(self, message, data):
        self.asked.append(message)
        if message == appbar.ABM_SETPOS and not self.deaf:
            self.top = data._obj.rc.bottom
        elif message == appbar.ABM_REMOVE:
            self.top = 0
        return 1  # also without a taskbar: what it answers says nothing

    def monitor(self, _hwnd):
        info = appbar.MONITORINFO()
        info.rcMonitor = appbar.wintypes.RECT(0, 0, 2560, 1600)
        info.rcWork = appbar.wintypes.RECT(0, self.top, 2560, 1600)
        return info


class Window:
    """What BarWindow needs of its QML window and its screen."""

    def winId(self):
        return 77

    def isVisible(self):
        return True

    def setGeometry(self, rect):
        self.rect = rect

    def setProperty(self, name, value):
        pass


@pytest.fixture
def shell(monkeypatch):
    if not appbar.WINDOWS:
        pytest.skip("only Windows has app bars")
    shell = Shell()
    monkeypatch.setattr(appbar, "shell32", shell)
    monkeypatch.setattr(appbar, "_monitor", shell.monitor)
    monkeypatch.setattr(appbar, "taskbar", lambda: shell.there)
    return shell


def bar_window() -> BarWindow:
    from PySide6.QtCore import QRect

    screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 1707, 1067), devicePixelRatio=lambda: 1.5)
    window = BarWindow(SimpleNamespace(create=Window), screen)
    window.appbar = appbar.AppBar(77)
    window.place()
    return window


def test_a_taskbar_that_comes_after_the_bar(shell):
    window = bar_window()
    window.check()
    assert shell.asked == [] and not window.appbar.registered  # nobody to ask yet; the bar is there all the same
    assert window.window.rect.y() == 0 and window.window.rect.height() == 36
    shell.there = 5  # no TaskbarCreated reached us
    window.check()
    assert window.appbar.held() and shell.top == 54
    asked = len(shell.asked)
    for _ in range(5):
        window.check()
    assert len(shell.asked) == asked  # all is well: nothing moves
    window.appbar.release()


def test_explorer_starts_again_and_nobody_says_so(shell):
    shell.there = 5
    window = bar_window()
    assert window.appbar.held()
    shell.there, shell.top = 0, 0  # it ends
    window.check()
    shell.there = 6
    window.check()
    assert window.appbar.held() and window.appbar.shell == 6
    window.appbar.release()


def test_a_bar_that_was_accepted_but_got_no_room(shell):
    shell.there, shell.deaf = 5, True
    window = bar_window()
    assert window.appbar.registered and not window.appbar.held()  # the answer alone is not believed
    window.check()
    shell.deaf = False
    window.check()
    window.check()
    assert window.appbar.held()
    shell.deaf, shell.top = True, 0
    for _ in range(40):
        window.check()
    assert shell.asked.count(appbar.ABM_NEW) == 2 + TRIES  # it does not go on for ever
    window.appbar.release()


def test_trayium_saying_that_there_is_a_taskbar_moves_nothing(shell):
    """Trayium sends every window TaskbarCreated to get the icons anew. Giving the room back would move the maximised windows."""
    shell.there = 5
    window = bar_window()
    asked = list(shell.asked)
    bar = SimpleNamespace(_windows=[window], _look_closely=lambda: None, check=window.check)
    Bar._register_again(bar)
    assert shell.asked == asked and window.appbar.held()
    shell.there = 6  # and when it is a new one, it is asked
    shell.top = 0
    Bar._register_again(bar)
    assert window.appbar.held() and window.appbar.shell == 6
    window.appbar.release()


def test_only_explorers_taskbar_counts(monkeypatch):
    if not appbar.WINDOWS:
        pytest.skip("only Windows has app bars")
    order = {None: 11, 11: 12, 12: 0}
    monkeypatch.setattr(appbar, "user32", SimpleNamespace(FindWindowExW=lambda _parent, after, _cls, _title: order[after]))
    monkeypatch.setattr(appbar, "_program", {11: "corium.exe", 12: "explorer.exe"}.get)
    assert appbar.taskbar() == 12  # Trayium's window lies in front of it
    monkeypatch.setattr(appbar, "_program", {11: "corium.exe", 12: "trayium.exe"}.get)
    assert appbar.taskbar() == 0


def test_pieces_come_in_without_the_others_moving(tmp_path):
    """In a process of its own, offscreen. The pieces that are there stay the same items, and a piece to come has its place kept."""
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json
        from pathlib import Path
        from PySide6.QtCore import QObject
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQuick import QQuickItem  # so that the rows arrive as items
        app = QGuiApplication([])
        from iumkit.i18n import I18n
        from iumkit.theme import Theme
        from corium.bar import Bar, BarWindow, Piece
        here = Path(__file__).parent
        (here / "en.json").write_text("{}")
        (here / "P.qml").write_text("import QtQuick\\nItem { width: 40; implicitWidth: 40; height: 28; implicitHeight: 28 }")
        modules = {name: QObject() for name in "abcd"}
        def piece(name, order, module=None): return Piece(f"{name}/p", here / "P.qml", "right", order, {"module": module or modules[name]})
        bar = Bar(Theme(), I18n(here))
        window = BarWindow(bar._component, app.primaryScreen())
        row = window.window.property("right")
        def fill(pieces, expected): window.fill(pieces, bar._engine, bar._info, expected)
        def places():
            row.forceLayout()
            names = {id(i[0]): i[3].key for i in window.items} | {id(g[0]): "gap " + k for k, g in window.gaps.items()}
            return [[names[id(i)], i.x()] for i in row.childItems()]
        expected = {"a/p": ("right", 10, 40), "b/p": ("right", 20, 40), "c/p": ("right", 30, 40)}
        fill([], expected)
        out = {"before": places()}
        fill([piece("b", 20)], expected)
        out["one"] = places()
        first = window.items[0][0]
        fill([piece("c", 30), piece("a", 10), piece("b", 20)], expected)
        out["all"], out["same"] = places(), any(i[0] is first for i in window.items)
        fill([piece("c", 30), piece("a", 10), piece("b", 20)], {})
        fill([piece("d", 15), piece("c", 30), piece("a", 10), piece("b", 20)], {})
        out["between"], out["still"] = places(), any(i[0] is first for i in window.items)
        fill([piece("a", 10), piece("b", 20, QObject(app))], {})
        out["again"], out["new"] = places(), all(i[0] is not first for i in window.items)
        out["widths"] = window.widths()
        window.clear()
        out["after"] = len(row.childItems())
        print(json.dumps(out))
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["before"] == [["gap a/p", 0], ["gap b/p", 44], ["gap c/p", 88]]
    assert out["one"] == [["gap a/p", 0], ["b/p", 44], ["gap c/p", 88]]
    assert out["all"] == [["a/p", 0], ["b/p", 44], ["c/p", 88]] and out["same"]
    assert out["between"] == [["a/p", 0], ["d/p", 44], ["b/p", 88], ["c/p", 132]] and out["still"]
    assert out["again"] == [["a/p", 0], ["b/p", 44]] and out["new"]  # a module that was started again brings a new piece
    assert out["after"] == 0
