"""Reserves the top edge of a screen for the bar, as the Windows taskbar reserves the bottom one. Does nothing elsewhere.

Written for Corium after reading how YASB (MIT) does it; no code was taken. What we learnt from it:
- The shell answers through a message of our choosing, sent to the bar's own window
- "A full-screen program opened" also comes when the desktop itself gets the focus, so the desktop is ignored
- In full screen the bar goes behind, it is not hidden; position notices come in bursts, so they are gathered
- When Explorer restarts, every window hears it at once; the bar registers again once
Unlike YASB, the rectangle comes from the monitor in physical pixels, and the space is also given back when Python exits.
"""

import atexit
import ctypes
import logging
import sys
from ctypes import wintypes

log = logging.getLogger("corium.appbar")
WINDOWS = sys.platform == "win32"

ABM_NEW, ABM_REMOVE, ABM_QUERYPOS, ABM_SETPOS = 0, 1, 2, 3
ABN_POSCHANGED, ABN_FULLSCREENAPP = 1, 2
ABE_TOP = 1
CALLBACK = 0x0400 + 0x1C3  # WM_USER + our own number
# The desktop and the shell's own windows: when one of them is in front, nothing is in full screen
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "XamlExplorerHostIslandWindow", "Windows.UI.Core.CoreWindow"}


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def band(monitor: tuple[int, int, int, int], top: int, thickness: int) -> tuple[int, int, int, int]:
    """The strip along the top of `monitor` (left, top, right, bottom), starting at `top`, all in physical pixels."""
    left, _, right, bottom = monitor
    return left, top, right, min(bottom, top + thickness)


if WINDOWS:
    shell32, user32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("user32")
    shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
    shell32.SHAppBarMessage.restype = ctypes.c_size_t
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    TASKBAR_CREATED = user32.RegisterWindowMessageW("TaskbarCreated")
else:
    TASKBAR_CREATED = -1


def monitor_of(hwnd: int) -> tuple[int, int, int, int]:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))  # 2: the nearest monitor
    r = info.rcMonitor
    return r.left, r.top, r.right, r.bottom


def full_screen_is_real() -> bool:
    """False when the "full screen" notice came because the desktop or the shell got the focus."""
    front = user32.GetForegroundWindow()
    if not front:
        return False
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(front, name, 256)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(front, ctypes.byref(pid))
    return name.value not in SHELL_CLASSES and pid.value != ctypes.WinDLL("kernel32").GetCurrentProcessId()


class AppBar:
    """One reserved strip for one window. `reserve` may be called again whenever something moved."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self.registered = False
        atexit.register(self.release)  # Python ending without Qt's goodbye still gives the space back

    def _data(self, rect: tuple[int, int, int, int] | None = None) -> APPBARDATA:
        data = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd, uCallbackMessage=CALLBACK, uEdge=ABE_TOP)
        if rect:
            data.rc = wintypes.RECT(*rect)
        return data

    def reserve(self, thickness: int) -> tuple[int, int, int, int] | None:
        """Takes `thickness` physical pixels at the top of the window's monitor. Returns the strip the shell gave, or None."""
        if not WINDOWS:
            return None
        if not self.registered:
            self.registered = bool(shell32.SHAppBarMessage(ABM_NEW, ctypes.byref(self._data())))
            if not self.registered:
                log.error("Windows did not accept the bar as an app bar")
                return None
        monitor = monitor_of(self.hwnd)
        data = self._data(band(monitor, monitor[1], thickness))
        shell32.SHAppBarMessage(ABM_QUERYPOS, ctypes.byref(data))  # the shell moves the top below other bars on this edge
        data.rc = wintypes.RECT(*band(monitor, data.rc.top, thickness))
        shell32.SHAppBarMessage(ABM_SETPOS, ctypes.byref(data))
        r = data.rc
        return r.left, r.top, r.right, r.bottom

    def release(self) -> None:
        if WINDOWS and self.registered:
            shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(self._data()))
            self.registered = False

    def behind(self, yes: bool) -> None:
        """Behind everything while a program is in full screen, on top again afterwards. The window keeps its place."""
        if WINDOWS:
            # HWND_BOTTOM = 1, HWND_TOPMOST = -1; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            user32.SetWindowPos(self.hwnd, 1 if yes else -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
