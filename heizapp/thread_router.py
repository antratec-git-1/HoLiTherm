"""Der Thread-Router (Einrichtung › Verbindungen › Matter › Thread-Router): steht sein Funknetz, und wie oft fällt es aus?

Der Thread-Router ist ein eigenes Programm auf dem Pi (OpenThread Border Router). Über den Thread-Stick spannt er das
Funknetz für Matter-Geräte mit Thread auf und verbindet es mit dem Heimnetz. Einrichten, starten, anhalten und entfernen
lässt ihn die App über den root-Dienst (heizapp.zigbee, Aktionen router, router-start, router-stop und router-remove).

Hier sieht sie nur nach: Alle paar Sekunden fragt sie den Router über seinen Anschluss rest.sock im Ordner
HEIZAPP_THREAD_DIR (auf dem Pi /run/holitherm-thread), was er in seinem Funknetz ist. „leader“, „router“ oder „child“
heißt: Das Netz steht. Stand es und steht es dann zweimal hintereinander nicht, ist das ein Aussetzer. Gezählt wird nur,
solange der Router laufen soll und niemand an ihm arbeitet. Die Aussetzer stehen mit Uhrzeit, Dauer und Art in
thread-router.json neben data.json – so sieht man nach ein paar Tagen, ob Stick und Firmware taugen, bevor Geräte
daran hängen. Fängt der Router einen Absturz des Sticks sofort auf, steht das Netz weiter; das zählt der Router selbst
(der root-Dienst liest es aus, siehe „counters“ in install.py).
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
from datetime import datetime
from pathlib import Path

from . import logs

log = logging.getLogger(__name__)
SOCKET = "rest.sock"
UP = ("leader", "router", "child")         # what the router is while its radio network stands
KINDS = ("network", "silent", "restart")   # what a drop-out was: network gone, no answer, program started anew – the last says most
WORDS = {"network": "das Funknetz war weg", "silent": "keine Antwort", "restart": "das Programm hat neu gestartet"}
LOOK, CLOSER = 5.0, 2.0    # seconds between two looks – and while the network does not stand
ANSWER = 4.0               # seconds the router has to answer
KEEP, SHOWN = 100, 10      # drop-outs that are kept, and shown at the page, one by one – all are counted
MAX_ANSWER = 1 << 16
DATASET = re.compile(r"(?:[0-9A-Fa-f]{2}){20,254}")   # the access to the network, as Thread writes it


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class _Link(http.client.HTTPConnection):
    """HTTP over a socket that is a file."""

    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class ThreadRouter:
    def __init__(self, folder: str | os.PathLike | None, path: str | os.PathLike | None = None):
        self.folder = Path(folder) if folder else None   # where the router's sockets are while it runs
        self._path = Path(path) if path else None        # the drop-outs
        self.meant = lambda: False   # is it set up, switched on, and nobody works on it? – heizapp.zigbee knows
        self.look, self.closer, self.answer = LOOK, CLOSER, ANSWER
        self._lock = threading.Lock()            # guards the fields below
        self._role: str | None = None            # what the router said last; None: nothing
        self._stood = False                      # the network stood, since the app or the router started
        self._missing: tuple | None = None       # the first look at which it did not: (when, monotonic; when; kind)
        self._open: dict | None = None           # the drop-out going on
        self._kept = self._read()
        self._ended, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.folder and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="thread-router", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._ended.set()
        self._wake.set()

    def wake(self) -> None:
        """Look now – something was done with the router."""
        self._wake.set()

    def forget(self) -> None:
        """The router is removed: its drop-outs go with it."""
        with self._lock:
            self._role, self._stood, self._missing, self._open = None, False, None, None
            self._kept = {"since": None, "count": 0, "outages": []}
            if self._path:
                self._path.unlink(missing_ok=True)

    def view(self) -> dict | None:
        """For the page: {"state" (None: no answer), "up", "since" (counting since), "count", "out" (a drop-out is going
        on), "outages" (the newest first: {"at", "seconds" (None: how long is not known), "kind"})}."""
        if not self.folder:
            return None
        with self._lock:
            return {"state": self._role, "up": self._role in UP, "since": self._kept["since"],
                    "count": self._kept["count"], "out": self._open is not None,
                    "outages": [dict(item) for item in reversed(self._kept["outages"][-SHOWN:])]}

    def summary(self) -> str:
        """One line for „Protokoll speichern“."""
        view = self.view()
        if view is None or not view["since"]:
            return f"Zustand {(view or {}).get('state') or 'keine Antwort'}"
        last = view["outages"][0] if view["outages"] else None
        return (f"Zustand {view['state'] or 'keine Antwort'} · {view['count']} Aussetzer seit {view['since']}"
                + (f" (zuletzt {last['at']}, {'Dauer unbekannt' if last['seconds'] is None else str(last['seconds']) + ' s'}, "
                   f"{WORDS[last['kind']]})" if last else ""))

    def dataset(self) -> str | None:
        """The access to the router's radio network, for the Matter program on this Pi (heizapp.matter_net): with it a new
        Thread device finds the network. It holds the network's key: never shown, never logged. None: there is none."""
        if not self.folder:
            return None
        link = _Link(str(self.folder / SOCKET), self.answer)
        try:
            link.request("GET", "/node/dataset/active", headers={"Accept": "text/plain"})
            answer = link.getresponse()
            text = answer.read(MAX_ANSWER).decode("ascii", "replace").strip() if answer.status == 200 else ""
        except (OSError, http.client.HTTPException):
            return None
        finally:
            link.close()
        if not DATASET.fullmatch(text):
            return None
        logs.keep_secret(text)
        return text

    # ------------------------------------------------------------------ looking
    def _run(self) -> None:
        while not self._ended.is_set():
            try:
                self._step()
            except Exception:  # a background look must never take the app down
                log.exception("Thread-Router: Fehler beim Nachsehen")
            with self._lock:
                closer = self._missing is not None or (self._role is not None and self._role not in UP)
            self._wake.wait(self.closer if closer else self.look)
            self._wake.clear()

    def _step(self) -> None:
        meant = self.meant()
        role, wrong = self._ask() if meant else (None, None)
        now = time.monotonic()
        with self._lock:
            self._role = role
            if not meant or role in UP:
                if self._open is not None:
                    self._close(now)
                self._missing = None
                self._stood = meant   # stopped, worked on or not there: the next network is a new beginning
                if meant and not self._kept["since"]:
                    self._kept["since"] = _now()
                    self._save()
                    log.info("Thread-Router: Das Funknetz steht – ab jetzt zählen die Aussetzer")
            elif self._stood:
                if self._missing is None:   # one look may go wrong: the next one decides
                    self._missing = (now, _now(), wrong)
                    return
                kind = max(wrong, (self._open or {}).get("kind") or self._missing[2], key=KINDS.index)
                if self._open is None:
                    self._open = {"at": self._missing[1], "seconds": None, "kind": kind}
                    self._kept["count"] += 1
                    self._kept["outages"] = [*self._kept["outages"], self._open][-KEEP:]
                    self._save()
                    log.info("Thread-Router: Aussetzer seit %s (%s)", self._open["at"], WORDS[kind])
                self._open["kind"] = kind

    def _close(self, now: float) -> None:
        """The network stands again (call with the lock held)."""
        self._open["seconds"] = max(round(now - self._missing[0]), 1)
        log.info("Thread-Router: wieder da nach %d Sekunden (%s)", self._open["seconds"], WORDS[self._open["kind"]])
        self._open = None
        self._save()

    def _ask(self) -> tuple[str | None, str | None]:
        """What the router is in its radio network (None: no answer) and what is wrong, if anything (one of KINDS)."""
        link = _Link(str(self.folder / SOCKET), self.answer)
        try:
            link.request("GET", "/node/state")
            answer = link.getresponse()
            role = json.loads(answer.read(MAX_ANSWER)) if answer.status == 200 else None
        except (FileNotFoundError, ConnectionRefusedError):   # its program is not there: it is just starting again
            return None, "restart"
        except (OSError, ValueError, http.client.HTTPException):
            return None, "silent"
        finally:
            link.close()
        if not (isinstance(role, str) and role.isascii() and role.isalpha() and len(role) <= 20):
            return None, "silent"
        return role, None if role in UP else "network"

    # ------------------------------------------------------------------ the file
    def _read(self) -> dict:
        kept = {"since": None, "count": 0, "outages": []}
        try:
            saved = json.loads(self._path.read_text(encoding="utf-8")) if self._path else {}
        except FileNotFoundError:
            return kept
        except (OSError, ValueError) as exc:
            log.warning("Thread-Router: %s lässt sich nicht lesen (%s)", self._path, exc)
            return kept
        if not isinstance(saved, dict):
            return kept
        if isinstance(saved.get("since"), str):
            kept["since"] = saved["since"][:40]
        for item in saved.get("outages") if isinstance(saved.get("outages"), list) else []:
            if isinstance(item, dict) and isinstance(item.get("at"), str) and item.get("kind") in KINDS:
                seconds = item.get("seconds")
                kept["outages"].append({"at": item["at"][:40], "kind": item["kind"],   # None: the app ended before it did
                                        "seconds": seconds if isinstance(seconds, int) else None})
        count = saved.get("count")
        kept["count"] = max(count if isinstance(count, int) else 0, len(kept["outages"]))
        return kept

    def _save(self) -> None:
        if not self._path:
            return
        tmp = self._path.with_name(f".{self._path.name}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_text(json.dumps(self._kept, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            log.warning("Thread-Router: Die Aussetzer ließen sich nicht speichern (%s)", exc.strerror)
