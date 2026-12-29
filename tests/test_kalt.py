"""Tests for „es wird nicht wärmer“ and „kühler als eingestellt“ (heizapp.kalt): the rules alone, a calculated room without warm
water, and the app with simulated thermostats and room sensors – notices, „OK“, Verlauf, protocol and the interface.

Nothing here has seen a real heating fail. What the rules would have said about the real thermostats was looked up in their
recordings from 25.11. to 27.12.2026: „es wird nicht wärmer“ once, on the day a W600 was put on a radiator.
"""
from __future__ import annotations

import json
import math
import random
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from datetime import time as clock
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from fake_mqtt import thermostat, trv_state  # noqa: E402
from heizapp import kalt, korrektur, valve, w600  # noqa: E402
from heizapp.coap import CoapError  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from test_korrektur import HERE, SONOFF, THERE, W600, Base, until  # noqa: E402

HOUR = 60   # looks, one a minute
SECOND = "0xa4c138000000aa02"   # another SONOFF


class Looks:
    """One look a minute at a thermostat: the temperatures (°C) as numbers or as functions of the minute."""

    def __init__(self):
        self.cold, self.minute = kalt.Cold(), 0

    def go(self, minutes: int, temp=19.0, setpoint=21.0, is_open=True, room=None, corr=0.0, off=False) -> str | None:
        for i in range(minutes):
            t, r = (x(i) if callable(x) else x for x in (temp, room))
            self.cold.look(self.minute * 60.0, None if t is None else round(t * 10), round(corr * 10), round(setpoint * 10),
                           is_open, r, off)
            self.minute += 1
        return self.cold.wrong


class OpenInVainTest(unittest.TestCase):
    """The valve is open, and it does not get warmer."""

    def setUp(self):
        self.x = Looks()

    def test_three_hours(self):
        self.assertIsNone(self.x.go(30, 21.2))   # warm enough
        self.assertIsNone(self.x.go(3 * HOUR))
        self.assertEqual(self.x.go(1), "offen")
        self.assertEqual(self.x.cold.since, 30 * 60.0)   # since it is too cold with an open valve
        self.assertEqual((self.x.go(5 * HOUR), self.x.cold.since), ("offen", 30 * 60.0))

    def test_it_does_get_warmer(self):
        self.assertIsNone(self.x.go(9 * HOUR, lambda i: 16 + i / 60 * .12, 21))   # slowly, but it does: 0.36 °C in three hours
        self.assertEqual(Looks().go(9 * HOUR, lambda i: 16 + i / 60 * .05, 21), "offen")

    def test_the_warm_water_comes_later_than_the_plan(self):
        """At six the plan raises, the heating of the house starts more than two hours later."""
        self.assertIsNone(self.x.go(8 * HOUR, 17, 17))
        self.assertIsNone(self.x.go(170, 17, 24))
        self.assertIsNone(self.x.go(4 * HOUR, lambda i: min(24, 17 + i * .03), 24))

    def test_warm_enough(self):
        self.assertIsNone(self.x.go(9 * HOUR, 20.1, 21))   # 0.9 °C too cool: no reason to worry anyone
        self.assertEqual(self.x.go(3 * HOUR + 1, 20.0, 21), "offen")
        self.assertEqual(self.x.go(10, 20.2, 21), "offen")
        self.assertIsNone(self.x.go(1, 20.5, 21))   # near enough
        self.assertIsNone(self.x.go(3 * HOUR, 20.0, 21))   # from the beginning
        self.assertEqual(self.x.go(1, 20.0, 21), "offen")
        self.assertEqual(self.x.cold.since, (self.x.minute - 3 * HOUR - 1) * 60.0)

    def test_the_valve(self):
        self.assertIsNone(self.x.go(9 * HOUR, is_open=False))
        self.assertIsNone(self.x.go(9 * HOUR, is_open=None))   # it never said
        self.assertIsNone(self.x.go(2 * HOUR))
        self.assertIsNone(self.x.go(30, is_open=None))         # for a moment it does not say: it goes on
        self.assertEqual(self.x.go(31), "offen")
        self.assertIsNone(self.x.go(1, is_open=False))
        self.assertIsNone(self.x.go(3 * HOUR))
        self.assertEqual(self.x.go(1), "offen")

    def test_a_window_opened_for_a_moment(self):
        """The room gets colder and as warm again as before: that is no warm water."""
        dip = lambda i: 19 - .8 * math.exp(-((i - 60) / 12) ** 2)   # noqa: E731
        self.assertIsNone(self.x.go(3 * HOUR, dip))
        self.assertEqual(self.x.go(1), "offen")

    def test_the_warm_water_is_back(self):
        self.assertEqual(self.x.go(5 * HOUR, lambda i: 20 - i / 60 * .4), "offen")   # down to 18 °C
        self.x.cold.seen = True
        self.assertIsNone(self.x.go(20, lambda i: 18 + i * .02))
        self.assertTrue(self.x.cold.seen)
        self.assertIsNone(self.x.go(3 * HOUR, lambda i: min(21, 18.4 + i * .02)))
        self.assertFalse(self.x.cold.seen)   # it was warm: the next time it is said again

    def test_just_beginning(self):
        """No warm water for almost three hours, then it comes: not said, although it is still colder than at the beginning."""
        self.assertIsNone(self.x.go(170, lambda i: 20 - i / 60 * .8))
        self.assertIsNone(self.x.go(4 * HOUR, lambda i: min(20.8, 17.7 + i * .02)))

    def test_what_does_not_count(self):
        self.assertIsNone(self.x.go(9 * HOUR, off=True))
        for i in range(3):   # a window, a boost: from the beginning each time
            self.assertIsNone(self.x.go(170))
            self.assertIsNone(self.x.go(5, off=True))
        self.assertEqual(self.x.go(3 * HOUR + 1), "offen")
        self.assertEqual(self.x.go(14, None), "offen")   # it says nothing for a moment …
        self.assertIsNone(self.x.go(2, None))            # … for longer: nobody knows
        self.x.minute += 60   # the app stood still
        self.assertIsNone(self.x.go(3 * HOUR))
        self.assertEqual(self.x.go(1), "offen")

    def test_another_correction_is_no_warmth(self):
        self.assertIsNone(self.x.go(2 * HOUR, 18, 21))
        self.assertIsNone(self.x.go(HOUR, 19, 21, corr=1.0))
        self.assertEqual(self.x.go(1, 19, 21, corr=1.0), "offen")


class CoolerThanSetTest(unittest.TestCase):
    """The thermostat is content, the room is not warm."""

    def setUp(self):
        self.x = Looks()

    def test_three_hours(self):
        self.assertIsNone(self.x.go(2 * HOUR + 45, 24.1, 24, False, 23.1))
        self.assertEqual(self.x.go(15, 24.1, 24, False, lambda i: 23.1 + i / 100), "kuehl")
        self.assertAlmostEqual(self.x.cold.room, 23.1, 1)   # on average
        self.assertIsNone(self.x.go(1, 24.1, 17, False, 23.1))   # the night

    def test_what_does_not_count(self):
        self.assertIsNone(self.x.go(2 * HOUR + 45, 24.1, 24, False, 23.1))
        self.assertIsNone(self.x.go(HOUR, 24.1, 24, False, 24.0))   # it has just got warm
        self.assertIsNone(self.x.go(2 * HOUR, 24.1, 24, False, 23.1))
        self.assertIsNone(self.x.go(5, 24.1, 24, False, 23.1, off=True))   # a window: from the beginning
        self.assertIsNone(self.x.go(2 * HOUR + 45, 24.1, 24, False, 23.1))
        self.assertEqual(self.x.go(15, 24.1, 24, False, 23.1), "kuehl")

    def test_nothing_wrong(self):
        for name, a in {"a little cooler": (24.1, 24, False, 23.5), "no room sensor": (24.1, 24, False, None),
                        "the thermostat knows and heats": (23.3, 24, True, 22.8), "it knows, too": (23.2, 24, False, 22.5),
                        "both say the same, a little less than set": (23.6, 24, False, 23.2)}.items():
            with self.subTest(name):
                self.assertIsNone(Looks().go(9 * HOUR, *a))

    def test_it_stays_for_a_while(self):
        self.assertEqual(self.x.go(3 * HOUR, 24, 24, False, 23), "kuehl")
        self.assertEqual(self.x.go(HOUR, 24, 24, False, 24), "kuehl")   # on average it is still too cool
        self.assertIsNone(self.x.go(HOUR, 24, 24, False, 24))
        self.assertIsNone(self.x.go(HOUR, 24, 24, False, 23.5))

    def test_calibrated(self):
        self.assertEqual(self.x.go(3 * HOUR, 24, 24, False, 23), "kuehl")
        self.assertIsNone(self.x.go(1, 23, 24, True, 23, corr=-1.0))
        self.assertIsNone(self.x.go(3 * HOUR, lambda i: min(24, 23 + i * .02), 24, True, lambda i: min(24, 23 + i * .02), -1.0))

    def test_the_sensor_says_something_now_and_then(self):
        self.assertEqual(self.x.go(3 * HOUR, 24, 24, False, lambda i: None if i % 4 == 0 else 23), "kuehl")
        self.assertIsNone(Looks().go(9 * HOUR, 24, 24, False, lambda i: None if i % 4 else 23))   # too seldom

    def test_first_the_warm_water(self):
        """Too cold everywhere, and the valve is open: calibrating would not help."""
        self.assertEqual(self.x.go(9 * HOUR, 21, 24, True, 20), "offen")


class RoomTest(unittest.TestCase):
    """The calculated room of tests/test_valve.py (after the recordings of two real thermostats) with „Gleichmäßig“ and as from
    the factory: three days, 24 °C by day and 17 °C by night, and warm water until some moment."""

    def run_days(self, steady: bool, seed: int, ends: float, colder: float = 0) -> list[tuple[float, str | None]]:
        """(hour since the beginning, wrong) whenever it changes; ends: the hour in which the warm water stops."""
        rnd, s, c = random.Random(seed), valve.Steady({"240": 10, "170": 5}, 25), kalt.Cold()
        radiator, air, walls, shown, known, asked = 26.0, 22.0, 22.0, 22.0, None, 0.0
        heating, idle, motor, said = False, 5 if steady else 0, 5, []
        for i in range(3 * 1440 * 4):   # 15 s each, everything in minutes
            t = i / 4
            hour, setpoint = t / 60 % 24, 24.0 if 6 <= t / 60 % 24 < 22 else 17.0
            if t % 30 == 0:
                sun = max(0.0, rnd.gauss(0, 1)) * (1.8 if 9 <= hour < 15 else 0.6 if 15 <= hour < 22 else 0)
                water = min(1.15, max(0.3, rnd.gauss(0.95, 0.22))) if t < ends * 60 else 0
                airing = t + 12 if 7 <= hour < 21 and rnd.random() < 0.02 else 0
            seen = round(shown, 1)
            heating = seen < setpoint if heating else seen <= setpoint - 1
            if known is None or abs(seen - known) >= 0.5 or t - asked >= 5:
                known, asked = seen, t
            if steady:
                s.look(t * 60, round(known * 10), round(setpoint * 10), heating)
                idle = s.opening()
            motor = (s.heats() if steady else 100) if heating else idle
            flow = water * 4 * (1 - math.exp((4.5 - motor) / 3)) if motor > 4.5 else 0
            outside = 4 - colder + 3 * math.sin((hour - 9) / 24 * 2 * math.pi)
            warmth = radiator - air
            radiator += (flow * (50 - radiator) - warmth) / 45 / 4
            shown += (air + 0.12 * warmth - 0.7 - shown) / 10 / 4
            air, walls = (air + (warmth + sun - 4.2 * (air - walls) - (3.5 if t < airing else 0.5) * (air - outside)) / 370 / 4,
                          walls + (4.2 * (air - walls) - 0.113 * (walls - outside)) / 9000 / 4)
            if i % 4 == 0:
                c.look(t * 60, round(known * 10), 0, round(setpoint * 10), motor >= kalt.OPEN)
                if c.wrong != (said[-1][1] if said else None):
                    said.append((t / 60, c.wrong))
        return said

    def test_the_heating_works(self):
        for steady in (True, False):
            for colder in (0, 10):
                for seed in (1, 2):
                    with self.subTest(steady=steady, colder=colder, seed=seed):
                        self.assertEqual(self.run_days(steady, seed, 99, colder), [])

    def test_no_warm_water(self):
        """From two o'clock in the afternoon – or from midnight: it is said by the evening, or in the morning."""
        for steady in (True, False):
            for seed in (1, 2):
                for ends, latest in ((24 + 14, 24 + 19), (24, 24 + 11)):
                    with self.subTest(steady=steady, seed=seed, ends=ends):
                        hour, wrong = self.run_days(steady, seed, ends)[0]
                        self.assertEqual(wrong, "offen")
                        self.assertTrue(ends + 2.5 <= hour <= latest, hour)   # it may have been open a little before


class AppTest(Base):
    """In the Bad a SONOFF and a room sensor, in the Diele a W600 (see test_korrektur.Base); here one more SONOFF, in no room.
    It begins at eight in the morning: what the app says about a time depends on whether it was today."""

    def setUp(self):
        super().setUp()
        self.z2m.states[SECOND] = trv_state(temperature=21.5)
        self.z2m.devices.append(thermostat(SECOND))
        self.z2m._devices()
        self.z2m._values(SECOND)
        until(lambda: (self.net.thermostat(SECOND) or {}).get("values"))
        self.opening = 0   # what the W600 answered to the app's last question: how far its valve is open
        patcher = mock.patch.object(w600.Thermostat, "opening", lambda _: self.opening)
        patcher.start()
        self.addCleanup(patcher.stop)
        morning = datetime.combine(datetime.now().date() + timedelta(days=1), clock(8))
        self.later(morning.timestamp() - time.time())
        self.say(SECOND)
        self.minute()

    def hours(self, hours: float) -> None:
        """Minute by minute; every quarter of an hour everything says a word."""
        for i in range(round(hours * 60)):
            if i % 15 == 0:
                for ieee in (SONOFF, SECOND, W600, HERE, THERE):
                    self.say(ieee)
            self.minute()
            self.service._cold_tick()

    def notices(self) -> list[dict]:
        return self.service.state()["notices"]

    def ids(self) -> list[str]:
        return [n["id"] for n in self.notices()]

    def cold(self) -> list:
        return [self.heater(x)["cold"] for x in (SONOFF, SECOND, W600)]

    def test_no_warmer(self):
        self.say(SONOFF, local_temperature=19.5, running_state="heat")
        self.hours(2.9)
        self.assertEqual((self.notices(), self.cold()), ([], [None, None, None]))
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.hours(.2)
        (notice,) = self.notices()
        since = notice["at"][11:16]
        self.assertEqual(notice, {
            "id": "kalt", "at": notice["at"],
            "text": f"Bad: Seit {since} Uhr wird es nicht wärmer, obwohl das Ventil offen ist – 19,5 °C statt 21,0 °C. Ist der "
                    "Heizkörper kalt, bitte nach der Heizung im Haus sehen oder ihn entlüften.",
            "brief": ["Wird nicht wärmer", f"Bad: Ventil offen seit {since} Uhr"]})
        words = f"Seit {since} Uhr wird es nicht wärmer, obwohl das Ventil offen ist"
        self.assertIn(f"WARNING:heizapp.service:Thermostat Thermostat 00CC ({SONOFF}): {words} (19,5 °C, Soll 21,0 °C)",
                      said.output)
        self.assertEqual(self.cold(), ["offen", None, None])
        self.assertEqual(self.steps().count(words), 1)
        self.hours(.5)
        self.assertEqual(self.steps().count(words), 1)   # once
        self.assertEqual(self.service.notice_ok("kalt"), {})
        self.assertEqual((self.notices(), self.cold()[0]), ([], "offen"))
        self.assertIn("gibt es nicht mehr", self.refused(404, lambda: self.service.notice_ok("kalt")))
        self.hours(1)
        self.assertEqual(self.notices(), [])   # someone has seen it
        self.say(SONOFF, local_temperature=19.8)
        self.hours(.1)
        self.assertEqual(self.cold()[0], None)   # a little warmer …
        self.hours(3)
        self.assertEqual((self.cold()[0], self.notices(), self.steps().count(words)), ("offen", [], 1))   # … and no further
        self.say(SONOFF, local_temperature=21.0, running_state="idle")
        self.hours(.1)
        self.assertEqual(self.cold(), [None, None, None])
        self.say(SONOFF, local_temperature=19.5, running_state="heat")
        self.hours(3.1)
        self.assertEqual((self.ids(), self.steps().count(words)), (["kalt"], 1))   # the next time it is said again

    def test_several_at_once(self):
        """Rather the heating of the house than a radiator. The room says enough, unless it does get warmer at another one."""
        self.service.update_room(self.bad, {"heaters": [SONOFF, SECOND]})
        for ieee in (SONOFF, SECOND, W600):
            self.say(ieee, local_temperature=19.0, running_state="heat")
        self.hours(.5)
        self.opening = 40
        self.hours(3.1)
        (notice,) = self.notices()
        since = datetime.fromtimestamp(self.service._cold[W600].since).strftime("%H:%M")   # for all of them it is so since then
        self.assertEqual(notice["text"], f"Bad und Diele: Seit {since} Uhr wird es nicht wärmer, obwohl die Ventile offen sind. "
                                         "Sind die Heizkörper kalt, bitte nach der Heizung im Haus sehen.")
        self.assertEqual(notice["brief"], ["Wird nicht wärmer", f"Bad und Diele: Ventile offen seit {since} Uhr"])
        self.assertEqual(self.cold(), ["offen"] * 3)
        self.say(SONOFF, local_temperature=20.8, running_state="idle")
        self.hours(.1)
        self.assertTrue(self.notices()[0]["text"].startswith("Diele und Thermostat AA02: Seit "), self.notices()[0]["text"])
        self.service.notice_ok("kalt")
        self.say(SONOFF, local_temperature=19.0, running_state="heat")
        self.hours(3.1)
        self.assertTrue(self.notices()[0]["text"].startswith("Thermostat 00CC: Seit "))   # the two others are known

    def test_no_reason_to_worry_anyone(self):
        self.say(SONOFF, local_temperature=19.5, running_state="heat", open_window_detected=True)
        self.say(SECOND, local_temperature=19.5, running_state="heat", temporary_mode_mode="boost", temporary_mode_duration=180)
        self.say(W600, local_temperature=19.5, running_state="heat")   # its valve is closed
        self.hours(1.5)
        self.assertEqual([self.heater(x)["mode"] for x in (SONOFF, SECOND)], ["manual", "boost"])
        self.hours(1.6)
        self.assertEqual((self.notices(), self.cold()), ([], [None, None, None]))
        self.opening = None   # the W600 does not say how far
        self.hours(3.1)
        self.assertIsNone(self.cold()[2])

    def test_sanft(self):
        """A SONOFF that finds its opening itself does not say it – but whether it heats."""
        self.say(SONOFF, local_temperature=19.5, running_state="heat", smart_temperature_control="ON")
        self.hours(3.1)
        self.assertEqual((self.heater()["valve"], self.cold()), (None, ["offen", None, None]))

    def test_silent_since(self):
        self.say(SONOFF, local_temperature=19.5, running_state="heat")
        self.hours(3.1)
        self.assertEqual(self.ids(), ["kalt"])
        e = self.service._entry(SONOFF)
        with mock.patch.object(e.device, "read", side_effect=CoapError("keine Antwort")):
            self.minute()
            self.service._cold_tick()
            self.assertEqual((self.heater()["online"], self.ids(), self.cold()[0]), (False, [], None))
            self.assertEqual(self.service._cold[SONOFF].wrong, "offen")
        self.minute()
        self.assertEqual(self.ids(), ["kalt"])   # for a minute only
        with mock.patch.object(e.device, "read", side_effect=CoapError("keine Antwort")):
            for _ in range(20):
                self.minute()
                self.service._cold_tick()
        self.minute()
        self.assertEqual(self.ids(), [])   # for longer: nobody knows how it was

    def test_a_new_firmware(self):
        self.say(SONOFF, local_temperature=19.5, running_state="heat")
        with mock.patch.object(self.service, "_updating", lambda e: e.id == SONOFF):
            self.hours(3.1)
        self.assertEqual(self.cold(), [None, None, None])

    def test_once_a_minute(self):
        with mock.patch.object(kalt.Cold, "look") as look:
            for seconds, times in ((0, 3), (10, 3), (50, 3), (61, 6)):
                self.service._cold_tick(2e9 + seconds)
                self.assertEqual(look.call_count, times)

    def test_the_app_looks_by_itself(self):
        self.assertEqual(self.service._cold, {})
        self.service.poll_interval = .01
        self.service.start()
        self.addCleanup(self.service.stop)
        until(lambda: len(self.service._cold) == 3)
        self.service.stop()
        self.service.forget_thermostat(SONOFF)
        self.assertNotIn(SONOFF, self.service._cold)

    def test_cooler_than_set(self):
        self.say(HERE, temperature=20.2)   # the thermostat shows 21.5 °C, 21 are set
        self.hours(2.7)
        self.assertEqual(self.notices(), [])
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.hours(.4)
        self.assertEqual(self.notices(), [{
            "id": "kuehl-" + self.bad, "at": None, "room": self.bad,
            "text": "Bad: Laut Raumfühler „Regal“ ist es kühler als eingestellt, im Schnitt der letzten drei Stunden 20,2 °C "
                    "statt 21,0 °C. Das Thermostat misst am Heizkörper zu viel und heizt deshalb zu wenig. Kalibrieren hilft "
                    "(Einrichtung › Geräte).",
            "brief": ["Kühler als eingestellt", "Bad: 20,2 °C statt 21,0 °C. Kalibrieren hilft"]}])
        words = "Kühler als eingestellt: laut Raumfühler im Schnitt 20,2 °C statt 21,0 °C"
        self.assertIn(f"INFO:heizapp.service:Thermostat Thermostat 00CC ({SONOFF}): {words}", said.output)
        self.assertEqual((self.steps().count(words), self.cold()), (1, ["kuehl", None, None]))
        self.service.calibrate(SONOFF, {"sensor": HERE})   # while it waits for the right moment nobody has to be told so
        self.hours(.1)
        self.assertEqual((self.notices(), self.cold(), bool(self.heater()["later"])), ([], ["kuehl", None, None], True))
        self.service.calibrate(SONOFF, {"laufend": False})
        self.assertEqual(len(self.notices()), 1)   # it still holds
        self.service.calibrate(SONOFF, {"sensor": HERE})
        self.warm()
        self.hours(3.1)
        self.assertEqual((self.corrections(), self.notices(), self.cold()), ([-1.2], [], [None, None, None]))

    def test_seen_until_it_is_calibrated(self):
        self.service.update_room(self.bad, {"heaters": [SONOFF, SECOND]})
        self.say(HERE, temperature=20.2)
        self.hours(1)
        self.say(SECOND, local_temperature=21.0)   # it is content a little later
        self.hours(2.1)
        self.assertIn(" Die Thermostate messen am Heizkörper zu viel und heizen deshalb zu wenig. ", self.notices()[0]["text"])
        self.assertEqual(self.service.notice_ok("kuehl-" + self.bad), {})
        self.assertEqual((self.kept()["kuehl_ok"], self.kept(SECOND)["kuehl_ok"], self.notices()), (0, 0, []))
        self.assertIn("gibt es nicht mehr", self.refused(404, lambda: self.service.notice_ok("kuehl-" + self.bad)))
        self.assertEqual(len([x for x in self.steps() if x.startswith("Kühler")]), 1)
        self.service = self.make_service()   # a new start of the app
        self.hours(3.1)
        self.assertEqual((self.notices(), self.cold()), ([], ["kuehl", "kuehl", None]))
        self.assertEqual([x for x in self.steps() if x.startswith("Kühler")], [])   # nothing new
        self.service.calibrate(SECOND, {"correction": 0.4})   # … the wrong way
        self.hours(3.1)
        self.assertIn(" Das Thermostat „Thermostat AA02“ misst am Heizkörper zu viel ", self.notices()[0]["text"])

    def test_which_room_sensor(self):
        """The warmest of the room – or the one by which the thermostat was calibrated."""
        self.service.update_sensor(THERE, {"room": self.bad})   # 22.5 °C
        self.say(HERE, temperature=20.2)
        self.hours(3.1)
        self.assertEqual(self.notices(), [])
        self.warm()
        self.service.calibrate(SONOFF, {"sensor": HERE})
        self.minute(30)
        self.assertEqual(len(self.corrections()), 1)
        self.say(SONOFF, local_temperature=21.0)
        self.say(HERE, temperature=20.0)
        self.hours(3.1)
        self.assertIn("Laut Raumfühler „Regal“", self.notices()[0]["text"])

    def test_not_while_it_goes_by_the_sensor(self):
        self.say(HERE, temperature=20.2)
        self.warm()
        self.service.calibrate(SONOFF, {"sensor": HERE, "laufend": True})
        self.minute(30)
        self.assertEqual(self.heater()["follow"]["name"], "Regal")
        self.say(HERE, temperature=19.0)
        with mock.patch.object(korrektur, "ENOUGH", 10 ** 6):   # it would soon be right again
            self.hours(3.1)
        self.assertEqual((self.notices(), self.cold()), ([], [None, None, None]))
        self.service.update_sensor(THERE, {"room": self.diele})
        self.say(W600, local_temperature=21.0)
        self.service.set_temp_source(W600, {"room": True})   # the app sends it the room sensor's value
        self.say(THERE, temperature=20.0)
        self.hours(3.1)
        self.assertEqual(self.cold()[2], None)
        self.service.set_temp_source(W600, {"room": False})
        self.hours(3.1)
        self.assertEqual(self.cold()[2], "kuehl")

    def test_over_the_page(self):
        server = make_server(self.service, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(method, path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        call("PUT", "/api/setup/pin", {"pin": "2468"})
        self.say(SECOND, local_temperature=19.5, running_state="heat")
        self.say(HERE, temperature=20.2)
        self.hours(3.1)
        for left in (["kuehl-" + self.bad], []):   # „OK“ without the PIN
            call("POST", f"/api/notices/{call('GET', '/api/state')['notices'][0]['id']}/ok")
            self.assertEqual([n["id"] for n in call("GET", "/api/state")["notices"]], left)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            call("POST", "/api/notices/kalt/ok")
        with ctx.exception:
            self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
