"""Corium and its modules on a real screen: clicked, typed into and photographed while they move.

    python packaging/onscreen.py <folder with the installers> <any installer> <folder for the pictures>

Only for the build server (see .github/workflows/tryout.yml): it changes the wallpaper, the scaling, the resolution and the taskbar.
"""

import ctypes
import json
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageDraw, ImageGrab
from tryout import DATA, MODULES, OUT, SETUPS, bad, check, corium, install, keys_of, log, picture, press, user32, wait

user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
WIN, ESC, ENTER, TAB, DOWN, RIGHT = 0x5B, 0x1B, 0x0D, 0x09, 0x28, 0x27
RIGHT_SIDE = {"trayium": 191, "vitalium": 151, "gubernium": 108, "sonium": 78, "nuntium": 27}  # bar pieces, from the right edge at 100 %
LEFT_SIDE = {"domium": 31, "corium": 65}
scale = 1.0


def width() -> int:
    return user32.GetSystemMetrics(0)


def height() -> int:
    return user32.GetSystemMetrics(1)


def move(x: float, y: float) -> None:
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(1, 1, 0, 0, 0)
    user32.mouse_event(1, -1, 0, 0, 0)


def click(x: float, y: float, right: bool = False) -> None:
    move(x, y)
    time.sleep(0.15)
    user32.mouse_event(8 if right else 2, 0, 0, 0, 0)
    time.sleep(0.04)
    user32.mouse_event(16 if right else 4, 0, 0, 0, 0)


def place(name: str) -> tuple[float, float]:
    x = LEFT_SIDE[name] * scale if name in LEFT_SIDE else width() - RIGHT_SIDE[name] * scale if name in RIGHT_SIDE else width() / 2
    return x, 18 * scale


def write(text: str) -> None:
    for letter in text:
        code = user32.VkKeyScanW(ord(letter))
        press(*([0x10] if code >> 8 & 1 else []), code & 0xFF)
        time.sleep(0.03)


def film(name: str, action, box: tuple[float, float, float, float], frames: int = 12, seconds: float = 0.9) -> None:
    """What the part of the screen looked like while something moved, on one sheet with the milliseconds."""
    shots, box = [], tuple(int(v) for v in box)
    start = time.perf_counter()
    action()
    for n in range(frames):
        while time.perf_counter() - start < n * seconds / frames:
            time.sleep(0.002)
        shots.append((int((time.perf_counter() - start) * 1000), ImageGrab.grab().crop(box)))
    w, h = box[2] - box[0], box[3] - box[1]
    columns = max(1, min(6, 2400 // w))
    sheet = Image.new("RGB", (columns * (w + 6), -(-frames // columns) * (h + 18)), "#303030")
    pen = ImageDraw.Draw(sheet)
    for n, (at, shot) in enumerate(shots):
        x, y = n % columns * (w + 6), n // columns * (h + 18)
        pen.text((x + 2, y + 2), f"{at} ms", fill="white")
        sheet.paste(shot, (x, y + 16))
    OUT.mkdir(parents=True, exist_ok=True)
    sheet.save(OUT / f"{len(list(OUT.glob('*.png'))):02}-film-{name}.png")


def windows_of(title: str) -> list[int]:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        text = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, text, 200)
        if user32.IsWindowVisible(hwnd) and title in text.value:
            found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


def family(**values) -> None:
    file = DATA / "family.json"
    saved = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    new = file.with_suffix(".new")
    new.write_text(json.dumps(saved | values), encoding="utf-8")
    new.replace(file)


def settings(module: str, **values) -> None:
    file = DATA / module / "settings.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    file.write_text(json.dumps(saved | values), encoding="utf-8")


def set_scale(step: int) -> bool:
    """The scaling as Windows Settings changes it, in steps from the recommended one."""
    class Head(ctypes.Structure):
        _fields_ = [("type", ctypes.c_int), ("size", ctypes.c_uint), ("low", wintypes.DWORD), ("high", ctypes.c_long), ("id", ctypes.c_uint), ("step", ctypes.c_int)]

    paths, modes = ctypes.c_uint(), ctypes.c_uint()
    user32.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes))
    path, mode = (ctypes.c_ubyte * (72 * paths.value))(), (ctypes.c_ubyte * (64 * modes.value))()
    if user32.QueryDisplayConfig(2, ctypes.byref(paths), path, ctypes.byref(modes), mode, None):
        return False
    low, high, source = (ctypes.c_uint * 3).from_buffer(path)
    return user32.DisplayConfigSetDeviceInfo(ctypes.byref(Head(-4, ctypes.sizeof(Head), low, ctypes.c_int32(high).value, source, step))) == 0


def all_windows(tag: str) -> None:
    for name, side in (*((n, "bar") for n in ("domium", "corium", "trayium", "vitalium", "gubernium", "sonium", "nuntium", "kalendium")), ("questium", "key"), ("melodium", "key")):
        if side == "bar":
            click(*place(name))
        else:
            press(*keys_of({"questium": "alt+space", "melodium": "ctrl+alt+p"}[name]))
        time.sleep(2.2)
        picture(f"{tag}-{name}")
        press(ESC)
        time.sleep(0.9)
    move(width() / 2, height() / 2)


def main() -> int:
    global scale
    if install(next(SETUPS.glob("Corium-*-setup.exe"))):
        return 1
    settings("corium", language="tr", welcomed=True)
    for name in MODULES:
        settings(name.lower(), language="tr", welcomed=True)
    settings("domium", win_key=True)
    walls = Path.home() / "Pictures/walls"
    for folder in ("Wallpaper", "4K/Wallpaper"):
        shutil.copytree(Path("C:/Windows/Web") / folder, walls, dirs_exist_ok=True)
    settings("tapetium", folders=[str(walls)])
    for name in MODULES:
        install(next(SETUPS.glob(f"{name}-*-setup.exe")))
    corium("--wait")
    check("all ten run inside", wait(lambda: log().count("runs inside") >= 10, 60))
    for window in windows_of("hosted-compute") + windows_of("C:\\ProgramData"):
        user32.ShowWindow(window, 6)
    time.sleep(4)
    picture("start")
    W, H = width(), height()

    # The windows while they open and close
    for name, box in (("domium", (0, 0, 900, H)), ("vitalium", (W - 520, 0, W, 800)), ("gubernium", (W - 480, 0, W, H)), ("kalendium", (W / 2 - 480, 0, W / 2 + 480, 600)), ("trayium", (W - 480, 0, W, 300))):
        film(f"{name}-opens", lambda n=name: click(*place(n)), box)
        time.sleep(1.2)
        film(f"{name}-closes", lambda: press(ESC), box, 6, 0.4)
        time.sleep(0.6)

    # The bar under a maximised window, a full-screen one, and many
    pads = []
    for n in range(24):
        note = Path.home() / f"note{n}.txt"
        note.write_text(f"note {n}", encoding="utf-8")
        pads.append(subprocess.Popen(["notepad.exe", str(note)]))
        time.sleep(0.25)
    time.sleep(4)
    picture("many-windows")
    notes = windows_of("note")
    check("the windows are there", len(notes) > 10, len(notes))
    top = user32.GetForegroundWindow()
    film("maximised", lambda: user32.ShowWindow(top, 3), (0, 0, W, 80), 12, 1.6)
    time.sleep(1)
    picture("maximised")
    film("restored", lambda: user32.ShowWindow(top, 9), (0, 0, W, 80), 12, 1.6)
    click(230, 18, right=True)
    time.sleep(1)
    picture("window-menu")
    press(ESC)
    time.sleep(0.5)
    move(200, 18)
    time.sleep(0.15)
    user32.mouse_event(2, 0, 0, 0, 0)
    film("dragging", lambda: [(move(200 + 12 * i, 18), time.sleep(0.02)) for i in range(18)], (0, 0, 960, 60), 8, 0.6)
    user32.mouse_event(4, 0, 0, 0, 0)
    time.sleep(0.8)
    picture("dragged")
    film("windows-close", lambda: [user32.PostMessageW(w, 0x10, 0, 0) for w in windows_of("note")], (0, 0, 960, 60), 14, 2.5)
    time.sleep(2)
    subprocess.run(["taskkill", "/IM", "notepad.exe", "/F"], check=False, capture_output=True)
    time.sleep(1.5)
    picture("windows-closed")

    # Questium: apps, sums, files, emoji, settings, and the timer that ends on a card
    press(*keys_of("alt+space"))
    time.sleep(1.2)
    for tag, text in (("apps", "note"), ("sum", "125*8+20%"), ("settings", "ekran"), ("nothing", "qzxqzx")):
        write(text)
        time.sleep(1.6)
        picture(f"questium-{tag}")
        for _ in text:
            press(0x08)
        time.sleep(0.4)
    for tab in ("apps-tab", "files-tab", "windows-tab", "clipboard-tab", "emoji-tab"):
        press(TAB)
        time.sleep(1.2)
        picture(f"questium-{tab}")
    press(ESC)  # back to the first tab
    time.sleep(0.5)
    press(ESC)
    time.sleep(1)
    press(*keys_of("alt+space"))
    time.sleep(1.2)
    write("timer 6 s")
    time.sleep(0.8)
    picture("questium-timer")
    press(ENTER)
    time.sleep(3)
    picture("timer-in-the-bar")
    time.sleep(3.2)
    picture("timer-card")
    time.sleep(1)
    click(W / 2, 18)
    time.sleep(1.5)
    picture("timer-silenced")
    press(ESC)
    time.sleep(0.8)

    # The Windows key, and typing on from Domium into Questium
    film("windows-key", lambda: press(WIN), (W / 2 - 480, H - 760, W / 2 + 480, H), 10, 1.2)
    time.sleep(1)
    picture("windows-key")
    write("calc")
    time.sleep(1.8)
    picture("typed-in-domium")
    press(ESC)
    time.sleep(1)

    # Tapetium: a wallpaper chosen from the gallery, which gives everything its colours
    press(*keys_of("ctrl+alt+w"))
    time.sleep(4)
    picture("gallery")
    for step in (1, 5):
        for _ in range(step):
            press(RIGHT)
            time.sleep(0.25)
        time.sleep(1.5)
        picture("gallery-chosen")
        film("wallpaper-set", lambda: press(ENTER), (0, 0, W, H), 8, 2.4)
        time.sleep(3)
        press(ESC)
        time.sleep(1.5)
        picture("new-wallpaper")
        press(*keys_of("ctrl+alt+w"))
        time.sleep(3)
    press(0x43)  # C: the colours
    time.sleep(1.2)
    picture("gallery-colours")
    press(ESC)
    time.sleep(0.5)
    press(0x53)  # S: the settings
    time.sleep(1.2)
    picture("gallery-settings")
    press(ESC)
    time.sleep(0.5)
    press(ESC)
    time.sleep(1.2)

    # Themes while it runs
    film("to-light", lambda: family(theme_mode="light"), (W - 480, 0, W, 60), 8, 1.0)
    time.sleep(1.5)
    all_windows("light")
    family(theme_mode="dark")
    time.sleep(1.5)
    all_windows("dark-tr")

    # The taskbar tile of Gubernium: closed and open again
    click(*place("gubernium"))
    time.sleep(2)
    click(W - 330, 345)
    time.sleep(2.5)
    picture("taskbar-closed")
    click(W - 330, 345)
    time.sleep(2.5)
    picture("taskbar-open")
    press(ESC)
    time.sleep(1)

    # The scaling and the resolution change under the running bar
    for step, factor in ((2, 1.5), (3, 1.75), (1, 1.25)):
        done = set_scale(step)
        time.sleep(5)
        scale = factor
        picture(f"scale-{factor}")
        if not done:
            print("the scaling could not be changed", flush=True)
            break
        if factor != 1.75:
            all_windows(f"scale-{factor}")
    set_scale(0)
    scale = 1.0
    time.sleep(4)
    picture("scale-back")
    subprocess.run(["powershell", "-Command", "Set-DisplayResolution -Width 1280 -Height 720 -Force"], check=False)
    time.sleep(5)
    picture("small-screen")
    all_windows("small")
    subprocess.run(["powershell", "-Command", "Set-DisplayResolution -Width 1920 -Height 1080 -Force"], check=False)
    time.sleep(5)
    picture("large-again")

    # Windows' own shell starts again: the bar and the tray must come back into order
    subprocess.run(["taskkill", "/IM", "explorer.exe", "/F"], check=False, capture_output=True)
    time.sleep(3)
    picture("without-explorer")
    subprocess.Popen(["explorer.exe"])
    time.sleep(9)
    for window in windows_of("File Explorer") + windows_of("Documents") + windows_of("Home"):
        user32.PostMessageW(window, 0x10, 0, 0)
    time.sleep(2)
    click(*place("trayium"))
    time.sleep(2)
    picture("explorer-back")
    press(ESC)

    trouble = [f"{m}: {line}" for m in ("corium", *map(str.lower, MODULES)) for line in log(m).splitlines() if " ERROR " in line or " CRITICAL " in line or "QML:" in line or ".qml" in line]
    check("nothing went wrong in the logs", not trouble, trouble[:12])
    crashes = [(str(f), f.read_text(errors="replace")[:600]) for f in DATA.glob("*/crash.log") if f.stat().st_size]
    check("nothing crashed", not crashes, crashes)
    check("it ran through without starting again", log().count("is ready") == 1, log().count("is ready"))
    print("--- helper\n", (DATA / "trayium/helper.log").read_text(encoding="utf-8", errors="replace")[-1500:] if (DATA / "trayium/helper.log").exists() else "")
    print("\n--- Corium's log\n" + log())
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
