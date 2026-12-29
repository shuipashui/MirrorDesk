"""Android camera preview and Windows OBS Virtual Camera output."""
import ctypes as ct
import os
import queue
import socket
import struct
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk
import uuid

from mirrordesk.paths import TOOLS_ROOT
from mirrordesk import mirror_window as mw
from PIL import Image

TOOLS = TOOLS_ROOT / "scrcpy" / "scrcpy-win64-v4.1"
CAMERAS = {"后置": "back", "前置": "front"}
SIZES = {"720p": "1280x720", "1080p": "1920x1080", "自动": None}


def has_driver():
    if os.name != "nt":
        return False
    import winreg
    path = r"CLSID\{860BB310-5D01-11D0-BD3B-00A0C911CE86}\Instance"
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, path) as category:
            for i in range(winreg.QueryInfoKey(category)[0]):
                try:
                    with winreg.OpenKey(category, winreg.EnumKey(category, i)) as key:
                        if winreg.QueryValueEx(key, "FriendlyName")[0] == "OBS Virtual Camera":
                            return True
                except OSError:
                    continue
    except OSError:
        pass
    return False


class Output:
    """OBS shared/obs-shared-memory-queue ABI: triple-buffered NV12."""
    def __init__(self, width, height, fps, name="OBSVirtualCamVideo"):
        self.shape = (height*3//2, width)
        self.size = width * height * 3 // 2
        step = (self.size + 32 + 31) & ~31
        self.offsets = [96 + i*step for i in range(3)]
        total = 96 + 3*step
        k = self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        ptr, uint = ct.c_void_p, ct.c_uint32
        k.CreateFileMappingW.argtypes = [ptr, ptr, uint, uint, uint, ct.c_wchar_p]
        k.CreateFileMappingW.restype = ptr
        k.MapViewOfFile.argtypes = [ptr, uint, uint, uint, ct.c_size_t]
        k.MapViewOfFile.restype = ptr
        k.CloseHandle.argtypes = k.UnmapViewOfFile.argtypes = [ptr]
        ct.set_last_error(0)
        handle = k.CreateFileMappingW(-1, None, 4, 0, total, name)
        err = ct.get_last_error()
        if not handle:
            raise ct.WinError(err)
        try:
            if err == 183:
                raise RuntimeError("虚拟摄像头已占用，请先停止 OBS 或其他程序的虚拟输出")
            self.addr = k.MapViewOfFile(handle, 2, 0, 0, total)
            if not self.addr:
                raise ct.WinError(ct.get_last_error())
        except Exception:
            k.CloseHandle(handle)
            raise
        # Keep the named section discoverable by camera clients until stop.
        self.handle = handle
        self.header = (uint * 9).from_address(self.addr)
        self.header[:] = [0, 0, 1, *self.offsets, 0, width, height]
        ct.c_uint64.from_address(self.addr + 40).value = round(10_000_000 / fps)

    def send(self, frame):
        if not self.addr or frame.shape != self.shape or frame.nbytes != self.size or not frame.c_contiguous or frame.readonly:
            raise ValueError("虚拟摄像头帧尺寸异常")
        seq = (self.header[0] + 1) & 0xffffffff
        self.header[0] = seq
        dest = self.addr + self.offsets[seq % 3]
        ct.c_uint64.from_address(dest).value = time.monotonic_ns()
        ct.memmove(dest + 32, ct.byref(ct.c_ubyte.from_buffer(frame)), self.size)
        self.header[1] = seq
        self.header[2] = 2

    def close(self):
        if self.addr:
            self.header[2] = 3
            self.kernel.UnmapViewOfFile(self.addr)
            self.kernel.CloseHandle(self.handle)
            self.addr = None


# Only the stable leading fields used by bundled libavcodec 62 / libavutil 60.
class Packet(ct.Structure):
    _fields_ = [("buf", ct.c_void_p), ("pts", ct.c_int64), ("dts", ct.c_int64), ("data", ct.c_void_p)]


class Frame(ct.Structure):
    _fields_ = [("data", ct.c_void_p*8), ("stride", ct.c_int*8), ("extended", ct.c_void_p),
                ("width", ct.c_int), ("height", ct.c_int), ("samples", ct.c_int), ("format", ct.c_int)]


class Decoder:
    def __init__(self):
        codec = ct.CDLL(str(TOOLS / "avcodec-62.dll"))
        util = ct.CDLL(str(TOOLS / "avutil-60.dll"))
        p, n = ct.c_void_p, ct.c_int

        def api(lib, name, result, *args):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            return fn

        self.free_context = api(codec, "avcodec_free_context", None, ct.POINTER(p))
        self.free_packet = api(codec, "av_packet_free", None, ct.POINTER(p))
        self.free_frame = api(util, "av_frame_free", None, ct.POINTER(p))
        self.new_packet = api(codec, "av_new_packet", n, p, n)
        self.unref = api(codec, "av_packet_unref", None, p)
        self.send = api(codec, "avcodec_send_packet", n, p, p)
        self.receive = api(codec, "avcodec_receive_frame", n, p, p)
        decoder = api(codec, "avcodec_find_decoder_by_name", p, ct.c_char_p)(b"h264")
        if not decoder:
            raise RuntimeError("缺少 H.264 解码器")
        self.ctx = p(api(codec, "avcodec_alloc_context3", p, p)(decoder))
        self.packet = p(api(codec, "av_packet_alloc", p)())
        self.frame = p(api(util, "av_frame_alloc", p)())
        if not all((self.ctx, self.packet, self.frame)) or api(codec, "avcodec_open2", n, p, p, p)(self.ctx, decoder, None) < 0:
            self.close()
            raise RuntimeError("视频解码器初始化失败")

    def close(self):
        self.free_packet(ct.byref(self.packet))
        self.free_frame(ct.byref(self.frame))
        self.free_context(ct.byref(self.ctx))

    def decode(self, packet):
        if self.new_packet(self.packet, len(packet)) < 0:
            raise MemoryError()
        try:
            ct.memmove(Packet.from_address(self.packet.value).data, packet, len(packet))
            if self.send(self.ctx, self.packet) < 0:
                raise RuntimeError("摄像头视频数据无效")
        finally:
            self.unref(self.packet)
        while True:
            result = self.receive(self.ctx, self.frame)
            if result == -11:  # AVERROR(EAGAIN)
                return
            if result < 0:
                raise RuntimeError("摄像头解码失败")
            yield self.nv12(Frame.from_address(self.frame.value))

    @staticmethod
    def nv12(frame):
        w, h = frame.width, frame.height
        if frame.format not in (0, 12) or min(w, h) < 2 or max(w, h) > 4096 or (w | h) & 1:
            raise RuntimeError("视频格式不支持，请改用 720p")
        out = bytearray(w*h*3//2)
        for i in range(3):
            width, height = (w, h) if i == 0 else (w//2, h//2)
            stride = frame.stride[i]
            if not frame.data[i] or not width <= stride <= 16384:
                raise RuntimeError("摄像头视频平面无效")
            if i == 0 and stride == w:
                ct.memmove(ct.byref(ct.c_ubyte.from_buffer(out)), frame.data[i], w*h)
                continue
            # FFmpeg may pad each row. Strip that padding in the native raw decoder.
            buf = (ct.c_ubyte * ((height-1)*stride+width)).from_address(frame.data[i])
            plane = Image.frombytes("L", (width, height), buf, "raw", "L", stride, 1)
            if i == 0:
                out[:w*h] = plane.tobytes()
            else:
                out[w*h+i-1::2] = plane.tobytes()
        return memoryview(out).cast("B", (h*3//2, w))


def nv12_planes(frame):
    rows, w = frame.shape
    h = rows*2//3
    data = frame.cast("B")
    y = Image.frombuffer("L", (w, h), data[:w*h], "raw", "L", 0, 1)
    uv = bytes(data[w*h:])
    return y, Image.frombytes("L", (w//2, h//2), uv[::2]), Image.frombytes("L", (w//2, h//2), uv[1::2])


def mirror_nv12(frame):
    y, u, v = (plane.transpose(Image.Transpose.FLIP_LEFT_RIGHT) for plane in nv12_planes(frame))
    size = y.width*y.height
    out = bytearray(frame.nbytes)
    out[:size] = y.tobytes()
    out[size::2], out[size+1::2] = u.tobytes(), v.tobytes()
    return memoryview(out).cast("B", frame.shape)


def preview_pixels(frame):
    y, u, v = nv12_planes(frame)
    scale = min(416/y.width, 234/y.height)
    size = max(1, round(y.width*scale)), max(1, round(y.height*scale))
    # Only convert the preview, leaving the OBS stream in native NV12.
    luma = y.resize(size).point(lambda p: (p-16)*255/219)
    chroma = [plane.resize(size).point(lambda p: (p-128)*255/224+128) for plane in (u, v)]
    rgb = Image.merge("YCbCr", (luma, *chroma)).convert("RGB")
    return f"P6\n{rgb.width} {rgb.height}\n255\n".encode() + rgb.tobytes()


def preview_command(client, serial, facing, size, fps=None, mirror=False):
    cmd = [client, "--serial", serial, "--video-source=camera", "--camera-facing="+facing,
           "--no-audio", "--no-control", "--window-title", "MirrorDesk · 手机摄像头"]
    if size:
        cmd.append("--camera-size="+size)
    else:
        cmd.append("--max-size=1920")
    if fps:
        cmd.append(f"--camera-fps={fps}")
    if mirror:
        cmd.append("--display-orientation=flip0")
    return cmd


def packets(stream):
    # scrcpy 4.1 with stream metadata off, frame metadata on.
    config = b""
    while True:
        header = stream.read(12)
        if len(header) != 12:
            raise EOFError("摄像头连接已断开")
        flags, size = struct.unpack(">QI", header)
        if not 0 < size <= 16*1024*1024:
            raise RuntimeError("摄像头视频包异常")
        data = stream.read(size)
        if len(data) != size:
            raise EOFError("摄像头视频包不完整")
        if flags & (1 << 62):
            config = data
        else:
            yield config + data
            config = b""


class Session:
    def __init__(self, app, serial, facing, size, virtual, fps=None, mirror=False):
        self.fps, self.mirror = fps, mirror
        self.adb = [app.adb, "-s", serial]
        self.client = app.scrcpy
        self.log = app.log
        self.facing, self.size, self.virtual = facing, size, virtual
        self.stop = threading.Event()
        self.events = queue.SimpleQueue()
        self.proc = self.sock = None
        self.thumbnail = None
        self.thread = threading.Thread(target=self.run)

    def cancel(self):
        self.stop.set()
        sock, proc = self.sock, self.proc
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def launch(self, args):
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, env=dict(os.environ, ADB=self.adb[0]),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        def reader(proc):
            with proc.stdout:
                for line in proc.stdout:
                    self.log("[摄像头] " + line.decode("utf8", "replace").strip())
                    if not self.virtual and b"Texture:" in line:
                        self.events.put("手机摄像头预览中")
        threading.Thread(target=reader, args=(self.proc,), daemon=True).start()
        if self.stop.is_set():
            self.cancel()

    def command(self, *args):
        result = subprocess.run(self.adb + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = result.stdout.decode("utf8", "replace").strip()
        if result.returncode:
            raise RuntimeError(text or "ADB 连接失败")
        return text

    def run(self):
        message = "摄像头已停止"
        try:
            if self.virtual:
                self.stream()
            else:
                self.launch(preview_command(self.client, self.adb[-1], self.facing, self.size, self.fps, self.mirror))
                if self.proc.wait() and not self.stop.is_set():
                    raise RuntimeError("预览失败，请检查 Android 版本、相机占用或改用自动分辨率")
        except Exception as exc:
            if not self.stop.is_set():
                self.log(f"[摄像头] {exc}")
                message = str(exc)[:100] + "，详情见运行日志"
        finally:
            self.cancel()
            if self.proc:
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.thumbnail = None
            self.events.put(message)

    def stream(self):
        if not has_driver():
            raise RuntimeError("未检测到 OBS Virtual Camera，请安装 OBS Studio")
        decoder = Decoder()
        port = output = None
        ident = f"{uuid.uuid4().int & 0x7fffffff:08x}"
        remote = f"/data/local/tmp/mirrordesk-camera-{ident}.jar"
        try:
            self.command("push", str(TOOLS / "scrcpy-server"), remote)
            if self.stop.is_set():
                return
            port = int(self.command("forward", "tcp:0", "localabstract:scrcpy_"+ident))
            opts = ["scid="+ident, "tunnel_forward=true", "audio=false", "control=false", "cleanup=false",
                    "video_source=camera", "camera_facing="+self.facing, "send_device_meta=false",
                    "send_stream_meta=false", "send_frame_meta=true", "send_dummy_byte=true",
                    "camera_size="+self.size if self.size else "max_size=1920"]
            if self.fps:
                opts.append(f"camera_fps={self.fps}")
            if self.stop.is_set():
                return
            self.launch(self.adb + ["shell", "CLASSPATH="+remote, "app_process", "/",
                                    "com.genymobile.scrcpy.Server", "4.1", *opts])
            with self.connect(port) as sock, sock.makefile("rb") as stream:
                last = 0
                for packet in packets(stream):
                    if self.stop.is_set():
                        break
                    for frame in decoder.decode(packet):
                        h, w = frame.shape[0]*2//3, frame.shape[1]
                        if output is None:
                            output = Output(w, h, self.fps or 30)
                            self.events.put(f"虚拟输出中 · {w} × {h} · 会议软件请选择 OBS Virtual Camera")
                        if self.mirror:
                            frame = mirror_nv12(frame)
                        output.send(frame)
                        now = time.monotonic()
                        if now-last >= .1:
                            last = now
                            self.thumbnail = preview_pixels(frame)
        finally:
            if output:
                output.close()
            decoder.close()
            if self.sock:
                self.sock.close()
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            try:
                if port:
                    self.command("forward", "--remove", f"tcp:{port}")
                self.command("shell", "rm", "-f", remote)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                self.log(f"[摄像头] 清理连接失败 {exc}")

    def connect(self, port):
        deadline = time.monotonic()+10
        while not self.stop.is_set() and self.proc.poll() is None and time.monotonic() < deadline:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=1)
                if self.sock.recv(1) == b"\0":
                    self.sock.settimeout(8)
                    return self.sock
            except OSError:
                pass
            if self.sock:
                self.sock.close()
            self.stop.wait(.1)
        raise RuntimeError("无法启动手机摄像头，请检查连接或相机占用")


def open_camera(app):
    active = getattr(app, "camera_session", None)
    if active and active.thread.is_alive() and "摄像头投屏" not in app.dialogs:
        app.status.configure(text="摄像头正在关闭，请稍后重试")
        return
    body = app.dialog_body("摄像头投屏")
    if body is None:
        return
    dialog = body.master
    device = app.selected_device()
    if not device or device.state != "device":
        dialog.destroy()
        return
    ttk.Label(body, text=f"{device.model or device.serial}   ·   Android 12 及以上   ·   无音频",
              style="Sub.TLabel").pack(anchor="w")
    row = ttk.Frame(body)
    row.pack(fill="x", pady=12)
    fields = []
    rates = {"自动": None, "15 fps": 15, "30 fps": 30}
    for label, options in (("镜头", CAMERAS), ("分辨率", SIZES), ("帧率", rates)):
        ttk.Label(row, text=label).pack(side="left", padx=(0, 6))
        box = ttk.Combobox(row, values=list(options), state="readonly", width=8)
        box.current(0)
        box.pack(side="left", padx=(0, 16))
        fields.append(box)
    mirror = tk.BooleanVar(value=False)
    flip = ttk.Checkbutton(body, text="水平镜像（预览和虚拟输出同步）", variable=mirror)
    flip.pack(anchor="w", pady=(0, 6))
    virtual = tk.BooleanVar(value=False)
    check = ttk.Checkbutton(body, text="输出到 OBS Virtual Camera，供会议软件使用", variable=virtual)
    check.pack(anchor="w")
    info = ttk.Label(body, style="Sub.TLabel", wraplength=app.px(395))
    info.pack(anchor="w", pady=6)
    install = ttk.Button(body, text="打开 OBS 官方下载页", command=lambda: os.startfile("https://obsproject.com/download"))
    if has_driver():
        info.configure(text="已检测到虚拟摄像头。请保持 OBS 自身的虚拟输出关闭。")
    else:
        info.configure(text="仅预览无需安装。虚拟输出需安装 OBS Studio 的虚拟摄像头组件。")
        install.pack(anchor="w")
    preview = ttk.Label(body, anchor="center")
    status = ttk.Label(body, text="关闭此窗口会停止摄像头", wraplength=app.px(395))
    status.pack(anchor="w", pady=10)
    actions = ttk.Frame(body)
    actions.pack(fill="x")
    switch = ttk.Button(actions, text="切换前后镜头")
    switch.pack(side="right", padx=(10, 0))
    button = ttk.Button(actions, style="Primary.TButton", text="开始预览")
    button.pack(fill="x", expand=True)
    session = None
    restarting = False
    overlay = None

    def lens_button(parent):
        return tk.Button(parent, text="⇄  切换镜头", font=("Microsoft YaHei UI", 10),
                         fg="white", bg="#24334a", activebackground="#2459de",
                         activeforeground="white", bd=0, padx=app.px(10), pady=app.px(5),
                         cursor="hand2", command=change_lens)

    def follow_preview():
        nonlocal overlay
        proc = session.proc
        hwnd = mw.find_window(proc) if proc and not session.stop.is_set() else None
        bounds = mw.window_bounds(hwnd) if hwnd and mw.foreground(hwnd) and not mw.user.IsIconic(hwnd) else None
        if not bounds:
            if overlay:
                overlay.withdraw()
            return
        if not overlay:
            overlay = tk.Toplevel(dialog)
            overlay.withdraw()
            overlay.overrideredirect(True)
            lens_button(overlay).pack()
            overlay.attributes("-alpha", .88)
            mw.prepare_sidebar(overlay)
        left, top, right, bottom = bounds[0]
        x = max(left, right-overlay.winfo_reqwidth()-app.px(16))
        y = max(top, bottom-overlay.winfo_reqheight()-app.px(16))
        overlay.geometry(f"+{x}+{y}")
        if not overlay.winfo_ismapped():
            overlay.deiconify()
        mw.stack_sidebar(overlay, proc)

    def refresh():
        button.configure(text="启动虚拟摄像头" if virtual.get() else "开始预览")

    def poll():
        nonlocal restarting
        if not dialog.winfo_exists():
            return
        done = not session.thread.is_alive()
        while not session.events.empty():
            status.configure(text=session.events.get())
        if done:
            if overlay:
                overlay.withdraw()
            preview.pack_forget()
            preview.configure(image="")
            preview.last = preview.image = None
            session.thumbnail = None
            app.camera_session = None
            for field in fields:
                field.configure(state="readonly")
            check.configure(state="normal")
            flip.configure(state="normal")
            switch.configure(state="normal")
            button.configure(state="normal")
            refresh()
            if restarting:
                restarting = False
                toggle()
            return
        image = session.thumbnail
        if not session.virtual and os.name == "nt":
            follow_preview()
        if image and image is not getattr(preview, "last", None):
            preview.last = image
            preview.image = tk.PhotoImage(data=image, format="PPM")
            preview.configure(image=preview.image)
            preview.pack(before=status, fill="x")
            preview_switch.place(relx=1, rely=1, x=-8, y=-8, anchor="se")
        app.after(80, poll)

    def change_lens():
        nonlocal restarting
        if restarting or (session and app.camera_session is session and session.stop.is_set()):
            return
        fields[0].current(1-fields[0].current())
        if session and app.camera_session is session:
            restarting = True
            toggle()

    def toggle():
        nonlocal session
        if session and app.camera_session is session:
            session.cancel()
            switch.configure(state="disabled")
            button.configure(state="disabled")
            status.configure(text="正在切换镜头…" if restarting else "正在停止…")
            return
        if virtual.get() and not has_driver():
            status.configure(text="未检测到 OBS Virtual Camera，请先安装或取消勾选")
            return
        session = Session(app, device.serial, CAMERAS[fields[0].get()], SIZES[fields[1].get()],
                          virtual.get(), rates[fields[2].get()], mirror.get())
        app.camera_session = session
        for field in fields:
            field.configure(state="disabled")
        check.configure(state="disabled")
        flip.configure(state="disabled")
        status.configure(text="正在连接手机摄像头…")
        button.configure(text="停止摄像头")
        session.thread.start()
        poll()

    def close(event):
        if event.widget == dialog and session:
            session.cancel()
            session.thumbnail = None

    dialog.bind("<Destroy>", close, add=True)
    preview_switch = lens_button(preview)
    button.configure(command=toggle)
    switch.configure(command=change_lens)
    check.configure(command=refresh)
    app.position_device(dialog, device.serial)
