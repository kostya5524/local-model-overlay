"""Tiny native pixel character; poses follow telemetry, no image downloads."""
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


class MiniPerson(QWidget):
    COLORS = dict(skin='#f1d5ad', hair='#536e83', shirt='#76d6b0', trousers='#a0b8ce',
                  desk='#b6c4cf', screen='#79cce0', dark='#263540', light='#eef4f7',
                  thought='#f1bd68')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = 'Обнаружение…'
        self.tick = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.timer = QTimer(self)
        self.timer.setInterval(125)
        self.timer.timeout.connect(self.advance)

    def set_state(self, state):
        if self.state != state:
            self.state = state
            self.tick = 0
            self.update()

    def advance(self):
        self.tick = (self.tick + 1) % 240
        self.update()

    def showEvent(self, event):
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.scale(self.width()/32, self.height()/40)

        def box(x, y, w, h, color):
            p.fillRect(QRectF(x, y, w, h), QColor(self.COLORS.get(color, color)))

        def head(x, y, sleeping=False):
            box(x, y, 9, 9, 'skin')
            box(x-1, y-1, 10, 3, 'hair')
            box(x-1, y+1, 2, 5, 'hair')
            blink = self.tick % 39 in (36, 37)
            box(x+4, y+4, 3 if sleeping or blink else 1, 1, 'dark')
            if not sleeping and not blink:
                box(x+7, y+4, 1, 1, 'dark')
            box(x+6, y+7, 2, 1, 'dark')

        working = self.state == 'Работает'
        thinking = self.state == 'Думает'
        sleeping = self.state in ('Выгружена', 'Нет связи', 'Ошибка')
        loading = self.state in ('Загружается', 'Запускается…', 'Обнаружение…', 'Выгрузка…')
        if working:
            bob = int(self.tick % 8 == 0)
            head(4, 7+bob)
            box(4, 16+bob, 8, 11, 'shirt')
            # Alternating hands visibly type on a little laptop keyboard.
            box(11, 19, 4, 3, 'shirt')
            box(14, 20-(self.tick % 2), 4, 2, 'skin')
            box(11, 23, 5, 2, 'shirt')
            box(16, 22+(self.tick % 2), 3, 2, 'skin')
            box(11, 25, 19, 2, 'desk')
            box(26, 27, 2, 10, 'desk')
            box(19, 14, 10, 10, 'dark')
            box(20, 15, 8, 7, 'screen')
            box(21, 17, 3+(self.tick % 4), 1, 'light')
            box(21, 19, 5, 1, 'light')
            box(16, 24, 13, 1, 'screen')
            box(5, 27, 10, 3, 'trousers')
            box(12, 29, 3, 7, 'trousers')
            box(12, 36, 6, 2, 'dark')
            box(2, 28, 9, 2, 'desk')
            box(3, 30, 2, 8, 'desk')
        elif thinking:
            sway = int(self.tick % 16 >= 8)
            head(8+sway, 10)
            box(8, 19, 8, 10, 'shirt')
            box(6, 20, 3, 8, 'shirt')
            box(7, 27, 4, 2, 'skin')
            box(16, 20, 3, 5, 'shirt')
            box(18, 17, 2, 6, 'skin')
            box(16, 16, 3, 2, 'skin')
            box(8, 29, 3, 8, 'trousers')
            box(13, 29, 3, 8, 'trousers')
            box(7, 37, 5, 2, 'dark')
            box(13, 37, 5, 2, 'dark')
            # A three-step thought bubble; dots cycle instead of a static badge.
            box(20, 10, 2, 2, 'thought')
            box(22, 6, 2, 2, 'thought')
            for i in range(1 + (self.tick//3) % 3):
                box(21+i*4, 2, 2, 2, 'thought')
        elif sleeping:
            head(8, 18 + int(self.tick % 24 >= 12), True)
            box(8, 28, 11, 5, 'shirt')
            box(6, 33, 16, 3, 'trousers')
            box(4, 36, 21, 2, 'desk')
            y = 9-(self.tick//6) % 5
            # Pixel Z floating up while the model is unloaded.
            box(22, y, 5, 1, 'light')
            box(25, y+1, 1, 1, 'light')
            box(24, y+2, 1, 1, 'light')
            box(23, y+3, 1, 1, 'light')
            box(22, y+4, 5, 1, 'light')
        else:
            bob = int(self.tick % 20 >= 10)
            head(10, 9+bob)
            box(10, 18+bob, 8, 10, 'shirt')
            box(7, 19+bob, 3, 9, 'shirt')
            box(18, 19+bob, 3, 9, 'shirt')
            box(7, 28+bob, 3, 2, 'skin')
            box(18, 28+bob, 3, 2, 'skin')
            box(10, 28+bob, 3, 8, 'trousers')
            box(15, 28+bob, 3, 8, 'trousers')
            box(9, 37, 5, 2, 'dark')
            box(15, 37, 5, 2, 'dark')
            if loading:
                for i in range(3):
                    box(9+i*5, 3, 2, 2, 'thought' if i == (self.tick//3) % 3 else 'hair')
        p.end()
