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

## Choose an edition

Both editions support multiple devices, region mirroring, screenshot annotation and screen recording. Invite someone to watch from a phone or computer and grant remote control separately. The interface is in Simplified Chinese.

| | Windows desktop | Web |
| --- | --- | --- |
| Requirements | Windows 10 or 11 x64, portable ZIP | Desktop Chrome or Edge, no installation |
| Connection | USB or Wi-Fi | USB |
| Multiple devices | Separate windows with individual quality and sidebar settings | Tiled screens with synchronized taps, swipes and navigation |
| Highlights | Single-app mirroring, floating mini window, audio forwarding, file manager | Record and replay actions, map keys, compare screenshots |
| Guides in Chinese | [Desktop guide](portable.txt) | [Web guide](web/README.md) |

## Quick start

For USB connections, enable **USB debugging** in Android developer options and connect a USB data cable. Approve debugging only on computers you trust.

### Windows desktop

Extract the entire [MirrorDesk-win64.zip](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip) archive, run `MirrorDesk.exe` and double-click a device to start mirroring. Right-click a device row or sidebar arrow to take a screenshot, record or select a region.

- **Wireless mirroring**　On Android 11 or later, join the same Wi-Fi network as your computer and choose **无线连接 → 扫码配对** to pair by QR code.
- **Chinese input**　Choose your computer’s or phone’s input method under **设置 → 键盘与鼠标**.

### Web

[Open MirrorDesk](https://shuipashui.github.io/MirrorDesk/) in Chrome or Edge, click **连接手机** and select your USB device. After connecting multiple phones, choose **群控** to select a primary device and the phones that follow it.

> To switch from desktop, click **切换到网页版** to release USB. If the desktop app is closed, run `释放 USB.cmd` from the extracted folder. This disconnects all devices from the local ADB server.

<details>
<summary><strong>Run from source and build the Windows portable ZIP</strong></summary>

Install 64-bit Python 3.10 or later with Tk. Keep the `tools` directory intact and open PowerShell in the project root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe app.py
```

Close the app, then run the tests and build the archive.

```powershell
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

The archive is written to `dist/MirrorDesk-win64.zip`.

</details>

---

Built on [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1). The web app builds on [PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy). Thanks to [QtScrcpy](https://github.com/barry-ran/QtScrcpy) and [sndcpy](https://github.com/rom1v/sndcpy).

[Report an issue](https://github.com/shuipashui/MirrorDesk/issues) · [Chinese input](direct_input/README.md) · [scrcpy license](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) · [Web credits and licenses](web/public/NOTICE.txt)
