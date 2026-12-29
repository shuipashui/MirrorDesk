"""Loopback-only, per-scrcpy-session sharing host for Windows."""
import hmac
import http.server
import json
import mmap
import secrets
import struct
import threading
import time
import webbrowser

from mirrordesk.paths import TOOLS_ROOT

ASSETS = TOOLS_ROOT / "share"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/host.js": ("host.js", "application/javascript; charset=utf-8"),
         "/host.css": ("host.css", "text/css; charset=utf-8")}
SIZE = 4096 + 1280 * 1280 * 3 // 2


def check_assets():
    for name, _ in FILES.values():
        if not (ASSETS / name).is_file():
            raise FileNotFoundError("缺少分享组件，请完整解压 MirrorDesk")


def channel():
    return "Local\\MirrorDesk-" + secrets.token_hex(24)


class Bridge:
    """Layout shared with direct_input/share.inc. Frame and control use separate slots."""
    def __init__(self, name, memory=None):
        self.memory = memory if memory is not None else mmap.mmap(-1, SIZE, tagname=name)
        self.lock = threading.Lock()
        self.frame_lock = threading.Lock()
        self.shape = None
        self.memory[:4096] = bytes(4096)
        self.put(0, 1)

    def get(self, index):
        return struct.unpack_from("<i", self.memory, index * 4)[0]

    def put(self, index, value):
        struct.pack_into("<i", self.memory, index * 4, value)

    def frame(self, stopped):
        with self.frame_lock:
            if stopped.is_set():
                raise ConnectionError()
            self.put(1, 1)
            limit = time.monotonic() + (3 if self.shape else 12)
            while not self.get(2):
                if stopped.wait(.005) or time.monotonic() >= limit:
                    raise TimeoutError("未收到 scrcpy 视频帧，请检查是否使用新版投屏组件")
            self.put(1, 0)
            sw, sh, w, h, rotation = struct.unpack_from("<5i", self.memory, 12)
            if (self.get(2) != 1 or not 2 <= w <= 1280 or not 2 <= h <= 1280
                    or (w | h) & 1 or not w <= sw <= 16384 or not h <= sh <= 16384
                    or not 0 <= rotation <= 3):
                raise ValueError("不支持此画面格式或翻转方式")
            with self.lock:
                if self.shape and self.shape != (sw, sh, w, h, rotation):
                    self.put(10, 0)
                    raise ValueError("手机方向或尺寸改变，请重新分享")
                self.shape = (sw, sh, w, h, rotation)
                header = struct.pack("<4I", w, h, rotation, int(bool(self.get(10))))
            data = self.memory[4096:4096 + w*h*3//2]
            self.put(2, 0)
            return header + data

    def control(self, command, cropped):
        with self.lock:
            if self.memory.closed or not self.shape or not self.get(0):
                return False
            if command == "grant":
                self.put(10, secrets.randbelow(0x7ffffffe) + 1)
                return True
            if command == "revoke":
                self.put(10, 0)
                return True
            grant = self.get(10)
            if (not grant or not isinstance(command, list) or len(command) != 3
                    or not all(type(n) is int for n in command)):
                return False
            action, x, y = command
            sw, sh, w, h, _ = self.shape
            if action == 3:
                if cropped or x not in (3, 4, 187) or y != 0:
                    return False
            elif action in (0, 1, 2) and 0 <= x < w and 0 <= y < h:
                x = round(x*(sw-1)/(w-1))
                y = round(y*(sh-1)/(h-1))
            else:
                return False
            head = self.get(8) & 63
            if (head+1) % 64 == self.get(9):
                self.put(10, 0)
                return False
            struct.pack_into("<6i", self.memory, 64+head*24, action, x, y, sw, sh, grant)
            self.put(8, (head+1) % 64)
            return True

    def close(self):
        with self.frame_lock, self.lock:
            self.put(10, 0)
            self.put(0, 0)
            self.memory.close()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def reply(self, status, data=b"", mime="application/octet-stream", source=None):
        self.send_response(status)
        if source:
            generation, cropped = source
            self.send_header("X-Source", str(generation))
            self.send_header("X-Cropped", "1" if cropped else "0")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self' wss://0.peerjs.com https://0.peerjs.com; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path not in FILES:
            return self.reply(404)
        name, mime = FILES[self.path]
        self.reply(200, (ASSETS / name).read_bytes(), mime)

    def do_POST(self):
        s = self.server
        if (self.headers.get("Host") != s.host or self.headers.get("Origin") != "http://" + s.host
                or not hmac.compare_digest(self.headers.get("X-MirrorDesk", "").encode(), s.secret.encode())
                or self.headers.get("Transfer-Encoding") or s.stopped.is_set()):
            self.close_connection = True
            return self.reply(403)
        length = self.headers.get("Content-Length", "0")
        if not length.isascii() or not length.isdigit() or len(length) > 3 or int(length) > 128:
            self.close_connection = True
            return self.reply(400)
        data = self.rfile.read(int(length))
        if self.path == "/stop":
            s.disconnect()
            return self.reply(204)
        if self.path == "/frame":
            status, frame, source = s.read_frame()
            return self.reply(status, frame, source=source)
        if self.path == "/control":
            try:
                cmd = json.loads(data)
            except (ValueError, UnicodeError):
                return self.reply(400)
            if s.control(cmd, self.headers.get("X-Source")):
                return self.reply(204)
            return self.reply(403)
        return self.reply(404)


class ShareServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, process, bridge=None):
        check_assets()
        self.stopped = threading.Event()
        self.closed = threading.Event()
        self.secret = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.generation = 1
        self.process = process
        self.serial = vars(process).get("share_serial")
        self.cropped = bool(vars(process).get("active_crop"))
        self.seen = time.monotonic() + 30
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        try:
            self.bridge = bridge or Bridge(process.share_channel)
        except Exception:
            self.server_close()
            raise
        self.timeout = .25

    @property
    def url(self):
        return "http://" + self.host + "/#" + self.secret + ("-crop" if self.cropped else "-full")

    def handle_error(self, request, client_address):
        # Browser may close a pending frame request while navigating away.
        pass

    def read_frame(self):
        with self.lock:
            bridge, cancel = self.bridge, self.cancel
            self.seen = time.monotonic() + (12 if bridge and not bridge.shape else 0)
            if not bridge:
                return 204, b"", None
        try:
            data = bridge.frame(cancel)
        except (ValueError, TimeoutError, ConnectionError) as exc:
            with self.lock:
                if cancel.is_set():
                    return 204, b"", None
                self.stopped.set()
                return 409, str(exc).encode(), None
        with self.lock:
            if cancel.is_set():
                return 204, b"", None
            self.seen = time.monotonic()
            return 200, data, (self.generation, self.cropped)

    def control(self, command, generation):
        with self.lock:
            # The previous bridge has already been revoked during a switch.
            if command == "revoke" and (not self.bridge or generation != str(self.generation)):
                return True
            return (not self.stopped.is_set() and self.bridge is not None
                    and generation == str(self.generation)
                    and self.bridge.control(command, self.cropped))

    def pause(self, process, region):
        with self.lock:
            if self.stopped.is_set() or self.process is not process:
                return
            self.cancel.set()
            self.bridge.close()
            self.bridge = self.process = None
            self.target = region
            self.deadline = time.monotonic() + 15

    def resume(self, process):
        with self.lock:
            if self.stopped.is_set() or self.process is not None:
                return
            if (not process or process.poll() is not None or not vars(process).get("share_channel")
                    or vars(process).get("share_serial") != self.serial
                    or vars(process).get("active_crop") != self.target or time.monotonic() >= self.deadline):
                self.stopped.set()
                return
            try:
                self.bridge = Bridge(process.share_channel)
            except (OSError, ValueError):
                self.stopped.set()
                return
            self.cancel = threading.Event()
            self.generation += 1
            self.cropped = bool(self.target)
            self.process = process
            process.share_server = self
            self.seen = time.monotonic() + 12

    def disconnect(self):
        with self.lock:
            self.stopped.set()
            self.cancel.set()
            if self.bridge:
                with self.bridge.lock:
                    if not self.bridge.memory.closed:
                        self.bridge.put(10, 0)
                        self.bridge.put(0, 0)

    def alive(self):
        with self.lock:
            now = time.monotonic()
            if self.stopped.is_set():
                return False
            if self.process is None:
                return now < self.deadline
            return self.process.poll() is None and now - self.seen < 10

    def serve(self):
        try:
            while self.alive():
                self.handle_request()
        finally:
            self.disconnect()
            self.server_close()
            if self.bridge:
                self.bridge.close()
            self.closed.set()

    def start(self):
        threading.Thread(target=self.serve, daemon=True).start()


def pause(process, region):
    server = vars(process).get("share_server")
    if server:
        server.pause(process, region)


def process_exited(process):
    server = vars(process).get("share_server")
    if server and server.process is process:
        server.disconnect()


def resume(previous, process):
    server = vars(previous).pop("share_server", None)
    if server:
        server.resume(process)


def stop(process):
    if process is not None:
        server = getattr(process, "__dict__", {}).get("share_server")
        if server:
            server.disconnect()


def active(process):
    server = getattr(process, "__dict__", {}).get("share_server")
    return bool(server and not server.stopped.is_set())


def toggle(app):
    device = app.selected_device()
    if not device:
        return
    process = app.processes.get(device.serial)
    if not process or process.poll() is not None:
        app.start_mirror()
        process = app.processes.get(device.serial)
    if not process or process.poll() is not None:
        return
    if active(process):
        stop(process)
        app.status.configure(text="已停止此设备的远程分享")
        return
    if process in app.stopping:
        return
    previous = vars(process).get("share_server")
    if previous and not previous.closed.wait(.35):
        app.status.configure(text="正在结束上次分享，请稍后重试")
        return
    if not vars(process).get("share_channel"):
        app.status.configure(text="请使用随附的 scrcpy-direct 组件重新投屏后分享")
        return
    try:
        server = ShareServer(process)
        process.share_server = server
        server.start()
        if not webbrowser.open(server.url, new=2):
            raise OSError("请设置默认浏览器为 Chrome 或 Edge")
        app.status.configure(text="已打开分享管理页 · 在设备菜单中可停止分享")
    except (OSError, ValueError) as exc:
        stop(process)
        app.status.configure(text="分享启动失败 · " + str(exc)[:90])
