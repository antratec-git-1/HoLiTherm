"""Meldungen aufs Handy: Jeden neuen Hinweis – „Post ist da“, „Die Waschmaschine ist fertig“, „Wird nicht wärmer“ –
schickt der Pi auch an jedes angemeldete Handy. Dort ploppt er auf wie bei einer App, auch unterwegs.

Ein Konto oder eine App aus dem App Store braucht es nicht, nur eine kleine Seite im Internet (PAGE; ihre Dateien liegen im
Ordner handy/): Browser erlauben Meldungen nur einer Seite mit https, das iPhone nur einer auf dem Home-Bildschirm.

So meldet sich ein Handy an:
1. Einrichtung › System › Handy › „Handy anmelden“ zeigt einen QR-Code mit http://<Pi>/handy/<Code> (invite).
2. Der Pi leitet das Handy auf die Seite im Internet weiter (way). Was es dort wissen muss – der öffentliche Schlüssel dieses
   HoLiTherm, der Code und die Adresse des Pi –, steht hinter dem „#“: Diesen Teil schickt kein Browser an den Server.
3. Die Seite lässt sich vom Dienst des Handy-Herstellers eine Adresse für Meldungen geben und bringt sie zum Pi zurück:
   http://<Pi>/handy/fertig (web/handy.html), von dort kommt sie hierher (join).
Danach schickt der Pi selbst, verschlüsselt und unterschrieben mit seinem eigenen Schlüssel (webpush.py). holitherm.de
erfährt davon nichts.

In data.json steht alles unter „phones“: der Schlüssel, offene Codes und zu jedem Handy seine Adresse und was es schon weiß.
Eine Warteschlange gibt es nicht. Welcher Hinweis da ist und was ein Handy davon noch nicht weiß, wird geschickt – auch
nach einem Neustart, und sobald das Internet wieder da ist. Was bis dahin erledigt ist, kommt nicht mehr.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import suppress
from urllib.parse import urlencode, urlsplit

from . import logs, qr, webpush
from .service import MAIL_AGAIN, ActionError, Service
from .store import new_id

log = logging.getLogger(__name__)
PAGE = "https://www.holitherm.de/handy/"   # a phone's sign-up only holds for exactly this address: it stays for ever
SENDER = "https://www.holitherm.de"        # whom Apple and Google could ask about our messages
LOOK = 10.0              # seconds between two looks at the notices; post is said at once (wake)
FIRST = 12               # seconds from the sign-up to the first message: time to lock the phone
WAIT = (10, 30, 60, 120, 300)   # seconds until the next try when a message did not get away
CODE_HOLDS = 3 * 86400   # seconds a code can be used, by any phone of the household; later only by those that have it already
MAX_CODES, MAX_PHONES = 10, 20
FORGET = 3600            # seconds after which a notice that was gone counts as new again
KINDS = ("iPhone", "iPad", "Android-Handy", "Mac", "Computer")
HOME_NETS = [ipaddress.ip_network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")]
OLD_CODE = ("Dieser Code gilt nicht mehr. Öffne HoLiTherm und tippe unter „Einrichtung“, „System“, „Handy“ noch einmal auf "
            "„Handy anmelden“.")
GONE = "Dieses Handy ist nicht mehr angemeldet."


def home_address(host: str | None) -> str:
    """„http://holitherm.local“ – where the phone comes back to: what this computer was just called by (the „Host“ of the
    request). Only an address of the home network; from anywhere else (Fernwartung) it is its name there."""
    try:
        where = urlsplit("//" + (host or ""))
        name, port = where.hostname or "", where.port
        if re.fullmatch(r"[a-z0-9-]{1,63}\.local|localhost", name) or any(ipaddress.ip_address(name) in n for n in HOME_NETS):
            return f"http://{name}" + ("" if port in (None, 80) else f":{port}")
    except ValueError:   # another name, or none at all
        pass
    name = socket.gethostname().split(".")[0].lower()
    return f"http://{name}.local" if re.fullmatch(r"[a-z0-9-]{1,63}", name) else "http://holitherm.local"


def words(notice: dict) -> tuple[str, str]:
    """A notice as a message: what is written in bold, and the rest."""
    text = notice["text"]
    if notice["id"].startswith("batterie-"):
        return "Batterie fast leer", text
    if notice.get("brief"):   # „Wird nicht wärmer“, „Kühler als eingestellt“ (heizapp.kalt)
        return notice["brief"][0], text
    if notice["id"].startswith("post-") or notice.get("plug"):   # „Post ist da – seit 10:42.“, „Die Waschmaschine ist fertig – …“
        head, _, more = text.rpartition(" – ")
        return head, more[:1].upper() + more[1:]
    return "Bitte nachsehen", text


class Phones:
    """The phones that get messages, and the thread that sends them. page, sender, look, connect: for the tests."""

    def __init__(self, service: Service, page: str = PAGE, sender: str = SENDER, look: float = LOOK, connect=None):
        self.service, self.store = service, service.store
        self.page, self.sender, self.look, self.connect = page, sender, look, connect
        self._wake, self._stop = threading.Event(), threading.Event()
        self._sending = threading.Lock()                # one message after the other: each has its number
        self._rest: dict[str, tuple[int, float]] = {}   # phone -> how often it did not work, and when to try again (monotonic)
        self._trouble: dict[str, dict] = {}             # phone -> the last try, if it did not work, and why
        self._absent: dict[tuple[str, str], float] = {}   # (phone, notice) -> since when it is gone
        saved = self.store.copy("phones") or {}
        self._hide(saved.get("key"), *(saved.get("codes") or {}), *(v for x in saved.get("list") or [] for v in _secrets(x)))
        service.on_news = self.wake

    @staticmethod
    def _hide(*values) -> None:   # never in a log
        for value in values:
            logs.keep_secret(value)

    # ------------------------------------------------------------------ sign-up
    def invite(self, home: str) -> dict:
        """„Handy anmelden“: the way for the phone, as a link and as a QR code for its camera."""
        self._page_there()
        code, now = secrets.token_urlsafe(18), time.time()
        self._hide(code)
        with self.store.edit() as d:
            mine = d.setdefault("phones", {})
            if not mine.get("key"):   # the first phone: from now on this HoLiTherm has a key of its own
                mine["key"] = webpush.text64(webpush.new_key())
                self._hide(mine["key"])
            open_ = [(c, t) for c, t in (mine.get("codes") or {}).items() if t > now]
            mine["codes"] = dict([*open_[1 - MAX_CODES:], (code, now + CODE_HOLDS)])
        link = f"{home}/handy/{code}"
        try:
            picture = "data:image/svg+xml;base64," + base64.b64encode(qr.svg(link).encode()).decode()
        except ValueError:   # a very long name of this computer
            picture = None
        return {"link": link, "qr": picture, "at": self.service._iso(now)}

    def _page_there(self) -> None:
        """Without the page the phone would end at „not found“ – and nobody would know why."""
        ask = urllib.request.Request(self.page, method="HEAD", headers={"User-Agent": "HoLiTherm"})
        try:
            with urllib.request.urlopen(ask, timeout=8) as res:
                if res.url == self.page:
                    return
                code = "umgeleitet"
        except urllib.error.HTTPError as exc:
            code = exc.code
        except OSError:
            code = None
        if code:
            why = f"Die Seite zum Anmelden ({urlsplit(self.page).hostname}) antwortet nicht richtig ({code}). Bitte später " \
                  "noch einmal versuchen."
        else:
            why = "Die Seite zum Anmelden ist nicht erreichbar. Hat dieses HoLiTherm Internet? Ohne geht es nicht."
        log.warning("Handy anmelden: %s", why)
        raise ActionError(why, 502)

    def way(self, code: str, home: str) -> str | None:
        """Where a phone with that code goes on – None: the code does not hold (any more)."""
        mine = self.store.copy("phones") or {}
        if (mine.get("codes") or {}).get(code, 0) <= time.time() and all(x["code"] != code for x in mine.get("list") or []):
            return None
        key = webpush.text64(webpush.public(webpush.bytes64(mine["key"])))
        return self.page + "#" + urlencode({"k": key, "c": code, "z": home})

    def join(self, body: dict) -> dict:
        """A phone signs up, or once more after its service gave it another address. Its code allows it – no PIN: „c“ is the
        code, „a“ what the page found out: {e, p, a: the sign-up, i: the phone's own number, g: what it is}."""
        code = body.get("c")
        try:
            said = json.loads(webpush.bytes64(body.get("a")))
            sub, device = {"endpoint": said["e"], "p256dh": said["p"], "auth": said["a"]}, said["i"]
            webpush.check(**sub)
            if not isinstance(code, str) or not re.fullmatch(r"[\w-]{16,64}", device):
                raise ValueError
            kind = said.get("g") if said.get("g") in KINDS else "Handy"
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ActionError("Die Anmeldung ist unvollständig. Bitte noch einmal versuchen.") from exc
        self._hide(code, device, *sub.values())
        there, mail, now = self.service.notices(), self.store.copy("mail") or {}, time.time()
        with self.store.edit() as d:
            mine = d.get("phones") or {}
            phones = mine.get("list") or []
            phone = next((x for x in phones if x["device"] == device), None)
            if (mine.get("codes") or {}).get(code, 0) <= now and not (phone and phone["code"] == code):
                raise ActionError(OLD_CODE, 403)
            again = phone is not None
            if not again:
                if len(phones) >= MAX_PHONES:
                    raise ActionError(f"Mehr als {MAX_PHONES} Handys gehen nicht. Entferne zuerst eines.")
                names = {x["name"] for x in phones}
                name = next(n for n in (kind, *(f"{kind} {i}" for i in range(2, MAX_PHONES + 2))) if n not in names)
                phone = {"id": new_id("handy"), "device": device, "name": name, "only_mail": False, "nr": 0, "told": {}}
                mine["list"] = [*phones, phone]
            phone.update(code=code, sub=sub, at=now, first=now + FIRST)
            phone.pop("gone", None)
            phone["told"].update(_marks(there, mail, now))   # what stands there already is no news
            name = phone["name"]
            self._rest.pop(phone["id"], None)
            self._trouble.pop(phone["id"], None)
        log.info("Meldungen aufs Handy: %s ist %sangemeldet (%s)", name, "wieder " if again else "",
                 webpush.service_name(sub["endpoint"]))
        self.wake()
        return {"name": name, "seconds": FIRST}

    # ------------------------------------------------------------------ Einrichtung › System › Handy
    def view(self) -> list[dict]:
        """For everyone in the home network: nothing secret."""
        iso, out = self.service._iso, []
        for x in self.store.copy("phones", "list") or []:
            last, trouble = x.get("last"), self._trouble.get(x["id"])
            out.append({"id": x["id"], "name": x["name"], "at": iso(x["at"]), "only_mail": x["only_mail"],
                        "gone": iso(x.get("gone")), "last": {"at": iso(last["at"]), "title": last["title"]} if last else None,
                        "trouble": {"at": iso(trouble["at"]), "why": trouble["why"]} if trouble else None})
        return out

    def change(self, phone_id: str, body: dict) -> dict:
        """„Ändern“: its name, and whether it only wants to know of post."""
        name, only = body.get("name"), body.get("only_mail")
        if name is not None and not isinstance(name, str) or only is not None and not isinstance(only, bool):
            raise ValueError("name muss Text sein, only_mail wahr oder falsch")
        name = " ".join((name or "").split())[:40]
        there, mail = self.service.notices(), self.store.copy("mail") or {}
        with self.store.edit() as d:
            phone = _find(d, phone_id)
            if any(x["name"] == name and x["id"] != phone_id for x in d["phones"]["list"]):
                raise ActionError(f"„{name}“ gibt es schon.")
            if phone["only_mail"] and only is False:   # from now on – not everything that stands there
                phone["told"].update(_marks(there, mail, time.time()))
            phone.update(name=name or phone["name"], only_mail=phone["only_mail"] if only is None else only)
        return {"message": "Gespeichert."}

    def remove(self, phone_id: str) -> dict:
        with self.store.edit() as d:
            phone = _find(d, phone_id)
            d["phones"]["list"].remove(phone)
            (d["phones"].get("codes") or {}).pop(phone["code"], None)   # else it could sign up again by itself
        for known in (self._rest, self._trouble):
            known.pop(phone_id, None)
        self._absent = {k: v for k, v in self._absent.items() if k[0] != phone_id}
        log.info("Meldungen aufs Handy: %s ist entfernt", phone["name"])
        return {"message": f"„{phone['name']}“ bekommt keine Meldungen mehr."}

    def test(self, phone_id: str) -> dict:
        """„Probemeldung“: at once – and the answer says whether it got away."""
        answer = self._send(phone_id, "Probemeldung", f"Um {self.service.now():%H:%M} Uhr in HoLiTherm angetippt.", "probe")
        if answer.kind != "ok":
            raise ActionError(answer.why, 502)
        self.wake()   # it works again: what has waited can go, too
        return {"message": "Die Probemeldung ist unterwegs."}

    # ------------------------------------------------------------------ sending
    def start(self) -> None:
        threading.Thread(target=self._run, name="handy-meldungen", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        """Something is new: look now."""
        self._wake.set()

    def _run(self) -> None:
        failed = False
        while not self._stop.is_set():
            self._wake.clear()
            wait = self.look
            try:
                wait = self._look()
                failed = False
            except Exception:   # the thread must never die
                if not failed and not self._stop.is_set():   # once, not every ten seconds
                    log.exception("Fehler bei den Meldungen aufs Handy")
                failed = True
            self._wake.wait(wait)

    def _look(self) -> float:
        """Send each phone what it does not know yet – and say how many seconds later to look again."""
        phones, wait = [x for x in self.store.copy("phones", "list") or [] if not x.get("gone")], self.look
        if not phones:
            return wait
        there, mail = self.service.notices(), self.store.copy("mail") or {}
        for phone in phones:
            soon = [self._rest.get(phone["id"], (0, 0.0))[1] - time.monotonic(), phone.get("first", 0) - time.time()]
            wait = min([wait, *(x for x in soon if x > 0)])
            if soon[0] > 0:
                continue
            with suppress(ActionError):   # removed meanwhile
                for title, text, kind, mark in self._news(phone, there, mail):
                    if self._stop.is_set() or self._send(phone["id"], title, text, kind, mark).kind in ("later", "gone"):
                        break
                self._forget(phone, {n["id"] for n in there})
        return wait

    @staticmethod
    def _news(phone: dict, there: list[dict], mail: dict) -> Iterator[tuple[str, str, str, dict]]:
        now = time.time()
        if phone.get("first") and phone["first"] <= now:
            yield "Geschafft!", "Ab jetzt sagt dir HoLiTherm hier Bescheid.", "start", {}
        for n in there:
            post = n["id"].startswith("post-")
            if phone["only_mail"] and not post:
                continue
            known, mark = phone["told"].get(n["id"]), _marks([n], mail, now)
            if not mark:   # „Geleert“ was tapped just now
                continue
            first, last = mark[n["id"]] if post else (0, 0)
            if known is None or post and (first != known[0] or last - known[1] >= MAIL_AGAIN):   # … or more post, later on
                yield *words(n), "hinweis", mark

    def _send(self, phone_id: str, title: str, text: str, kind: str, mark: dict | None = None) -> webpush.Answer:
        """One message to one phone. mark: what it knows then."""
        with self._sending:
            mine = self.store.copy("phones") or {}
            phone, at = _find({"phones": mine}, phone_id), time.time()
            nr, sub = phone["nr"] + 1, phone["sub"]
            message = {"web_push": 8030, "mutable": True, "notification": {   # this way an iPhone shows it all by itself
                "title": title[:80], "body": text[:600], "navigate": self.page, "lang": "de", "dir": "ltr", "silent": False,
                "tag": f"nr-{nr}", "data": {"nr": nr, "um": int(at * 1000), "art": kind}}}
            answer = webpush.send(sub, message, webpush.bytes64(mine["key"]), self.sender, self.connect)
            self._note(phone, title, answer, time.time() - at)
            if answer.kind != "later":
                with self.store.edit() as d:
                    phone = next((x for x in (d.get("phones") or {}).get("list") or [] if x["id"] == phone_id), None)
                    if phone is None or phone["sub"] != sub:   # removed or signed up anew meanwhile
                        return answer._replace(why=self._why(sub, answer))
                    if answer.kind == "gone":
                        phone["gone"] = at
                    else:   # one that is refused would be refused again
                        phone["told"].update(mark or {})
                        if kind == "start":
                            phone.pop("first", None)
                    if answer.kind == "ok":
                        phone.update(nr=nr, last={"at": at, "title": title})
                        phone.pop("gone", None)   # „Probemeldung“ to one that was gone
            return answer._replace(why=self._why(sub, answer))

    def _note(self, phone: dict, title: str, answer: webpush.Answer, took: float) -> None:
        """What became of it, for the log and for Einrichtung › System › Handy."""
        pid, before = phone["id"], self._trouble.get(phone["id"]) or {}
        if answer.kind in ("ok", "gone"):
            self._rest.pop(pid, None)
            self._trouble.pop(pid, None)
            log.info("Meldung aufs Handy: „%s“ an %s, %s", title, phone["name"], f"angenommen nach {took:.1f} s"
                     if answer.kind == "ok" else f"abgelehnt ({answer.status}): auf dem Handy ausgeschaltet oder gelöscht")
            return
        why = self._why(phone["sub"], answer)
        if answer.kind == "later":
            tries = self._rest.get(pid, (0, 0.0))[0]
            self._rest[pid] = (tries + 1, time.monotonic() + WAIT[min(tries, len(WAIT) - 1)])
        self._trouble[pid] = {"at": time.time(), "why": why}
        if before.get("why") != why:   # not at every try
            log.warning("Meldung aufs Handy: „%s“ an %s ging nicht hinaus. %s (%s %s)", title, phone["name"], why, answer.status,
                        answer.why)

    @staticmethod
    def _why(sub: dict, answer: webpush.Answer) -> str:
        who = webpush.service_name(sub["endpoint"])
        return "" if answer.kind == "ok" else f"{who} ist nicht erreichbar. Hat dieses HoLiTherm Internet?" if not answer.status \
            else "Dieses Handy nimmt keine Meldungen mehr an. Öffne dort HoLiTherm und schalte sie wieder ein." \
            if answer.kind == "gone" else f"{who} nimmt die Meldung gerade nicht an ({answer.status})."

    def _forget(self, phone: dict, there: set[str]) -> None:
        """What has been gone for an hour is news when it comes again. Not at once: after a start it takes a while until
        everything is there, and a battery swings around its limit."""
        now, old = time.monotonic(), []
        for nid in phone["told"]:
            if nid in there:
                self._absent.pop((phone["id"], nid), None)
            elif now - self._absent.setdefault((phone["id"], nid), now) >= FORGET:
                old.append(nid)
        if old:
            with self.store.edit() as d:
                for x in (d.get("phones") or {}).get("list") or []:
                    if x["id"] == phone["id"]:
                        for nid in old:
                            x["told"].pop(nid, None)
            for nid in old:
                self._absent.pop((phone["id"], nid), None)


def _secrets(phone: dict) -> list[str]:
    return [phone["device"], phone["code"], *phone["sub"].values()]


def _find(d: dict, phone_id: str) -> dict:
    phone = next((x for x in (d.get("phones") or {}).get("list") or [] if x["id"] == phone_id), None)
    if phone is None:
        raise ActionError(GONE, 404)
    return phone


def _marks(there: list[dict], mail: dict, now: float) -> dict:
    """What a phone knows once it was told: of post when it came, first and last – of anything else that it is there."""
    out = {}
    for n in there:
        if n["id"].startswith("post-"):
            if post := mail.get(n["id"][len("post-"):]):   # else someone has just tapped „Geleert“
                out[n["id"]] = [post["at"], post["last"]]
        else:
            out[n["id"]] = int(now)
    return out


def for_the_helper(phones: dict) -> dict:
    """„phones“ of data.json for „Protokoll speichern“: without the key, the codes and the phones' addresses."""
    return {"list": [{k: v for k, v in x.items() if k not in ("device", "code", "sub")} for x in phones.get("list") or []]}
