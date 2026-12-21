"""The modules Corium runs inside itself: found in the registry, started on Corium's engine, stopped again.

A module that already runs on its own keeps running on its own. Corium takes over its command line
(`tapetium --show` and the like) only when it hosts the module, so there is never a second copy.

From source the modules are imported like any package. An installed module is a program of its own; its code lies beside it as a pack
(see iumkit.packs), and Corium runs that pack or a newer one that was fetched since. A new version that does not start is given up and
the one before it is started instead.
"""

import importlib
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from iumkit import __version__ as engine_version
from iumkit import launch, packs, registry, updates
from iumkit.app import SETTLED, Instance
from iumkit.manifest import Manifest, ManifestError, engine_fits
from iumkit.paths import module_root
from iumkit.store import Settings
from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, Signal, Slot

log = logging.getLogger("corium.hosting")

HOSTED, ALONE, OFF, STOPPED, BROKEN = "hosted", "alone", "off", "stopped", "broken"


@dataclass
class Guest:
    id: str
    name: str
    version: str
    entry: str
    state: str = OFF
    module: object = None
    instance: Instance | None = None
    manifest: Manifest | None = None
    origin: str = ""                 # the pack that came with the module's own program; "" from source
    pack: packs.Pack | None = None   # the pack it runs from
    repository: str = ""
    seen: int = 0                    # when its entry in the registry was written

    @property
    def packed(self) -> bool:
        return bool(self.origin)


def load_class(entry: str) -> tuple[type, Manifest]:
    """'package.module:Class' -> the class and the module.json next to it."""
    module_name, class_name = entry.split(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    manifest = Manifest.load(Path(sys.modules[cls.__module__].__file__).resolve().parent / "module.json")
    if not engine_fits(manifest.engine, engine_version):
        raise ManifestError(f"{manifest.name} needs engine {manifest.engine}, Corium has {engine_version}")
    return cls, manifest


def written(module_id: str) -> int:
    try:
        return (registry.folder() / f"{module_id}.json").stat().st_mtime_ns
    except OSError:
        return 0


class Modules(QObject):
    """In QML: `modules.entries` and `modules.setOn(id, on)`. The setting `hosted` keeps the modules switched off."""

    changed = Signal()

    def __init__(self, host, qt, settings: Settings, find: Callable[[], list[dict]] = registry.installed, own_id: str = "corium") -> None:
        super().__init__()
        self._host, self._qt, self._settings, self._find, self._own = host, qt, settings, find, own_id
        self._guests: dict[str, Guest] = {}
        # modules installed, installed again or removed while Corium runs
        registry.folder().mkdir(parents=True, exist_ok=True)
        self._settle = QTimer(self, singleShot=True, interval=300)
        self._settle.timeout.connect(self.look_again)
        self._watcher = QFileSystemWatcher([str(registry.folder())], self)
        self._watcher.directoryChanged.connect(lambda _path: self._settle.start())

    # --- what the others see ---
    def guests(self) -> list[Guest]:
        return sorted(self._guests.values(), key=lambda guest: guest.name.casefold())

    def hosted(self) -> list[Guest]:
        return [guest for guest in self.guests() if guest.state == HOSTED]

    def module(self, module_id: str) -> object | None:
        """The running module with that id, or None."""
        guest = self._guests.get(module_id)
        return guest.module if guest and guest.state == HOSTED else None

    def wanted(self, module_id: str) -> bool:
        return bool(self._settings.get("hosted").get(module_id, True))

    def _list(self) -> list[dict]:
        return [{"id": g.id, "name": g.name, "version": g.version, "state": g.state, "on": self.wanted(g.id),
                 "settings": g.state == HOSTED and "settings" in g.manifest.commands} for g in self.guests()]

    entries = Property("QVariantList", _list, notify=changed)

    # --- starting and stopping ---
    def scan(self) -> None:
        """Picks up modules installed since the last look. The ones already known keep their state."""
        for entry in self._find():
            module_id = entry.get("id", "")
            if module_id and module_id != self._own and entry.get("entry") and module_id not in self._guests:
                guest = self._guests[module_id] = Guest(module_id, entry.get("name") or module_id, entry.get("version", ""), entry["entry"])
                self._describe(guest, entry)
        self.changed.emit()

    def _describe(self, guest: Guest, entry: dict) -> None:
        guest.entry, guest.origin, guest.repository, guest.seen = entry["entry"], entry.get("pack") or "", entry.get("update") or "", written(guest.id)
        if guest.state != HOSTED and guest.packed:
            newest = packs.best(guest.id, Path(guest.origin))
            guest.version = newest.version if newest else entry.get("version", guest.version)

    def look_again(self) -> None:
        """The registry has changed: a new module starts, one that was installed again starts again, a removed one goes."""
        entries = {e.get("id"): e for e in self._find() if e.get("entry") and e.get("id") != self._own}
        for guest in self.guests():
            entry = entries.get(guest.id)
            if entry is None:
                if guest.state != HOSTED:
                    del self._guests[guest.id]
            elif written(guest.id) != guest.seen:
                self._describe(guest, entry)
                if guest.state in (STOPPED, BROKEN) and self.wanted(guest.id):
                    self._start(guest)
        known = set(self._guests)
        self.scan()
        for guest in self.guests():
            if guest.id not in known and self.wanted(guest.id):
                self._start(guest)
        self.changed.emit()

    def start(self) -> None:
        self.scan()
        for guest in self.guests():
            if guest.state != HOSTED and self.wanted(guest.id):
                self._start(guest)
        self.changed.emit()

    def _start(self, guest: Guest) -> None:
        instance = Instance(guest.id, module_root(guest.id))
        if not instance.claim("wait"):  # a copy of its own is running; "wait" makes it do nothing
            guest.state = ALONE
            log.info("%s runs on its own, Corium leaves it alone", guest.name)
            return
        try:
            module, manifest = self._make(guest)
        except Exception:
            log.exception("%s could not be started inside Corium", guest.name)
            instance.release()
            guest.state = BROKEN
            return
        guest.module, guest.instance, guest.manifest, guest.state = module, instance, manifest, HOSTED
        guest.name, guest.version = manifest.name, manifest.version
        instance.received.connect(lambda text, guest=guest: self._command(guest, text))
        log.info("%s %s runs inside Corium", manifest.name, manifest.version)
        if guest.pack:
            QTimer.singleShot(SETTLED, self, lambda: packs.settled(guest.pack) if guest.module is module and guest.pack else None)

    def _make(self, guest: Guest) -> tuple[object, Manifest]:
        package = guest.entry.split(":")[0].split(".")[0]
        guest.pack = None
        if not guest.packed or launch.current is None and find_spec(package) is not None:  # Corium from source prefers the source
            cls, manifest = load_class(guest.entry)
            return cls(self._qt, host=self._host), manifest
        own = Path(guest.origin)
        while (pack := packs.choose(guest.id, own)) is not None:
            packs.use(pack)
            try:
                cls, manifest = load_class(guest.entry)
                module = cls(self._qt, host=self._host)
            except Exception:
                if pack.root == own:
                    raise
                log.exception("%s %s did not start inside Corium", guest.name, pack.version)
                packs.failed(pack)
                continue
            guest.pack = pack
            return module, manifest
        raise LookupError(f"no version of {guest.name} fits this Corium")

    def _command(self, guest: Guest, text: str) -> None:
        if guest.state != HOSTED:
            return
        if text == "quit":  # an installer wants to replace the module: let it go until Corium starts again
            QTimer.singleShot(0, lambda: self._stop(guest, STOPPED))  # not inside the socket's own signal
        elif text in guest.manifest.commands:
            guest.module.handle(text)

    def _stop(self, guest: Guest, state: str) -> None:
        if guest.state == HOSTED:
            try:
                guest.module.stop()
            except Exception:
                log.exception("%s did not stop cleanly", guest.name)
            guest.instance.release()
            guest.module = guest.instance = None
            if guest.pack:
                packs.settled(guest.pack)  # it ran and it stopped: that is no failure
        guest.state = state
        self.changed.emit()

    def stop_all(self) -> None:
        for guest in self.hosted():
            self._stop(guest, STOPPED)

    # --- updates ---
    def subjects(self) -> list[updates.Subject]:
        """The modules Corium keeps up to date. One that runs on its own looks after itself."""
        return [updates.Subject(g.id, g.name, g.version, g.repository, packed=g.packed and (g.state != HOSTED or g.pack is not None))
                for g in self.guests() if g.state != ALONE and g.repository]

    def is_open(self, module_id: str) -> bool:
        window = getattr(self.module(module_id), "window", None)
        return bool(window and window.isVisible())

    def renew(self, module_id: str) -> None:
        """The newest version on disk takes over; a module that is switched off only gets its number."""
        guest = self._guests.get(module_id)
        if guest is None:
            return
        if guest.state == HOSTED:
            self._stop(guest, STOPPED)
            self._start(guest)
        else:
            newest = packs.best(guest.id, Path(guest.origin)) if guest.packed else None
            guest.version = newest.version if newest else guest.version
            if guest.state == BROKEN and self.wanted(guest.id):
                self._start(guest)
        self.changed.emit()

    # --- from the interface and the tray ---
    @Slot(str, bool)
    def setOn(self, module_id: str, on: bool) -> None:
        guest = self._guests.get(module_id)
        if guest is None:
            return
        self._settings.set("hosted", {**self._settings.get("hosted"), module_id: on})
        if on and guest.state != HOSTED:
            self._start(guest)
            self.changed.emit()
        elif not on:
            self._stop(guest, OFF)

    @Slot(str, str)
    @Slot(str, str, float, float, float, float)
    def open(self, module_id: str, command: str, x: float = 0, y: float = 0, width: float = 0, height: float = 0) -> None:
        """With a place on the screen, the module's window opens there as from its bar piece."""
        guest = self._guests.get(module_id)
        if guest and guest.state == HOSTED and command in guest.manifest.commands:
            if width:
                guest.module.link.open(command, x, y, width, height)
            else:
                guest.module.handle(command)
