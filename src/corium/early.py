"""What Corium does before it loads Qt. Importing this starts it, but only in the installed program that is about to show its bar."""

import sys
from pathlib import Path

from iumkit import launch
from iumkit.paths import module_root
from iumkit.store import read_json

from . import ahead, curtain


def wanted() -> bool:
    return not {"--quit", "--register"} & set(sys.argv) and read_json(module_root("corium") / "settings.json", {}).get("bar", True)


if launch.current is not None and wanted():
    curtain.show(module_root("corium"))
    ahead.begin(Path(getattr(sys, "_MEIPASS", "")))
