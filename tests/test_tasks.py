"""The open windows on the bar, without touching any real window: Windows is played by a stand-in."""

import time
from types import SimpleNamespace

from iumkit.manifest import Manifest
from iumkit.store import Settings
from PySide6.QtCore import QCoreApplication

from corium.main import HERE
from corium.tasks import WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, Info, Tasks, app_key, arranged, launchable, reorder, shown_on_taskbar


def test_which_windows_the_taskbar_shows():
    plain = Info(True, 0, False, False, "Notes")
    assert shown_on_taskbar(plain)
    assert not shown_on_taskbar(Info(False, 0, False, False, "Notes"))  # hidden
    assert not shown_on_taskbar(Info(True, 0, False, True, "Notes"))  # cloaked: another desktop, or a suspended app
    assert not shown_on_taskbar(Info(True, 0, False, False, "  "))  # no title
    assert not shown_on_taskbar(Info(True, WS_EX_TOOLWINDOW, False, False, "Palette"))
    assert not shown_on_taskbar(Info(True, WS_EX_NOACTIVATE, False, False, "Popup"))
    assert not shown_on_taskbar(Info(True, 0, True, False, "Dialog"))  # owned by another window
    assert shown_on_taskbar(Info(True, WS_EX_APPWINDOW | WS_EX_TOOLWINDOW, True, False, "Asks to be shown"))
    assert not shown_on_taskbar(Info(True, 0, False, False, "Corium", own_process=True))  # the bar's own windows


def test_corium_brings_the_tasks_piece():
    pieces = {p.id: p for p in Manifest.load(HERE / "module.json").bar}
    assert pieces["tasks"].capsule == "left" and (HERE / pieces["tasks"].qml).exists()


class Windows:
    """A stand-in for Windows: a few windows of a few programs, which the test opens, closes and renames."""

    def __init__(self) -> None:
        self.open: dict[int, tuple[str, str]] = {}  # hwnd -> (title, program)
        self.front, self.down, self.calls = 0, set(), []
        self.owners: dict[int, int] = {}  # a dialog -> the window it belongs to
        self.u = SimpleNamespace(
            IsWindow=lambda h: h in self.open, GetForegroundWindow=lambda: self.front, IsIconic=lambda h: h in self.down,
            ShowWindow=lambda h, how: self.calls.append(("show", h, how)), SetForegroundWindow=lambda h: self.calls.append(("front", h)) or True,
            PostMessageW=lambda h, m, a, b: self.calls.append(("message", h, m)), GetAncestor=lambda h, how: self.owners.get(h, h) if how == 3 else h)

    def windows(self):
        return list(reversed(self.open))  # the front first, as EnumWindows

    def info(self, h):
        return Info(True, 0, False, False, self.open.get(h, ("", ""))[0], pid=h)

    def title(self, h):
        return self.open.get(h, ("", ""))[0]

    def app(self, h, pid):
        return self.open[h][1]


MAIL, EDITOR, MUSIC = r"C:\Apps\Mail.exe", r"C:\Apps\Editor.exe", r"C:\Apps\Music.exe"


def events(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def make(tmp_path, monkeypatch, pinned=()):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(Tasks, "_icon", lambda self, hwnd: f"icon{hwnd}")
    monkeypatch.setattr(Tasks, "_program_icon", lambda self, exe: f"program:{exe}")
    settings = Settings(tmp_path / "settings.json", {"pinned": [], "order": [], "pins_taken": True})
    settings.set("pinned", [{"key": app_key(path), "path": path, "link": "", "name": name} for path, name in pinned])
    win, started = Windows(), []
    tasks = Tasks(SimpleNamespace(text=lambda key: key), settings, win32=win, launch=started.append)
    return tasks, win, settings, started


def shown(tasks):
    return [(tasks.data(tasks.index(r), Tasks.TITLE), tasks.data(tasks.index(r), Tasks.LEAVING)) for r in range(tasks.rowCount())]


def test_what_the_bar_shows_in_which_order():
    windows = [(1, "mail"), (2, "editor"), (3, "mail")]
    assert arranged([], [], windows) == [("w", 1, "mail"), ("w", 3, "mail"), ("w", 2, "editor")]  # an app's windows together
    assert arranged(["editor", "music"], ["music"], windows) == [("w", 2, "editor"), ("p", "music"), ("w", 1, "mail"), ("w", 3, "mail")]
    assert reorder(["a", "b", "c", "d"], ["c", "a"]) == ["c", "d", "a", "b"]  # the hidden ones stay behind the app they followed
    assert reorder(["x", "a"], ["a"]) == ["x", "a"]
    assert launchable(r"C:\Apps\Mail.exe") and not launchable(r"C:\Program Files\WindowsApps\Calc\Calculator.exe")
    assert not launchable(r"C:\Windows\System32\ApplicationFrameHost.exe") and not launchable(r"C:\Users\me\Documents")


def test_rows_follow_the_windows(tmp_path, monkeypatch):
    tasks, win, settings, _ = make(tmp_path, monkeypatch)
    win.open = {11: ("Mail", MAIL), 12: ("Editor", EDITOR)}
    tasks.refresh()
    assert shown(tasks) == [("Mail", False), ("Editor", False)]  # oldest first
    assert tasks.data(tasks.index(0), Tasks.ICON_URL) == "icon11" and tasks.data(tasks.index(0), Tasks.UID) == "w:11"
    assert settings.get("order") == [app_key(MAIL), app_key(EDITOR)]  # their places are remembered

    win.open[13] = ("Music", MUSIC)
    win.open[14] = ("Mail 2", MAIL)
    tasks.refresh()
    assert [t for t, _ in shown(tasks)] == ["Mail", "Mail 2", "Editor", "Music"]  # a new window of an app goes next to it

    del win.open[11]
    tasks.refresh()
    assert shown(tasks)[0] == ("Mail", True)  # folds away first...
    events(0.5)
    assert [t for t, _ in shown(tasks)] == ["Mail 2", "Editor", "Music"]  # ...then goes

    win.open[12] = ("Editor - notes.txt", EDITOR)
    tasks._renamed(12)
    assert shown(tasks)[1] == ("Editor - notes.txt", False)
    tasks._set_active(13)
    assert [tasks.data(tasks.index(r), Tasks.ACTIVE) for r in range(3)] == [False, False, True]


def test_a_pinned_app_keeps_its_place(tmp_path, monkeypatch):
    tasks, win, settings, started = make(tmp_path, monkeypatch, pinned=[(MUSIC, "Music")])
    win.open = {11: ("Mail", MAIL)}
    tasks.refresh()
    assert shown(tasks) == [("Music", False), ("Mail", False)]  # pinned first: it was there before
    assert tasks.data(tasks.index(0), Tasks.PINNED) and not tasks.data(tasks.index(0), Tasks.RUNNING)
    tasks.toggle("p:" + app_key(MUSIC))
    assert started == [MUSIC]  # a click starts it

    win.open[12] = ("Now playing", MUSIC)
    tasks.refresh()
    assert shown(tasks) == [("Now playing", False), ("Mail", False)]  # its window takes its place, nothing folds
    assert tasks.data(tasks.index(0), Tasks.RUNNING) and tasks.data(tasks.index(0), Tasks.UID) == "w:12"

    del win.open[12]
    tasks.refresh()
    assert shown(tasks) == [("Music", False), ("Mail", False)]  # and gives it back

    tasks.unpin("p:" + app_key(MUSIC))
    assert settings.get("pinned") == [] and shown(tasks)[0] == ("Music", True)
    tasks.pin("w:11")
    assert [p["key"] for p in settings.get("pinned")] == [app_key(MAIL)] and settings.get("pinned")[0]["name"] == "Mail"
    del win.open[11]
    tasks.refresh()
    events(0.5)
    assert shown(tasks) == [("Mail", False)]  # closed, but pinned: stays


def test_dragging_moves_the_app(tmp_path, monkeypatch):
    tasks, win, settings, _ = make(tmp_path, monkeypatch)
    win.open = {11: ("Mail", MAIL), 12: ("Editor", EDITOR), 13: ("Music", MUSIC)}
    tasks.refresh()
    tasks.drag("w:13", 0)
    assert tasks.dragging and [t for t, _ in shown(tasks)] == ["Music", "Mail", "Editor"]
    win.open[14] = ("Mail 2", MAIL)
    tasks.refresh()  # nothing moves under the mouse while dragging
    assert [t for t, _ in shown(tasks)] == ["Music", "Mail", "Editor"]
    tasks.drag("w:13", 9)  # past the end: the last place
    tasks.drag("w:13", 1)
    tasks.drop()
    assert not tasks.dragging
    assert settings.get("order") == [app_key(MAIL), app_key(MUSIC), app_key(EDITOR)]
    assert [t for t, _ in shown(tasks)] == ["Mail", "Mail 2", "Music", "Editor"]


def test_a_click_brings_to_the_front_or_puts_down(tmp_path, monkeypatch):
    tasks, win, _, started = make(tmp_path, monkeypatch)
    win.open = {11: ("Mail", MAIL), 12: ("Editor", EDITOR)}
    tasks.refresh()
    win.front = 11
    tasks.toggle("w:11")  # the front one goes down
    assert win.calls == [("show", 11, 6)]
    win.calls.clear()
    tasks.toggle("w:12")  # another comes to the front
    assert win.calls == [("front", 12)]
    win.calls.clear()
    win.down.add(12)
    tasks.toggle("w:12")  # restored first when it was down
    assert win.calls == [("show", 12, 9), ("front", 12)]
    win.calls.clear()
    tasks.toggle("w:99")  # not there: nothing
    tasks.close("w:12")
    assert win.calls == [("message", 12, 0x0010)]
    tasks._start(tasks._task("w:12"))  # "new window"
    assert started == [EDITOR]


def test_a_window_comes_out_of_its_icon_before_it_is_up(tmp_path, monkeypatch):
    tasks, win, _, _ = make(tmp_path, monkeypatch)
    flights = []

    class Genie:
        def start(self): flights.append("start")
        def stop(self): flights.append("stop")
        def track(self, hwnds): flights.append(("track", list(hwnds)))
        def rise(self, hwnd, then):
            flights.append(("rise", hwnd))
            self.then = then
            return hwnd != 12

    tasks._genie = genie = Genie()
    win.open = {11: ("Mail", MAIL), 12: ("Editor", EDITOR)}
    tasks.refresh()
    assert flights[-1] == ("track", [11, 12])  # the genie knows the windows on the bar
    win.down.update({11, 12})
    tasks.toggle("w:11")
    assert flights[-1] == ("rise", 11) and win.calls == []  # first the genie...
    genie.then()
    assert win.calls == [("show", 11, 9), ("front", 11)]  # ...then the window
    win.calls.clear()
    tasks.toggle("w:12")  # nothing to fly: up at once
    assert win.calls == [("show", 12, 9), ("front", 12)]


def test_pins_are_taken_from_the_windows_taskbar_once(tmp_path, monkeypatch):
    tasks, _, settings, _ = make(tmp_path, monkeypatch)
    settings.set("pins_taken", False)
    folder = tmp_path / "TaskBar"
    folder.mkdir()
    (folder / "Not a link.txt").write_text("x")
    assert tasks.take_windows_pins(folder) == [] and settings.get("pins_taken") and settings.get("pinned") == []
    settings.set("pinned", [{"key": "k", "path": "p", "link": "", "name": "n"}])
    tasks.take_windows_pins(folder)  # never again: it would bring back what was unpinned
    assert settings.get("pinned")[0]["key"] == "k"


def test_the_icon_a_shortcut_names(tmp_path, monkeypatch):
    """File Explorer's pin points to a place of the shell, not a program: its icon's program stands for it."""
    from corium.tasks import link_icon

    monkeypatch.setenv("WINDIR", r"C:\Windows")
    header = bytearray(0x4C)
    header[0x14:0x18] = (0x01 | 0x04 | 0x40 | 0x80).to_bytes(4, "little")  # an item list, a name, an icon; wide text
    items = (4).to_bytes(2, "little") + b"\0\0\0\0"
    text = lambda t: len(t).to_bytes(2, "little") + t.encode("utf-16-le")
    link = tmp_path / "File Explorer.lnk"
    link.write_bytes(bytes(header) + items + text("@shell32.dll,-22579") + text(r"%windir%\explorer.exe"))
    assert link_icon(link) == r"C:\Windows\explorer.exe"
    link.write_bytes(bytes(0x4C))
    assert link_icon(link) == ""


def test_the_window_in_front_is_asked_again_when_its_notice_is_missed(tmp_path, monkeypatch):
    """Alt+Tab: Windows does not always say which window came to the front, or says it too early."""
    tasks, win, _, _ = make(tmp_path, monkeypatch)
    win.open = {11: ("Mail", MAIL), 12: ("Editor", EDITOR)}
    win.front = 11
    tasks.refresh()
    lit = lambda: [tasks.data(tasks.index(r), Tasks.ACTIVE) for r in range(tasks.rowCount())]
    assert lit() == [True, False]
    win.front = 12  # switched, and no notice came
    tasks._notice(None, 0x0015, 99, 0, 0, 0, 0)  # only "Alt+Tab ended", about the switcher's window
    events(0.2)
    assert lit() == [False, True]
    win.front, win.owners[50] = 50, 11  # a dialog of Mail is in front: Mail is lit
    tasks.refresh()
    assert lit() == [True, False]
    win.front = 0  # the desktop: none
    tasks.refresh()
    assert lit() == [False, False]
