"""The bar's picture from the last start, on the screen before Qt is there.

After the sign-in it takes seconds until Qt has been loaded, on a computer on which everything starts at once. A plain window of
Windows takes none of that: it shows how the bar looked when it was first drawn the last time, and goes when the bar has been drawn
again. The clock is left out, it would show the wrong time. Clicks go through to whatever is below. No Qt in here.
"""

import ctypes
import logging
import struct
import sys
import threading
import zlib
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("corium.curtain")
NAME = "bar.picture"
HEAD = struct.Struct("<4s4i")  # what it is, the picture's width and height, the screen's width and height; then the pixels, packed
MARK = b"iumB"
LONGEST = 30_000  # ms: should the bar never come, the picture goes on its own
_shown: "Curtain | None" = None


def write(file: Path, width: int, height: int, screen: tuple[int, int], pixels: bytes) -> None:
    """`pixels`: blue, green, red, alpha for every pixel, the colours already multiplied by alpha, row by row from the top."""
    if len(pixels) != width * height * 4:
        raise ValueError("the picture does not have its size")
    new = file.with_suffix(".new")
    new.write_bytes(HEAD.pack(MARK, width, height, *screen) + zlib.compress(pixels, 1))
    new.replace(file)


def read(file: Path, screen: tuple[int, int]) -> tuple[int, int, bytes] | None:
    """The picture, when there is one and it was made for a screen of this size."""
    try:
        data = file.read_bytes()
        mark, width, height, *size = HEAD.unpack_from(data)
        if mark != MARK or tuple(size) != tuple(screen) or not (0 < width <= screen[0] and 0 < height <= 400):
            return None
        unpack = zlib.decompressobj()
        pixels = unpack.decompress(data[HEAD.size:], width * height * 4 + 1)
        return (width, height, pixels) if unpack.eof and len(pixels) == width * height * 4 else None
    except (OSError, struct.error, zlib.error):
        return None


def taken(lock: Path) -> bool:
    """Is a Corium running already? Its lock file cannot be opened for writing then. (Only a guess; the engine decides later.)"""
    try:
        with lock.open("r+b"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class Curtain:
    """The window lives in a thread of its own, so that it answers Windows while Python loads Qt."""

    def __init__(self, file: Path) -> None:
        self._file = file
        self._thread_id = 0
        self._gone = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="curtain", daemon=True)
        self._thread.start()

    def drop(self) -> None:
        with self._lock:
            self._gone = True
            if self._thread_id:
                ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT

    def _run(self) -> None:
        try:
            self._show()
        except Exception as error:  # noqa: BLE001  (nothing depends on it: the bar comes as it always did)
            log.info("The bar's picture could not be shown: %s", error)

    def _show(self) -> None:
        user, gdi, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
        handle, whole, dword = wintypes.HANDLE, ctypes.c_int, wintypes.DWORD
        user.SetProcessDpiAwarenessContext.argtypes = [handle]
        user.SetProcessDpiAwarenessContext(handle(-4))  # per monitor, the second kind: what Qt asks for too, a moment later
        found = read(self._file, (user.GetSystemMetrics(0), user.GetSystemMetrics(1)))
        if found is None:
            return
        width, height, pixels = found
        user.CreateWindowExW.argtypes = [dword, wintypes.LPCWSTR, wintypes.LPCWSTR, dword, whole, whole, whole, whole, handle, handle, handle, ctypes.c_void_p]
        user.CreateWindowExW.restype = user.GetDC.restype = handle
        user.GetDC.argtypes = user.DestroyWindow.argtypes = [handle]
        user.ReleaseDC.argtypes = gdi.SelectObject.argtypes = [handle, handle]
        user.ShowWindow.argtypes = [handle, whole]
        user.SetTimer.argtypes = [handle, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        user.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), handle, wintypes.UINT, wintypes.UINT]
        user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user.UpdateLayeredWindow.argtypes = [handle, handle, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE), handle,
                                             ctypes.POINTER(wintypes.POINT), dword, ctypes.POINTER(BLENDFUNCTION), dword]
        gdi.CreateCompatibleDC.argtypes = gdi.DeleteDC.argtypes = gdi.DeleteObject.argtypes = [handle]
        gdi.CreateCompatibleDC.restype = gdi.CreateDIBSection.restype = gdi.SelectObject.restype = handle
        gdi.CreateDIBSection.argtypes = [handle, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), handle, dword]
        # A ready-made class, so that no message has to wait for Python. Layered, clicks go through, no taskbar button, never active, in front
        window = user.CreateWindowExW(0x80000 | 0x20 | 0x80 | 0x8000000 | 0x8, "Static", "", 0x80000000, 0, 0, width, height, None, None, None, None)
        if not window:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            screen = user.GetDC(None)
            memory, bits = gdi.CreateCompatibleDC(screen), ctypes.c_void_p()
            head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
            bitmap = gdi.CreateDIBSection(screen, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
            if bitmap:
                ctypes.memmove(bits, pixels, len(pixels))
                before = gdi.SelectObject(memory, bitmap)
                user.UpdateLayeredWindow(window, screen, ctypes.byref(wintypes.POINT(0, 0)), ctypes.byref(wintypes.SIZE(width, height)), memory,
                                         ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(BLENDFUNCTION(0, 0, 255, 1)), 2)  # ULW_ALPHA
                gdi.SelectObject(memory, before)
                gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            user.ReleaseDC(None, screen)
            message = wintypes.MSG()
            user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # now the thread has a queue
            with self._lock:
                if self._gone:
                    return
                self._thread_id = kernel.GetCurrentThreadId()
            user.ShowWindow(window, 8)  # SW_SHOWNA
            user.SetTimer(window, 1, LONGEST, None)
            while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0 and message.message != 0x0113:  # until WM_QUIT or our timer
                user.DispatchMessageW(ctypes.byref(message))
        finally:
            with self._lock:
                self._thread_id = 0
            user.DestroyWindow(window)


def show(folder: Path) -> None:
    """`folder`: Corium's own, where its settings are."""
    global _shown
    if sys.platform == "win32" and _shown is None and (folder / NAME).exists() and not taken(folder / "running.lock"):
        _shown = Curtain(folder / NAME)


def drop() -> None:
    global _shown
    if _shown is not None:
        _shown.drop()
        _shown = None
