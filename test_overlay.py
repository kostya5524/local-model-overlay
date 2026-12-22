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
import window_visibility


class WindowOrderTests(unittest.TestCase):
    def test_only_repair_when_explorer_directly_covers_widget(self):
        user = Mock()
        user.IsWindowVisible.return_value = True
        user.GetWindow.return_value = 20
        user.SetWindowPos.return_value = 1
        def class_name(hwnd, buffer, size):
            buffer.value = self.covering_class
            return len(buffer.value)
        user.GetClassNameW.side_effect = class_name
        with patch.object(window_visibility.sys,'platform','win32'), \
             patch.object(window_visibility.ctypes,'windll',Mock(user32=user),create=True):
            for name in ('Shell_TrayWnd','Shell_SecondaryTrayWnd'):
                self.covering_class = name
                self.assertTrue(window_visibility.restore_above_taskbar(10))
            self.assertEqual(user.SetWindowPos.call_count,2)
            for name in ('ScreenClippingHost','Chrome_WidgetWin_1','Qt6111QWindowToolSaveBits'):
                self.covering_class = name
                self.assertFalse(window_visibility.restore_above_taskbar(10))
            user.GetWindow.return_value = 0
            self.assertFalse(window_visibility.restore_above_taskbar(10))
            self.assertEqual(user.SetWindowPos.call_count,2)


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
    def test_task_survives_requests_idle_and_widget_restart(self):
        from work_timer import WorkTimer
        task = dict(source='OpenCode', identity='turn-1', started_at=1000, finished_at=None)
        server = dict(state='Работает', agent_task=task, task=1)
        with patch('work_timer.time.time', return_value=5000):
            timer = WorkTimer(); timer.observe(server)
            self.assertEqual(timer.seconds(), 4000)
            timer.observe(dict(server, state='Запущена', task=-1))
            self.assertEqual(timer.seconds(), 4000)
            timer.observe(dict(server, task=99))
            self.assertEqual(timer.seconds(), 4000)
            restarted = WorkTimer(); restarted.observe(server)
            self.assertEqual(restarted.seconds(), 4000)

    def test_agent_completion_freezes_and_new_task_resets(self):
        from work_timer import WorkTimer
        timer = WorkTimer()
        with patch('work_timer.time.time', return_value=5000):
            timer.observe(dict(agent_task=dict(started_at=1000, finished_at=4600)))
            self.assertEqual(timer.seconds(), 3600)
            timer.observe(dict(agent_task=dict(started_at=4990, finished_at=None)))
            self.assertEqual(timer.seconds(), 10)
            timer.observe(dict(state='Работает'))
            self.assertIsNone(timer.seconds())

    def test_invalid_timestamps_not_guessed(self):
        from work_timer import WorkTimer
        timer = WorkTimer()
        timer.observe(dict(agent_task=dict(started_at='invalid')))
        self.assertIsNone(timer.seconds())
        timer.observe(dict(agent_task=dict(started_at=1000, finished_at=999)))
        self.assertIsNone(timer.seconds())


class AgentMetadataTests(unittest.TestCase):
    def test_read_only_endpoint_matching_and_ambiguity(self):
        import sqlite3, json
        from agent_tasks import read_opencode_task
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); path = root/'agent.db'; config = root/'config.jsonc'
            config.write_text('{/* comment */"provider":{"local":{"options":{"baseURL":"http://127.0.0.1:8080/v1",},},},}', encoding='utf-8')
            db = sqlite3.connect(path)
            db.execute('CREATE TABLE session_v2(id TEXT, model TEXT, time_busy INTEGER, time_idle INTEGER, parent_id TEXT, time_archived INTEGER)')
            model = json.dumps(dict(id='another-alias', providerID='local'))
            db.execute('INSERT INTO session_v2 VALUES(?,?,?,NULL,NULL,NULL)', ('one',model,1000000)); db.commit()
            before = path.read_bytes()
            server = dict(key='server-alias', port=8080, state='Работает')
            result = read_opencode_task(server,path,config)
            self.assertEqual(result['started_at'],1000)
            self.assertEqual(path.read_bytes(),before)
            self.assertIsNone(read_opencode_task(dict(server,port=8081),path,config))
            db.execute('INSERT INTO session_v2 VALUES(?,?,?,NULL,NULL,NULL)', ('two',model,1100000)); db.commit()
            self.assertIsNone(read_opencode_task(server,path,config))
            db.execute('UPDATE session_v2 SET time_idle=1200000'); db.commit()
            result = read_opencode_task(dict(server,state='Запущена'),path,config)
            self.assertEqual(result['finished_at'],1200)
            self.assertIsNone(read_opencode_task(server,path,config))
            db.close()

    def test_unsupported_schema_is_unknown(self):
        import sqlite3
        from agent_tasks import read_opencode_task
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'old.db'
            sqlite3.connect(path).close()
            self.assertIsNone(read_opencode_task(dict(key='model',port=8080),path,Path(folder)/'absent.json'))


class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fullscreen_auto_hide_restore_and_manual_hide(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(main,'SETTINGS',Path(folder)/'settings.json'), patch.object(main,'foreground_is_fullscreen',return_value=False) as fullscreen:
            window=main.Overlay(start_monitor=False)
            window.show()
            fullscreen.return_value=True
            window.update_visibility()
            self.assertFalse(window.isVisible())
            self.assertTrue(window.fullscreen_hidden)
            fullscreen.return_value=False
            window.update_visibility()
            self.assertTrue(window.isVisible())
            window.hide_to_tray()
            window.update_visibility()
            self.assertFalse(window.isVisible())
            window.reveal()
            self.assertTrue(window.isVisible())
            fullscreen.return_value=True
            window.update_visibility()
            window.settings['hide_fullscreen']=False
            window.update_visibility()
            self.assertTrue(window.isVisible())
            window.close()

    def test_fullscreen_rectangle_vs_maximized_window(self):
        from ctypes import wintypes
        from window_visibility import covers_monitor
        monitor=wintypes.RECT(0,0,1920,1080)
        self.assertTrue(covers_monitor(wintypes.RECT(0,0,1920,1080),monitor))
        self.assertTrue(covers_monitor(wintypes.RECT(-2,-2,1922,1082),monitor))
        self.assertFalse(covers_monitor(wintypes.RECT(0,0,1920,1032),monitor))
        self.assertFalse(covers_monitor(wintypes.RECT(1920,0,3840,1080),monitor))

    def test_taskbar_mode_fits_and_restores_compact_position(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(main,'SETTINGS',Path(folder)/'settings.json'):
            window = main.Overlay(start_monitor=False)
            window.settings.update(x=20,y=30)
            window.setting_changed('interface','taskbar')
            self.assertEqual(window.width(),240)
            self.assertLessEqual(window.height(),44)
            self.assertEqual(window.settings['x'],20)
            self.assertEqual(window.settings['y'],30)
            for widget in (window.name,window.status,window.stop,window.settings_button,window.context,window.stats,window.hardware,window.person,window.summary):
                if widget.isVisibleTo(window):
                    self.assertTrue(window.rect().contains(widget.geometry()))
            self.assertGreaterEqual(window.person.height(),40)
            self.assertIn('background: transparent',window.styleSheet())
            window.setting_changed('taskbar_background',True)
            self.assertNotIn('background: transparent; border: 1px solid transparent',window.styleSheet())
            window.setting_changed('taskbar_width',280)
            self.assertEqual(window.width(),280)
            window.setting_changed('interface','compact')
            self.assertEqual((window.x(),window.y()),(20,30))
            self.assertTrue(window.layout.isEnabled())
            window.close()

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
                          task=1, incoming=1200, outgoing=30, used=1230, capacity=24576,
                          agent_task=dict(source='OpenCode',started_at=main.time.time()-83,finished_at=None))
            window.refresh(dict(profiles=[], servers=[server]))
            self.assertIn('1 230', window.context.text())
            window.update_elapsed()
            self.assertIn('1:23', window.status.text())
            window.refresh(dict(profiles=[], servers=[dict(server, task=2)]))
            self.assertIn('1:23', window.status.text())
            server = dict(server, task=-1, state='Запущена', incoming=None, outgoing=None, used=None)
            window.refresh(dict(profiles=[], servers=[server]))
            self.assertIsNotNone(window.work_timer.seconds())
            self.assertIn('1 230', window.context.text())
            self.assertTrue(window.stop.isEnabled())
            window.refresh(dict(profiles=[], servers=[]))
            self.assertIsNone(window.work_timer.seconds())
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
