import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import psutil
import backend
from PySide6.QtWidgets import QApplication
import main


class BackendTests(unittest.TestCase):
    def test_loading_and_generation(self):
        slot = dict(id_task=21, is_processing=True, n_ctx=24576, n_prompt_tokens=1000,
                    next_token=[dict(n_decoded=0)])
        self.assertEqual(backend.summarize([slot])['state'], 'Думает')
        slot['next_token'][0]['n_decoded'] = 37
        result = backend.summarize([slot])
        self.assertEqual((result['state'], result['used']), ('Работает', 1037))
        slot['is_processing'] = False
        self.assertEqual(backend.summarize([slot])['state'], 'Запущена')

    def test_missing_counts_remain_unknown(self):
        result = backend.summarize([dict(is_processing=False)], 8192)
        self.assertIsNone(result['used'])
        self.assertIsNone(result['incoming'])
        self.assertEqual(result['capacity'], 8192)

    def test_discovery_shards_and_adapters(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ['model-00001-of-00002.gguf', 'model-00002-of-00002.gguf',
                         'model-repair-LoRA.gguf', 'mmproj.gguf']:
                (root / name).touch()
            profiles = backend.discover_profiles(root, root)
            self.assertEqual(len(profiles), 1)
            self.assertIn('00001', profiles[0].model)

    def test_stop_rejects_reused_pid(self):
        proc = Mock()
        proc.name.return_value = 'llama-server.exe'
        proc.create_time.return_value = 101
        with patch.object(backend.psutil, 'Process', return_value=proc):
            with self.assertRaises(RuntimeError):
                backend.stop_server(dict(pid=12, created=100))
        proc.terminate.assert_not_called()

    def test_switch_stops_before_launch(self):
        server = dict(pid=12, created=100)
        calls = []
        with patch.object(backend, 'processes', side_effect=[[server], []]), \
             patch.object(backend, 'stop_server', side_effect=lambda p: calls.append('stop')), \
             patch.object(backend, 'launch_profile', side_effect=lambda p: calls.append('launch')):
            backend.switch_model({}, [server])
        self.assertEqual(calls, ['stop', 'launch'])

    def test_switch_rejects_unexpected_new_server(self):
        with patch.object(backend, 'processes', return_value=[dict(pid=12, created=100)]), \
             patch.object(backend, 'launch_profile') as launch:
            with self.assertRaises(RuntimeError):
                backend.switch_model({}, [])
            launch.assert_not_called()

    def test_successful_stop_waits_for_memory_owner_exit(self):
        proc = Mock()
        proc.name.return_value = 'llama-server.exe'
        proc.create_time.return_value = 100
        with patch.object(backend.psutil, 'Process', return_value=proc):
            backend.stop_server(dict(pid=12, created=100))
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=20)


class WorkTimerTests(unittest.TestCase):
    def test_multiple_requests_idle_and_restart_keep_elapsed(self):
        from work_timer import WorkTimer
        server = dict(pid=42, created=10, state='Думает', task=1)
        with patch('work_timer.time.time', return_value=1000) as wall, patch('work_timer.time.monotonic', return_value=100) as mono:
            timer = WorkTimer()
            timer.observe(server)
            mono.return_value = 3700
            timer.observe(dict(server, state='Запущена', task=-1))
            self.assertEqual(timer.seconds(), 3600)
            timer.observe(dict(server, state='Работает', task=99))
            self.assertEqual(timer.seconds(), 3600)
            saved = timer.dump()
            wall.return_value = 4700
            mono.return_value = 50
            restored = WorkTimer(saved)
            restored.observe(dict(server, state='Работает', task=100))
            self.assertEqual(restored.seconds(), 3700)
            restored.reset()
            restored.observe(server)
            self.assertEqual(restored.seconds(), 0)

    def test_replaced_server_and_unload_reset_elapsed(self):
        from work_timer import WorkTimer
        server = dict(pid=42, created=10, state='Работает')
        timer = WorkTimer()
        timer.observe(server)
        timer.started_monotonic -= 3600
        timer.observe(dict(server, created=20))
        self.assertLess(timer.seconds(), 2)
        timer.observe(None)
        self.assertIsNone(timer.seconds())
        self.assertIsNone(timer.dump())

    def test_invalid_saved_state_is_ignored(self):
        from work_timer import WorkTimer
        self.assertIsNone(WorkTimer(dict(server=[42, 1], started_at='invalid')).seconds())


class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_character_animates_and_pauses_when_hidden(self):
        from PySide6.QtTest import QTest
        from character import MiniPerson
        person = MiniPerson()
        person.resize(60, 80)
        person.set_state('Работает')
        person.show()
        self.app.processEvents()
        initial = person.grab().toImage()
        QTest.qWait(160)
        self.assertGreater(person.tick, 0)
        self.assertNotEqual(initial, person.grab().toImage())
        person.set_state('Думает')
        self.assertEqual(person.tick, 0)
        person.hide()
        self.assertFalse(person.timer.isActive())
        person.close()

    def test_scales_and_retains_last_observed_request(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(main, 'SETTINGS', Path(folder)/'settings.json'):
            window = main.Overlay(start_monitor=False)
            for scale in (50, 100, 150, 200, 300):
                window.settings['scale'] = scale
                window.apply_settings()
                self.assertGreater(window.height(), 20)
                self.assertLessEqual(window.width(), window.screen().availableGeometry().width())
                self.assertGreaterEqual(window.height(), window.layout.sizeHint().height())
            window.settings['scale'] = 100
            window.apply_settings()
            server = dict(name='Qwen4 35B', pid=123, created=100, state='Работает',
                          task=1, incoming=1200, outgoing=30, used=1230, capacity=24576)
            window.refresh(dict(profiles=[], servers=[server]))
            self.assertIn('1 230', window.context.text())
            window.work_timer.started_monotonic = main.time.monotonic()-83
            window.update_elapsed()
            self.assertIn('1:23', window.status.text())
            window.refresh(dict(profiles=[], servers=[dict(server, task=2)]))
            self.assertIn('1:23', window.status.text())
            server = dict(server, task=-1, state='Запущена', incoming=None, outgoing=None, used=None)
            window.refresh(dict(profiles=[], servers=[server]))
            self.assertIsNotNone(window.work_timer.started_monotonic)
            self.assertIn('1 230', window.context.text())
            self.assertTrue(window.stop.isEnabled())
            window.refresh(dict(profiles=[], servers=[]))
            self.assertIsNone(window.work_timer.started_monotonic)
            self.assertFalse(window.stop.isEnabled())
            window.setting_changed('scale', 175)
            window.setting_changed('opacity', 65)
            saved = __import__('json').loads(main.SETTINGS.read_text(encoding='utf-8'))
            self.assertEqual((saved['scale'], saved['opacity']), (175, 65))
            self.assertEqual(window.windowOpacity(), 1.0)
            self.assertIn('rgba(48, 59, 70, 166)', window.styleSheet())
            with patch('winreg.OpenKey', side_effect=FileNotFoundError):
                window.open_settings()
            self.assertIsNotNone(window.dialog)
            window.dialog.accept()
            self.assertIsNone(window.dialog)
            window.close()


if __name__ == '__main__':
    unittest.main()
