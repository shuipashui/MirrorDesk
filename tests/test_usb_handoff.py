import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import build_windows
from mirrordesk import usb_handoff as usb


class UsbHandoffTests(unittest.TestCase):
    def test_portable_entrypoints_are_relative(self):
        with tempfile.TemporaryDirectory(prefix="移动 USB ") as folder:
            root = Path(folder)
            build_windows.portable_commands(root)
            action = (root/"释放 USB.cmd").read_text(encoding="ascii")
            self.assertIn(r'"%~dp0MirrorDesk.exe" --release-usb', action)
            cmd = (root/"ADB 终端.cmd").read_text(encoding="ascii")
            self.assertIn("%~dp0_internal", cmd)
            self.assertIn("setlocal", cmd)
            self.assertIn(str(build_windows.TOOLS), cmd)
            self.assertNotIn("setx", cmd.lower())

    def test_bundled_local_only(self):
        with patch.dict(os.environ, PATH="", ADB_SERVER_SOCKET="tcp:other:5555",
                        ANDROID_ADB_SERVER_PORT="1234", ANDROID_ADB_SERVER_ADDRESS="other"), \
             patch.object(usb, "listening", side_effect=[True,False]), \
             patch.object(usb.time,"sleep"), patch.object(usb.subprocess,"run", return_value=Mock(returncode=0)) as run:
            usb.release_server()
            self.assertEqual(run.call_args.args[0],
                             [str(usb.bundled_adb()), "-H", "127.0.0.1", "-P", "5037", "kill-server"])
            for key in ("ADB_SERVER_SOCKET","ANDROID_ADB_SERVER_PORT","ANDROID_ADB_SERVER_ADDRESS"):
                self.assertNotIn(key,run.call_args.kwargs["env"])
            self.assertEqual(os.environ["ANDROID_ADB_SERVER_PORT"], "1234")

    def test_already_stopped_and_automatic_restart(self):
        with patch.object(usb,"listening",return_value=False),patch.object(usb.subprocess,"run") as run:
            usb.release_server()
            run.assert_not_called()
        with patch.object(usb,"listening",return_value=True),patch.object(usb.time,"sleep"), \
             patch.object(usb.subprocess,"run",return_value=Mock(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, "仍在运行"):
                usb.release_server()

    def test_busy_or_cancel_keeps_desktop(self):
        user = Mock(recordings={"p":Mock()},pending_saves=0,record_wait={},busy=set(),screenshot_jobs=set())
        with patch.object(usb.messagebox,"showinfo") as info, \
             patch.object(usb.messagebox,"askokcancel",return_value=False) as ask:
            usb.confirm_switch(user)
            info.assert_called_once()
            ask.assert_not_called()
            user.recordings.clear()
            usb.confirm_switch(user)
            ask.assert_called_once()
            user.on_close.assert_not_called()

    def test_standalone_cancellation_and_web_launch_order(self):
        with patch.object(usb.messagebox,"askokcancel",return_value=False), \
             patch.object(usb,"release_server") as release,patch.object(usb.webbrowser,"open") as browser:
            usb.run()
            release.assert_not_called()
            browser.assert_not_called()
            child = Mock()
            child.poll.return_value = None
            usb.run((child,))
            child.wait.assert_called_once()
            release.assert_called_once()
            browser.assert_called_once_with(usb.WEB_URL,new=2)
