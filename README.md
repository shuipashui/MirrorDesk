<p align="right"><a href="https://github.com/shuipashui/MirrorDesk/blob/main/README.en.md">English</a></p>

<p align="center">
  <img src="web/src/assets/logo.svg" width="76" height="76" alt="">
</p>

<h1 align="center">MirrorDesk</h1>

<p align="center">在桌面或浏览器中投屏，用一套键鼠操作多台安卓设备。</p>

<p align="center">
  <a href="https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip"><strong>下载 Windows 便携版</strong></a>
  &nbsp; · &nbsp;
  <a href="https://shuipashui.github.io/MirrorDesk/"><strong>打开网页版</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/shuipashui/MirrorDesk/releases">版本记录</a>
</p>

桌面版和网页版都支持多设备投屏、局部框选、截图标注和录屏。你还可以邀请他人在手机或电脑上观看投屏，远程控制需单独授权。

> 首次通过 USB 连接时，在手机的「开发者选项」中开启「USB 调试」，用数据线连接电脑。仅在信任的电脑上允许调试。

## Windows 桌面版

适用于 Windows 10 / 11 x64。通过 USB 或 Wi-Fi 连接手机，每台设备都有独立的投屏窗口。

- **窗口管理**　只投一个应用，或把画面缩成迷你悬浮窗。每台设备可单独调整画质和侧栏。
- **中文输入**　在「设置 → 键盘与鼠标」中选择用电脑输入法或手机输入法选字。
- **日常工具**　转发手机声音、管理文件，右键点击设备行或侧栏箭头可快速截图和录制。

### 开始投屏

1. 下载并完整解压 [MirrorDesk-win64.zip](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip)，双击 `MirrorDesk.exe`。
2. 用 USB 数据线连接手机，双击设备名称开始投屏。

使用 Android 11 及以上版本时，也可以让手机和电脑连接同一 Wi-Fi，在「无线连接 → 扫码配对」中完成无线连接。

[查看桌面版指南 →](portable.txt)

## 网页版

用电脑端 Chrome 或 Edge 通过 USB 直连手机，无需安装客户端。适合同时操作多台设备、对比画面或重复执行一组操作。

- **多屏群控**　并排查看多台手机，按组同步点击、滑动和导航。
- **操作自动化**　录制和回放操作，或将常用手势映射到键盘。
- **截图对比**　在同一条时间线上选取不同设备的截图，拖动查看差异。

### 连接设备

1. [打开网页版](https://shuipashui.github.io/MirrorDesk/)，点击「连接手机」，选择 USB 设备并授权。
2. 点击「添加设备」连接更多手机。需要同步操作时，在「群控」中选择主控和跟随设备。

> **USB 被占用时**，点击桌面版的「切换到网页版」。如果桌面版已退出，双击便携包中的 `释放 USB.cmd`。这会断开本机所有设备的 ADB 调试连接。

[查看网页版指南 →](web/README.md)

## 本地构建

安装带 Tk 的 64 位 Python 3.10 或更高版本，保留 `tools` 目录，在项目根目录打开 PowerShell。

### 运行桌面版

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe app.py
```

### 打包 Windows 便携版

关闭程序后运行测试并打包。

```powershell
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

输出文件为 `dist/MirrorDesk-win64.zip`。

---

桌面版基于 [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1)，网页版基于 [PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy)。感谢 [QtScrcpy](https://github.com/barry-ran/QtScrcpy) 和 [sndcpy](https://github.com/rom1v/sndcpy)。

[反馈问题](https://github.com/shuipashui/MirrorDesk/issues) · [中文输入说明](direct_input/README.md) · [scrcpy 许可](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) · [网页版来源与许可](web/public/NOTICE.txt)
