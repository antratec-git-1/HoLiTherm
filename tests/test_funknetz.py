"""Tests for „Funknetz prüfen“ and „Anlernen über …“ (0.5.17): which device talks over which station, what the app advises,
that the last check stays over a restart of the app (0.5.28), and that a device Zigbee2MQTT knows already works again after
it was paired anew over another station.

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py, which builds its map and its answers as Zigbee2MQTT 2.14.3
does (read in its source on 22.12.2026) – no real network is reached. How well a station hears a device is made up; the
kinds of values (255 and 0 for „not said“) are those real networks show in Zigbee2MQTT's bug reports.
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

from fake_mqtt import FakeBroker, FakeZ2M, button, climate, detector, light, plug, thermostat  # noqa: E402
from heizapp import funknetz  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
STICK = FakeZ2M.STICK
TRV, FEELER, EYE = "0x8c65a3fffe1d0e01", "0x8c65a3fffe1d0c01", "0x8c65a3fffe1d0a01"   # battery devices …
RODRET = "0x8c65a3fffe1d00b1"
PLUG, LAMP, LAMP2 = "0x8c65a3fffe1d0d01", "0x8c65a3fffe1d00f1", "0x8c65a3fffe1d00f2"   # … and stations


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


def raw(kinds: dict, links: list, silent=()) -> dict:
    """Zigbee2MQTT's raw map: kinds {address: type}, links [(station, whom it hears, relationship, lqi)]."""
    return {"nodes": [{"ieeeAddr": i, "friendlyName": i, "type": k, "networkAddress": n, "definition": {"model": "x"},
                       **({} if k == "EndDevice" else {"failed": ["lqi"] if i in silent else []})}
                      for n, (i, k) in enumerate(kinds.items())],
            "links": [{"source": {"ieeeAddr": heard, "networkAddress": 1}, "target": {"ieeeAddr": by, "networkAddress": 2},
                       "relationship": relation, "lqi": lqi, "depth": 1, "deviceType": 2, "linkquality": lqi, "routes": []}
                      for by, heard, relation, lqi in links]}


KINDS = {STICK: "Coordinator", PLUG: "Router", LAMP: "Router", LAMP2: "Router", TRV: "EndDevice", FEELER: "EndDevice",
         EYE: "EndDevice"}
NAMED = {PLUG: {"name": "Flur", "kind": "plug", "signal": 90}, LAMP: {"name": "Lampe Bad", "kind": "light", "signal": 200},
         LAMP2: {"name": "Keller", "kind": "light", "signal": 60}, TRV: {"name": "Bad", "kind": "thermostat", "signal": 92},
         FEELER: {"name": "Fensterbank", "kind": "climate", "signal": 30},
         EYE: {"name": "Melder 0A01", "kind": "detector", "signal": 192}}


def look(links: list, silent=(), named=NAMED, moved=frozenset(), kinds=KINDS) -> dict:
    return funknetz.view(funknetz.read(raw(kinds, links, silent)), named, moved)


class MapTest(unittest.TestCase):
    """heizapp.funknetz alone: from Zigbee2MQTT's map to what the page shows."""

    def stations(self, result):
        return {s["id"]: s for s in result["stations"]}

    def test_from_0_to_10(self):
        """The number on the page: 1 … 3 schwach, 4 … 6 mittel, 7 … 10 gut – 0 only for a station that did not answer."""
        lowest = {number: next(lqi for lqi in range(1, 256) if funknetz.score(lqi) == number) for number in range(1, 11)}
        self.assertEqual(lowest, {1: 1, 2: 14, 3: 27, 4: 40, 5: 60, 6: 80, 7: 100, 8: 133, 9: 167, 10: 200})
        self.assertEqual([funknetz.score(lqi) for lqi in range(1, 256)],
                         sorted(funknetz.score(lqi) for lqi in range(1, 256)))
        words = {number: funknetz.strength(lqi) for number, lqi in lowest.items()}
        self.assertEqual({w: [n for n in words if words[n] == w] for w in ("schwach", "mittel", "gut")},
                         {"schwach": [1, 2, 3], "mittel": [4, 5, 6], "gut": [7, 8, 9, 10]})
        self.assertEqual((funknetz.score(255), funknetz.score(0), funknetz.score(None)), (10, 1, None))

    def test_the_result_in_one_number(self):
        def result(links, **more):
            worst = look(links, **more)["worst"]
            return worst and (worst["score"], worst["text"])
        links = [(STICK, PLUG, 2, 64), (PLUG, STICK, 2, 88), (PLUG, TRV, 1, 221), (PLUG, FEELER, 1, 109), (STICK, EYE, 1, 190),
                 (STICK, LAMP2, 2, 180)]   # like the first real check (22.12.2026), with a lamp without power
        found = look(links, silent={LAMP})
        self.assertEqual(result(links, silent={LAMP}), (5, "„Flur“ zum Pi"))
        self.assertEqual([(s["name"], s["score"], [(d["name"], d["score"]) for d in s["devices"]]) for s in found["stations"]],
                         [("Pi", None, [("Melder 0A01", 9)]), ("Flur", 5, [("Bad", 10), ("Fensterbank", 7)]),
                          ("Keller", 9, [])])
        self.assertEqual([(d["name"], d["score"]) for d in found["silent"]], [("Lampe Bad", 0)])   # no power: not „the weakest“
        self.assertEqual(result([(STICK, PLUG, 2, 120), (PLUG, TRV, 1, 30)]), (3, "„Bad“ zur Steckdose „Flur“"))
        self.assertEqual(result([(STICK, PLUG, 2, 50), (PLUG, TRV, 1, 45), (STICK, EYE, 1, 41)]), (4, "„Flur“ zum Pi"))   # all 4
        self.assertEqual(result([(STICK, EYE, 1, 41), (STICK, PLUG, 2, 250)]), (4, "„Melder 0A01“ zum Pi"))
        far = [(LAMP, STICK, 2, 90), (PLUG, LAMP, 2, 200), (LAMP2, LAMP, 2, 50)]
        self.assertEqual(result(far), (4, "„Keller“ zum Pi (vermutlich über „Lampe Bad“)"))
        self.assertEqual(result(far[:2]), (6, "„Lampe Bad“ zum Pi"))   # not the plug behind it, which is as weak on its way
        self.assertIsNone(result([(PLUG, TRV, 1, 255), (LAMP, FEELER, 1, 0)]))   # nobody said how well

    def test_who_talks_over_which_station(self):
        result = look([(STICK, PLUG, 2, 120), (PLUG, STICK, 2, 96), (STICK, LAMP, 1, 210), (STICK, LAMP2, 3, 60),
                       (STICK, EYE, 1, 146), (PLUG, TRV, 1, 199), (LAMP, FEELER, 1, 66)])
        self.assertEqual([(s["id"], s["name"], s["strength"], s["over"], [d["id"] for d in s["devices"]])
                          for s in result["stations"]],
                         [("pi", "Pi", None, None, [EYE]), (PLUG, "Flur", "mittel", None, [TRV]),
                          (LAMP, "Lampe Bad", "gut", None, [FEELER]), (LAMP2, "Keller", "mittel", None, [])])
        self.assertEqual([(d["name"], d["kind"], d["lqi"], d["strength"], d["also"])
                          for d in self.stations(result)[PLUG]["devices"]], [("Bad", "thermostat", 199, "gut", [])])
        self.assertEqual(self.stations(result)[PLUG]["lqi"], 96)   # the worse direction counts
        self.assertEqual((result["silent"], result["unknown"], result["changed"], result["stick_silent"]),
                         ([], [], [], False))

    def test_a_value_that_says_nothing_is_not_good_radio(self):
        """Some stations say 255 for every device that hangs on them, some 0: the way is known, the strength not."""
        result = self.stations(look([(PLUG, TRV, 1, 255), (LAMP, FEELER, 1, 0), (STICK, EYE, 1, 255), (STICK, PLUG, 2, 200),
                                     (STICK, LAMP, 2, 0)]))
        self.assertEqual((result[PLUG]["devices"][0]["strength"], result[PLUG]["devices"][0]["lqi"]), (None, 255))
        self.assertIsNone(result[LAMP]["devices"][0]["strength"])
        self.assertEqual(result["pi"]["devices"][0]["strength"], "gut")   # at the Pi its last message tells: 192
        self.assertEqual((result[PLUG]["strength"], result[LAMP]["strength"]), ("gut", None))

    def test_a_device_two_stations_claim(self):
        """It changed its station, and the old one has it in its list for a while: the app says both and advises nothing."""
        result = look([(LAMP, TRV, 1, 30), (PLUG, TRV, 1, 90), (STICK, TRV, 1, 255)])
        found = [d for s in result["stations"] for d in s["devices"]]
        self.assertEqual([(d["name"], sorted(d["also"]), d["strength"], d["score"]) for d in found],
                         [("Bad", ["Lampe Bad", "Pi"], None, None)])   # nor how well
        self.assertEqual(self.stations(result)[PLUG]["devices"], found)   # the one that hears it best
        self.assertEqual(result["tips"], [])

    def test_a_station_too_far_from_the_pi_goes_over_another(self):
        result = self.stations(look([(STICK, PLUG, 3, 12), (STICK, LAMP, 2, 180), (LAMP, PLUG, 2, 130), (PLUG, LAMP, 2, 95),
                                     (LAMP2, PLUG, 2, 70)]))
        self.assertEqual((result[PLUG]["over"], result[PLUG]["lqi"], result[PLUG]["strength"]), ("Lampe Bad", 95, "mittel"))
        self.assertEqual((result[LAMP2]["over"], result[LAMP2]["lqi"]), ("Flur", 70))   # two on the way
        self.assertEqual({s: (result[s]["via"], result[s]["hop"]) for s in (PLUG, LAMP, LAMP2, "pi")},   # its own stretch
                         {PLUG: (LAMP, 6), LAMP: (None, 9), LAMP2: (PLUG, 5), "pi": (None, None)})
        weak = self.stations(look([(STICK, PLUG, 3, 12), (LAMP, PLUG, 2, 200)]))
        self.assertEqual({s: (weak[s]["via"], weak[s]["hop"]) for s in (PLUG, LAMP, LAMP2)},   # good to the plug, bad from there
                         {PLUG: (None, 1), LAMP: (PLUG, 10), LAMP2: (None, None)})
        self.assertEqual((weak[PLUG]["over"], weak[PLUG]["lqi"], weak[PLUG]["strength"]), (None, 12, "schwach"))
        self.assertEqual((weak[LAMP]["over"], weak[LAMP]["strength"]), ("Flur", "schwach"))   # as weak as its weakest
        self.assertEqual((weak[LAMP2]["lqi"], weak[LAMP2]["strength"]), (None, None))   # nobody hears it: not known

    def test_a_lamp_without_power_and_what_hung_on_it(self):
        result = look([(STICK, PLUG, 2, 120), (STICK, EYE, 1, 150)], silent={LAMP})
        self.assertNotIn(LAMP, self.stations(result))
        self.assertEqual([d["name"] for d in result["silent"]], ["Lampe Bad"])
        self.assertEqual([d["name"] for d in result["unknown"]], ["Bad", "Fensterbank"])
        self.assertEqual(result["tips"], [])
        alone = look([(PLUG, TRV, 1, 120), (PLUG, STICK, 2, 90)], silent={STICK})
        self.assertTrue(alone["stick_silent"])
        self.assertEqual([d["name"] for d in alone["unknown"]], ["Fensterbank", "Melder 0A01"])
        self.assertIn("Der Zigbee-Stick hat selbst nicht geantwortet", alone["tips"][0]["text"])

    def test_what_changed_since_the_check(self):
        links = [(STICK, PLUG, 2, 120), (LAMP, TRV, 1, 120), (LAMP, FEELER, 1, 20)]
        named = {k: v for k, v in NAMED.items() if k != EYE}   # removed since
        new = "0x8c65a3fffe1d0f77"                              # paired since
        named[new] = {"name": "Neu", "kind": "climate", "signal": None}
        result = look(links, named=named, moved={TRV, new})
        self.assertEqual([d["name"] for d in result["changed"]], ["Bad", "Neu"])
        self.assertEqual([d["name"] for s in result["stations"] for d in s["devices"]], ["Fensterbank"])
        self.assertEqual((result["unknown"], len(result["tips"]), result["tips"][0]["again"]), ([], 1, [FEELER]))
        without = look(links, named={k: v for k, v in NAMED.items() if k != LAMP})   # the station was removed
        self.assertEqual([d["name"] for d in without["unknown"]], ["Bad", "Fensterbank", "Melder 0A01"])

    def test_the_tips(self):
        def tips(links, **more):
            return [(t["text"], t["again"]) for t in look(links, **more)["tips"]]
        self.assertEqual(tips([(STICK, PLUG, 2, 120), (PLUG, TRV, 1, 140), (STICK, EYE, 1, 40), (STICK, LAMP, 1, 100)]), [])
        self.assertEqual(tips([(STICK, PLUG, 2, 39), (STICK, LAMP2, 2, 20)]), [
            ("Die Steckdose „Flur“ hat nur schwachen Funk zum Pi. Steck sie näher an den Pi, etwa auf halbem Weg zu den "
             "Geräten.", []),
            ("Die Lampe „Keller“ hat nur schwachen Funk zum Pi. Eine Zigbee-Steckdose etwa auf halbem Weg hilft.", [])])
        self.assertEqual(tips([(PLUG, TRV, 1, 25), (PLUG, EYE, 1, 39), (STICK, FEELER, 1, 255), (STICK, PLUG, 2, 90)]), [
            ("„Fensterbank“ hat nur schwachen Funk zum Pi. Eine Zigbee-Steckdose etwa auf halbem Weg hilft. Lerne das "
             "Gerät danach über diese Steckdose neu an.", [FEELER]),   # 255 in the list, but its last message: 30
            ("„Bad“ und „Melder 0A01“ haben nur schwachen Funk zur Steckdose „Flur“. Steck die Steckdose näher an die "
             "Geräte, oder lerne die Geräte über eine andere Station neu an.", [TRV, EYE])])
        self.assertEqual(tips([(LAMP, TRV, 1, 180), (LAMP2, FEELER, 1, 12), (LAMP2, EYE, 1, 255)]), [
            ("„Bad“ funkt über „Lampe Bad“. Wird sie am Lichtschalter ausgeschaltet, ist das Gerät ohne Verbindung. Kommt "
             "das vor, lerne das Gerät besser über eine Zigbee-Steckdose oder direkt über den Pi neu an.", [TRV]),
            ("„Fensterbank“ und „Melder 0A01“ funken über die Lampe „Keller“. Wird sie am Lichtschalter ausgeschaltet, sind "
             "die Geräte ohne Verbindung. Der Funk dorthin ist außerdem schwach (bei „Fensterbank“). Lerne die Geräte "
             "besser über eine Zigbee-Steckdose oder direkt über den Pi neu an.", [FEELER, EYE])])
        self.assertEqual(tips([(LAMP, TRV, 1, 180), (PLUG, TRV, 1, 20), (STICK, PLUG, 2, 90)]), [])   # over which of both?
        named = {**NAMED, PLUG: {"name": "Steckdose Flur", "kind": "plug", "signal": 9}}
        self.assertEqual(tips([(PLUG, TRV, 1, 25)], named=named)[0][0].split(". ")[0],
                         "„Bad“ hat nur schwachen Funk zu „Steckdose Flur“")

    def test_a_map_the_app_cannot_read(self):
        good = raw(KINDS, [(PLUG, TRV, 1, 120)])
        for wrong in (None, "digraph G {}", [], {}, {"nodes": [], "links": []}, {"nodes": good["nodes"]},
                      {"nodes": good["nodes"][1:], "links": []}):   # … also one without the stick
            self.assertIsNone(funknetz.read(wrong), wrong)
        links = good["links"] + ["x", {}, {"source": None, "target": good["links"][0]["target"]},
                                 {**good["links"][0], "lqi": 256}, {**good["links"][0], "lqi": True},
                                 {**good["links"][0], "relationship": 5}, {**good["links"][0], "lqi": "120"},
                                 {**good["links"][0], "source": {"ieeeAddr": "0x0000000000000000"}},   # not a device
                                 {**good["links"][0], "source": good["links"][0]["target"]},           # itself
                                 {**good["links"][0], "relationship": 3, "lqi": 250}]   # again, but not as its child
        nodes = good["nodes"] + [None, {"ieeeAddr": "../x", "type": "Router"}, {"ieeeAddr": LAMP, "type": 7}]
        found = funknetz.read({"nodes": nodes, "links": links})
        self.assertEqual(found["links"], {(PLUG, TRV): (1, 120)})
        self.assertEqual((found["stick"], found["kinds"], found["silent"]), (STICK, KINDS, set()))
        twice = funknetz.read({"nodes": nodes, "links": good["links"] + [{**good["links"][0], "lqi": 180}]})
        self.assertEqual(twice["links"], {(PLUG, TRV): (1, 180)})

    def test_written_and_read_again(self):
        """raw() writes a map that read() understands as the same – also through a file."""
        found = funknetz.read(raw(KINDS, [(STICK, PLUG, 2, 120), (PLUG, STICK, 2, 96), (PLUG, TRV, 1, 255), (LAMP2, EYE, 1, 0)],
                                  silent={LAMP}))
        self.assertEqual(found["silent"], {LAMP})
        self.assertEqual(funknetz.read(json.loads(json.dumps(funknetz.raw(found)))), found)

    def test_the_line_for_the_protocol(self):
        result = look([(STICK, EYE, 1, 146), (STICK, PLUG, 2, 12), (LAMP2, PLUG, 2, 90), (STICK, LAMP2, 2, 80),
                       (PLUG, TRV, 1, 255), (LAMP2, TRV, 1, 9)], silent={LAMP})
        self.assertEqual(funknetz.summary(result),
                         "Pi: „Melder 0A01“ 146 · „Keller“ (zum Pi 80): „Bad“ 9 (auch bei „Flur“) · „Flur“ (zum Pi 80 über "
                         "„Keller“): kein Batteriegerät · ohne Antwort: „Lampe Bad“ · Weg unbekannt: „Fensterbank“")


class Base(unittest.TestCase):
    """A thermostat, a room sensor, a motion sensor, a switch, a plug and two lamps in a simulated Zigbee2MQTT, with the
    Zigbee tab (heizapp.zigbee) and the app's own names."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25, join_after=None)
        self.z2m.delay = 0.01
        self.z2m.over = {TRV: PLUG, EYE: LAMP}
        self.z2m.start([thermostat(TRV), climate(FEELER, "snzb02d"), detector(EYE, "hue"), button(RODRET, "rodret"),
                        plug(PLUG), light(LAMP, "floalt"), light(LAMP2, "floalt")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.kept = self.tmp / "zigbee-funknetz.json"
        self.zigbee = Zigbee(self.tmp, poll=0.01, kept=self.kept)
        self.zigbee.again_settle = 0.02
        self.net = self.zigbee.net
        self.net.retry, self.net.answer = (0.05,), 2.0
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values") for i in
                                                         (TRV, FEELER, EYE, RODRET, PLUG, LAMP, LAMP2)))
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service.attach_zigbee(self.net)
        self.service.state()   # the page asks for it every few seconds

    def check(self) -> dict:
        return self.zigbee.view()["net"]["check"]

    def checked(self) -> dict:
        """„Funknetz prüfen“ and wait for its end."""
        self.zigbee.check()
        return until(lambda: (lambda c: c if not c["running"] else None)(self.check()))

    def asked(self, what: str) -> list[dict]:
        return [{k: v for k, v in body.items() if k != "transaction"} for w, body in self.z2m.requests if w == what]

    def device(self, ieee: str) -> dict:
        return next(d for d in self.zigbee.view()["net"]["devices"] if d["ieee"] == ieee)


class CheckTest(Base):
    def test_a_check_from_the_button_to_the_list(self):
        self.assertEqual(self.check(), {"running": False, "seconds": None, "error": None, "at": None, "result": None})
        self.service.rename_plug(PLUG, {"name": "Flur"})
        self.z2m.radio = {(STICK, PLUG): 88, (PLUG, STICK): 104, (PLUG, TRV): 30}
        self.z2m.asleep.add(LAMP2)   # no power
        self.z2m.scan_each = 0.1
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.check()["zigbee"]["net"]["check"]
            self.assertEqual((view["running"], view["seconds"], view["result"]), (True, 0, None))
            done = until(lambda: (lambda c: c if not c["running"] else None)(self.check()))
        self.assertEqual(self.asked("networkmap"), [{"type": "raw", "routes": False}])
        result = done["result"]
        self.assertEqual([(s["name"], s["kind"], [d["name"] for d in s["devices"]]) for s in result["stations"]],
                         [("Pi", "pi", ["Fühler 0C01", "Schalter 00B1"]), ("Flur", "plug", ["Thermostat 0E01"]),
                          ("Lampe 00F1", "light", ["Melder 0A01"])])
        self.assertEqual([d["name"] for d in result["silent"]], ["Lampe 00F2"])
        self.assertEqual([t["again"] for t in result["tips"]], [[TRV], [EYE]])
        self.assertRegex(done["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        log = "\n".join(said.output)
        self.assertIn("Das Funknetz wird geprüft (Pi und 3 Steckdosen und Lampen)", log)
        self.assertRegex(log, r"Funknetz geprüft \(\d s\) – Pi: „Fühler 0C01“ 180, „Schalter 00B1“ 180 · „Flur“ \(zum Pi 88\): "
                              r"„Thermostat 0E01“ 30 ·")
        self.service.rename_plug(PLUG, {"name": "Diele"})   # the list says the new name at once
        self.assertEqual(self.check()["result"]["stations"][1]["name"], "Diele")

    def test_one_at_a_time_and_nothing_beside_it(self):
        self.z2m.scan_each = 0.2
        self.zigbee.check()
        for forbidden, words in ((self.zigbee.check, "Gerade wird das Funknetz geprüft. Bitte einen Moment warten."),
                                 (lambda: self.zigbee.search(True), "Bitte erst danach Geräte suchen."),
                                 (self.zigbee.firmware, "Die Stick-Firmware bitte erst danach aufspielen.")):
            with self.assertRaises(ActionError) as ctx:
                forbidden()
            self.assertEqual(ctx.exception.status, 409)
            self.assertIn(words, str(ctx.exception))
        self.assertEqual(self.net.busy(), "Gerade wird das Funknetz geprüft.")   # so no restart by itself, no asking of lamps
        self.zigbee.search(False)   # to end a search is always possible
        until(lambda: not self.check()["running"])
        self.assertIsNone(self.net.busy())
        self.zigbee.search(True)
        with self.assertRaises(ActionError) as ctx:
            self.zigbee.check()
        self.assertEqual((ctx.exception.status, str(ctx.exception)),
                         (409, "Gerade werden Geräte gesucht. Das Funknetz bitte erst danach prüfen."))
        self.assertEqual(len(self.asked("networkmap")), 1)

    def test_no_answer_keeps_the_last_list(self):
        first = self.checked()
        self.z2m.silent = True
        self.net.check_least = self.net.check_each = 0.02
        with self.assertLogs("heizapp", "WARNING") as said:
            failed = self.checked()
        self.assertEqual(failed["error"], "Zigbee2MQTT hat nicht rechtzeitig geantwortet – bitte noch einmal versuchen.")
        self.assertIn("Das Funknetz ließ sich nicht prüfen", "\n".join(said.output))
        self.assertEqual((failed["at"], failed["result"]), (first["at"], first["result"]))
        self.z2m.silent, self.net.check_least = False, 5.0
        self.assertIsNone(self.checked()["error"])
        self.z2m.networkmap = lambda: {"nodes": [], "links": []}   # a map without a stick
        self.assertIn("nichts anfangen kann", self.checked()["error"])

    def test_zigbee2mqtt_stops_meanwhile(self):
        """„Zigbee neu starten“ or „Anhalten“ during a check: it ends at once, not after minutes."""
        self.z2m.scan_each = 5.0
        self.zigbee.check()
        until(lambda: self.asked("networkmap"))
        began = time.monotonic()
        self.z2m.stop()
        self.z2m.start()
        failed = until(lambda: (lambda c: c if not c["running"] else None)(self.check()))
        self.assertLess(time.monotonic() - began, 2)
        self.assertIn("inzwischen angehalten oder ist neu gestartet", failed["error"])
        until(lambda: self.net.problem() is None)
        self.z2m.stop()
        until(lambda: self.net.problem())
        with self.assertRaises(ActionError) as ctx:
            self.zigbee.check()
        self.assertEqual((ctx.exception.status, str(ctx.exception)), (409, "Zigbee2MQTT läuft gerade nicht."))

    def test_what_connects_anew_since_the_check(self):
        result = self.checked()["result"]
        self.assertEqual(result["changed"], [])
        self.z2m.reconnect(EYE, PLUG)     # its lamp lost power: it found the plug
        self.z2m.reconnect(LAMP2)         # a lamp got power again: that changes no way
        result = until(lambda: (lambda r: r if r["changed"] else None)(self.check()["result"]))
        self.assertEqual([d["id"] for d in result["changed"]], [EYE])
        self.assertNotIn(EYE, [d["id"] for s in result["stations"] for d in s["devices"]])
        self.assertIn(LAMP2, [s["id"] for s in result["stations"]])
        result = self.checked()["result"]
        self.assertEqual(result["changed"], [])
        self.assertEqual([d["id"] for d in next(s for s in result["stations"] if s["id"] == PLUG)["devices"]], [TRV, EYE])
        self.z2m.scan_each = 0.1
        self.zigbee.check()               # … while it runs: some stations may have answered before that
        until(lambda: len(self.asked("networkmap")) == 3)
        self.z2m.reconnect(TRV, LAMP)
        done = until(lambda: not self.check()["running"] and self.check())
        self.assertEqual([d["id"] for d in done["result"]["changed"]], [TRV])


class KeptTest(Base):
    """The last check stays when the app starts anew – after an update, after a power cut."""

    def saved(self) -> dict:
        return json.loads(self.kept.read_text(encoding="utf-8")) if self.kept.exists() else {"at": None, "moved": []}

    def checked(self) -> dict:   # … and wait until it is in the file, a moment after the page sees it
        done = super().checked()
        until(lambda: self.saved()["at"] == self.net._map["at"])
        return done

    def anew(self, ieee: str, station: str | None = None) -> None:
        self.z2m.reconnect(ieee, station)
        until(lambda: ieee in self.saved()["moved"])

    def again(self) -> dict:
        """The app starts anew: what it says of the check, before and after Zigbee2MQTT answered."""
        self.net.stop()
        self.zigbee = Zigbee(self.tmp, poll=0.01, kept=self.kept)
        self.net = self.zigbee.net
        self.net.retry = (0.05,)
        self.addCleanup(self.net.stop)
        first = self.check()
        self.net.start()
        until(lambda: self.net.problem() is None and len(self.zigbee.view()["net"]["devices"]) == 7)
        self.service.attach_zigbee(self.net)
        self.assertEqual((self.check()["at"], self.check()["error"]), (first["at"], None))
        return self.check()

    def test_after_a_restart(self):
        self.z2m.radio = {(STICK, PLUG): 88, (PLUG, STICK): 104, (PLUG, TRV): 30}
        self.z2m.asleep.add(LAMP2)
        before = self.checked()
        self.assertEqual([d["id"] for d in before["result"]["silent"]], [LAMP2])
        self.assertEqual(self.again(), before)

    def test_what_connected_anew_before_the_restart(self):
        self.checked()
        self.anew(EYE, PLUG)
        self.assertEqual([d["id"] for d in self.again()["result"]["changed"]], [EYE])
        self.anew(TRV)   # … and one after it
        self.assertEqual({d["id"] for d in self.again()["result"]["changed"]}, {EYE, TRV})
        self.assertEqual(self.checked()["result"]["changed"], [])   # a new check knows them all
        self.assertEqual(self.again()["result"]["changed"], [])

    def test_no_check_no_file(self):
        with self.assertNoLogs("heizapp", "WARNING"):
            self.assertIsNone(self.again()["result"])
        self.z2m.reconnect(EYE, PLUG)
        until(lambda: self.net._announced.get(EYE))
        self.assertFalse(self.kept.exists())

    def test_a_file_the_app_cannot_read(self):
        self.checked()
        good = self.saved()
        for wrong in ("", "{", "[]", "{}", *(json.dumps({**good, **change}) for change in (
                {"map": {}}, {"map": None}, {"began": good["at"] + 1}, {"began": 0}, {"at": "gestern"}, {"at": 1e12},
                {"moved": None}, {"moved": [7]}))):
            self.kept.write_text(wrong, encoding="utf-8")
            with self.assertLogs("heizapp", "WARNING") as said:
                self.assertIsNone(Zigbee(self.tmp, kept=self.kept).net._map, wrong)
            self.assertIn("Die letzte Prüfung des Funknetzes lässt sich nicht lesen", said.output[0])
        self.kept.write_text(json.dumps({**good, "moved": ["../x", EYE]}), encoding="utf-8")
        self.assertEqual(Zigbee(self.tmp, kept=self.kept).net._map["moved"], {EYE})

    def test_a_place_that_takes_no_file(self):
        self.net.kept = self.tmp / "gibt-es-nicht" / "zigbee-funknetz.json"
        with self.assertLogs("heizapp", "WARNING") as said:
            self.assertTrue(super().checked()["result"])
            until(lambda: said.output)
        self.assertIn("ließ sich nicht speichern", said.output[0])
        self.net.kept = None
        with self.assertNoLogs("heizapp", "WARNING"):
            self.assertTrue(super().checked()["result"])
            self.net._keep_map()


class ViaTest(Base):
    def test_search_over_one_station(self):
        """Zigbee2MQTT opens a station besides those that are open: the app closes all of them first."""
        self.zigbee.search(True)
        self.assertEqual((self.z2m.open_at, self.zigbee.view()["net"]["search"]["via"]), ({"*"}, None))
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.search(True, PLUG)["zigbee"]["net"]["search"]
        self.assertEqual((self.z2m.open_at, view["active"], view["via"]), ({PLUG}, True, PLUG))
        self.assertIn("gestartet, nur über „Steckdose 0D01“", "\n".join(said.output))
        self.assertEqual(self.asked("permit_join"), [{"time": 180}, {"time": 0}, {"time": 180, "device": PLUG}])
        self.zigbee.search(True, "pi")
        self.assertEqual((self.z2m.open_at, self.zigbee.view()["net"]["search"]["via"]), ({STICK}, "pi"))
        self.assertEqual(self.asked("permit_join")[-1], {"time": 180, "device": "coordinator"})
        self.zigbee.search(True, "")   # over any again
        self.assertEqual((self.asked("permit_join")[-1], self.zigbee.view()["net"]["search"]["via"]), ({"time": 180}, None))
        self.zigbee.search(True, LAMP)
        self.zigbee.search(False)
        view = self.zigbee.view()["net"]["search"]
        self.assertEqual((self.z2m.open_at, view["active"], view["via"]), (set(), False, None))

    def test_a_station_that_does_not_answer(self):
        self.service.rename_light(LAMP2, {"name": "Flurlampe"})
        self.z2m.asleep.add(LAMP2)
        with self.assertRaises(ActionError) as ctx:
            self.zigbee.search(True, LAMP2)
        self.assertEqual(ctx.exception.status, 502)
        self.assertEqual(str(ctx.exception), "„Flurlampe“ hat nicht geantwortet – hat das Gerät Strom? Bitte noch einmal "
                                             "versuchen oder eine andere Station wählen.")
        until(lambda: not self.zigbee.view()["net"]["search"]["active"])
        for via, status in ((TRV, 404), ("0x8c65a3fffe1dffff", 404), ("coordinator", 400), (7, 400), (["pi"], 400)):
            with self.assertRaises(ActionError) as ctx:
                self.zigbee.search(True, via)
            self.assertEqual(ctx.exception.status, status, via)
        self.assertEqual(self.z2m.open_at, set())

    def test_a_known_thermostat_paired_again_at_the_pi(self):
        """As the real one did on 21.12.2026: Zigbee2MQTT knows it, so it only announces itself. The page sees it by
        paired_at; the app has it set up again and keeps its name."""
        self.service.update_heater(TRV, {"name": "Bad"})
        self.assertIsNone(self.device(TRV)["paired_at"])
        self.zigbee.search(True, "pi")
        with self.assertLogs("heizapp", "INFO") as said:
            self.assertTrue(self.z2m.pair_again(TRV))
            until(lambda: self.device(TRV)["paired_at"])
            until(lambda: "neu eingerichtet" in "\n".join(said.output))
        self.assertEqual(self.z2m.over[TRV], STICK)
        self.assertEqual(self.asked("device/configure"), [{"id": TRV}])
        self.assertIn(f"Gerät {TRV} ist neu angelernt – es war schon bekannt", "\n".join(said.output))
        self.assertFalse(self.device(TRV)["new"])   # no tag „neu“: name and room are still there
        self.assertEqual(self.service._zigbee_name(TRV, "thermostat"), "Bad")

    def test_an_announcement_without_a_search_is_no_pairing(self):
        self.z2m.reconnect(TRV, LAMP)   # its station is gone, it found another
        until(lambda: TRV in self.net._announced)
        self.zigbee.search(True)
        self.z2m.reconnect(LAMP2)       # a lamp that got power during a search was not paired either
        until(lambda: LAMP2 in self.net._announced)
        self.assertEqual((self.device(TRV)["paired_at"], self.device(LAMP2)["paired_at"]), (None, None))
        self.zigbee.search(False)
        self.z2m.reconnect(FEELER)      # the last second of the search: said a moment after its end
        self.assertTrue(until(lambda: self.device(FEELER)["paired_at"]))
        self.net._closed_at -= 60
        self.z2m.reconnect(EYE)
        until(lambda: EYE in self.net._announced)
        time.sleep(0.1)
        self.assertEqual(self.asked("device/configure"), [{"id": FEELER}])

    def test_a_device_that_says_goodbye_first(self):
        """Zigbee2MQTT then treats it like a new one – the app keeps its name and room, and the page sees it is back."""
        self.service.update_sensor(FEELER, {"name": "Fensterbank"})
        self.z2m.interview = 0.05
        self.zigbee.search(True, LAMP)
        self.z2m.pair_again(FEELER, leaves=True)
        found = until(lambda: next((d for d in self.zigbee.view()["net"]["devices"] if d["ieee"] == FEELER
                                    and d["paired_at"] and d["interview"] == "done"), None))
        self.assertTrue(found["new"])
        self.assertEqual(self.service._zigbee_name(FEELER, "climate"), "Fensterbank")
        self.assertEqual(self.asked("device/configure"), [])   # Zigbee2MQTT sets it up by itself

    def test_a_room_sensor_gets_its_fine_step_back(self):
        self.z2m.wake(FEELER)
        self.net.fine_climate(FEELER)
        self.assertEqual(self.device(FEELER)["climate_step"], 0.2)
        self.zigbee.search(True, PLUG)
        with self.assertLogs("heizapp", "INFO") as said:
            self.z2m.pair_again(FEELER)
            until(lambda: "neu eingerichtet" in "\n".join(said.output))
        self.assertEqual([what for what, _ in self.z2m.requests][-2:], ["device/configure", "device/reporting/configure"])
        self.assertEqual(self.device(FEELER)["climate_step"], 0.2)

    def test_asleep_again_already_it_is_set_up_when_it_speaks(self):
        self.z2m.awake_for = 0.0   # it goes back to sleep at once
        self.zigbee.search(True)
        with self.assertLogs("heizapp", "INFO") as said:
            self.z2m.pair_again(EYE)
            until(lambda: "noch ein Versuch, wenn es sich wieder meldet" in "\n".join(said.output))
            time.sleep(1.02 - time.time() % 1)   # last_seen is in whole seconds
            self.assertIn(EYE, self.z2m.unset)
            self.z2m.awake_for = 3.0
            self.z2m.wake(EYE)
            self.z2m.move(EYE)
            until(lambda: "neu eingerichtet" in "\n".join(said.output))
        self.assertNotIn(EYE, self.z2m.unset)

    def test_a_switch_paired_again_switches_as_before(self):
        """Reset, it lost its coupling with the lamps and tells nobody its presses: the app has it set up again, switches
        the light at its first press itself and couples it anew."""
        room = self.service.create_room({"name": "Flur"})["id"]
        self.service.set_light_room(LAMP, {"room": room})
        self.z2m.press(RODRET, "off")
        self.service.set_button_room(RODRET, {"room": room})
        group = self.service._group(RODRET)
        until(lambda: self.z2m.binds.get(RODRET) == {group} and self.service._bound(RODRET, self.service.store.data))
        time.sleep(0.05)
        self.zigbee.search(True, PLUG)
        self.z2m.pair_again(RODRET)
        until(lambda: RODRET not in self.z2m.unset)
        self.assertNotIn(RODRET, self.z2m.binds)
        self.assertFalse(self.service._bound(RODRET, self.service.store.data))
        self.z2m.press(RODRET, "on")   # the lamp goes on: by the app
        until(lambda: self.z2m.states[LAMP]["state"] == "ON")
        until(lambda: self.z2m.binds.get(RODRET) == {group})
        until(lambda: self.service._bound(RODRET, self.service.store.data))


class RestoreTest(Base):
    """To pair a thermostat, its wheel is turned until it is off – and reset, it may have forgotten its settings: the app
    remembers them when the search begins and writes them back (as after a firmware update)."""

    def heater(self) -> dict:
        return next(h for h in self.service.state()["heaters"] if h["id"] == TRV)

    def sent(self) -> list[dict]:
        return [body for i, kind, body in self.z2m.commands if i == TRV and kind == "set"]

    def restored(self) -> dict:
        def look():
            self.service.poll_all()
            return (self.heater()["restore"] or {}).get("state") == "done"
        until(look)
        self.service.poll_all()
        return self.heater()

    def test_off_at_the_wheel_for_pairing_is_not_how_it_stays(self):
        self.service.poll_all()
        self.service.update_heater(TRV, {"name": "Bad"})
        self.service.set_regulation(TRV, {"mode": "sanft"})
        self.service.set_setpoint("heater", TRV, 22.5)
        self.assertIsNone(self.heater()["restore"])
        self.zigbee.search(True, PLUG)
        self.z2m.report(TRV, system_mode="off")
        until(lambda: (self.net.thermostat(TRV)["values"]).get("system_mode") == "off")
        self.zigbee.search(True, "pi")   # over another station after all: what counts is how it was before
        before = len(self.sent())
        with mock.patch("heizapp.service.RESTORE_PAIRED", 0.3), self.assertLogs("heizapp", "INFO") as said:
            self.service.poll_all()
            self.assertIsNone(self.heater()["restore"])
            self.z2m.pair_again(TRV)
            until(lambda: self.net.joined(TRV))
            self.service.poll_all()
            self.assertEqual(self.heater()["restore"], {"state": "waiting", "text": None, "paired": True})
            h = self.restored()
        self.assertEqual((h["mode"], h["setpoint"], h["regulation"]["mode"], h["name"]), ("manual", 22.5, "sanft", "Bad"))
        text = "sanft, fest auf 22,5 °C, Heizplan, Korrektur ±0,0 °C, Frostschutz 7 °C"
        self.assertEqual(h["restore"], {"state": "done", "text": text, "paired": True})
        self.assertEqual(self.sent()[before:][-1], {"system_mode": "heat", "occupied_heating_setpoint": 22.5})
        self.assertIn(f"nach dem Anlernen zurückgestellt: {text} – es meldete vorher: aus", "\n".join(said.output))
        steps = [s["text"] for s in self.service.history_view("heater", TRV, self.service.now().date()
                                                               .isoformat())["steps"]]
        self.assertIn("Neu angelernt – die Einstellungen von vorher kommen gleich zurück", steps)
        self.assertIn(f"Nach dem Anlernen zurückgestellt: {text}", steps)

    def test_a_search_for_something_else_changes_nothing(self):
        self.zigbee.search(True)
        self.assertIn(TRV, self.service._pairing)
        self.z2m.report(TRV, occupied_heating_setpoint=19)   # someone turns it meanwhile
        until(lambda: (self.net.thermostat(TRV)["values"]).get("occupied_heating_setpoint") == 19)
        self.zigbee.search(False)
        self.service.poll_all()
        self.assertIn(TRV, self.service._pairing)   # it could still have joined in the last second
        self.net._closed_at -= 60
        self.service.poll_all()
        self.assertEqual((self.service._pairing, self.heater()["restore"], self.sent()), ({}, None, []))
        self.assertIsNone(next(e for e in self.service.entries if e.id == TRV).device._kept)

    def test_paired_in_the_search_before(self):
        """What it was set to since then counts – the next search is not for this thermostat."""
        self.zigbee.search(True)
        self.z2m.pair_again(TRV)
        until(lambda: self.net.joined(TRV))
        with mock.patch("heizapp.service.RESTORE_PAIRED", 0):
            self.restored()
            self.service.set_setpoint("heater", TRV, 18)
            before = len(self.sent())
            self.service._restore.clear()
            self.zigbee.search(True)
            self.assertIn(TRV, self.service._pairing)
            for _ in range(3):
                self.service.poll_all()
        self.assertEqual((self.heater()["restore"], len(self.sent())), (None, before))

    def test_removed_during_the_search(self):
        """„Entfernen“, and it is paired as a new one: nothing of before comes back."""
        self.zigbee.search(True)
        self.assertIn(TRV, self.service._pairing)
        self.service.forget_thermostat(TRV, self.zigbee.remove_device(TRV, True))
        self.assertNotIn(TRV, self.service._pairing)

    def test_one_that_says_goodbye_first(self):
        """Zigbee2MQTT deletes it and takes it like a new one: known in the app by its name, it gets its settings back."""
        self.z2m.interview = 0.05
        self.service.update_heater(TRV, {"name": "Bad"})
        self.zigbee.search(True, PLUG)
        with mock.patch("heizapp.service.RESTORE_PAIRED", 0), self.assertLogs("heizapp", "INFO") as said:
            self.z2m.pair_again(TRV, leaves=True)
            until(lambda: self.net.joined(TRV))
            self.service.state()
            until(lambda: self.device(TRV)["interview"] == "done" and self.net.thermostat(TRV).get("values"))
            self.assertTrue(self.restored()["restore"]["paired"])
        self.assertIn("nach dem Anlernen zurückgestellt: ab Werk", "\n".join(said.output))
        self.assertEqual(self.sent()[-1]["system_mode"], "heat")

    def test_one_the_app_dropped_meanwhile(self):
        """It left, and the app knew neither a name nor a room of it: what comes back is new, there is nothing to restore."""
        self.zigbee.search(True, PLUG)
        with self.service._entries_lock:
            self.service.entries = [e for e in self.service.entries if e.id != TRV]
        self.service.state()   # it is there again – with a new driver
        self.z2m.pair_again(TRV)
        until(lambda: self.net.joined(TRV))
        with mock.patch("heizapp.service.RESTORE_PAIRED", 0):
            for _ in range(3):
                self.service.poll_all()
        self.assertEqual((self.service._pairing, self.heater()["restore"], self.sent()), ({}, None, []))

    def test_a_firmware_update_keeps_its_own(self):
        """While the new firmware goes in, no search can begin (busy) – and an update that begins in a search keeps the
        settings from its own start."""
        self.zigbee.search(True)
        self.assertIn(TRV, self.service._pairing)
        with self.service._restore_lock:
            self.service._restore[TRV] = {"state": "waiting", "done": None, "next": time.time() + 60, "tries": 0,
                                          "text": None, "at": None}
        self.zigbee.search(False)
        self.net._closed_at -= 60
        self.service._paired_again()
        self.assertEqual(self.service._pairing, {})
        self.assertIsNotNone(next(e for e in self.service.entries if e.id == TRV).device._kept)


class ApiTest(Base):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.service, "127.0.0.1", 0, zigbee=self.zigbee)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, method, path, body=None, expect=200):
        data = json.dumps(body or {}).encode() if method != "GET" else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                status, payload = res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            with err:
                status, payload = err.code, json.loads(err.read())
        self.assertEqual(status, expect, payload)
        return payload

    def test_over_the_api(self):
        self.assertTrue(self.call("POST", "/api/zigbee/check")["zigbee"]["net"]["check"]["running"])
        check = until(lambda: (lambda c: c if c["result"] else None)(self.call("GET", "/api/zigbee")["net"]["check"]))
        self.assertEqual([s["id"] for s in check["result"]["stations"]], ["pi", PLUG, LAMP, LAMP2])
        net = self.call("POST", "/api/zigbee/search", {"on": True, "via": LAMP})["zigbee"]["net"]
        self.assertEqual((net["search"]["via"], self.z2m.open_at), (LAMP, {LAMP}))
        self.assertIn("gesucht", self.call("POST", "/api/zigbee/check", expect=409)["error"])
        self.assertIn("nicht (mehr)", self.call("POST", "/api/zigbee/search", {"on": True, "via": TRV}, expect=404)["error"])


if __name__ == "__main__":
    unittest.main()
