import { expect, it, vi } from "vitest";
import {
  pictureReader,
  sendPicture,
  maxPicture,
  preferPictures,
} from "./shareFrames";
import { compact, expand, localSDP } from "./shareLink";
it("reassembles bounded frames and rejects malformed fragments", async () => {
  const original = new Uint8Array(131073).map((_, n) => n % 251);
  const read = pictureReader();
  const packets: Uint8Array[] = [];
  const data = {
    send: (packet: Uint8Array) => packets.push(packet),
    readyState: "open",
    bufferedAmount: 0,
  } as unknown as RTCDataChannel;
  expect(sendPicture(data, original.buffer)).toBe(true);
  expect(packets.length).toBeGreaterThan(1);
  const output = packets.map((p) => read(p.buffer)).filter(Boolean);
  expect(output).toHaveLength(1);
  expect(new Uint8Array(await output[0].arrayBuffer())).toEqual(original);
  expect(() => read(new Uint8Array([0, 2]).buffer)).toThrow();
  expect(sendPicture(data, new ArrayBuffer(maxPicture + 1))).toBe(false);
});
it("drops frames on congested channels and prefers images in stock browsers", () => {
  const data = {
    send: vi.fn(),
    readyState: "open",
    bufferedAmount: 64000,
  } as unknown as RTCDataChannel;
  expect(sendPicture(data, new ArrayBuffer(256))).toBe(false);
  expect(data.send).not.toHaveBeenCalled();
  for (const ua of ["Android Alook/15", "Android MiuiBrowser/13.6"])
    expect(preferPictures(ua)).toBe(true);
  expect(preferPictures("Chrome/125")).toBe(false);
});
it("pairs without CompressionStream and bounds the expanded description", async () => {
  vi.stubGlobal("CompressionStream", undefined);
  vi.stubGlobal("DecompressionStream", undefined);
  try {
    const input =
      "v=0\r\na=candidate:1 1 udp 12345 host.local 1234 typ host\r\n";
    expect(await expand(await compact(input))).toBe(localSDP(input));
    await expect(expand(await compact("a".repeat(49000)))).rejects.toThrow();
  } finally {
    vi.unstubAllGlobals();
  }
});
