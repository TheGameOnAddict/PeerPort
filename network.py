"""Address discovery for direct download links."""
import ipaddress
import os
import re
import socket
import struct
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def public_ipv4():
    """Ask an IPv4-only endpoint for this device's external address."""
    try:
        with build_opener(NoRedirect()).open("https://api.ipify.org", timeout=5) as response:
            address = ipaddress.IPv4Address(response.read(64).decode("ascii").strip())
    except (OSError, URLError, ValueError) as exc:
        raise ValueError("Couldn’t detect your public IPv4. Try again or enter it under Custom address.") from exc
    if not address.is_global or address.is_multicast:
        raise ValueError("The address lookup did not return a public IPv4 address.")
    return str(address)


def direct_ipv6():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as route:
            # UDP connect selects a local route without sending a packet.
            route.connect(("2001:4860:4860::8888", 9, 0, 0))
            address = ipaddress.IPv6Address(route.getsockname()[0])
    except (OSError, ValueError) as exc:
        raise ValueError("This computer does not have a usable public IPv6 route.") from exc
    if not address.is_global or address.is_site_local or address.is_multicast or address.ipv4_mapped:
        raise ValueError("This computer does not have a public IPv6 address.")
    return str(address)


def default_gateway():
    """Find the IPv4 gateway without querying any external service."""
    try:
        if os.name == "nt":
            import ctypes
            row = (ctypes.c_uint32 * 14)()
            target = struct.unpack("=I", socket.inet_aton("192.0.2.1"))[0]
            if ctypes.windll.iphlpapi.GetBestRoute(ctypes.c_uint32(target), 0, ctypes.byref(row)) == 0:
                return socket.inet_ntoa(struct.pack("=I", row[3]))
        if sys.platform.startswith("linux"):
            lines = Path("/proc/net/route").read_text(encoding="ascii").splitlines()[1:]
            routes = [line.split() for line in lines]
            candidates = [row for row in routes if row[1] == "00000000" and int(row[3], 16) & 3 == 3]
            if candidates:
                row = min(candidates, key=lambda item: int(item[6]))
                return socket.inet_ntoa(bytes.fromhex(row[2])[::-1])
        if sys.platform == "darwin":
            result = subprocess.run(["/sbin/route", "-n", "get", "-inet", "default"],
                                    capture_output=True, text=True, timeout=2, check=True)
            match = re.search(r"^\s*gateway:\s*(\d+\.\d+\.\d+\.\d+)\s*$", result.stdout, re.MULTILINE)
            if match:
                return match[1]
    except (OSError, ValueError, IndexError, AttributeError, subprocess.SubprocessError):
        pass
    return None
