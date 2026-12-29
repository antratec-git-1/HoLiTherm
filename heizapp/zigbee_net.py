"""Das Zigbee-Netz aus Sicht der App: über Mosquitto mit Zigbee2MQTT reden – Geräte suchen, zeigen, entfernen.

Beim Installieren legt install.py die Anmeldung der App bei Mosquitto in zigbee-mqtt.json ab (im Datenordner, nur für
die App lesbar). Damit verbindet sich die App mit Mosquitto (nur auf diesem Pi) und liest, was Zigbee2MQTT meldet: ob
es läuft (bridge/state), Version, Funkkanal und die Firmware des Sticks (bridge/info), die angelernten Geräte
(bridge/devices), was gerade passiert (bridge/event) und die Werte jedes Geräts (zigbee2mqtt/<IEEE-Adresse>). „Geräte
suchen“ öffnet das Netz für 3 Minuten (bridge/request/permit_join), „Entfernen“ meldet ein Gerät ab
(bridge/request/device/remove).

Von jedem Thermostat hält die App alle Werte, die sie braucht (THERMOSTAT_KEYS), von jeder Steckdose mit Strommessung
die ihren (PLUG_KEYS) – und wann sich das Gerät zuletzt gemeldet hat. Befehle an ein Gerät gehen als
zigbee2mqtt/<IEEE-Adresse>/set hinaus, Nachfragen als …/get; was ein Thermostat daraus macht, steht in heizapp.trv.
Eine Steckdose gilt als Steckdose, wenn sie einen Schalter (state) und eine Leistungsmessung (power) hat – so wie die
SONOFF S60ZBTPF; die App ordnet sie einer AeroFlow zu (heizapp.service). Eine Lampe ist, was Zigbee2MQTT als Licht
(„light“) mit einem Schalter (state) beschreibt – Hue, IKEA FLOALT und JETSTRÖM, Innr und andere, ohne Liste der
Modelle; dazu, ob sie sich dimmen lässt (brightness) und welche Lichtfarben sie kann (color_temp, in Mired). Die App
hält von ihr LIGHT_KEYS. Ein Schalter (IKEA RODRET, Hue Smart Button, Hue Dimmschalter …) ist, was Tastendrücke meldet
(action) und sonst nichts schaltet; jeden frischen Tastendruck gibt die App an on_action weiter – nie einen gespeicherten
(retained), der nach einem Neustart noch einmal ankommt. Für die Schalter legt die App Zigbee-Gruppen an
(bridge/request/group/…, bridge/groups) und koppelt einen Schalter direkt mit einer Gruppe (bridge/request/device/bind).
Ein Raumfühler (SONOFF SNZB-02, Aqara, Tuya …) ist, was eine Temperatur misst (temperature) und sonst keins der Geräte
oben ist – dazu oft die Luftfeuchte (humidity). Die App hält von ihm CLIMATE_KEYS. Er schläft und meldet sich von
selbst: wenn sich etwas ändert, sonst in Abständen, meist höchstens stündlich (ab 0.5.0). Ab welcher Änderung, stellt
Zigbee2MQTT beim Anlernen ein (bridge/devices: configured_reportings) – bei SONOFF erst ab 1 °C. „Auf 0,2 °C stellen“
bittet Zigbee2MQTT, den Fühler schon ab 0,2 °C melden zu lassen (bridge/request/device/reporting/configure); das geht
nur, solange er wach ist (ab 0.5.1). Ein Kontakt an einer Klappe, einer Tür oder einem Fenster (Shelly BLU Door/Window
Outdoor ZB, SONOFF SNZB-04P …) ist, was auf und zu meldet (contact: true heißt zu) und selbst nichts bewegt – für die
App ein Briefkasten (ab 0.5.43): Geht seine Klappe auf, sagt sie es an on_contact weiter. Was daraus wird („Post ist
da“), steht in heizapp.service.

Nach dem Anlernen sagt die App heizapp.zigbee Bescheid (on_paired); dort fragt sie eine neue Lampe oder Steckdose
einmal nach ihrem Zustand (answers) – ab 0.5.2.

„Funknetz prüfen“ (ab 0.5.17) bittet Zigbee2MQTT um seine Netzkarte (bridge/request/networkmap): Es fragt den Stick und
jede Steckdose und Lampe nacheinander nach ihren Nachbarn und antwortet erst am Ende, nach bis zu zwei Minuten. Was die
Karte sagt – welches Gerät über welche Station funkt –, liest heizapp.funknetz. Die letzte Karte steht ab 0.5.28 in
zigbee-funknetz.json neben data.json, mit den Geräten, die sich seitdem neu verbunden haben: Sie gilt auch nach einem
Neustart der App noch. Beim Suchen lässt sich seit 0.5.17 auch sagen, über welche Station sich ein neues Gerät anmelden
soll (permit_join mit device): Ein Gerät mit Batterie bleibt bei der Station, über die es sich angemeldet hat. Ein Gerät,
das Zigbee2MQTT schon kennt, meldet sich beim neuen Anlernen nur zurück (device_announce); eingerichtet wird es dabei
nicht noch einmal, darum bittet die App darum (bridge/request/device/configure).

„Firmware einspielen“ bittet Zigbee2MQTT darum (bridge/request/device/ota_update/update). Zigbee2MQTT antwortet erst,
wenn das Update vorbei ist – nach 10 bis 100 Minuten. Bis dahin meldet das Gerät alle 30 Sekunden, wie weit es ist
(update.progress, update.remaining). Es gibt immer nur ein Update zur Zeit, wie Zigbee2MQTT es empfiehlt.
"""
from __future__ import annotations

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

from . import files, funknetz, logs
from .mqtt import Client, MqttError
from .service import ActionError

log = logging.getLogger("heizapp.zigbee")
LOGIN = "zigbee-mqtt.json"
BASE = "zigbee2mqtt"
SEARCH = 180               # seconds the network stays open for new thermostats (Zigbee2MQTT allows up to 254)
ANSWER = 10.0              # seconds Zigbee2MQTT has to answer a request …
REMOVE = 45.0              # … to remove a device: it waits for the device's answer first
VIA = 30.0                 # … to open one station for new devices: it waits for that station's answer
CHECK_LEAST = 180.0        # … and for „Funknetz prüfen“: at least this long, …
CHECK_EACH = 30.0          # … and this much for the stick and every plug and lamp (it asks a silent one twice, 5 s apart)
CONFIGURE = 60.0           # … to set up a device again: it must be awake, and Zigbee2MQTT asks it many things
LATE = 15.0                # seconds after the search ended in which a known device still counts as paired in it
RETRY = (2.0, 5.0, 10.0, 30.0, 60.0)   # pauses between attempts to reach Mosquitto
NEW = 15 * 60              # seconds a device that has just joined is marked as new
MAX_LOGIN = 4096
MAX_DEVICES = 200
IEEE = re.compile(r"0x[0-9a-f]{16}")
BIND_WAIT = 30.0           # seconds Zigbee2MQTT has to couple a switch: it waits for the switch's answer
TEMPERATURE = "msTemperatureMeasurement"   # the Zigbee cluster a room sensor measures the temperature in
FINE_STEP = 20             # „Auf 0,2 °C stellen“: a room sensor reports from this change on (in 0.01 °C) …
FINE_EVERY = (60, 3600)    # … at most every minute, at least every hour (seconds)
MAX_GROUPS = 100
TOPICS = [f"{BASE}/bridge/state", f"{BASE}/bridge/info", f"{BASE}/bridge/devices", f"{BASE}/bridge/groups",
          f"{BASE}/bridge/event", f"{BASE}/bridge/response/#", f"{BASE}/bridge/logging", f"{BASE}/+"]
COUNTERS = re.compile(r"\[NCP COUNTERS\] ?(\d+(?:,\d+){0,99})")   # the Zigbee stick's counters, hourly in the log
INTERVIEW = {"PENDING": "pending", "IN_PROGRESS": "running", "SUCCESSFUL": "done", "FAILED": "failed"}
# what the app keeps of a thermostat's state (the names of the TRV-ZBT in Zigbee2MQTT, see heizapp.trv – and those of
# the Aqara W600, see heizapp.w600)
THERMOSTAT_KEYS = frozenset({
    "local_temperature", "occupied_heating_setpoint", "system_mode", "running_state", "local_temperature_calibration",
    "frost_protection_temperature", "open_window", "open_window_detected", "child_lock", "battery", "linkquality",
    "fault_status", "temporary_mode_mode", "temporary_mode_duration", "temporary_mode_target_temperature",
    "schedule_active_group", "schedule_group_to_edit", "weekly_schedule_status", "temperature_sensor_select",
    "external_temperature_input", "smart_temperature_control", "heating_valve_position", "idle_valve_position",
    "temperature_accuracy", "update", "last_seen",
    *(f"weekly_schedule_{day}" for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
                                           "sunday")),
    "position", "sensor", "external_temperature_problem", "local_temperature_internal", "window_open", "window_detection",
    "valve_alarm", "voltage", "calibrated", "anti_freeze_temperature", "schedule", "preset", "override_active",
    "temperature_control_abnormal_notification", "schedule_upload_status", "temperature_setpoint_hold_duration",
    *(f"preset_{name}_temperature" for name in ("home", "away", "sleep", "vacation", "wind_down"))})
# … and of a plug with power metering (the names of the SONOFF S60ZBTPF in Zigbee2MQTT; others use the same)
PLUG_KEYS = frozenset({"state", "power", "current", "voltage", "energy", "energy_today", "energy_yesterday",
                       "energy_month", "power_on_behavior", "linkquality", "update", "last_seen"})
# … and of a lamp (the names Zigbee2MQTT uses for every light: brightness 0–254, color_temp in mired)
LIGHT_KEYS = frozenset({"state", "brightness", "color_temp", "color_mode", "power_on_behavior", "linkquality", "update",
                        "last_seen"})
# … and of a switch (its battery; what was pressed, action, is not kept: it is news only once)
BUTTON_KEYS = frozenset({"battery", "voltage", "linkquality", "update", "last_seen"})
# … and of a motion sensor (the names of the Hue motion sensor in Zigbee2MQTT; IKEA, Aqara, SONOFF use the same)
DETECTOR_KEYS = frozenset({"occupancy", "presence", "illuminance", "temperature", "battery", "voltage",
                           "motion_sensitivity", "led_indication", "occupancy_timeout", "linkquality", "update",
                           "last_seen"})
# … and of a room sensor for temperature and humidity (the names Zigbee2MQTT uses for all of them: SONOFF SNZB-02,
# Aqara, Tuya …)
CLIMATE_KEYS = frozenset({"temperature", "humidity", "battery", "voltage", "linkquality", "update", "last_seen"})
# … and of a contact at a flap, a door, a window (the names of the Shelly BLU Door/Window Outdoor ZB; others use the same)
CONTACT_KEYS = frozenset({"contact", "battery", "battery_low", "voltage", "linkquality", "update", "last_seen"})
KEPT_KEYS = THERMOSTAT_KEYS | PLUG_KEYS | LIGHT_KEYS | BUTTON_KEYS | DETECTOR_KEYS | CLIMATE_KEYS | CONTACT_KEYS
MIRED = (50, 1000)         # colour temperatures accepted from a lamp, in mired (20000 K to 1000 K)
MAX_POWER = 50000          # W accepted from a plug (the S60ZBTPF takes up to 4000 W)
MAX_ENERGY = 10 ** 7       # kWh accepted from a plug's meter
MAX_LUX = 200000           # lx accepted from a motion sensor (bright sunshine: about 100 000)
DAYLIGHT = {"bright": True, "dim": False}   # what a motion sensor without lux says of the brightness (illumination)
DAYLIGHT_WORD = (0.2, 3.0)   # seconds after a motion began within which it says that: a message then has this motion's
                             # word, also when it says the same again (SNZB-03P, 21.12.2026: after 0.48 s – the motion
                             # itself came twice within 0.01 s)
CONTACT_QUIET = 3 * 3600   # seconds of silence after which „open“ said once more is a new opening: the „closed“ in between
                           # got lost (a metal box) – sooner it may be a mere report of the battery, which repeats it
UPDATE_KEYS = ("state", "installed_version", "latest_version", "progress", "remaining")
OTA = "device/ota_update/update"   # Zigbee2MQTT answers this request only when the firmware update is over
OTA_START = 10 * 60        # seconds Zigbee2MQTT may take to begin a firmware update before the app gives up on it …
OTA_GRACE = 2 * 60         # … and to answer after the device stopped reporting its progress
OTA_KEEP = 24 * 3600       # seconds the result of a firmware update stays on the page
OTA_CHECK = "device/ota_update/check"   # „is there a newer firmware?“: Zigbee2MQTT wakes the device for it …
OTA_CHECK_WAIT = 100.0     # … gives it 60 seconds to answer, then reads its list on the Internet


def _json(payload: bytes):
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _wh(kwh):
    return round(kwh * 1000, 3) if kwh is not None else None


def _text(value, limit: int = 120) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _number(value, low: float, high: float):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if low <= value <= high else None


def _plain(value):
    """A value of a device as the app keeps it – only simple values, short texts and the firmware update's state."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:300]
    if isinstance(value, dict):
        return {k: value[k] for k in UPDATE_KEYS if isinstance(value.get(k), (str, int, float))}
    return None


def _seen(value) -> float | None:
    """last_seen as Zigbee2MQTT writes it – ISO 8601 or milliseconds since 1970 – as time.time()."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value / 1000 if value > 1e11 else float(value)
    if isinstance(value, str):
        try:
            at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (at if at.tzinfo else at.astimezone()).timestamp()
    return None


def _reason(exc: BaseException) -> str:
    """Why Mosquitto could not be reached, in words."""
    if isinstance(exc, MqttError):
        return str(exc)
    if isinstance(exc, ConnectionRefusedError):
        return "Mosquitto läuft nicht (Verbindung abgelehnt)"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "Mosquitto antwortet nicht"
    return getattr(exc, "strerror", None) or str(exc) or type(exc).__name__


def _failure(text: str) -> str:
    """Zigbee2MQTT's error (in English) in plain words for the page – its details go to the log."""
    if re.search(r"time(d)? ?out|after \d+ ?ms|no response|delivery failed|mac_no_ack|nwk_no_route", text, re.I):
        return "Das Gerät hat nicht geantwortet – vielleicht schläft es gerade oder ist zu weit vom Pi weg."
    return f"Zigbee2MQTT meldet: {text}"


def _ota_failure(text: str) -> str:
    """Why a firmware update failed, in plain words for the page – Zigbee2MQTT's own words go to the log."""
    if re.search(r"did(n't| not) respond|no response|time(d)? ?out|delivery failed|mac_no_ack|nwk_no_route", text, re.I):
        return "Das Thermostat hat nicht geantwortet – bitte später noch einmal versuchen."
    if re.search(r"battery", text, re.I):
        return "Die Batterie ist zu schwach für ein Update – bitte zuerst neue Batterien einsetzen."
    if re.search(r"abort", text, re.I):
        return "Das Thermostat hat das Update abgebrochen – bitte später noch einmal versuchen."
    return f"Zigbee2MQTT meldet: {text}"


def _version(side) -> str:
    """The firmware before or after an update, as Zigbee2MQTT's answer gives it (software_build_id is optional)."""
    side = side if isinstance(side, dict) else {}
    return str(side.get("software_build_id") or side.get("file_version") or "?")


def _features(e: dict) -> list:
    found = e.get("features")
    return [f for f in found if isinstance(f, dict)] if isinstance(found, list) else []


def _measuring_plug(exposes: list) -> bool:
    """A plug that measures: one switch (state – not state_l1 … of a switch with several outlets) and the power it
    lets through (power, in W)."""
    switch = any(e.get("type") == "switch" and any(f.get("property") == "state" for f in _features(e))
                 for e in exposes if isinstance(e, dict))
    power = any(e.get("type") == "numeric" and e.get("property") == "power" for e in exposes if isinstance(e, dict))
    return switch and power


def _light(exposes: list) -> dict | None:
    """A lamp: one light with a switch (state – not state_l1 … of a device with several lights) – and what it can do
    besides on and off: dim (brightness) and which colour temperatures (color_temp, its range in mired). None: no
    lamp."""
    for e in exposes:
        if not (isinstance(e, dict) and e.get("type") == "light"):
            continue
        found = {f.get("property"): f for f in _features(e)}
        if "state" not in found:
            continue
        temp = found.get("color_temp")
        low = _number(temp.get("value_min"), *MIRED) if temp else None
        high = _number(temp.get("value_max"), *MIRED) if temp else None
        return {"dim": "brightness" in found,
                "temp": [low or 153, high or 500] if temp and (low or 153) < (high or 500) else None,
                "color": "color" in found}
    return None


def _button(exposes: list) -> list[str] | None:
    """A switch: what its buttons report (the values of action, e.g. on, off, brightness_move_up). None: no switch."""
    for e in exposes:
        if isinstance(e, dict) and e.get("type") == "enum" and e.get("property") == "action":
            values = e.get("values") if isinstance(e.get("values"), list) else []
            return [v for v in values if isinstance(v, str) and 0 < len(v) <= 40][:60]
    return None


def _detector(exposes: list) -> dict | None:
    """A motion sensor: what tells that someone moves (occupancy – or presence, of a sensor that also sees people who
    sit still) – and what it can besides: measure the brightness (lux) or only tell bright from dark (bright: the SONOFF
    SNZB-03P), measure the temperature (temp), how sensitive it is (sensitivity: the values it takes – None: not to be
    set) and whether its light blinks at a motion (led: to be set). None: no motion sensor."""
    found = {e["property"]: e for e in exposes if isinstance(e, dict) and isinstance(e.get("property"), str)}
    prop = next((p for p in ("occupancy", "presence") if (found.get(p) or {}).get("type") == "binary"), None)
    if prop is None:
        return None

    def settable(e: dict | None) -> bool:   # access: 1 in the state, 2 to be set (…/set), 4 to be asked (…/get)
        return bool(e) and isinstance(e.get("access"), int) and not isinstance(e["access"], bool) and e["access"] & 2
    sens, led, light = found.get("motion_sensitivity"), found.get("led_indication"), found.get("illumination") or {}
    values = [v for v in (sens.get("values") if isinstance(sens.get("values"), list) else [])
              if isinstance(v, str) and 0 < len(v) <= 20][:10] if settable(sens) and sens.get("type") == "enum" else []
    words = light.get("values") if light.get("type") == "enum" and isinstance(light.get("values"), list) else []
    return {"prop": prop, "lux": (found.get("illuminance") or {}).get("type") == "numeric",
            "bright": all(word in words for word in DAYLIGHT),
            "temp": (found.get("temperature") or {}).get("type") == "numeric", "sensitivity": values or None,
            "led": settable(led) and led.get("type") == "binary"}


def _climate(exposes: list) -> dict | None:
    """A room sensor: it measures the temperature (temperature, in °C) – and maybe the humidity (humidity: whether it
    says it). None: no room sensor."""
    found = {e["property"]: e for e in exposes if isinstance(e, dict) and isinstance(e.get("property"), str)}
    if (found.get("temperature") or {}).get("type") != "numeric":
        return None
    return {"humidity": (found.get("humidity") or {}).get("type") == "numeric"}


def _contact(exposes: list) -> bool:
    """A contact at a flap, a door or a window: it says whether that is closed (contact) – and moves nothing itself: a door
    lock or the drive of a garage door says it too."""
    return (any(isinstance(e, dict) and e.get("type") == "binary" and e.get("property") == "contact" for e in exposes)
            and not any(isinstance(e, dict) and e.get("type") in ("switch", "cover", "lock", "fan") for e in exposes))


def _reporting(item: dict) -> tuple[int | None, float | None]:
    """Where a device measures the temperature (its endpoint) and from what change on it reports it (°C) – as
    Zigbee2MQTT set it up (bridge/devices: endpoints, configured_reportings). None: not known."""
    endpoints = item.get("endpoints") if isinstance(item.get("endpoints"), dict) else {}
    for key, endpoint in endpoints.items():
        if not (isinstance(endpoint, dict) and str(key).isdigit() and 0 < int(key) < 241):
            continue
        clusters = endpoint.get("clusters") if isinstance(endpoint.get("clusters"), dict) else {}
        inputs = clusters.get("input") if isinstance(clusters.get("input"), list) else []
        reportings = endpoint.get("configured_reportings")
        found = next((r for r in (reportings if isinstance(reportings, list) else [])
                      if isinstance(r, dict) and r.get("cluster") == TEMPERATURE
                      and r.get("attribute") in ("measuredValue", 0)), None)
        if TEMPERATURE in inputs or found:
            change = _number(found.get("reportable_change"), 1, 10000) if found else None
            return int(key), (round(change / 100, 2) if change is not None else None)
    return None, None


def _definition(item: dict, device: dict) -> None:
    """Model, maker and what the device can do – from bridge/devices or the event of a finished interview."""
    definition = item.get("definition") if isinstance(item.get("definition"), dict) else None
    if definition is None:
        return
    exposes = definition.get("exposes") if isinstance(definition.get("exposes"), list) else []
    thermostat = any(isinstance(e, dict) and e.get("type") == "climate" for e in exposes)
    light = None if thermostat else _light(exposes)
    plug = not thermostat and light is None and _measuring_plug(exposes)
    detector = None if thermostat or light is not None or plug else _detector(exposes)
    other = thermostat or light is not None or plug or detector is not None
    contact = not other and _contact(exposes)   # one that measures the temperature too stays a contact
    other = other or contact
    actions = None if other else _button(exposes)
    climate = None if other or actions is not None else _climate(exposes)   # a switch that measures stays a switch
    device.update(model=_text(definition.get("model"), 60) or device.get("model"),
                  vendor=_text(definition.get("vendor"), 60) or device.get("vendor"),
                  description=_text(definition.get("description"), 160),
                  thermostat=thermostat, plug=plug, light=light is not None, light_caps=light,
                  button=actions is not None, button_actions=actions, detector=detector is not None,
                  detector_caps=detector, contact=contact, climate=climate is not None, climate_caps=climate)
    if isinstance(item.get("supported"), bool):
        device["supported"] = item["supported"]


def _kind(device: dict) -> str | None:
    """What a device is for the app: thermostat, plug, light … – None: nothing it knows."""
    return next((kind for kind in funknetz.KINDS if device.get(kind)), None)


class ZigbeeNet:
    """The connection to Zigbee2MQTT, in a thread of its own that comes back after every break."""

    def __init__(self, folder: str | Path | None, retry: tuple[float, ...] = RETRY, kept: str | os.PathLike | None = None):
        self.folder = Path(folder) if folder else None
        self.kept = Path(kept) if kept else None     # the last map of „Funknetz prüfen“, for after a restart
        self.retry = retry
        self.answer, self.remove_wait, self.search_time = ANSWER, REMOVE, SEARCH
        self.via_wait, self.check_least, self.check_each = VIA, CHECK_LEAST, CHECK_EACH
        self._lock = threading.Lock()                # guards the fields below
        self._news = threading.Condition(self._lock)  # signalled when Zigbee2MQTT answers a request
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._client: Client | None = None
        self._broker = "off"        # off: no login yet (programs not installed) · connecting · connected · error
        self._problem: str | None = None   # why Mosquitto cannot be reached
        self._bridge: str | None = None    # Zigbee2MQTT: "online" | "offline" | None (not heard of)
        self._info: dict = {}
        self._devices: dict[str, dict] = {}   # ieee -> device, in Zigbee2MQTT's order (the order of pairing)
        self._values: dict[str, dict] = {}    # ieee -> the device's latest values, as the Zigbee page shows them
        self._states: dict[str, dict] = {}    # ieee -> {values, heard, seq, boost_since}: what a thermostat said last
        self._seq = 0                         # number of the latest message from any device
        self._joined: dict[str, float] = {}   # ieee -> when it joined
        self._announced: dict[str, float] = {}   # ieee -> when it last connected anew: a lamp or a plug got power, a
                                                 # battery device was paired again or changed its station
        self._again: dict[str, float] = {}    # ieee -> when a known battery device was paired again (in a search)
        self._permit_end: float | None = None   # time.time() at which the network closes again
        self._closed_at = 0.0                 # … when it last did
        self._via: str | None = None          # the only station that lets new devices in: „pi“ (the stick) or its ieee
        self._gone = 0                        # how often Zigbee2MQTT stopped: no answer comes to what it was asked before
        self._waiting: dict[str, dict | None] = {}   # transaction -> Zigbee2MQTT's answer, None until it comes
        self._groups: dict[str, dict] = {}    # friendly name -> {id, members: [ieee]} – the groups in Zigbee2MQTT
        self._groups_known = False            # … once Zigbee2MQTT said them (bridge/groups)
        self._pressed: dict[str, tuple[str, float]] = {}   # ieee -> (action, time.time()): a switch's last press
        self.on_action = None                 # on_action(ieee, action): a fresh press – it must not wait (MQTT thread)
        # ieee -> what a motion sensor said: {occupied (None: not yet), at (time.time() someone moved last – while
        # occupied the time of its last such word), since (when that motion began), lux, lux_at (when it measured that
        # brightness: the value changed – None: not known, e.g. from a retained message)}
        self._motion: dict[str, dict] = {}
        self.on_motion = None                 # on_motion(ieee, occupied): someone moves – or no longer (MQTT thread)
        self.on_daylight = None               # on_daylight(ieee): a sensor said during a motion whether it is bright
        # ieee -> what a contact said: {open (None: not yet), at (when its flap moved last, time.time() – None: not known)}
        self._contact: dict[str, dict] = {}
        self.on_contact = None                # on_contact(ieee, open, at, sure): its flap moved (MQTT thread – no waiting)
        # the counters of the Zigbee stick (Ember: in the order of EmberCounterType), as Zigbee2MQTT logs them every hour
        # – read and set back to 0 each time: (time.time(), [numbers]); on_counters(numbers) with every new line
        self._counters: tuple[float, list[int]] | None = None
        self.on_counters = None               # on_counters(numbers) – it must not wait (MQTT thread)
        self._online_at = 0.0                 # when Zigbee2MQTT last said „online“ while the app listened (time.time())
        self.on_online = None                 # on_online(): Zigbee2MQTT is back – it started (anew) (MQTT thread)
        self.on_paired = None                 # on_paired(ieee): its interview just succeeded (MQTT thread – no waiting)
        self.on_again = None                  # on_again(ieee): a known battery device was paired again (the same)
        self.on_search = None                 # on_search(): a search for devices begins (in the thread that asked for it)
        self.name_of = None                   # name_of(ieee, kind) -> what the app calls a device (heizapp.service)
        self._checking: float | None = None   # „Funknetz prüfen“ runs since (time.time())
        self._check_error: str | None = None  # … why the last one failed – None: it did not
        # … the last map: {began, at (time.time()), found (funknetz.read), moved: {who connected anew since it began}}
        self._map: dict | None = self._kept_map()
        self._writing = threading.Lock()      # one at a time writes it into its file
        # ieee -> firmware update: {transaction, started, firmware (before), seen (last progress report), progress,
        # result: None until it is over, then {ok, message, at}}
        self._ota: dict[str, dict] = {}

    # ------------------------------------------------------------------ the thread
    def start(self) -> None:
        if self.folder is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="zigbee-mqtt", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            client = self._client
        if client:
            client.close()

    def wake(self) -> None:
        """Try at once (e.g. right after the installation) instead of after the pause."""
        self._wake.set()

    def _pause(self, seconds: float) -> None:
        self._wake.wait(seconds)
        self._wake.clear()

    def _run(self) -> None:
        failures, said = 0, None
        while not self._stop.is_set():
            login = self._login()
            if login is None:   # the programs are not installed (yet)
                with self._lock:
                    self._broker, self._problem = "off", None
                self._pause(10.0)
                continue
            client = Client(login["host"], login["port"], login["user"], login["password"],
                            client_id=f"holitherm-{secrets.token_hex(4)}", on_message=self._message)
            with self._lock:
                self._broker = "connecting"
            try:
                client.connect()
                client.subscribe(TOPICS)
            except (MqttError, OSError, ValueError) as exc:
                client.close()
                problem = _reason(exc)
                if problem != said:
                    log.warning("Zigbee: keine Verbindung zu Mosquitto – %s", problem)
                    said = problem
                with self._lock:
                    self._broker, self._problem = "error", problem
                self._pause(self.retry[min(failures, len(self.retry) - 1)])
                failures += 1
                continue
            with self._lock:
                self._client, self._broker, self._problem = client, "connected", None
            log.info("Zigbee: mit Mosquitto verbunden")
            failures, said = 0, None
            try:
                client.loop(self._stop)
            except (MqttError, OSError, ValueError) as exc:
                if not self._stop.is_set():
                    log.warning("Zigbee: Verbindung zu Mosquitto unterbrochen – %s", _reason(exc))
            finally:
                client.close()
                with self._news:
                    self._client, self._broker, self._bridge = None, "connecting", None
                    self._news.notify_all()
            self._pause(self.retry[0])

    def _login(self) -> dict | None:
        """The app's login at Mosquitto, as install.py left it; None while there is none."""
        try:
            with open(self.folder / LOGIN, "rb") as fh:
                raw = fh.read(MAX_LOGIN + 1)
            login = json.loads(raw) if len(raw) <= MAX_LOGIN else None
        except (OSError, ValueError):
            return None
        if not (isinstance(login, dict) and isinstance(login.get("host"), str) and isinstance(login.get("user"), str)
                and isinstance(login.get("password"), str) and isinstance(login.get("port"), int)
                and 0 < login["port"] < 65536):
            return None
        logs.keep_secret(login["password"])
        return login

    # ------------------------------------------------------------------ what Zigbee2MQTT says
    def _message(self, topic: str, payload: bytes, retained: bool) -> None:
        if not topic.startswith(BASE + "/"):
            return
        name = topic[len(BASE) + 1:]
        if name == "bridge/state":
            data = _json(payload)
            state = data.get("state") if isinstance(data, dict) else payload.decode("utf-8", "replace").strip()
            self._take_state(state if state in ("online", "offline") else None, retained)
        elif name == "bridge/info":
            self._take_info(_json(payload))
        elif name == "bridge/devices":
            self._take_devices(_json(payload))
        elif name == "bridge/groups":
            self._take_groups(_json(payload))
        elif name == "bridge/event":
            self._take_event(_json(payload))
        elif name.startswith("bridge/response/"):
            self._take_answer(_json(payload))
        elif name == "bridge/logging":
            self._take_log(payload)
        elif "/" not in name and name != "bridge":
            self._take_values(name, _json(payload), retained)

    def _take_state(self, state: str | None, retained: bool = False) -> None:
        with self._news:
            before, self._bridge = self._bridge, state
            if state != "online":
                self._close()
                self._gone += 1
                self._news.notify_all()   # whoever waits for an answer: none comes any more
            elif not retained:   # said just now – not how it was when the app subscribed
                self._online_at = time.time()
        if state != before and state:
            log.info("Zigbee: Zigbee2MQTT %s", "läuft" if state == "online" else "ist aus")
            if state == "online" and not retained and self.on_online:
                self.on_online()

    def _take_log(self, payload: bytes) -> None:
        """A line of Zigbee2MQTT's log (bridge/logging, every line but its debugging ones): only the counters of the
        Zigbee stick matter here – „[NCP COUNTERS] 362,506,55,…“, every hour, for that hour (Ember sticks)."""
        if b"[NCP COUNTERS]" not in payload:   # most lines: at once out
            return
        data = _json(payload)
        text = data.get("message") if isinstance(data, dict) else None
        found = COUNTERS.search(text) if isinstance(text, str) else None
        if not found:
            return
        numbers = [int(x) for x in found.group(1).split(",")]
        with self._lock:
            self._counters = (time.time(), numbers)
        if self.on_counters:
            self.on_counters(numbers)

    def counters(self) -> tuple[float, list[int]] | None:
        """The stick's counters of the last hour Zigbee2MQTT logged: (when, numbers) – None: none yet."""
        with self._lock:
            return (self._counters[0], list(self._counters[1])) if self._counters else None

    def online_at(self) -> float:
        """When Zigbee2MQTT last said „online“ while the app listened (0: not since the app runs)."""
        with self._lock:
            return self._online_at

    def busy(self) -> str | None:
        """Why Zigbee2MQTT should not start anew just now, in words – None: nothing against it."""
        with self._lock:
            return self._busy(time.time())

    def _busy(self, now: float) -> str | None:   # with self._lock held
        if self._permit_end and self._permit_end > now and self._bridge == "online":
            return "Gerade werden Geräte gesucht."
        if self._updating(now):
            return "Gerade wird eine Firmware eingespielt."
        return "Gerade wird das Funknetz geprüft." if self._checking is not None else None

    def _close(self) -> None:   # with self._lock held: the network lets no new devices in any more
        if self._permit_end:
            self._closed_at = min(time.time(), self._permit_end)
        self._permit_end = self._via = None

    def _take_info(self, data) -> None:
        if not isinstance(data, dict):
            return
        network = data.get("network") if isinstance(data.get("network"), dict) else {}
        coordinator = data.get("coordinator") if isinstance(data.get("coordinator"), dict) else {}
        meta = coordinator.get("meta") if isinstance(coordinator.get("meta"), dict) else {}
        firmware = _text(meta.get("revision"), 40)   # the stick's, e.g. "7.4.5 [GA]" (EmberZNet) – else from its parts
        if not firmware and all(isinstance(meta.get(k), int) and not isinstance(meta.get(k), bool)
                                for k in ("major", "minor", "patch")):
            firmware = f"{meta['major']}.{meta['minor']}.{meta['patch']}"
        end = _number(data.get("permit_join_end"), 0, 1e15)
        with self._lock:
            self._info = {"version": _text(data.get("version"), 40),
                          "channel": _number(network.get("channel"), 11, 26),
                          "coordinator": _text(coordinator.get("type"), 40),
                          "firmware": firmware,
                          "restart_required": data.get("restart_required") is True}
            if data.get("permit_join") is True:
                self._permit_end = end / 1000 if end else self._permit_end or time.time() + self.search_time
            else:
                self._close()

    def _take_devices(self, data) -> None:
        if not isinstance(data, list):
            return
        devices: dict[str, dict] = {}
        for item in data:
            if len(devices) >= MAX_DEVICES:
                break
            if not isinstance(item, dict) or item.get("type") == "Coordinator":
                continue
            ieee = item.get("ieee_address")
            if not (isinstance(ieee, str) and IEEE.fullmatch(ieee)):
                continue
            state = INTERVIEW.get(item.get("interview_state"))
            if state is None:
                state = ("running" if item.get("interviewing") is True
                         else "done" if item.get("interview_completed") is True else "pending")
            device = {"ieee": ieee, "name": _text(item.get("friendly_name"), 80) or ieee,
                      "type": item.get("type") if item.get("type") in ("Router", "EndDevice") else None,
                      "model": _text(item.get("model_id"), 60), "vendor": _text(item.get("manufacturer"), 60),
                      "description": None, "supported": item.get("supported") is True, "thermostat": False,
                      "plug": False, "light": False, "light_caps": None, "button": False, "button_actions": None,
                      "detector": False, "detector_caps": None, "contact": False, "climate": False, "climate_caps": None,
                      "climate_endpoint": None, "climate_step": None, "interview": state,
                      "power": _text(item.get("power_source"), 40),
                      "firmware": _text(item.get("software_build_id"), 40)}
            _definition(item, device)
            if device["climate"]:
                device["climate_endpoint"], device["climate_step"] = _reporting(item)
            devices[ieee] = device
        with self._lock:
            for ieee in set(self._devices) - set(devices):
                self._values.pop(ieee, None)
                self._states.pop(ieee, None)
                self._ota.pop(ieee, None)
                self._motion.pop(ieee, None)
                self._contact.pop(ieee, None)
            self._devices = devices

    def _take_groups(self, data) -> None:
        if not isinstance(data, list):
            return
        groups: dict[str, dict] = {}
        for item in data[:MAX_GROUPS]:
            name = _text(item.get("friendly_name"), 80) if isinstance(item, dict) else None
            gid = _number(item.get("id"), 1, 65535) if name else None
            if gid is None:
                continue
            members = item.get("members") if isinstance(item.get("members"), list) else []
            groups[name] = {"id": int(gid), "members": [m["ieee_address"] for m in members[:MAX_DEVICES] if isinstance(m, dict)
                                                        and isinstance(m.get("ieee_address"), str)
                                                        and IEEE.fullmatch(m["ieee_address"])]}
        with self._lock:
            self._groups, self._groups_known = groups, True

    def _take_event(self, data) -> None:
        if not (isinstance(data, dict) and isinstance(data.get("data"), dict)):
            return
        kind, info = data.get("type"), data["data"]
        ieee = info.get("ieee_address")
        if not (isinstance(ieee, str) and IEEE.fullmatch(ieee)):
            return
        said, paired, again, moved, now = None, False, False, False, time.time()
        with self._lock:
            device = self._devices.get(ieee)
            if kind in ("device_joined", "device_interview") and device is None and len(self._devices) < MAX_DEVICES:
                device = self._devices[ieee] = {
                    "ieee": ieee, "name": _text(info.get("friendly_name"), 80) or ieee, "type": None, "model": None,
                    "vendor": None, "description": None, "supported": False, "thermostat": False, "plug": False,
                    "light": False, "light_caps": None, "button": False, "button_actions": None, "detector": False,
                    "detector_caps": None, "contact": False, "climate": False, "climate_caps": None,
                    "climate_endpoint": None, "climate_step": None, "interview": "pending", "power": None,
                    "firmware": None}
            if kind == "device_joined":
                self._joined[ieee] = now
                said = f"neues Gerät {ieee} meldet sich an"
            elif kind == "device_announce" and device is not None:
                self._announced[ieee] = now
                if device["type"] == "EndDevice" and device["interview"] == "done" \
                        and now - self._joined.get(ieee, 0.0) > 60:   # a new one says it too, while it is paired
                    again = max(self._permit_end or 0.0, self._closed_at + LATE) > now
                    if again:
                        self._again[ieee] = now
                    said = f"Gerät {ieee} " + ("ist neu angelernt – es war schon bekannt" if again
                                               else "hat sich neu verbunden")
            elif kind == "device_interview" and device is not None:
                status = {"started": "running", "successful": "done", "failed": "failed"}.get(info.get("status"))
                if status:
                    device["interview"] = status
                    _definition(info, device)
                    paired = status == "done"
                    if status != "running":
                        what = " ".join(filter(None, (device["vendor"], device["model"]))) or "unbekanntes Modell"
                        said = (f"Gerät {ieee} angelernt – {what}" if status == "done"
                                else f"Anlernen von {ieee} hat nicht geklappt")
            elif kind == "device_leave":
                self._devices.pop(ieee, None)
                self._values.pop(ieee, None)
                self._states.pop(ieee, None)
                self._ota.pop(ieee, None)
                self._motion.pop(ieee, None)
                self._contact.pop(ieee, None)
                said = f"Gerät {ieee} hat das Netz verlassen"
            if self._map and ieee not in self._map["moved"] and self._anew(ieee, self._map["began"]):
                self._map["moved"].add(ieee)
                moved = True
        if moved:
            self._keep_map()
        if said:
            log.info("Zigbee: %s", said)
        if paired and self.on_paired:
            self.on_paired(ieee)
        if again and self.on_again:
            self.on_again(ieee)

    def _take_answer(self, data) -> None:
        if not isinstance(data, dict):
            return
        transaction = data.get("transaction")
        if not isinstance(transaction, str):
            return
        with self._news:
            if transaction in self._waiting and self._waiting[transaction] is None:
                self._waiting[transaction] = data
                self._news.notify_all()
                return
            ieee = next((i for i, job in self._ota.items() if job["transaction"] == transaction and job["result"] is None),
                        None)
            if ieee is None:
                return
            if data.get("status") == "ok":
                body = data.get("data") if isinstance(data.get("data"), dict) else {}
                said = self._ota_over(ieee, True, f"Firmware von {ieee} eingespielt ({_version(body.get('from'))} → "
                                                  f"{_version(body.get('to'))})")
            else:
                detail = _text(data.get("error"), 300) or "ohne Meldung"
                said = self._ota_over(ieee, False, f"Firmware-Update von {ieee} hat nicht geklappt – Zigbee2MQTT "
                                                   f"meldet: {detail}", _ota_failure(detail))
        self._ota_log(*said)

    def _take_values(self, name: str, data, retained: bool = False) -> None:
        if not isinstance(data, dict):
            return
        values = {"battery": _number(data.get("battery"), 0, 100), "signal": _number(data.get("linkquality"), 0, 255),
                  "temperature": _number(data.get("local_temperature"), -40, 99),
                  "last_seen": _text(data.get("last_seen"), 40),
                  "switch": data.get("state") if data.get("state") in ("ON", "OFF") else None,   # a plug, a lamp
                  "brightness": _number(data.get("brightness"), 0, 254),   # a lamp
                  "power": _number(data.get("power"), 0, MAX_POWER),
                  "energy_today": _number(data.get("energy_today"), 0, MAX_ENERGY)}
        now, seen = time.time(), _seen(data.get("last_seen"))
        heard = min(seen or now, now)   # a retained message may be old: its last_seen says
        kept = {k: _plain(v) for k, v in data.items() if k in KEPT_KEYS}
        with self._news:
            ieee = name if IEEE.fullmatch(name) else next(
                (key for key, device in self._devices.items() if device["name"] == name), None)
            if ieee is None or (ieee not in self._devices and len(self._values) >= MAX_DEVICES):
                return
            self._values.setdefault(ieee, {}).update({k: v for k, v in values.items() if v is not None})
            state = self._states.setdefault(ieee, {"values": {}, "heard": 0.0, "seq": 0, "boost_since": None,
                                                   "upload_since": None})
            if kept.get("temporary_mode_mode") == "boost" and state["values"].get("temporary_mode_mode") != "boost":
                state["boost_since"] = heard
            upload = kept.get("schedule_upload_status")   # a W600's weekly plan on its way to it (heizapp.w600)
            if upload is not None and upload != state["values"].get("schedule_upload_status"):
                state["upload_since"] = now
            state["values"] = {**state["values"], **kept}
            update, job = kept.get("update"), self._ota.get(ieee)
            if isinstance(update, dict) and update.get("state") == "updating" and job and job["result"] is None:
                job["seen"], job["progress"] = now, _number(update.get("progress"), 0, 100)
            self._seq += 1
            before = state["heard"]
            state["heard"], state["seq"] = max(before, heard), self._seq
            self._news.notify_all()
            action = data.get("action")   # a press – only a fresh one: a retained message is old news
            pressed = (not retained and isinstance(action, str) and 0 < len(action) <= 40
                       and (self._devices.get(ieee) or {}).get("button") is True)
            if pressed:
                self._pressed[ieee] = (action, now)
            caps = (self._devices.get(ieee) or {}).get("detector_caps")
            changed, told = self._take_motion(ieee, data, caps, retained, now, heard) if caps else (None, False)
            closed, contact = data.get("contact"), (self._devices.get(ieee) or {}).get("contact") is True
            flap = (self._take_contact(ieee, not closed, heard, before, heard < before or (retained and seen is None))
                    if isinstance(closed, bool) else None)
        if pressed and self.on_action:
            self.on_action(ieee, action)
        if flap and contact and self.on_contact:   # a door lock says it too
            self.on_contact(ieee, *flap)
        if changed is not None and self.on_motion:
            self.on_motion(ieee, changed)
        elif told and self.on_daylight:
            self.on_daylight(ieee)

    def _take_motion(self, ieee: str, data: dict, caps: dict, retained: bool, now: float,
                     heard: float) -> tuple[bool | None, bool]:
        """What a motion sensor said (with self._lock held): someone moves or no longer, the brightness. Returns first
        True when someone began to move, False when the motion ended – None: no news (a retained message is old news:
        it only says how it was when the sensor said it); then whether it said during a motion if it is bright: a sensor
        without lux does so once per motion, half a second after its beginning – until then Zigbee2MQTT repeats its
        last word."""
        m = self._motion.setdefault(ieee, {"occupied": None, "at": None, "since": None, "lux": None, "lux_at": None,
                                           "bright": None, "bright_at": None})
        occupied = data.get(caps["prop"]) if isinstance(data.get(caps["prop"]), bool) else None
        lux = _number(data.get("illuminance"), 0, MAX_LUX) if caps.get("lux") else None
        if lux is not None:
            if not retained and lux != m["lux"]:   # Zigbee2MQTT repeats the last value with every message
                m["lux_at"] = now
            m["lux"] = lux
        word = data.get("illumination") if caps.get("bright") else None
        bright = DAYLIGHT.get(word) if isinstance(word, str) else None
        if occupied is None:
            return None, False
        if retained:
            if bright is not None:   # what Zigbee2MQTT repeats from now on
                m["bright"] = bright
            if m["occupied"] is None:
                m.update(occupied=occupied, at=heard if occupied else None, since=heard if occupied else None)
            return None, False
        began, ended = occupied and m["occupied"] is not True, not occupied and m["occupied"] is True
        if occupied or ended:
            m["at"] = now
        if began:
            m["since"] = now
        m["occupied"] = occupied
        told = bright is not None and (m["bright"] is not None and bright != m["bright"] or (
            occupied and DAYLIGHT_WORD[0] <= now - m["since"] <= DAYLIGHT_WORD[1]
            and (m["bright_at"] or 0.0) < m["since"]))
        if told:
            m.update(bright=bright, bright_at=now)
        elif bright is not None:   # the first message since the app started repeats an old word
            m["bright"] = bright
        return True if began else False if ended else None, told and occupied

    def _take_contact(self, ieee: str, opened: bool, heard: float, before: float,
                      old: bool) -> tuple[bool, float, bool] | None:
        """A contact said whether its flap is open (with self._lock held): (open, when, sure), if that just moved – None: no
        news. Zigbee2MQTT repeats the last word with every message of the device (a report of its battery) and after its own
        start: the same word is no news, and neither is a message that is older than the last one (old; before: when the
        device had spoken last). The first word of all only says how it is: since when, nobody knows. A „closed“ that got
        lost on its way out of a metal box would leave the flap open for ever, and the next letter unnoticed: „open“ once
        more after CONTACT_QUIET without a word counts as a new opening – only not as a sure one."""
        c = self._contact.setdefault(ieee, {"open": None, "at": None})
        known = c["open"]
        if old and known is not None:
            return None
        c["open"] = opened
        again = opened and known is True and heard - before >= CONTACT_QUIET
        if known is None or (opened is known and not again):
            return None
        c["at"] = heard
        return opened, heard, not again

    # ------------------------------------------------------------------ the actions
    def search(self, on: bool, via: str | None = None) -> None:
        """Open the network for new devices for 3 minutes – or close it again. via: only over this station – funknetz.PI
        (the stick itself) or the address of a plug or a lamp. A battery device stays with the station it joined over."""
        body, name = {"time": self.search_time if on else 0}, None
        if on:
            with self._lock:
                checking, station = self._checking is not None, self._devices.get(via or "")
            if checking:
                raise ActionError("Gerade wird das Funknetz geprüft. Bitte erst danach Geräte suchen.", 409)
            if via == funknetz.PI:
                body["device"] = "coordinator"
            elif via:
                if station is None or station["type"] != "Router":
                    raise ActionError("Diese Station ist nicht (mehr) im Zigbee-Netz.", 404)
                body["device"], name = via, self._name(via, _kind(station))
            if self.on_search:
                self.on_search()
        if "device" in body:   # Zigbee2MQTT opens it besides those that are still open: close them all first
            self._request("permit_join", {"time": 0}, self.answer)
        try:
            self._request("permit_join", body, self.via_wait if name else self.answer)
        except ActionError as exc:
            if name and exc.status in (502, 504):
                raise ActionError(f"„{name}“ hat nicht geantwortet – hat das Gerät Strom? Bitte noch einmal versuchen oder "
                                  "eine andere Station wählen.", exc.status) from exc
            raise
        with self._lock:
            if on:
                self._permit_end, self._via = time.time() + self.search_time, via
            else:
                self._close()
        log.info("Zigbee: Suche nach neuen Geräten %s", f"für {self.search_time} s gestartet" + (
            f", nur über „{name}“" if name else ", nur direkt über den Pi" if via else "") if on else "beendet")

    def searching(self) -> bool:
        """Devices are searched – or were until a moment ago: one that joined at the last second counts, too."""
        with self._lock:
            return max(self._permit_end or 0.0, self._closed_at + LATE) > time.time()

    def configure(self, ieee: str) -> None:
        """Have Zigbee2MQTT set up a device again: what it reports and when, whom a switch tells its presses. It does so by
        itself only for a device that is new to it – and only one that is awake takes it."""
        self._request("device/configure", {"id": ieee}, CONFIGURE)

    # ------------------------------------------------------------------ „Funknetz prüfen“ (heizapp.funknetz)
    def check(self) -> None:
        """Ask Zigbee2MQTT for the map of the network, in the background. It asks the stick and every plug and lamp, one
        after the other – up to two minutes, longer with many or silent ones –, and until then the devices react late:
        so only when someone asks for it, and not while devices are searched or a firmware goes in."""
        problem = self.problem()
        if problem:
            raise ActionError(problem, 409)
        with self._lock:
            busy = self._busy(time.time())
            if busy:
                raise ActionError(f"{busy} Bitte einen Moment warten." if self._checking is not None
                                  else f"{busy} Das Funknetz bitte erst danach prüfen.", 409)
            self._checking = time.time()
            stations = 1 + sum(1 for d in self._devices.values() if d["type"] == "Router")
        log.info("Zigbee: Das Funknetz wird geprüft (Pi und %d Steckdosen und Lampen)", stations - 1)
        threading.Thread(target=self._run_check, args=(max(self.check_least, self.check_each * (stations + 1)),),
                         name="zigbee-funknetz", daemon=True).start()

    def _run_check(self, wait: float) -> None:
        with self._lock:
            began = self._checking or time.time()
        found, problem = None, "Zigbee2MQTT hat eine Karte geschickt, mit der die App nichts anfangen kann."
        try:
            answer = self._request("networkmap", {"type": "raw", "routes": False}, wait)
            found = funknetz.read(answer.get("value"))
        except ActionError as exc:
            problem = str(exc)
        except Exception as exc:   # a background check must never take the app down, nor stay at „wird geprüft“
            log.exception("Zigbee: Fehler beim Prüfen des Funknetzes")
            problem = f"interner Fehler: {exc}"
        now = time.time()
        with self._lock:
            self._checking, self._check_error = None, None if found else problem
            if found:
                self._map = {"began": began, "at": now, "found": found,
                             "moved": {ieee for ieee in self._devices if self._anew(ieee, began)}}
        if found is None:
            log.warning("Zigbee: Das Funknetz ließ sich nicht prüfen – %s", problem)
            return
        log.info("Zigbee: Funknetz geprüft (%d s) – %s", round(now - began),
                 funknetz.summary(self._check_view()["result"]))
        self._keep_map()

    def _check_view(self) -> dict:
        """The last check for the page: {running, seconds (since when it runs), error (why the last one failed), at (when
        the shown one ended), result (funknetz.view – None: none yet)}. What was paired, connected anew, renamed or
        removed since then counts, too."""
        with self._lock:
            now, checking, error, last = time.time(), self._checking, self._check_error, self._map
            devices = {ieee: (_kind(d), self._values.get(ieee, {}).get("signal")) for ieee, d in self._devices.items()}
            moved = set(last["moved"]) if last else set()
        named = {ieee: {"name": self._name(ieee, kind), "kind": kind, "signal": signal}
                 for ieee, (kind, signal) in devices.items()} if last else {}
        return {"running": checking is not None, "seconds": round(now - checking) if checking is not None else None,
                "error": error,
                "at": datetime.fromtimestamp(last["at"]).astimezone().isoformat(timespec="seconds") if last else None,
                "result": funknetz.view(last["found"], named, moved) if last else None}

    def _anew(self, ieee: str, since: float) -> bool:   # with self._lock
        """A device that was paired or connected anew since then – a plug or a lamp finds its way by itself anyway."""
        d = self._devices.get(ieee)
        return d is not None and (self._joined.get(ieee, 0.0) > since
                                  or (d["type"] == "EndDevice" and self._announced.get(ieee, 0.0) > since))

    def _keep_map(self) -> None:
        """Write the last map into its file."""
        if self.kept is None:
            return
        with self._writing:
            with self._lock:
                last = self._map
                text = json.dumps({"began": last["began"], "at": last["at"], "moved": sorted(last["moved"]),
                                   "map": funknetz.raw(last["found"])}, ensure_ascii=False)
            try:
                files.write(self.kept, text + "\n")
            except OSError as exc:
                log.warning("Zigbee: Die Prüfung des Funknetzes ließ sich nicht speichern (%s)", exc.strerror)

    def _kept_map(self) -> dict | None:
        """The last map from before the start of the app – None: none, or not readable."""
        try:
            if self.kept is None:
                return None
            saved = json.loads(self.kept.read_text(encoding="utf-8"))
            found, began, at = funknetz.read(saved["map"]), float(saved["began"]), float(saved["at"])
            if found is None or not 0 < began <= at < 1e11:
                raise ValueError("no map")
            return {"began": began, "at": at, "found": found,
                    "moved": {ieee for ieee in saved["moved"] if IEEE.fullmatch(ieee)}}
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("Zigbee: Die letzte Prüfung des Funknetzes lässt sich nicht lesen (%s)", type(exc).__name__)
            return None

    def _name(self, ieee: str, kind: str | None) -> str:   # without self._lock: the app's names come from the service
        return (self.name_of(ieee, kind) if self.name_of else None) or funknetz.default_name(ieee, kind)

    def remove(self, ieee: str, force: bool = False) -> dict:
        """Unpair a device. force: forget it without its answer (it is broken, gone or does not wake up)."""
        with self._lock:
            device = self._devices.get(ieee)
        if device is None:
            raise ActionError("Dieses Gerät ist nicht (mehr) angelernt.", 404)
        self._request("device/remove", {"id": ieee, "force": force}, self.answer if force else self.remove_wait)
        with self._lock:
            self._devices.pop(ieee, None)
            self._values.pop(ieee, None)
            for times in (self._joined, self._announced, self._again):
                times.pop(ieee, None)
            self._states.pop(ieee, None)
            self._ota.pop(ieee, None)
            self._motion.pop(ieee, None)
        log.info("Zigbee: Gerät %s entfernt%s", ieee, " (ohne seine Antwort)" if force else "")
        return device

    def fine_climate(self, ieee: str) -> float:
        """„Auf 0,2 °C stellen“: a room sensor reports the temperature from a change of FINE_STEP on (Zigbee2MQTT sets
        up 1 °C for a SONOFF SNZB-02D or -02P), at most every minute, at least hourly. Zigbee2MQTT asks the sensor
        itself – it takes it only while it is awake (its button pressed just before). Returns the new step (°C)."""
        with self._lock:
            device = self._devices.get(ieee)
            endpoint = (device or {}).get("climate_endpoint")
        if not (device and device.get("climate")):
            raise ActionError("Dieser Fühler ist nicht (mehr) im Zigbee-Netz.", 404)
        if endpoint is None:
            raise ActionError("Zigbee2MQTT sagt nicht, wo dieser Fühler die Temperatur misst – so lässt er sich nicht "
                              "umstellen.", 409)
        try:
            self._request("device/reporting/configure",
                          {"id": ieee, "endpoint": endpoint, "cluster": TEMPERATURE, "attribute": "measuredValue",
                           "minimum_report_interval": FINE_EVERY[0], "maximum_report_interval": FINE_EVERY[1],
                           "reportable_change": FINE_STEP}, BIND_WAIT)
        except ActionError as exc:
            if exc.status == 504 or str(exc).startswith("Das Gerät hat nicht geantwortet"):
                raise ActionError("Der Fühler hat nicht geantwortet. Drück kurz die Taste am Fühler, damit er wach ist, "
                                  "und versuch es gleich noch einmal.", 504) from exc
            raise
        with self._lock:   # Zigbee2MQTT says it in bridge/devices, too – just before its answer
            device = self._devices.get(ieee)
            if device is not None:
                device["climate_step"] = FINE_STEP / 100
        return FINE_STEP / 100

    # ------------------------------------------------------------------ firmware updates
    def firmware(self, ieee: str) -> None:
        """Start the firmware update of a device. It does not wait: Zigbee2MQTT answers only when the update is over;
        firmware_job() says how far it is."""
        transaction = secrets.token_hex(6)
        with self._lock:
            client, device = self._client, self._devices.get(ieee)
            if client is None:
                raise ActionError("Keine Verbindung zu Zigbee2MQTT – bitte gleich noch einmal versuchen.", 503)
            if self._bridge != "online":
                raise ActionError("Zigbee2MQTT läuft gerade nicht.", 409)
            if device is None:
                raise ActionError("Dieses Gerät ist nicht (mehr) angelernt.", 404)
            if self._updating(time.time()):
                raise ActionError("Gerade wird schon eine Firmware eingespielt – bitte warten, bis sie fertig ist.", 409)
            self._ota[ieee] = {"transaction": transaction, "started": time.time(), "firmware": device["firmware"],
                               "seen": None, "progress": None, "result": None}
        try:
            client.publish(f"{BASE}/bridge/request/{OTA}", json.dumps({"id": ieee, "transaction": transaction}))
        except (MqttError, OSError) as exc:
            with self._lock:
                self._ota.pop(ieee, None)
            raise ActionError(f"Die Nachricht an Zigbee2MQTT ging nicht hinaus ({_reason(exc)}).", 503) from exc
        log.debug("Zigbee: Firmware-Update für %s angefordert (Firmware bisher %s)", ieee, device["firmware"] or "?")

    def newer_firmware(self, ieee: str) -> bool | None:
        """Ask Zigbee2MQTT whether its list has a newer firmware for a device: it wakes the device to hear its version and
        says the result in the device's state too (update). None: no answer, or Zigbee2MQTT could not find out."""
        try:
            return self._request(OTA_CHECK, {"id": ieee}, OTA_CHECK_WAIT, quiet=True).get("update_available") is True
        except ActionError as exc:
            log.info("Zigbee: Frage nach neuer Firmware für %s blieb ohne Ergebnis – %s", ieee, exc)
            return None

    def updating(self) -> str | None:
        """The device whose firmware is being updated right now – None if none."""
        with self._lock:
            return self._updating(time.time())

    def _updating(self, now: float) -> str | None:   # with self._lock held
        for ieee, state in self._states.items():
            update = state["values"].get("update")
            if isinstance(update, dict) and update.get("state") == "updating":
                return ieee
        for ieee, job in self._ota.items():
            if job["result"] is None and (now - job["started"] < OTA_START if job["seen"] is None
                                          else now - job["seen"] < OTA_GRACE):
                return ieee
        return None

    def firmware_job(self, ieee: str) -> dict | None:
        """The device's firmware update as the page shows it – {state: running | done | failed, progress (%),
        remaining (s), message} – or None. Without Zigbee2MQTT's answer (the app was not connected when it came) the
        firmware the device reports after it decides."""
        said = None
        with self._lock:
            now, job = time.time(), self._ota.get(ieee)
            update = ((self._states.get(ieee) or {}).get("values") or {}).get("update")
            if isinstance(update, dict) and update.get("state") == "updating":
                return {"state": "running", "progress": _number(update.get("progress"), 0, 100),
                        "remaining": _number(update.get("remaining"), 0, 10 ** 6), "message": None}
            if job is None:
                return None
            if job["result"] is None:
                firmware = (self._devices.get(ieee) or {}).get("firmware")
                if job["firmware"] and firmware and firmware != job["firmware"]:
                    said = self._ota_over(ieee, True, f"Firmware von {ieee} eingespielt ({job['firmware']} → {firmware})")
                elif job["seen"] is not None and now - job["seen"] < OTA_GRACE:   # the answer is about to come
                    return {"state": "running", "progress": job["progress"], "remaining": None, "message": None}
                elif job["seen"] is None and now - job["started"] < OTA_START:     # it has not begun yet
                    return {"state": "running", "progress": None, "remaining": None, "message": None}
                elif job["seen"] is not None:
                    said = self._ota_over(ieee, False, f"Firmware-Update von {ieee} unterbrochen (keine Antwort von "
                                                       "Zigbee2MQTT)", "Das Einspielen wurde unterbrochen – bitte noch "
                                                                       "einmal versuchen.")
                else:
                    said = self._ota_over(ieee, False, f"Firmware-Update von {ieee} hat nicht begonnen (keine Antwort "
                                                       "von Zigbee2MQTT)", "Zigbee2MQTT hat mit dem Einspielen nicht "
                                                                           "begonnen – bitte noch einmal versuchen.")
            result = job["result"]
            if now - result["at"] > OTA_KEEP:
                self._ota.pop(ieee, None)
                return None
            view = {"state": "done" if result["ok"] else "failed", "progress": None, "remaining": None,
                    "message": result["message"]}
        if said:
            self._ota_log(*said)
        return view

    def _ota_over(self, ieee: str, ok: bool, logged: str, message: str = "Neue Firmware eingespielt.") -> tuple:
        """Note the end of a firmware update (with self._lock held); returns what the log is to say."""
        self._ota[ieee]["result"] = {"ok": ok, "message": message, "at": time.time()}
        return ok, logged

    @staticmethod
    def _ota_log(ok: bool, logged: str) -> None:
        (log.info if ok else log.warning)("Zigbee: %s", logged)

    # ------------------------------------------------------------------ the thermostats (heizapp.trv)
    def problem(self) -> str | None:
        """Why no device can be reached at the moment, in words – None while Zigbee2MQTT runs."""
        with self._lock:
            broker, problem, bridge = self._broker, self._problem, self._bridge
        if broker == "off":
            return "Zigbee ist auf diesem Pi noch nicht eingerichtet."
        if broker == "connecting":
            return "Die App verbindet sich gerade mit Zigbee2MQTT."
        if broker != "connected":
            return f"Keine Verbindung zu Mosquitto ({problem})."
        if bridge != "online":
            return "Zigbee2MQTT läuft gerade nicht."
        return None

    def paired(self, *models: str) -> list[str]:
        """The devices of these models that are paired (interview done), in the order of pairing."""
        with self._lock:
            return [ieee for ieee, d in self._devices.items() if d["model"] in models and d["interview"] == "done"]

    # ------------------------------------------------------------------ the plugs (heizapp.service)
    def plugs(self) -> list[dict]:
        """The paired plugs that measure (interview done), in the order of pairing: {ieee, model}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None}
                    for ieee, d in self._devices.items() if d.get("plug") and d["interview"] == "done"]

    def plug(self, ieee: str) -> dict | None:
        """What a plug reported last: {state: ON | OFF | None, power (W), energy_today (kWh), energy_wh (its meter, Wh),
        power_on_behavior, heard, seq} – None if it is not paired as a plug (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("plug") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            values = state["values"]
            return {"state": values.get("state") if values.get("state") in ("ON", "OFF") else None,
                    "power": _number(values.get("power"), 0, MAX_POWER),
                    "energy_today": _number(values.get("energy_today"), 0, MAX_ENERGY),
                    "energy_wh": _wh(_number(values.get("energy"), 0, MAX_ENERGY)),
                    "power_on_behavior": _text(values.get("power_on_behavior"), 20),
                    "heard": state["heard"] or None, "seq": state["seq"]}

    # ------------------------------------------------------------------ the lamps (heizapp.service)
    def lights(self) -> list[dict]:
        """The paired lamps (interview done), in the order of pairing: {ieee, model, caps (see _light)}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None,
                     "caps": dict(d["light_caps"])}
                    for ieee, d in self._devices.items() if d.get("light") and d["interview"] == "done"]

    def light(self, ieee: str) -> dict | None:
        """What a lamp reported last: {state: ON | OFF | None, brightness (1–254), color_temp (mired), mode (what it
        shows: color_temp, or a colour – xy, hs), caps, heard, seq} – None if it is not paired as a lamp (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("light") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            values = state["values"]
            return {"state": values.get("state") if values.get("state") in ("ON", "OFF") else None,
                    "brightness": _number(values.get("brightness"), 0, 254),
                    "color_temp": _number(values.get("color_temp"), *MIRED),
                    "mode": values.get("color_mode") if values.get("color_mode") in ("color_temp", "xy", "hs") else None,
                    "caps": dict(device["light_caps"]),
                    "heard": state["heard"] or None, "seq": state["seq"]}

    def thermostat(self, ieee: str) -> dict | None:
        """What the app knows of a device: {device (None if not paired), values, heard, seq, boost_since, upload_since (when
        schedule_upload_status got its present value)}."""
        with self._lock:
            state, device = self._states.get(ieee), self._devices.get(ieee)
            if state is None and device is None:
                return None
            state = state or {"values": {}, "heard": 0.0, "seq": 0, "boost_since": None, "upload_since": None}
            return {"device": dict(device) if device else None, "values": dict(state["values"]),
                    "heard": state["heard"], "seq": state["seq"], "boost_since": state["boost_since"],
                    "upload_since": state["upload_since"]}

    # ------------------------------------------------------------------ the switches and groups (heizapp.service)
    def buttons(self) -> list[dict]:
        """The paired switches (interview done), in the order of pairing: {ieee, model (maker and model), model_id
        (Zigbee2MQTT's model, e.g. E2201), actions}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None,
                     "model_id": d["model"], "actions": list(d["button_actions"] or [])}
                    for ieee, d in self._devices.items() if d.get("button") and d["interview"] == "done"]

    def button(self, ieee: str) -> dict | None:
        """What a switch said last: {battery (%), pressed: (action, time) of its last press or None, heard, seq} – None
        if it is not paired as a switch (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("button") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            return {"battery": _number(state["values"].get("battery"), 0, 100), "pressed": self._pressed.get(ieee),
                    "heard": state["heard"] or None, "seq": state["seq"]}

    # ------------------------------------------------------------------ the motion sensors (heizapp.service)
    def detectors(self) -> list[dict]:
        """The paired motion sensors (interview done), in the order of pairing: {ieee, model, caps (see _detector)}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None,
                     "caps": dict(d["detector_caps"])}
                    for ieee, d in self._devices.items() if d.get("detector") and d["interview"] == "done"]

    def detector(self, ieee: str) -> dict | None:
        """What a motion sensor said last: {occupied (True: someone moves, None: not said yet), at (when someone
        moved last, time.time()), since (when that motion began), lux, lux_at (when it measured that brightness), bright
        (True: bright, False: dark – of a sensor without lux), bright_at (when it said so), temperature, battery,
        sensitivity, led, caps, heard, seq} – None if it is not paired as a motion sensor (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("detector") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            values, m = state["values"], self._motion.get(ieee) or {}
            sensitivity = values.get("motion_sensitivity")
            return {"occupied": m.get("occupied"), "at": m.get("at"), "since": m.get("since"), "lux": m.get("lux"),
                    "lux_at": m.get("lux_at"), "bright": m.get("bright"), "bright_at": m.get("bright_at"),
                    "temperature": _number(values.get("temperature"), -40, 99),
                    "battery": _number(values.get("battery"), 0, 100),
                    "sensitivity": sensitivity if isinstance(sensitivity, str) else None,
                    "led": values.get("led_indication") if isinstance(values.get("led_indication"), bool) else None,
                    "caps": dict(device["detector_caps"]), "heard": state["heard"] or None, "seq": state["seq"]}

    # ------------------------------------------------------------------ the room sensors (heizapp.service)
    def climates(self) -> list[dict]:
        """The paired room sensors for temperature and humidity (interview done), in the order of pairing: {ieee,
        model, caps (see _climate), step (from what change on it reports the temperature, °C; None: not known)}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None,
                     "caps": dict(d["climate_caps"]), "step": d.get("climate_step")}
                    for ieee, d in self._devices.items() if d.get("climate") and d["interview"] == "done"]

    def climate(self, ieee: str) -> dict | None:
        """What a room sensor said last: {temperature (°C), humidity (%), battery (%), signal (0–255), caps, step (see
        climates), heard, seq} – None if it is not paired as a room sensor (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("climate") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            values, caps = state["values"], device["climate_caps"]
            return {"temperature": _number(values.get("temperature"), -40, 99),
                    "humidity": _number(values.get("humidity"), 0, 100) if caps.get("humidity") else None,
                    "battery": _number(values.get("battery"), 0, 100), "signal": _number(values.get("linkquality"), 0, 255),
                    "caps": dict(caps), "step": device.get("climate_step"), "heard": state["heard"] or None,
                    "seq": state["seq"]}

    # ------------------------------------------------------------------ the contacts (heizapp.service: mailboxes)
    def contacts(self) -> list[dict]:
        """The paired contacts at a flap, a door, a window (interview done), in the order of pairing: {ieee, model}."""
        with self._lock:
            return [{"ieee": ieee, "model": " ".join(filter(None, (d["vendor"], d["model"]))) or None}
                    for ieee, d in self._devices.items() if d.get("contact") and d["interview"] == "done"]

    def contact(self, ieee: str) -> dict | None:
        """What a contact said last: {open (None: not said yet), at (when its flap moved last, time.time() – None: not since
        the app's start), battery (%), battery_low (None: it does not say so), heard, seq} – None if it is not paired as a
        contact (any more)."""
        with self._lock:
            device = self._devices.get(ieee)
            if not (device and device.get("contact") and device["interview"] == "done"):
                return None
            state = self._states.get(ieee) or {"values": {}, "heard": 0.0, "seq": 0}
            values, c = state["values"], self._contact.get(ieee) or {}
            return {"open": c.get("open"), "at": c.get("at"), "battery": _number(values.get("battery"), 0, 100),
                    "battery_low": values.get("battery_low") if isinstance(values.get("battery_low"), bool) else None,
                    "heard": state["heard"] or None, "seq": state["seq"]}

    def device(self, ieee: str) -> dict | None:
        """The device as Zigbee2MQTT describes it (a copy: model, maker, what it is, interview) – None if it is not
        (any more) in the network."""
        with self._lock:
            device = self._devices.get(ieee)
            return dict(device) if device else None

    def heard(self) -> dict[str, float]:
        """ieee -> when each device last said something itself (time.time()). Its last_seen counts: what Zigbee2MQTT
        sends again after its start, and a retained message, say when the device said it – not now."""
        with self._lock:
            return {ieee: state["heard"] for ieee, state in self._states.items() if state["heard"]}

    def answers(self, ieee: str, timeout: float) -> bool | None:
        """Does a lamp or a plug answer? The app asks it for its state (…/get) and waits for a word from the device
        itself (its last_seen after the question). None: the question could not go out (no connection, Zigbee2MQTT
        not running)."""
        asked = time.time()
        after = self.send(ieee, {"state": ""}, "get")
        if after is None:
            return None
        deadline = time.monotonic() + timeout
        with self._news:
            while True:
                state = self._states.get(ieee)
                if state and state["seq"] > after and state["heard"] >= asked - 1:   # last_seen: in whole seconds
                    return True
                left = deadline - time.monotonic()
                if left <= 0 or self._client is None:
                    return False
                self._news.wait(min(left, 1.0))

    def joined(self, ieee: str) -> float | None:
        """When the device joined the network (time.time()) – since the app runs. One that was paired again counts anew, also
        when Zigbee2MQTT knew it already: a switch that was reset lost its coupling."""
        with self._lock:
            return self._latest_join(ieee)

    def _latest_join(self, ieee: str) -> float | None:   # with self._lock held
        return max(self._joined.get(ieee, 0.0), self._again.get(ieee, 0.0)) or None

    def groups(self) -> dict[str, dict] | None:
        """The groups in Zigbee2MQTT: friendly name -> {id, members: [ieee]} – None until Zigbee2MQTT said them."""
        with self._lock:
            if not self._groups_known:
                return None
            return {name: {"id": g["id"], "members": list(g["members"])} for name, g in self._groups.items()}

    def _group_changed(self, name: str, change) -> None:   # as Zigbee2MQTT will say it in bridge/groups
        with self._lock:
            change(self._groups, name)

    def add_group(self, name: str) -> None:
        """A new group (Zigbee2MQTT picks its number)."""
        data = self._request("group/add", {"friendly_name": name}, self.answer)
        gid = _number(data.get("id"), 1, 65535)
        self._group_changed(name, lambda groups, n: groups.setdefault(n, {"id": int(gid or 0), "members": []}))
        log.info("Zigbee: Gruppe %s angelegt", name)

    def remove_group(self, name: str) -> None:
        self._request("group/remove", {"id": name, "force": True}, self.answer)
        self._group_changed(name, lambda groups, n: groups.pop(n, None))
        log.info("Zigbee: Gruppe %s entfernt", name)

    def group_member(self, name: str, ieee: str, add: bool) -> None:
        """A device into the group or out of it – the device must be awake (a lamp always is)."""
        self._request(f"group/members/{'add' if add else 'remove'}", {"group": name, "device": ieee}, self.answer)

        def change(groups: dict, n: str) -> None:
            members = groups.setdefault(n, {"id": 0, "members": []})["members"]
            if add and ieee not in members:
                members.append(ieee)
            elif not add and ieee in members:
                members.remove(ieee)
        self._group_changed(name, change)

    def bind(self, ieee: str, group: str) -> dict:
        """Couple a switch directly with a group – on and off (genOnOff), brighter and darker (genLevelCtrl). A switch
        that sleeps must have been pressed just before. Returns Zigbee2MQTT's answer: clusters, failed."""
        return self._request("device/bind", {"from": ieee, "to": group, "clusters": ["genOnOff", "genLevelCtrl"]},
                             BIND_WAIT)

    def send(self, ieee: str, payload: dict, what: str = "set") -> int | None:
        """A command (set) or a question (get) to a device. Returns the number of the latest message so far – wait()
        waits for a newer one – or None if it cannot go out (no connection, Zigbee2MQTT not running)."""
        with self._lock:
            client, seq = (self._client, self._seq) if self._bridge == "online" else (None, None)
        if client is None:
            return None
        try:
            client.publish(f"{BASE}/{ieee}/{what}", json.dumps(payload))
        except (MqttError, OSError, ValueError) as exc:
            log.warning("Zigbee: Nachricht an %s ging nicht hinaus – %s", ieee, _reason(exc))
            return None
        return seq

    def wait(self, ieee: str, after: int, check, timeout: float) -> dict | None:
        """Wait until the device reports values newer than message number after for which check(values) is true;
        returns them – or None after timeout seconds or when the connection ends."""
        deadline = time.monotonic() + timeout
        with self._news:
            while True:
                state = self._states.get(ieee)
                if state and state["seq"] > after and check(state["values"]):
                    return dict(state["values"])
                left = deadline - time.monotonic()
                if left <= 0 or self._client is None:
                    return None
                self._news.wait(min(left, 1.0))

    def _request(self, what: str, body: dict, wait: float, quiet: bool = False) -> dict:
        """Ask Zigbee2MQTT (bridge/request/<what>) and wait for its answer to exactly this request. quiet: a refusal is
        nothing to warn of."""
        transaction = secrets.token_hex(6)
        with self._lock:
            client, gone = self._client, self._gone
            if client is None:
                raise ActionError("Keine Verbindung zu Zigbee2MQTT – bitte gleich noch einmal versuchen.", 503)
            if self._bridge != "online":
                raise ActionError("Zigbee2MQTT läuft gerade nicht.", 409)
            self._waiting[transaction] = None
        try:
            client.publish(f"{BASE}/bridge/request/{what}", json.dumps({**body, "transaction": transaction}))
            deadline = time.monotonic() + wait
            with self._news:
                while self._waiting.get(transaction) is None:
                    left = deadline - time.monotonic()
                    if self._gone != gone:
                        raise ActionError("Zigbee2MQTT hat inzwischen angehalten oder ist neu gestartet – bitte noch "
                                          "einmal versuchen.", 504)
                    if left <= 0 or self._client is not client:
                        raise ActionError("Zigbee2MQTT hat nicht rechtzeitig geantwortet – bitte noch einmal "
                                          "versuchen.", 504)
                    self._news.wait(min(left, 1.0))
                answer = self._waiting[transaction]
        except (MqttError, OSError) as exc:
            raise ActionError(f"Die Nachricht an Zigbee2MQTT ging nicht hinaus ({_reason(exc)}).", 503) from exc
        finally:
            with self._lock:
                self._waiting.pop(transaction, None)
        if answer.get("status") != "ok":
            detail = _text(answer.get("error"), 300) or "ohne Meldung"
            (log.info if quiet else log.warning)("Zigbee: %s hat nicht geklappt – Zigbee2MQTT meldet: %s", what, detail)
            raise ActionError(_failure(detail), 502)
        return answer.get("data") if isinstance(answer.get("data"), dict) else {}

    # ------------------------------------------------------------------ what the page shows
    def view(self) -> dict:
        check = self._check_view()
        with self._lock:
            now = time.time()
            left = max(0, round(self._permit_end - now)) if self._permit_end and self._bridge == "online" else 0
            devices = []
            for ieee, device in self._devices.items():
                values, joined = self._values.get(ieee, {}), self._joined.get(ieee)
                devices.append({**device, "battery": values.get("battery"), "signal": values.get("signal"),
                                "temperature": values.get("temperature"), "last_seen": values.get("last_seen"),
                                "switch": values.get("switch"), "brightness": values.get("brightness"),
                                "power_w": values.get("power"),
                                "energy_today": values.get("energy_today"), "new": bool(joined and now - joined < NEW),
                                "paired_at": self._latest_join(ieee)})   # changes when it is paired again
            return {"broker": self._broker, "problem": self._problem, "bridge": self._bridge, **self._info,
                    "search": {"active": left > 0, "left": left, "seconds": self.search_time,
                               "via": self._via if left > 0 else None}, "check": check, "devices": devices}

    def summary(self) -> str:
        """One line for the protocol overview."""
        v = self.view()
        if v["broker"] != "connected":
            return {"off": "keine Anmeldung bei Mosquitto", "connecting": "verbinde mit Mosquitto"}.get(
                v["broker"], f"Mosquitto nicht erreichbar ({v['problem']})")
        if v["bridge"] != "online":
            return "Zigbee2MQTT läuft nicht"
        thermostats = sum(1 for d in v["devices"] if d["thermostat"])
        plugs = sum(1 for d in v["devices"] if d["plug"])
        lights = sum(1 for d in v["devices"] if d["light"])
        buttons = sum(1 for d in v["devices"] if d.get("button"))
        detectors = sum(1 for d in v["devices"] if d.get("detector"))
        climates = sum(1 for d in v["devices"] if d.get("climate"))
        contacts = sum(1 for d in v["devices"] if d.get("contact"))
        kinds = [f"{thermostats} Thermostat(e)"] + [f"{n} {what}" for n, what in (
            (plugs, "Steckdose(n)"), (lights, "Lampe(n)"), (buttons, "Schalter"), (detectors, "Bewegungsmelder"),
            (climates, "Raumfühler"), (contacts, "Briefkasten" if contacts == 1 else "Briefkästen")) if n]
        return (f"Zigbee2MQTT {v.get('version') or '?'} läuft · Kanal {v.get('channel') or '?'} · "
                f"{len(v['devices'])} Gerät(e), davon " + (", ".join(kinds[:-1]) + " und " if len(kinds) > 1 else "")
                + kinds[-1] + (f" · Suche läuft noch {v['search']['left']} s" if v["search"]["active"] else ""))
