"""WebSocket (RFC 6455) mit Bordmitteln von Python – nur was die App braucht: verbinden, Text senden, Text empfangen.

Die App spricht damit mit dem Matter-Programm auf diesem Pi, über einen Unix-Socket: Den erreicht nur die App, kein
anderes Gerät im Haus. Ein Client ist eine Verbindung: connect(), dann loop() bis die Verbindung endet. Neu verbinden
macht heizapp.matter_net.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import select
import socket
import struct
import threading
import time
from typing import Callable

log = logging.getLogger("heizapp.matter")
MAX_MESSAGE = 16 << 20   # every value of every device comes in one message: about 100 kB per device
MAX_HEAD = 16 << 10
CONTINUATION, TEXT, BINARY, CLOSE, PING, PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"   # RFC 6455, 1.3: with it the server proves it speaks WebSocket


class WebSocketError(Exception):
    """The connection failed, was refused or has ended."""


class _Idle(Exception):
    """Nothing arrived in time."""


def encode(kind: int, body: bytes, key: bytes | None = None) -> bytes:
    """One frame from a client: always whole (FIN) and masked, as RFC 6455 asks of clients."""
    key = os.urandom(4) if key is None else key
    size = len(body)
    if size < 126:
        head = bytes([0x80 | kind, 0x80 | size])
    elif size < 1 << 16:
        head = bytes([0x80 | kind, 0x80 | 126]) + struct.pack("!H", size)
    else:
        head = bytes([0x80 | kind, 0x80 | 127]) + struct.pack("!Q", size)
    return head + key + _mask(body, key)


def _mask(body: bytes, key: bytes) -> bytes:
    """Every byte with the key's byte in turn (XOR) – as one large number, that is quick for long texts too."""
    if not body:
        return b""
    pad = (key * (len(body) // 4 + 1))[:len(body)]
    return (int.from_bytes(body, "big") ^ int.from_bytes(pad, "big")).to_bytes(len(body), "big")


def decode(buffer: bytearray) -> tuple[bool, int, bytes] | None:
    """The first complete frame in buffer, taken out of it: whether it ends its message, kind, body. None while more
    has to arrive."""
    if len(buffer) < 2:
        return None
    first, second = buffer[0], buffer[1]
    if first & 0x70:
        raise WebSocketError("ungültige Nachricht vom Matter-Programm")
    size, at = second & 0x7F, 2
    if size == 126:
        if len(buffer) < 4:
            return None
        size, at = struct.unpack("!H", buffer[2:4])[0], 4
    elif size == 127:
        if len(buffer) < 10:
            return None
        size, at = struct.unpack("!Q", buffer[2:10])[0], 10
    if size > MAX_MESSAGE:
        raise WebSocketError(f"Nachricht zu groß ({size >> 10} kB)")
    key = b""
    if second & 0x80:   # a server never masks; read all the same
        key, at = bytes(buffer[at:at + 4]), at + 4
    if len(buffer) < at + size:
        return None
    body = bytes(buffer[at:at + size])
    del buffer[:at + size]
    return bool(first & 0x80), first & 0x0F, _mask(body, key) if key else body


class Client:
    """One connection over a Unix socket. on_message(text) runs in the thread that calls loop()."""

    def __init__(self, path: str, resource: str = "/", on_message: Callable[[str], None] | None = None,
                 keepalive: int = 30):
        self.path, self.resource, self.on_message, self.keepalive = path, resource, on_message, keepalive
        self._sock: socket.socket | None = None
        self._buffer = bytearray()
        self._parts: list[bytes] | None = None   # the message whose frames are arriving
        self._send_lock = threading.Lock()
        self._closed = threading.Event()
        self._heard = 0.0     # monotonic time of the last frame received – 0: not connected yet
        self._ping = 0.0      # a ping is out since then, until anything arrives

    # ------------------------------------------------------------------ the connection
    def connect(self, timeout: float = 10.0) -> None:
        """Connect and agree on WebSocket. WebSocketError if the other side does not, OSError if it cannot be reached."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock = sock
        sock.settimeout(timeout)
        sock.connect(self.path)
        key = base64.b64encode(os.urandom(16)).decode()
        self._send(f"GET {self.resource} HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode("ascii"))
        deadline = time.monotonic() + timeout
        while b"\r\n\r\n" not in self._buffer:
            if len(self._buffer) > MAX_HEAD:
                raise WebSocketError("unerwartete Antwort vom Matter-Programm")
            try:
                self._more(deadline)
            except _Idle:
                raise WebSocketError("das Matter-Programm antwortet nicht") from None
        end = self._buffer.index(b"\r\n\r\n") + 4
        lines = bytes(self._buffer[:end]).decode("latin-1").split("\r\n")
        del self._buffer[:end]
        heads = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:]) if v}
        proof = base64.b64encode(hashlib.sha1((key + MAGIC).encode("ascii")).digest()).decode()
        if lines[0].split(" ")[1:2] != ["101"] or heads.get("sec-websocket-accept") != proof:
            raise WebSocketError("unerwartete Antwort vom Matter-Programm")
        self._heard = time.monotonic()

    def send(self, text: str) -> None:
        """Send one message – from any thread."""
        self._send(encode(TEXT, text.encode("utf-8")))

    def loop(self, stop: threading.Event | None = None) -> None:
        """Hand on messages until the connection ends (WebSocketError, OSError), close() is called or stop is set."""
        while not self._closed.is_set() and not (stop and stop.is_set()):
            try:
                self._keep_alive()
                frame = self._receive(time.monotonic() + 1.0)
            except _Idle:
                continue
            except (WebSocketError, OSError, ValueError):
                if self._closed.is_set():
                    return
                raise
            self._handle(*frame)

    def close(self) -> None:
        """End the connection (also from another thread: loop() then returns)."""
        if self._closed.is_set():
            return
        self._closed.set()
        sock = self._sock
        if sock is None:
            return
        if self._heard:   # we were connected: say goodbye
            try:
                with self._send_lock:
                    sock.sendall(encode(CLOSE, struct.pack("!H", 1000)))
            except OSError:
                pass
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()

    # ------------------------------------------------------------------ inside
    def _send(self, data: bytes) -> None:
        sock = self._sock
        if sock is None or self._closed.is_set():
            raise WebSocketError("keine Verbindung zum Matter-Programm")
        with self._send_lock:
            sock.sendall(data)

    def _more(self, deadline: float) -> None:
        """Wait for more bytes; _Idle when none came by the deadline."""
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise _Idle()
            sock = self._sock
            if sock is None or self._closed.is_set():
                raise WebSocketError("keine Verbindung zum Matter-Programm")
            readable, _, _ = select.select([sock], [], [], min(left, 1.0))
            if not readable:
                continue
            chunk = sock.recv(65536)
            if not chunk:
                raise WebSocketError("das Matter-Programm hat die Verbindung beendet")
            self._buffer += chunk
            return

    def _receive(self, deadline: float) -> tuple[bool, int, bytes]:
        while True:
            frame = decode(self._buffer)
            if frame:
                self._heard, self._ping = time.monotonic(), 0.0
                return frame
            self._more(deadline)

    def _keep_alive(self) -> None:
        """A ping when nothing arrived for the keepalive; nothing at all within another one ends the connection."""
        now = time.monotonic()
        if self._ping and now - self._ping > self.keepalive:
            raise WebSocketError("das Matter-Programm antwortet nicht mehr")
        if not self._ping and now - self._heard >= self.keepalive:
            self._send(encode(PING, b""))
            self._ping = now

    def _handle(self, last: bool, kind: int, body: bytes) -> None:
        if kind == PING:
            self._send(encode(PONG, body))
        elif kind == CLOSE:
            raise WebSocketError("das Matter-Programm hat die Verbindung beendet")
        elif kind in (TEXT, CONTINUATION):
            if (kind == TEXT) == (self._parts is not None):   # a new message inside another one, or a rest of none
                raise WebSocketError("ungültige Nachricht vom Matter-Programm")
            self._parts = [body] if kind == TEXT else [*(self._parts or []), body]
            if sum(map(len, self._parts)) > MAX_MESSAGE:
                raise WebSocketError("Nachricht zu groß")
            if last:
                text, self._parts = b"".join(self._parts).decode("utf-8", "replace"), None
                if self.on_message:
                    try:
                        self.on_message(text)
                    except Exception:  # a message we cannot handle must not end the connection
                        log.exception("Matter: Fehler bei einer Nachricht")
