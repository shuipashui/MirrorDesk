# MirrorDesk

用电脑键鼠操作安卓手机。桌面版和网页版都支持多设备投屏、局部投屏、截图编辑、录屏和远程分享。

| 版本 | [下载 Windows 便携版 ↓](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip) | [打开网页版 ↗](https://shuipashui.github.io/MirrorDesk/) |
| --- | --- | --- |
| 运行环境 | Windows 10 / 11 x64，解压即用 | 电脑端 Chrome / Edge，无需安装客户端 |
| 连接方式 | USB 或 Wi-Fi | 仅 USB |
| 投屏与控制 | 独立窗口、单个应用投屏、迷你悬浮窗 | 多屏并排、设备分组与群控、键位映射 |
| 特色功能 | 声音转发、摄像头投屏、手机文件管理 | 可视化脚本、多机截图对比 |
| 详细说明 | [桌面版指南](portable.txt) · [版本记录](https://github.com/shuipashui/MirrorDesk/releases) | [网页版指南](web/README.md) |

**首次用 USB 连接**　打开手机「开发者选项 → USB 调试」，用数据线连接电脑。手机弹出授权提示时，确认电脑可信再允许。

## Windows 桌面版

1. 完整解压 [`MirrorDesk-win64.zip`](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip)，打开 `MirrorDesk` 文件夹，双击 `MirrorDesk.exe`。
2. 通过 USB 连接手机，双击设备开始投屏。

**远程分享**　在投屏侧栏或设备的「⋯」菜单点「远程分享」，在浏览器创建邀请。核对配对码后允许观看，控制需单独同意。

**Wi-Fi 投屏**（Android 11 及以上）　手机和电脑连接同一网络，点「无线连接 → 扫码配对」，用手机的「无线调试」扫码。

**中文输入**　在「设置 → 键盘与鼠标」选择手机输入法选字或电脑输入法选字，重新投屏后生效。

## 网页版

1. 用 Chrome 或 Edge [打开网页版](https://shuipashui.github.io/MirrorDesk/)，点「连接手机」，在浏览器中选择 USB 设备并授权。
2. 点「添加设备」并排投屏，点「群控」同步操作。想让别人用手机或电脑观看，打开「工具 → [远程分享](web/README.md#远程分享)」。

**USB 被占用？** 关闭其他投屏工具。新版桌面端点「切换到网页版」，已退出时双击便携包里的「释放 USB.cmd」。旧版可搜索 `adb.exe`，在它所在文件夹的地址栏输入 `cmd`，回车后执行 `adb kill-server`。这会断开所有手机的调试连接。

<details>
<summary>从源码运行或打包 Windows 便携版</summary>

安装带 Tk 的 64 位 Python 3.10 或更高版本。解压[源码 ZIP](https://github.com/shuipashui/MirrorDesk/archive/refs/heads/main.zip)，保留 `tools` 目录，在 `app.py` 所在目录打开 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

以后可双击 `启动 MirrorDesk.bat`。如需打包，关闭程序后继续运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

完整解压 `dist/MirrorDesk-win64.zip`，双击 `MirrorDesk\MirrorDesk.exe` 验证启动。请保留同目录下的 `_internal` 文件夹。

</details>

[English](README.en.md) · [反馈问题](https://github.com/shuipashui/MirrorDesk/issues) · [中文直输说明](direct_input/README.md) · [网页版来源与许可](web/public/NOTICE.txt)

桌面版基于 [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1)（[许可证](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt)）。感谢 [QtScrcpy](https://github.com/barry-ran/QtScrcpy) 和 [sndcpy](https://github.com/rom1v/sndcpy)。
