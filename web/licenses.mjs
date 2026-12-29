import {
  readFileSync,
  writeFileSync,
  readdirSync,
  existsSync,
  copyFileSync,
} from "node:fs";
const out = process.argv[2] || "dist";
const lock = JSON.parse(readFileSync("package-lock.json"));
const texts = new Map();
for (const [dir, meta] of Object.entries(lock.packages)) {
  if (!dir || !existsSync(dir) || (meta.dev && !dir.includes("@yume-chan")))
    continue;
  const file = readdirSync(dir).find((name) =>
    /^licen[sc]e(\.\w+)?$/i.test(name),
  );
  const text = file
    ? readFileSync(dir + "/" + file, "utf8").trim()
    : meta.license || "";
  texts.set(text, [
    ...(texts.get(text) || []),
    dir.split("node_modules/").pop() + " " + meta.version,
  ]);
}
writeFileSync(
  out + "/third-party.txt",
  [...texts]
    .map(([body, names]) => names.join(", ") + "\n" + body)
    .join("\n\n")
    .replace(/[ \t]+$/gm, ""),
);
copyFileSync("LICENSE", out + "/LICENSE.txt");
if (out === "dist") writeFileSync("dist/.nojekyll", "");
