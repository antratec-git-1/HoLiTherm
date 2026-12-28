"""Tests for „Senden“ and „Alle Heizpläne senden“ (Service.send_plan, send_all_plans): the plan holds at once, also where someone
has set another temperature by hand, every room gets its own, and the page's list says which heater got what.

Simulated heaters and thermostats only (tests/fake_heater.py, fake_mqtt.py). Seen on a real SONOFF (firmware 1.1.3) on 2026-12-28:
a temperature set by hand lasts until the plan's next change, also when a new plan comes meanwhile. So does the simulated one.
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
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from fake_heater import FakeHeater  # noqa: E402
from fake_mqtt import FakeBroker, FakeZ2M, thermostat, w600 as w600_device  # noqa: E402
from heizapp import plans, trv, w600  # noqa: E402
from heizapp.device import DeviceError  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet  # noqa: E402

PASSWORD = "nur-fuer-den-test"
AERO, SPARE = "91110001", "92220002"   # two AeroFlow
SONOFF, SECOND = "0x8c65a3fffe1d00aa", "0x8c65a3fffe1d00bb"   # made up, as all addresses here
AQARA = "0x54ef4410000aa600"
TEN = datetime(2026, 12, 28, 10, 0)   # a Monday


def day(night: float, warm: float) -> list[dict]:
    """Warm from 6 to 22 o'clock."""
    return [{"start": "00:00", "end": "06:00", "temp": night}, {"start": "06:00", "end": "22:00", "temp": warm},
            {"start": "22:00", "end": "23:59", "temp": night}]


def week(windows: list[dict]) -> dict:
    return {str(d): windows for d in range(1, 8)}


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    """An AeroFlow in the Diele, a SONOFF and an Aqara W600 in the Bad, both rooms at 22 °C now; a SONOFF in the Keller at 20 °C;
    an AeroFlow in the Arbeitszimmer without a plan; a Wohnzimmer with a plan, but nothing that heats. Monday, ten o'clock."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = TEN
        for patcher in (mock.patch.object(FakeZ2M, "clock", staticmethod(lambda: self.clock)),
                        mock.patch.multiple(w600.Thermostat, answer=0.5),
                        mock.patch.multiple(trv.Thermostat, answer=2.0, plan_answer=3.0),
                        mock.patch.object(Service, "clock_trusted", return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.start([thermostat(SONOFF), thermostat(SECOND), w600_device(AQARA)])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in (SONOFF, SECOND, AQARA)))
        self.aero, self.spare = FakeHeater(token="A" * 24, idu=AERO), FakeHeater(token="B" * 24, idu=SPARE)
        for fake in (self.aero, self.spare):
            self.addCleanup(fake.close)
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("".join(f"127.0.0.1:{f.port} {f.token}\n" for f in (self.aero, self.spare)))
        self.service = self.make_service()
        for ident, name in ((AERO, "Radiator"), (SPARE, "Reserve"), (SONOFF, "Fenster"), (SECOND, "Kellerthermostat"),
                            (AQARA, "Aqara")):
            self.service.update_heater(ident, {"name": name})
        self.warm = self.service.create_plan({"name": "Warm", "days": week(day(17, 22))})["id"]
        self.cool = self.service.create_plan({"name": "Kühl", "days": week(day(15, 20))})["id"]
        self.diele, self.bad, self.keller, self.arbeit, self.wohn = (
            self.service.create_room({"name": name, "heaters": ids})["id"] for name, ids in (
                ("Diele", [AERO]), ("Bad", [SONOFF, AQARA]), ("Keller", [SECOND]), ("Arbeitszimmer", [SPARE]),
                ("Wohnzimmer", [])))
        for room, plan in ((self.diele, self.warm), (self.bad, self.warm), (self.keller, self.cool), (self.wohn, self.warm)):
            self.service.update_room(room, {"plan": plan})

    def make_service(self) -> Service:
        service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        for e in service.entries:
            e.device.timeout, e.device.retries = 0.3, 1
        service.now = lambda: self.clock
        service.attach_zigbee(self.net)
        service.poll_all(full=True)
        self.addCleanup(service._pool.shutdown)
        return service

    def by_hand(self, ieee: str, temp: float) -> None:
        """Someone turns the wheel."""
        self.z2m.report(ieee, occupied_heating_setpoint=temp)
        until(lambda: self.net.thermostat(ieee)["values"]["occupied_heating_setpoint"] == temp)
        self.service.poll_all()

    def heater(self, ident: str) -> dict:
        return next(h for h in self.service.state()["heaters"] if h["id"] == ident)

    def room(self, ident: str) -> dict:
        return next(r for r in self.service.state()["rooms"] if r["id"] == ident)

    def outdated(self) -> list[str]:
        return [r["name"] for r in self.service.state()["rooms"] if r["plan_outdated"]]

    def listed(self, ident: str) -> tuple:
        """What the list on „Heizpläne“ knows of a heater: has it its room's plan, and what became of the last „Senden“."""
        h = self.heater(ident)
        return h["plan_current"], h["plan_sent"] and (h["plan_sent"]["ok"], h["plan_sent"]["text"])

    def sets(self, ieee: str) -> list[dict]:
        return [body for i, kind, body in self.z2m.commands if i == ieee and kind == "set"]

    def results(self, answer: dict) -> dict:
        return {r["name"]: (r["ok"], r["message"]) for r in answer["results"]}

    def refused(self, status: int, do) -> str:
        with self.assertRaises(ActionError) as ctx:
            do()
        self.assertEqual(ctx.exception.status, status)
        return str(ctx.exception)


class PlanTempTest(unittest.TestCase):
    def test_what_a_plan_says_at_a_time(self):
        plan = plans.to_device({"days": {**week([]), "1": day(17, 22), "2": [{"start": "08:30", "end": "23:59", "temp": 21.5}]}})
        at = lambda d, h, m: trv.plan_temp(plan, TEN + timedelta(days=d, hours=h - 10, minutes=m), 70)   # noqa: E731
        self.assertEqual([at(0, 0, 0), at(0, 5, 59), at(0, 6, 0), at(0, 21, 59), at(0, 22, 0), at(0, 23, 59)],
                         [170, 170, 220, 220, 170, 170])
        self.assertEqual([at(1, 0, 0), at(1, 8, 29), at(1, 8, 30), at(1, 23, 59)], [70, 70, 215, 215])   # first frost protection
        self.assertEqual(at(2, 12, 0), 70)   # nothing at all on this day
        self.assertEqual(trv.plan_temp(plan, TEN + timedelta(days=2), None), trv.DEFAULT_FROST)


class ByHandTest(Base):
    """Someone has set another temperature at the thermostat or in the app – and then a plan is sent."""

    def test_a_new_plan_ends_it(self):
        """The hallway on 2026-12-28: turned to 26 °C, then a plan with 20 °C was sent – and it went on heating to 26 °C."""
        self.service.send_plan(self.keller)
        self.by_hand(SECOND, 26)
        self.service.update_room(self.keller, {"plan": self.warm})
        self.z2m.commands.clear()
        with self.assertLogs("heizapp.service", "INFO") as said:
            answer = self.service.send_plan(self.keller)
        words = "übertragen (7 Tag(e) geändert), gilt sofort: 22 °C"
        self.assertEqual(self.results(answer), {"Kellerthermostat": (True, words)})
        self.assertIn(f"Kellerthermostat ({SECOND}): {words}", "\n".join(said.output))
        plan, temp = self.sets(SECOND)
        self.assertEqual((plan["weekly_schedule_monday"], temp),
                         ("00:00/17 06:00/22 22:00/17", {"occupied_heating_setpoint": 22}))   # after the plan, not before
        h = self.heater(SECOND)
        self.assertEqual((h["setpoint"], h["mode"]), (22.0, "auto"))
        self.assertEqual(self.listed(SECOND), (True, (True, "übertragen, gilt sofort: 22 °C")))

    def test_the_same_plan_once_more(self):
        self.service.send_plan(self.keller)
        self.by_hand(SECOND, 26)
        self.z2m.commands.clear()
        self.assertEqual(self.results(self.service.send_plan(self.keller)),
                         {"Kellerthermostat": (True, "war bereits aktuell, gilt sofort: 20 °C")})
        self.assertEqual(self.sets(SECOND), [{"occupied_heating_setpoint": 20}])
        self.service.poll_all()
        self.assertEqual(self.results(self.service.send_plan(self.keller)), {"Kellerthermostat": (True, "war bereits aktuell")})
        self.assertEqual(len(self.sets(SECOND)), 1)   # it holds already: nothing goes out

    def test_shortly_before_a_change_of_the_plan(self):
        """What it is set to a minute before a change it keeps after it: so it gets the next temperature right away."""
        self.service.send_plan(self.keller)
        for hour, minute, temp in ((21, 57, 20), (21, 58, 15), (22, 0, 15), (5, 57, 15), (5, 58, 20)):
            self.clock = TEN.replace(hour=hour, minute=minute)
            self.by_hand(SECOND, 26)
            self.service.send_plan(self.keller)
            self.assertEqual(self.sets(SECOND)[-1], {"occupied_heating_setpoint": temp}, (hour, minute))
        self.clock = (TEN + timedelta(days=6)).replace(hour=23, minute=59)   # Sunday night: Monday begins
        self.service.update_plan(self.cool, {"name": "Kühl", "days": {**week(day(15, 20)), "1": day(18, 20)}})
        self.service.send_plan(self.keller)
        self.assertEqual(self.sets(SECOND)[-1], {"occupied_heating_setpoint": 18})

    def test_in_a_gap_of_the_plan(self):
        """Nothing is said for ten o'clock: its frost protection holds, 7 °C at this one."""
        self.service.update_plan(self.cool, {"name": "Kühl", "days": week([{"start": "06:00", "end": "09:00", "temp": 21}])})
        self.service.send_plan(self.keller)
        self.by_hand(SECOND, 26)
        self.assertEqual(self.results(self.service.send_plan(self.keller)),
                         {"Kellerthermostat": (True, "war bereits aktuell, gilt sofort: 7 °C")})

    def test_without_the_right_time(self):
        """After a power cut without internet the Pi does not know how late it is: then the thermostat switches at the plan's next
        change, as it does by itself."""
        self.service.send_plan(self.keller)
        self.by_hand(SECOND, 26)
        self.z2m.commands.clear()
        with mock.patch.object(Service, "clock_trusted", return_value=False):
            answer = self.service.send_plan(self.keller)
        self.assertEqual(self.results(answer), {"Kellerthermostat": (True, "war bereits aktuell")})
        self.assertEqual(self.sets(SECOND), [])

    def test_it_does_not_take_the_temperature(self):
        self.service.send_plan(self.keller)
        self.by_hand(SECOND, 26)
        self.service.update_room(self.keller, {"plan": self.warm})
        with mock.patch.object(trv.Thermostat, "keep_to_plan", side_effect=DeviceError("keine Antwort")):
            answer = self.service.send_plan(self.keller)
        words = "aber seine Temperatur gilt noch nicht: keine Antwort"
        self.assertEqual(self.results(answer), {"Kellerthermostat": (False, f"Heizplan übertragen (7 Tag(e) geändert), {words}")})
        self.assertIn("Keller", self.outdated())   # „Senden“ is still to be tapped
        self.assertEqual(self.listed(SECOND), (False, (False, f"Heizplan übertragen, {words}")))
        self.service.send_plan(self.keller)
        self.assertEqual((self.heater(SECOND)["setpoint"], "Keller" in self.outdated()), (22.0, False))

    def test_at_the_two_others(self):
        """The W600 and the AeroFlow go to Automatik anew: with that the plan holds – as before."""
        self.service.send_plan(self.bad)
        self.service.send_plan(self.diele)
        self.by_hand(AQARA, 26)
        self.service.send_plan(self.bad)
        self.assertEqual(self.heater(AQARA)["setpoint"], 22.0)


class EveryRoomTest(Base):
    """„Alle Heizpläne senden“."""

    def test_each_room_its_own(self):
        self.assertEqual(self.outdated(), ["Diele", "Bad", "Keller", "Wohnzimmer"])
        with self.assertLogs("heizapp.service", "INFO") as said:
            answer = self.service.send_all_plans()
        self.assertEqual((answer["ok"], answer["message"]), (True, "Heizpläne gesendet an Diele, Bad und Keller."))
        self.assertEqual({r["heater"]: r["ok"] for r in answer["results"]}, dict.fromkeys((AERO, SONOFF, AQARA, SECOND), True))
        self.assertIn("INFO:heizapp.service:Alle Heizpläne senden: Diele, Bad, Keller", said.output)
        self.assertEqual([self.sets(i)[0]["weekly_schedule_monday"] for i in (SONOFF, SECOND)],
                         ["00:00/17 06:00/22 22:00/17", "00:00/15 06:00/20 22:00/15"])
        self.assertEqual(self.aero.windows["heat_win_1_1_2"], "06:00,22:00,220")
        self.assertEqual([(self.heater(i)["mode"], self.heater(i)["setpoint"]) for i in (SONOFF, AQARA, SECOND)],
                         [("auto", 22.0), ("auto", 22.0), ("auto", 20.0)])
        self.assertEqual((self.aero.values["operating_mode"], self.spare.writes), (1, []))   # the one without a plan: nothing
        self.assertEqual(self.outdated(), ["Wohnzimmer"])   # nothing heats there
        self.assertEqual([self.listed(i) for i in (AERO, SECOND, AQARA, SPARE)],
                         [(True, (True, "übertragen, auf Automatik gestellt"))] * 2
                         + [(True, (True, "übernommen, auf Automatik gestellt")), (False, None)])
        self.assertIn("kommt in den nächsten Minuten auf das Thermostat selbst",   # … so it was then: later on its state says it
                      next(r["message"] for r in answer["results"] if r["heater"] == AQARA))
        self.assertEqual(self.heater(AERO)["plan_sent"]["at"], "2026-12-28T10:00:00")

    def test_once_more(self):
        self.service.send_all_plans()
        for ieee in (SONOFF, AQARA, SECOND):
            self.by_hand(ieee, 26)
        answer = self.service.send_all_plans()
        self.assertEqual((answer["ok"], answer["message"]), (True, "Heizpläne gesendet an Diele, Bad und Keller."))
        self.assertEqual([self.heater(i)["setpoint"] for i in (SONOFF, AQARA, SECOND)], [22.0, 22.0, 20.0])
        self.assertEqual([self.listed(i) for i in (SECOND, AQARA)],
                         [(True, (True, "war bereits aktuell, gilt sofort: 20 °C")), (True, (True, ""))])

    def test_what_does_not_fit_on_the_w600(self):
        """Six temperatures: the app switches for it. That says its state, too."""
        many = [{"start": f"{h:02d}:00", "end": f"{h + 1:02d}:00", "temp": 15 + h} for h in range(6)]
        self.service.update_plan(self.warm, {"name": "Warm", "days": week(many)})
        answer = self.service.send_plan(self.bad)
        self.assertRegex(self.results(answer)["Aqara"][1], "^übernommen .* – die App schaltet nach ihm, auf das Thermostat passt")
        self.assertEqual(self.listed(AQARA), (True, (True, "übernommen, auf Automatik gestellt")))

    def test_only_one_in_the_room_gets_it(self):
        with mock.patch.object(w600.Thermostat, "write_plan", side_effect=DeviceError("schläft")):
            answer = self.service.send_all_plans()
        self.assertEqual(answer["message"], "Heizpläne gesendet an Diele und Keller. Nicht geklappt bei „Aqara“: schläft.")
        self.assertEqual(([self.listed(i)[0] for i in (SONOFF, AQARA)], self.outdated()), ([True, False], ["Bad", "Wohnzimmer"]))

    def test_what_is_off_stays_off(self):
        self.service.set_mode("room", self.diele, "off")
        self.service.set_mode("room", self.bad, "off")
        answer = self.service.send_all_plans()
        self.assertEqual((answer["ok"], answer["message"]),
                         (True, "Heizpläne gesendet an Diele, Bad und Keller. „Radiator“, „Fenster“ und „Aqara“ sind aus und "
                                "bleiben aus."))
        self.assertEqual([self.heater(i)["mode"] for i in (SONOFF, AQARA, SECOND)], ["off", "off", "auto"])
        self.assertEqual((self.aero.values["operating_mode"], self.aero.values["setpoint"]), (0, 50))
        self.assertEqual((self.aero.windows["heat_win_1_1_2"], self.sets(SONOFF)[-1]["weekly_schedule_monday"]),
                         ("06:00,22:00,220", "00:00/17 06:00/22 22:00/17"))   # the plan is there all the same
        self.assertEqual((self.outdated(), self.listed(SONOFF)), (["Wohnzimmer"], (True, (True, "übertragen, bleibt aus"))))
        self.service.set_mode("room", self.keller, "off")
        answer = self.service.send_all_plans()
        self.assertIn("„Radiator“, „Fenster“, „Aqara“ und „Kellerthermostat“ sind aus", answer["message"])
        self.assertEqual(self.results(self.service.set_mode("room", self.keller, "on")),
                         {"Kellerthermostat": (True, "Eingeschaltet – nach Plan")})   # „Ein“ still knows how it was before

    def test_only_one_is_off(self):
        self.service.set_mode("room", self.keller, "off")
        self.assertEqual(self.service.send_all_plans()["message"],
                         "Heizpläne gesendet an Diele, Bad und Keller. „Kellerthermostat“ ist aus und bleibt aus.")
        self.service.send_plan(self.keller)   # „Senden“ at the room itself switches on, as since 0.5.12
        self.assertEqual(self.heater(SECOND)["mode"], "auto")

    def test_one_does_not_answer(self):
        self.service.send_all_plans()
        self.service.update_plan(self.warm, {"name": "Warm", "days": week(day(17, 23))})
        self.aero.online = False
        answer = self.service.send_all_plans()
        self.assertEqual((answer["ok"], answer["message"]),
                         (False, "Heizpläne gesendet an Bad und Keller. Nicht geklappt bei „Radiator“: keine Antwort."))
        self.assertEqual(self.outdated(), ["Diele", "Wohnzimmer"])
        self.assertEqual(self.listed(AERO), (False, (False, "keine Antwort")))
        self.assertEqual(self.listed(SONOFF)[0], True)

    def test_one_plan_does_not_fit(self):
        """Too many changes on Monday for the SONOFF: its room keeps what it has, the others get theirs."""
        many = [{"start": f"{h:02d}:00", "end": f"{h:02d}:30", "temp": 21} for h in range(1, 7)]
        self.service.update_plan(self.cool, {"name": "Kühl", "days": {"1": many}})
        answer = self.service.send_all_plans()
        words = ("Der Heizplan „Kühl“ passt nicht auf „Kellerthermostat“: Montag hätte 13 Wechsel, das Thermostat kann höchstens "
                 "12. Bitte Zeitfenster zusammenlegen – in „Keller“ bleibt alles, wie es ist.")
        self.assertEqual((answer["ok"], answer["message"]), (False, f"Heizpläne gesendet an Diele und Bad. {words}"))
        self.assertEqual((self.sets(SECOND), self.outdated()), ([], ["Keller", "Wohnzimmer"]))
        self.assertEqual(self.listed(SECOND), (False, (False, words)))
        text = self.refused(400, lambda: self.service.send_plan(self.keller))   # at the room itself: in its own words
        self.assertTrue(text.endswith("zusammenlegen – nichts wurde gesendet."), text)

    def test_the_same_trouble_is_said_once(self):
        with mock.patch.object(trv.Thermostat, "write_plan", side_effect=DeviceError("schläft")), \
                mock.patch.object(w600.Thermostat, "write_plan", side_effect=DeviceError("schläft")):
            answer = self.service.send_all_plans()
        self.assertEqual(answer["message"], "Heizplan gesendet an Diele. Nicht geklappt bei „Fenster“, „Aqara“ und "
                                            "„Kellerthermostat“: schläft.")

    def test_nothing_to_send(self):
        for room in (self.diele, self.bad, self.keller):
            self.service.update_room(room, {"plan": None})
        words = "Es gibt noch keinen Raum mit Heizung und Heizplan – unter „Räume“ einen zuordnen."
        self.assertEqual(self.refused(409, self.service.send_all_plans), words)   # only the empty Wohnzimmer has one
        self.service.set_inactive(SPARE, {"on": True})
        self.assertEqual(self.refused(409, self.service.send_all_plans), words)   # that is not why
        self.service.set_inactive(SPARE, {"on": False})
        self.service.update_room(self.arbeit, {"plan": self.warm})
        self.assertEqual(self.service.send_all_plans()["message"], "Heizplan gesendet an Arbeitszimmer.")
        self.conf.write_text(f"127.0.0.1:{self.spare.port}\n")   # no token: only to look at
        self.service = self.make_service()
        self.assertEqual(self.refused(409, self.service.send_all_plans), words)


class ListTest(Base):
    """What the list on „Heizpläne“ says of a heater, apart from the sending itself."""

    def test_the_plan_changes_afterwards(self):
        self.service.send_all_plans()
        self.service.update_plan(self.warm, {"name": "Warm", "days": week(day(17, 23))})
        self.assertEqual([self.listed(i)[0] for i in (AERO, SONOFF, AQARA, SECOND)], [False, False, False, True])
        self.assertEqual(self.listed(AERO)[1], (True, "übertragen, auf Automatik gestellt"))   # when it got the one before
        self.service.update_plan(self.warm, {"name": "Warm", "days": week(day(17, 22))})   # as it was: it has it
        self.assertEqual(self.listed(AERO)[0], True)

    def test_moved_to_another_room(self):
        """It takes the plan of its new room – and back in the old one it does not have that one's any more."""
        self.service.send_all_plans()
        self.service.update_room(self.diele, {"heaters": [AERO, SECOND]})
        self.assertEqual((self.listed(SECOND)[0], self.outdated()), (False, ["Diele", "Wohnzimmer"]))   # the Keller is empty
        self.service.send_plan(self.diele)
        self.assertEqual((self.listed(SECOND)[0], self.heater(SECOND)["setpoint"]), (True, 22.0))
        self.service.update_room(self.keller, {"heaters": [SECOND]})
        self.assertEqual((self.listed(SECOND)[0], self.listed(AERO)[0], self.outdated()),
                         (False, True, ["Keller", "Wohnzimmer"]))

    def test_sent_before_0_5_39(self):
        """Then only the room knows when, and very old records only whether all of them got it."""
        self.service.send_all_plans()
        with self.service.store.edit() as d:
            for meta in d["heaters"].values():
                meta.pop("plan_sent", None)
        self.assertEqual(self.heater(SECOND)["plan_sent"], {"at": "2026-12-28T10:00:00", "ok": True, "text": None})
        with self.service.store.edit() as d:
            del d["rooms"][self.keller]["sent"]["heaters"]
        self.assertEqual((self.listed(SECOND), self.outdated()), ((True, (True, None)), ["Wohnzimmer"]))
        with self.service.store.edit() as d:
            d["rooms"][self.keller]["sent"]["complete"] = False
        self.assertEqual((self.listed(SECOND), self.outdated()), ((False, None), ["Keller", "Wohnzimmer"]))

    def test_it_is_kept(self):
        self.service.send_all_plans()
        before = [self.listed(i) for i in (AERO, SONOFF, AQARA, SECOND)]
        self.service = self.make_service()
        self.assertEqual([self.listed(i) for i in (AERO, SONOFF, AQARA, SECOND)], before)


class ApiTest(Base):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.service, "127.0.0.1", 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def call(self, method: str, path: str, body=None, expect: int = 200, cookie: str | None = None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_address[1]}{path}", method=method,
                                     data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                status, raw, self.session = res.status, res.read(), (res.headers.get("Set-Cookie") or "").split(";")[0]
        except urllib.error.HTTPError as err:
            with err:
                status, raw = err.code, err.read()
        self.assertEqual(status, expect, raw)
        return json.loads(raw)

    def test_with_and_without_a_pin(self):
        answer = self.call("POST", "/api/plans/send")
        self.assertEqual((answer["ok"], answer["message"]), (True, "Heizpläne gesendet an Diele, Bad und Keller."))
        self.assertEqual(self.call("POST", f"/api/heaters/{AERO}/inactive", {"on": True})["message"],
                         "„Radiator“ ist jetzt inaktiv.")
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        mine = self.session
        self.assertTrue(self.call("POST", "/api/plans/send", expect=403)["pin_required"])
        self.assertTrue(self.call("POST", f"/api/heaters/{AERO}/inactive", {"on": False}, expect=403)["pin_required"])
        self.assertTrue(self.heater(AERO)["inactive"])
        self.call("POST", f"/api/heaters/{AERO}/inactive", {"on": False}, cookie=mine)
        self.assertIsNone(self.heater(AERO)["inactive"])
        self.assertTrue(self.call("POST", "/api/plans/send", cookie=mine)["ok"])


if __name__ == "__main__":
    unittest.main()
