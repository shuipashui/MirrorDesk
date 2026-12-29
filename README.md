# MirrorDesk

在 Windows 上用鼠标和键盘操作安卓手机。支持 USB 和 Wi-Fi 连接，可以投整个屏幕、单个应用，也可以框选视频区域放进迷你窗。

用电脑键盘打中文时，可选择**手机输入法选字**（默认）或**电脑输入法选字**。

**[下载 Windows 便携版（x64，免安装）](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip)**

[版本记录](https://github.com/shuipashui/MirrorDesk/releases) · [下载源码 ZIP](https://github.com/shuipashui/MirrorDesk/archive/refs/heads/main.zip) · [使用说明](portable.txt) · [反馈问题](https://github.com/shuipashui/MirrorDesk/issues) · [English](README.en.md)

**[打开网页版](https://shuipashui.github.io/MirrorDesk/)** · Chrome / Edge 通过 USB 投屏，支持多设备分组与群控、键位映射、可视化脚本、拖放传文件和截图对比。[网页版使用说明](web/README.md)

## 启动

适用于 Windows 10 / 11 x64。已包含 ADB 和 scrcpy。

**便携版**　完整解压 [MirrorDesk-win64.zip](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip)，打开 `MirrorDesk` 文件夹，双击 `MirrorDesk.exe`。请保留同目录下的 `_internal` 文件夹。

**源码版** 　安装带 Tk 的 64 位 Python 3.10 或更高版本。解压源码，在 `app.py` 所在目录打开 PowerShell，首次运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

以后双击 `启动 MirrorDesk.bat` 即可。

## 连接手机

- **USB**　在手机开发者选项中开启「USB 调试」，用数据线连接电脑。解锁手机，确认电脑可信后允许调试。
- **Wi-Fi（Android 11 及以上）**　手机和电脑连接同一可信网络。在 MirrorDesk 点击「无线连接 → 扫码配对」，用手机「无线调试」里的扫码功能扫描二维码。

设备出现在列表后，双击设备即可开始投屏。

## 常用操作

| 想做什么 | 怎么操作 |
| --- | --- |
| 只看视频区域 | 设备旁「••• → 局部投屏」，框选后点「应用选区」。双击投屏边缘恢复完整画面 |
| 切换迷你窗或全屏 | 按 `F8` 切换迷你窗，按 `F11` 切换全屏 |
| 切换中文输入方式 | 在「设置 → 键盘与鼠标」选择「手机输入法选字」或「电脑输入法选字」，重新投屏后生效。电脑选字会覆盖手机剪贴板 |
| 能看不能点，或 HID 鼠标移不出窗口 | 点「••• → 此设备的鼠标 → HID 触控」，重新投屏该设备。支持单指点按、拖动、滚轮滑动和侧栏导航，需手机支持 UHID |
| 截图或录屏 | 点「截图」进入编辑器，按 `Ctrl+S` 保存。点「录制」开始录屏，再点一次停止并保存 |

## 自行打包 Windows 便携版

在 Windows 10 / 11 x64 上安装带 Tk 的 64 位 Python 3.10 或更高版本。解压[源码 ZIP](https://github.com/shuipashui/MirrorDesk/archive/refs/heads/main.zip)，保留 `tools` 目录，在 `build_windows.py` 所在目录打开 PowerShell。

```powershell
# 已有 .venv 时跳过第一行
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

打包成功后，完整解压 **`dist/MirrorDesk-win64.zip`**，双击 `MirrorDesk\MirrorDesk.exe` 验证启动。换电脑使用时复制整个 ZIP，目标电脑无需安装 Python。

基于 [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1)（[许可证](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt)）。[中文直输修改说明](direct_input/README.md) · 感谢 [QtScrcpy](https://github.com/barry-ran/QtScrcpy) 和 [sndcpy](https://github.com/rom1v/sndcpy)。
