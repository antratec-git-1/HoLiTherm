"""Tests for heizapp.korrektur (ab 0.5.36): „Kalibrieren“ by a room sensor of one's choice, „Laufend nachstellen“ – the app
keeps a thermostat's correction in line with that sensor – and „Gleichmäßig“ of an Aqara W600, which regulates its valve
itself and gets a little more or less on its correction.

„Kalibrieren“ by a room sensor waits for the right moment (ab 0.5.38, korrektur.Moment): see MomentTest and LaterTest. Or it
does not wait and is gone over once more then (ab 0.5.41, „Jetzt kalibrieren“): see AtOnceTest.

First the rules alone, then in calculated rooms, then in the app. Mosquitto and Zigbee2MQTT are played by
tests/fake_mqtt.py – nothing real is reached. The calculated rooms are made after recordings of the real thermostats (19. to
27.12.2026); how a real W600 follows such a correction, and how soon it says its new temperature, is to be checked on it.
"""
from __future__ import annotations

import json
import math
import random
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, time as clock, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_mqtt import (FakeBroker, FakeZ2M, climate, climate_state, thermostat, trv_state,  # noqa: E402
                       w600 as w600_device)
from heizapp import korrektur, trv, valve, w600  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, ROOM_REGULATED, Service  # noqa: E402
from heizapp.support import Support  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
SONOFF, W600 = "0x8c65a3fffe1d00cc", "0x54ef4410000cc600"     # made up, as all addresses here
HERE, THERE = "0x8c65a3fffe1d0c11", "0x8c65a3fffe1d0c12"      # two room sensors
REAL = time.time


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("timed out")


# ---------------------------------------------------------------------- the rules
class Following:
    """A thermostat that follows a room sensor, one look a minute: it shows `off` (0.1 °C) more than the room without a
    correction, and is `away` from its setpoint. What the app writes it has at once; writes: (minute, correction)."""

    def __init__(self, step: int = 1):
        self.f, self.minute, self.corr, self.step, self.writes = korrektur.Follow(), 0, 0, step, []

    def run(self, minutes: int, off: int, setpoint: int = 210, away: int = 0, calm: bool = True) -> list[tuple[int, int]]:
        for _ in range(minutes):
            self.minute += 1
            now, shown = 1e9 + self.minute * 60, setpoint + away
            new = self.f.look(now, shown, self.corr, setpoint, (shown - self.corr - off) / 10, calm, self.step)
            if new is not None:
                self.corr = new
                self.writes.append((self.minute, new))
                self.f.written(now)
        return self.writes


class Looks:
    """Is it the moment to calibrate? One look a minute at a heater that is set to 21 °C."""

    def __init__(self, moment=None, minute: int = 0):
        self.m, self.minute = moment or korrektur.Moment(), minute

    def now(self) -> float:
        return 1e9 + self.minute * 60

    def go(self, minutes: int, temp: int = 210, setpoint: int = 210, heating: bool = True, stop: str | None = None,
           rooms=()) -> bool:
        for _ in range(minutes):
            self.minute += 1
            self.m.look(self.now(), temp, setpoint, heating, stop, rooms)
        return self.m.fits(self.now())

    def words(self) -> str:
        return self.m.words(self.now())

    def wait(self) -> int | None:
        """In how many minutes it is likely to fit."""
        ready = self.m.ready()
        return None if ready is None else round((ready - self.now()) / 60)


class MomentTest(unittest.TestCase):
    """The right moment (heizapp.korrektur.Moment): it has been warm for two hours, and since then for half an hour."""

    def test_a_morning(self):
        """As on 27.12.2026: 17 °C at night, 24 °C from six o'clock on, warm at half past seven – then it fits at ten."""
        t = Looks()
        t.go(16 * 60, 240, 240)
        self.assertTrue(t.m.fits(t.now()))
        self.assertFalse(t.go(1, 239, 170, heating=False))
        self.assertEqual((t.m.why, t.m.ended(), t.wait()), ("abgesenkt", True, None))
        self.assertFalse(t.go(8 * 60, 212, 170))   # it is lowered, whatever the radiator does …
        self.assertFalse(t.go(120, 172, 170))      # … and also when it is as warm as set
        self.assertEqual(t.words(), "Die Temperatur ist gerade abgesenkt.")
        self.assertFalse(t.go(90, 225, 240))
        self.assertEqual((t.words(), t.m.ended(), t.wait()), ("Der Raum wird erst warm.", False, None))
        t.go(1, 231, 240)
        self.assertEqual((t.words(), t.wait()), ("Der Raum ist gerade erst warm geworden.", 150))
        self.assertFalse(t.go(119, 243, 240))
        self.assertEqual((t.words(), t.wait()), ("Der Raum ist gerade erst warm geworden.", 31))
        self.assertFalse(t.go(30, 238, 240))
        self.assertEqual((t.words(), t.wait()), ("Die App misst.", 1))
        self.assertTrue(t.go(1, 240, 240))
        self.assertTrue(t.go(600, 240, 240))

    def test_nothing_is_known_yet(self):
        t = Looks()
        self.assertEqual((t.m.why, t.m.ready()), ("neu", None))
        self.assertEqual((t.m.fits(1e9), t.m.half_hour(1e9), t.m.ended()), (False, False, False))
        t.go(1)
        self.assertEqual((t.words(), t.wait()), ("Die App muss erst eine Stunde lang zusehen.", 150))
        t.go(60)
        self.assertEqual((t.words(), t.wait()), ("Der Raum ist gerade erst warm geworden.", 90))
        self.assertFalse(t.m.half_hour(t.now()))
        t.go(30)
        self.assertEqual((t.m.half_hour(t.now()), t.m.fits(t.now())), (True, False))   # but for how long it was warm
        self.assertFalse(t.go(59))
        self.assertTrue(t.go(1))

    def test_what_begins_it_anew(self):
        """A window, a boost, off, another setpoint: for an hour nothing counts, then the half hour begins."""
        for how, why in (({"stop": "offen"}, "Ein Fenster ist offen."), ({"stop": "boost"}, "Der Boost läuft."),
                         ({"stop": "aus"}, "Es ist ausgeschaltet."), ({"stop": "urlaub"}, "Der Urlaub läuft."),
                         ({"setpoint": 215}, "In der letzten Stunde wurde etwas umgestellt, oder ein Fenster war offen.")):
            t = Looks()
            self.assertTrue(t.go(200), why)
            self.assertFalse(t.go(5, **how), why)
            self.assertEqual((t.words(), t.m.ended()), (why, how.get("stop") in ("aus", "urlaub")))
            self.assertFalse(t.go(1), why)
            self.assertEqual((t.m.why, t.wait()), ("geändert", 90))
            self.assertFalse(t.go(89), why)
            self.assertTrue(t.go(1), why)

    def test_a_cold_radiator(self):
        """Up to an hour after it has stopped heating the radiator is warm enough."""
        t = Looks()
        t.go(200)
        self.assertTrue(t.go(60, heating=False))
        self.assertFalse(t.go(1, heating=False))
        self.assertEqual((t.words(), t.wait()), ("Der Heizkörper ist kalt.", None))
        t.go(200, heating=False)
        self.assertFalse(t.go(30))
        self.assertTrue(t.go(1))   # it was warm in the room all the time

    def test_too_cool_and_too_warm(self):
        t = Looks()
        t.go(200)
        self.assertTrue(t.go(1, 201))   # less than 1 °C counts as warm
        self.assertTrue(t.go(1, 219))
        self.assertFalse(t.go(1, 200))
        self.assertEqual((t.words(), t.wait()), ("Der Raum wird erst warm.", None))
        self.assertFalse(t.go(150))
        self.assertTrue(t.go(1))        # from the start: right after heating up the radiator is much hotter
        self.assertFalse(t.go(1, 220))
        self.assertEqual(t.words(), "Es ist wärmer als eingestellt.")
        self.assertFalse(t.go(30))
        self.assertTrue(t.go(1))

    def test_the_room_sensor_has_a_say(self):
        """As on 28.12.2026: an Aqara shows 21.5 °C, set to 24 °C, but in the room it is 24.6 °C: it is not only getting warm."""
        t = Looks()
        self.assertFalse(t.go(150, 215, 240))
        self.assertEqual(t.words(), "Der Raum wird erst warm.")   # there is no room sensor
        t.go(1, 215, 240, rooms=[246])
        self.assertEqual((t.words(), t.wait()), ("Der Raum ist gerade erst warm geworden.", 150))
        self.assertFalse(t.go(149, 215, 240, rooms=[246]))
        self.assertTrue(t.go(1, 215, 240, rooms=[246]))
        self.assertTrue(t.go(1, 215, 240, rooms=[200, 231, None]))   # less than 1 °C counts as warm, and the warmest counts
        self.assertFalse(t.go(1, 215, 240, rooms=[200, 230]))
        self.assertEqual((t.words(), t.wait()), ("Der Raum wird erst warm.", None))
        self.assertFalse(t.go(150, 215, 240, rooms=[231]))
        self.assertTrue(t.go(1, 215, 240, rooms=[231]))

    def test_a_silent_room_sensor(self):
        """Right after the app's start, say: nobody knows whether it is warm, if the thermostat alone says that it is not. For a
        quarter of an hour that changes nothing."""
        t = Looks()
        t.go(200, 215, 240, rooms=[246])
        self.assertTrue(t.go(14, 215, 240, rooms=[None]))
        self.assertTrue(t.go(1, 215, 240, rooms=[246]))
        t.go(15, 215, 240, rooms=[None, None])
        self.assertFalse(t.go(1, 215, 240, rooms=[None, 246]))
        self.assertEqual((t.m.why, t.wait()), ("neu", 150))
        t = Looks()
        t.go(200, rooms=[205])
        self.assertTrue(t.go(300, rooms=[None]))   # the thermostat itself says that it is warm
        t = Looks()
        t.go(200, 215, 240, rooms=[246])
        for _ in range(3):   # its battery is empty: from then on it goes by the thermostat alone
            t.go(20, 215, 240, rooms=[None])
            self.assertEqual((t.words(), t.wait()), ("Der Raum wird erst warm.", None))

    def test_the_room_sensor_alone_stops_nothing(self):
        """A thermostat that shows 1 °C too much is warm enough when it says so: that is why it is to be calibrated. And when it
        is too warm for it, it does not heat."""
        t = Looks()
        self.assertTrue(t.go(151, rooms=[190]))
        self.assertTrue(t.go(1, rooms=[235]))
        self.assertFalse(t.go(1, 220, rooms=[205]))
        self.assertEqual(t.words(), "Es ist wärmer als eingestellt.")

    def test_what_counts_as_lowered(self):
        """More than 2 °C below the highest setpoint of the last day that held for an hour."""
        for before, fits in ((230, True), (231, False)):
            t = Looks()
            t.go(120, before, before)
            self.assertEqual(t.go(200), fits, before)
        t.go(20 * 60)
        self.assertEqual(t.m.why, "abgesenkt")
        self.assertTrue(t.go(6 * 60))   # a day later it is no longer lowered, it is just that cool
        t = Looks()
        t.go(59, 210, 280)              # a quarter of an hour of 28 °C is no day's temperature, nor is this
        self.assertTrue(t.go(200))
        t = Looks()
        t.go(120, 210, 280, stop="boost")
        self.assertTrue(t.go(200))

    def test_a_gap(self):
        t = Looks()
        t.go(200)
        t.minute += 14                  # no answer for a quarter of an hour
        self.assertTrue(t.go(1))
        t.minute += 15                  # longer: nobody knows what was
        self.assertFalse(t.go(1))
        self.assertEqual((t.m.why, t.wait()), ("neu", 150))
        self.assertTrue(t.go(150))
        t.minute -= 5000                # the clock was put back
        self.assertFalse(t.go(1))
        self.assertTrue(t.go(150))
        t.minute -= 5000
        self.assertFalse(t.go(200, heating=False))
        self.assertEqual(t.m.why, "kalt")

    def test_from_the_recordings(self):
        """After a restart of the app the Verlauf says how it was – in no order, five minutes each, some without an answer."""
        slot = int(1e9 // 300 * 300)
        calm = {"ist": 210, "soll": 210, "heizt": 0, "fenster": 0, "da": 300, "ventil": 5}
        rows = [{"t": slot - 300 * i, **calm} for i in range(40)]
        now = slot + 200
        self.assertTrue(korrektur.Moment(rows, now).fits(now))
        for n, change in ((3, {"fenster": 40}), (20, {"soll": 230}), (25, {"ist": 199})):
            changed = [r if i != n else {**r, **change} for i, r in enumerate(rows)]
            self.assertFalse(korrektur.Moment(changed, now).fits(now), change)
        low = [{**r, "ist": 185} for r in rows]   # it shows too little: then the room sensor says it (raum)
        for rooms, fits in (([205], True), ([200], False), ([None], False), ([], False), ([None, 205], True)):
            self.assertEqual(korrektur.Moment([{**r, "raum": rooms} for r in low], now).fits(now), fits, rooms)
        self.assertFalse(korrektur.Moment([{**r, "ventil": 0} for r in rows], now).fits(now))
        self.assertTrue(korrektur.Moment([{**r, "ventil": None, "heizt": 60} for r in rows], now).fits(now))   # an AeroFlow
        for silent, fits in (((3, 4), True), ((3, 4, 5), False)):   # a quarter of an hour without an answer – or longer
            missing = [r if i not in silent else {**r, "da": 0} for i, r in enumerate(rows)]
            self.assertEqual(korrektur.Moment(missing, now).fits(now), fits, silent)
        night = [{**r, "t": r["t"] - 12000, "soll": 240, "ist": 240} for r in rows]
        self.assertEqual(korrektur.Moment(rows + night, now).why, "abgesenkt")   # that is why yesterday is read, too
        t = Looks(korrektur.Moment(rows[:20], now), round((now - 1e9) / 60))
        self.assertFalse(t.go(56))      # what is known begins 93 minutes ago, with the end of the first five
        self.assertTrue(t.go(1))


class FollowTest(unittest.TestCase):
    def test_small_steps_an_hour_apart(self):
        self.assertEqual(Following().run(600, 11), [(100, -4), (160, -8), (220, -11)])   # 100 calm minutes come first
        self.assertEqual(Following(step=2).run(600, 11), [(100, -4), (160, -8), (220, -12)])   # a SONOFF: in 0.2 °C
        self.assertEqual(Following().run(600, -7), [(100, 4), (160, 7)])   # the thermostat shows too little

    def test_a_little_off_stays(self):
        self.assertEqual(Following().run(600, 2), [])
        self.assertEqual(Following().run(600, 3), [(100, -3)])

    def test_only_calm_minutes_count(self):
        for more in ({"calm": False}, {"away": 11}, {"away": -11}):   # it still heats up or cools down
            self.assertEqual(Following().run(600, 11, **more), [], more)
        t = Following()
        t.run(99, 11)
        t.run(200, 11, calm=False)   # the calm ones of three hours ago no longer count
        self.assertEqual(t.run(60, 11), [])
        self.assertEqual(t.run(60, 11), [(399, -4)])

    def test_the_night_changes_nothing(self):
        """At night a thermostat hardly heats: there it shows about what the room has. The next morning the correction of
        the day fits again."""
        t = Following()
        for _ in range(3):
            t.run(16 * 60, 10, setpoint=240)
            t.run(8 * 60, 2, setpoint=170)
            self.assertEqual((t.corr, len(t.writes)), (-8, 2))   # near enough to 1.0 °C
        t.run(16 * 60, 2, setpoint=170)   # but when it stays that cool (nobody is there) …
        self.assertEqual((t.corr, len(t.writes)), (-8, 2))
        t.run(5 * 60, 2, setpoint=170)    # … it counts from the next day on
        self.assertEqual(t.corr, -4)

    def test_not_further_than_4_degrees(self):
        self.assertEqual(Following().run(1200, 65)[-1][1], -40)
        self.assertEqual(Following().run(1200, -65)[-1][1], 40)

    def test_after_a_change_by_hand_it_waits(self):
        t = Following()
        t.run(150, 0)
        t.corr = -20
        t.f.written(1e9 + 150 * 60)
        t.run(59, 0)
        self.assertEqual(t.writes, [])   # within the hour nothing
        self.assertEqual(t.run(1, 0), [(210, -16)])

    def test_the_clock_was_put_back(self):
        t = Following()
        t.run(100, 11)
        t.minute = -5000   # what lies in the future now is forgotten
        self.assertEqual(t.run(99, 11), [(100, -4)])


class Helped:
    """„Gleichmäßig“ of a W600: one look a minute. said: what it learned, in words."""

    def __init__(self, learned=None):
        self.e, self.minute, self.said = korrektur.Even(learned), 0, []

    def now(self) -> float:
        return 1e9 + self.minute * 60

    def run(self, minutes: int, temp: int, setpoint: int = 200, opening: int | None = 24, **more) -> int:
        """Returns what is to be on its correction afterwards."""
        for _ in range(minutes):
            self.minute += 1
            text = self.e.look(self.now(), temp, setpoint, opening, **more)
            if text:
                self.said.append(text)
        return self.e.nudge


class EvenTest(unittest.TestCase):
    def test_an_hour_too_cool(self):
        t = Helped()
        self.assertEqual(t.run(60, 195), 0)
        self.assertEqual(t.run(1, 195), -2)   # it believes it is 0.2 °C cooler, and opens a little more
        self.assertEqual((t.said, t.e.learned, t.e.phase, t.e.changed),
                         (["eine Stunde lang im Schnitt 0,5 °C zu kühl"], {200: -2}, "hält", True))
        self.assertEqual((t.run(59, 195), t.run(1, 195)), (-2, -4))
        t.run(60 * 24, 195)
        self.assertEqual(t.e.nudge, -10)   # never more than 1 °C

    def test_an_hour_too_warm(self):
        t = Helped()
        self.assertEqual(t.run(61, 203), 2)
        self.assertEqual(t.said, ["eine Stunde lang im Schnitt 0,3 °C zu warm"])
        self.assertEqual(Helped().run(61, 203, opening=0), 0)   # closed anyway: that is not its opening
        self.assertEqual(Helped({"200": -4}).run(61, 203, opening=0), -2)   # … but what made it heat more goes

    def test_what_changes_nothing(self):
        for temp, opening in ((198, 24), (202, 24),   # 0.2 °C is warm enough
                              (195, 0), (195, 60),    # too cool, but closed – or open so far that more brings nothing
                              (195, None)):           # it does not say how far its valve is open
            self.assertEqual((t := Helped()).run(300, temp, opening=opening), 0, (temp, opening))
            self.assertEqual(t.said, [])

    def test_the_mean_of_the_hour_counts(self):
        """It shows its temperature in halves of a degree only: 20.0 and 19.5 °C in turns are a little too cool."""
        t = Helped()
        for _ in range(7):
            t.run(5, 200)
            t.run(5, 195)
        self.assertEqual((t.e.nudge, t.said), (0, []))   # 0.25 °C on average
        for _ in range(7):
            t.run(3, 200)
            t.run(7, 195)
        self.assertEqual((t.e.nudge, len(t.said)), (-2, 1))   # 0.35 °C

    def test_each_setpoint_has_its_own(self):
        t = Helped({"200": -4, "160": 2})
        self.assertEqual(t.run(1, 199), -4)   # the app has just started: as if it had been so for a while
        self.assertEqual(t.run(1, 162, setpoint=160), 2)
        self.assertEqual(t.run(1, 180, setpoint=180), 0)
        t.run(118, 175, setpoint=180)   # after a new setpoint the first hour does not count
        self.assertEqual((t.e.nudge, t.said), (0, []))
        self.assertEqual(t.run(1, 175, setpoint=180), -2)
        for setpoint in range(210, 330, 10):
            t.run(121, setpoint - 5, setpoint=setpoint)
        self.assertEqual(len(t.e.learned), korrektur.KEEP)
        self.assertNotIn(160, t.e.learned)   # the one farthest away went

    def test_while_it_heats_up(self):
        t = Helped({"200": -6})
        t.run(30, 160, setpoint=160)
        self.assertEqual((t.run(1, 165), t.e.phase), (0, "heizt"))   # a new setpoint, 3.5 °C more: it opens wide anyway
        t.run(100, 195, opening=48)
        self.assertEqual((t.e.phase, t.said), ("heizt", []))
        self.assertEqual((t.run(1, 203, opening=0), t.e.phase), (-6, "hält"))   # it closed its valve: warm
        self.assertEqual(Helped({"200": 4}).run(1, 180), 4)   # what makes it heat less stays: it would get too warm

    def test_it_never_gets_warm(self):
        t = Helped({"200": -6})
        t.run(1, 160, setpoint=160)
        self.assertEqual((t.run(180, 185, opening=50), t.e.phase), (0, "heizt"))
        self.assertEqual((t.run(1, 185, opening=50), t.e.phase), (-6, "hält"))   # after three hours it helps

    def test_too_warm_takes_away_what_heats(self):
        t = Helped({"200": -6})
        self.assertEqual([t.run(1, temp) for temp in (200, 204, 205, 203, 202, 204)], [-6, -6, 0, 0, -4, -4])
        self.assertEqual(t.said, ["0,5 °C zu warm"])   # it was too much: a little less from now on
        t = Helped({"200": 4})
        self.assertEqual((t.run(1, 200), t.run(1, 206), t.said), (4, 4, []))
        t = Helped({"160": -6})   # a lower setpoint: of course it is too warm for that now
        self.assertEqual((t.run(1, 200), t.run(1, 200, setpoint=160), t.run(30, 190, setpoint=160)), (0, 0, 0))
        self.assertEqual((t.run(1, 162, setpoint=160), t.said), (-6, []))

    def test_window_off_and_boost(self):
        for why in ("window", "off", "boost"):
            t = Helped({"200": -4})
            t.run(10, 200)
            self.assertEqual((t.run(200, 170, opening=0, **{why: True}), t.e.phase), (-4, None), why)   # what it has stays
            self.assertEqual((t.run(119, 195), t.said), (-4, []), why)   # afterwards the first hour does not count
            self.assertEqual(t.run(2, 195), -6, why)

    def test_after_a_change_it_rests(self):
        """The W600 may say its new temperature late: until then the old one looks like another temperature."""
        t = Helped()
        t.run(61, 195)
        t.e.written(t.now())
        self.assertEqual((t.run(29, 160), t.said), (-2, ["eine Stunde lang im Schnitt 0,5 °C zu kühl"]))
        self.assertEqual((t.run(60, 195), len(t.said)), (-2, 1))   # the hour begins anew after it
        self.assertEqual((t.run(1, 195), len(t.said)), (-4, 2))
        t.e.written(t.now() + 1e6)   # the clock was put back since: it does not rest for ever
        self.assertEqual(t.run(61, 195), -6)

    def test_a_gap(self):
        t = Helped()
        t.run(50, 195)
        t.minute += 10   # the app stood still
        self.assertEqual(t.run(50, 195), 0)
        self.assertEqual(t.run(11, 195), -2)
        self.assertIsNone(t.e.look(t.now(), None, 200, 24))   # it has not said how warm it is

    def test_towards(self):
        """Cooler only in small steps: at a sudden drop of its temperature the W600 may open its valve wide."""
        e = korrektur.Even()
        for nudge, have, wanted in ((-10, 0, -4), (-10, -4, -8), (-10, -8, -10), (-2, 0, -2), (4, -10, 4), (0, -6, 0)):
            e.nudge = nudge
            self.assertEqual(e.towards(have, 1e9), wanted, (nudge, have))
        e.written(1e9)
        self.assertEqual((e.towards(-4, 1e9 + 1799), e.towards(-4, 1e9 + 1800)), (-4, 0))   # the next one half an hour later

    def test_what_data_json_keeps(self):
        self.assertEqual(korrektur.nudges_from({"200": -4, "215": 2, "x": 2, "400": 2, "190": 11, "180": "2", "170": True,
                                                "160": 0}), {200: -4, 215: 2, 160: 0})
        for odd in (None, [], "x", 5):
            self.assertEqual(korrektur.nudges_from(odd), {})


# ---------------------------------------------------------------------- calculated rooms
class Room:
    """Radiator, air and walls (°C), four steps a minute. Every half hour the sun, the water or an open window changes a
    little; from the fifth day on it is `colder` outside."""

    def __init__(self, seed: int, start: float, sun: float, colder: float = 0.0, radiator: float = 1.0):
        self.rnd, self.sunny, self.colder, self.strength = random.Random(seed), sun, colder, radiator
        self.radiator, self.air, self.walls = start + 4, start, start
        self.warmth = 4.0

    def step(self, t: float, opening: float, closed_at: float) -> None:
        """t: minutes, opening: how far the valve is open (per cent), closed_at: up to where no water flows."""
        hour = t / 60 % 24
        if t % 30 == 0:
            self.sun = max(0.0, self.rnd.gauss(0, 1)) * self.sunny * (1 if 9 <= hour < 15 else 0.35 if 15 <= hour < 22 else 0)
            self.water = min(1.15, max(0.3, self.rnd.gauss(0.95, 0.2)))
            self.airing = t + 12 if 7 <= hour < 21 and self.rnd.random() < 0.02 else 0
        flow = self.water * 4 * (1 - math.exp((closed_at - opening) / 3)) if opening > closed_at else 0
        outside = 4 - (self.colder if t >= 4 * 1440 else 0) + 3 * math.sin((hour - 9) / 24 * 2 * math.pi)
        self.warmth = warmth = self.radiator - self.air
        self.radiator += (flow * (50 - self.radiator) - warmth) / 45 / 4
        lost = 4.2 * (self.air - self.walls) + (3.5 if t < self.airing else 0.5) * (self.air - outside)
        self.air, self.walls = (self.air + (warmth * self.strength + self.sun - lost) / 370 / 4,
                                self.walls + (4.2 * (self.air - self.walls) - 0.113 * (self.walls - outside)) / 9000 / 4)


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


class FollowingRoomTest(unittest.TestCase):
    """A SONOFF at its radiator with „Gleichmäßig“, 24 °C by day and 17 °C by night: the warmer the radiator, the more it
    shows compared with the room – on 27.12.2026 two real ones showed 0.9 and 1.1 °C too much over the day."""

    def run_days(self, seed: int, start: float = 0.0, follow: bool = False, press: int | None = None) -> list[tuple]:
        """Every minute of seven days (minute, °C in the room, its correction, what it said last, its setpoint, how far its
        valve is open, the room sensor). press: the minute in which somebody presses „Jetzt kalibrieren“ – what both showed in the
        half hour before counts, whether it fits or not, and once more as soon as it does."""
        room, s, f, log = Room(seed, 22.0, 1.8, colder=8), valve.Steady({"240": 5, "170": 5}, 25), korrektur.Follow(), []
        m, needs = korrektur.Moment(), []   # needs: with which correction it had shown the room's value
        corr, shown, sensor, known, asked, since = start, 22.0, 22.0, 22.0, 0.0, (None, 0.0)
        heating, heats, idle, motor = False, 100, 5, 5
        for i in range(7 * 1440 * 4):
            t = i / 4
            setpoint = 24.0 if 6 <= t / 60 % 24 < 22 else 17.0
            since = since if since[0] == setpoint else (setpoint, t)
            seen, was = round(shown + corr, 1), heating
            heating = seen < setpoint if heating else seen <= setpoint - 1
            if abs(seen - known) >= 0.5 or t - asked >= 5:
                known, asked = seen, t
            s.look(t * 60, round(known * 10), round(setpoint * 10), heating)
            if heating != was or (s.heats(), s.opening()) != (heats, idle):
                heats, idle = s.heats(), s.opening()
                motor = heats if heating else idle
            if follow and i % 4 == 0:
                new = f.look(t * 60, round(known * 10), round(corr * 10), round(setpoint * 10), round(sensor, 1),
                             t - since[1] >= 60, 2)
                if new is not None:
                    corr = new / 10
                    f.written(t * 60)
                    s.shifted(t * 60)
            if press is not None and i % 4 == 0:
                m.look(t * 60, round(known * 10), round(setpoint * 10), motor > 0, None, [round(sensor * 10)])
                needs = needs[-29:] + [sensor - known + corr]
                again = t > press and len(needs) == 30 and m.fits(t * 60)
                if t == press or again:
                    corr, needs = round(mean(needs) * 5) / 5, []
                    known, asked = round(shown + corr, 1), t
                    s.shifted(t * 60)
                    press = None if again else press
            room.step(t, motor, 3.0)
            shown += (room.air + 0.12 * room.warmth - 0.7 - shown) / 10 / 4   # it sits at the radiator …
            sensor += (room.air - sensor) / 8 / 4                             # … the room sensor in the room
            if i % 4 == 0:
                log.append((t, room.air, corr, known, setpoint, motor, round(sensor, 1)))
        return log

    @staticmethod
    def days(log, first: int, last: int) -> list[tuple]:
        """These days from 10 to 22 o'clock."""
        return [x for x in log if first * 1440 <= x[0] < last * 1440 and 10 <= x[0] / 60 % 24 < 22]

    def test_the_room_gets_warm_enough(self):
        runs = {name: [self.run_days(seed, **how) for seed in (1, 2, 3)] for name, how in (
            ("not", {}), ("once", {"start": -1.0}), ("on", {"follow": True}))}
        warm = lambda name, *days: mean(x[1] for log in runs[name] for x in self.days(log, *days))   # noqa: E731
        self.assertLess(warm("not", 2, 4), 23.4)            # the thermostat is content, the room is not
        self.assertGreater(warm("once", 2, 4), 23.8)        # one correction does it in weather like on that day …
        self.assertGreater(warm("on", 2, 4), 23.8)
        self.assertLess(warm("on", 2, 4), 24.6)
        self.assertGreater(warm("once", 5, 7), warm("not", 5, 7) + 0.5)
        self.assertGreater(warm("on", 5, 7), warm("once", 5, 7) + 0.15)   # … 8 °C colder it takes more
        for log in runs["on"]:
            writes = sum(1 for a, b in zip(log, log[1:]) if a[2] != b[2])
            self.assertLessEqual(writes, 3 * 7)             # and it is written a few times a day at most


class MomentRoomTest(unittest.TestCase):
    """The same room, without a correction so far: someone presses „Kalibrieren“ at any half hour of two days."""

    def test_whenever_it_is_pressed(self):
        at_once, waited, hours = [], [], []
        for seed in (1, 2, 3):
            log = FollowingRoomTest().run_days(seed)[:4 * 1440]
            off, fits, m = [x[6] - x[3] for x in log], [], korrektur.Moment()   # what its correction should be at that minute
            for t, _, _, known, setpoint, motor, _ in log:
                m.look(t * 60, round(known * 10), round(setpoint * 10), motor > 0)
                fits.append(m.fits(t * 60))
            wanted = {day: mean(off[day * 1440 + 600:day * 1440 + 1320]) for day in range(4)}   # from 10 to 22 o'clock
            for press in range(1440, 3 * 1440, 30):
                then = next(i for i in range(press, len(log)) if fits[i])
                for i, errors in ((press, at_once), (then, waited)):
                    errors.append(abs(mean(off[i - 29:i + 1]) - wanted[then // 1440]))
                hours.append((then - press) / 60)
        self.assertGreater(max(at_once), 1.5)
        self.assertGreater(mean(at_once), 0.5)
        self.assertLess(max(waited), 0.7)
        self.assertLess(mean(waited), 0.25)
        self.assertLess(max(hours), 13)       # pressed late in the evening: the next morning
        self.assertLess(mean(hours), 3.5)


class AtOnceRoomTest(unittest.TestCase):
    """The same room: someone presses „Jetzt kalibrieren“ at any second hour of a day."""

    def test_it_is_always_gone_over(self):
        rough, exact, hours = [], [], []
        for seed in (1, 2):
            for hour in range(0, 24, 2):
                press = 1440 + hour * 60
                log = FollowingRoomTest().run_days(seed, press=press)[:4 * 1440]
                changes = [(b[0], b[2]) for a, b in zip(log, log[1:]) if a[2] != b[2]]
                self.assertEqual(changes[0][0], press)          # at once …
                again = changes[1][0] if len(changes) > 1 else press + 30   # the same once more: nothing to be seen in the log
                self.assertLessEqual(len(changes), 2)           # … and only once more
                wanted = mean(x[6] - x[3] + x[2] for x in log if x[0] >= 2880 and 10 <= x[0] / 60 % 24 < 22)
                rough.append(abs(changes[0][1] - wanted))
                exact.append(abs(changes[-1][1] - wanted))
                hours.append((again - press) / 60)
        self.assertGreater(max(rough), 1.5)
        self.assertLess(max(exact), 0.7)
        self.assertLess(mean(exact), mean(rough) / 2)
        self.assertLess(max(hours), 14)       # pressed late in the evening: the next morning


class Aqara:
    """An Aqara W600's valve as the recordings of a real one show it (24. to 27.12.2026): it holds about 24 % and opens only
    0.2 % further per 0.1 °C too cool; 0.75 °C too warm it closes for some time; after a higher setpoint it opens to 30 %
    and further, until it is 0.5 °C too warm."""

    def __init__(self):
        self.way, self.opening, self.since, self.setpoint = "holds", 24.2, 0.0, None

    def step(self, t: float, temp: float, setpoint: float) -> float:
        up = self.setpoint is not None and setpoint > self.setpoint and temp < setpoint - 0.5
        down = self.setpoint is not None and setpoint < self.setpoint
        self.setpoint = setpoint
        if up or (self.way == "holds" and temp <= setpoint - 1.5):
            self.way, self.opening, self.since = "opens", 29 + 2 * (setpoint - temp), t
        elif down or (self.way == "holds" and temp >= setpoint + 0.75) or (self.way == "opens" and temp >= setpoint + 0.5):
            self.way, self.opening, self.since = "closed", 0.0, t
        elif self.way == "opens":
            self.opening = min(65, self.opening + 0.15 / 4)
        elif self.way == "closed":
            if temp <= setpoint + 0.25 and t - self.since >= 20:
                self.way, self.opening = "holds", 24.2
        elif t % 5 == 0:
            self.opening = 24.2 + 2 * max(-1.5, min(1.5, setpoint - temp))
        return self.opening


class EvenRoomTest(unittest.TestCase):
    """A room with a W600, 20 °C by day and 15 °C by night."""

    def run_days(self, seed: int, even: korrektur.Even | None = None, late: float = 5, radiator: float = 0.7,
                 closed_at: float = 24.0) -> tuple[list[tuple], int]:
        """Every minute of the third and the fourth day (minute, °C at the W600), and how often the app wrote in all four
        days. late: minutes until it says its temperature with a new correction."""
        room, v = Room(seed, 19.0, 0.8, radiator=radiator), Aqara()
        inner, nudge, writes, said, word, log = 19.0, 0, 0, 19.0, 0.0, []
        for i in range(4 * 1440 * 4):
            t = i / 4
            setpoint = 20.0 if 6 <= t / 60 % 24 < 22 else 15.0
            opening = v.step(t, inner + nudge / 10, setpoint)
            if t >= word:   # in halves of a degree
                said, word = round((inner + nudge / 10) * 2) / 2, t + 5
            if even and i % 4 == 0:
                even.look(t * 60, round(said * 10) - nudge, round(setpoint * 10), round(opening))
                wanted = even.towards(nudge, t * 60)
                if wanted != nudge:
                    nudge, writes, word = wanted, writes + 1, t + late
                    even.written(t * 60)
            room.step(t, opening, closed_at)
            inner += (room.air + 0.05 * room.warmth - 0.3 - inner) / 10 / 4
            if i % 4 == 0 and t >= 2 * 1440:
                log.append((t, inner))
        return log, writes

    def compare(self, late: float, learned=None, **how) -> tuple[float, float, float, float]:
        """°C on average from 10 to 22 o'clock, alone and with the app's help; how much warmer the warmest morning is with
        it; how often it wrote in four days."""
        alone = [self.run_days(seed, **how)[0] for seed in (1, 2)]
        runs = [self.run_days(seed, korrektur.Even(learned), late, **how) for seed in (1, 2)]
        day = lambda log: [x for t, x in log if 10 <= t / 60 % 24 < 22]   # noqa: E731
        top = lambda logs: max(x for log in logs for t, x in log if 6 <= t / 60 % 24 < 10)   # noqa: E731
        return (mean(x for log in alone for x in day(log)), mean(x for log, _ in runs for x in day(log)),
                top([log for log, _ in runs]) - top(alone), max(n for _, n in runs))

    def test_a_room_that_stays_too_cool(self):
        """As on 26.12.2026: for ten hours half a degree too cool. Whether the W600 says its new temperature after seconds or
        only after half an hour makes no difference."""
        for late in (0.25, 29):
            alone, helped, morning, writes = self.compare(late)
            self.assertLess(alone, 19.75, late)
            self.assertGreater(helped, alone + 0.15, late)
            self.assertLess(abs(helped - 20), 0.25, late)
            self.assertLess(morning, 0.3, late)       # it does not shoot over the mark in the morning
            self.assertLessEqual(writes, 20, late)    # a few times a day: such values may wear out its memory

    def test_a_room_that_gets_too_warm(self):
        alone, helped, morning, writes = self.compare(5, radiator=1.2, closed_at=21.5)
        self.assertGreater(alone, 20.15)
        self.assertLess(helped, alone)
        self.assertGreater(helped, 19.8)
        self.assertLess(morning, 0.2)
        self.assertLessEqual(writes, 20)

    def test_mild_weather_after_cold_days(self):
        """It has learned a lot and now that is too much. Until this was taken for a sign to learn less, the app took it
        away and put it back all day long."""
        for how in ({"radiator": 1.0}, {"radiator": 1.2, "closed_at": 21.5}):
            alone, helped, morning, writes = self.compare(20, {"200": -10}, **how)
            self.assertLess(abs(helped - 20), 0.3, how)
            self.assertLessEqual(writes, 30, how)
            with mock.patch.object(korrektur.Even, "_learn", lambda s, new, why: None):
                self.assertGreater(self.compare(20, {"200": -10}, **how)[3], 60, how)


# ---------------------------------------------------------------------- in the app
class Base(unittest.TestCase):
    """A SONOFF thermostat (it shows 21.5 °C, set to 21 °C) and a room sensor (20.5 °C) in the Bad, an Aqara W600 (20.5 °C)
    in the Diele, a second room sensor (22.5 °C) in no room. The tests put the clock forward."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ahead = 0.0
        for patcher in (mock.patch("time.time", lambda: REAL() + self.ahead),
                        mock.patch.multiple(w600.Thermostat, answer=0.5),
                        mock.patch.multiple(trv.Thermostat, answer=2.0),
                        mock.patch.object(Service, "clock_trusted", return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.delay = 0.01
        self.z2m.states[SONOFF] = trv_state(temperature=21.5)
        self.z2m.states[HERE] = climate_state(temperature=20.5)
        self.z2m.states[THERE] = climate_state(temperature=22.5)
        self.z2m.start([thermostat(SONOFF), w600_device(W600), climate(HERE, "snzb02p"), climate(THERE, "snzb02p")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in (SONOFF, W600, HERE, THERE)))
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("")
        self.service = self.make_service()
        self.minute()
        self.bad = self.service.create_room({"name": "Bad", "heaters": [SONOFF]})["id"]
        self.diele = self.service.create_room({"name": "Diele", "heaters": [W600]})["id"]
        self.service.update_sensor(HERE, {"name": "Regal", "room": self.bad})
        self.service.update_sensor(THERE, {"name": "Wandern"})
        self.minute()

    def make_service(self) -> Service:
        service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        service.now = lambda: datetime.now() + timedelta(seconds=self.ahead)
        service.attach_zigbee(self.net)
        return service

    # time goes by
    def minute(self, times: int = 1) -> None:
        for _ in range(times):
            self.ahead += 60
            self.service.poll_all()
            self.service._moments_look()
            self.service._sensors_polled = 0.0
            self.service.poll_sensors()
            self.service._record()
            until(lambda: not any(f.busy for f in list(self.service._follow.values()))
                  and not any(job["busy"] for job in list(self.service._later.values())))

    def warm(self, ieee: str = SONOFF, hours: float = 2) -> None:
        """So long the radiator is warm and the thermostat near its setpoint – here the app only looks whether it fits, which is
        quick –, then half an hour in which it measures as well. With two hours it is the right moment to calibrate."""
        self.say(ieee, running_state="heat")
        self.minute()
        for i in range(round(hours * 60)):
            self.ahead += 60
            self.service._moments_look()
            if i % 60 == 59:
                self.later(0)   # a room sensor counts as silent after two hours
        self.minute(30)

    def later(self, seconds: float) -> None:
        """So much later – everything has said a word in the meantime."""
        self.ahead += seconds
        for ieee in (SONOFF, W600, HERE, THERE):
            self.say(ieee)

    def say(self, ieee: str, **values) -> None:
        said = lambda: (self.net.climate(ieee) or self.net.thermostat(ieee))["seq"]   # noqa: E731
        before = said()
        self.z2m.report(ieee, **values)
        until(lambda: said() > before and values.items() <= self.net.thermostat(ieee)["values"].items())   # not only an answer

    # what is where
    def heater(self, ident=SONOFF) -> dict:
        return next(h for h in self.service.state()["heaters"] if h["id"] == ident)

    def kept(self, ident=SONOFF) -> dict:
        return json.loads((self.tmp / "data.json").read_text())["heaters"][ident]

    def commands(self, kind: str, ieee: str) -> list[dict]:
        return [body for i, k, body in self.z2m.commands if i == ieee and k == kind]

    def corrections(self, ieee: str = SONOFF) -> list[float]:
        return [body["local_temperature_calibration"] for body in self.commands("set", ieee)
                if "local_temperature_calibration" in body]

    def steps(self, ieee: str = SONOFF) -> list[str]:
        days = sorted({(datetime.now() + timedelta(seconds=x)).date() for x in (0, self.ahead)})
        return [s["text"] for day in days for s in self.service.history.steps(day, ieee)]

    def refused(self, status: int, do) -> str:
        with self.assertRaises(ActionError) as ctx:
            do()
        self.assertEqual(ctx.exception.status, status)
        return str(ctx.exception)


class CalibrateTest(Base):
    """At the right moment: it is calibrated at once. The SONOFF regulates „Gleichmäßig“, so the app asks it all the time how
    warm it is."""

    def setUp(self):
        super().setUp()
        self.service.set_regulation(SONOFF, {"mode": "gleich"})
        self.service._steady_tick()

    def choices(self, ident=SONOFF) -> dict:
        return self.service.calibration_choices(ident)

    def test_what_there_is_to_choose(self):
        self.warm()
        c = self.choices()
        there = c["sensors"].pop()
        self.assertEqual(c["sensors"], [
            {"id": HERE, "name": "Regal", "here": True, "room": "Bad", "measured": 20.5, "shown": 21.5, "minutes": 29,
             "now": True, "why": None, "measures": False, "until": None, "when": None, "correction": -1.0, "possible": True,
             "step": 1.0}])
        self.assertRegex(there.pop("until"), r"\d\d:\d\d$")   # one that lies elsewhere is carried there only now
        self.assertEqual(there, {"id": THERE, "name": "Wandern", "here": False, "room": None, "measured": 22.5, "shown": 21.5,
                                 "minutes": 0, "now": False, "why": "Die App misst.", "measures": True, "when": None,
                                 "correction": 1.0, "possible": True, "step": 1.0})
        self.assertEqual({k: x for k, x in c.items() if k != "sensors"},
                         {"sensor": None, "follow": False, "may_follow": True, "limit": 10.0, "refused": None, "why": None})
        c = self.choices(W600)
        self.assertEqual([(s["name"], s["here"], s["now"]) for s in c["sensors"]],
                         [("Regal", False, False), ("Wandern", False, False)])   # none in its room
        self.assertEqual((c["limit"], c["may_follow"]), (5.0, True))
        self.assertEqual(self.corrections() + self.corrections(W600), [])   # looking changes nothing

    def test_what_it_says_at_a_wrong_moment(self):
        c = self.choices()
        self.assertEqual(c["why"], "Die App muss erst eine Stunde lang zusehen.")   # for one's own thermometer
        self.assertEqual([(s["now"], s["measures"], s["why"], s["correction"], s["possible"]) for s in c["sensors"]],
                         [(False, False, c["why"], -1.0, True), (False, False, c["why"], 1.0, True)])   # what it would be now
        self.assertEqual([(bool(s["until"]), s["when"]) for s in c["sensors"]], [(True, None)] * 2)
        self.say(SONOFF, occupied_heating_setpoint=25)
        self.minute()
        s = self.choices()["sensors"][0]
        self.assertEqual((s["measured"], s["shown"], s["why"], s["until"], s["when"]),
                         (20.5, 21.5, "Der Raum wird erst warm.", None,
                          "frühestens zweieinhalb Stunden, nachdem der Raum warm geworden ist"))
        self.say(SONOFF, open_window_detected=True)
        self.minute()
        c = self.choices()
        self.assertEqual((c["why"], c["sensors"][0]["until"], c["sensors"][0]["when"]), ("Ein Fenster ist offen.", None, None))

    def test_the_sonoff_is_asked_how_warm_it_is(self):
        """By itself it says so only after 0.5 °C – the page asks again and again while „Kalibrieren“ is open."""
        for _ in range(3):
            self.choices()
        until(lambda: self.commands("get", SONOFF))
        time.sleep(0.05)
        self.assertEqual(self.commands("get", SONOFF), [{"local_temperature": ""}])   # once a minute at most
        self.later(61)
        self.choices()
        until(lambda: len(self.commands("get", SONOFF)) == 2)
        self.choices(W600)
        time.sleep(0.05)
        self.assertEqual(self.commands("get", W600), [])   # the W600 sleeps: what it said last will do

    def test_once_by_a_room_sensor(self):
        self.warm()
        with self.assertLogs("heizapp.service", "INFO") as said:
            answer = self.service.calibrate(SONOFF, {"sensor": HERE})
        basis = " (im Mittel der letzten 29 min: Thermostat 21,5 °C, Fühler Regal 20,5 °C)"
        self.assertEqual((answer["old"], answer["new"], answer["message"]),
                         (0.0, -1.0, f"Temperatur-Korrektur +0,0 °C → -1,0 °C{basis}."))
        self.assertIn(f"Temperatur-Korrektur Thermostat 00CC ({SONOFF}): +0 -> -10 (in 0,1 °C){basis}", "\n".join(said.output))
        self.assertEqual(self.corrections(), [-1.0])
        h = self.heater()
        self.assertEqual((h["room_temp"], h["temp_corr"], h["follow"], h["later"]), (20.5, -1.0, None, None))
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": False})
        self.assertEqual(self.choices()["sensor"], HERE)   # the page offers it first the next time
        self.assertEqual([x for x in self.steps() if "Kalibriert" in x or "Korrektur" in x],
                         ["Kalibriert nach „Regal“", "Korrektur +0,0 °C → -1,0 °C"])
        self.minute(5)
        self.assertEqual(self.corrections(), [-1.0])   # only once

    def test_the_last_half_hour(self):
        """Both on average over the same minutes – the sensor's readings from before the thermostat's first do not count."""
        self.warm()
        e, now = self.service._entry(SONOFF), time.time()

        def past(minutes: int) -> dict:
            self.service._sensor_past[HERE].clear()
            self.service._sensor_past[HERE].extend((now - 1700 + i * 60, 25.0 if i * 60 < 1700 - minutes * 60 else 19.0)
                                                   for i in range(29))
            e.temps.clear()
            e.temps.extend((now - minutes * 60 + i * 60, 208, 0) for i in range(minutes))
            return self.choices()["sensors"][0]
        row = past(24)
        self.assertEqual((row["measured"], row["shown"], row["minutes"], row["now"]), (19.0, 20.8, 24, False))   # too few
        self.assertEqual((row["why"], row["measures"], bool(row["until"])), ("Die App misst.", True, True))
        row = past(26)
        self.assertEqual((row["measured"], row["shown"], row["minutes"], row["correction"]), (19.0, 20.8, 26, -1.8))
        self.assertIn("(im Mittel der letzten 26 min: Thermostat 20,8 °C, Fühler Regal 19,0 °C)",
                      self.service.calibrate(SONOFF, {"sensor": HERE})["message"])
        self.assertEqual(self.corrections(), [-1.8])
        row = self.choices()["sensors"][0]
        self.assertEqual((row["minutes"], row["now"]), (0, False))   # with a new correction the old readings are gone
        self.minute(6)
        self.assertGreaterEqual(self.choices()["sensors"][0]["minutes"], 5)

    def test_a_silent_sensor(self):
        self.ahead += 3 * 3600
        self.say(SONOFF)
        self.minute()
        row = self.choices()["sensors"][0]
        self.assertEqual((row["measured"], row["correction"], row["now"], row["possible"], row["why"]),
                         (None, None, False, False, "Der Raumfühler meldet sich gerade nicht."))

    def test_further_than_it_can(self):
        self.service.update_sensor(HERE, {"room": self.diele})
        self.warm(W600)
        self.say(HERE, temperature=9.0)
        self.minute(30)
        row = self.choices(W600)["sensors"][0]
        self.assertEqual((row["correction"], row["now"], row["possible"]), (-11.5, True, False))
        self.assertIn("außerhalb von ±5 °C", self.refused(400, lambda: self.service.calibrate(W600, {"sensor": HERE})))
        self.assertNotIn("korrektur", self.kept(W600))

    def test_what_it_refuses(self):
        self.refused(404, lambda: self.service.calibrate(SONOFF, {"sensor": "gibt-es-nicht"}))
        text = self.refused(409, lambda: self.service.calibrate(SONOFF, {"sensor": THERE, "laufend": True}))
        self.assertIn("nur mit einem Raumfühler im selben Raum", text)
        self.refused(409, lambda: self.service.calibrate(SONOFF, {"laufend": False}))   # it does not follow one
        with self.service.store.edit() as d:   # a W600 that gets the room sensor's value: nothing to compare
            d["heaters"][W600].setdefault("w600", {})["room"] = True
        self.assertEqual(self.choices(W600)["refused"], ROOM_REGULATED)
        self.assertEqual(self.refused(409, lambda: self.service.calibrate(W600, {"sensor": HERE})), ROOM_REGULATED)
        self.assertEqual(self.corrections() + self.corrections(W600), [])

    def test_changed_since_the_last_look(self):
        """Somebody has changed the correction on the page of Zigbee2MQTT: what counts is what it had shown with the one from
        before – in half an hour it shows the same with that."""
        self.warm()
        self.z2m.report(SONOFF, local_temperature_calibration=-2, local_temperature=19.5)
        until(lambda: self.net.thermostat(SONOFF)["values"]["local_temperature_calibration"] == -2)
        answer = self.service.calibrate(SONOFF, {"sensor": HERE})
        self.assertEqual((answer["old"], answer["new"]), (-2.0, -1.0))


class Morning(Base):
    """It begins at eight in the morning."""

    def setUp(self):
        super().setUp()
        morning = datetime.combine(datetime.now().date() + timedelta(days=1), clock(8))
        self.later(morning.timestamp() - time.time())
        self.minute()

    def press(self, sensor: str = HERE, ieee: str = SONOFF, **more) -> str:
        return self.service.calibrate(ieee, {"sensor": sensor, **more})["message"]

    def waits(self, ieee: str = SONOFF) -> str | None:
        """What the page says of the calibration that waits."""
        later = self.heater(ieee)["later"]
        return later and later["why"]

    def words(self, ieee: str = SONOFF) -> list[str]:
        return [x for x in self.steps(ieee) if "alibrier" in x or "orrektur" in x]


class LaterTest(Morning):
    """„Kalibrieren“ at a moment that does not fit: the app waits for the right one."""

    def test_it_waits_for_the_right_moment(self):
        with self.assertLogs("heizapp.service", "INFO") as said:
            text = self.press()
        words = "wird nach „Regal“ kalibriert, sobald es passt, voraussichtlich bis 10:35 Uhr. " \
                "Gerade: Die App muss erst eine Stunde lang zusehen."
        self.assertEqual(text, "Vorgemerkt: Thermostat 00CC " + words)
        self.assertIn(f"INFO:heizapp.service:Thermostat 00CC ({SONOFF}) {words}", said.output)
        kept = self.kept()["korrektur"]
        self.assertRegex(kept.pop("wartet"), r"^\d{4}-\d\d-\d\dT08:01:\d\d\+")
        self.assertEqual(kept, {"sensor": HERE, "laufend": False})
        h = self.heater()
        self.assertEqual((h["follow"], h["later"]), (None, {
            "sensor": HERE, "name": "Regal", "follow": False, "rough": False, "measures": False, "until": "10:35", "when": None,
            "why": "Die App muss erst eine Stunde lang zusehen."}))
        c = self.service.calibration_choices(SONOFF)
        self.assertEqual((c["sensor"], c["follow"]), (HERE, False))
        self.warm(hours=1.9)
        self.assertEqual((self.corrections(), self.waits()), ([], "Die App misst."))
        self.minute(7)
        self.assertEqual(self.corrections(), [-1.0])
        h = self.heater()
        self.assertEqual((h["temp_corr"], h["later"], h["follow"]), (-1.0, None, None))
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": False})
        self.assertEqual(self.words(), ["Vorgemerkt: wird nach „Regal“ kalibriert, sobald es passt", "Kalibriert nach „Regal“",
                                        "Korrektur +0,0 °C → -1,0 °C"])
        self.warm()
        self.assertEqual((self.corrections(), self.service._later), ([-1.0], {}))   # only once

    def test_then_it_follows_the_sensor(self):
        self.press(laufend=True)
        self.assertEqual((self.heater()["follow"], self.heater()["later"]["follow"], self.service._follow), (None, True, {}))
        self.assertTrue(self.service.calibration_choices(SONOFF)["follow"])
        self.warm()
        h = self.heater()
        self.assertEqual((self.corrections(), h["later"], h["follow"]["name"]), ([-1.0], None, "Regal"))
        self.assertEqual(self.words(), ["Vorgemerkt: wird nach „Regal“ kalibriert, sobald es passt",
                                        "Korrektur ab jetzt laufend nach „Regal“", "Korrektur +0,0 °C → -1,0 °C"])
        self.say(SONOFF, occupied_heating_setpoint=22)
        self.minute()
        self.assertIn("sobald es passt – frühestens zweieinhalb Stunden, nachdem der Raum warm geworden ist. Gerade: Der Raum "
                      "wird erst warm.", self.press(laufend=True))   # once more: until it fits it rests
        self.minute(40)
        self.assertEqual((len(self.corrections()), self.service._follow), (1, {}))

    def test_it_has_just_got_warm(self):
        """Everything fits, only the radiator is still hot from heating up."""
        self.warm(hours=1.2)
        self.minute()
        words = "voraussichtlich bis 10:35 Uhr. Gerade: Der Raum ist gerade erst warm geworden."
        self.assertTrue(self.press().endswith(words))
        self.assertEqual((self.corrections(), self.service._later), ([], {}))
        self.warm(hours=.2)
        c = self.service.calibration_choices(SONOFF)["sensors"][0]   # the dialog says so, too
        self.assertEqual((c["name"], c["now"], c["correction"], c["until"]), ("Regal", False, -1.0, "10:35"))
        self.assertEqual(self.corrections(), [])
        self.minute(6)
        self.assertEqual(self.corrections(), [-1.0])

    def test_what_it_sees(self):
        """The rule itself has its own tests (MomentTest); here is what the app tells it."""
        self.press()
        self.warm(hours=.6)
        self.say(HERE, temperature=20.0)   # it says so, too, when the thermostat says that it is getting warm
        for change, back, why in (
                ({"system_mode": "off"}, {"system_mode": "heat"}, "Es ist ausgeschaltet."),
                ({"temporary_mode_mode": "boost"}, {"temporary_mode_mode": "disabled"}, "Der Boost läuft."),
                ({"open_window_detected": True}, {"open_window_detected": False}, "Ein Fenster ist offen."),
                ({"local_temperature": 19.9}, {"local_temperature": 21.5}, "Der Raum wird erst warm."),
                ({"local_temperature": 22.1}, {"local_temperature": 21.5}, "Es ist wärmer als eingestellt."),
                ({"occupied_heating_setpoint": 18.5}, {"occupied_heating_setpoint": 21}, "Die Temperatur ist gerade abgesenkt.")):
            self.say(SONOFF, **change)
            self.minute()
            self.assertEqual(self.waits(), why)
            self.say(SONOFF, **back)
            self.minute()
            self.assertNotEqual(self.waits(), why)
        self.assertEqual(self.waits(), "In der letzten Stunde wurde etwas umgestellt, oder ein Fenster war offen.")
        self.say(HERE, temperature=20.5)
        for sees in ({"running_state": "idle"},   # what the valve does is known – or not
                     {"running_state": "idle", "smart_temperature_control": "ON"}):
            self.warm()
            self.press()
            self.say(SONOFF, **sees)
            self.minute(61)
            self.say(SONOFF)
            self.press()
            self.assertEqual(self.waits(), "Der Heizkörper ist kalt.", sees)

    def test_it_looks_by_itself(self):
        """In the app's loop, not only when somebody opens the page."""
        self.press()
        self.say(SONOFF, system_mode="off")
        self.ahead += 60
        self.service.poll_interval = 0
        with mock.patch.object(self.service, "_record", side_effect=self.service._stop.set) as rounds:
            self.service._run()
        self.assertEqual((rounds.call_count, self.waits()), (1, "Es ist ausgeschaltet."))

    def test_a_sensor_from_elsewhere_is_carried_there(self):
        """What it measured before someone chose it does not count: it was in another room then."""
        self.say(THERE, temperature=10.0)
        self.warm()
        self.say(THERE, temperature=22.5)
        self.assertIn("voraussichtlich bis 11:05 Uhr. Gerade: Die App misst.", self.press(THERE))
        self.minute(29)
        self.assertEqual((self.corrections(), self.heater()["later"]["measures"]), ([], True))
        self.minute()
        self.assertEqual((self.corrections(), self.kept()["korrektur"]), ([1.0], {"sensor": THERE, "laufend": False}))

    def test_it_says_how_warm_it_is_only_when_asked(self):
        """A SONOFF „Ab Werk“ says so by itself after 0.5 °C only: from the press on the app asks it every five minutes, and only
        that half hour counts."""
        self.warm()
        self.minute()
        before = len(self.commands("get", SONOFF))
        self.press()
        self.minute(29)
        until(lambda: len(self.commands("get", SONOFF)) >= before + 6)
        self.assertEqual(self.corrections(), [])
        self.minute()
        self.assertEqual(self.corrections(), [-1.0])

    def test_it_is_lowered_before(self):
        """A bathroom that is warm for two hours only: the last half hour in which everything else fitted has to do."""
        self.press()
        self.warm(hours=1.2)
        self.say(HERE, temperature=20.1)
        self.minute(30)
        self.assertEqual(self.corrections(), [])
        self.say(SONOFF, occupied_heating_setpoint=17)
        self.say(HERE, temperature=25)
        self.minute()
        self.assertEqual((self.corrections(), self.waits()), ([-1.4], None))

    def test_the_best_half_hour_so_far(self):
        """It goes out only when nothing speaks against it, and it still counts when someone ticks „Laufend nachstellen“ later."""
        self.press()
        self.warm(hours=1.2)
        self.press(laufend=True)
        self.service.update_sensor(HERE, {"room": self.diele})
        self.say(SONOFF, occupied_heating_setpoint=17)
        self.minute(2)
        self.assertEqual((self.corrections(), self.waits()), ([], "Der Raumfühler ist nicht mehr im selben Raum."))
        self.service.update_sensor(HERE, {"room": self.bad})
        self.minute()
        self.assertEqual((self.corrections(), self.heater()["follow"]["name"]), ([-1.0], "Regal"))

    def test_the_best_half_hour_of_another_sensor(self):
        self.press()
        self.warm(hours=1.2)
        self.press(THERE)
        self.say(SONOFF, occupied_heating_setpoint=17)
        self.minute(2)
        self.assertEqual((self.corrections(), self.waits()), ([], "Die Temperatur ist gerade abgesenkt."))

    def test_it_is_lowered_much_too_early(self):
        self.press()
        self.warm(hours=.8)   # twenty minutes in which it fits
        self.say(SONOFF, occupied_heating_setpoint=17)
        self.minute(3)
        self.assertEqual((self.corrections(), self.waits(), self.heater()["later"]["until"]),
                         ([], "Die Temperatur ist gerade abgesenkt.", None))
        self.say(SONOFF, occupied_heating_setpoint=21)
        self.warm()
        self.assertEqual(self.corrections(), [-1.0])   # the next day

    def test_after_a_day(self):
        """It never is warm for two hours: after a day the best half hour so far has to do – or the next one."""
        self.press()
        self.warm(hours=1.2)
        self.say(SONOFF, local_temperature=19.5)
        self.say(HERE, temperature=18.5)
        self.minute(5)
        self.assertEqual((self.corrections(), self.waits()), ([], "Der Raum wird erst warm."))
        self.later(20 * 3600)
        self.minute(5)
        self.assertEqual(self.corrections(), [])
        self.later(3 * 3600)
        self.minute(5)
        self.assertEqual(self.corrections(), [-1.0])   # not what it shows now
        self.service.calibrate(SONOFF, {"correction": 0})
        self.press()
        self.later(24 * 3600)
        self.minute(2)
        self.assertEqual((self.corrections(), bool(self.waits())), ([-1.0, 0], True))   # there was none: it goes on waiting
        self.say(SONOFF, local_temperature=21.5)
        self.say(HERE, temperature=20.5)
        self.warm(hours=1.1)
        self.assertEqual(self.corrections(), [-1.0, 0, -1.0])

    def test_nobody_leaves_a_sensor_there_for_days(self):
        self.press(THERE)
        self.later(23.9 * 3600)
        self.minute()
        self.assertTrue(self.waits())
        self.later(600)
        with self.assertLogs("heizapp.service", "WARNING") as said:
            self.minute()
        self.assertEqual(said.output, [f"WARNING:heizapp.service:Thermostat 00CC ({SONOFF}): nicht kalibriert. Einen Tag lang "
                                       "hat es nicht gepasst."])
        self.assertEqual((self.waits(), self.kept()["korrektur"]), (None, {"sensor": THERE, "laufend": False}))
        self.assertEqual(self.steps()[-1], "Nicht kalibriert: Einen Tag lang hat es nicht gepasst.")
        self.warm()
        self.assertEqual(self.corrections(), [])

    def test_no_longer(self):
        self.press(laufend=True)
        self.assertEqual(self.service.calibrate(SONOFF, {"laufend": False})["message"],
                         "Thermostat 00CC: Nicht mehr zum Kalibrieren vorgemerkt. Es bleibt bei +0,0 °C.")
        self.assertEqual((self.waits(), self.kept()["korrektur"]), (None, {"sensor": HERE, "laufend": False}))
        self.assertEqual(self.words()[-1], "Nicht mehr zum Kalibrieren vorgemerkt")
        self.assertIn("Es ist nichts vorgemerkt", self.refused(409, lambda: self.service.calibrate(SONOFF, {"laufend": False})))
        self.press()
        text = self.service.calibrate(SONOFF, {"correction": 0.4})["message"]   # by hand
        self.assertEqual(text, "Temperatur-Korrektur +0,0 °C → +0,4 °C. Auf den passenden Moment wartet die App nicht mehr.")
        self.assertNotIn("korrektur", self.kept())
        self.warm()
        self.assertEqual(self.corrections(), [0.4])

    def test_pressed_again(self):
        """With the same sensor it goes on from where it was, with another one it begins anew."""
        since = lambda: self.kept()["korrektur"]["wartet"]   # noqa: E731
        self.warm()
        self.press()
        first = since()
        self.minute(20)
        self.press(laufend=True)
        self.assertEqual((since(), self.kept()["korrektur"]["laufend"]), (first, True))
        self.press(THERE)
        self.assertGreater(since(), first)
        self.press()
        self.assertGreater(since(), first)
        self.minute(29)
        self.assertEqual(self.corrections(), [])
        self.minute()
        self.assertEqual((self.corrections(), self.heater()["follow"]), ([-1.0], None))

    def test_a_lost_write_is_tried_again(self):
        self.press()
        self.warm(hours=1.9)
        self.z2m.asleep.add(SONOFF)
        with mock.patch.object(trv.Thermostat, "answer", 0.1), self.assertLogs("heizapp.service", "WARNING") as said:
            self.minute(9)
            self.assertEqual(len(self.corrections()), 1)   # not again at once …
            self.minute(3)                                 # … but after five minutes
        self.assertEqual(said.output, [f"WARNING:heizapp.service:Thermostat 00CC ({SONOFF}): Kalibrieren hat nicht geklappt "
                                       f"(Korrektur nicht übernommen: {trv.NOT_ANSWERED})"])   # said once
        self.assertEqual((len(self.corrections()), bool(self.waits())), (2, True))
        self.z2m.asleep.clear()
        self.minute(5)
        self.assertEqual((self.corrections(), self.waits(), self.heater()["temp_corr"]), ([-1.0] * 3, None, -1.0))

    def test_further_than_it_can(self):
        self.service.update_sensor(HERE, {"room": self.diele})
        self.press(ieee=W600)
        self.say(HERE, temperature=9.0)
        self.warm(W600)
        reason = "Die nötige Korrektur (-11,5 °C) liegt außerhalb von ±5 °C – bitte die Messung prüfen."
        self.assertEqual((self.steps(W600)[-1], self.waits(W600)), ("Nicht kalibriert: " + reason, None))
        self.minute(10)
        self.assertEqual((self.corrections(W600), self.steps(W600).count("Nicht kalibriert: " + reason)), ([], 1))

    def test_what_stops_it(self):
        self.press(laufend=True)
        self.service.update_sensor(HERE, {"room": self.diele})
        self.warm()
        self.assertEqual((self.waits(), self.corrections()), ("Der Raumfühler ist nicht mehr im selben Raum.", []))
        self.service.update_sensor(HERE, {"room": self.bad})
        self.minute()
        self.assertEqual((self.waits(), self.corrections()), (None, [-1.0]))
        self.press()
        self.ahead += 3 * 3600
        self.say(SONOFF)
        self.minute()
        self.assertEqual(self.waits(), "Der Raumfühler meldet sich gerade nicht.")
        self.service._entry(SONOFF).online = False
        self.assertEqual(self.waits(), "Das Thermostat antwortet nicht.")
        self.later(0)
        self.minute()
        self.service.update_sensor(THERE, {"room": self.diele})
        self.press(THERE, W600)
        self.service.set_temp_source(W600, {"room": True})
        self.warm(W600)
        self.assertEqual(self.waits(W600), "Das Thermostat bekommt gerade selbst den Wert des Raumfühlers („Regelt nach“).")

    def test_it_does_not_answer(self):
        self.press()
        self.warm(hours=1.2)
        for _ in range(24):   # its battery is empty; after a day the half hour from before would do
            self.ahead += 3600
            self.say(HERE)
        self.minute(6)
        self.assertEqual((self.waits(), self.service._later[SONOFF]["failed"]), ("Das Thermostat antwortet nicht.", 0))
        self.say(SONOFF)
        self.minute()
        self.assertEqual(self.corrections(), [-1.0])

    def test_a_write_takes_its_time(self):
        """Up to a minute, it sleeps – no second one meanwhile."""
        self.press()
        self.warm(hours=1.9)
        self.minute(4)
        self.ahead += 120
        self.service._moments_look()
        with mock.patch.object(self.service, "_pool") as pool:
            self.service._later_tick()
            self.service._later_tick()
        self.assertEqual(pool.submit.call_count, 1)

    def test_not_during_a_firmware_update(self):
        self.press()
        self.warm(hours=1.9)
        with mock.patch.object(self.net, "firmware_job", return_value={"state": "running"}), \
                self.assertNoLogs("heizapp.service", "WARNING"):   # it does not even try
            self.minute(10)
        self.assertEqual(self.corrections(), [])
        self.minute()
        self.assertEqual(self.corrections(), [-1.0])

    def test_the_sensor_is_gone(self):
        self.press()
        self.minute()
        self.assertEqual(list(self.service._later), [SONOFF])
        self.service.forget_thermostat(HERE)
        self.minute()
        self.assertEqual((self.waits(), self.service._later), (None, {}))
        self.assertNotIn("korrektur", self.kept())
        with self.service.store.edit() as d:   # as if somebody had put such a data.json there
            d["heaters"][SONOFF]["korrektur"] = {"sensor": "nobody", "laufend": False, "wartet": self.service._iso(time.time())}
        self.minute()
        self.assertEqual((self.waits(), self.service._later), (None, {}))

    def test_called_off_while_it_is_written(self):
        self.press()
        e, kept = self.service._entry(SONOFF), dict(self.kept()["korrektur"])
        pair = {"measured": 20.5, "shown": 21.5, "minutes": 30, "corr": 0}
        self.service.calibrate(SONOFF, {"laufend": False})
        self.assertEqual(self.service._calibrate(e, {}, HERE, False, pair, waited=kept), {})
        self.service._give_up(e, kept, "nie")
        self.assertEqual((self.corrections(), self.steps()[-1]), ([], "Nicht mehr zum Kalibrieren vorgemerkt"))

    def test_after_a_restart_of_the_app(self):
        """The Verlauf says how it was before: only half an hour of measuring is missing."""
        self.press()
        self.say(SONOFF, running_state="heat")
        for i in range(150):
            self.ahead += 60
            self.service._moments_look()
            self.service._record()
            if i % 60 == 59:
                self.later(0)
        self.service.history.flush()
        self.service = self.make_service()
        self.assertEqual(self.waits(), "Die App ist gerade erst gestartet.")
        self.service.poll_all()
        self.service._record()
        self.minute()
        self.assertEqual((self.waits(), self.heater()["later"]["until"]), ("Die App misst.", "11:00"))
        self.minute(24)
        self.assertEqual(self.corrections(), [])
        self.minute(2)
        self.assertEqual(self.corrections(), [-1.0])

    def test_a_restart_at_night(self):
        """Only yesterday's part of the Verlauf knows that it is lowered."""
        today = (datetime.now() + timedelta(seconds=self.ahead)).date()
        night = datetime.combine(today + timedelta(days=1), clock(2)).timestamp()
        for i in range(16 * 12):   # five minutes each, up to two o'clock
            t = night - 16 * 3600 + i * 300
            temp, setpoint = (210, 210) if t < night - 4 * 3600 else (172, 170)
            self.service.history.sample(t, [{"id": SONOFF, "online": True, "temp": temp, "soll": setpoint,
                                             "heating": True, "window": False, "valve": 5}], [])
        self.service.history.flush()
        self.later(night - time.time())
        self.say(SONOFF, local_temperature=17.2, occupied_heating_setpoint=17)
        self.service = self.make_service()
        self.service.poll_all()
        self.service._record()
        self.minute()
        self.press()
        self.assertEqual(self.waits(), "Die Temperatur ist gerade abgesenkt.")

    def test_no_recordings(self):
        """Without them (the clock is not right yet, say) the app begins after a few minutes from nothing."""
        self.service = self.make_service()
        with mock.patch.object(Service, "_record"):
            self.minute(5)
            self.assertEqual(self.service._entry(SONOFF).moments, {})
            self.service._started -= 180
            self.minute()
        self.assertEqual({by: m.why for by, m in self.service._entry(SONOFF).moments.items()}, {None: "neu", HERE: "neu"})


class AtOnceTest(Morning):
    """„Jetzt kalibrieren“: at a moment that does not fit it goes by what both show now – and the app goes over it once more as
    soon as one does."""

    def press(self, sensor: str = HERE, ieee: str = SONOFF, **more) -> str:
        return super().press(sensor, ieee, jetzt=True, **more)

    def test_at_once_and_once_more(self):
        why = "Die App muss erst eine Stunde lang zusehen."
        with self.assertLogs("heizapp.service", "INFO") as said:
            text = self.press()
        basis = " (gerade: Thermostat 21,5 °C, Fühler Regal 20,5 °C)"
        self.assertEqual(text, f"Temperatur-Korrektur +0,0 °C → -1,0 °C{basis}. Vorläufig: Die App rechnet von selbst noch "
                               "einmal nach, sobald es passt.")
        self.assertIn(f"INFO:heizapp.service:Temperatur-Korrektur Thermostat 00CC ({SONOFF}): +0 -> -10 (in 0,1 °C){basis}, "
                      f"vorläufig: {why}", said.output)
        self.assertEqual(self.corrections(), [-1.0])
        kept = self.kept()["korrektur"]
        self.assertRegex(kept.pop("wartet"), r"^\d{4}-\d\d-\d\dT08:01:\d\d\+")
        self.assertEqual(kept, {"sensor": HERE, "laufend": False, "vorab": True})
        h = self.heater()
        self.assertEqual((h["temp_corr"], h["room_temp"], h["follow"], h["later"]), (-1.0, 20.5, None, {
            "sensor": HERE, "name": "Regal", "follow": False, "rough": True, "why": why, "measures": False, "until": "10:35",
            "when": None}))
        self.say(HERE, temperature=20.1)   # with a warm radiator it is another one
        self.warm()
        self.assertEqual((self.corrections(), self.waits()), ([-1.0, -1.4], None))
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": False})
        self.assertEqual(self.words(), ["Vorläufig kalibriert nach „Regal“", "Korrektur +0,0 °C → -1,0 °C",
                                        "Kalibriert nach „Regal“", "Korrektur -1,0 °C → -1,4 °C"])
        self.say(HERE, temperature=19.5)
        self.warm()
        self.assertEqual((len(self.corrections()), self.service._later), (2, {}))   # only once more

    def test_when_it_fits(self):
        """Then there is nothing to go over."""
        self.service.set_regulation(SONOFF, {"mode": "gleich"})
        self.service._steady_tick()
        self.warm()
        self.assertTrue(self.press().endswith(" (im Mittel der letzten 29 min: Thermostat 21,5 °C, Fühler Regal 20,5 °C)."))
        self.assertEqual((self.corrections(), self.waits(), self.kept()["korrektur"]),
                         ([-1.0], None, {"sensor": HERE, "laufend": False}))
        self.assertEqual(self.words()[-2], "Kalibriert nach „Regal“")

    def test_a_sensor_from_elsewhere(self):
        """Somebody has only just carried it there: what it measured in the other room does not count."""
        self.say(THERE, temperature=10.0)
        self.minute(20)
        self.say(THERE, temperature=22.5)
        self.minute()
        row = self.service.calibration_choices(SONOFF)["sensors"][1]
        self.assertEqual((row["name"], row["measured"], row["minutes"], row["correction"]), ("Wandern", 22.5, 0, 1.0))
        super().press(THERE)   # it is to wait first …
        self.minute(10)
        self.say(THERE, temperature=23.9)
        self.minute(10)
        row = self.service.calibration_choices(SONOFF)["sensors"][1]
        self.assertAlmostEqual(row["measured"], 23.2, delta=.05)   # … since then it lies there
        self.assertIn((row["minutes"], row["correction"]), ((19, 1.8), (20, 1.6)))   # with or without the minute of the press
        self.assertRegex(self.press(THERE), r" \(im Mittel der letzten (19|20) min: Thermostat 21,5 °C, "
                                            r"Fühler Wandern 23,2 °C\)\.")
        self.assertEqual(self.corrections(), [row["correction"]])
        self.assertIn("T08:22:", self.kept()["korrektur"]["wartet"])   # it still counts from the first press

    def test_a_thermostat_nobody_asks(self):
        """A SONOFF „Ab Werk“ says how warm it is only after 0.5 °C: its last half hour may be an old value – the page has just
        asked it for a new one. A W600 says so in halves of a degree at any time."""
        self.minute(20)
        self.say(SONOFF, local_temperature=21.1)
        self.minute()
        self.assertIn(" (gerade: Thermostat 21,1 °C, Fühler Regal 20,5 °C).", self.press())
        self.assertEqual(self.corrections(), [-0.6])
        self.service.update_sensor(THERE, {"room": self.diele})
        self.assertIn(" (im Mittel der letzten 21 min: Thermostat 20,5 °C, Fühler Wandern 22,5 °C).", self.press(THERE, W600))
        self.assertEqual(self.corrections(W600), [2.0])

    def test_it_still_shows_the_old_temperature(self):
        """After a new correction it may say its new temperature only later. Pressed again, it is not corrected twice."""
        self.z2m.lingering.update((SONOFF, W600))
        self.press()
        self.minute()
        self.assertEqual((self.heater()["room_temp"], self.heater()["temp_corr"]), (21.5, -1.0))
        row = self.service.calibration_choices(SONOFF)["sensors"][0]
        self.assertEqual((row["shown"], row["correction"]), (20.5, -1.0))
        self.press()
        self.service.calibrate(SONOFF, {"measured": 20.5})   # by one's own thermometer neither
        self.minute(8)
        self.press()
        self.assertEqual(set(self.corrections()), {-1.0})
        self.assertEqual(self.service.calibration_choices(SONOFF)["sensors"][0]["minutes"], 0)   # what it still shows
        self.say(SONOFF, local_temperature=20.5)   # there it is
        self.minute(8)
        e = self.service._entry(SONOFF)
        self.assertEqual([x for _, x, corr in e.temps if corr == -10], [205] * 8)
        self.press()
        self.assertEqual(set(self.corrections()), {-1.0})
        self.service.update_sensor(THERE, {"room": self.diele})
        self.press(THERE, W600)
        self.minute(20)
        self.press(THERE, W600)   # the same once more: that does not make it wait any longer
        self.minute(11)
        self.assertEqual(self.corrections(W600)[-1], 2.0)
        row = self.service.calibration_choices(W600)["sensors"][0]   # half an hour later it is taken at its word
        self.assertEqual((row["name"], row["shown"], row["correction"]), ("Wandern", 20.5, 4.0))

    def test_back_to_nought_and_again(self):
        """„Korrektur auf 0 setzen“ and pressed again, while it still shows the temperature from before all that."""
        self.z2m.lingering.add(SONOFF)
        self.press()
        self.service.calibrate(SONOFF, {"correction": 0})
        self.press()
        self.assertEqual((self.corrections(), self.heater()["room_temp"]), ([-1.0, 0, -1.0], 21.5))
        self.say(SONOFF, local_temperature=20.5)   # there it is
        self.service.calibrate(SONOFF, {"correction": 0})
        self.say(SONOFF, local_temperature=21.5)   # … and there again
        self.minute()
        self.press()
        self.assertEqual(self.corrections()[3:], [0, -1.0])

    def test_then_it_follows_the_sensor(self):
        self.press(laufend=True)
        h = self.heater()
        self.assertEqual((self.corrections(), h["follow"], h["later"]["follow"], self.service._follow), ([-1.0], None, True, {}))
        self.say(HERE, temperature=20.1)
        self.warm()
        self.assertEqual((self.corrections(), self.waits(), self.heater()["follow"]["name"]), ([-1.0, -1.4], None, "Regal"))
        self.assertEqual(self.words()[2], "Korrektur ab jetzt laufend nach „Regal“")

    def test_ticked_afterwards(self):
        """„Laufend nachstellen“ without another correction: that this one is to be gone over stays as it is."""
        self.press()
        since = self.kept()["korrektur"]["wartet"]
        self.minute(5)
        super().press(laufend=True)
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": True, "wartet": since, "vorab": True})
        self.assertEqual((self.corrections(), self.heater()["later"]["rough"]), ([-1.0], True))
        super().press(THERE)   # by another one it is only noted
        self.assertEqual(self.heater()["later"]["rough"], False)

    def test_ended(self):
        self.press()
        self.assertEqual(self.service.calibrate(SONOFF, {"laufend": False})["message"],
                         "Thermostat 00CC: Korrektur wird nicht mehr nachgerechnet. Es bleibt bei -1,0 °C.")
        self.assertEqual((self.waits(), self.kept()["korrektur"]), (None, {"sensor": HERE, "laufend": False}))
        self.assertEqual(self.words()[-1], "Korrektur wird nicht mehr nachgerechnet")
        self.say(HERE, temperature=20.1)
        self.warm()
        self.assertEqual(self.corrections(), [-1.0])

    def test_it_never_fits(self):
        self.press(THERE)
        self.later(24 * 3600)
        with self.assertLogs("heizapp.service", "WARNING") as said:
            self.minute()
        self.assertEqual(said.output, [f"WARNING:heizapp.service:Thermostat 00CC ({SONOFF}): nicht nachgerechnet. Einen Tag lang "
                                       "hat es nicht gepasst."])
        self.assertEqual((self.steps()[-1], self.waits(), self.corrections()),
                         ("Nicht nachgerechnet: Einen Tag lang hat es nicht gepasst.", None, [1.0]))

    def test_further_than_it_can(self):
        self.service.update_sensor(HERE, {"room": self.diele})
        self.say(HERE, temperature=9.0)
        self.minute()
        row = self.service.calibration_choices(W600)["sensors"][0]
        self.assertEqual((row["name"], row["now"], row["correction"], row["possible"]), ("Regal", False, -11.5, False))
        self.assertIn("außerhalb von ±5 °C", self.refused(400, lambda: self.press(ieee=W600)))
        self.assertNotIn("korrektur", self.kept(W600))
        self.assertEqual((self.corrections(W600), self.waits(W600)), ([], None))

    def test_nothing_to_go_by(self):
        self.ahead += 3 * 3600
        self.say(SONOFF)
        self.minute()
        self.assertIn("keinen aktuellen Messwert", self.refused(409, self.press))
        self.assertEqual((self.corrections(), self.waits()), ([], None))

    def test_after_a_restart_of_the_app(self):
        self.press()
        self.service = self.make_service()
        self.minute()
        self.assertTrue(self.heater()["later"]["rough"])
        self.say(HERE, temperature=20.1)
        self.warm()
        self.minute(5)
        self.assertEqual((self.corrections(), self.waits()), ([-1.0, -1.4], None))

    def test_the_overview_for_the_help(self):
        self.press()
        overview = Support(self.service)._overview(datetime.now().astimezone(), None)
        self.assertIn(" · Korrektur -1,0 °C · vorläufig nach „Regal“ kalibriert, wird nachgerechnet, sobald es passt. "
                      "Gerade: Die App muss erst eine Stunde lang zusehen. · ", overview)


class TooLittleTest(Base):
    """An Aqara that shows 3 °C less than the room sensor beside it, as the real one on 28.12.2026: it never gets as warm as set –
    and needs the calibration all the more. It begins at eight in the morning."""

    def setUp(self):
        super().setUp()
        morning = datetime.combine(datetime.now().date() + timedelta(days=1), clock(8))
        self.later(morning.timestamp() - time.time())
        self.service.update_sensor(THERE, {"room": self.diele})
        self.say(THERE, temperature=21.4)
        self.say(W600, local_temperature=18.5)   # set to 21 °C
        self.z2m.valves[W600] = 24
        self.go(2)

    def go(self, minutes: int) -> None:
        """So many minutes later – the app looks whether it fits, and every ten it asks how far the valve is open."""
        e = self.service._entry(W600)
        for i in range(minutes):
            if i % 10 == 0:
                self.later(0)
                e.device._position_asked = 0
                self.service._w600_tick()
                until(lambda: not e.device._busy)
                time.sleep(0.02)
                self.assertEqual(e.device.opening(), self.z2m.valves[W600])
            self.minute()

    def press(self, sensor: str = THERE) -> str:
        return self.service.calibrate(W600, {"sensor": sensor})["message"]

    def why(self) -> str | None:
        later = self.heater(W600)["later"]
        return later and later["why"]

    def test_the_room_sensor_says_that_it_is_warm(self):
        self.assertIn("voraussichtlich bis 10:35 Uhr. Gerade: Die App muss erst eine Stunde lang zusehen.", self.press())
        self.go(148)
        self.assertEqual((self.corrections(W600), self.why()), ([], "Die App misst."))
        self.go(3)
        self.assertEqual((self.corrections(W600), self.why(), self.heater(W600)["temp_corr"]), ([2.9], None, 2.9))

    def test_the_room_really_gets_warm_only_now(self):
        self.say(THERE, temperature=20.0)
        self.press()
        self.go(160)
        self.assertEqual((self.corrections(W600), self.why()), ([], "Der Raum wird erst warm."))
        self.say(THERE, temperature=20.1)
        self.go(2)
        self.assertEqual(self.why(), "Der Raum ist gerade erst warm geworden.")

    def test_only_the_chosen_one_counts(self):
        """Another room sensor in the room lies in a cool corner – or in the sun."""
        self.service.update_sensor(HERE, {"room": self.diele})
        self.say(HERE, temperature=19.0)
        self.press(HERE)
        self.go(151)
        self.assertEqual((self.corrections(W600), self.why()), ([], "Der Raum wird erst warm."))
        c = self.service.calibration_choices(W600)
        self.assertEqual({s["name"]: (s["now"], s["why"], s["correction"]) for s in c["sensors"]},
                         {"Regal": (False, "Der Raum wird erst warm.", 0.5), "Wandern": (True, None, 2.9)})
        self.assertIsNone(c["why"])   # one's own thermometer: the warmest in the room says that it is warm
        self.press()
        self.assertEqual(self.corrections(W600), [2.9])   # by the other one it fits at once

    def test_the_valve_is_measured_meanwhile(self):
        """„Einmessen“ shuts the valve for a while, and afterwards the app sets it lower for some minutes: what it shows then does
        not count, nor for an hour after that."""
        e = self.service._entry(W600)
        self.go(151)
        self.service.calibrate_valve(W600)
        self.go(1)
        self.assertIn("Gerade: Das Ventil wird eingemessen.", self.press())
        self.service.poll_all()
        self.assertTrue(e.steady[3])   # for „Laufend nachstellen“ these minutes do not count either
        before = e.steady_since
        self.go(10)
        self.go(1)                     # now it is set lower
        self.assertEqual(self.net.thermostat(W600)["values"]["occupied_heating_setpoint"], 18)
        self.assertEqual((self.why(), self.heater(W600)["setpoint"]), ("Das Ventil wird eingemessen.", 21.0))
        self.go(10)
        self.go(1)                     # … and back again
        self.assertEqual(self.why(), "In der letzten Stunde wurde etwas umgestellt, oder ein Fenster war offen.")
        self.service.poll_all()
        self.assertGreater(e.steady_since, before)
        self.go(89)
        self.assertEqual((self.corrections(W600), self.why()), ([], "Die App misst."))
        self.go(3)
        self.assertEqual((self.corrections(W600), self.why()), ([2.9], None))

    def test_nobody_has_to_wait(self):
        """It opens only bit by bit: „Jetzt kalibrieren“ goes by the cold radiator – and once more when that is warm."""
        self.z2m.valves[W600] = 17
        self.go(180)
        text = self.press()
        self.assertTrue(text.endswith(", sobald es passt – frühestens eine halbe Stunde, nachdem der Heizkörper wieder warm "
                                      "geworden ist. Gerade: Der Heizkörper ist kalt."), text)
        self.assertEqual(self.corrections(W600), [])
        text = self.service.calibrate(W600, {"sensor": THERE, "jetzt": True})["message"]
        self.assertTrue(text.startswith("Temperatur-Korrektur +0,0 °C → +2,9 °C (im Mittel der letzten "), text)
        self.assertEqual((self.corrections(W600), self.why()), ([2.9], "Der Heizkörper ist kalt."))
        self.z2m.valves[W600] = 24
        self.say(W600, local_temperature=21.5)   # beside a warm radiator it shows too much now
        self.say(THERE, temperature=20.9)
        self.go(35)
        self.assertEqual((self.corrections(W600), self.why()), ([2.9, 2.3], None))

    def test_a_valve_that_is_hardly_open(self):
        """When the real one heats it is open 20 % and more; up to 11 % it got colder there."""
        self.go(151)
        self.z2m.valves[W600] = 19
        self.go(58)
        self.press()
        self.assertEqual(self.corrections(W600), [2.9])   # for an hour the radiator is warm enough
        self.service.calibrate(W600, {"correction": 0})
        self.say(W600, local_temperature=18.5)
        self.go(5)
        self.press()
        self.assertEqual((len(self.corrections(W600)), self.why()), (2, "Der Heizkörper ist kalt."))
        self.z2m.valves[W600] = 20
        self.go(1)
        self.assertEqual(self.why(), "Die App misst.")

    def restart(self) -> None:
        self.service.history.flush()
        self.service = self.make_service()
        self.service.poll_all()
        self.service._record()
        self.service._w600_tick()   # how far it is open the app has to ask again
        time.sleep(0.05)
        self.minute()

    def test_after_a_restart_of_the_app(self):
        """The Verlauf knows the room sensor, too – and that a few per cent are not heating."""
        for opening, why in ((24, "Die App misst."), (19, "Der Heizkörper ist kalt.")):
            self.z2m.valves[W600] = opening
            self.go(151)
            self.restart()
            self.press()
            self.assertEqual(self.why(), why)

    def test_a_sonoff_heats_with_a_few_per_cent(self):
        """In „Gleichmäßig“ it is open 5 % for hours. Only an Aqara opens so far that it has to be more."""
        self.say(SONOFF, smart_temperature_control="OFF", heating_valve_position=5, idle_valve_position=0, running_state="heat")
        self.go(165)
        self.assertEqual(self.service._entry(SONOFF).device.opening(), 5)
        for _ in range(2):   # by the app's looks, then by the Verlauf
            self.assertIsNone(self.service.calibration_choices(SONOFF)["why"])
            self.restart()
        self.say(SONOFF, heating_valve_position=2)   # 2 % is like closed (27.12.2026, a real radiator)
        self.go(65)
        for _ in range(2):
            self.assertEqual(self.service.calibration_choices(SONOFF)["why"], "Der Heizkörper ist kalt.")
            self.restart()

    def test_one_from_elsewhere_after_a_restart(self):
        """How warm it was where the room sensor lay before does not count – in the Verlauf neither."""
        self.service.update_sensor(THERE, {"room": None})
        self.go(151)
        self.press()
        for _ in range(2):
            self.go(1)
            self.assertEqual(self.why(), "Der Raum ist gerade erst warm geworden.")
            self.restart()


class FollowingTest(Base):
    """„Laufend nachstellen“ – with three calm looks instead of a hundred."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(korrektur, "ENOUGH", 3)
        patcher.start()
        self.addCleanup(patcher.stop)

    def on(self) -> None:
        """Ticked at the right moment. Nobody has asked the thermostat all the time how warm it is: half an hour later it gets its
        first correction, and from then on the app follows the room sensor."""
        self.warm()
        self.service.calibrate(SONOFF, {"sensor": HERE, "laufend": True})
        self.minute(30)
        self.assertEqual(self.corrections()[-1], -1.0)
        self.later(3700)   # an hour later it is calm
        self.minute()

    def test_on_and_off(self):
        self.on()
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": True})
        self.assertEqual(self.heater()["follow"], {"sensor": HERE, "name": "Regal", "waits": None})
        self.assertEqual((self.service.calibration_choices(SONOFF)["follow"], self.corrections()), (True, [-1.0]))
        self.minute(5)
        self.assertEqual(self.corrections(), [-1.0])   # it fits
        self.say(HERE, temperature=19.5)   # it gets colder outside: the thermostat shows 1 °C too much again
        self.minute(2)
        self.later(3 * 3600)
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.minute(3)
        self.assertIn(f"Thermostat Thermostat 00CC ({SONOFF}): Korrektur nachgestellt nach „Regal“", "\n".join(said.output))
        self.assertEqual(self.corrections(), [-1.0, -1.4])   # in small steps
        self.assertEqual((self.heater()["temp_corr"], self.heater()["room_temp"]), (-1.4, 20.1))
        self.minute(5)
        self.assertEqual(len(self.corrections()), 2)   # … an hour apart
        self.later(3700)
        self.minute(3)
        self.assertEqual(self.corrections()[2:], [-1.8])
        self.assertEqual([x for x in self.steps() if "orrektur" in x],
                         ["Korrektur ab jetzt laufend nach „Regal“", "Korrektur +0,0 °C → -1,0 °C",
                          "Korrektur nachgestellt nach „Regal“", "Korrektur -1,0 °C → -1,4 °C",
                          "Korrektur nachgestellt nach „Regal“", "Korrektur -1,4 °C → -1,8 °C"])
        answer = self.service.calibrate(SONOFF, {"laufend": False})
        self.assertEqual(answer["message"], "Thermostat 00CC: Korrektur wird nicht mehr laufend nachgestellt. Es bleibt bei "
                                            "-1,8 °C.")
        self.later(3700)
        self.minute(4)
        self.assertEqual((len(self.corrections()), self.heater()["follow"]), (3, None))
        self.assertEqual(self.service.calibration_choices(SONOFF)["sensor"], HERE)

    def test_it_still_shows_the_old_temperature(self):
        """Somebody opens „Kalibrieren“ right after the app has corrected it by itself."""
        self.on()
        self.minute(5)
        self.z2m.lingering.add(SONOFF)
        self.say(HERE, temperature=19.5)
        self.minute(2)
        self.later(3 * 3600)
        self.minute(3)
        self.assertEqual((self.corrections(), self.heater()["room_temp"]), ([-1.0, -1.4], 20.5))
        row = self.service.calibration_choices(SONOFF)["sensors"][0]
        self.assertEqual((row["shown"], row["correction"]), (20.1, -2.0))

    def test_by_hand_ends_it(self):
        self.on()
        answer = self.service.calibrate(SONOFF, {"correction": 0})
        self.assertTrue(answer["message"].endswith(" Laufend nachgestellt wird sie nicht mehr."), answer["message"])
        self.assertNotIn("korrektur", self.kept())
        self.later(3700)
        self.minute(4)
        self.assertEqual((self.corrections(), self.heater()["follow"]), ([-1.0, 0], None))
        self.on()   # … and calibrating once by the sensor ends it too
        self.warm()
        self.assertIn(" Laufend nachgestellt wird sie nicht mehr.", self.service.calibrate(SONOFF, {"sensor": HERE})["message"])
        self.assertEqual(self.kept()["korrektur"], {"sensor": HERE, "laufend": False})

    def test_at_once(self):
        """With „Gleichmäßig“ the app asks the thermostat all the time how warm it is: then the last half hour counts."""
        self.service.set_regulation(SONOFF, {"mode": "gleich"})
        self.service._steady_tick()
        self.warm()
        answer = self.service.calibrate(SONOFF, {"sensor": HERE, "laufend": True})
        self.assertEqual((answer["new"], self.corrections()), (-1.0, [-1.0]))
        self.assertTrue(answer["message"].endswith(" Die App stellt sie ab jetzt laufend nach."), answer["message"])

    def test_when_it_waits(self):
        self.on()
        self.say(HERE, temperature=19.5)
        self.service.update_sensor(HERE, {"room": self.diele})
        self.minute(4)
        self.assertEqual(self.heater()["follow"]["waits"], "Der Raumfühler ist nicht mehr im selben Raum.")
        self.service.update_sensor(HERE, {"room": self.bad})
        self.ahead += 3 * 3600   # the sensor is silent
        for _ in range(4):
            self.say(SONOFF)
            self.minute()
        self.assertEqual(self.heater()["follow"]["waits"], "Der Raumfühler meldet sich gerade nicht.")
        self.say(HERE)
        self.say(SONOFF, open_window_detected=True)   # an open window
        self.minute(4)
        self.assertEqual(self.corrections(), [-1.0])
        self.say(SONOFF, open_window_detected=False)
        self.minute()
        self.later(3700)
        self.minute(4)
        self.assertEqual(self.corrections(), [-1.0, -1.4])

    def test_the_sensor_is_gone(self):
        self.on()
        self.service.forget_thermostat(HERE)   # „Entfernen“ in „Raumfühler“
        self.assertNotIn("korrektur", self.kept())
        self.assertIsNone(self.heater()["follow"])
        self.minute()
        self.assertEqual(self.service._follow, {})

    def test_a_lost_write_is_tried_again(self):
        self.on()
        self.say(HERE, temperature=19.5)
        self.minute(1)
        self.z2m.asleep.add(SONOFF)
        with mock.patch.object(trv.Thermostat, "answer", 0.2), self.assertLogs("heizapp.service", "WARNING") as said:
            self.minute(2)
        self.assertEqual([x for x in said.output if "Korrektur" in x],
                         [f"WARNING:heizapp.service:Thermostat Thermostat 00CC ({SONOFF}): Korrektur -1,4 °C nicht "
                          f"übernommen ({trv.NOT_ANSWERED})"])
        self.z2m.asleep.clear()
        count = len(self.corrections())
        self.minute(3)   # not at once …
        self.assertEqual(len(self.corrections()), count)
        self.minute(4)   # … but after five minutes
        self.assertEqual(self.heater()["temp_corr"], -1.4)

    def test_not_during_a_firmware_update(self):
        self.on()
        self.say(HERE, temperature=19.5)
        with mock.patch.object(self.net, "firmware_job", return_value={"state": "running"}):
            self.minute(5)
        self.assertEqual(self.corrections(), [-1.0])
        self.minute(3)
        self.assertEqual(self.corrections(), [-1.0, -1.4])

    def test_the_page_ends_it_while_a_value_is_on_its_way(self):
        self.on()
        e, f = self.service._entry(SONOFF), korrektur.Follow()
        self.service.calibrate(SONOFF, {"laufend": False})
        self.service._follow_write(e, f, HERE, -14)
        self.assertEqual(self.corrections(), [-1.0])

    def test_after_a_restart(self):
        self.on()
        self.say(HERE, temperature=19.5)
        self.service = self.make_service()
        self.minute()
        self.assertEqual(self.heater()["follow"]["name"], "Regal")
        self.later(3700)
        self.minute(3)
        self.assertEqual(self.corrections(), [-1.0, -1.4])

    def test_gleichmaessig_takes_it_for_a_new_setpoint(self):
        """The thermostat shows another temperature all at once: that says nothing about how far its valve has to be open."""
        self.service.set_regulation(SONOFF, {"mode": "gleich"})
        self.service._steady_tick()
        self.warm()
        s = self.service._steady[SONOFF]
        self.assertLess(s._sp_since, time.time() - 3600)
        self.service.calibrate(SONOFF, {"sensor": HERE})
        self.assertAlmostEqual(s._sp_since, time.time(), delta=5)
        self.assertGreaterEqual(s._from, s._sp_since + valve.SETTLE - 1)


class W600Test(Base):
    """„Gleichmäßig“ of the W600 in the app."""

    def setUp(self):
        super().setUp()
        self.z2m.valves[W600] = 24
        self.look()

    def look(self, times: int = 1, seconds: float = 240) -> None:
        """The app's look at it, here every four minutes (15 are an hour); what it says is there in between."""
        e = self.service._entry(W600)
        for _ in range(times):
            self.ahead += seconds
            self.say(W600)
            self.service.poll_all(full=True)
            self.service._w600_tick()
            until(lambda: not e.device._busy)
            time.sleep(0.02)
            e.device.opening()   # the page asks for it all the time: the answer to the app's question counts from now on

    def even(self) -> dict:
        return self.kept(W600)["w600"].get("gleich")

    def on(self, temp: float = 20.5) -> None:
        self.say(W600, local_temperature=temp)
        answer = self.service.set_regulation(W600, {"mode": "gleich"})
        self.assertEqual(answer["message"], "Thermostat C600 regelt jetzt gleichmäßig.")

    def test_it_helps_when_it_stays_too_cool(self):
        self.on()   # 0.5 °C too cool
        self.assertEqual((self.even(), self.heater(W600)["regulation"]),
                         ({"on": True}, {"mode": "gleich", "nudge": 0.0, "phase": None}))
        self.look(15)
        self.assertEqual((self.corrections(W600), self.even()), ([], {"on": True, "corr": 0}))
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.look()
        text = "stellt um 0,2 °C nach – eine Stunde lang im Schnitt 0,5 °C zu kühl"
        self.assertIn(text, "\n".join(said.output))
        self.assertIn(text, "\n".join(self.steps(W600)).replace("Stellt", "stellt"))
        self.assertEqual(self.corrections(W600), [-0.2])
        self.assertEqual(self.even(), {"on": True, "corr": 0, "auf": {"210": -2}})
        self.assertEqual(self.commands("get", W600)[-1], {"local_temperature": ""})   # how warm is it with this one?
        self.look()
        h = self.heater(W600)   # what it shows and its correction are those without what the app has put onto it
        self.assertEqual((h["temp_corr"], h["regulation"], h["w600"]["internal_temp"]),
                         (0.0, {"mode": "gleich", "nudge": -0.2, "phase": "hält"}, h["room_temp"]))
        self.assertEqual(self.net.thermostat(W600)["values"]["local_temperature_calibration"], -0.2)

    def test_what_it_shows(self):
        """It shows its temperature with everything that is on its correction – the app takes its own part off again."""
        self.on(21.0)
        self.look()
        self.service._entry(W600).device._note_even(auf={"210": -10})
        self.service._entry(W600).device._even = None
        self.look(1)
        self.assertEqual(self.corrections(W600), [-0.4])   # not all at once: it might open its valve wide
        self.look(7)
        self.assertEqual(self.corrections(W600), [-0.4])   # half an hour of rest
        self.look()
        self.assertEqual(self.corrections(W600), [-0.4, -0.8])
        self.look(8)
        self.assertEqual(self.corrections(W600), [-0.4, -0.8, -1.0])
        self.look()
        self.assertEqual(self.net.thermostat(W600)["values"]["local_temperature"], 20.0)
        h = self.heater(W600)
        self.assertEqual((h["room_temp"], h["temp_corr"], h["regulation"]["nudge"]), (21.0, 0.0, -1.0))

    def test_off_again(self):
        self.on()
        self.look(16)
        self.assertEqual(self.corrections(W600), [-0.2])
        answer = self.service.set_regulation(W600, {"mode": "werk"})
        self.assertEqual(answer["message"], "Thermostat C600 regelt jetzt wie ab Werk.")
        self.assertEqual(self.heater(W600)["regulation"], {"mode": "werk"})
        self.look()
        self.assertEqual(self.corrections(W600), [-0.2, 0])   # what the app put there goes …
        self.look(2)
        self.assertEqual(self.even(), {"on": False, "auf": {"210": -2}})   # … and what it learned stays for the next time
        self.assertEqual(len(self.corrections(W600)), 2)
        self.assertEqual(self.steps(W600)[-1], "Regelt jetzt wie ab Werk")
        self.on(21.0)
        self.look()
        self.assertEqual(self.corrections(W600), [-0.2, 0, -0.2])

    def test_calibrating_with_something_on_it(self):
        self.on()
        self.look(16)
        answer = self.service.calibrate(W600, {"correction": 1})   # the user's 1.0 °C – and the app's 0.2 °C stay on top
        self.assertEqual((answer["old"], answer["new"], self.corrections(W600)), (0.0, 1.0, [-0.2, 0.8]))
        h = self.heater(W600)
        self.assertEqual((h["temp_corr"], h["regulation"]["nudge"], self.even()["corr"]), (1.0, -0.2, 10))
        self.assertEqual(h["room_temp"], 21.7)   # it shows 21.5 °C (halves of a degree) with 0.2 °C less than the user's
        self.look(3)
        self.assertEqual(len(self.corrections(W600)), 2)
        self.service.update_sensor(HERE, {"room": self.diele})
        self.warm(W600)
        answer = self.service.calibrate(W600, {"sensor": HERE})   # by a room sensor (20.5 °C): from those 21.7 °C
        self.assertEqual((answer["new"], self.corrections(W600)[-1]), (-0.2, -0.4))
        self.assertEqual((self.heater(W600)["temp_corr"], self.heater(W600)["regulation"]["nudge"]), (-0.2, -0.2))
        self.service.calibrate(W600, {"correction": -5})   # as far as it can: then the app has no room left
        self.assertEqual(self.corrections(W600)[-1], -5)

    def test_following_a_room_sensor_as_well(self):
        self.service.update_sensor(THERE, {"room": self.diele})
        self.on(21.0)
        self.say(THERE, temperature=21.5)
        self.look()
        self.warm(W600)
        with mock.patch.object(korrektur, "ENOUGH", 3):
            answer = self.service.calibrate(W600, {"sensor": THERE, "laufend": True})
            self.assertEqual((answer["new"], self.even()["corr"]), (0.5, 5))
            self.later(3700)
            self.minute()
            self.look()
            self.say(THERE, temperature=20.5)
            self.minute(4)
        self.assertEqual(self.heater(W600)["follow"], {"sensor": THERE, "name": "Wandern", "waits": None})
        self.assertEqual((self.even()["corr"], self.heater(W600)["temp_corr"]), (1, 0.1))   # in steps of 0.4 °C

    def test_somebody_else_changes_it(self):
        self.on()
        self.look(16)
        self.say(W600, local_temperature_calibration=2)   # on the page of Zigbee2MQTT: that is its correction now …
        self.look()
        self.assertEqual((self.even()["corr"], self.heater(W600)["temp_corr"]), (20, 2.0))
        self.look(7)
        self.assertEqual(self.corrections(W600), [-0.2])
        self.look()
        self.assertEqual(self.corrections(W600), [-0.2, 1.8])   # … and half an hour later the app's part comes onto it again
        self.assertEqual((self.even()["corr"], self.heater(W600)["temp_corr"]), (20, 2.0))

    def test_after_a_restart(self):
        self.on()
        self.look(16)
        self.service = self.make_service()
        self.minute()
        self.look(2)
        self.assertEqual(self.corrections(W600), [-0.2])   # it knows what is on it, and what it learned
        self.assertEqual(self.heater(W600)["regulation"], {"mode": "gleich", "nudge": -0.2, "phase": "hält"})

    def test_a_lost_command(self):
        self.on()
        self.look(15)
        self.z2m.lost[W600] = 3
        self.look()
        self.assertEqual(len(self.corrections(W600)), 3)   # three tries
        self.assertEqual(self.heater(W600)["regulation"]["nudge"], 0.0)
        self.look()
        self.assertEqual((len(self.corrections(W600)), self.heater(W600)["regulation"]["nudge"]), (4, -0.2))

    def test_what_else_the_app_does_with_it(self):
        """„Aus“: what is on its correction stays. „Regelt nach“ › Raumfühler: that one's value counts."""
        self.on()
        self.look(16)
        self.service.set_mode("heater", W600, "off")
        self.look(16)
        self.assertEqual((self.corrections(W600), self.heater(W600)["regulation"]["phase"]), ([-0.2], None))
        self.service.set_mode("heater", W600, "on")
        self.look(10)
        self.assertEqual((self.corrections(W600), self.heater(W600)["regulation"]["phase"]), ([-0.2], "hält"))
        self.service.update_sensor(THERE, {"room": self.diele})   # 22.5 °C there
        self.say(THERE)
        self.minute()
        self.service.set_temp_source(W600, {"room": True})
        self.look(2)   # one thing at a time: first it gets the value
        self.assertEqual((self.corrections(W600)[-1], self.heater(W600)["regulation"]["phase"]), (0, "warm"))
        self.assertEqual(self.even()["auf"], {"210": 0})

    def test_over_a_firmware_update(self):
        self.on()
        self.look(16)
        self.z2m.report(W600, update={"state": "available", "installed_version": 27, "latest_version": 28})
        until(lambda: self.net.thermostat(W600)["values"]["update"]["state"] == "available")
        with mock.patch("heizapp.service.RESTORE_SETTLE", 0):
            self.service.update_firmware(W600)
            until(lambda: (self.heater(W600)["ota"] or {}).get("state") == "done", seconds=10)
            until(lambda: self.net.thermostat(W600)["values"]["local_temperature_calibration"] == 0)   # forgotten
            self.look()   # its settings come back: with what was on its correction
            until(lambda: self.heater(W600)["restore"]["state"] == "done")
        self.look(9)
        self.assertEqual(self.corrections(W600), [-0.2, -0.2])
        h = self.heater(W600)
        self.assertEqual((h["temp_corr"], h["regulation"]["nudge"], self.even()["corr"]), (0.0, -0.2, 0))


class PageAndProtocolTest(Base):
    def test_over_the_page(self):
        server = make_server(self.service, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        def call(method, path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        url = f"/api/heaters/{SONOFF}/calibrate"
        self.assertEqual([s["name"] for s in call("GET", url)["sensors"]], ["Regal", "Wandern"])
        self.assertIn("kalibriert, sobald es passt", call("POST", url, {"sensor": HERE, "laufend": True})["message"])
        self.assertTrue(call("GET", url)["follow"])
        self.assertIn("regelt jetzt gleichmäßig", call("POST", f"/api/heaters/{W600}/regulation", {"mode": "gleich"})["message"])
        call("PUT", "/api/setup/pin", {"pin": "2468"})   # with a PIN the setup is closed: this is a part of it
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            call("GET", url)
        with ctx.exception:
            self.assertIn(ctx.exception.code, (401, 403))

    def test_the_overview_for_the_help(self):
        overview = lambda: Support(self.service)._overview(datetime.now().astimezone(), None)   # noqa: E731
        self.warm()
        self.service.calibrate(SONOFF, {"sensor": HERE, "laufend": True})
        self.assertIn(" · Korrektur +0,0 °C · wird nach „Regal“ kalibriert, sobald es passt. Gerade: Die App misst. · ",
                      overview())
        self.minute(30)
        self.service.set_regulation(W600, {"mode": "gleich"})
        text = overview()
        self.assertIn(" · Korrektur -1,0 °C, laufend nachgestellt nach „Regal“ · ", text)
        self.assertIn("regelt selbst nach dem eigenen Fühler, gleichmäßig (nachgestellt um +0,0 °C)", text)

    def test_the_run_over_days_is_for_the_aeroflow(self):
        """„Kalibrierlauf“ in a room with a thermostat only: the page says where to calibrate it."""
        text = self.refused(409, lambda: self.service.start_calibration(HERE, {"hours": 6}))
        self.assertIn("„Kalibrieren“, dort den Raumfühler wählen", text)


if __name__ == "__main__":
    unittest.main()
