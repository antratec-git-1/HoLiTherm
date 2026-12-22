"""Matter-Geräte aus Sicht der App: anlernen, schalten, nachsehen, entfernen – über das Matter-Programm auf diesem Pi.

Das Matter-Programm (matter-server, eingerichtet von install.py auf Knopfdruck) kennt die Matter-Geräte und spricht mit
ihnen über das Heimnetz: mit Geräten im WLAN direkt, mit Geräten in einem Thread-Netz über den Thread-Router. Die App
erreicht es über seinen Anschluss ws.sock im Ordner HEIZAPP_MATTER_DIR (auf dem Pi /run/holitherm-matter), mit WebSocket
und JSON (heizapp.websocket). Nach start_listening schickt es alle Geräte mit ihren Werten und danach jede Änderung.

Ein Matter-Gerät („node“, mit einer Nummer) besteht aus Teilen („endpoints“); eine Doppelsteckdose hat zwei, die sich
einzeln schalten lassen. Jeder Teil, den die App kennt, ist ein Gerät der App mit der Kennung matter-<Gerät>-<Teil>:
Steckdosen (PLUGS) und Lampen (LIGHTS), erkannt an der Geräteart, die Matter vorschreibt. Den Strom misst die Steckdose
selbst oder ein eigener Teil daneben (_meter). Alles andere zeigt die Seite als „kennt HoLiTherm noch nicht“.

Für heizapp.service sieht dieses Netz aus wie das Zigbee-Netz (heizapp.zigbee_net): dieselben Fragen (plugs, plug,
lights, light), dieselben Befehle (send, wait) und dieselben Wörter darin (state ON/OFF, brightness 0–254, color_temp in
Mired). Ein Unterschied: Matter bestätigt jeden Befehl. Mit der Bestätigung gilt er als ausgeführt, denn ändert er nichts
(„an“, wenn die Lampe schon an ist), meldet das Gerät danach auch nichts.

Ein Gerät ohne Strom bemerkt das Matter-Programm erst nach Minuten. Darum fragt die App jedes, das QUIET Sekunden still
war, nach seinen Werten (look) – so hat sie auch den Zähler einer Steckdose, an der sich lange nichts tut. Wer zweimal
nicht antwortet oder einen Befehl nicht bestätigt, gilt als nicht erreichbar, bis er sich wieder meldet.

Anlernen (pair) braucht den Code vom Gerät: 11 oder 21 Ziffern oder den Text im QR-Code. Er kommt nie ins Protokoll, so
wenig wie der Zugang zum Thread-Netz, den die App dem Matter-Programm vorher vom Thread-Router holt. Ein neues Gerät
findet das Matter-Programm über Bluetooth, eines, das schon im Heimnetz ist, auch ohne.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import secrets
import socket
import threading
import time
from pathlib import Path

from . import logs
from .service import ActionError
from .websocket import Client, WebSocketError

log = logging.getLogger("heizapp.matter")
SOCKET, RESOURCE = "ws.sock", "/ws"
LOOK = 2.0                 # seconds between two looks for the program while it does not run
RETRY = (1.0, 2.0, 5.0, 10.0, 30.0)   # pauses between attempts to reach it
ANSWER = 10.0              # seconds the program has to answer what it knows itself …
REMOVE = 45.0              # … and to remove a device: it tells the device first
FIND = 60.0                # seconds a new device may take to be found …
PAIR = 240.0               # … and everything after that, together with it (setting it up has no limit of its own)
QUIET = 10 * 60            # seconds a device may say nothing before the app asks it for its values
LOST = 5 * 60              # seconds before one that did not answer is asked again
MAX_NODES, MAX_DEVICES, MAX_ENDED = 100, 200, 300
MAX_POWER = 50000          # W accepted from a plug
MAX_ENERGY = 10 ** 10      # Wh accepted from a plug's meter
MIRED = (50, 1000)         # colour temperatures accepted from a lamp, in mired
CODE = re.compile(r"\d{11}|\d{21}|MT:[0-9A-Z.\-]{19,300}")
UNREACHED = (0, 3, 4)      # the program's error codes that mean: the device does not answer

# Matter's clusters – and which of their attributes the app keeps
ON_OFF, LEVEL, DESCRIPTOR, BASIC, DIAGNOSTICS, BRIDGED, POWER, ENERGY, TOPOLOGY, COLOR = (
    6, 8, 29, 40, 51, 57, 144, 145, 156, 768)
KEPT = {ON_OFF: {0, 16387},            # on; what it does when power comes back
        LEVEL: {0, 2},                 # brightness, the lowest one it can
        DESCRIPTOR: {0, 1},            # what it is; its clusters
        BASIC: {1, 3, 5, 10},          # maker, product, the name it was given, firmware
        DIAGNOSTICS: {0},              # its connections to the network
        BRIDGED: {1, 3, 5, 17},        # a device behind a bridge: maker, product, name, reachable
        POWER: {8}, ENERGY: {1},       # W (in mW); its meter (in mWh)
        TOPOLOGY: {0},                 # whose power a sensor measures
        COLOR: {0, 1, 3, 4, 7, 8, 16394, 16395, 16396}}   # hue, saturation, x, y, mired; which of them counts; what it can
STARTUP_ON_OFF = 16387
PLUGS = {266, 267, 271, 272}   # Matter's kinds of device: plug, dimmable plug, relay in the wall, dimmable relay
LIGHTS = {256, 257, 268, 269}  # lamp: on and off; dimmable; with colour temperatures; with colours
OTHERS = {10: "Türschloss", 15: "Taster", 19: None, 21: "Tür-/Fensterkontakt", 14: None, 17: None, 18: None, 22: None,
          43: "Ventilator", 44: "Luftgütesensor", 45: "Luftreiniger", 65: "Wassermelder", 66: "Wasserventil",
          67: "Frostmelder", 68: "Regensensor", 114: "Klimagerät", 115: "Waschmaschine", 116: "Saugroboter",
          117: "Geschirrspüler", 118: "Rauchmelder", 124: "Wäschetrockner", 259: "Schalter", 260: "Schalter",
          261: "Schalter", 262: "Helligkeitssensor", 263: "Bewegungsmelder", 514: "Rollladen", 769: "Thermostat",
          770: "Temperaturfühler", 775: "Feuchtefühler", 1296: None}   # None: a part that is no device of its own
VIA = {1: "wifi", 2: "lan", 4: "thread"}   # the kinds of connection a device may report
AT_ONCE = {"transitionTime": 0, "optionsMask": {}, "optionsOverride": {}}
COLOR_AT_ONCE = {"transitionTime": 0, "optionsMask": {"executeIfOff": True}, "optionsOverride": {"executeIfOff": True}}
MODES = {0: "hs", 1: "xy", 2: "color_temp"}   # what a lamp shows
FIRST_WIFI = ("Ein Gerät mit WLAN zuerst mit der App des Herstellers ins WLAN bringen und dort die Matter-Kopplung "
              "einschalten.")


def clean_code(text) -> str:
    """The code of a new device as Matter wants it: 11 or 21 digits, or what its QR code says (MT:…) – ActionError if it
    can be none."""
    code = re.sub(r"\s", "", text).upper() if isinstance(text, str) and len(text) <= 400 else ""
    if not code.startswith("MT:"):
        code = re.sub(r"[-–.]", "", code)
    if CODE.fullmatch(code) and code.isascii():
        return code
    if code.isdigit():
        raise ActionError(f"Das sind {len(code)} Ziffern – der Matter-Code hat 11 (manchmal 21).")
    raise ActionError("Bitte den Matter-Code eingeben: 11 Ziffern, meist unter dem QR-Code auf dem Gerät oder in der "
                      "Anleitung.")


def _path(text) -> tuple[int, int, int] | None:
    """„1/6/0“ as endpoint, cluster, attribute – None: nothing the app keeps."""
    parts = text.split("/") if isinstance(text, str) else []
    if len(parts) != 3 or not all(p.isascii() and p.isdigit() and len(p) <= 10 for p in parts):
        return None
    endpoint, cluster, attribute = map(int, parts)
    return (endpoint, cluster, attribute) if attribute in KEPT.get(cluster, ()) else None


def _number(value, low: float, high: float):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if low <= value <= high else None


def _text(value, limit: int = 60) -> str | None:
    return " ".join(value.split())[:limit] or None if isinstance(value, str) else None


def _types(value) -> list[int]:
    """The kinds of device an endpoint says it is (Descriptor: [{"0": kind, "1": revision}])."""
    items = value if isinstance(value, list) else []
    return [x["0"] for x in items if isinstance(x, dict) and isinstance(x.get("0"), int)]


def _model(vendor: str | None, product: str | None) -> str | None:
    """„Shelly Plug M Gen3“ – without the maker's name twice."""
    if vendor and product and product.lower().startswith(vendor.lower()):
        return product
    return " ".join(filter(None, (vendor, product))) or None


def _caps(endpoint: int, values: dict) -> dict:
    """What a lamp can besides on and off: dim (min: its lowest brightness, 1–254), temp (its colour temperatures, [low,
    high] in mired), color."""
    can = values.get((endpoint, COLOR, 16394))
    can = can if isinstance(can, int) else 0   # bits: hue and saturation 1, x and y 8, colour temperature 16
    low = _number(values.get((endpoint, COLOR, 16395)), *MIRED) or 153
    high = _number(values.get((endpoint, COLOR, 16396)), *MIRED) or 500
    return {"dim": (endpoint, LEVEL, 0) in values, "min": _number(values.get((endpoint, LEVEL, 2)), 1, 254) or 1,
            "temp": [low, high] if can & 16 and low < high else None, "color": bool(can & 9)}


def _meter(plug: int, plugs: list[int], values: dict, parents: dict[int, int]) -> int | None:
    """The part that measures what a plug lets through: the plug itself, one that belongs to it (parents) or says so
    (Power Topology) – or the only one, if there is only this plug."""
    meters = sorted({e for e, cluster, _ in values if cluster in (POWER, ENERGY)})
    if plug in meters:
        return plug
    for m in meters:
        measured = values.get((m, TOPOLOGY, 0))
        if parents.get(m) == plug or parents.get(plug) == m or isinstance(measured, list) and plug in measured:
            return m
    return meters[0] if len(meters) == 1 and len(plugs) == 1 else None


def _xy(hue: float, saturation: float) -> tuple[int, int]:
    """A colour (hue 0–360°, saturation 0–100 %) in Matter's x and y – for a lamp that takes no hue."""
    s, sector = saturation / 100, hue / 60 % 6
    rgb = [1 - s + s * max(0.0, min(1.0, abs((sector - shift) % 6 - 3) - 1)) for shift in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b, 0.2126 * r + 0.7152 * g + 0.0722 * b,
               0.0193 * r + 0.1192 * g + 0.9505 * b)
    return round(x / (x + y + z) * 65536), round(y / (x + y + z) * 65536)


def _reason(exc: BaseException) -> str:
    """Why the Matter program could not be reached, in words."""
    if isinstance(exc, WebSocketError):
        return str(exc)
    if isinstance(exc, (ConnectionRefusedError, FileNotFoundError)):
        return "es läuft nicht"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "es antwortet nicht"
    return getattr(exc, "strerror", None) or str(exc) or type(exc).__name__


def _pair_failure(answer: dict, bluetooth: bool) -> str:
    """Why pairing failed, in plain words for the page – the program's own words (in English) go to the log."""
    reason, details = answer.get("reason"), str(answer.get("details") or "")
    if reason == "invalid-payload" or answer.get("error_code") == 8:
        return "Der Code stimmt nicht – bitte Ziffer für Ziffer vergleichen."
    if reason == "not-discovered":
        return ("Kein neues Gerät mit diesem Code gefunden. Ist es eingesteckt und bereit zum Anlernen? Die meisten "
                "blinken dann – sonst in der Anleitung nachsehen, wie man es zurücksetzt. "
                + ("Beim Anlernen sollte es nah am Pi sein, höchstens ein paar Meter." if bluetooth else
                   "Dieser Pi hat gerade kein Bluetooth und findet nur Geräte, die schon im Heimnetz sind. " + FIRST_WIFI))
    if reason == "passcode-mismatch":
        return "Der Code passt nicht zu dem Gerät, das gerade bereit ist – bitte den Code auf genau diesem Gerät nehmen."
    if reason == "attestation-rejected":
        return ("Das Gerät konnte nicht nachweisen, dass es ein geprüftes Matter-Gerät ist. HoLiTherm lernt es darum "
                "nicht an.")
    if "network credentials" in details:
        return ("Das Gerät ist noch in keinem Netz, und HoLiTherm kann ihm keins geben: Für ein Gerät mit Thread muss der "
                "Thread-Router laufen. " + FIRST_WIFI)
    if "Thread network" in details:
        return ("Das Gerät findet das Thread-Netz nicht. Läuft der Thread-Router? Sonst das Gerät näher an den Thread-Stick "
                "bringen und noch einmal versuchen.")
    if reason == "timeout":
        return ("Das Gerät war da, hat dann aber nicht mehr geantwortet. Bitte näher an den Pi bringen, zurücksetzen und "
                "noch einmal versuchen.")
    return ("Das Anlernen hat nicht geklappt. Bitte das Gerät zurücksetzen und noch einmal versuchen. "
            + (FIRST_WIFI + " " if bluetooth else "") + "Hilft das nicht: das Matter-Programm einmal anhalten und wieder "
            "starten.")


class MatterNet:
    """The connection to the Matter program, in a thread of its own that comes back after every break."""

    def __init__(self, folder: str | Path | None, router=None, retry: tuple[float, ...] = RETRY):
        self.folder = Path(folder) if folder else None   # where the program's socket is while it runs
        self.router = router                       # heizapp.thread_router.ThreadRouter: the access to its network
        self.retry, self.pause = retry, LOOK
        self.answer, self.remove_wait, self.find, self.pair_wait = ANSWER, REMOVE, FIND, PAIR
        self.quiet, self.lost = QUIET, LOST
        self._lock = threading.Lock()                 # guards the fields below
        self._news = threading.Condition(self._lock)  # signalled when a device or the program said something
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._client: Client | None = None
        self._state = "off"         # off: the program does not run · connecting · connected: its devices are known · error
        self._problem: str | None = None      # why it cannot be reached
        self._info: dict = {}                 # {version, bluetooth}
        self._asked: dict[str, object] = {}   # message id -> what to do with the program's answer
        # number -> a device: {available (the program reaches it), lost (it did not answer the app), bridge, paired, values
        # {(endpoint, cluster, attribute): value}, parents {endpoint: the one it belongs to}, heard (time.time(); None: not
        # since the app or the program started), seq (number of its last message), metered {(endpoint, POWER or ENERGY): when
        # it said that}, asked (time.monotonic() of the last question of look), tries (… that were not answered)}
        self._nodes: dict[int, dict] = {}
        self._devices: dict[str, dict] = {}   # id -> {ieee (the id), node, endpoint, kind (plug | light), model, label (the
        #                                       name it says itself), behind (a bridge), caps (a lamp's), meter (a plug's)}
        self._seq = 0                         # number of the latest message from any device
        self._ended: dict[int, bool] = {}     # number of a command (send) -> confirmed – until wait() asks for it
        self._pairing: dict | None = None     # the last pairing: {id, state (running | done | failed), since, node, error}

    # ------------------------------------------------------------------ the thread
    def start(self) -> None:
        if self.folder is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="matter", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            client = self._client
        if client:
            client.close()

    def wake(self) -> None:
        """Try at once (e.g. right after it was set up) instead of after the pause."""
        self._wake.set()

    def _pause(self, seconds: float) -> None:
        self._wake.wait(seconds)
        self._wake.clear()

    def _run(self) -> None:
        failures, said = 0, None
        while not self._stop.is_set():
            path = self.folder / SOCKET
            if not path.exists():   # not set up, stopped or just starting
                with self._lock:
                    self._state, self._problem = "off", None
                self._pause(self.pause)
                continue
            client = Client(str(path), RESOURCE, on_message=self._message)
            with self._lock:
                self._state = "connecting"
            try:
                client.connect()
                with self._lock:
                    self._client = client
                if not self._ask("start_listening", {}, self._take_nodes):
                    raise WebSocketError("es nimmt keine Fragen an")
            except (WebSocketError, OSError, ValueError) as exc:
                self._over(client)
                problem = _reason(exc)
                if problem != said:
                    log.warning("Matter: keine Verbindung zum Matter-Programm – %s", problem)
                    said = problem
                with self._lock:
                    self._state, self._problem = "error", problem
                self._pause(self.retry[min(failures, len(self.retry) - 1)])
                failures += 1
                continue
            failures, said = 0, None
            try:
                client.loop(self._stop)
            except (WebSocketError, OSError, ValueError) as exc:
                if not self._stop.is_set():
                    log.info("Matter: Verbindung zum Matter-Programm beendet – %s", _reason(exc))
            finally:
                self._over(client)
            self._pause(self.retry[0])

    def _over(self, client: Client) -> None:
        """A connection has ended: no answer comes to what is still open."""
        client.close()
        with self._news:
            self._client, self._state = None, "connecting"
            self._asked.clear()
            self._news.notify_all()

    # ------------------------------------------------------------------ asking the program
    def _ask(self, command: str, args: dict, done) -> bool:
        """Send the program a command; done(answer) runs in the reading thread. False: it could not go out."""
        ident = secrets.token_hex(6)
        with self._lock:
            client = self._client
            if client is None:
                return False
            self._asked[ident] = done
        try:
            client.send(json.dumps({"message_id": ident, "command": command, "args": args}))
        except (WebSocketError, OSError) as exc:
            with self._lock:
                self._asked.pop(ident, None)
            log.warning("Matter: Nachricht an das Matter-Programm ging nicht hinaus – %s", _reason(exc))
            return False
        return True

    def _request(self, command: str, args: dict, wait: float) -> dict:
        """The program's answer to a command: {"result": …} or {"error_code": …, "details": …}. ActionError: none came."""
        got: list[dict] = []

        def done(answer: dict) -> None:
            with self._news:
                got.append(answer)
                self._news.notify_all()
        with self._lock:
            client = self._client
        if client is None or not self._ask(command, args, done):
            raise ActionError(self.problem() or "Die Nachricht an das Matter-Programm ging nicht hinaus.", 503)
        deadline = time.monotonic() + wait
        with self._news:
            while not got:
                left = deadline - time.monotonic()
                if self._client is not client:
                    raise ActionError("Das Matter-Programm hat inzwischen angehalten oder ist neu gestartet – bitte noch "
                                      "einmal versuchen.", 504)
                if left <= 0:
                    raise ActionError("Das Matter-Programm hat nicht rechtzeitig geantwortet – bitte noch einmal "
                                      "versuchen.", 504)
                self._news.wait(min(left, 1.0))
        return got[0]

    # ------------------------------------------------------------------ what the program says
    def _message(self, text: str) -> None:
        try:
            data = json.loads(text)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        ident = data.get("message_id")
        if isinstance(ident, str):
            with self._lock:
                done = self._asked.pop(ident, None)
            if done:
                done(data)
        elif isinstance(data.get("event"), str):
            self._take_event(data["event"], data.get("data"))
        elif "schema_version" in data:   # the first message of every connection
            self._take_info(data)

    def _take_info(self, data) -> None:
        if not isinstance(data, dict):
            return
        version = re.search(r"\d+(?:\.\d+){1,3}", str(data.get("sdk_version") or ""))
        with self._lock:
            self._info = {"version": version[0] if version else None, "bluetooth": data.get("bluetooth_enabled") is True}

    def _take_nodes(self, answer: dict) -> None:
        """The answer to start_listening: every device there is."""
        items = answer.get("result")
        if not isinstance(items, list):
            log.warning("Matter: Das Matter-Programm nennt seine Geräte nicht (%s)", str(answer.get("details"))[:200])
            with self._lock:
                client = self._client
            if client:
                client.close()
            return
        with self._news:
            nodes = {}
            for item in items[:MAX_NODES]:
                nid, node = self._read_node(item)
                if node:   # its values may be minutes old: look() asks for fresh ones at once
                    nodes[nid] = {**node, "heard": (self._nodes.get(nid) or {}).get("heard")}
            self._nodes, self._state, self._problem = nodes, "connected", None
            self._find_devices()
            away = sum(1 for n in nodes.values() if not n["available"])
            self._news.notify_all()
        log.info("Matter: mit dem Matter-Programm verbunden – %d Gerät(e)%s", len(nodes),
                 f", davon {away} nicht erreichbar" if away else "")

    def _read_node(self, item) -> tuple[int, dict | None]:
        """A device as the app keeps it (with self._lock held: one that can be reached gets the next message's number)."""
        nid = item.get("node_id") if isinstance(item, dict) else None
        if not isinstance(nid, int) or isinstance(nid, bool) or not 0 < nid < 10 ** 18:
            return 0, None
        attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
        parents = item.get("endpoint_parents") if isinstance(item.get("endpoint_parents"), dict) else {}
        self._seq += item.get("available") is True
        return nid, {"available": item.get("available") is True, "lost": False, "bridge": item.get("is_bridge") is True,
                     "paired": _text(item.get("date_commissioned"), 40),
                     "values": {path: value for key, value in attributes.items() if (path := _path(key))},
                     "parents": {int(k): v for k, v in parents.items() if str(k).isdigit() and isinstance(v, int)},
                     "heard": None, "seq": self._seq, "metered": {}, "asked": None, "tries": 0}

    def _take_node(self, item, new: bool = False) -> int | None:
        """A device that was paired or that changed (reachable again, no longer, or what it consists of)."""
        said = None
        with self._news:
            nid, node = self._read_node(item)
            if node is None or (nid not in self._nodes and len(self._nodes) >= MAX_NODES):
                return None
            old, now = self._nodes.get(nid), time.time()
            back = node["available"] and (new or old is None or not old["available"])   # with what it says now
            if old:
                node.update(heard=old["heard"], metered=old["metered"], asked=old["asked"], tries=old["tries"],
                            lost=old["lost"] and not back)
                if not node["available"]:   # no word from the device: what it said last counts, and no command is confirmed
                    node.update(values=old["values"], seq=old["seq"])
            if back:
                node.update(heard=now, metered={path[:2]: now for path in node["values"] if path[1] in (POWER, ENERGY)},
                            tries=0)
            self._nodes[nid] = node
            self._find_devices()
            name = self._title(nid)
            if old and old["available"] != node["available"]:
                said = "ist wieder erreichbar" if node["available"] else "ist nicht erreichbar"
            self._news.notify_all()
        if said:
            log.info("Matter: %s %s", name, said)
        return nid

    def _drop(self, nid) -> None:
        with self._news:
            if isinstance(nid, int) and self._nodes.pop(nid, None):
                self._find_devices()
            self._news.notify_all()

    def _take_event(self, kind: str, data) -> None:
        if kind == "attribute_updated" and isinstance(data, list) and len(data) == 3:
            self._take_values(data[0], {data[1]: data[2]})
        elif kind in ("node_added", "node_updated"):
            self._take_node(data, new=kind == "node_added")
        elif kind == "node_removed":
            self._drop(data)
        elif kind == "node_event" and isinstance(data, dict):   # it started, its button was pressed …
            self._take_values(data.get("node_id"), {})
        elif kind == "server_info_updated":
            self._take_info(data)

    def _take_values(self, nid, values: dict) -> None:
        """A device said something itself – at least that it is there."""
        now, back = time.time(), None
        with self._news:
            node = self._nodes.get(nid) if isinstance(nid, int) else None
            if node is None:
                return
            again = False
            for key, value in values.items():
                path = key if isinstance(key, tuple) else _path(key)
                if path is None:
                    continue
                again = again or path[1] in (DESCRIPTOR, BASIC, BRIDGED, TOPOLOGY) or path not in node["values"]
                node["values"][path] = value
                if path[1] in (POWER, ENERGY):
                    node["metered"][path[:2]] = now
            self._seq += 1
            if node["lost"]:
                back = self._title(nid)
            node.update(heard=now, seq=self._seq, lost=False, tries=0)
            if again:
                self._find_devices()
            self._news.notify_all()
        if back:
            log.info("Matter: %s antwortet wieder", back)

    def _find_devices(self) -> None:
        """The plugs and lamps in all the devices, in the order of pairing (with self._lock held)."""
        found: dict[str, dict] = {}
        for nid in sorted(self._nodes):
            node = self._nodes[nid]
            values = node["values"]
            kinds = {e: set(_types(value)) for (e, cluster, attribute), value in sorted(values.items(), key=lambda x: x[0])
                     if cluster == DESCRIPTOR and attribute == 0}
            plugs = [e for e, types in kinds.items() if types & PLUGS and not types & LIGHTS and (e, ON_OFF, 0) in values]
            for e, types in kinds.items():
                kind = "plug" if e in plugs else "light" if types & LIGHTS and (e, ON_OFF, 0) in values else None
                if kind is None or len(found) >= MAX_DEVICES:
                    continue
                ident = f"matter-{nid}-{e}"
                own = (e, BRIDGED, 17) in values or (e, BRIDGED, 5) in values   # behind a bridge: with a name of its own
                where = (e, BRIDGED) if own else (0, BASIC)
                found[ident] = {"ieee": ident, "node": nid, "endpoint": e, "kind": kind,
                                "model": _model(_text(values.get((*where, 1))), _text(values.get((*where, 3)))),
                                "label": _text(values.get((*where, 5)), 40), "behind": own,
                                "caps": _caps(e, values) if kind == "light" else None,
                                "meter": _meter(e, plugs, values, node["parents"]) if kind == "plug" else None}
        self._devices = found

    def _title(self, nid: int) -> str:   # for the log, with self._lock held
        values = (self._nodes.get(nid) or {}).get("values") or {}
        model = _model(_text(values.get((0, BASIC, 1))), _text(values.get((0, BASIC, 3))))
        return f"Gerät {nid}" + (f" ({model})" if model else "")

    # ------------------------------------------------------------------ the devices (heizapp.service)
    def problem(self) -> str | None:
        """Why no device can be reached at the moment, in words – None while the Matter program runs."""
        with self._lock:
            state, problem = self._state, self._problem
        if self.folder is None:
            return "Matter gibt es nur auf dem Raspberry Pi."
        if state == "off":
            return "Das Matter-Programm läuft nicht."
        if state == "connecting":
            return "Die App verbindet sich gerade mit dem Matter-Programm."
        return f"Keine Verbindung zum Matter-Programm ({problem})." if state != "connected" else None

    def busy(self) -> str | None:
        """Why the program should not be stopped just now, in words – None: nothing against it."""
        with self._lock:
            pairing = self._pairing and self._pairing["state"] == "running"
        return "Gerade wird ein Matter-Gerät angelernt." if pairing else None

    def _of_kind(self, kind: str) -> list[dict]:
        with self._lock:
            return [dict(d) for d in self._devices.values() if d["kind"] == kind]

    def plugs(self) -> list[dict]:
        """The plugs, in the order of pairing: {ieee (their id), model, label (the name a bridge or another app gave)}."""
        return self._of_kind("plug")

    def lights(self) -> list[dict]:
        """The lamps, in the order of pairing: {ieee (their id), model, label, caps (see _caps)}."""
        return self._of_kind("light")

    def plug(self, ident: str) -> dict | None:
        """What a plug said last: {state: ON | OFF | None, power (W), power_at (when it said that), energy_wh (its meter),
        at (when it said that – without a meter: its power), power_on_behavior (None: it has no such setting), measures,
        gone (it cannot be reached), heard, seq} – None: there is no such plug."""
        return self._device_view(ident, "plug")

    def light(self, ident: str) -> dict | None:
        """What a lamp said last: {state: ON | OFF | None, brightness (0–254), color_temp (mired), mode (color_temp, xy or
        hs), caps, gone (it cannot be reached), heard, seq} – None: there is no such lamp."""
        return self._device_view(ident, "light")

    def _device_view(self, ident: str, kind: str) -> dict | None:
        with self._lock:
            device = self._devices.get(ident)
            if device is None or device["kind"] != kind:
                return None
            node, values = self._nodes[device["node"]], self._values(device)
            view = {"state": values["state"], "gone": self._state != "connected" or self._gone(node, device),
                    "heard": node["heard"], "seq": node["seq"]}
            if kind == "light":
                return {**view, "brightness": values["brightness"], "color_temp": values["color_temp"],
                        "mode": values["color_mode"], "caps": dict(device["caps"])}
            power_at, meter_at = (node["metered"].get((device["meter"], cluster)) for cluster in (POWER, ENERGY))
            return {**view, "power": values["power"], "power_at": power_at, "energy_wh": values["energy_wh"],
                    "at": power_at if values["energy_wh"] is None else meter_at,
                    "power_on_behavior": values["power_on_behavior"], "measures": device["meter"] is not None}

    @staticmethod
    def _gone(node: dict, device: dict | None = None) -> bool:
        """It cannot be reached: the program says so, it did not answer the app – or the bridge it is behind says so."""
        if not node["available"] or node["lost"]:
            return True
        return device is not None and node["values"].get((device["endpoint"], BRIDGED, 17)) is False

    def _values(self, device: dict) -> dict:
        """The values of a plug or a lamp in Zigbee2MQTT's words (with self._lock held)."""
        values, e, m = self._nodes[device["node"]]["values"], device["endpoint"], device["meter"]
        on, startup = values.get((e, ON_OFF, 0)), _number(values.get((e, ON_OFF, STARTUP_ON_OFF)), 0, 2)
        power, energy = values.get((m, POWER, 8)), values.get((m, ENERGY, 1))
        watts = _number(power, -5000, MAX_POWER * 1000)   # around zero a meter may say a little less than nothing
        wh = _number(energy.get("0"), 0, MAX_ENERGY * 1000) if isinstance(energy, dict) else None
        return {"state": {True: "ON", False: "OFF"}.get(on) if isinstance(on, bool) else None,
                "brightness": _number(values.get((e, LEVEL, 0)), 0, 254),
                "color_temp": _number(values.get((e, COLOR, 7)), *MIRED),
                "color_mode": MODES.get(_number(values.get((e, COLOR, 8)), 0, 2)),
                "power_on_behavior": {0: "off", 1: "on", 2: "toggle"}.get(startup, "previous")
                if (e, ON_OFF, STARTUP_ON_OFF) in values else None,
                "power": None if watts is None else round(max(watts, 0) / 1000, 1),
                "energy_wh": None if wh is None else round(wh / 1000, 3)}

    def mac(self, ident: str) -> set[str]:
        """The hardware addresses of a device's connections (AABBCCDDEEFF) – the app may know it by WLAN already."""
        with self._lock:
            device = self._devices.get(ident)
            links = self._nodes[device["node"]]["values"].get((0, DIAGNOSTICS, 0)) if device else None
        found = set()
        for link in links if isinstance(links, list) else []:
            try:
                raw = base64.b64decode(link.get("4") or "", validate=True) if isinstance(link, dict) else b""
            except (binascii.Error, ValueError, TypeError):
                continue
            if len(raw) == 6 and any(raw):
                found.add(raw.hex().upper())
        return found

    # ------------------------------------------------------------------ commands and questions
    def send(self, ident: str, payload: dict, what: str = "set") -> int | None:
        """A command (set) or a question (get) to a device, in Zigbee2MQTT's words. Returns its number, counted with the
        devices' messages – wait() waits for its confirmation or a newer message – or None if it cannot go out."""
        with self._lock:
            device = self._devices.get(ident)
            if device is None or self._state != "connected":
                return None
            steps = self._question(device, payload) if what == "get" else self._commands(device, payload)
            self._seq += 1
            number = self._seq
        return number if steps and self._next(number, steps) else None

    def _commands(self, device: dict, payload: dict) -> list[tuple[str, dict, dict]]:
        """What to send for a payload, one after the other – each with what is true once the device confirmed it. On
        comes first (with the brightness, if one is wanted): a lamp that is off takes no colour."""
        e, values, steps = device["endpoint"], self._nodes[device["node"]]["values"], []

        def command(cluster: int, name: str, means: dict, **body) -> None:
            steps.append(("device_command", {"node_id": device["node"], "endpoint_id": e, "cluster_id": cluster,
                                             "command_name": name, "payload": body},
                          {(e, c, a): value for (c, a), value in means.items()}))
        state, level = payload.get("state"), payload.get("brightness")
        if state == "OFF":
            command(ON_OFF, "Off", {(ON_OFF, 0): False})
            return steps
        if level is not None and (device["caps"] or {}).get("dim"):
            level = int(level)
            command(LEVEL, "MoveToLevelWithOnOff", {(ON_OFF, 0): True, (LEVEL, 0): level}, level=level, **AT_ONCE)
        elif state == "ON":
            command(ON_OFF, "On", {(ON_OFF, 0): True})
        mired, color = payload.get("color_temp"), payload.get("color")
        if mired is not None:
            command(COLOR, "MoveToColorTemperature", {(COLOR, 7): int(mired), (COLOR, 8): 2},
                    colorTemperatureMireds=int(mired), **COLOR_AT_ONCE)
        elif isinstance(color, dict):
            can = values.get((e, COLOR, 16394))
            if isinstance(can, int) and can & 1:
                hue, saturation = round(color["hue"] % 360 / 360 * 254), round(color["saturation"] / 100 * 254)
                command(COLOR, "MoveToHueAndSaturation", {(COLOR, 0): hue, (COLOR, 1): saturation, (COLOR, 8): 0},
                        hue=hue, saturation=saturation, **COLOR_AT_ONCE)
            else:
                x, y = _xy(color["hue"], color["saturation"])
                command(COLOR, "MoveToColor", {(COLOR, 3): x, (COLOR, 4): y, (COLOR, 8): 1}, colorX=x, colorY=y,
                        **COLOR_AT_ONCE)
        if payload.get("power_on_behavior") == "on" and (e, ON_OFF, STARTUP_ON_OFF) in values:
            steps.append(("write_attribute", {"node_id": device["node"], "attribute_path": f"{e}/{ON_OFF}/{STARTUP_ON_OFF}",
                                              "value": 1}, {(e, ON_OFF, STARTUP_ON_OFF): 1}))
        return steps

    def _question(self, device: dict, wanted) -> list[tuple[str, dict, None]]:
        """Ask a device for its state – and what else is wanted of it (brightness, color_temp, power)."""
        e, m, values = device["endpoint"], device["meter"], self._nodes[device["node"]]["values"]
        paths = [(e, ON_OFF, 0)] + [path for key, path in (
            ("brightness", (e, LEVEL, 0)), ("color_temp", (e, COLOR, 7)), ("color_temp", (e, COLOR, 8)),
            ("power", (m, POWER, 8)), ("power", (m, ENERGY, 1))) if key in wanted and path in values]
        return [("read_attribute", {"node_id": device["node"], "attribute_path": ["/".join(map(str, p)) for p in paths]}, None)]

    def _next(self, number: int, steps: list) -> bool:
        """The first of a command's steps; the others follow, each once the one before is confirmed."""
        command, args, means = steps[0]
        with self._lock:
            sent = self._seq

        def done(answer: dict) -> None:
            result = answer.get("result")
            status = result[0].get("Status") if command == "write_attribute" and isinstance(result, list) and result \
                and isinstance(result[0], dict) else 0
            if "error_code" in answer or status:
                self._not_done(number, args["node_id"], answer if "error_code" in answer else {"details": f"Status {status}"},
                               sent)
                return
            self._take_values(args["node_id"], means if means is not None else result if isinstance(result, dict) else {})
            if len(steps) == 1:
                with self._news:
                    self._end(number, True)
            elif not self._next(number, steps[1:]):
                self._not_done(number, args["node_id"], {"details": "keine Verbindung"}, sent)
        return self._ask(command, args, done)

    def _end(self, number: int, confirmed: bool) -> None:   # with self._lock held; not every command is waited for
        self._ended[number] = confirmed
        while len(self._ended) > MAX_ENDED:
            del self._ended[min(self._ended)]
        self._news.notify_all()

    def _not_done(self, number: int, nid: int, answer: dict, sent: int) -> None:
        """A command failed – whoever waits for it need not wait any longer. No answer at all: the device is lost. Not one
        that said something since the command went out (after the message number sent): with power again a device says so
        just before the program gives up the old command. The next look() asks it, to be sure."""
        with self._news:
            node, silent = self._nodes.get(nid), answer.get("error_code") in UNREACHED
            title = self._title(nid)
            self._end(number, False)
            if node and not silent:   # it refused: so it is there
                self._seq += 1
                node["seq"] = self._seq
            there = bool(node and node["seq"] > sent)
            fresh = bool(silent and node and node["available"] and not node["lost"] and not there)
            if fresh:
                node.update(lost=True, asked=time.monotonic())
            elif silent and there:
                node["tries"] = max(node["tries"], 1)
        if fresh:
            log.info("Matter: %s antwortet nicht", title)
        elif not silent:
            log.warning("Matter: %s hat einen Befehl abgelehnt – %s", title, str(answer.get("details"))[:200])

    def wait(self, ident: str, after: int, check, timeout: float) -> dict | None:
        """Wait until the device confirmed the command with the number after (send) – whatever it was told since – or said
        something newer for which check(values) is true; returns its values – None after timeout seconds, or at once when
        the command failed."""
        deadline = time.monotonic() + timeout
        with self._news:
            while True:
                device, confirmed = self._devices.get(ident), self._ended.pop(after, None)
                if device is None or confirmed is False:
                    return None
                if confirmed:
                    return self._values(device)
                if self._nodes[device["node"]]["seq"] > after:
                    values = self._values(device)
                    if check(values):
                        return values
                left = deadline - time.monotonic()
                if left <= 0 or self._client is None:
                    return None
                self._news.wait(min(left, 1.0))

    def answers(self, ident: str, timeout: float) -> bool | None:
        """Does a device answer? None: the question could not go out."""
        after = self.send(ident, {"state": ""}, "get")
        return None if after is None else self.wait(ident, after, lambda values: True, timeout) is not None

    @staticmethod
    def _said(node: dict, devices: list[dict]) -> float:
        """When a device said last what the app has to know: anything at all – and of a plug that measures, its meter. It
        may say its power all the time, and the meter only when it goes up."""
        times = [node["heard"] or 0.0]
        for d in devices:
            meters = [node["metered"].get((d["meter"], cluster), 0.0) for cluster, attribute in ((POWER, 8), (ENERGY, 1))
                      if (d["meter"], cluster, attribute) in node["values"]]
            times += meters[-1:]
        return min(times)

    def look(self) -> None:
        """Every round of the app (about every 10 s): ask each device that has said nothing for a while for its values –
        one that did not answer once more at once, then as lost every few minutes. Waits for nothing."""
        now, clock, ask = time.time(), time.monotonic(), []
        with self._lock:
            if self._state != "connected":
                return
            for nid, node in self._nodes.items():
                devices = [d for d in self._devices.values() if d["node"] == nid]
                if not node["available"] or not devices or node["asked"] == float("inf"):   # inf: a question is out
                    continue
                due = (node["asked"] is None or clock - node["asked"] >= self.lost) if node["lost"] else (
                    node["tries"] > 0 or now - self._said(node, devices) >= self.quiet)
                if due:
                    paths = []
                    for d in devices:
                        paths += self._question(d, ("brightness", "color_temp", "power"))[0][1]["attribute_path"]
                    node["asked"] = float("inf")
                    ask.append((nid, list(dict.fromkeys(paths))))
        for nid, paths in ask:
            if not self._ask("read_attribute", {"node_id": nid, "attribute_path": paths},
                             lambda answer, nid=nid: self._looked(nid, answer)):
                self._looked(nid, None)

    def _looked(self, nid: int, answer: dict | None) -> None:
        """The answer to a question of look() – None: it could not go out."""
        said, result = None, (answer or {}).get("result")
        with self._lock:
            node = self._nodes.get(nid)
            if node is None:
                return
            node["asked"] = time.monotonic()
            if answer is not None and not isinstance(result, dict) and not node["lost"]:
                node["tries"] += 1
                if node["tries"] >= 2:
                    node["lost"], said = True, self._title(nid)
        if isinstance(result, dict):
            self._take_values(nid, result)
        if said:
            log.info("Matter: %s antwortet nicht mehr – ohne Strom?", said)

    # ------------------------------------------------------------------ pairing and removing
    def pair(self, code) -> dict:
        """„Matter-Gerät“ in „+ Gerät hinzufügen“: look for the new device with this code and take it in – in the
        background; view()["pairing"] says how it goes. A code that cannot be right is refused at once."""
        code = clean_code(code)
        problem = self.problem()
        if problem:
            raise ActionError(problem, 409)
        logs.keep_secret(code)
        job = {"id": secrets.token_hex(4), "state": "running", "since": time.time(), "node": None, "error": None}
        with self._lock:
            if self._pairing and self._pairing["state"] == "running":
                raise ActionError("Gerade wird schon ein Matter-Gerät angelernt.", 409)
            before, self._pairing = self._pairing, job
        try:
            answer = self._request("parse_onboarding_payload", {"code": code}, self.answer)
            if "error_code" in answer:
                raise ActionError(_pair_failure(answer, False))
        except BaseException:
            with self._lock:
                self._pairing = before
            raise
        threading.Thread(target=self._pair, args=(job, code), name="matter-anlernen", daemon=True).start()
        return {"pairing": job["id"]}

    def _pair(self, job: dict, code: str) -> None:
        node, error, details = None, None, ""
        try:
            dataset = self.router.dataset() if self.router else None
            if dataset and "error_code" in (said := self._request("set_thread_dataset", {"dataset": dataset}, self.answer)):
                log.warning("Matter: Der Zugang zum Thread-Netz ging nicht an das Matter-Programm – %s",
                            str(said.get("details"))[:200])
            with self._lock:
                bluetooth = self._info.get("bluetooth") is True
            log.info("Matter: Ein neues Gerät wird gesucht%s%s", "" if bluetooth else " – nur im Heimnetz (kein Bluetooth)",
                     "" if dataset else " – ohne Thread-Netz")
            answer = self._request("commission_with_code", {"code": code, "network_only": not bluetooth,
                                                            "discovery_timeout_s": self.find}, self.pair_wait)
            if "error_code" in answer:
                error, details = _pair_failure(answer, bluetooth), f"{answer.get('reason')}: {answer.get('details')}"[:300]
            else:
                node = self._take_node(answer.get("result"), new=True)
                error = None if node else "Das Matter-Programm nennt das neue Gerät nicht."
        except ActionError as exc:
            error = str(exc)
        except Exception:
            log.exception("Matter: Fehler beim Anlernen")
            error = "Unerwarteter Fehler beim Anlernen – Einzelheiten stehen im Protokoll."
        with self._news:
            job.update(state="failed" if error else "done", node=node, error=error)
            what = [d["kind"] for d in self._devices.values() if d["node"] == node] if node else []
            title = self._title(node) if node else ""
            self._news.notify_all()
        if error:
            log.warning("Matter: Anlernen hat nicht geklappt – %s%s", error, f" ({details})" if details else "")
        else:
            log.info("Matter: %s angelernt – %s", title, ", ".join(
                {"plug": "Steckdose", "light": "Lampe"}[kind] for kind in what) or "diese Geräteart kennt die App noch nicht")

    def remove(self, nid: int) -> dict:
        """„Entfernen“: the device leaves the Matter program. Returns {ids: what it was in the app, message}."""
        with self._lock:
            node = self._nodes.get(nid)
            title, gone = self._title(nid), node is None or self._gone(node)
            ids = [i for i, d in self._devices.items() if d["node"] == nid]
        if node is None:
            raise ActionError("Dieses Matter-Gerät gibt es nicht (mehr).", 404)
        answer = self._request("remove_node", {"node_id": nid}, self.remove_wait)
        if "error_code" in answer and answer["error_code"] != 5:   # 5: it is gone already
            log.warning("Matter: %s ließ sich nicht entfernen – %s", title, str(answer.get("details"))[:200])
            raise ActionError("Das Gerät ließ sich nicht entfernen – bitte noch einmal versuchen.", 502)
        self._drop(nid)   # the program's event may have come first
        log.info("Matter: %s entfernt%s", title, " – es war nicht erreichbar" if gone else "")
        return {"ids": ids, "message": "Das Gerät ist entfernt." + (
            " Es war nicht erreichbar und weiß davon nichts: Vor dem nächsten Anlernen muss es zurückgesetzt werden."
            if gone else "")}

    # ------------------------------------------------------------------ what the page shows
    def view(self) -> dict:
        """{state, problem, version, bluetooth, pairing (the last one: {id, state, seconds, node, error}), nodes: [{node,
        model, firmware, via (wifi | lan | thread), gone, heard, paired_at, bridge, devices: [{id, kind}], others: what
        the app does not know yet}]}."""
        problem = self.problem()
        with self._lock:
            job, nodes = self._pairing, []
            for nid in sorted(self._nodes):
                node = self._nodes[nid]
                values = node["values"]
                links = values.get((0, DIAGNOSTICS, 0))
                kinds = [VIA.get(link.get("7")) for link in links if isinstance(link, dict) and link.get("1") is not False] \
                    if isinstance(links, list) else []
                devices = [{"id": i, "kind": d["kind"]} for i, d in self._devices.items() if d["node"] == nid]
                known = {d["endpoint"] for d in self._devices.values() if d["node"] == nid}
                others = [OTHERS.get(t, "anderes Gerät") for (e, cluster, attribute), value in sorted(values.items())
                          if cluster == DESCRIPTOR and attribute == 0 and e not in known for t in _types(value)]
                nodes.append({"node": nid, "model": _model(_text(values.get((0, BASIC, 1))), _text(values.get((0, BASIC, 3)))),
                              "firmware": _text(values.get((0, BASIC, 10)), 40), "via": next(filter(None, kinds), None),
                              "gone": self._gone(node), "heard": node["heard"], "paired_at": node["paired"],
                              "bridge": node["bridge"], "devices": devices, "others": sorted(set(filter(None, others)))})
            return {"state": self._state, "problem": problem, "version": self._info.get("version"),
                    "bluetooth": self._info.get("bluetooth"), "find": round(self.find),
                    "pairing": {"id": job["id"], "state": job["state"], "seconds": round(time.time() - job["since"]),
                                "node": job["node"], "error": job["error"]} if job else None, "nodes": nodes}

    def summary(self) -> str:
        """One line for the protocol overview."""
        v = self.view()
        if v["problem"]:
            return v["problem"]
        kinds = [d["kind"] for n in v["nodes"] for d in n["devices"]]
        parts = [f"{kinds.count(kind)} {word}" for kind, word in (("plug", "Steckdose(n)"), ("light", "Lampe(n)"))
                 if kind in kinds]
        away = sum(1 for n in v["nodes"] if n["gone"])
        return (f"Matter-Programm {v['version'] or '?'} läuft · {'mit' if v['bluetooth'] else 'ohne'} Bluetooth · "
                f"{len(v['nodes'])} Gerät(e)" + (f", darin {' und '.join(parts)}" if parts else "")
                + (f" · {away} nicht erreichbar" if away else ""))
