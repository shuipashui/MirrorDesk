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
                         "--start-app=com.example.calc", "--flex-display", "--mouse=sdk"):
                self.assertIn(flag, cmd)
            self.assertIn("--keyboard=uhid" if sdk >= 35 else "--keyboard=sdk", cmd)
            self.assertTrue(any(s.startswith("--new-display=") for s in cmd))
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
