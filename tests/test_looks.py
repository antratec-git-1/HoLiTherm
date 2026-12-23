"""Tests for „Aussehen“ (0.5.22): the colours of the page – chosen for the whole household, kept on the Pi – and for the
colours themselves.

LookTest asks the server. LooksFileTest reads web/looks.css like a browser: which value every name has in every look, by day
and by night, and whether what stands on what can be read (contrast after WCAG 2, see-through colours laid over every colour
that can lie below). How it looks in a real browser, on a phone or on an old tablet, these tests do not know.
"""
from __future__ import annotations

import itertools
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from heizapp.server import make_server  # noqa: E402
from heizapp.service import Service  # noqa: E402

CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "web" / "looks.css").read_text(encoding="utf-8"), flags=re.S)
STYLE = re.sub(r"/\*.*?\*/", "", (ROOT / "web" / "style.css").read_text(encoding="utf-8"), flags=re.S)


class LookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conf, self.data = self.tmp / "heizungen.conf", self.tmp / "data.json"
        self.conf.write_text("")
        self.start()

    def start(self):
        self.service = Service(str(self.conf), str(self.data), poll_interval=3600)
        server = make_server(self.service, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, path: str, body=None) -> tuple[int, str]:
        req = urllib.request.Request(self.base + path, method="GET" if body is None else "PUT",
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return res.status, res.read().decode()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read().decode()

    def look(self) -> tuple[str, str]:
        """What the page is told – and what it is delivered in."""
        page = self.ask("/")[1]
        self.assertEqual(page, self.ask("/index.html")[1])
        return json.loads(self.ask("/api/state")[1])["look"], re.search(r'<html[^>]* data-look="(\w+)"', page)[1]

    def test_chosen_for_everyone_and_kept(self):
        self.assertEqual(self.look(), ("klar", "klar"))                       # the standard
        with self.assertLogs("heizapp.service", "INFO") as seen:
            status, answer = self.ask("/api/look", {"look": "grau"})
            self.ask("/api/look", {"look": "grau"})                            # the same again: nothing new
        self.assertEqual((status, json.loads(answer)["look"]), (200, "grau"))
        self.assertIn("„Graustufen“ gilt jetzt für alle", json.loads(answer)["message"])
        self.assertEqual([r.getMessage() for r in seen.records], ["Aussehen: Die Seite hat jetzt die Farben „Graustufen“"])
        self.assertEqual(self.look(), ("grau", "grau"))
        self.assertEqual(json.loads(self.data.read_text(encoding="utf-8"))["settings"]["look"], "grau")
        self.start()                                                           # the Pi starts again
        self.assertEqual(self.look(), ("grau", "grau"))

    def test_only_looks_that_exist(self):
        for wrong in ({"look": "sonnig"}, {"look": ""}, {"look": None}, {"look": ["grau"]}, {"look": '"><script>'}, {}):
            status, answer = self.ask("/api/look", wrong)
            self.assertEqual((status, json.loads(answer)["error"]), (400, "Dieses Farbschema gibt es nicht."), wrong)
        self.assertEqual(self.look(), ("klar", "klar"))
        for stored in ("sonnig", '"><script>', 7, ["grau"], None):             # e.g. chosen in a later version, then back
            with self.service.store.edit() as d:
                d.setdefault("settings", {})["look"] = stored
            self.assertEqual(self.look(), ("klar", "klar"), stored)

    def test_belongs_to_the_setup(self):
        self.ask("/api/setup/pin", {"pin": "1234"})
        status, answer = self.ask("/api/look", {"look": "glas"})
        self.assertEqual((status, json.loads(answer)["pin_required"]), (403, True))
        self.assertEqual(self.look(), ("klar", "klar"))                       # seen without the PIN, not changed


# ---------------------------------------------------------------- the colours

def number(text: str) -> tuple:
    """#rrggbb or rgba(r, g, b, a) → (r, g, b, a)."""
    if text.startswith("#"):
        return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    return tuple(float(x) for x in re.fullmatch(r"rgba\(([^)]+)\)", text)[1].split(","))


def over(top: tuple, ground: tuple) -> tuple:
    return tuple(t * top[3] + g * (1 - top[3]) for t, g in zip(top[:3], ground)) + (1.0,)


def linear(colour: tuple) -> list[float]:
    return [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in (x / 255 for x in colour[:3])]


def contrast(a: tuple, b: tuple) -> float:
    dark, light = sorted(sum(k * v for k, v in zip((.2126, .7152, .0722), linear(c))) for c in (a, b))
    return (light + .05) / (dark + .05)


class Colours:
    """One look by day or by night: what the names in looks.css stand for."""

    def __init__(self, key: str, shade: str):
        self.key, self.shade, self.names = key, shade, {}
        for block in ("[data-look]", f'[data-look="{key}"]', f'[data-look="{key}"][data-shade="{shade}"]'):   # weak to strong
            for selector, rules in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
                if selector.strip() == block:
                    self.names.update(re.findall(r"--([\w-]+):\s*([^;]+);", rules))

    def text(self, name: str) -> str:
        return re.sub(r"var\(--([\w-]+)\)", lambda m: self.text(m[1]), self.names[name])

    def on(self, name: str, grounds: list[tuple]) -> list[tuple]:
        """The colour of a surface, laid over each of the grounds."""
        return [over(number(self.text(name)), g) for g in grounds]

    def page(self) -> list[tuple]:
        """Every colour of the ground behind everything (a gradient has several)."""
        bg = number(self.text("bg"))
        return [over(number(c), bg) for c in re.findall(r"#\w{6}", self.text("ground"))] + (
            [bg] if "transparent" in self.text("ground") else [])

    def warmth(self) -> list[tuple]:
        """The colours of 10 to 27 °C, as looks.js mixes them."""
        points = [(float(t), number(c)) for t, c in re.findall(r"([\d.]+) (#\w{6})", self.text("warmth"))]
        result = []
        for t in (x / 2 for x in range(20, 55)):
            t = min(max(t, points[0][0]), points[-1][0])
            (t0, c0), (t1, c1) = next(pair for pair in zip(points, points[1:]) if t <= pair[1][0])
            result.append(tuple(a + (b - a) * (t - t0) / (t1 - t0) for a, b in zip(c0, c1)))
        return result

    def pairs(self):
        """(what, colour, everything it can stand on, contrast it needs) – text 7, secondary and big text 4.5, symbols 3."""
        by_day, by_night = (self.key == "kraeftig" and self.shade == s for s in ("light", "dark"))   # tiles in --tint
        page, cards = self.page(), self.on("panel", self.page()) + self.on("card", self.page())
        warm = self.warmth() if by_day else self.on("tile", page)
        off = self.on("tile-off", page)
        inset, pill = self.on("inset", warm) + self.on("inset-off", off), self.on("pill", warm + off + cards)
        tiles, plain = warm + off, page + cards
        badge = self.on("badge", warm) + (self.warmth() if by_night else [])
        yield "text", plain + tiles + inset + pill + self.on("accent-soft", cards), 7
        yield "muted", plain + tiles + inset + pill, 4.5
        yield "primary", plain + inset + warm, 4.5
        yield "primary", off, 3
        yield "on-primary", self.on("primary", cards), 7
        yield "chosen", self.on("chosen-soft", cards), 4.5
        yield "accent", plain + self.on("accent-soft", cards), 4.5
        yield "heat", inset + pill + cards, 3
        yield "on-badge", badge, 7
        yield "danger", plain + inset, 4.5
        yield "on-danger", self.on("danger-fill", page), 7
        yield "ok", plain, 4.5
        yield "cold", pill, 7
        yield "cold", tiles + inset, 3                 # the symbol of a sensor
        yield "warm", pill, 7
        yield "pill-line", tiles + cards + pill, 3
        yield "on-hint", self.on("hint", plain + tiles), 7
        yield "on-bad", self.on("bad", plain), 7
        yield "on-tile-off", off, 4.5
        yield "lamp", tiles + inset + cards, 3
        yield "sym-off", tiles + inset + cards, 3
        yield "plug-on", inset + cards, 3
        yield "off", cards, 3                          # the dot of something without connection
        for name in ("num-warm", "num-cool") + (("num-on",) if "num-on" in self.names else ()):
            yield name, warm, 4.5
        for name in ("ho", "li", "therm"):
            yield name, page, 4.5
        yield "chart-power", cards + inset, 4.5        # also as text
        for name in ("chart-heat", "chart-win", "chart-valve", "chart-room"):
            yield name, self.on("card", page), 3
        yield "plan-ink", self.warmth(), 7
        if by_night:
            for colour in self.warmth():               # number and edge in the colour of the warmth
                yield colour, warm, 7

    def __str__(self) -> str:
        return f"{Service.LOOKS[self.key]}, {'hell' if self.shade == 'light' else 'dunkel'}"


ALL = [Colours(key, shade) for key in Service.LOOKS for shade in ("light", "dark")]

# How the three kinds of colour blindness see a colour (Machado, Oliveira and Fernandes 2009, full strength; on linear light)
SIGHTS = {"normal": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
          "rotblind": ((.152286, 1.052583, -.204868), (.114503, .786281, .099216), (-.003882, -.048116, 1.051998)),
          "grünblind": ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881)),
          "blaublind": ((1.255528, -.076749, -.178779), (-.078411, .930809, .147602), (.004733, .691367, .303900))}
# greys told apart by their form: the sensor is a dotted line, an open window a bar in the strip below, the valve has a strip
# of its own
FORM = {"grau": {("chart-win", "chart-room"), ("chart-valve", "chart-room"), ("chart-valve", "text"), ("chart-heat", "text"),
                 ("chart-win", "chart-valve"), ("chart-heat", "chart-valve")},
        "signal": {("chart-win", "chart-room")}}


def oklab(colour: tuple, sight) -> tuple:
    r, g, b = (max(0, min(1, sum(k * v for k, v in zip(row, linear(colour))))) for row in sight)
    x, y, z = ((p * r + q * g + s * b) ** (1 / 3) for p, q, s in (
        (.4122214708, .5363325363, .0514459929), (.2119034982, .6806995451, .1073969566),
        (.0883024619, .2817188376, .6299787005)))
    return (.2104542553 * x + .7936177850 * y - .0040720468 * z, 1.9779984951 * x - 2.4285922050 * y + .4505937099 * z,
            .0259040371 * x + .7827717662 * y - .8086757660 * z)


class LooksFileTest(unittest.TestCase):
    def test_the_same_looks_everywhere(self):
        script = (ROOT / "web" / "looks.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'^  \["(\w+)", "([^"]+)", "', script, flags=re.M), list(Service.LOOKS.items()))
        self.assertEqual(sorted(re.findall(r'^\[data-look="(\w+)"\]\[data-shade="(\w+)"\] \{', CSS, flags=re.M)),
                         sorted((c.key, c.shade) for c in ALL))

    def test_every_name_has_a_colour(self):
        """Every look, by day and by night, says all that style.css asks for – and style.css has no colours of its own."""
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        used = {n for n in re.findall(r"var\(--([\w-]+)\)", STYLE) if f"--{n}:" not in script} - {"radius"}   # app.js sets some
        for c in ALL:
            self.assertEqual(used - set(c.names), set(), c)
            for name in c.names:
                self.assertNotIn("var(", c.text(name))
        self.assertEqual(re.findall(r"#[0-9a-f]{3,8}\b", STYLE), ["#fff", "#fff"])   # behind the logo and a QR code

    def test_old_tablets(self):
        """What an iPad with iPadOS 13 or 14 does not know must not be needed."""
        for new in (":has(", ":is(", ":where(", "color-mix(", "oklch(", " inset: "):
            self.assertNotIn(new, CSS)

    def test_everything_can_be_read(self):
        for c in ALL:
            for name, grounds, least in c.pairs():
                for ground in grounds:
                    colour = over(number(c.text(name)) if isinstance(name, str) else name, ground)
                    if contrast(colour, ground) < least:
                        self.fail(f"{c}: {name} {tuple(map(round, colour[:3]))} auf {tuple(map(round, ground[:3]))} "
                                  f"nur {contrast(colour, ground):.2f} : 1, nötig {least} : 1")

    def test_charts_for_colour_blind_eyes(self):
        """What stands in one chart stays apart (OKLab × 100: 15 for normal sight, 8 with each colour blindness)."""
        for c in ALL:
            for marks in (("chart-heat", "chart-win", "chart-valve", "chart-room", "text"), ("chart-power", "chart-heat")):
                for pair in itertools.combinations(marks, 2):
                    if pair in FORM.get(c.key, ()):
                        continue
                    for name, sight in SIGHTS.items():
                        a, b = (oklab(number(c.text(n)), sight) for n in pair)
                        far = 100 * sum((x - y) ** 2 for x, y in zip(a, b)) ** .5
                        self.assertGreaterEqual(far, 15 if name == "normal" else 8, f"{c}: {pair}, {name}")


if __name__ == "__main__":
    unittest.main()
