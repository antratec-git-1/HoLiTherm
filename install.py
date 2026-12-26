#!/usr/bin/env python3
"""HoLiTherm auf einem Raspberry Pi einrichten oder aktualisieren – ein Befehl per SSH:

    curl -fsSL https://raw.githubusercontent.com/antratec-git-1/HoLiTherm/main/install.py | sudo python3 -

Updates danach in der App: Einrichtung › System › Update › „Nach Updates suchen“ – oder derselbe Befehl
noch einmal. WLAN einrichten: Einrichtung › WLAN (der Pi kann also mit Netzwerkkabel ausgeliefert werden).
Fernwartung: Einrichtung › Fernwartung – Tailscale wird erst installiert, wenn man dort darum bittet.
Zigbee-Thermostate: Einrichtung › Zigbee – auch deren Zusatzprogramme erst, wenn man dort darum bittet.
Matter-Geräte: Einrichtung › Verbindungen › Matter – das Matter-Programm ebenso.
Kameras: Einrichtung › Verbindungen › Kameras – das Kamera-Programm ebenso.
Heizungen, Tokens, Räume, Pläne und PIN liegen getrennt vom Programm in /var/lib/holitherm und
bleiben bei Updates erhalten.

Dieses Skript ist der einzige Teil von HoLiTherm, der als root läuft – auch für den Update-Knopf
(--from-app), die WLAN-Einrichtung (--wifi), die Fernwartung (--remote), die Zigbee-Programme, das Matter-Programm, das
Kamera-Programm, die Firmware des Zigbee- und des Thread-Sticks (--zigbee), die Systemprotokolle für „Protokoll
speichern“ (--logs), die Sicherung (--backup) und das Zurückspielen (--restore).
Die App selbst hat keine Rechte am System.

Optionen hinter „python3 -“ anhängen, z. B. „… | sudo python3 - --port 8080“:
    --port N           Port der App (Standard 80: http://<name>.local ohne Portangabe)
    --ref NAME         Version (Git-Tag) oder Branch statt „main“
    --import ORDNER    heizungen.conf und data.json aus diesem Ordner übernehmen (z. B. vom Mac kopiert)
    --source ORDNER    aus einem lokalen Ordner statt von GitHub installieren
    --reset-pin        PIN der Einrichtung löschen (falls vergessen)
    --reset-backup-password   Passwort der Sicherung löschen (falls vergessen)
    --uninstall        Dienst und Programm entfernen; mit --purge auch alle Daten

Braucht nur Python 3.11+ und systemd – beides bringt Raspberry Pi OS mit.
"""
from __future__ import annotations

import argparse
import binascii
import contextlib
import errno
import fcntl
import fnmatch
import gzip
import hashlib
import hmac
import http.client
import io
import json
import os
import platform
import re
import secrets
import select
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import termios
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

REPO = "antratec-git-1/HoLiTherm"
NAME = "holitherm"
APP_DIR = f"/opt/{NAME}"
DATA_DIR = f"/var/lib/{NAME}"
# Until 0.4.28 the app was called FlowThermPi, and on the Pi everything was „flowthermpi“: folders, services, users,
# files, the Pi's name. move_old_installation() moves such an installation over to NAME.
OLD_NAME = "flowthermpi"
UNIT = f"/etc/systemd/system/{NAME}.service"
UPDATE_UNIT = f"/etc/systemd/system/{NAME}-update.service"   # runs this script when the app asks for an update
UPDATE_PATH = f"/etc/systemd/system/{NAME}-update.path"      # watches for the app's request
UPDATE_REQUEST = "update-request.json"   # in DATA_DIR: placed by the app (button „Jetzt aktualisieren“)
UPDATE_STATUS = "update-status.json"     # in DATA_DIR: progress and result, for the app
WIFI_UNIT = f"/etc/systemd/system/{NAME}-wifi.service"       # runs this script for the WLAN setup in the app
WIFI_PATH = f"/etc/systemd/system/{NAME}-wifi.path"          # watches for the app's WLAN request
WIFI_REQUEST = "wifi-request.json"       # in DATA_DIR: placed by the app (Einrichtung › WLAN), may hold a password
WIFI_STATUS = "wifi-status.json"         # in DATA_DIR: result and network state, for the app – never a password
WIFI_ACTIONS = ("scan", "connect", "forget")
WIFI_COUNTRIES = ("DE", "AT", "CH", "LU", "LI", "NL", "BE", "FR", "IT", "DK", "PL", "CZ", "ES", "GB", "US")
WIFI_PROFILE = "HoLiTherm WLAN"          # name of the NetworkManager connections made here
OLD_WIFI_PROFILE = "FlowThermPi WLAN"    # their name until 0.4.28 – renamed by move_old_installation()
WIFI_ONLY_LINK = ("Der Pi hängt gerade nur über „{ssid}“ am Netz. Vergisst er dieses WLAN, ist er nicht mehr "
                  "erreichbar – auch nicht aus der Ferne. Bitte zuerst das Netzwerkkabel am Pi einstecken.")
REMOTE_UNIT = f"/etc/systemd/system/{NAME}-remote.service"   # runs this script for the remote maintenance in the app
REMOTE_PATH = f"/etc/systemd/system/{NAME}-remote.path"      # watches for the app's requests about it
REMOTE_REQUEST = "remote-request.json"   # in DATA_DIR: placed by the app (Einrichtung › Fernwartung) – just an action
REMOTE_STATUS = "remote-status.json"     # in DATA_DIR: Tailscale's state for the app, the login link while one is open
REMOTE_SETTINGS = "remote-settings.json" # in DATA_DIR: the app's own – who may look in over the Fernhilfe
REMOTE_ACTIONS = ("status", "up", "on", "down", "logout")   # „on“: Fernhilfe from the residents' view
REMOTE_TAG = f"tag:{NAME}"               # asked for at login: the tailnet's rules then say what reaches the Pi
TAILSCALE_PACKAGES = "https://pkgs.tailscale.com/stable"   # Tailscale's own package archive, signed by Tailscale
TAILSCALE_KEYRING = "/usr/share/keyrings/tailscale-archive-keyring.gpg"
TAILSCALE_SOURCE = "/etc/apt/sources.list.d/tailscale.list"
TAILSCALE_LOGIN_WAIT = 8                 # seconds „tailscale up“ waits; the login link comes within a second or two
ZIGBEE_UNIT = f"/etc/systemd/system/{NAME}-zigbee.service"   # runs this script for Einrichtung › Zigbee
ZIGBEE_PATH = f"/etc/systemd/system/{NAME}-zigbee.path"      # watches for the app's requests about it
ZIGBEE_REQUEST = "zigbee-request.json"   # in DATA_DIR: placed by the app (Einrichtung › Zigbee) – an action, for
                                         # „setup“ also the radio channel and the stick
ZIGBEE_STATUS = "zigbee-status.json"     # in DATA_DIR: progress, result and what is installed, for the app
ZIGBEE_ACTIONS = ("status", "install", "remove", "setup", "start", "stop", "restart", "firmware", "thread", "router",
                  "router-start", "router-stop", "router-remove", "matter", "matter-start", "matter-stop", "matter-remove",
                  "camera", "camera-start", "camera-stop", "camera-remove")
ZIGBEE_DIR = f"/opt/{NAME}-zigbee"       # Node.js, pnpm and Zigbee2MQTT – belongs to root
ZIGBEE_DATA = f"/var/lib/{NAME}-zigbee"  # Zigbee2MQTT's own data (network key, paired devices) – kept on removal
ZIGBEE_USER = f"{NAME}-zigbee"           # builds and runs Zigbee2MQTT, may use the USB stick (group dialout)
ZIGBEE_SERVICE = f"{NAME}-zigbee2mqtt"   # Zigbee2MQTT itself – set up with „Zigbee einrichten“, once the stick is there
ZIGBEE_SERVICE_UNIT = f"/etc/systemd/system/{ZIGBEE_SERVICE}.service"
ZIGBEE_CONFIG = "configuration.yaml"     # in ZIGBEE_DATA: Zigbee2MQTT's settings – it adds the network key itself
ZIGBEE_NETWORK = ("database.db", "database.db.backup", "coordinator_backup.json", "state.json")   # in ZIGBEE_DATA
ZIGBEE_CHANNELS = range(11, 27)          # Zigbee's radio channels on 2.4 GHz; the app offers 15, 20 and 25
ZIGBEE_ENV = f"/etc/{NAME}/zigbee2mqtt.env"   # Zigbee2MQTT's login at Mosquitto – only root reads it, systemd hands it over
ZIGBEE_LOGIN = "zigbee-mqtt.json"        # in DATA_DIR: the app's login at Mosquitto
ZIGBEE_INFO = "installed.json"           # in ZIGBEE_DIR: what is installed there
ZIGBEE_FREE_MB = 1500                    # free space on the SD card needed before an installation starts
ZIGBEE_STEPS = ("check", "mosquitto", "node", "pnpm", "zigbee2mqtt", "dependencies", "build", "finish")
THREAD_DIR = f"/var/lib/{NAME}-thread"   # root's own: which stick is the Thread stick (for Matter), and its firmware
THREAD_STICK = "stick.json"              # in THREAD_DIR
THREAD_STEPS = ("firmware-load", "firmware-enter", "firmware-write", "firmware-check")   # „Als Thread-Stick einrichten“
ROUTER_SERVICE = f"{NAME}-thread-router"   # the Thread router on that stick – set up with „Thread-Router einrichten“
ROUTER_SERVICE_UNIT = f"/etc/systemd/system/{ROUTER_SERVICE}.service"
ROUTER_DIR = f"/opt/{NAME}-thread"       # its program – belongs to root
ROUTER_DATA = f"/var/lib/{NAME}-thread-router"   # its own data (the Thread network with its key) – kept on removal
ROUTER_USER = f"{NAME}-thread"           # runs it, may use the USB stick (group dialout)
ROUTER_RUN = f"/run/{NAME}-thread"       # while it runs: its sockets – only it, the app and root reach them
ROUTER_NETWORK = "network.json"          # in THREAD_DIR: the Thread network once more, with its key – only root reads it
ROUTER_BEFORE = "forwarding.json"        # in THREAD_DIR: whether the Pi passed on IPv6 before the router came
ROUTER_STEPS = ("router-check", "router-program", "router-start", "router-channel", "router-network", "router-wait")
ROUTER_CHANNELS = (15, 20, 25)           # between and beside the WLAN channels 1, 6 and 11 – as for Zigbee
ROUTER_UP = ("leader", "router", "child")   # what the router is while its radio network stands
MATTER_SERVICE = f"{NAME}-matter"        # the Matter program (matter-server) – set up with „Matter-Programm einrichten“
MATTER_SERVICE_UNIT = f"/etc/systemd/system/{MATTER_SERVICE}.service"
MATTER_DIR = f"/opt/{NAME}-matter"       # Node.js and the program – belongs to root
MATTER_DATA = f"/var/lib/{NAME}-matter"  # its own data (the Matter network's keys, the paired devices) – kept on removal
MATTER_USER = f"{NAME}-matter"           # runs it
MATTER_RUN = f"/run/{NAME}-matter"       # while it runs: its socket – only it, the app and root reach it
MATTER_BIN = "node_modules/matter-server/dist/esm/bin.js"   # the program in its folder
MATTER_SYSCTL = f"/etc/sysctl.d/60-{NAME}-matter.conf"   # the Pi takes the way to another Thread router's devices
MATTER_FREE_MB = 700                     # Node.js (205 MB), the program (211 MB) and what is only there while it is loaded
MATTER_STEPS = ("matter-check", "matter-bluetooth", "matter-node", "matter-program", "matter-start")
CAMERA_SERVICE = f"{NAME}-kamera"        # the camera program (go2rtc) – set up with „Kamera-Programm einrichten“
CAMERA_SERVICE_UNIT = f"/etc/systemd/system/{CAMERA_SERVICE}.service"
CAMERA_DIR = f"/opt/{NAME}-kamera"       # the program and its settings – belongs to root
CAMERA_USER = f"{NAME}-kamera"           # runs it and may write nothing but its socket
CAMERA_RUN = f"/run/{NAME}-kamera"       # while it runs: its socket – only it, the app and root reach it
CAMERA_CONFIG = "go2rtc.yaml"            # in CAMERA_DIR: its settings – no camera and no password in it
CAMERA_FREE_MB = 50                      # the program is one file (18 MB), a newer one stands beside it for a moment
CAMERA_STEPS = ("camera-check", "camera-program", "camera-start")
MOSQUITTO_CONF = f"/etc/mosquitto/conf.d/{NAME}.conf"
MOSQUITTO_PASSWD = f"/etc/mosquitto/{NAME}.passwd"
MQTT_PORT = 1883
MQTT_USERS = {"app": NAME, "zigbee2mqtt": "zigbee2mqtt"}   # one login each, made anew at every installation
LOGS_UNIT = f"/etc/systemd/system/{NAME}-logs.service"   # collects the Pi's system logs for „Protokoll speichern“
LOGS_PATH = f"/etc/systemd/system/{NAME}-logs.path"      # watches for the app's request
LOGS_REQUEST = "logs-request.json"       # in DATA_DIR: placed by the app – just "collect"
LOGS_STATUS = "logs-status.json"         # in DATA_DIR: done or failed, for the app
LOGS_FILE = "system-log.txt"             # in DATA_DIR: what was collected, without secrets – the app reads and removes it
LOGS_DAYS = 7                            # the journal of the last week …
LOGS_MAX = 6 << 20                       # … in at most this many bytes
BACKUP_UNIT = f"/etc/systemd/system/{NAME}-sicherung.service"   # runs this script for a backup
BACKUP_PATH = f"/etc/systemd/system/{NAME}-sicherung.path"      # watches for the app's request
BACKUP_REQUEST = "backup-request.json"   # in DATA_DIR: placed by the app – an action, for „password“ also the key made of it
BACKUP_STATUS = "backup-status.json"     # in DATA_DIR: the result and the list of the backups, for the app – never a key
BACKUP_OUT = "backup-file"               # in DATA_DIR: the locked file for „Sicherung speichern“ – the app sends and removes it
BACKUP_ACTIONS = ("status", "make", "save", "password", "open", "sticks", "stick", "copy")
BACKUP_DIR = f"/var/lib/{NAME}-sicherung"   # the backups – only root reads them: they hold every key and every login
BACKUP_KEY = "schluessel.json"           # in BACKUP_DIR: the key made of the password for files that leave the Pi
BACKUP_NAME = re.compile(r"(\d{4,9})-(\d{8}-\d{6})-(auto|hand|update|restore)\.tar\.gz")   # running number, local time, why
BACKUP_ABOUT = "sicherung.json"          # the first file in it: when, of which Pi, and what was set up there
BACKUP_MAGIC = "HoLiTherm-Sicherung 1"   # the first line of a locked file
BACKUP_DAYS, BACKUP_WEEKS = 7, 4         # how many of the nights stay (drop_backups) …
BACKUP_OTHERS = {"hand": 3, "update": 3, "restore": 2}   # … and of those made by hand, before an update and before a restore
BACKUP_FREE_MB = 200                     # what must stay free on the memory card
BACKUP_TRIES = 5                         # reading a file again that is being written right now
BACKUP_PIECE = 1 << 18                   # bytes locked at a time
BACKUP_LARGEST, BACKUP_WHOLE = 256 << 20, 4 << 30   # bytes one file in it, and all of them together, may have
BACKUP_OPENED = "geoeffnet"              # in BACKUP_DIR: the one someone is about to put back (.tar.gz), and whose order (.json)
BACKUP_OPEN_FOR = 3600                   # seconds it stays there
BACKUP_NEWER = ("Diese Sicherung kommt von einer neueren Version von HoLiTherm. Bitte zuerst das Update machen: Einrichtung › "
                "System › Update.")
RESTORE_UNIT = f"/etc/systemd/system/{NAME}-einspielen.service"   # runs this script to put it back
RESTORE_PATH = f"/etc/systemd/system/{NAME}-einspielen.path"      # watches for the app's request – and for RESTORE_MARK
RESTORE_REQUEST = "restore-request.json"   # in DATA_DIR: placed by the app – which opened backup it means, nothing else
RESTORE_STATUS = "restore-status.json"   # in DATA_DIR: how it went, and which programs are still missing, for the app
RESTORE_FILE = "restore-file"            # in DATA_DIR: a locked file from a phone or PC – the app puts it there and takes it away
RESTORE_MARK = "einspielen.json"         # in BACKUP_DIR: is being put back just now – found after a power cut, it goes on
RESTORE_STAGE = "einspielen"             # in BACKUP_DIR: the files that are about to take the place of the present ones
RESTORE_NOTE = "restored.json"           # in DATA_DIR: what was put back, and which programs belong to it – the app sees to them
RESTORE_TRIES = 3                        # so often it begins anew after a power cut; then the state from before comes back
BACKUP_PLACES = {"app": DATA_DIR, "zigbee": ZIGBEE_DATA, "thread": THREAD_DIR, "matter": MATTER_DATA, "system": "/etc/default"}
BACKUP_PARTS = {   # which files of these folders – what a program makes anew by itself stays out
    "app": re.compile(r"heizungen\.conf|remote-settings\.json|data/(data|kameras|thread-router|zigbee-funknetz)\.json|"
                      r"data/(history|energy|geraete)/[\w-]+\.(csv|tsv|json)"),
    "zigbee": re.compile(r"(configuration|devices|groups)\.yaml|database\.db|(coordinator_backup|state)\.json"),
    "thread": re.compile(r"(stick|network)\.json"),
    "matter": re.compile(r"((?!\.)[^/\0]+/)*(?!\.)[^/\0]+(?<!\.lock)(?<!\.pid)(?<!\.tmp)"),
    "system": re.compile(NAME)}          # the own settings, e.g. the app's password
BACKUP_RECORDS = re.compile(r"(data/(?:history|energy|geraete))/")   # in „app“: the recordings, which only ever grow
USB_NOTE = "usb-stick.json"              # in BACKUP_DIR: the USB stick that gets a copy of every backup, and how that went
USB_AT = "usb-stick"                     # in BACKUP_DIR: where a stick is mounted, for a moment and for this service only
USB_FOLDER = "HoLiTherm"                 # on the stick: the folder with the copies
USB_KINDS = {"vfat": "umask=077,utf8", "exfat": "umask=077", "ext4": None}   # its file system may be …, with these mount options
USB_ID = re.compile(r"[0-9A-Za-z-]{4,40}")   # the number of a file system – by it a stick is known again
USB_FILE = re.compile(r"(?:HoLiTherm/)?(?!\.)[^/\x00-\x1f\x7f\ud800-\udfff]{1,180}\.holitherm")   # \ud800…: bytes, not text
USB_BROKEN = "Der USB-Stick lässt sich nicht lesen oder beschreiben. Prüf ihn an einem PC, oder nimm einen anderen."
USB_FREE_MB = 5                          # what stays free on the stick
USB_LISTED = 40                          # the newest copies on the sticks that the app gets to know
# whose journal goes in, with at most this many of its newest lines
LOGS_UNITS = ((NAME, 3000), (f"{NAME}-update", 600), (f"{NAME}-wifi", 400), (f"{NAME}-remote", 400),
              (f"{NAME}-zigbee", 800), (f"{NAME}-logs", 100), (f"{NAME}-sicherung", 200), (f"{NAME}-einspielen", 200),
              (ZIGBEE_SERVICE, 1500), (ROUTER_SERVICE, 1500), (MATTER_SERVICE, 1500), (CAMERA_SERVICE, 500), ("bluetooth", 200),
              ("mosquitto", 300), ("NetworkManager", 1000), ("wpa_supplicant", 300), ("tailscaled", 800),
              ("systemd-timesyncd", 100), (f"{NAME}-umzug", 200), (f"{OLD_NAME}-update", 400))   # the move from FlowThermPi: where it ran
LOGS_KERNEL = 1500
# An installation from before 0.4.29 (move_old_installation): what moves where, the old services, and the transient
# service that finishes the move once the update – which still runs in the old update service – is over
OLD_MOVES = ((f"/opt/{OLD_NAME}", APP_DIR), (f"/var/lib/{OLD_NAME}", DATA_DIR),
             (f"/opt/{OLD_NAME}-zigbee", ZIGBEE_DIR), (f"/var/lib/{OLD_NAME}-zigbee", ZIGBEE_DATA),
             (f"/etc/{OLD_NAME}", f"/etc/{NAME}"), (f"/etc/default/{OLD_NAME}", f"/etc/default/{NAME}"))
OLD_UNITS = tuple(f"{OLD_NAME}{end}" for end in (
    ".service", "-update.path", "-update.service", "-wifi.path", "-wifi.service", "-remote.path", "-remote.service",
    "-zigbee.path", "-zigbee.service", "-logs.path", "-logs.service", "-zigbee2mqtt.service"))
OLD_UPDATE = f"{OLD_NAME}-update.service"
MOVE_UNIT = f"{NAME}-umzug"
HIDDEN = "•••"
# What a secret looks like – the same list as in heizapp/logs.py (this script cannot import the app), plus the lines of
# NetworkManager, wpa_supplicant and nmcli that hold a WLAN password
SECRET_KEYS = r"token|pop|pskc?|password|passwort|passwd|secret|auth_?key|auth_?url|login_?url|pin|network_?key"
SECRET_PATTERNS = (
    # Zigbee's network key as a list of numbers – before key=value below, which would hide only its first number
    (re.compile(r"(?i)((?<![A-Za-z0-9])network_?key[\"']?\s*[:=]\s*)\[[^\]\n]{0,400}\]"), rf"\1[{HIDDEN}]"),
    (re.compile(rf"(?i)(?<![A-Za-z0-9])({SECRET_KEYS})=[^\s&\"',;]+"), rf"\1={HIDDEN}"),
    (re.compile(rf"""(?i)(["'])((?:[A-Za-z0-9]+_)*(?:{SECRET_KEYS}))\1(\s*:\s*)(["'])(?:\\.|(?!\4).)*\4"""),
     rf"\1\2\1\3\4{HIDDEN}\4"),
    (re.compile(r"(?i)\b(Basic|Bearer)\s+[A-Za-z0-9+/=._~-]{8,}"), rf"\1 {HIDDEN}"),
    # name and password in an address – a camera's (rtsp://…)
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,20}://)[^\s/\"'<>]+@"), rf"\1{HIDDEN}@"),
    (re.compile(r"(https://[A-Za-z0-9.-]+(?::\d{1,5})?/a/)[A-Za-z0-9]+"), rf"\1{HIDDEN}"),   # Tailscale's login link
    (re.compile(r"\btskey-[A-Za-z0-9_-]+"), f"tskey-{HIDDEN}"),
    (re.compile(r"\bMT:[A-Z0-9.-]{12,}"), f"MT:{HIDDEN}"),   # the QR code of a Matter device
    (re.compile(r"data:image/png;base64,[A-Za-z0-9+/=]{16,}"), f"data:image/png;base64,{HIDDEN}"),
    (re.compile(r"(?im)\b((?:802-11-wireless-security\.|802-1x\.)?(?:psk|password|wep-key[0-3]|leap-password|"
                r"private-key-password)\s*[:=]\s*)\S.*$"), rf"\1{HIDDEN}"),
)
THROTTLED = {0: "Unterspannung jetzt", 1: "Takt begrenzt jetzt", 2: "gedrosselt jetzt", 3: "Temperaturgrenze jetzt",
             16: "Unterspannung seit dem Start", 17: "Takt begrenzt seit dem Start", 18: "gedrosselt seit dem Start",
             19: "Temperaturgrenze seit dem Start"}   # bits of „vcgencmd get_throttled“
# What „Installieren“ puts on the Pi: fixed for each version of HoLiTherm and checked after every download.
ZIGBEE_PARTS = {
    "node": {"version": "24.22.3",       # Node.js 24 (LTS); Zigbee2MQTT 2.14 asks for ^22.2.0 || ^24
             "sha256": {"arm64": "261af2af250dfd7e9f25cf151d1b2713a0adf8f10a9ad116c4947f68627affe8",
                        "amd64": "061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2"}},
    "pnpm": {"version": "11.26.0",       # the version Zigbee2MQTT names in its package.json (packageManager)
             "sha512": "fc0e2bf890b9f983611f1ab68c0637bce914390653699f83c1a78b005ed25f2c"
                       "81e77920c8fd8eee2ecf0b58b28cdcb00a84d97f69bcf7c56b2f344710238664"},
    "zigbee2mqtt": {"version": "2.14.3", "commit": "3c841fdfd66c92239921ef84fde8f039c64e1662"},
}
# The Thread router's program comes with HoLiTherm: OpenThread Border Router – thread/bauen.sh shows how it was built
ROUTER_PROGRAM = {"version": "2026.11.0", "arch": "arm64", "file": "thread/otbr-agent-arm64.xz", "size": 4008000,
                  "sha256": "53de23db76b9c43ecbfc6a04d69fdff6682db0cce4d700270cbcfe8b53e81e2b"}
# The Matter program: matterjs-server from npmjs.org, the packages and checksums named in matter/package-lock.json – and
# the same Node.js as Zigbee2MQTT's, in a folder of its own
MATTER_PROGRAM = {"version": "1.6.2", "files": ("matter/package.json", "matter/package-lock.json")}
# The camera program: go2rtc (MIT), one file from its releases on GitHub – the checksums are the ones GitHub names there
CAMERA_PROGRAM = {"version": "1.11.0", "load_mb": {"arm64": 5, "amd64": 6},
                  "sha256": {"arm64": "876cb62cd9140e8bb21db02b4539d44aed5b565bc24996cb94f8b9e87ea035f0",
                             "amd64": "1929e3f41bbb9dae76e0180a25271f019c66e291aef316e225fd044fbb51686c"}}
CAMERA_URL = "https://github.com/AlexxIT/go2rtc/releases/download/v{version}/go2rtc_linux_{arch}"
NODE_ARCH = {"arm64": "arm64", "amd64": "x64"}   # Debian's name of the system -> the one in Node.js's file names
NODE_URL = "https://nodejs.org/dist/v{version}/node-v{version}-linux-{arch}.tar.gz"
PNPM_URL = "https://registry.npmjs.org/pnpm/-/pnpm-{version}.tgz"
ZIGBEE2MQTT_URL = "https://codeload.github.com/Koenkk/zigbee2mqtt/tar.gz/{commit}"
APT = ("apt-get", "-o", "DPkg::Lock::Timeout=300")   # waits if the system is installing updates right now
RELEASE_INFO = "release.json"            # in each release: version and Git commit, read by the app
COMMIT = re.compile(r"[0-9a-f]{40}")
RELEASE_FILE = "freigabe/freigabe.txt"     # on GitHub main: the newest released version (freigeben.py writes it)
RELEASE_SIG = f"{RELEASE_FILE}.sig"        # its signature (ssh-keygen -Y sign -n RELEASE_NAMESPACE)
RELEASE_KEYS = "freigabe/schluessel.txt"   # in every version: who may release (ssh-keygen's „allowed signers“)
RELEASE_NAMESPACE = "holitherm-freigabe"   # a signature made for anything else does not count
RELEASE_SIGNER = "holitherm"               # the name every key has in RELEASE_KEYS
RELEASE_HEADER = "HoLiTherm-Freigabe 1"    # first line of RELEASE_FILE
RELEASE_MAX, SIGNATURE_MAX = 1 << 20, 1 << 13
SSH_KEYGEN_PATH = "/usr/bin:/bin"          # where ssh-keygen is looked for (Raspberry Pi OS: package openssh-client)
SK_TOUCHED, SK_PIN = 0x01, 0x04            # flags in a security key's signature: touched, PIN entered (PROTOCOL.u2f)
VERSION = re.compile(r"\d{1,6}(?:\.\d{1,6}){1,3}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MIN_PYTHON = (3, 11)
KEEP_RELEASES = 3
DEFAULT_PORT = 80
DEFAULT_TZ = "Europe/Berlin"
FACTORY_TZ = {"", "UTC", "Etc/UTC", "Europe/London"}  # Raspberry Pi OS without own setting
SKIP_TOP = {".git", ".claude", "data", "heizungen.conf", RELEASE_INFO}  # never part of the program: secrets, user data
SKIP_ANY = {"__pycache__", ".DS_Store"}
SKIP_PATTERNS = ("*.pdf", "*.log", "*.tmp", "*.pyc")

CONFIG_HEADER = """\
# Heizungen – eine pro Zeile: IP-Adresse und Token.
# Am einfachsten in der App anlegen: Einrichtung › Geräte › „Im Netz suchen“ oder „+ Heizung“.
# Die App schreibt diese Datei dann selbst.
# IP-Adresse        Token
"""

UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Eigene Einstellungen (z. B. HEIZAPP_PASSWORD=…) gehören nach /etc/default/{name}.
[Unit]
Description=HoLiTherm – lokale Heizungssteuerung
Wants=network-online.target
After=network-online.target time-sync.target

[Service]
User={user}
Group={user}
WorkingDirectory={app}/current
Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
Environment=HEIZAPP_HOST=0.0.0.0
Environment=HEIZAPP_PORT={port}
Environment=HEIZAPP_CONFIG={data}/heizungen.conf
Environment=HEIZAPP_DATA={data}/data/data.json
Environment=HEIZAPP_UPDATE_DIR={data}
Environment=HEIZAPP_WIFI_DIR={data}
Environment=HEIZAPP_REMOTE_DIR={data}
Environment=HEIZAPP_ZIGBEE_DIR={data}
Environment=HEIZAPP_THREAD_DIR={thread}
Environment=HEIZAPP_MATTER_DIR={matter}
Environment=HEIZAPP_CAMERA_DIR={camera}
Environment=HEIZAPP_SYSLOG_DIR={data}
Environment=HEIZAPP_BACKUP_DIR={data}
EnvironmentFile=-/etc/default/{name}
ExecStart={python} {app}/current/run.py
Restart=always
RestartSec=5
UMask=0077
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths={data}

[Install]
WantedBy=multi-user.target
"""

# The app runs without any rights on the program; for an update it only places {data}/update-request.json.
# This unit then runs the installer of the installed version as root. It always fetches the newest
# GitHub main of REPO – the app cannot choose what is installed.
UPDATE_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Holt die neueste Version von GitHub, wenn die App darum bittet (Knopf „Jetzt aktualisieren“).
[Unit]
Description=HoLiTherm – Update von GitHub
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --from-app
TimeoutStartSec=15min
"""

UPDATE_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-update.service, sobald die App eine Update-Anfrage ablegt.
[Unit]
Description=HoLiTherm – wartet auf den Update-Knopf der App

[Path]
PathExists={data}/{request}
Unit={name}-update.service

[Install]
WantedBy=multi-user.target
"""


WIFI_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Richtet das WLAN ein, wenn die App darum bittet (Einrichtung › WLAN).
[Unit]
Description=HoLiTherm – WLAN einrichten
After=NetworkManager.service

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --wifi
TimeoutStartSec=3min
"""

WIFI_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-wifi.service, sobald die App eine WLAN-Anfrage ablegt.
[Unit]
Description=HoLiTherm – wartet auf WLAN-Anfragen der App

[Path]
PathExists={data}/{wifi_request}
Unit={name}-wifi.service

[Install]
WantedBy=multi-user.target
"""

REMOTE_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Fernwartung mit Tailscale, wenn die App darum bittet (Einrichtung › Fernwartung).
[Unit]
Description=HoLiTherm – Fernwartung (Tailscale)
Wants=network-online.target
After=network-online.target
# while a login is open the app asks every few seconds – more often than systemd allows by default
StartLimitIntervalSec=60
StartLimitBurst=30

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --remote
TimeoutStartSec=20min
"""

REMOTE_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-remote.service, sobald die App eine Anfrage zur Fernwartung ablegt.
[Unit]
Description=HoLiTherm – wartet auf Anfragen der App zur Fernwartung

[Path]
PathExists={data}/{remote_request}
Unit={name}-remote.service

[Install]
WantedBy=multi-user.target
"""

TAILSCALE_SOURCE_TEMPLATE = """\
# Tailscale – eingerichtet von HoLiTherm (Einrichtung › Fernwartung)
deb [signed-by={keyring}] {packages}/{distro} {codename} main
"""

ZIGBEE_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Installiert oder entfernt die Zigbee-Programme, wenn die App darum bittet (Einrichtung › Zigbee).
[Unit]
Description=HoLiTherm – Zigbee-Programme
Wants=network-online.target
After=network-online.target
# „Neu prüfen“ several times in a row must not lock the service (and with it the path unit) – systemd's
# default allows 5 starts in 10 s
StartLimitIntervalSec=60
StartLimitBurst=30

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --zigbee
TimeoutStartSec=60min
# the heaters come first: Zigbee2MQTT is built with what the Pi has to spare
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
"""

ZIGBEE_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-zigbee.service, sobald die App eine Anfrage zu den Zigbee-Programmen ablegt.
[Unit]
Description=HoLiTherm – wartet auf Anfragen der App zu Zigbee

[Path]
PathExists={data}/{zigbee_request}
Unit={name}-zigbee.service

[Install]
WantedBy=multi-user.target
"""

LOGS_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Sammelt die Systemprotokolle für „Protokoll speichern“ in der App – ohne Passwörter, Tokens und Anmelde-Links.
[Unit]
Description=HoLiTherm – Systemprotokolle sammeln
# „Protokoll speichern“ several times in a row must not lock the service (and with it the path unit)
StartLimitIntervalSec=60
StartLimitBurst=30

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --logs
TimeoutStartSec=3min
Nice=10
"""

BACKUP_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Legt eine Sicherung an, wenn die App darum bittet: jede Nacht und auf Knopfdruck (Einrichtung › System › Sicherung).
[Unit]
Description=HoLiTherm – Sicherung
# „Jetzt sichern“ several times in a row must not lock the service (and with it the path unit)
StartLimitIntervalSec=60
StartLimitBurst=30

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --backup
TimeoutStartSec=15min
Nice=10
# it holds every key and every login in its hands and needs nothing but these two folders
StateDirectory={backup_state}
StateDirectoryMode=0700
ReadWritePaths={data}
PrivateNetwork=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
"""
RESTORE_UNIT_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Spielt eine Sicherung zurück, wenn die App darum bittet (Einrichtung › System › Sicherung).
[Unit]
Description=HoLiTherm – Sicherung zurückspielen

[Service]
Type=oneshot
ExecStart={python} -I -B -X utf8 {app}/current/install.py --restore
TimeoutStartSec=20min
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
"""
RESTORE_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-einspielen.service, sobald die App darum bittet – und nach einem Stromausfall mittendrin.
[Unit]
Description=HoLiTherm – wartet darauf, eine Sicherung zurückzuspielen

[Path]
PathExists={data}/{restore_request}
PathExists={backups}/{restore_mark}
Unit={name}-einspielen.service

[Install]
WantedBy=multi-user.target
"""
BACKUP_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-sicherung.service, sobald die App um eine Sicherung bittet.
[Unit]
Description=HoLiTherm – wartet auf Sicherungen der App

[Path]
PathExists={data}/{backup_request}
Unit={name}-sicherung.service

[Install]
WantedBy=multi-user.target
"""
LOGS_PATH_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet {name}-logs.service, sobald die App um die Systemprotokolle bittet.
[Unit]
Description=HoLiTherm – wartet auf „Protokoll speichern“ in der App

[Path]
PathExists={data}/{logs_request}
Unit={name}-logs.service

[Install]
WantedBy=multi-user.target
"""

MOSQUITTO_TEMPLATE = """\
# Geschrieben von HoLiTherm (Einrichtung › Zigbee) – wird bei jeder Installation neu geschrieben.
# Nur auf diesem Pi erreichbar und nur mit Passwort (eins für die App, eins für Zigbee2MQTT).
listener {port} 127.0.0.1
allow_anonymous false
password_file {passwd}
"""

ZIGBEE_ENV_TEMPLATE = """\
# Geschrieben von HoLiTherm (Einrichtung › Zigbee) – wird bei jeder Installation neu geschrieben.
# Anmeldung von Zigbee2MQTT bei Mosquitto. Nur root kann diese Datei lesen.
ZIGBEE2MQTT_CONFIG_MQTT_SERVER=mqtt://127.0.0.1:{port}
ZIGBEE2MQTT_CONFIG_MQTT_USER={user}
ZIGBEE2MQTT_CONFIG_MQTT_PASSWORD={password}
"""

# Zigbee2MQTT runs as its own user, with nothing but its data folder to write to and the USB stick (group dialout).
ZIGBEE2MQTT_UNIT_TEMPLATE = """\
# Geschrieben von install.py (Einrichtung › Zigbee) – wird bei jedem Update neu geschrieben.
# Zigbee2MQTT: spricht über den USB-Stick mit den Thermostaten und über Mosquitto mit der App.
[Unit]
Description=HoLiTherm – Zigbee2MQTT (Thermostate)
Wants=mosquitto.service
After=mosquitto.service network-online.target
# without the stick it fails at every start: systemd stops trying after a while, the app shows why
StartLimitIntervalSec=10min
StartLimitBurst=10

[Service]
User={user}
Group={user}
SupplementaryGroups=dialout
WorkingDirectory={base}/zigbee2mqtt
Environment=NODE_ENV=production NO_COLOR=1 FORCE_COLOR=0
Environment=ZIGBEE2MQTT_DATA={data}
# no setup pages of its own: HoLiTherm has written its settings
Environment=Z2M_ONBOARD_NO_SERVER=1
# whatever its settings say – they may come out of a backup: no web page and no programs from elsewhere
Environment=ZIGBEE2MQTT_CONFIG_FRONTEND_ENABLED=false
Environment=ZIGBEE2MQTT_CONFIG_ADVANCED_ENABLE_EXTERNAL_JS=false
Environment=ZIGBEE2MQTT_CONFIG_SERIAL_PORT={port}
EnvironmentFile={env}
ExecStart={base}/node/bin/node index.js
Restart=on-failure
RestartSec=15
TimeoutStopSec=30
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths={data}
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes

[Install]
WantedBy=multi-user.target
"""

# The Thread router (OpenThread Border Router): all its settings are here, the network – name, channel, key – is in its own
# data. „$$“ is a „$“ for the shell. -d5: notices, warnings and errors – no line for a message on the air.
ROUTER_UNIT_TEMPLATE = """\
# Geschrieben von install.py (Einrichtung › Zigbee-Funk › Thread-Stick) – wird bei jedem Update neu geschrieben.
# Thread-Router: spannt über den Thread-Stick das Funknetz für Matter-Geräte mit Thread auf und verbindet es mit dem
# Heimnetz. Er läuft unter eigenem Benutzer; root erlaubt vorher nur das Weiterreichen von IPv6.
[Unit]
Description=HoLiTherm – Thread-Router (Matter)
Wants=network-online.target
After=network-online.target
# the stick may drop out at any time: started again and again, without end
StartLimitIntervalSec=0

[Service]
User={user}
# the app's group: over the sockets in {run} it asks the router how it is
Group={group}
SupplementaryGroups=dialout
RuntimeDirectory={run_name}
RuntimeDirectoryMode=0750
# a Pi that passes on IPv6 would no longer learn its own address from the home router – where the kernel does that: = 2
ExecStartPre=+/bin/sh -c 'cd /proc/sys/net/ipv6/conf || exit 1; for i in {links}; do if [ "$$(cat $$i/accept_ra 2>/dev/null)" = 1 ]; then echo 2 > $$i/accept_ra; fi; done; echo 1 > all/forwarding'
# waits while the stick is not plugged in
ExecStart=/bin/sh -c 'until [ -e "$$0" ]; do sleep 2; done; exec "$$@"' {stick} {base}/otbr-agent -I wpan0 {backbones} --data-path={data} --rest-listen-address={run}/rest.sock -d5 -v -s "spinel+hdlc+uart://{stick}?uart-baudrate={baud}&uart-init-deassert"
AmbientCapabilities=CAP_NET_ADMIN CAP_NET_RAW
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW
Restart=always
RestartSec=5
TimeoutStopSec=20
SyslogIdentifier=otbr-agent
LogRateLimitIntervalSec=1h
LogRateLimitBurst=1000
UMask=0007
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths={data}
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes

[Install]
WantedBy=multi-user.target
"""

# The Matter program (matterjs-server). MATTER_START_TEMPLATE below starts it: which connection leads into the home network
# is only known then. No rights beyond those of its user; its Bluetooth goes through BlueZ (NOBLE_BINDINGS=dbus).
MATTER_UNIT_TEMPLATE = """\
# Geschrieben von install.py (Einrichtung › Verbindungen › Matter) – wird bei jedem Update neu geschrieben.
# Matter-Programm: lernt Matter-Geräte an und bedient sie für die App. Es läuft unter eigenem Benutzer; bedienen lässt
# es sich nur auf diesem Pi, von der App ({run}/ws.sock). Im Heimnetz spricht es nur Matter (verschlüsselt).
[Unit]
Description=HoLiTherm – Matter-Programm
Wants=network-online.target
After=network-online.target bluetooth.service {router}.service
StartLimitIntervalSec=0

[Service]
User={user}
# the app's group: over the socket in {run} it talks to the program
Group={group}
RuntimeDirectory={run_name}
RuntimeDirectoryMode=0750
WorkingDirectory={data}
Environment=NODE_ENV=production NO_COLOR=1 FORCE_COLOR=0
Environment=NOBLE_BINDINGS=dbus
ExecStart=/bin/sh {base}/start.sh
KillMode=mixed
Restart=always
RestartSec=5
TimeoutStopSec=30
SyslogIdentifier=matter-server
LogRateLimitIntervalSec=1h
LogRateLimitBurst=2000
UMask=0007
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ReadWritePaths={data}
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes

[Install]
WantedBy=multi-user.target
"""

# --primary-interface: looks for devices only in the home network – not over Tailscale, and not a second time in the
# Thread network, where each of these calls would go out by radio. --dcl-offline: the makers' certificates it came with
# are enough; nothing about the devices is asked on the internet. No dashboard, no firmware updates for devices.
MATTER_START_TEMPLATE = """\
#!/bin/sh
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Startet das Matter-Programm über den Anschluss, an dem das Heimnetz hängt (LAN-Kabel vor WLAN). Wird das ein anderer oder
# ist Bluetooth erst später da, beendet es sich – systemd startet es dann neu.
up() {{ [ "$(cat "/sys/class/net/$1/operstate" 2>/dev/null)" = up ]; }}
first() {{ for i in {links}; do if up "$i"; then echo "$i"; return; fi; done; }}
radio() {{ [ -e /sys/class/bluetooth/hci0 ]; }}
watch() {{
  while sleep 10; do
    if ! up "$link" && [ -n "$(first)" ]; then echo "Neustart: Heimnetz jetzt über $(first) statt $link"; break; fi
    if [ $bluetooth = no ] && radio; then echo "Neustart: Bluetooth ist jetzt da"; break; fi
  done
  kill "$main"
}}
link=$(first)
while [ -z "$link" ]; do sleep 2; link=$(first); done
bluetooth=no
if radio; then bluetooth=yes; set -- "$@" --bluetooth-adapter 0; fi
{base}/node/bin/node {base}/matter-server/{program} \\
  --storage-path {data} --listen-address {run}/ws.sock --primary-interface "$link" \\
  --disable-dashboard --disable-ota --dcl-offline --default-fabric-label HoLiTherm --log-level info "$@" &
main=$!
trap 'kill "$main" 2>/dev/null; wait "$main"; exit 0' TERM INT
watch &
wait "$main"
"""

# An Apple TV or HomePod with Thread tells the home network the way to its own Thread devices („route information“, RFC
# 4191). Linux does not listen to that unless it is told up to which length – a Thread network always has 64. (Where
# NetworkManager or systemd-networkd look after these announcements instead of Linux itself, they take the way anyway.)
# systemd sets it before a connection comes up: what is announced right after a start of the Pi counts already.
MATTER_SYSCTL_TEMPLATE = """\
# Geschrieben von install.py (Einrichtung › Verbindungen › Matter) – wird bei jedem Update neu geschrieben.
# Ein Apple TV oder HomePod mit Thread sagt im Heimnetz an, auf welchem Weg man seine Thread-Geräte erreicht. Linux
# überhört das von sich aus; so nimmt der Pi diesen Weg an, und das Matter-Programm erreicht auch diese Geräte.
"""
MATTER_SYSCTL_LINE = "-net/ipv6/conf/{link}/accept_ra_rt_info_max_plen = 64\n"   # „-“: no error if the connection is not there

# The camera program (go2rtc). Of all it could do, only what the live view needs is there at all: fetching a camera's picture
# (rtsp) and handing it on as MP4 over its socket – no page of its own, no other programs started, no recording.
# Nothing it could write to, and of the network only the private addresses at home: neither the internet nor Tailscale.
CAMERA_UNIT_TEMPLATE = """\
# Geschrieben von install.py (Einrichtung › Verbindungen › Kameras) – wird bei jedem Update neu geschrieben.
# Kamera-Programm (go2rtc): holt das Livebild einer Kamera, solange es jemand ansieht, und gibt es nur an die App weiter
# ({run}/api.sock). Es speichert nichts, läuft unter eigenem Benutzer und erreicht nur Geräte im Heimnetz.
[Unit]
Description=HoLiTherm – Kamera-Programm
StartLimitIntervalSec=0

[Service]
User={user}
# the app's group: over the socket in {run} it asks for the picture
Group={group}
RuntimeDirectory={run_name}
RuntimeDirectoryMode=0750
WorkingDirectory={base}
ExecStart={base}/go2rtc -config {base}/{config}
Restart=always
RestartSec=5
TimeoutStopSec=10
SyslogIdentifier=go2rtc
LogRateLimitIntervalSec=1h
LogRateLimitBurst=1000
UMask=0007
IPAddressDeny=any
IPAddressAllow=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16
RestrictAddressFamilies=AF_UNIX AF_INET
CapabilityBoundingSet=
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictNamespaces=yes
LockPersonality=yes

[Install]
WantedBy=multi-user.target
"""

CAMERA_CONFIG_TEMPLATE = """\
# Geschrieben von install.py – wird bei jedem Update neu geschrieben.
# Hier steht keine Kamera und kein Passwort: Die App nennt dem Programm eine Kamera erst, wenn jemand ihr Bild ansehen will,
# und das Programm merkt sie sich nur im Arbeitsspeicher.
app:
  modules: [api, rtsp, mp4]
api:
  listen: ""
  unix_listen: {run}/api.sock
  allow_paths: [/api, /api/streams, /api/stream.mp4]
rtsp:
  listen: ""
log:
  level: info
  format: text
  time: ""
"""

# Written once, at „Zigbee einrichten“. Zigbee2MQTT rewrites the file at every start (without these comments) and puts
# a random network key and network numbers in place of GENERATE – its own defaults are the same for everybody.
ZIGBEE2MQTT_CONFIG_TEMPLATE = """\
# Geschrieben von HoLiTherm (Einrichtung › Zigbee). Zigbee2MQTT schreibt diese Datei beim Start selbst neu und
# ergänzt dabei einen zufälligen Netzwerkschlüssel – bitte nicht von Hand ändern.
version: 5
mqtt:
  base_topic: zigbee2mqtt
  server: mqtt://127.0.0.1:{mqtt_port}
serial:
  port: '{port}'
{stick}advanced:
  channel: {channel}
  network_key: GENERATE
  pan_id: GENERATE
  ext_pan_id: GENERATE
  log_output:
    - console
  log_level: info
  last_seen: ISO_8601
  enable_external_js: false
device_options:
  retain: true
frontend:
  enabled: false
homeassistant:
  enabled: false
"""


class InstallError(Exception):
    pass


class CommandError(InstallError):
    """A command failed. detail is its own message, without the command line (that may hold a password)."""

    def __init__(self, shown: str, detail: str):
        super().__init__(f"„{shown}“ ist fehlgeschlagen: {detail}")
        self.detail = detail


class ProgramMissing(CommandError):
    def __init__(self, program: str):
        super().__init__(program, "Programm nicht gefunden")


class StepFailed(InstallError):
    """A long step failed. details: the end of what it printed (holds no password), for the app."""

    def __init__(self, message: str, details: str = ""):
        super().__init__(message)
        self.details = details


def say(text: str = "") -> None:
    print(text, flush=True)


# ---------------------------------------------------------------------- system access
class System:
    """Everything that reaches beyond our own folders (services, users, owners)."""

    live = True

    def run(self, *cmd: str, check: bool = True, env: dict | None = None, redact: str = "") -> str:
        """Output of cmd. redact: a secret in the arguments that must not appear in an error message."""
        try:
            code, out, err = self.execute(cmd, env)
        except FileNotFoundError:
            if check:
                raise ProgramMissing(cmd[0]) from None
            return ""
        if check and code != 0:
            shown, detail = " ".join(cmd), (err or out).strip()
            if redact:
                shown, detail = shown.replace(redact, "•••"), detail.replace(redact, "•••")
            raise CommandError(shown, detail)
        return out.strip()

    def call(self, *cmd: str, timeout: float | None = None) -> tuple[int, str, str]:
        """Exit code, output and error output of cmd, whatever the code. ProgramMissing if there is no such program."""
        try:
            return self.execute(cmd, None, timeout=timeout)
        except FileNotFoundError:
            raise ProgramMissing(cmd[0]) from None

    def execute(self, cmd: tuple[str, ...], env: dict | None, timeout: float | None = None) -> tuple[int, str, str]:
        try:
            res = subprocess.run(cmd, text=True, capture_output=True, env=env, timeout=timeout)
        except subprocess.TimeoutExpired as exc:   # the program was stopped; what it printed until then
            out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else exc.stdout or ""
            return 124, out, f"{cmd[0]}: keine Antwort nach {timeout:g} Sekunden"
        return res.returncode, res.stdout, res.stderr

    def ok(self, *cmd: str) -> bool:
        return subprocess.run(cmd, capture_output=True).returncode == 0

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def mount(self, device: str, kind: str, at: Path, options: str) -> None:
        """A file system onto the folder at. The backup service sees the system's folders through a view of its own
        (ProtectSystem): what it mounts there nobody else sees, and it is gone when the service ends."""
        code, out, err = self.call("mount", "-i", "-t", kind, "-o", options, device, str(at), timeout=60)
        if code != 0 or not os.path.ismount(at):
            raise CommandError(f"mount {device}", (err or out).strip() or "ohne Meldung")

    def unmount(self, at: Path) -> None:
        code, out, err = self.call("umount", "-i", str(at), timeout=60)
        if code != 0:
            raise CommandError(f"umount {at}", (err or out).strip() or "ohne Meldung")

    def ask_routers(self, link: str) -> None:
        """Whoever is a router on this network connection, please announce yourself now (router solicitation, RFC 4861)."""
        try:
            with socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6) as sock:
                index = socket.if_nametoindex(link)
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 255)   # nobody answers to anything less
                sock.sendto(bytes([133, 0, 0, 0, 0, 0, 0, 0]), ("ff02::2", 0, 0, index))   # Linux adds the checksum
        except OSError:
            pass   # then we hear it with their next regular announcement

    def user_exists(self, user: str = NAME) -> bool:
        import pwd
        try:
            pwd.getpwnam(user)
            return True
        except KeyError:
            return False

    def fchown(self, fd: int, user: str | None = None) -> None:
        """fd to user and its group – without user to the app's own (app_user)."""
        import pwd
        entry = pwd.getpwnam(user or app_user(self))
        os.fchown(fd, entry.pw_uid, entry.pw_gid)

    def lchown(self, path: Path, user: str) -> None:
        """path itself (a link is not followed) to user and its group."""
        import pwd
        entry = pwd.getpwnam(user)
        os.chown(path, entry.pw_uid, entry.pw_gid, follow_symlinks=False)

    def chown_tree(self, top: Path, user: str) -> None:
        """Hand a folder over that root has just filled and nobody else can reach yet – innermost entries first,
        links themselves, never what they point to."""
        import pwd
        entry = pwd.getpwnam(user)
        for folder, dirs, files in os.walk(top, topdown=False):
            for name in dirs + files:
                os.chown(os.path.join(folder, name), entry.pw_uid, entry.pw_gid, follow_symlinks=False)
        os.chown(top, entry.pw_uid, entry.pw_gid, follow_symlinks=False)

    def run_as(self, user: str, cmd: tuple[str, ...], cwd: Path, env: dict, timeout: float) -> tuple[int, str]:
        """cmd as user – with its own group only, none of root's – and what it printed, errors included."""
        try:
            res = subprocess.run(cmd, cwd=cwd, env=env, user=user, group=user, extra_groups=[], umask=0o022,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else exc.stdout or ""
            return 124, f"{out}\n{cmd[0]}: keine Antwort nach {timeout:g} Sekunden"
        except FileNotFoundError:
            raise ProgramMissing(cmd[0]) from None
        return res.returncode, res.stdout


class DryRun(System):
    """For tests (--root): records commands instead of running them."""

    live = False

    def __init__(self) -> None:
        self.commands: list[tuple[str, ...]] = []

    def run(self, *cmd: str, check: bool = True, env: dict | None = None, redact: str = "") -> str:
        self.commands.append(cmd)
        return ""

    def execute(self, cmd: tuple[str, ...], env: dict | None, timeout: float | None = None) -> tuple[int, str, str]:
        self.commands.append(cmd)
        return 0, "", ""

    def ok(self, *cmd: str) -> bool:
        self.commands.append(cmd)
        return False

    def sleep(self, seconds: float) -> None:
        pass

    def ask_routers(self, link: str) -> None:
        self.commands.append(("ask-routers", link))

    def user_exists(self, user: str = NAME) -> bool:
        return False

    def fchown(self, fd: int, user: str | None = None) -> None:
        pass

    def lchown(self, path: Path, user: str) -> None:
        pass

    def chown_tree(self, top: Path, user: str) -> None:
        pass

    def run_as(self, user: str, cmd: tuple[str, ...], cwd: Path, env: dict, timeout: float) -> tuple[int, str]:
        self.commands.append(cmd)
        return 0, ""


# ---------------------------------------------------------------------- program files
def download(ref: str, tmp: Path) -> tuple[Path, str | None]:
    """Program folder and Git commit of ref (GitHub writes the commit into the archive)."""
    url = f"https://codeload.github.com/{REPO}/tar.gz/{ref}"
    say(f"• Lade HoLiTherm ({ref}) von GitHub …")
    error: Exception | None = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=60) as res:
                archive = tmp / "holitherm.tar.gz"
                archive.write_bytes(res.read())
            return extract(archive, tmp / "src")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise InstallError(f"„{ref}“ gibt es im Repository {REPO} nicht.") from exc
            error = exc
        except (urllib.error.URLError, OSError) as exc:
            error = exc
        time.sleep(5 * attempt)
    raise InstallError(f"Download von GitHub fehlgeschlagen ({error}). Hat der Pi Internet?")


def extract(archive: Path, dest: Path) -> tuple[Path, str | None]:
    """Unpack only plain files and folders, nothing outside dest (no links, no ../)."""
    dest.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as tar:
        comment = str((tar.pax_headers or {}).get("comment", ""))  # git archive: the commit id
        commit = comment if COMMIT.fullmatch(comment) else None
        for member in tar.getmembers():
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise InstallError(f"Unerwarteter Pfad im Archiv: {member.name}")
            target = dest.joinpath(*name.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    tops = list(dest.iterdir())
    if len(tops) != 1 or not tops[0].is_dir():
        raise InstallError("Das Archiv von GitHub hat einen unerwarteten Aufbau.")
    return tops[0], commit


def program_version(src: Path) -> str:
    init = src / "heizapp" / "__init__.py"
    if not (src / "run.py").is_file() or not init.is_file():
        raise InstallError(f"In {src} liegt kein HoLiTherm (run.py und heizapp/ fehlen).")
    found = re.search(r'^__version__\s*=\s*"([^"]+)"', init.read_text(encoding="utf-8"), re.M)
    return found.group(1) if found else "unbekannt"


def copy_release(src: Path, releases: Path, version: str) -> Path:
    """New folder releases/<running number>-<version>; the number only grows (clock-independent)."""
    releases.mkdir(parents=True, exist_ok=True)
    release = releases / f"{max(map(release_key, releases.iterdir()), default=0) + 1:04d}-{version}"

    def skip(directory: str, names: list[str]) -> set[str]:
        top = Path(directory) == src
        return {x for x in names if x in SKIP_ANY or (top and x in SKIP_TOP)
                or any(fnmatch.fnmatch(x, pattern) for pattern in SKIP_PATTERNS)}

    shutil.copytree(src, release, ignore=skip)
    for path in [release, *release.rglob("*")]:
        os.chmod(path, 0o755 if path.is_dir() else 0o644)
    return release


def write_release_info(release: Path, version: str, commit: str | None, ref: str | None) -> None:
    """What is installed, for the app („Nach Updates suchen“ compares the commit with GitHub)."""
    info = {"version": version, "commit": commit, "ref": ref, "installed": now_text()}
    write_system_file(release / RELEASE_INFO, (json.dumps(info, indent=1) + "\n").encode())


def release_info(folder: Path) -> dict:
    try:
        info = json.loads((folder / RELEASE_INFO).read_text(encoding="utf-8"))
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def install_lock(app: Path, running: str = "das laufende Update"):
    """One installer at a time (the update button and the command line could meet) – and one backup."""
    app.mkdir(parents=True, exist_ok=True)
    fd = os.open(app / "install.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say(f"• Warte, bis {running} fertig ist …")
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def release_key(path: Path) -> int:
    found = re.match(r"(\d+)-", path.name)
    return int(found.group(1)) if found else 0


def switch_current(app: Path, target: Path) -> Path | None:
    """Point app/current at target in one step; returns the previous target. After a power cut it is the one or the
    other, and that one is whole."""
    os.sync()   # every file of target
    current = app / "current"
    previous = current.resolve() if current.is_symlink() else None
    link = app / "current.new"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(os.path.relpath(target.resolve(), app.resolve()))
    os.replace(link, current)
    settle(app)
    return previous


def prune(app: Path) -> None:
    current = (app / "current").resolve()
    old = sorted((d for d in (app / "releases").iterdir() if d.is_dir() and d.resolve() != current),
                 key=release_key, reverse=True)
    for directory in old[KEEP_RELEASES - 1:]:
        shutil.rmtree(directory)


# ---------------------------------------------------------------------- released versions (update button)
# The update button installs only what the maintainer has released. freigeben.py on the maintainer's Mac
# writes RELEASE_FILE to GitHub main – version, Git commit and the SHA-256 of every file – and signs it with
# ssh-keygen and the key on a security key (a touch and the PIN). The Pi checks that signature against
# RELEASE_KEYS of the INSTALLED version, never of the download, takes only a newer version, downloads exactly
# that commit and compares every file before the new installer runs. Whoever takes over the GitHub account
# can hold updates back, but bring nothing onto the Pis. A new key comes the same way: in a version released
# with a key the Pis already know. The one-line command (first installation) stays as it is: it comes from
# GitHub itself.
class ReleaseError(InstallError):
    """A release that must not be installed. detail: what ssh-keygen said, for the log only."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


def version_key(text) -> tuple[int, ...] | None:
    """"0.5.11" -> (0, 5, 11), for comparing versions; None for anything else."""
    return tuple(map(int, text.split("."))) if isinstance(text, str) and VERSION.fullmatch(text) else None


def parse_release(text: str) -> dict:
    """RELEASE_FILE -> {"version", "commit", "date", "text", "files": {path: sha256}}.

    The header, then one „wort wert“ per line, „datei <sha256> <pfad>“ for every file. Words a later format
    adds are skipped; anything unclear stops the update."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != RELEASE_HEADER:
        raise ReleaseError("Die Freigabe auf GitHub hat ein unbekanntes Format – es wird nichts installiert.")
    fields: dict[str, str] = {}
    files: dict[str, str] = {}
    for line in lines[1:]:
        word, _, value = line.partition(" ")
        if word == "datei":
            digest, _, path = value.partition(" ")
            pure = PurePosixPath(path)
            if (not SHA256.fullmatch(digest) or not path or pure.is_absolute() or ".." in pure.parts
                    or str(pure) != path or path in files):
                raise ReleaseError(f"Die Freigabe nennt eine ungültige Datei ({path[:60]}) – es wird nichts installiert.")
            files[path] = digest
        elif not word or word in fields:
            raise ReleaseError("Die Freigabe auf GitHub hat ein unbekanntes Format – es wird nichts installiert.")
        else:
            fields[word] = value
    try:
        date = datetime.fromisoformat(fields.get("datum", "")).isoformat(timespec="seconds")
    except ValueError:
        date = None
    if not VERSION.fullmatch(fields.get("version", "")) or not COMMIT.fullmatch(fields.get("commit", "")) \
            or date is None or not files:
        raise ReleaseError("Der Freigabe fehlen Version, Commit, Datum oder Dateien – es wird nichts installiert.")
    return {"version": fields["version"], "commit": fields["commit"], "date": date,
            "text": fields.get("text", "")[:160], "files": files}


def ssh_string(blob: bytes, pos: int) -> tuple[bytes, int]:
    """One string of SSH's wire format at pos (length, then the bytes) and where the next one starts."""
    end = pos + 4 + int.from_bytes(blob[pos:pos + 4], "big")
    if pos + 4 > len(blob) or end > len(blob):
        raise ValueError("zu kurz")
    return blob[pos + 4:end], end


def signature_details(sig: bytes) -> tuple[str, int | None]:
    """Key type of an ssh-keygen signature and, for a security key, the flags it was made with
    (OpenSSH's PROTOCOL.sshsig and PROTOCOL.u2f). Only read here – ssh-keygen checks the signature itself."""
    try:
        lines = [line.strip() for line in sig.decode("ascii").strip().splitlines()]
        if len(lines) < 3 or lines[0] != "-----BEGIN SSH SIGNATURE-----" or lines[-1] != "-----END SSH SIGNATURE-----":
            raise ValueError("kein Rahmen")
        blob = binascii.a2b_base64("".join(lines[1:-1]), strict_mode=True)
        if blob[:6] != b"SSHSIG" or int.from_bytes(blob[6:10], "big") != 1:
            raise ValueError("kein SSHSIG")
        public, pos = ssh_string(blob, 10)
        for _ in range(3):                         # namespace, reserved, hash algorithm
            _, pos = ssh_string(blob, pos)
        signature, _ = ssh_string(blob, pos)
        key_type, _ = ssh_string(public, 0)
        sig_type, at = ssh_string(signature, 0)
        _, at = ssh_string(signature, at)          # the signature itself; a security key's flags follow it
        if not sig_type.startswith(b"sk-"):
            return key_type.decode("ascii"), None
        if at >= len(signature):
            raise ValueError("keine Flags")
        return key_type.decode("ascii"), signature[at]
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ReleaseError("Die Unterschrift der Freigabe ist beschädigt – es wird nichts installiert.") from exc


def check_release_signature(text: bytes, sig: bytes, keys: Path) -> str:
    """ssh-keygen checks that one of the keys in keys signed text; returns that key's fingerprint.
    A security key must have been touched and its PIN entered."""
    if not keys.is_file():
        raise ReleaseError(f"In der installierten Version fehlen die Schlüssel für Freigaben ({RELEASE_KEYS}) – "
                           "es wird nichts installiert.")
    if len(sig) > SIGNATURE_MAX:
        raise ReleaseError("Die Unterschrift der Freigabe ist unerwartet groß – es wird nichts installiert.")
    _, flags = signature_details(sig)
    program = shutil.which("ssh-keygen", path=SSH_KEYGEN_PATH)
    if not program:
        raise ReleaseError("Hier fehlt ssh-keygen (Paket openssh-client) – ohne kann HoLiTherm die Unterschrift "
                           "eines Updates nicht prüfen.")
    with tempfile.TemporaryDirectory(prefix="holitherm-freigabe-") as tmp:
        sig_file = Path(tmp, "freigabe.txt.sig")
        sig_file.write_bytes(sig)
        try:
            res = subprocess.run([program, "-Y", "verify", "-f", str(keys), "-I", RELEASE_SIGNER, "-n",
                                  RELEASE_NAMESPACE, "-s", str(sig_file)], input=text, capture_output=True,
                                 timeout=30, env={"PATH": SSH_KEYGEN_PATH, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ReleaseError("ssh-keygen ließ sich nicht ausführen – es wird nichts installiert.", str(exc)) from exc
    said = (res.stdout + res.stderr).decode("utf-8", "replace").strip()
    if res.returncode != 0:
        raise ReleaseError("Die Freigabe auf GitHub ist nicht mit einem der hinterlegten Schlüssel unterschrieben – "
                           "es wird nichts installiert.", said)
    if flags is not None and flags & (SK_TOUCHED | SK_PIN) != SK_TOUCHED | SK_PIN:
        raise ReleaseError("Die Freigabe ist ohne PIN des Sicherheitsschlüssels unterschrieben – "
                           "es wird nichts installiert.", said)
    found = re.search(r"key (SHA256:[A-Za-z0-9+/]+)", said)
    return found.group(1) if found else "?"


def fetch_release() -> tuple[bytes, bytes]:
    """The newest release on GitHub main and its signature, both from the same commit of main
    (GitHub's raw files are cached a few minutes each – a text and a signature of two releases do not match)."""
    head = fetch(f"https://api.github.com/repos/{REPO}/commits/main", f"Den Zweig main gibt es in {REPO} nicht.",
                 limit=100, headers={"Accept": "application/vnd.github.sha"}).decode("ascii", "replace").strip()
    if not COMMIT.fullmatch(head):
        raise InstallError("GitHub hat keine gültige Commit-Kennung geliefert – es wird nichts installiert.")
    base, missing = f"https://raw.githubusercontent.com/{REPO}/{head}", "Auf GitHub ist noch keine Version freigegeben."
    return (fetch(f"{base}/{RELEASE_FILE}", missing, limit=RELEASE_MAX),
            fetch(f"{base}/{RELEASE_SIG}", missing, limit=SIGNATURE_MAX))


def signed_release(current: Path) -> dict:
    """The newest release on GitHub, checked against the keys of the installed version (current)."""
    text, sig = fetch_release()
    try:
        key = check_release_signature(text, sig, current / RELEASE_KEYS)
        release = parse_release(text.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ReleaseError("Die Freigabe auf GitHub hat ein unbekanntes Format – es wird nichts installiert.") from exc
    except ReleaseError as exc:
        if exc.detail:
            say(f"  ssh-keygen: {exc.detail}")
        raise
    say(f"• Freigabe von Version {release['version']} ({release['commit'][:7]}) ist echt – unterschrieben mit {key}")
    return {**release, "key": key, "signed": (text, sig)}


def folder_files(src: Path) -> dict[str, str]:
    """Every file below src with its SHA-256 (extract() writes plain files and folders only)."""
    return {path.relative_to(src).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(src.rglob("*")) if path.is_file() and not path.is_symlink()}


def check_release_files(src: Path, commit: str | None, release: dict) -> None:
    """The downloaded program is exactly what was released: that commit, every file, nothing more."""
    if commit != release["commit"]:
        raise ReleaseError("GitHub hat eine andere Version geliefert als die freigegebene – es wird nichts installiert.")
    found, wanted = folder_files(src), release["files"]
    wrong = sorted(set(found) ^ set(wanted) | {path for path in set(found) & set(wanted) if found[path] != wanted[path]})
    if wrong:
        raise ReleaseError(f"{len(wrong)} Datei(en) passen nicht zur Freigabe, z. B. {wrong[0][:60]} – "
                           "es wird nichts installiert.")
    if program_version(src) != release["version"]:
        raise ReleaseError("Die Versionsnummer im Programm passt nicht zur Freigabe – es wird nichts installiert.")


def check_signer_stays(src: Path, release: dict) -> None:
    """The new version must still know the key its own release is signed with – otherwise this Pi could not
    check any later release and the button would stay shut for good (freigeben.py checks the same)."""
    text, sig = release["signed"]
    try:
        check_release_signature(text, sig, src / RELEASE_KEYS)
    except ReleaseError as exc:
        raise ReleaseError("Die neue Version kennt den Schlüssel ihrer eigenen Freigabe nicht – danach ließe sich "
                           "kein Update mehr prüfen. Es wird nichts installiert.", exc.detail) from exc


# ---------------------------------------------------------------------- data folder
# The data folder belongs to the service user, so nothing in it is trusted: root never follows a link
# there (a planted link could otherwise make root change or hand over files elsewhere). Files are opened
# relative to an opened folder with O_NOFOLLOW and replaced by renaming, never written through a path.
#
# What must outlast a power cut is on the memory card before it gets its name, and the name before the script goes on
# (settle; the app does the same, heizapp/files.py) – not so the status files: they only say how a job goes.
def open_folder(name: str | Path, system: System, parent: int | None = None, user: str | None = None,
                mode: int = 0o750) -> int:
    """Folder of the service (created if missing), 0750 and owned by it; returns an open descriptor."""
    try:
        os.mkdir(name, mode, dir_fd=parent)
    except FileExistsError:
        pass
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except OSError as exc:
        raise InstallError(f"{name} im Datenordner ist kein normaler Ordner (Verweis?) – "
                           "aus Sicherheitsgründen abgebrochen.") from exc
    os.fchmod(fd, mode)
    system.fchown(fd, user)
    return fd


def open_file(folder: int, name: str) -> int | None:
    """An existing plain file in the folder (None if missing) – never through a link."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InstallError(f"{name} im Datenordner ist keine normale Datei (Verweis?) – "
                           "aus Sicherheitsgründen abgebrochen.") from exc
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise InstallError(f"{name} im Datenordner ist keine normale Datei – aus Sicherheitsgründen abgebrochen.")
    return fd


def read_private(folder: int, name: str) -> str | None:
    fd = open_file(folder, name)
    if fd is None:
        return None
    with os.fdopen(fd, encoding="utf-8") as fh:
        return fh.read()


def settle(thing: int | Path) -> None:
    """Wait until a file's content, or the names in a folder, are on the memory card."""
    fd = thing if isinstance(thing, int) else os.open(thing, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        if not isinstance(thing, int):
            os.close(fd)


def write_private(folder: int, name: str, text: str, system: System) -> None:
    """Replace folder/name: 0600 and owned by the service. Written to a new file that is renamed into
    place, so a planted link is replaced, never followed."""
    write_owned(folder, name, text, system, app_user(system))


def write_status(folder: int, name: str, status: dict, system: System) -> None:
    """How a job goes, for the app. Nothing waits for the memory card here: a long job says it every second."""
    write_owned(folder, name, json.dumps(status, ensure_ascii=False, indent=1) + "\n", system, app_user(system), lasting=False)


def write_owned(folder: int, name: str, text: str, system: System, user: str, lasting: bool = True) -> None:
    """write_private for a file of another user (Zigbee2MQTT's settings in its own folder)."""
    tmp = f".{name}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fchmod(fh.fileno(), 0o600)
            system.fchown(fh.fileno(), user)
            if lasting:
                settle(fh.fileno())
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
        if lasting:
            settle(folder)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=folder)
        except FileNotFoundError:
            pass
        raise


def fix_private(folder: int, name: str, system: System) -> bool:
    """An existing file: 0600 and owned by the service. False if it does not exist."""
    fd = open_file(folder, name)
    if fd is None:
        return False
    try:
        os.fchmod(fd, 0o600)
        system.fchown(fd)
    finally:
        os.close(fd)
    return True


def prepare_data(data_dir: Path, system: System, import_dir: str | None) -> None:
    data_dir.parent.mkdir(parents=True, exist_ok=True)
    top = open_folder(data_dir, system)
    try:
        sub = open_folder("data", system, top)
        try:
            if import_dir:
                import_files(Path(import_dir).expanduser(), (top, "heizungen.conf"), (sub, "data.json"), system)
            if not fix_private(top, "heizungen.conf", system):
                write_private(top, "heizungen.conf", CONFIG_HEADER, system)
                say("• Leere Heizungsliste angelegt – Heizungen fügst du in der App unter Einrichtung › Geräte hinzu")
            fix_private(sub, "data.json", system)
        finally:
            os.close(sub)
    finally:
        os.close(top)


def import_files(source: Path, config: tuple[int, str], data: tuple[int, str], system: System) -> None:
    """config/data: (open data folder, file name)."""
    conf_src = source / "heizungen.conf"
    data_src = next((c for c in (source / "data.json", source / "data" / "data.json") if c.is_file()), None)
    if not conf_src.is_file() and data_src is None:
        raise InstallError(f"In {source} liegt weder heizungen.conf noch data.json.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for src, (folder, name) in ((conf_src, config), (data_src, data)):
        if src is None or not src.is_file():
            continue
        old = read_private(folder, name)
        if old is not None:
            write_private(folder, f"{name}.bak-{stamp}", old, system)
        write_private(folder, name, src.read_text(encoding="utf-8"), system)
        say(f"• Übernommen: {src}")
    if conf_src.is_file():
        say(f"  Hinweis: {conf_src} enthält die Tokens – die Kopie dort kannst du jetzt löschen.")


# ---------------------------------------------------------------------- service, checks
def configured_port(unit: Path) -> int | None:
    if unit.exists():
        found = re.search(r"^Environment=HEIZAPP_PORT=(\d+)$", unit.read_text(encoding="utf-8"), re.M)
        if found:
            return int(found.group(1))
    return None


def write_units(root: Path, port: int, user: str = NAME) -> None:
    """The app's service plus the units behind the update button, the WLAN setup, the remote maintenance, the
    Zigbee programs, „Protokoll speichern“ and the backups. user: the app's user (app_user)."""
    values = {"name": NAME, "user": user, "app": APP_DIR, "data": DATA_DIR, "port": port, "request": UPDATE_REQUEST,
              "wifi_request": WIFI_REQUEST, "remote_request": REMOTE_REQUEST, "zigbee_request": ZIGBEE_REQUEST,
              "logs_request": LOGS_REQUEST, "backup_request": BACKUP_REQUEST, "backups": BACKUP_DIR,
              "backup_state": BACKUP_DIR.removeprefix("/var/lib/"), "restore_request": RESTORE_REQUEST,
              "restore_mark": RESTORE_MARK, "thread": ROUTER_RUN, "matter": MATTER_RUN, "camera": CAMERA_RUN,
              "python": sys.executable or "/usr/bin/python3"}
    for unit, template in ((UNIT, UNIT_TEMPLATE), (UPDATE_UNIT, UPDATE_UNIT_TEMPLATE), (UPDATE_PATH, UPDATE_PATH_TEMPLATE),
                           (WIFI_UNIT, WIFI_UNIT_TEMPLATE), (WIFI_PATH, WIFI_PATH_TEMPLATE),
                           (REMOTE_UNIT, REMOTE_UNIT_TEMPLATE), (REMOTE_PATH, REMOTE_PATH_TEMPLATE),
                           (ZIGBEE_UNIT, ZIGBEE_UNIT_TEMPLATE), (ZIGBEE_PATH, ZIGBEE_PATH_TEMPLATE),
                           (LOGS_UNIT, LOGS_UNIT_TEMPLATE), (LOGS_PATH, LOGS_PATH_TEMPLATE),
                           (BACKUP_UNIT, BACKUP_UNIT_TEMPLATE), (BACKUP_PATH, BACKUP_PATH_TEMPLATE),
                           (RESTORE_UNIT, RESTORE_UNIT_TEMPLATE), (RESTORE_PATH, RESTORE_PATH_TEMPLATE)):
        write_system_file(root / unit.lstrip("/"), template.format(**values).encode())


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def set_timezone(system: System, wanted: str) -> None:
    """Heating plans and heater clocks follow this computer's time zone."""
    zone = system.run("timedatectl", "show", "-p", "Timezone", "--value", check=False)
    if zone in FACTORY_TZ and wanted not in FACTORY_TZ:
        system.run("timedatectl", "set-timezone", wanted)
        say(f"• Zeitzone von {zone or 'unbekannt'} auf {wanted} gestellt (Heizpläne und Heizungsuhren richten sich danach)")
    else:
        say(f"• Zeitzone: {zone}")


def ensure_ssh_keygen(system: System) -> None:
    """The update button checks every release with ssh-keygen – Raspberry Pi OS brings it, a bare Debian may not."""
    if not system.live or shutil.which("ssh-keygen", path=SSH_KEYGEN_PATH):
        return
    say("• Installiere ssh-keygen (Paket openssh-client) – damit prüft der Pi die Unterschrift jedes Updates …")
    try:
        system.run(*APT, "install", "-y", "--no-install-recommends", "openssh-client", env=apt_env())
    except CommandError as exc:
        say(f"  ! ssh-keygen ließ sich nicht installieren ({apt_reason(exc.detail)}) – der Update-Knopf meldet das.")


def wait_until_up(port: int, seconds: float = 45) -> str | None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=3) as res:
                return (json.load(res).get("app") or {}).get("version") or "?"
        except urllib.error.HTTPError as exc:
            if exc.code == 401:  # password set in /etc/default/holitherm – the app answers
                return "?"
        except (OSError, ValueError):
            pass
        time.sleep(1)
    return None


def own_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))  # no packet is sent; only picks the outgoing interface
            return sock.getsockname()[0]
    except OSError:
        return None


# ---------------------------------------------------------------------- move from FlowThermPi (until 0.4.28)
# Until 0.4.28 everything of the app on the Pi was called „flowthermpi“. The first installation of a newer version moves
# it over: the folders are renamed in place (same files, same owners), the services written anew under the new names,
# Mosquitto gets new logins, the WLAN connections and the Pi's entry in Tailscale their new names, and so do the users.
# Started by the update button, this installer runs inside the old update service, whose program (still 0.4.28) writes
# its result as the app's old user at the very end. So the app's user – and the Pi's own name, which would cut the
# browser off in the middle of the update – follow half a minute later, in a service of their own (finish_move).
def app_user(system: System) -> str:
    """The app's user: NAME – or OLD_NAME as long as a move from FlowThermPi has not renamed it."""
    return OLD_NAME if not system.user_exists(NAME) and system.user_exists(OLD_NAME) else NAME


def unit_running(system: System, unit: str) -> bool:
    """unit is starting, running or stopping. A oneshot service like the update is „activating“ all the while it runs –
    „systemctl is-active“ does not count that."""
    state = system.run("systemctl", "show", "-p", "ActiveState", "--value", unit, check=False)
    return state in ("active", "activating", "deactivating", "reloading")


def old_installation(root: Path) -> bool:
    """Something of FlowThermPi is still there: a folder, a service or Mosquitto's settings."""
    units = root / "etc/systemd/system"
    return (any(os.path.lexists(root / old.lstrip("/")) for old, _ in OLD_MOVES)
            or any(os.path.lexists(units / unit) for unit in OLD_UNITS)
            or os.path.lexists(root / f"etc/mosquitto/conf.d/{OLD_NAME}.conf"))


def move_old_installation(system: System, root: Path) -> dict:
    """An installation of FlowThermPi becomes one of HoLiTherm – without one nothing happens. Returns what install()
    needs to know: the app's port, whether Zigbee2MQTT ran, and later=True when the app's user and the Pi's name have to
    wait for the old update service (schedule_finish)."""
    if not old_installation(root):
        return {}
    double = [f"{old} und {new}" for old, new in OLD_MOVES
              if os.path.lexists(root / old.lstrip("/")) and os.path.lexists(root / new.lstrip("/"))]
    if double:
        raise InstallError(f"Auf diesem Pi gibt es FlowThermPi und HoLiTherm nebeneinander ({', '.join(double)}) – "
                           "bitte zuerst eins davon entfernen.")
    if any(unit_running(system, f"{OLD_NAME}-{task}.service") for task in ("wifi", "remote", "zigbee", "logs")):
        raise InstallError("Die App erledigt gerade noch etwas (WLAN, Fernwartung, Zigbee oder Protokoll) – bitte in "
                           "ein paar Minuten noch einmal aktualisieren.")
    say("• Aus FlowThermPi wird HoLiTherm: Ordner, Dienste, Benutzer und Namen ziehen um")
    units = root / "etc/systemd/system"
    moved = {"port": configured_port(units / f"{OLD_NAME}.service"),
             "zigbee": os.path.lexists(units / f"multi-user.target.wants/{OLD_NAME}-zigbee2mqtt.service")}
    stick = zigbee2mqtt_unit_port(root, f"/etc/systemd/system/{OLD_NAME}-zigbee2mqtt.service")
    for unit in sorted(OLD_UNITS, key=lambda name: not name.endswith(".path")):   # first what starts the others
        if unit != OLD_UPDATE and os.path.lexists(units / unit):   # the old update runs on: this is it
            system.run("systemctl", "disable", "--now", unit, check=False)
    for old, new in OLD_MOVES:
        if os.path.lexists(root / old.lstrip("/")):
            (root / new.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
            os.rename(root / old.lstrip("/"), root / new.lstrip("/"))
            say(f"  {old} → {new}")
    if system.user_exists(f"{OLD_NAME}-zigbee") and not system.user_exists(ZIGBEE_USER):   # Zigbee2MQTT is stopped
        rename_user(system, f"{OLD_NAME}-zigbee", ZIGBEE_USER, ZIGBEE_DATA)
    for link in [units / unit for unit in OLD_UNITS] + [wants / unit for wants in units.glob("*.wants")
                                                         for unit in OLD_UNITS]:   # also links to nowhere
        if os.path.lexists(link):
            link.unlink()
    if stick:
        write_zigbee2mqtt_unit(root, stick)
    system.run("systemctl", "daemon-reload", check=False)
    system.run("systemctl", "reset-failed", *(unit for unit in OLD_UNITS if unit != OLD_UPDATE), check=False)
    for step in (move_mosquitto, rename_wifi_profiles, rename_tailscale_host, rename_app_logs, rename_tailscale_source):
        try:
            step(system, root)
        except (InstallError, OSError) as exc:   # all of this can wait – the app comes first
            say(f"  Hinweis: {exc}")
    moved["later"] = unit_running(system, OLD_UPDATE)
    return moved


def move_mosquitto(system: System, root: Path) -> None:
    """Mosquitto's settings and logins under the new name – the app logs in as „holitherm“ from now on."""
    old = (root / f"etc/mosquitto/conf.d/{OLD_NAME}.conf", root / f"etc/mosquitto/{OLD_NAME}.passwd")
    if not old[0].exists():
        return
    logins = mosquitto_logins(system, root, drop=old)
    folder = os.open(root / DATA_DIR.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        zigbee_logins(system, root, folder, logins)
    finally:
        os.close(folder)
    restart_zigbee2mqtt(system)   # only if it runs under the new name already (a move that was cut short)
    say("  Mosquitto: neue Anmeldungen für die App und Zigbee2MQTT")


def rename_wifi_profiles(system: System, root: Path) -> None:
    """The WLAN connections FlowThermPi made („FlowThermPi WLAN <Netz>“) are called „HoLiTherm WLAN <Netz>“. Only the
    name changes – a connection in use stays up."""
    count = 0
    for uuid, kind, name in nm_rows(nm(system, "-t", "-f", "UUID,TYPE,NAME", "connection", "show", check=False), 3):
        if uuid and kind in ("802-11-wireless", "wifi") and name.startswith(f"{OLD_WIFI_PROFILE} "):
            nm(system, "connection", "modify", "uuid", uuid, "connection.id",
               WIFI_PROFILE + name[len(OLD_WIFI_PROFILE):])
            count += 1
    if count:
        say(f"  WLAN: {count} Verbindung{'en heißen' if count > 1 else ' heißt'} jetzt „{WIFI_PROFILE} …“")


def rename_tailscale_host(system: System, root: Path) -> None:
    """The Pi's name in Tailscale: flowthermpi-<Gerätenummer> becomes holitherm-<Gerätenummer>. Only the name changes –
    the login, the key and the tailnet's rules stay as they are."""
    number = device_number(root)
    state = tailscale_state(system)
    if not state.get("daemon") or state.get("host_name") != (f"{OLD_NAME}-{number}" if number else OLD_NAME):
        return
    code, out, err = tailscale(system, "set", f"--hostname={remote_name(root)}", timeout=30)
    if code:
        raise InstallError(f"Den Namen in Tailscale konnte ich nicht ändern ({first_line(err or out) or f'Fehlercode {code}'}).")
    say(f"  Tailscale: der Pi heißt dort jetzt „{remote_name(root)}“")


def rename_app_logs(system: System, root: Path) -> None:
    """The app's log files (data/logs/flowthermpi.log, .1 …) under the new name – „Protokoll speichern“ goes on finding
    them. The data folder belongs to the app: no link in it is followed."""
    flags, fds = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, []
    try:
        fds.append(os.open(root / DATA_DIR.lstrip("/"), flags))
        for name in ("data", "logs"):
            fds.append(os.open(name, flags, dir_fd=fds[-1]))
        names = set(os.listdir(fds[-1]))
        for name in sorted(names):
            found = re.fullmatch(rf"{OLD_NAME}\.log(\.\d{{1,2}})?", name)
            if found and f"{NAME}.log{found.group(1) or ''}" not in names:
                os.rename(name, f"{NAME}.log{found.group(1) or ''}", src_dir_fd=fds[-1], dst_dir_fd=fds[-1])
    except FileNotFoundError:
        pass
    finally:
        for fd in fds:
            os.close(fd)


def rename_tailscale_source(system: System, root: Path) -> None:
    """The comment in Tailscale's package source says who set it up."""
    path = root / TAILSCALE_SOURCE.lstrip("/")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    new = re.sub(r"(?im)^(#.*?)\bFlowThermPi\b", r"\1HoLiTherm", text)
    if new != text:
        write_system_file(path, new.encode())


def rename_user(system: System, old: str, new: str, home: str) -> bool:
    """A user and its own group get a new name – their numbers stay, so every file stays theirs. Not while a program of
    the user runs (usermod refuses). False if it did not work: then both keep the old name."""
    try:
        system.run("groupmod", "--new-name", new, old)
        try:
            system.run("usermod", "--login", new, "--home", home, old)
        except CommandError:
            system.run("groupmod", "--new-name", old, new, check=False)   # back: user and group must match
            raise
    except CommandError as exc:
        say(f"  Hinweis: Benutzer „{old}“ ließ sich nicht umbenennen ({first_line(exc.detail)}) – er bleibt vorerst.")
        return False
    say(f"  Benutzer „{old}“ heißt jetzt „{new}“")
    return True


def rename_host(system: System, root: Path) -> bool:
    """The Pi's own name, if it is still FlowThermPi's: http://flowthermpi.local becomes http://holitherm.local. The way
    raspi-config does it – hostnamectl and the line 127.0.1.1 in /etc/hosts. Any other name stays as it is."""
    try:
        current = (root / "etc/hostname").read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if current.lower() != OLD_NAME:
        return False
    if not system.ok("hostnamectl", "set-hostname", NAME):
        write_system_file(root / "etc/hostname", f"{NAME}\n".encode())
        system.run("hostname", NAME, check=False)
    hosts = root / "etc/hosts"
    try:
        lines = hosts.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        lines = []
    changed = False
    for number, line in enumerate(lines):
        if line.split("#")[0].split()[:1] == ["127.0.1.1"]:
            lines[number] = re.sub(rf"(?i)(?<![\w-]){OLD_NAME}(?![\w-])", NAME, line)
            changed = changed or lines[number] != line
    if changed:
        write_system_file(hosts, "".join(lines).encode())
    system.run("systemctl", "try-restart", "avahi-daemon.service", check=False)   # tells the home network the new name
    say(f"• Der Pi heißt jetzt „{NAME}“ – im Heimnetz: http://{NAME}.local")
    return True


def finish_names(system: System, root: Path) -> bool:
    """The rest of a move from FlowThermPi: the app's user – its service must not run meanwhile – and the Pi's name,
    and Zigbee2MQTT's user if the move could not rename it. True if the app's user got its new name: its services have
    to be written anew."""
    if system.user_exists(f"{OLD_NAME}-zigbee") and not system.user_exists(ZIGBEE_USER):   # not done at the move
        system.run("systemctl", "stop", ZIGBEE_SERVICE, check=False)
        if rename_user(system, f"{OLD_NAME}-zigbee", ZIGBEE_USER, ZIGBEE_DATA):
            system.run("systemctl", "reset-failed", ZIGBEE_SERVICE, check=False)   # it could not start meanwhile
            restart_zigbee2mqtt(system)
    renamed = False
    if system.user_exists(OLD_NAME) and not system.user_exists(NAME):
        system.run("systemctl", "stop", NAME, check=False)   # usermod refuses while a program of the user runs
        renamed = rename_user(system, OLD_NAME, NAME, DATA_DIR)
        if not renamed:
            system.run("systemctl", "start", NAME, check=False)
    rename_host(system, root)
    return renamed


def schedule_finish(system: System) -> None:
    """The app's user and the Pi's name, half a minute after this update: in a service of its own (MOVE_UNIT) that
    first waits until the old update service is over."""
    system.run("systemctl", "reset-failed", f"{MOVE_UNIT}.service", check=False)
    try:
        system.run("systemd-run", f"--unit={MOVE_UNIT}", "--description=HoLiTherm – Umzug abschließen",
                   "--on-active=30", "--timer-property=AccuracySec=1s", "--collect",
                   sys.executable or "/usr/bin/python3", "-I", "-B", "-X", "utf8", f"{APP_DIR}/current/install.py",
                   "--finish-move")
    except CommandError as exc:
        say(f"  Hinweis: Den Rest des Umzugs macht das nächste Update ({first_line(exc.detail)}).")
        return
    say(f"• In einer halben Minute bekommen der Benutzer der App und der Pi ihre neuen Namen ({MOVE_UNIT})")


def finish_move(args: argparse.Namespace, system: System) -> None:
    """Run by MOVE_UNIT half a minute after an update from FlowThermPi: once the old update service is over, the app's
    user gets its new name – its services written anew, the app started again – and the Pi its own."""
    root = Path(args.root)
    for _ in range(450):   # the update is over within seconds – waits at most a quarter of an hour
        if not unit_running(system, OLD_UPDATE):
            break
        system.sleep(2)
    else:
        raise InstallError("Das alte Update läuft noch immer – den Rest des Umzugs macht das nächste Update.")
    with install_lock(root / APP_DIR.lstrip("/")):
        if finish_names(system, root):
            try:
                write_units(root, configured_port(root / UNIT.lstrip("/")) or DEFAULT_PORT, app_user(system))
                system.run("systemctl", "daemon-reload", check=False)
            finally:
                system.run("systemctl", "restart", NAME, check=False)
    say("✓ Umzug von FlowThermPi abgeschlossen.")


# ---------------------------------------------------------------------- commands
def check_host() -> None:
    if sys.platform != "linux":
        raise InstallError("Dieses Skript ist für den Raspberry Pi (Linux) gedacht.")
    if os.geteuid() != 0:
        raise InstallError("Bitte mit sudo starten:  … | sudo python3 -")
    if not os.path.isdir("/run/systemd/system"):
        raise InstallError("systemd fehlt – HoLiTherm braucht Raspberry Pi OS oder ein anderes Linux mit systemd.")


def install(args: argparse.Namespace, system: System) -> None:
    root = Path(args.root)
    app, data_dir, unit = root / APP_DIR.lstrip("/"), root / DATA_DIR.lstrip("/"), root / UNIT.lstrip("/")
    if args.commit and not COMMIT.fullmatch(args.commit):
        raise InstallError("--commit: 40 Zeichen 0-9/a-f erwartet.")
    moved = move_old_installation(system, root)   # before the lock: that lives in the folder that moves
    with install_lock(app):
        update = (app / "current").is_symlink()
        say(f"HoLiTherm – {'Update' if update else 'Einrichtung'}")

        with tempfile.TemporaryDirectory(prefix="holitherm-") as tmp:
            if args.source:
                src, commit = Path(args.source).expanduser().resolve(), args.commit
            else:
                src, commit = download(args.ref, Path(tmp))
            version = program_version(src)
            release = copy_release(src, app / "releases", version)
            write_release_info(release, version, commit, args.ref if commit or not args.source else None)
        say(f"• Programm HoLiTherm {version}{f' ({commit[:7]})' if commit else ''} nach {APP_DIR} kopiert")
        if update:
            backup_before_update(system, root)

        if not moved.get("later"):
            finish_names(system, root)   # the app's user and the Pi's name, if an earlier move left them
        if not system.user_exists(NAME) and not system.user_exists(OLD_NAME):
            system.run("useradd", "--system", "--user-group", "--home-dir", DATA_DIR, "--no-create-home",
                       "--shell", "/usr/sbin/nologin", NAME)
            say(f"• Benutzer „{NAME}“ für den Dienst angelegt")
        prepare_data(data_dir, system, args.import_dir)
        set_timezone(system, args.timezone)
        ensure_ssh_keygen(system)

        port = args.port or configured_port(unit) or moved.get("port") or DEFAULT_PORT
        running = system.ok("systemctl", "is-active", "--quiet", NAME)
        if system.live and not running and not port_free(port):
            shutil.rmtree(release)
            raise InstallError(f"Port {port} ist schon belegt (läuft dort ein anderer Webserver?). "
                               "Mit „--port 8080“ einen anderen Port wählen.")
        previous = switch_current(app, release)
        write_units(root, port, app_user(system))
        zigbee_changed = refresh_zigbee2mqtt_unit(root)   # Zigbee2MQTT's service, if it is set up …
        router_changed = refresh_router(system, root, release)   # … the Thread router, program and service …
        matter_changed = refresh_matter(system, root)     # … the Matter program's service …
        camera_changed = refresh_camera(root)             # … and the camera program's
        system.run("systemctl", "daemon-reload")
        system.run("systemctl", "enable", NAME)
        system.run("systemctl", "enable", "--now", f"{NAME}-update.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-wifi.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-remote.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-zigbee.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-logs.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-sicherung.path")
        system.run("systemctl", "enable", "--now", f"{NAME}-einspielen.path")
        if router_changed:   # right before the app: it counts the drop-outs it sees while it runs – this is none
            system.run("systemctl", "try-restart", "--no-block", ROUTER_SERVICE, check=False)
        if matter_changed:
            system.run("systemctl", "try-restart", "--no-block", MATTER_SERVICE, check=False)
        if camera_changed:
            system.run("systemctl", "try-restart", "--no-block", CAMERA_SERVICE, check=False)
        system.run("systemctl", "restart", NAME)
        if moved.get("zigbee"):      # Zigbee2MQTT ran under its old name: now under the new one
            system.run("systemctl", "enable", "--now", ZIGBEE_SERVICE, check=False)
        elif zigbee_changed:
            system.run("systemctl", "try-restart", ZIGBEE_SERVICE, check=False)

        if system.live:
            say("• Starte HoLiTherm …")
            if wait_until_up(port) is None:
                say(system.run("journalctl", "-u", NAME, "-n", "25", "--no-pager", check=False))
                if previous is not None:
                    switch_current(app, previous)
                    system.run("systemctl", "restart", NAME, check=False)
                    shutil.rmtree(release, ignore_errors=True)
                    raise InstallError("Die neue Version startet nicht – die vorherige läuft wieder (Meldungen oben).")
                raise InstallError("HoLiTherm startet nicht (Meldungen oben).")
        prune(app)
    if moved.get("later"):
        schedule_finish(system)

    suffix = "" if port == 80 else f":{port}"
    address = own_address()
    say("")
    say(f"✓ HoLiTherm {version} läuft.")
    say(f"  Öffnen im Heimnetz:  http://{socket.gethostname().split('.')[0]}.local{suffix}"
        + (f"   oder   http://{address}{suffix}" if address else ""))
    say("  Update später:       in der App unter Einrichtung › System › Update (nur freigegebene Versionen)")
    say(f"  Meldungen ansehen:   journalctl -u {NAME} -f   – oder in der App „Protokoll speichern“")


def update_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-update.service when the app has placed its request (button „Jetzt aktualisieren“).

    Installs the newest released version (freigeben.py): its signature is checked against the keys of the
    installed version, only a newer version is taken, exactly its commit is downloaded and every file
    compared, and the new version must still know the key of its release – then the installer of that
    version installs it. The request only says „please update“;
    what gets installed is decided here. Progress and result go to update-status.json for the app."""
    root = Path(args.root)
    app, data_dir = root / APP_DIR.lstrip("/"), root / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            os.unlink(UPDATE_REQUEST, dir_fd=folder)  # first: while it exists, the path unit starts us again
        except FileNotFoundError:
            say("Keine Update-Anfrage der App – nichts zu tun.")
            return
        before = release_info(app / "current")
        status = {"state": "running", "started": now_text(), "from": before.get("version"),
                  "from_commit": before.get("commit")}
        write_status(folder, UPDATE_STATUS, status, system)
        try:
            release = signed_release(app / "current")
            status.update(to=release["version"], commit=release["commit"])
            have = version_key(before.get("version"))
            if have is not None and version_key(release["version"]) <= have:
                status.update(state="done", message="Das ist schon die neueste freigegebene Version.")
                say("✓ Schon die neueste freigegebene Version – nichts zu tun.")
            else:
                with tempfile.TemporaryDirectory(prefix="holitherm-") as tmp:
                    src, commit = download(release["commit"], Path(tmp))
                    check_release_files(src, commit, release)
                    say(f"• Alle {len(release['files'])} Dateien passen zur Freigabe")
                    check_signer_stays(src, release)
                    run_new_installer(src, commit, args)
                status.update(state="done", message=f"Version {release['version']} ist installiert.")
        except InstallError as exc:
            status.update(state="failed", message=str(exc))
            raise
        finally:
            if status["state"] == "running":
                status.update(state="failed", message=f"Unerwarteter Fehler – Meldungen: journalctl -u {NAME}-update")
            status["finished"] = now_text()
            write_status(folder, UPDATE_STATUS, status, system)
    finally:
        os.close(folder)


def run_new_installer(src: Path, commit: str | None, args: argparse.Namespace) -> None:
    """The downloaded version installs itself: its installer may know more than this one."""
    if not (src / "install.py").is_file():
        raise InstallError("Die neue Version bringt kein install.py mit.")
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(src / "install.py"), "--source", str(src), "--ref", args.ref]
    if commit:
        cmd += ["--commit", commit]
    if args.root != "/":
        cmd += ["--root", args.root]
    try:
        res = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    except subprocess.TimeoutExpired as exc:
        raise InstallError("Das Update dauert ungewöhnlich lange und wurde abgebrochen.") from exc
    for text in (res.stdout, res.stderr):
        if text.strip():
            say(text.rstrip())
    if res.returncode != 0:
        reason = next((line.lstrip("✗ ").strip() for line in reversed(res.stdout.splitlines()) if line.startswith("✗")), "")
        raise InstallError(reason or f"Das Update ist fehlgeschlagen (Fehlercode {res.returncode}).")


# ---------------------------------------------------------------------- WLAN (Einrichtung › WLAN)
# The Pi is delivered for a network cable; the WLAN is set up in the app. The app may not change the
# network itself: it places {data}/wifi-request.json and holitherm-wifi.path runs „install.py --wifi“
# as root. Only three actions exist (scan, connect, forget); every value is checked here again, and
# NetworkManager is driven with argument lists, never through a shell. The password is handed to nmcli
# once („connection add“, a fraction of a second in its arguments) and never written to the status
# file or the log. A failed connection is removed again and the previous WLAN comes back.
def nm(system: System, *args: str, check: bool = True, redact: str = "") -> str:
    """nmcli with English, machine-readable output and UTF-8 network names."""
    return system.run("nmcli", *args, check=check, env={**os.environ, "LC_ALL": "C.UTF-8"}, redact=redact)


def nm_fields(line: str) -> list[str]:
    """One line of „nmcli -t“: fields split at „:“; a backslash keeps a following „:“ or backslash as it is."""
    fields, current, escaped = [], [], False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def nm_rows(text: str, count: int) -> list[list[str]]:
    return [(nm_fields(line) + [""] * count)[:count] for line in text.splitlines() if line.strip()]


def check_ssid(value) -> str:
    if (not isinstance(value, str) or not value or len(value.encode("utf-8")) > 32
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise InstallError("Der WLAN-Name ist ungültig (1 bis 32 Zeichen).")
    return value


def check_wifi_password(value) -> str:
    if value in (None, ""):
        return ""   # open network
    if not isinstance(value, str) or not (re.fullmatch(r"[\x20-\x7e]{8,63}", value) or re.fullmatch(r"[0-9a-fA-F]{64}", value)):
        raise InstallError("Das WLAN-Passwort muss 8 bis 63 Zeichen lang sein (ohne Umlaute).")
    return value


def wifi_request(text: str) -> dict:
    """The app's request, checked: nothing from it reaches nmcli unchecked."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise InstallError("Die WLAN-Anfrage der App ist unlesbar.") from exc
    if not isinstance(raw, dict) or raw.get("action") not in WIFI_ACTIONS:
        raise InstallError("Unbekannte WLAN-Anfrage.")
    request = {"action": raw["action"], "country": raw.get("country") or "DE"}
    if request["country"] not in WIFI_COUNTRIES:
        raise InstallError("Unbekanntes Land für das WLAN.")
    if raw["action"] in ("connect", "forget"):
        request["ssid"] = check_ssid(raw.get("ssid"))
    if raw["action"] == "connect":
        request["password"] = check_wifi_password(raw.get("password"))
        request["hidden"] = raw.get("hidden") is True
    return request


def request_id(text: str) -> str | None:
    try:
        rid = json.loads(text).get("id")
    except (ValueError, AttributeError):
        return None
    return rid if isinstance(rid, str) and re.fullmatch(r"[0-9a-f]{8,32}", rid) else None


def ipv4_addresses(system: System) -> dict[str, list[str]]:
    try:
        links = json.loads(system.run("ip", "-j", "-4", "addr", "show", check=False) or "[]")
    except ValueError:
        return {}
    result = {}
    for link in links if isinstance(links, list) else []:
        if isinstance(link, dict) and isinstance(link.get("ifname"), str):
            result[link["ifname"]] = [a["local"] for a in link.get("addr_info") or []
                                      if isinstance(a, dict) and a.get("family") == "inet" and isinstance(a.get("local"), str)]
    return result


def wifi_country(system: System) -> str | None:
    """WLAN country (regulatory domain); without one, Raspberry Pi OS keeps the WLAN switched off."""
    found = re.search(r"^country ([A-Z0-9]{2}):", system.run("iw", "reg", "get", check=False), re.M)
    return found.group(1) if found and found.group(1) not in ("00", "99") else None


def wifi_profiles(system: System) -> list[dict]:
    """Saved WLAN connections: uuid, name, ssid."""
    profiles = []
    for uuid, kind, name in nm_rows(nm(system, "-t", "-f", "UUID,TYPE,NAME", "connection", "show"), 3):
        if kind in ("802-11-wireless", "wifi") and uuid:
            fields = nm_fields(nm(system, "-t", "-f", "802-11-wireless.ssid", "connection", "show", "uuid", uuid,
                                  check=False).strip())
            profiles.append({"uuid": uuid, "name": name, "ssid": ":".join(fields[1:])})
    return profiles


def active_wifi(system: System, device: str) -> str | None:
    """uuid of the connection active on the WLAN adapter."""
    for uuid, kind, dev in nm_rows(nm(system, "-t", "-f", "UUID,TYPE,DEVICE", "connection", "show", "--active"), 3):
        if dev == device and kind in ("802-11-wireless", "wifi"):
            return uuid
    return None


def wifi_state(system: System) -> dict:
    """Cable and WLAN as NetworkManager sees them, with IPv4 addresses and the WLAN country."""
    try:
        rows = nm_rows(nm(system, "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"), 4)
    except InstallError as exc:
        raise InstallError("NetworkManager antwortet nicht – das WLAN lässt sich auf diesem Gerät nicht einrichten.") from exc
    addresses = ipv4_addresses(system)
    interfaces = []
    for device, kind, state, connection in rows:
        if kind not in ("ethernet", "wifi"):
            continue
        entry = {"name": device, "type": kind, "state": state, "ipv4": addresses.get(device, [])}
        if kind == "wifi" and state.startswith("connected"):
            for in_use, ssid, signal in nm_rows(nm(system, "-t", "-f", "IN-USE,SSID,SIGNAL", "device", "wifi", "list",
                                                   "ifname", device, "--rescan", "no", check=False), 3):
                if in_use == "*":
                    entry.update(ssid=ssid, signal=int(signal) if signal.isdigit() else None)
                    break
            else:
                entry["ssid"] = next((p["ssid"] for p in wifi_profiles(system) if p["name"] == connection), connection)
        interfaces.append(entry)
    return {"interfaces": interfaces, "country": wifi_country(system)}


def wifi_power_on(system: System, country: str, state: dict) -> None:
    """Set the country if none is set yet (then Raspberry Pi OS switches the WLAN on) and unblock the radio."""
    if not state["country"]:
        try:   # raspi-config also keeps the country for the next start
            system.run("raspi-config", "nonint", "do_wifi_country", country)
        except InstallError:
            system.run("iw", "reg", "set", country, check=False)
        state["country"] = country
        say(f"• WLAN-Land auf {country} gestellt")
    system.run("rfkill", "unblock", "wifi", check=False)
    nm(system, "radio", "wifi", "on", check=False)


def wifi_scan(system: System, device: str, rescan: bool = True) -> list[dict]:
    """Networks in range, the strongest access point per name; hidden networks (no name) are left out.
    rescan=False: what NetworkManager saw last – quick, but possibly incomplete."""
    text, error = None, None
    for attempt in range(6 if rescan else 1):   # right after switching on, the adapter needs a few seconds
        if attempt:
            system.sleep(2)
        try:
            text = nm(system, "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                      "ifname", device, "--rescan", "yes" if rescan else "no")
        except InstallError as exc:
            error = exc
            continue
        if text or attempt or not rescan:   # an empty first list: the adapter has only just woken up
            break
    if text is None:
        raise InstallError("Das WLAN des Pi ist noch nicht bereit – bitte gleich noch einmal suchen.") from error
    best: dict[str, dict] = {}
    for in_use, ssid, signal, security in nm_rows(text, 4):
        if not ssid:
            continue
        security = "" if security.strip() in ("", "--") else security.strip()
        entry = {"ssid": ssid, "signal": int(signal) if signal.isdigit() else 0, "security": security,
                 "active": in_use == "*", "enterprise": "802.1X" in security}
        old = best.get(ssid)
        if old is None or entry["signal"] > old["signal"]:
            entry["active"] = entry["active"] or bool(old and old["active"])
            best[ssid] = entry
        elif entry["active"]:
            old["active"] = True
    saved = {p["ssid"] for p in wifi_profiles(system)}
    for entry in best.values():
        entry["saved"] = entry["ssid"] in saved
    return sorted(best.values(), key=lambda e: (not e["active"], -e["signal"], e["ssid"].lower()))[:40]


def wifi_reason(detail: str, ssid: str) -> str:
    """nmcli's error in words for the app."""
    text = detail.lower()
    if "secrets were required" in text or "802-11-wireless-security" in text or "psk" in text:
        return "Das Passwort passt nicht. Bitte noch einmal eingeben (auf Groß- und Kleinschreibung achten)."
    if re.search(r"no network with ssid|not (be )?found", text):
        return f"Das WLAN „{ssid}“ ist nicht in Reichweite."
    if "ip configuration" in text or "dhcp" in text:
        return f"Mit „{ssid}“ verbunden, aber keine Adresse vom Router bekommen."
    if "timeout" in text or "timed out" in text:
        return f"„{ssid}“ antwortet nicht – Passwort falsch oder der Pi zu weit weg?"
    first = (detail.strip().splitlines() or [""])[0].removeprefix("Error:").strip()[:160]
    return f"Verbinden hat nicht geklappt ({first or 'unbekannter Fehler'})."


def wifi_connect(system: System, request: dict, device: str) -> None:
    ssid, password = request["ssid"], request["password"]
    try:
        networks = {n["ssid"]: n for n in wifi_scan(system, device, rescan=False)}
    except InstallError:   # the WLAN was only just switched on
        networks = {}
    if ssid not in networks and not request["hidden"]:
        networks = {n["ssid"]: n for n in wifi_scan(system, device)}
    network = networks.get(ssid)
    if network is None and not request["hidden"]:
        raise InstallError(f"Das WLAN „{ssid}“ ist nicht in Reichweite.")
    if network and network["enterprise"]:
        raise InstallError("Firmen-WLAN mit eigener Anmeldung (802.1X) lässt sich hier nicht einrichten.")
    secured = bool(network["security"]) if network else bool(password)
    if secured and not password:
        raise InstallError(f"Für „{ssid}“ fehlt das Passwort.")
    wpa3_only = bool(network) and "WPA3" in network["security"] and not re.search(r"WPA[12]", network["security"])
    profiles, previous = wifi_profiles(system), active_wifi(system, device)
    args = ["connection", "add", "type", "wifi", "ifname", device, "con-name", f"{WIFI_PROFILE} {ssid}",
            "802-11-wireless.ssid", ssid, "connection.autoconnect", "yes", "connection.autoconnect-priority", "10"]
    if request["hidden"]:
        args += ["802-11-wireless.hidden", "yes"]
    if secured:
        args += ["802-11-wireless-security.key-mgmt", "sae" if wpa3_only else "wpa-psk",
                 "802-11-wireless-security.psk", password]
    try:
        added = nm(system, *args, redact=password)
    except CommandError as exc:
        raise InstallError(wifi_reason(exc.detail, ssid)) from None
    found = re.search(r"\(([0-9a-fA-F-]{36})\)", added)
    if not found:
        raise InstallError("NetworkManager hat die neue Verbindung nicht bestätigt.")
    uuid = found.group(1)
    say(f"• Verbinde mit „{ssid}“ …")
    try:
        nm(system, "--wait", "45", "connection", "up", "uuid", uuid)
    except CommandError as exc:
        nm(system, "connection", "delete", "uuid", uuid, check=False)
        if previous:   # back to the WLAN that worked before
            nm(system, "--wait", "30", "connection", "up", "uuid", previous, check=False)
        raise InstallError(wifi_reason(exc.detail, ssid)) from None
    for profile in profiles:   # older entries for this network are outdated now (e.g. old password)
        if profile["ssid"] == ssid and profile["uuid"] != uuid:
            nm(system, "connection", "delete", "uuid", profile["uuid"], check=False)


def wifi_forget(system: System, ssid: str) -> int:
    removed = 0
    for profile in wifi_profiles(system):
        if profile["ssid"] == ssid:
            nm(system, "connection", "delete", "uuid", profile["uuid"], check=False)
            removed += 1
    return removed


def wifi_only_link(state: dict, ssid: str) -> bool:
    """The Pi is in this WLAN and no cable is in: forgetting it would cut the Pi off – also for remote access
    (Tailscale and the like run over that WLAN, too)."""
    up = [i for i in state["interfaces"] if i["state"].startswith("connected")]
    return not any(i["type"] == "ethernet" for i in up) and any(i["type"] == "wifi" and i.get("ssid") == ssid for i in up)


def run_wifi(system: System, request: dict, status: dict) -> None:
    state = wifi_state(system)
    device = next((i["name"] for i in state["interfaces"] if i["type"] == "wifi"), None)
    if device is None:
        raise InstallError("Dieses Gerät hat keinen WLAN-Adapter, den NetworkManager verwaltet.")
    ssid = request.get("ssid")
    if request["action"] == "scan":
        wifi_power_on(system, request["country"], state)
        status["networks"] = wifi_scan(system, device)
    elif request["action"] == "connect":
        wifi_power_on(system, request["country"], state)
        wifi_connect(system, request, device)
        status["message"] = f"Verbunden mit „{ssid}“."
    else:
        if wifi_only_link(state, ssid):
            raise InstallError(WIFI_ONLY_LINK.format(ssid=ssid))
        removed = wifi_forget(system, ssid)
        status["message"] = f"„{ssid}“ ist vergessen." if removed else f"„{ssid}“ war nicht gespeichert."
    say(f"✓ {status.get('message') or 'WLAN-Netze gesucht.'}")


def wifi_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-wifi.service when the app has placed a WLAN request. The result goes to
    wifi-status.json, together with the state of cable and WLAN afterwards."""
    data_dir = Path(args.root) / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, WIFI_REQUEST)
        finally:
            try:
                os.unlink(WIFI_REQUEST, dir_fd=folder)   # at once: it may hold a password, and the path unit restarts us
            except FileNotFoundError:
                pass
        if text is None:
            say("Keine WLAN-Anfrage der App – nichts zu tun.")
            return
        status = {"id": request_id(text), "action": None, "state": "running", "at": now_text()}
        try:
            request = wifi_request(text)
            status["action"] = request["action"]
            if request["action"] == "connect":   # takes up to a minute: the app shows „verbinde …“
                status["ssid"] = request["ssid"]
                write_status(folder, WIFI_STATUS, status, system)
            run_wifi(system, request, status)
            status["state"] = "done"
        except InstallError as exc:   # reported to the app; not an error of the service itself
            status.update(state="failed", message=str(exc))
            say(f"✗ {exc}")
        try:   # how things are now; for the app's list also the networks NetworkManager sees
            status["net"] = wifi_state(system)
            wifi = next((i for i in status["net"]["interfaces"] if i["type"] == "wifi"), None)
            if "networks" not in status and wifi and status["net"]["country"]:
                status["networks"] = wifi_scan(system, wifi["name"], rescan=False)
        except InstallError:
            pass
        status["at"] = now_text()
        write_status(folder, WIFI_STATUS, status, system)
    finally:
        os.close(folder)


# ---------------------------------------------------------------------- Fernwartung (Einrichtung › Fernwartung)
# Remote maintenance with Tailscale: the Pi joins the private network ("tailnet") of whoever signs it in, and
# from there the app can be opened from afar. The app places {data}/remote-request.json with nothing but one of
# REMOTE_ACTIONS, and holitherm-remote.path runs „install.py --remote“ as root. Tailscale is installed only when
# „up“ asks for it, from Tailscale's own signed package archive; it then keeps itself up to date (auto-update).
# The name in the tailnet is decided here (holitherm-<device number>), never by the app. Signing in works with
# a login link that the app shows as a QR code: whoever completes it decides whose tailnet the Pi joins. The Pi
# asks for REMOTE_TAG when it signs in, so nobody has to tag it by hand – and a device tagged at its first login
# keeps its key without expiry. The tailnet must name owners for that tag (README, „Tailscale-Netz einrichten“).
def device_number(root: Path) -> str | None:
    """Eight hex digits that tell this Pi from others: the end of its serial number, part of its name in Tailscale.
    The same as heizapp.remote.device_number (the app shows it, e.g. for a sticker on the Pi)."""
    serial = ""
    try:
        serial = (root / "sys/firmware/devicetree/base/serial-number").read_bytes().decode("ascii", "replace")
    except OSError:
        pass
    if not serial.strip("\x00 \t\n"):
        try:
            found = re.search(r"^Serial\s*:\s*(\S+)\s*$", (root / "proc/cpuinfo").read_text(encoding="ascii", errors="replace"), re.M)
            serial = found.group(1) if found else ""
        except OSError:
            pass
    serial = serial.strip("\x00 \t\n").lower()
    if re.fullmatch(r"[0-9a-f]{8,}", serial) and int(serial, 16):
        return serial[-8:]
    try:   # not a Raspberry Pi: derived from the machine id (which itself should not be shown)
        machine = (root / "etc/machine-id").read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return hashlib.sha256(f"holitherm:{machine}".encode()).hexdigest()[:8] if re.fullmatch(r"[0-9a-f]{32}", machine) else None


def remote_name(root: Path) -> str:
    number = device_number(root)
    return f"{NAME}-{number}" if number else NAME


def remote_request(text: str) -> str:
    """The app's request, checked: only the action counts, nothing else in it is used."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise InstallError("Die Anfrage der App zur Fernwartung ist unlesbar.") from exc
    if not isinstance(raw, dict) or raw.get("action") not in REMOTE_ACTIONS:
        raise InstallError("Unbekannte Anfrage zur Fernwartung.")
    return raw["action"]


def first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")[:200]


def json_objects(text: str) -> list[dict]:
    """The JSON objects in text, one after the other („tailscale up --json“ prints them as they come)."""
    decoder, found, pos = json.JSONDecoder(), [], 0
    while (pos := text.find("{", pos)) >= 0:
        try:
            item, pos = decoder.raw_decode(text, pos)
        except ValueError:
            pos += 1
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def tailscale(system: System, *args: str, timeout: float = 60) -> tuple[int, str, str]:
    return system.call("tailscale", *args, timeout=timeout)


def tailscale_state(system: System) -> dict:
    """Tailscale as „tailscale status --json“ reports it – only what the app shows."""
    try:
        code, out, err = tailscale(system, "status", "--json", timeout=30)
    except ProgramMissing:
        return {"installed": False}
    raw = None
    if code == 0:
        try:
            raw = json.loads(out)
        except ValueError:
            pass
    if not isinstance(raw, dict):   # e.g. „failed to connect to local tailscaled“
        return {"installed": True, "daemon": False, "problem": first_line(err or out) or f"Fehlercode {code}"}

    def obj(value) -> dict:
        return value if isinstance(value, dict) else {}

    def text(value) -> str | None:
        return value if isinstance(value, str) and value else None

    me, tailnet = obj(raw.get("Self")), obj(raw.get("CurrentTailnet"))
    user = obj(obj(raw.get("User")).get(str(me.get("UserID"))))
    ips = me.get("TailscaleIPs") or raw.get("TailscaleIPs")
    return {"installed": True, "daemon": True, "state": text(raw.get("BackendState")),
            "version": (text(raw.get("Version")) or "").split("-")[0] or None,
            "auth_url": text(raw.get("AuthURL")), "host_name": text(me.get("HostName")),
            "dns_name": (text(me.get("DNSName")) or "").rstrip(".") or None,
            "ips": [ip for ip in ips if isinstance(ip, str)] if isinstance(ips, list) else [],
            "key_expiry": text(me.get("KeyExpiry")),
            "tags": [t for t in me.get("Tags") or [] if isinstance(t, str)] if isinstance(me.get("Tags"), list) else [],
            "tailnet": text(tailnet.get("Name")), "magic_dns": tailnet.get("MagicDNSEnabled") is True,
            "user": text(user.get("LoginName"))}


def tailscale_wait(system: System, done, seconds: int) -> dict:
    """Ask Tailscale once a second until done(state) or the time is up."""
    state = tailscale_state(system)
    for _ in range(seconds):
        if done(state):
            break
        system.sleep(1)
        state = tailscale_state(system)
    return state


def os_release(root: Path) -> dict:
    for name in ("etc/os-release", "usr/lib/os-release"):
        try:
            text = (root / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        info = {}
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if sep and re.fullmatch(r"[A-Z_]+", key):
                info[key] = value.strip().strip("\"'")
        return info
    return {}


def fetch(url: str, missing: str, limit: int = 1 << 16, headers: dict | None = None) -> bytes:
    """A small file over HTTPS (checked against the system's certificates)."""
    error: Exception | None = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=30) as res:
                data = res.read(limit + 1)
            if len(data) > limit:
                raise InstallError(f"{url} ist unerwartet groß – abgebrochen.")
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise InstallError(missing) from exc
            if exc.code in (403, 429):
                raise InstallError(f"{urllib.parse.urlsplit(url).hostname} lässt gerade keine weitere Abfrage zu – "
                                   "bitte in einer Stunde noch einmal versuchen.") from exc
            error = exc
        except (urllib.error.URLError, OSError) as exc:
            error = exc
        time.sleep(3 * attempt)
    raise InstallError(f"Download von {url} fehlgeschlagen ({error}). Hat der Pi Internet?")


def write_system_file(path: Path, data: bytes, mode: int = 0o644) -> None:
    """A file of the system (root's own folder; 0644, a program 0755), replaced in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.chmod(tmp, mode)
        settle(tmp)
        os.replace(tmp, path)
        settle(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def apt_reason(detail: str) -> str:
    errors = [line.strip() for line in detail.splitlines() if line.startswith("E:")]
    return (errors[0] if errors else first_line(detail) or "unbekannter Fehler")[:200]


def install_tailscale(system: System, root: Path) -> None:
    """Tailscale from its own package archive – what Tailscale's installer does, without running a script from the web.
    Only the signing key is downloaded; the archive's address is fixed here."""
    info = os_release(root)
    distro, codename = info.get("ID", ""), info.get("VERSION_CODENAME", "")
    if distro not in ("debian", "raspbian") or not re.fullmatch(r"[a-z]{3,20}", codename):
        raise InstallError("Tailscale lässt sich hier nur unter Raspberry Pi OS oder Debian einrichten.")
    say(f"• Lade den Schlüssel von Tailscales Paketarchiv ({distro} {codename}) …")
    key = fetch(f"{TAILSCALE_PACKAGES}/{distro}/{codename}.noarmor.gpg",
                missing=f"Für {distro} „{codename}“ bietet Tailscale (noch) keine Pakete an.")
    if len(key) < 100 or not key[0] & 0x80:   # an OpenPGP key starts with a packet tag – not e.g. a web page
        raise InstallError("Der Schlüssel von Tailscales Paketarchiv sieht nicht richtig aus – abgebrochen.")
    write_system_file(root / TAILSCALE_KEYRING.lstrip("/"), key)
    write_system_file(root / TAILSCALE_SOURCE.lstrip("/"), TAILSCALE_SOURCE_TEMPLATE.format(
        keyring=TAILSCALE_KEYRING, packages=TAILSCALE_PACKAGES, distro=distro, codename=codename).encode())
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C.UTF-8"}
    apt = ("apt-get", "-o", "DPkg::Lock::Timeout=300")   # waits if the system is installing updates right now
    say("• Lade die Paketlisten …")
    system.run(*apt, "update", check=False, env=env)     # a broken other archive must not stop us
    say("• Installiere Tailscale …")
    try:
        system.run(*apt, "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                   "install", "-y", "tailscale", "tailscale-archive-keyring", env=env)
    except CommandError as exc:
        raise InstallError(f"Tailscale ließ sich nicht installieren ({apt_reason(exc.detail)}).") from None
    system.run("systemctl", "enable", "--now", "tailscaled", check=False)


def tailscale_login(system: System, hostname: str) -> dict:
    """„tailscale up“ with this Pi's settings. Returns what it printed – the login link and its QR code when the Pi
    still has to be signed in. It waits only a few seconds: the login goes on in tailscaled, and the app follows it."""
    settings = (f"--hostname={hostname}", "--accept-dns=false", f"--advertise-tags={REMOTE_TAG}")
    code, out, err = tailscale(system, "up", "--json", "--qr", f"--timeout={TAILSCALE_LOGIN_WAIT}s", *settings,
                               timeout=TAILSCALE_LOGIN_WAIT + 60)
    found: dict = {}
    for item in json_objects(out):
        found.update({key: value for key, value in item.items() if isinstance(value, str) and value})
    if code != 0 and not found.get("AuthURL") and "timeout waiting" not in err + out:
        reason = found.get("Error") or first_line(err or out) or f"Fehlercode {code}"
        if "non-default" in reason:   # someone changed Tailscale's settings by hand: „up“ wants them all repeated
            reason = (f"Auf dem Pi wurden Einstellungen von Tailscale von Hand geändert. Bitte dort per SSH anmelden: "
                      f"sudo tailscale up {' '.join(settings)} – und die eigenen Einstellungen dazu")
        raise InstallError(f"Tailscale ließ sich nicht verbinden: {reason}")
    return found


def remote_up(system: System, root: Path, status: dict, report, setup: bool = True) -> None:
    """„up“ (Einrichtung): install Tailscale if needed, switch it on, sign the Pi in if needed. setup=False is „on“,
    the residents' Fernhilfe: it only switches on what is set up – it never installs anything or opens a login."""
    state = tailscale_state(system)
    if not state["installed"]:
        if not setup:
            raise InstallError("Die Fernwartung ist auf diesem Pi noch nicht eingerichtet.")
        status["phase"] = "installing"
        report()
        install_tailscale(system, root)
        state = tailscale_state(system)
        if not state["installed"]:
            raise InstallError("Tailscale ist nach der Installation nicht zu finden.")
    status["phase"] = "connecting"
    report()
    if not state.get("daemon"):
        system.run("systemctl", "enable", "--now", "tailscaled", check=False)
        state = tailscale_wait(system, lambda s: s.get("daemon"), 20)
        if not state.get("daemon"):
            raise InstallError(f"Tailscale startet nicht ({state.get('problem') or 'keine Antwort'}).")
    if state.get("state") == "Stopped":   # signed in, only switched off: on again – every setting stays as it is
        code, _, _ = tailscale(system, "up", timeout=60)
        if code == 0:
            state = tailscale_wait(system, lambda s: s.get("state") in ("Running", "NeedsLogin", "NeedsMachineAuth"), 20)
    if state.get("state") not in ("Running", "Starting", "NeedsMachineAuth"):
        if not setup:
            raise InstallError("Der Pi ist bei Tailscale nicht angemeldet. Neu anmelden lässt er sich in der "
                               "Einrichtung › Fernwartung.")
        hostname = remote_name(root)
        say(f"• Melde den Pi als „{hostname}“ bei Tailscale an …")
        printed = tailscale_login(system, hostname)
        state = tailscale_wait(system, lambda s: s.get("state") in ("Running", "NeedsMachineAuth") or bool(s.get("auth_url")), 30)
        if state.get("state") == "NeedsLogin" and state.get("auth_url"):
            # this run's own login: „tailscale up“ with settings starts tailscaled's login afresh, so a link that was
            # open before (e.g. from „tailscale up“ by hand, with the plain name) is gone. The app shows only this one.
            status["login_url"] = state["auth_url"]
            if state["auth_url"] == printed.get("AuthURL") and printed.get("QR"):
                status["qr"] = printed["QR"]
        if state.get("state") == "NeedsLogin" and not state.get("auth_url"):
            raise InstallError("Tailscale hat keinen Anmelde-Link geschickt. Hat der Pi Internet? Bitte gleich noch einmal versuchen.")
    if setup:
        code, out, err = tailscale(system, "set", "--auto-update=true", timeout=30)   # Tailscale keeps itself up to date
        status["auto_update"] = code == 0
        if code:
            say(f"  Automatische Updates von Tailscale ließen sich nicht einschalten: {first_line(err or out)}")
    status["message"] = {"Running": "Die Fernwartung ist an.",
                         "NeedsLogin": "Bitte den Pi jetzt bei Tailscale anmelden.",
                         "NeedsMachineAuth": "Der Pi wartet auf die Freigabe in der Tailscale-Verwaltung."}.get(
        state.get("state"), "Tailscale verbindet sich noch – bitte gleich noch einmal nachsehen.")


def run_remote(system: System, root: Path, action: str, status: dict, report) -> None:
    if action in ("up", "on"):
        remote_up(system, root, status, report, setup=action == "up")
        say(f"✓ {status['message']}")
        return
    state = tailscale_state(system)
    if action == "status" or not state.get("daemon"):
        return
    if action == "down":
        code, out, err = tailscale(system, "down", timeout=60)
        if code and tailscale_state(system).get("state") in ("Running", "Starting"):
            raise InstallError(f"Ausschalten hat nicht geklappt: {first_line(err or out) or f'Fehlercode {code}'}")
        status["message"] = "Die Fernwartung ist aus."
    else:   # logout – also ends a login that is still open; afterwards nothing comes up again by itself
        code, out, err = tailscale(system, "logout", timeout=60)
        tailscale(system, "down", timeout=60)
        state = tailscale_state(system)
        if state.get("auth_url"):   # a login nobody finished: „logout“ leaves it open (tailscaled has no key yet to log
            system.run("systemctl", "restart", "tailscaled", check=False)   # out) – it lives only in memory
            state = tailscale_wait(system, lambda s: s.get("daemon") and not s.get("auth_url"), 20)
        if state.get("state") in ("Running", "Starting", "Stopped") or state.get("auth_url"):
            why = "die Anmeldung ist noch offen" if state.get("auth_url") else first_line(err or out) or "Tailscale ist noch angemeldet"
            raise InstallError(f"Abmelden hat nicht geklappt: {why}")
        status["message"] = "Der Pi ist bei Tailscale abgemeldet."
    say(f"✓ {status['message']}")


def remote_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-remote.service when the app has placed a request. The result goes to remote-status.json,
    always with Tailscale's state afterwards."""
    root = Path(args.root)
    data_dir = root / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, REMOTE_REQUEST)
        finally:
            try:
                os.unlink(REMOTE_REQUEST, dir_fd=folder)   # first: while it exists, the path unit starts us again
            except FileNotFoundError:
                pass
        if text is None:
            say("Keine Anfrage der App zur Fernwartung – nichts zu tun.")
            return
        status = {"id": request_id(text), "action": None, "state": "running", "phase": None, "at": now_text(),
                  "device": device_number(root)}

        def report() -> None:
            status["at"] = now_text()
            write_status(folder, REMOTE_STATUS, status, system)

        try:
            status["action"] = remote_request(text)
            run_remote(system, root, status["action"], status, report)
            status["state"] = "done"
        except InstallError as exc:   # reported to the app; not an error of the service itself
            status.update(state="failed", message=str(exc))
            say(f"✗ {exc}")
        status["phase"] = None
        status["tailscale"] = tailscale_state(system)
        report()
    finally:
        os.close(folder)


# ---------------------------------------------------------------------- Zigbee (Einrichtung › Zigbee)
# SONOFF's Zigbee thermostats need three extra programs on the Pi: Mosquitto (passes the messages between Zigbee2MQTT
# and the app; from Debian's own archive), Node.js and Zigbee2MQTT (which talks to the Zigbee USB stick). The app
# places {data}/zigbee-request.json with nothing but one of ZIGBEE_ACTIONS, and holitherm-zigbee.path runs
# „install.py --zigbee“ as root. What gets installed is fixed in ZIGBEE_PARTS for each version of HoLiTherm – the app
# cannot choose – and every download is checked: Node.js and pnpm against their checksums, Zigbee2MQTT against its Git
# commit, its building blocks against the checksums in its own lockfile (pnpm install --frozen-lockfile). Zigbee2MQTT
# is built (and later run) by its own user, never by root. Mosquitto listens only on this Pi and only with a password
# – one for the app, one for Zigbee2MQTT, made anew at every installation and never shown or logged. Zigbee2MQTT itself
# runs only once it is set up („Zigbee einrichten“, with the stick plugged in): the app names the radio channel and the
# stick, nothing else – the settings and the service come from the templates here, the network key from Zigbee2MQTT.
def zigbee_request(text: str) -> dict:
    """The app's request, checked: the action – for „setup“ also the radio channel and the stick, for „thread“ the
    stick –, nothing else."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise InstallError("Die Anfrage der App zu Zigbee ist unlesbar.") from exc
    if not isinstance(raw, dict) or raw.get("action") not in ZIGBEE_ACTIONS:
        raise InstallError("Unbekannte Anfrage zu Zigbee.")
    request = {"action": raw["action"]}
    if raw["action"] == "setup":
        channel, port = raw.get("channel"), raw.get("port")
        if isinstance(channel, bool) or not isinstance(channel, int) or channel not in ZIGBEE_CHANNELS:
            raise InstallError("Bitte einen Funkkanal von 11 bis 26 wählen.")
        if port is not None and not (isinstance(port, str) and re.fullmatch(r"[\w.:+-]{1,200}", port)):
            raise InstallError("Unbekannter Zigbee-Stick.")
        request.update(channel=channel, port=port)
    elif raw["action"] == "thread":   # the stick to become the Thread stick – install.py checks it is not Zigbee's
        port = raw.get("port")
        if not (isinstance(port, str) and re.fullmatch(r"[\w.:+-]{1,200}", port)):
            raise InstallError("Unbekannter Stick.")
        request["port"] = port
    return request


def apt_env() -> dict:
    return {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C.UTF-8"}


def debian_arch(system: System) -> str:
    """The system's own architecture (arm64 for Raspberry Pi OS 64-bit) – not the kernel's: a Pi 4 with the 32-bit
    system runs a 64-bit kernel, and the Node.js for arm64 would not run there."""
    return system.run("dpkg", "--print-architecture", check=False).strip()


def package_version(system: System, package: str) -> str | None:
    """Version of an installed Debian package; None if it is not installed."""
    found = re.fullmatch(r"install ok installed (\S+)",
                         system.run("dpkg-query", "-W", "-f=${Status} ${Version}", package, check=False).strip())
    return found.group(1) if found else None


def serial_ports(root: Path) -> list[dict]:
    """USB devices with a serial port, under their lasting names (/dev/serial/by-id) – the Zigbee stick is one."""
    folder = root / "dev/serial/by-id"
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    ports = []
    for name in names:
        if len(ports) == 8 or not re.fullmatch(r"[\w.:+-]{1,200}", name):
            continue
        try:
            device = os.path.basename(os.readlink(folder / name))
        except OSError:
            device = ""
        ports.append({"id": name, "device": device if re.fullmatch(r"tty\w{1,20}", device) else None})
    return ports


def free_mb(path: Path) -> int | None:
    """Free space where path is (or would be), in MB."""
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        return shutil.disk_usage(path).free >> 20
    except OSError:
        return None


def zigbee_info(base: Path) -> dict:
    """What earlier installations noted in ZIGBEE_DIR (root's own folder)."""
    try:
        info = json.loads((base / ZIGBEE_INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def write_zigbee_info(base: Path, info: dict) -> None:
    write_system_file(base / ZIGBEE_INFO, (json.dumps(info, indent=1) + "\n").encode())


def zigbee_state(system: System, root: Path, folder: int | None = None) -> dict:
    """What the app shows: the programs and their versions, Mosquitto, Zigbee2MQTT's service and network, the USB
    devices, the Thread stick. folder: the app's data folder – with it, the service's messages go out without the
    secrets root knows."""
    base = root / ZIGBEE_DIR.lstrip("/")
    info, arch = zigbee_info(base), debian_arch(system)
    return {"arch": arch or None, "arch_ok": arch in NODE_ARCH, "free_mb": free_mb(base),
            "installed": {part: info.get(part) for part in ZIGBEE_PARTS}, "complete": info.get("complete") is True,
            "wanted": {part: value["version"] for part, value in ZIGBEE_PARTS.items()},
            "mosquitto": {"version": package_version(system, "mosquitto"),
                          "active": system.ok("systemctl", "is-active", "--quiet", "mosquitto")},
            "service": zigbee2mqtt_state(system, root, folder), "network": zigbee_network(root),
            "ports": serial_ports(root), "stick_firmware": stick_firmware_view(root),
            "thread": thread_view(system, root, folder), "matter": matter_view(system, root, folder),
            "camera": camera_view(system, root, folder)}


def zigbee2mqtt_state(system: System, root: Path, folder: int | None) -> dict:
    return service_state(system, root, folder, ZIGBEE_SERVICE, ZIGBEE_SERVICE_UNIT)


def service_state(system: System, root: Path, folder: int | None, service: str, unit: str) -> dict:
    """A service (Zigbee2MQTT, the Thread router) as systemd sees it – and while it does not run although it should, its
    last messages."""
    present = (root / unit.lstrip("/")).exists()
    props: dict[str, str] = {}
    if present:
        for line in system.run("systemctl", "show", service, "-p", "ActiveState", "-p", "SubState", "-p",
                               "UnitFileState", "-p", "NRestarts", check=False).splitlines():
            key, _, value = line.partition("=")
            props[key.strip()] = value.strip()
    restarts = props.get("NRestarts", "")
    state = {"present": present, "enabled": props.get("UnitFileState") == "enabled",
             "active": props.get("ActiveState") == "active",
             "failed": props.get("ActiveState") == "failed" or props.get("SubState") == "auto-restart",
             "restarts": int(restarts) if restarts.isdigit() else 0, "log": None}
    if present and (state["failed"] or (state["enabled"] and not state["active"])):
        state["log"] = service_log(system, root, folder, service) or None
    return state


def service_log(system: System, root: Path, folder: int | None, service: str) -> str:
    """The service's last messages, without colours and without the secrets root knows."""
    text = system.run("journalctl", "-u", service, "-n", "40", "--no-pager", "-o", "cat", check=False)
    known = known_secrets(root, folder) if folder is not None else router_secrets(root)
    return scrub(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text), known).strip()[-4000:]


def zigbee_data(root: Path, system: System | None = None) -> int | None:
    """Zigbee2MQTT's data folder, opened without following a link – it belongs to ZIGBEE_USER, so nothing in it is
    trusted. With system: created if missing (0700, owned by ZIGBEE_USER); without: None if it is missing."""
    data = root / ZIGBEE_DATA.lstrip("/")
    if system is not None:
        data.parent.mkdir(parents=True, exist_ok=True)
        return open_folder(data, system, user=ZIGBEE_USER, mode=0o700)
    try:
        return os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None


def zigbee_config(folder: int) -> dict | None:
    """What HoLiTherm needs from configuration.yaml – radio channel, stick, network key –, read line by line: we and
    Zigbee2MQTT write it in YAML's block style. None if there is none."""
    text = read_private(folder, ZIGBEE_CONFIG)
    if text is None:
        return None
    found: dict = {"channel": None, "port": None, "network_key": None}
    section = key = None
    for line in text.splitlines():
        content = line.strip()
        if not content or content.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            section, key = content.split(":", 1)[0], None
        elif indent == 2:
            key, _, value = (part.strip() for part in content.partition(":"))
            if section == "advanced" and key == "channel" and value.isdigit():
                found["channel"] = int(value)
            elif section == "serial" and key == "port":
                found["port"] = value.strip("'\"") or None
            elif section == "advanced" and key == "network_key" and value.startswith("["):
                found["network_key"] = [int(n) for n in re.findall(r"\d+", value)]
        elif section == "advanced" and key == "network_key" and (number := re.fullmatch(r"-\s*(\d{1,3})", content)):
            found["network_key"] = (found["network_key"] or []) + [int(number.group(1))]
    key = found["network_key"]
    if key is not None and (len(key) != 16 or any(n > 255 for n in key)):
        found["network_key"] = None
    return found


def zigbee_devices(folder: int) -> int:
    """How many devices Zigbee2MQTT has paired – database.db holds one JSON object per line; the coordinator (the stick
    itself) and groups do not count."""
    count = 0
    for line in (read_private(folder, "database.db") or "").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("ieeeAddr") and entry.get("type") not in ("Coordinator", "Group"):
            count += 1
    return count


def zigbee_network(root: Path) -> dict:
    """Zigbee2MQTT's network as far as the app shows it: set up, radio channel, stick, number of paired devices."""
    folder, config, devices = zigbee_data(root), None, 0
    if folder is not None:
        try:
            config, devices = zigbee_config(folder), zigbee_devices(folder)
        except InstallError:   # a link or something else planted there: shown as not set up
            config, devices = None, 0
        finally:
            os.close(folder)
    port = zigbee2mqtt_unit_port(root)
    if port is None and config and config["port"]:
        port = config["port"].removeprefix("/dev/serial/by-id/") or None
    return {"configured": config is not None, "channel": config["channel"] if config else None, "port": port,
            "devices": devices}


def fetch_file(url: str, dest: Path, report=None, limit: int = 300 << 20, attempts: int = 3,
               timeout: float = 60, agent: str | None = None) -> None:
    """A program archive to dest over HTTPS (checked against the system's certificates); report(percent) now and then.
    agent: the name the Pi gives the server (User-Agent) instead of Python's own."""
    error: Exception | None = None
    request = urllib.request.Request(url, headers={"User-Agent": agent} if agent else {})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as res, open(dest, "wb") as out:
                total, done, shown = int(res.headers.get("Content-Length") or 0), 0, -10
                while chunk := res.read(1 << 16):
                    done += len(chunk)
                    if done > limit:
                        raise InstallError(f"{url} ist unerwartet groß – abgebrochen.")
                    out.write(chunk)
                    if report and total and done * 100 // total >= shown + 10:
                        shown = done * 100 // total
                        report(min(shown, 100))
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise InstallError(f"{url} gibt es nicht (mehr).") from exc
            error = exc
        except (urllib.error.URLError, OSError) as exc:
            error = exc
        if attempt < attempts:
            time.sleep(5 * attempt)
    raise InstallError(f"Download von {url.split('/')[2]} fehlgeschlagen ({error}). Hat der Pi Internet?")


def check_digest(path: Path, algorithm: str, expected: str, url: str) -> None:
    """The file is exactly the one this version of HoLiTherm expects – otherwise it is deleted, nothing is installed."""
    digest = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    if digest.hexdigest() != expected.lower():
        path.unlink(missing_ok=True)
        raise InstallError(f"Die Datei von {url} ist nicht die erwartete (Prüfsumme stimmt nicht) – aus "
                           "Sicherheitsgründen abgebrochen.")


def unpack(archive: Path, dest: Path) -> tuple[Path, str | None]:
    """Unpack a program archive (tar.gz) into dest: plain files, folders, and links that stay inside the archive's
    one top folder (it is moved elsewhere later). Nothing is written through a link and nothing lands outside.
    Returns that top folder and the Git commit GitHub writes into its archives (None in other ones)."""
    dest.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as tar:
        comment = str((tar.pax_headers or {}).get("comment", ""))
        commit = comment if COMMIT.fullmatch(comment) else None
        for member in tar:
            name = PurePosixPath(member.name)
            if not name.parts or name.is_absolute() or ".." in name.parts:
                raise InstallError(f"Unerwarteter Pfad im Archiv: {member.name}")
            target, parent = dest.joinpath(*name.parts), dest
            for part in name.parts[:-1]:
                parent = parent / part
                if parent.is_symlink():
                    raise InstallError(f"Unerwarteter Pfad im Archiv (über einen Verweis): {member.name}")
            if member.isdir():
                if target.is_symlink():
                    raise InstallError(f"Unerwarteter Pfad im Archiv (über einen Verweis): {member.name}")
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not (member.isfile() or member.issym()):
                continue   # hard links, devices and the like: nothing a program needs
            if target.is_symlink() or target.exists():
                raise InstallError(f"Doppelter Eintrag im Archiv: {member.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.issym():
                if PurePosixPath(member.linkname).is_absolute():
                    raise InstallError(f"Unerwarteter Verweis im Archiv: {member.name}")
                os.symlink(member.linkname, target)
                continue
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with tar.extractfile(member) as src, os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(target, 0o755 if member.mode & 0o111 else 0o644)
    tops = list(dest.iterdir())
    if len(tops) != 1 or tops[0].is_symlink() or not tops[0].is_dir():
        raise InstallError("Das Archiv hat einen unerwarteten Aufbau.")
    inside = os.path.realpath(tops[0])
    for folder, dirs, files in os.walk(tops[0]):   # every link, followed to its end, must stay inside the top folder
        for entry in dirs + files:
            path = os.path.join(folder, entry)
            if os.path.islink(path) and os.path.commonpath([inside, os.path.realpath(path)]) != inside:
                raise InstallError(f"Unerwarteter Verweis im Archiv: {os.path.relpath(path, dest)}")
    return tops[0], commit


def switch_link(link: Path, target: Path) -> None:
    """Point link (next to target) at target in one step, once target is on the card (as switch_current)."""
    os.sync()
    new = link.with_name(f".{link.name}.new")
    if new.is_symlink() or new.exists():
        new.unlink()
    new.symlink_to(target.name)
    os.replace(new, link)
    settle(link.parent)


def write_root_secret(path: Path, text: str) -> None:
    """A file only root reads (0600 in a 0700 folder), replaced in one step."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        settle(tmp)
        os.replace(tmp, path)
        settle(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def zigbee_mosquitto(system: System, root: Path, info: dict) -> dict[str, str]:
    """Mosquitto from Debian's archive – only on this Pi, only with a password. Returns the new logins
    {user: password}; they go to the app and to Zigbee2MQTT, nowhere else."""
    if package_version(system, "mosquitto") is None:
        say("• Lade die Paketlisten …")
        system.run(*APT, "update", check=False, env=apt_env())   # a broken other archive must not stop us
        say("• Installiere Mosquitto …")
        try:
            system.run(*APT, "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                       "install", "-y", "--no-install-recommends", "mosquitto", env=apt_env())
        except CommandError as exc:
            raise InstallError(f"Mosquitto ließ sich nicht installieren ({apt_reason(exc.detail)}).") from None
        info["mosquitto_ours"] = True   # „Entfernen“ takes it away again
    return mosquitto_logins(system, root)


def mosquitto_logins(system: System, root: Path, drop: tuple[Path, ...] = ()) -> dict[str, str]:
    """Mosquitto's settings and password file anew, with new logins {user: password} – they go to the app and to
    Zigbee2MQTT, nowhere else –, and Mosquitto started again. drop: files of FlowThermPi's, removed just before."""
    logins = {user: secrets.token_urlsafe(24) for user in MQTT_USERS.values()}
    passwd = root / MOSQUITTO_PASSWD.lstrip("/")
    tmp = passwd.with_name(f".{passwd.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("".join(f"{user}:{password}\n" for user, password in logins.items()))
        system.run("mosquitto_passwd", "-U", str(tmp))   # the passwords become hashes, in the file itself
        system.lchown(tmp, "mosquitto")   # Mosquitto reads it again without root's rights (after its log rotation)
        settle(tmp)
        os.replace(tmp, passwd)
        settle(passwd.parent)
    finally:
        tmp.unlink(missing_ok=True)
    write_system_file(root / MOSQUITTO_CONF.lstrip("/"),   # after the password file: if that fails, nothing changed
                      MOSQUITTO_TEMPLATE.format(port=MQTT_PORT, passwd=MOSQUITTO_PASSWD).encode())
    for old in drop:   # its listener would take the same port
        old.unlink(missing_ok=True)
    system.run("systemctl", "enable", "mosquitto", check=False)
    try:
        system.run("systemctl", "restart", "mosquitto")
    except CommandError as exc:
        raise InstallError(f"Mosquitto startet nicht ({first_line(exc.detail) or 'ohne Meldung'}).") from None
    return logins


def zigbee_account(system: System) -> None:
    """The user that builds and runs Zigbee2MQTT – without login, with access to the USB stick (group dialout)."""
    if not system.user_exists(ZIGBEE_USER):
        system.run("useradd", "--system", "--user-group", "--groups", "dialout", "--home-dir", ZIGBEE_DATA,
                   "--no-create-home", "--shell", "/usr/sbin/nologin", ZIGBEE_USER)
        say(f"• Benutzer „{ZIGBEE_USER}“ für Zigbee2MQTT angelegt")


def zigbee_user(system: System, root: Path, base: Path) -> None:
    """That user and its folders: ZIGBEE_DATA (0700) and base/work, where pnpm keeps what it has loaded."""
    zigbee_account(system)
    data = root / ZIGBEE_DATA.lstrip("/")
    data.parent.mkdir(parents=True, exist_ok=True)
    os.close(open_folder(data, system, user=ZIGBEE_USER, mode=0o700))
    work = base / "work"
    work.mkdir(mode=0o700, exist_ok=True)
    system.lchown(work, ZIGBEE_USER)


def zigbee_logins(system: System, root: Path, folder: int, logins: dict[str, str]) -> None:
    """The app's login into its data folder (0600, its own); Zigbee2MQTT's into a file that only root reads – systemd
    hands it over when it starts Zigbee2MQTT."""
    user = MQTT_USERS["app"]
    write_private(folder, ZIGBEE_LOGIN, json.dumps({"host": "127.0.0.1", "port": MQTT_PORT, "user": user,
                                                    "password": logins[user]}) + "\n", system)
    user = MQTT_USERS["zigbee2mqtt"]
    write_root_secret(root / ZIGBEE_ENV.lstrip("/"),
                      ZIGBEE_ENV_TEMPLATE.format(port=MQTT_PORT, user=user, password=logins[user]))


def restart_zigbee2mqtt(system: System) -> None:
    """Zigbee2MQTT, once it is set up, starts again – with its new password and what was installed."""
    if system.ok("systemctl", "is-enabled", "--quiet", ZIGBEE_SERVICE):
        system.run("systemctl", "restart", ZIGBEE_SERVICE, check=False)


def zigbee_env(base: Path) -> dict:
    """For pnpm and Node.js: our Node.js first, everything pnpm keeps in base/work, no colours, never a question."""
    work = base / "work"
    return {"PATH": f"{base / 'node' / 'bin'}:/usr/bin:/bin", "HOME": str(work), "XDG_CACHE_HOME": str(work / "cache"),
            "XDG_DATA_HOME": str(work / "data"), "XDG_CONFIG_HOME": str(work / "config"),
            "XDG_STATE_HOME": str(work / "state"), "CI": "true", "NO_COLOR": "1", "LANG": "C.UTF-8"}


def program_runs(system: System, base: Path, cmd: tuple[str, ...], expected: str, user: str = ZIGBEE_USER) -> bool:
    """cmd (a --version) runs as user and ends with the expected line."""
    code, out = system.run_as(user, cmd, cwd=base, env=zigbee_env(base), timeout=120)
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return code == 0 and bool(lines) and lines[-1] == expected


def zigbee_download(base: Path, url: str, name: str, report, digest: tuple[str, str] | None = None):
    """Download (checked if digest is given) and unpack into a new temporary folder in base. Returns that folder –
    the caller removes it – and (the archive's top folder, its Git commit)."""
    tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=base))
    try:
        archive = tmp / name
        fetch_file(url, archive, report)
        if digest:
            check_digest(archive, *digest, url)
        return tmp, unpack(archive, tmp / "files")
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def zigbee_node(system: System, base: Path, arch: str, progress, user: str = ZIGBEE_USER) -> None:
    """Node.js from nodejs.org, checked against its checksum, to base/node-v<version>; base/node points at it. user will
    run it (Zigbee2MQTT's or the Matter program's)."""
    version = ZIGBEE_PARTS["node"]["version"]
    folder = base / f"node-v{version}"
    cmd = (str(folder / "bin" / "node"), "--version")
    if not ((folder / "bin" / "node").is_file() and program_runs(system, base, cmd, f"v{version}", user)):
        url = NODE_URL.format(version=version, arch=NODE_ARCH[arch])
        tmp, (top, _) = zigbee_download(base, url, "node.tar.gz", progress, ("sha256", ZIGBEE_PARTS["node"]["sha256"][arch]))
        try:
            shutil.rmtree(folder, ignore_errors=True)
            os.rename(top, folder)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not program_runs(system, base, cmd, f"v{version}", user):
            raise InstallError(f"Node.js {version} läuft auf diesem Pi nicht.")
    switch_link(base / "node", folder)


def zigbee_pnpm(system: System, base: Path, progress) -> None:
    """pnpm, which loads Zigbee2MQTT's building blocks, from npm's registry (checked) to base/pnpm-<version>."""
    version = ZIGBEE_PARTS["pnpm"]["version"]
    folder = base / f"pnpm-{version}"
    cmd = (str(base / "node" / "bin" / "node"), str(folder / "bin" / "pnpm.mjs"), "--version")
    if not ((folder / "bin" / "pnpm.mjs").is_file() and program_runs(system, base, cmd, version)):
        url = PNPM_URL.format(version=version)
        tmp, (top, _) = zigbee_download(base, url, "pnpm.tgz", progress, ("sha512", ZIGBEE_PARTS["pnpm"]["sha512"]))
        try:
            if not (top / "bin" / "pnpm.mjs").is_file():
                raise InstallError("Das Archiv von pnpm hat einen unerwarteten Aufbau.")
            shutil.rmtree(folder, ignore_errors=True)
            os.rename(top, folder)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not program_runs(system, base, cmd, version):
            raise InstallError(f"pnpm {version} läuft auf diesem Pi nicht.")
    switch_link(base / "pnpm", folder)


def zigbee2mqtt_ready(base: Path, info: dict) -> bool:
    """The wanted Zigbee2MQTT is there and built."""
    project = base / "zigbee2mqtt"
    return (info.get("commit") == ZIGBEE_PARTS["zigbee2mqtt"]["commit"] and project.is_symlink()
            and (project / "dist" / ".hash").is_file() and (project / "node_modules").is_dir())


def zigbee2mqtt_fetch(system: System, base: Path, progress) -> Path:
    """Zigbee2MQTT's source at the fixed commit into a new folder base/zigbee2mqtt-<version>-<n>, handed over to
    ZIGBEE_USER, who builds it there. The folder in use stays as it is until the new one is ready."""
    part = ZIGBEE_PARTS["zigbee2mqtt"]
    url = ZIGBEE2MQTT_URL.format(commit=part["commit"])
    numbers = [int(m.group(1)) for p in base.iterdir() if (m := re.fullmatch(r"zigbee2mqtt-.+-(\d+)", p.name))]
    project = base / f"zigbee2mqtt-{part['version']}-{max(numbers, default=0) + 1}"
    tmp, (top, commit) = zigbee_download(base, url, "zigbee2mqtt.tar.gz", progress)
    try:
        if commit != part["commit"]:
            raise InstallError("Das Archiv von GitHub ist nicht die erwartete Version von Zigbee2MQTT – aus "
                               "Sicherheitsgründen abgebrochen.")
        try:
            version = json.loads((top / "package.json").read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError, AttributeError):
            version = None
        if version != part["version"]:
            raise InstallError("Im Archiv von GitHub steckt eine andere Version von Zigbee2MQTT – abgebrochen.")
        os.rename(top, project)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    system.chown_tree(project, ZIGBEE_USER)
    return project


def pnpm_reason(out: str, code: int) -> str:
    """Why pnpm, npm or the build failed, in words."""
    text = out.lower()
    if "eintegrity" in text:
        return "eine geladene Datei ist nicht die erwartete – aus Sicherheitsgründen abgebrochen"
    if "enospc" in text or "no space left" in text:
        return "die Speicherkarte ist voll"
    if "heap out of memory" in text or "enomem" in text or code == 134:
        return "zu wenig Arbeitsspeicher"
    if code == 124:
        return "es hat zu lange gedauert"
    if re.search(r"enotfound|eai_again|econnreset|etimedout|econnrefused|socket hang up", text):
        return "keine Verbindung zum Internet – bitte später noch einmal versuchen"
    return f"Fehlercode {code}"


def run_pnpm(system: System, base: Path, project: Path, *args: str, timeout: float, failed: str) -> None:
    cmd = (str(base / "node" / "bin" / "node"), str(base / "pnpm" / "bin" / "pnpm.mjs"), *args)
    code, out = system.run_as(ZIGBEE_USER, cmd, cwd=project, env=zigbee_env(base), timeout=timeout)
    lines = [line.rstrip() for line in out.splitlines() if line.strip()]
    for line in lines[-20:]:
        say(f"  {line}")
    if code:
        raise StepFailed(f"{failed} ({pnpm_reason(out, code)}).", "\n".join(lines[-40:])[-4000:])


def zigbee2mqtt_build(system: System, base: Path, project: Path, phase) -> None:
    """Its building blocks exactly as its lockfile names them, then the build – both as ZIGBEE_USER. Parts that need
    a compiler and are optional (unix-dgram) are left out by pnpm; the serial port comes ready-built."""
    phase("dependencies")
    run_pnpm(system, base, project, "install", "--frozen-lockfile", "--store-dir", str(base / "work" / "store"),
             timeout=40 * 60, failed="Die Bausteine von Zigbee2MQTT ließen sich nicht laden")
    phase("build")
    run_pnpm(system, base, project, "run", "build", timeout=30 * 60, failed="Zigbee2MQTT ließ sich nicht bauen")
    if not ((project / "dist" / ".hash").is_file() and (project / "dist" / "controller.js").is_file()):
        raise InstallError("Zigbee2MQTT ist nach dem Bauen unvollständig.")


def prune_zigbee(base: Path) -> None:
    """Older versions, and what an interrupted installation left behind – of the Zigbee programs or the Matter program."""
    keep = {(base / name).resolve() for name in ("node", "pnpm", "zigbee2mqtt", "matter-server")
            if (base / name).is_symlink()}
    for path in base.iterdir():
        if path.is_symlink() or not path.is_dir():
            continue
        if path.name.startswith(".download-") or (re.match(r"(node-v|pnpm-|zigbee2mqtt-|matter-server-)", path.name)
                                                  and path.resolve() not in keep):
            shutil.rmtree(path, ignore_errors=True)


def zigbee_install(system: System, root: Path, folder: int, status: dict, report) -> None:
    """„Installieren“: everything in ZIGBEE_PARTS that is not there yet – also after an update of HoLiTherm that
    brings newer versions. A step that fails leaves what worked before as it was."""
    base = root / ZIGBEE_DIR.lstrip("/")

    def phase(name: str) -> None:
        status.update(phase=name, step=ZIGBEE_STEPS.index(name) + 1, steps=len(ZIGBEE_STEPS), progress=None)
        report()

    def progress(percent: int) -> None:
        status["progress"] = percent
        report()

    phase("check")
    arch = debian_arch(system)
    if arch not in NODE_ARCH:
        raise InstallError("Für Zigbee braucht der Pi ein 64-Bit-System (Raspberry Pi OS 64-bit)"
                           + (f" – hier läuft „{arch}“." if arch else "."))
    free = free_mb(base)
    if free is not None and free < ZIGBEE_FREE_MB:
        raise InstallError(f"Auf der Speicherkarte sind nur noch {free} MB frei – die Zigbee-Programme brauchen etwa "
                           f"{ZIGBEE_FREE_MB} MB.")
    os.chmod(base, 0o755)
    info = zigbee_info(base)

    phase("mosquitto")
    logins = zigbee_mosquitto(system, root, info)
    write_zigbee_info(base, info)
    zigbee_user(system, root, base)
    zigbee_logins(system, root, folder, logins)
    restart_zigbee2mqtt(system)   # it has to log in with its new password
    say("• Mosquitto läuft (nur auf diesem Pi, mit Passwort)")

    phase("node")
    say(f"• Node.js {ZIGBEE_PARTS['node']['version']} …")
    zigbee_node(system, base, arch, progress)
    info["node"] = ZIGBEE_PARTS["node"]["version"]
    write_zigbee_info(base, info)

    phase("pnpm")
    say(f"• pnpm {ZIGBEE_PARTS['pnpm']['version']} …")
    zigbee_pnpm(system, base, progress)
    info["pnpm"] = ZIGBEE_PARTS["pnpm"]["version"]
    write_zigbee_info(base, info)

    part = ZIGBEE_PARTS["zigbee2mqtt"]
    if zigbee2mqtt_ready(base, info):
        say(f"• Zigbee2MQTT {part['version']} ist schon da")
    else:
        phase("zigbee2mqtt")
        say(f"• Zigbee2MQTT {part['version']} …")
        project = zigbee2mqtt_fetch(system, base, progress)
        try:
            zigbee2mqtt_build(system, base, project, phase)
        except BaseException:
            shutil.rmtree(project, ignore_errors=True)
            raise
        switch_link(base / "zigbee2mqtt", project)
        info.update(zigbee2mqtt=part["version"], commit=part["commit"])

    phase("finish")
    info.update(complete=True, arch=arch, installed=now_text())
    write_zigbee_info(base, info)
    prune_zigbee(base)
    restart_zigbee2mqtt(system)
    status["message"] = "Die Zigbee-Programme sind installiert."


def zigbee_remove(system: System, root: Path, folder: int | None, keep_data: bool = True) -> str:
    """„Entfernen“: the programs, the logins and Mosquitto – if it came with them; one that was there before only
    loses our settings. Zigbee2MQTT's data (network key, paired thermostats) and its user stay unless keep_data is
    False: after a new installation the thermostats are still paired."""
    base = root / ZIGBEE_DIR.lstrip("/")
    info = zigbee_info(base)
    system.run("systemctl", "disable", "--now", ZIGBEE_SERVICE, check=False)
    unit = root / ZIGBEE_SERVICE_UNIT.lstrip("/")
    if unit.exists():
        unit.unlink()
        system.run("systemctl", "daemon-reload", check=False)
    shutil.rmtree(base, ignore_errors=True)
    for name in (ZIGBEE_ENV, MOSQUITTO_CONF, MOSQUITTO_PASSWD):
        (root / name.lstrip("/")).unlink(missing_ok=True)
    if folder is not None:
        try:
            os.unlink(ZIGBEE_LOGIN, dir_fd=folder)
        except FileNotFoundError:
            pass
    if package_version(system, "mosquitto"):
        if info.get("mosquitto_ours"):
            say("• Entferne Mosquitto …")
            system.run(*APT, "purge", "-y", "mosquitto", check=False, env=apt_env())
        else:
            system.run("systemctl", "restart", "mosquitto", check=False)
    if not keep_data:
        shutil.rmtree(root / ZIGBEE_DATA.lstrip("/"), ignore_errors=True)
        system.run("userdel", ZIGBEE_USER, check=False)
    return "Die Zigbee-Programme sind entfernt."


def zigbee_stick(port: str) -> str:
    """The stick's lines in configuration.yaml: SONOFF's Dongle Plus MG24 (chip EFR32MG24, firmware EmberZNet) speaks
    „ember“ at 115200 baud, without hardware flow control. Other sticks are left to Zigbee2MQTT's own detection."""
    if re.search(r"mg24|efr32", port, re.I):
        return "  adapter: ember\n  rtscts: false\n  baudrate: 115200\n"
    return ""


def zigbee_port(root: Path, wanted: str | None) -> str:
    """The stick to use (its name under /dev/serial/by-id): the one the app named – it must be plugged in – or the only
    USB device with a serial port. Never the Thread stick."""
    thread = (thread_kept(root) or {}).get("port")
    ports = [port["id"] for port in serial_ports(root) if port["id"] != thread]
    if wanted is not None and wanted == thread:
        raise InstallError("Das ist der Thread-Stick – für Zigbee bitte den anderen Stick wählen.")
    if wanted is not None:
        if wanted not in ports:
            raise InstallError("Der gewählte Zigbee-Stick steckt nicht (mehr) am Pi.")
        return wanted
    if len(ports) == 1:
        return ports[0]
    raise InstallError("Bitte den Zigbee-Stick am Pi einstecken." if not ports else
                       "Am Pi stecken mehrere USB-Geräte – bitte den Zigbee-Stick wählen.")


def zigbee2mqtt_unit_port(root: Path, unit: str = ZIGBEE_SERVICE_UNIT) -> str | None:
    """The stick Zigbee2MQTT's service uses (its name under /dev/serial/by-id); None if it is not set up."""
    try:
        text = (root / unit.lstrip("/")).read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"^Environment=ZIGBEE2MQTT_CONFIG_SERIAL_PORT=/dev/serial/by-id/([\w.:+-]{1,200})$", text, re.M)
    return found.group(1) if found else None


def write_zigbee2mqtt_unit(root: Path, port: str) -> bool:
    """Zigbee2MQTT's service, with this stick (the setting from the service wins over the one in configuration.yaml).
    True if the unit changed."""
    path = root / ZIGBEE_SERVICE_UNIT.lstrip("/")
    text = ZIGBEE2MQTT_UNIT_TEMPLATE.format(user=ZIGBEE_USER, base=ZIGBEE_DIR, data=ZIGBEE_DATA, env=ZIGBEE_ENV,
                                            port=f"/dev/serial/by-id/{port}")
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    write_system_file(path, text.encode())
    return True


def refresh_zigbee2mqtt_unit(root: Path) -> bool:
    """At an update of HoLiTherm: Zigbee2MQTT's service – if it is set up – from this version's template."""
    port = zigbee2mqtt_unit_port(root)
    return port is not None and write_zigbee2mqtt_unit(root, port)


def zigbee_setup(system: System, root: Path, request: dict) -> str:
    """„Zigbee einrichten“: Zigbee2MQTT's settings – radio channel, stick, a network of its own with a random key – and
    its service, started now and at every start of the Pi. Again with the same channel, the network and the paired
    devices stay (another stick, a broken service). Another channel means a new network: only while no device is
    paired, as they would all have to be paired again."""
    base = root / ZIGBEE_DIR.lstrip("/")
    info = zigbee_info(base)
    if not (info.get("complete") is True and zigbee2mqtt_ready(base, info)):
        raise InstallError("Bitte zuerst die Zigbee-Programme installieren.")
    if not (root / ZIGBEE_ENV.lstrip("/")).is_file():
        raise InstallError("Die Anmeldung von Zigbee2MQTT bei Mosquitto fehlt – bitte die Zigbee-Programme noch einmal "
                           "installieren.")
    channel, port = request["channel"], zigbee_port(root, request.get("port"))
    folder = zigbee_data(root, system)
    try:
        config = zigbee_config(folder)
        if config is not None and config["channel"] == channel:
            say(f"• Funkkanal {channel} bleibt – das Zigbee-Netz und die angelernten Geräte auch")
        else:
            devices = zigbee_devices(folder) if config is not None else 0
            if devices:
                raise InstallError(f"Den Funkkanal kann man nur wechseln, solange kein Gerät angelernt ist – sonst "
                                   f"müsste man alle neu anlernen. Angelernt: {devices}. Bitte zuerst alle entfernen.")
            system.run("systemctl", "stop", ZIGBEE_SERVICE, check=False)   # before its files go
            for name in (*ZIGBEE_NETWORK, ZIGBEE_CONFIG):
                try:
                    os.unlink(name, dir_fd=folder)
                except FileNotFoundError:
                    pass
            write_owned(folder, ZIGBEE_CONFIG, ZIGBEE2MQTT_CONFIG_TEMPLATE.format(
                mqtt_port=MQTT_PORT, port=f"/dev/serial/by-id/{port}", stick=zigbee_stick(port), channel=channel),
                system, ZIGBEE_USER)
            say(f"• Neues Zigbee-Netz auf Funkkanal {channel} – den Schlüssel würfelt Zigbee2MQTT beim ersten Start")
    finally:
        os.close(folder)
    write_zigbee2mqtt_unit(root, port)
    say(f"• Dienst {ZIGBEE_SERVICE} mit dem Stick {port}")
    system.run("systemctl", "daemon-reload")
    system.run("systemctl", "reset-failed", ZIGBEE_SERVICE, check=False)
    system.run("systemctl", "enable", ZIGBEE_SERVICE)
    try:
        system.run("systemctl", "restart", ZIGBEE_SERVICE)
    except CommandError as exc:
        raise InstallError(f"Zigbee2MQTT startet nicht ({first_line(exc.detail) or 'ohne Meldung'}).") from None
    return f"Zigbee2MQTT ist eingerichtet (Funkkanal {channel}) und startet."


def zigbee_switch(system: System, root: Path, on: bool) -> str:
    """„Starten“ and „Anhalten“: Zigbee2MQTT's service – also for the next start of the Pi."""
    if not (root / ZIGBEE_SERVICE_UNIT.lstrip("/")).exists():
        raise InstallError("Zigbee2MQTT ist noch nicht eingerichtet.")
    if on:
        system.run("systemctl", "reset-failed", ZIGBEE_SERVICE, check=False)   # after too many failed starts
        system.run("systemctl", "enable", "--now", ZIGBEE_SERVICE)
        return "Zigbee2MQTT startet."
    system.run("systemctl", "disable", "--now", ZIGBEE_SERVICE)
    return "Zigbee2MQTT ist angehalten."


def zigbee_restart(system: System, root: Path) -> str:
    """„Zigbee neu starten“: Zigbee2MQTT anew, in one go – that sets the Zigbee stick back too (it helps when the stick
    throws away what a device says). Only if it runs: one stopped with „Anhalten“ stays stopped; whether it starts with
    the Pi stays as it is (unlike „Anhalten“ and „Starten“ one after the other)."""
    if not (root / ZIGBEE_SERVICE_UNIT.lstrip("/")).exists():
        raise InstallError("Zigbee2MQTT ist noch nicht eingerichtet.")
    system.run("systemctl", "try-restart", ZIGBEE_SERVICE)
    return "Zigbee2MQTT startet neu."


# ---------------------------------------------------------------------- „Stick-Firmware aufspielen“
# The Zigbee stick runs EmberZNet, the Zigbee firmware of Silicon Labs, and its maker offers newer versions of it in a
# list (SONOFF: FIRMWARE_LIST.json, the one its web flasher reads). „status“ looks there – at most twice a day – for the
# newest stable Zigbee firmware (NCP) for this stick at 115200 baud, up to the newest EmberZNet the Zigbee2MQTT of
# ZIGBEE_PARTS knows; the app compares it with the firmware Zigbee2MQTT reports for the stick and offers it if it is
# newer. The action „firmware“ looks again, loads that file (checked by the size and SHA-256 the list gives), stops
# Zigbee2MQTT and plays the file into the stick over the stick's serial port – as flashers for these sticks do it
# (ember-zli, universal-silabs-flasher):
#   1. ASH, the stick's framing on the serial line (Silicon Labs UG101): a reset, then EZSP „version“ (UG100) – its
#      answer also names the firmware on the stick.
#   2. EZSP „launchStandaloneBootloader“: the stick starts its Gecko bootloader, which shows a small menu („BL >“).
#   3. „1“ (upload gbl) and the file by XMODEM-CRC, 128 bytes a block – the bootloader checks the file itself.
#   4. „2“ (run), a reset and „version“ once more: the new firmware answers.
# The bootloader itself stays as it is. If the upload does not work, „2“ starts the firmware that was there again – if
# the bootloader wrote nothing yet; else the stick waits in its bootloader, and the next try begins there. The network –
# its key, channel and the devices' addresses – lies on the stick apart from the firmware and is kept; Zigbee2MQTT also
# keeps a backup of it (coordinator_backup.json) and would restore it from there.
STICK_MAKERS = (   # by the stick's name under /dev/serial/by-id: its maker's list of firmware, and its name there
    {"match": r"SONOFF_Dongle_Plus_MG24", "model": "SONOFF Dongle Plus MG24", "type": "Dongle-PMG24",
     "list": "https://dongle.sonoff.tech/dongle-flasher/dongle-hardware/FIRMWARE_LIST.json"},
)
STICK_KINDS = {"zigbee": "Zigbee NCP",        # in the maker's list (firmwareType): the firmware for Zigbee2MQTT …
               "thread": "OpenThread RCP"}    # … and the one for the Thread stick – a radio for a Thread border router
STICK_FIRMWARE_UPTO = (9, 1)   # EmberZNet up to 9.1.x: what Zigbee2MQTT 2.14 knows (7.4.x to 9.1.x) – raise with it
STICK_LIST_FILE = "stick-firmware.json"   # in ZIGBEE_DIR: what the maker's list said, and when
STICK_LIST_FRESH = 12 * 3600.0   # seconds a look at the list holds …
STICK_LIST_RETRY = 15 * 60.0     # … and when it did not work
STICK_LIST_LIMIT = 1 << 20       # bytes the list may have – SONOFF's has about 30 KB
STICK_AGENT = "zigbee-stick-firmware/1.0"   # the Pi's name at the maker's server: dongle.sonoff.tech answers Python's
                                            # own („Python-urllib/3.x“) with 403 Forbidden, any other with the files
                                            # (checked 29.11.2026). Neutral – it says nothing about the household.
FIRMWARE_STEPS = ("firmware-load", "firmware-stop", "firmware-enter", "firmware-write", "firmware-check",
                  "firmware-start")
FIRMWARE_LIMIT = 4 << 20   # bytes a firmware file may have – SONOFF's has about 240 KB
STICK_BAUD = 115200        # as zigbee_stick() sets it for Zigbee2MQTT
STICK_WAIT = {"reset": 8.0,    # seconds for the stick's answers: to a reset (RSTACK) …
              "boot": 6.0,     # … for its bootloader's menu, if it waits there already …
              "menu": 15.0,    # … for the menu after „launchStandaloneBootloader“ …
              "again": 20.0,   # … and for the new firmware to answer a reset
              "spinel": 2.0}   # … for a Thread firmware's answer – it gives it at once
HDLC_RESERVED = frozenset((0x7E, 0x7D, 0x11, 0x13, 0xF8))   # escaped in OpenThread's HDLC-lite frames (0xF8: „special“)
SPINEL_RESET, SPINEL_GET, SPINEL_IS = 0x01, 0x02, 0x06   # Spinel's commands RESET, PROP_VALUE_GET, PROP_VALUE_IS …
SPINEL_NCP_VERSION = 0x02                                 # … the property with the firmware's version …
SPINEL_TO_BOOTLOADER = 0x03                               # … and RESET's kind „into the bootloader“
ASH_FLAG, ASH_ESCAPE, ASH_SUBSTITUTE, ASH_CANCEL = 0x7E, 0x7D, 0x18, 0x1A
ASH_RESERVED = frozenset((0x7E, 0x7D, 0x11, 0x13, 0x18, 0x1A))   # escaped on the line – 0x11, 0x13: XON, XOFF
ASH_RST, ASH_RSTACK, ASH_ERROR = 0xC0, 0xC1, 0xC2
ASH_RESEND = 1.6           # seconds before a DATA frame without answer goes again …
ASH_RESET_WAIT = 3.2       # … and an RST (UG101: the stick answers it within 3.2 s)
EZSP_VERSION, EZSP_LAUNCH_BOOTLOADER = 0x0000, 0x008F
EZSP_PROTOCOL = 13         # EZSP of EmberZNet 7.4 – a stick with another one answers with its own
XMODEM_SOH, XMODEM_EOT, XMODEM_ACK, XMODEM_NAK, XMODEM_CAN = 0x01, 0x04, 0x06, 0x15, 0x18
XMODEM_BLOCK = 128


def stick_maker(port: str | None) -> dict | None:
    """Whose list names the firmware for this stick (its name under /dev/serial/by-id) – None for other sticks."""
    return next((entry for entry in STICK_MAKERS if port and re.search(entry["match"], port, re.I)), None)


def stick_newest(maker: dict, data, kind: str = "zigbee") -> dict | None:
    """From the maker's list: the newest stable firmware of this kind (STICK_KINDS) for this stick at 115200 baud – for
    Zigbee one that Zigbee2MQTT knows – {"version", "url", "sha256", "size"}, None if there is none. Each entry is
    checked; the list only names the file, which lies next to the list."""
    folder, best = maker["list"].rsplit("/", 1)[0] + "/", None
    entries = data.get("firmwareList") if isinstance(data, dict) else None
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        name, version, digest, size = item.get("name"), item.get("version"), item.get("sha256"), item.get("size")
        if not (item.get("dongleType") == maker["type"] and item.get("firmwareType") == STICK_KINDS[kind]
                and item.get("firmwareDesc") == "stable" and str(item.get("baudRate")) == str(STICK_BAUD)
                and isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.gbl", name)
                and isinstance(version, str) and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){1,3}", version)
                and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
                and type(size) is int and 0 < size <= FIRMWARE_LIMIT):
            continue
        parts = firmware_parts(version)
        if (kind != "zigbee" or parts[:2] <= STICK_FIRMWARE_UPTO) and (
                best is None or parts > firmware_parts(best["version"])):
            best = {"version": version, "url": folder + name, "sha256": digest, "size": size}
    return best


def stick_list(root: Path, maker: dict, fresh: bool = False) -> dict:
    """What the maker's list says for the stick: {"type", "checked" (epoch), "newest" (stick_newest) – the last known
    one if the list could not be read –, "thread" (the same for the Thread firmware), "error"}. Looked up at most every
    STICK_LIST_FRESH seconds (fresh: now, as before playing it in); kept in ZIGBEE_DIR."""
    base = root / ZIGBEE_DIR.lstrip("/")
    try:
        kept = json.loads((base / STICK_LIST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = None
    if not (isinstance(kept, dict) and kept.get("type") == maker["type"] and type(kept.get("checked")) in (int, float)
            and all(kept.get(key) is None or isinstance(kept.get(key), dict) for key in ("newest", "thread"))):
        kept = None
    elif kept.get("agent") != STICK_AGENT or "thread" not in kept:   # asked another way – by an older HoLiTherm (0.5.4:
        kept = {**kept, "checked": 0.0}                              # refused) –, or without the Thread firmware: anew
    if kept and not fresh and 0 <= time.time() - kept["checked"] < (
            STICK_LIST_RETRY if kept.get("error") else STICK_LIST_FRESH):
        return kept
    found = {"type": maker["type"], "checked": time.time(), "newest": None, "thread": None, "error": None,
             "agent": STICK_AGENT}
    tmp = None
    try:
        tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=base))
        path = tmp / "list.json"
        fetch_file(maker["list"], path, limit=STICK_LIST_LIMIT, attempts=3 if fresh else 1, timeout=30 if fresh else 10,
                   agent=STICK_AGENT)
        data = json.loads(path.read_text(encoding="utf-8"))
        found.update(newest=stick_newest(maker, data), thread=stick_newest(maker, data, "thread"))
    except InstallError as exc:
        found["error"] = str(exc)
    except (OSError, ValueError, http.client.HTTPException):   # broken off, or not JSON: „status“ goes on without it
        found["error"] = f"Die Firmware-Liste von {maker['list'].split('/')[2]} ist unlesbar."
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    if found["error"] and kept:
        found.update(newest=kept.get("newest"), thread=kept.get("thread"))
    try:
        write_system_file(base / STICK_LIST_FILE, (json.dumps(found, ensure_ascii=False, indent=1) + "\n").encode())
    except OSError:
        pass   # looked up again next time
    return found


def stick_firmware_view(root: Path) -> dict | None:
    """For the app: the newest firmware for Zigbee2MQTT's stick, as its maker's list says – the app compares it with
    the one Zigbee2MQTT reports for the stick. None if HoLiTherm knows no list for the stick."""
    maker = stick_maker(zigbee2mqtt_unit_port(root))
    if maker is None or not (root / ZIGBEE_DIR.lstrip("/")).is_dir():
        return None
    found = stick_list(root, maker)
    checked = datetime.fromtimestamp(found["checked"]).astimezone().isoformat(timespec="seconds")
    return {"model": maker["model"], "version": (found.get("newest") or {}).get("version"), "checked": checked,
            "error": found.get("error")}


def thread_kept(root: Path) -> dict | None:
    """The Thread stick as „Als Thread-Stick einrichten“ left it: {"port" (its name under /dev/serial/by-id),
    "firmware" (e.g. "2.4.4.0"), "at"} – None if there is none."""
    try:
        return thread_noted((root / THREAD_DIR.lstrip("/") / THREAD_STICK).read_bytes())
    except OSError:
        return None


def thread_noted(data: bytes) -> dict | None:
    """The content of THREAD_STICK, checked."""
    try:
        kept = json.loads(data)
    except ValueError:
        return None
    if not (isinstance(kept, dict) and isinstance(kept.get("port"), str)
            and re.fullmatch(r"[\w.:+-]{1,200}", kept["port"])):
        return None
    firmware = kept.get("firmware")
    return {"port": kept["port"], "at": kept.get("at") if isinstance(kept.get("at"), str) else None,
            "firmware": firmware if isinstance(firmware, str) and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){1,3}", firmware)
            else None}


def thread_view(system: System, root: Path, folder: int | None) -> dict | None:
    """For the app: the Thread stick (for Matter) and the sticks that could become it – those plugged in whose maker's
    list HoLiTherm knows, but not Zigbee2MQTT's. Offered only once Zigbee2MQTT is set up with its stick, so the first
    stick always becomes the Zigbee stick. {"port", "firmware", "at", "candidates", "model", "newest" (the newest
    Thread firmware in the maker's list), "checked", "error", "router" (router_view, once there is a Thread stick)} –
    None if there is nothing to show."""
    kept, zigbee = thread_kept(root), zigbee2mqtt_unit_port(root)
    plugged = [item["id"] for item in serial_ports(root)]
    candidates = [port for port in plugged if zigbee and port != zigbee and stick_maker(port)
                  and port != (kept or {}).get("port")]
    if not kept and not candidates:
        return None
    maker = stick_maker((kept or {}).get("port") or candidates[0])
    view = {"port": None, "firmware": None, "at": None, **(kept or {}), "candidates": candidates[:4],
            "model": maker["model"] if maker else None, "newest": None, "checked": None, "error": None}
    view["plugged"] = view["port"] in plugged
    view["router"] = router_view(system, root, folder) if kept else None
    if maker and (root / ZIGBEE_DIR.lstrip("/")).is_dir():
        found = stick_list(root, maker)
        view.update(newest=(found.get("thread") or {}).get("version"), error=found.get("error"),
                    checked=datetime.fromtimestamp(found["checked"]).astimezone().isoformat(timespec="seconds"))
    return view


def firmware_parts(version: str) -> tuple[int, ...]:
    """"7.4.5.0" -> (7, 4, 5, 0), "7.4.5 [GA]" -> (7, 4, 5): for comparing."""
    found = re.match(r"\d+(?:\.\d+)*", version)
    return tuple(int(part) for part in found.group(0).split(".")) if found else ()


def firmware_text(version: str) -> str:
    """"9.1.1.0" -> "9.1.1", as its maker names it."""
    return ".".join(str(part) for part in firmware_parts(version)[:3]) or version


class SerialLine:
    """The stick's serial port, raw: 8 data bits, no parity, one stop bit, no flow control. Locked as Zigbee2MQTT locks
    it – so it cannot be in use by both. name: what the messages call the stick."""

    def __init__(self, path: Path, baud: int = STICK_BAUD, name: str = "Zigbee-Stick"):
        self.name = name
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            raise InstallError(f"Der {name} lässt sich nicht öffnen ({exc.strerror}).") from exc
        try:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise InstallError(f"Den {name} benutzt gerade ein anderes Programm.") from None
            except OSError:
                pass   # a port that cannot be locked: it goes without
            attrs = termios.tcgetattr(self.fd)
            attrs[0] = attrs[1] = attrs[3] = 0   # bytes as they are: no XON/XOFF, no echo, not line by line
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL   # no parity, one stop bit, no RTS/CTS
            attrs[4] = attrs[5] = getattr(termios, f"B{baud}")
            attrs[6][termios.VMIN] = attrs[6][termios.VTIME] = 0
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except BaseException:
            os.close(self.fd)
            raise

    def write(self, data: bytes, timeout: float = 5.0) -> None:
        view, deadline = memoryview(data), time.monotonic() + timeout
        while view:
            left = deadline - time.monotonic()
            if left <= 0:
                raise InstallError(f"Der {self.name} nimmt nichts mehr an.")
            if not select.select([], [self.fd], [], left)[1]:
                continue
            try:
                view = view[os.write(self.fd, view):]
            except BlockingIOError:
                continue
            except OSError as exc:
                raise InstallError(f"Der {self.name} ist nicht mehr erreichbar ({exc.strerror}) – steckt er "
                                   "noch?") from exc

    def read(self, timeout: float) -> bytes:
        """What came within timeout seconds – b"" if nothing."""
        if not select.select([self.fd], [], [], max(timeout, 0.0))[0]:
            return b""
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return b""
        except OSError as exc:
            raise InstallError(f"Der {self.name} ist nicht mehr erreichbar ({exc.strerror}) – steckt er noch?") from exc
        if not data:
            raise InstallError(f"Der {self.name} ist nicht mehr erreichbar – steckt er noch?")
        return data

    def quiet(self, gap: float = 0.3, limit: float = 3.0) -> bytes:
        """Everything that comes until the line is quiet for gap seconds (at most limit seconds)."""
        got, end = bytearray(), time.monotonic() + limit
        while (left := end - time.monotonic()) > 0 and (chunk := self.read(min(gap, left))):
            got += chunk
        return bytes(got)

    def close(self) -> None:
        os.close(self.fd)


def ash_mask(data: bytes) -> bytes:
    """A DATA frame's data XORed with ASH's pseudo-random sequence 0x42, 0x21, 0xA8, … – the same both ways."""
    out, rand = bytearray(len(data)), 0x42
    for index, byte in enumerate(data):
        out[index] = byte ^ rand
        rand = rand >> 1 ^ 0xB8 if rand & 1 else rand >> 1
    return bytes(out)


def ash_frame(control: int, data: bytes = b"") -> bytes:
    """A frame as it goes on the line: control byte, data, CRC (CCITT, from 0xFFFF), reserved bytes escaped, the flag."""
    raw = bytes((control,)) + data
    raw += binascii.crc_hqx(raw, 0xFFFF).to_bytes(2, "big")
    out = bytearray()
    for byte in raw:
        out += bytes((ASH_ESCAPE, byte ^ 0x20)) if byte in ASH_RESERVED else bytes((byte,))
    return bytes(out) + bytes((ASH_FLAG,))


class AshLink:
    """Just enough of ASH for a few EZSP frames: reset, a DATA frame out and the stick's DATA frames back (each one
    acknowledged); lost frames go again."""

    def __init__(self, line: SerialLine):
        self.line = line
        self._buf, self._escaped, self._bad = bytearray(), False, False
        self._frames: list[bytes] = []   # received: unescaped, CRC checked – control byte and data
        self.ours = self.theirs = 0      # the number of our next DATA frame – and of the stick's next one

    def _feed(self, data: bytes) -> None:
        for byte in data:
            if byte in (0x11, 0x13):   # XON, XOFF: the stick's flow control, not part of a frame
                continue
            if byte == ASH_CANCEL:     # what came so far is void
                self._buf.clear()
                self._escaped = self._bad = False
            elif byte == ASH_SUBSTITUTE:   # a byte the line got wrong: void up to the next flag
                self._bad = True
            elif byte == ASH_FLAG:
                frame, bad = bytes(self._buf), self._bad
                self._buf.clear()
                self._escaped = self._bad = False
                if not bad and len(frame) >= 3 and frame[-2:] == binascii.crc_hqx(frame[:-2], 0xFFFF).to_bytes(2, "big"):
                    self._frames.append(frame[:-2])
            elif byte == ASH_ESCAPE:
                self._escaped = True
            else:
                self._buf.append(byte ^ 0x20 if self._escaped else byte)
                self._escaped = False
                if len(self._buf) > 300:   # no frame is that long: noise
                    self._buf.clear()
                    self._bad = True

    def _frame(self, deadline: float) -> bytes | None:
        while not self._frames:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._feed(self.line.read(left))
        return self._frames.pop(0)

    def reset(self, timeout: float) -> bool:
        """RST until the stick answers with RSTACK – False if it does not within timeout seconds."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.line.write(bytes((ASH_CANCEL,)) + ash_frame(ASH_RST))
            until = min(deadline, time.monotonic() + ASH_RESET_WAIT)
            while (frame := self._frame(until)) is not None:
                if frame[0] == ASH_RSTACK:
                    self.ours = self.theirs = 0
                    self._frames.clear()
                    return True
        return False

    def exchange(self, data: bytes, match, timeout: float = 8.0, last: bool = False) -> bytes:
        """data in a DATA frame; returns the data of the stick's DATA frame that match(data) accepts. last: the stick
        starts anew right after its answer – it is not acknowledged and nothing goes again, as the stick's bootloader
        would take it for input."""
        control, payload = self.ours << 4 | self.theirs, ash_mask(data)
        self.ours = (self.ours + 1) % 8
        self.line.write(ash_frame(control, payload))
        deadline = time.monotonic() + timeout
        resend = deadline if last else time.monotonic() + ASH_RESEND
        while True:
            frame = self._frame(min(deadline, resend))
            if frame is None:
                if time.monotonic() >= deadline:
                    raise InstallError(f"Der {self.line.name} antwortet nicht.")
                self.line.write(ash_frame(control | 0x08, payload))   # again, marked as sent again
                resend = time.monotonic() + ASH_RESEND
                continue
            kind = frame[0]
            if kind & 0x80 == 0:   # DATA
                fresh = kind >> 4 & 7 == self.theirs
                if fresh:
                    self.theirs = (self.theirs + 1) % 8
                answer = ash_mask(frame[1:])
                if fresh and last and match(answer):
                    return answer
                self.line.write(ash_frame(0x80 | self.theirs))   # ACK – again for one that came twice
                if fresh and match(answer):
                    return answer
            elif kind & 0xE0 == 0xA0 and not last:   # NAK: our frame got lost
                self.line.write(ash_frame(control | 0x08, payload))
                resend = time.monotonic() + ASH_RESEND
            elif kind == ASH_RSTACK:
                raise InstallError(f"Der {self.line.name} hat sich zwischendurch neu gestartet.")
            elif kind == ASH_ERROR:
                raise InstallError(f"Der {self.line.name} meldet einen Fehler (ASH {frame[2:3].hex() or '?'}).")


class Ezsp:
    """The two EZSP commands needed here (UG100): the first „version“ after a reset in the old frame format, everything
    after it in the stick's own – from EZSP 8 on with two bytes of frame control and two of frame ID."""

    def __init__(self, link: AshLink):
        self.link, self.seq, self.protocol = link, 0, None

    def call(self, frame_id: int, params: bytes = b"", **options) -> bytes:
        seq, self.seq = self.seq, (self.seq + 1) & 0xFF
        legacy = self.protocol is None or self.protocol < 8
        head = bytes((seq, 0x00, frame_id)) if legacy else bytes((seq, 0x00, 0x01)) + frame_id.to_bytes(2, "little")

        def answer(data: bytes) -> bool:   # the answer to this command – not a message the stick sends by itself
            return len(data) >= len(head) and data[0] == seq and bool(data[1] & 0x80) and (
                data[2] == frame_id if legacy else int.from_bytes(data[3:5], "little") == frame_id)

        return self.link.exchange(head + params, answer, **options)[len(head):]

    def version(self) -> str:
        """The first command after a reset; returns the stick's firmware, e.g. "7.4.5.0"."""
        answer = self.call(EZSP_VERSION, bytes((EZSP_PROTOCOL,)))
        if len(answer) >= 4 and answer[0] != EZSP_PROTOCOL and answer[0] >= 8:
            self.protocol = answer[0]   # its own protocol, said again in its own format
            answer = self.call(EZSP_VERSION, bytes((self.protocol,)))
        if len(answer) < 4:
            raise InstallError(f"Der {self.link.line.name} antwortet unverständlich.")
        self.protocol = answer[0]
        stack = int.from_bytes(answer[2:4], "little")
        return ".".join(str(stack >> shift & 0xF) for shift in (12, 8, 4, 0))

    def launch_bootloader(self) -> int | None:
        """The stick starts its bootloader: it answers first, then starts anew as the bootloader. Returns its status
        (0: it does) – None without an answer: it may have started anyway, the menu will tell."""
        try:   # 1: STANDALONE_BOOTLOADER_NORMAL_MODE
            answer = self.call(EZSP_LAUNCH_BOOTLOADER, bytes((1,)), timeout=3.0, last=True)
        except InstallError:
            return None
        return int.from_bytes(answer[:4], "little") if answer else None   # one byte, from EZSP 14 on four


def hdlc_fcs(data: bytes) -> int:
    """The check of an HDLC-lite frame (RFC 1662's FCS-16, as OpenThread computes it): from 0xFFFF, bit by bit with
    0x8408, inverted at the end – CRC-16/X-25."""
    fcs = 0xFFFF
    for byte in data:
        fcs ^= byte
        for _ in range(8):
            fcs = fcs >> 1 ^ 0x8408 if fcs & 1 else fcs >> 1
    return fcs ^ 0xFFFF


def hdlc_frame(data: bytes) -> bytes:
    """A Spinel frame as it goes on the line: flag, data and FCS (low byte first) with reserved bytes escaped, flag."""
    out = bytearray((ASH_FLAG,))
    for byte in data + hdlc_fcs(data).to_bytes(2, "little"):
        out += bytes((ASH_ESCAPE, byte ^ 0x20)) if byte in HDLC_RESERVED else bytes((byte,))
    return bytes(out) + bytes((ASH_FLAG,))


class Spinel:
    """Just enough of Spinel – the language of OpenThread's radio firmware (RCP), in HDLC-lite frames – to ask the
    firmware for its version and to send it into its bootloader."""

    def __init__(self, line: SerialLine):
        self.line = line
        self._got = bytearray()   # what came and is not a whole frame yet
        self._tid = 0             # the number of the last question (1 to 15) – the answer carries it

    def _send(self, command: int, data: bytes = b"") -> int:
        self._tid = self._tid % 15 + 1
        self.line.write(hdlc_frame(bytes((0x80 | self._tid, command)) + data))   # 0x80: Spinel, interface 0
        return self._tid

    def _frame(self, deadline: float) -> bytes | None:
        """The next frame with a good FCS (without it); None after deadline."""
        while True:
            while (end := self._got.find(ASH_FLAG)) >= 0:
                raw, escaped, data = self._got[:end], False, bytearray()
                del self._got[:end + 1]
                for byte in raw:
                    if byte == ASH_ESCAPE:
                        escaped = True
                    else:
                        data.append(byte ^ 0x20 if escaped else byte)
                        escaped = False
                if len(data) >= 3 and hdlc_fcs(bytes(data[:-2])) == int.from_bytes(data[-2:], "little"):
                    return bytes(data[:-2])
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._got += self.line.read(left)
            if len(self._got) > 8000 and ASH_FLAG not in self._got:   # noise, no frame
                self._got.clear()

    def version(self, timeout: float) -> str | None:
        """The firmware's own words for its version (NCP_VERSION), e.g. "SL-OPENTHREAD/2.4.4.0_GitHub-…; EFR32; …" –
        None if no Thread firmware answers within timeout seconds. Frames the firmware sends by itself are skipped."""
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            tid = self._send(SPINEL_GET, bytes((SPINEL_NCP_VERSION,)))
            until = time.monotonic() + min(left, 1.0)
            while (frame := self._frame(until)) is not None:
                if frame[:3] == bytes((0x80 | tid, SPINEL_IS, SPINEL_NCP_VERSION)):
                    return frame[3:].split(b"\0", 1)[0].decode("utf-8", "replace").strip()[:200]
        return None

    def bootloader(self) -> None:
        """RESET into the bootloader – a firmware built without it starts anew as itself (or answers with an error)."""
        self._send(SPINEL_RESET, bytes((SPINEL_TO_BOOTLOADER,)))


def thread_version(text: str) -> str | None:
    """"SL-OPENTHREAD/2.4.4.0_GitHub-7074a43e4; EFR32; Mar 13 2024 13:35:35" -> "2.4.4.0"; None without a number."""
    found = re.search(r"OPENTHREAD/(\d{1,3}(?:\.\d{1,3}){1,3})(?!\d)", text, re.I)
    return found.group(1) if found else None


class Bootloader:
    """The stick's Gecko bootloader on the serial line: a menu – 1. upload gbl, 2. run, 3. ebl info – and XMODEM-CRC."""

    VERSION = re.compile(rb"Bootloader v([0-9][0-9A-Za-z.]{0,20})")

    def __init__(self, line: SerialLine):
        self.line = line
        self._got = bytearray()   # what came and is not used up yet
        self._seen = b""          # what came up to the last text waited for

    def _text(self, *wanted: bytes, timeout: float) -> bytes | None:
        """Wait for one of the texts; returns it – what came up to it is used up. None after timeout seconds."""
        deadline = time.monotonic() + timeout
        while True:
            for text in wanted:
                if (at := self._got.find(text)) >= 0:
                    self._seen = bytes(self._got[:at + len(text)])
                    del self._got[:at + len(text)]
                    return text
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._got += self.line.read(left)
            del self._got[:-8000]

    def menu(self, timeout: float) -> str | None:
        """Ask for the menu until „BL >“ comes – a new line shows it, „3“ (ebl info) too. Returns the bootloader's
        version ("?" if it gives none), None if it does not show."""
        deadline, asked = time.monotonic() + timeout, 0
        while (left := deadline - time.monotonic()) > 0:
            self.line.write(b"\r\n" if asked % 2 == 0 else b"3")
            asked += 1
            if self._text(b"BL >", timeout=min(left, 1.5)):
                found = self.VERSION.search(self._seen)
                self.line.quiet()   # the menu once more for the second character
                self._got.clear()
                return found.group(1).decode() if found else "?"
        return None

    def upload(self, image: bytes, progress) -> None:
        """„1“ and the file by XMODEM-CRC; progress(percent) now and then. Raises if the bootloader does not take it."""
        self._got.clear()
        self.line.write(b"1")
        if not (self._text(b"begin upload", timeout=10) and self._text(b"C", timeout=10)):   # „C“: send, with CRC
            raise InstallError("Der Flash-Modus des Sticks nimmt keine Datei an.")
        self._got.clear()
        self._seen = b""
        padded = image + b"\xff" * (-len(image) % XMODEM_BLOCK)
        count, shown = len(padded) // XMODEM_BLOCK, 0
        for index in range(count):
            block, number = padded[index * XMODEM_BLOCK:(index + 1) * XMODEM_BLOCK], (index + 1) & 0xFF
            self._packet(bytes((XMODEM_SOH, number, 0xFF - number)) + block + binascii.crc_hqx(block, 0).to_bytes(2, "big"))
            if (percent := (index + 1) * 100 // count) >= shown + 5:
                shown = percent
                progress(percent)
        self._packet(bytes((XMODEM_EOT,)))
        done = self._text(b"upload complete", b"upload aborted", timeout=30)
        if done != b"upload complete":
            raise InstallError("Der Stick hat die Datei nicht angenommen." if done else
                               "Der Stick hat das Aufspielen nicht bestätigt.")
        self._text(b"BL >", timeout=5)   # its menu again

    def _packet(self, packet: bytes) -> None:
        """One XMODEM packet until the bootloader takes it (ACK); NAK or no answer: again, up to 10 times."""
        for _ in range(10):
            self.line.write(packet)
            answer = self._answer(time.monotonic() + 5.0)
            if answer == XMODEM_ACK:
                return
            if answer == XMODEM_CAN or b"upload aborted" in self._seen:
                raise InstallError("Der Stick hat das Aufspielen abgebrochen.")
        raise InstallError("Der Stick nimmt die Datei nicht an (zu viele Fehler auf der Leitung).")

    def _answer(self, deadline: float) -> int | None:
        """The bootloader's answer to a packet: ACK, NAK or CAN. A „C“ (it still asks for the first block) and text
        are skipped – the text is kept in _seen. None if no answer came."""
        while True:
            while self._got:
                byte = self._got.pop(0)
                if byte in (XMODEM_ACK, XMODEM_NAK, XMODEM_CAN):
                    return byte
                self._seen = (self._seen + bytes((byte,)))[-200:]
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._got += self.line.read(left)

    def run(self) -> None:
        self.line.write(b"2")


def stick_back(line: SerialLine, boot: Bootloader, alive, stuck: str) -> str:
    """After an upload that did not work: „2“ (run). If the bootloader refused the file before it wrote anything, the
    firmware that was on the stick starts and answers again (alive() says whether it does) – else the bootloader stays,
    and stuck says what to do. Returns what to tell."""
    boot.run()
    time.sleep(1.0)
    line.quiet()
    if alive():
        say("• Der Stick läuft wieder mit seiner bisherigen Firmware")
        return "Er läuft mit seiner bisherigen Firmware weiter."
    return stuck


def stick_launch(line: SerialLine, boot: Bootloader, ezsp: Ezsp) -> str:
    """From EmberZNet into the stick's bootloader; returns the bootloader's version."""
    status = ezsp.launch_bootloader()
    if status not in (0, None):
        raise InstallError(f"Der {line.name} wollte seinen Flash-Modus nicht öffnen (Status {status}).")
    time.sleep(0.5)   # it answers first, then starts anew – as its bootloader
    line.quiet()
    version = boot.menu(STICK_WAIT["menu"])
    if version is None:
        raise InstallError(f"Der {line.name} hat seinen Flash-Modus nicht geöffnet. Bitte den Stick einmal ab- und "
                           "wieder anstecken – er startet dann mit der alten Firmware – und es noch einmal versuchen.")
    return version


def stick_waiting(line: SerialLine, boot: Bootloader) -> str:
    """No firmware answered: the bootloader's version if it waits already (an earlier try did not come to its end)."""
    version = boot.menu(STICK_WAIT["boot"])
    if version is None:
        raise InstallError(f"Der {line.name} antwortet nicht. Bitte ihn einmal ab- und wieder anstecken und es dann "
                           "noch einmal versuchen.")
    say("• Der Stick wartet schon in seinem Bootloader – ein früherer Versuch kam nicht ans Ende")
    return version


def stick_upload(boot: Bootloader, image: bytes, phase, back) -> None:
    """The file into the bootloader – a second time from the start if the first did not work (the bootloader shows
    its menu again). back(): what to tell when it did not work at all (stick_back)."""
    for attempt in (1, 2):
        phase("firmware-write", 0)
        try:
            boot.upload(image, lambda percent: phase("firmware-write", percent))
            return
        except InstallError as exc:
            if attempt == 2 or boot.menu(STICK_WAIT["boot"]) is None:
                raise InstallError(f"{exc} {back()}") from None
            say(f"• {exc} Noch ein Versuch.")


def stick_flash(device: Path, image: bytes, wanted: str, phase) -> tuple[str | None, str]:
    """Play the firmware image into the stick at device. Returns (its firmware before – None if it waited in its
    bootloader –, its firmware now). The stick's answers lead every step; InstallError says which one did not come."""
    line = SerialLine(device)
    try:
        boot, ezsp, before = Bootloader(line), Ezsp(AshLink(line)), None
        phase("firmware-enter")
        if ezsp.link.reset(STICK_WAIT["reset"]):
            before = ezsp.version()
            say(f"• Auf dem Stick: EmberZNet {before} (EZSP {ezsp.protocol})")
            if firmware_parts(before) >= firmware_parts(wanted):
                return before, before
            version = stick_launch(line, boot, ezsp)
        else:
            version = stick_waiting(line, boot)
        say(f"• Gecko Bootloader v{version}: spiele die Firmware auf")
        stick_upload(boot, image, phase, lambda: stick_back(
            line, boot, lambda: AshLink(line).reset(STICK_WAIT["reset"]),
            "Er wartet jetzt in seinem Flash-Modus, so startet Zigbee2MQTT nicht. Bitte noch einmal „Stick-Firmware "
            "aufspielen“ drücken."))
        phase("firmware-check")
        boot.run()
        time.sleep(1.0)
        line.quiet()
        ezsp = Ezsp(AshLink(line))
        if not ezsp.link.reset(STICK_WAIT["again"]):
            raise InstallError("Die neue Firmware meldet sich nicht – der Stick wartet in seinem Flash-Modus. Bitte noch "
                               "einmal „Stick-Firmware aufspielen“ drücken.")
        after = ezsp.version()
        say(f"• Der Stick hat jetzt EmberZNet {after} (EZSP {ezsp.protocol})")
        return before, after
    finally:
        line.close()


def thread_flash(device: Path, image: bytes, wanted: str, phase) -> tuple[str | None, str]:
    """Play the Thread firmware (OpenThread RCP) into the stick at device – from EmberZNet (as SONOFF sells it), from
    an older Thread firmware or from its bootloader. Returns (what it had before, e.g. "Zigbee-Firmware 7.4.5" – None
    if it waited in its bootloader –, its Thread firmware now, e.g. "2.4.4.0"). Like stick_flash, led by the stick's
    answers; the Thread firmware speaks Spinel."""
    line = SerialLine(device, name="Thread-Stick")
    try:
        boot, before = Bootloader(line), None
        phase("firmware-enter")
        text = Spinel(line).version(STICK_WAIT["spinel"])
        if text is not None:   # a Thread firmware already
            have = thread_version(text)
            before = f"Thread-Firmware {firmware_text(have)}" if have else "eine Thread-Firmware"
            say(f"• Auf dem Stick: {text}")
            if have and firmware_parts(have)[:3] >= firmware_parts(wanted)[:3]:
                return before, have
            Spinel(line).bootloader()
            time.sleep(0.5)
            line.quiet()
            version = boot.menu(STICK_WAIT["menu"])
            if version is None:
                raise InstallError("Die Thread-Firmware auf dem Stick öffnet ihren Flash-Modus nicht – so lässt sie sich "
                                   "von hier aus nicht erneuern. Sie läuft unverändert weiter.")
        else:
            ezsp = Ezsp(AshLink(line))
            if ezsp.link.reset(STICK_WAIT["reset"]):   # EmberZNet, as the stick comes from SONOFF
                zigbee = ezsp.version()
                before = f"Zigbee-Firmware {firmware_text(zigbee)}"
                say(f"• Auf dem Stick: EmberZNet {zigbee} (EZSP {ezsp.protocol}) – er bekommt die Thread-Firmware")
                version = stick_launch(line, boot, ezsp)
            else:
                version = stick_waiting(line, boot)
        say(f"• Gecko Bootloader v{version}: spiele die Thread-Firmware auf")
        stick_upload(boot, image, phase, lambda: stick_back(
            line, boot, lambda: Spinel(line).version(STICK_WAIT["spinel"]) is not None
            or AshLink(line).reset(STICK_WAIT["reset"]),
            "Er wartet jetzt in seinem Flash-Modus. Bitte noch einmal „Als Thread-Stick einrichten“ drücken."))
        phase("firmware-check")
        boot.run()
        time.sleep(1.0)
        line.quiet()
        text = Spinel(line).version(STICK_WAIT["again"])
        if text is None:
            raise InstallError("Die Thread-Firmware meldet sich nicht – der Stick wartet in seinem Flash-Modus. Bitte "
                               "noch einmal „Als Thread-Stick einrichten“ drücken.")
        say(f"• Der Stick hat jetzt: {text}")
        after = thread_version(text)
        if after is None:
            raise InstallError(f"Der Thread-Stick meldet danach „{text[:80]}“ – darin steht keine Version.")
        return before, after
    finally:
        line.close()


def stick_image(root: Path, maker: dict, kind: str, phase) -> tuple[dict, bytes]:
    """The newest firmware of this kind for the stick, as its maker's list says right now: loaded and checked (size,
    SHA-256) before anything else happens. Returns the list's entry and the file."""
    phase("firmware-load")
    found = stick_list(root, maker, fresh=True)
    if found["error"]:
        raise InstallError(found["error"])
    offer = found["newest" if kind == "zigbee" else kind]
    if offer is None:
        raise InstallError(f"In der Firmware-Liste von {maker['list'].split('/')[2]} steht keine passende "
                           f"{'Thread-' if kind == 'thread' else ''}Firmware für den {maker['model']}.")
    tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=root / ZIGBEE_DIR.lstrip("/")))
    try:
        path = tmp / "firmware.gbl"
        fetch_file(offer["url"], path, lambda percent: phase("firmware-load", percent), limit=FIRMWARE_LIMIT,
                   agent=STICK_AGENT)
        if path.stat().st_size != offer["size"]:
            raise InstallError(f"{offer['url']} ist nicht so groß, wie die Firmware-Liste sagt – nicht aufgespielt.")
        check_digest(path, "sha256", offer["sha256"], offer["url"])
        image = path.read_bytes()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    say(f"• {'Thread-' if kind == 'thread' else ''}Firmware {offer['version']} für den {maker['model']} geladen und "
        "geprüft")
    return offer, image


def zigbee_firmware(system: System, root: Path, status: dict, report) -> str:
    """„Stick-Firmware aufspielen“: the firmware for Zigbee2MQTT's stick – loaded and checked before anything stops –,
    played in while Zigbee2MQTT is stopped. Zigbee2MQTT starts again afterwards if it is meant to run, also when it did
    not work: with the old firmware it goes on as before."""
    if not (root / ZIGBEE_SERVICE_UNIT.lstrip("/")).exists():
        raise InstallError("Zigbee2MQTT ist noch nicht eingerichtet.")
    port = zigbee2mqtt_unit_port(root)
    maker = stick_maker(port)
    if maker is None:
        raise InstallError("Für diesen Zigbee-Stick kennt HoLiTherm keine Firmware.")
    if port not in [item["id"] for item in serial_ports(root)]:
        raise InstallError("Der Zigbee-Stick steckt nicht (mehr) am Pi.")

    def phase(name: str, progress: int | None = None) -> None:
        status.update(phase=name, step=FIRMWARE_STEPS.index(name) + 1, steps=len(FIRMWARE_STEPS), progress=progress)
        report()

    offer, image = stick_image(root, maker, "zigbee", phase)
    phase("firmware-stop")
    meant = system.ok("systemctl", "is-enabled", "--quiet", ZIGBEE_SERVICE)   # not stopped with „Anhalten“
    system.run("systemctl", "stop", ZIGBEE_SERVICE, check=False)
    try:
        before, after = stick_flash(root / "dev/serial/by-id" / port, image, offer["version"], phase)
    finally:
        if meant:
            phase("firmware-start")
            system.run("systemctl", "reset-failed", ZIGBEE_SERVICE, check=False)
            system.run("systemctl", "start", ZIGBEE_SERVICE, check=False)
            say("• Zigbee2MQTT startet wieder")
    again = " Zigbee2MQTT startet wieder." if meant else ""
    if before == after:
        return f"Der Zigbee-Stick hat die Firmware {firmware_text(after)} schon – es war nichts zu tun.{again}"
    if firmware_parts(after)[:3] != firmware_parts(offer["version"])[:3]:
        raise InstallError(f"Der Zigbee-Stick meldet danach die Firmware {firmware_text(after)} statt "
                           f"{offer['version']}.")
    was = f" (vorher {firmware_text(before)})" if before else ""
    return f"Der Zigbee-Stick hat jetzt die Firmware {firmware_text(after)}{was}.{again}"


def thread_stick(system: System, root: Path, port: str, status: dict, report) -> str:
    """„Als Thread-Stick einrichten“: a second stick – never Zigbee2MQTT's – gets the newest Thread firmware (OpenThread
    RCP) from its maker's list and is remembered as the Thread stick, the radio for a Thread border router (Matter).
    Zigbee goes on meanwhile: it uses the other stick."""
    zigbee = zigbee2mqtt_unit_port(root)
    if zigbee is None:
        raise InstallError("Erst Zigbee einrichten – der Thread-Stick ist ein zweiter Stick neben dem Zigbee-Stick.")
    if port == zigbee:
        raise InstallError("Das ist der Zigbee-Stick – er bleibt, wie er ist. Der Thread-Stick ist ein zweiter Stick.")
    maker = stick_maker(port)
    if maker is None:
        raise InstallError("Für diesen Stick kennt HoLiTherm keine Thread-Firmware.")
    if port not in [item["id"] for item in serial_ports(root)]:
        raise InstallError("Der Stick steckt nicht (mehr) am Pi.")

    def phase(name: str, progress: int | None = None) -> None:
        status.update(phase=name, step=THREAD_STEPS.index(name) + 1, steps=len(THREAD_STEPS), progress=progress)
        report()

    offer, image = stick_image(root, maker, "thread", phase)
    meant = router_unit_port(root) == port and system.ok("systemctl", "is-enabled", "--quiet", ROUTER_SERVICE)
    if router_unit_port(root) == port:   # the Thread router must let go of its stick
        system.run("systemctl", "stop", ROUTER_SERVICE, check=False)
    try:
        before, after = thread_flash(root / "dev/serial/by-id" / port, image, offer["version"], phase)
    finally:
        if meant:
            system.run("systemctl", "start", ROUTER_SERVICE, check=False)
            say("• Der Thread-Router startet wieder")
    write_system_file(root / THREAD_DIR.lstrip("/") / THREAD_STICK, (json.dumps(
        {"port": port, "firmware": after, "at": now_text()}, indent=1) + "\n").encode())
    if before == f"Thread-Firmware {firmware_text(after)}":
        return (f"Der Stick hat die Thread-Firmware {firmware_text(after)} schon – es war nichts aufzuspielen. Er ist "
                "jetzt der Thread-Stick.")
    if firmware_parts(after)[:3] != firmware_parts(offer["version"])[:3]:
        raise InstallError(f"Der Thread-Stick meldet danach die Firmware {firmware_text(after)} statt "
                           f"{offer['version']}.")
    was = f" (vorher {before})" if before else ""
    return f"Der Thread-Stick ist eingerichtet: Er hat jetzt die Thread-Firmware {firmware_text(after)}{was}."


# ---------------------------------------------------------------------- „Thread-Router einrichten“
# Matter devices with Thread need a Thread border router: a program that spans their radio network with the Thread stick
# and connects it to the home network. Ours is OpenThread's own (otbr-agent). It comes with HoLiTherm as a finished
# program (thread/, checked like every other file of a release, and once more against ROUTER_PROGRAM), so nothing is
# downloaded or built here. It runs as its own user; only root and the app reach its sockets in ROUTER_RUN. Its network
# – name, channel, key – is made here once and stays: the router keeps it in ROUTER_DATA, root one copy in THREAD_DIR (for
# another stick, whose number the router's own file carries in its name). The key is never shown or logged.
class RouterHTTP(http.client.HTTPConnection):
    """HTTP to the Thread router over its socket (a file)."""

    def __init__(self, path: Path, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def router_ask(root: Path, method: str, path: str, body: str | None = None, headers: dict | None = None,
               timeout: float = 10) -> tuple[int, str]:
    """Status and text of the router's answer. OSError if there is none."""
    link = RouterHTTP(root / ROUTER_RUN.lstrip("/") / "rest.sock", timeout)
    try:
        link.request(method, path, body=body, headers=headers or {})
        answer = link.getresponse()
        return answer.status, answer.read(1 << 16).decode("utf-8", "replace")
    except http.client.HTTPException as exc:
        raise OSError(f"unverständliche Antwort ({type(exc).__name__})") from None
    finally:
        link.close()


def router_command(root: Path, line: str, timeout: float = 10) -> list[str]:
    """What the router's own command line (its second socket) prints for this command. OSError if it does not answer,
    InstallError if it refuses."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as link:
        link.settimeout(timeout)
        link.connect(str(root / ROUTER_RUN.lstrip("/") / "wpan0.sock"))
        link.sendall(line.encode("ascii") + b"\n")
        text = b""
        while part := link.recv(4096):
            text += part
            lines = [found.removeprefix("> ").strip() for found in text.decode("utf-8", "replace").splitlines()]
            if "Done" in lines:
                return lines[:lines.index("Done")]
            wrong = next((found for found in lines if found.startswith("Error ")), None)
            if wrong:
                raise InstallError(f"Der Thread-Router versteht „{line}“ nicht ({wrong}).")
    raise OSError("Verbindung beendet")


def router_role(root: Path) -> str | None:
    """What the router is in its radio network: "leader", "router" or "child" – it stands –, "detached" while it still
    looks for it, "disabled"; None if the router does not answer."""
    try:
        code, text = router_ask(root, "GET", "/node/state", timeout=5)
        role = json.loads(text) if code == 200 else None
    except (OSError, ValueError):
        return None
    return role if isinstance(role, str) and re.fullmatch(r"[a-z]{1,20}", role) else None


def router_links(root: Path) -> list[str]:
    """The Pi's own network connections, cable before WLAN: over these the router reaches the home network – it takes the
    first one that is up. Not Tailscale's, not its own."""
    base, cable, wlan = root / "sys/class/net", [], []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    for name in names:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", name) and (base / name / "device").exists():
            wireless = (base / name / "wireless").exists() or (base / name / "phy80211").exists()
            (wlan if wireless else cable).append(name)
    return (cable + wlan)[:4]


def router_unit_port(root: Path) -> str | None:
    """The stick the router's service uses (its name under /dev/serial/by-id); None if the router is not set up."""
    try:
        text = (root / ROUTER_SERVICE_UNIT.lstrip("/")).read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"spinel\+hdlc\+uart:///dev/serial/by-id/([\w.:+-]{1,200})\?", text)
    return found.group(1) if found else None


def write_router_unit(root: Path, port: str) -> bool:
    """The router's service, with this stick and the Pi's network connections. True if the unit changed."""
    links = router_links(root)
    if not links:
        raise InstallError("Der Pi hat weder einen LAN-Anschluss noch WLAN – der Thread-Router braucht das Heimnetz.")
    path = root / ROUTER_SERVICE_UNIT.lstrip("/")
    text = ROUTER_UNIT_TEMPLATE.format(user=ROUTER_USER, group=NAME, run=ROUTER_RUN, run_name=os.path.basename(ROUTER_RUN),
                                       links=" ".join(links), backbones=" ".join(f"-B {link}" for link in links),
                                       stick=f"/dev/serial/by-id/{port}", base=ROUTER_DIR, data=ROUTER_DATA,
                                       baud=STICK_BAUD)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    write_system_file(path, text.encode())
    return True


def write_router_program(root: Path, source: Path) -> bool:
    """The router's program from HoLiTherm's folder source, unpacked and checked. True if it was not there yet."""
    path, wanted = root / ROUTER_DIR.lstrip("/") / "otbr-agent", ROUTER_PROGRAM["sha256"]
    try:
        if hashlib.sha256(path.read_bytes()).hexdigest() == wanted:
            return False
    except OSError:
        pass
    import lzma
    try:
        with lzma.open(source / ROUTER_PROGRAM["file"]) as fh:
            program = fh.read(ROUTER_PROGRAM["size"] + 1)
    except (OSError, EOFError, lzma.LZMAError) as exc:
        raise InstallError(f"Das Programm des Thread-Routers lässt sich nicht auspacken ({exc}).") from None
    if hashlib.sha256(program).hexdigest() != wanted:
        raise InstallError("Das Programm des Thread-Routers ist beschädigt – bitte HoLiTherm noch einmal aktualisieren.")
    write_system_file(path, program, 0o755)
    return True


def router_user(system: System, root: Path) -> None:
    """The user that runs the router – without login, with access to the USB stick (group dialout) – and its data
    folder (0700)."""
    if not system.user_exists(ROUTER_USER):
        system.run("useradd", "--system", "--user-group", "--groups", "dialout", "--home-dir", ROUTER_DATA,
                   "--no-create-home", "--shell", "/usr/sbin/nologin", ROUTER_USER)
        say(f"• Benutzer „{ROUTER_USER}“ für den Thread-Router angelegt")
    data = root / ROUTER_DATA.lstrip("/")
    data.parent.mkdir(parents=True, exist_ok=True)
    os.close(open_folder(data, system, user=ROUTER_USER, mode=0o700))


def router_dataset(text: str) -> dict[int, bytes] | None:
    """A Thread network as its members keep it (hex): {kind: value}, e.g. 3 = its name, 5 = its key. None if it is none."""
    try:
        data = bytes.fromhex(text.strip())
    except ValueError:
        return None
    found, pos = {}, 0
    while pos + 2 <= len(data):
        kind, length = data[pos], data[pos + 1]
        found[kind] = data[pos + 2:pos + 2 + length]
        pos += 2 + length
    return found if pos == len(data) and len(found.get(0, b"")) == 3 and len(found.get(5, b"")) == 16 else None


def router_kept(root: Path) -> dict | None:
    """The router's network as root keeps it: {"name", "channel", "dataset" (hex, with the key: never out of here)}."""
    try:
        return router_noted((root / THREAD_DIR.lstrip("/") / ROUTER_NETWORK).read_bytes())
    except OSError:
        return None


def router_noted(data: bytes) -> dict | None:
    """The content of ROUTER_NETWORK, checked."""
    try:
        dataset = json.loads(data)["dataset"].strip().lower()
        parts = router_dataset(dataset)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if parts is None:
        return None
    return {"name": parts.get(3, b"").decode("utf-8", "replace")[:16], "channel": int.from_bytes(parts[0][1:], "big"),
            "dataset": dataset}


def router_quietest(root: Path) -> int:
    """The radio channel for a new network: of ROUTER_CHANNELS – not the one our Zigbee uses – the one on which the stick
    hears least, five times 0.3 seconds each. If it cannot listen, the first of them."""
    zigbee = zigbee_network(root)["channel"]
    channels = [channel for channel in ROUTER_CHANNELS if channel != zigbee]
    heard: dict[int, list[int]] = {channel: [] for channel in channels}
    try:
        for _ in range(5):
            for channel in channels:
                for line in router_command(root, f"scan energy 300 {channel}"):
                    if found := re.fullmatch(rf"\|\s*{channel}\s*\|\s*(-?\d{{1,3}})\s*\|", line):
                        heard[channel].append(int(found.group(1)))
    except (OSError, InstallError) as exc:
        say(f"• Funkkanäle ließen sich nicht abhören ({exc})")
        return channels[0]
    level = {channel: round(sum(found) / len(found)) for channel, found in heard.items() if found}
    say("• Am Stick zu hören: " + ", ".join(f"Kanal {channel} {value} dBm" for channel, value in level.items()))
    return min(level, key=level.get) if len(level) == len(channels) else channels[0]


def router_network(system: System, root: Path, phase) -> dict:
    """The router's radio network: the one it has – else the one root kept, else a new one with a random key on the
    quietest channel. Root keeps a copy. Returns {"name", "channel"}."""
    def dataset() -> str | None:
        code, text = router_ask(root, "GET", "/node/dataset/active", headers={"Accept": "text/plain"})
        if code == 204:
            return None
        if code != 200 or router_dataset(text) is None:
            raise InstallError(f"Der Thread-Router nennt sein Funknetz nicht (Antwort {code}).")
        return text.strip().lower()

    def give(body: str, kind: str) -> None:
        code, _ = router_ask(root, "PUT", "/node/dataset/active", body, {"Content-Type": kind, "If-None-Match": "*"})
        if code not in (200, 201):
            raise InstallError(f"Der Thread-Router hat das Funknetz nicht angenommen (Antwort {code}).")

    found, kept = dataset(), router_kept(root)
    if found is None and kept is not None:
        phase("router-network")
        say(f"• Das Thread-Netz von früher, „{kept['name']}“, bekommt der Router zurück")
        give(kept["dataset"], "text/plain")
        found = dataset()
    elif found is None:
        phase("router-channel")
        channel, name = router_quietest(root), f"HoLiTherm-{secrets.token_hex(2).upper()}"
        phase("router-network")
        give(json.dumps({"networkName": name, "channel": channel}), "application/json")
        found = dataset()
        say(f"• Neues Thread-Netz „{name}“ auf Funkkanal {channel} – den Schlüssel hat der Router gewürfelt")
    if found is None:
        raise InstallError("Der Thread-Router hat sein Funknetz nicht behalten.")
    if kept is None or kept["dataset"] != found:
        write_root_secret(root / THREAD_DIR.lstrip("/") / ROUTER_NETWORK, json.dumps({"dataset": found, "at": now_text()}) + "\n")
    kept = router_kept(root)
    return {"name": kept["name"], "channel": kept["channel"]}


def router_wait(system: System, done, seconds: int) -> bool:
    """Until done() says yes, at most this long – done() itself may take a while when the router does not answer."""
    deadline = time.monotonic() + seconds
    for _ in range(seconds):
        if done():
            return True
        if time.monotonic() >= deadline:
            return False
        system.sleep(1)
    return False


def router_forwarding(root: Path) -> Path:
    return root / "proc/sys/net/ipv6/conf/all/forwarding"


def router_forwarding_back(root: Path) -> None:
    """The Pi passes on no IPv6 any more – unless it did so before the router came."""
    try:
        before = json.loads((root / THREAD_DIR.lstrip("/") / ROUTER_BEFORE).read_text(encoding="utf-8"))
        if before == {"forwarding": 0}:
            router_forwarding(root).write_text("0\n", encoding="ascii")
    except (OSError, ValueError):
        pass


def router_secrets(root: Path) -> set[str]:
    """The router's network in the forms it could show up in: as a whole, its key and the key made from its password."""
    kept = router_kept(root)
    if kept is None:
        return set()
    parts = router_dataset(kept["dataset"])
    values = [kept["dataset"], *(parts[kind].hex() for kind in (4, 5) if parts.get(kind))]
    return {form for value in values for form in (value, value.upper())}


def thread_router(system: System, root: Path, folder: int, status: dict, report) -> str:
    """„Thread-Router einrichten“: program, user, service – started now and at every start of the Pi – and its radio
    network. Again, everything that is there stays: the network, too. A first setup that fails leaves nothing running."""
    def phase(name: str) -> None:
        status.update(phase=name, step=ROUTER_STEPS.index(name) + 1, steps=len(ROUTER_STEPS), progress=None)
        report()

    phase("router-check")
    port = (thread_kept(root) or {}).get("port")
    if port is None:
        raise InstallError("Erst einen Thread-Stick einrichten – der Router funkt über ihn.")
    if debian_arch(system) != ROUTER_PROGRAM["arch"]:
        raise InstallError("Den Thread-Router gibt es bisher nur für den Raspberry Pi mit 64-Bit-System.")
    if port not in [item["id"] for item in serial_ports(root)]:
        raise InstallError("Der Thread-Stick steckt nicht (mehr) am Pi.")
    try:
        forwarding = int(router_forwarding(root).read_text(encoding="ascii"))
    except (OSError, ValueError):
        raise InstallError("Auf diesem Pi ist IPv6 abgeschaltet – der Thread-Router braucht es.") from None
    first = router_unit_port(root) is None
    before = root / THREAD_DIR.lstrip("/") / ROUTER_BEFORE
    if first and not before.exists():
        write_system_file(before, (json.dumps({"forwarding": forwarding}) + "\n").encode())
    try:
        phase("router-program")
        write_router_program(root, Path(__file__).resolve().parent)
        router_user(system, root)
        write_router_unit(root, port)
        say(f"• OpenThread Border Router {ROUTER_PROGRAM['version']} als Dienst {ROUTER_SERVICE} mit dem Stick {port}")
        phase("router-start")
        system.run("systemctl", "daemon-reload")
        system.run("systemctl", "enable", ROUTER_SERVICE)
        try:
            system.run("systemctl", "restart", ROUTER_SERVICE)
        except CommandError as exc:
            raise InstallError(f"Der Thread-Router startet nicht ({first_line(exc.detail) or 'ohne Meldung'}).") from None
        if not router_wait(system, lambda: router_role(root) is not None, 60):
            raise InstallError("Der Thread-Router meldet sich nicht – wahrscheinlich antwortet ihm der Thread-Stick nicht.")
        try:
            network = router_network(system, root, phase)
            phase("router-wait")
            if router_role(root) == "disabled" and router_ask(root, "PUT", "/node/state", '"enable"', {
                    "Content-Type": "application/json"})[0] != 200:
                raise InstallError("Der Thread-Router schaltet sein Funknetz nicht ein.")
        except OSError as exc:
            raise InstallError(f"Der Thread-Router antwortet nicht mehr ({exc}).") from None
        if not router_wait(system, lambda: router_role(root) in ROUTER_UP, 90):
            raise InstallError("Das Funknetz des Thread-Routers steht nach anderthalb Minuten noch nicht.")
    except (InstallError, OSError) as exc:
        details = service_log(system, root, folder, ROUTER_SERVICE)
        if first:   # nothing half set up stays behind; the network it may have made is kept for the next try
            router_remove(system, root)
        raise StepFailed(str(exc), details) from None
    return f"Der Thread-Router läuft: Funknetz „{network['name']}“ auf Kanal {network['channel']}."


def router_switch(system: System, root: Path, on: bool) -> str:
    """„Starten“ and „Anhalten“ of the Thread router – also for the next start of the Pi. Its network stays."""
    if router_unit_port(root) is None:
        raise InstallError("Der Thread-Router ist noch nicht eingerichtet.")
    if on:
        system.run("systemctl", "reset-failed", ROUTER_SERVICE, check=False)
        system.run("systemctl", "enable", "--now", ROUTER_SERVICE)
        return "Der Thread-Router startet."
    system.run("systemctl", "disable", "--now", ROUTER_SERVICE)
    router_forwarding_back(root)
    return "Der Thread-Router ist angehalten."


def router_remove(system: System, root: Path, keep_data: bool = True) -> str:
    """„Entfernen“: the router's service and program. Its network stays – set up anew, the router has it again, and the
    devices in it need nothing – unless keep_data is False."""
    system.run("systemctl", "disable", "--now", ROUTER_SERVICE, check=False)
    unit = root / ROUTER_SERVICE_UNIT.lstrip("/")
    if unit.exists():
        unit.unlink()
        system.run("systemctl", "daemon-reload", check=False)
    router_forwarding_back(root)
    (root / THREAD_DIR.lstrip("/") / ROUTER_BEFORE).unlink(missing_ok=True)
    shutil.rmtree(root / ROUTER_DIR.lstrip("/"), ignore_errors=True)
    if not keep_data:
        shutil.rmtree(root / ROUTER_DATA.lstrip("/"), ignore_errors=True)
        (root / THREAD_DIR.lstrip("/") / ROUTER_NETWORK).unlink(missing_ok=True)
        system.run("userdel", ROUTER_USER, check=False)
    return "Der Thread-Router ist entfernt. Sein Funknetz ist gemerkt, falls du ihn wieder einrichtest."


def refresh_router(system: System, root: Path, release: Path) -> bool:
    """At an update of HoLiTherm: the Thread router – if it is set up – with this version's program and service. True if
    something changed. Whatever is wrong with it, the update goes on."""
    port = router_unit_port(root)
    if port is None:
        return False
    try:
        program, unit = write_router_program(root, release), write_router_unit(root, port)
        return program or unit
    except (InstallError, OSError) as exc:
        say(f"⚠ Der Thread-Router bleibt, wie er ist: {exc}")
        return False


def router_counters(root: Path) -> dict | None:
    """How often the stick failed the router since the Pi's last start, as the router counts it in its data folder:
    {"timeouts" (no answer), "resets" (started anew by itself), "restored" (the router carried on at once), "errors"
    (garbled messages)}. The folder belongs to ROUTER_USER, so nothing in it is trusted."""
    try:
        folder = os.open(root / ROUTER_DATA.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        found = []
        for name in os.listdir(folder)[:50]:   # one file for each stick it ever had: the newest
            if re.fullmatch(r"\d{1,3}_[0-9a-fA-F]{16}-tmp\.data", name) and (fd := open_file(folder, name)) is not None:
                with os.fdopen(fd, "rb") as fh:
                    found.append((os.fstat(fh.fileno()).st_mtime, fh.read(4096)))
    except (InstallError, OSError):
        return None
    finally:
        os.close(folder)
    data, pos = max(found)[1] if found else b"", 0
    while pos + 4 <= len(data):   # entries of kind, length (two bytes each) and value; kind 2 = the four counters
        kind, length = int.from_bytes(data[pos:pos + 2], "little"), int.from_bytes(data[pos + 2:pos + 4], "little")
        value, pos = data[pos + 4:pos + 4 + length], pos + 4 + length
        if kind == 2 and len(value) == 16:
            return dict(zip(("timeouts", "resets", "restored", "errors"),
                            (int.from_bytes(value[at:at + 4], "little") for at in range(0, 16, 4))))
    return None


def router_text(root: Path) -> str:
    """The Thread router in one line, for „Protokoll speichern“."""
    if router_unit_port(root) is None:
        return "nicht eingerichtet"
    kept, counters = router_kept(root), router_counters(root)
    return (f"{ROUTER_PROGRAM['version']}, Zustand {router_role(root) or 'antwortet nicht'}"
            + (f", Netz „{kept['name']}“ auf Kanal {kept['channel']}" if kept else "")
            + (f" – der Stick seit dem Start des Pi: {counters['timeouts']}-mal keine Antwort, {counters['resets']}-mal von "
               f"selbst neu gestartet, {counters['restored']}-mal gleich weitergefunkt, {counters['errors']} unlesbare "
               "Nachrichten" if counters else ""))


def router_view(system: System, root: Path, folder: int | None) -> dict:
    """For the app: whether this Pi can have the Thread router, its service, its network and how often the stick failed
    it. Its last messages only while it is meant to run but its network does not stand."""
    state = service_state(system, root, folder, ROUTER_SERVICE, ROUTER_SERVICE_UNIT)
    kept = router_kept(root) or {}
    if state["enabled"] and state["log"] is None and router_role(root) not in ROUTER_UP:
        state["log"] = service_log(system, root, folder, ROUTER_SERVICE) or None
    return {**state, "arch_ok": debian_arch(system) == ROUTER_PROGRAM["arch"], "version": ROUTER_PROGRAM["version"],
            "port": router_unit_port(root), "name": kept.get("name"), "channel": kept.get("channel"),
            "counters": router_counters(root) if state["present"] else None}


# ---------------------------------------------------------------------- „Matter-Programm einrichten“
# The Matter controller: matterjs-server, a Node.js program of the matter.js project (Apache-2.0). It pairs Matter devices –
# in the home network, or factory-new ones over the Pi's Bluetooth – and works them; the app talks to it over a socket on
# this Pi (MATTER_RUN). It is loaded from npmjs.org, all of its packages against the checksums in HoLiTherm's own
# matter/package-lock.json (npm ci), without running any of their install scripts. It belongs to and runs as a user of its
# own that may do nothing else on the Pi. Its Node.js is Zigbee2MQTT's version in a folder of its own: hard links where
# that one is there already – nothing is loaded twice, and „Entfernen“ of one leaves the other alone.
def matter_files(release: Path) -> dict[str, bytes]:
    """package.json and package-lock.json from this version of HoLiTherm: what npm loads."""
    try:
        return {PurePosixPath(name).name: (release / name).read_bytes() for name in MATTER_PROGRAM["files"]}
    except OSError as exc:
        raise InstallError(f"Die Liste der Bausteine des Matter-Programms fehlt ({exc.strerror}) – bitte HoLiTherm noch "
                           "einmal aktualisieren.") from None


def matter_wanted(release: Path) -> str | None:
    """What „installed“ must say for the Matter program to be this version's: the checksum of its package list."""
    try:
        return hashlib.sha256(matter_files(release)["package-lock.json"]).hexdigest()
    except InstallError:
        return None


def matter_set_up(root: Path) -> bool:
    return (root / MATTER_SERVICE_UNIT.lstrip("/")).exists()


def matter_radio(root: Path) -> bool:
    """The Pi has Bluetooth: factory-new Matter devices can be paired."""
    return (root / "sys/class/bluetooth/hci0").exists()


def matter_bluetooth(system: System, root: Path, info: dict) -> None:
    """What the program needs to use the Pi's Bluetooth: BlueZ (Raspberry Pi OS brings it), and the radio switched on.
    Without – no Bluetooth in this Pi, or something is wrong with it – Matter still works, only factory-new devices
    cannot be paired: so nothing here stops the setup."""
    if not matter_radio(root):
        say("• Dieser Pi hat kein Bluetooth – anlernen lassen sich nur Geräte, die schon im Heimnetz sind")
        return
    if package_version(system, "bluez") is None:
        say("• Installiere BlueZ (Bluetooth) …")
        system.run(*APT, "update", check=False, env=apt_env())   # a broken other archive must not stop us
        try:
            system.run(*APT, "install", "-y", "--no-install-recommends", "bluez", env=apt_env())
            info["bluez_ours"] = True   # „Entfernen“ takes it away again
        except CommandError as exc:
            say(f"  ! BlueZ ließ sich nicht installieren ({apt_reason(exc.detail)}) – weiter ohne Bluetooth")
            return
    base = root / "sys/class/rfkill"
    try:
        for entry in sorted(os.listdir(base)):   # switched off by software („airplane mode“)
            if ((base / entry / "type").read_text(encoding="ascii").strip() == "bluetooth"
                    and (base / entry / "soft").read_text(encoding="ascii").strip() == "1"):
                (base / entry / "soft").write_text("0\n", encoding="ascii")
                say("• Bluetooth eingeschaltet")
    except (OSError, ValueError):
        pass
    system.run("systemctl", "enable", "--now", "bluetooth", check=False)


def matter_account(system: System) -> None:
    """The user that loads and runs the Matter program – without login, without any group of its own."""
    if not system.user_exists(MATTER_USER):
        system.run("useradd", "--system", "--user-group", "--home-dir", MATTER_DATA, "--no-create-home", "--shell",
                   "/usr/sbin/nologin", MATTER_USER)
        say(f"• Benutzer „{MATTER_USER}“ für das Matter-Programm angelegt")


def matter_user(system: System, root: Path, base: Path) -> None:
    """That user and its folders: MATTER_DATA (0700) and base/work, where npm keeps what it is loading."""
    matter_account(system)
    data = root / MATTER_DATA.lstrip("/")
    data.parent.mkdir(parents=True, exist_ok=True)
    os.close(open_folder(data, system, user=MATTER_USER, mode=0o700))
    work = base / "work"
    shutil.rmtree(work, ignore_errors=True)   # left behind by an interrupted setup
    work.mkdir(mode=0o700)
    system.lchown(work, MATTER_USER)


def matter_node_there(root: Path) -> bool:
    """The Node.js of this version of HoLiTherm is on the Pi already – Zigbee2MQTT's or the Matter program's own."""
    name = f"node-v{ZIGBEE_PARTS['node']['version']}"
    return any((root / folder.lstrip("/") / name / "bin" / "node").is_file() for folder in (MATTER_DIR, ZIGBEE_DIR))


def matter_node(system: System, root: Path, base: Path, arch: str, progress) -> None:
    """Node.js to base/node-v<version>: Zigbee2MQTT's, linked, if it is there – otherwise from nodejs.org."""
    name = f"node-v{ZIGBEE_PARTS['node']['version']}"
    have, folder = root / ZIGBEE_DIR.lstrip("/") / name, base / name
    if (have / "bin" / "node").is_file() and not folder.exists():
        try:
            shutil.copytree(have, folder, symlinks=True, copy_function=os.link)
        except (OSError, shutil.Error):
            shutil.rmtree(folder, ignore_errors=True)
    zigbee_node(system, base, arch, progress, MATTER_USER)


def matter_fetch(system: System, base: Path, files: dict[str, bytes]) -> Path:
    """The Matter program into a new folder base/matter-server-<version>-<n>: npm loads exactly the packages of our list,
    each checked against its checksum there. The one in use stays as it is until the new one is ready."""
    numbers = [int(m.group(1)) for p in base.iterdir() if (m := re.fullmatch(r"matter-server-.+-(\d+)", p.name))]
    project = base / f"matter-server-{MATTER_PROGRAM['version']}-{max(numbers, default=0) + 1}"
    project.mkdir(mode=0o755)
    try:
        for name, data in files.items():
            write_system_file(project / name, data)
        system.chown_tree(project, MATTER_USER)
        cmd = (str(base / "node" / "bin" / "node"), str(base / "node" / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"),
               "ci", "--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund", "--no-update-notifier")
        code, out = system.run_as(MATTER_USER, cmd, cwd=project, env=zigbee_env(base), timeout=30 * 60)
        lines = [line.rstrip() for line in out.splitlines() if line.strip()]
        for line in lines[-20:]:
            say(f"  {line}")
        if code:
            raise StepFailed(f"Die Bausteine des Matter-Programms ließen sich nicht laden ({pnpm_reason(out, code)}).",
                             "\n".join(lines[-40:])[-4000:])
        if not (project / MATTER_BIN).is_file():
            raise InstallError("Das Matter-Programm ist nach dem Laden unvollständig.")
    except BaseException:
        shutil.rmtree(project, ignore_errors=True)
        raise
    return project


def write_matter_unit(root: Path) -> bool:
    """The program's service and the script that starts it, for the Pi's network connections. True if one changed."""
    links = router_links(root)
    if not links:
        raise InstallError("Der Pi hat weder einen LAN-Anschluss noch WLAN – Matter braucht das Heimnetz.")
    changed = False
    for name, template in ((MATTER_SERVICE_UNIT, MATTER_UNIT_TEMPLATE), (f"{MATTER_DIR}/start.sh", MATTER_START_TEMPLATE)):
        path = root / name.lstrip("/")
        text = template.format(user=MATTER_USER, group=NAME, run=MATTER_RUN, run_name=os.path.basename(MATTER_RUN),
                               base=MATTER_DIR, data=MATTER_DATA, router=ROUTER_SERVICE, links=" ".join(links),
                               program=MATTER_BIN)
        try:
            if path.read_text(encoding="utf-8") == text:
                continue
        except OSError:
            pass
        write_system_file(path, text.encode())
        changed = True
    return changed


def matter_way(root: Path, link: str) -> Path:
    """Linux's setting for a network connection: up to which length it takes an announced way to another network."""
    return root / "proc/sys/net/ipv6/conf" / link / "accept_ra_rt_info_max_plen"


def matter_way_open(root: Path, link: str) -> bool:
    try:
        return int(matter_way(root, link).read_text(encoding="ascii")) >= 64
    except (OSError, ValueError):
        return False


def matter_ways(system: System, root: Path) -> None:
    """From now on and after every start, the Pi takes the way to the devices of another Thread router at home – an Apple
    TV, a HomePod (MATTER_SYSCTL_TEMPLATE). No service restarts for it. Whatever is wrong with it stops nothing: all the
    other Matter devices work without."""
    links, path = router_links(root), root / MATTER_SYSCTL.lstrip("/")
    text = (MATTER_SYSCTL_TEMPLATE + "".join(MATTER_SYSCTL_LINE.format(link=link) for link in links)).encode()
    try:
        if not path.exists() or path.read_bytes() != text:
            write_system_file(path, text)
    except OSError as exc:
        say(f"  ! Thread-Geräte an einem Apple TV oder HomePod sind nicht erreichbar: {MATTER_SYSCTL} lässt sich nicht "
            f"schreiben ({exc.strerror})")
        return
    for link in links:
        if matter_way_open(root, link):
            continue
        try:
            matter_way(root, link).write_text("64\n", encoding="ascii")
        except OSError:   # this Linux does not know such ways, or the connection has just gone
            continue
        system.ask_routers(link)   # otherwise the way comes with the next announcement, up to ten minutes later


def matter_ways_back(root: Path) -> None:
    """Linux listens to such announcements no more, as before the Matter program came."""
    path = root / MATTER_SYSCTL.lstrip("/")
    if not path.exists():
        return
    path.unlink()
    for link in router_links(root):
        try:
            matter_way(root, link).write_text("0\n", encoding="ascii")
        except OSError:
            pass


def matter_answers(root: Path) -> bool:
    """The program greets at its socket (a WebSocket): its first message names its version."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(5)
        try:
            sock.connect(str(root / MATTER_RUN.lstrip("/") / "ws.sock"))
            sock.sendall(b"GET /ws HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         b"Sec-WebSocket-Key: " + binascii.b2a_base64(secrets.token_bytes(16), newline=False)
                         + b"\r\nSec-WebSocket-Version: 13\r\n\r\n")
            got = b""
            while b"schema_version" not in got:
                part = sock.recv(4096)
                if not part or len(got) > 1 << 16:
                    return False
                got += part
        except OSError:
            return False
    return got.startswith(b"HTTP/1.1 101 ")


def matter_setup(system: System, root: Path, folder: int, status: dict, report) -> str:
    """„Matter-Programm einrichten“: Bluetooth, Node.js, the program, its service – started now and at every start of the
    Pi. Again – also after an update of HoLiTherm that brings a newer one – only what is missing; the paired devices stay.
    A first setup that fails leaves nothing behind, a later one the program as it was."""
    release = Path(__file__).resolve().parent

    def phase(name: str) -> None:
        status.update(phase=name, step=MATTER_STEPS.index(name) + 1, steps=len(MATTER_STEPS), progress=None)
        report()

    def progress(percent: int) -> None:
        status["progress"] = percent
        report()

    phase("matter-check")
    base, arch, first = root / MATTER_DIR.lstrip("/"), debian_arch(system), not matter_set_up(root)
    if arch not in NODE_ARCH:
        raise InstallError("Für Matter braucht der Pi ein 64-Bit-System (Raspberry Pi OS 64-bit)"
                           + (f" – hier läuft „{arch}“." if arch else "."))
    if not router_forwarding(root).exists():
        raise InstallError("Auf diesem Pi ist IPv6 abgeschaltet – Matter braucht es.")
    free = free_mb(base)
    if free is not None and free < MATTER_FREE_MB:
        raise InstallError(f"Auf der Speicherkarte sind nur noch {free} MB frei – das Matter-Programm braucht etwa "
                           f"{MATTER_FREE_MB} MB.")
    files, wanted = matter_files(release), matter_wanted(release)
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o755)
    info, link = zigbee_info(base), base / "matter-server"
    before = link.resolve() if link.is_symlink() else None
    try:
        phase("matter-bluetooth")
        matter_bluetooth(system, root, info)
        write_zigbee_info(base, info)
        matter_user(system, root, base)
        phase("matter-node")
        say(f"• Node.js {ZIGBEE_PARTS['node']['version']} …")
        matter_node(system, root, base, arch, progress)
        if info.get("lock") == wanted and before is not None and (before / MATTER_BIN).is_file():
            say(f"• Das Matter-Programm {MATTER_PROGRAM['version']} ist schon da")
        else:
            phase("matter-program")
            say(f"• Matter-Programm {MATTER_PROGRAM['version']} …")
            switch_link(link, matter_fetch(system, base, files))
        phase("matter-start")
        write_matter_unit(root)
        matter_ways(system, root)
        system.run("systemctl", "daemon-reload")
        system.run("systemctl", "enable", MATTER_SERVICE)
        try:
            system.run("systemctl", "restart", MATTER_SERVICE)
        except CommandError as exc:
            raise InstallError(f"Das Matter-Programm startet nicht ({first_line(exc.detail) or 'ohne Meldung'}).") from None
        if not router_wait(system, lambda: matter_answers(root), 90):
            raise InstallError("Das Matter-Programm meldet sich nach anderthalb Minuten noch nicht.")
    except (InstallError, OSError) as exc:
        details = getattr(exc, "details", "") or (
            service_log(system, root, folder, MATTER_SERVICE) if status.get("phase") == "matter-start" else "")
        if first:   # nothing half set up stays behind
            matter_remove(system, root)
        else:
            if before is not None and link.resolve() != before:   # the new one does not start: back to the one before
                switch_link(link, before)
                system.run("systemctl", "restart", MATTER_SERVICE, check=False)
            prune_zigbee(base)
        raise StepFailed(str(exc), details) from None
    finally:
        shutil.rmtree(base / "work", ignore_errors=True)
    info.update(matter=MATTER_PROGRAM["version"], lock=wanted, node=ZIGBEE_PARTS["node"]["version"], installed=now_text())
    write_zigbee_info(base, info)
    prune_zigbee(base)
    return f"Das Matter-Programm {MATTER_PROGRAM['version']} läuft."


def matter_switch(system: System, root: Path, on: bool) -> str:
    """„Starten“ and „Anhalten“ of the Matter program – also for the next start of the Pi. The paired devices stay."""
    if not matter_set_up(root):
        raise InstallError("Das Matter-Programm ist noch nicht eingerichtet.")
    if on:
        system.run("systemctl", "reset-failed", MATTER_SERVICE, check=False)
        system.run("systemctl", "enable", "--now", MATTER_SERVICE)
        return "Das Matter-Programm startet."
    system.run("systemctl", "disable", "--now", MATTER_SERVICE)
    return "Das Matter-Programm ist angehalten."


def matter_remove(system: System, root: Path, keep_data: bool = True) -> str:
    """„Entfernen“: the program, its Node.js and its service – and BlueZ if it came with them. The Matter network with the
    paired devices stays – set up anew, the program works them again – unless keep_data is False."""
    base = root / MATTER_DIR.lstrip("/")
    ours = zigbee_info(base).get("bluez_ours")
    system.run("systemctl", "disable", "--now", MATTER_SERVICE, check=False)
    unit = root / MATTER_SERVICE_UNIT.lstrip("/")
    if unit.exists():
        unit.unlink()
        system.run("systemctl", "daemon-reload", check=False)
    matter_ways_back(root)
    shutil.rmtree(base, ignore_errors=True)
    if ours and package_version(system, "bluez"):
        say("• Entferne BlueZ …")
        system.run(*APT, "purge", "-y", "bluez", check=False, env=apt_env())
    if not keep_data:
        shutil.rmtree(root / MATTER_DATA.lstrip("/"), ignore_errors=True)
        system.run("userdel", MATTER_USER, check=False)
    return "Das Matter-Programm ist entfernt. Die angelernten Geräte sind gemerkt, falls du es wieder einrichtest."


def refresh_matter(system: System, root: Path) -> bool:
    """At an update of HoLiTherm: the Matter program's service – if it is set up – from this version's templates. True if
    something changed for which it has to restart. A newer program is loaded only when the app asks for it. Whatever is
    wrong, the update goes on."""
    try:
        if not matter_set_up(root):
            return False
        changed = write_matter_unit(root)
        matter_ways(system, root)
        return changed
    except (InstallError, OSError) as exc:
        say(f"⚠ Das Matter-Programm bleibt, wie es ist: {exc}")
        return False


def matter_text(system: System, root: Path) -> str:
    """The Matter program in one line, for „Protokoll speichern“."""
    if not matter_set_up(root):
        return "nicht eingerichtet"
    active = system.run("systemctl", "is-active", MATTER_SERVICE, check=False) or "?"
    ways = [link for link in router_links(root) if matter_way_open(root, link)]
    return (f"{zigbee_info(root / MATTER_DIR.lstrip('/')).get('matter') or '?'}, Dienst {active}, "
            f"Bluetooth {'vorhanden' if matter_radio(root) else 'nicht vorhanden'}, "
            f"Wege zu anderen Thread-Netzen: {'angenommen über ' + ', '.join(ways) if ways else 'nicht angenommen'}")


def matter_view(system: System, root: Path, folder: int | None) -> dict:
    """For the app: whether this Pi can have the Matter program, its service and version, whether HoLiTherm brings a newer
    one („outdated“), what setting it up would load, and whether there is Bluetooth for factory-new devices."""
    base, state = root / MATTER_DIR.lstrip("/"), service_state(system, root, folder, MATTER_SERVICE, MATTER_SERVICE_UNIT)
    info, wanted = zigbee_info(base), matter_wanted(Path(__file__).resolve().parent)
    if state["active"] and state["log"] is None and not matter_answers(root):
        state["log"] = service_log(system, root, folder, MATTER_SERVICE) or None
    return {**state, "arch_ok": debian_arch(system) in NODE_ARCH, "version": info.get("matter") if state["present"] else None,
            "wanted": MATTER_PROGRAM["version"], "outdated": state["present"] and info.get("lock") != wanted,
            "load_mb": 21 if matter_node_there(root) else 80, "free_mb": free_mb(base), "need_mb": MATTER_FREE_MB,
            "bluetooth": matter_radio(root)}


# ---------------------------------------------------------------------- „Kamera-Programm einrichten“
# go2rtc fetches the live picture of a camera in the home network and hands it to the app over a socket on this Pi
# (CAMERA_RUN), as the browser takes it, without converting it – and only while someone looks. It is one file from its
# releases on GitHub, checked against the checksum in CAMERA_PROGRAM. Which cameras there are, only the app knows
# (heizapp/kamera.py): it names one when its picture is wanted; go2rtc keeps it in memory. There is nothing to keep on
# removal.
def camera_set_up(root: Path) -> bool:
    return (root / CAMERA_SERVICE_UNIT.lstrip("/")).exists()


def camera_user(system: System) -> None:
    """The user that runs the camera program – without login, home and any group of its own."""
    if not system.user_exists(CAMERA_USER):
        system.run("useradd", "--system", "--user-group", "--home-dir", "/nonexistent", "--no-create-home", "--shell",
                   "/usr/sbin/nologin", CAMERA_USER)
        say(f"• Benutzer „{CAMERA_USER}“ für das Kamera-Programm angelegt")


def camera_fetch(base: Path, arch: str, progress) -> Path:
    """The program of this version of HoLiTherm: base/go2rtc-<version> – loaded and checked, unless it is there."""
    program = base / f"go2rtc-{CAMERA_PROGRAM['version']}"
    expected, url = CAMERA_PROGRAM["sha256"][arch], CAMERA_URL.format(version=CAMERA_PROGRAM["version"], arch=arch)
    if program.is_file():
        try:
            check_digest(program, "sha256", expected, url)   # deleted if it is not the right one
            return program
        except InstallError:
            pass
    new = base / ".download-go2rtc"
    try:
        fetch_file(url, new, progress, limit=60 << 20)
        check_digest(new, "sha256", expected, url)
        os.chmod(new, 0o755)
        os.replace(new, program)
    finally:
        new.unlink(missing_ok=True)
    return program


def write_camera_unit(root: Path) -> bool:
    """The program's service and its settings. True if one changed."""
    changed = False
    for name, template in ((CAMERA_SERVICE_UNIT, CAMERA_UNIT_TEMPLATE),
                           (f"{CAMERA_DIR}/{CAMERA_CONFIG}", CAMERA_CONFIG_TEMPLATE)):
        path = root / name.lstrip("/")
        text = template.format(user=CAMERA_USER, group=NAME, run=CAMERA_RUN, run_name=os.path.basename(CAMERA_RUN),
                               base=CAMERA_DIR, config=CAMERA_CONFIG)
        try:
            if path.read_text(encoding="utf-8") == text:
                continue
        except OSError:
            pass
        write_system_file(path, text.encode())
        changed = True
    return changed


def camera_answers(root: Path) -> bool:
    """The program answers at its socket and says which version it is."""
    link = RouterHTTP(root / CAMERA_RUN.lstrip("/") / "api.sock", 5)
    try:
        link.request("GET", "/api")
        answer = link.getresponse()
        return answer.status == 200 and b'"version"' in answer.read(1 << 16)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        link.close()


def camera_setup(system: System, root: Path, folder: int, status: dict, report) -> str:
    """„Kamera-Programm einrichten“: the program, its settings and its service – started now and at every start of the Pi.
    Again – also after an update of HoLiTherm that brings a newer one – only what is missing. A first setup that fails
    leaves nothing behind, a later one the program as it was."""
    def phase(name: str) -> None:
        status.update(phase=name, step=CAMERA_STEPS.index(name) + 1, steps=len(CAMERA_STEPS), progress=None)
        report()

    def progress(percent: int) -> None:
        status["progress"] = percent
        report()

    phase("camera-check")
    base, arch, first = root / CAMERA_DIR.lstrip("/"), debian_arch(system), not camera_set_up(root)
    if arch not in CAMERA_PROGRAM["sha256"]:
        raise InstallError("Für Kameras braucht der Pi ein 64-Bit-System (Raspberry Pi OS 64-bit)"
                           + (f" – hier läuft „{arch}“." if arch else "."))
    free = free_mb(base)
    if free is not None and free < CAMERA_FREE_MB:
        raise InstallError(f"Auf der Speicherkarte sind nur noch {free} MB frei – das Kamera-Programm braucht etwa "
                           f"{CAMERA_FREE_MB} MB.")
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o755)
    link = base / "go2rtc"
    before = link.resolve() if link.is_symlink() else None
    try:
        camera_user(system)
        phase("camera-program")
        say(f"• Kamera-Programm (go2rtc {CAMERA_PROGRAM['version']}) …")
        switch_link(link, camera_fetch(base, arch, progress))
        phase("camera-start")
        write_camera_unit(root)
        system.run("systemctl", "daemon-reload")
        system.run("systemctl", "enable", CAMERA_SERVICE)
        try:
            system.run("systemctl", "restart", CAMERA_SERVICE)
        except CommandError as exc:
            raise InstallError(f"Das Kamera-Programm startet nicht ({first_line(exc.detail) or 'ohne Meldung'}).") from None
        if not router_wait(system, lambda: camera_answers(root), 30):
            raise InstallError("Das Kamera-Programm meldet sich nach einer halben Minute noch nicht.")
    except (InstallError, OSError) as exc:
        details = service_log(system, root, folder, CAMERA_SERVICE) if status.get("phase") == "camera-start" else ""
        if first:   # nothing half set up stays behind
            camera_remove(system, root)
        elif before is not None and before.is_file() and link.resolve() != before:   # back to the one that ran
            switch_link(link, before)
            system.run("systemctl", "restart", CAMERA_SERVICE, check=False)
        raise StepFailed(str(exc), details) from None
    for path in base.glob("go2rtc-*"):   # older ones
        if path != link.resolve():
            path.unlink(missing_ok=True)
    write_zigbee_info(base, {"go2rtc": CAMERA_PROGRAM["version"], "installed": now_text()})
    return "Das Kamera-Programm läuft."


def camera_switch(system: System, root: Path, on: bool) -> str:
    """„Starten“ and „Anhalten“ of the camera program – also for the next start of the Pi."""
    if not camera_set_up(root):
        raise InstallError("Das Kamera-Programm ist noch nicht eingerichtet.")
    if on:
        system.run("systemctl", "reset-failed", CAMERA_SERVICE, check=False)
        system.run("systemctl", "enable", "--now", CAMERA_SERVICE)
        return "Das Kamera-Programm startet."
    system.run("systemctl", "disable", "--now", CAMERA_SERVICE)
    return "Das Kamera-Programm ist angehalten."


def camera_remove(system: System, root: Path) -> str:
    """„Entfernen“: the program, its settings, its service and its user – it has nothing of its own to keep."""
    system.run("systemctl", "disable", "--now", CAMERA_SERVICE, check=False)
    unit = root / CAMERA_SERVICE_UNIT.lstrip("/")
    if unit.exists():
        unit.unlink()
        system.run("systemctl", "daemon-reload", check=False)
    shutil.rmtree(root / CAMERA_DIR.lstrip("/"), ignore_errors=True)
    if system.user_exists(CAMERA_USER):
        system.run("userdel", CAMERA_USER, check=False)
    return "Das Kamera-Programm ist entfernt."


def refresh_camera(root: Path) -> bool:
    """At an update of HoLiTherm: the camera program's service and settings – if it is set up – from this version's
    templates. True if something changed for which it has to restart. A newer program is loaded only when the app asks for
    it. Whatever is wrong, the update goes on."""
    try:
        return camera_set_up(root) and write_camera_unit(root)
    except OSError as exc:
        say(f"⚠ Das Kamera-Programm bleibt, wie es ist: {exc}")
        return False


def camera_text(system: System, root: Path) -> str:
    """The camera program in one line, for „Protokoll speichern“."""
    if not camera_set_up(root):
        return "nicht eingerichtet"
    active = system.run("systemctl", "is-active", CAMERA_SERVICE, check=False) or "?"
    return f"go2rtc {zigbee_info(root / CAMERA_DIR.lstrip('/')).get('go2rtc') or '?'}, Dienst {active}"


def camera_view(system: System, root: Path, folder: int | None) -> dict:
    """For the app: whether this Pi can have the camera program, its service and version, whether HoLiTherm brings a newer
    one („outdated“) and how much setting it up would load."""
    base, state = root / CAMERA_DIR.lstrip("/"), service_state(system, root, folder, CAMERA_SERVICE, CAMERA_SERVICE_UNIT)
    version, arch = zigbee_info(base).get("go2rtc") if state["present"] else None, debian_arch(system)
    if state["active"] and state["log"] is None and not camera_answers(root):
        state["log"] = service_log(system, root, folder, CAMERA_SERVICE) or None
    return {**state, "arch_ok": arch in CAMERA_PROGRAM["sha256"], "version": version, "wanted": CAMERA_PROGRAM["version"],
            "outdated": state["present"] and version != CAMERA_PROGRAM["version"],
            "load_mb": CAMERA_PROGRAM["load_mb"].get(arch), "free_mb": free_mb(base), "need_mb": CAMERA_FREE_MB}


def zigbee_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-zigbee.service when the app has placed a request. Progress and result go to
    zigbee-status.json – at the end always with the state of the programs."""
    root = Path(args.root)
    data_dir = root / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, ZIGBEE_REQUEST)
        finally:
            try:
                os.unlink(ZIGBEE_REQUEST, dir_fd=folder)   # first: while it exists, the path unit starts us again
            except FileNotFoundError:
                pass
        if text is None:
            say("Keine Anfrage der App zu Zigbee – nichts zu tun.")
            return
        status = {"id": request_id(text), "action": None, "state": "running", "phase": None, "step": None,
                  "steps": None, "progress": None, "started": now_text(), "at": now_text()}

        def report() -> None:
            status["at"] = now_text()
            write_status(folder, ZIGBEE_STATUS, status, system)

        try:
            request = zigbee_request(text)
            status["action"] = action = request["action"]
            if action != "status":
                report()   # the app shows at once that it has begun
                with install_lock(root / ZIGBEE_DIR.lstrip("/")):
                    if action == "install":
                        zigbee_install(system, root, folder, status, report)
                    elif action == "remove":
                        status["phase"] = "remove"
                        report()
                        status["message"] = zigbee_remove(system, root, folder)
                    elif action == "setup":
                        status["message"] = zigbee_setup(system, root, request)
                    elif action == "restart":
                        status["message"] = zigbee_restart(system, root)
                    elif action == "firmware":
                        status["message"] = zigbee_firmware(system, root, status, report)
                    elif action == "thread":
                        status["message"] = thread_stick(system, root, request["port"], status, report)
                    elif action == "router":
                        status["message"] = thread_router(system, root, folder, status, report)
                    elif action == "router-remove":
                        status["message"] = router_remove(system, root)
                    elif action in ("router-start", "router-stop"):
                        status["message"] = router_switch(system, root, action == "router-start")
                    elif action == "matter":
                        status["message"] = matter_setup(system, root, folder, status, report)
                    elif action == "matter-remove":
                        status["message"] = matter_remove(system, root)
                    elif action in ("matter-start", "matter-stop"):
                        status["message"] = matter_switch(system, root, action == "matter-start")
                    elif action == "camera":
                        status["message"] = camera_setup(system, root, folder, status, report)
                    elif action == "camera-remove":
                        status["message"] = camera_remove(system, root)
                    elif action in ("camera-start", "camera-stop"):
                        status["message"] = camera_switch(system, root, action == "camera-start")
                    else:
                        status["message"] = zigbee_switch(system, root, action == "start")
                say(f"✓ {status['message']}")
            status["state"] = "done"
        except InstallError as exc:   # reported to the app; not an error of the service itself
            status.update(state="failed", message=str(exc), details=getattr(exc, "details", "") or None)
            say(f"✗ {exc}")
        finally:
            if status["state"] == "running":   # an error in this script: the app must not wait for ever
                status.update(state="failed", message=f"Unerwarteter Fehler – Meldungen: journalctl -u {NAME}-zigbee")
            status.update(phase=None, step=None, progress=None, finished=now_text())
            try:
                status["zigbee"] = zigbee_state(system, root, folder)
            finally:
                report()
    finally:
        os.close(folder)


# ---------------------------------------------------------------------- „Protokoll speichern“
# The app may not read the system's journal: it places {data}/logs-request.json and holitherm-logs.path runs
# „install.py --logs“ as root. That collects the journal of the last week (HoLiTherm's services, Zigbee2MQTT,
# Mosquitto, the network, Tailscale, the kernel) and the Pi's state – voltage, temperature, memory, SD card,
# restarts – and writes it to {data}/system-log.txt, readable only by the app. Every secret root can find (the
# heaters' tokens, WLAN passwords, the MQTT logins, the app's password) and everything that looks like one is
# replaced by ••• before the file is written.
def logs_request(text: str) -> None:
    """The app's request, checked: it can only ask for the one thing."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise InstallError("Die Anfrage der App nach den Systemprotokollen ist unlesbar.") from exc
    if not isinstance(raw, dict) or raw.get("action") != "collect":
        raise InstallError("Unbekannte Anfrage nach den Systemprotokollen.")


def scrub(text: str, known: set[str]) -> str:
    """text without the known secrets and without anything that looks like one."""
    if known:
        text = re.compile("|".join(map(re.escape, sorted(known, key=len, reverse=True)))).sub(HIDDEN, text)
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def known_secrets(root: Path, folder: int) -> set[str]:
    """Values that must not leave the Pi: the heaters' tokens, the WLAN passwords, the MQTT logins, the app's password,
    Zigbee's network key, the Thread network, the backup's key. Files in the data folders are read without following
    a link (read_private)."""
    found: set[str] = router_secrets(root)
    found |= {kept["key"] for kept in [backup_key(root)] if kept}

    def take(value) -> None:
        value = str(value or "").strip().strip("\"'")
        if len(value) >= 6:   # shorter ones would blank out ordinary words
            found.add(value)

    for line in (read_private(folder, "heizungen.conf") or "").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) == 2:
            take(parts[1])
    try:
        login = json.loads(read_private(folder, ZIGBEE_LOGIN) or "{}")
        take(login.get("password") if isinstance(login, dict) else None)
    except ValueError:
        pass
    zigbee = zigbee_data(root)   # the network key, in the forms it could show up in
    if zigbee is not None:
        try:
            key = (zigbee_config(zigbee) or {}).get("network_key")
        except InstallError:
            key = None
        finally:
            os.close(zigbee)
        if key:
            for form in (",".join(map(str, key)), ", ".join(map(str, key)), bytes(key).hex(), bytes(key).hex().upper()):
                take(form)
    files = [(root / ZIGBEE_ENV.lstrip("/"), r"^ZIGBEE2MQTT_CONFIG_MQTT_PASSWORD=(.+)$"),
             (root / "etc/default" / NAME, r"^\s*(?:export\s+)?HEIZAPP_PASSWORD=(.+)$")]
    for folder_name in ("etc/NetworkManager/system-connections", "etc/wpa_supplicant"):
        try:
            names = sorted(os.listdir(root / folder_name))
        except OSError:
            continue
        files += [(root / folder_name / name, r"^\s*(?:psk|password|wep-key[0-3]|leap-password|private-key-password|"
                   r"pin)\s*=\s*(.+)$") for name in names]
    for path, pattern in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(pattern, text, re.M | re.I):
            take(match.group(1))
    return found


def throttled(text: str) -> str:
    """„throttled=0x50005“ from vcgencmd in words – under-voltage is the Pi's most common trouble."""
    found = re.search(r"throttled=(0x[0-9a-fA-F]+)", text)
    if not found:
        return first_line(text) or "?"
    value = int(found.group(1), 16)
    flags = [word for bit, word in THROTTLED.items() if value >> bit & 1]
    return f"{found.group(1)} – " + (", ".join(flags) if flags else "keine Unterspannung, nicht gedrosselt")


def system_overview(system: System, root: Path) -> list[str]:
    """The Pi in a few lines: model, system, running time, memory, SD card, temperature, voltage, versions."""
    def read(name: str) -> str:
        try:
            return (root / name).read_bytes()[:4096].decode("utf-8", "replace").strip("\x00 \n")
        except OSError:
            return ""

    def call(*cmd: str) -> str:
        try:
            code, out, err = system.call(*cmd, timeout=10)
        except ProgramMissing:
            return ""
        return out if code == 0 else ""

    lines = [f"Gerät:            {read('proc/device-tree/model') or '?'} · {os_release(root).get('PRETTY_NAME') or '?'} · "
             f"Kernel {platform.release()} · {debian_arch(system) or platform.machine()}"]
    uptime = read("proc/uptime").split()
    if uptime:
        minutes = int(float(uptime[0]) // 60)
        lines.append(f"Läuft seit:       {minutes // 1440} Tg. {minutes % 1440 // 60} Std. {minutes % 60} Min. "
                     f"(Last {' '.join(read('proc/loadavg').split()[:3]) or '?'})")
    memory = {key: int(value.split()[0]) >> 10 for key, value in
              (line.split(":", 1) for line in read("proc/meminfo").splitlines() if ":" in line)
              if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree") and value.split()[0].isdigit()}
    if memory:
        lines.append(f"Speicher:         {memory.get('MemAvailable', '?')} von {memory.get('MemTotal', '?')} MB frei, "
                     f"Auslagerung {memory.get('SwapFree', '?')} von {memory.get('SwapTotal', '?')} MB frei")
    try:
        disk = shutil.disk_usage(root)
        lines.append(f"SD-Karte:         {disk.free >> 20} von {disk.total >> 20} MB frei")
    except OSError:
        pass
    temp = read("sys/class/thermal/thermal_zone0/temp")
    if temp.isdigit():
        lines.append(f"CPU-Temperatur:   {int(temp) / 1000:.1f} °C".replace(".", ","))
    volts = call("vcgencmd", "get_throttled")
    lines.append(f"Spannung:         {throttled(volts) if volts else 'vcgencmd nicht verfügbar'}")
    lines.append(f"Journal:          {'dauerhaft gespeichert' if (root / 'var/log/journal').is_dir() else 'nur seit dem letzten Start (geht beim Ausschalten verloren)'}")
    app = release_info(root / APP_DIR.lstrip("/") / "current")
    lines.append(f"HoLiTherm:        {app.get('version') or '?'} ({str(app.get('commit') or '?')[:7]}), installiert {app.get('installed') or '?'}")
    zigbee = zigbee_info(root / ZIGBEE_DIR.lstrip("/"))
    lines.append("Zigbee-Programme: " + (", ".join(f"{part} {zigbee[part]}" for part in ZIGBEE_PARTS if zigbee.get(part))
                                         or "nicht installiert"))
    lines.append(f"Mosquitto:        {package_version(system, 'mosquitto') or 'nicht installiert'}")
    lines.append(f"Thread-Router:    {router_text(root)}")
    lines.append(f"Matter-Programm:  {matter_text(system, root)}")
    lines.append(f"Kamera-Programm:  {camera_text(system, root)}")
    kept = backups(root)
    lines.append(f"Sicherungen:      {len(kept)}" + (f", die neueste vom {datetime.fromisoformat(kept[0]['at']):%d.%m.%Y %H:%M} "
                                                     f"({kept[0]['kind']}, {max(1, kept[0]['size'] >> 10)} KB)" if kept else ""))
    lines.append(f"Tailscale:        {first_line(call('tailscale', 'version')) or 'nicht installiert'}")
    lines.append(f"Python:           {platform.python_version()}")
    return lines


def folder_listing(folder: int) -> str:
    """Names, sizes and times in the data folder (and data/, data/logs/) – never a file's content, never a link
    followed."""
    rows: list[str] = []

    def walk(fd: int, prefix: str, depth: int) -> None:
        with os.scandir(fd) as entries:
            items = sorted(entries, key=lambda entry: entry.name)
        for entry in items[:100]:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            kind = "/" if stat.S_ISDIR(info.st_mode) else " → Verweis" if stat.S_ISLNK(info.st_mode) else ""
            rows.append(f"{prefix}{entry.name}{kind}  {info.st_size} B  {stat.filemode(info.st_mode)}  "
                        f"{datetime.fromtimestamp(info.st_mtime):%Y-%m-%d %H:%M:%S}")
            if kind == "/" and depth < 2 and entry.name in ("data", "logs"):
                try:
                    sub = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except OSError:
                    continue
                try:
                    walk(sub, prefix + "  ", depth + 1)
                finally:
                    os.close(sub)

    walk(folder, "", 0)
    return "\n".join(rows)


def usb_devices(root: Path) -> str:
    """USB devices as the kernel lists them (maker and product, no serial numbers) and the serial ports."""
    base, rows = root / "sys/bus/usb/devices", []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []

    def read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()[:80]
        except OSError:
            return ""

    for name in names[:60]:
        vendor = read(base / name / "idVendor")
        if vendor:
            rows.append(f"{name}: {vendor}:{read(base / name / 'idProduct')} {read(base / name / 'manufacturer')} "
                        f"{read(base / name / 'product')}".rstrip())
    rows += [f"Serieller Anschluss: {port['id']} → {port['device'] or '?'}" for port in serial_ports(root)]
    return "\n".join(rows)


def system_report(system: System, root: Path, folder: int) -> str:
    """The Pi's system logs and state for „Protokoll speichern“ – without any secret (scrub)."""
    now = datetime.now()
    since = (now - timedelta(days=LOGS_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    parts = [f"HoLiTherm – Systemprotokolle vom {now:%d.%m.%Y %H:%M:%S}, Rechner {socket.gethostname()}, "
             f"Gerätenummer {device_number(root) or '?'}\n"
             f"Journal der letzten {LOGS_DAYS} Tage (seit {since}), von jedem Dienst die neuesten Zeilen.\n"
             "Passwörter, Tokens und Anmelde-Links sind durch ••• ersetzt.\n"]

    def section(title: str, text: str) -> None:
        parts.append(f"\n===== {title} =====\n{text.rstrip() or '(nichts)'}\n")

    def command(title: str, *cmd: str, tail: int = 0, timeout: float = 30) -> None:
        try:
            code, out, err = system.call(*cmd, timeout=timeout)
        except ProgramMissing:
            section(title, f"({cmd[0]} gibt es auf diesem Pi nicht)")
            return
        text = out if out.strip() else err
        if tail:
            lines = text.splitlines()
            text = "\n".join(lines[:1] + (["…"] if len(lines) > tail + 1 else []) + lines[1:][-tail:])
        if code:
            text += f"\n(Fehlercode {code}{': ' + first_line(err) if out.strip() and err.strip() else ''})"
        section(title, text)

    section("Überblick", "\n".join(system_overview(system, root)))
    command("Uhrzeit (timedatectl)", "timedatectl", "show")
    command("Dienste", "systemctl", "show", "--no-pager", "-p",
            "Id,LoadState,ActiveState,SubState,Result,NRestarts,ActiveEnterTimestamp,ExecMainStatus",
            NAME, *(f"{NAME}-{kind}.path" for kind in ("update", "wifi", "remote", "zigbee", "logs", "sicherung", "einspielen")),
            ZIGBEE_SERVICE, ROUTER_SERVICE, MATTER_SERVICE, CAMERA_SERVICE, "bluetooth", "mosquitto", "tailscaled",
            "NetworkManager", "systemd-timesyncd")
    command("Fehlgeschlagene Dienste", "systemctl", "--failed", "--no-pager", "--no-legend", "--plain")
    command("Netz: Adressen", "ip", "-brief", "address")
    command("Netz: Wege", "ip", "route")
    command("Netz: Wege (IPv6)", "ip", "-6", "route")   # the Thread router's, too
    command("Netz: Geräte", "nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
    command("WLAN in Reichweite", "nmcli", "-f", "IN-USE,SSID,CHAN,SIGNAL,SECURITY", "device", "wifi", "list",
            "--rescan", "no")
    section("USB-Geräte", usb_devices(root))
    section(f"Datenordner {DATA_DIR}", folder_listing(folder))
    command("Systemstarts", "journalctl", "--list-boots", "--no-pager", tail=20)
    journal = ("-o", "short-iso", "--no-pager", "--no-hostname", f"--since={since}")
    for unit, lines in LOGS_UNITS:
        command(f"Journal: {unit}", "journalctl", "-u", unit, "-n", str(lines), *journal)
    command("Journal: Kernel", "journalctl", "-k", "-n", str(LOGS_KERNEL), *journal)
    text = scrub("".join(parts), known_secrets(root, folder))
    data = text.encode("utf-8")
    if len(data) > LOGS_MAX:   # the newest at the end matter most: keep the start (overview) and cut the middle
        head, rest = data[:LOGS_MAX // 4], data[-(LOGS_MAX - LOGS_MAX // 4):]
        text = (head.decode("utf-8", "ignore") + "\n\n… (zu lang – hier gekürzt) …\n\n" + rest.decode("utf-8", "ignore"))
    return text


def logs_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-logs.service when the app asks for the system logs („Protokoll speichern“). Writes them,
    without any secret, to system-log.txt in the data folder (only the app reads it) and the result to
    logs-status.json."""
    root = Path(args.root)
    data_dir = root / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, LOGS_REQUEST)
        finally:
            try:
                os.unlink(LOGS_REQUEST, dir_fd=folder)   # first: while it exists, the path unit starts us again
            except FileNotFoundError:
                pass
        if text is None:
            say("Keine Anfrage der App nach den Systemprotokollen – nichts zu tun.")
            return
        status = {"id": request_id(text), "state": "running", "started": now_text()}
        try:
            logs_request(text)
            write_status(folder, LOGS_STATUS, status, system)
            report = system_report(system, root, folder)
            write_private(folder, LOGS_FILE, report, system)
            status.update(state="done", size=len(report.encode("utf-8")))
            say(f"✓ Systemprotokolle gesammelt ({len(report.encode('utf-8')) >> 10} KB)")
        except InstallError as exc:   # reported to the app
            status.update(state="failed", message=str(exc))
            say(f"✗ {exc}")
        finally:
            if status["state"] == "running":   # an error in this script: the app must not wait for ever
                status.update(state="failed", message=f"Unerwarteter Fehler – Meldungen: journalctl -u {NAME}-logs")
            status["finished"] = now_text()
            write_status(folder, LOGS_STATUS, status, system)
    finally:
        os.close(folder)


# ---------------------------------------------------------------------- Sicherung (Einrichtung › System › Sicherung)
# Everything a new memory card would lack, in one file: every night, when someone asks for it, and before an update. The
# app places {data}/backup-request.json, holitherm-sicherung.path starts this script (--backup).
#
# A backup is a tar.gz in BACKUP_DIR that only root reads, for it holds everything there is to know: the heaters' tokens,
# the cameras' logins, the keys of the Zigbee, the Thread and the Matter network. It is made while the programs run: they
# replace their files in one step or add to their end, and what does not fit together yet is read again.
#
# A file that leaves the Pi („Sicherung speichern“) is locked with a password (AES-256-GCM). Root never gets to know the
# password: the app makes a key of it (scrypt, heizapp/backup.py) and hands over only that. Such a file is
#     HoLiTherm-Sicherung 1
#     {"created": …, "version": …, "device": …, "kdf": {"name": "scrypt", "n", "r", "p", "salt"}, "nonce": …, "check": …}
#     the locked tar.gz and, in its last 16 bytes, the tag
# in this order, with a line break after each of the two lines; the tag covers them, too. check tells a wrong password from
# a damaged file: the first 16 bytes of HMAC-SHA256(second half of the key, salt + nonce) – the first half locks. Another
# password needs the one before: whoever just gets into the app cannot take everything along under a password of their own.
#
# Not in it: the WLAN and the login at Tailscale (they belong to this Pi), the protocol, and OpenThread's own settings – its
# frame counters must never go back. The Thread network itself is in it.
def backup_look(part: str, folder: int) -> dict[str, os.stat_result]:
    """The files of this folder that belong into a backup (BACKUP_PARTS): path in it -> what the system says of the file."""
    found = {}
    for top, folders, names, fd in os.fwalk(".", dir_fd=folder):   # never through a link: these folders are not root's
        folders[:] = [x for x in folders if x != "logs"]
        for name in names:
            path = PurePosixPath(top, name).as_posix()
            if BACKUP_PARTS[part].fullmatch(path):
                try:
                    entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(entry.st_mode):
                    found[path] = entry
    return found


def backup_read(folder: int, path: str, system: System) -> bytes | None:
    """A file as it is now – None: gone meanwhile. What a program adds while we read belongs into the next backup."""
    names, opened = path.split("/"), []
    try:
        for name in names[:-1]:
            opened.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=opened[-1] if opened else folder))
        for attempt in range(BACKUP_TRIES):
            if attempt:
                system.sleep(0.5)
            fd = open_file(opened[-1] if opened else folder, names[-1])
            if fd is None:
                return None
            with os.fdopen(fd, "rb") as fh:
                data = fh.read(os.fstat(fd).st_size)
            if not path.endswith(".json"):
                return data
            try:
                json.loads(data)
                return data
            except ValueError:   # Zigbee2MQTT writes its state.json in place: for a moment it is half
                pass
        return data   # damaged for good: better as it is than no backup at all
    except FileNotFoundError:   # its folder
        return None
    finally:
        for fd in opened:
            os.close(fd)


def backup_part(part: str, folder: int, system: System):
    """(path, content) of every file of this folder that belongs into a backup, one after the other: a recording of years
    must not stand in the memory as a whole."""
    if part != "matter":
        for path in sorted(backup_look(part, folder)):
            if (data := backup_read(folder, path, system)) is not None:
                yield path, data
        return
    for attempt in range(BACKUP_TRIES):   # the Matter program's files belong together: a snapshot, and what came after it (wal)
        if attempt:
            system.sleep(1)
        before = {path: entry.st_ino for path, entry in backup_look(part, folder).items()}
        found = [(path, backup_read(folder, path, system)) for path in sorted(before)]
        if before == {path: entry.st_ino for path, entry in backup_look(part, folder).items()}:
            yield from ((path, data) for path, data in found if data is not None)   # none came, went or was replaced
            return
    raise InstallError("Die Daten des Matter-Programms ändern sich gerade ständig – sie ließen sich nicht sichern.")


def make_backup(system: System, root: Path, kind: str) -> dict:
    """A backup of everything, now. Returns it as backups() does."""
    base = root / BACKUP_DIR.lstrip("/")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    opened: dict[str, int] = {}
    with install_lock(base, "die laufende Sicherung"):
        for left in base.glob(".*.tmp"):   # the power went while one was written
            left.unlink()
        number = max((b["number"] for b in backups(root)), default=0) + 1   # only grows: the clock of a Pi may be wrong
        now = datetime.now().astimezone()
        name = f"{number:04d}-{now:%Y%m%d-%H%M%S}-{kind}.tar.gz"
        tmp = base / f".{name}.tmp"
        try:
            for part, place in BACKUP_PLACES.items():
                try:
                    opened[part] = os.open(root / place.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                except FileNotFoundError:   # this program is not set up here
                    continue
            size = sum(entry.st_size for part, folder in opened.items() for entry in backup_look(part, folder).values()) >> 20
            free = free_mb(base)
            if free is not None and free < size + BACKUP_FREE_MB:
                raise InstallError(f"Für eine Sicherung ist zu wenig Platz auf der Speicherkarte ({free} MB frei).")
            zigbee = zigbee_network(root)
            about = {"format": 1, "created": now.isoformat(timespec="seconds"), "kind": kind,
                     "version": release_info(root / APP_DIR.lstrip("/") / "current").get("version"),
                     "device": device_number(root), "thread": router_unit_port(root), "matter": matter_set_up(root),
                     "camera": camera_set_up(root),
                     "zigbee": {key: zigbee[key] for key in ("port", "channel", "devices")} if zigbee["configured"] else None}
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz", compresslevel=6) as tar:

                def add(path: str, data: bytes) -> None:
                    entry = tarfile.TarInfo(path)
                    entry.size, entry.mode, entry.mtime = len(data), 0o600, int(now.timestamp())
                    tar.addfile(entry, io.BytesIO(data))

                add(BACKUP_ABOUT, json.dumps(about, ensure_ascii=False, indent=1).encode())
                for part, folder in opened.items():
                    for path, data in backup_part(part, folder, system):
                        add(f"{part}/{path}", data)
            settle(tmp)
            check_backup(tmp, kind == "restore")   # a backup nobody has ever read is none
            os.replace(tmp, base / name)
            settle(base)
        finally:
            for fd in opened.values():
                os.close(fd)
            tmp.unlink(missing_ok=True)
        drop_backups(root)
    return next(b for b in backups(root) if b["number"] == number)


def backup_entries(path: Path):
    """(name, content) of every file in a backup, in its order and up to its very last byte – InstallError as soon as something is
    damaged or does not belong there. It may come from anywhere: nothing of it is trusted."""
    names, total = set(), 0
    try:
        with gzip.open(path, "rb") as whole:
            with tarfile.open(fileobj=whole, mode="r:") as tar:
                for entry in tar:
                    part, _, rest = entry.name.partition("/")
                    known = part in BACKUP_PARTS and BACKUP_PARTS[part].fullmatch(rest) if names else entry.name == BACKUP_ABOUT
                    if not known or entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or entry.sparse or entry.name in names:
                        raise ValueError(f"unerwarteter Eintrag {entry.name[:80]}")
                    total += entry.size
                    if entry.size > BACKUP_LARGEST or total > BACKUP_WHOLE:
                        raise ValueError(f"{entry.name[:80]} ist zu groß")
                    names.add(entry.name)
                    yield entry.name, tar.extractfile(entry).read()
            while whole.read(BACKUP_PIECE):   # tarfile stops before the end – and only there stands the sum over every byte
                pass
    except (OSError, EOFError, ValueError, zlib.error, tarfile.TarError) as exc:
        raise unreadable(exc) from exc


def unreadable(why, name: str | None = None) -> InstallError:
    say(f"✗ Sicherung nicht lesbar: {name or 'die Datei'}: {why}")   # for the protocol – the page says it in short
    return InstallError(f"In dieser Sicherung ist {name.rpartition('/')[2]} beschädigt." if name else
                        "Diese Sicherung ist beschädigt – sie lässt sich nicht lesen.")


def check_backup(path: Path, damaged: bool = False) -> dict:
    """Read a backup from its first to its last byte. Returns what it says about itself and, under „inside“, what is in it.
    damaged: the settings may be – it is the state before a restore, and that may be the very reason for it."""
    about, size, settings, parts, login = None, 0, {}, set(), False
    for name, data in backup_entries(path):
        size += len(data)
        parts.add(name.partition("/")[0])
        if name in (BACKUP_ABOUT, "app/data/data.json"):
            try:
                value = json.loads(data)
            except ValueError as exc:
                if damaged and about is not None:
                    continue
                raise unreadable(exc, name) from exc
            if not isinstance(value, dict):
                if damaged and about is not None:
                    continue
                raise unreadable("kein JSON-Objekt", name)
            if about is None:
                about = value
            else:
                settings = value
        elif name == f"system/{NAME}":
            login = bool(login_line(data))
    known = (about or {}).get("format")
    if type(known) is not int or known < 1:
        raise InstallError("Das ist keine Sicherung von HoLiTherm.")
    if known > 1:
        raise InstallError(BACKUP_NEWER)

    def count(key: str) -> int:
        return len(settings[key]) if isinstance(settings.get(key), dict) else 0

    return {**about, "inside": {"size": size, "rooms": count("rooms"), "plans": count("plans"), "cameras": count("cameras"),
                                "pin": pin_kept(settings) is not None, "login": login, "app": "app" in parts}}


def pin_kept(settings) -> dict | None:
    """The PIN of the setup in data.json (heizapp/access.py) – only its hash, never the PIN itself."""
    kept = settings.get("settings") if isinstance(settings, dict) else None
    pin = kept.get("pin") if isinstance(kept, dict) else None
    return pin if isinstance(pin, dict) and pin else None


def pin_here(root: Path) -> dict | None:
    try:
        return pin_kept(json.loads((root / DATA_DIR.lstrip("/") / "data" / "data.json").read_bytes()))
    except (OSError, ValueError):
        return None


def login_line(data: bytes) -> str | None:
    """The line with the password for the home network in /etc/default/holitherm."""
    lines = [x for x in data.decode("utf-8", "replace").splitlines() if re.fullmatch(r"\s*HEIZAPP_PASSWORD=.*(?<!\\)", x)]
    return lines[-1] if lines else None


def login_here(root: Path) -> str | None:
    try:
        return login_line((root / BACKUP_PLACES["system"].lstrip("/") / NAME).read_bytes())
    except OSError:
        return None


def backups(root: Path) -> list[dict]:
    """The backups on the Pi, the newest first: [{"id", "number", "at", "kind", "size", "path"}]."""
    found = []
    try:
        entries = list((root / BACKUP_DIR.lstrip("/")).iterdir())
    except OSError:
        return []
    for path in entries:
        name = BACKUP_NAME.fullmatch(path.name)
        try:
            at = datetime.strptime(name[2], "%Y%m%d-%H%M%S").astimezone() if name else None
            if at and path.is_file():
                found.append({"id": name[1], "number": int(name[1]), "at": at.isoformat(timespec="seconds"), "kind": name[3],
                              "size": path.stat().st_size, "path": path})
        except (OSError, ValueError, OverflowError):
            continue
    return sorted(found, key=lambda b: -b["number"])


def drop_backups(root: Path) -> None:
    for b in backups_too_many(backups(root)):
        b["path"].unlink(missing_ok=True)


def backups_too_many(found: list[dict]) -> list[dict]:
    """What stays: the last BACKUP_DAYS nights, one a week for BACKUP_WEEKS weeks before them, and the last few made by hand and
    before an update (BACKUP_OTHERS). Counted, not by their age: after two weeks without power nothing goes at once. Returns the
    others. found: {"at", "kind"} and whatever else, the newest first."""
    days, weeks, others, surplus = set(), set(), dict(BACKUP_OTHERS), []
    for b in found:
        day = datetime.fromisoformat(b["at"]).date()
        if b["kind"] in others:
            stays = others[b["kind"]] > 0
            others[b["kind"]] -= 1
        elif day in days:
            stays = False
        elif len(days) < BACKUP_DAYS:
            days.add(day)
            stays = True
        else:
            week = day.isocalendar()[:2]
            stays = week not in weeks and len(weeks) < BACKUP_WEEKS
            weeks.add(week)
        if not stays:
            surplus.append(b)
    return surplus


def backup_before_update(system: System, root: Path) -> None:
    """The way back, if the new version does harm. Never a reason not to update – not even a mistake in here: an update may be
    its cure."""
    try:
        made = make_backup(system, root, "update")
        say(f"• Sicherung angelegt ({max(1, made['size'] >> 10)} KB in {BACKUP_DIR})")
    except Exception as exc:
        say(f"  Hinweis: Vor dem Update ließ sich keine Sicherung anlegen: {exc or type(exc).__name__}")


def openssl():
    """OpenSSL's library as Python's ssl module has loaded it – Python itself brings no AES."""
    import _ssl
    import ctypes
    ptr, number, text = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
    lib = ctypes.CDLL(_ssl.__file__)
    for name, result, args in (("EVP_CIPHER_CTX_new", ptr, []), ("EVP_CIPHER_CTX_free", None, [ptr]),
                               ("EVP_aes_256_gcm", ptr, []),
                               ("EVP_CipherInit_ex", number, [ptr, ptr, ptr, text, text, number]),
                               ("EVP_CipherUpdate", number, [ptr, ptr, ctypes.POINTER(number), text, number]),
                               ("EVP_CipherFinal_ex", number, [ptr, ptr, ctypes.POINTER(number)]),
                               ("EVP_CIPHER_CTX_ctrl", number, [ptr, number, number, ptr])):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    return ctypes, lib


def aes_gcm(key: bytes, nonce: bytes, head: bytes, source, size: int, target, tag: bytes | None = None) -> bytes:
    """Lock the next size bytes of source into target (open files) with AES-256-GCM; returns the tag, which covers head as
    well. With tag: unlock them – ValueError unless every bit of head, source and tag is as it was (then target is worthless)."""
    ctypes, lib = openssl()
    count, piece = ctypes.c_int(), ctypes.create_string_buffer(BACKUP_PIECE + 16)
    context = lib.EVP_CIPHER_CTX_new()

    def must(result: int) -> None:
        if result != 1:
            raise InstallError("Die Verschlüsselung des Systems (OpenSSL) meldet einen Fehler.")

    try:
        must(lib.EVP_CipherInit_ex(context, lib.EVP_aes_256_gcm(), None, key, nonce, 1 if tag is None else 0))
        must(lib.EVP_CipherUpdate(context, None, ctypes.byref(count), head, len(head)))
        while size:
            data = source.read(min(size, BACKUP_PIECE))
            if not data:
                raise ValueError("cut off")
            must(lib.EVP_CipherUpdate(context, piece, ctypes.byref(count), data, len(data)))
            target.write(piece.raw[:count.value])
            size -= len(data)
        if tag is not None:
            must(lib.EVP_CIPHER_CTX_ctrl(context, 0x11, 16, ctypes.create_string_buffer(tag, 16)))   # EVP_CTRL_AEAD_SET_TAG
            if lib.EVP_CipherFinal_ex(context, piece, ctypes.byref(count)) != 1:
                raise ValueError("damaged")
            return tag
        must(lib.EVP_CipherFinal_ex(context, piece, ctypes.byref(count)))
        must(lib.EVP_CIPHER_CTX_ctrl(context, 0x10, 16, piece))   # EVP_CTRL_AEAD_GET_TAG
        return piece.raw[:16]
    finally:
        lib.EVP_CIPHER_CTX_free(context)


def cipher_works() -> None:
    """A published example (McGrew and Viega, „The Galois/Counter Mode of Operation“, test case 14) – or nothing is locked."""
    try:
        out = io.BytesIO()
        tag = aes_gcm(bytes(32), bytes(12), b"", io.BytesIO(bytes(16)), 16, out)
        if (out.getvalue() + tag).hex() == "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919":
            return
    except (ImportError, AttributeError, OSError):
        pass
    raise InstallError("Auf diesem System lässt sich die Datei nicht verschlüsseln (OpenSSL fehlt oder rechnet falsch).")


def backup_key(root: Path) -> dict | None:
    """What the password became: {"key", "kdf", "since"} – None if none is set yet."""
    try:
        kept = json.loads((root / BACKUP_DIR.lstrip("/") / BACKUP_KEY).read_text(encoding="utf-8"))
        return kept if re.fullmatch(r"[0-9a-f]{128}", kept["key"]) and isinstance(kept["kdf"], dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def key_check(key: bytes, salt: str, nonce: bytes) -> str:
    return hmac.digest(key[32:], bytes.fromhex(salt) + nonce, "sha256")[:16].hex()


def lock_backup(path: Path, about: dict, kept: dict, target) -> None:
    """The backup as a locked file (see above), into the open file target."""
    cipher_works()
    key, nonce = bytes.fromhex(kept["key"]), secrets.token_bytes(12)
    head = f"{BACKUP_MAGIC}\n".encode() + json.dumps(
        {**{name: about.get(name) for name in ("created", "version", "device")}, "kdf": kept["kdf"], "nonce": nonce.hex(),
         "check": key_check(key, kept["kdf"]["salt"], nonce)}, ensure_ascii=False).encode() + b"\n"
    target.write(head)
    with open(path, "rb") as source:
        target.write(aes_gcm(key[:32], nonce, head, source, os.fstat(source.fileno()).st_size, target))
    target.flush()


def unlock_backup(source, key: bytes, target) -> None:
    """The backup in the locked file source, into the open file target. InstallError: what is wrong with it."""
    source.seek(0)
    magic, line = source.readline(64), source.readline(4096)
    if magic != f"{BACKUP_MAGIC}\n".encode() and re.fullmatch(rb"HoLiTherm-Sicherung \d+\n", magic):
        raise InstallError(BACKUP_NEWER)
    try:
        if magic != f"{BACKUP_MAGIC}\n".encode() or not line.endswith(b"\n"):
            raise ValueError("no head")
        about = json.loads(line)
        nonce, salt, check = bytes.fromhex(about["nonce"]), about["kdf"]["salt"], about["check"]
        right = hmac.compare_digest(key_check(key, salt, nonce), check)
    except (ValueError, KeyError, TypeError) as exc:
        raise InstallError("Das ist keine Sicherung von HoLiTherm.") from exc
    if not right:
        raise InstallError("Das Passwort passt nicht zu dieser Sicherung.")
    head = magic + line
    size = source.seek(0, os.SEEK_END) - len(head) - 16
    try:
        if size < 0:
            raise ValueError("cut off")
        source.seek(-16, os.SEEK_END)
        tag = source.read(16)
        source.seek(len(head))
        aes_gcm(key[:32], nonce, head, source, size, target, tag)
        target.flush()
    except ValueError as exc:
        raise InstallError("Die Datei ist beschädigt oder unvollständig – sie lässt sich nicht öffnen.") from exc


def locked_head(source) -> dict | None:
    """What the first two lines of a locked file say about it – None: it is none, or of a newer kind."""
    try:
        source.seek(0)
        about = json.loads(source.readline(4096)) if source.readline(64) == f"{BACKUP_MAGIC}\n".encode() else None
    except (OSError, ValueError):
        return None
    return about if isinstance(about, dict) and isinstance(about.get("kdf"), dict) else None


# ---------------------------------------------------------------------- the copy on a USB stick
# Whoever wants it has the backups copied onto a USB stick at the Pi as well, locked with the password like every file that leaves
# the Pi. The app lists the sticks (action „sticks“) and names one of them („stick“). From then on that of the night goes there,
# too, and one made by hand („copy“ makes up for it if the stick was not plugged in).
#
# Nothing is ever formatted, and of what is on the stick nothing is touched but the copies this Pi has written, in the folder
# HoLiTherm. A disk the system itself uses is no stick – some Pis start from one. The stick is known again by the number of its
# file system. It is mounted for the moment of a copy only: it can be pulled at any other time. Every copy is read again from the
# stick.
def usb_text(value) -> str:
    """A name from a device or a file system, as it may appear on the page."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w .,+()-]", " ", value if isinstance(value, str) else "")).strip()[:40]


def usb_sticks(system: System) -> list[dict]:
    """The file systems on the USB sticks (or USB disks) at the Pi: [{"id", "name", "label", "size", "path", "kind", "system",
    "reads", "why", "inside"}] – system: the Pi runs from it; reads: it can be read; why: no copies can go there; inside: the
    numbers of its file systems."""
    listed = system.run("lsblk", "--json", "--bytes", "--output",
                        "NAME,PATH,TYPE,SIZE,FSTYPE,UUID,LABEL,VENDOR,MODEL,TRAN,RM,RO,PARTTYPE,MOUNTPOINTS")
    try:
        disks = json.loads(listed)["blockdevices"] if listed else []
    except (ValueError, KeyError, TypeError) as exc:
        raise InstallError("Die USB-Sticks lassen sich nicht auflisten (lsblk).") from exc
    found = []
    for disk in disks:
        if disk.get("type") != "disk" or not disk.get("size") or not (disk.get("tran") == "usb" or disk.get("rm") is True):
            continue   # a memory card, a disk inside – or a card reader without a card
        parts, waiting = [], [disk]
        while waiting:
            parts.append(waiting.pop(0))
            waiting += parts[-1].get("children") or []
        places = [at for part in parts for at in part.get("mountpoints") or [] if at]
        used = any(not re.match(r"/(?:run/)?media/", at) for at in places)   # there a desktop shows what is plugged in
        why = ("Von diesem Datenträger startet der Pi selbst." if "/" in places else
               "Dieser Datenträger wird schon für etwas anderes benutzt." if used else None)
        name = " ".join(filter(None, (usb_text(disk.get("vendor")), usb_text(disk.get("model"))))) or "USB-Stick"
        systems = [part for part in parts if part.get("fstype")]
        systems = [part for part in systems if part.get("parttype") != "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"] or systems   # EFI
        numbers = [part.get("uuid") for part in systems]
        if why or not systems:
            systems = [{**disk, "label": None}]   # as a whole
        for part in systems:
            kind, number = part.get("fstype"), part.get("uuid")
            known = kind in USB_KINDS and isinstance(number, str) and USB_ID.fullmatch(number) is not None
            found.append({
                "id": number if known else None, "name": name, "label": usb_text(part.get("label")) or None,
                "size": part.get("size"), "path": part.get("path"), "kind": kind, "system": "/" in places,
                "reads": known and not why, "inside": [number] if not why else numbers,
                "why": why or (
                    "Dieser Stick ist nicht formatiert. Das geht am PC, am besten mit exFAT." if not kind else
                    f"Das Format dieses Sticks ({usb_text(kind)}) kann HoLiTherm nicht beschreiben. Es geht mit FAT32 und exFAT."
                    if kind not in USB_KINDS else
                    "Dieser Stick hat keine Kennung. Am PC neu formatiert bekommt er eine." if not known else
                    "Dieser Stick ist schreibgeschützt." if part.get("ro") is True or disk.get("ro") is True else None)})
    return found


def usb_find(system: System, number: str) -> dict:
    found = [stick for stick in usb_sticks(system) if number in stick["inside"]]
    if len(found) != 1:
        raise InstallError("Zwei USB-Sticks haben dieselbe Kennung. Bitte nur einen davon einstecken." if found else
                           "Der USB-Stick steckt nicht am Pi.")
    if not found[0]["reads"]:
        raise InstallError(found[0]["why"])
    return found[0]


def usb_broke(system: System, number: str, exc: OSError) -> str:
    """A copy broke off: why, for the page."""
    say(f"✗ USB-Stick: {exc}")
    try:
        usb_find(system, number)
    except InstallError:
        return "Der USB-Stick wurde mitten im Schreiben abgezogen."
    return "Auf dem USB-Stick ist zu wenig Platz." if exc.errno == errno.ENOSPC else USB_BROKEN


@contextmanager
def usb_mounted(system: System, root: Path, stick: dict, writing: bool = False):
    """The stick's top folder, open, for as long as this lasts."""
    at = root / BACKUP_DIR.lstrip("/") / USB_AT
    at.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    at.mkdir(mode=0o700, exist_ok=True)
    options = ",".join(filter(None, ("nosuid,nodev,noexec,noatime", USB_KINDS[stick["kind"]])))
    for mode in ("rw",) if writing else ("ro", "rw"):   # a desktop may have mounted it to write: then reading alone is refused
        try:
            system.mount(stick["path"], stick["kind"], at, f"{mode},{options}")
            break
        except CommandError as exc:
            problem = exc
    else:
        at.rmdir()
        say(f"✗ USB-Stick: {problem.detail}")
        raise InstallError(USB_BROKEN)
    try:
        top = os.open(at, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield top
        finally:
            os.close(top)
    finally:
        try:
            system.unmount(at)
            at.rmdir()
        except (CommandError, OSError) as exc:
            say(f"  Hinweis: Der USB-Stick ließ sich nicht abmelden ({exc}).")


def usb_files(top: int, here: str | None) -> list[dict]:
    """The locked files on a mounted stick, the newest first: [{"file", "size", "created", "version", "same", "kdf"}]."""
    found = []
    for place in (f"{USB_FOLDER}/", ""):
        try:
            folder = os.open(place or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
        except OSError:
            continue
        try:
            for name in sorted(os.listdir(folder), reverse=True)[:500]:
                if not USB_FILE.fullmatch(place + name):
                    continue
                try:
                    fd = open_file(folder, name)
                except InstallError:   # a folder with such a name
                    continue
                if fd is None:
                    continue
                with os.fdopen(fd, "rb") as fh:
                    about, size = locked_head(fh), os.fstat(fh.fileno()).st_size
                if about:
                    origin = backup_origin(about, here)
                    found.append({"file": place + name, "size": size, "kdf": about["kdf"],
                                  **{key: origin[key] for key in ("created", "version", "same")}})
        except OSError as exc:
            say(f"✗ USB-Stick: {exc}")
            raise InstallError(USB_BROKEN) from exc
        finally:
            os.close(folder)
    return sorted(found, key=lambda x: x["created"] or "", reverse=True)


def usb_file(top: int, path: str) -> int | None:
    """One of these files, opened. None: it is gone."""
    place, _, name = path.rpartition("/")
    try:
        folder = os.open(place or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
    except OSError:
        return None
    try:
        return open_file(folder, name)
    finally:
        os.close(folder)


def usb_look(system: System, root: Path) -> list[dict]:
    """The sticks at the Pi, for the app, and the locked files on them."""
    looked, room = [], USB_LISTED
    for stick in usb_sticks(system):
        view = {**{key: stick[key] for key in ("id", "name", "label", "size", "system", "why")}, "files": []}
        if stick["reads"]:
            try:
                with usb_mounted(system, root, stick) as top:
                    view["files"] = usb_files(top, device_number(root))[:room]
            except InstallError as exc:
                view["why"] = view["why"] or str(exc)
        room -= len(view["files"])
        looked.append(view)
    return looked


def usb_note(root: Path) -> dict | None:
    """The stick that gets the copies, as usb_copy left it: {"id", "name", "label", "size", "last": when a copy went there,
    "backup": of which one, "files": [{"file", "at", "kind"}] – the copies this Pi has written there, the newest first –,
    "trouble": {"since", "why"} or None}."""
    try:
        note = json.loads((root / BACKUP_DIR.lstrip("/") / USB_NOTE).read_text(encoding="utf-8"))
        return note if USB_ID.fullmatch(note["id"]) and isinstance(note["files"], list) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def usb_choose(system: System, root: Path, number: str | None, kept: dict | None) -> None:
    """„USB-Stick einrichten“: this one from now on, if the first copy works – and „Nicht mehr benutzen“ (None)."""
    path, before = root / BACKUP_DIR.lstrip("/") / USB_NOTE, usb_note(root)
    if number is None:
        path.unlink(missing_ok=True)
        say("✓ Kein USB-Stick mehr für die Sicherungen – die Kopien darauf bleiben")
        return
    stick = usb_find(system, number)
    if stick["why"]:
        raise InstallError(stick["why"])
    make_backup(system, root, "hand")
    note = {**{key: stick[key] for key in ("id", "name", "label", "size")}, "last": None, "backup": None, "trouble": None,
            "files": before["files"] if before and before["id"] == number else []}
    try:
        usb_copy(system, root, note, kept)
    except OSError as exc:
        raise InstallError(usb_broke(system, number, exc)) from exc
    write_root_secret(path, json.dumps(note, ensure_ascii=False) + "\n")


def usb_follow(system: System, root: Path, kept: dict | None) -> None:
    """After a new backup: a copy onto the stick, if there is one for it. What does not work is noted for the page – the backup
    itself lies on the Pi, whatever happens here."""
    note = usb_note(root)
    if note is None:
        return
    try:
        usb_copy(system, root, note, kept)
        note["trouble"] = None
    except (InstallError, OSError) as exc:
        why = str(exc) if isinstance(exc, InstallError) else usb_broke(system, note["id"], exc)
        note["trouble"] = {"since": (note.get("trouble") or {}).get("since") or now_text(), "why": why}
        say(f"✗ Keine Kopie auf dem USB-Stick: {why}")
    write_root_secret(root / BACKUP_DIR.lstrip("/") / USB_NOTE, json.dumps(note, ensure_ascii=False) + "\n")


def usb_copy(system: System, root: Path, note: dict, kept: dict | None) -> None:
    """The newest backup, locked, onto the stick – and away with the oldest ones there. note is brought up to date."""
    if kept is None:
        raise InstallError("Für die Sicherung ist noch kein Passwort gesetzt.")
    newest = next((b for b in backups(root) if b["kind"] != "restore"), None)
    if newest is None:
        raise InstallError("Es gibt noch keine Sicherung.")
    stick = usb_find(system, note["id"])
    if stick["why"]:
        raise InstallError(stick["why"])
    about = check_backup(newest["path"])
    device = about.get("device") or re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname().split(".")[0])[:30] or "pi"
    name = f"holitherm-sicherung-{device}-{datetime.fromisoformat(newest['at']):%Y%m%d-%H%M%S}.holitherm"
    with usb_mounted(system, root, stick, writing=True) as top:
        try:
            os.mkdir(USB_FOLDER, 0o755, dir_fd=top)
        except FileExistsError:
            pass
        folder = os.open(USB_FOLDER, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
        try:
            for left in os.listdir(folder):   # the power went while one was written
                if re.fullmatch(r"\.holitherm-[0-9a-f]{8}\.tmp", left):
                    os.unlink(left, dir_fd=folder)
            files = note["files"]   # right in any case, even if the copy fails
            usb_room(folder, files, newest["size"])
            usb_write(folder, name, newest["path"], about, kept)
            files[:] = [{"file": name, "at": newest["at"], "kind": newest["kind"]}, *(x for x in files if x["file"] != name)]
            for old in backups_too_many(files):
                usb_remove(folder, files, old)
            settle(folder)
        finally:
            os.close(folder)
    note.update(last=now_text(), backup=newest["id"])
    say(f"✓ Kopie auf dem USB-Stick (jetzt {len(files)})")


def usb_remove(folder: int, files: list[dict], old: dict) -> None:
    """Away with a copy this Pi has written there – if it is still there."""
    if USB_FILE.fullmatch(old["file"]) and "/" not in old["file"]:
        try:
            os.unlink(old["file"], dir_fd=folder)
        except FileNotFoundError:
            pass
    files.remove(old)


def usb_room(folder: int, files: list[dict], size: int) -> None:
    """Room for a copy: if need be, the oldest ones of this Pi go – all but the newest."""
    while True:
        disk = os.fstatvfs(folder)
        free = disk.f_bavail * disk.f_frsize
        if free >= size + (USB_FREE_MB << 20):
            return
        if len(files) < 2:
            raise InstallError(f"Auf dem USB-Stick ist zu wenig Platz ({free >> 20} MB frei).")
        usb_remove(folder, files, files[-1])


class HashedFile:
    """Hands on what is written, and keeps its checksum."""

    def __init__(self, target):
        self.target, self.sum = target, hashlib.sha256()

    def write(self, data: bytes) -> None:
        self.sum.update(data)
        self.target.write(data)

    def flush(self) -> None:
        self.target.flush()


def usb_write(folder: int, name: str, backup: Path, about: dict, kept: dict) -> None:
    """The backup, locked, as a file of this name. What the stick says it has written is read from it again: worn-out ones, and
    those that only pretend their size, keep quiet about it."""
    tmp = f".holitherm-{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
    try:
        with os.fdopen(fd, "r+b") as fh:
            written = HashedFile(fh)
            lock_backup(backup, about, kept, written)
            settle(fh.fileno())
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)   # else it would come out of the Pi's memory
            fh.seek(0)
            if hashlib.file_digest(fh, "sha256").digest() != written.sum.digest():
                raise InstallError("Der USB-Stick speichert nicht zuverlässig. Bitte nimm einen anderen.")
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp, dir_fd=folder)
        raise


def backup_request(text: str) -> dict:
    """The app's request, checked."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise InstallError("Die Anfrage der App zur Sicherung ist unlesbar.") from exc
    if not isinstance(raw, dict) or raw.get("action") not in BACKUP_ACTIONS or (
            raw["action"] == "make" and raw.get("kind") not in ("auto", "hand")):
        raise InstallError("Unbekannte Anfrage zur Sicherung.")
    if raw["action"] == "password":
        kdf, hexed = raw.get("kdf"), re.compile(r"[0-9a-f]{128}")
        if not (isinstance(raw.get("key"), str) and hexed.fullmatch(raw["key"]) and isinstance(raw.get("old") or "", str)
                and isinstance(kdf, dict) and set(kdf) == {"name", "n", "r", "p", "salt"} and kdf["name"] == "scrypt"
                and all(type(kdf[x]) is int and 0 < kdf[x] <= 1 << 17 for x in ("n", "r", "p"))
                and isinstance(kdf["salt"], str) and re.fullmatch(r"[0-9a-f]{32}", kdf["salt"])):
            raise InstallError("Das Passwort für die Sicherung kam nicht richtig an.")
    if raw["action"] == "open":   # one on the Pi, or a locked file: from a phone or PC, or on a USB stick
        given, form = (raw.get("key"), r"[0-9a-f]{128}") if "key" in raw else (raw.get("backup"), r"\d{4,9}")
        if not (request_id(text) and isinstance(given, str) and re.fullmatch(form, given)):
            raise InstallError("Unbekannte Anfrage zur Sicherung.")
        if "stick" in raw and not (isinstance(raw.get("file"), str) and USB_FILE.fullmatch(raw["file"])):
            raise InstallError("Unbekannte Anfrage zur Sicherung.")
    if raw["action"] in ("open", "stick") and not (raw.get("stick") is None or isinstance(raw["stick"], str)
                                                  and USB_ID.fullmatch(raw["stick"])):
        raise InstallError("Unbekannte Anfrage zur Sicherung.")
    return raw


def run_backup(system: System, root: Path, folder: int, request: dict, status: dict) -> None:
    action, kept = request["action"], backup_key(root)
    if action == "password":
        if kept and not hmac.compare_digest(kept["key"], request.get("old") or ""):
            raise InstallError("Das bisherige Passwort stimmt nicht. Vergessen? Die Anleitung zeigt unter „Sicherung“, wie du es "
                               "löschst.")
        write_root_secret(root / BACKUP_DIR.lstrip("/") / BACKUP_KEY, json.dumps(
            {"key": request["key"], "kdf": request["kdf"], "since": now_text()}) + "\n")
        say("✓ Passwort für die Sicherung gesetzt")
    if action == "open":
        status["opened"] = open_backup(system, root, folder, request)
        say("✓ Sicherung geöffnet und geprüft – zurückgespielt ist noch nichts")
    if action == "save" and kept is None:
        raise InstallError("Für die Sicherung ist noch kein Passwort gesetzt.")
    if action in ("make", "save"):
        made = make_backup(system, root, request.get("kind") or "hand")
        status["made"] = made["id"]
        say(f"✓ Sicherung {made['id']} angelegt ({max(1, made['size'] >> 10)} KB)")
    if action in ("make", "copy"):
        usb_follow(system, root, kept)
    if action == "stick":
        usb_choose(system, root, request.get("stick"), kept)
    if action == "sticks":
        status["sticks"] = usb_look(system, root)
    if action == "save":
        tmp = f".{BACKUP_OUT}.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            with os.fdopen(fd, "r+b") as fh:
                lock_backup(made["path"], check_backup(made["path"]), kept, fh)
                with tempfile.TemporaryFile(dir=root / BACKUP_DIR.lstrip("/")) as again:   # it can be opened, too
                    unlock_backup(fh, bytes.fromhex(kept["key"]), again)
                    again.seek(0)
                    with open(made["path"], "rb") as plain:
                        if hashlib.file_digest(again, "sha256").digest() != hashlib.file_digest(plain, "sha256").digest():
                            raise InstallError("Die verschlüsselte Datei ließ sich nicht wieder öffnen.")
                system.fchown(fh.fileno())
                status["size"] = os.fstat(fh.fileno()).st_size
            os.replace(tmp, BACKUP_OUT, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            os.unlink(tmp, dir_fd=folder)
            raise
        say(f"✓ Verschlüsselt zum Speichern ({max(1, status['size'] >> 10)} KB)")


def backup_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-sicherung.service when the app asks for a backup. The result and the list of the backups go to
    backup-status.json."""
    root = Path(args.root)
    data_dir = root / DATA_DIR.lstrip("/")
    try:
        folder = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, BACKUP_REQUEST)
        finally:
            try:
                os.unlink(BACKUP_REQUEST, dir_fd=folder)   # at once: it may hold a key, and the path unit restarts us
            except FileNotFoundError:
                pass
        if text is None:
            say("Keine Anfrage der App zur Sicherung – nichts zu tun.")
            return
        status = {"id": request_id(text), "action": None, "state": "running", "started": now_text()}
        try:
            request = backup_request(text)
            status["action"] = request["action"]
            close_old_backup(root)
            backup_status(system, root, folder, status)
            run_backup(system, root, folder, request, status)
            status["state"] = "done"
        except InstallError as exc:   # reported to the app
            status.update(state="failed", message=str(exc))
            say(f"✗ {exc}")
        except (OSError, ValueError, tarfile.TarError) as exc:
            status.update(state="failed", message=f"Die Sicherung ist fehlgeschlagen ({getattr(exc, 'strerror', None) or exc}).")
            say(f"✗ {status['message']}")
        finally:
            if status["state"] == "running":   # an error in this script: the app must not wait for ever
                status.update(state="failed", message=f"Unerwarteter Fehler – Meldungen: journalctl -u {NAME}-sicherung")
            status["finished"] = now_text()
            backup_status(system, root, folder, status)
    finally:
        os.close(folder)


def backup_status(system: System, root: Path, folder: int, status: dict) -> None:
    """For the app: how its order goes, the backups on the Pi, whether there is a password (never the key itself), and the USB
    stick for the copies."""
    kept, stick = backup_key(root), usb_note(root)
    write_status(folder, BACKUP_STATUS, {
        **status, "password": {"since": kept.get("since"), "kdf": kept["kdf"]} if kept else None,
        "stick": {key: stick.get(key) for key in ("id", "name", "label", "size", "last", "trouble")} if stick else None,
        "backups": [{key: b[key] for key in ("id", "at", "kind", "size")} for b in backups(root)]}, system)


# ---------------------------------------------------------------------- „Zurückspielen“ (Einrichtung › System › Sicherung)
# In two steps. First the backup is opened (action „open“ of the service above): one of those on the Pi, or a locked file from a
# phone or PC. Root reads it to its last byte, keeps it as BACKUP_OPENED and tells the app what is in it. Nothing has changed –
# the page asks once more. Then the app places {data}/restore-request.json, and holitherm-einspielen.path starts this script
# (--restore) in a service of its own – not in the one above: that may not touch the programs and their folders.
#   1. Every file is laid ready on the disk (RESTORE_STAGE). If there is no room for it, nothing has happened yet.
#   2. The app stops, and the programs whose files change. A backup of what is there now is made: the way back.
#   3. File by file the new ones take the place of the old (put_back).
#   4. The app starts. If it does not, the backup of step 2 takes the same way – and the page says so.
# All the while RESTORE_MARK lies in BACKUP_DIR. When the power goes, the path unit finds it at the next start of the Pi, and it
# all begins again with step 1.
#
# What the backup does not know at all – Zigbee was set up only later – stays as it is, and so do this Pi's WLAN, its login at
# Tailscale, and a PIN or a password for the home network that is set here: whoever puts a backup back knows these, not those
# of then, and nobody shall open the app to everyone by accident. Programs that belong to the backup but are missing here (a
# new memory card) the app has set up afterwards, one by one, as if someone tapped the buttons: heizapp/restore.py, by
# RESTORE_NOTE.
def open_backup(system: System, root: Path, folder: int, request: dict) -> dict:
    """Opens a backup to put it back. Returns what the page shows of it before it asks once more."""
    base = root / BACKUP_DIR.lstrip("/")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    if (base / RESTORE_MARK).exists():
        raise InstallError("Gerade wird schon eine Sicherung zurückgespielt.")
    close_backup(root)
    tmp = base / f".{BACKUP_OPENED}.tmp"
    try:
        if "key" in request:
            stick = usb_find(system, request["stick"]) if request.get("stick") else None
            with usb_mounted(system, root, stick) if stick else contextlib.nullcontext(folder) as top:
                fd = usb_file(top, request["file"]) if stick else open_file(folder, RESTORE_FILE)
                if fd is None:
                    raise InstallError("Die Datei ist nicht mehr da – bitte noch einmal auswählen.")
                with os.fdopen(fd, "rb") as source:
                    backup_room(base, os.fstat(fd).st_size)
                    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as target:
                        unlock_backup(source, bytes.fromhex(request["key"]), target)
            settle(tmp)
        else:
            path = next((b["path"] for b in backups(root) if b["id"] == request["backup"]), None)
            if path is None:
                raise InstallError("Diese Sicherung gibt es nicht mehr – bitte eine andere wählen.")
            os.link(path, tmp)   # it stays, even if its turn to go comes meanwhile
        about = check_backup(tmp)
        restorable(about, root)
        write_root_secret(base / f"{BACKUP_OPENED}.json", json.dumps({"id": request["id"], "at": now_text()}) + "\n")
        os.replace(tmp, base / f"{BACKUP_OPENED}.tar.gz")
    finally:
        tmp.unlink(missing_ok=True)
    zigbee = about.get("zigbee") if isinstance(about.get("zigbee"), dict) else {}
    return {"id": request["id"], **backup_origin(about, device_number(root)), "size": about["inside"]["size"],
            **{key: about["inside"][key] for key in ("rooms", "plans", "cameras")},
            "pin": about["inside"]["pin"] and pin_here(root) is None,   # whether that of the backup applies afterwards
            "login": about["inside"]["login"] and login_here(root) is None,
            "devices": zigbee.get("devices") if type(zigbee.get("devices")) is int else None}


def close_backup(root: Path) -> None:
    for end in (".json", ".tar.gz"):
        (root / BACKUP_DIR.lstrip("/") / f"{BACKUP_OPENED}{end}").unlink(missing_ok=True)


def close_old_backup(root: Path) -> None:
    """Away with one that was opened and then not put back after all."""
    with contextlib.suppress(OSError):
        age = time.time() - (root / BACKUP_DIR.lstrip("/") / f"{BACKUP_OPENED}.json").stat().st_mtime
        if not 0 <= age < BACKUP_OPEN_FOR and not (root / BACKUP_DIR.lstrip("/") / RESTORE_MARK).exists():
            close_backup(root)


def backup_origin(about: dict, here: str | None) -> dict:
    """Where a backup comes from: when, why and with which version it was made, and whether on this Pi (here: its number)."""
    try:
        created = datetime.fromisoformat(about["created"]).astimezone().isoformat(timespec="seconds")
    except (KeyError, TypeError, ValueError, OverflowError):
        created = None
    return {"created": created, "kind": about.get("kind") if about.get("kind") in ("auto", *BACKUP_OTHERS) else None,
            "version": about["version"] if version_key(about.get("version")) else None,
            "same": here is not None and about.get("device") == here}


def restorable(about: dict, root: Path) -> None:
    """InstallError if it cannot be put back here. A newer HoLiTherm may have written what this one does not understand."""
    here = version_key(release_info(root / APP_DIR.lstrip("/") / "current").get("version"))
    made = version_key(about.get("version"))
    if made and here and made > here:
        raise InstallError(BACKUP_NEWER)
    if not about["inside"]["app"]:
        raise InstallError("In dieser Sicherung fehlen die Daten von HoLiTherm.")


def backup_room(base: Path, size: int) -> None:
    free = free_mb(base)
    if free is not None and free < (size >> 20) + BACKUP_FREE_MB:
        raise InstallError(f"Dafür ist zu wenig Platz auf der Speicherkarte ({free} MB frei).")


def lay_ready(root: Path, backup: Path, damaged: bool = False) -> tuple[dict, dict[str, Path]]:
    """Step 1: every file of the backup as one of its own in RESTORE_STAGE. Returns what the backup says about itself, and
    {name in the backup: file}."""
    stage, laid = root / BACKUP_DIR.lstrip("/") / RESTORE_STAGE, {}
    shutil.rmtree(stage, ignore_errors=True)   # of a run that the power cut off
    about = check_backup(backup, damaged)
    backup_room(stage.parent, about["inside"]["size"])
    stage.mkdir(mode=0o700)
    for name, data in backup_entries(backup):
        if name != BACKUP_ABOUT:
            laid[name] = stage / str(len(laid))
            with os.fdopen(os.open(laid[name], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as fh:
                fh.write(data)
    os.sync()
    return about, laid


@contextmanager
def inner_folder(top: int, path: str, system: System, user: str | None, mode: int):
    """(folder, name) for path below the folder top – missing folders are made, a link is never followed."""
    *folders, name = path.split("/")
    opened: list[int] = []
    try:
        for folder in folders:
            opened.append(open_folder(folder, system, opened[-1] if opened else top, user, mode))
        yield opened[-1] if opened else top, name
    finally:
        for fd in opened:
            os.close(fd)


def put_back(system: System, root: Path, laid: dict[str, Path], grown: list[str] = (), exact: bool = False) -> None:
    """Step 3: the files laid ready take their places. grown: the folders of recordings that stay (records_grown). exact: the way
    back – everything as it was, also what the backup does not know and what else stays."""
    for part, user, mode, account in (("app", None, 0o750, None), ("zigbee", ZIGBEE_USER, 0o700, zigbee_account),
                                      ("matter", MATTER_USER, 0o700, matter_account)):
        files = {name.partition("/")[2]: path for name, path in laid.items() if name.startswith(f"{part}/")}
        place = root / BACKUP_PLACES[part].lstrip("/")
        if not files and not (exact and place.is_dir()):
            continue
        if account:
            account(system)
        place.parent.mkdir(parents=True, exist_ok=True)
        top = open_folder(place, system, user=user, mode=mode)
        try:
            stay = what_stays(root, top, files, grown) if part == "app" and not exact else set()
            for path in sorted(files):
                if path in stay:
                    continue
                fd = os.open(files[path], os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    os.fchmod(fd, 0o600)
                    system.fchown(fd, user)
                finally:
                    os.close(fd)
                with inner_folder(top, path, system, user, mode) as (folder, name):
                    os.replace(files[path], name, dst_dir_fd=folder)
            for path in backup_look(part, top):
                if path not in files and path not in stay:
                    with inner_folder(top, path, system, user, mode) as (folder, name):
                        os.unlink(name, dir_fd=folder)
            if part == "app":
                drop_versions_before(top)
            elif part == "matter":
                drop_empty_folders(top)
        finally:
            os.close(top)
    put_back_login(root, laid.get(f"system/{NAME}"), exact)
    os.sync()


def what_stays(root: Path, top: int, files: dict[str, Path], grown: list[str]) -> set[str]:
    """What is not taken from the backup but stays as it is here, in the app's folder: recordings that have only grown, and who
    may look in over the Fernhilfe – a choice made at this Pi stays, and an approval of then has ended in any case. A PIN that
    is set here goes into the backup's settings."""
    here, pin = backup_look("app", top), pin_here(root)
    if pin and "data/data.json" in files:
        settings = json.loads(files["data/data.json"].read_bytes())
        kept = settings.get("settings")
        settings["settings"] = {**(kept if isinstance(kept, dict) else {}), "pin": pin}
        files["data/data.json"].write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    stay = {path for path in (*files, *here) if (records := BACKUP_RECORDS.match(path)) and records[1] in grown}
    if REMOTE_SETTINGS in here:
        stay.add(REMOTE_SETTINGS)
    elif REMOTE_SETTINGS in files:
        try:
            mode = json.loads(files[REMOTE_SETTINGS].read_bytes())["mode"]
        except (ValueError, KeyError, TypeError):   # as the app takes it, too
            mode = "ask"
        files[REMOTE_SETTINGS].write_text(json.dumps({"mode": mode, "until": None}), encoding="utf-8")
    return stay


def records_grown(root: Path, laid: dict[str, Path], same: bool) -> list[str]:
    """On the same Pi: the folders of recordings that have only grown since the backup was made. They stay, so nothing recorded
    since gets lost – with all that stands beside the recordings: with an old reading of a plug's meter, the power since then
    would count twice."""
    if not same:
        return []
    top = os.open(root / DATA_DIR.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        here = {records[1] for path in backup_look("app", top) if (records := BACKUP_RECORDS.match(path))}
        files = {path.removeprefix("app/"): file for path, file in laid.items() if path.startswith("app/")}
        replaced = {records[1] for path, file in files.items() if (records := BACKUP_RECORDS.match(path))
                    and not path.endswith(".json") and not begins_with(top, path, file)}
        return sorted(here - replaced)
    finally:
        os.close(top)


def begins_with(top: int, path: str, start: Path) -> bool:
    """The file path below the folder top begins with everything that stands in the file start."""
    opened: list[int] = []
    try:
        for name in path.split("/")[:-1]:
            opened.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=opened[-1] if opened else top))
        fd = open_file(opened[-1] if opened else top, path.rpartition("/")[2])
        if fd is None:
            return False
        with os.fdopen(fd, "rb") as now, open(start, "rb") as then:
            while piece := then.read(BACKUP_PIECE):
                if now.read(len(piece)) != piece:
                    return False
        return True
    except FileNotFoundError:
        return False
    finally:
        for fd in opened:
            os.close(fd)


def drop_empty_folders(top: int) -> None:
    """The Matter program keeps one folder for each part of its data: none may stay behind without its files – what is left in it
    says only that the program was running (.lock, .pid)."""
    for _, folders, names, fd in os.fwalk(".", topdown=False, dir_fd=top):
        for name in names:
            if name.endswith((".lock", ".pid", ".tmp")):
                os.unlink(name, dir_fd=fd)
        for name in folders:
            with contextlib.suppress(OSError):   # not empty: it belongs to the backup
                os.rmdir(name, dir_fd=fd)


def drop_versions_before(top: int) -> None:
    """The versions before (heizapp/files.py) belong to what was here: the app would take one of them if a file is missing."""
    for _, _, names, fd in os.fwalk(".", dir_fd=top):
        for name in names:
            if name.endswith(".vorher"):
                os.unlink(name, dir_fd=fd)


def put_back_login(root: Path, laid: Path | None, exact: bool) -> None:
    """The password for the home network, in /etc/default/holitherm – unless there is one here. No other line of the backup's:
    it could tell the app anything at its start."""
    path = root / BACKUP_PLACES["system"].lstrip("/") / NAME
    try:
        have = path.read_text(encoding="utf-8")
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        have, mode = None, 0o600
    if exact:
        if laid is None:
            path.unlink(missing_ok=True)
        else:
            write_system_file(path, laid.read_bytes(), mode)
        return
    wanted = login_line(laid.read_bytes()) if laid else None
    if wanted and not login_line((have or "").encode()):
        write_system_file(path, ("\n".join([*(have or "").splitlines(), wanted]) + "\n").encode(), mode)


def restore_thread(system: System, root: Path, laid: dict[str, Path]) -> None:
    """The Thread stick – unless there is another one here – and the network of its router: last of all, for there is no way
    back from here. If the router had another network until now, it goes; set up again, it gets the one of the backup."""
    base = root / THREAD_DIR.lstrip("/")

    def content(name: str) -> bytes:
        return laid[f"thread/{name}"].read_bytes() if f"thread/{name}" in laid else b""

    stick, here = thread_noted(content(THREAD_STICK)), (thread_kept(root) or {}).get("port")
    if stick and here not in [item["id"] for item in serial_ports(root)]:
        write_system_file(base / THREAD_STICK, (json.dumps(stick, indent=1) + "\n").encode())
    wanted, before = router_noted(content(ROUTER_NETWORK)), router_kept(root)
    if wanted and (before is None or before["dataset"] != wanted["dataset"]):
        if router_unit_port(root):
            router_remove(system, root)
        shutil.rmtree(root / ROUTER_DATA.lstrip("/"), ignore_errors=True)
        write_root_secret(base / ROUTER_NETWORK, json.dumps({"dataset": wanted["dataset"], "at": now_text()}) + "\n")


def restore_note(about: dict, root: Path) -> dict:
    """RESTORE_NOTE: what the app says about it, and which programs were set up where the backup was made."""
    zigbee = about.get("zigbee") if isinstance(about.get("zigbee"), dict) else {}
    channel, port = zigbee.get("channel"), zigbee.get("port")
    return {**backup_origin(about, device_number(root)), "at": now_text(), "wanted": {
        "zigbee": {"channel": channel, "port": port if isinstance(port, str) and re.fullmatch(r"[\w.:+-]{1,200}", port) else None}
        if type(channel) is int and channel in range(11, 27) else None,
        "router": isinstance(about.get("thread"), str), "matter": about.get("matter") is True,
        "camera": about.get("camera") is True}}


def restore_request(text: str, root: Path) -> str:
    """The app's request: which opened backup it means. Returns the number of the order that opened it."""
    try:
        raw = json.loads(text)
        opened = json.loads((root / BACKUP_DIR.lstrip("/") / f"{BACKUP_OPENED}.json").read_text(encoding="utf-8"))["id"]
        meant = raw["opened"] if raw["action"] == "restore" and request_id(text) else None
    except OSError:
        raise InstallError("Die Sicherung ist nicht mehr geöffnet – bitte noch einmal auswählen.") from None
    except (ValueError, KeyError, TypeError) as exc:
        raise InstallError("Unbekannte Anfrage zum Zurückspielen.") from exc
    if meant is None or meant != opened:
        raise InstallError("Die Sicherung ist nicht mehr geöffnet – bitte noch einmal auswählen.")
    return opened


def app_starts(system: System, root: Path) -> bool:
    system.run("systemctl", "reset-failed", NAME, check=False)
    system.run("systemctl", "start", NAME, check=False)
    if wait_until_up(configured_port(root / UNIT.lstrip("/")) or DEFAULT_PORT, 90) is not None:
        return True
    say(system.run("journalctl", "-u", NAME, "-n", "25", "--no-pager", check=False))
    return False


def run_restore(system: System, root: Path, folder: int, mark: dict, keep) -> str:
    """Steps 1 to 4. mark: what must outlast a power cut – keep() puts it on the disk. Returns what the app shows."""
    if mark["tries"] > (2 if mark.get("before") else 1) * RESTORE_TRIES:   # not even the way back, or the first step, has ended
        raise InstallError("Das Zurückspielen wurde immer wieder unterbrochen. Bitte noch einmal versuchen.")
    base = root / BACKUP_DIR.lstrip("/")
    parts = {"zigbee": (ZIGBEE_SERVICE, ZIGBEE_SERVICE_UNIT), "matter": (MATTER_SERVICE, MATTER_SERVICE_UNIT)}
    about, laid = lay_ready(root, base / f"{BACKUP_OPENED}.tar.gz")
    places = [root / BACKUP_PLACES[part].lstrip("/") for part in ("app", *parts)]
    if any(place.is_dir() and place.stat().st_dev != base.stat().st_dev for place in places):   # else a file cannot just move
        raise InstallError("Die Daten liegen hier auf verschiedenen Laufwerken – so lässt sich nichts zurückspielen.")
    there = [value for part, value in parts.items() if any(name.startswith(f"{part}/") for name in laid)
             and (root / value[1].lstrip("/")).exists()]
    if "services" not in mark:   # those that start with the Pi: they get started again
        mark["services"] = [service for service, _ in there if system.ok("systemctl", "is-enabled", "--quiet", service)]
        system.sleep(2)   # the app still has to tell the page that it begins
    keep()
    for service, _ in there:   # not even after a power cut may one of them start with half of its files
        system.run("systemctl", "disable", "--now", service, check=False)
    system.run("systemctl", "stop", NAME, check=False)
    if not mark.get("before"):
        mark["before"] = make_backup(system, root, "restore")["id"]
        same = backup_origin(about, device_number(root))["same"]
        mark["grown"] = records_grown(root, laid, same)   # only once: later it looks different
        say(f"• Den jetzigen Stand gesichert (Nr. {mark['before']})")
        keep()
    try:
        if mark["tries"] > RESTORE_TRIES:
            raise InstallError("Das Zurückspielen wurde mehrmals unterbrochen.")
        put_back(system, root, laid, mark["grown"])
        write_private(folder, RESTORE_NOTE, json.dumps(restore_note(about, root)) + "\n", system)
        say("• Die Dateien der Sicherung liegen an ihrem Platz")
        if not app_starts(system, root):
            raise InstallError("HoLiTherm startet mit dieser Sicherung nicht.")
    except Exception as exc:   # also a mistake in here: nothing stays half done
        why = str(exc) if isinstance(exc, InstallError) else f"Das ging schief ({getattr(exc, 'strerror', None) or repr(exc)})"
        say(f"✗ {why} – zurück zum Stand von vorher")
        restore_way_back(system, root, folder, mark)
        raise InstallError(f"{why.rstrip('.')}. Der Stand von vorher ist wieder da.") from exc
    try:
        restore_thread(system, root, laid)
    except (InstallError, OSError) as exc:   # the rest is back
        say(f"⚠ Das Thread-Netz der Sicherung ließ sich nicht übernehmen: {exc}")
    return "Die Sicherung ist zurückgespielt."


def restore_way_back(system: System, root: Path, folder: int, mark: dict) -> None:
    """The state from before, as it was."""
    path = next((b["path"] for b in backups(root) if b["id"] == mark["before"]), None)
    if path is None:
        raise InstallError("Auch der Stand von vorher ließ sich nicht zurückholen: Seine Sicherung fehlt.")
    system.run("systemctl", "stop", NAME, check=False)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(RESTORE_NOTE, dir_fd=folder)
    put_back(system, root, lay_ready(root, path, damaged=True)[1], exact=True)
    if not app_starts(system, root):
        raise InstallError("Auch mit dem Stand von vorher startet HoLiTherm nicht.")


def restore_from_app(args: argparse.Namespace, system: System) -> None:
    """Run by holitherm-einspielen.service: when the app asks for it – and after a power cut that came in between."""
    root = Path(args.root)
    base = root / BACKUP_DIR.lstrip("/")
    try:
        folder = os.open(root / DATA_DIR.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        (base / RESTORE_MARK).unlink(missing_ok=True)   # else the path unit starts us again and again
        raise InstallError(f"Datenordner {DATA_DIR} fehlt oder ist kein Ordner ({exc.strerror}).") from exc
    try:
        try:
            text = read_private(folder, RESTORE_REQUEST)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(RESTORE_REQUEST, dir_fd=folder)
        try:
            mark = json.loads((base / RESTORE_MARK).read_text(encoding="utf-8"))
            say("• Das Zurückspielen wurde unterbrochen – es beginnt noch einmal")
        except (OSError, ValueError):
            mark = None
        if mark is None and text is None:
            (base / RESTORE_MARK).unlink(missing_ok=True)
            say("Keine Anfrage der App zum Zurückspielen – nichts zu tun.")
            return
        status = {"id": (mark or {}).get("id") or request_id(text), "state": "running", "started": now_text()}

        def keep() -> None:
            write_root_secret(base / RESTORE_MARK, json.dumps(mark) + "\n")

        try:
            if mark is None:
                restore_request(text, root)
                mark = {"id": status["id"], "tries": 0}
            mark["tries"] += 1
            keep()   # from here on it comes to an end, whatever happens …
            write_status(folder, RESTORE_STATUS, status, system)   # … and only then the app hears that it runs
            zigbee = root / ZIGBEE_DIR.lstrip("/")
            with install_lock(root / APP_DIR.lstrip("/")), (
                    install_lock(zigbee, "die Arbeit an den Zigbee-Programmen") if zigbee.is_dir() else contextlib.nullcontext()):
                status["message"] = run_restore(system, root, folder, mark, keep)
            status["state"] = "done"
            say(f"✓ {status['message']}")
        except InstallError as exc:   # reported to the app
            status.update(state="failed", message=str(exc))
            say(f"✗ {exc}")
        except (OSError, ValueError, tarfile.TarError) as exc:
            why = getattr(exc, "strerror", None) or exc
            status.update(state="failed", message=f"Das Zurückspielen ist fehlgeschlagen ({why}).")
            say(f"✗ {status['message']}")
        finally:
            if status["state"] == "running":
                status.update(state="failed", message=f"Unerwarteter Fehler – Meldungen: journalctl -u {NAME}-einspielen")
            for service in (mark or {}).get("services") or []:
                system.run("systemctl", "reset-failed", service, check=False)
                system.run("systemctl", "enable", "--now", "--no-block", service, check=False)
            system.run("systemctl", "start", "--no-block", NAME, check=False)   # whatever went wrong
            shutil.rmtree(base / RESTORE_STAGE, ignore_errors=True)
            status["finished"] = now_text()
            try:
                write_status(folder, RESTORE_STATUS, status, system)
            finally:
                (base / RESTORE_MARK).unlink(missing_ok=True)   # until here it would begin again …
                if base.is_dir():
                    settle(base)
                close_backup(root)                              # … and need this
            backup_status(system, root, folder, {"id": None, "action": "status", "state": "done"})
    finally:
        os.close(folder)


def reset_backup_password(args: argparse.Namespace, system: System) -> None:
    """--reset-backup-password: forgotten. The backups on the Pi need none; a file saved before still needs the old one."""
    root = Path(args.root)
    (root / BACKUP_DIR.lstrip("/") / BACKUP_KEY).unlink(missing_ok=True)
    with contextlib.suppress(OSError):   # the page knows it at once
        folder = os.open(root / DATA_DIR.lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            backup_status(system, root, folder, {"id": None, "action": "status", "state": "done"})
        finally:
            os.close(folder)
    say("✓ Passwort der Sicherung gelöscht – ein neues setzt du in der App unter Einrichtung › System › Sicherung.")
    say("  Dateien, die du vorher gespeichert hast, lassen sich nur mit dem alten Passwort öffnen.")


def reset_pin(args: argparse.Namespace, system: System) -> None:
    system.run("systemctl", "stop", NAME, check=False)
    try:
        system.run("runuser", "-u", app_user(system), "--", sys.executable, f"{APP_DIR}/current/run.py",
                   "--reset-pin", "--data", f"{DATA_DIR}/data/data.json")
    finally:
        system.run("systemctl", "start", NAME, check=False)
    say("✓ PIN gelöscht – die Einrichtung ist wieder ohne PIN zugänglich.")


def uninstall(args: argparse.Namespace, system: System) -> None:
    root = Path(args.root)
    move_old_installation(system, root)   # FlowThermPi goes the same way
    with install_lock(root / APP_DIR.lstrip("/")):
        system.run("systemctl", "disable", "--now", f"{NAME}-update.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-wifi.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-remote.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-zigbee.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-logs.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-sicherung.path", check=False)
        system.run("systemctl", "disable", "--now", f"{NAME}-einspielen.path", check=False)
        system.run("systemctl", "disable", "--now", NAME, check=False)
        for unit in (UNIT, UPDATE_UNIT, UPDATE_PATH, WIFI_UNIT, WIFI_PATH, REMOTE_UNIT, REMOTE_PATH, ZIGBEE_UNIT, ZIGBEE_PATH,
                     LOGS_UNIT, LOGS_PATH, BACKUP_UNIT, BACKUP_PATH, RESTORE_UNIT, RESTORE_PATH):
            path = root / unit.lstrip("/")
            if path.exists():
                path.unlink()
        system.run("systemctl", "daemon-reload", check=False)
        if router_unit_port(root) or (args.purge and system.user_exists(ROUTER_USER)):
            router_remove(system, root, keep_data=not args.purge)
            say(f"✓ Thread-Router entfernt ({ROUTER_DIR}).")
        if matter_set_up(root) or (root / MATTER_DIR.lstrip("/")).exists() or (args.purge and system.user_exists(MATTER_USER)):
            matter_remove(system, root, keep_data=not args.purge)
            say(f"✓ Matter-Programm entfernt ({MATTER_DIR})" + ("." if args.purge else
                f" – die angelernten Geräte bleiben in {MATTER_DATA}."))
        if camera_set_up(root) or (root / CAMERA_DIR.lstrip("/")).exists() or system.user_exists(CAMERA_USER):
            camera_remove(system, root)
            say(f"✓ Kamera-Programm entfernt ({CAMERA_DIR}).")
        left = [root / name.lstrip("/") for name in (ZIGBEE_DIR, MOSQUITTO_CONF, ZIGBEE_ENV, ZIGBEE_SERVICE_UNIT)]
        if args.purge:   # also what „Entfernen“ in the app kept: the paired thermostats and their user
            left.append(root / ZIGBEE_DATA.lstrip("/"))
            shutil.rmtree(root / THREAD_DIR.lstrip("/"), ignore_errors=True)   # which stick is the Thread stick
        if any(path.exists() for path in left) or (args.purge and system.user_exists(ZIGBEE_USER)):
            zigbee_remove(system, root, None, keep_data=not args.purge)
            say(f"✓ Zigbee-Programme entfernt ({ZIGBEE_DIR})." if args.purge else
                f"✓ Zigbee-Programme entfernt ({ZIGBEE_DIR}) – die angelernten Thermostate bleiben in {ZIGBEE_DATA}.")
        shutil.rmtree(root / APP_DIR.lstrip("/"), ignore_errors=True)
    say(f"✓ HoLiTherm entfernt ({APP_DIR}).")
    if system.live and shutil.which("tailscale"):
        say("  Tailscale (Fernwartung) bleibt installiert. Abmelden: sudo tailscale logout – "
            "entfernen: sudo apt remove tailscale")
    if args.purge:
        shutil.rmtree(root / DATA_DIR.lstrip("/"), ignore_errors=True)
        shutil.rmtree(root / BACKUP_DIR.lstrip("/"), ignore_errors=True)
        system.run("userdel", app_user(system), check=False)
        say(f"✓ Daten gelöscht ({DATA_DIR}, auch die Tokens und die Sicherungen).")
    else:
        say(f"  Heizungen, Tokens und Einstellungen bleiben in {DATA_DIR}, die Sicherungen in {BACKUP_DIR}\n"
            "  (alles löschen: --uninstall --purge).")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="install.py",
                                     description="HoLiTherm auf einem Raspberry Pi einrichten oder aktualisieren.")
    parser.add_argument("--port", type=int, help="Port der App (Standard 80, bei Updates der bisherige)")
    parser.add_argument("--ref", default="main", help="Git-Tag oder Branch (Standard: main)")
    parser.add_argument("--import", dest="import_dir", metavar="ORDNER",
                        help="heizungen.conf und data.json aus diesem Ordner übernehmen")
    parser.add_argument("--source", metavar="ORDNER", help="aus einem lokalen Ordner statt von GitHub installieren")
    parser.add_argument("--timezone", default=DEFAULT_TZ,
                        help=f"Zeitzone, falls noch die Werkseinstellung gilt (Standard {DEFAULT_TZ})")
    parser.add_argument("--reset-pin", action="store_true", help="PIN der Einrichtung löschen")
    parser.add_argument("--reset-backup-password", action="store_true", help="Passwort der Sicherung löschen")
    parser.add_argument("--uninstall", action="store_true", help="Dienst und Programm entfernen")
    parser.add_argument("--purge", action="store_true", help="mit --uninstall: auch alle Daten löschen")
    parser.add_argument("--from-app", action="store_true", help=argparse.SUPPRESS)  # holitherm-update.service
    parser.add_argument("--wifi", action="store_true", help=argparse.SUPPRESS)  # holitherm-wifi.service
    parser.add_argument("--remote", action="store_true", help=argparse.SUPPRESS)  # holitherm-remote.service
    parser.add_argument("--zigbee", action="store_true", help=argparse.SUPPRESS)  # holitherm-zigbee.service
    parser.add_argument("--logs", action="store_true", help=argparse.SUPPRESS)  # holitherm-logs.service
    parser.add_argument("--backup", action="store_true", help=argparse.SUPPRESS)  # holitherm-sicherung.service
    parser.add_argument("--restore", action="store_true", help=argparse.SUPPRESS)  # holitherm-einspielen.service
    parser.add_argument("--finish-move", action="store_true", help=argparse.SUPPRESS)  # holitherm-umzug.service
    parser.add_argument("--commit", help=argparse.SUPPRESS)  # with --source: Git commit of that folder
    parser.add_argument("--root", default="/", help=argparse.SUPPRESS)  # tests: work inside this folder only
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, system: System | None = None) -> int:
    args = parse_args(argv)
    if system is None:
        system = DryRun() if args.root != "/" else System()
    try:
        if sys.version_info < MIN_PYTHON:
            raise InstallError(f"Python {'.'.join(map(str, MIN_PYTHON))} oder neuer nötig, gefunden "
                               f"{platform.python_version()} – bitte ein aktuelles Raspberry Pi OS verwenden.")
        if system.live:
            check_host()
        if args.from_app:
            update_from_app(args, system)
        elif args.wifi:
            wifi_from_app(args, system)
        elif args.remote:
            remote_from_app(args, system)
        elif args.zigbee:
            zigbee_from_app(args, system)
        elif args.logs:
            logs_from_app(args, system)
        elif args.backup:
            backup_from_app(args, system)
        elif args.restore:
            restore_from_app(args, system)
        elif args.finish_move:
            finish_move(args, system)
        elif args.uninstall:
            uninstall(args, system)
        elif args.reset_pin:
            reset_pin(args, system)
        elif args.reset_backup_password:
            reset_backup_password(args, system)
        else:
            install(args, system)
        return 0
    except InstallError as exc:
        say(f"\n✗ {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
