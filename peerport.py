"""Serve local files through revocable HTTP download links."""
import argparse
import collections
import http.client
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from dataclasses import dataclass
from email.utils import formatdate
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, quote, urlsplit

from onion import Onion
from groups import Groups, local_endpoint, read_code, LIMIT as GROUP_LIMIT, ROUTE as GROUP_ROUTE
from incoming import MAX_CHUNK, Inbox
from network import direct_ipv6, public_ipv4
from peer_download import BLOCK_SIZE, PeerDownloads
from preferences import default_settings_file, load_settings, save_settings
from reverse import MAX_META, PROTOCOL, ROUTE, ReverseError, ReverseTransfers
from router import LEASE, RouterAccess, RouterError, open_ipv6_pinhole

WEB = Path(__file__).resolve().with_name("web")
VERSION = WEB.with_name("VERSION").read_text(encoding="ascii").strip()
TAILSCALE_IPV4 = ipaddress.IPv4Network("100.64.0.0/10")
CHUNK_SIZE = 1024 * 1024
BUFFERED_CHUNK_SIZE = 128 * 1024


RELEASES = "https://github.com/TheGameOnAddict/PeerPort/releases"
RELEASE_API = "https://api.github.com/repos/TheGameOnAddict/PeerPort/releases/latest"


def check_update():
    request = Request(RELEASE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "PeerPort"})
    try:
        with urlopen(request, timeout=5) as response:
            payload = json.loads(response.read(256 * 1024))
    except HTTPError as exc:
        if exc.code == 404:
            return {"version": VERSION, "update": None}
        raise ValueError("GitHub couldn’t check for updates. Try again later.") from exc
    except (OSError, ValueError) as exc:
        raise ValueError("Couldn’t check GitHub for updates. Try again later.") from exc
    tag = payload.get("tag_name", "") if isinstance(payload, dict) else ""
    match = re.fullmatch(r"v([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})", tag) if isinstance(tag, str) else None
    if not match or payload.get("draft") or payload.get("prerelease"):
        return {"version": VERSION, "update": None}
    latest = match[1]
    newer = tuple(map(int, latest.split("."))) > tuple(map(int, VERSION.split(".")))
    return {"version": VERSION, "update": {"version": latest, "url": RELEASES + "/tag/" + tag} if newer else None}


def link_scope(base):
    host = urlsplit(base).hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return "device"
    if host.endswith(".ts.net"):
        return "private"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "lan" if local_endpoint(base) else "custom"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.is_loopback or address.is_unspecified:
        return "device"
    if address in TAILSCALE_IPV4 or address in ipaddress.IPv6Network("fd7a:115c:a1e0::/48"):
        return "private"
    return "public" if address.is_global and not address.is_multicast else "lan"


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def open_source(path):
    # Apply the same flags at share creation and when serving the file.
    return open(path, "rb", opener=lambda name, flags: os.open(name, flags | getattr(os, "O_NONBLOCK", 0)))


@dataclass
class Share:
    path: Path
    signature: tuple
    token: str
    created: float
    enabled: bool = True
    persistent: bool = True
    active: int = 0
    served: int = 0
    revoked: bool = False

    def view(self, base, scope=None):
        return {
            "id": self.token, "name": self.path.name, "size": self.signature[2],
            "created": self.created, "active": self.active, "served": self.served,
            "enabled": self.enabled, "scope": scope or link_scope(base),
            "url": f"{base}/d/{self.token}/{quote(self.path.name, safe='')}",
        }

    def saved(self):
        return {"path": str(self.path), "signature": self.signature, "token": self.token,
                "created": self.created, "enabled": self.enabled}

    @classmethod
    def restore(cls, record):
        if not isinstance(record, dict):
            return None
        path, signature = record.get("path"), record.get("signature")
        token, created, enabled = record.get("token"), record.get("created"), record.get("enabled")
        if (isinstance(path, str) and "\0" not in path and Path(path).is_absolute()
                and isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{32}", token)
                and isinstance(signature, list) and len(signature) == 5 and all(type(value) is int for value in signature)
                and signature[2] >= 0 and type(created) in (int, float) and 0 <= created <= 10**12
                and type(enabled) is bool):
            return cls(Path(path), tuple(signature), token, created, enabled=enabled)
        return None


@dataclass
class Connection:
    client: str
    share: Share
    socket: socket.socket
    start: int
    length: int
    created: float
    sent: int = 0
    ending: bool = False
    internal: bool = False

    def view(self, identifier):
        return {
            "id": identifier, "client": self.client, "name": self.share.path.name,
            "start": self.start, "length": self.length, "sent": self.sent,
            "created": self.created, "ending": self.ending,
        }

    def terminate(self):
        self.ending = True
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def byte_range(value, size):
    """Parse one byte range. Unsupported range sets may be served in full."""
    if not value or "," in value:
        return None
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value, re.ASCII | re.IGNORECASE)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()

    def number(raw):
        digits = raw.lstrip("0")
        return int(digits or "0") if len(digits) <= 30 else 10**30

    if size == 0:
        raise ValueError
    if not first:
        count = number(last)
        if not count:
            raise ValueError
        return max(0, size - count), size - 1
    start, end = number(first), min(number(last), size - 1) if last else size - 1
    if start > end:
        raise ValueError
    return start, end


def base_url(value):
    try:
        parsed = urlsplit(value.strip())
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or
                parsed.username is not None or parsed.password is not None or
                parsed.path not in ("", "/") or parsed.query or parsed.fragment or
                any(char.isspace() or char in '\\<>"' for char in parsed.netloc)):
            raise ValueError
        if parsed.port == 0:
            raise ValueError
    except ValueError as exc:
        raise ValueError("Enter an HTTP or HTTPS address with no path, such as http://192.168.1.8:8765.") from exc
    return f"{parsed.scheme}://{parsed.netloc}"


def tailscale_ip():
    executable = None
    if os.name == "nt":
        program_files = os.environ.get("ProgramFiles")
        if program_files:
            installed = Path(program_files, "Tailscale", "tailscale.exe")
            if installed.is_file():
                executable = str(installed)
    executable = executable or shutil.which("tailscale")
    if not executable:
        raise ValueError("Tailscale was not found. Install and sign in to Tailscale on this device, then try again.")
    try:
        result = subprocess.run(
            [executable, "status", "--json", "--peers=false"],
            capture_output=True, timeout=4, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        status = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("PeerPort could not check Tailscale. Open Tailscale and confirm that it is connected.") from exc
    if not isinstance(status, dict) or status.get("BackendState") != "Running":
        raise ValueError("Tailscale is disconnected. Connect this device in Tailscale and try again.")
    addresses = status.get("TailscaleIPs")
    if isinstance(addresses, list):
        for address in addresses:
            if isinstance(address, str) and ":" not in address:
                try:
                    if ipaddress.IPv4Address(address) in TAILSCALE_IPV4:
                        return address
                except ipaddress.AddressValueError:
                    continue
    raise ValueError("Tailscale is connected, but it did not report a shareable IPv4 address.")


class State:
    def __init__(self, base, port, router, inbox=None, *, settings=None, test_file=None):
        self.lock = threading.Lock()
        self.shares = {}
        self.events = collections.deque(maxlen=60)
        self.base = base
        self.local_base = base
        self.address_kind = "local"
        self.settings = settings
        self.share_settings = settings.with_name(settings.stem + ".shares.json") if settings else None
        self.settings_notice = ""
        self.test_file = test_file
        self.ipv6 = None
        self.tailscale = False
        self.port = port
        self.router = router
        self.inbox = inbox
        self.reverse = ReverseTransfers()
        self.peer_downloads = PeerDownloads()
        self.groups = Groups(settings.with_name(settings.stem + ".groups.json") if settings else None)
        self.peer_download_port = None
        self.key = secrets.token_urlsafe(32)
        self.connections = {}
        self.served = 0
        self.share_notice = ""
        try:
            records = load_settings(self.share_settings, limit=-1, strict=True).get("shares")
        except (OSError, ValueError):
            records = None
            self.share_notice = "PeerPort couldn’t read the saved share list. Check its settings folder to recover it."
        if isinstance(records, list):
            for record in records:
                share = Share.restore(record)
                if share:
                    self.shares.setdefault(share.token, share)

    def event(self, action, name, amount=None):
        self.events.appendleft({"action": action, "name": name, "bytes": amount, "at": time.time()})

    def set_base(self, base, kind="manual", remember=True):
        with self.lock:
            if self.address_kind == "ipv6" and kind != "ipv6" and self.ipv6:
                self.ipv6.stop()
            self.base = base
            self.address_kind = kind
            self.tailscale = kind == "tailscale"
            self.settings_notice = ""
            if remember:
                try:
                    save_settings(self.settings, {"address": base, "kind": kind})
                except OSError:
                    self.settings_notice = "Address updated for this session. PeerPort could not save it for the next launch."

    def require_manual_mode(self):
        if self.router.view["url"]:
            raise ValueError("Turn off automatic router access to switch the download address.")

    def use_public_ipv4(self, port):
        self.require_manual_mode()
        if ipaddress.IPv4Address(self.router.bind).is_loopback:
            raise ValueError("The download listener is bound to this computer only.")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Enter the TCP port you forwarded on the router.")
        address = public_ipv4()
        self.set_base(f"{self.router.scheme}://{address}:{port}", "public")

    def use_ipv6(self, remember=True):
        self.require_manual_mode()
        if self.ipv6 is None:
            raise ValueError("Direct IPv6 requires the default network listener.")
        address = direct_ipv6()
        self.ipv6.listen(address)
        self.set_base(f"{self.router.scheme}://[{address}]:{self.port}", "ipv6", remember)

    def test_ipv6(self):
        if self.ipv6 is None or self.test_file is None:
            raise ValueError("The IPv6 test needs the default download listener.")
        address = direct_ipv6()
        self.ipv6.listen(address)
        share = self.add(str(self.test_file), reuse=True, link_base=f"{self.router.scheme}://[{address}]:{self.port}")
        self.ipv6.check_file(address, urlsplit(share["url"]).path, self.test_file)
        self.ipv6.try_firewall(address)
        return share

    def restore(self):
        config = load_settings(self.settings)
        kind = config.get("kind")
        try:
            if kind == "ipv6":
                self.use_ipv6(remember=False)
            elif kind == "local":
                self.set_base(self.local_base, "local", remember=False)
            elif kind in ("manual", "public", "tailscale") and isinstance(config.get("address"), str):
                self.set_base(base_url(config["address"]), kind, remember=False)
        except ValueError:
            self.settings_notice = "The saved address is unavailable. PeerPort is using the local network address."

    def use_tailscale(self):
        self.require_manual_mode()
        address = tailscale_ip()
        if self.router.bind not in ("0.0.0.0", address):
            raise ValueError("The download listener is bound to a different network address.")
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((address, 0))
        except OSError as exc:
            raise ValueError("The Tailscale address is not available on this computer’s network interface.") from exc
        self.set_base(f"{self.router.scheme}://{address}:{self.port}", "tailscale")

    def add(self, raw_path, reuse=False, link_base=None, persistent=True):
        path = Path(raw_path).expanduser().absolute()
        try:
            with open_source(path) as source:
                # Windows can report different file IDs for path and handle stats.
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Choose a regular file.")
        except IsADirectoryError as exc:
            raise ValueError("Choose a regular file.") from exc
        signature = fingerprint(info)
        with self.lock:
            base = link_base or self.router.view["url"] or self.base
            if reuse:
                for share in self.shares.values():
                    if share.path == path and share.signature == signature and share.enabled:
                        return share.view(base)
            share = Share(path, signature, secrets.token_urlsafe(24), time.time(),
                          persistent=persistent and path != self.test_file)
            self.shares[share.token] = share
            try:
                if share.persistent:
                    self.save_shares()
            except ValueError:
                del self.shares[share.token]
                raise
            self.event("Link created", path.name)
            return share.view(base)

    def save_shares(self, excluding=None):
        if self.share_settings is None:
            return
        if self.share_notice:
            raise ValueError(self.share_notice)
        try:
            save_settings(self.share_settings, {"shares": [
                share.saved() for share in self.shares.values() if share.persistent and share is not excluding
            ]})
        except OSError as exc:
            raise ValueError("PeerPort couldn’t save the share list. Check the permissions on its settings folder.") from exc

    def stop_share(self, share):
        for connection in self.connections.values():
            if connection.share is share:
                connection.terminate()

    def enable_share(self, token, enabled):
        with self.lock:
            share = self.shares.get(token)
            if not share:
                raise ValueError("This share no longer exists.")
            if share.enabled == enabled:
                return
            share.enabled = enabled
            try:
                if share.persistent:
                    self.save_shares()
            except ValueError:
                share.enabled = not enabled
                raise
            if not enabled:
                self.stop_share(share)
            self.event("Link enabled" if enabled else "Link disabled", share.path.name)

    def revoke_share(self, token):
        with self.lock:
            share = self.shares.get(token)
            if not share:
                return
            if share.persistent:
                self.save_shares(excluding=share)
            del self.shares[token]
            share.revoked = True
            self.stop_share(share)
            self.event("Link revoked", share.path.name)

    def snapshot(self):
        with self.lock:
            router = self.router.view
            base = router["url"] or self.base
            scope = link_scope(base)
            connections = [item.view(identifier) for identifier, item in self.connections.items() if not item.internal]
            reverse = self.reverse.snapshot()
            reverse_connection = reverse.pop("connection")
            served = self.served + reverse.pop("uploaded")
            reverse_share = reverse_connection.pop("share") if reverse_connection else None
            if reverse_connection:
                connections.append(reverse_connection)
            shares = [share.view(base, scope) for share in reversed(self.shares.values())]
            for share in shares:
                if share["id"] == reverse_share:
                    share["active"] += 1
            return {
                "scope": scope, "shares": shares,
                "events": list(self.events), "port": self.port, "base": self.base, "router": router,
                "tailscale": self.tailscale,
                "address_kind": self.address_kind, "active_base": base, "address_local": local_endpoint(base),
                "local_base": self.local_base, "settings_notice": self.settings_notice,
                "router_attempts": self.router.attempts,
                "ipv6_test": self.ipv6.test_status if self.ipv6 else "",
                "share_notice": self.share_notice,
                "reverse": reverse,
                "active": len(connections), "served": served,
                "connections": connections,
            }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PeerPort"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    @property
    def state(self):
        return self.server.state

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", content_type="text/plain; charset=utf-8", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def file_range(self, size, etag, modified=None):
        range_header = self.headers.get("Range") if self.command == "GET" else None
        if self.headers.get("If-Range", etag) not in (etag, modified):
            range_header = None
        try:
            selected = byte_range(range_header, size)
        except ValueError:
            self.reply(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, headers=(
                ("Content-Range", f"bytes */{size}"), ("Accept-Ranges", "bytes"),
            ))
            return False
        condition = self.headers.get("If-Match")
        if condition and condition.strip() != "*" and etag not in [tag.strip() for tag in condition.split(",")]:
            self.reply(HTTPStatus.PRECONDITION_FAILED)
            return False
        return selected

    def file_headers(self, name, size, etag, selected, modified=None):
        start, end = selected or (0, size - 1)
        length = end - start + 1
        fallback = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
        self.send_response(HTTPStatus.PARTIAL_CONTENT if selected else HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Content-Disposition", f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("ETag", etag)
        if modified:
            self.send_header("Last-Modified", modified)
        if selected:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        return start, length


class Download(Handler):
    def do_GET(self):
        if self.path.startswith("/r/"):
            self.reverse_request()
        else:
            self.download_route()

    def do_HEAD(self):
        self.download_route()

    def do_POST(self):
        if self.path == GROUP_ROUTE:
            return self.group_signal()
        self.reverse_request()

    def group_signal(self):
        self.close_connection = True
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError()
            count = int(lengths[0])
            if not 0 < count <= GROUP_LIMIT:
                raise ValueError()
            body = self.rfile.read(count)
            if count != len(body):
                raise ValueError()
            result, signature = self.state.groups.receive(body, self.headers.get("X-PeerPort-Group", ""),
                                                         isinstance(self, OnionSignaling))
        except (ValueError, RecursionError, OSError):
            return self.reply(HTTPStatus.FORBIDDEN)
        self.reply(HTTPStatus.OK, result, "application/json", (("X-PeerPort-Group", signature),))

    def do_PUT(self):
        self.reverse_request()

    def reverse_request(self):
        self.close_connection = True
        headers = (("Connection", "close"),)
        try:
            route = ROUTE.fullmatch(self.path)
            if not route:
                raise ReverseError("Invite not found.", 404)
            token, claim = route[1], self.headers.get("X-PeerPort-Claim", "")
            if self.command == "GET":
                result = self.state.reverse.status(token, claim)
            else:
                sizes = self.headers.get_all("Content-Length", [])
                if len(sizes) != 1 or self.headers.get("Transfer-Encoding"):
                    raise ReverseError("A single content length is required.")
                length = int(sizes[0])
                if self.command == "POST":
                    if not 0 < length <= MAX_META:
                        raise ReverseError("Invalid reverse transfer offer.")
                    payload = json.loads(self.rfile.read(length))
                    if not isinstance(payload, dict):
                        raise ReverseError("Invalid reverse transfer offer.")
                    result = self.state.reverse.offer(token, claim, payload)
                else:
                    offset = int(self.headers.get("X-PeerPort-Offset", "-1"))
                    if offset < 0 or length < 0:
                        raise ReverseError("Invalid upload offset or length.")
                    result = self.state.reverse.upload(token, claim, offset, length, self.rfile, self.connection)
        except ReverseError as exc:
            status, result = exc.status, {"protocol": PROTOCOL, "error": str(exc)}
        except (OSError, ValueError):
            status, result = 400, {"protocol": PROTOCOL, "error": "Invalid reverse transfer request."}
        else:
            status = 200
        try:
            self.reply(status, json.dumps(result).encode(), "application/json; charset=utf-8", headers)
        except (ConnectionError, TimeoutError):
            pass

    def download_route(self):
        route = self.path.split("?", 1)[0].split("/")
        if len(route) not in (3, 4) or route[:2] != ["", "d"]:
            return self.reply(HTTPStatus.NOT_FOUND, b"Download link not found.")
        self.download(route[2])

    def download(self, token, *, internal=False):
        with self.state.lock:
            share = self.state.shares.get(token)
        if not share:
            return self.reply(HTTPStatus.NOT_FOUND, b"Download link not found.")
        if not share.enabled:
            return self.reply(HTTPStatus.GONE, b"The sender disabled this share.")
        try:
            source = open_source(share.path)
        except OSError:
            return self.reply(HTTPStatus.GONE, b"The shared file is unavailable.")
        with source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or fingerprint(info) != share.signature:
                return self.reply(HTTPStatus.GONE, b"The shared file changed. Ask the sender for a new link.")
            if share.revoked:
                return self.reply(HTTPStatus.NOT_FOUND, b"Download link not found.")
            if not share.enabled:
                return self.reply(HTTPStatus.GONE, b"The sender disabled this share.")
            self.send_file(source, share, info, internal=internal)

    def send_file(self, source, share, info, *, internal=False):
        size = info.st_size
        etag = f'"{share.token}"'
        modified = formatdate(info.st_mtime, usegmt=True)
        selected = self.file_range(size, etag, modified)
        if selected is False:
            return
        start, length = self.file_headers(share.path.name, size, etag, selected, modified)
        if self.command == "HEAD":
            return
        identifier = secrets.token_urlsafe(12)
        connection = Connection(self.client_address[0], share, self.connection, start, length, time.time(), internal=internal)
        with self.state.lock:
            if share.revoked or not share.enabled:
                self.close_connection = True
                return
            if not internal:
                share.active += 1
            self.state.connections[identifier] = connection
        sent = 0
        failure = "Connection ended"
        use_sendfile = hasattr(os, "sendfile") and not isinstance(self.connection, ssl.SSLSocket)
        try:
            if not use_sendfile:
                source.seek(start)
            while sent < length:
                if connection.ending:
                    self.close_connection = True
                    break
                if fingerprint(os.fstat(source.fileno())) != share.signature:
                    failure = "Shared file changed during transfer"
                    self.close_connection = True
                    break
                count = min(CHUNK_SIZE if use_sendfile else BUFFERED_CHUNK_SIZE, length - sent)
                before = sent
                for written in self.send_chunk(source, start + sent, count, use_sendfile):
                    sent += written
                    with self.state.lock:
                        connection.sent = sent
                        share.served += written
                        self.state.served += written
                if sent == before:
                    failure = "File ended early"
                    self.close_connection = True
                    break
        except TimeoutError:
            failure = "Connection timed out"
            self.close_connection = True
        except ConnectionError:
            failure = "Client disconnected"
            self.close_connection = True
        except OSError:
            failure = "Transfer I/O error"
            self.close_connection = True
        finally:
            with self.state.lock:
                if not internal:
                    share.active -= 1
                self.state.connections.pop(identifier, None)
                action = "Range served" if selected else "Download served"
                if (sent == length and self.headers.get("X-PeerPort-Local-Check") == self.state.key
                        and self.client_address[0] == self.server.server_address[0]):
                    action = "Local IPv6 check"
                if connection.ending:
                    action = "Connection terminated"
                elif sent != length:
                    action = failure
                self.state.event(action, share.path.name, sent)

    def send_chunk(self, source, offset, count, use_sendfile):
        if use_sendfile:
            written = self.connection.sendfile(source, offset=offset, count=count)
            if written:
                yield written
            return
        remaining = memoryview(source.read(count))
        while remaining:
            written = self.connection.send(remaining)
            if not written:
                raise ConnectionResetError("Socket closed during file transfer")
            yield written
            remaining = remaining[written:]


class OnionSignaling(Handler):
    def do_POST(self):
        if self.path == GROUP_ROUTE:
            return Download.group_signal(self)
        self.reply(HTTPStatus.NOT_FOUND)


class IPv6DownloadServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        super().server_bind()


class IPv6Access:
    def __init__(self, state, tls_context):
        self.state = state
        self.tls_context = tls_context
        self.lock = threading.Lock()
        self.server = None
        self.closed = False
        self.test_status = ""
        self.pinhole = None
        self.renewal = None

    def listen(self, address):
        with self.lock:
            if self.closed:
                raise ValueError("PeerPort is shutting down.")
            if self.server and self.server.server_address[0] == address:
                return
            try:
                server = IPv6DownloadServer((address, self.state.port), Download)
            except OSError as exc:
                raise ValueError("PeerPort could not listen on this IPv6 address.") from exc
            server.state = self.state
            if self.tls_context:
                server.socket = self.tls_context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            if self.server:
                self.stop_locked()
            self.server = server

    def check_file(self, address, route, test_file):
        if self.tls_context:
            # The test connects to this process on its own address.
            conn = http.client.HTTPSConnection(address, self.state.port, timeout=3, context=ssl._create_unverified_context())
        else:
            conn = http.client.HTTPConnection(address, self.state.port, timeout=3)
        try:
            conn.request("GET", route, headers={"Range": "bytes=0-7", "X-PeerPort-Local-Check": self.state.key})
            with conn.getresponse() as response, test_file.open("rb") as source:
                if response.status != 206 or response.read(9) != source.read(8):
                    raise ValueError("PeerPort’s local IPv6 listener did not serve the test file.")
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError("PeerPort could not reach its IPv6 listener from this computer.") from exc
        finally:
            conn.close()

    def try_firewall(self, address):
        with self.lock:
            if self.closed or not self.server or self.server.server_address[0] != address:
                raise ValueError("PeerPort’s IPv6 listener stopped during the test.")
            if self.pinhole:
                return
            try:
                self.pinhole, message = open_ipv6_pinhole(address, self.state.port)
            except RouterError as exc:
                message = str(exc)
            self.test_status = f"Local IPv6 download passed. {message}"
            if self.pinhole:
                self.schedule_renewal(self.pinhole)

    def schedule_renewal(self, pinhole):
        self.renewal = threading.Timer(LEASE / 3, self.renew, (pinhole,))
        self.renewal.daemon = True
        self.renewal.start()

    def renew(self, pinhole):
        with self.lock:
            if self.pinhole is not pinhole:
                return
            try:
                pinhole.renew()
            except RouterError:
                self.test_status = "Local IPv6 download passed. PeerPort could not renew the temporary router rule."
                self.pinhole = None
                self.renewal = None
                return
            self.schedule_renewal(pinhole)

    def close(self):
        with self.lock:
            self.closed = True
        self.stop()

    def stop(self):
        with self.lock:
            self.stop_locked()

    def stop_locked(self):
        if self.renewal:
            self.renewal.cancel()
            self.renewal = None
        if self.pinhole:
            try:
                self.pinhole.release()
            except RouterError:
                pass
            self.pinhole = None
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.test_status = ""


def directory(raw_path):
    path = Path(raw_path).expanduser().absolute() if raw_path else Path.home()
    entries = []
    with os.scandir(path) as listing:
        for item in listing:
            if item.name.startswith("."):
                continue
            try:
                info = item.stat()
            except OSError:
                continue
            folder = stat.S_ISDIR(info.st_mode)
            if folder or stat.S_ISREG(info.st_mode):
                entries.append({"name": item.name, "path": item.path, "folder": folder, "size": info.st_size})
    entries.sort(key=lambda entry: (not entry["folder"], entry["name"].casefold()))
    return {"path": str(path), "parent": str(path.parent), "home": str(Path.home()), "entries": entries}


class LocalPeerDownload(Handler):
    def do_GET(self):
        self.transfer()

    def do_HEAD(self):
        self.transfer()

    def transfer(self):
        parts = self.path.split("?", 1)[0].split("/")
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                or len(parts) not in (3, 4) or parts[:2] != ["", "d"] or not parts[2].isascii()):
            return self.reply(HTTPStatus.NOT_FOUND, b"Peer download link not found.")
        pool = self.state.peer_downloads
        file = pool.match(parts[2])
        if file is None:
            return self.reply(HTTPStatus.GONE, b"The paired download link has closed.")
        etag = f'"{file.token}"'
        selected = self.file_range(file.size, etag)
        if selected is False:
            return
        if self.command == "HEAD":
            self.file_headers(file.name, file.size, etag, selected)
            return
        if not file.requests.acquire(blocking=False):
            return self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"Try fewer parallel connections.")
        try:
            start, remaining = self.file_headers(file.name, file.size, etag, selected)
            while remaining:
                data = pool.read(file, start, min(remaining, BLOCK_SIZE))
                self.wfile.write(data)
                start += len(data)
                remaining -= len(data)
        except OSError:
            self.close_connection = True
        finally:
            file.requests.release()


class Dashboard(Download):
    def parse_request(self):
        if not super().parse_request():
            return False
        host = self.headers.get("Host", "").lower()
        if host not in self.server.allowed_hosts:
            self.close_connection = True
            self.reply(HTTPStatus.FORBIDDEN, b"Invalid dashboard host.")
            return False
        return True

    def json(self, payload, status=HTTPStatus.OK):
        self.reply(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def authorized(self):
        if secrets.compare_digest(self.headers.get("X-PeerPort-Key", "").encode(), self.state.key.encode()):
            return True
        self.json({"error": "Refresh the dashboard to reconnect."}, HTTPStatus.FORBIDDEN)
        return False

    def do_HEAD(self):
        self.reply(HTTPStatus.NOT_FOUND)

    def do_GET(self):
        route = urlsplit(self.path)
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/groups.js": ("groups.js", "text/javascript; charset=utf-8"),
            "/one_time.js": ("one_time.js", "text/javascript; charset=utf-8"),
            "/friends.js": ("friends.js", "text/javascript; charset=utf-8"),
            "/peer.js": ("peer.js", "text/javascript; charset=utf-8"),
            "/reverse.js": ("reverse.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/icon.png": ("icon.png", "image/png"),
        }
        if route.path in assets:
            if self.headers.get("Sec-Fetch-Site") == "cross-site" and route.path != "/":
                return self.reply(HTTPStatus.FORBIDDEN)
            name, content_type = assets[route.path]
            body = (WEB / name).read_bytes()
            if name == "index.html":
                body = body.replace(b"__DASHBOARD_KEY__", self.state.key.encode()).replace(b"__PP_VERSION__", VERSION.encode("ascii"))
            return self.reply(HTTPStatus.OK, body, content_type, headers=(
                ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"),
                ("Referrer-Policy", "no-referrer"),
            ))
        if route.path == "/api/state":
            if self.authorized():
                self.json(self.state.snapshot())
        elif route.path == "/api/groups":
            if self.authorized():
                self.json(self.state.groups.views())
        elif route.path == "/api/groups/tor-status":
            if self.authorized():
                self.json({"progress": self.state.groups.onion.progress()})
        elif route.path.startswith("/api/groups/file/"):
            if self.authorized():
                try:
                    group, file, member = route.path.removeprefix("/api/groups/file/").split("/")
                    token = self.state.groups.resolve(group, file, member)
                except ValueError:
                    token = None
                if token:
                    self.download(token, internal=True)
                else:
                    self.reply(HTTPStatus.FORBIDDEN)
        elif route.path.startswith("/api/peer-file/"):
            if self.authorized():
                self.download(route.path.rsplit("/", 1)[-1], internal=True)
        elif route.path == "/api/peer-download/next":
            if self.authorized():
                token = parse_qs(route.query).get("id", [""])[0]
                blocks = self.state.peer_downloads.next(token) if token.isascii() else None
                self.json({"blocks": blocks})
        elif route.path == "/api/browse":
            if self.authorized():
                try:
                    self.json(directory(parse_qs(route.query).get("path", [""])[0]))
                except (OSError, ValueError, RuntimeError):
                    self.json({"error": "This folder is unavailable."}, HTTPStatus.BAD_REQUEST)
        else:
            self.reply(HTTPStatus.NOT_FOUND)

    def do_PUT(self):
        if self.path.startswith("/api/peer-download/block/"):
            return self.peer_download_block()
        if not self.state.inbox or not self.path.startswith("/api/incoming/"):
            self.close_connection = True
            return self.reply(HTTPStatus.NOT_FOUND)
        if not self.authorized():
            self.close_connection = True
            return
        try:
            count = int(self.headers.get("Content-Length", "0"))
            offset = int(self.headers.get("X-PeerPort-Offset", "-1"))
            if not 0 < count <= MAX_CHUNK or offset < 0:
                self.close_connection = True
                raise ValueError("Invalid file chunk.")
            data = self.rfile.read(count)
            if len(data) != count:
                self.close_connection = True
                raise ValueError("The file chunk was interrupted.")
            self.state.inbox.write(self.path.rsplit("/", 1)[-1], offset, data)
            self.json({})
        except OSError:
            self.json({"error": "PeerPort could not write to the selected disk."}, HTTPStatus.BAD_REQUEST)
        except ValueError as exc:
            self.json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def peer_download_block(self):
        if not self.authorized():
            self.close_connection = True
            return
        try:
            token, key = self.path.removeprefix("/api/peer-download/block/").split("/")
            length = int(self.headers.get("Content-Length", "0"))
            if not token.isascii() or not 0 < length <= BLOCK_SIZE:
                raise ValueError("Invalid peer download block.")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("The peer download block was interrupted.")
            self.state.peer_downloads.deliver(token, key, data)
            self.json({})
        except (OSError, ValueError) as exc:
            self.close_connection = True
            self.json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        if not self.authorized():
            self.close_connection = True
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 120_000 if self.path == "/api/groups/sync" else 32768
            if not 0 < length <= limit:
                self.close_connection = True
                raise ValueError("The request is empty or too long.")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("Invalid request.")
            if self.path == "/api/shares":
                self.json(self.state.add(read_string(payload, "path")), HTTPStatus.CREATED)
            elif self.path == "/api/check-update":
                self.json(check_update())
            elif self.path == "/api/peer-download/open":
                if not self.state.peer_download_port:
                    raise ValueError("The local peer download listener is unavailable.")
                self.json(self.state.peer_downloads.open(payload.get("name"), payload.get("size"), self.state.peer_download_port))
            elif self.path == "/api/peer-download/close":
                token = read_string(payload, "id")
                if token.isascii():
                    self.state.peer_downloads.close(token)
                self.json({})
            elif self.path.startswith("/api/groups/"):
                self.group_command(self.path.removeprefix("/api/groups/"), payload)
            elif self.path == "/api/shares/enabled":
                enabled = payload.get("enabled")
                if not isinstance(enabled, bool):
                    raise ValueError("Choose whether to enable the share.")
                self.state.enable_share(read_string(payload, "id"), enabled)
                self.json(self.state.snapshot())
            elif self.path == "/api/settings":
                self.state.set_base(base_url(read_string(payload, "base")))
                self.json(self.state.snapshot())
            elif self.path == "/api/tailscale":
                self.state.use_tailscale()
                self.json(self.state.snapshot())
            elif self.path == "/api/address/public":
                self.state.use_public_ipv4(payload.get("port"))
                self.json(self.state.snapshot())
            elif self.path == "/api/address/ipv6":
                self.state.use_ipv6()
                self.json(self.state.snapshot())
            elif self.path == "/api/address/ipv6/test":
                self.json(self.state.test_ipv6())
            elif self.path == "/api/address/ipv6/stop" and self.state.ipv6:
                with self.state.lock:
                    if self.state.address_kind == "ipv6":
                        raise ValueError("Select a different download address first.")
                    self.state.ipv6.stop()
                self.json(self.state.snapshot())
            elif self.path == "/api/address/local":
                self.state.require_manual_mode()
                self.state.set_base(self.state.local_base, "local")
                self.json(self.state.snapshot())
            elif self.path == "/api/test-link" and self.state.test_file:
                self.json(self.state.add(str(self.state.test_file), reuse=True))
            elif self.path == "/api/router":
                enabled = payload.get("enabled")
                if not isinstance(enabled, bool):
                    raise ValueError("Choose whether to enable automatic access.")
                if enabled:
                    self.state.router.enable()
                else:
                    self.state.router.disable()
                self.json(self.state.snapshot())
            elif self.path.startswith("/api/reverse/"):
                self.reverse_command(self.path.rsplit("/", 1)[-1], payload)
            elif self.state.inbox and self.path == "/api/incoming":
                identifier = self.state.inbox.begin(read_string(payload, "path"), payload.get("size"))
                self.json({"id": identifier}, HTTPStatus.CREATED)
            elif self.state.inbox and self.path == "/api/incoming/finish":
                self.state.inbox.finish(read_string(payload, "id"))
                self.json({})
            elif self.state.inbox and self.path == "/api/incoming/cancel":
                self.state.inbox.cancel(read_string(payload, "id"))
                self.json({})
            elif self.path == "/api/revoke":
                self.state.revoke_share(read_string(payload, "id"))
                self.json(self.state.snapshot())
            elif self.path == "/api/terminate":
                identifier = read_string(payload, "id")
                if identifier.startswith("reverse:"):
                    self.state.reverse.cancel_send(identifier)
                else:
                    with self.state.lock:
                        connection = self.state.connections.get(identifier)
                        if connection:
                            connection.terminate()
                self.json(self.state.snapshot())
            else:
                self.reply(HTTPStatus.NOT_FOUND)
        except json.JSONDecodeError:
            self.json({"error": "Invalid request."}, HTTPStatus.BAD_REQUEST)
        except (OSError, RuntimeError):
            self.json({"error": "The file could not be opened. Check its path and permissions."}, HTTPStatus.BAD_REQUEST)
        except ValueError as exc:
            self.json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def group_command(self, action, payload):
        state = self.state
        service = state.groups
        group = payload.get("group")
        if action in ("start-transfer", "join-transfer", "close-transfer", "current-transfer"):
            with service.route_lock:
                try:
                    if action == "start-transfer":
                        token = read_string(payload, "share")
                        with state.lock:
                            share = state.shares.get(token)
                            if not share or not share.enabled:
                                raise ValueError("Choose an enabled share.")
                        record = service.create("Receiver", "Sender", service.onion.address(), None,
                                                payload.get("transfer_setup"), True, share=token)
                        result = {"group": record, "code": service.friend_code(record["id"])}
                    elif action == "join-transfer":
                        result = {"group": service.join(payload.get("code"), setup=payload.get("transfer_setup"),
                                                        friend=True, temporary=True)}
                    elif action == "close-transfer":
                        with service.lock:
                            service.drop_temporary(group)
                        result = {}
                    else:
                        with service.lock:
                            record = next((item for item in service.records.values() if item.get("temporary")), None)
                            if record and record.get("expires", float("inf")) <= time.time():
                                service.drop_temporary(record["id"])
                                record = None
                            result = {"group": service.view(record) if record else None}
                            if record and record.get("role") == "primary" and not record["invites"][record["friend"]].get("claim"):
                                result["code"] = service.friend_code(record["id"])
                finally:
                    service.release_onion()
            self.json(result)
        elif action == "inspect":
            invite = read_code(payload.get("code"))
            hosts = invite["hosts"]
            self.json({"name": invite["name"], "hosts": hosts, "friend": bool(invite.get("friend")),
                       "temporary": bool(invite.get("temporary")), "primary_local": local_endpoint(hosts[0])})
        elif action in ("create", "create-friend", "primary-address", "join", "join-friend", "leave"):
            with service.route_lock:
                try:
                    if action in ("join", "join-friend"):
                        result = service.join(payload.get("code"), payload.get("display"), payload.get("transfer_setup"), action == "join-friend")
                    elif action == "leave":
                        result = service.leave(group)
                    else:
                        via_tor = payload.get("route") == "tor"
                        if via_tor and action == "primary-address" and service.record(group).get("role") != "primary":
                            raise ValueError("Ask the primary host for their new address.")
                        primary = service.onion.address() if via_tor else payload.get("primary")
                        if action in ("create", "create-friend"):
                            result = service.create(payload.get("name"), payload.get("display"),
                                                    primary or state.router.view["url"] or state.base,
                                                    None if via_tor else payload.get("backup"), payload.get("transfer_setup"), action == "create-friend")
                        else:
                            result = service.change_primary(group, primary)
                finally:
                    service.release_onion()
            self.json(result)
        elif action == "transfer-setup":
            if "transfer_setup" in payload:
                self.json(service.set_transfer_setup(group, payload["transfer_setup"]))
            else:
                self.json({"transfer_setup": service.get_transfer_setup(group)})
        elif action == "check-host":
            self.json(service.check_host(group))
        elif action == "invite":
            self.json(service.invite(group, payload.get("display"), payload.get("backup") is True, payload.get("friend")))
        elif action == "friend-code":
            self.json({"code": service.friend_code(group)})
        elif action == "dismiss-invite":
            service.dismiss_friend_invite(group, payload.get("member"))
            self.json({})
        elif action == "revoke-invite":
            self.json(service.revoke_invite(group, payload.get("member")))
        elif action in ("grant", "grant-group"):
            token = read_string(payload, "share")
            allowed = payload.get("enabled")
            with state.lock:
                share = state.shares.get(token)
                if allowed and (not share or not share.enabled):
                    raise ValueError("Choose an enabled share.")
            self.json(service.grant(group, token, payload.get("member"), allowed, whole_group=action == "grant-group"))
        elif action == "sync":
            with state.lock:
                files = {token: {"name": share.path.name, "size": share.signature[2]}
                         for token, share in state.shares.items() if share.enabled
                         and share.path.name.isprintable() and share.path.name.strip() and len(share.path.name) <= 255}
            self.json(service.sync(group, files, payload.get("signals", []), payload.get("ack", [])))
        elif action == "resolve":
            token = service.resolve(group, payload.get("file"), payload.get("member"))
            setup = service.get_transfer_setup(group)
            with state.lock:
                share = state.shares.get(token)
                if not share or not share.enabled:
                    raise ValueError("The file is no longer shared with this member.")
                self.json({"id": token, "name": share.path.name, "size": share.signature[2], "transfer_setup": setup})
        else:
            self.reply(HTTPStatus.NOT_FOUND)

    def reverse_command(self, action, payload):
        state = self.state
        reverse = state.reverse
        if action == "invite":
            with state.lock:
                base = state.router.view["url"] or state.base
            reverse.invite(base)
        elif action == "approve":
            reverse.approve(read_string(payload, "destination"))
        elif action == "cancel-receive":
            reverse.cancel_receive()
        elif action == "send":
            token = read_string(payload, "id")
            with state.lock:
                share = state.shares.get(token)
            if not share or not share.enabled:
                raise ValueError("Choose an enabled share to send.")
            reverse.send(read_string(payload, "invite"), share.path.name, share.signature[2],
                         lambda: open_source(share.path),
                         lambda info: share.enabled and not share.revoked and fingerprint(info) == share.signature,
                         share=token)
        elif action == "resume":
            reverse.resume()
        elif action == "cancel-send":
            reverse.cancel_send()
        else:
            return self.reply(HTTPStatus.NOT_FOUND)
        self.json(state.snapshot())


def read_string(payload, name):
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"Enter a valid {name}.")
    return value


def local_address():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # Select the outbound interface without sending a packet.
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def seed_demo(folder, state):
    guide = folder / "PeerPort - Quick start.txt"
    guide.write_text("PeerPort quick start\n\nCreate a link and paste it into a browser or download manager.\n", encoding="utf-8")
    table = folder / "Sample transfer data.csv"
    table.write_text("part,offset,bytes\n" + "".join(f"{i + 1},{i * 1048576},1048576\n" for i in range(128)), encoding="utf-8")
    archive = folder / "PeerPort sample pack.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in (guide, table):
            bundle.write(path, path.name)
        bundle.writestr("sample.bin", secrets.token_bytes(2 * 1024 * 1024))
    for path in (guide, table, archive):
        state.add(str(path), persistent=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="download listener port (default: 8765)")
    parser.add_argument("--bind", default="0.0.0.0", help="download listener interface")
    parser.add_argument("--dashboard-port", type=int, default=3000)
    parser.add_argument("--dashboard-bind", default="127.0.0.1")
    parser.add_argument("--dashboard-host", action="append", default=[], help="allow an additional dashboard Host header")
    parser.add_argument("--public-url", type=base_url, help="address recipients will use")
    parser.add_argument("--settings-file", type=Path, help="override the local settings file")
    parser.add_argument("--cert", help="optional PEM certificate for the download listener")
    parser.add_argument("--key", help="optional PEM private key for the download listener")
    parser.add_argument("--no-open", action="store_true", help="skip opening the dashboard in a browser")
    parser.add_argument("--demo", action="store_true", help="add three temporary example files")
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error("--cert and --key must be supplied together")
    try:
        downloads = ThreadingHTTPServer((args.bind, args.port), Download)
    except OSError as exc:
        parser.exit(1, f"Could not start the download listener: {exc}\n")
    with downloads:
        port = downloads.server_port
        scheme = "https" if args.cert else "http"
        advertised_host = local_address() if args.bind == "0.0.0.0" else args.bind
        context = None
        if args.cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(args.cert, args.key)
            # Perform handshakes in each worker so downloads can connect concurrently.
            downloads.socket = context.wrap_socket(downloads.socket, server_side=True, do_handshake_on_connect=False)
        try:
            dashboard = ThreadingHTTPServer((args.dashboard_bind, args.dashboard_port), Dashboard)
        except OSError as exc:
            parser.exit(1, f"Could not start the dashboard: {exc}\n")
        with (dashboard, ThreadingHTTPServer(("127.0.0.1", 0), LocalPeerDownload) as peer_download,
              ThreadingHTTPServer(("127.0.0.1", 0), OnionSignaling) as signaling,
              TemporaryDirectory(prefix="peerport-") as demo):
            router = RouterAccess(port, downloads.server_address[0], scheme)
            inbox = Inbox() if args.desktop else None
            settings = args.settings_file
            if settings is None and args.port and not args.demo and args.public_url is None:
                settings = default_settings_file()
            test_file = Path(demo) / "PeerPort connection test.txt"
            test_file.write_text("PeerPort connection test successful.\n", encoding="utf-8")
            state = State(f"{scheme}://{advertised_host}:{port}", port, router, inbox, settings=settings, test_file=test_file)
            if args.bind == "0.0.0.0":
                state.ipv6 = IPv6Access(state, context)
            if args.public_url:
                state.set_base(args.public_url, remember=False)
            else:
                state.restore()
            tor_dir = settings.with_name(settings.stem + ".tor") if settings else Path(demo) / "tor"
            state.groups.onion = Onion(tor_dir, signaling.server_port)
            signaling.state = state
            downloads.state = state
            dashboard.state = state
            peer_download.state = state
            state.peer_download_port = peer_download.server_port
            dashboard.allowed_hosts = {
                args.dashboard_bind.lower(), f"{args.dashboard_bind.lower()}:{dashboard.server_port}",
                "localhost", "127.0.0.1", f"localhost:{dashboard.server_port}",
                f"127.0.0.1:{dashboard.server_port}", *(host.lower() for host in args.dashboard_host),
            }
            if args.demo:
                seed_demo(Path(demo), state)
            dashboard_host = "127.0.0.1" if args.dashboard_bind == "0.0.0.0" else args.dashboard_bind
            dashboard_url = f"http://{dashboard_host}:{dashboard.server_port}"
            print(f"PeerPort dashboard: {dashboard_url}\nDirect downloads: {state.base}", flush=True)
            threading.Thread(target=downloads.serve_forever, daemon=True).start()
            threading.Thread(target=peer_download.serve_forever, daemon=True).start()
            threading.Thread(target=signaling.serve_forever, daemon=True).start()
            threading.Thread(target=state.groups.restore_host, daemon=True).start()
            if args.desktop:
                def close_with_window():
                    sys.stdin.buffer.read(1)
                    dashboard.shutdown()

                threading.Thread(target=close_with_window, daemon=True).start()
            elif not args.no_open:
                threading.Thread(target=webbrowser.open, args=(dashboard_url,), daemon=True).start()
            try:
                dashboard.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                state.groups.onion.close()
                signaling.shutdown()
                state.peer_downloads.close()
                peer_download.shutdown()
                state.reverse.close()
                router.close()
                if state.ipv6:
                    state.ipv6.close()
                downloads.shutdown()
                if inbox:
                    inbox.close()


if __name__ == "__main__":
    main()
