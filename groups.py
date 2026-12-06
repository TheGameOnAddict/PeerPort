"""Persistent private groups and their authenticated signaling mailboxes."""
import base64
import copy
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from onion import HOST, OnionRouteError, is_onion
from preferences import load_settings, save_settings

ROUTE = "/pp-group/v1"
LIMIT = 512_000
PRESENCE = 20
LIFETIME = 120
MAX_MEMBERS = 64
MAX_GROUPS = 16
MAX_FRIENDS = 48
TRANSFER_LIFETIME = 24 * 60 * 60
MAX_GRANTS = 64
MAX_SIGNALS = 128
MAX_INVITES = 128


class GroupConnectionError(ValueError):
    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = retryable


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def uid():
    return secrets.token_hex(16)


def is_hex(value, length=32):
    return isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value) is not None


def checked_id(value):
    if not is_hex(value):
        raise ValueError("Invalid group identifier.")
    return value


def label(value, limit=60):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError("Enter a name within the displayed length limit.")
    return value.strip()


def endpoint(value):
    if not isinstance(value, str) or len(value) > 300 or not value.isascii():
        raise ValueError("Enter a reachable PeerPort download address.")
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.port == 0):
        raise ValueError("Use the download address from Settings, including its port.")
    if is_onion(parsed.hostname):
        if (not HOST.fullmatch(parsed.hostname) or parsed.scheme != "http"
                or parsed.port not in (None, 80) or parsed.netloc.lower() not in (parsed.hostname, parsed.hostname + ":80")):
            raise ValueError("Use a complete v3 onion address.")
        return f"http://{parsed.hostname}"
    if not re.fullmatch(r"[A-Za-z0-9.:%_\[\]-]+", parsed.netloc):
        raise ValueError("Invalid group host address.")
    return f"{parsed.scheme}://{parsed.netloc}"


def local_endpoint(value):
    host = urlsplit(value).hostname
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        host = host.rstrip(".").lower()
        return "." not in host or host.endswith((".local", ".localhost", ".home.arpa"))


def unreachable_primary(address):
    if is_onion(urlsplit(address).hostname):
        return ("Couldn’t reach the group through Tor. Keep the host open while its address is published, then retry. "
                "If Tor is blocked, use Pair with codes or ask the host for a reachable address.")
    if local_endpoint(address):
        return (f"Can’t reach or verify the primary host at {address}. This is a local or private address. "
                "For friends on another network, ask the host for a reachable address or a fresh invite.")
    return (f"Can’t reach or verify the primary host at {address}. Ask the host to keep PeerPort open "
            "and test their download address from another network.")


def signed_request(group, **payload):
    nonce = uid()
    credential = {name: group[name] for name in ("claim", "issued_display") if name in group}
    return nonce, encode({"id": group["id"], "member": group["member"], "display": group["display"],
                          "nonce": nonce, "at": int(time.time()), **credential, **payload})


def mac(key, payload):
    return hmac.new(bytes.fromhex(key), payload, hashlib.sha256).hexdigest()


def member_key(root, group, member, name):
    return mac(root, b"member:" + encode([group, member, name]))


def proof(key, kind, body, nonce=""):
    return mac(key, kind + nonce.encode("ascii") + b":" + body)


def invite_key(root, group, member):
    return mac(root, b"invite:" + encode([group, member]))


def active_key(root, group, member, claim):
    return mac(root, b"active:" + encode([group, member, claim]))


def wrap_secret(key, nonce, purpose, secret):
    # The signed response binds the fresh request nonce. Each 32-byte secret
    # gets a separate HMAC-derived mask so credentials are never sent in clear.
    mask = bytes.fromhex(proof(key, b"enrollment-", purpose, nonce))
    return bytes(value ^ pad for value, pad in zip(bytes.fromhex(secret), mask)).hex()


def transfer_setup(value):
    if not isinstance(value, dict) or value.get("mode") not in ("always", "ask", "off"):
        raise ValueError("Choose a transfer method for this group.")
    mode = value["mode"]
    servers = value.get("servers")
    if mode == "off":
        return {"mode": mode, "servers": []}
    if not isinstance(servers, list) or not 1 <= len(servers) <= 4:
        raise ValueError("Enter one to four STUN servers.")
    for server in servers:
        match = (re.fullmatch(r"stun:(?:[a-z0-9.-]+|\[[0-9a-f:]+\])(?::([0-9]{1,5}))?", server, re.I | re.ASCII)
                 if isinstance(server, str) and len(server) <= 256 else None)
        if not match or (match[1] and not 1 <= int(match[1]) <= 65535):
            raise ValueError("Enter a STUN address with a valid host and optional port.")
    return {"mode": mode, "servers": list(servers)}


def code_for(record, backup):
    fields = ("id", "name", "member", "display", "key", "hosts")
    payload = {**{key: record[key] for key in fields}, "version": 2, "backup": backup}
    prefix = "peerport-group:"
    if record.get("friend_host"):
        payload["friend_host"] = record["friend_host"]
        prefix = "peerport-transfer:" if record.get("temporary") else "peerport-friend:"
    return prefix + base64.urlsafe_b64encode(encode(payload)).decode("ascii").rstrip("=")


def read_code(code):
    if not isinstance(code, str) or not code.startswith(("peerport-group:", "peerport-friend:", "peerport-transfer:")) or len(code) > 4096:
        raise ValueError("Paste the complete PeerPort group invite.")
    try:
        prefix, raw = code.split(":", 1)
        data = json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=True))
        hosts = data["hosts"]
        if not isinstance(hosts, list) or len(hosts) not in (1, 2):
            raise ValueError()
        group = {"id": checked_id(data["id"]), "member": checked_id(data["member"]),
                 "name": label(data["name"]), "display": label(data["display"]),
                 "hosts": [endpoint(host) for host in hosts], "key": data["key"], "grants": {}}
        if not is_hex(group["key"], 64):
            raise ValueError()
        if data.get("version") == 2:
            if type(data.get("backup")) is not bool or (data["backup"] and len(hosts) != 2) or "root" in data:
                raise ValueError()
            group.update(version=2, backup=data["backup"])
        elif "root" in data:
            if (len(hosts) != 2 or not is_hex(data["root"], 64)
                    or not hmac.compare_digest(group["key"], member_key(data["root"], group["id"], group["member"], group["display"]))):
                raise ValueError()
            group.update(root=data["root"], role="backup")
        if prefix in ("peerport-friend", "peerport-transfer"):
            if group.get("version") != 2 or group["backup"] or len(hosts) != 1:
                raise ValueError()
            group["friend"] = checked_id(data["friend_host"])
            if group["friend"] == group["member"]:
                raise ValueError()
            if prefix == "peerport-transfer":
                if not is_onion(urlsplit(group["hosts"][0]).hostname):
                    raise ValueError()
                group["temporary"] = True
        return group
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise ValueError("This group invite is invalid.") from None


def allows_member(grant, member):
    return member not in grant.get("except", ()) if grant.get("all") else member in grant["to"]


def catalog_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_GRANTS:
        raise ValueError("Too many group shares.")
    catalog = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("to"), list) or len(row["to"]) > MAX_MEMBERS:
            raise ValueError("Invalid group share.")
        size = row.get("size")
        if type(size) is not int or not 0 <= size < 1 << 53:
            raise ValueError("Invalid shared file size.")
        name = row.get("name")
        label(name, 255)
        excluded = row.get("except", [])
        if not isinstance(excluded, list) or len(excluded) > MAX_MEMBERS:
            raise ValueError("Invalid group share exclusions.")
        catalog.append({"id": checked_id(row.get("id")), "name": name,
                        "size": size, "to": {checked_id(item) for item in row["to"]},
                        "all": row.get("all") is True, "except": {checked_id(item) for item in excluded}})
    return catalog


def check_signals(signals):
    if not isinstance(signals, list) or len(signals) > 4:
        raise ValueError("Too many signaling messages.")
    checked = []
    for signal in signals:
        if not isinstance(signal, dict):
            raise ValueError("Invalid signaling message.")
        kind = signal.get("type")
        if kind not in ("request", "offer", "answer", "decline", "cancel", "no-route"):
            raise ValueError("Invalid signaling message type.")
        data = {"id": checked_id(signal.get("id")), "session": checked_id(signal.get("session")),
                "file": checked_id(signal.get("file")), "to": checked_id(signal.get("to")), "type": kind}
        if kind == "request" and signal.get("stun") is True:
            data["stun"] = True
        if kind in ("offer", "answer"):
            code = signal.get("sdp")
            if not isinstance(code, str) or not 1 <= len(code.encode("utf-8")) <= 24_000:
                raise ValueError("Invalid connection description.")
            data["sdp"] = code
        checked.append(data)
    return checked


def acknowledgments(items):
    if not isinstance(items, list) or len(items) > MAX_SIGNALS:
        raise ValueError("Invalid signaling acknowledgments.")
    return [checked_id(item) for item in items]


class Mailbox:
    def __init__(self):
        self.members = {}
        self.messages = {}
        self.nonces = {}
        self.acks = {}
        self.friend_invites = []

    def sync(self, request, now):
        member = request["member"]
        nonce = request["nonce"]
        catalog = catalog_rows(request.get("catalog"))
        signals = check_signals(request.get("signals"))
        ack = acknowledgments(request.get("ack"))
        self.nonces = {key: expiry for key, expiry in self.nonces.items() if expiry > now}
        if (member, nonce) in self.nonces or len(self.nonces) >= 8192:
            raise ValueError("This group request has already been used or the host is busy.")
        self.nonces[member, nonce] = now + 2 * LIFETIME
        if member not in self.members and len(self.members) >= MAX_MEMBERS:
            self.members = {key: value for key, value in self.members.items() if value["seen"] + PRESENCE > now}
            if len(self.members) >= MAX_MEMBERS:
                raise ValueError("The group is full.")
        self.members[member] = {"id": member, "name": request["display"], "seen": now, "catalog": catalog}
        self.messages = {key: item for key, item in self.messages.items() if item[0] > now}
        for signal in signals:
            target = signal["to"]
            if target == member:
                continue
            if signal["type"] == "offer" and not any(
                file["id"] == signal["file"] and allows_member(file, target) for file in catalog
            ):
                continue
            key = (member, signal["id"])
            if key not in self.messages and len(self.messages) < MAX_SIGNALS:
                self.messages[key] = (now + LIFETIME, {**signal, "from": member})
        members = []
        files = []
        for owner, info in self.members.items():
            online = info["seen"] + PRESENCE > now
            members.append({"id": owner, "name": info["name"], "online": online})
            if owner != member and online:
                for file in info["catalog"]:
                    if allows_member(file, member):
                        files.append({"owner": owner, **{field: file[field] for field in ("id", "name", "size")}})
        self.acks = {key: expiry for key, expiry in self.acks.items() if expiry > now}
        for message_id in ack:
            if any(msg["id"] == message_id and msg["to"] == member for _, msg in self.messages.values()):
                self.acks[member, message_id] = now + LIFETIME
        outgoing = [msg for _, msg in self.messages.values()
                    if msg["to"] == member and (member, msg["id"]) not in self.acks]
        # Keep a response within the wire limit, even if many peers are active.
        return {"members": members, "files": files[:80], "signals": outgoing[:6]}


class Groups:
    def __init__(self, path):
        self.path = path
        self.onion = None
        self.route_lock = threading.RLock()
        self.lock = threading.RLock()
        self.mailboxes = {}
        self.onion_contacts = {}
        self.error = ""
        try:
            settings = load_settings(path, limit=4_000_000, strict=True)
            self.records = settings.get("groups", {})
            self.device_key = settings.get("device")
            if not is_hex(self.device_key, 64):
                self.device_key = secrets.token_hex(32)
            if not isinstance(self.records, dict):
                raise ValueError()
        except (OSError, ValueError):
            self.records = {}
            self.device_key = secrets.token_hex(32)
            self.error = "PeerPort couldn’t read its saved groups. Check the settings folder."

    def restore_host(self):
        with self.route_lock, self.lock:
            for group in self.records.values():
                if any(local and is_onion(urlsplit(host).hostname) for host, local in self.jobs(group)):
                    try:
                        self.onion.address()
                    except (ValueError, OSError):
                        pass  # Group sync reports progress and retries a failed startup.
                    break

    def release_onion(self):
        if self.onion:
            with self.lock:
                groups = list(self.records.values())
            active = any(is_onion(urlsplit(host).hostname) for group in groups for host in group["hosts"])
            hosting = any(local and is_onion(urlsplit(host).hostname) for group in groups
                          for host, local in self.jobs(group))
            self.onion.release(active, hosting)

    @staticmethod
    def jobs(group):
        return [(host, group.get("role") == role) for role, host in zip(("primary", "backup"), group["hosts"])]

    def persist(self, group, group_id):
        if (group or self.records.get(group_id, {})).get("temporary"):
            if group is None:
                self.records.pop(group_id, None)
            else:
                self.records[group_id] = group
            return
        if self.error:
            raise ValueError(self.error)
        records = {**self.records}
        if group is None:
            records.pop(group_id, None)
        else:
            records[group_id] = group
        self.save_records(records)
        self.records = records

    def save_records(self, records):
        save_settings(self.path, {"groups": {key: value for key, value in records.items() if not value.get("temporary")},
                                  "device": self.device_key})

    def record(self, group_id):
        group = self.records.get(checked_id(group_id))
        if group is None:
            raise ValueError("This group isn’t saved on this device.")
        if group.get("temporary") and group.get("expires", float("inf")) <= time.time():
            raise ValueError("This one-time transfer has expired.")
        return group

    def views(self):
        with self.lock:
            return {"groups": [self.view(group) for group in self.records.values() if not group.get("temporary")], "error": self.error}

    @staticmethod
    def view(group):
        return {key: group[key] for key in ("id", "name", "member", "display", "hosts", "grants")} | {
            "role": group.get("role", "member"), "known": group.get("known", {}), "friend": group.get("friend"),
            "temporary": bool(group.get("temporary")),
            "transfer_setup": group.get("transfer_setup"),
            "invites": Groups.invite_views(group), "primary_local": local_endpoint(group["hosts"][0]),
        }

    def get_transfer_setup(self, group_id):
        with self.lock:
            return self.record(group_id).get("transfer_setup")

    def set_transfer_setup(self, group_id, setup):
        with self.lock:
            group = {**self.record(group_id), "transfer_setup": transfer_setup(setup)}
            self.persist(group, group_id)
            return self.view(group)

    def check_capacity(self, friend):
        count = sum(bool(g.get("friend")) == friend for g in self.records.values() if not g.get("temporary"))
        if count >= (MAX_FRIENDS if friend else MAX_GROUPS):
            raise ValueError("Remove a saved friend first." if friend else "Remove a saved group first.")

    def create(self, name, display, primary, backup, setup=None, friend=False, share=None):
        with self.lock:
            if share is None:
                self.check_capacity(friend)
            else:
                self.check_temporary_capacity()
            hosts = [endpoint(primary)]
            if backup:
                hosts.append(endpoint(backup))
                if hosts[0] == hosts[1]:
                    raise ValueError("Use a different address for the backup host.")
            group_id, member, root = uid(), uid(), secrets.token_hex(32)
            group = {"id": group_id, "name": label(name), "display": label(display), "member": member,
                     "hosts": hosts, "root": root, "role": "primary", "grants": {}, "known": {}}
            if setup is not None:
                group["transfer_setup"] = transfer_setup(setup)
            if friend:
                if backup:
                    raise ValueError("Friend connections have one host.")
                contact = uid()
                group.update(friend=contact, invites={contact: {"display": group["name"], "backup": False}})
            if share is not None:
                group.update(temporary=True, expires=time.time() + TRANSFER_LIFETIME,
                             grants={share: {"id": uid(), "to": [contact]}})
            group["key"] = member_key(root, group_id, member, group["display"])
            self.persist(group, group_id)
            return self.view(group)

    @staticmethod
    def invite_views(group):
        return [{"id": member, "display": invite["display"], "backup": invite["backup"],
                 "status": "used" if invite.get("claim") else "revoked" if invite.get("revoked") else "pending"}
                for member, invite in reversed(list(group.get("invites", {}).items()))]

    def invite(self, group_id, display, backup, friend=None):
        with self.lock:
            group = self.record(group_id)
            if group.get("friend") or group.get("role") != "primary" or (backup and len(group["hosts"]) != 2):
                raise ValueError("Create invites on the primary host.")
            if friend:
                contact = self.record(friend)
                if backup or not contact.get("friend") or contact.get("temporary") or not self.friend_key(contact):
                    raise ValueError("Connect with this friend before inviting them.")
            member, display = uid(), label(display)
            invites = dict(group.get("invites", {}))
            if len(invites) >= MAX_INVITES:
                invites = {id: invite for id, invite in invites.items() if not invite.get("revoked")}
            if len(invites) >= MAX_INVITES:
                raise ValueError("Revoke an unused invite before creating another.")
            if backup and any(invite["backup"] and not invite.get("revoked") for invite in invites.values()):
                raise ValueError("This group already has a backup invite. Revoke it first if it’s unused.")
            invites[member] = {"display": display, "backup": backup}
            if friend:
                if any(i.get("friend") == friend and not (i.get("claim") or i.get("revoked")) for i in invites.values()):
                    raise ValueError("This friend already has a pending invite to this group.")
                invites[member]["friend"] = friend
            person = {**group, "member": member, "display": display,
                      "key": invite_key(group["root"], group_id, member)}
            self.persist({**group, "invites": invites}, group_id)
            return {"code": code_for(person, backup), "group": self.view(self.records[group_id])}

    def friend_code(self, group_id):
        with self.lock:
            group = self.record(group_id)
            member = group.get("friend")
            invite = group.get("invites", {}).get(member, {})
            if not invite or invite.get("claim") or invite.get("revoked"):
                raise ValueError("This friend code is no longer available.")
            return code_for({**group, "name": group["display"], "display": invite["display"],
                             "friend_host": group["member"], "member": member,
                             "key": invite_key(group["root"], group_id, member)}, False)

    @staticmethod
    def friend_key(contact):
        if contact.get("role") != "primary":
            return contact["key"]
        member = contact["friend"]
        claim = contact["invites"][member].get("claim")
        return active_key(contact["root"], contact["id"], member, claim) if claim else None

    def friend_offers(self, contact):
        # Only the two enrolled devices know the wrapping key. Reuse the
        # enrollment secret wrapping with a separate purpose and unique invite ID.
        key = self.friend_key(contact)
        if not key:
            return []
        offers = []
        for group in self.records.values():
            for member, invite in group.get("invites", {}).items():
                if invite.get("friend") != contact["id"] or invite.get("revoked") or invite.get("claim"):
                    continue
                secret = invite_key(group["root"], group["id"], member)
                offers.append(code_for({**group, "member": member, "display": invite["display"],
                                        "key": wrap_secret(key, member, b"friend-invite", secret)}, False))
        return offers

    def read_friend_offers(self, contact, offers):
        if not isinstance(offers, list) or len(offers) > MAX_GROUPS:
            raise ValueError("Invalid friend invitation list.")
        output = []
        key = self.friend_key(contact)
        for code in offers:
            group = read_code(code)
            if group.get("version") != 2 or group.get("friend") or group.get("backup"):
                raise ValueError("Invalid friend invitation.")
            if key and group["id"] not in self.records and group["member"] not in contact.get("dismissed", []):
                group["key"] = wrap_secret(key, group["member"], b"friend-invite", group["key"])
                output.append({"name": group["name"], "member": group["member"], "code": code_for(group, False)})
        return output

    def dismiss_friend_invite(self, group_id, member):
        with self.lock:
            group = self.record(group_id)
            if not group.get("friend"):
                raise ValueError("Choose a saved friend.")
            dismissed = group.get("dismissed", [])
            if checked_id(member) not in dismissed:
                self.persist({**group, "dismissed": [*dismissed[-127:], member]}, group_id)

    def revoke_invite(self, group_id, member):
        with self.lock:
            group = self.record(group_id)
            invites = dict(group.get("invites", {}))
            invite = invites.get(checked_id(member))
            if group.get("role") != "primary" or not invite:
                raise ValueError("This invite isn’t available on this device.")
            if invite.get("claim"):
                raise ValueError("This invite was already used.")
            self.persist(self.revoke_unused(group, {member}), group_id)
            return self.view(self.records[group_id])

    @staticmethod
    def revoke_unused(group, members):
        invites = {member: ({**invite, "revoked": True} if member in members else invite)
                   for member, invite in group["invites"].items()}
        grants = {}
        for token, grant in group["grants"].items():
            recipients = [recipient for recipient in grant["to"] if recipient not in members]
            if grant.get("all") or recipients:
                grants[token] = {**grant, "to": recipients}
                if grant.get("all"):
                    grants[token]["except"] = [member for member in grant["except"] if member not in members]
        return {**group, "invites": invites, "grants": grants}

    def check_join(self, group, backup):
        existing = self.records.get(group["id"])
        if existing:
            if not backup or existing.get("role") in ("primary", "backup"):
                raise ValueError("This group is already saved on this device.")
        elif group.get("temporary"):
            self.check_temporary_capacity()
        else:
            self.check_capacity(bool(group.get("friend")))
        return existing

    def check_temporary_capacity(self):
        temporary = [record for record in self.records.values() if record.get("temporary")]
        for record in temporary:
            if record.get("expires", float("inf")) <= time.time():
                self.drop_temporary(record["id"])
        if any(record.get("temporary") for record in self.records.values()):
            raise ValueError("Close the current one-time transfer first.")

    def drop_temporary(self, group_id):
        group = self.records.get(checked_id(group_id))
        if group is not None:
            if not group.get("temporary"):
                raise ValueError("This is a saved connection.")
            self.records.pop(group_id)
            self.mailboxes.pop(group_id, None)
            self.onion_contacts.pop(group_id, None)

    def join(self, code, display=None, setup=None, friend=False, temporary=False):
        group = read_code(code)
        if bool(group.get("friend")) != friend or bool(group.get("temporary")) != temporary:
            raise ValueError("Use Friends for a friend code and Peer Groups for a group invite.")
        if setup is not None:
            group["transfer_setup"] = transfer_setup(setup)
        original = group["display"]
        group["display"] = label(display) if display is not None else original
        backup = group.pop("backup", group.get("role") == "backup")
        version = group.pop("version", 1)
        with self.lock:
            self.check_join(group, backup)
            if self.error and not temporary:
                raise ValueError(self.error)
            if version == 2 and not temporary:
                # Save the device secret before contacting the primary so a
                # response lost during enrollment can be retried after restart.
                self.save_records(self.records)
        if version == 2:
            key = group["key"]
            claim = mac(self.device_key, b"join:" + encode([group["id"], group["member"]]))[:32]
            host = group["hosts"][0]
            via_tor = is_onion(urlsplit(host).hostname)
            deadline = time.monotonic() + (120 if via_tor else 0)
            while True:
                # Preserve the device claim across retries, but sign each attempt at send time.
                nonce = uid()
                body = encode({"op": "redeem", "id": group["id"], "member": group["member"], "nonce": nonce,
                               "display": group["display"], "at": int(time.time()), "claim": claim})
                try:
                    result = self.exchange((host, False), key, nonce, body)
                    if result is not None:
                        break
                    raise GroupConnectionError(unreachable_primary(host))
                except GroupConnectionError as exc:
                    if not exc.retryable or time.monotonic() >= deadline:
                        raise
                time.sleep(2)
            if "invite_error" in result:
                raise ValueError(result["invite_error"])
            if result.get("friend_host") != group.get("friend"):
                raise ValueError("The friend identity in this code does not match its host.")
            if bool(result.get("temporary")) != temporary:
                raise ValueError("This code does not match the host’s transfer type.")
            if not is_hex(result.get("key"), 64) or (backup and not is_hex(result.get("root"), 64)):
                raise ValueError("The primary host returned an invalid membership.")
            group.update(key=wrap_secret(key, nonce, b"member", result["key"]), claim=claim)
            if backup:
                group.update(role="backup", root=wrap_secret(key, nonce, b"backup", result["root"]))
        elif group["display"] != original:
            group["issued_display"] = original
        with self.lock:
            existing = self.check_join(group, backup)
            if existing:
                group.update(grants=existing["grants"], known=existing.get("known", {}))
                if setup is None and "transfer_setup" in existing:
                    group["transfer_setup"] = existing["transfer_setup"]
            self.persist(group, group["id"])
            return self.view(group)

    def redeem(self, group, data, body, signature):
        if group.get("role") != "primary":
            raise ValueError("This device isn’t the primary host.")
        member, nonce, claim = data["member"], data["nonce"], checked_id(data.get("claim"))
        key = invite_key(group["root"], group["id"], member)
        if not hmac.compare_digest(signature, proof(key, b"request", body)):
            raise ValueError("The invite credentials didn’t match.")
        invites = dict(group.get("invites", {}))
        invite = invites.get(member)
        if not invite or invite.get("revoked"):
            return {"invite_error": "This invite was revoked or is no longer available."}, key
        if invite.get("claim") and invite["claim"] != claim:
            return {"invite_error": "This invite was already used. Ask the host for your own invite."}, key
        if not invite.get("claim"):
            display = label(data["display"])
            invites[member] = {**invite, "claim": claim, "display": display}
            updated = {**group, "invites": invites}
            updated.pop("expires", None)
            self.persist(updated, group["id"])
        result = {"key": wrap_secret(key, nonce, b"member", active_key(group["root"], group["id"], member, claim))}
        if group.get("friend"):
            result["friend_host"] = group["member"]
        if group.get("temporary"):
            result["temporary"] = True
        if invite["backup"]:
            result["root"] = wrap_secret(key, nonce, b"backup", group["root"])
        return result, key

    def change_primary(self, group_id, address):
        primary = endpoint(address)
        with self.lock:
            group = self.record(group_id)
            if primary == group["hosts"][0]:
                return self.view(group)
            if primary in group["hosts"][1:]:
                raise ValueError("The primary and backup need different addresses.")
            requires_probe = group.get("role") != "primary"
        if requires_probe:
            nonce, body = signed_request(group, op="probe")
            result = self.exchange((primary, False), group["key"], nonce, body)
            if not result or result.get("host_role") != "primary":
                raise ValueError(unreachable_primary(primary))
        with self.lock:
            live = self.record(group_id)
            if live["member"] != group["member"] or live["hosts"] != group["hosts"]:
                raise ValueError("The group changed while checking its address. Try again.")
            updated = {**live, "hosts": [primary, *live["hosts"][1:]]}
            self.persist(updated, group_id)
            return self.view(updated)

    def leave(self, group_id):
        with self.lock:
            group = self.record(group_id)
            if group.get("temporary"):
                self.drop_temporary(group_id)
            elif group.get("friend"):
                records = dict(self.records)
                del records[group_id]
                for identifier, record in tuple(records.items()):
                    invites = record.get("invites", {})
                    unused = {member for member, invite in invites.items() if invite.get("friend") == group_id
                              and not invite.get("claim") and not invite.get("revoked")}
                    if unused:
                        records[identifier] = self.revoke_unused(record, unused)
                self.save_records(records)
                self.records = records
            else:
                self.persist(None, group_id)
            self.mailboxes.pop(group_id, None)
            self.onion_contacts.pop(group_id, None)
            return {}

    def grant(self, group_id, token, member, allowed, *, whole_group=False):
        with self.lock:
            group = copy.deepcopy(self.record(group_id))
            member = None if whole_group else checked_id(member)
            if member == group["member"] or type(allowed) is not bool or (group.get("friend") and member != group["friend"]):
                raise ValueError("Choose a different member and an access setting.")
            grants = group["grants"]
            if allowed and token not in grants and len(grants) >= MAX_GRANTS:
                raise ValueError("Remove a group share before adding another.")
            if whole_group:
                if allowed:
                    item = grants.setdefault(token, {"id": uid(), "to": []})
                    item.update({"all": True, "except": [], "to": []})
                else:
                    grants.pop(token, None)
            elif grants.get(token, {}).get("all"):
                excluded = grants[token]["except"]
                if allowed and member in excluded:
                    excluded.remove(member)
                elif not allowed and member not in excluded:
                    if len(excluded) >= MAX_MEMBERS:
                        raise ValueError("This share has too many exclusions.")
                    excluded.append(member)
            elif allowed:
                item = grants.setdefault(token, {"id": uid(), "to": []})
                if member not in item["to"]:
                    if len(item["to"]) >= MAX_MEMBERS:
                        raise ValueError("This share has too many recipients.")
                    item["to"].append(member)
            elif token in grants and member in grants[token]["to"]:
                grants[token]["to"].remove(member)
                if not grants[token]["to"]:
                    del grants[token]
            self.persist(group, group_id)
            return self.view(group)

    def resolve(self, group_id, file_id, member):
        with self.lock:
            group = self.record(group_id)
            member = checked_id(member)
            if member == group["member"]:
                return None
            return next((token for token, grant in group["grants"].items()
                         if grant["id"] == file_id and allows_member(grant, member)), None)

    def receive(self, body, signature, onion_route=None):
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("Invalid group request.")
        group_id, member, nonce = (checked_id(data.get(field)) for field in ("id", "member", "nonce"))
        timestamp = data.get("at")
        display = label(data.get("display"))
        now = time.time()
        if type(timestamp) is not int or abs(now - timestamp) >= LIFETIME or not is_hex(signature, 64):
            raise ValueError("Invalid or expired group request.")
        with self.lock:
            group = self.records.get(group_id, {})
            if group.get("temporary") and (group.get("expires", float("inf")) <= now or not onion_route):
                raise ValueError("This one-time invite requires its onion address and must still be active.")
            if "root" not in group:
                raise ValueError("This device doesn’t host that group.")
            if group.get("friend") and member not in (group["member"], group["friend"]):
                raise ValueError("This device is not part of the friend connection.")
            if onion_route is not None and not any(local and is_onion(urlsplit(host).hostname) == onion_route
                                                   for host, local in self.jobs(group)):
                raise ValueError("This group uses another route.")
            if data.get("op") == "redeem":
                result, key = self.redeem(group, data, body, signature)
            else:
                claim = data.get("claim")
                key = (active_key(group["root"], group_id, member, checked_id(claim)) if claim is not None
                       else member_key(group["root"], group_id, member, label(data.get("issued_display", display))))
                if not hmac.compare_digest(signature, proof(key, b"request", body)):
                    raise ValueError("The group credentials didn’t match.")
                if data.get("op") == "probe":
                    result = {"host_role": group["role"]}
                else:
                    data["display"] = display
                    mailbox = self.mailboxes.setdefault(group_id, Mailbox())
                    result = mailbox.sync(data, now)
                    if group.get("friend") and not group.get("temporary"):
                        if member == group["friend"]:
                            offers = data.get("friend_invites", [])
                            self.read_friend_offers(group, offers)
                            mailbox.friend_invites = offers
                            result["friend_invites"] = self.friend_offers(group)
                        else:
                            result["friend_invites"] = mailbox.friend_invites
            if onion_route and member != group["member"] and "invite_error" not in result:
                self.onion_contacts[group_id] = (group["hosts"], time.monotonic())
        payload = encode(result)
        return payload, proof(key, b"response", payload, nonce)

    def sync(self, group_id, files, signals, ack):
        signals = check_signals(signals)
        ack = acknowledgments(ack)
        with self.lock:
            group = copy.deepcopy(self.record(group_id))
            extra = {"friend_invites": self.friend_offers(group)} if group.get("friend") and not group.get("temporary") and group.get("role") != "primary" else {}
        catalog = []
        for token, grant in group["grants"].items():
            if token not in files:
                continue
            row = {**files[token], **grant}
            if grant.get("all"):
                # Older hosts use the explicit list. Include known recipients
                # so they can advertise the share after discovering members.
                row["to"] = [member for member in group.get("known", {}) if allows_member(grant, member)]
            catalog.append(row)
        nonce, body = signed_request(group, catalog=catalog, signals=signals, ack=ack, **extra)
        jobs = self.jobs(group)
        def attempt(job):
            try:
                return self.exchange(job, group["key"], nonce, body), ""
            except GroupConnectionError as exc:
                return None, str(exc)

        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            attempts = list(pool.map(attempt, jobs))
        results = [result for result, _ in attempts]
        members, files, signals = {}, {}, {}
        for result in filter(None, results):
            for person in result["members"]:
                old = members.get(person["id"])
                if old is None or person["online"]:
                    members[person["id"]] = person
            files.update({(file["owner"], file["id"]): file for file in result["files"]})
            signals.update({(signal["from"], signal["id"]): signal for signal in result["signals"]})
        with self.lock:
            live = self.record(group_id)
            offers = (self.read_friend_offers(live, results[0].get("friend_invites", []))
                      if live.get("friend") and not live.get("temporary") and results[0] and members.get(live["friend"], {}).get("online") else [])
            hosts, contacted = self.onion_contacts.get(group_id, (None, 0))
            member_reached_host = hosts == live["hosts"] and time.monotonic() - contacted < 60
            known = dict(live.get("known", {}))
            for member, person in members.items():
                if member != live["member"] and (member in known or len(known) < MAX_MEMBERS - 1):
                    known[member] = person["name"]
            if known != live.get("known", {}):
                self.persist({**live, "known": known}, group_id)
            for member, name in known.items():
                members.setdefault(member, {"id": member, "name": name, "online": False})
        return {"host": "primary" if results[0] else "backup" if len(results) > 1 and results[1] else None,
                "members": list(members.values()), "files": list(files.values()), "signals": list(signals.values()), "friend_invites": offers,
                "invites": self.invite_views(live),
                "connection_error": "" if any(results) else attempts[0][1],
                "member_reached_host": member_reached_host,
                "tor_progress": self.onion.progress() if self.onion and any(is_onion(urlsplit(host).hostname)
                                                                              for host, _ in jobs) else None}

    def check_host(self, group_id):
        with self.lock:
            group = self.record(group_id)
            local = next((host for host, here in self.jobs(group) if here and is_onion(urlsplit(host).hostname)), None)
            if not local:
                raise ValueError("This device does not host an onion address for this group.")
            nonce, body = signed_request(group, op="probe")
        result = self.exchange((local, False), group["key"], nonce, body, checking=True)
        if not result or result.get("host_role") != group["role"]:
            raise ValueError("The onion address answered but the group identity did not match.")
        return {"reachable": True}

    def exchange(self, job, key, nonce, body, checking=False):
        host, local = job
        signature = proof(key, b"request", body)
        connection = None
        try:
            address = urlsplit(host)
            via_tor = is_onion(address.hostname)
            if via_tor and not self.onion:
                raise GroupConnectionError("Tor is unavailable on this device.", False)
            if local:
                if via_tor and self.onion.address() != host:
                    raise GroupConnectionError("The saved host address differs from this device’s onion identity. "
                                              "Use Change address and give members the updated address.", False)
                payload, returned = self.receive(body, signature, True if via_tor else None)
            else:
                client = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
                connection = (self.onion.connection(address.hostname, running_only=checking) if via_tor
                              else client(address.hostname, address.port, timeout=2.5))
                connection.request("POST", ROUTE, body, {"Content-Type": "application/json", "X-PeerPort-Group": signature})
                response = connection.getresponse()
                if response.status == 403:
                    raise GroupConnectionError("The host answered but rejected the group request. Check that both devices’ "
                                              "clocks are set automatically and that the host still has this group.", False)
                if response.status != 200:
                    raise GroupConnectionError(f"The host answered with HTTP {response.status}. Check that the address "
                                               "points to the PeerPort group host.", response.status >= 500)
                returned = response.getheader("X-PeerPort-Group", "")
                payload = response.read(LIMIT + 1)
            if len(payload) > LIMIT or not is_hex(returned, 64) or not hmac.compare_digest(returned, proof(key, b"response", payload, nonce)):
                raise GroupConnectionError("The host answered, but its group signature could not be verified. "
                                           "Confirm the saved group address with the host.", False)
            return json.loads(payload)
        except GroupConnectionError:
            raise
        except OnionRouteError as exc:
            raise GroupConnectionError(str(exc)) from exc
        except ssl.SSLError as exc:
            raise GroupConnectionError("The group host’s TLS connection could not be verified. Check its HTTPS address and certificate.", False) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise GroupConnectionError(unreachable_primary(host)) from exc
        except ValueError as exc:
            if local or via_tor and connection is None:
                raise GroupConnectionError(str(exc), False) from exc
            raise GroupConnectionError("The host returned an invalid group response. Confirm the group address.", False) from exc
        finally:
            if connection:
                connection.close()
