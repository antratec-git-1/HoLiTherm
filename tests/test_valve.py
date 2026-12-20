"""Tests for heizapp.valve – „Gleichmäßig“: the app holds a SONOFF thermostat's valve almost steady (ab 0.5.7).

Only simulated: the rules with made-up temperatures, a calculated room (radiator and room as two simple stores of
heat – no real house) and the thermostat as tests/fake_mqtt.py plays it. Which openings fit a real radiator, and
whether the real thermostat moves its valve as its positions say, only the real one shows.
"""
from __future__ import annotations

import json
import math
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
from test_trv import IEEE, PASSWORD, Base, until  # noqa: E402

DAY, NIGHT = 250, 170   # 0.1 °C


class Clock:
    """Looks every 10 s, like the poller."""

    def __init__(self, steady: valve.Steady, start: float = 1_000_000.0):
        self.s, self.t = steady, start

    def run(self, seconds: float, temp: int, setpoint: int = DAY, heating: bool = True, **more) -> list[str]:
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

    def test_close_together_and_learned_per_setpoint(self):
        s, c = self.steady()
        self.assertEqual(c.run(10, 248), [])
        self.assertEqual((s.phase, s.want()), ("gleich", (25, 20)))
        s, c = self.steady({"250": 30, "170": 15, "x": 5, "200": 300, "180": 3})   # what data.json may hold
        self.assertEqual(s.learned, {250: 30, 170: 15})
        # else the nearest one's – as near to both (21 °C): the lower one's
        self.assertEqual((s.p(250), s.p(240), s.p(200), s.p(210), s.p(170)), (30, 30, 15, 15, 15))
        c.run(10, 168, NIGHT, heating=False)
        self.assertEqual(s.want(), (15, 10))
        self.assertEqual(s.view(), {"phase": "gleich", "why": None, "p": 15, "learned": [[17.0, 15], [25.0, 30]]})
        self.assertEqual(valve.Steady(None, 7).want(), (5, 0))   # never below 5 %, in the pauses then closed

    def test_heating_up_and_too_warm(self):   # fully open or closed only 2 °C off (until 0.5.9: 1 °C)
        s, c = self.steady()
        c.run(10, 248)
        self.assertEqual(c.run(10, 228), ["2,2 °C zu kalt, heizt auf"])
        self.assertEqual(s.want(), (100, 20))   # fully open while heating – at the setpoint it goes to the pauses by itself
        self.assertEqual(c.run(600, 247), [])   # 0.3 °C below: still heating up
        self.assertEqual(c.run(10, 248), ["wieder gleichmäßig"])
        self.assertEqual(s.want(), (25, 20))
        self.assertEqual(c.run(10, 270, heating=False), ["2 °C zu warm"])
        self.assertEqual((s.phase, s.why, s.want()), ("zu", "warm", (25, 0)))
        self.assertEqual(c.run(600, 254, heating=False), [])   # 0.4 °C too warm: still closed in the pauses
        self.assertEqual(c.run(10, 253, heating=False), ["wieder gleichmäßig"])
        self.assertEqual(c.run(10, 253, heating=False, off=True), ["ausgeschaltet"])
        self.assertEqual(s.want(), (25, 0))
        self.assertEqual(c.run(10, 253, heating=False, window=True), ["Fenster offen"])
        self.assertEqual(c.run(10, 253, heating=False), ["wieder gleichmäßig"])
        self.assertEqual(s.learned, {})   # none of this teaches anything: it never ran evenly for half an hour

    def test_a_quiet_hour_too_cool_or_too_warm_moves_the_opening(self):
        s, c = self.steady()
        self.assertEqual(c.run(3600, 246), [])   # 0.4 °C too cool, heating: not a whole hour yet (the first look counts 0 s)
        self.assertEqual(c.run(10, 246), ["im Schnitt 0,4 °C zu kühl (vorher 25 %)"])
        self.assertEqual((s.want(), s.learned, s.changed), ((30, 25), {DAY: 30}, True))
        self.assertEqual(c.run(1800 + 3600, 246), ["im Schnitt 0,4 °C zu kühl (vorher 30 %)"])   # after half an hour
        s, c = self.steady()
        self.assertEqual(c.run(3610, 252, heating=False), ["im Schnitt 0,2 °C zu warm (vorher 25 %)"])
        self.assertEqual(s.want(), (20, 15))

    def test_right_or_unclear_leaves_it(self):
        s, c = self.steady()
        for _ in range(6):   # hours on end in the band: 0.1 °C below, heating half the time
            c.run(1800, 248, heating=True)
            c.run(1800, 250, heating=False)
        self.assertEqual((s.learned, s.p()), ({}, 25))
        self.assertEqual(c.run(3600, 247, heating=False), [])   # too cool, but it paused: something else is going on
        self.assertEqual(c.run(3600, 252, heating=True), [])    # too warm, but it heated
        s, c = self.steady()   # it heated the whole hour and still did not reach the setpoint
        self.assertEqual(c.run(3610, 249), ["im Schnitt 0,1 °C zu kühl (vorher 25 %)"])

    def test_what_spoils_a_quiet_hour(self):
        s, c = self.steady()
        c.run(3000, 246)
        c.run(10, 246, DAY + 5)   # the setpoint changed: half an hour to settle, then a whole hour
        self.assertEqual(c.run(1800 + 3500, 251, DAY + 5), [])
        self.assertEqual(c.run(100, 251, DAY + 5), ["im Schnitt 0,4 °C zu kühl (vorher 25 %)"])
        s, c = self.steady()
        c.run(3000, 246)
        c.t += 400   # no look for more than five minutes (the app stopped): the hour starts again
        self.assertEqual(c.run(3500, 246), [])
        self.assertEqual(len(c.run(120, 246)), 1)
        for spoil in ({"boost": True}, {"window": True}):
            s, c = self.steady()
            c.run(3000, 246)
            c.run(10, 246, **spoil)
            self.assertEqual(c.run(1800 + 3500, 246), [] if "boost" in spoil else ["wieder gleichmäßig"])
            self.assertEqual(s.learned, {})
        self.assertEqual(s.look(c.t + 10, None, DAY, True), None)   # no temperature: nothing happens

    def test_one_degree_off_moves_it_by_a_step(self):   # until 0.5.9 the valve closed in the pauses instead
        s, c = self.steady({DAY: 25})
        c.run(2000, 249)
        self.assertEqual(c.run(10, 260, heating=False), ["1 °C zu warm – 20 % statt 25 %"])
        self.assertEqual((s.phase, s.want(), s.learned), ("gleich", (20, 15), {DAY: 20}))   # 5 % less, not closed
        self.assertEqual(c.run(1790, 260, heating=False), [])   # still that far off: the next step after half an hour
        self.assertEqual(c.run(10, 260, heating=False), ["1 °C zu warm – 15 % statt 20 %"])
        self.assertEqual(c.run(1800, 262, heating=False), ["1,2 °C zu warm – 10 % statt 15 %"])
        c.run(1800, 262, heating=False)
        self.assertEqual(s.want(), (5, 0))   # the lowest: 5 % while heating, closed in the pauses
        self.assertEqual(c.run(3600, 262, heating=False), [])   # lower is not possible: nothing more to say
        s, c = self.steady({DAY: 25})   # too cold by day although it ran evenly: 5 % more, not fully open
        c.run(2000, 249)
        self.assertEqual(c.run(10, 240), ["1 °C zu kalt – 30 % statt 25 %"])
        self.assertEqual((s.phase, s.want()), ("gleich", (30, 25)))

    def test_when_one_degree_off_teaches_nothing_yet(self):
        s, c = self.steady()   # heating up overshoots: in the first half hour that says nothing about the opening
        c.run(10, 200)
        c.run(3600, 245)
        c.run(10, 249)
        self.assertEqual(c.run(1790, 260, heating=False), [])
        self.assertEqual(s.learned, {})
        self.assertEqual(c.run(10, 260, heating=False), ["1 °C zu warm – 20 % statt 25 %"])   # still so: now it does
        s, c = self.steady({DAY: 25})   # a new setpoint: the room needs half an hour to follow
        c.run(2000, 249)
        self.assertEqual(c.run(1800, 251, DAY - 10), [])   # the new setpoint comes with the first of these looks
        self.assertEqual(c.run(10, 251, DAY - 10), ["1,1 °C zu warm – 20 % statt 25 %"])
        self.assertEqual(s.learned, {DAY: 25, DAY - 10: 20})
        s, c = self.steady({DAY: 25})   # a boost warms on purpose
        c.run(2000, 249)
        self.assertEqual(c.run(1800, 262, heating=False, boost=True), [])
        self.assertEqual(s.learned, {DAY: 25})

    def test_drifting_off_again_the_way_it_came(self):
        s, c = self.steady({NIGHT: 15})
        c.run(10, 192, NIGHT, heating=False)   # the night begins 2,2 °C too warm: closed in the pauses
        c.run(3600, 175, NIGHT, heating=False)
        self.assertEqual(c.run(10, 173, NIGHT, heating=False), ["wieder gleichmäßig"])
        # 15 % warms it up again at once: too much for the night – a step at once, else it went to and fro
        self.assertEqual(c.run(10, 180, NIGHT, heating=False), ["1 °C zu warm – 10 % statt 15 %"])
        self.assertEqual((s.phase, s.want()), ("gleich", (10, 5)))
        s, c = self.steady({NIGHT: 15})   # after closing it cools on: too cold says nothing for half an hour
        c.run(10, 192, NIGHT, heating=False)
        c.run(3600, 175, NIGHT, heating=False)
        c.run(10, 173, NIGHT, heating=False)
        self.assertEqual(c.run(1790, 160, NIGHT), [])
        self.assertEqual(c.run(10, 160, NIGHT), ["1 °C zu kalt – 20 % statt 15 %"])
        s, c = self.steady({DAY: 25})   # just warm, and at once too cold again: too little – a step at once
        c.run(10, 220)
        c.run(3600, 245)
        c.run(10, 249)
        self.assertEqual(c.run(10, 240), ["1 °C zu kalt – 30 % statt 25 %"])

    def test_a_restart_costs_no_step(self):   # 19.12.2026: after each update the next „zu warm“ taught nothing
        s, c = self.steady({DAY: 20})   # the app has just started and looks for the first time
        self.assertEqual(c.run(10, 260, heating=False), ["1 °C zu warm – 15 % statt 20 %"])
        self.assertEqual(s.want(), (15, 10))

    def test_a_restart_keeps_heating_up_or_closed(self):   # 20.12.2026: after the update it opened at 0,7 °C too warm
        s, c = self.steady({DAY: 20})
        c.run(10, 248)
        self.assertIsNone(s.kept())   # evenly: nothing to keep
        c.run(10, 272, heating=False)
        self.assertEqual(s.kept(), {"phase": "zu", "warum": "warm"})
        again = valve.Steady({DAY: 20}, 25, s.kept())   # the app restarts: still 0,7 °C too warm
        self.assertEqual(Clock(again).run(10, 257, heating=False), [])
        self.assertEqual((again.phase, again.want()), ("zu", (20, 0)))   # closed in the pauses, as without the restart
        fresh = valve.Steady({DAY: 20}, 25)   # until 0.5.13 it forgot that
        self.assertEqual((Clock(fresh).run(10, 257, heating=False), fresh.want()), ([], (20, 15)))
        self.assertEqual(Clock(again, 2_000_000.0).run(10, 253, heating=False), ["wieder gleichmäßig"])
        self.assertIsNone(again.kept())
        up = valve.Steady({DAY: 20}, 25, {"phase": "auf"})   # heating up after a restart: still fully open …
        self.assertEqual((Clock(up).run(10, 245), up.want()), ([], (100, 15)))
        self.assertEqual(Clock(up, 2_000_000.0).run(10, 248), ["wieder gleichmäßig"])   # … until almost there
        for odd in ({"phase": "zu"}, {"phase": "zu", "warum": "egal"}, {"phase": "weg"}, ["zu", "warm"], "zu"):
            with self.subTest(state=odd):
                self.assertEqual(valve.Steady({DAY: 20}, 25, odd).phase, "gleich")   # what data.json may hold

    def test_keeps_a_dozen_setpoints(self):
        s, c = self.steady()
        for k in range(14):
            setpoint = 160 + 5 * k
            s.setpoint = setpoint
            s._learn(20 + k % 3 * 5)
        self.assertEqual(len(s.learned), valve.KEEP)
        self.assertEqual(min(s.learned), 170)   # the ones farthest from the last went

    def test_where_it_starts(self):
        self.assertEqual(valve.start_from(0.35, 60, 5), 25)   # Stufe 3 with pauses at 5 %, heating a third of the time
        self.assertEqual(valve.start_from(0.3, 100, 0), 30)   # as from the factory
        self.assertEqual(valve.start_from(0.0, 100, 0), 5)
        self.assertEqual(valve.start_from(None, 60, 5), 25)
        self.assertEqual(valve.start_from(0.5, None, 5), 25)


class RoomTest(unittest.TestCase):
    """A calculated room: the radiator warms up with the opening and gives its heat to the room, the room loses it
    outside (5 °C on average, ±3 °C over the day). The thermostat heats below its setpoint minus the Spielraum and
    pauses at the setpoint. 25 °C by day, 17 °C by night. Numbers made up so that about a quarter holds 25 °C – what
    the real thermostat needed (17./18.12.2026)."""

    def run_days(self, days, regulate, strength=5.33, sensor=0.0):
        """sensor: how much of the radiator's warmth the thermostat's own sensor feels besides the room's (0: none)."""
        room, radiator, heating, log = 20.0, 30.0, False, []
        heat_at, idle_at, span = regulate(None)
        for i in range(int(days * 86400 / 10)):
            t = i * 10
            hour = t % 86400 / 3600
            setpoint = 25.0 if 6 <= hour < 22 else 17.0
            outside = 5 + 3 * math.sin((hour - 9) / 24 * 2 * math.pi)
            shown = round(room + sensor * (radiator - room), 1)
            heating = shown < setpoint if heating else shown <= setpoint - span
            heat_at, idle_at, span = regulate((t, shown, setpoint, heating)) or (heat_at, idle_at, span)
            opening = heat_at if heating else idle_at
            radiator += 10 * (strength * opening / 100 * (60 - radiator) - (radiator - room)) / 2100
            room += 10 * ((radiator - room) - (room - outside)) / 18000
            log.append((t, room, setpoint, opening, shown))
        return log

    def test_even_instead_of_on_and_off(self):
        s = valve.Steady(None, 25)

        def gleich(now):
            if now is not None:
                t, shown, setpoint, heating = now
                s.look(t, round(shown * 10), round(setpoint * 10), heating)
            return (*s.want(), valve.SPIELRAUM)

        log = self.run_days(4, gleich)
        stufen = self.run_days(4, lambda now: (60, 5, 0.4))
        afternoon = lambda rows: [r for r in rows if r[0] >= 3 * 86400 and 12 <= r[0] % 86400 / 3600 < 21]  # noqa: E731
        even, on_off = afternoon(log), afternoon(stufen)
        self.assertEqual({r[3] for r in on_off}, {5, 60})   # Stufen: 5 ↔ 60 %
        openings = {r[3] for r in even}
        self.assertLessEqual(max(openings) - min(openings), 10, openings)   # Gleichmäßig: within 10 %, e.g. 15–25 %
        self.assertTrue(all(24.6 <= r[1] <= 25.4 for r in even))
        night = [r for r in log if r[0] >= 3 * 86400 and 2 <= r[0] % 86400 / 3600 < 6]
        self.assertTrue(all(16.5 <= r[1] <= 17.6 for r in night) and max(r[3] for r in night) <= 20)
        self.assertEqual(set(s.learned), {DAY, NIGHT})   # day and night each have their opening

    def test_a_much_too_wide_start_comes_down(self):   # a strong radiator in mild weather, started at 60 %
        s = valve.Steady(None, 60)

        def gleich(now):
            if now is not None:
                t, shown, setpoint, heating = now
                s.look(t, round(shown * 10), round(setpoint * 10), heating)
            return (*s.want(), valve.SPIELRAUM)

        log = self.run_days(5, gleich, strength=10.7)
        late = [r for r in log if r[0] >= 4 * 86400 and 12 <= r[0] % 86400 / 3600 < 21]
        self.assertLessEqual(max(r[3] for r in late), 20)
        self.assertTrue(all(24.4 <= r[1] <= 25.4 for r in late))

    def test_a_thermostat_that_feels_its_radiator(self):
        """Like the real one at the window (19.12.2026): it sits by its radiator, shows 25 °C while the room has less,
        and even 15–20 % is more than it needs. The opening moves only in steps of 5 % – by day it is never closed in
        between, and by night it does not swing between even and closed."""
        s, said = valve.Steady({"250": 30, "170": 15}, 25), []

        def gleich(now):
            if now is not None:
                t, shown, setpoint, heating = now
                text = s.look(t, round(shown * 10), round(setpoint * 10), heating)
                if text:
                    said.append((t, text))
            return (*s.want(), valve.SPIELRAUM)

        log = self.run_days(3, gleich, strength=12.0, sensor=0.15)
        day = [r for r in log if r[0] >= 86400 and 9.5 <= r[0] % 86400 / 3600 < 21.5]
        openings = [r[3] for r in day]
        self.assertLessEqual(max(abs(a - b) for a, b in zip(openings, openings[1:])), 5)
        self.assertGreaterEqual(min(openings), 5)   # by day never closed
        self.assertTrue(all(r[4] < 26.0 for r in day))   # and never 1 °C too warm at the thermostat
        nights = [text for t, text in said if t >= 86400 and 0.75 <= t % 86400 / 3600 < 6]
        self.assertFalse([text for text in nights if "zu warm" in text], nights)
        self.assertLessEqual(max(s.learned.values()), 10)   # 30 % by day and 15 % by night came down


class ServiceTest(Base):
    """„Gleichmäßig“ in the app, with the thermostat as tests/fake_mqtt.py plays it."""

    def regulation(self):
        return self.heater()["regulation"]

    def look(self, now=None, **values):
        """The thermostat reports values (temperature, setpoint, heating …); the app reads them and takes a look."""
        if values:
            self.z2m.report(IEEE, **values)
            until(lambda: all(self.net.thermostat(IEEE)["values"].get(k) == x for k, x in values.items()))
        self.service.poll_all()
        self.service._steady_tick(now)

    def wait_written(self):
        until(lambda: not self.service._steady[IEEE].busy)

    def test_on_and_off(self):
        answer = self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.assertEqual(answer["message"], "Thermostat 00AA regelt jetzt gleichmäßig: es hält das Ventil bei etwa 25 %. "
                                            "Die Öffnung steht im Verlauf.")
        self.assertEqual(self.sets(), [{"heating_valve_position": 25, "idle_valve_position": 20,
                                        "temperature_accuracy": -0.2}])
        r = self.regulation()
        self.assertEqual({k: r[k] for k in ("mode", "heat", "idle", "spielraum", "phase", "p", "learned")},
                         {"mode": "gleich", "heat": 25, "idle": 20, "spielraum": 0.2, "phase": "gleich", "p": 25,
                          "learned": []})
        self.assertEqual(self.heater()["valve"], 25)   # 20,5 °C below 21 °C: it heats – at 25 %
        meta = json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]
        self.assertEqual(meta["gleich"], {"on": True, "auf": {}, "start": 25})
        answer = self.service.set_regulation(IEEE, {"mode": "sanft"})
        self.assertEqual(answer["message"], "Thermostat 00AA regelt jetzt sanft.")
        self.assertEqual(self.regulation()["mode"], "sanft")
        self.assertIsNone(self.heater()["valve"])   # „sanft“: the thermostat finds the opening itself, nobody knows it
        self.assertFalse(json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]["on"])
        self.look()
        self.assertEqual(len(self.sets()), 2)   # the app writes nothing any more
        for wrong in ({"mode": "gleich", "heat": 30}, {"mode": "gleichmaessig"}):
            with self.assertRaises(ActionError):
                self.service.set_regulation(IEEE, wrong)

    def test_the_app_moves_the_valve(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.look(local_temperature=18.5, running_state="heat")   # 2,5 °C too cold
            self.wait_written()
        self.assertEqual(self.sets()[-1], {"heating_valve_position": 100, "idle_valve_position": 20,
                                           "temperature_accuracy": -0.2})
        self.assertIn("gleichmäßig: Ventil 100 %, in den Pausen 20 % – 2,5 °C zu kalt, heizt auf", said.output[-1])
        steps = [(s["art"], s["text"]) for s in self.service.history.steps(self.service.now().date(), IEEE)]
        self.assertTrue(steps[0][1].startswith("Regelt jetzt gleichmäßig: Ventil 25 %, in den Pausen 20 %"), steps)
        self.assertEqual(steps[-1], ("app", "Ventil 100 %, in den Pausen 20 % – 2,5 °C zu kalt, heizt auf"))   # its Verlauf
        self.assertEqual((self.regulation()["phase"], self.heater()["valve"]), ("auf", 100))
        self.look(local_temperature=20.9, running_state="heat")
        self.wait_written()
        self.assertEqual(self.sets()[-1]["heating_valve_position"], 25)
        count = len(self.sets())
        self.look()   # nothing changed: nothing goes out
        self.assertEqual(len(self.sets()), count)
        self.look(local_temperature=21.0, running_state="idle")
        self.assertEqual(self.heater()["valve"], 20)   # pausing: the pause's opening

    def test_what_it_learned_stays_after_a_restart(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.look(local_temperature=20.6, running_state="heat")
        start = time.time()
        for k in range(1, 362):   # an hour, 0,4 °C too cool, heating
            self.service._steady_tick(start + 10 * k)
        self.wait_written()
        self.assertEqual(self.sets()[-1]["heating_valve_position"], 30)
        self.assertEqual(json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]["auf"], {"210": 30})
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        again.attach_zigbee(self.net)
        again.poll_all(full=True)
        again._steady_tick()
        self.assertEqual({k: again.state()["heaters"][0]["regulation"][k] for k in ("mode", "p", "learned")},
                         {"mode": "gleich", "p": 30, "learned": [[21.0, 30]]})

    def test_a_restart_costs_no_step(self):   # 19.12.2026: after each update the next „zu warm“ taught nothing
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # 25 % at 21 °C
        self.z2m.report(IEEE, local_temperature=22.0, running_state="idle")   # meanwhile 1 °C too warm
        until(lambda: self.net.thermostat(IEEE)["values"].get("local_temperature") == 22.0)
        again = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)   # the app after an update
        again.attach_zigbee(self.net)
        again.poll_all(full=True)
        with self.assertLogs("heizapp.service", "INFO") as said:
            again._steady_tick()   # its first look
            until(lambda: not again._steady[IEEE].busy)
        self.assertEqual(self.sets()[-1], {"heating_valve_position": 20, "idle_valve_position": 15,
                                           "temperature_accuracy": -0.2})
        self.assertIn("gleichmäßig: Ventil 20 %, in den Pausen 15 % – 1 °C zu warm – 20 % statt 25 %", said.output[-1])
        self.assertEqual(json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]["auf"], {"210": 20})

    def test_a_restart_while_closed_keeps_it_closed(self):   # 20.12.2026: after the update it opened at 0,7 °C too warm
        self.service.set_regulation(IEEE, {"mode": "gleich"})   # 25 % at 21 °C
        self.look(local_temperature=23.2, running_state="idle")   # 2,2 °C too warm: closed in the pauses
        self.wait_written()
        self.assertEqual(self.sets()[-1], {"heating_valve_position": 25, "idle_valve_position": 0,
                                           "temperature_accuracy": -0.2})
        kept = lambda: json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]   # noqa: E731
        self.assertEqual(kept()["zustand"], {"phase": "zu", "warum": "warm"})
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
        self.assertEqual(self.sets()[-1]["idle_valve_position"], 20)
        self.assertNotIn("zustand", kept())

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
        gleich = lambda: json.loads((self.tmp / "data.json").read_text())["heaters"][IEEE]["gleich"]["on"]   # noqa: E731
        self.assertTrue(gleich())   # still on – and nothing written meanwhile
        self.assertEqual(len(self.sets()), 1)
        with self.service._restore_lock:
            self.service._restore.pop(IEEE)
        self.service._steady_tick()
        self.assertFalse(gleich())   # afterwards „sanft“ counts again

    def test_a_thermostat_that_does_not_answer(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        self.z2m.asleep.add(IEEE)
        with mock.patch.object(trv.Thermostat, "answer", 0.3), self.assertLogs("heizapp.service", "WARNING") as said:
            with self.net._lock:   # it is colder, but the new positions do not arrive
                self.net._states[IEEE]["values"]["local_temperature"] = 19.5
            self.look()
            self.wait_written()
            self.look()   # tried again only after 5 minutes: nothing more said
        self.assertEqual(len(said.records), 1)
        self.assertIn("nicht übernommen", said.output[0])
        self.assertEqual(self.regulation()["mode"], "gleich")

    def test_the_valve_in_the_verlauf_and_the_protocol(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        now = time.time() // 300 * 300   # all in one five minutes
        for k in range(30):
            self.service._record(now + 10 * k)
        rows = self.service.history.day_rows(self.service.now().date(), {IEEE})[IEEE]
        self.assertEqual({r["ventil"] for r in rows.values()}, {25})
        with self.assertLogs("heizapp.service", "INFO") as said:
            self.service.log_summary()
        self.assertIn("Ventil 25 %", said.output[-1])

    def test_switching_away_while_it_writes(self):
        self.service.set_regulation(IEEE, {"mode": "gleich"})
        s = self.service._steady[IEEE]
        self.service.set_regulation(IEEE, {"mode": "stufen"})
        self.service._steady_write(self.service.entries[0], s, (100, 20))   # a write that was already waiting
        self.assertNotIn({"heating_valve_position": 100, "idle_valve_position": 20, "temperature_accuracy": -0.2},
                         self.sets())
        self.assertEqual(self.regulation()["mode"], "stufen")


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
