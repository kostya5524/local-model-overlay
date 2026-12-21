"""Build the app's native vector-style mascot icon at Windows icon sizes."""
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPainterPath
from PIL import Image

ROOT = Path(__file__).resolve().parent
app = QApplication.instance() or QApplication([])
canvas = QPixmap(512, 512)
canvas.fill(Qt.GlobalColor.transparent)
p = QPainter(canvas)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.scale(8, 8)

def rounded(x, y, w, h, radius, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

# Deliberately simple silhouette: warm face, mint hoodie, laptop terminal.
rounded(1, 1, 62, 62, 15, '#222e39')
rounded(3, 3, 58, 58, 13, '#303f4d')
rounded(18, 10, 28, 27, 10, '#f0d3ad')
rounded(17, 8, 30, 13, 8, '#6e899c')
rounded(18, 16, 5, 10, 2, '#6e899c')
rounded(25, 22, 3, 4, 1.3, '#263541')
rounded(36, 22, 3, 4, 1.3, '#263541')
p.setPen(QPen(QColor('#9b7257'), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
p.drawLine(30, 30, 34, 30)
rounded(12, 34, 40, 20, 10, '#76d6b0')
rounded(11, 37, 42, 21, 4, '#17242f')
rounded(14, 40, 36, 15, 2, '#253846')
p.setPen(QPen(QColor('#8ae6bf'), 2.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
p.drawLine(23, 44, 27, 47)
p.drawLine(27, 47, 23, 50)
p.drawLine(33, 50, 40, 50)
rounded(7, 56, 50, 4, 2, '#9fb9c9')
p.end()
canvas.save(str(ROOT / 'icon.png'))
Image.open(ROOT / 'icon.png').save(ROOT / 'icon.ico', format='ICO',
    sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
