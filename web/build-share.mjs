import { build } from "vite";
import vue from "@vitejs/plugin-vue";
import { writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";

const outDir = "../tools/share";
await build({
  configFile: false,
  publicDir: false,
  plugins: [vue()],
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir,
    emptyOutDir: false,
    cssCodeSplit: false,
    lib: {
      entry: "src/desktop-host.ts",
      name: "MirrorDeskHost",
      formats: ["iife"],
      fileName: () => "host.js",
    },
    rollupOptions: {
      output: { inlineDynamicImports: true, assetFileNames: "host[extname]" },
    },
  },
});
writeFileSync(
  outDir + "/index.html",
  `<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:,"><title>远程分享 · MirrorDesk</title><link rel="stylesheet" href="/host.css">
<script defer src="/host.js"></script></head><body><div id="app"></div></body></html>
`,
);
execFileSync(process.execPath, ["licenses.mjs", outDir]);
