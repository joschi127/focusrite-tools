"""Client for Focusrite Control 2 (FC2): AES70 (OCP.1) over an encrypted WebSocket.

Protocol background, pitfalls and the object tree of a Scarlett 18i8 (2nd Gen):
`docs/focusrite_control_2_api/focusrite_control_2_api.md`. Verified with FC2 1.1250 on Windows 11.

Parts of the pairing and secure transport follow alexanderdalesio/focusrite-control-2-api (MIT License),
https://github.com/alexanderdalesio/focusrite-control-2-api (`src/pair.js`, `src/secure-transport.js`).

Typical usage::

    server = discover()
    identity = Fc2Identity.load_or_create(default_identity_path())
    with Fc2Client(server, identity) as client:
        print(client.get("Mixes/0/Channels/0/Gain"))
        client.set("Inputs/1/Instrument", True)

Requirements: PyNaCl (libsodium), websockets, zeroconf (only for discover()).
"""

import json
import os
import re
import socket
import struct
import threading
import time
from dataclasses import dataclass

import nacl.bindings as sodium
from websockets.sync.client import connect as ws_connect

from client_identity import default_client_name  # noqa: F401 (re-exported)

#
# Client identity
#
# Same naming rule as the legacy client (see client_identity.py): the name shown in FC2 is
# `focusrite-tools-<computer name>`. Instead of the legacy 8-digit key, FC2 identifies a client by its X25519
# public key; the key pair is generated once and stored (default: per user, see default_identity_path()).
#


def default_identity_path():
    """Per-user location of the FC2 key pair: %APPDATA%/focusrite-tools or ~/.config/focusrite-tools."""
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "focusrite-tools", "fc2_identity.json")


class Fc2Identity:
    """X25519 key pair of this client (libsodium crypto_kx). The public key is registered in FC2 by pairing."""

    def __init__(self, public_key, private_key, path=None, server=None):
        self.public_key = public_key
        self.private_key = private_key
        self.path = path
        # Last known FC2 server (host, ports, public key), see find_server(): allows direct connections by IP or
        # host name without mDNS.
        self.server = server or {}

    @property
    def public_key_hex(self):
        return self.public_key.hex()

    @classmethod
    def load(cls, path):
        """Load the key pair from ``path`` (JSON). Raises FileNotFoundError if the file does not exist."""
        with open(path, "r", encoding="utf-8") as f:
            record = json.load(f)
        return cls(bytes.fromhex(record["publicKeyHex"]), bytes.fromhex(record["privateKeyHex"]), path,
                   record.get("server"))

    @classmethod
    def load_or_create(cls, path):
        """Load the key pair from ``path`` (JSON) or create and store a new one (file mode 600)."""
        if os.path.exists(path):
            return cls.load(path)
        return cls.create(path)

    @classmethod
    def create(cls, path):
        """Create a new key pair and store it in ``path`` (file mode 600). Fails if the file already exists."""
        public_key, private_key = sodium.crypto_kx_keypair()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"publicKeyHex": public_key.hex(), "privateKeyHex": private_key.hex()}, f)
        return cls(public_key, private_key, path)

    def remember_server(self, server):
        """Store host, ports and public key of ``server`` in the identity file (for find_server()).

        Returns False if nothing changed or the file is not writable (e.g. %ProgramFiles% for a normal user).
        """
        record = {"host": server.host, "onboardingPort": server.onboarding_port, "securePort": server.secure_port,
                  "publicKeyHex": server.public_key_hex}
        if record == self.server or not self.path:
            return False
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            data["server"] = record
            temp = self.path + ".tmp"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(temp, self.path)
        except (OSError, ValueError):
            return False
        self.server = record
        return True


#
# Discovery
#

SERVICE_TYPE = "_ocaws._tcp.local."


@dataclass
class Fc2Server:
    host: str
    onboarding_port: int
    secure_port: int
    public_key_hex: str
    name: str = ""


DEFAULT_SECURE_PORT = 58322
DEFAULT_ONBOARDING_PORT = 58323


def resolve_host(host):
    """IPv4 address of ``host`` (IP or host name)."""
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except OSError as e:
        raise Fc2Error("Cannot resolve host '{}': {}".format(host, e)) from e


def _port_open(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def find_server(host=None, identity=None, timeout=5.0):
    """Find FC2, preferring a direct connection to ``host`` (IP or host name) without mDNS.

    FC2 announces its ports and public key only via mDNS and does not answer unicast queries. Once the server is
    known (from an earlier discovery, stored by ``identity.remember_server``), ``host`` is used directly with the
    stored public key and ports. Otherwise (or if the stored secure port is closed) mDNS is used, filtered by
    ``host``, and the result is stored in the identity file for the next time.
    """
    known = identity.server if identity else {}
    if host and known.get("publicKeyHex") and known.get("securePort"):
        address = resolve_host(host)
        if _port_open(address, known["securePort"]):
            return Fc2Server(address, int(known.get("onboardingPort") or DEFAULT_ONBOARDING_PORT),
                             int(known["securePort"]), known["publicKeyHex"], "direct")
    server = discover(timeout, host)
    if identity:
        identity.remember_server(server)
    return server


def discover(timeout=5.0, host=None):
    """Find FC2 via mDNS (``_ocaws._tcp``). With ``host`` (IP or host name), return the server with that address.

    Raises Fc2Error if nothing is found within ``timeout`` seconds.
    """
    from zeroconf import ServiceBrowser, ServiceListener, Zeroconf  # imported lazily, optional dependency

    if host:
        host = resolve_host(host)

    found = []
    event = threading.Event()

    class Listener(ServiceListener):
        def add_service(self, zc, type_, name):
            info = zc.get_service_info(type_, name, timeout=int(timeout * 1000))
            if not info:
                return
            props = {k.decode(): (v.decode() if v is not None else "") for k, v in info.properties.items()}
            for address in info.parsed_addresses():
                if ":" in address or (host and address != host):
                    continue
                found.append(Fc2Server(address, info.port, int(props.get("securePort", 0)),
                                       props.get("publicKey", ""), name))
                event.set()

        def update_service(self, zc, type_, name):
            pass

        def remove_service(self, zc, type_, name):
            pass

    zc = Zeroconf()
    try:
        ServiceBrowser(zc, SERVICE_TYPE, Listener())
        event.wait(timeout)
    finally:
        zc.close()
    if not found:
        raise Fc2Error("Focusrite Control 2 not found via mDNS ({}).".format(SERVICE_TYPE))
    return found[0]


#
# OCP.1 encoding (AES70-3), big-endian
#

class Fc2Error(Exception):
    """Raised for protocol, transport and device errors."""


class Fc2NotPairedError(Fc2Error):
    """Raised when FC2 rejects the secure connection with HTTP 404: the client's public key is not paired."""


PDU_COMMAND_RRQ = 1
PDU_NOTIFICATION = 2
PDU_RESPONSE = 3
PDU_KEEPALIVE = 4
PROTOCOL_VERSION = 1
ROOT_ONO = 100


class Writer:
    def __init__(self):
        self.parts = []
        self.count = 0  # number of parameters

    def _add(self, data):
        self.parts.append(data)
        self.count += 1
        return self

    def u8(self, v): return self._add(struct.pack(">B", v))
    def u16(self, v): return self._add(struct.pack(">H", v))
    def u32(self, v): return self._add(struct.pack(">I", v))
    def f32(self, v): return self._add(struct.pack(">f", v))
    def bool(self, v): return self._add(b"\x01" if v else b"\x00")

    def string(self, v):
        data = v.encode("utf-8")
        return self._add(struct.pack(">H", len(v)) + data)  # length in code points, data in UTF-8

    def blob(self, v):
        return self._add(struct.pack(">H", len(v)) + bytes(v))

    def bytes(self):
        return b"".join(self.parts)


class Reader:
    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def _take(self, fmt):
        value = struct.unpack_from(fmt, self.data, self.pos)[0]
        self.pos += struct.calcsize(fmt)
        return value

    def u8(self): return self._take(">B")
    def u16(self): return self._take(">H")
    def u32(self): return self._take(">I")
    def f32(self): return self._take(">f")
    def bool(self): return self._take(">B") != 0

    def string(self):
        count = self.u16()  # number of code points, UTF-8 encoded
        start = self.pos
        for _ in range(count):
            first = self.data[self.pos]
            self.pos += 1 if first < 0x80 else 2 if first < 0xE0 else 3 if first < 0xF0 else 4
        return self.data[start:self.pos].decode("utf-8")

    def string_list(self):
        return [self.string() for _ in range(self.u16())]

    def class_identification(self):
        class_id = tuple(self.u16() for _ in range(self.u16()))
        return class_id, self.u16()


def build_message(pdu_type, pdus):
    """Frame PDUs as one OCP.1 message: sync byte 0x3B + header (version, size, type, count) + PDUs."""
    body = b"".join(pdus)
    header = struct.pack(">HIBH", PROTOCOL_VERSION, 9 + len(body), pdu_type, len(pdus))
    return b"\x3b" + header + body


def build_command(handle, ono, level, index, params=None):
    params = params or Writer()
    data = params.bytes()
    return struct.pack(">IIIHHB", 17 + len(data), handle, ono, level, index, params.count) + data


def parse_messages(buffer):
    """Split complete OCP.1 messages off ``buffer``. Returns (list of (type, [pdu bytes]), rest)."""
    messages = []
    while len(buffer) >= 10:
        if buffer[0] != 0x3B:
            raise Fc2Error("OCP.1 sync byte missing.")
        _version, size, pdu_type, count = struct.unpack_from(">HIBH", buffer, 1)
        if len(buffer) < 1 + size:
            break
        body, buffer = buffer[10:1 + size], buffer[1 + size:]
        pdus, pos = [], 0
        for _ in range(count):
            if pdu_type == PDU_KEEPALIVE:
                pdus.append(body[pos:])
                break
            length = struct.unpack_from(">I", body, pos)[0]
            pdus.append(body[pos:pos + length])
            pos += length
        messages.append((pdu_type, pdus))
    return messages, buffer


#
# Transports
#

RECORD_PLAINTEXT_LIMIT = 1283
SECRETSTREAM_HEADER_BYTES = 24


class _PlainTransport:
    """Unencrypted WebSocket (onboarding endpoint)."""

    def __init__(self, ws):
        self.ws = ws
        self.lock = threading.Lock()

    def send(self, data):
        with self.lock:
            self.ws.send(data)

    def recv(self, timeout):
        return bytes(self.ws.recv(timeout))

    def close(self):
        self.ws.close()


class _SecureTransport:
    """XChaCha20-Poly1305 secretstream records over a WebSocket (secure endpoint).

    Each side sends its 24-byte stream header once, then records (2-byte big-endian length + ciphertext). After the
    nonce handshake the plaintext carries OCP.1. The websockets library queues incoming frames from the moment of the
    upgrade, so FC2's immediate first frame (header + nonce) is not lost (see the pitfall in the API docs).
    """

    def __init__(self, ws, key, timeout):
        self.ws = ws
        self.key = key
        self.lock = threading.Lock()
        self.rx_buffer = b""
        self.pull_state = None
        self.push_state = sodium.crypto_secretstream_xchacha20poly1305_state()
        self.push_header = sodium.crypto_secretstream_xchacha20poly1305_init_push(self.push_state, key)
        self.sent_header = False
        self._handshake(timeout)

    def _handshake(self, timeout):
        local_nonce = os.urandom(32)
        self.send(local_nonce)
        server_nonce = self._recv_record(timeout)
        if len(server_nonce) != 32:
            raise Fc2Error("Invalid server session nonce.")
        self.send(server_nonce)
        if self._recv_record(timeout) != local_nonce:
            raise Fc2Error("Focusrite Control 2 did not confirm the client nonce.")

    def send(self, data):
        with self.lock:
            parts = []
            if not self.sent_header:
                parts.append(self.push_header)
                self.sent_header = True
            for offset in range(0, max(len(data), 1), RECORD_PLAINTEXT_LIMIT):
                encrypted = sodium.crypto_secretstream_xchacha20poly1305_push(
                    self.push_state, data[offset:offset + RECORD_PLAINTEXT_LIMIT], None,
                    sodium.crypto_secretstream_xchacha20poly1305_TAG_MESSAGE)
                parts.append(struct.pack(">H", len(encrypted)) + encrypted)
            self.ws.send(b"".join(parts))

    def _recv_record(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            if self.pull_state is None and len(self.rx_buffer) >= SECRETSTREAM_HEADER_BYTES:
                self.pull_state = sodium.crypto_secretstream_xchacha20poly1305_state()
                sodium.crypto_secretstream_xchacha20poly1305_init_pull(
                    self.pull_state, self.rx_buffer[:SECRETSTREAM_HEADER_BYTES], self.key)
                self.rx_buffer = self.rx_buffer[SECRETSTREAM_HEADER_BYTES:]
            if self.pull_state is not None and len(self.rx_buffer) >= 2:
                length = struct.unpack_from(">H", self.rx_buffer)[0]
                if len(self.rx_buffer) >= 2 + length:
                    encrypted = self.rx_buffer[2:2 + length]
                    self.rx_buffer = self.rx_buffer[2 + length:]
                    message, _tag = sodium.crypto_secretstream_xchacha20poly1305_pull(self.pull_state, encrypted, None)
                    return message
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("No data from Focusrite Control 2.")
            self.rx_buffer += bytes(self.ws.recv(remaining))

    def recv(self, timeout):
        return self._recv_record(timeout)

    def close(self):
        self.ws.close()


#
# OCP.1 connection (commands, responses, keep-alive)
#

class _Ocp1Connection:
    def __init__(self, transport, keepalive_seconds=5):
        self.transport = transport
        self.buffer = b""
        self.handle = 0
        self.responses = {}
        self.keepalive_seconds = keepalive_seconds
        self._stop = threading.Event()
        self._send_keepalive()
        self._keepalive_thread = threading.Thread(target=self._keepalive_loop, daemon=True)
        self._keepalive_thread.start()

    def _send_keepalive(self):
        self.transport.send(build_message(PDU_KEEPALIVE, [struct.pack(">H", self.keepalive_seconds)]))

    def _keepalive_loop(self):
        while not self._stop.wait(self.keepalive_seconds / 2):
            try:
                self._send_keepalive()
            except Exception:
                return

    def close(self):
        self._stop.set()
        try:
            self.transport.close()
        except Exception:
            pass

    def call_many(self, calls, timeout=10.0):
        """Send several commands in one message, return their response parameter readers in order.

        ``calls`` is a list of (ono, level, index, Writer or None).
        """
        handles, pdus = [], []
        for ono, level, index, params in calls:
            self.handle = (self.handle + 1) & 0xFFFFFFFF or 1
            handles.append(self.handle)
            pdus.append(build_command(self.handle, ono, level, index, params))
        for offset in range(0, len(pdus), 200):  # keep messages reasonably small
            self.transport.send(build_message(PDU_COMMAND_RRQ, pdus[offset:offset + 200]))
        deadline = time.monotonic() + timeout
        while not all(h in self.responses for h in handles):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Fc2Error("Timeout waiting for responses from Focusrite Control 2.")
            self.buffer += self.transport.recv(remaining)
            messages, self.buffer = parse_messages(self.buffer)
            for pdu_type, pdus_in in messages:
                if pdu_type != PDU_RESPONSE:
                    continue  # keep-alive and notifications are ignored
                for pdu in pdus_in:
                    _size, handle, status, _count = struct.unpack_from(">IIBB", pdu)
                    self.responses[handle] = (status, pdu[10:])
        results = []
        for handle, (ono, level, index, _params) in zip(handles, calls):
            status, data = self.responses.pop(handle)
            if status != 0:
                raise Fc2Error("Command {}.{} on object {} failed with status {}.".format(level, index, ono, status))
            results.append(Reader(data))
        return results

    def call(self, ono, level, index, params=None, timeout=10.0):
        return self.call_many([(ono, level, index, params)], timeout)[0]


#
# AES70 classes used by FC2 (class id -> name, getter/setter method ids and value codec)
#

CLASS_NAMES = {
    (1,): "OcaRoot", (1, 1): "OcaWorker", (1, 2): "OcaAgent", (1, 1, 3): "OcaBlock",
    (1, 1, 1): "OcaActuator", (1, 1, 1, 1): "OcaBasicActuator", (1, 1, 1, 1, 1): "OcaBooleanActuator",
    (1, 1, 1, 1, 12): "OcaStringActuator", (1, 1, 1, 2): "OcaMute", (1, 1, 1, 4): "OcaSwitch",
    (1, 1, 1, 5): "OcaGain", (1, 1, 1, 6): "OcaPanBalance",
    (1, 1, 2): "OcaSensor", (1, 1, 2, 1): "OcaBasicSensor", (1, 1, 2, 1, 1): "OcaBooleanSensor",
    (1, 1, 2, 1, 8): "OcaUint32Sensor", (1, 1, 2, 1, 12): "OcaStringSensor", (1, 1, 2, 2): "OcaLevelSensor",
}
BLOCK_CLASS_ID = (1, 1, 3)
MUTE_MUTED, MUTE_UNMUTED = 1, 2

# class name -> (getter method, reader, setter method or None, writer)
VALUE_METHODS = {
    "OcaGain": ((4, 1), lambda r: r.f32(), (4, 2), lambda w, v: w.f32(float(v))),
    "OcaPanBalance": ((4, 1), lambda r: r.f32(), (4, 2), lambda w, v: w.f32(float(v))),
    "OcaSwitch": ((4, 1), lambda r: r.u16(), (4, 2), lambda w, v: w.u16(int(v))),
    "OcaMute": ((4, 1), lambda r: r.u8() == MUTE_MUTED, (4, 2),
                lambda w, v: w.u8(MUTE_MUTED if v else MUTE_UNMUTED)),
    "OcaBooleanActuator": ((5, 1), lambda r: r.bool(), (5, 2), lambda w, v: w.bool(bool(v))),
    "OcaStringActuator": ((5, 1), lambda r: r.string(), (5, 2), lambda w, v: w.string(str(v))),
    "OcaBooleanSensor": ((5, 1), lambda r: r.bool(), None, None),
    "OcaStringSensor": ((5, 1), lambda r: r.string(), None, None),
    "OcaLevelSensor": ((4, 1), lambda r: r.f32(), None, None),
    "OcaUint32Sensor": ((5, 1), lambda r: r.u32(), None, None),
}


def class_name(class_id):
    """Name of the most specific known AES70 class for ``class_id`` (custom classes map to their base)."""
    for length in range(len(class_id), 0, -1):
        name = CLASS_NAMES.get(tuple(class_id[:length]))
        if name:
            return name
    return "Unknown"


@dataclass
class Fc2Object:
    path: str
    ono: int
    class_id: tuple
    class_name: str


#
# High level client
#

class Fc2Client:
    """Connection to the secure FC2 endpoint with access to objects by role path (e.g. ``Mixes/0/Gain``)."""

    def __init__(self, server, identity, timeout=10.0):
        self.server = server
        self.identity = identity
        self.timeout = timeout
        self.conn = None
        self._objects = {}   # path -> Fc2Object
        self._children = {}  # block path -> [Fc2Object]

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_exc):
        self.close()
        return False

    def connect(self):
        rx_key, _tx_key = sodium.crypto_kx_client_session_keys(
            self.identity.public_key, self.identity.private_key, bytes.fromhex(self.server.public_key_hex))
        url = "ws://{}:{}/{}".format(self.server.host, self.server.secure_port, self.identity.public_key_hex)
        try:
            ws = ws_connect(url, origin="capacitor://localhost", open_timeout=self.timeout, max_size=None)
        except Exception as e:
            if "404" in str(e):
                raise Fc2NotPairedError("Focusrite Control 2 does not know this client; pair it first.") from e
            raise Fc2Error("Could not connect to Focusrite Control 2 at {}: {}".format(url, e)) from e
        # FC2 uses the client receive key (sharedRx) for both directions.
        self.conn = _Ocp1Connection(_SecureTransport(ws, rx_key, self.timeout))

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    # -- Object tree ----------------------------------------------------------------------------------

    def _members(self, block_path, block_ono):
        if block_path in self._children:
            return self._children[block_path]
        reader = self.conn.call(block_ono, 3, 5, timeout=self.timeout)  # OcaBlock.GetMembers
        members = []
        for _ in range(reader.u16()):
            ono = reader.u32()
            class_id, _version = reader.class_identification()
            members.append((ono, class_id))
        roles = self.conn.call_many([(ono, 1, 5, None) for ono, _ in members], self.timeout)  # OcaRoot.GetRole
        children = []
        for (ono, class_id), role_reader in zip(members, roles):
            path = role_reader.string() if not block_path else "{}/{}".format(block_path, role_reader.string())
            obj = Fc2Object(path, ono, class_id, class_name(class_id))
            self._objects[path] = obj
            children.append(obj)
        self._children[block_path] = children
        return children

    def resolve(self, path):
        """Return the Fc2Object for a role path, loading only the blocks along the path."""
        if path in self._objects:
            return self._objects[path]
        parts = path.strip("/").split("/")
        block_path, block_ono = "", ROOT_ONO
        for depth in range(len(parts)):
            self._members(block_path, block_ono)
            current = "/".join(parts[:depth + 1])
            obj = self._objects.get(current)
            if obj is None:
                raise Fc2Error("Object not found: {}".format(current))
            block_path, block_ono = current, obj.ono
        return self._objects[path]

    def tree(self, path="", ono=ROOT_ONO):
        """Load and return all objects below ``path`` (default: the whole tree), in tree order."""
        result = []
        for obj in self._members(path, ono):
            result.append(obj)
            if obj.class_id[:3] == BLOCK_CLASS_ID:
                result.extend(self.tree(obj.path, obj.ono))
        return result

    # -- Values ---------------------------------------------------------------------------------------

    def get_many(self, paths):
        """Read the current values of several objects in one round trip. Returns {path: value}."""
        objects = [self.resolve(p) for p in paths]
        for obj in objects:
            if obj.class_name not in VALUE_METHODS:
                raise Fc2Error("No value for {} ({}).".format(obj.path, obj.class_name))
        calls = [(obj.ono,) + VALUE_METHODS[obj.class_name][0] + (None,) for obj in objects]
        readers = self.conn.call_many(calls, self.timeout)
        return {obj.path: VALUE_METHODS[obj.class_name][1](r) for obj, r in zip(objects, readers)}

    def get(self, path):
        return self.get_many([path])[path]

    def position_names(self, path):
        """Names of the positions of an OcaSwitch (e.g. ``["None", "Mix A", ...]`` for RoutedSource)."""
        return self.conn.call(self.resolve(path).ono, 4, 5, timeout=self.timeout).string_list()

    def set_many(self, values):
        """Set several values in one round trip. ``values`` is {path: value}; for an OcaSwitch the value may be a
        position name (e.g. ``"Mix A"``), for OcaMute ``True`` means muted."""
        calls = []
        for path, value in values.items():
            obj = self.resolve(path)
            methods = VALUE_METHODS.get(obj.class_name)
            if not methods or methods[2] is None:
                raise Fc2Error("{} ({}) is not writable.".format(path, obj.class_name))
            if obj.class_name == "OcaSwitch" and isinstance(value, str) and not value.isdigit():
                names = self.position_names(path)
                if value not in names:
                    raise Fc2Error("Unknown position '{}' for {}, valid: {}".format(value, path, names))
                value = names.index(value)
            writer = Writer()
            methods[3](writer, value)
            calls.append((obj.ono,) + methods[2] + (writer,))
        self.conn.call_many(calls, self.timeout)

    def set(self, path, value):
        self.set_many({path: value})


#
# Pairing (onboarding endpoint, FocusriteAuthenticationAgent)
#

AUTH_AGENT_ONO = 4096


class _Onboarding:
    def __init__(self, server, timeout):
        url = "ws://{}:{}/".format(server.host, server.onboarding_port)
        self.conn = _Ocp1Connection(_PlainTransport(ws_connect(url, open_timeout=timeout, max_size=None)))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.conn.close()
        return False

    def api_version(self):
        return self.conn.call(AUTH_AGENT_ONO, 3, 4).u16()

    def state(self):
        return self.conn.call(AUTH_AGENT_ONO, 3, 3).string()


def onboarding_state(server, timeout=10.0):
    """Return FC2's onboarding state: ``ready`` (no request pending) or ``scanning`` (QR code shown)."""
    with _Onboarding(server, timeout) as onboarding:
        return onboarding.state()


def request_approval(server, identity, client_name=None, timeout=300.0):
    """Step 1 of pairing: FC2 shows an approval request with ``client_name``. Blocks until the user decides.

    Returns FC2's decision (``approved`` on success). Afterwards FC2 shows a QR code, see send_qr_data().
    """
    client_name = client_name or default_client_name()
    nonce = os.urandom(sodium.crypto_box_NONCEBYTES)
    encrypted = sodium.crypto_box(client_name.encode("utf-8"), nonce, bytes.fromhex(server.public_key_hex),
                                  identity.private_key)
    with _Onboarding(server, 10.0) as onboarding:
        state = onboarding.state()
        if state != "ready":
            raise Fc2Error("Pairing cannot start while onboarding is '{}'.".format(state))
        params = Writer().blob(identity.public_key).blob(nonce + encrypted)
        return onboarding.conn.call(AUTH_AGENT_ONO, 3, 1, params, timeout=timeout).string()


def send_qr_data(server, qr_hex, timeout=30.0):
    """Step 2 of pairing: send the content of the QR code (hex string) FC2 shows. Returns ``approved`` on success."""
    qr_hex = qr_hex.strip()
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", qr_hex):
        raise Fc2Error("The QR content is not a hex string.")
    with _Onboarding(server, 10.0) as onboarding:
        return onboarding.conn.call(AUTH_AGENT_ONO, 3, 2, Writer().blob(bytes.fromhex(qr_hex)), timeout=timeout).string()
