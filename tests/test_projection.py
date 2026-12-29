"""Offline tests for single-app windows and keyboard mode isolation."""
import io
import os
import unittest
from unittest.mock import Mock, patch

from mirrordesk import app
from mirrordesk import device_watch
from mirrordesk import app_projection as projection


class PanelWake(unittest.TestCase):
    def test_blank_idle_never_probes_but_video_click_wakes_sleeping_phone(self):
        video = Mock()
        video.poll.return_value = None
        ui = Mock(closing=False, processes={"abc": video}, panel_off={"abc": True}, panel_requests={})
        ticks = []
        def schedule(delay, fn, *args):
            if delay:
                ticks.append(fn)
            else:
                fn(*args)
        ui.after.side_effect = schedule
        with patch.dict(os.environ, {}, clear=True), \
             patch("mirrordesk.app.time.monotonic", side_effect=[10, 10, 12, 20, 3600, 3601, 7200]), \
             patch.object(app.mirror_window, "video_click", side_effect=[False]*4 + [True, False]), \
             patch("mirrordesk.app.threading.Thread") as worker, \
             patch("mirrordesk.app.read_status", return_value="mWakefulness=Asleep") as query:
            app.MirrorDesk.watch_power(ui, "abc", video)
            for _ in range(3):
                ticks.pop()()
            worker.assert_called_once()  # Only the gesture listener.
            ticks.pop()()
            task = worker.call_args.kwargs
            task["target"](*task["args"])
            query.assert_called_once()
            ui.wake_phone.assert_called_once_with("abc", video)
            ticks.pop()()
            self.assertEqual(worker.call_count, 2)

    def test_panel_probe_rejects_ambiguous_or_logical_power(self):
        self.assertIs(app.panel_state("powerMode=OFF"), True)
        self.assertIs(app.panel_state(" powerMode: On"), False)
        for text in ("powerMode=DOZE", "mWakefulness=Awake", "powerMode=ON\npowerMode=OFF", ""):
            self.assertIsNone(app.panel_state(text))

    def test_missing_ack_checks_panel_without_disabling_double_tap(self):
        for result, expected in [("powerMode=OFF", True), ("", True), ("powerMode=ON", False)]:
            video = Mock()
            ui = Mock(closing=False, processes={"abc": video}, panel_off={"abc": True},
                      panel_requests={}, option_serial="abc")
            ui.after.side_effect = lambda ms, fn, *args: fn(*args)
            ui.panel_confirmed.side_effect = lambda *args: app.MirrorDesk.panel_confirmed(ui, *args)
            with patch.object(app.mirror_window, "set_screen_off", return_value=True), \
                 patch.object(app.CommandRunner, "run", return_value=(0, result)), \
                 patch("mirrordesk.app.threading.Thread") as worker:
                worker.return_value.start.side_effect = lambda: worker.call_args.kwargs["target"]()
                app.MirrorDesk.request_panel(ui, "abc", video, True)
            self.assertEqual(ui.panel_requests, {})
            self.assertIs(ui.panel_off["abc"], expected)
            ui.screen_off.set.assert_called_with(expected)
            self.assertEqual(ui.panel_confirmed.called, result == "powerMode=OFF")

    def test_double_tap_supersedes_late_probe(self):
        video = Mock()
        ui = Mock(closing=False, processes={"abc": video}, panel_off={"abc": True},
                  panel_requests={}, devices=[app.Device("abc", "device", "Example")])
        with patch.object(app.mirror_window, "set_screen_off", return_value=True):
            app.MirrorDesk.request_panel(ui, "abc", video, True)
        check = ui.after.call_args.args[1]
        app.MirrorDesk.wake_phone(ui, "abc", video)
        ui.run_device_command.call_args.kwargs["callback"](0, "")
        ui.request_panel.assert_called_once_with("abc", video, False)
        with patch("mirrordesk.app.threading.Thread") as worker:
            check()
            worker.assert_not_called()

    @staticmethod
    def touch(stamp, action, node=3):
        return f"[   {stamp:.6f}] /dev/input/event{node}: EV_KEY   BTN_TOUCH   {action}\r\n".encode()

    def test_double_tap_requires_two_short_contacts_on_one_device(self):
        for second, node, end, expected in [(1.2, 3, 1.3, True), (1.2, 4, 1.3, False),
                                            (1.7, 3, 1.8, False), (1.2, 3, 1.6, False)]:
            detector = device_watch.PanelGesture()
            self.assertFalse(detector.feed(self.touch(1, "DOWN")))
            self.assertFalse(detector.feed(self.touch(1.08, "UP")))
            self.assertFalse(detector.feed(self.touch(second, "DOWN", node)))
            self.assertEqual(detector.feed(self.touch(end, "UP", node)), expected)

    def test_hardware_wake_only(self):
        detector = device_watch.PanelGesture()
        event = b"[ 999.012345] /dev/input/event1: EV_KEY KEY_WAKEUP DOWN"
        self.assertFalse(detector.feed(event.replace(b"KEY_WAKEUP", b"KEY_VOLUMEUP")))
        self.assertTrue(detector.feed(event))

    def test_split_socket_and_cancellation(self):
        data = b"".join(self.touch(t, a) for t, a in
                        [(1, "DOWN"), (1.1, "UP"), (1.2, "DOWN"), (1.3, "UP")])
        stop = app.threading.Event()
        with patch.dict(os.environ, {}, clear=True), patch("mirrordesk.device_watch.socket.create_connection") as conn:
            stream = conn.return_value.__enter__.return_value
            stream.recv.side_effect = [b"OKAY", b"OKAY", data[:24], data[24:], b"OKAY", b"OKAY"]
            self.assertTrue(device_watch.wait_panel_gesture("abc", stop))
            stop.set()
            self.assertFalse(device_watch.wait_panel_gesture("abc", stop))

    def test_wake_waits_for_panel_ack_and_ignores_stale_callback(self):
        video = Mock()
        ui = Mock(devices=[app.Device("abc", "device", "Example")], closing=False,
                  processes={"abc": video}, panel_off={"abc": True}, panel_requests={}, option_serial="abc")
        ui.request_panel.side_effect = lambda *args: app.MirrorDesk.request_panel(ui, *args)
        with patch.object(app.mirror_window, "set_screen_off", return_value=True) as send:
            app.MirrorDesk.wake_phone(ui, "abc", video)
            callback = ui.run_device_command.call_args.kwargs["callback"]
            video._power_epoch = object()
            callback(0, "")
            send.assert_not_called()
            app.MirrorDesk.wake_phone(ui, "abc", video)
            ui.run_device_command.call_args.kwargs["callback"](0, "")
            send.assert_called_once_with(video, False)
            self.assertTrue(ui.panel_off["abc"])
            app.MirrorDesk.panel_confirmed(ui, "abc", video, False)
            self.assertFalse(ui.panel_off["abc"])
            ui.screen_off.set.assert_called_once_with(False)

    def test_watch_only_while_blank_and_cancel_on_restore(self):
        video = Mock()
        video.poll.return_value = None
        ui = Mock(closing=False, processes={"abc": video}, panel_off={"abc": False}, panel_requests={})
        ticks = []
        def schedule(delay, callback, *args):
            if delay:
                ticks.append(callback)
            else:
                callback(*args)
        ui.after.side_effect = schedule
        with patch.object(app.mirror_window, "video_click", return_value=False), \
             patch("mirrordesk.app.time.monotonic", return_value=10), \
             patch("mirrordesk.app.wait_panel_gesture", return_value=True) as gesture, \
             patch("mirrordesk.app.threading.Thread") as worker:
            app.MirrorDesk.watch_power(ui, "abc", video)
            worker.assert_not_called()
            ui.panel_off["abc"] = True
            ui.panel_requests["abc"] = (object(), True)
            ticks.pop()()
            job = worker.call_args.kwargs
            job["target"](*job["args"])
            ui.wake_phone.assert_called_once_with("abc", video)
            ui.panel_off["abc"] = False
            ticks.pop()()
            self.assertTrue(gesture.call_args.args[1].is_set())
            worker.assert_called_once()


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
        self.ui.panel_requests = {}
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
        from mirrordesk import device_watch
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

    def test_wechat_metadata_and_focus(self):
        dump = "mCurrentFocus=Window{abc u0 com.tencent.mm/.Main}\n Window #1 Window{abc u0 com.tencent.mm/.Main}:\n mDisplayId=0 fl=0x00002000 isVisible()=true"
        self.assertIn("受保护", projection.wechat_state(dump))
        self.assertIn("未确认", projection.wechat_state(dump.replace("{abc", "{xyz", 1)))
        self.assertIn("未检测到", projection.wechat_state(dump.replace("0x00002000", "0x00000000")))

    def test_wechat_retry_only_once_and_never_force_stop(self):
        self.ui.running.return_value = True
        self.ui.option_serial = "abc"
        projection.open_primary(self.ui, "abc", projection.WECHAT)
        for _ in range(2):
            self.ui.run_device_command.call_args.kwargs["callback"](1, "Error: unable to resolve Intent")
        self.assertEqual(self.ui.run_device_command.call_count, 3)
        cmd = self.ui.run_device_command.call_args.args[1]
        self.assertIn("com.tencent.mm/.ui.LauncherUI", cmd)
        self.assertNotIn("-S", cmd)

    def test_primary_resolves_other_apps_on_failure(self):
        self.ui.running.return_value = True
        self.ui.option_serial = "abc"
        projection.open_primary(self.ui, "abc", "com.example.chat")
        send = self.ui.run_device_command
        send.call_args.kwargs["callback"](1, "Error: unable to resolve Intent")
        self.assertIn("resolve-activity", send.call_args.args[1])
        send.call_args.kwargs["callback"](0, "com.example.chat/.Home")
        cmd = send.call_args.args[1]
        self.assertEqual(cmd[-2:], ["-n", "com.example.chat/.Home"])
        self.assertNotIn("-S", cmd)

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
