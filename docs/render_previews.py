"""Export ONLY Qt widgets with explicit demo data. Never capture the desktop."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor, QPainter, QPixmap, QFontDatabase, QFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import main

OUTPUT = ROOT / 'docs/images'
OUTPUT.mkdir(parents=True, exist_ok=True)
app = QApplication.instance() or QApplication([])
fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
for filename in ('segoeui.ttf', 'segoeuib.ttf', 'seguisym.ttf'):
    if (fonts / filename).is_file():
        QFontDatabase.addApplicationFont(str(fonts / filename))
app.setFont(QFont('Segoe UI', 10))


def capture_widget(widget):
    # QWidget.grab renders only our own widget tree. No screen APIs are used.
    pixels = widget.grab()
    canvas = QPixmap(pixels.width()+32, pixels.height()+32)
    canvas.fill(QColor('#17212b'))
    painter = QPainter(canvas)
    painter.drawPixmap(16, 16, pixels)
    painter.end()
    return canvas


with tempfile.TemporaryDirectory() as temp, patch.object(main, 'SETTINGS', Path(temp)/'settings.json'), patch.object(main,'foreground_is_fullscreen',return_value=False):
    window = main.Overlay(start_monitor=False)
    window.settings.update(scale=200, opacity=80, x=16, y=16)
    window.apply_settings()
    window.show()
    frames = []
    # Deliberately synthetic display examples, never a live prompt or local path.
    examples = [('Работает', 'working', 640, 83, (42, 68, 74)),
                ('Думает', 'thinking', 0, 12, (93, 81, 23)),
                ('Запущена', 'ready', 640, 0, (6, 65, 2)),
                ('Выгружена', 'unloaded', 0, 0, (3, 29, 0))]
    for state, filename, outgoing, elapsed, resources in examples:
        servers = [] if state == 'Выгружена' else [dict(
            name='Local 9B', pid=1, created=1, profile_key='demo-model',
            state=state, task=1, incoming=8192, outgoing=outgoing,
            used=8192+outgoing, capacity=24576, agent_task=dict(
                source='OpenCode', identity='demo', started_at=main.time.time()-83,
                finished_at=(main.time.time() if state == 'Запущена' else None)))]
        hardware = dict(zip(('cpu', 'ram', 'gpu'), resources))
        hardware.update(ram_used=16*1024**3, ram_total=32*1024**3,
                        vram_used=3072, vram_total=4096)
        window.refresh(dict(profiles=[], servers=servers, hardware=hardware))
        if filename == 'working':
            taskbar_demo = dict(profiles=[], servers=servers, hardware=hardware)
        window.person.timer.stop()
        window.elapsed_timer.stop()
        for tick in range(24):
            window.person.tick = tick
            window.person.update()
            app.processEvents()
            shot = capture_widget(window)
            if tick == 7:
                shot.save(str(OUTPUT / f'{filename}.png'))
            image = shot.toImage().convertToFormat(__import__('PySide6.QtGui', fromlist=['QImage']).QImage.Format.Format_RGBA8888)
            frames.append(Image.frombytes('RGBA', (image.width(), image.height()), bytes(image.bits())).convert('RGB'))
    frames[0].save(OUTPUT / 'overlay.gif', save_all=True, append_images=frames[1:],
                   duration=125, loop=0, optimize=False)
    with patch('winreg.OpenKey', side_effect=FileNotFoundError):
        window.open_settings()
    app.processEvents()
    capture_widget(window.dialog).save(str(OUTPUT / 'settings.png'))
    window.dialog.accept()
    window.setting_changed('interface','taskbar')
    window.refresh(taskbar_demo)
    app.processEvents()
    capture_widget(window).save(str(OUTPUT / 'taskbar.png'))
    window.close()
print('Exported own widget only; desktop and user files were never captured.')
