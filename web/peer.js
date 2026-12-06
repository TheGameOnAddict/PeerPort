"use strict";

class PeerTransfer {
  constructor({ loadFile, openWriter, downloadBridge, formatSize, notify }) {
    this.loadFile = loadFile;
    this.openWriter = openWriter;
    this.downloadBridge = downloadBridge;
    this.formatSize = formatSize;
    this.notify = notify;
    this.element = (id) => document.getElementById("peer-" + id);
    this.shares = [];
    this.session = null;
    this.retryAnswer = false;
    this.maxFrame = 16 * 1024;
    this.blockSize = 1024 * 1024;
    this.window = 4 * 1024 * 1024;
    this.ackInterval = 256 * 1024;
    for (const [id, action] of [
      ["offer", () => this.offer()], ["answer", () => this.answer()],
      ["connect", () => this.connect()], ["save", () => this.save()],
      ["manager", () => this.openManagerLink()],
      ["manager-copy", () => this.copyManagerLink()],
      ["cancel", () => this.finish(this.session, "Transfer canceled.")],
      ["retry", () => this.retry()],
    ]) {
      this.element(id).addEventListener("click", () => this.run(action));
    }
    this.routes = [...document.querySelectorAll('input[name="ice-route"]')];
    const saved = localStorage.getItem("peerport.iceRoute") ||
      ({ false: "off", true: "first" }[localStorage.getItem("peerport.stun")] || "auto");
    (this.routes.find((input) => input.value === saved) || this.routes[0]).checked = true;
    const update = () => {
      this.route = this.routes.find((input) => input.checked).value;
      this.element("stun-address").hidden = this.element("stun-label").hidden = this.route === "off";
    };
    update();
    for (const input of this.routes) input.addEventListener("change", () => {
      update();
      localStorage.setItem("peerport.iceRoute", this.route);
    });
    const addresses = this.element("stun-address");
    addresses.value = localStorage.getItem("peerport.stunAddresses") ?? addresses.value;
    addresses.addEventListener("change", () => localStorage.setItem("peerport.stunAddresses", addresses.value));
    document.querySelectorAll("[data-copy-code]").forEach((button) => {
      button.addEventListener("click", async () => {
        const field = document.getElementById(button.dataset.copyCode);
        const latest = this.session?.pc.localDescription;
        if (latest) field.value = JSON.stringify({ ...latest.toJSON(), stun: Boolean(this.session.stun.length) });
        try {
          await navigator.clipboard.writeText(field.value);
          this.notify("Connection code copied");
        } catch {
          field.select();
        }
      });
    });
  }

  async run(action) {
    try {
      await action();
    } catch (error) {
      if (error.name === "AbortError") return;
      if (this.session) this.finish(this.session, error.message);
      else this.status(error.message);
    }
  }

  updateShares(shares) {
    const items = shares.map(({ id, name, size }) => ({ id, name, size }));
    if (JSON.stringify(this.shares) === JSON.stringify(items)) return;
    this.shares = items;
    const room = this.session;
    if (room?.role === "send" && room.file && !items.some((item) => item.id === room.file.id)) {
      this.finish(room, "The selected share was disabled or revoked.");
    }
    const select = this.element("share");
    const current = select.value;
    select.replaceChildren(...items.map((item) => new Option(item.name, item.id)));
    if (!items.length) select.add(new Option("No files shared", ""));
    if (items.some((item) => item.id === current)) select.value = current;
  }

  status(message, sent, total) {
    const label = this.element("progress-label");
    if (label.textContent !== message) label.textContent = message;
    if (total === undefined) return;
    const progress = this.element("progress");
    progress.max = Math.max(total, 1);
    progress.value = total ? sent : 1;
    progress.hidden = false;
  }

  stunServers(value) {
    const servers = value.split(/[\s,]+/).filter(Boolean);
    const valid = (url) => {
      const match = /^stun:(?:[a-z\d.-]+|\[[a-f\d:]+\])(?::(\d{1,5}))?$/i.exec(url);
      return url.length <= 256 && match && (!match[1] || (+match[1] > 0 && +match[1] <= 65535));
    };
    if (!servers.length || servers.length > 4 || !servers.every(valid)) {
      throw new Error("Enter one to four STUN addresses, such as stun:stun.l.google.com:19302.");
    }
    return servers;
  }

  async startRoom(role, signal, fallback = false, setup = null) {
    if (this.session || this.element("stun-notice").open) {
      throw new Error("Finish or cancel the current pairing first.");
    }
    if (!window.RTCPeerConnection) throw new Error("WebRTC is unavailable in this window.");
    signal?.throwIfAborted();
    const mode = setup?.mode ?? this.route;
    let stun = [];
    if (mode === "always" || mode === "first" || (fallback && ["auto", "ask"].includes(mode))) {
      const addresses = this.stunServers(setup ? setup.servers.join(", ") : this.element("stun-address").value);
      if (mode === "always") {
        stun = addresses;
      } else {
        this.element("stun-destinations").textContent = "This attempt will contact " + addresses.join(", ") + ".";
        if (await this.confirmStun(signal)) stun = addresses;
      }
    }
    signal?.throwIfAborted();
    const room = this.room(role, stun);
    room.route = mode;
    return room;
  }

  confirmStun(signal) {
    const dialog = this.element("stun-notice");
    dialog.returnValue = "cancel";
    return new Promise((resolve, reject) => {
      const abort = () => dialog.close("cancel");
      const choose = (event) => {
        const button = event.target.closest("button[value]");
        if (button) dialog.close(button.value);
      };
      dialog.addEventListener("click", choose);
      signal?.addEventListener("abort", abort, { once: true });
      dialog.addEventListener("close", () => {
        dialog.removeEventListener("click", choose);
        signal?.removeEventListener("abort", abort);
        if (dialog.returnValue === "cancel") reject(new DOMException("Pairing canceled.", "AbortError"));
        else resolve(dialog.returnValue === "with");
      }, { once: true });
      dialog.showModal();
    });
  }

  room(role, stun) {
    if (this.session) throw new Error("Cancel the current transfer before starting another.");
    const pc = new RTCPeerConnection({ iceServers: stun.length ? [{ urls: stun }] : [] });
    const room = { role, pc, stun, stop: new AbortController(), received: 0, sent: 0, acked: 0, lastAck: 0, queue: Promise.resolve() };
    this.session = room;
    this.lastGroup = null;
    this.element("retry").hidden = true;
    this.element("route").disabled = true;
    for (const id of ["offer", "answer", "stun-address", "share"]) this.element(id).disabled = true;
    this.element("cancel").hidden = false;
    this.element("progress").hidden = true;
    this.diagnostics(stun.length ? "Checking local addresses and STUN…" : "Checking local addresses…");
    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "failed") {
        if (room.finished) this.finish(room);
        else if (room.role === "receive" && !room.connected) {
          if (room.group) this.pairingFailed(room);
          else if (room.codeReady) this.status("Still waiting for the sender. Make sure they pasted the answer and clicked Connect.");
        } else this.pairingFailed(room);
      }
    });
    return room;
  }

  diagnostics(message) {
    const label = this.element("diagnostics");
    label.textContent = message;
    label.hidden = !message;
  }

  candidates(sdp) {
    const lines = sdp?.split(/\r?\n/).filter((line) => line.startsWith("a=candidate:")) || [];
    const direct = lines.filter((line) => !/\btyp relay\b/i.test(line));
    return { direct: direct.length, public: direct.filter((line) => /\btyp srflx\b/i.test(line)).length };
  }

  reportCandidates(room) {
    const local = this.candidates(room.pc.localDescription?.sdp);
    const remote = room.remoteCandidates;
    const discovered = room.stun.length ? `${local.public} public via STUN` : "STUN off";
    const peer = remote ? ` · Peer: ${remote.direct} candidates, ${remote.public} public via STUN` : "";
    this.diagnostics(`This device: ${local.direct} direct candidates, ${discovered}${peer}.`);
  }

  pairingFailed(room, routeAttempted = false) {
    if (this.session !== room) return;
    this.reportCandidates(room);
    if (room.connected) {
      this.finish(room, "The direct connection dropped during the transfer.");
      return;
    }
    if (room.group && room.role === "receive" && !room.groupAnswering && !routeAttempted) {
      this.finish(room, "The file owner hasn’t answered. Keep both apps open, check that the other person is online, then retry.");
      this.retryAction = () => room.retryGroup(false);
      this.element("retry").textContent = "Retry request";
      this.element("retry").hidden = false;
      return;
    }
    const offerStun = room.route !== "off" && !room.stun.length;
    const retry = room.retryGroup;
    room.onRouteFailure?.();
    this.finish(room, offerStun
      ? "No direct route connected. A retry with STUN can discover addresses your router exposes."
      : "No direct route connected. Use Reverse transfer if one device has a reachable address, or try another network.");
    if (room.group && !retry) return;
    this.retryAction = retry ? () => retry(offerStun) : async () => {
      if (room.role === "send") await this.offer(offerStun);
      else {
        this.retryAnswer = offerStun;
        this.status("Ask the sender for a fresh offer, then paste it and create a new answer.");
        this.element("remote-offer").select();
      }
    };
    this.element("retry").textContent = offerStun ? "Retry with STUN…" : "Retry pairing";
    this.element("retry").hidden = false;
  }

  async retry() {
    this.element("retry").hidden = true;
    try {
      await this.retryAction?.();
    } catch (error) {
      if (!this.session) this.element("retry").hidden = false;
      throw error;
    }
  }

  async waitForCode(room) {
    const { pc, stop } = room;
    if (pc.iceGatheringState !== "complete") {
      await new Promise((resolve) => {
        let firstUsable = null;
        const done = () => {
          clearTimeout(timer);
          clearInterval(probe);
          pc.removeEventListener("icegatheringstatechange", check);
          stop.signal.removeEventListener("abort", done);
          resolve();
        };
        const check = () => {
          if (pc.iceGatheringState === "complete") return done();
          const candidates = this.candidates(pc.localDescription?.sdp);
          if (room.stun.length ? candidates.public : candidates.direct) {
            firstUsable ??= performance.now();
            if (performance.now() - firstUsable >= 700) done();
          }
        };
        const timer = setTimeout(done, room.stun.length ? 16000 : 5000);
        const probe = setInterval(check, 150);
        pc.addEventListener("icegatheringstatechange", check);
        stop.signal.addEventListener("abort", done, { once: true });
      });
    }
    stop.signal.throwIfAborted();
    this.reportCandidates(room);
    if (!this.candidates(pc.localDescription?.sdp).direct) {
      this.pairingFailed(room);
      throw new DOMException("No candidates.", "AbortError");
    }
    return JSON.stringify({ ...pc.localDescription.toJSON(), stun: Boolean(room.stun.length) });
  }

  readCode(field, type) {
    return this.parseCode(this.element(field).value, type);
  }

  parseCode(value, type) {
    const code = value.trim().replace(/^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$/gi, "");
    let data;
    try {
      if (code.length > 200000) throw new Error();
      data = JSON.parse(code);
    } catch {
      throw new Error("Paste the complete " + type + " code.");
    }
    if (data?.type !== type || typeof data.sdp !== "string" || !data.sdp.startsWith("v=0")) {
      throw new Error("That code is not a PeerPort " + type + ".");
    }
    const sdp = data.sdp.replace(/^a=candidate:[^\r\n]*\btyp relay\b[^\r\n]*(?:\r?\n|$)/gmi, "");
    if (!this.candidates(sdp).direct) throw new Error("This code has no direct network candidates. Create a fresh code with STUN enabled.");
    return { type, sdp, stun: data.stun === true };
  }

  async offer(fallback = false) {
    const file = this.shares.find((item) => item.id === this.element("share").value);
    if (!file) throw new Error("Share a file first, then select it here.");
    const room = await this.startRoom("send", undefined, fallback);
    this.element("local-offer").value = await this.makeOffer(room, file);
    this.element("remote-answer").value = "";
    this.element("sender-codes").hidden = false;
    this.element("connect").disabled = false;
    this.status("Send the offer to the receiver, then paste their answer.");
  }

  async answer() {
    const offer = this.readCode("remote-offer", "offer");
    const room = await this.startRoom("receive", undefined, offer.stun || this.retryAnswer);
    this.retryAnswer = false;
    this.element("local-answer").value = await this.makeAnswer(room, offer);
    this.element("receiver-code").hidden = false;
    if (!room.file) this.status("Send the answer back to the sender.");
  }

  async connect() {
    const room = this.session;
    if (!room || room.role !== "send") return;
    let answer;
    try {
      answer = this.readCode("remote-answer", "answer");
    } catch (error) {
      this.status(error.message);
      return;
    }
    await this.applyAnswer(room, answer);
    this.element("connect").disabled = true;
  }

  async makeOffer(room, file) {
    room.file = file;
    this.status("Creating offer…");
    this.channel(room, room.pc.createDataChannel("peerport"));
    await room.pc.setLocalDescription(await room.pc.createOffer());
    return this.waitForCode(room);
  }

  async makeAnswer(room, offer) {
    room.remoteCandidates = this.candidates(offer.sdp);
    this.status("Creating answer…");
    room.pc.addEventListener("datachannel", (event) => this.channel(room, event.channel));
    await room.pc.setRemoteDescription(offer);
    await room.pc.setLocalDescription(await room.pc.createAnswer());
    const code = await this.waitForCode(room);
    room.codeReady = true;
    if (!room.connected) this.connectionTimer(room, room.group ? 45000 : 120000);
    return code;
  }

  async applyAnswer(room, answer) {
    await room.pc.setRemoteDescription(answer);
    room.remoteCandidates = this.candidates(answer.sdp);
    if (!room.connected) {
      this.reportCandidates(room);
      this.connectionTimer(room, 45000);
      this.status("Connecting directly…");
    }
  }

  connectionTimer(room, timeout) {
    clearTimeout(room.connectTimer);
    room.connectTimer = setTimeout(() => this.pairingFailed(room), timeout);
  }

  channel(room, channel) {
    if (this.session !== room || channel.label !== "peerport" || room.channel) {
      channel.close();
      return;
    }
    room.channel = channel;
    channel.binaryType = "arraybuffer";
    channel.bufferedAmountLowThreshold = this.window / 2;
    channel.addEventListener("bufferedamountlow", () => room.wake?.());
    channel.addEventListener("open", () => {
      room.connected = true;
      if (room.role === "send") {
        room.upload = { id: "peer:" + crypto.randomUUID(), created: Date.now() / 1000 };
      }
      clearTimeout(room.connectTimer);
      if (typeof room.pc.getStats === "function") {
        room.pc.getStats().then((stats) => {
          if (this.session !== room) return;
          const transport = [...stats.values()].find((item) => item.type === "transport" && item.selectedCandidatePairId);
          const pair = transport && stats.get(transport.selectedCandidatePairId);
          const local = pair && stats.get(pair.localCandidateId);
          this.diagnostics(local?.protocol ? `Direct peer route connected over ${local.protocol.toUpperCase()}.` : "Direct peer route connected.");
        }).catch(() => {});
      }
      if (room.role === "send") {
        this.message(room, { type: "file", name: room.file.name, size: room.file.size, manager: true });
        this.status("Connected. Waiting for the receiver to choose a download method.");
      }
    });
    channel.addEventListener("message", (event) => {
      room.queue = room.queue.then(() => {
        if (this.session === room) return this.receive(room, event.data);
      }).catch((error) => this.finish(room, error.message));
    });
    channel.addEventListener("close", () => this.finish(room, room.finished ? "" : "The peer disconnected."));
    channel.addEventListener("error", () => this.finish(room, "The peer connection was interrupted."));
  }

  message(room, data) {
    room.channel.send(JSON.stringify(data));
  }

  async receive(room, data) {
    if (typeof data !== "string") {
      if (room.bridge) return this.receiveBlock(room, data);
      if (!room.writer || room.received + data.byteLength > room.file.size || data.byteLength > this.maxFrame) {
        throw new Error("The peer sent unexpected file data.");
      }
      await room.writer.write(new Uint8Array(data));
      room.received += data.byteLength;
      if (room.received - room.lastAck >= this.ackInterval || room.received === room.file.size) {
        room.lastAck = room.received;
        this.message(room, { type: "ack", bytes: room.received });
        this.status("Receiving " + this.formatSize(room.received) + " of " + this.formatSize(room.file.size), room.received, room.file.size);
      }
      return;
    }
    if (data.length > 4000) throw new Error("The peer sent an invalid transfer message.");
    const message = JSON.parse(data);
    if (room.role === "receive" && message.type === "file" && !room.file) {
      if (typeof message.name !== "string" || !message.name || !Number.isSafeInteger(message.size) || message.size < 0) {
        throw new Error("The peer sent invalid file information.");
      }
      if (room.expected && (room.expected.name !== message.name || room.expected.size !== message.size)) {
        throw new Error("The selected group file has changed.");
      }
      room.file = { name: message.name, size: message.size };
      this.element("choices").hidden = false;
      this.element("save").hidden = false;
      this.element("manager").hidden = message.manager !== true;
      this.status("Ready to receive " + room.file.name + " · " + this.formatSize(room.file.size));
    } else if (room.role === "send" && message.type === "manager" && !room.started && !room.manager) {
      room.manager = true;
      room.pending = new Set();
      room.pullQueue = Promise.resolve();
      this.status("Download manager link ready on the receiver. Waiting for a request.");
    } else if (room.role === "send" && message.type === "pull" && room.manager) {
      this.scheduleBlock(room, message);
    } else if (room.role === "send" && message.type === "start" && !room.started && !room.manager) {
      room.started = true;
      this.sendFile(room).catch((error) => {
        if (error.name !== "AbortError") this.finish(room, error.message);
      });
    } else if (room.role === "send" && message.type === "ack" && room.started) {
      if (!Number.isSafeInteger(message.bytes) || message.bytes < room.acked || message.bytes > room.sent) {
        throw new Error("The peer reported invalid progress.");
      }
      room.acked = message.bytes;
      room.wake?.();
      this.status("Sending " + this.formatSize(room.acked) + " of " + this.formatSize(room.file.size), room.acked, room.file.size);
    } else if (room.role === "receive" && message.type === "done" && room.writer) {
      if (room.received !== room.file.size) throw new Error("The transfer ended before the entire file arrived.");
      await room.writer.close();
      room.writer = null;
      room.finished = true;
      this.status("Saved " + room.file.name, room.received, room.file.size);
      this.message(room, { type: "saved" });
    } else if (room.role === "send" && message.type === "saved" && room.sent === room.file.size) {
      room.finished = true;
      this.status("Sent " + room.file.name, room.sent, room.file.size);
      this.finish(room);
    } else {
      throw new Error("The peer sent an unexpected transfer message.");
    }
  }

  async save() {
    const room = this.session;
    if (!room?.file || room.writer || room.bridge || room.choosing) return;
    if (typeof window.showSaveFilePicker !== "function" && !window.go?.main?.Desktop?.ChooseSaveFile) {
      this.status("The file picker is unavailable. Use a download manager or open the desktop app.");
      return;
    }
    const button = this.element("save");
    room.choosing = true;
    button.disabled = true;
    this.element("manager").disabled = true;
    try {
      const name = room.file.name.replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").slice(0, 220);
      const writer = await this.openWriter(name || "download", room.file.size);
      if (!writer) return;
      if (room.stop.signal.aborted) {
        await writer.abort();
        return;
      }
      room.writer = writer;
      button.hidden = true;
      this.element("manager").hidden = true;
      this.status("Waiting for file data…", 0, room.file.size);
      this.message(room, { type: "start" });
    } finally {
      room.choosing = false;
      button.disabled = false;
      this.element("manager").disabled = false;
    }
  }

  async openManagerLink() {
    const room = this.session;
    if (!room?.file || room.writer || room.bridge || room.choosing) return;
    room.choosing = true;
    this.element("manager").disabled = true;
    this.element("save").disabled = true;
    try {
      const name = room.file.name.replace(/[\/\\\x00-\x1f\x7f]/g, "_").slice(0, 255);
      const bridge = await this.downloadBridge.open({ name, size: room.file.size });
      if (room.stop.signal.aborted) {
        await this.downloadBridge.close(bridge.id);
        return;
      }
      room.bridge = bridge;
      room.blocks = new Map();
      this.message(room, { type: "manager" });
      this.element("manager").hidden = true;
      this.element("save").hidden = true;
      this.element("manager-url").value = bridge.url;
      this.element("manager-link").hidden = false;
      this.status("Local download link ready.");
      this.forwardRequests(room).catch((error) => this.finish(room, error.message));
    } finally {
      room.choosing = false;
      this.element("manager").disabled = false;
      this.element("save").disabled = false;
    }
  }

  async copyManagerLink() {
    const field = this.element("manager-url");
    try {
      await navigator.clipboard.writeText(field.value);
      this.notify("Local download link copied");
    } catch {
      field.select();
    }
  }

  async forwardRequests(room) {
    while (!room.stop.signal.aborted) {
      const { blocks } = await this.downloadBridge.next(room.bridge.id);
      if (room.stop.signal.aborted) return;
      if (!blocks) throw new Error("The local download link has closed.");
      for (const { id, start, length } of blocks) {
        room.blocks.set(id, { data: new Uint8Array(length), used: 0 });
        this.message(room, { type: "pull", id, start, length });
      }
    }
  }

  async receiveBlock(room, data) {
    if (!(data instanceof ArrayBuffer) || data.byteLength <= 16 || data.byteLength > this.maxFrame) {
      throw new Error("The peer sent invalid download data.");
    }
    const frame = new Uint8Array(data);
    const id = new TextDecoder().decode(frame.subarray(0, 16));
    const block = room.blocks.get(id);
    const contents = frame.subarray(16);
    if (!block || block.used + contents.length > block.data.length) {
      throw new Error("The peer sent an unexpected download block.");
    }
    block.data.set(contents, block.used);
    block.used += contents.length;
    if (block.used === block.data.length) {
      room.blocks.delete(id);
      await this.downloadBridge.deliver(room.bridge.id, id, block.data, room.stop.signal);
      room.received += block.used;
      this.status("Delivered " + this.formatSize(room.received) + " to the download manager.");
    }
  }

  scheduleBlock(room, { id, start, length }) {
    if (typeof id !== "string" || !/^[a-f0-9]{16}$/.test(id) || room.pending.has(id) || room.pending.size >= 32
        || !Number.isSafeInteger(start) || !Number.isSafeInteger(length)
        || start < 0 || length < 1 || length > this.blockSize || start > room.file.size - length) {
      throw new Error("The peer requested an invalid download range.");
    }
    room.pending.add(id);
    room.pullQueue = room.pullQueue.then(async () => {
      room.stop.signal.throwIfAborted();
      const bytes = await this.loadRange(room, start, start + length);
      const header = new TextEncoder().encode(id);
      const payloadSize = this.maxFrame - header.length;
      for (let offset = 0; offset < bytes.length; offset += payloadSize) {
        while (room.channel.bufferedAmount >= this.window) {
          room.stop.signal.throwIfAborted();
          await new Promise((resolve) => { room.wake = resolve; });
        }
        room.stop.signal.throwIfAborted();
        const payload = bytes.subarray(offset, offset + payloadSize);
        const frame = new Uint8Array(header.length + payload.length);
        frame.set(header);
        frame.set(payload, header.length);
        room.channel.send(frame);
      }
      room.sent += length;
      this.status("Sent " + this.formatSize(room.sent) + " to the download manager.");
    }).catch((error) => this.finish(room, error.message)).finally(() => room.pending.delete(id));
  }

  async loadRange(room, first, end) {
    const unavailable = "The shared file is unavailable or changed. Create a new share and try again.";
    const range = end > first ? `bytes=${first}-${end - 1}` : "";
    const response = await this.loadFile(room.file.id, range, room.stop.signal, room.group);
    if (response.status !== (range ? 206 : 200) || Number(response.headers.get("Content-Length")) !== end - first
        || (range && response.headers.get("Content-Range") !== `bytes ${first}-${end - 1}/${room.file.size}`)) {
      await response.body?.cancel();
      throw new Error(unavailable);
    }
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes.length !== end - first) throw new Error(unavailable);
    return bytes;
  }

  async sendFile(room) {
    this.status("Sending " + room.file.name, 0, room.file.size);
    do {
      const first = room.sent;
      const end = Math.min(first + this.blockSize, room.file.size);
      const bytes = await this.loadRange(room, first, end);
      for (let offset = 0; offset < bytes.length; offset += this.maxFrame) {
        while (room.sent - room.acked >= this.window || room.channel.bufferedAmount >= this.window) {
          room.stop.signal.throwIfAborted();
          await new Promise((resolve) => { room.wake = resolve; });
        }
        room.stop.signal.throwIfAborted();
        const frame = bytes.subarray(offset, offset + this.maxFrame);
        room.channel.send(frame);
        room.sent += frame.length;
      }
    } while (room.sent < room.file.size);
    this.message(room, { type: "done" });
  }

  finish(room, message) {
    if (!room || this.session !== room) return;
    this.session = null;
    this.lastGroup = room.group?.id;
    clearTimeout(room.connectTimer);
    room.stop.abort();
    room.onFinish?.();
    room.wake?.();
    room.pc.close();
    if (room.writer) room.writer.abort().catch(() => {});
    if (room.bridge) this.downloadBridge.close(room.bridge.id).catch(() => {});
    this.element("route").disabled = false;
    for (const id of ["offer", "answer", "stun-address", "share"]) this.element(id).disabled = false;
    for (const id of ["cancel", "save", "manager", "manager-link", "choices", "sender-codes", "receiver-code"]) this.element(id).hidden = true;
    if (message) {
      this.element("progress").hidden = true;
      this.status(message);
    }
  }
}
