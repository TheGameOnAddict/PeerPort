"use strict";

const paths = {
  guide: '<path d="M12 5c-2-2-6-2-9-1v14c3-1 7-1 9 1 2-2 6-2 9-1V4c-3-1-7-1-9 1Zm0 0v14"/>',
  friend: '<circle cx="10" cy="8" r="3.5"/><path d="M3 20v-2a6 6 0 0 1 11-3m4-4v7m-3.5-3.5h7"/>',
  brand: '<path d="M8 16.5 16.5 8M9 8h7.5v7.5M7 4.5h11A1.5 1.5 0 0 1 19.5 6v11a1.5 1.5 0 0 1-1.5 1.5h-2M4.5 17V7"/>',
  people: '<circle cx="9" cy="8" r="3"/><path d="M3 19v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2M16 5a3 3 0 0 1 0 6m2 2a4 4 0 0 1 3 4v2"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  connections: '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/><rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4m-6 4v-4h12v4"/>',
  activity: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
  settings: '<path d="m9 3-.5 2.2-2 1.2-2.2-.7-2 3.4L4 11v2l-1.7 1.9 2 3.4 2.2-.7 2 1.2L9 21h6l.5-2.2 2-1.2 2.2.7 2-3.4L20 13v-2l1.7-1.9-2-3.4-2.2.7-2-1.2L15 3z"/><circle cx="12" cy="12" r="3"/>',
  server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01m5-9h5m-5 9h5"/>',
  chevronRight: '<path d="m9 18 6-6-6-6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
  download: '<path d="M12 3v13m-5-5 5 5 5-5M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
  arrowUpRight: '<path d="M7 17 17 7M7 7h10v10"/>',
  arrowUp: '<path d="M12 19V5m-6 6 6-6 6 6"/>',
  arrowRight: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  search: '<circle cx="10.7" cy="10.7" r="6.5"/><path d="m16 16 4 4"/>',
  link: '<path d="M10 13.5a4 4 0 0 0 6 0l4-4a4 4 0 0 0-5.7-5.6l-2.1 2.1m1.8 4.5a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 5.7 5.6l2.1-2.1"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  archive: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M9 3h2M8 6h2m-1 3h2m-3 3h2"/><rect x="8" y="15" width="4" height="4" rx="1"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8m-8 4h6"/>',
  sheet: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 12h8v6H8zm4 0v6m-4-3h8"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  home: '<path d="m3 10 9-7 9 7v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 21v-8h6v8"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  sparkline: '<polyline points="1,24 79,24"/>'
};

const $ = (id) => document.getElementById(id);
function icon(name) {
  const box = name === "sparkline" ? "0 0 80 27" : "0 0 24 24";
  return `<svg aria-hidden="true" viewBox="${box}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${paths[name]}</svg>`;
}
document.querySelectorAll("[data-icon]").forEach((node) => { node.innerHTML = icon(node.dataset.icon); });

const key = document.querySelector('meta[name="peerport-key"]').content;
const pageInfo = {
  shares: ["Shares", "Create links for files on this device and share them directly."],
  peer: ["Peer Transfer", "Connect directly to another device."],
  groups: ["Peer Groups", "Share files directly with people you trust."],
  friends: ["Friends", "Reconnect, share files and invite people to your groups."],
  connections: ["Connections", "Monitor current downloads and end individual connections."],
  activity: ["Activity", "Review what happened during this sharing session."],
  settings: ["Settings", "Manage app behavior and download connections."]
};
let state = { shares: [], connections: [], events: [], active: 0, served: 0 };
let page = "shares";
let peerMethod = "once";
let selectedShare;
let fixedLink = false;
let folder;
let toastTimer;
let lastSample;
let speed = 0;
const speedSamples = Array(16).fill(0);
let requestVersion = 0;
let appliedVersion = 0;
let baseDraft = false;
let portDraft = false;
let directoryRequest = 0;
let addressBusy = "";
let testBusy = false;
const rendered = new Map();

const peerTransfer = new PeerTransfer({
  loadFile: (id, range, signal, group) => fetch(group
    ? "/api/groups/file/" + [group.id, group.file, group.member].map(encodeURIComponent).join("/")
    : "/api/peer-file/" + encodeURIComponent(id), {
    headers: range ? { "X-PeerPort-Key": key, Range: range } : { "X-PeerPort-Key": key },
    signal, cache: "no-store"
  }),
  openWriter: openPeerWriter,
  downloadBridge: {
    open: (file) => api("peer-download/open", file),
    close: (id) => api("peer-download/close", { id }),
    next: (id) => api("peer-download/next?id=" + encodeURIComponent(id)),
    async deliver(id, block, body, signal) {
      const response = await fetch(`/api/peer-download/block/${encodeURIComponent(id)}/${encodeURIComponent(block)}`, {
        method: "PUT", headers: { "X-PeerPort-Key": key }, body, signal
      });
      if (!response.ok) throw new Error("PeerPort could not forward a block to the local downloader.");
    }
  },
  formatSize: size,
  notify: showToast
});
const groupPage = new GroupPage({ api, peer: peerTransfer, formatSize: size, notify: showToast, icon });
groupPage.friends = new FriendsPage(groupPage);
const reversePage = new ReversePage({ api, refresh, formatSize: size, notify: showToast });
const oneTimePage = new OneTimePage(groupPage, reversePage);
groupPage.oneTime = oneTimePage;

const scopes = {
  lan: ["Local network only", "Send this link to someone on the same Wi-Fi or wired network. To reach someone elsewhere, choose another sharing method.", "Local link copied · Same network only"],
  device: ["This device only", "This address points back to the device that opens it. Select a network address in Settings or connect with a friend in PeerPort.", "Link copied · This device only"],
  private: ["Private network only", "Both devices need access to the same private network. For someone outside it, choose another sharing method.", "Link copied · Private network only"],
  custom: ["Custom download address", "Check this link from the recipient’s network. A custom host name may only resolve inside your network.", "Download link copied"],
  public: ["Internet address selected", "Test this link on a phone with Wi-Fi off. Your router and firewall must allow the connection.", "Download link copied"]
};
const guidePaths = {
  local: {
    steps: ["Connect both devices to the same Wi-Fi or wired network.", "In Shares, drop a file or choose Share a file. Copy its link and send it to the other person.", "They can paste it into a browser, IDM or AB Download Manager. Keep PeerPort open until the download finishes."],
    hint: "To pause access, open the file in Shares and choose Disable link. You can enable it again later.", action: "Share a file"
  },
  friend: {
    steps: ["Open Friends and choose Add friend. Send the friend code privately. They enter it once in their own PeerPort.", "Review the connection choices. Tor can reconnect you across networks. STUN helps find a direct file path. Each device chooses what to allow.", "Add a file in Shares, then turn it on beside your friend’s name in Friends. They choose Download and can open it in AB or IDM."],
    hint: "Keep both apps open. For a one-time exchange, open Peer Transfer.", action: "Open Friends"
  },
  link: {
    steps: ["Open Settings. If you already forwarded the port, choose Detect & use IPv4. Otherwise try Enable automatic access on a compatible router.", "Choose Copy test link. Open it on a phone with Wi-Fi off to check that someone outside your network can reach you.", "After the test works, copy a fresh link from Shares and send it. Keep the sender’s PeerPort open."],
    hint: "If your router blocks incoming connections, both people can use PeerPort’s Friends or Pair with codes. Regular links never contact Tor or STUN.", action: "Open connection settings"
  }
};
let showWelcome = true;
try { showWelcome = !localStorage.getItem("peerport.guide.seen"); } catch { /* Storage can be disabled. */ }
function dismissWelcome() {
  showWelcome = false;
  $("welcome").hidden = true;
  try { localStorage.setItem("peerport.guide.seen", "1"); } catch { /* Hidden for this session. */ }
}
function updateGuide(path) {
  const guide = guidePaths[path];
  $("guide-steps").replaceChildren(...guide.steps.map((step) => {
    const item = document.createElement("li");
    item.textContent = step;
    return item;
  }));
  $("guide-hint").textContent = guide.hint;
  $("guide-go").textContent = guide.action;
}
function openGuide(path = "local") {
  dismissWelcome();
  document.querySelector('input[name="guide-path"][value="' + path + '"]').checked = true;
  updateGuide(path);
  $("guide-dialog").showModal();
}
$("quick-guide").onclick = $("welcome-guide").onclick = () => openGuide();
$("welcome-dismiss").onclick = dismissWelcome;
$("share-scope-guide").onclick = () => openGuide("link");
$("scope-guide").onclick = () => { $("link-dialog").close(); openGuide("link"); };
$("guide-dialog").addEventListener("change", (event) => updateGuide(event.target.value));
$("guide-go").onclick = () => {
  const path = document.querySelector('input[name="guide-path"]:checked').value;
  $("guide-dialog").close();
  location.hash = {local: "shares", friend: "friends", link: "settings"}[path];
  if (path === "local") $("new-share").click();
};

function escapeText(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

function size(bytes) {
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let index = 0;
  while (bytes >= 1024 && index < units.length - 1) {
    bytes /= 1024;
    index += 1;
  }
  return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: index ? 1 : 0 }).format(bytes)} ${units[index]}`;
}

function age(then) {
  const seconds = Math.max(0, Math.floor(Date.now() / 1000 - then));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  return `${Math.floor(seconds / 3600)}h`;
}

function date(then) {
  return new Date(then * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function fileType(name) {
  const ext = name.includes(".") ? name.split(".").at(-1).toLowerCase() : "";
  if (["zip", "7z", "rar", "tar", "gz"].includes(ext)) return ["archive", "violet", ext.toUpperCase() + " archive"];
  if (["csv", "tsv", "xlsx", "ods"].includes(ext)) return ["sheet", "green", ext.toUpperCase() + " spreadsheet"];
  if (ext === "txt") return ["file", "blue", "Text document"];
  return ["file", "blue", ext ? ext.toUpperCase() + " file" : "File"];
}

async function api(path, data) {
  const headers = { "X-PeerPort-Key": key };
  const options = { headers, cache: "no-store" };
  if (data !== undefined) {
    options.method = "POST";
    options.body = JSON.stringify(data);
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch("/api/" + path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request failed.");
  return result;
}

function showToast(message) {
  $("toast-message").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 3300);
}

function setRows(id, markup) {
  if (rendered.get(id) === markup) return;
  const container = $(id);
  const focused = container.contains(document.activeElement) ? document.activeElement : null;
  const action = focused?.dataset.action;
  const identifier = focused?.dataset.id;
  container.innerHTML = markup;
  rendered.set(id, markup);
  if (action && identifier) {
    container.querySelector(`[data-action="${CSS.escape(action)}"][data-id="${CSS.escape(identifier)}"]`)?.focus();
  }
}

function empty(columns, symbol, title, text) {
  return `<tr><td colspan="${columns}"><div class="empty"><span class="metric-icon violet">${icon(symbol)}</span><strong>${title}</strong><p>${text}</p></div></td></tr>`;
}

function peerUpload() {
  const room = peerTransfer.session;
  if (!room?.upload || room.channel.readyState !== "open") return null;
  return room;
}

function renderShares() {
  const term = $("search").value.trim().toLowerCase();
  const visible = state.shares.filter((share) => share.name.toLowerCase().includes(term));
  $("share-count").textContent = state.shares.length;
  const scope = state.scope;
  const limited = ["lan", "private", "device"].includes(scope);
  $("share-scope-summary").textContent = limited ? scopes[scope][0] + ". " + {
    lan: "These links work on the same Wi-Fi or wired network.",
    private: "Recipients need access to the same private network.",
    device: "Use a network address to share a link with another device."
  }[scope] : "These links connect directly to your device. Test Internet access from another network.";
  $("share-scope-guide").hidden = !limited;
  $("share-notice").textContent = state.share_notice || "";
  $("table-footer").textContent = visible.length === state.shares.length
    ? `${visible.length} ${visible.length === 1 ? "file" : "files"} shared`
    : `${visible.length} of ${state.shares.length} files`;
  const peerFile = peerUpload()?.file.id;
  const rows = visible.map((share) => {
    const active = share.active + Number(share.id === peerFile);
    const [symbol, color, type] = fileType(share.name);
    return `<tr>
      <td><div class="file-cell"><span class="file-icon ${color}">${icon(symbol)}</span><span class="file-text"><button class="text-button" data-action="details" data-id="${share.id}">${escapeText(share.name)}</button><small>${escapeText(type)}</small></span></div></td>
      <td class="muted">${size(share.size)}</td>
      <td><span class="pill${share.enabled ? "" : " share-disabled"}"><i></i>${share.enabled ? (active ? "Transferring" : "Available") : "Disabled"}</span></td>
      <td><span class="connection-value">${icon("connections")}${active}</span></td>
      <td><div class="row-actions"><button class="button copy-button" data-action="copy" data-id="${share.id}" ${share.enabled ? "" : "disabled"}>${icon("link")} <span>Copy link</span></button><button class="icon-button more" data-action="details" data-id="${share.id}" aria-label="Link details">${icon("more")}</button></div></td>
    </tr>`;
  }).join("");
  setRows("share-rows", rows || (term
    ? empty(5, "search", "No matching files", "Try a different file name.")
    : empty(5, "folder", "No shared files yet", "Choose Share a file to create your first download link.")));
}

function renderConnections() {
  const connections = [...state.connections];
  const peer = peerUpload();
  if (peer) {
    const group = groupPage.groups.get(peer.group?.id);
    const member = group && groupPage.members(group).get(peer.group.member)?.name;
    const type = !group || group.temporary ? "Peer Transfer" : group.friend ? "Friend transfer" : group.name;
    connections.push({
      ...peer.upload, peer: true, route: "Direct peer", name: peer.file.name, length: peer.file.size,
      client: member && !group.temporary ? `${member} · ${type}` : type,
      sent: peer.sent
    });
  }
  $("connection-count").textContent = connections.length;
  const rows = connections.map((item) => {
    const range = item.route || (item.length ? `${item.start.toLocaleString()}–${(item.start + item.length - 1).toLocaleString()}` : "Empty file");
    return `<tr><td><div class="file-cell"><span class="file-icon blue">${icon("connections")}</span><span class="file-text"><strong>${escapeText(item.client)}</strong><small>${escapeText(item.name)}</small></span></div></td>
      <td class="muted">${range}</td><td><span class="progress-text"></span><progress max="${item.length || 1}" aria-label="Bytes sent"></progress></td><td class="muted connection-age"></td>
      <td><div class="row-actions"><button class="button danger" data-action="terminate" data-id="${item.id}" ${item.ending ? "disabled" : ""}>${icon("stop")} ${item.ending ? "Ending…" : "Terminate"}</button></div></td></tr>`;
  }).join("");
  setRows("connection-rows", rows || empty(5, "connections", "No live connections", "Active download requests will appear here."));
  connections.forEach((item, index) => {
    const row = $("connection-rows").rows[index];
    row.querySelector(".progress-text").textContent = item.peer ? `${size(item.sent)} sent` : `${size(item.sent)} / ${size(item.length)}`;
    row.querySelector("progress").value = item.sent;
    row.querySelector(".connection-age").textContent = age(item.created);
  });
}

function renderActivity() {
  const rows = state.events.map((item) => `<tr><td><strong>${escapeText(item.action)}</strong></td><td>${escapeText(item.name)}</td>
    <td class="muted">${item.bytes === null ? "—" : size(item.bytes)}</td><td class="muted">${date(item.at)}</td></tr>`).join("");
  setRows("activity-rows", rows || empty(4, "activity", "No activity yet", "Link and download events will appear here."));
}

function render() {
  $("metric-shares").textContent = state.shares.filter((share) => share.enabled).length;
  const active = state.active + Number(Boolean(peerUpload()));
  $("metric-connections").textContent = active;
  $("nav-count").textContent = active;
  const [speedValue, unit] = size(speed).split(" ");
  $("metric-speed").innerHTML = `${escapeText(speedValue)} <small>${unit}/s</small>`;
  $("metric-transfer").textContent = `${size(state.served)} sent this session`;
  $("sidebar-port").textContent = state.port ? `Port ${state.port}` : "Starting…";
  if (state.base && !baseDraft) $("base-address").value = state.base;
  if (state.port && !portDraft) {
    const publicAddress = state.address_kind === "public" ? new URL(state.base) : null;
    $("public-port").value = publicAddress ? (publicAddress.port || (publicAddress.protocol === "https:" ? 443 : 80)) : state.port;
  }
  const automatic = state.router?.url;
  const mode = automatic ? `Router · ${state.router.method || "automatic"}` : ({
    local: "Local network", public: "Public IPv4", ipv6: "Direct IPv6", manual: "Custom address", tailscale: "Tailscale"
  })[state.address_kind] || "Local network";
  $("active-mode").textContent = mode;
  $("address-mode").textContent = mode;
  if (state.active_base) {
    $("active-address").textContent = state.active_base;
    $("share-address").textContent = `${scopes[state.scope]?.[0] || mode} · ${state.active_base}`;
    $("forward-target").textContent = `Forward TCP to ${new URL(state.local_base).host}. PeerPort can set the public IPv4 used in your links.`;
  }
  $("address-notice").textContent = state.settings_notice || "";
  $("test-link").disabled = testBusy || !state.active_base;
  for (const id of ["router-toggle", "ipv6-use", "ipv6-test", "ipv6-stop", "public-use", "tailscale-use", "local-use", "save-address"]) {
    $(id).disabled = Boolean(addressBusy) || !state.router;
  }
  $("tailscale-use").textContent = addressBusy === "tailscale" ? "Checking Tailscale…" : "Use Tailscale address";
  $("tailscale-status").textContent = state.tailscale && !automatic
    ? `Using ${state.base}. Copy a fresh link from Shares.`
    : "Both devices need Tailscale and access to the sender’s device.";
  $("public-use").textContent = addressBusy === "public" ? "Detecting…" : "Detect & use IPv4";
  $("ipv6-use").textContent = addressBusy === "ipv6" ? "Checking IPv6…" : "Use IPv6 address";
  $("ipv6-test").textContent = addressBusy === "ipv6-test" ? "Checking listener and router…" : "Copy IPv6 test link";
  $("ipv6-status").textContent = state.ipv6_test || "";
  $("ipv6-stop").hidden = !state.ipv6_test || state.address_kind === "ipv6";
  $("router-toggle").textContent = addressBusy === "router"
    ? (automatic ? "Closing port…" : "Finding router…")
    : (automatic ? "Disable automatic access" : "Enable automatic access");
  $("router-status").textContent = automatic
    ? `Router port open at ${automatic}. Copy a fresh link and test it from another network.`
    : (state.router?.message || "Off · uses your regular download address");
  const attempts = state.router_attempts || [];
  $("router-checks").hidden = !attempts.length;
  setRows("router-attempts", attempts.map(({ method, message }) =>
    `<li><strong>${escapeText(method)}</strong> · ${escapeText(message)}</li>`).join(""));
  if ($("link-dialog").open) {
    const share = state.shares.find((item) => item.id === selectedShare);
    if (share) {
      if (!fixedLink) {
        if ($("share-url").value !== share.url) $("link-copy-status").textContent = "";
        $("share-url").value = share.url;
        $("share-url").dataset.scope = share.scope;
      }
      renderLinkControls(share);
    } else $("link-dialog").close();
  }
  if (page === "shares") renderShares();
  peerTransfer.updateShares(state.shares.filter((share) => share.enabled));
  reversePage.render(state);
  oneTimePage.update(state);
  groupPage.update(state);
  if (page === "connections") renderConnections();
  if (page === "activity") renderActivity();
}

function navigate() {
  const [section, method] = location.hash.slice(1).split("/");
  const oldGroupRoute = section === "peer" && method === "groups";
  const target = oldGroupRoute ? "groups" : section === "reverse" ? "peer" : section;
  if (oldGroupRoute) history.replaceState(null, "", "#groups");
  page = Object.hasOwn(pageInfo, target) ? target : "shares";
  if (page === "peer") {
    peerMethod = section === "reverse" ? "reverse"
      : ["pair", "reverse", "reverse-send", "reverse-receive"].includes(method) ? method : "once";
    if (section === "reverse") history.replaceState(null, "", "#peer/reverse");
    $("peer-one-time").hidden = peerMethod !== "once";
    $("one-back").hidden = peerMethod === "once";
    $("peer-pair-method").hidden = peerMethod !== "pair";
    $("peer-reverse-method").hidden = !peerMethod.startsWith("reverse");
    $("reverse-send-panel").hidden = peerMethod === "reverse-receive";
    $("reverse-receive-panel").hidden = peerMethod === "reverse-send";
  }
  if (page === "peer" || page === "groups" || page === "friends") {
    const slot = { groups: "group", friends: "friend", peer: "peer" }[page];
    const status = $("peer-shared-status");
    const parent = $(slot + "-status-slot");
    if (status.parentElement !== parent) parent.append(status);
    status.hidden = page === "peer" && peerMethod !== "pair";
    $("peer-ice-settings").hidden = peerMethod !== "pair";
  }
  $("group-page-actions").hidden = page !== "groups";
  $("friends-actions").hidden = page !== "friends";
  $("new-share").hidden = ["groups", "friends", "settings"].includes(page);
  $("welcome").hidden = page !== "shares" || !showWelcome;
  const [name, description] = pageInfo[page];
  $("page-title").textContent = name;
  $("crumb").textContent = name;
  $("page-description").textContent = description;
  $("metrics").hidden = page !== "shares";
  for (const route of Object.keys(pageInfo)) {
    $(route + "-panel").hidden = route !== page;
    const link = document.querySelector(`[data-page="${route}"]`);
    if (route === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  render();
  if (page === "groups") groupPage.revealSelectedGroup();
}

function setupNativeDrop() {
  if (!window.runtime?.OnFileDrop || !$("drop-zone").hidden) return;
  $("drop-zone").hidden = false;
  window.runtime.OnFileDrop(async (_x, _y, paths) => {
    if (page === "shares" && Array.isArray(paths)) await sharePaths(paths);
  }, true);
}

async function sharePaths(paths) {
  if (!paths?.length) return;
  let added = 0;
  let lastShare;
  let errorMessage;
  for (const path of paths) {
    try {
      lastShare = await api("shares", { path });
      added += 1;
    } catch (error) {
      errorMessage = error.message;
    }
  }
  location.hash = "shares";
  await refresh();
  if (added === 1 && paths.length === 1) showLink(lastShare);
  if (errorMessage) showToast(added ? `${added} shared. ${errorMessage}` : errorMessage);
  else if (added > 1) showToast(`${added} files shared · ${scopes[state.scope][0]}`);
}

function apply(snapshot, version) {
  if (version < appliedVersion) return;
  state = snapshot;
  appliedVersion = version;
  render();
}

async function refresh() {
  const version = ++requestVersion;
  try {
    const next = await api("state");
    if (version < appliedVersion) return;
    const now = performance.now();
    if (lastSample && now > lastSample.at) {
      speed = Math.max(0, (next.served - lastSample.bytes) * 1000 / (now - lastSample.at));
      speedSamples.shift();
      speedSamples.push(speed);
      const peak = Math.max(1, ...speedSamples);
      const points = speedSamples.map((sample, index) => `${1 + index * 5.2},${24 - 20 * sample / peak}`);
      document.querySelector(".sparkline polyline").setAttribute("points", points.join(" "));
    }
    lastSample = { at: now, bytes: next.served };
    $("sidebar-status").textContent = "Server online";
    document.body.classList.remove("offline");
    apply(next, version);
  } catch {
    $("sidebar-status").textContent = "Server offline";
    document.body.classList.add("offline");
  }
}

async function mutate(path, data) {
  const version = ++requestVersion;
  const snapshot = await api(path, data);
  apply(snapshot, version);
}

async function openPeerWriter(name, fileSize) {
  const chooseNative = window.go?.main?.Desktop?.ChooseSaveFile;
  if (!chooseNative) {
    const handle = await window.showSaveFilePicker({ suggestedName: name });
    return handle.createWritable();
  }
  const path = await chooseNative(name);
  if (!path) return null;
  const { id } = await api("incoming", { path, size: fileSize });
  const buffer = new Uint8Array(256 * 1024);
  let used = 0;
  let sent = 0;

  async function flush() {
    if (!used) return;
    const response = await fetch("/api/incoming/" + id, {
      method: "PUT", body: buffer.subarray(0, used),
      headers: { "X-PeerPort-Key": key, "X-PeerPort-Offset": String(sent) }
    });
    if (!response.ok) throw new Error((await response.json()).error);
    sent += used;
    used = 0;
  }
  return {
    async write(bytes) {
      if (used + bytes.length > buffer.length) await flush();
      buffer.set(bytes, used);
      used += bytes.length;
    },
    async close() {
      await flush();
      await api("incoming/finish", { id });
    },
    abort() {
      return api("incoming/cancel", { id });
    }
  };
}

function renderLinkControls(share) {
  const scope = $("share-url").dataset.scope;
  const [title, detail] = scopes[scope] || scopes.custom;
  $("link-scope").hidden = !share.enabled;
  $("scope-title").textContent = title;
  $("scope-detail").textContent = detail;
  $("scope-guide").hidden = !["lan", "private", "device"].includes(scope);
  $("toggle-share").textContent = share.enabled ? "Disable link" : "Enable link";
  $("copy-from-dialog").disabled = !share.enabled;
  $("link-access").textContent = share.enabled
    ? "Send this link to the recipient or paste it into a download manager."
    : "This share is disabled. Enable it to let recipients use the link.";
}

function showLink(share, preserveAddress = false) {
  selectedShare = share.id;
  fixedLink = preserveAddress;
  $("link-name").textContent = share.name;
  $("share-url").value = share.url;
  $("share-url").dataset.scope = share.scope || "custom";
  $("link-copy-status").textContent = "";
  renderLinkControls(share);
  if (!$("link-dialog").open) $("link-dialog").showModal();
}

async function copyLink(share, preserveAddress = false) {
  try {
    await navigator.clipboard.writeText(share.url);
    const message = (scopes[share.scope] || scopes.custom)[2];
    if ($("link-dialog").open) $("link-copy-status").textContent = message;
    else showToast(message);
  } catch {
    showLink(share, preserveAddress);
    $("share-url").select();
  }
}

async function browse(path) {
  const version = ++directoryRequest;
  $("browser").hidden = false;
  $("file-list").textContent = "Loading…";
  try {
    const result = await api("browse?path=" + encodeURIComponent(path || ""));
    if (version !== directoryRequest) return;
    folder = result;
    $("folder-path").textContent = folder.path;
    $("folder-path").title = folder.path;
    $("folder-up").disabled = folder.parent === folder.path;
    $("file-list").innerHTML = folder.entries.map((entry, index) =>
      `<button type="button" class="picker-entry" data-index="${index}">${icon(entry.folder ? "folder" : "file")} <span>${escapeText(entry.name)}</span>${entry.folder ? icon("chevronRight") : ""}</button>`
    ).join("") || '<p class="picker-message">This folder is empty.</p>';
  } catch (error) {
    if (version === directoryRequest) $("file-list").textContent = error.message;
  }
}

$("new-share").addEventListener("click", async () => {
  const choose = window.go?.main?.Desktop?.ChooseShareFiles;
  if (choose) {
    $("new-share").disabled = true;
    try {
      await sharePaths(await choose());
    } catch (error) {
      showToast(error.message || "Could not open the file picker.");
    } finally {
      $("new-share").disabled = false;
    }
    return;
  }
  $("share-form").reset();
  $("share-error").textContent = "";
  $("browser").hidden = true;
  $("share-dialog").showModal();
});
document.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => button.closest("dialog").close()));
$("browse-toggle").addEventListener("click", () => {
  if ($("browser").hidden) browse(folder?.path);
  else $("browser").hidden = true;
});
$("folder-up").addEventListener("click", () => { if (folder) browse(folder.parent); });
$("folder-home").addEventListener("click", () => browse());
$("file-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-index]");
  if (!button || !folder) return;
  const entry = folder.entries[Number(button.dataset.index)];
  if (entry.folder) browse(entry.path);
  else {
    $("file-path").value = entry.path;
    $("file-path").focus();
  }
});
$("search").addEventListener("input", renderShares);
$("base-address").addEventListener("input", () => { baseDraft = true; });
$("public-port").addEventListener("input", () => { portDraft = true; });

$("share-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  $("share-error").textContent = "";
  try {
    const share = await api("shares", { path: $("file-path").value });
    $("share-dialog").close();
    location.hash = "shares";
    await refresh();
    showLink(share);
  } catch (error) {
    $("share-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

async function changeAddress(action, path, data, message, errorId = action + "-error") {
  addressBusy = action;
  for (const id of ["router-error", "public-error", "ipv6-error", "local-error", "settings-error", "tailscale-error"]) {
    $(id).textContent = "";
  }
  render();
  try {
    await api(path, data);
    baseDraft = false;
    if (action === "public" || action === "local") portDraft = false;
    await refresh();
    showToast(message);
  } catch (error) {
    if (action === "router") {
      await refresh();
      $("router-checks").open = true;
    }
    $(errorId).textContent = error.message;
  } finally {
    addressBusy = "";
    render();
  }
}

$("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  changeAddress("settings", "settings", { base: $("base-address").value }, "Download address saved");
});

$("router-toggle").addEventListener("click", () => {
  const enabled = !state.router?.url;
  changeAddress("router", "router", { enabled }, enabled ? "Automatic download address set" : "Automatic access disabled");
});

$("public-form").addEventListener("submit", (event) => {
  event.preventDefault();
  changeAddress("public", "address/public", { port: Number($("public-port").value) }, "Public IPv4 set for download links");
});

$("ipv6-use").addEventListener("click", () => changeAddress("ipv6", "address/ipv6", {}, "Direct IPv6 set for download links"));
$("ipv6-stop").addEventListener("click", () => changeAddress("ipv6", "address/ipv6/stop", {}, "IPv6 test stopped"));
$("ipv6-test").addEventListener("click", async () => {
  addressBusy = "ipv6-test";
  $("ipv6-error").textContent = "";
  render();
  try {
    const share = await api("address/ipv6/test", {});
    await refresh();
    await copyLink(share, true);
  } catch (error) {
    $("ipv6-error").textContent = error.message;
  } finally {
    addressBusy = "";
    render();
  }
});
$("local-use").addEventListener("click", () => changeAddress("local", "address/local", {}, "Local network address set"));
$("tailscale-use").addEventListener("click", () => changeAddress("tailscale", "tailscale", {}, "Tailscale download address set"));

$("test-link").addEventListener("click", async () => {
  testBusy = true;
  render();
  try {
    const share = await api("test-link", {});
    await refresh();
    await copyLink(share);
  } catch (error) {
    showToast(error.message);
  } finally {
    testBusy = false;
    render();
  }
});

$("share-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const share = state.shares.find((item) => item.id === button.dataset.id);
  if (!share) return;
  if (button.dataset.action === "copy") copyLink(share);
  else showLink(share);
});
$("copy-from-dialog").addEventListener("click", () => {
  copyLink({ id: selectedShare, name: $("link-name").textContent, url: $("share-url").value, scope: $("share-url").dataset.scope, enabled: true }, fixedLink);
});
$("toggle-share").addEventListener("click", async () => {
  const share = state.shares.find((item) => item.id === selectedShare);
  if (!share) return;
  $("toggle-share").disabled = true;
  try {
    await api("shares/enabled", { id: share.id, enabled: !share.enabled });
    await refresh();
    showToast(share.enabled ? "Share disabled" : "Share enabled");
  } catch (error) {
    showToast(error.message);
  } finally {
    $("toggle-share").disabled = false;
  }
});
$("revoke-share").addEventListener("click", async () => {
  if (!window.confirm("Revoke this link and end its active downloads?")) return;
  $("revoke-share").disabled = true;
  try {
    await mutate("revoke", { id: selectedShare });
    $("link-dialog").close();
    showToast("Download link revoked");
  } catch (error) {
    showToast(error.message);
  } finally {
    $("revoke-share").disabled = false;
  }
});
$("connection-rows").addEventListener("click", async (event) => {
  const button = event.target.closest('[data-action="terminate"]');
  if (!button) return;
  button.disabled = true;
  if (button.dataset.id.startsWith("peer:")) {
    const room = peerUpload();
    if (room?.upload.id === button.dataset.id) {
      peerTransfer.finish(room, "Connection terminated.");
      showToast("Connection terminated");
    }
    render();
    return;
  }
  try {
    await mutate("terminate", { id: button.dataset.id });
    showToast("Connection terminated");
  } catch (error) {
    button.disabled = false;
    showToast(error.message);
  }
});

window.addEventListener("hashchange", navigate);
window.addEventListener("load", setupNativeDrop);
setupNativeDrop();
navigate();
async function poll() {
  await refresh();
  setupNativeDrop();
  setTimeout(poll, 1000);
}
poll();


const autoUpdates = $("auto-updates");
autoUpdates.checked = localStorage.getItem("peerport.autoUpdates") !== "off";
autoUpdates.addEventListener("change", () => {
  localStorage.setItem("peerport.autoUpdates", autoUpdates.checked ? "on" : "off");
});
let availableUpdate = null;
function renderUpdateOffer() {
  if (!availableUpdate) return;
  const native = Boolean(window.go?.main?.Desktop?.InstallUpdate);
  $("install-update").hidden = !native;
  $("settings-install-update").hidden = !native;
  $("update-banner-detail").textContent = native
    ? "Install the update from PeerPort." : "Download the Windows build from GitHub.";
}
window.addEventListener("load", renderUpdateOffer);

async function checkForUpdate(manual) {
  const button = $("check-update");
  if (button.disabled) return;
  button.disabled = true;
  const status = $("update-status");
  if (manual) status.textContent = "Checking GitHub…";
  try {
    const { version, update } = await api("check-update", {});
    availableUpdate = update;
    $("update-banner").hidden = !update;
    $("settings-install-update").hidden = !update;
    if (update) {
      renderUpdateOffer();
      $("update-title").textContent = `PeerPort ${update.version} is available`;
      $("update-link").href = update.url;
      $("update-banner").hidden = false;
    }
    if (manual) status.textContent = update ? "A newer release is available." : `PeerPort ${version} is up to date.`;
  } catch (error) {
    if (manual) status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}
$("update-link").addEventListener("click", (event) => {
  if (window.runtime?.BrowserOpenURL) {
    event.preventDefault();
    window.runtime.BrowserOpenURL(event.currentTarget.href);
  }
});
const updateDialog = $("update-dialog");
const updateConfirm = $("update-confirm");
const updateCancel = $("update-cancel");
function openUpdateDialog() {
  if (!availableUpdate) return;
  $("update-dialog-title").textContent = `Update to PeerPort ${availableUpdate.version}`;
  $("install-update-status").textContent = "";
  $("install-update-error").textContent = "";
  updateDialog.showModal();
}
$("install-update").addEventListener("click", openUpdateDialog);
$("settings-install-update").addEventListener("click", openUpdateDialog);
updateCancel.addEventListener("click", () => updateDialog.close());
updateDialog.addEventListener("cancel", (event) => {
  if (updateConfirm.disabled) event.preventDefault();
});
updateConfirm.addEventListener("click", async () => {
  const update = availableUpdate;
  const desktop = window.go?.main?.Desktop;
  if (!update || !desktop?.InstallUpdate) return;
  updateConfirm.disabled = updateCancel.disabled = true;
  $("install-update-error").textContent = "";
  $("install-update-status").textContent = "Downloading and verifying the update…";
  try {
    await desktop.InstallUpdate(update.version);
    $("install-update-status").textContent = "Restarting PeerPort…";
  } catch (error) {
    $("install-update-status").textContent = "";
    $("install-update-error").textContent = error?.message || String(error);
    updateConfirm.disabled = updateCancel.disabled = false;
  }
});
$("update-dismiss").addEventListener("click", () => { $("update-banner").hidden = true; });
$("check-update").addEventListener("click", () => { void checkForUpdate(true); });
if (autoUpdates.checked) void checkForUpdate(false);
async function setupTrayPreference() {
  const desktop = window.go?.main?.Desktop;
  const toggle = $("close-to-tray");
  if (!desktop?.CloseToTrayEnabled || !desktop.SetCloseToTray || !$("tray-setting").hidden) return;
  $("tray-setting").hidden = false;
  try {
    toggle.checked = await desktop.CloseToTrayEnabled();
    toggle.disabled = false;
  } catch {
    $("tray-error").textContent = "Couldn’t load the tray setting.";
    return;
  }
  toggle.addEventListener("change", async () => {
    const enabled = toggle.checked;
    toggle.disabled = true;
    $("tray-error").textContent = "";
    try {
      await desktop.SetCloseToTray(enabled);
    } catch {
      toggle.checked = !enabled;
      $("tray-error").textContent = "Couldn’t save the tray setting.";
    } finally {
      toggle.disabled = false;
    }
  });
}
window.addEventListener("load", setupTrayPreference);
void setupTrayPreference();
