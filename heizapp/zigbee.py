"""Zigbee (Einrichtung › Zigbee): die Zusatzprogramme für die SONOFF-Thermostate, das Zigbee-Netz, Geräte anlernen.

Die Thermostate funken mit Zigbee. Dafür braucht der Pi drei Programme: Zigbee2MQTT (spricht über den USB-Stick mit
den Thermostaten), Mosquitto (reicht die Nachrichten zwischen Zigbee2MQTT und dieser App weiter) und Node.js (darauf
läuft Zigbee2MQTT). Die App darf am System nichts ändern. Sie legt nur zigbee-request.json in ihren Datenordner, darin
steht eine Aktion (ZIGBEE_ACTIONS in install.py) – bei „setup“ dazu der Funkkanal und der Stick, bei „thread“ der
Stick –, und holitherm-zigbee.path startet daraufhin als root „install.py --zigbee“. Welche Versionen das lädt,
steht fest in install.py; jede Datei wird nach dem Laden geprüft. Fortschritt und Ergebnis schreibt es nach
zigbee-status.json, am Ende immer mit dem Stand der Programme und des Dienstes von Zigbee2MQTT.

Läuft Zigbee2MQTT, redet die App über Mosquitto direkt mit ihm (heizapp.zigbee_net): Geräte suchen und entfernen, ab
0.5.17 auch das Funknetz prüfen. Ein Gerät mit Batterie, das Zigbee2MQTT schon kennt und das neu angelernt wird, lässt
die App gleich danach neu einrichten: Es hat dabei vergessen, was es melden soll – ein Schalter auch, wem er seine
Tastendrücke sagt –, und Zigbee2MQTT richtet von selbst nur neue Geräte ein.

„Zigbee neu starten“ (Aktion restart) startet Zigbee2MQTT in einem Zug neu – das setzt auch den Stick zurück. Die App
tut das auch von selbst, wenn der Stick in einer Stunde viele Nachrichten als veraltet verworfen hat: So war es am
29.11.2026, nachdem eine Lampe neu angelernt war – sie schaltete, aber ihre Antworten kamen nie an. Der Stick zählt
das nur einmal in der Stunde. Darum fragt die App ab 0.5.2 jede neu angelernte Lampe und Steckdose gleich nach der
Suche einmal nach ihrem Zustand; antwortet sie zweimal nicht, startet Zigbee2MQTT sofort von selbst neu, und die App
fragt danach noch einmal.

„Stick-Firmware aufspielen“ (Aktion firmware, ab 0.5.3) bringt die Firmware des Zigbee-Sticks auf den neuesten Stand.
Welche das ist, schaut der root-Dienst ab 0.5.4 in der Firmware-Liste des Herstellers nach (bisher nur für den SONOFF
Dongle Plus MG24): die neueste stabile, die Zigbee2MQTT schon kennt – höchstens zweimal am Tag und noch einmal direkt vor
dem Aufspielen. Die Firmware, die der Stick hat, nennt Zigbee2MQTT (bridge/info, heizapp.zigbee_net); die Seite
vergleicht beide und bietet das Aufspielen nur an, wenn die Liste eine neuere hat. Der root-Dienst lädt die Datei, prüft
sie (Größe und SHA-256 aus der Liste), hält Zigbee2MQTT an, spielt sie über die serielle Leitung des Sticks auf und
startet Zigbee2MQTT wieder – zwei bis drei Minuten, die Seite verfolgt das wie eine Installation. Die angelernten Geräte
bleiben im Netz.

„Als Thread-Stick einrichten“ (Aktion thread, ab 0.5.8) gibt einem zweiten Stick die Thread-Firmware, „Thread-Router
einrichten“ (Aktion router, ab 0.5.19) startet den Router, der über ihn das Funknetz für Matter-Geräte mit Thread
aufspannt. Sein Programm bringt HoLiTherm mit, geladen wird dafür nichts. router-start, router-stop und router-remove
starten, stoppen und entfernen ihn; ob sein Netz steht, sieht die App selbst nach (heizapp.thread_router).

„Matter-Programm einrichten“ (Aktion matter, ab 0.5.20) lädt das Programm, das Matter-Geräte anlernt und schaltet, und
startet es – auch ohne Zigbee und ohne Thread-Stick. matter-start, matter-stop und matter-remove starten, stoppen und
entfernen es. Mit ihm redet die App selbst (heizapp.matter_net): Anlernen, Entfernen, alle Befehle an die Geräte.

„Kamera-Programm einrichten“ (Aktion camera, ab 0.5.25) lädt das Programm, das das Livebild einer Kamera holt, und startet
es – unabhängig von allem anderen hier. camera-start, camera-stop und camera-remove starten, stoppen und entfernen es. Mit
ihm redet die App selbst (heizapp.kamera).

Den Reiter gibt es nur, wenn HoLiTherm mit install.py eingerichtet ist: dessen systemd-Unit setzt
HEIZAPP_ZIGBEE_DIR.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from .funknetz import PI
from .kamera import Program
from .matter_net import MatterNet
from .service import ActionError
from .thread_router import ThreadRouter
from .zigbee_net import FINE_STEP, IEEE, ZigbeeNet

log = logging.getLogger(__name__)
REQUEST, STATUS = "zigbee-request.json", "zigbee-status.json"
PARTS = ("node", "pnpm", "zigbee2mqtt")
PHASES = ("check", "mosquitto", "node", "pnpm", "zigbee2mqtt", "dependencies", "build", "finish", "remove",
          "firmware-load", "firmware-stop", "firmware-enter", "firmware-write", "firmware-check", "firmware-start",
          "router-check", "router-program", "router-start", "router-channel", "router-network", "router-wait",
          "matter-check", "matter-bluetooth", "matter-node", "matter-program", "matter-start",
          "camera-check", "camera-program", "camera-start")
PICKUP = 15.0              # seconds: by then the root service has taken the request (it starts within a second)
ANSWER = 90.0              # seconds for „status“
TIMES = {"install": 65 * 60.0, "remove": 10 * 60.0,   # systemd stops the root service after 60 minutes …
         "firmware": 20 * 60.0, "thread": 20 * 60.0,   # … a stick's firmware takes two to three …
         "router": 10 * 60.0,                           # … the Thread router half a minute …
         "matter": 45 * 60.0,                           # … the Matter program some minutes, more with a slow line …
         "camera": 20 * 60.0}                           # … the camera program (5 MB) seconds
ROUTER_WORK = ("thread", "router", "router-start", "router-stop", "router-remove")   # while one of these goes on, a
                                                                                     # network that does not stand is no drop-out
RESTART_WAIT = 120.0       # seconds Zigbee2MQTT has after „Zigbee neu starten“ to be back (it sets the stick back first)
RESTART_GAP = 5 * 60.0     # seconds between two restarts asked for at the page – anyone there may ask, without PIN
AUTO_GAP = 6 * 3600.0      # seconds at least between two restarts the app does by itself
FRAME_COUNTER = 21         # the stick's counter of messages it threw away as old (Ember: NWK_FRAME_COUNTER_FAILURE) …
FRAME_FAILURES = 50        # … this many in one hour (else 0 to a few): the app starts Zigbee2MQTT anew by itself
PAIRED_SETTLE = 10.0       # seconds after the search (and the last interview) before the app asks a new lamp or plug …
PAIRED_ANSWER = 15.0       # … and how long it has to answer, each of two times
PAIRED_WAIT = 2 * 3600.0   # seconds the app waits at most for a search or a firmware update to end before it asks
AGAIN_SETTLE = 3.0         # seconds after a known device was paired again before the app has it set up …
AGAIN_WAIT = 15 * 60.0     # … and how long it waits, if that failed, for the device to speak again – it is awake then
COUNTED = "Der Zigbee-Stick hatte viele Nachrichten verworfen."   # why it started anew by itself, for the page …
UNANSWERED = "Ein neues Gerät hat nicht geantwortet."            # … in the other case
MAX_STATUS = 1 << 20
BUSY = {"install": "Die Zigbee-Programme werden gerade installiert – das dauert eine Weile.",
        "remove": "Die Zigbee-Programme werden gerade entfernt – bitte einen Moment warten.",
        "status": "Einen Moment bitte – der Pi wird gerade gefragt.",
        "setup": "Zigbee wird gerade eingerichtet – einen Moment bitte.",
        "start": "Zigbee2MQTT wird gerade gestartet – einen Moment bitte.",
        "stop": "Zigbee2MQTT wird gerade angehalten – einen Moment bitte.",
        "restart": "Zigbee startet gerade neu – einen Moment bitte.",
        "firmware": "Die Firmware des Zigbee-Sticks wird gerade aufgespielt – das dauert zwei bis drei Minuten. Bitte "
                    "den Stick so lange nicht abziehen.",
        "thread": "Der Thread-Stick wird gerade eingerichtet – das dauert zwei bis drei Minuten. Bitte den Stick so "
                  "lange nicht abziehen.",
        "router": "Der Thread-Router wird gerade eingerichtet – das dauert etwa eine halbe Minute.",
        "router-start": "Der Thread-Router wird gerade gestartet – einen Moment bitte.",
        "router-stop": "Der Thread-Router wird gerade angehalten – einen Moment bitte.",
        "router-remove": "Der Thread-Router wird gerade entfernt – einen Moment bitte.",
        "matter": "Das Matter-Programm wird gerade eingerichtet – das dauert ein paar Minuten.",
        "matter-start": "Das Matter-Programm wird gerade gestartet – einen Moment bitte.",
        "matter-stop": "Das Matter-Programm wird gerade angehalten – einen Moment bitte.",
        "matter-remove": "Das Matter-Programm wird gerade entfernt – einen Moment bitte.",
        "camera": "Das Kamera-Programm wird gerade eingerichtet – das dauert etwa eine Minute.",
        "camera-start": "Das Kamera-Programm wird gerade gestartet – einen Moment bitte.",
        "camera-stop": "Das Kamera-Programm wird gerade angehalten – einen Moment bitte.",
        "camera-remove": "Das Kamera-Programm wird gerade entfernt – einen Moment bitte."}
FAILED = {"status": "Das Nachsehen hat nicht geklappt.", "setup": "Das Einrichten hat nicht geklappt.",
          "start": "Das Starten hat nicht geklappt.", "stop": "Das Anhalten hat nicht geklappt.",
          "restart": "Der Neustart hat nicht geklappt.", "router-start": "Das Starten hat nicht geklappt.",
          "router-stop": "Das Anhalten hat nicht geklappt.", "router-remove": "Das Entfernen hat nicht geklappt.",
          "matter-start": "Das Starten hat nicht geklappt.", "matter-stop": "Das Anhalten hat nicht geklappt.",
          "matter-remove": "Das Entfernen hat nicht geklappt.", "camera-start": "Das Starten hat nicht geklappt.",
          "camera-stop": "Das Anhalten hat nicht geklappt.", "camera-remove": "Das Entfernen hat nicht geklappt."}
WHAT = {"install": "Installation", "remove": "Entfernen", "firmware": "Stick-Firmware",   # the jobs, for the log
        "thread": "Thread-Stick", "router": "Thread-Router", "matter": "Matter-Programm", "camera": "Kamera-Programm"}
INTERRUPTED = {   # a job that was still running when the Pi started anew (or the power was gone)
    "install": "Die Installation wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal „Installieren“ "
               "drücken.",
    "remove": "Das Entfernen wurde unterbrochen. Bitte noch einmal „Entfernen“ drücken.",
    "firmware": "Das Aufspielen der Stick-Firmware wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal "
                "„Stick-Firmware aufspielen“ drücken.",
    "thread": "Das Einrichten des Thread-Sticks wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal „Als "
              "Thread-Stick einrichten“ drücken.",
    "router": "Das Einrichten des Thread-Routers wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal "
              "„Thread-Router einrichten“ drücken.",
    "matter": "Das Einrichten des Matter-Programms wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal "
              "„Matter-Programm einrichten“ drücken.",
    "camera": "Das Einrichten des Kamera-Programms wurde unterbrochen (Neustart oder Strom weg?). Bitte noch einmal "
              "„Kamera-Programm einrichten“ drücken."}
VERSION = re.compile(r"[0-9][0-9A-Za-z.+~:-]{0,40}")
PORT = re.compile(r"[\w.:+-]{1,200}")
# the stick's name under /dev/serial/by-id, e.g. usb-SONOFF_SONOFF_Dongle_Plus_MG24_…-if00-port0
STICK = re.compile(r"sonoff|zigbee|dongle|mg24|efr32|ember|itead", re.I)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _text(value, limit: int = 200) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _number(value, low: int, high: int) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _version(value) -> str | None:
    return value if isinstance(value, str) and VERSION.fullmatch(value) else None


def _boot_time() -> float | None:
    """When this computer started (Linux); None elsewhere."""
    try:
        with open("/proc/uptime", encoding="ascii") as fh:
            return time.time() - float(fh.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _interrupted(started: str | None, limit: float) -> bool:
    """A job that began before the Pi was last started, or longer ago than it may take, is not running any more."""
    try:
        at = datetime.fromisoformat(started).timestamp() if started else None
    except ValueError:
        at = None
    if at is None:
        return True
    boot = _boot_time()
    return time.time() - at > limit or (boot is not None and at < boot - 5)


def _programs(value) -> dict | None:
    """The programs as the root service reported them – only what the page shows."""
    if not isinstance(value, dict):
        return None

    def obj(item) -> dict:
        return item if isinstance(item, dict) else {}

    installed, wanted = obj(value.get("installed")), obj(value.get("wanted"))
    have = {part: _version(installed.get(part)) for part in PARTS}
    want = {part: _version(wanted.get(part)) for part in PARTS}
    complete = value.get("complete") is True and all(have.values())
    mosquitto, service, network = obj(value.get("mosquitto")), obj(value.get("service")), obj(value.get("network"))
    stick = obj(value.get("stick_firmware"))   # the newest firmware for Zigbee2MQTT's stick, as its maker's list says
    thread = obj(value.get("thread"))          # the Thread stick, and the sticks that could become it
    port = network.get("port")
    ports = []
    for item in value.get("ports") if isinstance(value.get("ports"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and PORT.fullmatch(item["id"]):
            device = item.get("device")
            ports.append({"id": item["id"], "stick": bool(STICK.search(item["id"])),
                          "device": device if isinstance(device, str) and re.fullmatch(r"tty\w{1,20}", device) else None})
    return {"arch": _text(value.get("arch"), 20), "arch_ok": value.get("arch_ok") is True,
            "free_mb": _number(value.get("free_mb"), 0, 1 << 40), "installed": have, "wanted": want,
            "complete": complete, "current": complete and all(want.values()) and have == want,
            "mosquitto": {"version": _version(mosquitto.get("version")), "active": mosquitto.get("active") is True},
            "service": {"present": service.get("present") is True, "enabled": service.get("enabled") is True,
                        "active": service.get("active") is True, "failed": service.get("failed") is True,
                        "restarts": _number(service.get("restarts"), 0, 1 << 30) or 0,
                        "log": _text(service.get("log"), 4000)},
            "network": {"configured": network.get("configured") is True,
                        "channel": _number(network.get("channel"), 11, 26),
                        "port": port if isinstance(port, str) and PORT.fullmatch(port) else None,
                        "devices": _number(network.get("devices"), 0, 1 << 20) or 0},
            "ports": ports[:8],
            "stick_firmware": {"model": _text(stick.get("model"), 80), "version": _version(stick.get("version")),
                               "checked": _text(stick.get("checked"), 40), "error": _text(stick.get("error"), 300)}
            if _text(stick.get("model"), 80) else None,
            "thread": _thread(thread) if thread else None, "matter": _matter(value.get("matter")),
            "camera": _camera(value.get("camera"))}


def _thread(value: dict) -> dict | None:
    """The Thread stick as the root service reported it: {"port" (None while there is none), "plugged", "firmware",
    "at", "candidates" (sticks that could become it), "model", "newest" (in its maker's list), "checked", "error",
    "router" (the Thread router on it, _router; None while there is no Thread stick)}."""
    port, candidates = value.get("port"), value.get("candidates")
    port = port if isinstance(port, str) and PORT.fullmatch(port) else None
    found = [item for item in candidates if isinstance(item, str) and PORT.fullmatch(item)][:4] \
        if isinstance(candidates, list) else []
    if not port and not found:
        return None
    return {"port": port, "plugged": port is not None and value.get("plugged") is True,
            "firmware": _version(value.get("firmware")), "at": _text(value.get("at"), 40), "candidates": found,
            "model": _text(value.get("model"), 80), "newest": _version(value.get("newest")),
            "checked": _text(value.get("checked"), 40), "error": _text(value.get("error"), 300),
            "router": _router(value.get("router")) if port else None}


def _router(value) -> dict | None:
    """The Thread router as the root service reported it: whether this Pi can have it ("arch_ok"), its service, its stick
    ("port"), its radio network ("name", "channel") and how often the stick failed it since the Pi's last start."""
    if not isinstance(value, dict):
        return None
    port, counters = value.get("port"), value.get("counters")
    return {**{key: value.get(key) is True for key in ("arch_ok", "present", "enabled", "active", "failed")},
            "restarts": _number(value.get("restarts"), 0, 1 << 30) or 0, "log": _text(value.get("log"), 4000),
            "version": _version(value.get("version")), "name": _text(value.get("name"), 32),
            "port": port if isinstance(port, str) and PORT.fullmatch(port) else None,
            "channel": _number(value.get("channel"), 11, 26),
            "counters": {key: _number(counters.get(key), 0, 1 << 32) or 0
                         for key in ("timeouts", "resets", "restored", "errors")} if isinstance(counters, dict) else None}


def _extra(value: dict) -> dict:
    """A program set up on its own (Matter, cameras) as the root service reported it: whether this Pi can have it
    ("arch_ok"), its service, its version, whether HoLiTherm brings a newer one ("outdated"), what setting it up loads and
    needs."""
    return {**{key: value.get(key) is True for key in ("arch_ok", "present", "enabled", "active", "failed", "outdated")},
            "restarts": _number(value.get("restarts"), 0, 1 << 30) or 0, "log": _text(value.get("log"), 4000),
            "version": _version(value.get("version")), "wanted": _version(value.get("wanted")),
            "load_mb": _number(value.get("load_mb"), 0, 1 << 20), "free_mb": _number(value.get("free_mb"), 0, 1 << 40),
            "need_mb": _number(value.get("need_mb"), 0, 1 << 20)}


def _matter(value) -> dict | None:
    """The Matter program, and whether the Pi has Bluetooth. None: an install.py before 0.5.20 answered."""
    return {**_extra(value), "bluetooth": value.get("bluetooth") is True} if isinstance(value, dict) else None


def _camera(value) -> dict | None:
    """The camera program. None: an install.py before 0.5.25 answered."""
    return _extra(value) if isinstance(value, dict) else None


class Zigbee:
    def __init__(self, folder: str | os.PathLike | None, poll: float = 0.25, router: ThreadRouter | None = None,
                 matter: MatterNet | None = None, camera: Program | None = None, kept: str | os.PathLike | None = None):
        self.folder = Path(folder) if folder else None
        self.poll, self.pickup, self.answer, self.times = poll, PICKUP, ANSWER, dict(TIMES)
        self._lock = threading.Lock()                 # guards the fields below
        self._free = threading.Condition(self._lock)  # signalled when a request is answered
        self._doing: str | None = None   # "status" | "install" | "remove" – one request at a time …
        self._owner: str | None = None   # … namely this one (request id)
        self._job: dict | None = None    # the installation or removal under way, or the last one
        self._info: dict | None = None   # the programs, as last reported …
        self._at: str | None = None      # … at this time
        self._error: str | None = None   # why the last look at the Pi failed
        self._adopted = False            # a job from before a restart of the app is followed by start()
        self.restart_wait = RESTART_WAIT
        self._restart_lock = threading.Lock()   # one „Zigbee neu starten“ at a time
        self._asked_restart: float | None = None   # when the last restart asked for at the page began (monotonic) …
        self._auto_restart: float | None = None    # … and the last one the app did by itself
        self._restarted: dict | None = None        # how the last restart went: {at, auto, why, ok, message}
        self.paired_settle, self.paired_answer = PAIRED_SETTLE, PAIRED_ANSWER
        self.again_settle, self.again_wait = AGAIN_SETTLE, AGAIN_WAIT
        self._fresh: dict[str, float] = {}         # ieee -> when it was paired (monotonic): to be asked once
        self._asking = False                       # a thread asks them
        self.net = ZigbeeNet(self.folder, kept=kept)   # Zigbee2MQTT itself, over Mosquitto – kept: its last map
        self.net.on_counters = self._counters
        self.net.on_paired = self._paired
        self.net.on_again = self._again
        self.router = router or ThreadRouter(None)   # does the Thread router's network stand?
        self.router.meant = self._router_meant
        self.matter = matter or MatterNet(None)      # the Matter program itself, over its socket
        self.camera = camera or Program(None)        # the camera program itself, over its socket
        if self.folder:
            status = self._read_status()
            if status:
                self._adopt(status)

    @property
    def supported(self) -> bool:
        return self.folder is not None

    def start(self) -> None:
        """When the app starts: follow an installation that was under way (the app may have been restarted by an
        update meanwhile), else look at the Pi once, in the background."""
        if not self.supported:
            return
        self.net.start()
        self.router.start()
        self.matter.start()
        with self._lock:
            job = self._job if self._adopted and self._job and self._job["state"] == "running" else None
        if job:
            threading.Thread(target=self._follow, args=(job["id"], self.times[job["action"]]),
                             name="zigbee-follow", daemon=True).start()
        else:
            threading.Thread(target=self._quiet_refresh, name="zigbee-refresh", daemon=True).start()

    def stop(self) -> None:
        self.net.stop()
        self.router.stop()
        self.matter.stop()

    def _router_meant(self) -> bool:
        """The Thread router is set up and switched on, and nobody works on it just now: its network has to stand."""
        with self._lock:
            router = ((self._info or {}).get("thread") or {}).get("router") or {}
            return router.get("present") is True and router.get("enabled") is True and self._doing not in ROUTER_WORK

    # ------------------------------------------------------------------ what the page shows
    def view(self) -> dict:
        if not self.supported:
            return {"supported": False}
        status = self._read_status()
        if status:
            self._absorb(status)
        with self._lock:
            result = {"supported": True, "programs": dict(self._info) if self._info else None, "at": self._at,
                      "job": dict(self._job) if self._job else None, "busy": self._doing, "error": self._error,
                      "restarted": dict(self._restarted) if self._restarted else None}
        result["net"], result["router"], result["matter"] = self.net.view(), self.router.view(), self.matter.view()
        result["camera"] = self.camera.view()
        return result

    # ------------------------------------------------------------------ the actions
    def refresh(self) -> dict:
        """Ask the Pi what is installed (quick: a few seconds)."""
        return self._quick("status")

    def setup(self, channel, port=None) -> dict:
        """„Zigbee einrichten“: Zigbee2MQTT with this radio channel and stick, started at once."""
        if _number(channel, 11, 26) is None:
            raise ActionError("Bitte einen Funkkanal von 11 bis 26 wählen.", 400)
        if port is not None and not (isinstance(port, str) and PORT.fullmatch(port)):
            raise ActionError("Unbekannter Zigbee-Stick.", 400)
        return self._quick("setup", {"channel": channel, "port": port})

    def service(self, on) -> dict:
        """„Starten“ and „Anhalten“ of Zigbee2MQTT."""
        if not isinstance(on, bool):
            raise ActionError("Ungültige Anfrage.", 400)
        return self._quick("start" if on else "stop")

    def restart(self) -> dict:
        """„Zigbee neu starten“ (after a lamp did not answer, and in Einrichtung › Verbindungen › Zigbee): Zigbee2MQTT
        anew in one go – that sets the Zigbee stick back too –, and the page waits until it is back. Anyone at the page
        may ask for it, at the start page too – so only every few minutes."""
        self._require()
        with self._lock:
            began = self._asked_restart
        if began is not None and time.monotonic() - began < RESTART_GAP:
            raise ActionError("Zigbee wurde eben erst neu gestartet – bitte in ein paar Minuten noch einmal.", 409)
        return self._restart(None)

    def _restart(self, why: str | None, reason: str = COUNTED) -> dict:
        """Zigbee2MQTT anew and wait until it says „online“ again; why: the app does it by itself, for this reason (the
        log) – reason: the same in short, for the page."""
        if not self._restart_lock.acquire(blocking=False):
            raise ActionError(BUSY["restart"], 409)
        try:
            with self._lock:
                doing = self._doing if self._doing != "status" else None
            if doing:   # an installation, or the stick gets its firmware: Zigbee2MQTT is not to be touched now
                raise ActionError(BUSY[doing], 409)
            problem = self.net.problem()
            if problem:
                raise ActionError(f"{problem} Bitte unter Einrichtung › Verbindungen › Zigbee nachsehen.", 409)
            with self._lock:
                if why:
                    self._auto_restart = time.monotonic()
                else:
                    self._asked_restart = time.monotonic()
            (log.warning if why else log.info)("Zigbee: %s", why or "Neustart, von der Seite aus")
            began = time.time()
            self._quick("restart")
            deadline = time.monotonic() + self.restart_wait
            while not (self.net.online_at() > began and self.net.problem() is None):
                if time.monotonic() >= deadline:
                    message = ("Zigbee2MQTT ist nach dem Neustart noch nicht wieder da – bitte in einer Minute unter "
                               "Einrichtung › Verbindungen › Zigbee nachsehen.")
                    self._note_restart(why, False, message, reason)
                    log.warning("Zigbee: %s", message)
                    raise ActionError(message, 504)
                time.sleep(self.poll)
            self._note_restart(why, True, "Zigbee ist neu gestartet.", reason)
            log.info("Zigbee: Zigbee2MQTT ist nach dem Neustart wieder da")
            return {"zigbee": self.view(), "message": "Zigbee ist neu gestartet."}
        finally:
            self._restart_lock.release()

    def _note_restart(self, why: str | None, ok: bool, message: str, reason: str) -> None:
        with self._lock:
            self._restarted = {"at": _now(), "auto": bool(why), "why": reason if why else None, "ok": ok,
                               "message": message}

    def _counters(self, numbers: list[int]) -> None:
        """The stick's counters of the last hour (MQTT thread – nothing here may wait). Did it throw away many messages
        as old ones – after a device was paired anew it may go on doing so until it starts anew: the device switches,
        but its answers never come –, Zigbee2MQTT starts anew by itself: at most every few hours, and not while devices
        are searched or a firmware is played in (the next hour says it again, if it goes on)."""
        thrown = numbers[FRAME_COUNTER] if len(numbers) > FRAME_COUNTER else 0
        if thrown < FRAME_FAILURES:
            return
        said = f"Der Zigbee-Stick hat in der letzten Stunde {thrown} Nachrichten als veraltet verworfen"
        with self._lock:
            last = self._auto_restart
        recent = last is not None and time.monotonic() - last < AUTO_GAP
        busy = "vor kurzem schon neu gestartet" if recent else self.net.busy()
        if busy:
            log.warning("Zigbee: %s – kein Neustart (%s).", said, busy.rstrip("."))
            return
        threading.Thread(target=self._restart_alone, args=(f"{said} – Zigbee2MQTT startet von selbst neu.",),
                         name="zigbee-restart", daemon=True).start()

    def _restart_alone(self, why: str) -> None:
        try:
            self._restart(why)
        except ActionError as exc:
            log.warning("Zigbee: Der Neustart von selbst hat nicht geklappt – %s", exc)
        except Exception:
            log.exception("Fehler beim Neustart von Zigbee2MQTT")

    def _paired(self, ieee: str) -> None:
        """A device was just paired (MQTT thread – nothing here may wait): it is asked once the search is over."""
        with self._lock:
            self._fresh[ieee] = time.monotonic()
            if self._asking:
                return
            self._asking = True
        threading.Thread(target=self._ask_fresh, name="zigbee-neu", daemon=True).start()

    def _ask_fresh(self) -> None:
        """Background thread: once the search (and a firmware update) is over and PAIRED_SETTLE seconds have passed
        since the last interview, the new devices are asked (_check_fresh) – until no new one is left."""
        try:
            while True:
                begun = time.monotonic()
                while time.monotonic() - begun < PAIRED_WAIT:
                    with self._lock:
                        last = max(self._fresh.values(), default=None)
                    if last is None or (time.monotonic() - last >= self.paired_settle and not self.net.busy()):
                        break
                    time.sleep(self.poll)
                with self._lock:
                    fresh, self._fresh = list(self._fresh), {}
                    if not fresh:
                        self._asking = False
                        return
                self._check_fresh(fresh)
        except Exception:  # a background look must never take the app down
            log.exception("Zigbee: Fehler beim Nachfragen bei einem neuen Gerät")
            with self._lock:
                self._asking = False

    def _check_fresh(self, fresh: list[str]) -> None:
        """Ask each new lamp and plug for its state – a second time, if need be. Does one not answer, the stick may
        throw away what it says (29.11.2026): Zigbee2MQTT starts anew by itself, at once – not only after the hourly
        count –, and the app asks again. A thermostat, a sensor, a switch sleeps: a question would tell nothing."""
        silent = []
        for ieee in fresh:
            device = self.net.device(ieee)
            if not (device and device["interview"] == "done" and (device.get("light") or device.get("plug"))):
                continue
            what = (f"Die neue {'Lampe' if device.get('light') else 'Steckdose'} "
                    f"{' '.join(filter(None, (device['vendor'], device['model']))) or ''} ({ieee})").replace("  ", " ")
            answer = self.net.answers(ieee, self.paired_answer)
            if answer is False:   # once more – it may have been busy just then
                answer = self.net.answers(ieee, self.paired_answer)
            if answer is None:
                log.info("Zigbee: %s – nachfragen ging nicht (%s)", what, self.net.problem() or "keine Verbindung")
            elif answer:
                log.info("Zigbee: %s antwortet", what)
            else:
                silent.append((ieee, what))
        if not silent:
            return
        said = " und ".join(what for _, what in silent) + (" antwortet" if len(silent) == 1 else " antworten")
        said += " nach dem Anlernen nicht"
        with self._lock:
            last = self._auto_restart
        if last is not None and time.monotonic() - last < RESTART_GAP:
            log.warning("Zigbee: %s – kein Neustart (vor kurzem schon neu gestartet).", said)
            return
        if self.net.busy():   # meanwhile a new search: after it, ask again
            with self._lock:
                self._fresh.update({ieee: time.monotonic() for ieee, _ in silent})
            return
        try:
            self._restart(f"{said} – Zigbee2MQTT startet von selbst neu.", UNANSWERED)
        except ActionError as exc:
            log.warning("Zigbee: Der Neustart von selbst hat nicht geklappt – %s", exc)
            return
        time.sleep(self.paired_settle)   # what Zigbee2MQTT sends again after its start is over by then
        for ieee, what in silent:
            if self.net.answers(ieee, self.paired_answer):
                log.info("Zigbee: %s antwortet nach dem Neustart", what)
            else:
                log.warning("Zigbee: %s antwortet auch nach dem Neustart nicht – einmal Strom aus und wieder an, "
                            "sonst neu anlernen.", what)

    def _again(self, ieee: str) -> None:
        """A known battery device was paired again (MQTT thread – nothing here may wait)."""
        threading.Thread(target=self._set_up, args=(ieee,), name="zigbee-wieder", daemon=True).start()

    def _set_up(self, ieee: str) -> None:
        """Background thread: have Zigbee2MQTT set up a device that was paired again, and give a room sensor its fine step
        back („Auf 0,2 °C stellen“). It takes that only while it is awake: right after the pairing it is – if that
        failed, once more as soon as it speaks again."""
        fine = (self.net.device(ieee) or {}).get("climate_step") == FINE_STEP / 100
        try:
            time.sleep(self.again_settle)
            for last in (False, True):
                asked = time.time()
                try:
                    self.net.configure(ieee)
                    if fine:
                        self.net.fine_climate(ieee)
                    log.info("Zigbee: Gerät %s ist nach dem Anlernen neu eingerichtet", ieee)
                    return
                except ActionError as exc:
                    log.info("Zigbee: Gerät %s ließ sich nach dem Anlernen nicht neu einrichten%s – %s", ieee,
                             "" if last else " (noch ein Versuch, wenn es sich wieder meldet)", exc)
                while not last and self.net.heard().get(ieee, 0.0) <= asked:
                    if time.time() - asked > self.again_wait:
                        return
                    time.sleep(self.poll)
        except Exception:  # a background job must never take the app down
            log.exception("Zigbee: Fehler beim Einrichten nach dem Anlernen")

    def search(self, on, via=None) -> dict:
        """„Geräte suchen“: the network is open for new devices for 3 minutes (on=False closes it again). via: only over
        this station – „pi“ or the address of a plug or a lamp; without it over any."""
        self._require()
        if not isinstance(on, bool) or not (via in (None, "", PI) or isinstance(via, str) and IEEE.fullmatch(via)):
            raise ActionError("Ungültige Anfrage.", 400)
        self.net.search(on, via or None)
        return {"zigbee": self.view()}

    def check(self) -> dict:
        """„Funknetz prüfen“ (Einrichtung › Verbindungen › Netzwerk): which device talks over which station. Answers at
        once, the page follows it (GET /api/zigbee: net.check) – it takes up to two minutes."""
        self._require()
        with self._lock:
            doing = self._doing if self._doing != "status" else None
        if doing:   # an installation, a restart, the stick's firmware: Zigbee2MQTT stops or has just started
            raise ActionError(BUSY[doing], 409)
        self.net.check()
        return {"zigbee": self.view()}

    def remove_device(self, ieee, force=None) -> dict:
        """Unpair a device; force: without its answer."""
        self._require()
        if not (isinstance(ieee, str) and IEEE.fullmatch(ieee)) or not isinstance(force, (bool, type(None))):
            raise ActionError("Ungültige Anfrage.", 400)
        device = self.net.remove(ieee, force is True)
        return {"zigbee": self.view(),
                "message": "Das Thermostat ist entfernt." if device["thermostat"]
                else "Die Steckdose ist entfernt." if device.get("plug")
                else "Die Lampe ist entfernt." if device.get("light")
                else "Der Schalter ist entfernt." if device.get("button")
                else "Der Bewegungsmelder ist entfernt." if device.get("detector")
                else "Der Briefkasten ist entfernt." if device.get("contact") else "Das Gerät ist entfernt."}

    def _quick(self, action: str, params: dict | None = None) -> dict:
        """A request that the root service answers in seconds; the page waits for it."""
        try:
            status = self._ask(action, params)
        except ActionError as exc:
            if action == "status":
                with self._lock:
                    self._error = str(exc)
            raise
        if action == "status":
            with self._lock:
                self._error = None
        if status.get("state") != "done":
            raise ActionError(_text(status.get("message"), 300) or FAILED[action], 502)
        if action != "status":
            log.info("Zigbee: %s", _text(status.get("message"), 300) or action)
        return {"zigbee": self.view(), "message": None if action == "status" else _text(status.get("message"), 300)}

    def install(self) -> dict:
        """Install or bring up to date; answers at once, the page follows the job (GET /api/zigbee)."""
        return self._start("install")

    def remove(self) -> dict:
        return self._start("remove")

    def firmware(self) -> dict:
        """„Stick-Firmware aufspielen“ (Einrichtung › Verbindungen › Zigbee): the root service loads the firmware
        install.py has for the stick, stops Zigbee2MQTT, plays it in and starts Zigbee2MQTT again. Answers at once, the
        page follows the job. Not while devices are searched or one gets a firmware itself – that would break off."""
        busy = self.net.busy()
        if busy:
            raise ActionError(f"{busy} Die Stick-Firmware bitte erst danach aufspielen.", 409)
        return self._start("firmware")

    def thread(self, port) -> dict:
        """„Als Thread-Stick einrichten“ (Verbindungen › Matter › Thread-Stick, from 0.5.8): the root service gives
        a second stick – never Zigbee2MQTT's, install.py checks that – the Thread firmware from its maker's list and
        remembers it as the Thread stick, the radio for Matter devices with Thread. Zigbee goes on meanwhile. Answers at
        once, the page follows the job."""
        if not (isinstance(port, str) and PORT.fullmatch(port)):
            raise ActionError("Bitte den Stick wählen, der der Thread-Stick werden soll.", 400)
        return self._start("thread", {"port": port})

    def set_up_router(self) -> dict:
        """„Thread-Router einrichten“ (at the Thread stick, from 0.5.19): the root service starts the router that comes
        with HoLiTherm, with a radio network of its own on a free channel. Zigbee goes on meanwhile. Answers at once, the
        page follows the job."""
        return self._start("router")

    def router_service(self, on) -> dict:
        """„Starten“ and „Anhalten“ of the Thread router."""
        if not isinstance(on, bool):
            raise ActionError("Ungültige Anfrage.", 400)
        result = self._quick("router-start" if on else "router-stop")
        self.router.wake()
        return result

    def remove_router(self) -> dict:
        """„Entfernen“ of the Thread router; the root service keeps its network."""
        result = self._quick("router-remove")
        self.router.forget()
        return {**result, "zigbee": self.view()}

    def set_up_matter(self) -> dict:
        """„Matter-Programm einrichten“ and „aktualisieren“ (Einrichtung › Verbindungen › Matter, from 0.5.20): the root
        service loads what is missing and starts the program. Answers at once, the page follows the job."""
        self._no_pairing()
        return self._start("matter")

    def matter_service(self, on) -> dict:
        """„Starten“ and „Anhalten“ of the Matter program."""
        if not isinstance(on, bool):
            raise ActionError("Ungültige Anfrage.", 400)
        if not on:
            self._no_pairing()
        result = self._quick("matter-start" if on else "matter-stop")
        self.matter.wake()
        return result

    def remove_matter(self) -> dict:
        """„Entfernen“ of the Matter program; the root service keeps the paired devices in case it is set up again."""
        self._no_pairing()
        return self._quick("matter-remove")

    def set_up_camera(self) -> dict:
        """„Kamera-Programm einrichten“ and „aktualisieren“ (Einrichtung › Verbindungen › Kameras, from 0.5.25): the root
        service loads what is missing and starts the program. Answers at once, the page follows the job."""
        return self._start("camera")

    def camera_service(self, on) -> dict:
        """„Starten“ and „Anhalten“ of the camera program."""
        if not isinstance(on, bool):
            raise ActionError("Ungültige Anfrage.", 400)
        return self._quick("camera-start" if on else "camera-stop")

    def remove_camera(self) -> dict:
        """„Entfernen“ of the camera program; the cameras stay in the app in case it is set up again."""
        return self._quick("camera-remove")

    def _no_pairing(self) -> None:
        busy = self.matter.busy()
        if busy:
            raise ActionError(f"{busy} Bitte warten, bis das fertig ist.", 409)

    def pair_matter(self, code) -> dict:
        """„Matter-Gerät“ in „+ Gerät hinzufügen“: take in the new device with this code. Answers at once – a wrong code
        with what is wrong –, the page follows it (GET /api/zigbee: matter.pairing)."""
        self._require()
        return {**self.matter.pair(code), "zigbee": self.view()}

    def remove_matter_device(self, number) -> tuple[list[str], dict]:
        """„Entfernen“ of a Matter device: what it was in the app – the service forgets it –, and the answer for the page."""
        self._require()
        removed = self.matter.remove(int(number))
        return removed["ids"], {"zigbee": self.view(), "message": removed["message"]}

    def _start(self, action: str, params: dict | None = None) -> dict:
        self._require()
        with self._lock:
            if self._job and self._job["state"] in ("waiting", "running"):
                raise ActionError(BUSY[self._job["action"]], 409)
        rid = self._begin(action, job={"action": action, "state": "waiting", "phase": None, "step": None,
                                       "steps": None, "progress": None, "message": None, "details": None,
                                       "started": _now(), "finished": None}, params=params)
        log.info("Zigbee: %s angestoßen", WHAT[action])
        threading.Thread(target=self._follow, args=(rid, self.times[action]), name=f"zigbee-{action}", daemon=True).start()
        return {"zigbee": self.view()}

    # ------------------------------------------------------------------ talking to the root service
    def _require(self) -> None:
        if not self.supported:
            raise ActionError("Zigbee gibt es nur, wenn HoLiTherm mit dem Installationsbefehl auf dem Raspberry Pi "
                              "eingerichtet ist.", 409)

    def _begin(self, action: str, job: dict | None = None, wait: float = 10.0, params: dict | None = None) -> str:
        self._require()
        rid = secrets.token_hex(8)
        deadline = time.monotonic() + wait
        with self._free:
            while self._doing:   # a look at the Pi is over in a moment: wait – anything else is „busy“
                left = deadline - time.monotonic()
                if self._doing != "status" or left <= 0:
                    raise ActionError(BUSY[self._doing], 409)
                self._free.wait(left)
            self._doing, self._owner = action, rid
            if job is not None:
                self._job = {"id": rid, **job}
        try:
            self._place(rid, {"action": action, **(params or {})})
        except BaseException:
            with self._free:
                if job is not None and self._job and self._job["id"] == rid:
                    self._job = None
                self._release(rid)
            raise
        return rid

    def _release(self, rid: str) -> None:
        """Free the way (call with the lock held)."""
        if self._owner == rid:
            self._doing = self._owner = None
            self._free.notify_all()

    def _ask(self, action: str, params: dict | None = None) -> dict:
        rid = self._begin(action, params=params)
        try:
            return self._wait(rid, self.answer)
        finally:
            with self._free:
                self._release(rid)

    def _follow(self, rid: str, limit: float) -> None:
        """Background thread of an installation, removal or stick firmware: records how it ends, also when nobody
        picks it up."""
        message = None
        try:
            self._wait(rid, limit)   # _absorb() records the result in the job and frees the way
        except ActionError as exc:
            message = str(exc)
        except Exception as exc:  # never leave the page at „installiere …“
            log.exception("Zigbee: Fehler beim Verfolgen der Installation")
            message = f"interner Fehler: {exc}"
        with self._free:
            job = self._job
            if message and job and job["id"] == rid and job["state"] in ("waiting", "running"):
                job.update(state="failed", phase=None, progress=None, message=message, finished=_now())
                log.warning("Zigbee: %s hat nicht geklappt – %s", WHAT[job["action"]], message)
            self._release(rid)

    def _wait(self, rid: str, limit: float) -> dict:
        start = time.monotonic()
        while True:
            status = self._read_status()
            if status and status.get("id") == rid:
                self._absorb(status)
                if status.get("state") in ("done", "failed"):
                    return status
            waited = time.monotonic() - start
            if waited > self.pickup and self._withdraw(rid):
                raise ActionError("Der Dienst für die Zigbee-Programme reagiert nicht. Bitte den Pi einmal neu starten; "
                                  "hilft das nicht, den Installationsbefehl noch einmal per SSH ausführen.", 503)
            if waited > limit:
                raise ActionError("Der Dienst für die Zigbee-Programme hat nicht rechtzeitig geantwortet. Bitte gleich "
                                  "noch einmal nachsehen.", 504)
            time.sleep(self.poll)

    def _quiet_refresh(self) -> None:
        try:
            self.refresh()
        except ActionError as exc:
            log.warning("Zigbee: %s", exc)
        except Exception:  # a background look must never take the app down
            log.exception("Zigbee: Fehler beim Nachsehen")

    def _place(self, rid: str, request: dict) -> None:
        """The request for the root service: written as a new file (0600) and renamed into place."""
        tmp = self.folder / f".{REQUEST}.{secrets.token_hex(4)}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"id": rid, **request}, fh)
            os.replace(tmp, self.folder / REQUEST)
        except OSError as exc:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise ActionError(f"Die Anfrage an den Dienst für die Zigbee-Programme ließ sich nicht ablegen "
                              f"({exc.strerror}).", 500) from exc

    def _withdraw(self, rid: str) -> bool:
        """Take our request back if the root service has not picked it up. True if it was still there."""
        path = self.folder / REQUEST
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

    def _read_status(self) -> dict | None:
        try:
            with open(self.folder / STATUS, "rb") as fh:
                data = fh.read(MAX_STATUS + 1)
            status = json.loads(data) if len(data) <= MAX_STATUS else None
        except (OSError, ValueError):
            return None
        return status if isinstance(status, dict) else None

    def _adopt(self, status: dict) -> None:
        """At the start of the app: the last installation or removal, as the root service left it. One that was still
        running is followed by start() – the root service goes on without the app."""
        info = _programs(status.get("zigbee"))
        if info is not None:
            self._info, self._at = info, _text(status.get("at"), 40)
        rid, action, state = status.get("id"), status.get("action"), status.get("state")
        if not (isinstance(rid, str) and re.fullmatch(r"[0-9a-f]{8,32}", rid) and action in TIMES
                and state in ("running", "done", "failed")):
            return
        started = _text(status.get("started"), 40)
        self._job = {"id": rid, "action": action, "state": "waiting", "phase": None, "step": None, "steps": None,
                     "progress": None, "message": None, "details": None, "started": started, "finished": None}
        if state == "running" and _interrupted(started, self.times[action]):   # power cut or restart of the Pi
            self._job.update(state="failed", finished=_text(status.get("at"), 40), message=INTERRUPTED[action])
            return
        if state == "running":
            self._doing, self._owner, self._adopted = action, rid, True
        self._absorb(status, quiet=True)   # fills in the progress – or how it ended, with its message
        log.info("Zigbee: zuletzt %s – %s%s", WHAT[action],
                 {"running": "läuft noch", "done": "fertig", "failed": "fehlgeschlagen"}[state],
                 f" ({_text(status.get('message'), 300)})" if state != "running" and status.get("message") else "")

    def _absorb(self, status: dict, quiet: bool = False) -> None:
        """Take what the root service reported: the programs, the job's progress and result. quiet: at the start of
        the app – how an earlier job ended is not news."""
        info, state, at = _programs(status.get("zigbee")), status.get("state"), _text(status.get("at"), 40)
        with self._free:
            if info is not None:
                self._info, self._at = info, at
            job = self._job
            if not job or status.get("id") != job["id"]:
                return
            if state == "running" and job["state"] in ("waiting", "running"):
                phase = status.get("phase")
                if not quiet and phase in PHASES and phase != job["phase"]:
                    log.info("Zigbee: Schritt %s von %s – %s", status.get("step") or "?", status.get("steps") or "?", phase)
                job.update(state="running", phase=phase if phase in PHASES else job["phase"],
                           step=_number(status.get("step"), 1, 20), steps=_number(status.get("steps"), 1, 20),
                           progress=_number(status.get("progress"), 0, 100))
            elif state in ("done", "failed") and job["state"] not in ("done", "failed"):
                job.update(state=state, phase=None, progress=None, message=_text(status.get("message"), 300),
                           details=_text(status.get("details"), 4000),
                           finished=_text(status.get("finished"), 40) or at or _now())
                if not quiet:
                    what = WHAT[job["action"]]
                    if state == "done":
                        log.info("Zigbee: %s fertig – %s", what, job["message"] or "ohne Meldung")
                    else:
                        log.warning("Zigbee: %s fehlgeschlagen – %s%s", what, job["message"] or "ohne Meldung",
                                    f"\n{job['details']}" if job["details"] else "")
                    self.net.wake()   # a new login (or none any more): no need to wait for the next try
                    self.router.wake()
                    self.matter.wake()
                self._release(job["id"])   # in the same step, so the page never sees "done" but busy
