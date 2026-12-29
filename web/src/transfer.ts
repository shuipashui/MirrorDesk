import { ref, shallowRef } from "vue";
import { ReadableStream } from "@yume-chan/stream-extra";
import type { AdbClient } from "./components/Scrcpy/adb-client";

export const downloadDir = "/sdcard/Download";
export function availableName(name: string, used: Set<string>) {
  if (!name || name === "." || name === ".." || /[\\/\x00-\x1f]/.test(name))
    throw Error("无效文件名");
  const dot = name.lastIndexOf(".");
  const [base, ext] =
    dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
  let candidate = name;
  for (let i = 1; used.has(candidate.toLowerCase()); i++)
    candidate = base + " (" + i + ")" + ext;
  used.add(candidate.toLowerCase());
  return candidate;
}
export function createTransfer(client: AdbClient) {
  const busy = ref(false),
    percent = ref(0),
    status = ref(""),
    stopping = ref(false);
  const results = shallowRef<string[]>([]);
  async function send(files: File[]) {
    if (!files.length || busy.value || !client.device) return;
    const adb = client.device;
    busy.value = true;
    stopping.value = false;
    percent.value = 0;
    results.value = [];
    status.value = "正在检查下载目录";
    let done = 0;
    try {
      const sync = await adb.sync();
      try {
        const names = new Set(
          (await sync.readdir(downloadDir)).map((f) => f.name.toLowerCase()),
        );
        for (const file of files) {
          if (stopping.value || client.device !== adb) break;
          const filename = availableName(file.name, names);
          status.value = done + 1 + " / " + files.length + " · " + filename;
          percent.value = 0;
          let offset = 0;
          const stream = new ReadableStream<Uint8Array>({
            async pull(controller) {
              if (offset >= file.size) {
                controller.close();
                return;
              }
              const chunk = new Uint8Array(
                await file.slice(offset, offset + 65536).arrayBuffer(),
              );
              if (!chunk.length) throw Error("无法读取文件");
              offset += chunk.length;
              controller.enqueue(chunk);
              percent.value = Math.floor((offset / file.size) * 100);
            },
          });
          await sync.write({
            filename: downloadDir + "/" + filename,
            file: stream,
            permission: 0o644,
          });
          done++;
          results.value = [filename, ...results.value].slice(0, 30);
        }
        status.value =
          (done === files.length ? "已发送 " : "已停止，已发送 ") +
          done +
          " 个文件到 Download";
      } finally {
        await sync.dispose();
      }
    } catch (e) {
      status.value =
        "已发送 " + done + " 个，传输失败 · " + String(e).slice(0, 100);
    } finally {
      busy.value = false;
    }
  }
  return { busy, status, results, percent, stopping, send };
}
