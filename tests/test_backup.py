"""Tests for the backup (Einrichtung › System › Sicherung): the root part install.py --backup, the app's part heizapp.backup,
its API, and what the installer sets up for it.

The Pi is a folder with made-up files; the backups in it are real ones, made, locked and opened again as on the Pi.
"""
from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import install  # noqa: E402
from heizapp import backup, dienst, files  # noqa: E402
from heizapp.backup import Backups, password_key  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.support import Support  # noqa: E402
from test_install import Base as InstallBase  # noqa: E402

# these must never leave the Pi in the clear
TOKEN, CAMERA, NETWORK = "GEHEIMERTOKENDERHEIZUNG", "kamera-geheim", "netzschluessel-geheim"
PASSWORD = "sommer im garten"
KDF = {"name": "scrypt", "n": 1 << 10, "r": 8, "p": 1}   # quick, for the tests


class Pi(install.DryRun):
    """Counts how often the root part had to wait before it read a file again; then: what happens meanwhile."""

    def __init__(self):
        super().__init__()
        self.slept, self.then = 0, None

    def sleep(self, seconds: float) -> None:
        self.slept += 1
        if self.then:
            self.then()


class Base(InstallBase):
    def setUp(self):
        super().setUp()
        self.pi, self.said = Pi(), []
        self.data = self.root / install.DATA_DIR.lstrip("/")
        self.base = self.root / install.BACKUP_DIR.lstrip("/")
        for patcher in (mock.patch.object(install, "say", lambda text="": self.said.append(text)),
                        mock.patch.object(backup, "KDF", KDF)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.write(install.DATA_DIR, {
            "heizungen.conf": f"192.168.1.10 {TOKEN}\n", "heizungen.conf.vorher": "alt",
            "remote-settings.json": '{"mode": "request"}', "zigbee-mqtt.json": '{"password": "neu bei jeder Installation"}', "wifi-status.json": "{}",
            "data/data.json": json.dumps({"rooms": {"r1": {"name": "Diele"}}}), "data/data.json.vorher": "{}",
            "data/data.json.kaputt": "", "data/.running": "x", "data/kameras.json": json.dumps({"password": CAMERA}),
            "data/thread-router.json": "{}", "data/zigbee-funknetz.json": "{}",
            "data/history/2026-12.csv": "t,id\n" + "1,a\n" * 5000, "data/history/schritte-2026-12.tsv": "t\tid\n", "data/history/.2026-12.csv.0123abcd.tmp": "x",
            "data/energy/2026-12.csv": "t,id\n", "data/energy/zaehler.json": "{}", "data/geraete/durchgaenge-2026.csv": "x\n",
            "data/logs/holitherm.log": "Protokoll"})
        self.write(install.ZIGBEE_DATA, {"configuration.yaml": f"network_key: {NETWORK}\n", "database.db": '{"id":1}\n',
                                         "database.db.backup": "x", "coordinator_backup.json": "{}", "state.json": "{}",
                                         "log/log.txt": "x"})
        self.write(install.THREAD_DIR, {"stick.json": "{}", "network.json": '{"dataset": "geheim"}', "forwarding.json": "{}"})
        self.write(install.MATTER_DATA, {"server-1-fff1/driver.json": "{}", "server-1-fff1/matter.lock": "",
                                         "server-1-fff1/matter.pid": "1", "server-1-fff1/snapshot.json.gz": "gz",
                                         "server-1-fff1/wal/0000000a.jsonl": '{"a":1}\n', "config/snapshot.json.gz": "gz",
                                         "logs/heute.log": "x"})
        self.write("/etc/default", {"holitherm": "HEIZAPP_PASSWORD=x\n", "anderes": "geht niemanden an"})

    def write(self, folder: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / folder.lstrip("/") / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def ask(self, action: str, **more) -> dict:
        """As holitherm-sicherung.service does it when the app has placed its order."""
        (self.data / install.BACKUP_REQUEST).write_text(json.dumps({"id": "0123abcd", "action": action, **more}))
        self.assertEqual(install.main(["--root", str(self.root), "--backup"], self.pi), 0)
        self.assertFalse((self.data / install.BACKUP_REQUEST).exists())
        status = self.data / install.BACKUP_STATUS
        self.assertEqual(oct(status.stat().st_mode & 0o777), "0o600")
        return json.loads(status.read_text())

    def make(self, kind: str = "auto") -> dict:
        status = self.ask("make", kind=kind)
        self.assertEqual(status["state"], "done", status)
        return status

    def newest(self) -> Path:
        return install.backups(self.root)[0]["path"]

    def content(self, path: Path | None = None) -> dict[str, bytes]:
        with tarfile.open(path or self.newest(), "r:gz") as tar:
            return {m.name: tar.extractfile(m).read() for m in tar}

    def set_password(self, password: str = PASSWORD, salt: str = "ab" * 16, **more) -> tuple[bytes, dict]:
        kdf = {**KDF, "salt": salt}
        key = password_key(password, kdf)
        status = self.ask("password", key=key, kdf=kdf, **more)
        self.assertEqual(status["state"], "done", status)
        return bytes.fromhex(key), status


class MakeTest(Base):
    """install.py --backup: what goes in, and that it fits together."""

    def test_everything_a_new_card_would_lack(self):
        status = self.make()
        found = self.content()
        self.assertEqual(sorted(found), sorted([
            "sicherung.json", "app/heizungen.conf", "app/remote-settings.json", "app/data/data.json", "app/data/kameras.json",
            "app/data/thread-router.json", "app/data/zigbee-funknetz.json", "app/data/history/2026-12.csv",
            "app/data/history/schritte-2026-12.tsv", "app/data/energy/2026-12.csv", "app/data/energy/zaehler.json",
            "app/data/geraete/durchgaenge-2026.csv", "zigbee/configuration.yaml", "zigbee/database.db",
            "zigbee/coordinator_backup.json", "zigbee/state.json", "thread/stick.json", "thread/network.json",
            "matter/server-1-fff1/driver.json", "matter/server-1-fff1/snapshot.json.gz",
            "matter/server-1-fff1/wal/0000000a.jsonl", "matter/config/snapshot.json.gz", "system/holitherm"]))
        self.assertIn(TOKEN, found["app/heizungen.conf"].decode())
        self.assertEqual(len(found["app/data/history/2026-12.csv"]), 5 + 4 * 5000)
        self.assertEqual(next(iter(found)), "sicherung.json")          # first, so that one can tell at once what it is
        about = json.loads(found["sicherung.json"])
        self.assertEqual((about["format"], about["kind"]), (1, "auto"))
        self.assertEqual(status["backups"][0]["kind"], "auto")
        self.assertEqual(status["made"], status["backups"][0]["id"])

    def test_only_root_reads_them(self):
        self.base.mkdir(parents=True)
        self.base.chmod(0o755)
        self.make()
        self.assertEqual(oct(self.base.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct(self.newest().stat().st_mode & 0o777), "0o600")
        for secret in (TOKEN, CAMERA, NETWORK):
            self.assertNotIn(secret, " ".join(self.said) + (self.data / install.BACKUP_STATUS).read_text())

    def test_it_says_what_was_set_up(self):
        self.run_install()
        config = self.root / install.ZIGBEE_DATA.lstrip("/") / "configuration.yaml"
        config.write_text("serial:\n  port: /dev/serial/by-id/usb-Stick-if00\nadvanced:\n  channel: 25\n")
        self.make()
        about = json.loads(self.content()["sicherung.json"])
        self.assertEqual(about["version"], "1.2.3")
        self.assertEqual((about["zigbee"]["channel"], about["zigbee"]["port"]), (25, "usb-Stick-if00"))
        self.assertEqual((about["thread"], about["matter"], about["camera"]), (None, False, False))
        self.assertTrue(datetime.fromisoformat(about["created"]).tzinfo)

    def test_a_pi_with_only_the_app(self):
        for folder in (install.ZIGBEE_DATA, install.THREAD_DIR, install.MATTER_DATA):
            install.shutil.rmtree(self.root / folder.lstrip("/"))
        self.make()
        self.assertEqual({name.split("/")[0] for name in self.content()}, {"sicherung.json", "app", "system"})

    def test_it_is_on_the_disk_before_it_has_its_name(self):
        told, replace = [], os.replace
        with mock.patch.object(install, "settle", lambda thing: told.append(Path(thing).name)), \
                mock.patch("os.replace", lambda a, b, **more: (told.append("name"), replace(a, b, **more))):
            install.make_backup(self.pi, self.root, "auto")
        self.assertEqual(told, [f".{self.newest().name}.tmp", "name", self.base.name])

    def test_a_planted_link_leads_nowhere(self):
        """The folders belong to the programs, not to root: a link in one of them must not bring a foreign file into it."""
        secret = self.tmp / "schatten"
        secret.write_text("fremd")
        (self.data / "data/kameras.json").unlink()
        (self.data / "data/kameras.json").symlink_to(secret)
        install.shutil.rmtree(self.data / "data/history")
        (self.tmp / "history").mkdir()
        (self.tmp / "history/2026-12.csv").write_text("fremd")
        (self.data / "data/history").symlink_to(self.tmp / "history")
        os.mkfifo(self.data / "data/energy/2027-01.csv")
        self.make()
        self.assertNotIn(b"fremd", b"".join(self.content().values()))
        self.assertNotIn("app/data/energy/2027-01.csv", self.content())

    def test_a_file_that_is_being_written_right_now(self):
        """Zigbee2MQTT writes state.json in place."""
        state = self.root / install.ZIGBEE_DATA.lstrip("/") / "state.json"
        state.write_text('{"0x0')
        self.pi.then = lambda: state.write_text('{"0x01": {}}')
        self.make()
        self.assertEqual((self.content()["zigbee/state.json"], self.pi.slept), (b'{"0x01": {}}', 1))
        state.write_text('{"0x0')                  # damaged for good: better as it is than no backup at all
        self.pi.then = None
        self.make()
        self.assertEqual(self.content()["zigbee/state.json"], b'{"0x0')

    def test_the_matter_files_belong_together(self):
        folder = self.root / install.MATTER_DATA.lstrip("/") / "server-1-fff1"
        real = install.backup_read
        turns = []

        def read(fd, path, system):
            if path.endswith("driver.json") and not turns:
                turns.append(1)                    # a new snapshot, and the file of what came after the old one goes
                (folder / "neu").write_text("gz2")
                os.replace(folder / "neu", folder / "snapshot.json.gz")
                (folder / "wal/0000000a.jsonl").rename(folder / "wal/0000000b.jsonl")
            return real(fd, path, system)

        with mock.patch.object(install, "backup_read", read):
            self.make()
        found = self.content()
        self.assertEqual(found["matter/server-1-fff1/snapshot.json.gz"], b"gz2")
        self.assertIn("matter/server-1-fff1/wal/0000000b.jsonl", found)
        self.assertNotIn("matter/server-1-fff1/wal/0000000a.jsonl", found)
        self.assertEqual(self.pi.slept, 1)

        def restless(fd, path, system):
            os.replace(folder / "driver.json", folder / "x")
            (folder / "driver.json").write_text("{}")
            return real(fd, path, system)

        with mock.patch.object(install, "backup_read", restless):
            status = self.ask("make", kind="hand")
        self.assertEqual(status["state"], "failed")
        self.assertIn("Matter", status["message"])
        self.assertEqual(len(status["backups"]), 1)

    def test_damaged_settings_are_no_backup(self):
        """Better the one of the night before than one that restores nothing."""
        self.make()
        for text in ("", "[]", '{"rooms"'):
            (self.data / "data/data.json").write_text(text)
            status = self.ask("make", kind="auto")
            self.assertEqual(status["state"], "failed", text)
            self.assertEqual(status["message"], "In dieser Sicherung ist data.json beschädigt.")
            self.assertEqual(len(install.backups(self.root)), 1)
        self.assertEqual([p.name for p in self.base.glob(".*")], [])

    def test_a_full_card(self):
        with mock.patch.object(install, "free_mb", return_value=install.BACKUP_FREE_MB - 1):
            status = self.ask("make", kind="auto")
        self.assertEqual((status["state"], status["backups"]), ("failed", []))
        self.assertIn("zu wenig Platz", status["message"])
        with mock.patch.object(install, "settle", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            status = self.ask("make", kind="auto")
        self.assertEqual((status["state"], status["backups"]), ("failed", []))
        self.assertIn("No space left", status["message"])
        self.assertEqual([p.name for p in self.base.iterdir()], ["install.lock"])

    def test_what_is_left_of_a_power_cut_goes(self):
        self.base.mkdir(parents=True)
        (self.base / ".0002-20261002-031000-auto.tar.gz.tmp").write_text("halb")
        (self.base / "0001-20261001-031000-auto.tar.gz").write_text("ganz")
        (self.base / "brief.txt").write_text("nicht von uns")
        self.make()
        self.assertEqual([b["id"] for b in install.backups(self.root)], ["0002", "0001"])
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), [
            "0001-20261001-031000-auto.tar.gz", self.newest().name, "brief.txt", "install.lock"])


class CheckTest(Base):
    """check_backup: what is taken for a backup – and later put back into its place."""

    ABOUT = ("sicherung.json", b'{"format": 1}')
    DATA = ("app/data/data.json", b"{}")

    def archive(self, *entries) -> Path:
        path = self.tmp / "probe.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            for name, content in entries:
                entry = tarfile.TarInfo(name)
                if content is None:
                    entry.type, entry.linkname = tarfile.SYMTYPE, "/etc/shadow"
                    tar.addfile(entry)
                else:
                    entry.size = len(content)
                    tar.addfile(entry, io.BytesIO(content))
        return path

    def test_what_is_one(self):
        self.assertEqual(install.check_backup(self.archive(self.ABOUT, self.DATA, ("zigbee/database.db", b"x"))),
                         {"format": 1, "inside": {"size": 16, "rooms": 0, "plans": 0, "cameras": 0, "pin": False, "login": False,
                                                  "app": True}})

    def test_what_is_none(self):
        for entries in ((), (self.DATA,), (self.DATA, self.ABOUT), (self.ABOUT, self.ABOUT), (self.ABOUT, self.DATA, self.DATA),
                        (self.ABOUT, ("app/data/data.json", None)), (("sicherung.json", None),),
                        (("sicherung.json", b'{"format": 2}'),), (("sicherung.json", b"[]"),), (("sicherung.json", b"{"),),
                        (self.ABOUT, ("app/data/data.json", b"[]")),
                        *((self.ABOUT, (name, b"x")) for name in (
                            "/etc/shadow", "../x", "app/../../x", "app/data/../../x", "app/install.py", "app/data/logs/x.log",
                            "zigbee/log/x", "matter/../x", "matter/a/../../x", "system/sudoers", "anderes/x", "app", "app/",
                            "thread/network.json/x", "app/data/history/x/../../../y.csv"))):
            with self.assertRaises(install.InstallError, msg=entries):
                install.check_backup(self.archive(*entries))

    def test_a_damaged_one(self):
        whole = self.archive(self.ABOUT, self.DATA, ("app/data/history/2026-12.csv", os.urandom(50000))).read_bytes()
        path = self.tmp / "halb.tar.gz"
        for data in (b"", b"PK", whole[:20], whole[:30000], whole[:-9], whole[:20000] + bytes(200) + whole[20200:]):
            path.write_bytes(data)
            with self.assertRaisesRegex(install.InstallError, "beschädigt|keine Sicherung"):
                install.check_backup(path)


class KeepTest(Base):
    """Which ones stay."""

    def play(self, days, kinds=("auto",)) -> list[tuple[str, str]]:
        """Backups on these days (counted from 1 October 2026), as install.py names them – and which are left."""
        self.base.mkdir(parents=True, exist_ok=True)
        for day in days:
            for kind in kinds:
                number = max((b["number"] for b in install.backups(self.root)), default=0) + 1
                at = datetime(2026, 10, 1, 3, 10) + timedelta(days=day)
                (self.base / f"{number:04d}-{at:%Y%m%d-%H%M%S}-{kind}.tar.gz").write_text("x")
                install.drop_backups(self.root)
        return [(b["at"][:10], b["kind"]) for b in install.backups(self.root)]

    def test_seven_nights_and_four_weeks(self):
        left = [day for day, _ in self.play(range(80))]              # until Saturday, 19 December
        self.assertEqual(left[:7], [f"2026-12-{d}" for d in range(19, 12, -1)])
        self.assertEqual(left[7:], ["2026-12-12", "2026-12-06", "2026-11-29", "2026-11-22"])   # the newest of each week

    def test_after_weeks_without_power_nothing_goes_at_once(self):
        before = self.play(range(30))
        after = self.play([90])
        self.assertEqual(len(after), len(before))
        self.assertEqual(after[1:7], before[:6])

    def test_by_hand_and_before_updates(self):
        left = self.play(range(20), ("hand", "update", "auto"))
        self.assertEqual({kind: sum(1 for _, k in left if k == kind) for kind in ("hand", "update", "auto")},
                         {"hand": 3, "update": 3, "auto": 7 + 3})
        self.assertEqual([day for day, kind in left if kind == "hand"], ["2026-10-20", "2026-10-19", "2026-10-18"])

    def test_two_in_one_night(self):
        self.assertEqual(self.play([0, 0, 0]), [("2026-10-01", "auto")])

    def test_a_clock_that_was_wrong(self):
        """A Pi has no clock of its own that runs on without power. The running number tells which one is the newest."""
        self.play([400, 1, 2, 3])
        self.assertEqual(self.play([4])[0], ("2026-10-05", "auto"))
        self.make("hand")
        self.assertEqual(install.backups(self.root)[0]["kind"], "hand")
        self.assertEqual(self.newest().name[:4], "0006")

    def test_the_old_ones_go_with_every_new_one(self):
        self.base.mkdir(parents=True)
        for number in range(41, 46):
            (self.base / f"{number:04d}-20261001-120000-hand.tar.gz").write_text("x")
        self.make("hand")
        self.assertEqual([b["id"] for b in install.backups(self.root)], ["0046", "0045", "0044"])


class LockTest(Base):
    """The file that leaves the Pi."""

    def unlock(self, data: bytes, key: bytes) -> bytes:
        out = io.BytesIO()
        install.unlock_backup(io.BytesIO(data), key, out)
        return out.getvalue()

    def test_published_examples(self):
        """McGrew and Viega, „The Galois/Counter Mode of Operation“: test cases 13 to 16 (AES-256)."""
        key = bytes.fromhex("feffe9928665731c6d6a8f9467308308" * 2)
        nonce = bytes.fromhex("cafebabefacedbaddecaf888")
        plain = bytes.fromhex("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525"
                              "b16aedf5aa0de657ba637b391aafd255")
        locked = ("522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa8cb08e48590dbb3da7b08b1056828838"
                  "c5f61e6393ba7a0abcc9f662898015ad")
        head = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
        for k, n, h, p, c, t in ((bytes(32), bytes(12), b"", b"", "", "530f8afbc74536b9a963b4f1c4cb738b"),
                                 (bytes(32), bytes(12), b"", bytes(16), "cea7403d4d606b6e074ec5d3baf39d18",
                                  "d0d1c8a799996bf0265b98b5d48ab919"),
                                 (key, nonce, b"", plain, locked, "b094dac5d93471bdec1a502270e3cc6c"),
                                 (key, nonce, head, plain[:60], locked[:120], "76fc6ece0f4e1768cddf8853bb2d551b")):
            for piece in (7, 1 << 18):                      # also in several steps
                with mock.patch.object(install, "BACKUP_PIECE", piece):
                    out = io.BytesIO()
                    tag = install.aes_gcm(k, n, h, io.BytesIO(p), len(p), out)
                    self.assertEqual((out.getvalue().hex(), tag.hex()), (c, t))
                    back = io.BytesIO()
                    install.aes_gcm(k, n, h, io.BytesIO(out.getvalue()), len(p), back, tag)
                    self.assertEqual(back.getvalue(), p)
                    with self.assertRaises(ValueError):        # it got shorter meanwhile
                        install.aes_gcm(k, n, h, io.BytesIO(p), len(p) + 1, io.BytesIO())

    def test_no_password_no_file(self):
        status = self.ask("save")
        self.assertEqual((status["state"], status["backups"]), ("failed", []))
        self.assertIn("noch kein Passwort", status["message"])
        self.assertFalse((self.data / install.BACKUP_OUT).exists())

    def test_the_file_opens_with_the_password_only(self):
        key, status = self.set_password()
        self.assertEqual(status["password"]["kdf"], {**KDF, "salt": "ab" * 16})
        self.assertNotIn(key.hex(), (self.data / install.BACKUP_STATUS).read_text())
        self.assertEqual(oct((self.base / install.BACKUP_KEY).stat().st_mode & 0o777), "0o600")
        given = []
        with mock.patch.object(self.pi, "fchown", lambda fd, user=None: given.append(os.fstat(fd).st_ino)):
            status = self.ask("save")
        path = self.data / install.BACKUP_OUT
        self.assertIn(path.stat().st_ino, given)                     # the app's user may read it
        data = path.read_bytes()
        self.assertEqual((status["state"], status["size"], oct(path.stat().st_mode & 0o777)), ("done", len(data), "0o600"))
        for secret in (TOKEN, CAMERA, NETWORK, "Diele", "app/"):
            self.assertNotIn(secret.encode(), data)
        first, second, rest = data.split(b"\n", 2)
        about = json.loads(second)
        self.assertEqual(first, b"HoLiTherm-Sicherung 1")
        self.assertEqual(about["kdf"], {**KDF, "salt": "ab" * 16})
        # whoever has the file and the password needs nothing but the head: the key comes out of it again
        again = bytes.fromhex(password_key(PASSWORD, about["kdf"]))
        self.assertEqual(self.unlock(data, again), self.newest().read_bytes())
        with self.assertRaisesRegex(install.InstallError, "Passwort passt nicht"):
            self.unlock(data, bytes.fromhex(password_key("sommer im Garten", about["kdf"])))
        self.assertNotIn(".tmp", " ".join(p.name for p in self.data.iterdir()))

    def test_every_file_has_its_own_nonce(self):
        self.set_password()
        nonces = set()
        for _ in range(3):
            self.ask("save")
            nonces.add(json.loads((self.data / install.BACKUP_OUT).read_bytes().split(b"\n")[1])["nonce"])
        self.assertEqual(len(nonces), 3)

    def test_every_change_is_noticed(self):
        key, _ = self.set_password()
        self.ask("save")
        data = (self.data / install.BACKUP_OUT).read_bytes()
        body = data.index(b"\n", data.index(b"\n") + 1) + 1
        for at in (body, body + 5000 % (len(data) - body), len(data) - 17, len(data) - 1):   # the backup, the tag
            broken = bytearray(data)
            broken[at] ^= 1
            with self.assertRaisesRegex(install.InstallError, "beschädigt"):
                self.unlock(bytes(broken), key)
        for cut in (data[:-1], data[:body + 3], data[:body], data + b"x"):
            with self.assertRaisesRegex(install.InstallError, "beschädigt"):
                self.unlock(cut, key)
        with self.assertRaisesRegex(install.InstallError, "beschädigt"):    # the head is covered as well
            self.unlock(data.replace(b'"version"', b'"Version"', 1), key)
        for none in (b"", b"irgendwas\n", b"HoLiTherm-Sicherung 1\n", b"HoLiTherm-Sicherung 1\n{}\n", b"PK\x03\x04" + bytes(99),
                     data.replace(b"Sicherung 1", b"Sicherung x", 1)):
            with self.assertRaisesRegex(install.InstallError, "keine Sicherung"):
                self.unlock(none, key)
        with self.assertRaisesRegex(install.InstallError, "neueren Version"):
            self.unlock(data.replace(b"Sicherung 1", b"Sicherung 7", 1), key)

    def test_a_cipher_that_reckons_wrong_locks_nothing(self):
        self.set_password()
        for wrong in (mock.patch.object(install, "aes_gcm", return_value=bytes(16)),
                      mock.patch.object(install, "openssl", side_effect=OSError("libcrypto fehlt"))):
            with wrong:
                status = self.ask("save")
            self.assertEqual(status["state"], "failed")
            self.assertIn("nicht verschlüsseln", status["message"])
            self.assertFalse((self.data / install.BACKUP_OUT).exists())

    def test_a_file_that_does_not_open_again_is_not_given_out(self):
        self.set_password()
        with mock.patch.object(install, "unlock_backup", lambda source, key, target: target.write(b"anderes")):
            status = self.ask("save")
        self.assertIn("nicht wieder öffnen", status["message"])
        self.assertEqual([p.name for p in self.data.glob(f"*{install.BACKUP_OUT}*")], [])

    def test_another_password_needs_the_one_before(self):
        old, _ = self.set_password()
        kdf = {**KDF, "salt": "cd" * 16}
        for wrong in ({}, {"old": "00" * 64}, {"old": None}):
            status = self.ask("password", key="11" * 64, kdf=kdf, **wrong)
            self.assertEqual(status["state"], "failed", wrong)
            self.assertIn("bisherige Passwort", status["message"])
        self.assertEqual(install.backup_key(self.root)["key"], old.hex())
        self.set_password("ganz anders jetzt", "cd" * 16, old=old.hex())
        self.assertNotEqual(install.backup_key(self.root)["key"], old.hex())

    def test_a_forgotten_password(self):
        self.set_password()
        self.make()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(install.main(["--root", str(self.root), "--reset-backup-password"], self.pi), 0)
        status = json.loads((self.data / install.BACKUP_STATUS).read_text())   # the page knows it at once
        self.assertEqual((status["password"], len(status["backups"])), (None, 1))
        self.assertIsNone(self.ask("status")["password"])
        self.assertEqual(len(install.backups(self.root)), 1)      # the backups on the Pi need none
        self.set_password("ein neues Passwort")


class OrderTest(Base):
    """The app cannot order anything else."""

    def test_what_is_no_order(self):
        good = {"key": "11" * 64, "kdf": {**KDF, "salt": "ab" * 16}}
        for order in ("kein JSON", "[]", '{"action": "restore"}', '{"action": "make"}', '{"action": "make", "kind": "update"}',
                      '{"action": "make", "kind": "../x"}',
                      *(json.dumps({"action": "password", **good, **bad}) for bad in (
                          {"key": "11"}, {"key": None}, {"key": "ZZ" * 64}, {"kdf": None}, {"old": 5},
                          {"kdf": {**KDF, "salt": "xy"}},
                          {"kdf": {**good["kdf"], "n": 1 << 30}}, {"kdf": {**good["kdf"], "n": "9"}},
                          {"kdf": {**good["kdf"], "n": True}}, {"kdf": {**good["kdf"], "name": "md5"}},
                          {"kdf": {**good["kdf"], "x": 1}}))):
            (self.data / install.BACKUP_REQUEST).write_text(order)
            install.main(["--root", str(self.root), "--backup"], self.pi)
            status = json.loads((self.data / install.BACKUP_STATUS).read_text())
            self.assertEqual((status["state"], status["backups"], status["password"]), ("failed", [], None), order)
        self.assertFalse((self.base / install.BACKUP_KEY).exists())

    def test_no_order_nothing_happens(self):
        install.main(["--root", str(self.root), "--backup"], self.pi)
        self.assertFalse(self.base.exists() or (self.data / install.BACKUP_STATUS).exists())

    def test_an_order_with_a_key_is_gone_at_once(self):
        (self.data / install.BACKUP_REQUEST).write_text(json.dumps({"id": "0123abcd", "action": "make", "kind": "hand"}))
        with mock.patch.object(install, "make_backup", side_effect=RuntimeError("ein Fehler im Programm")):
            with self.assertRaises(RuntimeError):
                install.backup_from_app(install.parse_args(["--root", str(self.root), "--backup"]), self.pi)
        self.assertFalse((self.data / install.BACKUP_REQUEST).exists())
        status = json.loads((self.data / install.BACKUP_STATUS).read_text())
        self.assertEqual(status["state"], "failed")               # the app does not wait for ever
        self.assertIn("journalctl -u holitherm-sicherung", status["message"])


class InstallerTest(InstallBase):
    def test_what_a_fresh_install_sets_up(self):
        system, out = self.run_install()
        self.assertIn("Environment=HEIZAPP_BACKUP_DIR=/var/lib/holitherm\n", self.path(install.UNIT).read_text())
        self.assertIn("PathExists=/var/lib/holitherm/backup-request.json\n", self.path(install.BACKUP_PATH).read_text())
        unit = self.path(install.BACKUP_UNIT).read_text()
        for line in ("/opt/holitherm/current/install.py --backup\n", "StartLimitBurst=30\n",
                     "StateDirectory=holitherm-sicherung\n", "PrivateNetwork=yes\n", "ProtectSystem=strict\n", "ReadWritePaths=/var/lib/holitherm\n"):
            self.assertIn(line, unit)
        self.assertNotIn("{", unit + self.path(install.BACKUP_PATH).read_text())
        self.assertIn("systemctl enable --now holitherm-sicherung.path", [" ".join(c) for c in system.commands])
        self.assertFalse(self.path(install.BACKUP_DIR).exists())   # there was nothing to back up yet

    def test_a_backup_before_every_update(self):
        self.run_install()
        self.path(install.DATA_DIR + "/data").mkdir(parents=True, exist_ok=True)
        self.path(install.DATA_DIR + "/data/data.json").write_text('{"rooms": {}}')
        (self.src / "heizapp/__init__.py").write_text('__version__ = "1.2.4"\n')
        _, out = self.run_install()
        made = install.backups(self.root)
        self.assertEqual([b["kind"] for b in made], ["update"])
        self.assertIn("Sicherung angelegt", out)
        with tarfile.open(made[0]["path"], "r:gz") as tar:
            self.assertEqual(json.load(tar.extractfile("sicherung.json"))["version"], "1.2.3")   # of the version before
        self.path(install.DATA_DIR + "/data/data.json").write_text("kaputt")
        (self.src / "heizapp/__init__.py").write_text('__version__ = "1.2.5"\n')
        _, out = self.run_install()                                # no reason not to update
        self.assertIn("ließ sich keine Sicherung anlegen", out)
        self.assertEqual(install.release_info(self.path(install.APP_DIR) / "current")["version"], "1.2.5")
        self.assertEqual(len(install.backups(self.root)), 1)
        (self.src / "heizapp/__init__.py").write_text('__version__ = "1.2.6"\n')
        with mock.patch.object(install, "make_backup", side_effect=KeyError("ein Fehler im Programm")):
            self.run_install()                                     # nor is a mistake of ours: the update may be its cure
        self.assertEqual(install.release_info(self.path(install.APP_DIR) / "current")["version"], "1.2.6")

    def test_uninstall(self):
        self.run_install()
        install.write_root_secret(self.path(install.BACKUP_DIR) / install.BACKUP_KEY, "{}")
        for extra, stays in ((), True), (("--purge",), False):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(install.main(["--root", str(self.root), "--uninstall", *extra], install.DryRun()), 0)
            self.assertFalse(self.path(install.BACKUP_UNIT).exists() or self.path(install.BACKUP_PATH).exists())
            self.assertEqual(self.path(install.BACKUP_DIR).exists(), stays, extra)


class AppBase(Base):
    def setUp(self):
        super().setUp()
        for name in ("info", "warning", "exception"):
            patcher = mock.patch.object(backup.log, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service._clock_trusted = True
        self.backups = Backups(self.service, self.data, "a1b2c3d4", poll=0.005)

    def start_root(self) -> None:
        """The root service: runs the real install.py --backup whenever the app places an order."""
        stop, args = threading.Event(), install.parse_args(["--root", str(self.root), "--backup"])

        def service():
            while not stop.wait(0.005):
                if (self.data / install.BACKUP_REQUEST).exists():
                    install.backup_from_app(args, self.pi)

        thread = threading.Thread(target=service, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(stop.set)


class AppTest(AppBase):
    """heizapp.backup: the app's side, with the real root part behind it."""

    def test_by_hand(self):
        self.start_root()
        with mock.patch.object(self.service, "flush") as flush:
            answer = self.backups.make()
        flush.assert_called_once()                                  # the last minutes of the Verlauf, too
        self.assertEqual([b["kind"] for b in answer["backup"]["backups"]], ["hand"])
        self.assertEqual((answer["backup"]["busy"], answer["backup"]["failed"], answer["backup"]["password"]), (None, None, None))
        self.assertNotIn("backup_failed", self.service.store.data)

    def test_the_same_names_on_both_sides(self):
        self.assertEqual((backup.REQUEST, backup.STATUS, backup.FILE),
                         (install.BACKUP_REQUEST, install.BACKUP_STATUS, install.BACKUP_OUT))

    def test_the_password_becomes_a_key(self):
        self.start_root()
        with self.assertRaisesRegex(ActionError, "mindestens 10 Zeichen"):
            self.backups.set_password({"password": "  neunstell  "})
        for body in ({}, {"password": 5}, {"password": "x" * 201}):
            with self.assertRaises(ActionError):
                self.backups.set_password(body)
        self.backups.set_password({"password": f" {PASSWORD} "})     # phones put a space behind a word
        kept = install.backup_key(self.root)
        self.assertEqual(kept["key"], hashlib.scrypt(PASSWORD.encode(), salt=bytes.fromhex(kept["kdf"]["salt"]), n=KDF["n"],
                                                     r=KDF["r"], p=KDF["p"], dklen=64).hex())
        with self.assertRaisesRegex(ActionError, "auch das bisherige"):
            self.backups.set_password({"password": "Käse im Garten"})
        with self.assertRaisesRegex(ActionError, "stimmt nicht"):
            self.backups.set_password({"password": "Käse im Garten", "old": "geraten-geraten"})
        self.backups.set_password({"password": "Ka\u0308se im Garten", "old": PASSWORD})   # as a Mac writes an „ä“
        self.assertNotEqual(install.backup_key(self.root)["kdf"]["salt"], kept["kdf"]["salt"])
        self.backups.set_password({"password": PASSWORD, "old": "Käse im Garten"})
        said = str(self.info.mock_calls + self.warning.mock_calls + self.exception.mock_calls)
        self.assertNotIn(PASSWORD, said)
        self.assertNotIn(PASSWORD, json.dumps(self.service.store.data) + json.dumps(self.backups.view()))

    def test_the_real_key_takes_its_time(self):
        """A guess costs as much as the owner's try: 64 MB and a good while."""
        mock.patch.stopall()
        import importlib
        self.assertEqual(importlib.import_module("heizapp.backup").KDF, {"name": "scrypt", "n": 65536, "r": 8, "p": 2})

    def test_the_file_for_another_device(self):
        self.start_root()
        with self.assertRaisesRegex(ActionError, "zuerst ein Passwort"):
            self.backups.prepare()
        self.backups.set_password({"password": PASSWORD})
        ready = self.backups.prepare()
        self.assertRegex(ready["name"], r"^holitherm-sicherung-a1b2c3d4-\d{8}-\d{4}\.holitherm$")
        for wrong in ("0" * 16, ""):
            with self.assertRaises(ActionError) as caught:
                self.backups.download(wrong)
            self.assertEqual(caught.exception.status, 404)
        saved = self.backups.download(ready["id"])
        with saved.source as fh:
            data = fh.read()
        self.assertEqual((len(data), data[:21]), (ready["size"], b"HoLiTherm-Sicherung 1"))
        self.assertIsNone(self.backups.view()["saved"])
        saved.done()
        self.assertTrue(self.backups.view()["saved"])
        self.backups.look()
        self.assertTrue((self.data / backup.FILE).exists())        # a browser may fetch it twice …
        with mock.patch.object(backup, "KEEP", -1):
            with self.assertRaises(ActionError):
                self.backups.download(ready["id"])
            self.backups.look()
        self.assertFalse((self.data / backup.FILE).exists())       # … but it does not lie there for ever
        with self.assertRaises(ActionError):
            self.backups.download(ready["id"])

    def test_what_is_left_of_the_run_before(self):
        (self.data / backup.FILE).write_text("x")
        self.backups.start()
        self.backups.stop()
        self.assertFalse((self.data / backup.FILE).exists())

    def test_one_at_a_time(self):
        with self.backups._alone("make"):
            self.assertEqual(self.backups.view()["busy"], "make")
            with self.assertRaises(ActionError) as caught:
                self.backups.make()
            self.assertEqual(caught.exception.status, 409)
        self.assertNotIn("backup_failed", self.service.store.data)  # nothing is wrong
        self.assertIsNone(self.backups.view()["busy"])
        for action in ("status", "sticks"):                         # over in no time, and no backup: nothing for the page
            with self.backups._alone(action):
                self.assertIsNone(self.backups.view()["busy"], action)

    def test_nobody_answers(self):
        self.backups.root.pickup = 0.05
        with self.assertRaisesRegex(ActionError, "Der Dienst für die Sicherung reagiert nicht"):
            self.backups.make()
        self.assertFalse((self.data / backup.REQUEST).exists())      # taken back
        self.assertIn("reagiert nicht", self.backups.view()["failed"]["why"])

    def test_a_card_so_full_that_not_even_the_failure_can_be_saved(self):
        self.backups.root.pickup = 0.05
        with mock.patch.object(files, "write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaisesRegex(ActionError, "reagiert nicht"):       # the reason, not the trouble with saving it
                self.backups.make()
        self.assertIn("reagiert nicht", self.backups.view()["failed"]["why"])

    def test_without_the_installer(self):
        alone = Backups(self.service)
        alone.start()
        self.assertFalse(alone.view()["supported"])
        for call in (alone.make, alone.prepare, lambda: alone.set_password({"password": PASSWORD})):
            with self.assertRaisesRegex(ActionError, "Installationsbefehl"):
                call()
        self.assertNotIn("backup_failed", self.service.store.data)

    def test_a_status_that_makes_no_sense(self):
        for text in ("", "[]", '{"backups": 5, "password": "x"}',
                     '{"backups": [{"at": "gestern"}, {"at": "2026-12-26T03:10:00"}, 7], "password": {"kdf": 3, "since": "x"}}'):
            (self.data / backup.STATUS).write_text(text)
            view = self.backups.view()
            self.assertEqual((view["backups"], view["password"]), ([], None), text)


class NightTest(AppBase):
    """When the nightly one is due."""

    def at(self, text: str, newest: str | None = None, kind: str = "auto", up: float = 3600, trusted: bool = True) -> bool:
        now = datetime.fromisoformat(text).astimezone()

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz is None else now.astimezone(tz)

        listed = [{"id": "0001", "at": datetime.fromisoformat(newest).astimezone().isoformat(), "kind": kind}] if newest else []
        (self.data / backup.STATUS).write_text(json.dumps({"backups": listed}))
        self.backups._started = time.monotonic() - up
        with mock.patch.object(backup, "datetime", Clock), mock.patch.object(self.service, "clock_trusted", return_value=trusted):
            return self.backups._due()

    def test_when_it_is_due(self):
        self.assertFalse(self.at("2026-12-26 03:09", "2026-12-25 03:10:05"))
        self.assertTrue(self.at("2026-12-26 03:10", "2026-12-25 03:10:05"))
        self.assertFalse(self.at("2026-12-26 03:11", "2026-12-26 03:10:05"))
        self.assertTrue(self.at("2026-12-26 09:00", "2026-12-25 03:10:05"))        # the Pi was off at night
        self.assertFalse(self.at("2026-12-26 02:00", "2026-12-25 09:00:00"))
        self.assertTrue(self.at("2026-12-26 09:00"))                                # there is none yet
        self.assertTrue(self.at("2026-12-26 09:00", "2026-12-26 08:00:00", kind="hand"))   # one by hand is something else
        self.assertTrue(self.at("2026-12-26 09:00", "2029-01-01 03:10:05"))        # made when the clock was wrong

    def test_not_right_after_the_start(self):
        self.assertFalse(self.at("2026-12-26 09:00", up=backup.WARM_UP - 5))
        self.assertTrue(self.at("2026-12-26 09:00", up=backup.WARM_UP + 5))

    def test_a_clock_nobody_has_set(self):
        self.assertFalse(self.at("2026-12-26 09:00", trusted=False))
        self.assertTrue(self.at("2026-12-26 09:00", trusted=False, up=backup.TRUST + 5))   # a Pi without internet needs one, too

    def test_the_night(self):
        self.start_root()
        self.backups._started -= 3600
        self.backups.look()
        self.backups.look()
        self.assertEqual([b["kind"] for b in install.backups(self.root)], ["auto"])

    def test_it_fails_for_days(self):
        self.start_root()
        self.backups._started -= 3600
        with mock.patch.object(install, "free_mb", return_value=80):
            self.backups.look()
            tries = self.warning.call_count
            self.backups.look()                                       # not again before an hour has passed
            self.assertEqual((tries, self.warning.call_count), (1, 1))
            self.backups._next = 0.0
            self.backups.look()
            self.assertEqual(self.warning.call_count, 2)
        since = self.service.store.data["backup_failed"]["since"]
        self.assertAlmostEqual(since, time.time(), delta=30)
        self.assertIn("80 MB frei", self.backups.view()["failed"]["why"])
        self.assertEqual(self.service.state()["notices"], [])       # one bad night is no reason to worry anyone
        with self.service.store.edit() as d:
            d["backup_failed"]["since"] -= 3 * 86400 + 60
        notice = self.service.state()["notices"][0]
        self.assertEqual(notice["id"], "sicherung")
        self.assertRegex(notice["text"], r"^Seit dem \d\d\.\d\d\. klappt die nächtliche Sicherung nicht: .*80 MB frei")
        self.service.notice_ok("sicherung")
        self.backups._next = 0.0
        with mock.patch.object(install, "free_mb", return_value=70):
            self.backups.look()
        self.assertEqual(self.service.state()["notices"], [])       # it was read
        self.assertLess(self.service.store.data["backup_failed"]["since"], time.time() - 3 * 86400)   # still the first night
        self.assertIn("70 MB frei", self.backups.view()["failed"]["why"])                              # with the reason of today
        self.backups._next = 0.0
        self.backups.look()
        self.assertNotIn("backup_failed", self.service.store.data)
        with self.assertRaises(ActionError):
            self.service.notice_ok("sicherung")

    def test_an_error_in_the_program_does_not_end_the_watch(self):
        waits = iter([False, False, False, True])
        self.backups._halt = mock.Mock(wait=lambda seconds: next(waits))
        with mock.patch.object(self.backups, "order") as order, \
                mock.patch.object(self.backups, "look", side_effect=ValueError) as look:
            self.backups._watch()
        self.assertEqual((look.call_count, self.exception.call_count), (2, 2))
        order.assert_called_once_with("status")                     # which ones there are: an update has made one, perhaps
        self.assertGreater(self.backups._next, time.monotonic() + backup.AGAIN - 60)


class ApiTest(AppBase):
    def setUp(self):
        super().setUp()
        self.start_root()
        support = Support(self.service, backups=self.backups)
        self.server = make_server(self.service, "127.0.0.1", 0, support=support, backups=self.backups)
        self.support = support
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method: str, path: str, body=None):
        request = urllib.request.Request(self.url + path, method=method, data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as res:
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.headers, exc.read()

    def test_from_the_password_to_the_file(self):
        self.assertEqual(self.call("PUT", "/api/backup/password", {"password": PASSWORD})[0], 200)
        self.assertEqual(self.call("POST", "/api/backup/make")[0], 200)
        ready = json.loads(self.call("POST", "/api/backup/prepare")[2])
        with mock.patch("shutil.copyfileobj", wraps=install.shutil.copyfileobj) as copy:
            status, headers, data = self.call("GET", f"/api/backup/{ready['id']}")
        self.assertEqual(copy.call_count, 1)                          # in pieces
        self.assertEqual((status, headers["Content-Length"], len(data)), (200, str(ready["size"]), ready["size"]))
        self.assertEqual(headers["Content-Disposition"], f'attachment; filename="{ready["name"]}"')
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        view = json.loads(self.call("GET", "/api/state")[2])["backup"]
        self.assertEqual(len(view["backups"]), 2)
        self.assertTrue(view["password"] and view["saved"])
        self.assertNotIn("kdf", json.dumps(view))
        self.assertEqual(self.call("GET", "/api/backup/0000000000000000")[0], 404)

    def test_only_with_the_pin(self):
        self.assertEqual(self.call("PUT", "/api/setup/pin", {"pin": "4711"})[0], 200)
        for method, path in (("POST", "/api/backup/make"), ("PUT", "/api/backup/password"), ("POST", "/api/backup/prepare"),
                             ("GET", "/api/backup/0000000000000000")):
            self.assertEqual(self.call(method, path, {} if method != "GET" else None)[0], 403, path)

    def test_a_full_card_is_named(self):
        for error, said in ((OSError(errno.ENOSPC, "No space left on device"), "kein Platz mehr"),
                            (OSError(errno.EIO, "I/O error"), "interner Fehler")):
            with mock.patch.object(files, "write", side_effect=error), self.assertLogs("heizapp.server", "ERROR"):
                status, _, answer = self.call("POST", "/api/rooms", {"name": "Bad"})
            self.assertEqual(status, 500)
            self.assertIn(said, json.loads(answer)["error"])

    def test_a_browser_that_gives_up_has_saved_nothing(self):
        self.backups.set_password({"password": PASSWORD})
        ready = self.backups.prepare()
        with mock.patch("shutil.copyfileobj", side_effect=ConnectionResetError):
            with self.assertRaises(Exception):
                self.call("GET", f"/api/backup/{ready['id']}")
        self.assertIsNone(self.backups.view()["saved"])

    def test_the_protocol_says_how_it_stands(self):
        line = lambda: next(x for x in self.support._overview(datetime.now().astimezone(), None).splitlines()  # noqa: E731
                            if x.startswith("Sicherungen:"))
        self.assertIn("0 auf dem Pi · kein Passwort · noch nirgends sonst gespeichert", line())
        self.backups.set_password({"password": PASSWORD})
        self.backups.make()
        self.assertRegex(line(), r"1 auf dem Pi, die neueste vom \d\d\.\d\d\. \d\d:\d\d · Passwort gesetzt")
        with mock.patch.object(install, "free_mb", return_value=10), self.assertRaises(ActionError):
            self.backups.make()
        self.assertRegex(line(), r"SEIT \d\d\.\d\d\. \d\d:\d\d KLAPPT KEINE: .*Platz")


class SystemProtocolTest(Base):
    def test_the_key_is_hidden_and_the_overview_counts(self):
        key, _ = self.set_password()
        self.make()
        folder = os.open(self.data, os.O_RDONLY)
        try:
            self.assertIn(key.hex(), install.known_secrets(self.root, folder))
        finally:
            os.close(folder)
        text = "\n".join(install.system_overview(self.pi, self.root))
        self.assertRegex(text, r"Sicherungen: +1, die neueste vom \d\d\.\d\d\.\d{4} \d\d:\d\d \(auto, \d+ KB\)")


class RootJobTest(unittest.TestCase):
    """heizapp.dienst alone: an answer to an earlier order is none to this one."""

    def test_only_the_answer_to_this_order_counts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            job = dienst.RootJob(tmp, "x-request.json", "x-status.json", "den Test", poll=0.005)
            Path(tmp, "x-status.json").write_text(json.dumps({"id": "alt", "state": "done"}))
            order, modes = Path(tmp, "x-request.json"), []
            job.answer = 5

            def pick_up():
                while not order.exists():
                    time.sleep(0.005)
                modes.append(oct(order.stat().st_mode & 0o777))
                order.unlink()

            thread, start = threading.Thread(target=pick_up), time.monotonic()
            thread.start()
            with self.assertRaisesRegex(ActionError, "Der Dienst für den Test hat nicht rechtzeitig geantwortet"):
                job.order("make", 0.1)
            thread.join(5)
            self.assertLess(time.monotonic() - start, 4)
            self.assertEqual(modes, ["0o600"])                        # it may hold a key


if __name__ == "__main__":
    unittest.main()
