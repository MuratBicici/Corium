"""The modules Corium runs inside itself: found in the registry, started on Corium's engine, stopped again.

A module that already runs on its own keeps running on its own. Corium takes over its command line
(`tapetium --show` and the like) only when it hosts the module, so there is never a second copy.
"""

import importlib
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from iumkit import __version__ as engine_version
from iumkit import registry
from iumkit.app import Instance
from iumkit.manifest import Manifest, ManifestError, engine_fits
from iumkit.paths import module_root
from iumkit.store import Settings
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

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


def load_class(entry: str) -> tuple[type, Manifest]:
    """'package.module:Class' -> the class and the module.json next to it."""
    module_name, class_name = entry.split(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    manifest = Manifest.load(Path(sys.modules[cls.__module__].__file__).resolve().parent / "module.json")
    if not engine_fits(manifest.engine, engine_version):
        raise ManifestError(f"{manifest.name} needs engine {manifest.engine}, Corium has {engine_version}")
    return cls, manifest


class Modules(QObject):
    """In QML: `modules.entries` and `modules.setOn(id, on)`. The setting `hosted` keeps the modules switched off."""

    changed = Signal()

    def __init__(self, host, qt, settings: Settings, find: Callable[[], list[dict]] = registry.installed, own_id: str = "corium") -> None:
        super().__init__()
        self._host, self._qt, self._settings, self._find, self._own = host, qt, settings, find, own_id
        self._guests: dict[str, Guest] = {}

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
        return [{"id": g.id, "name": g.name, "version": g.version, "state": g.state, "on": self.wanted(g.id)} for g in self.guests()]

    entries = Property("QVariantList", _list, notify=changed)

    # --- starting and stopping ---
    def scan(self) -> None:
        """Picks up modules installed since the last look. The ones already known keep their state."""
        for entry in self._find():
            module_id = entry.get("id", "")
            if module_id and module_id != self._own and entry.get("entry") and module_id not in self._guests:
                self._guests[module_id] = Guest(module_id, entry.get("name") or module_id, entry.get("version", ""), entry["entry"])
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
            cls, manifest = load_class(guest.entry)
            module = cls(self._qt, host=self._host)
        except Exception:
            log.exception("%s could not be started inside Corium", guest.name)
            instance.release()
            guest.state = BROKEN
            return
        guest.module, guest.instance, guest.manifest, guest.state = module, instance, manifest, HOSTED
        guest.name, guest.version = manifest.name, manifest.version
        instance.received.connect(lambda text, guest=guest: self._command(guest, text))
        log.info("%s %s runs inside Corium", manifest.name, manifest.version)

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
        guest.state = state
        self.changed.emit()

    def stop_all(self) -> None:
        for guest in self.hosted():
            self._stop(guest, STOPPED)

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
    def open(self, module_id: str, command: str) -> None:
        guest = self._guests.get(module_id)
        if guest and guest.state == HOSTED and command in guest.manifest.commands:
            guest.module.handle(command)
