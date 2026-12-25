"use strict";

// „Aussehen“: the colours of the page. The household chooses one of these looks (Einrichtung › System › Aussehen; the Pi
// keeps it and writes it into <html data-look>), each device light or dark for itself (localStorage). Loaded in the head,
// so the page comes in the right colours from its first moment. The colours themselves are in looks.css.
const LOOKS = [   // the same as in looks.css and heizapp/service.py; the first is the standard
  ["klar", "Klar", "ruhige Kacheln, Farbe nur, wo sie etwas sagt – in den Farben des Logos"],
  ["kontrast", "Kontrast", "Schwarz auf Weiß oder Gelb auf Schwarz, mit klaren Rändern – für schwache Augen"],
  ["grau", "Graustufen", "ganz ohne Farbe: Was an ist, ist kräftig und gefüllt, was aus ist, blass und hohl"],
  ["signal", "Signal", "Schwarz, Weiß und ein einziges Orange: Orange ist, was gerade an ist"],
  ["kraeftig", "Kräftig", "jede Kachel zeigt die Wärme: Blau ist kühl, Orange ist warm – auch von weitem zu sehen"],
  ["nordlicht", "Nordlicht", "Smaragdgrün und Himbeere, dunkel leuchtend wie ein Polarlicht"],
  ["glas", "Glas", "durchscheinende Kacheln über einem weichen Farbverlauf"],
];
const SHADES = [["", "Wie das Gerät"], ["light", "Hell"], ["dark", "Dunkel"]];
const night = window.matchMedia("(prefers-color-scheme: dark)");   // the device itself is set to dark
let shade = ["light", "dark"].includes(localStorage.getItem("heizung.shade")) ? localStorage.getItem("heizung.shade") : "";
let warmth = [];   // the colours of warmth in this look: [[°C, [red, green, blue]], …], cool to warm

function useLook(look) {   // the page in this look, light or dark as this device wants it; true: its colours have changed
  const root = document.documentElement, dark = shade ? shade === "dark" : night.matches;
  const key = LOOKS.some(l => l[0] === look) ? look : LOOKS[0][0], side = dark ? "dark" : "light";
  if (warmth.length && root.dataset.look === key && root.dataset.shade === side) return false;
  root.dataset.look = key;
  root.dataset.shade = side;
  const css = getComputedStyle(root);
  warmth = Array.from(css.getPropertyValue("--warmth").matchAll(/([\d.]+)\s+#(..)(..)(..)/g),
    m => [Number(m[1]), m.slice(2, 5).map(x => parseInt(x, 16))]);
  document.querySelector('meta[name="theme-color"]').content = css.getPropertyValue("--bar").trim();
  return true;
}

function useShade(value) {   // „Hell“, „Dunkel“ or „Wie das Gerät“ – only on this device
  shade = value;
  if (shade) localStorage.setItem("heizung.shade", shade);
  else localStorage.removeItem("heizung.shade");
  return useLook(document.documentElement.dataset.look);
}

// The colour of a temperature: the bars of the Heizpläne – and in „Kräftig“ the tile of the room itself. Straight lines
// between the points of the look, computed here (old iPads know no CSS color-mix).
function warmColor(t) {
  if (warmth.length < 2) return "transparent";   // looks.css did not arrive: plain, but the page works
  let i = 1;
  while (i < warmth.length - 1 && t > warmth[i][0]) i++;
  const [t0, c0] = warmth[i - 1], [t1, c1] = warmth[i];
  const f = Math.max(0, Math.min(1, (t - t0) / (t1 - t0)));
  return "#" + c0.map((v, k) => Math.round(v + (c1[k] - v) * f).toString(16).padStart(2, "0")).join("");
}

function lookPicture(key, side) {   // a tiny start page: a warm room, a cool one and one that is off, with its light on
  return `<svg class="look-pic" data-look="${key}" data-shade="${side}" viewBox="0 0 150 86" aria-hidden="true">
    <g class="hot"><rect x="10" y="10" width="76" height="66" rx="10"/><text x="19" y="40" font-size="22">21,5°</text></g>
    <g class="cool"><rect x="94" y="10" width="46" height="30" rx="8"/><text x="101" y="30" font-size="13">15°</text></g>
    <g class="off"><rect x="94" y="46" width="46" height="30" rx="8"/></g>
    <rect class="button" x="19" y="52" width="58" height="14" rx="7"/><circle cx="107" cy="61" r="6"/>
    <rect class="word" x="118" y="58" width="15" height="6" rx="3"/></svg>`;
}

function lookCardHTML() {   // Einrichtung › System › „Aussehen“
  const { look, shade: side } = document.documentElement.dataset;
  return `<div class="card about look-card">
    <h2>Aussehen</h2>
    <p class="hint">Die Farben gelten für alle, die HoLiTherm öffnen.</p>
    <div class="look-list">${LOOKS.map(([key, name, words]) => `<button class="look" data-action="look"
      data-look-key="${key}" aria-pressed="${key === look}">${lookPicture(key, side)}
      <span><b>${name}</b><small>${words}</small></span></button>`).join("")}</div>
    <h3>Hell oder dunkel</h3>
    <div class="segmented fit">${SHADES.map(([value, name]) => `<button data-action="shade" data-value="${value}"
      class="${value === shade ? "active" : ""}" aria-pressed="${value === shade}">${name}</button>`).join("")}</div>
    <p class="hint">Gilt nur auf diesem Gerät. „Wie das Gerät“ wird dunkel, wenn das Handy oder Tablet auf dunkel
      umschaltet, zum Beispiel abends.</p>
    ${startCardHTML()}
  </div>`;
}

useLook(document.documentElement.dataset.look);
