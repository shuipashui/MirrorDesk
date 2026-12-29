<script setup lang="ts">
import { ref, watch } from "vue";
import type { createSharing } from "../sharing";
import type { ScrcpyState } from "../components/Scrcpy/scrcpy-state";
const props = defineProps<{
  state: Pick<ScrcpyState, "region">;
  sharing: ReturnType<typeof createSharing>;
  busy?: boolean;
  desktop?: boolean;
}>();
const { sharing, state } = props;
const emit = defineEmits(["start"]);
const { phase, url, local, error, remaining } = sharing;

const lan = ref(false),
  qr = ref(""),
  pin = ref(""),
  reply = ref(""),
  copy = ref(false);
const relay = ref(""),
  user = ref(""),
  password = ref("");
const linkField = ref<HTMLInputElement>();
watch(
  url,
  async (value) => {
    qr.value = "";
    copy.value = false;
    if (!value || value.length > 2100) return;
    try {
      const { default: make } = await import("qrcode-generator");
      const q = make(0, "M");
      q.addData(value);
      q.make();
      if (url.value === value) qr.value = q.createDataURL(4, 16);
    } catch {}
  },
  { immediate: true },
);
function start() {
  error.value = "";
  if (props.busy) {
    error.value = "请先停止录制或自动化操作";
    return;
  }
  let turn: RTCIceServer;
  if (!lan.value && relay.value.trim()) {
    if (
      !/^turns?:[a-z0-9.-]+:\d{1,5}(\?transport=(udp|tcp))?$/i.test(
        relay.value.trim(),
      ) ||
      !user.value ||
      !password.value
    ) {
      error.value = "请填写有效的 TURN 地址、用户名和临时凭据";
      return;
    }
    turn = {
      urls: relay.value.trim(),
      username: user.value,
      credential: password.value,
    };
  }
  emit("start");
  pin.value = reply.value = password.value = "";
  sharing.start(lan.value, turn);
}
async function copyLink() {
  try {
    await navigator.clipboard.writeText(url.value);
    copy.value = true;
  } catch {
    linkField.value?.select();
    error.value = "请手动复制选中的邀请链接";
  }
}
</script>
<template>
  <section class="share">
    <div class="heading">
      <svg
        width="22"
        height="22"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        aria-hidden="true"
      >
        <path
          d="M3 10V4h18v15h-8M2 13a8 8 0 0 1 8 8M2 17a4 4 0 0 1 4 4M2 21h1"
        />
      </svg>
      <h2>远程分享</h2>
      <span>{{ state.region ? "仅当前选区" : "整台手机画面" }}</span>
    </div>
    <template v-if="phase === 'idle'">
      <p>
        邀请一位访客用手机或电脑观看。核对配对码后才会发送画面，控制需另行同意。
      </p>
      <div class="modes">
        <button :aria-pressed="!lan" @click="lan = false">
          <b>自动连接</b><span>同一 Wi-Fi 或跨网，扫码即可配对</span>
        </button>
        <button :aria-pressed="lan" @click="lan = true">
          <b>局域网手动配对</b><span>仅使用本地候选地址，需粘贴回执</span>
        </button>
      </div>
      <p v-if="lan">
        双方先打开网页。配对不使用公共信令、STUN
        或中继服务。请在可信网络中交换邀请与回执。
      </p>
      <template v-else>
        <p>
          通过 PeerJS 公共服务配对，使用 STUN
          尝试直连。服务和对方可能获知网络地址。跨网直连受限时可自备中继。
        </p>
        <details>
          <summary>可选 · 自有 TURN 中继</summary>
          <p>仅使用你信任的服务，凭据仅限本次连接。</p>
          <input
            aria-label="中继地址"
            v-model="relay"
            placeholder="turns:example.com:443"
            autocomplete="off"
          />
          <input
            aria-label="中继用户名"
            v-model="user"
            placeholder="用户名"
            autocomplete="off"
          />
          <input
            aria-label="中继密钥"
            v-model="password"
            type="password"
            placeholder="临时凭据"
            autocomplete="new-password"
          />
        </details>
      </template>
      <button class="primary" @click="start">创建一次性邀请</button>
    </template>
    <template v-else>
      <p class="clock">
        {{ local ? "局域网配对" : "自动连接" }} ·
        {{
          ["view", "control", "request"].includes(phase) ? "分享" : "邀请"
        }}剩余 {{ Math.floor(remaining / 60) }} 分 {{ remaining % 60 }} 秒
      </p>
      <p v-if="phase === 'preparing'">正在准备安全连接…</p>
      <div class="invite" v-if="phase === 'invited'">
        <img v-if="qr" :src="qr" alt="一次性邀请二维码" />
        <div>
          <b>用手机扫码，或把邀请链接发给访客</b>
          <p>链接包含配对密钥，请通过私密渠道发送，不要公开转发。</p>
          <div class="line">
            <input
              readonly
              ref="linkField"
              aria-label="邀请链接"
              :value="url"
              @focus="linkField.select()"
            /><button @click="copyLink">
              {{ copy ? "已复制" : "复制链接" }}
            </button>
          </div>
          <template v-if="local">
            <p>请访客复制回执并发给你。粘贴后开始局域网配对。</p>
            <div class="line">
              <input
                v-model="reply"
                maxlength="16000"
                autocomplete="off"
                placeholder="粘贴访客回执"
              /><button
                class="primary"
                :disabled="!reply.trim()"
                @click="sharing.answer(reply)"
              >
                配对
              </button>
            </div>
          </template>
        </div>
      </div>
      <template v-if="phase === 'confirm'">
        <h3>有访客申请观看</h3>
        <p>请向你邀请的人确认其屏幕上的 6 位配对码。输入错误将作废本次邀请。</p>
        <form class="line" @submit.prevent="sharing.approve(pin)">
          <input
            class="pin"
            v-model="pin"
            inputmode="numeric"
            pattern="[0-9]{6}"
            placeholder="六位配对码"
            maxlength="6"
            autocomplete="off"
          />
          <button class="primary" :disabled="!/^\d{6}$/.test(pin)">
            允许观看
          </button>
        </form>
      </template>
      <div v-if="phase === 'view'">
        <h3>正在分享 · 仅观看</h3>
        <p>
          一位访客已连接。关闭此面板后，仍可通过手机名称旁的分享按钮管理连接。
        </p>
      </div>
      <div v-if="phase === 'request'">
        <h3>访客申请操作这台手机</h3>
        <p>
          仅允许单指点击、滑动{{
            state.region ? "" : "和导航键"
          }}。对方可以在手机上执行实际操作，请只授权给可信的人。
        </p>
        <button class="primary" @click="sharing.allow">允许控制</button>
        <button @click="sharing.deny">拒绝</button>
      </div>
      <div v-if="phase === 'control'">
        <h3>访客正在控制手机</h3>
        <p>按 Esc 或点击本机投屏画面可立即收回控制。</p>
        <button class="primary" @click="sharing.deny">收回控制</button>
      </div>
      <button class="danger" @click="sharing.stop()">停止分享</button>
    </template>
    <p v-if="error" class="err" role="alert">{{ error }}</p>
    <p class="foot">
      每次分享最长 30 分钟。请隐藏敏感通知，对方可自行截图或录屏。{{
        desktop
          ? "切换选区或画质会收回控制权，停止投屏会结束分享。"
          : "更改选区、旋转画面或断开投屏会结束分享。"
      }}
    </p>
  </section>
</template>
<style scoped>
.share {
  max-width: 720px;
  margin: 10px auto;
  font-size: 14px;
  line-height: 1.6;
  color: #1b403a;
}
.heading,
.line,
.invite,
.modes {
  display: flex;
  align-items: center;
  gap: 10px;
}
h2 {
  font-size: 19px;
}
.heading span {
  font-size: 12px;
  margin-left: auto;
  background: #eaf4f2;
  padding: 4px 8px;
  border-radius: 6px;
}
p {
  margin: 12px 0;
  color: #47625b;
  white-space: normal;
}
details {
  margin-bottom: 16px;
}
summary {
  cursor: pointer;
}
button,
input {
  border-radius: 9px;
  padding: 9px 13px;
  background: #eef5f3;
  font-size: 14px;
  color: #164d41;
  min-width: 0;
}
button {
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}
button:hover {
  filter: brightness(0.95);
}
button:disabled {
  opacity: 0.5;
}
input {
  border: 1px solid #cbdedb;
  background: white;
  width: 100%;
  margin: 4px 0;
}
.modes button {
  flex: 1;
  text-align: left;
  border: 1px solid transparent;
  padding: 14px;
  white-space: normal;
}
.modes span {
  display: block;
  font-size: 12px;
  font-weight: 400;
  margin-top: 4px;
}
.modes [aria-pressed="true"] {
  border-color: #19866b;
  background: #e3f5ee;
}
.primary {
  background: #146c58;
  color: white;
}
.danger {
  margin-top: 18px;
  background: #feeeee;
  color: #aa3426;
}
.foot,
.clock {
  font-size: 12px;
  color: #647973;
}
.err {
  color: #a53528;
}
.invite > div {
  flex: 1;
  min-width: 0;
}
img {
  max-width: 235px;
  max-height: 235px;
  image-rendering: pixelated;
}
.pin {
  letter-spacing: 3px;
  max-width: 200px;
  font-weight: 600;
}
@media (max-width: 640px) {
  .invite,
  .modes {
    flex-direction: column;
  }
  .invite > div,
  .modes button {
    width: 100%;
  }
}
</style>
