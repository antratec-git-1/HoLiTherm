"""Tests for „inaktiv“ (Service.set_inactive): a heater that is not in use keeps its name, room and settings, but gets nothing
from the app any more – no plan, no temperature, nothing the app does by itself – and nobody is told that it does not answer.

Simulated heaters, thermostats and sensors only (tests/fake_heater.py, fake_mqtt.py); the clock is put forward.
"""
from __future__ import annotations

import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import run  # noqa: E402
import test_aftercare  # noqa: E402
import test_korrektur  # noqa: E402
import test_senden  # noqa: E402
import test_w600  # noqa: E402
from heizapp import korrektur  # noqa: E402
from heizapp.service import AFTERCARE, RESTING_LOOK, SILENT_AFTER, Service  # noqa: E402
from test_korrektur import HERE, SONOFF as TRV  # noqa: E402
from test_senden import AERO, AQARA, SECOND, SONOFF, SPARE, until  # noqa: E402


def rest(service: Service, *ids: str, on: bool = True, **more) -> str:
    return [service.set_inactive(i, {"on": on, **more})["message"] for i in ids][-1]


class NotInUseTest(test_senden.Base):
    """Mostly the AeroFlow in the Diele and the one in the Arbeitszimmer, a room without a plan (see test_senden.Base)."""

    def writes(self) -> int:
        return len(self.aero.writes) + len(self.spare.writes)

    def test_plans_go_past_it(self):
        self.aero.online = self.spare.online = False   # no power
        self.assertEqual(rest(self.service, AERO), "„Radiator“ ist jetzt inaktiv.")
        rest(self.service, SPARE)
        with self.assertLogs("heizapp.service", "INFO") as said:
            answer = self.service.send_all_plans()
        self.assertEqual((answer["ok"], answer["message"]),
                         (True, "Heizpläne gesendet an Bad und Keller. Inaktiv: „Radiator“ und „Reserve“."))
        self.assertEqual({r["heater"] for r in answer["results"]}, {SONOFF, AQARA, SECOND})
        line = next(x for x in said.output if "Alle Heizpläne senden" in x)
        self.assertRegex(line, r"senden: Bad, Keller · inaktiv, bekommt nichts: Radiator \(127\.0\.0\.1.*\), Reserve \(")
        self.assertEqual((self.writes(), self.outdated()), (0, ["Wohnzimmer"]))   # nobody waits for the Diele
        self.assertEqual([self.heater(i)["inactive"] for i in (AERO, SPARE, SONOFF)], ["2026-12-28T10:00:00"] * 2 + [None])
        self.assertEqual(self.listed(AERO), (False, None))

    def test_in_a_room_with_another_one(self):
        rest(self.service, AQARA)
        before = len(self.sets(AQARA))
        self.assertEqual(self.results(self.service.set_setpoint("room", self.bad, 19)),
                         {"Fenster": (True, "Solltemperatur 19 °C")})
        self.assertEqual([r["name"] for r in self.service.send_plan(self.bad)["results"]], ["Fenster"])
        self.assertEqual((len(self.sets(AQARA)), "Bad" in self.outdated()), (before, False))   # the one in use has it: enough
        self.assertEqual(rest(self.service, AQARA, on=False), "„Aqara“ ist wieder aktiv.")
        self.assertIn("Bad", self.outdated())   # now it misses the plan
        self.assertEqual({r["name"] for r in self.service.send_plan(self.bad)["results"]}, {"Fenster", "Aqara"})
        self.assertNotIn("Bad", self.outdated())

    def test_nothing_else_in_the_room(self):
        rest(self.service, AERO)
        for do in (lambda: self.service.set_mode("room", self.diele, "auto"), lambda: self.service.send_plan(self.diele),
                   lambda: self.service.set_setpoint("room", self.diele, 20)):
            self.assertEqual(self.refused(409, do),
                             "Diele: Die Heizung ist inaktiv. Ändern lässt sich das unter Einrichtung › Geräte.")
        rest(self.service, SONOFF, AQARA)
        self.assertIn("Bad: Die Heizungen sind inaktiv.", self.refused(409, lambda: self.service.send_plan(self.bad)))
        self.assertIn("noch keine Heizung zugeordnet", self.refused(400, lambda: self.service.send_plan(self.wohn)))
        self.assertEqual((self.writes(), self.sets(SONOFF), self.sets(AQARA)), (0, [], []))

    def test_only_inactive_ones_have_a_plan(self):
        rest(self.service, AERO, SONOFF, AQARA, SECOND)
        self.assertEqual(self.refused(409, self.service.send_all_plans),
                         "Alle Heizungen mit Heizplan sind inaktiv, es gibt nichts zu senden.")
        self.assertEqual(self.outdated(), ["Wohnzimmer"])

    def test_nothing_else_reaches_it(self):
        self.z2m.report(SONOFF, update={"state": "available", "installed_version": 4353, "latest_version": 4354})
        rest(self.service, AERO, SONOFF, AQARA)
        for do in (lambda: self.service.set_setpoint("heater", AERO, 20), lambda: self.service.set_mode("heater", SONOFF, "off"),
                   lambda: self.service.sync_clocks(heater_id=AERO), lambda: self.service.calibrate(AERO, {"correction": 0.5}),
                   lambda: self.service.set_regulation(SONOFF, {"mode": "gleich"}),
                   lambda: self.service.set_regulation(AQARA, {"mode": "gleich"}),
                   lambda: self.service.update_firmware(SONOFF), lambda: self.service.calibrate_valve(AQARA),
                   lambda: self.service.set_temp_source(AQARA, {"room": True})):
            self.assertRegex(self.refused(409, do), "^„(Radiator|Fenster|Aqara)“ ist inaktiv. Ändern lässt sich das unter "
                                                    "Einrichtung › Geräte.$")
        self.assertEqual((self.writes(), self.sets(SONOFF), self.sets(AQARA)), (0, [], []))
        self.service.update_heater(SONOFF, {"name": "Lager"})   # this concerns only the app
        self.assertEqual(self.heater(SONOFF)["name"], "Lager")

    def test_no_comparison_with_a_pill(self):
        """A calibration run waits for calm minutes of the AeroFlow in the Pill's room."""
        with self.service.store.edit() as d:
            d["sensors"]["pill-100"] = {"name": "Regal", "room": self.diele, "pill": "shellypill-0a1b2c3d4e5f"}
        rest(self.service, AERO)
        self.assertEqual(self.refused(409, lambda: self.service.start_calibration("pill-100", {})),
                         "Die Heizung in diesem Raum ist inaktiv.")

    def test_clocks_and_the_search_in_the_network(self):
        calls = []
        self.service._scan_targets = lambda nets: calls.append(1) or []
        rest(self.service, AERO)
        self.assertEqual([r["heater"] for r in self.service.sync_clocks()["results"]], [SPARE])
        self.aero.online = False
        self.service._entry(AERO).looked = float("-inf")
        self.service.poll_all()
        self.service._entry(AERO).offline_since -= 3600
        self.service._heal()
        self.assertEqual(calls, [])
        rest(self.service, AERO, on=False)
        until(lambda: self.service._entry(AERO).reported is False)
        self.service._entry(AERO).offline_since -= 3600
        self.service._heal()
        self.assertEqual(calls, [1])

    def test_nobody_misses_it(self):
        self.aero.online = False
        with self.assertLogs("heizapp.service", "WARNING") as said:
            self.service.poll_all()
        self.assertIn("Heizung Radiator", said.output[0])
        self.service._entry(AERO).offline_since -= SILENT_AFTER
        self.assertTrue(self.heater(AERO)["silent"])   # the start picture: „Keine Antwort“
        rest(self.service, AERO)
        self.assertFalse(self.heater(AERO)["silent"])
        self.spare.online = False
        rest(self.service, SPARE)
        with self.assertNoLogs("heizapp.service", "WARNING"):   # it was still there when it became inactive
            for _ in range(3):
                for e in self.service.entries:
                    e.looked = float("-inf")
                self.service.poll_all()
        self.assertFalse(self.heater(SPARE)["online"])
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.service.log_summary()
        self.assertRegex(said.output[0], "Stand: Radiator inaktiv · Reserve inaktiv · ")
        for ident, name in ((AERO, "Radiator"), (SPARE, "Reserve")):   # in use again and still silent: now it is said, too
            self.service._entry(ident).offline_since -= 3600
            with self.assertLogs("heizapp.service", "WARNING") as said:
                rest(self.service, ident, on=False)
                until(lambda: self.service._entry(ident).reported is False)
            self.assertIn(f"Heizung {name}", said.output[0])
            self.assertFalse(self.heater(ident)["silent"])   # it may just have got its power back
            self.service._entry(ident).offline_since -= SILENT_AFTER
            self.assertTrue(self.heater(ident)["silent"])

    def test_ok_on_the_notice_does_not_last(self):
        """„OK“ on „Keine Antwort“ holds until the heater answers – or was not in use meanwhile."""
        self.aero.online = False
        self.service.poll_all()
        self.service._entry(AERO).offline_since -= SILENT_AFTER
        self.service.silent_ok(AERO)
        self.assertFalse(self.heater(AERO)["silent"])
        rest(self.service, AERO)
        rest(self.service, AERO, on=False)
        self.service._entry(AERO).offline_since -= SILENT_AFTER
        self.assertTrue(self.heater(AERO)["silent"])

    def test_without_power_it_is_asked_only_now_and_then(self):
        """Each question without an answer takes some seconds, and every look at the others would wait for it."""
        rest(self.service, AERO)
        self.service._entry(AERO).looked = time.monotonic() - RESTING_LOOK
        counts = []
        for _ in range(3):
            self.service.poll_all()
            counts.append([self.service._entry(i).polls for i in (AERO, SPARE)])
        self.assertEqual([[b - a for a, b in zip(counts[0], x)] for x in counts], [[0, 0], [0, 1], [0, 2]])
        self.service._entry(AERO).looked -= RESTING_LOOK
        self.service.poll_all()
        self.assertEqual(self.service._entry(AERO).polls, counts[0][0] + 1)   # so the page knows whether it has power again

    def test_switched_off_first(self):
        self.service.send_all_plans()
        self.assertEqual(rest(self.service, SONOFF, off=True), "„Fenster“ ist jetzt inaktiv.")
        h = self.heater(SONOFF)
        self.assertEqual((h["mode"], bool(h["inactive"])), ("off", True))
        self.assertEqual(rest(self.service, SECOND), "„Kellerthermostat“ ist jetzt inaktiv.")   # left as it is
        self.assertEqual(self.heater(SECOND)["mode"], "auto")
        days = sorted({datetime.fromtimestamp(time.time() - x).date() for x in (0, 60)})
        self.assertEqual([[s["text"] for d in days for s in self.service.history.steps(d, i)][-1] for i in (SONOFF, SECOND)],
                         ["Inaktiv gesetzt"] * 2)
        self.aero.online = False
        self.assertRegex(self.refused(502, lambda: self.service.set_inactive(AERO, {"on": True, "off": True})),
                         "^„Radiator“ ließ sich nicht ausschalten: .*keine Antwort$")
        self.assertIsNone(self.heater(AERO)["inactive"])   # else it would heat on, and nobody knew

    def test_not_in_the_middle_of_full_power(self):
        """With a W600 the app ends it: it would heat for ever."""
        for ident in (AERO, SONOFF, AQARA):
            self.service.set_mode("heater", ident, "boost", 30)
            self.assertIn("heizt gerade mit voller Kraft", self.refused(409, lambda: rest(self.service, ident)))
            self.assertIsNone(self.heater(ident)["inactive"])
            rest(self.service, ident, off=True)
            self.assertTrue(self.heater(ident)["inactive"])
        self.assertEqual([self.heater(i)["mode"] for i in (SONOFF, AQARA)], ["off", "off"])

    def test_not_during_a_firmware_update(self):
        with mock.patch.object(Service, "_updating", return_value=True):
            self.assertIn("Gerade wird die Firmware eingespielt", self.refused(409, lambda: rest(self.service, SONOFF)))
            rest(self.service, AERO)   # an AeroFlow gets none

    def test_twice_and_wrong(self):
        self.assertEqual(rest(self.service, AERO, on=False), "„Radiator“ ist schon aktiv.")
        rest(self.service, AERO)
        self.clock += timedelta(hours=1)
        self.assertEqual(rest(self.service, AERO), "„Radiator“ ist schon inaktiv.")
        self.assertEqual(self.heater(AERO)["inactive"], "2026-12-28T10:00:00")   # since the first time
        for body in ({}, {"on": None}, {"on": 1}, [], None):
            self.assertEqual(self.refused(400, lambda: self.service.set_inactive(AERO, body)), "Ungültige Anfrage.")
        self.assertEqual(self.refused(404, lambda: rest(self.service, "weg")), "Heizung nicht gefunden")

    def test_after_a_restart(self):
        rest(self.service, AERO)
        self.service = self.make_service()
        self.assertEqual([bool(self.heater(i)["inactive"]) for i in (AERO, SPARE)], [True, False])
        other = mock.Mock(supported=False, installed={"commit": None, "installed": None}, status=lambda: None)
        other.syslog.supported = other.backups.supported = False
        with self.assertLogs("heizapp", "INFO") as said:
            run.describe(self.service, *[other] * 5, None)
        lines = [x for x in said.output if "Radiator" in x or "Reserve" in x]
        self.assertEqual([x.endswith(", inaktiv") for x in lines], [True, False], lines)

    def test_active_again(self):
        """It is asked at once, not only at the next look – and what it had stays."""
        rest(self.service, AERO)
        self.aero.values["room_temp"] = 188
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.assertEqual(rest(self.service, AERO, on=False), "„Radiator“ ist wieder aktiv.")
        self.assertRegex(said.output[0], r"Heizung Radiator \(.*\): Wieder aktiv$")
        until(lambda: self.heater(AERO)["room_temp"] == 18.8)
        h = self.heater(AERO)
        self.assertEqual((h["inactive"], h["name"], h["room"]), (None, "Radiator", self.diele))
        self.assertEqual(self.service.send_all_plans()["message"], "Heizpläne gesendet an Diele, Bad und Keller.")


class ByItselfTest(test_korrektur.Base):
    """What the app does at a thermostat by itself rests with it, and goes on afterwards."""

    def count(self) -> int:
        return len(self.commands("set", TRV))

    def test_gleichmaessig(self):
        self.service.set_regulation(TRV, {"mode": "gleich"})
        self.service._steady_tick()
        until(lambda: not self.service._steady[TRV].busy)
        rest(self.service, TRV)
        before = self.count()
        self.say(TRV, local_temperature=18.0)   # much too cold
        for _ in range(10):
            self.minute()
            self.service._steady_tick()
        self.assertEqual((self.count(), self.service._steady), (before, {}))
        self.assertTrue(self.kept()["gleich"]["on"])   # it is only not in use
        rest(self.service, TRV, on=False)
        self.say(TRV)
        self.minute()
        self.service._steady_tick()
        until(lambda: self.count() > before)

    def test_a_valve_that_is_just_being_set(self):
        """The app was about to turn the valve when it became inactive: it is left alone."""
        self.service.set_regulation(TRV, {"mode": "gleich"})
        before, e = self.count(), self.service._entry(TRV)
        s = self.service._steady[TRV]
        with self.service.store.edit() as d:
            d["heaters"][TRV]["inactive"] = "2026-12-28T10:00:00"
        self.service._steady_write(e, s, 100, 60)
        self.assertEqual(self.count(), before)

    def test_following_a_room_sensor(self):
        with mock.patch.object(korrektur, "ENOUGH", 3):
            self.warm()
            self.service.calibrate(TRV, {"sensor": HERE, "laufend": True})
            self.minute(30)
            self.later(3700)
            self.minute()
            self.assertEqual(self.corrections(), [-1.0])
            rest(self.service, TRV)
            self.say(HERE, temperature=19.0)
            for _ in range(3):
                self.later(3700)
                self.minute(5)
            self.assertEqual((self.corrections(), self.service._follow), ([-1.0], {}))
            rest(self.service, TRV, on=False)
            for _ in range(3):
                self.later(3700)
                self.minute(5)
            self.assertGreater(len(self.corrections()), 1)

    def test_a_calibration_that_waits(self):
        self.service.calibrate(TRV, {"sensor": HERE})
        self.assertTrue(self.heater()["later"])
        rest(self.service, TRV)
        self.warm()
        self.minute(30)
        self.assertEqual((self.corrections(), self.service._later), ([], {}))
        rest(self.service, TRV, on=False)
        self.minute(35)
        self.assertEqual(self.corrections(), [-1.0])

    def test_ending_one_works_all_the_same(self):
        self.service.calibrate(TRV, {"sensor": HERE})
        rest(self.service, TRV)
        self.service.calibrate(TRV, {"laufend": False})
        rest(self.service, TRV, on=False)
        self.warm()
        self.minute(35)
        self.assertEqual((self.heater()["later"], self.corrections()), (None, []))

    def test_a_calibration_on_its_way(self):
        self.service.calibrate(TRV, {"sensor": HERE})
        kept = self.kept()["korrektur"]
        rest(self.service, TRV)
        e = self.service._entry(TRV)
        self.assertEqual(self.service._calibrate(e, {}, HERE, False, (21.5, 20.5), waited=kept), {})
        self.assertEqual(self.corrections(), [])

    def test_it_does_not_get_warm(self):
        """The valve open for hours and no warmth: at a thermostat in the drawer that is no news."""
        def hours(n: float) -> None:
            for i in range(round(n * 60)):
                if i % 15 == 0:
                    self.say(TRV)
                self.minute()
                self.service._cold_tick()

        self.say(TRV, local_temperature=18.0, running_state="heat")
        hours(3.2)
        ids = lambda: [n["id"] for n in self.service.state()["notices"]]   # noqa: E731
        self.assertEqual(ids(), ["kalt"])
        rest(self.service, TRV)
        self.assertEqual((ids(), self.heater()["cold"]), ([], None))
        hours(3.2)
        self.assertEqual(ids(), [])


class W600Test(test_w600.Base):
    """The app switches by the plan for a W600 the plan does not fit on (six temperatures)."""

    def test_its_plan_rests(self):
        self.service.send_plan(self.planned(test_w600.BUNT))
        rest(self.service, test_w600.IEEE)
        before, asked = len(self.sets()), len(self.gets())
        self.clock = test_w600.MONDAY.replace(hour=6, minute=0)
        self.look(time.time() + 3600)
        self.assertEqual((len(self.sets()), len(self.gets())), (before, asked))   # nor is it asked for its valve
        rest(self.service, test_w600.IEEE, on=False)
        self.look()
        self.assertEqual(self.sets()[-1], {"occupied_heating_setpoint": 22})   # what holds by now


class AftercareTest(test_aftercare.Base):
    """Zigbee starts anew, and a thermostat does not speak again: said – unless it is not in use."""

    TRV = test_aftercare.TRV

    def test_nobody_waits_for_it(self):
        rest(self.service, self.TRV)
        self.restart(watched=2)   # the two sensors
        self.report(test_aftercare.SML)
        self.travel(AFTERCARE + 60)
        with self.assertLogs("heizapp", "WARNING") as said:
            self.service._aftercare_check()
        self.assertEqual(len(said.output), 1, said.output)   # only the room sensor
        self.assertEqual([n["device"] for n in self.notices()], [test_aftercare.SNZB])

    def test_the_notice_goes(self):
        self.restart(watched=3)
        self.report(test_aftercare.SNZB, test_aftercare.SML)
        self.travel(AFTERCARE + 60)
        self.service._aftercare_check()
        self.assertEqual([n["device"] for n in self.notices()], [self.TRV])
        rest(self.service, self.TRV)
        self.assertEqual(self.notices(), [])   # at once
        rest(self.service, self.TRV, on=False)
        self.service._aftercare_check()
        self.assertEqual(self.notices(), [])   # that was then

    def test_while_it_waits(self):
        self.restart(watched=3)
        self.report(test_aftercare.SNZB, test_aftercare.SML)
        rest(self.service, self.TRV)
        self.travel(AFTERCARE + 60)
        self.service._aftercare_check()
        self.assertEqual((self.notices(), self.service._care_pending, self.service._care_lost), ([], {}, {}))


if __name__ == "__main__":
    unittest.main()
