"""Offline checks for capture, editor and pairing. Never connect to a real phone."""
import io
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image
from mirrordesk import app
from mirrordesk import shot_editor
from mirrordesk import wireless_qr


class Pairing(unittest.TestCase):
    def test_qr_payload_round_trip(self):
        service, password = wireless_qr.credentials()
        self.assertNotEqual((service, password), wireless_qr.credentials())
        img = wireless_qr.qr_pixels(service, password)
        payload = wireless_qr.read_qr(img.resize((img.width*7, img.height*7), Image.Resampling.NEAREST))
        self.assertEqual(payload, f"WIFI:T:ADB;S:{service};P:{password};;")

    def test_qr_pairs_only_matching_instance_and_host(self):
        records = """studio-other _adb-tls-pairing._tcp 192.0.2.5:30001
studio-demo _adb-tls-pairing._tcp. 192.0.2.7:30002
adb-phone-a _adb-tls-connect._tcp 192.0.2.5:30003
adb-wrong-a _adb-tls-connect._tcp 192.0.2.7:30004
adb-phone-a _adb-tls-connect._tcp. 192.0.2.7:30005"""
        notify, connect = Mock(), Mock(return_value=(True, Mock(serial="paired")))
        with patch.object(wireless_qr, "mdns", return_value=records), \
                patch.object(wireless_qr, "pair", return_value="adb-phone") as pair:
            wireless_qr.run_session("adb", "studio-demo", "secret", threading.Event(), notify, connect)
        pair.assert_called_once_with("adb", "192.0.2.7:30002", "secret")
        connect.assert_called_once_with("192.0.2.7:30005")
        self.assertEqual(notify.call_args.args[2][-1], "paired")

    def test_qr_cancel_and_secret_not_on_command_line(self):
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(wireless_qr.subprocess, "run", return_value=Mock(
                returncode=0, stdout=b"Successfully paired to test [guid=adb-sample]")) as run:
            wireless_qr.run_session("adb", "studio-test", "secret", cancelled, Mock(), Mock())
            run.assert_not_called()
            self.assertEqual(wireless_qr.pair("adb", "192.0.2.5:4567", "secret"), "adb-sample")
            self.assertNotIn("secret", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["input"], b"secret\n")


class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(app.MirrorDesk, "load_config", return_value={}), \
                patch.object(app.MirrorDesk, "refresh_devices"):
            w = cls.ui = app.MirrorDesk()
        w.usb_watch.set(False)
        w.save_config = Mock()
        w.query_media = Mock()
        cls.errors = []
        w.report_callback_exception = lambda *args: cls.errors.append(args[1])
        w.update()

    @classmethod
    def tearDownClass(cls):
        cls.ui.on_close()
        if cls.errors:
            raise AssertionError(cls.errors)

    def setUp(self):
        self.phone = app.Device("test", "device", "Example")
        self.ui.show_devices([self.phone], 0)

    def test_qr_window(self):
        w = self.ui
        with patch.object(wireless_qr, "run_session"):
            w.open_qr_pairing()
            w.update()
            window = w.dialogs["扫码配对"]
            self.assertGreater(window.winfo_height(), w.px(260))
            window.destroy()

    def test_record_stops_then_prompts_once_and_keeps_cancelled_file(self):
        w = self.ui
        proc = Mock()
        proc.stdout = io.BytesIO()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)), \
                patch.object(w, "launch_scrcpy", return_value=proc) as launch, \
                patch.object(w, "request_recording_stop") as stop, \
                patch.object(app.filedialog, "asksaveasfilename", return_value="") as ask, \
                patch.object(app.messagebox, "showinfo"):
            w.toggle_recording()
            self.assertIn("--record", launch.call_args.args[0])
            self.assertNotIn("--time-limit", launch.call_args.args[0])
            path = Path(w.recording_paths["test"])
            path.write_bytes(b"ftyp-isom-mdat-test-moov")
            w.toggle_recording()
            stop.assert_called_once_with(proc)
            ask.assert_not_called()
            w.read_process_output(proc, "test", "录制")
            w.update()
            ask.assert_called_once()
            self.assertEqual(ask.call_args.kwargs["defaultextension"], ".mp4")
            self.assertTrue(path.exists())
            self.assertFalse(w.recordings)
            self.assertEqual(w.pending_saves, 0)

    def test_atomic_save_failure_preserves_both_files(self):
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder)/"src.mp4", Path(folder)/"dst.mp4"
            src.write_bytes(b"new")
            dst.write_bytes(b"old")
            with patch.object(app.os, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                self.ui.save_media(dst, src)
            self.assertEqual(src.read_bytes(), b"new")
            self.assertEqual(dst.read_bytes(), b"old")
            self.ui.save_media(dst, src)
            self.assertEqual(dst.read_bytes(), b"new")
            self.assertFalse(src.exists())

    def test_keyboard_only_forwards_empty_editor(self):
        w = self.ui
        video = Mock()
        video.poll.return_value = None
        def dispatch(device, command, callback, timeout):
            self.assertEqual(device, self.phone)
            callback(0, "")
        with patch.dict(w.processes, {"test": video}), patch.object(w, "run_device_command", side_effect=dispatch) as key, \
                patch.object(app.mirror_window, "composing", return_value=False) as ime:
            w.open_keyboard()
            try:
                w.update()
                editor = w.keyboard_editor
                for symbol in ("BackSpace", "Delete", "Left", "Down", "space", "Up", "Right"):
                    editor.event_generate("<KeyPress-" + symbol + ">")
                editor.event_generate("<Control-KeyPress-a>")
                self.assertEqual([call.args[1] for call in key.call_args_list],
                                 [["shell", "input", "keyevent", str(k)] for k in (67, 112, 21, 20, 62, 19, 22)]
                                 + [["shell", "cmd", "input", "keycombination", "113", "29"]])
                editor.event_generate("<KeyPress-Home>")
                editor.event_generate("<KeyPress-End>")
                self.assertFalse(editor.get("1.0", "end-1c"))
                ime.return_value = True
                editor.event_generate("<KeyPress-Left>")
                ime.return_value = False
                editor.insert("1.0", "草稿")
                editor.event_generate("<KeyPress-BackSpace>")
                self.assertEqual(key.call_count, 8)
                self.assertEqual(editor.get("1.0", "end-1c"), "草")
                if os.name == "nt":
                    self.assertTrue(w.keyboard_window.attributes("-toolwindow"))
            finally:
                w.keyboard_window.destroy()

    def test_screenshot_opens_editor_without_save_prompt(self):
        w = self.ui
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "existing.png"
            path.write_bytes(b"original")
            for success in (True, False):
                workers = []
                png = shot_editor.encode(Image.new("RGB", (20, 10)))
                with patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(
                        start=lambda: workers.append(target))), \
                        patch.object(app.subprocess, "run", return_value=Mock(
                            returncode=0 if success else 1, stdout=png)) as run, \
                        patch.object(shot_editor, "put_clipboard", return_value=True) as copy, \
                        patch.object(w, "edit_last_screenshot") as edit, patch.object(app.messagebox, "showerror") as error, \
                        patch.object(app.filedialog, "asksaveasfilename", return_value=str(path)) as ask:
                    w.capture_screenshot()
                    w.update()
                    ask.assert_not_called()
                    run.assert_not_called()
                    self.assertEqual(path.read_bytes(), b"original")
                    self.assertTrue(w.screenshot_jobs)
                    workers.pop(0)()
                    w.after(30)
                    w.update()
                    if success:
                        copy.assert_called_once()
                        edit.assert_called_once()
                        ask.assert_not_called()
                        self.assertEqual(path.read_bytes(), b"original")
                        error.assert_not_called()
                    else:
                        error.assert_called_once()
                        copy.assert_not_called()
                        self.assertEqual(path.read_bytes(), b"original")
                    self.assertFalse(workers)
                    self.assertFalse(w.screenshot_jobs)
                    self.assertFalse(w.pending_saves)

    def test_right_click_takes_fresh_screenshot_and_opens_editor(self):
        w = self.ui
        w.last_capture = ("old.png", b"old")
        png = shot_editor.encode(Image.new("RGB", (20, 10)))
        with patch.object(app.filedialog, "asksaveasfilename") as save, \
                patch.object(app.subprocess, "run", return_value=Mock(returncode=0, stdout=png)) as run, \
                patch.object(shot_editor, "put_clipboard", return_value=True) as copy, \
                patch.object(w, "edit_last_screenshot") as edit, \
                patch.object(app.threading, "Thread", side_effect=lambda target, **kw: Mock(start=target)):
            w.update()
            w.capture_action.event_generate("<Button-3>")
            w.update()
            self.assertEqual(run.call_args.args[0][-3:], ["exec-out", "screencap", "-p"])
            self.assertEqual(w.last_capture[1], png)
            self.assertFalse(w.screenshot_jobs)
            copy.assert_called_once()
            edit.assert_called_once()
            save.assert_not_called()

    def test_key_order_and_device_change(self):
        w = self.ui
        video = Mock()
        video.poll.return_value = None
        with patch.dict(w.processes, {"test": video}), patch.object(w, "run_device_command") as run, \
                patch.object(app.mirror_window, "composing", return_value=False):
            w.open_keyboard()
            try:
                w.update()
                editor = w.keyboard_editor
                editor.event_generate("<Control-KeyPress-a>")
                editor.event_generate("<KeyPress-BackSpace>")
                editor.event_generate("<KeyPress-Left>")
                run.assert_called_once()
                run.call_args.kwargs["callback"](0, "")
                self.assertEqual(run.call_args.args[1][-1], "67")
                w.show_devices([app.Device("different", "device", "Example")], 0)
                run.call_args.kwargs["callback"](0, "")
                self.assertEqual(run.call_count, 2)
            finally:
                w.keyboard_window.destroy()

    def test_editor_zoom_pan_cancel_and_history(self):
        w = self.ui
        original = Image.new("RGB", (800, 1600))
        data = shot_editor.encode(original)
        win = w.new_dialog("zoom-test")
        self.addCleanup(win.destroy)
        ed = shot_editor.Editor(w, win, "test.png", data)
        w.update()
        center = SimpleNamespace(x=ed.canvas.winfo_width()//2, y=ed.canvas.winfo_height()//2)
        end = SimpleNamespace(x=center.x+45, y=center.y+60)
        ed.magnify(3, center)
        self.assertAlmostEqual(ed.point(center)[1], 800, delta=2)
        ed.start_pan(center)
        ed.move_pan(end)
        ed.end_pan(end)
        self.assertLess(ed.point(center)[1], 800)
        self.assertEqual(ed.image, original)
        ed.start(center)
        ed.move(end)
        ed.cancel()
        ed.end(end)
        self.assertFalse(ed.ops)
        ed.start(center)
        a, b = ed.point(center), ed.point(end)
        ed.end(end)
        shape = (b[1]-a[1]+1, b[0]-a[0]+1)
        self.assertEqual(ed.image.size, shape[::-1])
        self.assertEqual(ed.zoom, 1)
        ed.undo()
        ed.redo()
        self.assertEqual(ed.image.size, shape[::-1])
        ed.undo()
        ed.tool.set("箭头")
        w.update()
        self.assertTrue(ed.palette.winfo_ismapped())
        ed.start(center)
        ed.end(end)
        self.assertFalse(ed.future)
        self.assertEqual(ed.image.size, original.size)

    def test_editor_uses_source_pixels_and_undo(self):
        w = self.ui
        image = Image.new("RGB", (320, 500))
        for y in range(0, 500, 2):
            image.paste("white", (0, y, 320, y+1))
        data = shot_editor.encode(image)
        win = w.new_dialog("edit-test")
        try:
            ed = shot_editor.Editor(w, win, "test.png", data)
            w.update()
            self.assertEqual(shot_editor.dib(image)[:4], b"\x28\0\0\0")
            for tool in ("画笔", "方框", "箭头", "马赛克", "裁剪"):
                ed.tool.set(tool)
                ed.start(SimpleNamespace(x=ed.x+3, y=ed.y+4))
                end = SimpleNamespace(x=ed.x+80, y=ed.y+120)
                ed.move(end)
                ed.end(end)
                self.assertNotEqual(image, ed.image)
                ed.undo()
                self.assertEqual(image, ed.image)
            with patch.object(shot_editor, "put_clipboard", return_value=True) as clip:
                ed.copy()
                clip.assert_called_once()
        finally:
            win.destroy()
