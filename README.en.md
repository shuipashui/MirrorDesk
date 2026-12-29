# MirrorDesk

Control Android phones with your mouse and keyboard. Both versions support multiple devices, region mirroring, screenshot editing, recording and remote sharing. The interface is in Simplified Chinese.

| Version | [Download for Windows ↓](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip) | [Open in browser ↗](https://shuipashui.github.io/MirrorDesk/) |
| --- | --- | --- |
| Requirements | Windows 10 or 11 x64, portable ZIP | Desktop Chrome or Edge, no app to install |
| Connection | USB or Wi-Fi | USB only |
| Controls | Separate windows, single-app mirroring, floating mini window | Tiled screens, device groups, synchronized controls, key mapping |
| Highlights | Audio forwarding, phone camera, file manager | Visual scripts, screenshot comparison |
| Guides in Chinese | [Desktop guide](portable.txt) · [Releases](https://github.com/shuipashui/MirrorDesk/releases) | [Web guide](web/README.md) |

**First USB connection** — Enable USB debugging in Android developer options and connect a USB data cable. Approve the prompt on your phone only if you trust the computer.

## Windows desktop

1. Extract the entire [`MirrorDesk-win64.zip`](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip) archive, open the `MirrorDesk` folder and double-click `MirrorDesk.exe`.
2. Connect your phone over USB and double-click the device to start mirroring.

**Remote sharing** — Choose **远程分享** in the sidebar or the device menu. Create an invitation in your browser, verify the guest’s pairing code and approve viewing. Control requires separate approval.

**Wi-Fi** — On Android 11 or later, connect both devices to the same network. Choose **无线连接 → 扫码配对** and scan the QR code using Wireless debugging on your phone.

For Chinese input, open **设置 → 键盘与鼠标** to choose candidates on your phone or PC. Restart mirroring to apply the change.

## Web

1. [Open the web app](https://shuipashui.github.io/MirrorDesk/) in Chrome or Edge. Click **连接手机** (Connect phone), select your USB device and grant access.
2. Choose **添加设备** (Add device) to tile screens or **群控** (Group control) to synchronize actions. Open **工具** (Tools) for screenshots, automation and file transfers.

If USB is busy, close competing apps or tabs. Choose **切换到网页版** in the desktop app or run **释放 USB.cmd** in the extracted folder. With older builds, run `adb kill-server` in Command Prompt from the folder containing `adb.exe`. This disconnects all ADB devices.

<details>
<summary>Run from source or build a Windows portable ZIP</summary>

Install 64-bit Python 3.10 or later with Tk. Extract the [source ZIP](https://github.com/shuipashui/MirrorDesk/archive/refs/heads/main.zip), keep the `tools` folder intact and open PowerShell in the directory containing `app.py`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

For later launches, double-click `启动 MirrorDesk.bat`. To build the portable ZIP, close the app and run the following commands.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

Extract `dist/MirrorDesk-win64.zip` and launch `MirrorDesk\MirrorDesk.exe` to verify the build. Keep the `_internal` folder next to the executable.

</details>

[简体中文](README.md) · [Report an issue](https://github.com/shuipashui/MirrorDesk/issues) · [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1) · [License](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) · [Chinese input modifications](direct_input/README.md) · [Web credits and licenses](web/public/NOTICE.txt)
