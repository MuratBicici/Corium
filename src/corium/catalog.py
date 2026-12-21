"""The modules that exist (`catalog.json`), and adding them from Corium's window.

Adding fetches the module's pack from its repository, the same small file an update is. Nothing is looked up before a click.
"""

import logging
import sys
from pathlib import Path

from iumkit import packs, registry, updates
from iumkit.manifest import Manifest
from iumkit.store import read_json
from PySide6.QtCore import Property, QObject, Signal, Slot

from .hosting import ALONE, Modules

log = logging.getLogger("corium.catalog")
UNPUBLISHED, NEWER = "unpublished", "newer"


class Problem(updates.UpdateError):
    """One the interface has words for."""


class Catalog(QObject):
    """In QML: `catalog.entries`, add(id), remove(id). A state is one of: get, loading, failed, unpublished, newer (Corium itself has
    to be updated first), ours (belongs to Corium), apart (has a program of its own), alone (it runs on its
    own now), source (it is here in another way)."""

    changed = Signal()

    def __init__(self, modules: Modules, settings, own_id: str = "corium", known: list[dict] | None = None) -> None:
        super().__init__()
        self._modules, self._settings, self._own = modules, settings, own_id
        self._known = known if known is not None else read_json(Path(__file__).with_name("catalog.json"), [])
        self._jobs = updates.Jobs()
        self._busy: dict[str, float] = {}
        self._wrong: dict[str, str] = {}
        modules.changed.connect(self.changed)

    def _state(self, module_id: str) -> str:
        guest = next((g for g in self._modules.guests() if g.id == module_id), None)
        if guest:
            return "ours" if guest.ours else "alone" if guest.state == ALONE else "apart" if guest.uninstaller else "source"
        return "loading" if module_id in self._busy else self._wrong.get(module_id, "get")

    def _entries(self) -> list[dict]:
        return [{**e, "state": self._state(e["id"]), "part": self._busy.get(e["id"], 0.0)} for e in self._known]

    entries = Property("QVariantList", _entries, notify=changed)

    @Slot(str)
    def add(self, module_id: str) -> None:
        entry = next((e for e in self._known if e["id"] == module_id), None)
        if entry is None or self._state(module_id) in ("loading", "ours", "source", "alone", "apart"):
            return
        self._wrong.pop(module_id, None)
        self._busy[module_id] = 0.0
        self._jobs.start(lambda progress: self._fetch(entry, progress), lambda manifest, error: self._came(entry, manifest, error),
                         lambda part: self._progress(module_id, part))
        self.changed.emit()

    def _fetch(self, entry: dict, progress) -> Manifest:
        """On a worker thread."""
        release = updates.find(entry["repository"], entry["id"])
        if release is None:
            raise Problem(UNPUBLISHED)
        if not updates.by_pack(release):
            raise Problem(NEWER)
        file = updates.get(entry["repository"], release["version"], release["pack"], progress)
        try:
            pack = packs.install(file, entry["id"], release["version"])
        finally:
            file.unlink(missing_ok=True)
        return Manifest.load(pack.root / entry["id"] / "module.json")

    def _progress(self, module_id: str, part: float) -> None:
        if module_id in self._busy:
            self._busy[module_id] = part
            self.changed.emit()

    def _came(self, entry: dict, manifest: Manifest | None, error: str | None) -> None:
        self._busy.pop(entry["id"], None)
        if manifest is None:
            log.warning("%s was not added: %s", entry["name"], error)
            self._wrong[entry["id"]] = error if error in (UNPUBLISHED, NEWER) else updates.FAILED
        else:
            self._settings.set("hosted", {k: v for k, v in self._settings.get("hosted").items() if k != entry["id"]})  # it was not added to stay off
            registry.register(manifest, sys.executable, always=True, host=self._own)
            self._modules.look_again()
        self.changed.emit()

    @Slot(str)
    def remove(self, module_id: str) -> None:
        self._modules.remove(module_id)
