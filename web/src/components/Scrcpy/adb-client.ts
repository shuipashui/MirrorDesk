// Modified by MirrorDesk: isolated sessions, explicit USB ownership and abortable authorization.
import {
  AdbDaemonWebUsbDeviceManager,
  type AdbDaemonWebUsbDevice,
} from "@yume-chan/adb-daemon-webusb";
import AdbWebCredentialStore from "@yume-chan/adb-credential-web";
import { Adb, AdbDaemonTransport } from "@yume-chan/adb";

export class AdbClient {
  device?: Adb;
  serial?: string;
  name?: string;
  private usb?: AdbDaemonWebUsbDevice;
  private credentialStore = new AdbWebCredentialStore("MirrorDesk Web");

  get isSupportedWebUsb() {
    return !!AdbDaemonWebUsbDeviceManager.BROWSER;
  }
  get isConnected() {
    return !!this.device;
  }
  get deviceName() {
    return this.name;
  }
  get deviceSerial() {
    return this.serial;
  }

  async connect(
    target: AdbDaemonWebUsbDevice,
    signal: AbortSignal,
    onAuth: () => void,
  ) {
    if (this.usb) throw Error("当前会话仍在使用 USB");
    this.usb = target;
    let connection: Awaited<ReturnType<typeof target.connect>> | undefined;
    const cancel = () => {
      if (this.usb === target && target.raw.opened)
        void target.raw.close().catch(() => {});
    };
    try {
      signal.throwIfAborted();
      connection = await target.connect();
      signal.throwIfAborted();
      onAuth();
      signal.addEventListener("abort", cancel, { once: true });
      const transport = await AdbDaemonTransport.authenticate({
        serial: target.serial,
        connection,
        credentialStore: this.credentialStore,
      });
      this.device = new Adb(transport);
      signal.throwIfAborted();
      this.serial = target.serial;
      this.name = target.name ?? target.serial;
      return this.device;
    } catch (error) {
      // authenticate releases its stream locks but does not close USB.
      // A failed claimInterface can also leave raw.opened true without streams.
      if (connection && !this.device) {
        await Promise.allSettled([
          connection.readable.cancel(),
          connection.writable.abort(),
        ]);
      }
      await this.disconnect();
      throw signal.aborted ? signal.reason : error;
    } finally {
      signal.removeEventListener("abort", cancel);
    }
  }

  async disconnect() {
    const { device, usb } = this;
    this.device = undefined;
    this.serial = undefined;
    this.name = undefined;
    try {
      await device?.close().catch(() => {});
      if (usb?.raw.opened) await usb.raw.close().catch(() => {});
    } finally {
      this.usb = undefined;
    }
  }

  addUsbDevice() {
    return AdbDaemonWebUsbDeviceManager.BROWSER!.requestDevice();
  }
  getUsbDeviceList() {
    return AdbDaemonWebUsbDeviceManager.BROWSER!.getDevices();
  }
}

export default new AdbClient();
