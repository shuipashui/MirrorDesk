<!-- Modified by MirrorDesk: keep the USB picker and the connection lifecycle together. -->
<script setup lang="ts">
import { ref, shallowRef, computed, onMounted, onUnmounted } from "vue";
import type { AdbDaemonWebUsbDevice as Phone } from "@yume-chan/adb-daemon-webusb";
import client from "../Scrcpy/adb-client";
import { diagnose, retryTarget, type Stage } from "../Scrcpy/connection";
import recorder from "../Scrcpy/recorder";
import DeviceGuide from "./DeviceGuide.vue";

const emit = defineEmits(["pair-device", "update-connection-status"]);
const open = ref(false),
  refreshing = ref(false),
  copied = ref(false);
const phones = shallowRef<Phone[]>([]);
const active = shallowRef<Phone>(),
  target = shallowRef<Phone>();
const issue = ref<ReturnType<typeof diagnose>>();
const phase = ref<"idle" | "choose" | "usb" | "auth" | "closing">("idle");
const busy = computed(() => phase.value !== "idle");
const supported = client.isSupportedWebUsb && !!window.VideoDecoder;
let generation = 0,
  pending: AbortController | undefined,
  disposed = false;
const name = (d: Phone) => d.name || "Android 手机";
const same = (a?: Phone, b?: Phone) => !!a && a.raw === b?.raw;
const retryDevice = computed(
  () => target.value && retryTarget(target.value, phones.value),
);
const label = computed(() =>
  phase.value === "auth"
    ? "等待授权"
    : phase.value === "usb"
      ? "正在连接"
      : active.value
        ? name(active.value)
        : "选择设备",
);

function report(err: unknown, stage: Stage) {
  if (disposed) return;
  issue.value = diagnose(err, stage);
  copied.value = false;
  open.value = true;
}
async function refresh() {
  const id = ++generation;
  refreshing.value = true;
  try {
    const list = await client.getUsbDeviceList();
    if (id !== generation || disposed) return;
    phones.value = list;
    if (issue.value?.kind === "list") issue.value = undefined;
  } catch (e) {
    if (id === generation) report(e, "list");
  } finally {
    if (id === generation) refreshing.value = false;
  }
}
async function disconnect(reason?: unknown) {
  if (!active.value || busy.value) return;
  phase.value = "closing";
  const old = active.value;
  active.value = undefined;
  if (recorder.recording) {
    try {
      recorder.stopRecording();
    } catch (e) {
      console.warn("录制未能保存", e);
    }
  }
  emit("update-connection-status", false);
  try {
    await client.disconnect();
  } finally {
    phase.value = "idle";
    if (reason) {
      target.value = old;
      report(reason, "stream");
    } else {
      target.value = undefined;
      issue.value = undefined;
    }
    void refresh();
  }
}

async function connect(phone: Phone) {
  if (busy.value || !supported || disposed) return;
  if (active.value) {
    if (same(active.value, phone)) {
      open.value = false;
      return;
    }
    if (
      !window.confirm(
        "切换到 " +
          name(phone) +
          " 将断开当前投屏，并清空临时截图和手势。继续吗？",
      )
    )
      return;
    await disconnect();
  }
  issue.value = undefined;
  target.value = phone;
  phase.value = "usb";
  open.value = true;
  const controller = new AbortController();
  pending = controller;
  let stage: Stage = "usb";
  const timer = setTimeout(
    () =>
      controller.abort(new DOMException("USB / ADB timeout", "TimeoutError")),
    45000,
  );
  try {
    const adb = await client.connect(phone, controller.signal, () => {
      phase.value = "auth";
      stage = "auth";
    });
    if (disposed) {
      await client.disconnect();
      return;
    }
    active.value = phone;
    open.value = false;
    emit("pair-device", phone);
    emit("update-connection-status", true);
    const lost = () => {
      if (client.device === adb && !disposed)
        void disconnect(Error("ADB disconnected"));
    };
    adb.disconnected.then(lost, lost);
  } catch (error) {
    if ((error as Error)?.name !== "AbortError") report(error, stage);
  } finally {
    clearTimeout(timer);
    pending = undefined;
    phase.value = "idle";
  }
}

async function handleAddDevice() {
  if (busy.value) {
    open.value = true;
    return;
  }
  if (!supported) {
    open.value = true;
    return;
  }
  phase.value = "choose";
  let phone: Phone | undefined;
  try {
    phone = await client.addUsbDevice();
  } catch (error) {
    report(error, "choose");
  } finally {
    phase.value = "idle";
  }
  if (phone) {
    if (!phones.value.some((d) => same(d, phone)))
      phones.value = [...phones.value, phone];
    void refresh();
    await connect(phone);
  }
}
function unplug(event: USBConnectionEvent) {
  if (event.device === target.value?.raw && pending) {
    pending.abort(new DOMException("Device disconnected", "NotFoundError"));
  }
  if (event.device === active.value?.raw)
    void disconnect(Error("USB disconnected"));
  void refresh();
}
function openMenu() {
  open.value = true;
}
function streamFailure(reason: string) {
  void disconnect(Error(reason));
}
async function copyCommand() {
  try {
    await navigator.clipboard.writeText("adb kill-server");
    copied.value = true;
  } catch {
    issue.value && (issue.value.detail = "复制失败，请手动选择命令文本。");
  }
}
onMounted(() => {
  if (!supported) return;
  navigator.usb.addEventListener("connect", refresh);
  navigator.usb.addEventListener("disconnect", unplug);
  void refresh();
});
onUnmounted(() => {
  disposed = true;
  navigator.usb?.removeEventListener("connect", refresh);
  navigator.usb?.removeEventListener("disconnect", unplug);
  pending?.abort();
  if (active.value) void client.disconnect();
});
defineExpose({ handleAddDevice, openMenu, streamFailure });
</script>
<template>
  <v-menu
    v-model="open"
    :close-on-content-click="false"
    location="bottom start"
    :offset="8"
    :width="400"
    :content-props="{ class: 'md-usb-menu' }"
    max-width="calc(100vw - 24px)"
    transition="slide-y-transition"
  >
    <template #activator="{ props }">
      <button v-bind="props" class="trigger">
        <v-icon size="17">mdi-cellphone-link</v-icon>
        <span>{{ label }}</span>
        <i class="dot" :class="{ live: active, waiting: busy || issue }"></i>
        <v-icon size="16">mdi-chevron-down</v-icon>
      </button>
    </template>
    <div class="picker" @keydown.esc="open = false">
      <header>
        <strong>USB 设备</strong>
        <button
          class="icon"
          :disabled="!supported || refreshing || busy"
          aria-label="刷新设备"
          title="刷新设备"
          @click="refresh"
        >
          <v-icon size="18" :class="{ 'mdi-spin': refreshing }"
            >mdi-refresh</v-icon
          >
        </button>
        <DeviceGuide />
        <button
          class="icon"
          title="关闭"
          aria-label="关闭设备菜单"
          @click="open = false"
        >
          <v-icon size="18">mdi-close</v-icon>
        </button>
      </header>
      <div v-if="!supported" class="hint">
        请用桌面版 Chrome 或 Edge 打开 HTTPS 页面，并允许 USB 访问。
      </div>
      <div
        v-else-if="phase === 'usb' || phase === 'auth'"
        class="hint"
        role="status"
      >
        <b>{{
          phase === "auth" ? "请在手机上允许 USB 调试" : "正在打开 USB 接口"
        }}</b>
        <p>
          {{ target && name(target) }} ·
          {{
            phase === "auth" ? "解锁手机并确认授权弹窗。" : "请保持数据线连接。"
          }}
        </p>
        <button class="link" @click="pending?.abort()">取消连接</button>
      </div>
      <div v-else-if="issue" class="hint warning" role="alert">
        <b
          ><v-icon size="18">mdi-alert-circle-outline</v-icon>
          {{ issue.title }}</b
        >
        <p v-if="target && !active && issue.kind !== 'list'" class="target">
          {{ name(target) }} · {{ target.serial }}
        </p>
        <p>{{ issue.help }}</p>
        <details v-if="issue.kind === 'busy'">
          <summary>已退出桌面版，仍无法连接？</summary>
          <p>
            后台 ADB 可能仍占用
            USB。先保存工作并关闭自动连接工具。如果电脑已安装
            ADB，可在终端手动执行以下命令。
          </p>
          <strong>这会断开所有手机的 ADB 调试和投屏。</strong>
          <div class="command">
            <code>adb kill-server</code
            ><button @click="copyCommand">
              {{ copied ? "已复制" : "复制命令" }}
            </button>
          </div>
          <p>
            若仍失败，请重新插拔数据线，确认 Windows 已安装手机的 ADB 驱动。
          </p>
        </details>
        <details v-if="issue.detail">
          <summary>技术详情</summary>
          <p>{{ issue.detail }}</p>
        </details>
        <button v-if="issue.kind === 'list'" class="primary" @click="refresh">
          重新读取
        </button>
        <button
          v-else-if="retryDevice && !active"
          class="primary"
          :disabled="busy"
          @click="connect(retryDevice)"
        >
          重试连接
        </button>
        <button
          v-else-if="!active"
          class="primary"
          :disabled="busy"
          @click="handleAddDevice"
        >
          重新选择手机
        </button>
      </div>
      <div class="list">
        <div
          v-for="(phone, index) in phones"
          :key="phone.serial + ':' + index"
          class="phone"
          :class="{ current: same(active, phone) }"
        >
          <button class="phone-main" :disabled="busy" @click="connect(phone)">
            <span class="glyph"><v-icon size="21">mdi-cellphone</v-icon></span>
            <span class="info"
              ><strong>{{ name(phone) }}</strong
              ><small>{{ phone.serial }}</small></span
            >
            <span v-if="!same(active, phone)" class="status">{{
              same(target, phone) && busy ? "连接中" : active ? "切换" : "连接"
            }}</span>
          </button>
          <button
            v-if="same(active, phone)"
            class="link"
            :disabled="busy"
            @click="disconnect()"
          >
            断开
          </button>
        </div>
        <p v-if="supported && !phones.length && !issue && !busy" class="empty">
          {{
            refreshing
              ? "正在查找手机…"
              : "暂无已授权的手机。开启 USB 调试并接入数据线。"
          }}
        </p>
      </div>
      <footer v-if="supported">
        <button class="add" :disabled="busy" @click="handleAddDevice">
          <v-icon size="17">mdi-plus</v-icon> 添加 USB 设备
        </button>
      </footer>
    </div>
  </v-menu>
</template>
<style scoped>
.trigger,
.picker button,
header,
.phone,
.command,
.glyph {
  display: flex;
  align-items: center;
  gap: 8px;
}
.trigger,
.picker {
  color: #193b37;
  font-size: 13px;
  background: white;
  border: 1px solid #dce7e4;
}
.trigger {
  max-width: min(100%, 264px);
  padding: 6px 10px;
  border-radius: 10px;
  font-weight: 550;
}
.trigger span,
.info strong,
.info small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trigger .dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #adbab9;
}
.trigger .dot.live {
  background: #149978;
}
.trigger .dot.waiting {
  background: #db9227;
}
.picker {
  overflow: auto;
  overscroll-behavior: contain;
  max-height: calc(100dvh - 78px);
  border-radius: 18px;
  box-shadow: 0 14px 42px #143f3721;
  line-height: 1.6;
}
header {
  padding: 12px 14px 10px 18px;
  gap: 3px;
}
header strong {
  margin-right: auto;
  font-size: 15px;
}
button {
  cursor: pointer;
  transition: background-color 0.14s;
}
button:disabled {
  opacity: 0.55;
  cursor: default;
}
.icon,
.link,
.status,
.picker :deep(.dd-icon-btn) {
  color: #26675c;
  border-radius: 8px;
  padding: 6px;
  flex-shrink: 0;
}
.icon:hover,
.link:hover,
.phone-main:hover,
.trigger:hover,
.add:hover {
  background: #eef6f4;
}
.list {
  padding: 0 10px;
}
.phone-main {
  flex: 1;
  min-width: 0;
  border-radius: 12px;
  padding: 10px;
  text-align: left;
}
.phone {
  border-radius: 12px;
}
.phone.current {
  background: #eef8f5;
  padding-right: 8px;
}
.info {
  min-width: 0;
  flex: 1;
}
.info strong,
.info small {
  display: block;
}
.info strong {
  font-size: 14px;
}
.info small {
  color: #647b77;
  letter-spacing: 0.3px;
  font-size: 12px;
}
.glyph {
  background: #eef5f3;
  padding: 9px;
  color: #337b6a;
  border-radius: 10px;
}
.empty {
  padding: 12px 10px;
  color: #536b67;
}
.hint {
  margin: 0 13px 10px;
  border-radius: 12px;
  background: #eff9f6;
  padding: 14px;
  overflow-wrap: anywhere;
}
.warning {
  color: #70491b;
  background: #fff7e8;
}
.hint b {
  font-size: 14px;
}
.hint p {
  margin: 6px 0;
}
summary {
  cursor: pointer;
  margin-top: 6px;
  font-weight: 550;
}
.command {
  margin: 8px 0;
  background: white;
  padding: 6px 9px;
  justify-content: space-between;
  border-radius: 8px;
}
.command code {
  user-select: all;
}
.command button {
  font-weight: 600;
}
.primary,
.add {
  justify-content: center;
  border-radius: 9px;
  padding: 8px 14px;
  font-weight: 600;
}
.primary {
  margin-top: 12px;
  background: #156759;
  color: white;
}
.primary:hover {
  background: #105348;
}
footer {
  padding: 10px 14px 14px;
}
.add {
  width: 100%;
  background: #f0f7f4;
  color: #156759;
}
.target {
  font-weight: 600;
}
@media (max-width: 560px) {
  :global(.md-usb-menu.v-overlay__content) {
    left: 12px !important;
    right: 12px !important;
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
  }
}
</style>
