"""Tests for the mailbox (0.5.43): a contact over Zigbee (Shelly BLU Door/Window Outdoor ZB, SONOFF SNZB-04P …) at its flap.
When the flap goes up, „Post ist da“ stands on the start page until someone taps „Geleert“. What Zigbee2MQTT only repeats –
with a report of the battery, after its own start, after one of the app – is no post; and a „zu“ that got lost on its way out
of a metal box does not hide the next letter.

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py, the messages after the converter of the Shelly (shelly.ts, read on
29.12.2026) – nothing real is reached. How often a real one speaks, and whether it is heard out of a metal box, is to be
checked on the device.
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_mqtt import (FakeBroker, FakeZ2M, climate, climate_state, contact, contact_state, detector, light,  # noqa: E402
                       light_state)
from heizapp import funknetz, netzbild  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import CONTACT_SILENT, ActionError, Service  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from heizapp.zigbee_net import CONTACT_QUIET, ZigbeeNet, _definition  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
BOX, BOX2, WARM = "0x8c65a3fffe1d0d01", "0x8c65a3fffe1d0d02", "0x8c65a3fffe1d0d03"
LAMP, EYE, FEELER = "0x8c65a3fffe1d00f1", "0x8c65a3fffe1d0a01", "0x8c65a3fffe1d0c01"
HOUR = 3600


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    """A Shelly contact at the mailbox, its flap shut; beside it a lamp, a motion sensor and a room sensor."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=0.2, interview=0.2)
        self.z2m.delay = 0.01
        self.z2m.states[LAMP] = light_state(on=False)
        self.z2m.states[FEELER] = climate_state()
        self.z2m.states[BOX] = contact_state()
        self.z2m.start([contact(BOX), light(LAMP, "floalt"), detector(EYE, "hue"), climate(FEELER, "snzb02p")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = self.connect()
        self.conf = self.tmp / "heizungen.conf"
        self.conf.write_text("")
        self.service = self.make_service()

    def connect(self) -> ZigbeeNet:
        net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(net.stop)
        net.start()
        until(lambda: net.problem() is None and all((net.thermostat(i) or {}).get("values") for i in (BOX, LAMP, EYE, FEELER)))
        return net

    def make_service(self, net=None) -> Service:
        service = Service(str(self.conf), str(self.tmp / "data.json"), poll_interval=3600)
        service.attach_zigbee(net or self.net)
        return service

    def settle(self):
        """The mailbox's thread has done everything sent so far."""
        self.service._flaps.submit(None, lambda: None).result(timeout=10)

    def heard(self, box, do):
        """Do something at the mailbox – and the app has heard it and done what it means."""
        before = (self.net.contact(box) or {}).get("seq") or 0
        do()
        until(lambda: ((self.net.contact(box) or {}).get("seq") or 0) > before)
        time.sleep(0.02)
        self.settle()

    def flap(self, opened, box=BOX):
        self.heard(box, lambda: self.z2m.flap(box, opened))

    def post(self, box=BOX):
        """The postman: the flap goes up and falls shut again."""
        self.flap(True, box)
        self.flap(False, box)

    def quiet(self, seconds, box=BOX):
        """As if the contact had said nothing for so long."""
        with self.net._lock:
            self.net._states[box]["heard"] -= seconds

    def notices(self) -> list:
        return self.service.state()["notices"]

    def texts(self) -> list:
        return [n["text"] for n in self.notices()]

    def box(self, box=BOX) -> dict:
        return next(x for x in self.service.state()["contacts"] if x["id"] == box)

    def emptied(self, box=BOX):
        self.service.notice_ok("post-" + box)


class RecognitionTest(Base):
    def test_the_mailbox_beside_the_others(self):
        state = self.service.state()
        self.assertEqual([x["id"] for x in state["contacts"]], [BOX])
        self.assertEqual(([x["id"] for x in state["detectors"]], [x["id"] for x in state["sensors"]]), ([EYE], [FEELER]))
        box = state["contacts"][0]
        self.assertEqual({k: box[k] for k in ("name", "model", "open", "moved", "mail", "battery", "battery_low", "silent")},
                         {"name": "Briefkasten 0D01", "model": "Shelly SBDW-302C", "open": False, "moved": None,
                          "mail": None, "battery": 100, "battery_low": False, "silent": False})
        self.assertEqual(state["notices"], [])
        self.assertIn("1 Raumfühler und 1 Briefkasten", self.net.summary())

    def test_what_counts_as_one(self):
        def kind(*exposes):
            device = {"model": None, "vendor": None}
            _definition({"definition": {"model": "X", "vendor": "Y", "exposes": list(exposes)}}, device)
            return [k for k in ("thermostat", "light", "plug", "button", "detector", "contact", "climate") if device[k]]
        flap = {"type": "binary", "property": "contact", "access": 1}
        action = {"type": "enum", "property": "action", "access": 1, "values": ["single"]}
        warm = {"type": "numeric", "property": "temperature", "access": 1}
        moves = {"type": "binary", "property": "occupancy", "access": 1}
        self.assertEqual(kind(flap), ["contact"])
        self.assertEqual(kind(flap, warm, action), ["contact"])    # what it says besides changes nothing
        self.assertEqual(kind(flap, moves), ["detector"])          # a motion sensor with a contact stays one
        for drive in ("lock", "cover", "switch", "fan"):           # a door lock, a garage door: they move something
            self.assertEqual(kind(flap, {"type": drive, "features": [{"type": "binary", "property": "state"}]}), [], drive)
        self.assertEqual(kind({**flap, "type": "enum"}), [])
        self.assertEqual(kind({"type": "binary", "property": "water_leak", "access": 1}), [])

    def test_one_that_was_a_room_sensor_until_now(self):
        """A contact that measures the temperature, too: until 0.5.42 the app had it as a room sensor."""
        with self.service.store.edit() as d:
            d["sensors"][WARM] = {"name": "Keller", "room": None, "zigbee": True, "model": "Develco WISZB-120"}
        self.z2m.states[WARM] = contact_state(kind="warm")
        self.z2m.start([*self.z2m.devices, contact(WARM, "warm")])
        until(lambda: self.net.contact(WARM))
        state = self.service.state()
        self.assertEqual([x["id"] for x in state["sensors"]], [FEELER])
        self.assertEqual([x["id"] for x in state["contacts"]], [BOX, WARM])
        self.assertNotIn(WARM, self.service.store.data["sensors"])

    def test_paired_in_the_app(self):
        self.z2m.join_kind, self.z2m.contact_kind = "contact", "snzb04p"
        self.net.search(True)
        new = until(lambda: next((x for x in self.service.state()["contacts"] if x["id"] not in (BOX,)), None))
        until(lambda: self.box(new["id"])["open"] is False)
        self.assertEqual((new["model"], self.texts()), ("SONOFF SNZB-04P", []))
        self.assertEqual(self.net._name(new["id"], "contact"), new["name"])
        self.post(new["id"])
        self.assertEqual(len(self.texts()), 1)


class PostTest(Base):
    def test_the_flap_goes_up(self):
        began = datetime.now(self.service.tz)
        self.flap(True)
        notice = self.notices()[0]
        self.assertEqual((notice["id"], notice["contact"], notice["ok"]), ("post-" + BOX, BOX, "Geleert"))
        self.assertIn(notice["text"], [f"Post ist da – seit {began + timedelta(seconds=s):%H:%M}." for s in (0, 5)])
        self.assertLess(abs((datetime.fromisoformat(notice["at"]) - began).total_seconds()), 5)
        box = self.box()
        self.assertTrue(box["open"] and box["moved"] and box["mail"])
        self.flap(False)
        self.assertEqual([n["id"] for n in self.notices()], ["post-" + BOX])   # it stays when the flap falls shut
        self.assertFalse(self.box()["open"])

    def test_emptied(self):
        self.post()
        self.emptied()
        self.assertEqual((self.texts(), self.box()["mail"]), ([], None))
        with self.assertRaises(ActionError) as caught:
            self.emptied()   # someone else was faster
        self.assertEqual(caught.exception.status, 404)
        self.post()
        self.assertEqual(len(self.texts()), 1)

    def test_the_newest_message_first(self):
        """The start picture shows one message at a time: a dryer that was done hours ago must not hide the letter."""
        self.post()
        last = self.service.store.data["mail"][BOX]["last"]
        with self.service.store.edit() as d:   # it is the second one of the day
            d["mail"][BOX]["at"] = last - 7200
        plugs, boxes = [{"id": "p", "appliance": "trockner"}], self.service.state()["contacts"]
        for done, order in ((last - 3600, ["post-" + BOX, "fertig"]), (last + 5, ["fertig", "post-" + BOX])):
            ready = {"id": "fertig", "plug": "p", "art": "trockner", "at": done, "start": done - 5400}
            with mock.patch.object(self.service.cycles, "notices", return_value=[ready]):
                views = self.service._notice_views(self.service.store.data, plugs, contacts=boxes)
            self.assertEqual([n["id"] for n in views], order)

    def test_emptied_while_the_flap_is_still_up(self):
        self.flap(True)
        self.emptied()
        self.flap(False)
        self.assertEqual(self.texts(), [])

    def test_a_second_letter(self):
        """The time of the last one only stands there if it came clearly later."""
        self.post()
        first = self.service.store.data["mail"][BOX]["at"]
        for later, words in ((5, ""), (45, ", zuletzt {:%H:%M}")):
            with self.service.store.edit() as d:   # the first one came so many minutes earlier
                d["mail"][BOX].update(at=first - later * 60, last=first - later * 60)
            self.post()
            mail = self.service.store.data["mail"][BOX]
            self.assertGreaterEqual(mail["last"], first)
            text = self.texts()[0]
            if words:
                self.assertTrue(text.endswith(words.format(datetime.fromtimestamp(mail["last"], self.service.tz)) + "."), text)
            else:
                self.assertNotIn("zuletzt", text)

    def test_letter_after_letter_does_not_write_each_time(self):
        self.post()
        with mock.patch.object(self.service.store, "_save") as save:
            for _ in range(3):
                self.post()
            self.assertEqual(save.call_count, 0)
        with self.service.store.edit() as d:
            d["mail"][BOX]["last"] -= 61
        with mock.patch.object(self.service.store, "_save") as save:
            self.post()
            self.assertEqual(save.call_count, 1)

    def test_since_yesterday(self):
        self.post()
        with self.service.store.edit() as d:
            d["mail"][BOX]["at"] -= 86400
            d["mail"][BOX]["last"] = d["mail"][BOX]["at"]
        at = datetime.fromtimestamp(self.service.store.data["mail"][BOX]["at"], self.service.tz)
        self.assertEqual(self.texts(), [f"Post ist da – seit gestern {at:%H:%M}."])

    def test_two_mailboxes(self):
        self.z2m.states[BOX2] = contact_state()
        self.z2m.start([*self.z2m.devices, contact(BOX2)])
        until(lambda: (self.net.contact(BOX2) or {}).get("open") is False)
        self.service.rename_contact(BOX2, {"name": "Hinterhaus"})
        self.post(BOX2)
        self.assertRegex(self.texts()[0], r"^Post ist da \(Hinterhaus\) – seit \d\d:\d\d\.$")
        self.post()
        self.assertEqual({n["contact"] for n in self.notices()}, {BOX, BOX2})
        self.assertIn("und 2 Briefkästen", self.net.summary())
        self.emptied(BOX2)
        self.assertEqual([n["contact"] for n in self.notices()], [BOX])

    def test_the_protocol(self):
        with self.assertLogs("heizapp", "INFO") as logs:
            self.post()
            self.emptied()
        self.assertEqual([r.getMessage() for r in logs.records if "Briefkasten" in r.getMessage()],
                         ["Briefkasten 0D01: Klappe auf", "Briefkasten 0D01: Post ist da", "Briefkasten 0D01: Klappe zu",
                          "Briefkasten 0D01: geleert"])


class OldNewsTest(Base):
    """What is no post: Zigbee2MQTT repeats the last word again and again."""

    def test_a_report_of_the_battery(self):
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=95))
        self.flap(True)
        self.emptied()
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=94))   # the flap is still up, says the last word
        self.quiet(CONTACT_QUIET - 60)
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=93))
        self.assertEqual(self.texts(), [])

    def test_a_shut_flap_stays_shut_since_then(self):
        self.post()
        with self.net._lock:   # an hour ago
            self.net._contact[BOX]["at"] -= HOUR
        moved = self.box()["moved"]
        for battery in 92, 91:
            self.quiet(20 * HOUR)
            self.heard(BOX, lambda level=battery: self.z2m.report(BOX, battery=level))
            self.assertEqual((self.box()["open"], self.box()["moved"]), (False, moved))

    def test_only_a_contact_counts(self):
        """A door lock says „contact“ too, among other things: nobody has to hear of that."""
        with mock.patch.object(self.net, "on_contact") as told:
            for closed in True, False, True:
                self.net._take_values(LAMP, {"state": "ON", "contact": closed})
            told.assert_not_called()
            self.net._take_values(BOX, {"contact": False, "battery": 100})
            told.assert_called_once()

    def test_open_when_it_is_paired(self):
        """The first word of all: the contact lies on the table, its magnet beside it or not."""
        self.z2m.states[BOX2] = contact_state(opened=True)
        self.z2m.start([*self.z2m.devices, contact(BOX2)])
        until(lambda: (self.net.contact(BOX2) or {}).get("open") is True)
        self.settle()
        self.assertEqual((self.texts(), self.box(BOX2)["moved"]), ([], None))
        self.flap(False, BOX2)
        self.assertEqual(self.texts(), [])
        self.flap(True, BOX2)
        self.assertEqual(len(self.texts()), 1)

    def test_a_restart_of_the_app(self):
        for opened in (False, True):
            self.post()
            if opened:
                self.flap(True)
            self.net.stop()
            self.net = self.connect()
            self.service = self.make_service()
            self.settle()
            self.assertEqual(len(self.texts()), 1)   # it still knows of the post …
            self.assertIs(self.box()["open"], opened)
            self.emptied()
            self.heard(BOX, lambda: self.z2m.report(BOX, battery=90))   # … and makes no new one of what was there
            self.assertEqual(self.texts(), [])
            self.flap(False)
        self.post()
        self.assertEqual(len(self.texts()), 1)

    def test_a_restart_of_zigbee2mqtt(self):
        self.post()
        self.emptied()
        self.z2m.stop()
        until(lambda: self.net.problem())
        self.z2m.states[BOX].update(contact=False, handle_position="open", last_seen=(   # what it had kept: an old word
            datetime.now().astimezone() - timedelta(minutes=5)).isoformat(timespec="seconds"))
        self.heard(BOX, self.z2m.start)
        self.assertEqual((self.texts(), self.box()["open"]), ([], False))
        self.post()
        self.assertEqual(len(self.texts()), 1)

    def test_while_the_app_was_not_connected(self):
        """The connection to Mosquitto was gone for a moment, the flap went up meanwhile: Mosquitto kept that word."""
        def kept(minutes):
            said = (datetime.now().astimezone() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
            self.net._take_values(BOX, {**self.z2m.states[BOX], "contact": False, "last_seen": said}, retained=True)
            self.settle()
        self.quiet(60 * 60)
        kept(70)   # older than what the app has heard already
        self.assertEqual((self.texts(), self.box()["open"]), ([], False))
        kept(10)
        self.assertEqual((len(self.texts()), self.box()["open"]), (1, True))
        for key in "at", "last":
            self.assertAlmostEqual(self.service.store.data["mail"][BOX][key], time.time() - 600, delta=5)
        moved = datetime.fromisoformat(self.box()["moved"]).timestamp()
        self.assertAlmostEqual(moved, time.time() - 600, delta=5)

    def test_without_the_time_it_was_said(self):
        """A Zigbee2MQTT set up by hand may say no last_seen: a kept message then only counts if nothing else is known."""
        message = {"contact": False, "battery": 100}
        self.net._take_values(BOX, message, retained=True)
        self.assertEqual((self.texts(), self.box()["open"]), ([], False))
        self.net._take_values(BOX, message)
        self.settle()
        self.assertEqual(len(self.texts()), 1)
        self.emptied()
        self.net._contact.clear()   # the app starts anew: the kept word says how it is …
        self.net._take_values(BOX, {"contact": True, "battery": 100}, retained=True)
        self.assertIs(self.box()["open"], False)
        self.quiet(5)
        self.flap(True)             # … so the first letter after that is noticed
        self.assertEqual(len(self.texts()), 1)


class LostWordTest(Base):
    """A metal box may swallow the „zu“: the flap shuts, the radio with it."""

    def test_the_next_letter_counts(self):
        self.flap(True)     # its „zu“ never comes
        self.emptied()
        self.quiet(CONTACT_QUIET + 60)
        with self.assertLogs("heizapp", "INFO") as logs:
            self.flap(True)
        self.assertEqual(len(self.texts()), 1)
        self.assertIn("Briefkasten 0D01: Klappe noch einmal auf – ihr „zu“ davor kam nicht an",
                      [r.getMessage() for r in logs.records])

    def test_it_says_nothing_new_of_post_that_is_there(self):
        self.flap(True)
        before = dict(self.service.store.data["mail"][BOX])
        self.quiet(20 * HOUR)
        with self.service.store.edit() as d:
            for key in before:
                d["mail"][BOX][key] -= 20 * HOUR
        self.flap(True)     # another letter – or only its battery
        self.assertEqual(self.service.store.data["mail"][BOX], {k: v - 20 * HOUR for k, v in before.items()})
        self.assertNotIn("zuletzt", self.texts()[0])

    def test_after_the_zu_everything_is_as_always(self):
        self.flap(True)
        self.quiet(20 * HOUR)
        self.flap(False)
        self.emptied()
        self.quiet(20 * HOUR)
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=80))
        self.assertEqual(self.texts(), [])


class NameTest(Base):
    def test_rename(self):
        self.assertEqual(self.service.rename_contact(BOX, {"name": " Haus  vorne "})["message"],
                         "Der Briefkasten heißt jetzt „Haus vorne“.")
        self.assertEqual((self.box()["name"], self.net.name_of(BOX, "contact")), ("Haus vorne", "Haus vorne"))
        self.service.rename_contact(BOX, {"name": ""})
        self.assertEqual((self.box()["name"], funknetz.default_name(BOX, "contact")), ("Briefkasten 0D01",) * 2)
        with self.assertRaises(ValueError):
            self.service.rename_contact(BOX, {"name": 5})
        for other in (EYE, BOX2):
            with self.assertRaises(ActionError) as caught:
                self.service.rename_contact(other, {"name": "x"})
            self.assertEqual(caught.exception.status, 404)

    def test_a_removed_one_is_forgotten(self):
        self.service.rename_contact(BOX, {"name": "Haus vorne"})
        self.post()
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=9))
        self.service.notice_ok("batterie-" + BOX)
        self.assertEqual(self.service.store.data["contact_battery_ok"], {BOX: True})
        self.service.forget_thermostat(BOX)
        for key in ("contact_names", "contact_battery_ok", "mail"):
            self.assertNotIn(BOX, self.service.store.data[key], key)

    def test_a_word_after_the_removal(self):
        self.net.remove(BOX)
        self.service._on_contact(BOX, True, time.time(), True)
        self.settle()
        self.assertFalse(self.service.store.data.get("mail"))


class BatteryTest(Base):
    def tend(self):
        self.service._coupler.submit(self.service._tend_buttons).result(timeout=40)

    def test_nearly_empty(self):
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=16))
        self.assertEqual(self.texts(), [])
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=15))
        self.assertEqual(self.texts(), ["Die Batterie im Sensor „Briefkasten 0D01“ ist fast leer (15 %) – bitte bald wechseln."])
        self.service.notice_ok("batterie-" + BOX)
        self.tend()
        self.assertEqual(self.texts(), [])
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=100))   # a new battery: next time it is said again
        self.tend()
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=9))
        self.assertEqual(len(self.texts()), 1)

    def test_one_that_says_no_per_cent(self):
        with self.net._lock:
            del self.net._states[BOX]["values"]["battery"]
        with self.z2m.lock:
            del self.z2m.states[BOX]["battery"]
        self.heard(BOX, lambda: self.z2m.report(BOX, battery_low=True))
        self.assertEqual(self.texts(), ["Die Batterie im Sensor „Briefkasten 0D01“ ist fast leer – bitte bald wechseln."])
        self.service.notice_ok("batterie-" + BOX)
        self.tend()
        self.assertEqual(self.texts(), [])
        self.heard(BOX, lambda: self.z2m.report(BOX, battery_low=False))
        self.tend()
        self.assertEqual(self.service.store.data["contact_battery_ok"], {})

    def test_per_cent_count_more_than_the_word(self):
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=80, battery_low=True))
        self.assertEqual(self.texts(), [])

    def test_a_word_that_is_none(self):
        self.net._take_values(BOX, {"contact": True, "battery": 100, "battery_low": "low"})
        self.assertIsNone(self.box()["battery_low"])

    def test_the_post_comes_first(self):
        self.heard(BOX, lambda: self.z2m.report(BOX, battery=5))
        self.post()
        self.assertEqual([n["id"] for n in self.notices()], ["post-" + BOX, "batterie-" + BOX])


class SilentTest(Base):
    def test_more_than_a_day(self):
        self.assertGreater(CONTACT_SILENT, 18 * HOUR)   # so rarely the Shelly reports when nothing happens
        self.assertLess(CONTACT_SILENT, 48 * HOUR)
        self.quiet(CONTACT_SILENT - 60)
        self.assertFalse(self.box()["silent"])
        self.quiet(120)
        self.assertTrue(self.box()["silent"])
        picture = netzbild.view(self.service.state(), {}, {"net": self.net.view()}, {}, None, None)
        node = next(n for n in picture["unknown"] + picture["zigbee"] if n["id"] == BOX)
        self.assertEqual((node["kind"], node["name"], node["room"], bool(node["gone"])),
                         ("contact", "Briefkasten 0D01", None, True))

    def test_nothing_heard_yet(self):
        with self.net._lock:
            self.net._states.pop(BOX)
            self.net._contact.pop(BOX)
        box = self.box()
        self.assertEqual((box["silent"], box["heard"], box["open"], box["battery"]), (False, None, None, None))

    def test_not_watched_after_a_restart_of_zigbee(self):
        """It says nothing for hours: no reason to call it lost after an hour."""
        self.assertNotIn(BOX, self.service._battery_devices())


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

    def test_geleert_needs_no_pin_the_name_does(self):
        self.call("PUT", f"/api/contacts/{BOX}/name", {"name": "Haus vorne"})
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        self.call("PUT", f"/api/contacts/{BOX}/name", {"name": "Haus hinten"}, expect=403)
        self.assertEqual(self.call("GET", "/api/state")["contacts"][0]["name"], "Haus vorne")
        self.post()
        self.assertEqual(self.call("GET", "/api/state")["notices"][0]["ok"], "Geleert")
        self.call("POST", f"/api/notices/post-{BOX}/ok")
        self.assertEqual(self.call("GET", "/api/state")["notices"], [])
        self.call("POST", f"/api/notices/post-{BOX}/ok", expect=404)

    def test_remove(self):
        self.assertEqual(self.call("POST", f"/api/zigbee/devices/{BOX}/remove")["message"], "Der Briefkasten ist gelöscht.")
        until(lambda: not self.call("GET", "/api/state")["contacts"])


if __name__ == "__main__":
    unittest.main()
