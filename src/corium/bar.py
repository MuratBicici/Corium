"""The bar: a window along the top of the screen with three capsules, and the modules' pieces inside them.

The windows are made by QML (Bar.qml), never by Python: see iumkit's window.py for why.
Each piece gets a context of its own: what its module gives it, and `bar` for the height.
"""

import logging
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

import iumkit
from iumkit.manifest import CAPSULES
from PySide6.QtCore import Property, QAbstractNativeEventFilter, QCoreApplication, QEvent, QObject, QRect, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine

from . import appbar
from .genie import icon_rect
from .strip import Strip

log = logging.getLogger("corium.bar")
HERE = Path(__file__).resolve().parent
HEIGHT = 36  # the whole strip, in logical pixels
INNER = 28   # a capsule inside it


@dataclass(frozen=True)
class Piece:
    key: str  # "module/piece", unique on the bar
    qml: Path
    capsule: str
    order: int
    context: dict = field(default_factory=dict, compare=False)


def arrange(pieces: list[Piece]) -> dict[str, list[Piece]]:
    """The pieces of every capsule, low order first, then by key, so the place never depends on which module started first."""
    out: dict[str, list[Piece]] = {capsule: [] for capsule in CAPSULES}
    for piece in sorted(pieces, key=lambda p: (p.order, p.key)):
        out[piece.capsule].append(piece)
    return out


class BarInfo(QObject):
    """`bar` in a piece. The bar decides the height, the piece its width."""

    height = Property(int, lambda self: INNER, constant=True)
    edge = Property(str, lambda self: "top", constant=True)


class Messages(QAbstractNativeEventFilter):
    """Windows messages for the bar windows: the shell's notices and Explorer restarting."""

    def __init__(self, bar: "Bar") -> None:
        super().__init__()
        self._bar = bar

    def nativeEventFilter(self, event_type, message):
        try:
            if bytes(event_type) == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message in (appbar.CALLBACK, appbar.TASKBAR_CREATED):
                    self._bar.message(msg.hWnd or 0, msg.message, msg.wParam, msg.lParam)
        except Exception:
            log.exception("A window message could not be handled")
        return False, 0


class BarWindow:
    """The bar on one screen."""

    def __init__(self, component: QQmlComponent, screen) -> None:
        self.screen = screen
        self.window = component.create()
        self.appbar: appbar.AppBar | None = None
        self.items: list[tuple] = []  # (item, context, component, piece): all kept alive together

    def ok(self) -> bool:
        return self.window is not None

    def hwnd(self) -> int:
        return int(self.window.winId())

    def show(self) -> None:
        self.window.setScreen(self.screen)
        self.place()
        self.window.show()
        self.appbar = self.appbar or appbar.AppBar(self.hwnd())
        self.place()

    def place(self) -> None:
        """Takes the space at the top and puts the window there, below any other bar on that edge."""
        area, ratio = self.screen.geometry(), self.screen.devicePixelRatio()
        top = area.y()
        if self.appbar and self.window.isVisible():
            given = self.appbar.reserve(round(HEIGHT * ratio))
            if given:
                top += round((given[1] - appbar.monitor_of(self.hwnd())[1]) / ratio)
        self.window.setGeometry(QRect(area.x(), top, area.width(), HEIGHT))

    def hide(self) -> None:
        if self.appbar:
            self.appbar.release()
        self.window.hide()

    def fill_gaps(self, on: bool, at_once: bool = False) -> None:
        """A window leans against the bar: the strip fills the gaps between the capsules (Bar.qml), or empties."""
        if self.window.property("filled") != on:
            self.window.setProperty("instant", at_once)
            self.window.setProperty("filled", on)

    def fill(self, pieces: list[Piece], engine: QQmlEngine, info: BarInfo) -> None:
        self.clear()
        for capsule, group in arrange(pieces).items():
            row = self.window.property(capsule)
            for piece in group:
                context = QQmlContext(engine.rootContext())
                for name, value in {**piece.context, "bar": info}.items():
                    context.setContextProperty(name, value)
                component = QQmlComponent(engine, QUrl.fromLocalFile(str(piece.qml)))
                item = component.create(context)
                if item is None:
                    log.error("Bar piece %s could not be loaded: %s", piece.key, component.errorString())
                    continue
                item.setParentItem(row)
                self.items.append((item, context, component, piece))

    def clear(self) -> None:
        for item, context, component, _piece in reversed(self.items):
            item.setParentItem(None)
            for part in (item, component, context):  # now, while the objects they show still exist
                part.deleteLater()
                QCoreApplication.sendPostedEvents(part, QEvent.Type.DeferredDelete)
        self.items = []

    def unload(self) -> None:
        self.hide()
        self.clear()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(self.window, QEvent.Type.DeferredDelete)


class Bar(QObject):
    def __init__(self, theme, i18n) -> None:
        super().__init__()
        self._engine = QQmlEngine(self)
        self._engine.addImportPath(str(Path(iumkit.__file__).resolve().parent / "qml"))
        self._engine.warnings.connect(lambda found: [log.warning("QML: %s", w.toString()) for w in found])
        self._context = {"theme": theme, "i18n": i18n}  # QML does not keep Python objects alive
        for name, value in self._context.items():
            self._engine.rootContext().setContextProperty(name, value)
        self._info = BarInfo()
        self._component = QQmlComponent(self._engine, QUrl.fromLocalFile(str(HERE / "qml" / "Bar.qml")), self._engine)
        self._windows: list[BarWindow] = []
        self._pieces: list[Piece] = []
        self.shown = False
        self._settle = QTimer(self, singleShot=True, interval=100)  # position notices come in bursts
        self._settle.timeout.connect(self.place)
        self._again = QTimer(self, singleShot=True, interval=0)  # Explorer's restart reaches every window at once
        self._again.timeout.connect(self._register_again)
        self._filter = Messages(self)
        self._strip = Strip(self)
        self._fills = True
        QCoreApplication.instance().installNativeEventFilter(self._filter)
        QGuiApplication.instance().primaryScreenChanged.connect(self._primary_changed)

    # --- showing ---
    def show(self) -> bool:
        if not self._windows:
            window = BarWindow(self._component, QGuiApplication.primaryScreen())
            if not window.ok():
                log.error("The bar could not be loaded: %s", self._component.errorString())
                return False
            self._watch(window.screen)
            window.fill(self._pieces, self._engine, self._info)
            self._windows.append(window)
        for window in self._windows:
            window.show()
        self.shown = True
        self.fill_gaps(self._fills)
        return True

    def fill_gaps(self, on: bool) -> None:
        """Whether the gaps between the capsules fill while a window leans against the bar."""
        self._fills = on
        if on and self.shown:
            self._strip.start()
        elif not on:
            self._strip.stop()
            for window in self._windows:
                window.fill_gaps(False)

    def hide(self) -> None:
        self._strip.stop()
        for window in self._windows:
            window.hide()
        self.shown = False

    def visible_windows(self) -> list[BarWindow]:
        return [w for w in self._windows if w.window.isVisible()]

    def icon_of(self, uid: str) -> tuple | None:
        """Where a task's icon is on the screen, physical pixels (for the genie), or None when it is not on the bar."""
        for window in self.visible_windows():
            items = [window.window.contentItem()]
            while items:
                item = items.pop()
                if item.objectName() == "task" and item.property("uid") == uid:
                    return None if item.property("leaving") else icon_rect(item)
                items.extend(item.childItems())
        return None

    def set_pieces(self, pieces: list[Piece]) -> None:
        if [(p.key, p.qml, p.capsule, p.order, id(p.context.get("module"))) for p in pieces] == [
                (p.key, p.qml, p.capsule, p.order, id(p.context.get("module"))) for p in self._pieces]:
            return
        self._pieces = pieces
        for window in self._windows:
            window.fill(pieces, self._engine, self._info)

    def stop(self) -> None:
        self._strip.stop()
        QCoreApplication.instance().removeNativeEventFilter(self._filter)
        for window in self._windows:
            window.unload()
        self._windows = []
        self._pieces = []

    # --- keeping its place ---
    def place(self) -> None:
        for window in self._windows:
            if window.window.isVisible():
                window.place()

    def _watch(self, screen) -> None:
        for signal in (screen.geometryChanged, screen.logicalDotsPerInchChanged, screen.physicalDotsPerInchChanged):
            signal.connect(self._settle.start)

    def _primary_changed(self, screen) -> None:
        for window in self._windows:
            window.screen = screen
            self._watch(screen)
        self._settle.start()

    def _register_again(self) -> None:
        for window in self._windows:
            if window.window.isVisible() and window.appbar:
                window.appbar.release()
                window.place()

    def message(self, hwnd: int, message: int, wparam: int, lparam: int) -> None:
        if message == appbar.TASKBAR_CREATED:
            self._again.start()
            return
        window = next((w for w in self._windows if w.window.isVisible() and w.hwnd() == hwnd), None)
        if window is None:
            return
        if wparam == appbar.ABN_POSCHANGED:
            self._settle.start()
        elif wparam == appbar.ABN_FULLSCREENAPP:
            full = bool(lparam)
            if full and not appbar.full_screen_is_real():
                return
            window.appbar.behind(full)
