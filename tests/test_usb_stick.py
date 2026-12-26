"""Tests for the copy of the backups on a USB stick (Einrichtung › System › Sicherung): which sticks there are, the copy itself,
what is on them, putting one back from there, and the app's part with its API.

The sticks are folders (fake_usb.py); lsblk's answers are made up. What is written there are real locked files.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from fake_usb import CARD, SYSTEM_DISK, UsbPi, stick  # noqa: E402
from heizapp import backup, service  # noqa: E402
from heizapp.backup import password_key  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
import test_restore  # noqa: E402
from test_backup import CAMERA, KDF, NETWORK, PASSWORD, TOKEN, Base  # noqa: E402

GONE, BROKEN = "Der USB-Stick steckt nicht am Pi.", install.USB_BROKEN
USED = "Dieser Datenträger wird schon für etwas anderes benutzt."


def clock(when: datetime):
    """The root part believes it is then."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when.astimezone(tz)
    return mock.patch.object(install, "datetime", Clock)


class UsbBase(Base):
    def setUp(self):
        super().setUp()
        self.pi = UsbPi()
        self.top = self.tmp / "stick"            # what is on the stick
        self.copies = self.top / "HoLiTherm"
        self.note = self.base / install.USB_NOTE
        self.write("/proc", {"cpuinfo": "Serial\t\t: 10000000a1b2c3d4\n"})   # this Pi

    def key(self, password: str = PASSWORD, salt: str = "ab" * 16) -> str:
        return password_key(password, {**KDF, "salt": salt})

    def choose(self, number: str | None = "1A2B-3C4D") -> dict:
        return self.ask("stick", stick=number)

    def chosen(self, **more) -> dict:
        """A stick is plugged in and set up; returns lsblk's word on its partition."""
        part = self.pi.plug(self.top, **more)
        self.set_password()
        status = self.choose()
        self.assertEqual(status["state"], "done", status)
        return part

    def names(self) -> list[str]:
        return sorted(p.name for p in self.copies.iterdir())

    def at(self, days: float, hour: int = 3) -> datetime:
        return datetime(2026, 12, 1, hour, 10, 4).astimezone() + timedelta(days=days)

    def make_at(self, when: datetime, kind: str = "auto") -> dict:
        with clock(when):
            return self.make(kind)

    def assertClean(self) -> None:
        """Nothing is mounted any more, and nobody left the place for it behind."""
        self.assertEqual(self.pi.mounted, {})
        self.assertFalse((self.base / install.USB_AT).exists())


class WhichTest(unittest.TestCase):
    """usb_sticks: what counts as a stick, and why one cannot be used."""

    def sticks(self, *disks) -> list[dict]:
        pi = UsbPi()
        pi.disks = list(disks)
        return install.usb_sticks(pi)

    def one(self, *disks) -> dict:
        found = self.sticks(*disks)
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_a_stick(self):
        self.assertEqual(self.one(stick(label="SICHERUNG")), {
            "id": "1A2B-3C4D", "name": "SanDisk Ultra", "label": "SICHERUNG", "size": 30751588352, "path": "/dev/sdb1",
            "kind": "vfat", "system": False, "reads": True, "why": None, "inside": ["1A2B-3C4D"]})
        for kind in ("exfat", "ext4"):
            self.assertIsNone(self.one(stick(kind=kind, number="66f1c2d3-0000-4a4a-9b9b-0123456789ab"))["why"])

    def test_without_partitions(self):
        whole = {**stick(), "children": [], "fstype": "exfat", "uuid": "5E1F-0A0B"}
        found = self.one(whole)
        self.assertEqual((found["id"], found["path"], found["why"]), ("5E1F-0A0B", "/dev/sdb", None))

    def test_the_disk_the_pi_runs_from_is_none(self):
        found = self.one(SYSTEM_DISK)                        # as a whole: not even its first partition, a FAT32 one
        self.assertEqual((found["id"], found["system"], found["reads"]), (None, True, False))
        self.assertEqual(found["why"], "Von diesem Datenträger startet der Pi selbst.")

    def test_neither_is_one_in_use(self):
        for place in ("/srv/daten", "[SWAP]"):
            found = self.one(stick(mountpoints=[None, place]))
            self.assertEqual((found["id"], found["reads"]), (None, False), place)
            self.assertIn("schon für etwas anderes benutzt", found["why"])
        whole = {**stick(), "children": [], "fstype": "ext4", "uuid": "66f1c2d3-0000", "mountpoints": ["/srv/daten"]}
        self.assertFalse(self.one(whole)["reads"])
        for place in ("/media/pi/SICHERUNG", "/run/media/pi/SICHERUNG"):   # there a desktop shows what is plugged in
            self.assertIsNone(self.one(stick(mountpoints=[place]))["why"], place)

    def test_what_is_no_stick_at_all(self):
        reader = {**CARD, "name": "sdc", "tran": "usb", "rm": True, "size": 0}          # a card reader without a card
        loop = {**CARD, "name": "loop0", "type": "loop", "tran": None}
        inside = {**CARD, "name": "nvme0n1", "tran": "nvme"}
        cd = {**CARD, "name": "sr0", "type": "rom", "tran": "usb", "rm": True, "fstype": "iso9660"}
        self.assertEqual(self.sticks(CARD, reader, loop, inside, cd), [])

    def test_why_not(self):
        for more, why in (({"kind": "ntfs", "number": "77AA00BB77AA00BB"}, r"Das Format dieses Sticks \(ntfs\).*FAT32 und exFAT"),
                          ({"kind": None, "number": None}, "nicht formatiert"),
                          ({"number": None}, "keine Kennung"),
                          ({"number": "../../etc"}, "keine Kennung")):
            found = self.one(stick(**more))
            self.assertRegex(found["why"], why)
            self.assertEqual((found["id"], found["reads"]), (None, False))

    def test_a_read_only_one_can_be_read(self):
        for disk in (stick(ro=True), {**stick(), "ro": True}):
            found = self.one(disk)
            self.assertEqual((found["id"], found["reads"]), ("1A2B-3C4D", True))
            self.assertEqual(found["why"], "Dieser Stick ist schreibgeschützt.")

    def test_more_than_one_partition(self):
        disk = stick(number="AAAA-1111", label="ERSTE")
        second = {**stick(number="BBBB-2222")["children"][0], "path": "/dev/sdb2"}
        efi = {**stick(number="CCCC-3333")["children"][0], "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"}
        disk["children"] += [efi, second]
        self.assertEqual([s["id"] for s in self.sticks(disk)], ["AAAA-1111", "BBBB-2222"])   # what a PC hides stays hidden
        disk["children"] = [efi]
        self.assertEqual(self.one(disk)["id"], "CCCC-3333")

    def test_names_from_a_device_are_tamed(self):
        found = self.one(stick(vendor="<img src=x>\n", model="A" * 60, label='"><b>'))
        self.assertEqual(found["name"], ("img src x " + "A" * 60)[:len("img src x ") + 40])
        self.assertEqual(found["label"], "b")
        self.assertEqual(self.one(stick(vendor=None, model="  "))["name"], "USB-Stick")

    def test_names_of_files(self):
        for name in ("a.holitherm", "HoLiTherm/a.holitherm", "Für Oma (2).holitherm"):
            self.assertTrue(install.USB_FILE.fullmatch(name), name)
        for name in ("a.txt", ".holitherm", ".a.holitherm", "HoLiTherm/.a.holitherm", "x/a.holitherm", "../a.holitherm",
                     "HoLiTherm/../a.holitherm", "a\n.holitherm", "a" * 181 + ".holitherm", "b\udce4r.holitherm"):   # no UTF-8
            self.assertIsNone(install.USB_FILE.fullmatch(name), name)

    def test_an_answer_nobody_understands(self):
        pi = UsbPi()
        with mock.patch.object(pi, "run", return_value="lsblk: unbekannt"), \
                self.assertRaisesRegex(install.InstallError, "lassen sich nicht auflisten"):
            install.usb_sticks(pi)


class MountTest(UsbBase):
    """For a moment only, and with as few rights as possible."""

    def test_the_real_commands(self):
        said = []

        def call(cmd, **more):
            said.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        at = self.tmp / "hier"
        with mock.patch("subprocess.run", side_effect=call), mock.patch("os.path.ismount", return_value=True):
            install.System().mount("/dev/sdb1", "vfat", at, "ro,nosuid")
            install.System().unmount(at)
        self.assertEqual([tuple(c) for c in said], [("mount", "-i", "-t", "vfat", "-o", "ro,nosuid", "/dev/sdb1", str(at)),
                                                    ("umount", "-i", str(at))])

    def test_mounted_only_if_it_is(self):
        done = subprocess.CompletedProcess((), 0, "", "")
        with mock.patch("subprocess.run", return_value=done), self.assertRaises(install.CommandError):
            install.System().mount("/dev/sdb1", "vfat", self.tmp, "ro")          # it says so – but nothing is there

    def test_reading_changes_nothing(self):
        self.pi.plug(self.top)
        with install.usb_mounted(self.pi, self.root, install.usb_find(self.pi, "1A2B-3C4D")) as top:
            self.assertEqual(os.listdir(top), [])
            self.assertEqual(oct((self.base / install.USB_AT).parent.stat().st_mode & 0o777), "0o700")
        self.assertEqual(self.pi.commands[-2:], [("mount", "/dev/sdb1", "vfat", "ro,nosuid,nodev,noexec,noatime,umask=077,utf8"),
                                                 ("umount",)])
        self.assertClean()

    def test_one_a_desktop_has_open_already(self):
        self.pi.plug(self.top, kind="ext4", number="66f1c2d3-0000-4a4a-9b9b-0123456789ab")
        self.pi.refuses["ro"] = "already mounted or mount point busy."
        found = install.usb_find(self.pi, "66f1c2d3-0000-4a4a-9b9b-0123456789ab")
        with install.usb_mounted(self.pi, self.root, found):
            pass
        self.assertEqual([c[3] for c in self.pi.commands if c[0] == "mount"],
                         ["ro,nosuid,nodev,noexec,noatime", "rw,nosuid,nodev,noexec,noatime"])
        self.assertClean()

    def test_one_that_cannot_be_opened(self):
        self.pi.plug(self.top)
        self.pi.refuses["/dev/sdb1"] = "can't read superblock on /dev/sdb1."
        with self.assertRaises(install.InstallError) as caught:
            with install.usb_mounted(self.pi, self.root, install.usb_find(self.pi, "1A2B-3C4D")):
                self.fail("it is not there")
        self.assertEqual(str(caught.exception), BROKEN)                          # the page: no jargon …
        self.assertIn("superblock", " ".join(self.said))                         # … the protocol: what it was
        self.assertClean()

    def test_one_that_does_not_let_go(self):
        self.pi.plug(self.top)
        self.pi.busy = True
        with install.usb_mounted(self.pi, self.root, install.usb_find(self.pi, "1A2B-3C4D")):
            pass
        self.assertIn("ließ sich nicht abmelden", " ".join(self.said))           # it is gone with the service at the latest

    def test_two_with_the_same_number(self):
        self.pi.plug(self.top)
        self.pi.plug(self.tmp / "kopie", letter="c")
        with self.assertRaisesRegex(install.InstallError, "Zwei USB-Sticks haben dieselbe Kennung"):
            install.usb_find(self.pi, "1A2B-3C4D")


class CopyTest(UsbBase):
    """install.py --backup: „stick“, „copy“, and the copy after „make“."""

    def test_the_first_copy(self):
        self.pi.plug(self.top, label="SICHERUNG")
        self.top.joinpath("Urlaub.jpg").write_text("Bild")
        key, _ = self.set_password()
        status = self.choose()
        self.assertEqual(status["state"], "done", status)
        said = status["stick"]
        self.assertEqual((said["id"], said["name"], said["label"], said["size"], said["trouble"]),
                         ("1A2B-3C4D", "SanDisk Ultra", "SICHERUNG", 30751588352, None))
        self.assertTrue(datetime.fromisoformat(said["last"]).tzinfo)
        self.assertEqual(sorted(p.name for p in self.top.iterdir()), ["HoLiTherm", "Urlaub.jpg"])
        name, = self.names()
        self.assertRegex(name, r"^holitherm-sicherung-a1b2c3d4-\d{8}-\d{6}\.holitherm$")
        self.assertTrue((self.newest().name).split("-", 1)[1].startswith(name[-25:-10]))   # its time is that of the backup
        opened = self.tmp / "offen.tar.gz"
        with open(self.copies / name, "rb") as source, open(opened, "wb") as target:
            install.unlock_backup(source, key, target)
        self.assertEqual(self.content(opened), self.content())
        self.assertEqual([c[3].split(",")[0] for c in self.pi.commands if c[0] == "mount"], ["rw"])
        self.assertClean()

    def test_nothing_on_it_is_in_the_clear(self):
        self.chosen()
        inside = b"".join(p.read_bytes() for p in self.copies.iterdir())
        told = " ".join(self.said) + (self.data / install.BACKUP_STATUS).read_text() + self.note.read_text()
        for secret in (TOKEN, CAMERA, NETWORK, self.key()):
            self.assertNotIn(secret.encode(), inside)
            self.assertNotIn(secret, told)
        self.assertEqual(oct(self.note.stat().st_mode & 0o777), "0o600")

    def test_the_first_copy_is_of_now(self):
        self.make_at(self.at(0))
        self.chosen()
        self.assertEqual([b["kind"] for b in install.backups(self.root)], ["hand", "auto"])
        self.assertEqual(json.loads(self.note.read_text())["backup"], install.backups(self.root)[0]["id"])

    def test_only_one_that_works(self):
        """Whatever is wrong with it: the stick of before stays."""
        self.chosen()
        before, here = self.note.read_text(), len(install.backups(self.root))
        used = self.pi.plug(self.tmp / "benutzt", letter="f", number="66f1c2d3-0000", kind="ext4")
        self.pi.disks[-1] = {**self.pi.disks[-1], "children": [], **{key: used[key] for key in ("fstype", "uuid")},
                             "mountpoints": ["/srv/daten"]}
        self.pi.plug(self.tmp / "ntfs", letter="c", number="77AA00BB77AA00BB", kind="ntfs")
        self.pi.plug(self.tmp / "zu", letter="d", number="DDDD-4444", ro=True)
        self.pi.plug(self.tmp / "kaputt", letter="e", number="EEEE-5555")
        self.pi.refuses["/dev/sde1"] = "can't read superblock"
        self.pi.plug(self.tmp / "daten", letter="g", number="ABCD-0001", mountpoints=["/srv/mehr"])
        for number, why in (("77AA00BB77AA00BB", "Das Format dieses Sticks (ntfs) kann HoLiTherm nicht beschreiben. "
                                                 "Es geht mit FAT32 und exFAT."), ("9999-9999", GONE), ("66f1c2d3-0000", USED),
                            ("ABCD-0001", USED), ("DDDD-4444", "Dieser Stick ist schreibgeschützt.")):
            status = self.choose(number)
            self.assertEqual((status["state"], status["message"]), ("failed", why), number)
            self.assertEqual(self.note.read_text(), before)
        self.assertEqual(len(install.backups(self.root)), here)          # no new backup for nothing
        status = self.choose("EEEE-5555")
        self.assertEqual((status["state"], status["message"], self.note.read_text()), ("failed", BROKEN, before))

        for away, why in ((False, BROKEN), (True, "Der USB-Stick wurde mitten im Schreiben abgezogen.")):
            def broken(*args):
                if away:
                    self.pi.disks = [disk for disk in self.pi.disks if disk["name"] != "sdb"]
                raise OSError(5, "Input/output error")

            with mock.patch.object(install.HashedFile, "write", broken):
                status = self.choose()
            self.assertEqual((status["state"], status["message"]), ("failed", why))
            self.assertEqual((self.note.read_text(), len(self.names())), (before, 1))   # nothing half-written stays
            self.assertClean()

    def test_pulled_in_the_middle_of_the_night(self):
        self.chosen()

        def pulled(*args):
            self.pi.disks = [disk for disk in self.pi.disks if disk["name"] != "sdb"]
            raise OSError(5, "Input/output error")

        with mock.patch.object(install.HashedFile, "write", pulled):
            status = self.make()
        self.assertEqual((status["state"], status["stick"]["trouble"]["why"]),
                         ("done", "Der USB-Stick wurde mitten im Schreiben abgezogen."))

    def test_no_password_no_copy(self):
        self.pi.plug(self.top)
        status = self.choose()
        self.assertEqual((status["state"], status["message"]), ("failed", "Für die Sicherung ist noch kein Passwort gesetzt."))
        self.assertEqual((list(self.top.iterdir()), self.note.exists()), ([], False))

    def test_every_new_backup_goes_there_too(self):
        with clock(self.at(0)):
            self.chosen()
        for day, kind in ((1, "auto"), (2, "hand")):
            self.assertIsNone(self.make_at(self.at(day), kind)["stick"]["trouble"])
        self.assertEqual([n[-25:-10] for n in self.names()], ["20261201-031004", "20261202-031004", "20261203-031004"])
        self.assertEqual(json.loads(self.note.read_text())["backup"], install.backups(self.root)[0]["id"])

    def test_one_that_is_not_plugged_in(self):
        self.chosen()
        last = json.loads(self.note.read_text())["last"]
        self.pi.pull()
        with mock.patch.object(install, "now_text", return_value="2026-12-20T03:10:09+01:00"):
            status = self.make()                                    # the backup itself is none the worse for it
        self.assertEqual(status["stick"]["trouble"], {"since": "2026-12-20T03:10:09+01:00", "why": GONE})
        status = self.make()
        self.assertEqual(status["stick"]["trouble"]["since"], "2026-12-20T03:10:09+01:00")   # since then
        self.assertEqual(status["stick"]["last"], last)
        here = [b["id"] for b in install.backups(self.root)]
        self.pi.plug(self.top)
        status = self.ask("copy")
        self.assertEqual((status["state"], status["stick"]["trouble"]), ("done", None))
        self.assertEqual(json.loads(self.note.read_text())["backup"], install.backups(self.root)[0]["id"])
        self.assertEqual([b["id"] for b in install.backups(self.root)], here)   # „copy“ makes no new one

    def test_one_that_can_only_be_read_now(self):
        part = self.chosen()
        part["ro"] = True                                           # the little switch on some sticks
        self.assertEqual(self.make()["stick"]["trouble"]["why"], "Dieser Stick ist schreibgeschützt.")

    def test_the_same_backup_twice(self):
        self.chosen()
        for _ in range(3):
            self.ask("copy")
        self.assertEqual([f["file"] for f in json.loads(self.note.read_text())["files"]], self.names())

    def test_the_same_stick_set_up_again(self):
        with clock(self.at(0)):
            self.chosen()
        with clock(self.at(1)):
            self.choose()
        self.assertEqual([f["file"][-25:-10] for f in json.loads(self.note.read_text())["files"]],
                         ["20261202-031004", "20261201-031004"])    # the older ones still go when their turn comes

    def test_someone_tidied_up_on_a_pc(self):
        self.pi.plug(self.top)
        self.set_password()
        for day in range(3):
            with clock(self.at(day)):
                self.choose()
        for name in self.names():
            (self.copies / name).unlink()
        status = self.make_at(self.at(4), "hand")
        self.assertIsNone(status["stick"]["trouble"])
        self.assertEqual(len(self.names()), 1)

    def test_without_a_stick_nothing_is_looked_for(self):
        self.pi.plug(self.top)
        self.make()
        status = self.ask("copy")
        self.assertEqual((status["state"], status["stick"]), ("done", None))
        self.assertEqual(self.pi.commands, [])
        self.assertEqual(list(self.top.iterdir()), [])

    def test_pulled_out_in_the_middle(self):
        self.chosen()
        before = self.names()

        def pulled(*args):
            raise OSError(5, "Input/output error")

        with mock.patch.object(install, "lock_backup", side_effect=pulled):
            status = self.make()
        self.assertEqual((status["state"], status["stick"]["trouble"]["why"]), ("done", BROKEN))
        self.assertIn("Input/output error", " ".join(self.said))
        self.assertEqual(self.names(), before)
        self.assertClean()

    def test_what_a_power_cut_left_goes(self):
        self.chosen()
        for name in (".holitherm-0123abcd.tmp", ".holitherm-fremd.tmp", ".anderes.tmp"):
            (self.copies / name).write_text("halb")
        self.ask("copy")
        self.assertEqual([n for n in self.names() if n.startswith(".")], [".anderes.tmp", ".holitherm-fremd.tmp"])

    def test_a_stick_that_only_pretends_to_write(self):
        self.chosen()
        before, digest = self.names(), install.hashlib.file_digest
        with mock.patch.object(install.hashlib, "file_digest", side_effect=lambda fh, kind: digest(open(os.devnull, "rb"), kind)):
            status = self.make()
        self.assertEqual(status["stick"]["trouble"]["why"],
                         "Der USB-Stick speichert nicht zuverlässig. Bitte nimm einen anderen.")
        self.assertEqual(self.names(), before)

    def test_read_from_the_stick_and_not_from_the_memory(self):
        self.chosen()
        told = []
        with mock.patch.object(install, "settle", lambda thing: told.append("settle")), \
                mock.patch.object(os, "posix_fadvise", lambda *a: told.append(a[1:]), create=True), \
                mock.patch.object(os, "POSIX_FADV_DONTNEED", 4, create=True):
            install.usb_copy(self.pi, self.root, install.usb_note(self.root), install.backup_key(self.root))
        self.assertEqual(told, ["settle", (0, 0, 4), "settle"])      # onto the stick, out of the memory – and its name, too

    def test_the_oldest_ones_go(self):
        """The same rule as on the Pi: seven nights, one a week for four weeks before them, three by hand."""
        self.pi.plug(self.top)
        self.set_password()
        with clock(self.at(-1)):
            self.assertEqual(self.choose()["state"], "done")
        for day in range(60):
            self.make_at(self.at(day))
        here = [f"holitherm-sicherung-a1b2c3d4-{datetime.fromisoformat(b['at']):%Y%m%d-%H%M%S}.holitherm"
                for b in install.backups(self.root)]
        self.assertEqual(len(here), 12)
        self.assertEqual(self.names(), sorted(here))

    def test_only_its_own_files_go(self):
        self.pi.plug(self.top)
        self.set_password()
        self.copies.mkdir()
        others = ["holitherm-sicherung-ffffffff-20250101-031004.holitherm",
                  "holitherm-sicherung-a1b2c3d4-20250101-031004.holitherm", "notizen.txt"]
        for name in others:
            (self.copies / name).write_text("bleibt")
        with clock(self.at(-1)):
            self.choose()
        for day in range(20):
            self.make_at(self.at(day))
        for name in others:
            self.assertEqual((self.copies / name).read_text(), "bleibt")

    def test_a_note_someone_played_with(self):
        self.chosen()
        note = json.loads(self.note.read_text())
        self.top.joinpath("Urlaub.holitherm").write_text("bleibt")
        for day in range(4):
            note["files"].append({"file": "../Urlaub.holitherm", "at": self.at(-day - 1).isoformat(), "kind": "hand"})
        self.note.write_text(json.dumps(note))
        self.ask("copy")
        self.assertTrue(self.top.joinpath("Urlaub.holitherm").exists())
        for damaged in ("", "[]", "{", '{"id": "../..", "files": []}', '{"id": "1A2B-3C4D"}'):
            self.note.write_text(damaged)
            self.assertIsNone(install.usb_note(self.root))
            self.assertEqual(self.make()["stick"], None)

    def test_too_little_room(self):
        self.pi.plug(self.top)
        self.set_password()
        with clock(self.at(-1)):
            self.choose()
        for day in range(3):
            self.make_at(self.at(day))
        four = self.names()
        self.assertEqual(len(four), 4)
        full = [SimpleNamespace(f_bavail=mb, f_frsize=1 << 20) for mb in (0, 4, 6, 6, 6, 6)]
        with mock.patch("os.fstatvfs", side_effect=full):
            self.make_at(self.at(3))
        self.assertEqual([n for n in self.names() if n in four], four[2:])   # two old ones went for it
        with mock.patch("os.fstatvfs", return_value=full[0]):
            status = self.make_at(self.at(4))
        self.assertEqual(status["stick"]["trouble"]["why"], "Auf dem USB-Stick ist zu wenig Platz (0 MB frei).")
        self.assertEqual([n[-25:-10] for n in self.names()], [f"{self.at(3):%Y%m%d-%H%M%S}"])   # never the last one
        self.assertEqual([f["file"] for f in json.loads(self.note.read_text())["files"]], self.names())

    def test_full_to_the_brim(self):
        """Not even room for the folder – or something else filled it while the copy was written."""
        self.pi.plug(self.top)
        self.set_password()
        for where in ("os.mkdir", "install.HashedFile.write"):
            with mock.patch(where, side_effect=OSError(28, "No space left on device")):
                status = self.choose()
            self.assertEqual((status["state"], status["message"]), ("failed", "Auf dem USB-Stick ist zu wenig Platz."), where)
            self.assertEqual((self.note.exists(), self.names() if (self.top / "HoLiTherm").exists() else []), (False, []))

    def test_the_state_before_putting_back_stays_here(self):
        """„vor dem Zurückspielen“: the way back on this Pi – and perhaps the damage someone wants to be rid of."""
        self.chosen()
        install.make_backup(self.pi, self.root, "restore")
        before = json.loads(self.note.read_text())["backup"]
        self.ask("copy")
        self.assertEqual(json.loads(self.note.read_text())["backup"], before)

    def test_a_damaged_backup_is_not_copied(self):
        self.chosen()
        self.newest().write_bytes(b"kaputt")
        before = self.names()
        status = self.ask("copy")
        self.assertIn("beschädigt", status["stick"]["trouble"]["why"])
        self.assertEqual(self.names(), before)

    def test_no_more(self):
        self.chosen()
        before = self.names()
        status = self.choose(None)
        self.assertEqual((status["state"], status["stick"], self.note.exists()), ("done", None, False))
        self.make()
        self.assertEqual(self.names(), before)

    def test_another_stick(self):
        with clock(self.at(0)):
            self.chosen()
        before = self.names()
        self.pi.plug(self.tmp / "zweiter", letter="c", number="CCCC-3333")
        self.assertEqual(self.choose("CCCC-3333")["state"], "done")
        self.make()
        note = json.loads(self.note.read_text())
        self.assertEqual((note["id"], self.names()), ("CCCC-3333", before))      # the first one keeps what it has
        self.assertTrue(all((self.tmp / "zweiter/HoLiTherm" / x["file"]).exists() for x in note["files"]))

    def test_the_folder_is_no_link(self):
        """On ext4 there may be links: a stick from somebody else must not lead the root service into this Pi's folders."""
        self.pi.plug(self.top, kind="ext4", number="66f1c2d3-0000-4a4a-9b9b-0123456789ab")
        self.set_password()
        (self.tmp / "woanders").mkdir()
        self.copies.symlink_to(self.tmp / "woanders")
        status = self.choose("66f1c2d3-0000-4a4a-9b9b-0123456789ab")
        self.assertEqual((status["state"], status["message"]), ("failed", BROKEN))
        self.assertEqual(list((self.tmp / "woanders").iterdir()), [])
        self.assertEqual(self.ask("sticks")["sticks"][1]["files"], [])

    def test_strange_orders(self):
        for order in ({"stick": "../.."}, {"stick": 5}, {"stick": "x"}, {"stick": ["1A2B-3C4D"]}):
            self.assertEqual(self.ask("stick", **order)["message"], "Unbekannte Anfrage zur Sicherung.", order)
        for order in ({"stick": "1A2B-3C4D"}, {"stick": "1A2B-3C4D", "file": "../../etc/passwd"},
                      {"stick": "1A2B-3C4D", "file": "HoLiTherm/../x.holitherm"}, {"stick": "1A2B-3C4D", "file": 5},
                      {"stick": "/dev/sdb1", "file": "x.holitherm"}):
            self.assertEqual(self.ask("open", key=self.key(), **order)["message"], "Unbekannte Anfrage zur Sicherung.", order)


class LookTest(UsbBase):
    """What lies on the sticks – and opening one from there."""

    def look(self) -> dict[str, dict]:
        status = self.ask("sticks")
        self.assertEqual(status["state"], "done", status)
        self.assertClean()
        return {s["id"]: s for s in status["sticks"]}

    def locked(self, path: Path, **about) -> Path:
        """A locked file made from the newest backup, with other words about it."""
        made = install.backups(self.root)[0]["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as target:
            install.lock_backup(made, {**install.check_backup(made), **about}, install.backup_key(self.root), target)
        return path

    def test_what_the_page_gets(self):
        self.chosen(label="SICHERUNG")
        seen = self.look()
        self.assertEqual(list(seen), [None, "1A2B-3C4D"])            # the disk of the system, too – with the reason why not
        file, = seen["1A2B-3C4D"].pop("files")
        self.assertEqual(seen["1A2B-3C4D"], {"id": "1A2B-3C4D", "name": "SanDisk Ultra", "label": "SICHERUNG",
                                             "size": 30751588352, "system": False, "why": None})
        self.assertEqual(file["file"], "HoLiTherm/" + self.names()[0])
        self.assertEqual((file["same"], file["size"]), (True, (self.copies / self.names()[0]).stat().st_size))
        self.assertEqual(file["kdf"], {**KDF, "salt": "ab" * 16})

    def test_someone_saved_one_there_by_hand(self):
        """„Sicherung speichern“ on a PC, onto a stick: at its top, of another Pi, and with a name of their own."""
        self.chosen()
        name = "Für den Notfall.holitherm"
        self.locked(self.top / name, created="2026-12-24T10:00:00+01:00", device="ffffffff", version="0.5.34")
        found = self.look()["1A2B-3C4D"]["files"]
        self.assertEqual([(f["file"], f["same"], f["version"]) for f in found][1:], [(name, False, "0.5.34")])
        self.assertTrue(found[1]["created"].startswith("2026-12-24T"))

    def test_the_newest_first(self):
        self.chosen()
        for day in (3, 9, 5):
            self.locked(self.top / f"{day}.holitherm", created=f"2020-01-0{day}T03:10:00+01:00")
        self.locked(self.copies / "7.holitherm", created="2020-01-07T03:10:00+01:00")
        self.assertEqual([f["file"] for f in self.look()["1A2B-3C4D"]["files"]][1:],
                         ["9.holitherm", "HoLiTherm/7.holitherm", "5.holitherm", "3.holitherm"])

    def test_other_files_are_none(self):
        self.chosen()
        (self.top / "leer.holitherm").write_text("")
        (self.top / "text.holitherm").write_text("HoLiTherm-Sicherung 1\n{}\n")
        (self.top / "neuer.holitherm").write_text('HoLiTherm-Sicherung 2\n{"kdf": {}}\n')
        (self.top / "zahl.holitherm").write_text('HoLiTherm-Sicherung 1\n{"kdf": 5}\n')
        (self.top / "ordner.holitherm").mkdir()
        (self.top / ".holitherm").write_text("x")
        self.locked(self.top / "umbenannt.txt")
        self.locked(self.top / ".versteckt.holitherm")
        (self.top / "verweis.holitherm").symlink_to(self.newest())
        self.assertEqual(len(self.look()["1A2B-3C4D"]["files"]), 1)

    def test_names_that_are_no_text(self):
        """Bytes that are not UTF-8 would keep the whole answer from the app."""
        self.chosen()
        real = os.listdir
        with mock.patch("os.listdir", side_effect=lambda at: real(at) + ["b\udce4r.holitherm", "zwei\nzeilen.holitherm"]):
            self.assertEqual(len(self.look()["1A2B-3C4D"]["files"]), 1)

    def test_not_more_than_the_page_can_show(self):
        self.chosen()
        self.pi.plug(self.tmp / "zweiter", letter="c", number="CCCC-3333")
        copy = (self.copies / self.names()[0]).read_bytes()
        for n in range(30):
            (self.top / f"{n}.holitherm").write_bytes(copy)
            (self.tmp / "zweiter" / f"{n}.holitherm").write_bytes(copy)
        seen = self.look()
        self.assertEqual([len(seen[i]["files"]) for i in ("1A2B-3C4D", "CCCC-3333")], [31, 9])

    def test_one_that_cannot_be_read_does_not_hide_the_others(self):
        self.chosen()
        self.pi.plug(self.tmp / "kaputt", letter="c", number="CCCC-3333")
        self.pi.refuses["/dev/sdc1"] = "can't read superblock"
        seen = self.look()
        self.assertEqual((seen["CCCC-3333"]["why"], len(seen["1A2B-3C4D"]["files"])), (BROKEN, 1))

    def test_opening_one(self):
        self.chosen()
        file = self.look()["1A2B-3C4D"]["files"][0]["file"]
        status = self.ask("open", key=self.key(), stick="1A2B-3C4D", file=file)
        self.assertEqual(status["state"], "done", status)
        self.assertEqual((status["opened"]["rooms"], status["opened"]["same"]), (1, True))
        self.assertEqual(self.content(self.base / f"{install.BACKUP_OPENED}.tar.gz"), self.content())
        self.assertClean()

    def test_why_one_cannot_be_opened(self):
        self.chosen()
        file = "HoLiTherm/" + self.names()[0]
        damaged = bytearray((self.copies / self.names()[0]).read_bytes())
        damaged[-40] ^= 1
        (self.top / "x.holitherm").write_bytes(damaged)
        for key, number, name, why in (
                (self.key("falsch geraten"), "1A2B-3C4D", file, "Das Passwort passt nicht zu dieser Sicherung."),
                (self.key(), "1A2B-3C4D", "HoLiTherm/weg.holitherm", "Die Datei ist nicht mehr da"),
                (self.key(), "1A2B-3C4D", "weg/weg.holitherm", "Unbekannte Anfrage"),
                (self.key(), "1A2B-3C4D", "x.holitherm", "Die Datei ist beschädigt oder unvollständig"),
                (self.key(), "9999-9999", file, GONE)):
            status = self.ask("open", key=key, stick=number, file=name)
            self.assertEqual(status["state"], "failed")
            self.assertIn(why, status["message"])
            self.assertEqual([p.name for p in self.base.iterdir() if install.BACKUP_OPENED in p.name], [])
            self.assertClean()


class AppTest(test_restore.AppBase):
    """heizapp: the page's orders, with the real root part behind them."""

    def setUp(self):
        super().setUp()
        self.pi = UsbPi()
        self.top = self.tmp / "stick"
        self.write("/proc", {"cpuinfo": "Serial\t\t: 10000000a1b2c3d4\n"})

    def set_up(self) -> dict:
        self.pi.plug(self.top, label="SICHERUNG")
        self.start_root()
        self.backups.set_password({"password": PASSWORD})
        return self.backups.set_stick({"stick": "1A2B-3C4D"})

    def test_setting_one_up(self):
        answer = self.set_up()
        self.assertEqual(answer["message"], "Die erste Kopie liegt auf dem USB-Stick.")
        self.assertEqual((answer["backup"]["stick"]["name"], answer["backup"]["stick"]["trouble"]), ("SanDisk Ultra", None))
        self.assertEqual(self.backups.make()["message"], "Die Sicherung ist angelegt. Auf dem USB-Stick liegt sie auch.")
        self.assertEqual(self.backups.set_stick({"stick": None})["message"], "Es kommt keine Kopie mehr auf den USB-Stick.")
        self.assertIsNone(self.backups.view()["stick"])
        self.assertEqual(self.backups.make()["message"], "Die Sicherung ist angelegt.")

    def test_first_the_password(self):
        self.pi.plug(self.top)
        self.start_root()
        with self.assertRaises(ActionError) as caught:
            self.backups.set_stick({"stick": "1A2B-3C4D"})
        self.assertEqual((caught.exception.status, str(caught.exception)),
                         (409, "Bitte zuerst ein Passwort für die Sicherungen festlegen."))
        for body in ({"stick": "../.."}, {"stick": 5}, {"stick": ""}):
            with self.assertRaisesRegex(ActionError, "Ungültige Anfrage"):
                self.backups.set_stick(body)

    def test_the_sticks_for_the_page(self):
        self.set_up()
        told = self.backups.sticks()["sticks"]
        self.assertEqual([(s["name"], len(s["files"]), s["system"]) for s in told],
                         [("Muster Laufwerk 64", 0, True), ("SanDisk Ultra", 1, False)])
        file, = told[1]["files"]
        self.assertEqual(set(file), {"file", "size", "created", "version", "same"})   # how its key is made is not for the page
        self.assertEqual(self.backups.on_sticks, {("1A2B-3C4D", file["file"]): mock.ANY})

    def test_a_file_that_would_only_take_time(self):
        """Its first lines say how its key is made: such a file may come from anywhere."""
        self.set_up()
        copy = next((self.top / "HoLiTherm").iterdir())
        magic, about, rest = copy.read_bytes().split(b"\n", 2)
        for n, more in enumerate(({"n": 1 << 24}, {"r": 1024}, {"p": 1 << 20}, {"salt": "zz"}, {"name": "x"})):
            kdf = {**json.loads(about)["kdf"], **more}
            (self.top / f"{n}.holitherm").write_bytes(
                b"\n".join((magic, json.dumps({**json.loads(about), "kdf": kdf}).encode(), rest)))
        self.assertEqual(len(self.backups.sticks()["sticks"][1]["files"]), 1)

    def test_putting_one_back_from_there(self):
        self.set_up()
        then = self.everything()
        self.change_everything()
        file = self.backups.sticks()["sticks"][1]["files"][0]["file"]
        for body, why, status in (
                ({"stick": "1A2B-3C4D", "file": file, "password": ""}, "Bitte das Passwort eingeben.", 400),
                ({"stick": "1A2B-3C4D", "file": file, "password": "falsch geraten"}, "Das Passwort passt nicht", 502),
                ({"stick": "1A2B-3C4D", "file": "HoLiTherm/anderes.holitherm", "password": PASSWORD}, "nicht mehr da", 404),
                ({"stick": "9999-9999", "file": file, "password": PASSWORD}, "nicht mehr da", 404),
                ({"stick": 5, "file": file, "password": PASSWORD}, "nicht mehr da", 404),
                ({"stick": "1A2B-3C4D", "file": [file], "password": PASSWORD}, "nicht mehr da", 404)):
            with self.assertRaisesRegex(ActionError, why) as caught:
                self.app.open(body)
            self.assertEqual(caught.exception.status, status, body)
        opened = self.app.open({"stick": "1A2B-3C4D", "file": file, "password": f" {PASSWORD} "})["opened"]
        self.assertTrue(opened["same"])
        self.app.put_back({"opened": opened["id"]})
        self.until(self.over)
        self.assertEqual({k: v for k, v in self.everything().items() if k.startswith("zigbee/")},
                         {k: v for k, v in then.items() if k.startswith("zigbee/")})

    def test_trouble_and_its_end(self):
        self.set_up()
        self.pi.pull()
        answer = self.backups.make()
        self.assertEqual(answer["message"], f"Die Sicherung ist angelegt. Auf den USB-Stick kam sie nicht: {GONE}")
        noted = self.store.data["stick_failed"]
        self.assertEqual(noted["why"], GONE)
        self.assertNotIn("backup_failed", self.store.data)          # the backup itself has worked
        self.assertEqual(self.notices(), [])                        # one night without it is no news …
        with self.store.edit() as d:
            d["stick_failed"]["since"] = datetime(2026, 12, 20, 3, 10).astimezone().timestamp()
        since = f"Seit dem 20.12. kommt keine Sicherung mehr auf den USB-Stick. {GONE}"
        self.assertEqual(self.notices(), [("usb-stick", since)])    # … three are
        self.service.notice_ok("usb-stick")
        self.assertEqual(self.notices(), [])
        self.backups.make()
        self.assertEqual(self.notices(), [])                        # „OK“ is „OK“, as long as it is the same trouble
        self.pi.plug(self.top)
        self.backups.make()
        self.assertNotIn("stick_failed", self.store.data)
        with self.assertRaises(ActionError) as caught:
            self.service.notice_ok("usb-stick")
        self.assertEqual(caught.exception.status, 404)

    def notices(self) -> list[tuple[str, str]]:
        with mock.patch.object(service, "BACKUP_WARN", 3 * 86400), \
                mock.patch.object(service.time, "time", return_value=max(time.time(), datetime(2026, 12, 26).timestamp())):
            return [(n["id"], n["text"]) for n in self.service.state()["notices"]]

    def test_again_every_hour(self):
        self.set_up()
        self.pi.pull()
        self.backups.make()
        self.pi.plug(self.top)
        with mock.patch.object(self.backups, "_due", return_value=False), \
                mock.patch.object(self.backups, "order", wraps=self.backups.order) as order:
            self.backups._started = time.monotonic() - backup.WARM_UP - 1
            self.backups.look()
            order.assert_not_called()                               # it has just been tried
            self.backups._next_copy = time.monotonic() - 1
            self.backups._started = time.monotonic()
            self.backups.look()
            order.assert_not_called()                               # the heaters come first
            self.backups._started = time.monotonic() - backup.WARM_UP - 1
            self.backups.look()
            order.assert_called_once_with("copy", backup.NIGHT_PATIENCE)
            self.assertIsNone(self.backups.view()["stick"]["trouble"])
            self.assertGreater(self.backups._next_copy, time.monotonic() + backup.AGAIN - 60)
            self.backups._next_copy = 0.0
            self.backups.look()
            order.assert_called_once()                              # it works: the next one is that of the night

    def test_a_look_that_is_still_going_on(self):
        """The page asks which sticks there are, and someone taps on: not refused, only a moment later."""
        self.set_up()
        self.backups._turn.acquire()
        self.backups._running = "sticks"
        threading.Timer(0.05, self.backups._turn.release).start()
        self.assertEqual(self.backups.order("status")["state"], "done")
        self.backups._turn.acquire()
        self.backups._running, start = "make", time.monotonic()
        with self.assertRaisesRegex(ActionError, "Gerade läuft schon eine Sicherung"):
            self.backups.order("status")
        self.assertLess(time.monotonic() - start, 5)                # … but a backup may take long: at once
        self.backups._turn.release()

    def test_for_the_protocol(self):
        self.set_up()
        self.assertRegex(self.backups.summary(), r" · USB-Stick: Kopie vom \d\d\.\d\d\. \d\d:\d\d$")
        self.pi.pull()
        self.backups.make()
        self.assertRegex(self.backups.summary(), rf", SEIT \d\d\.\d\d\. \d\d:\d\d KLAPPT KEINE: {GONE}$")
        for name in ("SanDisk", "SICHERUNG ", "1A2B"):               # it may say whose it is
            self.assertNotIn(name, self.backups.summary())

    def test_not_on_a_pi(self):
        away = backup.Backups(self.service)
        for order in (away.sticks, lambda: away.set_stick({"stick": "1A2B-3C4D"})):
            with self.assertRaisesRegex(ActionError, "Sicherungen gibt es nur"):
                order()
        self.assertIsNone(away.view()["stick"])


class PageTest(test_restore.AppBase):
    """The same through the web server."""
    call = test_restore.ApiTest.call

    def setUp(self):
        super().setUp()
        self.pi, self.top = UsbPi(), self.tmp / "stick"
        self.write("/proc", {"cpuinfo": "Serial\t\t: 10000000a1b2c3d4\n"})
        server = make_server(self.service, "127.0.0.1", 0, backups=self.backups, restore=self.app)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def test_from_the_stick_to_the_end(self):
        self.pi.plug(self.top)
        self.start_root()
        self.assertEqual(self.call("PUT", "/api/backup/password", {"password": PASSWORD})[0], 200)
        status, answer = self.call("PUT", "/api/backup/stick", {"stick": "1A2B-3C4D"})
        self.assertEqual((status, answer["backup"]["stick"]["id"]), (200, "1A2B-3C4D"), answer)
        status, answer = self.call("POST", "/api/backup/sticks", {})
        self.assertEqual(status, 200, answer)
        file = answer["sticks"][1]["files"][0]["file"]
        status, answer = self.call("POST", "/api/backup/open", {"stick": "1A2B-3C4D", "file": file, "password": PASSWORD})
        self.assertEqual((status, answer["opened"]["same"]), (200, True), answer)

    def test_only_with_the_pin(self):
        self.assertEqual(self.call("PUT", "/api/setup/pin", {"pin": "4711"})[0], 200)
        self.assertEqual(self.call("POST", "/api/backup/sticks", {})[0], 403)
        self.assertEqual(self.call("PUT", "/api/backup/stick", {"stick": None})[0], 403)


if __name__ == "__main__":
    unittest.main()
