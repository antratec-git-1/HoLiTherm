"""Tests for the Zigbee room sensors (0.5.0): recognised by what they report (a temperature – and the humidity –, and no
thermostat, lamp, plug, motion sensor or switch), in the app at once as a room sensor like a Pill's probe: its room and
name, every minute its reading (the value it reported last, as long as it speaks), the Verlauf and the calibration,
silent for two hours: without connection; its battery on the start page; „Entfernen“ unpairs it and the app forgets it.
From 0.5.1: from what change on it reports (Zigbee2MQTT sets up 1 °C for SONOFF) and „Auf 0,2 °C stellen“.

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py – nothing real is reached. How often a real sensor reports
is to be checked on the device.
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

from fake_mqtt import FakeBroker, FakeZ2M, button, climate, climate_state, detector, light  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.support import Support  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet, _definition  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
SNZB, AQARA = "0x8c65a3fffe1d0c01", "0x8c65a3fffe1d0c02"
SML, RODRET, FLOALT = "0x8c65a3fffe1d0a01", "0x8c65a3fffe1d00b1", "0x8c65a3fffe1d00f1"
DAY = datetime(2026, 11, 29, 14, 0)


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    """Two room sensors – a SONOFF SNZB-02P and an Aqara – with a Hue motion sensor (it measures the temperature too),
    a switch and a lamp in a simulated Zigbee2MQTT. By day (14:00)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.delay = 0.01
        self.z2m.states[SNZB] = climate_state(temperature=21.3, humidity=48, battery=100)
        self.z2m.states[AQARA] = climate_state(temperature=19.04, humidity=55.37, battery=80)
        self.z2m.start([climate(SNZB, "snzb02p"), climate(AQARA, "aqara"), detector(SML, "hue"),
                        button(RODRET, "rodret"), light(FLOALT, "floalt")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in (SNZB, AQARA, SML, RODRET, FLOALT)))
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("")
        self.service = self.make_service()
        self.bad = self.service.create_room({"name": "Bad"})["id"]
        self.service.state()   # the page asks for it every few seconds – there the app takes new room sensors in

    def make_service(self) -> Service:
        service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        service.attach_zigbee(self.net)
        patcher = mock.patch.object(service, "now", return_value=DAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        return service

    def sensor(self, sid) -> dict:
        return next(s for s in self.service.state()["sensors"] if s["id"] == sid)

    def age(self, sid, seconds):
        """As if the sensor had reported last `seconds` ago – it sleeps and says nothing."""
        with self.net._lock:
            self.net._states[sid]["heard"] -= seconds

    def report(self, sid, **values):
        """The sensor reports by itself – and the app has heard it."""
        before = (self.net.climate(sid) or {}).get("seq") or 0
        self.z2m.report(sid, **values)
        until(lambda: ((self.net.climate(sid) or {}).get("seq") or 0) > before)


class RecognitionTest(Base):
    def test_room_sensors_by_what_they_report(self):
        state = self.service.state()
        found = {s["id"]: s for s in state["sensors"]}
        self.assertEqual(sorted(found), [SNZB, AQARA])   # not the motion sensor that measures, not switch or lamp
        self.assertEqual([x["id"] for x in state["detectors"]], [SML])
        self.assertEqual([x["id"] for x in state["buttons"]], [RODRET])
        self.assertEqual({k: found[SNZB][k] for k in ("name", "kind", "model", "room", "pill", "host", "in_network",
                                                      "probe_number")},
                         {"name": "Fühler 0C01", "kind": "zigbee", "model": "SONOFF SNZB-02P", "room": None,
                          "pill": None, "host": None, "in_network": True, "probe_number": None})
        self.assertEqual(found[AQARA]["model"], "Aqara WSDCGQ11LM")
        saved = self.service.store.data["sensors"]
        self.assertTrue(saved[SNZB]["zigbee"] and saved[AQARA]["zigbee"])   # in data.json at once
        kinds = {d["ieee"]: (d["climate"], d["climate_caps"]) for d in self.net.view()["devices"]}
        self.assertEqual(kinds[SNZB], (True, {"humidity": True}))
        self.assertEqual(kinds[SML], (False, None))
        self.assertIn("1 Bewegungsmelder und 2 Raumfühler", self.net.summary())

    def test_a_switch_or_a_motion_sensor_that_measures_stays_what_it_is(self):
        def kind(exposes):
            device = {"model": None, "vendor": None}
            _definition({"definition": {"model": "X", "vendor": "Y", "exposes": exposes}}, device)
            return device["button"], device["detector"], device["climate"], device["climate_caps"]
        temperature = {"type": "numeric", "property": "temperature", "access": 1}
        action = {"type": "enum", "property": "action", "access": 1, "values": ["single", "double"]}
        occupancy = {"type": "binary", "property": "occupancy", "access": 1}
        self.assertEqual(kind([action, temperature]), (True, False, False, None))
        self.assertEqual(kind([occupancy, temperature]), (False, True, False, None))
        self.assertEqual(kind([temperature]), (False, False, True, {"humidity": False}))   # temperature only
        self.assertEqual(kind([{"type": "numeric", "property": "device_temperature", "access": 1}]),
                         (False, False, False, None))   # the warmth of a device itself is no room sensor

    def test_an_old_sensor_goes_a_zigbee_one_stays(self):
        with self.service.store.edit() as d:
            d["sensors"]["ht-alt"] = {"name": "Alt", "room": None, "model": "Shelly H&T"}   # from before the Pill
        service = self.make_service()
        self.assertEqual(sorted(service.store.data["sensors"]), [SNZB, AQARA])


class ReadingTest(Base):
    def test_every_minute_the_value_it_reported_last(self):
        self.service.update_sensor(SNZB, {"room": self.bad, "name": "Fensterbank"})
        with mock.patch.object(self.service, "_calib_tick") as tick, \
                mock.patch.object(self.service.history, "sample") as sample, \
                mock.patch.object(self.service, "clock_trusted", return_value=True):
            self.service.poll_sensors(force=True)
            self.service._record()
        s = self.sensor(SNZB)
        self.assertEqual({k: s[k] for k in ("name", "room", "temp", "humidity", "online", "error", "battery",
                                            "measured_at")},
                         {"name": "Fensterbank", "room": self.bad, "temp": 21.3, "humidity": 48.0, "online": True,
                          "error": None, "battery": 100, "measured_at": "2026-11-29T14:00:00"})
        self.assertTrue(s["heard"])
        self.assertEqual(self.sensor(AQARA)["temp"], 19.04)
        self.assertEqual(self.sensor(AQARA)["humidity"], 55.4)
        fresh = tick.call_args[0][0]   # the calibration gets this minute's readings
        self.assertEqual((fresh[SNZB]["temp"], fresh[SNZB]["heaters"]), (21.3, {}))
        recorded = {x["id"]: x["temp"] for x in sample.call_args[0][2]}   # … and so does the Verlauf
        self.assertEqual(recorded[SNZB], 21.3)
        bad = next(r for r in self.service.state()["rooms"] if r["id"] == self.bad)
        self.assertEqual(bad["sensors"], [SNZB])
        self.assertEqual(self.service.store.data["sensors"][SNZB]["last"]["temp"], 21.3)   # kept in data.json

        self.report(SNZB, temperature=22.1, humidity=45)   # warmer: it says so by itself
        self.service.poll_sensors(force=True)
        self.assertEqual((self.sensor(SNZB)["temp"], self.sensor(SNZB)["humidity"]), (22.1, 45.0))

    def test_in_the_line_every_15_minutes(self):
        self.service.update_sensor(AQARA, {"name": "Fensterbank"})
        self.service.poll_sensors(force=True)
        with self.assertLogs("heizapp", level="INFO") as said:
            self.service.log_summary()
        self.assertIn("Stand: Fühler 0C01 21,3 °C · Fühler Fensterbank 19,0 °C", said.output[-1])

    def test_a_reading_only_once_a_minute(self):
        self.service.poll_sensors(force=True)
        self.report(SNZB, temperature=23.0)
        self.service.poll_sensors()   # within the minute: not read again
        self.assertEqual(self.sensor(SNZB)["temp"], 21.3)

    def test_silent_for_long_it_is_without_connection(self):
        self.service.poll_sensors(force=True)
        self.age(SNZB, 3 * 3600)   # three hours without a word (CLIMATE_SILENT: two)
        with self.assertLogs("heizapp", level="WARNING") as said:
            self.service.poll_sensors(force=True)
            self.service.poll_sensors(force=True)   # said once
        s = self.sensor(SNZB)
        self.assertEqual((s["online"], s["temp"]), (False, 21.3))   # the last value stays to be seen …
        self.assertIn("meldet sich nicht mehr", s["error"])
        self.assertTrue(s["offline_since"])
        self.assertEqual(len([m for m in said.output if "0C01" in m]), 1)
        self.assertIn("meldet sich seit", said.output[0])
        self.assertTrue(self.sensor(AQARA)["online"])
        with self.assertLogs("heizapp", level="INFO") as said:
            self.report(SNZB, temperature=20.2)   # a new battery: it reports again
            self.service.poll_sensors(force=True)
        s = self.sensor(SNZB)
        self.assertEqual((s["online"], s["temp"], s["error"]), (True, 20.2, None))
        self.assertTrue(any("meldet sich wieder" in m for m in said.output))

    def test_no_value_yet(self):
        real = self.net.climate
        with mock.patch.object(self.net, "climate",
                               side_effect=lambda ieee: {**real(ieee), "temperature": None, "humidity": None}):
            self.service.poll_sensors(force=True)
            s = self.sensor(SNZB)
        self.assertEqual((s["online"], s["temp"], s["error"]), (None, None, None))   # it reports by itself, soon

    def test_refresh_is_for_a_pill(self):
        with self.assertRaises(ActionError) as caught:
            self.service.refresh_sensor(SNZB)
        self.assertEqual(caught.exception.status, 409)


class FineTest(Base):
    """„Auf 0,2 °C stellen“: Zigbee2MQTT sets up a SONOFF to report from 1 °C change on – the app asks for 0.2 °C, and the
    sensor takes it only while it is awake (its button pressed just before)."""

    def test_the_step_as_zigbee2mqtt_set_it_up(self):
        self.assertEqual(self.sensor(SNZB)["step"], 1.0)
        self.assertIsNone(self.sensor(AQARA)["step"])   # an Aqara takes no reporting: not known

    def test_awake_it_takes_0_2(self):
        self.z2m.wake(SNZB)
        with self.assertLogs("heizapp", level="INFO") as said:
            self.assertEqual(self.service.fine_sensor(SNZB), {"step": 0.2})
        self.assertEqual(self.sensor(SNZB)["step"], 0.2)
        what, body = self.z2m.requests[-1]
        self.assertEqual(what, "device/reporting/configure")
        self.assertEqual({k: v for k, v in body.items() if k != "transaction"},
                         {"id": SNZB, "endpoint": 1, "cluster": "msTemperatureMeasurement", "attribute": "measuredValue",
                          "minimum_report_interval": 60, "maximum_report_interval": 3600, "reportable_change": 20})
        self.assertTrue(any("Fühler 0C01 meldet jetzt schon ab 0,2 °C Änderung (vorher ab 1,0 °C)" in m
                            for m in said.output))
        self.net.stop()   # Zigbee2MQTT says it in its device list, too: also after a restart of the app
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: (self.net.climate(SNZB) or {}).get("step") == 0.2)

    def test_asleep_press_its_button(self):
        with self.assertRaises(ActionError) as caught:
            self.service.fine_sensor(SNZB)
        self.assertEqual(caught.exception.status, 504)
        self.assertEqual(str(caught.exception), "Der Fühler hat nicht geantwortet. Drück kurz die Taste am Fühler, damit "
                                                "er wach ist, und versuch es gleich noch einmal.")
        self.assertEqual(self.sensor(SNZB)["step"], 1.0)

    def test_what_takes_no_reporting_says_so(self):
        self.z2m.wake(AQARA)
        with self.assertRaises(ActionError) as caught:
            self.service.fine_sensor(AQARA)
        self.assertEqual(caught.exception.status, 502)
        self.assertIn("Zigbee2MQTT meldet:", str(caught.exception))
        self.assertIn("UNSUPPORTED_ATTRIBUTE", str(caught.exception))

    def test_only_a_zigbee_sensor(self):
        with self.service.store.edit() as d:
            d["sensors"]["pill-a-200"] = {"name": "", "room": None, "pill": "pill-a", "channel": 200,
                                          "model": "Shelly Pill"}
        with self.assertRaises(ActionError) as caught:
            self.service.fine_sensor("pill-a-200")
        self.assertEqual(caught.exception.status, 409)
        with self.assertRaises(ActionError) as caught:
            self.service.fine_sensor("0x8c65a3fffe1d0cff")
        self.assertEqual(caught.exception.status, 404)


class BatteryTest(Base):
    def test_a_nearly_empty_battery_on_the_start_page(self):
        self.report(SNZB, battery=12)
        notice = next(n for n in self.service.state()["notices"] if n.get("sensor") == SNZB)
        self.assertEqual(notice["text"], "Die Batterie im Raumfühler „Fühler 0C01“ ist fast leer (12 %) – bitte bald "
                                         "wechseln.")
        self.service.notice_ok(notice["id"])
        self.assertEqual(self.service.state()["notices"], [])
        self.report(SNZB, battery=100)   # a new battery: next time it is said again
        self.service._coupler.submit(self.service._tend_buttons).result(timeout=40)
        self.assertNotIn(SNZB, self.service.store.data.get("sensor_battery_ok") or {})

    def test_the_support_overview_says_it(self):
        self.service.poll_sensors(force=True)
        text = Support(self.service)._overview(datetime.now().astimezone(), None)
        self.assertIn("Fühler 0C01 (SONOFF SNZB-02P) · Zigbee, Batterie 100 % · erreichbar", text)


class GoneTest(Base):
    def test_gone_from_the_network_it_stays_until_removed_in_the_app(self):
        self.service.update_sensor(SNZB, {"room": self.bad})
        self.service.poll_sensors(force=True)
        with self.z2m.lock:
            self.z2m.devices = [d for d in self.z2m.devices if d["ieee_address"] != SNZB]
        self.z2m._devices()   # unpaired elsewhere (in Zigbee2MQTT's own page)
        until(lambda: self.net.climate(SNZB) is None)
        with self.assertLogs("heizapp", level="WARNING") as said:
            self.service.poll_sensors(force=True)
        self.assertIn("ist nicht mehr im Zigbee-Netz", said.output[0])
        s = self.sensor(SNZB)
        self.assertEqual((s["online"], s["in_network"], s["room"]), (False, False, self.bad))
        self.assertIn("nicht im Zigbee-Netz", s["error"])
        self.service.delete_sensor(SNZB)
        self.service.poll_sensors(force=True)
        self.assertNotIn(SNZB, [s["id"] for s in self.service.state()["sensors"]])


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

    def test_name_room_and_removal(self):
        self.call("PATCH", f"/api/sensors/{SNZB}", {"name": "Fensterbank", "room": self.bad})
        self.call("POST", f"/api/sensors/{SNZB}/refresh", expect=409)
        self.z2m.wake(SNZB)
        self.assertEqual(self.call("POST", f"/api/sensors/{SNZB}/fine"), {"step": 0.2})
        state = self.call("GET", "/api/state")
        s = next(x for x in state["sensors"] if x["id"] == SNZB)
        self.assertEqual((s["name"], s["room"], s["kind"]), ("Fensterbank", self.bad, "zigbee"))
        self.service.poll_sensors(force=True)
        self.call("POST", f"/api/zigbee/devices/{SNZB}/remove", {})   # „Entfernen“: the Pi unpairs it
        state = self.call("GET", "/api/state")
        self.assertEqual([x["id"] for x in state["sensors"]], [AQARA])
        self.assertNotIn(SNZB, self.service.store.data["sensors"])
        self.assertNotIn(SNZB, self.service._sensor_live)
        self.service.poll_sensors(force=True)   # and it does not come back
        self.assertEqual([x["id"] for x in self.service.state()["sensors"]], [AQARA])


if __name__ == "__main__":
    unittest.main()
