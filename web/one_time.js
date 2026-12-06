"use strict";

class OneTimePage {
  constructor(groups, reverse) {
    this.groups = groups;
    this.reverse = reverse;
    this.role = "send";
    this.record = null;
    this.code = "";
    this.options = "";
    this.busy = false;
    this.el = (name) => document.getElementById("one-" + name);
    for (const role of ["send", "receive"]) {
      this.el(role).onclick = () => {
        this.role = role;
        this.el("code").value = "";
        this.el("error").textContent = "";
        this.render();
      };
    }
    this.el("code").oninput = () => this.render();
    this.el("share").onchange = () => this.render();
    this.el("go").onclick = () => this.run(() => this.connect());
    this.el("close").onclick = () => this.run(() => this.close());
    this.el("copy").onclick = async () => {
      try { await navigator.clipboard.writeText(this.code); showToast("One-time invite copied"); }
      catch { this.el("invite").select(); }
    };
    this.el("download").onclick = () => {
      if (this.file) void this.groups.download(this.record.id, this.file);
    };
    this.run(async () => this.save(await api("groups/current-transfer", {})));
  }

  async run(action) {
    if (this.busy) return;
    this.busy = true;
    this.el("error").textContent = "";
    this.render();
    try { await action(); }
    catch (error) { this.el("error").textContent = error.message; }
    finally {
      this.busy = false;
      this.render();
    }
  }

  save({ group, code }) {
    if (!group) return;
    this.groups.save(group);
    this.record = group;
    this.code = code || "";
    this.role = group.role === "primary" ? "send" : "receive";
    this.groups.poll();
  }

  route() {
    const value = this.el("code").value.trim();
    if (!value) return this.role === "send" ? "tor" : "";
    if (value.startsWith("peerport-transfer:") && this.role === "receive") return "tor";
    if (this.role === "send" && /^https?:\/\//i.test(value)) return "reverse";
    if (this.role === "receive" && /^(?:\{|\x60\x60\x60)/.test(value)) return "manual";
    return "unknown";
  }

  async connect() {
    const route = this.route();
    const value = this.el("code").value.trim();
    const share = this.el("share").value;
    if (route === "reverse") {
      this.reverse.get("share").value = share;
      this.reverse.get("remote-invite").value = value;
      location.hash = "peer/reverse-send";
      await this.reverse.command("send", "send", { id: share, invite: value });
      return;
    }
    if (this.groups.peer.session) throw new Error("Finish or cancel the current pairing first.");
    if (route === "manual") {
      this.groups.peer.element("remote-offer").value = value;
      location.hash = "peer/pair";
      await this.groups.peer.run(() => this.groups.peer.answer());
      return;
    }
    if (route !== "tor") throw new Error("Paste a complete one-time invite or use the manual pairing screen.");
    if (this.role === "receive") {
      const invite = await api("groups/inspect", { code: value });
      if (!invite.temporary) throw new Error("Paste a one-time transfer invite.");
    }
    const sending = this.role === "send";
    const transfer_setup = await this.groups.chooseSetup(null, "", sending ? "Create invite" : "Open invite", "Back", false, true);
    if (!transfer_setup) return;
    this.el("route-note").textContent = sending
      ? "Starting Tor and preparing your invite…"
      : "Connecting through Tor. Keep the sender’s PeerPort open…";
    this.save(await api(sending ? "groups/start-transfer" : "groups/join-transfer",
      sending ? { share, transfer_setup } : { code: value, transfer_setup }));
    this.el("code").value = "";
  }

  async close() {
    const id = this.record.id;
    const peer = this.groups.peer;
    if (peer.session?.group?.id === id) peer.finish(peer.session, "One-time transfer closed.");
    const pending = this.groups.pendingRequest;
    if (pending?.group.id === id) pending.stop.abort();
    await api("groups/close-transfer", { group: id });
    this.groups.groups.delete(id);
    this.groups.syncs.delete(id);
    this.record = null;
    this.code = "";
    this.file = null;
  }

  update(state) {
    this.state = state;
    const files = state.shares.filter((share) => share.enabled);
    const options = JSON.stringify(files.map(({id, name}) => [id, name]));
    if (this.options !== options) {
      this.options = options;
      const select = this.el("share");
      const selected = select.value;
      select.replaceChildren(...files.map((share) => new Option(share.name, share.id)));
      if (!files.length) select.add(new Option("Add a file in Shares first", ""));
      if (files.some((share) => share.id === selected)) select.value = selected;
    }
    this.render();
  }

  render() {
    const sending = this.role === "send";
    const current = this.record;
    const peer = this.groups.peer;
    const status = peer.element("shared-status");
    if (page === "peer" && peerMethod === "once" && status.parentElement.id === "peer-status-slot") {
      const active = peer.session ? peer.session.group?.id : peer.lastGroup;
      status.hidden = !current || active !== current.id;
    }
    for (const role of ["send", "receive"]) {
      const button = this.el(role);
      button.disabled = this.busy || Boolean(current);
      button.setAttribute("aria-pressed", String(role === this.role));
      button.classList.toggle("primary", role === this.role);
      button.classList.toggle("secondary", role !== this.role);
    }
    this.el("start").hidden = Boolean(current);
    this.el("live").hidden = !current;
    this.el("file-field").hidden = !sending;
    this.el("code-label").textContent = sending ? "Receive link from the other person (optional)" : "Invite or offer from the sender";
    const route = this.route();
    const recommended = ["public", "custom", "private"].includes(this.state?.scope);
    this.el("reverse").hidden = sending;
    this.el("reverse").textContent = recommended ? "Create a receive link" : "Use a reachable address";
    this.el("go").textContent = route === "reverse" ? "Send offer" : sending ? "Create one-time invite" : "Open invite";
    this.el("go").disabled = this.busy || !route || (sending && !this.el("share").value);
    this.el("code").disabled = this.busy;
    this.el("share").disabled = this.busy;
    if (!this.busy) {
      this.el("route-note").textContent = route === "reverse"
        ? "PeerPort will connect directly to the receiver. They approve the offer and choose where to save."
        : sending ? "Leave this blank to create a one-time Tor invite."
        : recommended ? "You can also create a receive link if the sender can reach your download address."
        : "Ask the sender to create a one-time invite, or paste their manual offer.";
    }
    this.el("close").disabled = this.busy;
    if (!current) return;
    const sync = this.groups.syncs.get(current.id);
    this.file = sync.files.find((item) => item.owner === current.friend);
    const accepted = sync.members.some((member) => member.id === current.friend) ||
      this.groups.groups.get(current.id)?.invites.some((invite) => invite.status === "used");
    this.el("invite-field").hidden = !this.code || accepted;
    this.el("invite").value = this.code;
    const progress = sync.torProgress;
    const message = sync.error || (sending
      ? accepted ? "Invite accepted. Keep PeerPort open while the recipient downloads." :
        progress != null && progress < 100 ? `Connecting to Tor · ${progress}%. Send the invite privately.` :
        "Send the invite privately. The recipient opens it in Peer Transfer. Tor may need a moment to publish the invite."
      : this.file ? `Ready to download · ${size(this.file.size)}` : "Waiting for the sender to make the file available…");
    if (this.el("progress").textContent !== message) this.el("progress").textContent = message;
    const button = this.el("download");
    button.hidden = !this.file;
    button.disabled = this.busy || Boolean(peer.session);
    button.textContent = this.file ? "Download " + this.file.name : "";
  }
}
