"""Tests for „Matter-Programm einrichten“ (0.5.20): install.py loads, starts, stops, updates and removes the program that
pairs and works Matter devices; the app asks for it and shows it.

The program is played by tests/fake_matter.py (the answers of the real matter-server 1.6.2, recorded in a test Linux), npm,
systemd, BlueZ and the Pi by MatterPi. Nothing is loaded from the internet here. No Bluetooth, no Matter device, no real
Raspberry Pi.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_matter import CODE, FakeMatter, lamp, plug  # noqa: E402
from heizapp import logs  # noqa: E402
from heizapp.matter_net import MatterNet  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from test_install import Base as InstallBase  # noqa: E402
from test_thread_router import RouterPi, RouterSetup  # noqa: E402
from test_zigbee import AppBase, Base  # noqa: E402

UNIT = install.MATTER_SERVICE_UNIT.lstrip("/")
FOLDER = install.MATTER_DIR.lstrip("/")
BLUEZ = "5.82-1.1"


class MatterPi(RouterPi):
    """The Pi of the router's tests, with npm, BlueZ and the Matter program's service: its program is a FakeMatter."""

    def __init__(self, root: Path):
        super().__init__(root)
        self.matter = FakeMatter(root / install.MATTER_RUN.lstrip("/"))
        self.program = {"enabled": False, "active": False, "failed": False, "restarts": 0}
        self.matter_silent = False      # it starts, but never greets the app
        self.matter_journal = ""
        self.matter_delay = None        # called instead of its start – for the demo: a while later
        self.bluez: str | None = BLUEZ  # installed version of the package (None: Raspberry Pi OS without it)
        self.bluez_error = None         # what apt-get says when it cannot be installed
        self.npm: tuple[int, str] | None = None   # what npm answers instead of loading
        self.loaded: list[dict] = []    # what npm found in its folder, for each „npm ci“

    def execute(self, cmd, env, timeout=None):
        if cmd[0] == "systemctl" and install.MATTER_SERVICE in cmd:
            self.commands.append(cmd)
            return self.matter_service(cmd[1], "--now" in cmd)
        if cmd[:3] == ("journalctl", "-u", install.MATTER_SERVICE):
            return 0, self.matter_journal, ""
        if cmd[0] == "dpkg-query" and cmd[-1] == "bluez" and self.bluez:
            return 0, f"install ok installed {self.bluez}", ""
        if cmd[0] == "apt-get" and cmd[-1] == "bluez":
            self.commands.append(cmd)
            assert env and env["DEBIAN_FRONTEND"] == "noninteractive", env
            if "install" in cmd and self.bluez_error:
                return 100, "Reading package lists...\n", self.bluez_error
            self.bluez = BLUEZ if "install" in cmd else None
            return 0, "", ""
        return super().execute(cmd, env, timeout)

    def matter_service(self, verb, now):
        s, unit = self.program, self.root / UNIT
        if verb == "show":
            state = "active" if s["active"] else "failed" if s["failed"] else "inactive"
            sub = {"active": "running", "failed": "failed", "inactive": "dead"}[state]
            return 0, (f"ActiveState={state}\nSubState={sub}\nUnitFileState={'enabled' if s['enabled'] else 'disabled'}\n"
                       f"NRestarts={s['restarts']}\n"), ""
        if verb == "is-active":
            return (0, "active\n", "") if s["active"] else (3, "inactive\n", "")
        if verb in ("enable", "restart", "start") and not unit.exists():
            return 5, "", f"Failed to {verb} {install.MATTER_SERVICE}.service: Unit not found.\n"
        if verb in ("enable", "disable"):
            s["enabled"] = verb == "enable"
        if verb in ("disable", "stop", "restart", "try-restart") and (now or verb != "disable"):
            was, s["active"] = s["active"], False
            self.matter.stop()
            if verb == "try-restart" and not was:
                return 0, "", ""
        if verb in ("restart", "start", "try-restart") or (verb == "enable" and now):
            base = self.root / FOLDER
            if not ((base / "matter-server" / install.MATTER_BIN).is_file() and (base / "node/bin/node").is_file()):
                return 1, "", "Job failed: program is missing\n"
            if not s["active"]:
                s.update(active=True, failed=False, restarts=0)   # systemd counts anew after a start by hand
                if self.matter_delay:
                    self.matter_delay()
                elif not self.matter_silent:
                    self.matter.start()
        return 0, "", ""

    def run_as(self, user, cmd, cwd, env, timeout):
        if user != install.MATTER_USER:
            return super().run_as(user, cmd, cwd, env, timeout)
        assert user in self.users, user
        self.as_user.append((user, cmd, Path(cwd), env))
        if cmd[-1] == "--version" and len(cmd) == 2:
            folder = Path(cmd[0]).parents[1].name   # node-v24.22.3
            return (0, folder.removeprefix("node-") + "\n") if Path(cmd[0]).is_file() else (127, f"{cmd[0]}: not found")
        npm = Path(cmd[1])
        assert npm.name == "npm-cli.js" and npm.is_file() and Path(cmd[0]).is_file(), cmd
        assert cmd[2] == "ci" and "--ignore-scripts" in cmd, cmd   # exactly our list, and nothing of it runs while loading
        self.loaded.append({name: (Path(cwd) / name).read_bytes() for name in ("package.json", "package-lock.json")})
        self.sleep(self.slow)
        if self.npm:
            return self.npm
        program = Path(cwd) / install.MATTER_BIN
        program.parent.mkdir(parents=True)
        program.write_text("// matter-server")
        return 0, "\nadded 182 packages in 21s\n"

    def did(self, *verbs, service=None):
        if service is None:
            return super().did(*verbs)
        return [c[1] for c in self.commands if c[0] == "systemctl" and service in c and c[1] in verbs]


class MatterSetup(RouterSetup):
    """A Pi with Bluetooth, WLAN and LAN – and the Zigbee programs' Node.js not there yet."""

    def setUp(self):
        super().setUp()
        self.pi = MatterPi(self.root)
        self.addCleanup(self.pi.router.stop)
        self.addCleanup(self.pi.matter.stop)
        self.radio = self.root / "sys/class/bluetooth/hci0"
        self.radio.mkdir(parents=True)
        for link in ("eth0", "wlan0", "tailscale0", "default"):
            install.matter_way(self.root, link).parent.mkdir(parents=True, exist_ok=True)
            install.matter_way(self.root, link).write_text("0\n")   # as Linux starts: no way from an announcement

    def ways(self):
        """What the Pi takes from announcements: at every start, and right now."""
        path = self.path(install.MATTER_SYSCTL)
        lines = [line for line in path.read_text().splitlines() if not line.startswith("#")] if path.exists() else None
        base = self.root / "proc/sys/net/ipv6/conf"
        now = {p.parent.name: p.read_text().strip() for p in base.glob("*/accept_ra_rt_info_max_plen")}
        return lines, {link for link, value in now.items() if value != "0"}

    def asked(self):
        """The connections on which the routers were asked for an announcement."""
        return [c[1] for c in self.pi.commands if c[0] == "ask-routers"]

    def set_up_matter(self):
        status = self.ask("matter")
        self.assertEqual(status["state"], "done", status)
        self.pi.commands.clear()
        self.reports.clear()
        self.said.clear()
        self.fetched.clear()
        return status

    def program(self):
        """What the page gets."""
        return self.ask("status")["zigbee"]["matter"]

    def folders(self):
        return sorted(p.name for p in (self.root / FOLDER).iterdir())

    def downloads(self):
        """What was loaded for the program – the list of firmware for the sticks, looked up for the page, is none of it."""
        return [url for url in self.fetched if not url.endswith("FIRMWARE_LIST.json")]


class MatterFromAppTest(MatterSetup, Base):
    """install.py --zigbee, as holitherm-zigbee.service runs it for Verbindungen › Matter."""

    def test_set_up_from_nothing(self):
        status = self.ask("matter")
        self.assertEqual((status["state"], status["message"]), ("done", "Das Matter-Programm 1.6.2 läuft."), status)
        self.assertEqual(list(dict.fromkeys(r["phase"] for r in self.reports if r["phase"])), list(install.MATTER_STEPS))
        self.assertIn(50, [r["progress"] for r in self.reports if r["phase"] == "matter-node"])
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "matter-program"}, {(4, 5)})
        # Node.js from nodejs.org, everything else by npm: exactly the packages of our list, with their checksums
        self.assertEqual(self.downloads(), [install.NODE_URL.format(version="24.22.3", arch="arm64")])
        ours = Path(install.__file__).parent / "matter"
        self.assertEqual(self.pi.loaded, [{name: (ours / name).read_bytes() for name in ("package.json", "package-lock.json")}])
        self.assertEqual({user for user, *_ in self.pi.as_user}, {install.MATTER_USER})   # nothing loaded runs as root
        self.assertEqual(self.folders(), [install.ZIGBEE_INFO, "matter-server", "matter-server-1.6.2-1", "node", "node-v24.22.3",
                                          "start.sh"])
        self.assertEqual(os.readlink(self.root / FOLDER / "matter-server"), "matter-server-1.6.2-1")
        data = self.path(install.MATTER_DATA)
        self.assertEqual(oct(data.stat().st_mode & 0o777), "0o700")   # the keys of the Matter network
        unit = (self.root / UNIT).read_text()
        for line in ("User=holitherm-matter", "Group=holitherm", "RuntimeDirectory=holitherm-matter", "RuntimeDirectoryMode=0750",
                     "ReadWritePaths=/var/lib/holitherm-matter", "NoNewPrivileges=yes", "Environment=NOBLE_BINDINGS=dbus",
                     "ExecStart=/bin/sh /opt/holitherm-matter/start.sh"):
            self.assertIn(line + "\n", unit)
        self.assertEqual(self.pi.did("enable", "restart", service=install.MATTER_SERVICE), ["enable", "restart"])
        self.assertIn(("systemctl", "enable", "--now", "bluetooth"), self.pi.commands)
        self.assertEqual(self.program(), {
            "present": True, "enabled": True, "active": True, "failed": False, "restarts": 0, "log": None, "arch_ok": True,
            "version": "1.6.2", "wanted": "1.6.2", "outdated": False, "load_mb": 21, "free_mb": 20_000, "need_mb": 700,
            "bluetooth": True})

    def test_how_it_is_started(self):
        self.set_up_matter()
        path = self.root / FOLDER / "start.sh"
        script = path.read_text()
        self.assertEqual(subprocess.run(["/bin/sh", "-n", str(path)], capture_output=True).returncode, 0)
        self.assertIn("for i in eth0 wlan0; do", script)   # the cable before the WLAN – and not Tailscale
        for word in ("--listen-address /run/holitherm-matter/ws.sock", '--primary-interface "$link"', "--disable-dashboard",
                     "--disable-ota", "--dcl-offline", "--storage-path /var/lib/holitherm-matter"):
            self.assertIn(word, script)
        self.assertNotIn("test-net", script)   # only devices of real makers

    def test_the_programs_list(self):
        """Every package comes from npmjs.org and has its checksum – whatever is loaded, it is what was tested."""
        lock = json.loads((Path(install.__file__).parent / "matter/package-lock.json").read_text())
        packages = {name: p for name, p in lock["packages"].items() if name}
        self.assertEqual(packages["node_modules/matter-server"]["version"], install.MATTER_PROGRAM["version"])
        self.assertGreater(len(packages), 150)
        for name, p in packages.items():
            self.assertTrue(p["resolved"].startswith("https://registry.npmjs.org/"), name)
            self.assertTrue(p["integrity"].startswith("sha512-"), name)
        wanted = json.loads((Path(install.__file__).parent / "matter/package.json").read_text())
        self.assertEqual(wanted["dependencies"], {"matter-server": install.MATTER_PROGRAM["version"]})

    def test_with_zigbee2mqtts_node(self):
        """It is there already: nothing is loaded twice, and removing one leaves the other alone."""
        self.assertEqual(self.ask("install")["state"], "done")
        self.fetched.clear()
        self.assertEqual((self.program()["load_mb"], self.program()["present"]), (21, False))
        self.set_up_matter()
        self.assertEqual(self.downloads(), [])
        there, here = (self.path(folder) / "node/bin/node" for folder in (install.ZIGBEE_DIR, install.MATTER_DIR))
        self.assertEqual(there.stat().st_ino, here.stat().st_ino)   # the same file: no second 205 MB
        self.assertEqual(self.ask("matter-remove")["state"], "done")
        self.assertTrue(there.is_file())
        self.set_up_matter()
        self.assertEqual(self.ask("remove")["state"], "done")
        self.assertTrue(here.is_file() and not there.exists())
        self.assertTrue(self.program()["active"])

    # ------------------------------------------------------------------ Bluetooth
    def test_a_pi_without_bluetooth(self):
        self.radio.rmdir()
        self.set_up_matter()
        self.assertFalse(self.program()["bluetooth"])
        self.assertFalse([c for c in self.pi.commands if "bluetooth" in c or "bluez" in c])

    def test_bluez_is_missing(self):
        self.pi.bluez = None
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertIn("• Installiere BlueZ (Bluetooth) …", self.said)
        self.assertEqual(self.pi.bluez, BLUEZ)
        self.assertEqual(self.ask("matter")["state"], "done")   # again: it is still ours
        self.ask("matter-remove")
        self.assertIsNone(self.pi.bluez)

    def test_bluez_was_there_before(self):
        self.set_up_matter()
        self.ask("matter-remove")
        self.assertEqual(self.pi.bluez, BLUEZ)

    def test_bluez_cannot_be_installed(self):
        """No reason to go without Matter: devices in the home network can still be paired."""
        self.pi.bluez, self.pi.bluez_error = None, "E: Unable to locate package bluez\n"
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertIn("  ! BlueZ ließ sich nicht installieren (E: Unable to locate package bluez) – weiter ohne Bluetooth",
                      self.said)

    def test_bluetooth_is_switched_off(self):
        for number, kind in enumerate(("wlan", "bluetooth")):
            folder = self.root / f"sys/class/rfkill/rfkill{number}"
            folder.mkdir(parents=True)
            (folder / "type").write_text(kind + "\n")
            (folder / "soft").write_text("1\n")
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertEqual([(self.root / f"sys/class/rfkill/rfkill{n}/soft").read_text() for n in (0, 1)], ["1\n", "0\n"])
        self.assertIn("• Bluetooth eingeschaltet", self.said)

    # ------------------------------------------------------------------ devices of another Thread router: an Apple TV
    def test_the_way_to_another_thread_network(self):
        self.assertEqual(self.ways(), (None, set()))
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertEqual(self.ways(), (["-net/ipv6/conf/eth0/accept_ra_rt_info_max_plen = 64",
                                        "-net/ipv6/conf/wlan0/accept_ra_rt_info_max_plen = 64"], {"eth0", "wlan0"}))
        self.assertEqual(self.asked(), ["eth0", "wlan0"])   # the way is there at once
        self.assertEqual(self.path(install.MATTER_SYSCTL).stat().st_mode & 0o777, 0o644)
        self.set_up_matter()
        self.assertEqual(self.ways()[1], {"eth0", "wlan0"})
        self.ask("matter")
        self.assertEqual(self.asked(), [])   # it was open already
        self.ask("matter-stop")
        self.assertEqual(self.ways()[1], {"eth0", "wlan0"})
        self.ask("matter-remove")
        self.assertEqual(self.ways(), (None, set()))

    def test_a_linux_that_does_not_know_such_ways(self):
        shutil.rmtree(install.matter_way(self.root, "eth0").parent)
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertEqual((self.ways()[1], self.asked()), ({"wlan0"}, ["wlan0"]))
        self.ask("matter-remove")
        self.assertEqual(self.ways(), (None, set()))

    def test_the_way_cannot_be_set(self):
        """No reason to go without Matter: every other device works."""
        folder = self.path(install.MATTER_SYSCTL).parent
        folder.parent.mkdir(parents=True, exist_ok=True)
        folder.write_text("no folder")
        self.assertEqual(self.ask("matter")["state"], "done")
        self.assertIn("  ! Thread-Geräte an einem Apple TV oder HomePod sind nicht erreichbar: "
                      "/etc/sysctl.d/60-holitherm-matter.conf lässt sich nicht schreiben (File exists)", self.said)
        self.assertEqual((self.ways()[1], self.asked()), (set(), []))
        self.ask("matter-remove")
        self.assertEqual(folder.read_text(), "no folder")

    # ------------------------------------------------------------------ what can go wrong
    def nothing_left(self):
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertFalse(self.program()["present"])
        self.assertEqual(self.ways(), (None, set()))

    def test_what_it_needs(self):
        self.pi.arch = "armhf"
        self.refused("Für Matter braucht der Pi ein 64-Bit-System (Raspberry Pi OS 64-bit) – hier läuft „armhf“.", "matter")
        self.assertFalse(self.program()["arch_ok"])
        self.pi.arch = "arm64"
        self.forwarding.unlink()
        self.refused("Auf diesem Pi ist IPv6 abgeschaltet – Matter braucht es.", "matter")
        self.forwarding.write_text("0\n")
        with mock.patch.object(install, "free_mb", lambda path: 640):
            self.refused("Auf der Speicherkarte sind nur noch 640 MB frei – das Matter-Programm braucht etwa 700 MB.", "matter")
        self.assertEqual((self.downloads(), self.pi.loaded), ([], []))
        shutil.rmtree(self.root / "sys/class/net")
        self.refused("Der Pi hat weder einen LAN-Anschluss noch WLAN – Matter braucht das Heimnetz.", "matter")
        self.nothing_left()

    def test_a_first_try_that_fails_leaves_nothing(self):
        self.pi.bluez = None
        self.pi.npm = (1, "npm error code ENOTFOUND\nnpm error network request to https://registry.npmjs.org/ failed\n")
        status = self.refused("Die Bausteine des Matter-Programms ließen sich nicht laden (keine Verbindung zum Internet – "
                              "bitte später noch einmal versuchen).", "matter")
        self.assertIn("npm error code ENOTFOUND", status["details"])
        self.assertIsNone(self.pi.bluez)
        self.nothing_left()
        self.pi.npm = (1, "npm error code EINTEGRITY\nnpm error sha512-… integrity checksum failed")
        self.refused("eine geladene Datei ist nicht die erwartete – aus Sicherheitsgründen abgebrochen", "matter")
        self.pi.npm = (0, "added 0 packages")
        self.refused("Das Matter-Programm ist nach dem Laden unvollständig.", "matter")
        self.nothing_left()
        self.pi.npm = None
        self.pi.matter_silent, self.pi.matter_journal = True, "Error: Cannot open database\n"
        status = self.refused("Das Matter-Programm meldet sich nach anderthalb Minuten noch nicht.", "matter")
        self.assertIn("Cannot open database", status["details"])
        self.nothing_left()
        self.pi.matter_silent = False
        self.set_up_matter()

    def test_nodejs_that_is_not_the_right_one(self):
        self.files[install.NODE_URL.format(version="24.22.3", arch="arm64")] += b"x"
        self.assertEqual(self.ask("matter")["state"], "failed")
        self.nothing_left()

    def test_again(self):
        self.set_up_matter()
        status = self.set_up_matter()
        self.assertEqual(status["message"], "Das Matter-Programm 1.6.2 läuft.")
        self.assertEqual((len(self.pi.loaded), os.readlink(self.root / FOLDER / "matter-server")), (1, "matter-server-1.6.2-1"))

    def newer(self):
        """HoLiTherm brings another list of packages from now on."""
        files = {"package.json": b"{}", "package-lock.json": b'{"newer": true}'}
        patcher = mock.patch.object(install, "matter_files", lambda release: files)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_newer_program(self):
        self.set_up_matter()
        self.newer()
        shown = self.program()
        self.assertEqual((shown["outdated"], shown["active"]), (True, True))   # it goes on until someone presses the button
        self.set_up_matter()
        self.assertEqual(os.readlink(self.root / FOLDER / "matter-server"), "matter-server-1.6.2-2")
        self.assertNotIn("matter-server-1.6.2-1", self.folders())
        self.assertFalse(self.program()["outdated"])

    def test_a_newer_program_that_does_not_start(self):
        """Back to the one that ran before: the paired devices go on working."""
        self.set_up_matter()
        self.newer()
        for wrong in ("silent", "npm"):
            self.pi.matter_silent, self.pi.npm = wrong == "silent", (1, "boom") if wrong == "npm" else None
            self.assertEqual(self.ask("matter")["state"], "failed")
            self.assertEqual(os.readlink(self.root / FOLDER / "matter-server"), "matter-server-1.6.2-1", wrong)
            self.assertNotIn("matter-server-1.6.2-2", self.folders())
            shown = self.program()
            self.assertEqual((shown["present"], shown["enabled"], shown["outdated"]), (True, True, True))

    # ------------------------------------------------------------------ afterwards
    def test_stop_and_start(self):
        for action in ("matter-start", "matter-stop"):
            self.refused("Das Matter-Programm ist noch nicht eingerichtet.", action)
        self.set_up_matter()
        self.assertEqual(self.ask("matter-stop")["message"], "Das Matter-Programm ist angehalten.")
        shown = self.program()
        self.assertEqual((shown["present"], shown["enabled"], shown["active"]), (True, False, False))   # also at the next start
        self.assertEqual(self.ask("matter-start")["message"], "Das Matter-Programm startet.")
        self.assertTrue(self.program()["active"] and self.program()["enabled"])

    def test_remove_and_set_up_again(self):
        self.set_up_matter()
        keys = self.path(install.MATTER_DATA) / "chip.json"
        keys.write_text("{}")
        self.assertEqual(self.ask("matter-remove")["message"], "Das Matter-Programm ist entfernt. Die angelernten Geräte sind "
                                                               "gemerkt, falls du es wieder einrichtest.")
        self.nothing_left()
        self.assertTrue(keys.exists())
        self.set_up_matter()
        self.assertTrue(keys.exists())

    def test_its_messages_when_something_is_wrong(self):
        self.set_up_matter()
        self.pi.matter_journal = "Commissioning MT:Y.K9042C00KA0648G00 failed\nmarker\n"
        self.assertIsNone(self.program()["log"])   # it answers: nobody needs them
        self.pi.matter.stop()
        self.pi.program["restarts"] = 3
        log = self.program()["log"]
        self.assertIn("marker", log)
        self.assertNotIn("K9042C00", log)

    def test_the_line_in_the_protocol(self):
        self.assertEqual(install.matter_text(self.pi, self.root), "nicht eingerichtet")
        self.set_up_matter()
        self.assertEqual(install.matter_text(self.pi, self.root), "1.6.2, Dienst active, Bluetooth vorhanden, Wege zu anderen "
                                                                  "Thread-Netzen: angenommen über eth0, wlan0")
        for link in ("eth0", "wlan0"):
            install.matter_way(self.root, link).write_text("0\n")
        self.assertTrue(install.matter_text(self.pi, self.root).endswith(", Wege zu anderen Thread-Netzen: nicht angenommen"))


class MatterUpdateTest(MatterSetup, InstallBase):
    """An update of HoLiTherm keeps the program's service up to date – and „--uninstall“ takes the program along."""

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
        shutil.copytree(Path(install.__file__).parent / "matter", self.src / "matter", dirs_exist_ok=True)

    def set_up_matter(self):
        with mock.patch.object(install, "matter_node", self.node), mock.patch.object(install, "free_mb", lambda path: 20_000):
            self.assertEqual(self.ask("matter")["state"], "done")

    def node(self, system, root, base, arch, progress):
        """Loading Node.js is tested above."""
        for name in ("node/bin/node", "node/lib/node_modules/npm/bin/npm-cli.js"):
            (base / name).parent.mkdir(parents=True, exist_ok=True)
            (base / name).write_text("node")

    def update(self):
        self.pi.commands.clear()
        self.said.clear()
        self.assertEqual(install.main(["--root", str(self.root), "--source", str(self.src)], self.pi), 0)

    def restarts(self):
        return [c[-1] for c in self.pi.commands if c[:2] in (("systemctl", "try-restart"), ("systemctl", "restart"))]

    def test_nothing_changed_nothing_restarts(self):
        self.set_up_matter()
        self.update()
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertTrue(self.pi.program["active"])

    def test_another_service_or_start(self):
        self.set_up_matter()
        for name in (UNIT, f"{FOLDER}/start.sh"):
            (self.root / name).write_text((self.root / name).read_text() + "# older\n")
            self.update()
            self.assertEqual(self.restarts(), [install.MATTER_SERVICE, install.NAME])
            self.assertIn(("systemctl", "try-restart", "--no-block", install.MATTER_SERVICE), self.pi.commands)
            self.assertFalse(install.refresh_matter(self.pi, self.root))

    def test_from_0_5_20(self):
        """The way to another Thread router's devices comes with the update – and nothing restarts for it."""
        self.set_up_matter()
        install.matter_ways_back(self.root)
        self.assertEqual(self.ways(), (None, set()))
        self.update()
        self.assertEqual((len(self.ways()[0]), self.ways()[1], self.asked()), (2, {"eth0", "wlan0"}, ["eth0", "wlan0"]))
        self.assertEqual(self.restarts(), [install.NAME])
        self.update()
        self.assertEqual((self.ways()[1], self.asked(), self.restarts()), ({"eth0", "wlan0"}, [], [install.NAME]))

    def test_another_connection_later(self):
        self.set_up_matter()
        (self.root / "sys/class/net/eth1/device").mkdir(parents=True)
        install.matter_way(self.root, "eth1").parent.mkdir()
        install.matter_way(self.root, "eth1").write_text("0\n")
        self.update()
        self.assertEqual((len(self.ways()[0]), self.ways()[1], self.asked()), (3, {"eth0", "eth1", "wlan0"}, ["eth1"]))

    def test_an_update_never_fails_because_of_it(self):
        self.set_up_matter()
        shutil.rmtree(self.root / "sys/class/net")
        self.update()
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertTrue([line for line in self.said if line.startswith("⚠ Das Matter-Programm bleibt, wie es ist: ")])

    def test_without_it(self):
        self.update()
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertEqual((self.ways(), self.asked()), ((None, set()), []))
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertIn(f"Environment=HEIZAPP_MATTER_DIR={install.MATTER_RUN}", self.path(install.UNIT).read_text())
        self.assertTrue((self.path(install.APP_DIR) / "current/matter/package-lock.json").exists())   # what the button loads

    def test_uninstall(self):
        self.set_up_matter()
        self.update()
        install.main(["--root", str(self.root), "--uninstall"], self.pi)
        self.assertFalse((self.root / UNIT).exists() or (self.root / FOLDER).exists())
        self.assertEqual(self.ways(), (None, set()))
        self.assertTrue(self.path(install.MATTER_DATA).exists())
        self.assertIn(install.MATTER_USER, self.pi.users)
        self.assertIn(f"✓ Matter-Programm entfernt ({install.MATTER_DIR}) – die angelernten Geräte bleiben in "
                      f"{install.MATTER_DATA}.", self.said)
        install.main(["--root", str(self.root), "--uninstall", "--purge"], self.pi)
        self.assertFalse(self.path(install.MATTER_DATA).exists())
        self.assertNotIn(install.MATTER_USER, self.pi.users)


class MatterAppTest(MatterSetup, AppBase):
    """The app's side: the actions, and the program it talks to."""

    def make_zigbee(self):
        self.matter = MatterNet(self.root / install.MATTER_RUN.lstrip("/"), retry=(0.02,))
        self.matter.pause = 0.02
        zigbee = Zigbee(self.data, poll=0.01, matter=self.matter)
        zigbee.pickup = 1.0
        self.addCleanup(self.matter.stop)
        return zigbee

    def done(self, view):
        return view["job"]["state"] == "done" and not view["busy"] and view["matter"]["state"] == "connected"

    def test_the_app_follows_it(self):
        self.start_service()
        self.matter.start()
        view = self.zigbee.refresh()["zigbee"]
        shown = view["programs"]["matter"]
        self.assertEqual({k: shown[k] for k in ("present", "arch_ok", "bluetooth", "version", "wanted", "load_mb", "need_mb")},
                         {"present": False, "arch_ok": True, "bluetooth": True, "version": None, "wanted": "1.6.2",
                          "load_mb": 80, "need_mb": 700})
        self.assertEqual((view["matter"]["state"], view["matter"]["nodes"]), ("off", []))
        self.assertTrue(view["matter"]["problem"])
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.set_up_matter()["zigbee"]
            self.assertEqual((view["job"]["action"], view["busy"]), ("matter", "matter"))
            with self.assertRaises(ActionError) as caught:
                self.zigbee.matter_service(False)
            self.assertIn("Das Matter-Programm wird gerade eingerichtet", str(caught.exception))
            view = self.view_when(self.done)
        self.assertEqual((view["job"]["message"], view["matter"]["bluetooth"]), ("Das Matter-Programm 1.6.2 läuft.", True))
        self.assertIn("Zigbee: Matter-Programm angestoßen", "\n".join(said.output))

        for wrong in (None, "ja", 1):
            with self.assertRaises(ActionError) as caught:
                self.zigbee.matter_service(wrong)
            self.assertEqual(caught.exception.status, 400)
        self.assertEqual(self.zigbee.matter_service(False)["message"], "Das Matter-Programm ist angehalten.")
        self.view_when(lambda v: v["matter"]["state"] == "off")
        self.assertEqual(self.zigbee.matter_service(True)["message"], "Das Matter-Programm startet.")
        self.view_when(lambda v: v["matter"]["state"] == "connected")
        result = self.zigbee.remove_matter()
        self.assertFalse(result["zigbee"]["programs"]["matter"]["present"])
        self.view_when(lambda v: v["matter"]["state"] == "off")

    def test_pairing_and_the_program(self):
        """While a device is being paired, nobody stops or replaces the program."""
        self.start_service()
        self.matter.start()
        self.zigbee.set_up_matter()
        self.view_when(self.done)
        self.pi.matter.ready[CODE] = lamp()
        self.pi.matter.takes = 0.3
        self.zigbee.pair_matter(CODE)
        for action in (self.zigbee.set_up_matter, self.zigbee.remove_matter, lambda: self.zigbee.matter_service(False)):
            with self.assertRaises(ActionError) as caught:
                action()
            self.assertEqual((str(caught.exception), caught.exception.status),
                             ("Gerade wird ein Matter-Gerät angelernt. Bitte warten, bis das fertig ist.", 409))
        view = self.view_when(lambda v: v["matter"]["pairing"]["state"] == "done")
        self.assertEqual(view["matter"]["nodes"][0]["devices"], [{"id": "matter-2-1", "kind": "light"}])
        ids, result = self.zigbee.remove_matter_device("2")
        self.assertEqual((ids, result["message"], result["zigbee"]["matter"]["nodes"]),
                         (["matter-2-1"], "Das Gerät ist entfernt.", []))

    def test_it_fails(self):
        self.start_service()
        self.pi.npm = (1, "npm error code ENOTFOUND")
        with self.assertLogs("heizapp", "WARNING"):
            self.zigbee.set_up_matter()
            view = self.view_when(lambda v: v["job"]["state"] == "failed" and not v["busy"])
        self.assertIn("ließen sich nicht laden (keine Verbindung zum Internet", view["job"]["message"])
        self.assertFalse(view["programs"]["matter"]["present"])

    def test_an_interrupted_one(self):
        (self.data / install.ZIGBEE_STATUS).write_text(json.dumps(
            {"id": "0123abcd", "action": "matter", "state": "running", "phase": "matter-program",
             "started": "2026-12-20T10:00:00+01:00", "at": "2026-12-20T10:00:05+01:00"}))
        view = self.make_zigbee().view()
        self.assertEqual((view["job"]["state"], view["busy"]), ("failed", None))
        self.assertIn("„Matter-Programm einrichten“", view["job"]["message"])

    def test_the_protocol(self):
        from heizapp.support import Support
        support = Support.__new__(Support)
        support.zigbee = Zigbee(None)
        self.assertEqual(support._matter_text(), "nicht eingerichtet")
        support.zigbee = self.zigbee
        self.assertEqual(support._matter_text(), "nicht eingerichtet")
        self.start_service()
        self.matter.start()
        self.zigbee.set_up_matter()
        self.view_when(self.done)
        self.pi.matter.stop()
        self.pi.matter.add(plug())
        self.pi.matter.start()
        self.view_when(lambda v: v["matter"]["nodes"])
        self.assertEqual(support._matter_text(), "1.6.2, an, läuft · Matter-Programm 1.6.2 läuft · mit Bluetooth · 1 Gerät(e), "
                                                 "darin 1 Steckdose(n)")
        self.pi.matter.stop()   # it crashes, the app asks the Pi just then – and it is started anew
        with mock.patch.dict(self.pi.program, active=False):
            self.zigbee.refresh()
        self.pi.matter.start()
        self.view_when(lambda v: v["matter"]["state"] == "connected")
        self.assertFalse(self.zigbee.view()["programs"]["matter"]["active"])
        self.assertIn("1.6.2, an, läuft · Matter-Programm 1.6.2 läuft", support._matter_text())
        self.zigbee.matter_service(False)
        self.view_when(lambda v: v["matter"]["state"] == "off")
        self.assertEqual(support._matter_text(), "1.6.2, aus, läuft nicht · Das Matter-Programm läuft nicht.")

    def test_an_answer_that_makes_no_sense(self):
        from heizapp.zigbee import _matter
        for value in (None, "x", 7, []):   # None: an install.py before 0.5.20
            self.assertIsNone(_matter(value))
        self.assertEqual(_matter({"present": 1, "enabled": True, "version": "../x", "wanted": 5, "restarts": "3", "log": ["x"],
                                  "load_mb": -1, "free_mb": "viel", "need_mb": True, "bluetooth": "ja"}),
                         {"arch_ok": False, "present": False, "enabled": True, "active": False, "failed": False,
                          "outdated": False, "bluetooth": False, "restarts": 0, "log": None, "version": None, "wanted": None,
                          "load_mb": None, "free_mb": None, "need_mb": None})


class SecretTest(unittest.TestCase):
    def test_the_code_of_a_device(self):
        """The QR code lets anybody pair a device that is ready for it: never in the protocol."""
        text = "Pairing MT:Y.K9042C00KA0648G00 (node 3), format: MT:<code>"
        wanted = "Pairing MT:••• (node 3), format: MT:<code>"
        self.assertEqual(install.scrub(text, set()), wanted)
        self.assertEqual(logs.redact(text), wanted)


if __name__ == "__main__":
    unittest.main()
