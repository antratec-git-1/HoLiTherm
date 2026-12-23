"""Ein Aqara-Heizkörperthermostat W600 (Modell WT-A03E) über Zigbee2MQTT – mit derselben Schnittstelle wie
heizapp.trv.Thermostat (und damit wie eine AeroFlow), ab 0.5.9.

Ab Werk spricht der W600 Matter über Thread. Für Zigbee stellt man ihn einmal mit der Aqara-App um (Handy mit
Bluetooth, Aqara-Konto): Die App spielt dabei die Zigbee-Firmware auf, danach meldet er sich zum Anlernen. Mit seiner
Taste geht das nicht: 10 Sekunden halten löscht nur sein Netz, und zeigt er „F1“, misst er mit dreimal Drücken sein
Ventil ein. Über Matter meldet er weder, wie weit sein Ventil offen ist, noch, ob er heizt, und er nimmt keinen
Raumfühler an (Recherche vom 19.12.2026) – über Zigbee kann er beides.

Die Namen der Werte stehen in der Gerätedefinition (zigbee-herdsman-converters: src/devices/lumi.ts, WT-A03E, und
src/lib/lumi.ts, createW600…; gelesen am 19.12.2026, in Zigbee2MQTT 2.14.3 enthalten):

  App                       Zigbee2MQTT beim WT-A03E
  room_temp                 local_temperature (°C – mit Raumfühler dessen Wert). Was sein eigener Fühler dann misst,
                            steht in local_temperature_internal; ohne Raumfühler sagt der echte dort 0 °C (23.12.2026)
  setpoint, manual_sp       occupied_heating_setpoint (5–30 °C, Schritt 0,5)
  Ein / Aus                 system_mode "heat" / "off" ("auto" ist sein eigener Wochenplan – den nutzt die App nicht)
  heater_state              running_state "heat" / "idle" (Zigbee2MQTT leitet es aus der Ventilstellung ab)
  open_window               window_open (true / false)
  antifrost_sp              anti_freeze_temperature (5–15 °C, Schritt 0,5)
  temp_corr                 local_temperature_calibration (−5 … +5 °C, Schritt 0,1)
  child_lock_en             child_lock "LOCK" / "UNLOCK"
  Ventil                    position (0–100 %, eine Kommazahl). Er meldet sie nicht von selbst, und eine Meldung lässt
                            sich nicht einrichten (er antwortet INSUFFICIENT_SPACE, #13242) – die App fragt alle 5
                            Minuten nach (…/get). Ein Wert gilt 15 Minuten.
  Raumfühler                sensor "internal" / "external" mit external_temperature_input (°C). Ohne neuen Wert nimmt
                            er nach 75 Minuten wieder seinen eigenen Fühler (external_temperature_problem true) – die
                            App schickt den Wert des Raumfühlers alle 15 Minuten, nach 0,2 °C Änderung schon nach 5.
  Einmessen                 calibrate "start"; calibrated "not_ready" / "ready" / "error" / "in_progress"
  Störung                   valve_alarm (nur mit temperature_control_abnormal_notification ON)

Den Heizplan führt die App selbst. Seinen eigenen Wochenplan (Zeiten mit fünf Voreinstellungen) lädt Zigbee2MQTT nur
als eigens gebautes Firmware-Paket hinein – das ist erst am echten Gerät auszuprobieren. In „Automatik“ stellt die App
deshalb zu jedem Wechsel des Plans die Temperatur ein; was jemand dazwischen ändert (am Rad oder in der App), gilt bis
zum nächsten Wechsel. Boost: 30 °C für die gewählte Zeit, danach zurück. Ist der Pi aus, bleibt der W600 auf der
letzten Temperatur.

Sein eigener Wochenplan läuft ab Werk schon (der echte am 23.12.2026: system_mode "auto", schedule "ON"). Solange er
läuft, gilt eine Temperatur von der App nur vorübergehend (temperature_setpoint_hold_duration, ab Werk 120 Minuten),
dann übernimmt er wieder. Deshalb schaltet die App ihn einmal nach jedem Anlernen aus (ab 0.5.23). Schaltet ihn danach
jemand auf der Seite von Zigbee2MQTT wieder ein, lässt sie ihn laufen.

Er schläft und fragt seinen Elternknoten nur etwa alle 5 Sekunden nach Neuem. Zigbee2MQTT 2.14.3 schickt Befehle
direkt, und manche gehen dabei verloren (zigbee-herdsman-converters #13242, ein Entwurf). Ein Befehl geht deshalb bis
zu dreimal hinaus, bis Zigbee2MQTT den neuen Wert meldet.

Was die App sich je W600 merkt (Memo – in data.json heaters[<IEEE>]["w600"]): auto (die App führt den Plan), plan (die
Fenster je Tag, wie send_plan sie schickt), applied (der Wechsel des Plans, den sie zuletzt eingestellt hat), boost
(bis wann, und die Temperatur danach), room (nach dem Raumfühler regeln), own_off (wann sie seinen eigenen Wochenplan
zuletzt ausgeschaltet hat).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .device import DeviceError
from .trv import (BATTERY_LOW, LOST_AFTER, OFF, QUERY_EVERY, NoAnswer, _matches, _number, _tenths, day_points)

log = logging.getLogger("heizapp.zigbee")
MODEL = "WT-A03E"
ANSWER = 20.0               # seconds Zigbee2MQTT has to report the new values after one attempt …
ATTEMPTS = 3                # … and so many attempts: it sleeps, and some commands get lost on the way
POSITION_EVERY = 5 * 60     # seconds between two questions for the valve's position
POSITION_ANSWER = 60        # seconds within which its next word is taken as the answer (it wakes every 5 seconds)
POSITION_FRESH = 15 * 60    # seconds an answered position counts
CALIBRATION_WATCH = 10 * 60  # seconds after „Ventil einmessen“ the app asks along how far it is
BOOST_TEMP = 30.0           # °C: a boost opens the valve fully – the highest setpoint
BOOST_MAX = 180             # minutes
ROOM_EVERY = 15 * 60        # seconds: the room sensor's value goes out at least this often (it waits 75 minutes) …
ROOM_SOON = 5 * 60          # … after a change of ROOM_STEP already after this many seconds
ROOM_STEP = 0.2             # °C
RETRY_AFTER = 2 * 60        # seconds before the app tries again what it could not write
NEW_QUIET = 60              # seconds a new one is left alone: Zigbee2MQTT asks it for all its settings (took 54 s)
NOT_ANSWERED = ("Das Thermostat hat nach drei Versuchen nicht geantwortet – vielleicht ist es zu weit vom Pi weg. "
                "Bitte gleich noch einmal versuchen.")
NO_PLAN = ("Der W600 hat noch keinen Heizplan von der App – bitte zuerst über seinen Raum senden („Räume“ › "
           "Heizplan › Senden).")
SELF = "Der W600 regelt sein Ventil selbst – das lässt sich hier nicht einstellen."
# what a field of the app is called at the W600 when the app writes it, and its range and step (0.1 °C)
WRITABLE = {"setpoint": ("occupied_heating_setpoint", 50, 300, 5), "manual_sp": ("occupied_heating_setpoint", 50, 300, 5),
            "temp_corr": ("local_temperature_calibration", -50, 50, 1),
            "antifrost_sp": ("anti_freeze_temperature", 50, 150, 5)}
# what the app writes back after a firmware update – the settings first, then on or off (with the setpoint)
KEEP = ("local_temperature_calibration", "anti_freeze_temperature", "child_lock", "window_detection", "system_mode",
        "occupied_heating_setpoint")
CALIBRATED = {"ready": "eingemessen", "not_ready": "noch nicht eingemessen", "in_progress": "misst gerade ein",
              "error": "Einmessen hat nicht geklappt"}
CORR_STEP, CORR_MAX = 1, 50   # 0.1 °C: the correction goes in 0.1 °C steps up to ±5 °C


@dataclass
class Job:
    """What Thermostat.tick() hands the app's pool: run() writes it (NoAnswer if the W600 did not confirm it) and may
    say more exactly what it did."""
    what: str                    # in words, for the log: „nach Plan 21 °C ab 06:00“
    run: Callable[[], str | None]
    quiet: bool = False          # the room sensor's value every 15 minutes: only in the detailed log


def _deg(value: float) -> str:
    return f"{value:g} °C".replace(".", ",")


def plan_point(plan: dict, local: datetime, frost: int | None) -> tuple[str, int]:
    """The change point of an app plan that holds at local time: („2026-12-19 06:00“, temperature in 0.1 °C). plan:
    the windows per day („1“ … „7“, Monday … Sunday) in the AeroFlow's format, as write_plan keeps them; a gap holds
    the frost protection (trv.day_points)."""
    minute = local.hour * 60 + local.minute
    at, temp = 0, None
    for m, t in day_points(plan.get(str(local.isoweekday())) or [], frost):
        if m <= minute:
            at, temp = m, t
    return f"{local:%Y-%m-%d} {at // 60:02d}:{at % 60:02d}", temp


def describe(values: dict, plan: str = "Heizplan") -> str:
    """Settings of a W600 (Zigbee2MQTT's names, see KEEP) in words for the log: „fest auf 21 °C, Korrektur +0,3 °C,
    Frostschutz 7 °C“. plan: unused – the W600 keeps no plan of the app."""
    words = []
    mode, setpoint = values.get("system_mode"), _number(values.get("occupied_heating_setpoint"))
    if mode == "heat" and setpoint is not None:
        words.append(f"fest auf {_deg(setpoint)}")
    elif mode is not None:
        words.append({"heat": "ein", "off": "aus", "auto": "eigener Wochenplan"}.get(mode, f"Betrieb {mode}"))
    corr = _number(values.get("local_temperature_calibration"))
    if corr is not None:
        words.append("Korrektur " + ("±0,0" if abs(corr) < 0.05 else f"{corr:+.1f}".replace(".", ",")) + " °C")
    frost = _number(values.get("anti_freeze_temperature"))
    if frost is not None:
        words.append(f"Frostschutz {_deg(frost)}")
    if values.get("child_lock") in ("LOCK", "UNLOCK"):
        words.append("Kindersicherung " + ("an" if values["child_lock"] == "LOCK" else "aus"))
    if values.get("window_detection") in ("ON", "OFF"):
        words.append("Fenster-Erkennung " + ("an" if values["window_detection"] == "ON" else "aus"))
    return ", ".join(words)


class Memo:
    """What the app keeps of one W600 – here only in memory; the app's service keeps it in data.json."""

    def __init__(self, values: dict | None = None):
        self._values, self._lock = dict(values or {}), threading.Lock()

    def get(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._values))

    def put(self, **changes) -> None:
        """Change some values; None removes one."""
        with self._lock:
            for key, value in changes.items():
                if value is None:
                    self._values.pop(key, None)
                else:
                    self._values[key] = value


class Thermostat:
    """Like heizapp.trv.Thermostat – the same reads, writes and modes, in the AeroFlow's units (0.1 °C) – for the
    Aqara W600. net is the app's connection to Zigbee2MQTT (heizapp.zigbee_net.ZigbeeNet), memo what the app keeps of
    it (Memo), clock the app's local time (the plan's change points are local)."""

    writable = True   # needs no token
    model = MODEL
    answer, attempts = ANSWER, ATTEMPTS
    corr_step, corr_max = CORR_STEP, CORR_MAX

    def __init__(self, ieee: str, net, memo=None, clock=None):
        self.ieee, self.net = ieee, net
        self.memo = memo if memo is not None else Memo()
        self.clock = clock or (lambda: datetime.now().astimezone())
        self._lock = threading.Lock()        # one command at a time
        self._asked = 0.0                    # time.time() of the last question „are you there?“
        self._position_asked = 0.0           # … of the last question for the valve's position
        self._position_seq: int | None = None   # what Zigbee2MQTT had said before it – the next word is the answer
        self._position_at: float | None = None  # when the W600 last answered with its position
        self._position_seen: float | None = None   # the position in its state at the last look
        self._calibrating_until = 0.0        # after „Ventil einmessen“ the app asks along until then
        self._busy = False                   # a job of tick() is out (a plan's change point, a boost's end, a value)
        self._retry = 0.0                    # before then tick() tries nothing again after a failure
        self.failed = False                  # the last job failed (the app says so once, not at every try)
        self._room_sent: tuple[float, float] | None = None   # (time.time(), °C) of the room value last confirmed
        self._kept: dict | None = None       # a firmware update runs: the settings to write back afterwards (KEEP)
        self._keep_lock = threading.Lock()

    # ---------------------------------------------------------------- what Zigbee2MQTT knows
    def _state(self) -> dict:
        """The W600's latest values and when it was last heard; NoAnswer if it is out of reach."""
        problem = self.net.problem()
        if problem:
            raise NoAnswer(problem)
        st = self.net.thermostat(self.ieee)
        if st is None or st["device"] is None:
            raise NoAnswer("Das Thermostat ist nicht (mehr) im Zigbee-Netz angelernt – mit „+ Gerät hinzufügen“ neu "
                           "anlernen oder hier entfernen.")
        if not st["values"]:
            raise NoAnswer("Das Thermostat hat noch keine Werte gemeldet.")
        self._note_position(st)
        silent = time.time() - st["heard"]
        if silent >= QUERY_EVERY and time.time() - self._asked >= QUERY_EVERY:
            self._asked = time.time()
            self.net.send(self.ieee, {"local_temperature": ""}, "get")   # its answer brings it back, if it hears us
        if silent >= LOST_AFTER:
            raise NoAnswer(f"Das Thermostat hat sich seit {int(silent // 3600)} Stunden nicht gemeldet.")
        return st

    def _note_position(self, st: dict) -> None:
        """The first word of the W600 within POSITION_ANSWER seconds after a question for its position is taken as the
        answer: from then on the position in its state counts as fresh. Zigbee2MQTT repeats the last known position
        with every word – a word much later may come without an answer. Another position than before is fresh in any
        case: the real one says it unasked after a new temperature."""
        position, heard = _number(st["values"].get("position")), st["heard"] or time.time()
        if self._position_seq is not None and st["seq"] > self._position_seq:
            if heard - self._position_asked <= POSITION_ANSWER and position is not None:
                self._position_at = heard
            self._position_seq = None
        if position is not None:
            if self._position_seen is not None and position != self._position_seen:
                self._position_at = heard
            self._position_seen = position

    def _boost_left(self, memo: dict) -> int | None:
        b = memo.get("boost")
        left = round(b["until"] - time.time()) if isinstance(b, dict) and _number(b.get("until")) else 0
        return left if left > 0 else None

    def _translate(self, st: dict) -> dict:
        v, device, memo = st["values"], st["device"] or {}, self.memo.get()
        mode, left = v.get("system_mode"), self._boost_left(memo)
        return {
            "room_temp": _tenths(v.get("local_temperature")),
            "setpoint": _tenths(v.get("occupied_heating_setpoint")),
            "manual_sp": _tenths(v.get("occupied_heating_setpoint")),
            "heater_state": 1 if v.get("running_state") == "heat" else 0,
            "operating_mode": (OFF if mode == "off" else 2 if left else 1 if memo.get("auto") else 0)
            if mode in ("off", "heat", "auto") else None,
            "open_window": 1 if v.get("window_open") is True else 0,
            "boost_remaining": f"{left // 60}:{left % 60:02d}" if left else None,
            "antifrost_sp": _tenths(v.get("anti_freeze_temperature")),
            "heating_plan": None,   # the app runs the plan, the W600 holds none of it
            "temp_corr": _tenths(v.get("local_temperature_calibration")),
            "child_lock_en": {"LOCK": 1, "UNLOCK": 0}.get(v.get("child_lock")),
            "active_fw_ver": device.get("firmware"),
            "idu": self.ieee,
        }

    def read(self, names) -> dict:
        values = self._translate(self._state())
        return {n: values.get(n) for n in names}

    def get(self, name: str):
        return self.read((name,))[name]

    def info(self) -> dict:
        """What the setup shows beyond the AeroFlow's values, as heizapp.trv.Thermostat.info – regulation None (the W600
        regulates itself), and w600: when it last said its valve's position, whether the app gives it the room
        sensor's value (room) and it takes one (external), its calibration, whether its own weekly plan runs (own_plan)
        and the app switches it off presently (own_plan_ends), what its own sensor measures (internal_temp)."""
        st = self.net.thermostat(self.ieee) or {}
        v, device, memo = st.get("values") or {}, st.get("device"), self.memo.get()
        if st:
            self._note_position(st)
        battery = _number(v.get("battery"))
        faults = [text for on, text in (
            (v.get("valve_alarm") is True, "Ventil meldet eine Störung beim Regeln"),
            (v.get("calibrated") == "error", "Einmessen des Ventils hat nicht geklappt"),
            (bool(memo.get("room")) and v.get("external_temperature_problem") is True,
             "Wert vom Raumfühler kam nicht an – regelt nach dem eigenen Fühler")) if on]
        update = v.get("update") if isinstance(v.get("update"), dict) else {}
        model = (device or {}).get("model")
        return {"battery": round(battery) if battery is not None else None,
                "battery_low": battery is not None and battery <= BATTERY_LOW,
                "signal": _number(v.get("linkquality")), "faults": faults,
                "update": update.get("state") == "available", "ota": self.net.firmware_job(self.ieee),
                "regulation": None, "paired": device is not None,
                "firmware": (device or {}).get("firmware"),
                "model": "Aqara W600" + (f" ({model})" if model else ""),
                "heard": st.get("heard") or None,
                "w600": {"position_at": self._position_at if self.opening() is not None else None,
                         "room": bool(memo.get("room")), "external": v.get("sensor") == "external",
                         "calibrated": v.get("calibrated") if v.get("calibrated") in CALIBRATED else None,
                         "own_plan": v.get("system_mode") == "auto", "own_plan_ends": self._own_plan_due(memo, v),
                         "plan": bool(memo.get("plan")), "internal_temp": self._own_temp(v)}}

    @staticmethod
    def _own_temp(v: dict) -> float | None:
        """What its own sensor measures (°C). While it regulates by it that is local_temperature – the real one says 0 °C
        in local_temperature_internal then, which only counts with the room sensor's value."""
        if v.get("sensor") != "external" or v.get("external_temperature_problem") is True:
            return _number(v.get("local_temperature"))
        return _number(v.get("local_temperature_internal")) or None

    def opening(self) -> int | None:
        """How far the valve is open (per cent), as the W600 said it at the last question – None before an answer or
        once it is older than POSITION_FRESH."""
        st = self.net.thermostat(self.ieee) or {}
        if st:
            self._note_position(st)
        position = _number((st.get("values") or {}).get("position"))
        if position is None or self._position_at is None or time.time() - self._position_at > POSITION_FRESH:
            return None
        return max(0, min(100, round(position)))

    def valve(self) -> dict:
        """As heizapp.trv.Thermostat.valve – the W600 has no positions to give: it regulates itself."""
        v = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        return {"smart": None, "heat": None, "idle": None, "spielraum": None, "heating": v.get("running_state") == "heat"}

    # ---------------------------------------------------------------- commands
    def _send(self, payload: dict, force: bool = False, only: dict | None = None) -> None:
        """Send payload as one command and wait until Zigbee2MQTT reports exactly these values – up to `attempts`
        times. Nothing is sent if they are so already (force: send anyway), or if it no longer reports the values of
        only: someone has set it otherwise meanwhile."""
        with self._lock:
            st = self.net.thermostat(self.ieee)
            if only and not (st and st["values"] and _matches(st["values"], only)):
                return
            if not force and st and st["values"] and _matches(st["values"], payload):
                self._keep(payload)
                return
            for attempt in range(1, self.attempts + 1):
                seq = self.net.send(self.ieee, payload)
                if seq is None:
                    raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
                if self.net.wait(self.ieee, seq, lambda values: _matches(values, payload), self.answer) is not None:
                    break
                if attempt < self.attempts:
                    log.info("Zigbee: W600 %s hat %s nicht bestätigt – %d. Versuch", self.ieee, ", ".join(payload),
                             attempt + 1)
            else:   # the caller says so – once (the app's look tries again every 2 minutes)
                log.info("Zigbee: W600 %s hat %s nach %d Versuchen nicht bestätigt", self.ieee, ", ".join(payload),
                         self.attempts)
                raise NoAnswer(NOT_ANSWERED)
            self._keep(payload)
        log.debug("Zigbee: W600 %s: %s bestätigt", self.ieee, payload)

    def _keep(self, payload: dict) -> None:
        with self._keep_lock:
            if self._kept is not None:
                self._kept.update({k: x for k, x in payload.items() if k in KEEP})

    def set(self, name: str, value, verify: bool = True) -> None:
        """Write one field (in the AeroFlow's units), rounded to the W600's step. A new setpoint ends a boost; in
        Automatik it holds until the plan's next change point."""
        if name not in WRITABLE:
            raise DeviceError(f"{name}: beim Thermostat nicht möglich")
        key, low, high, step = WRITABLE[name]
        tenths = int(round(int(value) / step)) * step
        if not low <= tenths <= high:
            raise DeviceError(f"{name}: {value} liegt außerhalb von {low / 10:g} … {high / 10:g} °C")
        self._send({key: tenths / 10})
        if key == "occupied_heating_setpoint" and self.memo.get().get("boost"):
            self.memo.put(boost=None)

    def ensure(self, name: str, value) -> None:
        self.set(name, value)   # set() sends nothing if the W600 has the value already

    def set_mode(self, mode: str, *, plan: int = 1, boost_minutes: int = 30) -> None:
        """manual, auto (the app runs its plan), boost, boost_off, off – as heizapp.trv.Thermostat.set_mode."""
        memo = self.memo.get()
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        on = {} if values.get("system_mode") == "heat" else {"system_mode": "heat"}
        if mode == "manual":
            back = (memo.get("boost") or {}).get("back")
            self._send({**on, **({"occupied_heating_setpoint": back / 10} if _number(back) is not None else {})})
            self.memo.put(auto=False, boost=None)
        elif mode == "auto":
            if not memo.get("plan"):
                raise DeviceError(NO_PLAN)
            key, temp = plan_point(memo["plan"], self.clock(), _tenths(values.get("anti_freeze_temperature")))
            self._send({**on, "occupied_heating_setpoint": temp / 10})
            self.memo.put(auto=True, boost=None, applied=key)
        elif mode == "boost":
            minutes = max(1, min(BOOST_MAX, int(boost_minutes)))
            before = memo.get("boost") or {"back": _tenths(values.get("occupied_heating_setpoint")),
                                           "off": values.get("system_mode") == "off"}
            self._send({**on, "occupied_heating_setpoint": BOOST_TEMP}, force=True)
            self.memo.put(boost={"until": time.time() + minutes * 60, "back": before.get("back"),
                                 "off": bool(before.get("off"))})
        elif mode == "boost_off":
            if memo.get("boost"):
                self._end_boost(memo)
        elif mode == "off":
            self._send({"system_mode": "off"})
            self.memo.put(auto=False, boost=None)
        else:
            raise ValueError(f"unbekannter Modus {mode!r}")

    def _end_boost(self, memo: dict) -> str:
        """Back from a boost: off again if it was off, in Automatik to the plan's temperature for now, else to the one
        from before."""
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        if (memo.get("boost") or {}).get("off"):
            self._send({"system_mode": "off"})
            self.memo.put(boost=None)
            return "Boost vorbei – wieder aus"
        if memo.get("auto") and memo.get("plan"):
            key, temp = plan_point(memo["plan"], self.clock(), _tenths(values.get("anti_freeze_temperature")))
            self._send({"occupied_heating_setpoint": temp / 10})
            self.memo.put(boost=None, applied=key)
            return f"Boost vorbei – nach Plan {_deg(temp / 10)}"
        back = (memo.get("boost") or {}).get("back")
        if _number(back) is not None:
            self._send({"occupied_heating_setpoint": back / 10})
        self.memo.put(boost=None)
        return "Boost vorbei" + (f" – wieder {_deg(back / 10)}" if _number(back) is not None else "")

    def _own_plan_due(self, memo: dict, values: dict) -> bool:
        """Its own weekly plan runs, as from the factory, and the app has not switched it off since it was paired."""
        done = _number(memo.get("own_off"))
        return values.get("system_mode") == "auto" and (done is None or (self.net.joined(self.ieee) or 0.0) > done)

    def _own_plan_off(self) -> str:
        """Switch its own weekly plan off, so that what the app sets holds. In Automatik the next look sets the
        temperature of the app's plan."""
        self._send({"system_mode": "heat"}, only={"system_mode": "auto"})
        self.memo.put(own_off=time.time(), applied=None)
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        setpoint = _number(values.get("occupied_heating_setpoint"))
        holds = setpoint is not None and values.get("system_mode") == "heat" and not self.memo.get().get("auto")
        return "eigener Wochenplan ausgeschaltet" + (f" – hält jetzt {_deg(setpoint)}" if holds else "")

    def calibrate(self) -> None:
        """„Ventil einmessen“: the W600 moves its valve once fully open and closed to learn its way (it says how far
        it is in calibrated – the app asks along for a while). Zigbee2MQTT reports no value for it: nothing to wait for."""
        if self.net.send(self.ieee, {"calibrate": "start"}) is None:
            raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
        self._calibrating_until = time.time() + CALIBRATION_WATCH

    def use_room(self, temp: float | None) -> None:
        """Regulate by the room sensor (temp: its value now, °C) – or, with None, by the W600's own sensor again."""
        if temp is None:
            self._send({"sensor": "internal"})
            self._room_sent = None
            return
        self._send_room(temp, arm=True)

    def _send_room(self, temp: float, arm: bool = False, at: float | None = None) -> None:
        """The room sensor's value (°C) to the W600 – armed first if it does not take one yet. at: the look's time."""
        temp = round(temp, 1)
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        arm = arm or values.get("sensor") != "external"
        self._send({**({"sensor": "external"} if arm else {}), "external_temperature_input": temp}, force=True)
        self._room_sent = (time.time() if at is None else at, temp)

    # ---------------------------------------------------------------- the app's look, every few seconds
    def tick(self, now: float, room_temp: float | None, online: bool = True) -> Job | None:
        """One look of the app's poller. Asks for the valve's position every POSITION_EVERY seconds (the answer is
        not waited for); returns what has to be written – the end of a boost, its own weekly plan off, a change point
        of the plan, the room sensor's value – as a Job for the pool, or None. One job at a time; after a failure the
        next try waits RETRY_AFTER seconds."""
        st = self.net.thermostat(self.ieee)
        if not online or not st or st["device"] is None or self.net.problem():
            return None
        self._note_position(st)
        if now - self._position_asked >= POSITION_EVERY:
            self._position_asked, self._position_seq = now, st["seq"]
            self.net.send(self.ieee, {"position": "", **({"calibrated": ""} if now < self._calibrating_until else {})},
                          "get")
        if self._busy or now < self._retry:
            return None
        job = self._due(self.memo.get(), now, room_temp, st["values"])
        if job is None:
            return None
        self._busy, action = True, job.run

        def run() -> str | None:
            try:
                return action()
            except Exception:
                self._retry = time.time() + RETRY_AFTER
                raise
            finally:
                self._busy = False
        job.run = run
        return job

    def _due(self, memo: dict, now: float, room_temp: float | None, values: dict) -> Job | None:
        """What tick() has to write now – the most urgent first."""
        boost = memo.get("boost")
        if isinstance(boost, dict) and now >= (_number(boost.get("until")) or 0):
            return Job("Boost vorbei", lambda: self._end_boost(memo))
        if self._own_plan_due(memo, values):
            if now - (self.net.joined(self.ieee) or 0.0) < NEW_QUIET:
                return None
            return Job("eigener Wochenplan ausgeschaltet", self._own_plan_off)
        if memo.get("auto") and memo.get("plan") and not boost and values.get("system_mode") == "heat":
            key, temp = plan_point(memo["plan"], self.clock(), _tenths(values.get("anti_freeze_temperature")))
            if memo.get("applied") != key:
                def apply() -> None:
                    self._send({"occupied_heating_setpoint": temp / 10})
                    self.memo.put(applied=key)
                return Job(f"nach Plan {_deg(temp / 10)} ab {key[11:]}", apply)
        if memo.get("room") and room_temp is not None:
            sent, temp = self._room_sent, round(room_temp, 1)
            armed = values.get("sensor") == "external"
            if not armed or sent is None or now - sent[0] >= ROOM_EVERY \
                    or (abs(temp - sent[1]) >= ROOM_STEP - 1e-9 and now - sent[0] >= ROOM_SOON):
                return Job(f"Raumfühler {_deg(temp)} geschickt" if armed
                           else f"regelt jetzt nach dem Raumfühler ({_deg(temp)})",
                           lambda: self._send_room(temp, at=now), quiet=armed)
        if not memo.get("room") and values.get("sensor") == "external":   # switched back, or it did not hear it
            return Job("regelt wieder nach dem eigenen Fühler", lambda: self.use_room(None))
        return None

    # ---------------------------------------------------------------- around a firmware update
    def keep_settings(self) -> dict:
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        with self._keep_lock:
            self._kept = {k: values[k] for k in KEEP if values.get(k) not in (None, "")}
            return dict(self._kept)

    def forget_settings(self) -> None:
        with self._keep_lock:
            self._kept = None

    def restore_settings(self) -> tuple[dict, dict]:
        """After a firmware update: write back what keep_settings() remembered – the room sensor's value comes again
        with the next look (it is armed anew). Returns (what it reported differently, what was written)."""
        with self._keep_lock:
            kept = dict(self._kept or {})
        values = (self.net.thermostat(self.ieee) or {}).get("values") or {}
        mode = {k: kept[k] for k in ("system_mode", "occupied_heating_setpoint") if k in kept}
        if mode.get("system_mode") != "heat":   # off, or its own weekly plan: that sets the temperature
            mode.pop("occupied_heating_setpoint", None)
        steps = [{k: kept[k] for k in ("local_temperature_calibration", "anti_freeze_temperature", "child_lock",
                                       "window_detection") if k in kept}, mode]
        for payload in steps:
            if payload:
                self._send(payload, force=True)
        with self._keep_lock:
            self._kept = None
        self._room_sent = None
        written = {k: x for payload in steps for k, x in payload.items()}
        return ({k: values[k] for k in written if values.get(k) is not None and values[k] != written[k]}, written)

    @staticmethod
    def describe(values: dict, plan: str = "Heizplan") -> str:
        return describe(values, plan)

    # ---------------------------------------------------------------- heating plans
    def plan_problems(self, days: dict, frost: int | None = None) -> list[str]:
        return []   # the app runs the plan: no limit of change points

    def write_plan(self, plan: int, days: dict[int, list[str]]) -> list[int]:
        """Keep a week (the AeroFlow's windows per day, see plans.to_device) for the app to run; returns the days that
        changed. In Automatik the next look sets the temperature of the new plan."""
        old = self.memo.get().get("plan") or {}
        new = {str(d): list(days.get(d, [])) for d in range(1, 8)}
        self.memo.put(plan=new, applied=None)
        return [d for d in range(1, 8) if old.get(str(d)) != new[str(d)]]

    def read_plan(self, plan: int) -> dict[int, list[str]]:
        kept = self.memo.get().get("plan")
        if not kept:
            raise DeviceError("Der W600 hat noch keinen Heizplan von der App.")
        return {int(d): list(w) for d, w in kept.items()}

    def set_clock(self, now) -> float:
        raise DeviceError("Das Thermostat bekommt die Uhrzeit über Zigbee.")

    def set_valve(self, heat: int, idle: int, spielraum: float) -> None:
        raise ValueError(SELF)

    def set_regulation(self, mode: str, heat: int | None = None, idle: int | None = None,
                       spielraum: float | None = None) -> None:
        raise ValueError(SELF)
