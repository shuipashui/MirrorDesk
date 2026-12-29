import { ref, shallowRef, watch } from "vue";
import { saveAs } from "file-saver";

export const hidden = ref([]);
try {
  const list = JSON.parse(localStorage.getItem("md:hidden"));
  if (Array.isArray(list)) hidden.value = list;
} catch {}
watch(
  hidden,
  (v) => {
    try {
      localStorage.setItem("md:hidden", JSON.stringify(v));
    } catch {}
  },
  { deep: true },
);
export function createStudio(state) {
  const shots = shallowRef([]);
  const selected = shallowRef();
  const notice = ref("");
  function clearShots() {
    shots.value.forEach((s) => URL.revokeObjectURL(s.url));
    shots.value = [];
    selected.value = null;
  }
  async function saveShot(blob, live = false, download = false, source = "") {
    const session = live ? state.scrcpy : null;
    const image = await createImageBitmap(blob);
    try {
      if (image.width * image.height > 16000000)
        throw Error("图片超过 1600 万像素");
      const area = live && download && state.region;
      if (area) {
        const [x, y, w, h] = area;
        const c = document.createElement("canvas");
        c.width = w;
        c.height = h;
        c.getContext("2d").drawImage(image, x, y, w, h, 0, 0, w, h);
        blob = await new Promise((resolve) => c.toBlob(resolve));
      }
      if (live && (!session || session !== state.scrcpy)) return;
      if (download) saveAs(blob, "MirrorDesk-" + Date.now() + ".png");
      const shot = {
        url: URL.createObjectURL(blob),
        source,
        time: new Date().toLocaleTimeString(),
        session: area ? null : session,
      };
      const list = [shot, ...shots.value];
      if (list.length > 12) URL.revokeObjectURL(list.pop().url);
      shots.value = list;
      selected.value = shot;
    } finally {
      image.close();
    }
  }

  const mode = ref("");
  const count = ref(0);
  let events = [],
    session,
    start,
    frame,
    token = 0;
  const size = () => [state.width, state.height, state.rotation].join("/");
  function stop() {
    token++;
    mode.value = "";
    if (events.length && events.at(-1).packet.action !== 1) {
      events = events.slice(
        0,
        events.findLastIndex((e) => e.packet.action === 1) + 1,
      );
      count.value = events.length;
    }
  }
  function reset() {
    stop();
    events = [];
    count.value = 0;
    session = null;
    state.region = undefined;
  }
  function begin() {
    stop();
    events = [];
    count.value = 0;
    session = state.scrcpy;
    frame = size();
    mode.value = "record";
  }
  function recordTouch(packet) {
    if (mode.value !== "record" || ![0, 1, 2].includes(packet.action)) return;
    if (session !== state.scrcpy || frame !== size() || events.length >= 4000) {
      stop();
      notice.value = "画面改变或达到上限，已停止录制";
      return;
    }
    const last = events.at(-1)?.packet;
    if (!last || last.action === 1) {
      if (packet.action !== 0) return;
    } else if (packet.pointerId !== last.pointerId || packet.action === 0)
      return;
    if (!events.length) start = performance.now();
    events.push({ packet, t: performance.now() - start });
    count.value = events.length;
  }
  async function replay() {
    if (!events.length || mode.value) return;
    const valid = () => session && session === state.scrcpy && frame === size();
    if (!valid()) {
      notice.value = "设备或方向已改变，请重新录制";
      return;
    }
    if (
      !confirm(
        "将在当前手机执行记录的点击与滑动。请核对页面，避免误操作。Esc 可停止。",
      )
    )
      return;
    const id = ++token,
      controller = session.controller,
      epoch = performance.now();
    mode.value = "play";
    let down;
    try {
      for (const { packet, t } of events) {
        while (id === token && t > performance.now() - epoch)
          await new Promise((r) =>
            setTimeout(
              r,
              Math.max(1, Math.min(60, t - performance.now() + epoch)),
            ),
          );
        if (id !== token || !valid() || document.hidden) break;
        await controller.injectTouch(packet);
        down = packet.action === 1 ? null : packet;
      }
    } catch {
      notice.value = "回放中断，请检查连接";
    } finally {
      if (down)
        try {
          await controller.injectTouch({
            ...down,
            action: 1,
            pressure: 0,
            buttons: 0,
          });
        } catch {}
      if (id === token) stop();
    }
  }
  return {
    hidden,
    shots,
    selected,
    notice,
    clearShots,
    saveShot,
    mode,
    count,
    stop,
    reset,
    begin,
    recordTouch,
    replay,
  };
}
