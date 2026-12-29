"""A tiny MQTT 3.1.1 broker and a simulated Zigbee2MQTT – for the tests and the demo. Nothing real is reached.

FakeBroker speaks MQTT over TCP on 127.0.0.1: logins (or none), wildcards (+ and #), retained messages, QoS 0.
FakeZ2M sits inside the broker and answers like Zigbee2MQTT 2.x: bridge/state, bridge/info and bridge/devices
(retained), the answers to permit_join and device/remove, and – while the network is open – a SONOFF thermostat
that joins after a few seconds and is interviewed.

Its thermostats behave like the SONOFF TRV-ZBT in Zigbee2MQTT (zigbee-herdsman-converters, sonoff.ts, read on
25.11.2026): zigbee2mqtt/<IEEE>/set takes the same values with the same checks – a wrong one is refused without a
message, as Zigbee2MQTT only logs it – and after `delay` seconds the thermostat's whole state comes back, retained,
with a fresh last_seen; …/get brings the state, too. A thermostat in `asleep` answers nothing.

Its plugs behave like the SONOFF S60ZBTPF (plug with power metering, a router): …/set takes state (ON, OFF, TOGGLE)
and power_on_behavior (off, on, toggle, previous); switched off, it measures nothing. What it measures is made up –
report() sets it, as if a heater behind it heated. join_kind says what joins during a search: a thermostat, a plug or
a lamp (light_kind: which one); join_more: what else joins in the same search.

Its lamps behave as Zigbee2MQTT's light converters describe them (zigbee-herdsman-converters, read on 27.11.2026):
…/set takes state (ON, OFF, TOGGLE), brightness (0–254; it switches the lamp on, 0 off), brightness_step and
color_temp (in mired, kept within the lamp's range) and publishes the new state. Models after Zigbee2MQTT's device pages
(IKEA FLOALT, Innr RCL 240 T, Hue); their ranges of colour temperature are made up. A lamp in `asleep` has no power and
answers nothing.

Its motion sensors behave as the device pages of Zigbee2MQTT describe them (Hue motion sensor 1st and 2nd
generation, IKEA VALLHORN, read on 28.11.2026): move() is someone moving or no longer – occupancy, with the brightness
(illuminance, in lux) –; …/set takes motion_sensitivity, led_indication and occupancy_timeout (the Hue) and publishes
the new state. A sensor in `asleep` answers nothing. The SONOFF SNZB-03P measures no lux: it says „dim“ or „bright“
(illumination) once per motion, word_after seconds after the motion itself, which it says twice – as a real one did
(firmware 2.2.1, 21.12.2026); until then Zigbee2MQTT repeats its last word.

Its room sensors (temperature and humidity – SONOFF SNZB-02P, Aqara) sleep and report by themselves: report() is a
new reading, as if the room had warmed up.

Its contacts (Shelly BLU Door/Window Outdoor ZB, as the converter shelly.ts describes it, read on 29.12.2026) say when the flap
they sit on opens or closes: flap() – contact is true while it is closed. How often and how surely a real one speaks, above
all out of a metal box, nobody has checked. A „closed“ that gets lost on its way is a flap() that is left out.

The network map (bridge/request/networkmap, type raw) is built as Zigbee2MQTT 2.14.3 builds it (networkMap.ts, read on
22.12.2026): it asks the stick and every router one after the other (scan_each seconds each, scan_silent for one that is
asleep) and answers at the end; one that did not answer has „lqi“ in its failed. over says on which station a battery
device hangs, radio how well a station hears a device – made up here.

permit_join with a device opens only that station – besides those that are open already: Zigbee2MQTT does not close them.
pair_again() is someone pairing a device Zigbee2MQTT knows: it only announces itself (device_announce), as the real
TRV-ZBT did (21.12.2026), and has forgotten what it was set up to report until device/configure – a switch then tells
nobody its presses. With leaves it says goodbye first: then Zigbee2MQTT treats it like a new one.

A firmware update (bridge/request/device/ota_update/update) goes as the Zigbee2MQTT guide describes it (read on
25.11.2026): the device reports its progress `ota_steps` times, `ota_every` seconds apart; only at the end comes the
answer, with the firmware before and after – or with `ota_error`. When it restarts with the new firmware, the
thermostat forgets `ota_forgets` – as the real one did (1.1.0 → 1.1.3, 25.11.2026: „sanft“ off, switched off). The
question whether there is a newer one (…/check) wakes the device; `newest` is what Zigbee2MQTT's list has for it.

The Aqara W600's own weekly plan goes as in lumi.ts and publish.ts (read on 23.12.2026): of several preset temperatures in
one message only the first is written; the days with save_schedule make a package that the W600 fetches – staged,
in_progress, then success or what `uploads` says. Then it holds the plan (`held`). It has no clock of its own here:
w600_turns() is the moment it does what its plan says. That it keeps its temperature when its plan is switched on in the
middle of a time window is made up – nobody has written down what the real one does.
"""
from __future__ import annotations

import json
import re
import socket
import struct
import threading
import time
from datetime import datetime

CONNECT, CONNACK, PUBLISH, PUBACK, SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 1, 2, 3, 4, 8, 9, 12, 13, 14


def matches(pattern: str, topic: str) -> bool:
    want, have = pattern.split("/"), topic.split("/")
    for i, part in enumerate(want):
        if part == "#":
            return True
        if i >= len(have) or (part != "+" and part != have[i]):
            return False
    return len(want) == len(have)


def _packet(kind: int, flags: int, body: bytes) -> bytes:
    size, length = len(body), bytearray()
    while True:
        size, byte = divmod(size, 128)
        length.append(byte | (0x80 if size else 0))
        if not size:
            break
    return bytes([kind << 4 | flags]) + bytes(length) + body


def _string(text: str) -> bytes:
    data = text.encode()
    return struct.pack("!H", len(data)) + data


class _Session:
    def __init__(self, broker: "FakeBroker", sock: socket.socket):
        self.broker, self.sock = broker, sock
        self.filters: list[str] = []
        self.client_id = self.user = None
        self.lock = threading.Lock()
        self.alive = True

    def send(self, data: bytes) -> None:
        with self.lock:
            try:
                self.sock.sendall(data)
            except OSError:
                self.alive = False

    def deliver(self, topic: str, payload: bytes, retain: bool) -> None:
        if self.alive and any(matches(f, topic) for f in self.filters):
            self.send(_packet(PUBLISH, 1 if retain else 0, _string(topic) + payload))

    def read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise EOFError
            data += chunk
        return data

    def run(self) -> None:
        try:
            while self.alive:
                first = self.read(1)[0]
                size = shift = 0
                while True:
                    byte = self.read(1)[0]
                    size |= (byte & 0x7F) << shift
                    shift += 7
                    if not byte & 0x80:
                        break
                body = self.read(size) if size else b""
                if not self.handle(first >> 4, first & 0x0F, body):
                    break
        except (EOFError, OSError):
            pass
        finally:
            self.alive = False
            self.broker._gone(self)
            try:
                self.sock.close()
            except OSError:
                pass

    def handle(self, kind: int, flags: int, body: bytes) -> bool:
        b = self.broker
        if kind == CONNECT:
            pos = 2 + struct.unpack("!H", body[:2])[0]
            level, connect_flags = body[pos], body[pos + 1]
            pos += 4

            def field() -> str:
                nonlocal pos
                size = struct.unpack("!H", body[pos:pos + 2])[0]
                value = body[pos + 2:pos + 2 + size].decode()
                pos += 2 + size
                return value

            self.client_id = field()
            user = field() if connect_flags & 0x80 else None
            password = field() if connect_flags & 0x40 else None
            code = 1 if level != 4 else 0
            if not code and b.users is not None and b.users.get(user) != password:
                code = 4 if user in b.users else 5
            if b.refuse is not None:
                code = b.refuse
            self.user = user
            b.connects.append((self.client_id, user, code))
            self.send(_packet(CONNACK, 0, bytes([0, code])))
            return code == 0
        if kind == SUBSCRIBE:
            pid, pos, codes = body[:2], 2, []
            while pos < len(body):
                size = struct.unpack("!H", body[pos:pos + 2])[0]
                self.filters.append(body[pos + 2:pos + 2 + size].decode())
                pos += 3 + size
                codes.append(0)
            self.send(_packet(SUBACK, 0, pid + bytes(codes)))
            with b.lock:
                retained = list(b.retained.items())
            for topic, payload in retained:
                if any(matches(f, topic) for f in self.filters[-len(codes):]):
                    self.send(_packet(PUBLISH, 1, _string(topic) + payload))
            return True
        if kind == PUBLISH:
            size = struct.unpack("!H", body[:2])[0]
            topic, rest = body[2:2 + size].decode(), body[2 + size:]
            qos = flags >> 1 & 3
            if qos:
                pid, rest = rest[:2], rest[2:]
                self.send(_packet(PUBACK, 0, pid))
            b.publish(topic, rest, retain=bool(flags & 1), source=self)
            return True
        if kind == PINGREQ:
            if not b.mute_pings:
                self.send(_packet(PINGRESP, 0, b""))
            return True
        if kind == DISCONNECT:
            return False
        return True


class FakeBroker:
    """users: {user: password} – None lets everybody in. refuse: a CONNACK code for every login (e.g. 3)."""

    def __init__(self, users: dict[str, str] | None = None, port: int = 0):
        self.users, self.refuse, self.mute_pings = users, None, False
        self.lock = threading.Lock()
        self.retained: dict[str, bytes] = {}
        self.sessions: list[_Session] = []
        self.connects: list[tuple] = []             # (client id, user, CONNACK code)
        self.published: list[tuple[str, bytes]] = []   # what the clients sent
        self.hooks: list = []                        # hook(topic, payload) for every message a client sends
        self.server = socket.create_server(("127.0.0.1", port))
        self.port = self.server.getsockname()[1]
        self.closed = False
        threading.Thread(target=self._accept, name="fake-broker", daemon=True).start()

    def _accept(self) -> None:
        while not self.closed:
            try:
                sock, _ = self.server.accept()
            except OSError:
                return
            session = _Session(self, sock)
            with self.lock:
                self.sessions.append(session)
            threading.Thread(target=session.run, name="fake-broker-session", daemon=True).start()

    def _gone(self, session: _Session) -> None:
        with self.lock:
            if session in self.sessions:
                self.sessions.remove(session)

    def publish(self, topic: str, payload, retain: bool = False, source: _Session | None = None) -> None:
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload)
        if isinstance(payload, str):
            payload = payload.encode()
        with self.lock:
            if retain:
                if payload:
                    self.retained[topic] = payload
                else:
                    self.retained.pop(topic, None)
            sessions = list(self.sessions)
        if source is not None:
            self.published.append((topic, payload))
        for session in sessions:
            session.deliver(topic, payload, False)
        if source is not None:
            for hook in list(self.hooks):
                hook(topic, payload)

    def clients(self) -> int:
        with self.lock:
            return sum(1 for s in self.sessions if s.client_id is not None and s.alive)

    def drop(self) -> None:
        """Cut every connection (as when Mosquitto restarts); the broker itself stays."""
        with self.lock:
            sessions = list(self.sessions)
        for session in sessions:
            session.alive = False
            try:
                session.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self) -> None:
        self.closed = True
        try:
            self.server.close()
        except OSError:
            pass
        self.drop()


def later(seconds: float, action) -> None:
    timer = threading.Timer(seconds, action)
    timer.daemon = True
    timer.start()


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
TRANSITION = re.compile(r"^(0[0-9]|1[0-9]|2[0-3]):([0-5][0-9])/(\d+(?:\.\d{1,2})?)$")


def schedule_error(text) -> str | None:
    """What Zigbee2MQTT says about a weekly_schedule_<day> value of the TRV-ZBT – None if it takes it."""
    if not isinstance(text, str):
        return "not a string"
    parts = sorted(text.strip().split())
    if len(parts) > 12:
        return "days must have no more than 12 transitions"
    for part in parts:
        found = TRANSITION.match(part)
        if not found:
            return f"transitions must be in format HH:mm/temperature, found: {part}"
        if not 5 <= float(found[3]) <= 30:
            return f"temperature value must be between 5-30 (inclusive), found: {found[3]}"
    if not parts or not parts[0].startswith("00:00/"):
        return "the first transition of each day should start at 00:00"
    return None


def trv_state(temperature: float = 20.5, setpoint: float = 21, battery: int = 87) -> dict:
    """A TRV-ZBT's state as Zigbee2MQTT publishes it (the factory plan is made up)."""
    return {"local_temperature": temperature, "occupied_heating_setpoint": setpoint, "system_mode": "heat",
            "running_state": "heat" if temperature < setpoint else "idle", "local_temperature_calibration": 0,
            "frost_protection_temperature": 7, "open_window": "ON", "open_window_detected": False,
            "child_lock": "UNLOCK", "battery": battery, "linkquality": 132, "fault_status": "none",
            "temporary_mode_mode": "disabled", "temporary_mode_duration": 30, "temporary_mode_target_temperature": 30,
            "schedule_active_group": "1", "schedule_group_to_edit": "1", "weekly_schedule_status": "success",
            **{f"weekly_schedule_{day}": "00:00/16 06:00/21 22:00/16" for day in DAYS},
            "smart_temperature_control": "OFF", "heating_valve_position": 100, "idle_valve_position": 0,
            "temperature_accuracy": -1, "temperature_sensor_select": "local_temperature",
            "update": {"state": "idle", "installed_version": 4353, "latest_version": 4353}}


def thermostat(ieee: str, interview: str = "SUCCESSFUL") -> dict:
    """A SONOFF TRV Gen2 as bridge/devices lists it – the definition only once the interview is done."""
    done = interview == "SUCCESSFUL"
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x4A21, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": "TRV-ZBT", "vendor": "SONOFF",
                           "description": "Thermostatic radiator valve",
                           "exposes": [{"type": "climate", "features": []},
                                       {"type": "numeric", "name": "battery", "property": "battery"}],
                           "supports_ota": True, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "1.1.3" if done else None, "model_id": "TRV-ZBT",
            "manufacturer": "SONOFF", "interviewing": interview == "IN_PROGRESS", "interview_completed": done,
            "interview_state": interview, "endpoints": {}}


W600_MODEL = "lumi.airrtc.aeu005"   # the Aqara W600's model_id (its definition: WT-A03E)
W600_PRESETS = {f"preset_{name}_temperature": temp for name, temp in (   # as the first real one had them
    ("home", 26), ("away", 18), ("sleep", 20), ("vacation", 10), ("wind_down", 24))}


def w600_state(temperature: float = 20.5, setpoint: float = 21, battery: int = 100, new: bool = False) -> dict:
    """An Aqara W600's state as Zigbee2MQTT publishes it (lumi.ts, WT-A03E) – without its valve's position: that only
    comes with an answer to a question (…/get), and from then on Zigbee2MQTT repeats it with every word. As the first
    real one (23.12.2026) it says 0 °C for its own sensor while it regulates by it, and a new one, just paired, follows
    its own weekly plan."""
    return {"local_temperature": temperature, "local_temperature_internal": 0,
            "occupied_heating_setpoint": setpoint, "system_mode": "auto" if new else "heat", "running_state": "idle",
            "local_temperature_calibration": 0, "anti_freeze_temperature": 5, "window_detection": "OFF" if new else "ON",
            "window_open": False, "child_lock": "UNLOCK", "valve_alarm": False,
            "temperature_control_abnormal_notification": "OFF" if new else "ON", "sensor": "internal",
            "external_temperature_problem": False, "schedule": "ON" if new else "OFF", "override_active": False,
            "preset": "none" if new else "home", **W600_PRESETS, "temperature_setpoint_hold_duration": 120,
            "schedule_upload_status": "idle", **{f"weekly_schedule_{day}": None for day in DAYS}, "battery": battery,
            "voltage": 3000, "linkquality": 116, "update": {"state": "idle", "installed_version": 27,
                                                            "latest_version": 27}}


def w600(ieee: str, interview: str = "SUCCESSFUL") -> dict:
    """An Aqara W600, switched to Zigbee with the Aqara app, as bridge/devices lists it (the firmware is made up)."""
    done = interview == "SUCCESSFUL"
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x5B32, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": "WT-A03E", "vendor": "Aqara",
                           "description": "Radiator thermostat W600",
                           "exposes": [{"type": "climate", "features": []},
                                       {"type": "numeric", "name": "battery", "property": "battery"},
                                       {"type": "numeric", "name": "position", "property": "position"}],
                           "supports_ota": True, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "0.0.0_0027" if done else None, "model_id": W600_MODEL,
            "manufacturer": "Aqara", "interviewing": interview == "IN_PROGRESS", "interview_completed": done,
            "interview_state": interview, "endpoints": {}}


PLUG_MODEL = "S60ZBTPF"


def plug_state(power: float = 0.0, on: bool = True) -> dict:
    """A S60ZBTPF's state as Zigbee2MQTT publishes it (the meter readings are made up)."""
    return {"state": "ON" if on else "OFF", "power": power if on else 0, "current": round(power / 230, 2) if on else 0,
            "voltage": 231, "energy": 12.34, "energy_today": 0.42, "energy_yesterday": 1.8, "energy_month": 12.34,
            "power_on_behavior": "previous", "network_indicator": True, "outlet_control_protect": False,
            "overload_protection": 16, "linkquality": 168,
            "update": {"state": "idle", "installed_version": 4101, "latest_version": 4101}}


def plug(ieee: str, interview: str = "SUCCESSFUL") -> dict:
    """A SONOFF S60ZBTPF as bridge/devices lists it – a router on mains power, the definition only once interviewed."""
    done = interview == "SUCCESSFUL"
    numeric = lambda name, unit: {"type": "numeric", "name": name, "property": name, "unit": unit, "access": 5}  # noqa: E731
    return {"ieee_address": ieee, "type": "Router", "network_address": 0x6B12, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": PLUG_MODEL, "vendor": "SONOFF",
                           "description": "Zigbee smart plug with power metering",
                           "exposes": [{"type": "switch", "features": [
                                           {"type": "binary", "name": "state", "property": "state", "access": 7,
                                            "value_on": "ON", "value_off": "OFF", "value_toggle": "TOGGLE"}]},
                                       {"type": "enum", "name": "power_on_behavior", "property": "power_on_behavior",
                                        "values": ["off", "on", "toggle", "previous"], "access": 7},
                                       numeric("power", "W"), numeric("current", "A"), numeric("voltage", "V"),
                                       numeric("energy", "kWh"), numeric("energy_today", "kWh"),
                                       {"type": "numeric", "name": "linkquality", "property": "linkquality",
                                        "access": 1}],
                           "supports_ota": True, "options": []} if done else None,
            "power_source": "Mains (single phase)", "software_build_id": "1.0.5" if done else None,
            "model_id": PLUG_MODEL, "manufacturer": "SONOFF", "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": {}}


# three lamps as bridge/devices lists them: model id, maker, description, colour temperatures (mired), colour or not
LIGHTS = {"floalt": ("L1529", "IKEA", "FLOALT LED light panel, dimmable, white spectrum (60x60 cm)", (250, 454), False),
          "innr": ("RCL 240 T", "Innr", "Round ceiling light, white spectrum", (200, 454), False),
          "hue": ("9290012573A", "Philips", "Hue white and color ambiance E26/E27/E14", (153, 500), True)}
LIGHT_MODELS = {model for model, *_ in LIGHTS.values()}


def light_state(on: bool = False, brightness: int = 203, color_temp: int = 370) -> dict:
    """A lamp's state as Zigbee2MQTT publishes it."""
    return {"state": "ON" if on else "OFF", "brightness": brightness, "color_temp": color_temp, "color_mode": "color_temp",
            "power_on_behavior": "previous", "linkquality": 141,
            "update": {"state": "idle", "installed_version": 16777287, "latest_version": 16777287}}


def light(ieee: str, kind: str = "floalt", interview: str = "SUCCESSFUL") -> dict:
    """A lamp as bridge/devices lists it – a router on mains power, the definition only once it is interviewed."""
    model, vendor, description, (low, high), color = LIGHTS[kind]
    done = interview == "SUCCESSFUL"
    features = [{"type": "binary", "name": "state", "property": "state", "access": 7, "value_on": "ON",
                 "value_off": "OFF", "value_toggle": "TOGGLE"},
                {"type": "numeric", "name": "brightness", "property": "brightness", "access": 7, "value_min": 0,
                 "value_max": 254},
                {"type": "numeric", "name": "color_temp", "property": "color_temp", "access": 7, "unit": "mired",
                 "value_min": low, "value_max": high}]
    if color:
        features.append({"type": "composite", "name": "color_xy", "property": "color", "access": 7, "features": [
            {"type": "numeric", "name": "x", "property": "x", "access": 7},
            {"type": "numeric", "name": "y", "property": "y", "access": 7}]})
    return {"ieee_address": ieee, "type": "Router", "network_address": 0x2C31, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": model, "vendor": vendor, "description": description,
                           "exposes": [{"type": "light", "features": features},
                                       {"type": "enum", "name": "effect", "property": "effect", "access": 2,
                                        "values": ["blink", "breathe", "okay", "finish_effect", "stop_effect"]},
                                       {"type": "enum", "name": "power_on_behavior", "property": "power_on_behavior",
                                        "values": ["off", "on", "toggle", "previous"], "access": 7},
                                       {"type": "numeric", "name": "linkquality", "property": "linkquality",
                                        "access": 1}],
                           "supports_ota": True, "options": []} if done else None,
            "power_source": "Mains (single phase)", "software_build_id": "1.0.21" if done else None,
            "model_id": model, "manufacturer": vendor, "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": {}}


# four switches as bridge/devices lists them: Zigbee model id, Zigbee2MQTT's model, maker, description, the values of
# action (as on the device pages of Zigbee2MQTT)
DIMMER_ACTIONS = [f"{b}_{a}" for b in ("on", "off", "up", "down")
                  for a in ("press", "hold", "press_release", "hold_release")] + ["recall_0", "recall_1"]
BUTTONS = {"rodret": ("RODRET Dimmer", "E2201", "IKEA", "RODRET wireless dimmer/power switch",
                      ["on", "off", "brightness_move_up", "brightness_move_down", "brightness_stop"]),
           "smart": ("ROM001", "8718699693985", "Philips", "Hue smart button", ["on", "off", "press", "hold", "release"]),
           "dimmer": ("RWL022", "929002398602", "Philips", "Hue dimmer switch gen 2", DIMMER_ACTIONS),
           "sonoff": ("SNZB-01P", "SNZB-01P", "SONOFF", "Wireless button", ["single", "double", "long"])}
BUTTON_MODELS = {model_id for model_id, *_ in BUTTONS.values()}


def button_state(battery: int = 90) -> dict:
    """A switch's state as Zigbee2MQTT publishes it (without action: that comes with a press)."""
    return {"battery": battery, "voltage": 2900, "linkquality": 120}


def button(ieee: str, kind: str = "rodret", interview: str = "SUCCESSFUL") -> dict:
    """A switch as bridge/devices lists it – an end device on a battery that sleeps."""
    model_id, model, vendor, description, actions = BUTTONS[kind]
    done = interview == "SUCCESSFUL"
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x5D21, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": model, "vendor": vendor, "description": description,
                           "exposes": [{"type": "numeric", "name": "battery", "property": "battery", "access": 1,
                                        "unit": "%", "value_min": 0, "value_max": 100},
                                       {"type": "enum", "name": "action", "property": "action", "access": 1,
                                        "values": actions},
                                       {"type": "numeric", "name": "linkquality", "property": "linkquality",
                                        "access": 1}],
                           "supports_ota": True, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "1.0.57" if done else None,
            "model_id": model_id, "manufacturer": vendor, "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": {}}


# four motion sensors as bridge/devices lists them: Zigbee model id, Zigbee2MQTT's model, maker, description, the
# sensitivities it takes (None: none to set) – as on the device pages of Zigbee2MQTT
DETECTORS = {"hue": ("SML001", "9290012607", "Philips", "Hue motion sensor", ["low", "medium", "high"]),
             "hue2": ("SML003", "9290030675", "Philips", "Hue motion sensor",
                      ["low", "medium", "high", "very_high", "max"]),
             "vallhorn": ("VALLHORN Wireless Motion Sensor", "E2134", "IKEA", "VALLHORN wireless motion sensor", None),
             "snzb03p": ("SNZB-03P", "SNZB-03P", "SONOFF", "Zigbee PIR sensor", None)}
DETECTOR_MODELS = {model_id for model_id, *_ in DETECTORS.values()}


# two room sensors for temperature and humidity: Zigbee model id, Zigbee2MQTT's model, maker, description, whether it
# measures the air pressure – modelled on what the app reads of them (temperature, humidity, battery), not on a device
# page read anew
# kind -> (model_id, model, vendor, description, pressure, the temperature change it reports from as Zigbee2MQTT sets it
# up – in 0.01 °C, None: no reporting set up, an Aqara takes none)
CLIMATES = {"snzb02p": ("SNZB-02P", "SNZB-02P", "SONOFF", "Temperature and humidity sensor", False, 100),
            "snzb02d": ("SNZB-02D", "SNZB-02D", "SONOFF", "Temperature and humidity sensor with screen", False, 100),
            "aqara": ("lumi.weather", "WSDCGQ11LM", "Aqara", "Temperature, humidity and pressure sensor", True, None)}
CLIMATE_MODELS = {model_id for model_id, *_ in CLIMATES.values()}


def climate_state(temperature: float = 21.3, humidity: float = 48.0, battery: int = 100) -> dict:
    """A room sensor's state as Zigbee2MQTT publishes it."""
    return {"temperature": temperature, "humidity": humidity, "battery": battery, "voltage": 3000, "linkquality": 120}


def climate(ieee: str, kind: str = "snzb02p", interview: str = "SUCCESSFUL") -> dict:
    """A room sensor as bridge/devices lists it – an end device on a battery that sleeps and reports by itself. Its
    endpoint 1 measures; configured_reportings says from what change on it reports (Zigbee2MQTT: 1 °C, 1 %)."""
    model_id, model, vendor, description, pressure, change = CLIMATES[kind]
    done = interview == "SUCCESSFUL"
    exposes = [{"type": "numeric", "name": "battery", "property": "battery", "access": 5, "unit": "%",
                "value_min": 0, "value_max": 100},
               {"type": "numeric", "name": "temperature", "property": "temperature", "access": 5, "unit": "°C"},
               {"type": "numeric", "name": "humidity", "property": "humidity", "access": 5, "unit": "%"},
               {"type": "numeric", "name": "voltage", "property": "voltage", "access": 1, "unit": "mV"},
               {"type": "numeric", "name": "linkquality", "property": "linkquality", "access": 1}]
    if pressure:
        exposes.insert(3, {"type": "numeric", "name": "pressure", "property": "pressure", "access": 1, "unit": "hPa"})
    reportings = [] if change is None else [
        {"cluster": "msTemperatureMeasurement", "attribute": "measuredValue", "minimum_report_interval": 10,
         "maximum_report_interval": 3600, "reportable_change": change},
        {"cluster": "msRelativeHumidity", "attribute": "measuredValue", "minimum_report_interval": 10,
         "maximum_report_interval": 3600, "reportable_change": 100}]
    inputs = ["genBasic", "genPowerCfg", "msTemperatureMeasurement", "msRelativeHumidity"] + (
        ["msPressureMeasurement"] if pressure else [])
    endpoints = {"1": {"bindings": [], "configured_reportings": reportings, "scenes": [],
                       "clusters": {"input": inputs, "output": ["genOta"]}}} if done else {}
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x5A17, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": model, "vendor": vendor, "description": description,
                           "exposes": exposes, "supports_ota": False, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "1.0.2" if done else None,
            "model_id": model_id, "manufacturer": vendor, "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": endpoints}


# contacts at a flap, a door, a window: Zigbee model id, Zigbee2MQTT's model, maker, description, what else it says besides
# contact, battery and battery_low – the Shelly from its converter, the others from memory
CONTACTS = {"shelly": ("BLU DoorWindow Outdoor ZB", "SBDW-302C", "Shelly", "BLU DoorWindow Outdoor ZB", "handle_position"),
            "snzb04p": ("SNZB-04P", "SNZB-04P", "SONOFF", "Contact sensor", "tamper"),
            "warm": ("WISZB-120", "WISZB-120", "Develco", "Window sensor", "temperature")}
CONTACT_MODELS = {model_id: kind for kind, (model_id, *_) in CONTACTS.items()}


def contact_state(opened: bool = False, battery: int = 100, kind: str = "shelly") -> dict:
    """A contact's state as Zigbee2MQTT publishes it: contact is true while the flap is closed."""
    more = {"shelly": {"handle_position": "open" if opened else "closed"}, "snzb04p": {"tamper": False},
            "warm": {"temperature": 7.5}}[kind]
    return {"contact": not opened, "battery_low": False, "battery": battery, "linkquality": 96, **more}


def contact(ieee: str, kind: str = "shelly", interview: str = "SUCCESSFUL") -> dict:
    """A contact as bridge/devices lists it – an end device on a battery that sleeps."""
    model_id, model, vendor, description, more = CONTACTS[kind]
    done = interview == "SUCCESSFUL"
    besides = {"handle_position": {"type": "enum", "values": ["closed", "tilted", "open"]},
               "tamper": {"type": "binary", "value_on": True, "value_off": False},
               "temperature": {"type": "numeric", "unit": "°C"}}[more]
    exposes = [{"type": "binary", "name": "contact", "property": "contact", "access": 1, "value_on": False,
                "value_off": True},
               {**besides, "name": more, "property": more, "access": 1},
               {"type": "binary", "name": "battery_low", "property": "battery_low", "access": 1, "value_on": True,
                "value_off": False},
               {"type": "numeric", "name": "battery", "property": "battery", "access": 1, "unit": "%",
                "value_min": 0, "value_max": 100},
               {"type": "enum", "name": "identify", "property": "identify", "access": 2, "values": ["identify"]},
               {"type": "numeric", "name": "linkquality", "property": "linkquality", "access": 1}]
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x71C4, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": model, "vendor": vendor, "description": description,
                           "exposes": exposes, "supports_ota": False, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "1.0.4" if done else None,
            "model_id": model_id, "manufacturer": vendor, "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": {}}


def detector_state(occupied: bool = False, lux: int = 12, battery: int = 100) -> dict:
    """A motion sensor's state as Zigbee2MQTT publishes it."""
    return {"occupancy": occupied, "illuminance": lux, "temperature": 20.4, "battery": battery,
            "motion_sensitivity": "high", "led_indication": False, "occupancy_timeout": 0, "linkquality": 116}


def snzb03p_state(battery: int = 100) -> dict:
    """The state of a SONOFF SNZB-03P – without illumination until its first motion."""
    return {"occupancy": False, "motion_timeout": 60, "battery": battery, "voltage": 3000, "linkquality": 220}


def detector(ieee: str, kind: str = "hue", interview: str = "SUCCESSFUL") -> dict:
    """A motion sensor as bridge/devices lists it – an end device on a battery that sleeps."""
    model_id, model, vendor, description, sensitivities = DETECTORS[kind]
    done = interview == "SUCCESSFUL"
    read = 5 if kind == "vallhorn" else 1
    exposes = [{"type": "binary", "name": "occupancy", "property": "occupancy", "access": read, "value_on": True,
                "value_off": False},
               {"type": "numeric", "name": "illuminance", "property": "illuminance", "access": 5, "unit": "lx"},
               {"type": "numeric", "name": "battery", "property": "battery", "access": read, "unit": "%",
                "value_min": 0, "value_max": 100},
               {"type": "enum", "name": "identify", "property": "identify", "access": 2, "values": ["identify"]},
               {"type": "numeric", "name": "linkquality", "property": "linkquality", "access": 1}]
    if kind == "snzb03p":   # no lux and nothing to identify it by
        exposes = [exposes[0], *exposes[2:3], exposes[-1],
                   {"type": "numeric", "name": "motion_timeout", "property": "motion_timeout", "access": 7,
                    "value_min": 5, "value_max": 60},
                   {"type": "enum", "name": "illumination", "property": "illumination", "access": 1,
                    "values": ["dim", "bright"]},
                   {"type": "numeric", "name": "voltage", "property": "voltage", "access": 5, "unit": "mV"}]
    elif sensitivities:   # the Hue
        exposes += [{"type": "numeric", "name": "temperature", "property": "temperature", "access": 1, "unit": "°C"},
                    {"type": "enum", "name": "motion_sensitivity", "property": "motion_sensitivity", "access": 7,
                     "values": sensitivities},
                    {"type": "binary", "name": "led_indication", "property": "led_indication", "access": 7,
                     "value_on": True, "value_off": False},
                    {"type": "numeric", "name": "occupancy_timeout", "property": "occupancy_timeout", "access": 7,
                     "value_min": 0, "value_max": 65535, "unit": "s"}]
    else:               # the VALLHORN
        exposes += [{"type": "numeric", "name": "voltage", "property": "voltage", "access": 5, "unit": "mV"},
                    {"type": "enum", "name": "lux_value", "property": "lux_value", "access": 7,
                     "values": ["always", "only_when_dark"]},
                    {"type": "numeric", "name": "timer", "property": "timer", "access": 7, "value_min": 10,
                     "value_max": 65534, "unit": "s"}]
    return {"ieee_address": ieee, "type": "EndDevice", "network_address": 0x6E32, "supported": done,
            "friendly_name": ieee, "disabled": False, "description": None,
            "definition": {"source": "native", "model": model, "vendor": vendor, "description": description,
                           "exposes": exposes, "supports_ota": True, "options": []} if done else None,
            "power_source": "Battery", "software_build_id": "2.53.6" if done else None,
            "model_id": model_id, "manufacturer": vendor, "interviewing": interview == "IN_PROGRESS",
            "interview_completed": done, "interview_state": interview, "endpoints": {}}


class FakeZ2M:
    """Zigbee2MQTT 2.x as the app sees it over MQTT. join_after: seconds after permit_join until a thermostat joins
    (None: nobody comes); interview: seconds its interview takes."""

    BASE = "zigbee2mqtt"
    COORDINATOR = {"ieee_address": "0x00124b0000000001", "type": "Coordinator", "friendly_name": "Coordinator",
                   "network_address": 0, "supported": True, "interview_state": "SUCCESSFUL", "definition": None}
    STICK = COORDINATOR["ieee_address"]

    def __init__(self, broker: FakeBroker, channel: int = 25, join_after: float | None = 2.0, interview: float = 1.0):
        self.broker, self.channel, self.join_after, self.interview = broker, channel, join_after, interview
        self.version = "2.14.3"
        self.firmware = "7.4.5 [GA]"         # the stick's, as Zigbee2MQTT names it (bridge/info)
        self.devices: list[dict] = []
        self.online = False
        self.permit_end: float | None = None
        self.silent = False             # True: requests are not answered
        self.remove_error: str | None = None   # error for a removal without force (device asleep)
        self.next_ieee = 0x8c65a3fffe1d0001
        self.states: dict[str, dict] = {}   # ieee -> the thermostat's state
        self.plans: dict[str, dict] = {}    # ieee -> {group: {day: schedule}} – all three plans of the thermostat
        self.delay = 0.05                   # seconds until a command has reached the thermostat (real: about 2)
        self.asleep: set[str] = set()       # thermostats that answer nothing
        self.unheard: set[str] = set()      # devices whose words the stick throws away – they still switch (29.11.2026:
                                            # a lamp after its pairing) – until Zigbee2MQTT starts anew …
        self.unheard_new = False            # … a device that joins is so from the end of its interview on …
        self.unheard_stays = False          # … and stays so after a restart too
        self.unreported: dict[str, set[str]] = {}   # device -> values it has not said yet (an IKEA lamp its
                                                    # brightness): left out of its state until a …/get asks for them
        self.commands: list[tuple[str, str, dict]] = []   # (ieee, "set" | "get", payload) as they came
        self.refused: list[str] = []        # why a command was refused (Zigbee2MQTT only logs it)
        self.requests: list[tuple[str, dict]] = []   # (what, body) of every bridge/request/<what> from the app
        self.ota_steps = 4                  # progress reports during a firmware update …
        self.ota_every = 0.05               # … this many seconds apart (real: every 30 s, 10 to 100 minutes in all)
        self.ota_error: str | None = None   # why a firmware update fails (e.g. the device does not take part)
        self.ota_firmware = "1.1.4"         # the firmware (software_build_id) after an update
        self.ota_forgets = {"smart_temperature_control": "OFF", "system_mode": "off"}   # … and what it forgets then
        self.w600_forgets = {"local_temperature_calibration": 0, "anti_freeze_temperature": 5}   # … a W600 (made up)
        self.lost: dict[str, int] = {}      # W600 -> so many of its next sets get lost on the way (it sleeps)
        self.valves: dict[str, float] = {}  # W600 -> how far its valve is open (per cent; not set: from its values)
        self.inner: dict[str, float] = {}   # W600 -> how warm it really is at it, without its correction (from its first one on)
        self.motor: dict[str, float] = {}   # TRV-ZBT -> how far its motor has the valve open – it does not say so (_drive)
        self.calibrating: dict[str, float] = {}   # W600 -> until when (monotonic) it measures its valve
        self.calibrate_time = 0.3           # seconds „Ventil einmessen“ takes (real: a few minutes)
        self.creeping: set[str] = set()     # W600s that open only bit by bit since then, see _w600_valve
        self.lingering: set[str] = set()    # thermostats that go on saying the old temperature after a new correction, until
                                            # the test lets them say another one
        self.held: dict[str, dict] = {}     # W600 -> the weekly plan it has got: {day: "06:00/home, 22:00/sleep"}
        self.uploads: dict[str, list[str]] = {}   # W600 -> how its next transfers of a plan end: "success" (if not set),
                                            # "failed", "idle" (Zigbee2MQTT started anew), "" (it never says a word more)
        self.upload_every = 0.05            # seconds between two words of such a transfer (real: some seconds to minutes)
        self.newest: dict[str, int] = {}    # device -> the firmware in Zigbee2MQTT's list (not set: the one it has)
        self.join_kind = "thermostat"       # what joins during a search: "thermostat", "plug", "light", "button" …
        self.light_kind = "floalt"          # … which lamp (see LIGHTS)
        self.button_kind = "rodret"         # … which switch (see BUTTONS)
        self.detector_kind = "hue"          # … which motion sensor (see DETECTORS)
        self.word_after = 0.48              # seconds after a motion a SNZB-03P says „dim“ or „bright“ (as the real one)
        self.climate_kind = "snzb02p"       # … which room sensor (see CLIMATES)
        self.contact_kind = "shelly"        # … which contact (see CONTACTS)
        self.join_more: list[tuple[float, str, str]] = []   # … more in the same search: (seconds after it, what, which)
        self.groups: dict[str, dict] = {}   # friendly name -> {id, members: [ieee]}
        self.next_group = 1
        self.binds: dict[str, set[str]] = {}   # switch -> the groups it is coupled with
        self.awake: dict[str, float] = {}   # switch -> until when (monotonic) it is awake after a press
        self.awake_for = 3.0                # seconds a switch stays awake after a press (real: a few)
        self.bind_wait = 0.2                # seconds Zigbee2MQTT waits for a sleeping switch before it gives up
        self.turns: dict[str, str] = {}     # switch -> what it sent last by turns (Hue Smart Button, Dimmschalter)
        self.hears_on_off = True            # False: coupled, the Smart Button no longer tells the stick on / off
        self.over: dict[str, str] = {}      # battery device -> the station it hangs on (not set: STICK)
        self.radio: dict[tuple[str, str], int | None] = {}   # (station, whom it hears) -> lqi: not set 180 for a battery
                                            # device on it, 150 between stations; None: it does not hear it. A battery
                                            # device that hangs elsewhere: the station still has it in its list, too
        self.scan_each = 0.01               # seconds the network map takes for a station (real: one and more) …
        self.scan_silent = 0.03             # … and for one that does not answer (real: about 16)
        self.open_at: set[str] = set()      # the stations that let new devices in ("*": all)
        self.via_silent = 0.1               # seconds until a silent station fails permit_join (real: 10 and more)
        self.unset: set[str] = set()        # paired again and not yet set up: a switch among them tells no presses
        self.lock = threading.RLock()
        self.telling = threading.RLock()    # never taken while holding lock
        broker.hooks.append(self._request)
        broker.hooks.append(self._command)

    # what Zigbee2MQTT publishes by itself
    def start(self, devices: list[dict] | None = None) -> None:
        with self.lock:
            if devices is not None:
                self.devices = devices
            self.online = True
            if not self.unheard_stays:
                self.unheard.clear()   # a restart sets the stick back
        self.broker.publish(f"{self.BASE}/bridge/state", {"state": "online"}, retain=True)
        self._info()
        self._devices()
        self._groups()
        for device in self.devices:
            if device["interview_state"] == "SUCCESSFUL":
                self._values(device["ieee_address"], cached=True)

    def stop(self) -> None:
        with self.lock:
            self.online, self.permit_end = False, None
            self.open_at.clear()
        self.broker.publish(f"{self.BASE}/bridge/state", {"state": "offline"}, retain=True)

    def _info(self) -> None:
        with self.lock:
            end = self.permit_end if self.permit_end and self.permit_end > time.time() else None
            info = {"version": self.version, "commit": "3c841fdf", "coordinator": {
                        "ieee_address": "0x00124b0000000001", "type": "EmberZNet", "meta": {"revision": self.firmware}},
                    "network": {"pan_id": 0x2B47, "extended_pan_id": "0x1122334455667788", "channel": self.channel},
                    "log_level": "info", "permit_join": end is not None,
                    "permit_join_end": int(end * 1000) if end else None, "restart_required": False,
                    "config": {"advanced": {"channel": self.channel}}, "config_schema": {"type": "object"}}
        self.broker.publish(f"{self.BASE}/bridge/info", info, retain=True)

    def _devices(self) -> None:
        with self.lock:
            devices = [self.COORDINATOR, *self.devices]
        self.broker.publish(f"{self.BASE}/bridge/devices", devices, retain=True)

    def _groups(self) -> None:
        with self.lock:
            groups = [{"id": g["id"], "friendly_name": name, "scenes": [],
                       "members": [{"ieee_address": m, "endpoint": 1} for m in g["members"]]}
                      for name, g in self.groups.items()]
        self.broker.publish(f"{self.BASE}/bridge/groups", groups, retain=True)

    def _event(self, kind: str, data: dict) -> None:
        self.broker.publish(f"{self.BASE}/bridge/event", {"type": kind, "data": data})

    def _fresh(self, ieee: str) -> dict:
        """The state a device starts with – a plug's, a lamp's or a thermostat's."""
        model = self._model(ieee)
        return (plug_state() if model == PLUG_MODEL else light_state() if model in LIGHT_MODELS
                else button_state() if model in BUTTON_MODELS else snzb03p_state() if model == "SNZB-03P"
                else detector_state() if model in DETECTOR_MODELS
                else climate_state() if model in CLIMATE_MODELS
                else contact_state(kind=CONTACT_MODELS[model]) if model in CONTACT_MODELS
                else w600_state() if model == W600_MODEL
                else trv_state())

    def _model(self, ieee: str) -> str | None:
        with self.lock:
            return next((d["model_id"] for d in self.devices if d["ieee_address"] == ieee), None)

    def _is_plug(self, ieee: str) -> bool:
        return self._model(ieee) == PLUG_MODEL

    def _values(self, ieee: str, asked=(), cached: bool = False) -> None:
        """The device's whole state, retained – as after every message from it; what it has not said yet (unreported)
        only once a …/get asked for it. A device the stick does not hear (unheard) says nothing. cached: what
        Zigbee2MQTT sends again after its start – with the time the device said it (last_seen), not now."""
        with self.telling:   # one after the other, as Zigbee2MQTT does: an older state never comes after a newer one
            with self.lock:
                if ieee in self.unheard and not cached:
                    return
                state = self.states.setdefault(ieee, self._fresh(ieee))
                if not (cached and state.get("last_seen")):
                    state["last_seen"] = datetime.fromtimestamp(time.time()).astimezone().isoformat(timespec="seconds")
                hidden = self.unreported.get(ieee, set())
                hidden.difference_update(asked)
                payload = {k: v for k, v in state.items() if k not in hidden}
            self.broker.publish(f"{self.BASE}/{ieee}", payload, retain=True)

    def report(self, ieee: str, **values) -> None:
        """The device reports by itself (someone turned the wheel, the room cooled down, the heater behind a plug
        heats, someone pressed the plug's button …)."""
        with self.lock:
            state = self.states.setdefault(ieee, self._fresh(ieee))
            before = dict(state)
            state.update(values)
            self._drive(ieee, before, values)
        self._values(ieee)

    def _drive(self, ieee: str, before: dict, new: dict) -> None:
        """The motor of a TRV-ZBT, as the recordings of two real ones show it (19.–26.12.2026) and as others heard theirs: it
        goes to its position when the thermostat changes between heating and pause, and at once when all three values come
        together. A position that comes without the others the thermostat confirms – but only closes with it, it does not
        open. (Whether it does from a valve that is not closed, nobody knows: here it does not.)"""
        state, positions = self.states[ieee], ("heating_valve_position", "idle_valve_position", "temperature_accuracy")
        if not all(k in state for k in positions):
            return   # not a TRV-ZBT
        goal, now = state[positions[0] if state["running_state"] == "heat" else positions[1]], self.motor.get(ieee)
        if now is None or goal < now or all(k in new for k in positions) or state["running_state"] != before["running_state"]:
            self.motor[ieee] = goal

    # a person at a motion sensor
    def move(self, ieee: str, occupied: bool = True, lux: int | None = None, bright: bool | None = None) -> None:
        """Someone begins to move in front of the sensor (occupied) – or it says that the motion is over; lux: the
        brightness it measured with it; bright: what a SNZB-03P says of it a moment later (None: that word gets lost)."""
        with self.lock:
            state = self.states.setdefault(ieee, self._fresh(ieee))
            state["occupancy"] = occupied
            if lux is not None:
                state["illuminance"] = lux
        self._values(ieee)
        if self._model(ieee) == "SNZB-03P":   # it says it twice
            self._values(ieee)
            if bright is not None:
                later(self.word_after, lambda: self.report(ieee, illumination="bright" if bright else "dim"))

    # someone at the flap of a contact
    def flap(self, ieee: str, opened: bool = True) -> None:
        """The flap goes up (opened) or falls shut – and the contact says so."""
        more = {"handle_position": "open" if opened else "closed"} if CONTACT_MODELS[self._model(ieee)] == "shelly" else {}
        self.report(ieee, contact=not opened, **more)

    def wake(self, ieee: str) -> None:
        """Someone presses the button of a room sensor: it is awake for awake_for seconds."""
        with self.lock:
            self.awake[ieee] = time.monotonic() + self.awake_for

    # a person at a switch
    def press(self, ieee: str, button: str = "") -> None:
        """Someone presses a switch (it wakes up for awake_for seconds): it tells the lamps of the groups it is coupled
        with by itself, and Zigbee2MQTT publishes what was pressed (action) – retained, as with retain: true.
        RODRET: button on, off, up (held: brightness_move_up … brightness_stop), down. Hue Smart Button: press, release,
        then on or off by turns. Hue Dimmschalter: on (on_press, on or off by turns, on_press_release), up, down.
        SONOFF SNZB-01P: single – coupled it does nothing."""
        with self.lock:
            self.awake[ieee] = time.monotonic() + self.awake_for
            model = self._model(ieee)
        kind = next(k for k, b in BUTTONS.items() if b[0] == model)

        def turn() -> str:
            with self.lock:
                self.turns[ieee] = "OFF" if self.turns.get(ieee, "OFF") == "ON" else "ON"
                return self.turns[ieee]
        if kind == "rodret":
            if button in ("on", "off"):
                self._tell(ieee, button, {"state": button.upper()})
            else:
                self._tell(ieee, f"brightness_move_{button}", {"brightness_step": 40 if button == "up" else -40,
                                                               **({"state": "ON"} if button == "up" else {})})
                self._tell(ieee, "brightness_stop", None)
        elif kind == "smart":
            self._tell(ieee, "press", None)
            self._tell(ieee, "release", None)
            said = turn()
            self._tell(ieee, said.lower() if self.hears_on_off else None, {"state": said})
        elif kind == "dimmer":   # the command goes out when the button is let go (a short press, not a hold)
            self._tell(ieee, f"{button}_press", None)
            self._tell(ieee, f"{button}_press_release", {"state": turn()} if button == "on" else
                       {"brightness_step": 30 if button == "up" else -30} if button in ("up", "down") else None)
        else:
            self._tell(ieee, "single", None)

    def _tell(self, ieee: str, action: str | None, command: dict | None) -> None:
        """One message of a press: the action to the stick, the command to the lamps of the switch's groups – their
        reports of the new state come after."""
        if action and ieee not in self.unset:
            with self.lock:
                state = self.states.setdefault(ieee, button_state())
                state["last_seen"] = datetime.fromtimestamp(time.time()).astimezone().isoformat(timespec="seconds")
                payload = {**state, "action": action}
            self.broker.publish(f"{self.BASE}/{ieee}", payload, retain=True)
        with self.lock:
            lamps = [m for g in sorted(self.binds.get(ieee, ())) for m in (self.groups.get(g) or {}).get("members", [])]
            devices = {d["ieee_address"]: d for d in self.devices}
        if command and self._model(ieee) != "SNZB-01P":   # the SNZB-01P's coupling does nothing
            for lamp in lamps:
                if lamp not in self.asleep and lamp in devices:
                    later(self.delay, lambda lamp=lamp: self._apply_light(lamp, dict(command), devices[lamp]))

    # commands to a thermostat
    def _command(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        if len(parts) != 3 or parts[0] != self.BASE or parts[2] not in ("set", "get") or not self.online:
            return
        ieee, kind = parts[1], parts[2]
        try:
            body = json.loads(payload)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self.refused.append("Invalid message")
            return
        with self.lock:
            self.commands.append((ieee, kind, body))
            known = any(d["ieee_address"] == ieee and d["interview_state"] == "SUCCESSFUL" for d in self.devices)
        if not known:
            self.refused.append(f"Entity '{ieee}' is unknown")
            return
        if ieee in self.asleep:
            return
        with self.lock:
            if kind == "set" and self.lost.get(ieee):   # lost on the way to a sleeping W600: nothing happens
                self.lost[ieee] -= 1
                return
            w600_get = kind == "get" and self._model(ieee) == W600_MODEL
        later(self.delay, lambda: self._apply(ieee, body) if kind == "set" else self._get_w600(ieee, body)
              if w600_get else self._values(ieee, asked=body))

    # the Aqara W600
    def _w600_valve(self, ieee: str, state: dict) -> float:
        """How far a W600's valve is open now: as set in valves – else made up from its values. After „Einmessen“ it begins at 0
        and opens by half a per cent in five minutes (the real one, 28.12.2026) – until it was warm enough for it once: with the
        next temperature it opens as usual."""
        if ieee in self.valves:
            return self.valves[ieee]
        if state["system_mode"] == "off":
            return 0.0
        if state["occupied_heating_setpoint"] >= 30:
            return 100.0
        gap = state["occupied_heating_setpoint"] - state["local_temperature"]
        if gap <= 0:
            self.creeping.discard(ieee)
            return 0.0
        return 0.5 if ieee in self.creeping else min(100.0, round(20 + 20 * gap, 1))

    def _get_w600(self, ieee: str, body: dict) -> None:
        """A question to a W600: position and calibrated are read from it; Zigbee2MQTT derives running_state from the
        position (lumi.ts, 11.05.2026)."""
        with self.lock:
            state = self.states.setdefault(ieee, w600_state())
            if "position" in body:
                state["position"] = self._w600_valve(ieee, state)
                state["running_state"] = "heat" if state["position"] > 0 else "idle"
            if "calibrated" in body:
                until = self.calibrating.get(ieee)
                state["calibrated"] = "in_progress" if until and time.monotonic() < until else "ready"
        self._values(ieee, asked=set(body) | (set(W600_PRESETS) if set(W600_PRESETS) & set(body) else set()))

    def w600_fallback(self, ieee: str) -> None:
        """A W600 that has had no room sensor value for 75 minutes: it takes its own sensor again and says so."""
        with self.lock:
            state = self.states.setdefault(ieee, w600_state())
            state.update(external_temperature_problem=True, local_temperature=state["local_temperature_internal"])
        self._values(ieee)

    @staticmethod
    def _w600_day(text: str) -> str | None:
        """A day of its weekly plan as Zigbee2MQTT repeats it – ValueError if it refuses it."""
        entries = sorted(entry.strip() for entry in text.split(",") if entry.strip())
        if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d/(home|away|sleep|vacation|wind_down)", x) for x in entries) \
                or len({x[:5] for x in entries}) < len(entries):
            raise ValueError(f"Invalid schedule '{text}'")
        return ", ".join(entries) or None

    def _w600_fetches(self, ieee: str, week: dict) -> None:
        """The W600 fetches the package with its weekly plan, like a firmware."""
        ends = self.uploads.get(ieee)
        end = ends.pop(0) if ends else "success"

        def ended() -> None:
            if end == "success":
                with self.lock:
                    self.held[ieee] = week
            self.report(ieee, schedule_upload_status=end)
        later(self.upload_every, lambda: self.report(ieee, schedule_upload_status="in_progress"))
        if end:
            later(2 * self.upload_every, ended)

    def w600_turns(self, ieee: str, when: datetime) -> None:
        """What a W600 does by its own plan at that time: the temperature of the preset that holds then – at a change of
        the plan, or when a temperature set by hand has held as long as it should. Nothing while its plan is off."""
        with self.lock:
            state, week = self.states.setdefault(ieee, w600_state()), self.held.get(ieee) or {}
            points = [(d * 1440 + int(entry[:2]) * 60 + int(entry[3:5]), entry[6:]) for d, day in enumerate(DAYS)
                      for entry in (week.get(day) or "").split(", ") if entry]
            if state["schedule"] != "ON" or not points:
                return
            now = when.weekday() * 1440 + when.hour * 60 + when.minute
            name = max([p for p in points if p[0] <= now] or points)[1]
            state.update(occupied_heating_setpoint=state[f"preset_{name}_temperature"], preset=name, override_active=False)
        self._values(ieee)

    def _apply_w600(self, ieee: str, body: dict) -> None:
        """What the W600's converters do with a set (lumi.ts, WT-A03E): check each value, write it, then publish."""
        with self.lock:
            state, fetch = self.states.setdefault(ieee, w600_state()), None
            new, used = dict(state), set()
            for key, value in body.items():
                error = None
                number = isinstance(value, (int, float)) and not isinstance(value, bool)
                if key == "occupied_heating_setpoint":
                    if number and 5 <= value <= 30:
                        new[key] = round(value * 2) / 2
                        if "system_mode" not in body and state["schedule"] == "ON":
                            new["override_active"] = True   # holds only for a while, then its own plan goes on
                    else:
                        error = f"{key} {value} out of range"
                elif key == "system_mode":
                    error = None if value in ("off", "auto", "heat") else f"system_mode {value} unknown"
                    if error is None:   # off and heat switch its own weekly plan off
                        new.update({key: value, "schedule": "ON" if value == "auto" else "OFF", "override_active": False})
                elif key == "local_temperature_calibration":   # it shows its temperature with it, in halves of a °C
                    if number and -5 <= value <= 5:
                        inner, shown = self.inner.get(ieee), state["local_temperature"]
                        if inner is None or round((inner + state[key]) * 2) / 2 != shown:   # it has said another one since
                            inner = shown - state[key]
                        self.inner[ieee] = inner
                        new[key] = round(value, 1)
                        if ieee not in self.lingering:
                            new["local_temperature"] = round((inner + value) * 2) / 2
                    else:
                        error = f"{key} {value} out of range"
                elif key == "anti_freeze_temperature":
                    if number and 5 <= value <= 15:
                        new[key] = round(value * 2) / 2
                    else:
                        error = f"{key} {value} out of range"
                elif key in ("child_lock", "window_detection", "temperature_control_abnormal_notification",
                             "schedule"):
                    allowed = ("LOCK", "UNLOCK") if key == "child_lock" else ("ON", "OFF")
                    if value in allowed:
                        new[key] = value
                    else:
                        error = f"Invalid value {value} for {key}"
                elif key in ("sensor", "external_temperature_input"):
                    if key == "sensor" and value not in ("internal", "external"):
                        error = "sensor must be one of: internal, external"
                    elif key == "sensor":
                        if value == "internal" and state["sensor"] == "external":
                            new.update(local_temperature=state["local_temperature_internal"],
                                       local_temperature_internal=0, external_temperature_problem=False)
                        elif value == "external" and state["sensor"] == "internal":
                            new["local_temperature_internal"] = state["local_temperature"]
                        new["sensor"] = value
                    elif not number or not -40 <= value <= 125:
                        error = "external_temperature_input must be between -40 and 125"
                    elif body.get("sensor", state["sensor"]) != "external":
                        error = "external_temperature_input can only be used when sensor is external"
                    else:
                        new.update(external_temperature_input=round(value, 2), local_temperature=round(value, 2),
                                   external_temperature_problem=False)
                elif key in W600_PRESETS or key.startswith("weekly_schedule_"):   # one converter for the five, one for
                    kind = key[:6]                                                # the days: each used once per message
                    if kind in used:
                        continue
                    used.add(kind)
                    if kind == "preset" and "preset_home_temperature" in self.unreported.get(ieee, ()):
                        error = "Preset temperature table is unknown"
                    elif kind == "preset" and number and 5 <= value <= 30:
                        new[key] = round(value * 2) / 2
                    elif kind == "preset":
                        error = f"{key} {value} out of range"
                    else:
                        try:
                            new[key] = self._w600_day(value)
                        except ValueError as exc:
                            error = str(exc)
                elif key == "save_schedule":   # takes all days of the message
                    if value != "trigger" or state["schedule_upload_status"] in ("staged", "in_progress"):
                        error = "A weekly schedule upload is already active" if value == "trigger" else f"Invalid {key}"
                    else:
                        try:
                            new.update({k: self._w600_day(x) for k, x in body.items() if k.startswith("weekly_schedule_")})
                            new["schedule_upload_status"] = "staged"
                            fetch = {day: new[f"weekly_schedule_{day}"] for day in DAYS}
                        except ValueError as exc:
                            error = str(exc)
                elif key == "temperature_setpoint_hold_duration":
                    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 65535:
                        new[key] = value
                    else:
                        error = f"{key} must be an integer between 0 and 65535"
                elif key == "calibrate":
                    if value == "start":
                        self.calibrating[ieee] = time.monotonic() + self.calibrate_time
                        self.creeping.add(ieee)
                        continue   # Zigbee2MQTT reports nothing for it
                    error = f"Invalid value {value} for calibrate"
                else:
                    error = f"No converter available for '{key}'"
                if error:
                    self.refused.append(error)
                    return                       # Zigbee2MQTT logs the error, publishes nothing
            if body.keys() == {"calibrate"}:
                return
            state.clear()
            state.update(new)
            self._w600_valve(ieee, state)   # is it warm enough for it now?
        self._values(ieee)
        if fetch is not None:
            self._w600_fetches(ieee, fetch)

    def _apply_plug(self, ieee: str, body: dict) -> None:
        """What the S60ZBTPF's converters do with a set: state and power_on_behavior; switched off it measures 0 W."""
        with self.lock:
            state = self.states.setdefault(ieee, plug_state())
            new = dict(state)
            for key, value in body.items():
                if key == "state" and isinstance(value, str) and value.upper() in ("ON", "OFF", "TOGGLE"):
                    value = value.upper()
                    new["state"] = ("OFF" if new["state"] == "ON" else "ON") if value == "TOGGLE" else value
                elif key == "power_on_behavior" and value in ("off", "on", "toggle", "previous"):
                    new[key] = value
                else:
                    self.refused.append(f"No converter available for '{key}'" if key not in ("state", "power_on_behavior")
                                        else f"Invalid value {value} for {key}")
                    return
            if new["state"] == "OFF":
                new.update(power=0, current=0)
            state.clear()
            state.update(new)
        self._values(ieee)

    def _apply_light(self, ieee: str, body: dict, device: dict) -> None:
        """What the light converters do with a set: state, brightness (switches on; 0 off), brightness_step,
        color_temp (within the lamp's range) and – a lamp with colours – color as hue and saturation; transition is
        taken and ignored. Then the lamp's new state comes back, with what the set said."""
        features = device["definition"]["exposes"][0]["features"]
        temp = next(f for f in features if f["property"] == "color_temp")
        colors = any(f["property"] == "color" for f in features)
        number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
        with self.lock:
            state = self.states.setdefault(ieee, light_state())
            new = dict(state)
            for key, value in body.items():
                if key == "state" and isinstance(value, str) and value.upper() in ("ON", "OFF", "TOGGLE"):
                    value = value.upper()
                    new["state"] = ("OFF" if new["state"] == "ON" else "ON") if value == "TOGGLE" else value
                elif key == "brightness" and number(value) and 0 <= value <= 254:
                    new["brightness"], new["state"] = (round(value), "ON") if value else (new["brightness"], "OFF")
                elif key == "brightness_step" and number(value):
                    level = max(0, min(254, new["brightness"] + round(value)))
                    new["brightness"], new["state"] = (level, "ON") if level else (new["brightness"], "OFF")
                elif key == "color_temp" and number(value):
                    new["color_temp"] = min(max(round(value), temp["value_min"]), temp["value_max"])
                    new["color_mode"] = "color_temp"
                elif key == "color" and colors and isinstance(value, dict) and number(value.get("hue")) \
                        and number(value.get("saturation")):
                    new["color"] = {"hue": value["hue"] % 360, "saturation": min(max(value["saturation"], 0), 100)}
                    new["color_mode"] = "hs"
                elif key != "transition":
                    self.refused.append(f"No converter available for '{key}'" if key not in
                                        ("state", "brightness", "brightness_step", "color_temp", "color") or
                                        (key == "color" and not colors) else f"Invalid value {value} for {key}")
                    return
            state.clear()
            state.update(new)
        self._values(ieee, asked=body)   # what it was told, Zigbee2MQTT knows

    def _apply_detector(self, ieee: str, body: dict, device: dict) -> None:
        """What a motion sensor's converters do with a set: motion_sensitivity (one of its values), led_indication,
        occupancy_timeout – as far as it has them; then its new state."""
        exposes = {e["property"]: e for e in device["definition"]["exposes"]}
        with self.lock:
            state = self.states.setdefault(ieee, detector_state())
            for key, value in body.items():
                e = exposes.get(key)
                good = e is not None and e["access"] & 2 and (
                    value in e["values"] if e["type"] == "enum" else isinstance(value, bool) if e["type"] == "binary"
                    else isinstance(value, int) and not isinstance(value, bool))
                if not good:
                    self.refused.append(f"No converter available for '{key}'" if e is None else
                                        f"Invalid value {value} for {key}")
                    return
                state[key] = value
        self._values(ieee)

    def _apply(self, ieee: str, body: dict) -> None:
        """What the TRV-ZBT's converters do with a set: check each value, write it, then publish the state."""
        with self.lock:
            device = next((d for d in self.devices if d["ieee_address"] == ieee), None)
        if device is None:   # removed while the command was on its way: nothing happens
            return
        if device["model_id"] == PLUG_MODEL:
            return self._apply_plug(ieee, body)
        if device["model_id"] in LIGHT_MODELS:
            return self._apply_light(ieee, body, device)
        if device["model_id"] in DETECTOR_MODELS:
            return self._apply_detector(ieee, body, device)
        if device["model_id"] == W600_MODEL:
            return self._apply_w600(ieee, body)
        with self.lock:
            state = self.states.setdefault(ieee, trv_state())
            plans = self.plans.setdefault(ieee, {g: {d: state[f"weekly_schedule_{d}"] for d in DAYS} for g in "123"})
            new = dict(state)
            for key, value in body.items():
                error = None
                if key == "occupied_heating_setpoint":
                    if isinstance(value, (int, float)) and 5 <= value <= 30:
                        new[key] = round(value * 2) / 2
                    else:
                        error = f"{key} {value} out of range"
                elif key == "system_mode":
                    error = None if value in ("off", "auto", "heat") else f"system_mode {value} unknown"
                    new[key] = value if error is None else new[key]
                elif key == "local_temperature_calibration":   # it shows its temperature with it
                    if isinstance(value, (int, float)) and -10 <= value <= 10:
                        new[key] = round(value, 1)
                        if ieee not in self.lingering:
                            new["local_temperature"] = round(state["local_temperature"] + value - state[key], 1)
                    else:
                        error = f"{key} {value} out of range"
                elif key == "frost_protection_temperature":
                    if isinstance(value, (int, float)) and 5 <= value <= 15:
                        new[key] = value
                    else:
                        error = f"{key} {value} out of range"
                elif key in ("schedule_active_group", "schedule_group_to_edit"):
                    if value in ("1", "2", "3"):
                        new[key] = value
                    else:
                        error = f"Invalid {key}: expected one of 1, 2, 3, got {value}"
                elif key.startswith("weekly_schedule_") and key[16:] in DAYS:
                    error = schedule_error(value)
                    if error is None:
                        plans[new["schedule_group_to_edit"]][key[16:]] = value
                        new[key] = value
                elif key in ("temporary_mode_mode", "temporary_mode_duration", "temporary_mode_target_temperature"):
                    mode = body.get("temporary_mode_mode", new["temporary_mode_mode"])
                    duration = body.get("temporary_mode_duration", new["temporary_mode_duration"])
                    if mode not in ("disabled", "timer", "boost") or not isinstance(duration, int) \
                            or not 1 <= duration <= 1440:
                        error = f"Invalid temporary mode {mode} / {duration}"
                    else:
                        new["temporary_mode_mode"] = mode
                        new["temporary_mode_duration"] = min(180, duration) if mode == "boost" else duration
                elif key == "smart_temperature_control":
                    if value in ("ON", "OFF"):
                        new[key] = value
                    else:
                        error = f"Invalid value {value} for {key}, expected ON or OFF"
                elif key in ("heating_valve_position", "idle_valve_position"):
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100:
                        new[key] = value
                    else:
                        error = f"{key} {value} out of range"
                elif key == "temperature_accuracy":
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and -1 <= value <= -0.2:
                        new[key] = round(value, 1)
                    else:
                        error = f"{key} {value} out of range"
                else:
                    error = f"No converter available for '{key}'"
                if error:
                    self.refused.append(error)
                    return                       # Zigbee2MQTT logs the error, publishes nothing
            if new["system_mode"] == "auto" and ("system_mode" in body or "schedule_active_group" in body):
                new["occupied_heating_setpoint"] = self.plan_now(plans[new["schedule_active_group"]])
            if "schedule_group_to_edit" in body and not any(k.startswith("weekly_schedule_") for k in body):
                new.update({f"weekly_schedule_{d}": plans[new["schedule_group_to_edit"]][d] for d in DAYS})
            short = new["occupied_heating_setpoint"] - new["local_temperature"]   # > 0: too cold
            heats = new["temporary_mode_mode"] == "boost" or (new["system_mode"] != "off" and (
                short >= -new["temperature_accuracy"] or (short > 0 and state["running_state"] == "heat")))
            new["running_state"] = "heat" if heats else "idle"   # a pause lasts until it is that much too cold
            before = dict(state)
            state.clear()
            state.update(new)
            self._drive(ieee, before, body)
        self._values(ieee)

    clock = staticmethod(datetime.now)   # the thermostats' clocks – a test may stop them

    @staticmethod
    def plan_now(days: dict) -> float:
        """The temperature a plan wants right now."""
        now = FakeZ2M.clock()
        minute, current = now.hour * 60 + now.minute, 5.0
        for part in sorted(days[DAYS[now.weekday()]].split()):
            at, temp = part.split("/")
            if int(at[:2]) * 60 + int(at[3:]) <= minute:
                current = float(temp)
        return current

    # requests from the app
    def _request(self, topic: str, payload: bytes) -> None:
        prefix = f"{self.BASE}/bridge/request/"
        if not topic.startswith(prefix) or not self.online or self.silent:
            return
        what = topic[len(prefix):]
        try:
            body = json.loads(payload)
        except ValueError:
            body = {}
        with self.lock:
            self.requests.append((what, body))
        if what == "device/ota_update/update":
            return self._ota(body)
        if what == "device/ota_update/check":
            return self._ota_check(body)
        if what in ("device/bind", "device/unbind"):
            return self._bind(what, body)
        if what == "device/reporting/configure":
            return self._reporting(body)
        if what == "networkmap":
            return self._networkmap(body)
        if what == "device/configure":
            return self._configure(body)
        answer: dict = {"data": {}, "status": "ok"}
        if what == "permit_join":
            seconds, device = body.get("time"), body.get("device")
            station = self._station(device) if device else None
            if not isinstance(seconds, int) or not 0 <= seconds <= 254:
                answer = {"data": {}, "status": "error", "error": "Invalid payload"}
            elif device and station is None:
                answer = {"data": {}, "status": "error", "error": f"Device '{device}' does not exist"}
            elif station in self.asleep:   # the others stay as they were
                with self.lock:
                    self.permit_end = None
                failed = {"data": {}, "status": "error", **({"transaction": body["transaction"]} if "transaction" in body
                                                            else {}),
                          "error": f"ZDO PERMIT_JOINING_RESPONSE {station} timed out after 10000ms"}
                return later(self.via_silent, lambda: self.broker.publish(f"{self.BASE}/bridge/response/{what}", failed))
            else:
                with self.lock:
                    self.permit_end = time.time() + seconds if seconds else None
                    if not seconds:
                        self.open_at.clear()
                    else:
                        self.open_at.add(station or "*")
                answer["data"] = {"time": seconds, **({"device": device} if device else {})}
                self._info()
                if seconds and self.join_after is not None:
                    later(self.join_after, self._join)
                    for after, what_more, which in self.join_more:
                        later(self.join_after + after, lambda more=(what_more, which): self._join(*more))
        elif what == "device/remove":
            ieee, force = body.get("id"), body.get("force") is True
            with self.lock:
                found = next((d for d in self.devices if d["ieee_address"] == ieee), None)
            if found is None:
                answer = {"data": {}, "status": "error", "error": f"Device '{ieee}' does not exist"}
            elif self.remove_error and not force:
                answer = {"data": {}, "status": "error", "error": self.remove_error}
            else:
                with self.lock:
                    self.devices.remove(found)
                answer["data"] = {"id": ieee, "block": False, "force": force}
                self.broker.publish(f"{self.BASE}/{ieee}", b"", retain=True)
                self._devices()
        elif what.startswith("group/"):
            answer = self._group_request(what, body)
        else:
            answer = {"data": {}, "status": "error", "error": f"Unknown request '{what}'"}
        if "transaction" in body:
            answer["transaction"] = body["transaction"]
        self.broker.publish(f"{self.BASE}/bridge/response/{what}", answer)

    def _station(self, name) -> str | None:
        """The address of the stick („coordinator“) or of a router, as Zigbee2MQTT finds it."""
        if isinstance(name, str) and name in ("coordinator", self.STICK):
            return self.STICK
        with self.lock:
            return next((d["ieee_address"] for d in self.devices if d["ieee_address"] == name), None)

    def _networkmap(self, body: dict) -> None:
        topic = f"{self.BASE}/bridge/response/networkmap"
        extra = {"transaction": body["transaction"]} if "transaction" in body else {}
        if body.get("type") != "raw":
            return self.broker.publish(topic, {"data": {}, "status": "error", **extra, "error":
                                               f"Type '{body.get('type')}' not supported, allowed are: raw,graphviz,plantuml"})
        with self.lock:
            stations = [self.STICK] + [d["ieee_address"] for d in self.devices if d["type"] == "Router"]
            wait = sum(self.scan_silent if s in self.asleep else self.scan_each for s in stations)

        def finish() -> None:
            if self.online:
                self.broker.publish(topic, {"data": {"type": "raw", "routes": False, "value": self.networkmap()},
                                            "status": "ok", **extra})
        later(wait, finish)

    def networkmap(self) -> dict:
        """Zigbee2MQTT's raw map: every device a node; for each station that answers whom it hears."""
        with self.lock:
            devices = [self.COORDINATOR, *self.devices]
            number = {d["ieee_address"]: d.get("network_address") or 0x1000 + i for i, d in enumerate(devices)}
            number[self.STICK] = 0
            stations = [d["ieee_address"] for d in devices if d["type"] != "EndDevice"]
            nodes, links = [], []
            for d in devices:
                ieee = d["ieee_address"]
                nodes.append({"ieeeAddr": ieee, "friendlyName": d["friendly_name"], "type": d["type"],
                              "networkAddress": number[ieee], "modelID": d.get("model_id"), "lastSeen": 1766400000000,
                              **({"failed": ["lqi"] if ieee in self.asleep else []} if ieee in stations else {})})
            for by in stations:
                if by in self.asleep:
                    continue
                for d in devices:
                    ieee = d["ieee_address"]
                    child = d["type"] == "EndDevice"
                    if child:
                        lqi = self.radio.get((by, ieee), 180 if self.over.get(ieee, self.STICK) == by else None)
                    else:
                        lqi = self.radio.get((by, ieee), 150)
                    if ieee == by or lqi is None:
                        continue
                    links.append({"source": {"ieeeAddr": ieee, "networkAddress": number[ieee]},
                                  "target": {"ieeeAddr": by, "networkAddress": number[by]},
                                  "deviceType": 2 if child else 0 if ieee == self.STICK else 1,
                                  "rxOnWhenIdle": 0 if child else 1, "relationship": 1 if child else 2,
                                  "permitJoining": 2, "depth": 1, "lqi": lqi, "routes": [], "sourceIeeeAddr": ieee,
                                  "targetIeeeAddr": by, "sourceNwkAddr": number[ieee], "linkquality": lqi})
        return {"nodes": nodes, "links": links}

    def _configure(self, body: dict) -> None:
        """device/configure: Zigbee2MQTT sets the device up again – what it reports (a room sensor: from 1 °C or its
        maker's step on), whom a switch tells its presses. It takes that only while it is awake."""
        topic, ieee = f"{self.BASE}/bridge/response/device/configure", body.get("id")
        extra = {"transaction": body["transaction"]} if "transaction" in body else {}
        with self.lock:
            found = next((d for d in self.devices if d["ieee_address"] == ieee), None)
        if found is None:
            return self.broker.publish(topic, {"data": {}, "status": "error", "error": f"Device '{ieee}' does not exist",
                                               **extra})

        def finish() -> None:
            with self.lock:
                awake = self.awake.get(ieee, 0) > time.monotonic()
                if awake:
                    self.unset.discard(ieee)
                    if found["model_id"] in CLIMATE_MODELS:   # the maker's step again
                        kind = next(k for k, c in CLIMATES.items() if c[0] == found["model_id"])
                        found["endpoints"] = climate(ieee, kind)["endpoints"]
            if not awake:
                return self.broker.publish(topic, {"data": {}, "status": "error", **extra, "error":
                                                   f"Failed to configure (Delivery failed for '{ieee}')"})
            self._devices()
            self.broker.publish(topic, {"data": {"id": ieee}, "status": "ok", **extra})
        later(0.01 if self.awake.get(ieee, 0) > time.monotonic() else self.bind_wait, finish)

    # a person with a device Zigbee2MQTT knows
    def pair_again(self, ieee: str, leaves: bool = False) -> bool:
        """Someone pairs it again: it joins over a station that lets devices in and forgets what it was set up to do. It
        only announces itself – leaves: it says goodbye first and joins like a new one. False: no station is open."""
        with self.lock:
            if not (self.online and self.permit_end and self.permit_end > time.time() and self.open_at):
                return False
            device = next(d for d in self.devices if d["ieee_address"] == ieee)
            self.over[ieee] = next(iter(self.open_at - {"*"}), self.STICK)
            self.awake[ieee] = time.monotonic() + self.awake_for
            self.binds.pop(ieee, None)
            self.unset.add(ieee)
            if leaves:
                self.devices.remove(device)
        if not leaves:
            self._event("device_announce", {"friendly_name": ieee, "ieee_address": ieee})
            later(self.delay, lambda: self._values(ieee))
            return True
        self._event("device_leave", {"friendly_name": ieee, "ieee_address": ieee})
        self._devices()
        with self.lock:
            self.devices.append(device)
            self.unset.discard(ieee)   # its interview sets it up
        self._event("device_joined", {"friendly_name": ieee, "ieee_address": ieee})
        self._event("device_interview", {"friendly_name": ieee, "status": "started", "ieee_address": ieee})
        later(self.interview, lambda: (self._event("device_interview", {
            "friendly_name": ieee, "status": "successful", "ieee_address": ieee, "supported": True,
            "definition": device["definition"]}), self._devices(), self._values(ieee)))
        return True

    def reconnect(self, ieee: str, station: str | None = None) -> None:
        """A device connects anew by itself: a lamp that got power again – or a battery device that lost its station and
        found another."""
        with self.lock:
            self.asleep.discard(ieee)
            if station:
                self.over[ieee] = station
        self._event("device_announce", {"friendly_name": ieee, "ieee_address": ieee})
        self._values(ieee)

    def _group_request(self, what: str, body: dict) -> dict:
        """group/add, group/remove, group/members/add, group/members/remove – a lamp that is asleep (no power) cannot
        be put into a group or taken out."""
        with self.lock:
            if what == "group/add":
                name = body.get("friendly_name")
                if not isinstance(name, str) or name in self.groups:
                    return {"data": {}, "status": "error", "error": f"friendly_name '{name}' is already in use"}
                gid = body.get("id") or self.next_group
                self.next_group = max(self.next_group, gid) + 1
                self.groups[name] = {"id": gid, "members": []}
                data = {"id": gid, "friendly_name": name}
            elif what == "group/remove":
                name = body.get("id")
                if name not in self.groups:
                    return {"data": {}, "status": "error", "error": f"Group '{name}' does not exist"}
                self.groups.pop(name)
                data = {"id": name, "force": body.get("force") is True}
            elif what in ("group/members/add", "group/members/remove"):
                name, device = body.get("group"), body.get("device")
                if name not in self.groups:
                    return {"data": {}, "status": "error", "error": f"Group '{name}' does not exist"}
                if not any(d["ieee_address"] == device for d in self.devices):
                    return {"data": {}, "status": "error", "error": f"Device '{device}' does not exist"}
                if device in self.asleep:
                    return {"data": {}, "status": "error", "error": f"Failed to {what.rsplit('/', 1)[1]} '{device}' "
                                                                     f"(Delivery failed for '{device}')"}
                members = self.groups[name]["members"]
                if what.endswith("add") and device not in members:
                    members.append(device)
                elif what.endswith("remove") and device in members:
                    members.remove(device)
                data = {"device": device, "endpoint": "default", "group": name}
            else:
                return {"data": {}, "status": "error", "error": f"Unknown request '{what}'"}
        self._groups()
        return {"data": data, "status": "ok"}

    def _bind(self, what: str, body: dict) -> None:
        """device/bind and device/unbind of a switch with a group: it takes it only while it is awake – pressed just
        before, or within bind_wait seconds after the request."""
        src, target, clusters = body.get("from"), body.get("to"), body.get("clusters") or ["genOnOff", "genLevelCtrl"]
        verb = what.split("/")[1]
        topic = f"{self.BASE}/bridge/response/{what}"
        extra = {"transaction": body["transaction"]} if "transaction" in body else {}
        with self.lock:
            known = any(d["ieee_address"] == src for d in self.devices)
            group = target in self.groups
        if not known:
            return self.broker.publish(topic, {"data": {}, "status": "error", "error": f"Source device '{src}' does not exist", **extra})
        if not group:
            return self.broker.publish(topic, {"data": {}, "status": "error", "error": f"Target '{target}' does not exist", **extra})

        def finish() -> None:
            with self.lock:
                awake = self.awake.get(src, 0) > time.monotonic()
                if awake:
                    coupled = self.binds.setdefault(src, set())
                    (coupled.add if verb == "bind" else coupled.discard)(target)
            if awake:
                return self.broker.publish(topic, {"data": {"from": src, "from_endpoint": "default", "to": target,
                                                            "clusters": clusters, "failed": []}, "status": "ok", **extra})
            self.broker.publish(topic, {"data": {}, "status": "error", **extra, "error":
                                        f"Failed to {verb} cluster '{clusters[0]}' from '{src}' to '{target}' "
                                        f"(Error: Delivery failed for '{src}')"})
        with self.lock:
            awake = self.awake.get(src, 0) > time.monotonic()
        if awake:
            finish()
        else:
            later(self.bind_wait, finish)

    def _reporting(self, body: dict) -> None:
        """device/reporting/configure (a room sensor: from what change on it reports): checked like Zigbee2MQTT does,
        then the sensor takes it only while it is awake – woken just before (wake), or within bind_wait seconds after
        the request. An Aqara takes no reporting. Zigbee2MQTT publishes the devices before it answers."""
        topic = f"{self.BASE}/bridge/response/device/reporting/configure"
        extra = {"transaction": body["transaction"]} if "transaction" in body else {}
        ieee, number = body.get("id"), body.get("endpoint")
        if (number is None or body.get("cluster") is None or body.get("attribute") is None
                or not isinstance(body.get("minimum_report_interval"), int)
                or not isinstance(body.get("maximum_report_interval"), int)
                or not isinstance(body.get("reportable_change", 0), (int, float))):
            return self.broker.publish(topic, {"data": {}, "status": "error", "error": "Invalid payload", **extra})
        with self.lock:
            found = next((d for d in self.devices if d["ieee_address"] == ieee), None)
            endpoint = ((found or {}).get("endpoints") or {}).get(str(number))
        if found is None:
            return self.broker.publish(topic, {"data": {}, "status": "error", "error": f"Device '{ieee}' does not exist",
                                               **extra})
        if endpoint is None:
            return self.broker.publish(topic, {"data": {}, "status": "error", **extra,
                                               "error": f"Device '{ieee}' does not have endpoint '{number}'"})
        command = f"ZCL command {ieee}/{number} {body['cluster']}.configReport([{body['attribute']}])"

        def finish() -> None:
            with self.lock:
                awake = self.awake.get(ieee, 0) > time.monotonic()
                takes = awake and found.get("model_id") != CLIMATES["aqara"][0]
                if takes:
                    entry = {"cluster": body["cluster"], "attribute": body["attribute"],
                             "minimum_report_interval": body["minimum_report_interval"],
                             "maximum_report_interval": body["maximum_report_interval"],
                             "reportable_change": body.get("reportable_change")}
                    endpoint["configured_reportings"] = [r for r in endpoint["configured_reportings"]
                                                         if (r["cluster"], r["attribute"]) != (entry["cluster"],
                                                                                               entry["attribute"])] + [entry]
            if not takes:
                why = "Delivery failed for '" + ieee + "'" if not awake else "Status 'UNSUPPORTED_ATTRIBUTE'"
                return self.broker.publish(topic, {"data": {}, "status": "error", "error": f"{command} failed ({why})",
                                                   **extra})
            self._devices()
            data = {key: body.get(key) for key in ("id", "endpoint", "cluster", "maximum_report_interval",
                                                   "minimum_report_interval", "reportable_change", "attribute")}
            self.broker.publish(topic, {"data": data, "status": "ok", **extra})

        with self.lock:
            awake = self.awake.get(ieee, 0) > time.monotonic()
        if awake:
            finish()
        else:
            later(self.bind_wait, finish)

    def _ota_check(self, body: dict) -> None:
        """„Is there a newer firmware?“: Zigbee2MQTT wakes the device to hear which one it has, looks into its list and says
        the result in the device's state, then in its answer."""
        ieee, topic = body.get("id"), f"{self.BASE}/bridge/response/device/ota_update/check"
        extra = {"transaction": body["transaction"]} if "transaction" in body else {}

        def finish() -> None:
            with self.lock:
                known = any(d["ieee_address"] == ieee for d in self.devices)
                have = ((self.states.get(ieee) or {}).get("update") or {}).get("installed_version")
            if not known or ieee in self.asleep or self.ota_error:
                why = f"Device '{ieee}' does not exist" if not known else (
                    f"Failed to check if OTA update available for '{ieee}' "
                    f"({self.ota_error or 'Device did not respond to OTA request'})")
                return self.broker.publish(topic, {"data": {}, "status": "error", "error": why, **extra})
            newest = self.newest.get(ieee, have)
            self.report(ieee, update={"state": "available" if newest > have else "idle", "installed_version": have,
                                      "latest_version": newest})
            self.broker.publish(topic, {"data": {"id": ieee, "update_available": newest > have, "downgrade": False},
                                        "status": "ok", **extra})
        later(self.ota_every, finish)

    def _ota(self, body: dict) -> None:
        """A firmware update: the device reports its progress (update.progress, update.remaining); Zigbee2MQTT answers
        only at the end – with the firmware before and after, or with its error."""
        ieee = body.get("id")
        topic = f"{self.BASE}/bridge/response/device/ota_update/update"
        answer = {"data": {"id": ieee}, "status": "error", **({"transaction": body["transaction"]}
                                                              if "transaction" in body else {})}
        with self.lock:
            found = next((d for d in self.devices if d["ieee_address"] == ieee), None)
            update = dict((self.states.get(ieee) or {}).get("update") or {})
        if found is None:
            return self.broker.publish(topic, {**answer, "error": f"Device '{ieee}' does not exist"})
        if update.get("state") != "available":
            return self.broker.publish(topic, {**answer, "error": f"Update of '{ieee}' failed (No image available)"})
        if self.ota_error or ieee in self.asleep:
            failed = {**answer, "error": f"Update of '{ieee}' failed ({self.ota_error or 'Device did not respond'})"}
            return later(self.ota_every, lambda: self.broker.publish(topic, failed))
        old, before, latest = found.get("software_build_id"), update.get("installed_version"), update.get("latest_version")

        def step(n: int) -> None:
            if n < self.ota_steps:
                self.report(ieee, update={"state": "updating", "progress": round(100 * n / self.ota_steps, 2),
                                          "remaining": round((self.ota_steps - n) * self.ota_every),
                                          "installed_version": before, "latest_version": latest})
                return later(self.ota_every, lambda: step(n + 1))
            with self.lock:
                found["software_build_id"] = self.ota_firmware
                if found["model_id"] == W600_MODEL:
                    forgets = dict(self.w600_forgets)
                else:
                    state = self.states.setdefault(ieee, trv_state())
                    plans = self.plans.setdefault(ieee, {g: {d: state[f"weekly_schedule_{d}"] for d in DAYS}
                                                         for g in "123"})
                    for key, value in self.ota_forgets.items():   # a forgotten plan is gone from the thermostat too
                        if key.startswith("weekly_schedule_"):
                            plans[state["schedule_group_to_edit"]][key[16:]] = value
                    forgets = {**self.ota_forgets, **({"running_state": "idle"}
                                                     if self.ota_forgets.get("system_mode") == "off" else {})}
            self.report(ieee, update={"state": "idle", "installed_version": latest, "latest_version": latest},
                        **forgets)
            self._devices()
            self.broker.publish(topic, {**answer, "status": "ok", "data": {
                "id": ieee, "from": {"software_build_id": old, "file_version": before},
                "to": {"software_build_id": self.ota_firmware, "file_version": latest}}})

        later(self.ota_every, lambda: step(0))

    def _join(self, what: str | None = None, which: str | None = None) -> None:
        """A thermostat whose middle button was held for 2 s (a plug whose button was held for 5 s, a lamp that was
        reset): it joins, is interviewed, reports its values. what, which: of join_more, else as set for the search."""
        what = what or self.join_kind
        build, kind = {"light": (light, self.light_kind), "button": (button, self.button_kind),
                       "detector": (detector, self.detector_kind), "contact": (contact, self.contact_kind),
                       "climate": (climate, self.climate_kind)}.get(what, (None, None))
        make = (lambda i, *a: build(i, which or kind, *a)) if build \
            else plug if what == "plug" else w600 if what == "w600" else thermostat
        with self.lock:
            if not (self.online and self.permit_end and self.permit_end > time.time()):
                return
            ieee = f"0x{self.next_ieee:016x}"
            self.next_ieee += 1
            device = make(ieee, "IN_PROGRESS")
            self.devices.append(device)
            if device["type"] == "EndDevice":
                self.over[ieee] = next(iter(self.open_at - {"*"}), self.STICK)
        self._event("device_joined", {"friendly_name": ieee, "ieee_address": ieee})
        self._event("device_interview", {"friendly_name": ieee, "status": "started", "ieee_address": ieee})
        self._devices()

        def done() -> None:
            finished = make(ieee)
            with self.lock:
                if device not in self.devices:
                    return
                self.devices[self.devices.index(device)] = finished
            if self.unheard_new:
                with self.lock:
                    self.unheard.add(ieee)
            if what == "w600":
                with self.lock:
                    self.states[ieee] = w600_state(setpoint=22, new=True)
            self._event("device_interview", {"friendly_name": ieee, "status": "successful", "ieee_address": ieee,
                                             "supported": True, "definition": finished["definition"]})
            self._devices()
            self._values(ieee)

        later(self.interview, done)
