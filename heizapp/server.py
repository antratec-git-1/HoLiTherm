"""HTTP server: JSON API for the web UI plus the static files in web/. Standard library only."""
from __future__ import annotations

import base64
import errno
import hmac
import json
import logging
import mimetypes
import os
import re
import shutil
import socket
import socketserver
import time
from contextlib import suppress
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import APP_NAME, COPYRIGHT, LICENSE, REPO_URL, __version__, netzbild
from .access import COOKIE, SetupAccess
from .backup import Backups, SavedFile
from .handy import Phones, home_address
from .kamera import Cameras, Live
from .remote import Remote
from .restore import Restore, Upload
from .service import ActionError, Service
from .support import Download, Support
from .update import Updater
from .wifi import Wifi
from .zigbee import Zigbee

log = logging.getLogger(__name__)
WEB_DIR = (Path(__file__).resolve().parent.parent / "web").resolve()
mimetypes.add_type("font/woff2", ".woff2")   # the font in web/fonts – older Pythons and slim images do not know it
MAX_BODY = 256 * 1024
VIEWER_PATIENCE = 10.0   # seconds a browser may take nothing of a live picture before the app ends it (a phone gone to sleep)
SAVE_PATIENCE = 60.0     # … and nothing of a file it saves, or how long one it sends may stop
UPLOAD = "/api/backup/upload"   # the one request whose body is a file
DRAIN = 64 << 20         # of a file that is refused, the rest is still taken in up to here (_drain)
PUBLIC, SETUP = True, False   # PUBLIC: usable from the simple view without PIN
# When someone switches the light is none of the protocol's business: these requests go to the detailed log only
# (failures are logged as always)
QUIET = re.compile(r"/api/(rooms/[\w\-]+/light(/dim)?|lights/(all|(0x[0-9a-f]{16}|matter-\d+-\d+)/(switch|set)))")
# A card with „Vorschaubild“ on asks for its picture again and again, also while the camera is gone: kamera.py says that once
PREVIEW = re.compile(r"/api/cameras/[\w\-]+/preview")


def _routes(s: Service, u: Updater, w: Wifi, t: Remote, z: Zigbee, p: Support, c: Cameras, k: Backups, y: Restore, f: Phones):
    h = r"([\w:.\-]+)"  # heater id (serial number or host:<ip>)
    i = r"([\w\-]+)"    # room / plan id
    x = r"(0x[0-9a-f]{16})"   # a Zigbee device: its IEEE address
    lamp = r"(0x[0-9a-f]{16}|matter-\d{1,18}-\d{1,5})"   # a lamp: in the Zigbee network or in the Matter program
    return [
        # simple view (residents) – never needs the PIN
        ("GET", r"/api/state", lambda m, b, r: r.state(), PUBLIC),
        ("POST", rf"/api/rooms/{i}/setpoint", lambda m, b, r: s.set_setpoint("room", m[1], b.get("temp")), PUBLIC),
        ("POST", rf"/api/rooms/{i}/mode",
         lambda m, b, r: s.set_mode("room", m[1], b.get("mode"), b.get("minutes")), PUBLIC),
        ("POST", rf"/api/heaters/{h}/setpoint", lambda m, b, r: s.set_setpoint("heater", m[1], b.get("temp")), PUBLIC),
        ("POST", rf"/api/heaters/{h}/mode",
         lambda m, b, r: s.set_mode("heater", m[1], b.get("mode"), b.get("minutes")), PUBLIC),
        ("POST", rf"/api/heaters/{h}/plug/on", lambda m, b, r: s.plug_on(m[1]), PUBLIC),   # its plug was switched off
        ("POST", rf"/api/notices/{i}/ok", lambda m, b, r: s.notice_ok(m[1]), PUBLIC),   # „Die Waschmaschine ist fertig“
        ("POST", rf"/api/heaters/{h}/silent-ok", lambda m, b, r: s.silent_ok(m[1]), PUBLIC),   # „Keine Antwort“: „OK“
        ("POST", rf"/api/rooms/{i}/light", lambda m, b, r: s.switch_room_light(m[1], b), PUBLIC),   # „Licht an“ / „aus“
        ("POST", rf"/api/rooms/{i}/light/dim", lambda m, b, r: s.dim_room_light(m[1], b), PUBLIC),  # „heller“ / „dunkler“
        ("POST", r"/api/lights/all", lambda m, b, r: s.set_all_lights(b), PUBLIC),   # the start picture: every lamp
        ("POST", rf"/api/lights/{lamp}/switch", lambda m, b, r: s.switch_light(m[1], b), PUBLIC),     # one lamp
        ("POST", rf"/api/lights/{lamp}/set", lambda m, b, r: s.set_light(m[1], b), PUBLIC),   # „Einstellen“: brightness, colour
        ("GET", rf"/api/rooms/{i}/history/(\d{{4}}-\d{{2}}-\d{{2}})",   # Verlauf of one day
         lambda m, b, r: s.history_view("room", m[1], m[2]), PUBLIC),
        ("GET", rf"/api/heaters/{h}/history/(\d{{4}}-\d{{2}}-\d{{2}})",
         lambda m, b, r: s.history_view("heater", m[1], m[2]), PUBLIC),
        ("GET", r"/api/thermostats/calm/(\d{4}-\d{2}-\d{2})", lambda m, b, r: s.calm_view(m[1]), PUBLIC),   # Ruhe-Vergleich
        ("GET", rf"/api/cameras/{i}/live", lambda m, b, r: c.live(m[1], r.local_ip(), r.client_ip()), PUBLIC),   # a camera
        ("GET", rf"/api/cameras/{i}/preview",   # … on its card, if „Vorschaubild“ is on
         lambda m, b, r: c.live(m[1], r.local_ip(), r.client_ip(), preview=True), PUBLIC),
        ("PUT", rf"/api/cameras/{i}/preview", lambda m, b, r: c.switch_preview(m[1], b, r.local_ip(), r.client_ip()), PUBLIC),
        # „Verbrauch“ is for everyone since 0.5.29 – only its settings need the PIN (PUT /api/costs)
        ("GET", r"/api/power/(day|week|month)/(\d{4}-\d{2}-\d{2})",   # every plug in a day, week, month
         lambda m, b, r: s.power_view(m[1], m[2]), PUBLIC),
        ("GET", r"/api/power/curve", lambda m, b, r: s.power_curve(), PUBLIC),   # the start picture: all plugs, 24 hours
        ("GET", rf"/api/plugs/{i}/energy/(\d{{4}}-\d{{2}}-\d{{2}})",   # a plug: one day in quarter hours
         lambda m, b, r: s.energy_view(m[1], m[2]), PUBLIC),
        ("GET", r"/api/energy/(\d{4}-\d{2}-\d{2})/(\d{4}-\d{2}-\d{2})",   # „Als Tabelle“: all plugs, for Excel
         lambda m, b, r: Download(*s.energy_table(m[1], m[2])), PUBLIC),
        ("GET", rf"/api/plugs/{i}/runs/(\d+)", lambda m, b, r: s.run_view(m[1], m[2]), PUBLIC),   # one wash, minute by minute
        ("POST", r"/api/setup/unlock", lambda m, b, r: r.unlock(b.get("pin")), PUBLIC),
        ("POST", r"/api/setup/lock", lambda m, b, r: r.lock(), PUBLIC),
        # „Protokoll speichern“ – residents send it to their helper when something goes wrong
        ("POST", r"/api/logs/prepare", lambda m, b, r: p.prepare(r.local_ip()), PUBLIC),
        ("GET", r"/api/logs/([0-9a-f]{16})", lambda m, b, r: p.download(m[1]), PUBLIC),
        # setup ("Einrichtung") – needs the PIN once one is set
        ("PUT", r"/api/setup/pin", lambda m, b, r: r.set_pin(b.get("pin")), SETUP),
        ("DELETE", r"/api/setup/pin", lambda m, b, r: r.remove_pin(), SETUP),
        ("PUT", r"/api/look", lambda m, b, r: s.set_look(b), SETUP),   # Aussehen: the colours of the page
        ("PUT", r"/api/start", lambda m, b, r: s.set_start_picture(b), SETUP),   # … and the start picture
        ("PUT", r"/api/costs", lambda m, b, r: s.set_costs(b), SETUP),   # Strom und Kosten
        ("POST", r"/api/rooms", lambda m, b, r: s.create_room(b), SETUP),
        ("PATCH", rf"/api/rooms/{i}", lambda m, b, r: s.update_room(m[1], b), SETUP),
        ("DELETE", rf"/api/rooms/{i}", lambda m, b, r: s.delete_room(m[1]), SETUP),
        ("POST", rf"/api/rooms/{i}/send-plan", lambda m, b, r: s.send_plan(m[1]), SETUP),
        ("POST", r"/api/heaters", lambda m, b, r: s.add_heater(b), SETUP),
        ("PATCH", rf"/api/heaters/{h}", lambda m, b, r: s.update_heater(m[1], b), SETUP),
        ("DELETE", rf"/api/heaters/{h}", lambda m, b, r: s.delete_heater(m[1]), SETUP),
        ("POST", rf"/api/heaters/{h}/inactive", lambda m, b, r: s.set_inactive(m[1], b), SETUP),   # „Inaktiv setzen“
        ("POST", rf"/api/heaters/{h}/clock", lambda m, b, r: s.sync_clocks(heater_id=m[1]), SETUP),
        ("POST", rf"/api/heaters/{h}/import-plans", lambda m, b, r: s.import_plans(m[1]), SETUP),
        ("GET", rf"/api/heaters/{h}/calibrate", lambda m, b, r: s.calibration_choices(m[1]), SETUP),   # by which room sensor
        ("POST", rf"/api/heaters/{h}/calibrate", lambda m, b, r: s.calibrate(m[1], b), SETUP),
        ("POST", rf"/api/heaters/{h}/regulation", lambda m, b, r: s.set_regulation(m[1], b), SETUP),   # thermostat
        ("POST", rf"/api/heaters/{h}/firmware", lambda m, b, r: s.update_firmware(m[1]), SETUP),       # thermostat
        ("POST", rf"/api/heaters/{h}/temp-source", lambda m, b, r: s.set_temp_source(m[1], b), SETUP),  # W600
        ("POST", rf"/api/heaters/{h}/valve-calibration", lambda m, b, r: s.calibrate_valve(m[1]), SETUP),   # W600
        ("POST", r"/api/clock-sync", lambda m, b, r: s.sync_clocks(), SETUP),
        ("POST", r"/api/discover", lambda m, b, r: s.discover(b.get("network")), SETUP),
        ("POST", r"/api/sensors/discover", lambda m, b, r: s.find_sensors(b.get("network")), SETUP),
        ("POST", r"/api/sensors", lambda m, b, r: s.add_sensor(b), SETUP),
        ("PATCH", rf"/api/sensors/{i}", lambda m, b, r: s.update_sensor(m[1], b), SETUP),
        ("DELETE", rf"/api/sensors/{i}", lambda m, b, r: s.delete_sensor(m[1]), SETUP),
        ("POST", rf"/api/sensors/{i}/refresh", lambda m, b, r: s.refresh_sensor(m[1]), SETUP),
        ("POST", rf"/api/sensors/{i}/fine", lambda m, b, r: s.fine_sensor(m[1]), SETUP),   # Zigbee: 0,2 °C
        ("POST", rf"/api/pills/{i}/mode", lambda m, b, r: s.set_pill_mode(m[1], b.get("mode")), SETUP),
        ("POST", rf"/api/pills/{i}/restart", lambda m, b, r: s.restart_pill(m[1]), SETUP),
        ("POST", r"/api/plugs/discover", lambda m, b, r: s.find_plugs(b.get("network")), SETUP),   # WLAN plugs
        ("POST", r"/api/plugs", lambda m, b, r: s.add_wifi_plug(b), SETUP),
        ("DELETE", rf"/api/plugs/{i}", lambda m, b, r: s.delete_wifi_plug(m[1]), SETUP),
        ("PUT", rf"/api/plugs/{i}/heater", lambda m, b, r: s.set_plug_heater(m[1], b), SETUP),   # „gehört zu“
        ("PUT", rf"/api/plugs/{i}/room", lambda m, b, r: s.set_plug_room(m[1], b), SETUP),   # a room, no heater
        ("PUT", rf"/api/plugs/{i}/name", lambda m, b, r: s.rename_plug(m[1], b), SETUP),
        ("PUT", rf"/api/plugs/{i}/appliance", lambda m, b, r: s.set_plug_appliance(m[1], b), SETUP),   # „Angeschlossen“
        ("POST", rf"/api/plugs/{i}/switch", lambda m, b, r: s.switch_plug(m[1], b), SETUP),   # on and off, to test
        ("PUT", rf"/api/lights/{lamp}/name", lambda m, b, r: s.rename_light(m[1], b), SETUP),   # Geräte › Licht
        ("PUT", rf"/api/lights/{lamp}/room", lambda m, b, r: s.set_light_room(m[1], b), SETUP),
        ("PUT", rf"/api/lights/{lamp}/color", lambda m, b, r: s.set_light_color(m[1], b), SETUP),   # „Beim Einschalten“
        ("PUT", rf"/api/lights/{lamp}/level", lambda m, b, r: s.set_light_level(m[1], b), SETUP),
        ("PUT", rf"/api/buttons/{x}/name", lambda m, b, r: s.rename_button(m[1], b), SETUP),   # Geräte › Schalter
        ("PUT", rf"/api/buttons/{x}/room", lambda m, b, r: s.set_button_room(m[1], b), SETUP),
        ("PUT", rf"/api/detectors/{x}/name", lambda m, b, r: s.rename_detector(m[1], b), SETUP),   # … › Bewegungsmelder
        ("PUT", rf"/api/detectors/{x}/room", lambda m, b, r: s.set_detector_room(m[1], b), SETUP),
        ("PUT", rf"/api/detectors/{x}/settings", lambda m, b, r: s.set_detector(m[1], b), SETUP),   # Empfindlichkeit, Licht
        ("PUT", rf"/api/contacts/{x}/name", lambda m, b, r: s.rename_contact(m[1], b), SETUP),   # … › Briefkasten
        ("PUT", rf"/api/rooms/{i}/motion", lambda m, b, r: s.set_motion(m[1], b), SETUP),   # „Licht bei Bewegung“
        ("POST", r"/api/cameras", lambda m, b, r: c.add(b), SETUP),   # „+ Gerät hinzufügen“ › Kamera
        ("PATCH", rf"/api/cameras/{i}", lambda m, b, r: c.change(m[1], b), SETUP),   # name, room
        ("PUT", rf"/api/cameras/{i}/address", lambda m, b, r: c.move(m[1], b), SETUP),
        ("DELETE", rf"/api/cameras/{i}", lambda m, b, r: c.remove(m[1]), SETUP),
        ("POST", rf"/api/sensors/{i}/calibration", lambda m, b, r: s.start_calibration(m[1], b), SETUP),
        ("POST", rf"/api/sensors/{i}/calibration/finish", lambda m, b, r: s.finish_calibration(m[1]), SETUP),
        ("POST", rf"/api/sensors/{i}/calibration/apply", lambda m, b, r: s.apply_calibration(m[1], b), SETUP),
        ("DELETE", rf"/api/sensors/{i}/calibration", lambda m, b, r: s.discard_calibration(m[1]), SETUP),
        ("POST", r"/api/plans", lambda m, b, r: s.create_plan(b), SETUP),
        ("POST", r"/api/plans/send", lambda m, b, r: s.send_all_plans(), SETUP),   # „Alle Heizpläne senden“
        ("PUT", rf"/api/plans/{i}", lambda m, b, r: s.update_plan(m[1], b), SETUP),
        ("DELETE", rf"/api/plans/{i}", lambda m, b, r: s.delete_plan(m[1]), SETUP),
        ("POST", r"/api/update/check", lambda m, b, r: u.check(), SETUP),
        ("POST", r"/api/update/start", lambda m, b, r: u.start(), SETUP),
        ("POST", r"/api/backup/make", lambda m, b, r: k.make(), SETUP),   # „Jetzt sichern“
        ("POST", r"/api/backup/sticks", lambda m, b, r: k.sticks(), SETUP),   # the USB sticks at the Pi …
        ("PUT", r"/api/backup/stick", lambda m, b, r: k.set_stick(b), SETUP),   # … and the one that gets the copies
        ("PUT", r"/api/backup/password", lambda m, b, r: k.set_password(b), SETUP),
        ("POST", r"/api/backup/prepare", lambda m, b, r: k.prepare(), SETUP),   # „Sicherung speichern“ …
        ("GET", r"/api/backup/([0-9a-f]{16})", lambda m, b, r: k.download(m[1]), SETUP),   # … and here is the file
        ("POST", UPLOAD, lambda m, b, r: r.take_file(y.take), SETUP),   # „Zurückspielen“: such a file,
        ("POST", r"/api/backup/open", lambda m, b, r: y.open(b), SETUP),   # … what is in it – or in one on the Pi –
        ("POST", r"/api/backup/restore", lambda m, b, r: y.put_back(b), SETUP),   # … and off we go
        ("POST", r"/api/backup/again", lambda m, b, r: y.again(), SETUP),   # the programs that are missing afterwards
        ("POST", r"/api/backup/leave", lambda m, b, r: y.leave(), SETUP),
        ("GET", r"/api/wifi", lambda m, b, r: w.view(r.local_ip()), SETUP),
        ("POST", r"/api/wifi/scan", lambda m, b, r: w.scan(b, r.local_ip()), SETUP),
        ("POST", r"/api/wifi/connect", lambda m, b, r: w.connect(b, r.local_ip()), SETUP),
        ("POST", r"/api/wifi/forget", lambda m, b, r: w.forget(b, r.local_ip()), SETUP),
        ("GET", r"/api/remote", lambda m, b, r: t.view(r.local_ip()), SETUP),   # holds the login link: setup only
        ("POST", r"/api/remote/refresh", lambda m, b, r: t.refresh(r.local_ip()), SETUP),
        ("POST", r"/api/remote/up", lambda m, b, r: t.up(r.local_ip()), SETUP),
        ("POST", r"/api/remote/down", lambda m, b, r: t.down(r.local_ip()), SETUP),
        ("POST", r"/api/remote/logout", lambda m, b, r: t.logout(r.local_ip()), SETUP),
        ("PUT", r"/api/remote/mode", lambda m, b, r: t.set_mode(b.get("mode"), r.local_ip()), SETUP),
        ("GET", r"/api/network", lambda m, b, r: netzbild.look(s, z, w), SETUP),   # „Netzwerk“: everything in one picture
        ("GET", r"/api/zigbee", lambda m, b, r: z.view(), SETUP),
        ("POST", r"/api/zigbee/refresh", lambda m, b, r: z.refresh(), SETUP),
        ("POST", r"/api/zigbee/install", lambda m, b, r: z.install(), SETUP),
        ("POST", r"/api/zigbee/remove", lambda m, b, r: z.remove(), SETUP),
        ("POST", r"/api/zigbee/firmware", lambda m, b, r: z.firmware(), SETUP),   # „Stick-Firmware aufspielen“
        ("POST", r"/api/zigbee/thread", lambda m, b, r: z.thread(b.get("port")), SETUP),   # „Als Thread-Stick einrichten“
        ("POST", r"/api/zigbee/router", lambda m, b, r: z.set_up_router(), SETUP),   # „Thread-Router einrichten“
        ("POST", r"/api/zigbee/router/service", lambda m, b, r: z.router_service(b.get("on")), SETUP),
        ("POST", r"/api/zigbee/router/remove", lambda m, b, r: z.remove_router(), SETUP),
        ("POST", r"/api/zigbee/setup", lambda m, b, r: z.setup(b.get("channel"), b.get("port")), SETUP),
        ("POST", r"/api/zigbee/service", lambda m, b, r: z.service(b.get("on")), SETUP),
        ("POST", r"/api/zigbee/search", lambda m, b, r: z.search(b.get("on"), b.get("via")), SETUP),
        ("POST", r"/api/zigbee/check", lambda m, b, r: z.check(), SETUP),   # „Funknetz prüfen“
        # „Zigbee neu starten“ – also at the start page, after a lamp did not answer: without PIN, every few minutes
        ("POST", r"/api/zigbee/restart", lambda m, b, r: z.restart(), PUBLIC),
        ("POST", r"/api/zigbee/devices/(0x[0-9a-f]{16})/remove",   # a thermostat leaves the app, a plug its heater
         lambda m, b, r: s.forget_thermostat(m[1], z.remove_device(m[1], b.get("force"))),
         SETUP),
        # Matter (its view is part of GET /api/zigbee): the program on the Pi, pairing by the device's code, removing
        ("POST", r"/api/matter/setup", lambda m, b, r: z.set_up_matter(), SETUP),
        ("POST", r"/api/matter/service", lambda m, b, r: z.matter_service(b.get("on")), SETUP),
        ("POST", r"/api/matter/remove", lambda m, b, r: z.remove_matter(), SETUP),
        ("POST", r"/api/matter/pair", lambda m, b, r: z.pair_matter(b.get("code")), SETUP),
        ("POST", r"/api/matter/devices/(\d{1,18})/remove",
         lambda m, b, r: s.forget_matter(*z.remove_matter_device(m[1])), SETUP),
        ("POST", r"/api/camera/setup", lambda m, b, r: z.set_up_camera(), SETUP),   # the camera program on the Pi
        ("POST", r"/api/camera/service", lambda m, b, r: z.camera_service(b.get("on")), SETUP),
        ("POST", r"/api/camera/remove", lambda m, b, r: z.remove_camera(), SETUP),
        ("PUT", r"/api/logs/settings", lambda m, b, r: p.change(b), SETUP),
        ("POST", r"/api/phones/invite", lambda m, b, r: f.invite(r.home()), SETUP),   # „Handy anmelden“: the QR code
        ("POST", r"/api/phones/join", lambda m, b, r: f.join(b), PUBLIC),   # … and the phone signs up: its code allows it
        ("PATCH", rf"/api/phones/{i}", lambda m, b, r: f.change(m[1], b), SETUP),
        ("DELETE", rf"/api/phones/{i}", lambda m, b, r: f.remove(m[1]), SETUP),
        ("POST", rf"/api/phones/{i}/test", lambda m, b, r: f.test(m[1]), SETUP),   # „Probemeldung“
        # Fernhilfe under „Haustechnik“, without PIN: allowing works only in the home network, ending everywhere
        ("POST", r"/api/remote/help", lambda m, b, r: t.help(r.local_ip()), PUBLIC),
        ("POST", r"/api/remote/help/end", lambda m, b, r: t.end(r.local_ip()), PUBLIC),
    ]


def make_handler(service: Service, password: str | None = None, access: SetupAccess | None = None,
                 updater: Updater | None = None, wifi: Wifi | None = None, remote: Remote | None = None,
                 zigbee: Zigbee | None = None, support: Support | None = None, backups: Backups | None = None,
                 restore: Restore | None = None, phones: Phones | None = None):
    updater = updater or Updater(None)   # without it: no update button (e.g. on the Mac or in Docker)
    wifi = wifi or Wifi(None)            # without it: no WLAN setup
    remote = remote or Remote(None)      # without it: no remote maintenance
    zigbee = zigbee or Zigbee(None)      # without it: no Zigbee programs
    support = support or Support(service, updater, wifi, remote, zigbee, password=bool(password))   # without system logs
    backups = backups or Backups(service)   # without them: a page that says why
    restore = restore or Restore(backups, zigbee, updater)
    phones = phones or Phones(service)
    if service.cameras is None:          # without them: no cameras
        service.attach_cameras(Cameras(service.store, remote=remote))
    routes = _routes(service, updater, wifi, remote, zigbee, support, service.cameras, backups, restore, phones)
    access = access or SetupAccess(service.store)
    expected_auth = ("Basic " + base64.b64encode(f"heizung:{password}".encode()).decode()) if password else None

    class Handler(BaseHTTPRequestHandler):
        server_version = f"{APP_NAME}/{__version__}"

        def log_message(self, fmt, *args):  # every request is logged by _dispatch, with its result
            pass

        def log_error(self, fmt, *args):  # a request that could not be read (or timed out)
            log.warning("Anfrage von %s nicht lesbar: %s", self.client_ip(), fmt % args)

        def client_ip(self) -> str:
            try:
                return str(self.client_address[0]).removeprefix("::ffff:")
            except (AttributeError, IndexError, TypeError):
                return "?"

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self._status = status
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            for cookie in getattr(self, "_set_cookies", []):
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _stream(self, live: Live) -> None:
            """A live picture, sent on as it comes – without a length: it is over when the connection is."""
            self._status = 200
            try:
                self.connection.settimeout(VIEWER_PATIENCE)
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)   # every picture at once
                self.send_response(200)
                for name, value in (("Content-Type", live.ctype), ("Cache-Control", "no-store"),
                                    ("X-Content-Type-Options", "nosniff")):
                    self.send_header(name, value)
                self.end_headers()
                for piece in live:
                    self.wfile.write(piece)
            except OSError:   # the viewer has left
                pass
            finally:
                live.close()

        def _send_file(self, file: SavedFile) -> None:
            """A file to save, in pieces – with its length: so a browser notices when the end is missing."""
            self._status = 200
            with file.source as source:
                try:
                    self.connection.settimeout(SAVE_PATIENCE)
                    self.send_response(200)
                    for name, value in (("Content-Type", "application/octet-stream"),
                                        ("Content-Length", str(os.fstat(source.fileno()).st_size)),
                                        ("Content-Disposition", f'attachment; filename="{file.name}"'),
                                        ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
                        self.send_header(name, value)
                    self.end_headers()
                    shutil.copyfileobj(source, self.wfile, 1 << 16)
                except OSError:   # the browser gave up
                    return
            file.done()

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _authorized(self) -> bool:
            if not expected_auth:
                return True
            return hmac.compare_digest(self.headers.get("Authorization", ""), expected_auth)

        # ---------------------------------------------------------- setup session (cookie)
        def _token(self) -> str | None:
            try:
                jar = SimpleCookie(self.headers.get("Cookie") or "")
            except CookieError:
                return None
            return jar[COOKIE].value if COOKIE in jar else None

        def _cookie(self, token: str | None) -> None:
            value = f"{COOKIE}={token}" if token else f"{COOKIE}=; Max-Age=0"
            self._set_cookies.append(f"{value}; Path=/; HttpOnly; SameSite=Strict")

        def state(self) -> dict:
            result = service.state()
            result["setup"] = {"pin": access.pin_set, "unlocked": access.allowed(self._token(), touch=False)}
            result["app"] = {"name": APP_NAME, "version": __version__, "license": LICENSE, "copyright": COPYRIGHT,
                             "repo": REPO_URL, "commit": updater.installed["commit"],
                             "installed": updater.installed["installed"], "updates": updater.supported,
                             "wifi": wifi.supported, "remote": remote.supported, "zigbee": zigbee.supported,
                             "matter": zigbee.supported and zigbee.matter.folder is not None,
                             "camera": service.cameras.supported,
                             "device": remote.device}
            result["update"] = updater.status()   # also shown to residents: "the app restarts in a moment"
            result["remote"] = remote.summary(self.local_ip())   # residents see when remote maintenance is on
            result["logs"] = support.view()   # the helper's e-mail address for „Protokoll speichern“
            result["backup"], result["restore"] = backups.view(), restore.view()
            result["phones"] = phones.view()
            return result

        def local_ip(self) -> str | None:
            """The Pi's own address this browser talks to – on the cable or in the WLAN."""
            try:
                return str(self.connection.getsockname()[0]).removeprefix("::ffff:")
            except (OSError, AttributeError, IndexError):
                return None

        def home(self) -> str:
            """Where a phone comes back to: the address this browser has just used, if it is one of the home network."""
            return home_address(self.headers.get("Host"))

        def unlock(self, pin) -> dict:
            self._cookie(access.unlock(pin))
            return {}

        def lock(self) -> dict:
            access.lock(self._token())
            self._cookie(None)
            return {}

        def set_pin(self, pin) -> dict:
            self._cookie(access.set_pin(pin, self._token()))
            return {"message": "PIN gespeichert."}

        def remove_pin(self) -> dict:
            access.remove_pin()
            self._cookie(None)
            return {"message": "PIN entfernt – die Einrichtung ist jetzt ohne PIN zugänglich."}

        # ---------------------------------------------------------- dispatch
        def _dispatch(self, method: str) -> None:
            started, self._status = time.monotonic(), None
            try:
                self._handle(method)
            finally:
                self._log(method, time.monotonic() - started)

        def _log(self, method: str, seconds: float) -> None:
            """One entry per request: changes and failures always, the polling of the page only in the detailed log."""
            status = self._status
            path = urlparse(self.path).path[:200]
            level = logging.DEBUG if method == "GET" and PREVIEW.fullmatch(path) else \
                logging.WARNING if status is None or status >= 500 else \
                logging.DEBUG if (method in ("GET", "HEAD") or QUIET.fullmatch(path)) and status < 400 else logging.INFO
            if log.isEnabledFor(level):
                log.log(level, "%s %s → %s (%d ms, von %s)", method, path, status or "abgebrochen",
                        round(seconds * 1000), self.client_ip())

        def _handle(self, method: str) -> None:
            self._set_cookies = []
            if not self._authorized():
                self._send(401, b"Anmeldung erforderlich", "text/plain; charset=utf-8",
                           {"WWW-Authenticate": f'Basic realm="{APP_NAME}", charset="UTF-8"'})
                return
            path = urlparse(self.path).path
            if not path.startswith("/api/"):
                if method in ("GET", "HEAD"):
                    if path.startswith("/handy/"):
                        self._phone(path[len("/handy/"):])
                    else:
                        self._static(path)
                else:
                    self._json(405, {"error": "nicht erlaubt"})
                return
            for verb, pattern, fn, public in routes:
                match = re.fullmatch(pattern, path)
                if verb != method or not match:
                    continue
                if not public and not access.allowed(self._token()):
                    if path == UPLOAD:
                        self._drain(_Counted(self.rfile), self._length())
                    self._json(403, {"error": "Für die Einrichtung bitte zuerst die PIN eingeben.", "pin_required": True})
                    return
                try:
                    body = {} if path == UPLOAD else self._read_body()
                    result = fn(match, body, self)
                    if isinstance(result, Live):   # a camera
                        self._stream(result)
                    elif isinstance(result, SavedFile):   # „Sicherung speichern“
                        self._send_file(result)
                    elif isinstance(result, Download):   # a file to save, e.g. „Protokoll speichern“
                        self._send(200, result.data, result.ctype,
                                   {"Content-Disposition": f'attachment; filename="{result.name}"'})
                    else:
                        self._json(200, result if result is not None else {})
                except ActionError as exc:
                    self._json(exc.status, {"error": str(exc), **({"fix": exc.fix} if exc.fix else {})})
                except ValueError as exc:
                    self._json(400, {"error": f"ungültige Anfrage: {exc}"})
                except Exception as exc:  # report, but keep the server alive
                    log.exception("Fehler bei %s %s", method, path)
                    full = isinstance(exc, OSError) and exc.errno == errno.ENOSPC
                    self._json(500, {"error": "Auf der Speicherkarte ist kein Platz mehr – gespeichert ist das nicht." if full
                                     else f"interner Fehler: {exc}"})
                return
            self._json(404, {"error": "unbekannte Adresse"})

        def _length(self) -> int:
            return int(self.headers.get("Content-Length") or 0)

        def _read_body(self) -> dict:
            length = self._length()
            if length > MAX_BODY:
                raise ValueError("Anfrage zu groß")
            if not length:
                return {}
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("JSON-Objekt erwartet")
            return body

        def take_file(self, take) -> dict:
            """„Sicherung aus einer Datei“: the body as it comes in. take(Upload) may refuse it in the middle."""
            source, size = _Counted(self.rfile), self._length()
            self.connection.settimeout(SAVE_PATIENCE)
            try:
                return take(Upload(source, size, self.headers.get("Content-Type") or ""))
            finally:
                self._drain(source, size)

        def _drain(self, source: _Counted, size: int) -> None:
            """What is left of a body nobody wants. Only then a browser reads our answer – else it says „connection lost“."""
            with suppress(OSError):
                self.connection.settimeout(SAVE_PATIENCE)
                while source.taken < min(size, DRAIN) and source.read(min(size - source.taken, 1 << 16)):
                    pass

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("", "/") else path.lstrip("/")
            file = (WEB_DIR / name).resolve()
            if WEB_DIR not in file.parents or not file.is_file():
                self._send(404, b"nicht gefunden", "text/plain; charset=utf-8")
                return
            ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            data = file.read_bytes()
            if name == "index.html":   # as the household wants it from the first moment: its look, with or without start picture
                start = service.start_picture()
                data = data.replace(b'data-look="klar"', f'data-look="{service.look()}"'.encode(), 1)
                data = data.replace(b'data-start="tuerkis"', f'data-start="{start["color"] if start["on"] else ""}"'.encode(), 1)
            self._send(200, data, ctype)

        def _phone(self, code: str) -> None:
            """/handy/<code>, from „Handy anmelden“: on to the page on holitherm.de. /handy/fertig: with its sign-up it comes back
            – and a phone whose code no longer holds hears it there."""
            way = phones.way(code, self.home())
            if way:
                self._send(302, b"", "text/plain; charset=utf-8", {"Location": way, "Referrer-Policy": "no-referrer"})
            else:
                self._static("/handy.html")

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return Handler


class _Counted:
    """A request's body that knows how much of it was read."""

    def __init__(self, source):
        self.source, self.taken = source, 0

    def read(self, size: int) -> bytes:
        piece = self.source.read(size)
        self.taken += len(piece)
        return piece


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind() calls socket.getfqdn(), a reverse DNS lookup that can block
        # for half a minute on some networks. The name is not needed, so skip it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_server(service: Service, host: str, port: int, password: str | None = None,
                updater: Updater | None = None, wifi: Wifi | None = None,
                remote: Remote | None = None, zigbee: Zigbee | None = None,
                support: Support | None = None, backups: Backups | None = None,
                restore: Restore | None = None, phones: Phones | None = None) -> ThreadingHTTPServer:
    return _Server((host, port), make_handler(service, password, SetupAccess(service.store), updater, wifi, remote, zigbee,
                                              support, backups, restore, phones))
