"""Tests for „Kamera-Programm einrichten“ (0.5.25): install.py loads, starts, stops, updates and removes the program that
fetches the live picture of a camera; the app asks for it and shows it.

The program is played by tests/fake_go2rtc.py (the answers of the real go2rtc 1.11.0, recorded in a test Linux), systemd and
the Pi by CameraPi. Nothing is loaded from the internet here. No camera, no real Raspberry Pi.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_go2rtc import Camera, FakeGo2rtc  # noqa: E402
from heizapp.kamera import Cameras, Program  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from heizapp.store import DataStore  # noqa: E402
from heizapp.support import Support  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from test_install import Base as InstallBase  # noqa: E402
from test_matter_setup import MatterPi  # noqa: E402
from test_thread_router import RouterSetup  # noqa: E402
from test_zigbee import AppBase, Base  # noqa: E402

UNIT = install.CAMERA_SERVICE_UNIT.lstrip("/")
FOLDER = install.CAMERA_DIR.lstrip("/")
FILE, NEWER = b"\x7fELF go2rtc 1.11.0", b"\x7fELF go2rtc 1.12.0"
URL = "https://github.com/AlexxIT/go2rtc/releases/download/v{}/go2rtc_linux_arm64"


class CameraPi(MatterPi):
    """The Pi of the Matter tests, with the camera program's service: its program is a FakeGo2rtc."""

    def __init__(self, root: Path):
        super().__init__(root)
        self.go2rtc = FakeGo2rtc(root / install.CAMERA_RUN.lstrip("/"))
        self.camera = {"enabled": False, "active": False, "failed": False, "restarts": 0}
        self.camera_silent = False      # it starts, but never answers
        self.camera_journal = ""
        self.camera_delay = None        # called instead of its start – for the demo: a while later

    def execute(self, cmd, env, timeout=None):
        if cmd[0] == "systemctl" and install.CAMERA_SERVICE in cmd:
            self.commands.append(cmd)
            return self.camera_service(cmd[1], "--now" in cmd)
        if cmd[:3] == ("journalctl", "-u", install.CAMERA_SERVICE):
            return 0, self.camera_journal, ""
        return super().execute(cmd, env, timeout)

    def camera_service(self, verb, now):
        s, unit = self.camera, self.root / UNIT
        if verb == "show":
            state = "active" if s["active"] else "failed" if s["failed"] else "inactive"
            sub = {"active": "running", "failed": "failed", "inactive": "dead"}[state]
            return 0, (f"ActiveState={state}\nSubState={sub}\nUnitFileState={'enabled' if s['enabled'] else 'disabled'}\n"
                       f"NRestarts={s['restarts']}\n"), ""
        if verb == "is-active":
            return (0, "active\n", "") if s["active"] else (3, "inactive\n", "")
        if verb in ("enable", "restart", "start") and not unit.exists():
            return 5, "", f"Failed to {verb} {install.CAMERA_SERVICE}.service: Unit not found.\n"
        if verb in ("enable", "disable"):
            s["enabled"] = verb == "enable"
        if verb in ("disable", "stop", "restart", "try-restart") and (now or verb != "disable"):
            was, s["active"] = s["active"], False
            self.go2rtc.stop()
            if verb == "try-restart" and not was:
                return 0, "", ""
        if verb in ("restart", "start", "try-restart") or (verb == "enable" and now):
            base = self.root / FOLDER
            if not (os.access(base / "go2rtc", os.X_OK) and (base / install.CAMERA_CONFIG).is_file()):
                return 1, "", "Job failed: program is missing\n"
            if not s["active"]:
                s.update(active=True, failed=False, restarts=0)   # systemd counts anew after a start by hand
                if self.camera_delay:
                    self.camera_delay()
                elif not self.camera_silent:
                    self.go2rtc.start()
        return 0, "", ""


class CameraSetup(RouterSetup):
    """A Pi without the Zigbee programs, without Matter: the camera program needs none of them."""

    def setUp(self):
        super().setUp()
        self.pi = CameraPi(self.root)
        self.addCleanup(self.pi.router.stop)
        self.addCleanup(self.pi.go2rtc.stop)
        self.release("1.11.0", FILE)

    def release(self, version, file):
        """What this HoLiTherm loads from now on – and that it is there on GitHub."""
        program = {**install.CAMERA_PROGRAM, "version": version, "sha256": {"arm64": hashlib.sha256(file).hexdigest()}}
        patcher = mock.patch.object(install, "CAMERA_PROGRAM", program)
        patcher.start()
        self.addCleanup(patcher.stop)
        if hasattr(self, "files"):
            self.files[URL.format(version)] = file

    def set_up_camera(self):
        status = self.ask("camera")
        self.assertEqual((status["state"], status["message"]), ("done", "Das Kamera-Programm läuft."), status)
        for each in (self.pi.commands, self.reports, self.said, self.fetched):
            each.clear()
        return status

    def shown(self):
        """What the page gets."""
        return self.ask("status")["zigbee"]["camera"]

    def folders(self):
        return sorted(p.name for p in (self.root / FOLDER).iterdir())

    def downloads(self):
        return [url for url in self.fetched if "go2rtc" in url]

    def did(self):
        return [c[1] for c in self.pi.commands if c[0] == "systemctl" and install.CAMERA_SERVICE in c
                and c[1] not in ("show", "is-active")]


class ProgramTest(unittest.TestCase):
    def test_what_is_loaded(self):
        """One version, from GitHub, and only if it is exactly this file."""
        program = install.CAMERA_PROGRAM
        self.assertEqual(install.CAMERA_URL.format(version=program["version"], arch="arm64"), URL.format("1.11.0"))
        self.assertEqual((set(program["sha256"]), set(program["load_mb"])), ({"arm64", "amd64"}, {"arm64", "amd64"}))
        for digest in program["sha256"].values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")


class CameraFromAppTest(CameraSetup, Base):
    """install.py --zigbee, as holitherm-zigbee.service runs it for Verbindungen › Kameras."""

    def test_set_up_from_nothing(self):
        status = self.ask("camera")
        self.assertEqual((status["state"], status["message"]), ("done", "Das Kamera-Programm läuft."), status)
        self.assertEqual(list(dict.fromkeys(r["phase"] for r in self.reports if r["phase"])), list(install.CAMERA_STEPS))
        self.assertIn(50, [r["progress"] for r in self.reports if r["phase"] == "camera-program"])
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "camera-program"}, {(2, 3)})
        self.assertEqual(self.downloads(), [URL.format("1.11.0")])
        self.assertEqual(self.folders(), ["go2rtc", "go2rtc-1.11.0", "go2rtc.yaml", "installed.json"])
        program = self.root / FOLDER / "go2rtc"
        self.assertEqual((os.readlink(program), program.read_bytes(), program.stat().st_mode & 0o777),
                         ("go2rtc-1.11.0", FILE, 0o755))
        self.assertEqual(self.did(), ["enable", "restart"])
        shown = {k: v for k, v in self.shown().items() if k != "free_mb"}
        self.assertEqual(shown, {"present": True, "enabled": True, "active": True, "failed": False, "restarts": 0, "log": None,
                                 "arch_ok": True, "version": "1.11.0", "wanted": "1.11.0", "outdated": False, "load_mb": 5,
                                 "need_mb": 50})
        # nothing else was touched: no Zigbee program, no Matter program, no Bluetooth
        self.assertFalse(any((self.root / d.lstrip("/")).exists() for d in (install.MATTER_DIR, install.ROUTER_DIR)))

    def test_what_it_may_do(self):
        """Its own user, no rights, nothing to write to, of the network only the home network – and it listens nowhere."""
        self.set_up_camera()
        unit = (self.root / UNIT).read_text().splitlines()
        for line in ("User=holitherm-kamera", "Group=holitherm", "RuntimeDirectory=holitherm-kamera",
                     "RuntimeDirectoryMode=0750", "UMask=0007", "ExecStart=/opt/holitherm-kamera/go2rtc -config "
                     "/opt/holitherm-kamera/go2rtc.yaml", "Restart=always", "IPAddressDeny=any",
                     "IPAddressAllow=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16", "RestrictAddressFamilies=AF_UNIX AF_INET",
                     "CapabilityBoundingSet=", "NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=yes",
                     "PrivateDevices=yes"):
            self.assertIn(line, unit)
        settings = (self.root / FOLDER / "go2rtc.yaml").read_text()
        self.assertIn("  modules: [api, rtsp, mp4]\n", settings)   # nothing that starts other programs
        self.assertEqual(re.findall(r"^  (?:unix_)?listen: (.*)$", settings, re.M),
                         ['""', "/run/holitherm-kamera/api.sock", '""'])
        self.assertIn("  allow_paths: [/api, /api/streams, /api/stream.mp4]\n", settings)   # neither its page nor its settings
        self.assertNotIn("streams:", settings)
        self.assertEqual((self.root / FOLDER).stat().st_mode & 0o777, 0o755)
        self.assertIn(install.CAMERA_USER, self.pi.users)

    def test_the_user(self):
        self.ask("camera")
        added = next(c for c in self.pi.commands if c[0] == "useradd")
        self.assertEqual(added[-1], install.CAMERA_USER)
        self.assertTrue({"--system", "--no-create-home", "/usr/sbin/nologin"} <= set(added), added)

    # ------------------------------------------------------------------ what can go wrong
    def nothing_left(self):
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertNotIn(install.CAMERA_USER, self.pi.users)
        self.assertFalse(self.shown()["present"])

    def test_what_it_needs(self):
        self.pi.arch = "armhf"
        self.refused("Für Kameras braucht der Pi ein 64-Bit-System (Raspberry Pi OS 64-bit) – hier läuft „armhf“.", "camera")
        self.assertFalse(self.shown()["arch_ok"])
        self.pi.arch = "arm64"
        with mock.patch.object(install, "free_mb", lambda path: 30):
            self.refused("Auf der Speicherkarte sind nur noch 30 MB frei – das Kamera-Programm braucht etwa 50 MB.", "camera")
        self.assertEqual(self.downloads(), [])
        self.nothing_left()

    def test_a_first_try_that_fails_leaves_nothing(self):
        url = URL.format("1.11.0")
        self.files[url] = FILE + b"x"
        self.refused(f"Die Datei von {url} ist nicht die erwartete (Prüfsumme stimmt nicht)", "camera")
        self.nothing_left()
        del self.files[url]
        self.refused("gibt es nicht (mehr)", "camera")
        self.nothing_left()
        self.files[url] = FILE
        self.pi.camera_silent = True
        self.pi.camera_journal = "WRN error=EOF url=rtsp://eva:geheim@192.168.1.61/x\nmarker\n"
        status = self.refused("Das Kamera-Programm meldet sich nach einer halben Minute noch nicht.", "camera")
        self.assertIn("marker", status["details"])
        self.assertIn("url=rtsp://•••@192.168.1.61/x", status["details"])
        self.assertNotIn("geheim", json.dumps(status))
        self.nothing_left()
        self.pi.camera_silent = False
        self.set_up_camera()

    def test_again(self):
        """Only what is missing – or broken."""
        self.set_up_camera()
        self.ask("camera")
        self.assertEqual(self.downloads(), [])
        (self.root / FOLDER / "go2rtc-1.11.0").write_bytes(b"halb")
        self.assertEqual(self.ask("camera")["state"], "done")
        self.assertEqual((self.downloads(), (self.root / FOLDER / "go2rtc").read_bytes()), ([URL.format("1.11.0")], FILE))

    def test_a_newer_program(self):
        self.set_up_camera()
        self.release("1.12.0", NEWER)
        shown = self.shown()
        self.assertEqual((shown["version"], shown["wanted"], shown["outdated"], shown["active"]),
                         ("1.11.0", "1.12.0", True, True))
        self.set_up_camera()
        self.assertEqual(self.folders(), ["go2rtc", "go2rtc-1.12.0", "go2rtc.yaml", "installed.json"])
        self.assertEqual((self.root / FOLDER / "go2rtc").read_bytes(), NEWER)
        self.assertFalse(self.shown()["outdated"])

    def test_a_newer_program_that_does_not_start(self):
        """Back to the one that ran before: the cameras go on working."""
        self.set_up_camera()
        self.release("1.12.0", NEWER)
        for wrong in ("silent", "missing", "other"):
            self.pi.camera_silent = wrong == "silent"
            self.files[URL.format("1.12.0")] = NEWER if wrong != "other" else b"etwas anderes"
            if wrong == "missing":
                del self.files[URL.format("1.12.0")]
            (self.root / FOLDER / "go2rtc-1.12.0").unlink(missing_ok=True)
            self.assertEqual(self.ask("camera")["state"], "failed", wrong)
            self.assertEqual((self.root / FOLDER / "go2rtc").read_bytes(), FILE, wrong)
            shown = self.shown()
            self.assertEqual((shown["present"], shown["enabled"], shown["active"], shown["version"], shown["outdated"]),
                             (True, True, True, "1.11.0", True), wrong)

    # ------------------------------------------------------------------ afterwards
    def test_stop_and_start(self):
        for action in ("camera-start", "camera-stop"):
            self.refused("Das Kamera-Programm ist noch nicht eingerichtet.", action)
        self.set_up_camera()
        self.assertEqual(self.ask("camera-stop")["message"], "Das Kamera-Programm ist angehalten.")
        shown = self.shown()
        self.assertEqual((shown["present"], shown["enabled"], shown["active"]), (True, False, False))   # also at the next start
        self.assertEqual(self.ask("camera-start")["message"], "Das Kamera-Programm startet.")
        shown = self.shown()
        self.assertTrue(shown["active"] and shown["enabled"])

    def test_remove_and_set_up_again(self):
        self.assertEqual(self.ask("camera-remove")["message"], "Das Kamera-Programm ist entfernt.")   # there is none
        self.set_up_camera()
        self.assertEqual(self.ask("camera-remove")["message"], "Das Kamera-Programm ist entfernt.")
        self.nothing_left()
        self.set_up_camera()

    def test_its_messages_when_something_is_wrong(self):
        self.set_up_camera()
        self.pi.camera_journal = "ERR url=rtsp://eva:geheim@192.168.1.61/x\nmarker\n"
        self.assertIsNone(self.shown()["log"])   # it answers: nobody needs them
        self.pi.go2rtc.stop()
        self.pi.camera["restarts"] = 3
        shown = self.shown()
        self.assertEqual(shown["restarts"], 3)
        self.assertIn("marker", shown["log"])
        self.assertNotIn("geheim", shown["log"])

    def test_the_line_in_the_protocol(self):
        self.assertEqual(install.camera_text(self.pi, self.root), "nicht eingerichtet")
        self.set_up_camera()
        self.assertEqual(install.camera_text(self.pi, self.root), "go2rtc 1.11.0, Dienst active")
        self.ask("camera-stop")
        self.assertEqual(install.camera_text(self.pi, self.root), "go2rtc 1.11.0, Dienst inactive")


class CameraUpdateTest(CameraSetup, InstallBase):
    """An update of HoLiTherm keeps the program's service and settings up to date – „--uninstall“ takes the program along."""

    ask, path = Base.ask, Base.path

    def setUp(self):
        self.reports, self.said, self.fetched = [], [], []
        patcher = mock.patch.object(install, "say", lambda text="": self.said.append(text))
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.data = self.root / install.DATA_DIR.lstrip("/")
        self.data.mkdir(parents=True, exist_ok=True)
        self.pi.anything = True

    def set_up_camera(self):
        def fetch(url, dest, report=None, limit=0, attempts=3, timeout=60, agent=None):
            Path(dest).write_bytes(FILE)
        with mock.patch.object(install, "fetch_file", fetch), mock.patch.object(install, "free_mb", lambda path: 20_000):
            self.assertEqual(self.ask("camera")["state"], "done")

    def update(self):
        self.pi.commands.clear()
        self.said.clear()
        self.assertEqual(install.main(["--root", str(self.root), "--source", str(self.src)], self.pi), 0)

    def restarts(self):
        return [c[-1] for c in self.pi.commands if c[:2] in (("systemctl", "try-restart"), ("systemctl", "restart"))]

    def test_nothing_changed_nothing_restarts(self):
        self.set_up_camera()
        self.update()
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertTrue(self.pi.camera["active"])

    def test_another_service_or_settings(self):
        self.set_up_camera()
        for name in (UNIT, f"{FOLDER}/go2rtc.yaml"):
            wanted = (self.root / name).read_text()
            (self.root / name).write_text(wanted + "# older\n")
            self.update()
            self.assertEqual(self.restarts(), [install.CAMERA_SERVICE, install.NAME])
            self.assertIn(("systemctl", "try-restart", "--no-block", install.CAMERA_SERVICE), self.pi.commands)
            self.assertEqual((self.root / name).read_text(), wanted)

    def test_held(self):
        """„Anhalten“ holds over an update."""
        self.set_up_camera()
        self.ask("camera-stop")
        (self.root / UNIT).write_text("# older\n")
        self.update()
        self.assertFalse(self.pi.camera["active"] or self.pi.camera["enabled"])

    def test_an_update_never_fails_because_of_it(self):
        self.set_up_camera()
        with mock.patch.object(install, "write_camera_unit", side_effect=OSError("Speicherkarte voll")):
            self.update()
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertIn("⚠ Das Kamera-Programm bleibt, wie es ist: Speicherkarte voll", self.said)

    def test_without_it(self):
        self.update()
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertIn(f"Environment=HEIZAPP_CAMERA_DIR={install.CAMERA_RUN}", self.path(install.UNIT).read_text())

    def test_uninstall(self):
        self.set_up_camera()
        self.update()
        install.main(["--root", str(self.root), "--uninstall"], self.pi)
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertNotIn(install.CAMERA_USER, self.pi.users)
        self.assertIn(f"✓ Kamera-Programm entfernt ({install.CAMERA_DIR}).", self.said)
        self.said.clear()
        install.main(["--root", str(self.root), "--uninstall"], self.pi)
        self.assertFalse([line for line in self.said if "Kamera" in line])


class CameraAppTest(CameraSetup, AppBase):
    """The app's side: the actions, and the program it talks to."""

    def make_zigbee(self):
        self.program = Program(self.root / install.CAMERA_RUN.lstrip("/"))
        zigbee = Zigbee(self.data, poll=0.01, camera=self.program)
        zigbee.pickup = 1.0
        return zigbee

    def done(self, view):
        return view["job"]["state"] == "done" and not view["busy"] and view["camera"]["answers"]

    def test_the_app_follows_it(self):
        self.start_service()
        view = self.zigbee.refresh()["zigbee"]
        shown = view["programs"]["camera"]
        self.assertEqual({k: shown[k] for k in ("present", "arch_ok", "version", "wanted", "load_mb", "need_mb", "free_mb")},
                         {"present": False, "arch_ok": True, "version": None, "wanted": "1.11.0", "load_mb": 5, "need_mb": 50,
                          "free_mb": 20_000})
        self.assertNotIn("bluetooth", shown)
        self.assertEqual(view["camera"], {"supported": True, "answers": False})
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.set_up_camera()["zigbee"]
            self.assertEqual((view["job"]["action"], view["busy"]), ("camera", "camera"))
            with self.assertRaises(ActionError) as caught:
                self.zigbee.camera_service(False)
            self.assertIn("Das Kamera-Programm wird gerade eingerichtet", str(caught.exception))
            view = self.view_when(self.done)
        self.assertEqual(view["job"]["message"], "Das Kamera-Programm läuft.")
        self.assertIn("Zigbee: Kamera-Programm angestoßen", "\n".join(said.output))

        self.pi.go2rtc.cameras["192.168.1.60:8554/ch2"] = Camera()   # … and it brings a picture
        cameras = Cameras(DataStore(self.data / "data.json"), self.program)
        cameras.live(cameras.add({"address": "rtsp://123:456@192.168.1.60:8554/ch1"})["camera"], None).close()

        for wrong in (None, "ja", 1):
            with self.assertRaises(ActionError) as caught:
                self.zigbee.camera_service(wrong)
            self.assertEqual(caught.exception.status, 400)
        self.assertEqual(self.zigbee.camera_service(False)["message"], "Das Kamera-Programm ist angehalten.")
        self.assertFalse(self.zigbee.view()["camera"]["answers"])
        self.assertEqual(self.zigbee.camera_service(True)["message"], "Das Kamera-Programm startet.")
        self.assertTrue(self.zigbee.view()["camera"]["answers"])
        result = self.zigbee.remove_camera()
        self.assertEqual(result["message"], "Das Kamera-Programm ist entfernt.")
        self.assertFalse(result["zigbee"]["programs"]["camera"]["present"])
        self.assertFalse(self.zigbee.view()["camera"]["answers"])

    def test_it_fails(self):
        self.start_service()
        self.files.clear()
        with self.assertLogs("heizapp", "WARNING"):
            self.zigbee.set_up_camera()
            view = self.view_when(lambda v: v["job"]["state"] == "failed" and not v["busy"])
        self.assertIn("gibt es nicht (mehr)", view["job"]["message"])
        self.assertFalse(view["programs"]["camera"]["present"])

    def test_an_interrupted_one(self):
        (self.data / install.ZIGBEE_STATUS).write_text(json.dumps(
            {"id": "0123abcd", "action": "camera", "state": "running", "phase": "camera-program",
             "started": "2026-12-23T10:00:00+01:00", "at": "2026-12-23T10:00:05+01:00"}))
        view = self.make_zigbee().view()
        self.assertEqual((view["job"]["state"], view["busy"]), ("failed", None))
        self.assertIn("„Kamera-Programm einrichten“", view["job"]["message"])

    def test_an_older_install_py(self):
        """Until the update has renewed the root service, it says nothing of the cameras: no guess, no crash."""
        self.start_service()
        with mock.patch.object(install, "camera_view", lambda *a: None):
            self.assertIsNone(self.zigbee.refresh()["zigbee"]["programs"]["camera"])
        for odd in ("ja", 5, []):
            with mock.patch.object(install, "camera_view", lambda *a, odd=odd: odd):
                self.assertIsNone(self.zigbee.refresh()["zigbee"]["programs"]["camera"])
        with mock.patch.object(install, "camera_view", lambda *a: {"version": "<b>", "restarts": "x", "present": 1}):
            shown = self.zigbee.refresh()["zigbee"]["programs"]["camera"]
        self.assertEqual((shown["version"], shown["restarts"], shown["present"]), (None, 0, False))

    def test_the_protocol(self):
        support = Support.__new__(Support)
        support.zigbee = Zigbee(None)
        self.assertEqual(support._camera_text(), "nicht eingerichtet")
        support.zigbee = self.zigbee
        self.start_service()
        self.zigbee.refresh()
        self.assertEqual(support._camera_text(), "nicht eingerichtet")
        self.zigbee.set_up_camera()
        self.view_when(self.done)
        self.assertEqual(support._camera_text(), "1.11.0, an, läuft")
        self.release("1.12.0", NEWER)
        self.pi.go2rtc.stop()
        self.pi.camera.update(active=False, restarts=2)
        self.zigbee.refresh()
        self.assertEqual(support._camera_text(), "1.11.0, an, läuft nicht, 2 Neustart(s) · neue Version verfügbar")
        self.pi.go2rtc.start()   # the report is of a moment it was away
        self.assertEqual(support._camera_text(), "1.11.0, an, läuft, 2 Neustart(s) · neue Version verfügbar")
