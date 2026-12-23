"""Der Kopf eines Livebilds (MP4 mit H.264): sagt dem Browser vorab, was für ein Bild kommt (ab 0.5.27).

Manche Kameras – die Aqara G100 zum Beispiel – sagen beim Verbinden nicht, wie groß ihr Bild und wie es gepackt ist. Das steht
erst direkt vor dem ersten Bild. Das Kamera-Programm (go2rtc) schreibt dann einen Lückenbüßer in den Kopf, ein Bild von
128 × 96: Chrome zeigt es damit verzerrt, Safari gar nicht. own_head() setzt in den Kopf, was vor dem ersten Bild steht.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator

# A MP4 consists of boxes: length, kind, content. Those that hold other boxes, and how much of something else comes before them
HOLDS = {b"moov": 0, b"trak": 0, b"mdia": 0, b"minf": 0, b"stbl": 0, b"stsd": 8, b"avc1": 78}
# … and a picture of parts, each with its length before it: what its decoder has to know first – and the picture itself
SPS, PPS, SLICES = 7, 8, range(1, 6)
WITH_CHROMA = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}   # profiles that say more about their colours


def own_head(data: bytes) -> tuple[bytes, str] | None:
    """data is how a live picture begins: the same with a head that fits the picture, and its codec for the browser („avc1.…“;
    empty: the head was right as it was, or cannot be put right). None: the first picture is not here far enough yet."""
    try:
        top = {}
        for kind, box, start, end in _boxes(data):
            top.setdefault(kind, (box, start, end))
        if b"mdat" not in top:
            return None
        sets = _sets(data, *top[b"mdat"][1:])
        if sets is None:
            return None
        begins, _start, ends = top[b"moov"]
        old = data[begins:ends]
        if not all(sets) or _with(old, {}) != old:   # nothing to go by, or a head this does not understand
            return data, ""
        first = sets[0][0]
        width, height = (number.to_bytes(2, "big") for number in picture_size(first))
        new = _with(old, {b"avcC": lambda _was: _config(*sets), b"avc1": lambda was: was[:24] + width + height + was[28:],
                          b"tkhd": lambda was: was[:-8] + width + b"\0\0" + height + b"\0\0"})
        return (data, "") if new == old else (data[:begins] + new + data[ends:], f"avc1.{first[1:4].hex().upper()}")
    except (IndexError, KeyError, OverflowError, ValueError):   # no MP4 as this knows it
        return data, ""


def _boxes(data: bytes) -> Iterator[tuple[bytes, int, int, int]]:
    """The boxes: kind, where it begins, where its content does, and its end – the last one may not be here completely."""
    at = 0
    while at + 8 <= len(data):
        size = int.from_bytes(data[at:at + 4], "big")
        if size < 8:
            raise ValueError("no box")
        yield data[at + 4:at + 8], at, at + 8, at + size
        at += size


def _with(data: bytes, new: dict[bytes, Callable[[bytes], bytes]]) -> bytes:
    """These boxes with new content for some of them, also deep inside, and lengths that fit again."""
    out = b""
    for kind, _box, start, end in _boxes(data):
        content = data[start:end]
        if kind in HOLDS:
            content = content[:HOLDS[kind]] + _with(content[HOLDS[kind]:], new)
        if kind in new:
            content = new[kind](content)
        out += (8 + len(content)).to_bytes(4, "big") + kind + content
    return out


def _config(sps: list[bytes], pps: list[bytes]) -> bytes:
    """What the head says about the picture, in the box „avcC“."""
    def listed(sets: list[bytes]) -> bytes:
        return b"".join(len(part).to_bytes(2, "big") + part for part in sets)
    return b"\x01" + sps[0][1:4] + bytes([0xFF, 0xE0 + len(sps)]) + listed(sps) + bytes([len(pps)]) + listed(pps)


def _sets(data: bytes, at: int, end: int) -> tuple[list[bytes], list[bytes]] | None:
    """What stands before the first picture for its decoder. None: not all of it is here yet."""
    found = {SPS: [], PPS: []}
    while at + 4 < end:
        if at + 4 >= len(data):
            return None
        size, kind = int.from_bytes(data[at:at + 4], "big"), data[at + 4] & 31
        at += 4
        if kind in SLICES or not 0 < size <= end - at:
            break
        if at + size > len(data):
            return None
        part = data[at:at + size]
        if kind in found and part not in found[kind]:
            found[kind].append(part)
        at += size
    return found[SPS], found[PPS]


class _Bits:
    def __init__(self, data: bytes):
        self.data, self.at = data.replace(b"\0\0\3", b"\0\0"), 0   # the 3 is only there so that nothing looks like a new part

    def bits(self, count: int) -> int:
        value = 0
        for _ in range(count):
            value = value << 1 | self.data[self.at >> 3] >> (7 - (self.at & 7)) & 1
            self.at += 1
        return value

    def number(self) -> int:
        """As many bits as there are zeros before the first one (Exp-Golomb)."""
        zeros = 0
        while not self.bits(1):
            zeros += 1
        return (1 << zeros) - 1 + self.bits(zeros)


def picture_size(sps: bytes) -> tuple[int, int]:
    """Width and height a picture is shown with (H.264, 7.3.2.1.1)."""
    read = _Bits(sps[1:])
    profile = read.bits(24) >> 16
    read.number()
    chroma = 1
    if profile in WITH_CHROMA:
        chroma = read.number()
        if chroma == 3:
            read.bits(1)
        read.number(), read.number(), read.bits(1)
        if read.bits(1):   # tables this does not need, only their length
            for index in range(12 if chroma == 3 else 8):
                last = following = 8
                for _ in range(read.bits(1) and (16 if index < 6 else 64)):
                    if following:
                        step = read.number()
                        following = (last + (step + 1 >> 1 if step & 1 else -(step >> 1))) % 256
                    last = following or last
    read.number()
    order = read.number()
    if order == 0:
        read.number()
    elif order == 1:
        read.bits(1), read.number(), read.number()
        for _ in range(read.number()):
            read.number()
    read.number(), read.bits(1)
    width, height, frames = 16 * (read.number() + 1), 16 * (read.number() + 1), read.bits(1)
    if not frames:   # two half pictures
        height *= 2
        read.bits(1)
    read.bits(1)
    if read.bits(1):   # what is cut off at the edges
        across, down = (2 if chroma in (1, 2) else 1), (2 if chroma == 1 else 1) * (2 - frames)
        width -= across * (read.number() + read.number())
        height -= down * (read.number() + read.number())
    if width <= 0 or height <= 0:
        raise ValueError("no picture")
    return width, height
