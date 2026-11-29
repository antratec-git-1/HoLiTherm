"""Tests for „Stick-Firmware aufspielen“ (0.5.3): install.py talks to the Zigbee stick itself – ASH and EZSP, then the
stick's Gecko bootloader with XMODEM – and the app follows that like an installation. From 0.5.4 the firmware is the
newest one for the stick in its maker's list, and the page compares it with the one the stick has.

The stick is played by tests/fake_stick.py on a pseudo terminal, systemd and the downloads (the maker's list too) by
FakePi and the fake download of tests/test_zigbee.py. The frames in FramingTest come from real logs of EmberZNet sticks (as bellows and
Zigbee2MQTT print them): they check install.py's framing against the real thing. Everything else is only simulated –
whether a real SONOFF Dongle Plus MG24 takes SONOFF's real file this way is not checked by this.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_mqtt import FakeBroker, FakeZ2M  # noqa: E402
from fake_stick import FakeStick  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet  # noqa: E402
from test_zigbee import STICK, AppBase, Base  # noqa: E402

IMAGE = b"\xeb\x17\xa6\x03" + bytes(range(256)) * 11 + b"\xfc\x04\x04\xfc-ende"   # a made-up file, 2.8 KB
NEW = ("9.1.1.0", 18)   # what runs after it: EmberZNet 9.1.1 speaks EZSP 18
FAST = {"reset": 1.0, "boot": 1.0, "menu": 1.5, "again": 2.0}   # a stick that does not answer: seconds, not minutes
FOLDER = "https://example.invalid/dongle-hardware/"   # the maker's list, and its files next to it
LIST, FILE = FOLDER + "FIRMWARE_LIST.json", FOLDER + "donglepmg24_mg24_zigbee_stable_9.1.1_115200.gbl"


def entry(version, image=IMAGE, **changes):
    """One entry of the maker's list, as in SONOFF's FIRMWARE_LIST.json – for the file image."""
    item = {"name": f"donglepmg24_mg24_zigbee_stable_{version}_115200.gbl", "dongleType": "Dongle-PMG24",
            "chipModel": "mg24", "firmwareType": "Zigbee NCP", "firmwareDesc": "stable", "version": version,
            "baudRate": "115200", "size": len(image), "sha256": hashlib.sha256(image).hexdigest()}
    return {**item, **changes}


def firmware_list(*entries) -> bytes:
    return json.dumps({"firmwareList": list(entries)}).encode()


OLDER = entry("9.0.2")
DECOYS = (   # in the list as well – none of them is one for the stick, as Zigbee2MQTT runs it
    entry("9.1.3", baudRate="460800"), entry("9.1.3", firmwareType="Zigbee Router"),
    entry("4.6.0", firmwareType="Multiprotocol RCP"), entry("9.2.0", firmwareDesc="beta"),
    entry("9.2.0"),                                         # newer than what Zigbee2MQTT knows
    entry("9.1.3", dongleType="ZBDongle-E"),                # another stick
    entry("9.1.3", name="../../boot/donglepmg24.gbl"), entry("9.1.3", name="donglepmg24.bin"),
    entry("9.1.3", sha256="kaputt"), entry("9.1.3", size="238372"), entry("9.1.3", size=0),
    entry("9.1.3-rc1"), {**entry("9.1.3"), "version": 913})


class FramingTest(unittest.TestCase):
    def test_frames_as_in_real_logs(self):
        self.assertEqual(install.ash_frame(install.ASH_RST).hex(), "c038bc7e")              # RST
        self.assertEqual(install.ash_frame(install.ASH_RSTACK, b"\x02\x0b").hex(), "c1020b0a527e")   # RSTACK
        self.assertEqual(install.ash_frame(0x81).hex(), "8160597e")                          # ACK, frame 1
        self.assertEqual(install.ash_frame(0x00, install.ash_mask(bytes((0, 0, 0, 4)))).hex(), "004221a850ed2c7e")  # version

    def test_the_pseudo_random_sequence(self):
        self.assertEqual(install.ash_mask(bytes(10)).hex(), "4221a8542a15b259944a")
        self.assertEqual(install.ash_mask(install.ash_mask(b"beide Wege")), b"beide Wege")

    def test_reserved_bytes_are_escaped(self):
        frame = install.ash_frame(0x00, bytes((0x7E, 0x7D, 0x11, 0x13, 0x18, 0x1A, 0x42)))
        self.assertEqual(frame[1:13].hex(), "7d5e7d5d7d317d337d387d3a")
        self.assertEqual((frame.count(0x7E), frame[-1]), (1, 0x7E))

    def test_versions(self):
        self.assertEqual(install.firmware_parts("7.4.5 [GA]"), (7, 4, 5))
        self.assertTrue(install.firmware_parts("9.1.1.0") >= install.firmware_parts("9.1.1"))
        self.assertFalse(install.firmware_parts("7.4.5.0") >= install.firmware_parts("9.1.1"))
        self.assertEqual(install.firmware_text("9.1.1.0"), "9.1.1")


class FlashTest(unittest.TestCase):
    """install.stick_flash() against the simulated stick."""

    def setUp(self):
        self.stick = FakeStick()
        self.addCleanup(self.stick.close)
        self.stick.images[IMAGE] = NEW
        self.phases, self.said = [], []
        patcher = mock.patch.object(install, "say", lambda text="": self.said.append(text))
        patcher.start()
        self.addCleanup(patcher.stop)

    def flash(self, wanted="9.1.1"):
        return install.stick_flash(Path(self.stick.path), IMAGE, wanted,
                                   lambda name, progress=None: self.phases.append((name, progress)))

    def fails(self, words):
        with mock.patch.dict(install.STICK_WAIT, FAST), self.assertRaises(install.InstallError) as caught:
            self.flash()
        self.assertIn(words, str(caught.exception))
        return str(caught.exception)

    def test_from_7_4_5_to_9_1_1(self):
        self.assertEqual(self.flash(), ("7.4.5.0", "9.1.1.0"))
        self.assertEqual(self.stick.said_once(), ["rst", "version", "launch", "menu", "upload", "complete", "run", "rst",
                                                  "version", "version"])   # EZSP 18: its own protocol said once more
        padded = IMAGE + b"\xff" * (-len(IMAGE) % 128)
        self.assertEqual(self.stick.uploads, [padded])
        self.assertEqual((self.stick.mode, self.stick.firmware, self.stick.protocol), ("app", "9.1.1.0", 18))
        names = [name for name, _ in self.phases]
        self.assertEqual(list(dict.fromkeys(names)), ["firmware-enter", "firmware-write", "firmware-check"])
        shares = [p for name, p in self.phases if name == "firmware-write"]
        self.assertEqual((shares[0], shares[-1]), (0, 100))
        self.assertEqual(shares, sorted(shares))
        self.assertIn("• Auf dem Stick: EmberZNet 7.4.5.0 (EZSP 13)", self.said)
        self.assertIn("• Gecko Bootloader v2.04.02: spiele die Firmware auf", self.said)
        self.assertIn("• Der Stick hat jetzt EmberZNet 9.1.1.0 (EZSP 18)", self.said)

    def test_nothing_to_do_when_it_has_it(self):
        self.stick.firmware = "9.1.1.0"
        self.assertEqual(self.flash(), ("9.1.1.0", "9.1.1.0"))
        self.assertEqual(self.stick.said, ["rst", "version"])
        self.stick.firmware = "9.1.2.0"   # a newer one stays too
        self.assertEqual(self.flash(), ("9.1.2.0", "9.1.2.0"))

    def test_a_stick_with_a_newer_protocol(self):
        self.stick.firmware, self.stick.protocol = "8.2.2.0", 16   # its status comes in four bytes
        self.assertEqual(self.flash(), ("8.2.2.0", "9.1.1.0"))
        self.assertEqual(self.stick.said_once()[:4], ["rst", "version", "version", "launch"])

    def test_waiting_in_its_bootloader(self):
        self.stick.mode, self.stick.app_ok = "boot", False   # an earlier try broke off
        self.assertEqual(self.flash(), (None, "9.1.1.0"))
        self.assertIn("• Der Stick wartet schon in seinem Bootloader – ein früherer Versuch kam nicht ans Ende", self.said)
        self.assertEqual(self.stick.said_once()[-6:], ["upload", "complete", "run", "rst", "version", "version"])

    def test_lost_blocks_go_again(self):
        self.stick.nak = {1, 2, 9}
        self.assertEqual(self.flash(), ("7.4.5.0", "9.1.1.0"))
        self.assertEqual(len(self.stick.uploads), 1)

    def test_a_broken_upload_is_tried_once_more(self):
        self.stick.cancel_at, self.stick.cancels = 4, 1
        self.assertEqual(self.flash(), ("7.4.5.0", "9.1.1.0"))
        self.assertEqual([w for w in self.stick.said if w in ("upload", "aborted", "complete")],
                         ["upload", "aborted", "upload", "complete"])
        self.assertIn("• Der Stick hat das Aufspielen abgebrochen. Noch ein Versuch.", self.said)

    def test_broken_twice_the_stick_waits_in_its_bootloader(self):
        self.stick.cancel_at = 4
        self.assertEqual(self.fails("Der Stick hat das Aufspielen abgebrochen."),
                         "Der Stick hat das Aufspielen abgebrochen. Er wartet jetzt in seinem Flash-Modus, so startet "
                         "Zigbee2MQTT nicht. Bitte noch einmal „Stick-Firmware aufspielen“ drücken.")
        self.assertEqual((self.stick.mode, self.stick.app_ok), ("boot", False))   # the next try begins there
        self.assertEqual(self.stick.said_once()[-3:], ["upload", "aborted", "run"])   # „2“ did not help
        self.stick.cancel_at = None
        self.assertEqual(self.flash(), (None, "9.1.1.0"))

    def test_a_file_its_bootloader_refuses(self):
        self.stick.images.clear()
        self.fails("Der Stick hat die Datei nicht angenommen. Er wartet jetzt in seinem Flash-Modus")

    def test_a_file_refused_at_once_leaves_the_old_firmware(self):
        self.stick.wrong_chip = True
        self.fails("Der Stick hat das Aufspielen abgebrochen. Er läuft mit seiner bisherigen Firmware weiter.")
        self.assertEqual((self.stick.mode, self.stick.firmware), ("app", "7.4.5.0"))   # „2“ started it again
        self.assertIn("• Der Stick läuft wieder mit seiner bisherigen Firmware", self.said)

    def test_a_silent_stick(self):
        self.stick.silent = True
        self.fails("Der Zigbee-Stick antwortet nicht. Bitte ihn einmal ab- und wieder anstecken")

    def test_it_refuses_its_flash_mode(self):
        self.stick.refuse = True
        self.fails("Der Zigbee-Stick wollte seinen Flash-Modus nicht öffnen (Status 112).")
        self.assertEqual((self.stick.mode, self.stick.firmware), ("app", "7.4.5.0"))   # nothing changed

    def test_its_bootloader_shows_no_menu(self):
        self.stick.boot_silent = True
        self.fails("hat seinen Flash-Modus nicht geöffnet. Bitte den Stick einmal ab- und wieder anstecken")

    def test_not_while_another_program_has_it(self):
        fd = os.open(self.stick.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)   # as Zigbee2MQTT locks it
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.fails("Den Zigbee-Stick benutzt gerade ein anderes Programm.")
        self.assertEqual(self.stick.said, [])


class StickSetup:
    """Zigbee2MQTT's stick played by FakeStick – and its maker's list „on the internet“, with the file for it."""

    def setUp(self):
        super().setUp()
        self.stick = FakeStick()
        self.addCleanup(self.stick.close)
        self.stick.images[IMAGE] = NEW
        patcher = mock.patch.object(install, "STICK_MAKERS", ({**install.STICK_MAKERS[0], "list": LIST},))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.files[LIST] = firmware_list(entry("9.1.1"), OLDER, *DECOYS, "kaputt")
        self.files[FILE] = IMAGE

    def set_up(self, port=STICK):
        """Zigbee programs installed, Zigbee2MQTT set up with this stick and running."""
        self.ask("install")
        by_id = self.root / "dev/serial/by-id"
        by_id.mkdir(parents=True, exist_ok=True)
        (by_id / port).symlink_to(self.stick.path)
        status = self.ask(self.setup_request(port=port))
        self.assertEqual(status["state"], "done", status)
        self.pi.commands.clear()
        self.reports.clear()
        self.fetched.clear()
        self.agents.clear()

    def z2m_commands(self):
        return [c[1] for c in self.pi.commands if c[:1] == ("systemctl",) and install.ZIGBEE_SERVICE in c
                and c[1] in ("stop", "start")]

    def age_list(self, seconds):
        """The last look at the maker's list was this many seconds ago."""
        path = self.base / install.STICK_LIST_FILE
        kept = json.loads(path.read_text())
        kept["checked"] = time.time() - seconds
        path.write_text(json.dumps(kept))

    def shown(self):
        """What „status“ reports for the page: the newest firmware for the stick."""
        return self.ask("status")["zigbee"]["stick_firmware"]


class StickFromAppTest(StickSetup, Base):
    """install.py --zigbee with the action „firmware“, as the app asks for it – and what „status“ reports for it."""

    def test_firmware(self):
        self.set_up()   # setting it up looked at the list
        shown = self.shown()
        self.assertEqual((shown["model"], shown["version"], shown["error"]), ("SONOFF Dongle Plus MG24", "9.1.1", None))
        self.assertLess(time.time() - datetime.fromisoformat(shown["checked"]).timestamp(), 60)
        self.assertEqual(self.fetched, [])   # not again so soon
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["action"]), ("done", "firmware"), status)
        self.assertEqual(status["message"], "Der Zigbee-Stick hat jetzt die Firmware 9.1.1 (vorher 7.4.5). Zigbee2MQTT "
                                            "startet wieder.")
        self.assertEqual(self.fetched, [LIST, FILE])   # the list once more right before – then the file it names
        self.assertEqual((self.agents[LIST], self.agents[FILE]), (install.STICK_AGENT, install.STICK_AGENT))
        self.assertEqual(self.z2m_commands(), ["stop", "start"])
        self.assertTrue(self.pi.z2m["active"])
        phases = [r["phase"] for r in self.reports if r["phase"]]
        self.assertEqual(list(dict.fromkeys(phases)), list(install.FIRMWARE_STEPS))   # the app can follow each step
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "firmware-write"}, {(4, 6)})
        self.assertIn(100, [r["progress"] for r in self.reports if r["phase"] == "firmware-write"])
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(".download-")], [])   # cleaned up
        self.assertIn("• Firmware 9.1.1 für den SONOFF Dongle Plus MG24 geladen und geprüft", self.said)
        again = self.ask("firmware")   # once more: it has it
        self.assertEqual(again["message"], "Der Zigbee-Stick hat die Firmware 9.1.1 schon – es war nichts zu tun. "
                                           "Zigbee2MQTT startet wieder.")

    def test_the_newest_is_taken_when_it_is_played_in(self):
        self.set_up()
        newer = IMAGE + b"-9.1.3"
        self.stick.images[newer] = ("9.1.3.0", 18)
        self.files[LIST] = firmware_list(entry("9.1.1"), entry("9.1.3", image=newer))
        self.files[FOLDER + "donglepmg24_mg24_zigbee_stable_9.1.3_115200.gbl"] = newer
        self.assertEqual(self.shown()["version"], "9.1.1")   # the page still has the last look …
        status = self.ask("firmware")                         # … but playing it in looks again
        self.assertEqual(status["message"], "Der Zigbee-Stick hat jetzt die Firmware 9.1.3 (vorher 7.4.5). Zigbee2MQTT "
                                            "startet wieder.")
        self.assertEqual(self.shown()["version"], "9.1.3")

    def test_the_list_is_looked_at_twice_a_day(self):
        self.set_up()
        self.files[LIST] = firmware_list(entry("9.1.1"), entry("9.1.3"))   # the maker has a newer one meanwhile
        self.age_list(11 * 3600)
        self.assertEqual(self.shown()["version"], "9.1.1")
        self.assertEqual(self.fetched, [])
        self.age_list(13 * 3600)
        self.assertEqual(self.shown()["version"], "9.1.3")
        self.assertEqual(self.fetched, [LIST])
        self.age_list(-3600)   # the clock was set back: looked at once more
        self.shown()
        self.assertEqual(self.fetched, [LIST, LIST])

    def test_the_makers_server_gets_a_name_of_its_own(self):
        """dongle.sonoff.tech refuses Python's own name (403, as the Pi met it with 0.5.4) – the Pi gives a neutral one."""
        self.assertNotIn("python", install.STICK_AGENT.lower())
        self.assertNotRegex(install.STICK_AGENT.lower(), r"holitherm|flowtherm|antratec")   # nothing about the household
        self.set_up()
        self.age_list(13 * 3600)
        self.shown()
        self.assertEqual(self.agents, {LIST: install.STICK_AGENT})

    def test_a_refused_look_of_0_5_4_is_not_kept(self):
        """After the update from 0.5.4: its refused look (without the name) is not kept for a quarter of an hour."""
        self.set_up()
        path = self.base / install.STICK_LIST_FILE
        path.write_text(json.dumps({"type": "Dongle-PMG24", "checked": time.time(), "newest": None,
                                    "error": "Download von dongle.sonoff.tech fehlgeschlagen (HTTP Error 403: Forbidden). "
                                             "Hat der Pi Internet?"}))
        shown = self.shown()
        self.assertEqual((shown["version"], shown["error"]), ("9.1.1", None))
        self.assertEqual(self.fetched, [LIST])

    def test_a_failed_look_keeps_the_last_known(self):
        self.set_up()
        del self.files[LIST]   # the maker's server does not answer, say
        self.age_list(13 * 3600)
        shown = self.shown()
        self.assertEqual((shown["version"], shown["error"]), ("9.1.1", f"{LIST} gibt es nicht (mehr)."))
        self.files[LIST] = firmware_list(entry("9.1.1"))
        self.age_list(10 * 60)
        self.assertEqual(self.shown()["error"], f"{LIST} gibt es nicht (mehr).")   # not looked at again at once …
        self.assertEqual(self.fetched, [LIST])
        self.age_list(16 * 60)
        shown = self.shown()                                                       # … but after a quarter of an hour
        self.assertEqual((shown["version"], shown["error"]), ("9.1.1", None))
        self.assertEqual(self.fetched, [LIST, LIST])

    def test_without_the_list(self):
        del self.files[LIST]
        self.set_up()
        shown = self.shown()
        self.assertEqual((shown["model"], shown["version"], shown["error"]),
                         ("SONOFF Dongle Plus MG24", None, f"{LIST} gibt es nicht (mehr)."))
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", f"{LIST} gibt es nicht (mehr)."))
        self.assertEqual(self.z2m_commands(), [])   # nothing stopped, the stick untouched
        self.assertTrue(self.pi.z2m["active"])
        self.assertEqual(self.stick.said, [])

    def test_a_list_it_cannot_read(self):
        self.files[LIST] = b"<html>Wartungsarbeiten</html>"
        self.set_up()
        self.assertEqual(self.shown()["error"], "Die Firmware-Liste von example.invalid ist unlesbar.")
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Die Firmware-Liste von example.invalid ist unlesbar."))
        self.assertEqual(self.stick.said, [])

    def test_nothing_for_it_in_the_list(self):
        self.files[LIST] = firmware_list(*DECOYS)
        self.set_up()
        shown = self.shown()
        self.assertEqual((shown["version"], shown["error"]), (None, None))
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", "In der Firmware-Liste von example.invalid "
                                                                          "steht keine passende Firmware für den SONOFF "
                                                                          "Dongle Plus MG24."))
        self.assertEqual(self.fetched, [LIST])
        self.assertEqual(self.stick.said, [])

    def test_checked_before_anything_stops(self):
        self.set_up()
        for data, words in ((IMAGE + b"fremd", "ist nicht so groß, wie die Firmware-Liste sagt – nicht aufgespielt."),
                            (IMAGE[:-5] + b"fremd", "Prüfsumme stimmt nicht")):   # the same size, other bytes
            self.files[FILE] = data
            status = self.ask("firmware")
            self.assertEqual(status["state"], "failed")
            self.assertIn(words, status["message"])
        self.assertEqual(self.z2m_commands(), [])   # Zigbee2MQTT ran on all the time
        self.assertTrue(self.pi.z2m["active"])
        self.assertEqual(self.stick.said, [])

    def test_stopped_by_hand_it_stays_stopped(self):
        self.set_up()
        self.ask("stop")
        status = self.ask("firmware")
        self.assertEqual(status["message"], "Der Zigbee-Stick hat jetzt die Firmware 9.1.1 (vorher 7.4.5).")
        self.assertFalse(self.pi.z2m["active"])
        self.assertNotIn("firmware-start", [r["phase"] for r in self.reports])

    def test_when_it_does_not_work_zigbee2mqtt_starts_again(self):
        self.set_up()
        self.stick.silent = True
        with mock.patch.dict(install.STICK_WAIT, FAST):
            status = self.ask("firmware")
        self.assertEqual(status["state"], "failed")
        self.assertIn("Der Zigbee-Stick antwortet nicht.", status["message"])
        self.assertEqual(self.z2m_commands(), ["stop", "start"])   # with its old firmware it goes on
        self.assertTrue(self.pi.z2m["active"])

    def test_only_for_sticks_it_knows(self):
        other = "usb-ITead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_4c004e3a-if00-port0"
        self.set_up(port=other)
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Für diesen Zigbee-Stick kennt HoLiTherm keine Firmware."))
        self.assertIsNone(status["zigbee"]["stick_firmware"])
        self.assertEqual(self.fetched, [])   # no list looked at

    def test_only_once_zigbee2mqtt_is_set_up(self):
        self.ask("install")
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", "Zigbee2MQTT ist noch nicht eingerichtet."))
        self.assertIsNone(status["zigbee"]["stick_firmware"])
        self.assertEqual(self.fetched[3:], [])   # only the three programs

    def test_the_stick_unplugged(self):
        self.set_up()
        (self.root / "dev/serial/by-id" / STICK).unlink()
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", "Der Zigbee-Stick steckt nicht (mehr) am Pi."))


class ListTest(unittest.TestCase):
    """stick_newest: which entry of the maker's list is the one for the stick."""

    MAKER = {"match": "-", "model": "SONOFF Dongle Plus MG24", "type": "Dongle-PMG24", "list": LIST}

    def newest(self, *entries):
        return install.stick_newest(self.MAKER, json.loads(firmware_list(*entries)))

    def test_sonoffs_entry(self):
        """SONOFF's real entry for the stick, as its list had it on 29.11.2026 – and the real list's address."""
        real = {"name": "donglepmg24_mg24_zigbee_stable_9.1.1_115200.gbl", "dongleType": "Dongle-PMG24",
                "chipModel": "mg24", "firmwareType": "Zigbee NCP", "firmwareDesc": "stable", "version": "9.1.1",
                "baudRate": "115200", "size": 238372,
                "sha256": "62d2d33260c10af5305a82ea9731e354a9343106ebfe134d5923d8dc270a25cc"}
        self.assertEqual(install.stick_newest(install.STICK_MAKERS[0], {"firmwareList": [real]}),
                         {"version": "9.1.1", "url": "https://dongle.sonoff.tech/dongle-flasher/dongle-hardware/"
                                                     "donglepmg24_mg24_zigbee_stable_9.1.1_115200.gbl",
                          "sha256": real["sha256"], "size": 238372})

    def test_the_newest_of_those_for_it(self):
        self.assertEqual(self.newest(entry("9.1.1"), OLDER, *DECOYS)["version"], "9.1.1")
        self.assertEqual(self.newest(OLDER, entry("9.1.1"), entry("9.1.1.2"))["version"], "9.1.1.2")
        self.assertEqual(self.newest(entry("9.1.10"), entry("9.1.9"))["version"], "9.1.10")   # numbers, not letters
        self.assertIsNone(self.newest(*DECOYS))

    def test_up_to_what_zigbee2mqtt_knows(self):
        self.assertEqual(self.newest(entry("9.1.1"), entry("9.2.0"), entry("10.0.0"))["version"], "9.1.1")
        with mock.patch.object(install, "STICK_FIRMWARE_UPTO", (9, 2)):   # a newer Zigbee2MQTT
            self.assertEqual(self.newest(entry("9.1.1"), entry("9.2.0"), entry("10.0.0"))["version"], "9.2.0")

    def test_not_a_list(self):
        for data in (None, [], "kaputt", {}, {"firmwareList": "kaputt"}, {"firmwareList": [None, 3, "x", []]}):
            self.assertIsNone(install.stick_newest(self.MAKER, data))


class StickAppTest(StickSetup, AppBase):
    """The app's side: „Stick-Firmware aufspielen“ answers at once, the page follows the job."""

    def test_the_app_follows_it(self):
        self.set_up()
        self.stick.block_delay = 0.01   # the progress can be seen
        self.start_service()
        shown = self.zigbee.refresh()["zigbee"]["programs"]["stick_firmware"]
        self.assertEqual((shown["model"], shown["version"], shown["error"]), ("SONOFF Dongle Plus MG24", "9.1.1", None))
        self.assertTrue(shown["checked"])
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.firmware()["zigbee"]
            self.assertEqual((view["job"]["action"], view["job"]["state"], view["busy"]), ("firmware", "waiting",
                                                                                             "firmware"))
            with self.assertRaises(ActionError) as caught:   # nothing else meanwhile – not even a restart
                self.zigbee.restart()
            self.assertEqual(caught.exception.status, 409)
            self.assertIn("Firmware des Zigbee-Sticks", str(caught.exception))
            job = self.view_when(lambda v: v["job"]["phase"] == "firmware-write")["job"]
            self.assertEqual((job["step"], job["steps"]), (4, 6))
            view = self.view_when(lambda v: v["job"]["state"] == "done" and not v["busy"])
        self.assertEqual(view["job"]["message"], "Der Zigbee-Stick hat jetzt die Firmware 9.1.1 (vorher 7.4.5). "
                                                 "Zigbee2MQTT startet wieder.")
        lines = "\n".join(said.output)
        self.assertIn("Zigbee: Stick-Firmware angestoßen", lines)
        self.assertIn("Zigbee: Stick-Firmware fertig – Der Zigbee-Stick hat jetzt die Firmware 9.1.1", lines)

    def test_the_page_learns_when_the_list_could_not_be_read(self):
        del self.files[LIST]
        self.set_up()
        self.start_service()
        shown = self.zigbee.refresh()["zigbee"]["programs"]["stick_firmware"]
        self.assertEqual((shown["model"], shown["version"], shown["error"]),
                         ("SONOFF Dongle Plus MG24", None, f"{LIST} gibt es nicht (mehr)."))

    def test_an_interrupted_one_is_not_shown_as_running(self):
        started = (datetime.now().astimezone() - timedelta(hours=3)).isoformat(timespec="seconds")
        (self.data / install.ZIGBEE_STATUS).write_text(json.dumps(
            {"id": "0123abcd", "action": "firmware", "state": "running", "phase": "firmware-write", "started": started,
             "at": started}))
        view = self.make_zigbee().view()
        self.assertEqual((view["job"]["state"], view["busy"]), ("failed", None))
        self.assertIn("„Stick-Firmware aufspielen“", view["job"]["message"])


class StickFirmwareShownTest(unittest.TestCase):
    """What Zigbee2MQTT names as the stick's firmware (bridge/info) – the page compares it with what install.py has."""

    def test_from_bridge_info(self):
        tmp = Path(__import__("tempfile").mkdtemp()).resolve()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        broker = FakeBroker(users={"holitherm": "pw-nur-fuer-den-test"})
        self.addCleanup(broker.close)
        z2m = FakeZ2M(broker)
        z2m.start([])
        (tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": broker.port, "user": "holitherm", "password": "pw-nur-fuer-den-test"}))
        net = ZigbeeNet(tmp, retry=(0.05,))
        self.addCleanup(net.stop)
        net.start()
        deadline = time.monotonic() + 5
        while net.view().get("firmware") != "7.4.5 [GA]" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(net.view()["firmware"], "7.4.5 [GA]")
        z2m.firmware = "9.1.1 [GA]"   # after the update Zigbee2MQTT starts anew and says so
        z2m.stop()
        z2m.start()
        while net.view().get("firmware") != "9.1.1 [GA]" and time.monotonic() < deadline + 5:
            time.sleep(0.01)
        self.assertEqual(net.view()["firmware"], "9.1.1 [GA]")


if __name__ == "__main__":
    unittest.main()
