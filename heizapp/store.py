"""Configuration file (one heater per line: IP and token) and the app's own data (data.json). Both are kept with the version
before (heizapp.files): a damaged file does not stop the app."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass

from . import files
from .coap import DEFAULT_PORT


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class HeaterConfig:
    host: str
    port: int
    token: str | None
    line: int


def load_config(path: str) -> tuple[list[HeaterConfig], str | None]:
    """heizungen.conf: "<IP oder Hostname>[:Port] [Token]" per line, '#' starts a comment – and whether the file was damaged
    (files.load: "vorher" or "nichts")."""
    saved = os.path.exists(path + files.BEFORE)   # by the app, which never leaves it empty
    if not os.path.exists(path) and not saved:
        raise ConfigError(f"Konfiguration {path} fehlt – Vorlage: heizungen.conf.example")

    def intact(text: str) -> str:   # a power cut leaves an empty file or zeros – a mistake in a line is something else
        if "\0" in text or saved and not text:
            raise ValueError("enthält Nullen" if text else "leer")
        return text

    text, trouble = files.load(path, intact)   # damaged, and no version before: no heater is better than no app
    if trouble:
        with suppress(OSError):   # there is a whole file again – unless the disk is full: then the next start does it
            files.write(path, text or "")
    entries: list[HeaterConfig] = []
    for number, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) > 2:
            raise ConfigError(f"{path}, Zeile {number}: erwartet „IP Token“, gefunden „{line}“")
        host, port = parts[0], DEFAULT_PORT
        if host.count(":") == 1:
            host, port_text = host.split(":")
            port = int(port_text)
        token = parts[1] if len(parts) == 2 else None
        entries.append(HeaterConfig(host, port, token, number))
    seen = set()
    for e in entries:
        if (e.host, e.port) in seen:
            raise ConfigError(f"{path}, Zeile {e.line}: {e.host} ist doppelt eingetragen")
        seen.add((e.host, e.port))
    return entries, trouble


def _object(text: str) -> dict:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("kein JSON-Objekt")
    return value


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class DataStore:
    """Rooms, plans and heater names, persisted as JSON. Thread-safe. Only who changes something waits for the disk: reading
    goes on meanwhile."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()    # guards the data …
        self._disk = threading.RLock()    # … and this one the file
        self._turn = self._saved = 0      # how often the data changed, and the change that is on the disk
        self.data = {"version": 1, "heaters": {}, "rooms": {}, "plans": {}, "sensors": {}, "plugs": {}}
        files.tidy(os.path.dirname(os.path.abspath(path)))
        kept, trouble = files.load(path, _object)
        self.data.update(kept or {})
        if trouble:
            self.damaged("settings", trouble)   # and there is a whole file again

    def damaged(self, what: str, left: str) -> None:
        """A file was damaged: the start page says so until someone taps „OK“ (Service._notice_views). A full disk is no reason
        not to start: then only this run knows of it."""
        with suppress(OSError), self.edit() as d:
            d.setdefault("damaged", {})[what] = {"at": time.time(), "left": left}

    def _save(self, turn: int, text: str) -> None:
        with self._disk:
            if turn <= self._saved:   # a later change was quicker – this one is in that file, too
                return
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            files.write(self.path, text, before=True)
            self._saved = turn

    @contextmanager
    def edit(self):
        """Change the data; when this is over, they are on the disk."""
        with self._lock:
            yield self.data
            self._turn += 1
            turn, text = self._turn, json.dumps(self.data, indent=1, ensure_ascii=False)
        self._save(turn, text)

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self.data))

    def copy(self, *keys: str):
        """A copy of one part of the data – data[keys[0]][keys[1]]… – or None if it is not there."""
        with self._lock:
            part = self.data
            for key in keys:
                part = part.get(key) if isinstance(part, dict) else None
            return json.loads(json.dumps(part))
