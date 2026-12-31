"""Puts the engine, the hosted modules, the bar and the tray together."""

import logging
import os
import sys
from pathlib import Path
from typing import ClassVar

from . import early  # first: what it starts goes on while the lines below load Qt

# isort: split
from iumkit import autostart, launch
from iumkit.app import launch_command
from iumkit.manifest import Manifest
from iumkit.module import Module, run
from iumkit.offer import BESIDE
from iumkit.paths import module_root
from iumkit.updates import Subject
from PySide6.QtCore import Property, QRect, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QGuiApplication
from PySide6.QtWidgets import QMenu

from . import curtain, graphics
from .bar import Bar, Piece
from .catalog import Catalog
from .hosting import ALONE, Modules
from .lights import Lights
from .places import cleaned
from .tasks import Tasks

# QML's garbage collection in one go, not in steps: when the bar was made again (a module was added) between two steps, the
# collection reached for a piece that was already gone and Qt ended the process (0xc0000005 in Qt6Qml, Qt 6.12). Read by Qt
# when an engine is made, so it has to be set before the first one.
os.environ["QV4_GC_TIMELIMIT"] = "0"

# No compiled QML on the disk: Qt borrows the names of its loaded modules from those files. After an update such a file is
# replaced while Corium runs, Windows drops the old pages hours later, and then no window that imports QtQuick.Effects opens
# any more ("Cannot install element ... into protected module"). A window takes 5 to 20 ms longer, the first time it opens.
os.environ["QML_DISABLE_DISK_CACHE"] = "1"

# No thread of Qt's that tells the windows when the screen is ready for the next picture. When the screens or the graphics
# cards change (also: back from sleep), Qt 6.12 starts it anew and counts only one of the windows that need it. The next
# window that lets go of its graphics ends it for all of them, and the bar stands still: closed programs stay, the clock
# stops. Without the thread Qt asks Windows' own timer. Read when the first window is made.
os.environ["QT_D3D_NO_VBLANK_THREAD"] = "1"

log = logging.getLogger("corium.main")
HERE = Path(__file__).resolve().parent
WIDTH = 420
CARD = "corium/updates"  # the key of our card on Nuntium
UNDRAWN = 400            # ms: the modules start then even if the bar's first picture has not been drawn (no screen, a locked one)
OVERLAP = 400            # ms: the picture of the last start goes that long after the bar has been drawn
STILLS = 500             # ms until the pictures of the pieces have been written
REMEMBER = 5000          # ms after the last module has started, or the look has changed: by then the pieces have the width they keep


def place(anchor: QRect, free: QRect) -> tuple[QRect, dict]:
    """Where the window goes: next to the anchor, on the side of the screen that is closer. Both in the same coordinates."""
    height = min(free.height(), 720)
    below = anchor.center().y() > free.center().y()
    left = max(free.left(), min(anchor.center().x() - WIDTH // 2, free.right() + 1 - WIDTH))
    top = free.bottom() + 1 - height if below else free.top()
    return QRect(left, top, WIDTH, height), {"fromBottom": below}


def pieces_of(module) -> list[Piece]:
    """The bar pieces a module lists in its module.json, with what they may talk to."""
    context = module.piece_context()
    return [Piece(f"{module.manifest.id}/{p.id}", module.folder / p.qml, p.capsule, p.order, context) for p in module.manifest.bar]


def own_pieces(own: list[Piece], guests: list[Piece]) -> list[Piece]:
    """Corium's clock stays until a module brings a clock of its own (Kalendium does); other pieces in the middle sit beside it."""
    clocks = {p.key.rpartition("/")[2] for p in guests if p.capsule == "center"} & {"clock"}
    return [p for p in own if not (p.capsule == "center" and p.key.rpartition("/")[2] in clocks)]


class Corium(Module):
    """The host: the other modules get Corium's colours, their tray menus live in Corium's and their pieces on its bar."""

    defaults: ClassVar[dict] = {"hosted": {}, "bar": True, "strip": True, "pinned": [], "order": [], "pins_taken": False,
                                "arrived": False, "apart_kept": [], "lights": True,
                                "places": {},  # the modules' pieces on the bar as they were last: key -> [capsule, order, width]
                                "arranged": {}}  # the pieces the user has moved (places.py)
    trims = False  # the modules and the bar live in this process too: trimming it after every window would slow them all
    menu = (("tray_open", "show"), ("tray_bar", "bar"), ("settings", "settings"))
    greeting = Signal()

    def __init__(self, qt, manifest=None, folder=HERE, find=None) -> None:
        self.modules: Modules | None = None
        super().__init__(qt, manifest or Manifest.load(HERE / "module.json"), folder)
        self.modules = Modules(self, qt, self.settings, **({"find": find} if find else {}))
        self.catalog = Catalog(self.modules, self.settings)
        self._came: list[str] = []  # modules that were here before Corium, until the user has read about it
        self._cards = None  # Nuntium's, once a card of ours was shown there
        self._guest_actions: list[QAction] = []
        self._guest_menus: list[QMenu] = []
        self.tray.contextMenu().aboutToShow.connect(self._menus)
        self.lights = Lights(self.settings, self)
        self.lights.changed.connect(self._later)
        self.lights.start()
        self.bar = Bar(self.theme, self.i18n, module_root("corium") / "stills", self.lights)
        self.bar.fill_gaps(self.settings.get("strip"))
        self.bar.arrangement(cleaned(self.settings.get("arranged")))
        self.bar.moved.connect(lambda moved: self.settings.set("arranged", moved))
        # The genie (genie.py) is not used for now: Windows' own animation stays
        self.tasks = Tasks(self.i18n, self.settings, icons=module_root("corium") / "icons.json")  # the open windows and the pinned apps, for the bar
        self.modules.changed.connect(self._pieces)
        self.modules.changed.connect(self.updates.changed)
        self.modules.started.connect(self._all_started)
        self._waiting = False  # for the bar's first picture, before the modules start
        self._ready = False    # every module has started
        self._memory = QTimer(self, singleShot=True, interval=REMEMBER)  # what the next start shows at once is kept after a quiet moment
        self._memory.timeout.connect(self._remember)
        self.theme.changed.connect(self._later)
        self.modules.changed.connect(self._later)
        self.settings.changed.connect(self._setting)
        QTimer.singleShot(0, self._start)

    def neighbour(self, module_id: str) -> object | None:
        """For the modules Corium runs (iumkit 0.2.2): another of them by its id."""
        return self.modules.module(module_id)

    def show_settings(self) -> None:
        """For the modules: their settings lead here for the look, the updates and starting with Windows."""
        super().handle("settings")

    def _setting(self, key: str) -> None:
        if key == "bar":
            self._show_bar()
        elif key == "strip":
            self.bar.fill_gaps(self.settings.get("strip"))
        elif key == "arranged":  # put back in the settings
            self.bar.arrangement(cleaned(self.settings.get("arranged")))
        if key in ("bar", "arranged", "pinned", "order"):
            self._later()

    # --- updates: Corium's own and those of the modules it runs ---
    def update_subjects(self) -> list[Subject]:
        return super().update_subjects() + (self.modules.subjects() if self.modules else [])

    def renew(self, module_id: str, now: bool) -> bool:
        if module_id == self.manifest.id:  # everything starts again: not while any window is in use
            return False if not now and any(self.modules.is_open(g.id) for g in self.modules.hosted()) else super().renew(module_id, now)
        if not now and self.modules.is_open(module_id):
            return False
        QTimer.singleShot(0, self.modules, lambda: self.modules.renew(module_id))  # not inside the click or the download that asked
        return True

    def _updates_found(self, names: list[str]) -> None:
        cards = getattr(self.neighbour("nuntium"), "cards", None)
        if cards is None:
            super()._updates_found(names)
            return
        if cards is not self._cards:  # Nuntium may have been started again since
            self._cards = cards
            cards.acted.connect(self._acted)
        cards.show(CARD, {"text": self.update_words(names), "glyph": "新", "actions": [
            {"id": "later", "label": self.i18n.text("update_later")}, {"id": "look", "label": self.i18n.text("update_look"), "strong": True}]})

    def _acted(self, key: str, action: str) -> None:
        if key == CARD and action == "look":
            QTimer.singleShot(0, self, self.show_settings)

    # --- the start: first the bar with what Corium has itself, then the open windows, then the modules one by one ---
    def _start(self) -> None:
        if not self.settings.get("arrived") and BESIDE in sys.argv:
            self.settings.set("bar", False)
        self._waiting = True
        if self.settings.get("bar"):
            self._pieces()
            self.bar.expect(self._places())
            self.bar.drawn.connect(self._drawn)
            self.tasks.start()  # quick, the icons are kept: they belong to the first picture
            if self.bar.show():
                QTimer.singleShot(UNDRAWN, self, self._go_on)
                return
        self._go_on()

    def _go_on(self) -> None:
        if not self._waiting:
            return
        self._waiting = False
        if self.settings.get("bar"):
            self._show_bar()
        self.modules.begin()

    def _drawn(self) -> None:
        QTimer.singleShot(OVERLAP, curtain.drop)  # the bar itself is on the screen by then, and its icons have been loaded
        self._go_on()

    def _places(self) -> dict:
        """Where the modules' pieces were the last time. Not in the middle: it grows to both sides, and Corium's clock is there already."""
        found = {}
        for key, place in self.settings.get("places").items():
            if self.modules.wanted(key.partition("/")[0]) and isinstance(place, list) and len(place) == 3 and place[0] in ("left", "right"):
                found[key] = tuple(place)
        return found

    def _all_started(self) -> None:
        graphics.let_go()  # by now also when the bar was slow to be drawn
        if not self.settings.get("arrived"):
            self._arrive()
        self.bar.expect({})
        self._ready = True
        self._later()

    # --- what the next start shows before the modules, and even Qt, are there ---
    def _later(self) -> None:
        if self._ready:
            self._memory.start()

    def _remember(self) -> None:
        if any(self.modules.is_open(guest.id) for guest in self.modules.hosted()):  # drawing the picture takes 60 ms: not while a window moves
            self._later()
            return
        if self.bar.shown and not self._waiting:
            own = self.manifest.id + "/"
            self.settings.set("places", {key: place for key, place in self.bar.widths().items() if not key.startswith(own)})
            self.bar.keep_stills()
            QTimer.singleShot(STILLS, self, self._rehearse)

    def _rehearse(self) -> None:
        if not self.bar.shown:
            return
        resting = Tasks(self.i18n, self.settings, icons=module_root("corium") / "icons.json")
        resting.rest()
        pieces = [Piece(p.key, p.qml, p.capsule, p.order, {**p.context, "tasks": resting}) for p in pieces_of(self)]
        self.bar.rehearse(pieces, self._places(), lambda image: self._keep_picture(image, resting))

    def _keep_picture(self, image, resting: Tasks) -> None:
        resting.deleteLater()  # it was needed until now
        try:
            area, ratio = QGuiApplication.primaryScreen().geometry(), QGuiApplication.primaryScreen().devicePixelRatio()
            curtain.write(module_root("corium") / curtain.NAME, image.width(), image.height(),
                          (round(area.width() * ratio), round(area.height() * ratio)), bytes(image.constBits()))
        except (OSError, ValueError) as error:
            log.info("The bar's picture was not kept: %s", error)

    # --- the first start: the modules that were installed before Corium ---
    def _arrive(self) -> None:
        """They come in, also when they run on their own right now. Who got here from a module wanted two small programs
        together, not a bar along the top of the screen: it stays off, and Corium's window offers it."""
        self.settings.set("arrived", True)
        self.theme.family.set("host_offered", True)  # should Corium go again one day, the modules do not ask for it
        guests = [g for g in self.modules.guests() if g.packed]
        self._came = [g.name for g in guests]
        for guest in guests:
            if guest.state == ALONE:
                self.modules.take(guest.id)
        self.greeting.emit()

    came = Property("QStringList", lambda self: self._came, notify=greeting)

    @Slot()
    def leave(self) -> None:
        """Quit, from Corium's own window. Not inside the click: Qt ends the program when a button goes away during its click."""
        QTimer.singleShot(0, self.qt, self.qt.quit)

    @Slot()
    def greeted(self) -> None:
        self._came = []
        self.greeting.emit()

    def start_with_windows(self) -> None:
        """For the modules: one that started with Windows runs inside Corium now. Called from a worker thread."""
        if launch.current is not None and not autostart.switched_off(self.manifest.name):
            autostart.enable(self.manifest.name, launch_command(self.manifest, "--wait"))

    def _pieces(self) -> None:
        guests = [piece for guest in self.modules.hosted() for piece in pieces_of(guest.module)]
        self.bar.set_pieces(own_pieces(pieces_of(self), guests) + guests)

    def _show_bar(self) -> None:
        if self.settings.get("bar"):
            self.theme.follow_wallpaper()
            self.tasks.start()
            if not self.bar.shown:
                self.bar.show()
        else:
            self.bar.hide()
            self.tasks.stop()  # nothing shows them

    def handle(self, command: str) -> None:
        if command == "bar":
            self.settings.set("bar", not self.settings.get("bar"))
        else:
            super().handle(command)

    def context(self):
        return {"modules": self.modules, "catalog": self.catalog, "corium": self, "tasks": self.tasks, "lamps": self.lights}

    def area(self, command: str):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        free = screen.availableGeometry()
        icon = self.tray.geometry() if self.tray else QRect()
        if self.anchor is not None:
            return place(self.anchor, free)
        if icon.isValid() and screen.geometry().contains(icon.center()):
            return place(icon, free)
        corner = free.bottomRight()
        return place(QRect(corner, corner), free)

    def opened(self) -> None:
        self.theme.follow_wallpaper()
        self.modules.scan()

    def _menus(self) -> None:
        """Every hosted module gets its own tray menu inside Corium's, made fresh each time the menu opens."""
        menu = self.tray.contextMenu()
        for action in self._guest_actions:
            menu.removeAction(action)
        for sub in self._guest_menus:
            sub.deleteLater()
        self._guest_actions, self._guest_menus = [], []
        first = menu.actions()[0]
        for guest in self.modules.hosted():
            sub = QMenu(guest.name, menu)
            for key, command in guest.module.menu:
                action = sub.addAction(guest.module.i18n.text(key))
                action.triggered.connect(lambda _checked=False, module_id=guest.id, command=command: self.modules.open(module_id, command))
            self._guest_menus.append(sub)
            self._guest_actions.append(menu.insertMenu(first, sub))
        if self._guest_actions:
            self._guest_actions.append(menu.insertSeparator(first))

    def stop(self) -> None:
        self._waiting = self._ready = False
        self._memory.stop()
        self.bar.stop()  # first: the pieces show objects of the modules
        self.tasks.stop()
        self.modules.stop_all()
        self.lights.stop()
        super().stop()


def main() -> int:
    if early.wanted():
        graphics.wake()
    return run(Corium, HERE)
