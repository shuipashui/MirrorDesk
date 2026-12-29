# MirrorDesk 直输组件

两个构建脚本基于 [scrcpy v4.1](https://github.com/Genymobile/scrcpy/tree/v4.1) 的原始源码，修改过的文件均在生成时添加 MirrorDesk 说明。相关组件及修改按随附的 [Apache 2.0 许可证](../tools/scrcpy/scrcpy-win64-v4.1/LICENSE.txt) 分发。运行便携包无需安装这里列出的构建工具。客户端在控制通道繁忙时仍会保留已提交的文本及编辑按键。

- `scrcpy-direct.exe` 在电脑选字模式下处理 SDL 已提交的文字，把非 ASCII 文字送到手机剪贴板并请求粘贴。候选框跟随最近的点击位置。在手机选字模式下，停用 Windows 文字组合，交给手机的实体键盘输入法处理。原版客户端继续用于音频、录制和普通按键模式。
- `scrcpy-server-ime` 仅用于电脑选字。客户端合并 16 毫秒内相邻的中文提交，遇到鼠标、编辑键或显式粘贴就结束合并。Android 端 Controller.java 等待粘贴按键处理完，再为异步读取剪贴板的应用预留 90 毫秒。只延后下一次剪贴板写入。程序不安装常驻输入法。

- `scrcpy-server-touch` 仅用于主屏的「HID 触控」。Windows 端沿用绝对坐标，Android 端通过 scrcpy 的 PositionMapper 处理缩放和裁剪，再由 MirrorTouch 转为自然方向的单指 HID 触控。滚轮转换为短滑动，导航、音量和电源使用 HID 消费控制键。相对 HID 鼠标和系统 API 模式不加载此组件。

## Windows x64 构建

下文用 `B` 表示单独的构建目录。将官方 [v4.1 源码 ZIP](https://github.com/Genymobile/scrcpy/archive/refs/tags/v4.1.zip) 解压到该目录，得到 `B/scrcpy-4.1`。保留项目中随附的原始 DLL。编译输出会写到项目的 `tools/scrcpy/scrcpy-win64-v4.1`。

1. 为客户端准备 SDL 3.4.12 和 FFmpeg 8.1.2 源码，版本、下载地址和校验值见上游 `app/deps/sdl.sh` 和 `app/deps/ffmpeg.sh`。分别解压到 `B/SDL-release-3.4.12` 和 `B/ffmpeg-8.1.2`。脚本仅使用头文件，并根据随附 DLL 生成导入库。
2. 为手机端准备 JDK 21、Android SDK Platform 36 和 Windows Build Tools 36.0.0。将 JDK 解压到 `B/jdk-21…`，将包含 android.jar 的目录放到 `B/sdk-platform/android-36`，将包含 aidl.exe 的目录放到 `B/sdk-tools/android-16`。
3. 在项目根目录运行下列命令，将第一行替换为实际目录。请使用独立的 Python 虚拟环境。

```powershell
$B = "D:\build-mirrordesk"
python -m pip install pefile
python -m pip install --target "$B\compiler" ziglang==0.14.1
python direct_input/build_client.py $B
python direct_input/build_server.py $B
python direct_input/build_server.py $B --touch
python -m unittest discover
```

## 投屏分享

`build_client.py` 把 `share.inc` 编入 scrcpy 主事件循环。仅在用户打开分享管理页后，`mirrordesk/desktop_share.py` 才为该投屏进程创建命名共享内存。按请求读取解码后的 I420 帧，长边最多 1280 像素。前 4096 字节包含视频参数和控制队列。授权后的触控和导航通过原投屏的控制通道发送，本机输入会清除当前控制授权。管理页仅监听 IPv4 回环地址，使用随机端口和会话令牌。
