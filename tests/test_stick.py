"""Tests for „Stick-Firmware aufspielen“ (0.5.3): install.py talks to the Zigbee stick itself – ASH and EZSP, then the
stick's Gecko bootloader with XMODEM – and the app follows that like an installation.

The stick is played by tests/fake_stick.py on a pseudo terminal, systemd and the download by FakePi and the fake
download of tests/test_zigbee.py. The frames in FramingTest come from real logs of EmberZNet sticks (as bellows and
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


class StickFromAppTest(Base):
    """install.py --zigbee with the action „firmware“, as the app asks for it."""

    URL = "https://example.invalid/firmware/donglepmg24_9.1.1.gbl"

    def setUp(self):
        super().setUp()
        self.stick = FakeStick()
        self.addCleanup(self.stick.close)
        self.stick.images[IMAGE] = NEW
        offer = {**install.STICK_FIRMWARE[0], "url": self.URL, "sha256": hashlib.sha256(IMAGE).hexdigest()}
        patcher = mock.patch.object(install, "STICK_FIRMWARE", (offer,))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.files[self.URL] = IMAGE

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

    def z2m_commands(self):
        return [c[1] for c in self.pi.commands if c[:1] == ("systemctl",) and install.ZIGBEE_SERVICE in c
                and c[1] in ("stop", "start")]

    def test_firmware(self):
        self.set_up()
        self.assertEqual(self.ask("status")["zigbee"]["stick_firmware"], {"model": "SONOFF Dongle Plus MG24",
                                                                          "version": "9.1.1"})
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["action"]), ("done", "firmware"), status)
        self.assertEqual(status["message"], "Der Zigbee-Stick hat jetzt die Firmware 9.1.1 (vorher 7.4.5). Zigbee2MQTT "
                                            "startet wieder.")
        self.assertEqual(self.z2m_commands(), ["stop", "start"])
        self.assertTrue(self.pi.z2m["active"])
        phases = [r["phase"] for r in self.reports if r["phase"]]
        self.assertEqual(list(dict.fromkeys(phases)), list(install.FIRMWARE_STEPS))   # the app can follow each step
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "firmware-write"}, {(4, 6)})
        self.assertIn(100, [r["progress"] for r in self.reports if r["phase"] == "firmware-write"])
        self.assertEqual(self.fetched[-1], self.URL)
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(".download-")], [])   # cleaned up
        self.assertIn("• Firmware 9.1.1 für den SONOFF Dongle Plus MG24 geladen und geprüft", self.said)
        again = self.ask("firmware")   # once more: it has it
        self.assertEqual(again["message"], "Der Zigbee-Stick hat die Firmware 9.1.1 schon – es war nichts zu tun. "
                                           "Zigbee2MQTT startet wieder.")

    def test_checked_before_anything_stops(self):
        self.set_up()
        self.files[self.URL] = IMAGE + b"fremd"
        status = self.ask("firmware")
        self.assertEqual(status["state"], "failed")
        self.assertIn("Prüfsumme stimmt nicht", status["message"])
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
                         ("failed", "Für diesen Zigbee-Stick hat HoLiTherm keine Firmware."))
        self.assertIsNone(status["zigbee"]["stick_firmware"])

    def test_only_once_zigbee2mqtt_is_set_up(self):
        self.ask("install")
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", "Zigbee2MQTT ist noch nicht eingerichtet."))
        self.assertIsNone(status["zigbee"]["stick_firmware"])

    def test_the_stick_unplugged(self):
        self.set_up()
        (self.root / "dev/serial/by-id" / STICK).unlink()
        status = self.ask("firmware")
        self.assertEqual((status["state"], status["message"]), ("failed", "Der Zigbee-Stick steckt nicht (mehr) am Pi."))


class StickAppTest(AppBase, StickFromAppTest):
    """The app's side: „Stick-Firmware aufspielen“ answers at once, the page follows the job."""

    test_firmware = test_checked_before_anything_stops = test_stopped_by_hand_it_stays_stopped = None
    test_when_it_does_not_work_zigbee2mqtt_starts_again = test_only_for_sticks_it_knows = None
    test_only_once_zigbee2mqtt_is_set_up = test_the_stick_unplugged = None

    def test_the_app_follows_it(self):
        self.set_up()
        self.stick.block_delay = 0.01   # the progress can be seen
        self.start_service()
        view = self.zigbee.refresh()["zigbee"]
        self.assertEqual(view["programs"]["stick_firmware"], {"model": "SONOFF Dongle Plus MG24", "version": "9.1.1"})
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
