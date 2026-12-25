"""Tests for the „Startbild“ (0.5.32): the page before the four big tabs – on or off and its colour, for the whole household –
and for what it brought to the server: all lamps at once with four buttons, the sign of a room, „Keine Antwort“ with its „OK“
and the power of all plugs over the last 24 hours. PanelFileTest reads web/panel.js and web/panel.css.

The lamps are played by tests/fake_mqtt.py, the heaters by tests/fake_heater.py, the plugs by tests/fake_shelly.py – nothing
real is reached. How the page looks and how its rings turn under a finger, these tests do not know.
"""
from __future__ import annotations

import json
import logging
import re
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_light  # noqa: E402
import test_motion  # noqa: E402
import test_wifi_plug  # noqa: E402
from test_light import FLOALT, HUE, INNR  # noqa: E402
from test_looks import contrast, number, over  # noqa: E402
from test_wifi_plug import AERO, SECOND  # noqa: E402
from heizapp import energy  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import SILENT_AFTER, ActionError, Service  # noqa: E402

PANEL = (ROOT / "web" / "panel.js").read_text(encoding="utf-8")
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "web" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
STYLE = re.sub(r"/\*.*?\*/", "", (ROOT / "web" / "style.css").read_text(encoding="utf-8"), flags=re.S)


class Web:
    """The app behind its real server: ask() gives the status and what it answers."""

    def serve(self, service: Service) -> None:
        server = make_server(service, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, method: str, path: str, body=None) -> tuple[int, str]:
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if method == "GET" else json.dumps(body or {}).encode())
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return res.status, res.read().decode()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read().decode()


class StartPictureTest(Web, unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conf, self.data = self.tmp / "heizungen.conf", self.tmp / "data.json"
        self.conf.write_text("")
        self.start()

    def start(self):
        self.service = Service(str(self.conf), str(self.data), poll_interval=3600)
        self.serve(self.service)

    def seen(self) -> tuple[dict, str]:
        """What the page is told – and what it is delivered with, so that it opens with the right page at once."""
        return (json.loads(self.ask("GET", "/api/state")[1])["start"],
                re.search(r'<html[^>]* data-start="([^"]*)"', self.ask("GET", "/")[1])[1])

    def test_on_and_off_and_its_colour_for_everyone(self):
        self.assertEqual(self.seen(), ({"on": True, "color": "tuerkis"}, "tuerkis"))   # from the start, after the update too
        with self.assertLogs("heizapp.service", "INFO") as said:
            status, answer = self.ask("PUT", "/api/start", {"color": "blau"})
            self.assertEqual((status, json.loads(answer)), (200, {
                "start": {"on": True, "color": "blau"}, "message": "Das Startbild hat jetzt für alle die Farbe „Blau“."}))
            self.assertEqual(self.seen(), ({"on": True, "color": "blau"}, "blau"))
            answer = json.loads(self.ask("PUT", "/api/start", {"on": False})[1])
            self.assertEqual(answer["message"], "HoLiTherm öffnet sich jetzt für alle mit „Haustechnik“.")
            self.assertEqual(self.seen(), ({"on": False, "color": "blau"}, ""))
            self.ask("PUT", "/api/start", {"on": False})   # the same again: nothing new
        self.assertEqual([r.getMessage() for r in said.records], ["Aussehen: Startbild an, Blau", "Aussehen: Startbild aus"])
        self.ask("PUT", "/api/start", {"color": "grau"})   # another colour does not switch it on
        self.start()   # the Pi starts again
        self.assertEqual(self.seen(), ({"on": False, "color": "grau"}, ""))
        answer = json.loads(self.ask("PUT", "/api/start", {"on": True})[1])
        self.assertEqual(answer["message"], "HoLiTherm öffnet sich jetzt für alle mit dem Startbild.")
        self.assertEqual(self.seen()[1], "grau")   # the colour it had

    def test_only_what_there_is(self):
        for wrong in ({}, {"on": "ja"}, {"on": 1}, {"on": None}, {"color": "rosa"}, {"color": ["blau"]}, {"color": '"><script>'}):
            self.assertEqual(self.ask("PUT", "/api/start", wrong)[0], 400, wrong)
        for stored in ({"color": "rosa"}, {"color": '"><script>'}, {"color": 7}, {"on": None}, "blau", None, []):
            with self.service.store.edit() as d:   # e.g. from a later version
                d.setdefault("settings", {})["start"] = stored
            self.assertEqual(self.seen(), ({"on": True, "color": "tuerkis"}, "tuerkis"), stored)

    def test_belongs_to_the_setup(self):
        self.ask("PUT", "/api/setup/pin", {"pin": "1234"})
        status, answer = self.ask("PUT", "/api/start", {"on": False})
        self.assertEqual((status, json.loads(answer)["pin_required"]), (403, True))
        self.assertEqual(self.seen()[1], "tuerkis")

    def test_the_sign_of_a_room(self):
        def icon():
            return self.service.state()["rooms"][0]["icon"]
        with self.assertLogs("heizapp.service", "INFO") as said:
            room = self.service.create_room({"name": "Bad", "icon": "wc"})["id"]
            self.assertEqual(icon(), "wc")
            self.service.update_room(room, {"name": "Bad oben"})   # not named: it stays
            self.assertEqual(icon(), "wc")
            self.service.update_room(room, {"icon": "bad"})
            self.assertEqual(icon(), "bad")
            self.service.update_room(room, {"icon": None})   # „Nach dem Namen“
        self.assertIsNone(icon())
        self.assertEqual([r.getMessage() for r in said.records][2:],
                         ["Raum Bad oben geändert: Zeichen bad", "Raum Bad oben geändert: Zeichen nach dem Namen"])
        for wrong in ("raumschiff", ["bad"], 3, '"><script>'):
            with self.assertRaises(ActionError, msg=wrong):
                self.service.update_room(room, {"icon": wrong})
        with self.service.store.edit() as d:
            d["rooms"][room]["icon"] = "raumschiff"   # from a later version: by its name
        self.assertIsNone(icon())


class AllLampsTest(Web, test_light.Base):
    """„Alle Lampen“: the FLOALT burns, the Innr and the Hue are off."""

    def last(self) -> dict:
        return {lamp: (self.sets(lamp) or [None])[-1] for lamp in (FLOALT, INNR, HUE)}

    def test_all_on_and_off(self):
        self.place(FLOALT, self.wohn)   # with a room or without: all of them
        self.service.set_light_level(INNR, {"level": 40})
        self.assertEqual(self.service.set_all_lights({"on": True}), {"message": "Alle Lampen sind an."})
        self.assertEqual(self.last(), {FLOALT: {"state": "ON"}, INNR: {"state": "ON", "brightness": 102}, HUE: {"state": "ON"}})
        self.assertEqual(self.service.set_all_lights({"on": False}), {"message": "Alle Lampen sind aus."})
        self.assertEqual({x["state"] for x in self.lamps().values()}, {"OFF"})
        self.assertEqual(self.sets(test_light.PLUG), [])   # a plug is no lamp

    def test_the_four_buttons(self):
        self.assertEqual(self.service.set_all_lights({"scene": "abend"}), {"message": "„Abend“: Alle Lampen sind an."})
        self.assertEqual(self.last(), dict.fromkeys((FLOALT, INNR, HUE), {"state": "ON", "color_temp": 370, "brightness": 89}))
        self.assertEqual({(x["state"], x["brightness"], x["kelvin"]) for x in self.lamps().values()}, {("ON", 35, 2700)})
        self.service.set_all_lights({"scene": "essen"})
        self.assertEqual({(x["state"], x["brightness"], x["kelvin"]) for x in self.lamps().values()}, {("ON", 65, 2700)})
        self.service.set_all_lights({"scene": "hell"})
        self.assertEqual({(x["state"], x["brightness"], x["kelvin"]) for x in self.lamps().values()}, {("ON", 100, 4000)})
        self.assertEqual(self.service.set_all_lights({"scene": "schlafen"}), {"message": "„Schlafen“: Alle Lampen sind aus."})
        self.assertEqual(self.last(), dict.fromkeys((FLOALT, INNR, HUE), {"state": "OFF"}))

    def test_the_ring_dims_what_is_on(self):
        self.assertEqual(self.service.set_all_lights({"brightness": 50}), {"message": "Helligkeit 50 %."})
        self.assertEqual(self.last(), {FLOALT: {"brightness": 127}, INNR: None, HUE: None})   # what is off stays off
        self.service.set_all_lights({"on": False})
        self.service.set_all_lights({"brightness": 20})   # nothing on: then every lamp goes on with it
        self.assertEqual(self.last(), dict.fromkeys((FLOALT, INNR, HUE), {"state": "ON", "brightness": 51}))

    def test_each_lamp_as_far_as_it_can(self):
        real = self.service._light_list
        plain = {"dim": False, "kelvins": None, "colors": [], "brightness": None}   # the Innr: only on and off

        def lamps(*args, **kw):
            return [{**x, **plain} if x["id"] == INNR else x for x in real(*args, **kw)]
        with mock.patch.object(self.service, "_light_list", side_effect=lamps):
            self.service.set_all_lights({"scene": "abend"})
            self.assertEqual(self.last()[INNR], {"state": "ON"})
            self.service.set_all_lights({"brightness": 60})
            self.assertEqual((self.last()[FLOALT], self.last()[INNR]), ({"brightness": 152}, {"state": "ON"}))   # unasked
            self.service.set_all_lights({"on": False})
            self.service.switch_light(INNR, {"on": True})
            with self.assertRaises(ActionError) as caught:
                self.service.set_all_lights({"brightness": 60})   # the only one that is on
        self.assertEqual((str(caught.exception), caught.exception.status),
                         ("Die Lampen, die an sind, lassen sich nicht dimmen.", 409))

    @mock.patch("heizapp.service.LIGHT_ANSWER", 0.4)
    def test_lamps_without_power(self):
        self.z2m.asleep.add(HUE)
        answer = self.service.set_all_lights({"on": True})
        self.assertEqual((answer["warning"], answer["fix"]), (True, "zigbee-restart"))
        self.assertIn("Alle Lampen sind an – aber „Lampe 00F3“ hat nicht geantwortet.", answer["message"])
        sent = len(self.sets(HUE))
        self.assertEqual(self.service.set_all_lights({"scene": "abend"}), {"message": "„Abend“: Alle Lampen sind an."})
        self.assertEqual(len(self.sets(HUE)), sent)   # it did not answer: left out, nobody waits for it
        self.z2m.asleep |= {FLOALT, INNR}
        with self.assertRaises(ActionError) as caught:
            self.service.set_all_lights({"on": False})
        self.assertEqual(caught.exception.status, 504)
        with self.assertRaises(ActionError) as caught:
            self.service.set_all_lights({"on": False})   # now it is known of all of them
        self.assertEqual((str(caught.exception), caught.exception.status),
                         ("Keine Lampe antwortet. Ist der Lichtschalter an der Wand an?", 409))
        with mock.patch.object(self.service, "_light_list", return_value=[]), self.assertRaises(ActionError) as caught:
            self.service.set_all_lights({"on": True})
        self.assertEqual(str(caught.exception), "HoLiTherm kennt noch keine Lampe.")

    def test_exactly_one_wish(self):
        for wrong in ({}, {"on": True, "scene": "abend"}, {"on": "ja"}, {"brightness": 0}, {"brightness": 101},
                      {"brightness": 20.5}, {"brightness": True}, {"brightness": "50"}, {"scene": "disco"}, {"scene": ["abend"]}):
            with self.assertRaises((ValueError, ActionError), msg=wrong):
                self.service.set_all_lights(wrong)
        self.assertEqual(self.last(), {FLOALT: None, INNR: None, HUE: None})

    def test_without_pin_and_without_a_word_in_the_protocol(self):
        self.serve(self.service)
        self.ask("PUT", "/api/setup/pin", {"pin": "1234"})
        with self.assertLogs("heizapp", level=logging.DEBUG) as said:
            status, answer = self.ask("POST", "/api/lights/all", {"scene": "abend"})
        self.assertEqual((status, json.loads(answer)["message"]), (200, "„Abend“: Alle Lampen sind an."))
        self.assertEqual([r.getMessage() for r in said.records if r.levelno >= logging.INFO], [])


class AllLampsMotionTest(test_motion.Base):
    """„Alle Lampen“ and „Licht bei Bewegung“: off by hand is off by hand, and only brighter is not „by hand“."""

    def test_switched_off_waits_the_pause(self):
        self.on(pause=1)
        self.on(self.wohn, pause=1)
        self.move(test_motion.SML)
        self.assertTrue(self.motion()["auto"])
        self.service.set_all_lights({"brightness": 40})   # only darker: the motion's light all the same
        self.assertTrue(self.motion()["auto"])
        self.service.set_all_lights({"scene": "schlafen"})
        for room in (self.flur, self.wohn):   # every room that has a lamp
            self.assertFalse(self.motion(room)["auto"])
            self.assertIsNotNone(self.motion(room)["pause_until"])
        count = len(self.sets(FLOALT))
        self.move(test_motion.SML, False)
        self.move(test_motion.SML)   # still awake: it stays dark
        self.assertEqual(len(self.sets(FLOALT)), count)

    def test_switched_on_stays_on(self):
        self.on()
        self.service.set_all_lights({"scene": "abend"})
        self.move(test_motion.SML)
        self.move(test_motion.SML, False)
        self.tick(11 * 60)
        self.assertEqual(self.lamps()[FLOALT], "ON")


class SilentTest(Web, test_wifi_plug.Base):
    """„Keine Antwort“: a heater that has said nothing for five minutes – until someone taps „OK“, or it answers again."""

    def silent(self, ident=SECOND) -> bool:
        return self.heater(ident)["silent"]

    def later(self, seconds: float) -> None:
        self.service._entry(SECOND).offline_since -= seconds

    def fall_silent(self) -> None:
        self.fakes[1].online = False
        self.polls()
        self.assertFalse(self.silent())   # one missed answer is nothing
        self.later(SILENT_AFTER)

    def test_until_ok(self):
        self.assertFalse(self.silent())
        self.fall_silent()
        self.assertTrue(self.silent())
        self.assertFalse(self.silent(AERO))
        self.service.silent_ok(SECOND)
        self.polls()
        self.assertFalse(self.silent())
        self.service = self.new_service()   # the Pi starts again: still not named
        self.polls()
        self.later(SILENT_AFTER)
        self.assertFalse(self.heater(SECOND)["online"])
        self.assertFalse(self.silent())
        self.fakes[1].online = True   # it answers – and falls silent once more: that is news
        self.polls()
        self.assertNotIn("silent_ok", self.service.store.data["heaters"][SECOND])
        self.fall_silent()
        self.assertTrue(self.silent())

    def test_ok_on_one_that_answers_keeps_nothing(self):
        self.service.silent_ok(AERO)
        self.assertNotIn("silent_ok", self.service.store.data["heaters"].get(AERO, {}))

    def test_residents_tap_ok_without_pin(self):
        self.serve(self.service)
        self.ask("PUT", "/api/setup/pin", {"pin": "1234"})
        self.fall_silent()
        self.assertEqual(self.ask("POST", f"/api/heaters/{SECOND}/silent-ok")[0], 200)
        self.assertFalse(self.silent())
        self.assertEqual(self.ask("POST", "/api/heaters/99999999/silent-ok")[0], 404)


class PowerCurveTest(Web, test_wifi_plug.Base):
    """„Strom“ on the start picture: all plugs that measure together, in quarter hours."""
    NOW = datetime(2026, 11, 26, 14, 7)   # local wall-clock time, as Service.now() gives it

    def setUp(self):
        super().setUp()
        self.service._clock_trusted = True
        self.adopt()
        self.adopt(test_wifi_plug.SPARE)

    def fill(self, ident: str, wh: float, first: datetime, last: datetime) -> None:
        """Every quarter hour from first to last wh more on the meter."""
        rec, t, end, meter = self.service.energy, self.service._stamp(first), self.service._stamp(last), 1000.0
        rec.sample(t, [{"id": ident, "at": t, "wh": meter, "w": None}])
        while t < end:
            t, meter = t + energy.SLOT, meter + wh
            rec.sample(t, [{"id": ident, "at": t, "wh": meter, "w": None}])
        rec.flush()

    def curve(self) -> dict:
        with mock.patch("heizapp.service.time.time", return_value=self.service._stamp(self.NOW)), \
                mock.patch.object(type(self.service), "now", return_value=self.NOW):
            return self.service.power_curve()

    def test_all_plugs_together(self):
        self.fill(test_wifi_plug.PLUG, 10, datetime(2026, 11, 25, 12), datetime(2026, 11, 26, 14))
        self.fill(test_wifi_plug.SPARE, 50, datetime(2026, 11, 26, 13), datetime(2026, 11, 26, 14))
        self.fill("shellyplugmg3-aabbccdd0009", 900, datetime(2026, 11, 26, 13), datetime(2026, 11, 26, 14))   # not in the app
        got, now = self.curve(), self.service._stamp(self.NOW)
        self.assertEqual((got["slot"], got["now"]), (energy.SLOT, now))
        times = [p["t"] for p in got["points"]]
        self.assertEqual(times, sorted(times))
        self.assertEqual((times[0], times[-1]), (self.service._stamp(datetime(2026, 11, 25, 14)),   # 24 hours, whole quarters
                                                 self.service._stamp(datetime(2026, 11, 26, 13, 45))))
        self.assertEqual({p["w"] for p in got["points"][:-4]}, {40})   # 10 Wh in a quarter hour: 40 W
        self.assertEqual([p["w"] for p in got["points"][-4:]], [240] * 4)
        self.assertEqual(got["today_wh"], 14 * 4 * 10 + 4 * 50)   # since midnight

    def test_no_plug_twice(self):
        """A plug that is there over WLAN and over Matter („twin“) counts once, one that does not measure not at all."""
        for ident in (test_wifi_plug.PLUG, test_wifi_plug.SPARE):
            self.fill(ident, 10, datetime(2026, 11, 26, 13), datetime(2026, 11, 26, 14))
        for change in ({"twin": test_wifi_plug.PLUG}, {"meter": False}):
            plugs = [{**p, **(change if p["id"] == test_wifi_plug.SPARE else {})}
                     for p in self.service._plug_list(self.service.store.snapshot())]
            with mock.patch.object(self.service, "_plug_list", return_value=plugs):
                got = self.curve()
            self.assertEqual(({p["w"] for p in got["points"]}, got["today_wh"]), ({40}, 40.0), change)

    def test_nothing_measured_yet(self):
        got = self.curve()
        self.assertEqual((got["points"], got["today_wh"]), ([], None))

    def test_for_everyone(self):
        self.serve(self.service)
        self.ask("PUT", "/api/setup/pin", {"pin": "1234"})
        status, answer = self.ask("GET", "/api/power/curve")
        self.assertEqual((status, json.loads(answer)["points"]), (200, []))


class PanelFileTest(unittest.TestCase):
    """web/panel.js and web/panel.css say the same as the server – and what stands on a card can be read in every colour."""

    @staticmethod
    def rows(name: str) -> list[tuple]:
        """A list like const NAME = [["a", "b"], …]; of panel.js."""
        text = re.search(rf"^const {name} = \[(.*?)\];", PANEL, re.M | re.S)[1]
        return [tuple(re.findall(r'"([^"]*)"|\b(\d+)\b', row)) for row in re.findall(r"\[([^\[\]]*)\]", text)]

    @classmethod
    def words(cls, name: str) -> list[list[str]]:
        return [[a or b for a, b in row] for row in cls.rows(name)]

    def test_the_same_as_the_server(self):
        self.assertEqual(self.words("START_COLORS"), [[k, v] for k, v in Service.START_COLORS.items()])
        self.assertEqual([[i, word, level] for i, _, word, level in self.words("SCENES")],
                         [[i, word, str(level or 0)] for i, (word, level, _) in Service.LIGHT_SCENES.items()])
        self.assertEqual([i for i, _ in self.words("ROOM_SIGNS")], list(Service.ROOM_ICONS))
        named = set(re.findall(r'data-start="(\w+)"', (ROOT / "web" / "index.html").read_text(encoding="utf-8")))
        self.assertEqual(named, {next(iter(Service.START_COLORS))})   # the server replaces exactly this

    def test_every_sign_is_drawn(self):
        signs = re.search(r"^const SIGNS = \{(.*?)^\};", PANEL, re.M | re.S)[1]
        drawn = re.findall(r"^  (\w+): '", signs, re.M)
        self.assertEqual(len(drawn), len(set(drawn)))
        rest = PANEL.replace(signs, "")
        asked = set(re.findall(r'\bsign\("(\w+)"\)', rest)) | set(re.findall(r'sign: "(\w+)"', rest))
        asked |= {row[0] for row in self.words("ROOM_SIGNS")} | {row[1] for row in self.words("SCENES")}
        asked |= set(re.findall(r'\["(\w+)", /', rest))   # guessed from the name of a room
        self.assertEqual(asked - set(drawn), set())
        self.assertEqual([x for x in drawn if f'"{x}"' not in rest], [])   # … and none is left over

    def colours(self, key: str) -> dict:
        names = {}
        for block in (".pn, .start-pic", f".pn.{key}, .start-pic.{key}", ".pn"):
            for selector, rules in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
                if selector.strip() == block:
                    names.update(re.findall(r"--([\w-]+):\s*([^;]+);", rules))
        return names

    def test_everything_can_be_read(self):
        """The cards let the ground through: checked where it is brightest – the light in full over the colour of the top."""
        def rgba(text):
            return number(re.sub(r"(?<=[ (])\.", "0.", text))
        for key in Service.START_COLORS:
            c = self.colours(key)
            grounds = [over(rgba(c[light]), number(c[g])) for light in ("l1", "l2", "l3") for g in ("g1", "g2", "g3", "g4")]
            for ground in grounds:
                card, dock = over(rgba(c["card"]), ground), over(rgba(c["dock"]), ground)
                white = number("#ffffff")
                for what, colour, on, least in (("weiß", white, card, 7),
                                                ("kleiner Text", over(rgba(c["soft"]), card), card, 5.5),
                                                ("Leiste", white, dock, 12), ("Heizt", number(c["heat"]), card, 3),
                                                ("Lampe", number(c["lit"]), card, 4.5)):
                    self.assertGreaterEqual(contrast(colour, on), least, f"{key}: {what}")
            for name in ("ok", "hint", "bad", "heat"):   # the messages and the button that is on
                self.assertGreaterEqual(contrast(number(c[f"on-{name}"]), number(c[name])), 7, name)

    def test_old_tablets(self):
        """What an iPad with iPadOS 13 or 14 does not know must not be needed – gaps between things only in a grid."""
        for new in (":has(", ":is(", ":where(", "color-mix(", "oklch(", "inset:", "dvh", "svh", "aspect-ratio", "@container"):
            self.assertNotIn(new, CSS)
        for selector, rules in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
            if re.search(r"display: (inline-)?flex", rules):
                self.assertNotRegex(rules, r"\bgap:", selector.strip())
        self.assertNotRegex(PANEL, r"\.at\(|\.replaceAll\(|structuredClone|\?\?=|\|\|=|&&=")

    def test_it_can_stand_still(self):
        calm = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\}\s*\}", CSS)[1]
        self.assertIn("animation: none !important; transition: none !important;", calm)
        self.assertIn(".still .pn-cols *", CSS)   # a tablet on the wall nobody has touched for ten minutes
        moves = set(re.findall(r"@keyframes ([\w-]+)", CSS))
        self.assertEqual(moves, set(re.findall(r"animation: ([\w-]+)", CSS)) - {"none"})

    def test_no_name_twice(self):
        """looks.js, panel.js and app.js share one scope: of two functions with one name the first is gone without a word –
        as clockText was from 0.4.24 to 0.5.31, and „aus um 21:14 Uhr“ was „–“."""
        names = {}
        for file in ("looks.js", "panel.js", "app.js"):
            for line in (ROOT / "web" / file).read_text(encoding="utf-8").splitlines():
                found = re.match(r"(?:async )?function\*? (\w+)|(?:const|let|var) (.+)", line)
                if found:
                    for name in [found[1]] if found[1] else re.findall(r"(?:^|, )(\w+) =(?!=)", found[2]):
                        names.setdefault(name, []).append(file)
        self.assertGreater(len(names), 500)
        self.assertEqual({n: files for n, files in names.items() if len(files) > 1}, {})

    def test_what_style_css_says_does_not_reach_it(self):
        """A rule of style.css for a class the start picture uses too would change it unseen – as „.hint“ moved its chips."""
        page = PANEL[:PANEL.index("// ------------------------------------------------------------------ Einrichtung")]
        used = {word for names in re.findall(r'class="([^"]*)"', page) for word in re.sub(r"\$\{[^}]*\}?", " ", names).split()}
        used |= {a or b for a, b in re.findall(r'classList\.\w+\("([\w-]+)"|tone: "(\w+)"', page)}
        used |= set(re.findall(r"(\w+):", re.search(r"const classes = \{(.*?)\};", page, re.S)[1]))
        self.assertTrue({"pn-news", "arc", "knob", "still", "warming", "locked"} <= used, used)
        alone = set(re.findall(r"(?:^|[},])\s*\.([a-z][\w-]*)\s*(?=[,{])", STYLE))   # wherever it stands
        self.assertGreater(len(alone), 200)
        self.assertEqual(used & alone, {"cam-card", "cam-screen", "cam-say"})   # the camera's card is that of „Video“


if __name__ == "__main__":
    unittest.main()
