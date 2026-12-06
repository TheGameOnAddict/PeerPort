"""Bounded requests from the receiver's local HTTP server to its peer session."""
import secrets
import threading
from dataclasses import dataclass, field
from urllib.parse import quote

BLOCK_SIZE = 1024 * 1024


@dataclass
class Block:
    start: int
    length: int
    dispatched: bool = False
    data: bytes | None = None


@dataclass
class PeerFile:
    name: str
    size: int
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    blocks: dict = field(default_factory=dict)
    requests: threading.BoundedSemaphore = field(default_factory=lambda: threading.BoundedSemaphore(32))


class PeerDownloads:
    def __init__(self):
        self.changed = threading.Condition()
        self.current = None

    def open(self, name, size, port):
        if (not isinstance(name, str) or not name or len(name) > 255
                or any(ord(char) < 32 or char in "/\\\x7f" for char in name)
                or type(size) is not int or not 0 <= size < 1 << 53):
            raise ValueError("Invalid peer file name or size.")
        with self.changed:
            self.current = PeerFile(name, size)
            self.changed.notify_all()
            return {"id": self.current.token,
                    "url": f"http://127.0.0.1:{port}/d/{self.current.token}/{quote(name, safe='')}"}

    def match(self, token):
        with self.changed:
            if self.current and secrets.compare_digest(self.current.token, token):
                return self.current
            return None

    def close(self, token=None):
        with self.changed:
            if self.current and (token is None or secrets.compare_digest(self.current.token, token)):
                self.current = None
                self.changed.notify_all()

    def read(self, file, start, count):
        key = secrets.token_hex(8)
        block = Block(start, count)
        with self.changed:
            if self.current is not file:
                raise OSError("The peer session ended.")
            file.blocks[key] = block
            self.changed.notify_all()
            try:
                self.changed.wait_for(lambda: self.current is not file or block.data is not None, timeout=35)
                if self.current is not file or block.data is None:
                    raise OSError("The peer session ended or did not answer in time.")
                return block.data
            finally:
                del file.blocks[key]

    def next(self, token):
        with self.changed:
            file = self.match(token)
            if file is None:
                return None
            self.changed.wait_for(
                lambda: self.current is not file or any(not block.dispatched for block in file.blocks.values()),
                timeout=4,
            )
            if self.current is not file:
                return None
            requested = []
            for key, block in file.blocks.items():
                if not block.dispatched:
                    block.dispatched = True
                    requested.append({"id": key, "start": block.start, "length": block.length})
            return requested

    def deliver(self, token, key, data):
        with self.changed:
            file = self.match(token)
            block = file.blocks.get(key) if file else None
            if not block:
                return
            if not block.dispatched or len(data) != block.length:
                raise ValueError("The peer response did not match the requested byte range.")
            if block.data is None:
                block.data = data
                self.changed.notify_all()
