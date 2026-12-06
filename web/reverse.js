"use strict";

class ReversePage {
  constructor({ api, refresh, formatSize, notify }) {
    this.api = api;
    this.refresh = refresh;
    this.formatSize = formatSize;
    this.notify = notify;
    this.get = (name) => document.getElementById("reverse-" + name);
    this.choices = "";
    this.busy = new Set();
    this.choosing = false;
    this.get("invite").addEventListener("click", () => this.command("receive", "invite"));
    this.get("cancel-receive").addEventListener("click", () => this.command("receive", "cancel-receive"));
    this.get("resume").addEventListener("click", () => this.command("send", "resume"));
    this.get("cancel-send").addEventListener("click", () => this.command("send", "cancel-send"));
    this.get("approve").addEventListener("click", () => this.approve());
    this.get("copy").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(this.get("invite-url").value);
        this.notify("Receive invite copied");
      } catch {
        this.get("invite-url").select();
      }
    });
    this.get("send-form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.command("send", "send", {
        id: this.get("share").value, invite: this.get("remote-invite").value
      });
    });
  }

  async command(role, action, payload = {}) {
    if (this.busy.has(role)) return;
    this.get(role + "-error").textContent = "";
    this.busy.add(role);
    this.render(this.state);
    try {
      await this.api("reverse/" + action, payload);
      await this.refresh();
    } catch (error) {
      this.get(role + "-error").textContent = error.message;
    } finally {
      this.busy.delete(role);
      this.render(this.state);
    }
  }

  async approve() {
    const offer = this.state.reverse?.receive;
    if (this.choosing || !offer || offer.stage !== "offered") return;
    this.choosing = true;
    this.render(this.state);
    try {
      const picker = window.go?.main?.Desktop?.ChooseSaveFile;
      const suggested = offer.name.replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").slice(0, 220);
      const destination = picker ? await picker(suggested || "download") : this.get("save-path").value;
      if (!destination && picker) return;
      if (!destination.trim()) throw new Error("Enter an absolute save path.");
      await this.command("receive", "approve", { destination });
    } catch (error) {
      this.get("receive-error").textContent = error.message;
    } finally {
      this.choosing = false;
      this.render(this.state);
    }
  }

  progress(role, transfer) {
    const element = this.get(role + "-progress");
    const stages = role === "receive" ? ["receiving", "ready", "done"] : ["sending", "recovering", "interrupted", "done"];
    element.hidden = !transfer || !stages.includes(transfer.stage);
    if (element.hidden) return;
    element.max = Math.max(transfer.size, 1);
    element.value = transfer.stage === "done" ? element.max : transfer.bytes;
  }

  describe(role, entry) {
    if (!entry) return "";
    const { stage, name, size, bytes, message } = entry;
    if (message) return message + (bytes ? " " + this.formatSize(bytes) + " transferred." : "");
    const count = this.formatSize(bytes) + " of " + this.formatSize(size);
    const values = role === "receive" ? {
      open: "Waiting for an offer. The invite expires in 10 minutes.",
      offered: name + " · " + this.formatSize(size) + " · Waiting for your approval.",
      ready: bytes ? "Ready for the sender to resume · " + count : "Approved. Waiting for the sender.",
      receiving: "Receiving " + count, done: "Saved " + name,
      canceled: "Receive canceled.", expired: "Invite expired. Create another to receive a file."
    } : {
      connecting: "Connecting to the recipient…", waiting: "Waiting for the recipient to approve " + name,
      sending: "Sending " + count, recovering: "Waiting for the recipient to finish the previous request…",
      done: "Recipient saved " + name, canceled: "Send canceled."
    };
    return values[stage] || "";
  }

  render(state) {
    this.state = state;
    if (!state) return;
    const receive = state.reverse?.receive, send = state.reverse?.send;
    const receiving = ["open", "offered", "ready", "receiving"].includes(receive?.stage);
    const sending = ["connecting", "waiting", "sending", "recovering"].includes(send?.stage);
    const sendBusy = this.busy.has("send"), receiveBusy = this.busy.has("receive");

    const shares = state.shares.filter((share) => share.enabled).map(({ id, name }) => ({ id, name }));
    const key = JSON.stringify(shares);
    if (key !== this.choices) {
      this.choices = key;
      const select = this.get("share"), selected = select.value;
      select.replaceChildren(...shares.map(({ id, name }) => new Option(name, id)));
      if (!shares.length) select.add(new Option("No enabled shares", ""));
      if (shares.some(({ id }) => id === selected)) select.value = selected;
    }

    this.get("address").textContent = state.active_base ? "Invite address · " + state.active_base : "";
    this.get("invite").disabled = receiveBusy || receiving || !state.active_base;
    this.get("cancel-receive").hidden = !receiving;
    this.get("cancel-receive").disabled = receiveBusy;
    this.get("invite-field").hidden = receive?.stage !== "open";
    if (receive?.stage === "open" && this.get("invite-url").value !== receive.url) {
      this.get("invite-url").value = receive.url;
    }
    this.get("approval").hidden = receive?.stage !== "offered";
    this.get("approve").disabled = receiveBusy || this.choosing;
    this.get("save-path-field").hidden = Boolean(window.go?.main?.Desktop?.ChooseSaveFile);
    this.get("send").disabled = sendBusy || sending || !shares.length;
    this.get("share").disabled = sendBusy || sending;
    this.get("remote-invite").disabled = sendBusy || sending;
    this.get("resume").hidden = send?.stage !== "interrupted";
    this.get("resume").disabled = sendBusy;
    this.get("cancel-send").hidden = !sending && send?.stage !== "interrupted";
    this.get("cancel-send").disabled = sendBusy;
    for (const [role, transfer] of [["receive", receive], ["send", send]]) {
      const label = this.get(role + "-status"), text = this.describe(role, transfer);
      if (label.textContent !== text) label.textContent = text;
      this.progress(role, transfer);
    }
  }
}
