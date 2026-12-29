import { describe, it, expect, vi } from "vitest";
import { diagnose, retryTarget } from "./connection";
import { AdbClient } from "./adb-client";
import { AdbDaemonTransport } from "@yume-chan/adb";
import type { AdbDaemonWebUsbDevice } from "@yume-chan/adb-daemon-webusb";

vi.mock("@yume-chan/adb-credential-web", () => ({ default: class {} }));

describe("USB connections", () => {
  it("only treats transport errors at USB open as possible occupancy", () => {
    const network = new DOMException(
      "Unable to claim interface",
      "NetworkError",
    );
    expect(diagnose(network, "usb").kind).toBe("busy");
    expect(diagnose(network, "auth").kind).toBe("auth");
    expect(
      diagnose(new DOMException("denied", "SecurityError"), "usb").kind,
    ).toBe("permission");
    expect(diagnose(Error("The transfer was cancelled"), "usb").kind).toBe(
      "lost",
    );
    expect(diagnose(Error("unknown"), "usb").kind).toBe("unknown");
  });
  it("retry follows a hardware serial, never the first row or an ambiguous model", () => {
    const phone = (serial: string) => ({
      serial,
      raw: { serialNumber: serial },
    });
    const a = phone("one"),
      b = phone("two"),
      replacement = phone("one");
    expect(retryTarget(a, [b])).toBeUndefined();
    expect(retryTarget(a, [b, replacement])).toBe(replacement);
    expect(retryTarget(a, [phone("one"), replacement])).toBeUndefined();
    expect(retryTarget(phone(""), [phone("")])).toBeUndefined();
  });
  it("releases a half-opened device and preserves the original error for retry", async () => {
    const client = new AdbClient();
    const err = new DOMException("Unable to claim interface", "NetworkError");
    const raw = {
      opened: false,
      close: vi.fn(async () => {
        raw.opened = false;
      }),
    };
    const target = {
      raw,
      connect: async () => {
        raw.opened = true;
        throw err;
      },
    } as unknown as AdbDaemonWebUsbDevice;
    for (let i = 0; i < 2; i++)
      await expect(
        client.connect(target, new AbortController().signal, vi.fn()),
      ).rejects.toBe(err);
    expect(raw.close).toHaveBeenCalledTimes(2);
    expect(client.device).toBeUndefined();
  });
  it.each(["TimeoutError", "AbortError", "NotFoundError"])(
    "releases both streams on %s during authorization",
    async (name) => {
      const abort = new AbortController();
      const client = new AdbClient();
      const cancel = vi.fn(),
        stop = vi.fn();
      const raw = {
        opened: true,
        close: vi.fn(async () => {
          raw.opened = false;
        }),
      };
      const connect = async () => ({
        readable: { cancel },
        writable: { abort: stop },
      });
      const target = { raw, connect } as unknown as AdbDaemonWebUsbDevice;
      const auth = vi
        .spyOn(AdbDaemonTransport, "authenticate")
        .mockImplementationOnce(async () => {
          abort.abort(new DOMException("interrupted", name));
          throw Error("read failed");
        });
      try {
        await expect(
          client.connect(target, abort.signal, vi.fn()),
        ).rejects.toMatchObject({ name });
        expect(raw.opened).toBe(false);
        expect(cancel).toHaveBeenCalledOnce();
        expect(stop).toHaveBeenCalledOnce();
      } finally {
        auth.mockRestore();
      }
    },
  );
});
