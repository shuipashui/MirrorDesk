"""Local PNG editing. Coordinates and exported edits use original image pixels."""
import ctypes as ct
from ctypes import wintypes as wt
import os
import io
import math
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from mirrordesk.desktop import BLUE, FONT, INK, SLATE, WHITE
from mirrordesk.symbols import icon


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
    import subprocess
    if language not in ("auto", "zh-Hans", "en", "ja"):
        raise ValueError("无效的识别语言")
    if max(image.size) > 4096:
        image = image.copy()
        image.thumbnail((4096, 4096))
    png = encode(image)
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
    if first.size != second.size:
        return None
    w, h = first.size
    mask = ImageChops.difference(first, second).convert("L").point(lambda p: 255 if p > 15 else 0)
    # Group nearby changes on a small grid. Refine each candidate using the
    # full-resolution mask so the crop stays aligned with the actual video.
    cols, rows = min(w, 80), min(h, 140)
    grid = mask.resize((cols, rows), Image.Resampling.BOX).point(lambda p: 255 if p else 0)
    grid = grid.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    active = {(i % cols, i // cols) for i, value in enumerate(grid.tobytes()) if value}
    best, area = None, 0
    while active:
        stack = [active.pop()]
        left = right = stack[0][0]
        top = bottom = stack[0][1]
        while stack:
            x, y = stack.pop()
            left, right = min(left, x), max(right, x)
            top, bottom = min(top, y), max(bottom, y)
            for neighbor in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if neighbor in active:
                    active.remove(neighbor)
                    stack.append(neighbor)
        x0, y0 = left*w//cols, top*h//rows
        box = (x0, y0, math.ceil((right+1)*w/cols), math.ceil((bottom+1)*h/rows))
        region = mask.crop(box)
        bounds = region.getbbox()
        if not bounds:
            continue
        x, y, r, b = bounds
        width, height = r-x, b-y
        if width < w*.38 or height < h*.10 or width*height < max(area, w*h*.08):
            continue
        if region.histogram()[255] < .05*width*height:
            continue
        area = width*height
        best = (0 if width > .87*w else x0+x, y0+y, w if width > .87*w else x0+r, y0+b)
    return best


def decode(data):
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            return image.convert("RGB")
    except OSError as exc:
        raise ValueError("无法读取截图") from exc


def encode(image, fmt="PNG"):
    stream = io.BytesIO()
    image.save(stream, format=fmt)
    return stream.getvalue()


def dib(image):
    return encode(image, "BMP")[14:]  # CF_DIB starts at BITMAPINFOHEADER.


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
    draw = ImageDraw.Draw(image)
    tool, points, color, width = operation
    a, b = points[0], points[-1]
    left, right = sorted((a[0], b[0]))
    top, bottom = sorted((a[1], b[1]))
    if tool == "画笔":
        draw.line(points, fill=color, width=width, joint="curve")
    elif tool == "箭头":
        angle = math.atan2(b[1]-a[1], b[0]-a[0])
        length = min(math.dist(a, b)*.45, width*5)
        wings = [(round(b[0]-length*math.cos(t)), round(b[1]-length*math.sin(t)))
                 for t in (angle-.65, angle+.65)]
        draw.line((a, b), fill=color, width=width)
        draw.line((wings[0], b, wings[1]), fill=color, width=width, joint="curve")
    elif tool == "方框":
        draw.rectangle((left, top, right, bottom), outline=color, width=width)
    elif right > left and bottom > top:
        area = image.crop((left, top, right+1, bottom+1))
        if tool == "裁剪":
            return area
        if tool == "马赛克":
            block = max(12, width*4)
            small = area.resize((max(1, area.width//block), max(1, area.height//block)), Image.Resampling.BOX)
            image.paste(small.resize(area.size, Image.Resampling.NEAREST), (left, top))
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
        self.weight = tk.IntVar(win, 3)
        self.future = []
        self.zoom = 1
        self.center = (.5, .5)
        self.pan = None
        win.configure(bg=WHITE)
        bar = ttk.Frame(win, padding=(p(12), p(9)))
        bar.pack(fill="x")
        tools = [("裁剪", "crop"), ("画笔", "pencil"), ("箭头", "arrow"),
                 ("方框", "box"), ("马赛克", "mosaic")]
        for i, (name, glyph) in enumerate(tools, 1):
            images = (icon(app, glyph, p(18), SLATE),
                      "selected", icon(app, glyph, p(18), BLUE, "#dce9ff"))
            ttk.Radiobutton(bar, text=" " + name, variable=self.tool, value=name, image=images,
                            compound="left", style="Edit.TRadiobutton", cursor="hand2").pack(
                                side="left", padx=p(1))
            win.bind(str(i), lambda _, tool=name: self.tool.set(tool))

        def history_button(label, glyph, fn, shortcut):
            button = app.make_button(bar, " " + label, fn, shortcut, style="Link.TButton")
            button.configure(compound="left", padding=(p(6), p(6)),
                             image=(icon(app, glyph, p(17)), "disabled",
                                    icon(app, glyph, p(17), "#92a1b6", "#f1f4f8")))
            button.pack(side="right", padx=p(2))
            return button

        self.redo_btn = history_button("重做", "redo", self.redo, "Ctrl+Y")
        self.undo_btn = history_button("撤销", "undo", self.undo, "Ctrl+Z")
        footer = ttk.Frame(win, padding=(p(14), p(11)))
        footer.pack(side="bottom", fill="x")
        for text, fn, style, tip in [("另存为", self.save, "Primary", "Ctrl+S"),
                                     ("复制图片", self.copy, "Soft", "Ctrl+C"),
                                     ("文字识别 OCR", self.ocr, "Link", "在本机识别当前图片中的文字")]:
            app.make_button(footer, text, fn, tip, style=style+".TButton").pack(side="right", padx=p(3))
        self.options = ttk.Frame(footer)
        self.options.pack(side="left", fill="x", expand=True)
        self.build_options()
        strip = tk.Frame(win, bg="#273548", padx=p(14), pady=p(4))
        strip.pack(side="bottom", fill="x")
        self.size = tk.Label(strip, bg="#273548", fg="#e0e9f6", font=(FONT, 9))
        self.size.pack(side="left")
        self.status = tk.Label(strip, bg="#273548", fg="#c2d1e6", font=(FONT, 9), anchor="w")
        for text, fn in [("适应窗口", self.fit), ("＋", lambda: self.magnify(1.25)),
                         ("", None), ("－", lambda: self.magnify(.8))]:
            if fn:
                tk.Button(strip, text=text, command=fn, bd=0, padx=p(7), pady=p(3), cursor="hand2",
                          bg="#273548", fg=WHITE, activebackground="#405674",
                          activeforeground=WHITE, font=(FONT, 9)).pack(side="right")
            else:
                self.percent = tk.Label(strip, bg="#273548", fg=WHITE, width=7, font=(FONT, 9))
                self.percent.pack(side="right")
        self.status.pack(side="left", fill="x", expand=True, padx=p(16))
        self.canvas = tk.Canvas(win, bg="#192433", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<Button-1>", self.start)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.end)
        self.canvas.bind("<MouseWheel>", lambda e: self.magnify(1.25 if e.delta > 0 else .8, e))
        self.canvas.bind("<Button-3>", self.start_pan)
        self.canvas.bind("<B3-Motion>", self.move_pan)
        self.canvas.bind("<ButtonRelease-3>", self.end_pan)
        tool_listener = self.tool.trace_add("write", self.select_tool)
        win.bind("<Destroy>", lambda e: self.tool.trace_remove("write", tool_listener)
                 if e.widget is win else None, add=True)
        self.select_tool()
        for key, fn in [("z", self.undo), ("y", self.redo), ("s", self.save), ("c", self.copy), ("0", self.fit)]:
            win.bind("<Control-" + key + ">", lambda _, f=fn: f())
        win.bind("<Escape>", self.cancel)
        _, _, maxw, maxh = app.dialog_limits(win)
        win.minsize(min(maxw, max(p(650), bar.winfo_reqwidth())), min(maxh, p(330)))
        app.position_device(win, getattr(app, "last_capture_serial", app.option_serial), 820, 720)
        win.lift()
        win.focus_force()

    def build_options(self):
        p = self.app.px
        self.hint = ttk.Label(self.options, style="Sub.TLabel")
        self.palette = ttk.Frame(self.options)
        for color in ("#eb384b", "#ffae12", "#13ae83", "#2162da", "#142233", "#ffffff"):
            marker = tk.Canvas(self.palette, width=p(26), height=p(28), highlightthickness=0,
                               bg=WHITE, cursor="hand2", takefocus=True)
            marker.pack(side="left", padx=p(1))
            marker.create_oval(p(4), p(5), p(22), p(23), fill=color,
                               outline="#9baec4" if color == WHITE else color)
            marker.create_oval(p(1), p(2), p(25), p(26), outline=BLUE, width=p(2), tags="ring")
            for event in ("<Button-1>", "<space>", "<Return>"):
                marker.bind(event, lambda _, value=color: self.color.set(value))
            marker.bind("<FocusIn>", lambda e: e.widget.configure(bg="#e2edff"))
            marker.bind("<FocusOut>", lambda e: e.widget.configure(bg=WHITE))
            marker.shade = color

        def highlight(*_):
            for marker in self.palette.winfo_children():
                marker.itemconfigure("ring", state="normal" if marker.shade == self.color.get() else "hidden")

        listener = self.color.trace_add("write", highlight)
        self.palette.bind("<Destroy>", lambda _: self.color.trace_remove("write", listener))
        highlight()
        self.weights = ttk.Frame(self.options)
        for value, text in [(1, "细"), (3, "中"), (6, "粗")]:
            ttk.Radiobutton(self.weights, variable=self.weight, value=value, text=text, cursor="hand2",
                            style="Weight.TRadiobutton").pack(side="left", padx=1)

    def select_tool(self, *_):
        self.cancel()
        for widget in self.options.winfo_children():
            widget.pack_forget()
        tool = self.tool.get()
        if tool == "裁剪":
            self.hint.configure(text="拖动框选，松开裁剪  ·  Esc 取消框选")
            self.hint.pack(side="left")
        else:
            if tool == "马赛克":
                self.hint.configure(text="马赛克颗粒")
                self.hint.pack(side="left")
            else:
                self.palette.pack(side="left")
            self.weights.pack(side="left", padx=self.app.px(10))

    def cancel(self, event=None):
        self.points = []
        self.canvas.delete("drag")
        self.status.configure(text="滚轮缩放  ·  右键拖动画布")

    def fit(self):
        self.zoom, self.center = 1, (.5, .5)
        self.draw()

    def magnify(self, factor, event=None):
        if self.points or self.pan:
            return
        zoom = min(12, max(1, self.zoom * factor))
        if event:
            dx = event.x - self.canvas.winfo_width()/2
            dy = event.y - self.canvas.winfo_height()/2
            self.center = ((event.x-self.x-dx*self.zoom/zoom)/self.dw,
                           (event.y-self.y-dy*self.zoom/zoom)/self.dh)
        self.zoom = zoom
        self.draw()

    def start_pan(self, event):
        if not self.points:
            self.pan = event.x, event.y, self.center
            self.canvas.configure(cursor="fleur")

    def move_pan(self, event):
        if self.pan:
            x, y, (cx, cy) = self.pan
            self.center = cx+(x-event.x)/self.dw, cy+(y-event.y)/self.dh
            self.draw()

    def end_pan(self, event):
        self.pan = None
        self.canvas.configure(cursor="crosshair")

    def draw(self, event=None):
        if self.points:
            self.cancel()
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        iw, ih = self.image.size
        gap = self.app.px(12)
        self.scale = min(max(1, w-2*gap)/iw, max(1, h-2*gap)/ih) * self.zoom
        self.dw, self.dh = max(1, round(iw*self.scale)), max(1, round(ih*self.scale))

        # Resize only the visible source region, even on very tall phone screenshots.
        def axis(view, length, center, pixels):
            offset = ((view-length)//2 if length <= view else
                      min(0, max(view-length, round(view/2-center*length))))
            first = max(0, int(-offset*pixels/length))
            last = min(pixels, int((view-offset)*pixels/length)+1)
            return offset, first, last

        self.x, x1, x2 = axis(w, self.dw, self.center[0], iw)
        self.y, y1, y2 = axis(h, self.dh, self.center[1], ih)
        self.center = ((w/2-self.x)/self.dw, (h/2-self.y)/self.dh)
        dw, dh = max(1, round((x2-x1)*self.dw/iw)), max(1, round((y2-y1)*self.dh/ih))
        scaled = self.image.resize((dw, dh), Image.Resampling.BILINEAR, box=(x1, y1, x2, y2),
                                   reducing_gap=2.0)
        ppm = encode(scaled, "PPM")
        self.preview = tk.PhotoImage(master=c, data=ppm, format="PPM")
        c.delete("all")
        c.create_image(self.x+round(x1*self.dw/iw), self.y+round(y1*self.dh/ih),
                       anchor="nw", image=self.preview)
        self.size.configure(text=f"{iw} × {ih} px")
        self.percent.configure(text=f"{self.scale:.0%}")
        self.undo_btn.configure(state="normal" if self.ops else "disabled")
        self.redo_btn.configure(state="normal" if self.future else "disabled")

    def point(self, event):
        w, h = self.image.size
        return (min(w-1, max(0, int((event.x-self.x)*w/self.dw))),
                min(h-1, max(0, int((event.y-self.y)*h/self.dh))))

    def start(self, event):
        if not self.pan and self.x <= event.x < self.x+self.dw and self.y <= event.y < self.y+self.dh:
            self.cancel()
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
        width = self.app.px(self.weight.get())
        if tool in ("画笔", "箭头"):
            c.create_line(*coords, fill=self.color.get(), width=width, tags="drag",
                          arrow="last" if tool == "箭头" else "none", capstyle="round")
        elif tool == "方框":
            c.create_rectangle(*coords, outline=self.color.get(), width=width, tags="drag")
        else:
            label = f"{abs(a[0]-point[0])+1} × {abs(a[1]-point[1])+1} px"
            self.status.configure(text=f"{tool}选区   {label}   ·   Esc 取消")
            c.create_rectangle(*coords, outline=INK, width=self.app.px(2), tags="drag")
            c.create_rectangle(*coords, outline=WHITE, width=self.app.px(2), dash=(6, 5), tags="drag")

    def end(self, event):
        if not self.points:
            return
        self.points.append(self.point(event))
        pts, self.points = self.points, []
        tool = self.tool.get()
        self.cancel()
        if len(set(pts)) < 2 or (tool in ("裁剪", "马赛克") and
                                (pts[0][0] == pts[-1][0] or pts[0][1] == pts[-1][1])):
            return
        op = (tool, pts, self.color.get(),
              max(1, round(self.app.px(self.weight.get())/self.scale)))
        self.future.clear()
        self.ops.append(op)
        self.image = apply_edit(self.image, op)
        self.refresh_edit(tool)

    def refresh_edit(self, tool):
        if tool == "裁剪":
            self.fit()
        else:
            self.draw()

    def undo(self):
        self.cancel()
        if self.ops:
            self.future.append(self.ops.pop())
            self.image = decode(self.source)
            for op in self.ops:
                self.image = apply_edit(self.image, op)
            self.refresh_edit(self.future[-1][0])
            self.status.configure(text="已撤销 · Ctrl+Y 重做")

    def redo(self):
        self.cancel()
        if self.future:
            op = self.future.pop()
            self.ops.append(op)
            self.image = apply_edit(self.image, op)
            self.refresh_edit(op[0])
            self.status.configure(text="已重做")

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
        path = filedialog.asksaveasfilename(parent=self.win, title="另存编辑后的截图",
                    initialfile=Path(self.name).stem+"_编辑.png", defaultextension=".png",
                    filetypes=[("PNG 图片", "*.png")], confirmoverwrite=True)
        if path:
            if not path.lower().endswith(".png"):
                messagebox.showwarning("保存图片", "请使用 .png 扩展名", parent=self.win)
                return
            try:
                self.app.save_media(Path(path), encode(self.image))
                self.status.configure(text="已保存编辑后的截图")
            except OSError as exc:
                messagebox.showerror("保存失败", str(exc), parent=self.win)
