"""The strip: which windows lean against the bar, and what the bar windows are told."""

import json
import os
import subprocess
import sys
import textwrap
import time

import pytest
from PySide6.QtCore import QCoreApplication

from corium.strip import NOTICES, Strip, Win32, against, leaning

MONITOR = (0, 0, 2560, 1600)
WORK = (0, 54, 2560, 1600)  # the bar holds the top 54 physical pixels


def test_which_windows_lean_against_the_bar():
    assert against((-8, 46, 2568, 1608), WORK, True)                 # maximised
    assert against((0, 54, 1280, 1600), WORK, False)                 # snapped to the left half
    assert against((1280, 55, 2560, 900), WORK, False)               # a quarter, a pixel off
    assert not against((200, 300, 1400, 1100), WORK, False)          # a window in the middle
    assert not against((0, 54, 600, 1600), WORK, False)              # too narrow
    assert not against((0, 54, 2560, 500), WORK, False)              # too short
    assert not against((2600, 54, 4000, 1600), WORK, True)           # on another screen
    assert not against((0, 0, 2560, 1600), WORK, False)              # full screen: the bar goes behind it instead


def test_only_while_the_bar_holds_the_top():
    windows = [((-8, 46, 2568, 1608), True)]
    assert leaning(windows, MONITOR, WORK)
    assert not leaning(windows, MONITOR, MONITOR)                    # the bar holds nothing: no strip
    assert not leaning([], MONITOR, WORK)


class FakeWindows:
    def __init__(self):
        self.open = []

    def windows(self):
        return self.open

    def screen(self, hwnd):
        return MONITOR, WORK


class FakeBarWindow:
    def __init__(self):
        self.told = []

    def hwnd(self):
        return 1

    def fill_gaps(self, on, at_once):
        self.told.append((on, at_once))


class FakeBar:
    def __init__(self):
        self.shown = [FakeBarWindow()]

    def visible_windows(self):
        return self.shown


def test_the_bar_windows_are_told():
    QCoreApplication.instance() or QCoreApplication([])
    bar, windows = FakeBar(), FakeWindows()
    strip = Strip(bar, windows)
    strip.start()                                                    # the first look: at once, no animation
    windows.open = [((0, 54, 1280, 1600), False)]
    strip.look()
    strip.stop()
    assert bar.shown[0].told == [(False, True), (True, False)]


class HookedWindows(FakeWindows):
    def __init__(self):
        super().__init__()
        self.told = None
        self.unhooked = []

    def hook(self, told):
        self.told = told
        return ["h1", "h2"]

    def unhook(self, hooks):
        self.unhooked = hooks


def test_a_notice_from_windows_looks_at_once():
    app = QCoreApplication.instance() or QCoreApplication([])
    bar, windows = FakeBar(), HookedWindows()
    strip = Strip(bar, windows)
    strip.start()
    windows.open = [((-8, 46, 2568, 1608), True)]
    for _ in range(5):          # a burst of notices: one look
        windows.told()
    end = time.monotonic() + 0.1
    while time.monotonic() < end:
        app.processEvents()
    strip.stop()
    assert bar.shown[0].told == [(False, True), (True, False)]   # well before the next look of its own, a second later
    assert windows.unhooked == ["h1", "h2"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_hooks_go_in_and_out():
    QCoreApplication.instance() or QCoreApplication([])
    win32 = Win32()
    hooks = win32.hook(lambda: None)
    assert len(hooks) == len(NOTICES)
    win32.unhook(hooks)


def test_the_strip_fills_and_empties_in_the_bar(tmp_path):
    """Offscreen, in a process of its own: the strip grows, rests as a plain colour, empties."""
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json, sys, time
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication([])
        warnings = []
        qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
        from iumkit.i18n import I18n
        from iumkit.theme import Theme
        from corium.bar import Bar, BarWindow
        from corium.main import HERE
        bar = Bar(Theme(), I18n(HERE / "lang", "en"))
        window = BarWindow(bar._component, app.primaryScreen())
        window.window.setWidth(1600); window.window.setHeight(36)
        window.window.show()
        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
        def child(name):
            return next(k for k in window.window.contentItem().childItems() if k.objectName() == name)
        events(0.2)
        r = {}
        window.fill_gaps(True)
        events(0.2)
        r["moving"] = [window.window.property("moving"), 0 < window.window.property("fill") < 1]
        both = False
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            app.processEvents()
            both = both or (window.window.property("light") > 0 and window.window.property("fill") < 1)
        r["light while filling"] = both
        events(1.0)
        r["full"] = [window.window.property("fill"), window.window.property("moving"), child("strip").isVisible()]
        window.window.grabWindow().save(sys.argv[1] + "/full.png")
        window.fill_gaps(False)
        events(0.8)
        r["empty"] = [window.window.property("fill"), child("strip").isVisible()]
        window.fill_gaps(True, True)
        events(0.05)
        r["at once"] = [window.window.property("fill"), child("strip").isVisible()]
        r["warnings"] = [w for w in warnings if "qml" in w.lower() or "shader" in w.lower()]
        print(json.dumps(r))
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script), str(tmp_path)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["moving"] == [True, True]
    assert result["light while filling"] is True
    assert result["full"] == [1.0, False, True]
    assert result["empty"] == [0.0, False]
    assert result["at once"] == [1.0, True]
    assert result["warnings"] == [], result["warnings"]
