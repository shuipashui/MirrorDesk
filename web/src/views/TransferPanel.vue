<script setup lang="ts">
import { useSession } from "../session";
import { ref } from "vue";
const { transfer } = useSession();
const { busy, stopping, percent, status, results } = transfer;
const over = ref(false);
function pick(e: Event) {
  const input = e.target as HTMLInputElement;
  void transfer.send(Array.from(input.files || []));
  input.value = "";
}
</script>
<template>
  <section>
    <label
      :class="{ over }"
      @dragover.prevent="over = true"
      @dragleave="over = false"
      @drop.prevent="
        over = false;
        transfer.send(Array.from($event.dataTransfer.files));
      "
    >
      <v-icon size="34">mdi-tray-arrow-down</v-icon>
      <b>拖入文件或点击选择</b>
      <input type="file" multiple hidden :disabled="busy" @change="pick" />
      文件保存在这台手机的 Download 目录。同名文件自动编号。
    </label>
    <p role="status">{{ status }}</p>
    <progress v-if="busy" max="100" :value="percent"></progress>
    <button v-if="busy" :disabled="stopping" @click="stopping = true">
      {{ stopping ? "将在当前文件完成后停止" : "完成当前文件后停止" }}
    </button>
    <p v-for="name in results" :key="name">✓ {{ name }}</p>
  </section>
</template>
<style scoped>
label {
  display: grid;
  justify-items: center;
  gap: 12px;
  padding: 40px 10px;
  cursor: pointer;
  background: #f1f8f5;
  border: 2px dashed #b3d3c9;
  border-radius: 14px;
  font-size: 13px;
  text-align: center;
}
label:hover,
.over {
  background: #d7f0e8;
}
b {
  font-size: 16px;
}
p,
button {
  font-size: 13px;
  margin-top: 10px;
  overflow-wrap: anywhere;
}
button {
  padding: 8px;
  border-radius: 8px;
  background: #edf3f1;
}
progress {
  width: 100%;
  accent-color: #106452;
}
</style>
