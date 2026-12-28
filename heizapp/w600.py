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
  Ein / Aus                 system_mode "heat" / "off"
  Automatik                 system_mode "auto": sein eigener Wochenplan läuft. Was jemand dabei verstellt
                            (override_active true), gilt temperature_setpoint_hold_duration Minuten lang – ab Werk 120,
                            0 heißt: bis zum nächsten Wechsel im Plan
  Wochenplan                weekly_schedule_monday … ("06:00/home, 22:00/sleep") und save_schedule "trigger" in einer
                            Nachricht; schedule_upload_status "staged" / "in_progress", dann "success" oder "failed"
  Temperaturen im Plan      preset_home_temperature … (fünf Stück, 5–30 °C, Schritt 0,5) – jede in einer eigenen
                            Nachricht: Von mehreren in einer nimmt Zigbee2MQTT nur die erste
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

Er regelt sein Ventil selbst; stellen lässt es sich nicht, position kann man nur lesen (Definition vom 27.12.2026). Seit
0.5.36 gibt es für ihn trotzdem „Gleichmäßig“: Die App legt eine Kleinigkeit auf seine Korrektur, wenn es länger zu kühl oder
zu warm bleibt (heizapp.korrektur.Even). Was sie darauf gelegt hat, zieht sie von seiner Temperatur und seiner Korrektur
wieder ab – room_temp und temp_corr sind immer die Werte ohne diese Kleinigkeit.

Nach dem Einmessen fängt er bei 0 % neu an und öffnet dann nur um etwa ein halbes Prozent in fünf Minuten: Am 28.12.2026 waren
es nach 45 Minuten 5 %, obwohl es ihm 2,5 °C zu kühl war. Wird es ihm dagegen mit einer neuen Temperatur auf einmal zu kühl,
geht er in weniger als anderthalb Minuten auf etwa 34 % (so jeden Morgen um 6 Uhr). Deshalb stellt die App sie nach „Einmessen“
noch einmal ein (ab 0.5.40, bisher nur nachgespielt): Zehn Minuten später kommt für drei Minuten eine, bei der es ihm warm
genug ist, und dann wieder die von vorher – die steht so lange auch auf der Seite und im Verlauf.

Der Heizplan kommt auf den W600 selbst (ab 0.5.24), dann heizt er auch ohne den Pi nach Plan. „Senden“ gilt in der App
sofort; danach überträgt sie ihn im Hintergrund, solange „Automatik“ läuft: erst die Temperaturen, dann alle sieben Tage.
Zigbee2MQTT baut daraus ein kleines Paket, das der W600 sich wie eine Firmware abholt. Erst wenn er es hat, schaltet die
App seinen eigenen Plan ein. Bis dahin – und wenn es dreimal nicht klappt oder der Plan nicht passt (höchstens fünf
verschiedene Temperaturen, sieben Wechsel am Tag, 15 Minuten dazwischen) – stellt die App zu jedem Wechsel die Temperatur
ein. Führt er den Plan selbst, sieht sie nach jedem Wechsel nach, ob er umgeschaltet hat: Nutzer berichten, dass Zeitpläne
beim W600 manchmal ausbleiben (Forum von Aqara, März 2026). Dann fragt sie ihn und stellt die Temperatur selbst ein. Was
jemand dazwischen ändert (am Rad oder in der App), gilt bis zum nächsten Wechsel. Boost: 30 °C für die gewählte Zeit,
danach zurück.

Ab Werk läuft auf ihm schon ein Wochenplan (der echte am 23.12.2026: system_mode "auto", schedule "ON"). Deshalb schaltet
die App den einmal nach jedem Anlernen aus (ab 0.5.23). Schaltet ihn danach jemand auf der Seite von Zigbee2MQTT wieder
ein, lässt sie ihn laufen.

Neue Firmware: Zigbee2MQTT sieht nur nach, wenn ein Gerät danach fragt. Ob der W600 das von selbst tut, ist nicht bekannt –
deshalb fragt die App einmal am Tag nach (ab 0.5.24). Angeboten wird nur eine, die neuer ist als seine: Zigbee2MQTTs Liste
kann älter sein (23.12.2026: dort 2848, das Gerät kam mit 3452). 2848 steht in der Liste als 28 · 256 + 48.

Er schläft und fragt seinen Elternknoten nur etwa alle 5 Sekunden nach Neuem. Zigbee2MQTT 2.14.3 schickt Befehle
direkt, und manche gehen dabei verloren (zigbee-herdsman-converters #13242, ein Entwurf). Ein Befehl geht deshalb bis
zu dreimal hinaus, bis Zigbee2MQTT den neuen Wert meldet.

Was die App sich je W600 merkt (Memo – in data.json heaters[<IEEE>]["w600"]): auto (Automatik), plan (die Fenster je
Tag, wie send_plan sie schickt), applied (der letzte Wechsel des Plans, der eingestellt ist), send (der Plan soll noch auf
das Gerät: tries, next – oder seit wann er unterwegs ist und was: at, days, temps – oder failed), own (was das Gerät davon
selbst hat: days, temps, frost, at), boost (bis wann, und die Temperatur danach), room (nach dem Raumfühler regeln),
gleich („Gleichmäßig“: on, corr – seine Korrektur ohne das, was die App darauf legt, in 0,1 °C – und auf: wie viel je Sollwert
passt), push (nach „Einmessen“ soll die Temperatur noch einmal eingestellt werden: seit wann – at – und welche – setpoint –, und
solange die niedrigere gilt: low, since und by_hand), own_off (wann sie den Wochenplan ab Werk zuletzt ausgeschaltet hat),
fw_asked und fw_next (wann sie zuletzt nach neuer Firmware gefragt hat und wann sie wieder fragt).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from . import korrektur
from .device import DeviceError
from .trv import (BATTERY_LOW, DAY_KEYS, LOST_AFTER, OFF, QUERY_EVERY, NoAnswer, _matches, _number, _tenths, day_points)

log = logging.getLogger("heizapp.zigbee")
MODEL = "WT-A03E"
ANSWER = 20.0               # seconds Zigbee2MQTT has to report the new values after one attempt …
ATTEMPTS = 3                # … and so many attempts: it sleeps, and some commands get lost on the way
POSITION_EVERY = 5 * 60     # seconds between two questions for the valve's position
POSITION_ANSWER = 60        # seconds within which its next word is taken as the answer (it wakes every 5 seconds)
POSITION_FRESH = 15 * 60    # seconds an answered position counts
CALIBRATION_WATCH = 10 * 60  # seconds after „Ventil einmessen“ the app asks along how far it is – then it sets the temperature
#                             anew (_push_due): first lower …
PUSH_LOWER, PUSH_WARM = 20, 5   # … by so much at least, and so much below what it measures (0.1 °C): warm enough for it …
PUSH_HOLD = 3 * 60          # … for so many seconds: the real one took 13 to 75 to move its valve after a new one
PUSH_UNTIL = 2 * 3600       # seconds after which the app no longer tries that
BOOST_TEMP = 30.0           # °C: a boost opens the valve fully – the highest setpoint
BOOST_MAX = 180             # minutes
ROOM_EVERY = 15 * 60        # seconds: the room sensor's value goes out at least this often (it waits 75 minutes) …
ROOM_SOON = 5 * 60          # … after a change of ROOM_STEP already after this many seconds
ROOM_STEP = 0.2             # °C
RETRY_AFTER = 2 * 60        # seconds before the app tries again what it could not write
NEW_QUIET = 60              # seconds a new one is left alone: Zigbee2MQTT asks it for all its settings (took 54 s)
SEND_TRIES = 3              # so often the app tries to bring a plan onto the W600, then it runs the plan itself
UPLOAD_START = 60           # seconds within which Zigbee2MQTT says that it has taken a plan to transfer …
UPLOAD_MAX = 15 * 60        # … and in which it arrives (Zigbee2MQTT gives up after 5 minutes without a word of the W600)
FOLLOW_MAX = 3              # so often per change of the plan the app switches its own plan on, should it not stay on
TURN_WAIT = 3 * 60          # seconds after a change of the plan: has the W600 not switched by then, the app asks it …
TURN_ANSWER = 60            # … and so many seconds later it sets the temperature itself
FIRMWARE_FIRST = 10 * 60    # seconds after the app's start or a pairing before it asks for a newer firmware …
FIRMWARE_EVERY = 24 * 3600  # … then so many seconds later again …
FIRMWARE_AGAIN = 6 * 3600   # … and this soon when there was no answer
NOT_ANSWERED = ("Das Thermostat hat nach drei Versuchen nicht geantwortet – vielleicht ist es zu weit vom Pi weg. "
                "Bitte gleich noch einmal versuchen.")
NO_PLAN = ("Der W600 hat noch keinen Heizplan von der App – bitte zuerst über seinen Raum senden („Räume“ › "
           "Heizplan › Senden).")
PLAN_COMES = "kommt in den nächsten Minuten auf das Thermostat selbst"   # what the page says after „Senden“
SELF = "Der W600 regelt sein Ventil selbst – hier geht nur „Ab Werk“ oder „Gleichmäßig“."
# its own weekly plan knows five temperatures by name; which of them a plan with one to five uses, the warmest first
USES = (("home",), ("home", "sleep"), ("home", "wind_down", "sleep"), ("home", "wind_down", "away", "sleep"),
        ("home", "wind_down", "away", "sleep", "vacation"))
PRESETS = {name: f"preset_{name}_temperature" for name in USES[-1]}
DAY_CHANGES, CHANGE_GAP = 7, 15   # … and at most 7 changes a day, at least 15 minutes apart (its manual)
HOLD = "temperature_setpoint_hold_duration"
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


class GaveUp(DeviceError):
    """The app does not try it again by itself – the text says what holds instead."""


@dataclass
class Job:
    """What Thermostat.tick() hands the app's pool: run() writes it (NoAnswer if the W600 did not confirm it) and may
    say more exactly what it did – „“: there was nothing left to do."""
    what: str                    # in words, for the log: „nach Plan 21 °C ab 06:00“
    run: Callable[[], str | None]
    quiet: bool = False          # the room sensor's value every 15 minutes: only in the detailed log


def _deg(value: float) -> str:
    return f"{value:g} °C".replace(".", ",")


def changes(plan: dict, frost: int | None) -> list[tuple[int, int, int]]:
    """The changes in a week of an app plan: (day 1 … 7, minute, temperature in 0.1 °C, in the W600's steps of 0.5 °C from
    5 to 30 °C). plan: the windows per day („1“ … „7“, Monday … Sunday) in the AeroFlow's format, as write_plan keeps them;
    a gap holds the frost protection (trv.day_points). Midnight counts only if the temperature changes there – what
    someone sets in the evening holds until the morning. A plan that never changes has one entry: Monday 00:00."""
    points = [(day, minute, max(50, min(300, round(temp / 5) * 5))) for day in range(1, 8)
              for minute, temp in day_points(plan.get(str(day)) or [], frost)]
    found, before = [], points[-1][2]   # Sunday evening goes on into Monday
    for day, minute, temp in points:
        if temp != before:
            found.append((day, minute, temp))
        before = temp
    return found or [(1, 0, before)]


def plan_point(plan: dict, local: datetime, frost: int | None) -> tuple[str, int]:
    """The change of an app plan that holds at local time: („2026-12-19 06:00“, temperature in 0.1 °C)."""
    week, today = changes(plan, frost), local.isoweekday()
    past = [c for c in week if c[:2] <= (today, local.hour * 60 + local.minute)]
    day, minute, temp = past[-1] if past else week[-1]   # before the first one of the week: the last of the week before
    since = local.date() - timedelta(days=(today - day) % 7 or (0 if past else 7))
    return f"{since:%Y-%m-%d} {minute // 60:02d}:{minute % 60:02d}", temp


def own_week(plan: dict, frost: int | None) -> tuple[dict | None, str | None]:
    """An app plan as the W600 can hold it itself – {days: {„1“: „06:00/home, 22:00/sleep“, …}, temps: {„home“: 220,
    „sleep“: 170}}, written like Zigbee2MQTT repeats it – and None; or None and why it does not fit."""
    week = changes(plan, frost)
    temps = sorted({temp for _, _, temp in week}, reverse=True)
    if len(temps) > len(USES):
        return None, f"mehr als {len(USES)} verschiedene Temperaturen"
    if max(sum(1 for c in week if c[0] == day) for day in range(1, 8)) > DAY_CHANGES:
        return None, f"mehr als {DAY_CHANGES} Wechsel an einem Tag"
    at = [(day - 1) * 1440 + minute for day, minute, _ in week]
    if len(at) > 1 and min((b - a) % (7 * 1440) for a, b in zip(at, at[1:] + at[:1])) < CHANGE_GAP:
        return None, f"zwei Wechsel mit weniger als {CHANGE_GAP} Minuten Abstand"
    names = dict(zip(temps, USES[len(temps) - 1]))
    return {"days": {str(d): ", ".join(f"{m // 60:02d}:{m % 60:02d}/{names[t]}" for day, m, t in week if day == d)
                     for d in range(1, 8)}, "temps": {names[t]: t for t in temps}}, None


def file_version(firmware: str | None) -> int | None:
    """„0.0.0_3452“ as Zigbee2MQTT's list and its update state write it: 34 · 256 + 52 – None if it looks otherwise."""
    m = re.fullmatch(r"\d+\.\d+\.\d+_(\d\d)(\d\d)", firmware or "")
    return int(m[1]) * 256 + int(m[2]) if m else None


def describe(values: dict, plan: str = "Heizplan") -> str:
    """Settings of a W600 (Zigbee2MQTT's names, see KEEP) in words for the log: „fest auf 21 °C, Korrektur +0,3 °C,
    Frostschutz 7 °C“. plan: unused – its plan does not come back with them, it is transferred anew."""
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
        self._mode = threading.RLock()       # one change of its mode at a time: the page's or the app's own
        self._begun = time.time()
        self._turn: tuple[str, int | None, float | None] | None = None   # the plan's last change, while it runs it
        #                                      itself: (which, its setpoint then, when the app asked whether it switched)
        self._followed = ("", 0)             # (change of the plan, how often the app switched its own plan on since)
        self._held = ""                      # the change of the plan at which the app last wrote HOLD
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
        self._even: korrektur.Even | None = None   # „Gleichmäßig“, while it is on
        self._even_said: str | None = None   # why it changes its correction next, for the log
        self._even_lock = threading.Lock()   # one change of what the memo keeps of it at a time
        self._corrected = 0.0                # time.time() of the last change of its correction: for korrektur.REST
        #                                      seconds the app asks along how warm it is
        self._correcting = False             # its correction is being written from the page: the app's look waits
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

    def _values(self) -> dict:
        return (self.net.thermostat(self.ieee) or {}).get("values") or {}

    def _own(self, memo: dict) -> dict | None:
        """What the W600 has got of the app's plan for itself (own_week, and at: when) – None if it was paired anew since."""
        own = memo.get("own")
        return own if isinstance(own, dict) and (_number(own.get("at")) or 0.0) > (self.net.joined(self.ieee) or 0.0) \
            else None

    def _holds(self, memo: dict, values: dict) -> bool:
        """The W600 has the app's plan as it is now – with today's frost protection in its gaps (not said yet: as then)."""
        own, plan = self._own(memo), memo.get("plan")
        if not own or not plan:
            return False
        frost = _tenths(values.get("anti_freeze_temperature"))
        return self._same_week(own, own_week(plan, own.get("frost") if frost is None else frost)[0])

    @staticmethod
    def _same_week(one: dict, week: dict | None) -> bool:
        return week is not None and one.get("days") == week["days"] and one.get("temps") == week["temps"]

    @staticmethod
    def _nudge(memo: dict, values: dict) -> int:
        """What the app has put onto its correction for „Gleichmäßig“ (0.1 °C): the one on the W600 minus the one without
        that. More than the app ever puts there is somebody else's doing: then it all is the correction."""
        even, corr = memo.get("gleich"), _tenths(values.get("local_temperature_calibration"))
        plain = _number(even.get("corr")) if isinstance(even, dict) else None
        n = round(corr - plain) if corr is not None and plain is not None else 0
        return n if abs(n) <= korrektur.NUDGE_MOST else 0

    def _setpoint(self, memo: dict, values: dict) -> int | None:
        """Its setpoint (0.1 °C) – while the app has set it lower for a few minutes, the one that comes back."""
        return memo["push"]["setpoint"] if self._lowered(memo, values) else _tenths(values.get("occupied_heating_setpoint"))

    def _translate(self, st: dict) -> dict:
        v, device, memo = st["values"], st["device"] or {}, self.memo.get()
        mode, left = v.get("system_mode"), self._boost_left(memo)
        plan_runs = memo.get("auto") or (mode == "auto" and self._own(memo) is not None)
        nudge, shown, corr = (self._nudge(memo, v), _tenths(v.get("local_temperature")),
                              _tenths(v.get("local_temperature_calibration")))
        return {
            "room_temp": None if shown is None else shown - nudge,
            "setpoint": self._setpoint(memo, v),
            "manual_sp": self._setpoint(memo, v),
            "heater_state": 1 if v.get("running_state") == "heat" else 0,
            "operating_mode": (OFF if mode == "off" else 2 if left else 1 if plan_runs else 0)
            if mode in ("off", "heat", "auto") else None,
            "open_window": 1 if v.get("window_open") is True else 0,
            "boost_remaining": f"{left // 60}:{left % 60:02d}" if left else None,
            "antifrost_sp": _tenths(v.get("anti_freeze_temperature")),
            "heating_plan": None,   # it has no places for plans: it holds one (info: plan_state)
            "temp_corr": None if corr is None else corr - nudge,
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
        """What the setup shows beyond the AeroFlow's values, as heizapp.trv.Thermostat.info – regulation: mode „werk“ (it
        regulates alone) or „gleich“ (the app helps, see heizapp.korrektur) with what is on its correction for that now
        (nudge, °C) and how it is (phase) –, and w600: when it last said its valve's position, whether the app gives it the
        room sensor's value (room) and it takes one (external), its calibration, whether a weekly plan that is not the
        app's runs on it (own_plan) and the app switches it off presently (own_plan_ends), where the app's plan is
        (plan_state, plan_why) and whether the W600 runs it itself just now (plan_runs), what its own sensor measures
        (internal_temp),
        when the app last asked for a newer firmware (fw_asked)."""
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
        model = (device or {}).get("model")
        plan_state, plan_why = self._plan_state(memo, v)
        return {"battery": round(battery) if battery is not None else None,
                "battery_low": battery is not None and battery <= BATTERY_LOW,
                "signal": _number(v.get("linkquality")), "faults": faults,
                "update": self._newer(v, device), "ota": self.net.firmware_job(self.ieee),
                "regulation": self._regulation(memo, v), "paired": device is not None,
                "firmware": (device or {}).get("firmware"),
                "model": "Aqara W600" + (f" ({model})" if model else ""),
                "heard": st.get("heard") or None,
                "w600": {"position_at": self._position_at if self.opening() is not None else None,
                         "room": bool(memo.get("room")), "external": v.get("sensor") == "external",
                         "calibrated": v.get("calibrated") if v.get("calibrated") in CALIBRATED else None,
                         "own_plan": v.get("system_mode") == "auto" and self._own(memo) is None,
                         "own_plan_ends": self._own_plan_due(memo, v), "plan_state": plan_state, "plan_why": plan_why,
                         "plan_runs": v.get("system_mode") == "auto" and self._own(memo) is not None,
                         "internal_temp": self._own_temp(v, self._nudge(memo, v)),
                         "fw_asked": _number(memo.get("fw_asked"))}}

    def _regulation(self, memo: dict, values: dict) -> dict:
        even = memo.get("gleich")
        if not (isinstance(even, dict) and even.get("on")):
            return {"mode": "werk"}
        return {"mode": "gleich", "nudge": self._nudge(memo, values) / 10, "phase": self._even.phase if self._even else None}

    def _plan_state(self, memo: dict, values: dict) -> tuple[str | None, str | None]:
        """Where the app's plan is, for the page: „device“ – the W600 has it; „sending“ – on its way there; „waiting“ – it
        goes there once Automatik runs; „failed“ – it did not get there, the app runs it; „app“ – the app runs it, because
        it does not fit (the second value says why) or was sent before the app could transfer it; None – there is none."""
        if not memo.get("plan"):
            return None, None
        if self._holds(memo, values):
            return "device", None
        why = own_week(memo["plan"], _tenths(values.get("anti_freeze_temperature")))[1]
        send = memo.get("send")
        if why or not (isinstance(send, dict) or isinstance(memo.get("own"), dict)):
            return "app", why
        if isinstance(send, dict) and send.get("failed"):
            return "failed", None
        return "sending" if memo.get("auto") and values.get("system_mode") == "heat" else "waiting", None

    def plan_text(self) -> str:
        """What comes next with a plan just sent (write_plan), for the answer on the page."""
        state, why = self._plan_state(self.memo.get(), self._values())
        return PLAN_COMES if state in ("sending", "waiting") else (
            f"die App schaltet nach ihm, auf das Thermostat passt er nicht ({why})" if why else "")

    @staticmethod
    def _newer(values: dict, device: dict | None) -> bool:
        """Zigbee2MQTT has a firmware for it that is newer than the one it says it has. Its own word („available“) is not
        enough: it compares with the version in the W600's question, and a plan comes as such a package, too."""
        update = values.get("update") if isinstance(values.get("update"), dict) else {}
        have, there = file_version((device or {}).get("firmware")), _number(update.get("latest_version"))
        return update.get("state") == "available" and (have is None or there is None or there > have)

    @staticmethod
    def _own_temp(v: dict, nudge: int = 0) -> float | None:
        """What its own sensor measures (°C), without the nudge of „Gleichmäßig“. While it regulates by it that is
        local_temperature – the real one says 0 °C in local_temperature_internal then, which only counts with the room
        sensor's value."""
        if v.get("sensor") != "external" or v.get("external_temperature_problem") is True:
            own = _number(v.get("local_temperature"))
            return own if own is None or not nudge else round(own - nudge / 10, 1)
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
    def _send(self, payload: dict, force: bool = False, only: dict | None = None, expect: dict | None = None) -> None:
        """Send payload as one command and wait until Zigbee2MQTT reports exactly these values (expect: these instead) –
        up to `attempts` times. Nothing is sent if they are so already (force: send anyway), or if it no longer reports
        the values of only: someone has set it otherwise meanwhile."""
        want = expect or payload
        with self._lock:
            st = self.net.thermostat(self.ieee)
            if only and not (st and st["values"] and _matches(st["values"], only)):
                return
            if not force and st and st["values"] and _matches(st["values"], want):
                self._keep(payload)
                return
            for attempt in range(1, self.attempts + 1):
                seq = self.net.send(self.ieee, payload)
                if seq is None:
                    raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
                if self.net.wait(self.ieee, seq, lambda values: _matches(values, want), self.answer) is not None:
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
        if key == "occupied_heating_setpoint":
            with self._mode:
                self._push_over()
        memo = self.memo.get()
        if name == "temp_corr" and isinstance(memo.get("gleich"), dict) and _number(memo["gleich"].get("corr")) is not None:
            self._correct(tenths, low, high)
            return
        if key == "occupied_heating_setpoint" and memo.get("boost") and self._values().get("system_mode") == "auto" \
                and self._own(memo):
            self._send({HOLD: 0})   # the boost had it go back to its plan after some minutes
        self._send({key: tenths / 10})
        if key == "occupied_heating_setpoint":
            memo = self.memo.get()
            if memo.get("plan"):   # by hand: the change of the plan that holds now has had its turn
                self.memo.put(boost=None, applied=self._point(memo, self._values())[0])
            elif memo.get("boost"):
                self.memo.put(boost=None)

    def _correct(self, tenths: int, low: int, high: int) -> None:
        """Another correction in „Gleichmäßig“: what the app has put onto the old one stays on top of it."""
        self._correcting = True
        try:
            total = max(low, min(high, tenths + self._nudge(self.memo.get(), self._values())))
            self._send({"local_temperature_calibration": total / 10})
            self._note_even(corr=tenths)
            self._just_corrected(time.time())
        finally:
            self._correcting = False

    def _note_even(self, **changes) -> None:
        """Change what the memo keeps of „Gleichmäßig“; None removes a value."""
        with self._even_lock:
            even = self.memo.get().get("gleich")
            even = {**(even if isinstance(even, dict) else {}), **changes}
            self.memo.put(gleich={k: x for k, x in even.items() if x is not None})

    def _just_corrected(self, now: float) -> None:
        """Its correction has changed: how warm is it with this one? By itself it may say so only later."""
        self._corrected = now
        if self._even:
            self._even.written(now)
        self.net.send(self.ieee, {"local_temperature": ""}, "get")

    def _point(self, memo: dict, values: dict) -> tuple[str, int]:
        """The change of its plan that holds now (plan_point)."""
        return plan_point(memo["plan"], self.clock(), _tenths(values.get("anti_freeze_temperature")))

    def ensure(self, name: str, value) -> None:
        self.set(name, value)   # set() sends nothing if the W600 has the value already

    def set_mode(self, mode: str, *, plan: int = 1, boost_minutes: int = 30) -> None:
        """manual, auto (by its plan: its own one if it has it, else the app runs it), boost, boost_off, off – as
        heizapp.trv.Thermostat.set_mode."""
        with self._mode:
            self._push_over()
            memo, values = self.memo.get(), self._values()
            on = {} if values.get("system_mode") == "heat" else {"system_mode": "heat"}
            if mode == "manual":
                back = (memo.get("boost") or {}).get("back")
                self._send({**on, **({"occupied_heating_setpoint": back / 10} if _number(back) is not None else {})})
                self.memo.put(auto=False, boost=None)
            elif mode == "auto":
                if not memo.get("plan"):
                    raise DeviceError(NO_PLAN)
                if self._holds(memo, values):
                    self._follow(memo, values)
                    return
                key, temp = self._point(memo, values)
                self._send({**on, "occupied_heating_setpoint": temp / 10})
                self.memo.put(auto=True, boost=None, applied=key)
            elif mode == "boost":
                minutes = max(1, min(BOOST_MAX, int(boost_minutes)))
                before = memo.get("boost") or {"back": _tenths(values.get("occupied_heating_setpoint")),
                                               "off": values.get("system_mode") == "off"}
                if values.get("system_mode") == "auto" and self._own(memo):
                    self._send({HOLD: minutes})   # its own plan goes on after them – also if the Pi fails meanwhile
                    on, self._held = {}, ""
                self._send({**on, "occupied_heating_setpoint": BOOST_TEMP}, force=True)
                self.memo.put(boost={"until": time.time() + minutes * 60, "back": before.get("back"),
                                     "off": bool(before.get("off"))})
            elif mode == "boost_off":
                self._end_boost()
            elif mode == "off":
                self._send({"system_mode": "off"})
                self.memo.put(auto=False, boost=None)
            else:
                raise ValueError(f"unbekannter Modus {mode!r}")

    def _follow(self, memo: dict, values: dict) -> None:
        """Automatik with the plan it has itself. The temperature the plan has now comes first: whether it takes that by
        itself when its plan is switched on in the middle of a time window is not known. „auto“ also ends what someone
        has set by hand. (With self._mode held.)"""
        key, temp = self._point(memo, values)
        on = {} if values.get("system_mode") in ("heat", "auto") else {"system_mode": "heat"}
        self._send({**on, "occupied_heating_setpoint": temp / 10})
        self._send({"system_mode": "auto"}, expect={"system_mode": "auto", "override_active": False})
        self.memo.put(auto=True, boost=None, applied=key)

    def _end_boost(self) -> str:
        """Back from a boost: off again if it was off, in Automatik to the plan's temperature for now, else to the one
        from before."""
        with self._mode:
            memo, values = self.memo.get(), self._values()
            boost = memo.get("boost")
            if not isinstance(boost, dict):
                return ""   # ended by hand meanwhile
            if boost.get("off"):
                self._send({"system_mode": "off"})
                self.memo.put(boost=None)
                return "Boost vorbei – wieder aus"
            if memo.get("plan") and (memo.get("auto") or (values.get("system_mode") == "auto" and self._own(memo))):
                key, temp = self._point(memo, values)
                if self._holds(memo, values):
                    self._follow(memo, values)
                else:
                    self._send({"occupied_heating_setpoint": temp / 10})
                    self.memo.put(boost=None, applied=key)
                return f"Boost vorbei – nach Plan {_deg(temp / 10)}"
            back = boost.get("back")
            if _number(back) is not None:
                self._send({"occupied_heating_setpoint": back / 10})
            self.memo.put(boost=None)
            return "Boost vorbei" + (f" – wieder {_deg(back / 10)}" if _number(back) is not None else "")

    def _own_plan_due(self, memo: dict, values: dict) -> bool:
        """A weekly plan that is not the app's runs on it, as from the factory, and the app has not switched it off since
        it was paired."""
        done = _number(memo.get("own_off"))
        return values.get("system_mode") == "auto" and self._own(memo) is None \
            and (done is None or (self.net.joined(self.ieee) or 0.0) > done)

    def _own_plan_off(self) -> str:
        """Switch that plan off, so that what the app sets holds. In Automatik the next look sets the temperature of the
        app's plan."""
        with self._mode:
            self._send({"system_mode": "heat"}, only={"system_mode": "auto"})
            self.memo.put(own_off=time.time(), applied=None)
            values = self._values()
            setpoint = _number(values.get("occupied_heating_setpoint"))
            holds = setpoint is not None and values.get("system_mode") == "heat" and not self.memo.get().get("auto")
            return "eigener Wochenplan ausgeschaltet" + (f" – hält jetzt {_deg(setpoint)}" if holds else "")

    def calibrate(self) -> None:
        """„Ventil einmessen“: the W600 moves its valve once fully open and closed to learn its way (it says how far
        it is in calibrated – the app asks along for a while). Zigbee2MQTT reports no value for it: nothing to wait for.
        Afterwards the app sets its temperature anew (_push_due)."""
        with self._mode:
            self._push_over()
            if self.net.send(self.ieee, {"calibrate": "start"}) is None:
                raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
            now, setpoint = time.time(), _tenths(self._values().get("occupied_heating_setpoint"))
            self._calibrating_until = now + CALIBRATION_WATCH
            self.memo.put(push={"at": now, "setpoint": setpoint} if setpoint is not None else None)

    def measuring(self) -> bool:
        """Is „Ventil einmessen“ under way, or is it still to get its temperature anew? What it shows meanwhile does not count."""
        return isinstance(self.memo.get().get("push"), dict)

    # after that: its temperature once more, so that it opens its valve as far as with a new one
    def _push_due(self, memo: dict, now: float, values: dict) -> Job | None:
        """Is it time to set it lower? Not if it has had another temperature since – by a hand, the plan, a boost –, that does the
        same, nor if it is off: then it gets one with the next change."""
        push = memo.get("push")
        if not isinstance(push, dict) or self._lowered(memo, values):   # switched off meanwhile: back when it is on again
            return None
        since = now - push["at"]
        if values.get("system_mode") == "off" or _tenths(values.get("occupied_heating_setpoint")) != push["setpoint"] \
                or not 0 <= since < PUSH_UNTIL:
            self.memo.put(push=None)
            return None
        if since < CALIBRATION_WATCH or values.get("window_open") is True:
            return None
        return Job("nach dem Einmessen kurz heruntergestellt", lambda: self._push_lower(now), quiet=True)

    def _push_lower(self, now: float) -> str | None:
        with self._mode:
            push, values = self.memo.get().get("push"), self._values()
            if not isinstance(push, dict):
                return ""
            back, own = push["setpoint"], _tenths(values.get("local_temperature"))
            low = max(WRITABLE["setpoint"][1], min(back - PUSH_LOWER, back if own is None else own // 5 * 5 - PUSH_WARM))
            if low >= back:   # frost protection: it is not to heat
                self.memo.put(push=None)
                return ""
            # noted before it goes out: should the app stop now, it knows afterwards what has to come back
            self.memo.put(push={**push, "low": low, "since": now, "by_hand": values.get("override_active") is True})
            self._send({"occupied_heating_setpoint": low / 10}, only={"occupied_heating_setpoint": back / 10})

    @staticmethod
    def _lowered(memo: dict, values: dict) -> bool:
        """The app has set it lower for a few minutes (_push_lower), and nobody has set it otherwise since."""
        push = memo.get("push")
        return isinstance(push, dict) and push.get("low") is not None \
            and _tenths(values.get("occupied_heating_setpoint")) == push["low"]

    def _push_back(self) -> str | None:
        with self._mode:
            return None if self._push_over() else ""

    def _push_over(self) -> bool:
        """Is it set lower just now, the temperature from before comes back – also before anything else is set. (With self._mode
        held.)"""
        memo, values = self.memo.get(), self._values()
        if not self._lowered(memo, values):
            return False
        push = memo["push"]
        # what someone has set by hand holds until the plan's next change – has there been one in these minutes?
        by_hand = push["by_hand"] and not (memo.get("plan") and self._point(memo, values)[0] != memo.get("applied"))
        self._send({"occupied_heating_setpoint": push["setpoint"] / 10}, only={"occupied_heating_setpoint": push["low"] / 10})
        self.memo.put(push=None)
        if values.get("system_mode") == "auto" and not by_hand:
            try:   # its plan goes on. Should it not say so: with the plan's next change it does in any case
                self._send({"system_mode": "auto"}, expect={"system_mode": "auto", "override_active": False})
            except NoAnswer:
                pass
        return True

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
        not waited for); returns what has to be written – the end of a boost, a change of the plan, the plan itself on its
        way to the W600, the room sensor's value, the question for a newer firmware … – as a Job for the pool, or None.
        One job at a time; after a failure the next try waits RETRY_AFTER seconds."""
        st = self.net.thermostat(self.ieee)
        if not online or not st or st["device"] is None or self.net.problem():
            return None
        self._note_position(st)
        if now - self._position_asked >= POSITION_EVERY:
            self._position_asked, self._position_seq = now, st["seq"]
            self.net.send(self.ieee, {"position": "", **({"calibrated": ""} if now < self._calibrating_until else {}),
                                      **({"local_temperature": ""} if 0 <= now - self._corrected < korrektur.REST else {})},
                          "get")
        if self._busy or now < self._retry:
            return None
        job = self._due(self.memo.get(), now, room_temp, st)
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

    def _due(self, memo: dict, now: float, room_temp: float | None, st: dict) -> Job | None:
        """What tick() has to write now – the most urgent first."""
        values, boost = st["values"], memo.get("boost")
        if self._lowered(memo, values) and values.get("system_mode") != "off":   # nothing else until it is back again
            push = memo["push"]
            return None if 0 <= now - push["since"] < PUSH_HOLD else \
                Job(f"nach dem Einmessen neu eingestellt: {_deg(push['setpoint'] / 10)}", self._push_back)
        if isinstance(boost, dict) and now >= (_number(boost.get("until")) or 0):
            return Job("Boost vorbei", self._end_boost)
        if self._own_plan_due(memo, values):
            if now - (self.net.joined(self.ieee) or 0.0) < NEW_QUIET:
                return None
            return Job("eigener Wochenplan ausgeschaltet", self._own_plan_off)
        plan = memo.get("plan") and not boost
        return (self._plan_due(memo, now, values) if plan else None) or (self._transfer_due(memo, now, st) if plan else None) \
            or self._push_due(memo, now, values) or self._room_due(memo, now, room_temp, values) \
            or self._even_due(memo, now, room_temp, st) or self._firmware_due(memo, now, values)

    # the plan: the app sets each change – or the W600 does it itself, and the app looks whether it did
    def _plan_due(self, memo: dict, now: float, values: dict) -> Job | None:
        mode, holds = values.get("system_mode"), self._holds(memo, values)
        key, temp = self._point(memo, values)
        what = f"nach Plan {_deg(temp / 10)} ab {key[11:]}"
        if mode == "heat" and memo.get("auto"):
            times = self._followed[1] if self._followed[0] == key else 0
            if holds and times < FOLLOW_MAX:
                self._followed = (key, times + 1)
                return Job("schaltet ab jetzt selbst nach Plan", lambda: self._keep_to_plan(True))
            return Job(what, lambda: self._keep_to_plan(False)) if memo.get("applied") != key else None
        if mode != "auto" or self._own(memo) is None:   # off, by hand – or a plan someone else has switched on
            return None
        if not holds:   # it still runs the app's plan from before
            return Job(what, self._take_over)
        if memo.get("applied") != key:
            return self._watch(now, values, key, temp)
        if _number(values.get(HOLD)) and self._held != key:   # what someone sets by hand is to hold until the next change
            self._held = key
            return Job("von Hand Eingestelltes gilt bis zum nächsten Wechsel", lambda: self._send({HOLD: 0}), quiet=True)
        return None

    def _keep_to_plan(self, itself: bool) -> str | None:
        """Automatik: its own plan on (itself) – or the temperature the app's plan has now."""
        with self._mode:
            memo, values = self.memo.get(), self._values()
            if not memo.get("auto") or not memo.get("plan") or values.get("system_mode") != "heat":
                return ""   # switched over meanwhile
            if itself and self._holds(memo, values):
                self._follow(memo, values)
                return None
            key, temp = self._point(memo, values)
            self._send({"occupied_heating_setpoint": temp / 10})
            self.memo.put(applied=key)
            return f"nach Plan {_deg(temp / 10)} ab {key[11:]}"

    def _take_over(self) -> str:
        """The plan it runs itself is no longer the app's: from here on the app runs it, until the W600 has the new one."""
        with self._mode:
            memo, values = self.memo.get(), self._values()
            if values.get("system_mode") != "auto" or not memo.get("plan"):
                return ""
            key, temp = self._point(memo, values)
            self._send({"system_mode": "heat", "occupied_heating_setpoint": temp / 10}, force=True)
            self.memo.put(auto=True, applied=key)
            return f"nach Plan {_deg(temp / 10)} ab {key[11:]}"

    def _watch(self, now: float, values: dict, key: str, temp: int) -> Job | None:
        """Its plan had a change: has it switched by itself? If not, the app asks it once and then sets the temperature. What
        someone sets by hand after the change holds."""
        setpoint = _tenths(values.get("occupied_heating_setpoint"))
        since = (self.clock().replace(tzinfo=None) - datetime.strptime(key, "%Y-%m-%d %H:%M")).total_seconds()
        by_hand = False
        if self._turn is None or self._turn[0] != key:
            self._turn = (key, setpoint, None)
            by_hand = since >= TURN_WAIT and values.get("override_active") is True   # the app was away at the change
        if setpoint == temp:
            log.info("Zigbee: W600 %s hat selbst umgeschaltet: %s (Plan ab %s)", self.ieee, _deg(temp / 10), key[11:])
            self.memo.put(applied=key)
            return None
        if by_hand or setpoint != self._turn[1]:
            log.info("Zigbee: W600 %s wurde nach dem Wechsel um %s von Hand verstellt", self.ieee, key[11:])
            self.memo.put(applied=key)
            return None
        if since < TURN_WAIT:
            return None
        if self._turn[2] is None:
            self._turn = (key, setpoint, now)
            self.net.send(self.ieee, {"occupied_heating_setpoint": ""}, "get")   # its word may have got lost
            return None
        if now - self._turn[2] < TURN_ANSWER:
            return None

        def set_it() -> str:
            with self._mode:
                if self._values().get("system_mode") != "auto":
                    return ""   # switched over meanwhile
                self._send({"occupied_heating_setpoint": temp / 10})
                self.memo.put(applied=key)
            return f"hat um {key[11:]} nicht selbst umgeschaltet – die App hat {_deg(temp / 10)} eingestellt"
        return Job(f"nach Plan {_deg(temp / 10)} ab {key[11:]}", set_it)

    # the plan on its way to the W600: Zigbee2MQTT makes a package of it, which the W600 fetches like a firmware
    def _transfer_due(self, memo: dict, now: float, st: dict) -> Job | None:
        """Only while the app runs the plan (Automatik, „heat“): nothing changes for the room meanwhile."""
        send, values = memo.get("send"), st["values"]
        week = own_week(memo["plan"], _tenths(values.get("anti_freeze_temperature")))[0]
        if week is None or self._holds(memo, values):
            if send is not None:
                self.memo.put(send=None)
            return None
        if not memo.get("auto") or values.get("system_mode") != "heat":
            return None
        if not isinstance(send, dict):
            if not isinstance(memo.get("own"), dict):   # sent before 0.5.24: „Senden“ brings it there
                return None
            send = {}   # it had the plan: paired anew, a new firmware or another frost protection
        if send.get("failed"):
            return None
        tries, sent = int(_number(send.get("tries")) or 0), _number(send.get("at"))
        if sent is not None and self._same_week(send, week):
            status, since = values.get("schedule_upload_status"), st["upload_since"] or 0.0
            if since >= sent and status == "success" and self._reported(values) == week["days"]:
                return Job("Heizplan ist auf dem Thermostat", lambda: self._arrived(week, values))
            if (since >= sent and status in ("success", "failed", "idle")) or now - sent > UPLOAD_MAX \
                    or (since < sent and now - sent > UPLOAD_START):
                return Job("Heizplan auf das Thermostat übertragen",
                           lambda: self._failed_to_send(tries, "es hat ihn nicht vollständig angenommen"))
            return None
        if sent is not None:   # the plan was changed meanwhile: the new one follows, once the old one is through
            tries = 0
            if now - sent < UPLOAD_START and (st["upload_since"] or 0.0) < sent:
                return None
        if now < (_number(send.get("next")) or 0.0) or now - (self.net.joined(self.ieee) or 0.0) < NEW_QUIET \
                or self._uploading(st, now):
            return None
        return Job("Heizplan auf das Thermostat übertragen", lambda: self._transfer(tries + 1), quiet=tries > 0)

    @staticmethod
    def _reported(values: dict) -> dict:
        """The weekly plan Zigbee2MQTT last had for it, as own_week writes it."""
        return {str(d): values.get(f"weekly_schedule_{name}") or "" for d, name in enumerate(DAY_KEYS, 1)}

    @staticmethod
    def _uploading(st: dict, now: float) -> bool:
        return st["values"].get("schedule_upload_status") in ("staged", "in_progress") \
            and now - (st["upload_since"] or 0.0) < UPLOAD_MAX

    def transferring(self) -> bool:
        """A plan is on its way to it: no firmware now – both come the same way."""
        st = self.net.thermostat(self.ieee)
        return bool(st) and self._uploading(st, time.time())

    def _transfer(self, tries: int) -> str:
        """Hand the plan over: the temperatures one by one, then all days in one message. Whether it arrived says
        schedule_upload_status – the next looks watch it (_transfer_due)."""
        memo = self.memo.get()
        week = own_week(memo["plan"], _tenths(self._values().get("anti_freeze_temperature")))[0]
        if week is None:
            return ""
        self.memo.put(own=None, send={"tries": tries})   # from here on what it has of an older plan no longer fits
        try:
            self._learn_presets()
            for name, temp in week["temps"].items():
                self._send({PRESETS[name]: temp / 10})
            sent = time.time()
            if self.net.send(self.ieee, {**{f"weekly_schedule_{name}": week["days"][str(d)]
                                            for d, name in enumerate(DAY_KEYS, 1)}, "save_schedule": "trigger"}) is None:
                raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
        except NoAnswer as exc:
            self._failed_to_send(tries, str(exc))
        self.memo.put(send={"tries": tries, "at": sent, **week})
        return "Heizplan wird auf das Thermostat übertragen"

    def _learn_presets(self) -> None:
        """Zigbee2MQTT writes one of the five temperatures only if it knows all of them: ask for them if it does not."""
        def known(values: dict) -> bool:
            return all(_number(values.get(name)) is not None for name in PRESETS.values())
        for _ in range(self.attempts):
            if known(self._values()):
                return
            seq = self.net.send(self.ieee, {PRESETS["home"]: ""}, "get")
            if seq is None:
                raise NoAnswer(self.net.problem() or "Keine Verbindung zu Zigbee2MQTT.")
            if self.net.wait(self.ieee, seq, known, self.answer) is not None:
                return
        raise NoAnswer(NOT_ANSWERED)

    def _failed_to_send(self, tries: int, why: str) -> None:
        if tries >= SEND_TRIES:
            self.memo.put(send={"failed": True})
            raise GaveUp(f"Heizplan ließ sich nicht auf das Thermostat übertragen ({why.rstrip('.')}) – die App schaltet "
                         "weiter nach Plan")
        self.memo.put(send={"tries": tries, "next": time.time() + RETRY_AFTER})
        raise NoAnswer(why)

    def _arrived(self, week: dict, values: dict) -> None:
        """The W600 has the plan. The next look switches it on (_plan_due)."""
        self.memo.put(own={**week, "frost": _tenths(values.get("anti_freeze_temperature")), "at": time.time()}, send=None)

    def _room_due(self, memo: dict, now: float, room_temp: float | None, values: dict) -> Job | None:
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

    # „Gleichmäßig“ (heizapp.korrektur.Even): a little more or less on its correction
    def _even_due(self, memo: dict, now: float, room_temp: float | None, st: dict) -> Job | None:
        """A look at how it regulates – and, if something else is to be on its correction now, that. Switched off: what the
        app has put there goes again."""
        values, corr = st["values"], _tenths(st["values"].get("local_temperature_calibration"))
        if not isinstance(memo.get("gleich"), dict) or corr is None or self._correcting or self._uploading(st, now):
            return None
        even = self.memo.get()["gleich"]   # as it is after a correction the page has just written
        plain = _number(even.get("corr"))
        if not even.get("on"):
            self._even = None
            if plain is None:
                return None
            if corr == plain or abs(corr - plain) > korrektur.NUDGE_MOST:   # back as it was – or somebody changed it
                self._note_even(corr=None)
                return None
            return Job("Korrektur wieder ohne Nachstellen", lambda: self._nudge_to(round(plain), round(plain), now), quiet=True)
        if plain is None or abs(corr - plain) > korrektur.NUDGE_MOST:   # just switched on – or somebody changed it
            plain = corr
            self._note_even(corr=corr)
            if self._even:
                self._even.written(now)   # what it shows has just jumped
        if self._even is None:
            self._even = korrektur.Even(even.get("auf"))
        e, nudge, shown = self._even, round(corr - plain), _tenths(values.get("local_temperature"))
        temp = round(room_temp * 10) if memo.get("room") and room_temp is not None \
            else None if shown is None else shown - nudge
        said = e.look(now, temp, _tenths(values.get("occupied_heating_setpoint")), self.opening(),
                      window=values.get("window_open") is True, off=values.get("system_mode") == "off",
                      boost=self._boost_left(memo) is not None)
        if e.changed:
            e.changed = False
            self._note_even(auf={str(k): x for k, x in e.learned.items()})
        self._even_said = said or self._even_said
        _, low, high, _ = WRITABLE["temp_corr"]
        wanted = max(low, min(high, round(plain) + e.towards(nudge, now)))
        if wanted == corr:
            self._even_said = None
            return None
        why, what = self._even_said, f"stellt um {_deg(abs(wanted - corr) / 10)} nach"
        return Job(f"{what} – {why}" if why else what, lambda: self._nudge_to(round(plain), wanted, now), quiet=not why)

    def _nudge_to(self, plain: int, wanted: int, now: float) -> str | None:
        """Its correction with a little on top of it (0.1 °C) – not if the page has given it another one meanwhile or
        switched this off. now: the look's time."""
        even = self.memo.get().get("gleich")
        if self._correcting or not isinstance(even, dict) or _number(even.get("corr")) != plain \
                or (wanted != plain and not even.get("on")):
            return ""
        self._send({"local_temperature_calibration": wanted / 10})
        self._even_said = None
        self._just_corrected(now)
        return None

    # a newer firmware: once a day
    def _firmware_due(self, memo: dict, now: float, values: dict) -> Job | None:
        due = _number(memo.get("fw_next")) or 0.0
        due = max(due if due - now <= FIRMWARE_EVERY else 0.0,   # further off than a day: the clock was wrong then
                  self._begun + FIRMWARE_FIRST, (self.net.joined(self.ieee) or 0.0) + FIRMWARE_FIRST)
        if now < due or self._plan_state(memo, values)[0] == "sending" or self.transferring() or self.net.updating():
            return None
        return Job("nach neuer Firmware gefragt", self._ask_firmware, quiet=True)

    def _ask_firmware(self) -> str:
        found, now = self.net.newer_firmware(self.ieee), time.time()
        if found is None:
            self.memo.put(fw_next=now + FIRMWARE_AGAIN)
            return "nach neuer Firmware gefragt – keine Antwort"
        self.memo.put(fw_asked=now, fw_next=now + FIRMWARE_EVERY)
        st = self.net.thermostat(self.ieee) or {}
        return "nach neuer Firmware gefragt – " + ("es gibt eine neue" if self._newer(st.get("values") or {}, st.get("device"))
                                                   else "es gibt keine neuere")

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
        """After a firmware update or a pairing: write back what keep_settings() remembered – the room sensor's value comes
        again with the next look (it is armed anew). If it had the app's plan, that is transferred anew: whether the W600
        still has it is not known, so the app runs it until then. Returns (what it reported differently, what was written)."""
        with self._keep_lock:
            kept = dict(self._kept or {})
        memo, values = self.memo.get(), self._values()
        if isinstance(memo.get("own"), dict) and memo.get("plan"):
            key, temp = self._point(memo, {**values, **kept})
            if kept.get("system_mode") == "auto":
                kept.update(system_mode="heat", occupied_heating_setpoint=temp / 10)
                self.memo.put(auto=True, applied=key)
            self.memo.put(own={**memo["own"], "at": 0.0})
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
        return []   # one that does not fit onto it is run by the app

    def write_plan(self, plan: int, days: dict[int, list[str]]) -> list[int]:
        """Keep a week (the AeroFlow's windows per day, see plans.to_device); returns the days that changed. In Automatik the
        next look sets the temperature of the new plan, then the app brings the plan onto the W600 (_transfer_due) – not if
        it has it already, or if just this one is on its way."""
        memo = self.memo.get()
        old, send = memo.get("plan") or {}, memo.get("send")
        new = {str(d): list(days.get(d, [])) for d in range(1, 8)}
        changed = [d for d in range(1, 8) if old.get(str(d)) != new[str(d)]]
        under_way = not changed and isinstance(send, dict) and not send.get("failed")
        self.memo.put(plan=new, applied=None, **({} if under_way else {"send": {"tries": 0}}))
        return changed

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
        """„werk“ – it regulates alone – or „gleich“ – the app helps (heizapp.korrektur.Even). Nothing goes out here: the
        app's next looks put something onto its correction, or take it away again."""
        if mode not in ("werk", "gleich"):
            raise ValueError(SELF)
        if mode == "gleich" or self.memo.get().get("gleich"):
            self._note_even(on=mode == "gleich")
