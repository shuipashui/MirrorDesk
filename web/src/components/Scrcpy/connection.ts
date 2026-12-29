// MirrorDesk Web: keep the failing stage so a rejected phone authorization
// never gets presented as a busy USB interface.
export type Stage = "list" | "choose" | "usb" | "auth" | "stream";

export function diagnose(error: unknown, stage: Stage) {
  const { name = "", message = "" } = (error ?? {}) as {
    name?: string;
    message?: string;
  };
  const detail = String(message || error || "").slice(0, 350);
  const issue = (kind: string, title: string, help: string) => ({
    kind,
    title,
    help,
    detail,
  });
  if (name === "SecurityError" || name === "NotAllowedError") {
    return issue(
      "permission",
      "浏览器未允许访问 USB",
      "检查地址栏中的网站权限，在 Chrome 或 Edge 中重新选择这台手机。",
    );
  }
  if (stage === "list")
    return issue(
      "list",
      "无法读取设备列表",
      "请检查网站的 USB 权限，然后刷新列表。",
    );
  if (stage === "choose")
    return issue(
      "choose",
      "未能选择手机",
      "解锁手机并开启 USB 调试，再选择设备。",
    );
  if (stage === "stream")
    return issue(
      "stream",
      "投屏已中断",
      "检查手机连接和调试授权，再重新连接。",
    );
  if (
    name === "NotFoundError" ||
    /disconnected|transfer was cancel|connection closed|device lost/i.test(
      detail,
    )
  ) {
    return issue(
      "lost",
      "手机已断开",
      "重新接好数据线，解锁手机后重试。不会自动切换到其他设备。",
    );
  }
  if (stage === "auth" || /authenticator|48545541/i.test(detail)) {
    return issue(
      "auth",
      name === "TimeoutError" ? "等待手机授权超时" : "ADB 授权未完成",
      "请解锁手机并允许 USB 调试。若没有弹窗，请重新插拔数据线后重试。",
    );
  }
  if (
    name === "NetworkError" ||
    /claimInterface|claim.*interface|busy|access denied|unable to open|in use/i.test(
      detail,
    )
  ) {
    return issue(
      "busy",
      "无法独占 USB 接口",
      "请关闭占用手机的其他网页或开发工具。使用 MirrorDesk 桌面版时，可点「切换到网页版」释放 USB。",
    );
  }
  return issue(
    "unknown",
    "USB 连接失败",
    "请检查数据线、USB 调试和设备驱动。可展开技术详情查看原因。",
  );
}

export function retryTarget<T extends { serial: string; raw: unknown }>(
  target: T,
  devices: T[],
) {
  const matches = devices.filter((d) => d.serial === target.serial);
  // Without a hardware serial, WebUSB falls back to vendor/product IDs.
  // Never choose between identical models by list order.
  return (
    matches.find((d) => d.raw === target.raw) ??
    (matches.length === 1 &&
    (target.raw as { serialNumber?: string })?.serialNumber
      ? matches[0]
      : undefined)
  );
}
