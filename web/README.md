# MirrorDesk Web

[打开网页版](https://shuipashui.github.io/MirrorDesk/) · [上游 PandaScrcpy](https://github.com/PandaTestGrid/PandaScrcpy/tree/bd0c4b718f4b1d44e585889388164c2ac1aff356)

用桌面 Chrome 或 Edge 打开网页，启用手机 USB 调试，连接数据线，选择手机并在手机上授权。桌面端与浏览器可能争用同一台手机的 ADB 接口。遇到 USB 占用时，先关闭使用同一设备的网页、桌面投屏和自动连接工具，再点「重试连接」。后台 ADB 可能在关闭窗口后继续运行，展开设备菜单中的占用提示可查看处理方法。使用完毕可在设备菜单点「断开」释放 USB，切换设备前请先保存截图。只在信任的电脑和站点授权。

- **工具 → 截图** 可以直接导入图片，或连接后截取完整画面。框选后选择局部投屏，点击还原退出。手机方向或分辨率变化会重置选区。裁切仅影响本机显示和截图，录屏仍为全屏。
- **工具 → 手势** 只记录投屏区单指触控。回放前核对手机页面，按 Esc 停止。不会录入键盘文字。
- **工具 → 性能** 显示最近一分钟的浏览器渲染帧率、视频码率和跳过帧数。工具栏页可更改下一次连接的画质和常用按钮。
- **工具 → 输入** 可用电脑输入法输入中文并粘贴到手机，发送会覆盖手机剪贴板。

截图历史和手势仅保存在页面内存中，断开设备或刷新会清空。工具栏和画质偏好保存在浏览器中。当前版本仅本机 USB 视频，无音频、无线 ADB 或远程控制。

## 开发与发布

在 web 目录使用 Node.js 22 或 24，运行 `npm ci --ignore-scripts`、`npm test`、`npm run dev`。本地地址为 http://localhost:5173/MirrorDesk/ 。

运行 `npm run build`，将 dist 目录内容（含 .nojekyll 和许可文件）提交到 gh-pages 分支根目录。GitHub Pages 使用该分支。若仓库改名，请同步修改 vite.config.ts 的 base。

本目录改编自 PandaScrcpy，沿用上游 LICENSE 文件所附的 Apache-2.0。修改说明见 [NOTICE](public/NOTICE.txt)。手势、时间线和性能工具为独立实现，未使用 PANDAPERF 加强版代码。随附的 scrcpy-server-v3.3.3 来自 Genymobile，SHA-256 为 `7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0`。
