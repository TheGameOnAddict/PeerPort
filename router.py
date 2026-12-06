"""Temporary, opt-in IPv4 download access through compatible routers."""
import http.client
import ipaddress
import secrets
import socket
import struct
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

from network import default_gateway

LEASE = 600
GATEWAY = "urn:schemas-upnp-org:device:InternetGatewayDevice"
IPV6_FIREWALL = "urn:schemas-upnp-org:service:WANIPv6FirewallControl:1"
SERVICES = {
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
}
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
MAX_XML = 128 * 1024


class RouterError(ValueError):
    pass


class SOAPError(RouterError):
    def __init__(self, code):
        self.code = code
        super().__init__(f"The router returned UPnP error {code}.")


def discover_locations():
    locations = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        probe.bind(("", 0))
        for version in (1, 2):
            message = (
                'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n'
                f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {GATEWAY}:{version}\r\n\r\n'
            )
            probe.sendto(message.encode("ascii"), ("239.255.255.250", 1900))
        deadline = time.monotonic() + 2
        while len(locations) < 4:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            probe.settimeout(remaining)
            try:
                response, (address, _) = probe.recvfrom(8192)
            except socket.timeout:
                break
            ip = ipaddress.IPv4Address(address)
            if ip.is_global or ip.is_multicast or ip.is_unspecified:
                continue
            lines = response.decode("iso-8859-1").splitlines()
            if not lines or not lines[0].startswith("HTTP/1.1 200"):
                continue
            for line in lines[1:]:
                name, _, value = line.partition(":")
                if name.lower() == "location" and value.strip():
                    locations[value.strip()] = address
                    break
    return locations.items()


def request_xml(url, address, body=None, headers=None, *, source=None, scope=0):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        target_address = address
        if scope:
            host = str(ipaddress.IPv6Address((host or "").split("%", 1)[0]))
            target_address = f"{address}%{scope}"
        if (parsed.scheme != "http" or host != address or parsed.username is not None
                or parsed.password is not None or parsed.fragment or parsed.port == 0):
            raise RouterError("The router supplied an invalid local control address.")
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        connection = http.client.HTTPConnection(
            target_address, parsed.port or 80, timeout=2, source_address=(source, 0) if source else None,
        )
        try:
            connection.connect()
            local = connection.sock.getsockname()[0]
            connection.request("POST" if body else "GET", target, body, headers or {})
            with connection.getresponse() as response:
                content = response.read(MAX_XML + 1)
                if len(content) > MAX_XML:
                    raise RouterError("The router returned an oversized response.")
                root = ET.fromstring(content)
                if response.status != 200:
                    error = root.findtext(".//{*}errorCode")
                    if error:
                        raise SOAPError(error[:12])
                    raise RouterError("The router did not accept the UPnP request.")
                return root, local
        finally:
            connection.close()
    except SOAPError:
        raise
    except (OSError, http.client.HTTPException, ET.ParseError, UnicodeError) as exc:
        raise RouterError("PeerPort could not communicate with the router.") from exc
    except ValueError as exc:
        if isinstance(exc, RouterError):
            raise
        raise RouterError("The router supplied an invalid local control address.") from exc


@dataclass(frozen=True)
class Gateway:
    url: str
    address: str
    service: str
    client: str
    scope: int = 0

    def action(self, name, **params):
        envelope = ET.Element(f"{{{SOAP}}}Envelope")
        envelope.set(f"{{{SOAP}}}encodingStyle", "http://schemas.xmlsoap.org/soap/encoding/")
        body = ET.SubElement(envelope, f"{{{SOAP}}}Body")
        action = ET.SubElement(body, f"{{{self.service}}}{name}")
        for key, value in params.items():
            ET.SubElement(action, key).text = str(value)
        root, _ = request_xml(self.url, self.address, ET.tostring(envelope, encoding="utf-8"), {
            "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{self.service}#{name}"',
        }, source=self.client if self.scope else None, scope=self.scope)
        result = root.find(f".//{{*}}{name}Response")
        if result is None:
            raise RouterError("The router returned an unexpected UPnP response.")
        return {element.tag.rsplit("}", 1)[-1]: element.text for element in result}

    def public_ip(self):
        response = self.action("GetExternalIPAddress")
        try:
            address = ipaddress.IPv4Address(response.get("NewExternalIPAddress", ""))
        except (ipaddress.AddressValueError, TypeError) as exc:
            raise RouterError("The router did not report a public IPv4 address.") from exc
        if not address.is_global or address.is_multicast:
            raise RouterError("The router has no public IPv4 address. Carrier-grade NAT or another router may be in the way.")
        return str(address)


def discover_gateways():
    try:
        locations = discover_locations()
    except OSError as exc:
        raise RouterError("PeerPort could not search for a router on this network.") from exc
    for location, address in locations:
        try:
            root, client = request_xml(location, address)
        except RouterError:
            continue
        base = root.findtext("{*}URLBase") or location
        services = []
        for service in root.findall(".//{*}service"):
            kind = service.findtext("{*}serviceType")
            control = service.findtext("{*}controlURL")
            if kind in SERVICES and control:
                services.append(Gateway(urljoin(base, control.strip()), address, kind, client))
        yield from sorted(services, key=lambda item: item.service, reverse=True)


def discover_ipv6_firewalls(address):
    """Discover the IPv6 firewall on-link, requiring an IPv6 SOAP connection."""
    message = (
        'M-SEARCH * HTTP/1.1\r\nHOST: [FF02::C]:1900\r\n'
        f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {IPV6_FIREWALL}\r\n\r\n'
    ).encode("ascii")
    locations = {}
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
            # Receive link-local replies. The SOAP socket later binds the actual file address.
            probe.bind(("::", 0))
            probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 1)
            for index, _ in socket.if_nameindex()[:32]:
                try:
                    probe.sendto(message, ("ff02::c", 1900, 0, index))
                except OSError:
                    continue
            deadline = time.monotonic() + 2
            while len(locations) < 4:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                probe.settimeout(remaining)
                try:
                    data, (peer, _, _, scope) = probe.recvfrom(8192)
                except TimeoutError:
                    break
                gateway = ipaddress.IPv6Address(peer.split("%", 1)[0])
                if not scope or not gateway.is_link_local:
                    continue
                lines = data.decode("iso-8859-1").splitlines()
                if not lines or not lines[0].startswith("HTTP/1.1 200"):
                    continue
                for line in lines[1:]:
                    name, _, location = line.partition(":")
                    if name.lower() == "location" and location.strip():
                        locations[(str(gateway), scope)] = location.strip()
                        break
    except OSError as exc:
        raise RouterError("PeerPort couldn’t search for an IPv6 firewall on this network.") from exc
    for (gateway, scope), location in locations.items():
        try:
            root, _ = request_xml(location, gateway, source=address, scope=scope)
            base = root.findtext("{*}URLBase") or location
            for service in root.findall(".//{*}service"):
                kind = service.findtext("{*}serviceType")
                control = service.findtext("{*}controlURL")
                if kind == IPV6_FIREWALL and control:
                    yield Gateway(urljoin(base, control.strip()), gateway, kind, address, scope)
        except (RouterError, ValueError):
            continue


@dataclass(frozen=True)
class IPv6Pinhole:
    gateway: Gateway
    identifier: int

    def renew(self):
        self.gateway.action("UpdatePinhole", UniqueID=self.identifier, NewLeaseTime=LEASE)

    def release(self):
        try:
            self.gateway.action("DeletePinhole", UniqueID=self.identifier)
        except SOAPError as exc:
            if exc.code != "704":
                raise


def open_ipv6_pinhole(address, port):
    error = "The router did not advertise automatic IPv6 firewall control."
    for gateway in discover_ipv6_firewalls(address):
        try:
            status = gateway.action("GetFirewallStatus")
            if status.get("FirewallEnabled") in ("0", "false"):
                return None, "The router reports that its IPv6 firewall is off."
            if status.get("InboundPinholeAllowed") not in ("1", "true"):
                error = "The router reports that automatic IPv6 firewall rules are disabled."
                continue
            result = gateway.action("AddPinhole", RemoteHost="", RemotePort=0, InternalClient=address,
                                    InternalPort=port, Protocol=6, LeaseTime=LEASE)
            identifier = result.get("UniqueID")
            if identifier is None or not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 5:
                raise RouterError("The router did not return an IPv6 firewall rule ID.")
            identifier = int(identifier)
            if not 0 <= identifier <= 65535:
                raise RouterError("The router returned an invalid IPv6 firewall rule ID.")
            return IPv6Pinhole(gateway, identifier), "The router opened a temporary IPv6 firewall rule."
        except RouterError as exc:
            error = str(exc)
    return None, error


@dataclass(frozen=True)
class PortMapping:
    method = "UPnP"
    gateway: Gateway
    local_port: int
    external_port: int
    description: str

    def query(self):
        return self.gateway.action("GetSpecificPortMappingEntry", **self.parameters)

    @property
    def parameters(self):
        return {"NewRemoteHost": "", "NewExternalPort": self.external_port, "NewProtocol": "TCP"}

    def owned(self, record):
        return (
            record.get("NewInternalPort") == str(self.local_port)
            and record.get("NewInternalClient") == self.gateway.client
            and record.get("NewPortMappingDescription") == self.description
        )

    def add(self):
        self.gateway.action(
            "AddPortMapping", **self.parameters, NewInternalPort=self.local_port,
            NewInternalClient=self.gateway.client, NewEnabled=1,
            NewPortMappingDescription=self.description, NewLeaseDuration=LEASE,
        )

    def renew(self):
        if not self.owned(self.query()):
            raise RouterError("The router no longer has PeerPort's mapping. Enable automatic access again.")
        self.add()
        return self.gateway.public_ip()

    def release(self):
        try:
            if self.owned(self.query()):
                self.gateway.action("DeletePortMapping", **self.parameters)
        except SOAPError as exc:
            if exc.code != "714":
                raise


def open_upnp_port(internal_port, bind):
    last_error = RouterError("No compatible UPnP router was found. Check that UPnP is enabled on your router.")
    for gateway in discover_gateways():
        if bind not in ("0.0.0.0", gateway.client):
            continue
        try:
            public = gateway.public_ip()
            for _ in range(3):
                port = 49152 + secrets.randbelow(16384)
                mapping = PortMapping(gateway, internal_port, port, f"PeerPort-{secrets.token_hex(6)}")
                try:
                    mapping.query()
                except SOAPError as exc:
                    if exc.code != "714":
                        raise
                else:
                    continue
                try:
                    mapping.add()
                except SOAPError as exc:
                    if exc.code == "718":
                        continue
                    if exc.code == "725":
                        raise RouterError("This router only allows permanent mappings. PeerPort requires a temporary lease.") from exc
                    raise
                try:
                    record = mapping.query()
                    lease = record.get("NewLeaseDuration") or "0"
                    if not mapping.owned(record) or not lease.isdigit() or int(lease) <= 0:
                        raise RouterError("The router did not confirm a temporary PeerPort mapping.")
                except RouterError:
                    mapping.release()
                    raise
                return mapping, public
            last_error = RouterError("The router could not reserve a free port. Try enabling automatic access again.")
        except RouterError as exc:
            last_error = exc
    raise last_error


@dataclass
class DatagramMapping:
    router: str
    bind: str
    local_port: int
    external_port: int
    nonce: bytes
    method: str
    public: str = ""
    lease: int = LEASE

    def exchange(self, packet, version, response_opcode):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                if self.bind != "0.0.0.0":
                    client.bind((self.bind, 0))
                client.connect((self.router, 5351))
                request = packet(client.getsockname()[0])
                for seconds in (0.5, 1):
                    client.settimeout(seconds)
                    client.send(request)
                    try:
                        response = client.recv(1024)
                    except TimeoutError:
                        continue
                    if len(response) >= 4 and response[:2] == bytes((version, response_opcode)):
                        return response
        except OSError as exc:
            raise RouterError(f"{self.method} could not reach the router.") from exc
        raise RouterError(f"{self.method} did not receive a compatible router response.")

    def map_pcp(self, duration):
        def request(client):
            mapped = ipaddress.IPv6Address(f"::ffff:{client}").packed
            external = ipaddress.IPv6Address(f"::ffff:{self.public}").packed if self.public else bytes(16)
            return (struct.pack("!BBHI16s", 2, 1, 0, duration, mapped)
                    + struct.pack("!12sB3xHH16s", self.nonce, 6, self.local_port, self.external_port, external))

        response = self.exchange(request, 2, 129)
        if response[3]:
            reason = {1: "unsupported version", 2: "not authorized", 4: "unsupported operation",
                      7: "network failure", 8: "no resources", 12: "address mismatch"}.get(response[3], f"code {response[3]}")
            raise RouterError(f"The router declined PCP ({reason}).")
        if len(response) < 60:
            raise RouterError("The router returned an incomplete PCP mapping.")
        nonce, protocol, local, external, address = struct.unpack_from("!12sB3xHH16s", response, 24)
        lease = struct.unpack_from("!I", response, 4)[0]
        if nonce != self.nonce or protocol != 6 or local != self.local_port or (duration and not external):
            raise RouterError("The router returned the wrong PCP mapping.")
        if duration:
            ipv4 = ipaddress.IPv6Address(address).ipv4_mapped
            self.external_port, self.lease = external, lease
            self.public = str(ipv4) if ipv4 else ""

    def map_nat_pmp(self, duration):
        if duration:
            response = self.exchange(lambda _: b"\x00\x00", 0, 128)
            if response[2:4] != b"\x00\x00":
                self.nat_pmp_error(response)
            if len(response) < 12:
                raise RouterError("The router did not provide a NAT-PMP external address.")
            self.public = str(ipaddress.IPv4Address(response[8:12]))
            self.check_public()
        request = lambda _: struct.pack("!BBHHHI", 0, 2, 0, self.local_port, self.external_port if duration else 0, duration)
        response = self.exchange(request, 0, 130)
        if response[2:4] != b"\x00\x00":
            self.nat_pmp_error(response)
        if len(response) < 16:
            raise RouterError("The router returned an incomplete NAT-PMP mapping.")
        internal, external, lease = struct.unpack_from("!HHI", response, 8)
        if internal != self.local_port or (duration and not external):
            raise RouterError("The router returned the wrong NAT-PMP mapping.")
        if duration:
            self.external_port, self.lease = external, lease

    @staticmethod
    def nat_pmp_error(response):
        code = struct.unpack_from("!H", response, 2)[0]
        reason = {1: "unsupported version", 2: "not authorized", 3: "network failure",
                  4: "no resources", 5: "unsupported operation"}.get(code, f"code {code}")
        raise RouterError(f"The router declined NAT-PMP ({reason}).")

    def check_public(self):
        address = ipaddress.IPv4Address(self.public or "0.0.0.0")
        if not address.is_global or address.is_multicast:
            raise RouterError("The router has no public IPv4 address. Try direct IPv6 or check for upstream NAT.")
        if self.lease < 5:
            raise RouterError("The router did not grant a usable temporary lease.")
        return self.public

    def map(self, duration):
        if self.method == "PCP":
            self.map_pcp(duration)
        else:
            self.map_nat_pmp(duration)

    def renew(self):
        self.map(LEASE)
        return self.check_public()

    def release(self):
        self.map(0)


def open_port(internal_port, bind, report=lambda _method, _message: None):
    if ipaddress.IPv4Address(bind).is_loopback:
        raise RouterError("The download listener must be reachable on your local network.")
    try:
        mapping, public = open_upnp_port(internal_port, bind)
        report("UPnP", f"Temporary TCP port {mapping.external_port} granted.")
        return mapping, public
    except RouterError as exc:
        upnp_error = str(exc)
        report("UPnP", upnp_error)
    gateway = default_gateway()
    if gateway and gateway != "0.0.0.0":
        for method in ("PCP", "NAT-PMP"):
            mapping = DatagramMapping(gateway, bind, internal_port, 0, secrets.token_bytes(12), method)
            try:
                mapping.map(LEASE)
                public = mapping.check_public()
                report(method, f"Temporary TCP port {mapping.external_port} granted.")
                return mapping, public
            except RouterError as exc:
                report(method, str(exc))
                if mapping.external_port:
                    try:
                        mapping.release()
                    except RouterError:
                        pass
                if "no public IPv4" in str(exc):
                    upnp_error = str(exc)
    else:
        for method in ("PCP", "NAT-PMP"):
            report(method, "No IPv4 default gateway found.")
    if upnp_error.startswith("No compatible UPnP"):
        raise RouterError("The router did not offer automatic access through UPnP, PCP, or NAT-PMP. Try direct IPv6 or a manual rule.")
    raise RouterError(upnp_error)


class RouterAccess:
    def __init__(self, port, bind, scheme):
        self.port = port
        self.bind = bind
        self.scheme = scheme
        self.lock = threading.Lock()
        self.mapping = None
        self.view = {"url": "", "message": ""}
        self.attempts = ()
        self.stopped = threading.Event()
        self.renew_at = 0
        threading.Thread(target=self.renew_loop, daemon=True).start()

    def enable(self):
        with self.lock:
            if self.mapping or self.stopped.is_set():
                return
            self.attempts = ()
            mapping, public = open_port(self.port, self.bind, self.report)
            self.mapping = mapping
            self.publish(public)

    def report(self, method, message):
        self.attempts += ({"method": method, "message": message},)

    def publish(self, public):
        self.renew_at = time.monotonic() + getattr(self.mapping, "lease", LEASE) / 3
        self.view = {"url": f"{self.scheme}://{public}:{self.mapping.external_port}",
                     "message": "", "method": self.mapping.method}

    def disable(self):
        with self.lock:
            self.clear()

    def clear(self, message=""):
        if self.mapping:
            try:
                self.mapping.release()
            except RouterError:
                message = f"{message} The router could not confirm removal. The temporary mapping will expire.".lstrip()
        self.mapping = None
        self.view = {"url": "", "message": message}

    def renew_loop(self):
        while not self.stopped.wait(1):
            with self.lock:
                if self.mapping and time.monotonic() >= self.renew_at:
                    try:
                        public = self.mapping.renew()
                        self.publish(public)
                    except RouterError:
                        self.clear("Automatic access ended because PeerPort could not renew the router lease.")

    def close(self):
        self.stopped.set()
        self.disable()
