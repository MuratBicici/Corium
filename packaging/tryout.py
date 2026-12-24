"""The published installers on an empty computer: installs, updates, adds every module, opens every window, removes it all again.

    python packaging/tryout.py <folder with the installers> <older Corium installer> <folder for the pictures>

Only for the build server (see .github/workflows/tryout.yml): it installs programs, presses keys and takes pictures of the screen.
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

from PIL import ImageGrab

if not os.environ.get("GITHUB_ACTIONS"):
    sys.exit("Only for the build server: this installs and removes programs.")
SETUPS, OLD, OUT = (Path(text).resolve() for text in sys.argv[1:4])
LOCAL, MENU = Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
DATA, PROGRAMS = LOCAL / "ium", LOCAL / "Programs"
MODULES = ("Tapetium", "Vitalium", "Trayium", "Kalendium", "Nuntium", "Questium", "Domium", "Melodium", "Sonium", "Gubernium")
SILENT = ("/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART")  # as iumkit.updates starts it
user32 = ctypes.WinDLL("user32")
bad: list[str] = []


def check(what: str, good: bool, more: object = "") -> None:
    print("ok    " if good else "FAILED", what, more, flush=True)
    if not good:
        bad.append(what)


def wait(until, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        time.sleep(0.2)
    return False


def picture(name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(OUT / f"{len(list(OUT.glob('*.png'))):02}-{name}.png")


def press(*keys: int) -> None:
    for key in keys:
        user32.keybd_event(key, 0, 0, 0)
    for key in reversed(keys):
        user32.keybd_event(key, 0, 2, 0)


def log(module: str = "corium") -> str:
    file = DATA / module / f"{module}.log"
    return file.read_text(encoding="utf-8", errors="replace") if file.exists() else ""


def install(file: Path, *options: str) -> int:
    return subprocess.run([str(file), *(options or SILENT)], timeout=180, check=False).returncode


def remove(name: str) -> None:
    folder = PROGRAMS / name
    log_file = OUT / f"remove-{name}.log"
    subprocess.run([str(folder / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log_file}"], timeout=120, check=False)
    gone = wait(lambda: not folder.exists() and not (MENU / f"{name}.lnk").exists(), 40)
    check(f"{name} is removed", gone, "" if gone else ([str(p) for p in folder.rglob("*")][:20], log_file.exists() and log_file.read_bytes().decode("utf-8", "replace")[-1500:]))


def corium(*command: str) -> None:
    subprocess.Popen([str(PROGRAMS / "Corium/Corium.exe"), *command])


def keys_of(text: str) -> list[int]:
    names = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "space": 0x20}
    return [names.get(part) or ord(part.upper()) for part in text.split("+")]


def main() -> int:
    new = next(SETUPS.glob("Corium-*-setup.exe"))
    version = new.name.split("-")[1]
    picture("before")

    check("the older Corium installs", install(OLD) == 0)
    check("it is in the start menu", (MENU / "Corium.lnk").exists())
    corium()
    check("it starts", wait(lambda: "is ready" in log(), 40), log().splitlines()[:1])
    time.sleep(6)
    picture("first-start")

    before = len(log())
    check("the new installer runs over the running one", install(new) == 0)
    check("the new one runs by itself", wait(lambda: f"Corium {version} is ready" in log()[before:], 60))
    time.sleep(4)
    picture("updated")

    for name in MODULES:
        code = install(next(SETUPS.glob(f"{name}-*-setup.exe")))
        check(f"{name} installs and moves in", code == 0 and wait(lambda n=name: f"{n} " in log() and "runs inside" in log().split(f"hosting: {n} ")[-1][:40], 30))
    corium("--bar") if json.loads((DATA / "corium/settings.json").read_text(encoding="utf-8")).get("bar") is False else None
    time.sleep(5)
    picture("bar")
    corium("--show")
    time.sleep(2.5)
    picture("corium")
    corium("--show")
    time.sleep(1.5)

    shortcuts = {}
    for name in MODULES:
        sys.path.insert(0, str(PROGRAMS / name / "_internal/pack"))
        source = (PROGRAMS / name / f"_internal/pack/{name.lower()}/main.py").read_text(encoding="utf-8")
        shortcuts[name] = source.split('"shortcut": "')[1].split('"')[0]
    for name, text in shortcuts.items():
        press(*keys_of(text))
        time.sleep(3)
        picture(name.lower())
        press(0x1B)
        time.sleep(1.5)
    picture("all-closed")

    trouble = [line for module in ("corium", *map(str.lower, MODULES)) for line in log(module).splitlines() if " ERROR " in line or " CRITICAL " in line or "QML:" in line]
    check("nothing went wrong in the logs", not trouble, trouble[:8])
    crashes = [str(f) for f in DATA.glob("*/crash.log") if f.stat().st_size]
    check("nothing crashed", not crashes, crashes)

    for name in (*MODULES, "Corium"):
        remove(name)
    time.sleep(3)
    picture("removed")
    for name in MODULES:  # without Corium, and removed while it runs
        code = install(next(SETUPS.glob(f"{name}-*-setup.exe")))
        before = len(log(name.lower()))
        subprocess.Popen([str(PROGRAMS / name / f"{name}.exe")])
        check(f"{name} runs on its own", code == 0 and wait(lambda n=name, b=before: "is ready" in log(n.lower())[b:], 40))
        time.sleep(2)
        picture(f"alone-{name.lower()}")
        remove(name)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        left = [winreg.EnumValue(key, i)[0] for i in range(winreg.QueryInfoKey(key)[1])]
    check("nothing of it starts with Windows", not {"Corium", *MODULES} & set(left), left)
    print("left behind:", *sorted(str(p.relative_to(DATA)) for p in DATA.rglob("*") if p.is_file() and p.suffix != ".png"), sep="\n  ")

    before = len(log())
    wizard = subprocess.Popen([str(new), "/LANG=tr"])  # now with its pages, as somebody sees it who opens it
    for page, keys in (("licence", (0x12, 0x45)), ("folder", ()), ("ready", ())):  # Alt+E: "Anlaşmayı kabul ediyorum"
        time.sleep(3)
        picture(f"wizard-{page}")
        if keys:
            press(*keys)
            time.sleep(0.5)
            picture(f"wizard-{page}-accepted")
        press(0x0D)
    check("the wizard installs", wait(lambda: (MENU / "Corium.lnk").exists(), 60))
    time.sleep(6)
    picture("wizard-finished")
    press(0x0D)
    check("the wizard starts it", wait(lambda: "is ready" in log()[before:], 60) and wizard.wait(20) == 0)
    time.sleep(6)
    picture("after-the-wizard")
    remove("Corium")
    print("\n--- Corium's log\n" + log())
    print("FAILED:" if bad else "Everything went well.", *bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
