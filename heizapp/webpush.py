"""Meldungen aufs Handy verschlüsseln und abschicken (Web Push) – nur mit der Python-Standardbibliothek.

Eine Meldung geht vom Pi verschlüsselt an den Dienst des Handy-Herstellers (Apple, Google, Mozilla, Microsoft) und von dort
aufs Handy. Lesen kann sie nur das Handy: Der Dienst sieht, dass etwas kommt, aber nicht, was.
    encrypt()   RFC 8291 und RFC 8188 („aes128gcm“): P-256, HKDF-SHA-256, AES-128-GCM
    voucher()   RFC 8292 (VAPID): ein JWT, unterschrieben mit dem eigenen Schlüssel dieses HoLiTherm (ES256, die Zufallszahl
                nach RFC 6979)
    send()      abschicken; Answer.kind sagt, was daraus wurde
Verglichen mit den Beispielwerten der RFCs (tests/test_handy.py). Wer sich anmeldet und was verschickt wird: handy.py.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import re
import secrets
import ssl
import time
from typing import NamedTuple
from urllib.parse import urlsplit

RECORD = 4096           # the services take no more: head, text, padding and check sum together
HEAD = 16 + 4 + 1 + 65
PAD = 1024              # short messages are all equally long: the length tells nothing about the text
VOUCHER = 12 * 3600     # seconds a voucher holds; Apple: a day at most, and a new one not more than once an hour
KEEP = 24 * 3600        # seconds the service keeps a message while the phone is off
PATIENCE = 20.0         # seconds the service has to answer
# only these: a sign-up must never lead messages anywhere else
SERVICES = {r"(?:[a-z0-9-]+\.)*push\.apple\.com": "Apple", r"fcm\.googleapis\.com": "Google",
            r"(?:[a-z0-9-]+\.)*push\.services\.mozilla\.com": "Mozilla", r"(?:[a-z0-9-]+\.)*notify\.windows\.com": "Microsoft"}


def text64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def bytes64(text: str) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise ValueError("kein base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------------- the curve P-256
P = 2**256 - 2**224 + 2**192 + 2**96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
NOWHERE = (0, 1, 0)     # the point at infinity


def _double(p: tuple) -> tuple:   # points as (X, Y, Z) after Jacobi: x = X/Z², y = Y/Z³
    x, y, z = p
    if not z:
        return NOWHERE
    d, g = z * z % P, y * y % P
    b, a = x * g % P, 3 * (x - d) * (x + d) % P
    x3 = (a * a - 8 * b) % P
    return x3, (a * (4 * b - x3) - 8 * g * g) % P, ((y + z) ** 2 - g - d) % P


def _add(p: tuple, q: tuple) -> tuple:
    if not p[2]:
        return q
    if not q[2]:
        return p
    (x1, y1, z1), (x2, y2, z2) = p, q
    zz1, zz2 = z1 * z1 % P, z2 * z2 % P
    u1, u2 = x1 * zz2 % P, x2 * zz1 % P
    s1, s2 = y1 * z2 * zz2 % P, y2 * z1 * zz1 % P
    if u1 == u2:
        return _double(p) if s1 == s2 else NOWHERE
    h, r = (u2 - u1) % P, (s2 - s1) % P
    hh = h * h % P
    hhh, v = h * hh % P, u1 * hh % P
    x3 = (r * r - hhh - 2 * v) % P
    return x3, (r * (v - x3) - s1 * hhh) % P, h * z1 * z2 % P


def _times(k: int, point: tuple[int, int]) -> tuple[int, int]:
    """k · point, with equally many steps for every k (Montgomery's ladder)."""
    a, b = NOWHERE, (*point, 1)
    for i in range(255, -1, -1):
        if k >> i & 1:
            a, b = _add(a, b), _double(b)
        else:
            a, b = _double(a), _add(a, b)
    if not a[2]:
        raise ValueError("Punkt im Unendlichen")
    i = pow(a[2], -1, P)
    return a[0] * i * i % P, a[1] * i * i * i % P


def _point(raw: bytes) -> tuple[int, int]:
    """A public key (65 bytes, 0x04 first) – only if it lies on the curve."""
    if len(raw) != 65 or raw[0] != 4:
        raise ValueError("kein öffentlicher Schlüssel")
    x, y = int.from_bytes(raw[1:33], "big"), int.from_bytes(raw[33:], "big")
    if x >= P or y >= P or (y * y - (x * x - 3) * x - B) % P:
        raise ValueError("der Schlüssel liegt nicht auf der Kurve")
    return x, y


def new_key() -> bytes:
    return (secrets.randbelow(N - 1) + 1).to_bytes(32, "big")


def public(key: bytes) -> bytes:
    x, y = _times(int.from_bytes(key, "big"), G)
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def shared(key: bytes, other: bytes) -> bytes:   # ECDH
    return _times(int.from_bytes(key, "big"), _point(other))[0].to_bytes(32, "big")


def _nonces(key: bytes, digest: bytes):   # RFC 6979, 3.2: the number follows from key and text, so it never comes twice
    z = (int.from_bytes(digest, "big") % N).to_bytes(32, "big")
    k, v = bytes(32), b"\x01" * 32
    for step in (b"\0", b"\1"):
        k = hmac.digest(k, v + step + key + z, "sha256")
        v = hmac.digest(k, v, "sha256")
    while True:
        v = hmac.digest(k, v, "sha256")
        number = int.from_bytes(v, "big")
        if 0 < number < N:
            yield number
        k = hmac.digest(k, v + b"\0", "sha256")
        v = hmac.digest(k, v, "sha256")


def sign(key: bytes, text: bytes) -> bytes:   # ECDSA with SHA-256: r and s one after the other (64 bytes)
    digest = hashlib.sha256(text).digest()
    for k in _nonces(key, digest):
        r = _times(k, G)[0] % N
        s = pow(k, -1, N) * (int.from_bytes(digest, "big") + r * int.from_bytes(key, "big")) % N
        if r and s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")


# ---------------------------------------------------------------------- AES-128-GCM
def _tables() -> tuple[list[int], list[int]]:
    box, p, q = [0x63] * 256, 1, 1
    while True:
        p ^= p << 1 & 0xFF ^ (0x1B if p & 0x80 else 0)   # p · 3
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        q ^= 0x09 if q & 0x80 else 0                     # q / 3, so q = 1/p all the time
        x = q | q << 8
        box[p] = (x ^ x >> 7 ^ x >> 6 ^ x >> 5 ^ x >> 4) & 0xFF ^ 0x63
        if p == 1:
            return box, [x << 1 & 0xFF ^ (0x1B if x & 0x80 else 0) for x in range(256)]


BOX, TWICE = _tables()
ROWS = (0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11)


def _rounds(key: bytes) -> list[bytes]:
    w, rcon = [key[i:i + 4] for i in range(0, 16, 4)], 1
    for i in range(4, 44):
        t = w[-1]
        if i % 4 == 0:
            t = bytes([BOX[t[1]] ^ rcon, BOX[t[2]], BOX[t[3]], BOX[t[0]]])
            rcon = TWICE[rcon]
        w.append(bytes(a ^ b for a, b in zip(w[i - 4], t)))
    return [b"".join(w[i:i + 4]) for i in range(0, 44, 4)]


def _block(rounds: list[bytes], block: bytes) -> bytes:
    s = [x ^ k for x, k in zip(block, rounds[0])]
    for n in range(1, 11):
        s = [BOX[s[i]] for i in ROWS]
        if n < 10:
            t = []
            for i in range(0, 16, 4):
                a, b, c, d = s[i:i + 4]
                x = a ^ b ^ c ^ d
                t += a ^ x ^ TWICE[a ^ b], b ^ x ^ TWICE[b ^ c], c ^ x ^ TWICE[c ^ d], d ^ x ^ TWICE[d ^ a]
            s = t
        s = [x ^ k for x, k in zip(s, rounds[n])]
    return bytes(s)


def _ghash(h: int, data: bytes) -> int:
    y = 0
    for i in range(0, len(data), 16):
        y ^= int.from_bytes(data[i:i + 16], "big")
        z, v = 0, h
        for bit in range(127, -1, -1):
            if y >> bit & 1:
                z ^= v
            v = v >> 1 ^ (0xE1 << 120 if v & 1 else 0)
        y = z
    return y


def aes_gcm(key: bytes, nonce: bytes, text: bytes, more: bytes = b"") -> bytes:
    """text encrypted, with the check sum (16 bytes) behind it – that covers more as well."""
    if len(key) != 16 or len(nonce) != 12:
        raise ValueError("Schlüssel 16 Bytes, Nonce 12 Bytes")

    def full(raw: bytes) -> bytes:
        return raw + bytes(-len(raw) % 16)

    rounds = _rounds(key)
    stream = b"".join(_block(rounds, nonce + n.to_bytes(4, "big")) for n in range(1, 2 + -(-len(text) // 16)))
    closed = bytes(a ^ b for a, b in zip(text, stream[16:]))
    y = _ghash(int.from_bytes(_block(rounds, bytes(16)), "big"),
               full(more) + full(closed) + (len(more) * 8).to_bytes(8, "big") + (len(closed) * 8).to_bytes(8, "big"))
    return closed + (y ^ int.from_bytes(stream[:16], "big")).to_bytes(16, "big")


# ---------------------------------------------------------------------- Web Push
def _hkdf(salt: bytes, secret: bytes, info: bytes, size: int) -> bytes:   # 32 bytes at most: one round is enough
    return hmac.digest(hmac.digest(salt, secret, "sha256"), info + b"\x01", "sha256")[:size]


def encrypt(text: bytes, p256dh: bytes, auth: bytes, *, once: bytes | None = None, salt: bytes | None = None,
            pad: int = PAD) -> bytes:
    """What a message for a phone looks like on its way: p256dh is the phone's public key, auth its secret. once (a key) and
    salt are new for every message – given only to compare with the example of the RFC."""
    room = RECORD - HEAD - 16 - 1
    if len(auth) != 16:
        raise ValueError("das Geheimnis hat 16 Bytes")
    if len(text) > room:
        raise ValueError(f"die Meldung ist zu lang ({len(text)} Bytes, höchstens {room})")
    once, salt = once or new_key(), salt or secrets.token_bytes(16)
    mine = public(once)
    secret = _hkdf(auth, shared(once, p256dh), b"WebPush: info\0" + p256dh + mine, 32)
    key = _hkdf(salt, secret, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(salt, secret, b"Content-Encoding: nonce\0", 12)
    empty = max(0, min(pad, room) - len(text))
    return salt + RECORD.to_bytes(4, "big") + bytes([len(mine)]) + mine + aes_gcm(key, nonce, text + b"\x02" + bytes(empty))


_vouchers: dict[tuple, tuple[float, str]] = {}


def voucher(service: str, sender: str, key: bytes, now: float | None = None) -> str:
    """The „Authorization“ line: who sends (sender: an https address) and with which key – a phone only takes messages signed
    with the key it signed up for. One line serves for hours."""
    now = time.time() if now is None else now
    who = (service, sender, hashlib.sha256(key).digest())
    until, line = _vouchers.get(who, (0.0, ""))
    if until - VOUCHER < now < until:   # and not from a clock that was wrong
        return line

    def part(data: dict) -> str:
        return text64(json.dumps(data, separators=(",", ":")).encode())

    text = part({"typ": "JWT", "alg": "ES256"}) + "." + part({"aud": service, "exp": int(now) + VOUCHER, "sub": sender})
    line = f"vapid t={text}.{text64(sign(key, text.encode()))}, k={text64(public(key))}"
    _vouchers[who] = (now + VOUCHER - 3600, line)
    return line


class Answer(NamedTuple):
    kind: str     # "ok", "gone" (this sign-up is over), "later" (try again), "refused" (this message never gets through)
    status: int   # 0: no connection
    why: str


def check(endpoint: str, p256dh: str, auth: str) -> tuple[bytes, bytes]:
    """The three things a phone tells – ValueError if they do not belong to one of the known services or are not right."""
    where = urlsplit(endpoint) if isinstance(endpoint, str) and len(endpoint) <= 1500 else None
    if (not where or where.scheme != "https" or where.username or where.port not in (None, 443)
            or not service_name(endpoint) or re.search(r"[^\x21-\x7e]", endpoint)):
        raise ValueError("unbekannter Dienst")
    key, secret = bytes64(p256dh), bytes64(auth)
    _point(key)
    if len(secret) != 16:
        raise ValueError("das Geheimnis hat 16 Bytes")
    return key, secret


def service_name(endpoint: str) -> str | None:
    host = urlsplit(endpoint).hostname or ""
    return next((name for pattern, name in SERVICES.items() if re.fullmatch(pattern, host)), None)


def send(sub: dict, message: dict, key: bytes, sender: str, connect=None) -> Answer:
    """Send a message to a phone. sub: its sign-up (endpoint, p256dh, auth); connect: for the tests."""
    p256dh, auth = check(**sub)
    where = urlsplit(sub["endpoint"])
    body = encrypt(json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode(), p256dh, auth)
    try:
        c = (connect or http.client.HTTPSConnection)(where.hostname, timeout=PATIENCE, context=ssl.create_default_context())
        try:
            c.request("POST", where.path + (f"?{where.query}" if where.query else ""), body, {
                "TTL": str(KEEP), "Urgency": "high", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                "Authorization": voucher(f"https://{where.hostname}", sender, key)})
            res = c.getresponse()
            text, status = res.read(2000), res.status
        finally:
            c.close()
    except (OSError, http.client.HTTPException) as exc:
        return Answer("later", 0, f"{type(exc).__name__}: {exc}")
    if 200 <= status < 300:
        return Answer("ok", status, "")
    try:
        why = str(json.loads(text)["reason"])   # Apple
    except (ValueError, KeyError, TypeError):
        why = " ".join(text.decode("utf-8", "replace").split())
    # 401 and 403 may pass: a Pi that has just started may still have the wrong time
    kind = "gone" if status in (404, 410) else "refused" if status in (400, 413) else "later"
    return Answer(kind, status, why[:200])
