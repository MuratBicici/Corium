"""python tools/make_icon.py   ->   src/corium/icon.png and packaging/corium.ico"""

import math
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen

HERE = Path(__file__).resolve().parent.parent


def gradient(x1, y1, x2, y2, first, last):
    g = QLinearGradient(x1, y1, x2, y2)
    g.setColorAt(0, QColor(first))
    g.setColorAt(1, QColor(last))
    return g


def draw(size: int) -> QImage:
    """A core with an orbit around it, and three modules on the orbit."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256, size / 256)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient(0, 0, 256, 256, "#2a2f52", "#12141f"))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 58, 58)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 40), 12))
    p.drawEllipse(QPointF(128, 128), 78, 78)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient(88, 88, 168, 168, "#949edb", "#ba94db"))
    p.drawEllipse(QPointF(128, 128), 42, 42)
    for angle, first, last in ((-90, "#c9b2ee", "#949edb"), (30, "#949edb", "#ba94db"), (150, "#ba94db", "#f4c6d7")):
        x, y = 128 + 78 * math.cos(math.radians(angle)), 128 + 78 * math.sin(math.radians(angle))
        p.setBrush(gradient(x - 22, y - 22, x + 22, y + 22, first, last))
        p.drawEllipse(QPointF(x, y), 22, 22)
    p.end()
    return image


def png(size: int) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    draw(size).save(buffer, "PNG")
    return bytes(buffer.data().data())


app = QGuiApplication(sys.argv)
draw(256).save(str(HERE / "src" / "corium" / "icon.png"))
sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
pictures = [png(size) for size in sizes]
header, offset = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for size, data in zip(sizes, pictures, strict=True):
    header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
(HERE / "packaging" / "corium.ico").write_bytes(header + b"".join(pictures))
