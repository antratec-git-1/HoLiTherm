"""Sicherung (Einrichtung › System › Sicherung): alles, was einer neuen Speicherkarte fehlen würde, in einer Datei.

Jede Nacht um 3:10 Uhr entsteht eine, dazu eine auf Knopfdruck und eine vor jedem Update: Räume, Heizpläne, Namen, Verlauf,
Zugangsdaten und die angelernten Geräte. War der Pi nachts aus, holt er sie nach. Vieles davon darf die App gar nicht lesen, etwa
die Schlüssel des Zigbee- und des Matter-Netzes. Deshalb macht es der root-Dienst (dienst.py, „install.py --backup“). Die
Sicherungen liegen auf dem Pi in einem Ordner, den nur root liest.

„Sicherung speichern“ holt eine auf Handy oder PC. Der root-Dienst verschlüsselt sie dafür mit einem Schlüssel, den die App aus
einem Passwort macht (scrypt). Das Passwort selbst steht nirgends: Wer es vergisst, kann diese Datei nicht mehr öffnen. Ein
anderes setzt nur, wer das bisherige kennt – sonst könnte sich jeder, der auf die Einrichtung kommt, alles mitnehmen.

Auf Wunsch kommt die Sicherung der Nacht, ebenso verschlüsselt, auch auf einen USB-Stick am Pi, und die von Hand. Steckt er
nicht, versucht die App es jede Stunde wieder, und nach drei Tagen sagt es das Startbild.

Das alles gibt es nur, wenn HoLiTherm mit install.py eingerichtet ist (dessen systemd-Unit setzt HEIZAPP_BACKUP_DIR).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import socket
import threading
import time
import unicodedata
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import BinaryIO, Callable

from .dienst import RootJob
from .service import ActionError, Service

REQUEST, STATUS, FILE = "backup-request.json", "backup-status.json", "backup-file"
NIGHT = (3, 10)        # the time of the nightly backup …
WARM_UP = 10 * 60      # … but not within these seconds after the app's start: the heaters come first
TRUST = 6 * 3600       # … and with a clock that nobody has set over the internet only after so many
AGAIN = 3600           # seconds until the next try after one that failed
PATIENCE = 50          # seconds a browser waits for an answer (Safari gives up after 60)
NIGHT_PATIENCE = 16 * 60   # the service ends after 15 minutes at the latest
KEEP = 15 * 60         # seconds a file waits for its download
SHORTEST, LONGEST = 10, 200   # characters of a password
QUICK = ("status", "sticks")  # orders that are over in a moment and make no backup
KDF = {"name": "scrypt", "n": 1 << 16, "r": 8, "p": 2}   # a second or so on a Pi 4 – and that for every guess
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SavedFile:
    """A file for the browser to save, sent in pieces: it need not fit into the memory."""
    name: str
    source: BinaryIO
    done: Callable[[], None]   # it has gone out as a whole


def password_key(password: str, kdf: dict) -> str:
    """The key made of a password (install.py locks the file with it), as hex digits."""
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(kdf["salt"]), n=kdf["n"], r=kdf["r"], p=kdf["p"],
                          maxmem=256 << 20, dklen=64).hex()


def fit_kdf(kdf) -> bool:
    """How a file says its key is made, checked: it may come from anywhere, and more than this would only take time and memory."""
    return (isinstance(kdf, dict) and kdf.get("name") == "scrypt" and all(type(kdf.get(x)) is int for x in ("n", "r", "p"))
            and 1 < kdf["n"] <= 1 << 17 and kdf["n"].bit_count() == 1 and 0 < kdf["r"] <= 8 and 0 < kdf["p"] <= 4
            and isinstance(kdf.get("salt"), str) and re.fullmatch(r"[0-9a-f]{32}", kdf["salt"]) is not None)


def typed(value) -> str:
    """A password as it was meant: phones put a space behind a word, and an „ä“ can be written in two ways."""
    return unicodedata.normalize("NFC", value).strip() if isinstance(value, str) else ""


class Backups:
    def __init__(self, service: Service, folder: str | os.PathLike | None = None, device: str | None = None, poll: float = 0.25):
        self.service, self.store = service, service.store
        self.root = RootJob(folder, REQUEST, STATUS, "die Sicherung", poll)
        self.device = device   # the Pi's number, for the file's name
        self._started = time.monotonic()
        self._next = 0.0       # when the next try is allowed after one that failed (time.monotonic) …
        self._next_copy = 0.0  # … and the next one for the copy on the USB stick
        self.on_sticks: dict[tuple[str, str], dict] = {}   # (stick, file) -> „kdf“ of the files found on the sticks (sticks())
        self._turn = threading.Lock()      # one order at a time
        self._running: str | None = None   # what the service does right now: „make“, „save“, „password“, „status“, „sticks“ …
        self._file: dict | None = None     # {"id", "name", "made"}: waits for its download
        self._halt = threading.Event()

    @property
    def supported(self) -> bool:
        return self.root.supported

    # ------------------------------------------------------------------ in the background
    def start(self) -> None:
        if self.supported:
            self._drop_file()   # from the run before
            threading.Thread(target=self._watch, name="sicherung", daemon=True).start()

    def stop(self) -> None:
        self._halt.set()

    def _watch(self) -> None:
        if self._halt.wait(20):   # the app itself first
            return
        with suppress(ActionError):
            self.order("status")   # which ones there are: an update has just made one, perhaps
        while not self._halt.wait(30):
            try:
                self.look()
            except Exception:   # this thread must never die
                log.exception("Sicherung: unerwarteter Fehler")
                self._next = time.monotonic() + AGAIN

    def look(self) -> None:
        """Every half minute: is it time for the nightly backup? And away with a file nobody fetched."""
        waiting = self._file
        if waiting and time.monotonic() - waiting["made"] > KEEP:
            self._drop_file()
        if self._due():
            try:
                self.make("auto", NIGHT_PATIENCE)
            except ActionError as exc:
                self._next = time.monotonic() + AGAIN
                log.warning("Sicherung: %s", exc)
        elif (self._stick() or {}).get("trouble") and time.monotonic() - self._started > WARM_UP \
                and time.monotonic() > self._next_copy:   # perhaps it is plugged in again
            with suppress(ActionError):
                self.order("copy", NIGHT_PATIENCE)

    def _due(self) -> bool:
        up = time.monotonic() - self._started
        if up < WARM_UP or time.monotonic() < self._next or not (self.service.clock_trusted() or up > TRUST):
            return False
        now = datetime.now().astimezone()
        night = now.replace(hour=NIGHT[0], minute=NIGHT[1], second=0, microsecond=0)
        night -= timedelta(days=1) if night > now else timedelta()
        newest = next((_time(b["at"]) for b in self._known()[0] if b["kind"] == "auto"), None)
        return newest is None or not night <= newest <= now + timedelta(hours=1)   # one of the future: the clock was wrong

    # ------------------------------------------------------------------ orders for the root service
    @contextmanager
    def _alone(self, action: str):
        if not self._turn.acquire(timeout=10 if self._running in QUICK else 0):
            raise ActionError("Gerade läuft schon eine Sicherung – bitte einen Moment warten.", 409)
        self._running = action
        try:
            yield
        finally:
            self._running = None
            self._turn.release()

    def order(self, action: str, patience: float = PATIENCE, **more) -> dict:
        """Have the root service do it, and wait for its answer. ActionError: why it did not work."""
        if not self.supported:
            raise ActionError("Sicherungen gibt es nur, wenn HoLiTherm mit dem Installationsbefehl auf einem Raspberry Pi "
                              "eingerichtet ist.", 409)
        copies = action in ("make", "copy", "stick")   # onto the USB stick
        if copies:
            self._next_copy = time.monotonic() + AGAIN
        with self._alone(action):
            if action in ("make", "save"):
                self.service.flush()   # the last minutes, too
            answer = self.root.order(action, patience, **more)
        if copies:
            self._note("stick_failed", ((self._stick() or {}).get("trouble") or {}).get("why"))
        if answer["state"] != "done":
            why = answer.get("message")
            raise ActionError(why if isinstance(why, str) and why else "Die Sicherung ist fehlgeschlagen.", 502)
        return answer

    def make(self, kind: str = "hand", patience: float = PATIENCE) -> dict:
        """„Jetzt sichern“ (hand) and the nightly one (auto)."""
        started = time.monotonic()
        try:
            answer = self.order("make", patience, kind=kind)
        except ActionError as exc:
            if exc.status != 409:   # not only because another one is being made
                self._note("backup_failed", str(exc))
            raise
        self._note("backup_failed", None)
        made, stick = next((b for b in self._known()[0] if b["id"] == answer.get("made")), {}), self._stick()
        log.info("Sicherung angelegt: %d KB in %.1f s", (made.get("size") or 0) >> 10, time.monotonic() - started)
        return {"message": "Die Sicherung ist angelegt." + (
            "" if not stick else f" Auf den USB-Stick kam sie nicht: {stick['trouble']['why']}" if stick["trouble"] else
            " Auf dem USB-Stick liegt sie auch."), "backup": self.view()}

    def _note(self, key: str, why: str | None) -> None:
        """data.json: since when no backup works („backup_failed“) or none goes onto the USB stick („stick_failed“), and why. The
        start page says so after some days (Service._notice_views). On a full card not even that can be saved – then it is known
        until the app ends."""
        was = self.store.data.get(key)
        if (was or {}).get("why") != why:
            if key == "stick_failed":
                (log.warning if why else log.info)("Sicherung auf den USB-Stick: %s", why or "klappt wieder")
            with suppress(OSError), self.store.edit() as d:
                if why is None:
                    del d[key]
                else:
                    d[key] = {"since": time.time(), **(was or {}), "why": why}

    # ------------------------------------------------------------------ the password, and the file for phone or PC
    def set_password(self, body: dict) -> dict:
        new, old = typed(body.get("password")), typed(body.get("old"))
        if len(new) < SHORTEST:
            raise ActionError(f"Das Passwort braucht mindestens {SHORTEST} Zeichen.")
        if len(new) > LONGEST:
            raise ActionError(f"Das Passwort darf höchstens {LONGEST} Zeichen haben.")
        before = self._known()[1]
        if before and not old:
            raise ActionError("Bitte auch das bisherige Passwort eingeben.")
        kdf = {**KDF, "salt": secrets.token_hex(16)}
        self.order("password", key=password_key(new, kdf), kdf=kdf, old=password_key(old, before["kdf"]) if before else None)
        log.info("Passwort für die Sicherung %s", "geändert" if before else "gesetzt")
        return {"message": "Passwort gespeichert.", "backup": self.view()}

    def prepare(self) -> dict:
        """„Sicherung speichern“: a new backup, locked with the password. The page then fetches it from GET /api/backup/<id>."""
        started = time.monotonic()
        if self.supported and not self._known()[1]:
            raise ActionError("Bitte zuerst ein Passwort für die Datei festlegen.", 409)
        size = self.order("save").get("size")
        name = f"holitherm-sicherung-{self._device()}-{datetime.now():%Y%m%d-%H%M}.holitherm"
        self._file = {"id": secrets.token_hex(8), "name": name, "made": time.monotonic()}
        log.info("Sicherung zum Speichern verschlüsselt: %s, %d KB in %.1f s", name, (size or 0) >> 10,
                 time.monotonic() - started)
        return {"id": self._file["id"], "name": name, "size": size}

    def download(self, fid: str) -> SavedFile:
        waiting = self._file
        try:
            if waiting and waiting["id"] == fid and time.monotonic() - waiting["made"] < KEEP:
                return SavedFile(waiting["name"], open(self.root.folder / FILE, "rb"), self._saved)
        except OSError as exc:
            log.warning("Die verschlüsselte Sicherung ist weg (%s)", exc)
        raise ActionError("Diese Datei ist nicht mehr da – bitte noch einmal „Sicherung speichern“.", 404)

    def _saved(self) -> None:
        with self.store.edit() as d:
            d["backup_saved"] = time.time()
        log.info("Sicherung auf einem anderen Gerät gespeichert")

    def _drop_file(self) -> None:
        self._file = None
        with suppress(OSError):
            os.unlink(self.root.folder / FILE)

    def _device(self) -> str:
        return self.device or re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname().split(".")[0])[:30] or "pi"

    # ------------------------------------------------------------------ the copy on a USB stick
    def sticks(self) -> dict:
        """„USB-Stick einrichten“ and „Vom USB-Stick“: the sticks at the Pi, and the backups on them, the newest first."""
        told, self.on_sticks = self.order("sticks").get("sticks"), {}
        out = []
        for stick in told if isinstance(told, list) else []:
            files = []
            for x in stick["files"]:
                if fit_kdf(x["kdf"]):
                    self.on_sticks[stick["id"], x["file"]] = x["kdf"]
                    files.append({key: x[key] for key in ("file", "size", "created", "version", "same")})
            out.append({**{key: stick[key] for key in ("id", "name", "label", "size", "system", "why")}, "files": files})
        return {"sticks": out}

    def set_stick(self, body: dict) -> dict:
        """This stick gets the copies from now on, and the first one at once. None: no stick any more."""
        stick = body.get("stick")
        if stick is not None and not (isinstance(stick, str) and re.fullmatch(r"[0-9A-Za-z-]{4,40}", stick)):
            raise ActionError("Ungültige Anfrage.")
        if stick and self.supported and not self._known()[1]:
            raise ActionError("Bitte zuerst ein Passwort für die Sicherungen festlegen.", 409)
        self.order("stick", stick=stick)
        log.info("Sicherung auf einen USB-Stick: %s", "eingerichtet, die erste Kopie liegt darauf" if stick else "ausgeschaltet")
        return {"backup": self.view(), "message": "Die erste Kopie liegt auf dem USB-Stick." if stick else
                "Es kommt keine Kopie mehr auf den USB-Stick."}

    def _stick(self) -> dict | None:
        """The stick that gets the copies: {"id", "name", "label", "size", "last": when one went there, "trouble": {"since",
        "why"} or None}."""
        stick = ((self.root.last() or {}) if self.supported else {}).get("stick")
        return stick if isinstance(stick, dict) and isinstance(stick.get("trouble") or {"why": ""}, dict) else None

    # ------------------------------------------------------------------ what there is
    def _known(self) -> tuple[list[dict], dict | None]:
        """What the root service said last: the backups on the Pi, the newest first ([{"id", "at", "kind", "size"}]), and the
        password's {"since", "kdf"} – None: none set yet."""
        last = (self.root.last() or {}) if self.supported else {}
        found, password = last.get("backups"), last.get("password")
        return ([b for b in found if isinstance(b, dict) and _time(b.get("at"))] if isinstance(found, list) else [],
                password if isinstance(password, dict) and isinstance(password.get("kdf"), dict) else None)

    def view(self) -> dict:
        """For /api/state."""
        failed, saved = self.store.data.get("backup_failed"), self.store.data.get("backup_saved")
        found, password = self._known()
        return {"supported": self.supported, "busy": self._running if self._running not in QUICK else None,
                "backups": found, "password": password.get("since") if password else None, "shortest": SHORTEST,
                "failed": {"since": _iso(failed["since"]), "why": failed["why"]} if failed else None,
                "saved": _iso(saved) if saved else None, "stick": self._stick()}

    def summary(self) -> str:
        """One line for the protocol (support.py)."""
        if not self.supported:
            return "keine (nicht mit install.py eingerichtet)"
        view = self.view()
        found, failed, saved = view["backups"], view["failed"], view["saved"]
        return " · ".join(filter(None, (
            f"{len(found)} auf dem Pi" + (f", die neueste vom {_time(found[0]['at']):%d.%m. %H:%M}" if found else ""),
            f"SEIT {_time(failed['since']):%d.%m. %H:%M} KLAPPT KEINE: {failed['why']}" if failed else None,
            "Passwort gesetzt" if view["password"] else "kein Passwort",
            f"zuletzt gespeichert {_time(saved):%d.%m. %H:%M}" if saved else "noch nirgends sonst gespeichert",
            self._stick_summary(view["stick"]))))

    @staticmethod
    def _stick_summary(stick: dict | None) -> str | None:   # without its name: that may say whose it is
        if not stick:
            return None
        last, trouble = _time(stick.get("last")), stick.get("trouble")
        return f"USB-Stick: Kopie vom {last:%d.%m. %H:%M}" * bool(last) + (
            f", SEIT {_time(trouble['since']):%d.%m. %H:%M} KLAPPT KEINE: {trouble['why']}" if trouble else "")


def _time(text) -> datetime | None:
    try:
        at = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return at if at and at.tzinfo else None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
