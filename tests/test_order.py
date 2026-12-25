"""The start of the modules, one after another: who comes first, who waits for the taskbar, and what happens to whoever is asked, switched off
or ended while others are still being started. The modules are made up, and so is the taskbar."""

import itertools
import os
import subprocess
import sys
import textwrap
import threading
import time

import pytest
from iumkit import __version__ as engine_version
from iumkit.app import Instance
from iumkit.manifest import Manifest
from iumkit.paths import module_root
from iumkit.store import Settings, write_json
from iumkit.theme import Theme
from PySide6.QtCore import QCoreApplication

from corium import hosting
from corium.hosting import HOSTED, OFF, STOPPED, Modules

numbers = itertools.count()
PIECE = {"id": "p", "qml": "P.qml", "capsule": "right"}


def wait(check, seconds=5):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.002)
    return check()


class Host:
    def __init__(self):
        self.theme = Theme()


@pytest.fixture
def make(tmp_path, monkeypatch):
    """make(name={extra lines of module.json}, ...) -> (modules, log); the log says who was started, stopped and asked for what."""
    monkeypatch.setenv("IUM_HOME", str(tmp_path / "ium"))
    qt = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.syspath_prepend(str(tmp_path / "code"))
    made = []

    def build(shell=lambda: 1, settings=None, **specs):
        log, entries = [], []
        for name, extra in specs.items():
            package = f"line{next(numbers)}"
            folder = tmp_path / "code" / package
            (folder / "lang").mkdir(parents=True)
            (folder / "__init__.py").write_text("")
            (folder / "P.qml").write_text("import QtQuick\nItem {}")
            write_json(folder / "lang" / "en.json", {})
            write_json(folder / "module.json", {"id": name, "name": name.title(), "version": "1.0.0", "engine": engine_version, "commands": ["show"],
                                                "entry": f"{package}.main:Fake", **extra})
            (folder / "main.py").write_text(textwrap.dedent("""
                from pathlib import Path
                from iumkit.manifest import Manifest
                from iumkit.module import Module
                HERE = Path(__file__).resolve().parent
                class Fake(Module):
                    def __init__(self, qt, manifest=None, folder=HERE, host=None):
                        super().__init__(qt, manifest or Manifest.load(HERE / "module.json"), folder, host=host)
                        host.log.append(("start", self.manifest.id))
                    def handle(self, command):
                        self.host.log.append((command, self.manifest.id))
                    def stop(self):
                        self.host.log.append(("stop", self.manifest.id))
                        super().stop()
            """))
            entries.append({"id": name, "name": name.title(), "version": "", "executable": "x", "entry": f"{package}.main:Fake"})
        host = Host()
        host.log = log
        modules = Modules(host, qt, Settings(tmp_path / f"settings{next(numbers)}.json", {"hosted": settings or {}}), find=lambda: entries, shell=shell)
        modules.entries_found = entries
        made.append(modules)
        return modules, log

    yield build
    for modules in made:
        modules.stop_all()


def started(log):
    return [name for what, name in log if what == "start"]


def ask(module, command):
    script = "import sys; from iumkit.app import Instance; from iumkit.paths import module_root as r; i, c = sys.argv[1:]; sys.exit(0 if Instance(i, r(i)).send(c) else 1)"
    return subprocess.Popen([sys.executable, "-c", script, module, command], env=os.environ)


def test_the_early_one_then_the_bar_then_the_rest(make):
    modules, log = make(aa={}, bb={"bar": [PIECE]}, cc={"early": True}, dd={"bar": [PIECE]})
    done = []
    modules.started.connect(lambda: done.append(started(log)))
    modules.begin()
    assert log == []  # nothing is made inside `begin`: the bar is drawn first
    turns = []
    modules.changed.connect(lambda: turns.append(started(log)))
    assert wait(lambda: done)
    assert done == [["cc", "bb", "dd", "aa"]]
    assert [len(t) for t in turns] == [1, 2, 3, 4]  # one in every turn of the event loop


def test_manifests_with_and_without_the_new_fields(tmp_path):
    data = {"id": "old", "name": "Old", "version": "1.0.0", "engine": engine_version}
    write_json(tmp_path / "module.json", data)
    manifest = Manifest.load(tmp_path / "module.json")
    assert manifest.early is False and manifest.after_taskbar is False
    write_json(tmp_path / "module.json", {**data, "early": True, "after_taskbar": True, "something_newer": 1})
    manifest = Manifest.load(tmp_path / "module.json")
    assert manifest.early is True and manifest.after_taskbar is True


def test_who_stands_in_for_the_taskbar_waits_for_it_alone(make, monkeypatch):
    monkeypatch.setattr(hosting, "WINDOWS", True)
    there = []
    modules, log = make(shell=lambda: there, tray={"after_taskbar": True, "bar": [PIECE]}, xx={}, yy={})
    done = []
    modules.started.connect(lambda: done.append(1))
    modules.begin()
    assert wait(lambda: started(log) == ["xx", "yy"], 1)  # the others do not wait with it
    wait(lambda: False, 0.5)
    assert started(log) == ["xx", "yy"] and not done
    there.append(1)
    assert wait(lambda: done, 2) and started(log) == ["xx", "yy", "tray"]


def test_a_taskbar_that_never_comes(make, monkeypatch):
    monkeypatch.setattr(hosting, "WINDOWS", True)
    monkeypatch.setattr(hosting, "PATIENCE", 0.5)
    modules, log = make(shell=lambda: 0, tray={"after_taskbar": True}, xx={})
    began = time.monotonic()
    modules.begin()
    assert wait(lambda: "tray" in started(log), 3)
    assert time.monotonic() - began >= 0.5 and started(log) == ["xx", "tray"]


def test_a_command_for_one_that_is_still_to_start_waits_for_it(make):
    modules, log = make(aa={"early": True}, bb={})
    modules.begin()
    modules.open("bb", "show")  # from Corium itself
    process = ask("bb", "show")  # `b --show`; it stays until somebody reads
    threading.Event().wait(0.7)  # Corium is busy all this time
    assert process.poll() is None and log == []
    assert wait(lambda: process.poll() is not None, 10) and process.returncode == 0
    assert wait(lambda: log.count(("show", "bb")) == 2)
    assert log.index(("start", "bb")) < log.index(("show", "bb"))


def test_quit_for_one_that_is_still_to_start(make, monkeypatch):
    monkeypatch.setattr(hosting, "WINDOWS", True)
    modules, log = make(shell=lambda: 0, bb={"after_taskbar": True}, cc={})
    modules.begin()
    assert wait(lambda: started(log) == ["cc"])
    process = ask("bb", "quit")
    assert wait(lambda: process.poll() is not None, 10) and process.returncode == 0
    assert wait(lambda: modules._guests["bb"].state == STOPPED)
    assert Instance("bb", module_root("bb")).claim("wait") is True  # its place is free: an installer may replace it
    wait(lambda: False, 0.4)
    assert started(log) == ["cc"]


def test_switched_and_removed_while_in_line(make):
    modules, log = make(aa={}, bb={}, cc={}, dd={})
    modules.begin()
    modules.setOn("bb", False)
    modules.setOn("dd", True)  # at once
    assert started(log) == ["dd"]
    modules._guests["cc"].ours = True
    modules.remove("cc")
    done = []
    modules.started.connect(lambda: done.append(1))
    assert wait(lambda: done)
    assert started(log) == ["dd", "aa"] and modules._guests["bb"].state == OFF
    assert Instance("bb", module_root("bb")).claim("wait") is True


def test_uninstalled_while_in_line_its_place_is_free_again(make):
    modules, log = make(aa={}, bb={})
    modules.begin()
    find, modules._find = modules._find, list
    modules.look_again()
    assert modules.guests() == []
    modules._find = find  # installed again
    modules.look_again()
    assert sorted(started(log)) == ["aa", "bb"] and all(g.state == HOSTED for g in modules.guests())


def test_nobody_is_started_twice(make):
    modules, log = make(aa={}, bb={}, cc={})
    modules._settle.start(0)  # the registry has changed, before the start...
    modules._settle.stop()
    modules.begin()
    modules.look_again()  # ...and during it
    modules.scan()
    modules.renew("cc")
    done = []
    modules.started.connect(lambda: done.append(1))
    assert wait(lambda: done)
    modules.look_again()
    assert sorted(started(log)) == ["aa", "bb", "cc"] and all(g.state == HOSTED for g in modules.guests())


def test_the_end_in_the_middle_of_the_start(make):
    modules, log = make(aa={}, bb={}, cc={})
    modules.begin()
    assert wait(lambda: len(started(log)) == 1)
    modules.stop_all()
    wait(lambda: False, 0.3)
    assert log == [("start", "aa"), ("stop", "aa")]
    assert all(Instance(i, module_root(i)).claim("wait") for i in ("aa", "bb", "cc"))
