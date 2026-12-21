"""Corium's window with a module inside it, on Qt's offscreen platform: nothing appears on the screen, the bar stays off."""

import json
import os
import subprocess
import sys
import textwrap


def test_the_list_the_settings_and_the_way_to_a_module(tmp_path):
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json, sys, time
        from pathlib import Path
        from PySide6.QtCore import QPointF, Qt, qInstallMessageHandler
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
        warnings = []
        qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
        import iumkit.hotkey, iumkit.outside
        iumkit.hotkey.Hotkey.use = lambda self, text: None
        iumkit.outside.OutsideClicks.start = lambda self: None  # it reads the real mouse
        from iumkit import __version__, updates
        from iumkit.paths import module_root
        from iumkit.store import read_json, write_json
        folder = Path(sys.argv[1])
        write_json(module_root("corium") / "settings.json", {"bar": False, "language": "en"})
        for name in ("Alpha", "Beta"):
            package = folder / "code" / name.lower()
            (package / "lang").mkdir(parents=True)
            write_json(package / "lang" / "en.json", {})
            write_json(package / "module.json", {"id": name.lower(), "name": name, "version": "1.0.0", "engine": __version__, "update": "Someone/" + name,
                                                 "commands": ["show", "settings"] if name == "Alpha" else ["show"], "entry": name.lower() + ":Demo"})
            (package / "__init__.py").write_text('''
        from pathlib import Path
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        class Demo(Module):
            def __init__(self, qt, host=None):
                here = Path(__file__).parent
                super().__init__(qt, Manifest.load(here / "module.json"), here, host=host)
                self.did = []
            def handle(self, command): self.did.append([command, self.anchor is not None])
        ''')
        sys.path.insert(0, str(folder / "code"))
        from corium.main import Corium
        found = [{"id": n, "name": n.capitalize(), "version": "1.0.0", "entry": n + ":Demo", "update": "Someone/" + n} for n in ("alpha", "beta")]
        corium = Corium(app, find=lambda: found)
        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end: app.processEvents()
        def tree(item):
            yield item
            for child in item.childItems(): yield from tree(child)
        named = lambda name: [i for i in tree(root) if i.objectName() == name and i.isVisible()]
        def click(name):
            item = named(name)[0]
            QTest.mouseClick(root.window(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint())
            events(0.35)
        events(0.2)
        corium.handle("show"); events(0.9)
        root = corium.window.root()
        shots = Path(sys.argv[2]) if len(sys.argv) > 2 else None
        def shot(name):
            if shots: root.window().grabWindow().save(str(shots / f"corium-{name}.png"))
        shot("list")
        result = {"states": [e["state"] for e in corium.modules.entries], "gears": [len(named("settings_alpha")), len(named("settings_beta"))],
                  "waiting": len(named("updatesButton")), "updates": [e["id"] for e in corium.updates.entries]}
        click("settings_alpha")
        result["alpha"] = corium.modules.module("alpha").did
        corium.modules.module("alpha").system.openHost(); events(0.9)  # the way back, from the module's settings
        result["panel"] = [root.property("panel"), len(named("settingsPage"))]
        shot("settings")
        result["has"] = [n for n in ("switch bar", "switch strip", "choice light", "checkUpdates", "autostart", "language tr") if [i for i in tree(root) if i.objectName() == n]]
        corium.theme.choose("mode", "light"); events(0.3); shot("settings-light")
        scroll = named("settingsScroll")[0]
        scroll.setProperty("contentY", max(0, scroll.property("contentHeight") - scroll.height())); events(0.2); shot("settings-light-end")
        result["light everywhere"] = corium.modules.module("beta").theme.light
        click("backButton"); shot("list-light")
        corium.window.call("dismiss"); events(0.5)
        result["warnings"] = [w for w in warnings if "qml" in w.lower()]
        corium.stop()
        print(json.dumps(result))
    """), encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QPA_FONTDIR": "C:/Windows/Fonts", "IUM_HOME": str(tmp_path / "ium"), "PYTHONUTF8": "1"}
    shots = [os.environ["IUM_SHOTS"]] if os.environ.get("IUM_SHOTS") else []
    done = subprocess.run([sys.executable, str(script), str(tmp_path), *shots], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["warnings"] == [], result
    assert result["states"] == ["hosted", "hosted"] and result["gears"] == [1, 0] and result["waiting"] == 0
    assert result["updates"] == ["corium", "alpha", "beta"]
    assert result["alpha"] == [["settings", True]]  # opened beside its gear
    assert result["panel"] == ["settings", 1] and result["light everywhere"] is True
    assert result["has"] == ["switch bar", "switch strip", "choice light", "checkUpdates", "autostart", "language tr"]


def test_the_first_start_with_a_module_that_was_there_before(tmp_path):
    """Reached from a module: no bar, a word about it, its own program can go; then the list of modules."""
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json, shutil, sys, time
        from pathlib import Path
        from PySide6.QtCore import QPointF, Qt, qInstallMessageHandler
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
        warnings = []
        qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
        import iumkit.hotkey, iumkit.outside
        iumkit.hotkey.Hotkey.use = lambda self, text: None
        iumkit.outside.OutsideClicks.start = lambda self: None
        from iumkit import __version__, autostart, launch, packs, registry
        from iumkit.manifest import Manifest
        from iumkit.store import write_json
        from iumkit.paths import module_root
        folder = Path(sys.argv[1])
        write_json(module_root("corium") / "settings.json", {"language": sys.argv[2], "shortcut": ""})
        started = {"Kalendium": "x"}  # which programs start with Windows
        autostart.enabled = lambda name: name in started
        autostart.enable = lambda name, command: started.update({name: command}) if command else started.pop(name, None)
        program = folder / "Programs" / "Kalendium"
        package = program / "pack" / "kalendium"
        (package / "lang").mkdir(parents=True)
        write_json(package / "lang" / "en.json", {})
        write_json(package / "module.json", {"id": "kalendium", "name": "Kalendium", "version": "1.0.0", "engine": __version__, "update": "Someone/Kalendium",
                                             "commands": ["show"], "entry": "kalendium:Demo"})
        (package / "__init__.py").write_text('''
        from pathlib import Path
        from iumkit.manifest import Manifest
        from iumkit.module import Module
        class Demo(Module):
            def __init__(self, qt, host=None):
                here = Path(__file__).parent
                super().__init__(qt, Manifest.load(here / "module.json"), here, host=host)
                self.did = []
            def handle(self, command): self.did.append(command)
        ''')
        for name in ("Kalendium.exe", "unins000.exe"): (program / name).write_bytes(b"x" * 3_000_000)
        registry.register(Manifest.load(package / "module.json"), str(program / "Kalendium.exe"), str(program / "pack"))
        launch.current = packs.Pack("corium", "0.3.0", folder)
        sys.argv.append("--beside")
        from corium import hosting
        from corium.main import Corium
        hosting.find_spec = lambda name: None
        hosting.subprocess.run = lambda command, **more: (time.sleep(0.6), shutil.rmtree(program))
        corium = Corium(app)
        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end: app.processEvents()
        def tree(item):
            yield item
            for child in item.childItems(): yield from tree(child)
        named = lambda name: [i for i in tree(root) if i.objectName() == name and i.isVisible()]
        def click(name, pause=0.35):
            item = named(name)[0]
            QTest.mouseClick(root.window(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint())
            events(pause)
        events(0.4)
        corium.handle("show"); events(0.9)
        root = corium.window.root()
        shots = Path(sys.argv[3]) if len(sys.argv) > 4 else None
        def shot(name):
            if shots: root.window().grabWindow().save(str(shots / f"corium-{name}.png"))
        kalendium = lambda: corium.modules.module("kalendium")
        result = {"bar": corium.settings.get("bar"), "came": corium.came, "cards": [len(named(n)) for n in ("came", "apart", "came_yes")], "started": sorted(started),
                  "offered": corium.theme.family.get("host_offered")}
        shot("first")
        click("apart_yes", 0.2); shot("moving")
        result["moving"] = len(named("moving"))
        events(1.2)
        result["moved"] = [len(named("moving")), len(named("apart")), program.exists(), corium.modules.guests()[0].ours, corium.modules.entries[0]["state"]]
        click("came_no")
        result["greeted"] = len(named("came"))
        shot("after")
        click("module_kalendium")
        result["opened"] = kalendium().did
        click("addButton"); shot("add")
        result["page"] = [root.property("panel"), len(named("addPage")), len([i for i in tree(root) if i.objectName().startswith("catalog_")])]
        corium.theme.choose("mode", "light"); events(0.3); shot("add-light")
        click("act_kalendium", 0.1)
        result["once"] = len(corium.modules.guests())
        named("settingsScroll"); click("act_kalendium")
        result["twice"] = [len(corium.modules.guests()), [e["state"] for e in corium.catalog.entries if e["id"] == "kalendium"]]
        shot("removed")
        corium.window.call("dismiss"); events(0.5)
        result["warnings"] = [w for w in warnings if "qml" in w.lower()]
        corium.stop()
        print(json.dumps(result))
    """), encoding="utf-8")
    (tmp_path / "screen.json").write_text('{"screens": [{"name": "one", "x": 0, "y": 0, "width": 1700, "height": 1060, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}')
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen:configfile=screen.json", "QT_QPA_FONTDIR": "C:/Windows/Fonts", "IUM_HOME": str(tmp_path / "ium"), "PYTHONUTF8": "1"}
    shots = [os.environ["IUM_SHOTS"]] if os.environ.get("IUM_SHOTS") else []
    done = subprocess.run([sys.executable, str(script), str(tmp_path), os.environ.get("IUM_LANG", "en"), *shots], cwd=tmp_path, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result.pop("warnings") == [], result
    assert result == {"bar": False, "came": ["Kalendium"], "cards": [1, 1, 1], "started": ["Corium"], "offered": True, "moving": 1,
                      "moved": [0, 0, False, True, "hosted"], "greeted": 0, "opened": ["show"], "page": ["add", 1, 10], "once": 1, "twice": [0, ["get"]]}
