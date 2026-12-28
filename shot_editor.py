"""Local PNG editing. Coordinates and exported edits use original image pixels."""
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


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
        app.center_window(win, 760, 700)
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
