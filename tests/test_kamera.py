"""Tests for the cameras (0.5.25): the address as the camera's app shows it – or only its IP (0.5.26) –, taking a camera in, its
live picture on the way to the browser, also without a tap („Vorschaubild“, 0.5.31), who may see it, and that name and password
of a camera never leave kameras.json.

The camera program is played by tests/fake_go2rtc.py: no real camera, no video, no network. Setting the program up on the
Pi: tests/test_kamera_setup.py.
"""
from __future__ import annotations

import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from datetime import datetime
from itertools import islice
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_go2rtc import G100, HEAD, Camera, FakeGo2rtc, head, part, picture  # noqa: E402
from heizapp import kamera, logs, server  # noqa: E402
from heizapp.kamera import (EXAMPLE, LOGINS, NO_MORE, NO_PICTURE, NOT_FOUND, PREVIEW_OFF, USUAL_PATHS, Address,  # noqa: E402
                            Cameras, Program, parse_address)
from heizapp.remote import Remote  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.support import Support  # noqa: E402

PLACE, OTHER = "192.168.1.60:8554", "192.168.1.61:554"      # a camera like the Aqara G100 and one of another maker
SECRET = "Geheim-7f"                                         # the other one's password
FIRST = f"rtsp://123:456@{PLACE}/ch1"                        # as the Aqara app shows it
SECOND = f"rtsp://{OTHER}/live/main"
AFAR = "100.101.102.103"                                     # the Pi's address at Tailscale


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("timed out")


REFUSED = ("Die Kamera nimmt Benutzername und Passwort nicht an. Beides steht in ihrer App, meist dort, wo man RTSP "
           "einschaltet.")
MISSING = "Die Kamera verlangt Benutzername und Passwort. Beides steht in ihrer App, meist dort, wo man RTSP einschaltet."
CLOSED = "Das Gerät mit dieser Adresse gibt kein Kamerabild heraus. Ist „RTSP“ in der App der Kamera eingeschaltet?"
NOTHING_THERE = ("Unter dieser Adresse antwortet nichts. Ist die Kamera eingesteckt und im WLAN – und hat sie noch diese "
                 "Adresse?")
STOPPED = "Das Kamera-Programm läuft gerade nicht. Bitte unter Einrichtung › Verbindungen › Kameras nachsehen."
SILENT = "Unter dieser Adresse antwortet nichts. Ist die Kamera eingesteckt und im WLAN – und hat sie noch diese Adresse?"
H265 = ("Die Kamera schickt ihr Bild in H.265 – HoLiTherm braucht H.264. Oft lässt sich das in der App der Kamera umstellen, "
        "oder ihr zweites, kleineres Bild ist in H.264.")


class AddressTest(unittest.TestCase):
    def places(self, *entered, **known):
        return [(where.port, where.path) for where in parse_address(*entered, **known)]

    def test_only_the_ip(self):
        """What the Aqara G100 has comes first, then what other makers use."""
        usual = [(554, path) for path in USUAL_PATHS]
        self.assertEqual(set(USUAL_PATHS), {
            "stream2", "Preview_01_sub", "h264Preview_01_sub", "Streaming/Channels/102", "cam/realmonitor?channel=1&subtype=1",
            "12", "livestream/12", "live0", ""})
        self.assertEqual(self.places(" 192.168.1.60 "), [(8554, "ch2"), *usual])
        self.assertEqual(self.places("rtsp://192.168.1.60/"), [(8554, "ch2"), *usual])
        self.assertEqual(self.places("192.168.1.60:8554"), [(8554, "ch2")])
        self.assertEqual(self.places("192.168.1.60:554"), usual)
        self.assertEqual(self.places("192.168.1.60:8080"), [(8080, path) for path in USUAL_PATHS])
        for where in parse_address("192.168.1.60", "eva", SECRET):
            self.assertEqual((where.host, where.user, where.password), ("192.168.1.60", "eva", SECRET))

    def test_from_the_aqara_app(self):
        """Whichever of its three pictures is entered: the middle one, and nowhere else."""
        for path in ("/ch1", "/ch2", "/ch3", "/CH1", "/ch1/", "/", ""):
            self.assertEqual(parse_address(f"  rtsp://123:456@{PLACE}{path}\n"),
                             [Address("192.168.1.60", 8554, "ch2", "123", "456")], path)
        self.assertEqual(self.places(f"RTSP://{PLACE}/ch4"), [(8554, "ch4")])
        self.assertEqual(self.places("rtsp://192.168.1.60:554/ch1"), [(554, "ch1")])   # at another port it is another maker
        self.assertEqual(self.places("rtsp://192.168.1.60/ch1"), [(554, "ch1"), (8554, "ch2")])   # it names no port

    def test_other_makers(self):
        self.assertEqual(self.places("192.168.1.61/live/main?channel=1&subtype=1"),
                         [(554, "live/main?channel=1&subtype=1"), (8554, "live/main?channel=1&subtype=1")])
        self.assertEqual(parse_address("rtsp://Kamera-Garten.fritz.box:8080/x"),
                         [Address("kamera-garten.fritz.box", 8080, "x")])

    def test_name_and_password(self):
        """In the address – some apps write special characters as they are, others as %40 – or in fields of their own."""
        for text, user, password, login in (
                ("rtsp://eva:a%40b%3Ac@192.168.1.61/x", None, None, ("eva", "a@b:c")),
                ("rtsp://eva:a@b:c@192.168.1.61/x", "", " ", ("eva", "a@b:c")),
                ("rtsp://192.168.1.61/x", " eva ", "a@b:c", ("eva", "a@b:c")),
                ("rtsp://alt:falsch@192.168.1.61/x", "eva", "neu", ("eva", "neu")),
                ("rtsp://eva@192.168.1.61/x", None, "nur hier", ("eva", "nur hier")),
                ("rtsp://192.168.1.61/x", None, None, ("", ""))):
            for where in parse_address(text, user, password):
                self.assertEqual((where.host, where.path, where.user, where.password), ("192.168.1.61", "x", *login), text)
        self.assertEqual(Address("x", 8554, "ch2", "eva", "a@b:c/ü").source("192.168.1.61"),
                         "rtsp://eva:a%40b%3Ac%2F%C3%BC@192.168.1.61:8554/ch2#media=video#backchannel=0")
        self.assertEqual(Address("x", 554, "y").source("192.168.1.61"),
                         "rtsp://192.168.1.61:554/y#media=video#backchannel=0")

    def test_a_camera_the_app_knows(self):
        """„Ändern …“: what is not entered stays as it was."""
        known = Address("192.168.1.61", 554, "live/main", "eva", SECRET)
        moved = parse_address("192.168.1.77", "", None, known)
        self.assertEqual(moved[0], Address("192.168.1.77", 554, "live/main", "eva", SECRET))
        self.assertEqual([(where.port, where.path) for where in moved[1:]], self.places("192.168.1.77"))
        self.assertEqual({(where.user, where.password) for where in moved}, {("eva", SECRET)})
        self.assertEqual(parse_address("192.168.1.61", None, "neu", known)[0],
                         Address("192.168.1.61", 554, "live/main", "eva", "neu"))
        self.assertEqual(parse_address("rtsp://neu:x@192.168.1.61:554/y", None, None, known),
                         [Address("192.168.1.61", 554, "y", "neu", "x")])
        aqara = Address("192.168.1.60", 8554, "ch2", "123", "456")
        self.assertEqual(self.places("192.168.1.77", known=aqara), self.places("192.168.1.77"))   # nothing twice

    def test_never_shown(self):
        where = parse_address(f"rtsp://eva:{SECRET}@{OTHER}/x")
        for text in (repr(where), str(where), f"{where[0]}", "%s" % where[0]):
            self.assertNotIn(SECRET, text)
            self.assertNotIn("eva", text)

    def test_what_is_none(self):
        wrong = f"Diese Adresse kann HoLiTherm nicht lesen. Es reicht die IP der Kamera, zum Beispiel {EXAMPLE}"
        none = "Bitte die IP-Adresse der Kamera eingeben."
        for text, words in (
                ("", none), (None, none), ("  \n", none),
                ("192.168.1", wrong), ("192.168.1.600", wrong), ("192.168.1.60.5", wrong), ("192,168,1,60", wrong),
                ("http://192.168.1.60/ch1", wrong), ("rtsps://192.168.1.60/ch1", wrong), ("rtsp://", wrong),
                ("rtsp:///ch1", wrong), ("rtsp://192.168.1.60:0/x", wrong),
                ("rtsp://192.168.1.60:70000/x", wrong), ("rtsp://192.168.1.60:x/ch1", wrong), ("rtsp://eine Kamera/x", wrong),
                ("rtsp://192.168.1.60/x y", wrong), ("rtsp://192.168.1.60/x#audio", wrong), ("rtsp://[fe80::1]/x", wrong),
                ("rtsp://192.168.1.60/x\nHost: y", wrong), ("rtsp://192.168.1.60/" + "x" * 500, wrong),
                ("rtsp://a:b%0Ac@192.168.1.60/x",
                 "Benutzername oder Passwort der Kamera enthält Zeichen, die es dort nicht gibt.")):
            with self.assertRaises(ActionError) as caught:
                parse_address(text)
            self.assertEqual((str(caught.exception), caught.exception.status), (words, 400), text)
        for values in ((1,), (["x"],), (FIRST, 5), (FIRST, None, {"a": 1})):
            with self.assertRaises(ActionError) as caught:
                parse_address(*values)
            self.assertEqual(str(caught.exception), "Ungültige Anfrage.")


class Base(unittest.TestCase):
    """An app with a Diele and a Keller, the camera program – and two cameras in the home network, none of them in the app."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="/tmp")).resolve()   # a socket's name may have about 100 characters
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.program = FakeGo2rtc(self.tmp / "run")
        self.first, self.second = Camera(), Camera(login=("eva", SECRET))
        self.program.cameras = {f"{PLACE}/ch2": self.first, f"{OTHER}/live/main": self.second}
        self.program.start()
        self.addCleanup(self.program.stop)
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.diele = self.service.create_room({"name": "Diele"})["id"]
        self.keller = self.service.create_room({"name": "Keller"})["id"]
        self.remote = Remote(None)
        self.cameras = self.make_cameras()
        self.service.attach_cameras(self.cameras)

    def make_cameras(self) -> Cameras:
        """As at a start of the app."""
        cameras = Cameras(self.service.store, Program(self.tmp / "run"), self.remote)
        cameras.first_picture, cameras.silence = 0.3, 0.3
        return cameras

    def add(self, address=FIRST, user=None, password=None) -> str:
        return self.cameras.add({"address": address, "user": user, "password": password})["camera"]

    def refused(self, words, status, call, *args):
        with self.assertRaises(ActionError) as caught:
            call(*args)
        self.assertEqual((str(caught.exception), caught.exception.status), (words, status))

    def shown(self):
        return self.service.state()["cameras"]

    def kept(self):
        return json.loads((self.tmp / LOGINS).read_text())["cameras"]


class SetupTest(Base):
    """Geräte › Kameras and „+ Gerät hinzufügen“ › Kamera."""

    def test_taken_in(self):
        with self.assertLogs("heizapp", "DEBUG") as said:
            answer = self.cameras.add({"address": FIRST})
            second = self.cameras.add({"address": SECOND, "user": "eva", "password": SECRET})
        self.assertEqual({k: v for k, v in answer.items() if k != "camera"},
                         {"name": "Kamera", "message": "Das Bild der Kamera kommt an."})
        self.assertEqual(self.shown(), [
            {"id": answer["camera"], "name": "Kamera", "host": "192.168.1.60", "room": None, "preview": False, "problem": None},
            {"id": second["camera"], "name": "Kamera 2", "host": "192.168.1.61", "room": None, "preview": False,
             "problem": None}])
        # only the picture was asked for, of the middle channel; what it was asked for goes at once
        self.assertEqual([source for _name, source in self.program.told],
                         [f"rtsp://123:456@{PLACE}/ch2#media=video#backchannel=0",
                          f"rtsp://eva:{SECRET}@{OTHER}/live/main#media=video#backchannel=0"])
        self.assertEqual((self.program.streams, self.program.agents), ({}, {"HoLiTherm"}))
        until(lambda: self.program.viewers == 0)
        # the login is in one file, for the app alone
        self.assertEqual((self.tmp / LOGINS).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.kept()[second["camera"]],
                         {"host": "192.168.1.61", "port": 554, "path": "live/main", "user": "eva", "password": SECRET})
        for text in ((self.tmp / "data.json").read_text(), json.dumps(self.service.state()), "\n".join(said.output)):
            for secret in (SECRET, "123:456", "eva"):
                self.assertNotIn(secret, text)
        self.assertEqual(sorted(p.name for p in self.tmp.glob("*kameras*")), [LOGINS])   # no half-written one left

    def test_only_one_with_a_picture(self):
        """What the program says becomes a sentence that helps – and the camera is not taken in."""
        place = "192.168.1.60:8554/ch2"
        for camera, words in (
                (Camera(login=("123", "999")), REFUSED),
                (Camera(error="codecs not matched: video:H265 => video:H264"), H265),
                (Camera(error="codecs not matched: video:JPEG => video:H264"),
                 "Unter dieser Adresse kommt kein Bild, das HoLiTherm zeigen kann (H.264)."),
                (Camera(error="dial tcp {place}: i/o timeout"), SILENT),
                (Camera(error="streams: reconnecting"),
                 "Die Verbindung zur Kamera ist gerade abgerissen. Bitte in einer Minute noch einmal."),
                (Camera(pictures=0), NO_PICTURE), (Camera(error="something new"), NO_PICTURE)):
            self.program.cameras[place] = camera
            with self.assertLogs("heizapp", "WARNING") as said:
                self.refused(words, 502, self.cameras.add, {"address": FIRST})
            self.assertNotIn("123", "\n".join(said.output))
            until(lambda: self.program.viewers == 0)
        self.assertIn("unbekannte Meldung „streams: something new“", "\n".join(said.output))   # for the protocol
        with self.assertLogs("heizapp", "WARNING"):
            self.refused(MISSING, 502, self.cameras.add, {"address": SECOND})
            self.refused("Die Kamera kennt den hinteren Teil der Adresse nicht. Bitte noch einmal mit der App der Kamera "
                         "vergleichen.", 502, self.cameras.add, {"address": f"rtsp://eva:{SECRET}@{OTHER}/live"})
            self.refused(CLOSED, 502, self.cameras.add, {"address": "rtsp://1:2@192.168.1.62:8554/ch1"})
            self.program.gone.add("192.168.1.62")
            self.refused(SILENT, 502, self.cameras.add, {"address": "rtsp://1:2@192.168.1.62:8554/ch1"})
        self.assertEqual((self.shown(), self.program.streams, (self.tmp / LOGINS).exists()), ([], {}, False))

    def tried(self):
        """Where the app has looked since the last time it was asked: port and path."""
        places = [urlsplit(source.partition("#")[0]) for _name, source in self.program.told]
        self.program.told.clear()
        return [f"{place.port}{place.path}" + (f"?{place.query}" if place.query else "") for place in places]

    def test_only_the_ip(self):
        """The camera's IP and its login are enough: the app looks for the picture itself."""
        camera_id = self.add("192.168.1.60", "123", "456")
        self.assertEqual(self.tried(), ["8554/ch2"])
        self.assertEqual(self.kept()[camera_id],
                         {"host": "192.168.1.60", "port": 8554, "path": "ch2", "user": "123", "password": "456"})
        self.refused("Diese Kamera ist schon in der App: Kamera.", 409, self.cameras.add, {"address": "192.168.1.60"})
        self.cameras.remove(camera_id)
        self.program.cameras = {}
        for number, path in enumerate(USUAL_PATHS, 1):   # another maker's, at the usual port
            self.program.cameras = {f"{OTHER}/{path}": Camera(login=("eva", SECRET), login_first=number % 2 == 0)}
            with self.assertLogs("heizapp", "DEBUG") as said:
                camera_id = self.add("192.168.1.61", "eva", SECRET)
            self.assertEqual(self.tried(), ["8554/ch2", *(f"554/{usual}" for usual in USUAL_PATHS[:number])])
            self.assertEqual((self.kept()[camera_id]["port"], self.kept()[camera_id]["path"]), (554, path))
            self.assertTrue(said.output[-1].endswith(":Kamera 192.168.1.61 ist jetzt in der App (Anschluss 554)"), said.output)
            self.assertEqual(self.program.streams, {})   # what was only tried is forgotten
            self.refused("Diese Kamera ist schon in der App: Kamera.", 409, self.cameras.add, {"address": "192.168.1.61"})
            self.cameras.live(camera_id, None).close()
            self.cameras.remove(camera_id)
            self.program.told.clear()

    def test_only_the_ip_and_no_picture(self):
        """The sentence that helps most: of the place that came nearest to a picture."""
        ip, usual = {"address": "192.168.1.61", "user": "eva", "password": SECRET}, [f"554/{path}" for path in USUAL_PATHS]
        with self.assertLogs("heizapp", "WARNING") as said:
            self.refused(NOT_FOUND, 502, self.cameras.add, ip)                    # it has its picture at /live/main
            self.assertEqual(self.tried(), ["8554/ch2", *usual])
            self.refused(REFUSED, 502, self.cameras.add, {**ip, "password": "x"})   # one try only: some cameras lock up
            self.assertEqual(self.tried(), ["8554/ch2", usual[0]])
            self.refused(MISSING, 502, self.cameras.add, {"address": "192.168.1.61"})
            self.assertEqual(self.tried(), ["8554/ch2", usual[0]])
            self.refused(MISSING, 502, self.cameras.add, {"address": "192.168.1.60"})
            self.assertEqual(self.tried(), ["8554/ch2"])
            self.refused(CLOSED, 502, self.cameras.add, {"address": "192.168.1.62"})
            self.assertEqual(self.tried(), ["8554/ch2", usual[0]])   # a port that is closed is so for every path
            self.program.gone.add("192.168.1.62")
            self.refused(SILENT, 502, self.cameras.add, {"address": "192.168.1.62"})
            self.assertEqual(self.tried(), ["8554/ch2", usual[0]])   # … and each of them takes three to five seconds
            self.program.cameras = {f"{PLACE}/ch2": Camera(error="dial tcp {place}: i/o timeout")}
            self.refused(CLOSED, 502, self.cameras.add, {"address": "192.168.1.60", "user": "123", "password": "456"})
            self.program.cameras = {f"{PLACE}/live": Camera(None)}
            self.refused(NOT_FOUND, 502, self.cameras.add, {"address": "192.168.1.60"})   # … although nothing is at 554
            self.program.cameras = {f"{OTHER}/stream2": Camera(None, error="codecs not matched: video:H265 => video:H264"),
                                    f"{OTHER}/live0": Camera(None)}
            self.program.told.clear()
            self.refused(H265, 502, self.cameras.add, ip)
            self.assertEqual(self.tried(), ["8554/ch2", "554/stream2"])
        self.assertIn(f"Kamera 192.168.1.61: kein Bild nach {1 + len(usual)} Versuch(en)", said.output[0])
        self.assertNotIn(SECRET, "\n".join(said.output))
        self.assertEqual((self.shown(), self.program.streams, (self.tmp / LOGINS).exists()), ([], {}, False))

    def test_only_at_home(self):
        """Nothing outside the home network is ever asked for a picture – and nothing on the Pi itself."""
        outside = "Das ist keine Adresse im Heimnetz. HoLiTherm zeigt nur Kameras, die zu Hause im selben Netz sind."
        for host in ("8.8.8.8", "127.0.0.1", "169.254.1.5", "100.64.0.7", "0.0.0.0"):
            self.refused(outside, 400, self.cameras.add, {"address": f"rtsp://{host}/x"})
        with mock.patch.object(kamera.socket, "gethostbyname", side_effect=OSError("unbekannt")):
            self.refused("„kamera.fritz.box“ ist im Heimnetz nicht zu finden. Ist die Kamera eingesteckt und im WLAN?", 502,
                         self.cameras.add, {"address": "rtsp://kamera.fritz.box/x"})
        with mock.patch.object(kamera.socket, "gethostbyname", return_value="93.184.215.14"):
            self.refused(outside, 400, self.cameras.add, {"address": "rtsp://kamera.example/x"})
        self.assertEqual(self.program.told, [])
        with mock.patch.object(kamera.socket, "gethostbyname", return_value="192.168.1.60"):   # by its name at home
            camera_id = self.add("rtsp://123:456@aqara-kamera:8554/ch1")
        self.assertEqual(self.program.told[-1][1], f"rtsp://123:456@{PLACE}/ch2#media=video#backchannel=0")
        self.assertEqual((self.shown()[0]["host"], self.kept()[camera_id]["host"]), ("aqara-kamera", "aqara-kamera"))

    def test_the_same_one_again(self):
        self.cameras.change(self.add(), {"name": "Eingang vorn"})
        for path in ("ch1", "ch2", "ch3"):
            self.refused("Diese Kamera ist schon in der App: Eingang vorn.", 409, self.cameras.add,
                         {"address": f"rtsp://9:9@{PLACE}/{path}"})
        self.assertEqual(self.first.seen, 1)
        self.program.cameras[f"{PLACE}/ch4"] = Camera()   # a second lens
        self.add(f"rtsp://123:456@{PLACE}/ch4")

    def test_without_the_program(self):
        self.program.stop()
        with self.assertLogs("heizapp", "WARNING"):
            self.refused("Das Kamera-Programm läuft gerade nicht. Bitte unter Einrichtung › Verbindungen › Kameras nachsehen.",
                         503, self.cameras.add, {"address": FIRST})
        self.assertEqual(self.cameras.program.view(), {"supported": True, "answers": False})
        self.program.start()
        self.assertEqual(self.cameras.program.view(), {"supported": True, "answers": True})
        nowhere = Cameras(self.service.store)   # HoLiTherm without install.py
        self.assertFalse(nowhere.supported)
        self.assertEqual(nowhere.program.view(), {"supported": False, "answers": False})
        self.refused("Kameras gibt es nur, wenn HoLiTherm mit dem Installationsbefehl auf dem Raspberry Pi eingerichtet ist.",
                     409, nowhere.add, {"address": FIRST})

    def test_name_and_room(self):
        camera_id = self.add()
        self.assertEqual(self.cameras.change(camera_id, {"name": "  Eingang \n vorn ", "room": self.diele}),
                         {"message": "Gespeichert."})
        self.assertEqual([(c["name"], c["room"]) for c in self.shown()], [("Eingang vorn", self.diele)])
        self.cameras.change(camera_id, {"room": None})
        self.cameras.change(camera_id, {"name": "x" * 60})
        self.assertEqual([(c["name"], c["room"]) for c in self.shown()], [("x" * 40, None)])
        self.refused("Bitte einen Namen für die Kamera eingeben.", 400, self.cameras.change, camera_id, {"name": "  "})
        self.refused("Raum nicht gefunden", 404, self.cameras.change, camera_id, {"room": "r-gibtsnicht"})
        for body in ({"name": 5}, {"room": ["x"]}, {"name": None}):
            self.refused("Ungültige Anfrage.", 400, self.cameras.change, camera_id, body)
        self.refused("Diese Kamera kennt die App nicht (mehr).", 404, self.cameras.change, "cam-gibtsnicht", {"name": "x"})
        self.cameras.change(camera_id, {"room": self.keller})   # the room goes, the camera stays
        self.service.delete_room(self.keller)
        self.assertEqual([(c["id"], c["room"]) for c in self.shown()], [(camera_id, None)])
        self.assertIsNone(self.service.store.data["cameras"][camera_id]["room"])

    def test_a_new_address(self):
        """The router gave the camera another one, or it has a new password. Name and room stay."""
        camera_id = self.add()
        self.cameras.change(camera_id, {"name": "Eingang", "room": self.diele})
        self.first.login = ("123", "789")
        with self.assertLogs("heizapp", "WARNING"):
            self.refused(REFUSED, 502, self.cameras.live, camera_id, None)
            self.refused(REFUSED, 502, self.cameras.move, camera_id, {"address": f"rtsp://123:777@{PLACE}/ch1"})
        self.assertEqual(self.kept()[camera_id]["password"], "456")
        self.assertEqual(self.shown()[0]["problem"]["text"], REFUSED)
        self.assertLess(abs(datetime.now().astimezone() - datetime.fromisoformat(self.shown()[0]["problem"]["at"])).seconds, 5)
        self.assertEqual(self.cameras.move(camera_id, {"address": f"rtsp://{PLACE}/ch1", "user": "123", "password": "789"}),
                         {"message": "Gespeichert – das Bild kommt an."})
        self.assertEqual(self.shown(), [{"id": camera_id, "name": "Eingang", "host": "192.168.1.60", "room": self.diele,
                                         "preview": False, "problem": None}])
        self.assertEqual(self.kept()[camera_id]["password"], "789")
        self.program.cameras["192.168.1.77:8554/ch2"] = Camera()
        self.cameras.move(camera_id, {"address": "rtsp://123:456@192.168.1.77:8554/ch1"})
        self.assertEqual((self.shown()[0]["host"], self.kept()[camera_id]["host"]), ("192.168.1.77", "192.168.1.77"))
        self.program.cameras["192.168.1.78:8554/ch2"] = Camera()
        self.cameras.move(camera_id, {"address": "192.168.1.78", "user": "", "password": ""})   # only the IP is new
        self.assertEqual(self.kept()[camera_id],
                         {"host": "192.168.1.78", "port": 8554, "path": "ch2", "user": "123", "password": "456"})
        other = self.add(SECOND, "eva", SECRET)
        self.program.cameras["192.168.1.79:554/live/main"] = Camera(login=("eva", "neu"))   # … and where the picture is stays
        self.cameras.move(other, {"address": "192.168.1.79", "password": "neu"})
        self.assertEqual(self.kept()[other],
                         {"host": "192.168.1.79", "port": 554, "path": "live/main", "user": "eva", "password": "neu"})
        self.cameras.move(other, {"address": SECOND, "password": SECRET})
        self.refused("Diese Kamera ist schon in der App: Kamera.", 409, self.cameras.move, camera_id, {"address": SECOND})
        self.refused("Diese Kamera kennt die App nicht (mehr).", 404, self.cameras.move, "cam-gibtsnicht", {"address": FIRST})

    def test_removed(self):
        """Also while somebody is watching. Of the address and the login nothing is left."""
        camera_id, other = self.add(), self.add(SECOND, "eva", SECRET)
        live, stays = self.cameras.live(camera_id, None), self.cameras.live(other, None)
        pieces = iter(live)
        next(pieces)
        self.assertEqual(self.cameras.remove(camera_id)["message"], "Die Kamera ist aus der App entfernt. In ihrer eigenen App "
                                                                    "bleibt sie, wie sie ist.")
        self.assertLess(len(list(islice(pieces, 100))), 100)   # it ends
        self.assertEqual(self.cameras._problems, {})
        until(lambda: self.first.viewers == 0)
        self.assertEqual((self.second.viewers, list(self.program.streams)), (1, [other]))
        stays.close()
        self.assertEqual([c["id"] for c in self.shown()], [other])
        self.assertEqual(list(self.kept()), [other])
        for call in (lambda: self.cameras.live(camera_id, None), lambda: self.cameras.remove(camera_id)):
            self.refused("Diese Kamera kennt die App nicht (mehr).", 404, call)
        self.add()   # and in again
        self.assertEqual({c["name"] for c in self.shown()}, {"Kamera", "Kamera 2"})

    def test_after_a_restart(self):
        with mock.patch.object(logs, "keep_secret") as told:
            camera_id = self.add(SECOND, "eva", SECRET)
            self.assertIn(mock.call(SECRET), told.mock_calls)   # never in the log, whatever writes it
            told.reset_mock()
            self.cameras = self.make_cameras()
            told.assert_called_once_with(SECRET)
        live = self.cameras.live(camera_id, None)
        self.assertTrue(next(iter(live)).startswith(HEAD))
        live.close()

    def test_a_camera_that_says_its_format_late(self):
        """The Aqara G100: Safari plays its picture only if the head of the MP4 fits it. After the head nothing is changed."""
        self.program.cameras[f"{PLACE}/ch2"] = Camera(late_format=True, pictures=20)
        camera_id, before = self.add("192.168.1.60", "123", "456"), part(G100[0]) + part(G100[1])
        live = self.cameras.live(camera_id, None)
        self.assertEqual(live.ctype, 'video/mp4; codecs="avc1.4D0033"')
        wanted, got = head(*G100) + b"".join(picture(n, before=before) for n in range(1, 21)), b""
        for piece in live:
            got += piece
            if len(got) >= len(wanted):
                break
        live.close()
        self.assertEqual(got, wanted)

    def test_the_file_with_the_addresses(self):
        """Lost or broken: the cameras are still there, and the page says what to do."""
        camera_id = self.add()
        for text in (None, "kaputt", "[]", '{"cameras": {"x": {"host": 1, "nochwas": 2}}}', '{"cameras": []}'):
            if text is None:
                (self.tmp / LOGINS).unlink()
                self.cameras = self.make_cameras()
            else:
                (self.tmp / LOGINS).write_text(text)
                with self.assertLogs("heizapp", "WARNING") as said:
                    self.cameras = self.make_cameras()
                self.assertIn("Die Adressen der Kameras sind nicht lesbar", said.output[0])
            self.refused("Die Adresse dieser Kamera fehlt. Bitte unter Einrichtung › Geräte › Kameras neu eingeben.", 409,
                         self.cameras.live, camera_id, None)
        self.cameras.move(camera_id, {"address": FIRST})
        self.cameras.live(camera_id, None).close()

    def test_the_file_cannot_be_written(self):
        with mock.patch.object(kamera.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.refused("Die Adresse der Kamera ließ sich nicht speichern (No space left on device).", 500, self.cameras.add,
                         {"address": FIRST})
        self.assertEqual((self.shown(), sorted(p.name for p in self.tmp.glob("*kameras*"))), ([], []))


class LiveTest(Base):
    """The picture on its way through the app."""

    def setUp(self):
        super().setUp()
        self.camera = self.add()
        self.program.told.clear()
        until(lambda: self.program.viewers == 0)

    def test_the_picture(self):
        with self.cameras_watching(1) as (live,):
            self.assertEqual(live.ctype, 'video/mp4; codecs="avc1.4D401F"')
            self.assertEqual(self.program.told, [(self.camera, f"rtsp://123:456@{PLACE}/ch2#media=video#backchannel=0")])
            got, pieces = b"", iter(live)
            while b"Bild 20" not in got:
                got += next(pieces)
            wanted = HEAD + b"".join(picture(n) for n in range(1, 21))
            self.assertEqual(got[:len(wanted)], wanted)   # nothing missing, nothing changed
            self.assertEqual(self.first.viewers, 1)
        until(lambda: self.program.viewers == 0)   # nobody watches: nobody is connected to the camera
        self.assertIsNone(self.shown()[0]["problem"])

    def cameras_watching(self, count):
        """So many live pictures of the first camera, all closed at the end."""
        class Watching:
            def __enter__(me):
                me.lives = [self.cameras.live(self.camera, None) for _ in range(count)]
                return me.lives

            def __exit__(me, *_):
                for live in me.lives:
                    live.close()
        return Watching()

    def test_its_end(self):
        self.cameras.live_time = 0.2
        with self.cameras_watching(1) as (live,):
            started = time.monotonic()
            self.assertIn(len(list(islice(live, 400))), range(4, 400))
            self.assertLess(time.monotonic() - started, 2)
        self.assertIsNone(self.shown()[0]["problem"])   # the time was over, nothing is wrong with the camera

    def test_the_camera_falls_silent(self):
        self.first.pictures = 3
        with self.cameras_watching(1) as (live,):
            started = time.monotonic()
            self.assertIn(b"Bild 3", b"".join(live))
            self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.shown()[0]["problem"]["text"], NO_MORE)
        self.first.pictures = None
        with self.cameras_watching(1):
            self.assertIsNone(self.shown()[0]["problem"])   # it is back

    def test_the_program_ends_and_comes_back(self):
        with self.cameras_watching(1) as (live,):
            pieces = iter(live)
            next(pieces)
            self.program.stop()
            list(pieces)
        self.assertEqual(self.shown()[0]["problem"]["text"], NO_MORE)
        with self.assertLogs("heizapp", "WARNING"):
            self.refused("Das Kamera-Programm läuft gerade nicht. Bitte unter Einrichtung › Verbindungen › Kameras nachsehen.",
                         503, self.cameras.live, self.camera, None)
        self.program.start()   # it knows no camera any more
        with self.cameras_watching(1) as (live,):
            self.assertTrue(next(iter(live)).startswith(HEAD))

    def test_an_answer_nobody_understands(self):
        stopped = "Das Kamera-Programm läuft gerade nicht. Bitte unter Einrichtung › Verbindungen › Kameras nachsehen."
        for answer, words, status in (
                (b"\x00\x01kein HTTP\r\n\r\n", stopped, 503), (b"", stopped, 503),
                (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n", NO_PICTURE, 502)):   # it ended just then
            with self.odd_program(answer), self.assertLogs("heizapp", "WARNING"):
                self.refused(words, status, self.cameras.live, self.camera, None)

    def odd_program(self, answer):
        """Another program at the socket that takes addresses and then says this."""
        class Odd(kamera._Link):
            def getresponse(me):
                if me.asked == "PATCH":
                    return super().getresponse()
                left, right = kamera.socket.socketpair()
                right.sendall(answer)
                right.close()
                me.sock.close()
                self.addCleanup(left.close)
                me.sock = me.raw = left
                return super().getresponse()

            def request(me, method, *args, **kwargs):
                me.asked = method
                return super().request(method, *args, **kwargs)
        return mock.patch.object(kamera, "_Link", Odd)

    def test_many_at_once(self):
        with self.cameras_watching(kamera.MAX_VIEWERS):
            self.refused("Es sehen gerade schon viele Geräte ein Kamerabild an. Bitte gleich noch einmal.", 503,
                         self.cameras.live, self.camera, None)
        with self.cameras_watching(1):
            pass

    def test_what_the_page_gets_as_its_kind(self):
        """The page asks its browser whether it can play that. Anything odd in it is not passed on."""
        for ctype, passed in (('video/mp4; codecs="avc1.640029"', True), ('video/mp4; codecs="hvc1.1.6.L93.B0"', False),
                              ("text/html", False)):
            self.first.ctype = ctype
            with self.cameras_watching(1) as (live,):
                self.assertEqual(live.ctype, ctype if passed else "video/mp4")

    def test_never_over_the_fernhilfe(self):
        """The browser's address and the one of the Pi it talks to: neither may be Tailscale's."""
        sentence = "Über die Fernhilfe gibt es kein Kamerabild – nur zu Hause, im Heimnetz."
        for addresses in ((AFAR, "100.64.0.9"), (AFAR, None), (None, AFAR), ("192.168.1.20", "100.64.0.9"),
                          ("fd7a:115c:a1e0::5", "fd7a:115c:a1e0::9")):
            self.refused(sentence, 403, self.cameras.live, self.camera, *addresses)
        self.assertEqual(self.program.told, [])   # the camera was not even asked
        for addresses in (("192.168.1.20", "192.168.1.30"), ("fe80::1%wlan0", "fe80::2"), (None, None), ("", "?")):
            self.cameras.live(self.camera, *addresses).close()


class PreviewTest(Base):
    """„Vorschaubild“: the live picture on the camera's card, without a tap."""

    def setUp(self):
        super().setUp()
        self.camera = self.add()
        self.program.told.clear()
        until(lambda: self.program.viewers == 0)

    def switch(self, on, camera_id=None):
        return self.cameras.switch_preview(camera_id or self.camera, {"on": on}, None)

    def small(self, camera_id=None):
        live = self.cameras.live(camera_id or self.camera, None, preview=True)
        self.addCleanup(live.close)
        return live

    def test_only_when_it_is_switched_on(self):
        self.assertIs(self.shown()[0]["preview"], False)   # nobody has asked for it
        self.refused(PREVIEW_OFF, 409, self.small)
        self.assertEqual(self.program.told, [])
        self.assertEqual(self.switch(True), {"preview": True})
        self.assertIs(self.shown()[0]["preview"], True)
        with closing(self.small()) as live:
            self.assertEqual(live.ctype, 'video/mp4; codecs="avc1.4D401F"')
            self.assertTrue(next(iter(live)).startswith(HEAD))
        until(lambda: self.program.viewers == 0)
        self.assertEqual(self.switch(False), {"preview": False})
        self.refused(PREVIEW_OFF, 409, self.small)

    def test_it_stays_with_the_camera(self):
        other = self.add(SECOND, "eva", SECRET)
        self.switch(True)
        self.cameras.change(self.camera, {"name": "Eingang", "room": self.diele})
        self.cameras.move(self.camera, {"address": FIRST})
        self.cameras = self.make_cameras()   # a restart of the app
        self.assertEqual([(c["id"], c["name"], c["preview"]) for c in self.shown()],
                         [(self.camera, "Eingang", True), (other, "Kamera 2", False)])
        self.small().close()
        self.service.store.data["cameras"][self.camera]["preview"] = "ja"   # no HoLiTherm wrote that
        self.assertIs(self.shown()[0]["preview"], False)
        self.refused(PREVIEW_OFF, 409, self.small)

    def test_switched_off_it_ends_everywhere(self):
        other = self.add(SECOND, "eva", SECRET)
        self.switch(True), self.switch(True, other)
        cards, tapped, elsewhere = [self.small(), self.small()], self.cameras.live(self.camera, None), self.small(other)
        self.addCleanup(tapped.close)
        pieces = [iter(live) for live in (*cards, tapped, elsewhere)]
        for one in pieces:
            next(one)
        self.switch(False)
        for one in pieces[:2]:
            self.assertLess(len(list(islice(one, 100))), 100)
        for one in pieces[2:]:   # what somebody has tapped goes on, and so do the other cameras
            self.assertEqual(len(list(islice(one, 100))), 100)
        self.assertEqual([c["problem"] for c in self.shown()], [None, None])   # nothing is wrong with the camera
        self.cameras.remove(other)
        self.assertLess(len(list(islice(pieces[3], 100))), 100)

    def test_switched_off_while_it_waits_for_the_next_piece(self):
        """The thread that sends it on just gets to the end, whatever it is doing at that moment."""
        failed = []

        def send_on(live):
            try:
                for _piece in live:
                    pass
            except Exception as exc:
                failed.append(repr(exc))
            finally:
                live.close()
        for _ in range(15):
            self.switch(True)
            threads = [threading.Thread(target=send_on, args=(self.small(),), daemon=True) for _ in range(4)]
            for thread in threads:
                thread.start()
            self.switch(False)
            for thread in threads:
                thread.join(5)
            self.assertEqual((failed, [t for t in threads if t.is_alive()], self.cameras._lives), ([], [], set()))

    def test_switched_off_while_it_is_being_fetched(self):
        self.switch(True)
        opened = Cameras._open

        def slowly(me, *args):
            found = opened(me, *args)
            self.switch(False)
            return found
        with mock.patch.object(Cameras, "_open", slowly):
            self.refused(PREVIEW_OFF, 409, self.small)
        until(lambda: self.program.viewers == 0 and not self.cameras._lives)

    def test_it_lasts_longer(self):
        """Nobody taps again after five minutes. After an hour it ends too, and the page gets the next one."""
        self.switch(True)
        self.cameras.live_time, self.cameras.preview_time = 0.05, 0.4
        with closing(self.small()) as live:
            started = time.monotonic()
            for _piece in live:
                pass
            self.assertAlmostEqual(time.monotonic() - started, 0.4, delta=0.3)
            self.assertGreater(time.monotonic() - started, 0.3)
        self.assertIsNone(self.shown()[0]["problem"])
        self.assertGreater(kamera.PREVIEW_TIME, 10 * kamera.LIVE_TIME)

    def test_the_cards_take_nobody_the_place(self):
        """… and the tapped pictures none of the cards."""
        self.switch(True)
        busy = "Es sehen gerade schon viele Geräte ein Kamerabild an. Bitte gleich noch einmal."
        with mock.patch.object(kamera, "MAX_PREVIEWS", 3), mock.patch.object(kamera, "MAX_VIEWERS", 2):
            cards = [self.small() for _ in range(3)]
            self.refused(busy, 503, self.small)
            for _ in range(2):
                self.addCleanup(self.cameras.live(self.camera, None).close)
            self.refused(busy, 503, self.cameras.live, self.camera, None)
            cards[0].close()
            self.small()
        self.assertEqual(self.first.viewers, 5)

    def test_a_camera_without_power(self):
        """The page asks again and again, all night. The log says it once an hour, the card always why."""
        self.switch(True)
        self.program.gone = {"192.168.1.60"}
        with self.assertLogs("heizapp", "DEBUG") as said:
            for _ in range(5):
                self.refused(NOTHING_THERE, 502, self.small)
        self.assertEqual([x for x in said.output if "kein Bild" in x and not x.startswith("DEBUG")],
                         [f"WARNING:heizapp.kamera:Kamera Kamera: kein Bild – {NOTHING_THERE}"])
        self.assertEqual(self.shown()[0]["problem"]["text"], NOTHING_THERE)
        for later, level in ((kamera.SAY_AGAIN - 60, "DEBUG"), (kamera.SAY_AGAIN + 1, "WARNING")):
            now = time.monotonic() + later
            with mock.patch.object(kamera.time, "monotonic", lambda: now), self.assertLogs("heizapp", "DEBUG") as said:
                self.refused(NOTHING_THERE, 502, self.small)
            self.assertIn(f"{level}:heizapp.kamera:Kamera Kamera: kein Bild – {NOTHING_THERE}", said.output)
        with self.assertLogs("heizapp", "WARNING"):   # who taps wants to know: that is always said
            self.refused(NOTHING_THERE, 502, self.cameras.live, self.camera, None)
        self.program.gone = set()
        self.small()
        self.assertIsNone(self.shown()[0]["problem"])   # it is back

    def test_without_the_program(self):
        self.switch(True)
        self.program.stop()
        with self.assertLogs("heizapp", "DEBUG") as said:
            for _ in range(3):
                self.refused(STOPPED, 503, self.small)
        self.assertEqual(sum(x.startswith("WARNING:") for x in said.output), 2)   # what the system says, and what the page says
        self.assertEqual(self.shown()[0]["problem"]["text"], STOPPED)
        self.program.start()
        self.small()

    def test_never_over_the_fernhilfe(self):
        """Neither the picture nor the switch: what is seen at home is decided at home."""
        self.switch(True)
        for addresses in ((AFAR, "100.64.0.9"), (None, AFAR), ("192.168.1.20", "100.64.0.9")):
            with self.assertRaises(ActionError) as caught:
                self.cameras.live(self.camera, *addresses, preview=True)
            self.assertEqual(caught.exception.status, 403)
            self.refused("Über die Fernhilfe gibt es kein Kamerabild – nur zu Hause, im Heimnetz.", 403,
                         self.cameras.switch_preview, self.camera, {"on": False}, *addresses)
        self.assertEqual(self.program.told, [])
        self.assertIs(self.shown()[0]["preview"], True)

    def test_odd_requests(self):
        for body in ({}, {"on": 1}, {"on": "ja"}, {"on": None}):
            self.refused("Ungültige Anfrage.", 400, self.cameras.switch_preview, self.camera, body)
        self.refused("Diese Kamera kennt die App nicht (mehr).", 404, self.cameras.switch_preview, "cam-gibtsnicht", {"on": True})
        self.assertIs(self.shown()[0]["preview"], False)


class ServerTest(Base):
    """Over the web page."""

    def setUp(self):
        super().setUp()
        self.server = make_server(self.service, "127.0.0.1", 0, remote=self.remote)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.address = self.server.server_address

    def call(self, method, path, body=None, expect=200):
        data = json.dumps(body if body is not None else {}).encode() if method != "GET" else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.address[1]}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                self.assertEqual(res.status, expect)   # before reading: a live picture has no end
                return json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as err:
            with err:
                raw = err.read()
                self.assertEqual(err.code, expect, raw)
                return json.loads(raw or b"{}")

    def watch(self, camera_id, what="live"):
        link = http.client.HTTPConnection(*self.address, timeout=5)
        self.addCleanup(link.close)
        link.request("GET", f"/api/cameras/{camera_id}/{what}")
        return link, link.getresponse()

    def test_from_adding_to_removing(self):
        with self.assertLogs("heizapp", "DEBUG") as said:
            camera_id = self.call("POST", "/api/cameras", {"address": SECOND, "user": "eva", "password": SECRET})["camera"]
            self.call("PATCH", f"/api/cameras/{camera_id}", {"name": "Garten", "room": self.diele})
            state = self.call("GET", "/api/state")
            self.assertIs(state["app"]["camera"], True)
            self.assertEqual(state["cameras"], [{"id": camera_id, "name": "Garten", "host": "192.168.1.61", "room": self.diele,
                                                 "preview": False, "problem": None}])
            link, answer = self.watch(camera_id)
            self.assertEqual((answer.status, answer.getheader("Content-Type"), answer.getheader("Cache-Control"),
                              answer.getheader("X-Content-Type-Options"), answer.getheader("Content-Length")),
                             (200, 'video/mp4; codecs="avc1.4D401F"', "no-store", "nosniff", None))
            self.assertEqual(answer.read(len(HEAD)), HEAD)
            self.assertEqual(self.second.viewers, 1)
            answer.close()
            link.close()
            until(lambda: self.program.viewers == 0)   # closing the picture ends everything behind it
            until(lambda: not self.cameras._lives)
            self.second.error = "wrong user/pass"
            link, answer = self.watch(camera_id)
            self.assertEqual(answer.status, 502)
            self.assertEqual(json.loads(answer.read())["error"], REFUSED)
            self.second.error = None
            self.call("PUT", f"/api/cameras/{camera_id}/address", {"address": SECOND, "user": "eva", "password": SECRET})
            self.call("DELETE", f"/api/cameras/{camera_id}")
        self.assertEqual(self.call("GET", "/api/state")["cameras"], [])
        self.call("GET", f"/api/cameras/{camera_id}/live", expect=404)
        text = "\n".join(said.output)
        self.assertNotIn(SECRET, text)
        self.assertIn(f"GET /api/cameras/{camera_id}/live → 200", text)

    def test_the_picture_on_the_card(self):
        camera_id = self.add()
        with self.assertLogs("heizapp", "DEBUG") as said:
            self.assertEqual(self.watch(camera_id, "preview")[1].status, 409)
            self.assertEqual(self.call("PUT", f"/api/cameras/{camera_id}/preview", {"on": True}), {"preview": True})
            self.assertIs(self.call("GET", "/api/state")["cameras"][0]["preview"], True)
            link, answer = self.watch(camera_id, "preview")
            self.assertEqual((answer.status, answer.getheader("Content-Type")), (200, 'video/mp4; codecs="avc1.4D401F"'))
            self.assertEqual(answer.read(len(HEAD)), HEAD)
            self.call("PUT", f"/api/cameras/{camera_id}/preview", {"on": False})   # on another device
            while answer.read1(1 << 16):
                pass   # it ends here too
            until(lambda: self.program.viewers == 0)
            self.call("PUT", f"/api/cameras/{camera_id}/preview", {"on": True})
            self.program.gone = {"192.168.1.60"}
            for _ in range(3):
                link, answer = self.watch(camera_id, "preview")
                self.assertEqual((answer.status, json.loads(answer.read())["error"]), (502, NOTHING_THERE))
            until(lambda: sum("/preview → 502" in x for x in said.output) == 3)
        loud = [x for x in said.output if not x.startswith("DEBUG") and "preview → 200" not in x]
        self.assertEqual(loud, ["INFO:heizapp.kamera:Kamera Kamera: Vorschaubild an",
                                "INFO:heizapp.kamera:Kamera Kamera: Vorschaubild aus",
                                "INFO:heizapp.kamera:Kamera Kamera: Vorschaubild an",
                                f"WARNING:heizapp.kamera:Kamera Kamera: kein Bild – {NOTHING_THERE}"])

    def test_what_needs_the_pin(self):
        """Seeing the picture does not, on its card neither, everything else does."""
        camera_id = self.add()
        self.call("PUT", "/api/setup/pin", {"pin": "1234"})
        link, answer = self.watch(camera_id)
        self.assertEqual(answer.status, 200)
        self.call("PUT", f"/api/cameras/{camera_id}/preview", {"on": True})
        self.assertEqual(self.watch(camera_id, "preview")[1].status, 200)
        for method, path, body in (("POST", "", {"address": SECOND}), ("PATCH", f"/{camera_id}", {"name": "x"}),
                                   ("PUT", f"/{camera_id}/address", {"address": SECOND}), ("DELETE", f"/{camera_id}", {})):
            self.call(method, "/api/cameras" + path, body, expect=403)
        for path, body in (("setup", {}), ("service", {"on": False}), ("remove", {})):
            self.call("POST", f"/api/camera/{path}", body, expect=403)
        self.assertEqual([c["name"] for c in self.shown()], ["Kamera"])

    def test_over_the_fernhilfe(self):
        """The helper sees that there is a camera and can set it up – but never its picture."""
        camera_id = self.add()
        self.program.told.clear()
        with mock.patch.object(self.server.RequestHandlerClass, "client_ip", lambda me: "100.64.0.9"):
            self.assertEqual(self.call("GET", f"/api/cameras/{camera_id}/live", expect=403)["error"],
                             "Über die Fernhilfe gibt es kein Kamerabild – nur zu Hause, im Heimnetz.")
            self.call("GET", f"/api/cameras/{camera_id}/preview", expect=403)
            self.call("PUT", f"/api/cameras/{camera_id}/preview", {"on": True}, expect=403)
            self.assertEqual(self.program.told, [])
            self.call("PATCH", f"/api/cameras/{camera_id}", {"name": "Eingang"})
            self.assertEqual(self.call("GET", "/api/state")["cameras"][0]["name"], "Eingang")
        with mock.patch.object(self.server.RequestHandlerClass, "local_ip", lambda me: AFAR):
            self.call("GET", f"/api/cameras/{camera_id}/live", expect=403)

    def test_a_viewer_that_takes_nothing(self):
        """A phone that went to sleep: after a while the app lets go of the camera."""
        self.first.size = 1 << 18
        camera_id = self.add()
        with mock.patch.object(server, "VIEWER_PATIENCE", 0.2):
            link, answer = self.watch(camera_id)
            until(lambda: self.first.viewers == 1)
            until(lambda: self.program.viewers == 0 and not self.cameras._lives)

    def test_without_the_program(self):
        """HoLiTherm on a computer, without install.py."""
        plain = make_server(Service(str(self.tmp / "heizungen.conf"), str(self.tmp / "andere.json"), poll_interval=3600),
                            "127.0.0.1", 0)
        self.addCleanup(plain.server_close)
        self.addCleanup(plain.shutdown)
        threading.Thread(target=plain.serve_forever, args=(0.02,), daemon=True).start()
        self.address = plain.server_address
        state = self.call("GET", "/api/state")
        self.assertEqual((state["app"]["camera"], state["cameras"]), (False, []))
        self.call("POST", "/api/cameras", {"address": FIRST}, expect=409)

    def test_odd_requests(self):
        for body in ({}, {"address": 5}, {"address": FIRST, "password": ["456"]}):
            self.call("POST", "/api/cameras", body, expect=400)
        for path in ("live", "preview"):
            self.call("GET", f"/api/cameras/gibtsnicht/{path}", expect=404)
        self.call("GET", "/api/cameras/x%2Fy/live", expect=404)
        self.call("PUT", "/api/cameras/gibtsnicht/address", {"address": FIRST}, expect=404)


class ProtocolTest(Base):
    """„Protokoll speichern“: which cameras there are and what is wrong with them – never a login, never a picture."""

    def test_an_address_in_the_log(self):
        for text, shown in ((f"error=EOF url=rtsp://eva:{SECRET}@{OTHER}/x", f"error=EOF url=rtsp://•••@{OTHER}/x"),
                            ("rtsp://eva@192.168.1.61/x", "rtsp://•••@192.168.1.61/x"),
                            ("rtsp://eva:a@b:c@192.168.1.61/x", "rtsp://•••@192.168.1.61/x"),
                            ("mqtt://127.0.0.1:1883 an tb@example.org", "mqtt://127.0.0.1:1883 an tb@example.org")):
            self.assertEqual(logs.redact(text), shown)

    def test_the_file_of_the_protocol(self):
        support = Support(self.service)
        self.assertNotIn("Kameras (", support._overview(datetime.now().astimezone(), None))
        camera_id = self.add(SECOND, "eva", SECRET)
        self.cameras.change(camera_id, {"name": "Garten", "room": self.keller})
        self.second.error = "wrong response on DESCRIBE"
        with self.assertLogs("heizapp", "WARNING"), self.assertRaises(ActionError):
            self.cameras.live(camera_id, None)
        text = support._overview(datetime.now().astimezone(), None)
        self.cameras.switch_preview(camera_id, {"on": True})
        self.assertIn("- Garten · 192.168.1.61 · Raum Keller · Vorschaubild an · zuletzt kein Bild (",
                      support._overview(datetime.now().astimezone(), None))
        self.assertRegex(text, r"Kameras \(1\)\n- Garten · 192\.168\.1\.61 · Raum Keller · zuletzt kein Bild \(.*\): Die Kamera "
                               r"kennt den hinteren Teil der Adresse nicht\.")
        self.assertIn("- Kameras:      nicht eingerichtet", text)   # the program, as far as this test's Pi knows
        self.assertNotIn(SECRET, text)
        with zipfile.ZipFile(io.BytesIO(support.download(support.prepare()["id"]).data)) as file:
            whole = "\n".join(file.read(name).decode("utf-8", "replace") for name in file.namelist())
        self.assertIn("Garten", whole)
        for secret in (SECRET, "live/main", "eva"):
            self.assertNotIn(secret, whole)
