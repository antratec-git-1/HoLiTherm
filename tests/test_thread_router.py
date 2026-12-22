"""Tests for the Thread router (0.5.19): install.py sets it up, starts, stops and removes it, the app watches whether its
radio network stands and counts its drop-outs.

The router is played by tests/fake_router.py (the answers of the real otbr-agent, recorded in a test Linux), systemd and
the Pi by RouterPi. The program in thread/ is really unpacked and checked here, but not run: this computer cannot. No
radio, no Matter device, no real stick.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_router import FakeRouter, make_dataset, read_dataset  # noqa: E402
from heizapp import logs  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from heizapp.thread_router import ThreadRouter  # noqa: E402
from heizapp.zigbee import Zigbee  # noqa: E402
from test_install import Base as InstallBase  # noqa: E402
from test_zigbee import AppBase, Base, FakePi  # noqa: E402

STICK = "usb-SONOFF_SONOFF_Dongle_Plus_MG24_5c3e9b71-if00-port0"   # made up: the Thread stick
OTHER = "usb-SONOFF_SONOFF_Dongle_Plus_MG24_77aa10c4-if00-port0"   # another one
KEY, PSKC = bytes(range(0xA0, 0xB0)), bytes(range(0xC0, 0xD0))
UNIT = install.ROUTER_SERVICE_UNIT.lstrip("/")
PROGRAM = f"{install.ROUTER_DIR.lstrip('/')}/otbr-agent"
KEPT = f"{install.THREAD_DIR.lstrip('/')}/{install.ROUTER_NETWORK}"


class RouterPi(FakePi):
    """The Pi of the Zigbee tests, with the Thread router's service: its program is a FakeRouter."""

    def __init__(self, root: Path):
        super().__init__(root)
        self.router = FakeRouter(root / install.ROUTER_RUN.lstrip("/"))
        self.service = {"enabled": False, "active": False, "restarts": 0}
        self.router_silent = False      # it starts, but never answers (its stick does not)
        self.router_journal = ""
        self.anything = False           # commands it does not know succeed (for the whole installation)

    def ok(self, *cmd):
        if install.ROUTER_SERVICE in cmd:
            self.commands.append(cmd)
            return self.service["enabled" if cmd[1] == "is-enabled" else "active"]
        return super().ok(*cmd)

    def execute(self, cmd, env, timeout=None):
        if cmd[0] == "systemctl" and install.ROUTER_SERVICE in cmd and cmd[1] != "show":
            self.commands.append(cmd)
            return self.router_service(cmd[1], "--now" in cmd)
        if cmd[:3] == ("systemctl", "show", install.ROUTER_SERVICE):
            s = self.service
            return 0, (f"ActiveState={'active' if s['active'] else 'inactive'}\nSubState={'running' if s['active'] else 'dead'}\n"
                       f"UnitFileState={'enabled' if s['enabled'] else 'disabled'}\nNRestarts={s['restarts']}\n"), ""
        if cmd[:3] == ("journalctl", "-u", install.ROUTER_SERVICE):
            return 0, self.router_journal, ""
        answer = super().execute(cmd, env, timeout)
        return (0, "", "") if answer[0] == 127 and self.anything else answer

    def router_service(self, verb, now):
        if verb not in ("disable", "reset-failed") and not (self.root / UNIT).exists():
            return 5, "", f"Failed to {verb} {install.ROUTER_SERVICE}.service: Unit not found.\n"
        if verb in ("enable", "disable"):
            self.service["enabled"] = verb == "enable"
        if verb in ("disable", "stop", "restart", "try-restart") and (now or verb != "disable"):
            was, self.service["active"] = self.service["active"], False
            self.router.stop()
            if verb == "try-restart" and not was:
                return 0, "", ""
        if verb in ("restart", "start", "try-restart") or (verb == "enable" and now):
            if not os.access(self.root / PROGRAM, os.X_OK):
                return 1, "", "Job failed: program is missing\n"
            if not self.service["active"]:
                self.service["active"] = True
                (self.root / "proc/sys/net/ipv6/conf/all/forwarding").write_text("1\n")   # what ExecStartPre does
                if not self.router_silent:
                    self.router.start()
        return 0, "", ""

    def did(self, *verbs):
        return [c[1] for c in self.commands if c[0] == "systemctl" and install.ROUTER_SERVICE in c and c[1] in verbs]


class RouterSetup:
    """A Pi with a Thread stick and Zigbee on channel 25. Short paths: a socket's name may have about 100 characters."""

    def setUp(self):
        patcher = mock.patch.object(tempfile, "tempdir", "/tmp")
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.pi = RouterPi(self.root)
        self.addCleanup(self.pi.router.stop)
        for name, wireless in (("wlan0", True), ("eth0", False), ("tailscale0", None)):
            (self.root / "sys/class/net" / name / ("device" if wireless is not None else "statistics")).mkdir(parents=True)
            if wireless:
                (self.root / "sys/class/net" / name / "wireless").mkdir()
        (self.root / "proc/sys/net/ipv6/conf/all").mkdir(parents=True)
        self.forwarding = self.root / "proc/sys/net/ipv6/conf/all/forwarding"
        self.forwarding.write_text("0\n")
        zigbee = self.path(install.ZIGBEE_DATA)
        zigbee.mkdir(parents=True)
        (zigbee / install.ZIGBEE_CONFIG).write_text("version: 5\nadvanced:\n  channel: 25\n")
        self.thread_stick(STICK)

    def thread_stick(self, port):
        kept = self.path(install.THREAD_DIR) / install.THREAD_STICK
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"port": port, "firmware": "2.4.4.0", "at": "2026-12-22T11:30:08+01:00"}))
        by_id = self.root / "dev/serial/by-id"
        by_id.mkdir(parents=True, exist_ok=True)
        if not (by_id / port).is_symlink():
            (by_id / port).symlink_to("../../ttyUSB1")

    def set_up(self):
        status = self.ask("router")
        self.assertEqual(status["state"], "done", status)
        self.pi.commands.clear()
        self.reports.clear()
        self.said.clear()
        self.pi.router.asked.clear()
        return status

    def refused(self, words, action="router"):
        status = self.ask(action)
        self.assertEqual(status["state"], "failed", status)
        self.assertIn(words, status["message"])
        return status

    def shown(self):
        return self.ask("status")["zigbee"]["thread"]["router"]


class RouterFromAppTest(RouterSetup, Base):
    """install.py --zigbee with the actions router, router-start, router-stop and router-remove."""

    def test_set_up_from_nothing(self):
        status = self.ask("router")
        self.assertEqual((status["state"], status["action"]), ("done", "router"), status)
        network = install.router_kept(self.root)
        self.assertRegex(network["name"], r"^HoLiTherm-[0-9A-F]{4}$")
        self.assertEqual(network["channel"], 20)   # quieter than 15; 25 is Zigbee's own, although it was the loudest …
        self.assertEqual(status["message"], f"Der Thread-Router läuft: Funknetz „{network['name']}“ auf Kanal 20.")
        self.assertEqual([c for c in self.pi.router.asked if c.startswith("scan")],
                         ["scan energy 300 15", "scan energy 300 20"] * 5)   # … and was not even listened to
        phases = [r["phase"] for r in self.reports if r["phase"]]
        self.assertEqual(list(dict.fromkeys(phases)), list(install.ROUTER_STEPS))
        self.assertEqual({(r["step"], r["steps"]) for r in self.reports if r["phase"] == "router-wait"}, {(6, 6)})

        program = self.root / PROGRAM   # the shipped file, really unpacked
        self.assertEqual(program.stat().st_mode & 0o777, 0o755)
        self.assertEqual((program.stat().st_size, program.read_bytes()[:4]), (install.ROUTER_PROGRAM["size"], b"\x7fELF"))
        unit = (self.root / UNIT).read_text()
        self.assertIn(f"spinel+hdlc+uart:///dev/serial/by-id/{STICK}?uart-baudrate=115200&uart-init-deassert", unit)
        self.assertIn(" -I wpan0 -B eth0 -B wlan0 ", unit)   # cable before WLAN, not Tailscale
        self.assertIn("for i in eth0 wlan0; do", unit)
        for line in ("User=holitherm-thread", "Group=holitherm", "SupplementaryGroups=dialout", "NoNewPrivileges=yes",
                     "ProtectSystem=strict", "CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW", "Restart=always",
                     "ReadWritePaths=/var/lib/holitherm-thread-router", "StartLimitIntervalSec=0"):
            self.assertIn(line, unit.splitlines())
        self.assertNotIn("{", unit.split("ExecStart=")[0].split("[Service]")[1].replace("$${", ""))   # all filled in
        self.assertIn(install.ROUTER_USER, self.pi.users)
        data = self.path(install.ROUTER_DATA)
        self.assertEqual(data.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.pi.service["enabled"], self.pi.service["active"]), (True, True))
        self.assertEqual(self.pi.router.role(), "leader")

        kept = self.root / KEPT
        self.assertEqual((kept.stat().st_mode & 0o777, kept.parent.stat().st_mode & 0o777), (0o600, 0o700))
        self.assertEqual(json.loads(kept.read_text())["dataset"], self.pi.router.dataset)
        view = status["zigbee"]["thread"]["router"]
        self.assertEqual({key: view[key] for key in ("present", "enabled", "active", "failed", "log", "arch_ok", "port",
                                                     "name", "channel")},
                         {"present": True, "enabled": True, "active": True, "failed": False, "log": None, "arch_ok": True,
                          "port": STICK, "name": network["name"], "channel": 20})

    def test_the_key_goes_nowhere(self):
        self.set_up()
        parts = read_dataset(self.pi.router.dataset)
        self.pi.router_journal = f"dataset {self.pi.router.dataset}\nkey {parts[5].hex().upper()}, PSKc {parts[4].hex()}\n"
        self.pi.router.stop()   # it does not answer: its messages are shown
        status = self.ask("status")
        self.assertIn("•••", status["zigbee"]["thread"]["router"]["log"])
        text = json.dumps(status) + "\n".join(self.said) + json.dumps(self.reports)
        report = install.system_report(self.pi, self.root, os.open(self.data, os.O_RDONLY))
        for secret in (self.pi.router.dataset, parts[5].hex(), parts[5].hex().upper(), parts[4].hex()):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, report)
        self.assertIn("Thread-Router:    2026.11.0, Zustand antwortet nicht, Netz „HoLiTherm-", report)

    def test_again_keeps_the_network(self):
        self.set_up()
        before = self.pi.router.dataset
        status = self.ask("router")
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(self.pi.router.dataset, before)
        self.assertNotIn("PUT /node/dataset/active", self.pi.router.asked)
        self.assertEqual(self.pi.did("restart"), ["restart"])

    def test_another_stick_gets_the_network_back(self):
        """The router's own file carries the stick's number in its name: with another stick it starts without a network."""
        self.set_up()
        before = self.pi.router.dataset
        self.thread_stick(OTHER)
        self.assertEqual(self.shown()["port"], STICK)   # still the first one: the page says so
        self.pi.router.dataset = None
        status = self.ask("router")
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(self.pi.router.dataset, before)
        self.assertEqual(install.router_unit_port(self.root), OTHER)
        self.assertFalse([c for c in self.pi.router.asked if c.startswith("scan")])
        self.assertIn(f"• Das Thread-Netz von früher, „{install.router_kept(self.root)['name']}“, bekommt der Router zurück",
                      self.said)

    def test_a_network_it_has_already_is_kept_as_it_is(self):
        self.pi.router.dataset = make_dataset("Altes Netz", 17, KEY, PSKC)
        self.assertEqual(self.ask("router")["message"], "Der Thread-Router läuft: Funknetz „Altes Netz“ auf Kanal 17.")
        self.assertEqual(install.router_secrets(self.root),
                         {form for value in (self.pi.router.dataset, KEY.hex(), PSKC.hex()) for form in (value, value.upper())})

    def test_the_channel_when_the_stick_cannot_listen(self):
        self.pi.router.noise = None
        self.assertEqual(self.ask("router")["state"], "done")
        self.assertEqual(install.router_kept(self.root)["channel"], 15)
        self.assertTrue(any("ließen sich nicht abhören" in line for line in self.said))

    def test_zigbee_on_15(self):
        (self.path(install.ZIGBEE_DATA) / install.ZIGBEE_CONFIG).write_text("advanced:\n  channel: 15\n")
        self.pi.router.noise = {15: -98, 20: -60, 25: -60}   # a draw: the first one
        self.assertEqual(self.ask("router")["state"], "done")
        self.assertEqual(install.router_kept(self.root)["channel"], 20)

    def test_what_it_needs(self):
        (self.root / "dev/serial/by-id" / STICK).unlink()
        self.refused("Der Thread-Stick steckt nicht (mehr) am Pi.")
        self.thread_stick(STICK)
        self.pi.arch = "armhf"
        self.refused("nur für den Raspberry Pi mit 64-Bit-System")
        self.assertFalse(self.shown()["arch_ok"])
        self.pi.arch = "arm64"
        self.forwarding.unlink()
        self.refused("IPv6 abgeschaltet")
        self.forwarding.write_text("0\n")
        shutil.rmtree(self.root / "sys/class/net")
        self.refused("weder einen LAN-Anschluss noch WLAN")
        self.assertFalse((self.root / UNIT).exists())
        (self.path(install.THREAD_DIR) / install.THREAD_STICK).unlink()
        self.refused("Erst einen Thread-Stick einrichten")
        self.assertEqual(self.pi.did("enable", "restart", "start"), [])

    def test_a_damaged_program_is_not_used(self):
        with mock.patch.dict(install.ROUTER_PROGRAM, {"sha256": "0" * 64}):
            self.refused("ist beschädigt")
        self.assertFalse((self.root / PROGRAM).exists())
        with mock.patch.dict(install.ROUTER_PROGRAM, {"file": "README.md"}):
            self.refused("lässt sich nicht auspacken")
        self.assertEqual(self.pi.did("enable", "restart", "start"), [])

    def test_a_first_try_that_fails_leaves_nothing(self):
        self.pi.router_silent = True
        self.pi.router_journal = "otbr-agent: RadioSpinelNoResponse\nnetworkKey: \"00112233445566778899aabbccddeeff\"\n"
        status = self.refused("Der Thread-Router meldet sich nicht")
        self.assertIn("RadioSpinelNoResponse", status["details"])
        self.assertFalse((self.root / UNIT).exists() or (self.root / PROGRAM).exists())
        self.assertEqual((self.pi.service["enabled"], self.pi.service["active"]), (False, False))
        self.assertEqual(self.forwarding.read_text().strip(), "0")
        self.assertFalse(status["zigbee"]["thread"]["router"]["present"])

    def test_a_later_try_that_fails_leaves_what_was_there(self):
        self.set_up()
        self.pi.router_silent = True
        self.refused("Der Thread-Router meldet sich nicht")
        self.assertTrue((self.root / UNIT).exists())
        self.assertTrue(self.pi.service["enabled"])
        self.assertEqual(self.forwarding.read_text().strip(), "1")

    def test_a_network_that_never_stands(self):
        self.pi.router.attach = 10_000
        self.refused("steht nach anderthalb Minuten noch nicht")
        self.assertFalse((self.root / UNIT).exists())
        self.assertTrue((self.root / KEPT).exists())   # for the next try

    def test_stop_and_start(self):
        self.refused("noch nicht eingerichtet", "router-start")
        self.set_up()
        self.assertEqual(self.ask("router-stop")["message"], "Der Thread-Router ist angehalten.")
        self.assertEqual((self.pi.service["enabled"], self.pi.service["active"], self.pi.router.running), (False,) * 3)
        self.assertEqual(self.forwarding.read_text().strip(), "0")   # as before the router
        view = self.shown()
        self.assertEqual((view["present"], view["enabled"], view["log"]), (True, False, None))
        self.assertEqual(self.ask("router-start")["message"], "Der Thread-Router startet.")
        self.assertEqual((self.pi.service["enabled"], self.pi.service["active"]), (True, True))

    def test_a_pi_that_passed_on_ipv6_before_goes_on_doing_so(self):
        self.forwarding.write_text("1\n")   # e.g. a Pi that is a router itself
        self.set_up()
        self.ask("router-stop")
        self.assertEqual(self.forwarding.read_text().strip(), "1")

    def test_remove_and_set_up_again(self):
        self.set_up()
        before = self.pi.router.dataset
        self.assertEqual(self.ask("router-remove")["message"],
                         "Der Thread-Router ist entfernt. Sein Funknetz ist gemerkt, falls du ihn wieder einrichtest.")
        self.assertFalse((self.root / UNIT).exists() or self.path(install.ROUTER_DIR).exists())
        self.assertTrue((self.root / KEPT).exists() and self.path(install.ROUTER_DATA).is_dir())
        self.assertEqual(self.forwarding.read_text().strip(), "0")
        self.assertFalse(self.pi.service["enabled"] or self.pi.router.running)
        self.assertFalse(self.shown()["present"])
        self.pi.router.dataset = None
        self.set_up()
        self.assertEqual(self.pi.router.dataset, before)

    def test_what_the_page_gets_while_it_does_not_stand(self):
        self.set_up()
        self.pi.router_journal = "otbr-agent: Role detached\n"
        self.assertIsNone(self.shown()["log"])       # it stands: nothing to read
        self.pi.router.attach = 10_000
        self.pi.router.enable(True)
        self.assertEqual(self.shown()["log"], "otbr-agent: Role detached")
        self.pi.router.stop()
        self.pi.service.update(active=False, restarts=7)
        view = self.shown()
        self.assertEqual((view["active"], view["restarts"], view["log"]), (False, 7, "otbr-agent: Role detached"))

    def counters(self, name, *values, more=b""):
        path = self.path(install.ROUTER_DATA) / name
        value = b"".join(v.to_bytes(4, "little") for v in values)
        path.write_bytes(b"\x01\0\x08\0" + bytes(8) + b"\x02\0" + len(value).to_bytes(2, "little") + value + more)
        return path

    def test_how_often_the_stick_failed(self):
        self.set_up()
        self.assertIsNone(self.shown()["counters"])
        old = self.counters("0_18b4300000000001-tmp.data", 9, 9, 9, 9)
        os.utime(old, (1, 1))   # an earlier stick's
        self.counters("0_18b4300000000002-tmp.data", 3, 1, 4, 0)
        self.assertEqual(self.shown()["counters"], {"timeouts": 3, "resets": 1, "restored": 4, "errors": 0})
        self.assertIn("3-mal keine Antwort, 1-mal von selbst neu gestartet, 4-mal gleich weitergefunkt",
                      install.router_text(self.root))

    def test_nothing_in_the_routers_folder_is_trusted(self):
        self.set_up()
        secret = self.tmp / "geheim"
        secret.write_bytes(b"\x02\0\x10\0" + bytes(range(16)))
        link = self.path(install.ROUTER_DATA) / "0_18b4300000000001-tmp.data"
        link.symlink_to(secret)
        self.assertIsNone(self.shown()["counters"])
        link.unlink()
        for broken in (b"", b"\x02", b"\x02\0\xff\xff", b"\x02\0\x08\0" + bytes(8)):
            link.write_bytes(broken)
            self.assertIsNone(self.shown()["counters"], broken)

    def test_the_thread_firmware_anew(self):
        """The router lets go of its stick while that gets a firmware – and comes back, also when it did not work."""
        self.set_up()
        found = {"model": "SONOFF Dongle Plus MG24", "list": "https://example.invalid/liste"}
        for result in (("2.4.3", "2.4.4.0"), install.InstallError("Der Stick antwortet nicht.")):
            self.pi.commands.clear()
            running = []

            def flash(*args):
                running.append(self.pi.router.running)
                if isinstance(result, Exception):
                    raise result
                return result

            with mock.patch.object(install, "zigbee2mqtt_unit_port", lambda root, unit="": OTHER), \
                    mock.patch.object(install, "stick_image", lambda *args: ({"version": "2.4.4"}, b"x")), \
                    mock.patch.object(install, "stick_maker", lambda port: found), \
                    mock.patch.object(install, "stick_list", lambda *args: {"checked": 0.0}), \
                    mock.patch.object(install, "thread_flash", flash):
                self.ask(json.dumps({"id": "0123abcf", "action": "thread", "port": STICK}))
            self.assertEqual((running, self.pi.did("stop", "start"), self.pi.router.running), ([False], ["stop", "start"], True))
        self.ask("router-stop")   # held: it stays so
        self.pi.commands.clear()
        with mock.patch.object(install, "zigbee2mqtt_unit_port", lambda root, unit="": OTHER), \
                mock.patch.object(install, "stick_image", lambda *args: ({"version": "2.4.4"}, b"x")), \
                mock.patch.object(install, "stick_maker", lambda port: found), \
                mock.patch.object(install, "stick_list", lambda *args: {"checked": 0.0}), \
                mock.patch.object(install, "thread_flash", lambda *args: ("2.4.3", "2.4.4.0")):
            self.ask(json.dumps({"id": "0123abcf", "action": "thread", "port": STICK}))
        self.assertEqual(self.pi.did("start"), [])


class RouterUpdateTest(RouterSetup, InstallBase):
    """An update of HoLiTherm brings the router's program and service up to date – and „--uninstall“ takes them along."""

    ask, path = Base.ask, Base.path

    def setUp(self):
        self.reports, self.said = [], []
        patcher = mock.patch.object(install, "say", lambda text="": self.said.append(text))
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.data = self.root / install.DATA_DIR.lstrip("/")
        self.data.mkdir(parents=True, exist_ok=True)
        self.pi.anything = True

    def update(self):
        self.pi.commands.clear()
        code = install.main(["--root", str(self.root), "--source", str(self.src)], self.pi)
        self.assertEqual(code, 0)

    def setup_router(self):
        shutil.copytree(Path(install.__file__).parent / "thread", self.src / "thread", dirs_exist_ok=True)
        self.assertEqual(self.ask("router")["state"], "done")

    def restarts(self):
        """In which order the router and the app started anew."""
        return [c[-1] for c in self.pi.commands if c[:2] in (("systemctl", "try-restart"), ("systemctl", "restart"))]

    def test_nothing_changed_nothing_restarts(self):
        self.setup_router()
        self.update()
        self.assertEqual(self.restarts(), [install.NAME])

    def test_a_new_program_or_service(self):
        self.setup_router()
        for change in (lambda: (self.root / PROGRAM).write_bytes(b"older"),
                       lambda: (self.root / UNIT).write_text((self.root / UNIT).read_text() + "# older\n")):
            change()
            self.update()
            self.assertEqual(self.restarts(), [install.ROUTER_SERVICE, install.NAME])   # before the app: no drop-out
            self.assertIn(("systemctl", "try-restart", "--no-block", install.ROUTER_SERVICE), self.pi.commands)
            self.assertFalse(install.refresh_router(self.pi, self.root, self.src))

    def test_an_update_never_fails_because_of_it(self):
        self.setup_router()
        shutil.rmtree(self.root / "sys/class/net")
        self.update()
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertTrue([line for line in self.said if line.startswith("⚠ Der Thread-Router bleibt, wie er ist: ")])

    def test_without_a_router(self):
        self.update()
        self.assertFalse((self.root / UNIT).exists() or self.path(install.ROUTER_DIR).exists())
        self.assertEqual(self.restarts(), [install.NAME])
        self.assertIn(f"Environment=HEIZAPP_THREAD_DIR={install.ROUTER_RUN}", self.path(install.UNIT).read_text())

    def test_uninstall(self):
        self.setup_router()
        self.update()
        install.main(["--root", str(self.root), "--uninstall"], self.pi)
        self.assertFalse((self.root / UNIT).exists() or self.path(install.ROUTER_DIR).exists())
        self.assertTrue((self.root / KEPT).exists())
        self.assertIn(install.ROUTER_USER, self.pi.users)
        install.main(["--root", str(self.root), "--uninstall", "--purge"], self.pi)
        self.assertFalse(self.path(install.THREAD_DIR).exists() or self.path(install.ROUTER_DATA).exists())
        self.assertNotIn(install.ROUTER_USER, self.pi.users)


class RouterAppTest(RouterSetup, AppBase):
    """The app's side: the actions, and the router it watches."""

    def make_zigbee(self):
        self.router = ThreadRouter(self.root / install.ROUTER_RUN.lstrip("/"), self.tmp / "thread-router.json")
        self.router.look = self.router.closer = 0.01
        zigbee = Zigbee(self.data, poll=0.01, router=self.router)
        zigbee.pickup = 1.0
        self.addCleanup(self.router.stop)
        return zigbee

    def test_the_app_follows_it(self):
        self.start_service()
        self.router.start()
        view = self.zigbee.refresh()["zigbee"]
        self.assertFalse(view["programs"]["thread"]["router"]["present"])
        self.assertEqual((view["router"]["up"], view["router"]["since"]), (False, None))
        with self.assertLogs("heizapp", "INFO") as said:
            view = self.zigbee.set_up_router()["zigbee"]
            self.assertEqual((view["job"]["action"], view["busy"]), ("router", "router"))
            with self.assertRaises(ActionError) as caught:
                self.zigbee.router_service(False)
            self.assertIn("Thread-Router wird gerade eingerichtet", str(caught.exception))
            view = self.view_when(lambda v: v["job"]["state"] == "done" and not v["busy"] and v["router"]["up"])
        shown = view["programs"]["thread"]["router"]
        self.assertEqual((shown["enabled"], shown["port"], shown["channel"]), (True, STICK, 20))
        self.assertRegex(view["job"]["message"], "^Der Thread-Router läuft: Funknetz „HoLiTherm-[0-9A-F]{4}“ auf Kanal 20.$")
        self.assertIn("Zigbee: Thread-Router angestoßen", "\n".join(said.output))
        self.assertTrue(self.router._kept["since"])

        for wrong in (None, "ja", 1):
            with self.assertRaises(ActionError) as caught:
                self.zigbee.router_service(wrong)
            self.assertEqual(caught.exception.status, 400)
        result = self.zigbee.router_service(False)
        self.assertEqual(result["message"], "Der Thread-Router ist angehalten.")
        view = self.view_when(lambda v: not v["router"]["up"])
        time.sleep(0.1)
        self.assertEqual(self.router.view()["count"], 0)   # held by hand: no drop-out
        self.assertEqual(self.zigbee.router_service(True)["message"], "Der Thread-Router startet.")
        self.view_when(lambda v: v["router"]["up"])
        result = self.zigbee.remove_router()
        self.assertFalse(result["zigbee"]["programs"]["thread"]["router"]["present"])
        self.assertEqual((result["zigbee"]["router"]["since"], (self.tmp / "thread-router.json").exists()), (None, False))

    def test_when_its_network_has_to_stand(self):
        self.assertFalse(self.zigbee._router_meant())
        self.start_service()
        self.zigbee.set_up_router()
        self.view_when(lambda v: v["job"]["state"] == "done" and not v["busy"])
        for job in ("thread", "router", "router-start", "router-stop", "router-remove"):   # it is worked on
            with mock.patch.object(self.zigbee, "_doing", job):
                self.assertFalse(self.zigbee._router_meant(), job)
        with mock.patch.object(self.zigbee, "_doing", "firmware"):   # the Zigbee stick's: not this one's business
            self.assertTrue(self.zigbee._router_meant())
        self.assertTrue(self.zigbee._router_meant())
        self.zigbee.router_service(False)
        self.assertFalse(self.zigbee._router_meant())

    def test_an_interrupted_one(self):
        (self.data / install.ZIGBEE_STATUS).write_text(json.dumps(
            {"id": "0123abcd", "action": "router", "state": "running", "phase": "router-wait",
             "started": "2026-12-20T10:00:00+01:00", "at": "2026-12-20T10:00:05+01:00"}))
        view = self.make_zigbee().view()
        self.assertEqual((view["job"]["state"], view["busy"]), ("failed", None))
        self.assertIn("„Thread-Router einrichten“", view["job"]["message"])

    def test_the_protocol(self):
        from heizapp.support import Support
        self.start_service()
        self.zigbee.set_up_router()
        self.view_when(lambda v: v["job"]["state"] == "done" and not v["busy"])
        self.router._step()
        support = Support.__new__(Support)
        support.zigbee = self.zigbee
        text = support._zigbee_text()
        self.assertRegex(text, r"Thread-Router an, Netz „HoLiTherm-....“ auf Kanal 20, Zustand leader · 0 Aussetzer seit 20")
        self.assertIn("zuletzt Thread-Router: ", text)
        self.zigbee.router_service(False)
        self.assertIn("Thread-Router aus, Netz „HoLiTherm-", support._zigbee_text())

    def test_a_thread_router_that_makes_no_sense(self):
        from heizapp.zigbee import _router
        self.assertIsNone(_router("x"))
        shown = _router({"present": 1, "enabled": True, "name": 7, "channel": 99, "port": "../x", "counters": {"resets": -1},
                         "log": ["x"], "restarts": "3"})
        self.assertEqual(shown, {"arch_ok": False, "present": False, "enabled": True, "active": False, "failed": False,
                                 "restarts": 0, "log": None, "version": None, "name": None, "port": None, "channel": None,
                                 "counters": {"timeouts": 0, "resets": 0, "restored": 0, "errors": 0}})


class DropOutTest(unittest.TestCase):
    """What counts as a drop-out – step by step, with a router that answers, hangs or is gone."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.fake = FakeRouter(self.tmp / "run", attach=0)
        self.fake.dataset = make_dataset()
        self.addCleanup(self.fake.stop)
        self.on = True
        self.clock = 1000.0
        patcher = mock.patch("heizapp.thread_router.time.monotonic", lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.router = self.watch()
        self.fake.start()

    def watch(self):
        router = ThreadRouter(self.tmp / "run", self.tmp / "thread-router.json")
        router.meant = lambda: self.on
        router.answer = 0.05
        return router

    def step(self, seconds=5.0):
        self.clock += seconds
        self.router._step()
        return self.router.view()

    def test_only_after_it_stood(self):
        self.fake.stop()
        for _ in range(4):
            view = self.step()
        self.assertEqual((view["state"], view["up"], view["since"], view["count"]), (None, False, None, 0))
        self.fake.start()
        view = self.step()
        self.assertEqual((view["state"], view["up"], view["count"]), ("leader", True, 0))
        self.assertLess(abs(datetime.now().timestamp() - datetime.fromisoformat(view["since"]).timestamp()), 5)

    def test_the_program_starts_anew(self):
        self.step()
        self.fake.stop()
        self.assertEqual(self.step()["count"], 0)       # one look may go wrong
        view = self.step(2)
        self.assertEqual((view["count"], view["out"], view["outages"][0]["seconds"]), (1, True, None))
        self.fake.start()
        self.fake.attach = 2                            # it is there, but its network does not stand yet: the same drop-out
        self.assertEqual(self.step(2)["state"], "detached")
        self.step(2)
        view = self.step(9)
        self.assertEqual((view["count"], view["out"], view["up"]), (1, False, True))
        self.assertEqual({k: view["outages"][0][k] for k in ("seconds", "kind")}, {"seconds": 15, "kind": "restart"})
        self.assertIn("1 Aussetzer seit ", self.router.summary())
        self.assertIn("15 s, das Programm hat neu gestartet)", self.router.summary())

    def test_a_single_bad_look_is_none(self):
        self.step()
        self.fake.hangs = True
        self.step()
        self.fake.hangs = False
        self.assertEqual(self.step()["count"], 0)
        self.fake.hangs = True
        self.step()
        self.fake.hangs = False                         # another single one: not two in a row
        self.assertEqual(self.step()["count"], 0)

    def test_the_kinds(self):
        self.step()
        self.fake.attach, self.fake._answers = 10_000, 0       # its network is gone, the program answers
        self.step()
        view = self.step()
        self.assertEqual((view["state"], view["outages"][0]["kind"]), ("detached", "network"))
        self.fake.hangs = True
        self.assertEqual(self.step()["outages"][0]["kind"], "silent")
        self.fake.hangs = False
        self.assertEqual(self.step()["outages"][0]["kind"], "silent")   # says more than „network“: stays

    def test_nothing_counts_while_it_is_held(self):
        self.step()
        self.on = False
        self.fake.stop()
        for _ in range(3):
            view = self.step()
        self.assertEqual((view["count"], view["state"]), (0, None))
        self.on = True                                   # it starts: no drop-out before it stood again
        for _ in range(3):
            self.assertEqual(self.step()["count"], 0)

    def test_held_during_a_drop_out(self):
        self.step()
        self.fake.stop()
        self.step()
        self.step()
        self.on = False
        view = self.step()
        self.assertEqual((view["count"], view["out"], view["outages"][0]["seconds"]), (1, False, 10))

    def test_the_app_starts_anew(self):
        self.step()
        self.fake.stop()
        self.step()
        self.step()
        self.router = self.watch()                       # in the middle of a drop-out
        view = self.router.view()
        self.assertEqual((view["count"], view["out"], view["outages"][0]["seconds"]), (1, False, None))
        self.assertIn("Dauer unbekannt", self.router.summary())
        self.step()
        self.assertEqual(self.step()["count"], 1)        # it has not seen the network stand: no second one
        self.fake.start()
        self.assertEqual(self.step()["since"], view["since"])

    def test_many_and_a_broken_file(self):
        self.step()
        for number in range(1, 121):
            self.fake.enabled = False
            self.step()
            self.step()
            self.fake.enabled = True
            self.step(number)
        view = self.router.view()
        self.assertEqual((view["count"], len(view["outages"]), len(self.router._kept["outages"])), (120, 10, 100))
        self.assertEqual([o["seconds"] for o in view["outages"]], list(range(125, 115, -1)))   # the newest, newest first
        self.assertEqual(self.watch().view()["count"], 120)
        path = self.tmp / "thread-router.json"
        for text in ("kaputt", "[]", '{"count": "viele", "since": 3, "outages": [7, {"at": "x"}, {"at": "y", "kind": "silent"}]}'):
            path.write_text(text)
            view = self.watch().view()
            self.assertEqual((view["since"], view["count"]), (None, 1 if "viele" in text else 0))

    def test_without_a_router(self):
        router = ThreadRouter(None)
        router.start()
        self.assertIsNone(router.view())
        self.assertIsNone(router._thread)
        router.stop()

    def test_an_answer_that_makes_no_sense(self):
        with mock.patch.object(FakeRouter, "role", lambda fake: {"a": 1}):
            self.assertEqual(self.router._ask(), (None, "silent"))
        with mock.patch.object(FakeRouter, "role", lambda fake: "x" * 5000):
            self.assertEqual(self.router._ask(), (None, "silent"))


class AccessTest(unittest.TestCase):
    """The access to the network, for the Matter program on the same Pi (0.5.20)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.fake = FakeRouter(self.tmp, attach=0)
        self.addCleanup(self.fake.stop)
        self.router = ThreadRouter(self.tmp)
        self.router.answer = 0.2

    def test_there_is_one(self):
        self.fake.dataset = make_dataset()
        self.fake.start()
        self.assertEqual(self.router.dataset(), self.fake.dataset)
        self.assertEqual(logs.redact(f"dataset {self.fake.dataset} set"), "dataset ••• set")   # it is a secret from now on

    def test_there_is_none(self):
        self.assertIsNone(ThreadRouter(None).dataset())
        self.assertIsNone(self.router.dataset())   # the router does not run
        self.fake.start()
        self.assertIsNone(self.router.dataset())   # it has no network yet
        self.fake.dataset = "nothing of the kind"
        self.assertIsNone(self.router.dataset())
        self.fake.dataset, self.fake.hangs = make_dataset(), True
        self.assertIsNone(self.router.dataset())


class SecretTest(unittest.TestCase):
    def test_the_password_key_of_a_thread_network(self):
        text = '{"networkKey": "00112233445566778899aabbccddeeff", "pskc": "ffeeddccbbaa99887766554433221100", "channel": 15}'
        wanted = '{"networkKey": "•••", "pskc": "•••", "channel": 15}'
        self.assertEqual(install.scrub(text, set()), wanted)
        self.assertEqual(logs.redact(text), wanted)


if __name__ == "__main__":
    unittest.main()
