"use strict";

class FriendsPage {
  constructor(groups) {
    this.groups = groups;
    this.selected = "";
    this.busy = false;
    $("friend-add").onclick = () => groups.dialog("create", true);
    $("friend-accept").onclick = () => groups.dialog("join", true);
    $("friend-code").onclick = () => this.run(() => this.showCode(this.current()));
    $("friend-method").onclick = () => this.run(() => groups.editSetup(this.selected));
    $("friend-invite").onclick = () => this.invitePicker();
    $("friend-remove").onclick = () => this.removeDialog();
    $("friends-panel").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action]");
      if (!button) return;
      const { action, id } = button.dataset;
      if (action === "select") {
        this.selected = id;
        $("friend-error").textContent = "";
        this.render();
        return;
      }
      const contact = this.current();
      const sync = groups.syncs.get(contact.id);
      if (action === "download") {
        const file = sync.files.find((item) => item.id === id && item.owner === contact.friend);
        if (file) void groups.download(contact.id, file);
      } else if (action === "review") {
        const invite = sync.invites.find((item) => item.member === id);
        if (!invite) return;
        location.hash = "groups";
        groups.dialog("join");
        groups.el("code").value = invite.code;
        groups.el("display").value = contact.display;
        void groups.routeNotice();
      } else if (action === "dismiss") {
        this.run(async () => {
          await api("groups/dismiss-invite", { group: contact.id, member: id });
          sync.invites = sync.invites.filter((invite) => invite.member !== id);
        });
      }
    });
    $("friend-shares").addEventListener("change", (event) => {
      const input = event.target.closest("input[data-id]");
      if (!input) return;
      const contact = this.current();
      this.run(async () => {
        const allowed = input.checked;
        groups.save(await api("groups/grant", { group: contact.id, member: contact.friend, share: input.dataset.id, enabled: allowed }));
        const room = groups.peer.session;
        if (!allowed && room?.role === "send" && room.group?.id === contact.id && room.file?.id === input.dataset.id) {
          groups.peer.finish(room, "File access was turned off.");
        }
        void groups.sync(contact.id);
      });
    });
  }

  current() { return this.groups.groups.get(this.selected); }

  async run(work) {
    if (this.busy) return;
    this.busy = true;
    $("friend-error").textContent = "";
    this.render();
    try { await work(); }
    catch (error) {
      const destination = $("friend-task").open ? $("friend-task-error") : $("friend-error");
      destination.textContent = error.message;
    } finally {
      this.busy = false;
      this.render();
    }
  }

  name(contact) {
    const member = this.groups.syncs.get(contact.id)?.members.find((item) => item.id === contact.friend);
    return member?.name || contact.known[contact.friend] || contact.name;
  }

  render() {
    const contacts = [...this.groups.groups.values()].filter((record) => record.friend && !record.temporary)
      .sort((a, b) => this.name(a).localeCompare(this.name(b)));
    if (!this.current()?.friend) this.selected = contacts[0]?.id || "";
    const count = contacts.reduce((total, group) => total + (this.groups.syncs.get(group.id)?.invites?.length || 0), 0);
    $("friend-badge").hidden = !count;
    $("friend-badge").textContent = count;
    $("friend-badge").setAttribute("aria-label", count + " group invites");
    $("friend-count").textContent = contacts.length;
    setRows("friend-list", contacts.map((contact) => {
      const name = this.name(contact);
      return '<li><button class="group-choice" data-action="select" data-id="' + contact.id + '" aria-pressed="' +
        (contact.id === this.selected) + '"><span class="group-emblem" aria-hidden="true">' + escapeText(this.groups.initials(name)) +
        '</span><span class="group-choice-name">' + escapeText(name) + '</span></button></li>';
    }).join(""));
    const contact = this.current();
    $("friend-detail").hidden = !contact;
    $("friend-empty").hidden = !!contact;
    if (!contact) return;
    const sync = this.groups.syncs.get(contact.id);
    const name = this.name(contact);
    $("friend-name").textContent = name;
    $("friend-emblem").textContent = this.groups.initials(name);
    const pending = contact.role === "primary" && contact.invites.some((invite) => invite.status === "pending");
    const online = sync.members.some((member) => member.id === contact.friend && member.online);
    const transport = onionHost(contact.hosts[0]) ? "Tor setup" : "Direct address";
    const status = pending ? "Waiting for your friend to enter the code" : online ? "Online" :
      sync.host === null ? "Reconnecting" : sync.host ? "Offline" : "Connecting";
    const progress = sync.torProgress;
    $("friend-status").textContent = status + " · " + transport + (progress != null && progress < 100 ? " " + progress + "%" : "");
    $("friend-code").hidden = !pending;
    $("friend-invite").disabled = pending || this.busy;
    const peer = this.groups.peer;
    $("friend-status-slot").hidden = (peer.session ? peer.session.group?.id : peer.lastGroup) !== contact.id;
    const routeHint = !online && sync.error ? sync.error :
      !online && contact.primary_local ? "This address requires a shared local or private network. For a friend on another network, create a friend code using Tor or a reachable internet address." : "";
    $("friend-route-help").textContent = routeHint;
    $("friend-route-help").hidden = !routeHint;
    const invites = sync.invites || [];
    $("friend-inbox").hidden = !invites.length;
    const button = (action, id, label) => '<button class="button secondary" data-action="' + action + '" data-id="' + escapeText(id) + '">' + label + '</button>';
    setRows("friend-offers", invites.map((invite) => '<li><strong>' + escapeText(invite.name) + '</strong><div class="group-actions">' +
      button("dismiss", invite.member, "Dismiss") + button("review", invite.member, "Review invite") + '</div></li>').join(""));
    const files = sync.files.filter((file) => file.owner === contact.friend);
    setRows("friend-files", files.map((file) => '<li><div class="group-row-text"><strong>' + escapeText(file.name) + '</strong><small>' +
      size(file.size) + '</small></div>' + button("download", file.id, "Download") + '</li>').join("") ||
      '<li class="group-list-empty">' + (online ? "Your friend hasn’t offered any files yet." : "Files appear here when your friend is online.") + '</li>');
    const shares = this.groups.shares.filter((file) => file.enabled || contact.grants[file.id]);
    const upload = peerUpload();
    setRows("friend-shares", shares.map((file) => {
      const allowed = contact.grants[file.id]?.to.includes(contact.friend);
      const active = upload?.group?.id === contact.id && upload.file.id === file.id;
      return '<label><input type="checkbox" role="switch" class="switch" data-action="grant" data-id="' + escapeText(file.id) +
        '" ' + (allowed ? "checked " : "") + (this.busy || (!file.enabled && !allowed) ? "disabled " : "") +
        '><span>' + escapeText(file.name) + (file.enabled ? "" : " · Disabled") + '</span>' +
        (active ? '<span class="count" aria-hidden="true">1 live connection</span>' : '') + '</label>';
    }).join("") || '<p class="field-help">Add a file in <a href="#shares">Shares</a> to offer it here.</p>');
  }

  task(title, markup) {
    $("friend-task-title").textContent = title;
    $("friend-task-body").innerHTML = markup + '<p class="error" role="alert" id="friend-task-error"></p>';
    if (!$("friend-task").open) $("friend-task").showModal();
  }

  async showCode(contact) {
    const { code } = await api("groups/friend-code", { group: contact.id });
    this.task("Your friend code", '<p>Send this code privately to your friend. In Friends, they choose Enter friend code. Keep PeerPort open while they join.</p><label for="friend-code-text">One-time friend code</label><textarea id="friend-code-text" rows="3" readonly></textarea><button class="button primary" id="friend-copy">Copy friend code</button>');
    $("friend-code-text").value = code;
    $("friend-copy").onclick = async () => {
      try { await navigator.clipboard.writeText(code); $("friend-copy").textContent = "Code copied"; }
      catch { $("friend-code-text").select(); }
    };
  }

  invitePicker() {
    const contact = this.current();
    const hosted = [...this.groups.groups.values()].filter((g) => !g.friend && g.role === "primary");
    this.task("Invite " + this.name(contact) + " to a group", hosted.length ?
      '<p>Select a group you host. Your friend can review the invite when both apps are online.</p><div class="friend-choices"></div>' :
      '<p>Create a group in Peer Groups to invite this friend.</p><button id="friend-create-group" class="button primary">Create a group</button>');
    if (!hosted.length) {
      $("friend-create-group").onclick = () => { $("friend-task").close(); location.hash = "groups"; this.groups.dialog("create"); };
      return;
    }
    for (const group of hosted) {
      const button = document.createElement("button");
      button.className = "button secondary";
      button.textContent = group.name;
      button.onclick = () => this.run(async () => {
        await this.sendInvite(group, contact);
        $("friend-task").close();
      });
      $("friend-task-body").querySelector(".friend-choices").append(button);
    }
  }

  async sendInvite(group, contact) {
    const { group: updated } = await api("groups/invite", { group: group.id, display: this.name(contact), friend: contact.id });
    this.groups.save(updated);
    showToast("Group invite saved for " + this.name(contact));
    void this.groups.sync(contact.id);
  }

  removeDialog() {
    const contact = this.current();
    this.task("Remove " + this.name(contact) + "?", '<p>This device will stop reconnecting and offering files to this friend. Unused group invites you sent through Friends will be revoked.</p><button class="button secondary" id="friend-confirm-remove">Remove friend</button>');
    $("friend-confirm-remove").onclick = () => this.run(async () => {
      await api("groups/leave", { group: contact.id });
      if (this.groups.peer.session?.group?.id === contact.id) this.groups.peer.finish(this.groups.peer.session, "Friend removed.");
      this.groups.groups.delete(contact.id);
      this.groups.syncs.delete(contact.id);
      const pending = this.groups.pendingRequest;
      if (pending?.group.id === contact.id) pending.stop.abort();
      $("friend-task").close();
      const { groups } = await api("groups");
      for (const group of groups) this.groups.save(group);
      showToast("Friend removed");
    });
  }
}
