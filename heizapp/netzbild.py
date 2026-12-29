"""„Netzwerk“ (Einrichtung › Verbindungen, ab 0.5.28): alle Geräte der App in einem Bild – wer über wen mit dem Pi spricht
und wie gut. Links der Pi, von ihm gehen Linien zu den Geräten, wie in der Netzwerkansicht eines Routers.

Das Bild setzt nur zusammen, was die App schon weiß, und fragt dafür kein Gerät:
- Zigbee: Wege und Stärke kommen aus der letzten Prüfung („Funknetz prüfen“, heizapp.funknetz). Vor der ersten Prüfung,
  und für ein Gerät, das sich seitdem neu verbunden hat, ist der Weg nicht bekannt – dann steht das da.
- Heimnetz: Shelly-Steckdosen und Pills sagen bei jeder Abfrage, wie gut sie das WLAN hören. Thermotec-Heizungen und
  Kameras sagen es nicht, sie stehen ohne Zahl da. Ob ein Gerät am Router selbst oder an einem Repeater hängt, weiß die
  App nicht.
- Matter: Jedes Gerät sagt, womit es verbunden ist – WLAN, Netzwerkkabel oder Thread. Eine Shelly, die die App auch über
  das WLAN kennt, steht nur einmal da.
- Der Pi selbst: Womit er im Heimnetz hängt, wie schnell sein Kabel ist und wie gut er das WLAN hört, steht im
  Linux-Kern (own_link()).

Jede Verbindung hat, soweit bekannt, eine Zahl von 0 (keine Verbindung) bis 10 (sehr gut), auch das WLAN: 7 ab -67 dBm, 6
ab -70, 3 ab -80 – dort liegen die Grenzen für „sehr gut“, „reicht“ und „unzuverlässig“, mit denen WLAN-Planer rechnen
(metageek.com, „Understanding RSSI“). Ab 4 reicht es, wie im Zigbee-Netz.

look() ruft die Seite auf (GET /api/network), view() macht das Bild – ohne Verbindung und ohne Uhr.
"""
from __future__ import annotations

import re
import socket
import struct
from datetime import datetime
from pathlib import Path

from . import funknetz

ROOT = Path("/")           # where the kernel's files are – the demo and the tests have their own
WLAN = (-85, -80, -76, -73, -70, -67, -61, -55, -50)   # dBm from which a connection is a 2, 3 … 10
WORDS = {"plug": ("Steckdose", "Steckdosen"), "light": ("Lampe", "Lampen")}
GONE = "keine Verbindung"
INACTIVE = "inaktiv"   # … and nobody expects one: this heater is not in use (Service.set_inactive)


def wlan_score(dbm: float | None) -> int | None:
    """How well something hears the WLAN as a number for the page: 1 … 10 (what is heard at all is never 0)."""
    return None if dbm is None else 1 + sum(dbm >= least for least in WLAN)


# ---------------------------------------------------------------------- the Pi itself
def own_link(root: Path | None = None) -> dict | None:
    """How the Pi hangs in the home network, as the kernel says it: {name (of the interface the way out goes over), link
    („lan“ | „wifi“), gateway (the router's address), speed (cable: Mbit/s), dbm (WLAN)} – None: not known."""
    root = root or ROOT
    best = None
    for line in _lines(root / "proc/net/route")[1:]:   # Iface Destination Gateway Flags RefCnt Use Metric Mask …
        fields = line.split()
        try:
            name, metric = fields[0], int(fields[6])
            target, gateway, mask = (int(fields[i], 16) for i in (1, 2, 7))
        except (IndexError, ValueError):
            continue
        if target == mask == 0 and gateway and (best is None or metric < best[0]):   # cable and WLAN: the lower one is used
            best = (metric, name, socket.inet_ntoa(struct.pack("<L", gateway)))
    if best is None:
        return None
    name, folder = best[1], root / "sys/class/net" / best[1]
    wifi = (folder / "wireless").exists() or (folder / "phy80211").exists()
    speed = re.fullmatch(r"[1-9]\d{0,6}", "".join(_lines(folder / "speed")).strip()) if not wifi else None
    return {"name": name, "link": "wifi" if wifi else "lan", "gateway": best[2],
            "speed": int(speed[0]) if speed else None, "dbm": _dbm(root, name) if wifi else None}


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="ascii", errors="replace").splitlines()
    except OSError:   # not a Linux, no such interface – or a cable that is not in: its speed cannot be read
        return []


def _dbm(root: Path, name: str) -> int | None:
    """Face | status | link quality, level, noise …: the level is the strength in dBm."""
    for line in _lines(root / "proc/net/wireless"):
        found = re.match(r"\s*([^\s:]+):\s+[0-9a-f]+\s+-?\d+\.?\s+(-\d+)\.?\s", line)
        if found and found[1] == name:
            return int(found[2])
    return None


def own_address(gateway: str) -> str | None:
    """The Pi's address on the way to the router. Nothing is sent for that: a UDP socket only chooses its way."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((gateway, 9))
            return sock.getsockname()[0]
    except OSError:
        return None


# ---------------------------------------------------------------------- the picture
def look(service, zigbee, wifi) -> dict:
    own = own_link()
    return view(service.state(), service.strengths(), zigbee.view(), wifi.view(), own,
                own_address(own["gateway"]) if own else None)


def view(state: dict, strengths: dict, zigbee: dict, wifi: dict, own: dict | None, address: str | None) -> dict:
    """The picture: {pi, zigbee: [node], unknown: [node], home, thread: [node]}.
    A node is {id, name, kind (thermostat, heater, plug, light, button, detector, climate, contact, camera, bridge – None:
    nothing the app knows), room (its name), link („zigbee“, „wifi“, „lan“, „thread“ – None: not known), score (0 … 10 –
    None: not known), gone (no connection now, in words – or None), note (more words, or None), devices: [node], what talks
    over it}.
    - pi: {address, zigbee: {up (None: the app is just connecting), channel} – None: not set up –, thread: {up} – None: no
      router}
    - zigbee: what hangs on the Pi's stick; unknown: the Zigbee devices whose way is not known
    - home: the way of the Pi into the home network – {link, score, speed (Mbit/s, cable), gateway, ssid} – and devices:
      everything in it
    - thread: Matter devices in a Thread network – this Pi's or that of an Apple TV or HomePod."""
    things = _things(state)
    matter = (zigbee.get("matter") or {}).get("nodes") or []
    net = zigbee.get("net") or {}
    direct, unknown = _zigbee(net, things)
    home, thread = _home(state, things, strengths, matter)
    router = ((zigbee.get("programs") or {}).get("thread") or {}).get("router") or {}
    return {"pi": {"address": address or next(iter(_connected(wifi).get("ipv4") or []), None),
                   "zigbee": None if net.get("broker") in (None, "off") else
                   {"up": None if net["broker"] == "connecting" else net.get("bridge") == "online",
                    "channel": net.get("channel")},
                   "thread": {"up": bool((zigbee.get("router") or {}).get("up"))} if router.get("present") else None},
            "zigbee": _sorted(direct), "unknown": _sorted(unknown), "home": {**_way_out(own, wifi), "devices": _sorted(home)},
            "thread": _sorted(thread)}


def _node(id_: str | None, name: str, kind: str | None, room: str | None = None, link: str | None = None,
          score: int | None = None, gone: str | None = None, note: str | None = None, devices: list | None = None) -> dict:
    return {"id": id_, "name": name, "kind": kind, "room": room, "link": link, "score": 0 if gone else score, "gone": gone,
            "note": note, "devices": devices or []}


def _sorted(nodes: list[dict]) -> list[dict]:
    """What others talk over first, then room by room – the order does not change with the numbers."""
    for node in nodes:
        node["devices"] = _sorted(node["devices"])
    return sorted(nodes, key=lambda n: (not n["devices"], n["room"] is None, (n["room"] or "").lower(), n["name"].lower()))


def _things(state: dict) -> dict[str, dict]:
    """Every device of the app: id -> {id, name, kind, room (its name), gone}."""
    rooms, things = {r["id"]: r["name"] for r in state["rooms"]}, {}

    def add(item: dict, kind: str, gone, words: str = GONE) -> None:
        things[item["id"]] = {"id": item["id"], "name": item["name"], "kind": kind, "room": rooms.get(item.get("room")),
                              "gone": words if gone else None}

    for h in state["heaters"]:   # neither online nor offline since a moment: not asked yet since the start
        add(h, "thermostat" if h["kind"] == "zigbee" else "heater", not h["online"] and h["offline_since"],
            INACTIVE if h.get("inactive") else GONE)
    for s in state["sensors"]:
        add(s, "climate", s["online"] is False)   # None: it has not said anything yet
    for p in state["plugs"]:
        add(p, "plug", not p["found"] and p["error"])   # not found, but no error: not read yet since the start
    for x in state["lights"]:
        add(x, "light", x["lost"])
    for b in state["buttons"]:
        add(b, "button", False)   # a switch is asleep between two presses: whether it is still there, nobody knows
    for d in state["detectors"]:
        add(d, "detector", d["silent"])
    for x in state["contacts"]:   # the mailbox: in no room
        add(x, "contact", x["silent"])
    for c in state["cameras"]:
        add(c, "camera", False)   # the app talks with it only while someone looks at the picture
    return things


# ---------------------------------------------------------------------- Zigbee
def _moment(iso: str | None) -> float:
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _zigbee(net: dict, things: dict) -> tuple[list[dict], list[dict]]:
    """What hangs on the stick, station by station, as the last check found it – and what it could not tell."""
    devices = {d["ieee"]: d for d in net.get("devices") or []}
    check = net.get("check") or {}
    result, checked = check.get("result"), _moment(check.get("at"))
    stopped = net.get("bridge") == "offline" or net.get("broker") == "error"   # nobody can be reached
    nodes: dict[str, dict] = {}

    def node(ieee: str, score: int | None = None, note: str | None = None, gone: str | None = None) -> dict:
        thing = things.get(ieee)
        if thing is None:   # being paired, or nothing the app knows
            d = devices[ieee]
            kind = next((k for k in funknetz.KINDS if d.get(k)), None)
            thing = {"id": None, "name": funknetz.default_name(ieee, kind), "kind": kind, "room": None, "gone": None}
            note = note or (d.get("model") if kind is None else None)
        nodes[ieee] = _node(thing["id"], thing["name"], thing["kind"], thing["room"], "zigbee", score,
                            gone or thing["gone"] or (GONE if stopped else None), note)
        return nodes[ieee]

    direct: list[dict] = []
    if result:
        stations = [s for s in result["stations"] if s["id"] == funknetz.PI or s["id"] in devices]
        for s in stations:
            if s["id"] != funknetz.PI:
                node(s["id"], s["hop"], "Weg geschätzt" if s["via"] in devices else None)
        for s in stations:
            here = direct if s["id"] == funknetz.PI else nodes[s["id"]]["devices"]
            if s["id"] != funknetz.PI:
                (nodes[s["via"]]["devices"] if s["via"] in nodes else direct).append(nodes[s["id"]])
            for d in s["devices"]:
                if d["id"] in devices:
                    here.append(node(d["id"], d["score"], "vielleicht auch über " + ", ".join(
                        "den Pi" if x == "Pi" else f"„{x}“" for x in d["also"]) if d["also"] else None))
        for d in result["silent"]:   # a plug or a lamp that did not answer – unless it spoke since
            if d["id"] in devices and _moment(devices[d["id"]].get("last_seen")) <= checked:
                direct.append(node(d["id"], gone="keine Antwort bei der Prüfung"))
    changed = {d["id"] for d in result["changed"]} if result else set()
    return direct, [node(ieee, note="seit der Prüfung neu verbunden" if ieee in changed else None)
                    for ieee in devices if ieee not in nodes]


# ---------------------------------------------------------------------- the home network, and Thread
def _connected(wifi: dict) -> dict:
    """The Pi's interface in the home network, as the WLAN service reported it last – the cable counts first."""
    up = [i for i in (wifi.get("net") or {}).get("interfaces") or [] if i["connected"]]
    return next(iter(sorted(up, key=lambda i: i["type"] != "ethernet")), {})


def _way_out(own: dict | None, wifi: dict) -> dict:
    told = _connected(wifi)
    if own is None:   # what the WLAN service said when it was asked last. Per cent are dBm + 120 there: NetworkManager's
        own = {"link": {"ethernet": "lan", "wifi": "wifi"}.get(told.get("type")), "gateway": None, "speed": None,   # rule
               "dbm": told["signal"] - 120 if told.get("signal") is not None else None}
    return {"link": own["link"], "score": wlan_score(own["dbm"]) if own["link"] == "wifi" else None, "speed": own["speed"],
            "gateway": own["gateway"], "ssid": told.get("ssid") if own["link"] == told.get("type") == "wifi" else None}


def _home(state: dict, things: dict, strengths: dict, matter: list[dict]) -> tuple[list[dict], list[dict]]:
    """Everything in the home network and everything in a Thread network."""
    home, thread = [], []

    def put(thing: dict, link: str | None, score: int | None = None, note: str | None = None) -> dict:
        node = _node(thing["id"], thing["name"], thing["kind"], thing["room"], link, score, thing["gone"], note)
        home.append(node)
        return node

    for h in state["heaters"]:
        if h["kind"] != "zigbee":
            put(things[h["id"]], "wifi")
    pills: dict[str, list[dict]] = {}
    for s in state["sensors"]:
        if s["kind"] != "zigbee":
            pills.setdefault(s["pill"] or s["id"], []).append(s)
    for pill, sensors in pills.items():   # one Pill can have several sensors: it is one device
        node = put(things[sensors[0]["id"]], "wifi", wlan_score(strengths.get(pill)))
        if len(sensors) > 1:
            node.update(name=sensors[0]["device_name"] or pill, note=f"{len(sensors)} Fühler",
                        room=node["room"] if len({s["room"] for s in sensors}) == 1 else None)
    plugs = {p["id"]: put(things[p["id"]], "wifi", wlan_score(strengths.get(p["id"])))
             for p in state["plugs"] if p["kind"] == "wifi"}
    for c in state["cameras"]:
        put(things[c["id"]], None)   # WLAN or cable: it does not say
    twins = {p["id"]: p["twin"] for p in state["plugs"] if p["twin"] in plugs}
    for n in matter:
        ids = [d["id"] for d in n["devices"] if d["id"] in things]
        for i in ids:
            if i in twins:
                plugs[twins[i]]["note"] = "auch über Matter"
        rest = [things[i] for i in ids if i not in twins]
        if ids and not rest:
            continue
        (thread if n["via"] == "thread" else home).append(_matter(n, rest))
    return home, thread


def _matter(n: dict, things: list[dict]) -> dict:
    """A Matter device: what it is for the app – a double plug is one device, and behind a bridge there are others."""
    link, model, gone = n["via"], n["model"] or "Matter-Gerät", GONE if n["gone"] else None
    if n["bridge"]:
        return _node(None, model, "bridge", None, link, None, gone, "Bridge",
                     [_node(t["id"], t["name"], t["kind"], t["room"], None, None, t["gone"] or gone) for t in things])
    if len(things) == 1:
        t = things[0]
        return _node(t["id"], t["name"], t["kind"], t["room"], link, None, t["gone"] or gone)
    if not things:
        return _node(None, model, None, None, link, None, gone, ", ".join(n["others"]) or None)
    kinds = [t["kind"] for t in things]
    many = [f"{kinds.count(k)} {words[kinds.count(k) > 1]}" for k, words in WORDS.items() if k in kinds]
    rooms = {t["room"] for t in things}
    return _node(things[0]["id"], model, kinds[0], rooms.pop() if len(rooms) == 1 else None, link, None, gone,
                 " und ".join(many))
