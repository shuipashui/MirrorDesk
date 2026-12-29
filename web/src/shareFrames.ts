// Fallback for browsers that negotiate a data channel but never play the video track.
// One JPEG per request, on the same authenticated ordered channel as control messages.
export const maxPicture = 384 * 1024;
const payload = 12 * 1024;
export const preferPictures = (ua: string) =>
  /Alook|MiuiBrowser|HeyTapBrowser|VivoBrowser|HuaweiBrowser|; wv\)/i.test(ua);

export function sendPicture(channel: RTCDataChannel, frame: ArrayBuffer) {
  if (
    !frame.byteLength ||
    frame.byteLength > maxPicture ||
    channel.readyState !== "open" ||
    channel.bufferedAmount > 32768
  )
    return false;
  const raw = new Uint8Array(frame);
  for (let offset = 0; offset < raw.length; offset += payload) {
    const chunk = raw.subarray(offset, offset + payload);
    const part = new Uint8Array(chunk.length + 1);
    part[0] = offset + chunk.length === raw.length ? 1 : 0;
    part.set(chunk, 1);
    channel.send(part);
  }
  return true;
}

export function pictureReader() {
  let parts: Uint8Array[] = [];
  let size = 0;
  return (packet: ArrayBuffer) => {
    const part = new Uint8Array(packet);
    if (
      part.length < 2 ||
      part.length > payload + 1 ||
      part[0] > 1 ||
      (part[0] === 0 && part.length !== payload + 1) ||
      size + part.length - 1 > maxPicture
    )
      throw Error("无效的画面数据");
    parts.push(part.subarray(1));
    size += part.length - 1;
    if (!part[0]) return;
    const blob = new Blob(parts, { type: "image/jpeg" });
    parts = [];
    size = 0;
    return blob;
  };
}

// The input is the already cropped and rotated surface, never the raw device frame.
export function createPictureSource(
  surface: HTMLCanvasElement,
  valid: () => boolean,
  send: (bytes: ArrayBuffer) => boolean,
) {
  let encoding = false,
    next = 0;
  const preview = document.createElement("canvas");
  const scale = Math.min(1, 960 / Math.max(surface.width, surface.height));
  preview.width = Math.max(1, Math.round(surface.width * scale));
  preview.height = Math.max(1, Math.round(surface.height * scale));
  const ctx = preview.getContext("2d", { alpha: false });
  async function encode(quality: number) {
    const image = await new Promise<Blob>((resolve) =>
      preview.toBlob(resolve, "image/jpeg", quality),
    );
    if (!image) throw Error("无法编码画面");
    return image;
  }
  return async () => {
    if (encoding || performance.now() < next || !valid()) return;
    encoding = true;
    next = performance.now() + 80;
    try {
      ctx.drawImage(surface, 0, 0, preview.width, preview.height);
      let image = await encode(0.72);
      if (image.size > maxPicture) image = await encode(0.45);
      const bytes = await image.arrayBuffer();
      if (valid()) send(bytes);
    } finally {
      encoding = false;
    }
  };
}
