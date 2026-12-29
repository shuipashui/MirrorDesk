<script setup lang="ts">
import { ref } from "vue";
import { useWorkbench, cursors } from "../workbench";
import { hidden } from "../studio";
const {
  sessions,
  cursor,
  columns,
  mouseNav,
  indicator,
  metrics,
  quality,
  camera,
} = useWorkbench();
const dialog = ref<HTMLDialogElement>(),
  page = ref("投屏显示");
const pages = {
  投屏显示: "mdi-monitor-dashboard",
  鼠标操作: "mdi-cursor-default-outline",
  侧栏与截图: "mdi-dock-right",
};
const tools = [
  "截图",
  "隐私模式",
  "旋转",
  "通知栏",
  "音量 + ",
  "音量 -",
  "电源",
];
function reset() {
  if (page.value === "投屏显示") {
    columns.value = "auto";
    quality.value = "normal";
    metrics.value = "no";
  }
  if (page.value === "鼠标操作") {
    cursor.value = "箭头";
    mouseNav.value = "yes";
    indicator.value = "no";
  }
  if (page.value === "侧栏与截图") {
    hidden.value = [];
    camera.value = "edit";
    sessions.value.forEach((s) => (s.sidebar.value = "on"));
  }
}
</script>
<template>
  <button
    class="entry"
    title="设置"
    aria-label="设置"
    @click="dialog.showModal()"
  >
    <v-icon size="18">mdi-cog-outline</v-icon><span>设置</span>
  </button>
  <dialog ref="dialog" aria-label="设置">
    <header>
      <strong>设置</strong
      ><button aria-label="关闭设置" @click="dialog.close()">
        <v-icon>mdi-close</v-icon>
      </button>
    </header>
    <div class="body">
      <nav>
        <button
          v-for="(icon, name) in pages"
          :key="name"
          :aria-pressed="page === name"
          @click="page = name"
        >
          <v-icon size="18">{{ icon }}</v-icon
          >{{ name }}
        </button>
      </nav>
      <section>
        <template v-if="page === '投屏显示'">
          <h3>多屏布局</h3>
          <p>自动按窗口大小和手机方向排列。窄窗口会减少列数。</p>
          <div class="options">
            <button
              v-for="n in ['auto', '1', '2', '3', '4']"
              :aria-pressed="columns === n"
              @click="columns = n"
            >
              {{ n === "auto" ? "自动" : n + " 列" }}
            </button>
          </div>
          <label
            ><input
              type="checkbox"
              v-model="metrics"
              true-value="yes"
              false-value="no"
            />在手机旁显示渲染帧率与视频码率</label
          >
          <h3>投屏画质</h3>
          <p>重新连接后生效。多台手机同时投屏时，可选择省流降低电脑负载。</p>
          <div class="options">
            <button
              v-for="([title, spec], key) in {
                economy: ['省流', '960 px · 30 fps'],
                normal: ['均衡', '1920 px · 30 fps'],
                fluid: ['流畅', '1920 px · 60 fps'],
              }"
              :aria-pressed="quality === key"
              @click="quality = key"
            >
              {{ title }}<small>{{ spec }}</small>
            </button>
          </div>
        </template>
        <template v-else-if="page === '鼠标操作'">
          <h3>投屏鼠标</h3>
          <p>移到选项上可预览，仅改变手机画面内的指针。</p>
          <div class="options">
            <button
              v-for="[name, css, icon] in cursors"
              :style="{ cursor: css }"
              :aria-pressed="cursor === name"
              @click="cursor = name"
            >
              <v-icon size="21">{{ icon }}</v-icon
              >{{ name }}
            </button>
          </div>
          <h3>辅助操作</h3>
          <label
            ><input
              type="checkbox"
              v-model="indicator"
              true-value="yes"
              false-value="no"
            />显示点击位置</label
          >
          <label
            ><input
              type="checkbox"
              v-model="mouseNav"
              true-value="yes"
              false-value="no"
            />右键返回，中键回桌面</label
          >
          <p>
            如需切换 HID 与标准触控，先断开该手机，再从设备列表选择输入方式。
          </p>
        </template>
        <template v-else>
          <h3>设备侧栏</h3>
          <p v-if="!sessions.length">连接后可为每台手机单独设置侧栏开关。</p>
          <label v-for="s of sessions" :key="s.id"
            ><input
              type="checkbox"
              v-model="s.sidebar.value"
              true-value="on"
              false-value="off"
            />{{ s.phone.name }} · {{ s.phone.serial }}</label
          >
          <h3>显示快捷按钮</h3>
          <div class="tools">
            <label v-for="name in tools"
              ><input
                type="checkbox"
                :checked="!hidden.includes(name)"
                @change="
                  hidden = hidden.includes(name)
                    ? hidden.filter((t) => t !== name)
                    : [...hidden, name]
                "
              />{{ name }}</label
            >
          </div>
          <h3>单击截图按钮</h3>
          <p>右键执行另一项操作。</p>
          <div class="options">
            <button :aria-pressed="camera === 'edit'" @click="camera = 'edit'">
              打开编辑器</button
            ><button :aria-pressed="camera === 'save'" @click="camera = 'save'">
              直接下载
            </button>
          </div>
        </template>
      </section>
    </div>
    <footer>
      <button @click="reset">恢复本页默认</button
      ><small>更改自动保存在此浏览器</small
      ><button class="primary" @click="dialog.close()">完成</button>
    </footer>
  </dialog>
</template>
<style scoped>
.entry,
header,
nav button,
footer,
.options,
label {
  display: flex;
  align-items: center;
  gap: 7px;
}
button {
  font-size: 13px;
  white-space: nowrap;
  border-radius: 9px;
  padding: 7px 10px;
  color: #22564e;
  font-weight: 550;
}
button:hover,
.entry {
  background: #edf5f2;
}
.entry:hover {
  background: #d9eee7;
}
dialog {
  margin: auto;
  border: none;
  width: min(740px, 96vw);
  max-height: 94dvh;
  overflow: auto;
  border-radius: 18px;
  color: #193e37;
  font-size: 14px;
  box-shadow: 0 20px 70px #05282236;
}
dialog::backdrop {
  background: #0a242968;
}
header,
footer {
  justify-content: space-between;
  padding: 10px 20px;
}
header {
  font-size: 18px;
  border-bottom: 1px solid #e0eae7;
}
.body {
  display: grid;
  grid-template-columns: 164px 1fr;
  min-height: 355px;
}
nav {
  padding: 18px 10px;
  background: #f5f9f8;
}
nav button {
  width: 100%;
  padding: 11px 13px;
  margin-bottom: 3px;
}
nav button[aria-pressed="true"] {
  background: #dceee9;
  color: #135b4e;
}
section {
  padding: 24px;
  min-width: 0;
}
h3 {
  font-size: 15px;
  margin-bottom: 8px;
}
h3:not(:first-child) {
  margin-top: 24px;
}
p,
footer small {
  font-size: 13px;
  color: #617773;
  line-height: 1.65;
  margin: 8px 0 12px;
}
label {
  margin: 8px 0;
  cursor: pointer;
  overflow-wrap: anywhere;
}
input {
  accent-color: #116856;
  width: 15px;
  height: 15px;
}
.tools {
  display: flex;
  gap: 0 18px;
  flex-wrap: wrap;
}
.options {
  flex-wrap: wrap;
}
.options button {
  background: #f3f7f6;
  border: 1px solid #e4eeeb;
  display: grid;
  justify-items: center;
  flex: 1;
  gap: 5px;
  padding: 12px 8px;
}
.options button:hover {
  border-color: #8dbfb2;
}
.options button[aria-pressed="true"] {
  background: #e2f4ee;
  color: #0d644f;
  border-color: #20896f;
}
footer {
  border-top: 1px solid #e0eae7;
}
.primary {
  background: #146e5b;
  color: white;
  padding: 8px 20px;
}
@media (max-width: 650px) {
  .entry span,
  footer small {
    display: none;
  }
  .body {
    display: block;
  }
  nav {
    display: flex;
    padding: 6px;
    overflow: auto;
  }
  nav button {
    padding: 8px;
    justify-content: center;
  }
  nav i {
    display: none;
  }
  section {
    padding: 15px;
  }
  .entry {
    padding: 7px;
  }
}
</style>
