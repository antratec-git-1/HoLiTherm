"use strict";

// The start picture („Startbild“, from 0.5.32): what HoLiTherm opens with, before the four big tabs – made for a tablet on
// the wall, fine on a phone too. It says how the house is, and has at hand what one reaches for most: a message in green,
// yellow or red, all lamps at once, the heating of a room, the last 24 hours, every room, a camera. It is built once and
// then only brought up to date (updatePanel), so nothing jumps under a finger. What it shows comes from app.js (state,
// groups() …), its colours are in panel.css. Whether it opens, and in which colour: Einrichtung › System › Aussehen.

// ------------------------------------------------------------------ signs, drawn for this app: 24 × 24, „l“ is only a line
const SIGNS = {
  birne: '<path d="M12 2.4a6.9 6.9 0 0 0-4.2 12.4c.7.5 1.1 1.3 1.1 2.1v.6h6.2v-.6c0-.8.4-1.6 1.1-2.1A6.9 6.9 0 0 0 12 ' +
    '2.4z"/><path d="M9.1 18.9h5.8v1a1.7 1.7 0 0 1-1.7 1.7h-2.4a1.7 1.7 0 0 1-1.7-1.7z"/>',
  flamme: '<path d="M12.7 2.2c.7 3.3-.9 4.9-2.6 6.7-1.7 1.9-3.5 3.8-3.5 6.7a5.7 5.7 0 0 0 ' +
    '11.4.2c.1-2.5-.8-4.7-2.3-6.2-.1 1.4-.7 2.3-1.6 2.7.5-3.7 0-7.5-1.4-10.1z"/>',
  stecker: '<path d="M8 2.8h2v4.7h4V2.8h2v4.7h2.2v3.7a6.2 6.2 0 0 1-4.7 6v4h-3v-4a6.2 6.2 0 0 1-4.7-6V7.5H8z"/>',
  wasch: '<path fill-rule="evenodd" d="M6 2.5h12A1.5 1.5 0 0 1 19.5 4v16a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 ' +
    '20V4A1.5 1.5 0 0 1 6 2.5zM12 8.2a5.3 5.3 0 1 0 0 10.6 5.3 5.3 0 0 0 0-10.6zM6.7 4.7v1.6h3V4.7zM16.5 4.5a1 1 0 1 0 0 ' +
    '2 1 1 0 0 0 0-2z"/><path class="drum" d="M8.3 14.3c1.2-1.2 2.4-1.2 3.7 0s2.5 1.2 3.7 0a3.8 3.8 0 0 1-7.4 0z"/>',
  trockner: '<path fill-rule="evenodd" d="M6 2.5h12A1.5 1.5 0 0 1 19.5 4v16a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 ' +
    '20V4A1.5 1.5 0 0 1 6 2.5zM12 8.2a5.3 5.3 0 1 0 0 10.6 5.3 5.3 0 0 0 0-10.6zM6.7 4.7v1.6h3V4.7zM16.5 4.5a1 1 0 1 0 0 ' +
    '2 1 1 0 0 0 0-2z"/><path class="l" style="stroke-width:1.5" d="M10.2 10.9c-.9 1.1.9 2.1 0 3.3M12.3 10.9c-.9 1.1.9 ' +
    '2.1 0 3.3M14.4 10.9c-.9 1.1.9 2.1 0 3.3M9.6 16.3h4.8"/>',
  kamera: '<path d="M3.5 6.5h10.8a1.8 1.8 0 0 1 1.8 1.8v2l4.4-2.5a.7.7 0 0 1 1 .6v7.2a.7.7 0 0 1-1 .6l-4.4-2.5v2a1.8 1.8 ' +
    '0 0 1-1.8 1.8H3.5a1.8 1.8 0 0 1-1.8-1.8V8.3a1.8 1.8 0 0 1 1.8-1.8z"/>',
  brief: '<path fill-rule="evenodd" d="M3.5 5.5h17A1.5 1.5 0 0 1 22 7v10a1.5 1.5 0 0 1-1.5 1.5h-17A1.5 1.5 0 0 1 2 ' +
    '17V7a1.5 1.5 0 0 1 1.5-1.5zM4.2 7.6l7.8 5.6 7.8-5.6v2.3L12 15.5 4.2 9.9z"/>',
  tropfen: '<path d="M12 2.6s6.6 7 6.6 11.7a6.6 6.6 0 0 1-13.2 0C5.4 9.6 12 2.6 12 2.6z"/>',
  mond: '<path d="M20.6 14.6A8.9 8.9 0 0 1 9.4 3.4a8.9 8.9 0 1 0 11.2 11.2z"/>',
  sonne: '<circle cx="12" cy="12" r="4.7"/><path class="l" d="M12 1.8v2.4M12 19.8v2.4M1.8 12h2.4M19.8 12h2.4M4.8 4.8l1.7 ' +
    '1.7M17.5 17.5l1.7 1.7M4.8 19.2l1.7-1.7M17.5 6.5l1.7-1.7"/>',
  abend: '<path d="M6.3 15.5a5.7 5.7 0 0 1 11.4 0z"/><path class="l" d="M2.5 18.3h19M12 4.5v2.4M4.3 8.2l1.7 1.6M19.7 ' +
    '8.2L18 9.8"/>',
  essen: '<path d="M6 2.5h1.3v6h1V2.5h1.4v6h1V2.5H12v6.8a2.7 2.7 0 0 1-2 2.6v9.6H8v-9.6a2.7 2.7 0 0 1-2-2.6zM17.7 ' +
    '2.5v19h-2v-7.3h-1.5V6.5c0-2.3 1.5-4 3.5-4z"/>',
  sofa: '<path d="M5.3 8.3A2.3 2.3 0 0 1 7.6 6h8.8a2.3 2.3 0 0 1 2.3 2.3v2.2a2.9 2.9 0 0 0-1.7 2.6v.7H7v-.7a2.9 2.9 0 0 ' +
    '0-1.7-2.6z"/><path d="M3.7 11.7a1.5 1.5 0 0 1 1.5 1.5v2.6h13.6v-2.6a1.5 1.5 0 0 1 3 0v3.6a1.5 1.5 0 0 1-1.5 ' +
    '1.5h-.6V20h-2v-1.7H6.3V20h-2v-1.7h-.6a1.5 1.5 0 0 1-1.5-1.5v-3.6a1.5 1.5 0 0 1 1.5-1.5z"/>',
  sessel: '<path d="M7 6.3a2.5 2.5 0 0 1 2.5-2.5h5A2.5 2.5 0 0 1 17 6.3v3.3a3 3 0 0 0-1.7 2.7v1.5H8.7v-1.5A3 3 0 0 0 7 ' +
    '9.6z"/><path d="M5.6 10.9a1.5 1.5 0 0 1 1.5 1.5v3.2h9.8v-3.2a1.5 1.5 0 0 1 3 0v4.3a1.5 1.5 0 0 1-1.5 ' +
    '1.5h-.3v2h-2v-2H7.9v2h-2v-2h-.3a1.5 1.5 0 0 1-1.5-1.5v-4.3a1.5 1.5 0 0 1 1.5-1.5z"/>',
  bett: '<path d="M2.7 5.5h2.1v6.3h14.4a2.1 2.1 0 0 1 2.1 2.1v5h-2.1V17H4.8v1.9H2.7zM6.3 7.3h4.4a2 2 0 0 1 2 ' +
    '2v1.2H6.3z"/>',
  topf: '<path d="M10.3 3.3h3.4V5h4.8a1 1 0 0 1 1 1v1.3h-15V6a1 1 0 0 1 1-1h4.8zM5 8.7h14v8.5a3 3 0 0 1-3 3H8a3 3 0 0 ' +
    '1-3-3zM2 10.2h1.7v3.6h-.9a.8.8 0 0 1-.8-.8zM20.3 10.2H22V13a.8.8 0 0 1-.8.8h-.9z"/>',
  bad: '<path d="M4.7 11V6.1a3 3 0 0 1 5.6-1.5l.5.8-1.6 1-.5-.8a1.1 1.1 0 0 0-2.1.5V11zM2.5 12.2h19v1.5a5.2 5.2 0 0 ' +
    '1-3.5 4.9l.7 1.7h-2.1l-.6-1.4H8l-.6 1.4H5.3l.7-1.7a5.2 5.2 0 0 1-3.5-4.9z"/>',
  wc: '<path d="M5.7 2.7H11v8.5h8.5a6.9 6.9 0 0 1-4.1 6.2l.6 3.9H8.2l.6-4.2a6.9 6.9 0 0 1-3.1-5.8z"/>',
  tuer: '<path fill-rule="evenodd" d="M6.5 2.7h10A1.3 1.3 0 0 1 17.8 4v15.3h2.7v2h-17v-2h1.7V4a1.3 1.3 0 0 1 1.3-1.3zm8 ' +
    '8.2a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4z"/>',
  treppe: '<path d="M3 20.5v-4.8h4.7v-3.9h4.5V7.9h4.5V4H21v16.5z"/>',
  buero: '<path fill-rule="evenodd" d="M4 4h16a1.3 1.3 0 0 1 1.3 1.3v9A1.3 1.3 0 0 1 20 15.6h-6.3v2h2.1a1 1 0 0 1 1 ' +
    '1v1H7.2v-1a1 1 0 0 1 1-1h2.1v-2H4a1.3 1.3 0 0 1-1.3-1.3v-9A1.3 1.3 0 0 1 4 4zm.8 2.1v7.4h14.4V6.1z"/>',
  werkstatt: '<path d="M12 2.7l9.7 6v12.6h-3.2v-9.6h-13v9.6H2.3V8.7zM7.5 13.5h9v2h-9zM7.5 17h9v2h-9z"/>',
  blume: '<circle cx="12" cy="4.9" r="2.7"/><circle cx="8.6" cy="7.4" r="2.7"/><circle cx="15.4" cy="7.4" ' +
    'r="2.7"/><circle cx="9.9" cy="11.4" r="2.7"/><circle cx="14.1" cy="11.4" r="2.7"/><path d="M11 12h2v9.5h-2z"/><path ' +
    'd="M13 19.6c.3-3 2.3-4.5 5.6-4.5-.2 3.1-2.2 4.8-5.6 4.5zM11 21c-.3-2.4-2-3.7-4.9-3.7.3 2.6 2 3.9 4.9 3.7z"/>',
  uhr: '<circle class="l" cx="12" cy="12" r="8.8"/><path class="l" d="M12 6.8V12l3.6 2.3"/>',
  aus: '<path class="l" d="M12 3v8.5M6.7 6.2a8 8 0 1 0 10.6 0"/>',
  haken: '<path class="l thick" d="M5.2 12.8l4.6 4.5 9-9.9"/>',
  batterie: '<path fill-rule="evenodd" d="M4 6.5h13.5A1.5 1.5 0 0 1 19 8v1.7h1.3a1 1 0 0 1 1 1v2.6a1 1 0 0 1-1 ' +
    '1H19V16a1.5 1.5 0 0 1-1.5 1.5H4A1.5 1.5 0 0 1 2.5 16V8A1.5 1.5 0 0 1 4 6.5zm.6 2.1v6.8h12.3V8.6zM5.7 ' +
    '9.7h2.4v4.6H5.7z"/>',
  ausruf: '<path class="l thick" d="M12 4.5v9"/><circle cx="12" cy="18.7" r="1.8"/>',
  fenster: '<path fill-rule="evenodd" d="M4.5 3h15v18h-15zm2 2v6.5H11V5zm6.5 0v6.5h4.5V5zm-6.5 8.5V19H11v-5.5zm6.5 ' +
    '0V19h4.5v-5.5z"/>',
  hand: '<path d="M8 12.5V5.2a1.3 1.3 0 0 1 2.6 0V3.7a1.3 1.3 0 0 1 2.6 0v1.5a1.3 1.3 0 0 1 2.6 0v2a1.3 1.3 0 0 1 2.6 ' +
    '0v7.3a7 7 0 0 1-7 7c-2.6 0-4.3-1-5.7-3.2l-3-4.9a1.4 1.4 0 0 1 2.3-1.6z"/>',
  blitz: '<path d="M13.5 2.5L5.3 13.4h5.2L9.3 21.5l9-11.7h-5.5z"/>',
  kalender: '<path fill-rule="evenodd" d="M7 2.5h2v2h6v-2h2v2h1.7a1.5 1.5 0 0 1 1.5 1.5v13.5a1.5 1.5 0 0 1-1.5 ' +
    '1.5H5.3a1.5 1.5 0 0 1-1.5-1.5V6a1.5 1.5 0 0 1 1.5-1.5H7zM5.9 9.5v9.4h12.2V9.5z"/>',
  thermo: '<path fill-rule="evenodd" d="M12 2.5a3 3 0 0 1 3 3v7.3a5 5 0 1 1-6 0V5.5a3 3 0 0 1 3-3zm-1 3v8.3a3 3 0 1 0 2 ' +
    '0V5.5a1 1 0 0 0-2 0z"/>',
  links: '<path class="l thick" d="M14.5 5.5L8 12l6.5 6.5"/>',
  rechts: '<path class="l thick" d="M9.5 5.5L16 12l-6.5 6.5"/>',
  hoch: '<path class="l thick" d="M5.5 14.5L12 8l6.5 6.5"/>',
  runter: '<path class="l thick" d="M5.5 9.5L12 16l6.5-6.5"/>',
};
function sign(name) { return `<svg class="sign" viewBox="0 0 24 24" aria-hidden="true">${SIGNS[name] || ""}</svg>`; }

// the signs a room can have (Service.ROOM_ICONS): chosen in its form – else guessed from its name
const ROOM_SIGNS = [["sofa", "Sofa"], ["sessel", "Sessel"], ["bett", "Bett"], ["topf", "Kochtopf"], ["essen", "Besteck"],
  ["bad", "Badewanne"], ["wc", "WC"], ["tuer", "Tür"], ["treppe", "Treppe"], ["buero", "Bildschirm"], ["wasch", "Waschmaschine"],
  ["werkstatt", "Garage"], ["blume", "Blume"]];
const SIGN_WORDS = [["wasch", /wasch/], ["wc", /\bwc\b|toilett|\bklo\b/], ["bad", /bad|dusch/], ["topf", /küch|koch/],
  ["essen", /\bess/], ["buero", /büro|arbeit|studier/], ["bett", /schlaf|kinder|gäste|\bbett/],
  ["tuer", /flur|diele|eingang|garderob|windfang/], ["treppe", /trepp|keller|dachboden|speicher/],
  ["werkstatt", /werkst|garage|schupp|hobby|abstell/], ["blume", /garten|terrass|balkon/], ["sofa", /wohn|stube/]];
function guessSign(name) {
  const hit = SIGN_WORDS.find(([, words]) => words.test(String(name).toLowerCase()));
  return hit ? hit[0] : "sessel";
}

const BULB = "M32 4.5a14.5 14.5 0 0 0-8.9 26c1.3 1 2.1 2.5 2.1 4.1v.9h13.6v-.9c0-1.6.8-3.1 2.1-4.1a14.5 14.5 0 0 0-8.9-26z";
const BULBS = `<svg class="pn-bulbs" viewBox="0 0 64 48" aria-hidden="true"><mask id="pn-gap"><rect width="64" height="48"
  fill="#fff"/><path d="${BULB}" fill="#000" stroke="#000" stroke-width="4.5"/><rect x="22.9" y="35" width="18.2" height="12"
  fill="#000"/></mask><g mask="url(#pn-gap)"><path transform="translate(-6.5 8.4) scale(.76)" d="${BULB}"/><rect x="13" y="37.3"
  width="9.6" height="5.8" rx="1.8"/><path transform="translate(21.9 8.4) scale(.76)" d="${BULB}"/><rect x="41.4" y="37.3"
  width="9.6" height="5.8" rx="1.8"/></g><path d="${BULB}"/>
  <path d="M25.2 38h13.6v2.3a3 3 0 0 1-3 3h-7.6a3 3 0 0 1-3-3z"/></svg>`;

// ------------------------------------------------------------------ what it remembers
const START_COLORS = [["tuerkis", "Türkis"], ["blau", "Blau"], ["abendrot", "Abendrot"], ["grau", "Grau"]];   // as in service.py
const SCENES = [["hell", "sonne", "Hell", 100], ["abend", "abend", "Abend", 35], ["essen", "essen", "Essen", 65],
  ["schlafen", "mond", "Schlafen", 0]];   // the buttons for all lamps: id, sign, word, how bright (Service.LIGHT_SCENES)
const RING_LOW = 8, RING_HIGH = 30;       // °C at the two ends of the heating's ring – „−“ goes on down to 5
const NEWS_MS = 5200;                     // then a calm message gives way to the next one
const STILL_MS = 10 * 60 * 1000;          // so long without a touch, and nothing moves any more: a tablet on the wall rests
const CURVE_MS = 5 * 60 * 1000;           // the curve gets a new point every five minutes
const GONE_MS = 60 * 1000;                // so long without an answer: „keine Antwort“ – until then: a moment, please
const still = window.matchMedia("(prefers-reduced-motion: reduce)");

const panel = {
  room: localStorage.getItem("heizung.startRoom") || "",     // the room whose heating the ring turns (keyOf)
  curve: localStorage.getItem("heizung.startCurve") || "",   // what the curve shows: "warm" | "power" – "": what there is
  camera: 0,           // which one, if there are several
  allLamps: false,     // on a phone: every lamp on its own, not only the first three
  scene: "",           // the button tapped last: lit as long as the lamps are still like that
  turn: 0,             // which one of the calm messages
  shape: "",           // what it was built for – another room, another width: it is built anew
  fresh: true,         // just opened: the cards come in one after the other
  dragging: false,     // a finger turns a ring or moves a slider
  touched: Date.now(),
};
const lampGuess = new Map();   // lamp id -> {on, level}: tapped, not confirmed yet – the panel shows it at once
let curveData = null;          // what the curve shows: {want, at, points: [[seconds since 1970, value]], slot, today}
let curveBusy = "";            // … and what is being asked for

function startColor() { return document.documentElement.dataset.start || ""; }   // "": it is switched off

function useStart(start) {   // on or off, and its colour – the Pi writes it into <html data-start> too
  document.documentElement.dataset.start = start && start.on ? start.color : "";
}

// ------------------------------------------------------------------ what there is to show
function panelPlugs(g) {   // a Matter plug that is there over WLAN too: once – and none that only feeds a heater
  return roomPlugs(g).filter(p => !p.twin && p.appliance !== "heizung");
}

function panelRooms() {   // every room with something in it, and every heater without a room
  return groups().filter(g => g.heaters.length || g.idle.length || panelPlugs(g).length || roomLights(g).length ||
    roomDetectors(g).length || (g.room && g.room.sensors.length));
}

function lampNow(l) {   // a lamp as the panel shows it: as it was tapped a moment ago, else as it reports
  const guess = lampGuess.get(l.id), on = guess ? guess.on : l.state === "ON" && !l.lost;
  return { on, level: (guess && guess.level) || l.brightness || 100 };
}

function heatNow(g) {   // the heating of a room: what it does, and what it should do
  const online = g.heaters.filter(h => h.online), key = keyOf(g), mode = groupMode(g), now = serverNow();
  const off = ["off", "standby", "holiday"].includes(mode);
  return { online, mode, off, felt: roomTemp(g), target: pending[key] ? pending[key].temp : currentTarget(g),
    silent: !online.length, gone: !online.length && g.heaters.some(h => now - (localTime(h.offline_since) || now) >= GONE_MS),
    unplugged: g.heaters.some(h => h.plug && h.plug.state === "OFF"), window: online.some(h => h.window_open),
    boost: online.some(h => h.mode === "boost"), heating: !off && online.some(h => h.heating),
    writable: online.some(h => h.writable), sending: busy.has(key) };
}

function panelParts() {
  const s = state || { rooms: [], heaters: [] }, rooms = state ? panelRooms() : [], heat = rooms.filter(g => g.heaters.length);
  const order = s.rooms.map(r => r.id), rank = l => l.room ? order.indexOf(l.room) : order.length;
  const lamps = (s.lights || []).slice()   // in the order of the rooms, the ones without connection last
    .sort((a, b) => a.lost - b.lost || rank(a) - rank(b) || a.name.localeCompare(b.name));
  const chosen = heat.find(g => keyOf(g) === panel.room) || heat.find(g => g.heaters.some(h => h.online)) || heat[0] || null;
  const cameras = s.remote && s.remote.afar ? [] : s.cameras || [];   // from afar never a picture
  const meters = (s.plugs || []).filter(p => p.meter && !p.twin);
  const kept = s.history && (s.history.recording || s.history.first_day);
  const warm = kept ? chosen || rooms.find(g => g.room && g.room.sensors.length) || null : null;   // whose warmth the curve shows
  const kind = warm && (panel.curve !== "power" || !meters.length) ? "warm" : meters.length ? "power" : "";
  const camera = cameras[panel.camera % (cameras.length || 1)] || null;
  return { rooms, heat, lamps, chosen, cameras, camera, meters, warm, kind };
}

function plugWords(p) {   // „läuft seit 12:18 Uhr“, „ist an, jetzt 45 W“
  if (!p.found || p.error) return "antwortet gerade nicht";
  if (p.run) return `läuft seit ${clockText(p.run.since)} Uhr`;
  if (p.state === "OFF") return "ist ausgeschaltet";
  if (["waschmaschine", "trockner"].includes(p.appliance)) return "läuft gerade nicht";
  return p.power != null ? `ist an, jetzt ${wattText(p.power)}` : "ist an";
}

function plugTitle(p) { return p.appliance !== "sonstiges" ? applianceText(p.appliance) : p.name; }

function deviceCount() {   // [how many devices answer, how many there are – nobody waits for one that is „inaktiv“]
  const s = state, all = [...s.heaters.filter(h => !h.inactive).map(h => h.online), ...(s.lights || []).map(l => !l.lost),
    ...(s.plugs || []).filter(p => !p.twin).map(p => p.found && !p.error), ...(s.sensors || []).map(x => !x.error),
    ...(s.detectors || []).map(x => !x.silent), ...(s.contacts || []).map(x => !x.silent), ...(s.buttons || []).map(() => true),
    ...(s.cameras || []).map(c => !c.problem)];
  return [all.filter(Boolean).length, all.length];
}

// ------------------------------------------------------------------ messages: what someone should see to, else what is well
function joined(names) {   // „Bad, Diele und Keller“
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} und ${names[names.length - 1]}`;
}

function panelNews() {   // each stays until someone has seen to it, the urgent ones first: [{tone, sign, head, text, button}]
  if (banner) return [banner.info   // nothing else is certain now
    ? { tone: "note", sign: "uhr", head: "Einen Moment", text: "HoLiTherm wird aktualisiert. Die Heizungen heizen weiter." }
    : { tone: "bad", sign: "ausruf", head: "Keine Verbindung", text: "HoLiTherm antwortet nicht. Gleich noch einmal …" }];
  const out = [], until = helpUntil(state.remote), off = key => busy.has(key) ? "disabled" : "";
  if (until) out.push({ tone: "note", sign: "hand", head: state.remote.on ? "Fernhilfe ist an" : "Fernhilfe ist erlaubt",
    text: `bis ${clockOf(until)} Uhr`,
    button: `<button data-action="help-end" ${helpPending ? "disabled" : ""}>Beenden</button>` });
  const silent = state.heaters.filter(h => h.silent);
  if (silent.length) {
    const dead = silent.every(h => h.plug && h.plug.state === "OFF"), all = groups();
    const names = new Set(silent.map(h => {   // the room says enough – unless another heater in it still answers
      const g = all.find(x => x.heaters.includes(h));
      return g.kind === "room" && !g.heaters.some(x => x.online) ? g.name : h.name;
    }));
    const what = dead ? "Kein Strom für" : silent.every(h => h.kind === "zigbee") ? "Thermostat" : "Heizung";
    out.push({ tone: "bad", sign: "ausruf", head: dead ? "Steckdose aus" : "Keine Antwort", text: `${what} ${joined([...names])}`,
      button: `<button data-action="pn-silent" ${off("silent")}>OK</button>` });
  }
  for (const n of state.notices || []) {
    const button = `<button data-action="notice-ok" data-notice="${esc(n.id)}" ${off("notice:" + n.id)}>${
      esc(n.ok || "OK")}</button>`;
    const post = n.contact && n.id.startsWith("post-");
    const [list, id, word] = n.button ? [state.buttons, n.button, "Schalter"]
      : n.sensor ? [state.sensors, n.sensor, "Raumfühler"] : n.contact ? [state.contacts, n.contact, "Sensor"]
      : [state.detectors, n.detector, "Bewegungsmelder"];
    const weak = !post && id && (list || []).find(x => x.id === id);
    const plug = n.plug && (state.plugs || []).find(p => p.id === n.plug);
    if (weak) out.push({ tone: "note", sign: "batterie", head: "Batterie fast leer", button,
      text: `${word} „${weak.name}“${weak.battery == null ? "" : `: ${Math.round(weak.battery)}\u00a0%`}` });
    else if (n.plug || post) {   // „Die Waschmaschine ist fertig – seit 10:42.“, „Post ist da – seit 10:42.“
      const [head, more] = n.text.replace(/\.$/, "").split(" – ");
      const icon = post ? "brief" : plug && plug.appliance === "trockner" ? "trockner" : "wasch";
      out.push({ tone: "ok", sign: icon, head, text: more || "", button });
    } else if (n.brief) {   // „Wird nicht wärmer“, „Kühler als eingestellt“ (heizapp/kalt.py)
      out.push({ tone: n.id === "kalt" ? "bad" : "note", sign: "ausruf", head: n.brief[0], text: n.brief[1], button });
    } else out.push({ tone: "note", sign: "ausruf", head: "Bitte nachsehen", text: n.text, button });
  }
  return out;
}

function panelCalm(P) {   // what is well – and small things that need no „OK“. They take turns: [{tone, sign, head, text}]
  const out = [], [there, all] = deviceCount(), names = list => joined(list.map(g => g.name));
  const say = (icon, head, text) => out.push({ tone: "note", sign: icon, head, text });
  const good = text => out.push({ tone: "ok", sign: "haken", head: there < all ? "Sonst alles gut" : "Alles gut", text });
  const low = state.heaters.filter(h => h.battery_low && !h.inactive), open = P.heat.filter(g => heatNow(g).window);
  if (low.length) say("batterie", "Batterie bald wechseln", low.some(h => /thermostat/i.test(h.name)) ? names(low)
    : `Thermostat ${names(low)}`);
  if (open.length) say("fenster", "Fenster offen", `${names(open)}: Die Heizung macht Pause`);
  if (all) good(there < all ? `${there} von ${all} Geräten antworten` : all > 1 ? `Alle ${all} Geräte antworten`
    : "Das Gerät antwortet");
  const rooms = P.heat.filter(g => { const x = heatNow(g); return !x.off && !x.window && x.felt != null && x.target != null; });
  const cold = rooms.filter(g => heatNow(g).target > roomTemp(g) + .5);
  const warming = cold.filter(g => heatNow(g).heating && !g.heaters.some(h => h.cold === "offen"));   // there it does not
  if (warming.length) good(`${names(warming.slice(0, 2))}: wird gerade wärmer`);
  else if (rooms.length && !cold.length) good(rooms.length > 1 && rooms.length === P.heat.length ? "Überall warm genug"
    : `${rooms.length > 3 ? `${rooms.length} Räume` : names(rooms)}: warm genug`);
  const run = (state.plugs || []).find(p => p.run && !p.twin && p.found && !p.error);
  const lit = P.lamps.filter(l => lampNow(l).on).length;
  if (run) good(`${plugTitle(run)} ${plugWords(run)}`);
  if (P.lamps.length) good(!lit ? "Alle Lampen sind aus" : lit === 1 ? "Eine Lampe ist an" : `${lit} Lampen sind an`);
  const boxes = state.contacts || [];
  if (boxes.length && boxes.every(x => !x.silent && x.open != null)) good("Keine neue Post");
  if (state.power_today && state.power_today.wh != null) good(`Strom heute: ${kwhText(state.power_today.wh / 1000)}`);
  if (!all) say("hand", "Willkommen", "Räume und Geräte kommen unter „Einrichtung“ dazu, auch aus einer Sicherung.");
  return out;
}

function showNews(el, P) {
  const box = el.querySelector(".pn-news"), news = panelNews(), calm = news.length ? [] : panelCalm(P);
  const item = news[0] || calm[panel.turn % calm.length], more = news.length > 1 ? ` (1\u00a0von\u00a0${news.length})` : "";
  const key = [item.tone, item.sign, item.head, item.button].join("|");   // only another line below it: the box stays
  if (box._key !== key) {
    box._key = key;
    box.setAttribute("aria-live", news.length ? "polite" : "off");   // what only takes turns is not read aloud
    box.className = `pn-news ${item.tone}`;
    box.innerHTML = `${sign(item.sign)}<div><b>${esc(item.head)}</b><small></small></div>${item.button || ""}`;
    void box.offsetWidth;   // the light runs over it anew
    box.classList.add("shine");
  }
  put(box.querySelector("small"), item.text + more);
}

// ------------------------------------------------------------------ building it
function put(el, text) { if (el && el.textContent !== text) el.textContent = text; }

function ringPoint(cx, cy, r, angle) {
  const a = angle * Math.PI / 180;
  return `${(cx + r * Math.sin(a)).toFixed(2)} ${(cy - r * Math.cos(a)).toFixed(2)}`;
}
function ringPath(cx, cy, r) { return `M${ringPoint(cx, cy, r, -135)}A${r} ${r} 0 1 1 ${ringPoint(cx, cy, r, 135)}`; }

function panelSize(el) {   // three columns beside each other, two, or one – and how many lamps have room on their own
  const w = el.clientWidth, h = el.clientHeight, cols = w >= 1000 ? 3 : w >= 640 ? 2 : 1;
  return { cols, rows: cols < 3 ? 3 : h < 742 ? 1 : 2 + Math.floor((h - 742) / 118) };
}

function stateHTML() {   // the clock, the house, the message
  return `<section class="pn-k pn-state">
    <div class="pn-top"><span class="pn-sun"></span>
      <div><b class="pn-clock"></b><small class="pn-date"></small></div>
      <div class="pn-house"><b></b><small>im Haus<span class="wet">${sign("tropfen")}<span></span></span></small></div></div>
    <div class="pn-news"></div>
    <p class="pn-remote" hidden>Fernwartung ist eingeschaltet</p></section>`;
}

function dialHTML([w, h], [x, y, r, thick], label, [low, high], felt = "") {   // a ring to turn, with its knob
  const ring = ringPath(x, y, r), turn = `style="transform-origin:${x}px ${y}px"`;
  const range = `aria-valuemin="${low}" aria-valuemax="${high}"`, top = `cx="${x}" cy="${y - r}"`;
  return `<svg viewBox="0 0 ${w} ${h}" role="slider" tabindex="0" aria-label="${label}" ${range}>
    <path class="track" stroke-width="${thick}" d="${ring}"/>
    <path class="arc" pathLength="100" stroke-dasharray="0 200" stroke-width="${thick}" d="${ring}"/>
    <path class="grab" d="${ring}"/>${felt && `<g class="felt" ${turn}>${felt}</g>`}
    <g class="knob" ${turn}><circle ${top} r="9"/><circle class="hold" ${top} r="28"/></g></svg>`;
}

function lampsHTML(P, size) {   // the ring for all lamps, each one on its own, the four buttons
  if (!P.lamps.length) return "";
  const several = P.lamps.length > 1, pages = size.cols === 3 && several && P.lamps.length > size.rows;
  const shown = size.cols < 3 && !panel.allLamps && P.lamps.length > 4 ? 3 : P.lamps.length, hidden = P.lamps.length - shown;
  const page = (by, icon, name) => `<button class="pn-page" data-action="pn-page" data-step="${by}" aria-label="${name}">
    ${sign(icon)}</button>`;
  const slide = l => `<div class="pn-slide" role="slider" tabindex="0" aria-label="${esc(l.name)}, Helligkeit" aria-valuemin="1"
    aria-valuemax="100"><i></i></div>`;
  const row = l => `<div class="pn-k pn-row${l.dim ? " dims" : ""}" data-lamp="${esc(l.id)}">
    <button class="pn-round" data-action="pn-lamp" aria-label="${esc(l.name)} an oder aus">${sign("birne")}</button>
    <div><b>${esc(l.name)}</b><small></small></div>${l.dim ? slide(l) : ""}</div>`;
  const scene = ([id, icon, name]) => `<button class="pn-k" data-action="pn-scene" data-scene="${id}">
    <span>${sign(icon)}</span>${name}</button>`;
  return `<section class="pn-k pn-all">
      <div class="pn-dial">${dialHTML([240, 190], [120, 106, 92, 6], "Alle Lampen, Helligkeit", [0, 100])}
        <button class="pn-lit" data-action="pn-all" aria-label="Alle Lampen an oder aus">${BULBS}</button></div>
      <b>${several ? "Alle Lampen" : esc(P.lamps[0].name)}</b><small></small>
      ${pages ? page(-1, "hoch", "Lampen davor") + page(1, "runter", "Weitere Lampen") : ""}</section>
    ${several ? `<div class="pn-rows${pages ? " pages" : ""}">${P.lamps.slice(0, shown).map(row).join("")}
      ${hidden ? `<button class="pn-k pn-more" data-action="pn-more">${hidden} weitere Lampen</button>` : ""}</div>` : ""}
    <div class="pn-scenes">${SCENES.map(scene).join("")}</div>`;
}

function heatHTML(P) {   // the ring of a room's heating, „−“ and „+“, the three buttons – or that it does not answer
  if (!P.heat.length) return "";
  const step = (by, icon, name) => `<button data-action="pn-next" data-step="${by}" aria-label="${name}">${sign(icon)}</button>`;
  const temp = (by, look, name) => `<button data-action="pn-temp" data-delta="${by}" aria-label="${name}">${look}</button>`;
  const mode = (id, icon, name) => `<button data-action="pn-mode" data-mode="${id}">${sign(icon)}<span>${name}</span></button>`;
  const felt = '<path d="M150 35v12"/>';   // the mark for how warm it is
  const dial = dialHTML([300, 262], [150, 138, 120, 21], "Eingestellte Temperatur", [RING_LOW, RING_HIGH], felt);
  return `<section class="pn-k pn-heat">
    <div class="pn-title">${step(-1, "links", "Raum davor")}<div><b></b><small></small></div>
      ${step(1, "rechts", "Nächster Raum")}</div>
    <div class="pn-dial">${dial}<div class="pn-mid"><div class="pn-doing"></div>
      <div class="pn-deg"><span></span><span><i>°C</i><i></i></span></div>
      <div class="pn-target">${sign("thermo")}<span></span></div></div></div>
    <div class="pn-steps">${temp(-.5, "−", "Kälter")}${temp(.5, "+", "Wärmer")}</div>
    <div class="pn-gone">${sign("ausruf")}<b></b><p></p></div>
    <div class="pn-modes">${mode("off", "aus", "Aus")}${mode("normal", "uhr", "Nach Plan")}
      ${mode("boost", "flamme", "Volle Kraft")}</div></section>`;
}

function curveHTML(P) {   // „Wärme Diele“ or „Strom“, and the button to the other one if there are both
  if (!P.kind) return "";
  const other = P.kind === "warm" ? P.meters.length && "power" : P.warm && "warm", power = other === "power";
  const button = `<button data-action="pn-curve" data-kind="${other}" aria-label="${power ? "Strom" : "Wärme"} zeigen">
    ${sign(power ? "blitz" : "thermo")}</button>`;
  return `<section class="pn-k pn-curve"><h2><b></b><span></span>${other ? button : ""}</h2>
    <div class="pn-facts"></div><div class="pn-plot"></div></section>`;
}

function roomSign(g) {   // the one chosen in the room's form, else guessed from its name
  if (g.kind !== "room") return "flamme";
  return ROOM_SIGNS.some(([id]) => id === g.room.icon) ? g.room.icon : guessSign(g.name);
}

function roomsHTML(P) {   // a card per room: a tap on its name brings its heating into the ring, below it its buttons
  if (!P.rooms.length) return "";
  const key = (kind, icon, name, id) => `<button class="${kind}" data-action="pn-${kind}" ${id ? `data-plug="${esc(id)}"` : ""}
    aria-label="${esc(name)}">${sign(icon)}</button>`;
  const icon = { waschmaschine: "wasch", trockner: "trockner" };
  const keys = g => [roomLights(g).length ? key("light", "birne", `Licht ${g.name}`) : "",
    g.heaters.length ? key("flame", "flamme", `Volle Kraft ${g.name}`) : "",
    ...panelPlugs(g).map(p => key("plug", icon[p.appliance] || "stecker", p.name, p.id))].join("");
  return `<div class="pn-rooms">${P.rooms.map(g => `<section class="pn-k pn-room" data-room="${esc(keyOf(g))}">
    <button class="pn-name" data-action="pn-room">${sign(roomSign(g))}<span><b>${esc(g.name)}</b><small></small></span></button>
    ${keys(g) && `<div class="pn-keys">${keys(g)}</div>`}</section>`).join("")}</div>`;
}

function peekHTML(P) {   // a camera – „Vorschaubild“ on: its live picture (followCards in app.js), else a tap brings it
  const c = P.camera, id = c && `data-camera="${esc(c.id)}"`;
  if (!c) return "";
  const next = `<button class="pn-nextcam" data-action="pn-nextcam" aria-label="Nächste Kamera">${sign("rechts")}</button>`;
  return `<section class="pn-k pn-cam cam-card" ${id}>
    <button class="pn-picture" data-action="cam-open" ${id} aria-label="Livebild von ${esc(c.name)} groß ansehen">
      <span class="cam-screen"><span class="pn-nopic">${sign("kamera")}<span></span></span><span class="cam-say"></span></span>
      <span class="pn-plate"><i></i>${esc(c.name)}</span></button>${P.cameras.length > 1 ? next : ""}</section>`;
}

function panelHTML(P, size) {
  const tab = b => `<button data-view="${b.dataset.view}">${b.querySelector("svg").outerHTML}
    <span>${esc(b.querySelector("span").firstChild.nodeValue.trim())}</span></button>`;   // the same four as on the other pages
  const lamps = lampsHTML(P, size), heat = heatHTML(P), curve = curveHTML(P), camera = peekHTML(P);
  const place = !lamps ? 0 : !camera || !heat ? 2 : 1;   // the curve goes into the column that would stay short
  const cols = [[stateHTML(), lamps], [heat], [roomsHTML(P), camera]];
  cols[place].push(curve);
  const without = [[heat, "no-heat"], [lamps, "no-lamps"], [curve, "no-curve"]].filter(x => !x[0]).map(x => x[1]);
  return `<div class="pn-ground"><i></i><i></i><i></i></div><div class="pn-scroll">
    <nav class="pn-tabs" aria-label="Bereiche">${[...document.querySelectorAll("#views button")].map(tab).join("")}</nav>
    <div class="${["pn-cols", ...without].join(" ")}">${cols.map(parts => parts.join("")).filter(Boolean)
      .map(html => `<div class="pn-col">${html}</div>`).join("")}</div></div>`;
}

function renderPanel() {
  const el = document.getElementById("start");
  if (panel.dragging || (!state && !banner)) return;   // never under a finger – and at first there is only the colour
  dressPanel();
  const P = panelParts(), size = panelSize(el), shape = JSON.stringify([size, !state, P.kind, !!P.warm, !!P.meters.length,
    panel.allLamps, P.camera && [P.camera.id, P.camera.name, P.cameras.length], P.lamps.map(l => [l.id, l.name, l.dim]),
    P.rooms.map(g => [keyOf(g), g.name, roomSign(g), !!g.heaters.length, !!roomLights(g).length,
      panelPlugs(g).map(p => [p.id, p.name, p.appliance])])]);
  let at = null;   // built anew: then it is scrolled as far as before
  if (panel.shape !== shape) {
    at = [".pn-scroll", ".pn-rows"].map(s => (el.querySelector(s) || { scrollTop: 0 }).scrollTop);
    panel.shape = shape;
    el.classList.toggle("enter", panel.fresh);
    el.innerHTML = panelHTML(P, size);
    [...el.querySelectorAll(".pn-k")].forEach((card, i) => card.style.setProperty("--i", i));
    wirePanel(el);
    const card = el.querySelector(".cam-card");
    if (card && camSight) camSight.observe(card);
  }
  updatePanel(el, P);
  fitLamps(el, size.rows, at && at[1]);
  panel.fresh = false;
  const scroll = el.querySelector(".pn-scroll");
  if (at) scroll.scrollTop = at[0];
  // it all fits, there is nothing to scroll: a finger may take a ring anywhere
  el.classList.toggle("fits", scroll.scrollHeight <= scroll.clientHeight + 2);
  followCards();
}

function dressPanel() {   // its colour
  const el = document.getElementById("start"), color = startColor() || START_COLORS[0][0];
  if (el.classList.contains(color)) return;
  el.classList.remove(...START_COLORS.map(([id]) => id));
  el.classList.add(color);
  barColor();
}

function openPanel() {   // from showView()
  Object.assign(panel, { shape: "", fresh: true, dragging: false, turn: 0, touched: Date.now() });
  document.getElementById("start").classList.remove("still");
  camSeen.clear();   // its card says anew whether it is on the screen
  dressPanel();
  barColor();
}

function closePanel() {   // another page: nothing of it runs on
  document.getElementById("start").innerHTML = panel.shape = "";
  panel.dragging = false;
  barColor();
}

function barColor() {   // the browser's own bar has the colour of the page below it
  const el = view === "start" ? document.getElementById("start") : document.documentElement;
  const color = getComputedStyle(el).getPropertyValue(view === "start" ? "--g1" : "--bar").trim();
  if (color) document.querySelector('meta[name="theme-color"]').content = color;
}

// ------------------------------------------------------------------ bringing it up to date
function turnTo(share) { return `rotate(${(-135 + 270 * Math.max(0, Math.min(1, share))).toFixed(2)}deg)`; }

function draw(card, later, wait, how) {   // later: just opened – its ring turns up after the card has come in
  card._draw = how;
  if (later) setTimeout(() => card._draw(), wait); else how();
}

function press(button, on) {
  button.classList.toggle("on", !!on);
  button.setAttribute("aria-pressed", String(!!on));
}

function degComma(t) { return t == null ? "–" : `${t.toFixed(1).replace(".", ",")} °C`; }

function sunHeight(now) {   // degrees above the horizon in the middle of Germany, reckoned without internet: day or night
  const rad = Math.PI / 180, day = Math.floor((now - new Date(now.getFullYear(), 0, 0)) / 864e5), north = 51 * rad;
  const tilt = 23.45 * rad * Math.sin(2 * Math.PI * (day - 81) / 365), noon = now.getTimezoneOffset() === -120 ? 13.33 : 12.33;
  const turn = (now.getHours() + now.getMinutes() / 60 - noon) * 15 * rad;
  return Math.asin(Math.sin(north) * Math.sin(tilt) + Math.cos(north) * Math.cos(tilt) * Math.cos(turn)) / rad;
}

function planPart(g, target) {
  // „Automatik“: the plan's part of the moment, and who says what the heating holds – by: "plan", "early" (it starts ahead, to be
  // warm in time) or "hand" (a temperature set by hand, until this part of the plan ends)
  const plan = planOfGroup(g), at = weekMinute(serverNow()), p = plan && planNow(plan, at);
  if (!p) return null;
  const frost = (g.heaters.find(h => h.online && h.antifrost != null) || {}).antifrost ?? 5, now = p.temp ?? frost;
  const next = p.next ?? frost, near = t => target == null || Math.abs(target - t) < .25;
  const by = near(now) ? "plan" : !p.constant && next > now && near(next) && p.until - at <= 180 ? "early" : "hand";
  return Object.assign({ at, now, by }, p);
}

function planWords(g, x) {   // below the room's name: until when it stays like this
  if (x.window) return "Fenster offen, die Heizung macht Pause";
  if (x.mode === "off" || x.mode === "standby") return "schützt nur vor Frost";
  if (x.mode === "holiday") return "heizt nur wenig";
  if (x.mode === "mixed") return "verschieden eingestellt";
  if (x.mode === "manual") return planOfGroup(g) ? "fest eingestellt, Plan macht Pause" : "fest eingestellt";
  if (x.mode !== "auto") return "";
  const p = planPart(g, x.target);
  if (!p) return "nach Plan";
  if (p.by === "hand") return p.constant ? "von Hand eingestellt" : `bis ${whenText(p.at, p.windowEnd)}, dann nach Plan`;
  if (p.constant) return `nach Plan immer ${tempWord(p.temp)}`;
  return p.by === "early" ? `heizt vor: ab ${whenText(p.at, p.until)} ${tempWord(p.next)}`
    : `bis ${whenText(p.at, p.until)}, dann ${tempWord(p.next)}`;
}

function roomLine(g, x) {   // the line on a room's card: what is wrong with it, else how warm it is, else its light
  const weak = new Set((state.notices || []).map(n => n.button || n.detector || n.sensor).filter(Boolean));
  const tired = g.heaters.some(h => h.battery_low) || (g.kind === "room" && [state.buttons, state.detectors, state.sensors]
    .some(list => (list || []).some(d => weak.has(d.id) && d.room === g.id)));
  if (x && x.gone) return '<span class="pn-chip">keine Antwort</span>';
  if (x && x.window) return '<span class="pn-chip soon">Fenster offen</span>';
  const felt = roomTemp(g);
  if (tired) return felt == null ? '<span class="pn-chip soon">Batterie</span>'
    : `${degComma(felt)} <span class="pn-chip soon" role="img" aria-label="Batterie fast leer">${sign("batterie")}</span>`;
  if (x && x.silent) return "einen Moment …";
  const wet = homeSensors(g).map(s => s.humidity).filter(v => v != null), lamps = roomLights(g);
  if (felt != null) return degComma(felt) + (wet.length ? ` · ${Math.round(avg(wet))} %` : "");
  if (!lamps.length) return idleText(g);
  return lamps.every(l => l.lost) ? "kein Strom?" : lamps.some(l => lampNow(l).on) ? "Licht an" : "Licht aus";
}

function showDate(line, now) {   // „Freitag, 25. Dezember“ – or shorter, as long as it stays on one line
  const key = [now.toDateString(), line.clientWidth, document.fonts && document.fonts.status].join();
  if (line._key === key) return;
  line._key = key;
  for (const [weekday, month] of [["long", "long"], ["short", "long"], ["short", "short"]]) {
    put(line, now.toLocaleDateString("de-DE", { weekday, day: "numeric", month }));
    if (line.scrollWidth <= line.clientWidth) break;
  }
}

function updatePanel(el, P) {
  const one = s => el.querySelector(s), later = panel.fresh && !still.matches, now = serverNow(), height = sunHeight(now);
  put(one(".pn-clock"), now.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }));
  one(".pn-sun").classList.toggle("moon", height < -1);
  el.style.setProperty("--night", (.52 * Math.max(0, Math.min(1, (1 - height) / 9))).toFixed(2));
  const temps = (P.heat.length ? P.heat : P.rooms).map(roomTemp).filter(t => t != null), house = one(".pn-house");
  const wet = P.rooms.flatMap(g => homeSensors(g).map(s => s.humidity)).filter(v => v != null);
  house.hidden = !temps.length;
  put(house.querySelector("b"), temps.length ? degComma(avg(temps)) : "");
  house.querySelector(".wet").hidden = !wet.length;
  put(house.querySelector(".wet span"), wet.length ? `${Math.round(avg(wet))} %` : "");
  showDate(one(".pn-date"), now);
  showNews(el, P);
  if (!state) return;
  const r = state.remote;
  one(".pn-remote").hidden = !(r && r.on && !helpUntil(r));   // someone may look in: it is said here too
  for (const card of el.querySelectorAll(".pn-room")) updateRoom(card, P);
  if (P.lamps.length) updateLamps(el, P, later);
  if (P.chosen) updateHeat(one(".pn-heat"), P, later);
  if (P.camera) updateCamera(one(".pn-cam"), P.camera);
  if (P.kind) updateCurve(one(".pn-curve"), P);
}

function updateRoom(card, P) {
  const g = P.rooms.find(x => keyOf(x) === card.dataset.room), x = g.heaters.length ? heatNow(g) : null, words = roomLine(g, x);
  const line = card.querySelector("small"), light = card.querySelector(".light"), flame = card.querySelector(".flame");
  card.classList.toggle("chosen", P.heat.length > 1 && g === P.chosen);
  if (line._html !== words) line.innerHTML = line._html = words;
  if (light) press(light, roomLights(g).some(l => lampNow(l).on));
  if (flame) {   // it glows while it heats, burns with „volle Kraft“ – and flickers until the heating has answered
    press(flame, x.boost);
    flame.classList.toggle("sending", x.sending);
    flame.classList.toggle("on", x.heating);
    flame.classList.toggle("full", x.boost);
    flame.classList.toggle("dim", x.silent || !x.writable);
  }
  for (const b of card.querySelectorAll(".plug")) {
    const p = state.plugs.find(q => q.id === b.dataset.plug), runs = ["waschmaschine", "trockner"].includes(p.appliance);
    b.classList.toggle("on", p.found && !p.error && (runs ? !!p.run : p.state === "ON"));
  }
}

function allLevel(P) {   // the ring of all lamps: how bright those are that can be dimmed – one that cannot would make it jump
  const lit = P.lamps.filter(l => lampNow(l).on), dim = lit.filter(l => l.dim);
  return dim.length ? Math.round(avg(dim.map(l => lampNow(l).level))) : lit.length ? 100 : 0;
}

function updateLamps(el, P, later = false) {
  const card = el.querySelector(".pn-all"), one = s => card.querySelector(s), level = allLevel(P), several = P.lamps.length > 1;
  const lit = P.lamps.filter(l => lampNow(l).on), there = P.lamps.filter(l => !l.lost);
  if (later) one(".knob").style.transform = turnTo(0);
  draw(card, later, 320, () => {
    one(".arc").setAttribute("stroke-dasharray", `${level} 200`);
    one(".arc").style.opacity = level ? 1 : 0;
    one(".knob").style.transform = turnTo(level / 100);
  });
  card.classList.toggle("on", !!lit.length);
  one(".pn-lit").setAttribute("aria-pressed", String(!!lit.length));
  one("svg[role]").setAttribute("aria-valuenow", level);
  put(one("small"), !there.length ? "keine Verbindung" : !lit.length ? (several ? "Alle aus" : "aus")
    : (several ? `${lit.length} von ${P.lamps.length} an` : "an") + (lit.some(l => l.dim) ? ` · ${level} %` : ""));
  for (const row of el.querySelectorAll(".pn-row")) {
    const l = P.lamps.find(x => x.id === row.dataset.lamp), x = lampNow(l), lost = l.lost && !lampGuess.has(l.id);
    const slide = row.querySelector(".pn-slide");
    row.classList.toggle("on", x.on);
    row.classList.toggle("lost", lost);
    row.querySelector(".pn-round").setAttribute("aria-pressed", String(x.on));
    put(row.querySelector("small"), lost ? "kein Strom?" : !x.on ? "aus" : l.dim ? `${x.level} %` : "an");
    if (!slide) continue;
    slide.style.setProperty("--w", `${x.on ? x.level : 0}%`);
    slide.setAttribute("aria-valuenow", x.on ? x.level : 0);
  }
  const wish = (SCENES.find(([id]) => id === panel.scene) || [])[3];
  const fits = l => { const x = lampNow(l); return wish ? x.on && (!l.dim || Math.abs(x.level - wish) < 4) : !x.on; };
  if (wish !== undefined && !there.every(fits)) panel.scene = "";   // they are no longer as the button made them
  for (const b of el.querySelectorAll("[data-scene]")) press(b, b.dataset.scene === panel.scene);
}

function fitLamps(el, count, at) {   // more lamps than have room: whole rows stand there, two arrows bring the others
  const box = el.querySelector(".pn-rows.pages");
  if (!box) return;
  const key = [count, box.clientWidth, document.fonts && document.fonts.status].join();
  if (box._key !== key) {
    const top = at || box.scrollTop;
    box.style.gridAutoRows = box.style.maxHeight = "";
    const high = Math.max(...[...box.children].map(row => row.offsetHeight));
    box.style.gridAutoRows = `${high}px`;
    box.style.maxHeight = `${count * (high + 10) - 10}px`;
    box.scrollTop = top;
    box._key = key;
  }
  pageArrows();
}

function pageArrows() {
  const box = document.querySelector(".pn-rows"), [up, down] = document.querySelectorAll(".pn-page");
  if (!down) return;
  up.disabled = box.scrollTop < 9;
  down.disabled = box.scrollTop > box.scrollHeight - box.clientHeight - 9;
}

function updateHeat(card, P, later = false) {
  const g = P.chosen, x = heatNow(g), plan = planOfGroup(g), one = s => card.querySelector(s);
  const cold = x.felt != null && x.target != null && x.target > x.felt + .5;
  const classes = { off: x.off, warming: !x.off && (x.heating || x.boost), full: x.boost, sending: x.sending,
    waiting: !x.off && !x.heating && !x.boost && (cold || x.window), locked: !x.writable || x.boost };
  for (const name of Object.keys(classes)) card.classList.toggle(name, !!classes[name]);
  put(one(".pn-title b"), g.name);
  put(one(".pn-title small"), x.silent ? "" : planWords(g, x));
  for (const b of card.querySelectorAll("[data-step]")) b.style.visibility = P.heat.length > 1 ? "" : "hidden";
  for (const part of [".pn-dial", ".pn-steps", ".pn-modes"]) one(part).hidden = x.silent;
  one(".pn-gone").hidden = !x.silent;
  if (x.silent) {
    put(one(".pn-gone b"), x.unplugged ? "Kein Strom" : x.gone ? "Keine Antwort" : "Einen Moment …");
    return put(one(".pn-gone p"), x.unplugged ? "Die Steckdose ist aus. Einschalten geht unter „Haustechnik“." : !x.gone ? ""
      : `${homeStatus(g, x.online, x.mode, x.target, false).text} HoLiTherm versucht es immer wieder.`);
  }
  const share = t => t == null ? 0 : (t - RING_LOW) / (RING_HIGH - RING_LOW), empty = x.off || x.target == null;
  if (later) one(".knob").style.transform = one(".felt").style.transform = turnTo(0);
  draw(card, later, 440, () => {
    const full = x.boost ? 1 : Math.max(0, Math.min(1, share(x.target)));
    one(".arc").setAttribute("stroke-dasharray", `${empty ? 0 : (full * 100).toFixed(2)} 200`);
    one(".arc").style.opacity = empty ? 0 : 1;
    one(".knob").style.transform = turnTo(full);
    one(".felt").style.transform = turnTo(share(x.felt));
  });
  one(".knob").style.visibility = empty || x.boost ? "hidden" : "";
  one(".felt").style.visibility = x.felt == null ? "hidden" : "";
  const [whole, tenth] = x.felt == null ? ["–", ""] : x.felt.toFixed(1).split(".");
  put(one(".pn-deg > span"), whole);
  put(one(".pn-deg i:last-child"), tenth && `,${tenth}`);
  const left = x.boost ? boostLeft(x.online) : null, minutes = left == null ? 0 : Math.max(1, Math.round(left * BOOST_MINUTES));
  put(one(".pn-target span"), !x.boost ? degComma(x.target) : !minutes ? "" : minutes === 1 ? "noch 1 Minute"
    : `noch ${minutes} Minuten`);
  one(".pn-target").style.visibility = x.off ? "hidden" : "";
  put(one(".pn-doing"), x.sending ? "wird gesendet …" : x.mode === "holiday" ? "Urlaub" : x.off ? "Aus" : x.window ? "Pause"
    : x.boost ? "Volle Kraft" : x.heating ? "Heizt" : cold ? "Noch zu kühl" : "Warm genug");
  one("svg[role]").setAttribute("aria-valuenow", x.target ?? RING_LOW);
  one("svg[role]").setAttribute("aria-valuetext", x.target == null ? "nicht eingestellt" : degShort(x.target));
  put(one('[data-mode="normal"] span'), plan ? "Nach Plan" : "An");
  const part = plan && x.mode === "auto" ? planPart(g, x.target) : null;   // set by hand: „Nach Plan“ goes back to it
  const pressed = { off: x.off && x.mode !== "holiday", boost: x.boost,
    normal: plan ? !!part && part.by !== "hand" : !x.off && !x.boost };
  for (const b of card.querySelectorAll("[data-mode]")) {
    b.setAttribute("aria-pressed", String(pressed[b.dataset.mode]));
    b.disabled = !x.writable || x.sending;
  }
}

function updateCamera(card, c) {
  const p = camCards.get(c.id);
  card.classList.toggle("live", !!(p && p.live && !p.quiet));
  put(card.querySelector(".pn-nopic > span"), !c.preview ? "Livebild ansehen" : p && p.text ? "Gerade kommt kein Bild" : "");
}

// ------------------------------------------------------------------ the curve: the last 24 hours of a room, or of all plugs
function curveKey(P) { return P.kind === "warm" ? keyOf(P.warm) : P.kind; }

function dayBefore(iso) {   // "2026-12-25…" -> "2026-12-24"
  const d = localTime(iso.slice(0, 10) + "T12:00:00");
  d.setDate(d.getDate() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function loadCurve(P) {   // there is none yet, it is another room's, or it is five minutes old
  const want = curveKey(P), fits = curveData && curveData.want === want;
  if (curveBusy === want || (fits && Date.now() - curveData.at < CURVE_MS)) return;
  curveBusy = want;
  const got = { want, at: Date.now(), points: fits ? curveData.points : [], slot: 0, today: null };
  try {
    if (P.kind === "power") {
      const res = await api("GET", "api/power/curve");
      Object.assign(got, { points: res.points.map(p => [p.t + res.slot, p.w]), slot: res.slot, today: res.today_wh });
    } else {
      const day = state.now.slice(0, 10), [a, b] = await Promise.all([dayBefore(day), day]
        .map(x => api("GET", `${apiBase(P.warm)}/history/${x}`)));
      Object.assign(got, { points: [...a.points, ...b.points].filter(p => p.ist != null).map(p => [p.t, p.ist]), slot: b.slot });
    }
  } catch (_) { got.at -= CURVE_MS - 60000; }   // no answer just now: what was there stays, and it is asked again in a minute
  if (curveBusy !== want) return;   // meanwhile another one was chosen
  curveBusy = "";
  curveData = got;
  if (view === "start") renderPanel();
}

function curveText(P, v) {
  if (v == null || P.kind === "warm") return degComma(v);
  return v >= 1000 ? `${(v / 1000).toFixed(1).replace(".", ",")} kW` : wattText(v);
}

function updateCurve(card, P) {
  loadCurve(P);
  const data = curveData && curveData.want === curveKey(P) ? curveData : null, now = Date.now() / 1000, facts = [];
  const power = P.meters.filter(p => p.found && !p.error && p.power != null).map(p => p.power);
  const last = P.kind === "warm" ? roomTemp(P.warm) : power.length ? power.reduce((a, b) => a + b, 0) : null;   // right now
  const points = (data ? data.points : []).filter(p => p[0] > now - 86400 && p[0] <= now).map(([t, v]) => [(t - now) / 3600, v]);
  if (last != null) points.push([0, last]);
  const values = points.map(p => p[1]), run = P.kind === "power" && P.meters.find(p => p.run && p.found && !p.error);
  const few = points.length < 3 || points[0][0] > -1;   // recorded for less than an hour: there is no curve yet
  put(card.querySelector("h2 b"), P.kind === "warm" ? `Wärme ${P.warm.name}` : "Strom");
  facts.push([P.kind === "warm" ? "thermo" : "blitz", "Jetzt", curveText(P, last)]);
  if (P.kind === "warm" && !few) facts.push(["flamme", "Am wärmsten", degComma(Math.max(...values))],
    ["mond", "Am kühlsten", degComma(Math.min(...values))]);
  if (run) facts.push([run.appliance === "trockner" ? "trockner" : "wasch", plugTitle(run), `seit ${clockText(run.run.since)}`]);
  if (data && data.today != null) facts.push(["kalender", "Seit Mitternacht", kwhText(data.today / 1000)]);
  const box = card.querySelector(".pn-facts");
  const html = facts.map(([icon, name, value]) => `<p>${sign(icon)}${esc(name)}<b>${esc(value)}</b></p>`).join("");
  if (box._html !== html) box.innerHTML = box._html = html;
  const plot = card.querySelector(".pn-plot");
  if (!plot._finger) put(card.querySelector("h2 span"), few ? "" : "24 Stunden");
  drawCurve(plot, P, points, few, data);
}

function drawCurve(plot, P, points, few, data) {
  const w = plot.clientWidth, h = plot.clientHeight, warm = P.kind === "warm";
  const key = JSON.stringify([w, h, !!data, points.length, points[0], points[points.length - 1], Math.round(Date.now() / 60000)]);
  if (plot._key === key || w < 10) return;
  Object.assign(plot, { _key: key, _points: few ? [] : points });
  if (few) {
    const text = points.length ? "Die Kurve füllt sich ab jetzt." : "Von hier kommt gerade keine Messung.";
    plot.innerHTML = data ? `<p>${text}</p>` : "";
    return;
  }
  plot.classList.toggle("born", plot._want !== data.want);   // it draws itself once – not every minute
  plot._want = data.want;
  const values = points.map(p => p[1]), top = Math.max(...values), low = Math.min(...values);
  const span = Math.max(warm ? 2 : 100, top - low);
  const from = warm ? low - span * .3 : 0, to = warm ? top + span * .1 : top + span * .06, gap = 3 * data.slot / 3600;
  const X = t => (t + 24) / 24 * w, Y = v => h - 22 - Math.max(0, Math.min(1, (v - from) / (to - from))) * (h - 34), parts = [];
  for (const p of points) {   // where nothing was measured the line has a gap
    const part = parts[parts.length - 1];
    if (part && p[0] - part[part.length - 1][0] <= gap) part.push(p); else parts.push([p]);
  }
  const lines = parts.filter(part => part.length > 1).map(part => {
    const line = part.map(([t, v]) => `${X(t).toFixed(1)} ${Y(v).toFixed(1)}`).join("L"), end = part[part.length - 1][0];
    return `<path class="area${warm ? " soft" : ""}" d="M${X(part[0][0]).toFixed(1)} ${h}L${line}L${X(end).toFixed(1)} ${h}z"/>
      <path class="line" pathLength="100" d="M${line}"/>`;
  }).join("");
  const now = serverNow(), clock = now.getHours() + now.getMinutes() / 60, hours = [];
  for (let q = Math.ceil((clock - 24) / 6) * 6; q <= clock; q += 6) {
    const x = X(q - clock);
    if (x > 26 && x < w - 44) hours.push(`<text x="${x.toFixed(1)}" y="${h - 7}">${(q + 24) % 24} Uhr</text>`);
  }
  const high = points.reduce((a, p) => p[1] > a[1] ? p : a), hx = X(high[0]), hy = Y(high[1]) + 6;   // how much at its highest
  const free = (a, b) => a > 4 && b < w - 4 && !points.some(p => X(p[0]) > a - 4 && X(p[0]) < b + 4 && Y(p[1]) < hy + 5);
  const left = free(hx - 62, hx - 9), side = left ? "end" : free(hx + 9, hx + 62) ? "start" : "";
  const peak = warm || !side ? "" : `<text class="peak" x="${(hx + (left ? -9 : 9)).toFixed(1)}" y="${hy.toFixed(1)}"
    style="text-anchor:${side}">${esc(curveText(P, high[1]))}</text>`;
  const end = points[points.length - 1];
  const stop = (at, much) => `<stop offset="${at}" stop-color="#d8a92c" stop-opacity="${much}"/>`;
  const fade = stop(0, .62) + stop(1, 0);
  plot.innerHTML = `<svg aria-hidden="true"><defs><linearGradient id="pn-fade" x2="0" y2="1">${fade}</linearGradient></defs>
    ${lines}${hours.join("")}${peak}</svg>
    <em style="left:${Math.min(X(end[0]), w - 8).toFixed(1)}px;top:${Y(end[1]).toFixed(1)}px"></em>`;
}

// ------------------------------------------------------------------ fingers: the two rings, the sliders, the curve
function ringAngle(e, svg, [cx, cy, w, h]) {   // where the finger is, seen from the middle of the ring: 0 is the top, ±180 below
  const r = svg.getBoundingClientRect(), s = Math.min(r.width / w, r.height / h);
  const x = (e.clientX - r.left - r.width / 2) / s + w / 2, y = (e.clientY - r.top - r.height / 2) / s + h / 2;
  return Math.atan2(x - cx, cy - y) * 180 / Math.PI;
}

function followFinger(target, { mayMove, begin, move, end }) {
  // A drag, also beyond the edge of what is dragged. mayMove(e): it starts at once – else the finger may just as well want to
  // scroll the page: then only a tap counts, or a movement the browser did not take for scrolling.
  let at = null;
  const start = e => { at.on = panel.dragging = true; begin(at.first); move(e); };
  const finish = (e, done) => {
    if (!at || e.pointerId !== at.id) return;
    if (done && !at.on && Math.hypot(e.clientX - at.first.clientX, e.clientY - at.first.clientY) < 10) start(e);
    const was = at.on;
    at = null;
    panel.dragging = false;
    if (was) end(done);
  };
  target.addEventListener("pointerdown", e => {
    if (at || e.button > 0) return;
    at = { id: e.pointerId, first: e, on: false };
    try { target.setPointerCapture(e.pointerId); } catch (_) { /* the finger is gone again */ }
    if (mayMove(e)) start(e);
  });
  target.addEventListener("pointermove", e => {
    if (!at || e.pointerId !== at.id) return;
    if (at.on) move(e); else if (Math.hypot(e.clientX - at.first.clientX, e.clientY - at.first.clientY) > 16) start(e);
  });
  target.addEventListener("pointerup", e => finish(e, true));
  target.addEventListener("pointercancel", e => finish(e, false));
  target.addEventListener("lostpointercapture", e => finish(e, false));
}

function wireRing(svg, middle, { share, show, done }) {   // share(): where its knob stands, 0 … 1 – show(share), done(let go?)
  const card = svg.closest(".pn-k"), hold = svg.querySelector(".hold");
  const fits = () => document.getElementById("start").classList.contains("fits");
  let last = 0, offset = 0, jump = false;
  for (const part of [svg.querySelector(".grab"), hold]) {
    followFinger(part, {
      mayMove: e => part === hold || e.pointerType === "mouse" || fits(),
      begin: e => {
        last = -135 + 270 * Math.max(0, Math.min(1, share()));
        offset = part === hold ? ringAngle(e, svg, middle) - last : 0;   // taken by its knob, it does not jump …
        jump = part !== hold;                                            // … taken elsewhere, it goes there
        card.classList.add("dragged");
      },
      move: e => {
        let angle = ringAngle(e, svg, middle) - offset;
        angle = Math.max(-135, Math.min(135, angle > 180 ? angle - 360 : angle < -180 ? angle + 360 : angle));
        if (!jump && Math.abs(angle - last) > 180) return;   // through the gap below, from one end to the other: no
        jump = false;
        last = angle;
        show((angle + 135) / 270);
      },
      end: ok => { card.classList.remove("dragged"); done(ok); },
    });
    part.addEventListener("touchstart", e => { if (part === hold || fits()) e.preventDefault(); }, { passive: false });
  }
}

function arrows(target, step) {   // the rings and the sliders with the keyboard
  target.addEventListener("keydown", e => {
    const by = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
    if (by) { e.preventDefault(); step(by); }
  });
}

function mayAim(g) { const x = heatNow(g); return x.writable && !x.off && !x.boost && !x.sending; }

function wirePanel(el) {
  const [heat, all, plot] = [".pn-heat svg[role]", ".pn-all svg[role]", ".pn-plot"].map(s => el.querySelector(s));
  if (heat) {
    let g = null, temp = null;
    wireRing(heat, [150, 138, 300, 262], {
      share: () => {
        g = panelParts().chosen;
        temp = null;
        return ((heatNow(g).target ?? RING_LOW) - RING_LOW) / (RING_HIGH - RING_LOW);
      },
      show: share => {
        if (!mayAim(g)) return;
        temp = Math.round((RING_LOW + share * (RING_HIGH - RING_LOW)) * 2) / 2;
        aimAt(g, temp, true);
        showDrag();
      },
      done: ok => {
        if (temp == null) return;
        if (ok && g.heaters.some(h => h.online && h.setpoint !== temp)) aimAt(g, temp);
        else { dropAim(g); renderPanel(); }   // back where it was: nothing to send
      },
    });
    arrows(heat, by => { const room = panelParts().chosen; if (mayAim(room)) aimAt(room, nextTarget(room, by / 2)); });
  }
  if (all) {
    let lamps = [], level = null;
    const lit = () => {   // the ones that are on – is none on, all of them (as Service.set_all_lights)
      const there = state.lights.filter(l => !l.lost), on = there.filter(l => lampNow(l).on);
      return on.length ? on : there;
    };
    const wish = l => ({ on: true, level: l.dim ? level : 100 });
    const send = () => sendLight(lamps, wish, "api/lights/all", { brightness: level });
    const show = value => {
      level = Math.max(1, Math.min(100, Math.round(value)));
      lamps.forEach(l => lampGuess.set(l.id, wish(l)));
      showDrag();
    };
    wireRing(all, [120, 106, 240, 190], {
      share: () => { lamps = lit(); level = null; return allLevel(panelParts()) / 100; },
      show: share => { if (lamps.length) show(share * 100); },
      done: ok => { if (level == null) return; if (ok) send(); else forgetGuess(lamps); },
    });
    arrows(all, by => { lamps = lit(); if (lamps.length) { show(allLevel(panelParts()) + by * 5); send(); } });
  }
  const rows = el.querySelector(".pn-rows.pages");
  if (rows) rows.addEventListener("scroll", pageArrows, { passive: true });
  for (const slide of el.querySelectorAll(".pn-slide")) {
    const id = slide.closest(".pn-row").dataset.lamp, lamp = () => state.lights.find(l => l.id === id);
    let level = null;
    const show = value => {
      level = Math.max(1, Math.min(100, Math.round(value)));
      lampGuess.set(id, { on: true, level });
      showDrag();
    };
    const url = `api/lights/${encodeURIComponent(id)}/set`;
    const send = () => sendLight([lamp()], () => ({ on: true, level }), url, { brightness: level });
    followFinger(slide, {
      mayMove: e => e.pointerType === "mouse",
      begin: () => slide.classList.add("dragged"),
      move: e => { const r = slide.getBoundingClientRect(); show((e.clientX - r.left) / r.width * 100); },
      end: ok => { slide.classList.remove("dragged"); if (ok) send(); else forgetGuess([lamp()]); },
    });
    arrows(slide, by => { const x = lampNow(lamp()); show((x.on ? x.level : 0) + by * 5); send(); });
  }
  if (!plot) return;
  const say = el.querySelector(".pn-curve h2 span");
  const read = e => {   // a finger on the curve: when, and how much
    if (!plot._points.length) return;
    const r = plot.getBoundingClientRect(), t = (e.clientX - r.left) / r.width * 24 - 24;
    const p = plot._points.reduce((a, q) => Math.abs(q[0] - t) < Math.abs(a[0] - t) ? q : a);
    plot._finger = true;
    put(say, `${clockOf(serverNow().getTime() + p[0] * 3600e3)} Uhr: ${curveText(panelParts(), p[1])}`);
  };
  const leave = () => { plot._finger = false; put(say, plot._points.length ? "24 Stunden" : ""); };
  plot._points = [];
  for (const name of ["pointerdown", "pointermove"]) plot.addEventListener(name, read);
  for (const name of ["pointerleave", "pointerup", "pointercancel"]) plot.addEventListener(name, leave);
}

function showDrag() {   // under a finger only what it moves follows, everything else waits
  const el = document.getElementById("start"), P = panelParts();
  if (P.lamps.length) updateLamps(el, P);
  if (P.chosen) updateHeat(el.querySelector(".pn-heat"), P);
}

// ------------------------------------------------------------------ what a tap does
function forgetGuess(lamps) {
  lamps.forEach(l => lampGuess.delete(l.id));
  renderPanel();
}

async function sendLight(lamps, wish, url, body) {   // shown at once, then sent – after that counts what the lamps say
  const mine = new Map(lamps.map(l => [l.id, wish(l)]));
  mine.forEach((guess, id) => lampGuess.set(id, guess));
  renderPanel();
  try {
    const res = await api("POST", url, body);
    if (res.warning) toast(res.message, true, res.fix);
  } catch (e) { toast(e.message, true, e.fix); }
  await refresh();
  mine.forEach((guess, id) => { if (lampGuess.get(id) === guess) lampGuess.delete(id); });   // unless it was tapped again since
  if (view === "start") renderPanel();
}

function choosePanelRoom(g) {
  panel.room = keyOf(g);
  localStorage.setItem("heizung.startRoom", panel.room);
  renderPanel();
}

function panelMode(g, mode) {   // „Aus“ asks first, as in „Haustechnik“
  const x = heatNow(g);
  if (mode === "off") { if (!x.off || x.mode === "holiday") homeOff(g); }
  else if (mode === "boost") {
    if (x.boost) homeMode(g, "boost_off", "volle Kraft beendet");
    else homeMode(g, "boost", `heizt ${BOOST_MINUTES} Minuten mit voller Kraft`);
  } else if (planOfGroup(g)) {
    const part = x.mode === "auto" && planPart(g, x.target);
    if (!part) homeMode(g, "auto", "läuft wieder nach Plan");
    else if (part.by === "hand") aimAt(g, part.now);   // the plan runs, only the temperature is another one
  } else if (x.boost) homeMode(g, "boost_off", "volle Kraft beendet");
  else if (x.off) homeMode(g, "on", "eingeschaltet");
}

function panelTap(t) {   // a button of the start picture – true: that was one of its own
  const card = t.closest("[data-room]"), P = panelParts(), there = P.lamps.filter(l => !l.lost);
  const g = card ? P.rooms.find(x => keyOf(x) === card.dataset.room) : P.chosen;
  // l.level: how bright the app makes it when it switches it on
  const switched = on => l => ({ on, level: on ? l.level || l.brightness || 100 : lampNow(l).level });
  switch (t.dataset.action) {
    case "pn-silent":
      act("silent", () => Promise.all(state.heaters.filter(h => h.silent)
        .map(h => api("POST", `api/heaters/${encodeURIComponent(h.id)}/silent-ok`))));
      return true;
    case "pn-lamp": {
      const l = P.lamps.find(x => x.id === t.closest(".pn-row").dataset.lamp), on = !lampNow(l).on;
      sendLight([l], switched(on), `api/lights/${encodeURIComponent(l.id)}/switch`, { on });
      return true;
    }
    case "pn-light": {
      const lamps = roomLights(g), on = !lamps.some(l => lampNow(l).on);
      sendLight(lamps, switched(on), `api/rooms/${encodeURIComponent(g.id)}/light`, { on });
      return true;
    }
    case "pn-all": {
      const on = !there.some(l => lampNow(l).on);
      sendLight(there, switched(on), "api/lights/all", { on });
      return true;
    }
    case "pn-scene": {
      const [id, , , level] = SCENES.find(x => x[0] === t.dataset.scene);
      panel.scene = there.length ? id : "";
      sendLight(there, l => ({ on: !!level, level: level && l.dim ? level : lampNow(l).level }), "api/lights/all", { scene: id });
      return true;
    }
    case "pn-more": panel.allLamps = true; renderPanel(); return true;
    case "pn-page": {
      const box = document.querySelector(".pn-rows"), top = box.scrollTop + t.dataset.step * (box.clientHeight + 10);
      box.scrollTo({ top, behavior: still.matches ? "auto" : "smooth" });
      return true;
    }
    case "pn-room":
      if (!g.heaters.length) { toast(idleText(g) ? `${g.name}: ${idleText(g)}.` : `${g.name} hat keine Heizung.`); return true; }
      choosePanelRoom(g);
      if (panelSize(document.getElementById("start")).cols === 1)   // on a phone the ring is further down
        document.querySelector(".pn-heat").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "center" });
      return true;
    case "pn-next":
      choosePanelRoom(P.heat[(P.heat.indexOf(g) + Number(t.dataset.step) + P.heat.length) % P.heat.length]);
      return true;
    case "pn-temp": if (mayAim(g)) aimAt(g, nextTarget(g, Number(t.dataset.delta))); return true;
    case "pn-mode": panelMode(g, t.dataset.mode); return true;
    case "pn-flame": {
      const x = heatNow(g);
      if (x.silent) toast(`${g.name}: ${homeStatus(g, x.online, x.mode, x.target, false).text}`, true);
      else if (!x.writable) toast(`${g.name}: Diese Heizung zeigt HoLiTherm nur an.`, true);
      else if (!x.sending) { choosePanelRoom(g); panelMode(g, "boost"); }
      return true;
    }
    case "pn-plug": {
      const p = state.plugs.find(x => x.id === t.dataset.plug);
      toast(`${plugTitle(p)} ${plugWords(p)}.`);
      return true;
    }
    case "pn-curve":
      panel.curve = t.dataset.kind;
      localStorage.setItem("heizung.startCurve", panel.curve);
      renderPanel();
      return true;
    case "pn-nextcam": panel.camera = (P.cameras.indexOf(P.camera) + 1) % P.cameras.length; renderPanel(); return true;
  }
  return false;
}

// ------------------------------------------------------------------ on its own: the calm messages take turns, then it rests
setInterval(() => {
  if (view !== "start" || document.hidden || panel.dragging) return;
  const el = document.getElementById("start");
  el.classList.toggle("still", Date.now() - panel.touched > STILL_MS);
  if (!state || !el.querySelector(".pn-news")) return;
  panel.turn++;
  showNews(el, panelParts());
}, NEWS_MS);
document.addEventListener("pointerdown", () => {
  panel.touched = Date.now();
  document.getElementById("start").classList.remove("still");
}, true);
let panelResize = 0;
window.addEventListener("resize", () => {
  clearTimeout(panelResize);
  panelResize = setTimeout(() => { if (view === "start") renderPanel(); }, 150);
});

// ------------------------------------------------------------------ Einrichtung: whether it opens, its colour, the rooms' signs
function startPicture(color) {   // a tiny start picture in this colour
  const ring = ringPath(76, 40, 15), card = ([x, y, w, h]) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="5.5"/>`;
  const cards = [[8, 8, 40, 34], [8, 47, 40, 31], [53, 8, 46, 70], [104, 8, 38, 20], [104, 33, 38, 20], [104, 58, 38, 20]]
    .map(card).join("");
  return `<svg class="start-pic ${color}" viewBox="0 0 150 86" aria-hidden="true"><rect class="g" width="150" height="86"/>
    <g class="k">${cards}</g><rect class="ok" x="12" y="28" width="32" height="10" rx="3"/>
    <path d="${ring}"/><path class="warm" pathLength="100" stroke-dasharray="62 200" d="${ring}"/></svg>`;
}

function startCardHTML() {   // Einrichtung › System › Aussehen: „Startbild“
  const color = startColor(), back = " Zurück dorthin geht es mit einem Tipp auf „HoLiTherm“ ganz oben.";
  const choice = (on, name) => `<button data-action="start-on" data-on="${on ? 1 : 0}" class="${!!color === on ? "active" : ""}"
    aria-pressed="${!!color === on}">${name}</button>`;
  const look = ([id, name]) => `<button class="look" data-action="start-color" data-color="${id}" aria-pressed="${id === color}">
    ${startPicture(id)}<span><b>${name}</b></span></button>`;
  return `<h3>Startbild</h3>
    <div class="segmented fit">${choice(true, "An")}${choice(false, "Aus")}</div>
    <p class="hint">Die erste Seite von HoLiTherm, für alle: das Wichtigste auf einen Blick, auch für ein Tablet an der
      Wand.${color ? back : ""}</p>
    ${color ? `<div class="look-list start-list">${START_COLORS.map(look).join("")}</div>` : ""}`;
}

async function setStart(body) {   // for everyone who opens the page
  try {
    const res = await api("PUT", "api/start", body);
    state.start = res.start;
    useStart(res.start);
    toast(res.message);
  } catch (e) { toast(e.message, true); }
  render();
}

function roomSignsHTML(f) {   // in the room form: by its name, or one of ROOM_SIGNS
  const button = (id, icon, name) => `<button type="button" class="room-sign${id ? "" : " auto"}${f.icon === id ? " chosen" : ""}"
    data-action="room-sign" data-sign="${id}" aria-pressed="${f.icon === id}" aria-label="${name}" title="${name}">
    ${sign(icon)}${id ? "" : `<span>${name}</span>`}</button>`;
  const own = button("", guessSign(f.name), "Nach dem Namen");
  return `<fieldset><legend>Zeichen – steht auf dem Startbild</legend>
    <div class="room-signs">${own}${ROOM_SIGNS.map(([id, name]) => button(id, id, name)).join("")}</div></fieldset>`;
}
