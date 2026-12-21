"""Tests for the motion sensors over Zigbee (0.4.24): recognised by what they report, in a room – several per room –,
and „Licht bei Bewegung“: a motion switches the room's lamps on (by day and at night with their own brightness and
colour of light, with „Nur wenn es dunkel ist“ only when the sensor measured it dark enough while the lamps were off),
nobody moving for the room's minutes switches off what the automation switched on – not what someone switched on by
hand –, switched off by hand it waits its pause; its sensitivity and light, its battery on the start page. „Nur wenn es
dunkel ist“ also with a sensor without lux (SONOFF SNZB-03P, 0.5.15), which says „dim“ or „bright“ half a second after
the motion.

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py – nothing real is reached. How the real Hue motion sensor
reports a motion and when it says that the motion is over is to be checked on the device; the SNZB-03P speaks here as a
real one did on 21.12.2026.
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

from fake_mqtt import FakeBroker, FakeZ2M, button, detector, light, light_state  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, RoomThreads, Service  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet, _definition  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
FLOALT, INNR, HUE, RODRET = "0x8c65a3fffe1d00f1", "0x8c65a3fffe1d00f2", "0x8c65a3fffe1d00f3", "0x8c65a3fffe1d00b1"
SML, SML2, VALL = "0x8c65a3fffe1d0a01", "0x8c65a3fffe1d0a02", "0x8c65a3fffe1d0a03"
SNZB = "0x8c65a3fffe1d0a04"
DAY, NIGHT = datetime(2026, 11, 28, 14, 0), datetime(2026, 11, 28, 23, 30)


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    """Three lamps, three motion sensors and a switch in a simulated Zigbee2MQTT: in the Flur the FLOALT and the Innr
    with two Hue motion sensors, in the Wohnzimmer the Hue lamp with an IKEA VALLHORN. By day (14:00)."""

    def setUp(self):
        patcher = mock.patch("heizapp.service.LUX_SETTLE", 0.0)   # a brightness counts at once after the lamps went off
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.delay = 0.01
        for lamp in (FLOALT, INNR, HUE):
            self.z2m.states[lamp] = light_state(on=False)
        self.z2m.start([light(FLOALT, "floalt"), light(INNR, "innr"), light(HUE, "hue"), detector(SML, "hue"),
                        detector(SML2, "hue2"), detector(VALL, "vallhorn"), button(RODRET, "rodret")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in (FLOALT, INNR, HUE, SML, SML2, VALL, RODRET)))
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("")
        self.service = self.make_service()
        self.flur = self.service.create_room({"name": "Flur"})["id"]
        self.wohn = self.service.create_room({"name": "Wohnzimmer"})["id"]
        for lamp, room in ((FLOALT, self.flur), (INNR, self.flur), (HUE, self.wohn)):
            self.service.set_light_room(lamp, {"room": room})
        for sensor, room in ((SML, self.flur), (SML2, self.flur), (VALL, self.wohn)):
            self.service.set_detector_room(sensor, {"room": room})
        self.settle()

    def make_service(self) -> Service:
        service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        service.attach_zigbee(self.net)
        patcher = mock.patch.object(service, "now", return_value=DAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        return service

    def settle(self):
        """Wait until the motion threads (and the switch and coupling threads) have done everything sent so far."""
        def rooms(threads):
            for done in [threads.submit(room, lambda: None) for room in list(threads._pools)]:
                done.result(timeout=40)
        rooms(self.service._motions)
        rooms(self.service._buttons)
        self.service._coupler.submit(lambda: None).result(timeout=40)
        rooms(self.service._motions)

    def move(self, sensor, occupied=True, lux=None):
        """Someone moves in front of the sensor (occupied) – or the sensor says the motion is over."""
        before = (self.net.detector(sensor) or {}).get("seq") or 0
        self.z2m.move(sensor, occupied, lux)
        until(lambda: ((self.net.detector(sensor) or {}).get("seq") or 0) > before)
        time.sleep(0.05)   # the news reaches the motion thread …
        self.settle()      # … and it has done what it means

    def tick(self, later=0.0):
        """A look into every room – later: as if so many seconds had gone by."""
        self.service._motion_looks(time.time() + later)
        self.settle()

    def lamps(self) -> dict:
        return {x["id"]: x["state"] for x in self.service.state()["lights"]}

    def sets(self, *lamps) -> list:
        return [(i, body) for i, kind, body in self.z2m.commands if kind == "set" and i in lamps]

    def motion(self, room=None) -> dict:
        return next(r for r in self.service.state()["rooms"] if r["id"] == (room or self.flur))["motion"]

    def on(self, room=None, **settings):
        return self.service.set_motion(room or self.flur, {"on": True, **settings})


class RecognitionTest(Base):
    def test_sensors_by_what_they_report(self):
        state = self.service.state()
        found = {x["id"]: x for x in state["detectors"]}
        self.assertEqual(list(found), [SML, SML2, VALL])   # not the lamps, not the switch
        self.assertEqual([x["id"] for x in state["buttons"]], [RODRET])
        self.assertEqual({k: found[SML][k] for k in ("name", "model", "room", "moving", "lux", "temperature", "battery",
                                                     "sensitivity", "sensitivities", "led", "led_settable", "silent")},
                         {"name": "Melder 0A01", "model": "Philips 9290012607", "room": self.flur, "moving": False,
                          "lux": 12, "temperature": 20.4, "battery": 100, "sensitivity": "high",
                          "sensitivities": ["low", "medium", "high"], "led": False, "led_settable": True,
                          "silent": False})
        self.assertEqual(found[SML2]["sensitivities"], ["low", "medium", "high", "very_high", "max"])
        self.assertEqual({k: found[VALL][k] for k in ("model", "temperature", "sensitivity", "sensitivities", "led",
                                                      "led_settable")},
                         {"model": "IKEA E2134", "temperature": None, "sensitivity": None, "sensitivities": [],
                          "led": None, "led_settable": False})
        self.assertIn("3 Lampe(n), 1 Schalter und 3 Bewegungsmelder", self.net.summary())
        self.assertEqual(self.motion(self.flur)["detectors"], [SML, SML2])   # a room with sensors: its settings
        self.assertFalse(self.motion(self.flur)["on"])                       # – off from the factory

    def test_what_counts_as_a_motion_sensor(self):
        def kind(exposes):
            device = {}
            _definition({"definition": {"model": "X", "vendor": "Y", "exposes": exposes}}, device)
            return device["detector"], device["detector_caps"], device["button"]
        occupancy = {"type": "binary", "name": "occupancy", "property": "occupancy", "access": 1}
        self.assertEqual(kind([occupancy]), (True, {"prop": "occupancy", "lux": False, "bright": False, "temp": False,
                                                    "sensitivity": None, "led": False}, False))
        presence = {"type": "binary", "name": "presence", "property": "presence", "access": 1}
        self.assertEqual(kind([presence])[1]["prop"], "presence")   # a sensor that also sees people sitting still
        action = {"type": "enum", "name": "action", "property": "action", "values": ["single"]}
        self.assertEqual(kind([occupancy, action])[::2], (True, False))   # with a button: still a motion sensor
        self.assertEqual(kind([{**occupancy, "type": "numeric"}])[0], False)
        lamp = {"type": "light", "features": [{"type": "binary", "name": "state", "property": "state"}]}
        self.assertEqual(kind([lamp, occupancy])[0], False)   # a lamp with a sensor is a lamp
        read_only = {"type": "enum", "property": "motion_sensitivity", "access": 1, "values": ["low"]}
        self.assertIsNone(kind([occupancy, read_only])[1]["sensitivity"])   # only what can be set
        words = {"type": "enum", "name": "illumination", "property": "illumination", "access": 1}
        self.assertTrue(kind([occupancy, {**words, "values": ["dim", "bright"]}])[1]["bright"])   # a SNZB-03P
        self.assertFalse(kind([occupancy, {**words, "values": ["low", "high"]}])[1]["bright"])    # words not known

    def test_old_news_is_no_motion(self):
        said = []
        self.net.on_motion = lambda ieee, occupied: said.append((ieee, occupied))
        self.net._take_values(SML, {"occupancy": True, "last_seen": "2026-11-28T06:00:00+01:00"}, retained=True)
        self.assertEqual(said, [])   # a retained „yes“ is how it was – not someone moving now
        self.net._take_values(SML, {"occupancy": True})
        self.net._take_values(SML, {"occupancy": True, "illuminance": 40})   # the same motion, a new brightness
        self.net._take_values(SML, {"occupancy": False})
        self.assertEqual(said, [(SML, True), (SML, False)])


class LightTest(Base):
    def test_motion_switches_the_room_on(self):
        self.move(SML)
        self.assertEqual(self.sets(FLOALT, INNR), [])   # „Licht bei Bewegung“ is off from the factory
        self.move(SML, False)
        self.assertEqual(self.on()["message"], "„Flur“: Licht bei Bewegung an.")
        self.move(SML)
        self.assertEqual(self.lamps(), {FLOALT: "ON", INNR: "ON", HUE: "OFF"})
        self.assertEqual(sorted(self.sets(FLOALT, INNR)),   # by day: 100 %, neutralweiß (4000 K)
                         [(FLOALT, {"state": "ON", "color_temp": 250, "brightness": 254}),
                          (INNR, {"state": "ON", "color_temp": 250, "brightness": 254})])
        m = self.motion()
        self.assertEqual((m["auto"], m["moving"], m["off_at"]), (True, True, None))   # off only once nobody moves
        self.move(SML, False)
        self.assertIsNotNone(self.motion()["off_at"])

    def test_off_after_the_minutes_without_motion(self):
        self.on(minutes=10)
        self.move(SML)
        self.move(SML, False)
        self.tick(9 * 60)
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.tick(10 * 60 + 1)
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "OFF", HUE: "OFF"})
        self.assertEqual(self.sets(FLOALT)[-1], (FLOALT, {"state": "OFF"}))
        self.assertFalse(self.motion()["auto"])
        self.assertNotIn(self.flur, self.service.store.data.get("motion_auto") or {})

    def test_every_motion_starts_the_minutes_anew(self):
        self.on(minutes=10)
        self.move(SML)
        self.move(SML, False)
        self.net._motion[SML]["at"] = time.time() - 9.5 * 60   # the motion was over nine and a half minutes ago
        self.tick()
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.move(SML)        # someone again: on already – only the minutes start anew
        self.move(SML, False)
        self.tick(60)
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.tick(10 * 60 + 1)
        self.assertEqual(self.lamps()[FLOALT], "OFF")

    def test_one_sensor_still_sees_someone(self):
        self.on()
        self.move(SML)
        self.move(SML2)
        self.move(SML, False)
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "ON")   # the other sensor still sees someone
        self.move(SML2, False)
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "OFF")

    def test_a_silent_yes_does_not_keep_the_light_on(self):
        self.on()
        self.move(SML)   # … and then nothing more from it – for well over an hour
        self.tick(80 * 60)
        self.assertEqual(self.lamps()[FLOALT], "OFF")

    def test_at_night_dimmed_and_warm(self):
        self.service.now.return_value = NIGHT
        self.on()
        self.move(SML)
        self.assertEqual(sorted(self.sets(FLOALT, INNR)),   # 20 %, warmweiß (2700 K)
                         [(FLOALT, {"state": "ON", "color_temp": 370, "brightness": 51}),
                          (INNR, {"state": "ON", "color_temp": 370, "brightness": 51})])
        night = lambda h, m=0, **s: Service._night({**Service.MOTION_DEFAULTS, **s}, datetime(2026, 11, 28, h, m))  # noqa
        self.assertEqual([night(21, 59), night(22), night(0, 30), night(5, 59), night(6)], [False, True, True, True, False])
        self.assertFalse(night(23, night=False))
        self.assertTrue(night(13, night_from="12:00", night_to="14:00"))   # not over midnight
        self.assertFalse(night(13, night_from="14:00", night_to="14:00"))  # the same time: never

    def test_chosen_lamps_and_sensors(self):
        self.on(lamps=[INNR], detectors=[SML2])
        self.move(SML)
        self.assertEqual(self.sets(FLOALT, INNR), [])   # this sensor does not switch the light
        self.move(SML2)
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "ON", HUE: "OFF"})

    def test_rooms_on_their_own(self):
        self.on(self.wohn)
        self.move(SML)
        self.move(VALL)
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "OFF", HUE: "ON"})
        self.assertEqual(self.sets(HUE), [(HUE, {"state": "ON", "color_temp": 250, "brightness": 254})])

    def test_switched_off_the_automation_still_ends_what_it_began(self):
        self.on()
        self.move(SML)
        self.move(SML, False)
        self.service.set_motion(self.flur, {"on": False})
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "OFF")
        self.move(SML)
        self.assertEqual(self.lamps()[FLOALT], "OFF")


class HandTest(Base):
    def test_switched_off_by_hand_waits_its_pause(self):
        self.on(pause=1)
        self.move(SML)
        self.move(SML, False)
        self.service.switch_room_light(self.flur, {"on": False})
        self.assertFalse(self.motion()["auto"])
        self.assertIsNotNone(self.motion()["pause_until"])
        count = len(self.sets(FLOALT))
        self.move(SML)   # within the minute: nothing – one can leave the Flur in the dark
        self.assertEqual(len(self.sets(FLOALT)), count)
        self.service._motion_pause[self.flur] = time.time() - 1   # the minute is over
        self.move(SML, False)
        self.move(SML)
        self.assertEqual(self.lamps()[FLOALT], "ON")

    def test_switched_off_at_the_wall(self):
        self.on()
        self.move(SML)
        for lamp in (FLOALT, INNR):
            self.z2m.report(lamp, state="OFF")
        until(lambda: self.lamps()[FLOALT] == "OFF" and self.lamps()[INNR] == "OFF")
        self.tick()
        self.assertFalse(self.motion()["auto"])
        self.assertIsNotNone(self.motion()["pause_until"])

    def test_switched_on_by_hand_stays_on(self):
        self.on()
        self.service.switch_room_light(self.flur, {"on": True})
        self.move(SML)
        self.move(SML, False)
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.assertFalse(self.motion()["auto"])

    def test_one_lamp_on_by_hand_is_taken_over(self):
        self.on()
        self.move(SML)
        self.move(SML, False)
        self.service.switch_light(FLOALT, {"on": True})   # on already – now by hand
        self.tick(11 * 60)
        self.assertEqual((self.lamps()[FLOALT], self.lamps()[INNR]), ("ON", "OFF"))

    def test_light_by_hand_goes_off_too_if_the_room_wants_it(self):
        self.assertIn("geht auch aus", self.service.set_motion(self.flur, {"hand_off": True})["message"])
        self.on()
        self.service.switch_room_light(self.flur, {"on": True})
        self.tick()          # since now on
        self.tick(9 * 60)
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.tick(10 * 60 + 1)
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "OFF", HUE: "OFF"})

    def test_a_coupled_switch_switched_off(self):
        self.z2m.awake[RODRET] = time.monotonic() + 5
        self.service.set_button_room(RODRET, {"room": self.flur})
        self.settle()
        self.z2m.awake.pop(RODRET, None)
        self.on()
        self.move(SML)
        self.z2m.press(RODRET, "off")   # it switches the lamps itself – the app only hears of it
        until(lambda: self.lamps()[FLOALT] == "OFF")
        time.sleep(0.1)
        self.settle()
        self.assertFalse(self.motion()["auto"])
        self.assertIsNotNone(self.motion()["pause_until"])


class OthersOnTest(Base):
    """2026-11-29 in a room with two lamps: one was on, the other off – a motion switched nothing."""

    def test_one_lamp_on_the_other_goes_on(self):
        self.on()
        self.service.switch_light(FLOALT, {"on": True})   # by hand
        before = len(self.sets(FLOALT))
        self.move(SML)
        self.assertEqual(self.lamps(), {FLOALT: "ON", INNR: "ON", HUE: "OFF"})
        self.assertEqual(len(self.sets(FLOALT)), before)   # the one that is on stays as it is
        self.assertEqual(self.sets(INNR)[-1], (INNR, {"state": "ON", "color_temp": 250, "brightness": 254}))
        self.assertEqual(self.service.store.data["motion_auto"][self.flur]["lamps"], [INNR])
        self.move(SML, False)
        self.tick(11 * 60)
        self.assertEqual((self.lamps()[FLOALT], self.lamps()[INNR]), ("ON", "OFF"))   # what it switched on goes off

    def test_all_on_only_the_minutes_start_anew(self):
        self.on()
        self.service.switch_room_light(self.flur, {"on": True})
        before = len(self.sets(FLOALT, INNR))
        self.move(SML)
        self.assertEqual(len(self.sets(FLOALT, INNR)), before)

    def test_one_switched_off_by_hand_waits_its_pause(self):
        self.on()
        self.move(SML)   # both on by motion
        self.service.switch_light(INNR, {"on": False})
        self.assertEqual(self.service.store.data["motion_auto"][self.flur]["lamps"], [FLOALT])
        self.move(SML, False)
        self.move(SML)   # within the minute: it stays off – it was switched off on purpose
        self.assertEqual(self.lamps()[INNR], "OFF")
        self.service._motion_pause[self.flur] = time.time() - 1   # the minute is over
        self.move(SML, False)
        self.move(SML)
        self.assertEqual(self.lamps()[INNR], "ON")
        self.assertEqual(self.service.store.data["motion_auto"][self.flur]["lamps"], sorted([FLOALT, INNR]))

    def test_one_switched_off_at_its_own_switch_waits_too(self):
        self.on()
        self.move(SML)
        self.z2m.report(INNR, state="OFF")   # the app only hears of it
        until(lambda: self.lamps()[INNR] == "OFF")
        self.tick()
        self.assertEqual(self.service.store.data["motion_auto"][self.flur]["lamps"], [FLOALT])
        self.assertIsNotNone(self.motion()["pause_until"])
        self.move(SML, False)
        self.move(SML)
        self.assertEqual(self.lamps()[INNR], "OFF")

    def test_a_lamp_without_connection_is_not_tried_while_another_is_on(self):
        self.on()
        self.service.switch_light(FLOALT, {"on": True})
        self.service._light_lost[INNR] = (self.net.light(INNR) or {}).get("seq") or 0   # did not answer last time
        before = len(self.sets(INNR))
        self.move(SML)
        self.assertEqual(len(self.sets(INNR)), before)   # no use – and no waiting for its answer


class PauseTest(Base):
    def test_after_the_pause_a_motion_going_on_switches(self):
        """Switched off by hand, someone moves on and on – the sensor says nothing new: once the pause is over the
        light comes on all the same (2026-11-29 it stayed off)."""
        self.on(pause=1)
        self.move(SML)
        self.service.switch_room_light(self.flur, {"on": False})
        self.move(SML, False)
        self.move(SML)   # within the minute – and it goes on
        self.tick()
        self.assertEqual(self.lamps()[FLOALT], "OFF")
        self.tick(61)    # the minute is over, someone still moves
        self.assertEqual(self.lamps(), {FLOALT: "ON", INNR: "ON", HUE: "OFF"})
        self.assertTrue(self.motion()["auto"])
        self.service.switch_room_light(self.flur, {"on": False})
        self.move(SML, False)   # nobody there when this pause is over: it stays off
        self.tick(61)
        self.assertEqual(self.lamps()[FLOALT], "OFF")

    def test_once_per_pause(self):
        self.on(pause=1)
        self.move(SML)
        self.service.switch_room_light(self.flur, {"on": False})
        self.tick(61)
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.service.switch_light(FLOALT, {"on": False})   # a new pause …
        self.service._motion_pause[self.flur] = time.time() - 1   # … over at once
        self.tick()
        self.assertEqual(self.lamps()[FLOALT], "ON")
        self.service.switch_light(FLOALT, {"on": False})
        self.service._motion_pause[self.flur] = time.time() - 1
        self.service._pause_over[self.flur] = self.service._motion_pause[self.flur]   # this one is seen already
        self.tick()
        self.assertEqual(self.lamps()[FLOALT], "OFF")

    def test_without_a_pause_only_a_new_motion_switches(self):
        """„sofort“: switched off by hand in the room, it stays off while the motion goes on – else nobody could switch
        it off there; the next motion switches it on."""
        self.on(pause=0)
        self.move(SML)
        self.service.switch_room_light(self.flur, {"on": False})
        self.tick(5)
        self.assertEqual(self.lamps()[FLOALT], "OFF")
        self.move(SML, False)
        self.move(SML)
        self.assertEqual(self.lamps()[FLOALT], "ON")


class DarkTest(Base):
    def test_only_when_dark(self):
        self.on(dark_only=True, lux=30)
        self.tick()                       # the lamps are off …
        self.move(SML, False, lux=500)    # … and the sensor measures daylight
        self.tick()
        self.move(SML)
        self.assertEqual(self.sets(FLOALT, INNR), [])
        self.move(SML, False, lux=5)      # dusk
        self.tick()
        self.move(SML)
        self.assertEqual(self.lamps()[FLOALT], "ON")

    def test_not_known_switches_on(self):
        self.on(dark_only=True)
        self.move(SML)   # nothing measured while the lamps were off yet: better light than none
        self.assertEqual(self.lamps()[FLOALT], "ON")

    def test_measured_with_the_lamps_on_does_not_count(self):
        self.on(dark_only=True, lux=30, pause=0)
        self.service.switch_room_light(self.flur, {"on": True})
        self.tick()
        self.move(SML, False, lux=400)    # the lamps' own light
        self.service.switch_room_light(self.flur, {"on": False})
        self.tick()
        self.move(SML)
        self.assertEqual(self.lamps()[FLOALT], "ON")


class DaylightTest(Base):
    """A SONOFF SNZB-03P in the Bad, with the Hue lamp: „Nur wenn es dunkel ist“ goes by its „dim“ or „bright“."""

    def setUp(self):
        super().setUp()
        self.wait_for_the_word(20)   # a slow computer must not end the wait before the word
        self.z2m.devices.append(detector(SNZB, "snzb03p"))
        self.z2m._devices()
        self.z2m._values(SNZB)
        until(lambda: (self.net.detector(SNZB) or {}).get("battery"))
        self.bad = self.service.create_room({"name": "Bad"})["id"]
        self.service.set_light_room(HUE, {"room": self.bad})
        self.service.set_detector_room(SNZB, {"room": self.bad})
        self.settle()
        self.on(self.bad, dark_only=True, pause=0)
        self.tick()   # the lamp is off

    def wait_for_the_word(self, seconds):
        patch = mock.patch("heizapp.service.DAYLIGHT_WAIT", seconds)
        patch.start()
        self.addCleanup(patch.stop)

    def walk(self, bright) -> list[str]:
        """Someone walks in, a moment later the sensor says it is bright or not: the lamp before that word and after it."""
        self.move(SNZB, False)
        self.move(SNZB)
        before = self.lamps()[HUE]
        time.sleep(0.2)   # sooner it would be Zigbee2MQTT's repetition
        self.z2m.report(SNZB, illumination="bright" if bright else "dim")
        until(lambda: self.net.detector(SNZB)["bright_at"] and
              self.net.detector(SNZB)["bright_at"] >= self.net.detector(SNZB)["since"])
        time.sleep(0.05)
        self.settle()
        return [before, self.lamps()[HUE]]

    def move(self, sensor, occupied=True, lux=None):
        if sensor != SNZB:
            return super().move(sensor, occupied, lux)
        before = self.net.detector(sensor)["seq"]
        self.z2m.move(sensor, occupied)
        until(lambda: self.net.detector(sensor)["seq"] >= before + 2)   # it says it twice
        time.sleep(0.05)
        self.settle()

    def lamp_off(self):
        self.service.switch_light(HUE, {"on": False})
        self.settle()
        self.tick()

    def later(self, seconds=3 * 3600):
        """As if hours had gone by: what the sensor said is too old to go by – Zigbee2MQTT repeats it all the same."""
        m = self.net._motion[SNZB]
        m.update({key: m[key] - seconds for key in ("at", "since", "bright_at") if m[key]})
        self.service._daylight = {k: (word, at - seconds) for k, (word, at) in self.service._daylight.items()}
        self.service._room_dark = {k: at - seconds for k, at in self.service._room_dark.items()}

    def seen(self) -> dict:
        return next(x for x in self.service.state()["detectors"] if x["id"] == SNZB)

    def test_recognised(self):
        self.assertEqual({k: self.seen()[k] for k in ("model", "measures", "lux", "bright", "temperature", "battery",
                                                      "sensitivities", "led_settable")},
                         {"model": "SONOFF SNZB-03P", "measures": "bright", "lux": None, "bright": None,
                          "temperature": None, "battery": 100, "sensitivities": [], "led_settable": False})
        self.assertEqual([x["measures"] for x in self.service.state()["detectors"]], ["lux", "lux", "lux", "bright"])
        self.assertEqual(self.service.set_motion(self.bad, {"dark_only": True})["message"],
                         "„Bad“: Licht bei Bewegung nur, wenn es dunkel ist.")
        self.walk(True)
        self.assertIs(self.seen()["bright"], True)

    def test_as_the_real_one_speaks(self):
        self.wait_for_the_word(1.5)
        self.z2m.move(SNZB, True, bright=False)   # „Bewegung“ twice, half a second later „dim“
        until(lambda: self.lamps()[HUE] == "ON")
        self.assertIs(self.seen()["bright"], False)

    def test_dark_after_the_lamps_own_light(self):
        """The evening as others had it with this sensor: at the last motion the lamp was on, so it said „bright“ –
        and says so again when the next one begins, half a second before its „dim“."""
        self.assertEqual(self.walk(False), ["OFF", "ON"])   # not known: it waits for the word
        self.assertEqual(self.walk(True), ["ON", "ON"])     # the lamp's own light
        self.lamp_off()
        self.later()
        self.assertIs(self.seen()["bright"], True)
        self.assertEqual(self.walk(False), ["OFF", "ON"])

    def test_by_day_it_stays_off(self):
        self.assertEqual(self.walk(True), ["OFF", "OFF"])
        self.assertEqual(self.walk(True), ["OFF", "OFF"])   # the same word again
        self.later()
        self.wait_for_the_word(0.6)
        self.assertEqual(self.walk(True), ["OFF", "OFF"])   # … also hours later: it is this motion's word
        time.sleep(0.7)                                     # the wait for the word is over too
        self.settle()
        self.assertEqual(self.sets(HUE), [])

    def test_the_first_motion_in_the_morning(self):
        self.walk(False)
        self.lamp_off()
        self.later()          # „dim“ is from the night
        self.assertEqual(self.walk(True), ["OFF", "OFF"])

    def test_it_got_light_since_the_last_time(self):
        """7:00 dark, 7:45 bright: the word from before must not switch the lamp on."""
        self.walk(False)
        self.lamp_off()
        self.later(45 * 60)
        self.assertEqual(self.walk(True), ["OFF", "OFF"])

    def test_a_word_after_the_motion_switches_nothing(self):
        self.walk(True)
        self.move(SNZB, False)
        self.z2m.report(SNZB, illumination="dim")   # it got dark, but nobody is there
        until(lambda: self.net.detector(SNZB)["bright"] is False)
        time.sleep(0.05)
        self.settle()
        self.assertEqual(self.lamps()[HUE], "OFF")
        self.move(SNZB)
        self.assertEqual(self.lamps()[HUE], "ON")   # … it counts for the next one, though

    def test_dark_a_moment_ago_switches_at_once(self):
        self.walk(False)
        self.walk(True)       # the lamp's own light – that it was dark still counts
        self.lamp_off()
        self.move(SNZB, False)
        self.move(SNZB)       # no word yet
        self.assertEqual(self.lamps()[HUE], "ON")

    def test_a_lost_word_switches_on(self):
        self.walk(True)
        self.later()
        self.wait_for_the_word(1.0)
        self.move(SNZB, False)
        self.move(SNZB)       # its word gets lost: better light than none
        self.assertEqual(self.lamps()[HUE], "OFF")
        until(lambda: self.lamps()[HUE] == "ON")

    def test_an_old_word_after_a_restart_is_no_news(self):
        self.net._take_values(SNZB, {"occupancy": False, "illumination": "bright"}, retained=True)
        self.assertEqual([self.net.detector(SNZB)[k] for k in ("bright", "bright_at")], [True, None])

    def test_the_first_message_repeats_an_old_word(self):
        """The app started and nothing was kept for it: the first message it hears is a motion with last night's word."""
        self.walk(False)
        self.lamp_off()
        self.move(SNZB, False)
        self.net._motion.clear()
        self.service._daylight.clear()
        self.assertEqual(self.walk(True), ["OFF", "OFF"])

    def test_the_darkest_sensor_decides(self):
        self.on(self.flur, dark_only=True, lux=30)
        self.service.set_detector_room(SNZB, {"room": self.flur})
        data = self.service.store.snapshot()
        s, now = self.service._motion_settings(self.flur, data), time.time()
        for lux, word, bright in ((400, True, True), (400, False, False), (5, True, False), (400, None, True),
                                  (None, True, True), (None, None, None)):
            self.service._dark_lux = {} if lux is None else {SML: (lux, now)}
            self.service._daylight = {} if word is None else {SNZB: (word, now)}
            self.assertIs(self.service._room_bright(self.flur, data, s, now), bright, (lux, word))

    def test_without_the_setting_the_word_means_nothing(self):
        self.on(self.bad, dark_only=False)
        self.move(SNZB)
        self.assertEqual(self.lamps()[HUE], "ON")
        self.lamp_off()       # by hand, before the word came
        time.sleep(0.2)
        self.z2m.report(SNZB, illumination="dim")
        until(lambda: self.net.detector(SNZB)["bright_at"])
        time.sleep(0.05)
        self.settle()
        self.assertEqual(self.lamps()[HUE], "OFF")


class KeepTest(Base):
    def test_the_automation_outlasts_a_restart(self):
        self.on()
        self.move(SML)
        self.move(SML, False)
        self.assertIn(self.flur, self.service.store.data["motion_auto"])
        self.service = self.make_service()   # the app starts again – the lamps are still on
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "OFF")


class ForgetTest(Base):
    def test_a_removed_sensor_is_forgotten(self):
        self.service.rename_detector(SML, {"name": "Flur oben"})
        self.on(detectors=[SML, SML2])
        self.service.forget_thermostat(SML)
        data = self.service.store.data
        self.assertNotIn(SML, data.get("detector_names") or {})
        self.assertNotIn(SML, data.get("detector_rooms") or {})
        self.assertEqual(data["motion_light"][self.flur]["detectors"], [SML2])

    def test_a_deleted_room_takes_its_settings(self):
        self.on()
        self.move(SML)
        self.service.delete_room(self.flur)
        data = self.service.store.data
        self.assertNotIn(self.flur, data["motion_light"])
        self.assertNotIn(self.flur, data["motion_auto"])
        self.assertNotIn(SML, data["detector_rooms"])


class SettingsTest(Base):
    def test_sensitivity_and_light(self):
        self.assertEqual(self.service.set_detector(SML, {"sensitivity": "low"})["message"],
                         "„Melder 0A01“: Empfindlichkeit niedrig.")
        self.assertEqual(self.service.set_detector(SML, {"led": True})["message"],
                         "„Melder 0A01“: Sein Licht blinkt bei Bewegung.")
        found = {x["id"]: x for x in self.service.state()["detectors"]}
        self.assertEqual((found[SML]["sensitivity"], found[SML]["led"]), ("low", True))
        with self.assertRaises(ActionError):
            self.service.set_detector(VALL, {"sensitivity": "low"})   # the VALLHORN has none to set
        with self.assertRaises(ActionError):
            self.service.set_detector(SML, {"sensitivity": "max"})    # the first Hue has no „max“
        self.z2m.asleep.add(SML)
        with mock.patch("heizapp.service.DETECTOR_ANSWER", 0.3), self.assertRaises(ActionError) as caught:
            self.service.set_detector(SML, {"led": False})
        self.assertEqual(caught.exception.status, 504)
        self.assertIn("einmal vor ihm bewegen", str(caught.exception))

    def test_the_settings_are_checked(self):
        for bad in ({"minutes": 0}, {"minutes": 121}, {"day_level": 0}, {"night_from": "24:00"}, {"night_to": "6"},
                    {"day_color": "lila"}, {"pause": 31}, {"lux": True}, {"on": "ja"}, {"lamps": HUE}, {"what": 1}):
            with self.assertRaises(ValueError, msg=bad):
                self.service.set_motion(self.flur, bad)
        with self.assertRaises(ActionError):
            self.service.set_motion(self.flur, {"lamps": [HUE]})   # not in the Flur
        say = lambda body: self.service.set_motion(self.flur, body)["message"]  # noqa: E731
        self.assertEqual(say({"minutes": 1}), "„Flur“: Das Licht geht aus, wenn sich 1 Minute lang nichts bewegt hat.")
        self.assertEqual(say({"night_from": "21:30"}), "„Flur“: nachts von 21:30 Uhr bis 6 Uhr 20 %, warmweiß.")
        self.assertEqual(say({"day_color": "kalt"}), "„Flur“: tagsüber 100 %, kaltweiß.")
        self.assertEqual(say({"dark_only": True}), "„Flur“: Licht bei Bewegung nur, wenn es dunkler ist als 30 Lux.")
        self.assertEqual(say({"pause": 0}), "„Flur“: Nach dem Ausschalten von Hand wartet die Automatik nicht.")
        self.assertEqual(say({"lamps": [INNR, INNR]}), "„Flur“: Bei Bewegung gehen die gewählten Lampen an.")
        self.assertEqual(self.service.store.data["motion_light"][self.flur]["lamps"], [INNR])


class BatteryTest(Base):
    def test_battery_on_the_start_page(self):
        self.z2m.report(SML, battery=10)
        notice = until(lambda: self.service.state()["notices"])[0]
        self.assertEqual(notice["text"], "Die Batterie im Bewegungsmelder „Melder 0A01“ ist fast leer (10 %) – bitte "
                                         "bald wechseln.")
        self.service.notice_ok(notice["id"])
        self.assertEqual(self.service.state()["notices"], [])
        self.z2m.report(SML, battery=100)   # a new battery: next time it is said again
        until(lambda: (self.net.detector(SML) or {}).get("battery") == 100)
        self.service._coupler.submit(self.service._tend_buttons).result(timeout=40)
        self.assertNotIn(SML, self.service.store.data.get("detector_battery_ok") or {})


class RoomThreadsTest(unittest.TestCase):
    def test_in_a_room_one_after_the_other(self):
        threads, done, free = RoomThreads("test"), [], threading.Event()
        self.addCleanup(free.set)
        threads.submit("flur", lambda: (free.wait(30), done.append("Flur 1")))
        second = threads.submit("flur", done.append, "Flur 2")
        for room in ("wohnzimmer", None):   # these do not wait for the Flur
            threads.submit(room, done.append, room).result(timeout=20)
        self.assertEqual((done, second.done()), (["wohnzimmer", None], False))
        free.set()
        second.result(timeout=20)
        self.assertEqual(done, ["wohnzimmer", None, "Flur 1", "Flur 2"])


class SeveralRoomsTest(Base):
    """On the real Pi (21.12.2026): a lamp without power in one room kept the app busy for 6 s – the light of the next
    room, entered 3 s later, came on that much too late. No room waits for another."""

    def setUp(self):
        super().setUp()
        self.on(self.flur)
        self.on(self.wohn)

    @mock.patch("heizapp.service.LIGHT_ANSWER", 15.0)
    def test_a_lamp_without_power_holds_up_no_other_room(self):
        self.z2m.asleep.add(INNR)   # switched off at the wall
        self.z2m.move(SML)
        until(lambda: self.lamps()[FLOALT] == "ON")   # the other lamp of its room – and the app waits for the Innr
        self.z2m.move(VALL)
        until(lambda: self.lamps()[HUE] == "ON")   # not only after 15 s
        self.assertEqual(self.lamps()[INNR], "OFF")
        self.z2m.report(INNR, state="ON", brightness=254)   # power again, as wanted: the wait is over
        self.settle()
        auto = self.service.store.data["motion_auto"]
        self.assertEqual({room: auto[room]["lamps"] for room in auto},
                         {self.flur: sorted([FLOALT, INNR]), self.wohn: [HUE]})

    @mock.patch("heizapp.service.LIGHT_ANSWER", 15.0)
    def test_switching_off_holds_up_no_other_room(self):
        self.move(SML)
        self.move(SML, False)
        self.assertEqual(self.lamps(), {FLOALT: "ON", INNR: "ON", HUE: "OFF"})
        self.z2m.asleep.add(INNR)
        self.service._motion_looks(time.time() + 3600)   # nobody moved for long
        until(lambda: self.lamps()[FLOALT] == "OFF")     # … and the app waits for the Innr
        self.z2m.move(VALL)
        until(lambda: self.lamps()[HUE] == "ON")
        self.z2m.report(INNR, state="OFF")
        self.settle()

    def test_the_clock_looks_into_every_room(self):
        """By itself, every MOTION_TICK seconds – and a room that is still busy gets one look, not one each time."""
        self.move(SML)
        self.move(SML, False)
        self.move(VALL)
        self.move(VALL, False)
        self.assertEqual(self.lamps(), {FLOALT: "ON", INNR: "ON", HUE: "ON"})
        with self.service.store.edit() as d:
            for auto in d["motion_auto"].values():
                auto["at"] -= 3600
        seen, look, free = [], self.service._motion_look, threading.Event()
        self.addCleanup(free.set)
        self.service._motions.submit(self.flur, free.wait, 30)   # the Flur is busy
        with mock.patch.object(self.service, "_motion_look", lambda room, *rest: (seen.append(room), look(room, *rest))[1]), \
                mock.patch.object(self.service, "_last_motion", return_value=None), \
                mock.patch("heizapp.service.MOTION_TICK", 0.05):
            clock = threading.Thread(target=self.service._motion_clock, daemon=True)
            clock.start()
            until(lambda: self.lamps()[HUE] == "OFF" and seen.count(self.wohn) > 5)
            self.assertNotIn(self.flur, seen)
            self.assertEqual((self.lamps()[FLOALT], self.lamps()[INNR]), ("ON", "ON"))
            self.service._stop.set()
            clock.join(timeout=10)
            free.set()
            self.settle()
        self.assertEqual(seen.count(self.flur), 1)
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "OFF", HUE: "OFF"})

    def test_an_error_does_not_stop_the_clock(self):
        calls = []

        def looks():
            calls.append(1)
            raise OSError("no data")
        with mock.patch.object(self.service, "_motion_looks", looks), mock.patch("heizapp.service.MOTION_TICK", 0.02), \
                self.assertLogs("heizapp.service", "ERROR"):
            clock = threading.Thread(target=self.service._motion_clock, daemon=True)
            clock.start()
            until(lambda: len(calls) > 2)
            self.service._stop.set()
            clock.join(timeout=10)

    def test_a_sensor_that_just_went_to_another_room(self):
        """Its motion was still for the room it was in: it switches neither there nor in the new one."""
        free = threading.Event()
        self.addCleanup(free.set)
        self.service._motions.submit(self.wohn, free.wait, 30)
        with mock.patch.object(self.service._motions, "submit", wraps=self.service._motions.submit) as submit:
            self.z2m.move(VALL)
            until(lambda: submit.called)   # its motion waits in the Wohnzimmer
        self.service.set_detector_room(VALL, {"room": self.flur})
        free.set()
        self.settle()
        self.assertEqual(self.lamps(), {FLOALT: "OFF", INNR: "OFF", HUE: "OFF"})


class ApiTest(Base):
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
            with urllib.request.urlopen(req, timeout=20) as res:
                status, raw = res.status, res.read()
        except urllib.error.HTTPError as err:
            with err:
                status, raw = err.code, err.read()
        self.assertEqual(status, expect, raw)
        return json.loads(raw or b"{}")

    def test_the_settings_need_the_setup(self):
        self.call("PUT", f"/api/detectors/{SML}/name", {"name": "Flur oben"})
        self.call("PUT", f"/api/detectors/{SML}/room", {"room": self.flur})
        self.call("PUT", f"/api/detectors/{SML}/settings", {"sensitivity": "medium"})
        self.call("PUT", f"/api/rooms/{self.flur}/motion", {"on": True, "minutes": 5})
        self.call("PUT", f"/api/rooms/{self.flur}/motion", {"minutes": 500}, expect=400)
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        self.call("PUT", f"/api/rooms/{self.flur}/motion", {"on": False}, expect=403)
        self.call("PUT", f"/api/detectors/{SML}/settings", {"led": True}, expect=403)
        state = self.call("GET", "/api/state")
        flur = next(r for r in state["rooms"] if r["id"] == self.flur)
        self.assertEqual((flur["motion"]["on"], flur["motion"]["minutes"]), (True, 5))
        d = next(x for x in state["detectors"] if x["id"] == SML)
        self.assertEqual((d["name"], d["sensitivity"]), ("Flur oben", "medium"))


if __name__ == "__main__":
    unittest.main()
