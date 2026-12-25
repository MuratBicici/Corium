"""Moving the bar's pieces: where they belong (places.py), then the bar itself with real mouse events on Qt's offscreen platform.

`Bar.show` is never called there: it would ask Windows for room on the real screen.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from corium.bar import Piece
from corium.places import arrange, cleaned, lists, move


def piece(key, capsule, order):
    return Piece(key, Path("x.qml"), capsule, order)


DOMIUM, CORIUM, TASKS = piece("domium/button", "left", 5), piece("corium/button", "left", 10), piece("corium/tasks", "left", 60)
TRAY, RINGS, BELL = piece("trayium/button", "right", 10), piece("vitalium/rings", "right", 20), piece("nuntium/bell", "right", 30)
CLOCK = piece("kalendium/clock", "center", 50)
ALL = [BELL, TASKS, CLOCK, RINGS, CORIUM, TRAY, DOMIUM]


def order(pieces, moved=None):
    placed = arrange(pieces, moved)
    return [[p.key.partition("/")[0] if p is not TASKS else "tasks" for p in placed[side]] for side in ("left", "center", "right")]


def test_nothing_moved_is_what_the_manifests_say():
    assert order(ALL) == [["domium", "corium", "tasks"], ["kalendium"], ["trayium", "vitalium", "nuntium"]]
    assert order(ALL, {}) == order(ALL, {"left": 3, "right": None}) == order(ALL, "broken") == order(ALL)


def test_a_piece_goes_beside_another_one_on_either_side():
    moved = move(ALL, {}, BELL.key, "right", before=TRAY.key)
    assert order(ALL, moved)[2] == ["nuntium", "trayium", "vitalium"]
    moved = move(ALL, moved, RINGS.key, "left", before=TASKS.key)
    assert order(ALL, moved) == [["domium", "corium", "vitalium", "tasks"], ["kalendium"], ["nuntium", "trayium"]]
    moved = move(ALL, moved, DOMIUM.key, "right", after=TRAY.key)
    assert order(ALL, moved) == [["corium", "vitalium", "tasks"], ["kalendium"], ["nuntium", "trayium", "domium"]]


def test_back_at_the_old_place_nothing_is_moved_any_more():
    moved = move(ALL, {}, BELL.key, "left", before=DOMIUM.key)
    assert moved and move(ALL, moved, BELL.key, "right", after=RINGS.key) == {}


def test_who_is_away_keeps_its_place_and_who_is_new_goes_where_its_manifest_says():
    moved = move(ALL, {}, BELL.key, "right", before=RINGS.key)  # tray, bell, rings
    without = [p for p in ALL if p is not BELL]
    assert order(without, moved)[2] == ["trayium", "vitalium"] and order(ALL, moved)[2] == ["trayium", "nuntium", "vitalium"]
    moved = move(without, moved, DOMIUM.key, "right", after=RINGS.key)  # another one moves meanwhile
    assert order(ALL, moved)[2] == ["trayium", "nuntium", "vitalium", "domium"]
    sonium = piece("sonium/volume", "right", 25)
    assert order([*ALL, sonium], moved)[2] == ["trayium", "sonium", "nuntium", "vitalium", "domium"]  # before the first one that comes after it
    assert lists([*ALL, sonium], moved)["left"] == [CORIUM.key, TASKS.key]


def test_the_middle_stays_and_a_file_with_nonsense_does_no_harm():
    assert order(ALL, {"left": [CLOCK.key, CORIUM.key, CORIUM.key, 7], "right": [CORIUM.key, "gone/away"]}) == [
        ["domium", "corium", "tasks"], ["kalendium"], ["trayium", "vitalium", "nuntium"]]
    assert cleaned({"left": [], "right": []}) == {} == cleaned(None)


SCRIPT = """
    import json, sys, time
    from PySide6.QtCore import QPoint, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQuick import QQuickItem  # so that Python knows what the capsules are
    from PySide6.QtTest import QTest
    app = QApplication([])
    warnings = []
    qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
    from iumkit.theme import Theme
    from corium.bar import HERE, Bar, BarWindow, Piece
    from pathlib import Path
    folder = Path(sys.argv[1])
    PIECE = '''
        import QtQuick
        Item {
            id: piece
            objectName: "NAME"
            implicitWidth: WIDE; height: bar.height
            HoverHandler { id: hover }
            Rectangle { anchors.centerIn: parent; width: 16; height: 16; radius: 5; color: hover.hovered ? "white" : "orange" }
            MouseArea {
                anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton
                onClicked: e => log.say("NAME " + (e.button === Qt.RightButton ? "right" : "left") + " " + Math.round(piece.mapToGlobal(0, 0).x))
                onWheel: e => log.say("NAME wheel")
            }
        }'''
    from PySide6.QtCore import QObject, Slot
    class Log(QObject):
        def __init__(self): super().__init__(); self.lines = []
        @Slot(str)
        def say(self, line): self.lines.append(line)
    log = Log()
    def make(name, capsule, order, wide=30):
        path = folder / (name + ".qml")
        path.write_text(PIECE.replace("NAME", name).replace("WIDE", str(wide)), encoding="utf-8")
        return Piece(name + "/p", path, capsule, order, {"log": log, "module": log})
    class Words:
        language = "en"
    def bar_with(pieces, moved={}, expected={}):
        bar = Bar(Theme(), None)
        window = BarWindow(bar._component, app.primaryScreen())
        assert window.ok(), bar._component.errorString()
        bar.arrangement(moved)
        bar._pieces, bar._expected = pieces, expected
        window.fill(pieces, bar._engine, bar._info, expected, moved)
        bar._listen(window)
        bar._windows.append(window)
        window.window.setGeometry(0, 0, 760, 36)
        window.window.show()
        events(0.3)
        return bar, window
    def events(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
    def row(window, side):
        items = sorted((i for i in window.window.property(side).childItems() if i.isVisible() and i.width() > 0), key=lambda i: i.x())
        return [i.objectName() for i in items]
    def rows(window): return [row(window, side) for side in ("left", "center", "right")]
    def item(window, name):
        return next(i for side in ("left", "center", "right") for i in window.window.property(side).childItems() if i.objectName() == name)
    def middle(window, name):
        i = item(window, name)
        return i.mapToScene(QPointF(i.width() / 2, i.height() / 2)).toPoint()
    LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    def press(window, name):
        at = middle(window, name)
        QTest.mousePress(window.window, LEFT, NONE, at)
        return at
    def pull(window, start, to, steps=12, pause=0.01):
        for step in range(1, steps + 1):
            QTest.mouseMove(window.window, QPoint(round(start.x() + (to - start.x()) * step / steps), start.y()))
            events(pause)
        return QPoint(round(to), start.y())
    def drag(window, name, to):
        at = pull(window, press(window, name), to)
        QTest.mouseRelease(window.window, LEFT, NONE, at)
        events(0.4)
    def finish(result):
        result["warnings"] = [w for w in warnings if "qml" in w.lower()]
        print(json.dumps(result))
        sys.stdout.flush()
        for window in list(bar._windows):
            window.window.hide()
            window.clear()
        import os
        os._exit(0)
    usual = [make("a", "left", 1), make("b", "left", 2, 50), make("clock", "center", 50, 90), make("x", "right", 1), make("y", "right", 2, 43), make("z", "right", 3, 26)]
    late = make("w", "right", 0)  # Qt looks into the folder once
    bar, window = bar_with(usual)
    saved = []
    bar.moved.connect(lambda moved: saved.append(moved))
"""


def run(tmp_path, body: str, scale: str = "1") -> dict:
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent(SCRIPT) + textwrap.dedent(body), encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QPA_FONTDIR": "C:/Windows/Fonts", "IUM_HOME": str(tmp_path / "ium"), "QT_SCALE_FACTOR": scale, "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, str(script), str(tmp_path)], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result.pop("warnings") == [], done.stdout
    return result


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5", "1.75"])
def test_a_click_clicks_and_a_pull_moves(tmp_path, scale):
    result = run(tmp_path, """
        result = {"first": rows(window)}
        at = middle(window, "x")
        QTest.mouseClick(window.window, LEFT, NONE, at)
        QTest.mouseClick(window.window, Qt.MouseButton.RightButton, NONE, at)
        QTest.mousePress(window.window, LEFT, NONE, at)      # a hand that is not quite still
        QTest.mouseMove(window.window, at + QPoint(4, 9)); events(0.02)
        QTest.mouseRelease(window.window, LEFT, NONE, at + QPoint(4, 9))
        events(0.1)
        result["clicks"] = list(log.lines)
        log.lines.clear()
        at = pull(window, press(window, "z"), middle(window, "x").x() - 10)
        events(0.3)
        held = item(window, "z")
        result["held on whole pixels"] = abs((x := held.mapToScene(QPointF(0, 0)).x() * window.window.devicePixelRatio()) - round(x))
        result["under the pointer"] = abs(held.mapToScene(QPointF(held.width() / 2, 0)).x() - at.x())
        result["on the way"] = [rows(window)[2], list(saved)]
        QTest.mouseRelease(window.window, LEFT, NONE, at)
        first = held.mapToScene(QPointF(held.width() / 2, 0)).x()
        result["no jump"] = abs(first - at.x())
        events(0.4)
        result["after"] = rows(window)
        result["saved"] = saved[-1]
        drag(window, "y", middle(window, "a").x() + 40)
        result["across"] = rows(window)
        result["at rest"] = [round(item(window, n).mapToScene(QPointF(0, 0)).x() * 2) / 2 for n in ("a", "y", "b", "z", "x")]
        ratio = window.window.devicePixelRatio()
        off = lambda names: max(abs(v - round(v)) for v in (item(window, n).mapToScene(QPointF(0, 0)).x() * ratio for n in names))
        result["whole pixels"] = off("ayzx")
        window.window.setProperty("over", 4 / 3)   # the last bit of the window is beyond the screen: the capsule comes in by as much
        window.window.setWidth(761); events(0.1)
        capsule = window.window.property("right").parentItem()
        result["right edge"] = capsule.mapToScene(QPointF(capsule.width(), 0)).x()
        window.window.setProperty("over", 0); window.window.setWidth(760); events(0.1)
        result["pulls clicked"] = list(log.lines)
        QTest.mouseClick(window.window, LEFT, NONE, middle(window, "y"))   # opens under its new place
        result["moved clicked"] = log.lines[-1]
        result["last"] = saved[-1]
        finish(result)
    """, scale)
    assert result["first"] == [["a", "b"], ["clock"], ["x", "y", "z"]]
    assert [c.rpartition(" ")[0] for c in result["clicks"]] == ["x left", "x right", "x left"]
    assert result["under the pointer"] < 1.5 and result["no jump"] < 1.5
    assert result["on the way"] == [["z", "x", "y"], []]
    assert result["after"] == [["a", "b"], ["clock"], ["z", "x", "y"]]
    assert result["saved"] == {"left": ["a/p", "b/p"], "right": ["z/p", "x/p", "y/p"]}
    assert result["across"] == [["a", "y", "b"], ["clock"], ["z", "x"]]
    assert result["at rest"] == pytest.approx([16, 50, 97, 760 - 10 - 6 - 30 - 4 - 26, 760 - 10 - 6 - 30], abs=0.6)
    assert result["pulls clicked"] == []
    assert result["whole pixels"] < 0.01 and result["held on whole pixels"] < 0.01
    assert result["right edge"] == pytest.approx(761 - 4 / 3 - 10)
    assert result["moved clicked"] == "y left 50"
    assert result["last"] == {"left": ["a/p", "y/p", "b/p"], "right": ["z/p", "x/p"]}


def test_the_others_slide_and_the_middle_cannot_be_moved(tmp_path):
    result = run(tmp_path, """
        xs = lambda: {n: item(window, n).mapToScene(QPointF(0, 0)).x() for n in ("x", "y")}
        old = xs()
        at = press(window, "z")
        seen = []
        for step in range(1, 26):
            QTest.mouseMove(window.window, QPoint(at.x() - step * 6, at.y()))
            for _ in range(4):
                events(0.004)
                seen.append(xs())
        steps = [max(abs(b[n] - a[n]) for n in a) for a, b in zip([old, *seen], seen)]
        QTest.mouseRelease(window.window, LEFT, NONE, QPoint(at.x() - 150, at.y()))
        events(0.4)
        result = {"steps": max(steps), "way": abs(seen[-1]["x"] - old["x"]), "after": rows(window)[2]}
        drag(window, "clock", 60)
        result["middle"] = rows(window)
        at = middle(window, "clock")
        QTest.mousePress(window.window, LEFT, NONE, at)
        QTest.mouseMove(window.window, at + QPoint(12, 0)); events(0.02)
        QTest.mouseRelease(window.window, LEFT, NONE, at + QPoint(12, 0))
        result["clock clicked"] = log.lines[-1:]
        finish(result)
    """)
    assert result["after"] == ["z", "x", "y"] and result["way"] > 25
    assert result["steps"] < 16, result  # px between two pictures: no jump to the new place
    assert result["middle"] == [["a", "b"], ["clock"], ["z", "x", "y"]]
    assert result["clock clicked"] and result["clock clicked"][0].startswith("clock left")


def test_modules_come_and_go_under_the_hand(tmp_path):
    result = run(tmp_path, """
        at = pull(window, press(window, "z"), middle(window, "y").x() - 14)
        bar.set_pieces([*usual, late])                              # one starts
        events(0.3)
        held = item(window, "z")
        result = {"came": rows(window)[2], "still held": abs(held.mapToScene(QPointF(held.width() / 2, 0)).x() - at.x())}
        bar.set_pieces([p for p in usual if p.key != "x/p"])       # another one goes
        events(0.1)
        at = pull(window, at, 200, pause=0.004)
        bar.set_pieces([p for p in usual if p.key not in ("x/p", "z/p")])  # and now the one in the hand
        events(0.1)
        result["gone"] = rows(window)
        result["held"] = window.window.property("movement").property("held") is None
        pull(window, at, 500)
        QTest.mouseRelease(window.window, LEFT, NONE, QPoint(500, at.y()))
        events(0.4)
        result["clicks"], result["saved"] = list(log.lines), len(saved)
        drag(window, "y", 40)
        result["goes on"] = rows(window)
        bar.set_pieces(usual)
        events(0.3)
        result["all"] = rows(window)
        finish(result)
    """)
    assert result["came"] == ["w", "x", "z", "y"] and result["still held"] < 1.5
    assert result["gone"] == [["a", "b"], ["clock"], ["y"]] and result["held"] and result["clicks"] == []
    assert result["saved"] == 1  # the new order counts although the piece was gone when it was let go
    assert "y" in result["goes on"][0]
    assert sorted(name for side in result["all"] for name in side) == ["a", "b", "clock", "x", "y", "z"]


def test_the_next_start_begins_in_the_new_order_and_nothing_jumps(tmp_path):
    result = run(tmp_path, """
        window.window.hide()
        moved = {"left": ["a/p", "z/p", "b/p"], "right": ["y/p", "x/p"]}
        widths = {"x/p": ("right", 1, 30), "y/p": ("right", 2, 44), "z/p": ("right", 3, 26)}
        bar2, second = bar_with(usual[:3], moved, widths)
        bar._windows.append(second)
        at = lambda n: item(second, n).mapToScene(QPointF(0, 0)).x()
        before = [at("a"), at("b")]
        result = {"gaps": rows(second)}
        bar2.set_pieces(usual)
        events(0.1)
        result.update(moved=[at("a") - before[0], at("b") - before[1]], after=rows(second))
        bar2.arrangement({})                                       # put back in the settings
        first = item(second, "z").mapToScene(QPointF(0, 0)).x()
        events(0.5)
        result.update(glides=first, back=rows(second), rest=item(second, "z").mapToScene(QPointF(0, 0)).x())
        finish(result)
    """)
    assert result["gaps"] == [["a", "gap", "b"], ["clock"], ["gap", "gap"]]
    assert result["moved"] == [0, 0] and result["after"] == [["a", "z", "b"], ["clock"], ["y", "x"]]
    assert result["back"] == [["a", "b"], ["clock"], ["x", "y", "z"]]
    assert result["glides"] < 80 and result["rest"] == 760 - 16 - 26  # it sets off from where it was


def test_the_window_icons_keep_their_own_dragging(tmp_path):
    """BarTasks holds on to the press: its icons change places, the piece itself stays, others can go in front of it and behind it."""
    result = run(tmp_path, """
        from types import SimpleNamespace
        from corium.tasks import Info, Tasks
        class Windows:
            u = SimpleNamespace(GetForegroundWindow=lambda: 0)
            def windows(self): return [3, 2, 1]
            def info(self, h): return Info(True, 0, False, False, f"Window {h}", pid=h)
            def app(self, h, pid): return f"C:/Apps/App{h}.exe"
        class Store:
            values = {"pinned": [], "order": [], "pins_taken": True}
            def get(self, key): return self.values[key]
            def set(self, key, value): self.values[key] = value
        Tasks._icon = lambda self, hwnd: ""
        tasks = Tasks(SimpleNamespace(text=lambda key, **more: key), Store(), win32=Windows())
        tasks.tip = lambda *a: None
        drags = []
        real = tasks.drag
        for old in list(bar._windows):
            old.window.hide()
        bar2, window = bar_with([*usual, Piece("corium/tasks", HERE / "qml" / "BarTasks.qml", "left", 60, {"tasks": tasks})])
        bar._windows.append(window)
        tasks.refresh(); events(0.5)
        piece = item(window, "tasks")
        icons = lambda: [i.property("uid") for i in sorted((k for k in piece.childItems() if k.objectName() == "task"), key=lambda k: k.x())]
        result = {"first": [rows(window)[0], icons()]}
        start = piece.mapToScene(QPointF(15, 14)).toPoint()
        QTest.mousePress(window.window, LEFT, NONE, start)
        at = pull(window, start, start.x() + 62)
        QTest.mouseRelease(window.window, LEFT, NONE, at); events(0.5)
        result["icons"] = [rows(window)[0], icons(), window.window.property("movement").property("held") is None]
        drag(window, "x", piece.mapToScene(QPointF(0, 0)).x() + 5)
        result["before"] = rows(window)[0]
        drag(window, "x", piece.mapToScene(QPointF(piece.width(), 0)).x() + 10)
        result["behind"] = rows(window)[0]
        finish(result)
    """)
    assert result["first"][0] == ["a", "b", "tasks"]
    assert result["icons"][0] == ["a", "b", "tasks"] and result["icons"][2]
    assert result["icons"][1] == [*result["first"][1][1:], result["first"][1][0]]
    assert result["before"] == ["a", "b", "x", "tasks"] and result["behind"] == ["a", "b", "tasks", "x"]


def test_the_settings_put_it_back(tmp_path):
    """Corium itself, with a bar that is made but never shown."""
    result = run(tmp_path, """
        from PySide6.QtWidgets import QApplication
        for old in list(bar._windows):
            old.window.hide()
        import iumkit.hotkey, iumkit.outside
        iumkit.hotkey.Hotkey.use = lambda self, text: None
        iumkit.outside.OutsideClicks.start = lambda self: None  # it reads the real mouse
        from iumkit.paths import module_root
        from iumkit.store import read_json, write_json
        Bar.show = lambda self: False
        from corium.tasks import Tasks
        Tasks.start = lambda self: None
        file = module_root("corium") / "settings.json"
        write_json(file, {"language": "en", "arrived": True, "arranged": {"left": ["corium/tasks", "corium/button"], "right": []}})
        from corium.main import Corium
        corium = Corium(app, find=lambda: [])
        events(0.5)
        result = {"taken": corium.bar._moved}
        corium.handle("settings"); events(1.0)
        root = corium.window.root()
        def tree(i):
            yield i
            for child in i.childItems(): yield from tree(child)
        button = next(i for i in tree(root) if i.objectName() == "putBack")
        result["on"] = button.isEnabled()
        root.window().grabWindow().save("settings.png")
        click = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(root.window(), LEFT, NONE, click); events(0.4)
        result.update(off=button.isEnabled(), back=corium.bar._moved, file=read_json(file, {}).get("arranged"))
        corium.bar.moved.emit({"left": ["corium/tasks", "corium/button"], "right": []}); events(0.1)
        result.update(again=button.isEnabled(), kept=read_json(file, {}).get("arranged"))
        finish(result)
    """)
    assert result["taken"] == {"left": ["corium/tasks", "corium/button"], "right": []}
    assert result["on"] and not result["off"] and result["back"] == {} == result["file"]
    assert result["again"] and result["kept"]["left"][0] == "corium/tasks"


def test_wheel_hover_and_right_click_still_reach_a_moved_piece(tmp_path):
    result = run(tmp_path, """
        from PySide6.QtGui import QWheelEvent
        def try_all(name):
            log.lines.clear()
            at = middle(window, name)
            QTest.mouseMove(window.window, at); events(0.1)
            image = window.window.grabWindow()
            hovered = image.pixelColor(at.x(), at.y()).name()
            app.sendEvent(window.window, QWheelEvent(QPointF(at), QPointF(at), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False))
            QTest.mouseClick(window.window, Qt.MouseButton.RightButton, NONE, at); events(0.05)
            return [hovered, [" ".join(line.split()[:2]) for line in log.lines]]
        result = {"before": try_all("x")}
        drag(window, "x", middle(window, "a").x() - 5)
        result.update(rows=rows(window)[0], after=try_all("x"))
        finish(result)
    """)
    assert result["rows"] == ["x", "a", "b"]
    assert result["before"] == result["after"] == ["#ffffff", ["x wheel", "x right"]]
