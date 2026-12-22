"""Tests for the Matter plugs and lamps in the app (0.5.20): on the start page and in Geräte next to the Zigbee and WLAN
ones, switched with them, their power recorded, the same plug by WLAN and by Matter counted once, lamps that go along with
a Zigbee switch, „Licht bei Bewegung“ – and pairing and removing over the web page.

The Matter program is played by tests/fake_matter.py, Zigbee2MQTT by tests/fake_mqtt.py, the WLAN plugs and the AeroFlow
heaters by tests/fake_shelly.py and tests/fake_heater.py: no real device is reached.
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
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_button  # noqa: E402
import test_motion  # noqa: E402
import test_wifi_plug  # noqa: E402
from fake_matter import CODE, FakeMatter, _Failure, bridge, lamp, plug  # noqa: E402
from heizapp.matter_net import MatterNet  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import PLUG_MIN_SAMPLES, ActionError  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from test_button import DIMMER, FLOALT, HUE, INNR, RODRET, SMART  # noqa: E402
from test_wifi_plug import AERO, PLUG as WIFI_PLUG, SECOND  # noqa: E402

BOTH = {"heizapp.service.LIGHT_ANSWER": 0.6}   # seconds a lamp has to answer – short


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("timed out")


class WithMatter:
    """The Matter program with some devices, next to what the Base has: numbers 2, 3 … in this order."""

    def devices(self) -> list[dict]:
        return []

    def setUp(self):
        super().setUp()
        folder = Path(tempfile.mkdtemp(dir="/tmp")).resolve()   # a socket's name may have about 100 characters
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.program = FakeMatter(folder)
        for device in self.devices():
            self.program.add(device)
        self.program.start()
        self.addCleanup(self.program.stop)
        self.matter = MatterNet(folder, retry=(0.02,))
        self.matter.pause = 0.02
        self.addCleanup(self.matter.stop)
        self.service.attach_matter(self.matter)
        self.matter.start()
        until(lambda: self.matter.problem() is None)

    def told(self, name="device_command"):
        """What the Matter program was asked for since the last look: (device, part, command or value)."""
        found = [(a["node_id"], a.get("endpoint_id"), a.get("command_name", a.get("value"))) for a in self.program.commands(name)]
        self.program.asked.clear()
        return found

    def off(self):
        self.program.stop()
        until(lambda: self.matter.problem() == "Das Matter-Programm läuft nicht.")

    def refused(self, words, status, call, *args):
        with self.assertRaises(ActionError) as caught:
            call(*args)
        self.assertEqual((str(caught.exception), caught.exception.status), (words, status))
        return caught.exception


class PlugTest(WithMatter, test_wifi_plug.Base):
    """Two AeroFlow heaters, a Shelly in the WLAN – and in the Matter program a plug that measures (2), a double plug that
    does not (3) and one with a name from another app (4)."""

    def devices(self):
        return [plug("Eve", "Eve Energy", watts=1300, wh=5000, on=True, startup=2), plug("TP-Link", "Tapo P306", count=2),
                plug("IKEA", "GRILLPLATS", watts=3, wh=1, label="Wasserkocher")]

    def plugs(self) -> dict:
        return {p["id"]: p for p in self.service.state()["plugs"]}

    def test_next_to_the_others(self):
        self.adopt()
        found = self.plugs()
        self.assertEqual([(p["id"], p["kind"], p["name"], p["default"], p["meter"]) for p in found.values()],
                         [(WIFI_PLUG, "wifi", "Küche", None, True),
                          ("matter-2-1", "matter", "Matter-Steckdose 2", "Matter-Steckdose 2", True),
                          ("matter-3-1", "matter", "Matter-Steckdose 3", "Matter-Steckdose 3", False),
                          ("matter-3-2", "matter", "Matter-Steckdose 3 (2)", "Matter-Steckdose 3 (2)", False),
                          ("matter-4-1", "matter", "Wasserkocher", "Wasserkocher", True)])
        self.assertEqual({k: found["matter-2-1"][k] for k in ("model", "found", "state", "power", "heater", "room", "twin",
                                                             "error")},
                         {"model": "Eve Energy", "found": True, "state": "ON", "power": 1300, "heater": None, "room": None,
                          "twin": None, "error": None})
        self.assertIsNone(found["matter-3-1"]["power"])

    def test_switched_and_named(self):
        self.assertEqual(self.service.switch_plug("matter-3-2", {"on": True})["message"], "Matter-Steckdose 3 (2) ist an.")
        self.assertEqual(self.told(), [(3, 2, "On")])
        self.assertEqual([self.plugs()[p]["state"] for p in ("matter-3-1", "matter-3-2")], ["OFF", "ON"])
        self.service.rename_plug("matter-3-2", {"name": "Weihnachtsbaum"})
        self.service.rename_plug("matter-4-1", {"name": "Tee"})
        self.assertEqual([(p["name"], p["default"]) for p in self.plugs().values()][2:],
                         [("Weihnachtsbaum", "Matter-Steckdose 3 (2)"), ("Tee", "Wasserkocher")])
        self.service.rename_plug("matter-4-1", {"name": ""})
        self.assertEqual(self.plugs()["matter-4-1"]["name"], "Wasserkocher")
        self.service.set_plug_room("matter-3-2", {"room": self.service.create_room({"name": "Diele"})["id"]})
        self.assertTrue(self.plugs()["matter-3-2"]["room"])

    def test_a_double_plug_with_a_name(self):
        self.program.report(3, "0/40/5", "Fenster")
        until(lambda: self.plugs()["matter-3-1"]["name"] == "Fenster")
        self.assertEqual(self.plugs()["matter-3-2"]["name"], "Fenster (2)")

    def test_without_power(self):
        self.program.power(2, False)
        self.refused("Die Steckdose hat nicht geantwortet. Bitte noch einmal versuchen – oder an der Steckdose die Taste "
                     "einmal drücken.", 504, self.service.switch_plug, "matter-2-1", {"on": False})
        shown = self.plugs()["matter-2-1"]
        self.assertEqual((shown["found"], shown["state"], shown["power"], shown["error"]),
                         (False, None, None, "Die Steckdose antwortet nicht – ist sie eingesteckt?"))
        self.program.power(2, True)
        until(lambda: self.plugs()["matter-2-1"]["found"])

    def test_the_program_does_not_run(self):
        self.off()
        self.assertEqual({(p["found"], p["error"]) for p in self.plugs().values()}, {(False, "Das Matter-Programm läuft nicht.")})
        self.refused("Das Matter-Programm läuft nicht.", 503, self.service.switch_plug, "matter-2-1", {"on": False})
        self.refused("Diese Steckdose kennt die App nicht (mehr).", 404, self.service.switch_plug, "matter-9-1", {"on": False})

    def test_an_aeroflow_on_it(self):
        self.assertEqual(self.service.set_plug_heater("matter-2-1", {"heater": AERO})["message"],
                         f"Matter-Steckdose 2 gehört jetzt zu {self.heater()['name']}.")
        until(lambda: self.matter.plug("matter-2-1")["power_on_behavior"] == "on")   # after a power cut it comes on again
        self.assertEqual(self.told("write_attribute"), [(2, None, 1)])
        shown = self.heater()["plug"]
        self.assertEqual({k: shown[k] for k in ("id", "kind", "name", "found", "error", "state", "power", "measured_w")},
                         {"id": "matter-2-1", "kind": "matter", "name": "Matter-Steckdose 2", "found": True, "error": None,
                          "state": "ON", "power": 1300, "measured_w": None})
        self.aeroflow.values["heater_state"] = 1
        self.polls(PLUG_MIN_SAMPLES)
        self.assertEqual(self.heater()["plug"]["measured_w"], 1300)
        self.program.report(2, "1/6/0", False)   # its button was pressed: the heater has no power
        until(lambda: self.heater()["plug"]["state"] == "OFF")
        self.service.plug_on(AERO)
        self.assertEqual(self.heater()["plug"]["state"], "ON")
        self.program.all_told()
        self.assertTrue(self.matter.answers("matter-3-1", 1))   # later than the plug's last word: the app has heard that, too
        self.program.power(2, False)
        samples = self.heater()["plug"]["samples"]
        self.matter.answers("matter-2-1", 1)
        self.polls()   # it does not answer: its last value is no measurement
        self.assertEqual((self.heater()["plug"]["samples"], self.heater()["plug"]["found"]), (samples, False))

    def test_a_plug_that_stays_off_after_a_power_cut(self):
        """Not every Matter plug has the setting – that is no reason to warn each time. One without power is."""
        self.program.nodes[3]["attributes"].pop("1/6/16387")
        self.program.available(3, True)
        until(lambda: self.matter.plug("matter-3-1")["power_on_behavior"] is None)
        self.assertNotIn("warning", self.service.set_plug_heater("matter-3-1", {"heater": AERO}))
        self.assertEqual(self.told("write_attribute"), [])
        self.program.power(2, False)
        self.matter.answers("matter-2-1", 1)
        self.assertIn("war gerade nicht zu erreichen", self.service.set_plug_heater("matter-2-1", {"heater": SECOND})["message"])

    def test_an_unknown_one(self):
        self.refused("Diese Steckdose kennt die App nicht (mehr).", 404, self.service.set_plug_heater, "matter-7-1",
                     {"heater": AERO})
        with self.assertRaises(ActionError) as caught:
            self.assign({AERO: "matter-7-1"})
        self.assertIn("Diese Matter-Steckdose ist nicht (mehr) in der App.", str(caught.exception))
        self.assertEqual(self.assign({AERO: "matter-3-2"})["message"], "Gespeichert.")

    def recorded(self):
        """What the recording and the runs of the washing machine get in this round."""
        with mock.patch.object(self.service.energy, "sample") as energy, mock.patch.object(self.service.cycles, "sample") as runs:
            self.service._record_energy(9000.0)
        return {r["id"]: r for r in energy.call_args[0][1]}, {r["id"]: r for r in runs.call_args[0][1]}

    def test_what_is_recorded(self):
        """The meter counts with the time it said its value; whether a washing machine runs is seen in the power."""
        self.service.set_plug_appliance("matter-2-1", {"appliance": "waschmaschine"})
        self.assertEqual(self.recorded()[0], {})   # nothing said since the app started: old values are no reading
        for clock, path, value in ((1000.0, "1/145/1", {"0": 5_100_000}), (2000.0, "1/144/8", 700_000)):
            with mock.patch("heizapp.matter_net.time.time", return_value=clock):
                self.program.report(2, path, value)
                until(lambda: self.matter.plug("matter-2-1")["heard"] == clock)
        energy, runs = self.recorded()
        self.assertEqual({k: energy["matter-2-1"][k] for k in ("at", "wh", "w", "power_at", "raum")},
                         {"at": 1000.0, "wh": 5100, "w": 700, "power_at": 2000.0, "raum": None})
        self.assertEqual(runs, {"matter-2-1": {"id": "matter-2-1", "art": "waschmaschine", "at": 2000.0, "w": 700}})
        self.assertEqual(list(energy), ["matter-2-1"])   # not the double plug: it measures nothing

    def test_what_flowed_today(self):
        """The plug's meter knows no day: the app's own recording does."""
        self.assertIsNone(self.plugs()["matter-2-1"]["energy_today"])
        with mock.patch.object(self.service.energy, "day_totals", return_value={"matter-2-1": 1234.6, "matter-3-1": 5.0}):
            found = self.plugs()
            self.assertEqual((found["matter-2-1"]["energy_today"], found["matter-3-1"]["energy_today"]), (1.235, None))

    def test_the_same_plug_twice(self):
        """A Shelly in the WLAN that was paired by Matter too: one plug, so it counts once."""
        self.adopt()
        self.program.nodes[2]["attributes"]["0/51/0"][0]["4"] = "qrvM3QAB"   # AA:BB:CC:DD:00:01, as its WLAN says
        self.program.tell("node_updated", self.program.nodes[2])
        until(lambda: self.plugs()["matter-2-1"]["twin"])
        self.assertEqual({i: p["twin"] for i, p in self.plugs().items()},
                         {WIFI_PLUG: None, "matter-2-1": WIFI_PLUG, "matter-3-1": None, "matter-3-2": None, "matter-4-1": None})
        self.program.report(2, "1/145/1", {"0": 9_000_000})
        self.program.report(4, "1/145/1", {"0": 9_000})
        until(lambda: self.matter.plug("matter-4-1")["at"])
        energy, _ = self.recorded()
        self.assertEqual(sorted(energy), ["matter-4-1", WIFI_PLUG])
        day = self.service.now().date().isoformat()
        with mock.patch.object(self.service, "_plug_list", wraps=self.service._plug_list) as asked:
            shown = self.service.power_view("day", day)
        self.assertTrue(asked.called)
        self.assertNotIn("matter-2-1", json.dumps(shown))   # the page of „Strom“: neither the twin …
        self.assertNotIn("matter-3-1", json.dumps(shown))   # … nor one that does not measure
        self.service.delete_wifi_plug(WIFI_PLUG)
        self.assertIsNone(self.plugs()["matter-2-1"]["twin"])   # now it counts by Matter

    def test_removed(self):
        room = self.service.create_room({"name": "Diele"})["id"]
        self.service.set_plug_heater("matter-3-1", {"heater": AERO})
        self.service.set_plug_room("matter-3-2", {"room": room})
        self.service.rename_plug("matter-3-2", {"name": "Baum"})
        removed = self.matter.remove(3)
        self.assertEqual(self.service.forget_matter(removed["ids"], {"message": "x"}), {"message": "x"})
        self.assertNotIn("matter-3", json.dumps(self.service.store.snapshot()))
        self.assertIsNone(self.heater()["plug"])
        self.assertEqual(list(self.plugs()), ["matter-2-1", "matter-4-1"])


class LightTest(WithMatter, test_button.Base):
    """The Zigbee lamps and switches of the switch tests (FLOALT and HUE in the Wohnzimmer, INNR in the Flur) – and in the
    Matter program a colour lamp (2) and a bridge with two (3-3, 3-4)."""

    def devices(self):
        return [lamp("Nanoleaf", "A19", level=127, mired=370, hue=0, low=3), bridge({3: "Bett links", 4: "Bett rechts"})]

    def setUp(self):
        super().setUp()
        for name, value in BOTH.items():
            patcher = mock.patch(name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def shown(self, lid="matter-2-1") -> dict:
        return next(x for x in self.service.state()["lights"] if x["id"] == lid)

    def place(self, *lamps, room=None):
        for lid in lamps:
            self.service.set_light_room(lid, {"room": room or self.wohn})
        self.settle()
        self.told()
        self.z2m.commands.clear()

    def test_next_to_the_zigbee_lamps(self):
        self.assertEqual([(x["id"], x["kind"], x["name"], x["default"]) for x in self.service.state()["lights"]],
                         [(FLOALT, "zigbee", "Lampe 00F1", None), (INNR, "zigbee", "Lampe 00F2", None),
                          (HUE, "zigbee", "Lampe 00F3", None), ("matter-2-1", "matter", "Matter-Lampe 2", "Matter-Lampe 2"),
                          ("matter-3-3", "matter", "Bett links", "Bett links"),
                          ("matter-3-4", "matter", "Bett rechts", "Bett rechts")])
        shown = self.shown()
        self.assertEqual({k: shown[k] for k in ("model", "room", "state", "brightness", "dim", "colors", "lost")},
                         {"model": "Nanoleaf A19", "room": None, "state": "OFF", "brightness": 50, "dim": True,
                          "colors": ["kerze", "warm", "neutral", "kalt", "tag"], "lost": False})
        self.assertEqual(self.shown("matter-3-3")["colors"], [])
        self.service.rename_light("matter-3-3", {"name": "Leselicht"})
        self.assertEqual((self.shown("matter-3-3")["name"], self.shown("matter-3-3")["default"]), ("Leselicht", "Bett links"))

    def test_a_room_with_both_kinds(self):
        self.place("matter-2-1", "matter-3-3")
        self.service.set_light_color("matter-2-1", {"color": "warm"})
        self.service.set_light_level("matter-2-1", {"level": 40})
        self.assertEqual(self.service.switch_room_light(self.wohn, {"on": True}), {"message": "Das Licht ist an."})
        self.assertEqual({x["id"]: x["state"] for x in self.service.state()["lights"] if x["room"] == self.wohn},
                         {FLOALT: "ON", HUE: "ON", "matter-2-1": "ON", "matter-3-3": "ON"})
        self.assertEqual(sorted(self.told()), [(2, 1, "MoveToColorTemperature"), (2, 1, "MoveToLevelWithOnOff"), (3, 3, "On")])
        self.assertEqual(self.shown()["brightness"], 40)   # „Beim Einschalten“
        self.service.dim_room_light(self.wohn, {"step": 1})
        self.assertGreater(self.shown()["brightness"], 40)
        self.service.switch_room_light(self.wohn, {"on": False})
        self.assertEqual({self.shown(x)["state"] for x in (FLOALT, HUE, "matter-2-1", "matter-3-3")}, {"OFF"})

    def test_one_lamp(self):
        self.assertEqual(self.service.switch_light("matter-2-1", {"on": True})["message"], "„Matter-Lampe 2“ ist an.")
        self.assertEqual(self.service.set_light("matter-2-1", {"brightness": 1})["message"], "„Matter-Lampe 2“: 1 %.")
        self.assertEqual(self.program.commands()[-1]["payload"]["level"], 3)   # darker it cannot be
        self.service.set_light("matter-2-1", {"white": "neutral"})
        until(lambda: self.program.commands()[-1]["command_name"] == "MoveToColorTemperature")
        self.assertTrue(self.shown()["kelvin"])
        self.service.set_light("matter-2-1", {"hue": "blau"})
        until(lambda: self.shown()["kelvin"] is None)   # a colour: no white any more
        self.refused("Diese Lampe hat nur eine Lichtfarbe.", 400, self.service.set_light, "matter-3-3", {"white": "warm"})
        self.refused("Diese Matter-Lampe ist nicht (mehr) in der App.", 404, self.service.switch_light, "matter-9-1",
                     {"on": True})

    def test_without_power(self):
        self.place("matter-2-1")
        self.program.power(2, False)
        said = self.refused("„Matter-Lampe 2“ hat nicht geantwortet. Ist der Lichtschalter an der Wand an?", 504,
                            self.service.switch_light, "matter-2-1", {"on": True})
        self.assertFalse(getattr(said, "fix", None))   # restarting Zigbee is no help here
        self.assertTrue(self.shown()["lost"])
        result = self.service.switch_room_light(self.wohn, {"on": True})
        self.assertEqual((result["warning"], "fix" in result), (True, False))
        self.assertIn("aber „Matter-Lampe 2“ hat nicht geantwortet", result["message"])
        self.program.power(2, True)
        until(lambda: not self.shown()["lost"])

    def test_power_comes_back_while_a_command_is_open(self):
        """The command did not arrive – but the lamp is there again, and stays so."""
        self.place("matter-2-1")
        self.program.silence = 5
        self.program.power(2, False)
        threading.Timer(0.2, self.program.power, (2, True)).start()
        start = time.monotonic()
        self.refused("„Matter-Lampe 2“ hat nicht geantwortet. Ist der Lichtschalter an der Wand an?", 504,
                     self.service.switch_light, "matter-2-1", {"on": True})
        self.assertLess(time.monotonic() - start, 3)
        self.assertFalse(self.shown()["lost"])
        self.assertEqual(self.service.switch_light("matter-2-1", {"on": True})["message"], "„Matter-Lampe 2“ ist an.")

    def test_one_of_the_two_programs_does_not_run(self):
        self.place("matter-2-1")
        self.off()
        self.assertTrue(self.shown()["lost"])
        self.assertEqual(self.service.switch_room_light(self.wohn, {"on": True}),
                         {"message": "Das Licht ist an – aber „Matter-Lampe 2“ hat nicht geantwortet. Das Matter-Programm "
                                     "läuft nicht.", "warning": True})
        self.refused("Das Matter-Programm läuft nicht.", 503, self.service.switch_light, "matter-2-1", {"on": True})
        self.program.start()
        until(lambda: self.matter.problem() is None)
        self.z2m.stop()
        until(lambda: self.net.problem())
        result = self.service.switch_room_light(self.wohn, {"on": False})
        self.assertIn("aber „Lampe 00F1“ und „Lampe 00F3“ haben nicht geantwortet", result["message"])
        self.assertNotIn("fix", result)   # Zigbee2MQTT does not run at all: that is what the message says
        self.assertEqual(self.shown()["state"], "OFF")

    def test_a_command_that_refused(self):
        def refuse(node, args):
            raise _Failure({"error_code": 7, "details": "Unsupported"})
        self.program._device_command = refuse
        with self.assertLogs("heizapp", "WARNING"), self.assertRaises(ActionError):
            self.service.switch_light("matter-2-1", {"on": True})
        self.assertFalse(self.shown()["lost"])   # it answered

    def test_switched_the_other_way_meanwhile(self):
        """The app switches the light on and waits for a lamp without power until its time is over. Meanwhile someone
        switches the other lamps off again with a switch: they are there, they must not count as unreachable."""
        self.place("matter-2-1", "matter-3-3")
        self.z2m.asleep.add(FLOALT)
        others = (HUE, "matter-2-1", "matter-3-3")
        first = threading.Thread(target=self.service.switch_room_light, args=(self.wohn, {"on": True}))
        first.start()
        until(lambda: {self.shown(x)["state"] for x in others} == {"ON"})
        self.z2m.report(HUE, state="OFF")
        self.program.report(2, "1/6/0", False)
        self.program.report(3, "3/6/0", False)
        first.join(10)
        self.assertEqual({x: (self.shown(x)["state"], self.shown(x)["lost"]) for x in others},
                         dict.fromkeys(others, ("OFF", False)))
        self.assertTrue(self.shown(FLOALT)["lost"])

    def test_removed(self):
        self.place("matter-3-3", "matter-3-4")
        self.service.rename_light("matter-3-3", {"name": "Leselicht"})
        self.service.set_light_level("matter-3-4", {"level": 30})
        self.service.forget_matter(self.matter.remove(3)["ids"], {})
        self.assertNotIn("matter-3", json.dumps(self.service.store.snapshot()))

    # ------------------------------------------------------------------ switches
    def test_they_go_along_with_a_coupled_switch(self):
        """A Matter lamp cannot be in the switch's Zigbee group: the switch switches the Zigbee lamps itself, the app the
        Matter lamps."""
        self.place("matter-2-1", "matter-3-3")
        self.couple(RODRET, self.wohn)
        shown = self.buttons()[RODRET]
        self.assertEqual((shown["along"], shown["missing"]), (["Matter-Lampe 2", "Bett links"], []))
        self.assertEqual(sorted(self.z2m.groups[f"schalter-{RODRET}"]["members"]), [FLOALT, HUE])
        self.told()
        self.z2m.commands.clear()
        self.press(RODRET, "on")
        until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1", "matter-3-3")) == {"ON"})
        self.assertEqual(self.app_sets(FLOALT, HUE), [])   # those the switch did itself
        self.assertEqual(sorted(self.told()), [(2, 1, "On"), (3, 3, "On")])
        self.assertEqual(self.lamps()["matter-3-4"], "OFF")   # not in this room
        self.press(RODRET, "up")
        self.assertEqual(sorted(self.told()), [(2, 1, "MoveToLevelWithOnOff"), (3, 3, "MoveToLevelWithOnOff")])
        self.assertGreater(self.shown()["brightness"], 50)
        self.press(RODRET, "down")
        self.press(RODRET, "off")
        until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1", "matter-3-3")) == {"OFF"})
        self.assertEqual(self.app_sets(FLOALT, HUE), [])

    def test_one_that_cannot_be_reached_does_not_hold_up_the_others(self):
        self.place("matter-2-1", "matter-3-3")
        self.couple(RODRET, self.wohn)
        self.program.power(2, False)
        self.matter.answers("matter-2-1", 1)
        self.told()
        self.press(RODRET, "on")
        self.assertEqual(self.told(), [(3, 3, "On")])

    def test_a_switch_that_sends_on_and_off_by_turns(self):
        """The Hue Smart Button said „on“, but the light was on already: the app makes that good for all the lamps."""
        self.place("matter-2-1")
        self.couple(SMART, self.wohn)
        self.press(SMART)
        until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1")) == {"ON"})
        self.press(SMART)
        until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1")) == {"OFF"})
        self.service.switch_room_light(self.wohn, {"on": True})   # by the app: the switch would say „on“ next
        time.sleep(0.1)
        self.press(SMART)
        until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1")) == {"OFF"})

    def test_a_switch_with_one_button_for_both(self):
        """The Hue dimmer's upper button: on and off by turns, and it counts by itself."""
        self.place("matter-2-1")
        self.couple(DIMMER, self.wohn)
        for state in ("ON", "OFF", "ON"):
            self.press(DIMMER, "on")
            until(lambda: set(self.lamps()[x] for x in (FLOALT, HUE, "matter-2-1")) == {state})

    def test_a_room_with_matter_lamps_only(self):
        """The switch has no Zigbee lamp to switch itself: the app does it all."""
        room = self.service.create_room({"name": "Schlafen"})["id"]
        self.place("matter-3-3", "matter-3-4", room=room)
        self.z2m.awake[RODRET] = time.monotonic() + 5
        self.service.set_button_room(RODRET, {"room": room})
        self.settle()
        self.told()
        self.press(RODRET, "on")
        until(lambda: (self.lamps()["matter-3-3"], self.lamps()["matter-3-4"]) == ("ON", "ON"))
        self.assertEqual(sorted(self.told()), [(3, 3, "On"), (3, 4, "On")])
        self.press(RODRET, "off")
        until(lambda: (self.lamps()["matter-3-3"], self.lamps()["matter-3-4"]) == ("OFF", "OFF"))


class MotionTest(WithMatter, test_motion.Base):
    """„Licht bei Bewegung“ takes Matter lamps along (the sensors are Zigbee)."""

    def devices(self):
        return [lamp()]

    def test_on_with_motion_and_off_again(self):
        self.service.set_light_room("matter-2-1", {"room": self.flur})
        self.on(minutes=1)
        self.move(test_motion.SML)
        self.assertEqual({k: v for k, v in self.lamps().items() if k != test_motion.HUE},
                         {test_motion.FLOALT: "ON", test_motion.INNR: "ON", "matter-2-1": "ON"})
        self.move(test_motion.SML, False)
        self.tick(later=70)
        self.assertEqual(set(self.lamps().values()), {"OFF"})


class ServerTest(WithMatter, test_button.Base):
    """Over the web page."""

    def devices(self):
        return [lamp(), plug(watts=5)]

    def setUp(self):
        super().setUp()
        (self.tmp / "zigbee-status.json").unlink(missing_ok=True)
        self.zigbee = Zigbee(self.tmp, matter=self.matter)
        self.zigbee.net.stop()
        self.zigbee.net = self.net
        self.server = make_server(self.service, "127.0.0.1", 0, zigbee=self.zigbee)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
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

    def test_lamps_and_plugs(self):
        self.assertIs(self.call("GET", "/api/state")["app"]["matter"], True)
        self.call("PUT", "/api/lights/matter-2-1/room", {"room": self.flur})
        self.call("PUT", "/api/lights/matter-2-1/name", {"name": "Garderobe"})
        self.call("PUT", "/api/lights/matter-2-1/level", {"level": 60})
        self.call("PUT", "/api/plugs/matter-3-1/name", {"name": "Radio"})
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        self.call("POST", "/api/lights/matter-2-1/switch", {"on": True})   # the start page needs no PIN
        self.call("POST", "/api/lights/matter-2-1/set", {"brightness": 30})
        self.call("PUT", "/api/lights/matter-2-1/name", {"name": "X"}, expect=403)
        self.call("POST", "/api/plugs/matter-3-1/switch", {"on": True}, expect=403)
        state = self.call("GET", "/api/state")
        light = next(x for x in state["lights"] if x["id"] == "matter-2-1")
        self.assertEqual((light["name"], light["room"], light["state"], light["brightness"]), ("Garderobe", self.flur, "ON", 30))
        self.assertEqual([p["name"] for p in state["plugs"] if p["kind"] == "matter"], ["Radio"])
        self.call("POST", "/api/lights/matter-2/switch", {"on": True}, expect=404)

    def test_pairing_and_removing(self):
        self.program.ready[CODE] = plug("Eve", "Eve Energy")
        with self.assertLogs("heizapp", "DEBUG") as said:
            answer = self.call("POST", "/api/matter/pair", {"code": "3497-011-2332"})
            done = until(lambda: (p := self.call("GET", "/api/zigbee")["matter"]["pairing"])["state"] != "running" and p)
        self.assertEqual((done["id"], done["state"], done["node"]), (answer["pairing"], "done", 4))
        self.assertNotIn(CODE, "\n".join(said.output))
        self.assertNotIn("3497-011", "\n".join(said.output))
        self.assertIn("Das sind 3 Ziffern", self.call("POST", "/api/matter/pair", {"code": "123"}, expect=400)["error"])
        self.call("PUT", "/api/plugs/matter-4-1/name", {"name": "Baum"})
        result = self.call("POST", "/api/matter/devices/4/remove")
        self.assertEqual(result["message"], "Das Gerät ist entfernt.")
        self.assertEqual([n["node"] for n in result["zigbee"]["matter"]["nodes"]], [2, 3])
        self.assertEqual(self.service.store.data.get("plug_names"), {})
        self.call("POST", "/api/matter/devices/4/remove", expect=404)
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        for path, body in (("pair", {"code": CODE}), ("devices/2/remove", {}), ("setup", {}), ("service", {"on": False}),
                           ("remove", {})):
            self.call("POST", f"/api/matter/{path}", body, expect=403)
        self.assertEqual(list(self.program.nodes), [2, 3])

    def test_not_while_a_device_is_being_paired(self):
        self.program.takes = 0.4
        self.call("POST", "/api/matter/pair", {"code": CODE})
        for path, body in (("setup", {}), ("service", {"on": False}), ("remove", {})):
            self.assertEqual(self.call("POST", f"/api/matter/{path}", body, expect=409)["error"],
                             "Gerade wird ein Matter-Gerät angelernt. Bitte warten, bis das fertig ist.")
        self.call("POST", "/api/matter/service", {"on": "ja"}, expect=400)
        until(lambda: self.matter.busy() is None)

    def test_without_the_program_on_this_pi(self):
        """An older installation: HoLiTherm runs, but its service does not say where the Matter program is."""
        self.zigbee.matter = MatterNet(None)
        self.assertIs(self.call("GET", "/api/state")["app"]["matter"], False)
        self.assertEqual(self.call("POST", "/api/matter/pair", {"code": CODE}, expect=409)["error"],
                         "Matter gibt es nur auf dem Raspberry Pi.")


if __name__ == "__main__":
    unittest.main()
