"""Reserves the top edge of a screen for the bar, as the Windows taskbar reserves the bottom one. Does nothing elsewhere.

Written for Corium after reading how YASB (MIT) does it; no code was taken. What we learnt from it:
- The shell answers through a message of our choosing, sent to the bar's own window
- "A full-screen program opened" also comes when the desktop itself gets the focus, so the desktop is ignored
- In full screen the bar goes behind, it is not hidden; position notices come in bursts, so they are gathered
- When Explorer restarts, every window hears it at once; the bar registers again once
What we learnt ourselves: a program that starts with the sign-in may be there before Explorer's taskbar. Then nobody takes the
request, or Trayium's helper does, whose window has the taskbar's class: so only Explorer's own window counts, and the bar asks
again (Bar.check in bar.py) until the work area shows that the room is really ours.
Unlike YASB, the rectangle comes from the monitor in physical pixels, and the space is also given back when Python exits.
"""

import atexit
import ctypes
import logging
import os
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
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    TASKBAR_CREATED = user32.RegisterWindowMessageW("TaskbarCreated")
else:
    TASKBAR_CREATED = -1


def _monitor(hwnd: int) -> MONITORINFO:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))  # 2: the nearest monitor
    return info


def monitor_of(hwnd: int) -> tuple[int, int, int, int]:
    r = _monitor(hwnd).rcMonitor
    return r.left, r.top, r.right, r.bottom


def _program(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return os.path.basename(path.value).lower() if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(process)


def taskbar() -> int:
    """Explorer's taskbar window, shown or hidden; 0 while there is none. Trayium's window of the same class does not count."""
    found = None
    while WINDOWS and (found := user32.FindWindowExW(None, found, "Shell_TrayWnd", None)):
        if _program(found) == "explorer.exe":
            return found
    return 0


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
        self.shell = 0      # the taskbar that knows about us; another one (Explorer started again) does not
        self.strip: tuple[int, int, int, int] | None = None  # what the shell gave
        atexit.register(self.release)  # Python ending without Qt's goodbye still gives the space back

    def _data(self, rect: tuple[int, int, int, int] | None = None) -> APPBARDATA:
        data = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd, uCallbackMessage=CALLBACK, uEdge=ABE_TOP)
        if rect:
            data.rc = wintypes.RECT(*rect)
        return data

    def reserve(self, thickness: int) -> tuple[int, int, int, int] | None:
        """Takes `thickness` physical pixels at the top of the window's monitor. Returns the strip the shell gave, or None when there
        is no taskbar yet or it did not accept the bar: ask again later."""
        if not WINDOWS:
            return None
        if not self.registered:
            self.shell = taskbar()
            if not self.shell or not shell32.SHAppBarMessage(ABM_NEW, ctypes.byref(self._data())):
                return None
            self.registered = True
        monitor = monitor_of(self.hwnd)
        data = self._data(band(monitor, monitor[1], thickness))
        shell32.SHAppBarMessage(ABM_QUERYPOS, ctypes.byref(data))  # the shell moves the top below other bars on this edge
        data.rc = wintypes.RECT(*band(monitor, data.rc.top, thickness))
        shell32.SHAppBarMessage(ABM_SETPOS, ctypes.byref(data))
        r = data.rc
        self.strip = r.left, r.top, r.right, r.bottom
        return self.strip

    def known(self) -> bool:
        """Registered with the taskbar that is there now."""
        return self.registered and self.shell == taskbar()

    def held(self) -> bool:
        """Is the room at the top really ours: does the work area begin below the strip?"""
        info = _monitor(self.hwnd)
        m = info.rcMonitor
        return self.strip is not None and (self.strip[0], self.strip[2]) == (m.left, m.right) and self.strip[1] >= m.top and info.rcWork.top >= self.strip[3]

    def release(self) -> None:
        if WINDOWS and self.registered:
            shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(self._data()))
            self.registered = False
            self.strip = None

    def behind(self, yes: bool) -> None:
        """Behind everything while a program is in full screen, on top again afterwards. The window keeps its place."""
        if WINDOWS:
            # HWND_BOTTOM = 1, HWND_TOPMOST = -1; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            user32.SetWindowPos(self.hwnd, 1 if yes else -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
