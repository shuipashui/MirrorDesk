"""Offline tests for single-app windows and keyboard mode isolation."""
import io
import os
import unittest
from unittest.mock import Mock, patch

import app
import app_projection as projection


class AppWindows(unittest.TestCase):
    def setUp(self):
        self.device = app.Device("abc", "device", "Example")
        self.ui = Mock(scrcpy="scrcpy.exe", adb="adb.exe", app_windows={}, processes={}, stopping=set(), closing=False)
        self.ui.selected_device_silent.return_value = self.device
        self.ui.keyboard_mode.get.return_value = "phone"
        self.ui.direct_client.return_value = app.MirrorDesk.direct_client(self.ui)
        self.ui.after.side_effect = lambda delay, fn, *args: fn(*args)

    def test_parse_apps_and_wrap(self):
        rows = projection.parse_apps("[server] INFO: List of apps:\r\n * 相机     com.example.camera\r\n"
                                     " - Test Editor  com.example.editor\n - Very long app name\n"
                                     + " " * 34 + "com.long.name\n - Bad  +com.test\n")
        self.assertEqual(rows, {"com.example.camera": ("相机", True), "com.example.editor": ("Test Editor", False),
                                "com.long.name": ("Very long app name", False)})
        with patch.object(projection.subprocess, "check_output", return_value=b"28"):
            with self.assertRaisesRegex(ValueError, "Android 10"):
                projection.fetch_apps("adb", "scrcpy", "abc")

    def test_display_isolation(self):
        for sdk in (29, 35):
            cmd = projection.command(self.ui, "abc", "com.example.calc", "计算器", sdk)
            for flag in ("--no-audio", "--no-power-on", "--no-clipboard-autosync", "--display-ime-policy=local",
                         "--start-app=com.example.calc", "--render-fit=letterbox", "--mouse=sdk"):
                self.assertIn(flag, cmd)
            self.assertIn("--keyboard=uhid" if sdk >= 35 else "--keyboard=sdk", cmd)
            self.assertIn("--new-display", cmd)
            self.assertNotIn("--flex-display", cmd)
            self.assertFalse(set(cmd) & {"--turn-screen-off", "--fullscreen", "--no-vd-destroy-content"})
        with self.assertRaises(ValueError):
            projection.command(self.ui, "abc", "+com.example.calc", "计算器", 35)

    def test_open_reuse_and_close_independently(self):
        normal = self.ui.processes["abc"] = Mock()
        process = self.ui.launch_scrcpy.return_value
        process.poll.return_value = process.wait.return_value = None
        process.stdout = io.BytesIO()
        with patch.object(projection.mirror_window, "find_window", return_value=1), \
                patch.object(projection.mirror_window, "bring_forward") as raise_window:
            for _ in range(2):
                projection.launch(self.ui, "abc", "com.example.calc", "计算器", 35)
            raise_window.assert_called_once_with(1)
            self.ui.launch_scrcpy.assert_called_once()
        app.MirrorDesk.read_process_output(self.ui, process, "abc", "应用投屏")
        self.assertFalse(self.ui.app_windows)
        self.assertIs(self.ui.processes["abc"], normal)
        with self.assertRaises(ValueError):
            projection.launch(self.ui, "other", "com.example.calc", "计算器", 35)

    def test_ordered_ime_server_is_scoped_to_desktop_ime(self):
        with patch.object(app.subprocess, "Popen") as popen, patch.object(app.threading, "Thread"), \
                patch.dict(os.environ, {}, clear=True):
            for mode in ("phone", "pc", "keys"):
                self.ui.keyboard_mode.get.return_value = mode
                args = projection.command(self.ui, "abc", "com.example.calc", "计算器", 35)
                app.MirrorDesk.launch_scrcpy(self.ui, args, "abc", "应用投屏")
                server = popen.call_args.kwargs["env"].get("SCRCPY_SERVER_PATH")
                if mode == "pc":
                    self.assertTrue(server.endswith("scrcpy-server-ime") and os.path.isfile(server))
                else:
                    self.assertIsNone(server)


    def test_primary_explicitly_targets_display_zero(self):
        self.ui.running.return_value = True
        projection.open_primary(self.ui, "abc", "com.example.chat")
        cmd = self.ui.run_device_command.call_args.args[1]
        self.assertEqual(cmd[:5], ["shell", "am", "start", "--display", "0"])
        self.assertEqual(cmd[-1], "com.example.chat")
        self.assertNotIn("force-stop", cmd)
        with self.assertRaises(ValueError):
            projection.open_primary(self.ui, "abc", "not-a-package")

    def test_audio_follows_only_same_device_windows(self):
        proc = Mock()
        proc.poll.return_value = None
        self.ui.running.return_value = False
        self.ui.app_windows[("abc", "com.example.chat")] = proc
        self.assertIs(app.MirrorDesk.audio_video(self.ui, "abc"), proc)
        self.assertIsNone(app.MirrorDesk.audio_video(self.ui, "other"))
        self.ui.stopping.add(proc)
        self.assertIsNone(app.MirrorDesk.audio_video(self.ui, "abc"))

    def test_auto_profiles(self):
        small = app.auto_profile(1366, 768, False)
        large = app.auto_profile(3840, 2160, False)
        wireless = app.auto_profile(3840, 2160, True)
        self.assertLess(int(small[1]), int(large[1]))
        self.assertLess(int(wireless[1]), int(large[1]))
        self.assertLess(int(wireless[-1][:-1]), int(large[-1][:-1]))

    def test_wake_only_and_session_check(self):
        self.assertEqual(app.wake_state("  mWakefulness=Dozing"), "Dozing")
        self.assertIsNone(app.wake_state("permission denied"))
        self.ui.devices = [self.device]
        video = self.ui.processes["abc"] = Mock()
        app.MirrorDesk.wake_phone(self.ui, "abc", Mock())
        self.ui.run_device_command.assert_not_called()
        app.MirrorDesk.wake_phone(self.ui, "abc", video)
        self.assertEqual(self.ui.run_device_command.call_args.args[1],
                         ["shell", "input", "keyevent", "KEYCODE_WAKEUP"])

    def test_cancel_record_wait(self):
        video = Mock(pid=45)
        video.poll.return_value = None
        self.ui.selected_device.return_value = self.device
        self.ui.recordings, self.ui.record_wait = {}, {}
        self.ui.audio_video.return_value = video
        self.ui.after.side_effect = None
        with patch.object(projection.mirror_window, "find_window", return_value=None):
            app.MirrorDesk.record_screen(self.ui)
            wait = self.ui.after.call_args.args[1]
            self.assertIn("abc", self.ui.record_wait)
            app.MirrorDesk.record_screen(self.ui)
            wait()
            self.assertFalse(self.ui.record_wait)
            self.ui.launch_scrcpy.assert_not_called()


    def test_cached_adb_list_and_fallback(self):
        import device_watch
        stream = Mock()
        stream.recv.side_effect = [b"OKAY", b"000b", b"abc", b" device\n"]
        with patch.object(device_watch.os, "environ", {}), patch.object(device_watch.socket, "create_connection") as connect:
            connect.return_value.__enter__.return_value = stream
            self.assertEqual(device_watch.local_devices(), "abc device\n")
            stream.sendall.assert_called_once_with(b"000ehost:devices-l")
            connect.side_effect = OSError()
            self.assertIsNone(device_watch.local_devices())

    def test_windows_audio_driver(self):
        self.ui.config_data = {"audio_mode":"winmm"}
        self.ui.running.return_value = False
        self.ui.audio_processes = {}
        self.ui.audio_enabled = {}
        self.ui.after.side_effect = None
        app.MirrorDesk.start_audio(self.ui, "abc")
        args = self.ui.launch_scrcpy.call_args.args[0]
        self.assertIn("--audio-codec=raw", args)
        self.assertIn("--audio-output-buffer=40", args)
        with patch.object(app.subprocess, "Popen") as popen, patch.object(app.threading, "Thread"):
            app.MirrorDesk.launch_scrcpy(self.ui, args, "abc", "声音")
            self.assertEqual(popen.call_args.kwargs["env"]["SDL_AUDIO_DRIVER"], "winmm")

    def test_wechat_foreground(self):
        dump = "mCurrentFocus=Window{abc u0 com.tencent.mm/.Main}\n  Window #4 Window{abc u0 com.tencent.mm/.Main}:\n    mDisplayId=0\n    fl=SECURE"
        self.assertIn("受保护", projection.wechat_state(dump))
        self.assertIn("副屏 5", projection.wechat_state(dump.replace("Id=0", "Id=5")))
        self.assertIn("未确认", projection.wechat_state(dump.replace("com.tencent.mm/", "com.other.app/")))
        self.assertIn("未检测到", projection.wechat_state(dump.replace("SECURE", "NOT_FOCUSABLE")))

    def test_wechat_restart_is_explicit(self):
        self.ui.running.return_value = True
        projection.open_primary(self.ui, "abc", projection.WECHAT)
        self.assertNotIn("-S", self.ui.run_device_command.call_args.args[1])
        projection.open_primary(self.ui, "abc", projection.WECHAT, restart=True)
        cmd = self.ui.run_device_command.call_args.args[1]
        self.assertIn("-S", cmd)
        self.assertEqual(cmd[-1], projection.WECHAT)
        with self.assertRaises(ValueError):
            projection.open_primary(self.ui, "abc", "com.example.other", restart=True)
