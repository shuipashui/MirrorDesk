import json
import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch
import uuid
import zipfile

from mirrordesk import app
from mirrordesk import file_ops
from mirrordesk import region_picker
from mirrordesk import shell_tools


class TransferTests(unittest.TestCase):
    def test_local_collisions_and_no_partial_overwrites(self):
        runner = Mock()
        def receive(args, timeout):
            Path(args[-1]).write_bytes(b"new")
            return 0, ""
        runner.run.side_effect = receive
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root)/"示例.txt"
            dest.write_bytes(b"old")
            def download(mode):
                return file_ops.download(runner, ["adb"], "/sdcard/a.txt", dest, mode)
            self.assertEqual(download("跳过"), (0, file_ops.SKIPPED))
            runner.run.assert_not_called()
            for n in (1, 2):
                new = f"示例 ({n}).txt"
                self.assertEqual(download("自动重命名"), (0, new))
                self.assertEqual((dest.parent/new).read_bytes(), b"new")
            self.assertEqual(dest.read_bytes(), b"old")
            self.assertEqual(download("覆盖")[0], 0)
            self.assertEqual(dest.read_bytes(), b"new")
            runner.run.side_effect = None
            runner.run.return_value = (1, "offline")
            self.assertEqual(download("覆盖")[0], 1)
            self.assertEqual(dest.read_bytes(), b"new")
            self.assertEqual(len(list(Path(root).iterdir())), 3)

    def test_remote_collisions_and_quoting(self):
        runner = Mock()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"项目 ' $test.txt"
            path.write_text("123")
            def upload(mode):
                return file_ops.upload(runner, ["adb"], path, "/sdcard/My files", mode, False)
            runner.run.return_value = (0, file_ops.SKIPPED)
            self.assertEqual(upload("跳过"), (0, file_ops.SKIPPED))
            self.assertEqual(runner.run.call_count, 1)
            runner.run.return_value = (0, "")
            for mode, flag in [("自动重命名","mv -n"),("覆盖","mv -f")]:
                self.assertEqual(upload(mode)[0], 0)
                cmd = runner.run.call_args.args[0][-1]
                self.assertIn(flag, cmd)
                self.assertIn(app.shlex.quote("/sdcard/My files/"+path.name), cmd)
                self.assertIn('test ! -d "$dst"', cmd)

    def test_remote_names_cannot_escape_local_folder(self):
        for value in ("", "..", ".", "a/b", "a\nb"):
            self.assertFalse(file_ops.valid_name(value))
        for name in ("../a", "C:\\foo", "test:stream", "..", "x "):
            safe = file_ops.local_name(name)
            self.assertNotIn(":", safe)
            self.assertEqual(Path(safe).name, safe)
            self.assertNotIn(safe, (".",".."))


class GeometryAndSystemTests(unittest.TestCase):
    def test_region_endpoints_all_orientations(self):
        for turn in range(4):
            box = (250, 180, 804, 456)
            crop = app.MirrorDesk.crop_bounds(box, 1200, 920, turn)
            self.assertEqual(region_picker.bounds(crop, turn), box)
            self.assertEqual(region_picker.dimensions(crop, turn), "554 × 276 像素")
        self.assertEqual(region_picker.moved(box,-500,900,1200,920), (0,644,554,920))
        self.assertEqual(region_picker.fit(900,600,2), (0,75,900,450))

    def test_update_versions(self):
        self.assertGreater(shell_tools.version_number("v0.10.0"),shell_tools.version_number("0.9.3"))
        with self.assertRaises(ValueError):
            shell_tools.version_number("latest")

    @unittest.skipUnless(os.name == "nt", "Windows session")
    def test_wake_existing_instance(self):
        name = "Local\\MirrorDeskTest."+uuid.uuid4().hex
        first = shell_tools.Instance(name)
        self.addCleanup(first.close)
        self.assertTrue(first.primary)
        second = shell_tools.Instance(name)
        self.addCleanup(second.close)
        self.assertFalse(second.primary)
        self.assertTrue(first.requested())
        self.assertFalse(first.requested())


class SessionTests(unittest.TestCase):
    def setUp(self):
        with patch.object(app.MirrorDesk,"load_config",return_value={}), patch.object(app.MirrorDesk,"refresh_devices"):
            w = self.w = app.MirrorDesk()
        w.usb_watch.set(False)
        w.save_config = w.query_media = Mock()
        self.addCleanup(w.on_close)
        self.phone = app.Device("abc-private","device","K30")
        self.wifi = app.Device("10.0.0.20:5500","device","Demo","Wi-Fi","Wi-Fi")
        w.update()

    def test_auto_once_per_connection_and_retry_cancel(self):
        w = self.w
        w.usb_watch.set(True)
        w.config_data["auto_mirror"][self.wifi.serial] = True
        with patch.object(w, "start_mirror") as start:
            w.show_devices([self.phone,self.wifi],0)
            w.update()
            w.show_devices([self.phone,self.wifi],0)
            w.update()
            start.assert_called_once()
            self.assertEqual(w.option_serial,self.phone.serial)
            w.show_devices([self.phone],0)
            self.assertIn(self.wifi.serial,w.retries)
            w.cancel_retry.invoke()
            self.assertFalse(w.retries)
            w.show_devices([self.phone,self.wifi],0)
            w.update()
            self.assertEqual(start.call_count,2)
            w.disconnecting.add(self.wifi.serial)
            w.show_devices([self.phone],0)
            self.assertFalse(w.retries)

    def test_retry_stops_inflight_client_and_respects_mdns_identity(self):
        w = self.w
        services = "other _adb-tls-connect._tcp. 10.0.0.11:9999\ndemo _adb-tls-connect._tcp. 10.0.0.20:5500"
        with patch.object(app.CommandRunner, "run", return_value=(0,services)), \
             patch.object(w,"tcp_port_open",return_value=True), patch.object(app.subprocess,"Popen") as start:
            client = start.return_value.__enter__.return_value
            client.poll.return_value = None
            allowed = iter([True, True, False])
            self.assertFalse(w.retry_connect("demo._adb-tls-connect._tcp", lambda:next(allowed)))
            self.assertEqual(start.call_args.args[0][-1],"10.0.0.20:5500")
            client.kill.assert_called_once()
            self.assertFalse(w.retry_connect("missing._adb-tls-connect._tcp", lambda:True))
            start.assert_called_once()

    def test_applies_quality_only_to_selected_device(self):
        w = self.w
        w.show_devices([self.phone,self.wifi],0)
        proc = Mock(quality="自动")
        proc.poll.return_value = None
        with patch.dict(w.processes,{self.phone.serial:proc}),patch.object(w,"change_region") as restart:
            w.preset.set(app.PRESETS[0])
            w.apply_quality()
            restart.assert_called_once_with(proc,None)
            w.tree.selection_set(self.wifi.serial)
            w.update_selection()
            self.assertEqual(w.preset.get(),"自动")
            w.tree.selection_set(self.phone.serial)
            w.update_selection()
            self.assertEqual(w.preset.get(),app.PRESETS[0])

    def test_recording_label_and_alias(self):
        w = self.w
        w.show_devices([self.phone],0)
        with patch.object(app.simpledialog,"askstring",return_value="测试机"):
            w.rename_device(self.phone)
        self.assertEqual(w.device_name(self.phone),"测试机")
        rec = Mock(record_started=time.monotonic()-62,record_limit=180)
        with patch.dict(w.recordings,{self.phone.serial:rec}):
            w.update_record_clock()
            self.assertIn("01:02 / 03:00",w.rec_badge.cget("text"))

    def test_record_indicators_are_per_device_and_can_be_hidden(self):
        w = self.w
        w.show_devices([self.phone, self.wifi], 0)
        a, b = self.phone.serial, self.wifi.serial
        with tempfile.TemporaryDirectory() as root, patch.dict(w.recordings), patch.dict(w.recording_paths):
            for i, serial in enumerate((a,b), 1):
                path = Path(root) / str(i)
                path.write_bytes(bytes(i*1048576))
                w.recording_paths[serial] = path
                w.recordings[serial] = Mock(record_started=time.monotonic()-i*60, record_limit=0)
            w.update_record_clock()
            self.assertIn("1.0 MB", w.indicators[a].text)
            self.assertIn("2.0 MB", w.indicators[b].text)
            w.recordings.pop(a)
            w.update_record_clock()
            self.assertEqual(list(w.indicators), [b])
            w.config_data["record_indicator"] = False
            w.update_record_clock()
            self.assertFalse(w.indicators)
            self.assertIn("2.0 MB", w.rec_badge.cget("text"))

    def test_right_click_actions_stay_on_requested_device(self):
        w = self.w
        w.show_devices([self.phone, self.wifi], 0)
        w.update()
        with patch.object(tk.Menu, "tk_popup", autospec=True) as popup, patch.object(w, "start_mirror") as start:
            event = Mock(x_root=21, y_root=37)
            w.projection_menu(self.wifi.serial, event)
            menu, x, y = popup.call_args.args
            self.assertEqual((x, y), (21, 37))
            self.assertEqual(menu.entrycget(2, "label"), "开始投屏")
            w.tree.selection_set(self.phone.serial)
            menu.invoke(2)
            start.assert_called_once()
            self.assertEqual(w.selected_device_silent().serial, self.wifi.serial)
            w.show_devices([self.phone], 0)
            menu.invoke(2)
            start.assert_called_once()

    def test_export_does_not_include_serial_and_log(self):
        w = self.w
        w.show_devices([self.phone],0)
        w.log("sensitive-clipboard")
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)/"diagnosis.zip"
            with patch.object(shell_tools,"LOG",Path(root)/"exceptions.log"), \
                 patch.object(shell_tools.filedialog,"asksaveasfilename",return_value=str(out)), \
                 patch.object(shell_tools.messagebox,"showinfo"):
                w.export_diagnostics()
            with zipfile.ZipFile(out) as z:
                self.assertEqual(z.namelist(),["overview.json"])
                text = z.read("overview.json").decode()
                self.assertNotIn(self.phone.serial,text)
                self.assertNotIn("sensitive-clipboard",text)
                self.assertEqual(json.loads(text)["devices"][0]["state"],"device")
