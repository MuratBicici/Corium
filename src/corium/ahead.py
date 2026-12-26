"""Fetches the files Corium is about to load, several at a time, while the first of them are still being loaded.

At the sign-in every program starts at once, and Windows looks through each library before it may run. Python loads them one after the
other: on a computer that has just been started that took five seconds of the nine until the bar was there, and 0.4 s on the same
computer later. Here Windows gets them all early, from a few threads. Nothing is run or kept: a file that cannot be opened is skipped,
and Python loads everything as it always did, only from memory.
"""

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("corium.ahead")
THREADS = 6
# What the bar needs, in the order Python asks for it; the other libraries follow, the small ones first
FIRST = ("Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6Network.dll", "Qt6QmlModels.dll", "Qt6OpenGL.dll", "QtGui.pyd",
         "QtWidgets.pyd", "QtQuick.pyd", "QtQml.pyd", "QtNetwork.pyd", "QtOpenGL.pyd", "qwindows.dll")
SKIPPED = ("api-ms-",)


def order(files: list[Path]) -> list[Path]:
    """The bar's libraries first, then the rest from small to large."""
    rank = {name.lower(): n for n, name in enumerate(FIRST)}
    wanted = [f for f in files if f.suffix.lower() in (".dll", ".pyd") and not f.name.lower().startswith(SKIPPED)]
    return sorted(wanted, key=lambda f: (rank.get(f.name.lower(), len(rank)), f.stat().st_size if f.name.lower() not in rank else 0))


def _calls():
    k = ctypes.WinDLL("kernel32")
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileMappingW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR]
    k.CreateFileMappingW.restype = wintypes.HANDLE
    k.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    k.MapViewOfFile.restype = ctypes.c_void_p
    k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.PrefetchVirtualMemory.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_void_p, wintypes.ULONG]
    return k


def fetch(k, path: Path) -> bool:
    """Windows opens the library as it would to run it, which is when it looks through it, and reads it into memory."""
    file = k.CreateFileW(str(path), 0x80000000 | 0x20000000, 0x1 | 0x4, None, 3, 0, None)  # read and execute; shared; it must exist
    if file in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        section = k.CreateFileMappingW(file, None, 0x02 | 0x1000000, 0, 0, None)  # PAGE_READONLY | SEC_IMAGE
        if not section:
            return False
        try:
            view = k.MapViewOfFile(section, 0x4, 0, 0, 0)  # FILE_MAP_READ
            if view:
                span = (ctypes.c_size_t * 2)(view, path.stat().st_size)
                k.PrefetchVirtualMemory(k.GetCurrentProcess(), 1, span, 0)
                k.UnmapViewOfFile(view)
        finally:
            k.CloseHandle(section)
    finally:
        k.CloseHandle(file)
    return True


def begin(folder: Path) -> list[threading.Thread]:
    """Starts the threads. They end on their own; nobody waits for them."""
    if sys.platform != "win32":
        return []
    k = _calls()
    files = iter(order([f for f in folder.rglob("*") if f.is_file()]))
    lock = threading.Lock()

    def work() -> None:
        while True:
            with lock:
                path = next(files, None)
            if path is None:
                return
            try:
                fetch(k, path)
            except OSError as error:
                log.info("Not fetched early: %s", error)
    threads = [threading.Thread(target=work, name="ahead", daemon=True) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    return threads

