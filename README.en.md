<p align="right"><a href="https://github.com/shuipashui/MirrorDesk/blob/main/README.md">简体中文</a></p>

<p align="center">
  <img src="web/src/assets/logo.svg" width="76" height="76" alt="">
</p>

<h1 align="center">MirrorDesk</h1>

<p align="center">Mirror and control Android devices from your desktop or browser.</p>

<p align="center">
  <a href="https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip"><strong>Download for Windows</strong></a>
  &nbsp; · &nbsp;
  <a href="https://shuipashui.github.io/MirrorDesk/"><strong>Open in browser</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/shuipashui/MirrorDesk/releases">Releases</a>
</p>

Both editions support multiple devices, region mirroring, screenshot annotation and screen recording. Invite someone to watch from a phone or computer and grant remote control separately. The interface is in Simplified Chinese.

> For USB connections, enable **USB debugging** in Android developer options and connect a USB data cable. Approve debugging only on computers you trust.

## Windows desktop

Connect over USB or Wi-Fi on Windows 10 or 11 x64. Each phone opens in its own window.

- **Windows**　Mirror a single app or keep a floating mini window on top. Set video quality and sidebar visibility per device.
- **Chinese input**　Choose your computer’s or phone’s input method under **设置 → 键盘与鼠标**.
- **Device tools**　Forward audio, manage files or right-click a device row or sidebar arrow to capture screenshots and recordings.

### Start mirroring

1. Download and extract the entire [MirrorDesk-win64.zip](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip) archive, then run `MirrorDesk.exe`.
2. Connect the phone with a USB data cable and double-click its name.

For wireless mirroring on Android 11 or later, join the same Wi-Fi network as your computer and choose **无线连接 → 扫码配对** to pair by QR code.

[Desktop guide in Chinese →](portable.txt)

## Web

Connect via USB in desktop Chrome or Edge without installing a client. Use the web app to control multiple phones, compare screens or repeat a series of actions.

- **Group control**　Tile screens and synchronize taps, swipes and navigation across selected devices.
- **Automation**　Record and replay actions or map gestures to keyboard shortcuts.
- **Screenshot comparison**　Choose two screenshots from a shared timeline and drag the divider to compare them.

### Connect devices

1. [Open MirrorDesk](https://shuipashui.github.io/MirrorDesk/), click **连接手机**, select your USB device and grant access.
2. Click **添加设备** to add more phones. For synchronized actions, choose **群控** and select a primary device and the phones that follow it.

> **If USB is busy**, click **切换到网页版** in the desktop app. If the app is closed, run `释放 USB.cmd` from the extracted folder. This disconnects all devices from the local ADB server.

[Web guide in Chinese →](web/README.md)

## Local build

Install 64-bit Python 3.10 or later with Tk. Keep the `tools` directory intact and open PowerShell in the project root.

### Run the desktop app

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe app.py
```

### Build the Windows portable ZIP

Close the app, then run the tests and build the archive.

```powershell
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

The archive is written to `dist/MirrorDesk-win64.zip`.

---

Built on [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1). The web app builds on [PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy). Thanks to [QtScrcpy](https://github.com/barry-ran/QtScrcpy) and [sndcpy](https://github.com/rom1v/sndcpy).

[Report an issue](https://github.com/shuipashui/MirrorDesk/issues) · [Chinese input](direct_input/README.md) · [scrcpy license](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) · [Web credits and licenses](web/public/NOTICE.txt)
