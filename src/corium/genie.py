"""A window that goes down flows into its icon on the bar, narrowing like a genie into its lamp, and flows back out
when its icon is clicked.

Windows' own animation cannot be bent into this shape, so it is turned off for every window on the bar, from the
moment the window is first seen (DWMWA_TRANSITIONS_FORCEDISABLED), and the genie is drawn instead. Turning it off only
when a window goes down was tried: Windows asks the shell where the window goes (HSHELL_GETMINRECT) only once its own
animation has begun, and both played. The cost: those windows also grow and shrink at once when maximised or restored.
Windows puts them back as they were when the bar goes or Corium stops.

The picture is the window itself: Windows keeps the last look of a window that went down, and draws it for us
(DWM thumbnails), cut into thin strips, each placed on its own, in a click-through window above everything that
is shown only while a genie flies. Python moves the strips, never touches the pixels. A window that is restored some
other way (Alt+Tab, the program itself) appears at once: Windows tells only after it is up, and another program's
window cannot be hidden from here.
"""

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes as w
from dataclasses import dataclass, field

from PySide6.QtCore import QCoreApplication, QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

log = logging.getLogger("corium.genie")
WINDOWS = sys.platform == "win32"

DURATION = 0.55        # seconds, one way
STRIP = 5              # physical pixels of the window in one strip: thinner is smoother, and costs more each picture
STRIPS = (24, 220)     # never fewer, never more
HOLD, FADE = 0.15, 0.12  # seconds: out of the icon, the strips stay over the window until it has drawn itself, then fade
ICON = 16              # logical pixels: the icon the genie flows into
EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND = 0x0016, 0x0017
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0000, 0x0002
DWMWA_TRANSITIONS_FORCEDISABLED, DWMWA_EXTENDED_FRAME_BOUNDS = 3, 9
DWM_TNP_RECTDESTINATION, DWM_TNP_RECTSOURCE, DWM_TNP_OPACITY, DWM_TNP_VISIBLE = 1, 2, 4, 8


def smooth(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def strips(t: float, frame: tuple, target: tuple, n: int) -> list[tuple[int, int, int, int]]:
    """Where each of the n strips of the window is drawn at t (0: the window as it was, 1: inside the icon), as
    (left, top, right, bottom). First the sides bend towards the icon, the nearer the more, then the whole sinks into it."""
    x0, y0, x1, y1 = frame
    tx0, ty0, tx1, ty1 = target
    bend = smooth(t / 0.4)
    sink = smooth((t - 0.18) / 0.82)
    sink = sink * sink * 0.35 + sink * 0.65
    ty = (ty0 + ty1) / 2
    span = max(1.0, abs(y0 - ty), abs(y1 - ty))  # the far edge of the window

    def row(v: float) -> tuple[float, float, float]:
        ys = y0 + v * (y1 - y0)
        y = ys + (ty - ys) * sink
        near = smooth(1 - min(1.0, abs(y - ty) / span))
        k = 1.0 if t >= 1 else near * bend
        return y, x0 + (tx0 - x0) * k, x1 + (tx1 - x1) * k

    rows = [row(i / n) for i in range(n + 1)]
    out = []
    for i in range(n):
        (ya, la, ra), (yb, lb, rb) = rows[i], rows[i + 1]
        top = round(ya)
        out.append((round((la + lb) / 2), top, round((ra + rb) / 2), max(round(yb), top + (1 if t < 1 else 0))))
    return out


def opacity(t: float) -> int:
    """The genie fades a little as it enters the icon."""
    return round(255 * (1 - smooth((t - 0.8) / 0.2) * 0.6))


def count(frame: tuple) -> int:
    return max(STRIPS[0], min(STRIPS[1], round((frame[3] - frame[1]) / STRIP)))


class PROPS(ctypes.Structure):
    _fields_ = [("flags", w.DWORD), ("dest", w.RECT), ("src", w.RECT), ("opacity", ctypes.c_ubyte), ("visible", w.BOOL), ("client", w.BOOL)]


class Win32:
    """What the genie asks of user32 and dwmapi."""

    def __init__(self) -> None:
        u, d = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
        self.HOOK = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
        for function, takes, gives in (
            (u.IsWindow, [w.HWND], w.BOOL), (u.IsIconic, [w.HWND], w.BOOL), (u.GetWindowRect, [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL),
            (u.SetWinEventHook, [w.DWORD, w.DWORD, w.HMODULE, self.HOOK, w.DWORD, w.DWORD, w.DWORD], w.HANDLE), (u.UnhookWinEvent, [w.HANDLE], w.BOOL),
            (d.DwmSetWindowAttribute, [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD], ctypes.c_long),
            (d.DwmGetWindowAttribute, [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD], ctypes.c_long),
            (d.DwmRegisterThumbnail, [w.HWND, w.HWND, ctypes.POINTER(w.HANDLE)], ctypes.c_long),
            (d.DwmUnregisterThumbnail, [w.HANDLE], ctypes.c_long), (d.DwmUpdateThumbnailProperties, [w.HANDLE, ctypes.POINTER(PROPS)], ctypes.c_long),
            (d.DwmQueryThumbnailSourceSize, [w.HANDLE, ctypes.POINTER(w.SIZE)], ctypes.c_long), (d.DwmFlush, [], ctypes.c_long),
        ):
            function.argtypes, function.restype = takes, gives
        self.u, self.d = u, d
        self._callback = None  # kept alive while hooked

    def transitions(self, hwnd: int, on: bool) -> bool:
        """Windows' own animations for this window, on or off; False if Windows would not (a program run as administrator)."""
        value = ctypes.c_int(0 if on else 1)
        return self.d.DwmSetWindowAttribute(hwnd, DWMWA_TRANSITIONS_FORCEDISABLED, ctypes.byref(value), 4) == 0

    def frame(self, hwnd: int) -> tuple | None:
        """The window as seen, physical pixels, without the invisible borders it is sized with."""
        r = w.RECT()
        if self.d.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            return None
        return (r.left, r.top, r.right, r.bottom) if r.right > r.left and r.bottom > r.top else None

    def rect(self, hwnd: int) -> tuple:
        r = w.RECT()
        self.u.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def alive(self, hwnd: int) -> bool:
        return bool(self.u.IsWindow(hwnd))

    def down(self, hwnd: int) -> bool:
        return bool(self.u.IsIconic(hwnd))

    def hook(self, told) -> list:
        """told(event, hwnd) for windows going down, coming up and moving."""
        def notice(_hook, event, hwnd, id_object, id_child, _thread, _time):
            if hwnd and id_object == 0 and id_child == 0:  # the window itself
                told(event, hwnd)
        self._callback = self.HOOK(notice)
        hooks = [self.u.SetWinEventHook(a, b, None, self._callback, 0, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
                 for a, b in ((EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND), (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE))]
        return [h for h in hooks if h]

    def unhook(self, hooks: list) -> None:
        for h in hooks:
            self.u.UnhookWinEvent(h)

    # --- the picture, drawn by Windows ---
    def register(self, into: int, source: int) -> int:
        handle = w.HANDLE()
        ok = self.d.DwmRegisterThumbnail(into, source, ctypes.byref(handle)) == 0
        return (handle.value or 0) if ok else 0

    def unregister(self, handle: int) -> None:
        self.d.DwmUnregisterThumbnail(handle)

    def size(self, handle: int) -> tuple[int, int]:
        s = w.SIZE()
        self.d.DwmQueryThumbnailSourceSize(handle, ctypes.byref(s))
        return s.cx, s.cy

    def place(self, handle: int, dest: tuple, src: tuple, alpha: int) -> None:
        p = PROPS(DWM_TNP_RECTDESTINATION | DWM_TNP_RECTSOURCE | DWM_TNP_OPACITY | DWM_TNP_VISIBLE, w.RECT(*dest), w.RECT(*src), alpha, True, False)
        self.d.DwmUpdateThumbnailProperties(handle, ctypes.byref(p))

    def alpha(self, handle: int, alpha: int) -> None:
        p = PROPS(DWM_TNP_OPACITY, w.RECT(), w.RECT(), alpha, True, False)
        self.d.DwmUpdateThumbnailProperties(handle, ctypes.byref(p))

    def hide(self, handle: int) -> None:
        p = PROPS(DWM_TNP_VISIBLE, w.RECT(), w.RECT(), 0, False, False)
        self.d.DwmUpdateThumbnailProperties(handle, ctypes.byref(p))

    def flush(self) -> None:
        """Waits for the screen's next picture."""
        self.d.DwmFlush()


@dataclass
class Flight:
    hwnd: int
    frame: tuple          # the window, as it was before it went down
    target: tuple         # the icon
    origin: tuple         # the overlay's top left, physical: strips are placed relative to it
    thumbs: list
    size: tuple
    way: int = 1          # 1 into the icon, -1 out of it
    t: float = 0.0
    landed: bool = False
    pictures: int = 0
    began: float = field(default_factory=time.perf_counter)
    then: list = field(default_factory=list)  # done on the main thread when it lands coming out


class Overlay(QWidget):
    """The click-through window the genie is drawn in; shown only while one flies."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Corium genie")

    def hwnd(self) -> int:
        return int(self.winId())


class Genie(QObject):
    """Turns Windows' animation off for the windows on the bar (`track`), and flies the genie when one goes down
    (Windows' notice) or comes out of its icon (`rise`, from a click on the icon)."""

    landed = Signal(int)  # from the flying thread to the main thread

    def __init__(self, icon_of, win32=None, overlay=None) -> None:
        super().__init__()
        self._icon_of = icon_of  # hwnd -> the icon on the bar, physical (left, top, right, bottom), or None
        self._w = win32 if win32 is not None else (Win32() if WINDOWS else None)
        self._tracked: set[int] = set()   # windows whose animation is ours
        self._frames: dict[int, tuple] = {}
        self._flights: dict[int, Flight] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._hooks: list = []
        self._overlay = None
        self._make_overlay = overlay or Overlay  # tests give a stand-in
        self._failed = False
        self.landed.connect(self._landed, Qt.ConnectionType.QueuedConnection)
        self._rest = QTimer(self, singleShot=True, interval=300)  # the overlay goes when nothing has flown for a while
        self._rest.timeout.connect(self._hide_overlay)

    # --- which windows ---
    def start(self) -> None:
        if self._w is not None and not self._hooks:
            self._hooks = self._w.hook(self._notice)

    def stop(self) -> None:
        """Windows' own animations back for every window, and the flights end where they are."""
        if self._w is None:
            return
        self._w.unhook(self._hooks)
        self._hooks = []
        for hwnd in list(self._flights):
            self._end(hwnd)
        for hwnd in self._tracked:
            if self._w.alive(hwnd):
                self._w.transitions(hwnd, True)
        self._tracked.clear()
        self._frames.clear()
        self._hide_overlay()

    def track(self, hwnds) -> None:
        """The windows now on the bar. New ones lose Windows' animation; their look is remembered from now on."""
        if self._w is None or not self._hooks:
            return
        hwnds = set(hwnds)
        for hwnd in hwnds - self._tracked:
            if self._w.transitions(hwnd, False):
                self._tracked.add(hwnd)
                self._seen(hwnd)
        for hwnd in self._tracked - hwnds:
            self._tracked.discard(hwnd)
            self._frames.pop(hwnd, None)
            if self._w.alive(hwnd):  # hidden, not closed: as it was
                self._w.transitions(hwnd, True)

    def ours(self, hwnd: int) -> bool:
        return hwnd in self._tracked

    def _seen(self, hwnd: int) -> None:
        if not self._w.down(hwnd):
            frame = self._w.frame(hwnd)
            if frame:
                self._frames[hwnd] = frame

    def _notice(self, event: int, hwnd: int) -> None:
        try:
            if hwnd not in self._tracked:
                return
            if event == EVENT_OBJECT_LOCATIONCHANGE:
                self._seen(hwnd)
            elif event == EVENT_SYSTEM_MINIMIZESTART:
                self.fall(hwnd)
            elif event == EVENT_SYSTEM_MINIMIZEEND:
                flight = self._flights.get(hwnd)
                if flight is not None and flight.way > 0:  # up again some other way, while still flying down
                    self._end(hwnd)
        except Exception:
            if not self._failed:
                self._failed = True
                log.exception("A window notice could not be handled")

    # --- flying ---
    def fall(self, hwnd: int) -> bool:
        """The window went down: into its icon."""
        flight = self._flights.get(hwnd)
        if flight is not None and not flight.landed:
            flight.way, flight.then = 1, []
            return True
        return self._fly(hwnd, 1, None)

    def rise(self, hwnd: int, then) -> bool:
        """Out of the icon, then `then()` (which brings the window up). False when there is nothing to fly: the caller
        brings it up at once."""
        if hwnd not in self._tracked:
            return False
        flight = self._flights.get(hwnd)
        if flight is not None and not flight.landed:
            if flight.way < 0:
                return True  # already on its way out
            flight.way, flight.then = -1, [then]
            return True
        return self._fly(hwnd, -1, then)

    def _fly(self, hwnd: int, way: int, then) -> bool:
        frame, target = self._frames.get(hwnd), self._icon_of(hwnd)
        if not frame or not target:
            return False
        overlay = self._show_overlay()
        origin = self._w.rect(overlay.hwnd())[:2]
        n = count(frame)
        thumbs = [self._w.register(overlay.hwnd(), hwnd) for _ in range(n)]
        if not all(thumbs):
            for handle in thumbs:
                if handle:
                    self._w.unregister(handle)
            return False
        flight = Flight(hwnd, frame, target, origin, thumbs, self._w.size(thumbs[0]), way, 0.0 if way > 0 else 1.0, then=[then] if then else [])
        self._draw(flight)  # the first picture right away: the window has already gone
        with self._lock:
            self._flights[hwnd] = flight
        self._rest.stop()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="genie", daemon=True)
            self._thread.start()
        return True

    def _draw(self, f: Flight) -> None:
        sw, sh = f.size
        n = len(f.thumbs)
        ox, oy = f.origin
        alpha = opacity(f.t)
        for i, (rect, handle) in enumerate(zip(strips(f.t, f.frame, f.target, n), f.thumbs)):
            l, t, r, b = rect
            self._w.place(handle, (l - ox, t - oy, r - ox, b - oy), (0, round(i * sh / n), sw, round((i + 1) * sh / n)), alpha)

    def _run(self) -> None:
        """The flying thread: every flight a step further at every picture of the screen, until all have landed."""
        last = time.perf_counter()
        while True:
            with self._lock:
                flying = [f for f in self._flights.values() if not f.landed]
            if not flying:
                return
            now = time.perf_counter()
            step, last = (now - last) / DURATION, now
            for f in flying:
                try:
                    f.t = min(1.0, max(0.0, f.t + f.way * step))
                    self._draw(f)
                    f.pictures += 1
                    if (f.way > 0 and f.t >= 1) or (f.way < 0 and f.t <= 0):
                        f.landed = True
                        self.landed.emit(f.hwnd)
                except Exception:
                    f.landed = True
                    self.landed.emit(f.hwnd)
                    log.exception("The genie could not fly")
            self._w.flush()

    def _landed(self, hwnd: int) -> None:
        flight = self._flights.get(hwnd)
        if flight is None:
            return
        took = time.perf_counter() - flight.began
        log.info("Genie %s: %d strips, %d pictures in %.0f ms", "down" if flight.way > 0 else "up", len(flight.thumbs), flight.pictures, took * 1000)
        if flight.way < 0:  # out of the icon: the window comes up under the strips, which stay until it has drawn itself
            for then in flight.then:
                then()
            self._fade(hwnd, flight)
        else:
            self._end(hwnd, flight)

    def _fade(self, hwnd: int, flight: Flight) -> None:
        began = time.perf_counter()
        timer = QTimer(self, interval=15)

        def step() -> None:
            gone = time.perf_counter() - began - HOLD
            if self._flights.get(hwnd) is not flight:
                timer.stop()
                timer.deleteLater()
            elif gone >= FADE:
                timer.stop()
                timer.deleteLater()
                self._end(hwnd, flight)
            elif gone > 0:
                for handle in flight.thumbs:
                    self._w.alpha(handle, round(255 * (1 - smooth(gone / FADE))))

        timer.timeout.connect(step)
        timer.start()

    def _end(self, hwnd: int, flight: Flight | None = None) -> None:
        with self._lock:
            current = self._flights.get(hwnd)
            if current is None or (flight is not None and current is not flight):
                return
            current.landed = True
            del self._flights[hwnd]
        for handle in current.thumbs:
            self._w.hide(handle)
            self._w.unregister(handle)
        if not self._flights:
            self._rest.start()

    # --- the overlay ---
    def _show_overlay(self) -> Overlay:
        if self._overlay is None:
            self._overlay = self._make_overlay()
            self._w.transitions(self._overlay.hwnd(), False)  # it appears and goes without a fade of its own
        screen = QGuiApplication.primaryScreen() if isinstance(QCoreApplication.instance(), QGuiApplication) else None
        if screen is not None:
            self._overlay.setGeometry(screen.virtualGeometry())
        if not self._overlay.isVisible():
            self._overlay.show()
        return self._overlay

    def _hide_overlay(self) -> None:
        if self._overlay is not None and not self._flights:
            self._overlay.hide()


def icon_rect(item, size: float = ICON) -> tuple | None:
    """A bar item's middle, as a square of `size` logical pixels, in physical pixels of the screen."""
    window = item.window()
    if window is None or not item.isVisible() or item.width() <= 0:
        return None
    screen = window.screen()
    middle = item.mapToGlobal(QPointF(item.width() / 2, item.height() / 2))
    area, ratio = screen.geometry(), screen.devicePixelRatio()
    x, y = area.x() + (middle.x() - area.x()) * ratio, area.y() + (middle.y() - area.y()) * ratio
    half = size * ratio / 2
    return round(x - half), round(y - half), round(x + half), round(y + half)
