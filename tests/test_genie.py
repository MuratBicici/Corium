"""The genie without touching any real window: Windows and the click-through window are played by stand-ins."""

import itertools
import time

from PySide6.QtCore import QCoreApplication

from corium.genie import DURATION, EVENT_OBJECT_LOCATIONCHANGE, EVENT_SYSTEM_MINIMIZEEND, EVENT_SYSTEM_MINIMIZESTART, Genie, count, opacity, strips

FRAME = (100, 300, 900, 800)   # a window, physical pixels
ICON = (40, 10, 64, 34)         # its icon on the bar


def events(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)


def until(check, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if check():
            return True
        time.sleep(0.005)
    return False


class Windows:
    """A stand-in for user32 and dwmapi: remembers what was asked."""

    def __init__(self) -> None:
        self.frames: dict[int, tuple] = {1: FRAME, 2: (0, 0, 400, 400)}
        self.windows, self.downs, self.refuse = {1, 2, 3}, set(), {3}
        self.animations: dict[int, bool] = {}
        self.told = None
        self.unhooked = False
        self.thumbs: dict[int, dict] = {}   # handle -> {"source", "dest", "alive"}
        self.next = 100

    def transitions(self, hwnd, on):
        if hwnd in self.refuse:
            return False
        self.animations[hwnd] = on
        return True

    def frame(self, hwnd):
        return self.frames.get(hwnd)

    def rect(self, hwnd):
        return (0, 0, 2560, 1600)

    def alive(self, hwnd):
        return hwnd in self.windows

    def down(self, hwnd):
        return hwnd in self.downs

    def hook(self, told):
        self.told = told
        return ["hook"]

    def unhook(self, hooks):
        self.unhooked = bool(hooks)

    def register(self, into, source):
        self.next += 1
        self.thumbs[self.next] = {"source": source, "dest": None, "alive": True}
        return self.next

    def unregister(self, handle):
        self.thumbs[handle]["alive"] = False

    def size(self, handle):
        return FRAME[2] - FRAME[0], FRAME[3] - FRAME[1]

    def place(self, handle, dest, src, alpha):
        self.thumbs[handle]["dest"] = dest

    def alpha(self, handle, alpha):
        self.thumbs[handle]["alpha"] = alpha

    def hide(self, handle):
        pass

    def flush(self):
        time.sleep(0.004)

    def alive_thumbs(self):
        return [h for h, t in self.thumbs.items() if t["alive"]]


class Overlay:
    def __init__(self) -> None:
        self.visible = False

    def hwnd(self):
        return 999

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def setGeometry(self, _):
        pass


def make(icon=ICON):
    QCoreApplication.instance() or QCoreApplication([])
    win, overlay = Windows(), Overlay()
    genie = Genie(lambda hwnd: icon, win32=win, overlay=lambda: overlay)
    genie.start()
    genie.track([1, 2, 3])
    return genie, win, overlay


def test_the_shape():
    n = 50
    start = strips(0, FRAME, ICON, n)
    assert start[0][1] == FRAME[1] and start[-1][3] == FRAME[3]  # the window as it was, cut into strips
    assert all((s[0], s[2]) == (FRAME[0], FRAME[2]) for s in start)
    assert all(a[3] == b[1] for a, b in itertools.pairwise(start))  # no gap, no overlap
    end = strips(1, FRAME, ICON, n)
    assert all(ICON[0] <= s[0] and s[2] <= ICON[2] and ICON[1] <= s[1] <= ICON[3] for s in end)  # inside the icon
    middle = strips(0.5, FRAME, ICON, n)
    assert middle[0][2] - middle[0][0] < middle[-1][2] - middle[-1][0]  # nearer the icon, narrower
    assert all(s[1] <= s[3] for s in middle) and all(a[1] <= b[1] for a, b in itertools.pairwise(middle))
    below = (40, 1500, 64, 1524)  # an icon under the window works the same way round
    turned = strips(0.5, FRAME, below, n)
    assert turned[-1][2] - turned[-1][0] < turned[0][2] - turned[0][0]
    assert all(below[0] <= s[0] and s[2] <= below[2] for s in strips(1, FRAME, below, n))
    assert count(FRAME) == round(500 / 5) and count((0, 0, 10, 30)) == 24 and count((0, 0, 10, 5000)) == 220
    assert opacity(0) == 255 and opacity(1) < 120


def test_windows_on_the_bar_lose_their_animation_and_get_it_back():
    genie, win, _ = make()
    assert win.animations == {1: False, 2: False}
    assert genie.ours(1) and genie.ours(2) and not genie.ours(3)  # Windows would not (a program run as administrator)
    genie.track([2])
    assert win.animations[1] is True  # off the bar: as it was
    win.windows.discard(2)
    genie.stop()
    assert win.animations[2] is False and win.unhooked  # closed: nothing to give back
    assert not genie.ours(2)
    win2, overlay = Windows(), Overlay()
    early = Genie(lambda hwnd: ICON, win32=win2, overlay=lambda: overlay)
    early.track([1])  # not started: the bar is not shown
    assert win2.animations == {}


def test_a_window_going_down_flies_into_its_icon():
    genie, win, overlay = make()
    win.told(EVENT_SYSTEM_MINIMIZESTART, 7)  # not on the bar: nothing
    assert not win.thumbs
    win.downs.add(1)
    win.told(EVENT_SYSTEM_MINIMIZESTART, 1)
    assert overlay.visible and len(win.alive_thumbs()) == count(FRAME)
    assert all(t["source"] == 1 for t in win.thumbs.values())
    first = [t["dest"] for t in win.thumbs.values()]
    assert first[0][1] == FRAME[1] and first[-1][3] == FRAME[3]  # it starts where the window was
    began = time.monotonic()
    assert until(lambda: not win.alive_thumbs())
    took = time.monotonic() - began
    assert DURATION * 0.8 < took < DURATION + 0.5, took
    assert all(ICON[0] <= t["dest"][0] and t["dest"][2] <= ICON[2] for t in win.thumbs.values())  # it ended in the icon
    assert until(lambda: not overlay.visible, 1.0)  # the click-through window goes when nothing flies
    genie.stop()


def test_where_the_window_was_is_kept_while_it_is_up():
    genie, win, _ = make()
    win.frames[1] = (200, 200, 700, 600)
    win.told(EVENT_OBJECT_LOCATIONCHANGE, 1)
    assert genie._frames[1] == (200, 200, 700, 600)
    win.downs.add(1)
    win.frames[1] = (-32000, -32000, -31840, -31970)  # where Windows keeps a window that is down
    win.told(EVENT_OBJECT_LOCATIONCHANGE, 1)
    assert genie._frames[1] == (200, 200, 700, 600)
    genie.stop()


def test_coming_out_of_the_icon():
    genie, win, _ = make()
    win.downs.add(1)
    brought = []
    assert genie.rise(1, lambda: brought.append(1))
    events(0.05)
    assert not brought  # not before the genie is out
    assert until(lambda: brought, DURATION + 0.6)
    assert brought == [1] and win.alive_thumbs()  # the window comes up under the strips...
    assert until(lambda: all(t.get("alpha", 255) < 255 for t in win.thumbs.values()), 0.5)  # ...which fade a moment later...
    assert until(lambda: not win.alive_thumbs(), 0.5)  # ...and go
    assert not genie.rise(3, lambda: None)  # not ours: comes up at once
    genie.stop()
    nowhere, _win2, _ = make(icon=None)
    assert not nowhere.rise(1, lambda: None)  # no icon on the bar
    nowhere.stop()


def test_turning_round_midway():
    genie, win, _ = make()
    win.downs.add(1)
    win.told(EVENT_SYSTEM_MINIMIZESTART, 1)
    events(0.15)
    brought = []
    began = time.monotonic()
    assert genie.rise(1, lambda: brought.append(1))
    assert genie.rise(1, lambda: brought.append(2))  # a second click on the way out changes nothing
    assert len(win.thumbs) == count(FRAME)  # the same strips, the other way
    assert until(lambda: brought, 1.0)
    assert brought == [1] and time.monotonic() - began < DURATION * 0.6
    genie.stop()


def test_up_again_while_going_down():
    genie, win, _ = make()
    win.downs.add(1)
    win.told(EVENT_SYSTEM_MINIMIZESTART, 1)
    events(0.1)
    win.downs.discard(1)
    win.told(EVENT_SYSTEM_MINIMIZEEND, 1)  # Alt+Tab: the window is up, the genie stops
    assert not win.alive_thumbs()
    genie.stop()
