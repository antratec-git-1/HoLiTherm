"""A Zigbee stick on a pseudo terminal, for the tests of „Stick-Firmware aufspielen“ (install.py --zigbee, firmware)
and of „Als Thread-Stick einrichten“ (thread).

FakeStick plays a SONOFF Dongle Plus MG24 with its faces on the serial line, as Silicon Labs describes them:
EmberZNet, which speaks ASH (UG101) and answers two EZSP commands (UG100: version, launchStandaloneBootloader) – and the
Gecko bootloader with its menu (1. upload gbl, 2. run, 3. ebl info) and XMODEM-CRC. From 0.5.8 also OpenThread's radio
firmware (RCP), which speaks Spinel in HDLC-lite frames (as OpenThread's spinel.h and hdlc.cpp describe them): it
answers PROP_VALUE_GET NCP_VERSION and RESET – into its bootloader if spinel_boot. It is written apart from install.py's
own code; only the CRC of ASH and XMODEM comes from Python's binascii there as here. Nothing real is reached – how a
real stick times its answers, and whether it takes SONOFF's real file, is not checked by this.

    stick = FakeStick(firmware="7.4.5.0")      # EmberZNet 7.4.5, EZSP 13
    stick.images[data] = ("9.1.1.0", 18)       # a file its bootloader takes, and what runs after it
    stick.images[other] = ("2.4.4.0", None)    # … None: a Thread firmware (OpenThread RCP 2.4.4), speaking Spinel
    stick.path                                 # the serial port to open (/dev/ttys… or /dev/pts/…)
"""
from __future__ import annotations

import binascii
import os
import select
import threading
import time
import tty

MENU = b"\r\nGecko Bootloader v2.04.02\r\n1. upload gbl\r\n2. run\r\n3. ebl info\r\nBL > "
STACK_TYPE = 2   # EZSP's stack type of EmberZNet
THREAD_BUILD = "_GitHub-91fa1f455; EFR32; Mar 14 2023 16:03:40"   # how Silicon Labs' RCP goes on after its version


def fcs16(data: bytes) -> int:
    """HDLC-lite's frame check (RFC 1662, appendix C): reflected CRC-CCITT from 0xFFFF, complemented."""
    crc = 0xFFFF
    for byte in data:
        for bit in range(8):
            if (crc ^ byte >> bit) & 1:
                crc = (crc >> 1) ^ 0x8408
            else:
                crc >>= 1
    return crc ^ 0xFFFF


def hdlc(data: bytes) -> bytes:
    """A Spinel frame on the line: flag, data, FCS (low byte first), with 0x7E, 0x7D, 0x11, 0x13 and 0xF8 escaped."""
    raw, out = data + fcs16(data).to_bytes(2, "little"), bytearray(b"\x7e")
    for byte in raw:
        out += bytes((0x7D, byte ^ 0x20)) if byte in (0x7E, 0x7D, 0x11, 0x13, 0xF8) else bytes((byte,))
    return bytes(out) + b"\x7e"


def crc(data: bytes) -> bytes:
    return binascii.crc_hqx(data, 0xFFFF).to_bytes(2, "big")


def randomized(data: bytes) -> bytes:
    """XOR with ASH's pseudo-random sequence (UG101: starts at 0x42; shifted right, with 0xB8 when bit 0 was set)."""
    out, value = bytearray(), 0x42
    for byte in data:
        out.append(byte ^ value)
        value = (value >> 1) ^ 0xB8 if value & 1 else value >> 1
    return bytes(out)


def on_the_line(raw: bytes) -> bytes:
    """Control byte and data with their CRC, reserved bytes escaped, and the flag."""
    raw += crc(raw)
    out = bytearray()
    for byte in raw:
        out += bytes((0x7D, byte ^ 0x20)) if byte in (0x7E, 0x7D, 0x11, 0x13, 0x18, 0x1A) else bytes((byte,))
    return bytes(out) + b"\x7e"


def stack_number(version: str) -> int:
    """"7.4.5.0" -> 0x7450, as EZSP's version answer carries it."""
    parts = [int(part) for part in version.split(".")] + [0, 0, 0, 0]
    return parts[0] << 12 | parts[1] << 8 | parts[2] << 4 | parts[3]


class FakeStick:
    def __init__(self, firmware: str = "7.4.5.0", protocol: int = 13):
        self.master, self._slave = os.openpty()
        tty.setraw(self._slave)   # no echo, no line editing (install.py sets the same)
        self.path = os.ttyname(self._slave)
        self.firmware, self.protocol = firmware, protocol   # protocol None: a Thread firmware (Spinel)
        self.images: dict[bytes, tuple[str, int | None]] = {}   # a file the bootloader takes -> (firmware, EZSP) after it
        self.mode = "app"          # "app": the firmware runs (EmberZNet or Thread) – "boot": the bootloader waits
        self.spinel_boot = True    # a Thread firmware goes into its bootloader on RESET „bootloader“ (else it restarts)
        self.app_ok = True         # there is a firmware to run (not after an upload that broke off)
        self.silent = False        # answers nothing at all
        self.boot_silent = False   # the bootloader shows no menu
        self.refuse = False        # launchStandaloneBootloader answers with an error
        self.nak: set[int] = set()       # blocks answered once with NAK
        self.cancel_at: int | None = None   # the bootloader breaks off at this block …
        self.cancels = 1 << 30             # … this many times
        self.wrong_chip = False    # the bootloader refuses the file at its first block – nothing is written
        self.block_delay = 0.0     # seconds for writing a block (the demo: to see the progress)
        self.said: list[str] = []  # what it did: rst, version, launch, menu, upload, complete, aborted, run
        self.uploads: list[bytes] = []   # what came by XMODEM, per upload
        self._stop = threading.Event()
        self._frame, self._escaped = bytearray(), False
        self._ours = self._theirs = 0
        self._version_said = False
        self._receiving = False    # XMODEM under way
        self._packet = bytearray()
        self._block = 1            # the block expected next (counted from 1, not wrapped)
        self._received = bytearray()
        self._ask_at: float | None = None   # when to send the next „C“
        self._next: tuple[str, int] | None = None   # what runs after „2“
        self._thread = threading.Thread(target=self._serve, name="fake-stick", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2)
        for fd in (self.master, self._slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def said_once(self) -> list[str]:
        """self.said with the menu once where it came several times in a row (a new line shows it once per character)."""
        return [word for n, word in enumerate(self.said) if not (word == "menu" and n and self.said[n - 1] == "menu")]

    # ------------------------------------------------------------------ the line
    def _serve(self) -> None:
        while not self._stop.is_set():
            if select.select([self.master], [], [], 0.02)[0]:
                try:
                    data = os.read(self.master, 4096)
                except OSError:
                    data = b""
                if not self.silent:
                    for byte in data:
                        if self.mode == "app" and self.protocol is None:
                            self._spinel_byte(byte)
                        elif self.mode == "app":
                            self._app_byte(byte)
                        else:
                            self._boot_byte(byte)
            if self._receiving and self._ask_at is not None and time.monotonic() >= self._ask_at:
                self._write(b"C")
                self._ask_at = time.monotonic() + 0.3

    def _write(self, data: bytes) -> None:
        os.write(self.master, data)

    # ------------------------------------------------------------------ EmberZNet: ASH and EZSP
    def _app_byte(self, byte: int) -> None:
        if byte in (0x11, 0x13):
            return
        if byte == 0x1A:   # cancel
            self._frame.clear()
            self._escaped = False
        elif byte == 0x7E:
            raw = bytes(self._frame)
            self._frame.clear()
            self._escaped = False
            if len(raw) >= 3 and crc(raw[:-2]) == raw[-2:]:
                self._ash(raw[:-2])
        elif byte == 0x7D:
            self._escaped = True
        else:
            self._frame.append(byte ^ 0x20 if self._escaped else byte)
            self._escaped = False

    def _ash(self, frame: bytes) -> None:
        control = frame[0]
        if control == 0xC0:   # RST: starts anew, answers RSTACK (version 2, reset by software)
            self.said.append("rst")
            self._ours = self._theirs = 0
            self._version_said = False
            self._write(on_the_line(b"\xc1\x02\x0b"))
        elif control & 0x80 == 0:   # DATA
            if control >> 4 & 7 != self._theirs:   # one it answered already (the ACK got lost): acknowledged again
                self._write(on_the_line(bytes((0x80 | self._theirs,))))
                return
            self._theirs = (self._theirs + 1) % 8
            self._ezsp(randomized(frame[1:]))
        # ACK and NAK from the Pi: nothing to do

    def _answer(self, data: bytes) -> None:
        self._write(on_the_line(bytes((self._ours << 4 | self._theirs,)) + randomized(data)))
        self._ours = (self._ours + 1) % 8

    def _ezsp(self, data: bytes) -> None:
        stack = stack_number(self.firmware).to_bytes(2, "little")
        if not self._version_said:   # the first command after a reset: version, in the old frame format
            if len(data) == 4 and data[1] == 0x00 and data[2] == 0x00:
                self.said.append("version")
                self._version_said = True
                self._answer(bytes((data[0], 0x80, 0x00, self.protocol, STACK_TYPE)) + stack)
            return   # anything else is not answered: the Pi has to say version first
        if self.protocol >= 8 and (len(data) < 5 or data[2] != 0x01):   # from EZSP 8 on only the new format
            return
        seq, frame_id = data[0], int.from_bytes(data[3:5], "little") if self.protocol >= 8 else data[2]
        params = data[5:] if self.protocol >= 8 else data[3:]
        head = bytes((seq, 0x80, 0x01)) + frame_id.to_bytes(2, "little") if self.protocol >= 8 else bytes((seq, 0x80, frame_id))
        if frame_id == 0x0000:
            self.said.append("version")
            self._answer(head + bytes((self.protocol, STACK_TYPE)) + stack)
        elif frame_id == 0x008F:
            self.said.append("launch")
            ok = not self.refuse and params == b"\x01"
            self._answer(head + (0 if ok else 0x70).to_bytes(4 if self.protocol >= 14 else 1, "little"))
            if ok:
                time.sleep(0.05)   # it starts anew as its bootloader
                self.mode = "boot"
                self._frame.clear()

    # ------------------------------------------------------------------ a Thread firmware: Spinel
    def _spinel_byte(self, byte: int) -> None:
        if byte == 0x7E:
            raw = bytes(self._frame)
            self._frame.clear()
            self._escaped = False
            if len(raw) >= 3 and fcs16(raw[:-2]) == int.from_bytes(raw[-2:], "little"):
                self._spinel(raw[:-2])
        elif byte == 0x7D:
            self._escaped = True
        else:
            self._frame.append(byte ^ 0x20 if self._escaped else byte)
            self._escaped = False

    def _spinel(self, frame: bytes) -> None:
        if len(frame) < 2 or frame[0] & 0xC0 != 0x80:   # not Spinel's header
            return
        header, command = frame[0], frame[1]
        if command == 0x02 and frame[2:3] == b"\x02":   # PROP_VALUE_GET NCP_VERSION -> PROP_VALUE_IS, same header
            self.said.append("spinel-version")
            self._write(hdlc(bytes((header, 0x06, 0x02)) + f"SL-OPENTHREAD/{self.firmware}{THREAD_BUILD}".encode()
                             + b"\0"))
        elif command == 0x02:   # another property: LAST_STATUS PROP_NOT_FOUND
            self._write(hdlc(bytes((header, 0x06, 0x00, 13))))
        elif command == 0x01:   # RESET – its kind: 1 platform, 2 stack, 3 bootloader
            kind = frame[2] if len(frame) > 2 else 2
            self.said.append("spinel-reset")
            if kind == 3 and self.spinel_boot:
                time.sleep(0.05)   # it starts anew as its bootloader
                self.mode = "boot"
                self._frame.clear()
            else:
                self._reset_notice()

    def _reset_notice(self) -> None:
        """What a Thread firmware says by itself when it starts: LAST_STATUS RESET_POWER_ON, transaction 0."""
        self._write(hdlc(b"\x80\x06\x00\x70"))

    # ------------------------------------------------------------------ the bootloader
    def _boot_byte(self, byte: int) -> None:
        if self._receiving:
            self._packet.append(byte)
            self._take_packets()
            return
        if self.boot_silent:
            return
        if byte in (0x0D, 0x0A, ord("3")):
            self.said.append("menu")
            self._write(MENU)
        elif byte == ord("1"):
            self.said.append("upload")
            self._write(b"\r\nbegin upload\r\n")
            self._receiving, self._block, self._received = True, 1, bytearray()
            self._packet.clear()
            self._ask_at = time.monotonic()
        elif byte == ord("2"):
            self.said.append("run")
            if self.app_ok:
                if self._next:
                    self.firmware, self.protocol = self._next
                    self._next = None
                self.mode = "app"
                self._frame.clear()
                self._escaped = False
                self._ours = self._theirs = 0
                self._version_said = False
                if self.protocol is None:
                    self._reset_notice()

    def _take_packets(self) -> None:
        while self._receiving and self._packet:
            if self._packet[0] == 0x04:   # EOT: the file is complete
                del self._packet[0]
                self._write(b"\x06")
                self._receiving = False
                self._check_upload()
                return
            if self._packet[0] != 0x01:   # noise before a block
                del self._packet[0]
                continue
            if len(self._packet) < 133:
                return
            packet = bytes(self._packet[:133])
            del self._packet[:133]
            self._ask_at = None
            number, block = packet[1], packet[3:131]
            if packet[2] != 0xFF - number or binascii.crc_hqx(block, 0).to_bytes(2, "big") != packet[131:]:
                self._write(b"\x15")
                continue
            if number == (self._block - 1) & 0xFF and self._block > 1:   # the last one again: taken once
                self._write(b"\x06")
                continue
            if number != self._block & 0xFF:
                self._abort()
                return
            if self.wrong_chip:   # the file's header says it is not for this stick: the firmware stays as it is
                self._abort()
                return
            if self._block in self.nak:
                self.nak.discard(self._block)
                self._write(b"\x15")
                continue
            if self.cancel_at is not None and self._block >= self.cancel_at and self.cancels > 0:
                self.cancels -= 1
                self.app_ok = False
                self._abort()
                return
            self.app_ok = False   # the old firmware is being overwritten
            if self.block_delay:
                time.sleep(self.block_delay)
            self._received += block
            self._block += 1
            self._write(b"\x06")

    def _abort(self) -> None:
        self._receiving, self._ask_at = False, None
        self.uploads.append(bytes(self._received))
        self.said.append("aborted")
        self._write(b"\x18\x18\r\nSerial upload aborted\r\nerror 0x22\r\n" + MENU)

    def _check_upload(self) -> None:
        data = bytes(self._received)
        self.uploads.append(data)
        for image, after in self.images.items():
            rest = data[len(image):]
            if data.startswith(image) and len(rest) < 128 and rest == b"\xff" * len(rest):
                self.said.append("complete")
                self.app_ok, self._next = True, after
                self._write(b"\r\nSerial upload complete\r\n" + MENU)
                return
        self.said.append("aborted")   # not a file for this stick: its bootloader refuses it
        self.app_ok = False
        self._write(b"\r\nSerial upload aborted\r\nGBL error 0x1d\r\n" + MENU)
