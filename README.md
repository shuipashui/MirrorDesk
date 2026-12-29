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

## 选择版本

桌面版和网页版都支持多设备投屏、局部框选、截图标注和录屏。你还可以邀请他人在手机或电脑上观看投屏，远程控制需单独授权。

| | Windows 桌面版 | 网页版 |
| --- | --- | --- |
| 运行环境 | Windows 10 / 11 x64，解压即用 | 电脑端 Chrome / Edge，无需安装 |
| 连接方式 | USB 或 Wi-Fi | USB |
| 多设备操作 | 每台手机独立窗口，可单独调整画质和侧栏 | 多屏并排，按组同步点击、滑动和导航 |
| 特色功能 | 单个应用投屏、迷你悬浮窗、声音转发、文件管理 | 操作录制与回放、键位映射、多机截图对比 |
| 使用指南 | [桌面版指南](portable.txt) | [网页版指南](web/README.md) |

## 快速开始

首次通过 USB 连接时，在手机的「开发者选项」中开启「USB 调试」，用数据线连接电脑。仅在信任的电脑上允许调试。

### Windows 桌面版

完整解压 [MirrorDesk-win64.zip](https://github.com/shuipashui/MirrorDesk/releases/latest/download/MirrorDesk-win64.zip)，运行 `MirrorDesk.exe`，双击设备名称开始投屏。右键点击设备行或侧栏箭头，可快速截图、录制或框选投屏区域。

- **无线投屏**　Android 11 及以上设备与电脑连接同一 Wi-Fi 后，在「无线连接」中选择「扫码配对」。
- **中文输入**　在「设置 → 键盘与鼠标」中选择用电脑输入法或手机输入法选字。

### 网页版

用 Chrome 或 Edge [打开网页版](https://shuipashui.github.io/MirrorDesk/)，点击「连接手机」并选择 USB 设备。连接多台手机后，点击「群控」选择主控和跟随设备。

> 从桌面版切换时，点击「切换到网页版」即可释放 USB。桌面版已退出时，可双击便携包里的 `释放 USB.cmd`。这会断开本机所有设备的 ADB 调试连接。

<details>
<summary><strong>从源码运行和打包 Windows 便携版</strong></summary>

安装带 Tk 的 64 位 Python 3.10 或更高版本。在项目根目录打开 PowerShell，保留 `tools` 目录。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe app.py
```

关闭程序后运行测试并打包。

```powershell
.\.venv\Scripts\python.exe -m unittest
.\.venv\Scripts\python.exe build_windows.py
```

输出文件为 `dist/MirrorDesk-win64.zip`。

</details>

---

桌面版基于 [scrcpy 4.1](https://github.com/Genymobile/scrcpy/releases/tag/v4.1)，网页版基于 [PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy)。感谢 [QtScrcpy](https://github.com/barry-ran/QtScrcpy) 和 [sndcpy](https://github.com/rom1v/sndcpy)。

[反馈问题](https://github.com/shuipashui/MirrorDesk/issues) · [中文输入说明](direct_input/README.md) · [scrcpy 许可](tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) · [网页版来源与许可](web/public/NOTICE.txt)
