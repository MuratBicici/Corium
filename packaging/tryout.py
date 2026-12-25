"""The published installers on an empty computer: installs, updates, starts with the sign-in, adds every module, opens every window,
removes it all again.

    python packaging/tryout.py <folder with the installers> <older Corium installer> <folder for the pictures>

Only for the build server (see .github/workflows/tryout.yml): it installs programs, presses keys and takes pictures of the screen.
"""

import ctypes
import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import winreg
import zipfile
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab

if not os.environ.get("GITHUB_ACTIONS"):
    sys.exit("Only for the build server: this installs and removes programs.")
SETUPS, OLD, OUT = (Path(text).resolve() for text in sys.argv[1:4])
LOCAL, MENU = Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
DATA, PROGRAMS = LOCAL / "ium", LOCAL / "Programs"
MODULES = ("Tapetium", "Vitalium", "Trayium", "Kalendium", "Nuntium", "Questium", "Domium", "Melodium", "Sonium", "Gubernium")
SILENT = ("/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART")  # as iumkit.updates starts it
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
HIDDEN = 0x08000000  # CREATE_NO_WINDOW
# RPC_E_SERVER_DIED_DNE in a thread without Python: Windows' own note, which it also handles, when a program that an installer has
# started ends after that installer. The versions before 0.3.7 leave it as well
GONE = re.compile(r"Windows fatal exception: code 0x80010012\n\nThread 0x\w+ \(most recent call first\):\n  <no Python frame>\n")
user32, kernel32, ntdll = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.GetPriorityClass.argtypes = kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p]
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


# --- starting with the sign-in (iumkit's autostart.py) ---
# Runs inside an installed ium program, with the engine that program has: the same calls as the switch in the settings
INSIDE = '''
import os, subprocess, sys
from pathlib import Path
from iumkit import autostart
what, name = sys.argv[1:3]
if what == "on":
    autostart.enable(name, f'"{sys.executable}" {sys.argv[3]}')
elif what == "off":
    autostart.enable(name, None)
elif what == "start":  # the two ways our programs start others
    child = subprocess.Popen(["ping.exe", "-n", "300", "127.0.0.1"], creationflags=0x08000000, stdout=subprocess.DEVNULL)
    os.startfile(os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe"))
    Path(__file__).with_name("pids.txt").write_text(f"{os.getpid()} {child.pid}")
'''
SCRIPT = DATA / "packs/tryout/inside.py"  # among the packs: a program runs no script from elsewhere


def inside(program: str, *words: str) -> None:
    SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    SCRIPT.write_text(INSIDE, encoding="utf-8")
    subprocess.run([str(PROGRAMS / program / f"{program}.exe"), "--ium-helper", str(SCRIPT), *words], timeout=60, check=False)


def ask(*command: str) -> tuple[int, str]:
    done = subprocess.run(command, capture_output=True, timeout=60, check=False, creationflags=HIDDEN)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace").strip()


@functools.cache
def sid() -> str:
    return ask("whoami", "/user", "/fo", "csv", "/nh")[1].rsplit(",", 1)[1].strip('"')


def task(name: str) -> str:
    """The sign-in task of a program as Windows gives it back; "" when there is none."""
    code, text = ask("schtasks", "/Query", "/TN", f"{name}-{sid()}", "/XML")
    return text if code == 0 else ""


def run_entries() -> set[str]:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        return {winreg.EnumValue(key, i)[0] for i in range(winreg.QueryInfoKey(key)[1])}


def starts(name: str) -> str:
    """How it starts with Windows."""
    return " and ".join([*(["task"] if task(name) else []), *(["Run"] if name in run_entries() else [])])


def pids(program: str) -> set[int]:
    lines = ask("tasklist", "/FI", f"IMAGENAME eq {program}", "/FO", "CSV", "/NH")[1].splitlines()
    return {int(line.split('","')[1]) for line in lines if line.startswith('"')}


def priorities(pid: int) -> tuple[int, int, int]:
    """Processor, disk and memory. What a program has that the user starts himself: (32, 2, 5)."""
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    disk, memory = wintypes.ULONG(99), wintypes.ULONG(99)
    ntdll.NtQueryInformationProcess(handle, 33, ctypes.byref(disk), 4, None)  # ProcessIoPriority
    ntdll.NtQueryInformationProcess(handle, 39, ctypes.byref(memory), 4, None)  # ProcessPagePriority
    found = kernel32.GetPriorityClass(handle), disk.value, memory.value
    kernel32.CloseHandle(handle)
    return found


def quit_corium() -> bool:
    corium("--quit")
    return wait(lambda: not pids("Corium.exe"), 20)


def run_task(name: str) -> tuple[int, str]:
    return ask("schtasks", "/Run", "/TN", f"{name}-{sid()}")


def ready_from_task(version: str, seconds: float = 40) -> bool:
    before = len(log())
    said = run_task("Corium")
    good = said[0] == 0 and wait(lambda: f"Corium {version} is ready" in log()[before:], seconds)
    if not good:
        print("      ", said, ask("schtasks", "/Query", "/TN", f"Corium-{sid()}", "/V", "/FO", "LIST")[1], sep="\n")
    return good


def newer(package: Path, version: str, site: Path) -> None:
    """The installed Corium once more with a higher number, laid out as GitHub does it."""
    manifest = {**json.loads((package / "module.json").read_text(encoding="utf-8")), "version": version}
    base = site / manifest["update"] / "releases"
    pack = base / f"download/v{version}/Corium-{version}-pack.zip"
    pack.parent.mkdir(parents=True)
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in package.rglob("*"):
            if path.is_file() and path.suffix != ".pyc":
                data = json.dumps(manifest).encode() if path == package / "module.json" else path.read_bytes()
                archive.writestr(f"corium/{path.relative_to(package).as_posix()}", data)
    file = {"name": pack.name, "size": pack.stat().st_size, "sha256": hashlib.sha256(pack.read_bytes()).hexdigest()}
    feed = {"schema": 1, "id": "corium", "version": version, "engine": manifest["engine"], "needs": manifest.get("needs", []), "pack": file, "setup": None}
    (base / "latest/download").mkdir(parents=True)
    (base / "latest/download/update.json").write_text(json.dumps(feed), encoding="utf-8")


def serve(site: Path, asked: list[str]) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, _format, *words) -> None:
            asked.append(str(words[0]))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def forget_updates() -> None:
    shutil.rmtree(DATA / "packs/corium", ignore_errors=True)
    (DATA / "updates.json").unlink(missing_ok=True)


def sign_in(version: str) -> None:
    """The task that starts Corium. Nobody signs in here: the task is told to run, everything after that is the real thing."""
    check("the update makes a sign-in task of the Run entry", wait(lambda: starts("Corium") == "task", 40), starts("Corium"))
    text = task("Corium")
    wanted = ("<LogonTrigger>", sid(), "InteractiveToken", "<Priority>4<", "<ExecutionTimeLimit>PT0S<", "<DisallowStartIfOnBatteries>false<",
              "<StopIfGoingOnBatteries>false<", r"\Corium\Corium.exe</Command>", "<Arguments>--wait<")
    gone = [part for part in wanted if part not in text]
    check("the task says what it must", text and not gone, (gone, text) if gone else "")

    check("Corium quits", quit_corium())
    check("the task starts Corium", ready_from_task(version))
    time.sleep(3)
    first = pids("Corium.exe")
    found = [priorities(pid) for pid in first]
    check("with normal priority for processor, disk and memory", found and set(found) == {(32, 2, 5)}, found)
    picture("from-the-task")
    corium("--wait")
    time.sleep(4)
    check("a second start changes nothing", first and pids("Corium.exe") == first, (first, pids("Corium.exe")))

    inside("Corium", "off", "Corium")
    time.sleep(5)
    check("switched off, it starts no more", starts("Corium") == "", starts("Corium"))
    check("and the Corium the task had started goes on", first and pids("Corium.exe") == first, (first, pids("Corium.exe")))
    inside("Corium", "on", "Corium", "--wait")
    check("switched on, the task is there again", starts("Corium") == "task", starts("Corium"))

    # A small update: Corium ends and starts itself again, a child of the task's first process
    check("Corium quits again", quit_corium())
    forget_updates()
    major, minor, patch = version.split(".")
    higher, asked, site = f"{major}.{minor}.{int(patch) + 1}", [], OUT.parent / "site"
    newer(PROGRAMS / "Corium/_internal/pack/corium", higher, site)
    server = serve(site, asked)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:  # the task's programs get it from here
        winreg.SetValueEx(key, "IUM_UPDATES", 0, winreg.REG_SZ, f"http://127.0.0.1:{server.server_port}")
    try:
        check("the task starts Corium again", ready_from_task(version))
        first, before = pids("Corium.exe"), len(log())
        updated = wait(lambda: f"Corium {higher} is ready" in log()[before:], 120)  # it looks 45 seconds after its start
        check("it finds an update and starts itself again", updated, asked or "it never asked the server here: does the task's program see IUM_UPDATES?")
        time.sleep(15)
        check("the new Corium outlives the task's first process", updated and pids("Corium.exe") and not first & pids("Corium.exe"), (first, pids("Corium.exe")))
        print("       the task now:", ask("schtasks", "/Query", "/TN", f"Corium-{sid()}", "/FO", "CSV", "/NH")[1])
        check("the updated Corium quits", quit_corium())
    finally:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "IUM_UPDATES")
        server.shutdown()
        forget_updates()

    # The same kind of task, whose program starts two others and ends
    notepads = pids("notepad.exe")
    inside("Corium", "on", "Tryout", f'--ium-helper "{SCRIPT}" start Tryout')
    note = SCRIPT.with_name("pids.txt")
    note.unlink(missing_ok=True)
    said = run_task("Tryout")
    if wait(lambda: note.exists() and len(note.read_text().split()) == 2, 30):
        parent, child = map(int, note.read_text().split())
        ended = wait(lambda: parent not in pids("Corium.exe"), 20)
        time.sleep(10)
        opened = pids("notepad.exe") - notepads
        check("programs it started outlive it", ended and child in pids("ping.exe") and opened, (ended, child, opened))
        inside("Corium", "off", "Tryout")
        time.sleep(3)
        check("also when the task is taken away", not task("Tryout") and child in pids("ping.exe") and opened <= pids("notepad.exe"), pids("notepad.exe"))
        for pid in (child, *opened):
            ask("taskkill", "/F", "/PID", str(pid))
    else:
        check("programs it started outlive it", False, ("the task's program did not run", said))
        inside("Corium", "off", "Tryout")
    check("the task starts Corium once more", ready_from_task(version))  # the rest runs in a Corium that came from its task


def about_the_account() -> None:
    """A task for one's own sign-in needs no administrator. An administrator's account cannot prove that."""
    admin = bool(ctypes.WinDLL("shell32").IsUserAnAdmin())
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System") as key:
        uac = winreg.QueryValueEx(key, "EnableLUA")[0]
    print(f"This trial runs {'WITH' if admin else 'without'} administrator rights, UAC is {'on' if uac else 'off'}.",
          "It does not show that a normal user may make the task." if admin else "So a normal user may make the task, if it is made below.", flush=True)


def keys_of(text: str) -> list[int]:
    names = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "space": 0x20}
    return [names.get(part) or ord(part.upper()) for part in text.split("+")]


def main() -> int:
    new = next(SETUPS.glob("Corium-*-setup.exe"))
    version = new.name.split("-")[1]
    about_the_account()
    picture("before")

    check("the older Corium installs", install(OLD) == 0)
    check("it is in the start menu", (MENU / "Corium.lnk").exists())
    corium()
    check("it starts", wait(lambda: "is ready" in log(), 40), log().splitlines()[:1])
    time.sleep(6)
    picture("first-start")
    inside("Corium", "on", "Corium", "--wait")
    how = starts("Corium")
    check("the older one starts with Windows", how in ("Run", "task"), how if how == "Run" else f"{how}: already without a Run entry, the move is not tried")

    before = len(log())
    check("the new installer runs over the running one", install(new) == 0)
    check("the new one runs by itself", wait(lambda: f"Corium {version} is ready" in log()[before:], 60))
    time.sleep(4)
    picture("updated")
    sign_in(version)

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
    crashes = [str(f) for f in DATA.glob("*/crash.log") if GONE.sub("", f.read_text(encoding="utf-8", errors="replace")).strip()]
    check("nothing crashed", not crashes, crashes)
    for name in crashes:
        print(f"--- {name}\n" + Path(name).read_text(encoding="utf-8", errors="replace")[:20000], flush=True)

    check("Corium runs and starts with the sign-in", pids("Corium.exe") and starts("Corium") == "task", starts("Corium"))
    for name in (*MODULES, "Corium"):
        remove(name)
    clean = wait(lambda: not starts("Corium") and not pids("Corium.exe"), 20)  # the uninstaller sees to it after the files
    check("removed while it ran, it leaves nothing that starts it", clean, (starts("Corium"), pids("Corium.exe")))
    time.sleep(3)
    picture("removed")
    for name in MODULES:  # without Corium, and removed while it runs
        code = install(next(SETUPS.glob(f"{name}-*-setup.exe")))
        before = len(log(name.lower()))
        subprocess.Popen([str(PROGRAMS / name / f"{name}.exe")])
        check(f"{name} runs on its own", code == 0 and wait(lambda n=name, b=before: "is ready" in log(n.lower())[b:], 40))
        time.sleep(2)
        picture(f"alone-{name.lower()}")
        inside(name, "on", name, "--wait")
        how = starts(name)
        check(f"{name} starts with Windows", how in ("Run", "task"), how)  # Run: its published version is older than the tasks
        remove(name)
    wait(lambda: not any(map(starts, MODULES)), 20)
    left = {name: how for name in ("Corium", *MODULES) if (how := starts(name))}
    check("nothing of it starts with Windows", not left, left)
    shutil.rmtree(SCRIPT.parent, ignore_errors=True)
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
