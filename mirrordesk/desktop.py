"""MirrorDesk's device list and projection controls."""
import math
import tkinter as tk
from tkinter import ttk

from mirrordesk.paths import TOOLS_ROOT
from mirrordesk.symbols import icon
from mirrordesk.sidebar import Sidebars
from mirrordesk import app_projection
from mirrordesk import phone_camera
from mirrordesk import desktop_share
from mirrordesk import usb_handoff
from mirrordesk import file_ops


INK = "#13243d"
SLATE = "#546881"
BLUE = "#2459de"
LINE = "#dce5ef"
SOFT = "#f3f7fc"
WHITE = "#ffffff"
FONT = "Microsoft YaHei UI"
STATES = {"device": "已连接", "unauthorized": "待授权", "offline": "离线"}
PRESETS = ("流畅  720p", "低延迟 60帧", "均衡  1080p", "清晰  原画", "自动")
AUDIO_MODES = {"auto": "自动", "raw": "PCM 兼容", "winmm": "Windows 兼容",
               "playback": "应用播放 13+", "aac": "AAC"}
KEYBOARD_MODES = {
    "phone": "手机输入法选字",
    "pc": "电脑输入法选字",
    "keys": "普通按键（游戏）",
}
QUICK_DEFAULTS = (("apps", "files", "install", "info"), ("back", "home", "tasks", "media"))
QUICK_LIMIT = 5


def quick_layout(saved, actions):
    """Read two ordered rows without accepting duplicate or unknown actions."""
    if not isinstance(saved, list) or len(saved) != 2 or not all(isinstance(row, list) for row in saved):
        return [list(row) for row in QUICK_DEFAULTS]
    rows, seen = [[], []], set()
    for row, items in zip(rows, saved):
        for item in items:
            if isinstance(item, str) and item in actions and item not in seen:
                row.append(item)
                seen.add(item)
                if len(row) == QUICK_LIMIT:
                    break
    return rows if seen else [list(row) for row in QUICK_DEFAULTS]


def switch_icon(parent, enabled):
    """Blend both curved edges with subpixel coverage at the current Tk DPI."""
    radius = max(10, round(parent.winfo_fpixels("7.5p")))
    width, height = 4 * radius - 2, 2 * radius
    image = tk.PhotoImage(master=parent, width=width, height=height)
    center = width - radius if enabled else radius
    ink = (36, 89, 222) if enabled else (118, 136, 161)
    inset = radius * 0.22
    rows = []
    for y in range(height):
        dy = y + 0.5 - radius
        row = []
        for x in range(width):
            dx = x + 0.5
            edge = math.hypot(max(radius - dx, dx - width + radius, 0), dy)
            thumb = math.hypot(dx - center, dy)
            coverage = max(0, min(1, radius + 0.5 - edge, thumb - radius + inset + 0.5))
            rgb = tuple(round(255 + (c - 255) * coverage) for c in ink)
            row.append("#%02x%02x%02x" % rgb)
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    return image


class Switch(ttk.Checkbutton):
    """Keep native keyboard handling and expose the state in words as well as color."""
    def __init__(self, parent, text, variable, command=None):
        self.variable = variable
        self.caption = text
        self.icons = (switch_icon(parent, False), switch_icon(parent, True))
        super().__init__(parent, variable=variable, command=command, style="Switch.TCheckbutton",
                         takefocus=True, cursor="hand2", compound="left")
        self.trace_id = variable.trace_add("write", self.sync)
        self.sync()

    def sync(self, *_):
        enabled = self.variable.get()
        state = "开" if enabled else "关"
        self.configure(text=f" {self.caption} · {state}", image=self.icons[enabled])

    def destroy(self):
        self.variable.trace_remove("write", self.trace_id)
        super().destroy()


class Desktop:
    def px(self, value):
        return round(value * self.density)

    def build_style(self):
        p = self.px
        s = ttk.Style(self)
        s.theme_use("clam")
        for widget in ("Label", "Button", "Radiobutton", "Listbox"):
            self.option_add(f"*{widget}.font", (FONT, 10))
        s.configure(".", font=(FONT, 10), foreground=INK, background=WHITE)
        s.configure("Card.TFrame", background=WHITE)
        for name, color, size, weight in [
                ("Title", INK, 16, "bold"), ("Section", INK, 11, "bold"),
                ("Sub", SLATE, 10, "normal")]:
            s.configure(name + ".TLabel", foreground=color, font=(FONT, size, weight))
        s.layout("Switch.TCheckbutton", [
            ("Checkbutton.padding", {"children": [
                ("Checkbutton.focus", {"children": [("Checkbutton.label", {"sticky": "w"})]})
            ]})
        ])
        s.configure("Switch.TCheckbutton", padding=(p(2), p(4)), background=WHITE)
        s.map("Switch.TCheckbutton", background=[("active", WHITE)],
              foreground=[("selected", BLUE), ("!selected", SLATE)])
        s.configure("TButton", padding=(p(10), p(7)), width=-1, relief="flat", borderwidth=p(1))
        for name, bg, fg, hover, border in [
                ("TButton", WHITE, INK, SOFT, LINE),
                ("Tool.TButton", SOFT, INK, "#dbe8ff", SOFT),
                ("Primary.TButton", BLUE, WHITE, "#1948bd", BLUE),
                ("Stop.TButton", "#c53646", WHITE, "#a12c3d", "#c53646"),
                ("Link.TButton", WHITE, BLUE, "#eef4ff", WHITE),
                ("Soft.TButton", "#ebf2ff", BLUE, "#dbe8ff", "#ebf2ff")]:
            s.configure(name, background=bg, foreground=fg, lightcolor=bg, darkcolor=bg, bordercolor=border)
            s.map(name, background=[("disabled", "#f1f4f8"), ("active", hover)],
                  foreground=[("disabled", "#8392a6")],
                  bordercolor=[("disabled", LINE), ("active", hover)],
                  lightcolor=[("disabled", "#f1f4f8"), ("active", hover)],
                  darkcolor=[("disabled", "#f1f4f8"), ("active", hover)])
        s.configure("Treeview", rowheight=p(44), background=WHITE, fieldbackground=WHITE,
                    bordercolor=LINE, lightcolor=WHITE, darkcolor=WHITE,
                    borderwidth=0, relief="flat", font=(FONT, 10))
        s.map("Treeview", background=[("selected", "#e6efff")], foreground=[("selected", BLUE)])
        s.configure("Treeview.Heading", background=SOFT, foreground=SLATE, relief="flat",
                    padding=(p(2), p(6)), font=(FONT, 9))
        s.configure("TCombobox", padding=6)
        s.configure("TEntry", padding=5)
        s.configure("Compact.Tool.TButton", font=(FONT, 9))
        for name, bg, fg, edge, hover in [
                ("Clear.TButton", WHITE, "#536375", "#d7dee5", "#eef2f6"),
                ("Paste.TButton", "#e3ebf4", "#294768", "#d2deeb", "#d3e2f2")]:
            s.configure(name, background=bg, foreground=fg, lightcolor=bg, darkcolor=bg,
                        bordercolor=edge, font=(FONT, 9), padding=(p(9), p(5)))
            s.map(name, background=[("disabled", "#f5f6f8"), ("active", hover)],
                  foreground=[("disabled", "#939daa"), ("!disabled", fg)],
                  bordercolor=[("disabled", "#e7eaee"), ("active", edge)],
                  lightcolor=[("disabled", "#f5f6f8"), ("active", hover)],
                  darkcolor=[("disabled", "#f5f6f8"), ("active", hover)])

        # Text and icon choices retain native radio-button focus and key handling.
        for name, paper, pad in [("Nav", SOFT, (12, 11)), ("Edit", WHITE, (9, 8)),
                                 ("Weight", SOFT, (8, 5))]:
            style = name + ".TRadiobutton"
            s.layout(style, [("Radiobutton.padding", {"children": [
                ("Radiobutton.focus", {"children": [("Radiobutton.label", {"sticky": "w"})]})
            ]})])
            s.configure(style, background=paper, foreground=SLATE, padding=tuple(map(p, pad)))
            s.map(style, background=[("selected", "#dce9ff"), ("active", "#edf3ff")],
                  foreground=[("selected", "#174bc7"), ("active", BLUE)])

    def build_ui(self):
        p = self.px
        self.configure(bg=SOFT)
        self.sidebar_enabled = tk.BooleanVar(value=True)
        self.sidebar = Sidebars(self)
        self.usb_watch = tk.BooleanVar(value=True)
        self.audio = tk.BooleanVar(value=False)
        self.screen_off = tk.BooleanVar()
        self.fullscreen = tk.BooleanVar()
        self.preset = tk.StringVar(value=PRESETS[-1])
        self.control_mode = tk.StringVar(value="HID 兼容模式" if self.config_data.get("hid_mouse") is True
                                         else "系统 API（默认）")
        mode = self.config_data.get("direct_keyboard")
        self.keyboard_mode = tk.StringVar(value=mode if isinstance(mode, str) and mode in KEYBOARD_MODES else "phone")
        self.busy = set()
        self.dialogs = {}
        self.adb_ok = None

        header = tk.Frame(self, bg=WHITE, padx=p(23), pady=p(12))
        header.pack(fill="x")
        logo = tk.Canvas(header, bg=WHITE, width=p(38), height=p(34), highlightthickness=0)
        logo.pack(side="left")
        logo.create_rectangle(8, 4, 35, 24, outline=BLUE, width=3)
        logo.create_line(17, 30, 26, 30, fill=BLUE, width=3)
        logo.create_rectangle(1, 10, 15, 32, fill=WHITE, outline=WHITE, width=4)
        logo.create_rectangle(2, 11, 14, 31, fill=BLUE, outline=BLUE)
        logo.create_line(6, 28, 10, 28, fill=WHITE, width=2)
        logo.scale("all", 0, 0, self.density, self.density)
        for item in logo.find_all():
            logo.itemconfigure(item, width=p(float(logo.itemcget(item, "width"))))
        tk.Label(header, text="MirrorDesk", bg=WHITE, fg=INK,
                 font=("Segoe UI", 17, "bold")).pack(side="left", padx=p(9))
        for caption, fn in [("设置", self.open_settings), ("工具箱", self.open_utilities_panel)]:
            self.make_button(header, caption, fn).pack(side="right", padx=(p(9), p(0)))
        self.make_button(header, "切换到网页版", lambda: usb_handoff.confirm_switch(self),
                         "退出桌面投屏，释放 USB 并打开网页版", style="Link.TButton").pack(side="right")
        self.stop_all = self.make_button(header, "停止全部", self.stop_all_sessions)
        tk.Frame(self, height=1, bg=LINE).pack(fill="x")

        footer = tk.Frame(self, bg=SOFT, padx=p(18), pady=p(7))
        footer.pack(side="bottom", fill="x")
        self.tool_status = tk.Label(footer, text="正在检测 ADB", bg=SOFT, fg=SLATE, font=(FONT, 9))
        self.tool_status.pack(side="left")
        tk.Button(footer, text="运行日志  ›", fg=BLUE, bg=SOFT, activebackground=SOFT,
                  command=self.show_log, relief="flat", cursor="hand2", bd=0).pack(side="right")
        self.status = tk.Label(footer, text="", bg=SOFT, fg=SLATE, anchor="w", width=1,
                               font=(FONT, 9))
        self.status.pack(side="left", fill="x", expand=True, padx=p(12))
        self.rec_badge = tk.Label(footer, bg="#fee9eb", fg="#ac2545", font=(FONT, 9, "bold"), padx=p(7))
        self.cancel_retry = tk.Button(footer, command=self.cancel_retries, bg=SOFT, fg=BLUE, relief="flat",
                                     cursor="hand2", bd=0)
        self.edit_shot_button = tk.Button(footer, text="编辑截图", fg=BLUE, bg=SOFT,
                  command=self.edit_last_screenshot, relief="flat", cursor="hand2", bd=0)
        self.log_window = tk.Toplevel(self)
        self.log_window.withdraw()
        self.log_window.title("运行日志 · MirrorDesk")
        self.log_window.protocol("WM_DELETE_WINDOW", self.log_window.withdraw)
        self.log_window.bind("<Escape>", lambda _: self.log_window.withdraw())
        self.make_button(self.log_window, "清空日志", self.clear_log).pack(anchor="e", padx=p(12), pady=p(8))
        self.log_box = tk.Text(self.log_window, bg="#142137", fg="#d8e8ff", relief="flat",
                               font=("Consolas", 10), state="disabled", padx=p(14), pady=p(12), wrap="word")
        scroll = ttk.Scrollbar(self.log_window, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_box.pack(fill="both", expand=True)

        body = tk.Frame(self, bg=SOFT)
        body.pack(fill="both", expand=True, padx=p(18), pady=(p(17), p(0)))
        body.columnconfigure(0, weight=1, minsize=p(265))
        body.columnconfigure(1, weight=3, minsize=p(475))
        body.rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=WHITE, padx=p(16), pady=p(15), highlightbackground=LINE, highlightthickness=1)
        left.grid(row=0, column=0, sticky="nsew", padx=(p(0), p(13)))
        right = tk.Frame(body, bg=WHITE, padx=p(21), pady=p(17), highlightbackground=LINE, highlightthickness=1)
        right.grid(row=0, column=1, sticky="nsew")
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(p(0), p(12)))
        self.list_title = ttk.Label(bar, text="我的设备", style="Section.TLabel")
        self.list_title.pack(side="left")
        self.make_button(bar, "刷新", self.refresh_devices, "重新检测设备", "refresh",
                         "Link.TButton").pack(side="right")
        self.make_button(left, "无线连接", self.open_wireless, style="Soft.TButton").pack(side="bottom", fill="x")
        Switch(left, "自动检测设备", self.usb_watch,
               self.usb_watch_changed).pack(side="bottom", anchor="w", pady=(p(12), p(14)))
        self.network_hint = tk.Label(left, bg=SOFT, fg=SLATE, padx=p(11), pady=p(10), wraplength=p(200),
                                     justify="left", anchor="w", font=(FONT, 9))
        self.network_hint.pack(side="bottom", fill="x")
        left.bind("<Configure>", lambda e: self.network_hint.configure(wraplength=max(p(165), e.width-p(60))))
        listing = ttk.Frame(left)
        listing.pack(fill="both", expand=True, pady=(p(0), p(10)))
        self.tree = ttk.Treeview(listing, columns=("device", "link", "state", "more"), show="headings",
                                 height=3, selectmode="browse")
        for key, label, width in [("device", "设备 · 右键", 72), ("link", "连接", 46), ("state", "状态", 69),
                                  ("more", "", 40)]:
            self.tree.heading(key, text=label)
            self.tree.column(key, width=p(width), minwidth=p(width), stretch=key == "device", anchor="center")
        self.tree.bind("<Configure>", self.fit_device_names)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.update_selection())
        self.tree.bind("<Motion>", self.device_hover)
        self.tree.bind("<Button-1>", self.device_click)
        self.tree.bind("<Button-3>", lambda e: self.projection_menu(self.tree.identify_row(e.y), e))
        self.tree.bind("<Double-1>", lambda e: self.device_click(e, double=True))
        self.tree.bind("<Shift-F10>", lambda _: self.device_menu(self.tree.focus()))
        self.tree.bind("<Return>", lambda _: self.activate_device())
        self.tree.pack(fill="both", expand=True)
        self.tree_scroll = ttk.Scrollbar(listing, command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.sync_scroll)
        self.no_devices = tk.Label(listing, text="正在查找设备…", fg=SLATE, bg=WHITE)
        self.no_devices.place(relx=.5, rely=.52, anchor="center")

        controls = ttk.Frame(right)
        controls.pack(side="bottom", fill="x")
        actions = ttk.Frame(controls)
        actions.pack(side="bottom", fill="x", pady=(p(17), p(0)))
        self.main_action = self.make_button(actions, "开始投屏", self.toggle_mirror, style="Primary.TButton")
        self.main_action.pack(side="left", fill="x", expand=True, ipady=p(4))
        self.capture_action = self.make_button(actions, "截图", self.capture_screenshot, action_key="screenshot")
        self.capture_action.bind("<Button-3>", lambda _: self.capture_screenshot())
        self.capture_action.pack(side="left", padx=p(10), ipady=p(4), ipadx=p(9))
        self.record_action = self.make_button(actions, "录制", self.toggle_recording)
        self.record_action.pack(side="left", ipady=p(4), ipadx=p(9))
        tk.Frame(controls, bg=LINE, height=1).pack(fill="x", pady=(p(0), p(14)))
        quality = ttk.Frame(controls)
        quality.pack(fill="x")
        ttk.Label(quality, text="投屏画质", style="Section.TLabel").pack(side="left")
        self.audio_choice = ttk.Combobox(quality, state="readonly", width=14, values=list(AUDIO_MODES.values()))
        mode = self.config_data.get("audio_mode", "auto")
        self.audio_choice.set(AUDIO_MODES.get(mode, "自动") if isinstance(mode, str) else "自动")
        self.audio_choice.pack(side="right")
        self.audio_choice.bind("<<ComboboxSelected>>", self.choose_audio)
        ttk.Label(quality, text="声音模式").pack(side="right", padx=p(6))
        self.quality_note = ttk.Label(quality, style="Sub.TLabel")
        self.quality_note.pack(side="right")
        segment = ttk.Frame(controls)
        segment.pack(fill="x", pady=(p(10), p(12)))
        for i, caption in enumerate(PRESETS):
            segment.columnconfigure(i, weight=1, uniform="quality")
            tk.Radiobutton(segment, text=caption, value=caption, variable=self.preset, command=self.apply_quality,
                           indicatoron=False, relief="flat", offrelief="flat", bd=0, pady=p(9),
                           fg=INK, bg=SOFT, selectcolor="#cbdfff", activebackground="#e1ebff",
                           cursor="hand2").grid(row=0, column=i, sticky="ew", padx=(0 if not i else p(4), 0))
        toggles = ttk.Frame(controls)
        toggles.pack(fill="x")
        self.projection_switches = []
        for i, (text, variable, callback) in enumerate([
                ("转发声音", self.audio, self.audio_changed),
                ("手机息屏", self.screen_off, self.screen_changed),
                ("投屏全屏", self.fullscreen, self.fullscreen_changed)]):
            toggles.columnconfigure(i, weight=1, uniform="options")
            switch = Switch(toggles, text, variable, callback)
            switch.grid(row=0, column=i, sticky="w")
            if i == 0:
                switch.bind("<Button-3>", lambda _: self.audio_choice.event_generate("<Down>"))
            if i == 1:
                switch.bind("<Button-3>", lambda _: self.wake_selected())
            self.projection_switches.append(switch)
        self.summary = ttk.Frame(right)
        self.summary.pack(fill="both", expand=True, pady=(0, p(14)))
        self.summary.columnconfigure(0, weight=1)
        self.summary.rowconfigure(1, weight=0)
        self.summary.rowconfigure(2, weight=1)
        info = ttk.Frame(self.summary)
        info.grid(row=0, column=0, sticky="ew")
        ttk.Label(info, image=icon(self, "phone", p(30))).pack(side="left", padx=(0, p(8)))
        self.sidebar_switch = Switch(info, "投屏侧栏", self.sidebar_enabled, self.sidebar.toggle)
        self.sidebar_switch.pack(side="right")
        self.restore_action = self.make_button(info, "回到投屏", self.bring_back_video, style="Link.TButton")
        self.restore_action.configure(padding=(p(7), 0))
        self.device_title = ttk.Label(info, style="Title.TLabel", width=1)
        self.device_title.pack(side="left", fill="x", expand=True)
        self.device_title.bind("<Configure>", self.fit_device_title)
        details = ttk.Frame(self.summary)
        details.grid(row=1, column=0, sticky="new", pady=(p(4), p(14)))
        self.device_details = ttk.Label(details, style="Sub.TLabel", width=1)
        self.device_details.pack(side="left", fill="x", expand=True)
        self.summary.bind("<Configure>", lambda e: self.device_details.configure(wraplength=max(p(300), e.width-4)))
        self.quick_area = ttk.Frame(self.summary)
        self.quick_area.grid(row=2, column=0, sticky="nsew")
        self.quick_area.columnconfigure(0, weight=1)
        self.quick_compact = False
        self.media_playing = None
        self.quick_actions = {
            "apps": ("app_window", "应用投屏", lambda: app_projection.picker(self), None),
            "files": ("folder", "手机文件", self.open_file_browser, "file_browser"),
            "install": ("install", "安装 APK", self.install_apk, "apk_install"),
            "info": ("info", "设备信息", self.load_device_info, "device_info"),
            "back": ("back", "返回", lambda: self.send_keyevent(4), None),
            "home": ("home", "主页", lambda: self.send_keyevent(3), None),
            "tasks": ("tasks", "多任务", lambda: self.send_keyevent(187), None),
            "media": ("play", "媒体播放", None, None),
            "crop": ("crop", "局部投屏", self.open_crop, None),
            "mini": ("mini", "迷你窗", self.toggle_mini, None),
            "camera": ("video_camera", "手机相机", lambda: phone_camera.open_camera(self), None),
            "performance": ("graph", "性能监测", self.open_performance, None),
            "keyboard": ("keyboard", "键盘输入", self.open_keyboard, None),
            "send": ("send", "发送文件", self.send_files, "file_transfer"),
            "photos": ("photos", "图片互传", lambda: self.open_file_browser(images=True), "file_browser"),
            "screenshot": ("camera", "截图编辑", self.capture_screenshot, "screenshot"),
            "batch": ("mosaic", "批量截图", self.batch_screenshot, "screenshot"),
            "shell": ("terminal", "ADB Shell", self.open_shell, None),
            "louder": ("louder", "音量加", lambda: self.send_keyevent(24), None),
            "quieter": ("quieter", "音量减", lambda: self.send_keyevent(25), None),
            "off": ("panel", "手机息屏", lambda: self.set_device_screen(False), None),
            "on": ("phone", "手机亮屏", lambda: self.set_device_screen(True), None),
            "settings": ("tools", "手机设置", lambda: self.phone_action("手机设置"), None),
            "record": ("record", "录制设置", self.open_recording_settings, None),
        }
        self.quick_rows = quick_layout(self.config_data.get("quick_rows"), self.quick_actions)
        self.render_quick()
        compact = None

        def resize(event):
            nonlocal compact
            if event.widget is not self or compact == (event.height < p(578)):
                return
            compact = event.height < p(578)
            header.configure(pady=p(6 if compact else 12))
            right.configure(pady=p(10 if compact else 17))
            actions.pack_configure(pady=(p(8 if compact else 17), 0))
            segment.pack_configure(pady=p(6) if compact else (p(10), p(12)))
            details.grid_configure(pady=(p(3), p(8 if compact else 14)))
            self.quick_compact = compact
            for btn in self.quick_top:
                btn.configure(compound="left" if compact and len(self.quick_rows[0]) < QUICK_LIMIT else "top")
        self.bind("<Configure>", resize, add=True)
        self.setup_pointer_buttons(self)
        self.update_selection()

    def render_quick(self):
        p = self.px
        for widget in self.quick_area.winfo_children():
            widget.destroy()
        self.quick_buttons, self.quick_top, self.media_buttons = [], [], []
        for row, items in enumerate(self.quick_rows):
            self.quick_area.rowconfigure(row, weight=(1 if row else 2) if items else 0)
            if not items:
                continue
            parent = ttk.Frame(self.quick_area)
            gap = p(7) if row and self.quick_rows[0] else 0
            parent.grid(row=row, column=0, sticky="nsew", pady=(gap, 0))
            parent.rowconfigure(0, weight=1)
            dense = len(items) == QUICK_LIMIT
            for col, name in enumerate(items):
                parent.columnconfigure(col, weight=1, uniform="quick")
                if name == "media":
                    widget = self.media_group(parent, dense)
                else:
                    glyph, label, callback, key = self.quick_actions[name]
                    style = "Compact.Tool.TButton" if dense else "Tool.TButton"
                    widget = self.make_button(parent, label, callback, action_key=key, style=style)
                    size = p((16 if dense else 18) if row else (19 if dense else 23))
                    images = (icon(self, glyph, size, SLATE if row else BLUE, SOFT),
                              "disabled", icon(self, glyph, size, "#8392a6", "#f1f4f8"),
                              "active", icon(self, glyph, size, BLUE, "#dbe8ff"))
                    horizontal = row or (self.quick_compact and not dense)
                    widget.configure(image=images, compound="left" if horizontal else "top",
                                     cursor="hand2", padding=(p(1 if dense else 4), p(4)))
                    if not row:
                        self.quick_top.append(widget)
                    self.quick_buttons.append((widget, key))
                widget.grid(row=0, column=col, sticky="nsew", padx=(p(6) if col else 0, 0))
                for button in ([widget] if name != "media" else self.media_buttons):
                    button.bind("<Button-3>", lambda e, r=row, c=col: self.quick_menu(e.widget, r, c))

    def media_group(self, parent, dense):
        p = self.px
        media = ttk.Frame(parent)
        media.rowconfigure(0, weight=1)
        def media_images(symbol, color, center=False):
            size = p((20 if center else 16) if dense else (28 if center else 22))
            regular = icon(self, symbol, size, color, SOFT)
            hover = icon(self, symbol, size, "#1948bd" if center else BLUE, "#dbe8ff")
            disabled = icon(self, symbol, size, "#96a4b7", "#f1f4f8")
            return regular, "disabled", disabled, "active", hover

        self.playback_icons = {
            True: media_images("pause", BLUE, True),
            False: media_images("play", BLUE, True),
            None: media_images("play", "#6a81a3", True),
        }
        for col, (action, images) in enumerate((("上一首", media_images("previous", SLATE)),
                                                ("播放/暂停", self.playback_icons[self.media_playing]),
                                                ("下一首", media_images("next", SLATE)))):
            media.columnconfigure(col, weight=1, uniform="media")
            btn = self.make_button(media, "", lambda name=action: self.phone_action(name), style="Tool.TButton")
            btn.configure(image=images, cursor="hand2", padding=0)
            btn.grid(row=0, column=col, sticky="nsew")
            self.media_buttons.append(btn)
            self.quick_buttons.append((btn, None))
        return media

    def replace_quick(self, row, col, name):
        rows = [items.copy() for items in self.quick_rows]
        target = rows[row]
        if name is None:
            if col >= len(target) or sum(map(len, rows)) == 1:
                return
            target.pop(col)
        else:
            previous = target[col] if col < len(target) else None
            if previous == name:
                return
            for items in rows:
                if name in items:
                    if previous:
                        items[items.index(name)] = previous
                    else:
                        items.remove(name)
                    break
            if previous:
                target[col] = name
            else:
                target.append(name)
        self.save_quick(rows)

    def save_quick(self, rows):
        self.quick_rows = quick_layout(rows, self.quick_actions)
        self.config_data["quick_rows"] = self.quick_rows
        self.save_config()
        self.render_quick()
        self.setup_pointer_buttons(self.quick_area)
        self.update_actions()
        self.schedule_media()
        settings = self.dialogs.get("设置")
        if settings is not None:
            settings.refresh_quick()

    def quick_menu(self, button, row, col):
        owner = button.winfo_toplevel()
        if hasattr(owner, "_quick_menu"):
            owner._quick_menu.destroy()
        owner._quick_menu = menu = tk.Menu(owner, tearoff=False)
        items = self.quick_rows[row]
        current = items[col] if col < len(items) else None
        for title, names in [
                ("投屏与设备", ("apps", "crop", "mini", "camera", "performance", "info")),
                ("文件与应用", ("files", "photos", "send", "install", "shell")),
                ("手机控制", ("back", "home", "tasks", "keyboard", "on", "off", "settings")),
                ("媒体与截图", ("media", "louder", "quieter", "screenshot", "batch", "record"))]:
            group = tk.Menu(menu, tearoff=False)
            menu.add_cascade(label=title, menu=group)
            for name in names:
                glyph, label, _, _ = self.quick_actions[name]
                hint = ""
                if name == current:
                    hint = "已选"
                elif any(name in line for line in self.quick_rows):
                    hint = "交换" if current else "移动"
                group.add_command(label="  " + label, image=icon(self, glyph, self.px(17)), compound="left",
                                  state="disabled" if name == current else "normal",
                                  accelerator=hint,
                                  command=lambda n=name: self.replace_quick(row, col, n))
        if current:
            menu.add_separator()
            if col:
                menu.add_command(label="左移", command=lambda: self.replace_quick(row, col, items[col-1]))
            if col+1 < len(items):
                menu.add_command(label="右移", command=lambda: self.replace_quick(row, col, items[col+1]))
            menu.add_command(label="移除图标", state="normal" if sum(map(len, self.quick_rows)) > 1 else "disabled",
                             command=lambda: self.replace_quick(row, col, None))
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty()+button.winfo_height())
        finally:
            menu.grab_release()

    def quick_settings(self, panel):
        p = self.px
        slots = []
        for row, title in enumerate(("第一排", "第二排")):
            ttk.Label(panel, text=title, style="Sub.TLabel").pack(anchor="w", pady=(0, p(5)))
            strip = ttk.Frame(panel)
            strip.pack(fill="x", pady=(0, p(13)))
            for col in range(QUICK_LIMIT):
                strip.columnconfigure(col, weight=1, uniform="slots")
                button = ttk.Button(strip, cursor="hand2", compound="top", padding=(p(1), p(7)))
                button.configure(command=lambda b=button, r=row, c=col: self.quick_menu(b, r, c))
                button.grid(row=0, column=col, sticky="nsew", padx=(p(5) if col else 0, 0))
                slots.append((row, col, button))

        def refresh():
            for row, col, button in slots:
                items = self.quick_rows[row]
                if col < len(items):
                    glyph, label, _, _ = self.quick_actions[items[col]]
                    button.configure(text=label, image=icon(self, glyph, p(21), BLUE, SOFT),
                                     style="Compact.Tool.TButton")
                else:
                    button.configure(text="添加", image=icon(self, "plus", p(21)), style="TButton")

        panel.winfo_toplevel().refresh_quick = refresh
        refresh()
        ttk.Label(panel, text="点击图标可替换、移动或移除。选择已用功能可交换位置。",
                  style="Sub.TLabel", wraplength=p(360)).pack(anchor="w")
        self.make_button(panel, "恢复默认布局", lambda: self.save_quick([list(row) for row in QUICK_DEFAULTS]),
                         style="Soft.TButton").pack(anchor="w", pady=(p(10), 0))

    def setup_pointer_buttons(self, parent):
        # Keep Tab traversal and keyboard focus rings. A mouse press only needs
        # the pressed state; ttk's normal release binding still invokes the action.
        for widget in parent.winfo_children():
            if isinstance(widget, tk.Toplevel):
                continue
            if isinstance(widget, (ttk.Button, ttk.Checkbutton)):
                widget.bind("<ButtonPress-1>", self.pointer_press, add=True)
            elif isinstance(widget, (tk.Button, tk.Radiobutton)):
                widget.configure(highlightthickness=0)
            else:
                self.setup_pointer_buttons(widget)

    def pointer_press(self, event):
        button = event.widget
        if button.instate(["!disabled"]):
            self.focus_set()
            button.state(["pressed"])
        return "break"

    def set_media_icon(self, playing):
        if playing is not self.media_playing:
            self.media_playing = playing
            if self.media_buttons:
                self.media_buttons[1].configure(image=self.playback_icons[playing])

    def sync_scroll(self, first, last):
        if float(first) <= 0 and float(last) >= 1:
            self.tree_scroll.place_forget()
        else:
            self.tree_scroll.place(relx=1, y=0, relheight=1, anchor="ne")
        self.tree_scroll.set(first, last)

    def show_log(self):
        if not self.log_window.winfo_viewable():
            self.center_window(self.log_window, 720, 430)
        self.log_window.deiconify()
        self.log_window.lift()

    def new_dialog(self, key):
        """Use one window per action, optionally scoped to one phone."""
        existing = self.dialogs.get(key)
        if existing is not None and existing.winfo_exists():
            if existing.state() in ("withdrawn", "iconic"):
                existing.deiconify()
            if hasattr(existing, "device_placement"):
                serial, width, height, owner = existing.device_placement
                self.position_device(existing, serial, width, height, owner=owner)
                return None
            existing.lift()
            (existing.focus_lastfor() or existing).focus_set()
            return None
        dialog = tk.Toplevel(self)
        self.dialogs[key] = dialog

        def forget(event):
            if event.widget is dialog and self.dialogs.get(key) is dialog:
                self.dialogs.pop(key)
        dialog.bind("<Destroy>", forget, add=True)
        return dialog

    def dialog_body(self, title):
        dialog = self.new_dialog(title)
        if dialog is None:
            return None
        dialog.title(title)
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        body = ttk.Frame(dialog, padding=self.px(20))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="Title.TLabel").pack(anchor="w", pady=(0, 14))
        return body

    def open_wireless(self):
        body = self.dialog_body("无线连接")
        if body is None:
            return
        dialog = body.master

        def run(command):
            dialog.destroy()
            command()

        for title, hint, action in [
                ("扫码配对", "在电脑生成二维码，使用手机的无线调试功能扫描。", self.open_qr_pairing),
                ("配对码连接", "Android 11 及以上，也可以输入六位配对码。", self.open_pairing),
                ("重新连接", "查找已配对的设备，或尝试最近连接过的地址。", self.reconnect_recent_wireless),
                ("输入地址", "已知手机的 IP 地址和调试端口时使用。", self.connect_wireless),
                ("USB 转无线", "先用数据线连接手机，再切换到可信 Wi-Fi。", self.switch_usb_to_wireless)]:
            row = ttk.Frame(body)
            row.pack(fill="x", pady=6)
            button = self.make_button(row, title, lambda fn=action: run(fn), style="Soft.TButton")
            button.configure(width=10)
            button.pack(side="left")
            ttk.Label(row, text=hint, style="Sub.TLabel").pack(side="left", padx=(14, 0))
        ttk.Separator(body).pack(fill="x", pady=14)
        row = ttk.Frame(body)
        row.pack(fill="x")
        for label, fn in [("搜索设备", self.scan_mdns), ("测试连接", self.test_wireless_connection),
                          ("网络诊断", self.open_network_diagnostics), ("断开无线", self.disconnect_wireless)]:
            self.make_button(row, label, lambda f=fn: run(f)).pack(side="left", padx=(0, 8))
        self.center_window(dialog)

    def direct_client(self):
        return TOOLS_ROOT / "scrcpy/scrcpy-win64-v4.1/scrcpy-direct.exe"

    def save_controls(self):
        self.config_data["direct_keyboard"] = self.keyboard_mode.get()
        self.config_data["hid_mouse"] = self.control_mode.get().startswith("HID")
        self.save_config()
        self.status.configure(text="控制设置已保存，下次投屏生效")

    def open_settings(self):
        win = self.new_dialog("设置")
        if win is None:
            return
        p = self.px
        win.title("设置")
        win.transient(self)
        win.resizable(False, False)
        win.bind("<Escape>", lambda _: win.destroy())
        nav = tk.Frame(win, bg=SOFT, padx=p(10), pady=p(18))
        nav.pack(side="left", fill="y")
        tk.Label(nav, text="设置", font=(FONT, 16, "bold"), bg=SOFT, fg=INK).pack(
            anchor="w", padx=p(10), pady=(0, p(20)))
        tk.Frame(win, bg=LINE, width=1).pack(side="left", fill="y")
        body = ttk.Frame(win, padding=(p(24), p(18)))
        body.pack(side="left", fill="both", expand=True)
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=(p(14), 0))
        done = self.make_button(footer, "完成", win.destroy, style="Primary.TButton")
        done.configure(width=7)
        done.pack(side="right")
        note = ttk.Label(footer, style="Sub.TLabel")
        note.pack(side="left")
        view = tk.Canvas(body, bg=WHITE, width=p(360), highlightthickness=0)
        scroll = ttk.Scrollbar(body, command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        view.pack(fill="both", expand=True)
        stack = ttk.Frame(view)
        slot = view.create_window(0, 0, anchor="nw", window=stack)
        stack.columnconfigure(0, weight=1)

        def arrange(event=None):
            height = stack.winfo_reqheight()
            view.itemconfigure(slot, width=view.winfo_width())
            view.configure(scrollregion=(0, 0, view.winfo_width(), height))
            if height > view.winfo_height():
                scroll.pack(side="right", fill="y", before=view)
            else:
                scroll.pack_forget()

        view.bind("<Configure>", arrange)
        stack.bind("<Configure>", arrange)
        win.bind("<MouseWheel>", lambda e: view.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        section = tk.StringVar(win)

        def page(name, symbol, title, hint):
            panel = ttk.Frame(stack)
            panel.grid(row=0, column=0, sticky="nsew")
            ttk.Label(panel, text=title, style="Section.TLabel").pack(anchor="w", pady=(p(4), p(12)))

            def show():
                for child in stack.grid_slaves():
                    child.grid_remove()
                panel.grid()
                view.yview_moveto(0)
                note.configure(text=hint)

            tab = ttk.Radiobutton(nav, text="  " + name, image=icon(self, symbol, p(19), BLUE, SOFT),
                                  compound="left", variable=section, value=name, cursor="hand2",
                                  style="Nav.TRadiobutton", command=show)
            tab.pack(fill="x", pady=p(2))
            return panel, tab

        def divider(panel):
            tk.Frame(panel, bg=LINE, height=1).pack(fill="x", pady=p(14))

        def action(panel, label, detail, command, symbol):
            row = ttk.Frame(panel)
            row.pack(fill="x", pady=p(5))
            ttk.Label(row, image=icon(self, symbol, p(22))).pack(side="left", padx=(0, p(10)))
            button = self.make_button(row, label, command, style="Soft.TButton")
            button.configure(width=12)
            button.pack(side="right")
            ttk.Label(row, text=detail, style="Sub.TLabel", wraplength=p(256)).pack(side="left")

        inputs, first = page("键盘与鼠标", "keyboard", "投屏键盘直输", "更改自动保存，重新投屏后生效")
        descriptions = {
            "phone": "在手机上选字，需开启实体键盘中文输入。",
            "pc": "用电脑输入法选字，粘贴时会覆盖手机剪贴板。",
            "keys": "直接发送按键，适合游戏和长按操作。",
        }
        if not self.direct_client().is_file():
            descriptions["pc"] = "缺少 scrcpy-direct.exe，请重新解压完整便携包。"
        choices = {}

        def highlight():
            for mode, (card, radio, detail) in choices.items():
                active = self.keyboard_mode.get() == mode
                paper = "#eff5ff" if active else WHITE
                card.configure(bg=paper, highlightbackground=BLUE if active else LINE)
                marker = icon(self, "record" if active else "home", p(18), BLUE if active else SLATE, paper)
                radio.configure(bg=paper, activebackground=paper, fg=BLUE if active else INK, image=marker)
                detail.configure(bg=paper)

        def choose():
            highlight()
            self.save_controls()

        for mode, label in KEYBOARD_MODES.items():
            card = tk.Frame(inputs, highlightthickness=1, padx=p(10), pady=p(5), cursor="hand2")
            card.pack(fill="x", pady=(0, p(6)))
            radio = tk.Radiobutton(card, text=" " + label, value=mode, variable=self.keyboard_mode,
                                   indicatoron=False, compound="left", selectcolor="#eff5ff", relief="flat",
                                   font=(FONT, 10, "bold"), cursor="hand2", command=choose,
                                   bd=0, activeforeground=BLUE)
            radio.pack(anchor="w")
            detail = tk.Label(card, text=descriptions[mode], fg=SLATE, font=(FONT, 9), anchor="w")
            detail.pack(fill="x", padx=(p(20), 0))
            for widget in (card, detail):
                widget.bind("<Button-1>", lambda _, button=radio: button.invoke())
            choices[mode] = card, radio, detail
        highlight()
        divider(inputs)
        row = ttk.Frame(inputs)
        row.pack(fill="x")
        ttk.Label(row, text="鼠标控制", style="Section.TLabel").pack(side="left")
        mouse = ttk.Combobox(row, textvariable=self.control_mode, state="readonly", width=17,
                             values=["系统 API（默认）", "HID 兼容模式"])
        mouse.pack(side="right")
        mouse.bind("<<ComboboxSelected>>", lambda _: self.save_controls())
        ttk.Label(inputs, text="鼠标无法操作手机时，可切换到 HID 兼容模式。", style="Sub.TLabel").pack(
            anchor="w", pady=(p(6), 0))

        quick, _ = page("主页图标", "grid", "主页快捷操作", "自动保存 · 每排最多 5 个，媒体播放占 1 个")
        self.quick_settings(quick)
        windows, _ = page("窗口与快捷键", "mini", "投屏窗口", "F4 开关即时生效")
        Switch(windows, "F4 最小化和恢复投屏", self.f4_enabled, self.projection_keys.configure).pack(anchor="w")
        ttk.Label(windows, textvariable=self.f4_note, style="Sub.TLabel", wraplength=p(370)).pack(
            anchor="w", pady=p(6))
        divider(windows)
        action(windows, "迷你悬浮窗设置", "调整尺寸、置顶、透明度和贴靠位置", self.mini_settings, "mini")
        divider(windows)
        action(windows, "快捷键", "自定义投屏、录制和窗口操作按键", self.open_shortcut_settings, "keyboard")

        tools, _ = page("录制与工具", "tools", "录制与工具", "")
        action(tools, "录制设置", "选择视频格式、声音和录制时长", self.open_recording_settings, "record")
        divider(tools)
        action(tools, "控制诊断", "检查已连接设备的控制状态", self.diagnose_control, "info")
        divider(tools)
        action(tools, "工具路径", "手动选择 ADB 和 scrcpy 程序", self.choose_tools, "folder")
        general, _ = page("连接与文件", "folder", "连接与文件", "设备别名和自动投屏在设备的 ⋯ 菜单中设置")
        Switch(general, "无线断开后自动重连", self.auto_retry, self.save_session_options).pack(anchor="w")
        ttk.Label(general, text="仅重试本次连接的无线地址，最多 5 次。可在主页取消。", style="Sub.TLabel",
                  wraplength=p(360)).pack(anchor="w", pady=p(6))
        divider(general)
        rule = ttk.Frame(general)
        rule.pack(fill="x")
        ttk.Label(rule, text="传输遇到同名文件").pack(side="left")
        policy = ttk.Combobox(rule, values=file_ops.POLICIES, state="readonly", width=12)
        policy.set(file_ops.policy(self.config_data))
        policy.pack(side="right")
        def choose_policy(_):
            self.config_data["file_conflict"] = policy.get()
            self.save_config()
        policy.bind("<<ComboboxSelected>>", choose_policy)
        ttk.Label(general, text="适用于上传和下载。覆盖会替换原文件。", style="Sub.TLabel",
                  wraplength=p(350)).pack(anchor="w", pady=p(6))
        system, _ = page("系统与更新", "info", "MirrorDesk  " + self.version, "更新检查只查询 GitHub 正式版本")
        Switch(system, "最小化到系统托盘", self.minimize_tray, self.save_session_options).pack(anchor="w")
        ttk.Label(system, text="最小化后，右键任务栏右下角的 MirrorDesk 图标可控制投屏。",
                  style="Sub.TLabel", wraplength=p(360)).pack(anchor="w", pady=p(5))
        divider(system)
        action(system, "检查更新", "检查 GitHub 上是否有新版便携包", self.check_version, "web")
        divider(system)
        action(system, "导出诊断", "保存版本、连接状态与异常摘要，不含画面和原始日志", self.export_diagnostics, "folder")
        first.invoke()
        win.update_idletasks()
        view.configure(height=max(p(300), stack.winfo_reqheight()))
        self.center_window(win, width=680)

    def short_name(self, text, width, style):
        font = ttk.Style(self).lookup(style, "font") or "TkDefaultFont"
        def measure(value):
            return int(self.tk.call("font", "measure", font, value))
        if width <= 1 or measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo+1 < hi:
            mid = (lo+hi)//2
            if measure(text[:mid]+"…") <= width:
                lo = mid
            else:
                hi = mid
        return text[:lo].rstrip()+"…"

    def fit_device_names(self, _event):
        for d in self.devices:
            if self.tree.exists(d.serial):
                self.tree.set(d.serial, "device", self.short_name(self.device_name(d),
                              self.tree.column("device","width")-self.px(7), "Treeview"))

    def fit_device_title(self, _event=None):
        device = self.selected_device_silent()
        if device:
            title = self.short_name(self.device_name(device), self.device_title.winfo_width()-4,"Title.TLabel")
            if title != self.device_title.cget("text"):
                self.device_title.configure(text=title)

    def device_hover(self, event):
        row = self.tree.identify_row(event.y)
        over = row and self.tree.identify_column(event.x) == "#4" and self.tree.set(row, "more")
        cursor = "hand2" if over else ""
        if str(self.tree.cget("cursor")) != cursor:
            self.tree.configure(cursor=cursor)

    def device_click(self, event, double=False):
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if self.tree.identify_column(event.x) == "#4":
            if self.tree.set(row, "more"):
                self.device_menu(row)
            return "break"
        if double:
            self.activate_device()
            return "break"

    def projection_menu(self, serial, event):
        """Quick actions on the device row or either sidebar arrow."""
        tree = self.tree
        if not serial or not tree.exists(serial) or not tree.set(serial, "more"):
            return "break"
        device = next((d for d in self.devices if d.serial == serial and d.state == "device"), None)
        if not device:
            return "break"
        tree.selection_set(serial)
        tree.focus(serial)
        self.update_selection()
        video = self.processes.get(serial)
        recorder = self.recordings.get(serial)
        active = self.running(self.processes, serial)
        menu = tk.Menu(self, tearoff=False, font=(FONT, 10), bg=WHITE, fg=INK,
                       activebackground="#e6efff", activeforeground=BLUE)
        menu.add_command(label=self.device_name(device)[:26], state="disabled")
        menu.add_separator()

        def run(command):
            if (not tree.exists(serial) or not tree.set(serial, "more")
                    or self.processes.get(serial) is not video
                    or self.running(self.processes, serial) != active
                    or self.recordings.get(serial) is not recorder):
                self.status.configure(text="设备状态已变化，请重新打开菜单")
                return
            tree.selection_set(serial)
            tree.focus(serial)
            self.update_selection()
            command()

        def item(title, action, disabled=False):
            menu.add_command(label=title, command=lambda: run(action),
                             state="disabled" if disabled else "normal")

        item("显示投屏窗口" if active else "开始投屏", self.activate_device)
        item("截图编辑", self.capture_screenshot)
        recording = self.running(self.recordings, serial)
        saving = recorder is not None and (not recording or recorder in self.stopping)
        item("正在保存…" if saving else "停止录制" if recording else
             "取消等待录制" if serial in self.record_wait else "开始录制", self.toggle_recording, saving)
        menu.add_separator()
        item("局部投屏", self.open_crop)
        if active:
            if vars(video).get("active_crop") or serial in self.last_regions:
                item("恢复完整画面" if vars(video).get("active_crop") else "恢复上次选区", self.quick_crop)
            item("切换迷你窗", self.toggle_mini)
            item("停止远程分享" if desktop_share.active(video) else "远程分享", lambda: desktop_share.toggle(self))
            menu.add_separator()
            item("停止投屏", self.stop_mirror, video in self.stopping)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self.after_idle(menu.destroy)
        return "break"

    def device_menu(self, serial):
        tree, p = self.tree, self.px
        if not serial or not tree.exists(serial) or not tree.set(serial, "more"):
            return
        tree.selection_set(serial)
        tree.focus(serial)
        tree.see(serial)
        self.update_selection()
        bounds = tree.bbox(serial, "more")
        device = self.selected_device_silent()
        if not bounds or not device or device.serial != serial:
            return
        x, y, width, height = bounds
        menu = getattr(self, "_device_menu", None)
        if menu:
            menu.destroy()
        self._device_menu = menu = tk.Menu(self, tearoff=False, bd=0, relief="flat",
                                           bg=WHITE, fg=INK, activebackground="#e6efff",
                                           activeforeground=BLUE, font=(FONT, 10))
        menu.add_command(label="  " + self.device_name(device)[:26], state="disabled")
        menu.add_separator()

        def run(command):
            if not tree.exists(serial) or not tree.set(serial, "more"):
                self.status.configure(text="该设备已断开，请重新连接")
                return
            tree.selection_set(serial)
            tree.focus(serial)
            self.update_selection()
            command()

        for symbol, text, command in [
                ("video_camera", "摄像头投屏", lambda: phone_camera.open_camera(self)),
                ("share", "停止远程分享" if desktop_share.active(self.processes.get(serial)) else "远程分享",
                 lambda: desktop_share.toggle(self)),
                ("app_window", "应用投屏", lambda: app_projection.picker(self)),
                ("graph", "性能监测", self.open_performance),
                ("folder", "图片互传", lambda: self.open_file_browser(images=True)),
                ("crop", "局部投屏", self.open_crop),
                ("mini", "切换迷你窗", self.toggle_mini),
                ("camera", "截图编辑", lambda: self.capture_screenshot()),
                ("record", "录制设置", lambda: self.open_recording_settings(device))]:
            menu.add_command(label=f"   {text}      ", image=icon(self, symbol, p(20)),
                             compound="left", command=lambda fn=command: run(fn))
        menu.add_separator()
        page = self.projection_keys.page
        if page and hasattr(page, "toggle_pass") and page.serial == serial:
            menu.add_command(label="   关闭鼠标穿透" if page.options["passthrough"] else "   开启鼠标穿透",
                             command=lambda: run(lambda: self.run_shortcut("passthrough")))
        if serial in self.last_regions and self.running(self.processes, serial):
            label = "恢复完整画面" if serial in self.crops else "恢复上次选区"
            menu.add_command(label="   " + label, command=lambda: run(self.quick_crop))
        menu.add_command(label="   设置设备别名", command=lambda: run(lambda: self.rename_device(device)))
        menu.auto = tk.BooleanVar(menu, self.config_data["auto_mirror"].get(serial) is True)
        menu.add_checkbutton(label="   连接后自动投屏", variable=menu.auto,
                             command=lambda: run(lambda: self.save_auto(serial, menu.auto.get())))
        menu.show_bar = tk.BooleanVar(master=menu, value=serial not in self.sidebar.hidden)
        menu.add_checkbutton(label="   此设备的投屏侧栏", variable=menu.show_bar,
                             command=lambda: run(lambda: self.sidebar.set_enabled(serial, menu.show_bar.get())))
        controls = tk.Menu(menu, tearoff=False, font=(FONT, 10))
        menu.mouse_choice = tk.StringVar(master=menu, value=self.device_mouse(serial))
        for value, label in [("default", "跟随全局设置"), ("sdk", "系统 API"),
                             ("touch", "HID 触控（光标自由进出）"),
                             ("uhid", "HID 鼠标（左 Alt 释放）")]:
            controls.add_radiobutton(label=label, variable=menu.mouse_choice, value=value,
                                     command=lambda v=value: run(lambda: self.set_device_mouse(serial, v)))
        menu.add_cascade(label="   此设备的鼠标", menu=controls)
        menu.add_command(label="   控制诊断", command=lambda: run(self.diagnose_control))
        try:
            menu.tk_popup(tree.winfo_rootx()+x+width//2, tree.winfo_rooty()+y+height-p(4))
        finally:
            menu.grab_release()
        return "break"

    def activate_device(self):
        d = self.selected_device_silent()
        if d and self.running(self.processes, d.serial):
            self.bring_back_video()
        else:
            self.start_mirror()

    def toggle_mirror(self):
        d = self.selected_device_silent()
        (self.stop_mirror if d and self.running(self.processes, d.serial) else self.start_mirror)()

    def toggle_recording(self):
        d = self.selected_device_silent()
        (self.stop_recording if d and self.running(self.recordings, d.serial) else self.record_screen)()

    @staticmethod
    def running(sessions, serial):
        return serial in sessions and sessions[serial].poll() is None

    def bring_back_video(self):
        from mirrordesk import mirror_window
        d = self.selected_device_silent()
        if d and self.running(self.processes, d.serial):
            process = self.processes[d.serial]
            page = self.projection_keys.page
            if page and page.video.process is process:
                page.window.deiconify()
                page.window.lift()
                page.window.focus_force()
            else:
                mirror_window.bring_forward(mirror_window.find_window(process))

    def update_actions(self):
        d = self.selected_device_silent()
        ready = bool(d and d.state == "device")
        mirror = bool(d and self.running(self.processes, d.serial))
        record = bool(d and self.running(self.recordings, d.serial))
        enabled = not ready or d.serial not in self.sidebar.hidden
        if self.sidebar_enabled.get() != enabled:
            self.sidebar_enabled.set(enabled)
        self.sidebar_switch.state(["!disabled" if ready else "disabled"])
        self.sidebar.sync()
        if mirror and not self.restore_action.winfo_manager():
            self.restore_action.pack(side="right", before=self.device_title, padx=self.px(6))
        elif not mirror:
            self.restore_action.pack_forget()
        self.quality_note.configure(text="自动重投" if mirror else "")
        buttons = self.quick_buttons
        if getattr(self, "utilities_window", None) and self.utilities_window.winfo_exists():
            if self.utility_target != d:
                self.utility_target = d
                self.utility_feedback.configure(text="部分手机不支持剪贴板同步")
            if ready:
                name = self.device_name(d)
                self.utility_device.configure(text=f"当前设备   {name}   ·   {d.transport}   ·   {d.serial}")
            else:
                self.utility_device.configure(text="请先在主界面选择已连接并授权的手机")
            buttons = buttons + self.utility_buttons
        for button, key in buttons:
            button.configure(state="normal" if ready and key not in self.busy else "disabled")
        self.main_action.configure(text="停止投屏" if mirror else "开始投屏",
                                   style="Stop.TButton" if mirror else "Primary.TButton",
                                   state="normal" if ready or mirror else "disabled")
        self.capture_action.configure(text="截图中…" if "screenshot" in self.busy else "截图", state="normal" if ready and "screenshot" not in self.busy else "disabled")
        finalizing = bool(d and d.serial in self.recordings and (
            not record or self.recordings[d.serial] in self.stopping))
        self.record_action.configure(text="保存中…" if finalizing else "停止录制" if record else "取消等待" if d and d.serial in self.record_wait else "录制",
                                     style="Stop.TButton" if record else "TButton",
                                     state="normal" if (ready or record) and not finalizing else "disabled")
        page = self.projection_keys.page
        if page and page.window.winfo_exists():
            if hasattr(page, "sync_record_button"):
                page.sync_record_button()
        active = sum(p.poll() is None for p in (*self.processes.values(), *self.recordings.values(), *self.app_windows.values()))
        if active > 1 or active > int(mirror) + int(record):
            if not self.stop_all.winfo_manager():
                self.stop_all.pack(side="right")
        else:
            self.stop_all.pack_forget()

    def update_selection(self):
        d = self.selected_device_silent()
        serial = d.serial if d and d.state == "device" else None
        if serial != self.media_serial:
            self.media_serial = serial
            self.media_action = None
            self.media_grace = 0
            self.set_media_icon(None)
            self.schedule_media()
        self.sync_options(d)
        if not d:
            title, details = "连接安卓手机", "用数据线连接手机与电脑，开启 USB 调试并在手机上允许授权。"
            if self.adb_ok is False:
                title, details = "无法启动 ADB", "请检查程序是否完整解压，或在设置中重新选择工具路径。"
            elif self.devices:
                title, details = "选择设备", "在左侧选择要投屏的手机。"
        else:
            self.config_data["last_device_serial"] = d.serial
            title = self.device_name(d)
            details = f"{d.transport}   ·   {d.serial}   ·   {STATES.get(d.state, d.state)}"
            if d.state == "unauthorized":
                details = "请解锁手机，在调试授权弹窗中点“允许”。"
            elif d.state == "offline":
                details = "设备离线，请重新插入数据线或重新连接 Wi-Fi。"
        self.device_title.configure(text=title)
        if d and title != d.model and d.model:
            details = d.model+"   ·   "+details
        self.fit_device_title()
        self.device_details.configure(text=details)
        self.update_actions()

    def device_values(self, d):
        session = self.session_label(d.serial)
        state = STATES.get(d.state, d.state) if session == "空闲" else session.replace("投屏中 / 录制中", "投屏+录制")
        name = self.short_name(self.device_name(d), self.tree.column("device","width")-self.px(7), "Treeview")
        return (name, d.transport, state, "•••" if d.state == "device" else "")
