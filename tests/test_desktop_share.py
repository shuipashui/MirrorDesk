import http.client
import mmap
import struct
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from mirrordesk import desktop_share as share


class DesktopShareTests(unittest.TestCase):
    def setUp(self):
        self.bridge = share.Bridge(None, mmap.mmap(-1, share.SIZE))
        self.addCleanup(self.close_bridge)

    def close_bridge(self):
        if not self.bridge.memory.closed:
            self.bridge.close()

    def prepare(self, rotation=0):
        m = self.bridge.memory
        struct.pack_into("<5i", m, 12, 1080, 2160, 640, 1280, rotation)
        m[4096:4100] = b"YUV!"
        self.bridge.put(2, 1)

    def test_frame_and_lease(self):
        b = self.bridge
        self.assertFalse(b.control("grant", False))
        self.prepare()
        data = b.frame(threading.Event())
        self.assertEqual(struct.unpack("<4I", data[:16]), (640, 1280, 0, 0))
        self.assertEqual(data[16:20], b"YUV!")
        self.assertEqual(len(data), 16 + 640*1280*3//2)
        self.assertFalse(b.control([0, 50, 80], False))
        self.assertTrue(b.control("grant", False))
        self.assertTrue(b.control([0, 639, 1279], False))
        self.assertEqual(struct.unpack_from("<6i", b.memory, 64),
                         (0, 1079, 2159, 1080, 2160, b.get(10)))
        self.assertTrue(b.control("revoke", False))
        self.assertFalse(b.control([2, 30, 10], False))

    def test_reject_malformed_input_and_cropped_navigation(self):
        b = self.bridge
        self.prepare()
        b.frame(threading.Event())
        b.control("grant", True)
        for cmd in ([0, -1, 0], [1, 640, 0], [1, 0, 1280], [True, 1, 0],
                    [0, 1.5, 4], [3, 26, 0], [4, 0, 0], {}, None, [0]):
            self.assertFalse(b.control(cmd, False))
        for key in (3, 4, 187):
            self.assertFalse(b.control([3, key, 0], True))
            self.assertTrue(b.control([3, key, 0], False))
        b.put(9, b.get(8)+1)
        self.assertFalse(b.control([0, 1, 2], False))
        self.assertFalse(b.get(10))

    def test_rotation_revokes_control(self):
        b = self.bridge
        self.prepare()
        b.frame(threading.Event())
        b.control("grant", False)
        self.prepare(1)
        with self.assertRaises(ValueError):
            b.frame(threading.Event())
        self.assertFalse(b.get(10))

    def test_switch_cancels_pending_frame_and_fences_old_commands(self):
        proc = SimpleNamespace(poll=lambda: None, share_serial="A")
        proc.share_server = server = share.ShareServer(proc, self.bridge)
        self.addCleanup(server.server_close)
        self.prepare()
        self.assertEqual(server.read_frame()[2], (1, False))
        self.assertTrue(server.control("grant", "1"))
        pending, waiting = [], threading.Event()
        original = self.bridge.frame

        def read(cancel):
            waiting.set()
            return original(cancel)
        with patch.object(self.bridge, "frame", read):
            reader = threading.Thread(target=lambda: pending.append(server.read_frame()))
            reader.start()
            self.assertTrue(waiting.wait(1))
            region = "400:200:0:0"
            share.pause(proc, region)
            reader.join(1)
        self.assertEqual(pending, [(204, b"", None)])
        self.assertTrue(self.bridge.memory.closed)
        share.process_exited(proc)
        self.assertTrue(server.alive())
        self.assertFalse(server.control("grant", "1"))
        self.assertEqual(server.read_frame()[0], 204)
        replacement = SimpleNamespace(poll=lambda: None, share_serial="A",
                                      active_crop=region, share_channel="new")
        self.bridge = share.Bridge(None, mmap.mmap(-1, share.SIZE))
        with patch.object(share, "Bridge", return_value=self.bridge):
            share.resume(proc, replacement)
        self.assertIs(replacement.share_server, server)
        self.assertFalse(share.active(proc))
        self.prepare(rotation=1)
        self.assertEqual(server.read_frame()[2], (2, True))
        self.assertFalse(server.control("grant", "1"))
        self.assertFalse(server.control([0, 10, 20], "2"))
        self.assertTrue(server.control("grant", "2"))
        self.assertFalse(server.control([3, 4, 0], "2"))
        self.assertFalse(server.control([0, 10, 20], "1"))
        self.assertTrue(server.control([0, 10, 20], "2"))
        share.process_exited(replacement)
        self.assertFalse(server.alive())

    def test_no_handoff_to_full_screen_or_another_device(self):
        for serial, crop in [("A", None), ("B", "crop")]:
            with self.subTest(serial=serial, crop=crop):
                proc = SimpleNamespace(poll=lambda: None, share_serial="A")
                bridge = share.Bridge(None, mmap.mmap(-1, share.SIZE))
                proc.share_server = server = share.ShareServer(proc, bridge)
                self.addCleanup(server.server_close)
                share.pause(proc, "crop")
                new = SimpleNamespace(poll=lambda: None, share_serial=serial, active_crop=crop,
                                      share_channel="new")
                with patch.object(share, "Bridge") as create:
                    share.resume(proc, new)
                    create.assert_not_called()
                self.assertTrue(server.stopped.is_set())
                self.assertFalse(share.active(new))

    def test_loopback_access_and_shutdown(self):
        proc = SimpleNamespace(active_crop=True, poll=lambda: None)
        server = share.ShareServer(proc, self.bridge)
        self.addCleanup(server.stopped.set)
        server.start()
        self.assertTrue(server.url.endswith("-crop"))
        self.assertEqual(server.server_address[0], "127.0.0.1")
        headers = {"Origin": "http://" + server.host, "X-MirrorDesk": server.secret}

        def request(path, extra=None, method="POST"):
            client = http.client.HTTPConnection(*server.server_address, timeout=3)
            try:
                client.request(method, path, headers={**headers, **(extra or {})})
                response = client.getresponse()
                response.read()
                return response.status
            finally:
                client.close()
        try:
            self.assertEqual(request("/", method="GET"), 200)
            self.assertEqual(request("/frame", method="GET"), 404)
            self.assertEqual(request("/frame", {"Host": "other.test"}), 403)
            self.assertEqual(request("/frame", {"Origin": "null"}), 403)
            self.assertEqual(request("/frame", {"X-MirrorDesk": "wrong"}), 403)
            self.prepare()
            self.assertEqual(request("/frame"), 200)
            self.assertEqual(request("/stop"), 204)
        finally:
            server.stopped.set()
            self.assertTrue(server.closed.wait(2))
        self.assertTrue(self.bridge.memory.closed)
