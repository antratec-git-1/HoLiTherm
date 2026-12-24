"""Kameras: das Livebild einer Kamera im Heimnetz („+ Gerät hinzufügen“ › Kamera, ab 0.5.25).

Die Kamera muss ihr Bild im Heimnetz herausgeben („RTSP“) – bei der Aqara G100 schaltet man das in der Aqara-App ein
und findet dort auch IP, Name und Passwort. Mehr braucht es nicht: Wo hinter der IP das Bild ist, probiert die App ab
0.5.26 selbst aus (USUAL_PATHS); wer will, gibt die ganze Adresse ein (rtsp://…). Geholt wird das Bild vom
Kamera-Programm (go2rtc), das install.py auf Wunsch einrichtet: ein eigener Dienst, der nur Geräte im Heimnetz erreicht
und nur mit dieser App spricht, über einen Socket – eine Datei auf dem Pi. Die App nennt ihm die Adresse einer Kamera
erst, wenn jemand ihr Bild ansehen will, und reicht das Bild an den Browser weiter. Gespeichert wird nichts, Ton wird
gar nicht erst geholt; sieht niemand zu, ist auch niemand mit der Kamera verbunden. Nach fünf Minuten ist Schluss – wer
weitersehen will, tippt noch einmal.

Mit dem Schalter „Vorschaubild“ (ab 0.5.31, für jede Kamera einzeln, ab Werk aus) läuft das Livebild auch ohne Tipp, gleich
auf der Karte der Kamera, auf jedem Gerät, das gerade „Video“ zeigt. Die Seite holt es dann immer wieder, auch von einer
Kamera ohne Strom: Im Protokoll steht das höchstens einmal in der Stunde.

Wer ein Bild sehen darf, entscheidet allein Cameras.refusal(): jeder, der HoLiTherm im Heimnetz öffnen kann – über die
Fernhilfe niemand.

Adresse, Name und Passwort stehen in kameras.json neben data.json, nur für die App lesbar. In data.json, auf der Seite und
im Protokoll steht davon nur, unter welcher Adresse im Heimnetz die Kamera ist.

Die Aqara G100 gibt drei Bilder heraus: ch1 groß, ch2 mittel, ch3 klein. Das große fällt bei manchen nach einer Weile aus,
und mehrere zugleich stören einander – HoLiTherm nimmt immer das mittlere, auch wenn man ch1 oder ch3 eingibt.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlencode

from . import logs
from .mp4 import own_head
from .remote import Remote
from .service import ActionError
from .store import DataStore, new_id

log = logging.getLogger(__name__)
SOCKET = "api.sock"          # the camera program's, in its folder
AGENT = "HoLiTherm"          # what the app calls itself there: a browser's name would change the answers
HOME_NETS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
RTSP_PORT = 554              # the usual one
AQARA_PORT, AQARA_PATH = 8554, "ch2"   # the picture HoLiTherm takes of an Aqara camera, whichever one is entered
AQARA_CHANNEL = re.compile(r"ch[123]/?", re.I)
# Where cameras of other makers have their picture, tried one after the other if only the IP is entered: the smaller one –
# enough for a phone, and more often in H.264 than the big one. As their makers say, if nothing else is noted
USUAL_PATHS = ("stream2",                                 # TP-Link Tapo
               "Preview_01_sub", "h264Preview_01_sub",    # Reolink
               "Streaming/Channels/102",                  # Hikvision
               "cam/realmonitor?channel=1&subtype=1",     # Dahua and its other brands – from lists of other programs
               "12", "livestream/12",                     # INSTAR
               "live0",                                   # eufy – from its users
               "")                                        # whatever a camera gives out if it is not told
ANSWER = 5.0                 # seconds the camera program has for a plain question
FIRST_PICTURE = 20.0         # seconds until the first picture has to be there: connecting takes up to 5, a whole picture
                             # comes only every few seconds
SILENCE = 10.0               # seconds without any picture: the camera is gone
LIVE_TIME = 5 * 60 + 15.0    # seconds a live picture lasts – the page ends it after five minutes
PREVIEW_TIME = 60 * 60.0     # … and the one on a camera's card („Vorschaubild“) – after that the page gets a new one by itself
MAX_VIEWERS = 6              # live pictures at the same time, all cameras together
MAX_PREVIEWS = 12            # … and those on the cards: one per camera on every device that shows „Video“
SAY_AGAIN = 60 * 60.0        # seconds until the log says again that a card gets no picture: the page tries that all the time
LOGINS = "kameras.json"
EXAMPLE = "192.168.178.50"
ADDRESS = re.compile(r"(?:([^/]*)@)?([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)(?::(\d{1,5}))?(?:/(.*))?")
CTYPE = re.compile(r'video/mp4; codecs="avc1\.[0-9A-Fa-f]{6}"')
# How near a try came to the picture: nothing answers at all, nothing at this port, the camera has none at this path – then it
# may be at the next place (Cameras._search) – or it is the right place, and something else is wrong
NOTHING, NO_PORT, NO_PATH, THERE = range(4)
# why no picture comes, in the camera program's words (go2rtc 1.11 – its version is fixed in install.py) and in ours
REASONS = (
    (r"user/pass not provided", THERE,
     "Die Kamera verlangt Benutzername und Passwort. Beides steht in ihrer App, meist dort, wo man RTSP einschaltet."),
    (r"wrong user/pass", THERE,
     "Die Kamera nimmt Benutzername und Passwort nicht an. Beides steht in ihrer App, meist dort, wo man RTSP einschaltet."),
    (r"connection refused", NO_PORT,
     "Das Gerät mit dieser Adresse gibt kein Kamerabild heraus. Ist „RTSP“ in der App der Kamera eingeschaltet?"),
    (r"no route to host|i/o timeout|deadline exceeded|unreachable|host is down", NOTHING,
     "Unter dieser Adresse antwortet nichts. Ist die Kamera eingesteckt und im WLAN – und hat sie noch diese Adresse?"),
    (r"wrong response on DESCRIBE", NO_PATH,
     "Die Kamera kennt den hinteren Teil der Adresse nicht. Bitte noch einmal mit der App der Kamera vergleichen."),
    (r"codecs not matched: .*H265", THERE,
     "Die Kamera schickt ihr Bild in H.265 – HoLiTherm braucht H.264. Oft lässt sich das in der App der Kamera umstellen, "
     "oder ihr zweites, kleineres Bild ist in H.264."),
    (r"codecs not matched", THERE, "Unter dieser Adresse kommt kein Bild, das HoLiTherm zeigen kann (H.264)."),
    (r"reconnecting", THERE, "Die Verbindung zur Kamera ist gerade abgerissen. Bitte in einer Minute noch einmal."),
)
NOT_FOUND = ("Die Kamera antwortet, aber HoLiTherm findet ihr Bild nicht von selbst. Bitte statt der IP die ganze Adresse "
             "eingeben, die ihre App zeigt – sie beginnt mit rtsp://")
NO_PICTURE = ("Die Kamera antwortet, schickt aber kein Bild. Oft hilft es, sie kurz vom Strom zu nehmen und es nach einer "
              "Minute noch einmal zu versuchen.")
NO_MORE = "Die Kamera schickt kein Bild mehr."
NOT_RUNNING = "Das Kamera-Programm läuft gerade nicht."
PREVIEW_OFF = "Das Vorschaubild dieser Kamera ist ausgeschaltet."


@dataclass(frozen=True)
class Address:
    """Where a camera gives out its picture. Name and password stay out of everything that prints it."""
    host: str
    port: int
    path: str                # without the first „/“
    user: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    def source(self, ip: str) -> str:
        """For the camera program, which does not look up names: only the picture, no sound in either direction."""
        login = f"{quote(self.user, safe='')}:{quote(self.password, safe='')}@" if self.user or self.password else ""
        return f"rtsp://{login}{ip}:{self.port}/{self.path}#media=video#backchannel=0"


def parse_address(text, user=None, password=None, known: Address | None = None) -> list[Address]:
    """Where the picture of a camera may be, the likeliest place first. Its IP is enough; an address as its app shows it
    (rtsp://…) leaves less to try. Name and password may be in it or in fields of their own, which count first. known: where
    the camera was so far – what is not entered stays as it was."""
    for value in (text, user, password):
        if value is not None and not isinstance(value, str):
            raise ActionError("Ungültige Anfrage.")
    text, user, password = (text or "").strip(), (user or "").strip(), (password or "").strip()
    if not text:
        raise ActionError("Bitte die IP-Adresse der Kamera eingeben.")
    scheme, sep, rest = text.partition("://")
    match = ADDRESS.fullmatch(rest if sep else text) if len(text) <= 500 and text.isprintable() else None
    if not match or (sep and scheme.lower() != "rtsp") or re.search(r"[\s#]", match[4] or "") or not _is_host(match[2]) \
            or (match[3] and not 0 < int(match[3]) < 65536):
        raise ActionError(f"Diese Adresse kann HoLiTherm nicht lesen. Es reicht die IP der Kamera, zum Beispiel {EXAMPLE}")
    login = [unquote(part) for part in (match[1] or "").partition(":")[::2]]
    user = user or login[0] or (known.user if known else "")
    password = password or login[1] or (known.password if known else "")
    if max(len(user), len(password)) > 200 or not (user + password).isprintable():
        raise ActionError("Benutzername oder Passwort der Kamera enthält Zeichen, die es dort nicht gibt.")
    port, path = int(match[3] or 0), match[4] or ""
    places = [(known.port, known.path)] if known and not port and not path else []
    for p in (port,) if port else (RTSP_PORT, AQARA_PORT) if path else (AQARA_PORT, RTSP_PORT):
        for q in (path,) if path else (AQARA_PATH,) if p == AQARA_PORT else USUAL_PATHS:
            places.append((p, AQARA_PATH if p == AQARA_PORT and AQARA_CHANNEL.fullmatch(q) else q))
    return [Address(match[2].lower(), p, q, user, password) for p, q in dict.fromkeys(places)]


def _is_host(host: str) -> bool:
    """A name – or an IP with all of its four numbers: „192.168.5“ would mean 192.168.0.5."""
    try:
        return re.search(r"[^\d.]", host) is not None or bool(ipaddress.IPv4Address(host))
    except ValueError:
        return False


class NoPicture(Exception):
    """No picture came; the text says why, for the page. how_near: did the try come to the right place?"""

    def __init__(self, text: str, how_near: int = THERE):
        super().__init__(text)
        self.how_near = how_near


class _Link(http.client.HTTPConnection):
    """HTTP to the camera program over its socket (a file)."""

    def __init__(self, path: Path, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path, self.raw = str(path), None

    def connect(self) -> None:
        self.sock = self.raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)

    def stop(self) -> None:
        """Nothing comes any more, also for a thread that waits for the next piece: that one cuts it then."""
        try:
            self.raw.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError):   # never connected, or gone already
            pass

    def cut(self) -> None:
        self.stop()
        self.close()


class Program:
    """The camera program (go2rtc). folder: where its socket is while it runs – None: this HoLiTherm has none."""

    def __init__(self, folder: str | os.PathLike | None = None):
        self.folder = Path(folder) if folder else None

    def view(self) -> dict:
        return {"supported": self.folder is not None, "answers": self.answers()}

    def answers(self) -> bool:
        try:
            return self.folder is not None and self._ask("GET", "/api", timeout=1.0)[0] == 200
        except OSError:
            return False

    def _link(self, timeout: float) -> _Link:
        return _Link(self.folder / SOCKET, timeout)

    def _ask(self, method: str, path: str, timeout: float = ANSWER) -> tuple[int, str]:
        """Status and text of its answer. OSError if there is none."""
        link = self._link(timeout)
        try:
            link.request(method, path, headers={"User-Agent": AGENT})
            answer = link.getresponse()
            return answer.status, answer.read(1 << 16).decode("utf-8", "replace")
        except http.client.HTTPException as exc:
            raise OSError(f"unverständliche Antwort ({type(exc).__name__})") from None
        finally:
            link.close()

    def tell(self, stream: str, source: str) -> None:
        """Where this stream's picture comes from. The program keeps that in memory only."""
        status, text = self._ask("PATCH", "/api/streams?" + urlencode({"name": stream, "src": source}))
        if status != 200:
            raise OSError(logs.redact(text.strip())[:200] or f"Antwort {status}")

    def forget(self, stream: str) -> None:
        """Its answer does not count: the stream is gone from memory, then it fails to write that to its settings."""
        try:
            self._ask("DELETE", "/api/streams?" + urlencode({"src": stream}))
        except OSError:
            pass

    def open(self, stream: str, wait: float) -> tuple[_Link, http.client.HTTPResponse, bytes, str]:
        """The stream as MP4 (H.264, no sound) with its first picture, and what kind of MP4 it is, for the browser –
        NoPicture if none comes within wait seconds."""
        link, until = self._link(wait), time.monotonic() + wait
        try:
            link.request("GET", "/api/stream.mp4?" + urlencode({"src": stream, "video": "h264"}),
                         headers={"User-Agent": AGENT})
            answer, first = link.getresponse(), b""
            if answer.status != 200:
                raise reason(answer.read(1 << 12).decode("utf-8", "replace"))
            while (whole := own_head(first)) is None:   # the head of the MP4 may come before the first picture does
                link.raw.settimeout(max(0.1, until - time.monotonic()))
                piece = answer.read1(1 << 16)
                if not piece:
                    raise NoPicture(NO_PICTURE)
                first += piece
            first, codec = whole
            return link, answer, first, f'video/mp4; codecs="{codec}"' if codec else answer.headers.get("Content-Type") or ""
        except (TimeoutError, http.client.IncompleteRead):
            link.cut()
            raise NoPicture(NO_PICTURE) from None
        except http.client.HTTPException as exc:
            link.cut()
            raise OSError(f"unverständliche Antwort ({type(exc).__name__})") from None
        except BaseException:
            link.cut()
            raise


def reason(text: str) -> NoPicture:
    """What the camera program says about a camera it gets no picture from, for the page."""
    for pattern, how_near, ours in REASONS:
        if re.search(pattern, text, re.I | re.S):
            return NoPicture(ours, how_near)
    log.warning("Kamera-Programm: unbekannte Meldung „%s“", " ".join(logs.redact(text).split())[:300])
    return NoPicture(NO_PICTURE)


class Live:
    """A live picture on its way to a browser, piece by piece – until close() (the viewer has left) or end() (another thread
    wants it to stop), the camera falls silent or the time is over. preview: the one on the camera's card, without a tap."""

    def __init__(self, owner: Cameras, camera_id: str, link: _Link, answer: http.client.HTTPResponse, first: bytes,
                 ctype: str, preview: bool = False):
        self._owner, self.camera_id, self._link, self._answer, self._first = owner, camera_id, link, answer, first
        self.preview, self._ended = preview, False
        self.ctype = ctype if CTYPE.fullmatch(ctype) else "video/mp4"   # the page needs the codec to play it

    def __iter__(self):
        end = time.monotonic() + (self._owner.preview_time if self.preview else self._owner.live_time)
        self._link.raw.settimeout(self._owner.silence)
        piece = self._first
        while piece and not self._ended and time.monotonic() < end:
            yield piece
            try:
                piece = self._answer.read1(1 << 16)
            except (OSError, http.client.HTTPException):
                piece = b""
        if not piece and not self._ended:
            self._owner.note(self.camera_id, NO_MORE)

    def end(self) -> None:
        """For any thread. The one that sends the pieces on finds the end and closes."""
        self._ended = True
        self._link.stop()

    def close(self) -> None:
        self._ended = True
        self._link.cut()
        self._owner.left(self)


class Cameras:
    """The app's cameras: names and rooms in data.json, addresses with their logins in a file of their own."""

    def __init__(self, store: DataStore, program: Program | None = None, remote: Remote | None = None,
                 logins: str | os.PathLike | None = None):
        self.store, self.program, self.remote = store, program or Program(), remote or Remote(None)
        self.logins = Path(logins) if logins else Path(store.path).resolve().with_name(LOGINS)
        self.nets, self.first_picture, self.silence = HOME_NETS, FIRST_PICTURE, SILENCE
        self.live_time, self.preview_time = LIVE_TIME, PREVIEW_TIME
        self._lock = threading.Lock()              # guards the fields below
        self._where: dict[str, Address] = self._load()
        self._lives: set[Live] = set()             # the pictures being watched
        self._problems: dict[str, dict] = {}       # camera -> why its last picture did not come: {at, text}
        self._said: dict[str, float] = {}          # camera -> when the log said that last (monotonic)
        for where in self._where.values():
            logs.keep_secret(where.password)

    @property
    def supported(self) -> bool:
        return self.program.folder is not None

    # ------------------------------------------------------------------ who may see a picture
    def refusal(self, *addresses: str | None) -> str | None:
        """Why this browser gets no picture – None: it does. The one place that decides it. addresses: the browser's own
        and the one of the Pi it talks to."""
        if any(self.remote.from_afar(address) for address in addresses):
            return "Über die Fernhilfe gibt es kein Kamerabild – nur zu Hause, im Heimnetz."
        return None

    # ------------------------------------------------------------------ what the page shows
    def views(self, data: dict) -> list[dict]:
        """The cameras, never their logins. preview: „Vorschaubild“ is on. problem: why the last picture did not come (None:
        it did)."""
        with self._lock:
            problems = {key: dict(value) for key, value in self._problems.items()}
        return [{"id": key, "name": meta["name"], "host": meta.get("host"),
                 "room": meta.get("room") if meta.get("room") in data["rooms"] else None,
                 "preview": meta.get("preview") is True, "problem": problems.get(key)}
                for key, meta in (data.get("cameras") or {}).items()]

    def live(self, camera_id: str, *addresses: str | None, preview: bool = False) -> Live:
        """The live picture, for the browser with these addresses (refusal). preview: for the camera's card, without a tap –
        only while „Vorschaubild“ is on."""
        meta, refusal = self._meta(camera_id), self.refusal(*addresses)
        if refusal:
            raise ActionError(refusal, 403)
        if preview and meta.get("preview") is not True:
            raise ActionError(PREVIEW_OFF, 409)
        with self._lock:
            where, viewers = self._where.get(camera_id), sum(live.preview == preview for live in self._lives)
            said = self._said.get(camera_id)
        if where is None:
            raise ActionError("Die Adresse dieser Kamera fehlt. Bitte unter Einrichtung › Geräte › Kameras neu eingeben.", 409)
        if viewers >= (MAX_PREVIEWS if preview else MAX_VIEWERS):
            raise ActionError("Es sehen gerade schon viele Geräte ein Kamerabild an. Bitte gleich noch einmal.", 503)
        known = preview and said is not None and time.monotonic() - said < SAY_AGAIN
        level = logging.DEBUG if known else logging.WARNING
        try:
            live = Live(self, camera_id, *self._open(camera_id, where, level), preview)
        except (NoPicture, ActionError) as exc:
            log.log(level, "Kamera %s: kein Bild – %s", meta["name"], exc)
            self.note(camera_id, str(exc))
            if not known:
                with self._lock:
                    self._said[camera_id] = time.monotonic()
            raise ActionError(str(exc), exc.status if isinstance(exc, ActionError) else 502) from None
        with self._lock:
            self._problems.pop(camera_id, None)
            self._lives.add(live)
        if preview and (self.store.copy("cameras", camera_id) or {}).get("preview") is not True:   # switched off meanwhile
            live.close()
            raise ActionError(PREVIEW_OFF, 409)
        return live

    def switch_preview(self, camera_id: str, body: dict, *addresses: str | None) -> dict:
        """„Vorschaubild“ on the camera's card, for all devices: anyone at home may, as anyone may see the picture. Off, it
        ends everywhere at once."""
        meta, refusal, on = self._meta(camera_id), self.refusal(*addresses), body.get("on")
        if refusal:
            raise ActionError(refusal, 403)
        if not isinstance(on, bool):
            raise ActionError("Ungültige Anfrage.")
        with self.store.edit() as d:
            d["cameras"][camera_id]["preview"] = on
        if not on:
            self._end(camera_id, previews=True)
        log.info("Kamera %s: Vorschaubild %s", meta["name"], "an" if on else "aus")
        return {"preview": on}

    def _end(self, camera_id: str, previews: bool = False) -> None:
        """Every picture of this camera that is being watched ends – previews: only those on the cards."""
        with self._lock:
            watched = [live for live in self._lives if live.camera_id == camera_id and (live.preview or not previews)]
        for live in watched:
            live.end()

    def left(self, live: Live) -> None:
        with self._lock:
            self._lives.discard(live)

    def note(self, camera_id: str, text: str) -> None:
        with self._lock:
            self._problems[camera_id] = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "text": text}

    # ------------------------------------------------------------------ setup
    def add(self, body: dict) -> dict:
        """„+ Gerät hinzufügen“ › Kamera: only with an address that shows a picture right now. Name and room come next."""
        places = parse_address(body.get("address"), body.get("user"), body.get("password"))
        self._new_place(places, None)
        where = self._search(places)
        camera_id = new_id("cam")
        self._keep(camera_id, where)
        with self.store.edit() as d:
            cameras = d.setdefault("cameras", {})
            taken = {meta["name"] for meta in cameras.values()}
            name = next(x for x in ("Kamera", *(f"Kamera {n}" for n in range(2, 1000))) if x not in taken)
            cameras[camera_id] = {"name": name, "room": None, "host": where.host}
        log.info("Kamera %s ist jetzt in der App (Anschluss %d)", where.host, where.port)
        return {"camera": camera_id, "name": name, "message": "Das Bild der Kamera kommt an."}

    def change(self, camera_id: str, body: dict) -> dict:
        """Geräte › Kameras: „Name ändern“ and the room."""
        meta = self._meta(camera_id)
        name, room = body.get("name", meta["name"]), body.get("room", meta.get("room")) or None
        if not isinstance(name, str) or not isinstance(room, (str, type(None))):
            raise ActionError("Ungültige Anfrage.")
        name = " ".join(name.split())[:40]
        if not name:
            raise ActionError("Bitte einen Namen für die Kamera eingeben.")
        with self.store.edit() as d:
            if room is not None and room not in d["rooms"]:
                raise ActionError("Raum nicht gefunden", 404)
            d["cameras"][camera_id].update(name=name, room=room)
        return {"message": "Gespeichert."}

    def move(self, camera_id: str, body: dict) -> dict:
        """„Adresse ändern“: the camera has a new IP or a new password. Its name and its room stay, and so does everything of
        the address that is not entered."""
        self._meta(camera_id)
        with self._lock:
            known = self._where.get(camera_id)
        places = parse_address(body.get("address"), body.get("user"), body.get("password"), known)
        self._new_place(places, camera_id)
        where = self._search(places)
        self._keep(camera_id, where)
        with self.store.edit() as d:
            d["cameras"][camera_id]["host"] = where.host
        with self._lock:
            self._problems.pop(camera_id, None)
        log.info("Kamera %s hat eine neue Adresse: %s", self._meta(camera_id)["name"], where.host)
        return {"message": "Gespeichert – das Bild kommt an."}

    def remove(self, camera_id: str) -> dict:
        """„Entfernen“: the app forgets the camera and its login. The camera itself stays as it is."""
        name = self._meta(camera_id)["name"]
        with self.store.edit() as d:
            d["cameras"].pop(camera_id, None)
        self._keep(camera_id, None)
        with self._lock:
            self._problems.pop(camera_id, None)
            self._said.pop(camera_id, None)
        self._end(camera_id)
        self.program.forget(camera_id)
        log.info("Kamera %s aus der App entfernt", name)
        return {"message": "Die Kamera ist aus der App entfernt. In ihrer eigenen App bleibt sie, wie sie ist."}

    # ------------------------------------------------------------------ the picture
    def _open(self, stream: str, where: Address,
              level: int = logging.WARNING) -> tuple[_Link, http.client.HTTPResponse, bytes, str]:
        if not self.supported:
            raise ActionError("Kameras gibt es nur, wenn HoLiTherm mit dem Installationsbefehl auf dem Raspberry Pi "
                              "eingerichtet ist.", 409)
        source = where.source(self._find(where.host))
        try:
            self.program.tell(stream, source)
            return self.program.open(stream, self.first_picture)
        except OSError as exc:
            log.log(level, "Kamera-Programm: %s", exc)
            raise ActionError(f"{NOT_RUNNING} Bitte unter Einrichtung › Verbindungen › Kameras nachsehen.", 503) from None

    def _search(self, places: list[Address]) -> Address:
        """The first of these places a picture comes from, right now. The picture is thrown away."""
        stream, failed, closed = f"pruefung-{secrets.token_hex(4)}", [], set()   # closed: ports with no camera behind them
        try:
            for where in places:
                if where.port in closed:
                    continue
                try:
                    self._open(stream, where)[0].cut()
                    return where
                except NoPicture as exc:
                    failed.append(exc)
                    if exc.how_near == THERE:
                        break
                    if exc.how_near != NO_PATH:
                        closed.add(where.port)
        finally:
            if self.supported:
                self.program.forget(stream)
        nearest = max(failed, key=lambda exc: exc.how_near)   # it says the most
        text = NOT_FOUND if nearest.how_near == NO_PATH and len({where.path for where in places}) > 1 else str(nearest)
        log.warning("Kamera %s: kein Bild nach %d Versuch(en) – %s", places[0].host, len(failed), text)
        raise ActionError(text, 502)

    def _find(self, host: str) -> str:
        """The camera's address in the home network – nothing else is ever asked for a picture."""
        try:
            ip = socket.gethostbyname(host)
        except (OSError, UnicodeError):
            raise ActionError(f"„{host}“ ist im Heimnetz nicht zu finden. Ist die Kamera eingesteckt und im WLAN?", 502) from None
        if not any(ipaddress.ip_address(ip) in net for net in self.nets):
            raise ActionError("Das ist keine Adresse im Heimnetz. HoLiTherm zeigt nur Kameras, die zu Hause im selben Netz "
                              "sind.")
        return ip

    # ------------------------------------------------------------------ what is kept
    def _meta(self, camera_id: str) -> dict:
        meta = self.store.copy("cameras", camera_id)
        if meta is None:
            raise ActionError("Diese Kamera kennt die App nicht (mehr).", 404)
        return meta

    def _new_place(self, places: list[Address], camera_id: str | None) -> None:
        """No other camera of the app is at one of these places."""
        taken = {(where.host, where.port, where.path) for where in places}
        with self._lock:
            same = next((key for key, known in self._where.items() if key != camera_id and
                         (known.host, known.port, known.path) in taken), None)
        meta = self.store.copy("cameras", same) if same else None
        if meta:
            raise ActionError(f"Diese Kamera ist schon in der App: {meta['name']}.", 409)

    def _load(self) -> dict[str, Address]:
        try:
            raw = json.loads(self.logins.read_text(encoding="utf-8"))
            return {key: Address(**value) for key, value in raw["cameras"].items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            log.warning("Die Adressen der Kameras sind nicht lesbar (%s)", type(exc).__name__)
            return {}

    def _keep(self, camera_id: str, where: Address | None) -> None:
        """Remember a camera's address with its login (None: forget it) – in a file only the app can read."""
        with self._lock:
            kept = {key: value for key, value in self._where.items() if key != camera_id}
            if where is not None:
                kept[camera_id] = where
                logs.keep_secret(where.password)
            tmp = self.logins.with_name(f".{LOGINS}.{secrets.token_hex(4)}.tmp")
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump({"version": 1, "cameras": {key: asdict(value) for key, value in kept.items()}}, fh, indent=1)
                os.replace(tmp, self.logins)
            except OSError as exc:
                tmp.unlink(missing_ok=True)
                raise ActionError(f"Die Adresse der Kamera ließ sich nicht speichern ({exc.strerror}).", 500) from exc
            self._where = kept
