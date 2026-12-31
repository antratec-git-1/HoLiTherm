"""Tests for „Meldungen aufs Handy“ (0.5.45): signing a phone up, what is sent to it and when, and the parts below – the
encryption (heizapp.webpush, against the examples of the RFCs) and the QR code (heizapp.qr, read back here).

Apple is played: nothing leaves this computer. The phone's side of the encryption is written out here a second time, after the
RFC, with the app's own arithmetic. Whether a real iPhone shows a message is not checked by this.
"""
from __future__ import annotations

import hmac
import io
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from heizapp import handy, logs, qr, webpush  # noqa: E402
from heizapp.handy import CODE_HOLDS, FIRST, FORGET, WAIT, Phones, home_address, words  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import MAIL_AGAIN, ActionError, Service  # noqa: E402

BOX, BOX2 = "0x8c65a3fffe1d0d01", "0x8c65a3fffe1d0d02"
PAGE = "https://handy.test/handy/"
ROOT = Path(__file__).resolve().parent.parent


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class PlayedPhone:
    """What the page on holitherm.de makes of a phone: a sign-up at Apple, and it can read what is sent to it."""

    def __init__(self, kind="iPhone", device=None):
        self.kind, self.device, self.key, self.auth = kind, device or webpush.text64(b"g" * 9 + webpush.new_key()[:9]), None, None
        self.new_address()

    def new_address(self):
        self.key, self.auth = webpush.new_key(), webpush.new_key()[:16]
        self.endpoint = "https://web.push.apple.com/" + webpush.text64(webpush.new_key())

    def says(self, code, **other):
        said = {"e": self.endpoint, "p": webpush.text64(webpush.public(self.key)), "a": webpush.text64(self.auth),
                "i": self.device, "g": self.kind, **other}
        return {"c": code, "a": webpush.text64(json.dumps(said).encode())}

    def read(self, body: bytes) -> dict:
        """RFC 8291 from the other end. Counter mode: encrypting once more opens it."""
        salt, theirs, closed = body[:16], body[21:86], body[86:]
        mine = webpush.public(self.key)

        def hkdf(salt_, secret, info, size):
            return hmac.digest(hmac.digest(salt_, secret, "sha256"), info + b"\x01", "sha256")[:size]
        secret = hkdf(self.auth, webpush.shared(self.key, theirs), b"WebPush: info\0" + mine + theirs, 32)
        key = hkdf(salt, secret, b"Content-Encoding: aes128gcm\0", 16)
        nonce = hkdf(salt, secret, b"Content-Encoding: nonce\0", 12)
        text = webpush.aes_gcm(key, nonce, closed[:-16])[:-16]
        assert webpush.aes_gcm(key, nonce, text) == closed, "the check sum is wrong"
        text = text.rstrip(b"\0")
        assert text[-1:] == b"\x02"
        return json.loads(text[:-1])


class PlayedApple:
    """http.client.HTTPSConnection as heizapp.webpush uses it. answers: what comes next – a status, or an error to raise;
    after that 201."""

    def __init__(self):
        self.sent, self.answers = [], []

    def __call__(self, host, timeout, context):
        apple = self

        class Link:
            def request(self, method, path, body, headers):
                answer = apple.answers.pop(0) if apple.answers else 201
                if isinstance(answer, Exception):
                    raise answer
                self.status = answer
                apple.sent.append({"to": f"https://{host}{path}", "body": body, "headers": headers, "status": answer})

            def getresponse(self):
                return self

            def read(self, size):
                return b"" if self.status < 300 else b'{"reason": "BadJwtToken"}'

            def close(self):
                pass
        return Link()


class Base(unittest.TestCase):
    """A HoLiTherm without devices; which notices there are is set here (self.there)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "heizungen.conf").write_text("")
        self.there: list[dict] = []
        self.apple = PlayedApple()
        self.open()

    def open(self):
        """The app starts (again)."""
        self.service = Service(str(self.tmp / "heizungen.conf"), str(self.tmp / "data.json"))
        self.service.notices = lambda: json.loads(json.dumps(self.there))
        self.phones = Phones(self.service, page=PAGE, connect=self.apple)
        self.phones._page_there = lambda: None

    def code(self) -> str:
        return self.phones.invite("http://holitherm.local")["link"].rpartition("/")[2]

    def phone(self, first=False, **more) -> PlayedPhone:
        """One that has signed up; first: its first message is still to come."""
        phone = PlayedPhone(**more)
        self.phones.join(phone.says(self.code()))
        if not first:
            with self.service.store.edit() as d:
                d["phones"]["list"][-1].pop("first")
        return phone

    def saved(self, i=0) -> dict:
        return self.service.store.copy("phones", "list")[i]

    def post(self, at, last=None, box=BOX):
        """There is post since at – the notice, and in data.json as the app keeps it."""
        with self.service.store.edit() as d:
            d.setdefault("mail", {})[box] = {"at": at, "last": last or at}
        self.there = [n for n in self.there if n["id"] != "post-" + box] + [
            {"id": "post-" + box, "contact": box, "at": None, "text": "Post ist da – seit 10:42.", "ok": "Geleert"}]

    def emptied(self, box=BOX):
        with self.service.store.edit() as d:
            d["mail"].pop(box)
        self.there = [n for n in self.there if n["id"] != "post-" + box]

    def titles(self, phone: PlayedPhone, since=0) -> list[str]:
        return [phone.read(x["body"])["notification"]["title"] for x in self.apple.sent[since:] if x["to"] == phone.endpoint]


class SignUpTest(Base):
    def test_the_way_of_a_phone(self):
        told = self.phones.invite("http://192.168.1.9:8080")
        code = told["link"].removeprefix("http://192.168.1.9:8080/handy/")
        self.assertRegex(code, r"^[\w-]{24}$")
        self.assertTrue(told["qr"].startswith("data:image/svg+xml;base64,"))
        way = self.phones.way(code, "http://192.168.1.9:8080")
        page, _, rest = way.partition("#")
        self.assertEqual(page, PAGE)   # nothing before the „#“: that is all the server gets to see
        said = {k: v[0] for k, v in parse_qs(rest).items()}
        self.assertEqual((said["c"], said["z"]), (code, "http://192.168.1.9:8080"))
        key = webpush.bytes64(self.service.store.copy("phones", "key"))
        self.assertEqual(webpush.bytes64(said["k"]), webpush.public(key))
        self.assertNotIn(webpush.text64(key), way)

        phone = PlayedPhone()
        self.assertEqual(self.phones.join(phone.says(code)), {"name": "iPhone", "seconds": FIRST})
        self.assertEqual([(x["name"], x["only_mail"], x["gone"]) for x in self.phones.view()], [("iPhone", False, None)])

    def test_every_phone_has_the_same_key_and_a_name_of_its_own(self):
        self.phone(), self.phone(), self.phone(kind="iPad"), self.phone(kind="<b>")
        self.assertEqual([x["name"] for x in self.phones.view()], ["iPhone", "iPhone 2", "iPad", "Handy"])
        key = self.service.store.copy("phones", "key")
        self.open()
        self.code()
        self.assertEqual(self.service.store.copy("phones", "key"), key)

    def test_one_code_serves_the_whole_household_while_it_holds(self):
        code, one, two, three = self.code(), PlayedPhone(), PlayedPhone(), PlayedPhone()
        self.phones.join(one.says(code))
        self.phones.join(two.says(code))
        self.assertEqual(len(self.phones.view()), 2)
        with mock.patch("heizapp.handy.time.time", return_value=time.time() + CODE_HOLDS + 60):
            with self.assertRaisesRegex(ActionError, "gilt nicht mehr"):
                self.phones.join(three.says(code))
            one.new_address()   # its service gave it another one: a phone that has signed up may come back at any time
            self.phones.join(one.says(code))
            self.assertIsNotNone(self.phones.way(code, "http://holitherm.local"))
        self.assertEqual(len(self.phones.view()), 2)
        self.assertEqual(self.saved(0)["sub"]["endpoint"], one.endpoint)

    def test_a_wrong_code_and_half_a_sign_up_change_nothing(self):
        code, phone = self.code(), PlayedPhone()
        before = (self.tmp / "data.json").read_text("utf-8")
        for body in (phone.says("x" * 24), phone.says(None), {"c": code}, {"c": code, "a": "%%"}, {"c": code, "a": 7},
                     {"c": code, "a": webpush.text64(b"[]")}, phone.says(code, i="kurz"), phone.says(code, i=5),
                     phone.says(code, e="https://boese.example/x"), phone.says(code, e="http://web.push.apple.com/x"),
                     phone.says(code, p=webpush.text64(b"\x04" + bytes(64))), phone.says(code, a="AAAA")):
            with self.subTest(body=str(body)[:60]), self.assertRaises(ActionError):
                self.phones.join(body)
        self.assertEqual((self.tmp / "data.json").read_text("utf-8"), before)
        self.assertIsNone(self.phones.way("x" * 24, "http://holitherm.local"))
        self.assertIsNone(self.phones.way("fertig", "http://holitherm.local"))

    def test_the_page_must_be_there(self):
        class Page:
            def __init__(self, url):
                self.url = url

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass
        del self.phones._page_there
        ask = "heizapp.handy.urllib.request.urlopen"
        gone = urllib.error.HTTPError(PAGE, 404, "Not Found", {}, io.BytesIO())
        self.addCleanup(gone.close)
        with mock.patch(ask, side_effect=gone), self.assertRaisesRegex(ActionError, r"handy\.test.*404"):
            self.phones.invite("http://holitherm.local")
        with mock.patch(ask, side_effect=urllib.error.URLError("kein Netz")), self.assertRaisesRegex(ActionError, "Internet"):
            self.phones.invite("http://holitherm.local")
        with mock.patch(ask, return_value=Page("https://handy.test/")), self.assertRaisesRegex(ActionError, "umgeleitet"):
            self.phones.invite("http://holitherm.local")
        self.assertIsNone(self.service.store.copy("phones"))
        with mock.patch(ask, return_value=Page(PAGE)) as asked:
            self.phones.invite("http://holitherm.local")
        self.assertEqual((asked.call_args[0][0].full_url, asked.call_args[0][0].method), (PAGE, "HEAD"))

    def test_the_way_back_stays_in_the_home_network(self):
        for host, home in {"holitherm.local": "http://holitherm.local", "HoLiTherm.local:80": "http://holitherm.local",
                           "192.168.1.9:8080": "http://192.168.1.9:8080", "10.0.0.4": "http://10.0.0.4",
                           "localhost:8091": "http://localhost:8091"}.items():
            self.assertEqual(home_address(host), home)
        with mock.patch("heizapp.handy.socket.gethostname", return_value="Mein-Pi.fritz.box"):
            for host in (None, "", "100.80.1.2", "holitherm.tail1234.ts.net", "boese.example", "8.8.8.8", "[fd00::1]",
                         "a.local.example", "192.168.1.9:x", "holitherm.local@boese.example"):
                self.assertEqual(home_address(host), "http://mein-pi.local", host)
        with mock.patch("heizapp.handy.socket.gethostname", return_value="Pi im Keller"):
            self.assertEqual(home_address(None), "http://holitherm.local")


class NewsTest(Base):
    def test_post_goes_to_every_phone_once(self):
        one, two = self.phone(), self.phone(kind="Android-Handy")
        self.phones._look()
        self.assertEqual(self.apple.sent, [])
        now = time.time()
        self.post(now)
        self.phones._look(), self.phones._look()
        self.assertEqual((self.titles(one), self.titles(two)), (["Post ist da"], ["Post ist da"]))
        said = one.read(self.apple.sent[0]["body"])
        self.assertEqual((said["web_push"], said["mutable"]), (8030, True))
        n = said["notification"]
        self.assertEqual((n["body"], n["navigate"], n["lang"], n["data"]["nr"]), ("Seit 10:42.", PAGE, "de", 1))
        self.assertAlmostEqual(n["data"]["um"] / 1000, now, delta=5)
        self.assertEqual(self.phones.view()[0]["last"]["title"], "Post ist da")

    def test_more_post_later_is_told_again_but_not_letter_by_letter(self):
        phone, now = self.phone(), time.time()
        self.post(now)
        self.phones._look()
        self.post(now, now + MAIL_AGAIN - 1)
        self.phones._look()
        self.assertEqual(len(self.titles(phone)), 1)
        self.post(now, now + MAIL_AGAIN)
        self.phones._look(), self.phones._look()
        self.assertEqual(len(self.titles(phone)), 2)

    def test_after_geleert_the_next_letter_counts_at_once(self):
        phone, now = self.phone(), time.time()
        self.post(now)
        self.phones._look()
        self.emptied()
        self.phones._look()
        self.post(now + 90)
        self.phones._look()
        self.assertEqual(len(self.titles(phone)), 2)
        self.emptied()   # … also when nobody looked in between
        self.post(now + 200)
        self.phones._look()
        self.assertEqual(len(self.titles(phone)), 3)

    def test_what_stands_there_at_the_sign_up_is_no_news(self):
        self.post(time.time() - 3600)
        self.there.append({"id": "batterie-0x1", "text": "Die Batterie im Schalter „Diele“ ist fast leer (10 %) – bitte bald "
                                                         "wechseln."})
        phone = self.phone(first=True)
        self.phones._look()
        self.assertEqual(self.titles(phone), [])
        with mock.patch("heizapp.handy.time.time", return_value=time.time() + FIRST + 1):
            self.phones._look(), self.phones._look()
        self.assertEqual(self.titles(phone), ["Geschafft!"])

    def test_the_first_message_comes_as_soon_as_it_is_due(self):
        self.phone(first=True)
        self.assertLess(self.phones._look(), FIRST + 0.1)
        with self.service.store.edit() as d:
            d["phones"]["list"][0]["first"] = time.time() + 3
        self.assertAlmostEqual(self.phones._look(), 3, delta=0.5)

    def test_after_a_start_nothing_is_said_twice(self):
        phone, now = self.phone(), time.time()
        self.post(now)
        run = {"id": "p-1-1700000000", "plug": "p-1", "text": "Die Waschmaschine ist fertig – seit 10:50."}
        self.there.append(run)
        self.phones._look()
        self.assertEqual(self.titles(phone), ["Post ist da", "Die Waschmaschine ist fertig"])
        notices, self.there = self.there, []   # at the start the devices are not there yet
        self.open()
        self.phones._look()
        self.there = notices
        self.phones._look()
        self.assertEqual(len(self.apple.sent), 2)

    def test_what_came_while_the_app_was_away_is_still_told(self):
        phone = self.phone()
        self.there = [{"id": "p-1-1700000000", "plug": "p-1", "text": "Der Trockner ist fertig – seit 10:50."}]
        self.open()
        self.phones._look()
        self.assertEqual(self.titles(phone), ["Der Trockner ist fertig"])

    def test_what_is_gone_for_long_is_news_again(self):
        phone, low = self.phone(), {"id": "batterie-0x1", "text": "Die Batterie im Schalter „Diele“ ist fast leer (15 %) – bitte "
                                                                  "bald wechseln."}
        clock = mock.patch("heizapp.handy.time.monotonic", side_effect=lambda: self.clock)
        self.clock = 1000.0
        with clock:
            for after, there, count in ((0, [low], 1), (60, [], 1), (600, [low], 1),   # around its limit
                                        (60, [], 1), (FORGET - 60, [], 1), (120, [], 1), (1, [low], 2)):
                self.clock += after
                self.there = there
                self.phones._look()
                self.assertEqual(len(self.titles(phone)), count, (after, there))

    def test_only_post(self):
        phone = self.phone()
        pid = self.saved()["id"]
        self.phones.change(pid, {"name": "  Handy   im Bad ", "only_mail": True})
        self.there = [{"id": "kalt", "text": "Bad: …", "brief": ["Wird nicht wärmer", "Bad"]}]
        self.post(time.time())
        self.phones._look()
        self.assertEqual(self.titles(phone), ["Post ist da"])
        self.phones.change(pid, {"only_mail": False})   # from now on: not at once what stands there already
        self.phones._look()
        self.assertEqual(self.titles(phone), ["Post ist da"])
        self.there.append({"id": "sicherung", "text": "Seit dem 27.12. klappt die nächtliche Sicherung nicht: Karte voll."})
        self.phones._look()
        self.assertEqual(self.titles(phone), ["Post ist da", "Bitte nachsehen"])
        self.assertEqual(self.phones.view()[0]["name"], "Handy im Bad")

    def test_the_words(self):
        for notice, said in (
                ({"id": "post-0x1", "text": "Post ist da (Haus – hinten) – seit 10:42, zuletzt 14:05."},
                 ("Post ist da (Haus – hinten)", "Seit 10:42, zuletzt 14:05.")),
                ({"id": "p-1-17", "plug": "p-1", "text": "Der Trockner (Keller) ist fertig – seit gestern 22:10."},
                 ("Der Trockner (Keller) ist fertig", "Seit gestern 22:10.")),
                ({"id": "batterie-0x1", "text": "Die Batterie … – bitte bald wechseln."},
                 ("Batterie fast leer", "Die Batterie … – bitte bald wechseln.")),
                ({"id": "kalt", "text": "Bad: Seit 14:00 Uhr …", "brief": ["Wird nicht wärmer", "Bad: Ventil offen"]},
                 ("Wird nicht wärmer", "Bad: Seit 14:00 Uhr …")),
                ({"id": "sicherung", "text": "Seit dem 27.12. …"}, ("Bitte nachsehen", "Seit dem 27.12. …"))):
            self.assertEqual(words(notice), said)


class DeliveryTest(Base):
    def test_without_internet_it_waits_and_then_sends_what_still_counts(self):
        phone, now = self.phone(), time.time()
        self.clock = 1000.0
        with mock.patch("heizapp.handy.time.monotonic", side_effect=lambda: self.clock):
            self.apple.answers = [OSError("kein Netz")] * 3
            self.post(now)
            self.there.append({"id": "p-1-17", "plug": "p-1", "text": "Der Trockner ist fertig – seit 10:50."})
            self.assertEqual(self.phones._look(), self.phones.look)
            self.assertEqual(len(self.apple.answers), 2)   # one try is enough to know
            self.assertIn("Apple ist nicht erreichbar", self.phones.view()[0]["trouble"]["why"])
            self.clock += WAIT[0] - 4
            self.assertAlmostEqual(self.phones._look(), 4, places=3)
            self.assertEqual(len(self.apple.answers), 2)
            self.clock += 4
            self.phones._look()
            self.clock += WAIT[1]
            self.phones._look()
            self.assertEqual(self.apple.answers, [])
            self.emptied()   # meanwhile someone has fetched it
            self.clock += WAIT[2]
            self.phones._look()
        self.assertEqual(self.titles(phone), ["Der Trockner ist fertig"])
        self.assertIsNone(self.phones.view()[0]["trouble"])
        self.assertEqual(phone.read(self.apple.sent[0]["body"])["notification"]["data"]["nr"], 1)   # tries do not count

    def test_a_service_that_is_busy_or_does_not_trust_the_clock_is_asked_again(self):
        for status in (403, 429, 500, 503):
            with self.subTest(status=status):
                self.setUp()
                phone = self.phone()
                self.apple.answers = [status]
                self.post(time.time())
                self.phones._look()
                self.assertIn(str(status), self.phones.view()[0]["trouble"]["why"])
                self.phones._rest.clear()
                self.phones._look()
                self.assertEqual(self.titles(phone, 1), ["Post ist da"])

    def test_a_refused_message_does_not_block_the_next(self):
        phone = self.phone()
        self.apple.answers = [413]
        self.post(time.time())
        self.phones._look()
        self.there.append({"id": "p-1-17", "plug": "p-1", "text": "Der Trockner ist fertig – seit 10:50."})
        self.phones._look()
        self.assertEqual(self.titles(phone, 1), ["Der Trockner ist fertig"])

    def test_a_phone_that_switched_them_off(self):
        phone, other = self.phone(), self.phone()
        code = self.saved()["code"]
        self.apple.answers = [410]
        self.post(time.time())
        self.phones._look(), self.phones._look()
        self.assertIsNotNone(self.phones.view()[0]["gone"])
        self.assertEqual([x["status"] for x in self.apple.sent if x["to"] == phone.endpoint], [410])
        self.assertEqual(self.titles(other), ["Post ist da"])
        phone.new_address()   # switched on again there
        self.phones.join(phone.says(code))
        self.assertIsNone(self.phones.view()[0]["gone"])
        with mock.patch("heizapp.handy.time.time", return_value=time.time() + FIRST + 1):
            self.phones._look()
        self.assertEqual(self.titles(phone), ["Geschafft!"])

    def test_an_answer_for_the_old_address_does_not_touch_the_new_one(self):
        phone = self.phone()
        code, real = self.saved()["code"], webpush.send

        def meanwhile(sub, *more):
            answer = real(sub, *more)
            phone.new_address()
            self.phones.join(phone.says(code))
            return answer
        self.apple.answers = [410]
        self.post(time.time())
        with mock.patch("heizapp.handy.webpush.send", side_effect=meanwhile):
            self.phones._look()
        self.assertIsNone(self.phones.view()[0]["gone"])

    def test_the_test_message_says_what_became_of_it(self):
        phone = self.phone()
        pid = self.saved()["id"]
        self.assertIn("unterwegs", self.phones.test(pid)["message"])
        self.assertEqual(self.titles(phone), ["Probemeldung"])
        for answer, words_ in ((OSError("weg"), "nicht erreichbar"), (403, "403"), (410, "nimmt keine Meldungen mehr an")):
            self.apple.answers = [answer]
            with self.assertRaisesRegex(ActionError, words_):
                self.phones.test(pid)
        with self.assertRaisesRegex(ActionError, "nicht mehr angemeldet"):
            self.phones.test("handy-weg")

    def test_deleted_means_deleted(self):
        phone = self.phone()
        code, pid = self.saved()["code"], self.saved()["id"]
        self.assertIn("iPhone", self.phones.remove(pid)["message"])
        self.assertEqual(self.phones.view(), [])
        self.post(time.time())
        self.phones._look()
        self.assertEqual(self.apple.sent, [])
        with self.assertRaises(ActionError):   # and it does not come back by itself
            self.phones.join(phone.says(code))
        with self.assertRaises(ActionError):
            self.phones.remove(pid)

    def test_a_name_twice(self):
        self.phone(), self.phone()
        with self.assertRaisesRegex(ActionError, "gibt es schon"):
            self.phones.change(self.saved(1)["id"], {"name": "iPhone"})
        self.phones.change(self.saved(1)["id"], {"name": ""})   # nothing typed: it keeps its name
        self.assertEqual(self.saved(1)["name"], "iPhone 2")
        for body in ({"name": 5}, {"only_mail": "ja"}):
            with self.assertRaises(ValueError):
                self.phones.change(self.saved(1)["id"], body)

    def test_the_thread_says_post_at_once_and_survives_an_error(self):
        phone = self.phone()
        self.phones.look = 60
        broken = threading.Event()
        real = self.service.notices

        def notices():
            if not broken.is_set():
                broken.set()
                raise RuntimeError("nur für den Test")
            return real()
        self.service.notices = notices
        self.addCleanup(self.phones.stop)
        with self.assertLogs("heizapp.handy", "ERROR"):
            self.phones.start()
            until(broken.is_set)
            time.sleep(0.05)
        self.post(time.time())
        self.service.on_news()   # what the flap calls
        until(lambda: self.titles(phone) == ["Post ist da"])


class WebTest(Base):
    def setUp(self):
        super().setUp()
        self.serve()

    def serve(self):
        self.server = make_server(self.service, "127.0.0.1", 0, phones=self.phones)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.cookie = None

    def ask(self, method, path, body=None):
        """(status, headers, body) – a redirection is not followed."""
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        req = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"Cookie": self.cookie} if self.cookie else {})
        try:
            with urllib.request.build_opener(Stay).open(req, timeout=10) as res:
                self.cookie = (res.headers.get("Set-Cookie") or "").split(";")[0] or self.cookie
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.headers, exc.read()

    def test_from_the_button_to_the_phone(self):
        status, _, body = self.ask("POST", "/api/phones/invite")
        link = json.loads(body)["link"]
        self.assertEqual((status, link.rpartition("/")[0]), (200, self.base + "/handy"))
        status, headers, _ = self.ask("GET", link.removeprefix(self.base))
        way = urlsplit(headers["Location"])
        self.assertEqual((status, headers["Referrer-Policy"]), (302, "no-referrer"))
        self.assertEqual((f"{way.scheme}://{way.netloc}{way.path}", way.query), (PAGE, ""))
        said = {k: v[0] for k, v in parse_qs(way.fragment).items()}
        self.assertEqual(said["z"], self.base)
        status, headers, page = self.ask("GET", "/handy/fertig")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn(b"/api/phones/join", page)
        self.assertEqual(self.ask("GET", "/handy/" + "x" * 24)[2], page)   # an old code: the page says so
        phone = PlayedPhone()
        status, _, body = self.ask("POST", "/api/phones/join", phone.says(said["c"]))
        self.assertEqual((status, json.loads(body)["name"]), (200, "iPhone"))
        state = json.loads(self.ask("GET", "/api/state")[2])
        self.assertEqual([x["name"] for x in state["phones"]], ["iPhone"])
        status, _, body = self.ask("POST", "/api/phones/join", phone.says("y" * 24))
        self.assertEqual((status, "gilt nicht mehr" in json.loads(body)["error"]), (403, True))

    def test_only_who_has_the_pin_signs_phones_up(self):
        self.phone()
        pid = self.saved()["id"]
        self.assertEqual(self.ask("PUT", "/api/setup/pin", {"pin": "2468"})[0], 200)
        self.cookie = None
        for method, path in (("POST", "/api/phones/invite"), ("PATCH", f"/api/phones/{pid}"), ("DELETE", f"/api/phones/{pid}"),
                             ("POST", f"/api/phones/{pid}/test")):
            status, _, body = self.ask(method, path, {})
            self.assertEqual((status, json.loads(body)["pin_required"]), (403, True), path)
        self.assertEqual(self.apple.sent, [])
        phone, code = PlayedPhone(), self.code()   # … but the phone itself needs none: its code allows it
        self.assertEqual(self.ask("POST", "/api/phones/join", phone.says(code))[0], 200)
        self.ask("POST", "/api/setup/unlock", {"pin": "2468"})
        self.assertEqual(self.ask("POST", f"/api/phones/{pid}/test", {})[0], 200)
        self.assertEqual(self.ask("PATCH", f"/api/phones/{pid}", {"name": "Diele"})[0], 200)
        self.assertEqual(self.ask("DELETE", f"/api/phones/{pid}")[0], 200)
        self.assertEqual([x["name"] for x in self.phones.view()], ["iPhone 2"])   # the one that has just come

    def test_nothing_secret_gets_out(self):
        folder = self.tmp / "logs"
        logs.setup(folder, console=False)
        self.addCleanup(logs.setup, None)
        logs.set_detail(True)   # „Ausführliches Protokoll“: every request with its address
        self.addCleanup(logs.set_detail, False)
        phone = self.phone()
        code = self.saved()["code"]
        self.ask("GET", "/handy/" + code)
        self.ask("POST", "/api/phones/join", phone.says(code))
        self.apple.answers = [OSError(f"kein Weg zu {phone.endpoint}")]
        self.post(time.time())
        self.phones._look()
        saved = self.service.store.copy("phones")
        sub = saved["list"][0]["sub"]
        secrets = {saved["key"], code, phone.endpoint, phone.device, sub["auth"], sub["p256dh"]}
        self.assertEqual(len(secrets), 6)
        kept = json.loads(self.ask("POST", "/api/logs/prepare")[2])
        with zipfile.ZipFile(io.BytesIO(self.ask("GET", "/api/logs/" + kept["id"])[2])) as file:
            files = {name: file.read(name).decode() for name in file.namelist()}
        self.assertIn("iPhone seit", files["uebersicht.txt"])
        self.assertEqual(list(json.loads(files["daten.json"])["phones"]), ["list"])
        files["state"] = self.ask("GET", "/api/state")[2].decode()
        files["log"] = "".join(p.read_text("utf-8") for p in folder.glob("*.log*"))
        self.assertIn("GET /handy/•••", files["log"])
        for name, text in files.items():
            for secret in secrets:
                self.assertNotIn(secret, text, name)


class PageTest(Base):
    """The page on holitherm.de (handy/) and the app must speak of the same thing – read from the files, without a browser."""

    def setUp(self):
        super().setUp()
        self.folder = ROOT / "handy"
        self.page, self.script, self.worker, self.memory = (
            (self.folder / name).read_text("utf-8") for name in ("index.html", "handy.js", "sw.js", "speicher.js"))
        self.home = (ROOT / "web" / "handy.html").read_text("utf-8")

    def test_the_page_takes_what_the_pi_says(self):
        way = self.phones.way(self.code(), "http://192.168.1.9:8080")
        said = {k: v[0] for k, v in parse_qs(way.partition("#")[2]).items()}
        rules = dict(re.findall(r"/\^(.+?)\$/\.test\(x\.(\w)", self.script)[i][::-1] for i in range(2))
        self.assertEqual(sorted(rules), ["c", "k"])
        for name, rule in rules.items():
            self.assertRegex(said[name], f"^{rule}$")
        lines = re.search(r'EIGENES_NETZ = new RegExp\("(.+)"\n  \+ "(.+)"\);', self.script)
        home = re.compile((lines[1] + lines[2]).replace("\\\\", "\\"))
        for host in ("holitherm.local", "192.168.1.9", "10.0.0.4", "172.16.5.4", "172.31.5.4", "localhost"):
            self.assertRegex(host, home)
            self.assertEqual(home_address(host), f"http://{host}")
        for host in ("172.32.5.4", "100.80.1.2", "boese.example", "a.local.example", "8.8.8.8"):
            self.assertNotRegex(host, home)

    def test_the_pi_takes_what_the_page_says(self):
        said = re.search(r"const x = \{(.+?)\};\n  return new URLSearchParams\(\{c: zugang\.c, a: ", self.script)[1]
        self.assertEqual(re.findall(r"(?:^|, )(\w)(?=[:,])", said), ["e", "p", "a", "i", "g"])
        self.assertIn("`${zugang.z}/handy/fertig`", self.script)
        self.assertIn('location.pathname !== "/handy/fertig"', self.home)
        self.assertIn("{ c: p.get(\"c\"), a: p.get(\"a\") }", self.home)
        kinds = re.search(r"const GERAET = (.+?);", self.script, re.S)[1]
        self.assertEqual(sorted(re.findall(r'"([^"]+)"', kinds)), sorted(handy.KINDS))

    def test_every_message_can_be_kept(self):   # the page keeps them by the time the Pi sent them
        phone = self.phone()
        self.phones.test(self.saved()["id"])
        data = phone.read(self.apple.sent[0]["body"])["notification"]["data"]
        self.assertIn('{keyPath: "um"}', self.memory)
        for name in re.findall(r"\bdaten\.(\w+)", self.worker):
            self.assertIn(name, data)

    def test_a_confirmed_message_still_counts(self):   # only its words go: without its number it would look lost
        kept = re.search(r"speicher\.merke\(\{(.+?), weg: true\}\)", self.script)[1]
        self.assertEqual(kept, "um: m.um, nr: m.nr, da: m.da")
        self.assertIn("offene = alle.filter(m => !m.weg);", self.script)
        self.assertRegex(self.script, r"async function liste\(\) \{(?s:.+?)\n  return alle;\n\}")
        for name in ("alle-bestaetigen", "nur-hier"):   # the page may still be the one from before: then it has neither
            self.assertRegex(self.page, rf'id="{name}" hidden>')
            self.assertEqual(self.script.count(f'$("{name}")'), self.script.count(f'$("{name}")?.'))

    def test_the_page_brings_all_it_needs(self):
        """Its rules (.htaccess) allow nothing from elsewhere and no script inside the page."""
        rules = (self.folder / ".htaccess").read_text("utf-8")
        self.assertIn("default-src 'none'; script-src 'self'", rules)
        self.assertNotIn("unsafe", rules)
        self.assertNotRegex(self.page, r"<script(?![^>]*\bsrc=)|<style|\sstyle=|\son\w+=")
        said = " ".join(re.search(r'Content-Security-Policy" content="([^"]+)"', self.page)[1].split())   # nginx leaves them out
        self.assertEqual(said + "; frame-ancestors 'none'", re.search(r'Content-Security-Policy "([^"]+)"', rules)[1])
        self.assertLess(self.page.index("Content-Security-Policy"), self.page.index("<link"))
        for name in re.findall(r'(?:src|href)="(?!https://www\.holitherm\.de/|http://holitherm\.local/)([^"]*)"', self.page):
            self.assertTrue((self.folder / name).is_file(), name)
        for name in json.loads("[" + re.search(r"DATEIEN = \[(.+?)\]", self.worker)[1] + "]"):
            self.assertTrue((self.folder / name).exists(), name)
        icons = json.loads((self.folder / "manifest.json").read_text("utf-8"))["icons"]
        self.assertTrue(all((self.folder / x["src"]).is_file() for x in icons))
        ids = set(re.findall(r'\bid="([\w-]+)"', self.page))
        for name in re.findall(r'\$\("([\w-]+)"\)', self.script):
            self.assertIn(name, ids)
        state = re.search(r"async function zustand.+?\n\}", self.script, re.S)[0]
        states = {"laden", *re.findall(r'(?:return |\? |: )"(\w+)"(?=[;: ])', state)}
        self.assertEqual(states, set(re.findall(r'<section id="([\w-]+)"', self.page)))

    def test_the_page_never_waits_for_ever(self):   # the push service of a phone may not answer at all
        asks = [x for x in self.script.splitlines() if re.search(r"pushManager\.\w+\(|melderHolen\(\)(?! \{)", x)]
        self.assertEqual(len(asks), 4)
        for line in asks:
            self.assertRegex(line, r"\bbinnen\(\d+, melder")

    def test_the_address_stays_for_ever(self):   # a phone's sign-up holds for exactly this one
        self.assertEqual(handy.PAGE, "https://www.holitherm.de/handy/")


class EncryptionTest(unittest.TestCase):
    def test_the_example_of_rfc_8291(self):   # appendix A and section 5
        theirs = webpush.bytes64("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4")
        auth = webpush.bytes64("BTBZMqHH6r4Tts7J_aSIgg")
        once, salt = webpush.bytes64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), webpush.bytes64("DGv6ra1nlYgDCS1FRnbzlw")
        body = webpush.encrypt(b"When I grow up, I want to be a watermelon", theirs, auth, once=once, salt=salt, pad=0)
        self.assertEqual(webpush.text64(body), (
            "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl"
            "7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"))

    def test_the_signatures_of_rfc_6979(self):   # A.2.5, SHA-256
        key = bytes.fromhex("C9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721")
        for text, r, s in (("sample", "EFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716",
                            "F7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8"),
                           ("test", "F1ABB023518351CD71D881567B1EA663ED3EFCF6C5132B354F28D3B0B7D38367",
                            "019F4113742A2B14BD25926B49C649155F267E60D3814B4C0CC84250E46F0083")):
            self.assertEqual(webpush.sign(key, text.encode()).hex().upper(), r + s)

    def test_a_phone_can_read_it_and_the_length_tells_nothing(self):
        phone, sizes = PlayedPhone(), set()
        for text in ("", "Post ist da", "ä" * 400):
            body = webpush.encrypt(json.dumps(text, ensure_ascii=False).encode(), webpush.public(phone.key), phone.auth)
            self.assertEqual(phone.read(body), text)
            sizes.add(len(body))
        self.assertEqual(len(sizes), 1)
        self.assertLessEqual(len(webpush.encrypt(b"x" * 3993, webpush.public(phone.key), phone.auth)), 4096)
        with self.assertRaises(ValueError):
            webpush.encrypt(b"x" * 3994, webpush.public(phone.key), phone.auth)

    def test_the_voucher(self):
        key = webpush.new_key()
        line = webpush.voucher("https://web.push.apple.com", "https://example.org", key, 1000.0)
        token, public = line.removeprefix("vapid t=").split(", k=")
        head, said, _ = token.split(".")
        self.assertEqual(json.loads(webpush.bytes64(head)), {"typ": "JWT", "alg": "ES256"})
        self.assertEqual(json.loads(webpush.bytes64(said)),
                         {"aud": "https://web.push.apple.com", "exp": 1000 + webpush.VOUCHER, "sub": "https://example.org"})
        self.assertEqual(webpush.bytes64(public), webpush.public(key))
        again = [webpush.voucher("https://web.push.apple.com", "https://example.org", key, 1000.0 + hours * 3600)
                 for hours in (10, 11.5, -2)]
        self.assertEqual([x == line for x in again], [True, False, False])   # and none from a clock that was wrong

    def test_only_the_known_services(self):
        p, a = webpush.text64(webpush.public(webpush.new_key())), webpush.text64(bytes(16))
        for endpoint, name in (("https://web.push.apple.com/x", "Apple"), ("https://fcm.googleapis.com/fcm/send/x:y", "Google"),
                               ("https://updates.push.services.mozilla.com/wpush/v2/x", "Mozilla"),
                               ("https://db5.notify.windows.com/w/?token=x", "Microsoft")):
            webpush.check(endpoint, p, a)
            self.assertEqual(webpush.service_name(endpoint), name)
        for endpoint in ("http://web.push.apple.com/x", "https://192.168.1.5/x", "https://push.apple.com.example.com/x",
                         "https://xpush.apple.com/x", "https://a@web.push.apple.com/x", "https://web.push.apple.com:8443/x",
                         "https://web.push.apple.com/x\r\nHost: y", "https://localhost/x", None, 5):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                webpush.check(endpoint, p, a)


class QrTest(unittest.TestCase):
    """Reads a code back as a camera would, after ISO/IEC 18004 – with check sums, so a wrong square is noticed."""

    def read(self, m: list[list[bool]]) -> str:
        size = len(m)
        version = (size - 17) // 4
        data, check, blocks = qr.SIZES[version]
        bits = [m[r][c] for r, c in [(i, 8) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(8, i) for i in (7, 5, 4, 3, 2, 1, 0)]]
        form = sum(b << i for i, b in enumerate(bits)) ^ 0x5412
        self.assertEqual(form >> 13, 0)   # level M
        mask, rest = form >> 10, form
        for i in range(4, -1, -1):
            rest ^= 0x537 << i if rest >> i + 10 & 1 else 0
        self.assertEqual(rest, 0)
        fixed = lambda r, c: (r < 9 and c < 9 or r < 9 and c >= size - 8 or r >= size - 8 and c < 9 or 6 in (r, c)  # noqa: E731
                              or version > 1 and size - 9 <= r < size - 4 and size - 9 <= c < size - 4)
        turned = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
                  lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
                  lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0][mask]
        text, up = "", True
        for right in [c for c in range(size - 1, 0, -2) if c > 6] + [5, 3, 1]:
            for r in range(size - 1, -1, -1) if up else range(size):
                text += "".join(str(int(m[r][c] != turned(r, c))) for c in (right, right - 1) if not fixed(r, c))
            up = not up
        words_ = [int(text[i * 8:i * 8 + 8], 2) for i in range((data + check) * blocks)]
        out = []
        for b in range(blocks):
            block = words_[b:data * blocks:blocks] + words_[data * blocks + b::blocks]
            for i in range(check):   # the block as a polynomial is 0 at 2^0, 2^1, …
                value = 0
                for w in block:
                    value = (qr.POWER[qr.LOG[value] + i] if value else 0) ^ w
                self.assertEqual(value, 0)
            out += block[:data]
        stream = "".join(f"{w:08b}" for w in out)
        self.assertEqual(stream[:4], "0100")
        count = int(stream[4:12], 2)
        return bytes(int(stream[12 + i * 8:20 + i * 8], 2) for i in range(count)).decode()

    def test_every_size(self):
        text = "http://holitherm.local/handy/" + "aB3_-Zz9" * 12
        for count in (1, 14, 15, 26, 27, 42, 43, 53, 62, 63, 84, 85, 106):
            with self.subTest(count=count):
                self.assertEqual(self.read(qr.matrix(text[:count])), text[:count])
        with self.assertRaises(ValueError):
            qr.matrix(text[:107])

    def test_the_three_corners_and_the_white_around(self):
        m = qr.matrix("http://holitherm.local/handy/abc")
        for r, c in ((0, 0), (0, len(m) - 7), (len(m) - 7, 0)):
            self.assertEqual(["".join("#" if x else "." for x in row[c:c + 7]) for row in m[r:r + 7]],
                             ["#######", "#.....#", "#.###.#", "#.###.#", "#.###.#", "#.....#", "#######"])
        picture = qr.svg("http://holitherm.local/handy/abc")
        self.assertIn(f'viewBox="0 0 {len(m) + 8} {len(m) + 8}"', picture)
        self.assertIn('d="M4 4h7v1h-7z', picture)


if __name__ == "__main__":
    unittest.main()
