"""A direct, recipient-approved HTTP upload with resumable offsets."""
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from incoming import Inbox

ROUTE = re.compile(r"/r/([A-Za-z0-9_-]{32})")
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
PROTOCOL = "peerport-reverse-1"
CHUNK = 1024 * 1024
MAX_META = 8192
INVITE_SECONDS = 600


class ReverseError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def close_socket(sock):
    if sock:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def invite_address(value):
    try:
        url = urlsplit(value.strip())
        if (not ROUTE.fullmatch(url.path) or url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.password is not None or url.query or url.fragment
                or url.port == 0 or any(char.isspace() for char in value.strip())):
            raise ValueError
        return url
    except ValueError as exc:
        raise ReverseError("Paste the complete reverse transfer invite from the recipient.") from exc


@dataclass
class Receive:
    url: str
    token: str
    expires: float
    stage: str = "open"
    claim: str = ""
    name: str = ""
    size: int = 0
    received: int = 0
    target: str = ""
    message: str = ""
    socket: object = None

    def remote(self):
        return {"protocol": PROTOCOL, "stage": self.stage, "offset": self.received}

    def view(self):
        return {"url": self.url, "stage": self.stage, "name": self.name, "size": self.size,
                "bytes": self.received, "message": self.message}


@dataclass
class Send:
    url: object
    name: str
    size: int
    source: object
    valid: object
    share: str = ""
    id: str = field(default_factory=lambda: "reverse:" + secrets.token_urlsafe(12))
    created: float = field(default_factory=time.time)
    claim: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    connection: object = None
    stage: str = "connecting"
    sent: int = 0
    message: str = ""

    def view(self):
        return {"stage": self.stage, "name": self.name, "size": self.size,
                "bytes": self.sent, "message": self.message}


class ReverseTransfers:
    def __init__(self):
        self.lock = threading.Lock()
        self.inbox = Inbox()
        self.receiver = None
        self.sender = None
        self.closed = False
        self.uploaded = 0

    def snapshot(self):
        with self.lock:
            self.expire()
            job = self.sender
            connection = None
            if job and job.stage == "sending":
                connection = {"id": job.id, "share": job.share, "name": job.name,
                              "client": job.url.hostname, "length": job.size, "sent": job.sent,
                              "created": job.created, "route": "Reverse transfer"}
            return {"receive": self.receiver.view() if self.receiver else None,
                    "send": job.view() if job else None, "connection": connection, "uploaded": self.uploaded}

    def expire(self):
        receiver = self.receiver
        if receiver and receiver.stage in ("open", "offered") and time.monotonic() >= receiver.expires:
            receiver.stage = "expired"

    def invite(self, base):
        with self.lock:
            self.expire()
            if self.closed:
                raise ReverseError("PeerPort is closing.")
            if self.receiver and self.receiver.stage in ("open", "offered", "ready", "receiving"):
                raise ReverseError("Cancel the current invite before creating another.")
            token = secrets.token_urlsafe(24)
            self.receiver = Receive(f"{base}/r/{token}", token, time.monotonic() + INVITE_SECONDS)

    def find(self, token, claim, offering=False):
        self.expire()
        receiver = self.receiver
        if (not receiver or not secrets.compare_digest(receiver.token, token)
                or not TOKEN.fullmatch(claim or "")):
            raise ReverseError("Invite not found.", 404)
        if receiver.claim:
            if not secrets.compare_digest(receiver.claim, claim):
                raise ReverseError("Invite already in use.", 409)
        elif not offering:
            raise ReverseError("Invite not found.", 404)
        if receiver.stage == "expired":
            raise ReverseError("Invite expired. Ask for a fresh invite.", 410)
        return receiver

    def offer(self, token, claim, payload):
        name, size = payload.get("name"), payload.get("size")
        if (not isinstance(name, str) or not name or len(name) > 255
                or any(ord(char) < 32 or char in "/\\\x7f" for char in name)
                or type(size) is not int or not 0 <= size < 1 << 63):
            raise ReverseError("Invalid file name or size.")
        with self.lock:
            receiver = self.find(token, claim, offering=True)
            if not receiver.claim and receiver.stage == "open":
                receiver.claim, receiver.name, receiver.size = claim, name, size
                receiver.stage = "offered"
            elif (name, size) != (receiver.name, receiver.size):
                raise ReverseError("An invite can only receive one file.", 409)
            return receiver.remote()

    def approve(self, destination):
        with self.lock:
            self.expire()
            receiver = self.receiver
            if not receiver or receiver.stage != "offered":
                raise ReverseError("There is no pending offer to approve.")
            path = Path(destination).expanduser()
            if not path.is_absolute() or not path.name:
                raise ReverseError("Choose an absolute save path.")
            try:
                if os.path.lexists(path):
                    raise ReverseError("A file already exists there. Choose a new file name.")
                if shutil.disk_usage(path.parent).free < receiver.size:
                    raise ReverseError("The selected drive does not have enough free space.")
                receiver.target = self.inbox.begin(str(path), receiver.size)
            except OSError as exc:
                raise ReverseError("PeerPort could not prepare the selected save folder.") from exc
            receiver.stage = "ready"

    def cancel_receive(self):
        with self.lock:
            receiver = self.receiver
            if receiver and receiver.stage not in ("done", "canceled", "expired"):
                receiver.stage = "canceled"
                close_socket(receiver.socket)
                if receiver.target:
                    try:
                        self.inbox.cancel(receiver.target)
                    except OSError as exc:
                        receiver.message = "The partial file could not be removed yet."
                        raise ReverseError(receiver.message) from exc

    def status(self, token, claim):
        with self.lock:
            return self.find(token, claim).remote()

    def upload(self, token, claim, offset, length, stream, sock):
        with self.lock:
            receiver = self.find(token, claim)
            if receiver.stage != "ready":
                raise ReverseError("The receiver is not ready for this upload.", 409)
            if offset != receiver.received or length != receiver.size - offset:
                raise ReverseError("The upload offset or size does not match the approved file.", 409)
            receiver.stage = "receiving"
            receiver.socket = sock
            receiver.message = ""
        try:
            remaining = length
            while remaining:
                data = stream.read(min(remaining, CHUNK))
                if not data:
                    raise ReverseError("The sender disconnected. They can resume from the saved offset.", 400)
                with self.lock:
                    if receiver.stage != "receiving":
                        raise ReverseError("The recipient canceled the transfer.", 410)
                    self.inbox.write(receiver.target, receiver.received, data)
                    receiver.received += len(data)
                remaining -= len(data)
            with self.lock:
                if receiver.stage != "receiving":
                    raise ReverseError("The recipient canceled the transfer.", 410)
                self.inbox.finish(receiver.target, overwrite=False)
                receiver.stage = "done"
                receiver.target = ""
                return receiver.remote()
        except (OSError, ValueError) as exc:
            with self.lock:
                if receiver.stage == "receiving":
                    receiver.message = str(exc) if isinstance(exc, ReverseError) else "Transfer interrupted. Check the connection and destination drive."
            if isinstance(exc, ReverseError):
                raise
            raise ReverseError("The upload was interrupted. Check the connection and the recipient’s destination.", 500) from exc
        finally:
            with self.lock:
                receiver.socket = None
                if receiver.stage == "receiving":
                    receiver.stage = "ready"

    def send(self, invite, name, size, source, valid, *, share=""):
        url = invite_address(invite)
        with self.lock:
            if self.closed:
                raise ReverseError("PeerPort is closing.")
            if self.sender and self.sender.thread.is_alive():
                raise ReverseError("Cancel the current send before starting another.")
            name = re.sub(r'[\x00-\x1f\x7f/\\]', "_", name)[:255]
            self.sender = Send(url, name, size, source, valid, share=share)
            self.start(self.sender)

    def start(self, job):
        job.stage, job.message = "connecting", ""
        job.thread = threading.Thread(target=self.run, args=(job,), daemon=True)
        job.thread.start()

    def resume(self):
        with self.lock:
            job = self.sender
            if not job or job.stage != "interrupted" or job.thread.is_alive() or self.closed:
                raise ReverseError("There is no interrupted send to resume.")
            self.start(job)

    def cancel_send(self, identifier=None):
        with self.lock:
            job = self.sender
            if job and (identifier is None or (job.id == identifier and job.stage == "sending")) and job.stage not in ("done", "canceled"):
                job.stop.set()
                if job.connection:
                    close_socket(job.connection.sock)
                job.stage = "canceled"

    def progress(self, job, stage, message="", sent=None, uploaded=0):
        with self.lock:
            self.uploaded += uploaded
            if not job.stop.is_set():
                if stage == "sending" and job.stage != stage:
                    job.created = time.time()
                job.stage, job.message = stage, message
                if sent is not None:
                    job.sent = sent

    def exchange(self, job, method, body=None, offset=None):
        cls = http.client.HTTPSConnection if job.url.scheme == "https" else http.client.HTTPConnection
        conn = cls(job.url.hostname, job.url.port, timeout=20)
        with self.lock:
            if job.stop.is_set():
                raise ReverseError("Send canceled.")
            job.connection = conn
        try:
            headers = {"Connection": "close", "X-PeerPort-Claim": job.claim}
            if offset is None:
                if body is not None:
                    headers["Content-Type"] = "application/json"
                conn.request(method, job.url.path, body, headers)
            else:
                conn.putrequest(method, job.url.path)
                for name, value in headers.items():
                    conn.putheader(name, value)
                conn.putheader("Content-Length", str(job.size - offset))
                conn.putheader("X-PeerPort-Offset", str(offset))
                with job.source() as source:
                    if not job.valid(os.fstat(source.fileno())):
                        raise ReverseError("The shared file changed or was disabled. Create a new offer to send it.")
                    source.seek(offset)
                    conn.endheaders()
                    sent = offset
                    while sent < job.size:
                        if job.stop.is_set() or not job.valid(os.fstat(source.fileno())):
                            raise ReverseError("The send stopped because the share changed, was disabled, or was canceled.")
                        block = source.read(min(CHUNK, job.size - sent))
                        if not block:
                            raise ReverseError("The shared file ended early.")
                        conn.send(block)
                        sent += len(block)
                        self.progress(job, "sending", sent=sent, uploaded=len(block))
            with conn.getresponse() as response:
                data = response.read(MAX_META + 1)
                if len(data) > MAX_META:
                    raise ReverseError("The recipient returned an invalid response.")
                result = json.loads(data)
                if not isinstance(result, dict) or result.get("protocol") != PROTOCOL:
                    raise ReverseError("The invite address did not reply as a PeerPort receiver.")
                if response.status != 200:
                    raise ReverseError(result.get("error") or "The recipient rejected the request.", response.status)
                return result
        finally:
            conn.close()
            with self.lock:
                job.connection = None

    def run(self, job):
        try:
            with job.source() as source:
                if not job.valid(os.fstat(source.fileno())):
                    raise ReverseError("The shared file changed or was disabled. Create a new offer to send it.", 410)
            offer = json.dumps({"name": job.name, "size": job.size}).encode()
            remote = self.exchange(job, "POST", offer)
            while not job.stop.is_set():
                stage, offset = remote.get("stage"), remote.get("offset")
                if type(offset) is not int or not 0 <= offset <= job.size:
                    raise ReverseError("The recipient returned an invalid upload offset.", 410)
                if stage == "done":
                    if offset != job.size:
                        raise ReverseError("The recipient reported an incomplete file.", 410)
                    self.progress(job, "done", sent=offset)
                    return
                if stage == "ready":
                    self.progress(job, "sending", sent=offset)
                    remote = self.exchange(job, "PUT", offset=offset)
                    continue
                if stage not in ("offered", "receiving"):
                    raise ReverseError("The recipient canceled or expired the invite. Ask for a new invite.", 410)
                self.progress(job, "waiting" if stage == "offered" else "recovering", sent=offset)
                if job.stop.wait(1.2):
                    return
                remote = self.exchange(job, "GET")
        except ReverseError as exc:
            self.progress(job, "failed" if exc.status in (404, 410) else "interrupted", str(exc))
        except (OSError, http.client.HTTPException, ValueError):
            self.progress(job, "interrupted", "Could not complete the connection. Check the receiver’s address and try Resume.")

    def close(self):
        with self.lock:
            self.closed = True
        self.cancel_send()
        try:
            self.cancel_receive()
        except ReverseError:
            pass
        self.inbox.close()
