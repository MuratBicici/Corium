"""Hosting without a screen: a made-up module package is found, started inside Corium, switched off and on, and let go."""

import itertools
import os
import subprocess
import sys
import textwrap
import time

import pytest
from iumkit import __version__ as engine_version
from iumkit.app import Instance
from iumkit.paths import module_root
from iumkit.store import Settings, write_json
from iumkit.theme import Theme
from PySide6.QtCore import QCoreApplication, QRect

from corium.hosting import ALONE, BROKEN, HOSTED, OFF, STOPPED, Modules
from corium.main import WIDTH, place

numbers = itertools.count()


def wait(check, seconds=5):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return check()


def send(command: str) -> bool:
    """What `fake --<command>` does, from another process as in real use. Corium keeps handling events meanwhile."""
    script = "import sys; from iumkit.app import Instance; from iumkit.paths import module_root; sys.exit(0 if Instance('fake', module_root('fake')).send(sys.argv[1]) else 1)"
    process = subprocess.Popen([sys.executable, "-c", script, command], env=os.environ)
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


@pytest.mark.parametrize("anchor_y, from_bottom", [(0, False), (1060, True)])
def test_window_place(anchor_y, from_bottom):
    free = QRect(0, 0, 1707, 1067)
    area, properties = place(QRect(1690, anchor_y, 10, 10), free)
    assert properties == {"fromBottom": from_bottom} and free.contains(area) and area.width() == WIDTH
