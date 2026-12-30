"use strict";
/* Das Gedächtnis der Seite: liegt nur auf diesem Handy (IndexedDB). Seite (handy.js) und Empfänger (sw.js) teilen es sich. */
const speicher = (() => {
  const HOECHSTENS = 200;   // so viele Meldungen bleiben in der Liste
  let offen = null;
  const auf = () => offen ||= new Promise((ja, nein) => {
    const r = indexedDB.open("holitherm-handy", 1);
    r.onupgradeneeded = () => {
      r.result.createObjectStore("werte");
      r.result.createObjectStore("meldungen", {keyPath: "um"});   // wann HoLiTherm sie geschickt hat
    };
    r.onsuccess = () => { r.result.onclose = () => { offen = null; }; ja(r.result); };
    r.onerror = () => nein(r.error);
  });

  async function tu(laden, art, was, nochmal = true) {
    try {
      const db = await auf();
      return await new Promise((ja, nein) => {
        const t = db.transaction(laden, art);
        const r = was(t.objectStore(laden));
        t.oncomplete = () => ja(r ? r.result : undefined);
        t.onabort = t.onerror = () => nein(t.error || new Error("Der Speicher antwortet nicht."));
      });
    } catch (f) {
      offen = null;   // iOS trennt die Verbindung zum Speicher manchmal: einmal neu öffnen
      if (nochmal) return tu(laden, art, was, false);
      throw f;
    }
  }

  return {
    hol: k => tu("werte", "readonly", s => s.get(k)),
    setz: (k, v) => tu("werte", "readwrite", s => s.put(v, k)),
    zaehle: k => tu("werte", "readwrite", s => {   // eins mehr, auch wenn zwei Meldungen zugleich kommen
      const r = s.get(k);
      r.onsuccess = () => s.put((r.result || 0) + 1, k);
      return r;
    }).then(n => (n || 0) + 1),
    merke: m => tu("meldungen", "readwrite", s => {
      s.put(m);
      const r = s.getAllKeys();   // die ältesten zuerst
      r.onsuccess = () => { for (const k of r.result.slice(0, -HOECHSTENS)) s.delete(k); };
    }),
    meldungen: () => tu("meldungen", "readonly", s => s.getAll()),
  };
})();
