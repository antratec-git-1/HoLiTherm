"""A pretend camera program (go2rtc) for the tests and the demo: its socket api.sock, with the answers the real go2rtc 1.11.0
gave in a test Linux on 23.12.2026 – to a pretend camera – and, for late_format, on a Raspberry Pi to a real Aqara G100.

FakeGo2rtc(folder) is the program: start() and stop() as systemd would do it. cameras["192.168.1.60:8554/ch2"] = Camera() is
a camera with this address; at any other address of the pretend home network nothing listens. No RTSP, no real network, and
the pictures are none – unless a Camera has a source that brings real MP4 (the demo).
"""
from __future__ import annotations

import contextlib
import json
import socket
import socketserver
import struct
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

VERSION = "1.11.0"
ONLY_THE_PICTURE = "#media=video#backchannel=0"   # no sound, in neither direction


def box(kind: bytes, body: bytes = b"") -> bytes:
    """A box of an MP4 file: its length, its kind, what is in it."""
    return struct.pack("!I", 8 + len(body)) + kind + body


def part(data: bytes) -> bytes:
    """A part of a picture, with its length before it."""
    return struct.pack("!I", len(data)) + data


def head(sps: bytes, pps: bytes, width: int, height: int) -> bytes:
    """What a live picture begins with, byte by byte as the program writes it."""
    grid = bytes.fromhex("00010000" + "00" * 12 + "00010000" + "00" * 12 + "40000000")
    known = b"\1" + sps[1:4] + b"\xff\xe1" + struct.pack("!H", len(sps)) + sps + b"\1" + struct.pack("!H", len(pps)) + pps
    entry = (bytes(7) + b"\1" + bytes(16) + struct.pack("!HH", width, height) + bytes.fromhex("0048000000480000")
             + bytes(5) + b"\1" + bytes(32) + b"\0\x18\xff\xff" + box(b"avcC", known) + box(b"pasp", struct.pack("!II", 1, 1)))
    table = (box(b"stsd", bytes(7) + b"\1" + box(b"avc1", entry)) + box(b"stts", bytes(8)) + box(b"stsc", bytes(8))
             + box(b"stsz", bytes(12)) + box(b"stco", bytes(8)))
    media = (box(b"mdhd", bytes(12) + struct.pack("!I", 90000) + bytes(4) + b"\x55\xc4\0\0")
             + box(b"hdlr", bytes(8) + b"vide" + bytes(12) + b"VideoHandler\0")
             + box(b"minf", box(b"vmhd", b"\0\0\0\1" + bytes(8)) + box(b"dinf", box(b"dref", bytes(7) + b"\1" + box(
                 b"url ", b"\0\0\0\1"))) + box(b"stbl", table)))
    track = (box(b"tkhd", b"\0\0\0\3" + bytes(11) + b"\1" + bytes(16) + bytes(8) + grid
                 + struct.pack("!HHHH", width, 0, height, 0)) + box(b"mdia", media))
    movie = bytes(12) + struct.pack("!II", 1000, 0) + b"\0\1\0\0\1" + bytes(11) + grid + bytes(24) + b"\xff\xff\xff\xff"
    return box(b"ftyp", b"iso5\0\0\2\0iso5iso6mp41") + box(b"moov", box(b"mvhd", movie) + box(b"trak", track) + box(
        b"mvex", box(b"trex", bytes(7) + b"\1" + bytes(3) + b"\1" + bytes(12))))


# What a decoder has to know about a picture (SPS and PPS), and its size: of most cameras, which say it beforehand – of the
# Aqara G100, which says it only before the picture itself – and what the program writes into the head meanwhile
KNOWN = (bytes.fromhex("674d401feca02802dd8088000003000800000300f078c18cb0"), bytes.fromhex("68ebe3cb20"), 1280, 720)
G100 = (bytes.fromhex("274d0033e7402802dd35010101f000000300100000030283400029a80003e7c17fff0280"),
        bytes.fromhex("28ee3c80"), 1280, 720)
STOPGAP = (bytes.fromhex("6742000af841a2"), bytes.fromhex("68ce3880"), 128, 96)
HEAD = head(*KNOWN)


def picture(number: int, size: int = 0, before: bytes = b"") -> bytes:
    """One picture, as the program sends it: a box that says what comes, and the picture itself. before: parts of it that come
    before the picture."""
    kind = b"\x41" if number > 1 else b"\x65"
    return box(b"moof", box(b"mfhd", struct.pack("!II", 0, number))) + box(
        b"mdat", before + part(kind + b"Bild %d" % number + bytes(size)))


@dataclass
class Camera:
    """What comes from a camera. Its words when nothing does are those of the program: „{place}“ is its address and port."""
    login: tuple[str, str] | None = ("123", "456")   # name and password it wants
    login_first: bool = True          # it asks for them before it says that it has no such path
    error: str | None = None          # instead of a picture, e.g. "wrong response on DESCRIBE"
    pictures: int | None = None       # after so many it falls silent (0: only the head of the MP4 comes)
    size: int = 0                     # extra bytes in every picture
    every: float = 0.005              # seconds between two pictures
    ctype: str = 'video/mp4; codecs="avc1.4D401F"'
    late_format: bool = False         # it does not say beforehand what its picture is like, only before the picture itself
    source: Callable[[], Iterator[bytes]] | None = None   # the pieces of a real MP4 instead
    viewers: int = field(default=0, init=False)   # who sees it right now
    seen: int = field(default=0, init=False)      # … and how many did so far

    def pieces(self) -> Iterator[bytes]:
        if self.source:
            yield from self.source()
            return
        yield head(*STOPGAP) if self.late_format else HEAD
        number, before = 0, part(G100[0]) + part(G100[1]) if self.late_format else b""
        while self.pictures is None or number < self.pictures:
            number += 1
            yield picture(number, self.size, before)


class FakeGo2rtc:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.cameras: dict[str, Camera] = {}   # "192.168.1.60:8554/ch2" -> what is there
        self.gone: set[str] = set()            # addresses („192.168.1.61“) at which nothing is at all
        self.streams: dict[str, str] = {}      # what the app told it: name -> address with login; in memory only
        self.told: list[tuple[str, str]] = []  # … all of it so far
        self.asked: list[tuple[str, str]] = [] # every request: method, path without what follows the „?“
        self.agents: set[str] = set()          # who asked
        self._server: _Server | None = None
        self._lock = threading.Lock()
        self.connections: set[socket.socket] = set()

    @property
    def path(self) -> Path:
        return self.folder / "api.sock"

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def viewers(self) -> int:
        with self._lock:
            return sum(camera.viewers for camera in self.cameras.values())

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)
        self.streams = {}
        self._server = _Server(str(self.path), _Handler)
        self._server.program = self
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def stop(self) -> None:
        """The program ends, and with it every connection to it."""
        server, self._server = self._server, None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        with contextlib.suppress(OSError):
            self.path.unlink()
        with self._lock:
            open_ones = list(self.connections)
        for connection in open_ones:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)

    def reach(self, source: str) -> tuple[Camera | None, str]:
        """The camera at this address – or why the program does not get its picture, in its words."""
        assert source.endswith(ONLY_THE_PICTURE), "it would fetch more than the picture"
        parts = urlsplit(source.removesuffix(ONLY_THE_PICTURE))
        place = f"{parts.hostname}:{parts.port or 554}"
        if parts.hostname in self.gone:
            return None, f"dial tcp {place}: connect: no route to host"
        here = {key.removeprefix(place): camera for key, camera in self.cameras.items() if key.startswith(place + "/")}
        if not here:
            return None, f"dial tcp {place}: connect: connection refused"
        camera = here.get(parts.path + ("?" + parts.query if parts.query else ""))
        asks, login = camera or next(iter(here.values())), (unquote(parts.username or ""), unquote(parts.password or ""))
        if asks.login and login != asks.login and (camera or asks.login_first):
            return None, "wrong user/pass" if any(login) else "user/pass not provided"
        if camera is None:
            return None, "wrong response on DESCRIBE"
        return (None, camera.error.format(place=place)) if camera.error else (camera, "")

    def watch(self, camera: Camera, by: int) -> None:
        with self._lock:
            camera.viewers += by
            camera.seen += max(by, 0)


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    program: FakeGo2rtc

    def handle_error(self, request, client_address):   # the app has left in the middle of an answer
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        with self.server.program._lock:
            self.server.program.connections.add(self.connection)

    def finish(self):
        with self.server.program._lock:
            self.server.program.connections.discard(self.connection)
        super().finish()

    def log_message(self, fmt, *args):
        pass

    def answer(self, status: int, text: str = "", ctype: str | None = "text/plain; charset=utf-8") -> None:
        body = text.encode()
        self.send_response(status)
        if ctype and body:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def ask(self) -> tuple[FakeGo2rtc, str, dict[str, str]]:
        program, parts = self.server.program, urlsplit(self.path)
        program.asked.append((self.command, parts.path))
        program.agents.add(self.headers.get("User-Agent") or "")
        return program, parts.path, {key: value[0] for key, value in parse_qs(parts.query).items()}

    def do_GET(self):
        program, path, query = self.ask()
        if path == "/api":
            self.answer(200, json.dumps({"config_path": "/opt/holitherm-kamera/go2rtc.yaml", "host": "localhost",
                                         "rtsp": {"listen": "", "default_query": "video&audio"}, "version": VERSION}) + "\n",
                        "application/json")
        elif path == "/api/stream.mp4" and query.get("src") in program.streams:
            assert query.get("video") == "h264" and "audio" not in query, query
            camera, problem = program.reach(program.streams[query["src"]])
            if camera is None:
                self.answer(500, f"streams: {problem}\n")
            else:
                self.live(program, camera)
        else:
            self.answer(404, "stream not found\n" if path == "/api/stream.mp4" else "404 page not found\n")

    def do_PATCH(self):
        program, path, query = self.ask()
        if path != "/api/streams" or not query["src"].startswith("rtsp://"):
            return self.answer(400, "streams: source not supported\n")
        program.streams[query["name"]] = query["src"]
        program.told.append((query["name"], query["src"]))
        self.answer(200)

    def do_DELETE(self):
        """The stream is gone – and yet the answer is an error: it is in no settings file."""
        program, _path, query = self.ask()
        program.streams.pop(query.get("src"), None)
        self.answer(400, "yaml: path not exist\n")

    def live(self, program: FakeGo2rtc, camera: Camera) -> None:
        self.send_response(200)
        self.send_header("Content-Type", 'video/mp4; codecs="avc1.640029"' if camera.late_format else camera.ctype)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.close_connection = True
        pieces = camera.pieces()
        program.watch(camera, 1)
        try:
            for piece in pieces:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                if self.left(camera.every):
                    return
            while not self.left(0.05):   # silent, but still connected
                pass
        except OSError:
            pass
        finally:
            pieces.close()
            program.watch(camera, -1)

    def left(self, wait: float) -> bool:
        """The app has hung up – looked at for so many seconds."""
        self.connection.settimeout(wait)
        try:
            return self.connection.recv(1) == b""
        except (TimeoutError, BlockingIOError):
            return False
        except OSError:
            return True
        finally:
            with contextlib.suppress(OSError):
                self.connection.settimeout(5)
