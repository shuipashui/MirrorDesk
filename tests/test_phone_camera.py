"""Camera pipeline tests use synthetic pixels and a private queue only."""
import ctypes as ct
import io
import mmap
import os
import struct
import unittest
import uuid
from unittest.mock import Mock, patch

from mirrordesk import phone_camera as cam


def synthetic_frame():
    # One 16x16 H.264 baseline I_PCM macroblock, no encoder dependency.
    def ue(n):
        bits = bin(n+1)[2:]
        return "0"*(len(bits)-1)+bits
    def bits(s):
        s += "0"*(-len(s)%8)
        return int(s,2).to_bytes(len(s)//8,"big")
    start = b"\0\0\0\x01"
    sps = start + bytes([0x67,66,0,10]) + bits(ue(0)*4 + ue(1) + "0" + ue(0)*2 + "11001")
    pps = start + b"\x68" + bits("1100" + "111" + "000" + "111" + "0001")
    header = bits(ue(0)+ue(2)+ue(0)+"0000"+ue(0)+"0000"+"00"+ue(0)+ue(25))
    idr = start + b"\x65" + header + bytes([80])*256 + bytes([100])*64 + bytes([150])*64 + b"\x80"
    return sps+pps, idr


class CameraTests(unittest.TestCase):
    def test_mirror_and_rate(self):
        pixels = memoryview(bytearray(range(12))).cast("B", (3, 4))
        mirrored = cam.mirror_nv12(pixels)
        self.assertEqual(mirrored.tolist(), [[3, 2, 1, 0], [7, 6, 5, 4], [10, 11, 8, 9]])
        cmd = cam.preview_command("scrcpy", "usb", "front", None, 15, True)
        self.assertIn("--display-orientation=flip0", cmd)
        self.assertIn("--camera-fps=15", cmd)

    def test_preview(self):
        cmd = cam.preview_command("scrcpy", "usb", "front", None)
        self.assertIn("--camera-facing=front", cmd)
        self.assertIn("--no-audio", cmd)
        self.assertIn("--no-control", cmd)
        self.assertIn("--max-size=1920", cmd)
        self.assertIn("--camera-size=1920x1080", cam.preview_command("scrcpy", "usb", "back", "1920x1080"))

    def test_packet_bounds(self):
        with self.assertRaises(RuntimeError):
            next(cam.packets(io.BytesIO(struct.pack(">QI", 0, 0xffffffff))))
        with self.assertRaises(EOFError):
            next(cam.packets(io.BytesIO(struct.pack(">QI", 0, 32))))

    @unittest.skipUnless(os.name == "nt" and (cam.TOOLS / "avcodec-62.dll").exists(), "requires scrcpy for Windows")
    def test_decode_and_virtual_output(self):
        config, key = synthetic_frame()
        stream = io.BytesIO(struct.pack(">QI", 1<<62, len(config)) + config +
                            struct.pack(">QI", 1<<61, len(key)) + key)
        decoder = cam.Decoder()
        try:
            frame, = decoder.decode(next(cam.packets(stream)))
        finally:
            decoder.close()
        self.assertEqual(frame.shape, (24, 16))
        self.assertEqual(frame[0, 0], 80)
        self.assertEqual(frame.tolist()[16][:4], [100, 150, 100, 150])
        self.assertTrue(cam.preview_pixels(frame).startswith(b"P6\n234 234\n255\n"))
        name = "MirrorDeskTest" + uuid.uuid4().hex
        output = cam.Output(16, 16, 30, name)
        try:
            with self.assertRaises(RuntimeError):
                cam.Output(16, 16, 30, name)
            for seq in range(1, 5):
                output.send(frame)
                self.assertEqual(output.header[:3], [seq, seq, 2])
                self.assertEqual(ct.string_at(output.addr+output.header[3+seq%3]+32, 384), frame.tobytes())
            with mmap.mmap(-1, 96+416*3, tagname=name, access=mmap.ACCESS_READ) as reader:
                seq, state = struct.unpack_from("<II", reader, 4)
                self.assertEqual((seq, state), (4, 2))
                self.assertEqual(struct.unpack_from("<II4xQ", reader, 28), (16, 16, 333333))
                start = struct.unpack_from("<I", reader, 12+4*(seq%3))[0]+32
                self.assertEqual(reader[start:start+384], frame.tobytes())
        finally:
            output.close()
        cam.Output(16, 16, 30, name).close()

    def test_cleanup_after_connection_failure(self):
        session = cam.Session(Mock(adb="adb"), "serial", "front", "1280x720", True)
        with patch.object(cam, "has_driver", return_value=True), patch.object(cam, "Decoder"), \
             patch.object(session, "command", side_effect=["", "50000", "", ""]) as cmd, \
             patch.object(session, "launch") as launch, patch.object(session, "connect", side_effect=TimeoutError):
            session.run()
            args = launch.call_args.args[0]
            self.assertIn("video_source=camera", args)
            self.assertIn("audio=false", args)
            self.assertIn("camera_facing=front", args)
            self.assertEqual(cmd.call_args_list[-2].args, ("forward", "--remove", "tcp:50000"))
            self.assertEqual(cmd.call_args.args[-1], cmd.call_args_list[0].args[-1])
