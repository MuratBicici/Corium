"""The open windows, as the Windows taskbar shows them, and the pinned apps, for the bar's tasks piece.

Windows tells when a window appears, goes, is renamed or comes to the front (SetWinEventHook), so nothing is polled
except a light check every few seconds, for what those notices miss. Everything runs on the main thread: the notices
arrive through Qt's own message loop.

Every icon is a window, or a pinned app that is closed. The order is kept per app (by the program's path), so an app's
windows sit together where it was put; pinned apps are taken once from the Windows taskbar at the start.
"""

import base64
import ctypes
import logging
import os
import sys
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path

from iumkit.store import read_json, write_json
from PySide6.QtCore import Property, QAbstractListModel, QBuffer, QByteArray, QCoreApplication, QFileInfo, QIODevice, QModelIndex, QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication, QImage
from PySide6.QtWidgets import QFileIconProvider, QMenu, QToolTip

log = logging.getLogger("corium.tasks")
WINDOWS = sys.platform == "win32"

# Notices (WinEvents)
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_SWITCHEND, EVENT_SYSTEM_MINIMIZEEND = 0x0015, 0x0017  # Alt+Tab finished; 0x16 (minimize start) between them
EVENT_OBJECT_DESTROY, EVENT_OBJECT_SHOW, EVENT_OBJECT_HIDE = 0x8001, 0x8002, 0x8003
EVENT_OBJECT_NAMECHANGE = 0x800C
EVENT_OBJECT_CLOAKED, EVENT_OBJECT_UNCLOAKED = 0x8017, 0x8018
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0000, 0x0002
OBJID_WINDOW, CHILDID_SELF = 0, 0

GWL_EXSTYLE, GW_OWNER, GA_ROOT, GA_ROOTOWNER = -20, 4, 2, 3
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x08000000
DWMWA_CLOAKED = 14
WM_GETICON, WM_CLOSE = 0x007F, 0x0010
ICON_SMALL, ICON_BIG, ICON_SMALL2 = 0, 1, 2
GCLP_HICON, GCLP_HICONSM = -14, -34
SMTO_ABORTIFHUNG = 0x0002
SW_MINIMIZE, SW_RESTORE = 6, 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INPUT_MOUSE = 0
CHECK_EVERY = 3000  # ms: the light check for what the notices miss
LEAVE = 220         # ms: a closed window's icon folds away in this time
ICON = 16           # logical pixels
ORDER_KEEP = 200    # apps whose place is remembered
ICONS_KEEP = 60     # programs whose icon is kept for the next start
FRAME_HOST = "applicationframehost.exe"  # draws the frame of store apps; the app itself is a window inside, of another process
PINS = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Internet Explorer" / "Quick Launch" / "User Pinned" / "TaskBar"


@dataclass(frozen=True)
class Info:
    """What decides whether the taskbar shows a window."""

    visible: bool
    ex_style: int
    owned: bool
    cloaked: bool
    title: str
    own_process: bool = False
    pid: int = 0


def shown_on_taskbar(i: Info) -> bool:
    """The rules the taskbar follows, closely enough: a visible, uncloaked top window with a title, not a tool window,
    not owned by another window, unless it asks to be on the taskbar (WS_EX_APPWINDOW)."""
    if not i.visible or i.cloaked or not i.title.strip() or i.own_process:
        return False
    if i.ex_style & WS_EX_APPWINDOW:
        return True
    return not (i.ex_style & WS_EX_TOOLWINDOW or i.ex_style & WS_EX_NOACTIVATE or i.owned)


class _Win32:
    """The parts of user32, dwmapi and kernel32 that are used, with their types."""

    def __init__(self) -> None:
        self.u, self.dwm, self.k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("dwmapi"), ctypes.WinDLL("kernel32")
        u, H, P = self.u, w.HWND, ctypes.c_void_p
        self.ENUM = ctypes.WINFUNCTYPE(w.BOOL, H, w.LPARAM)
        self.HOOK = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, H, w.LONG, w.LONG, w.DWORD, w.DWORD)
        for function, takes, gives in (
            (u.EnumWindows, [self.ENUM, w.LPARAM], w.BOOL), (u.EnumChildWindows, [H, self.ENUM, w.LPARAM], w.BOOL), (u.IsWindowVisible, [H], w.BOOL), (u.IsWindow, [H], w.BOOL),
            (u.IsIconic, [H], w.BOOL), (u.GetWindowLongPtrW, [H, ctypes.c_int], ctypes.c_ssize_t), (u.GetWindow, [H, w.UINT], H),
            (u.GetAncestor, [H, w.UINT], H), (u.GetWindowTextLengthW, [H], ctypes.c_int), (u.GetWindowTextW, [H, w.LPWSTR, ctypes.c_int], ctypes.c_int),
            (u.GetWindowThreadProcessId, [H, ctypes.POINTER(w.DWORD)], w.DWORD), (u.GetForegroundWindow, [], H),
            (u.SetForegroundWindow, [H], w.BOOL), (u.ShowWindow, [H, ctypes.c_int], w.BOOL), (u.PostMessageW, [H, w.UINT, w.WPARAM, w.LPARAM], w.BOOL),
            (u.SendMessageTimeoutW, [H, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)], w.LPARAM),
            (u.GetClassLongPtrW, [H, ctypes.c_int], ctypes.c_size_t), (u.SetWinEventHook, [w.DWORD, w.DWORD, w.HMODULE, self.HOOK, w.DWORD, w.DWORD, w.DWORD], w.HANDLE),
            (u.UnhookWinEvent, [w.HANDLE], w.BOOL), (u.SendInput, [w.UINT, P, ctypes.c_int], w.UINT),
            (self.dwm.DwmGetWindowAttribute, [H, w.DWORD, P, w.DWORD], ctypes.c_long),
            (self.k.OpenProcess, [w.DWORD, w.BOOL, w.DWORD], w.HANDLE), (self.k.CloseHandle, [w.HANDLE], w.BOOL),
            (self.k.QueryFullProcessImageNameW, [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)], w.BOOL),
        ):
            function.argtypes, function.restype = takes, gives

    def windows(self) -> list[int]:
        found: list[int] = []
        self.u.EnumWindows(self.ENUM(lambda hwnd, _: found.append(hwnd) or True), 0)
        return [h for h in found if h]

    def title(self, hwnd: int) -> str:
        n = self.u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        text = ctypes.create_unicode_buffer(n + 1)
        self.u.GetWindowTextW(hwnd, text, n + 1)
        return text.value

    def pid(self, hwnd: int) -> int:
        pid = w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def info(self, hwnd: int) -> Info:
        if not self.u.IsWindowVisible(hwnd):  # most windows: nothing more to ask
            return Info(False, 0, False, False, "")
        cloaked = w.DWORD()
        self.dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        pid = self.pid(hwnd)
        return Info(True, self.u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF, bool(self.u.GetWindow(hwnd, GW_OWNER)),
                    bool(cloaked.value), self.title(hwnd), pid == os.getpid(), pid)

    def app(self, hwnd: int, pid: int) -> str:
        """The program a window belongs to. For a store app, the app inside the frame, not the frame's host."""
        path = self.exe(pid)
        if os.path.basename(path).lower() != FRAME_HOST:
            return path
        inner: list[int] = []
        self.u.EnumChildWindows(hwnd, self.ENUM(lambda child, _: (inner.append(self.pid(child)) if self.pid(child) != pid else None) or True), 0)
        return self.exe(inner[0]) if inner else path

    def exe(self, pid: int) -> str:
        process = self.k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return ""
        try:
            size, path = w.DWORD(1024), ctypes.create_unicode_buffer(1024)
            return path.value if self.k.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)) else ""
        finally:
            self.k.CloseHandle(process)

    def icon_handle(self, hwnd: int) -> int:
        """The icon the window shows, asked without waiting on a window that does not answer."""
        for kind in (ICON_BIG, ICON_SMALL2, ICON_SMALL):
            answer = ctypes.c_size_t()
            if self.u.SendMessageTimeoutW(hwnd, WM_GETICON, kind, 0, SMTO_ABORTIFHUNG, 100, ctypes.byref(answer)) and answer.value:
                return answer.value
        return self.u.GetClassLongPtrW(hwnd, GCLP_HICON) or self.u.GetClassLongPtrW(hwnd, GCLP_HICONSM)

    def nudge(self) -> None:
        """An input of our own that moves nothing: Windows lets the process that sent the last input bring a window to the front."""
        size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        data = (ctypes.c_byte * size)()
        ctypes.c_uint32.from_buffer(data, 0).value = INPUT_MOUSE
        self.u.SendInput(1, ctypes.byref(data), size)


def app_key(path: str) -> str:
    """What an app is known by: its program's path, the same however it is written."""
    return os.path.normcase(os.path.normpath(path)) if path else ""


def launchable(path: str) -> bool:
    """Whether the app can be started from its path. Store apps cannot: their programs are not to be run directly."""
    key = app_key(path)
    return key.endswith(".exe") and "\\windowsapps\\" not in key and os.path.basename(key) != FRAME_HOST


def link_icon(link: Path) -> str:
    """The icon file a shortcut names (Shell Link format, StringData), with %variables% filled in; "" when it names none."""
    try:
        d = link.read_bytes()
        flags, pos = int.from_bytes(d[0x14:0x18], "little"), 0x4C
        if flags & 0x01:  # HasLinkTargetIDList
            pos += 2 + int.from_bytes(d[pos:pos + 2], "little")
        if flags & 0x02:  # HasLinkInfo
            pos += int.from_bytes(d[pos:pos + 4], "little")
        wide = flags & 0x80  # IsUnicode
        for bit in (0x04, 0x08, 0x10, 0x20, 0x40):  # name, relative path, working folder, arguments, icon
            if flags & bit:
                count = int.from_bytes(d[pos:pos + 2], "little")
                size = count * 2 if wide else count
                text = d[pos + 2:pos + 2 + size].decode("utf-16-le" if wide else "latin-1", "replace")
                pos += 2 + size
                if bit == 0x40:
                    return os.path.expandvars(text)
    except (OSError, ValueError):
        pass
    return ""


def windows_pins(folder: Path = PINS) -> tuple[list[dict], list[str]]:
    """The apps pinned to the Windows taskbar, as pins of ours, and the names of those that cannot be (store apps, folders).
    A shortcut to a place of the shell, such as File Explorer, has no program: the program of its icon stands for it."""
    pins, skipped = [], []
    for link in sorted(folder.glob("*.lnk")) if folder.is_dir() else []:
        target = QFileInfo(str(link)).symLinkTarget()
        if not launchable(target):
            target = link_icon(link)
        if launchable(target) and Path(target).is_file() and app_key(target) not in {p["key"] for p in pins}:
            pins.append({"key": app_key(target), "path": target, "link": str(link), "name": link.stem})
        else:
            skipped.append(link.stem)
    return pins, skipped


def arranged(order: list[str], pinned: list[str], windows: list[tuple[int, str]]) -> list[tuple]:
    """What the bar shows, left to right: ("w", hwnd, key) for every window and ("p", key) for every closed pinned app.
    `windows` are (hwnd, app) in the order they appeared; an app's windows stay together, apps new to `order` go last."""
    by_app: dict[str, list[int]] = {}
    for hwnd, key in windows:
        by_app.setdefault(key, []).append(hwnd)
    out: list[tuple] = []
    for key in dict.fromkeys([*order, *pinned, *by_app]):
        if key in by_app:
            out += [("w", hwnd, key) for hwnd in by_app[key]]
        elif key in pinned:
            out.append(("p", key))
    return out


def reorder(old: list[str], shown: list[str]) -> list[str]:
    """The order of the apps after a drag: the shown ones as they are now, the others next to the app they followed."""
    result = list(dict.fromkeys(shown))
    previous = None
    for key in old:
        if key not in result:
            result.insert(result.index(previous) + 1 if previous is not None else 0, key)
        previous = key
    return result


@dataclass
class Task:
    uid: str          # "w:<hwnd>" for a window, "p:<app>" for a closed pinned app
    key: str          # the app
    hwnd: int = 0
    title: str = ""
    icon: str = ""    # a data: URL
    path: str = ""    # the app's program
    leaving: bool = False


class Tasks(QAbstractListModel):
    """`tasks` in the bar: one row per icon. Rows that leave stay a moment with `leaving` set, so their icon can fold away."""

    UID, TITLE, ICON_URL, ACTIVE, LEAVING, PINNED, RUNNING = range(Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 8)
    draggingChanged = Signal()

    def __init__(self, i18n, settings, win32=None, launch=None, genie=None, icons: Path | None = None) -> None:
        """icons: where the programs' icons are kept from one start to the next. Asking the shell for the first one takes it a while."""
        super().__init__()
        self._i18n, self._settings = i18n, settings
        self._genie = genie  # the windows going down into their icons, and out of them (genie.py)
        self._w = win32 if win32 is not None else (_Win32() if WINDOWS else None)
        self._launch = launch or getattr(os, "startfile", None)
        self._rows: list[Task] = []
        self._seen: list[int] = []         # the windows, in the order they appeared
        self._apps: dict[int, str] = {}     # window -> its program
        self._active = 0
        self._dragging = False
        self._hooks: list = []
        self._callback = None
        self._exe_icons: dict[str, str] = {}
        self._icon_file = icons
        self._kept_icons: dict[str, str] = read_json(icons, {}) if icons else {}
        self._provider: QFileIconProvider | None = None
        self._again = QTimer(self, singleShot=True, interval=40)  # notices come in bursts: one look after them
        self._again.timeout.connect(self.refresh)
        self._check = QTimer(self, interval=CHECK_EVERY)
        self._check.timeout.connect(self.refresh)

    # --- model ---
    def roleNames(self):
        return {self.UID: QByteArray(b"uid"), self.TITLE: QByteArray(b"title"), self.ICON_URL: QByteArray(b"icon"), self.ACTIVE: QByteArray(b"active"),
                self.LEAVING: QByteArray(b"leaving"), self.PINNED: QByteArray(b"pinned"), self.RUNNING: QByteArray(b"running")}

    def rowCount(self, parent=QModelIndex()):  # noqa: B008
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        t = self._rows[index.row()]
        return {self.UID: t.uid, self.TITLE: t.title, self.ICON_URL: t.icon, self.ACTIVE: bool(t.hwnd) and t.hwnd == self._active and not t.leaving,
                self.LEAVING: t.leaving, self.PINNED: t.key in self._pinned_keys(), self.RUNNING: bool(t.hwnd), Qt.ItemDataRole.DisplayRole: t.title}.get(role)

    def _changed(self, row: int, roles=None) -> None:
        self.dataChanged.emit(self.index(row), self.index(row), roles or [])

    def titles(self) -> list[str]:
        return [t.title for t in self._rows if not t.leaving]

    def _get_dragging(self) -> bool:
        return self._dragging

    dragging = Property(bool, _get_dragging, notify=draggingChanged)

    # --- pins and order, kept in Corium's settings ---
    def _pins(self) -> list[dict]:
        return list(self._settings.get("pinned") or [])

    def _pinned_keys(self) -> list[str]:
        return [p["key"] for p in self._pins()]

    def _order(self) -> list[str]:
        return list(self._settings.get("order") or [])

    def take_windows_pins(self, folder: Path = PINS) -> list[str]:
        """Once, at the very start: the Windows taskbar's pins become ours. Returns the names that could not be taken."""
        if self._settings.get("pins_taken"):
            return []
        pins, skipped = windows_pins(folder)
        self._settings.set("pinned", pins)
        self._settings.set("order", list(dict.fromkeys([p["key"] for p in pins] + self._order())))
        self._settings.set("pins_taken", True)
        if skipped:
            log.info("Not taken from the Windows taskbar (store apps and folders cannot be pinned yet): %s", ", ".join(skipped))
        return skipped

    # --- watching ---
    def start(self) -> None:
        if self._w is None or self._hooks:
            return
        self.take_windows_pins()
        self._callback = self._w.HOOK(self._notice)
        for first, last in ((EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND), (EVENT_SYSTEM_SWITCHEND, EVENT_SYSTEM_MINIMIZEEND), (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
                            (EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_NAMECHANGE), (EVENT_OBJECT_CLOAKED, EVENT_OBJECT_UNCLOAKED)):
            hook = self._w.u.SetWinEventHook(first, last, None, self._callback, 0, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
            if hook:
                self._hooks.append(hook)
        self._active = self._w.u.GetForegroundWindow() or 0
        if self._genie is not None:
            self._genie.start()
        self.refresh()
        self._check.start()

    def rest(self) -> None:
        """Instead of `start`: only the pinned apps, none of them open, as after the sign-in."""
        self._show(arranged(self._order(), self._pinned_keys(), []), {})

    def stop(self) -> None:
        self._check.stop()
        self._again.stop()
        if self._w is not None:
            for hook in self._hooks:
                self._w.u.UnhookWinEvent(hook)
        self._hooks = []
        if self._genie is not None:
            self._genie.stop()  # Windows' own animations back

    def _notice(self, _hook, event, hwnd, id_object, id_child, _thread, _time) -> None:
        try:
            if EVENT_SYSTEM_SWITCHEND <= event <= EVENT_SYSTEM_MINIMIZEEND:  # the window in front may have changed without its own notice
                self._again.start()
                return
            if id_object != OBJID_WINDOW or id_child != CHILDID_SELF or not hwnd:
                return
            if event == EVENT_SYSTEM_FOREGROUND:
                self._set_active(hwnd)
                self._again.start()
            elif event == EVENT_OBJECT_NAMECHANGE:
                self._renamed(hwnd)
            elif self._w.u.GetAncestor(hwnd, GA_ROOT) in (hwnd, None, 0):  # only top windows; the others are many and do not matter
                self._again.start()
        except Exception:  # an error must never reach Windows through the callback
            log.exception("A window notice could not be handled")

    def _set_active(self, hwnd: int) -> None:
        if hwnd and not any(t.hwnd == hwnd for t in self._rows):  # a dialog of a program: the program's window is meant
            hwnd = self._w.u.GetAncestor(hwnd, GA_ROOTOWNER) or hwnd
        if hwnd != self._active:
            old, self._active = self._active, hwnd
            for row, task in enumerate(self._rows):
                if task.hwnd and task.hwnd in (old, hwnd):
                    self._changed(row, [self.ACTIVE])

    def _renamed(self, hwnd: int) -> None:
        for row, task in enumerate(self._rows):
            if task.hwnd == hwnd and not task.leaving:
                title = self._w.title(hwnd)
                if title and title != task.title:
                    task.title, task.icon = title, self._icon(hwnd)  # browsers change the icon with the page
                    self._changed(row, [self.TITLE, self.ICON_URL])
                return

    @Slot()
    def refresh(self) -> None:
        """Looks at all windows once and brings the icons in line with them, the pins and the order."""
        if self._w is None or self._dragging:
            return
        infos = [(h, self._w.info(h)) for h in self._w.windows()]
        # The notice of the window in front is not always sent, or comes before Alt+Tab has finished: asked again each time
        front = self._w.u.GetForegroundWindow() or 0
        wanted = {h: i for h, i in infos if shown_on_taskbar(i)}
        self._seen = [h for h in self._seen if h in wanted] + [h for h, _ in reversed(infos) if h in wanted and h not in self._seen]
        self._apps = {h: self._apps.get(h) or self._w.app(h, wanted[h].pid) for h in self._seen}
        if self._genie is not None:
            self._genie.track(self._seen)
        windows = [(h, app_key(self._apps[h]) or f"window:{h}") for h in self._seen]
        order = self._order()
        # Apps new to the order go last; pinned ones first among them, as they were there before
        new = list(dict.fromkeys(k for k in [*self._pinned_keys(), *(key for _, key in windows)] if k not in order and not k.startswith("window:")))
        if new:
            self._settings.set("order", list(dict.fromkeys(order + new))[-ORDER_KEEP:])
        self._show(arranged(self._order(), self._pinned_keys(), windows), wanted)
        self._set_active(front)

    def _show(self, target: list[tuple], wanted: dict) -> None:
        pins = {p["key"]: p for p in self._pins()}
        uids = [f"w:{t[1]}" if t[0] == "w" else f"p:{t[1]}" for t in target]
        keys = dict(zip(uids, [t[2] if t[0] == "w" else t[1] for t in target]))
        rows, present = self._rows, {r.uid for r in self._rows if not r.leaving}
        # A pinned app that starts takes its window into its own place, and gives it back when its last window closes
        for row in rows:
            if row.leaving or row.uid in keys:
                continue
            if row.uid.startswith("p:"):
                turn = next((u for u in uids if u.startswith("w:") and keys[u] == row.key and u not in present), None)
            else:
                turn = f"p:{row.key}" if f"p:{row.key}" in keys and f"p:{row.key}" not in present else None
            if turn:
                row.uid = turn
                present.add(turn)
        for i, row in enumerate(rows):
            if not row.leaving and row.uid not in keys:
                row.leaving = True
                self._changed(i, [self.LEAVING, self.ACTIVE])
                QTimer.singleShot(LEAVE, lambda uid=row.uid: self._drop(uid))
        pos = 0
        for uid in uids:
            while pos < len(rows) and rows[pos].leaving:
                pos += 1
            j = next((k for k in range(pos, len(rows)) if rows[k].uid == uid and not rows[k].leaving), None)
            if j is None:
                self.beginInsertRows(QModelIndex(), pos, pos)
                rows.insert(pos, Task(uid, keys[uid]))
                self.endInsertRows()
            elif j != pos:
                self._move(j, pos)
            self._fill(pos, wanted, pins)
            pos += 1

    def _fill(self, row: int, wanted: dict, pins: dict) -> None:
        """Brings what one icon shows up to date."""
        t = self._rows[row]
        if t.uid.startswith("w:"):
            hwnd = int(t.uid[2:])
            title, path = wanted[hwnd].title, self._apps.get(hwnd, "")
            icon = t.icon if t.hwnd == hwnd and t.title == title and t.icon else self._icon(hwnd)
        else:
            pin = pins[t.key]
            hwnd, title, path = 0, pin["name"], pin["path"]
            icon = t.icon if not t.hwnd and t.icon else self._program_icon(path)
        if (t.hwnd, t.title, t.path, t.icon) != (hwnd, title, path, icon):
            t.hwnd, t.title, t.path, t.icon = hwnd, title, path, icon
            self._changed(row)

    def _move(self, j: int, to: int) -> None:
        self.beginMoveRows(QModelIndex(), j, j, QModelIndex(), to if to < j else to + 1)
        self._rows.insert(to, self._rows.pop(j))
        self.endMoveRows()

    def _drop(self, uid: str) -> None:
        for row, task in enumerate(self._rows):
            if task.uid == uid and task.leaving:
                self.beginRemoveRows(QModelIndex(), row, row)
                del self._rows[row]
                self.endRemoveRows()
                return

    def _task(self, uid: str) -> Task | None:
        return next((t for t in self._rows if t.uid == uid and not t.leaving), None)

    # --- icons ---
    def _icon(self, hwnd: int) -> str:
        """The window's icon as a data: URL, sharp at the screen's scale; the program's icon when the window has none."""
        handle = self._w.icon_handle(hwnd)
        image = QImage.fromHICON(handle) if handle else QImage()
        if not image.isNull():
            return _data_url(image, _pixels())
        return self._program_icon(self._apps.get(hwnd) or self._w.exe(self._w.pid(hwnd)))

    def _program_icon(self, exe: str) -> str:
        if exe not in self._exe_icons:
            size = _pixels()
            mark = self._icon_mark(exe, size)
            if mark not in self._kept_icons:
                self._provider = self._provider or QFileIconProvider()
                picture = self._provider.icon(QFileInfo(exe)).pixmap(size, size).toImage() if exe else QImage()
                self._exe_icons[exe] = _data_url(picture, size) if not picture.isNull() else ""
                self._keep_icon(mark, self._exe_icons[exe])
            else:
                self._exe_icons[exe] = self._kept_icons[mark]
        return self._exe_icons[exe]

    def _icon_mark(self, exe: str, size: int) -> str:
        """Another one after the program was updated, and for another scaling; "" when there is no such file."""
        try:
            return f"{app_key(exe)}|{os.stat(exe).st_mtime_ns}|{size}"
        except OSError:
            return ""

    def _keep_icon(self, mark: str, icon: str) -> None:
        if not self._icon_file or not mark or not icon:
            return
        same = mark.partition("|")[0] + "|"
        others = {k: v for k, v in self._kept_icons.items() if not (k.startswith(same) and k.endswith("|" + mark.rpartition("|")[2]))}
        self._kept_icons = dict([*others.items(), (mark, icon)][-ICONS_KEEP:])
        try:
            write_json(self._icon_file, self._kept_icons)
        except OSError as error:
            log.info("The icons could not be kept: %s", error)

    # --- what the mouse does ---
    @Slot(str)
    def toggle(self, uid: str) -> None:
        """A window: the front one goes down, any other comes to the front, restored if it was down. A pinned app: starts."""
        task = self._task(uid)
        if task is None:
            return
        if not task.hwnd:
            self._start(task)
            return
        hwnd, u = task.hwnd, self._w.u
        if not u.IsWindow(hwnd):
            return
        if hwnd == u.GetForegroundWindow() and not u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_MINIMIZE)
            return
        if u.IsIconic(hwnd) and self._genie is not None and self._genie.rise(hwnd, lambda: self._bring(hwnd)):
            return  # out of its icon first, then up
        self._bring(hwnd)

    def _bring(self, hwnd: int) -> None:
        u = self._w.u
        if not u.IsWindow(hwnd):
            return
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_RESTORE)
        if not u.SetForegroundWindow(hwnd):
            self._w.nudge()
            u.SetForegroundWindow(hwnd)

    def _start(self, task: Task) -> None:
        pin = next((p for p in self._pins() if p["key"] == task.key), None)
        target = pin["link"] if pin and pin.get("link") and Path(pin["link"]).is_file() else (pin["path"] if pin else task.path)
        if not target or self._launch is None:
            return
        try:
            self._launch(target)
        except OSError as error:
            log.warning("%s could not be started: %s", target, error)

    @Slot(str)
    def close(self, uid: str) -> None:
        task = self._task(uid)
        if task is not None and task.hwnd:
            self._w.u.PostMessageW(task.hwnd, WM_CLOSE, 0, 0)

    def pin(self, uid: str) -> None:
        task = self._task(uid)
        if task is None or not launchable(task.path) or task.key in self._pinned_keys():
            return
        name = os.path.splitext(os.path.basename(task.path))[0]
        self._settings.set("pinned", [*self._pins(), {"key": task.key, "path": task.path, "link": "", "name": name[:1].upper() + name[1:]}])
        self._settings.set("order", list(dict.fromkeys([*self._order(), task.key])))
        self._again_now()

    def unpin(self, uid: str) -> None:
        task = self._task(uid)
        if task is not None:
            self._settings.set("pinned", [p for p in self._pins() if p["key"] != task.key])
            self._again_now()

    def _again_now(self) -> None:
        for row in range(len(self._rows)):
            self._changed(row, [self.PINNED])
        self.refresh()

    @Slot(str)
    def menu(self, uid: str) -> None:
        task = self._task(uid)
        if task is None:
            return
        t = self._i18n.text
        menu = QMenu()
        if task.key in self._pinned_keys():
            menu.addAction(t("task_unpin")).triggered.connect(lambda: self.unpin(uid))
        elif launchable(task.path):
            menu.addAction(t("task_pin")).triggered.connect(lambda: self.pin(uid))
        if task.hwnd and launchable(task.path):
            menu.addAction(t("task_new")).triggered.connect(lambda: self._start(task))
        if task.hwnd:
            menu.addSeparator()
            menu.addAction(t("task_close")).triggered.connect(lambda: self.close(uid))
        if menu.actions():
            menu.exec(QCursor.pos())

    @Slot(str, int)
    def drag(self, uid: str, place: int) -> None:
        """While an icon is dragged: it moves to `place` among the icons, and the others make room."""
        if not self._dragging:
            self._dragging = True
            self.draggingChanged.emit()
        rows = [i for i, t in enumerate(self._rows) if not t.leaving]
        j = next((i for i in rows if self._rows[i].uid == uid), None)
        if j is None or not rows:
            return
        to = rows[max(0, min(place, len(rows) - 1))]
        if to != j:
            self._move(j, to)

    @Slot()
    def drop(self) -> None:
        """The drag ended: the apps keep the order they are in now."""
        self._dragging = False
        self.draggingChanged.emit()
        shown = [t.key for t in self._rows if not t.leaving and not t.key.startswith("window:")]
        self._settings.set("order", reorder(self._order(), shown)[-ORDER_KEEP:])
        self.refresh()

    @Slot(str, float, float)
    def tip(self, text: str, x: float, y: float) -> None:
        """A tooltip below the icon. Inside the bar's window there is no room for one."""
        if text:
            QToolTip.showText(QPoint(round(x), round(y)), text)
        else:
            QToolTip.hideText()


def _pixels() -> int:
    screen = QGuiApplication.primaryScreen() if isinstance(QCoreApplication.instance(), QGuiApplication) else None
    return round(ICON * (screen.devicePixelRatio() if screen else 1.0))


def _data_url(image: QImage, size: int) -> str:
    image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(bytes(data)).decode()

