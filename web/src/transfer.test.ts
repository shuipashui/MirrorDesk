import { it, vi, expect } from "vitest";
import { createTransfer, availableName } from "./transfer";
import type { AdbClient } from "./components/Scrcpy/adb-client";
it("reserves unique names for existing and queued files", () => {
  const names = new Set(["log.txt"]);
  expect(availableName("Log.txt", names)).toBe("Log (1).txt");
  expect(availableName("LOG.txt", names)).toBe("LOG (2).txt");
  for (const bad of ["", "..", "../a", "a\\b"])
    expect(() => availableName(bad, names)).toThrow();
});
it("sends complete files in bounded chunks and always closes sync", async () => {
  const chunks: number[] = [];
  const sync = {
    readdir: async () => [],
    dispose: vi.fn(async () => {}),
    write: vi.fn(async ({ file }) => {
      const reader = file.getReader();
      for (;;) {
        const item = await reader.read();
        if (item.done) break;
        chunks.push(item.value.length);
      }
    }),
  };
  const t = createTransfer({
    device: { sync: async () => sync },
  } as unknown as AdbClient);
  await t.send([new File([new Uint8Array(131073)], "样例.bin")]);
  expect(chunks).toEqual([65536, 65536, 1]);
  expect(sync.write).toHaveBeenCalledWith(
    expect.objectContaining({ filename: "/sdcard/Download/样例.bin" }),
  );
  expect(t.percent.value).toBe(100);
  expect(sync.dispose).toHaveBeenCalledOnce();
});
