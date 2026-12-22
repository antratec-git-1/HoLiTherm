"""Tests for heizapp.websocket (0.5.20): the frames of RFC 6455, the greeting, long and split messages, pings, and how a
connection ends. The other side is played byte by byte; heizapp.websocket itself speaks to it over a real Unix socket.
"""
from __future__ import annotations

import base64
import hashlib
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_matter import frame  # noqa: E402
from heizapp import websocket  # noqa: E402
from heizapp.websocket import (BINARY, CLOSE, CONTINUATION, MAGIC, PING, PONG, TEXT, Client, WebSocketError,  # noqa: E402
                               decode, encode)


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("timed out")


class FrameTest(unittest.TestCase):
    def test_the_example_of_the_standard(self):
        masked = bytes.fromhex("818537fa213d7f9f4d5158")   # RFC 6455, 5.7: „Hello“ from a client
        self.assertEqual(encode(TEXT, b"Hello", bytes.fromhex("37fa213d")), masked)
        self.assertEqual(decode(bytearray(masked)), (True, TEXT, b"Hello"))
        self.assertEqual(decode(bytearray.fromhex("810548656c6c6f")), (True, TEXT, b"Hello"))   # from a server
        self.assertNotEqual(encode(TEXT, b"Hello"), encode(TEXT, b"Hello"))   # each with a key of its own

    def test_every_length(self):
        for size in (0, 1, 125, 126, 127, 65535, 65536, 70001):
            body = bytes(i * 7 % 256 for i in range(size))
            for data in (encode(BINARY, body), frame(BINARY, body)):
                buffer = bytearray(data + b"rest")
                self.assertEqual(decode(buffer), (True, BINARY, body), size)
                self.assertEqual(buffer, b"rest")

    def test_a_frame_that_is_still_arriving(self):
        for data in (encode(TEXT, b"x" * 300), frame(TEXT, b"x" * 70000)):
            for part in (0, 1, 2, 3, 5, 9, 12, len(data) - 1):
                buffer = bytearray(data[:part])
                self.assertIsNone(decode(buffer), part)
                self.assertEqual(len(buffer), part)   # nothing was taken out

    def test_what_is_refused(self):
        for data in (b"\xc1\x00", b"\x91\x00", b"\x81\x7f" + (websocket.MAX_MESSAGE + 1).to_bytes(8, "big")):
            with self.assertRaises(WebSocketError):   # an extension nobody asked for; larger than anything it says
                decode(bytearray(data))


class ClientTest(unittest.TestCase):
    """A Client and the other side of its connection."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="/tmp")).resolve()   # a socket's name may have about 100 characters
        self.addCleanup(shutil.rmtree, self.tmp)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.tmp / "ws.sock"))
        self.listener.listen(1)
        self.said: list[str] = []
        self.client = Client(str(self.tmp / "ws.sock"), "/ws", on_message=self.said.append)
        self.addCleanup(self.client.close)
        self.head, self.buffer, self.error = "", bytearray(), None

    def greet(self, answer=None):
        """The other side takes the connection, reads the greeting and answers it."""
        self.other, _ = self.listener.accept()
        self.addCleanup(self.other.close)
        self.other.settimeout(5)
        got = b""
        while b"\r\n\r\n" not in got:
            got += self.other.recv(4096)
        self.head = got.decode()
        key = next(line.split(": ")[1] for line in self.head.split("\r\n") if line.startswith("Sec-WebSocket-Key"))
        proof = base64.b64encode(hashlib.sha1((key + MAGIC).encode()).digest()).decode()
        text = ("HTTP/1.1 101 Switching Protocols\r\nupgrade: websocket\r\nConnection: Upgrade\r\nsec-websocket-accept: "
                "{proof}\r\n\r\n") if answer is None else answer
        self.other.sendall(text.replace("{proof}", proof).encode())

    def connect(self, more=b""):
        """Connected; loop() runs. more: what the other side sends right behind its greeting."""
        def other():
            self.greet()
            if more:
                self.other.sendall(more)
        side = threading.Thread(target=other)
        side.start()
        self.client.connect()
        side.join(5)

        def run():
            try:
                self.client.loop()
            except (WebSocketError, OSError) as exc:
                self.error = exc
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def heard(self):
        """The next frame from the client."""
        while (got := decode(self.buffer)) is None:
            part = self.other.recv(65536)
            if not part:
                return None
            self.buffer += part
        return got

    def ended(self):
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())
        return self.error

    def test_both_ways(self):
        self.connect(frame(TEXT, "Grüß dich".encode()))   # it speaks at once: nothing is lost
        self.assertTrue(self.head.startswith("GET /ws HTTP/1.1\r\nHost: localhost\r\n"), self.head)
        self.assertIn("\r\nSec-WebSocket-Version: 13\r\n", self.head)
        until(lambda: self.said == ["Grüß dich"])
        self.client.send("Wärmer, bitte – 21,5 °C")
        self.assertEqual(self.heard(), (True, TEXT, "Wärmer, bitte – 21,5 °C".encode()))
        self.other.sendall(frame(TEXT, b"x" * 300_000))
        until(lambda: len(self.said) == 2)
        self.assertEqual(self.said[1], "x" * 300_000)

    def test_a_message_in_pieces(self):
        """Large messages come in several frames – a ping may be in between, and a letter may be cut in two."""
        self.connect()
        body = "Türen".encode()
        for data in (frame(TEXT, body[:2], last=False), frame(PING, b"da?"), frame(CONTINUATION, body[2:3], last=False),
                     frame(CONTINUATION, body[3:]), frame(PONG, b""), frame(BINARY, b"\x00"), frame(TEXT, b"danach")):
            self.other.sendall(data)
        self.assertEqual(self.heard(), (True, PONG, b"da?"))
        until(lambda: self.said == ["Türen", "danach"])

    def test_who_does_not_speak_it(self):
        for answer in ("HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n",
                       "HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: something\r\n\r\n",
                       "HTTP/1.1 200 OK\r\nSec-WebSocket-Accept: {proof}\r\n\r\n",
                       "HTTP/1.1 101 Switching Protocols\r\n\r\n", "x" * (websocket.MAX_HEAD + 1)):
            client = Client(str(self.tmp / "ws.sock"), "/ws")
            side = threading.Thread(target=self.greet, args=(answer,))
            side.start()
            with self.assertRaises(WebSocketError) as caught:
                client.connect(timeout=2)
            self.assertEqual(str(caught.exception), "unerwartete Antwort vom Matter-Programm")
            client.close()
            side.join(5)

    def test_nobody_there(self):
        with self.assertRaises(WebSocketError) as caught:
            self.client.connect(timeout=0.2)   # the socket is there, but nobody answers
        self.assertEqual(str(caught.exception), "das Matter-Programm antwortet nicht")
        with self.assertRaises(FileNotFoundError):
            Client(str(self.tmp / "keins.sock")).connect()
        self.listener.close()   # the program ended without tidying up: its socket is still there
        client, start = Client(str(self.tmp / "ws.sock")), time.monotonic()
        with self.assertRaises(ConnectionRefusedError):
            client.connect()
        client.close()
        self.assertLess(time.monotonic() - start, 1)
        with self.assertRaises(WebSocketError):
            Client(str(self.tmp / "ws.sock")).send("x")   # not connected

    def test_how_it_ends(self):
        for last in (lambda: self.other.sendall(frame(CLOSE, b"\x03\xe8")), lambda: self.other.close()):
            self.client = Client(str(self.tmp / "ws.sock"), "/ws", on_message=self.said.append)
            self.error = None
            self.connect()
            last()
            self.assertEqual(str(self.ended()), "das Matter-Programm hat die Verbindung beendet")
            self.client.close()

    def test_we_end_it(self):
        self.connect()
        self.client.close()
        self.assertEqual(self.heard(), (True, CLOSE, b"\x03\xe8"))
        self.assertIsNone(self.heard())
        self.assertIsNone(self.ended())   # no error: it was meant
        self.client.close()   # once more: nothing happens
        with self.assertRaises(WebSocketError):
            self.client.send("zu spät")

    def test_it_asks_whether_the_other_side_is_still_there(self):
        self.client = Client(str(self.tmp / "ws.sock"), "/ws", on_message=self.said.append, keepalive=0.2)
        self.connect()
        self.assertEqual(self.heard(), (True, PING, b""))
        self.other.sendall(frame(PONG))
        self.assertEqual(self.heard(), (True, PING, b""))   # answered: it goes on, and asks again later
        self.assertEqual(str(self.ended()), "das Matter-Programm antwortet nicht mehr")

    def test_messages_that_make_no_sense(self):
        for data in (frame(CONTINUATION, b"x"), frame(TEXT, b"a", last=False) + frame(TEXT, b"b"), b"\xf1\x00"):
            self.client = Client(str(self.tmp / "ws.sock"), "/ws", on_message=self.said.append)
            self.error = None
            self.connect()
            self.other.sendall(data)
            self.assertEqual(str(self.ended()), "ungültige Nachricht vom Matter-Programm")
            self.client.close()
        self.assertEqual(self.said, [])

    def test_no_message_without_end(self):
        with mock.patch.object(websocket, "MAX_MESSAGE", 1000):
            self.connect()
            for _ in range(3):
                self.other.sendall(frame(CONTINUATION if _ else TEXT, b"x" * 400, last=False))
            self.assertEqual(str(self.ended()), "Nachricht zu groß")

    def test_a_message_the_app_cannot_handle(self):
        def broken(text):
            self.said.append(text)
            if text == "eins":
                raise KeyError("so etwas")
        self.client.on_message = broken
        self.connect()
        with self.assertLogs("heizapp", "ERROR") as said:
            self.other.sendall(frame(TEXT, b"eins") + frame(TEXT, b"zwei"))
            until(lambda: self.said == ["eins", "zwei"])   # the connection goes on
        self.assertIn("Fehler bei einer Nachricht", said.output[0])


if __name__ == "__main__":
    unittest.main()
