"""Stream incoming desktop transfers into temporary files beside their destinations."""
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

MAX_CHUNK = 256 * 1024


@dataclass
class Transfer:
    destination: Path
    temporary: Path
    expected: int
    written: int = 0


class Inbox:
    def __init__(self):
        self.lock = threading.Lock()
        self.transfers = {}

    def begin(self, destination, expected):
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 0:
            raise ValueError("Invalid file size.")
        path = Path(destination)
        if not path.is_absolute() or not path.name:
            raise ValueError("Choose an absolute save path.")
        with self.lock:
            if any(transfer.destination == path for transfer in self.transfers.values()):
                raise ValueError("A transfer is already saving to that path.")
            with tempfile.NamedTemporaryFile(prefix=".peerport-", dir=path.parent, delete=False) as temporary:
                partial = Path(temporary.name)
            identifier = secrets.token_urlsafe(24)
            self.transfers[identifier] = Transfer(path, partial, expected)
            return identifier

    def write(self, identifier, offset, data):
        with self.lock:
            transfer = self.lookup(identifier)
            if offset != transfer.written or offset + len(data) > transfer.expected:
                raise ValueError("Received file data is out of order or exceeds the expected size.")
            with transfer.temporary.open("r+b") as output:
                output.seek(offset)
                output.write(data)
            transfer.written += len(data)

    def finish(self, identifier, overwrite=True):
        with self.lock:
            transfer = self.lookup(identifier)
            if transfer.written != transfer.expected:
                raise ValueError("The file is incomplete.")
            if overwrite:
                os.replace(transfer.temporary, transfer.destination)
            elif os.name == "nt":
                os.rename(transfer.temporary, transfer.destination)
            else:
                os.link(transfer.temporary, transfer.destination)
                transfer.temporary.unlink()
            del self.transfers[identifier]

    def cancel(self, identifier):
        with self.lock:
            transfer = self.transfers.get(identifier)
            if transfer:
                transfer.temporary.unlink(missing_ok=True)
                del self.transfers[identifier]

    def lookup(self, identifier):
        transfer = self.transfers.get(identifier)
        if transfer is None:
            raise ValueError("The receive session has ended.")
        return transfer

    def close(self):
        with self.lock:
            for transfer in self.transfers.values():
                try:
                    transfer.temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            self.transfers.clear()
