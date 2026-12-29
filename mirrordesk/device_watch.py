"""Subscribe to device changes from the local adb server instead of spawning adb on a timer."""
import os
import re
import socket
import threading


def read_exact(stream, length):
    data = bytearray()
    while len(data) < length:
        block = stream.recv(length - len(data))
        if not block:
            raise EOFError()
        data.extend(block)
    return bytes(data)


def request_service(stream, request):
    stream.sendall(b"%04x" % len(request) + request)
    if read_exact(stream, 4) != b"OKAY":
        raise OSError("ADB service unavailable")


def local_devices():
    """Use the running default ADB server when possible, avoiding a process per refresh."""
    if any(os.environ.get(key) for key in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT")):
        return None
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=.05) as stream:
            stream.settimeout(.5)
            request_service(stream, b"host:devices-l")
            length = int(read_exact(stream, 4), 16)
            return read_exact(stream, length).decode("utf-8", errors="replace")
    except (OSError, EOFError, ValueError):
        return None


def read_status(serial, query):
    """Read a small, fixed status query via the local server without launching adb.exe."""
    with socket.create_connection(("127.0.0.1", 5037), timeout=2) as stream:
        request_service(stream, b"host:transport:" + serial.encode("utf-8"))
        request_service(stream, b"shell:" + query.encode("utf-8"))
        data = bytearray()
        while len(data) <= 65536:
            block = stream.recv(4096)
            if not block:
                return data.decode("utf-8", errors="replace")
            data.extend(block)
        raise OSError("Unexpectedly large ADB status")


# Filter on Android. Do not send coordinates or unrelated keys over ADB.
TOUCH_QUERY = """getevent -lt 2>/dev/null | while IFS= read -r line; do
case "$line" in
  *EV_KEY*BTN_TOUCH*DOWN*|*EV_KEY*BTN_TOUCH*UP*|*EV_KEY*KEY_WAKEUP*DOWN*|*EV_KEY*KEY_DOUBLETAP*DOWN*) echo "$line";;
esac
done"""


class PanelGesture:
    event = re.compile(rb"\[\s*(\d+\.\d+)\]\s+(/dev/input/event\d+):\s+EV_KEY\s+"
                       rb"(BTN_TOUCH|KEY_WAKEUP|KEY_DOUBLETAP)\s+(DOWN|UP)\s*$")

    def __init__(self):
        self.down = {}
        self.released = {}

    def feed(self, line):
        match = self.event.search(line)
        if not match:
            return False
        stamp, node, key, action = match.groups()
        if key != b"BTN_TOUCH":
            return action == b"DOWN"
        now = float(stamp)
        if action == b"DOWN":
            self.down[node] = now
            return False
        start = self.down.pop(node, None)
        last = self.released.pop(node, None)
        if start is None or not 0 <= now - start <= .22:
            return False
        if last is not None and .025 <= start - last <= .36 and now - last <= .5:
            return True
        self.released[node] = now
        return False


def wait_panel_gesture(serial, stop):
    """One cancellable subscription per blanked panel on the default ADB server."""
    if any(os.environ.get(k) for k in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT")):
        return False
    gesture = PanelGesture()
    with socket.create_connection(("127.0.0.1", 5037), timeout=2) as stream:
        request_service(stream, b"host:transport:" + serial.encode("utf-8"))
        request_service(stream, b"shell:" + TOUCH_QUERY.encode("ascii"))
        stream.settimeout(.25)
        pending = b""
        while not stop.is_set():
            try:
                data = stream.recv(4096)
            except socket.timeout:
                continue
            if not data:
                break
            *lines, pending = (pending + data).split(b"\n")
            if len(pending) > 1024:
                break
            if any(gesture.feed(line) for line in lines):
                return True
    return False


class DeviceWatch:
    def __init__(self, events):
        self.events = events
        self.stream = None
        self.stopped = threading.Event()
        self.connected = threading.Event()
        self.worker = None

    def start(self):
        if self.worker or any(os.environ.get(key) for key in
                              ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT")):
            return
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def run(self):
        while not self.stopped.is_set():
            try:
                with socket.create_connection(("127.0.0.1", 5037), timeout=2) as stream:
                    self.stream = stream
                    if self.stopped.is_set():
                        return
                    request_service(stream, b"host:track-devices")
                    self.connected.set()
                    stream.settimeout(None)
                    previous = None
                    while not self.stopped.is_set():
                        size = int(read_exact(stream, 4), 16)
                        current = read_exact(stream, size)
                        if current != previous:
                            self.events.put(("devices_changed", self))
                            previous = current
            except (EOFError, OSError, ValueError):
                pass
            finally:
                self.stream = None
                self.connected.clear()
            self.stopped.wait(5)

    def close(self):
        self.stopped.set()
        stream = self.stream
        if stream:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
