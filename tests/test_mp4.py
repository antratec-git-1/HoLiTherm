"""Tests for the head of a live picture (0.5.27): what the camera says only before its first picture gets into the head of the
MP4, which otherwise holds the camera program's stopgap – Safari shows no picture then. The heads are those of the real
program (tests/fake_go2rtc.py), the samples for the sizes come from cameras and from x264.
"""
from __future__ import annotations

import re
import struct
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from fake_go2rtc import G100, HEAD, KNOWN, STOPGAP, box, head, part, picture  # noqa: E402
from heizapp.mp4 import own_head, picture_size  # noqa: E402

BEFORE = part(G100[0]) + part(G100[1])


class HeadTest(unittest.TestCase):
    def test_a_camera_that_says_it_late(self):
        """The Aqara G100: the head is then the one the program itself writes for a camera that says it beforehand."""
        pictures = picture(1, 5000, BEFORE) + picture(2, 900)
        self.assertEqual(own_head(head(*STOPGAP) + pictures), (head(*G100) + pictures, "avc1.4D0033"))

    def test_piece_by_piece(self):
        """As it comes from the program: nothing for the browser before the head is right – and then at once."""
        whole = head(*STOPGAP) + picture(1, 5000, BEFORE)
        enough = whole.index(G100[1]) + len(G100[1])
        for cut in range(enough):
            self.assertIsNone(own_head(whole[:cut]), cut)
        for cut in (*range(enough + 5, enough + 40), len(whole)):
            self.assertEqual(own_head(whole[:cut]), (head(*G100) + whole[len(head(*STOPGAP)):cut], "avc1.4D0033"), cut)
        alone = head(*STOPGAP) + box(b"moof") + box(b"mdat", BEFORE)   # the picture itself comes in a box of its own
        for cut in range(len(alone)):
            self.assertIsNone(own_head(alone[:cut]), cut)
        self.assertEqual(own_head(alone)[1], "avc1.4D0033")

    def test_a_head_that_is_right(self):
        """Most cameras say it beforehand. Some of them say it again before the picture."""
        for before in (b"", part(KNOWN[0]) + part(KNOWN[1])):
            start = HEAD + picture(1, 50, before)
            self.assertEqual(own_head(start), (start, ""))
        start = HEAD + picture(1, 50, BEFORE)   # … and if that is something else, it counts: the picture is made that way
        self.assertEqual(own_head(start), (head(*G100) + picture(1, 50, BEFORE), "avc1.4D0033"))

    def test_other_parts_before_the_picture(self):
        """A mark (9), a remark (6), everything twice – and two rules for the picture instead of one."""
        mark, remark, second = part(b"\x09\x10"), part(b"\x06\x05\x01\x00\x80"), bytes.fromhex("28ee3c81")
        for before in (mark + BEFORE + remark, remark + part(G100[0]) + mark + part(G100[1]), BEFORE * 2):
            start = picture(1, 50, before)
            self.assertEqual(own_head(head(*STOPGAP) + start), (head(*G100) + start, "avc1.4D0033"))
        new, codec = own_head(head(*STOPGAP) + picture(1, 50, BEFORE + part(second)))
        listed = struct.pack("!H", len(G100[0])) + G100[0] + b"\2" + b"".join(struct.pack("!H", 4) + x for x in (G100[1], second))
        self.assertIn(b"avcC\x01\x4d\x00\x33\xff\xe1" + listed + box(b"pasp", struct.pack("!II", 1, 1)), new)
        self.assertEqual((codec, len(new) - len(head(*G100) + picture(1, 50, BEFORE + part(second)))), ("avc1.4D0033", 6))

    def test_nothing_to_go_by(self):
        """Then the head stays as it is: Chrome shows such a picture all the same."""
        for before in (b"", part(G100[0]), part(G100[1]), part(b"\x09\x10")):
            start = head(*STOPGAP) + picture(1, 50, before)
            self.assertEqual(own_head(start), (start, ""), before)

    def test_what_this_does_not_understand(self):
        """Never worse than without it: it passes on what came."""
        pictures = picture(1, 50, BEFORE)
        strange = head(*STOPGAP).replace(b"trak", b"trax")
        for start in (pictures, box(b"ftyp") + pictures, strange + pictures, b"\0\0\0\0mdat" + pictures,
                      b"\0\0\0\1moov" + bytes(8) + pictures, box(b"moov", b"\0\0\0\1") + pictures,
                      head(*STOPGAP) + picture(1, 50, part(b"\x67\x4d\x00") + part(G100[1])),
                      head(*STOPGAP) + picture(1, 50, part(b"\x67" + bytes(30)) + part(G100[1])),
                      head(*STOPGAP) + box(b"moof") + box(b"mdat", struct.pack("!I", 0) + BEFORE),
                      head(*STOPGAP) + box(b"moof") + box(b"mdat", struct.pack("!I", 1 << 30) + BEFORE),
                      head(*STOPGAP) + box(b"moof") + box(b"mdat")):
            self.assertEqual(own_head(start), (start, ""), start[:60])
        self.assertIsNone(own_head(b""))
        self.assertIsNone(own_head(head(*STOPGAP)))


def ue(value: int) -> str:
    """A number as an SPS writes it, in bits: the bigger, the more zeros before it."""
    bits = f"{value + 1:b}"
    return "0" * (len(bits) - 1) + bits


def se(value: int) -> str:
    return ue(2 * value - 1 if value > 0 else -2 * value)


def packed(profile: int, *bits: str) -> bytes:
    """An SPS. After two empty bytes it needs a 3, or a decoder would take what follows for a new part."""
    text = f"{profile:08b}{0:08b}{31:08b}" + "".join(bits) + "1"
    data = int(text + "0" * (-len(text) % 8), 2).to_bytes((len(text) + 7) // 8, "big")
    return b"\x67" + re.sub(rb"\0\0(?=[\0-\3])", b"\0\0\3", data)


class SizeTest(unittest.TestCase):
    def test_picture_size(self):
        for sps, size, what in (
                (G100[0].hex(), (1280, 720), "Aqara G100"),
                (STOPGAP[0].hex(), (128, 96), "stopgap"),
                ("67640028acd940780227e5c044000003000400000300503c60c658", (1920, 1080), "cut at the bottom"),
                ("6742c016d900a02ff97011000003000100000300140f162e48", (640, 360), "the simplest kind"),
                ("67640028acd94078044fde022000000300200000030283e2c5b2c0", (1920, 1080), "half pictures"),
                ("6764001fad84010c20086100430802184010c200843b50740932", (928, 576), "with tables"),
                ("6764001ead84010c20086100430802184010c200843b505017fcb37010101400000fa00001770210", (640, 360),
                 "with tables too"),
                ("674d4016eca058093d56022000000300200000030281e2c5b2c0", (702, 574), "cut at the side too"),
                ("677a001fbcd9405005bfbc0440000003004000000503c60c6580", (1280, 718), "finer colours (4:2:2)"),
                ("67f40016919b281405fdc5e022000003000200000300281e2c5b2c", (638, 358), "finest colours (4:4:4)"),
                ("67640016f3650280bfe7c05b2000000300200000030281e2c5b2c0", (640, 362), "no colours")):
            self.assertEqual(picture_size(bytes.fromhex(sps)), size, what)

    def test_rare_ways(self):
        """What no camera at hand does, but H.264 allows: another way to count pictures, and tables of their own."""
        rest = ue(1), "0", ue(39), ue(29), "1", "1", "0", "0"   # 40 × 30 blocks of 16
        far = packed(66, ue(0), ue(0), ue(1), "0", se(-(1 << 23)), se(3), ue(2), se(1), se(-1), *rest)
        self.assertIn(b"\0\0\3", far)
        self.assertEqual(picture_size(far), (640, 480))
        self.assertEqual(picture_size(packed(66, ue(0), ue(0), ue(2), *rest)), (640, 480))
        for profile, chroma, tables in ((100, ue(1), 8), (244, ue(3) + "0", 12)):
            for one in range(tables):   # this one is given in full: 16 numbers, the last ones 64
                given = ("1" + se(1) * (16 if one < 6 else 64) if n == one else "0" for n in range(tables))
                sps = packed(profile, ue(0), chroma, ue(0), ue(0), "0", "1", *given, ue(0), ue(0), ue(2), *rest)
                self.assertEqual(picture_size(sps), (640, 480), (profile, one))


if __name__ == "__main__":
    unittest.main()
