"""When a window leans against the bar (maximised, or snapped so its top touches the bar), the gaps between the capsules
fill with the theme's colour; when no window does, they empty again.

Taken over from the gallery's strip (serit.py), which put a window of its own behind YASB's bar. Corium draws the bar
itself, so here the strip is part of the bar window (Bar.qml) and only the looking is done in Python, through the
windows from the top down: at once when Windows says a window moved, was sized, maximised, shown, hidden or closed
(SetWinEventHook), and once a second besides, in case a notice was missed. Looking four times a second, as the gallery
did, made the strip start up to a quarter of a second after the window. A program in full screen does not count: the
bar goes behind it.
"""

import ctypes
import logging
import sys
from ctypes import wintypes as w

from PySide6.QtCore import QObject, QTimer

log = logging.getLogger("corium.strip")
WINDOWS = sys.platform == "win32"
# the desktop and the shell's own windows never lean against the bar
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TRANSPARENT = 0x80, 0x08000000, 0x20
DWMWA_CLOAKED = 14
# the notices that may change which windows lean against the bar, as (first, last) ranges
NOTICES = ((0x0003, 0x0003),   # EVENT_SYSTEM_FOREGROUND
           (0x000B, 0x000B),   # EVENT_SYSTEM_MOVESIZEEND
           (0x0016, 0x0017),   # EVENT_SYSTEM_MINIMIZESTART, MINIMIZEEND
           (0x8001, 0x8003),   # EVENT_OBJECT_DESTROY, SHOW, HIDE
           (0x800B, 0x800B),   # EVENT_OBJECT_LOCATIONCHANGE: also maximise and restore
           (0x8017, 0x8018))   # EVENT_OBJECT_CLOAKED, UNCLOAKED
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0000, 0x0002


def against(window: tuple, work: tuple, maximised: bool) -> bool:
    """Does the window lean against the bar: maximised, or snapped with its top on the work area's top (left, top, right, bottom)."""
    left, top, right, bottom = window
    w_left, w_top, w_right, w_bottom = work
    if right <= w_left or left >= w_right or bottom <= w_top or top >= w_bottom:
        return False  # on another screen
    if maximised:
        return True
    return abs(top - w_top) <= 2 and bottom - top >= (w_bottom - w_top) * 0.45 and right - left >= (w_right - w_left) * 0.3


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class Win32:
    """The windows on screen, top down, and a screen's work area."""

    def __init__(self) -> None:
        u, self.dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
        for name, takes, gives in (
            ("GetTopWindow", [w.HWND], w.HWND), ("GetWindow", [w.HWND, w.UINT], w.HWND), ("IsWindowVisible", [w.HWND], w.BOOL),
            ("IsIconic", [w.HWND], w.BOOL), ("IsZoomed", [w.HWND], w.BOOL), ("GetWindowRect", [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
            ("GetClassNameW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int), ("GetWindowLongW", [w.HWND, ctypes.c_int], w.LONG),
            ("MonitorFromWindow", [w.HWND, w.DWORD], w.HMONITOR), ("GetMonitorInfoW", [w.HMONITOR, ctypes.POINTER(MONITORINFO)], w.BOOL),
        ):
            function = getattr(u, name)
            function.argtypes, function.restype = takes, gives
        self.dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        self.dwm.DwmGetWindowAttribute.restype = ctypes.c_long
        self.HOOK = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
        u.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, self.HOOK, w.DWORD, w.DWORD, w.DWORD]
        u.SetWinEventHook.restype = w.HANDLE
        u.UnhookWinEvent.argtypes, u.UnhookWinEvent.restype = [w.HANDLE], w.BOOL
        self.u = u
        self._callback = None   # kept alive while hooked

    def hook(self, told) -> list:
        """Calls told() for every notice about a window itself (not the mouse pointer, not a part of a window)."""
        def notice(_hook, _event, hwnd, id_object, id_child, _thread, _time):
            if hwnd and id_object == 0 and id_child == 0:   # OBJID_WINDOW, CHILDID_SELF
                told()
        self._callback = self.HOOK(notice)
        hooks = [self.u.SetWinEventHook(first, last, None, self._callback, 0, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS) for first, last in NOTICES]
        return [h for h in hooks if h]

    def unhook(self, hooks: list) -> None:
        for h in hooks:
            self.u.UnhookWinEvent(h)

    def windows(self) -> list[tuple[tuple, bool]]:
        """Windows really on screen and not tool windows: (rectangle, maximised)."""
        u, found, name, cloaked = self.u, [], ctypes.create_unicode_buffer(64), ctypes.c_int()
        h, seen = u.GetTopWindow(None), 0
        while h and seen < 2000:
            seen += 1
            if u.IsWindowVisible(h) and not u.IsIconic(h):
                maximised = bool(u.IsZoomed(h))
                style = u.GetWindowLongW(h, -20)
                if maximised or not style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT):
                    r = w.RECT()
                    u.GetWindowRect(h, ctypes.byref(r))
                    if r.right - r.left > 200 and r.bottom - r.top > 200:
                        cloaked.value = 0
                        self.dwm.DwmGetWindowAttribute(h, DWMWA_CLOAKED, ctypes.byref(cloaked), 4)  # on another desktop, or a suspended app
                        u.GetClassNameW(h, name, 64)
                        if not cloaked.value and name.value not in SHELL:
                            found.append(((r.left, r.top, r.right, r.bottom), maximised))
            h = u.GetWindow(h, 2)  # GW_HWNDNEXT
        return found

    def screen(self, hwnd: int) -> tuple[tuple, tuple] | None:
        """The monitor and its work area around a window, physical pixels."""
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if not self.u.GetMonitorInfoW(self.u.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
            return None
        m, k = info.rcMonitor, info.rcWork
        return (m.left, m.top, m.right, m.bottom), (k.left, k.top, k.right, k.bottom)


def leaning(windows: list[tuple[tuple, bool]], monitor: tuple, work: tuple) -> bool:
    """Does any window lean against the bar of this screen? Only while the bar holds the top (the work area starts below it)."""
    held = work[1] - monitor[1]
    return 0 < held < 200 and any(against(r, work, maximised) for r, maximised in windows)


class Strip(QObject):
    """Looks when Windows tells of a change, and once a second, while the bar is shown; tells each bar window whether to fill."""

    def __init__(self, bar, win32=None) -> None:
        super().__init__()
        self._bar = bar
        self._w = win32 if win32 is not None else (Win32() if WINDOWS else None)
        self._first = True
        self._failed = False
        self._hooks: list = []
        self._timer = QTimer(self, interval=1000)   # in case a notice was missed
        self._timer.timeout.connect(self.look)
        self._soon = QTimer(self, singleShot=True, interval=0)   # notices come in bursts: one look for them all
        self._soon.timeout.connect(self.look)

    def start(self) -> None:
        if self._w is not None and not self._timer.isActive():
            self._first = True
            self._timer.start()
            if hasattr(self._w, "hook"):
                self._hooks = self._w.hook(self._soon.start)
            self.look()

    def stop(self) -> None:
        self._timer.stop()
        self._soon.stop()
        if self._hooks:
            self._w.unhook(self._hooks)
            self._hooks = []

    def look(self) -> None:
        try:
            shown = self._bar.visible_windows()
            if not shown:
                return
            windows = self._w.windows()
            for window in shown:
                where = self._w.screen(window.hwnd())
                window.fill_gaps(bool(where) and leaning(windows, *where), self._first)
            self._first = False
            self._failed = False
        except Exception:
            if not self._failed:  # once, not at every look
                self._failed = True
                log.exception("The strip could not look at the windows")
