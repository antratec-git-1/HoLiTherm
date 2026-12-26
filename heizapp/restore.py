"""Zurückspielen (Einrichtung › System › Sicherung): Eine Sicherung bringt alles wieder, etwa auf einer neuen Speicherkarte.

Sie liegt auf dem Pi, oder als verschlüsselte Datei auf einem USB-Stick am Pi, oder die Datei kommt von Handy oder PC: Die nimmt
die App an. Aus dem Passwort macht sie den Schlüssel dafür. Öffnen, prüfen und zurückspielen kann die Sicherung nur der
root-Dienst (install.py, „Zurückspielen“). Die Seite zeigt vorher, was in ihr steckt, und fragt noch einmal. HoLiTherm startet
dabei neu, und der Stand von vorher bleibt als eigene Sicherung auf dem Pi.

Auf einer neuen Speicherkarte fehlen danach noch die Programme, die man in der App einrichtet: Zigbee, Thread-Router, Matter,
Kameras. Die App richtet sie der Reihe nach wieder ein, so wie es sonst die Knöpfe tun. Klappt eines nicht, etwa weil der
Zigbee-Stick noch nicht steckt, macht sie mit den anderen weiter und sagt, was fehlt.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO, Callable

from .backup import KEEP, Backups, fit_kdf, password_key, typed
from .dienst import RootJob
from .service import ActionError
from .update import Updater
from .zigbee import BUSY, Zigbee

REQUEST, STATUS, FILE = "restore-request.json", "restore-status.json", "restore-file"
NOTE = "restored.json"   # from the root service, once a backup is back: what it was, and which programs belong to it
MAGIC = re.compile(rb"HoLiTherm-Sicherung (\d{1,3})\n")   # the first line of a locked file (install.py, BACKUP_MAGIC)
FREE = 300 << 20         # bytes that stay free on the memory card when a file comes in
PATIENCE = 25 * 60       # seconds the root service has (systemd ends it after 20 minutes, a power cut in between not counted)
STEPS = {"install": "Zigbee-Programme", "setup": "Zigbee-Netz", "router": "Thread-Router", "matter": "Matter-Programm",
         "camera": "Kamera-Programm"}   # what may be missing afterwards, in the order it has to come
WAIT = 5.0               # seconds until the next try while something else works on the programs
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Upload:
    """A file on its way in: the body of a request, read in pieces – it need not fit into the memory."""
    source: BinaryIO
    size: int
    kind: str   # Content-Type


class Restore:
    def __init__(self, backups: Backups, zigbee: Zigbee, updater: Updater, poll: float = 0.25):
        self.backups, self.zigbee, self.updater = backups, zigbee, updater
        self.store = backups.store
        self.root = RootJob(backups.root.folder, REQUEST, STATUS, "das Zurückspielen", poll)
        self.poll = 2.0                    # seconds between two looks at a job
        self._upload: dict | None = None   # {"id", "kdf", "made"}: a file that waits for its password
        self._runs: tuple[str, float] | None = None   # the order the root service works on, and since when we see that
        self._doing: str | None = None     # the step (STEPS) the app sees to right now
        self._fresh = False                # the Pi has been asked what it has, since this app runs
        self._wake, self._halt = threading.Event(), threading.Event()

    @property
    def supported(self) -> bool:
        return self.root.supported

    # ------------------------------------------------------------------ a file from phone or PC
    def take(self, body: Upload) -> dict:
        """„Sicherung aus einer Datei“: keeps the locked file until its password comes. Returns what its first lines say –
        nothing of it is certain before the password has opened it."""
        if not self.supported:
            raise ActionError("Eine Sicherung lässt sich nur auf dem Raspberry Pi zurückspielen.", 409)
        if body.kind != "application/octet-stream":   # another web page cannot send that: its browser would ask us first
            raise ActionError("Ungültige Anfrage.")
        if body.size < 1:
            raise ActionError("Die Datei ist leer.")
        spare = self.root.folder / f".{FILE}.{secrets.token_hex(4)}.tmp"
        self._drop_upload()
        try:
            if shutil.disk_usage(self.root.folder).free < body.size + FREE:
                raise ActionError("Für diese Datei ist auf der Speicherkarte zu wenig Platz.", 507)
            with os.fdopen(os.open(spare, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w+b") as fh:
                left = body.size
                while left:
                    piece = body.source.read(min(left, 1 << 16))
                    if not piece:
                        raise ConnectionError("cut off")
                    fh.write(piece)
                    left -= len(piece)
                fh.seek(0)
                head = _head(fh)
            os.replace(spare, self.root.folder / FILE)
        except (ConnectionError, TimeoutError) as exc:
            raise ActionError("Die Datei kam nicht vollständig an. Bitte noch einmal versuchen.", 400) from exc
        finally:
            with suppress(OSError):
                os.unlink(spare)
        self._upload = {"id": secrets.token_hex(8), "kdf": head["kdf"], "made": time.monotonic()}
        log.info("Sicherung aus einer Datei angenommen: %d KB", body.size >> 10)
        return {"file": self._upload["id"], "created": _time_text(head.get("created")), "version": _version(head.get("version"))}

    def _drop_upload(self) -> None:
        self._upload = None
        with suppress(OSError):
            os.unlink(self.root.folder / FILE)

    # ------------------------------------------------------------------ the two steps
    def open(self, body: dict) -> dict:
        """The root service opens it and reads it to its last byte. Returns what is in it; nothing has changed yet."""
        if "file" in body:   # from a USB stick (Backups.sticks), or the one that has just come in
            stick, name, waiting = body.get("stick"), body["file"], self._upload
            if stick is not None:
                known = isinstance(stick, str) and isinstance(name, str)
                kdf = self.backups.on_sticks.get((stick, name)) if known else None
            else:
                kdf = waiting["kdf"] if waiting and waiting["id"] == name else None
            if not kdf:
                raise ActionError("Die Datei ist nicht mehr da – bitte noch einmal auswählen.", 404)
            password = typed(body.get("password"))
            if not password:
                raise ActionError("Bitte das Passwort eingeben.")
            key = password_key(password, kdf)
            if stick is not None:
                answer = self.backups.order("open", key=key, stick=stick, file=name)
            else:
                answer = self.backups.order("open", key=key)
                self._drop_upload()
        else:
            given = body.get("backup")
            if not (isinstance(given, str) and re.fullmatch(r"\d{4,9}", given)):
                raise ActionError("Ungültige Anfrage.")
            answer = self.backups.order("open", backup=given)
        return {"opened": _opened(answer.get("opened"))}

    def put_back(self, body: dict) -> dict:
        """„Zurückspielen“: what was opened takes the place of what is here. The root service stops the app for it – the page
        waits until it is there again."""
        opened = body.get("opened")
        if not (isinstance(opened, str) and re.fullmatch(r"[0-9a-f]{16}", opened)):
            raise ActionError("Ungültige Anfrage.")
        if self._last().get("state") == "running":
            raise ActionError("Gerade wird schon eine Sicherung zurückgespielt.", 409)
        if (self.updater.status() or {}).get("state") in ("waiting", "running"):
            raise ActionError("Gerade läuft ein Update. Bitte danach noch einmal versuchen.", 409)
        busy = self.zigbee.view().get("busy")
        if busy and busy != "status":
            raise ActionError(BUSY[busy], 409)
        log.info("Eine Sicherung wird zurückgespielt – HoLiTherm startet dabei neu")
        answer = self.root.order("restore", until=("running", "done", "failed"), opened=opened)
        if answer["state"] == "failed":
            raise ActionError(_text(answer.get("message")) or "Das Zurückspielen hat nicht geklappt.", 502)
        self._wake.set()
        return {"restore": self.view()}

    # ------------------------------------------------------------------ afterwards: what is still missing
    def start(self) -> None:
        if self.supported:
            self._drop_upload()   # from the run before
            threading.Thread(target=self._run, name="zurueckspielen", daemon=True).start()

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._halt.is_set():
            try:
                pause = self.look()
            except Exception:   # this thread must never die
                log.exception("Zurückspielen: unerwarteter Fehler")
                pause = 60
            self._wake.wait(pause)
            self._wake.clear()

    def look(self) -> float:
        """How the root service's work ended, and the next missing program. Returns the seconds until the next look."""
        waiting = self._upload
        if waiting and time.monotonic() - waiting["made"] > KEEP:
            self._drop_upload()
        last = self._last()
        if last.get("state") == "running":
            return self.poll
        if last and last["id"] != (self.store.data.get("restored") or {}).get("id"):
            self._adopt(last)
        note = self.store.data.get("restored")
        if not note or note["done"]:
            return 30
        return self._go_on(note)

    def _last(self) -> dict:
        """The root service's last word: {"id", "state", "message"} – {} if there is none."""
        last = (self.root.last() or {}) if self.supported else {}
        if not (isinstance(last.get("id"), str) and last.get("state") in ("running", "done", "failed")):
            return {}
        if last["state"] == "running":   # by our own watch: after a power cut, the clock of a Pi may jump by days
            if not self._runs or self._runs[0] != last["id"]:
                self._runs = last["id"], time.monotonic()
            if time.monotonic() - self._runs[1] > PATIENCE:
                return {**last, "state": "failed", "message": "Das Zurückspielen wurde unterbrochen."}
        return last

    def _adopt(self, last: dict) -> None:
        """data.json, „restored“: how it went – for the notice on the start page (Service._notice_views) –, and what is still
        to do."""
        note = {"id": last["id"], "at": time.time(), "failed": None, "created": None, "done": True, "wanted": {}, "steps": None,
                "trouble": {}, "left": []}
        if last["state"] == "failed":
            note["failed"] = _text(last.get("message")) or "Das hat nicht geklappt."
            log.warning("Das Zurückspielen hat nicht geklappt: %s", note["failed"])
        else:
            told = self._told()
            note.update(created=_time_text(told.get("created")), wanted=_wanted(told.get("wanted")), done=False)
            log.info("Die Sicherung%s ist zurückgespielt", f" vom {_stamp_text(note['created'])}" if note["created"] else "")
        with self.store.edit() as d:
            d["restored"] = note
        with suppress(OSError):
            os.unlink(self.root.folder / NOTE)

    def _told(self) -> dict:
        try:
            told = json.loads((self.root.folder / NOTE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return told if isinstance(told, dict) else {}

    def _go_on(self, note: dict) -> float:
        if not self._fresh:   # what the app knows of the programs is from before
            try:
                if self.zigbee.supported:
                    self.zigbee.refresh()
            except ActionError as exc:
                log.warning("Zurückspielen: %s", exc)
                return 20
            self._fresh = True
        missing = self._missing(note["wanted"])
        if note["steps"] is None:
            self._note(steps=missing)
        later = {*note["trouble"], *note["left"]}
        if "install" in later and "install" in missing:   # without its programs there is no Zigbee network
            later.add("setup")
        todo = [step for step in missing if step not in later]
        if not todo:
            if not set(missing) - set(note["left"]):
                self._note(done=True)
                if note["steps"]:
                    log.info("Zurückspielen: auch die Programme sind wieder da")
                return 30
            return 60   # someone may have done it by hand meanwhile
        step = todo[0]
        log.info("Zurückspielen: es fehlt noch: %s", STEPS[step])
        self._doing = step
        try:
            why = self._do(step, note["wanted"])
        finally:
            self._doing = None
        if not why and step in self._missing(note["wanted"]):   # else it would begin again and again
            why = "Danach fehlte es immer noch."
        if why and not self._halt.is_set():
            log.warning("Zurückspielen: %s – %s", STEPS[step], why)
            self._note(trouble={**self.store.data["restored"]["trouble"], step: why})
        return 0.0

    def _note(self, **more) -> None:
        with self.store.edit() as d:
            d["restored"].update(more)

    def _missing(self, wanted: dict) -> list[str]:
        """The programs that belong to the backup and are not set up here."""
        if not self.zigbee.supported:
            return []
        have = self.zigbee.view().get("programs") or {}

        def present(name: str) -> bool:
            there = ((have.get("thread") or {}).get("router") if name == "router" else have.get(name)) or {}
            return there.get("present") is True

        lacks = {"install": wanted.get("zigbee") and have.get("complete") is not True,
                 "setup": wanted.get("zigbee") and not present("service"),
                 **{step: wanted.get(step) and not present(step) for step in ("router", "matter", "camera")}}
        return [step for step in STEPS if lacks[step]]

    def _do(self, step: str, wanted: dict) -> str | None:
        """Has it set up, as its button would. Returns why it did not work."""
        orders: dict[str, Callable[[], dict]] = {
            "install": self.zigbee.install, "setup": lambda: self._set_up_zigbee(wanted["zigbee"]),
            "router": self.zigbee.set_up_router, "matter": self.zigbee.set_up_matter, "camera": self.zigbee.set_up_camera}
        while True:
            try:
                job = orders[step]()["zigbee"].get("job") or {}
                break
            except ActionError as exc:
                if exc.status != 409:
                    return str(exc)
            if self._halt.wait(WAIT) or step not in self._missing(wanted):   # something else is under way – maybe just this
                return None
        while step != "setup":   # that one has answered already
            now = self.zigbee.view().get("job") or {}
            if now.get("id") != job.get("id") or now.get("state") == "done":   # over – maybe something else runs by now
                break
            if now.get("state") == "failed":
                return _text(now.get("message")) or "Das hat nicht geklappt."
            if self._halt.wait(self.poll):
                break
        return None

    def _set_up_zigbee(self, network: dict) -> dict:
        """With the channel of then, the network and its paired devices stay. The stick is the one of then if it is plugged in –
        else the only one there is (install.py, zigbee_port)."""
        plugged = [port["id"] for port in (self.zigbee.view().get("programs") or {}).get("ports", [])]
        return self.zigbee.setup(network["channel"], network["port"] if network["port"] in plugged else None)

    def again(self) -> dict:
        """„Noch einmal versuchen“."""
        self._must_go_on()
        self._note(trouble={})
        self._wake.set()
        return {"restore": self.view()}

    def leave(self) -> dict:
        """„Weglassen“: what did not work is not wanted any more."""
        note = self._must_go_on()
        self._note(trouble={}, left=[*note["left"], *(step for step in STEPS if step in note["trouble"] or
                                                      step == "setup" and "install" in note["trouble"])])
        self._wake.set()
        return {"restore": self.view()}

    def _must_go_on(self) -> dict:
        note = self.store.data.get("restored")
        if not note or note["done"] or not note["trouble"]:
            raise ActionError("Es fehlt nichts mehr.", 409)
        return note

    # ------------------------------------------------------------------ for the page
    def view(self) -> dict:
        """For /api/state."""
        last, note = self._last(), self.store.data.get("restored") if self.supported else None
        known = bool(note) and note["id"] == last.get("id")
        why = None if known and note.get("ok") else note["failed"] if known else last.get("message")
        return {"supported": self.supported, "id": last.get("id"), "running": last.get("state") == "running",
                "failed": _text(why) if last.get("state") == "failed" else None,
                "steps": self._steps(note) if note and not note["done"] else []}

    def _steps(self, note: dict) -> list[dict]:
        """[{"what", "state": "waiting" | "running" | "done" | "failed" | "left", "why", "step", "steps", "progress"}]"""
        missing, doing = self._missing(note["wanted"]), self._doing
        job = (self.zigbee.view().get("job") or {}) if doing and doing != "setup" else {}
        return [{"what": STEPS[step], "why": note["trouble"].get(step),
                 "state": "running" if step == doing else "failed" if step in note["trouble"] else "left" if step in note["left"]
                 else "waiting" if step in missing else "done",
                 **{key: job.get(key) if step == doing else None for key in ("step", "steps", "progress")}}
                for step in note["steps"] or ()]

    def summary(self) -> str:
        """One line for the protocol (support.py)."""
        note = self.store.data.get("restored")
        if not note:
            return "noch nie"
        at = f"{datetime.fromtimestamp(note['at']):%d.%m. %H:%M}"
        if note["failed"]:
            return f"{at} NICHT GEKLAPPT: {note['failed']}"
        lacks = [f"{STEPS[step]} ({why})" for step, why in note["trouble"].items()]
        return f"{at}, die Sicherung vom {_stamp_text(note['created']) or '?'}" + (
            f" · FEHLT NOCH: {', '.join(lacks)}" if lacks else "" if note["done"] else " · Programme werden noch eingerichtet")


# ---------------------------------------------------------------------- what comes from outside, checked
def _head(source: BinaryIO) -> dict:
    """The first two lines of a locked file: {"created", "version", "kdf"}."""
    found = MAGIC.fullmatch(source.readline(64))
    if not found:
        raise ActionError("Das ist keine Sicherung von HoLiTherm. Die richtige Datei endet auf „.holitherm“.")
    if int(found[1]) != 1:
        raise ActionError("Diese Sicherung kommt von einer neueren Version von HoLiTherm. Bitte zuerst das Update machen.")
    try:
        head = json.loads(source.readline(4096))
        if fit_kdf(head["kdf"]):
            return head
    except (ValueError, KeyError, TypeError):
        pass
    raise ActionError("Die Datei ist beschädigt – sie lässt sich nicht öffnen.")


def _opened(value) -> dict:
    """What the root service says is in a backup, for the page."""
    if not (isinstance(value, dict) and isinstance(value.get("id"), str)):
        raise ActionError("Die Sicherung ließ sich nicht öffnen.", 502)
    return {"id": value["id"], "created": _time_text(value.get("created")), "version": _version(value.get("version")),
            "kind": _text(value.get("kind")), **{key: value.get(key) is True for key in ("same", "pin", "login")},
            **{key: value[key] if type(value.get(key)) is int else None
               for key in ("rooms", "plans", "cameras", "devices", "size")}}


def _wanted(value) -> dict:
    """The programs that were set up where the backup was made."""
    value = value if isinstance(value, dict) else {}
    network = value.get("zigbee") if isinstance(value.get("zigbee"), dict) else {}
    channel, port = network.get("channel"), network.get("port")
    return {"zigbee": {"channel": channel, "port": port if isinstance(port, str) else None} if type(channel) is int else None,
            **{name: value.get(name) is True for name in ("router", "matter", "camera")}}


def _text(value) -> str | None:
    return value[:400] if isinstance(value, str) and value else None


def _version(value) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"\d{1,4}(\.\d{1,4}){1,3}", value) else None


def _stamp(value) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp() if isinstance(value, str) else None
    except (ValueError, OverflowError):
        return None


def _time_text(value) -> str | None:
    return value if _stamp(value) is not None else None


def _stamp_text(value: str | None) -> str | None:
    stamp = _stamp(value)
    return None if stamp is None else f"{datetime.fromtimestamp(stamp):%d.%m.%Y, %H:%M} Uhr"
