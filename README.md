# Corium

The centre of the ium family. Corium runs the ium modules you have installed on one shared engine,
so they start once, use one set of colours and live in one tray menu. Part of the ium family.

- Finds the installed ium modules by itself and runs them inside Corium
- A module that is already running on its own is left alone
- Every module can be switched off in Corium's window
- The modules' tray menus move into Corium's tray menu
- A bar along the top of the screen with three capsules; the modules bring their own pieces. Corium brings its button at the start
  (it opens Corium's window), a clock for the middle while no module fills it (Kalendium brings its own), and the open windows, as on the Windows taskbar: a click brings one to the front or puts the front one down.
  Apps can be pinned (the Windows taskbar's pins are taken once at the start) and moved by dragging; an app's windows
  stay together in its place. A right click pins or unpins, opens a new window or closes one.
  Store apps show their windows but cannot be pinned yet
- English and Turkish

Corium is optional: every ium module also runs on its own.

## The bar

The bar keeps its strip free from other windows, as the taskbar does. When a program goes full screen, the bar steps behind it.
When a window leans against the bar (maximised, or snapped so its top touches it), the gaps between the capsules fill
with the theme's colour, growing out of the capsules with a light running along the bottom; they empty again when no
window does. The shader comes from the author's earlier strip for YASB (`qml/strip/strip.frag`).
It can be switched off in the settings or from the tray menu (`corium --bar` switches it too).
A capsule without pieces folds away. How a module adds a piece is in the iumkit README, under "Bar pieces and hosts".

## Opening it

Click the tray icon. Esc or a click outside closes the window.

`corium --show`, `--settings`, `--bar` (bar on or off), `--wait` (start in the background), `--quit`

The command lines of the modules keep working while Corium runs them: `tapetium --show` opens Tapetium inside Corium.

## Privacy

Corium does not use the internet. Its settings stay in `%LOCALAPPDATA%\ium`.

## Known limits

- For now Corium can only run modules that are installed in the same Python as Corium itself, as in development.
  The installed versions of the modules keep running on their own
- The bar is on the main screen only
- If Corium is stopped by force, Windows may keep the bar's strip empty until Corium starts again or Explorer restarts
- The installer is not signed, so Windows may show a warning

## Development

    pip install -e ../iumkit -e .[dev]
    python -m corium
    pytest
    pyinstaller packaging/corium.spec

MIT licence, see [LICENSE](LICENSE). Qt is used under the LGPLv3, see [THIRD_PARTY.md](THIRD_PARTY.md).
