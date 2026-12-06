"""Tor transport for group signaling. The only forwarded port serves the group API."""
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOST = re.compile(r"[a-z2-7]{56}\.onion")
UNAVAILABLE = "Tor couldn’t start. Retry, choose a reachable host address, or use pairing codes in Peer transfer."


def is_onion(host):
    return (host or "").lower().rstrip(".").endswith(".onion")


def exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise OSError("Tor closed the connection.")
    return data


class OnionRouteError(OSError):
    """A safe, user-facing explanation from the local Tor transport."""


def socks_connection(port, host):
    if not HOST.fullmatch(host):
        raise ValueError("Use a v3 onion address.")
    sock = socket.create_connection(("127.0.0.1", port), timeout=15)
    try:
        # A first onion connection may fetch a descriptor and build several circuits.
        sock.settimeout(45)
        with sock.makefile("rb") as stream:
            sock.sendall(b"\x05\x01\x00")
            if exact(stream, 2) != b"\x05\x00":
                raise OSError("Tor SOCKS handshake failed.")
            name = host.encode("ascii")
            sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + b"\x00\x50")
            version, status, reserved, kind = exact(stream, 4)
            if (version, status, reserved) != (5, 0, 0):
                message = {
                    0xf0: "Tor couldn’t find the host’s published onion address yet.",
                    0xf2: "Tor found the onion address but couldn’t introduce this device to the host.",
                    0xf3: "Tor found the host but couldn’t complete the onion connection.",
                    0xf7: "Tor’s introduction to the host timed out.",
                }.get(status, "Tor couldn’t open a connection to the group’s onion address.")
                raise OnionRouteError(message)
            length = {1: 4, 4: 16}.get(kind)
            if kind == 3:
                length = exact(stream, 1)[0]
            if length is None:
                raise OSError("Invalid Tor SOCKS reply.")
            exact(stream, length + 2)
        sock.settimeout(15)
        connection = http.client.HTTPConnection(host, 80, timeout=15)
        connection.sock = sock
        return connection
    except BaseException:
        sock.close()
        raise


class Onion:
    def __init__(self, directory, signal_port):
        self.directory = Path(directory).resolve()
        self.signal_port = signal_port
        self.lock = threading.RLock()
        self.process = self.runtime = None
        self.publishing = False
        self.closed = False

    def start(self):
        if self.closed:
            raise ValueError(UNAVAILABLE)
        if self.process and self.process.poll() is None:
            return
        self.stop()
        bundled = Path(sys.executable).parent / "tor" / "tor.exe"
        binary = str(bundled) if os.name == "nt" and bundled.is_file() else shutil.which("tor")
        if not binary:
            raise ValueError("Tor is included in the Windows executable. For a source installation, add tor to PATH or choose a reachable host address.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.runtime = tempfile.TemporaryDirectory(prefix="control-", dir=self.directory)
        run = Path(self.runtime.name)
        config = run / "torrc"
        config.touch()
        try:
            self.process = subprocess.Popen([
                binary, "-f", str(config), "--DataDirectory", str(self.directory / "data"),
                "--SocksPort", "auto ExtendedErrors", "--ControlPort", "auto", "--CookieAuthentication", "1",
                "--CookieAuthFile", str(run / "cookie"), "--ControlPortWriteToFile", str(run / "port"),
                "--__OwningControllerProcess", str(os.getpid()), "--SafeLogging", "1",
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and self.process.poll() is None:
                try:
                    port = (run / "port").read_text().strip()
                    match = re.fullmatch(r"PORT=127\.0\.0\.1:(\d+)", port)
                    cookie = (run / "cookie").read_bytes()
                    if match and len(cookie) == 32:
                        self.control_port = int(match[1])
                        self.cookie = cookie.hex()
                        listeners = self.command("GETINFO net/listeners/socks")
                        listener = re.search(r'"127\.0\.0\.1:(\d+)"', listeners)
                        if listener:
                            self.socks_port = int(listener[1])
                            return
                except OSError:
                    pass
                time.sleep(0.08)
            raise ValueError(UNAVAILABLE)
        except (OSError, ValueError):
            self.stop()
            raise ValueError(UNAVAILABLE) from None

    def command(self, command):
        with socket.create_connection(("127.0.0.1", self.control_port), timeout=3) as sock, sock.makefile("rb") as stream:
            sock.sendall(("AUTHENTICATE " + self.cookie + "\r\n").encode("ascii"))
            if stream.readline(2048).strip() != b"250 OK":
                raise OSError("Tor control authentication failed.")
            sock.sendall((command + "\r\n").encode("utf-8"))
            lines = []
            for _ in range(16):
                line = stream.readline(4096)
                if not line.startswith(b"250"):
                    raise OSError("Tor could not apply the group network settings.")
                lines.append(line.decode("utf-8", errors="replace"))
                if line[3:4] == b" ":
                    return "".join(lines)
            raise OSError("Incomplete Tor control response.")

    def address(self):
        with self.lock:
            self.start()
            directory = self.directory / "service"
            if not self.publishing:
                path = directory.as_posix().replace('\\', '\\\\').replace('"', '\\"')
                self.command(f'SETCONF HiddenServiceDir="{path}" HiddenServicePort="80 127.0.0.1:{self.signal_port}"')
                self.publishing = True
            name = (directory / "hostname").read_text().strip()
            if not HOST.fullmatch(name):
                raise ValueError("Tor could not create the group address.")
            return "http://" + name

    def connection(self, host, running_only=False):
        with self.lock:
            if running_only:
                if not self.publishing or not self.process or self.process.poll() is not None:
                    raise OnionRouteError("The local onion service is no longer running.")
            else:
                self.start()
            progress = self.progress()
            if progress < 100:
                raise OnionRouteError(f"This device is connecting to the Tor network ({progress}%).")
            port = self.socks_port
        return socks_connection(port, host)

    def progress(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                try:
                    match = re.search(r"PROGRESS=(\d+)", self.command("GETINFO status/bootstrap-phase"))
                    return int(match[1]) if match else 0
                except OSError:
                    pass
            return 0

    def release(self, active, hosting):
        with self.lock:
            if not active:
                self.stop()
            elif not hosting and self.publishing:
                self.command("RESETCONF HiddenServiceDir")
                self.publishing = False

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
            self.publishing = False
            if self.runtime:
                self.runtime.cleanup()
                self.runtime = None

    def close(self):
        with self.lock:
            self.closed = True
            self.stop()
