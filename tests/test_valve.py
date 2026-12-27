"""Tests for heizapp.valve – „Gleichmäßig“: the app holds a SONOFF thermostat's valve almost steady (ab 0.5.7).

Only simulated: the rules with made-up temperatures, two calculated rooms (radiator and room as simple stores of heat – no
real house; the second made after the recordings of two real thermostats) and the thermostat as tests/fake_mqtt.py plays
it, with its valve moving as the recordings show it. Which openings fit a real radiator only the real one shows.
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
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from heizapp import trv, valve  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.support import _regulation_text  # noqa: E402
from test_trv import IEEE, PASSWORD, Base, until  # noqa: E402

DAY, NIGHT = 250, 170   # 0.1 °C


class Clock:
    """Looks every 10 s, like the poller."""

    def __init__(self, steady: valve.Steady, start: float = 1_000_000.0):
        self.s, self.t = steady, start

    def run(self, seconds: float, temp: int, setpoint: int = DAY, heating: bool = False, **more) -> list[str]:
        said = []
        for _ in range(int(seconds // 10)):
            self.t += 10
            text = self.s.look(self.t, temp, setpoint, heating, **more)
            if text:
                said.append(text)
        return said


class SteadyTest(unittest.TestCase):
    def steady(self, learned=None, start=25):
        s = valve.Steady(learned, start)
        return s, Clock(s)

    def test_open_a_step_further_the_colder_it_is(self):
        s, c = self.steady()
        opens = [(t, c.run(10, t), s.opening())[2] for t in (250, 249, 248, 249, 246, 245, 247, 243, 242, 244, 249, 250, 252,
                                                             253, 255, 249)]
        #   warm enough 20 %, from 0,2 °C too cold 25 %, from 0,5 °C 30 %, from 0,8 °C 35 % – and back a little later: from
        #   25 % to 20 % only 0,3 °C too warm (until 0.5.32: at the setpoint), in between the valve stays where it is
        self.assertEqual(opens, [20, 20, 25, 25, 25, 30, 25, 30, 35, 30, 25, 25, 25, 20, 20, 20])
        self.assertEqual((s.phase, s.learned), ("gleich", {}))   # said nothing and learned nothing from that
        self.assertEqual([s.warming() for t in (248, 253) if c.run(10, t) == []], [True, False])   # as it heated until 0.5.22
        s, c = self.steady(None, 5)
        self.assertEqual([(c.run(10, t), s.opening())[1] for t in (250, 248, 245, 242)], [0, 5, 10, 15])   # 5 %: closed
        s, c = self.steady(None, 100)   # in its pauses never as far as while it heats
        self.assertEqual([(c.run(10, t), s.opening())[1] for t in (250, 248, 242)], [90, 95, 95])

    def test_learned_per_setpoint(self):
        s, c = self.steady({"250": 30, "170": 15, "x": 5, "200": 300, "180": 3})   # what data.json may hold
        self.assertEqual(s.learned, {250: 30, 170: 15})
        # else the nearest one's – as near to both (21 °C): the lower one's
        self.assertEqual((s.p(250), s.p(240), s.p(200), s.p(210), s.p(170)), (30, 30, 15, 15, 15))
        c.run(10, 168, NIGHT)
        self.assertEqual(s.opening(), 15)
        self.assertEqual(s.view(), {"phase": "gleich", "why": None, "p": 15, "learned": [[17.0, 15], [25.0, 30]]})
        self.assertEqual(c.run(10, 168, DAY - 10), ["Etwa 30 % offen statt 15 % – Sollwert jetzt 24 °C"])
        self.assertEqual(c.run(10, 270, DAY - 10), ["Ventil zu – 3 °C zu warm"])
        self.assertEqual(c.run(10, 270, NIGHT), [])   # closed anyway: nothing to say of 15 %
        self.assertEqual(valve.learned_from({"250": 100}), {250: 95})   # until 0.5.22 it could be 100 %

    def test_heating_up_and_too_warm(self):   # fully open the thermostat itself, closed 2 °C too warm (until 0.5.9: 1 °C)
        s, c = self.steady()
        c.run(10, 248)
        self.assertEqual(c.run(10, 228, heating=True), ["Heizt auf, ganz offen – 2,2 °C zu kalt, danach etwa 30 % statt 25 %"])
        s, c = self.steady()
        self.assertEqual(c.run(10, 228, heating=True), ["Heizt auf, ganz offen – 2,2 °C zu kalt"])   # the first look
        self.assertEqual((s.phase, s.opening()), ("auf", 20))   # its pause's opening for later, once it is warm
        self.assertEqual(c.run(600, 249, heating=True), [])     # until the thermostat itself says it is
        self.assertEqual(c.run(10, 250), ["Wieder gleichmäßig, etwa 25 % offen"])
        self.assertEqual((s.opening(), s.warming()), (20, False))   # warm now: as the thermostat has it already, no move
        self.assertEqual(c.run(10, 270), ["Ventil zu – 2 °C zu warm"])
        self.assertEqual((s.phase, s.why, s.opening()), ("zu", "warm", 0))
        self.assertEqual(c.run(600, 254), [])   # 0.4 °C too warm: still closed
        self.assertEqual(c.run(10, 253), ["Wieder gleichmäßig, etwa 25 % offen"])
        self.assertEqual(c.run(10, 253, off=True), ["Ventil zu – ausgeschaltet"])
        self.assertEqual(s.opening(), 0)
        self.assertEqual(c.run(10, 253, window=True), ["Ventil zu – Fenster offen"])
        self.assertEqual(c.run(10, 253), ["Wieder gleichmäßig, etwa 25 % offen"])
        self.assertEqual(s.learned, {})   # none of this teaches anything: it never ran evenly for half an hour

    def test_a_quiet_hour_too_cool_or_too_warm_moves_the_opening(self):
        s, c = self.steady()
        self.assertEqual(c.run(3600, 246), [])   # 0.4 °C too cool, open further: not quite an hour (the first look counts 0 s)
        self.assertEqual(c.run(10, 246), ["Etwa 30 % offen statt 25 % – im Schnitt 0,4 °C zu kühl"])
        self.assertEqual((s.opening(), s.learned, s.changed), (30, {DAY: 30}, True))
        # the next one: half an hour later the hour begins
        self.assertEqual(c.run(1800 + 3600, 246), ["Etwa 35 % offen statt 30 % – im Schnitt 0,4 °C zu kühl"])
        s, c = self.steady()
        self.assertEqual(c.run(3 * 3600, 254), [])   # 0.4 °C too warm: not worth a step (until 0.5.32: from 0.1 °C on)
        self.assertEqual(c.run(3610, 255), ["Etwa 20 % offen statt 25 % – im Schnitt 0,5 °C zu warm"])
        self.assertEqual(s.opening(), 15)
        self.assertEqual(c.run(1800 + 3600, 255), ["Etwa 15 % offen statt 20 % – im Schnitt 0,5 °C zu warm"])   # and on

    def test_an_opening_that_was_too_little_is_not_tried_again_for_a_day(self):
        warm = "Etwa 5 % offen statt 10 % – im Schnitt 0,6 °C zu warm"
        cool = "Etwa 10 % offen statt 5 % – im Schnitt 0,4 °C zu kühl"
        for how in ("cool", "heats up by itself"):
            with self.subTest(how=how):
                s, c = self.steady({DAY: 10})
                self.assertEqual(c.run(3610, 256), [warm])
                if how == "cool":
                    self.assertEqual(c.run(1800 + 3600, 246), [cool])   # 5 % was too little
                else:
                    c.run(1800, 246)
                    self.assertEqual(c.run(10, 240, heating=True),
                                     ["Heizt auf, ganz offen – 1 °C zu kalt, danach etwa 10 % statt 5 %"])
                    c.run(10, 250)
                since = c.t
                self.assertEqual(c.run(23 * 3600, 256), [])   # too warm again, hour after hour: 5 % was too little today
                self.assertEqual(s.p(), 10)
                self.assertEqual(c.run(2 * 3600, 256), [warm])   # a day later it may be right
                self.assertTrue(24 * 3600 <= c.t - since <= 25.1 * 3600)
        s, c = self.steady({DAY: 10, NIGHT: 10})
        c.run(3610, 246)   # by day 10 % is too little: 15 % – that says nothing of the night
        self.assertEqual(s.learned, {DAY: 15, NIGHT: 10})
        c.run(10, 176, NIGHT)
        self.assertEqual(c.run(1800 + 3600, 176, NIGHT), [warm])
        self.assertEqual(c.run(1800, 260), ["Etwa 15 % offen statt 5 % – Sollwert jetzt 25 °C"])
        self.assertEqual(c.run(10, 260), ["Etwa 10 % offen statt 15 % – 1 °C zu warm"])   # that warm: down all the same

    def test_right_or_unclear_leaves_it(self):
        s, c = self.steady()
        for _ in range(6):   # hours on end in the band: half the time open further
            c.run(1800, 248)
            c.run(1800, 253)
        self.assertEqual((s.learned, s.p()), ({}, 25))
        s, c = self.steady()   # open further the whole hour and still not at the setpoint
        c.run(10, 248)
        self.assertEqual(c.run(3600, 249), ["Etwa 30 % offen statt 25 % – im Schnitt 0,1 °C zu kühl"])

    def test_what_spoils_a_quiet_hour(self):
        s, c = self.steady()
        c.run(3000, 246)
        c.run(10, 246, DAY + 5)   # the setpoint changed: half an hour to settle, then a whole hour
        self.assertEqual(c.run(1800 + 3500, 251, DAY + 5), [])
        self.assertEqual(c.run(100, 251, DAY + 5), ["Etwa 30 % offen statt 25 % – im Schnitt 0,4 °C zu kühl"])
        s, c = self.steady()
        c.run(3000, 246)
        c.t += 400   # no look for more than five minutes (the app stopped, no answer): the hour starts again
        self.assertEqual(c.run(3500, 246), [])
        self.assertEqual(len(c.run(120, 246)), 1)
        for spoil in ({"boost": True}, {"boost": True, "heating": True}, {"window": True}):
            s, c = self.steady()
            c.run(3000, 246)
            c.run(10, 246, **spoil)
            self.assertEqual(c.run(1800 + 3500, 246), [] if "boost" in spoil else ["Wieder gleichmäßig, etwa 25 % offen"])
            self.assertEqual(s.learned, {})
        self.assertEqual(s.look(c.t + 10, None, DAY, True), None)   # no temperature: nothing happens

    def test_one_degree_too_warm_moves_it_by_a_step(self):   # until 0.5.9 the valve closed in the pauses instead
        s, c = self.steady({DAY: 25})
        c.run(2000, 249)
        self.assertEqual(c.run(10, 260), ["Etwa 20 % offen statt 25 % – 1 °C zu warm"])
        self.assertEqual((s.phase, s.opening(), s.learned), ("gleich", 15, {DAY: 20}))   # 5 % less, not closed
        self.assertEqual(c.run(1790, 260), [])   # still that far off: the next step after half an hour
        self.assertEqual(c.run(10, 260), ["Etwa 15 % offen statt 20 % – 1 °C zu warm"])
        self.assertEqual(c.run(1800, 262), ["Etwa 10 % offen statt 15 % – 1,2 °C zu warm"])
        c.run(1800, 262)
        self.assertEqual((s.p(), s.opening()), (5, 0))   # the lowest: 5 %, closed once it is warm
        self.assertEqual(c.run(3600, 262), [])   # lower is not possible: nothing more to say

    def test_heating_up_by_itself_out_of_an_even_run_teaches(self):   # it got 1 °C too cold: P was too small
        s, c = self.steady({DAY: 25})
        c.run(2000, 245)
        self.assertEqual(c.run(10, 240, heating=True), ["Heizt auf, ganz offen – 1 °C zu kalt, danach etwa 30 % statt 25 %"])
        self.assertEqual((s.phase, s.opening(), s.learned), ("auf", 25, {DAY: 30}))
        c.run(600, 246, heating=True)
        self.assertEqual(c.run(10, 250), ["Wieder gleichmäßig, etwa 30 % offen"])   # and at once too cold again: too little
        self.assertEqual(c.run(10, 240, heating=True), ["Heizt auf, ganz offen – 1 °C zu kalt, danach etwa 35 % statt 30 %"])
        s, c = self.steady({DAY: 25, NIGHT: 15})   # not when the plan wants more, though: the room has to follow
        c.run(3600, 171, NIGHT)
        c.run(10, 171, DAY)
        self.assertEqual(c.run(10, 171, DAY, heating=True), ["Heizt auf, ganz offen – 7,9 °C zu kalt"])
        s, c = self.steady({NIGHT: 15})   # nor in the first half hour after closing: it cools on
        c.run(10, 192, NIGHT)
        c.run(3600, 175, NIGHT)
        self.assertEqual(c.run(10, 173, NIGHT), ["Wieder gleichmäßig, etwa 15 % offen"])
        self.assertEqual(c.run(10, 160, NIGHT, heating=True), ["Heizt auf, ganz offen – 1 °C zu kalt"])
        self.assertEqual(s.learned, {NIGHT: 15})

    def test_when_one_degree_too_warm_teaches_nothing_yet(self):
        s, c = self.steady()   # heating up overshoots: in the first half hour that says nothing about the opening
        c.run(3600, 240, heating=True)
        c.run(10, 250)
        self.assertEqual(c.run(1790, 260), [])
        self.assertEqual(s.learned, {})
        self.assertEqual(c.run(10, 260), ["Etwa 20 % offen statt 25 % – 1 °C zu warm"])   # still so: now it does
        s, c = self.steady({DAY: 25})   # a new setpoint: the room needs half an hour to follow
        c.run(2000, 249)
        self.assertEqual(c.run(1800, 251, DAY - 10), [])   # the new setpoint comes with the first of these looks
        self.assertEqual(c.run(10, 251, DAY - 10), ["Etwa 20 % offen statt 25 % – 1,1 °C zu warm"])
        self.assertEqual(s.learned, {DAY: 25, DAY - 10: 20})
        s, c = self.steady({DAY: 25})   # a boost warms on purpose
        c.run(2000, 249)
        self.assertEqual(c.run(1800, 262, heating=True, boost=True), [])
        self.assertEqual(s.learned, {DAY: 25})

    def test_warm_again_right_after_closing(self):
        s, c = self.steady({NIGHT: 15})
        c.run(10, 192, NIGHT)   # the night begins 2,2 °C too warm: closed
        c.run(3600, 175, NIGHT)
        self.assertEqual(c.run(10, 173, NIGHT), ["Wieder gleichmäßig, etwa 15 % offen"])
        # 15 % warms it up again at once: too much for the night – a step at once, else it went to and fro
        self.assertEqual(c.run(10, 180, NIGHT), ["Etwa 10 % offen statt 15 % – 1 °C zu warm"])
        self.assertEqual((s.phase, s.opening()), ("gleich", 5))

    def test_a_restart_costs_no_step(self):   # 19.12.2026: after each update the next „zu warm“ taught nothing
        s, c = self.steady({DAY: 20})   # the app has just started and looks for the first time
        self.assertEqual(c.run(10, 260), ["Etwa 15 % offen statt 20 % – 1 °C zu warm"])
        self.assertEqual(s.opening(), 10)

    def test_a_restart_keeps_heating_up_or_closed(self):   # 20.12.2026: after the update it opened at 0,7 °C too warm
        s, c = self.steady({DAY: 20})
        c.run(10, 248)
        self.assertIsNone(s.kept())   # evenly: nothing to keep
        c.run(10, 272)
        self.assertEqual(s.kept(), {"phase": "zu", "warum": "warm"})
        again = valve.Steady({DAY: 20}, 25, s.kept())   # the app restarts: still 0,7 °C too warm
        self.assertEqual(Clock(again).run(10, 257), [])
        self.assertEqual((again.phase, again.opening()), ("zu", 0))   # closed, as without the restart
        fresh = valve.Steady({DAY: 20}, 25)   # until 0.5.13 it forgot that
        self.assertEqual((Clock(fresh).run(10, 257), fresh.opening()), ([], 15))
        self.assertEqual(Clock(again, 2_000_000.0).run(10, 253), ["Wieder gleichmäßig, etwa 20 % offen"])
        self.assertIsNone(again.kept())
        up = valve.Steady({DAY: 20}, 25, {"phase": "auf"})   # heating up after a restart: nothing new …
        self.assertEqual(Clock(up).run(10, 245, heating=True), [])
        self.assertEqual(Clock(up, 2_000_000.0).run(10, 250), ["Wieder gleichmäßig, etwa 20 % offen"])   # … until it is warm
        for odd in ({"phase": "zu"}, {"phase": "zu", "warum": "egal"}, {"phase": "weg"}, ["zu", "warm"], "zu"):
            with self.subTest(state=odd):
                self.assertEqual(valve.Steady({DAY: 20}, 25, odd).phase, "gleich")   # what data.json may hold

    def test_keeps_a_dozen_setpoints(self):
        s, c = self.steady()
        for k in range(14):
            s.setpoint = 160 + 5 * k
            s._learn(0.0, 20 + k % 3 * 5)
        self.assertEqual(len(s.learned), valve.KEEP)
        self.assertEqual(min(s.learned), 170)   # the ones farthest from the last went

    def test_waits_for_a_pause_before_its_full_opening(self):   # the update from 0.5.22: it heats with 5 %
        s, c = self.steady({DAY: 5})
        c.run(10, 248)
        self.assertTrue(s.may_wait(c.t))   # with 100 % now it opened wide until the setpoint, only because of that
        self.assertTrue(s.may_wait(c.t + 3500))
        self.assertFalse(s.may_wait(c.t + 3600))   # no pause within an hour: then so be it
        s, c = self.steady({DAY: 5})
        c.run(10, 242)
        self.assertFalse(s.may_wait(c.t))   # it is cold: at once


class RoomTest(unittest.TestCase):
    """A calculated room: the radiator warms up with the opening and gives its heat to the room, the room loses it
    outside (5 °C on average, ±3 °C over the day). The thermostat heats from so much below its setpoint (Spielraum) and
    pauses at the setpoint. 25 °C by day, 17 °C by night. Numbers made up so that about a quarter holds 25 °C – what
    the real thermostat needed (17./18.12.2026)."""

    def run_days(self, days, regulate, strength=5.33, sensor=0.0, outside=lambda t: 5.0, water=60):
        """sensor: how much of the radiator's warmth the thermostat's own sensor feels besides the room's (0: none);
        water: °C of the heating's water."""
        room, radiator, heating, log = 20.0, 30.0, False, []
        heat_at, idle_at, span = regulate(None)
        for i in range(int(days * 86400 / 10)):
            t = i * 10
            hour = t % 86400 / 3600
            setpoint = 25.0 if 6 <= hour < 22 else 17.0
            cold = outside(t) + 3 * math.sin((hour - 9) / 24 * 2 * math.pi)
            shown = round(room + sensor * (radiator - room), 1)
            heating = shown < setpoint if heating else shown <= setpoint - span
            heat_at, idle_at, span = regulate((t, shown, setpoint, heating)) or (heat_at, idle_at, span)
            opening = heat_at if heating else idle_at
            radiator += 10 * (strength * opening / 100 * (water - radiator) - (radiator - room)) / 2100
            room += 10 * ((radiator - room) - (room - cold)) / 18000
            log.append((t, room, setpoint, opening, shown))
        return log

    def evenly(self, s, said=None, until=math.inf):
        """The app with „Gleichmäßig“: the thermostat says its temperature when that moved by 0,5 °C, else the app asks
        every 5 minutes. until: from then on the Pi is gone, and the thermostat has what it got last."""
        known = {"temp": None, "at": 0}

        def regulate(now):
            if now is not None:
                t, shown, setpoint, heating = now
                if t >= until:
                    return None
                if known["temp"] is None or abs(shown - known["temp"]) >= 0.5 or t - known["at"] >= 300:
                    known.update(temp=shown, at=t)
                text = s.look(t, round(known["temp"] * 10), round(setpoint * 10), heating)
                if text and said is not None:
                    said.append((t, text))
            return valve.FULL, s.opening(), valve.SPIELRAUM
        return regulate

    def between(self, log, first, last, day=3, days=1):
        return [r for r in log if day * 86400 <= r[0] < (day + days) * 86400 and first <= r[0] % 86400 / 3600 < last]

    def test_even_instead_of_on_and_off(self):
        s = valve.Steady(None, 25)
        log = self.run_days(4, self.evenly(s))
        stufen = self.run_days(4, lambda now: (60, 5, 0.4))
        even, on_off = self.between(log, 12, 21), self.between(stufen, 12, 21)
        self.assertEqual({r[3] for r in on_off}, {5, 60})   # Stufen: 5 ↔ 60 %
        openings = {r[3] for r in even}
        self.assertLessEqual(max(openings) - min(openings), 10, openings)   # Gleichmäßig: within 10 %, e.g. 15–25 %
        self.assertTrue(all(24.5 <= r[1] <= 25.5 for r in even), (min(r[1] for r in even), max(r[1] for r in even)))
        night = self.between(log, 2, 6)
        self.assertTrue(all(16.5 <= r[1] <= 17.6 for r in night) and max(r[3] for r in night) <= 20)
        self.assertEqual(set(s.learned), {DAY, NIGHT})   # day and night each have their opening

    def test_a_much_too_wide_start_comes_down(self):   # a strong radiator in mild weather, started at 60 %
        log = self.run_days(5, self.evenly(valve.Steady(None, 60)), strength=10.7)
        late = self.between(log, 12, 21, day=4)
        self.assertLessEqual(max(r[3] for r in late), 20)
        self.assertTrue(all(24.4 <= r[1] <= 25.5 for r in late))

    def test_a_thermostat_that_feels_its_radiator(self):
        """Like the real one at the window (19.12.2026): it sits by its radiator, shows 25 °C while the room has less,
        and even 15–20 % is more than it needs. The opening moves only in steps of 5 % – by day it is never fully open,
        and by night it does not swing between even and closed."""
        s, said = valve.Steady({"250": 30, "170": 15}, 25), []
        log = self.run_days(3, self.evenly(s, said), strength=12.0, sensor=0.15)
        day = self.between(log, 9.5, 21.5, day=1, days=2)
        openings = [r[3] for r in day]
        self.assertLessEqual(max(abs(a - b) for a, b in zip(openings, openings[1:])), 5)
        self.assertTrue(all(r[4] <= 26.0 for r in day))   # and never more than 1 °C too warm at the thermostat
        nights = [text for t, text in said if t >= 86400 and 0.75 <= t % 86400 / 3600 < 6]
        self.assertFalse([text for text in nights if "zu warm" in text], nights)
        self.assertLessEqual(max(s.learned.values()), 10)   # 30 % by day and 15 % by night came down

    def test_without_the_pi_it_stays_warm(self):
        """The Pi fails in the third night, and it gets 10 °C colder outside. Until 0.5.22 the thermostat could then only
        open as far as was right before; now it opens fully once it is 1 °C too cold."""
        gone = 3 * 86400 - 3600   # 23 o'clock
        weather = {"outside": lambda t: 5.0 if t < gone else -5.0, "water": 75}
        s = valve.Steady(None, 25)
        log = self.run_days(6, self.evenly(s, until=gone), **weather)
        for day in (3, 4, 5):
            warm, night = self.between(log, 12, 21, day), self.between(log, 3, 6, day)
            self.assertGreaterEqual(min(r[1] for r in warm), 23.9)   # about 1 °C too cold at most …
            self.assertLessEqual(max(r[1] for r in warm), 25.6)
            self.assertIn(100, {r[3] for r in warm})
            self.assertTrue(all(15.9 <= r[1] <= 18.5 for r in night), (night[0][1], night[-1][1]))   # … its plan goes on
        p = s.p(DAY)
        old = self.run_days(6, lambda now: (100, 0, 1) if now is None or now[0] < gone else (p, p - 5, 0.2), **weather)
        self.assertLess(max(r[1] for r in self.between(old, 12, 21, 5)), 22.0)   # until 0.5.22: 3 °C too cold and more


class RealDaysTest(unittest.TestCase):
    """A calculated room made after the recordings of two real thermostats (19.–26.12.2026, 24 °C by day, 17 °C by night):
    each sits at its radiator and feels mostly that. 5 % is just open, 10 % gives nearly as much as 100 %, and the motor
    hits such small openings only roughly. Every half hour the sun, the water or an open window changes a little. One
    position alone only closes the valve (see fake_mqtt.FakeZ2M._drive)."""

    def run_days(self, together: bool, seed: int, days: int = 4) -> list[tuple]:
        """Every minute (minute, °C at the thermostat, setpoint, how far the valve is really open, per cent)."""
        rnd, s = random.Random(seed), valve.Steady({"240": 10, "170": 5}, 25)
        radiator, air, walls, shown, known, asked, log = 26.0, 22.0, 22.0, 22.0, None, 0.0, []
        heating, idle, motor, really = False, 5, 5, 5.0   # the thermostat: 100 % while it heats, idle in its pauses
        for i in range(days * 1440 * 4):   # 15 s each, everything in minutes
            t = i / 4
            hour, setpoint = t / 60 % 24, 24.0 if 6 <= t / 60 % 24 < 22 else 17.0
            if t % 30 == 0:
                sun = max(0.0, rnd.gauss(0, 1)) * (1.8 if 9 <= hour < 15 else 0.6 if 15 <= hour < 22 else 0)
                water = min(1.15, max(0.3, rnd.gauss(0.95, 0.22)))
                airing = t + 12 if 7 <= hour < 21 and rnd.random() < 0.02 else 0
            seen, was = round(shown, 1), heating
            heating = seen < setpoint if heating else seen <= setpoint - 1
            goal = 100 if heating else idle
            new = goal if heating != was else motor
            if known is None or abs(seen - known) >= 0.5 or t - asked >= 5:
                known, asked = seen, t
            s.look(t * 60, round(known * 10), round(setpoint * 10), heating)
            if s.opening() != idle:   # the app sends a new opening – with the two other values, or alone
                idle = s.opening()
                goal = 100 if heating else idle
                new = goal if together or goal < motor else new
            if new != motor:
                motor, really = new, new if new in (0, 100) else max(0.0, new + rnd.gauss(0, 0.5))
            flow = water * 4 * (1 - math.exp((4.5 - really) / 3)) if really > 4.5 else 0
            outside = 4 + 3 * math.sin((hour - 9) / 24 * 2 * math.pi)
            warmth = radiator - air
            radiator += (flow * (50 - radiator) - warmth) / 45 / 4
            shown += (air + 0.12 * warmth - 0.7 - shown) / 10 / 4
            air, walls = (air + (warmth + sun - 4.2 * (air - walls) - (3.5 if t < airing else 0.5) * (air - outside)) / 370 / 4,
                          walls + (4.2 * (air - walls) - 0.113 * (walls - outside)) / 9000 / 4)
            if i % 4 == 0:
                log.append((t, shown, setpoint, motor))
        return log

    def by_day(self, together: bool) -> tuple[float, float, list[float]]:
        """Fifteen days, each from 8 to 22 o'clock: how often a day the valve went fully open, how often it moved at all,
        and how many °C too warm it was, minute by minute."""
        full = moved = 0
        off = []
        for seed in range(1, 6):   # four days each, the first one only to settle
            log = [r for r in self.run_days(together, seed) if r[0] >= 1440 and 8 <= r[0] / 60 % 24 < 22]
            moves = [b[3] for a, b in zip(log, log[1:]) if a[3] != b[3] and b[0] - a[0] == 1]
            full, moved = full + moves.count(100), moved + len(moves)
            off += [r[1] - r[2] for r in log]
        return full / 15, moved / 15, off

    def test_quiet_by_day(self):
        full, moved, off = self.by_day(True)
        self.assertLessEqual(full, 0.1)
        self.assertLessEqual(moved, 20)
        self.assertTrue(-1.1 < min(off) and max(off) < 1.2, (min(off), max(off)))
        self.assertTrue(0 <= sum(off) / len(off) <= 0.3, sum(off) / len(off))

    def test_as_it_was_until_0_5_32(self):   # the same days with the old rules
        with mock.patch.multiple(valve, COLDER=((2, 0), (5, 3), (8, 6)), TOO_WARM=1, TRIED=0):
            self.assertGreater(self.by_day(False)[0], 2)   # one value alone, as recorded: several times a day fully open
            full, moved, _ = self.by_day(True)
            self.assertLess(full, 0.3)   # all three together: hardly ever …
            self.assertGreater(moved, 25)   # … but it moves twice as often as with the new rules


SAFE = {"heating_valve_position": 100, "temperature_accuracy": -1}   # what the thermostat has at any moment


def pause(opening: int) -> dict:
    """What goes out for a new opening in the pauses: all three values, also when the two others stay the same."""
    return {**SAFE, "idle_valve_position": opening}


class ServiceTest(Base):
    """„Gleichmäßig“ in the app, with the thermostat as tests/fake_mqtt.py plays it: 21 °C set, 20,5 °C now, a pause."""

    def setUp(self):
        super().setUp()
        self.z2m.report(IEEE, running_state="idle")
        until(lambda: self.net.thermostat(IEEE)["values"]["running_state"] == "idle")
        self.service.poll_all()

    def regulation(self):
        return self.heater()["regulation"]

    def kept(self) -> dict:
        return json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]

    def steps(self) -> list[tuple]:
        return [(s["art"], s["text"]) for s in self.service.history.steps(self.service.now().date(), IEEE)]

    def values(self) -> dict:
        """What the thermostat has: the values that keep it warm without the app, too."""
        return {k: self.z2m.states[IEEE][k] for k in SAFE}

    def look(self, now=None, **values):
        """The thermostat reports values (temperature, setpoint, heating …); the app reads them and takes a look."""
        if values:
            self.z2m.report(IEEE, **values)
            until(lambda: all(self.net.thermostat(IEEE)["values"].get(k) == x for k, x in values.items()))
        self.service.poll_all()
        self.service._steady_tick(now)
        self.wait_written()

    def wait_written(self):
        until(lambda: not self.service._steady.get(IEEE) or not self.service._steady[IEEE].busy)

    def test_on_and_off(self):
        answer = self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.assertEqual(answer["message"], "Thermostat 00AA regelt jetzt gleichmäßig: es hält das Ventil bei etwa 25 %. "
                                            "Die Öffnung steht im Verlauf.")
        self.assertEqual(self.sets(), [pause(30)])   # 0,5 °C too cold; the two others it has so from the factory
        self.assertEqual(self.values(), SAFE)
        r = self.regulation()
        self.assertEqual({k: r[k] for k in ("mode", "heat", "idle", "spielraum", "phase", "p", "learned")},
                         {"mode": "gleich", "heat": 100, "idle": 30, "spielraum": 1, "phase": "gleich", "p": 25,
                          "learned": []})
        self.assertEqual((self.heater()["valve"], self.heater()["heating"]), (30, True))   # open further: that is heating
        self.assertEqual(self.kept(), {"on": True, "auf": {}, "start": 25})
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # pressed again: nothing goes out
        self.assertEqual(len(self.sets()), 1)
        answer = self.service.set_regulation(IEEE, {"mode": "sanft"})
        self.assertEqual(answer["message"], "Thermostat 00AA regelt jetzt sanft.")
        self.assertEqual(self.regulation()["mode"], "sanft")
        self.assertIsNone(self.heater()["valve"])   # „sanft“: the thermostat finds the opening itself, nobody knows it
        self.assertFalse(self.heater()["heating"])
        self.assertFalse(self.kept()["on"])
        self.look()
        self.assertEqual(len(self.sets()), 2)   # the app writes nothing any more
        for wrong in ({"mode": "gleich", "heat": 30}, {"mode": "gleichmaessig"}):
            with self.assertRaises(ActionError):
                self.service.set_regulation(IEEE, wrong)

    def test_the_app_moves_the_valve(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        for temp, opening in ((20.8, 25), (21.0, 25), (21.2, 25), (21.3, 20), (20.9, 20), (20.5, 30), (20.2, 35), (20.7, 25)):
            self.look(local_temperature=temp)
            self.assertEqual((self.sets()[-1], self.heater()["valve"]), (pause(opening), opening), temp)
        self.assertEqual(len(self.sets()), 6)   # 30, 25, 20, 30, 35, 25 %: in between nothing goes out …
        self.look()   # … nor when nothing changed
        self.assertEqual(len(self.sets()), 6)
        self.assertEqual(self.steps(), [("app", "Regelt jetzt gleichmäßig, etwa 25 % offen")])   # small steps: no word
        self.assertEqual(self.values(), SAFE)

    def test_the_valve_opens_again_after_it_was_closed(self):   # 23.–26.12.2026: the opening alone closed it for good
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        for temp, opening in ((20.8, 25), (21.4, 20), (23.1, 0), (21.3, 20), (20.8, 25), (23.0, 0), (20.4, 30)):
            self.look(local_temperature=temp)
            self.assertEqual((self.heater()["valve"], self.z2m.motor[IEEE]), (opening, opening), temp)
        for opening in (0, 20):   # as it was: alone it closes – and stays closed, though the thermostat says 20 %
            self.net.send(IEEE, {"idle_valve_position": opening})
            until(lambda: self.net.thermostat(IEEE)["values"]["idle_valve_position"] == opening)
            self.assertEqual(self.z2m.motor[IEEE], 0)
        for body, opening in (({}, 5), ({"idle": 0}, 0), ({"idle": 10}, 10), ({"idle": 15}, 15)):   # „Stufen“, too
            self.service.set_regulation(IEEE, {"mode": "stufen", **body})
            self.z2m.report(IEEE, running_state="idle")
            self.assertEqual(self.z2m.motor[IEEE], opening, body)

    def test_the_thermostat_heats_up_by_itself(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.look(local_temperature=18.5, running_state="heat")   # 2,5 °C too cold
        text = "Heizt auf, ganz offen – 2,5 °C zu kalt, danach etwa 30 % statt 25 %"   # it ran evenly: 25 % was too little
        self.assertIn(f"gleichmäßig: {text}", said.output[-1])
        self.assertEqual(self.steps()[-1], ("meldet", text))   # its Verlauf: the thermostat did that, not the app
        self.assertEqual((self.regulation()["phase"], self.heater()["valve"]), ("auf", 100))
        self.assertEqual(self.kept()["zustand"], {"phase": "auf"})
        self.assertEqual(self.sets()[-1], pause(25))   # for afterwards, once it is warm
        count = len(self.sets())
        self.look(local_temperature=20.9, running_state="heat")
        self.assertEqual((len(self.sets()), self.heater()["valve"]), (count, 100))
        self.look(local_temperature=21.0, running_state="idle")   # warm: it ends that itself, at 25 % at once
        self.assertEqual((len(self.sets()), self.heater()["valve"]), (count, 25))
        self.assertEqual(self.steps()[-1], ("app", "Wieder gleichmäßig, etwa 30 % offen"))
        self.assertNotIn("zustand", self.kept())

    def test_what_it_learned_stays_after_a_restart(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.look(local_temperature=20.6)
        start = time.time()
        for k in range(1, 362):   # an hour, 0,4 °C too cool, open further
            self.service._steady_tick(start + 10 * k)
        self.wait_written()
        self.assertEqual(self.steps()[-1], ("app", "Etwa 30 % offen statt 25 % – im Schnitt 0,4 °C zu kühl"))
        self.assertEqual(self.sets()[-1], pause(35))
        self.assertEqual(self.kept()["auf"], {"210": 30})
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        again.attach_zigbee(self.net)
        again.poll_all(full=True)
        again._steady_tick()
        self.assertEqual({k: again.state()["heaters"][0]["regulation"][k] for k in ("mode", "p", "learned")},
                         {"mode": "gleich", "p": 30, "learned": [[21.0, 30]]})

    def test_a_restart_costs_no_step(self):   # 19.12.2026: after each update the next „zu warm“ taught nothing
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # 25 % at 21 °C
        self.z2m.report(IEEE, local_temperature=22.0)   # meanwhile 1 °C too warm
        until(lambda: self.net.thermostat(IEEE)["values"].get("local_temperature") == 22.0)
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)   # the app after an update
        again.attach_zigbee(self.net)
        again.poll_all(full=True)
        with self.assertLogs("heizapp.service", "INFO") as said:
            again._steady_tick()   # its first look
            until(lambda: not again._steady[IEEE].busy)
        self.assertEqual(self.sets()[-1], pause(15))
        self.assertIn("gleichmäßig: Etwa 20 % offen statt 25 % – 1 °C zu warm", said.output[-1])
        self.assertEqual(self.kept()["auf"], {"210": 20})

    def test_a_restart_while_closed_keeps_it_closed(self):   # 20.12.2026: after the update it opened at 0,7 °C too warm
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # 25 % at 21 °C
        self.look(local_temperature=23.2)   # 2,2 °C too warm: closed
        self.assertEqual((self.sets()[-1], self.steps()[-1]), (pause(0), ("app", "Ventil zu – 2,2 °C zu warm")))
        self.assertEqual(self.kept()["zustand"], {"phase": "zu", "warum": "warm"})
        self.z2m.report(IEEE, local_temperature=21.7)   # cooled down a little – still 0,7 °C too warm
        until(lambda: self.net.thermostat(IEEE)["values"].get("local_temperature") == 21.7)
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)   # the app after an update
        again.attach_zigbee(self.net)
        again.poll_all(full=True)
        self.assertEqual(next(h for h in again.state()["heaters"] if h["id"] == IEEE)["regulation"]["phase"], "zu")
        count = len(self.sets())
        again._steady_tick()   # its first look
        time.sleep(0.3)
        self.assertEqual(len(self.sets()), count)   # nothing goes out: it stays closed, as without the restart
        self.z2m.report(IEEE, local_temperature=21.3)   # at most 0,3 °C too warm: open again
        until(lambda: self.net.thermostat(IEEE)["values"].get("local_temperature") == 21.3)
        again.poll_all()
        again._steady_tick()
        until(lambda: len(self.sets()) > count and not again._steady[IEEE].busy)
        self.assertEqual(self.sets()[-1], pause(20))
        self.assertNotIn("zustand", self.kept())

    def before(self, **values):
        """A thermostat as „Gleichmäßig“ left it until 0.5.22 – and the app after the update."""
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        with self.service.store.edit() as d:
            d["heaters"][IEEE]["gleich"]["auf"] = {"210": 5}
        old = {"heating_valve_position": 5, "idle_valve_position": 0, "temperature_accuracy": -0.2, **values}
        self.z2m.report(IEEE, **old)
        until(lambda: all(self.net.thermostat(IEEE)["values"].get(k) == x for k, x in old.items()))
        self.service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service.attach_zigbee(self.net)
        self.service.poll_all(full=True)
        return len(self.sets())

    def test_safe_values_after_the_update(self):   # until 0.5.22 it had 5 % and 0 % – without the app that is all it could
        count = self.before(local_temperature=20.8)
        self.assertEqual(self.regulation()["mode"], "gleich")
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.look()
        self.assertEqual(self.sets()[count:], [pause(5)])   # in one message
        self.assertIn("Ventil 5 % offen – fällt der Pi aus, hält das Thermostat die Temperatur jetzt allein", said.output[-1])
        self.assertEqual(self.steps()[-1], ("app", "Fällt der Pi aus, hält das Thermostat die Temperatur jetzt allein"))
        said = len(self.steps())
        self.look(local_temperature=20.5)
        self.assertEqual((self.sets()[count + 1:], len(self.steps())), ([pause(10)], said))   # once

    def test_safe_values_wait_for_a_pause(self):   # it heats with 5 %: with 100 % now it would open wide until 21 °C
        count = self.before(local_temperature=20.8, running_state="heat")
        self.look()
        self.assertEqual((len(self.sets()), self.regulation()["phase"], self.heater()["valve"]), (count, "gleich", 5))
        self.look(running_state="idle", local_temperature=21.0)
        self.assertEqual(self.sets()[count:], [pause(5)])   # its pause: now, and open as far as it was
        count = self.before(local_temperature=20.8, running_state="heat")
        self.look()
        start = time.time()
        self.service._steady_tick(start + 3500)
        self.assertEqual(len(self.sets()), count)
        self.service._steady_tick(start + 3610)   # no pause for an hour: now all the same
        self.wait_written()
        self.assertEqual(self.sets()[count:], [pause(5)])
        count = self.before(local_temperature=20.1, running_state="heat")
        self.look()   # it is cold: at once
        self.assertEqual(self.sets()[count:], [pause(15)])

    def test_asks_how_warm_it_is(self):   # by itself the thermostat says so only after 0,5 °C
        asked = lambda: [b for i, kind, b in self.z2m.commands if kind == "get"]   # noqa: E731
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.look()
        until(asked)
        self.look()
        time.sleep(0.1)
        self.assertEqual(asked(), [{"local_temperature": ""}])   # … every five minutes
        self.service._entry(IEEE).device._temp_asked -= 301
        self.look()
        until(lambda: len(asked()) == 2)
        self.look(local_temperature=23.5)   # closed: that can wait for its own word
        self.service._entry(IEEE).device._temp_asked -= 301
        self.look()
        time.sleep(0.1)
        self.assertEqual(len(asked()), 2)

    def test_silent_the_opening_stays(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.z2m.asleep.add(IEEE)
        with self.net._lock:   # 16 minutes without a word: what it said then says nothing about now
            self.net._states[IEEE]["heard"] = time.time() - 960
            self.net._states[IEEE]["values"]["local_temperature"] = 20.2
        count = len(self.sets())
        self.look()
        self.assertEqual((len(self.sets()), self.heater()["online"]), (count, True))
        self.z2m.asleep.discard(IEEE)
        self.look(local_temperature=20.1)   # it is back
        self.assertEqual(self.sets()[count:], [pause(35)])

    def test_sanft_from_elsewhere_ends_it(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.z2m.report(IEEE, smart_temperature_control="ON")   # someone on the page of Zigbee2MQTT
        until(lambda: self.net.thermostat(IEEE)["values"]["smart_temperature_control"] == "ON")
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.look()
        self.assertIn("regelt sanft – „Gleichmäßig“ ist damit aus", said.output[-1])
        self.assertEqual(self.regulation()["mode"], "sanft")
        self.assertEqual(len(self.sets()), 1)

    def test_waits_while_the_settings_come_back_after_an_update(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.z2m.report(IEEE, smart_temperature_control="ON", local_temperature=19.5)   # as it may come back
        until(lambda: self.net.thermostat(IEEE)["values"]["smart_temperature_control"] == "ON")
        with self.service._restore_lock:   # the app is about to write back what it had before the update
            self.service._restore[IEEE] = {"state": "waiting", "done": time.time(), "next": 0.0, "tries": 0,
                                           "text": None, "at": None}
        self.service._steady_tick()
        self.assertTrue(self.kept()["on"])   # still on – and nothing written meanwhile
        self.assertEqual(len(self.sets()), 1)
        with self.service._restore_lock:
            self.service._restore.pop(IEEE)
        self.service._steady_tick()
        self.assertFalse(self.kept()["on"])   # afterwards „sanft“ counts again

    def test_a_thermostat_that_does_not_answer(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.z2m.asleep.add(IEEE)
        s = self.service._steady[IEEE]
        with mock.patch.object(trv.Thermostat, "answer", 0.3):
            with self.net._lock:   # it is colder, but the new opening does not arrive
                self.net._states[IEEE]["values"]["local_temperature"] = 20.2
            with self.assertLogs("heizapp.service", "DEBUG") as said:
                self.look()
                self.look()   # tried again only after 5 minutes
            self.assertEqual([(r.levelname, s.failed) for r in said.records if "nicht übernommen" in r.getMessage()],
                             [("DEBUG", 1)])   # one small step that got lost is not worth a word
            with self.assertLogs("heizapp.service", "WARNING") as said:
                for _ in range(2):
                    s.retry = 0.0   # 5 minutes later, and again
                    self.look()
        self.assertEqual((len(said.records), s.failed), (1, 3))
        self.assertIn("gleichmäßig: Ventil 35 % nicht übernommen", said.output[0])
        self.assertEqual([art for art, _ in self.steps()], ["app", "fehler"])
        self.assertEqual((self.regulation()["mode"], self.values()), ("gleich", SAFE))

    def test_the_valve_in_the_verlauf_and_the_protocol(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        now = time.time() // 300 * 300   # all in one five minutes
        for k in range(30):
            self.service._record(now + 10 * k)
        rows = self.service.history.day_rows(self.service.now().date(), {IEEE})[IEEE]
        self.assertEqual({r["ventil"] for r in rows.values()}, {30})
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.service.log_summary()
        self.assertIn("Ventil 30 %", said.output[-1])
        said = lambda: _regulation_text(self.regulation())   # noqa: E731 – the list of devices in the protocol
        self.assertEqual(said(), "regelt gleichmäßig (etwa 25 % offen; Werte im Thermostat: beim Heizen 100 %, in den "
                                 "Pausen 30 %)")
        self.look(local_temperature=23.0)
        self.assertEqual(said(), "regelt gleichmäßig (gerade zu; Werte im Thermostat: beim Heizen 100 %, in den Pausen 0 %)")

    def test_starts_with_the_opening_it_had_on_average(self):   # from Stufen, by the Verlauf of the last three hours
        for valve_now, rows, start in ((None, 12, 25), (22, 11, 25), (22, 12, 20), (40, 36, 40), (2, 24, 5)):
            now = time.time() // 300 * 300
            day = {now - 300 * k: {"ventil": valve_now, "da": 300} for k in range(rows)}   # below an hour it says too little
            with self.subTest(valve=valve_now, rows=rows), \
                    mock.patch.object(self.service.history, "day_rows", return_value={IEEE: day}):
                self.assertEqual(self.service._steady_start(self.service.entries[0]), start)

    def test_switching_away_while_it_writes(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        s = self.service._steady[IEEE]
        self.service.set_regulation(IEEE, {"mode": "stufen"})
        self.service._steady_write(self.service.entries[0], s, 45)   # a write that was already waiting
        self.assertNotIn(45, [x.get("idle_valve_position") for x in self.sets()])
        r = self.regulation()   # Stufen begin with their own first values, not with what „Gleichmäßig“ had
        self.assertEqual((r["mode"], r["heat"], r["idle"], r["spielraum"]), ("stufen", 60, 5, 0.4))
        answer = self.service.set_regulation(IEEE, {"mode": "gleich"})   # it heats just now: first until it is warm
        self.assertIn("es heizt erst auf (ganz offen) und hält das Ventil dann bei etwa 25 %", answer["message"])
        self.assertEqual(self.sets()[-1], pause(20))
        self.service.set_regulation(IEEE, {"mode": "sanft"})   # … nor after „Sanft“, which leaves them there
        self.service.set_regulation(IEEE, {"mode": "stufen"})
        self.assertEqual(self.sets()[-1], {"heating_valve_position": 60, "idle_valve_position": 5, "temperature_accuracy": -0.4})
        self.service.set_regulation(IEEE, {"mode": "stufen", "heat": 40})   # chosen ones stay …
        self.service.set_regulation(IEEE, {"mode": "sanft"})
        self.service.set_regulation(IEEE, {"mode": "stufen"})   # … over „Sanft“, too
        self.assertEqual(self.regulation()["heat"], 40)
        self.service.set_regulation(IEEE, {"mode": "stufen", "heat": 100, "spielraum": 1})
        self.service.set_regulation(IEEE, {"mode": "stufen"})   # pressed again: nothing changes
        self.assertEqual({k: self.regulation()[k] for k in ("mode", "heat", "idle")}, {"mode": "stufen", "heat": 100, "idle": 5})
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.service.set_regulation(IEEE, {"mode": "werk"})
        self.assertEqual(self.regulation()["mode"], "werk")


class ApiTest(Base):
    def test_over_the_page(self):
        server = make_server(self.service, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/heaters/{IEEE}/regulation",
                                         data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        self.assertIn("regelt jetzt gleichmäßig", post({"mode": "gleich"})["message"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            post({"mode": "gleich", "idle": 5})
        with ctx.exception:
            self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
