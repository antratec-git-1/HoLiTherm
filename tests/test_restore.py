"""Tests for „Zurückspielen“ (Einrichtung › System › Sicherung): the root part install.py --restore, the app's part
heizapp.restore, its API, and what the installer sets up for it.

The Pi is a folder with made-up files (test_backup.Base); systemd is a list of what runs. Backups are real ones, made, locked,
opened and put back as on the Pi. A power cut is a child process that ends in the middle, without any clearing up.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
import socket
import sys
import tarfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import warnings
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from heizapp import backup, restore, server  # noqa: E402
from heizapp.backup import Backups  # noqa: E402
from heizapp.restore import Restore, Upload  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.support import Support  # noqa: E402
from test_backup import CAMERA, NETWORK, PASSWORD, TOKEN, Base as BackupBase, Pi  # noqa: E402
from test_install import Base as InstallBase  # noqa: E402

APP, ZIGBEE, MATTER = install.NAME, install.ZIGBEE_SERVICE, install.MATTER_SERVICE
HERE, ELSEWHERE = "0123456789abcdef" * 2, "fedcba9876543210" * 2   # two Pis


class Systemd(Pi):
    """What runs, and what starts together with the Pi."""

    def __init__(self):
        super().__init__()
        self.enabled, self.running = {APP, ZIGBEE, MATTER}, {APP, ZIGBEE, MATTER}

    def run(self, *cmd, **more) -> str:
        if cmd[0] == "systemctl" and cmd[-1] in (APP, ZIGBEE, MATTER):
            {"stop": self.running.discard, "start": self.running.add, "restart": self.running.add}.get(cmd[1],
                                                                                                       lambda x: 0)(cmd[-1])
            {"disable": self.enabled.discard, "enable": self.enabled.add}.get(cmd[1], lambda x: 0)(cmd[-1])
            if "--now" in cmd:
                (self.running.add if cmd[1] == "enable" else self.running.discard)(cmd[-1])
        return super().run(*cmd, **more)

    def ok(self, *cmd) -> bool:
        super().ok(*cmd)
        return cmd[1] == "is-enabled" and cmd[-1] in self.enabled


class Base(BackupBase):
    def setUp(self):
        super().setUp()
        self.pi = Systemd()
        up = mock.patch.object(install, "wait_until_up", return_value="0.5.35")
        self.up = up.start()
        self.addCleanup(up.stop)
        self.write("/etc", {"machine-id": HERE})
        for unit in (install.ZIGBEE_SERVICE_UNIT, install.MATTER_SERVICE_UNIT):
            self.write(os.path.dirname(unit), {os.path.basename(unit): "[Service]\n"})

    def open(self, **given) -> dict:
        """The first step, as the app orders it. Without more: the newest one on the Pi."""
        status = self.ask("open", **(given or {"backup": install.backups(self.root)[0]["id"]}))
        self.assertEqual(status["state"], "done", status)
        return status["opened"]

    def restore(self, opened: str | None = None) -> dict:
        """The second step: holitherm-einspielen.service. Without opened: started by the mark of a run that was cut off."""
        if opened:
            (self.data / install.RESTORE_REQUEST).write_text(json.dumps({"id": "00112233", "action": "restore",
                                                                         "opened": opened}))
        self.assertEqual(install.main(["--root", str(self.root), "--restore"], self.pi), 0)
        self.assertFalse((self.data / install.RESTORE_REQUEST).exists())
        return self.status()

    def status(self) -> dict:
        return json.loads((self.data / install.RESTORE_STATUS).read_text())

    def everything(self) -> dict[str, bytes]:
        """All that belongs into a backup, as it lies there right now."""
        found = {}
        for part, place in install.BACKUP_PLACES.items():
            top = self.root / place.lstrip("/")
            for path in top.rglob("*") if top.is_dir() else ():
                name = path.relative_to(top).as_posix()
                if path.is_file() and install.BACKUP_PARTS[part].fullmatch(name) and "logs" not in path.parts:
                    found[f"{part}/{name}"] = path.read_bytes()
        return found

    def change_everything(self) -> None:
        """What a while of use, or a new memory card, makes of it."""
        self.write(install.DATA_DIR, {"heizungen.conf": "192.168.1.77 ANDERERTOKEN\n", "heizungen.conf.vorher": "auch anders",
                                      "data/data.json": json.dumps({"rooms": {"r9": {"name": "Keller"}}}),
                                      "data/data.json.vorher": "{}", "data/energy/zaehler.json": '{"neu": 1}'})
        (self.data / "data/kameras.json").unlink()
        self.write(install.ZIGBEE_DATA, {"configuration.yaml": "network_key: ein-anderer\n", "database.db": '{"id":2}\n'})
        self.write(install.MATTER_DATA,
                   {"server-1-fff1/driver.json": '{"neu": 1}', "server-1-fff1/wal/0000000b.jsonl": '{"b":2}\n',
                                         "nodes/7/snapshot.json.gz": "neu"})
        self.write("/etc/default", {"holitherm": "HEIZAPP_PASSWORD=neu\n"})

    def leftovers(self) -> list[str]:
        """What must be gone once it is over."""
        return sorted(p.name for p in self.base.iterdir() if not install.BACKUP_NAME.fullmatch(p.name)
                      and p.name not in (install.BACKUP_KEY, "install.lock"))

    def tar(self, *entries, about: dict | None = None, tail: bytes = b"") -> Path:
        """A backup made by hand – with whatever someone may put into one."""
        self.base.mkdir(parents=True, exist_ok=True)
        path = self.base / "0900-20261226-120000-hand.tar.gz"
        with gzip.open(path, "wb") as fh:
            with tarfile.open(fileobj=fh, mode="w:") as tar:
                for name, data in ((install.BACKUP_ABOUT, json.dumps(about or {"format": 1}).encode()),
                                   ("app/data/data.json", b"{}"), *entries):
                    if isinstance(data, bytes):
                        entry = tarfile.TarInfo(name)
                        entry.size = len(data)
                        tar.addfile(entry, io.BytesIO(data))
                    else:   # a ready-made entry
                        tar.addfile(data, io.BytesIO(bytes(data.size)))
            fh.write(tail)
        return path


class OpenTest(Base):
    """The first step: nothing changes yet."""

    def test_one_of_the_pi(self):
        with mock.patch.object(install, "zigbee_network",
                               return_value={"configured": True, "port": "usb-x", "channel": 25, "devices": 14}):
            self.write(install.DATA_DIR, {"data/data.json": json.dumps(
                {"rooms": {"a": {}, "b": {}}, "plans": {"p": {}}, "cameras": {"c": {}}, "settings": {"pin": {"hash": "x"}}})})
            self.make("hand")
        before = self.everything()
        opened = self.open()
        self.assertEqual({key: opened[key] for key in ("kind", "version", "same", "rooms", "plans", "cameras", "devices", "pin",
                                                       "login")},
                         {"kind": "hand", "version": None, "same": True, "rooms": 2, "plans": 1, "cameras": 1, "devices": 14,
                          "pin": False, "login": False})                # those that are set here stay
        self.assertEqual(opened["created"], install.backups(self.root)[0]["at"])
        self.assertEqual(opened["size"], sum(len(x) for x in self.content().values()))
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.leftovers(), ["geoeffnet.json", "geoeffnet.tar.gz"])
        for name in self.leftovers():
            self.assertEqual(oct((self.base / name).stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.pi.running, {APP, ZIGBEE, MATTER})

    def test_of_another_pi(self):
        self.make()
        self.write("/etc", {"machine-id": ELSEWHERE})
        self.assertFalse(self.open()["same"])
        for unknown in ("", "nichts"):                                # two that are both unknown are not the same one
            self.write("/etc", {"machine-id": unknown})
            self.make()
            self.assertFalse(self.open()["same"])

    def test_a_file_from_the_phone(self):
        key, _ = self.set_password()
        self.ask("save")
        os.replace(self.data / install.BACKUP_OUT, self.data / install.RESTORE_FILE)
        self.write("/etc", {"machine-id": ELSEWHERE})
        shutil.rmtree(self.base)                                       # a new memory card: neither backups nor a password
        wrong = self.ask("open", key="11" * 64)
        self.assertEqual((wrong["state"], wrong["message"]), ("failed", "Das Passwort passt nicht zu dieser Sicherung."))
        self.assertEqual(self.leftovers(), [])
        self.assertTrue((self.data / install.RESTORE_FILE).exists())   # for another try
        opened = self.open(key=key.hex())
        self.assertEqual((opened["kind"], opened["same"], opened["rooms"]), ("hand", False, 1))
        text = (self.data / install.BACKUP_STATUS).read_text() + " ".join(self.said)
        for secret in (key.hex(), TOKEN, CAMERA, NETWORK):
            self.assertNotIn(secret, text)
        (self.data / install.RESTORE_FILE).unlink()
        gone = self.ask("open", key=key.hex())
        self.assertIn("noch einmal auswählen", gone["message"])

    def test_through_no_link(self):
        """The app's folder belongs to the app: whoever got into it must not make root read another file."""
        key, _ = self.set_password()
        (self.data / install.RESTORE_FILE).symlink_to(self.base / install.BACKUP_KEY)
        status = self.ask("open", key=key.hex())
        self.assertEqual(status["state"], "failed")
        self.assertIn("keine normale Datei", status["message"])

    def test_not_there_any_more(self):
        self.make()
        status = self.ask("open", backup="0099")
        self.assertEqual(status["state"], "failed")
        self.assertIn("gibt es nicht mehr", status["message"])

    def test_what_is_no_order(self):
        self.make()
        for more in ({}, {"backup": 1}, {"backup": "../x"}, {"backup": None}, {"key": "11"}, {"key": None}, {"key": "ZZ" * 64},
                     {"key": "11" * 64, "backup": "0001", "id": "nicht so"}):
            self.assertEqual(self.ask("open", **more)["state"], "failed", more)
        self.assertEqual(self.leftovers(), [])

    def test_made_by_a_newer_version(self):
        self.run_install()                                              # 1.2.3
        for version, fine in (("1.2.3", True), ("1.2.2", True), (None, True), ("1.2.4", False), ("1.10", False)):
            self.tar(about={"format": 1, "version": version})
            status = self.ask("open", backup="0900")
            self.assertEqual(status["state"], "done" if fine else "failed", version)
            if not fine:
                self.assertIn("neueren Version", status["message"])
        self.tar(about={"format": 2, "version": "1.2.3"})
        self.assertIn("neueren Version", self.ask("open", backup="0900")["message"])
        self.assertEqual(self.leftovers(), [])

    def test_what_does_not_belong_into_one(self):
        link, twin, device, folder, holes = (tarfile.TarInfo("app/data/kameras.json") for _ in range(5))
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
        twin.type, twin.linkname = tarfile.LNKTYPE, "app/data/data.json"
        device.type, folder.type = tarfile.CHRTYPE, tarfile.DIRTYPE
        holes.size, holes.pax_headers = 5, {"GNU.sparse.map": "0,5", "GNU.sparse.size": "9000000000"}   # 5 bytes that become 9 GB
        cases = [("../../etc/passwd", b"x"), ("/etc/passwd", b"x"), ("app/../../x", b"x"), ("app/data/../../../x.json", b"x"),
                 ("app/run.py", b"x"), ("app/data/logs/x.log", b"x"), ("app/data/data.json.vorher", b"x"), ("etc/passwd", b"x"),
                 ("system/sudoers", b"x"), ("system/../x", b"x"), ("app/restore-request.json", b"{}"), ("matter/x/../../y", b"x"),
                 ("zigbee/../x.json", b"x"), ("app/data/data.json", b"{}"), ("sicherung.json", b"{}"),
                 *((x.name, x) for x in (link, twin, device, folder, holes))]
        for name, data in cases:
            self.tar((name, data))
            status = self.ask("open", backup="0900")
            self.assertEqual(status["state"], "failed", (name, data))
            self.assertIn("beschädigt", status["message"])
        with mock.patch.object(install, "BACKUP_LARGEST", 100):
            self.tar(("app/data/kameras.json", b"x" * 101))
            self.assertIn("beschädigt", self.ask("open", backup="0900")["message"])
            self.assertIn("app/data/kameras.json ist zu groß", " ".join(self.said))   # the protocol says what it was
        self.said.clear()
        with mock.patch.object(install, "BACKUP_WHOLE", 150):
            self.tar(("app/data/kameras.json", b"x" * 99), ("app/data/thread-router.json", b"x" * 99))
            self.assertIn("beschädigt", self.ask("open", backup="0900")["message"])
            self.assertIn("app/data/thread-router.json ist zu groß", " ".join(self.said))
        self.assertEqual(self.leftovers(), [])

    def test_damaged(self):
        self.make()
        path, whole = self.newest(), self.newest().read_bytes()
        for broken in (whole[:-1], whole[:len(whole) // 2], whole[:-6] + b"\0" + whole[-5:], b"", b"irgendwas"):
            path.write_bytes(broken)
            status = self.ask("open", backup="0001")
            self.assertEqual(status["state"], "failed", len(broken))
        path.write_bytes(whole)
        self.open()

    def test_without_the_apps_data(self):
        path = self.base / "0900-20261226-120000-hand.tar.gz"
        self.base.mkdir(parents=True)
        with tarfile.open(path, "w:gz") as tar:
            entry = tarfile.TarInfo(install.BACKUP_ABOUT)
            entry.size = 13
            tar.addfile(entry, io.BytesIO(b'{"format": 1}'))
        self.assertIn("fehlen die Daten", self.ask("open", backup="0900")["message"])

    def test_no_room_for_it(self):
        self.set_password()
        self.ask("save")
        os.replace(self.data / install.BACKUP_OUT, self.data / install.RESTORE_FILE)
        with mock.patch.object(install, "free_mb", return_value=install.BACKUP_FREE_MB - 1):
            status = self.ask("open", key=install.backup_key(self.root)["key"])
        self.assertEqual(status["state"], "failed")
        self.assertIn("zu wenig Platz", status["message"])

    def test_the_backup_that_is_opened_outlasts_the_others(self):
        """Its turn to go may come before someone has made up their mind."""
        self.make("hand")
        first = self.open()
        for _ in range(install.BACKUP_OTHERS["hand"]):
            self.make("hand")
        self.assertNotIn("0001", [b["id"] for b in install.backups(self.root)])
        self.change_everything()
        self.assertEqual(self.restore(first["id"])["state"], "done")
        self.assertIn(b"Diele", self.everything()["app/data/data.json"])

    def test_not_put_back_after_all(self):
        self.make()
        self.open()
        os.utime(self.base / "geoeffnet.json", (time.time() - install.BACKUP_OPEN_FOR + 60,) * 2)
        self.ask("status")
        self.assertEqual(self.leftovers(), ["geoeffnet.json", "geoeffnet.tar.gz"])
        os.utime(self.base / "geoeffnet.json", (time.time() - install.BACKUP_OPEN_FOR - 1,) * 2)
        (self.base / install.RESTORE_MARK).write_text("{}")             # just being put back: it is needed
        self.ask("status")
        self.assertEqual(len(self.leftovers()), 3)
        (self.base / install.RESTORE_MARK).unlink()
        self.ask("status")
        self.assertEqual(self.leftovers(), [])

    def test_none_while_another_is_put_back(self):
        self.make()
        (self.base / install.RESTORE_MARK).write_text("{}")
        self.assertIn("schon eine", self.ask("open", backup="0001")["message"])


class RestoreTest(Base):
    """The second step: the files take their places."""

    def test_all_is_as_it_was(self):
        self.make("hand")
        before = self.everything()
        self.change_everything()
        self.write(install.MATTER_DATA, {"nodes/7/.lock": "", "nodes/7/x.pid": "77"})
        (self.root / "etc/default/holitherm").unlink()                   # a password that is set here would stay
        self.write("/etc", {"machine-id": ELSEWHERE})                    # else what was recorded since would stay
        changed = self.everything()
        opened = self.open()
        self.pi.commands.clear()
        status = self.restore(opened["id"])
        self.assertEqual((status["id"], status["state"], status["message"]),
                         ("00112233", "done", "Die Sicherung ist zurückgespielt."))
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.leftovers(), [])
        for name in ("heizungen.conf.vorher", "data/data.json.vorher"):   # the app would take them if a file is missing
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "data/logs/holitherm.log").exists())
        self.assertFalse((self.root / install.MATTER_DATA.lstrip("/") / "nodes").exists())
        self.assertEqual((self.pi.enabled, self.pi.running), ({APP, ZIGBEE, MATTER},) * 2)
        kept = install.backups(self.root)[0]                             # what was there until now
        self.assertEqual(kept["kind"], "restore")
        self.assertEqual({name: data for name, data in self.content(kept["path"]).items() if name != install.BACKUP_ABOUT},
                         changed)
        self.assertEqual([b["kind"] for b in json.loads((self.data / install.BACKUP_STATUS).read_text())["backups"]],
                         ["restore", "hand"])

    def test_who_may_read_the_files(self):
        self.make()
        self.write("/etc", {"machine-id": ELSEWHERE})                    # so that every file comes from the backup
        (self.data / "remote-settings.json").unlink()
        given = {}
        with mock.patch.object(self.pi, "fchown", lambda fd, user=None: given.__setitem__(os.fstat(fd).st_ino, user)):
            self.restore(self.open()["id"])
        for part, user in (("app", None), ("zigbee", install.ZIGBEE_USER), ("matter", install.MATTER_USER)):
            top = self.root / install.BACKUP_PLACES[part].lstrip("/")
            for name in (x for x in self.everything() if x.startswith(f"{part}/")):
                path = top / name.partition("/")[2]
                self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600", name)
                for thing in (path, path.parent):
                    self.assertIn(thing.stat().st_ino, given, name)
                    self.assertEqual(given[thing.stat().st_ino], user, name)
            self.assertEqual(oct(top.stat().st_mode & 0o777), "0o750" if part == "app" else "0o700")

    def test_nothing_runs_meanwhile(self):
        self.make()
        opened, runs = self.open(), []
        real, make = os.replace, install.make_backup

        def replace(src, dst, **more):
            if f"/{install.RESTORE_STAGE}/" in str(src):
                runs.append(set(self.pi.running))
            return real(src, dst, **more)

        def way_back(*args):
            runs.append(set(self.pi.running))
            return make(*args)

        with mock.patch.object(os, "replace", replace), mock.patch.object(install, "make_backup", way_back):
            self.restore(opened["id"])
        self.assertGreater(len(runs), 10)
        self.assertEqual({frozenset(x) for x in runs}, {frozenset()})

    def test_a_service_that_was_switched_off_stays_off(self):
        self.pi.enabled = {APP, ZIGBEE}
        self.pi.running = {APP, ZIGBEE}
        self.make()
        self.restore(self.open()["id"])
        self.assertEqual((self.pi.enabled, self.pi.running), ({APP, ZIGBEE},) * 2)

    def test_what_the_backup_does_not_know(self):
        """Zigbee, Matter and a login that came only later stay as they are – and keep running."""
        for folder in (install.ZIGBEE_DATA, install.MATTER_DATA):
            shutil.move(self.root / folder.lstrip("/"), self.tmp / Path(folder).name)
        (self.root / "etc/default/holitherm").unlink()
        self.make()
        for folder in (install.ZIGBEE_DATA, install.MATTER_DATA):
            shutil.move(self.tmp / Path(folder).name, self.root / folder.lstrip("/"))
        self.write("/etc/default", {"holitherm": "HEIZAPP_PASSWORD=neu\n"})
        before = self.everything()
        opened = self.open()
        self.assertFalse(opened["login"])
        self.pi.commands.clear()
        self.restore(opened["id"])
        self.assertEqual(self.everything(), before)
        self.assertFalse([c for c in self.pi.commands if c[-1] in (ZIGBEE, MATTER)])

    def test_only_the_password_of_the_login(self):
        """Any other line could tell the app anything at its start. And one that is set here stays."""
        self.write("/etc/default", {"holitherm": "PYTHONPATH=/tmp/boese\nHEIZAPP_PASSWORD=damals\nHEIZAPP_PORT=1\n"})
        self.make()
        for now, then in (("HEIZAPP_PASSWORD=neu\nHEIZAPP_PORT=8080\n", None), ("HEIZAPP_PASSWORD=\n", None),
                          ("HEIZAPP_PORT=8080", "HEIZAPP_PORT=8080\nHEIZAPP_PASSWORD=damals\n"),
                          (None, "HEIZAPP_PASSWORD=damals\n")):
            path = self.root / "etc/default/holitherm"
            path.unlink() if now is None else path.write_text(now)
            opened = self.open(backup="0001")
            self.assertEqual(opened["login"], then is not None)          # what the page says of it
            self.restore(opened["id"])
            self.assertEqual(path.read_text(), then or now)

    def test_a_pin_that_is_set_here_stays(self):
        """Whoever puts a backup back knows this one – and without one everyone could get into the setup."""
        old, new = ({"salt": x * 32, "iterations": 5, "hash": x * 64} for x in "ab")
        path = self.data / "data/data.json"
        for then, now, wanted in (({"pin": old, "x": 1}, {"pin": new}, {"pin": new, "x": 1}), ({"pin": old}, {}, {"pin": old}),
                                  ({"pin": old}, None, {"pin": old}), (None, {"pin": new}, {"pin": new}),
                                  ("kaputt", {"pin": new}, {"pin": new}),
                                  ({}, {}, {}), ({"pin": old}, "kaputt", {"pin": old})):
            settings = {"rooms": {"r1": {"name": "Käse"}}, **({"settings": then} if then is not None else {})}
            path.write_text(json.dumps(settings))
            self.make()
            path.write_text("{" if now == "kaputt" else json.dumps({"settings": now} if now is not None else {}))
            opened = self.open()
            self.assertEqual(opened["pin"], wanted == {"pin": old}, (then, now))
            self.restore(opened["id"])
            found = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((found["rooms"], found.get("settings")),
                             (settings["rooms"], wanted if then is not None or wanted else None), (then, now))

    def test_a_new_memory_card(self):
        """Nothing of it is here: no folders, no users, no programs."""
        self.write(install.THREAD_DIR,
                   {"stick.json": json.dumps({"port": "usb-x", "at": None, "firmware": "2.4.4.0"}, indent=1) + "\n"})
        self.make()
        before = self.everything()
        kept = self.newest().read_bytes()
        shutil.rmtree(self.root)
        self.data.mkdir(parents=True)
        self.base.mkdir(parents=True)
        (self.base / "0001-20261226-120000-hand.tar.gz").write_bytes(kept)
        self.pi = Systemd()
        self.pi.enabled = self.pi.running = {APP}
        status = self.restore(self.open()["id"])
        self.assertEqual(status["state"], "done", status)
        found = self.everything()
        self.assertEqual({x: found.get(x) for x in before if not x.startswith("thread/network")},
                         {x: before[x] if x != "app/remote-settings.json" else b'{"mode": "request", "until": null}'
                          for x in before if not x.startswith("thread/network")})
        users = [c[-1] for c in self.pi.commands if c[0] == "useradd"]
        self.assertEqual(sorted(users), sorted([install.ZIGBEE_USER, install.MATTER_USER]))
        self.assertEqual(self.pi.running, {APP})

    def test_the_note_for_the_app(self):
        with mock.patch.object(install, "zigbee_network",
                               return_value={"configured": True, "port": "usb-x", "channel": 25, "devices": 3}), \
                mock.patch.object(install, "router_unit_port", return_value="usb-y"), \
                mock.patch.object(install, "matter_set_up", return_value=True):
            made = self.make()["backups"][0]
        self.restore(self.open()["id"])
        note = json.loads((self.data / install.RESTORE_NOTE).read_text())
        self.assertEqual((note["created"], note["kind"], note["same"]), (made["at"], "auto", True))
        self.assertEqual(note["wanted"],
                         {"zigbee": {"channel": 25, "port": "usb-x"}, "router": True, "matter": True, "camera": False})
        for zigbee, wanted in (({"channel": 99, "port": "usb-x"}, None), ({"channel": True}, None), ("ja", None),
                               ({"channel": 25, "port": "../x y"}, {"channel": 25, "port": None})):
            self.tar(about={"format": 1, "zigbee": zigbee, "thread": 5, "matter": "ja", "created": "gestern"})
            self.restore(self.open(backup="0900")["id"])
            note = json.loads((self.data / install.RESTORE_NOTE).read_text())
            self.assertEqual((note["created"], note["wanted"]),
                             (None, {"zigbee": wanted, "router": False, "matter": False, "camera": False}))

    # -- recordings
    def grow(self) -> None:
        for name in ("data/history/2026-12.csv", "data/energy/2026-12.csv", "data/geraete/durchgaenge-2026.csv"):
            with open(self.data / name, "a") as fh:
                fh.write("seither\n")
        self.write(install.DATA_DIR, {"data/history/2027-01.csv": "t,id\n", "data/energy/zaehler.json": '{"seither": 1}'})

    def test_what_was_recorded_since_stays(self):
        self.make()
        self.grow()
        now = self.everything()
        self.write(install.DATA_DIR, {"data/data.json": '{"rooms": {}}'})
        self.restore(self.open()["id"])
        self.assertEqual(self.everything(), now)

    def test_recordings_that_are_others_get_replaced(self):
        """… with everything beside them: one that begins differently is no continuation. The others stay."""
        self.make()
        then = self.everything()
        self.grow()
        now = self.everything()
        (self.data / "data/energy/2026-12.csv").write_text("neu angefangen\n")
        self.restore(self.open()["id"])
        for name, data in self.everything().items():
            if "/history/" in name or "/geraete/" in name:
                self.assertEqual(data, now[name], name)
            else:
                self.assertEqual(data, then[name], name)
        self.assertEqual(self.everything().keys(), {*then, "app/data/history/2027-01.csv"})

    def test_recordings_that_are_gone_come_back(self):
        (self.data / "data/energy/2026-12.csv").unlink()                 # nothing but the meters' readings is left there
        self.make()
        then = self.everything()
        self.assertEqual([x for x in then if "/energy/" in x], ["app/data/energy/zaehler.json"])
        for folder in ("history", "energy"):
            shutil.rmtree(self.data / "data" / folder)
        self.restore(self.open()["id"])
        self.assertEqual(self.everything(), then)

    def test_recordings_of_another_pi_go(self):
        self.make()
        then = self.everything()
        self.grow()
        self.write("/etc", {"machine-id": ELSEWHERE})
        self.restore(self.open()["id"])
        self.assertEqual(self.everything(), then)

    # -- the Fernhilfe
    def test_who_may_look_in_is_said_at_this_pi(self):
        self.make()
        self.write(install.DATA_DIR, {"remote-settings.json": '{"mode": "off"}'})
        self.restore(self.open()["id"])
        self.assertEqual((self.data / "remote-settings.json").read_text(), '{"mode": "off"}')

    def test_an_approval_of_then_has_ended(self):
        for text, mode in (('{"mode": "always", "until": 99999999999}', "always"), ("kaputt", "ask"), ("[]", "ask")):
            self.write(install.DATA_DIR, {"remote-settings.json": text})
            self.make()
            (self.data / "remote-settings.json").unlink()
            self.restore(self.open()["id"])
            self.assertEqual(json.loads((self.data / "remote-settings.json").read_text()), {"mode": mode, "until": None})


class ThreadTest(Base):
    """The Thread network has no way back: its turn comes last."""

    def setUp(self):
        super().setUp()
        self.kept = {"port": "usb-Thread-if00", "firmware": "2.4.4.0", "at": None}
        for name, put in (("router_noted", lambda data: {"dataset": json.loads(data)["dataset"]} if data else None),
                          ("router_remove", mock.Mock()), ("router_unit_port", mock.Mock(return_value="usb-Thread-if00"))):
            patcher = mock.patch.object(install, name, put)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.write(install.THREAD_DIR, {"stick.json": json.dumps(self.kept), "network.json": '{"dataset": "damals"}'})
        self.write(install.ROUTER_DATA, {"0_1.data": "Zähler"})
        self.thread, self.settings = self.root / install.THREAD_DIR.lstrip("/"), self.root / install.ROUTER_DATA.lstrip("/")
        self.make()

    def test_the_same_network(self):
        self.restore(self.open()["id"])
        self.router_remove.assert_not_called()
        self.assertTrue((self.settings / "0_1.data").exists())         # its frame counters must never go back

    def test_another_network(self):
        self.write(install.THREAD_DIR, {"network.json": '{"dataset": "seither"}'})
        opened = self.open()
        self.restore(opened["id"])
        self.router_remove.assert_called_once()
        self.assertFalse(self.settings.exists())
        self.assertEqual(json.loads((self.thread / "network.json").read_text())["dataset"], "damals")

    def test_no_network_yet(self):
        shutil.rmtree(self.thread)
        shutil.rmtree(self.settings)
        self.router_unit_port.return_value = None
        self.restore(self.open()["id"])
        self.router_remove.assert_not_called()
        self.assertEqual(json.loads((self.thread / "network.json").read_text())["dataset"], "damals")
        self.assertEqual(json.loads((self.thread / "stick.json").read_text()), self.kept)
        self.assertEqual(oct((self.thread / "network.json").stat().st_mode & 0o777), "0o600")

    def test_the_stick_that_is_plugged_in_stays(self):
        ports = self.root / "dev/serial/by-id"
        ports.mkdir(parents=True)
        other = {**self.kept, "port": "usb-Anderer-if00"}
        self.write(install.THREAD_DIR, {"stick.json": json.dumps(other)})
        self.restore(self.open()["id"])
        self.assertEqual(json.loads((self.thread / "stick.json").read_text()), self.kept)   # the other one is not here
        self.write(install.THREAD_DIR, {"stick.json": json.dumps(other)})
        (ports / other["port"]).symlink_to("../../ttyACM1")
        self.restore(self.open(backup="0001")["id"])
        self.assertEqual(json.loads((self.thread / "stick.json").read_text()), other)

    def test_it_does_not_work_out(self):
        self.write(install.THREAD_DIR, {"network.json": '{"dataset": "seither"}'})
        self.write(install.DATA_DIR, {"data/data.json": "{}"})
        self.router_remove.side_effect = install.InstallError("geht nicht")
        self.assertEqual(self.restore(self.open()["id"])["state"], "done")   # the rest is back
        self.assertIn(b"Diele", self.everything()["app/data/data.json"])
        self.assertIn("geht nicht", " ".join(self.said))


class WayBackTest(Base):
    """Nothing stays half done."""

    def setUp(self):
        super().setUp()
        self.make("hand")
        self.change_everything()
        self.now = self.everything()
        self.opened = self.open()["id"]

    def check_all_as_before(self, status: dict, said: str) -> None:
        self.assertEqual(status["state"], "failed")
        self.assertRegex(status["message"], said)
        self.assertEqual(self.everything(), self.now)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual((self.pi.enabled, self.pi.running), ({APP, ZIGBEE, MATTER},) * 2)
        self.assertFalse((self.data / install.RESTORE_NOTE).exists())

    def test_the_app_does_not_start_with_it(self):
        self.up.side_effect = [None, "0.5.35"]
        self.check_all_as_before(self.restore(self.opened),
                                 r"^HoLiTherm startet mit dieser Sicherung nicht\. Der Stand von vorher ist wieder da\.$")
        self.assertEqual(self.up.call_count, 2)
        self.assertEqual([b["kind"] for b in install.backups(self.root)], ["restore", "hand"])

    def test_what_was_not_there_goes_again(self):
        """The backup brings a part this Pi does not have – and then the app does not start."""
        shutil.rmtree(self.root / install.MATTER_DATA.lstrip("/"))
        (self.root / "etc/default/holitherm").unlink()
        (self.data / install.REMOTE_SETTINGS).unlink()
        then, self.now = self.now, self.everything()
        self.assertGreater(len(then), len(self.now) + 3)
        self.up.side_effect = [None, "0.5.35"]
        self.check_all_as_before(self.restore(self.opened), "startet mit dieser Sicherung nicht")
        self.assertEqual([p.name for p in (self.root / install.MATTER_DATA.lstrip("/")).rglob("*")], [])

    def test_nor_with_the_state_from_before(self):
        self.up.return_value, self.up.side_effect = None, None
        status = self.restore(self.opened)
        self.assertIn("Auch mit dem Stand von vorher", status["message"])
        self.assertEqual((self.everything(), self.leftovers()), (self.now, []))
        self.assertEqual(self.pi.running, {APP, ZIGBEE, MATTER})

    def test_a_mistake_in_the_program(self):
        real, calls = install.put_back_login, []

        def login(*args):
            calls.append(args)
            if len(calls) == 1:
                raise KeyError("ein Fehler im Programm")
            return real(*args)

        with mock.patch.object(install, "put_back_login", login):
            status = self.restore(self.opened)
        self.check_all_as_before(status, r"^Das ging schief \(KeyError.*wieder da\.$")

    def test_a_disk_that_is_worn_out(self):
        real, left = os.replace, [9]

        def replace(src, dst, **more):
            if f"/{install.RESTORE_STAGE}/" in str(src):
                left[0] -= 1
                if not left[0]:
                    raise OSError(5, "Input/output error")
            return real(src, dst, **more)

        with mock.patch.object(os, "replace", replace):
            status = self.restore(self.opened)
        self.check_all_as_before(status, r"^Das ging schief \(Input/output error\)")

    def test_no_room_to_lay_it_ready(self):
        with mock.patch.object(install, "free_mb", return_value=install.BACKUP_FREE_MB - 1):
            status = self.restore(self.opened)
        self.check_all_as_before(status, "zu wenig Platz")
        self.assertFalse([c for c in self.pi.commands if c[:2] == ("systemctl", "stop")])       # nothing had to stop for it

    def test_no_room_for_the_way_back(self):
        """Then it must not begin."""
        with mock.patch.object(install, "make_backup",
                               side_effect=install.InstallError("Für eine Sicherung ist zu wenig Platz.")):
            status = self.restore(self.opened)
        self.check_all_as_before(status, "zu wenig Platz")

    def test_on_different_drives(self):
        real = Path.stat

        def look(path, **more):
            found = real(path, **more)
            return mock.Mock(st_dev=99, wraps=found,
                             st_mode=found.st_mode) if path.name == Path(install.ZIGBEE_DATA).name else found

        with mock.patch.object(Path, "stat", look):
            status = self.restore(self.opened)
        self.check_all_as_before(status, "verschiedenen Laufwerken")

    def test_what_is_no_order(self):
        for order in ("kein JSON", "[]", "{}", '{"id": "00112233", "action": "restore"}',
                      json.dumps({"id": "00112233", "action": "restore", "opened": "ffffffff"}),
                      json.dumps({"id": "00112233", "action": "remove", "opened": self.opened}),
                      json.dumps({"action": "restore", "opened": self.opened})):
            (self.data / install.RESTORE_REQUEST).write_text(order)
            self.pi.commands.clear()
            install.main(["--root", str(self.root), "--restore"], self.pi)
            self.assertEqual(self.status()["state"], "failed", order)
            self.assertEqual(self.everything(), self.now)
            self.assertFalse((self.data / install.RESTORE_REQUEST).exists())
            self.assertFalse([c for c in self.pi.commands if c[:2] == ("systemctl", "stop")])
            self.opened = self.open()["id"]

    def test_without_an_opened_backup(self):
        install.close_backup(self.root)
        self.check_all_as_before(self.restore(self.opened), "nicht mehr geöffnet")

    def test_no_order_nothing_happens(self):
        self.pi.commands.clear()
        install.main(["--root", str(self.root), "--restore"], self.pi)
        self.assertFalse((self.data / install.RESTORE_STATUS).exists())
        self.assertEqual(self.pi.commands, [])
        # what a power cut may leave: the unit must not start for ever
        (self.base / install.RESTORE_MARK).write_text("")
        install.main(["--root", str(self.root), "--restore"], self.pi)
        self.assertFalse((self.base / install.RESTORE_MARK).exists())

    def test_without_its_folder(self):
        (self.base / install.RESTORE_MARK).write_text("{}")
        shutil.rmtree(self.data)
        with self.assertRaises(install.InstallError):
            install.restore_from_app(install.parse_args(["--root", str(self.root), "--restore"]), self.pi)
        self.assertFalse((self.base / install.RESTORE_MARK).exists())

    def test_the_result_cannot_be_written(self):
        """A full disk: what counts is that it does not begin again."""
        real = install.write_status

        def write(folder, name, status, system):
            if status["state"] == "done":
                raise OSError(28, "No space left on device")
            real(folder, name, status, system)

        with mock.patch.object(install, "write_status", write), self.assertRaises(OSError):
            (self.data / install.RESTORE_REQUEST).write_text(json.dumps({"id": "00112233", "action": "restore",
                                                                         "opened": self.opened}))
            install.restore_from_app(install.parse_args(["--root", str(self.root), "--restore"]), self.pi)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual((self.pi.enabled, self.pi.running), ({APP, ZIGBEE, MATTER},) * 2)


    def test_damaged_settings_are_no_reason_not_to(self):
        """They may be the very reason for it."""
        for text in ("{", "[]", ""):
            (self.data / "data/data.json").write_text(text)
            status = self.restore(self.opened)
            self.assertEqual(status["state"], "done", status)
            self.assertIn(b"Diele", self.everything()["app/data/data.json"])
            self.opened = self.open(backup="0001")["id"]
        # such a state is no good one
        self.assertEqual(self.ask("open", backup=install.backups(self.root)[0]["id"])["state"], "failed")
        self.opened = self.open(backup="0001")["id"]
        (self.data / "data/data.json").write_text("{")
        self.now = self.everything()
        self.up.side_effect = [None, "0.5.35"]
        self.check_all_as_before(self.restore(self.opened), "startet mit dieser Sicherung nicht")

    def interrupted(self, tries: int, **more) -> None:
        """As a power cut leaves it: the mark, half of the files – and the services off."""
        (self.base / install.RESTORE_MARK).write_text(json.dumps({"id": "00112233", "tries": tries, **more}))
        self.pi.enabled = self.pi.running = {APP} if more else {APP, ZIGBEE, MATTER}

    def test_cut_off_again_and_again(self):
        """Three times it begins anew. Then the state from before comes back."""
        before = install.make_backup(self.pi, self.root, "restore")["id"]
        self.write(install.DATA_DIR, {"data/data.json": '{"halb": 1}', "data/kameras.json": "halb"})
        self.interrupted(install.RESTORE_TRIES, before=before, grown=[], services=[ZIGBEE, MATTER])
        self.check_all_as_before(self.restore(), "mehrmals unterbrochen. Der Stand von vorher ist wieder da")

    def test_not_even_the_way_back(self):
        self.interrupted(2 * install.RESTORE_TRIES, before="0077", grown=[], services=[ZIGBEE, MATTER])
        self.check_all_as_before(self.restore(), "immer wieder unterbrochen")

    def test_not_even_the_first_step(self):
        self.interrupted(install.RESTORE_TRIES)
        self.check_all_as_before(self.restore(), "immer wieder unterbrochen")
        self.assertFalse([c for c in self.pi.commands if c[:2] == ("systemctl", "stop")])

    def test_the_backup_from_before_is_gone(self):
        self.up.return_value, self.up.side_effect = None, None
        real = install.restore_way_back

        def gone(system, root, folder, mark):
            real(system, root, folder, {**mark, "before": "0077"})

        with mock.patch.object(install, "restore_way_back", gone):
            status = self.restore(self.opened)
        self.assertIn("Seine Sicherung fehlt", status["message"])
        self.assertEqual(self.leftovers(), [])


class PowerCutTest(Base):
    """The power goes at any moment – at the next start of the Pi, the path unit starts the same again."""

    def setUp(self):
        super().setUp()
        self.make("hand")
        self.then = self.everything()
        self.change_everything()
        (self.root / "etc/default/holitherm").unlink()
        self.write("/etc", {"machine-id": ELSEWHERE})
        self.now = self.everything()
        self.opened = self.open()["id"]
        self.fresh = self.tmp / "vorlage"
        shutil.copytree(self.root, self.fresh)

    def cut(self, at: int, status: str | None = None) -> bool:
        """Runs it in a child process that ends right before its at-th change. False: it came to its end before."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            child = os.fork()
        if not child:
            count = [0]

            def gone(real):
                def call(*args, **more):
                    count[0] += 1
                    if count[0] == at:
                        os._exit(9)
                    return real(*args, **more)
                return call

            try:
                for name in ("replace", "unlink", "rmdir", "mkdir", "link", "sync"):
                    setattr(os, name, gone(getattr(os, name)))
                run = self.pi.run
                self.pi.run = gone(lambda *cmd, **more: (run(*cmd, **more), self.remember())[0])
                install.main(["--root", str(self.root), "--restore"], self.pi)
                os._exit(0)
            finally:
                os._exit(1)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 9))
        return code == 9

    def remember(self) -> None:
        """What systemd keeps over a power cut."""
        (self.tmp / "enabled").write_text(json.dumps(sorted(self.pi.enabled)))

    def next_start(self) -> None:
        """The Pi starts: what is enabled runs. One of the two path units' conditions must hold, else nobody goes on."""
        self.pi = Systemd()
        with open(self.tmp / "enabled") as fh:
            self.pi.enabled = set(json.load(fh))
        self.pi.running = set(self.pi.enabled)

    def again(self) -> None:
        shutil.rmtree(self.root)
        shutil.copytree(self.fresh, self.root)
        (self.data / install.RESTORE_REQUEST).write_text(json.dumps({"id": "00112233", "action": "restore",
                                                                     "opened": self.opened}))
        self.pi = Systemd()
        self.remember()

    def waits(self) -> bool:
        """PathExists of holitherm-einspielen.path."""
        return (self.data / install.RESTORE_REQUEST).exists() or (self.base / install.RESTORE_MARK).exists()

    def every_cut(self, start: int, step: int) -> tuple[int, int]:
        """(how many cuts, how many of them were gone on with)"""
        at, on = start, 0
        while True:
            self.again()
            if not self.cut(at):
                break
            self.next_start()
            goes_on = self.waits()
            if self.everything() not in (self.then, self.now):
                self.assertEqual(self.pi.running, {APP}, at)            # none of them starts with half of its files
            if goes_on:
                on += 1
                status = self.restore()
                self.assertEqual(status["state"], "done", at)
                self.assertEqual(self.everything(), self.then, at)
            else:   # before it began, or after its end
                self.assertIn(self.everything(), (self.then, self.now), at)
                if (self.data / install.RESTORE_STATUS).exists():       # nobody would ever say how it ended
                    self.assertEqual(self.status()["state"], "done", at)
            self.assertEqual((self.pi.enabled, self.pi.running), ({APP, ZIGBEE, MATTER},) * 2, at)
            if goes_on:
                self.assertEqual(self.leftovers(), [], at)
            else:   # the next backup clears that up
                self.assertEqual([x for x in self.leftovers() if not re.fullmatch(r"geoeffnet\..*|\..*\.tmp", x)], [], at)
            self.assertLessEqual(sum(b["kind"] == "restore" for b in install.backups(self.root)), 2, at)
            at += step
        return (at - start) // step, on

    def cuts(self, step: int):
        """After every step-th change, the next start of the Pi."""
        at, last = step, False
        while not last:
            self.again()
            last = not self.cut(at)
            self.next_start()
            if not last and self.waits():
                yield at
            at += step

    def test_the_way_back_after_that(self):
        """The app does not start with this backup: then all is as before the power cut, not as that left it."""
        done = 0
        for at in self.cuts(5):
            self.up.side_effect = [None, "0.5.35"]
            self.assertEqual(self.restore()["state"], "failed", at)
            self.assertEqual(self.everything(), self.now, at)
            self.up.side_effect = None
            done += 1
        self.assertGreater(done, 10)

    def test_on_the_same_pi(self):
        """Which recordings stay is decided only once: after half of it, it would look different."""
        self.write("/etc", {"machine-id": HERE})
        self.write(install.DATA_DIR, {"data/energy/2026-12.csv": "neu angefangen\n"})
        shutil.rmtree(self.fresh)
        shutil.copytree(self.root, self.fresh)
        self.again()
        self.restore()
        ends, done = self.everything(), 0
        for at in self.cuts(4):
            self.assertEqual(self.restore()["state"], "done", at)
            self.assertEqual(self.everything(), ends, at)
            done += 1
        self.assertGreater(done, 10)

    def test_first_third(self):
        cuts, on = self.every_cut(1, 3)
        self.assertGreater(on, 20)
        self.assertGreater(cuts, on)

    def test_second_third(self):
        self.assertGreater(self.every_cut(2, 3)[1], 20)

    def test_last_third(self):
        self.assertGreater(self.every_cut(3, 3)[1], 20)


class InstallerTest(InstallBase):
    def test_what_a_fresh_install_sets_up(self):
        system, _ = self.run_install()
        unit, path = self.path(install.RESTORE_UNIT).read_text(), self.path(install.RESTORE_PATH).read_text()
        self.assertIn("/opt/holitherm/current/install.py --restore\n", unit)
        self.assertIn("TimeoutStartSec=20min\n", unit)
        self.assertNotIn("PrivateNetwork", unit)                          # it asks the app whether it is there again
        for name in ("/var/lib/holitherm/restore-request.json", "/var/lib/holitherm-sicherung/einspielen.json"):
            self.assertIn(f"PathExists={name}\n", path)                   # the app's order – and what a power cut left behind
        self.assertNotIn("{", unit + path)
        self.assertIn("systemctl enable --now holitherm-einspielen.path", [" ".join(c) for c in system.commands])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(install.main(["--root", str(self.root), "--uninstall"], install.DryRun()), 0)
        self.assertFalse(self.path(install.RESTORE_UNIT).exists() or self.path(install.RESTORE_PATH).exists())

    def test_settings_from_elsewhere_open_nothing(self):
        """configuration.yaml may come with a backup: Zigbee2MQTT's own page stays shut, and it loads no programs from there."""
        for line in ("ZIGBEE2MQTT_CONFIG_FRONTEND_ENABLED=false", "ZIGBEE2MQTT_CONFIG_ADVANCED_ENABLE_EXTERNAL_JS=false"):
            self.assertIn(f"Environment={line}\n", install.ZIGBEE2MQTT_UNIT_TEMPLATE)


# ---------------------------------------------------------------------- the app's side
class AppBase(Base):
    def setUp(self):
        super().setUp()
        for module in (backup, restore):
            for name in ("info", "warning", "exception"):
                patcher = mock.patch.object(module.log, name)
                patcher.start()
                self.addCleanup(patcher.stop)
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.store = self.service.store
        self.backups = Backups(self.service, self.data, "a1b2c3d4", poll=0.005)
        self.zigbee, self.updater = Programs(), mock.Mock(status=lambda: None)
        self.app = self.app_again()

    def app_again(self) -> Restore:
        """As after a start of the app."""
        app = Restore(self.backups, self.zigbee, self.updater, poll=0.005)
        app.poll = 0.005
        return app

    def start_root(self) -> None:
        """Both root services: the real install.py --backup and --restore, whenever the app places an order."""
        stop, both = threading.Event(), [
            (install.BACKUP_REQUEST, install.backup_from_app, install.parse_args(["--root", str(self.root), "--backup"])),
            (install.RESTORE_REQUEST, install.restore_from_app, install.parse_args(["--root", str(self.root), "--restore"]))]

        def service():
            while not stop.wait(0.005):
                for request, run, args in both:
                    if (self.data / request).exists():
                        run(args, self.pi)

        thread = threading.Thread(target=service, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(stop.set)

    def until(self, done, seconds: float = 5) -> None:
        end = time.monotonic() + seconds
        while not done():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.005)

    def over(self) -> bool:
        return (self.app.root.last() or {}).get("state") in ("done", "failed")

    def notice(self) -> str | None:
        return next((n["text"] for n in self.service.state()["notices"] if n["id"] == "zurueck"), None)

    def upload(self, data: bytes, kind: str = "application/octet-stream", size: int | None = None) -> dict:
        return self.app.take(Upload(io.BytesIO(data), len(data) if size is None else size, kind))

    def locked(self) -> bytes:
        """„Sicherung speichern“, as it lies on the phone afterwards."""
        self.set_password()
        self.ask("save")
        try:
            return (self.data / install.BACKUP_OUT).read_bytes()
        finally:
            (self.data / install.BACKUP_OUT).unlink()


class Programs:
    """heizapp.zigbee.Zigbee, as far as it goes here: what is set up on the Pi, and jobs that take a few looks."""

    supported = True

    def __init__(self):
        self.info = {"complete": True, "service": {"present": True}, "thread": {"router": {"present": True}},
                     "matter": {"present": True}, "camera": {"present": True}, "ports": []}
        self.job, self.busy, self.orders, self.refuse, self.idle, self.left = None, None, [], {}, set(), 0

    def view(self) -> dict:
        if self.job and self.job["state"] == "running":
            self.left -= 1
            if self.left < 1:
                name = self.job["action"]
                self.job = {**self.job, "state": "failed" if name in self.refuse else "done",
                            "message": self.refuse.get(name, "fertig")}
                if name not in self.refuse and name not in self.idle:
                    self.has(name)
        return {"programs": self.info, "job": self.job, "busy": self.busy}

    def has(self, name: str) -> None:
        thing = {"present": True}
        self.info = {**self.info,
                     **{"install": {"complete": True}, "setup": {"service": thing}, "router": {"thread": {"router": thing}}}.get(
            name, {name: thing})}

    def lacks_everything(self) -> None:
        self.info = {"complete": False, "service": {"present": False}, "thread": {"router": {"present": False}},
                     "matter": {"present": False},
                     "camera": None, "ports": [{"id": "usb-Zigbee"}]}

    def refresh(self) -> None:
        self.orders.append("refresh")

    def begin(self, name: str) -> dict:
        if self.busy:
            raise ActionError("Gerade ist etwas anderes dran.", 409)
        self.orders.append(name)
        self.job, self.left = {"id": f"{len(self.orders):016x}", "action": name, "state": "running", "message": None, "step": 1,
                               "steps": 4,
                               "progress": 10}, 3
        return {"zigbee": self.view()}

    def install(self) -> dict:
        return self.begin("install")

    def setup(self, channel: int, port: str | None = None) -> dict:
        self.orders.append(("setup", channel, port))
        if "setup" in self.refuse:
            raise ActionError(self.refuse["setup"], 502)
        self.has("setup")
        return {"zigbee": self.view()}

    def set_up_router(self) -> dict:
        return self.begin("router")

    def set_up_matter(self) -> dict:
        return self.begin("matter")

    def set_up_camera(self) -> dict:
        return self.begin("camera")


class AppTest(AppBase):
    """heizapp.restore: file, password, order – with the real root part behind it."""

    def test_the_same_names_on_both_sides(self):
        self.assertEqual((restore.REQUEST, restore.STATUS, restore.FILE, restore.NOTE),
                         (install.RESTORE_REQUEST, install.RESTORE_STATUS, install.RESTORE_FILE, install.RESTORE_NOTE))
        self.assertTrue(restore.MAGIC.fullmatch(f"{install.BACKUP_MAGIC}\n".encode()))

    def test_one_of_the_pi(self):
        self.start_root()
        made = self.backups.make()["backup"]["backups"][0]
        then = self.everything()
        self.change_everything()
        opened = self.app.open({"backup": made["id"]})["opened"]
        self.assertEqual((opened["created"], opened["kind"], opened["same"], opened["rooms"]), (made["at"], "hand", True, 1))
        answer = self.app.put_back({"opened": opened["id"]})["restore"]
        self.assertTrue(answer["running"] or answer["id"])
        self.until(self.over)
        self.app.look()
        self.assertEqual(self.everything()["app/data/data.json"], then["app/data/data.json"])
        self.assertFalse((self.data / restore.NOTE).exists())
        self.assertRegex(self.notice(), r"^Die Sicherung vom \d\d\.\d\d\., \d\d:\d\d Uhr, ist zurückgespielt\.")
        self.service.notice_ok("zurueck")
        self.assertIsNone(self.notice())
        self.app.look()
        self.assertIsNone(self.notice())                               # it does not come back

    def test_from_the_phone(self):
        data = self.locked()
        shutil.rmtree(self.base)
        self.start_root()
        seen = self.upload(data)
        self.assertEqual(oct((self.data / restore.FILE).stat().st_mode & 0o777), "0o600")
        self.assertRegex(seen["created"], r"^20\d\d-")
        for wrong, said in ((None, "Passwort eingeben"), ("  ", "Passwort eingeben"), ("falsch geraten", "Passwort passt nicht")):
            with self.assertRaisesRegex(ActionError, said):
                self.app.open({"file": seen["file"], "password": wrong})
        with self.assertRaisesRegex(ActionError, "nicht mehr da"):
            self.app.open({"file": "0" * 16, "password": PASSWORD})
        opened = self.app.open({"file": seen["file"], "password": f" {PASSWORD} "})["opened"]
        self.assertEqual(opened["rooms"], 1)
        self.assertFalse((self.data / restore.FILE).exists())           # opened, it is not needed any more
        with self.assertRaisesRegex(ActionError, "nicht mehr da"):
            self.app.open({"file": seen["file"], "password": PASSWORD})
        self.app.put_back({"opened": opened["id"]})
        self.until(self.over)
        self.assertEqual(self.app.root.last()["state"], "done")
        said = str(restore.log.info.mock_calls + restore.log.warning.mock_calls + backup.log.info.mock_calls)
        self.assertNotIn(PASSWORD, said + json.dumps(self.app.view()) + json.dumps(self.store.data))

    def test_what_is_no_such_file(self):
        data = self.locked()
        first, second, rest = data.split(b"\n", 2)
        head = json.loads(second)
        for wrong, said in ((b"%PDF-1.7", "keine Sicherung"), (b"\n" * 99, "keine Sicherung"), (b"x" * 99999, "keine Sicherung"),
                            (data.replace(b"Sicherung 1", b"Sicherung 2", 1), "neueren Version"),
                            (first + b"\n", "beschädigt"), (first + b"\n{}\n", "beschädigt"), (first + b"\n[]\n", "beschädigt"),
                            (first + b"\n" + b"x" * 9999, "beschädigt"),
                            *((b"\n".join((first, json.dumps({**head, "kdf": {**head["kdf"], **kdf}}).encode(), rest)),
                               "beschädigt")
                              for kdf in ({"n": 1 << 30}, {"n": 1000}, {"n": 1}, {"n": 65536.0}, {"r": 99}, {"r": True}, {"p": 0},
                                          {"p": 5}, {"p": True}, {"name": "md5"}, {"salt": "x"}, {"salt": None}))):
            with self.assertRaisesRegex(ActionError, said, msg=wrong[:60]) as caught:
                self.upload(wrong)
            self.assertEqual(caught.exception.status, 400)
        for kind, size in (("text/plain", None), ("multipart/form-data; boundary=x", None), ("", None),
                           ("application/octet-stream", 0),
                           ("application/octet-stream", -5)):
            with self.assertRaises(ActionError):
                self.upload(data, kind, size)
        with self.assertRaisesRegex(ActionError, "nicht vollständig"):   # the phone went out of reach
            self.upload(data, size=len(data) + 1)
        with mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(free=restore.FREE)), \
                self.assertRaisesRegex(ActionError, "zu wenig Platz") as caught:
            self.upload(data)
        self.assertEqual(caught.exception.status, 507)
        self.assertEqual([p.name for p in self.data.iterdir() if restore.FILE in p.name], [])

    def test_a_file_nobody_opened(self):
        data = self.locked()
        seen = self.upload(data)
        self.app.look()
        self.assertTrue((self.data / restore.FILE).exists())
        with mock.patch.object(restore, "KEEP", -1):
            self.app.look()
        self.assertFalse((self.data / restore.FILE).exists())
        with self.assertRaisesRegex(ActionError, "nicht mehr da"):
            self.app.open({"file": seen["file"], "password": PASSWORD})
        self.upload(data)
        with self.assertRaisesRegex(ActionError, "keine Sicherung"):     # another one takes its place, whatever that is
            self.upload(b"%PDF-1.7")
        self.assertFalse((self.data / restore.FILE).exists())
        self.upload(data)
        app = self.app_again()                                          # one of the run before
        app.start()
        app.stop()
        self.assertFalse((self.data / restore.FILE).exists())

    def test_what_is_no_request(self):
        self.app.root.pickup = self.backups.root.pickup = 0.05
        for body in ({}, {"backup": 1}, {"backup": "../x"}, {"backup": None}, {"file": "x", "password": "y"}, {"file": None}):
            with self.assertRaises(ActionError) as caught:
                self.app.open(body)
            self.assertIn(caught.exception.status, (400, 404), body)    # refused here: no order is placed
        for body in ({}, {"opened": None}, {"opened": "../../x"}, {"opened": "xyz"}):
            with self.assertRaises(ActionError) as caught:
                self.app.put_back(body)
            self.assertEqual(caught.exception.status, 400, body)

    def test_the_page_hears_that_it_has_begun(self):
        """The app is stopped in the middle: the answer cannot wait for the end."""
        def begins():
            self.until((self.data / restore.REQUEST).exists)
            order = json.loads((self.data / restore.REQUEST).read_text())
            (self.data / restore.REQUEST).unlink()
            self.put_status("running", order["id"])

        self.app.root.answer = 3
        threading.Thread(target=begins, daemon=True).start()
        answer = self.app.put_back({"opened": "0" * 16})["restore"]
        self.assertEqual((answer["running"], answer["failed"]), (True, None))

    def test_what_the_root_service_says_is_checked(self):
        """It speaks of what stands in the backup – and that may come from anywhere."""
        def opened(value):
            return mock.patch.object(self.backups, "order", return_value={"state": "done", "opened": value})

        for wrong in (None, [], {}, {"id": 5}):
            with opened(wrong), self.assertRaisesRegex(ActionError, "ließ sich nicht öffnen"):
                self.app.open({"backup": "0001"})
        with opened({"id": "x", "created": "gestern", "version": "1.2<b>", "kind": 5, "same": "ja", "pin": 1, "rooms": "3",
                     "size": True, "devices": 2, "mehr": "x"}):
            self.assertEqual(self.app.open({"backup": "0001"})["opened"],
                             {"id": "x", "created": None, "version": None, "kind": None, "same": False, "pin": False,
                              "login": False, "rooms": None, "plans": None, "cameras": None, "devices": 2, "size": None})

    def test_not_while_something_else_is_under_way(self):
        go = lambda: self.app.put_back({"opened": "0" * 16})   # noqa: E731
        self.updater.status = lambda: {"state": "running"}
        with self.assertRaisesRegex(ActionError, "Update") as caught:
            go()
        self.assertEqual(caught.exception.status, 409)
        self.updater.status = lambda: {"state": "done"}
        self.zigbee.busy = "install"
        with self.assertRaisesRegex(ActionError, "werden gerade installiert"):
            go()
        self.zigbee.busy = "status"                                      # over in a moment
        self.start_root()
        with self.assertRaisesRegex(ActionError, "nicht mehr geöffnet"):
            go()
        (self.data / restore.STATUS).write_text(json.dumps({"id": "1" * 16, "state": "running",
                                                            "started": "2026-12-26T09:00:00+01:00"}))
        with self.assertRaisesRegex(ActionError, "wird schon eine"):
            go()

    def test_nobody_answers(self):
        self.app.root.pickup = 0.05
        with self.assertRaisesRegex(ActionError, "Der Dienst für das Zurückspielen reagiert nicht"):
            self.app.put_back({"opened": "0" * 16})
        self.assertFalse((self.data / restore.REQUEST).exists())

    def test_without_the_installer(self):
        alone = Restore(Backups(self.service), self.zigbee, self.updater)
        self.zigbee.lacks_everything()
        with self.store.edit() as d:   # the folder data/ was copied from a Pi
            d["restored"] = {"id": "1" * 16, "at": 1.0, "failed": None, "created": None, "done": False, "steps": ["camera"],
                             "wanted": {"camera": True}, "trouble": {}, "left": []}
        alone.start()
        self.assertEqual(alone.view(), {"supported": False, "id": None, "running": False, "failed": None, "steps": []})
        for call in (lambda: alone.take(Upload(io.BytesIO(b"x"), 1, "application/octet-stream")),
                     lambda: alone.open({"backup": "0001"})):
            with self.assertRaises(ActionError):
                call()

    def test_the_protocol_says_how_it_went(self):
        lines = lambda: [x for x in Support(self.service, backups=self.backups, restore=self.app)._overview(   # noqa: E731
            datetime.now().astimezone(), None).splitlines() if x.startswith("Zurückgespielt:")]
        self.assertEqual(lines(), ["Zurückgespielt:       noch nie"])
        self.put_status("done")
        self.app.look()
        self.assertRegex(lines()[0], r"\d\d\.\d\d\. \d\d:\d\d, die Sicherung vom 26\.12\.2026, 03:10 Uhr$")
        self.put_status("failed", "2" * 16, message="Kein Platz.")
        self.app.look()
        self.assertRegex(lines()[0], r"NICHT GEKLAPPT: Kein Platz\.$")

    def put_status(self, state: str, rid: str = "1" * 16, wanted: dict | None = None, **more) -> None:
        """What the root service leaves behind."""
        (self.data / restore.NOTE).write_text(json.dumps({"created": "2026-12-26T03:10:00+01:00", "kind": "auto",
                                                          "version": "0.5.35",
                                                          "same": True, "at": "2026-12-26T09:00:00+01:00",
                                                          "wanted": wanted or {}}))
        (self.data / restore.STATUS).write_text(json.dumps({"id": rid, "state": state, "started": "2026-12-26T09:00:00+01:00",
                                                            **more}))


class ProgramsTest(AppBase):
    """Afterwards: the programs a new memory card lacks."""

    WANTED = {"zigbee": {"channel": 25, "port": "usb-Zigbee"}, "router": True, "matter": True, "camera": True}
    put_status = AppTest.put_status

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(restore, "WAIT", 0.005)
        patcher.start()
        self.addCleanup(patcher.stop)

    def all(self, looks: int = 12) -> None:
        for _ in range(looks):
            self.app.look()

    def states(self) -> dict:
        return {step["what"]: step["state"] for step in self.app.view()["steps"]}

    def test_nothing_is_missing(self):
        self.put_status("done", wanted=self.WANTED, message="Die Sicherung ist zurückgespielt.")
        self.assertIsNone(self.app.view()["failed"])
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh"])
        self.assertEqual(self.app.view(), {"supported": True, "id": "1" * 16, "running": False, "failed": None, "steps": []})
        self.assertEqual(self.notice(), "Die Sicherung vom 26.12., 03:10 Uhr, ist zurückgespielt.")

    def test_everything_is_missing(self):
        self.zigbee.lacks_everything()
        self.put_status("done", wanted=self.WANTED)
        seen, real = [], self.zigbee.view

        def view():
            if self.app._doing and not seen[-1:] == [self.app._doing]:
                seen.append(self.app._doing)
                if self.app._doing == "matter":
                    steps = self.app.view()["steps"]
                    self.assertEqual([x["state"] for x in steps], ["done", "done", "done", "running", "waiting"])
                    self.assertEqual({key: steps[3][key] for key in ("step", "steps", "progress")},
                                     {"step": 1, "steps": 4, "progress": 10})
                    self.assertIn("richtet jetzt noch die Programme ein", self.notice())
            return real()

        self.zigbee.view = view
        self.assertEqual(self.app.look(), 0.0)                          # on with the next one at once
        for call in (self.app.again, self.app.leave):
            with self.assertRaisesRegex(ActionError, "fehlt nichts mehr"):
                call()
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "install", ("setup", 25, "usb-Zigbee"), "router", "matter", "camera"])
        self.assertEqual(seen, ["install", "setup", "router", "matter", "camera"])
        self.assertTrue(self.store.data["restored"]["done"])
        self.assertEqual((self.app.view()["steps"], self.notice()),
                         ([], "Die Sicherung vom 26.12., 03:10 Uhr, ist zurückgespielt."))

    def test_only_what_belongs_to_the_backup(self):
        self.zigbee.lacks_everything()
        self.put_status("done", wanted={**self.WANTED, "zigbee": None, "matter": False})
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "router", "camera"])

    def test_another_stick(self):
        self.zigbee.lacks_everything()
        self.zigbee.has("install")
        self.zigbee.info["ports"] = [{"id": "usb-Neu"}]
        self.put_status("done", wanted={**self.WANTED, "router": False, "matter": False, "camera": False})
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", ("setup", 25, None)])   # the root service takes the only one there is

    def test_one_does_not_work_out(self):
        self.zigbee.lacks_everything()
        self.zigbee.refuse = {"install": "Kein Internet."}
        self.put_status("done", wanted=self.WANTED)
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "install", "router", "matter", "camera"])    # the others all the same
        self.assertEqual(self.states(), {"Zigbee-Programme": "failed", "Zigbee-Netz": "waiting", "Thread-Router": "done",
                                         "Matter-Programm": "done", "Kamera-Programm": "done"})
        self.assertEqual(self.app.view()["steps"][0]["why"], "Kein Internet.")
        self.assertIn("Ein Programm fehlt noch. Mehr dazu unter Einrichtung › System › Sicherung.", self.notice())
        self.zigbee.refuse = {"setup": "Bitte den Zigbee-Stick am Pi einstecken."}
        self.app.again()
        self.all()
        self.assertEqual(self.zigbee.orders[5:], ["install", ("setup", 25, "usb-Zigbee")])
        self.assertEqual(self.states()["Zigbee-Netz"], "failed")
        self.zigbee.refuse = {}
        self.app.again()
        self.all()
        self.assertTrue(self.store.data["restored"]["done"])
        for call in (self.app.again, self.app.leave):
            with self.assertRaisesRegex(ActionError, "fehlt nichts mehr"):
                call()

    def test_do_without(self):
        self.zigbee.lacks_everything()
        self.zigbee.refuse = {"install": "Kein Internet.", "matter": "Kein Platz."}
        self.put_status("done", wanted=self.WANTED)
        self.all()
        self.app.leave()
        orders = len(self.zigbee.orders)
        self.all()
        self.assertEqual(len(self.zigbee.orders), orders)
        self.assertEqual(self.store.data["restored"]["left"], ["install", "setup", "matter"])
        self.assertTrue(self.store.data["restored"]["done"])
        self.assertEqual(self.notice(), "Die Sicherung vom 26.12., 03:10 Uhr, ist zurückgespielt.")

    def test_someone_did_it_by_hand(self):
        self.zigbee.lacks_everything()
        self.zigbee.refuse = {"camera": "Kein Internet."}
        self.put_status("done", wanted={"camera": True})
        self.all()
        self.assertEqual(self.states(), {"Kamera-Programm": "failed"})
        self.zigbee.has("camera")
        self.all()
        self.assertEqual((self.states(), self.store.data["restored"]["done"]), ({}, True))

    def test_done_but_not_there(self):
        """It must not begin again and again."""
        self.zigbee.lacks_everything()
        self.zigbee.idle = {"camera"}
        self.put_status("done", wanted={"camera": True})
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "camera"])
        self.assertIn("immer noch", self.app.view()["steps"][0]["why"])

    def test_something_else_is_under_way(self):
        self.zigbee.lacks_everything()
        self.zigbee.busy = "status"
        self.put_status("done", wanted={"camera": True})
        threading.Timer(0.05, lambda: setattr(self.zigbee, "busy", None)).start()
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "camera"])
        self.assertTrue(self.store.data["restored"]["done"])

    def test_just_that_is_under_way(self):
        """Set up by hand, or begun before the app started anew: not a second time."""
        self.zigbee.lacks_everything()
        self.zigbee.busy = "camera"
        self.put_status("done", wanted={"camera": True})
        threading.Timer(0.05, lambda: (self.zigbee.has("camera"), setattr(self.zigbee, "busy", None))).start()
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh"])
        self.assertTrue(self.store.data["restored"]["done"])

    def test_another_job_begins_right_after_it(self):
        for there, trouble in ((True, {}), (False, {"camera": "Danach fehlte es immer noch."})):
            self.setUp()
            self.zigbee.lacks_everything()

            def begin(name):
                if there:
                    self.zigbee.has(name)
                self.zigbee.job = {"id": "f" * 16, "action": "matter", "state": "failed", "message": "Matter ging schief."}
                return {"zigbee": {"job": {"id": "0" * 16, "state": "running"}}}

            self.zigbee.begin = begin
            self.put_status("done", wanted={"camera": True})
            self.app.look()
            self.assertEqual(self.store.data["restored"]["trouble"], trouble)

    def test_the_app_is_stopped_meanwhile(self):
        self.zigbee.lacks_everything()
        self.put_status("done", wanted={"camera": True})
        work = threading.Thread(target=self.app.look)
        with mock.patch.object(self.app, "poll", 3600), mock.patch.object(Programs, "has"):
            work.start()
            self.until(lambda: "camera" in self.zigbee.orders)
            self.app.stop()
            work.join(5)
        self.assertFalse(work.is_alive())
        self.assertEqual(self.store.data["restored"]["trouble"], {})    # it goes on after the start
        self.assertFalse(self.store.data["restored"]["done"])

    def test_without_the_zigbee_part(self):
        self.zigbee.lacks_everything()
        self.zigbee.supported = False
        self.put_status("done", wanted=self.WANTED)
        self.all()
        self.assertEqual((self.zigbee.orders, self.store.data["restored"]["done"]), ([], True))

    def test_the_app_starts_anew_meanwhile(self):
        self.zigbee.lacks_everything()
        self.put_status("done", wanted=self.WANTED)
        for _ in range(3):
            self.app.look()
            self.app = self.app_again()
        self.assertEqual([x for x in self.zigbee.orders if x != "refresh"], ["install", ("setup", 25, "usb-Zigbee"), "router"])
        self.assertEqual(list(self.states().values()), ["done", "done", "done", "waiting", "waiting"])
        self.all()
        self.assertTrue(self.store.data["restored"]["done"])

    def test_the_pi_does_not_say_what_it_has(self):
        self.zigbee.lacks_everything()
        with mock.patch.object(self.zigbee, "refresh", side_effect=ActionError("keine Antwort", 504)):
            self.put_status("done", wanted={"camera": True})
            self.all()
        self.assertEqual(self.zigbee.orders, [])
        self.all()
        self.assertEqual(self.zigbee.orders, ["refresh", "camera"])

    def test_it_failed(self):
        self.put_status("failed", message="Kein Platz. Der Stand von vorher ist wieder da.")
        # also before the app has seen it
        self.assertEqual(self.app.view()["failed"], "Kein Platz. Der Stand von vorher ist wieder da.")
        self.all()
        self.assertEqual(self.zigbee.orders, [])
        self.assertEqual(self.notice(),
                         "Das Zurückspielen der Sicherung hat nicht geklappt. Kein Platz. Der Stand von vorher ist wieder da.")
        self.assertIn("Kein Platz", self.app.view()["failed"])
        self.service.notice_ok("zurueck")
        self.assertEqual((self.notice(), self.app.view()["failed"]), (None, None))
        with self.assertRaises(ActionError) as caught:
            self.store.data.pop("restored")
            self.service.notice_ok("zurueck")
        self.assertEqual(caught.exception.status, 404)

    def test_it_never_ends(self):
        self.put_status("running")
        self.assertTrue(self.app.view()["running"])
        self.assertEqual(self.app.look(), self.app.poll)
        self.assertNotIn("restored", self.store.data)
        self.app._runs = None
        with mock.patch.object(restore.time, "monotonic") as now:
            for passed, runs in ((0, True), (restore.PATIENCE - 1, True), (restore.PATIENCE + 1, False)):
                now.return_value = 5000.0 + passed
                self.assertEqual(self.app.view()["running"], runs, passed)
            self.assertIn("unterbrochen", self.app.view()["failed"])
            self.app.look()
            self.assertIn("unterbrochen", self.notice())
            self.put_status("running", "2" * 16)                        # another one has its own time
            self.assertTrue(self.app.view()["running"])

    def test_a_clock_that_jumps(self):
        """After a power cut a Pi may be days behind, until it asks the internet."""
        self.put_status("running")
        for started in ("2020-01-01T00:00:00+01:00", "2036-01-01T00:00:00+01:00", None, "gestern"):
            (self.data / restore.STATUS).write_text(json.dumps({"id": "1" * 16, "state": "running", "started": started}))
            self.assertTrue(self.app.view()["running"], started)

    def test_a_status_that_makes_no_sense(self):
        for text in ("", "[]", "{}", '{"id": 5, "state": "done"}', '{"id": "x", "state": "anders"}'):
            (self.data / restore.STATUS).write_text(text)
            self.assertEqual(self.app.view(), {"supported": True, "id": None, "running": False, "failed": None, "steps": []},
                             text)
            self.app.look()
        self.assertNotIn("restored", self.store.data)
        self.put_status("done")
        (self.data / restore.NOTE).write_text("[]")
        self.all()
        self.assertEqual(self.notice(), "Die Sicherung ist zurückgespielt.")

    def test_an_error_in_the_program_does_not_end_the_watch(self):
        looks = []

        def look():
            looks.append(1)
            if len(looks) > 2:
                self.app.stop()
            raise ValueError

        with mock.patch.object(self.app, "look", look), mock.patch.object(self.app._wake, "wait"):
            self.app._run()
        self.assertEqual(len(looks), 3)


class ApiTest(AppBase):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.service, "127.0.0.1", 0, backups=self.backups, restore=self.app)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method: str, path: str, body=None, kind: str = "application/json") -> tuple[int, dict]:
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=data,
                                         headers={"Content-Type": kind})
        try:
            with urllib.request.urlopen(request, timeout=20) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.loads(exc.read())

    def test_from_the_file_to_the_end(self):
        data = self.locked()
        then = self.everything()
        self.change_everything()
        (self.root / "etc/default/holitherm").unlink()
        self.write("/etc", {"machine-id": ELSEWHERE})
        self.start_root()
        status, seen = self.call("POST", "/api/backup/upload", data, "application/octet-stream")
        self.assertEqual(status, 200, seen)
        status, wrong = self.call("POST", "/api/backup/open", {"file": seen["file"], "password": "falsch geraten"})
        self.assertEqual((status, wrong["error"]), (502, "Das Passwort passt nicht zu dieser Sicherung."))
        status, answer = self.call("POST", "/api/backup/open", {"file": seen["file"], "password": PASSWORD})
        self.assertEqual((status, answer["opened"]["same"]), (200, False), answer)
        status, answer = self.call("POST", "/api/backup/restore", {"opened": answer["opened"]["id"]})
        self.assertEqual(status, 200, answer)
        self.until(self.over)
        self.app.look()
        self.assertEqual({k: v for k, v in self.everything().items() if k != "app/remote-settings.json"},
                         {k: v for k, v in then.items() if k != "app/remote-settings.json"})
        state = self.call("GET", "/api/state")[1]
        self.assertEqual((state["restore"]["running"], state["restore"]["id"]), (False, answer["restore"]["id"]))
        self.assertEqual([b["kind"] for b in state["backup"]["backups"]], ["restore", "hand"])

    def test_only_with_the_pin(self):
        self.assertEqual(self.call("PUT", "/api/setup/pin", {"pin": "4711"})[0], 200)
        for path in ("open", "restore", "again", "leave"):
            self.assertEqual(self.call("POST", f"/api/backup/{path}", {})[0], 403, path)
        big = b"HoLiTherm-Sicherung 1\n" + bytes(3 << 20)
        self.assertEqual(self.call("POST", "/api/backup/upload", big, "application/octet-stream")[0], 403)
        self.assertEqual([p.name for p in self.data.iterdir() if restore.FILE in p.name], [])

    def test_a_refusal_reaches_the_browser(self):
        """The whole body has to be taken in first – else the browser says only that the connection was lost."""
        big = bytes(9 << 20)
        for kind, said in (("application/octet-stream", "keine Sicherung"), ("text/plain", "Ungültige Anfrage")):
            status, answer = self.call("POST", "/api/backup/upload", big, kind)
            self.assertEqual(status, 400)
            self.assertIn(said, answer["error"])
        with mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(free=1)):
            status, answer = self.call("POST", "/api/backup/upload", big, "application/octet-stream")
        self.assertEqual((status, answer["error"]), (507, "Für diese Datei ist auf der Speicherkarte zu wenig Platz."))

    def test_not_without_an_end(self):
        """Of a body nobody wants, only so much is taken in."""
        with mock.patch.object(server, "DRAIN", 1000), socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"POST /api/backup/upload HTTP/1.1\r\nHost: x\r\nContent-Type: text/plain\r\n"
                         b"Content-Length: 9000000000\r\n\r\n" + bytes(1 << 16))
            self.assertIn(b" 400 ", sock.makefile("rb").readline())

    def test_a_length_that_is_none(self):
        for length in ("-1", "x", ""):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(f"POST /api/backup/upload HTTP/1.1\r\nHost: x\r\nContent-Type: application/octet-stream\r\n"
                             f"Content-Length: {length}\r\n\r\n".encode())
                self.assertIn(b" 400 ", sock.makefile("rb").readline(), length)

    def test_a_phone_that_goes_away(self):
        with mock.patch.object(server, "SAVE_PATIENCE", 0.1), \
                socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"POST /api/backup/upload HTTP/1.1\r\nHost: x\r\nContent-Type: application/octet-stream\r\n"
                         b"Content-Length: 5000\r\n\r\nHoLiTherm")
            answer = sock.makefile("rb").read()
        self.assertIn(b" 400 ", answer.splitlines()[0])
        self.assertIn("nicht vollständig", answer.decode())
        self.assertEqual([p.name for p in self.data.iterdir() if restore.FILE in p.name], [])
