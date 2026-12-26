"""Tests for heizapp.matter_net (0.5.20): the app's connection to the Matter program – which devices it finds, what they
say, its commands and how they are confirmed, a device without power, pairing with the device's code, removing.

The Matter program is played by tests/fake_matter.py (the answers of the real matter-server 1.6.2, recorded in a test
Linux with simulated devices). No radio, no Bluetooth, no real Matter device.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_matter import (CODE, LAN, OTHER_CODE, QR, SILENT, THREAD, FakeMatter, _Failure, bridge, contact, lamp,  # noqa: E402
                         plug)
from fake_router import make_dataset  # noqa: E402
from heizapp import logs, matter_net  # noqa: E402
from heizapp.matter_net import MatterNet, clean_code  # noqa: E402
from heizapp.service import ActionError  # noqa: E402

DATASET = make_dataset("Testnetz", 20, bytes(range(16)), bytes(range(16, 32)))
AT_ONCE = {"transitionTime": 0, "optionsMask": {}, "optionsOverride": {}}
EVEN_OFF = {"transitionTime": 0, "optionsMask": {"executeIfOff": True}, "optionsOverride": {"executeIfOff": True}}


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("timed out")


def is_on(values):
    return values["state"] == "ON"


def is_off(values):
    return values["state"] == "OFF"


class Base(unittest.TestCase):
    """The pretend program and the app's connection to it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="/tmp")).resolve()   # a socket's name may have about 100 characters
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.program = FakeMatter(self.tmp)
        self.addCleanup(self.program.stop)
        self.net = self.make_net()

    def make_net(self, router=None):
        net = MatterNet(self.tmp, router, retry=(0.02,))
        net.pause, net.answer, net.find, net.pair_wait, net.remove_wait = 0.02, 2.0, 1.0, 3.0, 2.0
        self.addCleanup(net.stop)
        return net

    def connect(self, *devices) -> list[int]:
        numbers = [self.program.add(d) for d in devices]
        if not self.program.running:
            self.program.start()
        self.net.start()
        until(lambda: self.net.problem() is None)
        return numbers

    def told(self, name="device_command"):
        """What the program was asked for since the last look."""
        found = self.program.commands(name)
        self.program.asked.clear()
        return found

    def words(self, caught):
        return str(caught.exception), caught.exception.status


class ConnectionTest(Base):
    def test_not_on_this_pi(self):
        net = MatterNet(None)
        net.start()
        self.assertIsNone(net._thread)
        self.assertEqual(net.problem(), "Matter gibt es nur auf dem Raspberry Pi.")
        self.assertEqual((net.plugs(), net.lights(), net.view()["nodes"], net.busy()), ([], [], [], None))
        self.assertIsNone(net.send("matter-2-1", {"state": "ON"}))
        net.look()
        net.stop()

    def test_it_comes_and_goes(self):
        self.net.start()
        time.sleep(0.05)
        self.assertEqual((self.net.problem(), self.net.view()["state"]), ("Das Matter-Programm läuft nicht.", "off"))
        with self.assertRaises(ActionError) as caught:
            self.net.pair(CODE)
        self.assertEqual(self.words(caught), ("Das Matter-Programm läuft nicht.", 409))
        with self.assertLogs("heizapp", "INFO") as said:
            self.connect(plug(on=True), lamp())   # it was set up meanwhile
            view = self.net.view()
            self.assertEqual({k: view[k] for k in ("state", "problem", "version", "bluetooth", "find", "pairing")},
                             {"state": "connected", "problem": None, "version": "1.6.2", "bluetooth": True, "find": 1,
                              "pairing": None})
            self.assertEqual(self.net.summary(), "Matter-Programm 1.6.2 läuft · mit Bluetooth · 2 Gerät(e), darin "
                                                 "1 Steckdose(n) und 1 Lampe(n)")
            self.assertFalse(self.net.plug("matter-2-1")["gone"])
            self.program.stop()
            until(lambda: self.net.view()["state"] == "off")
        self.assertEqual([line.split(":", 2)[2] for line in said.output],
                         ["Matter: mit dem Matter-Programm verbunden – 2 Gerät(e)",
                          "Matter: Verbindung zum Matter-Programm beendet – das Matter-Programm hat die Verbindung beendet"])
        self.assertEqual(self.net.summary(), "Das Matter-Programm läuft nicht.")
        shown = self.net.plug("matter-2-1")   # its devices stay in the app: without connection
        self.assertEqual((shown["gone"], shown["state"]), (True, "ON"))
        self.assertIsNone(self.net.send("matter-2-1", {"state": "OFF"}))
        self.program.report(2, "1/6/0", False)   # by hand, while the program does not run
        self.program.start()
        until(lambda: self.net.problem() is None)
        self.assertEqual(self.net.plug("matter-2-1")["state"], "OFF")

    def test_a_device_removed_while_it_did_not_run(self):
        self.connect(plug(), lamp())
        self.program.stop()
        until(lambda: self.net.problem())
        del self.program.nodes[2]
        self.program.start()
        until(lambda: self.net.problem() is None)
        self.assertEqual((self.net.plugs(), [x["ieee"] for x in self.net.lights()]), ([], ["matter-3-1"]))

    def test_it_does_not_take_the_app(self):
        self.program.refuses = True
        self.program.start()
        with self.assertLogs("heizapp", "WARNING") as said:
            self.net.start()
            until(lambda: self.net.view()["state"] == "error")
            time.sleep(0.15)   # it goes on trying …
        until(lambda: self.net.problem() == "Keine Verbindung zum Matter-Programm (unerwartete Antwort vom Matter-Programm).")
        self.assertEqual(len(said.output), 1)   # … and says it once
        self.program.refuses = False
        until(lambda: self.net.problem() is None)

    def test_a_socket_that_was_left_behind(self):
        self.program.start()
        self.program._server.shutdown()
        self.program._server.server_close()
        self.program._server = None   # the program is gone, its socket is still there
        self.net.start()
        until(lambda: self.net.problem() == "Keine Verbindung zum Matter-Programm (es läuft nicht).")

    def test_it_does_not_name_its_devices(self):
        """An answer that cannot be is no reason to believe there are none: the app asks again."""
        original, broken = self.program.do, [True]

        def do(command, args):
            if command == "start_listening" and broken:
                broken.pop()
                raise _Failure({"error_code": 0, "details": "not ready"})
            return original(command, args)
        self.program.do = do
        with self.assertLogs("heizapp", "WARNING") as said:
            self.connect(plug())
        self.assertIn("nennt seine Geräte nicht (not ready)", said.output[0])
        self.assertEqual(len(self.net.plugs()), 1)

    def test_stop(self):
        self.connect(plug())
        thread = self.net._thread
        self.net.stop()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        until(lambda: not self.program.sessions)   # the program sees it a moment later

    def test_messages_that_make_no_sense(self):
        self.connect(plug(on=True, watts=5, wh=10))
        def seen():
            return [{k: v for k, v in n.items() if k != "heard"} for n in self.net.view()["nodes"]]
        before = seen()
        for text in ("", "{", "7", "[]", "null", '{"event": 5}', '{"event": "attribute_updated"}', '{"message_id": 9}',
                     '{"event": "attribute_updated", "data": [2, "1/6/0"]}', '{"message_id": "abc", "result": 1}',
                     '{"event": "attribute_updated", "data": ["2", "1/6/0", false]}',
                     '{"event": "attribute_updated", "data": [2, 160, false]}',
                     '{"event": "attribute_updated", "data": [2, "1/6/²", false]}',
                     '{"event": "attribute_updated", "data": [77, "1/6/0", false]}',
                     '{"event": "node_updated", "data": {"node_id": "2"}}', '{"event": "node_updated", "data": null}',
                     '{"event": "node_added", "data": {"node_id": -4}}', '{"event": "node_removed", "data": {}}',
                     '{"event": "node_event", "data": 3}', '{"event": "server_info_updated", "data": 0}'):
            self.net._message(text)
        self.assertEqual(seen(), before)
        self.assertEqual(self.net.plug("matter-2-1")["state"], "ON")
        for path, value in (("1/6/0", "ja"), ("1/144/8", "viel"), ("1/145/1", 7), ("1/145/1", {"0": -5}), ("1/6/16387", 9),
                            ("0/40/10", "2.0")):
            self.program.report(2, path, value)
        until(lambda: self.net.view()["nodes"][0]["firmware"] == "2.0")   # the last one
        shown = self.net.plug("matter-2-1")
        self.assertEqual((shown["state"], shown["power"], shown["energy_wh"], shown["power_on_behavior"]),
                         (None, None, None, "previous"))

    def test_not_more_than_the_app_can_hold(self):
        with mock.patch.object(matter_net, "MAX_NODES", 2), mock.patch.object(matter_net, "MAX_DEVICES", 3):
            self.connect(plug(count=2), plug(count=2), plug())
            self.assertEqual([x["ieee"] for x in self.net.plugs()], ["matter-2-1", "matter-2-2", "matter-3-1"])
            self.program.tell("node_added", {"node_id": 9, **plug()})
            self.program.report(2, "1/6/0", True)
            until(lambda: self.net.plug("matter-2-1")["state"] == "ON")
            self.assertEqual([n["node"] for n in self.net.view()["nodes"]], [2, 3])


class DevicesTest(Base):
    """What the app makes of what a device says it consists of."""

    def meters(self, *devices):
        self.connect(*devices)
        return [(x["ieee"], x["endpoint"], x["meter"]) for x in self.net.plugs()]

    def test_the_meter_of_a_plug(self):
        self.assertEqual(self.meters(plug(), plug(watts=5), plug(watts=5, meter=3), plug(watts=5, count=2),
                                     plug(watts=5, count=2, apart=True), plug(watts=5, count=2, meter=7)),
                         [("matter-2-1", 1, None),                               # it does not measure
                          ("matter-3-1", 1, 1),                                  # in the plug's own part
                          ("matter-4-1", 1, 3),                                  # in a part of its own: the only one
                          ("matter-5-1", 1, 1), ("matter-5-2", 2, 2),
                          ("matter-6-1", 1, 10), ("matter-6-2", 2, 11),          # they say whose power they measure
                          ("matter-7-1", 1, None), ("matter-7-2", 2, None)])     # nobody says it: better no value

    def test_a_meter_that_belongs_to_a_plug(self):
        device = plug(watts=5, count=2, meter=7)
        device["endpoint_parents"].update({"7": 1, "8": 2})
        self.assertEqual(self.meters(device), [("matter-2-1", 1, 7), ("matter-2-2", 2, 8)])

    def test_what_a_plug_says(self):
        self.connect(plug(watts=42.54, wh=1234.5678, on=True, startup=1), plug(startup=False))
        shown = self.net.plug("matter-2-1")
        self.assertEqual({k: shown[k] for k in ("state", "power", "energy_wh", "power_on_behavior", "measures", "gone",
                                                "heard", "at", "power_at")},
                         {"state": "ON", "power": 42.5, "energy_wh": 1234.568, "power_on_behavior": "on", "measures": True,
                          "gone": False, "heard": None, "at": None, "power_at": None})   # not since the app started
        self.assertEqual({k: self.net.plug("matter-3-1")[k] for k in ("state", "power", "energy_wh", "power_on_behavior",
                                                                      "measures")},
                         {"state": "OFF", "power": None, "energy_wh": None, "power_on_behavior": None, "measures": False})
        self.program.report(2, "1/144/8", -300)   # around zero a meter may say a little less than nothing
        until(lambda: self.net.plug("matter-2-1")["power"] == 0)
        self.assertIsNone(self.net.plug("matter-9-1"))
        self.assertIsNone(self.net.light("matter-2-1"))   # a plug is no lamp

    def test_when_it_said_what(self):
        """Power and meter come one by one: the recording has to know when the meter said its value."""
        self.connect(plug(watts=10, wh=100))
        with mock.patch.object(matter_net.time, "time", side_effect=lambda: 1000.0):
            self.program.report(2, "1/144/8", 20_000)
            until(lambda: self.net.plug("matter-2-1")["power"] == 20)
        shown = self.net.plug("matter-2-1")
        self.assertEqual((shown["power_at"], shown["at"], shown["heard"]), (1000.0, None, 1000.0))
        with mock.patch.object(matter_net.time, "time", side_effect=lambda: 2000.0):
            self.program.report(2, "1/145/1", {"0": 101_000})
            until(lambda: self.net.plug("matter-2-1")["energy_wh"] == 101)
        shown = self.net.plug("matter-2-1")
        self.assertEqual((shown["power_at"], shown["at"], shown["heard"]), (1000.0, 2000.0, 2000.0))

    def test_a_plug_without_a_counter(self):
        device = plug(watts=10)
        del device["attributes"]["1/145/1"]
        self.connect(device)
        self.program.report(2, "1/144/8", 30_000)
        shown = until(lambda: (v := self.net.plug("matter-2-1"))["power"] == 30 and v)
        self.assertIsNone(shown["energy_wh"])
        self.assertEqual(shown["at"], shown["power_at"])

    def test_what_lamps_can(self):
        self.connect(lamp(level=None), lamp(low=3), lamp(mired=370), lamp(mired=370, hue=120), lamp(mired=370, hue=1, xy=True))
        self.assertEqual([x["caps"] for x in self.net.lights()],
                         [{"dim": False, "min": 1, "temp": None, "color": False},
                          {"dim": True, "min": 3, "temp": None, "color": False},
                          {"dim": True, "min": 1, "temp": [153, 500], "color": False},
                          {"dim": True, "min": 1, "temp": [153, 500], "color": True},
                          {"dim": True, "min": 1, "temp": [153, 500], "color": True}])
        shown = self.net.light("matter-4-1")
        self.assertEqual({k: shown[k] for k in ("state", "brightness", "color_temp", "mode", "gone")},
                         {"state": "OFF", "brightness": 254, "color_temp": 370, "mode": "color_temp", "gone": False})
        self.assertIsNone(self.net.light("matter-2-1")["brightness"])

    def test_names_and_places(self):
        self.connect(plug("Shelly", "Shelly Plug M Gen3", label="Trockner"), lamp("Nanoleaf", "A19", label="  Lese \n lampe "),
                     bridge({3: "Flur", 4: "Keller"}, "Signify", "Hue Bridge"), contact("Aqara", "Contact P2"))
        self.assertEqual([(x["ieee"], x["model"], x["label"], x["behind"]) for x in self.net.plugs() + self.net.lights()],
                         [("matter-2-1", "Shelly Plug M Gen3", "Trockner", False),   # the maker's name only once
                          ("matter-3-1", "Nanoleaf A19", "Lese lampe", False),
                          ("matter-4-3", "Signify Bulb", "Flur", True), ("matter-4-4", "Signify Bulb", "Keller", True)])
        nodes = self.net.view()["nodes"]
        self.assertEqual([(n["node"], n["model"], n["firmware"], n["via"], n["bridge"], n["others"]) for n in nodes],
                         [(2, "Shelly Plug M Gen3", "1.4.2", "wifi", False, []),
                          (3, "Nanoleaf A19", "1.4.2", "thread", False, []),
                          (4, "Signify Hue Bridge", "1.4.2", "lan", True, []),
                          (5, "Aqara Contact P2", "1.4.2", "thread", False, ["Tür-/Fensterkontakt"])])
        self.assertEqual(nodes[2]["devices"], [{"id": "matter-4-3", "kind": "light"}, {"id": "matter-4-4", "kind": "light"}])
        self.assertEqual(nodes[0]["paired_at"], "2026-12-22T17:27:58.979000")

    def test_a_kind_nobody_has_heard_of(self):
        device = contact()
        device["attributes"]["1/29/0"] = [{"0": 4711, "1": 1}, "x", {"1": 2}]
        self.connect(device)
        self.assertEqual(self.net.view()["nodes"][0]["others"], ["anderes Gerät"])

    def test_the_hardware_address(self):
        self.connect(plug(mac="A0B1C2D3E4F5"), plug())
        self.assertEqual(self.net.mac("matter-2-1"), {"A0B1C2D3E4F5"})
        for value in (None, 5, [1], [{"4": None}], [{"4": "§§"}], [{"4": 7}], [{"4": "AAAA"}], [{"4": "AAAAAAAA"}]):
            self.program.report(3, "0/51/0", value)
            self.program.report(3, "1/6/0", value is None)
            until(lambda: self.net.plug("matter-3-1")["state"] == ("ON" if value is None else "OFF"))
            self.assertEqual(self.net.mac("matter-3-1"), set(), value)
        self.assertEqual(self.net.mac("matter-9-9"), set())

    def test_a_lamp_behind_a_bridge_without_power(self):
        self.connect(bridge({3: "Flur", 4: "Keller"}))
        self.program.report(2, "3/57/17", False)
        until(lambda: self.net.light("matter-2-3")["gone"])
        self.assertFalse(self.net.light("matter-2-4")["gone"])
        self.assertFalse(self.net.view()["nodes"][0]["gone"])   # the bridge is there

    def test_a_device_changes(self):
        """A lamp more behind a bridge, another name: the list follows."""
        self.connect(bridge({3: "Flur"}))
        new = bridge({3: "Diele", 4: "Keller"})
        self.program.nodes[2].update(attributes=new["attributes"], endpoint_parents=new["endpoint_parents"])
        self.program.tell("node_updated", self.program.nodes[2])
        until(lambda: [x["label"] for x in self.net.lights()] == ["Diele", "Keller"])
        self.program.report(2, "4/57/5", "Waschkeller")
        until(lambda: self.net.lights()[1]["label"] == "Waschkeller")


class CommandTest(Base):
    """Commands in Zigbee2MQTT's words, and how they are confirmed."""

    def do(self, ident, payload, check=lambda values: False, seconds=2.0):
        """Send it and wait for its confirmation – or for values the check is content with."""
        after = self.net.send(ident, payload)
        self.assertIsNotNone(after, payload)
        return self.net.wait(ident, after, check, seconds)

    def test_a_plug(self):
        self.connect(plug(count=2))
        self.assertEqual(self.do("matter-2-2", {"state": "ON"}, is_on)["state"], "ON")
        self.assertEqual(self.told(), [{"node_id": 2, "endpoint_id": 2, "cluster_id": 6, "command_name": "On", "payload": {}}])
        self.assertEqual((self.net.plug("matter-2-1")["state"], self.net.plug("matter-2-2")["state"]), ("OFF", "ON"))
        self.do("matter-2-2", {"state": "OFF", "brightness": 80}, is_off)
        self.assertEqual([c["command_name"] for c in self.told()], ["Off"])

    def test_a_lamp(self):
        """On comes first, together with the brightness: a lamp that is off takes no colour of light."""
        self.connect(lamp(mired=370, hue=0))
        shown = self.do("matter-2-1", {"state": "ON", "brightness": 100, "color_temp": 250},
                        lambda v: v["state"] == "ON" and v["brightness"] == 100)
        self.assertEqual((shown["state"], shown["brightness"]), ("ON", 100))
        until(lambda: self.net.light("matter-2-1")["color_temp"] == 250)
        self.assertEqual(self.told(), [
            {"node_id": 2, "endpoint_id": 1, "cluster_id": 8, "command_name": "MoveToLevelWithOnOff",
             "payload": {"level": 100, **AT_ONCE}},
            {"node_id": 2, "endpoint_id": 1, "cluster_id": 768, "command_name": "MoveToColorTemperature",
             "payload": {"colorTemperatureMireds": 250, **EVEN_OFF}}])
        self.do("matter-2-1", {"color": {"hue": 180, "saturation": 50}})
        self.assertEqual(self.told()[0]["payload"], {"hue": 127, "saturation": 127, **EVEN_OFF})
        self.assertEqual(self.net.light("matter-2-1")["mode"], "hs")

    def test_a_lamp_that_only_takes_x_and_y(self):
        self.connect(lamp(mired=370, hue=0, xy=True))
        for hue, saturation, x, y in ((0, 100, 0.64, 0.33), (120, 100, 0.3, 0.6), (240, 100, 0.15, 0.06), (0, 0, 0.3127, 0.329)):
            self.assertEqual(self.do("matter-2-1", {"color": {"hue": hue, "saturation": saturation}})["color_mode"], "xy")
            sent = self.told()[0]
            self.assertEqual(sent["command_name"], "MoveToColor")
            self.assertAlmostEqual(sent["payload"]["colorX"] / 65536, x, places=2)   # the corners of sRGB, and white
            self.assertAlmostEqual(sent["payload"]["colorY"] / 65536, y, places=2)

    def test_a_lamp_that_only_goes_on_and_off(self):
        self.connect(lamp(level=None))
        self.assertEqual(self.do("matter-2-1", {"state": "ON", "brightness": 60}, is_on)["state"], "ON")
        self.assertEqual([c["command_name"] for c in self.told()], ["On"])
        self.assertIsNone(self.net.send("matter-2-1", {"brightness": 60}))   # nothing to send

    def test_a_plug_that_comes_on_after_a_power_cut(self):
        self.connect(plug(), plug(startup=False))
        shown = self.do("matter-2-1", {"power_on_behavior": "on"}, lambda v: v["power_on_behavior"] == "on")
        self.assertEqual(shown["power_on_behavior"], "on")
        self.assertEqual(self.told("write_attribute"), [{"node_id": 2, "attribute_path": "1/6/16387", "value": 1}])
        self.assertIsNone(self.net.send("matter-3-1", {"power_on_behavior": "on"}))   # it has no such setting

    def test_a_command_that_changes_nothing(self):
        """The device says nothing then – the confirmation has to do."""
        self.connect(plug(on=True))
        start = time.monotonic()
        self.assertEqual(self.do("matter-2-1", {"state": "ON"}, is_on, 5)["state"], "ON")
        self.assertLess(time.monotonic() - start, 1)

    def test_a_command_that_was_overtaken(self):
        """The lamp was told „on“ and – before anyone looked – „off“: both were confirmed. Waiting for the first one must
        not end with „no answer“ just because the lamp is off by now."""
        self.connect(lamp())
        first = self.net.send("matter-2-1", {"state": "ON"})
        second = self.net.send("matter-2-1", {"state": "OFF"})
        until(lambda: {first, second} <= set(self.net._ended))
        start = time.monotonic()
        self.assertIsNotNone(self.net.wait("matter-2-1", first, lambda v: False, 5))
        self.assertIsNotNone(self.net.wait("matter-2-1", second, lambda v: False, 5))
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(self.net._ended, {})

    def test_nobody_waits(self):
        self.connect(plug())
        with mock.patch.object(matter_net, "MAX_ENDED", 5):
            for _ in range(20):
                last = self.net.send("matter-2-1", {"state": "ON"})
            until(lambda: last in self.net._ended and len(self.net._asked) == 0)
            self.assertLessEqual(len(self.net._ended), 5)

    def test_a_device_that_refuses(self):
        self.connect(lamp(mired=370))
        original = self.program._device_command

        def refuse(node, args):
            if args["cluster_id"] == 768:
                raise _Failure({"error_code": 7, "details": "Unsupported command"})
            return original(node, args)
        self.program._device_command = refuse
        with self.assertLogs("heizapp", "WARNING") as said:
            self.assertIsNone(self.do("matter-2-1", {"state": "ON", "color_temp": 200}, lambda v: False, 5))
        self.assertIn("Gerät 2 (Muster Lamp) hat einen Befehl abgelehnt – Unsupported command", said.output[0])
        self.assertFalse(self.net.light("matter-2-1")["gone"])   # it is there – and on: the first step was done
        self.assertEqual(self.net.light("matter-2-1")["state"], "ON")

    def test_a_setting_that_is_refused(self):
        self.connect(plug())
        self.program._write_attribute = lambda node, args: [{"Path": {}, "Status": 135}]
        with self.assertLogs("heizapp", "WARNING") as said:
            self.assertIsNone(self.do("matter-2-1", {"power_on_behavior": "on"}, lambda v: False, 5))
        self.assertIn("Status 135", said.output[0])

    def test_without_power(self):
        self.connect(lamp(on=True))
        self.program.power(2, False)
        with self.assertLogs("heizapp", "INFO") as said:
            start = time.monotonic()
            self.assertIsNone(self.do("matter-2-1", {"state": "OFF"}, is_off, 5))
            self.assertLess(time.monotonic() - start, 1)   # not only when the time is over
            shown = self.net.light("matter-2-1")
            self.assertEqual((shown["gone"], shown["state"]), (True, "ON"))
            self.assertEqual(self.net.summary(), "Matter-Programm 1.6.2 läuft · mit Bluetooth · 1 Gerät(e), darin 1 Lampe(n) · "
                                                 "1 nicht erreichbar")
            self.assertFalse(self.net.answers("matter-2-1", 5))
            self.program.power(2, True)
            until(lambda: not self.net.light("matter-2-1")["gone"])
        self.assertEqual([line.split(":", 2)[2] for line in said.output],
                         ["Matter: Gerät 2 (Muster Lamp) antwortet nicht", "Matter: Gerät 2 (Muster Lamp) antwortet wieder"])
        self.assertTrue(self.net.answers("matter-2-1", 5))

    def test_power_comes_back_while_a_command_is_open(self):
        """The real program gives the old command up just after the device said that it is there again: the command did not
        arrive, but the device is not lost."""
        self.connect(lamp())
        self.program.silence = 5
        self.program.power(2, False)
        after = self.net.send("matter-2-1", {"state": "ON"})
        until(lambda: self.told())
        self.program.power(2, True)
        self.assertIsNone(self.net.wait("matter-2-1", after, is_on, 2))
        self.assertFalse(self.net.light("matter-2-1")["gone"])
        self.net.look()   # to be sure it is asked at once
        until(lambda: self.told("read_attribute"))
        until(lambda: self.net._nodes[2]["tries"] == 0)
        self.assertFalse(self.net.light("matter-2-1")["gone"])

    def test_power_goes_between_two_steps(self):
        """It confirmed the first step and says its new values, then nothing any more: the next look finds out."""
        self.connect(lamp(mired=370))
        do = self.program.do

        def cut(command, args):
            result = do(command, args)
            if args.get("command_name") == "MoveToLevelWithOnOff":
                self.program.power(2, False)
            return result
        self.program.do = cut
        self.assertIsNone(self.do("matter-2-1", {"state": "ON", "brightness": 100, "color_temp": 250}))
        until(lambda: self.net.light("matter-2-1")["brightness"] == 100)
        self.net.look()
        until(lambda: self.net.light("matter-2-1")["gone"])

    def test_the_program_says_it_is_gone(self):
        """After minutes the program notices itself that a device is away, and later that it is back."""
        self.connect(plug(on=True, watts=50, wh=70))
        self.program.report(2, "1/145/1", {"0": 71_000})
        until(lambda: self.net.plug("matter-2-1")["at"])
        at = self.net.plug("matter-2-1")["at"]
        self.program.power(2, False)
        self.do("matter-2-1", {"state": "OFF"})   # the app notices first: lost
        with self.assertLogs("heizapp", "INFO") as said:
            self.program.available(2, False)
            until(lambda: said.output)
            shown = self.net.plug("matter-2-1")
            self.assertEqual((shown["gone"], shown["state"], shown["energy_wh"], shown["at"]), (True, "ON", 71, at))
            self.program.nodes[2]["attributes"].update({"1/6/0": False, "1/145/1": {"0": 80_000}})
            self.program.dark.clear()
            self.program.available(2, True)   # it answered: with what it says now
            until(lambda: not self.net.plug("matter-2-1")["gone"])
        shown = self.net.plug("matter-2-1")
        self.assertEqual((shown["state"], shown["energy_wh"]), ("OFF", 80))
        self.assertGreater(shown["at"], at)
        self.assertEqual([line.split(") ")[-1] for line in said.output], ["ist nicht erreichbar", "ist wieder erreichbar"])

    def test_a_change_of_a_device_that_is_lost(self):
        """„node_updated“ without „it is there again“ is no word from the device: it stays lost."""
        self.connect(lamp())
        self.program.power(2, False)
        self.do("matter-2-1", {"state": "ON"})
        self.program.tell("node_updated", self.program.nodes[2])
        self.program.tell("node_added", {"node_id": 8, **plug()})
        until(lambda: self.net.plugs())
        self.assertTrue(self.net.light("matter-2-1")["gone"])

    def test_the_program_stops_meanwhile(self):
        self.connect(plug())
        self.program.power(2, False)
        self.program.silence = 0.6
        after = self.net.send("matter-2-1", {"state": "ON"})
        threading.Timer(0.1, self.program.stop).start()
        start = time.monotonic()
        self.assertIsNone(self.net.wait("matter-2-1", after, is_on, 5))
        self.assertLess(time.monotonic() - start, 1.5)

    def test_a_device_that_does_not_exist(self):
        self.connect(plug())
        self.assertIsNone(self.net.send("matter-7-1", {"state": "ON"}))
        self.assertIsNone(self.net.answers("matter-7-1", 1))
        self.assertIsNone(self.net.wait("matter-7-1", 0, is_on, 1))

    def test_a_question(self):
        """„get“: the state always, the rest if it was asked for – and the device has it."""
        self.connect(lamp(mired=370), plug(watts=5))
        for ident, wanted, paths in (("matter-2-1", {"state": ""}, ["1/6/0"]),
                                     ("matter-2-1", {"brightness": "", "color_temp": ""},
                                      ["1/6/0", "1/8/0", "1/768/7", "1/768/8"]),
                                     ("matter-3-1", {"power": "", "brightness": ""}, ["1/6/0", "1/144/8", "1/145/1"])):
            after = self.net.send(ident, wanted, "get")
            self.assertIsNotNone(self.net.wait(ident, after, lambda v: True, 2))
            self.assertEqual(self.told("read_attribute")[0]["attribute_path"], paths)


class LookTest(Base):
    """Every round of the app: devices that have been silent for long are asked."""

    def look(self):
        self.net.look()
        until(lambda: not any(n["asked"] == float("inf") for n in self.net._nodes.values()))

    def asked(self):
        return {q["node_id"]: q["attribute_path"] for q in self.told("read_attribute")}

    def test_who_is_asked(self):
        self.net.look()   # not connected: nobody
        self.connect(plug(watts=5, wh=10), lamp(mired=370), contact(), plug(count=2))
        self.look()       # nobody has said anything since the app started
        self.assertEqual(self.asked(), {2: ["1/6/0", "1/144/8", "1/145/1"], 3: ["1/6/0", "1/8/0", "1/768/7", "1/768/8"],
                                        5: ["1/6/0", "2/6/0"]})   # not the contact: the app has no use for it
        shown = self.net.plug("matter-2-1")
        self.assertTrue(shown["heard"] and shown["at"] and shown["power_at"])
        self.look()
        self.assertEqual(self.asked(), {})   # they have answered
        self.program.available(3, False)
        until(lambda: self.net.light("matter-3-1")["gone"])
        self.net.quiet = 0
        self.look()
        self.assertEqual(sorted(self.asked()), [2, 5])   # one the program itself calls gone is not asked

    def test_a_plug_that_says_only_its_power(self):
        """It says its power all the time, its meter only when that goes up: the meter has to be asked for."""
        self.connect(plug(watts=5, wh=10))
        self.look()
        self.told()
        self.net._nodes[2]["metered"][(1, 145)] -= 700
        self.program.report(2, "1/144/8", 6000)
        until(lambda: self.net.plug("matter-2-1")["power"] == 6)
        self.look()
        self.assertEqual(sorted(self.asked()), [2])
        self.assertGreater(self.net.plug("matter-2-1")["at"], time.time() - 5)

    def test_without_power(self):
        self.connect(lamp(on=True))
        self.look()
        self.net.quiet, self.net.lost = 0, 3600
        self.program.power(2, False)
        self.look()
        self.assertFalse(self.net.light("matter-2-1")["gone"])   # it may have been busy: once more
        self.net.quiet = 3600
        with self.assertLogs("heizapp", "INFO") as said:
            self.look()
        self.assertIn("Matter: Gerät 2 (Muster Lamp) antwortet nicht mehr – ohne Strom?", said.output[0])
        self.assertTrue(self.net.light("matter-2-1")["gone"])
        self.told()
        self.net.quiet = 0
        self.look()
        self.assertEqual(self.asked(), {})   # not again in every round
        self.net.lost = 0
        self.look()
        self.assertEqual(sorted(self.asked()), [2])
        self.program.dark.clear()
        self.look()
        self.assertFalse(self.net.light("matter-2-1")["gone"])   # it answers: it is back

    def test_one_answer_is_enough(self):
        self.connect(lamp())
        self.net.quiet = 0
        self.program.power(2, False)
        self.look()
        self.program.dark.clear()
        self.look()
        self.program.power(2, False)
        self.look()
        self.assertFalse(self.net.light("matter-2-1")["gone"])   # once in a while no answer does not add up

    def test_one_question_at_a_time(self):
        self.connect(lamp())
        self.net.quiet = 0
        self.program.power(2, False)
        self.program.silence = 0.3
        self.net.look()
        self.net.look()
        until(lambda: not any(n["asked"] == float("inf") for n in self.net._nodes.values()))
        self.assertEqual(len(self.told("read_attribute")), 1)


class CodeTest(unittest.TestCase):
    def test_what_people_type(self):
        for text in (CODE, "3497-011-2332", " 3497 011 2332 ", "3497–011–2332", "3497.011.2332", "3497\n0112332"):
            self.assertEqual(clean_code(text), CODE)
        self.assertEqual(clean_code("1" * 21), "1" * 21)
        self.assertEqual(clean_code(" mt:y.k9042c00ka0648g00\n"), QR)   # - and . belong to it

    def test_what_it_cannot_be(self):
        for text, words in (("", "11 Ziffern"), (None, "11 Ziffern"), (34970112332, "11 Ziffern"), ("Diele", "11 Ziffern"),
                            ("3497-011-233", "Das sind 10 Ziffern"), ("1" * 20, "Das sind 20 Ziffern"), ("MT:", "11 Ziffern"),
                            ("MT:Y.K9042C00KA0648G00;rm", "11 Ziffern"), ("٣٤٩٧٠١١٢٣٣٢", "Das sind 11 Ziffern"),
                            ("1" * 401, "11 Ziffern"), ("https://example.org/MT:Y.K9042C00KA0648G00", "11 Ziffern")):
            with self.assertRaises(ActionError, msg=repr(text)) as caught:
                clean_code(text)
            self.assertIn(words, str(caught.exception))


class PairTest(Base):
    def paired(self, code=CODE):
        """Pair, wait for the end and return what the page gets."""
        job = self.net.pair(code)["pairing"]
        view = until(lambda: (p := self.net.view()["pairing"])["state"] != "running" and p)
        self.assertEqual(view["id"], job)
        return view

    def test_a_new_device(self):
        router = mock.Mock(dataset=lambda: DATASET)
        self.net = self.make_net(router)
        self.connect(plug())
        self.program.ready[CODE] = lamp("Nanoleaf", "A19", mired=370)
        self.program.takes = 0.15
        with self.assertLogs("heizapp", "INFO") as said:
            job = self.net.pair("3497-011-2332")
            view = self.net.view()["pairing"]
            self.assertEqual((view["id"], view["state"], view["seconds"], view["node"], view["error"]),
                             (job["pairing"], "running", 0, None, None))
            self.assertEqual(self.net.busy(), "Gerade wird ein Matter-Gerät angelernt.")
            with self.assertRaises(ActionError) as caught:
                self.net.pair(OTHER_CODE)
            self.assertEqual(self.words(caught), ("Gerade wird schon ein Matter-Gerät angelernt.", 409))
            view = until(lambda: (p := self.net.view()["pairing"])["state"] == "done" and p)
        self.assertEqual((view["node"], view["error"], self.net.busy()), (3, None, None))
        self.assertEqual([x["ieee"] for x in self.net.lights()], ["matter-3-1"])   # there at once
        self.assertTrue(self.net.light("matter-3-1")["heard"])
        self.assertEqual(self.program.commands("commission_with_code"),
                         [{"code": CODE, "network_only": False, "discovery_timeout_s": 1.0}])
        order = [command for command, _ in self.program.asked]
        self.assertLess(order.index("set_thread_dataset"), order.index("commission_with_code"))
        self.assertEqual(self.program.dataset, DATASET)
        text = "\n".join(said.output)
        self.assertIn("Matter: Ein neues Gerät wird gesucht\n", text + "\n")
        self.assertIn("Matter: Gerät 3 (Nanoleaf A19) angelernt – Lampe", text)
        for secret in (CODE, "3497-011-2332", DATASET):
            self.assertNotIn(secret, text)
        self.assertNotIn(CODE, logs.redact(f"Der Code {CODE} steht in einer fremden Meldung"))

    def test_without_bluetooth_and_router(self):
        self.program.bluetooth = False
        self.connect()
        self.program.ready[QR] = plug()
        with self.assertLogs("heizapp", "INFO") as said:
            self.assertEqual(self.paired(QR)["state"], "done")
        self.assertIn("wird gesucht – nur im Heimnetz (kein Bluetooth) – ohne Thread-Netz", said.output[0])
        self.assertIs(self.program.commands("commission_with_code")[0]["network_only"], True)
        self.assertEqual(self.program.commands("set_thread_dataset"), [])

    def test_a_kind_the_app_does_not_know(self):
        self.connect()
        self.program.ready[CODE] = contact()
        with self.assertLogs("heizapp", "INFO") as said:
            self.assertEqual(self.paired()["node"], 2)
        self.assertIn("angelernt – diese Geräteart kennt die App noch nicht", said.output[-1])

    def test_a_wrong_digit_is_said_at_once(self):
        self.connect()
        with self.assertRaises(ActionError) as caught:
            self.net.pair("34970112333")
        self.assertEqual(str(caught.exception), "Der Code stimmt nicht – bitte Ziffer für Ziffer vergleichen.")
        self.assertIsNone(self.net.view()["pairing"])   # nothing was started
        self.assertIsNone(self.net.busy())
        self.assertEqual(self.program.commands("commission_with_code"), [])

    def test_why_it_did_not_work(self):
        self.connect()
        for reason, details, words in (
                ("passcode-mismatch", "PASE failed", "Der Code passt nicht zu dem Gerät"),
                ("attestation-rejected", "Attestation failed", "geprüftes Matter-Gerät"),
                ("timeout", "timed out", "hat dann aber nicht mehr geantwortet"),
                ("other", "No Wi-Fi/Thread network credentials are configured", "muss der Thread-Router laufen"),
                ("other", "The device failed to connect to Thread network", "findet das Thread-Netz nicht"),
                (None, "something else", "das Matter-Programm einmal anhalten und wieder starten")):
            self.program.ready[CODE] = (1, details, reason)
            with self.assertLogs("heizapp", "WARNING") as said:
                view = self.paired()
            self.assertEqual((view["state"], view["node"]), ("failed", None))
            self.assertIn(words, view["error"])
            self.assertIn(f"({reason}: {details})", said.output[0])   # the program's own words, for the log
        self.program.ready.clear()
        with self.assertLogs("heizapp", "WARNING"):
            self.assertIn("höchstens ein paar Meter", self.paired()["error"])
        self.program.bluetooth = False
        self.program.tell("server_info_updated", self.program.info())
        until(lambda: self.net.view()["bluetooth"] is False)
        with self.assertLogs("heizapp", "WARNING"):
            self.assertIn("Dieser Pi hat gerade kein Bluetooth", self.paired()["error"])
        self.assertEqual(self.net.view()["nodes"], [])

    def test_the_program_ends_meanwhile(self):
        self.connect()
        self.program.takes = 5
        threading.Timer(0.15, self.program.stop).start()
        with self.assertLogs("heizapp", "WARNING"):
            view = self.paired()
        self.assertEqual((view["state"], view["error"]), ("failed", "Das Matter-Programm hat inzwischen angehalten oder ist neu "
                                                                    "gestartet – bitte noch einmal versuchen."))

    def test_no_answer(self):
        self.connect()
        self.program.takes, self.net.pair_wait = 1.0, 0.2
        with self.assertLogs("heizapp", "WARNING"):
            self.assertIn("nicht rechtzeitig geantwortet", self.paired()["error"])

    def test_the_access_to_the_thread_network_is_refused(self):
        self.net = self.make_net(mock.Mock(dataset=lambda: DATASET))
        self.connect()
        original = self.program.do

        def do(command, args):
            if command == "set_thread_dataset":
                raise _Failure({"error_code": 8, "details": "Invalid dataset"})
            return original(command, args)
        self.program.do = do
        self.program.ready[CODE] = plug()   # in the WLAN already: it works all the same
        with self.assertLogs("heizapp", "WARNING") as said:
            self.assertEqual(self.paired()["state"], "done")
        self.assertIn("ging nicht an das Matter-Programm – Invalid dataset", said.output[0])


class RemoveTest(Base):
    def test_gone(self):
        self.connect(plug(count=2), lamp())
        with self.assertLogs("heizapp", "INFO") as said:
            result = self.net.remove(2)
        self.assertEqual(result, {"ids": ["matter-2-1", "matter-2-2"], "message": "Das Gerät ist entfernt."})
        self.assertEqual((self.net.plugs(), len(self.net.lights()), list(self.program.nodes)), ([], 1, [3]))
        self.assertTrue(said.output[0].endswith("Matter: Gerät 2 (Muster Smart Plug) entfernt"), said.output)
        with self.assertRaises(ActionError) as caught:
            self.net.remove(2)
        self.assertEqual(self.words(caught), ("Dieses Matter-Gerät gibt es nicht (mehr).", 404))

    def test_without_power(self):
        self.connect(lamp())
        self.program.available(2, False)
        until(lambda: self.net.light("matter-2-1")["gone"])
        self.assertEqual(self.net.remove(2)["message"], "Das Gerät ist entfernt. Es war nicht erreichbar und weiß davon nichts: "
                                                        "Vor dem nächsten Anlernen muss es zurückgesetzt werden.")

    def test_the_program_does_not_know_it_any_more(self):
        self.connect(lamp())
        self.program.nodes.clear()
        self.assertEqual(self.net.remove(2)["ids"], ["matter-2-1"])
        self.assertEqual(self.net.lights(), [])

    def test_it_does_not_work(self):
        self.connect(lamp())

        def do(command, args):
            raise _Failure({"error_code": 7, "details": SILENT})
        self.program.do = do
        with self.assertLogs("heizapp", "WARNING"), self.assertRaises(ActionError) as caught:
            self.net.remove(2)
        self.assertEqual(self.words(caught), ("Das Gerät ließ sich nicht entfernen – bitte noch einmal versuchen.", 502))
        self.assertEqual(len(self.net.lights()), 1)


if __name__ == "__main__":
    unittest.main()
