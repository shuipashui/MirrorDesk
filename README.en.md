# MirrorDesk · Android screen mirroring for Windows

[简体中文](README.md) · [Download source](https://github.com/shuipashui/MirrorDesk/archive/refs/heads/main.zip) · [Report an issue](https://github.com/shuipashui/MirrorDesk/issues)

MirrorDesk is a Windows GUI for scrcpy and ADB. Mirror an Android phone over USB or Wi-Fi, control it with your mouse and keyboard, record video, and transfer files. The interface is in Simplified Chinese. This guide pairs the main buttons with their English meanings.

## Run on Windows 10 or 11

The source archive includes scrcpy and ADB for Windows x64. Install 64-bit Python 3.10 or later with Tk, extract the archive, and open PowerShell in the folder containing `app.py`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

For later launches, double-click `启动 MirrorDesk.bat`. If you have built a portable package, extract the entire ZIP and launch `MirrorDesk.exe`. That package includes Python.

## Connect a phone

1. Enable USB debugging in Android developer options and connect a USB data cable.
2. Unlock the phone and approve the prompt after confirming the computer is yours.
3. Select the phone and click **开始投屏** (Start mirroring). If the device is missing, try **刷新** (Refresh) and check the USB driver.

For wireless mirroring on Android 11 or later, connect both devices to the same trusted Wi-Fi network. Enable Wireless debugging, open **无线连接** (Wireless connection), and pair with the phone's six-digit pairing code. Then connect using the debugging address on the main Wireless debugging screen. The pairing port and debugging port can differ.

## Controls

| Control | Action |
| --- | --- |
| 低延迟 60帧 | Limit the longer video edge to 1280 pixels and allow up to 60 fps. Choose 流畅 for up to 30 fps or 均衡 for more detail. Restart mirroring after changing the profile. |
| 键盘输入 | Focus a text field on the phone, compose text with your desktop input method, then press Ctrl+Enter to paste. This replaces the clipboard contents on both devices. |
| 投屏侧栏 | Show a floating toolbar while the mirror has focus. Hover for labels. |
| 转发声音 | Forward audio to the PC on supported devices running Android 11 or later. This is off by default. |
| 截图 / 录制 | Save a PNG screenshot or record an MP4 or MKV video. |
| 手机文件 / 工具箱 | Download files from the phone or open the toolbox to send files to the phone's Download folder. Files with matching names may be overwritten. |
| F11 / Esc | Toggle full screen or exit full screen. |
| F4 | Minimize or restore the mirror while a session is active. |

## Test and build a portable ZIP

Run these commands from the project folder after creating the virtual environment. The build dependencies include OpenCV for QR code recognition.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe build_windows.py
```

The build creates `dist/MirrorDesk-win64.zip`. The tests use simulated devices. Before sharing logs in an issue, remove device serial numbers, network addresses and pairing codes.

MirrorDesk bundles [scrcpy v4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1). See its [upstream license](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt).
