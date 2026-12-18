"""Tests for „Als Thread-Stick einrichten“ (0.5.8): a second SONOFF stick next to the Zigbee stick gets the Thread
firmware (OpenThread RCP) from SONOFF's list – the radio for Matter devices with Thread. install.py plays it in over
the same way as the Zigbee firmware (EmberZNet → its bootloader → XMODEM) and then asks the new firmware for its
version in Spinel, the language of OpenThread's radio firmware.

Both sticks are played by tests/fake_stick.py on pseudo terminals, systemd and the downloads by FakePi and the fake
download of tests/test_zigbee.py. SpinelFramingTest checks the frame check against the standard's own check value;
everything else is only simulated – whether a real SONOFF Dongle Plus MG24 takes SONOFF's real Thread file this way,
and how its Thread firmware answers, is not checked by this.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_stick import THREAD_BUILD, FakeStick, fcs16, hdlc  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from test_stick import DECOYS, FAST, FOLDER, LIST, OLDER, StickSetup, entry, firmware_list  # noqa: E402
from test_zigbee import STICK, AppBase, Base  # noqa: E402

SECOND = "usb-SONOFF_SONOFF_Dongle_Plus_MG24_5c3e9b71-if00-port0"   # made up: the second stick, to become the Thread one
THREAD_IMAGE = b"\xeb\x17\xa6\x03" + bytes(range(255, -1, -1)) * 9 + b"openthread-rcp"   # a made-up file, 2.3 KB
THREAD_FILE = FOLDER + "donglepmg24_mg24_openthread_stable_2.4.4_115200.gbl"
WAIT = {**FAST, "spinel": 1.0}   # sticks that do not answer: seconds, not minutes


def thread_entry(version, **changes):
    """An entry for the Thread firmware in the maker's list, as in SONOFF's FIRMWARE_LIST.json."""
    return entry(version, THREAD_IMAGE, **{"name": f"donglepmg24_mg24_openthread_stable_{version}_115200.gbl",
                                           "firmwareType": "OpenThread RCP", **changes})


class SpinelFramingTest(unittest.TestCase):
    def test_the_frame_check(self):
        self.assertEqual(install.hdlc_fcs(b"123456789"), 0x906E)   # CRC-16/X-25's check value, as the standard gives it
        self.assertEqual(fcs16(b"123456789"), 0x906E)              # the fake stick's own

    def test_reserved_bytes_are_escaped(self):
        data = bytes((0x81, 0x7E, 0x7D, 0x11, 0x13, 0xF8, 0x20))
        frame = install.hdlc_frame(data)
        self.assertEqual(frame[:13], bytes((0x7E, 0x81, 0x7D, 0x5E, 0x7D, 0x5D, 0x7D, 0x31, 0x7D, 0x33, 0x7D, 0xD8,
                                            0x20)))
        self.assertEqual(frame[-1], 0x7E)
        self.assertEqual(frame, hdlc(data))   # as the fake stick writes it

    def test_no_question_presses_a_key_of_the_bootloader(self):
        """A stick that waits in its bootloader takes „1“, „2“, „3“ and a new line as keys – none of the Spinel frames
        may carry one, else asking whether a Thread firmware runs could start an upload or a broken firmware."""
        for tid in range(1, 16):
            for command, data in ((install.SPINEL_GET, bytes((install.SPINEL_NCP_VERSION,))),
                                  (install.SPINEL_RESET, bytes((install.SPINEL_TO_BOOTLOADER,)))):
                frame = install.hdlc_frame(bytes((0x80 | tid, command)) + data)
                self.assertFalse(set(frame) & set(b"123\r\n"), (tid, frame.hex(" ")))

    def test_versions(self):
        self.assertEqual(install.thread_version("SL-OPENTHREAD/2.4.4.0_GitHub-7074a43e4; EFR32; Mar 13 2024 13:35:35"),
                         "2.4.4.0")
        self.assertEqual(install.thread_version("SL-OPENTHREAD/2.4.4.0" + THREAD_BUILD), "2.4.4.0")
        self.assertIsNone(install.thread_version("OPENTHREAD/thread-reference-20230119-01234; EFR32"))


class ThreadFlashTest(unittest.TestCase):
    """install.thread_flash() against the simulated stick – as SONOFF sells it, with EmberZNet."""

    def setUp(self):
        self.stick = FakeStick(firmware="7.4.4.0")
        self.addCleanup(self.stick.close)
        self.stick.images[THREAD_IMAGE] = ("2.4.4.0", None)
        self.phases, self.said = [], []
        for patcher in (mock.patch.object(install, "say", lambda text="": self.said.append(text)),
                        mock.patch.dict(install.STICK_WAIT, WAIT)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def flash(self, wanted="2.4.4"):
        return install.thread_flash(Path(self.stick.path), THREAD_IMAGE, wanted,
                                    lambda name, progress=None: self.phases.append((name, progress)))

    def fails(self, words):
        with self.assertRaises(install.InstallError) as caught:
            self.flash()
        self.assertIn(words, str(caught.exception))
        return str(caught.exception)

    def test_from_emberznet(self):
        self.assertEqual(self.flash(), ("Zigbee-Firmware 7.4.4", "2.4.4.0"))
        self.assertEqual(self.stick.said_once(), ["rst", "version", "launch", "menu", "upload", "complete", "run",
                                                  "spinel-version"])
        self.assertEqual(self.stick.uploads, [THREAD_IMAGE + b"\xff" * (-len(THREAD_IMAGE) % 128)])
        self.assertEqual((self.stick.mode, self.stick.firmware, self.stick.protocol), ("app", "2.4.4.0", None))
        names = [name for name, _ in self.phases]
        self.assertEqual(list(dict.fromkeys(names)), ["firmware-enter", "firmware-write", "firmware-check"])
        self.assertIn(("firmware-write", 100), self.phases)
        self.assertIn("• Auf dem Stick: EmberZNet 7.4.4.0 (EZSP 13) – er bekommt die Thread-Firmware", self.said)
        self.assertIn("• Gecko Bootloader v2.04.02: spiele die Thread-Firmware auf", self.said)
        self.assertIn(f"• Der Stick hat jetzt: SL-OPENTHREAD/2.4.4.0{THREAD_BUILD}", self.said)

    def test_nothing_to_do_when_it_has_it(self):
        self.stick.firmware, self.stick.protocol = "2.4.4.0", None
        self.assertEqual(self.flash(), ("Thread-Firmware 2.4.4", "2.4.4.0"))
        self.assertEqual((self.stick.said, self.stick.uploads), (["spinel-version"], []))
        self.stick.firmware = "2.5.0.0"   # a newer one stays too
        self.assertEqual(self.flash(), ("Thread-Firmware 2.5.0", "2.5.0.0"))

    def test_an_older_one_through_its_bootloader(self):
        self.stick.firmware, self.stick.protocol = "2.4.3.0", None
        self.assertEqual(self.flash(), ("Thread-Firmware 2.4.3", "2.4.4.0"))
        self.assertEqual(self.stick.said_once(), ["spinel-version", "spinel-reset", "menu", "upload", "complete", "run",
                                                  "spinel-version"])

    def test_a_thread_firmware_that_does_not_open_its_bootloader(self):
        self.stick.firmware, self.stick.protocol, self.stick.spinel_boot = "2.4.3.0", None, False
        self.assertEqual(self.fails("öffnet ihren Flash-Modus nicht"),
                         "Die Thread-Firmware auf dem Stick öffnet ihren Flash-Modus nicht – so lässt sie sich von hier "
                         "aus nicht erneuern. Sie läuft unverändert weiter.")
        self.assertEqual((self.stick.mode, self.stick.firmware, self.stick.uploads), ("app", "2.4.3.0", []))

    def test_waiting_in_its_bootloader(self):
        self.stick.mode, self.stick.app_ok = "boot", False   # an earlier try broke off
        self.assertEqual(self.flash(), (None, "2.4.4.0"))
        self.assertIn("• Der Stick wartet schon in seinem Bootloader – ein früherer Versuch kam nicht ans Ende", self.said)

    def test_broken_twice_the_stick_waits_in_its_bootloader(self):
        self.stick.cancel_at = 4
        self.assertEqual(self.fails("Der Stick hat das Aufspielen abgebrochen."),
                         "Der Stick hat das Aufspielen abgebrochen. Er wartet jetzt in seinem Flash-Modus. Bitte noch "
                         "einmal „Als Thread-Stick einrichten“ drücken.")
        self.assertEqual((self.stick.mode, self.stick.app_ok), ("boot", False))
        self.stick.cancel_at = None   # pressed again: from its bootloader
        self.assertEqual(self.flash(), (None, "2.4.4.0"))

    def test_a_file_refused_at_once_leaves_the_old_firmware(self):
        self.stick.wrong_chip = True
        self.fails("Der Stick hat das Aufspielen abgebrochen. Er läuft mit seiner bisherigen Firmware weiter.")
        self.assertEqual((self.stick.mode, self.stick.firmware, self.stick.protocol), ("app", "7.4.4.0", 13))

    def test_a_refused_file_leaves_an_old_thread_firmware(self):
        self.stick.firmware, self.stick.protocol, self.stick.wrong_chip = "2.4.3.0", None, True
        self.fails("Er läuft mit seiner bisherigen Firmware weiter.")
        self.assertEqual((self.stick.mode, self.stick.firmware), ("app", "2.4.3.0"))

    def test_a_file_that_is_no_thread_firmware(self):
        self.stick.images[THREAD_IMAGE] = ("9.1.1.0", 18)   # its bootloader takes it – then EmberZNet runs again
        self.fails("Die Thread-Firmware meldet sich nicht – der Stick wartet in seinem Flash-Modus.")

    def test_a_silent_stick(self):
        self.stick.silent = True
        self.assertEqual(self.fails("Der Thread-Stick antwortet nicht."),
                         "Der Thread-Stick antwortet nicht. Bitte ihn einmal ab- und wieder anstecken und es dann noch "
                         "einmal versuchen.")

    def test_not_while_another_program_has_it(self):
        fd = os.open(self.stick.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)   # as a border router would lock it
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.fails("Den Thread-Stick benutzt gerade ein anderes Programm.")
        self.assertEqual(self.stick.said, [])


class ThreadSetup(StickSetup):
    """Zigbee2MQTT's stick and a second one, both played by FakeStick – and the maker's list with a Thread firmware."""

    def setUp(self):
        super().setUp()
        self.second = FakeStick(firmware="7.4.4.0")   # as SONOFF sells it
        self.addCleanup(self.second.close)
        self.second.images[THREAD_IMAGE] = ("2.4.4.0", None)
        self.files[LIST] = firmware_list(
            entry("9.1.1"), OLDER, *DECOYS, thread_entry("2.4.4"), thread_entry("2.4.3"),
            thread_entry("2.5.0", firmwareDesc="beta"), thread_entry("2.4.5", baudRate="460800"),
            thread_entry("2.4.5", dongleType="ZBDongle-E"), thread_entry("2.4.5", firmwareType="Multiprotocol RCP"),
            "kaputt")
        self.files[THREAD_FILE] = THREAD_IMAGE
        patcher = mock.patch.dict(install.STICK_WAIT, WAIT)
        patcher.start()
        self.addCleanup(patcher.stop)

    def plug_second(self, name=SECOND):
        by_id = self.root / "dev/serial/by-id"
        by_id.mkdir(parents=True, exist_ok=True)
        (by_id / name).symlink_to(self.second.path)

    def thread_request(self, port=SECOND):
        return json.dumps({"id": "0123abcf", "action": "thread", "port": port})

    def thread_shown(self):
        return self.ask("status")["zigbee"]["thread"]


class ThreadFromAppTest(ThreadSetup, Base):
    """install.py --zigbee with the action „thread“, as the app asks for it – and what „status“ reports for it."""

    def test_a_second_stick_becomes_the_thread_stick(self):
        self.set_up()
        self.assertIsNone(self.thread_shown())   # only the Zigbee stick: nothing to show
        self.plug_second()
        shown = self.thread_shown()
        self.assertEqual({key: shown[key] for key in ("port", "firmware", "candidates", "plugged", "model", "newest",
                                                      "error")},
                         {"port": None, "firmware": None, "candidates": [SECOND], "plugged": False,
                          "model": "SONOFF Dongle Plus MG24", "newest": "2.4.4", "error": None})
        self.assertTrue(shown["checked"])
        self.fetched.clear()
        status = self.ask(self.thread_request())
        self.assertEqual((status["state"], status["action"]), ("done", "thread"), status)
        self.assertEqual(status["message"], "Der Thread-Stick ist eingerichtet: Er hat jetzt die Thread-Firmware 2.4.4 "
                                            "(vorher Zigbee-Firmware 7.4.4).")
        self.assertEqual(self.fetched, [LIST, THREAD_FILE])   # the list once more right before – then the file
        self.assertEqual(self.agents[THREAD_FILE], install.STICK_AGENT)
        self.assertEqual((self.z2m_commands(), self.pi.z2m["active"]), ([], True))   # Zigbee went on meanwhile …
        self.assertEqual(self.stick.said, [])                                        # … its stick was not touched
        phases = [r["phase"] for r in self.reports if r["phase"]]
        self.assertEqual(list(dict.fromkeys(phases)), list(install.THREAD_STEPS))
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "firmware-write"}, {(3, 4)})
        self.assertIn("• Thread-Firmware 2.4.4 für den SONOFF Dongle Plus MG24 geladen und geprüft", self.said)
        shown = status["zigbee"]["thread"]
        self.assertEqual((shown["port"], shown["firmware"], shown["plugged"], shown["candidates"], shown["newest"]),
                         (SECOND, "2.4.4.0", True, [], "2.4.4"))
        kept = json.loads((self.root / install.THREAD_DIR.lstrip("/") / install.THREAD_STICK).read_text())
        self.assertEqual((kept["port"], kept["firmware"]), (SECOND, "2.4.4.0"))
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(".download-")], [])   # cleaned up
        again = self.ask(self.thread_request())   # once more: it has it
        self.assertEqual(again["message"], "Der Stick hat die Thread-Firmware 2.4.4 schon – es war nichts "
                                           "aufzuspielen. Er ist jetzt der Thread-Stick.")

    def test_never_the_zigbee_stick(self):
        self.set_up()
        self.plug_second()
        self.fetched.clear()
        status = self.ask(self.thread_request(STICK))
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Das ist der Zigbee-Stick – er bleibt, wie er ist. Der Thread-Stick ist ein zweiter "
                                    "Stick."))
        self.assertEqual((self.stick.said, self.second.said, self.fetched), ([], [], []))

    def test_only_once_zigbee_is_set_up(self):
        self.ask("install")
        self.plug()
        self.plug_second()
        self.assertIsNone(self.thread_shown())   # the first stick has to become the Zigbee stick
        status = self.ask(self.thread_request())
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Erst Zigbee einrichten – der Thread-Stick ist ein zweiter Stick neben dem "
                                    "Zigbee-Stick."))
        self.assertEqual(self.second.said, [])

    def test_only_for_sticks_it_knows(self):
        self.set_up()
        other = "usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_4f8e2a17-if00-port0"   # made up
        self.plug_second(other)
        self.assertIsNone(self.thread_shown())
        status = self.ask(self.thread_request(other))
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Für diesen Stick kennt HoLiTherm keine Thread-Firmware."))
        self.assertEqual(self.second.said, [])

    def test_the_stick_unplugged(self):
        self.set_up()
        status = self.ask(self.thread_request())
        self.assertEqual((status["state"], status["message"]), ("failed", "Der Stick steckt nicht (mehr) am Pi."))

    def test_only_a_stick_by_its_name(self):
        for request in ({"action": "thread"}, {"action": "thread", "port": "../../ttyUSB0"},
                        {"action": "thread", "port": 7}):
            status = self.ask(json.dumps({"id": "0123abcf", **request}))
            self.assertEqual((status["state"], status["message"]), ("failed", "Unbekannter Stick."))

    def test_no_thread_firmware_in_the_list(self):
        self.files[LIST] = firmware_list(entry("9.1.1"), thread_entry("2.4.5", firmwareDesc="beta"))
        self.set_up()
        self.plug_second()
        self.assertIsNone(self.thread_shown()["newest"])
        status = self.ask(self.thread_request())
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "In der Firmware-Liste von example.invalid steht keine passende Thread-Firmware "
                                    "für den SONOFF Dongle Plus MG24."))
        self.assertEqual(self.second.said, [])

    def test_a_file_that_is_not_the_listed_one(self):
        self.files[THREAD_FILE] = THREAD_IMAGE[:-1] + b"?"   # same size, other content
        self.set_up()
        self.plug_second()
        status = self.ask(self.thread_request())
        self.assertEqual(status["state"], "failed")
        self.assertIn("Prüfsumme stimmt nicht", status["message"])
        self.assertEqual(self.second.said, [])   # checked before the stick is asked anything

    def test_zigbee_never_takes_the_thread_stick(self):
        self.set_up()
        self.plug_second()
        self.assertEqual(self.ask(self.thread_request())["state"], "done")
        status = self.ask(self.setup_request(port=SECOND))
        self.assertEqual((status["state"], status["message"]),
                         ("failed", "Das ist der Thread-Stick – für Zigbee bitte den anderen Stick wählen."))
        status = self.ask(json.dumps({"id": "0123abce", "action": "setup", "channel": 25}))   # none named: the other
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(install.zigbee2mqtt_unit_port(self.root), STICK)

    def test_a_list_kept_by_0_5_7_is_looked_at_anew(self):
        self.set_up()
        path = self.base / install.STICK_LIST_FILE
        kept = json.loads(path.read_text())
        del kept["thread"]   # 0.5.7 did not look for the Thread firmware
        path.write_text(json.dumps(kept))
        self.plug_second()
        self.fetched.clear()
        self.assertEqual(self.thread_shown()["newest"], "2.4.4")
        self.assertEqual(self.fetched, [LIST])
        self.fetched.clear()
        self.thread_shown()
        self.assertEqual(self.fetched, [])   # then not again so soon

    def test_the_thread_stick_pulled_out(self):
        self.set_up()
        self.plug_second()
        self.assertEqual(self.ask(self.thread_request())["state"], "done")
        (self.root / "dev/serial/by-id" / SECOND).unlink()
        shown = self.thread_shown()
        self.assertEqual((shown["port"], shown["plugged"], shown["firmware"]), (SECOND, False, "2.4.4.0"))
        status = self.ask(self.thread_request())
        self.assertEqual(status["message"], "Der Stick steckt nicht (mehr) am Pi.")


class ThreadAppTest(ThreadSetup, AppBase):
    """The app's side: „Als Thread-Stick einrichten“ answers at once, the page follows the job."""

    def test_the_app_follows_it(self):
        self.set_up()
        self.plug_second()
        self.second.block_delay = 0.01   # the progress can be seen
        self.start_service()
        shown = self.zigbee.refresh()["zigbee"]["programs"]["thread"]
        self.assertEqual((shown["port"], shown["candidates"], shown["model"], shown["newest"]),
                         (None, [SECOND], "SONOFF Dongle Plus MG24", "2.4.4"))
        for wrong in (None, "../../ttyUSB0", 7):
            with self.assertRaises(ActionError) as caught:
                self.zigbee.thread(wrong)
            self.assertEqual(caught.exception.status, 400)
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.thread(SECOND)["zigbee"]
            self.assertEqual((view["job"]["action"], view["job"]["state"], view["busy"]), ("thread", "waiting",
                                                                                           "thread"))
            with self.assertRaises(ActionError) as caught:   # nothing else meanwhile
                self.zigbee.firmware()
            self.assertEqual(caught.exception.status, 409)
            self.assertIn("Thread-Stick wird gerade eingerichtet", str(caught.exception))
            job = self.view_when(lambda v: v["job"]["phase"] == "firmware-write")["job"]
            self.assertEqual((job["step"], job["steps"]), (3, 4))
            view = self.until(lambda: (lambda v: v if v["job"]["state"] == "done" and not v["busy"] else None)(
                self.zigbee.view()), seconds=15)
        self.assertEqual(view["job"]["message"], "Der Thread-Stick ist eingerichtet: Er hat jetzt die Thread-Firmware "
                                                 "2.4.4 (vorher Zigbee-Firmware 7.4.4).")
        shown = view["programs"]["thread"]
        self.assertEqual((shown["port"], shown["plugged"], shown["firmware"], shown["candidates"]),
                         (SECOND, True, "2.4.4.0", []))
        lines = "\n".join(said.output)
        self.assertIn("Zigbee: Thread-Stick angestoßen", lines)
        self.assertIn("Zigbee: Thread-Stick fertig – Der Thread-Stick ist eingerichtet", lines)

    def test_nothing_shown_without_a_second_stick(self):
        self.set_up()
        self.start_service()
        self.assertIsNone(self.zigbee.refresh()["zigbee"]["programs"]["thread"])

    def test_an_interrupted_one_is_not_shown_as_running(self):
        started = (datetime.now().astimezone() - timedelta(hours=3)).isoformat(timespec="seconds")
        (self.data / install.ZIGBEE_STATUS).write_text(json.dumps(
            {"id": "0123abcd", "action": "thread", "state": "running", "phase": "firmware-write", "started": started,
             "at": started}))
        view = self.make_zigbee().view()
        self.assertEqual((view["job"]["state"], view["busy"]), ("failed", None))
        self.assertIn("„Als Thread-Stick einrichten“", view["job"]["message"])


if __name__ == "__main__":
    unittest.main()
