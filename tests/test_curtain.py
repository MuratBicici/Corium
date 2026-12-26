import os
import struct
import subprocess
import sys

import pytest

from corium import ahead, curtain

SCREEN = (2560, 1600)


def test_the_picture_comes_back_as_it_was(tmp_path):
    pixels = os.urandom(6 * 3 * 4)
    curtain.write(tmp_path / "p", 6, 3, SCREEN, pixels)
    assert curtain.read(tmp_path / "p", SCREEN) == (6, 3, pixels)
    assert curtain.read(tmp_path / "p", (1920, 1080)) is None  # another screen
    assert [f.name for f in tmp_path.iterdir()] == ["p"]


@pytest.mark.parametrize("spoil", [lambda d: b"", lambda d: d[:10], lambda d: d[:-4], lambda d: b"nope" + d[4:], lambda d: d[:24] + b"\0" * 40,
                                   lambda d: struct.pack("<4s4i", b"iumB", 2560, 401, *SCREEN) + d[20:]])
def test_a_spoiled_picture_is_no_picture(tmp_path, spoil):
    file = tmp_path / "p"
    curtain.write(file, 60, 30, SCREEN, os.urandom(60 * 30 * 4))
    file.write_bytes(spoil(file.read_bytes()))
    assert curtain.read(file, SCREEN) is None
    assert curtain.read(tmp_path / "none", SCREEN) is None


def test_a_picture_without_its_size_is_not_kept(tmp_path):
    with pytest.raises(ValueError):
        curtain.write(tmp_path / "p", 6, 3, SCREEN, b"1234")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_a_running_corium_is_noticed(tmp_path):
    from PySide6.QtCore import QLockFile
    file = tmp_path / "running.lock"
    assert not curtain.taken(file)
    lock = QLockFile(str(file))
    assert lock.tryLock(0)
    assert curtain.taken(file)
    lock.unlock()
    file.write_text("left behind by a computer that was switched off")
    assert not curtain.taken(file)


def test_the_libraries_of_the_bar_come_first(tmp_path):
    for name, size in (("big.dll", 900), ("small.pyd", 10), ("Qt6Quick.dll", 500), ("Qt6Gui.dll", 700), ("api-ms-win-x.dll", 1), ("note.txt", 1)):
        (tmp_path / name).write_bytes(b"x" * size)
    assert [f.name for f in ahead.order(list(tmp_path.iterdir()))] == ["Qt6Gui.dll", "Qt6Quick.dll", "small.pyd", "big.dll"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_a_library_is_fetched_and_let_go(tmp_path):
    import _ctypes
    import shutil
    copy, no = tmp_path / "copy.pyd", tmp_path / "no.dll"
    shutil.copy(_ctypes.__file__, copy)
    no.write_text("not a library")
    calls = ahead._calls()
    assert ahead.fetch(calls, copy) and not ahead.fetch(calls, no) and not ahead.fetch(calls, tmp_path / "none.dll")
    for thread in ahead.begin(tmp_path):
        thread.join(10)
        assert not thread.is_alive()
    copy.unlink()  # nothing holds it any more


def test_nothing_is_started_from_source():
    code = "import sys; import corium.early; from corium import curtain; import threading; print(curtain._shown, threading.active_count(), 'PySide6.QtGui' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split() == ["None", "1", "False"]
