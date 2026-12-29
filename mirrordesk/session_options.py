"""Desktop preferences and per-device transitions, scheduled on the Tk thread."""
import threading
import time
import tkinter as tk
from tkinter import simpledialog
from pathlib import Path

from mirrordesk import mirror_window
from mirrordesk.record_indicator import RecordIndicator


class SessionOptions:
    def init_sessions(self):
        for name in ("aliases", "quality", "auto_mirror"):
            if not isinstance(self.config_data.get(name), dict):
                self.config_data[name] = {}
        self.auto_retry = tk.BooleanVar(self, self.config_data.get("wireless_retry", True))
        self.minimize_tray = tk.BooleanVar(self, self.config_data.get("minimize_tray", False))
        self.retries = {}
        self.online = {}
        self.disconnecting = set()
        self.indicators = {}
        self.record_clock = None
        self.last_regions = {}

    def device_name(self, device):
        name = self.config_data["aliases"].get(device.serial)
        return name if isinstance(name, str) and name else device.model or device.serial

    def rename_device(self, device):
        names = self.config_data["aliases"]
        value = simpledialog.askstring("设备别名", f"{device.model}  ·  {device.serial}\n留空恢复原名，最多 24 个字符",
                                       initialvalue=names.get(device.serial, ""), parent=self)
        if value is None:
            return
        value = " ".join(value.split())[:24]
        if value:
            names[device.serial] = value
        else:
            names.pop(device.serial, None)
        self.save_config()
        self.update_device_row(device.serial)
        self.update_selection()
        process = self.processes.get(device.serial)
        if process and isinstance(process.pid, int):
            hwnd = mirror_window.find_window(process)
            if hwnd:
                mirror_window.user.SetWindowTextW(mirror_window.wt.HWND(hwnd), "MirrorDesk · " + self.device_name(device))

    def save_auto(self, serial, value):
        self.config_data["auto_mirror"][serial] = bool(value)
        self.save_config()
        if value and not self.usb_watch.get():
            self.usb_watch.set(True)
            self.usb_watch_changed()

    def save_session_options(self):
        self.config_data.update(wireless_retry=self.auto_retry.get(), minimize_tray=self.minimize_tray.get())
        self.save_config()
        if not self.auto_retry.get():
            self.cancel_retries()
        if not self.minimize_tray.get() and self.tray:
            self.tray.remove()

    def start_serial(self, serial):
        if (self.closing or not self.tree.exists(serial) or self.running(self.processes, serial)
                or not any(d.serial == serial and d.state == "device" for d in self.devices)):
            return
        old = self.tree.selection()
        self.tree.selection_set(serial)
        self.tree.focus(serial)
        self.update_selection()
        try:
            self.start_mirror()
        finally:
            if old and old[0] != serial and self.tree.exists(old[0]):
                self.tree.selection_set(old[0])
                self.tree.focus(old[0])
                self.update_selection()

    def connections_changed(self, ready):
        current = {d.serial:d for d in ready}
        for serial, device in self.online.items():
            if (serial not in current and device.transport == "Wi-Fi" and self.auto_retry.get()
                    and self.usb_watch.get() and serial not in self.disconnecting):
                self.retry_later(device)
        self.disconnecting.intersection_update(current)
        for serial in current:
            self.retries.pop(serial, None)
            if serial not in self.online and self.config_data["auto_mirror"].get(serial) is True:
                self.after_idle(self.start_serial, serial)
        self.online = current
        self.retry_notice()

    def retry_notice(self):
        if not self.retries:
            self.cancel_retry.pack_forget()
            return
        self.cancel_retry.configure(text=f"重连 {len(self.retries)} 台 · 取消")
        if not self.cancel_retry.winfo_manager():
            self.cancel_retry.pack(side="right", before=self.status)

    def cancel_retries(self):
        self.retries.clear()
        self.retry_notice()
        self.status.configure(text="已取消自动重连")

    def retry_later(self, device):
        serial = device.serial
        token = self.retries[serial] = object()
        def valid():
            return not self.closing and self.retries.get(serial) is token
        delays = (3, 5, 10, 20, 30)
        def attempt(index):
            if not valid():
                return
            self.status.configure(text=f"正在重连 {self.device_name(device)} · {index+1}/{len(delays)}")
            def work():
                connected = valid() and self.retry_connect(serial, valid)
                if valid():
                    self.events.put(("retry_result", (done, index, connected)))
            threading.Thread(target=work, daemon=True).start()
        def done(index, connected):
            if not valid():
                return
            if connected:
                self.retries.pop(serial,None)
                self.retry_notice()
                self.refresh_devices(silent=True)
                return
            if index+1 < len(delays):
                self.after(delays[index+1]*1000, attempt, index+1)
            else:
                self.retries.pop(serial, None)
                self.retry_notice()
                self.status.configure(text="自动重连结束，可从无线连接手动重试")
        self.after(delays[0]*1000, attempt, 0)

    def apply_quality(self):
        serial = self.option_serial
        if not serial:
            return
        value = self.preset.get()
        self.config_data["quality"][serial] = value
        self.save_config()
        process = self.processes.get(serial)
        if not process or process.poll() is not None or process in self.stopping:
            return
        if vars(process).get("quality") == value:
            return
        self.remember_video(serial, process)
        process.reconfigure = True
        process.view_flags = (self.screen_off.get(), self.fullscreen.get())
        self.change_region(process, self.crops.get(serial))
        self.status.configure(text="正在切换画质 · 重新启动当前投屏，已开始的录制不变")

    def update_record_clock(self):
        if self.record_clock:
            self.after_cancel(self.record_clock)
        self.record_clock = None
        enabled = self.config_data.get("record_indicator", True)
        for key in list(self.indicators):
            if not enabled or self.closing or key not in self.recordings:
                self.indicators.pop(key).close()
        if self.closing:
            return
        labels = []
        for serial, proc in self.recordings.items():
            started = vars(proc).get("record_started")
            if started is None:
                continue
            name = next((self.device_name(d) for d in self.devices if d.serial == serial), "录制")
            seconds = max(0, int(time.monotonic()-started))
            limit = proc.record_limit
            fmt = lambda n: f"{n//3600:02}:{n//60%60:02}:{n%60:02}" if n >= 3600 else f"{n//60:02}:{n%60:02}"
            elapsed = fmt(seconds) + (" / " + fmt(limit) if limit else "")
            try:
                size = Path(self.recording_paths[serial]).stat().st_size
            except (KeyError, OSError):
                size = 0
            saving = proc in self.stopping
            amount = f"{size/1048576:.1f} MB" if size < 1073741824 else f"{size/1073741824:.2f} GB"
            state = f"{'保存中' if saving else elapsed} · {amount}"
            if enabled:
                if serial not in self.indicators:
                    self.indicators[serial] = RecordIndicator(self, serial)
                badge = self.indicators[serial]
                badge.text = f"{'保存中' if saving else fmt(seconds)} · {amount}"
                badge.saving = saving
            labels.append((serial, f"● {name[:12]}  {state}"))
        if not labels:
            self.rec_badge.pack_forget()
            return
        labels.sort(key=lambda pair: pair[0] != self.option_serial)
        self.rec_badge.configure(text=labels[0][1]+(f"  +{len(labels)-1}" if len(labels)>1 else ""))
        if not self.rec_badge.winfo_manager():
            self.rec_badge.pack(side="left", before=self.status, padx=self.px(7))
        self.record_clock = self.after(1000, self.update_record_clock)
