"""Wakes the graphics card's driver while Corium is still being put together.

Qt opens the card when the first window is drawn, and Corium stands still for that long: about 0.1 s, because Windows has to load the
driver first. Opening the card once from a thread of our own at the very start brings the driver in meanwhile. The card opened here is
only kept until the bar has been drawn, so that Windows does not unload the driver in between. If anything goes wrong nothing is lost:
Qt opens the card as it always did.
"""

import ctypes
import logging
import sys
import threading

log = logging.getLogger("corium.graphics")
HARDWARE, BGRA, SDK_VERSION = 1, 0x20, 7
_kept: list[int] = []


def _open() -> None:
    try:
        card, level = ctypes.c_void_p(), ctypes.c_int()
        # The same call as Qt's: the first card, no debugging, BGRA for windows one can see through
        if ctypes.WinDLL("d3d11").D3D11CreateDevice(None, HARDWARE, None, BGRA, None, 0, SDK_VERSION, ctypes.byref(card), ctypes.byref(level), None) >= 0 and card.value:
            _kept.append(card.value)
    except OSError as error:
        log.info("The graphics driver was not woken early: %s", error)


def wake() -> threading.Thread | None:
    if sys.platform != "win32":
        return None
    thread = threading.Thread(target=_open, name="graphics", daemon=True)
    thread.start()
    return thread


def let_go() -> None:
    """Qt has the card open now."""
    while _kept:
        card = _kept.pop()
        table = ctypes.cast(card, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(card)  # IUnknown.Release
