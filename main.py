"""Hallmark · component: desktop overlay · modern-minimal · graphite/mint
pre-emit critique: P4 H5 E4 S5 R5 V4. Native Qt UI, no browser wrapper.
"""
from __future__ import annotations
import json
import logging
import queue
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QMenu, QDialog, QSlider, QSpinBox, QFormLayout, QCheckBox,
    QSystemTrayIcon, QMessageBox, QSizePolicy)
import backend
from character import MiniPerson
from work_timer import WorkTimer

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / 'settings.json'
TOKENS = dict(surface='#303b46', ink='#f2f4f6', muted='#c0c8d0', accent='#70dcb0',
              busy='#f1bd68', error='#f29d9d', line='#62707c', hover='#4a5865')
logging.basicConfig(filename=str(ROOT / 'overlay.log'), level=logging.INFO,
                    format='%(asctime)s %(levelname)s %(message)s')


class Signals(QObject):
    update = Signal(dict)
    completed = Signal(str)
    failed = Signal(str)


class Monitor(threading.Thread):
    def __init__(self, signals):
        super().__init__(daemon=True)
        self.signals = signals
        self.actions = queue.Queue()
        self.halt = threading.Event()

    def run(self):
        while not self.halt.is_set():
            try:
                action, data = self.actions.get_nowait()
            except queue.Empty:
                action = None
            if action:
                try:
                    if action == 'stop':
                        backend.stop_server(data)
                    elif action == 'switch':
                        backend.switch_model(*data)
                    self.signals.completed.emit(action)
                except Exception as exc:
                    logging.exception('Model action failed')
                    self.signals.failed.emit(str(exc))
            try:
                self.signals.update.emit(backend.snapshot())
            except Exception as exc:
                logging.exception('Discovery failed')
                self.signals.update.emit(dict(error=str(exc)))
            self.halt.wait(1.2)


def number(value):
    return '—' if value is None else f'{value:,}'.replace(',', ' ')


def load_color(value):
    if value is None:
        return TOKENS['muted']
    stops = [(0, '#70dcb0'), (50, '#e9d36d'), (75, '#ee974f'), (100, '#b52c48')]
    value = max(0, min(100, float(value)))
    for (low, a), (high, b) in zip(stops, stops[1:]):
        if value <= high:
            start, end = QColor(a), QColor(b)
            t = (value-low)/(high-low)
            return QColor(*(round(x+(y-x)*t) for x, y in zip(start.getRgb()[:3], end.getRgb()[:3]))).name()
    return stops[-1][1]


class Overlay(QWidget):
    def __init__(self, start_monitor=True):
        super().__init__()
        self.settings = dict(scale=100, opacity=60, x=16, y=16)
        try:
            self.settings.update(json.loads(SETTINGS.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
        self.data = dict(profiles=[], servers=[])
        self.current = None
        self.pending = False
        self.last_request = {}
        self.drag_start = None
        self.dialog = None
        self.work_timer = WorkTimer(self.settings.get('work_session'))
        self.state_text = ''
        self.setWindowTitle('Локальные модели')
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.frame = QWidget(self)
        self.frame.setObjectName('panel')
        self.person = MiniPerson(self.frame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.frame)
        self.layout = QVBoxLayout(self.frame)
        self.top = QHBoxLayout()
        self.name = QPushButton('Поиск моделей  ▾')
        self.name.setObjectName('model')
        self.name.setMinimumWidth(0)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name.setToolTip('Выбрать и запустить модель. Новая модель заменит текущую.')
        self.name.clicked.connect(self.model_menu)
        self.status = QLabel('Обнаружение…')
        self.stop = QPushButton('■')
        self.stop.setToolTip('Остановить сервер и выгрузить модель из оперативной и видеопамяти')
        self.stop.clicked.connect(self.stop_model)
        self.settings_button = QPushButton('⚙')
        self.settings_button.setToolTip('Масштаб, прозрачность и положение')
        self.settings_button.clicked.connect(self.open_settings)
        self.top.addWidget(self.name, 1)
        self.top.addSpacing(0)
        self.top.addWidget(self.stop)
        self.top.addWidget(self.settings_button)
        self.layout.addLayout(self.top)
        self.layout.addWidget(self.status)
        self.context = QLabel('К ≈— / —')
        self.context.setToolTip('Контекст: вход + генерация / лимит слота.\n'
                                'При сдвиге контекста это оценка, не точная занятость KV-кэша.')
        self.layout.addWidget(self.context)
        self.stats = QLabel('Вх —  ·  Вых —')
        self.stats.setToolTip('Токены текущего или последнего наблюдавшегося запроса.\n'
            'Принято: полный входной промпт, включая кэш. Выдано: сгенерированные токены.\n'
            'Контекст: вход + генерация / лимит слота; при сдвиге контекста это оценка, не точная занятость KV-кэша.\n'
            'Параллельные запросы: показан один активный слот.')
        self.layout.addWidget(self.stats)
        self.hardware = QLabel('ЦП —  RAM —  GPU —')
        self.hardware.setTextFormat(Qt.TextFormat.RichText)
        self.layout.addWidget(self.hardware)
        self.signals = Signals()
        self.signals.update.connect(self.refresh)
        self.signals.completed.connect(self.action_done)
        self.signals.failed.connect(self.action_failed)
        self.monitor = Monitor(self.signals)
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self.update_elapsed)
        self.elapsed_timer.start()
        self.tray = self.create_tray()
        self.apply_settings()
        self.move(int(self.settings['x']), int(self.settings['y']))
        self.clamp_position()
        if start_monitor:
            self.monitor.start()

    def create_tray(self):
        icon = QIcon(str(ROOT / 'icon.ico'))
        self.setWindowIcon(icon)
        tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        menu.addAction('Показать виджет', self.reveal)
        menu.addAction('Скрыть виджет', self.hide)
        menu.addAction('Настройки', self.open_settings)
        menu.addAction('Сбросить общий таймер', self.reset_work_timer)
        menu.addSeparator()
        menu.addAction('Закрыть виджет', self.close)
        tray.setContextMenu(menu)
        tray.setToolTip('Локальные модели')
        tray.activated.connect(lambda reason: self.reveal() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.show()
        return tray

    def reveal(self):
        self.clamp_position()
        self.show()
        self.raise_()

    def apply_settings(self):
        scale = max(50, min(300, int(self.settings.get('scale', 100))))
        self.settings['scale'] = scale
        self.settings['opacity'] = max(30, min(100, int(self.settings.get('opacity', 60))))
        s = scale / 100
        self.setWindowOpacity(1.0)
        surface = QColor(TOKENS['surface'])
        translucent_surface = f'rgba({surface.red()}, {surface.green()}, {surface.blue()}, {round(self.settings["opacity"]*2.55)})'
        self.layout.setContentsMargins(round(7*s), round(5*s), round(7*s), round(6*s))
        self.layout.setSpacing(round(2*s))
        self.top.setSpacing(round(2*s))
        self.top.itemAt(1).spacerItem().changeSize(0, 0)
        self.setStyleSheet('''
            QWidget#panel { background: %(surface)s; border: 1px solid %(line)s; border-radius: %(radius)spx; }
            QLabel { color: %(ink)s; font-family: "Segoe UI"; font-size: %(font)spx; border: none; }
            QPushButton { color: %(ink)s; font-family: "Segoe UI"; font-size: %(font)spx;
                border: none; border-radius: 3px; background: transparent; padding: %(pad)spx; }
            QPushButton:hover { background: %(hover)s; }
            QPushButton:pressed { background: %(line)s; }
            QPushButton:focus { border: 1px solid %(accent)s; }
            QPushButton:disabled { color: %(muted)s; }
            QPushButton#model { text-align: left; font-weight: 600; }
        ''' % dict(TOKENS, surface=translucent_surface, radius=round(6*s), font=max(7, round(11*s)), pad=max(1, round(s))))
        self.stats.setStyleSheet(f'color: {TOKENS["muted"]}; font-size: {max(7, round(10*s))}px;')
        self.context.setStyleSheet(f'color: {TOKENS["muted"]}; font-size: {max(7, round(10*s))}px;')
        self.hardware.setStyleSheet(f'color: {TOKENS["muted"]}; font-size: {max(6, round(9*s))}px;')
        for button in (self.stop, self.settings_button):
            button.setFixedSize(round(18*s), round(20*s))
        screen = self.screen().availableGeometry()
        self.setFixedWidth(min(round(164*s), screen.width()))
        self.layout.activate()
        self.setFixedHeight(self.layout.sizeHint().height())
        # The character occupies the lower-right area, below the control buttons.
        person_left = self.width()-round(46*s)
        hardware_height = self.hardware.sizeHint().height() + self.layout.spacing()
        self.person.setGeometry(person_left, self.height()-round(46*s)-hardware_height, round(40*s), round(44*s))
        for label in (self.status, self.context, self.stats):
            label.setFixedWidth(person_left-self.layout.contentsMargins().left()-round(2*s))
        self.person.raise_()
        self.clamp_position()

    def clamp_position(self):
        area = self.screen().availableGeometry()
        self.move(max(area.left(), min(self.x(), area.right()-self.width()+1)),
                  max(area.top(), min(self.y(), area.bottom()-self.height()+1)))

    def save(self):
        self.settings.update(x=self.x(), y=self.y())
        self.settings['work_session'] = self.work_timer.dump()
        temp = SETTINGS.with_suffix('.tmp')
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(SETTINGS)

    def refresh(self, data):
        hw = data.get('hardware', {})
        percent = lambda value: '—' if value is None else f'{value:.0f}%'
        pieces = []
        for label, key in [('ЦП', 'cpu'), ('RAM', 'ram'), ('GPU', 'gpu')]:
            value = hw.get(key)
            pieces.append(f'{label} <span style="color:{load_color(value)};font-weight:600">{percent(value)}</span>')
        self.hardware.setText('&nbsp; '.join(pieces))
        gib = 1024**3
        details = 'Загрузка всего ПК, включая другие приложения.\n'
        if hw.get('ram_total'):
            details += f'RAM: {hw["ram_used"]/gib:.1f} / {hw["ram_total"]/gib:.1f} ГБ\n'
        if hw.get('vram_total'):
            details += f'Видеопамять: {hw["vram_used"]/1024:.1f} / {hw["vram_total"]/1024:.1f} ГБ ({100*hw["vram_used"]/hw["vram_total"]:.0f}%)'
        else:
            details += 'Показатели видеокарты недоступны.'
        self.hardware.setToolTip(details)
        if data.get('error'):
            self.state_text = 'Нет связи'
            self.person.set_state('Нет связи')
            self.status.setText('● Нет связи')
            self.status.setToolTip(data['error'])
            self.context.setText('К ≈— / —')
            self.stats.setText('Вх —  ·  Вых —')
            self.name.setEnabled(False)
            self.stop.setEnabled(False)
            return
        self.data = data
        servers = data['servers']
        active = [p for p in servers if p['state'] in ('Работает', 'Думает')]
        self.current = (active or servers or [None])[0]
        p = self.current
        if p:
            self.name.setText(p['name'] + '  ▾')
            cache_key = (p['pid'], p['created'])
            if p.get('task', -1) >= 0 and p.get('incoming') is not None:
                self.last_request[cache_key] = p
            stats = p if p.get('task', -1) >= 0 else self.last_request.get(cache_key, p)
            self.context.setText(f'К ≈{number(stats.get("used"))} / {number(p.get("capacity"))}')
            self.stats.setText(f'Вх {number(stats.get("incoming"))}  ·  Вых {number(stats.get("outgoing"))}')
            self.tray.setToolTip(f'{p["name"]} · {p["state"]}')
            self.status.setToolTip('Думает: обработка входного контекста. Работает: генерация токенов.\n'
                                   'Таймер: общее время работы, включая паузы между запросами.\n'
                                   'Сохраняется при перезапуске виджета. Сброс — через ПКМ.\n'
                                   'Границы задания агента сервер не сообщает.\n'
                                   + p.get('error', ''))
        else:
            self.name.setText('Модель  ▾')
            self.context.setText('К ≈— / —')
            self.stats.setText('Вх —  ·  Вых —')
            self.tray.setToolTip('Локальные модели · выгружены')
        if not self.pending:
            state = p['state'] if p else 'Выгружена'
            self.state_text = state
            previous = self.work_timer.dump()
            self.work_timer.observe(p)
            if previous != self.work_timer.dump():
                self.save()
            self.status.setText('● ' + state)
            self.update_elapsed()
            self.person.set_state(state)
            color = TOKENS['busy'] if state == 'Думает' else TOKENS['accent'] if p else TOKENS['muted']
            self.status.setStyleSheet(f'color: {color};')
        self.stop.setEnabled(bool(p) and not self.pending)
        self.name.setEnabled(not self.pending)

    def update_elapsed(self):
        if self.pending or self.state_text == 'Нет связи':
            return
        seconds = self.work_timer.seconds()
        if seconds is None:
            return
        minutes, seconds = divmod(seconds, 60)
        if minutes >= 60:
            hours, minutes = divmod(minutes, 60)
            elapsed = f'{hours}:{minutes:02}:{seconds:02}'
        else:
            elapsed = f'{minutes}:{seconds:02}'
        self.status.setText(f'● {self.state_text} · {elapsed}')

    def reset_work_timer(self):
        self.work_timer.reset()
        self.work_timer.observe(self.current)
        self.save()
        self.status.setText('● ' + self.state_text)
        self.update_elapsed()

    def model_menu(self):
        menu = QMenu(self)
        for profile in self.data['profiles']:
            running = any(p['profile_key'] == profile['key'] for p in self.data['servers'])
            action = menu.addAction(('● ' if running else '○ ') + profile['name'])
            action.setToolTip(profile['model'])
            action.triggered.connect(lambda checked=False, p=profile: self.select_model(p))
        if not self.data['profiles']:
            menu.addAction('Модели не найдены').setEnabled(False)
        menu.addSeparator()
        menu.addAction('Открыть папку моделей', lambda: __import__('os').startfile(str(backend.MODELS)))
        menu.exec(self.name.mapToGlobal(self.name.rect().bottomLeft()))

    def select_model(self, profile):
        if any(s['profile_key'] == profile['key'] for s in self.data['servers']):
            return
        if self.data['servers']:
            busy = any(s['state'] in ('Работает', 'Думает') for s in self.data['servers'])
            message = ('Текущий запрос будет прерван. ' if busy else '')
            message += f'Выгрузить запущенные модели и загрузить {profile["name"]}?'
            if QMessageBox.question(self, 'Сменить модель', message) != QMessageBox.StandardButton.Yes:
                return
        self.pending_action('Запускается…', 'switch', (profile, list(self.data['servers'])))

    def stop_model(self):
        if not self.current:
            return
        if self.current['state'] in ('Работает', 'Думает'):
            if QMessageBox.question(self, 'Выгрузить модель', 'Прервать текущий запрос и выгрузить модель?') != QMessageBox.StandardButton.Yes:
                return
        self.pending_action('Выгрузка…', 'stop', dict(self.current))

    def pending_action(self, label, action, data):
        self.pending = True
        self.person.set_state(label)
        self.status.setText(label)
        self.name.setEnabled(False)
        self.stop.setEnabled(False)
        self.monitor.actions.put((action, data))

    def action_done(self, action):
        self.pending = False
        if action == 'switch':
            self.status.setText('Загружается…')
            # Keep a bounded startup watch; script errors are surfaced rather than hidden.
            QTimer.singleShot(8000, self.check_startup)

    def check_startup(self):
        if not self.data['servers']:
            self.action_failed(f'Сервер не запустился. Подробности: {ROOT / "launcher.log"}')

    def action_failed(self, error):
        self.pending = False
        self.person.set_state('Ошибка')
        self.status.setText('● Ошибка')
        QMessageBox.warning(self, 'Локальные модели', error)

    def open_settings(self):
        if self.dialog:
            self.dialog.raise_()
            return
        dlg = QDialog(self)
        self.dialog = dlg
        dlg.setWindowTitle('Настройки виджета')
        dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        dlg.setStyleSheet('QWidget { background: #303b46; color: #f2f4f6; font: 10pt "Segoe UI"; }'
                          'QPushButton, QSpinBox { background: #4a5865; padding: 5px; }')
        form = QFormLayout(dlg)
        for label, key, low, high in [('Масштаб, %', 'scale', 50, 300), ('Непрозрачность фона, %', 'opacity', 30, 100)]:
            row = QHBoxLayout()
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(low, high)
            spin = QSpinBox()
            spin.setRange(low, high)
            slider.setValue(self.settings[key])
            spin.setValue(self.settings[key])
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda value, k=key: self.setting_changed(k, value))
            row.addWidget(slider)
            row.addWidget(spin)
            form.addRow(label, row)
        help_label = QLabel('Ctrl + колесо — масштаб. Перетаскивай за строку счётчиков.\n'
                            'Кнопка ■ выгружает модель. Закрытие виджета оставляет сервер работать.')
        form.addRow(help_label)
        reset = QPushButton('Вернуть в левый верхний угол')
        reset.clicked.connect(self.reset_position)
        form.addRow(reset)
        auto = QCheckBox('Запускать виджет при входе в Windows')
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
                winreg.QueryValueEx(key, 'LocalModelOverlay')
                auto.setChecked(True)
        except FileNotFoundError:
            pass
        auto.toggled.connect(self.autostart)
        form.addRow(auto)
        close = QPushButton('Готово')
        close.clicked.connect(dlg.accept)
        form.addRow(close)
        dlg.finished.connect(self.settings_closed)
        dlg.resize(460, 240)
        dlg.show()

    def settings_closed(self):
        self.save()
        self.dialog = None

    def setting_changed(self, key, value):
        self.settings[key] = value
        self.apply_settings()
        self.save()

    def reset_position(self):
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.left()+16, area.top()+16)
        self.save()

    def autostart(self, enabled):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Run', 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                pythonw = Path(sys.executable).with_name('pythonw.exe')
                winreg.SetValueEx(key, 'LocalModelOverlay', 0, winreg.REG_SZ, f'"{pythonw}" "{ROOT / "main.py"}"')
            else:
                try:
                    winreg.DeleteValue(key, 'LocalModelOverlay')
                except FileNotFoundError:
                    pass

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_start)

    def mouseReleaseEvent(self, event):
        self.drag_start = None
        self.clamp_position()
        self.save()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.setting_changed('scale', max(50, min(300, self.settings['scale'] + (5 if event.angleDelta().y() > 0 else -5))))

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction('Настройки', self.open_settings)
        menu.addAction('Сбросить общий таймер', self.reset_work_timer)
        menu.addAction('Скрыть в трей', self.hide)
        menu.addAction('Закрыть виджет', self.close)
        menu.exec(event.globalPos())

    def closeEvent(self, event):
        self.save()
        self.monitor.halt.set()
        self.tray.hide()
        QApplication.instance().quit()


def main():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('LocalModels.Overlay')
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ROOT / 'icon.ico')))
    app.setQuitOnLastWindowClosed(False)
    socket = QLocalSocket()
    socket.connectToServer('LocalModelOverlay.v1')
    if socket.waitForConnected(400):
        socket.write(b'show')
        socket.waitForBytesWritten(400)
        return
    server = QLocalServer()
    QLocalServer.removeServer('LocalModelOverlay.v1')
    server.listen('LocalModelOverlay.v1')
    window = Overlay()
    def show_existing():
        connection = server.nextPendingConnection()
        if connection:
            connection.disconnectFromServer()
            connection.deleteLater()
        window.reveal()
    server.newConnection.connect(show_existing)
    window.show()
    if '--screenshot' in sys.argv:
        QTimer.singleShot(4500, lambda: window.grab().save(str(ROOT / 'preview.png')))
    sys.exit(app.exec())


if __name__ == '__main__':
    try:
        main()
    except Exception:
        logging.exception('Fatal error')
        raise
