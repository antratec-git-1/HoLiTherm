"""Tests for the „Ruhe-Vergleich“ (heizapp.ruhe, ab 0.5.42): what counts of a day, its three numbers, reading several days at
once (heizapp.history) and what the page gets.

Only simulated: made-up days, and thermostats as tests/fake_mqtt.py plays them.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_korrektur  # noqa: E402
from heizapp import files, history, ruhe  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import ActionError  # noqa: E402
from test_korrektur import SONOFF, W600  # noqa: E402

BERLIN = ZoneInfo("Europe/Berlin")


def made(show, start: float = 0, end: float = 24) -> dict[int, dict]:
    """The entries of a made-up day, t in seconds from midnight: show(o'clock) says what is different from 21 °C, set and
    measured, with the valve 10 % open."""
    return {t: {"t": t, "id": "x", "ist": 210, "soll": 210, "heizt": 0, "fenster": 0, "da": 300, "feuchte": None,
                "ventil": 10, **(show(t / 3600) or {})} for t in range(round(start * 3600), round(end * 3600), 300)}


def day(show, w600: bool = False, **span) -> dict | None:
    return ruhe.day(made(show, **span), ruhe.FROM * 3600, ruhe.UNTIL * 3600, w600)


class DayTest(unittest.TestCase):
    """What one thermostat gets for one day."""

    def test_an_even_day(self):
        """Warm at 6 already: from 8 o'clock on it counts, until 22. The night is not looked at, whatever the valve does there."""
        self.assertEqual(day(lambda h: {} if 6 <= h < 22 else {"ventil": round(h * 12) % 2 * 100, "ist": 150}),
                         {"hours": 14.0, "changes": 0, "way": 0, "off_by": 0.0})

    def test_closed_and_open_again(self):
        """Every hour the other way, from 5 % to closed and back: 13 times between 8 and 22 o'clock."""
        self.assertEqual(day(lambda h: {"ventil": 5 if int(h) % 2 else 0, "ist": 214}),
                         {"hours": 14.0, "changes": 13, "way": 65, "off_by": 0.4})
        self.assertEqual(day(lambda h: {"ventil": 5 if int(h) % 2 else 3})["changes"], 0)   # less open is not closed
        self.assertEqual(day(lambda h: {"ventil": 3 if int(h) % 2 else 2})["changes"], 13)   # 2 % is like closed

    def test_the_morning_and_the_evening_do_not_count(self):
        """At 6 it is set higher and is warm at 8, with the valve fully open; then it is a little too warm and the valve closed
        until 9. All that is the heating up. At 21 it is set lower: from then on nothing counts."""
        def show(h):
            if h < 6:
                return {"soll": 170, "ist": 190, "ventil": 0}
            if h < 8:
                return {"ist": 190 + int((h - 6) * 10), "ventil": 100}
            return {"ist": 215, "ventil": 0} if h < 9 else {} if h < 21 else {"soll": 170, "ist": 200, "ventil": 0}
        self.assertEqual(day(show), {"hours": 11.2, "changes": 0, "way": 0, "off_by": 0.0})   # 20,7 °C at a quarter to 8

    def test_a_little_too_warm_all_day(self):
        """0,9 °C is warm, too. 1 °C and more is not its doing: set lower, or the sun – until it is less."""
        self.assertEqual(day(lambda h: {"ist": 219}), {"hours": 14.0, "changes": 0, "way": 0, "off_by": 0.9})
        self.assertIsNone(day(lambda h: {"ist": 220, "ventil": 0}))
        self.assertEqual(day(lambda h: {"ist": 220 if h < 10 else 212})["hours"], 10.0)
        sunny = day(lambda h: {"ist": 225, "ventil": 0} if 12 <= h < 16 else {})   # once it counts, everything does
        self.assertEqual((sunny["hours"], sunny["changes"], sunny["off_by"]), (14.0, 2, 0.4))

    def test_one_that_does_not_get_warm(self):
        """2 °C too cold all day with an open valve: from 10 o'clock on it counts – that is what the comparison is for."""
        self.assertEqual(day(lambda h: {"ist": 190, "ventil": 100}), {"hours": 12.0, "changes": 0, "way": 0, "off_by": 2.0})

    def test_cooling_down_does_not_count(self):
        """Set 3 °C lower at noon: it takes until 17 o'clock to get so cool, and the valve is closed. That is as it should be."""
        cooling = day(lambda h: {} if h < 12 else {"soll": 180, "ist": max(180, 210 - int((h - 12) * 6)),
                                                   "ventil": 0 if h < 17 else 5})
        self.assertEqual(cooling, {"hours": 8.5, "changes": 0, "way": 0, "off_by": 0.0})   # 8 to 12, and from half past 17 on
        never = day(lambda h: {} if h < 12 else {"soll": 180, "ventil": 0})
        self.assertEqual((never["hours"], never["changes"]), (4.0, 0))

    def test_an_open_window_does_not_count(self):
        """Half an hour of fresh air at noon: the valve closes and opens again as it should. Two hours later it counts again."""
        aired = day(lambda h: {"fenster": 300, "ventil": 0, "ist": 200} if 12 <= h < 12.5 else {})
        self.assertEqual(aired, {"hours": 11.5, "changes": 0, "way": 0, "off_by": 0.0})

    def test_switched_off(self):
        """It stays closed though it is 1 °C too cold: nothing counts – but one entry like that is only just before it heats."""
        self.assertIsNone(day(lambda h: {"ist": 180, "ventil": 0}))
        later = day(lambda h: {} if h < 14 else {"ist": 190, "ventil": 0})
        self.assertEqual((later["hours"], later["changes"]), (6.2, 1))   # until the third entry in a row
        heats = day(lambda h: {"ist": 200, "ventil": 0} if 12 <= h < 12.15 else {"ventil": 100} if 12.15 <= h < 12.5 else {})
        self.assertEqual((heats["hours"], heats["changes"], heats["way"]), (14.0, 2, 200))

    def test_silent(self):
        """An hour without an answer is an hour less. What it is like afterwards is known – how often it changed is not."""
        quiet = day(lambda h: {"da": 0, "ist": None, "soll": None, "ventil": None} if 12 <= h < 13
                    else {"ventil": 0 if h >= 13 else 5})
        self.assertEqual(quiet, {"hours": 13.0, "changes": 1, "way": 5, "off_by": 0.0})
        gone = made(lambda h: {"ventil": 0 if h >= 13 else 5})   # the app was off: no entries at all
        gone = {t: r for t, r in gone.items() if not 12 <= t / 3600 < 13}
        self.assertEqual(ruhe.day(gone, 6 * 3600, 22 * 3600), quiet)
        halves = day(lambda h: {144: {"da": 0, "ist": 150, "ventil": 100}, 150: {"soll": None}}.get(int(h * 12), {}))
        self.assertEqual(halves, {"hours": 13.8, "changes": 0, "way": 0, "off_by": 0.0})   # two entries that say only half of it

    def test_an_opening_nobody_knows(self):
        """„Sanft“: only how warm it was. Known for the smaller part of the day: no numbers that would look like a whole day."""
        self.assertEqual(day(lambda h: {"ventil": None, "ist": 207}),
                         {"hours": 14.0, "changes": None, "way": None, "off_by": 0.3})
        self.assertIsNone(day(lambda h: {"ventil": None if h < 16 else int(h) % 2 * 100})["changes"])
        self.assertEqual(day(lambda h: {"ventil": None if h < 12 else 5})["changes"], 0)
        self.assertIsNone(day(lambda h: {"ventil": None if h >= 14 else 5})["changes"])   # known since 6, but it counts from 8 on

    def test_the_w600_lets_warm_water_through_later(self):
        """Below 20 % it is like closed. Once open it counts as closed only below 15 %: 19 and 21 % are not to and fro."""
        steps = {8: 24, 10: 18, 12: 21, 14: 14, 16: 18, 18: 20, 20: 0}   # from so much o'clock on
        show = lambda h: {"ventil": next((v for at, v in reversed(steps.items()) if h >= at), 24)}   # noqa: E731
        self.assertEqual(day(show, w600=True), {"hours": 14.0, "changes": 3, "way": 6 + 3 + 7 + 4 + 2 + 20, "off_by": 0.0})
        self.assertEqual(day(show)["changes"], 1)   # a SONOFF

    def test_too_little_to_say_anything(self):
        self.assertIsNone(day(lambda h: {}, end=8.9))
        self.assertEqual(day(lambda h: {}, end=9)["hours"], 1.0)
        self.assertIsNone(ruhe.day({}, 6 * 3600, 22 * 3600))


class SeveralDaysTest(unittest.TestCase):
    """heizapp.history.History.rows_between: the days of a comparison, each file read once."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.h = history.History(folder.name, BERLIN, clock=lambda: 0.0)   # writes only when told to

    def polls(self, day: date, hour: int, temp: int, count: int = 30, ids=("a", "b")) -> None:
        start = int(self.h.moment(day, hour))
        for k in range(count):
            self.h.sample(start + 10 * k, [{"id": i, "online": True, "temp": temp, "soll": 210, "heating": False, "window": False,
                                            "valve": 5} for i in ids], [])

    def test_over_the_end_of_a_month(self):
        november, december = date(2026, 11, 30), date(2026, 12, 1)
        self.polls(date(2026, 11, 28), 23, 190)
        self.polls(november, 0, 200)
        self.polls(november, 23, 201)
        self.h.flush()
        self.polls(december, 0, 202)
        self.h.flush()
        self.polls(december, 12, 203)
        self.polls(december, 13, 204, count=60)   # its first entry waits for the file, the second is being filled
        read, real = [], files.rows
        with mock.patch.object(files, "rows", side_effect=lambda path: read.append(Path(path).name) or real(path)):
            rows = self.h.rows_between(november, december, {"a"})
        self.assertEqual(read, ["2026-11.csv", "2026-12.csv"])
        self.assertEqual(list(rows), ["a"])
        at = lambda day, hour, more=0: int(self.h.moment(day, hour)) + more   # noqa: E731
        self.assertEqual({t: r["ist"] for t, r in rows["a"].items()},
                         {at(november, 0): 200, at(november, 23): 201, at(december, 0): 202, at(december, 12): 203,
                          at(december, 13): 204, at(december, 13, 300): 204})
        for day in (november, december):   # the same as day by day
            mine = {t: r for t, r in rows["a"].items() if self.h.day_of(t) == day}
            self.assertEqual(self.h.day_rows(day, {"a"})["a"], mine)
        self.assertEqual(set(self.h.rows_between(november, december)), {"a", "b"})

    def test_from_the_last_day_of_january_on(self):
        for day in (date(2027, 1, 31), date(2027, 2, 6)):
            self.polls(day, 12, 200)
        self.h.sample(int(self.h.moment(date(2027, 2, 6), 13)), [], [])
        self.h.flush()
        self.assertEqual(len(self.h.rows_between(date(2027, 1, 31), date(2027, 2, 6))["a"]), 2)

    def test_months_without_a_file(self):
        self.assertEqual(self.h.rows_between(date(2026, 12, 29), date(2027, 3, 2)), {})


class ViewTest(test_korrektur.Base):
    """What the page gets, with a SONOFF in the Bad and an Aqara W600 in the Diele."""

    def recorded(self, day: date, **shows) -> None:
        """A made-up day in the file: SONOFF= and W600= as made() takes them."""
        start = int(self.service.history.moment(day))
        rows = [[start + t, ident, *(r[f] if r[f] is not None else "" for f in history.NUMBERS)]
                for ident, show in ((SONOFF, shows.get("SONOFF")), (W600, shows.get("W600"))) if show
                for t, r in made(show).items()]
        folder = Path(self.service.history.folder)
        folder.mkdir(exist_ok=True)
        files.append(folder / f"{day:%Y-%m}.csv", files.table(rows), head=files.table([history.FIELDS]))

    def test_seven_days_side_by_side(self):
        last = date(2026, 11, 24)
        self.recorded(last - timedelta(days=7), SONOFF=lambda h: {"ventil": 50})   # a day too early
        self.recorded(last - timedelta(days=6), SONOFF=lambda h: {"ventil": 5 if int(h) % 2 else 0})
        self.recorded(last, SONOFF=lambda h: {}, W600=lambda h: {"ventil": 24 if int(h) % 2 else 14, "ist": 207})
        view = self.service.calm_view("2026-11-24")
        self.assertEqual((view["kind"], view["day"], view["label"]), ("calm", "2026-11-24", "18.11. – 24.11.2026"))
        self.assertEqual((view["days"][0], view["days"][-1], len(view["days"])), ("2026-11-18", "2026-11-24", ruhe.DAYS))
        sonoff, w600 = view["thermostats"]
        self.assertEqual([(t["id"], t["make"]) for t in view["thermostats"]], [(SONOFF, "SONOFF"), (W600, "Aqara")])
        self.assertEqual(sonoff["name"], self.service.state()["heaters"][0]["name"])
        self.assertEqual(sonoff["days"], [{"hours": 14.0, "changes": 13, "way": 65, "off_by": 0.0}, None, None, None, None, None,
                                          {"hours": 14.0, "changes": 0, "way": 0, "off_by": 0.0}])
        self.assertEqual(w600["days"], [None] * 6 + [{"hours": 14.0, "changes": 13, "way": 130, "off_by": 0.3}])

    def test_the_day_the_clocks_change(self):
        """Its 6 o'clock is 6 o'clock, not six hours after midnight: between those the valve goes to and fro."""
        day = date(2026, 10, 25)   # summer time ended at 3 o'clock
        start = self.service.history.moment(day)
        self.assertEqual(self.service.history.moment(day, 6) - start, 7 * 3600)
        self.recorded(day, SONOFF=lambda h: {"ventil": 0 if 8 <= h < 9 else 10})   # 7 to 8 o'clock by then
        self.assertEqual(self.service.calm_view("2026-10-25")["thermostats"][0]["days"][-1],
                         {"hours": 14.0, "changes": 0, "way": 0, "off_by": 0.0})

    def test_today_and_without_a_recording(self):
        today = self.service.now().date()
        view = self.service.calm_view(today.isoformat())
        self.assertEqual((view["label"], view["days"][-1]), ("Die letzten 7 Tage", today.isoformat()))
        self.assertTrue(all(d is None for t in view["thermostats"] for d in t["days"][:-1]))
        with self.assertRaises(ActionError):
            self.service.calm_view("2026-02-30")

    def test_over_the_web_without_the_pin(self):
        """As every Verlauf: whoever may open the page may see it."""
        server = make_server(self.service, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/api/"

        def call(path, body=None):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None,
                                         method="PUT" if body else "GET", headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())

        call("setup/pin", {"pin": "4711"})
        self.recorded(date(2026, 11, 24), SONOFF=lambda h: {})
        self.assertEqual(call("thermostats/calm/2026-11-24"), json.loads(json.dumps(self.service.calm_view("2026-11-24"))))
        for path, code in (("thermostats/calm/2026-13-01", 400), ("thermostats/calm/gestern", 404)):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                call(path)
            with ctx.exception:
                self.assertEqual(ctx.exception.code, code, path)


if __name__ == "__main__":
    unittest.main()
