"""Updates per Knopf (Einrichtung › Protokoll und Update): die neueste freigegebene Version finden und einspielen lassen.

Die App hat keine Rechte am Programmordner. Für ein Update legt sie nur update-request.json in ihren
Datenordner. holitherm-update.path startet daraufhin als root das install.py der installierten
Version; das installiert nur eine Version, die der Betreuer mit freigeben.py freigegeben und
unterschrieben hat – geprüft mit den Schlüsseln der installierten Version. Welcher Code installiert
wird, kann die App also nicht bestimmen. Fortschritt und Ergebnis schreibt der Installer nach
update-status.json.

„Nach Updates suchen“ prüft die Freigabe schon vorher genauso (mit install.py dieser Version), damit
die App keine Version anbietet, die der Installer dann ablehnt.

Den Knopf gibt es nur, wenn HoLiTherm mit install.py eingerichtet ist: dessen systemd-Unit setzt
HEIZAPP_UPDATE_DIR. Auf GitHub wird nur gefragt, wenn jemand „Nach Updates suchen“ drückt.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import REPO_URL, __version__
from .service import ActionError

REPO = REPO_URL.removeprefix("https://github.com/")
BRANCH = "main"
REQUEST, STATUS, RELEASE_INFO = "update-request.json", "update-status.json", "release.json"
COMMIT = re.compile(r"[0-9a-f]{40}")
APP_ROOT = Path(__file__).resolve().parent.parent   # the installed release (…/releases/0004-0.2.0)
INSTALLER = Path(__file__).resolve().parent.parent / "install.py"   # how a release is checked
NOT_PICKED_UP = timedelta(minutes=2)   # the request should be gone within seconds
STALE = timedelta(minutes=20)          # "running" for longer: interrupted (the update service may run 15 min)
MAX_ANSWER = 1 << 20
log = logging.getLogger(__name__)
_installer_module = None


def installer():
    """install.py of this program, loaded once: the app checks a release exactly as the update will."""
    global _installer_module
    if _installer_module is None:
        spec = importlib.util.spec_from_file_location("holitherm_install", INSTALLER)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module   # as an import would (the documented recipe)
        spec.loader.exec_module(module)
        _installer_module = module
    return _installer_module


def _now() -> datetime:
    return datetime.now().astimezone()


def _when(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return when if when.tzinfo else when.astimezone()


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


class Updater:
    def __init__(self, folder: str | os.PathLike | None, app_root: Path = APP_ROOT,
                 opener: Callable = urllib.request.urlopen):
        self.folder = Path(folder) if folder else None
        self.app_root = Path(app_root)
        self.installed = self._read_installed(self.app_root)
        self._open = opener
        self._asked: datetime | None = None   # when this process placed a request
        self._lock = threading.Lock()

    @property
    def supported(self) -> bool:
        return self.folder is not None

    @staticmethod
    def _read_installed(app_root: Path) -> dict:
        try:
            info = json.loads((app_root / RELEASE_INFO).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = None
        info = info if isinstance(info, dict) else {}
        commit = info.get("commit")
        return {"version": __version__,
                "commit": commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None,
                "installed": info.get("installed") if isinstance(info.get("installed"), str) else None}

    # ------------------------------------------------------------------ GitHub
    def _get(self, url: str, headers: dict | None = None) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": f"HoLiTherm/{__version__}", **(headers or {})})
        with self._open(request, timeout=15) as res:
            data = res.read(MAX_ANSWER + 1)
        if len(data) > MAX_ANSWER:
            raise ValueError("Antwort zu groß")
        return data

    def check(self) -> dict:
        """The newest released version on GitHub, its signature checked, compared with the installed one.
        latest is None while nothing is released."""
        try:
            return self._check()
        except ActionError as exc:
            log.warning("Nach Updates suchen: %s", exc)
            raise

    def _fetch_release(self, files: tuple[str, str]) -> tuple[bytes, bytes] | None:
        """The release and its signature from the newest commit of main (None: nothing released yet)."""
        try:
            head = self._get(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}",
                             {"Accept": "application/vnd.github.sha"}).decode("ascii", "replace").strip()
            if not COMMIT.fullmatch(head):
                raise ValueError("keine Commit-Kennung in der Antwort")
            base = f"https://raw.githubusercontent.com/{REPO}/{head}"
            try:
                return self._get(f"{base}/{files[0]}"), self._get(f"{base}/{files[1]}")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    exc.close()
                    return None
                raise
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in (403, 429):
                raise ActionError("GitHub lässt gerade keine weitere Abfrage zu. "
                                  "Bitte in einer Stunde noch einmal versuchen.", 502) from exc
            raise ActionError(f"GitHub antwortet mit Fehler {exc.code}.", 502) from exc
        except (OSError, ValueError) as exc:   # no network, timeout, unexpected answer
            raise ActionError("GitHub ist nicht erreichbar – hat das Gerät Internet?", 502) from exc

    def _check(self) -> dict:
        check = installer()
        mine = self.installed
        found = self._fetch_release((check.RELEASE_FILE, check.RELEASE_SIG))
        if found is None:
            log.info("Nach Updates gesucht: installiert %s, auf GitHub ist noch keine Version freigegeben",
                     mine["version"])
            return {"installed": mine, "latest": None, "available": False, "supported": self.supported}
        text, sig = found
        try:
            key = check.check_release_signature(text, sig, self.app_root / check.RELEASE_KEYS)
            release = check.parse_release(text.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ActionError("Die Freigabe auf GitHub hat ein unbekanntes Format.", 502) from exc
        except check.ReleaseError as exc:
            if exc.detail:
                log.warning("ssh-keygen zur Freigabe: %s", exc.detail)
            raise ActionError(str(exc), 502) from exc
        latest = {"version": release["version"], "commit": release["commit"], "date": release["date"],
                  "message": release["text"], "key": key}
        have = check.version_key(mine["version"])
        available = have is None or check.version_key(release["version"]) > have
        log.info("Nach Updates gesucht: installiert %s (%s), freigegeben %s (%s, unterschrieben mit %s) – %s",
                 mine["version"], (mine["commit"] or "?")[:7], release["version"], release["commit"][:7], key,
                 "Update verfügbar" if available else "aktuell")
        return {"installed": mine, "latest": latest, "available": available, "supported": self.supported}

    # ------------------------------------------------------------------ request and status
    def start(self) -> dict:
        """Ask the installer for an update; it fetches and checks the newest released version itself."""
        if not self.supported:
            raise ActionError("Updates per Knopf gibt es nur, wenn HoLiTherm mit install.py auf dem "
                              "Raspberry Pi eingerichtet ist. Hier bitte von Hand aktualisieren.", 409)
        with self._lock:
            current = self.status()
            if current and current["state"] in ("waiting", "running"):
                raise ActionError("Das Update läuft schon.", 409)
            now = _now()
            tmp = self.folder / f".{REQUEST}.{secrets.token_hex(4)}.tmp"
            try:
                (self.folder / STATUS).unlink(missing_ok=True)   # from now on, any status is about this update
                tmp.write_text(json.dumps({"requested": _iso(now), "from": self.installed["version"],
                                           "from_commit": self.installed["commit"]}) + "\n", encoding="utf-8")
                os.replace(tmp, self.folder / REQUEST)
            except OSError as exc:
                tmp.unlink(missing_ok=True)
                raise ActionError(f"Das Update ließ sich nicht anstoßen ({exc.strerror}).", 500) from exc
            self._asked = now
        log.info("Update angestoßen (installiert: %s) – der Dienst auf dem Pi holt die neueste freigegebene Version",
                 self.installed["version"])
        return {"message": "Update gestartet.", "update": self.status()}

    def status(self) -> dict | None:
        """The update in progress or the last one, as the installer reports it (None: nothing to show)."""
        if not self.folder:
            return None
        now = _now()
        try:
            requested = datetime.fromtimestamp((self.folder / REQUEST).stat().st_mtime).astimezone()
        except OSError:
            requested = None
        if requested is not None:   # placed, not yet picked up by holitherm-update.path
            if now - requested > NOT_PICKED_UP:
                return {"state": "failed", "started": _iso(requested),
                        "message": "Der Update-Dienst auf dem Pi reagiert nicht. Bitte einmal den "
                                   "Installationsbefehl per SSH ausführen (siehe Anleitung)."}
            return {"state": "waiting", "started": _iso(requested)}
        try:
            info = json.loads((self.folder / STATUS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = None
        if not isinstance(info, dict):
            if self._asked is None:
                return None
            if now - self._asked > NOT_PICKED_UP:   # picked up, but the installer never reported back
                return {"state": "failed", "started": _iso(self._asked),
                        "message": "Das Update hat nicht begonnen. Meldungen: journalctl -u holitherm-update"}
            return {"state": "waiting", "started": _iso(self._asked)}   # picked up a moment ago
        result = {key: info.get(key) if isinstance(info.get(key), str) else None
                  for key in ("state", "started", "finished", "from", "to", "message")}
        if result["state"] not in ("running", "done", "failed"):
            return None
        started = _when(result["started"])
        if result["state"] == "running" and (started is None or now - started > STALE):
            result.update(state="failed", message="Das Update wurde unterbrochen (Strom weg oder Neustart?).")
        return result
