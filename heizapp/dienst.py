"""Aufträge an die root-Dienste des Pi: Was die App nicht selbst darf, erledigt install.py für sie.

Die App legt ihren Auftrag als Datei in ihren Datenordner (z. B. backup-request.json). Eine systemd-Unit wartet genau darauf und
startet den Dienst. Der nimmt die Datei weg, erledigt den Auftrag und schreibt daneben, wie es ausging (backup-status.json).
Jeder Auftrag trägt eine Nummer, damit die Antwort sicher zu ihm gehört.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

from .service import ActionError

PICKUP = 15.0          # seconds: by then the root service has taken the order (it starts within a second)
ANSWER = 120.0         # seconds until its answer
MAX_STATUS = 1 << 16


class RootJob:
    """One of these services, from the app's side."""

    def __init__(self, folder: str | os.PathLike | None, request: str, status: str, what: str, poll: float = 0.25):
        self.folder = Path(folder) if folder else None   # None: the app was not set up with install.py
        self.request, self.status, self.what = request, status, what   # what: „Der Dienst für <what> reagiert nicht.“
        self.poll, self.pickup, self.answer = poll, PICKUP, ANSWER

    @property
    def supported(self) -> bool:
        return self.folder is not None

    def order(self, action: str, answer: float | None = None, until: tuple[str, ...] = ("done", "failed"), **more) -> dict:
        """Place an order and wait for the answer: the service's status with one of the states until. ActionError: there is none.
        answer: how many seconds to wait for it."""
        rid = secrets.token_hex(8)
        self._place({"id": rid, "action": action, **more})
        start = time.monotonic()
        while True:
            status = self.last()
            if status and status.get("id") == rid and status.get("state") in until:
                return status
            waited = time.monotonic() - start
            if waited > self.pickup and self._withdraw(rid):
                raise ActionError(f"Der Dienst für {self.what} reagiert nicht. Bitte den Pi einmal neu starten; hilft das nicht, "
                                  "den Installationsbefehl noch einmal per SSH ausführen.", 503)
            if waited > (self.answer if answer is None else answer):
                raise ActionError(f"Der Dienst für {self.what} hat nicht rechtzeitig geantwortet.", 504)
            time.sleep(self.poll)

    def last(self) -> dict | None:
        """What the service wrote last – also an answer to an earlier order."""
        try:
            with open(self.folder / self.status, "rb") as fh:
                data = fh.read(MAX_STATUS + 1)
            status = json.loads(data) if len(data) <= MAX_STATUS else None
        except (OSError, ValueError):
            return None
        return status if isinstance(status, dict) else None

    def _place(self, order: dict) -> None:
        """The order, written as a new file (0600) and renamed into place."""
        tmp = self.folder / f".{self.request}.{secrets.token_hex(4)}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(order, fh)
            os.replace(tmp, self.folder / self.request)
        except OSError as exc:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise ActionError(f"Die Anfrage an den Dienst für {self.what} ließ sich nicht ablegen ({exc.strerror}).",
                              500) from exc

    def _withdraw(self, rid: str) -> bool:
        """Take our order back if the service has not picked it up. True if it was still there."""
        path = self.folder / self.request
        try:
            placed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(placed, dict) or placed.get("id") != rid:
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True
