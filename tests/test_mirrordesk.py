"""Offline regression tests. No phone, ADB server or user profile required."""
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
import tempfile
import tkinter as tk

from mirrordesk import app
from mirrordesk import phone_camera
from mirrordesk import sidebar
from mirrordesk import projection_keys
from mirrordesk import web_view
from mirrordesk import device_watch
from mirrordesk.desktop import PRESETS, QUICK_DEFAULTS, quick_layout
import queue
import os
from mirrordesk.app import MirrorDesk, Device, RecordingSettings


class Connections(unittest.TestCase):
    def test_media_state_prefers_session_handling_media_keys(self):
        states = """Media button session is app/b (userId=0)
        Sessions Stack - have 2 sessions:
          first app/a (userId=0)
            active=true
            state=PLAYING(3)
          second app/b (userId=0)
            active=true
            state=PAUSED(2)"""
        self.assertIs(app.media_playing(states), False)
        self.assertIs(app.media_playing(states.replace("app/b", "app/a", 1)), True)
        self.assertIs(app.media_playing("active=false\nstate=3\nactive=true\nstate=2"), False)
        self.assertIs(app.media_playing("active=true\nstate=3"), True)
        self.assertIsNone(app.media_playing("state=null"))
        self.assertIsNone(app.media_playing("Permission denied"))

    def test_status_query_selects_device_before_reading(self):
        stream = Mock()
        stream.recv.side_effect = [b"OK", b"AY", b"OKAY", b"state=", b"3", b""]
        with patch.object(device_watch.socket, "create_connection") as connect:
            connect.return_value.__enter__.return_value = stream
            self.assertEqual(device_watch.read_status("abc", "status"), "state=3")
        self.assertEqual([call.args[0] for call in stream.sendall.call_args_list],
                         [b"0012host:transport:abc", b"000cshell:status"])

    def test_first_scan_queues_results_before_ui_and_starts_tracking_immediately(self):
        ui = Mock(closing=False, refresh_in_progress=False, events=queue.Queue(),
                  adb=__file__, connection_sources={}, instance=None, adb_ok=None)
        ui.parse_adb_devices = MirrorDesk.parse_adb_devices
        ui.usb_watch.get.return_value = True
        with patch.object(app, "local_devices", return_value=""), patch.object(
                app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
            MirrorDesk.refresh_devices(ui, initial=True)
        ui.set_action_busy.assert_not_called()
        ui.after.assert_not_called()
        ui.device_watch.start.assert_not_called()
        MirrorDesk.consume_events(ui)
        ui.show_devices.assert_called_once_with([], 0)
        ui.device_watch.start.assert_called_once_with()

    def test_tracker_accepts_fragmented_messages_without_polling(self):
        messages = queue.Queue()
        watcher = device_watch.DeviceWatch(messages)
        stream = Mock()
        stream.recv.side_effect = [b"O", b"KAY", b"00", b"00", b"0000", b"0003", b"a", b"bc", b""]
        with patch.object(device_watch.socket, "create_connection") as connect, \
                patch.object(watcher.stopped, "wait", side_effect=lambda *_: watcher.stopped.set()):
            connect.return_value.__enter__.return_value = stream
            watcher.run()
        stream.sendall.assert_called_once_with(b"0012host:track-devices")
        self.assertEqual(messages.qsize(), 2)
        self.assertFalse(watcher.connected.is_set())

    def test_f4_single_double_and_slow_presses(self):
        keys = projection_keys.Presses()
        process = object()
        self.assertEqual(keys.feed(0, process), (process, False))
        self.assertIsNone(keys.feed(.25, None))
        self.assertEqual(keys.feed(.29, process), (process, True))
        self.assertIsNone(keys.feed(.50, None))
        self.assertEqual(keys.feed(1, process), (process, False))
        self.assertEqual(keys.feed(1.36, process), (process, False))
        self.assertIsNone(keys.feed(1.70, None))
        self.assertIsNone(keys.feed(1.80, None))

    def test_f4_different_devices_do_not_make_a_double(self):
        keys = projection_keys.Presses()
        p, q = object(), object()
        keys.feed(0, p)
        self.assertEqual(keys.feed(.12, q), (q, False))
        self.assertIsNone(keys.feed(.55, None))

    def test_adb_output(self):
        devices = MirrorDesk.parse_adb_devices(
            "List of devices attached\n"
            "USB123 unauthorized transport_id:1\n"
            "192.168.1.20:38176 device model:Pixel_8\n"
            "adb-device._adb-tls-connect._tcp offline\n")
        self.assertEqual([d.transport for d in devices], ["USB", "Wi-Fi", "Wi-Fi"])
        self.assertEqual(devices[1].model, "Pixel 8")

    def test_custom_ports_and_invalid_ips(self):
        parse = MirrorDesk.parse_adb_address
        self.assertEqual(parse("10.1.0.3:38275"), ("10.1.0.3", 38275, "10.1.0.3:38275"))
        self.assertEqual(parse("[fd00::42]:39125")[2], "[fd00::42]:39125")
        for bad in ("", "10.1.2.999", "x:65536", "invalid port", "x:0", "[::1]garbage"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_wifi_only_uses_phone_addresses(self):
        text = ("default via 192.168.1.1 dev wlan0\n"
                "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.33\n"
                "5: wlan0 inet 192.168.1.33/24 brd 192.168.1.255\n"
                "6: rmnet0 inet 10.0.8.3/24\n7: ap0 inet 192.168.43.1/24")
        self.assertEqual(MirrorDesk.wifi_addresses(text), ["192.168.1.33"])
        self.assertFalse(MirrorDesk.wifi_addresses("default via 192.168.1.1 dev wlan0"))

    def test_connect_waits_for_authorization(self):
        client = Mock(connection_sources={})
        with patch.object(app.CommandRunner, "run", side_effect=[
                (0, "phone offline"), (0, "phone device")]), patch.object(app.time, "sleep"):
            client.parse_adb_devices = MirrorDesk.parse_adb_devices
            self.assertEqual(MirrorDesk.wait_for_adb_device(client, "phone").state, "device")

    def test_mdns_keeps_device_port_pairs(self):
        data = ("A _adb-tls-connect._tcp. 192.168.0.2:38123\n"
                "B _adb-tls-connect._tcp 192.168.0.3:40001\n"
                "C _adb-tls-pairing._tcp 192.168.0.4:40002")
        with patch.object(app.CommandRunner, "run", return_value=(0, data)):
            self.assertEqual(MirrorDesk.discover_mdns_addresses(Mock(parse_adb_address=MirrorDesk.parse_adb_address)),
                             {"192.168.0.2:38123", "192.168.0.3:40001"})

    def test_connection_test_uses_requested_port(self):
        client = Mock(parse_adb_address=MirrorDesk.parse_adb_address)
        client.connect_adb_endpoint.return_value = (False, None, "", False, "failed")
        MirrorDesk._run_wireless_test(client, "10.1.1.1:42345", Mock())
        client.connect_adb_endpoint.assert_called_once_with("10.1.1.1:42345")

    def test_broken_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "test.mp4"
            f.write_bytes(b"\0\0\0\x10ftypisommdat")
            self.assertFalse(MirrorDesk.check_recording_container(f)[0])


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(MirrorDesk, "load_config", return_value={}), patch.object(MirrorDesk, "refresh_devices"):
            cls.ui = MirrorDesk()
        cls.ui.usb_watch.set(False)
        cls.ui.query_media = Mock()
        cls.ui.save_config = Mock()
        cls.errors = []
        cls.ui.report_callback_exception = lambda *args: cls.errors.append(args[1])
        cls.ui.update()

    @classmethod
    def tearDownClass(cls):
        cls.ui.on_close()
        if cls.errors:
            raise AssertionError(cls.errors)

    def setUp(self):
        self.phone = Device("abc", "device", "Phone")
        self.wifi = Device("10.0.0.2:37001", "device", "Phone", "Wi-Fi", "Wi-Fi")
        self.ui.show_devices([], 0)
        self.ui.audio_enabled.clear()
        self.ui.fullscreen_enabled.clear()
        self.ui.panel_off.clear()
        self.ui.panel_requests.clear()

    def test_power_and_recents_are_scoped_and_single(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        video = Mock()
        video.poll.return_value = None
        with patch.dict(w.processes, abc=video), patch.object(w, "run_device_command") as send, \
             patch.object(app.mirror_window, "phone_key", return_value=True) as key:
            w.power_key(expected=Mock())
            send.assert_not_called()
            w.power_key()
            self.assertEqual(send.call_args.args[1], ["shell", "input", "keyevent", "KEYCODE_POWER"])
            w.power_key(long=True)
            self.assertEqual(send.call_args.args[1][-2:], ["--longpress", "KEYCODE_POWER"])
            w.send_keyevent(187)
            w.send_keyevent(187)
            key.assert_called_once_with(video, 187)

    def test_long_power_press_does_not_toggle_again_on_release(self):
        bar = sidebar.Sidebar(self.ui, self.phone.serial, Mock())
        index = next(i for i, action in enumerate(bar.actions) if action[0] == "power")
        event = Mock(num=1)
        event.widget.winfo_pointerxy.return_value = (20, 20)
        event.widget.winfo_containing.return_value = event.widget
        with patch.object(bar.app, "after") as timer, patch.object(bar.app, "power_key") as power, \
             patch.object(bar, "invoke") as action, patch.object(bar, "target", bar.process), patch.object(bar, "select_target", return_value=True):
            bar.press(index, event)
            timer.call_args.args[1]()
            bar.release(index, event)
            power.assert_called_once_with(long=True, expected=bar.target)
            action.assert_not_called()

    def test_sidebar_release_requires_matching_press(self):
        bar = sidebar.Sidebar(self.ui, self.phone.serial, Mock())
        event = Mock(x=1, y=1, num=1)
        event.widget.winfo_width.return_value = 32
        event.widget.winfo_height.return_value = 39
        with patch.object(bar, "invoke") as action:
            bar.release(0, event)
            bar.press(0, event)
            bar.release(len(bar.actions)-1, event)
            action.assert_not_called()
            bar.press(2, event)
            bar.release(2, event)
            bar.release(2, event)
            action.assert_called_once_with(2, secondary=False)

    def test_uninstall_uses_current_user_and_confirmation(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        with patch.object(app.threading, "Thread") as thread, \
             patch.object(app.CommandRunner, "run", side_effect=[(0, "10"), (0, "package:com.test.chat\npackage:bad;cmd")]), \
             patch.object(app.app_projection, "fetch_apps", return_value=(34, {"com.test.chat": ("Chat", False)})), \
             patch.object(w, "run_device_command") as run, patch.object(app.messagebox, "askyesno", return_value=False) as ask:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            w.open_uninstall_dialog()
            w.update()
            dialog = w.dialogs["uninstall", "abc"]
            try:
                body = dialog.winfo_children()[0]
                table = next(b for b in body.winfo_children() if isinstance(b, app.ttk.Treeview))
                button = next(b for f in body.winfo_children() for b in f.winfo_children()
                              if isinstance(b, app.ttk.Button) and b.cget("text") == "卸载所选应用")
                self.assertEqual(table.get_children(), ("com.test.chat",))
                table.selection_set("com.test.chat")
                w.update()
                button.invoke()
                run.assert_not_called()
                ask.return_value = True
                button.invoke()
                self.assertEqual(run.call_args.args[1], ["shell", "pm", "uninstall", "--user", "10", "com.test.chat"])
                run.call_args.args[4](0, "Success")
                self.assertEqual(table.get_children(), ())
            finally:
                dialog.destroy()

    def test_shell_output_and_history(self):
        import io
        w = self.ui
        w.show_devices([self.phone], 0)
        with patch.object(app.threading, "Thread") as thread, patch.object(app.subprocess, "Popen") as popen:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            popen.return_value.stdout = io.BytesIO("中文\n".encode())
            popen.return_value.wait.return_value = 0
            w.open_shell()
            dialog = w.dialogs["shell", "abc"]
            try:
                body = dialog.winfo_children()[0]
                widgets = [b for f in body.winfo_children() for b in f.winfo_children()]
                command = next(b for b in widgets if isinstance(b, app.ttk.Combobox))
                run = next(b for b in widgets if isinstance(b, app.ttk.Button) and b.cget("text") == "执行")
                output = next(b for b in body.winfo_children() if isinstance(b, tk.Text))
                command.set("wm size")
                run.invoke()
                self.assertEqual(popen.call_args.args[0][-4:], ["-s", "abc", "shell", "wm size"])
                self.assertIn("中文", output.get("1.0", "end"))
                self.assertEqual(command.cget("values")[0], "wm size")
            finally:
                dialog.destroy()

    def test_unauthorized_and_disconnect(self):
        w = self.ui
        for devices in ([Device("abc", "unauthorized")], [self.phone], []):
            w.show_devices(devices, 0)
            w.update()
            self.assertEqual(w.main_action.instate(["disabled"]), devices != [self.phone])
        self.assertEqual(w.device_title.cget("text"), "连接安卓手机")

    @patch.object(app.mirror_window, "find_window", return_value=123)
    def test_audio_defaults_off_and_switch_controls_scrcpy(self, _window):
        w = self.ui
        w.show_devices([self.phone], 0)
        switch = w.projection_switches[0]
        self.assertFalse(w.audio.get())
        self.assertIn("--no-audio", w.build_command(self.phone))
        self.assertTrue(switch.cget("text").endswith("关"))
        video, audio = Mock(), Mock()
        video.poll.return_value = audio.poll.return_value = None
        with patch.object(w, "launch_scrcpy", side_effect=[video, audio]) as launch:
            w.start_mirror()
            self.assertEqual(launch.call_count, 1)
            switch.invoke()
            self.assertTrue(w.audio.get())
            args = launch.call_args.args[0]
            for opt in ("--audio-source=output", "--no-video", "--no-control", "--require-audio"):
                self.assertIn(opt, args)
            self.assertNotIn("--no-audio", args)
            self.assertTrue(switch.cget("text").endswith("开"))
            switch.invoke()
            audio.terminate.assert_called_once()
            video.terminate.assert_not_called()
            w.audio_exited("abc", audio, 1)
            self.assertEqual(launch.call_count, 2)
        w.processes.clear()

    @patch.object(app.mirror_window, "find_window", return_value=123)
    def test_audio_before_start_and_failure_recovery(self, _window):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.projection_switches[0].invoke()
        video, opus, aac = Mock(), Mock(), Mock()
        for p in (video, opus, aac):
            p.poll.return_value = None
        opus.args = ["--audio-codec=opus"]
        aac.args = ["--audio-codec=aac"]
        with patch.object(w, "launch_scrcpy", side_effect=[video, opus, aac]) as launch:
            w.start_mirror()
            self.assertIs(w.audio_processes["abc"], opus)
            w.audio_exited("abc", opus, 1)
            self.assertIn("--audio-codec=aac", launch.call_args.args[0])
            raw = Mock(args=["--audio-codec=raw"])
            raw.poll.return_value = None
            launch.side_effect = [raw]
            w.audio_exited("abc", aac, 1)
            self.assertIn("--audio-codec=raw", launch.call_args.args[0])
            w.audio_exited("abc", raw, 1)
            self.assertFalse(w.audio.get())
            self.assertFalse(w.audio_processes)
            self.assertIs(w.processes["abc"], video)
        w.processes.clear()

    @unittest.skipUnless(app.os.name == "nt", "Windows SDL window detection")
    def test_cancel_audio_while_video_is_starting(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.projection_switches[0].invoke()
        video = Mock()
        video.poll.return_value = None
        with patch.object(w, "launch_scrcpy", return_value=video) as launch, \
             patch.object(app.mirror_window, "find_window", return_value=None), \
             patch.object(w, "after") as schedule:
            w.start_mirror()
            self.assertEqual(launch.call_count, 1)
            pending = schedule.call_args.args[1]
            w.projection_switches[0].invoke()
            pending()
            self.assertEqual(launch.call_count, 1)
        w.processes.clear()

    def test_live_fullscreen_is_scoped_to_current_mirror(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        video = Mock()
        video.poll.return_value = None
        w.processes["abc"] = video
        with patch.object(app.mirror_window, "set_fullscreen", return_value=True) as toggle, \
             patch.object(app.mirror_window, "find_window", return_value=123), \
             patch.object(app.mirror_window, "fullscreen_state", side_effect=[True, False]):
            w.projection_switches[2].invoke()
            toggle.assert_called_once_with(video, True)
            self.assertIn("--fullscreen", w.build_command(self.phone))
            w.projection_switches[2].invoke()
            toggle.assert_called_with(video, False)
            self.assertFalse(w.fullscreen.get())
        w.processes.clear()

    def test_panel_before_start(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.projection_switches[1].invoke()
        self.assertIn("--turn-screen-off", w.build_command(self.phone))
        rec = RecordingSettings("test.mp4", "mp4", 30, False)
        self.assertNotIn("--turn-screen-off", w.build_command(self.phone, rec))

    def test_panel_switch_and_toolbox_never_sleep_during_mirroring(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        video = Mock()
        video.poll.return_value = None
        with patch.dict(w.processes, {"abc": video}), \
             patch.object(app.mirror_window, "set_screen_off", return_value=True) as send, \
             patch.object(w, "run_device_command") as adb:
            w.projection_switches[1].invoke()
            send.assert_called_once_with(video, True)
            w.set_device_screen(True)
            send.assert_called_with(video, False)
            w.panel_confirmed("abc", video, True)
            self.assertFalse(w.screen_off.get())
            w.panel_confirmed("abc", video, False)
            self.assertNotIn("abc", w.panel_requests)
            w.panel_confirmed("abc", video, True)
            self.assertTrue(w.screen_off.get())
            w.tree.selection_set(self.wifi.serial)
            w.update_selection()
            self.assertFalse(w.screen_off.get())
            w.tree.selection_set("abc")
            w.update_selection()
            self.assertTrue(w.screen_off.get())
            adb.assert_not_called()

    def test_panel_ignores_previous_session(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        with patch.dict(w.processes, {"abc": Mock()}):
            w.panel_confirmed("abc", Mock(), True)
            self.assertFalse(w.screen_off.get())

    def test_switch_edges_have_partial_coverage(self):
        for icon in self.ui.projection_switches[0].icons:
            colors = {icon.get(x, y) for x in range(icon.width()) for y in range(icon.height())}
            self.assertGreater(len(colors), 12)

    def test_screenshot_opens_editor_with_device_name(self):
        w = self.ui
        png = b"\x89PNG\r\n\x1a\nIEND\xaeB\x60\x82"
        with patch.object(app.filedialog, "asksaveasfilename", return_value="") as save, \
                patch.object(app.subprocess, "run", return_value=Mock(returncode=0, stdout=png)) as run, \
                patch.object(w, "edit_last_screenshot") as edit, patch.object(app.shot_editor, "decode", return_value=Mock()), \
                patch.object(app.shot_editor, "dib", return_value=b"DIB"), \
                patch.object(app.shot_editor, "put_clipboard", return_value=True) as copy, \
                patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
            for model, prefix in [("Pixel 8", "Pixel_8"), ("手机/测试:1", "手机_测试_1"), ("", "Android")]:
                self.phone.model = model
                w.show_devices([self.phone], 0)
                w.capture_action.invoke()
                self.assertTrue(run.called)
                save.assert_not_called()
                w.update()
                copy.assert_called_with(w.winfo_id(), b"DIB")
                save.assert_not_called()
                edit.assert_called_once()
                edit.reset_mock()
                self.assertRegex(w.last_capture[0], "^" + prefix + r"_\d{8}_\d{6}\.png$")
                save.reset_mock()
                self.assertFalse(w.screenshot_jobs)

    def test_refresh_keeps_selection(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        w.tree.selection_set(self.wifi.serial)
        w.show_devices([self.phone, self.wifi], 0)
        self.assertEqual(w.selected_device_silent(), self.wifi)
        w.show_devices([self.wifi], 0)
        self.assertEqual(w.selected_device_silent(), self.wifi)

    def test_recording_does_not_enable_input(self):
        w = self.ui
        w.audio.set(False)
        cmd = w.build_command(self.phone, RecordingSettings("a.mp4", "mp4", 30, True))
        self.assertIn("--no-control", cmd)
        self.assertNotIn("--no-audio", cmd)
        self.assertFalse(any(x.startswith(("--keyboard=", "--mouse=")) for x in cmd))
        self.assertIn("--no-audio", w.build_command(self.phone))

    def test_session_buttons_per_device(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        fake = Mock()
        fake.poll.return_value = None
        with patch.object(w, "launch_scrcpy", return_value=fake), patch.object(w, "remember_connection"):
            w.start_mirror()
            self.assertEqual(w.main_action.cget("text"), "停止投屏")
            w.tree.selection_set(self.wifi.serial)
            w.update()
            self.assertEqual(w.main_action.cget("text"), "开始投屏")
            self.assertNotIn(self.wifi.serial, w.processes)
        w.processes.clear()

    def test_dialog_lifecycle(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        for show in (w.open_utilities_panel, w.open_settings, w.open_wireless, w.open_pairing,
                     w.open_shortcut_settings, w.connect_wireless, w.test_wireless_connection,
                     lambda: w.open_recording_settings(self.phone)):
            show()
            w.update()
            for dialog in w.winfo_children():
                if isinstance(dialog, tk.Toplevel) and dialog != w.log_window:
                    dialog.destroy()
        w.set_action_busy("screenshot", True)
        w.set_action_busy("screenshot", False)
        self.assertTrue(w.capture_action.instate(["!disabled"]))

    def test_settings_navigation_and_save(self):
        w = self.ui
        w.open_settings()
        win = w.dialogs["设置"]
        self.addCleanup(win.destroy)
        self.addCleanup(w.keyboard_mode.set, w.keyboard_mode.get())

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)

        def find(label):
            w.update()
            return next(item for item in widgets(win) if item.winfo_ismapped()
                        and "text" in item.keys() and item.cget("text").strip() == label)

        with patch.dict(w.config_data), patch.object(w, "save_config") as save:
            find("电脑输入法选字").invoke()
            self.assertEqual(w.config_data["direct_keyboard"], "pc")
            save.assert_called_once()
            for tab, action in [("窗口与快捷键", "快捷键"), ("录制与工具", "工具路径"),
                                ("键盘与鼠标", "手机输入法选字")]:
                find(tab).invoke()
                self.assertGreater(find(action).winfo_width(), 1)
                done = find("完成")
                self.assertGreaterEqual(done.winfo_height(), done.winfo_reqheight())

    def test_settings_reuses_and_restores_window(self):
        w = self.ui
        w.open_settings()
        w.update()
        first = w.dialogs["设置"]
        first.withdraw()
        for _ in range(5):
            w.open_settings()
        w.update()
        self.assertEqual(first.state(), "normal")
        self.assertEqual([d for d in w.winfo_children() if isinstance(d, tk.Toplevel)
                          and d.title() == "设置"], [first])
        first.destroy()
        self.assertNotIn("设置", w.dialogs)
        w.open_settings()
        self.assertIsNot(w.dialogs["设置"], first)
        w.dialogs["设置"].destroy()

    def test_app_picker_search_and_open_only_selected_device(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)
        with patch("mirrordesk.app_projection.fetch_apps", return_value=(35, {"org.test.first": ("First", False),
                "org.test.clock": ("时钟", True)})), patch("mirrordesk.app_projection.launch") as launch, \
                patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
            w.quick_buttons[0][0].invoke()
            w.update()
            win = w.dialogs["应用投屏", self.phone.serial]
            try:
                controls = list(widgets(win))
                edit = next(x for x in controls if isinstance(x, app.ttk.Entry))
                tree = next(x for x in controls if isinstance(x, app.ttk.Treeview))
                button = next(x for x in controls if isinstance(x, app.ttk.Button) and x.cget("text") == "独立窗口")
                self.assertEqual(len(tree.get_children()), 2)
                edit.insert(0, "unknown")
                self.assertTrue(button.instate(["disabled"]))
                edit.delete(0, "end")
                edit.insert(0, "时钟")
                self.assertEqual(tree.selection(), ("org.test.clock",))
                button.invoke()
                launch.assert_called_once_with(w, self.phone.serial, "org.test.clock", "时钟", 35)
            finally:
                if win.winfo_exists():
                    win.destroy()

    def test_keyboard_actions_follow_text(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.open_keyboard()
        try:
            w.update()
            self.assertTrue(w.keyboard_clear.instate(["disabled"]))
            w.keyboard_editor.insert("1.0", "中文")
            w.update()
            self.assertTrue(w.keyboard_clear.instate(["!disabled"]))
            w.keyboard_clear.invoke()
            w.update()
            self.assertEqual(w.keyboard_editor.get("1.0", "end-1c"), "")
            self.assertTrue(w.keyboard_clear.instate(["disabled"]))
            self.assertEqual(w.keyboard_clear.winfo_height(), w.keyboard_submit.winfo_height())
        finally:
            w.keyboard_window.destroy()

    @unittest.skipUnless(os.name == "nt", "Windows input method")
    def test_keyboard_composition_font_scales_and_restores(self):
        import ctypes
        mw = app.mirror_window
        w = self.ui
        w.show_devices([self.phone], 0)
        w.open_keyboard()
        try:
            editor = w.keyboard_editor
            w.focus_force()
            w.update()

            def current_font():
                hwnd = editor.winfo_id()
                context = mw.imm.ImmGetContext(hwnd)
                if not context:
                    self.skipTest("No input context")
                try:
                    font = mw.LogFont()
                    if not mw.imm.ImmGetCompositionFontW(context, ctypes.byref(font)):
                        self.skipTest("No composition font available")
                    return font.face, font.height
                finally:
                    mw.imm.ImmReleaseContext(hwnd, context)

            initial = current_font()
            editor.focus_force()
            w.update()
            self.assertEqual(current_font(), (app.FONT, -editor.winfo_pixels("12p")))
            w.focus_force()
            w.update()
            self.assertEqual(current_font(), initial)
        finally:
            w.keyboard_window.destroy()

    def test_phone_actions_follow_selection(self):
        w = self.ui
        with patch.object(w, "run_device_command") as run:
            w.phone_action("通知栏")
            run.assert_not_called()
            w.show_devices([self.phone, self.wifi], 0)
            w.phone_action("通知栏")
            self.assertEqual(run.call_args.args, (self.phone, ["shell", "cmd", "statusbar", "expand-notifications"]))
            complete = run.call_args.kwargs["callback"]
            w.tree.selection_set(self.wifi.serial)
            w.update_selection()
            w.phone_action("暂停")
            self.assertEqual(run.call_args.args, (self.wifi, ["shell", "cmd", "media_session", "dispatch", "pause"]))
            run.call_args.kwargs["callback"](0, "Permission denied")
            complete(0, "")
            self.assertIn("未能执行“暂停”", w.status.cget("text"))

    def test_low_latency_profile_preserves_auto_default(self):
        w = self.ui
        original = w.preset.get()
        self.assertTrue(original.startswith("自动"))
        try:
            for preset, size, fps, rate in zip(PRESETS, ["1280", "1280", "1920"], ["30", "60", "60"], ["4M", "5M", "8M"]):
                w.preset.set(preset)
                command = w.build_command(self.phone)
                self.assertEqual(command[command.index("--max-size")+1], size)
                self.assertEqual(command[command.index("--max-fps")+1], fps)
                self.assertEqual(command[command.index("--video-bit-rate")+1], rate)
                self.assertNotIn("--video-buffer", command)
        finally:
            w.preset.set(original)

    def test_shortcut_capture_conflict_clear_and_reset(self):
        w = self.ui
        saved = w.config_data["shortcuts"]
        state = w.state()
        w.deiconify()
        w.open_shortcut_settings()
        d = w.dialogs["shortcuts"]
        try:
            w.update()
            items = d.winfo_children()[0].winfo_children()
            entries = [item for item in items if item.winfo_class() == "TEntry"]
            save = next(item for item in items if item.winfo_class() == "TButton" and item.cget("text") == "保存")
            reset = next(item for item in items if item.winfo_class() == "TButton" and item.cget("text") == "恢复默认")
            reset.invoke()
            entry = entries[list(app.SHORTCUTS).index("back")]
            entry.focus_force()
            w.update()
            entry.event_generate("<F4>")
            self.assertEqual(entry.get(), "未设置")
            entry.event_generate("<Control-r>")
            self.assertEqual(entry.get(), "Ctrl+R")
            save.invoke()
            self.assertTrue(d.winfo_exists())
            entry.event_generate("<BackSpace>")
            self.assertEqual(entry.get(), "未设置")
            entry.event_generate("<Control-Shift-G>")
            with patch.object(w, "save_config"):
                save.invoke()
            self.assertIn(("back", 6, 71), w.projection_keys.bindings)
            self.assertEqual(app.shortcut_code("<Control-Shift-s>"), (6, 83))
        finally:
            if d.winfo_exists():
                d.destroy()
            w.config_data["shortcuts"] = saved
            w.configure_shortcuts(silent=True)
            w.state(state)

    def test_phone_keys_use_video_and_fall_back_to_adb(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        video = Mock()
        video.poll.return_value = None
        with patch.dict(w.processes, {self.phone.serial: video}), \
                patch.object(app.mirror_window, "find_window", return_value=123) as find, \
                patch.object(app.mirror_window, "_shortcut", return_value=True) as shortcut, \
                patch.object(w, "run_device_command") as run:
            for code, vk in ((3, 72), (4, 66), (187, 83), (24, 38), (25, 40)):
                w.send_keyevent(code)
                find.assert_called_with(video)
                shortcut.assert_called_with(123, [0x12, vk])
            run.assert_not_called()
            find.return_value = None
            w.send_keyevent(4)
            self.assertEqual(run.call_args.args, (self.phone, ["shell", "input", "keyevent", "4"]))

    def test_playback_immediate_feedback_and_correction(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.set_media_icon(False)
        with patch.object(w, "run_device_command") as run:
            old = w.media_version
            w.media_buttons[1].invoke()
            self.assertIs(w.media_playing, True)
            w.media_result(old, False)
            self.assertIs(w.media_playing, True)
            run.call_args.kwargs["callback"](0, "")
            w.media_result(w.media_version, False)
            self.assertIs(w.media_playing, True)
            w.media_grace = 0
            w.media_result(w.media_version, False)
            self.assertIs(w.media_playing, False)
            w.phone_action("播放")
            self.assertIs(w.media_playing, True)
            run.call_args.kwargs["callback"](1, "denied")
            self.assertIs(w.media_playing, False)
            w.phone_action("播放/暂停")
            first = run.call_args.kwargs["callback"]
            w.phone_action("播放/暂停")
            self.assertIs(w.media_playing, False)
            first(1, "")
            self.assertIs(w.media_playing, False)

    def test_custom_quick_rows_and_media_group(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        defaults = [list(row) for row in QUICK_DEFAULTS]
        with patch.dict(w.config_data), patch.object(w, "save_config") as save:
            try:
                w.open_settings()
                win = w.dialogs["设置"]
                def widgets(parent):
                    for child in parent.winfo_children():
                        yield child
                        yield from widgets(child)

                def find(label):
                    w.update()
                    return next(t for t in widgets(win) if t.winfo_ismapped()
                                and "text" in t.keys() and t.cget("text").strip() == label)

                find("主页图标").invoke()
                with patch.object(tk.Menu, "tk_popup"):
                    find("添加").invoke()
                    menu = win._quick_menu
                    group = w.nametowidget(menu.entrycget(0, "menu"))
                    self.assertEqual(group.entrycget(1, "label").strip(), "局部投屏")
                    group.invoke(1)
                self.assertEqual(w.quick_rows[0], defaults[0]+["crop"])
                w.replace_quick(1, 4, "keyboard")
                self.assertEqual([len(row) for row in w.quick_rows], [5, 5])
                self.assertEqual(len(w.media_buttons), 3)
                w.geometry(f"{w.px(800)}x{w.px(540)}")
                w.update()
                for button, _ in w.quick_buttons:
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                w.replace_quick(0, 0, "media")
                self.assertEqual(w.quick_rows[1][3], "apps")
                self.assertEqual(w.quick_rows[0][0], "media")
                w.replace_quick(0, 0, None)
                self.assertFalse(w.media_buttons)
                w.set_media_icon(True)
                w.replace_quick(0, 4, "media")
                self.assertEqual(w.media_buttons[1].cget("image")[0], str(w.playback_icons[True][0]))
                self.assertEqual(quick_layout(w.config_data["quick_rows"], w.quick_actions), w.quick_rows)
                self.assertTrue(save.called)
                find("恢复默认布局").invoke()
                self.assertEqual(w.quick_rows, defaults)
            finally:
                if "设置" in w.dialogs:
                    w.dialogs["设置"].destroy()
                w.save_quick(defaults)

    def test_quick_layout_rejects_unknown_and_overflow(self):
        actions = self.ui.quick_actions
        self.assertEqual(quick_layout([None, []], actions), [list(row) for row in QUICK_DEFAULTS])
        self.assertEqual(quick_layout([["apps", {}, "files", "install", "info", "media", "home"],
                                      ["apps", "unknown", "back"]], actions),
                         [["apps", "files", "install", "info", "media"], ["back"]])

    def test_media_buttons(self):
        w = self.ui
        previous, toggle, following = w.media_buttons
        self.assertTrue(all(not b.cget("text") and b.cget("image") and b.instate(["disabled"])
                            for b in w.media_buttons))
        self.assertNotIn("键盘输入", [b.cget("text") for b, _ in w.quick_buttons])
        self.assertEqual(w.quick_buttons[0][0].cget("text"), "应用投屏")
        with patch.object(w, "run_device_command") as run:
            w.show_devices([self.phone, self.wifi], 0)
            previous.invoke()
            self.assertEqual(run.call_args.args, (self.phone, ["shell", "cmd", "media_session", "dispatch", "previous"]))
            w.tree.selection_set(self.wifi.serial)
            w.update_selection()
            toggle.invoke()
            self.assertEqual(run.call_args.args, (self.wifi, ["shell", "cmd", "media_session", "dispatch", "play-pause"]))
            following.invoke()
            self.assertEqual(run.call_args.args, (self.wifi, ["shell", "cmd", "media_session", "dispatch", "next"]))
            w.show_devices([], 0)
            toggle.invoke()
            self.assertEqual(run.call_count, 3)

    def test_media_icon_uses_current_phone_and_rejects_late_results(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        toggle = w.media_buttons[1]
        unknown = toggle.cget("image")
        w.media_result(w.media_version, True)
        pause = toggle.cget("image")
        self.assertNotEqual(pause, unknown)
        w.media_result(w.media_version, False)
        play = toggle.cget("image")
        self.assertNotIn(play, (pause, unknown))
        old = w.media_version
        w.tree.selection_set(self.wifi.serial)
        w.update_selection()
        w.media_result(old, True)
        self.assertEqual(toggle.cget("image"), unknown)
        w.media_result(w.media_version, True)
        self.assertEqual(toggle.cget("image"), pause)
        w.show_devices([], 0)
        self.assertEqual(toggle.cget("image"), unknown)
        self.assertIsNone(w.media_timer)

    def test_send_requires_authorized_device_and_files(self):
        w = self.ui
        self.assertFalse(w.send_files(["not-a-file"]))
        w.show_devices([self.phone], 0)
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(w.send_files([folder]))
            paths = [str(Path(folder) / name) for name in ("测试 1.txt", "文件 2.png")]
            for path in paths:
                Path(path).touch()
            with patch.object(app.threading, "Thread") as job, patch.object(w, "after") as after, \
                    patch.object(app.CommandRunner, "run", return_value=(0, "")) as run:
                self.assertTrue(w.send_files(paths))
                self.assertFalse(w.send_files(paths))
                job.call_args.kwargs["target"]()
                calls = [c.args[0] for c in run.call_args_list]
                self.assertEqual(len(calls), 4)
                for path, push, verify in zip(paths, calls[::2], calls[1::2]):
                    self.assertEqual(push[:-1], [w.adb, "-s", "abc", "push", path])
                    self.assertRegex(push[-1], r"^/sdcard/Download/\.mirrordesk-[a-f0-9]{32}$")
                    self.assertEqual(verify[:-1], [w.adb, "-s", "abc", "shell"])
                    self.assertIn(push[-1], verify[-1])
                    self.assertIn("stat -c %s", verify[-1])
                    self.assertIn("/sdcard/Download/" + Path(path).name, verify[-1])
                after.call_args.args[1]()
                self.assertNotIn("file_transfer", w.busy)

    def test_camera_dialog_requires_explicit_start_and_driver(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        with patch.object(phone_camera, "has_driver", return_value=False), \
             patch.object(phone_camera, "Session") as session:
            phone_camera.open_camera(w)
            dialog = w.dialogs["摄像头投屏"]
            try:
                controls = dialog.winfo_children()[0].winfo_children()
                controls += [child for widget in controls for child in widget.winfo_children()]
                start = next(x for x in controls if x.winfo_class() == "TButton" and x.cget("text") == "开始预览")
                session.assert_not_called()
                check = next(x for x in controls if x.winfo_class() == "TCheckbutton" and "OBS" in x.cget("text"))
                check.invoke()
                start.invoke()
                session.assert_not_called()
                check.invoke()
                session.return_value.events.empty.return_value = True
                session.return_value.thumbnail = None
                start.invoke()
                session.assert_called_once_with(w, self.phone.serial, "back", "1280x720", False, None, False)
                session.return_value.thread.start.assert_called_once()
            finally:
                dialog.destroy()
                w.camera_session = None
            session.return_value.cancel.assert_called_once()

    def test_mini_placement_and_memory(self):
        work = (-1600, 0, 0, 900)
        for corner in web_view.CORNERS[1:]:
            options = dict(width=250, corner=corner)
            x, y, w, h = web_view.mini_bounds(work, .5, options)
            self.assertEqual((w,h), (250,508))
            self.assertEqual(x, -1590 if "左" in corner else -260)
            self.assertEqual(y, 10 if "上" in corner else 382)
            self.assertGreater(web_view.mini_bounds(work, .5, options, True)[2], w)
        options = dict(width=360, corner="自由", x=-900, y=120, passthrough=True)
        config = Mock(config_data={"mini_windows":{"abc":options}})
        saved = web_view.mini_options(config,"abc")
        self.assertFalse(saved["passthrough"])
        self.assertEqual(web_view.mini_bounds(work, 2, saved), (-900,120,360,188))

    def test_video_region_ignores_static_ui(self):
        from PIL import Image
        first = Image.new("RGB", (400, 800))
        second = first.copy()
        second.paste("white", (20, 20, 40, 30))
        self.assertIsNone(app.shot_editor.video_region(first, second))
        second.paste((160, 160, 160), (0, 120, 400, 345))
        x,y,r,b = app.shot_editor.video_region(first, second)
        self.assertEqual((x,r), (0,400))
        self.assertLessEqual(abs(y-120)+abs(b-345), 2)

    def test_mini_settings_and_session(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.mini_settings()
        win = w.dialogs["迷你悬浮窗 · " + self.phone.serial]
        win.destroy()
        proc = Mock()
        proc.poll.return_value = None
        with patch.dict(w.processes,{self.phone.serial:proc}), patch.object(app.mirror_window,"EmbeddedVideo") as video, \
             patch.object(app.mirror_window,"window_bounds",return_value=((0,0,360,720),(0,0,1600,900))):
            video.return_value.ratio = .5
            page = web_view.MiniView(w, proc, 123, Mock())
            try:
                w.update()
                self.assertTrue(page.window.overrideredirect())
                self.assertTrue(page.slot.winfo_ismapped())
                video.return_value.mount.assert_called_once_with(page.slot)
            finally:
                page.destroy()
            video.return_value.detach.assert_called_once()

    def test_region_projection_only(self):
        w = self.ui
        self.assertIsNone(w.crop_bounds([0, 0, 20, 20], 100, 200, 0))
        self.assertEqual(w.crop_bounds([300, 200, 100, 60], 600, 400, 1), "140:200:60:100")
        with patch.dict(w.crops, {self.phone.serial: "200:400:0:0"}):
            self.assertIn("200:400:0:0", w.build_command(self.phone))
            self.assertNotIn("--crop", w.build_command(self.wifi))
            self.assertNotIn("--crop", w.build_command(self.phone, RecordingSettings("a.mp4","mp4",30,False)))

    def test_landscape_crop_android17_and_tablet(self):
        w = self.ui
        info = "Physical size: 1200x2608\n    mCurrentOrientation=1"
        self.assertEqual(w.crop_rotation(info), 1)
        for raw in (info, "Physical size: 1200x2608", "SurfaceOrientation: 3",
                    "Physical size: 1440x3120\nOverride size: 1200x2608\nmCurrentOrientation=0"):
            turn = w.crop_rotation(raw, (2608, 1200))
            self.assertEqual(w.crop_bounds([1600, 200, 2240, 680], 2608, 1200, turn), "480:640:200:1600")
            self.assertEqual(w.crop_bounds([2608, 1200, 448, 0], 2608, 1200, turn), "1200:2160:0:448")
        self.assertEqual(w.crop_rotation("Physical size: 2560x1600", (2560, 1600)), 0)
        self.assertEqual(w.crop_bounds([1600, 200, 2240, 680], 2608, 1200, 2), "640:480:1600:200")
        with self.assertRaises(ValueError):
            w.crop_rotation("", (2608, 1200))

    def test_cancel_expanding_a_shared_region_keeps_original_process(self):
        w, serial = self.ui, self.phone.serial
        proc = Mock(active_crop="400:200:0:0")
        proc.poll.return_value = None
        with patch.dict(w.processes, {serial: proc}), patch.dict(w.crops, {serial: proc.active_crop}), \
             patch.object(app.desktop_share, "active", return_value=True), \
             patch.object(app.messagebox, "askokcancel", return_value=False) as confirm, \
             patch.object(app.mirror_window, "close_video") as close:
            w.change_region(proc, None)
            confirm.assert_called_once()
            close.assert_not_called()
            self.assertNotIn(proc, w.stopping)
            self.assertEqual(w.crops[serial], proc.active_crop)

    def test_failed_crop_switch_rolls_back_only_once(self):
        import io
        w, serial = self.ui, self.phone.serial
        w.show_devices([self.phone], 0)
        original, cropped, restored = Mock(), Mock(), Mock()
        for proc in (original, cropped, restored):
            proc.stdout = io.BytesIO()
            proc.wait.return_value = 1
            proc.poll.return_value = None
        original.active_crop = None
        cropped.active_crop = region = "480:640:200:1600"
        with patch.dict(w.processes, {serial: original}), patch.dict(w.crops), \
             patch.object(app.mirror_window, "close_video"), patch.object(w, "start_mirror") as launch:
            launch.side_effect = lambda: w.processes.update({serial: cropped if serial in w.crops else restored})
            w.change_region(original, region)
            w.read_process_output(original, serial)
            w.update()
            self.assertIs(w.processes[serial], cropped)
            w.read_process_output(cropped, serial)
            w.update()
            self.assertNotIn(serial, w.crops)
            self.assertIs(w.processes[serial], restored)
            w.read_process_output(restored, serial)
            w.update()
            self.assertEqual(launch.call_count, 2)

    def test_landscape_selection_to_scrcpy(self):
        from PIL import Image
        w = self.ui
        w.show_devices([self.phone], 0)
        png = app.shot_editor.encode(Image.new("RGB", (2608, 1200)))
        with patch.dict(w.crops), patch.object(app.CommandRunner, "run", return_value=(
                0, "Physical size: 1200x2608\nmCurrentOrientation=1")), \
             patch.object(app.subprocess, "run", return_value=Mock(stdout=png)), \
             patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
            w.open_crop()
            win = w.dialogs["局部投屏 · " + self.phone.serial]
            self.addCleanup(lambda: win.winfo_exists() and win.destroy())
            w.update()
            body = win.winfo_children()[0]
            canvas = next(t for t in body.winfo_children() if isinstance(t, tk.Canvas))
            canvas.event_generate("<Button-1>", x=canvas.winfo_width()*3//4, y=0)
            canvas.event_generate("<ButtonRelease-1>", x=canvas.winfo_width(), y=canvas.winfo_height())
            apply = next(b for t in body.winfo_children() for b in t.winfo_children()
                         if b.cget("text") == "应用选区")
            apply.invoke()
            args = w.build_command(self.phone)
            width, height, x, y = map(int, args[args.index("--crop")+1].split(":"))
            self.assertGreater(y, 1900)
            self.assertLessEqual(x+width, 1200)
            self.assertLessEqual(y+height, 2608)

    def test_home_mouse_press_avoids_focus_ring(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.update()
        button = w.quick_buttons[4][0]
        with patch.object(w, "send_keyevent") as send:
            button.focus_force()
            w.update()
            self.assertTrue(button.instate(["focus"]))
            button.event_generate("<ButtonPress-1>", x=8, y=8)
            w.update()
            self.assertTrue(button.instate(["pressed", "!focus"]))
            button.event_generate("<ButtonRelease-1>", x=8, y=8)
            w.update()
            send.assert_called_once_with(4)
            w.focus_force()
            w.event_generate("<Tab>")
            w.update()
            self.assertIsNot(w.focus_get(), w)

    @unittest.skipUnless(os.name == "nt", "Windows video placement")
    def test_crop_opens_next_to_video_without_launcher(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        state = w.state()
        proc = Mock()
        proc.poll.return_value = None
        with patch.dict(w.processes, {self.phone.serial: proc}), patch.object(app.threading, "Thread"), \
             patch.object(app.mirror_window, "find_window", return_value=42), \
             patch.object(app.mirror_window, "window_bounds", return_value=((50, 60, 350, 660), (0, 0, 1600, 900))), \
             patch.object(app.mirror_window, "dialog_area", return_value=(0, 0, 1600, 900, 16, 48)):
            w.withdraw()
            try:
                w.open_crop()
                w.update()
                win = w.dialogs["局部投屏 · " + self.phone.serial]
                self.assertTrue(win.winfo_viewable())
                self.assertGreater(win.winfo_rootx(), 350)
                self.assertFalse(win.transient())
                win.withdraw()
                w.open_crop()
                w.update()
                self.assertTrue(win.winfo_viewable())
                self.assertEqual(w.state(), "withdrawn")
            finally:
                w.dialogs["局部投屏 · " + self.phone.serial].destroy()
                w.state(state)

    @unittest.skipUnless(os.name == "nt", "Windows device dialogs")
    def test_device_tools_reopen_independently_of_main(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        state = w.state()
        proc = Mock()
        proc.poll.return_value = None
        with patch.dict(w.processes, {self.phone.serial: proc}), \
             patch.object(app.mirror_window, "find_window", return_value=42), \
             patch.object(app.mirror_window, "_shortcut", return_value=True), \
             patch.object(app.mirror_window, "window_bounds", return_value=((50, 60, 350, 660), (0, 0, 1600, 900))), \
             patch.object(app.mirror_window, "dialog_area", return_value=(0, 0, 1600, 900, 16, 48)):
            w.withdraw()
            try:
                for show, title in ((w.mini_settings, "迷你悬浮窗 · " + self.phone.serial),
                                    (w.open_performance, "性能监测 · " + self.phone.serial),
                                    (lambda: phone_camera.open_camera(w), "摄像头投屏")):
                    show()
                    w.update()
                    dialog = w.dialogs[title]
                    self.assertFalse(dialog.transient())
                    self.assertTrue(dialog.winfo_viewable())
                    self.assertGreater(dialog.winfo_rootx(), 350)
                    dialog.withdraw()
                    show()
                    w.update()
                    self.assertTrue(dialog.winfo_viewable())
                    self.assertEqual(w.state(), "withdrawn")
                    dialog.destroy()
            finally:
                w.state(state)

    def test_dialogs_fit_above_taskbar(self):
        from PIL import Image
        w = self.ui
        w.show_devices([self.phone], 0)
        png = app.shot_editor.encode(Image.new("RGB", (900, 1920)))
        with patch.object(app.mirror_window, "dialog_area", return_value=(0, 0, 1366, 710, 16, 48)), \
             patch.object(w, "winfo_rooty", return_value=450):
            w.open_performance()
            perf = w.dialogs["性能监测 · " + self.phone.serial]
            try:
                w.update()
                self.assertGreaterEqual(perf.winfo_height(), perf.winfo_reqheight())
                self.assertLessEqual(perf.winfo_rooty()+perf.winfo_height(), 710)
            finally:
                perf.destroy()
            with patch.object(app.CommandRunner, "run", return_value=(0, "SurfaceOrientation: 0")), \
                 patch.object(app.subprocess, "run", return_value=Mock(stdout=png)), \
                 patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
                w.open_crop()
            crop = w.dialogs["局部投屏 · " + self.phone.serial]
            try:
                w.update()
                self.assertGreaterEqual(crop.winfo_height(), crop.winfo_reqheight())
                self.assertLessEqual(crop.winfo_rooty()+crop.winfo_height(), 710)
            finally:
                crop.destroy()
            win = tk.Toplevel(w)
            try:
                editor = app.shot_editor.Editor(w, win, "test.png", png)
                w.update()
                self.assertTrue(editor.status.winfo_ismapped())
                self.assertLessEqual(win.winfo_rooty()+win.winfo_height(), 710)
            finally:
                win.destroy()

    def test_monitor_starts_without_polling(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        proc = Mock()
        proc.poll.return_value = None
        with patch.dict(w.processes, {self.phone.serial: proc}), patch.object(app.mirror_window, "find_window", return_value=1), \
             patch.object(app.mirror_window, "_shortcut", return_value=True) as shortcut, patch.object(app.CommandRunner, "run") as adb:
            w.open_performance()
            w.dialogs["性能监测 · " + self.phone.serial].destroy()
            self.assertEqual(shortcut.call_count, 2)
            adb.assert_not_called()

    def test_picture_transfer_does_not_replace_existing(self):
        runner = Mock()
        runner.run.return_value = (0, "")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "图片 1.png"
            path.write_bytes(b"abc")
            self.ui.push_file(runner, "abc", path, pictures=True)
            check = runner.run.call_args.args[0][-1]
            self.assertIn("/sdcard/Pictures/", check)
            self.assertIn("mv -n", check)
            self.assertIn("MEDIA_SCANNER_SCAN_FILE", check)

    def test_device_extensions_target_clicked_row(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        w.update()
        with patch.object(tk.Menu, "tk_popup"), patch.object(phone_camera, "open_camera") as camera:
            w.device_menu(self.wifi.serial)
            self.assertEqual(w._device_menu.entrycget(2, "label").strip(), "摄像头投屏")
            with patch("mirrordesk.desktop_share.toggle") as share:
                w.tree.selection_set(self.phone.serial)
                self.assertEqual(w._device_menu.entrycget(3, "label").strip(), "远程分享")
                w._device_menu.invoke(3)
                share.assert_called_once_with(w)
                self.assertEqual(w.selected_device_silent().serial, self.wifi.serial)
            w.tree.selection_set(self.phone.serial)
            w._device_menu.invoke(2)
            camera.assert_called_once_with(w)
            self.assertEqual(w.selected_device_silent().serial, self.wifi.serial)
            w.show_devices([self.phone], 0)
            w._device_menu.invoke(2)
            camera.assert_called_once()

    def test_toolbox_tracks_selection_and_availability(self):
        w = self.ui
        w.open_utilities_panel()
        try:
            self.assertTrue(all(b.instate(["disabled"]) for b, _ in w.utility_buttons))
            w.show_devices([self.phone, self.wifi], 0)
            self.assertIn(self.phone.serial, w.utility_device.cget("text"))
            w.tree.selection_set(self.wifi.serial)
            w.update_selection()
            self.assertIn(self.wifi.serial, w.utility_device.cget("text"))
            names = {b.cget("text") for b, _ in w.utility_buttons}
            self.assertIn("发送文件", names)
            self.assertIn("通知栏", names)
            self.assertFalse(names & {"主窗口全屏", "主窗口置顶"})
            self.assertFalse(hasattr(w, "file_drop_hint"))
            w.set_action_busy("file_transfer", True)
            w.show_devices([], 0)
            w.set_action_busy("file_transfer", False)
            self.assertTrue(all(b.instate(["disabled"]) for b, _ in w.utility_buttons))
        finally:
            w.utilities_window.destroy()

    def test_return_to_video_and_fullscreen_shortcut(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        def layout():
            w.update_idletasks()
            return [(b.winfo_rooty(), b.winfo_height()) for b, _ in w.quick_buttons]
        before = layout()
        with patch.object(w, "fullscreen_changed") as toggle:
            w.toggle_video_fullscreen()
            toggle.assert_not_called()
            process = Mock()
            process.poll.return_value = None
            with patch.dict(w.processes, {self.phone.serial: process}), \
                    patch.object(app.mirror_window, "find_window", return_value=321), \
                    patch.object(app.mirror_window, "bring_forward") as bring:
                w.update_actions()
                self.assertTrue(w.restore_action.winfo_manager())
                self.assertEqual(layout(), before)
                w.activate_device()
                bring.assert_called_once_with(321)
                w.toggle_video_fullscreen()
                toggle.assert_called_once()
            w.update_actions()
            self.assertFalse(w.restore_action.winfo_manager())
            self.assertEqual(layout(), before)
            self.assertFalse(w.sidebar.bars)

    def test_file_browser_navigation_and_search(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        self.assertEqual(w.phone_entries("z.jpg\nA B/\n图集/\na.png"), [
            ("A B", True), ("图集", True), ("a.png", False), ("z.jpg", False)])
        self.assertEqual(w.phone_entries("A B/\na.png\nZ.JPG", ".jpg"), [("Z.JPG", False)])
        def children(parent):
            for child in parent.winfo_children():
                yield child
                yield from children(child)
        with patch.object(app.threading, "Thread") as job, patch.object(app.CommandRunner, "run") as run:
            w.open_file_browser()
            dialog = next(t for t in w.winfo_children() if isinstance(t, tk.Toplevel) and t != w.log_window)
            try:
                def finish(data):
                    run.return_value = (0, data)
                    job.call_args.kwargs["target"]()
                    w.update()
                finish("图集/\n文档.txt")
                listing = next(x for x in children(dialog) if isinstance(x, app.ttk.Treeview))
                listing.selection_set("0")
                w.update()
                next(x for x in children(dialog) if isinstance(x, app.ttk.Button)
                     and x.cget("text") == "打开文件夹").invoke()
                finish("图 1.png")
                self.assertIn("/sdcard/Download/图集", run.call_args.args[0][-1])
                self.assertEqual(listing.item("0", "values")[0], "图 1.png")
            finally:
                dialog.destroy()

    def test_direct_keyboard_independent_of_mouse_and_recording(self):
        w = self.ui
        try:
            self.assertEqual(w.keyboard_mode.get(), "phone")
            self.assertTrue(w.direct_client().is_file())
            for mode in ("pc", "phone", "keys"):
                w.keyboard_mode.set(mode)
                cmd = w.build_command(self.phone)
                self.assertEqual(cmd[0], w.scrcpy if mode == "keys" else str(w.direct_client()))
                self.assertEqual("--prefer-text" in cmd, mode == "pc")
                self.assertIn("--keyboard=uhid" if mode == "phone" else "--keyboard=sdk", cmd)
                self.assertIn("--mouse=sdk", cmd)
                record = w.build_command(self.phone, RecordingSettings("a.mp4", "mp4", 30, False))
                self.assertEqual(record[0], w.scrcpy)
                self.assertFalse(any(x.startswith(("--keyboard=", "--mouse=", "--prefer-text")) for x in record))
            w.control_mode.set("HID")
            w.keyboard_mode.set("pc")
            cmd = w.build_command(self.phone)
            self.assertIn("--mouse=uhid", cmd)
            self.assertIn("--keyboard=sdk", cmd)
            self.assertIn("--prefer-text", cmd)
            w.save_controls()
            self.assertEqual(w.config_data["direct_keyboard"], "pc")
            self.assertTrue(w.config_data["hid_mouse"])
        finally:
            w.control_mode.set("系统 API（默认）")
            w.keyboard_mode.set("phone")
            w.config_data.pop("hid_mouse", None)
            w.config_data.pop("direct_keyboard", None)

    def test_failed_remote_verification_does_not_report_success(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"where's 我的 file.txt"
            path.write_bytes(b"contents")
            runner = Mock()
            runner.run.side_effect = [(0, "ok"), (1, ""), (0, "")]
            code, _ = self.ui.push_file(runner, "abc", path)
            self.assertNotEqual(code, 0)
            push, verify, remove = [c.args[0] for c in runner.run.call_args_list]
            self.assertIn(app.shlex.quote("/sdcard/Download/" + path.name), verify[-1])
            self.assertEqual(remove[-3:], ["rm", "-f", push[-1]])

    @unittest.skipUnless(os.name == "nt", "Windows positions")
    def test_keyboard_remembers_move_and_ignores_minimize(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        try:
            w.open_keyboard()
            w.update()
            w.keyboard_window.geometry("+160+220")
            w.update()
            w.remember_keyboard()
            expected = w.config_data["keyboard_position"]
            w.keyboard_window.iconify()
            w.update()
            w.remember_keyboard()
            w.keyboard_window.destroy()
            w.open_keyboard()
            w.update()
            handle = app.mirror_window.user.GetAncestor(w.keyboard_window.winfo_id(), 2)
            self.assertEqual(app.mirror_window.normal_position(handle), expected)
        finally:
            w.keyboard_window.destroy()
            w.config_data.pop("keyboard_position", None)

    @unittest.skipUnless(os.name == "nt", "Windows positions")
    def test_remember_video_only_normal_window_per_device(self):
        w = self.ui
        p = Mock(pid=11)
        p.poll.return_value = None
        w.processes["abc"] = p
        remembered = w.config_data["video_positions"]
        remembered["abc"] = [50, 60]
        try:
            with patch.object(app.mirror_window, "find_window", return_value=234), \
                 patch.object(app.mirror_window, "normal_position", side_effect=[[120, 40], [100, 80], None]), \
                 patch.object(app.mirror_window, "restore_position", return_value=True) as restore:
                for _ in range(3):
                    w.remember_video("abc", p)
                restore.assert_called_once_with(234, [50, 60])
                self.assertEqual(remembered["abc"], [100, 80])
        finally:
            remembered.clear()
            w.processes.clear()

    def test_keyboard_is_independent(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        w.open_keyboard()
        try:
            w.update()
            self.assertFalse(w.keyboard_window.transient())
            self.assertAlmostEqual(float(w.keyboard_window.attributes("-alpha")), .85)
            w.iconify()
            w.update()
            self.assertTrue(w.keyboard_window.winfo_ismapped())
            self.assertEqual(w.keyboard_window.state(), "normal")
        finally:
            w.deiconify()
            w.keyboard_window.destroy()

    def test_restore_raises_without_permanent_topmost(self):
        mw = app.mirror_window
        with patch.object(mw, "user", create=True) as user:
            user.GetWindowLongW.return_value = 0
            user.IsIconic.return_value = False
            user.GetForegroundWindow.return_value = 99
            mw.raise_restored_video(42)
            user.SetForegroundWindow.assert_called_once_with(42)
            self.assertEqual([c.args[1] for c in user.SetWindowPos.call_args_list], [0, -1, -2])
            user.SetWindowPos.reset_mock()
            user.GetWindowLongW.return_value = 8
            mw.raise_restored_video(42)
            self.assertEqual([c.args[1] for c in user.SetWindowPos.call_args_list], [0])

    def test_f4_settings_and_session_scope(self):
        w = self.ui
        keys = w.projection_keys
        self.assertTrue(w.f4_enabled.get())
        process = Mock()
        process.poll.return_value = None
        with patch.object(app.mirror_window, "find_window", return_value=123) as find, \
             patch.object(app.mirror_window, "minimize") as minimize, \
             patch.object(app.mirror_window, "bring_forward") as bring, \
             patch.object(app.mirror_window, "user", create=True) as user:
            keys.apply(process, False)
            find.assert_not_called()
            keys.targets = (process,)
            try:
                user.IsIconic.return_value = False
                keys.apply(process, False)
                minimize.assert_called_once_with(123)
                user.IsIconic.return_value = True
                keys.apply(process, False)
                bring.assert_called_once_with(123)
                w.f4_enabled.set(False)
                keys.configure()
                self.assertFalse(w.config_data["f4_enabled"])
                keys.apply(process, False)
                bring.assert_called_once()
                with patch.object(keys, "enter") as enter, patch.object(app.mirror_window, "fullscreen_state", return_value=False):
                    keys.apply(process, True)
                    enter.assert_called_once_with(process)
            finally:
                keys.pending = None
                keys.targets = ()
                w.f4_enabled.set(True)
                keys.configure()

    def test_web_taskbar_identity_lifetime(self):
        w = self.ui
        with patch.object(app.mirror_window, "EmbeddedVideo") as video, \
             patch.object(app.mirror_window, "window_bounds", return_value=((0,0,360,720),(0,0,1920,1200))), \
             patch.object(app.mirror_window, "set_taskbar_group") as group:
            video.return_value.ratio = .48
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                group.assert_called_once_with(page.window, "MirrorDesk.WebView")
            finally:
                page.destroy()
            group.assert_called_with(page.window, None)

    def test_web_templates_fit_one_page_after_resize(self):
        w = self.ui
        with patch.object(app.mirror_window, "EmbeddedVideo") as embedded, \
             patch.object(app.mirror_window, "window_bounds", return_value=((0,0,360,720),(0,0,1920,1080))), \
             patch.dict(w.config_data, web_split=None):
            embedded.return_value.ratio = .5
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                page.window.state("normal")
                for template in web_view.TEMPLATES:
                    page.set_template(template)
                    lengths = []
                    for width,height in ((670,465),(1070,715)):
                        page.window.geometry(f"{w.px(width)}x{w.px(height)}")
                        w.update()
                        html = page.page.html
                        self.assertLessEqual(html.bbox()[3], html.winfo_height()+2)
                        self.assertTrue(page.slot.winfo_ismapped())
                        lengths.append(len(page.page.document.getElementById("article").textContent))
                    self.assertGreater(lengths[1], lengths[0])
                    self.assertGreater(lengths[1], 230)
            finally:
                page.destroy()

    def test_web_restore_left_portrait_before_mount(self):
        w = self.ui
        bounds = ((0, 0, 360, 720), (0, 0, 1920, 1080))
        with patch.object(app.mirror_window, "EmbeddedVideo") as embedded, \
             patch.object(app.mirror_window, "window_bounds", return_value=bounds), \
             patch.dict(w.config_data, web_side="left", web_background="#000000", web_split=None):
            embedded.return_value.ratio = 882 / 1920
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                self.assertEqual(page.side, "left")
                self.assertEqual(page.window.state(), "zoomed")
                self.assertTrue(page.slot.winfo_ismapped())
                self.assertGreater(page.slot.winfo_width(), 20)
                html = page.page.html
                if html.winfo_width() >= html.winfo_height():
                    self.assertGreaterEqual(page.slot.winfo_height(), html.winfo_height() - w.px(6))
                self.assertLessEqual(page.slot.winfo_rooty() + page.slot.winfo_height(),
                                     html.winfo_rooty() + html.winfo_height())
                embedded.return_value.mount.assert_called_once_with(page.slot)
            finally:
                page.destroy()

    def test_web_color_split_and_both_margins(self):
        w = self.ui
        bounds = ((0, 0, 360, 720), (0, 0, 1920, 1200))
        with patch.object(app.mirror_window, "EmbeddedVideo") as embedded, \
             patch.object(app.mirror_window, "window_bounds", return_value=bounds), \
             patch.dict(w.config_data, web_side="right", web_split=.45), patch.object(w, "save_config"):
            video = embedded.return_value
            video.ratio = .48
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                video.pixels.return_value = [(0, 0, 0), (242, 242, 242), (242, 242, 242)]
                page.auto_color()
                self.assertEqual(page.background, "#f2f2f2")
                page.pick_color()
                w.update()
                page.picker.event_generate("<Escape>")
                w.update()
                self.assertIsNone(page.picker)
                self.assertEqual(video.pixels.call_count, 1)
                old = page.pane.winfo_width()
                for event, x in [("<ButtonPress-1>", 3), ("<B1-Motion>", 80), ("<ButtonRelease-1>", 80)]:
                    page.divider.event_generate(event, x=x, y=20)
                w.update()
                self.assertLess(page.pane.winfo_width(), old)
                self.assertEqual(w.config_data["web_split"], page.split)
                video.pointer.assert_not_called()
                video.process.poll.return_value = None
                with patch.dict(w.processes, {"phone": video.process}), patch.object(
                        w, "scroll_command", return_value="Physical size: 1080x2400") as adb:
                    page.scroll_pending = -120
                    page.send_scroll("phone", video.process)
                    adb.assert_called_with("phone", "input", "swipe", 540, 1416, 540, 984, 165)
                    page.scroll_pending = 120
                    page.send_scroll("phone", video.process)
                    adb.assert_called_with("phone", "input", "swipe", 540, 984, 540, 1416, 165)
                page.scroll_phone = Mock()
                for side in ("left", "right"):
                    page.set_side(side)
                    w.update()
                    x, y, width, height = page.screen_rect()
                    for widget in (page.page.html, page.pane):
                        video.pointer.reset_mock()
                        use_left = (widget == page.pane) == (side == "left")
                        px = 3 if use_left else widget.winfo_width()-3
                        for event, py in [("<ButtonPress-1>", 120), ("<B1-Motion>", 70),
                                          ("<ButtonRelease-1>", 70), ("<MouseWheel>", 100),
                                          ("<ButtonPress-2>", 100), ("<ButtonPress-3>", 100)]:
                            widget.event_generate(event, x=px, y=py, **({"delta": 120} if "Wheel" in event else {}))
                        w.update()
                        calls = video.pointer.call_args_list
                        page.scroll_phone.assert_called_once_with(120)
                        page.scroll_phone.reset_mock()
                        self.assertEqual([c.args[0] for c in calls], ["middle", "middle_up", "back", "back_up"])
                        for c in calls:
                            self.assertTrue(x <= c.args[1] < x+width and y <= c.args[2] < y+height)
                        self.assertFalse(page.page.get_selection())
                page.reset_split(None)
                self.assertNotIn("web_split", w.config_data)
                video.mount.assert_called_once_with(page.slot)
            finally:
                page.destroy()

    def test_web_short_and_wide_layouts(self):
        w = self.ui
        bounds = ((0, 0, 360, 720), (0, 0, 1920, 1200))
        with patch.object(app.mirror_window, "EmbeddedVideo") as embedded, \
             patch.object(app.mirror_window, "window_bounds", return_value=bounds), \
             patch.dict(w.config_data, web_split=.72):
            video = embedded.return_value
            video.ratio = .46
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                page.window.state("normal")
                for width, height, columns in [(620, 360, 2), (1024, 560, 1), (740, 440, 2)]:
                    page.window.geometry(f"{w.px(width)}x{w.px(height)}")
                    w.update()
                    self.assertEqual(page.bar_columns, columns)
                    for button in page.toolbar_buttons:
                        self.assertTrue(button.winfo_ismapped())
                        self.assertGreaterEqual(button.winfo_height(), w.px(24))
                    self.assertTrue(page.slot.winfo_ismapped())
                    available = page.page.html.winfo_width()
                    self.assertGreaterEqual(available-page.pane.winfo_width(), min(w.px(320), int(.48*available))-2)
                    self.assertEqual(page.split, .72)
                    page.arrow.invoke()
                    w.update()
                    self.assertTrue(page.arrow.winfo_ismapped())
                    self.assertFalse(any(b.winfo_ismapped() for b in page.toolbar_buttons))
                    self.assertTrue(page.slot.winfo_ismapped())
                    page.arrow.invoke()
                    w.update()
                    self.assertEqual(page.bar_columns, columns)
                    self.assertTrue(all(b.winfo_ismapped() for b in page.toolbar_buttons))
                video.mount.assert_called_once()
            finally:
                page.destroy()

    def test_offline_page_keeps_video_inside_html(self):
        w = self.ui
        with patch.object(app.mirror_window, "EmbeddedVideo") as embedded, \
             patch.object(app.mirror_window, "window_bounds", return_value=((0,0,360,720),(0,0,1920,1200))):
            embedded.return_value.ratio = .48
            page = web_view.WebView(w, Mock(), 123, Mock())
            try:
                embedded.return_value.mount.assert_called_once_with(page.slot)
                self.assertEqual(len(page.toolbar_buttons), 14)
                self.assertIn("share", [btn.symbol for btn in page.toolbar_buttons])
                self.assertNotIn("full", [btn.symbol for btn in page.toolbar_buttons])
                with patch.object(w, "save_config") as save:
                    page.set_color("#181a1e")
                    self.assertEqual(page.slot.cget("bg"), "#181a1e")
                    self.assertEqual(w.config_data["web_background"], "#181a1e")
                    save.assert_called_once()
                    next(b for b in page.colors if b.cget("bg") == "#000000").invoke()
                    self.assertEqual(w.config_data["web_background"], "#000000")
                    self.assertEqual(page.window.state(), "zoomed")
                    page.window.state("normal")
                    page.window.geometry(f"{w.px(740)}x{w.px(520)}")
                    w.update()
                    self.assertEqual(page.window.state(), "normal")
                    self.assertFalse(page.compact_header)
                    for side in ("left", "right", "left", "right"):
                        page.side_buttons[side].invoke()
                        w.update()
                        self.assertEqual(w.config_data["web_side"], side)
                        self.assertEqual(page.bar.pack_info()["side"], side)
                        self.assertEqual(page.slot.cget("bg"), "#000000")
                        self.assertTrue(page.slot.winfo_ismapped())
                        self.assertIs(page.page.document.getElementById("preview").widget, page.pane)
                        center = page.slot.winfo_rootx() + page.slot.winfo_width()/2
                        middle = page.window.winfo_rootx() + page.window.winfo_width()/2
                        self.assertEqual(center < middle, side == "left")
                    embedded.return_value.mount.assert_called_once_with(page.slot)
                    page.set_color("#ffffff")
                self.assertTrue(all(b.winfo_ismapped() for b in page.toolbar_buttons))
                page.toggle_fit()
                self.assertFalse(page.trim)
                page.toggle_fit()
                self.assertTrue(page.trim)
                for index in range(len(web_view.ARTICLES)):
                    page.select(index)
                    w.update()
                    self.assertEqual(page.page.document.getElementById("preview").widget, page.pane)
                    self.assertGreater(page.slot.winfo_height(), 150)
                    self.assertTrue(page.slot.winfo_ismapped())
            finally:
                page.destroy()
            embedded.return_value.detach.assert_called_once()

    def test_keyboard_unicode_and_target_guard(self):
        w = self.ui
        w.show_devices([self.phone, self.wifi], 0)
        p = Mock()
        p.poll.return_value = None
        w.processes[self.phone.serial] = p
        text = "一行 中文\nabc 🪴"
        try:
            w.open_keyboard()
            w.keyboard_editor.insert("1.0", text)
            with patch.object(w, "clipboard_clear") as clear, patch.object(w, "clipboard_append") as copy, \
                    patch.object(app.mirror_window, "find_window", return_value=99), \
                    patch.object(app.mirror_window, "_shortcut", return_value=True) as post:
                w.tree.selection_set(self.wifi.serial)
                w.keyboard_submit.invoke()
                clear.assert_not_called()
                w.tree.selection_set(self.phone.serial)
                w.keyboard_submit.invoke()
                copy.assert_called_once_with(text)
                post.assert_called_once_with(99, [0x12, 0x56])
                self.assertEqual(w.keyboard_editor.get("1.0", "end-1c"), "")
        finally:
            w.keyboard_window.destroy()
            w.processes.clear()

    def test_sidebar_placement(self):
        work = (0, 0, 1200, 800)
        self.assertEqual(sidebar.placement((100, 100, 400, 700), work, 40, 350, 5), (405, 225))
        self.assertEqual(sidebar.placement((800, 100, 1200, 700), work, 40, 350, 5), (755, 225))
        self.assertEqual(sidebar.placement(work, work, 40, 350, 5), (1155, 225))
        self.assertEqual(sidebar.placement((-700, 0, -300, 100), (-1000, 0, 0, 800), 40, 350, 5), (-295, 0))

    @unittest.skipUnless(os.name == "nt", "Windows foreground window")
    def test_sidebar_visible_for_main_window_but_hidden_for_toolbox(self):
        mw = app.mirror_window
        w = self.ui
        video = tk.Toplevel(w)
        video.title("MirrorDesk · test")
        video.geometry("300x500+100+50")
        try:
            w.open_utilities_panel()
            w.update()
            p = Mock(pid=os.getpid())
            p.poll.return_value = None
            hwnd = mw.user.GetAncestor(video.winfo_id(), 2)
            self.assertEqual(mw.find_window(p), hwnd)
            with patch.object(mw.user, "GetForegroundWindow", return_value=hwnd) as foreground:
                rect, _ = mw.sidebar_bounds(p)
                self.assertGreater(rect[2], rect[0])
                foreground.return_value = mw.user.GetAncestor(w.winfo_id(), 2)
                self.assertIsNotNone(mw.sidebar_bounds(p, main=w))
                foreground.return_value = mw.user.GetAncestor(w.utilities_window.winfo_id(), 2)
                self.assertIsNone(mw.sidebar_bounds(p, main=w))
                keyboard = tk.Toplevel(w)
                try:
                    w.update()
                    foreground.return_value = mw.user.GetAncestor(keyboard.winfo_id(), 2)
                    self.assertIsNotNone(mw.sidebar_bounds(p, keyboard))
                    foreground.return_value = mw.user.GetAncestor(w.winfo_id(), 2)
                    self.assertIsNotNone(mw.sidebar_bounds(p, keyboard, main=w))
                finally:
                    keyboard.destroy()
                foreground.return_value = hwnd
                with patch.object(mw.user, "IsIconic", return_value=True):
                    self.assertIsNone(mw.sidebar_bounds(p))
        finally:
            video.destroy()
            w.utilities_window.destroy()

    @unittest.skipUnless(os.name == "nt", "Windows Z order")
    def test_sidebar_returns_above_keyboard_or_video_after_switch(self):
        mw = app.mirror_window
        bar, keyboard, proc = Mock(), Mock(), Mock(_video_hwnd=10)
        bar.winfo_id.return_value = 20
        keyboard.winfo_id.return_value = 30
        with patch.object(mw, "user") as user:
            user.GetAncestor.side_effect = lambda hwnd, _: hwnd
            user.IsIconic.return_value = False
            user.IsWindowVisible.return_value = True
            user.GetWindowLongW.return_value = 8
            user.GetForegroundWindow.return_value = 40
            # Main window in front: keep the bar directly behind its video.
            user.GetWindowLongW.return_value = 0
            mw.stack_sidebar(bar, proc, keyboard)
            self.assertEqual(user.SetWindowPos.call_args.args[:2], (20, 10))
            user.SetWindowPos.reset_mock()
            user.GetWindow.return_value = 10
            mw.stack_sidebar(bar, proc, keyboard)
            user.SetWindowPos.assert_not_called()
            user.SetWindowPos.reset_mock()
            user.GetWindowLongW.return_value = 8
            user.GetForegroundWindow.return_value = 50
            mw.stack_sidebar(bar, proc, keyboard)
            self.assertEqual(user.SetWindowPos.call_args_list[0].args[:2], (20, -2))
            self.assertEqual(user.SetWindowPos.call_args.args[:2], (20, 10))
            user.GetWindowLongW.return_value = 0
            user.GetWindow.side_effect = lambda hwnd, _: {30: 40, 10: 20}.get(hwnd)
            user.GetForegroundWindow.return_value = 30
            mw.stack_sidebar(bar, proc, keyboard)
            self.assertEqual(user.SetWindowPos.call_args.args[:2], (20, -1))
            user.SetWindowPos.reset_mock()
            user.GetWindow.side_effect = lambda hwnd, _: 40
            user.GetForegroundWindow.return_value = 10
            user.IsIconic.side_effect = lambda hwnd: hwnd == 20
            mw.stack_sidebar(bar, proc, keyboard)
            user.ShowWindow.assert_called_once_with(20, 4)
            self.assertEqual(user.SetWindowPos.call_args.args[:2], (20, -1))
            user.SetForegroundWindow.assert_not_called()

    def test_resume_only_requested_connected_sessions_once(self):
        w = self.ui
        launched = []
        with patch.object(w, "start_mirror", side_effect=lambda: launched.append(w.option_serial)):
            w.resume_serials = ("missing", self.wifi.serial, self.phone.serial, "offline")
            found = [self.phone, self.wifi, Device("offline", "offline"), Device("other", "device")]
            w.show_devices(found, 0)
            w.show_devices(found, 0)
            self.assertEqual(launched, [self.wifi.serial, self.phone.serial])

    def test_multiple_sidebars_independent_switches_and_targets(self):
        w = self.ui
        a, b = self.phone.serial, self.wifi.serial
        videos = {key: Mock() for key in (a, b)}
        for proc in videos.values():
            proc.poll.return_value = None
        w.show_devices([self.phone, self.wifi], 0)
        bounds = ((100, 0, 500, 800), (0, 0, 1800, 900))
        with patch.dict(w.processes, videos), patch.dict(w.config_data), patch.object(
                app.mirror_window, "sidebar_bounds", return_value=bounds), patch.object(
                app.mirror_window, "phone_key", return_value=True) as send:
            try:
                w.update_actions()
                w.update()
                first, second = w.sidebar.bars[a], w.sidebar.bars[b]
                self.assertIsNot(first.window, second.window)
                self.assertTrue(first.window.winfo_ismapped() and second.window.winfo_ismapped())
                with patch.object(w, "save_config"):
                    first.arrow.event_generate("<ButtonRelease-1>", x=3, y=3)
                    w.update_idletasks()
                    self.assertEqual(sidebar.Sidebars(w).collapsed, {a})
                    self.assertTrue(first.arrow.winfo_ismapped())
                    self.assertFalse(first.buttons[0].winfo_ismapped())
                    self.assertTrue(second.buttons[0].winfo_ismapped())
                    self.assertEqual(first.window.winfo_width(), w.px(20))
                    self.assertEqual(first.arrow.cget("text"), "‹")
                    first.arrow.event_generate("<ButtonRelease-1>", x=3, y=3)
                    w.update_idletasks()
                    self.assertTrue(first.buttons[0].winfo_ismapped())
                    self.assertEqual(first.arrow.cget("text"), "›")
                    self.assertFalse(w.sidebar.collapsed)
                second.invoke(0)
                send.assert_called_once_with(videos[b], 4)
                self.assertEqual(w.option_serial, b)
                w.sidebar_switch.invoke()
                self.assertEqual(w.sidebar.bars, {a: first})
                self.assertIsNone(second.window)
                self.assertEqual(sidebar.Sidebars(w).hidden, {b})
                w.tree.selection_set(a)
                w.update_selection()
                self.assertTrue(w.sidebar_enabled.get())
                w.tree.selection_set(b)
                w.update_selection()
                self.assertFalse(w.sidebar_enabled.get())
                w.sidebar_switch.invoke()
                self.assertIs(w.sidebar.bars[a], first)
                self.assertEqual(w.sidebar.hidden, set())
                first.invoke(1)
                send.assert_called_with(videos[a], 3)
                w.processes[a] = Mock()
                w.processes[a].poll.return_value = None
                first.invoke(1)
                self.assertEqual(send.call_count, 2)
                w.update_actions()
                self.assertIsNone(first.window)
                self.assertIsNot(first, w.sidebar.bars[a])
            finally:
                w.sidebar.close()
                w.sidebar.hidden.clear()

    def test_sidebar_lifecycle_and_hover(self):
        w = self.ui
        self.assertTrue(w.sidebar_enabled.get())
        self.assertFalse(w.sidebar.bars)
        w.show_devices([self.phone, self.wifi], 0)
        p = Mock()
        p.poll.return_value = None
        w.processes[self.phone.serial] = p
        bounds = ((100, 0, 500, 800), (0, 0, 1200, 900))
        try:
            with patch.object(app.mirror_window, "sidebar_bounds", return_value=bounds) as get_bounds:
                w.update_actions()
                bar = w.sidebar.bars[self.phone.serial]
                timer = bar.timer
                self.assertIsNotNone(timer)
                w.update_actions()
                self.assertEqual(bar.timer, timer)
                w.update()
                win = bar.window
                with patch.object(win, "winfo_pointerxy", return_value=(-100, -100)):
                    bar.position(*bounds)
                    w.update_idletasks()
                    self.assertAlmostEqual(float(win.attributes("-alpha")), sidebar.IDLE_ALPHA, places=2)
                    self.assertFalse(win.attributes("-topmost"))
                    self.assertEqual(win.winfo_rootx(), bounds[0][2]+1)
                    self.assertEqual(win.winfo_width(), w.px(32))
                    if os.name == "nt":
                        user = app.mirror_window.user
                        handle = user.GetAncestor(win.winfo_id(), 2)
                        self.assertTrue(user.GetWindowLongW(handle, -20) & 0x08000000)
                with patch.object(win, "winfo_pointerxy", return_value=(win.winfo_rootx()+1, win.winfo_rooty()+1)):
                    bar.position(*bounds)
                    w.update_idletasks()
                    self.assertEqual(float(win.attributes("-alpha")), 1)
                    self.assertIn("键盘输入", bar.buttons[3].cget("text"))
                    self.assertLess(win.winfo_width(), w.px(105))
                    self.assertFalse(bar.buttons[-1].winfo_ismapped())
                    p.active_crop = "400:800:0:0"
                    bar.position(*bounds)
                    w.update_idletasks()
                    self.assertEqual(bar.buttons[-1].cget("text"), "恢复完整界面")
                    self.assertTrue(bar.buttons[-1].winfo_ismapped())
                    for btn in bar.buttons:
                        self.assertLessEqual(btn.winfo_reqwidth(), win.winfo_width())
                        self.assertNotIn("  ", btn.cget("text"))
                for visible in (False, True):
                    get_bounds.return_value = bounds if visible else None
                    w.after_cancel(bar.timer)
                    bar.tick()
                    w.update_idletasks()
                    self.assertEqual(bool(win.winfo_ismapped()), visible)
                    self.assertIs(bar.target, p if visible else None)
                with patch.object(w, "send_keyevent") as send:
                    bar.invoke(0)
                    w.tree.selection_set(self.wifi.serial)
                    bar.invoke(0)
                    self.assertEqual(send.call_count, 2)
                    send.assert_called_with(4)
                    self.assertEqual(w.selected_device_silent(), self.phone)
        finally:
            w.sidebar_switch.invoke()
            w.processes.clear()
        self.assertIsNone(bar.timer)
        self.assertIsNone(bar.window)
        w.sidebar_switch.invoke()
        self.assertTrue(w.sidebar_enabled.get())
        self.assertIsNone(bar.timer)

    def test_audio_selection(self):
        w = self.ui
        original = w.audio_choice.current()
        try:
            for i, mode in enumerate(app.AUDIO_MODES):
                w.audio_choice.current(i)
                w.audio_choice.event_generate("<<ComboboxSelected>>")
                w.update()
                self.assertEqual(w.config_data.get("audio_mode"), mode)
        finally:
            w.audio_choice.current(original)
            w.config_data.pop("audio_mode", None)

    def test_input_permission_result(self):
        check = MirrorDesk.input_check_result
        self.assertIn("系统拒绝", check(0, "SecurityException: requires INJECT_EVENTS permission"))
        self.assertIn("无法确认", check(1, "offline"))
        self.assertIn("未拒绝", check(0, ""))

    def test_device_mouse_isolated(self):
        w = self.ui
        with patch.dict(w.config_data, {"device_mouse": {}}), patch.object(w.control_mode, "get", return_value="系统 API"):
            w.set_device_mouse(self.phone.serial, "uhid")
            self.assertIn("--mouse=uhid", w.build_command(self.phone))
            self.assertNotIn("--no-mouse-hover", w.build_command(self.phone))
            self.assertIn("--mouse=sdk", w.build_command(self.wifi))
            w.set_device_mouse(self.phone.serial, "default")
            self.assertIn("--mouse=sdk", w.build_command(self.phone))

    def test_touch_server_only_used_for_selected_physical_video(self):
        w = self.ui
        with patch.dict(w.config_data, {"device_mouse": {"abc": "touch"}}), \
                patch.dict(app.os.environ), patch("mirrordesk.app.subprocess.Popen") as popen, \
                patch("mirrordesk.app.threading.Thread"):
            app.os.environ.pop("SCRCPY_SERVER_PATH", None)
            cmd = w.build_command(self.phone)
            self.assertIn("--mouse=sdk", cmd)
            self.assertIn("--no-mouse-hover", cmd)
            self.assertIn("--keyboard=uhid", cmd)
            p = w.launch_scrcpy(cmd, "abc")
            self.assertIs(p.hid_touch, True)
            server = Path(popen.call_args.kwargs["env"]["SCRCPY_SERVER_PATH"])
            self.assertEqual(server.name, "scrcpy-server-touch")
            self.assertTrue(server.is_file())
            for serial, kind in [(self.wifi.serial, "投屏"), ("abc", "应用投屏"), ("abc", "声音")]:
                p = w.launch_scrcpy(cmd, serial, kind)
                self.assertIs(p.hid_touch, False)
                self.assertNotIn("SCRCPY_SERVER_PATH", popen.call_args.kwargs["env"])

    def test_hid_touch_sidebar_power_is_session_scoped(self):
        w = self.ui
        w.show_devices([self.phone], 0)
        video = Mock(hid_touch=True)
        video.poll.return_value = None
        with patch.dict(w.processes, abc=video), patch.object(w, "run_device_command") as adb, \
                patch.object(app.mirror_window, "hid_power") as power:
            w.power_key(expected=Mock())
            power.assert_not_called()
            w.power_key()
            power.assert_called_once_with(video, False)
            w.power_key(long=True)
            power.assert_called_with(video, True)
            adb.assert_not_called()

    def test_hid_no_hover_exclusion(self):
        w = self.ui
        original = w.control_mode.get()
        try:
            w.control_mode.set("HID")
            self.assertNotIn("--no-mouse-hover", w.build_command(self.phone))
            w.control_mode.set("系统 API")
            self.assertIn("--no-mouse-hover", w.build_command(self.phone))
        finally:
            w.control_mode.set(original)

    def test_main_layout(self):
        w = self.ui
        for width, height in ((800, 540), (960, 640), (1280, 750)):
            w.geometry(f"{w.px(width)}x{w.px(height)}")
            w.update()
            self.assertTrue(w.main_action.winfo_ismapped())
            gap = w.quick_buttons[0][0].winfo_rooty() - w.device_details.winfo_rooty() - w.device_details.winfo_height()
            self.assertTrue(0 <= gap <= w.px(20), gap)
            for item in (w.device_details, w.sidebar_switch, *(b for b, _ in w.quick_buttons)):
                self.assertGreaterEqual(item.winfo_height(), item.winfo_reqheight())
                self.assertGreaterEqual(item.winfo_width(), item.winfo_reqwidth())
            self.assertGreaterEqual(w.record_action.winfo_width(), w.record_action.winfo_reqwidth())
            for switch in w.projection_switches:
                self.assertGreaterEqual(switch.winfo_width(), switch.winfo_reqwidth())
                self.assertLessEqual(switch.winfo_x() + switch.winfo_width(), switch.master.winfo_width())


if __name__ == "__main__":
    unittest.main()
