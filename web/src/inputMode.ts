import type { AdbDaemonWebUsbDevice as Phone } from "@yume-chan/adb-daemon-webusb";
const modes = new WeakMap<USBDevice, string>();
export function inputMode(phone: Phone) {
  if (modes.has(phone.raw)) return modes.get(phone.raw);
  try {
    if (phone.raw.serialNumber)
      return localStorage.getItem("md:input:" + phone.serial) || "auto";
  } catch {}
  return "auto";
}
export function rememberMode(phone: Phone, mode: string) {
  modes.set(phone.raw, mode);
  try {
    if (phone.raw.serialNumber)
      localStorage.setItem("md:input:" + phone.serial, mode);
  } catch {}
}
