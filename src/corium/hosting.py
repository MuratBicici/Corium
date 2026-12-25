"""The modules Corium runs inside itself: found in the registry, started on Corium's engine, stopped again.

A module that already runs on its own keeps running on its own. Corium takes over its command line
(`tapetium --show` and the like) only when it hosts the module, so there is never a second copy.

From source the modules are imported like any package. An installed module is a program of its own; its code lies beside it as a pack
(see iumkit.packs), and Corium runs that pack or a newer one that was fetched since. A new version that does not start is given up and
the one before it is started instead.

A module can also belong to Corium: it was added from Corium's list (see corium.catalog), or its own program was taken away because
Corium runs it anyway (`moveIn`). Then only its pack is there, in the family's folder.
"""

import importlib
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path

from iumkit import __version__ as engine_version
from iumkit import autostart, launch, packs, registry, updates
from iumkit.app import SETTLED, Instance, send
from iumkit.manifest import Manifest, ManifestError, engine_fits
from iumkit.paths import module_root
from iumkit.store import Settings
from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, Signal, Slot

from .appbar import WINDOWS, taskbar

log = logging.getLogger("corium.hosting")

HOSTED, ALONE, OFF, STOPPED, BROKEN = "hosted", "alone", "off", "stopped", "broken"
PATIENCE = 30  # s: how long a module waits for Windows' taskbar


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
    program: str = ""                # the module's own program; "" when the module belongs to Corium
    ours: bool = False               # it belongs to Corium
    seen: int = 0                    # when its entry in the registry was written
    waiting: list[str] = field(default_factory=list)  # commands that came before it was started

    @property
    def packed(self) -> bool:
        return self.ours or bool(self.origin)

    @property
    def bundled(self) -> Path | None:
        return Path(self.origin) if self.origin else None

    @property
    def uninstaller(self) -> Path | None:
        """Of its own program, when there is one that an installer put there."""
        path = Path(self.program).parent / "unins000.exe" if self.program and self.origin else None
        return path if path and path.is_file() else None


def load_class(entry: str) -> tuple[type, Manifest]:
    """'package.module:Class' -> the class and the module.json next to it."""
    module_name, class_name = entry.split(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    manifest = Manifest.load(Path(sys.modules[cls.__module__].__file__).resolve().parent / "module.json")
    if not engine_fits(manifest.engine, engine_version):
        raise ManifestError(f"{manifest.name} needs engine {manifest.engine}, Corium has {engine_version}")
    return cls, manifest


def size_of(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def uninstall(uninstaller: Path, program: Path, patience: float = 90) -> None:
    """Runs a module's own uninstaller and waits until its program is gone. For a worker thread."""
    subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=False, close_fds=True)
    end = time.monotonic() + patience  # the uninstaller goes on in a copy of itself after the first process has ended
    while program.exists():
        if time.monotonic() > end:
            raise updates.UpdateError(f"{program} is still there")
        time.sleep(0.25)


def written(module_id: str) -> int:
    try:
        return (registry.folder() / f"{module_id}.json").stat().st_mtime_ns
    except OSError:
        return 0


class Modules(QObject):
    """In QML: `modules.entries` and `modules.setOn(id, on)`. The setting `hosted` keeps the modules switched off."""

    changed = Signal()
    started = Signal()  # every module that `begin` lined up has had its turn

    def __init__(self, host, qt, settings: Settings, find: Callable[[], list[dict]] = registry.installed, own_id: str = "corium",
                 shell: Callable[[], object] = taskbar) -> None:
        super().__init__()
        self._shell = shell  # is Windows' taskbar there?
        self._host, self._qt, self._settings, self._find, self._own = host, qt, settings, find, own_id
        self._guests: dict[str, Guest] = {}
        self._jobs = updates.Jobs()
        self._sizes: dict[str, int] = {}     # how much room the modules' own programs take
        self._moving: list[str] = []         # their own programs are being removed, the first one now
        self._stuck: list[str] = []          # names whose program could not be removed
        self._taking: dict[str, float] = {}  # asked to quit so that Corium can run them -> until when
        self._taker = QTimer(self, interval=400)
        self._taker.timeout.connect(self._take_on)
        self._line: list[str] = []           # modules still to be started, the next one first
        self._turn = QTimer(self, singleShot=True, interval=0)
        self._turn.timeout.connect(self._next)
        self._after_taskbar: set[str] = set()
        self._held = 0.0                     # until when modules wait for the taskbar
        self._joined: list[str] = []         # names of modules that started here and may still start with Windows on their own
        self._join = QTimer(self, singleShot=True, interval=800)  # begins anew with every module: not while others are still to start
        self._join.timeout.connect(self._take_over_autostart)
        # modules installed, installed again or removed while Corium runs
        registry.folder().mkdir(parents=True, exist_ok=True)
        self._settle = QTimer(self, singleShot=True, interval=300)
        self._settle.timeout.connect(self.look_again)
        self._watcher = QFileSystemWatcher([str(registry.folder())], self)
        self._begun = False                  # before that nothing is to be started: `begin` looks for itself
        self._watcher.directoryChanged.connect(lambda _path: self._settle.start() if self._begun else None)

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
    def scan(self, starting: bool = False) -> None:
        """Picks up modules installed since the last look. The ones already known keep their state.
        starting: they start right after this and get their number then, so their packs are not gone through twice."""
        for entry in self._find():
            module_id = entry.get("id", "")
            if module_id and module_id != self._own and entry.get("entry") and module_id not in self._guests:
                guest = self._guests[module_id] = Guest(module_id, entry.get("name") or module_id, entry.get("version", ""), entry["entry"])
                self._describe(guest, entry, numbered=not (starting and self.wanted(module_id)))
        self.changed.emit()

    def _describe(self, guest: Guest, entry: dict, numbered: bool = True) -> None:
        guest.entry, guest.origin, guest.repository, guest.seen = entry["entry"], entry.get("pack") or "", entry.get("update") or "", written(guest.id)
        guest.ours = entry.get("host") == self._own
        guest.program = "" if guest.ours else entry.get("executable") or ""
        if guest.state != HOSTED and guest.packed and numbered:
            guest.version = entry.get("version", guest.version)
            self._number(guest)

    def _number(self, guest: Guest) -> None:
        """The version it would run with: the newest pack there is."""
        newest = packs.best(guest.id, guest.bundled) if guest.packed else None
        guest.version = newest.version if newest else guest.version

    def look_again(self) -> None:
        """The registry has changed: a new module starts, one that was installed again starts again, a removed one goes."""
        entries = {e.get("id"): e for e in self._find() if e.get("entry") and e.get("id") != self._own}
        for guest in self.guests():
            entry = entries.get(guest.id)
            if entry is None:
                if guest.state != HOSTED:
                    self._let_go(guest)  # it may have been in the line to start: installed again it finds its place free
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

    def begin(self) -> None:
        """Starts the modules one by one from the event loop, so the bar is drawn and answers in between. Then `started` is emitted.
        First those that ask for it (`early` in module.json), then those with something on the bar, then the rest."""
        self._begun = True
        self.scan(starting=True)
        said = {g.id: self._glance(g) for g in self.guests() if g.state != HOSTED and self.wanted(g.id)}
        self._line = sorted(said, key=lambda i: (not said[i].early, not said[i].bar) if said[i] else (True, True))
        self._after_taskbar = {i for i, manifest in said.items() if manifest and manifest.after_taskbar}
        for module_id in self._line:  # their commands are taken from now on, and carried out when it is their turn
            self._claim(self._guests[module_id])
        self._held = time.monotonic() + PATIENCE
        self._turn.start(0)

    def _glance(self, guest: Guest) -> Manifest | None:
        """Its module.json, before any of its code is loaded."""
        try:
            package = guest.entry.split(":")[0].split(".")[0]
            if not guest.packed or launch.current is None and find_spec(package) is not None:
                return Manifest.load(Path(find_spec(package).origin).parent / "module.json")
            return packs.glance(guest.id, guest.bundled)
        except Exception:  # noqa: BLE001  (it only decides the order; `_start` finds out and says what is wrong)
            return None

    def _next(self) -> None:
        """The next module's turn. Meanwhile it may have been switched on or off, started by an installer, or removed."""
        while self._line:
            module_id = next((i for i in self._line if not self._has_to_wait(i)), None)
            if module_id is None:
                self._turn.start(200)
                return
            self._line.remove(module_id)
            guest = self._guests.get(module_id)
            if guest is not None and guest.state not in (HOSTED, STOPPED) and self.wanted(guest.id):
                self._turn.start(0)  # first: whatever happens now, the others have their turn
                self._start(guest)
                self.changed.emit()
                return
        self.started.emit()

    def _has_to_wait(self, module_id: str) -> bool:
        """One that stands in for the taskbar: with the sign-in Corium may be there before Explorer's."""
        return WINDOWS and module_id in self._after_taskbar and time.monotonic() < self._held and not self._shell()

    def start(self) -> None:
        """All of them at once."""
        self.begin()
        self._held = 0.0
        while self._line:
            self._next()

    def _claim(self, guest: Guest) -> bool:
        """The module's place: the commands of its command line come here. False while a copy of its own runs."""
        if guest.instance is None:
            instance = Instance(guest.id, module_root(guest.id))
            if not instance.claim_quietly():
                return False
            instance.received.connect(lambda text, guest=guest: self._command(guest, text))
            guest.instance = instance
        return True

    def _let_go(self, guest: Guest) -> None:
        guest.waiting.clear()
        if guest.instance is not None:
            guest.instance.release()
            guest.instance = None

    def _start(self, guest: Guest) -> None:
        if not self._claim(guest):
            guest.state = ALONE
            self._number(guest)
            log.info("%s runs on its own, Corium leaves it alone", guest.name)
            return
        try:
            module, manifest = self._make(guest)
        except Exception:
            log.exception("%s could not be started inside Corium", guest.name)
            self._let_go(guest)
            guest.state = BROKEN
            self._number(guest)
            return
        guest.module, guest.manifest, guest.state = module, manifest, HOSTED
        guest.name, guest.version = manifest.name, manifest.version
        commands, guest.waiting = guest.waiting, []
        for text in commands:
            QTimer.singleShot(0, self, lambda text=text: self._command(guest, text))
        log.info("%s %s runs inside Corium", manifest.name, manifest.version)
        if guest.packed and launch.current is not None:
            self._joined.append(guest.name)
            self._join.start()
        if guest.pack:
            QTimer.singleShot(SETTLED, self, lambda: packs.settled(guest.pack) if guest.module is module and guest.pack else None)

    def _take_over_autostart(self) -> None:
        """A module that starts with Windows on its own would do so beside Corium: Corium starts with Windows instead. Asking the
        Task Scheduler takes a while, so on a thread."""
        names, self._joined = self._joined, []
        start = getattr(self._host, "start_with_windows", None)

        def work() -> None:
            for name in names:
                if autostart.enabled(name):
                    if start:
                        start()  # first: should Corium end in between, something still starts
                    autostart.enable(name, None)
        threading.Thread(target=work, name="autostart", daemon=True).start()

    def _make(self, guest: Guest) -> tuple[object, Manifest]:
        package = guest.entry.split(":")[0].split(".")[0]
        guest.pack = None
        if not guest.packed or launch.current is None and find_spec(package) is not None:  # Corium from source prefers the source
            cls, manifest = load_class(guest.entry)
            return cls(self._qt, host=self._host), manifest
        own = guest.bundled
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
        if guest.id in self._line and guest.state != HOSTED:  # still to be started
            if text == "quit":
                self._line.remove(guest.id)
                QTimer.singleShot(0, self, lambda: self._stop(guest, STOPPED))
            else:
                guest.waiting.append(text)
            return
        if guest.state != HOSTED:
            return
        if text == "quit" and guest.id in self._moving:
            return  # the uninstaller of its own program, which Corium started itself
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
            guest.module = None
            if guest.pack:
                packs.settled(guest.pack)  # it ran and it stopped: that is no failure
        self._let_go(guest)
        guest.state = state
        self.changed.emit()

    def stop_all(self) -> None:
        self._line.clear()  # the end may come while they are still being started
        self._turn.stop()
        self._join.stop()
        for guest in self.guests():
            if guest.state == HOSTED:
                self._stop(guest, STOPPED)
            else:
                self._let_go(guest)

    # --- updates ---
    def subjects(self) -> list[updates.Subject]:
        """The modules Corium keeps up to date. One that runs on its own looks after itself."""
        return [updates.Subject(g.id, g.name, g.version, g.repository, packed=g.packed and (g.state != HOSTED or g.pack is not None), whole=not g.ours)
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
            self._number(guest)
            if guest.state == BROKEN and self.wanted(guest.id):
                self._start(guest)
        self.changed.emit()

    # --- a module that runs on its own comes in ---
    @Slot(str)
    def take(self, module_id: str) -> None:
        """Asks it to quit and runs it here."""
        guest = self._guests.get(module_id)
        if guest is None or guest.state != ALONE:
            return
        name = Instance(guest.id, module_root(guest.id)).name
        threading.Thread(target=send, args=(name, "quit"), name="take", daemon=True).start()  # it may be busy, and the bar goes on drawing
        self._taking[guest.id] = time.monotonic() + 12
        self._taker.start()

    def _take_on(self) -> None:
        for module_id, until in list(self._taking.items()):
            guest = self._guests.get(module_id)
            if guest and guest.state == ALONE and time.monotonic() < until:
                self._start(guest)
            if guest is None or guest.state != ALONE or time.monotonic() >= until:
                del self._taking[module_id]
        if not self._taking:
            self._taker.stop()
        self.changed.emit()

    # --- the modules' own programs, once Corium runs the modules: they only take room ---
    def _apart(self) -> dict:
        """Which of them are still installed, how much room that is, and what is going on."""
        kept = self._settings.get("apart_kept")
        found = [g for g in self.guests() if g.state != ALONE and g.uninstaller and g.id not in kept and g.id not in self._moving]
        for guest in found:
            if guest.id not in self._sizes:
                self._sizes[guest.id] = 0
                self._jobs.start(lambda _progress, folder=Path(guest.program).parent: size_of(folder), lambda size, _error, i=guest.id: self._measured(i, size))
        moving = self._guests.get(self._moving[0]) if self._moving else None
        return {"names": [g.name for g in found], "size": sum(self._sizes[g.id] for g in found), "moving": moving.name if moving else "", "stuck": self._stuck}

    def _measured(self, module_id: str, size: int | None) -> None:
        self._sizes[module_id] = size or 0
        self.changed.emit()

    apart = Property("QVariantMap", _apart, notify=changed)

    @Slot()
    def keepApart(self) -> None:
        """Leave the programs where they are, and do not mention them again."""
        self._stuck = []
        self._settings.set("apart_kept", sorted({*self._settings.get("apart_kept"), *(g.id for g in self.guests() if g.uninstaller)}))
        self.changed.emit()

    @Slot()
    def seen(self) -> None:
        """The user has read which programs could not be removed."""
        self._stuck = []
        self.changed.emit()

    @Slot()
    @Slot(str)
    def moveIn(self, module_id: str = "") -> None:
        """Corium keeps the module's code, then the module's own uninstaller takes its program away. Settings and notes stay where they are."""
        kept = self._settings.get("apart_kept")
        new = [g.id for g in self.guests() if g.state != ALONE and g.uninstaller and (g.id == module_id if module_id else g.id not in kept)]
        idle = not self._moving
        self._stuck = []
        self._moving += [i for i in new if i not in self._moving]
        if idle and self._moving:
            self._move()
        self.changed.emit()

    def _move(self) -> None:
        guest = self._guests[self._moving[0]]
        uninstaller, program, ran = guest.uninstaller, Path(guest.program), guest.state == HOSTED
        try:
            newest = packs.best(guest.id, guest.bundled)
            if newest is None:
                raise packs.PackError("no version of it fits this Corium")
            kept = packs.keep(newest)
        except packs.PackError as error:
            self._moved(guest, str(error))
            return
        if ran:
            self._stop(guest, STOPPED)
        registry.register(Manifest.load(kept.root / guest.id / "module.json"), sys.executable, always=True, host=self._own)
        self._describe(guest, next(e for e in registry.installed() if e["id"] == guest.id))
        if ran:
            self._start(guest)
        self._jobs.start(lambda _progress: uninstall(uninstaller, program), lambda _result, error: self._moved(guest, error))

    def _moved(self, guest: Guest, error: str | None) -> None:
        if error:
            log.warning("The program of %s was not removed: %s", guest.name, error)
            self._stuck = [*self._stuck, guest.name]
        else:
            log.info("%s belongs to Corium now, its own program is gone", guest.name)
        self._moving = self._moving[1:]
        if self._moving:
            QTimer.singleShot(0, self, self._move)
        self.changed.emit()

    @Slot(str)
    def remove(self, module_id: str) -> None:
        """A module that belongs to Corium goes; its settings stay, for the case that it comes back."""
        guest = self._guests.get(module_id)
        if guest is None or not guest.ours or module_id in self._moving:
            return
        self._stop(guest, STOPPED)
        registry.unregister(guest.id)
        packs.remove(guest.id)
        del self._guests[guest.id]
        log.info("%s was removed", guest.name)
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
        if guest and module_id in self._line and guest.state != HOSTED:
            self._command(guest, command)
        elif guest and guest.state == HOSTED and command in guest.manifest.commands:
            if width:
                guest.module.link.open(command, x, y, width, height)
            else:
                guest.module.handle(command)
