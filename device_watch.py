"""Subscribe to device changes from the local adb server instead of spawning adb on a timer."""
import os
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
        with socket.create_connection(("127.0.0.1", 5037), timeout=.25) as stream:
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
