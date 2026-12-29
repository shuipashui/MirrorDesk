// All coordinates are in the original, unrotated video frame.
export function fitFrame(
  width: number,
  height: number,
  cw: number,
  ch: number,
  rotation: number,
  region?: number[],
) {
  const [x, y, w, h] = region ?? [0, 0, width, height];
  const scale = Math.min(
    Math.max(1, cw - 6) / (rotation & 1 ? h : w),
    Math.max(1, ch - 6) / (rotation & 1 ? w : h),
  );
  const dx = ((width - w) / 2 - x) * scale,
    dy = ((height - h) / 2 - y) * scale;
  return {
    width: width * scale + "px",
    height: height * scale + "px",
    transform: `translate(-50%, -50%) rotate(${rotation * 90}deg) translate(${dx}px, ${dy}px)`,
    clipPath: region
      ? "inset(" +
        [y, width - x - w, height - y - h, x]
          .map((v) => v * scale + "px")
          .join(" ") +
        ")"
      : "",
  };
}

export function framePoint(
  u: number,
  v: number,
  width: number,
  height: number,
  rotation: number,
) {
  if (rotation & 1) [u, v] = [v, u];
  if (rotation === 2 || rotation === 3) u = 1 - u;
  if (rotation === 1 || rotation === 2) v = 1 - v;
  const pixel = (t: number, n: number) =>
    Math.max(0, Math.min(n - 1, Math.floor(t * n)));
  return { x: pixel(u, width), y: pixel(v, height) };
}

export function useHid(mode: string, ...names: (string | undefined)[]) {
  return (
    mode === "hid" ||
    (mode !== "sdk" &&
      names.some((n) =>
        /(?:\bk\s*30(?!\d)|redmik30(?!\d)|\blmi(?:pro)?\b)/i.test(
          (n ?? "").replaceAll("_", " "),
        ),
      ))
  );
}
