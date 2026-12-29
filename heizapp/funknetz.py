"""„Funknetz prüfen“ (Einrichtung › Verbindungen › Netzwerk, ab 0.5.17): welches Gerät über welche Station funkt, wo der
Funk schwach ist und was dagegen hilft.

Im Zigbee-Netz reichen die Geräte am Stromnetz (Steckdosen, Lampen) Nachrichten weiter. Ein Gerät mit Batterie hängt
immer an einer solchen Station oder direkt am Stick des Pi, und es bleibt dort, bis es sie verliert. Welche das ist,
sagt die Netzkarte von Zigbee2MQTT (bridge/request/networkmap, heizapp.zigbee_net): Es fragt dafür den Stick und jede
Station nach ihren Nachbarn. Jede Zeile der Karte sagt: Diese Station (target) hört jenes Gerät (source) so gut (lqi,
0 bis 255), und was es für sie ist (relationship: 1 = es hängt an ihr).

Was die Karte nicht sagt, behauptet die App auch nicht:
- Eine Station ohne Strom antwortet nicht. Ein Gerät, das an keiner Station hängt, die geantwortet hat, steht unter „Weg
  unbekannt“ – es kann trotzdem funken.
- Manche Stationen sagen für jedes Gerät, das an ihnen hängt, 255, manche 0. Das heißt hier „nicht gesagt“, nicht „gut“
  oder „schwach“.
- Steckdosen und Lampen suchen sich ihren Weg zum Pi selbst und wechseln ihn. Ob eine den Pi gut hört, steht in der
  Karte; über welche andere sie sonst geht, ist aus den Nachbarn geschätzt.

Die Seite zeigt jede Verbindung als Zahl von 0 (kein Empfang: die Station hat nicht geantwortet) bis 10 (sehr gut), ab
0.5.18 – score(). Ab 4 reicht der Funk: Die Hilfe von Zigbee2MQTT nennt eine LQI ab 40 brauchbar, und SONOFF hat mit dem
Funkchip dieses Sticks (EFR32MG24, der niedrigere Werte meldet als sein Vorgänger) gemessen, dass Befehle auch bei Werten
um 40 ohne merkliche Verzögerung ankommen (Mai 2026).

Hier steht nur die Auswertung, ohne Verbindung und ohne Uhr: read() nimmt aus der Karte, was die App braucht, view()
macht daraus die Liste für die Seite und die Tipps, summary() die Zeile für das Protokoll. raw() schreibt das Gelesene
wieder so, wie es read() versteht: Ab 0.5.28 bleibt die letzte Karte in einer Datei, auch wenn die App neu startet.
"""
from __future__ import annotations

import re

ADDRESS = re.compile(r"0x[0-9a-f]{16}")
MAX_NODES, MAX_LINKS = 300, 6000   # more than any network has: the map comes from another program
CHILD = 1                  # relationship: the neighbour hangs on the asked station (a battery device)
PI = "pi"                  # the stick among the stations
GOOD, FAIR = 100, 40       # lqi from which the radio is „gut“, „mittel“ – below: „schwach“ (as on the page: zigbeeSignal)
# the lowest lqi for each number from 1 to 10: 1 … 3 schwach, 4 … 6 mittel, 7 … 10 gut
SCALE = (1, 14, 27, FAIR, 60, 80, GOOD, 133, 167, 200)
KINDS = {"thermostat": "Thermostat", "plug": "Steckdose", "light": "Lampe", "button": "Schalter", "detector": "Melder",
         "climate": "Fühler", "contact": "Briefkasten"}   # what the app calls a device without a name: this and the end of
                                                          # its address


def default_name(ieee: str, kind: str | None) -> str:
    return f"{KINDS.get(kind or '', 'Gerät')} {ieee[-4:].upper()}"


def strength(lqi: int | None) -> str | None:
    return None if lqi is None else "gut" if lqi >= GOOD else "mittel" if lqi >= FAIR else "schwach"


def score(lqi: int | None) -> int | None:
    """The same as a number for the page: 1 … 10. What was heard at all is never 0, not even with an lqi of 0 – 0 is a
    station that did not answer."""
    return None if lqi is None else max(1, sum(lqi >= least for least in SCALE))


def _whole(value, low: int, high: int) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _address(side) -> str | None:
    ieee = side.get("ieeeAddr") if isinstance(side, dict) else None
    return ieee if isinstance(ieee, str) and ADDRESS.fullmatch(ieee) else None


def read(value) -> dict | None:
    """Zigbee2MQTT's raw map, only what the app needs: {stick (its address), kinds: {address: Coordinator | Router |
    EndDevice …}, silent: {address of a station that did not answer}, links: {(station, whom it hears): (relationship,
    lqi)}} – None: not readable."""
    if not (isinstance(value, dict) and isinstance(value.get("nodes"), list) and isinstance(value.get("links"), list)):
        return None
    kinds: dict[str, str] = {}
    silent: set[str] = set()
    for node in value["nodes"][:MAX_NODES]:
        ieee = _address(node)
        if ieee is None or not isinstance(node.get("type"), str):
            continue
        kinds[ieee] = node["type"][:20]
        if isinstance(node.get("failed"), list) and "lqi" in node["failed"]:
            silent.add(ieee)
    stick = next((ieee for ieee, kind in kinds.items() if kind == "Coordinator"), None)
    if stick is None:
        return None
    links: dict[tuple[str, str], tuple[int, int]] = {}
    for link in value["links"][:MAX_LINKS]:
        if not isinstance(link, dict):
            continue
        by, heard = _address(link.get("target")), _address(link.get("source"))
        relation, lqi = _whole(link.get("relationship"), 0, 3), _whole(link.get("lqi"), 0, 255)
        if by not in kinds or heard not in kinds or by == heard or relation is None or lqi is None:
            continue
        old = links.get((by, heard))   # twice in one list: what hangs on it counts first, then the better value
        if old is None or (relation == CHILD, lqi) > (old[0] == CHILD, old[1]):
            links[by, heard] = (relation, lqi)
    return {"stick": stick, "kinds": kinds, "silent": silent, "links": links}


def raw(found: dict) -> dict:
    """What read() took from a map, written as such a map again: read() makes the very same of it."""
    return {"nodes": [{"ieeeAddr": ieee, "type": kind, "failed": ["lqi"] if ieee in found["silent"] else []}
                      for ieee, kind in found["kinds"].items()],
            "links": [{"target": {"ieeeAddr": by}, "source": {"ieeeAddr": heard}, "relationship": relation, "lqi": lqi}
                      for (by, heard), (relation, lqi) in found["links"].items()]}


def _ways(found: dict, stations: list[str]) -> dict[str, tuple[str | None, int | None, int | None]]:
    """How each station reaches the stick: (the station it goes over – None: directly –, the weakest lqi on the way, the
    lqi of its own stretch: to that station, or to the stick – None: not known). Directly as soon as that is at least
    „mittel“, else over the neighbours with the best weakest stretch."""
    stick, links = found["stick"], found["links"]

    def between(a: str, b: str) -> int | None:   # the worse of both directions, as far as they are known (0: not said)
        heard = [links[pair][1] for pair in ((a, b), (b, a)) if pair in links and links[pair][1]]
        return min(heard) if heard else None

    best: dict[str, tuple[int, str]] = {stick: (256, stick)}   # station -> (weakest lqi, the next one to the stick)
    todo, done = {stick}, set()
    while todo:
        at = max(todo, key=lambda s: best[s][0])
        todo.discard(at)
        done.add(at)
        for s in stations:
            lqi = None if s in done else between(at, s)
            if lqi is None:
                continue
            width = min(best[at][0], lqi)
            if s not in best or width > best[s][0]:
                best[s] = (width, at)
                todo.add(s)
    out: dict[str, tuple[str | None, int | None, int | None]] = {}
    for s in stations:
        direct = between(stick, s)
        if direct is not None and direct >= FAIR or s not in best:
            out[s] = (None, direct, direct)
        else:
            width, over = best[s]
            out[s] = (None if over == stick else over, width, between(over, s))
    return out


def view(found: dict, devices: dict[str, dict], moved: set[str] = frozenset()) -> dict:
    """The check for the page. devices: every device now in the network – address -> {name, kind (see KINDS, else None),
    signal (the lqi of its last message at the stick)}; moved: those that connected anew since the check: their way is
    not known any more. Returns
    - stations: the Pi first, then the plugs and lamps that answered, those with devices first – {id („pi“ or its
      address), name, kind, lqi, strength, score (to the Pi), over (the name of the station it reaches the Pi over, None:
      directly), via (that station's address), hop (the score of its own stretch, to that station or to the Pi), devices:
      [{id, name, kind, lqi, strength, score, also: [names of other stations that say so too]}]}
    - silent: plugs and lamps that did not answer; unknown: battery devices no station knows; changed: devices that
      connected anew since – each [{id, name, kind}], the silent ones with score 0
    - stick_silent: the stick itself did not answer; worst: the weakest connection (worst()); tips: what helps (tips())."""
    stick, kinds, links = found["stick"], found["kinds"], found["links"]
    present = [ieee for ieee in devices if kinds.get(ieee) in ("Router", "EndDevice") and ieee not in moved]

    def brief(ieee: str) -> dict:
        return {"id": ieee, "name": devices[ieee]["name"], "kind": devices[ieee]["kind"]}

    routers = [ieee for ieee in present if kinds[ieee] == "Router"]
    answered = [ieee for ieee in routers if ieee not in found["silent"]]
    ways = _ways(found, answered)
    hang: dict[str, list[dict]] = {station: [] for station in (stick, *answered)}
    unknown = []
    for ieee in present:
        if kinds[ieee] != "EndDevice":
            continue
        over = {s: links[s, ieee][1] for s in hang if links.get((s, ieee), (None,))[0] == CHILD}
        if not over:
            unknown.append(brief(ieee))
            continue
        said = {s: lqi if 0 < lqi < 255 else None for s, lqi in over.items()}
        first = max(over, key=lambda s: said[s] or 0)
        lqi = said[first]
        if lqi is None and first == stick:   # nothing between them: how the stick heard its last message
            lqi = devices[ieee].get("signal")
        if len(over) > 1:   # over which of them it talks is not certain, so neither is how well
            lqi = None
        hang[first].append({**brief(ieee), "lqi": over[first], "strength": strength(lqi), "score": score(lqi),
                            "also": ["Pi" if s == stick else devices[s]["name"] for s in over if s != first]})
    stations = [{"id": PI, "name": "Pi", "kind": PI, "lqi": None, "strength": None, "score": None, "over": None,
                 "via": None, "hop": None, "devices": hang[stick]}]
    for ieee in sorted(answered, key=lambda s: not hang[s]):   # as paired, those with devices first
        over, lqi, hop = ways[ieee]
        stations.append({**brief(ieee), "lqi": lqi, "strength": strength(lqi), "score": score(lqi),
                         "over": devices[over]["name"] if over else None, "via": over, "hop": score(hop),
                         "devices": hang[ieee]})
    result = {"stations": stations,
              "silent": [{**brief(ieee), "score": 0} for ieee in routers if ieee in found["silent"]],
              "unknown": unknown, "changed": [brief(ieee) for ieee in devices if ieee in moved],
              "stick_silent": stick in found["silent"]}
    return {**result, "worst": worst(result), "tips": tips(result)}


# ---------------------------------------------------------------------- words
def _list(names: list[str]) -> str:   # „A“, „B“ und „C“
    quoted = [f"„{name}“" for name in names]
    return " und ".join(filter(None, (", ".join(quoted[:-1]), quoted[-1])))


def _the(station: dict, article: str) -> str:
    """A plug or a lamp with its article: die Lampe „Flur“ – and „Lampe Flur“ alone, when its name says what it is."""
    word = KINDS[station["kind"]] if station["kind"] in ("plug", "light") else None
    return f"„{station['name']}“" if word is None or word.lower() in station["name"].lower() \
        else f"{article} {word} „{station['name']}“"


def _to(station: dict) -> str:   # zur Steckdose „Flur“, zu „Steckdose 1A2B“, zum Pi
    if station["id"] == PI:
        return "zum Pi"
    words = _the(station, "zur")
    return words if words.startswith("zur ") else f"zu {words}"


def worst(result: dict) -> dict | None:
    """The result of the check in one number: the weakest connection in the network – {score, text: „Bad“ zur Steckdose
    „Flur“}. Of equal ones that of a plug or a lamp straight to the Pi: what goes over it is as weak because of it. What
    did not answer has no power – that says nothing about the radio. None: no strength is known."""
    known = []   # (score, 0: this is the weak spot – 1: rather the station it goes over, words)
    for s in result["stations"]:
        way = f" (vermutlich über „{s['over']}“)" if s["over"] else ""
        known.append((s["score"], 1 if s["over"] else 0, f"„{s['name']}“ zum Pi{way}"))
    for s in result["stations"]:
        known += [(d["score"], 0, f"„{d['name']}“ {_to(s)}") for d in s["devices"]]
    found = min((k for k in known if k[0] is not None), key=lambda k: k[:2], default=None)
    return {"score": found[0], "text": found[2]} if found else None


def tips(result: dict) -> list[dict]:
    """What helps, the most important first – none: no weak radio found. Each {text, again: the battery devices (their
    addresses) that it advises to pair again}. A device that several stations have in their lists is left out: over which
    of them it talks is not certain."""
    out = []

    def tip(text: str, devices: list[dict] = ()) -> None:
        out.append({"text": text[:1].upper() + text[1:], "again": [d["id"] for d in devices]})

    if result["stick_silent"]:
        tip("Der Zigbee-Stick hat selbst nicht geantwortet: Was direkt am Pi hängt, fehlt in dieser Liste. Bitte später "
            "noch einmal prüfen.")
    for s in result["stations"]:   # a plug or a lamp the Pi hardly hears: all that hangs on it suffers
        if s["strength"] == "schwach":
            tip(f"{_the(s, 'die')} hat nur schwachen Funk zum Pi. " + (
                "Steck sie näher an den Pi, etwa auf halbem Weg zu den Geräten." if s["kind"] == "plug"
                else "Eine Zigbee-Steckdose etwa auf halbem Weg hilft."))
    for s in result["stations"]:
        sure = [d for d in s["devices"] if not d["also"]]
        weak = [d for d in sure if d["strength"] == "schwach"]
        devices = sure if s["kind"] == "light" else weak
        if not devices:
            continue
        one, names = len(devices) == 1, _list([d["name"] for d in devices])
        them = "das Gerät" if one else "die Geräte"
        if s["kind"] == "light":   # what hangs on a lamp is gone with its light switch
            text = (f"{names} {'funkt' if one else 'funken'} über {_the(s, 'die')}. Wird sie am Lichtschalter "
                    f"ausgeschaltet, {'ist' if one else 'sind'} {them} ohne Verbindung. ")
            if weak:
                text += "Der Funk dorthin ist außerdem schwach" + (
                    "" if len(weak) == len(devices) else f" (bei {_list([d['name'] for d in weak])})") + ". "
            tip(f"{text}{'Lerne' if weak else 'Kommt das vor, lerne'} {them} besser über eine Zigbee-Steckdose oder "
                "direkt über den Pi neu an.", devices)
            continue
        text = f"{names} {'hat' if one else 'haben'} nur schwachen Funk {_to(s)}. "
        if s["kind"] == "plug":
            text += f"Steck die Steckdose näher an {them}, oder lerne {them} über eine andere Station neu an."
        else:
            text += (f"Eine Zigbee-Steckdose etwa auf halbem Weg hilft. Lerne {them} danach über diese Steckdose neu "
                     "an.")
        tip(text, devices)
    return out


def summary(result: dict) -> str:
    """One line for the protocol, with the numbers: Pi: „Flur“ 120 · „Steckdose 1A2B“ (zum Pi 96): „Bad“ 255 · ohne
    Antwort: „Lampe 3C4D“."""
    def device(d: dict) -> str:
        return f"„{d['name']}“ {d['lqi']}" + (f" (auch bei {_list(d['also'])})" if d["also"] else "")

    parts = []
    for s in result["stations"]:
        way = "" if s["id"] == PI else f" (zum Pi {'?' if s['lqi'] is None else s['lqi']}" + (
            f" über „{s['over']}“)" if s["over"] else ")")
        name = "Pi" if s["id"] == PI else f"„{s['name']}“"
        parts.append(f"{name}{way}: " + (", ".join(map(device, s["devices"])) or "kein Batteriegerät"))
    for title, key in (("ohne Antwort", "silent"), ("Weg unbekannt", "unknown")):
        if result[key]:
            parts.append(f"{title}: " + ", ".join(f"„{d['name']}“" for d in result[key]))
    if result["stick_silent"]:
        parts.append("der Stick selbst hat nicht geantwortet")
    return " · ".join(parts)
