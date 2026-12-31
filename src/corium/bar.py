"""The bar: a window along the top of the screen with three capsules, and the modules' pieces inside them.

The windows are made by QML (Bar.qml), never by Python: see iumkit's window.py for why.
Each piece gets a context of its own: what its module gives it, and `bar` for the height.

The bar comes before the modules: it is shown with Corium's own pieces, and the others come in one after another. Until then an
empty place as wide as last time is kept for each (`expect`), so nothing moves when they arrive.
"""

import logging
import math
from ctypes import wintypes
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import iumkit
from PySide6.QtCore import Q_ARG, Property, QAbstractNativeEventFilter, QCoreApplication, QEvent, QMetaObject, QObject, QRect, QSizeF, QTimer, QUrl, Signal
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine

from . import appbar
from .places import arrange, move
from .strip import Strip

log = logging.getLogger("corium.bar")
HERE = Path(__file__).resolve().parent
HEIGHT = 36  # the whole strip, in logical pixels
INNER = 28   # a capsule inside it
# The place of a piece that is still to come, with the piece as it looked the last time, pale; a Row leaves out what has no height
GAP = b"""import QtQuick
Item { id: gap; objectName: 'gap'; height: 28; property url still
    Image { anchors.fill: parent; source: gap.still; cache: false; opacity: 0.4 } }"""
SOON, LATER, FRESH = 500, 5000, 60  # ms, ms, s: how often the bar looks whether its room is still its own, at first and after a minute
LOADED = 1500                       # ms until the pictures in a bar nobody sees have been loaded
TRIES = 5                           # so often it registers again without getting the room, then it lets it be


@dataclass(frozen=True)
class Piece:
    key: str  # "module/piece", unique on the bar
    qml: Path
    capsule: str
    order: int
    context: dict = field(default_factory=dict, compare=False)

    def same(self, other: "Piece") -> bool:
        """The same piece of the same running module: a module that was started again brings a new one."""
        return self == other and self.context.get("module") is other.context.get("module")


def whole(dots: int, ratio: float) -> int:
    """The logical width that covers so many screen pixels and is a whole number of them itself. At 150 % 2560 pixels are 1706.67:
    a window of 1707 would be 2560.5 pixels wide, and Windows would stretch its picture over 2561. 0 when none is near."""
    first = math.ceil(dots / ratio - 1e-3)
    return next((n for n in range(first, first + 9) if abs(n * ratio - round(n * ratio)) < 1e-3), 0)


def still_name(key: str) -> str:
    return key.replace("/", "-") + ".png"


class BarInfo(QObject):
    """`bar` in a piece. The bar decides the height, the piece its width."""

    height = Property(int, lambda self: INNER, constant=True)
    edge = Property(str, lambda self: "top", constant=True)


class Dark(QObject):
    """`lamps` for a bar without lights (lights.py)."""

    on = Property(bool, lambda self: False, constant=True)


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

    def __init__(self, component: QQmlComponent, screen, stills: Path | None = None) -> None:
        self.screen = screen
        self.stills = stills  # the folder with the pictures of the pieces
        self.window = component.create()
        self.appbar: appbar.AppBar | None = None
        self.items: list[tuple] = []  # (item, context, component, piece): all kept alive together
        self.gaps: dict[str, tuple] = {}  # key -> (item, component), the places kept for pieces to come
        self.places: list[Piece] = []     # the pieces and the gaps, as `arrange` wants them
        self.lost = 0    # looks in a row at which the room at the top was not ours
        self.tried = 0   # registered again that often without getting it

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
        top, width, over = area.y(), area.width(), 0.0
        if self.appbar and self.window.isVisible():
            given = self.appbar.reserve(round(HEIGHT * ratio))
            if given:
                top += round((given[1] - appbar.monitor_of(self.hwnd())[1]) / ratio)
        left, _top, right, _bottom = appbar.monitor_of(self.hwnd()) if self.appbar else (0, 0, 0, 0)
        dots = right - left if abs(right - left - width * ratio) < 2 else round(width * ratio)
        if (wide := whole(dots, ratio)) and not self._beside(QRect(area.x(), top, wide, HEIGHT)):
            width, over = wide, wide - dots / ratio  # the end of it lies beyond the screen
        self.window.setProperty("over", over)
        self.window.setGeometry(QRect(area.x(), top, width, HEIGHT))

    def _beside(self, strip: QRect) -> bool:
        """Is there a screen on the right, on which the end of the bar would show?"""
        others = (s.geometry() for s in QGuiApplication.screens() if s != self.screen)
        return any(o.x() > strip.x() and o.top() <= strip.bottom() and o.bottom() >= strip.top() for o in others)

    def check(self) -> None:
        """Is the room at the top still ours? Around the sign-in Explorer may come after the bar, or forget it."""
        bar = self.appbar
        if bar is None or not self.window.isVisible():
            return
        if not bar.known():
            if appbar.taskbar():  # a taskbar that does not know us
                bar.release()
                self.place()
                if bar.registered:
                    log.info("The taskbar is there now, the bar has asked it for its room")
        elif bar.held():
            self.lost = self.tried = 0
        else:
            self.lost += 1  # one look may fall between Explorer's answer and what it does
            if self.lost >= 2 and self.tried < TRIES:
                self.lost, self.tried = 0, self.tried + 1
                log.info("The work area does not begin below the bar, it registers again")
                bar.release()
                self.place()

    def hide(self) -> None:
        if self.appbar:
            self.appbar.release()
        self.window.hide()

    def fill_gaps(self, on: bool, at_once: bool = False) -> None:
        """A window leans against the bar: the strip fills the gaps between the capsules (Bar.qml), or empties."""
        if self.window.property("filled") != on:
            self.window.setProperty("instant", at_once)
            self.window.setProperty("filled", on)

    def fill(self, pieces: list[Piece], engine: QQmlEngine, info: BarInfo, expected: dict | None = None, moved: dict | None = None) -> None:
        """Brings the pieces in line with `pieces`. One that is there already stays as it is: only what is new is made and only what
        is gone is taken away, so nothing blinks. `expected`: key -> (capsule, order, width) of pieces to come. `moved`: what the user has moved (places.py)."""
        keep = [i for i in self.items if any(i[3].same(p) for p in pieces)]
        self._drop([i for i in self.items if i not in keep])
        self.items = keep
        here = {i[3].key: i[0] for i in keep}
        for piece in pieces:
            if piece.key not in here and (made := self._make(piece, engine, info)) is not None:
                self.items.append(made)
                here[piece.key] = made[0]
        self._keep_places({k: v for k, v in (expected or {}).items() if k not in {p.key for p in pieces}}, engine)
        self.places = [i[3] for i in self.items] + [Piece(key, HERE, expected[key][0], expected[key][1]) for key in self.gaps]
        self.order(moved)

    def order(self, moved: dict | None) -> None:
        here = {i[3].key: i[0] for i in self.items}
        for capsule, group in arrange(self.places, moved).items():
            row = self.window.property(capsule)
            wanted = [here[p.key] if p.key in here else self.gaps[p.key][0] for p in group]
            for item in wanted:
                if item.parentItem() != row:
                    item.setParentItem(row)
            if [i for i in row.childItems() if i in wanted] != wanted:
                for before, item in pairwise(wanted):
                    item.stackAfter(before)
        QMetaObject.invokeMethod(self.window.property("movement"), "know")

    def key_of(self, item) -> str:
        """The key of a piece or a gap from its item; "" for anything else."""
        there = [(i[3].key, i[0]) for i in self.items] + [(key, gap[0]) for key, gap in self.gaps.items()]
        return next((key for key, one in there if one == item), "") if item is not None else ""

    def _make(self, piece: Piece, engine: QQmlEngine, info: BarInfo) -> tuple | None:
        context = QQmlContext(engine.rootContext())
        for name, value in {**piece.context, "bar": info}.items():
            context.setContextProperty(name, value)
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(piece.qml)))
        item = component.create(context)
        if item is None:
            log.error("Bar piece %s could not be loaded: %s", piece.key, component.errorString())
            return None
        return item, context, component, piece

    def _keep_places(self, expected: dict, engine: QQmlEngine) -> None:
        for key in [k for k in self.gaps if k not in expected]:
            self._delete(*self.gaps.pop(key))
        for key, (_capsule, _order, width) in expected.items():
            if key not in self.gaps:
                component = QQmlComponent(engine)
                component.setData(GAP, QUrl())
                item = component.create()
                item.setSize(QSizeF(width, INNER))
                if self.stills and (file := self.stills / still_name(key)).exists():
                    item.setProperty("still", QUrl.fromLocalFile(str(file)))
                self.gaps[key] = (item, component)

    def _delete(self, item, *rest) -> None:
        item.setParentItem(None)
        for part in (item, *rest):  # now, while the objects they show still exist
            part.deleteLater()
            QCoreApplication.sendPostedEvents(part, QEvent.Type.DeferredDelete)

    def _drop(self, items: list[tuple]) -> None:
        for item, context, component, _piece in reversed(items):
            self._delete(item, component, context)

    def widths(self) -> dict[str, list]:
        """key -> [capsule, order, width] of the pieces that are there, for `expect` at the next start."""
        return {p.key: [p.capsule, p.order, round(item.width())] for item, _context, _component, p in self.items if item.isVisible() and item.width() >= 1}

    def clear(self) -> None:
        self._drop(self.items)
        self.items = []
        self._keep_places({}, None)

    def unload(self) -> None:
        self.hide()
        self.clear()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(self.window, QEvent.Type.DeferredDelete)


class Bar(QObject):
    moved = Signal(dict)  # the user has moved a piece: what `arrangement` is from now on
    drawn = Signal()  # once, after the first picture of the bar is on its way

    def __init__(self, theme, i18n, stills: Path | None = None, lights: QObject | None = None) -> None:
        super().__init__()
        self.stills = stills
        self._rehearsal: BarWindow | None = None
        self._engine = QQmlEngine(self)
        self._engine.addImportPath(str(Path(iumkit.__file__).resolve().parent / "qml"))
        self._engine.warnings.connect(lambda found: [log.warning("QML: %s", w.toString()) for w in found])
        self._context = {"theme": theme, "i18n": i18n, "lamps": lights or Dark(self)}  # QML does not keep Python objects alive
        for name, value in self._context.items():
            self._engine.rootContext().setContextProperty(name, value)
        self._info = BarInfo()
        self._component = QQmlComponent(self._engine, QUrl.fromLocalFile(str(HERE / "qml" / "Bar.qml")), self._engine)
        self._windows: list[BarWindow] = []
        self._pieces: list[Piece] = []
        self._expected: dict = {}
        self._moved: dict = {}
        self.shown = False
        self._settle = QTimer(self, singleShot=True, interval=100)  # position notices come in bursts
        self._settle.timeout.connect(self.place)
        self._again = QTimer(self, singleShot=True, interval=0)  # Explorer's restart reaches every window at once
        self._again.timeout.connect(self._register_again)
        self._look = QTimer(self)  # a taskbar that comes late, or forgets the bar
        self._look.timeout.connect(self.check)
        self._looks = 0
        self._filter = Messages(self)
        self._strip = Strip(self)
        self._fills = True
        QCoreApplication.instance().installNativeEventFilter(self._filter)
        QGuiApplication.instance().primaryScreenChanged.connect(self._primary_changed)

    # --- showing ---
    def show(self) -> bool:
        if not self._windows:
            window = BarWindow(self._component, QGuiApplication.primaryScreen(), self.stills)
            if not window.ok():
                log.error("The bar could not be loaded: %s", self._component.errorString())
                return False
            self._watch(window.screen)
            window.fill(self._pieces, self._engine, self._info, self._expected, self._moved)
            self._listen(window)
            window.window.afterAnimating.connect(self._first_picture)  # on this thread, just before the picture is drawn
            self._windows.append(window)
        for window in self._windows:
            window.show()
        self.shown = True
        self._look_closely()
        self.fill_gaps(self._fills)
        return True

    def _first_picture(self) -> None:
        for window in self._windows:
            window.window.afterAnimating.disconnect(self._first_picture)
        QTimer.singleShot(0, self, self.drawn.emit)  # when the drawing thread has what it needs from this one

    # --- pictures for the next start ---
    def keep_stills(self) -> None:
        """The pieces as they look now, for the places kept for them at the next start."""
        if not self.shown or self.stills is None:
            return
        self.stills.mkdir(parents=True, exist_ok=True)
        here = {key: item for window in self._windows[:1] for item, _context, _component, piece in window.items if (key := piece.key) in window.widths()}
        for file in self.stills.glob("*.png"):
            if file.name not in {still_name(key) for key in here}:
                file.unlink(missing_ok=True)
        for key, item in here.items():
            # In QML: from Python the picture is gone again before it can be saved (PySide 6.12)
            QMetaObject.invokeMethod(self._windows[0].window, "still", Q_ARG("QVariant", item), Q_ARG("QVariant", str(self.stills / still_name(key))))

    def rehearse(self, pieces: list[Piece], places: dict, done) -> None:
        """Sets up a second bar that nobody sees, as this one will stand there first at the next start, and gives its picture to `done`.
        What is in the middle (the clock) is left out."""
        self.end_rehearsal()
        window = BarWindow(self._component, QGuiApplication.primaryScreen(), self.stills)
        if not window.ok():
            return
        window.window.setScreen(window.screen)
        window.place()
        window.window.contentItem().setSize(QSizeF(window.window.size()))  # Windows does that for a window that is shown
        window.fill(pieces, self._engine, self._info, places, self._moved)
        for item, _context, _component, piece in window.items:
            if piece.capsule == "center":
                item.setOpacity(0)
        self._rehearsal = window
        QTimer.singleShot(LOADED, self, lambda: self._photograph(window, done))

    def _photograph(self, window: BarWindow, done) -> None:
        if window is not self._rehearsal:
            return
        image, ratio = window.window.grabWindow(), window.screen.devicePixelRatio()
        wide = min(image.width(), round(window.screen.geometry().width() * ratio))  # the window may be a little wider than the screen
        self.end_rehearsal()
        if not image.isNull():
            done(image.copy(0, 0, wide, image.height()).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))

    def end_rehearsal(self) -> None:
        if self._rehearsal is not None:
            self._rehearsal.unload()
            self._rehearsal = None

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
        self._look.stop()
        for window in self._windows:
            window.hide()
        self.shown = False

    def visible_windows(self) -> list[BarWindow]:
        return [w for w in self._windows if w.window.isVisible()]

    def icon_of(self, uid: str) -> tuple | None:
        """Where a task's icon is on the screen, physical pixels (for the genie), or None when it is not on the bar."""
        for window in self.visible_windows():
            from .genie import icon_rect  # only the genie asks

            items = [window.window.contentItem()]
            while items:
                item = items.pop()
                if item.objectName() == "task" and item.property("uid") == uid:
                    return None if item.property("leaving") else icon_rect(item)
                items.extend(item.childItems())
        return None

    def set_pieces(self, pieces: list[Piece]) -> None:
        if len(pieces) == len(self._pieces) and all(new.same(old) for new, old in zip(pieces, self._pieces)):
            return
        self._pieces = pieces
        self._fill()

    def expect(self, places: dict) -> None:
        """Keeps an empty place for pieces whose module is still to start: key -> (capsule, order, width). {}: nobody else comes."""
        if places != self._expected:
            self._expected = places
            self._fill()

    def _fill(self) -> None:
        for window in self._windows:
            window.fill(self._pieces, self._engine, self._info, self._expected, self._moved)

    # --- moving the pieces ---
    def arrangement(self, moved: dict) -> None:
        """Where the user has put the pieces (places.py); {}: where their manifests say."""
        if moved != self._moved:
            self._moved = moved
            for window in self._windows:
                mover = window.window.property("movement")
                QMetaObject.invokeMethod(mover, "note")
                window.order(moved)
                QMetaObject.invokeMethod(mover, "glide")  # from where they were

    def _listen(self, window: BarWindow) -> None:
        mover = window.window.property("movement")
        mover.wanted.connect(lambda item, side, before, after: self._move(window, item, side, before, after))
        mover.settled.connect(lambda: self.moved.emit(self._moved))

    def _move(self, window: BarWindow, item, side: str, before, after) -> None:
        """While it is still in the hand. Only the order changes, nothing is made or deleted: this comes from inside the mouse's events."""
        if key := window.key_of(item):
            self.arrangement(move(window.places, self._moved, key, side, window.key_of(before), window.key_of(after)))

    def widths(self) -> dict[str, list]:
        return self._windows[0].widths() if self.shown else {}

    def stop(self) -> None:
        self.end_rehearsal()
        self._strip.stop()
        self._look.stop()
        QCoreApplication.instance().removeNativeEventFilter(self._filter)
        for window in self._windows:
            window.unload()
        self._windows = []
        self._pieces = []
        self.shown = False

    # --- keeping its place ---
    def _look_closely(self) -> None:
        """Often for a minute, then now and then."""
        self._looks = FRESH * 1000 // SOON
        self._look.start(SOON)

    def check(self) -> None:
        if self._looks:
            self._looks -= 1
            if not self._looks:
                self._look.start(LATER)
        screen = QGuiApplication.primaryScreen()
        if screen is not None and any(w.screen != screen for w in self._windows):
            self._primary_changed(screen)
        for window in self._windows:
            window.check()

    def place(self) -> None:
        for window in self._windows:
            if window.window.isVisible():
                window.place()

    def _watch(self, screen) -> None:
        for signal in (screen.geometryChanged, screen.logicalDotsPerInchChanged, screen.physicalDotsPerInchChanged):
            signal.connect(self._settle.start)

    def _primary_changed(self, screen) -> None:
        if screen is None:  # no screen for a moment; `check` finds the next one
            return
        for window in self._windows:
            window.screen = screen
            self._watch(screen)
        self._settle.start()

    def _register_again(self) -> None:
        """Said when Explorer's taskbar is new, but also by programs that want the tray icons anew (Trayium): then the bar's room is
        still its own, and giving it back for a moment would move every maximised window. `check` tells the two apart."""
        for window in self._windows:
            window.tried = 0
        self._look_closely()
        self.check()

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
