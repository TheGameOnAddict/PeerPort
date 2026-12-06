"use strict";

function onionHost(value) {
  try { return new URL(value).hostname.endsWith(".onion"); }
  catch { return false; }
}

class GroupPage {
  constructor({ api, peer, formatSize, notify, icon }) {
    this.api = api;
    this.peer = peer;
    this.formatSize = formatSize;
    this.notify = notify;
    this.icon = icon;
    this.el = (id) => document.getElementById("group-" + id);
    for (const id of ["setup-dialog", "dialog"]) document.body.append(this.el(id));
    this.groups = new Map();
    this.syncs = new Map();
    this.shares = [];
    this.groupGrantPending = new Set();
    this.selected = "";
    this.view = "files";
    this.address = "";
    this.el("search").addEventListener("input", () => this.renderGroups());
    this.views = [...document.querySelectorAll("[data-group-view]")];
    for (const button of this.views) {
      button.addEventListener("click", () => {
        this.view = button.dataset.groupView;
        this.render();
      });
    }
    this.el("dismiss-transfer").addEventListener("click", () => {
      this.peer.lastGroup = null;
      this.render();
      this.el("files-view-button").focus();
    });
    this.actions = {
      create: ["Create group", "Create group"],
      join: ["Join group", "Join group"],
      invite: ["Invite a member", "Create invite"],
      backup: ["Invite the backup host", "Create backup invite"],
      "primary-address": ["Change primary host address", "Save address"],
      leave: ["Leave this group?", "Leave group"]
    };
    for (const action of Object.keys(this.actions)) {
      this.el(action).addEventListener("click", () => this.dialog(action));
    }
    this.el("setup").addEventListener("click", () => {
      this.editSetup(this.selected).catch((error) => { this.el("error").textContent = error.message; });
    });
    this.formBusy = false;
    this.noticeVersion = 0;
    for (const name of ["code", "host", "backup-host", "route-field"]) {
      this.el(name).addEventListener("input", () => this.routeNotice());
    }
    this.el("dialog").addEventListener("cancel", (event) => { if (this.formBusy) event.preventDefault(); });
    this.el("connect-settings").addEventListener("click", (event) => {
      if (this.formBusy) event.preventDefault();
      else this.el("dialog").close();
    });
    this.el("dialog-close").addEventListener("click", () => this.el("dialog").close());
    this.el("form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.submit().catch((error) => { this.el("dialog-error").textContent = error.message; });
    });
    this.el("access-close").addEventListener("click", () => this.el("access-dialog").close());
    this.el("access-dialog").addEventListener("close", () => {
      const action = this.access.id + this.access.share;
      this.access = null;
      this.accessPending = false;
      this.el("grants").querySelector(`[data-action-id="${CSS.escape(action)}"]`)?.focus();
    });
    this.el("access-dialog").addEventListener("cancel", (event) => {
      if (this.accessPending) event.preventDefault();
    });
    this.el("access-members").addEventListener("change", (event) => {
      if (event.target.matches('input[type="checkbox"]')) void this.updateAccess(event.target);
    });

    this.api("groups").then(({ groups, error }) => {
      this.el("error").textContent = error;
      document.getElementById("friend-error").textContent = error;
      groups.forEach((group) => this.save(group));
      let previous;
      try { previous = localStorage.getItem("peerport.selectedGroup"); } catch { /* Storage can be disabled. */ }
      this.selectGroup(groups.find((group) => !group.friend && group.id === previous)?.id ||
        groups.find((group) => !group.friend)?.id || "");
      this.render();
      this.revealSelectedGroup();
      this.poll();
      setInterval(() => this.poll(), 2400);
    }).catch((error) => { this.el("error").textContent = error.message; });
  }

  update({ shares, active_base, base, address_kind, address_local, router }) {
    this.preferAddress = address_kind === "tailscale" || (!address_local &&
      (Boolean(router?.url) || ["public", "manual", "ipv6"].includes(address_kind)));
    this.shares = shares;
    this.address = active_base || base || "";
    this.render();
  }

  save(group) {
    this.groups.set(group.id, group);
    if (!this.syncs.has(group.id)) {
      this.syncs.set(group.id, { members: [], files: [], out: [], seen: new Map(), busy: false });
    }
  }

  initials(name) {
    return name.trim().split(/\s+/).slice(0, 2).map((part) => Array.from(part)[0]).join("").toUpperCase();
  }

  selectGroup(id) {
    this.selected = id;
    this.view = "files";
    try { localStorage.setItem("peerport.selectedGroup", id); } catch { /* Selection still works for this session. */ }
  }

  revealSelectedGroup() {
    const list = this.el("list");
    const button = list.querySelector('[aria-pressed="true"]');
    if (!button || !list.offsetWidth) return;
    const bounds = list.getBoundingClientRect();
    const active = button.getBoundingClientRect();
    if (active.right > bounds.right) list.scrollLeft += active.right - bounds.right + 4;
    if (active.bottom > bounds.bottom) list.scrollTop += active.bottom - bounds.bottom + 4;
  }

  renderGroups() {
    const root = this.el("list");
    const groups = [...this.groups.values()].filter((group) => !group.friend)
      .sort((a, b) => a.name.localeCompare(b.name));
    const search = this.el("search");
    if (groups.length < 5) search.value = "";
    this.el("search-wrap").hidden = groups.length < 5;
    const query = search.value.trim().toLocaleLowerCase();
    const visible = groups.filter((group) => group.name.toLocaleLowerCase().includes(query));
    const labels = JSON.stringify(visible.map(({ id, name }) => [id, name]));
    this.el("count").textContent = groups.length;
    this.el("search-empty").hidden = !query || Boolean(visible.length);
    if (root.dataset.rows !== labels) {
      const focused = root.contains(document.activeElement) ? document.activeElement.dataset.groupId : "";
      root.dataset.rows = labels;
      root.replaceChildren(...visible.map((group) => {
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "group-choice";
        button.dataset.groupId = group.id;
        button.title = group.name;
        const emblem = document.createElement("span");
        emblem.className = "group-emblem";
        emblem.textContent = this.initials(group.name);
        emblem.setAttribute("aria-hidden", "true");
        const name = document.createElement("span");
        name.className = "group-choice-name";
        name.textContent = group.name;
        button.append(emblem, name);
        button.addEventListener("click", () => {
          this.selectGroup(group.id);
          this.el("error").textContent = "";
          this.render();
          this.el("detail").querySelector("header").scrollIntoView({ block: "nearest" });
        });
        item.append(button);
        return item;
      }));
      if (focused) root.querySelector(`[data-group-id="${CSS.escape(focused)}"]`)?.focus();
    }
    for (const button of root.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.dataset.groupId === this.selected));
    }
  }

  list(id, rows, empty) {
    const root = this.el(id);
    const labels = JSON.stringify(rows.map(({ title, detail, action, id, online, symbol, gear, whole, disabled }) =>
      [title, detail, action, id, online, symbol, gear, whole, disabled]));
    if (root.dataset.rows === labels) return;
    root.dataset.rows = labels;
    const focused = root.contains(document.activeElement) ? document.activeElement.dataset.actionId : null;
    root.replaceChildren(...(rows.length ? rows : [{ title: empty }]).map((row) => {
      const item = document.createElement("li");
      if (!rows.length) item.className = "group-list-empty";
      const identity = document.createElement("div");
      identity.className = "group-row-identity";
      if (row.symbol) {
        const emblem = document.createElement("span");
        emblem.className = "group-row-icon";
        emblem.innerHTML = this.icon(row.symbol);
        identity.append(emblem);
      } else if (row.online !== undefined) {
        const emblem = document.createElement("span");
        emblem.className = "group-avatar";
        emblem.textContent = this.initials(row.title);
        emblem.setAttribute("aria-hidden", "true");
        identity.append(emblem);
      }
      const text = document.createElement("span");
      text.className = "group-row-text";
      const title = document.createElement("span");
      title.textContent = row.title;
      text.append(title);
      if (row.detail) {
        const detail = document.createElement("small");
        if (row.online !== undefined) detail.dataset.online = String(row.online);
        detail.textContent = row.detail;
        text.append(detail);
      }
      identity.append(text);
      item.append(identity);
      if (row.action) {
        const actions = document.createElement("div");
        actions.className = "group-row-actions";
        if (row.whole !== undefined) {
          const toggle = document.createElement("input");
          toggle.type = "checkbox";
          toggle.className = "switch";
          toggle.setAttribute("role", "switch");
          toggle.setAttribute("aria-label", "Share " + row.title + " with the group");
          toggle.title = "Share with the group";
          toggle.checked = row.whole;
          toggle.disabled = row.disabled;
          toggle.dataset.actionId = row.id + "-whole";
          toggle.addEventListener("change", () => row.setWhole(toggle.checked));
          actions.append(toggle);
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = row.gear ? "icon-button" : "button secondary";
        if (row.gear) {
          button.innerHTML = this.icon("settings");
          button.title = row.action;
        } else button.textContent = row.action;
        button.dataset.actionId = row.id;
        button.setAttribute("aria-label", row.action + " " + row.title);
        button.addEventListener("click", row.run);
        actions.append(button);
        item.append(actions);
      }
      return item;
    }));
    if (focused) root.querySelector(`[data-action-id="${CSS.escape(focused)}"]`)?.focus();
  }

  members(group) {
    const members = new Map(Object.entries(group.known).map(([id, name]) => [id, { id, name, online: false }]));
    for (const invite of group.invites || []) {
      if (invite.status === "pending") {
        members.set(invite.id, { id: invite.id, name: invite.display, online: false, invited: true });
      }
    }
    for (const person of this.syncs.get(group.id).members) {
      if (person.id !== group.member) members.set(person.id, person);
    }
    return members;
  }

  render() {
    this.friends?.render();
    this.oneTime?.render();
    this.renderGroups();
    const group = this.groups.get(this.selected);
    this.el("detail").hidden = !group;
    this.el("empty").hidden = Boolean(group);
    if (!group) return;
    const sync = this.syncs.get(group.id);
    for (const button of this.views) {
      button.hidden = button.dataset.groupView === "invites" && group.role !== "primary";
      const active = button.dataset.groupView === this.view && !button.hidden;
      button.setAttribute("aria-pressed", String(active));
      document.getElementById(button.getAttribute("aria-controls")).hidden = !active;
    }
    const transferId = this.peer.session ? this.peer.session.group?.id : this.peer.lastGroup;
    const transferGroup = this.groups.get(transferId);
    this.el("transfer").hidden = !transferGroup || Boolean(transferGroup.friend);
    const caption = this.el("transfer-caption");
    caption.hidden = !transferGroup || transferId === group.id;
    if (!caption.hidden) caption.textContent = transferGroup.name;
    this.el("dismiss-transfer").hidden = Boolean(this.peer.session) || !this.peer.element("retry").hidden;
    const hostLabel = sync.host === "primary"
      ? (group.role === "primary" ? "Hosting on this device" : "Connected through primary host")
      : sync.host === "backup" ? "Connected through backup host"
      : sync.host === null ? "Can’t reach a group host. Retrying…" : "Connecting to group host…";
    const onion = group.hosts.some(onionHost);
    const activeHost = sync.host === "backup" ? group.hosts[1] : group.hosts[0];
    const activeOnion = onionHost(activeHost);
    const progress = activeOnion || !sync.host ? sync.torProgress : null;
    const starting = onion && progress != null && progress < 100;
    const hostingOnion = this.hostedOnion(group);
    const verified = sync.memberReachedHost || sync.probe?.ok;
    let message = hostLabel + (activeOnion ? " · Tor group setup" : "");
    if (sync.host === null && sync.error) message = sync.error;
    else if (starting) message = `This device is connecting to Tor · ${progress}%. The group will retry automatically.`;
    else if (hostingOnion && sync.host === group.role) {
      message = verified ? "Hosting · Group reachable through Tor" :
        sync.probe?.error || "Checking whether this group can be reached through Tor…";
    }
    this.el("status-detail").textContent = message;
    const compactStatus = starting ? `Connecting to Tor · ${progress}%` :
      sync.host === null ? "Reconnecting · See Settings" :
      hostingOnion && sync.host === group.role && !verified ? "Checking Tor connection…" : message;
    if (this.el("status").textContent !== compactStatus) this.el("status").textContent = compactStatus;
    const waiting = starting || sync.host === null || (hostingOnion && sync.host === group.role && !verified);
    sync.waitingSince = waiting ? sync.waitingSince || Date.now() : null;
    const stalled = waiting && Date.now() - sync.waitingSince > 25000;
    this.el("route-fallback").hidden = !stalled;
    this.el("status").dataset.online = String(Boolean(sync.host) && !waiting);
    this.el("address").textContent = group.hosts[0];
    this.el("address-help").textContent = onionHost(group.hosts[0])
      ? "Keep PeerPort open while Tor publishes this address. If Tor is blocked, use Pair with codes or explicitly change the host address."
      : group.primary_local
      ? "This is a local or private address. Friends outside your network need a reachable address."
      : group.role === "primary"
        ? "Test this address from another network before sending invites."
        : "Ask the primary host to test this address from another network or send you an updated address.";
    if (this.el("dialog").open && this.mode === "copy" && hostingOnion && group.role === "primary") {
      this.el("working").textContent = verified ? "The group has answered through Tor." :
        "The host is still checking the onion connection. For the quickest join, send the invite once the group shows Reachable through Tor.";
    }
    this.el("title").textContent = group.name;
    this.el("emblem").textContent = this.initials(group.name);
    const roles = { primary: "Primary host", backup: "Backup host", member: "Member" };
    const route = onion ? (group.hosts.every(onionHost) ? "Tor group" : "Tor and direct hosts") : "Direct group · Tor off";
    this.el("identity").textContent = `Joined as ${group.display} · ${roles[group.role] || "Member"} · ${route}`;
    const methods = { always: "Use STUN first", ask: "Ask when needed", off: "Never use STUN" };
    this.el("transfer-policy").textContent = "Transfers on this device · " +
      (methods[group.transfer_setup?.mode] || "Using Peer transfer settings");
    const members = this.members(group);
    const people = [...members.values()].sort((a, b) => Number(b.online) - Number(a.online) || a.name.localeCompare(b.name));
    const online = people.filter((person) => person.online).length;
    this.el("online-count").textContent = online;
    this.el("member-count").textContent = `${online} online · ${people.length} other ${people.length === 1 ? "member" : "members"}`;
    this.el("invite").hidden = group.role !== "primary";
    this.list("invites", (group.invites || []).map((invite) => ({
      id: group.id + invite.id, title: invite.display,
      detail: (invite.backup ? "Backup host · " : "Member · ") + ({ pending: "Unused", used: "Used", revoked: "Revoked" })[invite.status],
      action: invite.status === "pending" ? "Revoke invite" : null,
      run: () => this.revokeInvite(group.id, invite.id)
    })), "No invites yet.");
    this.el("backup").hidden = group.role !== "primary" || group.hosts.length !== 2;
    this.list("members", people.map((person) => ({
      title: person.name, detail: person.online ? "Online" : person.invited ? "Invited" : "Offline", online: person.online
    })), "No other members have joined yet.");
    const shares = new Map(this.shares.filter((share) => share.enabled || group.grants[share.id]).map((share) => [share.id, share]));
    for (const id of Object.keys(group.grants)) {
      if (!shares.has(id)) shares.set(id, { id, name: "Unavailable share", enabled: false });
    }
    const upload = peerUpload();
    this.list("grants", [...shares.values()].map((share) => {
      const grant = group.grants[share.id];
      const count = grant?.to.length || 0;
      const exclusions = grant?.except?.length || 0;
      const access = grant?.all ? (exclusions ? `Whole group · ${exclusions} excluded` : "Whole group") :
        count ? `${count} ${count === 1 ? "member" : "members"} with access` : "Private to you in this group";
      const key = group.id + share.id;
      const active = upload?.group?.id === group.id && upload.file.id === share.id;
      return {
        id: key, title: share.name, detail: active ? "1 live connection · " + access : share.enabled ? access : "Unavailable · " + access,
        whole: Boolean(grant?.all), disabled: this.groupGrantPending.has(key) || (!share.enabled && !grant?.all),
        setWhole: (enabled) => this.updateWholeGroup(group.id, share.id, enabled),
        symbol: "file", gear: true, action: "Manage access", run: () => this.openAccess(group.id, share.id)
      };
    }), "Add an enabled share to give members access.");
    this.list("files", sync.files.map((file) => ({
      id: group.id + file.owner + file.id,
      title: file.name,
      detail: (members.get(file.owner)?.name || "Group member") + " · " + this.formatSize(file.size),
      symbol: "file", action: "Download", run: () => this.download(group.id, file)
    })), "No online members are sharing files with you right now.");
    this.renderAccess();
  }

  openAccess(id, share) {
    this.access = { id, share };
    this.el("access-error").textContent = "";
    this.renderAccess();
    this.el("access-dialog").showModal();
  }

  renderAccess() {
    if (!this.access) return;
    const { id, share } = this.access;
    const group = this.groups.get(id);
    const file = this.shares.find((item) => item.id === share);
    this.el("access-file").textContent = file?.name || "Unavailable share";
    const grant = group.grants[share];
    const allowed = grant?.to || [];
    const excluded = grant?.except || [];
    this.el("access-help").textContent = grant?.all
      ? "The whole group has access, including future members. Turn off a person to exclude them."
      : "Turn on access for specific people. Changes take effect immediately.";
    const members = this.members(group);
    for (const member of [...allowed, ...excluded]) {
      if (!members.has(member)) members.set(member, { id: member, name: "Saved member" });
    }
    const people = [...members.values()].sort((a, b) => a.name.localeCompare(b.name));
    const root = this.el("access-members");
    const pending = this.accessPending || this.groupGrantPending.has(id + share);
    const labels = JSON.stringify([id, share, allowed, grant?.all, excluded, pending, file?.enabled,
      people.map(({ id, name }) => [id, name])]);
    this.el("access-close").disabled = Boolean(this.accessPending);
    if (root.dataset.rows === labels) return;
    root.dataset.rows = labels;
    const focused = root.contains(document.activeElement) ? document.activeElement.value : "";
    root.replaceChildren(...people.map((member) => {
      const row = document.createElement("label");
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      toggle.className = "switch";
      toggle.setAttribute("role", "switch");
      toggle.value = member.id;
      toggle.checked = grant?.all ? !excluded.includes(member.id) : allowed.includes(member.id);
      toggle.disabled = Boolean(pending || (!file?.enabled && !toggle.checked));
      const name = document.createElement("span");
      name.textContent = member.name;
      row.append(toggle, name);
      return row;
    }));
    if (!people.length) root.textContent = "No other members to give access to.";
    if (focused) root.querySelector(`input[value="${CSS.escape(focused)}"]`)?.focus();
  }

  async updateAccess(toggle) {
    const { id, share } = this.access;
    const { checked, value } = toggle;
    this.accessPending = true;
    this.el("access-error").textContent = "";
    this.renderAccess();
    await this.changeGrant(share, value, checked, id);
    this.accessPending = false;
    this.renderAccess();
    this.el("access-members").querySelector(`input[value="${CSS.escape(value)}"]`)?.focus();
  }

  async updateWholeGroup(id, share, enabled) {
    const key = id + share;
    this.groupGrantPending.add(key);
    this.render();
    try {
      await this.changeGrant(share, null, enabled, id);
    } finally {
      this.groupGrantPending.delete(key);
      this.render();
      this.el("grants").querySelector(`[data-action-id="${CSS.escape(key + "-whole")}"]`)?.focus();
    }
  }

  async routeNotice() {
    const version = ++this.noticeVersion;
    const action = this.mode;
    const creating = action === "create";
    const changing = action === "primary-address";
    const joining = action === "join";
    const chooseRoute = creating || (changing && this.groups.get(this.selected)?.role === "primary");
    const tor = chooseRoute && this.el("form").elements["group-route"].value === "tor";
    this.el("route-field").hidden = !chooseRoute;
    this.el("host-field").hidden = !(creating || changing) || tor;
    this.el("host").required = !this.el("host-field").hidden;
    this.el("disclosure").hidden = !(creating || changing || joining);
    this.el("working").textContent = "";
    this.el("dialog-submit").disabled = false;
    if (this.el("disclosure").hidden) return;
    const notice = this.el("route-notice");
    let hosts = [];
    if (joining) {
      const code = this.el("code").value.trim();
      this.el("dialog-submit").disabled = true;
      this.joinViaTor = false;
      notice.textContent = this.friendDialog ? "Paste the friend code to preview how PeerPort will reconnect." : "Paste the invite to preview its hosts on this device.";
      if (!code) return;
      try {
        const result = await this.api("groups/inspect", { code });
        if (version !== this.noticeVersion) return;
        if (Boolean(result.friend) !== this.friendDialog) {
          notice.textContent = result.friend ? "Enter this friend code in Friends." : "Enter this group invite in Peer Groups.";
          return;
        }
        hosts = result.hosts;
        this.inviteName = result.name;
        if (this.friendDialog) this.el("code-help").textContent = "Friend’s display name: " + result.name;
        this.joinViaTor = onionHost(hosts[0]);
        this.joinLocal = result.primary_local;
        this.el("dialog-submit").disabled = false;
      } catch {
        if (version === this.noticeVersion) notice.textContent = this.friendDialog ? "Paste a complete PeerPort friend code." : "Paste a complete PeerPort group invite to see its hosts.";
        return;
      }
    } else {
      hosts = tor ? [] : [this.el("host").value];
      if (creating && !tor && this.el("backup-host").value) hosts.push(this.el("backup-host").value);
      if (changing) hosts.push(...this.groups.get(this.selected).hosts.slice(1));
    }
    const usesTor = tor || hosts.some(onionHost);
    const direct = hosts.filter((host) => host && !onionHost(host));
    const lines = [];
    if (joining && this.joinLocal) lines.push("This invite points to a private address. Across different home networks, ask the host to select Connect through Tor and send an updated invite, or use a shared private network.");
    if (usesTor) lines.push("PeerPort uses Tor for group setup and reconnects while the app is open. Your network can see Tor use. The entry relay sees your IP and connection timing. Group messages are encrypted through Tor.");
    if (direct.length) lines.push("PeerPort contacts the listed address directly on join and reconnect. Each host can see your IP. Named hosts may also be sent to your DNS resolver. Plain HTTP exposes group messages to the network.");
    if (creating && !tor && this.preferAddress && this.el("host").value === this.address) lines.unshift("Your configured download address is selected. Group setup will use the hosts shown here.");
    if (hosts.length > 1 || (tor && hosts.length)) lines.push("After enrollment, PeerPort syncs with both hosts so the backup is ready if the primary goes offline.");
    if (hosts.length) lines.push(hosts.map((host, index) => (index || tor ? "Backup: " : "Host: ") + host).join(" · "));
    notice.textContent = lines.join("\n");
  }

  dialog(action, friend = false) {
    const [title, button] = this.actions[action];
    this.mode = action;
    this.friendDialog = friend;
    this.el("form").reset();
    this.el("dialog-error").textContent = "";
    this.el("dialog-title").textContent = friend ? action === "create" ? "Add a friend" : "Enter friend code" : title;
    this.el("form").querySelector('label[for="group-name"]').textContent = friend ? "Friend’s name" : "Group name";
    this.el("form").querySelector('label[for="group-code"]').textContent = friend ? "Friend code" : "Group invite";
    this.el("route-field").querySelector("legend").textContent = friend ? "How will you reconnect?" : "Group connection";
    this.el("metadata-notice").textContent = friend
      ? "Your friend sees your display name, online status, files you offer, group invites you send and pairing addresses. The two apps reconnect while open. File contents travel directly between you."
      : "Group hosts receive display names, presence, shared file names and sizes, access lists, and pairing addresses. Hosts can keep this information. File contents travel directly between the two peers.";
    this.el("dialog-submit").textContent = ["join", "create"].includes(action) ? "Continue" : button;
    this.el("code").readOnly = false;
    this.el("code-help").textContent = "";
    for (const [field, visible] of [
      ["name", action === "create"], ["display", ["create", "backup", "invite", "join"].includes(action)],
      ["host", ["create", "primary-address"].includes(action)], ["code", action === "join"]
    ]) {
      this.el(field + "-field").hidden = !visible;
      this.el(field).required = visible;
    }
    this.el("display-label").textContent = action === "invite" || action === "backup" ? "Invite label" : "Display name";
    const group = this.groups.get(this.selected);
    const changing = action === "primary-address";
    const picker = this.el("friend-picker");
    picker.hidden = true;
    this.el("friend-choices").replaceChildren();
    if (action === "invite") {
      for (const contact of this.groups.values()) {
        if (!contact.friend || contact.temporary || contact.invites.some((invite) => invite.status === "pending")) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "button secondary";
        button.textContent = "Send to " + this.friends.name(contact);
        button.onclick = async () => {
          if (this.formBusy) return;
          this.formBusy = true;
          this.el("dialog-submit").disabled = this.el("dialog-close").disabled = button.disabled = true;
          try {
            await this.friends.sendInvite(group, contact);
            this.el("dialog").close();
            this.render();
          } catch (error) {
            this.el("dialog-error").textContent = error.message;
          } finally {
            this.formBusy = false;
            this.el("dialog-submit").disabled = this.el("dialog-close").disabled = button.disabled = false;
          }
        };
        this.el("friend-choices").append(button);
        picker.hidden = false;
      }
    }
    const showSettings = !changing || group.role === "primary";
    this.el("host").value = action === "create" ? this.address : changing
      ? (group.role === "primary" && this.address ? this.address : group.hosts[0]) : "";
    this.el("backup-field").hidden = changing || friend;
    this.el("connect-settings").hidden = !showSettings;
    this.el("host-help").textContent = showSettings
      ? "For friends on another network, first open Settings and check that Copy test link opens from outside your Wi-Fi. A local address works on your own network."
      : "Enter the new download address your primary host gives you. PeerPort verifies the group before saving it.";
    if (action === "leave") {
      this.el("dialog-error").textContent = group.role === "member"
        ? "You’ll need your invite to join again."
        : "This device will stop hosting. Save your group members’ other host address if they have a backup.";
    }
    if ((action === "create" && this.preferAddress) || (changing && !onionHost(group.hosts[0]))) {
      this.el("form").elements["group-route"].value = "address";
    }
    if (changing && group.role !== "primary") this.el("host").value = group.hosts[0];
    void this.routeNotice();
    this.el("dialog").showModal();
  }

  chooseSetup(saved, name, confirm, back, friend = false, temporary = false) {
    const dialog = this.el("setup-dialog");
    const form = this.el("setup-form");
    const modes = form.elements["group-stun"];
    const servers = this.el("setup-servers");
    this.el("setup-title").textContent = temporary ? "One-time transfer" : friend ? "Friend transfer method" : "Group transfer method";
    form.querySelector('label[for="group-setup-servers"]').textContent = temporary ? "STUN servers for this transfer" : friend ? "STUN servers for this friend" : "STUN servers for this group";
    modes.value = saved?.mode ?? (this.peer.route === "off" ? "off" : "always");
    servers.value = saved?.servers?.length ? saved.servers.join(", ") : this.peer.element("stun-address").value;
    this.el("setup-scope").textContent = temporary
      ? "Tor exchanges pairing information through the sender’s onion address. Your internet provider can see Tor use, and the Tor entry relay can see your IP and timing. This choice applies only to this transfer. File contents travel directly between the devices."
      : "Saved on this device for " + name + ". Each member chooses independently.";
    this.el("setup-confirm").textContent = confirm;
    this.el("setup-back").textContent = back;
    this.el("setup-error").textContent = "";
    const showProviders = () => { this.el("setup-providers").hidden = modes.value === "off"; };
    showProviders();
    dialog.showModal();
    return new Promise((resolve) => {
      const events = new AbortController();
      const options = { signal: events.signal };
      let choice = null;
      form.addEventListener("change", showProviders, options);
      this.el("setup-back").addEventListener("click", () => dialog.close(), options);
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        try {
          const urls = modes.value === "off" ? [] : this.peer.stunServers(servers.value);
          choice = { mode: modes.value, servers: urls };
          dialog.close();
        } catch (error) {
          this.el("setup-error").textContent = error.message;
          servers.focus();
        }
      }, options);
      dialog.addEventListener("close", () => {
        events.abort();
        resolve(choice);
      }, { once: true });
    });
  }

  async editSetup(id) {
    const group = this.groups.get(id);
    if (!group) return;
    const setup = await this.chooseSetup(group.transfer_setup, group.friend ? this.friends.name(group) : group.name, "Save method", "Cancel", Boolean(group.friend));
    if (!setup) return;
    this.save(await this.api("groups/transfer-setup", { group: id, transfer_setup: setup }));
    this.render();
    this.notify("Transfer method saved");
  }

  async submit() {
    const action = this.mode;
    const button = this.el("dialog-submit");
    const group = this.selected;
    this.el("dialog-error").textContent = "";
    if (this.formBusy || button.disabled) return;
    button.disabled = true;
    this.formBusy = true;
    this.el("dialog-close").disabled = true;
    this.el("form").querySelectorAll("input, textarea, fieldset").forEach((field) => { field.disabled = true; });
    const tor = !this.el("route-field").hidden && this.el("form").elements["group-route"].value === "tor";
    let joinTimer;
    try {
      let setup;
      if (action === "join" || action === "create") {
        const name = action === "join" ? this.inviteName : this.el("name").value.trim();
        const confirm = this.friendDialog ? action === "create" ? "Create friend code" : "Add friend" : this.actions[action][1];
        setup = await this.chooseSetup(null, name, confirm, "Back", this.friendDialog);
        if (!setup) return;
      }
      if (action === "join") {
        this.el("working").textContent = "Contacting the primary group host…";
        if (this.joinViaTor) {
          let reading = false;
          const update = async () => {
            if (reading) return;
            reading = true;
            try {
              const { progress } = await this.api("groups/tor-status");
              if (joinTimer === undefined) return;
              this.el("working").textContent = progress < 100
                ? `Connecting this device to Tor · ${progress}%. Keep the host’s PeerPort open.`
                : "This device is connected to Tor. Waiting for the group host’s onion address to answer…";
            } catch { /* The enrollment request reports a local service failure. */ }
            finally { reading = false; }
          };
          joinTimer = setInterval(update, 2500);
          void update();
        }
      }
      if (tor) this.el("working").textContent = "Starting Tor and preparing the private group address…";
      if (action === "copy") {
        try {
          await navigator.clipboard.writeText(this.el("code").value);
          this.notify("Group invite copied");
        } catch {
          this.el("code").select();
        }
        return;
      }
      if (action === "leave") {
        await this.api("groups/leave", { group });
        if (this.peer.session?.group?.id === group) this.peer.finish(this.peer.session, "You left the group.");
        this.groups.delete(group);
        this.syncs.delete(group);
        this.selectGroup([...this.groups.values()].find((item) => !item.friend)?.id || "");
      } else if (action === "invite" || action === "backup") {
        const result = await this.api("groups/invite", { group, display: this.el("display").value, backup: action === "backup" });
        this.save(result.group);
        this.mode = "copy";
        this.el("friend-picker").hidden = true;
        this.el("display-field").hidden = true;
        this.el("display").required = false;
        this.el("code-field").hidden = false;
        this.el("code").value = result.code;
        this.el("code").readOnly = true;
        this.el("code-help").textContent = action === "backup"
          ? "Send this privately to the trusted backup host. Their device will have the same hosting access as yours."
          : "Send this privately to this member. Keep a separate invite for each person.";
        button.textContent = "Copy invite";
        this.el("code").select();
        this.render();
        return;
      } else if (action === "primary-address") {
        const updated = await this.api("groups/primary-address", { group, primary: this.el("host").value, route: tor ? "tor" : "address" });
        this.save(updated);
        this.syncs.get(group).host = undefined;
        this.notify(updated.role === "primary" ? "Address saved. Send the new address to your group." : "Group address updated");
      } else {
        const payload = action === "join" ? {
          code: this.el("code").value.trim(), display: this.el("display").value
        } : {
          name: this.el("name").value, display: this.el("display").value,
          route: tor ? "tor" : "address", primary: this.el("host").value, backup: this.el("backup-host").value
        };
        const record = await this.api("groups/" + action + (this.friendDialog ? "-friend" : ""), { ...payload, transfer_setup: setup });
        this.save(record);
        if (record.friend) this.friends.selected = record.id;
        else this.selectGroup(record.id);
        if (record.friend && action === "create") {
          this.el("dialog").close();
          await this.friends.showCode(record);
        }
      }
      this.el("dialog").close();
      this.render();
      this.poll();
    } finally {
      clearInterval(joinTimer);
      joinTimer = undefined;
      this.formBusy = false;
      this.el("dialog-close").disabled = false;
      this.el("form").querySelectorAll("input, textarea, fieldset").forEach((field) => { field.disabled = false; });
      this.el("working").textContent = "";
      button.disabled = false;
    }
  }

  async revokeInvite(group, member) {
    this.el("error").textContent = "";
    try {
      this.save(await this.api("groups/revoke-invite", { group, member }));
      this.notify("Invite revoked");
      this.render();
    } catch (error) {
      this.el("error").textContent = error.message;
    }
  }

  async changeGrant(share, member, enabled, id = this.selected) {
    this.el("error").textContent = "";
    try {
      const file = this.groups.get(id).grants[share]?.id;
      const route = member === null ? "groups/grant-group" : "groups/grant";
      const group = await this.api(route, { group: id, share, member, enabled });
      this.save(group);
      const room = this.peer.session;
      const matches = (context) => file && context?.id === id && context.file === file &&
        (member === null || context.member === member);
      if (!enabled && room?.role === "send" && matches(room.group)) {
        this.peer.finish(room, "Group access was revoked.");
      }
      const pending = this.pendingRequest;
      if (!enabled && matches(pending?.group)) pending.stop.abort();
      this.render();
      this.poll();
    } catch (error) {
      this.el(this.access ? "access-error" : "error").textContent = error.message;
    }
  }

  queue(context, type, sdp) {
    const sync = this.syncs.get(context.id);
    if (!sync) return;
    const signal = { id: this.id(), session: context.session, file: context.file, to: context.member, type, sdp };
    if (type === "request" && context.stun) signal.stun = true;
    sync.out.push({ signal, expires: Date.now() + 100_000 });
    void this.sync(context.id);
  }

  id() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  poll() {
    for (const id of this.groups.keys()) void this.sync(id);
  }

  hostedOnion(group) {
    const host = group.role === "primary" ? group.hosts[0] : group.role === "backup" ? group.hosts[1] : "";
    return onionHost(host) ? host : "";
  }

  async checkHost(group, sync) {
    const address = this.hostedOnion(group);
    if (!address || sync.torProgress !== 100 || sync.host !== group.role) {
      sync.probe = null;
      return;
    }
    if (sync.memberReachedHost) return;
    if (sync.probe?.address === address && Date.now() < sync.probe.next) return;
    const probe = { address, next: Infinity };
    sync.probe = probe;
    try {
      const result = await this.api("groups/check-host", { group: group.id });
      probe.ok = result.reachable;
    } catch (error) {
      probe.error = error.message + " PeerPort will check again.";
    } finally {
      probe.next = Date.now() + (probe.ok ? 300000 : 20000);
      if (this.syncs.get(group.id) === sync && sync.probe === probe) this.render();
    }
  }

  async sync(id) {
    const sync = this.syncs.get(id);
    if (!sync || sync.busy) return;
    sync.busy = true;
    const now = Date.now();
    sync.out = sync.out.filter(({ expires }) => expires > now);
    for (const [key, expires] of sync.seen) {
      if (expires <= now) sync.seen.delete(key);
    }
    const outgoing = sync.out.slice(0, 4);
    const primary = this.groups.get(id).hosts[0];
    try {
      const result = await this.api("groups/sync", {
        group: id, signals: outgoing.map(({ signal }) => signal), ack: [...sync.seen.keys()].slice(-128)
      });
      const current = this.groups.get(id);
      if (this.syncs.get(id) !== sync || current.hosts[0] !== primary) return;
      if (current.role === "primary" && result.invites) {
        // Refresh redemptions without overwriting a newer local invite edit.
        const updates = new Map(result.invites.map((invite) => [invite.id, invite]));
        current.invites = current.invites.map((invite) => {
          const latest = updates.get(invite.id);
          return invite.status === "pending" && latest && latest.status !== "pending" ? latest : invite;
        });
      }
      sync.host = result.host;
      sync.torProgress = result.tor_progress;
      sync.error = result.connection_error;
      sync.memberReachedHost = result.member_reached_host;
      void this.checkHost(current, sync);
      sync.members = result.members;
      sync.files = result.files;
      sync.invites = result.friend_invites || [];
      if (result.host) sync.out = sync.out.filter((item) => !outgoing.includes(item));
      for (const signal of result.signals) {
        if (sync.seen.has(signal.id)) continue;
        sync.seen.set(signal.id, Date.now() + 125_000);
        void this.handle(id, signal);
      }
    } catch (error) {
      if (this.syncs.get(id) !== sync || this.groups.get(id)?.hosts[0] !== primary) return;
      sync.torProgress = null;
      sync.probe = null;
      sync.memberReachedHost = false;
      sync.error = error.message;
      sync.host = null;
      sync.files = [];
      sync.invites = [];
      sync.members = [];
    } finally {
      sync.busy = false;
      this.render();
    }
  }

  async download(id, file, fallback = false) {
    const record = this.groups.get(id);
    const errorSlot = record?.temporary ? document.getElementById("one-error")
      : record?.friend ? document.getElementById("friend-error") : this.el("error");
    errorSlot.textContent = "";
    if (this.peer.session) {
      errorSlot.textContent = "Finish or cancel the current peer transfer first.";
      return;
    }
    try {
      const { transfer_setup } = await this.api("groups/transfer-setup", { group: id });
      const room = await this.peer.startRoom("receive", undefined, fallback, transfer_setup);
      room.group = { id, member: file.owner, file: file.id, session: this.id() };
      room.expected = file;
      room.retryGroup = (stun) => this.download(id, file, stun);
      room.group.stun = Boolean(room.stun.length);
      room.onFinish = () => {
        if (!room.connected) this.queue(room.group, "cancel");
      };
      this.peer.status("Requesting " + file.name + "…");
      this.render();
      const status = record?.temporary ? this.peer.element("shared-status") : this.el("transfer");
      if (!status.hidden) status.scrollIntoView({ block: "nearest" });
      this.peer.connectionTimer(room, 90000);
      this.queue(room.group, "request");
    } catch (error) {
      if (error.name !== "AbortError") errorSlot.textContent = error.message;
    }
  }

  async handle(id, signal) {
    const group = { id, session: signal.session, member: signal.from, file: signal.file };
    let room = this.peer.session;
    const pending = this.pendingRequest;
    if (signal.type === "cancel" && pending && Object.keys(group).every((key) => pending.group[key] === group[key])) {
      pending.stop.abort();
      return;
    }
    if (signal.type !== "request" &&
        (!room?.group || Object.keys(group).some((key) => room.group[key] !== group[key]))) return;
    try {
      if (signal.type === "request") {
        if (room || pending) {
          this.queue(group, "decline");
          return;
        }
        const request = { group, stop: new AbortController() };
        this.pendingRequest = request;
        let file;
        try {
          file = await this.api("groups/resolve", { group: id, file: group.file, member: group.member });
          room = await this.peer.startRoom("send", request.stop.signal, signal.stun === true, file.transfer_setup);
        } finally {
          this.pendingRequest = null;
        }
        room.group = group;
        room.onRouteFailure = () => this.queue(group, "no-route");
        this.render();
        const offer = await this.peer.makeOffer(room, file);
        if (this.peer.session !== room) return;
        this.peer.status("Waiting for the group member to connect…");
        this.peer.connectionTimer(room, 90000);
        this.queue(group, "offer", offer);
      } else if (signal.type === "offer" && room.role === "receive" && !room.groupAnswering) {
        room.groupAnswering = true;
        const offer = this.peer.parseCode(signal.sdp, "offer");
        const answer = await this.peer.makeAnswer(room, offer);
        if (this.peer.session !== room) return;
        if (!room.connected) this.peer.status("Connecting directly…");
        this.queue(group, "answer", answer);
      } else if (signal.type === "answer" && room.role === "send" && !room.groupAnswered) {
        room.groupAnswered = true;
        await this.peer.applyAnswer(room, this.peer.parseCode(signal.sdp, "answer"));
      } else if (signal.type === "no-route" && room.role === "receive") {
        this.peer.pairingFailed(room, true);
      } else if (signal.type === "decline" || signal.type === "cancel") {
        this.peer.finish(room, signal.type === "decline"
          ? "The member declined, is busy, or no longer shares this file."
          : "The group member canceled the transfer.");
      }
    } catch (error) {
      if (signal.type === "request" && !room?.onRouteFailure) this.queue(group, "decline");
      if (error.name === "AbortError") return;
      if (room?.group === group || (signal.type !== "request" && this.peer.session === room)) {
        this.peer.finish(room, error.message);
      }
    }
  }
}
