"""Tests for the care after a restart of Zigbee2MQTT (0.5.2): every thermostat, room sensor and motion sensor that spoke
within AFTERCARE (70 minutes) before has to speak again within as long – else the start page names it and says what to
press there, until it speaks again or someone taps „OK“. On 29.11.2026 the thermostat was silent for more than two
hours after a restart, until its button was pressed. Lamps and plugs hang on the power and find their way back by
themselves; a switch speaks only when pressed – they are not watched.

Mosquitto and Zigbee2MQTT are played by tests/fake_mqtt.py – nothing real is reached. The 70 minutes pass by
travel(): every time the app keeps is moved back by as much.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_mqtt import FakeBroker, FakeZ2M, button, climate, detector, light, thermostat  # noqa: E402
from heizapp.service import AFTERCARE, ActionError, Service  # noqa: E402
from heizapp.zigbee_net import ZigbeeNet  # noqa: E402

PASSWORD = "app-passwort-nur-fuer-den-test"
TRV, SNZB, SML = "0x8c65a3fffe1d0e01", "0x8c65a3fffe1d0c01", "0x8c65a3fffe1d0a01"
RODRET, FLOALT = "0x8c65a3fffe1d00b1", "0x8c65a3fffe1d00f1"
AT = r"(gestern )?um \d\d:\d\d"   # when Zigbee2MQTT started anew, in a notice


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    """A thermostat, a room sensor, a motion sensor, a switch and a lamp in a simulated Zigbee2MQTT."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.broker = FakeBroker(users={"holitherm": PASSWORD})
        self.addCleanup(self.broker.close)
        self.z2m = FakeZ2M(self.broker, channel=25)
        self.z2m.delay = 0.01
        self.z2m.start([thermostat(TRV), climate(SNZB, "snzb02d"), detector(SML, "hue"), button(RODRET, "rodret"),
                        light(FLOALT, "floalt")])
        (self.tmp / "zigbee-mqtt.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": self.broker.port, "user": "holitherm", "password": PASSWORD}))
        self.net = ZigbeeNet(self.tmp, retry=(0.05,))
        self.addCleanup(self.net.stop)
        self.net.start()
        until(lambda: self.net.problem() is None and all((self.net.thermostat(i) or {}).get("values")
                                                         for i in (TRV, SNZB, SML, RODRET, FLOALT)))
        conf = self.tmp / "heizungen.conf"
        conf.write_text("")
        self.service = Service(str(conf), str(self.tmp / "data.json"), poll_interval=3600)
        self.service.attach_zigbee(self.net)
        self.service.state()   # the page asks for it every few seconds

    def report(self, *devices):
        """The devices speak by themselves (a new reading, someone moves, a button pressed …)."""
        for ieee in devices:
            before = self.net.thermostat(ieee)["seq"]
            self.z2m.report(ieee)
            until(lambda: self.net.thermostat(ieee)["seq"] > before)

    def restart(self, watched=None):
        """Zigbee2MQTT starts anew – „Zigbee neu starten“, by hand or by itself. Its states come again, but with the
        time the devices said them. watched: wait until the app watches this many devices."""
        before = self.net.online_at()
        self.z2m.stop()
        until(lambda: self.net.problem())
        self.z2m.start()
        until(lambda: self.net.online_at() > before and self.net.problem() is None)
        if watched is not None:
            until(lambda: len(self.service._care_pending) == watched)
        time.sleep(1.02 - time.time() % 1)   # what comes now has a last_seen after the start (whole seconds)

    def notices(self):
        return [n for n in self.service.state()["notices"] if n["id"].startswith("neustart-")]

    def age(self, ieee, seconds):
        """As if the device had spoken last `seconds` ago."""
        with self.net._lock:
            self.net._states[ieee]["heard"] -= seconds

    def travel(self, seconds):
        """As if `seconds` had passed: when Zigbee2MQTT started anew and when each device spoke, all that much earlier."""
        with self.net._lock:
            for state in self.net._states.values():
                state["heard"] -= seconds
        with self.service._care_lock:
            for kept in (self.service._care_pending, self.service._care_lost):
                kept.update({ieee: (at - seconds, kind) for ieee, (at, kind) in kept.items()})


class AftercareTest(Base):
    def test_who_stays_silent_is_named_until_it_speaks(self):
        self.report(TRV, SNZB, SML)   # all three spoke just now
        with self.assertLogs("heizapp", "INFO") as said:
            self.restart(watched=3)   # not the switch and the lamp
        self.assertIn("dass sich 3 Batteriegerät(e) wieder melden", "\n".join(said.output))
        self.assertEqual(sorted(self.service._care_pending), sorted([TRV, SNZB, SML]))
        self.report(SNZB, SML)   # they speak again – the thermostat not: it lost the network
        self.travel(AFTERCARE - 60)
        self.service._aftercare_check()
        self.assertEqual(self.notices(), [])   # it still has a minute
        self.travel(60)
        with self.assertLogs("heizapp", "WARNING") as said:
            self.service._aftercare_check()
        self.assertRegex("\n".join(said.output),
                         r"Thermostat „Thermostat 0E01“ meldet sich seit dem Neustart " + AT + " nicht mehr")
        notices = self.notices()
        self.assertEqual([(n["id"], n["device"]) for n in notices], [("neustart-" + TRV, TRV)])
        self.assertRegex(notices[0]["text"], r"^Das Thermostat „Thermostat 0E01“ meldet sich seit dem Zigbee-Neustart "
                                             + AT + r" nicht mehr – bitte einmal die mittlere Taste am Thermostat "
                                             r"drücken\. Blinkt dann das Verbindungszeichen, muss es neu angelernt "
                                             r"werden\. Sonst kurz nachsehen, ob „Automatik“ noch an ist: Die Taste kann "
                                             r"das umschalten\.$")
        self.service._aftercare_check()   # said once
        self.report(TRV)   # its button was pressed
        with self.assertLogs("heizapp", "INFO") as said:
            self.service._aftercare_check()
        self.assertIn("Thermostat „Thermostat 0E01“ meldet sich wieder (still seit dem Neustart um",
                      "\n".join(said.output))
        self.assertEqual(self.notices(), [])
        self.assertEqual((self.service._care_pending, self.service._care_lost), ({}, {}))

    def test_what_to_press_at_a_sensor_and_a_motion_sensor(self):
        self.service.update_sensor(SNZB, {"name": "Flur"})
        self.report(TRV, SNZB, SML)
        self.restart(watched=3)
        self.travel(AFTERCARE)
        self.service._aftercare_check()
        texts = sorted(n["text"] for n in self.notices())
        self.assertEqual(len(texts), 3)
        self.assertRegex(texts[0], r"^Das Thermostat „Thermostat 0E01“ .* bitte einmal die mittlere Taste")
        self.assertRegex(texts[1], r"^Der Bewegungsmelder „.+“ meldet sich seit dem Zigbee-Neustart " + AT + r" nicht "
                                   r"mehr – bitte kurz die Taste am Bewegungsmelder drücken\.$")
        self.assertRegex(texts[2], r"^Der Raumfühler „Flur“ meldet sich seit dem Zigbee-Neustart " + AT + r" nicht "
                                   r"mehr – bitte kurz die Taste am Fühler drücken\.$")

    def test_only_who_spoke_shortly_before(self):
        self.report(SNZB)
        self.age(TRV, AFTERCARE + 60)   # silent for longer already – that is not the restart's doing
        self.age(SML, AFTERCARE + 60)
        self.restart(watched=1)
        self.assertEqual(list(self.service._care_pending), [SNZB])

    def test_ok_hides_it(self):
        self.report(TRV, SNZB, SML)
        self.restart(watched=3)
        self.travel(AFTERCARE)
        self.service._aftercare_check()
        self.assertIn("neustart-" + TRV, [n["id"] for n in self.notices()])
        self.assertEqual(self.service.notice_ok("neustart-" + TRV), {})
        self.assertNotIn("neustart-" + TRV, [n["id"] for n in self.notices()])
        with self.assertRaises(ActionError) as caught:
            self.service.notice_ok("neustart-" + TRV)
        self.assertEqual(caught.exception.status, 404)

    def test_a_second_restart_keeps_the_first_time(self):
        self.report(TRV, SNZB, SML)
        self.restart(watched=3)
        first = self.service._care_pending[TRV][0]
        self.restart()   # silent since the first one: that one counts
        self.assertEqual(self.service._care_pending[TRV][0], first)
        self.travel(AFTERCARE)
        self.service._aftercare_check()
        self.assertEqual(self.service._care_lost[TRV][0], first - AFTERCARE)
        self.restart()   # still silent after a third one: the notice stays as it is
        self.assertEqual(self.service._care_lost[TRV][0], first - AFTERCARE)
        self.assertNotIn(TRV, self.service._care_pending)

    def test_gone_from_the_network_no_notice(self):
        self.report(TRV, SNZB, SML)
        self.restart(watched=3)
        self.net.remove(SML, force=True)
        self.travel(AFTERCARE)
        self.service._aftercare_check()
        self.assertNotIn("neustart-" + SML, [n["id"] for n in self.notices()])
        self.assertNotIn(SML, self.service._care_lost)

    def test_without_a_restart_nothing(self):
        self.report(TRV, SNZB, SML)
        self.service._aftercare_check()
        self.assertEqual((self.service._care_pending, self.notices()), ({}, []))


if __name__ == "__main__":
    unittest.main()
