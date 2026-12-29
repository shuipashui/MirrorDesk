# MirrorDesk Web

[打开网页版](https://shuipashui.github.io/MirrorDesk/) · [上游 PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy/tree/bd0c4b718f4b1d44e585889388164c2ac1aff356)

用桌面 Chrome 或 Edge 打开网页，启用手机 USB 调试，连接数据线，选择手机并在手机上授权。桌面端与浏览器可能争用同一台手机的 ADB 接口。遇到 USB 占用时，先关闭使用同一设备的网页、桌面投屏和自动连接工具，再点「重试连接」。后台 ADB 可能在关闭窗口后继续运行，展开设备菜单中的占用提示可查看处理方法。使用完毕可在设备菜单点「断开」释放 USB，断开前请先保存截图。只在信任的电脑和站点授权。

- **多设备** 连接第一台后点「添加设备」，或从左上角设备列表加入另一台。每台手机独立操作、录制、截图和断开。点「单独查看」放大一台，点「返回多屏」恢复并排。点击画面后再用键盘。
- **输入方式** Redmi K30 系列默认使用 HID 单点触控和键盘，其他机型默认使用标准触控。只能看不能操作时，先断开该手机，再在设备列表选「HID 触控」重连。如果手机不支持 UHID，请改回「标准触控」。有 USB 序列号时浏览器会记住选择。
- **旋转** 左键让当前网页画面顺时针转 90°，不改变手机、原始截图和录屏方向。右键请求手机旋转，应用锁定方向时可能无效。
- **工具 → 截图** 可以直接导入图片，或连接后截取完整画面。框选后选择局部投屏，点击还原退出。手机方向或分辨率变化会重置选区。裁切仅影响本机显示和截图，录屏仍为全屏。
- **工具 → 手势** 只记录投屏区单指触控。回放前核对手机页面，按 Esc 停止。不会录入键盘文字。
- **工具 → 性能** 显示最近一分钟的浏览器渲染帧率、视频码率和跳过帧数。工具栏页可更改下一次连接的画质和常用按钮。
- **工具 → 输入** 可用电脑输入法输入中文并粘贴到手机，发送会覆盖手机剪贴板。

截图历史和手势仅保存在页面内存中，断开设备或刷新会清空。工具栏和画质偏好保存在浏览器中。当前版本仅本机 USB 视频，无音频、无线 ADB 或远程控制。

## 开发与发布

在 web 目录使用 Node.js 22 或 24，运行 `npm ci --ignore-scripts`、`npm test`、`npm run dev`。本地地址为 http://localhost:5173/MirrorDesk/ 。

运行 `npm run build`，将 dist 目录内容（含 .nojekyll 和许可文件）提交到 gh-pages 分支根目录。GitHub Pages 使用该分支。若仓库改名，请同步修改 vite.config.ts 的 base。

本目录改编自 PandaScrcpy，沿用上游 LICENSE 文件所附的 Apache-2.0。修改说明见 [NOTICE](public/NOTICE.txt)。手势、时间线和性能工具为独立实现，未使用 PANDAPERF 加强版代码。随附的 scrcpy-server-v3.3.3 来自 Genymobile，SHA-256 为 `7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0`。

HID 版单独按需加载。要重新生成它，使用 [scrcpy v3.3.3 源码](https://github.com/Genymobile/scrcpy/tree/v3.3.3)，从仓库根目录运行 `python direct_input/build_server.py <工具目录> --web <scrcpy-3.3.3源码目录>`。Windows 工具目录应包含 `jdk-21*/bin`、`sdk-platform/android-36` 和 `sdk-tools/android-16`（Build Tools 36）。普通网页构建直接使用仓库内的组件。
