"""Tests for „Netzwerk“ (0.5.28): the picture of the home – who talks with the Pi over whom, and how well.

The kernel's files are written as a Raspberry Pi has them. In the last class Zigbee2MQTT is played by tests/fake_mqtt.py,
the Matter program by tests/fake_matter.py, the Shellys by tests/fake_shelly.py: no real network is reached.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_funknetz  # noqa: E402
import test_matter_app  # noqa: E402
from fake_matter import THREAD, contact, lamp, plug  # noqa: E402
from fake_shelly import FakePill, FakePlug  # noqa: E402
from heizapp import funknetz, netzbild  # noqa: E402
from heizapp.server import make_server  # noqa: E402
from heizapp.service import Service  # noqa: E402
from test_funknetz import EYE, FEELER, KINDS, LAMP, LAMP2, PLUG, RODRET, STICK, TRV, raw  # noqa: E402

ROOMS = [{"id": "r-1", "name": "Diele"}, {"id": "r-2", "name": "Bad"}]
CHECKED = "2026-12-24T09:00:00+01:00"
NAMES = {PLUG: ("Ecke", "plug", "r-1"), LAMP: ("Spiegel", "light", "r-2"), LAMP2: ("Treppe", "light", None),
         TRV: ("Heizkörper", "thermostat", "r-2"), FEELER: ("Fensterbank", "climate", "r-1"), EYE: ("Auge", "detector", None)}


def tree(nodes: list[dict]) -> list:
    """The names, those with something behind them as (name, [...])."""
    return [(n["name"], tree(n["devices"])) if n["devices"] else n["name"] for n in nodes]


def flat(nodes: list[dict]) -> dict:
    return {n["name"]: n for node in nodes for n in [node, *flat(node["devices"]).values()]}


def state(**devices) -> dict:
    """What the page's state says of the devices, as far as the picture looks at it."""
    kinds = ("heaters", "sensors", "plugs", "lights", "buttons", "detectors", "contacts", "cameras")
    return {"rooms": ROOMS, **{k: devices.get(k, []) for k in kinds}}


def zigbee_state(**changes) -> dict:
    """The app's state with the six Zigbee devices of NAMES; changes: {address: {field: value}}."""
    def item(ieee: str, **more) -> dict:
        name, kind, room = NAMES[ieee]
        return {"id": ieee, "name": name, "kind": "zigbee", "room": room, **more, **changes.get(ieee, {})}
    return state(heaters=[item(TRV, online=True)], sensors=[item(FEELER, online=True, pill=None, device_name=None)],
                 plugs=[item(PLUG, found=True, error=None, twin=None)], lights=[item(LAMP, lost=False), item(LAMP2, lost=False)],
                 detectors=[item(EYE, silent=False)])


def zigbee_net(links: list | None = None, silent=(), moved=frozenset(), seen: dict | None = None, extra=(), without=(),
               **more) -> dict:
    """Zigbee's part of api/zigbee: the devices of NAMES (and extra: [(address, kind, model)]), checked with these links."""
    kinds = {**{i: (kind, "x") for i, (_, kind, _) in NAMES.items() if i not in without}, **{i: (k, m) for i, k, m in extra}}
    named = {i: {"name": NAMES[i][0] if i in NAMES else i, "kind": kind, "signal": None} for i, (kind, _) in kinds.items()}
    result = None if links is None else funknetz.view(funknetz.read(raw(KINDS, links, silent)), named, moved)
    devices = [{"ieee": i, "model": model, "last_seen": (seen or {}).get(i), **{k: k == kind for k in funknetz.KINDS}}
               for i, (kind, model) in kinds.items()]
    return {"broker": "connected", "bridge": "online", "channel": 25, "devices": devices,
            "check": {"running": False, "result": result, "at": CHECKED if result else None}, **more}


def picture(app: dict | None = None, net: dict | None = None, strengths: dict | None = None, wifi: dict | None = None,
            own: dict | None = None, address: str | None = None, **zigbee) -> dict:
    return netzbild.view(app or state(), strengths or {}, {"net": net or {}, **zigbee}, wifi or {}, own, address)


# ---------------------------------------------------------------------- the Pi itself
class KernelTest(unittest.TestCase):
    """How the Pi hangs in the home network, from the kernel's files."""
    HEAD = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT"
    CABLE = "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0"
    WLAN = "wlan0\t00000000\tFE01A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0"
    SUBNET = "eth0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0"
    AIR = ("Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
           " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
           " wlan1: 0000   30.  -80.  -256        0      0      0      0      0        0\n"
           " wlan0: 0000   47.  -63.  -256        0      0      0      0     26        0\n")

    def kernel(self, *routes: str, files: dict | None = None) -> dict | None:
        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, root)
        for path, text in {"proc/net/route": "\n".join((self.HEAD, *routes)) + "\n", **(files or {})}.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        return netzbild.own_link(root)

    def test_a_cable_and_the_wlan_at_once(self):
        """The one the way out goes over: with the lower metric – not the one that comes first."""
        files = {"sys/class/net/eth0/speed": "1000\n", "sys/class/net/wlan0/wireless/x": "", "proc/net/wireless": self.AIR}
        self.assertEqual(self.kernel(self.WLAN, self.CABLE, self.SUBNET, files=files),
                         {"name": "eth0", "link": "lan", "gateway": "192.168.1.1", "speed": 1000, "dbm": None})

    def test_only_the_wlan(self):
        files = {"sys/class/net/wlan0/wireless/x": "", "sys/class/net/wlan0/speed": "100\n", "proc/net/wireless": self.AIR}
        self.assertEqual(self.kernel(self.WLAN, files=files),
                         {"name": "wlan0", "link": "wifi", "gateway": "192.168.1.254", "speed": None, "dbm": -63})
        newer = self.kernel(self.WLAN, files={"sys/class/net/wlan0/phy80211/name": "phy0\n"})   # does not say it the old way
        self.assertEqual((newer["link"], newer["dbm"]), ("wifi", None))

    def test_a_cable_that_tells_no_speed(self):
        for speed in ("-1\n", "0\n", "", "schnell\n"):
            self.assertIsNone(self.kernel(self.CABLE, files={"sys/class/net/eth0/speed": speed})["speed"], speed)
        self.assertEqual(self.kernel(self.CABLE)["link"], "lan")

    def test_nothing_to_find(self):
        self.assertIsNone(netzbild.own_link(Path("/gibt/es/nicht")))   # not a Linux
        self.assertIsNone(self.kernel(self.SUBNET))                    # no way out
        vpn = "tun0\t00000000\t00000000\t0001\t0\t0\t50\t00000000\t0\t0\t0"   # no router there
        other = "wlan0\t0002A8C0\tFE01A8C0\t0003\t0\t0\t0\t00FFFFFF\t0\t0\t0"   # a router, but only to one other network
        self.assertEqual(self.kernel(vpn, other, "eth0", "x\ty\tz\t0\t0\t0\t0\t0", self.CABLE)["name"], "eth0")

    def test_the_address(self):
        self.assertEqual(netzbild.own_address("127.0.0.1"), "127.0.0.1")
        with mock.patch.object(netzbild.socket, "socket", side_effect=OSError):
            self.assertIsNone(netzbild.own_address("192.168.1.1"))

    def test_the_wlan_from_1_to_10(self):
        lowest = {n: next(dbm for dbm in range(-110, 0) if netzbild.wlan_score(dbm) == n) for n in range(2, 11)}
        self.assertEqual(lowest, {2: -85, 3: -80, 4: -76, 5: -73, 6: -70, 7: -67, 8: -61, 9: -55, 10: -50})
        self.assertEqual((netzbild.wlan_score(-120), netzbild.wlan_score(-20), netzbild.wlan_score(None)), (1, 10, None))


# ---------------------------------------------------------------------- the picture
class ZigbeeTest(unittest.TestCase):
    """What hangs on the stick, from the last „Funknetz prüfen“."""

    def test_before_the_first_check(self):
        found = picture(zigbee_state(), zigbee_net())
        self.assertEqual(found["zigbee"], [])
        self.assertEqual(tree(found["unknown"]), ["Heizkörper", "Spiegel", "Ecke", "Fensterbank", "Auge", "Treppe"])   # by room
        self.assertEqual(flat(found["unknown"])["Ecke"], {
            "id": PLUG, "name": "Ecke", "kind": "plug", "room": "Diele", "link": "zigbee", "score": None, "gone": None,
            "note": None, "devices": []})

    def test_who_talks_over_whom(self):
        found = picture(zigbee_state(), zigbee_net([
            (STICK, PLUG, 2, 45), (STICK, LAMP2, 3, 12), (PLUG, LAMP2, 2, 90), (STICK, LAMP, 2, 210), (STICK, FEELER, 1, 146),
            (PLUG, TRV, 1, 199), (LAMP2, EYE, 1, 30)]))
        self.assertEqual(tree(found["zigbee"]), [("Ecke", [("Treppe", ["Auge"]), "Heizkörper"]), "Spiegel", "Fensterbank"])
        self.assertEqual(found["unknown"], [])
        nodes = flat(found["zigbee"])
        self.assertEqual({name: n["score"] for name, n in nodes.items()},   # each its own stretch, not the way as a whole
                         {"Ecke": 4, "Treppe": 6, "Auge": 3, "Heizkörper": 9, "Spiegel": 10, "Fensterbank": 8})
        self.assertEqual({name: n["note"] for name, n in nodes.items() if n["note"]}, {"Treppe": "Weg geschätzt"})
        self.assertEqual({n["link"] for n in nodes.values()}, {"zigbee"})

    def test_two_stations_claim_it(self):
        found = picture(zigbee_state(), zigbee_net([(LAMP, TRV, 1, 30), (PLUG, TRV, 1, 90), (STICK, TRV, 1, 40),
                                                    (STICK, PLUG, 2, 120), (STICK, LAMP, 2, 120)]))
        node = flat(found["zigbee"])["Heizkörper"]
        self.assertEqual((node["score"], node["note"]), (None, "vielleicht auch über den Pi, „Spiegel“"))

    def test_a_lamp_without_power(self):
        def lamp_node(**more):
            app = zigbee_state(**{LAMP: {"lost": more.pop("lost", False)}})
            found = picture(app, zigbee_net([(STICK, PLUG, 2, 120)], silent={LAMP}, **more))
            nodes = flat(found["zigbee"] + found["unknown"])
            return LAMP in {n["id"] for n in found["zigbee"]}, nodes["Spiegel"]["gone"], nodes["Spiegel"]["score"]
        said_nothing = (True, "keine Antwort bei der Prüfung", 0)
        self.assertEqual(lamp_node(), said_nothing)
        self.assertEqual(lamp_node(seen={LAMP: "2026-12-24T07:59:59Z"}), said_nothing)   # an hour east of there: 08:59:59
        self.assertEqual(lamp_node(seen={LAMP: "2026-12-24T08:00:01Z"}), (False, None, None))   # it spoke since: which way?
        self.assertEqual(lamp_node(seen={LAMP: "2026-12-24T08:00:01Z"}, lost=True), (False, "keine Verbindung", 0))

    def test_what_changed_since(self):
        """Connected anew: its way is not known. Removed: it is gone from the picture, what hung on it is not. Paired since,
        and one the app has nothing for: they have no card yet."""
        links = [(STICK, PLUG, 2, 120), (LAMP, TRV, 1, 120), (PLUG, FEELER, 1, 120), (PLUG, EYE, 1, 120)]
        strange, fresh = "0x8c65a3fffe1d0f77", "0x8c65a3fffe1d0e99"
        app = zigbee_state()
        app["lights"].pop(0)
        found = picture(app, zigbee_net(links, moved={EYE}, without={LAMP}, extra=[(strange, None, "Muster X1"),
                                                                                   (fresh, "thermostat", "TRV")]))
        self.assertEqual(tree(found["zigbee"]), [("Ecke", ["Fensterbank"]), "Treppe"])
        self.assertEqual({n["name"]: (n["id"], n["kind"], n["note"]) for n in found["unknown"]}, {
            "Heizkörper": (TRV, "thermostat", None), "Auge": (EYE, "detector", "seit der Prüfung neu verbunden"),
            "Gerät 0F77": (None, None, "Muster X1"), "Thermostat 0E99": (None, "thermostat", None)})

    def test_removed_between_two_looks(self):
        """Zigbee2MQTT's list and the result of the check are read one after the other: a device may be gone meanwhile."""
        links = [(STICK, PLUG, 2, 120), (STICK, LAMP2, 2, 120), (PLUG, TRV, 1, 120), (PLUG, FEELER, 1, 120), (LAMP2, EYE, 1, 9)]
        for ieee, (name, *_) in NAMES.items():
            net = zigbee_net(links, silent={LAMP}, moved={FEELER})
            net["devices"] = [d for d in net["devices"] if d["ieee"] != ieee]
            found = picture(zigbee_state(), net)
            self.assertEqual({n["name"] for n in flat(found["zigbee"] + found["unknown"]).values()},
                             {other for other, *_ in NAMES.values()} - {name})

    def test_zigbee_does_not_run(self):
        links = [(STICK, PLUG, 2, 120), (PLUG, TRV, 1, 120)]
        for more, gone in (({"bridge": "offline"}, "keine Verbindung"), ({"broker": "error"}, "keine Verbindung"),
                           ({"bridge": None}, None), ({}, None)):   # None: it did not say yet, the app just started
            found = picture(zigbee_state(), zigbee_net(links, **more))
            nodes = flat(found["zigbee"] + found["unknown"])
            self.assertEqual({n["gone"] for n in nodes.values()}, {gone}, more)
            self.assertEqual(nodes["Heizkörper"]["score"], 0 if gone else 7, more)

    def test_what_the_app_says_of_each(self):
        links = [(STICK, i, 1, 120) for i in (TRV, FEELER, EYE)] + [(STICK, i, 2, 120) for i in (PLUG, LAMP, LAMP2)]
        def gone(**changes):
            return {n["id"] for n in picture(zigbee_state(**changes), zigbee_net(links))["zigbee"] if n["gone"]}
        self.assertEqual(gone(), set())
        self.assertEqual(gone(**{TRV: {"online": False, "offline_since": "2026-12-24T08:00:00+01:00"}, FEELER: {"online": False},
                                 EYE: {"silent": True}, LAMP: {"lost": True},
                                 PLUG: {"found": False, "error": "antwortet nicht"}}), {TRV, FEELER, EYE, LAMP, PLUG})
        self.assertEqual(gone(**{TRV: {"online": False, "offline_since": None}, FEELER: {"online": None},   # the app has just
                                 PLUG: {"found": False}}), set())   # started and has not heard of any of them

    def test_a_switch_is_never_gone(self):
        """It sleeps between two presses: nobody knows whether it is still there."""
        app = {**zigbee_state(), "buttons": [{"id": RODRET, "name": "Taste", "room": "r-1", "error": "x"}]}
        net = zigbee_net(extra=[(RODRET, "button", "E2201")])
        self.assertEqual(flat(picture(app, net)["unknown"])["Taste"]["gone"], None)

    def test_the_facts_about_the_pi(self):
        pi = lambda net=None, **more: picture(net=net, address="192.168.1.20", **more)["pi"]   # noqa: E731
        self.assertEqual(pi({"broker": "off"}), {"address": "192.168.1.20", "zigbee": None, "thread": None})   # not set up
        self.assertIsNone(pi({})["zigbee"])
        self.assertEqual(pi(zigbee_net())["zigbee"], {"up": True, "channel": 25})
        self.assertEqual(pi(zigbee_net(bridge="offline"))["zigbee"], {"up": False, "channel": 25})
        self.assertEqual(pi(zigbee_net(bridge=None))["zigbee"]["up"], False)   # Mosquitto runs, Zigbee2MQTT does not
        self.assertIsNone(pi(zigbee_net(broker="connecting", bridge=None))["zigbee"]["up"])   # the app has just started
        there = {"thread": {"router": {"present": True}}}
        self.assertEqual(pi(programs=there, router={"up": True})["thread"], {"up": True})
        self.assertEqual(pi(programs=there, router={"up": False})["thread"], {"up": False})
        self.assertIsNone(pi(programs={"thread": {"router": {"present": False}}}, router={"up": False})["thread"])


class HomeTest(unittest.TestCase):
    """What is in the home network, and what in a Thread network."""

    @staticmethod
    def sensor(pill: str, channel: int, room: str | None, name: str) -> dict:
        return {"id": f"{pill}-{channel}", "name": name, "kind": "pill", "pill": pill, "device_name": "Diele-Pill", "room": room,
                "online": True}

    @staticmethod
    def plug(ident: str, name: str, kind: str = "wifi", room: str | None = None, twin: str | None = None, found=True) -> dict:
        return {"id": ident, "name": name, "kind": kind, "room": room, "twin": twin, "found": found,
                "error": None if found else "antwortet nicht"}

    @staticmethod
    def matter(*ids: str, via: str | None = "wifi", model: str = "Muster Gerät", **more) -> dict:
        return {"model": model, "via": via, "gone": False, "bridge": False, "devices": [{"id": i} for i in ids], "others": [],
                **more}

    def test_heaters_plugs_and_cameras(self):
        app = state(heaters=[{"id": "1", "name": "Radiator", "kind": "aeroflow", "room": "r-2", "online": True},
                             {"id": "2", "name": "Aus", "kind": "aeroflow", "room": None, "online": False,
                              "offline_since": "2026-12-24T08:00:00+01:00"}],
                    plugs=[self.plug("s-1", "Trockner", room="r-1"), self.plug("s-2", "Weg", found=False),
                           self.plug("s-3", "Neu")],
                    cameras=[{"id": "cam-1", "name": "Tür", "room": "r-1"}])
        home = picture(app, strengths={"s-1": -78, "s-2": -40})["home"]["devices"]
        self.assertEqual([(n["name"], n["kind"], n["room"], n["link"], n["score"], n["gone"]) for n in home], [
            ("Radiator", "heater", "Bad", "wifi", None, None), ("Trockner", "plug", "Diele", "wifi", 3, None),
            ("Tür", "camera", "Diele", None, None, None), ("Aus", "heater", None, "wifi", 0, "keine Verbindung"),
            ("Neu", "plug", None, "wifi", None, None), ("Weg", "plug", None, "wifi", 0, "keine Verbindung")])

    def test_a_heater_that_is_not_in_use(self):
        """Nobody expects a connection there: it says so instead of „keine Verbindung“."""
        heater = {"id": "1", "name": "Radiator", "kind": "aeroflow", "room": None, "online": False,
                  "offline_since": "2026-12-24T08:00:00+01:00", "inactive": "2026-12-28T10:00:00"}
        gone = lambda **more: [n["gone"] for n in picture(state(heaters=[{**heater, **more}]))["home"]["devices"]]   # noqa: E731
        self.assertEqual((gone(), gone(inactive=None), gone(online=True)), (["inaktiv"], ["keine Verbindung"], [None]))

    def test_a_pill_is_one_device(self):
        one = picture(state(sensors=[self.sensor("p", 100, "r-1", "Fenster")]), strengths={"p": -48})["home"]["devices"]
        self.assertEqual([(n["id"], n["name"], n["room"], n["score"], n["note"]) for n in one],
                         [("p-100", "Fenster", "Diele", 10, None)])
        for second, room in (("r-1", "Diele"), ("r-2", None)):   # two rooms: it stands in none of them
            both = [self.sensor("p", 100, "r-1", "Fenster"), self.sensor("p", 101, second, "Boden")]
            found = picture(state(sensors=both), strengths={"p": -48})["home"]["devices"]
            self.assertEqual([(n["id"], n["name"], n["room"], n["score"], n["note"]) for n in found],
                             [("p-100", "Diele-Pill", room, 10, "2 Fühler")])

    def test_the_same_plug_over_matter_and_the_wlan(self):
        app = state(plugs=[self.plug("s-1", "Trockner"), self.plug("m-1", "Matter-Steckdose 1", "matter", twin="s-1"),
                           self.plug("m-2", "Matter-Steckdose 2", "matter", twin="s-9"), self.plug("m-3", "Rest", "matter")])
        both = {"nodes": [self.matter("m-1"), self.matter("m-2")]}
        found = picture(app, strengths={"s-1": -60}, matter=both)["home"]["devices"]
        self.assertEqual([(n["id"], n["name"], n["score"], n["note"]) for n in found], [
            ("m-2", "Matter-Steckdose 2", None, None),   # its twin is not in the app
            ("s-1", "Trockner", 8, "auch über Matter")])
        half = picture(app, matter={"nodes": [self.matter("m-1", "m-3")]})["home"]["devices"]   # two sockets, one is the twin
        self.assertEqual([n["name"] for n in half], ["Rest", "Trockner"])

    def test_matter_devices(self):
        app = state(plugs=[self.plug("m-1", "Links", "matter", room="r-1"), self.plug("m-2", "Rechts", "matter", room="r-1")],
                    lights=[{"id": f"m-{i}", "name": name, "kind": "matter", "room": room, "lost": lost}
                            for i, name, room, lost in ((3, "Bett", "r-2", False), (4, "Regal", None, True),
                                                        (5, "Lese", "r-1", False))])
        nodes = [self.matter("m-1", "m-2", model="Doppel"), self.matter("m-3", "m-4", model="Brücke", via="lan", bridge=True),
                 self.matter("m-5", via="thread"), self.matter(model="Kontakt", via="thread", others=["Tür-/Fensterkontakt"]),
                 self.matter("weg", model=None, via=None, gone=True)]
        found = picture(app, matter={"nodes": nodes})
        self.assertEqual(tree(found["home"]["devices"]), [("Brücke", ["Bett", "Regal"]), "Doppel", "Matter-Gerät"])
        self.assertEqual(tree(found["thread"]), ["Lese", "Kontakt"])
        nodes = {**flat(found["home"]["devices"]), **flat(found["thread"])}
        self.assertEqual({name: (n["id"], n["kind"], n["room"], n["link"], n["note"], n["gone"]) for name, n in nodes.items()}, {
            "Brücke": (None, "bridge", None, "lan", "Bridge", None), "Bett": ("m-3", "light", "Bad", None, None, None),
            "Regal": ("m-4", "light", None, None, None, "keine Verbindung"),
            "Doppel": ("m-1", "plug", "Diele", "wifi", "2 Steckdosen", None),
            "Matter-Gerät": (None, None, None, None, None, "keine Verbindung"),
            "Lese": ("m-5", "light", "Diele", "thread", None, None),
            "Kontakt": (None, None, None, "thread", "Tür-/Fensterkontakt", None)})
        mixed = picture(app, matter={"nodes": [self.matter("m-1", "m-2", "m-3")]})["home"]["devices"][0]
        self.assertEqual((mixed["note"], mixed["room"]), ("2 Steckdosen und 1 Lampe", None))
        lost, away = (picture(app, matter={"nodes": [node]})["home"]["devices"][0]["gone"]   # the lamp says so, or its device
                      for node in (self.matter("m-4"), self.matter("m-5", gone=True)))
        self.assertEqual((lost, away), ("keine Verbindung", "keine Verbindung"))

    def test_behind_a_bridge_without_connection(self):
        app = state(lights=[{"id": "m-3", "name": "Bett", "kind": "matter", "room": None, "lost": False}])
        found = picture(app, matter={"nodes": [self.matter("m-3", via="lan", bridge=True, gone=True)]})["home"]["devices"]
        self.assertEqual([(n["gone"], n["devices"][0]["gone"]) for n in found], [("keine Verbindung", "keine Verbindung")])

    def test_the_way_out(self):
        """From the kernel – where that says nothing, what the WLAN service said when it was asked last."""
        def way(own=None, *interfaces):
            home = picture(own=own, wifi={"net": {"interfaces": [
                {"type": t, "connected": up, "ssid": ssid, "signal": signal, "ipv4": ip}
                for t, up, ssid, signal, ip in interfaces]}} if interfaces else {})
            return [home["home"][k] for k in ("link", "score", "speed", "gateway", "ssid")], home["pi"]["address"]
        air = ("wifi", True, "Zuhause", 85, ["192.168.1.21"])
        wlan = {"link": "wifi", "gateway": "192.168.1.1", "speed": None, "dbm": -63}
        cable = {"link": "lan", "gateway": "192.168.1.1", "speed": 1000, "dbm": None}
        self.assertEqual(way(), ([None] * 5, None))
        self.assertEqual(way(wlan, air), (["wifi", 7, None, "192.168.1.1", "Zuhause"], "192.168.1.21"))   # as it is now: -63
        self.assertEqual(way(cable, air)[0], ["lan", None, 1000, "192.168.1.1", None])
        self.assertEqual(way(None, air), (["wifi", 10, None, None, "Zuhause"], "192.168.1.21"))   # 85 % there: -35 dBm
        self.assertEqual(way(None, ("wifi", True, "Zuhause", 45, []))[0], ["wifi", 4, None, None, "Zuhause"])   # -75
        self.assertEqual(way(None, air, ("ethernet", True, None, None, ["192.168.1.20"])),
                         (["lan", None, None, None, None], "192.168.1.20"))   # both: the cable counts
        self.assertEqual(way(None, ("wifi", False, None, None, [])), ([None] * 5, None))


# ---------------------------------------------------------------------- all together
class WholeTest(test_matter_app.WithMatter, test_funknetz.Base):
    """The whole app with a bit of everything, over the web API: a plug, a thermostat, sensors and lamps over Zigbee, a Pill and
    a plug in the WLAN – that plug over Matter too –, a lamp and a contact in a Thread network."""

    def devices(self):
        return [plug("Shelly", "Shelly Plug M Gen3", watts=3, mac="AABBCCDD0001"), lamp("Nanoleaf", "A19", via=THREAD), contact()]

    def setUp(self):
        super().setUp()
        self.zigbee.matter = self.matter
        self.shellies = [FakePill(), FakePlug(ident="shellyplugmg3-aabbccdd0001", name="Trockner")]
        for fake in self.shellies:
            self.addCleanup(fake.close)
        self.service._sensor_targets = lambda nets: [("127.0.0.1", f.port) for f in self.shellies]
        self.service.find_sensors("192.168.1")
        room = self.service.create_room({"name": "Diele"})["id"]
        self.service.add_sensor({"pill": "shellypill-aabbccddeeff", "channel": 100, "room": room})
        self.service.find_plugs("192.168.1")
        self.service.add_wifi_plug({"plug": "shellyplugmg3-aabbccdd0001"})
        self.service.poll_all()
        self.server = make_server(self.service, "127.0.0.1", 0, zigbee=self.zigbee)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        for name, value in (("own_link", lambda: {"link": "lan", "gateway": "192.168.1.1", "speed": 100, "dbm": None}),
                            ("own_address", lambda gateway: "192.168.1.20")):
            patch = mock.patch.object(netzbild, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def network(self, expect=200) -> dict:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.server.server_address[1]}/api/network", timeout=10) as res:
                status, payload = res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            with err:
                status, payload = err.code, json.loads(err.read())
        self.assertEqual(status, expect, payload)
        return payload

    def test_the_whole_picture(self):
        before = self.network()
        self.assertEqual((before["zigbee"], len(before["unknown"])), ([], 7))
        self.z2m.radio = {(STICK, PLUG): 120, (PLUG, TRV): 30}
        self.checked()
        found = self.network()
        self.assertEqual(found["pi"], {"address": "192.168.1.20", "zigbee": {"up": True, "channel": 25}, "thread": None})
        self.assertEqual(tree(found["zigbee"]), [("Lampe 00F1", ["Melder 0A01"]), ("Steckdose 0D01", ["Thermostat 0E01"]),
                                                 "Fühler 0C01", "Lampe 00F2", "Schalter 00B1"])
        nodes = flat(found["zigbee"])
        self.assertEqual([(nodes[n]["id"], nodes[n]["kind"], nodes[n]["score"]) for n in ("Steckdose 0D01", "Thermostat 0E01")],
                         [(PLUG, "plug", 7), (TRV, "thermostat", 3)])
        self.assertEqual({k: v for k, v in found["home"].items() if k != "devices"},
                         {"link": "lan", "score": None, "speed": 100, "gateway": "192.168.1.1", "ssid": None})
        self.assertEqual([(n["name"], n["kind"], n["room"], n["score"], n["note"]) for n in found["home"]["devices"]], [
            ("Shelly Pill", "climate", "Diele", 10, None), ("Trockner", "plug", None, 8, "auch über Matter")])
        self.assertEqual([(n["name"], n["kind"], n["note"]) for n in found["thread"]],
                         [("Matter-Lampe 3", "light", None), ("Muster Door Sensor", None, "Tür-/Fensterkontakt")])
        self.assertEqual(found["unknown"], [])

    def test_right_after_a_start(self):
        """The app has not asked anybody yet: it must not say of any device that it is gone."""
        fresh = Service(self.service.config_path, str(self.tmp / "data.json"), poll_interval=3600)
        fresh.attach_zigbee(self.net)
        fresh.attach_matter(self.matter)
        found = netzbild.look(fresh, self.zigbee, mock.Mock(view=dict))
        everything = found["zigbee"] + found["unknown"] + found["home"]["devices"] + found["thread"]
        self.assertEqual((len(everything), [n["name"] for n in everything if n["gone"]]), (11, []))

    def test_a_shelly_without_power(self):
        self.assertEqual(self.service.strengths(), {"shellypill-aabbccddeeff": -48, "shellyplugmg3-aabbccdd0001": -61})
        for fake in self.shellies:
            fake.close()
        self.service.poll_sensors(force=True)
        self.service._wifi_plugs["shellyplugmg3-aabbccdd0001"]["mono"] -= 61   # a minute without an answer
        self.assertEqual(self.service.strengths(), {})
        found = {n["kind"]: (n["score"], n["gone"]) for n in self.network()["home"]["devices"]}
        self.assertEqual(found, {"climate": (0, "keine Verbindung"), "plug": (0, "keine Verbindung")})

    def test_it_is_part_of_the_setup(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_address[1]}/api/setup/pin", method="PUT",
                                     data=b'{"pin": "1234"}', headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).close()
        self.assertEqual(self.network(expect=403), {"error": "Für die Einrichtung bitte zuerst die PIN eingeben.",
                                                    "pin_required": True})


if __name__ == "__main__":
    unittest.main()
