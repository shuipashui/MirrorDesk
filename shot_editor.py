"""Local PNG editing. Coordinates and exported edits use original image pixels."""
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


# Pass the edited PNG through stdin. No script files or screenshot files on disk.
OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$engineType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Read-Operation($op, $type) {
    $task = $method.MakeGenericMethod($type).Invoke($null, @($op))
    $task.GetAwaiter().GetResult()
}
$lang = $engineType::AvailableRecognizerLanguages | Where-Object LanguageTag -like 'LANGUAGE-*' | Select-Object -First 1
if (!$lang) { $lang = $engineType::AvailableRecognizerLanguages | Where-Object LanguageTag -eq 'LANGUAGE' | Select-Object -First 1 }
if (!$lang -and 'LANGUAGE' -ne 'auto') { exit 3 }
$engine = if ($lang) {$engineType::TryCreateFromLanguage($lang)} else {$engineType::TryCreateFromUserProfileLanguages()}
if (!$engine) { exit 3 }
$bytes = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream([IO.MemoryStream]::new($bytes))
$decoder = Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Read-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Read-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
"""


def recognize(image, language="auto"):
    import base64
    import cv2
    import subprocess
    if language not in ("auto", "zh-Hans", "en", "ja"):
        raise ValueError("无效的识别语言")
    if max(image.shape[:2]) > 4096:
        scale = 4096/max(image.shape[:2])
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    png = cv2.imencode(".png", image)[1]
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command",
                             OCR_SCRIPT.replace("LANGUAGE", language)],
                            input=base64.b64encode(png), capture_output=True, timeout=30,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode == 3:
        raise ValueError("未安装该语言的 Windows OCR 组件，请切换语言")
    if result.returncode:
        raise ValueError("Windows 文字识别失败，请检查本机 OCR 组件")
    return result.stdout.decode("utf8").strip().replace("\r\n", "\n")



def video_region(first, second):
    """Suggest a moving rectangle, ignoring small animations and static controls."""
    import cv2
    import numpy as np
    if first.shape != second.shape:
        return None
    h, w = first.shape[:2]
    change = cv2.cvtColor(cv2.absdiff(first, second), cv2.COLOR_BGR2GRAY)
    mask = (change > 15).astype(np.uint8)
    kernel = np.ones((max(3, h//35), max(3, w//20)), np.uint8)
    joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects = [cv2.boundingRect(c) for c in contours]
    for x, y, width, height in sorted(rects, key=lambda r:r[2]*r[3], reverse=True):
        if width < w*.38 or height < h*.10 or width*height < w*h*.08:
            continue
        if mask[y:y+height,x:x+width].mean() < .05:
            continue
        if width > .87*w:
            x, width = 0, w
        return x, y, x+width, y+height
    return None


def decode(data):
    import cv2
    import numpy as np
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("无法读取截图")
    return image


def dib(image):
    import cv2
    ok, bmp = cv2.imencode(".bmp", image)
    if not ok:
        raise ValueError("无法转换截图")
    return bmp.tobytes()[14:]  # CF_DIB starts at BITMAPINFOHEADER.


def put_clipboard(owner, data):
    if os.name != "nt":
        return False
    k = ct.WinDLL("kernel32", use_last_error=True)
    u = ct.WinDLL("user32", use_last_error=True)
    k.GlobalAlloc.argtypes = [wt.UINT, ct.c_size_t]
    k.GlobalAlloc.restype = k.GlobalLock.restype = u.SetClipboardData.restype = wt.HANDLE
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [wt.HANDLE]
    u.OpenClipboard.argtypes = [wt.HWND]
    u.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    memory = k.GlobalAlloc(2, len(data))
    if not memory:
        return False
    try:
        pointer = k.GlobalLock(memory)
        if not pointer:
            return False
        try:
            ct.memmove(pointer, data, len(data))
        finally:
            k.GlobalUnlock(memory)
        # Capture workers receive a native handle resolved on the Tk thread.
        if not u.OpenClipboard(owner if isinstance(owner, int) else owner.winfo_id()):
            return False
        try:
            if not u.EmptyClipboard() or not u.SetClipboardData(8, memory):
                return False
            memory = None  # Now owned by Windows.
            return True
        finally:
            u.CloseClipboard()
    finally:
        if memory:
            k.GlobalFree(memory)


def apply_edit(image, operation):
    import cv2
    import numpy as np
    tool, points, color, width = operation
    a, b = points[0], points[-1]
    left, right = sorted((a[0], b[0]))
    top, bottom = sorted((a[1], b[1]))
    if tool == "画笔":
        cv2.polylines(image, [np.array(points, dtype=np.int32)], False, color, width, cv2.LINE_AA)
    elif tool == "箭头":
        length = max(1, ((right-left)**2 + (bottom-top)**2)**.5)
        cv2.arrowedLine(image, a, b, color, width, cv2.LINE_AA, tipLength=min(.45, width*5/length))
    elif tool == "方框":
        cv2.rectangle(image, a, b, color, width, cv2.LINE_AA)
    elif right > left and bottom > top:
        area = image[top:bottom+1, left:right+1]
        if tool == "裁剪":
            return area.copy()
        if tool == "马赛克":
            h, w = area.shape[:2]
            block = max(12, width*4)
            small = cv2.resize(area, (max(1, w//block), max(1, h//block)), interpolation=cv2.INTER_AREA)
            area[:] = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return image


class Editor:
    def __init__(self, app, win, name, data):
        self.app, self.win, self.name, self.source = app, win, name, data
        self.image = decode(data)
        self.ops, self.points = [], []
        self.tool = tk.StringVar(master=win, value="裁剪")
        self.color = tk.StringVar(master=win, value="#eb384b")
        win.title("编辑截图 · " + name)
        p = app.px
        win.configure(bg="white")
        bar = ttk.Frame(win, padding=p(10))
        bar.pack(fill="x")
        for tool in ("裁剪", "画笔", "箭头", "方框", "马赛克"):
            tk.Radiobutton(bar, variable=self.tool, value=tool, text=tool, indicatoron=False,
                           bg="#f3f6fb", selectcolor="#dbe8ff", activebackground="#e5edfc",
                           padx=p(9), pady=p(5), borderwidth=0, relief="flat", cursor="hand2").pack(side="left", padx=1)
        for color in ("#eb384b", "#2162da", "#ffc31a", "#142233"):
            tk.Radiobutton(bar, variable=self.color, value=color, bg=color, selectcolor=color,
                           activebackground=color, cursor="hand2", bd=0, highlightthickness=0).pack(side="left", padx=2)
        self.undo_btn = app.make_button(bar, "撤销", self.undo, style="Link.TButton")
        self.undo_btn.pack(side="right")
        footer = ttk.Frame(win, padding=p(10))
        footer.pack(side="bottom", fill="x")
        app.make_button(footer, "另存为", self.save, style="Primary.TButton").pack(side="right")
        app.make_button(footer, "复制图片", self.copy, style="Soft.TButton").pack(side="right", padx=p(8))
        app.make_button(footer, "文字识别 OCR", self.ocr, style="Soft.TButton").pack(side="right")
        self.status = ttk.Label(footer, text="拖动鼠标编辑，Ctrl+Z 撤销", style="Sub.TLabel")
        self.status.pack(side="left")
        self.canvas = tk.Canvas(win, bg="#e7edf4", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<Button-1>", self.start)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.end)
        for key, fn in [("z", self.undo), ("s", self.save), ("c", self.copy)]:
            win.bind("<Control-" + key + ">", lambda _, f=fn: f())
        win.minsize(bar.winfo_reqwidth(), p(300))
        app.position_device(win, getattr(app, "last_capture_serial", app.option_serial), 760, 700)
        win.update_idletasks()
        win.minsize(bar.winfo_reqwidth(), p(300))
        win.lift()
        win.focus_force()

    def draw(self, event=None):
        import cv2
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        ih, iw = self.image.shape[:2]
        self.scale = min(w/iw, h/ih)
        dw, dh = max(1, round(iw*self.scale)), max(1, round(ih*self.scale))
        self.x, self.y = (w-dw)//2, (h-dh)//2
        scaled = cv2.resize(self.image, (dw, dh), interpolation=cv2.INTER_AREA if self.scale < 1 else cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(scaled, cv2.COLOR_BGR2RGB)
        ppm = f"P6\n{dw} {dh}\n255\n".encode() + rgb.tobytes()
        self.preview = tk.PhotoImage(master=c, data=ppm, format="PPM")
        c.delete("all")
        c.create_image(self.x, self.y, anchor="nw", image=self.preview)
        self.undo_btn.configure(state="normal" if self.ops else "disabled")

    def point(self, event):
        h, w = self.image.shape[:2]
        return (min(w-1, max(0, int((event.x-self.x)/self.scale))),
                min(h-1, max(0, int((event.y-self.y)/self.scale))))

    def start(self, event):
        self.points = []
        if (self.x <= event.x < self.x+self.preview.width() and
                self.y <= event.y < self.y+self.preview.height()):
            self.points = [self.point(event)]

    def move(self, event):
        if not self.points:
            return
        tool = self.tool.get()
        c = self.canvas
        point = self.point(event)
        a = self.points[-1] if tool == "画笔" else self.points[0]
        if tool == "画笔":
            self.points.append(point)
        else:
            c.delete("drag")
        coords = [(self.x+x*self.scale, self.y+y*self.scale) for x,y in (a, point)]
        width = self.app.px(3)
        if tool in ("画笔", "箭头"):
            c.create_line(*coords, fill=self.color.get(), width=width, tags="drag",
                          arrow="last" if tool == "箭头" else "none", capstyle="round")
        else:
            c.create_rectangle(*coords, outline=self.color.get() if tool == "方框" else "#2782ff",
                               width=width, tags="drag", dash=() if tool == "方框" else (5, 3))

    def end(self, event):
        if not self.points:
            return
        self.points.append(self.point(event))
        pts, self.points = self.points, []
        if len(set(pts)) > 1:
            op = (self.tool.get(), pts, tuple(bytes.fromhex(self.color.get()[1:])[::-1]),
                  max(1, round(self.app.px(3)/self.scale)))
            self.ops.append(op)
            self.image = apply_edit(self.image, op)
            h, w = self.image.shape[:2]
            self.status.configure(text=f"{w} × {h} 像素")
        self.draw()

    def undo(self):
        if self.ops:
            self.ops.pop()
            self.image = decode(self.source)
            for op in self.ops:
                self.image = apply_edit(self.image, op)
            self.status.configure(text="已撤销")
            self.draw()

    def ocr(self):
        import queue
        import threading
        dialog = self.app.new_dialog(("ocr", id(self)))
        if dialog is None:
            return
        dialog.title("文字识别 · 本机处理")
        dialog.transient(self.win)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x")
        languages = {"系统默认": "auto", "简体中文": "zh-Hans", "英语": "en", "日语": "ja"}
        language = ttk.Combobox(top, values=list(languages), width=12, state="readonly")
        language.current(0)
        language.pack(side="left")
        status = ttk.Label(top, style="Sub.TLabel")
        status.pack(side="left", padx=10)
        output = tk.Text(body, wrap="word", font=("Microsoft YaHei UI", 11), padx=12, pady=10,
                         relief="flat", bg="#f3f7fc", undo=True)
        output.pack(fill="both", expand=True, pady=12)
        results = queue.SimpleQueue()

        def copy():
            dialog.clipboard_clear()
            dialog.clipboard_append(output.get("1.0", "end-1c"))
            status.configure(text="已复制全部文字")

        def poll():
            if not dialog.winfo_exists():
                return
            if results.empty():
                dialog.after(80, poll)
                return
            text, error = results.get()
            language.configure(state="readonly")
            retry.configure(state="normal")
            if text:
                output.delete("1.0", "end")
                output.insert("1.0", text)
            status.configure(text=error or (f"已识别 {len(text)} 字" if text else "未识别到文字，请裁剪后重试"))

        def start():
            lang, image = languages[language.get()], self.image.copy()
            language.configure(state="disabled")
            retry.configure(state="disabled")
            status.configure(text="正在本机识别…")
            def work():
                try:
                    results.put((recognize(image, lang), ""))
                except ValueError as exc:
                    results.put(("", str(exc)))
                except Exception:
                    results.put(("", "识别失败，请检查系统组件后重试"))
            threading.Thread(target=work, daemon=True).start()
            poll()

        retry = self.app.make_button(body, "重新识别", start)
        retry.pack(side="left")
        self.app.make_button(body, "复制全部", copy, style="Primary.TButton").pack(side="right")
        language.bind("<<ComboboxSelected>>", lambda _: start())
        self.app.position_device(dialog, None, 540, 450, owner=self.win)
        start()

    def copy(self):
        self.status.configure(text="已复制到剪贴板" if put_clipboard(self.win, dib(self.image)) else "剪贴板忙，请重试")

    def save(self):
        import cv2
        path = filedialog.asksaveasfilename(parent=self.win, title="另存编辑后的截图",
                    initialfile=Path(self.name).stem+"_编辑.png", defaultextension=".png",
                    filetypes=[("PNG 图片", "*.png")], confirmoverwrite=True)
        if path:
            if not path.lower().endswith(".png"):
                messagebox.showwarning("保存图片", "请使用 .png 扩展名", parent=self.win)
                return
            try:
                self.app.save_media(Path(path), cv2.imencode(".png", self.image)[1].tobytes())
                self.status.configure(text="已保存编辑后的截图")
            except OSError as exc:
                messagebox.showerror("保存失败", str(exc), parent=self.win)
