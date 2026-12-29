// One invitation, one DTLS connection. The invitation secret stays in the URL fragment.
import { zlibSync, unzlibSync } from "fflate";
import { sendPicture, pictureReader } from "./shareFrames";
import type { DataConnection, Peer } from "peerjs";
const utf8 = new TextEncoder();
function pack(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}
function unpack(s: string) {
  if (!/^[A-Za-z0-9_-]{1,16000}$/.test(s)) throw Error("无效的配对信息");
  return Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) =>
    c.charCodeAt(0),
  );
}
export function token(size = 16) {
  return pack(crypto.getRandomValues(new Uint8Array(size)));
}
// PeerJS disallows consecutive separators in a broker ID.
export function brokerId(value: string) {
  return Array.from(unpack(value), (b) => b.toString(16).padStart(2, "0")).join(
    "",
  );
}
export function invitation(hash: string) {
  const m =
    /^#watch=(auto|lan)\.([a-z0-9_-]{22})\.([a-z0-9_-]{43})(?:\.([a-z0-9_-]{1,12000}))?$/i.exec(
      hash,
    );
  if (!m || (m[1] === "lan") !== !!m[4] || !["auto", "lan"].includes(m[1]))
    throw Error("邀请链接无效，请重新获取");
  return { lan: m[1] === "lan", id: m[2], secret: m[3], offer: m[4] };
}
export function privateHost(address: string) {
  if (/^[a-z0-9-]+\.local\.?$/i.test(address)) return true;
  if (/^(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):[a-f0-9:]*$/i.test(address))
    return true;
  if (!/^\d{1,3}(?:\.\d{1,3}){3}$/.test(address)) return false;
  const ip = address.split(".").map(Number);
  const [a, b] = ip;
  return (
    ip.every((x) => x < 256) &&
    (a === 10 ||
      (a === 192 && b === 168) ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 169 && b === 254))
  );
}
export function localSDP(s: string) {
  if (!s || s.length > 48000) throw Error("无效的局域网信息");
  const lines = s
    .split(/\r?\n/)
    .filter((l) => l && !l.startsWith("a=remote-candidates:"))
    .filter((l) => {
      if (!l.startsWith("a=candidate:")) return true;
      const p = l.split(/\s+/);
      return p[6] === "typ" && p[7] === "host" && privateHost(p[4]);
    });
  return (
    lines
      .map((l) => (l.startsWith("c=IN ") ? "c=IN IP4 0.0.0.0" : l))
      .join("\r\n") + "\r\n"
  );
}
function fingerprint(s: string) {
  const fingerprints = new Set(
    [...s.matchAll(/^a=fingerprint:sha-256 ([A-Fa-f0-9:]+)\r?$/gm)].map((x) =>
      x[1].toUpperCase(),
    ),
  );
  if (fingerprints.size !== 1) throw Error("无法核对连接身份");
  return [...fingerprints][0];
}
// Keep the same zlib wire format on browsers without CompressionStream.
export async function compact(s: string) {
  return pack(zlibSync(utf8.encode(s)));
}
export async function expand(s: string) {
  const bytes = unzlibSync(unpack(s), { out: new Uint8Array(48001) });
  if (bytes.length > 48000) throw Error("配对信息过长");
  return localSDP(new TextDecoder().decode(bytes));
}
export function supportIssue() {
  if (!window.isSecureContext || !window.crypto?.subtle)
    return "当前浏览器未启用安全连接，请用 Chrome 或 Edge 打开原始 HTTPS 邀请链接。";
  if (
    !window.RTCPeerConnection ||
    !RTCPeerConnection.prototype.createDataChannel
  )
    return "当前浏览器不支持或禁用了 WebRTC 数据通道。请用 Chrome 或 Edge 打开原始邀请链接。";
  return "";
}
export function connectionError(e: unknown) {
  if (e instanceof DOMException) {
    if (e.name === "NotAllowedError" || e.name === "SecurityError")
      return "浏览器阻止了点对点连接，请检查网络权限或改用 Chrome / Edge。";
    return (
      "浏览器无法完成配对（" +
      e.name +
      "），请使用 Chrome / Edge 重新打开邀请。"
    );
  }
  if (e instanceof Error && /^[\u4e00-\u9fff]/.test(e.message))
    return e.message;
  return "无法读取配对信息，请检查邀请链接是否完整，或重新创建邀请。";
}

type Handlers = {
  invite: (hash: string) => void;
  reply: (value: string) => void;
  connected: () => void;
  event: (data: any) => void;
  track: (track: MediaStreamTrack) => void;
  picture?: (image: Blob) => void;
  fail: (message: string) => void;
};
export function createLink(host: boolean, lan: boolean, events: Handlers) {
  let pc: RTCPeerConnection, channel: RTCDataChannel, peer: Peer;
  let closed = false,
    paired = false,
    pending = false,
    video = false,
    remoteIdentity = "",
    localIdentity = "";
  let id: string, secret: CryptoKey;
  let timeout: number, handshake: number;
  let signalBusy = false;
  function close() {
    if (closed) return;
    closed = true;
    clearTimeout(timeout);
    clearTimeout(handshake);
    channel?.close();
    pc?.close();
    peer?.destroy();
  }
  function fail(reason = "连接已断开，请重新创建邀请") {
    if (closed) return;
    close();
    events.fail(reason);
  }
  function picture(bytes: ArrayBuffer) {
    if (!host || closed || !paired) return false;
    try {
      return sendPicture(channel, bytes);
    } catch {
      fail();
      return false;
    }
  }
  function send(msg: unknown) {
    if (closed || !paired || channel.readyState !== "open") return;
    if (channel.bufferedAmount > (host ? 524288 : 131072)) {
      fail("网络拥堵，已停止分享");
      return;
    }
    try {
      channel.send(JSON.stringify(msg));
    } catch {
      fail();
    }
  }
  async function tag(text: string) {
    return pack(
      new Uint8Array(
        await crypto.subtle.sign("HMAC", secret, utf8.encode(text)),
      ),
    );
  }
  async function verify(text: string, sig: string) {
    return (
      typeof sig === "string" &&
      sig.length === 43 &&
      crypto.subtle.verify("HMAC", secret, unpack(sig), utf8.encode(text))
    );
  }
  // Bind proof of invitation to both certificates, independently of public signaling.
  async function opened() {
    if (closed) return;
    localIdentity = fingerprint(pc.localDescription.sdp);
    remoteIdentity = fingerprint(pc.remoteDescription.sdp);
    const proof = await tag(
      [id, host ? "host" : "guest", localIdentity, remoteIdentity].join("|"),
    );
    if (!closed) channel.send(JSON.stringify({ type: "proof", proof }));
  }
  function sdp(s: string) {
    return lan ? localSDP(s) : s;
  }
  async function beginVideo(stream: MediaStream) {
    if (!host || !paired || closed || video) return;
    video = true;
    pc.addTrack(stream.getVideoTracks()[0], stream);
    await pc.setLocalDescription(await pc.createOffer());
    if (!closed) send({ type: "video", sdp: sdp(pc.localDescription.sdp) });
  }
  async function receive(value: unknown) {
    if (closed) return;
    if (typeof value !== "string" || value.length > 48000) throw Error();
    const msg = JSON.parse(value);
    if (!msg || typeof msg.type !== "string") throw Error();
    if (!paired) {
      if (pending || msg.type !== "proof" || !remoteIdentity) throw Error();
      pending = true;
      if (
        !(await verify(
          [id, host ? "guest" : "host", remoteIdentity, localIdentity].join(
            "|",
          ),
          msg.proof,
        ))
      )
        throw Error();
      if (closed) return;
      paired = true;
      clearTimeout(timeout);
      clearTimeout(handshake);
      events.connected();
      return;
    }
    if (msg.type === "video" || msg.type === "answer") {
      if (
        signalBusy ||
        (host
          ? !video || msg.type !== "answer"
          : video || msg.type !== "video") ||
        fingerprint(msg.sdp) !== remoteIdentity
      )
        throw Error();
      signalBusy = true;
      if (host && pc.signalingState !== "have-local-offer") throw Error();
      try {
        await pc.setRemoteDescription({
          type: host ? "answer" : "offer",
          sdp: sdp(msg.sdp),
        });
        if (!host) {
          video = true;
          await pc.setLocalDescription(await pc.createAnswer());
          send({ type: "answer", sdp: sdp(pc.localDescription.sdp) });
        }
      } catch {
        // An unsupported video codec should not take down the authenticated data path.
        if (host) send({ type: "no-video" });
        else events.event({ type: "no-video" });
      }
      return;
    }
    if (value.length > 450) throw Error();
    events.event(msg);
  }
  function attach(dc: RTCDataChannel) {
    if (closed || channel) {
      dc.close();
      return;
    }
    channel = dc;
    dc.binaryType = "arraybuffer";
    const readPicture = pictureReader();
    if (peer) {
      // No more signaling via the broker, including video negotiation.
      peer.disconnect();
      pc.onicecandidate = null;
      pc.ontrack = null;
    }
    pc.addEventListener("track", (e) => {
      if (!host && paired && e.track.kind === "video") events.track(e.track);
      else e.track.stop();
    });
    pc.addEventListener("connectionstatechange", () => {
      if (["disconnected", "closed", "failed"].includes(pc.connectionState))
        fail();
    });
    dc.addEventListener("close", () => fail());
    dc.addEventListener("error", () => fail());
    // Preserve ordered delivery through async Web Crypto and SDP operations.
    let queue = Promise.resolve(),
      queued = 0;
    dc.addEventListener("message", (e) => {
      if (closed) return;
      if (e.data instanceof ArrayBuffer && paired && !host && events.picture) {
        try {
          const image = readPicture(e.data);
          if (image) events.picture(image);
        } catch {
          fail("兼容画面数据异常");
        }
        return;
      }
      if (
        ++queued > 64 ||
        typeof e.data !== "string" ||
        e.data.length > 48000
      ) {
        fail();
        return;
      }
      queue = queue
        .then(() => receive(e.data))
        .catch(() => fail("配对或通信校验失败，已关闭连接"))
        .finally(() => {
          queued--;
        });
    });
    const onOpen = () => {
      queue = opened().catch(() => fail());
    };
    if (dc.readyState === "open") onOpen();
    else dc.addEventListener("open", onOpen, { once: true });
  }
  async function localDescription() {
    await pc.setLocalDescription(
      host ? await pc.createOffer() : await pc.createAnswer(),
    );
    for (
      let i = 0;
      i < 50 && pc.iceGatheringState !== "complete" && !closed;
      i++
    )
      await new Promise((resolve) => setTimeout(resolve, 100));
    if (closed) throw Error();
    const text = localSDP(pc.localDescription.sdp);
    if (!text.includes("a=candidate:"))
      throw Error("未找到局域网地址，请使用自动连接");
    return compact(text);
  }
  function watchConnection() {
    handshake = window.setTimeout(
      () =>
        fail(
          lan
            ? "请确认两端在同一网络且允许设备互访"
            : "网络无法直连，请检查网络或尝试局域网配对",
        ),
      30000,
    );
  }
  async function answer(text: string) {
    if (!host || !lan || closed || pc.remoteDescription) return false;
    const [encoded, proof, ...extra] = text.trim().split(".");
    if (
      !encoded ||
      extra.length ||
      encoded.length > 12000 ||
      !(await verify(id + "|reply|" + encoded, proof))
    )
      return false;
    await pc.setRemoteDescription({
      type: "answer",
      sdp: await expand(encoded),
    });
    if (!paired) watchConnection();
    return true;
  }
  async function start(hash = "", turn?: RTCIceServer) {
    const issue = supportIssue();
    if (issue) throw Error(issue);
    const invite = host
      ? { id: token(), secret: token(32), offer: "" }
      : invitation(hash);
    id = invite.id;
    secret = await crypto.subtle.importKey(
      "raw",
      unpack(invite.secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["verify", "sign"],
    );
    if (closed) return;
    const prefix =
      "#watch=" + (lan ? "lan" : "auto") + "." + id + "." + invite.secret;
    timeout = window.setTimeout(() => fail("邀请已过期，请重新创建"), 300000);
    if (lan) {
      pc = new RTCPeerConnection({
        iceServers: [],
        bundlePolicy: "max-bundle",
      });
      if (host) {
        attach(pc.createDataChannel("md"));
        const encoded = await localDescription();
        if (!closed) events.invite(prefix + "." + encoded);
      } else {
        pc.ondatachannel = (e) => attach(e.channel);
        await pc.setRemoteDescription({
          type: "offer",
          sdp: await expand(invite.offer),
        });
        const encoded = await localDescription();
        if (!closed)
          events.reply(encoded + "." + (await tag(id + "|reply|" + encoded)));
      }
      return;
    }
    const { Peer } = await import("peerjs");
    if (closed) return;
    // Avoid PeerJS default relays. Only a host-supplied temporary TURN account is used.
    const iceServers: RTCIceServer[] = [
      {
        urls: ["stun:stun.cloudflare.com:3478", "stun:stun.l.google.com:19302"],
      },
    ];
    if (turn) iceServers.push(turn);
    const room = "md-" + brokerId(id) + "-v1";
    peer = new Peer(host ? room : "guest-" + brokerId(token()) + "-v1", {
      secure: true,
      config: { iceServers, bundlePolicy: "max-bundle" },
    });
    const accept = (conn: DataConnection) => {
      if (pc || closed || conn.serialization !== "raw") {
        conn.close();
        return;
      }
      pc = conn.peerConnection;
      conn.on("error", () => fail());
      conn.on("close", () => fail());
      conn.on("open", () => attach(conn.dataChannel));
      if (host) watchConnection();
    };
    peer.on("connection", (conn) => {
      if (host) accept(conn);
      else conn.close();
    });
    peer.on("call", (c) => c.close());
    peer.on("error", (err) => {
      if (channel) return;
      if (err.type === "peer-unavailable")
        fail("邀请已失效或对方已离线，请重新创建邀请");
      else fail("自动连接失败（" + err.type + "），可重试或使用局域网配对");
    });
    peer.on("disconnected", () => {
      if (!channel) fail("配对服务不可用，请尝试局域网配对");
    });
    handshake = window.setTimeout(
      () => fail("配对服务超时，请尝试局域网配对"),
      15000,
    );
    peer.on("open", () => {
      if (closed) return;
      clearTimeout(handshake);
      if (host) events.invite(prefix);
      else {
        watchConnection();
        accept(peer.connect(room, { serialization: "raw", reliable: true }));
      }
    });
  }
  return { start, answer, beginVideo, send, picture, close };
}
export type Link = ReturnType<typeof createLink>;
