"""Ein QR-Code als Bild (SVG) für eine kurze Adresse – nur mit der Python-Standardbibliothek.

Nach ISO/IEC 18004: Bytes, Fehlerkorrektur M (etwa ein Siebtel darf unlesbar sein), Größe 1 bis 6, also bis 106 Zeichen. Das
reicht für „http://holitherm.local/handy/…“ (handy.py). Die Tests lesen das Bild wieder zurück (tests/test_handy.py).
"""
from __future__ import annotations

SIZES = {1: (16, 10, 1), 2: (28, 16, 1), 3: (44, 26, 1), 4: (32, 18, 2), 5: (43, 24, 2), 6: (27, 16, 4)}   # data and check
#          bytes of a block, and how many blocks – all of a size are equally long
MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
         lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3, lambda r, c: (r * c % 2 + r * c % 3) % 2,
         lambda r, c: ((r + c) % 2 + r * c % 3) % 2)   # 0: this square is turned over
QUIET = 4               # squares of white around it


def _field() -> tuple[list[int], list[int]]:   # the numbers 0–255 with the polynomial 0x11D
    power, log, x = [], [0] * 256, 1
    for i in range(255):
        power.append(x)
        log[x] = i
        x = x << 1 ^ (0x11D if x & 0x80 else 0)
    return power * 2, log


POWER, LOG = _field()


def _check_bytes(data: bytes, count: int) -> bytes:   # Reed-Solomon
    factors = [1]
    for i in range(count):   # (x - 2^0)(x - 2^1)…
        factors = [a ^ (POWER[LOG[b] + i] if b else 0) for a, b in zip([*factors, 0], [0, *factors])]
    rest = [*data, *bytes(count)]
    for i in range(len(data)):
        if rest[i]:
            for k, f in enumerate(factors):
                rest[i + k] ^= POWER[LOG[rest[i]] + LOG[f]] if k else 0
    return bytes(rest[len(data):])


def _bits(raw: bytes, version: int) -> str:
    size, check, blocks = SIZES[version]
    text = f"0100{len(raw):08b}" + "".join(f"{b:08b}" for b in raw)   # 0100: bytes
    text += "0" * min(4, size * blocks * 8 - len(text))
    text += "0" * (-len(text) % 8)
    data = int(text, 2).to_bytes(len(text) // 8, "big")
    data = (data + b"\xec\x11" * size * blocks)[:size * blocks]
    parts = [data[i * size:(i + 1) * size] for i in range(blocks)]
    sums = [_check_bytes(p, check) for p in parts]
    return "".join(f"{b:08b}" for group in (parts, sums) for column in zip(*group) for b in column)   # the blocks take turns


def _frame(size: int) -> list[list[bool | None]]:
    """What is the same in every code of that size; None: here comes the text. The squares for the format are False still."""
    m: list[list[bool | None]] = [[None] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):   # the three big corners, with white around them
        for r in range(max(top - 1, 0), min(top + 8, size)):
            for c in range(max(left - 1, 0), min(left + 8, size)):
                far = max(abs(r - top - 3), abs(c - left - 3))
                m[r][c] = far in (0, 1, 3)
    if size > 21:   # … and a small one
        for r in range(size - 9, size - 4):
            for c in range(size - 9, size - 4):
                m[r][c] = max(abs(r - size + 7), abs(c - size + 7)) != 1
    for i in range(8, size - 8):
        m[6][i] = m[i][6] = i % 2 == 0
    for i in range(9):   # the format, twice
        for r, c in ((i, 8), (8, i), (size - 1 - i, 8), (8, size - 1 - i)):
            if m[r][c] is None and (i < 8 or r < 9 and c < 9):
                m[r][c] = False
    m[size - 8][8] = True
    return m


def _write_format(m: list[list[bool]], mask: int) -> None:   # level M is 00
    size, rest = len(m), mask << 10
    for i in range(4, -1, -1):
        rest ^= 0x537 << i if rest >> i + 10 & 1 else 0
    bits = (mask << 10 | rest) ^ 0x5412
    first = [(i, 8) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(8, i) for i in (7, 5, 4, 3, 2, 1, 0)]
    second = [(8, size - 1 - i) for i in range(8)] + [(size - 7 + i, 8) for i in range(7)]
    for i in range(15):
        for r, c in (first[i], second[i]):
            m[r][c] = bool(bits >> i & 1)


def _unrest(m: list[list[bool]]) -> int:   # how hard it is to read: the code takes the mask with the least of it
    size, lines, sum_ = len(m), m + [list(x) for x in zip(*m)], 0
    for line in lines:
        text = "".join("1" if x else "0" for x in line)
        for char in "01":
            sum_ += sum(len(run) - 2 for run in text.split("0" if char == "1" else "1") if len(run) >= 5)
        sum_ += 40 * sum(text.startswith(x, i) for i in range(size - 10) for x in ("10111010000", "00001011101"))
    sum_ += 3 * sum(m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1] for r in range(size - 1) for c in range(size - 1))
    dark = sum(map(sum, m))
    return sum_ + 10 * (abs(dark * 20 - size * size * 10) // (size * size))


def matrix(text: str) -> list[list[bool]]:
    """The squares, row by row, True: dark. ValueError if the text is too long."""
    raw = text.encode("ascii")
    version = next((v for v, (data, _, blocks) in SIZES.items() if len(raw) <= data * blocks - 2), None)
    if version is None:
        raise ValueError("zu lang für diesen QR-Code")
    size = 17 + 4 * version
    frame, bits = _frame(size), _bits(raw, version)
    path, up = [], True   # two columns at a time, from the right, up and down
    for right in (*range(size - 1, 6, -2), 5, 3, 1):
        rows = range(size - 1, -1, -1) if up else range(size)
        path += [(r, c) for r in rows for c in (right, right - 1) if frame[r][c] is None]
        up = not up
    best = None
    for number, mask in enumerate(MASKS):
        m = [[bool(x) for x in row] for row in frame]
        for i, (r, c) in enumerate(path):
            m[r][c] = (i < len(bits) and bits[i] == "1") != (mask(r, c) == 0)
        _write_format(m, number)
        unrest = _unrest(m)
        if best is None or unrest < best[0]:
            best = (unrest, m)
    return best[1]


def svg(text: str) -> str:
    m = matrix(text)
    size, parts = len(m) + 2 * QUIET, []
    for r, row in enumerate(m):
        c = 0
        while c < len(row):
            start = c
            while c < len(row) and row[c]:
                c += 1
            if c > start:
                parts.append(f"M{start + QUIET} {r + QUIET}h{c - start}v1h-{c - start}z")
            c += 1
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<path fill="#fff" d="M0 0h{size}v{size}H0z"/><path d="{"".join(parts)}"/></svg>')
