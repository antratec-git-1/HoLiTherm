"use strict";
/* Empfängt die Meldungen, auch wenn HoLiTherm nicht offen ist: zeigt sie an, merkt sie für die Liste und zählt am Symbol. */
importScripts("speicher.js");
const SCHALE = "handy-schale-1";
const DATEIEN = ["./", "stil.css", "speicher.js", "handy.js", "manifest.json", "symbol-180.png", "schrift.woff2"];

self.addEventListener("install", e => e.waitUntil((async () => {
  const c = await caches.open(SCHALE);
  await Promise.allSettled(DATEIEN.map(d => c.add(new Request(d, {cache: "reload"}))));
  await self.skipWaiting();
})()));

self.addEventListener("activate", e => e.waitUntil((async () => {
  for (const n of await caches.keys()) if (n.startsWith("handy-schale-") && n !== SCHALE) await caches.delete(n);
  await self.clients.claim();
})()));

/* erst das Netz, sonst die gemerkte Fassung: so geht die Liste auch auf, wenn holitherm.de nicht oder nur langsam antwortet.
   Immer nachfragen („no-cache“), auch falls der Server das einmal nicht verlangt: Eine alte Fassung bliebe sonst tagelang. */
const GEDULD = 2500;
let gleich = 0;   // bis dahin sofort die gemerkte Fassung: eben hat holitherm.de nicht geantwortet
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== self.location.origin) return;
  const gemerkt = caches.open(SCHALE).then(async c => await c.match(e.request, {ignoreSearch: true})
                                                       || (e.request.mode === "navigate" ? c.match("./") : undefined));
  const netz = fetch(e.request, {cache: "no-cache"}).then(async r => {
    if (r.ok && !r.redirected) await caches.open(SCHALE).then(c => c.put(e.request, r.clone())).catch(() => {});
    return r;
  });
  e.waitUntil(netz.catch(() => {}));   // auch wenn die Antwort zu spät kommt: fürs nächste Mal ist sie gemerkt
  e.respondWith((async () => {
    const alt = await gemerkt;
    if (!alt) return netz;
    if (Date.now() < gleich) return alt;
    const frisch = netz.then(r => r.ok ? r : alt, () => alt);
    return Promise.race([frisch, new Promise(ja => setTimeout(() => { gleich = Date.now() + 15000; ja(alt); }, GEDULD))]);
  })());
});

self.addEventListener("push", e => e.waitUntil((async () => {
  const da = Date.now();
  let roh = {};
  try { roh = e.data ? e.data.json() : {}; } catch (f) { /* keine von uns: unten steht dann nur der Name */ }
  const n = roh.notification || {};
  const vor = e.notification || {};   // ab iOS 18.4 zeigt das iPhone die Meldung selbst an, e.data ist dann leer
  const titel = n.title || vor.title || "HoLiTherm", text = n.body || vor.body || "", daten = n.data || vor.data || {};
  const zeigen = e.notification ? Promise.resolve() : self.registration.showNotification(titel, {
    body: text, lang: "de", dir: "ltr", icon: "symbol-180.png", tag: n.tag || `da-${da}`, data: {...daten, titel, text}});
  const merken = (async () => {   // klappt das nicht (Handy gesperrt), ist die Meldung trotzdem zu sehen
    if (daten.um) await speicher.merke({um: daten.um, nr: daten.nr, titel, text, da});
    await speicher.setz("letzte", da);
    const neue = await speicher.zaehle("ungelesen");   // nicht auf die Zahl warten: Safari meldet hier nie „fertig“
    if (self.navigator.setAppBadge) self.navigator.setAppBadge(neue).catch(() => {});
    for (const c of await self.clients.matchAll({type: "window", includeUncontrolled: true})) c.postMessage("neu");
  })().catch(() => {});
  await Promise.allSettled([zeigen, merken]);
  await zeigen;
})()));

self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil((async () => {
    for (const c of await self.clients.matchAll({type: "window", includeUncontrolled: true}))
      if (c.url.startsWith(self.registration.scope)) return c.focus();
    return self.clients.openWindow(self.registration.scope);
  })());
});

self.addEventListener("pushsubscriptionchange", e => e.waitUntil(speicher.setz("gewechselt", Date.now()).catch(() => {})));
