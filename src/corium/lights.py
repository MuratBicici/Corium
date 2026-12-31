"""Lights around the new year, on the bar and along the top of the modules' windows. They come and go by the calendar.

The windows belong to the engine and the modules, which know nothing of the lights: Corium hangs them into a window when it is made.
"""

import logging
from datetime import date
from pathlib import Path

from iumkit.window import OverlayWindow
from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem

log = logging.getLogger("corium.lights")
QML = Path(__file__).resolve().parent / "qml" / "Lights.qml"
FIRST, LAST = (12, 15), (1, 6)  # month and day, both included
LOOK = 10 * 60 * 1000           # ms: Corium runs for days, and the season may begin or end meanwhile


def in_season(day: date) -> bool:
    return (day.month, day.day) >= FIRST or (day.month, day.day) <= LAST


def _card(item: QQuickItem) -> QQuickItem | None:
    """The part of a window that the user sees as the window. Tapetium covers the screen and has none."""
    todo = [item]
    while todo:
        item = todo.pop(0)
        if item.objectName() == "card":
            return item
        todo += item.childItems()
    return None


class Lights(QObject):
    """`lamps` in QML."""

    changed = Signal()

    def __init__(self, settings, parent=None, today=date.today) -> None:
        super().__init__(parent)
        self._settings, self._today = settings, today
        self._season = in_season(today())
        settings.changed.connect(lambda key: self.changed.emit() if key == "lights" else None)
        self._look = QTimer(self, interval=LOOK)
        self._look.timeout.connect(self.look)
        self._look.start()
        self._load = None

    season = Property(bool, lambda self: self._season, notify=changed)
    on = Property(bool, lambda self: self._season and bool(self._settings.get("lights")), notify=changed)

    def look(self) -> None:
        if (season := in_season(self._today())) != self._season:
            self._season = season
            self.changed.emit()

    # --- the windows ---
    def start(self) -> None:
        """From now on every window of this process gets its lights when it is made."""
        if self._load is not None:
            return
        load = self._load = OverlayWindow.load

        def with_lights(window: OverlayWindow) -> bool:
            made = window.view is None
            loaded = load(window)
            if made and loaded:
                try:
                    self.hang(window)
                except Exception:  # a window without lights is still a window
                    log.exception("The lights could not be hung")
            return loaded

        OverlayWindow.load = with_lights

    def stop(self) -> None:
        self._look.stop()
        if self._load is not None:
            OverlayWindow.load, self._load = self._load, None

    def hang(self, window: OverlayWindow) -> None:
        engine, root = window._engine, window.root()
        card = _card(root)
        if engine.rootContext().contextProperty("lamps") is None:  # Corium's own window has it already
            engine.rootContext().setContextProperty("lamps", self)
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(QML)), engine)
        item = component.createWithInitialProperties({"z": 50, **({"card": card} if card else {})})
        if item is None:
            log.error("The lights could not be loaded: %s", component.errorString())
            return
        QQmlEngine.setObjectOwnership(item, QQmlEngine.ObjectOwnership.CppOwnership)
        item.setParent(root)  # it goes with the window
        item.setParentItem(card.parentItem() if card else root)
        window._lights = component, item  # Python must not let go of them before
