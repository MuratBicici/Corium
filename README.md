# Corium

The centre of the ium family. Corium runs the ium modules you have installed on one shared engine,
so they start once, use one set of colours and live in one tray menu. Part of the ium family.

- Finds the installed ium modules by itself and runs them inside Corium
- A module that is already running on its own is left alone
- Every module can be opened, switched off and set up from Corium's window
- Adds modules from a list and removes them again; each is a small download, not a program of its own
- Keeps itself and the modules it runs up to date
- One place for the look of the whole family: dark, light or like Windows, the wallpaper's colours or your own
- The modules' tray menus move into Corium's tray menu
- A bar along the top of the screen with three capsules; the modules bring their own pieces. Corium brings its button at the start
  (it opens Corium's window), a clock for the middle while no module fills it (Kalendium brings its own), and the open windows, as on the Windows taskbar: a click brings one to the front or puts the front one down.
  Apps can be pinned (the Windows taskbar's pins are taken once at the start) and moved by dragging; an app's windows
  stay together in its place. A right click pins or unpins, opens a new window or closes one.
  Store apps show their windows but cannot be pinned yet
- The modules' pieces can be pulled to another place, also from one side of the bar to the other. Corium's window puts them back
- English and Turkish

Corium is optional: every ium module also runs on its own.

## Installing it

Windows 10 (1809) or later, 64-bit. Download `Corium-<version>-setup.exe` from the latest release and open it; no administrator rights are needed.
The files are not signed, so Windows may say that it does not know the publisher. The portable zip runs from any folder and keeps its data there.

The modules are published one after another. Corium's list shows them all and says which ones are not published yet.

When it starts with Windows, a task in Windows' Task Scheduler opens it at the sign-in itself: programs in the usual list of startup apps are held back for a while.
Loading Qt takes seconds while everything else starts too, so the bar's own picture is there first, without the clock; clicks work as soon as
the bar itself has taken its place. The modules' pieces are pale until their module has started.

## The bar

The bar keeps its strip free from other windows, as the taskbar does. When a program goes full screen, the bar steps behind it.
When a window leans against the bar (maximised, or snapped so its top touches it), the gaps between the capsules fill
with the theme's colour, growing out of the capsules with a light running along the bottom; they empty again when no
window does. The shader comes from the author's earlier strip for YASB (`qml/strip/strip.frag`).

From 15 December to 6 January strings of lights hang from capsule to capsule on the bar and along the top of the windows (`lights.py`,
`qml/Lights.qml`). A switch in the settings takes them down.
It can be switched off in the settings or from the tray menu (`corium --bar` switches it too).
A capsule without pieces folds away. How a module adds a piece is in the iumkit README, under "Bar pieces and hosts".

## Installed modules and updates

A module that is installed with its own installer appears in Corium by itself, also while Corium is running. Corium runs the module's code
from its pack, on its own engine; the module's program is not started.

Once a day Corium looks on GitHub for new versions of itself and of its modules. It changes a module over while that module's window is closed,
and starts itself again when no window is open. In the settings this can be turned into a question (a card from Nuntium, or a message from the tray icon) or
switched off. When a new version does not start, the one before it runs again. A module that runs on its own looks after itself.

### Somebody who had modules before Corium

On its first start Corium takes in the modules that are installed already, also those running on their own at that moment, and starts with Windows in their
place. Their own programs are then only taking room: Corium offers to remove them (it keeps the module's code and runs the module's own uninstaller). Notes and
settings stay where they are. Reached from a module's card, Corium starts without its bar and only offers it.

A module that belongs to Corium goes with Corium when Corium is uninstalled. Its settings stay on the computer.

## Opening it

Click the tray icon, or Corium's button at the start of the bar. Esc or a click outside closes the window; Corium goes on.
Quit, in the window or in the tray menu, ends Corium with its bar and the modules it runs.

`corium --show`, `--settings`, `--bar` (bar on or off), `--wait` (start in the background), `--quit`

The command lines of the modules keep working while Corium runs them: `tapetium --show` opens Tapetium inside Corium.

## Privacy

Besides looking for updates, a plain download that sends nothing about you, Corium does not use the internet. Its settings stay in `%LOCALAPPDATA%\ium`.

## Known limits

- A module that needs a newer engine than Corium's runs in Corium only after Corium has been updated
- The bar is on the main screen only
- If Corium is stopped by force, Windows may keep the bar's strip empty until Corium starts again or Explorer restarts
- The installer is not signed, so Windows may show a warning

## Development

    pip install -e ../iumkit -e .[dev]
    python -m corium
    pytest
    pyinstaller packaging/corium.spec

MIT licence, see [LICENSE](LICENSE). Qt is used under the LGPLv3, see [THIRD_PARTY.md](THIRD_PARTY.md).
