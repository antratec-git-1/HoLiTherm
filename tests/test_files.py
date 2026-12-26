"""Tests for „Sicher speichern“ (heizapp.files): after a power cut every file is whole – and for what the app does when one
was damaged anyway (heizapp.store, the notice on the start page).

A power cut cannot be played here. What is checked: the order in which the disk is told things, the traces a power cut
leaves behind (an empty file, zeros, half a line), and a full disk.
"""
from __future__ import annotations

import errno
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from heizapp import energy, files, history  # noqa: E402
from heizapp.service import ActionError, Service  # noqa: E402
from heizapp.store import ConfigError, DataStore, load_config  # noqa: E402

BERLIN = ZoneInfo("Europe/Berlin")
FULL = OSError(errno.ENOSPC, "No space left on device")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.path = self.tmp / "data.json"
        # what is wrong with a file goes to the protocol – not onto this console
        for name in ("error", "warning"):
            patcher = mock.patch.object(files.log, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def names(self) -> list[str]:
        return sorted(p.name for p in self.tmp.iterdir())


class WriteTest(Base):
    def test_the_content_is_on_the_disk_before_the_name(self):
        self.path.write_text("alt")
        told, fsync, replace, link = [], os.fsync, os.replace, os.link

        def on_disk(fd):
            told.append("folder" if stat.S_ISDIR(os.fstat(fd).st_mode) else "content")
            fsync(fd)

        def named(a, b):
            told.append(f"name {Path(b).name}")
            replace(a, b)

        def second(a, b):
            told.append("second name")
            link(a, b)

        with mock.patch("os.fsync", on_disk), mock.patch("os.replace", named), mock.patch("os.link", second):
            files.write(self.path, "neu", before=True)
        self.assertEqual(told, ["content", "second name", "name data.json.vorher", "name data.json", "folder"])
        self.assertEqual((self.path.read_text(), Path(f"{self.path}.vorher").read_text()), ("neu", "alt"))
        self.assertEqual(self.names(), ["data.json", "data.json.vorher"])
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o600")

    def test_a_disk_that_fails_leaves_the_file_as_it_was(self):
        files.write(self.path, "alt")
        for what in ("fsync", "replace"):
            with mock.patch(f"os.{what}", side_effect=FULL), self.assertRaises(OSError):
                files.write(self.path, "neu")
            self.assertEqual((self.path.read_text(), self.names()), ("alt", ["data.json"]), what)

    def test_the_version_before(self):
        before = Path(f"{self.path}.vorher")
        files.write(self.path, "eins", before=True)
        self.assertFalse(before.exists())          # the first one replaces nothing
        for text, old in (("zwei", "eins"), ("drei", "zwei")):
            files.write(self.path, text, before=True)
            self.assertEqual((self.path.read_text(), before.read_text()), (text, old))
        with mock.patch("os.link", side_effect=OSError(errno.EPERM, "no links here")):   # e.g. a stick with exFAT
            files.write(self.path, "vier", before=True)
        self.assertEqual((self.path.read_text(), before.read_text()), ("vier", "drei"))
        self.assertEqual(self.names(), ["data.json", "data.json.vorher"])

    def test_the_power_goes_between_the_two_names(self):
        files.write(self.path, "eins", before=True)
        files.write(self.path, "zwei", before=True)
        replace = os.replace
        with mock.patch("os.replace", lambda a, b: replace(a, b) if b.endswith(".vorher") else (_ for _ in ()).throw(FULL)):
            with self.assertRaises(OSError):
                files.write(self.path, "drei", before=True)
        self.assertEqual((self.path.read_text(), Path(f"{self.path}.vorher").read_text()), ("zwei", "zwei"))
        files.write(self.path, "drei", before=True)          # both names meant one file: nothing is left lying about
        self.assertEqual((self.path.read_text(), Path(f"{self.path}.vorher").read_text()), ("drei", "zwei"))
        self.assertEqual(self.names(), ["data.json", "data.json.vorher"])

    def test_new_files_without_a_name_go_at_the_start(self):
        for name in (".data.json.0123abcd.tmp", ".heizungen.conf.0123abcd.tmp", "data.json", ".wifi-request.json.x.tmp", "x.tmp"):
            (self.tmp / name).write_text("x")
        files.tidy(self.tmp, "heizungen.conf")
        self.assertIn(".data.json.0123abcd.tmp", self.names())
        self.assertNotIn(".heizungen.conf.0123abcd.tmp", self.names())
        files.tidy(self.tmp)
        self.assertEqual(self.names(), [".wifi-request.json.x.tmp", "data.json", "x.tmp"])
        files.tidy(self.tmp / "gibt es nicht")


class LoadTest(Base):
    def test_whole_missing_damaged(self):
        self.assertEqual(files.load(self.path, json.loads), (None, None))      # there is none yet: nothing is wrong
        files.write(self.path, '{"a": 1}', before=True)
        self.assertEqual(files.load(self.path, json.loads), ({"a": 1}, None))
        files.write(self.path, '{"a": 2}', before=True)
        for damaged in (b"", b"\0" * 40, b'{"a": 2', b"\xff\xfe"):
            self.path.write_bytes(damaged)
            self.assertEqual(files.load(self.path, json.loads), ({"a": 1}, "vorher"), damaged)
            self.assertEqual(Path(f"{self.path}.kaputt").read_bytes(), damaged)   # put aside, to look for the cause
            self.assertFalse(self.path.exists())     # … so that the next write() does not keep it as the version before
        self.assertEqual(files.load(self.path, json.loads), ({"a": 1}, "vorher"))   # only the version before is left
        Path(f"{self.path}.vorher").write_bytes(b"")
        self.assertEqual(files.load(self.path, json.loads), (None, "nichts"))

    @unittest.skipIf(os.geteuid() == 0, "root may read everything")
    def test_a_file_the_app_may_not_read_is_not_damaged(self):
        files.write(self.path, "{}", before=True)
        files.write(self.path, "{}", before=True)
        self.path.chmod(0)
        with self.assertRaises(PermissionError):
            files.load(self.path, json.loads)
        self.path.chmod(0o600)
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(IsADirectoryError):
            files.load(self.path, json.loads)
        self.assertEqual(self.names(), ["data.json", "data.json.vorher"])


class AppendTest(Base):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "2026-12.csv"

    def test_the_head_only_once(self):
        self.path.write_text("")       # a power cut right after it was made
        for line in ("1,a\r\n", "2,b\r\n"):
            files.append(self.path, line, head="t,id\r\n")
        self.assertEqual(self.path.read_bytes(), b"t,id\r\n1,a\r\n2,b\r\n")

    def test_a_torn_line_spoils_no_other(self):
        self.path.write_text("t,id\n1,a\n2,")
        files.append(self.path, files.table([(3, "c"), (4, None)]), head="t,id\n")
        self.assertEqual(list(files.rows(self.path)), [["t", "id"], ["1", "a"], ["2", ""], ["3", "c"], ["4", ""]])

    def test_a_new_file_is_on_the_disk_with_its_name(self):
        told, fsync = [], os.fsync

        def on_disk(fd):
            told.append("folder" if stat.S_ISDIR(os.fstat(fd).st_mode) else "content")
            fsync(fd)

        with mock.patch("os.fsync", on_disk):
            files.append(self.path, "1,a\n")
            files.append(self.path, "2,b\n")
        self.assertEqual(told, ["content", "folder", "content"])

    def test_a_line_that_is_no_text(self):
        self.path.write_bytes(b"t,id\n1,a\n\xff\xfe,b\n3,c\n")
        self.assertEqual([row for row in files.rows(self.path) if row[0].isdigit()], [["1", "a"], ["3", "c"]])

    def test_zeros_spoil_only_their_line(self):
        self.path.write_bytes(b"t,id\n1,a\n" + b"\0" * 30 + b"\n3,c\n")
        self.assertEqual(list(files.rows(self.path)), [["t", "id"], ["1", "a"], ["3", "c"]])

    def test_a_line_that_is_no_table(self):
        with open(self.path, "w") as fh:
            fh.write('1,a\n2,"' + "x" * 200000 + '"\n3,c\n')     # longer than Python's csv takes
        self.assertEqual(list(files.rows(self.path)), [["1", "a"], ["3", "c"]])

    def test_a_full_disk_leaves_nothing_of_it(self):
        self.path.write_text("1,a\n")
        real = open

        class Full:
            """A file on a disk with room for five more bytes."""

            def __init__(self, *args, **kwargs):
                self.fh, self.room = real(*args, **kwargs), 5

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.fh.close()

            def __getattr__(self, name):
                return getattr(self.fh, name)

            def write(self, data):
                if not self.room:
                    raise FULL
                count = self.fh.write(bytes(data)[:self.room])
                self.room -= count
                return count

        with mock.patch.object(files, "open", Full, create=True), self.assertRaises(OSError):
            files.append(self.path, "2,b\n3,c\n")
        self.assertEqual(self.path.read_text(), "1,a\n")
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "I/O error")), self.assertRaises(OSError):
            files.append(self.path, "2,b\n3,c\n")
        self.assertEqual(self.path.read_text(), "1,a\n")
        files.append(self.path, "2,b\n3,c\n")
        self.assertEqual(self.path.read_text(), "1,a\n2,b\n3,c\n")


class RecordingTest(Base):
    """The Verlauf and „Strom“ count nothing twice when only a part of it can be saved."""

    def test_the_meter_marks_cannot_be_saved(self):
        t0 = datetime(2026, 12, 5, 10, tzinfo=BERLIN).timestamp()
        rec = energy.PlugEnergy(str(self.tmp / "energy"), BERLIN, clock=lambda: 0.0)
        for t, wh in ((t0, 100.0), (t0 + 900, 400.0), (t0 + 960, 401.0)):
            rec.sample(t, [{"id": "plug-a", "at": t, "wh": wh, "w": 1200.0, "raum": None, "heizung": None}])
        with mock.patch.object(files, "write", side_effect=FULL), self.assertLogs("heizapp.energy", "WARNING"):
            rec.flush()                                # the quarter hour is in its file, the marks are not
        with self.assertLogs("heizapp.energy", "INFO"):
            rec.flush()
        rows = [row for row in files.rows(self.tmp / "energy/2026-12.csv") if row[0].isdigit()]
        self.assertEqual(len(rows), 1, rows)
        again = energy.PlugEnergy(str(self.tmp / "energy"), BERLIN, clock=lambda: 0.0)
        self.assertEqual(sum(r["wh"] for r in again.rows_between(date(2026, 12, 5), date(2026, 12, 5))["plug-a"].values()), 300.0)

    def test_the_second_month_does_not_fit(self):
        h = history.History(str(self.tmp / "history"), BERLIN, clock=lambda: 0.0)
        new_year = datetime(2027, 1, 1, tzinfo=BERLIN).timestamp()
        for k in range(-60, 61):                      # ten minutes before and after midnight
            h.sample(new_year + 10 * k, [{"id": "h1", "ist": 200, "soll": 210, "heizt": True, "modus": "auto", "fenster": False,
                                          "raum": "r1"}], [])
        append = files.append

        def no_january(path, *args, **kwargs):
            if "2027" in str(path):
                raise FULL
            append(path, *args, **kwargs)

        with mock.patch.object(files, "append", no_january), self.assertLogs("heizapp.history", "WARNING"):
            h.flush()
        h.flush()
        for month in ("2026-12", "2027-01"):
            times = [row[0] for row in files.rows(self.tmp / f"history/{month}.csv") if row[0].isdigit()]
            self.assertEqual(len(times), len(set(times)), month)
            self.assertTrue(times, month)


class StoreTest(Base):
    def test_a_damaged_file_does_not_stop_the_app(self):
        store = DataStore(str(self.path))
        for name in ("Diele", "Bad"):
            with store.edit() as d:
                d["rooms"]["r1"] = {"name": name}
        (self.tmp / ".data.json.0123abcd.tmp").write_text('{"rooms"')
        self.path.write_bytes(b"\0" * 300)
        again = DataStore(str(self.path))
        self.assertEqual(again.data["rooms"], {"r1": {"name": "Diele"}})           # only the last change is missing
        self.assertEqual(again.data["damaged"]["settings"]["left"], "vorher")
        self.assertEqual(json.loads(self.path.read_text())["rooms"], {"r1": {"name": "Diele"}})   # whole again at once
        self.assertEqual(self.names(), ["data.json", "data.json.kaputt", "data.json.vorher"])
        self.assertEqual(json.loads(Path(f"{self.path}.vorher").read_text())["rooms"], {"r1": {"name": "Diele"}})
        for name in ("data.json", "data.json.vorher"):
            (self.tmp / name).write_text("[]")                                    # JSON, but not ours
        empty = DataStore(str(self.path))
        self.assertEqual((empty.data["rooms"], empty.data["damaged"]["settings"]["left"]), ({}, "nichts"))

    def test_who_only_reads_does_not_wait_for_the_disk(self):
        store = DataStore(str(self.path))
        writing, go_on, write = threading.Event(), threading.Event(), files.write

        def slow(*args, **kwargs):
            writing.set()
            go_on.wait(5)
            write(*args, **kwargs)

        def change():
            with store.edit() as d:
                d["rooms"]["r1"] = {"name": "Diele"}

        with mock.patch.object(files, "write", slow):
            thread = threading.Thread(target=change)
            thread.start()
            self.assertTrue(writing.wait(5))
            got = []
            reader = threading.Thread(target=lambda: got.append(store.snapshot()["rooms"]))
            reader.start()
            reader.join(2)
            self.assertEqual(got, [{"r1": {"name": "Diele"}}])
            self.assertTrue(thread.is_alive())             # who changes something does: then it is on the disk
            go_on.set()
            thread.join(5)
        self.assertEqual(json.loads(self.path.read_text())["rooms"], {"r1": {"name": "Diele"}})

    def test_a_later_change_is_never_overwritten_by_an_earlier_one(self):
        store = DataStore(str(self.path))
        store._save(2, '{"rooms": {"neu": {}}}')            # was quicker at the disk
        store._save(1, '{"rooms": {"alt": {}}}')
        self.assertEqual(json.loads(self.path.read_text()), {"rooms": {"neu": {}}})

    def test_the_list_of_the_heaters(self):
        conf = str(self.tmp / "heizungen.conf")
        with self.assertRaises(ConfigError):
            load_config(conf)
        Path(conf).write_text("")                            # made by hand, still empty
        self.assertEqual(load_config(conf), ([], None))
        files.write(conf, "192.168.1.10 EINS\n", before=True)
        files.write(conf, "192.168.1.10 EINS\n192.168.1.11 ZWEI\n", before=True)
        self.assertEqual([len(load_config(conf)[0]), load_config(conf)[1]], [2, None])
        Path(conf).write_text("")                            # the app never leaves it empty: a power cut did
        entries, trouble = load_config(conf)
        self.assertEqual(([(e.host, e.token) for e in entries], trouble), ([("192.168.1.10", "EINS")], "vorher"))
        os.unlink(conf)                                       # gone altogether: the version before is still there
        self.assertEqual([load_config(conf)[1], load_config(conf)[0][0].token], ["vorher", "EINS"])
        self.assertEqual([e.token for e in load_config(conf)[0]], ["EINS"])   # there is a whole file again …
        self.assertIsNone(load_config(conf)[1])               # … and the next start finds nothing wrong
        Path(conf).write_text("192.168.1.10 EINS zuviel\n")   # a mistake of someone who edited it: said, not repaired
        with self.assertRaisesRegex(ConfigError, "Zeile 1"):
            load_config(conf)

    def test_nothing_is_left_of_the_list(self):
        """Then the app starts without a heater – and it starts the next time as well."""
        conf = str(self.tmp / "heizungen.conf")
        for _ in range(2):
            files.write(conf, "192.168.1.10 EINS\n", before=True)
        for name in (conf, conf + ".vorher"):
            Path(name).write_bytes(b"\0" * 20)
        self.assertEqual(load_config(conf), ([], "nichts"))
        self.assertEqual(load_config(conf), ([], None))

    def test_a_full_disk_at_the_start(self):
        conf = self.tmp / "heizungen.conf"
        for text in ("192.168.1.10 EINS\n", "192.168.1.10 ZWEI\n"):
            files.write(conf, text, before=True)
        store = DataStore(str(self.path))
        for name in ("Diele", "Bad"):
            with store.edit() as d:
                d["rooms"]["r1"] = {"name": name, "heaters": [], "plan": None}
        conf.write_text("")
        self.path.write_text("")
        with mock.patch.object(files, "write", side_effect=FULL):
            service = Service(str(conf), str(self.path), poll_interval=3600)
        self.assertEqual([e.cfg.token for e in service.entries], ["EINS"])
        self.assertEqual(service.store.data["rooms"]["r1"]["name"], "Diele")
        self.assertEqual(len(service.state()["notices"]), 2)

    def test_the_start_page_says_so_until_ok(self):
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        service = Service(str(conf), str(self.path), poll_interval=3600)
        for text in ("# eins\n", "# zwei\n"):
            files.write(conf, text, before=True)
        for name in ("Diele", "Bad"):
            with service.store.edit() as d:
                d["rooms"]["r1"] = {"name": name, "heaters": [], "plan": None}
        self.assertEqual(service.state()["notices"], [])
        conf.write_bytes(b"\0\0")
        self.path.write_text("")
        service = Service(str(conf), str(self.path), poll_interval=3600)
        self.assertEqual(self.error.call_count, 2)              # the protocol says it, too
        notices = service.state()["notices"]
        self.assertEqual([n["id"] for n in notices], ["kaputt-settings", "kaputt-heaters"])
        self.assertIn("Jetzt gilt die Fassung davor", notices[0]["text"])
        self.assertIn("heizungen.conf", notices[1]["text"])
        for n in notices:
            service.notice_ok(n["id"])
            with self.assertRaises(ActionError):
                service.notice_ok(n["id"])
        self.assertEqual(Service(str(conf), str(self.path), poll_interval=3600).state()["notices"], [])

    def test_new_files_without_a_name_go_when_the_app_starts(self):
        (self.tmp / "data").mkdir()
        for name in ("heizungen.conf", ".heizungen.conf.0123abcd.tmp", ".wifi-request.json.0123abcd.tmp",
                     "data/.data.json.0123abcd.tmp"):
            (self.tmp / name).write_text("")
        Service(str(self.tmp / "heizungen.conf"), str(self.tmp / "data/data.json"), poll_interval=3600)
        self.assertEqual(self.names(), [".wifi-request.json.0123abcd.tmp", "data", "heizungen.conf"])   # that one is not its own
        self.assertEqual(list((self.tmp / "data").iterdir()), [])

    def test_the_app_keeps_the_list_before(self):
        conf = self.tmp / "heizungen.conf"
        conf.write_text("192.168.1.10 EINS\n")
        service = Service(str(conf), str(self.path), poll_interval=3600)
        service.entries = []
        service._save_config()
        self.assertEqual((self.tmp / "heizungen.conf.vorher").read_text(), "192.168.1.10 EINS\n")
        self.assertEqual(oct(conf.stat().st_mode & 0o777), "0o600")


class StopTest(Base):
    """The app ends (an update, a restart): what it knows goes to the disk, and nobody reads of an error that is none."""

    def setUp(self):
        super().setUp()
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.path), poll_interval=0)

    def test_the_last_minutes(self):
        with mock.patch.object(self.service.history, "flush") as verlauf, \
                mock.patch.object(self.service.energy, "flush") as strom, \
                mock.patch.object(self.service.cycles, "flush") as runs:
            self.service.stop()
        self.assertEqual((verlauf.call_count, strom.call_count, runs.call_count), (1, 1, 1))

    def test_an_error_in_the_last_round(self):
        for ends, said in ((False, 1), (True, 0)):
            self.service._stop.clear()
            rounds = []

            def poll_all(full=False):
                rounds.append(full)
                if len(rounds) == 2:              # the first one is the start
                    if ends:
                        self.service._stop.set()
                    raise RuntimeError("cannot schedule new futures after shutdown")
                if len(rounds) == 3:
                    self.service._stop.set()

            with mock.patch.object(self.service, "poll_all", poll_all), mock.patch("heizapp.service.log.exception") as exception:
                self.service._run()
            self.assertEqual(exception.call_count, said, ends)

    def test_an_error_at_the_plugs(self):
        with self.service.store.edit() as d:
            d["plugs"]["shelly-1"] = {"host": "127.0.0.1", "wifi": True}
        for ends, said in ((False, 1), (True, 0)):
            self.service._wifi_failed = False
            (self.service._stop.set if ends else self.service._stop.clear)()
            with mock.patch.object(self.service, "_read_wifi_plug", side_effect=RuntimeError), \
                    mock.patch("heizapp.service.log.exception") as exception:
                self.assertEqual(self.service._read_wifi_plugs(), set())
            self.assertEqual(exception.call_count, said, ends)


if __name__ == "__main__":
    unittest.main()
