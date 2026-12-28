"""Tests for heizapp.w600: the Aqara W600 as a heater of the app, over Zigbee2MQTT (ab 0.5.9).

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py – nothing real is reached. The W600's answers follow its
definition in Zigbee2MQTT (lumi.ts, WT-A03E, read on 19.12. and 23.12.2026); how the real one behaves (how often a command
gets lost, how long „Ventil einmessen“ or the way of a plan onto it takes, whether it switches by its own plan) is to be
checked on the device.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_mqtt import DAYS, FakeBroker, FakeZ2M, W600_PRESETS, thermostat, w600 as w600_device, w600_state  # noqa: E402
from heizapp import trv, w600  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
IEEE = "0x54ef4410000aa600"     # made up, as all addresses here
SONOFF = "0x8c65a3fffe1d00bb"
NEW = "0x54ef4410000bb600"
SENSOR = "0x00158d0000c11a01"
ALLTAG = [{"start": "00:00", "end": "06:00", "temp": 17}, {"start": "06:00", "end": "22:00", "temp": 22},
           {"start": "22:00", "end": "23:59", "temp": 17}]
BUNT = [{"start": a, "end": b, "temp": t} for a, b, t in (   # six temperatures: too many for the W600 itself
    ("00:00", "06:00", 17), ("06:00", "08:00", 22), ("08:00", "11:00", 20), ("11:00", "14:00", 21), ("14:00", "17:00", 19),
    ("17:00", "22:00", 23), ("22:00", "23:59", 17))]
MONDAY = datetime(2026, 12, 21, 5, 59)
OWN_DAY = "06:00/home, 22:00/sleep"   # ALLTAG as the W600 holds it itself, home being 22 °C and sleep 17 °C


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


def week(day: list[dict]) -> dict:
    return {str(d): day for d in range(1, 8)}


def device_week(day: list[dict]) -> dict:
    """The same day every day in the AeroFlow's format, as write_plan keeps it."""
    return {str(d): [f"{w['start']},{w['end']},{round(w['temp'] * 10)}" for w in day] for d in range(1, 8)}


class WeekTest(unittest.TestCase):
    """The app's plan: which change holds now – and how the W600 can hold the plan itself."""

    def test_the_change_that_holds_now(self):
        plan = {str(d): ["06:00,22:00,220"] for d in range(1, 8)}
        self.assertEqual(w600.plan_point(plan, datetime(2026, 12, 21, 5, 59), 70), ("2026-12-20 22:00", 70))
        self.assertEqual(w600.plan_point(plan, datetime(2026, 12, 21, 6, 0), 70), ("2026-12-21 06:00", 220))
        self.assertEqual(w600.plan_point(plan, datetime(2026, 12, 21, 23, 0), None), ("2026-12-21 22:00", 50))
        self.assertEqual(w600.plan_point(plan, datetime(2026, 12, 22, 0, 0), 70), ("2026-12-21 22:00", 70))   # midnight is
        self.assertEqual(w600.plan_point({}, datetime(2026, 12, 24, 12, 0), 70), ("2026-12-21 00:00", 70))    # no change
        sunday = {"7": ["08:00,20:00,210"]}
        self.assertEqual(w600.plan_point(sunday, datetime(2026, 12, 27, 9, 0), 70), ("2026-12-27 08:00", 210))
        self.assertEqual(w600.plan_point(sunday, datetime(2026, 12, 27, 7, 59), 70), ("2026-12-20 20:00", 70))   # a week ago
        self.assertEqual(w600.plan_point(sunday, datetime(2026, 12, 26, 9, 0), 70), ("2026-12-20 20:00", 70))

    def test_the_plan_as_the_w600_holds_it(self):
        own, why = w600.own_week(device_week(ALLTAG), 70)
        self.assertEqual((own, why), ({"days": {str(d): OWN_DAY for d in range(1, 8)}, "temps": {"home": 220, "sleep": 170}},
                                      None))
        weekend = {**{str(d): ["06:00,22:00,220"] for d in range(1, 6)}, "6": ["08:00,23:59,213"], "7": ["00:00,20:00,213"]}
        own, _ = w600.own_week(weekend, 70)   # gaps are frost protection, 21,3 °C goes as 21,5 °C, midnight as it comes
        self.assertEqual(own["temps"], {"home": 220, "wind_down": 215, "sleep": 70})
        self.assertEqual([own["days"][d] for d in "567"], ["06:00/home, 22:00/sleep", "08:00/wind_down", "20:00/sleep"])
        always = {str(d): ["00:00,23:59,200"] for d in range(1, 8)}   # never a change: one entry in the week
        self.assertEqual(w600.own_week(always, 70)[0], {"days": {"1": "00:00/home", **{str(d): "" for d in range(2, 8)}},
                                                        "temps": {"home": 200}})
        five = device_week([w for w in BUNT if w["temp"] != 23] + [{"start": "17:00", "end": "22:00", "temp": 22}])
        self.assertEqual(w600.own_week(five, 70)[0]["temps"],
                         {"home": 220, "wind_down": 210, "away": 200, "sleep": 190, "vacation": 170})

    def test_what_does_not_fit_onto_the_w600(self):
        self.assertEqual(w600.own_week(device_week(BUNT), 70), (None, "mehr als 5 verschiedene Temperaturen"))
        eight = {"1": [f"{h:02d}:00,{h + 1:02d}:00,210" for h in range(6, 22, 4)]}
        self.assertEqual(w600.own_week(eight, 70), (None, "mehr als 7 Wechsel an einem Tag"))
        short = {"1": ["06:00,06:10,210"]}
        self.assertEqual(w600.own_week(short, 70), (None, "zwei Wechsel mit weniger als 15 Minuten Abstand"))
        self.assertIsNone(w600.own_week({"1": ["23:50,23:59,210"], "2": ["00:00,00:05,210"]}, 70)[1])   # 15 min over midnight

    def test_the_number_of_a_firmware(self):
        """As in Zigbee2MQTT's list: 0.0.0_2848 has the version 7216 there (read on 23.12.2026)."""
        self.assertEqual([w600.file_version(x) for x in ("0.0.0_2848", "0.0.0_3452", "1.1.3", "0.0.0_27", None)],
                         [7216, 8756, None, None, None])

    def test_in_words(self):
        self.assertEqual(w600.describe({"system_mode": "heat", "occupied_heating_setpoint": 21,
                                        "local_temperature_calibration": 0.3, "anti_freeze_temperature": 7,
                                        "child_lock": "UNLOCK", "window_detection": "ON"}),
                         "fest auf 21 °C, Korrektur +0,3 °C, Frostschutz 7 °C, Kindersicherung aus, Fenster-Erkennung an")
        self.assertEqual(w600.describe({"system_mode": "off", "occupied_heating_setpoint": 21}), "aus")
        self.assertEqual(w600.describe({"system_mode": "auto"}), "eigener Wochenplan")


class Base(unittest.TestCase):
    """Service, ZigbeeNet and a simulated Zigbee2MQTT with a paired W600; the app's clock stands on a Monday 05:59."""

    devices = (IEEE,)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.start([w600_device(i) if i in (IEEE, NEW) else thermostat(i) for i in self.devices])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in self.devices))
        self.clock = MONDAY
        for patcher in (mock.patch.multiple(w600.Thermostat, answer=0.5),
                        mock.patch.multiple(trv.Thermostat, answer=2.0, plan_answer=3.0),
                        mock.patch.object(FakeZ2M, "clock", staticmethod(lambda: self.clock))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("")
        self.service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service.now = lambda: self.clock
        self.service.attach_zigbee(self.net)
        self.service.poll_all(full=True)

    def heater(self, ident=IEEE) -> dict:
        return next(h for h in self.service.state()["heaters"] if h["id"] == ident)

    def sets(self, ieee=IEEE) -> list[dict]:
        return [body for i, kind, body in self.z2m.commands if i == ieee and kind == "set"]

    def gets(self, ieee=IEEE) -> list[dict]:
        return [body for i, kind, body in self.z2m.commands if i == ieee and kind == "get"]

    def room(self, *ids) -> str:
        return self.service.create_room({"name": "Bad", "heaters": list(ids or [IEEE])})["id"]

    def planned(self, day: list[dict] = ALLTAG, *ids) -> str:
        """A room with a plan that is the same every day – not sent yet."""
        plan = self.service.create_plan({"name": "Alltag", "days": week(day)})["id"]
        room = self.room(*ids)
        self.service.update_room(room, {"plan": plan})
        return room

    def results(self, answer) -> list[tuple]:
        return [(r["name"], r["ok"], r["message"]) for r in answer["results"]]

    def memo(self) -> dict:
        return json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["w600"]

    def look(self, now: float | None = None) -> None:
        """One look of the poller at the W600s – and wait until what it had to write is done."""
        self.service._w600_tick(time.time() if now is None else now)
        e = self.service._entry(IEEE)
        until(lambda: not e.device._busy)
        time.sleep(0.1)   # what went out without waiting (a question) has arrived at Zigbee2MQTT

    def sensor_in(self, room: str, temp: float) -> dict:
        """A Zigbee room sensor in the room that measures temp now (what poll_sensors would have taken)."""
        with self.service.store.edit() as d:
            d["sensors"][SENSOR] = {"name": "Fühler", "room": room, "zigbee": True}
        reading = {"temp": temp, "humidity": 50.0, "at": self.clock.isoformat(timespec="seconds")}
        self.service._sensor_live[SENSOR] = reading
        return reading


class W600Test(Base):
    def test_a_paired_w600_is_a_heater(self):
        h = self.heater()
        self.assertEqual({k: h[k] for k in ("kind", "name", "online", "writable", "room_temp", "setpoint", "mode",
                                            "heating", "window_open", "antifrost", "temp_corr", "plan_slot", "battery",
                                            "battery_low", "signal", "faults", "update", "ota", "regulation", "paired",
                                            "host", "hostname", "firmware", "serial", "error", "valve", "w600")},
                         {"kind": "zigbee", "name": "Thermostat A600", "online": True, "writable": True,
                          "room_temp": 20.5, "setpoint": 21.0, "mode": "manual", "heating": False,
                          "window_open": False, "antifrost": 5.0, "temp_corr": 0.0, "plan_slot": None, "battery": 100,
                          "battery_low": False, "signal": 116, "faults": [], "update": False, "ota": None,
                          "regulation": {"mode": "werk"}, "paired": True, "host": "Zigbee",
                          "hostname": "Aqara W600 (WT-A03E)",
                          "firmware": "0.0.0_0027", "serial": IEEE, "error": None, "valve": None,
                          "w600": {"position_at": None, "room": False, "external": False, "calibrated": None,
                                   "own_plan": False, "own_plan_ends": False, "plan_state": None, "plan_why": None,
                                   "plan_runs": False, "internal_temp": 20.5, "fw_asked": None, "room_temp": None}})
        self.assertEqual(self.conf.read_text(), "")   # thermostats never go into heizungen.conf
        self.assertEqual(self.z2m.commands, [])        # looking costs the W600 nothing
        self.assertNotIn(IEEE, self.service.store.data["heaters"])   # nothing kept of it yet

    def test_a_lost_command_goes_out_again(self):
        self.z2m.lost[IEEE] = 2   # it sleeps: the first two get lost on the way
        with self.assertLogs("heizapp", "INFO") as said:
            answer = self.service.set_setpoint("heater", IEEE, 22.5)
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "Solltemperatur 22,5 °C")])
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 22.5}] * 3)
        self.assertIn(f"Zigbee: W600 {IEEE} hat occupied_heating_setpoint nicht bestätigt – 3. Versuch",
                      "\n".join(said.output))
        self.z2m.lost[IEEE] = 3   # three times lost: the page says so
        answer = self.service.set_setpoint("heater", IEEE, 19)
        self.assertEqual(self.results(answer), [("Thermostat A600", False, w600.NOT_ANSWERED)])
        self.assertEqual((self.heater()["setpoint"], len(self.sets())), (22.5, 6))
        self.service.set_setpoint("heater", IEEE, 22.5)   # it has that already: nothing goes out
        self.assertEqual(len(self.sets()), 6)
        self.assertEqual(self.z2m.refused, [])

    def test_off_and_on_again(self):
        room = self.room()
        self.service.set_setpoint("room", room, 21.5)
        self.assertTrue(self.service.set_mode("room", room, "off")["results"][0]["ok"])
        self.assertEqual((self.sets()[-1], self.heater()["mode"]), ({"system_mode": "off"}, "off"))
        answer = self.service.set_mode("room", room, "on")
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "Eingeschaltet – 21,5 °C")])
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 21.5}, {"system_mode": "off"},
                                       {"system_mode": "heat"}])   # it kept its temperature while off
        self.assertEqual((self.heater()["mode"], self.heater()["setpoint"]), ("manual", 21.5))

    def test_the_app_runs_a_plan_that_does_not_fit(self):
        """Six temperatures: the W600 has only five for its own plan."""
        room = self.room()
        answer = self.service.set_mode("room", room, "auto")   # no plan from the app yet
        self.assertEqual(self.results(answer), [("Thermostat A600", False, w600.NO_PLAN)])
        plan = self.service.create_plan({"name": "Bunt", "days": week(BUNT)})["id"]
        self.service.update_room(room, {"plan": plan})
        why = " – die App schaltet nach ihm, auf das Thermostat passt er nicht (mehr als 5 verschiedene Temperaturen)"
        self.assertEqual(self.results(self.service.send_plan(room)), [("Thermostat A600", True,
                                                  "übernommen (7 Tag(e) geändert), auf Automatik gestellt" + why)])
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 17}])   # 05:59: since yesterday 22:00 17 °C
        self.assertEqual(self.results(self.service.send_plan(room)), [("Thermostat A600", True, "war bereits aktuell" + why)])
        answer = self.service.set_mode("room", room, "auto")
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "Automatik (Heizplan)")])
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 17}])   # it has 17 °C already: nothing new
        h = self.heater()
        self.assertEqual((h["mode"], h["setpoint"], h["w600"]["plan_state"], h["w600"]["plan_why"], h["w600"]["plan_runs"]),
                         ("auto", 17.0, "app", "mehr als 5 verschiedene Temperaturen", False))
        self.look()   # nothing new
        self.assertEqual(len(self.sets()), 1)
        self.clock = MONDAY.replace(hour=6, minute=0)
        with self.assertLogs("heizapp", "INFO") as said:
            self.look()
        self.assertEqual(self.sets()[-1], {"occupied_heating_setpoint": 22})
        self.assertIn("Thermostat Thermostat A600 (0x54ef4410000aa600): nach Plan 22 °C ab 06:00", "\n".join(said.output))
        self.service.set_setpoint("heater", IEEE, 20.5)   # by hand: until the plan's next change
        self.clock = MONDAY.replace(hour=7, minute=59)
        self.look()
        self.assertEqual((self.sets()[-1], self.heater()["mode"]), ({"occupied_heating_setpoint": 20.5}, "auto"))
        self.clock = MONDAY.replace(hour=22)
        self.look()
        self.assertEqual(self.sets()[-1], {"occupied_heating_setpoint": 17})
        self.assertEqual(self.memo()["applied"], "2026-12-21 22:00")
        self.service.set_setpoint("heater", IEEE, 19)   # by hand in the evening: midnight is no change of the plan
        self.clock = datetime(2026, 12, 22, 0, 0)
        self.look()
        self.assertEqual(self.heater()["setpoint"], 19.0)
        self.service.set_mode("heater", IEEE, "manual")   # Manuell: the plan's changes no longer go out
        self.clock = datetime(2026, 12, 22, 6, 0)
        self.look()
        self.assertEqual((len(self.sets()), self.heater()["mode"]), (5, "manual"))
        self.assertEqual(self.z2m.held, {})   # it never got one

    def test_a_plan_point_that_does_not_go_through_is_tried_again(self):
        self.service.send_plan(self.planned(BUNT))
        self.clock = MONDAY.replace(hour=6)
        self.z2m.lost[IEEE] = 3
        now = time.time()
        with self.assertLogs("heizapp", "WARNING") as said:
            self.look(now)
        self.assertEqual(said.output, [f"WARNING:heizapp.service:Thermostat Thermostat A600 ({IEEE}): nach Plan 22 °C ab "
                                       f"06:00 – nicht übernommen ({w600.NOT_ANSWERED}), nächster Versuch in 2 Minuten"])
        self.assertTrue(self.service._entry(IEEE).device.failed)
        self.look(now + 60)   # not yet again
        self.assertEqual(len(self.sets()), 4)
        self.look(now + 3 * 60)
        self.assertEqual((len(self.sets()), self.heater()["setpoint"]), (5, 22.0))

    def test_a_boost_and_back(self):
        self.service.set_setpoint("heater", IEEE, 21.5)
        answer = self.service.set_mode("heater", IEEE, "boost", 30)
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "Boost")])
        self.assertEqual(self.sets()[-1], {"occupied_heating_setpoint": 30})
        h = self.heater()
        self.assertEqual(h["mode"], "boost")
        self.assertIn(h["boost_remaining"], ("30:00", "29:59", "29:58"))
        self.look(time.time() + 31 * 60)   # the 30 minutes are over
        self.assertEqual(self.sets()[-1], {"occupied_heating_setpoint": 21.5})
        self.assertEqual((self.heater()["mode"], self.heater()["boost_remaining"]), ("manual", None))
        self.service.set_mode("heater", IEEE, "off")   # a boost from off …
        self.service.set_mode("heater", IEEE, "boost", 10)
        self.assertEqual(self.sets()[-1], {"system_mode": "heat", "occupied_heating_setpoint": 30})
        self.service.set_mode("heater", IEEE, "boost_off")   # … ends off
        self.assertEqual((self.sets()[-1], self.heater()["mode"]), ({"system_mode": "off"}, "off"))
        self.assertNotIn("boost", self.memo())
        for _ in range(2):   # „Ein“ brings back its temperature, not the boost's 30 °C – also after „Aus“ during a boost
            answer = self.service.set_mode("heater", IEEE, "on")
            self.assertEqual(self.results(answer), [("Thermostat A600", True, "Eingeschaltet – 21,5 °C")])
            self.service.set_mode("heater", IEEE, "boost", 10)
            self.service.set_mode("heater", IEEE, "off")

    def test_the_valve_opening_is_asked_for(self):
        e = self.service._entry(IEEE)
        self.z2m.valves[IEEE] = 42.4
        start = time.time()
        self.look(start)
        self.assertEqual(self.gets(), [{"position": ""}])
        until(lambda: e.device.opening() == 42)
        self.service.refresh(e)
        h = self.heater()
        self.assertEqual((h["valve"], h["heating"]), (42, True))   # Zigbee2MQTT: heats while the valve is open
        self.assertIsNotNone(h["w600"]["position_at"])
        self.z2m.valves[IEEE] = 0
        self.look(start + 60)   # asked every 5 minutes
        self.assertEqual(len(self.gets()), 1)
        self.look(start + 5 * 60)
        self.assertEqual(len(self.gets()), 2)
        until(lambda: e.device.opening() == 0)
        e.device._position_at -= 16 * 60   # 16 minutes without an answer: it no longer counts
        self.assertIsNone(e.device.opening())
        self.assertIsNone(self.heater()["valve"])

    def test_a_new_position_said_unasked_counts(self):
        """Seen at a real W600: after a new temperature it says a new opening by itself."""
        e = self.service._entry(IEEE)
        self.z2m.valves[IEEE] = 32
        self.look(time.time())
        until(lambda: e.device.opening() == 32)
        long_ago = e.device._position_at = time.time() - 14 * 60
        self.z2m.report(IEEE, local_temperature=21.0)   # Zigbee2MQTT repeats 32 with another word: as old as before
        until(lambda: self.net.thermostat(IEEE)["values"].get("local_temperature") == 21.0)
        self.assertEqual((e.device.opening(), e.device._position_at), (32, long_ago))
        self.z2m.report(IEEE, position=34.8)
        until(lambda: e.device.opening() == 35)
        self.assertLess(time.time() - e.device._position_at, 5)

    def test_an_old_position_does_not_count(self):
        e = self.service._entry(IEEE)
        self.z2m.asleep.add(IEEE)
        self.look(time.time() - 120)   # asked two minutes ago – no answer
        self.z2m.asleep.discard(IEEE)
        self.z2m.report(IEEE, position=55.0)   # Zigbee2MQTT repeats a position from long ago with another word
        until(lambda: self.net.thermostat(IEEE)["values"].get("position") == 55.0)
        self.assertIsNone(e.device.opening())

    def test_the_verlauf_gets_the_measured_opening(self):
        e = self.service._entry(IEEE)
        self.z2m.valves[IEEE] = 30
        self.look()
        until(lambda: e.device.opening() == 30)
        with mock.patch.object(self.service, "clock_trusted", return_value=True), \
                mock.patch.object(self.service.history, "sample") as sample:
            self.service._record()
        devices = sample.call_args[0][1]
        self.assertEqual(next(d for d in devices if d["id"] == IEEE)["valve"], 30)

    def test_by_the_room_sensor(self):
        room = self.room()
        with self.assertRaises(ActionError) as ctx:   # no room sensor in its room
            self.service.set_temp_source(IEEE, {"room": True})
        self.assertEqual(ctx.exception.status, 409)
        reading = self.sensor_in(room, 21.34)
        answer = self.service.set_temp_source(IEEE, {"room": True})
        self.assertEqual(answer["message"], "Thermostat A600 regelt gleich nach dem Raumfühler.")
        self.assertEqual(self.heater()["w600"]["room_temp"], 21.34)
        start = time.time()
        with self.assertLogs("heizapp", "INFO") as said:
            self.look(start)
        self.assertEqual(self.sets(), [{"sensor": "external", "external_temperature_input": 21.3}])
        self.assertIn("regelt jetzt nach dem Raumfühler (21,3 °C)", "\n".join(said.output))
        h = self.heater()
        self.assertEqual((h["room_temp"], h["w600"]["room"], h["w600"]["external"], h["w600"]["internal_temp"]),
                         (21.3, True, True, 20.5))
        self.look(start + 60)
        self.assertEqual(len(self.sets()), 1)
        reading["temp"] = 21.1   # 0,2 °C less: after 5 minutes, not before
        self.look(start + 4 * 60)
        self.assertEqual(len(self.sets()), 1)
        self.look(start + 5 * 60)
        self.assertEqual(self.sets()[-1], {"external_temperature_input": 21.1})
        self.look(start + 5 * 60 + 14 * 60)   # unchanged: every 15 minutes
        self.assertEqual(len(self.sets()), 2)
        self.look(start + 5 * 60 + 15 * 60)
        self.assertEqual(self.sets()[-1], {"external_temperature_input": 21.1})
        self.service.set_temp_source(IEEE, {"room": False})
        self.look(start + 3600)
        self.assertEqual(self.sets()[-1], {"sensor": "internal"})
        self.assertEqual((self.heater()["room_temp"], self.heater()["w600"]["external"]), (20.5, False))
        self.assertNotIn("room", self.memo())
        self.assertEqual(self.z2m.refused, [])

    def test_a_stale_room_sensor_sends_nothing_and_the_w600_says_so(self):
        room = self.room()
        reading = self.sensor_in(room, 21.0)
        self.service.set_temp_source(IEEE, {"room": True})
        start = time.time()
        self.look(start)
        reading["at"] = MONDAY.replace(hour=5, minute=40).isoformat(timespec="seconds")   # 19 minutes old
        self.look(start + 15 * 60)
        self.assertEqual(len(self.sets()), 1)
        self.assertEqual(self.heater()["faults"], [])
        self.z2m.w600_fallback(IEEE)   # 75 minutes without a value: it takes its own sensor again
        until(lambda: self.net.thermostat(IEEE)["values"]["external_temperature_problem"] is True)
        h = self.heater()
        self.assertEqual(h["faults"], ["Wert vom Raumfühler kam nicht an – regelt nach dem eigenen Fühler"])
        self.assertEqual(h["w600"]["internal_temp"], 20.5)

    def test_what_its_own_sensor_measures(self):
        """The real one says 0 °C in local_temperature_internal while it regulates by its own sensor (23.12.2026)."""
        self.assertEqual(self.net.thermostat(IEEE)["values"]["local_temperature_internal"], 0)
        self.assertEqual(self.heater()["w600"]["internal_temp"], 20.5)
        for values, own in (({"sensor": "external", "local_temperature_internal": 19.8}, 19.8),
                            ({"sensor": "external", "local_temperature_internal": 0}, None),   # then the page says nothing
                            ({"sensor": "external", "external_temperature_problem": True}, 21.3), ({}, 21.3)):
            self.assertEqual(w600.Thermostat._own_temp({"local_temperature": 21.3, **values}), own, values)

    def test_how_it_regulates_is_its_own(self):
        for mode in ("sanft", "stufen"):   # its valve cannot be set
            with self.assertRaises(ActionError) as ctx:
                self.service.set_regulation(IEEE, {"mode": mode})
            self.assertEqual((str(ctx.exception), ctx.exception.status), (w600.SELF, 409))
        with self.assertRaises(ActionError) as ctx:
            self.service.set_regulation(IEEE, {"mode": "schnell"})
        self.assertEqual(ctx.exception.status, 400)
        self.service.set_regulation(IEEE, {"mode": "werk"})   # so it is already: nothing to keep in mind
        self.assertNotIn(IEEE, self.service.store.data["heaters"])
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # the app helps it a little: tests/test_korrektur.py
        self.assertEqual(self.heater()["regulation"], {"mode": "gleich", "nudge": 0.0, "phase": None})
        self.assertEqual(self.sets(), [])

    def test_calibrating_the_valve(self):
        answer = self.service.calibrate_valve(IEEE)
        self.assertIn("misst sein Ventil ein", answer["message"])
        until(lambda: self.z2m.calibrating.get(IEEE))
        self.assertEqual(self.sets(), [{"calibrate": "start"}])
        start = time.time()
        self.look(start)   # the app asks along how far it is
        self.assertEqual(self.gets(), [{"position": "", "calibrated": ""}])
        until(lambda: self.heater()["w600"]["calibrated"] == "in_progress")
        time.sleep(0.3)
        self.look(start + 5 * 60)
        until(lambda: self.heater()["w600"]["calibrated"] == "ready")
        self.look(start + 20 * 60)   # after 10 minutes only the position
        self.assertEqual(self.gets()[-1], {"position": ""})

    def test_faults_and_temperature_correction(self):
        self.z2m.report(IEEE, valve_alarm=True, battery=15)
        until(lambda: self.net.thermostat(IEEE)["values"]["valve_alarm"] is True)
        h = self.heater()
        self.assertEqual((h["faults"], h["battery_low"]), (["Ventil meldet eine Störung beim Regeln"], True))
        answer = self.service.calibrate(IEEE, {"correction": 0.3})   # in steps of 0.1 °C …
        self.assertEqual(answer["new"], 0.3)
        self.assertEqual(self.sets()[-1], {"local_temperature_calibration": 0.3})
        with self.assertRaises(ActionError):   # … up to ±5 °C
            self.service.calibrate(IEEE, {"correction": 5.5})

    def test_settings_come_back_after_a_firmware_update(self):
        self.service.calibrate(IEEE, {"correction": 0.3})
        self.z2m.report(IEEE, anti_freeze_temperature=7,
                        update={"state": "available", "installed_version": 27, "latest_version": 28})
        until(lambda: self.net.thermostat(IEEE)["values"]["update"]["state"] == "available")
        before = len(self.sets())
        with mock.patch("heizapp.service.RESTORE_SETTLE", 0):
            self.assertIn("10 bis 100 Minuten", self.service.update_firmware(IEEE)["message"])
            until(lambda: (self.heater()["ota"] or {}).get("state") == "done", seconds=10)
            until(lambda: self.net.thermostat(IEEE)["values"]["local_temperature_calibration"] == 0)   # forgotten
            self.service._w600_tick()   # no look while its settings are to come back
            self.service.poll_all()
            h = until(lambda: (h := self.heater())["restore"]["state"] == "done" and h)
        self.assertEqual((h["temp_corr"], h["antifrost"]), (0.3, 7.0))
        self.assertEqual(h["restore"]["text"], "fest auf 21 °C, Korrektur +0,3 °C, Frostschutz 7 °C, "
                                               "Kindersicherung aus, Fenster-Erkennung an")
        self.assertEqual(self.sets()[before:], [{"local_temperature_calibration": 0.3, "anti_freeze_temperature": 7,
                                                 "child_lock": "UNLOCK", "window_detection": "ON"},
                                                {"system_mode": "heat", "occupied_heating_setpoint": 21}])
        self.assertEqual(self.gets(), [])

    def test_what_the_app_keeps_stays_after_a_restart(self):
        self.service.send_plan(self.planned())
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)   # the app restarts …
        again.attach_zigbee(ZigbeeNet(None))                                               # … Zigbee is not there yet
        again.poll_all()
        h = next(h for h in again.state()["heaters"] if h["id"] == IEEE)
        self.assertEqual((h["hostname"], h["online"], h["paired"], h["w600"]["plan_state"]),
                         ("Aqara W600", False, False, "waiting"))
        self.assertEqual(self.memo()["auto"], True)


class OwnDeviceBase(Base):
    """The steps of a plan's way onto the W600."""

    PAST = [{"occupied_heating_setpoint": 17}, {"preset_home_temperature": 22}, {"preset_sleep_temperature": 17}]
    WEEK = {**{f"weekly_schedule_{day}": OWN_DAY for day in DAYS}, "save_schedule": "trigger"}

    def at(self, hour: int, minute: int = 0) -> None:
        """The clock on that Monday."""
        self.clock = MONDAY.replace(hour=hour, minute=minute)

    def heater(self, ident=IEEE) -> dict:
        self.service.refresh(self.service._entry(ident))   # as the poller does right before its look
        return super().heater(ident)

    def said(self, action, level="INFO") -> str:
        with self.assertLogs("heizapp", level) as said:
            action()
        return "\n".join(said.output)

    def values(self) -> dict:
        return self.net.thermostat(IEEE)["values"]

    def status(self, word: str) -> None:
        until(lambda: self.values()["schedule_upload_status"] == word)

    def own(self) -> dict:
        return self.heater()["w600"]

    def on_device(self, day: list[dict] = ALLTAG) -> str:
        """A room whose W600 has got its plan and runs it by itself; all commands so far are forgotten."""
        room = self.planned(day)
        self.service.send_plan(room)
        self.look()
        self.status("success")
        for _ in range(3):   # it has it – its own plan on – what is set by hand holds until the next change
            self.look()
        self.assertEqual((self.own()["plan_state"], self.own()["plan_runs"]), ("device", True))
        self.assertEqual(self.z2m.refused, [])
        del self.z2m.commands[:]
        return room

    def turns(self, hour: int, minute: int = 0) -> None:
        """The W600 reaches this time and does what its own plan says."""
        self.at(hour, minute)
        self.z2m.w600_turns(IEEE, self.clock)
        time.sleep(0.1)


class TransferTest(OwnDeviceBase):
    @mock.patch.object(Service, "clock_trusted", return_value=True)   # the Verlauf writes its steps
    def test_the_plan_comes_onto_the_w600(self, _):
        room = self.planned()
        answer = self.service.send_plan(room)
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "übernommen (7 Tag(e) geändert), auf Automatik "
                                                 "gestellt – kommt in den nächsten Minuten auf das Thermostat selbst")])
        self.assertEqual((self.sets(), self.own()["plan_state"]), (self.PAST[:1], "sending"))   # the room follows it at once
        said = self.said(self.look)
        self.assertIn("Heizplan wird auf das Thermostat übertragen", said)
        self.assertEqual(self.sets(), [*self.PAST, self.WEEK])   # each temperature in a message of its own
        self.status("success")
        self.assertEqual(self.z2m.held[IEEE], {day: OWN_DAY for day in DAYS})
        self.assertEqual((self.values()["preset_home_temperature"], self.values()["preset_sleep_temperature"]), (22, 17))
        self.assertIn("Heizplan ist auf dem Thermostat", self.said(self.look))
        self.assertIn("schaltet ab jetzt selbst nach Plan", self.said(self.look))
        self.assertEqual(self.sets()[4:], [{"system_mode": "auto"}])   # it has the plan's 17 °C already
        self.look()
        self.assertEqual(self.sets()[5:], [{"temperature_setpoint_hold_duration": 0}])
        self.look()
        self.assertEqual(len(self.sets()), 6)   # that was all
        h = self.heater()
        self.assertEqual((h["mode"], h["setpoint"], h["w600"]["plan_state"], h["w600"]["plan_runs"], h["w600"]["own_plan"]),
                         ("auto", 17.0, "device", True, False))
        self.assertEqual(self.z2m.refused, [])
        self.assertEqual(self.results(self.service.send_plan(room)), [("Thermostat A600", True, "war bereits aktuell")])
        self.look()
        self.assertEqual(len(self.sets()), 6)   # it has just this one
        steps = [x["text"] for x in self.service.history.steps(datetime.now().date(), IEEE) if x["art"] == "app"]
        self.assertEqual(steps[1:4], ["Heizplan wird auf das Thermostat übertragen", "Heizplan ist auf dem Thermostat",
                                      "Schaltet ab jetzt selbst nach Plan"])

    def test_it_switches_by_itself(self):
        self.on_device()
        self.turns(6, 0)
        self.assertIn("hat selbst umgeschaltet: 22 °C (Plan ab 06:00)", self.said(self.look))
        self.assertEqual((self.memo()["applied"], self.heater()["setpoint"]), ("2026-12-21 06:00", 22.0))
        self.service.set_setpoint("heater", IEEE, 20)   # by hand: until the plan's next change
        self.assertIs(self.values()["override_active"], True)
        self.at(12)
        self.look()
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 20}])   # the app leaves it
        self.turns(22, 0)
        self.look()
        self.assertEqual((self.sets()[1:], self.heater()["setpoint"], self.heater()["mode"]), ([], 17.0, "auto"))
        self.assertEqual([g for g in self.gets() if g != {"position": ""}], [])   # and asks nothing

    def test_it_did_not_switch(self):
        """Users report that a W600 sometimes misses its plan (Aqara's forum, March 2026)."""
        self.on_device()
        now = time.time()
        self.at(6)
        self.look(now)
        self.at(6, 2)
        self.look(now + 120)
        self.assertEqual((self.sets(), [g for g in self.gets() if g != {"position": ""}]), ([], []))   # it may be late
        self.at(6, 3)
        self.look(now + 180)
        self.assertEqual(self.gets()[-1], {"occupied_heating_setpoint": ""})   # its word may have got lost: the app asks
        self.look(now + 230)
        self.assertEqual(self.sets(), [])
        said = self.said(lambda: self.look(now + 241))
        self.assertIn("hat um 06:00 nicht selbst umgeschaltet – die App hat 22 °C eingestellt", said)
        self.assertEqual((self.sets(), self.memo()["applied"]), ([{"occupied_heating_setpoint": 22}], "2026-12-21 06:00"))
        self.look(now + 300)
        self.assertEqual((len(self.sets()), self.heater()["mode"]), (1, "auto"))

    def test_it_had_switched_but_its_word_got_lost(self):
        self.on_device()
        now = time.time()
        self.at(6, 3)
        with self.z2m.lock:   # Zigbee2MQTT did not hear it
            self.z2m.states[IEEE].update(occupied_heating_setpoint=22, preset="home")
        self.look(now)
        until(lambda: self.values()["occupied_heating_setpoint"] == 22)   # the answer to the app's question
        self.assertIn("hat selbst umgeschaltet: 22 °C", self.said(lambda: self.look(now + 10)))
        self.assertEqual(self.sets(), [])

    def test_a_hand_right_after_the_change(self):
        self.on_device()
        now = time.time()
        self.at(6)
        self.look(now)                                             # it has not switched yet …
        self.z2m.report(IEEE, occupied_heating_setpoint=19.5, override_active=True)   # … when someone turns its wheel
        until(lambda: self.values()["occupied_heating_setpoint"] == 19.5)
        self.assertIn("von Hand verstellt", self.said(lambda: self.look(now + 10)))
        self.at(6, 10)
        self.look(now + 600)
        self.assertEqual((self.sets(), self.heater()["setpoint"]), ([], 19.5))

    def restarted(self) -> None:
        """The app starts again, hours after a change of the plan."""
        e = self.service._entry(IEEE)
        fresh = w600.Thermostat(IEEE, self.net, e.device.memo, e.device.clock)
        e.device = fresh

    def test_the_app_was_away_when_the_plan_changed(self):
        self.on_device()
        self.at(12)
        self.z2m.report(IEEE, occupied_heating_setpoint=20.5, override_active=True)   # by hand at some time since
        until(lambda: self.values()["occupied_heating_setpoint"] == 20.5)
        self.restarted()
        self.assertIn("von Hand verstellt", self.said(self.look))
        self.assertEqual(self.sets(), [])
        self.at(23)                       # the next time it simply missed the change
        self.z2m.report(IEEE, override_active=False)
        until(lambda: self.values()["override_active"] is False)
        self.restarted()
        now = time.time()
        self.look(now)
        self.look(now + 61)
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 17}])

    def test_manuell_and_automatik_again(self):
        room = self.on_device()
        self.service.set_mode("room", room, "manual")
        self.assertEqual(self.sets(), [{"system_mode": "heat"}])
        h = self.heater()
        self.assertEqual((h["mode"], h["w600"]["plan_state"], h["w600"]["plan_runs"]), ("manual", "device", False))
        self.turns(6, 0)   # its plan is off
        self.look()
        self.assertEqual((len(self.sets()), self.heater()["setpoint"]), (1, 17.0))
        self.service.set_mode("room", room, "auto")   # the plan's temperature first, then its own plan – no new transfer
        self.assertEqual(self.sets()[1:], [{"occupied_heating_setpoint": 22}, {"system_mode": "auto"}])
        self.look()
        self.assertEqual(len(self.sets()), 3)

    def test_off_and_on_at_the_device(self):
        """Zigbee2MQTT switches its plan off with it: on again it would only hold a temperature."""
        self.on_device()
        off = {"system_mode": "off", "schedule": "OFF", "override_active": False}
        self.z2m.report(IEEE, **off)
        until(lambda: self.values()["system_mode"] == "off")
        self.look()
        self.assertEqual((self.sets(), self.heater()["mode"]), ([], "off"))   # off is off
        for count in (1, 2, 2):   # it does not keep its plan on: after three times the app runs it until the next change
            self.z2m.report(IEEE, system_mode="heat", schedule="OFF")
            until(lambda: self.values()["system_mode"] == "heat")
            self.look()
            self.assertEqual(self.sets(), [{"system_mode": "auto"}] * count)
        self.assertEqual((self.heater()["mode"], self.own()["plan_state"], self.own()["plan_runs"]), ("auto", "device", False))
        self.at(6)
        self.look()
        self.assertEqual(self.sets()[2:], [{"occupied_heating_setpoint": 22}, {"system_mode": "auto"}])

    def test_a_boost_ends_even_without_the_app(self):
        self.on_device()
        self.service.set_mode("heater", IEEE, "boost", 30)
        self.assertEqual(self.sets(), [{"temperature_setpoint_hold_duration": 30}, {"occupied_heating_setpoint": 30}])
        self.assertEqual((self.heater()["mode"], self.values()["schedule"]), ("boost", "ON"))
        now = time.time()
        self.look(now + 60)   # nothing meanwhile
        self.assertEqual(len(self.sets()), 2)
        self.look(now + 31 * 60)
        self.assertEqual(self.sets()[2:], [{"occupied_heating_setpoint": 17}, {"system_mode": "auto"}])
        self.look(now + 32 * 60)
        self.assertEqual(self.sets()[4:], [{"temperature_setpoint_hold_duration": 0}])
        self.service.set_mode("heater", IEEE, "boost", 30)
        self.z2m.w600_turns(IEEE, self.clock)   # the Pi is off: the W600 goes back to its plan after the 30 minutes
        until(lambda: self.values()["occupied_heating_setpoint"] == 17)
        self.restarted()
        before = len(self.sets())
        self.look(time.time() + 31 * 60)
        self.assertEqual((self.sets()[before:], self.heater()["mode"]), ([], "auto"))   # nothing is left to do

    def test_a_hand_during_a_boost(self):
        """Its temperature holds until the plan's next change, not for the rest of the boost."""
        self.on_device()
        self.service.set_mode("heater", IEEE, "boost", 30)
        self.service.set_setpoint("heater", IEEE, 20)
        self.assertEqual(self.sets()[2:], [{"temperature_setpoint_hold_duration": 0}, {"occupied_heating_setpoint": 20}])
        self.assertEqual((self.heater()["mode"], self.memo().get("boost")), ("auto", None))
        self.look(time.time() + 31 * 60)
        self.assertEqual((len(self.sets()), self.heater()["setpoint"]), (4, 20.0))

    def test_a_new_plan_while_it_runs_its_own(self):
        room = self.on_device()
        self.service.update_plan(self.service.state()["plans"][0]["id"], {"name": "Alltag", "days": week(
            [{"start": "00:00", "end": "05:30", "temp": 16}, {"start": "05:30", "end": "23:59", "temp": 21}])})
        self.service.send_plan(room)
        self.assertEqual(self.sets(), [{"system_mode": "heat", "occupied_heating_setpoint": 21}])   # at once, by the app
        self.look()
        days = {**{f"weekly_schedule_{day}": "00:00/sleep, 05:30/home" for day in DAYS}, "save_schedule": "trigger"}
        self.assertEqual(self.sets()[1:], [{"preset_home_temperature": 21}, {"preset_sleep_temperature": 16}, days])
        self.assertEqual(self.own()["plan_state"], "sending")
        self.status("success")
        self.look()
        self.look()
        self.assertEqual((self.sets()[4:], self.own()["plan_runs"]), ([{"system_mode": "auto"}], True))

    def test_the_plan_changes_during_the_transfer(self):
        """The same times, another temperature: what arrives then is the plan from before."""
        room = self.planned()
        self.z2m.upload_every = 0.3
        self.service.send_plan(room)
        self.look()
        self.status("in_progress")
        warm = [{**w, "temp": 23} if w["temp"] == 22 else w for w in ALLTAG]
        self.service.update_plan(self.service.state()["plans"][0]["id"], {"name": "Alltag", "days": week(warm)})
        self.assertIn("übernommen (7 Tag(e) geändert)", self.service.send_plan(room)["results"][0]["message"])
        self.look()
        self.assertEqual(len(self.sets()), 4)   # not before the first one is through
        self.status("success")
        self.look()
        self.assertEqual(self.sets()[4:], [{"preset_home_temperature": 23}, self.WEEK])   # 17 °C it has already
        until(lambda: self.values()["schedule_upload_status"] == "in_progress")
        self.status("success")
        self.look()
        self.look()
        self.assertEqual((self.memo()["own"]["temps"], self.own()["plan_runs"]), ({"home": 230, "sleep": 170}, True))

    def test_the_frost_protection_changes_during_the_transfer(self):
        """The same times again, but the temperature in the gaps that arrives is the one from before."""
        room = self.planned([{"start": "06:00", "end": "22:00", "temp": 22}])
        self.z2m.upload_every = 0.3
        self.service.send_plan(room)
        self.look()
        self.status("in_progress")
        self.z2m.report(IEEE, anti_freeze_temperature=8)
        until(lambda: self.values()["anti_freeze_temperature"] == 8)
        self.status("success")
        self.look()
        self.assertEqual(self.sets()[4:], [{"preset_sleep_temperature": 8}, self.WEEK])
        self.assertIsNone(self.memo().get("own"))

    def test_an_old_success_does_not_count(self):
        """The next plan gets lost on its way to Zigbee2MQTT, which still says how the last one ended."""
        room = self.on_device()
        later = [{**w, "start": w["start"].replace("06", "07"), "end": w["end"].replace("06", "07")} for w in ALLTAG]
        self.service.update_plan(self.service.state()["plans"][0]["id"], {"name": "Alltag", "days": week(later)})
        self.service.send_plan(room)
        self.z2m.lost[IEEE] = 1
        now = time.time()
        self.look(now)
        self.look(now + 10)
        self.assertEqual((self.values()["schedule_upload_status"], self.own()["plan_state"]), ("success", "sending"))
        self.assertEqual(self.sets()[1:], [{**self.WEEK, **{f"weekly_schedule_{day}": "07:00/home, 22:00/sleep"
                                                            for day in DAYS}}])
        self.look(now + 61)
        self.assertEqual(self.memo()["send"]["tries"], 1)
        self.assertIn("next", self.memo()["send"])   # so it tries again

    def test_three_failures_and_the_app_goes_on(self):
        self.z2m.uploads[IEEE] = ["failed", "idle", "failed", "success"]   # „idle“: Zigbee2MQTT started anew meanwhile
        room = self.planned()
        self.service.send_plan(room)
        now = time.time()
        self.look(now)
        self.status("failed")
        said = self.said(lambda: self.look(now), "WARNING")
        self.assertIn("Heizplan auf das Thermostat übertragen – nicht übernommen (es hat ihn nicht vollständig angenommen), "
                      "nächster Versuch in 2 Minuten", said)
        self.look(now + 60)
        self.assertEqual(self.sets().count(self.WEEK), 1)
        self.service._entry(IEEE).device._retry = 0.0
        self.look(now + 130)
        self.status("idle")
        self.look(now + 130)
        self.service._entry(IEEE).device._retry = 0.0
        self.look(now + 260)
        self.status("failed")
        said = self.said(lambda: self.look(now + 260), "WARNING")
        self.assertIn("Heizplan ließ sich nicht auf das Thermostat übertragen (es hat ihn nicht vollständig angenommen) – die "
                      "App schaltet weiter nach Plan", said)
        self.assertNotIn("nächster Versuch", said)
        self.assertEqual((self.sets().count(self.WEEK), self.own()["plan_state"]), (3, "failed"))
        self.service._entry(IEEE).device._retry = 0.0
        self.at(6)
        self.look(now + 3600)
        self.assertEqual((self.sets()[-1], self.sets().count(self.WEEK)), ({"occupied_heating_setpoint": 22}, 3))
        self.service.send_plan(room)   # „Senden“ tries again
        self.look(now + 3700)
        self.status("success")
        self.look(now + 3700)
        self.look(now + 3700)
        self.assertEqual((self.own()["plan_state"], self.own()["plan_runs"]), ("device", True))

    def test_no_word_of_it(self):
        room = self.planned()
        self.z2m.report(IEEE, preset_home_temperature=22, preset_sleep_temperature=17)   # it has them: only the week goes
        until(lambda: self.values()["preset_sleep_temperature"] == 17)
        self.service.send_plan(room)
        self.z2m.lost[IEEE] = 1
        now = time.time()
        self.look(now)
        self.look(now + 50)
        self.assertEqual(self.sets()[1:], [self.WEEK])
        self.look(now + 65)   # Zigbee2MQTT has said nothing for a minute
        self.service._entry(IEEE).device._retry = 0.0
        self.look(now + 200)
        self.assertEqual(self.sets()[1:], [self.WEEK] * 2)
        self.status("success")

    def test_it_never_ends(self):
        self.z2m.uploads[IEEE] = [""]
        self.service.send_plan(self.planned())
        now = time.time()
        self.look(now)
        self.status("in_progress")
        self.look(now + 14 * 60)
        self.assertEqual(self.memo()["send"]["tries"], 1)
        self.assertIn("at", self.memo()["send"])
        self.look(now + 16 * 60)
        self.assertNotIn("at", self.memo()["send"])   # given up: the next try follows

    def test_the_table_of_temperatures_must_be_known(self):
        """Zigbee2MQTT refuses one of the five as long as it does not know the others."""
        self.z2m.unreported[IEEE] = set(W600_PRESETS)
        with self.net._lock:
            for name in W600_PRESETS:
                self.net._states[IEEE]["values"].pop(name)
        self.service.send_plan(self.planned())
        self.look()
        self.assertEqual([g for g in self.gets() if g != {"position": ""}], [{"preset_home_temperature": ""}])
        self.assertEqual((self.sets(), self.z2m.refused), ([*self.PAST, self.WEEK], []))

    def test_another_frost_protection(self):
        """It is the temperature in the plan's gaps: the plan goes onto the W600 again."""
        self.on_device([{"start": "06:00", "end": "22:00", "temp": 22}])
        self.assertEqual((self.heater()["setpoint"], self.values()["preset_sleep_temperature"]), (5.0, 5))
        self.z2m.report(IEEE, anti_freeze_temperature=8)
        until(lambda: self.values()["anti_freeze_temperature"] == 8)
        self.look()
        self.assertEqual(self.sets(), [{"system_mode": "heat", "occupied_heating_setpoint": 8}])
        self.look()
        self.assertEqual(self.sets()[1:], [{"preset_sleep_temperature": 8}, self.WEEK])
        with self.net._lock:   # not said yet (just after a start): no reason to send anything
            self.net._states[IEEE]["values"].pop("anti_freeze_temperature")
        e = self.service._entry(IEEE).device
        e.memo.put(own={"days": {str(d): OWN_DAY for d in range(1, 8)}, "temps": {"home": 220, "sleep": 80}, "frost": 80,
                        "at": time.time()}, send=None)
        self.assertEqual(e.info()["w600"]["plan_state"], "device")

    def test_a_plan_from_before(self):
        """Sent with 0.5.23: the app goes on running it – until someone taps „Senden“."""
        room = self.planned()
        self.service.send_plan(room)
        self.service._entry(IEEE).device.memo.put(send=None)
        self.look()
        self.at(6)
        self.look()
        self.assertEqual((self.sets(), self.own()["plan_state"], self.own()["plan_why"]),
                         ([{"occupied_heating_setpoint": 17}, {"occupied_heating_setpoint": 22}], "app", None))
        answer = self.service.send_plan(room)
        self.assertEqual(self.results(answer), [("Thermostat A600", True, "kommt in den nächsten Minuten auf das Thermostat "
                                                 "selbst")])
        self.look()
        self.assertIn(self.WEEK, self.sets())

    def test_only_while_automatik_runs(self):
        room = self.planned()
        self.service.send_plan(room)
        self.service.set_mode("room", room, "manual")
        self.look()
        self.assertEqual((self.sets(), self.own()["plan_state"]), (self.PAST[:1], "waiting"))
        self.service.set_mode("room", room, "auto")
        self.look()
        self.assertEqual(self.sets(), [*self.PAST, self.WEEK])

    def test_after_a_firmware_update(self):
        self.on_device()
        self.z2m.report(IEEE, update={"state": "available", "installed_version": 27, "latest_version": 28})
        until(lambda: self.values()["update"]["state"] == "available")
        with mock.patch("heizapp.service.RESTORE_SETTLE", 0):
            self.service.update_firmware(IEEE)
            until(lambda: (self.heater()["ota"] or {}).get("state") == "done", seconds=10)
            self.service.poll_all()
            h = until(lambda: (h := self.heater())["restore"]["state"] == "done" and h)
        self.assertEqual(self.sets()[-1], {"system_mode": "heat", "occupied_heating_setpoint": 17})
        self.assertEqual((h["mode"], h["w600"]["plan_state"]), ("auto", "sending"))   # whether it still has it is not known
        self.look()
        self.assertEqual(self.sets()[-1], self.WEEK)
        self.status("success")
        self.look()
        self.look()
        self.assertEqual(self.own()["plan_runs"], True)


class PushTest(OwnDeviceBase):
    """After „Einmessen“ the real one began at 0 % and opened by half a per cent in five minutes (28.12.2026) – with a new
    temperature it opens to a third at once. So the app sets it anew: ten minutes later for three minutes so low that it is warm
    enough for it, then as before. It shows 20.5 °C and is set to 21 °C."""

    LOW, BACK = {"occupied_heating_setpoint": 19}, {"occupied_heating_setpoint": 21}

    def measure(self) -> None:
        """„Einmessen“ – and all commands so far are forgotten."""
        self.start = time.time()
        self.service.calibrate_valve(IEEE)
        until(lambda: self.z2m.calibrating.get(IEEE))
        del self.z2m.commands[:]

    def after(self, minutes: float) -> list[dict]:
        """The app's look so many minutes after „Einmessen“ – what it has sent since then."""
        self.look(self.start + minutes * 60 + 1)
        return self.sets()

    def lower_from(self, setpoint: float) -> None:
        """Ten minutes after „Einmessen“ – it is set lower now."""
        self.measure()
        self.assertEqual(self.after(10), [{"occupied_heating_setpoint": setpoint - 2}])
        del self.z2m.commands[:]

    def steps(self) -> list[str]:
        return [s["text"] for s in self.service.history.steps(datetime.now().date(), IEEE)]

    def by_hand(self, **values) -> None:
        """Set at the W600 itself, or on Zigbee2MQTT's page."""
        self.z2m.report(IEEE, **values)
        until(lambda: values.items() <= self.values().items())

    @mock.patch.object(Service, "clock_trusted", return_value=True)   # the Verlauf writes its steps
    def test_its_temperature_once_more(self, _):
        self.assertIn("Danach stellt die App die Temperatur neu ein", self.service.calibrate_valve(IEEE)["message"])
        self.measure()   # pressed once more: from then on it counts
        self.assertEqual((self.after(9.9), self.values()["position"]), ([], 0.5))
        self.assertEqual(self.after(10), [self.LOW])
        self.assertEqual(self.values()["occupied_heating_setpoint"], 19)
        h = self.heater()
        self.assertEqual((h["setpoint"], h["mode"]), (21.0, "manual"))   # on the page it stays as it was
        self.assertEqual(self.after(12.9), [self.LOW])
        said = self.said(lambda: self.after(13))
        self.assertEqual(self.sets(), [self.LOW, self.BACK])
        self.assertIn(f"Thermostat A600 ({IEEE}): nach dem Einmessen neu eingestellt: 21 °C", said)
        self.assertEqual((self.heater()["setpoint"], self.memo().get("push")), (21.0, None))
        self.after(18)
        self.assertEqual((self.values()["position"], len(self.sets())), (30, 2))   # it has opened, and that was it
        self.assertEqual(self.steps(), ["Ventil einmessen gestartet"] * 2 + ["Nach dem Einmessen neu eingestellt: 21 °C"])

    def test_how_much_lower(self):
        """Warm enough for it: 0.5 °C below what it measures – and at least 2 °C lower, down to 5 °C."""
        for temp, setpoint, low in ((21.5, 24, 21), (21.9, 24, 21), (17.5, 24, 17), (25, 24, 22), (18, 7, 5), (4, 20, 5)):
            self.by_hand(local_temperature=temp, occupied_heating_setpoint=setpoint)
            self.measure()
            self.after(10)
            self.assertEqual(self.after(13), [{"occupied_heating_setpoint": low}, {"occupied_heating_setpoint": setpoint}], temp)
        self.by_hand(occupied_heating_setpoint=5)   # frost protection: it is not to heat
        self.measure()
        self.assertEqual((self.after(10), self.memo().get("push")), ([], None))

    def test_it_runs_its_own_plan(self):
        """The plan's temperature is not one set by hand afterwards – and one set by hand stays one."""
        self.on_device()   # 05:59: it holds 17 °C
        self.turns(6)
        self.look()
        self.measure()
        self.after(10)
        self.assertEqual((self.values()["override_active"], self.heater()["setpoint"]), (True, 22.0))
        self.after(13)
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 20}, {"occupied_heating_setpoint": 22},
                                       {"system_mode": "auto"}])
        self.assertEqual((self.values()["override_active"], self.own()["plan_runs"]), (False, True))
        self.service.set_setpoint("heater", IEEE, 24)
        self.measure()
        self.after(10)
        self.after(13)
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 20}, {"occupied_heating_setpoint": 24}])
        self.assertIs(self.values()["override_active"], True)
        self.turns(22)
        self.look()
        self.assertEqual((self.heater()["setpoint"], self.values()["override_active"]), (17.0, False))

    def test_its_plan_does_not_say_that_it_goes_on(self):
        self.on_device()
        self.turns(6)
        self.look()
        self.measure()
        self.after(10)
        send = w600.Thermostat._send

        def silent(device, payload, **how) -> None:
            if payload == {"system_mode": "auto"}:
                raise w600.NoAnswer("-")
            send(device, payload, **how)
        with mock.patch.object(w600.Thermostat, "_send", silent):
            self.after(13)
        self.assertEqual((self.values()["occupied_heating_setpoint"], self.memo().get("push")), (22, None))
        self.assertFalse(self.service._entry(IEEE).device.failed)   # with the next change of the plan it is over in any case

    def test_the_plan_changes_meanwhile(self):
        """Its own plan at the W600, or the app's change of it: that is the new temperature it needs."""
        self.on_device()
        self.measure()
        self.turns(6)
        self.look()
        self.assertEqual((self.after(10), self.memo().get("push")), ([], None))
        self.measure()
        self.after(10)
        del self.z2m.commands[:]
        self.turns(22)   # just while it is set lower
        self.assertEqual((self.after(10.5), self.after(13), self.heater()["setpoint"]), ([], [], 17.0))
        self.assertIsNone(self.memo().get("push"))

    def test_the_app_runs_the_plan(self):
        """A change of the plan waits until it is as before again."""
        self.service.send_plan(self.planned(BUNT))
        self.look()
        self.measure()
        self.after(10)   # 17 °C, set 0.5 °C below …
        self.at(6)
        self.assertEqual(self.after(12), [{"occupied_heating_setpoint": 15}])
        self.after(13)
        self.after(13.5)
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": x} for x in (15, 17, 22)])

    def test_someone_sets_another_temperature(self):
        self.measure()
        self.by_hand(occupied_heating_setpoint=22)
        self.assertEqual((self.after(10), self.memo().get("push")), ([], None))
        self.lower_from(22)
        self.by_hand(occupied_heating_setpoint=23.5)   # at the wheel, while it is set lower
        self.assertEqual((self.after(13), self.heater()["setpoint"], self.memo().get("push")), ([], 23.5, None))

    def test_the_page_while_it_is_lower(self):
        """What someone does on the page then goes by the temperature it shows."""
        back = [self.BACK]
        for do, sent in ((lambda: self.service.set_setpoint("heater", IEEE, 23), back + [{"occupied_heating_setpoint": 23}]),
                         (lambda: self.service.set_setpoint("heater", IEEE, 21), back),
                         (lambda: self.service.set_setpoint("heater", IEEE, 19), back + [self.LOW]),
                         (lambda: self.service.set_mode("heater", IEEE, "manual"), back),
                         (lambda: self.service.set_mode("heater", IEEE, "off"), back + [{"system_mode": "off"}])):
            self.by_hand(occupied_heating_setpoint=21, system_mode="heat")
            self.lower_from(21)
            do()
            self.assertEqual((self.sets(), self.memo().get("push")), (sent, None))
            self.assertEqual(self.after(13), sent)
        self.by_hand(occupied_heating_setpoint=21, system_mode="heat")
        self.lower_from(21)
        self.service.set_mode("heater", IEEE, "boost", 10)
        self.assertEqual((self.sets(), self.memo()["boost"]["back"]), (back + [{"occupied_heating_setpoint": 30}], 210))
        self.service.set_mode("heater", IEEE, "boost_off")
        self.assertEqual(self.heater()["setpoint"], 21.0)

    def test_pressed_again_while_it_is_lower(self):
        self.lower_from(21)
        self.service.calibrate_valve(IEEE)
        self.assertEqual(self.sets(), [self.BACK, {"calibrate": "start"}])
        self.start = time.time()
        del self.z2m.commands[:]
        self.assertEqual((self.after(9), self.after(10)), ([], [self.LOW]))

    def test_a_lost_command(self):
        self.measure()
        self.z2m.lost[IEEE] = 3
        said = self.said(lambda: self.after(10))
        self.assertIn("nach dem Einmessen kurz heruntergestellt – nicht übernommen", said)
        self.assertEqual((self.heater()["setpoint"], self.values()["occupied_heating_setpoint"]), (21.0, 21))
        self.service._entry(IEEE).device._retry = 0.0
        self.assertEqual(self.after(12), [self.LOW] * 4)   # once more – also when it should be over already
        self.z2m.lost[IEEE] = 3
        self.after(15)
        self.assertEqual((self.heater()["setpoint"], self.values()["occupied_heating_setpoint"]), (21.0, 19))
        self.service._entry(IEEE).device._retry = 0.0
        self.after(17)
        self.assertEqual((self.sets()[4:], self.values()["occupied_heating_setpoint"]), ([self.BACK] * 4, 21))
        self.assertIsNone(self.memo().get("push"))

    def test_its_answer_comes_too_late(self):
        """It has taken the lower one after all when the app has given up: the other one comes back nonetheless."""
        self.measure()
        with mock.patch.object(w600.Thermostat, "_send", side_effect=w600.NoAnswer("-")):
            self.after(10)
        self.service._entry(IEEE).device._retry = 0.0
        self.by_hand(occupied_heating_setpoint=19)
        self.assertEqual((self.heater()["setpoint"], self.after(12), self.after(13)), (21.0, [], [self.BACK]))

    def test_the_app_starts_anew(self):
        """What has to come back stands in data.json."""
        self.lower_from(21)
        self.service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service.now = lambda: self.clock
        self.service.attach_zigbee(self.net)
        self.service.poll_all(full=True)
        self.assertEqual(self.heater()["setpoint"], 21.0)
        self.assertEqual((self.after(12.9), self.after(13)), ([], [self.BACK]))

    def test_a_window(self):
        self.measure()
        self.by_hand(window_open=True)
        self.assertEqual((self.after(10), self.after(60)), ([], []))
        self.by_hand(window_open=False)
        self.assertEqual(self.after(61), [self.LOW])
        self.after(64)
        self.measure()
        self.by_hand(window_open=True)
        self.after(10)
        self.by_hand(window_open=False)
        self.assertEqual((self.after(121), self.memo().get("push")), ([], None))   # after two hours not any more

    def test_the_plan_changes_to_just_that_temperature(self):
        """It looks as if it were still set lower for a while – but now that is what the plan says."""
        self.on_device()
        self.by_hand(local_temperature=17.9)
        for hand in (None, 24):
            self.turns(6)
            self.look()
            if hand:
                self.service.set_setpoint("heater", IEEE, hand)
            self.measure()
            self.assertEqual(self.after(10), [{"occupied_heating_setpoint": 17}], hand)
            self.turns(22)
            for minute in (1, 3, 4, 5, 6):
                self.at(22, minute)
                self.after(10 + minute)
            self.assertEqual((self.heater()["setpoint"], self.own()["plan_runs"]), (17.0, True), hand)

    def test_the_apps_plan_changes_to_just_that_temperature(self):
        self.by_hand(local_temperature=17.9)
        self.service.send_plan(self.planned(BUNT))
        self.at(18)
        self.look()
        self.assertEqual(self.heater()["setpoint"], 23.0)
        self.measure()
        self.after(10)
        self.at(22)
        for minutes in (11, 13, 13.2, 14):
            self.after(minutes)
        self.assertEqual((self.sets(), self.heater()["setpoint"]),
                         ([{"occupied_heating_setpoint": x} for x in (17, 23, 17)], 17.0))

    def test_switched_off(self):
        self.measure()
        self.by_hand(system_mode="off")
        self.assertEqual((self.after(10), self.memo().get("push")), ([], None))
        self.by_hand(system_mode="heat")
        self.lower_from(21)
        self.by_hand(system_mode="off")   # at the device, while it is set lower: it comes back when it is on again
        self.assertEqual((self.after(13), self.after(600), self.heater()["setpoint"]), ([], [], 21.0))
        self.by_hand(system_mode="heat")
        self.assertEqual(self.after(601), [self.BACK])


class NewerFirmwareTest(OwnDeviceBase):
    """Zigbee2MQTT looks for a newer firmware only when a device asks: the app has it look once a day."""

    def asked(self) -> list:
        return [body["id"] for what, body in self.z2m.requests if what == "device/ota_update/check"]

    def test_once_a_day(self):
        now = time.time()
        self.look(now + 9 * 60)   # not right after the app's start
        self.assertEqual((self.asked(), self.own()["fw_asked"]), ([], None))
        self.look(now + 11 * 60)
        until(lambda: self.own()["fw_asked"])
        self.assertEqual((self.asked(), self.heater()["update"]), ([IEEE], False))
        self.look(now + 23 * 3600)
        self.assertEqual(len(self.asked()), 1)
        self.z2m.newest[IEEE] = 28
        said = self.said(lambda: self.look(now + 24 * 3600 + 60), "DEBUG")
        self.assertIn("nach neuer Firmware gefragt – es gibt eine neue", said)
        self.assertEqual((len(self.asked()), self.heater()["update"]), (2, True))
        self.assertEqual(self.sets(), [])   # nothing is installed by itself
        self.assertIn("10 bis 100 Minuten", self.service.update_firmware(IEEE)["message"])

    def test_no_answer_and_again_after_six_hours(self):
        self.z2m.asleep.add(IEEE)
        now = time.time()
        with self.assertNoLogs("heizapp", "WARNING"):
            self.look(now + 11 * 60)
        self.assertEqual((len(self.asked()), self.own()["fw_asked"]), (1, None))
        self.z2m.asleep.discard(IEEE)
        self.look(now + 5 * 3600)
        self.assertEqual(len(self.asked()), 1)
        self.look(now + 6 * 3600 + 60)
        self.assertEqual(len(self.asked()), 2)
        self.assertIsNotNone(self.own()["fw_asked"])

    def test_an_older_one_is_not_offered(self):
        """The list may lag behind (23.12.2026: 2848 there, the W600 came with 3452) – and Zigbee2MQTT may take the package
        with the weekly plan (version 256) for its firmware."""
        newer = w600.Thermostat._newer
        offer = {"update": {"state": "available", "installed_version": 256, "latest_version": 7216}}
        self.assertFalse(newer(offer, {"firmware": "0.0.0_3452"}))
        self.assertTrue(newer(offer, {"firmware": "0.0.0_2847"}))
        self.assertTrue(newer(offer, {"firmware": None}))   # not said yet: as Zigbee2MQTT says
        self.assertFalse(newer({"update": {**offer["update"], "state": "idle"}}, {"firmware": "0.0.0_2847"}))
        self.assertFalse(newer({}, None))

    def test_not_while_a_plan_is_on_its_way(self):
        self.z2m.uploads[IEEE] = [""]
        self.service.send_plan(self.planned())
        now = time.time()
        self.look(now)
        self.status("in_progress")
        self.look(now + 11 * 60)
        self.assertEqual(self.asked(), [])
        self.z2m.report(IEEE, update={"state": "available", "installed_version": 27, "latest_version": 28})
        until(lambda: self.values()["update"]["state"] == "available")
        with self.assertRaises(ActionError) as ctx:
            self.service.update_firmware(IEEE)
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("Gerade kommt der Heizplan auf das Thermostat", str(ctx.exception))


class MixedTest(Base):
    """A W600 and a SONOFF in one room – and a W600 the app knew before it was paired."""

    devices = (IEEE, SONOFF)

    def test_one_room_two_kinds(self):
        answer = self.service.send_plan(self.planned(ALLTAG, IEEE, SONOFF))   # both go to Automatik with it
        self.assertEqual([(r["ok"], r["message"]) for r in answer["results"]],
                         [(True, "übernommen (7 Tag(e) geändert), auf Automatik gestellt – kommt in den nächsten Minuten auf "
                                 "das Thermostat selbst"), (True, "übertragen (7 Tag(e) geändert), auf Automatik gestellt")])
        self.assertEqual(self.sets(), [{"occupied_heating_setpoint": 17}])   # until the W600 has it, the app runs it …
        self.assertEqual(self.sets(SONOFF)[0]["schedule_group_to_edit"], "1")   # … the SONOFF has it at once
        self.assertEqual(self.sets(SONOFF)[1:], [{"system_mode": "auto", "schedule_active_group": "1"},
                                                 {"occupied_heating_setpoint": 22}])   # 05:59: what comes in a minute
        self.assertEqual([self.heater(i)["mode"] for i in (IEEE, SONOFF)], ["auto", "auto"])
        self.assertEqual(self.service.set_regulation(SONOFF, {"mode": "sanft"})["message"],
                         "Thermostat 00BB regelt jetzt sanft.")
        self.assertEqual([self.service._entry(i).w600 for i in (IEEE, SONOFF)], [True, False])
        self.assertEqual(self.heater(SONOFF)["hostname"], "SONOFF TRV-ZBT")

    def test_a_known_thermostat_turns_out_to_be_a_w600(self):
        with self.service.store.edit() as d:
            d["heaters"][NEW] = {"zigbee": True, "name": "Flur"}
        self.service.poll_all()
        self.assertFalse(self.service._entry(NEW).w600)   # not paired: the app does not know what it is
        self.assertFalse(self.heater(NEW)["paired"])
        self.z2m.devices.append(w600_device(NEW))
        self.z2m._devices()
        self.z2m._values(NEW)
        until(lambda: NEW in self.net.paired(w600.MODEL) and self.net.thermostat(NEW)["values"])   # two messages
        with self.assertLogs("heizapp", "INFO") as said:
            self.service.poll_all()
        self.assertIn(f"Thermostat {NEW} ist ein Aqara W600", "\n".join(said.output))
        h = self.heater(NEW)
        self.assertEqual((h["name"], h["hostname"], h["paired"], h["online"]), ("Flur", "Aqara W600 (WT-A03E)", True, True))
        self.assertEqual([h["id"] for h in self.service.state()["heaters"]], [IEEE, SONOFF, NEW])


class OwnPlanTest(Base):
    """A new W600 follows its own weekly plan (the first real one, 23.12.2026) – the app switches it off once after every
    pairing: until then a temperature from the app holds only for a while."""

    def pair(self) -> str:
        """A W600 as it comes from the factory joins during a search."""
        self.z2m.join_kind = "w600"
        self.net.search(True)
        ieee = until(lambda: next((i for i in self.net.paired(w600.MODEL) if i != IEEE
                                   and (self.net.thermostat(i) or {}).get("values")), None))
        self.service.poll_all()
        return ieee

    def after(self, ieee: str, seconds: float) -> None:
        """One look of the poller so many seconds after it joined."""
        self.service._w600_tick(self.net.joined(ieee) + seconds)
        until(lambda: not self.service._entry(ieee).device._busy)
        time.sleep(0.1)

    def arrived(self, ieee: str) -> None:
        """The plan is on the W600, and the app has heard so."""
        until(lambda: self.z2m.held.get(ieee)
              and self.net.thermostat(ieee)["values"]["schedule_upload_status"] == "success")

    def kept(self, ieee: str) -> dict:
        return self.service.store.copy("heaters", ieee, "w600") or {}

    def test_switched_off_a_minute_after_the_pairing(self):
        ieee = self.pair()
        h = self.heater(ieee)
        self.assertEqual((h["setpoint"], h["w600"]["own_plan"], h["w600"]["own_plan_ends"]), (22.0, True, True))
        self.after(ieee, 59)   # Zigbee2MQTT still asks it for its settings
        self.assertEqual((self.sets(ieee), self.kept(ieee)), ([], {}))
        with self.assertLogs("heizapp", "INFO") as said:
            self.after(ieee, 61)
        self.assertEqual(self.sets(ieee), [{"system_mode": "heat"}])
        self.assertIn(f"({ieee}): eigener Wochenplan ausgeschaltet – hält jetzt 22 °C", "\n".join(said.output))
        self.assertEqual(self.net.thermostat(ieee)["values"]["schedule"], "OFF")
        h = self.heater(ieee)
        self.assertEqual((h["mode"], h["setpoint"], h["w600"]["own_plan"], h["w600"]["own_plan_ends"]),
                         ("manual", 22.0, False, False))
        self.after(ieee, 120)
        self.assertEqual(len(self.sets(ieee)), 1)
        self.assertEqual(self.sets(), [])   # the other one was not touched

    def test_someone_who_switches_it_on_again_keeps_it(self):
        ieee = self.pair()
        self.after(ieee, 61)
        self.z2m.report(ieee, system_mode="auto", schedule="ON")   # on the page of Zigbee2MQTT
        until(lambda: self.net.thermostat(ieee)["values"]["schedule"] == "ON")
        self.after(ieee, 600)
        self.assertEqual(self.sets(ieee), [{"system_mode": "heat"}])
        h = self.heater(ieee)
        self.assertEqual((h["w600"]["own_plan"], h["w600"]["own_plan_ends"]), (True, False))

    def test_a_plan_from_the_app_in_the_first_minute(self):
        ieee = self.pair()
        plan = self.service.create_plan({"name": "Alltag", "days": week(ALLTAG)})["id"]
        room = self.service.create_room({"name": "Diele", "heaters": [ieee]})["id"]
        self.service.update_room(room, {"plan": plan})
        self.assertTrue(self.service.send_plan(room)["results"][0]["ok"])
        self.assertEqual(self.sets(ieee), [{"system_mode": "heat", "occupied_heating_setpoint": 17}])
        self.after(ieee, 59)   # Zigbee2MQTT still asks it for its settings
        self.assertEqual(len(self.sets(ieee)), 1)
        self.after(ieee, 61)   # now the plan goes onto it
        self.assertEqual([list(x)[0] for x in self.sets(ieee)[1:]], ["preset_home_temperature", "preset_sleep_temperature",
                                                                     "weekly_schedule_monday"])
        self.assertEqual((self.heater(ieee)["mode"], self.heater(ieee)["w600"]["own_plan"]), ("auto", False))

    def test_switched_off_meanwhile_it_stays_off(self):
        """„Aus“ on the page while the app's own command is on its way must win."""
        ieee = self.pair()
        e = self.service._entry(ieee)
        job = e.device.tick(self.net.joined(ieee) + 61, None)
        self.service.set_mode("heater", ieee, "off")
        self.assertEqual(job.run(), "eigener Wochenplan ausgeschaltet")
        self.assertEqual(self.sets(ieee), [{"system_mode": "off"}])
        self.assertEqual(self.heater(ieee)["mode"], "off")

    def test_no_answer_and_again_after_two_minutes(self):
        ieee = self.pair()
        self.z2m.lost[ieee] = 3
        with self.assertLogs("heizapp", "WARNING") as said:
            self.after(ieee, 61)
        self.assertIn(f"eigener Wochenplan ausgeschaltet – nicht übernommen ({w600.NOT_ANSWERED})", said.output[0])
        self.assertEqual((self.kept(ieee), self.heater(ieee)["w600"]["own_plan_ends"]), ({}, True))
        self.after(ieee, 61 + 125)
        self.assertEqual((len(self.sets(ieee)), self.heater(ieee)["w600"]["own_plan"]), (4, False))

    def test_paired_again_it_follows_the_plan_of_the_app(self):
        """Reset and paired again before the app had heard its settings: they cannot come back, but the app's plan does –
        and goes onto it anew, though the app knows that it had it."""
        ieee = self.pair()
        plan = self.service.create_plan({"name": "Alltag", "days": week(ALLTAG)})["id"]
        room = self.service.create_room({"name": "Diele", "heaters": [ieee]})["id"]
        self.service.update_room(room, {"plan": plan})
        self.service.send_plan(room)
        self.after(ieee, 61)
        self.arrived(ieee)
        for seconds in (70, 80, 90):
            self.after(ieee, seconds)
        self.assertEqual(self.heater(ieee)["w600"]["plan_runs"], True)
        self.service._entry(ieee).device.memo.put(own_off=time.time())
        time.sleep(0.02)
        with mock.patch.object(w600.Thermostat, "keep_settings", return_value={}):
            self.net.search(True)
        with self.z2m.lock:
            self.z2m.states[ieee] = w600_state(setpoint=26, new=True)
            self.z2m.held.pop(ieee)
        before = self.net.joined(ieee)
        self.z2m.pair_again(ieee, leaves=True)
        until(lambda: (self.net.joined(ieee) or 0) > before and ieee in self.net.paired(w600.MODEL)
              and ((self.net.thermostat(ieee) or {}).get("values") or {}).get("schedule") == "ON")
        self.service.poll_all()
        self.assertEqual(self.service._restore, {})
        del self.z2m.commands[:]
        self.after(ieee, 61)
        self.assertEqual(self.sets(ieee), [{"system_mode": "heat"}])
        self.after(ieee, 71)
        self.assertEqual(self.sets(ieee)[1:], [{"occupied_heating_setpoint": 17}])
        self.assertEqual((self.heater(ieee)["mode"], self.heater(ieee)["setpoint"]), ("auto", 17.0))
        self.after(ieee, 81)
        self.arrived(ieee)
        self.after(ieee, 91)
        self.after(ieee, 101)
        self.assertEqual(self.heater(ieee)["w600"]["plan_runs"], True)


class ApiTest(Base):
    """Over the web API."""

    def setUp(self):
        super().setUp()
        self.zigbee = Zigbee(self.tmp)
        self.zigbee.net.stop()
        self.zigbee.net = self.net
        self.server = make_server(self.service, "127.0.0.1", 0, zigbee=self.zigbee)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, method, path, body=None, expect=200):
        data = json.dumps(body if body is not None else {}).encode() if method != "GET" else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                status, raw = res.status, res.read()
        except urllib.error.HTTPError as err:
            with err:
                status, raw = err.code, err.read()
        self.assertEqual(status, expect, raw)
        return json.loads(raw or b"{}")

    def test_room_sensor_and_valve_calibration(self):
        self.call("POST", f"/api/heaters/{IEEE}/regulation", {"mode": "sanft"}, expect=409)
        self.call("POST", f"/api/heaters/{IEEE}/temp-source", {"room": "ja"}, expect=400)
        self.call("POST", f"/api/heaters/{IEEE}/temp-source", {"room": True}, expect=409)   # no sensor in its room
        room = self.call("POST", "/api/rooms", {"name": "Bad", "heaters": [IEEE]})["id"]
        self.sensor_in(room, 20.8)
        answer = self.call("POST", f"/api/heaters/{IEEE}/temp-source", {"room": True})
        self.assertEqual(answer["message"], "Thermostat A600 regelt gleich nach dem Raumfühler.")
        answer = self.call("POST", f"/api/heaters/{IEEE}/valve-calibration")
        self.assertIn("misst sein Ventil ein", answer["message"])
        h = next(h for h in self.call("GET", "/api/state")["heaters"] if h["id"] == IEEE)
        self.assertEqual((h["w600"]["room"], h["w600"]["room_temp"]), (True, 20.8))
        self.call("POST", f"/api/heaters/{SONOFF}/temp-source", {"room": True}, expect=404)


if __name__ == "__main__":
    unittest.main()
