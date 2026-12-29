<script setup>
defineProps({ supported: Boolean });
defineEmits(["connect", "studio"]);
</script>
<template>
  <section>
    <div class="hero">
      <div class="intro">
        <small>MirrorDesk &nbsp; / &nbsp; WEB USB</small>
        <h1>把手机放到桌面上</h1>
        <p>
          用电脑键鼠操作 Android，直接在浏览器里截图、<br />对比画面和回放手势。USB
          画面在本机处理。
        </p>
        <button :disabled="!supported" @click="$emit('connect')">
          <v-icon start>mdi-usb</v-icon>连接手机
        </button>
        <button class="link" @click="$emit('studio')">打开截图工作台 ↗</button>
        <p v-if="!supported">
          当前环境缺少 WebUSB 或 WebCodecs，请使用桌面版 Chrome / Edge。
        </p>
      </div>
      <article>
        <div class="art">
          <svg
            viewBox="0 0 320 140"
            width="100%"
            height="145"
            fill="none"
            stroke="#13584f"
            stroke-width="3"
          >
            <rect x="66" y="15" width="170" height="104" rx="10" fill="#fff" />
            <path d="M150 119v12m-28 0h56" />
            <rect
              x="76"
              y="25"
              width="150"
              height="84"
              rx="5"
              fill="#afe1d2"
              stroke="none"
            />
            <path
              d="M76 92l40-41 35 31 22-23 53 40v10H76"
              fill="#409e89"
              stroke="none"
            />
            <circle cx="155" cy="46" r="10" fill="#fff5ca" stroke="none" />
            <rect x="201" y="40" width="56" height="94" rx="10" fill="white" />
            <path d="M221 47h16m-12 79h8" stroke-linecap="round" />
            <path d="M209 55h40v60h-40z" fill="#217565" stroke="none" />
            <path d="M218 76l11 15 11-15" stroke="#c8f7e7" />
          </svg>
        </div>
        <h3>首次连接</h3>
        <div
          v-for="(line, i) in [
            '开启手机开发者选项中的 USB 调试',
            '使用数据线连接，点击「连接手机」',
            '选择设备，在手机上允许调试',
          ]"
          :key="line"
        >
          <b>{{ i + 1 }}</b
          >{{ line }}
        </div>
        <details>
          <summary>找不到手机？</summary>
          解锁手机，换用支持数据传输的线缆。如果电脑端仍在使用 ADB，请先退出桌面投屏或开发工具。点击上方「选择设备」可刷新列表或重试。
        </details>
      </article>
    </div>
  </section>
</template>
<style scoped>
section {
  width: 100%;
  height: 100%;
  overflow: auto;
  display: flex;
  background: radial-gradient(ellipse at 80% 38%, #daf1e9, transparent 60%),
    #f6f9f8;
  color: #132f30;
}
.hero {
  margin: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: min(100%, 1050px);
  padding: 40px;
  gap: 32px;
}
small {
  font-weight: 700;
  letter-spacing: 2px;
  color: #176959;
}
h1 {
  font-size: clamp(30px, 4vw, 48px);
  letter-spacing: -0.04em;
  margin: 16px 0;
}
p,
details {
  color: #556968;
  line-height: 1.9;
  font-size: 15px;
}
button {
  margin-top: 28px;
  background: #156759;
  color: white;
  font-weight: 600;
  padding: 13px 22px;
  border-radius: 12px;
  font-size: 15px;
}
button:hover {
  background: #104f45;
  color: white;
}
button:disabled {
  opacity: 0.5;
}
.link {
  background: none;
  color: #156759;
}
article {
  width: 380px;
  max-width: 100%;
  padding: 18px 24px;
  background: white;
  border: 1px solid #dde9e6;
  border-radius: 24px;
  box-shadow: 0 24px 60px #164a4212;
  font-size: 14px;
}
.art {
  background: #eff8f5;
  border-radius: 14px;
  padding: 14px;
}
h3 {
  margin: 20px 0 12px;
}
b {
  display: inline-block;
  background: #eaf5f1;
  border-radius: 50%;
  text-align: center;
  width: 24px;
  line-height: 24px;
  margin: 6px 10px 6px 0;
  color: #156759;
}
details {
  border-top: 1px solid #edf1ef;
  margin-top: 12px;
  padding-top: 10px;
  font-size: 13px;
}
summary {
  cursor: pointer;
}
@media (max-width: 840px) {
  .hero {
    flex-direction: column;
    padding: 30px 15px;
  }
  .intro {
    text-align: center;
  }
  .art {
    display: none;
  }
  button {
    padding: 12px;
  }
}
</style>
