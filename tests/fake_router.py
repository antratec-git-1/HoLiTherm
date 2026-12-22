"""A pretend Thread router (OpenThread Border Router) for the tests and the demo: its two sockets, with the answers the real
otbr-agent 2026.11.0 gave in a test Linux on 22.12.2026 (with OpenThread's simulated radio).

    rest.sock    HTTP: /node/state, /node/dataset/active
    wpan0.sock   its command line: „scan energy <ms> <channel>“ and nothing else

FakeRouter(folder) is the program: start() and stop() as systemd would do it. Its network – dataset, in hex – stays over a
stop, as in the real router's data folder. No radio, no routing.
"""
from __future__ import annotations

import json
import os
import secrets
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

NAME, CHANNEL = 3, 0   # kinds of values in a dataset


def make_dataset(name: str = "OpenThread-1a2b", channel: int = 11, key: bytes | None = None, pskc: bytes | None = None) -> str:
    """An active dataset as OpenThread writes it (hex): every value with its kind and length in front."""
    values = [(14, bytes((0, 0, 0, 0, 0, 1, 0, 0))), (CHANNEL, bytes((0, 0, channel))), (53, bytes.fromhex("000407fff800")[:6]),
              (2, secrets.token_bytes(8)), (7, b"\xfd" + secrets.token_bytes(5) + b"\0\0"), (5, key or secrets.token_bytes(16)),
              (NAME, name.encode()), (1, secrets.token_bytes(2)), (4, pskc or secrets.token_bytes(16)),
              (12, bytes.fromhex("02a0f7f8"))]
    return b"".join(bytes((kind, len(value))) + value for kind, value in values).hex()


def read_dataset(text: str) -> dict[int, bytes]:
    data, found, pos = bytes.fromhex(text), {}, 0
    while pos < len(data):
        found[data[pos]] = data[pos + 2:pos + 2 + data[pos + 1]]
        pos += 2 + data[pos + 1]
    return found


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    router: "FakeRouter"

    def handle_error(self, request, client_address):   # the other side hung up while the router „hangs“
        pass


class _Rest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self, code: int, body: str = "", kind: str = "application/json") -> None:
        self.send_response(code)
        if body:
            self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())

    def _ready(self) -> "FakeRouter":
        router = self.server.router
        while router.hangs:   # the stick does not answer: the router answers nobody
            time.sleep(0.01)
        return router

    def do_GET(self):
        router = self._ready()
        router.asked.append(f"GET {self.path}")
        if self.path == "/node/state":
            return self._answer(200, json.dumps(router.role()))
        if self.path == "/node/dataset/active":
            if router.dataset is None:
                return self._answer(204)
            if self.headers.get("Accept") == "text/plain":
                return self._answer(200, router.dataset, "text/plain")
            parts = read_dataset(router.dataset)
            return self._answer(200, json.dumps({"networkName": parts[NAME].decode(), "channel": parts[CHANNEL][2],
                                                 "networkKey": parts[5].hex(), "pskc": parts[4].hex()}))
        self._answer(404, '{"title": "Not Found", "status": 404}')

    def do_PUT(self):
        router = self._ready()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        router.asked.append(f"PUT {self.path}")
        if self.path == "/node/state":
            if body not in ('"enable"', '"disable"'):
                return self._answer(400, '{"title": "Bad Request", "status": 400}')
            router.enable(body == '"enable"')
            return self._answer(200)
        if self.path == "/node/dataset/active":
            if router.enabled:
                return self._answer(409, '{"title": "Conflict", "status": 409}')
            if self.headers.get("Content-Type") == "text/plain":
                router.dataset = body
            else:   # other spellings, like „NetworkName“, are ignored without a word – as the real one does
                value = json.loads(body)
                router.dataset = make_dataset(value.get("networkName", "OpenThread-1a2b"), value.get("channel", 11))
            return self._answer(201)
        self._answer(404, '{"title": "Not Found", "status": 404}')


class _Line(socketserver.StreamRequestHandler):
    def handle(self):
        router = self.server.router
        for line in self.rfile:
            words = line.decode().split()
            router.asked.append(" ".join(words))
            if words[:2] == ["scan", "energy"] and len(words) == 4 and words[3].isdigit() and router.noise is not None:
                level = router.noise.get(int(words[3]), -98)
                answer = f"| Ch | RSSI |\r\n+----+------+\r\n| {int(words[3]):2} | {level:4} |\r\nDone\r\n> "
            else:
                answer = "Error 7: InvalidArgs\r\n> "
            self.wfile.write(answer.encode())


class FakeRouter:
    def __init__(self, folder: str | os.PathLike, attach: int = 2, seconds: float = 0.0):
        """attach: how often it answers „detached“ before its network stands; seconds: how long that takes at least."""
        self.folder, self.attach, self.seconds = Path(folder), attach, seconds
        self.dataset: str | None = None      # its network
        self.enabled = False                 # the network is switched on
        self.hangs = False                   # it accepts, but does not answer
        self.noise: dict[int, int] | None = {15: -71, 20: -88, 25: -52}   # dBm on each channel; None: it cannot listen
        self.asked: list[str] = []
        self._answers = 0
        self._since = 0.0
        self._servers: list[_Server] = []

    @property
    def running(self) -> bool:
        return bool(self._servers)

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        for name, handler in (("rest.sock", _Rest), ("wpan0.sock", _Line)):
            path = self.folder / name
            path.unlink(missing_ok=True)
            server = _Server(str(path), handler)
            server.router = self
            threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
            self._servers.append(server)
        self.enable(self.dataset is not None)   # with a network from before it looks for it at once

    def stop(self) -> None:
        servers, self._servers, self.hangs, self.enabled = self._servers, [], False, False
        for server in servers:
            server.shutdown()
            server.server_close()
        for name in ("rest.sock", "wpan0.sock"):
            (self.folder / name).unlink(missing_ok=True)

    def enable(self, on: bool) -> None:
        self.enabled, self._answers, self._since = on, 0, time.monotonic()

    def role(self) -> str:
        if not self.enabled:
            return "disabled"
        self._answers += 1
        return "leader" if self._answers > self.attach and time.monotonic() - self._since >= self.seconds else "detached"
