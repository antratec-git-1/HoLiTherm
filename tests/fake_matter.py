"""A pretend Matter program (matter-server) for the tests and the demo: its socket ws.sock, with the answers the real
matter-server 1.6.2 (matter.js 0.18.2) gave in a test Linux on 22.12.2026 – to simulated devices, too: no real Matter
device has been at it yet.

FakeMatter(folder) is the program: start() and stop() as systemd would do it. Its devices – plug(), lamp(), contact(),
bridge(), given to add() – stay over a stop, as in the real program's data folder. ready[code] is a new device that waits to
be paired with this code. power(node, False) takes a device its power: it answers nothing any more. No radio, no Bluetooth,
no encryption, no real network.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import socket
import socketserver
import struct
import threading
import time
from pathlib import Path

from heizapp.websocket import CLOSE, MAGIC, PING, PONG, TEXT, decode

ON_OFF, LEVEL, DESCRIPTOR, BASIC, DIAGNOSTICS, BRIDGED, POWER, ENERGY, TOPOLOGY, COLOR = (
    6, 8, 29, 40, 51, 57, 144, 145, 156, 768)
CODE, QR = "34970112332", "MT:Y.K9042C00KA0648G00"   # the public example codes of the Matter project
OTHER_CODE = "10055012331"                            # made for a simulated device
WIFI, LAN, THREAD = 1, 2, 4                           # kinds of connection
SILENT = "Peer did not acknowledge our message (timed out after 13.5s)"


def frame(kind: int, body: bytes = b"", last: bool = True) -> bytes:
    """One frame from a server: not masked."""
    size, first = len(body), (0x80 if last else 0) | kind
    head = (bytes((first, size)) if size < 126 else bytes((first, 126)) + struct.pack("!H", size) if size < 1 << 16
            else bytes((first, 127)) + struct.pack("!Q", size))
    return head + body


def check_digit(digits: str) -> str:
    """Verhoeff's check digit – the last digit of a pairing code."""
    def times(a: int, b: int) -> int:   # in the dihedral group D5
        return (a + b) % 5 if a < 5 and b < 5 else (a + b % 5) % 5 + 5 if a < 5 else (a - b) % 5 + 5 if b < 5 else (a - b) % 5
    turns, at, value = [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], 1, 0
    for digit in reversed(digits):
        number = int(digit)
        for _ in range(at % 8):
            number = turns[number]
        value, at = times(value, number), at + 1
    return str(value if value > 4 else -value % 5)


# ---------------------------------------------------------------------- devices
def _device(maker: str, product: str, parts: dict[int, dict], label: str, via: int, mac: str, parents: dict | None) -> dict:
    """What the program says of a device: attributes „endpoint/cluster/attribute“ -> value."""
    root = {DESCRIPTOR: {0: [{"0": 22, "1": 5}], 3: sorted(parts)}, BASIC: {1: maker, 3: product, 5: label, 10: "1.4.2"},
            DIAGNOSTICS: {0: [{"0": "wlan0", "1": True, "4": base64.b64encode(bytes.fromhex(mac)).decode(), "7": via}]}}
    attributes = {f"{e}/{cluster}/{a}": value for e, clusters in {0: root, **parts}.items()
                  for cluster, values in clusters.items() for a, value in values.items()}
    return {"date_commissioned": "2026-12-22T17:27:58.979000", "last_interview": "2026-12-22T17:27:59.120000",
            "interview_version": 6, "available": True, "is_bridge": any(14 in {t["0"] for t in p[DESCRIPTOR][0]}
                                                                         for p in parts.values()),
            "attribute_subscriptions": [], "matter_version": "1.6.1", "attributes": attributes,
            "endpoint_parents": parents or {str(e): 0 for e in parts}}


def _kinds(*kinds: int) -> dict:
    return {0: [{"0": kind, "1": 5} for kind in kinds], 1: []}


def plug(maker: str = "Muster", product: str = "Smart Plug", watts: float | None = None, wh: float = 0.0, on: bool = False,
         count: int = 1, label: str = "", via: int = WIFI, mac: str = "02AA00000001", startup=None, meter: int | None = None,
         apart: bool = False) -> dict:
    """A plug (count: with so many sockets, each on its own). watts: it measures – in the plug's own part, in part number
    `meter`, or (apart) in one that says whose power it measures. startup: what it does when power comes back (None: it
    has not said it; False: it has no such setting)."""
    parts, parents = {}, {}
    for e in range(1, count + 1):
        parts[e] = {DESCRIPTOR: _kinds(266), ON_OFF: {0: on, **({} if startup is False else {16387: startup})}}
        parents[str(e)] = 0
        if watts is not None:
            measured = {POWER: {8: round(watts * 1000)}, ENERGY: {1: {"0": round(wh * 1000)}}}
            if meter or apart:
                m = (meter or 10) + e - 1
                parts[m] = {DESCRIPTOR: _kinds(1296), **measured, **({TOPOLOGY: {0: [e]}} if apart else {})}
                parents[str(m)] = 0
            else:
                parts[e].update(measured)
    return _device(maker, product, parts, label, via, mac, parents)


def _lamp_part(level: int | None, mired: int | None, hue: int | None, on: bool, xy: bool = False, low: int = 1) -> dict:
    kind = 256 if level is None else 257 if mired is None else 268 if hue is None else 269
    part = {DESCRIPTOR: _kinds(kind), ON_OFF: {0: on, 16387: None}}
    if level is not None:
        part[LEVEL] = {0: level, 2: low, 3: 254}
    if mired is not None:
        can = 16 | (0 if hue is None else 8 if xy else 9)
        part[COLOR] = {7: mired, 8: 2, 16394: can, 16395: 153, 16396: 500,
                       **({} if hue is None else {3: 24939, 4: 24701} if xy else {0: hue, 1: 0, 3: 24939, 4: 24701})}
    return part


def lamp(maker: str = "Muster", product: str = "Lamp", level: int | None = 254, mired: int | None = None,
         hue: int | None = None, on: bool = False, label: str = "", via: int = THREAD, xy: bool = False, low: int = 1,
         mac: str = "02AA00000002") -> dict:
    """A lamp: on and off (level None), dimmable, with colour temperatures (mired), with colours (hue; xy: it takes only x
    and y)."""
    return _device(maker, product, {1: _lamp_part(level, mired, hue, on, xy, low)}, label, via, mac, None)


def contact(maker: str = "Muster", product: str = "Door Sensor") -> dict:
    """A kind of device the app does not know yet."""
    return _device(maker, product, {1: {DESCRIPTOR: _kinds(21), 69: {0: True}}}, "", THREAD, "02AA00000003", None)


def bridge(names: dict[int, str], maker: str = "Muster", product: str = "Bridge") -> dict:
    """A bridge with a dimmable lamp behind each part number, by its name there."""
    parts = {1: {DESCRIPTOR: _kinds(14)}}
    for e, name in names.items():
        parts[e] = {**_lamp_part(120, None, None, False), DESCRIPTOR: _kinds(19, 257),
                    BRIDGED: {1: maker, 3: "Bulb", 5: name, 17: True}}
    return _device(maker, product, parts, "", LAN, "02AA00000004", {str(e): 0 if e == 1 else 1 for e in parts})


# ---------------------------------------------------------------------- the program
class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    program: "FakeMatter"

    def handle_error(self, request, client_address):   # the app hung up
        pass


class _Session(socketserver.BaseRequestHandler):
    """One connection of the app."""

    def setup(self):
        self.lock, self.listening = threading.Lock(), False
        self.program: FakeMatter = self.server.program

    def write(self, data: bytes) -> None:
        with self.lock:
            try:
                self.request.sendall(data)
            except OSError:
                pass

    def say(self, message: dict) -> None:
        self.write(frame(TEXT, json.dumps(message).encode()))

    def handle(self):
        head = b""
        while b"\r\n\r\n" not in head:
            part = self.request.recv(4096)
            if not part:
                return
            head += part
        program = self.program
        lines = head.decode().split("\r\n")
        fields = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:]) if v}
        if program.refuses or lines[0].split(" ")[1] != "/ws":
            self.write(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
            return
        proof = base64.b64encode(hashlib.sha1((fields["sec-websocket-key"] + MAGIC).encode()).digest()).decode()
        self.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Accept: {proof}\r\n\r\n".encode())
        program.sessions.append(self)
        self.say(program.info())
        buffer = bytearray()
        try:
            while True:
                got = decode(buffer)
                if got is None:
                    part = self.request.recv(65536)
                    if not part:
                        return
                    buffer += part
                    continue
                _, kind, body = got
                if kind == CLOSE:
                    return
                if kind == PING and not program.hangs:
                    self.write(frame(PONG, body))
                elif kind == TEXT and not program.hangs:
                    message = json.loads(body)
                    program.answering.append(threading.Thread(target=self.answer, args=(message,), daemon=True))
                    program.answering[-1].start()
        except OSError:
            pass
        finally:
            if self in program.sessions:
                program.sessions.remove(self)

    def answer(self, message: dict) -> None:
        command, args = message["command"], message.get("args") or {}
        program = self.program
        program.asked.append((command, args))
        if command == "start_listening":
            self.listening = True
        try:
            answer = {"result": program.do(command, args)}
        except _Failure as exc:
            answer = exc.args[0]
        if not program.running:   # it ended meanwhile: no answer comes
            return
        self.say({"message_id": message["message_id"], **answer})
        for event in program.after.pop(threading.get_ident(), []):
            program.tell(*event)


class _Failure(Exception):
    pass


def _fail(code: int, details: str, reason: str | None = None) -> None:
    raise _Failure({"error_code": code, "details": details, **({"reason": reason} if reason else {})})


class FakeMatter:
    def __init__(self, folder: str | os.PathLike):
        self.folder = Path(folder)
        self.bluetooth, self.version = True, "1.6.2"
        self.nodes: dict[int, dict] = {}
        self.ready: dict[str, dict | tuple] = {}   # code -> a new device – or why pairing it fails: (code, details, reason)
        self.dataset: str | None = None            # the access to a Thread network, as the app gave it
        self.takes = 0.0          # seconds a pairing takes
        self.silence = 0.05       # seconds until the program gives up on a device without power (the real one: 13.5)
        self.dark: set[int] = set()
        self.returned: dict[int, int] = {}  # how often a device got its power back
        self.refuses = self.hangs = False   # it takes no connection · it takes it, but says nothing
        self.asked: list[tuple[str, dict]] = []
        self.after: dict[int, list] = {}    # what is said after an answer, by the thread that gives it
        self.answering: list[threading.Thread] = []
        self.sessions: list[_Session] = []
        self._server: _Server | None = None
        self._next = 1

    # ------------------------------------------------------------------ as systemd does it
    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "ws.sock"
        path.unlink(missing_ok=True)
        self._server = _Server(str(path), _Session)
        self._server.program = self
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        for session in list(self.sessions):
            try:
                session.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        (self.folder / "ws.sock").unlink(missing_ok=True)

    # ------------------------------------------------------------------ its devices
    def add(self, device: dict) -> int:
        """A device that was paired: its number."""
        self._next += 1
        self.nodes[self._next] = {"node_id": self._next, **copy.deepcopy(device)}
        return self._next

    def get(self, node: int, path: str):
        return self.nodes[node]["attributes"][path]

    def report(self, node: int, path: str, value) -> None:
        """The device says a new value itself – its button was pressed, its meter counted."""
        self.nodes[node]["attributes"][path] = value
        self.tell("attribute_updated", [node, path, value])

    def power(self, node: int, on: bool) -> None:
        """Take a device its power, or give it back: then it says something within a second – the program tells the app
        only what it says, not that it was away – and a command that is still open fails right after that."""
        (self.dark.discard if on else self.dark.add)(node)
        if on:
            self.tell("node_event", {"node_id": node, "endpoint_id": 0, "cluster_id": BASIC, "event_id": 0})
            self.returned[node] = self.returned.get(node, 0) + 1

    def all_told(self) -> None:
        """Wait until every answer so far has gone out – with the values that changed, which follow it."""
        for thread in list(self.answering):
            thread.join(5)

    def available(self, node: int, on: bool) -> None:
        self.nodes[node]["available"] = on
        self.tell("node_updated", self.nodes[node])

    def tell(self, event: str, data) -> None:
        for session in list(self.sessions):
            if session.listening:
                session.say({"event": event, "data": data})

    def commands(self, name: str = "device_command") -> list[dict]:
        """What the app asked for under this name."""
        return [args for command, args in list(self.asked) if command == name]

    # ------------------------------------------------------------------ what it answers
    def info(self) -> dict:
        return {"fabric_id": 1, "compressed_fabric_id": 1, "fabric_index": 1, "schema_version": 15,
                "min_supported_schema_version": 11, "sdk_version": f"matter-server/{self.version} (matter.js/0.18.2)",
                "wifi_credentials_set": False, "thread_credentials_set": self.dataset is not None,
                "bluetooth_enabled": self.bluetooth, "ble_proxy_enabled": False, "controller_node_id": 112233}

    def do(self, command: str, args: dict):
        if command == "start_listening":
            return list(self.nodes.values())
        if command == "set_thread_dataset":
            self.dataset = args["dataset"]
            return None
        if command == "parse_onboarding_payload":
            self._read(args["code"])
            return {"passcode": 0, "short_discriminator": 0}
        if command == "commission_with_code":
            return self._commission(args)
        if command == "remove_node":
            if self.nodes.pop(args["node_id"], None) is None:
                _fail(5, f"Node {args['node_id']} not found")
            self.tell("node_removed", args["node_id"])   # the event comes first
            return None
        if command in ("device_command", "write_attribute", "read_attribute"):
            node = self.nodes.get(args["node_id"])
            if node is None:
                _fail(5, f"Node {args['node_id']} not found")
            if args["node_id"] in self.dark:
                end, before = time.monotonic() + self.silence, self.returned.get(args["node_id"])
                while time.monotonic() < end:
                    if self.returned.get(args["node_id"]) != before:
                        _fail(0, "Channel is closed")
                    time.sleep(0.005)
                _fail(0, SILENT)
            return getattr(self, "_" + command)(node, args)
        _fail(9, f"Unknown command {command}")

    @staticmethod
    def _read(code: str) -> None:
        if not (code.startswith("MT:") or code.isdigit() and check_digit(code[:-1]) == code[-1]):
            _fail(8, "Invalid onboarding payload: checksum", "invalid-payload")

    def _commission(self, args: dict):
        self._read(args["code"])
        device, end = self.ready.get(args["code"]), time.monotonic() + self.takes
        while time.monotonic() < end and self.running:
            time.sleep(0.01)
        if device is None:
            _fail(1, "Commission failed: discovery of node with discriminator 15 failed: No commissionable device was "
                     "discovered", "not-discovered")
        if isinstance(device, tuple):
            _fail(*device)
        del self.ready[args["code"]]
        number = self.add(device)
        self.tell("node_added", self.nodes[number])
        return self.nodes[number]

    def _later(self, node: dict, changes: dict[str, object]) -> None:
        """The answer goes out first, then the values that changed."""
        news = [("attribute_updated", [node["node_id"], path, value]) for path, value in changes.items()
                if node["attributes"].get(path) != value]
        node["attributes"].update(changes)
        self.after[threading.get_ident()] = news

    def _device_command(self, node: dict, args: dict) -> None:
        e, cluster, name, payload = args["endpoint_id"], args["cluster_id"], args["command_name"], args["payload"]
        a = node["attributes"]
        needed = {"MoveToLevelWithOnOff": ("level",), "MoveToColorTemperature": ("colorTemperatureMireds",),
                  "MoveToHueAndSaturation": ("hue", "saturation"), "MoveToColor": ("colorX", "colorY")}.get(name)
        if f"{e}/{cluster}/0" not in a and f"{e}/{cluster}/7" not in a or needed is None and name not in ("On", "Off"):
            _fail(8, f"Unknown command {name} on cluster {cluster} endpoint {e}")
        for field in (*(needed or ()), *(("transitionTime", "optionsMask", "optionsOverride") if needed else ())):
            if field not in payload:   # the real one wants every field
                _fail(8, f"Missing field {field}")
        if name in ("On", "Off"):
            self._later(node, {f"{e}/{ON_OFF}/0": name == "On"})
        elif name == "MoveToLevelWithOnOff":
            level = max(payload["level"], a[f"{e}/{LEVEL}/2"])
            self._later(node, {f"{e}/{LEVEL}/0": level, f"{e}/{ON_OFF}/0": True})
        elif name == "MoveToColorTemperature":
            self._later(node, {f"{e}/{COLOR}/7": payload["colorTemperatureMireds"], f"{e}/{COLOR}/8": 2})
        elif name == "MoveToHueAndSaturation":
            self._later(node, {f"{e}/{COLOR}/0": payload["hue"], f"{e}/{COLOR}/1": payload["saturation"], f"{e}/{COLOR}/8": 0})
        else:
            self._later(node, {f"{e}/{COLOR}/3": payload["colorX"], f"{e}/{COLOR}/4": payload["colorY"], f"{e}/{COLOR}/8": 1})

    def _write_attribute(self, node: dict, args: dict) -> list:
        endpoint, cluster, attribute = map(int, args["attribute_path"].split("/"))
        known = args["attribute_path"] in node["attributes"]
        if known:
            self._later(node, {args["attribute_path"]: args["value"]})
        return [{"Path": {"EndpointId": endpoint, "ClusterId": cluster, "AttributeId": attribute},
                 "Status": 0 if known else 134}]

    def _read_attribute(self, node: dict, args: dict) -> dict:
        paths = args["attribute_path"] if isinstance(args["attribute_path"], list) else [args["attribute_path"]]
        return {path: node["attributes"][path] for path in paths if path in node["attributes"]}
