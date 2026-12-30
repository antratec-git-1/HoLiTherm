"""Tests for the page itself (web/): the four big tabs since 0.5.29 – Haustechnik, Video, Verbrauch, Einrichtung –, the start
picture before them since 0.5.32, and that its parts fit together: every place the script draws into is there, every button
has something to do, and no text sends anyone to a place that is gone.

They only read the files. How the page looks and what a tap really does, in Safari or on a phone, they do not know.
"""
from __future__ import annotations

import re
import sys
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from heizapp import ruhe, valve  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
LOOKS = (ROOT / "web" / "looks.js").read_text(encoding="utf-8")
PANEL = (ROOT / "web" / "panel.js").read_text(encoding="utf-8")   # the start picture
ALL = SCRIPT + LOOKS + PANEL
STYLE = (ROOT / "web" / "style.css").read_text(encoding="utf-8")

VOID = {"meta", "link", "img", "input", "br", "hr"}


class Tree(HTMLParser):
    """Every element of index.html: its name, its attributes, the ids it lies in and its text."""

    def __init__(self, page: str):
        super().__init__()
        self.found, self.open = [], []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        item = {"tag": tag, "attrs": attrs, "text": "", "inside": [x["attrs"].get("id") for x in self.open]}
        self.found.append(item)
        if tag not in VOID:
            self.open.append(item)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        while self.open.pop()["tag"] != tag:
            pass

    def handle_data(self, data):
        for item in self.open:
            item["text"] += data

    def with_attr(self, name: str) -> list[dict]:
        return [x for x in self.found if name in x["attrs"]]


TREE = Tree(PAGE)
IDS = [x["attrs"]["id"] for x in TREE.with_attr("id")]


def function(name: str, script: str = SCRIPT) -> str:
    """The source of one function (of app.js), up to the brace at the start of a line that ends it."""
    return re.search(rf"^(?:async )?function {name}\(.*?^}}", script, re.M | re.S)[0]


class PageTest(unittest.TestCase):
    def test_four_big_tabs(self):
        tabs = TREE.with_attr("data-view")
        self.assertEqual([x["attrs"]["data-view"] for x in tabs], ["home", "video", "usage", "setup"])
        for tab, word in zip(tabs, ("Haustechnik", "Video", "Verbrauch", "Einrichtung")):
            self.assertEqual(tab["tag"], "button")
            self.assertTrue(tab["text"].strip().startswith(word), tab["text"])
            self.assertNotIn("front", tab["inside"])   # the same bar on every page, the setup too
            self.assertNotIn("setup", tab["inside"])
        where = {x["attrs"]["id"]: x["inside"] for x in TREE.with_attr("id")}
        for view in ("home", "video", "usage"):   # what everyone sees lies outside the setup
            self.assertIn("front", where[view])
            self.assertNotIn("setup", where[view])
        self.assertNotIn("front", where["setup"])
        kept = re.search(r"let view = \[(.*?)\]", SCRIPT)[1]   # after a reload the same tab again
        self.assertEqual(re.findall(r'"(\w+)"', kept), ["home", "video", "usage", "setup"])

    def test_the_start_picture_comes_first(self):
        """Switched on, HoLiTherm opens with it (every other page is kept for a reload, see above); it stands beside the four
        tabs' pages, brings its own way to them, and „HoLiTherm“ at the top of those leads back."""
        self.assertIn('function firstView() { return startColor() ? "start" : "home"; }', SCRIPT)
        self.assertIn(": firstView();", SCRIPT[SCRIPT.index("let view = "):][:300])
        place = next(x for x in TREE.with_attr("id") if x["attrs"]["id"] == "start")
        self.assertEqual((place["tag"], place["text"], "hidden" in place["attrs"]), ("main", "", True))
        self.assertFalse({"front", "setup"} & set(place["inside"]))
        self.assertIn('document.querySelectorAll("#views button")', function("panelHTML", PANEL))   # the same four
        back = [x for x in TREE.with_attr("data-action") if x["attrs"]["data-action"] == "to-start"]
        self.assertEqual([x["text"] for x in back], ["HoLiTherm"])
        self.assertIn('case "to-start": return openView(firstView());', SCRIPT)
        order = [x["attrs"].get("src") for x in TREE.with_attr("src") if x["tag"] == "script"]
        self.assertEqual(order, ["looks.js", "panel.js", "app.js"])   # app.js opens the page: the others are there by then
        self.assertIn("panel.css", [x["attrs"].get("href") for x in TREE.with_attr("href")])

    def test_nothing_of_it_runs_on_behind_another_page(self):
        self.assertIn('if (name === "start") openPanel(); else closePanel();', function("showView"))
        self.assertIn('document.getElementById("start").innerHTML = panel.shape = "";', function("closePanel", PANEL))
        self.assertIn('if (view === "start") return renderPanel();', function("render"))
        self.assertEqual(PANEL.count("setInterval("), 1)   # the calm messages take turns – only while it is seen:
        self.assertRegex(PANEL, r'setInterval\(\(\) => \{[^}]*?if \(view !== "start" \|\| document\.hidden')

    def test_the_tabs_of_the_setup(self):
        tabs = TREE.with_attr("data-tab")
        self.assertEqual([x["text"] for x in tabs], ["Räume", "Heizpläne", "Geräte", "Verbindungen", "System"])
        names = [x["attrs"]["data-tab"] for x in tabs]
        self.assertEqual([i for i in IDS if i.startswith("tab-")], [f"tab-{n}" for n in names])   # each has its section …
        for name in names:
            self.assertIn("setup", next(x["inside"] for x in TREE.with_attr("id") if x["attrs"]["id"] == f"tab-{name}"))
        drawn = re.search(r"for \(const name of \[(.*?)\]\) \{\s*const sec = document\.getElementById\(\"tab-\"", SCRIPT)[1]
        self.assertEqual(re.findall(r'"(\w+)"', drawn), names)   # … and the script shows one and hides the others

    def test_the_six_parts_of_system(self):
        """„System“ (since 0.5.30): Update, Sicherung (0.5.34), Handy (0.5.45), Protokoll, Aussehen, Über – each on its own, the
        update button first."""
        parts = re.findall(r'\["(\w+)", "([^"]+)"\]', re.search(r"^const SYSTEM_PARTS = (.*?);", SCRIPT, re.M | re.S)[1])
        self.assertEqual(parts, [("update", "Update"), ("backup", "Sicherung"), ("phones", "Handy"), ("logs", "Protokoll"),
                                 ("look", "Aussehen"), ("about", "Über")])
        drawn = function("renderSystem")
        cards = {"update": "updateCardHTML", "backup": "backupCardHTML", "phones": "phonesCardHTML", "logs": "logsCardHTML",
                 "look": "lookCardHTML", "about": "aboutCardHTML"}
        shown = dict(re.findall(r'systemTab === "(\w+)" \? (\w+)\(\)', drawn))
        shown["update"] = re.search(r": (\w+)\(state\.app\)\)\);", drawn)[1]   # what is left when it is none of the others
        self.assertEqual(shown, cards)
        for card in cards.values():   # … and nowhere else on the page
            uses = len(re.findall(rf"(?<!function ){card}\(", ALL))
            self.assertEqual(uses, 1, card)
        # who had one of the two tabs of 0.5.29 open finds the same thing again – after the update too
        self.assertIn('if (["logs", "about"].includes(tab)) {', SCRIPT)
        self.assertIn('systemTab = tab === "about" ? "about" : "update";', SCRIPT)

    def test_every_place_is_there(self):
        self.assertEqual([i for i, n in Counter(IDS).items() if n > 1], [])
        made = set(re.findall(r'\bid="([\w-]+)"', ALL))   # drawn by the script itself
        for name in set(re.findall(r'getElementById\("([\w-]+)"\)', ALL)) - {"tab-"}:
            self.assertIn(name, set(IDS) | made)
        for name in set(re.findall(r"""querySelector(?:All)?\(["']#([\w-]+)""", ALL)):
            self.assertIn(name, set(IDS) | made)

    def test_every_button_does_something(self):
        asked = set(re.findall(r'data-action="([\w-]+)"', PAGE + ALL))
        done = set(re.findall(r'\bcase "([\w-]+)"', SCRIPT)) | set(re.findall(r'dataset\.action === "([\w-]+)"', SCRIPT))
        own = set(re.findall(r'\bcase "([\w-]+)"', function("panelTap", PANEL)))   # the start picture's: pn-…
        asked |= {f"pn-{key}" for key in re.findall(r'\bkey\("(\w+)", ', function("roomsHTML", PANEL))}
        self.assertGreater(len(asked), 100)
        self.assertEqual({x for x in asked if x.startswith("pn-") and x != "pn-"}, own)
        self.assertEqual({x for x in asked if not x.startswith("pn-")} - done, set())

    def test_no_picture_without_a_tap_or_its_switch(self):
        """„Video“ only draws cards: the picture of a camera is asked for in the sheet that a tap opens – or on its card, but
        only with „Vorschaubild“ on, while the page is seen, and at most four at once."""
        cards = function("renderVideo")
        self.assertIn('data-action="cam-open"', cards)
        self.assertIn('role="switch" data-action="cam-preview"', cards)
        for picture in ("<img", "<video", "/live", "/preview", "api("):
            self.assertNotIn(picture, cards)
        self.assertIn("state.remote.afar", cards)   # … and from afar there is not even a card
        self.assertEqual({f: function(f).count("feedCamera(") for f in ("feedCamera", "playCamera", "runCard")},
                         {"feedCamera": 1, "playCamera": 1, "runCard": 1})   # a tap, or the card – there is no third way
        self.assertEqual(ALL.count("feedCamera("), 3)
        self.assertEqual(ALL.count("runCard(id)"), 2)   # itself, and where it is decided:
        runs = function("followCards")
        self.assertIn("document.hidden || far ? []", runs)
        self.assertIn("cameras.filter(c => c.preview &&", runs)
        self.assertIn(".slice(0, CAM_CARDS)", runs)
        card = function("peekHTML", PANEL)   # the start picture's card is the same: a tap, or the switch
        self.assertIn('data-action="cam-open"', card)
        for picture in ("<img", "<video", "/live", "/preview", "api("):
            self.assertNotIn(picture, card)
        self.assertIn("s.remote.afar ? []", function("panelParts", PANEL))   # … and from afar no card at all

    def test_calibrating_by_a_room_sensor(self):
        """„Kalibrieren“ asks the app for the room sensors and what they measure; one's own thermometer stays possible, and
        „Laufend nachstellen“ is off until someone ticks it."""
        self.assertIn('api("GET", `api/heaters/${encodeURIComponent(f.id)}/calibrate`)', function("loadCalib"))
        self.assertIn("follow: false", function("openCalib"))
        choice = function("calibChoiceHTML")
        self.assertRegex(choice, r'<select data-field="by">')
        self.assertIn('<option value="" ${f.by === "" ? "selected" : ""}>Eigenes Thermometer</option>', choice)
        self.assertRegex(function("calibBySensorHTML"), r'type="checkbox" data-field="follow" \$\{f\.follow \? "checked"')
        self.assertIn('data-field="measured"', function("calibByHandHTML"))
        self.assertIn('["by", "follow"].includes(t.dataset.field)', SCRIPT)   # at „change“
        self.assertIn("calibAgain();", function("refresh"))                   # the values go on while it is open

    def test_calibrating_when_the_moment_fits(self):
        """„Jetzt kalibrieren“ always calibrates at once. At a moment that does not fit there is a second button that leaves it to
        the app – not if it is noted already –, and the form says what each of them does. What the app is still going to do by
        itself stands on its own, with the button that ends that – then the form stays open, so that one sees that it is gone."""
        form = function("calibFormHTML")
        self.assertIn('data-action="calib-save" ${saving || !ready ? "disabled" : ""}>${\n        '
                      'saving ? "kalibriere …" : "Jetzt kalibrieren"}</button>', form)
        self.assertIn("const wait = !!chosen && !chosen.now && chosen.measured != null\n    && !(h.later &&", form)
        self.assertRegex(form, r'\$\{wait \? `<button data-action="calib-wait"[^`]*>Erst, wenn es passt</button>`')
        self.assertIn('<button data-action="calib-cancel">Schließen</button>', form)
        self.assertNotIn("calib-stop", form)
        self.assertNotIn("Abbrechen", form)
        self.assertIn("${calibByItselfHTML(h, saving)}", form)
        itself = function("calibByItselfHTML")
        self.assertIn('data-action="calib-stop"', itself)
        self.assertIn('!l ? "Nicht mehr nachstellen" : l.rough ? "Nicht mehr nachrechnen" : "Vormerkung löschen"', itself)
        send = function("saveCalib")
        self.assertIn("jetzt: !wait }", send)
        self.assertIn('Object.keys(body).join() === "laufend") Object.assign(f, { follow: false, at: 0 });', send)
        self.assertIn('case "calib-save": return saveCalib(null);\n    case "calib-wait": return saveCalib(null, true);', SCRIPT)
        self.assertIn('${s.now ? "" : calibNotNowHTML(s, wait)}', function("calibBySensorHTML"))
        why = function("calibNotNowHTML")
        for part in ("${esc(why)}", "${untilWords(s)}", "<b>Jetzt kalibrieren</b>", "<b>Erst, wenn es passt:</b>"):
            self.assertIn(part, why)
        self.assertIn("${laterWords(l)} Gerade: ${esc(l.why)}", function("laterHTML"))
        self.assertEqual(SCRIPT.count("${laterHTML(h)}"), 2)   # a thermostat and an AeroFlow
        self.assertIn("c.why ?", function("calibByHandHTML"))

    def test_a_room_that_does_not_get_warm(self):
        """The start picture says it with the short words the app sends along (heizapp.service: brief) – and does not say at the
        same time that this room is just getting warmer."""
        news = function("panelNews", PANEL)
        self.assertIn("} else if (n.brief) {", news)
        self.assertIn('tone: n.id === "kalt" ? "bad" : "note"', news)
        self.assertIn("head: n.brief[0], text: n.brief[1], button", news)   # with „OK“, as every notice
        self.assertIn('heatNow(g).heating && !g.heaters.some(h => h.cold === "offen")', function("panelCalm", PANEL))

    def test_the_ways_a_thermostat_regulates(self):
        """The buttons send exactly what the app takes (heizapp.service.REGULATIONS, heizapp.w600.Thermostat.set_regulation)."""
        ways = lambda name: re.findall(r'(?:way|mode)\("(\w+)", "([^"]+)"\)', function(name))   # noqa: E731
        self.assertEqual(ways("w600HTML"), [("werk", "Ab Werk"), ("gleich", "Gleichmäßig")])

    def test_what_it_says_about_gleichmaessig_is_so(self):
        """The numbers in the texts are those of heizapp.valve and heizapp.ruhe."""
        words = " ".join(re.sub(r'" \+\s+"', "", function("regulationHTML")).split())
        self.assertIn(f"wenn es {valve.COLD // 10} °C zu kalt ist, ganz zu, wenn es {valve.HOT // 10} °C zu warm ist", words)
        self.assertIn(f"(r.heat >= {valve.CAPS[0]} ?", words)
        calm = " ".join(re.sub(r'" \+\s+"', "", function("calmBodyHTML")).split())
        self.assertIn(f"beim SONOFF unter {ruhe.SHUT[False][1]} %", calm)
        self.assertIn(f"beim Aqara unter {ruhe.SHUT[True][1]} %", calm)
        self.assertIn(f"von {ruhe.FROM} bis {ruhe.UNTIL} Uhr, wenn es seit zwei Stunden warm ist", calm)
        self.assertEqual((ruhe.SETTLE, ruhe.DAYS), (2 * 3600, 7))
        self.assertIn(f"calm ? {ruhe.DAYS} : 1", function("renderHistory"))

    def test_the_calm_comparison(self):
        """„Ruhe-Vergleich“ (ab 0.5.42) is with the thermostats. A day of it leads back to it, another tab closes both; it is not
        read anew every minute, as a day of today is: it takes the recording of a whole month."""
        self.assertIn('data-action="calm-open"', function("heatersCardHTML"))
        self.assertIn('case "calm-day": return openDeviceHistory(t.dataset.heater, t.dataset.day);', SCRIPT)
        self.assertIn('back = hist && hist.kind === "calm" ? hist : null', function("openDeviceHistory"))
        self.assertIn("hist = (all !== true && hist.back) || null;", function("closeHistory"))
        self.assertIn("closeHistory(true);", function("showView"))
        self.assertIn('if (hist && hist.kind !== "calm" && !document.hidden', SCRIPT)
        for name in ("changes", "way", "off_by", "hours"):   # what heizapp.ruhe.day says
            self.assertIn(f"x.{name}", function("calmBodyHTML"))

    def test_all_plans_at_once(self):
        """The button is always with the plans, above the rooms only while one waits for it. The list below says of every heater
        what became of the last „Senden“ – one that is not in use comes first: whatever was sent before no longer counts."""
        card = function("sendAllHTML")
        self.assertIn('data-action="send-all-plans"', card)
        self.assertIn("const list = always ? sentListHTML()", card)
        self.assertEqual((SCRIPT.count("sendAllHTML(true)"), SCRIPT.count("sendAllHTML(false)")), (1, 1))
        self.assertIn('api("POST", "api/plans/send")', function("sendAllPlans"))
        words = function("sentWords")
        order = [words.index(x) for x in ("h.inactive)", "!room)", "!room.plan)", "!h.writable)", "!s.ok)", "h.plan_current)")]
        self.assertEqual(order, sorted(order))
        self.assertIn("[...g.heaters, ...g.idle]", function("sentListHTML"))   # all of them
        has = re.search(r"const W600_HAS = \{(.*?)\};", SCRIPT, re.S)[1]   # the page has words for every state of a W600's plan
        way = (ROOT / "heizapp" / "w600.py").read_text(encoding="utf-8").split("def _plan_state(")[1].split('"""')[1]
        self.assertEqual(set(re.findall(r'(\w+): "', has)), set(re.findall(r"„(\w+)“ –", way)))
        self.assertEqual(len(re.findall(r'(\w+): "', has)), 5)

    def test_a_heater_that_is_not_in_use(self):
        """„Inaktiv setzen“ at both kinds of heaters and in the list; a running one is asked about first, and „Abbrechen“ changes
        nothing. In a room only those in use count."""
        self.assertEqual(SCRIPT.count("${statusRowHTML(h)}"), 2)   # a thermostat and an AeroFlow
        for name in ("statusRowHTML", "sentListHTML"):
            self.assertIn("idleButton(h)", function(name), name)
        press = function("setInactive")
        self.assertLess(press.index("if (!answer) return;"), press.index('api("POST"'))
        self.assertIn('body.off = answer === "off"', press)
        self.assertIn("idle: all.filter(h => h.inactive)", function("groups"))
        self.assertIn("filter(h => !h.inactive)", function("deviceCount", PANEL))

    def test_deleting_is_in_sight(self):
        """„Löschen“ (since 0.5.44) is on the card of every device and phone – at a heater, a room sensor and a room beside
        „Bearbeiten“. Up to then one had to open „Bearbeiten“ to find it: no form has it any more."""
        beside = lambda name: re.sub(r"\s+", " ", function(name))   # noqa: E731
        self.assertIn('data-action="dev-edit">Bearbeiten</button>${ deleteButton("dev-delete", removing)}',
                      beside("heaterTileHTML"))
        self.assertIn('data-action="sensor-edit">Bearbeiten</button>${deleteButton("sensor-delete", removing)}',
                      beside("sensorTileHTML"))
        self.assertIn('data-action="room-edit" data-room="${esc(r.id)}">Bearbeiten</button><button class="small danger" '
                      'data-action="room-delete" data-room="${esc(r.id)}">Löschen</button>', beside("renderRoomView"))
        self.assertRegex(beside("renderPlans"), r'data-action="plan-edit">Bearbeiten<.*data-action="plan-delete">Löschen<')
        for form in ("deviceFormHTML", "sensorFormHTML", "roomFormHTML"):
            self.assertNotIn("delete", function(form), form)
        for card, action in (("plugTileHTML", "plug-remove"), ("cameraTileHTML", "cam-remove"), ("lightTileHTML", "light-remove"),
                             ("detectorTileHTML", "detector-remove"), ("contactTileHTML", "contact-remove"),
                             ("buttonTileHTML", "button-remove"), ("addZigbeeItemHTML", "zigbee-forget"),
                             ("zigbeeDeviceHTML", "zigbee-forget"), ("matterFoundHTML", "matter-forget"),
                             ("matterDeviceHTML", "matter-forget"), ("phoneTileHTML", "phone-remove")):
            self.assertIn(f'deleteButton("{action}", ', function(card), card)

    def test_deleting_asks_first(self):
        """Every „Löschen“ asks and names in its question what goes; „Abbrechen“ comes first and changes nothing."""
        ways = {"deleteDevice", "deleteSensor", "deleteRoom", "deletePlan", "removePlug", "removeCamera", "removeLight",
                "removeDetector", "removeContact", "removeButton", "zigbeeForget", "matterForget", "phoneRemove"}
        buttons = 'buttons: [{ label: "Abbrechen", value: null }, { label: "Löschen", value: "yes", cls: "danger-solid" }]'
        for name in ways:
            does = function(name)
            asks, says = does.index("await ask({"), re.search(r"if \((!?)yes\)", does)
            done = [does.find(x) for x in ('api("DELETE"', "await zigbeeUnpair(", 'api("POST"')]
            self.assertLess(asks, says.start(), name)
            self.assertLess(says.start(), min(x for x in done if x >= 0), name)
            self.assertIn("löschen?", does[asks:says.start()], name)
            self.assertIn(buttons, does[asks:says.start()], name)
        # nothing else deletes, but for the PIN („PIN entfernen“, asked about too) – and about a device that does not answer
        # the page asks a second time
        others = set(re.findall(r"^(?:async )?function (\w+)\(", SCRIPT, re.M)) - ways
        self.assertEqual({x for x in others if 'api("DELETE"' in function(x)}, {"pinSettings"})
        self.assertIn("Trotzdem löschen?", function("zigbeeUnpair"))

    def test_no_text_names_a_place_that_is_gone(self):
        gone = re.compile(r"Startseite|Heizungsansicht|einfachen? Ansicht|„Strom“ ›|Tab „Strom“|Einrichtung“ oben rechts|"
                          r"Protokoll und Update|Einrichtung › Über|Tab „Über“")
        before = re.compile(r"bis 0\.5\.28|[Ii]n 0\.5\.29")   # the README and a comment say what it was called then
        files = [p for p in (ROOT / "web").iterdir() if p.suffix in (".html", ".js", ".css")]
        files += [*(ROOT / "heizapp").glob("*.py"), ROOT / "install.py", ROOT / "freigeben.py", ROOT / "README.md"]
        self.assertGreater(len(files), 20)
        for path in files:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not before.search(line):
                    self.assertIsNone(gone.search(line), f"{path.name}:{number}: {line.strip()[:140]}")

    def test_the_badge_is_on_haustechnik(self):
        """The notices („… ist fertig“) are there – from the other tabs their number says so."""
        where = {x["attrs"]["id"]: x["inside"] for x in TREE.with_attr("id")}
        self.assertIn("home", where["notices"])
        self.assertEqual([x["attrs"]["data-view"] for x in TREE.with_attr("data-view") if re.search(
            rf'data-view="{x["attrs"]["data-view"]}".*?</button>', PAGE, re.S)[0].count('id="views-badge"')], ["home"])
        for both in ("home-banner", "help-bar"):   # the red banner and the Fernhilfe above all three front tabs
            self.assertIn("front", where[both])
            self.assertNotIn("home", where[both])


if __name__ == "__main__":
    unittest.main()
