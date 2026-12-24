"""Hosting without a screen: a made-up module package is found, started inside Corium, switched off and on, and let go."""

import functools
import itertools
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from iumkit import __version__ as engine_version
from iumkit import launch, packs, registry, release
from iumkit.app import Instance
from iumkit.manifest import Manifest
from iumkit.paths import module_root
from iumkit.store import Settings, write_json
from iumkit.theme import Theme
from PySide6.QtCore import QCoreApplication, QObject, QRect

from corium import hosting as hosting_module
from corium.catalog import Catalog
from corium.hosting import ALONE, BROKEN, HOSTED, OFF, STOPPED, Modules
from corium.main import CARD, WIDTH, Corium, place

numbers = itertools.count()


def wait(check, seconds=5):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return check()


def ask(command: str, module: str = "fake") -> subprocess.Popen:
    script = "import sys; from iumkit.app import Instance; from iumkit.paths import module_root; i = sys.argv[2]; sys.exit(0 if Instance(i, module_root(i)).send(sys.argv[1]) else 1)"
    return subprocess.Popen([sys.executable, "-c", script, command, module], env=os.environ)


def send(command: str) -> bool:
    """What `fake --<command>` does, from another process as in real use. Corium keeps handling events meanwhile."""
    process = ask(command)
    wait(lambda: process.poll() is not None, 20)
    return process.returncode == 0


class Host:
    def __init__(self):
        self.theme = Theme()


@pytest.fixture
def qt(tmp_path, monkeypatch):
    monkeypatch.setenv("IUM_HOME", str(tmp_path / "ium"))
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A module package of its own for every test, so the import cache never mixes them up."""
    name = f"fakeium{next(numbers)}"
    folder = tmp_path / "code" / name
    (folder / "lang").mkdir(parents=True)
    (folder / "__init__.py").write_text("")
    write_json(folder / "lang" / "en.json", {})
    write_json(folder / "module.json", {"id": "fake", "name": "Fake", "version": "1.0.0", "engine": engine_version, "commands": ["show", "next"],
                                        "entry": f"{name}.main:Fake"})
    (folder / "main.py").write_text(textwrap.dedent("""
        from pathlib import Path
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        HERE = Path(__file__).resolve().parent

        class Fake(Module):
            def __init__(self, qt, manifest=None, folder=HERE, host=None):
                super().__init__(qt, manifest or Manifest.load(HERE / "module.json"), folder, host=host)
                self.seen, self.stopped = [], False

            def handle(self, command):
                self.seen.append(command)

            def stop(self):
                self.stopped = True
                super().stop()
    """))
    monkeypatch.syspath_prepend(str(tmp_path / "code"))
    return f"{name}.main:Fake"


def make(qt, tmp_path, entry):
    found = [{"id": "fake", "name": "fake", "version": "", "executable": "x", "entry": entry},
             {"id": "corium", "name": "Corium", "executable": "x", "entry": "corium.main:Corium"},
             {"id": "old", "name": "Old", "executable": "x", "entry": ""}]
    settings = Settings(tmp_path / "corium-settings.json", {"hosted": {}})
    return Modules(Host(), qt, settings, find=lambda: found), settings


def test_hosts_a_module_and_takes_its_command_line(qt, tmp_path, package):
    modules, _ = make(qt, tmp_path, package)
    modules.start()
    assert [(e["id"], e["name"], e["version"], e["state"], e["on"]) for e in modules.entries] == [("fake", "Fake", "1.0.0", HOSTED, True)]
    (guest,) = modules.hosted()
    assert guest.module.host is not None and guest.module.tray is None
    assert send("next")
    assert wait(lambda: guest.module.seen == ["next"])
    modules.open("fake", "show")
    modules.open("fake", "unknown")
    assert guest.module.seen == ["next", "show"]
    modules.stop_all()
    assert guest.state == STOPPED


def test_a_module_running_on_its_own_is_left_alone(qt, tmp_path, package):
    own = Instance("fake", module_root("fake"))
    assert own.claim("show")
    modules, _ = make(qt, tmp_path, package)
    modules.start()
    assert modules.entries[0]["state"] == ALONE and modules.hosted() == []
    own.release()
    modules.setOn("fake", True)  # the user closed it and asks again
    assert modules.entries[0]["state"] == HOSTED
    modules.stop_all()


def test_switched_off_stays_off(qt, tmp_path, package):
    modules, settings = make(qt, tmp_path, package)
    modules.start()
    (guest,) = modules.hosted()
    module = guest.module
    modules.setOn("fake", False)
    assert module.stopped and guest.state == OFF and settings.get("hosted") == {"fake": False}
    assert Instance("fake", module_root("fake")).claim("show") is True  # let go: a copy of its own may start
    again, _ = make(qt, tmp_path, package)
    again.start()
    assert again.entries[0]["state"] == OFF and again.entries[0]["on"] is False


def test_a_hosted_module_is_found_by_its_id_while_it_runs(qt, tmp_path, package):
    modules, _ = make(qt, tmp_path, package)
    modules.start()
    (guest,) = modules.hosted()
    assert modules.module("fake") is guest.module and modules.module("old") is None and modules.module("nobody") is None
    modules.setOn("fake", False)
    assert modules.module("fake") is None  # switched off: gone for the others too
    modules.stop_all()


def test_a_broken_module_does_not_stop_corium(qt, tmp_path, package):
    modules, _ = make(qt, tmp_path, package.replace(":Fake", ":Missing"))
    modules.start()
    assert modules.entries[0]["state"] == BROKEN
    assert Instance("fake", module_root("fake")).claim("show") is True  # nothing is held


def test_an_installer_can_ask_a_hosted_module_to_quit(qt, tmp_path, package):
    modules, _ = make(qt, tmp_path, package)
    modules.start()
    (guest,) = modules.hosted()
    assert send("quit")
    assert wait(lambda: guest.state == STOPPED)
    assert Instance("fake", module_root("fake")).claim("show") is True


# --- modules as installed programs: their code comes from packs ---
def code(tmp_path, version, broken=False):
    """The pack folder of a module called `packed`, as it lies beside its program."""
    package = tmp_path / f"packed-{version}" / "packed"
    (package / "lang").mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("")
    write_json(package / "lang" / "en.json", {})
    write_json(package / "module.json", {"id": "packed", "name": "Packed", "version": version, "engine": engine_version, "commands": ["show", "settings"],
                                         "entry": "packed.main:Packed", "update": "Someone/Packed"})
    (package / "main.py").write_text("raise RuntimeError('no')" if broken else textwrap.dedent("""
        from pathlib import Path
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        HERE = Path(__file__).resolve().parent

        class Packed(Module):
            def __init__(self, qt, manifest=None, folder=HERE, host=None):
                super().__init__(qt, manifest or Manifest.load(HERE / "module.json"), folder, host=host)
    """))
    return package


def fetch(tmp_path, version, **more):
    archive, _ = release.make_pack(code(tmp_path, version, **more), tmp_path / "out")
    return packs.install(archive, "packed", version)


def register(package, always=False):
    registry.register(Manifest.load(package / "module.json"), sys.executable, str(package.parent), always=always)


@pytest.fixture
def installed(qt, tmp_path, monkeypatch):
    """Corium as a packaged program, with one module installed beside it."""
    own = code(tmp_path, "1.0.0")
    monkeypatch.setattr(launch, "current", packs.Pack("corium", "0.2.0", tmp_path))
    path = list(sys.path)
    yield own
    sys.path[:] = path
    for name in [n for n in sys.modules if n.split(".")[0] == "packed"]:
        del sys.modules[name]


def hosting(qt, tmp_path):
    return Modules(Host(), qt, Settings(tmp_path / "corium-settings.json", {"hosted": {}, "apart_kept": []}))


def test_an_installed_module_runs_from_its_pack_and_moves_to_a_newer_one(qt, tmp_path, installed):
    register(installed)
    modules = hosting(qt, tmp_path)
    modules.start()
    (guest,) = modules.hosted()
    assert guest.version == "1.0.0" and guest.module.folder == installed
    assert [(s.id, s.version, s.repository, s.packed) for s in modules.subjects()] == [("packed", "1.0.0", "Someone/Packed", True)]
    fetch(tmp_path, "1.1.0")
    before = guest.module
    modules.renew("packed")
    assert guest.state == HOSTED and guest.module is not before and guest.module.manifest.version == "1.1.0" and guest.version == "1.1.0"
    fetch(tmp_path, "1.2.0", broken=True)  # does not start: the one before runs on
    modules.renew("packed")
    assert guest.state == HOSTED and guest.version == "1.1.0" and packs.is_bad("packed", "1.2.0")
    modules.setOn("packed", False)
    fetch(tmp_path, "1.3.0")
    modules.renew("packed")
    assert guest.state == OFF and guest.version == "1.3.0"  # stays off, with its new number
    modules.stop_all()


def test_modules_installed_and_removed_while_corium_runs(qt, tmp_path, installed):
    modules = hosting(qt, tmp_path)
    modules.start()
    assert modules.entries == []
    register(installed)  # what an installer does with --register
    assert wait(lambda: [g.id for g in modules.hosted()] == ["packed"])
    modules._stop(modules.hosted()[0], STOPPED)  # an installer replaces the program ...
    register(installed, always=True)             # ... and says so, even with the same version
    assert wait(lambda: [g.id for g in modules.hosted()] == ["packed"])
    modules._stop(modules.hosted()[0], STOPPED)
    registry.unregister("packed")
    assert wait(lambda: modules.entries == [])


def test_a_module_alone_looks_after_its_own_updates(qt, tmp_path, installed):
    register(installed)
    own = Instance("packed", module_root("packed"))
    assert own.claim("show")
    modules = hosting(qt, tmp_path)
    modules.start()
    assert modules.entries[0]["state"] == ALONE and modules.subjects() == []
    own.release()


# --- modules that belong to Corium ---
@pytest.fixture
def program(tmp_path, installed, monkeypatch):
    """The module's own program as an installer leaves it: code, .exe and uninstaller. `run` is what the uninstaller does."""
    folder = tmp_path / "Programs" / "Packed"
    shutil.copytree(installed, folder / "pack" / "packed")
    for name in ("Packed.exe", "unins000.exe"):
        (folder / name).write_bytes(b"x" * 1000)
    registry.register(Manifest.load(installed / "module.json"), str(folder / "Packed.exe"), str(folder / "pack"))
    ran = []

    def run(command, **_more):
        ran.append(command)
        assert ask("quit", "packed").wait(20) == 0  # as the real one does; it is not for Corium, which runs the module meanwhile
        shutil.rmtree(folder)

    monkeypatch.setattr(hosting_module.subprocess, "run", run)
    return SimpleNamespace(folder=folder, ran=ran)


def test_corium_keeps_a_module_whose_own_program_goes(qt, tmp_path, program):
    fetch(tmp_path, "1.1.0")
    modules = hosting(qt, tmp_path)
    modules.start()
    (guest,) = modules.hosted()
    assert wait(lambda: modules.apart["size"] > 2000) and modules.apart["names"] == ["Packed"] and not guest.ours
    write_json(module_root("packed") / "notes.json", {"mine": 1})
    modules.moveIn()
    assert modules.apart["moving"] == "Packed" and guest.state == HOSTED and guest.version == "1.1.0"
    assert wait(lambda: not modules.apart["moving"])
    assert program.ran == [[str(program.folder / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]] and not program.folder.exists()
    assert guest.ours and guest.state == HOSTED and modules.apart["names"] == [] and modules.apart["stuck"] == []
    assert (packs.folder("packed") / "host.txt").read_text() == "corium"  # the uninstaller of the module looks for this
    assert [(s.id, s.whole, s.packed) for s in modules.subjects()] == [("packed", False, True)]
    modules.stop_all()
    later = hosting(qt, tmp_path)  # Corium's next start
    later.start()
    assert [(g.version, g.ours, g.state) for g in later.guests()] == [("1.1.0", True, HOSTED)]
    later.remove("packed")
    assert later.entries == [] and not packs.folder("packed").exists() and registry.installed() == []
    assert (module_root("packed") / "notes.json").is_file()


def test_a_program_that_cannot_be_removed_and_one_that_may_stay(qt, tmp_path, program, monkeypatch):
    modules = hosting(qt, tmp_path)
    modules.start()
    monkeypatch.setattr(hosting_module, "uninstall", lambda *_: (_ for _ in ()).throw(RuntimeError("no")))
    modules.moveIn("packed")
    assert wait(lambda: modules.apart["stuck"] == ["Packed"])
    assert modules.hosted()[0].ours and modules.apart["names"] == []  # it runs from Corium's copy all the same
    modules.seen()
    assert modules.apart["stuck"] == []
    # its own installer again: then it has a program of its own again
    registry.register(Manifest.load(program.folder / "pack" / "packed" / "module.json"), str(program.folder / "Packed.exe"), str(program.folder / "pack"), always=True)
    assert wait(lambda: modules.apart["names"] == ["Packed"]) and not (packs.folder("packed") / "host.txt").exists()
    modules.keepApart()
    assert modules.apart["names"] == [] and modules.hosted()
    modules.stop_all()


def test_a_module_on_its_own_is_asked_to_come_in(qt, tmp_path, installed):
    register(installed)
    script = ("from PySide6.QtCore import QCoreApplication; from iumkit.app import Instance; from iumkit.paths import module_root; a = QCoreApplication([]);"
              "i = Instance('packed', module_root('packed')); assert i.claim('show'); i.received.connect(lambda c: a.quit() if c == 'quit' else None); print('up', flush=True); a.exec(); i.release()")
    alone = subprocess.Popen([sys.executable, "-c", script], env=os.environ, stdout=subprocess.PIPE, text=True)
    assert alone.stdout.readline().strip() == "up"
    modules = hosting(qt, tmp_path)
    modules.start()
    assert modules.entries[0]["state"] == ALONE
    modules.take("packed")
    assert wait(lambda: modules.entries[0]["state"] == HOSTED, 10) and alone.wait(5) == 0
    modules.stop_all()


@pytest.fixture
def shop(qt, tmp_path, installed, monkeypatch):
    """Corium's list of modules with a server on this computer behind it."""
    web = tmp_path / "web"
    web.mkdir()
    quiet = type("Quiet", (SimpleHTTPRequestHandler,), {"log_message": lambda *_: None})
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=str(web)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("IUM_UPDATES", f"http://127.0.0.1:{server.server_port}")

    def publish(version, engine=engine_version):
        folder = tmp_path / f"project-{version}" / "src" / "packed"
        shutil.copytree(code(tmp_path, version), folder)
        write_json(folder / "module.json", {**Manifest.load(folder / "module.json").__dict__, "engine": engine, "bar": [], "commands": ["show"], "needs": []})
        releases = web / "Someone" / "Packed" / "releases"
        feed = release.make(folder.parents[1], releases / "download" / f"v{version}")
        (releases / "latest" / "download").mkdir(parents=True, exist_ok=True)
        shutil.copy(feed, releases / "latest" / "download")

    modules = hosting(qt, tmp_path)
    modules.start()
    settings = Settings(tmp_path / "corium-settings.json", {"hosted": {"packed": False}, "apart_kept": []})
    catalog = Catalog(modules, settings, known=[{"id": "packed", "name": "Packed", "repository": "Someone/Packed", "summary": {"en": "x"}}])
    yield SimpleNamespace(catalog=catalog, modules=modules, publish=publish, state=lambda: catalog.entries[0]["state"])
    modules.stop_all()
    server.shutdown()


def test_a_module_is_added_from_the_list_and_removed_again(shop):
    assert shop.state() == "get"
    shop.catalog.add("packed")
    assert shop.state() == "loading" and wait(lambda: shop.state() == "unpublished")
    shop.publish("3.0.0", engine="9.0.0")
    shop.catalog.add("packed")
    assert wait(lambda: shop.state() == "newer")  # Corium first
    shop.publish("1.4.0")
    shop.catalog.add("packed")
    assert wait(lambda: shop.state() == "ours")
    (guest,) = shop.modules.hosted()
    assert guest.version == "1.4.0" and guest.ours and registry.installed()[0]["host"] == "corium"
    shop.catalog.remove("packed")
    assert shop.state() == "get" and registry.installed() == [] and shop.modules.guests() == []
    shop.catalog.remove("packed")
    shop.catalog.add("nobody")
    assert shop.state() == "get"


def test_the_list_is_what_the_modules_say_about_themselves():
    known = json.loads((Path(hosting_module.__file__).parent / "catalog.json").read_text(encoding="utf-8"))
    assert len({e["id"] for e in known}) == 10
    family = Path(__file__).resolve().parents[2]
    for entry in known:
        file = family / entry["id"] / "src" / entry["id"] / "module.json"
        if file.is_file():  # not on the build server
            said = json.loads(file.read_text(encoding="utf-8"))
            assert (said["name"], said["update"], said["summary"]) == (entry["name"], entry["repository"], entry["summary"])


def test_corium_updates_its_guests_and_itself_when_nothing_is_open():
    """The rules alone: Corium is not built here (it needs a screen)."""
    again, opened, renewed = [], {"packed"}, []

    class Fake:
        manifest = Manifest("corium", "Corium", "0.2.0", "0.3.0")
        qt = window = None

        class modules(QObject):
            pass

    modules = Fake.modules = Fake.modules()
    modules.hosted = lambda: [SimpleNamespace(id="packed")]
    modules.is_open = lambda module_id: module_id in opened
    modules.renew = renewed.append
    corium = type("Bare", (), {"manifest": Fake.manifest, "modules": modules})()
    assert Corium.renew(corium, "packed", False) is False and Corium.renew(corium, "corium", False) is False
    assert Corium.renew(corium, "packed", True) is True
    assert wait(lambda: renewed == ["packed"]) and again == []


def test_an_update_to_decide_about_is_told_on_nuntiums_card():
    shown, asked = [], []
    cards = SimpleNamespace(acted=SimpleNamespace(connect=lambda _slot: None), show=lambda key, card: shown.append((key, card)))
    corium = SimpleNamespace(neighbour=lambda _id: SimpleNamespace(cards=cards), _cards=None, _acted=None, show_settings=lambda: asked.append(1), update_words=", ".join,
                             i18n=SimpleNamespace(text=lambda key, **_values: key))
    Corium._updates_found(corium, ["Sonium", "Trayium"])
    ((key, card),) = shown
    assert key == CARD and card["text"] == "Sonium, Trayium" and [a["id"] for a in card["actions"]] == ["later", "look"]


@pytest.mark.parametrize("anchor_y, from_bottom", [(0, False), (1060, True)])
def test_window_place(anchor_y, from_bottom):
    free = QRect(0, 0, 1707, 1067)
    area, properties = place(QRect(1690, anchor_y, 10, 10), free)
    assert properties == {"fromBottom": from_bottom} and free.contains(area) and area.width() == WIDTH
