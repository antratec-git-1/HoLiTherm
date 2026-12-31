"use strict";
/* „Meldungen aufs Handy“ – die Seite https://www.holitherm.de/handy/, die das Handy anmeldet und die Meldungen zeigt.
   Der andere Teil steht in heizapp/handy.py. Was hinter dem # in der Adresse steht, schickt kein Browser an den Server: der
   öffentliche Schlüssel von HoLiTherm (k), der Code für die Anmeldung (c) und wo HoLiTherm zu Hause zu finden ist (z).
   Die Anmeldung geht vom Handy geradewegs dorthin, nie an holitherm.de. */
const $ = id => document.getElementById(id);
const UA = navigator.userAgent;
const IOS = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1);
const APP = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
const GERAET = /iPhone/.test(UA) ? "iPhone" : IOS ? "iPad" : /Android/.test(UA) ? "Android-Handy"
  : /Macintosh/.test(UA) ? "Mac" : "Computer";
const IOS_STAND = IOS ? (/ OS (\d+)_(\d+)/.exec(UA) || []).slice(1).map(Number) : [];
const ZU_ALT = IOS_STAND.length > 0 && (IOS_STAND[0] < 16 || (IOS_STAND[0] === 16 && IOS_STAND[1] < 4));
const HIER = new URL(".", location.href).href;
const ABLAGE = "handy-ablage";
const STUMM = Symbol("stumm");   // der Meldedienst des Handys kann ganz still bleiben: dann nicht für immer warten
const binnen = (sekunden, was) => Promise.race([was, new Promise(ja => setTimeout(ja, sekunden * 1000, STUMM))]);
let zugang = null, melder = null, abo = null, jetzt = "", mitgabe = "", offene = [];

/* ---------------------------------------------------------------- der Zugang: aus der Adresse, dem Speicher oder von Hand */
const EIGENES_NETZ = new RegExp("^(localhost|[a-z0-9-]+\\.local|(127|10)(\\.\\d{1,3}){3}|192\\.168(\\.\\d{1,3}){2}"
  + "|172\\.(1[6-9]|2\\d|3[01])(\\.\\d{1,3}){2})$");
function zuHause(a) {   // nur Adressen im eigenen Netz, sonst könnte ein fremder Link die Anmeldung abfangen
  try {
    const u = new URL(a);
    return u.protocol === "http:" && EIGENES_NETZ.test(u.hostname) && !u.username && !u.password ? u.origin : "";
  } catch (f) { return ""; }
}

function gueltig(x) {
  const ok = x && /^B[\w-]{86}$/.test(x.k || "") && /^[\w-]{16,64}$/.test(x.c || "") && zuHause(x.z);
  return ok ? {k: x.k, c: x.c, z: zuHause(x.z)} : null;
}

const ausText = t => gueltig(Object.fromEntries(new URLSearchParams(t.slice(t.indexOf("#") + 1).trim())));

async function inAblage(x) {
  try { await (await caches.open(ABLAGE)).put("zugang.json", new Response(JSON.stringify(x))); }
  catch (f) { /* dann eben nicht */ }
}

async function ausAblage() {
  try {
    const r = await (await caches.open(ABLAGE)).match("zugang.json");
    return r ? gueltig(await r.json()) : null;
  } catch (f) { return null; }
}

async function zugangHolen() {
  const neu = ausText(location.hash), alt = gueltig(await speicher.hol("zugang")), ablage = await ausAblage();
  if (APP && !await speicher.hol("wege"))   // der erste Start vom Home-Bildschirm: welcher Weg hat den Code mitgebracht?
    await speicher.setz("wege", {adresse: !!neu, ablage: !!ablage, speicher: !!alt, um: Date.now()});
  const benutzt = await speicher.hol("adresse");   // die Adresse im Symbol bleibt immer gleich: sie zählt nur beim ersten Mal
  zugang = neu && neu.c !== benutzt ? neu : alt || neu || ablage;
  if (neu) await speicher.setz("adresse", neu.c);
  if (zugang) await speicher.setz("zugang", zugang);
  if (neu && !APP) await inAblage(neu);
}

/* ------------------------------------------------------------------------------------------------------- die Anmeldung */
const b64 = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const ausB64 = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

async function melderHolen() {   // der Empfänger (sw.js) – auf dem iPhone erst vom Home-Bildschirm aus, in Safari geht es nicht
  if (melder || !zugang || !("serviceWorker" in navigator) || (IOS && !APP)) return;
  const da = await navigator.serviceWorker.getRegistration();
  if (da && da.active) { melder = da; return; }   // nicht noch einmal anmelden: das wartet auf holitherm.de, auch wenn es hängt
  await navigator.serviceWorker.register("sw.js", {updateViaCache: "none"});   // neue Fassungen nie aus dem Zwischenspeicher
  melder = await navigator.serviceWorker.ready;
}

async function aboHolen() {   // false: keine Antwort
  const da = await binnen(8, melder.pushManager.getSubscription());
  if (da === STUMM) return false;
  abo = da;
  const key = abo && abo.options && abo.options.applicationServerKey;
  if (key && zugang && b64(key) !== zugang.k) { await abo.unsubscribe(); abo = null; }   // gehört zu einem anderen HoLiTherm
  return true;
}

async function anmeldung() {   // i: daran erkennt HoLiTherm dieses Handy wieder, wenn sich die Anmeldung ändert
  let i = await speicher.hol("nummer");
  if (!i) await speicher.setz("nummer", i = b64(crypto.getRandomValues(new Uint8Array(18))));
  const x = {e: abo.endpoint, p: b64(abo.getKey("p256dh")), a: b64(abo.getKey("auth")), i, g: GERAET};
  return new URLSearchParams({c: zugang.c, a: b64(new TextEncoder().encode(JSON.stringify(x)))}).toString();
}

const ziel = () => `${zugang.z}/handy/fertig`;   // web/handy.html

async function verbinden() {
  await speicher.setz("uebergeben", Date.now());
  location.href = `${ziel()}#${mitgabe}`;
}

async function neueAnmeldung() {   // HoLiTherm kennt sie noch nicht
  await speicher.setz("angemeldet", {endpoint: abo.endpoint, code: zugang.c, seit: Date.now()});
  await speicher.setz("uebergeben", 0);
}

async function einschalten() {
  const knopf = $("einschalten"), vorher = knopf.textContent;
  knopf.disabled = true;
  knopf.textContent = "Einen Moment …";
  fehler("");
  try {
    if (await Notification.requestPermission() === "granted") {   // muss gleich nach dem Tippen kommen
      const neu = await binnen(90, melder.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: ausB64(zugang.k)}));
      if (neu === STUMM) throw new Error("Dein Handy antwortet nicht.");
      abo = neu;
      await neueAnmeldung();
    }
  } catch (f) { fehler(`Das Einschalten hat nicht geklappt: ${f.message || f.name}`); }
  knopf.disabled = false;
  knopf.textContent = vorher;
  await zeige();
  if (jetzt === "verbinden") await verbinden();   // gleich weiter; öffnet sich nichts, bleibt der Knopf stehen
}

/* ------------------------------------------------------------------------------------------------------- was dran ist */
async function zustand() {
  if (ZU_ALT) return "alt";
  if (!zugang) return "ohne";
  if (IOS && !APP) return "home";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return "alt";
  if (Notification.permission === "denied") return "gesperrt";
  if (!melder || !await aboHolen()) return "stumm";
  if (!abo || Notification.permission !== "granted") return "ein";
  const a = await speicher.hol("angemeldet") || {};
  if (a.endpoint !== abo.endpoint || a.code !== zugang.c) {   // eine neue vom Hersteller – oder das Handy wird neu angemeldet
    if (a.endpoint && a.endpoint !== abo.endpoint)
      await speicher.setz("wechsel", [...await speicher.hol("wechsel") || [], Date.now()]);
    await neueAnmeldung();
    return "verbinden";
  }
  return a.bestaetigt || (await speicher.hol("letzte") || 0) >= a.seit ? "fertig" : "verbinden";
}

const uhr = new Intl.DateTimeFormat("de-DE", {hour: "2-digit", minute: "2-digit"});
const tag = new Intl.DateTimeFormat("de-DE", {weekday: "short", day: "numeric", month: "numeric"});
function wann(t) {
  const tage = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(t).setHours(0, 0, 0, 0)) / 864e5);
  return `${tage === 0 ? "heute" : tage === 1 ? "gestern" : tag.format(t)}, ${uhr.format(t)} Uhr`;
}
function dauer(s) {
  return s < 2 ? "sofort" : s < 90 ? `nach ${Math.round(s)} Sekunden` : s < 5400 ? `nach ${Math.round(s / 60)} Minuten`
    : `nach ${Math.round(s / 3600)} Stunden`;
}

async function angezeigte() {   // was auf dem Sperrbildschirm steht, aber nicht in der Liste, kommt dazu; dann ist es gelesen
  if (!melder || document.visibilityState !== "visible") return;
  const da = new Set((await speicher.meldungen()).map(m => m.um));
  for (const n of await melder.getNotifications()) {
    const d = n.data || {};
    if (d.um && !da.has(d.um)) await speicher.merke({um: d.um, nr: d.nr, titel: n.title, text: n.body, da: null});
    if (d.um) await speicher.setz("letzte", Math.max(await speicher.hol("letzte") || 0, d.um));
    n.close();
  }
  await speicher.setz("ungelesen", 0);
  if (navigator.clearAppBadge) navigator.clearAppBadge().catch(() => {});   // nicht darauf warten, siehe sw.js
}

function element(art, text) {
  const e = document.createElement(art);
  e.textContent = text;
  return e;
}

async function liste() {   // die neueste zuerst; bestätigte zählen nur noch mit
  const alle = (await speicher.meldungen()).reverse();
  offene = alle.filter(m => !m.weg);
  $("bilanz").textContent = offene.length ? "Das hat dein HoLiTherm zuletzt gemeldet:"
    : alle.length ? "Alles bestätigt. Die nächste Meldung steht dann hier." : "Noch ist keine Meldung da.";
  $("liste").replaceChildren(...offene.slice(0, 50).map(m => {
    const li = document.createElement("li"), fuss = document.createElement("div"), knopf = element("button", "Bestätigen");
    fuss.className = "fuss";
    knopf.className = "knopf zweit";
    knopf.setAttribute("aria-label", `Bestätigen: ${m.titel}`);
    knopf.onclick = () => bestaetige([m], [li]);
    fuss.append(element("small", wann(m.um)), knopf);
    li.append(element("b", m.titel), element("span", m.text), fuss);
    return li;
  }));   // „?.“: Gleich nach einer neuen Fassung kann index.html noch die alte sein, ohne diese beiden
  $("alle-bestaetigen")?.toggleAttribute("hidden", offene.length < 2);
  $("nur-hier")?.toggleAttribute("hidden", !offene.length);
  return alle;
}

async function bestaetige(welche, karten) {   // weg sind nur die Worte: ohne Nummer und Zeiten sähe es aus, als fehlte eine
  fehler("");
  for (const k of karten) k.classList.add("weg");
  const verblasst = new Promise(ja => setTimeout(ja, 300));   // erst dann rückt die nächste nach, sonst träfe ein Doppeltipp sie
  try { for (const m of welche) await speicher.merke({um: m.um, nr: m.nr, da: m.da, weg: true}); }
  catch (f) { fehler(`Das Bestätigen hat nicht geklappt: ${f.message || f.name}`); }
  await verblasst;
  await zeige();
}

function luecken(alle) {   // HoLiTherm zählt mit: Springt die Nummer, ging etwas verloren. Eine kleinere: neu angemeldet.
  return alle.reduce((n, m, i) => i && alle[i - 1].nr > m.nr ? n + alle[i - 1].nr - m.nr - 1 : n, 0);
}

async function technik(alle) {
  const w = await speicher.hol("wege") || {}, a = await speicher.hol("angemeldet") || {};
  const wechsel = await speicher.hol("wechsel") || [], zeiten = alle.filter(m => m.da).map(m => (m.da - m.um) / 1000);
  const ja = x => x ? "ja" : "nein", erlaubnis = {granted: "erteilt", denied: "gesperrt", default: "noch nicht gefragt"};
  const wege = [w.adresse && "Adresse", w.ablage && "Ablage", w.speicher && "Speicher", w.hand && "von Hand"];
  const werte = {
    "Fassung": "2", "Gerät": GERAET + (IOS_STAND.length ? `, iOS ${IOS_STAND.join(".")} laut Browser` : ""),
    "Browser": (/(?:Version|Chrome|Firefox)\/[\d.]+/.exec(UA) || ["unbekannt"])[0].replace("/", " "),
    "Vom Home-Bildschirm": ja(APP),
    "Code kam mit": !APP ? "–" : wege.filter(Boolean).join(", ") || "gar nicht",
    "Erlaubnis": "Notification" in window ? erlaubnis[Notification.permission] : "nicht möglich",
    "Anzeige ohne Skript": ja("pushManager" in window), "Zahl am Symbol": ja("setAppBadge" in navigator),
    "Dienst": abo ? new URL(abo.endpoint).hostname : "–", "Angemeldet": a.seit && abo ? wann(a.seit) : "–",
    "Anmeldung gewechselt": wechsel.length ? `${wechsel.length}-mal, zuletzt ${wann(wechsel.at(-1))}` : "nie",
    "Meldungen": `${alle.length} angekommen, ${luecken(alle)} verloren`,
    "Die langsamste kam": zeiten.length ? dauer(Math.max(...zeiten)) : "–",
  };
  $("werte").replaceChildren(...Object.entries(werte).flatMap(([k, v]) => [element("dt", k), element("dd", v)]));
}

let laeuft = null, nochmal = false;
function zeige() {   // nie zweimal zugleich: eine Meldung kann mitten hinein kommen
  if (laeuft) { nochmal = true; return laeuft; }
  return laeuft = (async () => {
    do {
      nochmal = false;
      const nachlesen = angezeigte().catch(() => {});   // die Liste geht auch ohne: höchstens anderthalb Sekunden warten
      await Promise.race([nachlesen, new Promise(ja => setTimeout(ja, 1500))]);
      jetzt = await zustand();
      mitgabe = jetzt === "verbinden" ? await anmeldung() : "";   // schon hier: Safari kopiert nur gleich nach dem Tippen
      for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== jetzt;
      $("ohne-web").hidden = APP;
      $("ohne-app").hidden = !APP;
      $("wartet").hidden = !await speicher.hol("uebergeben");
      $("frei-web").hidden = APP;
      $("frei-app").hidden = !APP;
      if (zugang) $("ziel").textContent = ziel().replace("http://", "");
      $("nach-hause").href = (zugang ? zugang.z : "http://holitherm.local") + "/";
      $("technik").hidden = jetzt === "ohne" && !APP || jetzt === "home";
      $("ausschalten").hidden = !abo;
      await technik(await liste());
    } while (nochmal);
  })().catch(f => fehler(`Hier hat etwas nicht geklappt: ${f.message || f.name}`)).finally(() => { laeuft = null; });
}

function fehler(text) {
  $("fehler").hidden = !text;
  $("fehler").textContent = text;
}

async function kopieren(knopf, text) {
  const vorher = knopf.textContent;
  try {
    await navigator.clipboard.writeText(text);
    knopf.textContent = "Kopiert";
    setTimeout(() => { knopf.textContent = vorher; }, 2500);
  } catch (f) { prompt("Bitte alles markieren und kopieren:", text); }
}

/* ----------------------------------------------------------------------------------------------------------- los */
$("einschalten").onclick = einschalten;
$("verbinde").onclick = verbinden;
$("neu-laden").onclick = $("nochmal").onclick = () => location.reload();
$("code-kopieren").onclick = () => kopieren($("code-kopieren"), `${HIER}#${new URLSearchParams(zugang)}`);
$("anmeldung-kopieren").onclick = () => kopieren($("anmeldung-kopieren"), mitgabe);
$("ist-da").onclick = async () => {
  await speicher.setz("angemeldet", {...await speicher.hol("angemeldet"), bestaetigt: true});
  await zeige();
};
$("code-einfuegen").onclick = async () => {
  const x = ausText($("code").value);
  $("code-fehler").hidden = !!x;
  if (!x) return;
  zugang = x;
  await speicher.setz("zugang", x);
  await speicher.setz("wege", {...await speicher.hol("wege"), hand: true});
  try { await binnen(15, melderHolen()); } catch (f) { fehler(`Hier hat etwas nicht geklappt: ${f.message || f.name}`); }
  await zeige();
};
$("alle-bestaetigen")?.addEventListener("click", () => bestaetige(offene, $("liste").children));   // nur, was zu sehen war
$("ausschalten").onclick = async () => {
  if (!abo || !confirm("Dann kommen auf diesem Handy keine Meldungen mehr an. Ausschalten?")) return;
  await abo.unsubscribe();
  await zeige();
};
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") zeige(); });
addEventListener("pageshow", e => { if (e.persisted) zeige(); });
setInterval(() => { if (["verbinden", "stumm"].includes(jetzt) && document.visibilityState === "visible") zeige(); }, 4000);

(async () => {
  try {
    await zugangHolen();
    if ("serviceWorker" in navigator) navigator.serviceWorker.addEventListener("message", () => zeige());
    await binnen(15, melderHolen());
  } catch (f) { fehler(`Hier hat etwas nicht geklappt: ${f.message || f.name}`); }
  await zeige();
})();
