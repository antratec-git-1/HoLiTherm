# HoLiTherm – Licht und Heizung steuern, Strom im Blick

<img src="web/logo.jpg" width="300" alt="HoLiTherm-Logo: Licht, Heizung, Power">

Kleine Web-App, die Licht und Heizung direkt im Heimnetz steuert und zeigt, wie viel Strom die Geräte verbrauchen:
Thermotec-Elektroheizungen mit **FlexiSmart-Pro-Regler**, Heizkörper-Thermostate, Raumfühler, Lampen, Schalter,
Bewegungsmelder und Steckdosen mit Strommessung – ohne Cloud, ohne Konto, ohne Zusatzpakete (nur
Python-Standardbibliothek). Ab 0.5.25 zeigt sie auch das Livebild von [Kameras](#kameras), ab 0.5.43 sagt sie, wenn
Post im [Briefkasten](#briefkasten) ist, ab 0.5.45 auf Wunsch auch [auf dem Handy](#meldungen-aufs-handy). Nur die
freiwillige [Fernwartung](#fernwartung-tailscale) nutzt Tailscale, die freiwilligen Meldungen aufs Handy stellen Apple
oder Google zu (verschlüsselt), und die [Zigbee-Thermostate](#zigbee-thermostate-in-arbeit) (in Arbeit),
[Matter-Geräte](#matter-geräte) (in Arbeit) und Kameras brauchen Zusatzprogramme, die die App auf Knopfdruck
installiert.

Inoffizielles Projekt – kein Produkt von Thermotec, SONOFF, Shelly, IKEA, Philips Hue, Raspberry Pi oder anderen
Herstellern, deren Geräte es nutzt, und von keinem dieser Hersteller unterstützt. Die genannten Marken gehören ihren
Inhabern.

Bis Version 0.4.25 hieß das Projekt FlowThermPi, auf dem Pi hieß bis 0.4.28 noch alles `flowthermpi`. Ab 0.4.29
heißt auch dort alles `holitherm` – ein älterer Pi zieht beim nächsten Update von selbst um
([Umzug von FlowThermPi](#umzug-von-flowthermpi)). Die alte Adresse auf GitHub leitet auf die neue weiter.

## Startbild: das Wichtigste auf einen Blick

Ab 0.5.32 geht HoLiTherm mit dem **Startbild** auf, noch vor den vier großen Tabs: ein Bedienfeld mit dunklen Karten auf
farbigem Grund, gemacht für ein Tablet an der Wand, genauso gut auf dem Handy. Alles darauf geht ohne PIN:

- **Uhr, Wärme im Haus und immer eine Meldung:** grün, was gut läuft („Alle 14 Geräte antworten“, „Die Waschmaschine ist
  fertig“, ab 0.5.43 [„Post ist da“](#briefkasten)), gelb, was bald jemand tun sollte („Batterie fast leer“, „Fenster
  offen“, ab 0.5.37 „Kühler als eingestellt“), rot, was nicht geht („Keine Antwort“, „Keine Verbindung“, ab 0.5.37 „Wird
  nicht wärmer“). Was jemand gesehen haben sollte, bleibt mit **OK** stehen, bis es jemand antippt; „(1 von 3)“ sagt,
  dass noch mehr wartet. Sind Wäsche und Post zugleich da, steht ab 0.5.43 das Neueste vorne. Sonst wechseln sich die
  ruhigen Meldungen ab. „Keine Antwort“ steht da, wenn eine Heizung oder ein Thermostat seit fünf Minuten nicht
  antwortet – nach **OK** für dieses Gerät erst wieder, wenn es sich inzwischen gemeldet hatte. Eine Heizung, die
  [inaktiv](#funktionen-der-einrichtung) ist (ab 0.5.39), zählt hier nicht mit. Was die beiden Meldungen zur Wärme
  heißen, steht unter [Wird es nicht warm?](#wird-es-nicht-warm).
- **Alle Lampen:** Ein Tipp auf die Birnen schaltet alle Lampen an oder aus. Am Ring darum werden die Lampen, die an
  sind, zusammen heller und dunkler. Darunter steht jede Lampe mit Knopf und Schieber (bei vielen: Pfeile zum Blättern,
  auf dem Handy „6 weitere Lampen“), dazu vier Tasten: **Hell** (100 %, neutrales Licht), **Abend** (35 %, warm),
  **Essen** (65 %, warm) und **Schlafen** (alle aus). Jede Lampe macht davon, was sie kann; eine ohne Strom wird
  ausgelassen.
- **Heizung:** Der Ring zeigt, was eingestellt ist, der kleine Strich, wie warm es ist. Ziehen am Griff oder **−** und
  **+** (halbe Grade) stellen die Temperatur ein – im Plan-Betrieb bis zum nächsten Planwechsel. Darunter **Aus** (mit
  Rückfrage), **Nach Plan** (ohne Heizplan: **An**) und **Volle Kraft** (30 Minuten, danach geht es von selbst zurück).
  ‹ › oder ein Tipp auf einen Raum wechselt den Raum.
- **Kurve:** die letzten 24 Stunden, die Wärme im gewählten Raum oder mit dem runden Knopf der Strom aller Steckdosen
  mit Strommessung.
- **Räume:** jeder mit Zeichen, Temperatur und großen Tasten für das Licht und die Heizung (die Flamme ist „volle
  Kraft“, ein zweiter Tipp beendet sie); Schilder sagen „Fenster offen“, „keine Antwort“ oder dass eine Batterie bald
  leer ist. Eine Steckdose sagt beim Antippen, was sie gerade braucht – schalten lässt sie sich hier nicht.
- **Kamera:** mit eingeschaltetem **Vorschaubild** läuft das Livebild auf der Karte, sonst öffnet es ein Tipp. Bei
  mehreren [Kameras](#kameras) blättert der Pfeil. Über die Fernhilfe kommt nie ein Bild.
- **Die vier Tabs** stehen ganz oben, auf dem Handy unten. Zurück zum Startbild führt ein Tipp auf „HoLiTherm“ ganz oben
  auf jeder Seite.

Was es im Haushalt nicht gibt – Lampen, eine Kamera, Steckdosen mit Strommessung –, fehlt einfach. Quer hat ein Tablet
drei Spalten, hochkant zwei, auf dem Handy steht alles untereinander. Nachts wird der Grund dunkler, und nach zehn
Minuten ohne Berührung bewegt sich nichts mehr; was da steht, bleibt trotzdem aktuell. Dass der Bildschirm eines Tablets
an der Wand an bleibt, stellt man am Tablet ein.

**Einstellen** (für alle, mit PIN): Unter *Einrichtung › System › Aussehen* lässt sich das Startbild ausschalten – dann
geht die App wie bis 0.5.31 mit *Haustechnik* auf – und seine Farbe wählen: **Türkis**, **Blau**, **Abendrot** oder
**Grau**. Das Zeichen eines Raums errät die App aus seinem Namen (Bad, Keller, Diele …); unter *Räume › Bearbeiten* kann
man eines von 13 aussuchen.

**Schnittstelle:** in `GET /api/state` stehen `start` (`on`, `color`), je Raum `icon` und je Heizung `silent`.
`PUT /api/start` mit `{"on": false}` oder `{"color": "blau"}` (`tuerkis`, `blau`, `abendrot`, `grau`; Einrichtung,
`data.json`: `settings.start`), `icon` bei `POST /api/rooms` und `PATCH /api/rooms/<id>`. Ohne PIN:
`POST /api/lights/all` mit genau einem von `on`, `scene` (`hell`, `abend`, `essen`, `schlafen`) und `brightness` (1 bis
100), `GET /api/power/curve` (Watt je Viertelstunde) und `POST /api/heaters/<id>/silent-ok`.

**Geprüft** am 25.12.2026 nur mit simulierten Geräten, in Chromium und in Safaris Technik (WebKit), dort von 320 bis
1920 Pixeln Breite. **Noch nicht geprüft:** ein echtes Tablet oder Handy, echte Lampen und ob ein echtes
SONOFF-Thermostat mit „Volle Kraft“ auch heizt, wenn es vorher aus war.

## Vier große Tabs: Haustechnik, Video, Verbrauch, Einrichtung

Ab 0.5.29 stehen oben auf jeder Seite vier große Tabs, jeder mit Symbol und Wort:

- **Haustechnik** – Heizung, Licht und Steckdosen, Raum für Raum (bis 0.5.28: Startseite). Damit ging die App bis
  0.5.31 auf, jetzt nur noch, wenn das [Startbild](#startbild-das-wichtigste-auf-einen-blick) ausgeschaltet ist.
- **Video** – das Livebild der [Kameras](#kameras).
- **Verbrauch** – was jedes Gerät an einer Steckdose mit Strommessung braucht und kostet, siehe
  [Strom](#strom-was-jedes-gerät-braucht). Wasser und Gas kommen nicht vor: Dafür hat die App noch keinen Zähler.
- **Einrichtung** – Räume, Heizpläne, Geräte, Verbindungen und System (Update, Sicherung, Protokoll, Aussehen, Über);
  mit PIN, wenn eine festgelegt ist.

Die ersten drei kann jeder benutzen, der HoLiTherm öffnet, ohne PIN. Ein Tipp auf den offenen Tab führt an den Anfang
der Seite, und nach dem Neuladen ist derselbe Tab wieder offen. Wartet unter *Haustechnik* ein Hinweis (etwa „Die
Waschmaschine ist fertig“), steht in den anderen Tabs eine kleine Zahl daran.

### Haustechnik

Gedacht für Menschen, die einfach nur heizen möchten: eine große Kachel pro Raum mit der Raumtemperatur, großen Knöpfen
**kälter / wärmer** und dem Zustand in Worten, z. B. „Nach Plan: 21 °C bis 22 Uhr, danach 17 °C“.

- **wärmer / kälter** im Plan-Betrieb gilt wie an der Heizung selbst nur **bis zum nächsten
  Planwechsel** („Bis 22 Uhr auf 22 °C gestellt, danach wieder nach Plan.“), sonst dauerhaft.
- **Ausschalten** (mit Rückfrage) = nur noch Frostschutz. **Einschalten** stellt wieder her, was
  vorher lief: Heizplan bzw. die vorherige Temperatur; ohne beides 20 °C bzw. der Plan des Raums.
- **Wieder nach Plan** erscheint, wenn ein Raum fest eingestellt ist, aber einen Heizplan hat.
- Hinweise wie „Fenster offen – die Heizung macht eine Pause“ oder „Keine Verbindung zur Heizung“, ab 0.5.37 auch, wenn
  es in einem Raum [nicht warm wird](#wird-es-nicht-warm).
- **Aussehen:** ruhige, weiße Kacheln; die Zahl der Raumtemperatur ist ab 18 °C warm gefärbt, darunter kühl, und
  ausgeschaltete Räume sind grau. Ab 0.5.22 gibt es dafür sieben [Farbschemas](#aussehen-farbschemas) – auch eines, in
  dem die ganze Kachel die Wärme des Raums zeigt. Oben rechts steht ein Schild: „heizt“, „volle Kraft“, „Fenster offen“,
  „aus“ oder „Urlaub“. Solange die Heizung heizt, läuft unten auf der Kachel eine sanfte Wärmewelle (sie steht still,
  wenn das Gerät „Bewegung reduzieren“ eingestellt hat). Nach **wärmer / kälter** steht unter der Zahl „wird gesendet
  …“, dann kurz „✓ gesendet“. Steht das Gerät auf dunkel, wird auch die Seite dunkel. Die Schrift ist [Atkinson
  Hyperlegible Next](https://github.com/googlefonts/atkinson-hyperlegible-next), gemacht für schwache Augen; sie liegt
  in der App, nichts wird aus dem Internet geladen.
- **Raumtemperatur und Geräte** (ab 0.4.11): Die große Zahl („im Raum“) kommt vom [Fühler](#raumfühler-shelly-pill)
  des Raums, wenn er in den letzten 15 Minuten gemessen hat (bei mehreren Fühlern ihr Mittel); sonst ist sie das
  Mittel der erreichbaren Heizungen. Hat der Raum mehr als ein Gerät, steht unten auf der Kachel eine kleine Liste mit
  **Ist** und **Soll** jedes Geräts: Heizungen, Thermostate und Fühler (beim DHT22 mit Luftfeuchte). Ausgeschaltete
  Geräte haben „aus“, Fühler kein Soll. Ein Fühler ohne frischen Messwert fehlt in der Liste. Ab 0.4.12 steht vor
  jedem Gerät ein Symbol (Heizkörper oder Thermometer) und unter jeder Heizung, wie weit sie vom Fühler abweicht, etwa
  „+1,2 °C zum Fühler“ – gelb, wenn es mehr als ±0,5 °C sind.
- **Verlauf** (ab 0.4.13): Unten auf jeder Kachel steht, wie lange der Raum heute geheizt hat, etwa „Heute 2 Std.
  10 Min. geheizt“. Ein Tipp darauf öffnet den **Verlauf** des Tages: die Raumtemperatur als Linie, das Eingestellte
  gestrichelt, darunter warme Balken, wann geheizt wurde, blau „Fenster offen“ und schraffiert, wo es keine Werte
  gibt. Mit ‹ › geht es zu den Tagen davor; ein Tipp auf die Kurve zeigt die Werte dieser fünf Minuten, „Stunde für
  Stunde“ dasselbe als Tabelle. Strom und Kosten („etwa 0,90 €“) stehen nur dabei, wenn sie unter *Verbrauch*
  eingeschaltet sind – siehe [Verlauf und Kosten](#verlauf-und-kosten).
- **Strom heute** (ab 0.4.19, nur wenn unter *Verbrauch* eingeschaltet – ab Werk aus): unter den Kacheln eine Zeile
  „Strom heute 4,2 kWh · etwa 1,30 € · gemessen an 3 Steckdosen“ – was alle
  [Steckdosen mit Strommessung](#strom-was-jedes-gerät-braucht) heute gezählt haben.
- **Steckdosen auf den Kacheln** (ab 0.4.20): Unten auf jeder Raum-Kachel stehen ihre Steckdosen mit Strommessung –
  Name, was daran hängt, und „an“, „aus“ oder „keine Verbindung“. Zum Raum gehört eine Steckdose, wenn ihre Heizung im
  Raum hängt oder sie dem Raum zugeordnet ist (*Geräte › Steckdosen*). Ein Raum ohne Heizung, aber mit Steckdose (etwa
  der Keller mit der Waschmaschine) bekommt eine eigene Kachel. Mit dem Schalter „Strom der Steckdosen auch unter
  „Haustechnik“ zeigen“ (unter *Verbrauch*, ab Werk aus) steht darunter „jetzt 240 W · heute 0,8 kWh“, bei
  Waschmaschine und Trockner „läuft“ und „seit 23 Min.“.
- **„Fertig“** (ab 0.4.20): Ist die Waschmaschine oder der Trockner fertig, steht oben „Die Waschmaschine ist fertig –
  seit 10:42.“ mit **OK** (ohne PIN). Siehe [Wäschen und Trockengänge](#wäschen-und-trockengänge).
- **Licht** (ab 0.4.21): Hat ein Raum [Zigbee-Lampen](#licht-zigbee-lampen), steht unten auf seiner Kachel „Licht“
  mit einem großen Knopf **Licht einschalten** bzw. **Licht ausschalten** für alle Lampen des Raums. Ist es an,
  stehen darunter **dunkler** und **heller** mit der Helligkeit, etwa „60 %“ – in Schritten von 10 %, nie unter 10 %:
  ganz aus geht nur mit „Licht ausschalten“. Bei mehreren Lampen steht jede darunter mit „an · 60 %“ oder „aus“ und
  ihrem eigenen Knopf. Ein Raum ohne Heizung, aber mit Lampe (etwa der Flur) bekommt eine eigene Kachel. Antwortet
  eine Lampe nicht, steht dort „… antwortet nicht. Ist der Lichtschalter an der Wand an?“. Alles ohne PIN.
  **Einstellen ›** (ab 0.4.22) öffnet ein Fenster mit jeder Lampe des Raums für sich: an und aus, **Helligkeit**,
  **Lichtfarbe** von Kerzenlicht bis Tageslicht und bei Farblampen **Farbe** – nur, was die Lampe kann. Siehe
  [Einstellen je Lampe](#licht-zigbee-lampen). Ab 0.4.23 schalten auch [Funk-Schalter](#licht-schalter) das Licht
  eines Raums; ist die Batterie eines Schalters fast leer, steht oben „Die Batterie im Schalter „Flur“ ist fast leer
  (12 %) – bitte bald wechseln.“ mit **OK** (ohne PIN). Ab 0.4.24 schaltet auch ein
  [Bewegungsmelder](#licht-bewegungsmelder) das Licht.
- **Kacheln zum Aufklappen** (ab 0.4.24): Ein Tipp auf den Namen eines Raums klappt seine Kachel zu oder auf.
  Zugeklappt zeigt sie den Namen, die Temperatur und eine Zeile mit kleinen Schildern, etwa „Soll 21 °C“, „heizt“,
  „Licht an“, „Bewegung vor 5 Min.“; Warnungen wie „Fenster offen“, „Steckdose aus“ oder „Batterie bald wechseln“
  stehen gelb, „keine Verbindung“ rot. Bei bis zu zwei Kacheln sind sie anfangs offen, bei mehr zu; jedes Handy merkt
  sich, was dort auf- und zugeklappt ist. Ab drei Kacheln steht darüber **Alle aufklappen** bzw. **Alle zuklappen**.
- **Bewegung** (ab 0.4.24): Hat ein Raum einen [Bewegungsmelder](#licht-bewegungsmelder), steht auf seiner Kachel
  „Bewegung gerade“ oder „Bewegung vor 5 Min.“ und beim Licht „An durch Bewegung · aus um 21:45 Uhr“ oder „Geht bei
  Bewegung an“. Ist die Batterie eines Melders fast leer, steht oben „Die Batterie im Bewegungsmelder „Flur“ ist fast
  leer (12 %) – bitte bald wechseln.“ mit **OK**.
- **Post ist da** (ab 0.5.43): Geht die Klappe des [Briefkastens](#briefkasten) auf, steht oben „Post ist da – seit
  10:42.“ mit **Geleert** – für alle, ohne PIN.
- **Steckdose aus** (ab 0.4.14): Hängt eine AeroFlow an einer Steckdose mit Strommessung
  ([Zigbee](#zigbee-steckdosen-mit-strommessung) oder [WLAN](#wlan-steckdosen-mit-strommessung)) und hat jemand die
  Steckdose an ihrer Taste ausgeschaltet, sagt die Kachel „Die Steckdose ist aus – die Heizung hat
  keinen Strom.“ **Steckdose einschalten** schaltet sie wieder ein (ohne PIN). Ausschalten lässt sie sich nur in der
  Einrichtung (ab 0.4.18, *Geräte › Steckdosen* › **Schalten**, zum Testen).
- **Fernhilfe erlauben** (ganz unten, wenn die [Fernwartung](#fernwartung-tailscale) eingerichtet ist): Dann lässt
  sich die App zwei Stunden lang aus der Ferne öffnen, oben steht „Fernhilfe ist an – bis 16:30 Uhr“ mit **Beenden**.
- **Protokoll speichern** (ganz unten, klein, ohne PIN): Klappt etwas nicht, speichern die Bewohner damit eine Datei
  und schicken sie dem Helfer – auf Wunsch mit vorbereiteter E-Mail. Siehe [Protokoll](#protokoll-wenn-etwas-schiefgeht).

### Video

Für jede [Kamera](#kameras) eine Karte mit ihrem Namen und ihrem Raum, auch für eine ohne Raum. Ein Tipp darauf zeigt
das Livebild groß, und beim Schließen geht es wieder aus. Ab 0.5.31 hat jede Karte den Schalter **Vorschaubild**: Ist er
an, läuft das Livebild ohne Antippen gleich klein auf der Karte, solange *Video* offen ist. Ohne PIN – aber nur zu
Hause, nie über die Fernhilfe. Bis 0.5.28 standen die Kameras unten auf den Kacheln der Räume.

### Verbrauch

Tag, Woche oder Monat: oben, was alle Steckdosen mit Strommessung zusammen gemessen haben, darunter jedes Gerät, die
Wäschen und Trockengänge und die Bereitschaft (Standby) – siehe [Strom](#strom-was-jedes-gerät-braucht). Ansehen kann
das jeder. **Strompreis und Leistung einstellen …** ganz unten braucht die PIN; nach dem Speichern oder Schließen ist
sie wieder nötig.

### Einrichtung

Heizungen, Räume, Heizpläne, Kalibrierung, Uhren – alles Folgende. Mit **PIN festlegen** (4–8 Ziffern) wird sie
geschützt; die drei anderen Tabs bleiben ohne PIN offen. Ein Tipp auf einen von ihnen verlässt die Einrichtung und
sperrt sie wieder (bis 0.5.28 gab es dafür den Knopf „Fertig“); ist etwas noch nicht gespeichert, fragt die App vorher.
Nach 10 Minuten ohne Bedienung sperrt sie sich selbst (nicht, solange ein Formular offen ist). Nach 5 falschen PINs
wartet die App 1 Minute, danach jeweils doppelt so lange. Die PIN liegt nur als gesalzener Hash in `data/data.json`.
**PIN vergessen?** App stoppen, `python3 run.py --reset-pin`, App starten.

## Funktionen der Einrichtung

- **Räume:** Heizungen zu Räumen zusammenfassen und gemeinsam steuern
  (Solltemperatur, Manuell / Automatik / Boost / Aus). Ab 0.4.25 ist der Tab „Räume“ eine **Liste**: je Raum Name,
  Temperatur und kleine Schilder – was er hat („2 Heizungen“, „Fühler“, „1 Steckdose“, „Licht · 2 Lampen“,
  „1 Schalter“, „Bewegungsmelder“) und was nachzusehen ist („keine Verbindung“ rot, „Batterie bald wechseln“ gelb).
  Ganz unten „Ohne Raum“ mit den Geräten, die noch keinen haben; oben **+ Raum**. Ein Tipp öffnet die
  **Raum-Ansicht** mit allem, was zum Raum gehört:
  - oben „‹ Alle Räume“ (auch die Zurück-Taste des Handys führt zur Liste), der Name mit **Bearbeiten** (Name, Farbe,
    ab 0.5.32 das Zeichen für das Startbild, die Heizungen des Raums ankreuzen – eine Heizung aus einem anderen Raum
    wechselt dabei), ab 0.5.44 daneben **Löschen** (mit Rückfrage; seine Geräte bleiben und stehen dann unter „Ohne
    Raum“), und **+ Gerät hinzufügen**: Bei „Wohin?“ ist der Raum schon gewählt, nach „Fertig“ geht es zurück in den
    Raum;
  - die Abschnitte **Heizen**, **Raumfühler**, **Steckdosen**, **Licht** und (ab 0.5.25) **Kameras** – jeder mit seiner
    Anzahl, nur wenn der Raum so ein Gerät hat, und zum Zuklappen (das Handy merkt es sich). Darin stehen dieselben
    Karten wie unter *Geräte*;
  - unter Heizen: Solltemperatur, Modus, Heizplan mit **Senden**, die Liste der Geräte mit **Ist** und **Soll**
    (Heizungen und Thermostate mit Hinweisen wie Automatik, Boost, „Fenster offen“ oder „Batterie schwach“ und der
    Abweichung zum Fühler, dann die Fühler mit ihrer letzten Messung) und **Verlauf**. Ab 0.5.13 öffnet ein Tipp auf
    den Namen einer Heizung oder eines Thermostats in dieser Liste seinen eigenen Verlauf mit allen Schritten (siehe
    [Verlauf und Kosten](#verlauf-und-kosten)). Die große „Raumtemperatur“
    kommt wie unter *Haustechnik* vom Fühler, wenn er frisch gemessen hat. Kommt eine Heizung neu in einen Raum, steht
    da, dass der Heizplan noch gesendet werden muss;
  - unter Licht: Lampen, Schalter, Bewegungsmelder und „Licht bei Bewegung“.

  Wählt man an einem Gerät einen anderen Raum, verschwindet es aus der Ansicht, und eine Meldung sagt, wo es jetzt
  ist. Ein Raum ohne Heizung bekommt keine Heizknöpfe. Der Tab *Geräte* bleibt: alle Geräte nach Art – ab 0.5.0 in
  den Reitern **Heizungen**, **Sensoren** (Raumfühler, Bewegungsmelder und ab 0.5.43 der
  [Briefkasten](#briefkasten)), **Steckdosen**, **Licht** (nur die Lampen)
  und **Schalter**, ab 0.5.25 auch **Kameras**. Bis 0.4.30 standen Schalter und Bewegungsmelder unter „Licht“. Nur in
  der Raum-Ansicht steht alles Licht zusammen.
- **Farbe je Raum** (ab 0.4.25): unter **Bearbeiten** eine von 24 Farben oder mit **Eigene Farbe …** jede andere. Sie
  steht als Streifen in der Raumliste, als Punkt vor dem Namen in der Raum-Ansicht und als schmaler Streifen links an
  der Kachel des Raums unter *Haustechnik*. Ab Werk hat kein Raum eine Farbe (`data.json`: `rooms.<id>.color`;
  Schnittstelle: `color` bei `POST /api/rooms` und `PATCH /api/rooms/<id>`, `"#rrggbb"` oder `null`).
- **Strom und Kosten** (ab 0.4.13, ab 0.5.29 nicht mehr in der Einrichtung, sondern ganz unten unter *Verbrauch*:
  **Strompreis und Leistung einstellen …**, mit PIN): einen Strompreis für den Haushalt (ct/kWh) und die Leistung jeder
  AeroFlow in Watt eintragen (steht auf dem Typenschild); ein Schalter zeigt Strom und Kosten der Heizungen auch unter
  *Haustechnik* (ab Werk aus), ab 0.4.19 ein zweiter den Strom der Steckdosen (ab Werk aus; „Strom heute“, ab 0.4.20
  auch Watt und kWh an den Kacheln). Jeder Raum zeigt unter „Heizen“ „Heute … geheizt · etwa … kWh · … €“ und hat den
  Knopf **Verlauf**. Siehe [Verlauf und Kosten](#verlauf-und-kosten). Hängt eine AeroFlow an einer Steckdose mit
  Strommessung ([Zigbee](#zigbee-steckdosen-mit-strommessung) oder [WLAN](#wlan-steckdosen-mit-strommessung), ab
  0.4.14), steht hier, was sie misst, und **Übernehmen** trägt die beim Heizen gemessene Leistung ein. Welche Steckdose
  zu welcher Heizung gehört, wählt man ab 0.4.15 an der Steckdose (Tab „Geräte“ → „Steckdosen“).
- **Heizpläne:** in der App verwalten (bis zu 10 Zeitfenster pro Tag, Viertelstunden-Raster)
  und an die Heizungen eines Raums **senden**. Die Heizung führt den Plan im Modus
  „Automatik“ selbst aus – auch wenn die App aus ist. Ab 0.5.12 stellt **Senden** jede Heizung, die den Plan
  bekommen hat, auch gleich auf „Automatik“ – aus Manuell, Aus oder Boost, ohne Rückfrage (ein neues Thermostat
  stand auf Manuell und ließ den Plan liegen). Ab 0.5.39 gilt der Plan danach sofort, auch wo jemand die Temperatur von
  Hand verstellt hat: Ein SONOFF hielt sie vorher bis zum nächsten Wechsel, selbst mit einem neuen Plan (28.12.2026: auf
  26 °C gedreht, dann kam ein Plan mit 20 °C, und es heizte weiter auf 26 °C).
- **Alle Heizpläne senden** (ab 0.5.39, unter *Heizpläne* und, solange ein Raum auf seinen Plan wartet, auch unter
  *Räume*): Jeder Raum bekommt seinen Plan, alle gleichzeitig. Klappt es in einem nicht, bekommen ihn die anderen
  trotzdem. Was gerade aus ist, bekommt ihn auch, bleibt aber aus (**Senden** bei einem einzelnen Raum schaltet ein).
  Darunter steht unter **Zuletzt gesendet** jede Heizung mit Zeit und Ergebnis: Sie hat ihren Plan, hat ihn noch nicht,
  der Plan ist seitdem geändert, sie hat nicht geantwortet – oder sie ist inaktiv. Auch das Protokoll und der Verlauf
  jeder Heizung sagen es.
- **Inaktiv** (ab 0.5.39): für eine Heizung, die gerade niemand benutzt – ohne Strom, ein Thermostat in der Schublade.
  **Inaktiv setzen** steht unter *Geräte* bei jeder Heizung neben „Status“ und in der Liste „Zuletzt gesendet“ bei
  denen, die nicht antworten. Name, Raum und Einstellungen bleiben. Aber sie bekommt keinen Heizplan, keine Temperatur
  und keine Uhrzeit, die App regelt dort nichts von selbst und meldet nichts („Keine Antwort“, „Wird nicht wärmer“,
  Batterie). Ist sie noch an, fragt die App, ob sie sie vorher ausschalten soll; sonst läuft sie so weiter, wie sie
  eingestellt ist. **Wieder aktiv** nimmt es zurück, den Heizplan bekommt sie dann beim nächsten Senden. Schnittstelle
  (mit PIN): `POST /api/heaters/<id>/inactive` mit `{"on": true}` oder `false` (`"off": true`: vorher ausschalten) und
  `POST /api/plans/send`.
- **Kalibrieren** (Tab „Geräte“, je Heizung): Die App setzt die Temperatur-Korrektur der Heizung (±9,9 °C) so, dass sie
  danach die richtige Raumtemperatur anzeigt und danach regelt. Womit sie vergleicht, wählt man ab 0.5.36 unter
  „Vergleichen mit“: ein bestimmter **Raumfühler** – oben die im Raum der Heizung, darunter alle anderen, etwa einer,
  den man für ein paar Stunden dorthin legt – oder **Eigenes Thermometer**, dann trägt man die gemessene Temperatur ein.
  Beim Raumfühler steht dort, was er und die Heizung messen und welche Korrektur daraus wird. Verglichen wird das Mittel
  der letzten 30 Minuten; beim eigenen Thermometer mit dem aktuellen Wert der Heizung, solange die App noch keine 5
  Minuten läuft. „Korrektur auf 0 setzen“ nimmt sie zurück. Bei Thermostaten kann die App die Korrektur danach auch
  **laufend nachstellen**, siehe [Zigbee-Thermostate](#zigbee-thermostate-in-arbeit).
  Richtig messen: Thermometer oder Fühler in der Raummitte auf 1–1,3 m Höhe, nicht in der Sonne, Raum seit 1–2 Stunden
  auf Solltemperatur; ein Thermometer über 30–60 Minuten mehrmals ablesen und mitteln.
- **Der passende Moment** (ab 0.5.38): Nachts und beim Aufheizen misst eine Heizung ganz anders als am Tag – wer dann
  kalibriert, verstellt sie womöglich. Genau wird es nach einem Raumfühler erst, wenn drei Dinge zusammenkommen: Der
  Raum ist seit zweieinhalb Stunden warm, in der letzten Stunde wurde nichts umgestellt (auch kein Fenster offen, kein
  Boost, keine Absenkung, kein Ventil eingemessen), und der Heizkörper hat in dieser Stunde geheizt. Dafür gibt es ab
  0.5.41 zwei Knöpfe: **Jetzt kalibrieren** stellt die neue Korrektur immer sofort ein. Passt der Moment, ist es damit
  getan. Sonst ist sie nur vorläufig, und die App rechnet von selbst noch einmal nach, sobald es passt; bis dahin kann
  es im Raum etwas zu warm oder zu kühl sein. **Erst, wenn es passt** ändert nichts, bis es passt: Die App merkt es sich
  und kalibriert dann von selbst. Beides gilt auch nach einem Neustart. Ein Thermostat zeigt nach einer neuen Korrektur
  womöglich noch eine Weile die alte Temperatur; wer dann noch einmal drückt, verstellt es nicht doppelt. Bei der
  Heizung steht so lange, was die App noch vorhat, worauf sie wartet und wann es wohl soweit ist; unter „Kalibrieren“
  steht daneben der Knopf, der es beendet (**Vormerkung löschen** oder **Nicht mehr nachrechnen**). Ob der Raum warm
  ist, sagt ab 0.5.40 auch der Raumfühler, nach dem kalibriert wird: Zeigt ein Thermostat viel zu wenig, kommt es selbst
  nie auf seine Temperatur, und die App hätte vergeblich gewartet. Wird es vorher abgesenkt oder ausgeschaltet, nimmt
  sie die letzte halbe Stunde, in der bis auf die zweieinhalb Stunden alles passte, ebenso nach einem Tag. Einen Fühler
  aus einem anderen Raum legt man zuerst dorthin und drückt dann: Es zählt nur, was er danach misst. Hat es mit ihm
  einen Tag lang nicht gepasst, gibt die App auf und sagt es im Verlauf.
- **Raumfühler** (Tab „Geräte“ → „Sensoren“, bis 0.4.30 „Raumfühler“): Shelly Pills im Heimnetz suchen, ihre Fühler
  einem Raum zuweisen und einstellen, was in der Pill steckt (DS18B20 oder DHT22). Ab 0.5.0 geht auch ein Zigbee-Fühler
  mit Batterie für Temperatur und Luftfeuchte. Der Fühler zeigt seine Temperatur neben der der Heizungen seines Raums –
  so sieht man, ob eine Heizung kalibriert werden sollte. Ein **Kalibrierlauf** (zum Beispiel einen Tag lang) schlägt
  dann je Heizung die passende Korrektur vor. Siehe [Raumfühler: Shelly Pill](#raumfühler-shelly-pill) und
  [Raumfühler: Zigbee](#raumfühler-zigbee).
- **Steckdosen** (Tab „Geräte“ → „Steckdosen“, ab 0.4.14): alle Steckdosen mit Strommessung mit an/aus, Watt und „heute
  … kWh“; an jeder Steckdose wählt man, was an ihr hängt (**Angeschlossen**, ab 0.4.19), ihre Heizung (ab 0.4.15) oder –
  ohne Heizung – ihren Raum (ab 0.4.17) und kann sie löschen. Ab 0.4.18 benennt **Ändern …** beim Namen sie um, und
  **Schalten** schaltet sie zum Testen ein und aus. **Viertelstunden ansehen** zeigt ihren Strom je Viertelstunde, auch
  als Tabelle für Excel (ab 0.4.17, siehe [Strom der Steckdosen](#strom-der-steckdosen-in-viertelstunden)). Siehe
  [WLAN-Steckdosen](#wlan-steckdosen-mit-strommessung) und [Zigbee-Steckdosen](#zigbee-steckdosen-mit-strommessung).
- **Gerät hinzufügen** (Tab „Geräte“, ab 0.4.15): ein Knopf **+ Gerät hinzufügen** für Heizung, Thermostat, Raumfühler
  und Steckdose, in vier Schritten: *Was?* · *So geht's* (eine kurze Anleitung; die App sucht dabei selbst – im WLAN,
  über Zigbee oder bei einem Raumfühler und einer Steckdose in beidem) · *Gefunden* (**Übernehmen**; ein Zigbee-Gerät meldet sich von
  selbst) · *Wohin?* (der Raum, bei einer Steckdose ab 0.4.19 erst, was an ihr hängt, dann ihre Heizung oder – ohne
  Heizung – ihr Raum). Kommen in einer Suche mehrere Zigbee-Geräte dazu, fragt die App ab 0.5.15 bei jedem nach Name und
  Raum („1 von 2“) – bis 0.5.14 nur beim ersten, die anderen musste man danach einzeln suchen. Ab 0.5.17 lässt sich bei
  einem Zigbee-Gerät mit Batterie wählen, über welche Steckdose oder Lampe es funken soll (**Anlernen über**, siehe
  [Funknetz](#zigbee-funknetz-prüfen-und-gezielt-anlernen)). Eine AeroFlow lässt sich weiter von Hand mit
  Adresse und Token eintragen. Ab 0.5.20 steht dort auch **Matter-Gerät** – statt zu suchen, trägt man den Code des Geräts
  ein (siehe [Matter-Geräte](#matter-geräte)), und ab 0.5.25 **Kamera** – mit IP-Adresse, Benutzername und Passwort
  (siehe [Kameras](#kameras)). Jedes Gerät trägt das Schild „WLAN“, „Zigbee“ oder „Matter“; Raum, Heizung, Firmware und
  **Löschen** stehen direkt beim Gerät. Ab 0.5.44 steht **Löschen** bei jedem Gerät oben in seiner Karte – bei
  Heizungen, Thermostaten und Raumfühlern neben **Bearbeiten**, wo es vorher erst im Formular zu finden war –, und die
  App fragt immer nach, bevor sie etwas löscht.
- **Geräte-Liste filtern:** Im Tab „Geräte“ nach Raum filtern (Alle / je Raum / Nicht zugeordnet,
  jeweils mit Anzahl); die Auswahl merkt sich die App.
- **Heizplan aus Heizung auslesen** (Tab „Geräte“): liest alle drei Planplätze einer Heizung
  und übernimmt jeden belegten, noch unbekannten Plan als neuen Heizplan in die App (z. B. Pläne
  aus SmartHeat4U oder vom Display). Minutengenaue Zeiten bleiben erhalten; Duplikate werden
  erkannt. Funktioniert auch ohne Token.
- **Uhren:** werden automatisch gestellt (beim Start, bei > 1 min Abweichung, täglich 3 Uhr –
  deckt Sommer-/Winterzeit ab). Ohne Internet stellt der Regler sie nicht selbst um.
- **Verbindungen** (Tab, nur auf dem Raspberry Pi, ab 0.4.15): **Heimnetz**, **Zigbee-Funk** und **Fernwartung** an
  einem Ort – bis 0.4.14 waren das die drei Tabs „WLAN“, „Zigbee“ und „Fernwartung“. Ab 0.5.20 dazu **Matter**, ab
  0.5.25 **Kameras**, ab 0.5.28 ganz vorn **Netzwerk**.
- **Netzwerk** (ab 0.5.28): alle Geräte in einem Bild wie in der Übersicht eines Routers – wer über wen mit dem Pi
  spricht und wie gut, von 0 bis 10. Siehe [Netzwerk](#netzwerk-alle-geräte-in-einem-bild).
- **WLAN** („Verbindungen“ → „Heimnetz“): Netze in der Nähe suchen, mit Passwort verbinden, gespeicherte
  WLANs vergessen – siehe [WLAN einrichten](#wlan-einrichten).
- **Fernwartung** („Verbindungen“ → „Fernwartung“): den Pi mit Tailscale aus der Ferne erreichbar machen, um einem
  Haushalt zu helfen, ohne hinzufahren – von sich aus nur, solange die Bewohner es erlauben. Siehe
  [Fernwartung](#fernwartung-tailscale).
- **Zigbee** (in Arbeit): unter „Verbindungen“ → „Zigbee-Funk“ die Programme für SONOFF-Zigbee-Thermostate
  installieren, aktualisieren und entfernen und Zigbee mit einem Funkkanal einrichten; Thermostate unter „Geräte“
  anlernen und wieder löschen. Angelernte Thermostate sind Heizungen der App wie die AeroFlow: Raum, Temperatur,
  Ein/Aus, Boost, Heizplan, Kalibrierung, dazu vier Arten zu regeln (Ab Werk, Sanft, Stufen, Gleichmäßig) und neue
  Firmware per Knopf – siehe [Zigbee-Thermostate](#zigbee-thermostate-in-arbeit). Ab 0.5.17 findet **Funknetz prüfen**
  heraus, welches Gerät über welche Steckdose oder Lampe funkt und wo der Funk schwach ist (ab 0.5.28 unter „Netzwerk“).
  Siehe [Funknetz](#zigbee-funknetz-prüfen-und-gezielt-anlernen).
- **Matter** (ab 0.5.20, in Arbeit): unter „Verbindungen“ → „Matter“ das Matter-Programm einrichten, anhalten und
  entfernen, dazu der Thread-Stick und der Thread-Router; Steckdosen und Lampen mit Matter unter „Geräte“ anlernen – siehe
  [Matter-Geräte](#matter-geräte).
- **Kameras** (ab 0.5.25): unter „Verbindungen“ → „Kameras“ das Kamera-Programm einrichten, anhalten und entfernen;
  Kameras mit RTSP unter „Geräte“ hinzufügen, umbenennen, einem Raum zuordnen und wieder löschen – siehe
  [Kameras](#kameras).
- **System** (Tab, ab 0.5.30): alles, was HoLiTherm selbst betrifft. In 0.5.29 waren das die beiden Tabs „Protokoll und
  Update“ und „Über“, davor nur „Über“.
  - **Update:** nach Updates suchen und aktualisieren – siehe [Installation](#installation-auf-dem-raspberry-pi).
  - **Sicherung** (ab 0.5.34): jede Nacht von selbst, auf Knopfdruck, und zum Mitnehmen auf Handy oder PC; ab 0.5.35
    auch als Kopie auf einem USB-Stick am Pi und zum Zurückspielen – siehe [Sicherung](#sicherung).
  - **Handy** (ab 0.5.45): Handys anmelden, auf denen Hinweise wie „Post ist da“ aufploppen, auch unterwegs – siehe
    [Meldungen aufs Handy](#meldungen-aufs-handy).
  - **Protokoll:** die E-Mail-Adresse des Helfers eintragen, das ausführliche Protokoll für 24 Stunden einschalten,
    selbst ein Protokoll speichern – siehe [Protokoll](#protokoll-wenn-etwas-schiefgeht).
  - **Aussehen** (ab 0.5.22): eines von sieben Farbschemas für alle, die die App öffnen, und hell oder dunkel für das
    eigene Gerät – siehe [Farbschemas](#aussehen-farbschemas). Ab 0.5.32 auch das
    [Startbild](#startbild-das-wichtigste-auf-einen-blick): an oder aus und seine Farbe.
  - **Über:** Version, Gerätenummer, Lizenz und Quellcode.
- **IP-Adressen** (ab 0.4.17): Jede angezeigte IP-Adresse ist ein Link und öffnet die Seite des Geräts (Shelly, Pill,
  Router …) in einem neuen Tab. Netze wie „192.168.1.0/24“ sind keine Links.
- Ausgelegt für bis zu 10 Heizungen (mehr gehen auch).

## Start

```bash
git clone https://github.com/antratec-git-1/HoLiTherm.git
cd HoLiTherm
python3 run.py                  # http://127.0.0.1:8080 – nur auf diesem Rechner
```

Im ganzen Heimnetz (z. B. vom iPhone) erreichbar machen – dann bitte mit Passwort
(Benutzername im Browser: `heizung`):

```bash
HEIZAPP_PASSWORD='geheim' python3 run.py --host 0.0.0.0
```

Beim ersten Start fragt macOS, ob das Terminal auf Geräte im lokalen Netzwerk zugreifen
darf – erlauben, sonst erscheinen die Heizungen als „offline“ („No route to host“).

## Installation auf dem Raspberry Pi

Voraussetzung: Raspberry Pi mit aktuellem **Raspberry Pi OS** (Lite reicht), im selben Netz wie die
Heizungen und per SSH erreichbar. Dann **ein Befehl** per SSH auf dem Pi:

```bash
curl -fsSL https://raw.githubusercontent.com/antratec-git-1/HoLiTherm/main/install.py | sudo python3 -
```

Das Skript lädt HoLiTherm von GitHub nach `/opt/holitherm`, legt den Dienst `holitherm` an
(startet beim Einschalten und nach Absturz oder Stromausfall von selbst), legt die Daten in
`/var/lib/holitherm` an (Heizungsliste mit Tokens nur für den Dienst lesbar), stellt die Zeitzone
auf Europe/Berlin, falls noch die Werkseinstellung gilt, prüft, ob die App antwortet, und zeigt die
Adresse an – z. B. `http://holitherm.local`.

- **Am Mac mit Chrome oder Firefox nicht erreichbar** (Chrome: `ERR_ADDRESS_UNREACHABLE`): Ab macOS 15
  braucht jeder Browser außer Safari die Freigabe *Lokales Netzwerk*. Der Mac fragt beim ersten Aufruf
  danach – *Erlauben* wählen und die Seite neu laden. Wurde die Frage abgelehnt: *Systemeinstellungen ›
  Datenschutz & Sicherheit › Lokales Netzwerk*, dort den Browser einschalten und die Seite neu laden; hilft
  das nicht, den Browser ganz beenden (⌘Q) und neu öffnen. Safari braucht die Freigabe nicht, Browser auf
  iPhone und iPad auch nicht
  ([Apple TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)).
- **Update per Knopf:** in der App *Einrichtung › System › Update › Nach Updates suchen*, dann *Jetzt aktualisieren* (in
  0.5.29 unter *Protokoll und Update*, bis 0.5.28 unter *Über*). Ab 0.5.11 kommt so nur eine Version, die der Betreuer
  [freigegeben und unterschrieben](#updates-freigeben-betreuer-am-mac) hat – was nur auf `main` gepusht ist, kommt nicht
  auf die Pis. Der Pi prüft die Unterschrift, holt genau diese Version, vergleicht jede Datei und startet neu (etwa eine
  Minute, die Heizungen heizen weiter); die Seite lädt danach von selbst neu. Startet die neue Version nicht, läuft die
  vorherige weiter. Heizungen, Tokens, Räume, Pläne und PIN bleiben erhalten; ab 0.5.34 legt der Pi vor jedem Update
  außerdem eine [Sicherung](#sicherung) an. Den Knopf gibt es ab Version 0.2.0 – ein älterer Pi bekommt ihn, wenn der
  Befehl oben einmal ausgeführt wird. Bis 0.5.10 holt der Knopf noch den neuesten Stand von `main`; das Update auf
  0.5.11 kommt also noch so.
- **Wie der Knopf abgesichert ist:** Die App hat keine Rechte am Programm. Sie legt nur eine Anfrage
  in ihren Datenordner. Daraufhin startet der Dienst `holitherm-update` (als root) das installierte
  `install.py`. Das liest auf GitHub `freigabe/freigabe.txt` (Version, Commit und SHA-256 jeder Datei) und
  prüft deren Unterschrift `freigabe/freigabe.txt.sig` mit `ssh-keygen -Y verify` gegen die Schlüssel in
  `freigabe/schluessel.txt` der **installierten** Version, nie gegen die des Downloads. Ein Sicherheitsschlüssel
  muss dabei berührt und seine PIN eingegeben worden sein. Nur eine höhere Versionsnummer als die installierte
  zählt (nie zurück). Dann lädt es genau den freigegebenen Commit, prüft jede Datei – keine fehlt, keine ist
  dazugekommen, keine ist anders – und erst danach installiert der Installer der neuen Version sie. Wer das
  GitHub-Konto übernimmt, kann Updates also aufhalten, aber nichts auf die Pis bringen. Welcher Code kommt, kann
  auch die App nicht bestimmen; *Nach Updates suchen* prüft die Unterschrift genauso und zeigt nur an. Im
  Datenordner folgt root keinen Verweisen (Symlinks). Meldungen: `journalctl -u holitherm-update`.
  Der Befehl oben (Erstinstallation) prüft nichts: er holt `main` direkt von GitHub.
- **Neue Speicherkarte oder neuer Pi:** wie oben installieren, dann die Sicherung zurückspielen – siehe [Neue
  Speicherkarte oder neuer Pi](#neue-speicherkarte-oder-neuer-pi).
- **Daten vom Mac übernehmen** (Heizungen mit Tokens, Räume, Pläne, PIN):
  ```bash
  # auf dem Mac, im App-Ordner:
  scp heizungen.conf data/data.json BENUTZER@holitherm.local:
  # auf dem Pi:
  curl -fsSL https://raw.githubusercontent.com/antratec-git-1/HoLiTherm/main/install.py | sudo python3 - --import ~
  rm ~/heizungen.conf ~/data.json
  ```
  Danach die App auf dem Mac beenden – sonst steuern zwei Apps dieselben Heizungen.
- **Weitere Optionen** hinter `python3 -`: `--port 8080`, `--ref v0.2.0` (bestimmte Version),
  `--reset-pin` (PIN vergessen), `--uninstall` (Daten und Sicherungen bleiben; Zigbee-Programme kommen mit weg),
  `--uninstall --purge` (alles weg, auch die Sicherungen).
- **Meldungen:** `journalctl -u holitherm -f` – oder in der App [Protokoll speichern](#protokoll-wenn-etwas-schiefgeht).
  Passwort fürs Heimnetz: `HEIZAPP_PASSWORD=…` in
  `/etc/default/holitherm` eintragen, dann `sudo systemctl restart holitherm`.
- **Uhrzeit:** Ein Raspberry Pi hat keine Batterie-Uhr. Die App stellt die Heizungsuhren erst, wenn
  der Pi seine Uhrzeit aus dem Internet hat – nach einem Stromausfall also nie auf eine falsche Zeit.

### Updates freigeben (Betreuer, am Mac)

Neue Versionen werden wie bisher committet und auf `main` gepusht. Auf die Pis kommen sie erst, wenn der
Betreuer sie freigibt – im Ordner des Repositorys:

```bash
python3 freigeben.py
```

Das Skript prüft, dass alles committet und gepusht ist und die Version höher ist als die zuletzt freigegebene,
schreibt `freigabe/freigabe.txt` (Version, Commit, Datum, Betreff und SHA-256 jeder Datei, so wie GitHub sie im
Archiv ausliefert), fragt nach, lässt `ssh-keygen` unterschreiben (PIN eingeben, auf den Stick tippen, wenn er
blinkt), prüft die Unterschrift genau wie der Pi und committet und pusht beides als „Freigabe X“. Danach bieten
die Pis das Update an. `python3 freigeben.py --pruefen` prüft, was auf GitHub gerade freigegeben ist.

- **Schlüssel:** `freigabe/schluessel.txt` (Format *allowed signers* von `ssh-keygen`, Name `holitherm`,
  nur für `holitherm-freigabe`). Von Anfang an zwei: ein FIDO-Sicherheitsschlüssel (Stick, mit PIN,
  `SHA256:nDUA+Wx166B9gTGrwVN4oYVpJZEL5jJ8BGjN/OQrvYM`) und ein Notfall-Schlüssel mit Passwort auf einem eigenen
  USB-Stick, der getrennt aufbewahrt wird (`SHA256:FmqRbzTkglIGdQsxUjs2/TKHDiDrd5HVAK5lhGX7aI4`).
- **Einmal einrichten:** Das `ssh-keygen` von macOS kann keine Sicherheitsschlüssel, OpenSSH von Homebrew
  schon (`brew install openssh`; das Skript nimmt es von selbst). Stick-Schlüssel, im Stick gespeichert
  (`resident`), PIN bei jeder Unterschrift (`verify-required`):
  ```bash
  /opt/homebrew/opt/openssh/bin/ssh-keygen -t ed25519-sk -O resident -O verify-required \
    -O application=ssh:holitherm-freigabe -C "HoLiTherm Freigabe Stick 1" -f ~/.ssh/holitherm_freigabe
  ```
  Notfall-Schlüssel – die Frage nach der „passphrase“ ist die nach dem Passwort, nicht leer lassen –, danach
  auf den USB-Stick verschieben:
  ```bash
  ssh-keygen -t ed25519 -a 100 -C "HoLiTherm Freigabe Notfall" -f ~/holitherm_notfall
  ```
  Freigeben mit ihm: `python3 freigeben.py --schluessel /Volumes/<USB-Stick>/holitherm_notfall`.
- **Neuer oder verlorener Schlüssel:** eine neue Version mit geänderter `freigabe/schluessel.txt` bauen und mit
  einem Schlüssel freigeben, den die Pis schon kennen und der auch in der neuen Version steht – mit dem
  Notfall-Schlüssel, wenn der Stick weg ist. Fehlt er in der neuen Version, lehnen `freigeben.py` und die Pis
  ab: Danach könnte kein Pi mehr eine Freigabe prüfen. Ein Pi prüft mit den Schlüsseln seiner installierten
  Version: Einen Schlüssel erst weglassen, wenn alle Pis die Version haben, die den neuen kennt. Ein Pi, der so
  nicht mehr weiterkommt, bekommt die neue Version mit dem Befehl oben.
- **Die Pis fragen** `api.github.com` nach dem neuesten Commit von `main` und lesen Freigabe und Unterschrift aus
  genau diesem Commit (`raw.githubusercontent.com`); `ssh-keygen` bringt Raspberry Pi OS mit (der Installer
  installiert sonst `openssh-client`).

### Umzug von FlowThermPi

Ein Pi mit FlowThermPi (bis Version 0.4.28) zieht beim ersten Update auf 0.4.29 oder neuer von selbst um – per Knopf
in der App oder mit dem Befehl oben:

- **Ordner:** `/opt/flowthermpi` → `/opt/holitherm`, `/var/lib/flowthermpi` → `/var/lib/holitherm`, ebenso die
  Zigbee-Ordner, `/etc/flowthermpi` und `/etc/default/flowthermpi`. Sie werden nur umbenannt: Heizungen, Tokens,
  Räume, Pläne, PIN, Verlauf und die angelernten Zigbee-Geräte bleiben, wie sie sind.
- **Dienste:** `flowthermpi…` → `holitherm…` (App, Update, WLAN, Fernwartung, Zigbee, Protokoll, Zigbee2MQTT).
- **Benutzer:** `flowthermpi` → `holitherm`, `flowthermpi-zigbee` → `holitherm-zigbee`.
- **Mosquitto** bekommt neue Anmeldungen; die App meldet sich dort als `holitherm` an.
- **WLAN-Verbindungen:** „FlowThermPi WLAN …“ → „HoLiTherm WLAN …“.
- **Fernwartung:** In Tailscale heißt der Pi `holitherm-<Gerätenummer>` statt `flowthermpi-<Gerätenummer>`.
- **Name des Pis:** `flowthermpi` → `holitherm`, im Heimnetz also `http://holitherm.local`. Hat jemand dem Pi einen
  anderen Namen gegeben, bleibt der.

Beim Update per Knopf kommen der Benutzer der App und der Name des Pis eine halbe Minute nach dem Update dran (Dienst
`holitherm-umzug`), damit die App das Ergebnis vorher noch zeigt. Danach ist sie unter `http://holitherm.local`
erreichbar; die IP-Adresse geht weiter. Meldungen: `journalctl -u flowthermpi-update -u holitherm-umzug`.

**Tag in Tailscale:** Den Tag eines angemeldeten Pis ändert nur die Verwaltung. Einmal in
[login.tailscale.com](https://login.tailscale.com/admin) unter *Access controls* `tag:holitherm` neben
`tag:flowthermpi` eintragen – bei `tagOwners` und in der Regel zu den Pis (`"dst": ["tag:holitherm",
"tag:flowthermpi"]`). Dann bei jedem Pi *Machines* › „…“ › *Edit ACL tags*: `tag:holitherm` statt `tag:flowthermpi`.
Trägt kein Pi mehr `tag:flowthermpi`, den alten Tag aus den Regeln löschen. Ohne `tag:holitherm` bei `tagOwners`
scheitert eine spätere neue Anmeldung des Pis, denn die App fragt dabei nach diesem Tag.

## WLAN einrichten

Der Pi wird mit Netzwerkkabel in Betrieb genommen; ins WLAN bringt man ihn danach in der App, unter
*Einrichtung › Verbindungen › Heimnetz* (bis 0.4.14 *Einrichtung › WLAN*):

1. Netzwerkkabel am Pi einstecken, die App öffnen (z. B. `http://holitherm.local`), *Einrichtung › Verbindungen ›
   Heimnetz*.
   Die App sucht die WLANs in der Nähe.
2. Beim eigenen WLAN auf **Verbinden** tippen und das WLAN-Passwort eingeben (bei der FRITZ!Box der
   „WLAN-Netzwerkschlüssel“ auf der Unterseite). Nach bis zu einer Minute meldet die App
   „Der Pi ist jetzt im WLAN …“ und zeigt die neue Adresse.
3. Kabel abziehen. Die App ist weiter unter `http://holitherm.local` erreichbar oder unter der angezeigten
   Adresse.

- Klappt das Verbinden nicht (Passwort falsch, WLAN außer Reichweite), entfernt der Pi den neuen Eintrag
  wieder und geht zurück ins vorherige WLAN, falls es eins gab. Die App zeigt den Grund.
- Frisches Raspberry Pi OS hat das WLAN aus, bis ein WLAN-Land gesetzt ist. Das erledigt die App bei der
  ersten Suche (Deutschland).
- **Vergessen** entfernt ein gespeichertes WLAN. Das WLAN, über das der Pi gerade im Netz hängt, lässt sich nur
  vergessen, wenn das Netzwerkkabel steckt – sonst wäre der Pi nicht mehr erreichbar, auch nicht aus der Ferne
  (etwa über Tailscale). Der Pi prüft das vor dem Löschen selbst noch einmal.
- Versteckte WLANs: „Namen selbst eingeben“. Firmen-WLANs mit eigener Anmeldung (802.1X) gehen nicht.
- **Wie es abgesichert ist:** wie beim Update-Knopf. Die App legt eine Anfrage in ihren Datenordner (nur für
  sie lesbar). Der Dienst `holitherm-wifi` (root) prüft sie noch einmal, löscht sie sofort und steuert
  NetworkManager (`nmcli`) – ohne Shell, mit genau drei Aktionen: suchen, verbinden, vergessen. Das
  WLAN-Passwort steht nie im Status, im Log oder in Fehlermeldungen. Beim Anlegen der Verbindung steht es
  einen Sekundenbruchteil in den Argumenten von `nmcli`, wie bei `nmcli device wifi connect … password …`.
  Meldungen: `journalctl -u holitherm-wifi`.
- Voraussetzung: Raspberry Pi OS ab Bookworm (NetworkManager). Die WLAN-Einrichtung gibt es ab Version 0.3.0; ein
  Pi mit 0.2.0 bekommt sie über den Update-Knopf.

## Fernwartung (Tailscale)

Damit man einem Haushalt helfen kann, ohne hinzufahren: Unter *Einrichtung › Verbindungen › Fernwartung* (bis 0.4.14
*Einrichtung › Fernwartung*) kommt der Pi in das eigene private Netz bei [Tailscale](https://tailscale.com). Darüber öffnet man die App von überall, ohne Freigaben
im Router. Die Fernwartung ist freiwillig; ohne sie bleibt alles im Heimnetz. Und auch mit ihr ist der Pi von sich
aus nur erreichbar, solange die Bewohner es erlauben – ähnlich wie bei einer Fernwartungs-Software für den PC.

**Vorher, einmal:** ein eigenes Tailscale-Konto anlegen (z. B. mit dem GitHub-Login), Tailscale auf dem eigenen
Mac oder Handy installieren und das [Tailscale-Netz einrichten](#tailscale-netz-einrichten-einmal-vor-dem-ersten-pi).
Der Tarif *Personal* ist kostenlos und für private Nutzung gedacht (Stand November 2026: bis 6 Nutzer, bis 50
getaggte Geräte; aktuelle Bedingungen auf [tailscale.com/pricing](https://tailscale.com/pricing)).

1. Im Heimnetz die App öffnen, *Einrichtung › Verbindungen › Fernwartung › Fernwartung einrichten*. Der Pi lädt Tailscale aus
   dessen offiziellem, signiertem Paketarchiv (`pkgs.tailscale.com`, etwa 30 MB). Das dauert ein paar Minuten; die
   Heizungen heizen dabei weiter.
2. Die App zeigt einen QR-Code und einen Anmelde-Link. Mit dem Handy scannen und mit dem eigenen Tailscale-Konto
   anmelden. **Link und Code nicht weitergeben:** Wer sich damit anmeldet, holt den Pi in sein eigenes Netz.
3. Danach zeigt die App „An – Fernhilfe bis …“ und die Adressen für unterwegs, z. B. `http://holitherm-a1b2c3d4`
   (mit MagicDNS) oder `http://100.x.y.z`. Zwei Stunden lang lässt sich das ausprobieren, dann schaltet sich die
   Fernwartung von selbst aus – bis die Bewohner die nächste Fernhilfe erlauben.

### Fernhilfe: nur, wenn die Bewohner es erlauben

- Ruft ein Haushalt an, tippen die Bewohner unter *Haustechnik* ganz unten auf **Fernhilfe erlauben** und
  bestätigen. Zwei Stunden lang ist der Pi dann aus der Ferne erreichbar; oben steht „Fernhilfe ist an – bis 16:30
  Uhr“ mit **Beenden**. **Fernhilfe verlängern** lässt die zwei Stunden neu beginnen.
- Auf dem eigenen Mac oder Handy Tailscale einschalten und die App unter der Adresse des Pis öffnen. Fertig?
  **Beenden** – das geht auch aus der Ferne, oben auf der Seite oder unter *Verbindungen › Fernwartung*.
- Nach zwei Stunden schaltet die App Tailscale von selbst aus (`tailscale down`), auch nach einem Neustart der App
  oder des Pis – und ebenso, wenn jemand es auf dem Pi von Hand eingeschaltet hat.
- Erlauben und verlängern geht nur im Heimnetz, nicht aus der Ferne (über Tailscale). So kann sich niemand selbst
  mehr Zeit geben, als die Bewohner erlaubt haben.
- Die Fernhilfe schaltet nur ein, was eingerichtet ist: Sie installiert nichts und startet keine neue Anmeldung.
- *Verbindungen › Fernwartung › Wann ist der Pi erreichbar?:* **Nur nach Freigabe** (Vorgabe) oder **Immer** – dann
  bleibt die Fernwartung dauerhaft an, und ganz oben auf jeder Seite steht „Fernwartung ist eingeschaltet“. Ändern lässt
  sich das nur im Heimnetz.
- Ein Pi, der schon vor Version 0.4.1 eingerichtet wurde, ist danach ebenfalls auf „Nur nach Freigabe“ und schaltet
  die Fernwartung gleich nach dem Update aus. Wer sie dort dauerhaft möchte, wählt im Heimnetz „Immer“.

### Was sonst noch gilt

- **Name:** Im Tailscale-Netz heißt der Pi `holitherm-` + **Gerätenummer** (die letzten 8 Zeichen seiner Seriennummer),
  damit sich mehrere Pis auseinanderhalten lassen. Die Gerätenummer steht unter *Einrichtung › System › Über* und
  *Verbindungen › Fernwartung*, am besten auch als Aufkleber auf dem Pi. Im Heimnetz bleibt er `holitherm.local`.
- **Die Bewohner sehen es:** Während einer Fernhilfe steht oben, bis wann sie läuft; bei „Immer“ steht dort
  „Fernwartung ist eingeschaltet“.
- **Ausschalten** (bei „Nur nach Freigabe“: **Fernhilfe beenden**) trennt den Pi vom Tailscale-Netz
  (`tailscale down`); angemeldet bleibt er. **Einschalten** geht ohne neue Anmeldung, aber nur im Heimnetz – bei „Nur
  nach Freigabe“ als Fernhilfe für zwei Stunden. **Abmelden** (`tailscale logout`) nimmt ihn ganz heraus; danach
  lässt er sich in der Tailscale-Verwaltung löschen.
- **Kamerabilder** gibt es über die Fernwartung nie, auch nicht in der Einrichtung und nicht bei „Immer“ (ab 0.5.25,
  siehe [Kameras](#kameras)).
- **Updates:** Tailscale hält sich selbst aktuell (`tailscale set --auto-update`).
- Der Pi übernimmt keine DNS-Einstellungen aus dem Tailscale-Netz (`--accept-dns=false`), damit Heizungen mit
  FRITZ!Box-Namen erreichbar bleiben. Er gibt nur sich selbst frei, nicht das Heimnetz (keine Subnet-Routen).
- `--uninstall` lässt Tailscale installiert. Abmelden: `sudo tailscale logout`, entfernen: `sudo apt remove tailscale`.
- **Wie es abgesichert ist:** wie beim Update-Knopf. Die App legt nur eine Anfrage mit der gewünschten Aktion in
  ihren Datenordner. Der Dienst `holitherm-remote` (root) kennt genau fünf: nachsehen, einschalten (beim ersten Mal
  mit Installieren und Anmelden), nur einschalten (Fernhilfe), ausschalten, abmelden. Namen, Tag und Einstellungen
  bestimmt er selbst, ohne Shell. Den Anmelde-Link zeigt nur die Einrichtung. Die
  Einstellung und das Ende der Fernhilfe stehen in `/var/lib/holitherm/remote-settings.json`. Meldungen:
  `journalctl -u holitherm-remote`.
- Voraussetzung: Raspberry Pi OS (Debian) mit Internet. Die Fernwartung gibt es ab Version 0.4.0, die Fernhilfe ab
  0.4.1; ein älterer Pi bekommt beides über den Update-Knopf.

### Tailscale-Netz einrichten (einmal, vor dem ersten Pi)

Von sich aus darf in einem Tailscale-Netz jedes Gerät jedes andere erreichen, also auch der Pi im einen Haushalt den
Pi im anderen und den eigenen Mac. Deshalb in der Verwaltung ([login.tailscale.com](https://login.tailscale.com/admin)):

**Access controls:** die Regel, nach der alle alles dürfen (`"src": ["*"]`, `"dst": ["*"]` bzw. `"*:*"`), löschen
und stattdessen diese beiden Abschnitte eintragen (die übrigen, etwa `ssh`, bleiben):
```jsonc
{
  "tagOwners": { "tag:holitherm": ["autogroup:admin"] },
  "grants": [
    // die eigenen Geräte untereinander (Mac, Handy …)
    { "src": ["autogroup:member"], "dst": ["autogroup:self"], "ip": ["*"] },
    // die eigenen Geräte zu den Pis: nur die App (Port 80) und SSH
    { "src": ["autogroup:member"], "dst": ["tag:holitherm"], "ip": ["tcp:80", "tcp:22"] }
  ]
}
```

Für die Pis selbst gibt es keine Regel: Sie erreichen weder einander noch den Mac. Die Verbindung geht also nur in
eine Richtung – von den eigenen Geräten zum Pi.

Jeder Pi meldet sich selbst mit dem Tag `tag:holitherm` an (`--advertise-tags`). `tagOwners` erlaubt den Tag den
Admins des Netzes – meldet ein Admin (etwa der Inhaber) den Pi mit dem QR-Code an, bekommt er den Tag gleich dabei.
Von Hand taggen ist dann nicht nötig, und weil der Pi schon bei der ersten Anmeldung getaggt ist, läuft seine
Anmeldung nicht ab. Ohne den Abschnitt `tagOwners` lässt Tailscale den Tag nicht zu, und die Anmeldung scheitert.

Ein Pi, der vor dieser Version angemeldet wurde, hat den Tag nicht von selbst: einmal *Machines* › beim Pi „…“ ›
*Edit ACL tags* › `tag:holitherm` und *Disable key expiry*. Ein nachträglich vergebener Tag allein beendet den
Ablauf nicht; die App zeigt das Ablaufdatum, solange es eins gibt.

## Heizungen im Netz suchen

In der Einrichtung unter „Geräte“ → **+ Gerät hinzufügen** → „Heizung“ (bis 0.4.14 **Im Netz suchen**): Die App fragt
jede Adresse des Heimnetzes einmal nach ihrer Seriennummer – nur lesend, ohne Token, ein paar Sekunden für ein
/24-Netz – und listet alle Heizungen auf (Name `Heat4U-…`, IP, Raumtemperatur). Bekannte sind als „in der App“
markiert, neue haben **Übernehmen**: Das Formular hat die IP schon eingetragen und erklärt, wie man an den Token
kommt; danach fragt die App nach dem Raum. **von Hand eintragen** öffnet dasselbe Formular leer. Läuft die App in
Docker oder in einem anderen Netz, lässt sich das Heimnetz angeben (z. B. `192.168.178`; nur private Netze,
höchstens /22).

**Neue IP-Adresse:** Ist eine bekannte Heizung länger als 3 Minuten nicht erreichbar, sucht die
App sie (höchstens alle 15 Minuten) im Netz und übernimmt ihre neue Adresse anhand der
Seriennummer selbst – ebenso bei jeder Suche von Hand. Antwortet unter einer bekannten Adresse
plötzlich eine andere Heizung, ordnet die App Namen und Raum über die Seriennummer neu zu.

**Den Token zeigt die Suche nicht** – dafür gibt es keinen Befehl, und jeder Befehl an die Heizung
braucht selbst schon den Token (so beweist er, dass man vor der Heizung stand). Er steht im QR-Code:
an der Heizung *Einstellungen › Verbindungen › Verbinden*. Ist die Heizung schon mit SmartHeat4U
verbunden, steht dort nur *Trennen*: erst Trennen, dann Verbinden, und die Heizung danach in
SmartHeat4U mit demselben QR-Code neu koppeln.


## Raumfühler: Shelly Pill

Als Raumfühler dient die **Shelly Pill** („The Pill by Shelly“, Modell S3SN-0U53X) am USB-C-Netzteil. In ihre
3,5-mm-Buchse kommt ein Temperaturfühler **DS18B20** (bis zu fünf über den 1→5-Verteiler) oder ein **DHT22** für
Temperatur und Luftfeuchte (zum Beispiel über das 5-Terminal-Add-on). Die Pill schläft nie: Die App liest gespeicherte
Fühler jede Minute und hat ihre Werte immer parat. Die Pill gibt es in der App ab Version 0.4.2. Den Shelly H&T
unterstützt sie nicht mehr; einen gespeicherten H&T entfernt sie beim Start (mit einem Eintrag im Log).

**Vorher, einmal:** die Pill mit der Shelly-App ins WLAN bringen (oder über ihren Hotspot `ShellyPill-…` und
`http://192.168.33.1`), den Fühler einstecken und die Pill ans Netzteil hängen.

**Fühler suchen:** In der Einrichtung unter „Geräte“ → **+ Gerät hinzufügen** → „Raumfühler“. Die App fragt jede
Adresse des Heimnetzes einmal nach `GET /shelly` (rund 3 s für ein /24-Netz) und liest jede gefundene Pill mit
`Shelly.GetStatus`, `Pill.GetConfig` und `Shelly.GetComponents` aus: was eingestellt ist (DS18B20 oder DHT22) und was
jeder eingesteckte Fühler misst. Die Pill meldet jeden Fühler als eigene Komponente (der erste DS18B20 heißt
`temperature:200`), aber nur in `Shelly.GetComponents`. Dabei wird nur gelesen.

**Übernehmen und Raum:** Bei einem gefundenen Fühler **Übernehmen** drücken, optional einen Namen eintragen, einen Raum
wählen, speichern. Jeder Fühler einer Pill wird ein eigener Fühler in der App, mit eigenem Raum. Gespeicherte Fühler
stehen unter *Geräte › Sensoren* (bis 0.4.30 „Raumfühler“; Raum direkt umstellbar, **Bearbeiten** für den Namen, daneben
**Löschen**), auf der Raumkachel der Einrichtung mit ihrem letzten Messwert und unter *Haustechnik* in der Kachel ihres
Raums. **Aktualisieren** liest sofort. Antwortet eine Pill nicht mehr unter ihrer Adresse, sucht die App sie im Heimnetz
(höchstens alle 15 Minuten) und übernimmt die neue Adresse.

**Einrichten** (bei jeder gefundenen Pill und bei jedem gespeicherten Fühler): Hier stellt man ein, was in der Pill
steckt – DS18B20 oder DHT22 (`Pill.SetConfig`, Betriebsart `onewire` bzw. `dht22`). Braucht die Pill dafür einen
Neustart, startet die App sie neu. **Pill neu starten** (`Shelly.Reboot`) hilft, wenn ein eingesteckter Fühler nicht
erkannt wird; nach etwa 15 Sekunden sieht die App wieder nach. Nur hier schickt die App etwas an die Pill, und vorher
prüft sie, dass unter der Adresse noch dieselbe Pill antwortet. Eine Pill mit Passwort kann die App weder lesen noch
einrichten.

**Kalibrierung – Vergleich:** Ist der Fühler einem Raum zugeordnet, zeigt er unter „Kalibrierung“ seine Isttemperatur
neben der Isttemperatur jeder Heizung des Raums und die Abweichung (Heizung − Fühler). Beide Werte stammen vom selben
Zeitpunkt: Bei jedem Auslesen des Fühlers (jede Minute, Suche, „Aktualisieren“) merkt sich die App die Raumtemperatur
der Heizungen dieses Moments. Bis ±0,5 °C gilt als „passt“, sonst „zeigt zu viel“ oder „zeigt zu wenig“. Die Heizung
meldet ihren Wert schon mit ihrer Korrektur. Ab 0.4.12 steht dieselbe Abweichung auch in den Gerätelisten der Räume
(*Haustechnik* und *Einrichtung › Räume*), dort nur, solange der Messwert des Fühlers höchstens 15 Minuten alt ist; mit
mehreren Fühlern im Raum ihr Mittel.

**Kalibrierlauf:** Genauer als ein einzelner Vergleich. Den Fühler in die Raummitte auf 1–1,5 m Höhe legen, nicht in
die Sonne und nicht neben Fenster oder Heizung. Dann unter „Kalibrierung“ die Dauer wählen (6 Stunden bis 3 Tage,
empfohlen 1 Tag) und **Kalibrierlauf starten**.
- Jede Minute paart die App den Messwert des Fühlers mit jeder Heizung des Raums. Es zählen nur ruhige Minuten: Die
  Heizung antwortet, sie meldet kein offenes Fenster, kein Boost, sie ist nicht aus (Standby, Urlaub), und Betriebsart,
  Solltemperatur und Fenster sind seit mindestens einer Stunde unverändert. Was nicht zählt, zeigt die App mit Grund an.
- Für jede ruhige Minute rechnet sie aus, welche Korrektur die Heizung genau auf den Wert des Fühlers gebracht hätte
  (Fühler − Heizung + ihre Korrektur in diesem Moment, auf 0,1 °C). Der Vorschlag ist der Median aller Minuten.
  Ausreißer wie Sonne auf dem Fühler zählen so kaum, und eine zwischendurch geänderte Korrektur stört nicht. Daneben
  steht, wie weit die mittlere Hälfte der Minuten auseinanderliegt: „gleichmäßig“, „schwanken etwas“ oder „schwanken
  stark“. Über 1 °C ist der Vorschlag unsicher.
- Nach der gewählten Dauer endet der Lauf von selbst. **Jetzt auswerten** geht früher, sobald eine Heizung 2 Stunden
  ruhig gemessen ist. **Abbrechen** verwirft einen laufenden Lauf, **Schließen** ein Ergebnis.
- In die Heizung kommt ein Vorschlag erst mit **Übernehmen** (mit Rückfrage), wie beim Kalibrieren von Hand. Eine nur
  lesbare Heizung (ohne Token) und eine Korrektur außerhalb von ±9,9 °C übernimmt die App nicht.
- Der Lauf übersteht einen Neustart der App; sie sichert ihn mit den Messwerten in `data.json`. Solange es ihn gibt,
  bleibt der Fühler in seinem Raum. Wird der Raum gelöscht, endet der Lauf. Für einen ganzen Tag gehört die App auf
  den Pi – ein Rechner, der schläft, misst nicht.

**Gut zu wissen:**
- In `data.json` landet ein Messwert höchstens alle 15 Minuten (und bei Suche, Übernehmen und Aktualisieren). Das
  schont die Speicherkarte des Pi; die Anzeige ist trotzdem jede Minute aktuell.
- Firmware-Updates der Pill spielt man in der Shelly-App ein. Die App zeigt nur an, dass eines bereitsteht.
- DS18B20 und DHT22 messen laut Datenblatt auf ±0,5 °C genau.

## Raumfühler: Zigbee

Ab 0.5.0. Statt einer Pill geht auch ein **Zigbee-Fühler für Temperatur und Luftfeuchte** mit Batterie, zum Beispiel
ein SONOFF SNZB-02P. Dafür braucht der Pi Zigbee (wie für die [Zigbee-Thermostate](#zigbee-thermostate-in-arbeit)).
Die App erkennt den Fühler an dem, was er meldet: Ein Zigbee-Gerät mit Temperatur (meist auch mit Luftfeuchte), das
kein Thermostat, keine Lampe, keine Steckdose, kein Bewegungsmelder und kein Schalter ist, ist ein Raumfühler. Ab 0.5.43
gehört auch ein Klappensensor, der nebenbei die Temperatur misst, nicht mehr dazu – er zählt als
[Briefkasten](#briefkasten).

- **Anlernen:** *Einrichtung › Geräte* (oder im Raum) › **+ Gerät hinzufügen** › „Raumfühler“. Die App sucht dann
  zugleich nach einer Pill im WLAN und lässt neue Zigbee-Geräte herein. Am Fühler meist die Taste etwa 5 Sekunden
  halten, bis sein Licht blinkt – wie genau, steht in seiner Anleitung. Im letzten Schritt „Wohin?“ bekommt er Name
  und Raum. Ohne Namen heißt er „Fühler“ mit den letzten vier Zeichen seiner Adresse.
- **Messwerte:** Ein Zigbee-Fühler schläft und meldet sich von selbst, wenn sich Temperatur oder Luftfeuchte ändern,
  sonst in Abständen (bei vielen Fühlern höchstens stündlich – wie oft genau, hängt vom Gerät ab). Fragen kann man ihn
  nicht, darum hat er kein **Aktualisieren**. Die App nimmt jede Minute seinen letzten Wert – für die Kachel, den
  Raum, den [Verlauf](#verlauf-und-kosten), den Vergleich mit den Heizungen und den Kalibrierlauf, genau wie beim
  Fühler einer Pill. Die Luftfeuchte steht beim Fühler und in der Geräteliste seines Raums. Dort steht ab 0.5.1 auch
  „gemeldet …“: wann er sich zuletzt gemeldet hat (bis 0.5.0 stand dort, wann die App zuletzt nachgesehen hatte).
- **In welchen Schritten** (ab 0.5.1): Ab welcher Änderung ein Fühler seine Temperatur meldet, stellt Zigbee2MQTT beim
  Anlernen ein – beim SONOFF SNZB-02D und SNZB-02P erst ab 1 °C. Sein Wert in der App kann dann bis knapp 1 °C neben
  der echten Temperatur liegen (gefunden am 29.11.2026: ein echter SNZB-02D meldete 24, dann 23 °C, nie Kommastellen).
  Unter *Geräte › Sensoren* steht beim Fühler darum „Meldet: erst ab 1 °C Änderung“ mit **Auf 0,2 °C stellen**:
  Danach meldet er schon ab 0,2 °C Änderung (höchstens jede Minute, mindestens jede Stunde) und braucht etwas mehr
  Batterie. Das schreibt die App in den Fühler – nur auf diesen Knopf, und nur, solange er wach ist: vorher kurz die
  Taste am Fühler drücken. Schläft er, sagt die App das. Feiner als 0,2 °C meldet der SNZB-02D nach Berichten anderer
  Nutzer nicht. Hat Zigbee2MQTT bei einem Fühler nichts eingestellt (etwa bei Aqara), zeigt die App keine Schritte.
- **Keine Verbindung:** Hat er sich 2 Stunden nicht gemeldet, steht bei ihm „Der Fühler meldet sich nicht mehr – ist
  die Batterie leer oder ist er zu weit weg?“, und das Protokoll sagt es einmal. Sein letzter Wert bleibt zu sehen,
  zählt aber nicht mehr. Meldet er sich wieder, ist alles wie vorher.
- **Batterie:** Hat er 15 % oder weniger, steht unter *Haustechnik* „Die Batterie im Raumfühler „…“ ist fast leer“ mit
  **OK**, in der Raumliste „Batterie bald wechseln“. Nach OK kommt die Meldung erst wieder, wenn eine neue Batterie
  drin war (mindestens 40 %).
- **Löschen** meldet den Fühler im Zigbee-Netz ab, und die App vergisst ihn (kurz vorher die Taste am Fühler
  drücken, damit er wach ist). Fehlt er im Zigbee-Netz schon (etwa in Zigbee2MQTT entfernt), bleibt er in der App mit
  „nicht im Zigbee-Netz“, bis man ihn in der App löscht oder neu anlernt.
- **Geprüft:** mit nachgebauten Fühlern in `tests/fake_mqtt.py` (`tests/test_climate.py`) und in der Demo. Mit einem
  echten SONOFF SNZB-02D am 29.11.2026: Er wird erkannt, bekommt Name und Raum, und seine Werte kommen an. Nur
  simuliert sind bisher „Auf 0,2 °C stellen“, die Batterie-Meldung, „meldet sich nicht mehr“ und Löschen.
- **Schnittstelle:** wie bei der Pill `PATCH /api/sensors/<IEEE-Adresse>` (`name`, `room`); `…/refresh` antwortet 409;
  ab 0.5.1 mit PIN `POST /api/sensors/<IEEE-Adresse>/fine` (**Auf 0,2 °C stellen**; 504, wenn der Fühler schläft).
  Löschen mit Abmelden: `POST /api/zigbee/devices/<IEEE-Adresse>/remove`, nur aus der App: `DELETE
  /api/sensors/<IEEE-Adresse>`. In `GET /api/state` hat jeder Fühler ab 0.5.0 `kind` (`"pill"` oder `"zigbee"`), dazu
  beim Zigbee-Fühler `battery`, `signal`, `heard` (wann er sich zuletzt gemeldet hat), `in_network` und ab 0.5.1
  `step` (ab welcher Änderung in °C er die Temperatur meldet, `null`: nicht bekannt). In
  `data.json` steht er unter `sensors.<IEEE-Adresse>` mit `"zigbee": true`; die Batterie-Meldung mit OK unter
  `sensor_battery_ok`.

## Zigbee-Thermostate (in Arbeit)

SONOFF-Heizkörperthermostate (**TRV Gen2**, Modell TRV-ZBT), die über einen Zigbee-USB-Stick am Pi (**SONOFF
Dongle Plus MG24**) gesteuert werden – in der App genauso wie die AeroFlow-Heizungen. Ab Version 0.4.4 installiert
*Einrichtung › Zigbee* (ab 0.4.15 *Verbindungen › Zigbee-Funk*) die Zusatzprogramme dafür auf Knopfdruck; ab 0.4.6 richtet die App Zigbee ein und lernt
Thermostate an; ab 0.4.8 sind angelernte Thermostate Heizungen der App (*Thermostate steuern*, unten); ab 0.4.9
regeln sie auf Wunsch sanft und bekommen neue Firmware per Knopf; ab 0.4.10 stellt die App danach ihre Einstellungen
wieder ein; ab 0.4.11 gibt es als dritte Art zu regeln die „Stufen“, ab 0.5.7 als vierte „Gleichmäßig“ mit der
Ventilöffnung im Verlauf. Ab 0.5.9 kommt das **Aqara W600** dazu (unten, „Aqara W600“), ab 0.5.24 mit dem Heizplan auf
dem Gerät selbst. Noch nicht dabei: Heizpläne aus einem Thermostat auslesen und ein Raumfühler für die
SONOFF-Thermostate (beim W600 geht das).

- **Was der Pi lädt:**
  - **Mosquitto** aus dem Paketarchiv von Raspberry Pi OS. Es reicht die Nachrichten zwischen Zigbee2MQTT und der App
    weiter – nur auf dem Pi selbst (`127.0.0.1:1883`) und nur mit Passwort.
  - **Node.js 24** (offizielles Archiv von nodejs.org) und **pnpm** (von npm): darauf läuft Zigbee2MQTT bzw. damit
    wird es gebaut.
  - **Zigbee2MQTT** (Quellcode von GitHub, Bausteine von npm): spricht über den Stick mit den Thermostaten.
- **Feste Versionen, jede Datei geprüft:** Welche Versionen kommen, steht in `install.py` (`ZIGBEE_PARTS`): für
  Node.js und pnpm mit Prüfsumme, für Zigbee2MQTT mit der Git-Commit-Nummer. Die Bausteine prüft pnpm gegen die
  Prüfsummen im Lockfile von Zigbee2MQTT (`--frozen-lockfile`). Passt etwas nicht, wird nichts installiert. Neue
  Versionen kommen mit einem Update von HoLiTherm; dann steht unter „Zigbee-Funk“ **Neue Versionen installieren**.
- **Ablauf:** *Einrichtung › Verbindungen › Zigbee-Funk › Zigbee-Programme installieren*. Die Seite zeigt Schritt und Fortschritt; die
  Heizungen heizen weiter, und die Seite darf zu (der Pi macht allein weiter, auch wenn die App neu startet).
  Geschätzt 10 bis 20 Minuten und etwa 200 MB Download – auf einem echten Pi noch nicht gemessen. Klappt etwas nicht,
  nennt die Seite den Grund (etwa „Speicherkarte voll“, „keine Verbindung zum Internet“) und zeigt die letzten
  Meldungen des Pi; eine schon installierte Version bleibt dann in Betrieb.
- **Voraussetzungen:** Raspberry Pi OS **64-bit** (auf einem 32-Bit-System lehnt die App ab, auch auf einem Pi 4),
  mindestens 1,5 GB frei, Internet.
- **Wo es liegt:** Programme in `/opt/holitherm-zigbee`, die Daten von Zigbee2MQTT (Einstellungen,
  Netzwerkschlüssel, angelernte Thermostate) in `/var/lib/holitherm-zigbee` (nur für ihn lesbar). Zigbee2MQTT wird
  vom eigenen Benutzer `holitherm-zigbee` gebaut und betrieben – ohne Anmeldung, mit Zugriff auf den USB-Stick, nie
  als root.
- **Passwörter für Mosquitto** erzeugt der Pi bei jeder Installation neu. Mosquitto kennt nur ihre Hashes; im Klartext
  stehen sie nur bei ihren Nutzern: für die App in ihrem Datenordner (`zigbee-mqtt.json`, 0600), für Zigbee2MQTT in
  `/etc/holitherm/zigbee2mqtt.env` (nur root; systemd reicht sie beim Start weiter). Die Seite zeigt sie nie.
- **Entfernen …** (bei den Programmen) hält Zigbee2MQTT an und löscht die Programme und Mosquitto wieder. Ein
  Mosquitto, das schon vorher auf dem Pi war, bleibt und
  verliert nur die Einstellungen von HoLiTherm. Die Daten von Zigbee2MQTT bleiben, damit angelernte Thermostate nach
  einer neuen Installation noch verbunden sind. `--uninstall` nimmt die Programme mit, auch den Thread-Router und das
  Matter-Programm; `--uninstall --purge` auch die Daten und die Benutzer.
- **Wie es abgesichert ist:** wie beim Update-Knopf. Die App legt nur eine Anfrage in ihren Datenordner; der Dienst
  `holitherm-zigbee` (root) kennt nur eine feste Liste von Aktionen: nachsehen, installieren, entfernen, einrichten,
  starten, anhalten und neu starten, dazu die für Stick-Firmware, Thread-Stick, Thread-Router und Matter-Programm. Was
  er lädt, kann die App nicht bestimmen; beim Einrichten nimmt er nur einen Funkkanal von 11 bis 26 und einen Stick,
  der wirklich am Pi steckt. Archive entpackt er selbst, ohne Pfade außerhalb des Programmordners.
  Meldungen: `journalctl -u holitherm-zigbee`.

**Zigbee einrichten** (nach der Installation, mit eingestecktem Stick):

- **Funkkanal:** Zigbee funkt wie das WLAN auf 2,4 GHz und bekommt deshalb einen eigenen Kanal. Die App schlägt
  **Kanal 25** vor – er passt, wenn das WLAN auf Kanal 1 bis 10 funkt (das ist meistens so). Kanal 15 passt zu
  WLAN-Kanal 7 bis 13, Kanal 20 zu 1 bis 5 und 12 bis 13. Welchen Kanal das WLAN nutzt, zeigt die FRITZ!Box unter
  *WLAN › Funkkanal*. Gibt es im Haus eine Philips-Hue-Bridge, einen anderen Kanal als sie nehmen (steht in der
  Hue-App). Den Kanal kann man nur ändern, solange kein Gerät angelernt ist – sonst müsste man alle neu anlernen.
- **Was dabei passiert:** Der Pi schreibt die Einstellungen von Zigbee2MQTT (Stick, Funkkanal, Verbindung zu
  Mosquitto) – ohne eigene Weboberfläche, ohne Home Assistant. Den Netzwerkschlüssel würfelt Zigbee2MQTT beim ersten
  Start selbst aus; die Seite zeigt ihn nie, und im [Protokoll](#protokoll-wenn-etwas-schiefgeht) ist er versteckt.
  Dann startet der Dienst `holitherm-zigbee2mqtt`: mit dem Pi, nach einem Absturz von selbst neu, abgeschottet
  (schreiben darf er nur in seinen Datenordner).
- **Anhalten / Starten:** Angehalten bleibt Zigbee2MQTT auch nach einem Neustart des Pi aus, bis man „Starten“
  drückt. Die Thermostate behalten so lange ihre letzte Einstellung.
- **Zigbee neu starten** (ab 0.4.30): startet Zigbee2MQTT in einem Zug neu, das setzt auch den Stick zurück – ob es
  mit dem Pi startet, bleibt, wie es ist. Den Knopf gibt es unter *Verbindungen › Zigbee* („Neu starten“), in der
  Meldung, wenn eine Lampe nicht geantwortet hat, und am Schalter, wenn er eine Lampe noch nicht direkt schaltet –
  auch unter *Haustechnik*, ohne PIN, darum höchstens alle 5 Minuten. Die Seite wartet, bis Zigbee2MQTT wieder läuft
  (etwa eine halbe Minute). Grund: Am 29.11.2026 kam nach dem neuen Anlernen einer Lampe nichts mehr von ihr an – sie
  schaltete, aber ihre Antworten verwarf der Stick als veraltet (in einer Stunde 530 Mal, sonst 0 bis 4 Mal);
  Anhalten und Starten half sofort.
- **Von selbst neu starten** (ab 0.4.30): Zigbee2MQTT schreibt jede Stunde die Zähler des Sticks ins Protokoll
  (`[NCP COUNTERS]`, Sticks mit EmberZNet wie der SONOFF MG24). Hat der Stick in einer Stunde 50 oder mehr Nachrichten
  als veraltet verworfen, startet die App Zigbee2MQTT von selbst neu – höchstens alle 6 Stunden, nicht während
  Geräte gesucht werden oder eine Firmware eingespielt wird (dann in der nächsten Stunde, wenn es anhält). Das steht
  im Protokoll und unter *Verbindungen › Zigbee* („Zuletzt neu gestartet“). Nur simuliert geprüft – das Zählen mit
  den echten Zahlen vom 29.11.2026.
- **Neues Gerät antwortet nicht** (ab 0.5.2): Die Zähler kommen nur einmal in der Stunde – darum fragt die App jede
  neu angelernte Lampe und Steckdose nach ihrem Zustand, sobald die Suche vorbei ist (und 10 Sekunden nach dem letzten
  Anlernen). Antwortet sie zweimal nicht (je 15 Sekunden), startet Zigbee2MQTT sofort von selbst neu – höchstens alle
  5 Minuten –, danach fragt die App noch einmal. Antwortet das Gerät dann immer noch nicht, steht im Protokoll: einmal
  Strom aus und wieder an, sonst neu anlernen. Unter *Verbindungen › Zigbee* steht dann „von selbst: Ein neues Gerät
  hat nicht geantwortet.“ Thermostate, Fühler, Schalter und Bewegungsmelder fragt die App so nicht – sie schlafen, eine
  Frage würde nichts sagen.
- **Nach einem Neustart** (ab 0.5.2): Am 29.11.2026 meldete sich das Thermostat nach dem Neustart von Zigbee2MQTT gut
  zwei Stunden lang nicht mehr (sonst mindestens alle 30 Minuten), bis jemand seine Taste drückte – die Fragen der App
  kamen nicht bei ihm an. Darum achtet die App nach jedem Neustart von Zigbee2MQTT (von Hand, von selbst, nach einem
  Stromausfall) 70 Minuten lang darauf, dass sich jedes Thermostat, jeder Zigbee-Raumfühler und jeder Bewegungsmelder
  wieder meldet, der sich in den 70 Minuten davor gemeldet hatte. Fehlt eins, steht unter *Haustechnik* zum Beispiel:
  „Das Thermostat „Bad“ meldet sich seit dem Zigbee-Neustart um 08:15 nicht mehr – bitte einmal die mittlere Taste
  am Thermostat drücken.“ (beim Raumfühler und Bewegungsmelder: „bitte kurz die Taste … drücken“). Ab 0.5.17 steht beim
  Thermostat dabei: Blinkt danach das Verbindungszeichen, muss es
  [neu angelernt](#zigbee-funknetz-prüfen-und-gezielt-anlernen) werden – sonst kurz nachsehen, ob „Automatik“ noch an ist,
  denn die Taste schaltet auch zwischen Automatik und Handbetrieb um. Der Hinweis geht,
  sobald sich das Gerät meldet, oder mit „OK“. Lampen und Steckdosen hängen am Strom und finden von selbst zurück,
  Schalter melden sich nur, wenn man sie drückt – auf sie achtet die App dabei nicht. 70 Minuten, weil sich Fühler und
  Bewegungsmelder höchstens stündlich von selbst melden. Nach einem Neustart der App (etwa einem Update) gibt es den
  Hinweis nicht mehr. Nur simuliert geprüft (`tests/test_aftercare.py`).
- **Nach einem Start der App** (ab 0.5.14): Ein Thermostat, das seit dem Start noch nicht geantwortet hat, gilt erst
  nach 5 Minuten als „antwortet nicht“ – so lange darf Zigbee brauchen (nach einem Update Sekunden, nach einem
  Stromausfall Minuten). Bis 0.5.13 stand nach jedem Update im Verlauf jedes Thermostats „Antwortet nicht: Zigbee ist
  auf diesem Pi noch nicht eingerichtet.“ und Sekunden später „Antwortet wieder“: Die App hatte gefragt, bevor Zigbee
  verbunden war. Nur simuliert geprüft (`tests/test_trv.py`).
- **Stick-Firmware aufspielen** (ab 0.5.3; ab 0.5.4 immer die neueste): Unter *Verbindungen › Zigbee* steht, welche
  Firmware der Stick hat (so wie Zigbee2MQTT sie meldet). Welche die neueste ist, schaut der Pi höchstens zweimal am
  Tag in der Firmware-Liste des Herstellers nach – bisher nur für den SONOFF Dongle Plus MG24, in SONOFFs Liste
  (`FIRMWARE_LIST.json` auf dongle.sonoff.tech, bei SONOFFs Flash-Programm im Browser): die neueste stabile
  EmberZNet-Firmware für diesen Stick mit 115200 Baud, die das installierte Zigbee2MQTT schon kennt (bei 2.14 bis
  9.1.x; am 29.11.2026 ist das 9.1.1). Bei SONOFF meldet sich der Pi mit einem neutralen eigenen Namen
  (`zigbee-stick-firmware/1.0`, ab 0.5.5): Den Standardnamen von Python lehnt der Server ab – 0.5.4 zeigte deshalb
  „Hersteller gerade nicht erreichbar“. Ist die neueste neuer als die auf dem Stick, steht daneben zum Beispiel
  „neu: 9.1.1“ und der Knopf **Stick-Firmware aufspielen …** (mit PIN, `POST /api/zigbee/firmware`). Hat der Stick sie schon,
  steht „(neueste)“ daneben; ist die Liste nicht erreichbar, „(Hersteller gerade nicht erreichbar)“. Für andere Sticks
  bietet HoLiTherm nichts an. Beim Drücken schaut der Pi noch einmal in die Liste, lädt die Datei, die dort steht,
  und prüft sie (Größe und SHA-256 aus der Liste); erst dann hält er Zigbee2MQTT an. Über die USB-Leitung bittet er
  die Firmware des Sticks, in ihren Flash-Modus zu wechseln (EZSP `launchStandaloneBootloader`, so beschreibt es
  Silicon Labs; ember-zli macht es genauso), spielt die Datei mit XMODEM auf, startet die neue Firmware, fragt sie
  nach ihrer Version und startet
  Zigbee2MQTT wieder – zusammen etwa zwei bis drei Minuten. Das Netz (Schlüssel, Funkkanal, die Geräte) liegt auf dem Stick getrennt von der Firmware und
  bleibt; Zigbee2MQTT hat dazu eine Sicherung (`coordinator_backup.json`). Klappt etwas nicht, bevor aufgespielt wird,
  läuft der Stick mit der alten Firmware weiter. Bricht es mitten im Aufspielen ab, wartet der Stick in seinem
  Flash-Modus, und Zigbee2MQTT startet nicht – dann noch einmal drücken, der Pi macht dort weiter. **Mit dem echten
  Stick ausprobiert** am 29.11.2026 (mit 0.5.5): Der Pi brachte den SONOFF Dongle Plus MG24 in unter einer Minute von
  EmberZNet 7.4.5 auf 9.1.1; Zigbee2MQTT lief danach wieder, und die angelernten Geräte blieben im Netz. Die Fälle, in
  denen etwas schiefgeht (Abbruch, ein Stick, der schweigt, eine falsche Datei), sind nur simuliert geprüft
  (`tests/test_stick.py`).
- **Startet nicht:** Die Seite sagt es und zeigt die letzten Meldungen von Zigbee2MQTT (Passwörter und Schlüssel
  darin versteckt), daneben „Neu starten“. Meldungen: `journalctl -u holitherm-zigbee2mqtt`.

**Thermostate und Steckdosen anlernen:**

- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Thermostat“ oder „Steckdose“ (bis 0.4.14 **Geräte
  suchen** im Tab „Zigbee“, bis 0.4.13 „Thermostate suchen“). Die App öffnet das Zigbee-Netz von selbst für 3 Minuten,
  zählt herunter und sagt, was zu tun ist. Am Thermostat: Batterien einlegen, das Drehrad unter 5 °C drehen, bis es
  aus ist, dann die mittlere Taste 2 Sekunden drücken, bis das Verbindungszeichen blinkt. Ein Aqara W600 muss vorher
  einmal auf Zigbee umgestellt werden (unten, „Aqara W600“). An einer
  [Steckdose](#zigbee-steckdosen-mit-strommessung): ihre Taste 5 Sekunden halten, bis das blaue Licht langsam blinkt.
  Nach etwa einer Minute steht das Gerät da („✓ angelernt“), und **Weiter** fragt nach Name und Raum (bei einer
  Steckdose: nach ihrer Heizung); ließ es sich nicht anlernen, steht dort **Löschen**. Mehrere Geräte gehen in
  derselben Suche: Nach **Fertig** oder **Später** kommt das nächste dran (ab 0.5.15); wird eins noch angelernt, wartet
  die App darauf. Klappt es nicht, das Gerät zum Anlernen näher an den Pi bringen – oder ab 0.5.17 unter **Anlernen
  über** eine Zigbee-Steckdose in seiner Nähe wählen
  ([Funknetz](#zigbee-funknetz-prüfen-und-gezielt-anlernen)). **Abbrechen** oder das letzte
  **Fertig** schließt das Zigbee-Netz wieder. Ist Zigbee noch nicht eingerichtet, führt der Ablauf zu „Verbindungen“ ›
  „Zigbee-Funk“.
- **Löschen** (unter „Geräte“, bei einem Thermostat oder einer Steckdose) meldet es im Zigbee-Netz ab. Antwortet es
  nicht (es schläft oder ist zu weit weg), bietet die Seite **Trotzdem löschen** an: Dann vergisst der Pi es, ohne auf
  die Antwort zu warten. Eine gelöschte Steckdose gehört danach auch zu keiner Heizung und keinem Raum mehr.
- **Wie die App mit Zigbee2MQTT spricht:** über Mosquitto (MQTT), nur auf dem Pi selbst und mit Passwort – mit einem
  kleinen eigenen MQTT-Baustein (`heizapp/mqtt.py`, nur Python-Standardbibliothek).
- Was weder Thermostat noch Steckdose der App ist (etwa ein Gerät, das sich nicht anlernen ließ), steht unter
  „Geräte“ in **Weitere Zigbee-Geräte**, ebenfalls mit **Löschen**.
- „Zigbee-Funk“ gibt es nur auf dem Pi (mit `install.py` eingerichtet); ein älterer Pi bekommt es über den
  Update-Knopf.

**Thermostate steuern** (ab 0.4.8):

- Jedes angelernte Thermostat steht unter *Einrichtung › Geräte* bei den Heizungen – mit Batterie, Funkqualität,
  Störungen und wann es sich zuletzt gemeldet hat. Dort bekommt es einen Namen und einen Raum. In `heizungen.conf`
  steht es nie; Name und Raum merkt sich die App in `data.json`, auch wenn es kurz aus dem Zigbee-Netz verschwindet.
  Neue kommen mit **+ Gerät hinzufügen** dazu (bis 0.4.14 „+ Heizung“).
- Unter *Haustechnik* und unter *Räume* geht alles wie bei der AeroFlow: kälter/wärmer, Ausschalten/Einschalten,
  Wieder nach Plan, volle Kraft (Boost, 30 Minuten), Heizplan senden. Ein Raum darf AeroFlow-Heizungen und
  Thermostate mischen.
- Ein Befehl braucht ein paar Sekunden, weil das Thermostat nur alle paar Sekunden beim Stick nachfragt. Er gilt erst
  als angekommen, wenn Zigbee2MQTT den neuen Wert vom Thermostat meldet; sonst sagt die App, dass es nicht
  geantwortet hat.
- **Heizpläne:** Die App schreibt den Plan des Raums in Plan 1 des Thermostats. Zwischen den Zeitfenstern hält das
  Thermostat seinen Frostschutz – wie die AeroFlow. Es kann höchstens 12 Wechsel am Tag; passt ein Plan nicht, sagt
  die App das vorher und sendet nichts. Ab 0.5.39 stellt sie beim Senden auch gleich die Temperatur ein, die der Plan
  jetzt vorsieht (in den zwei Minuten vor einem Wechsel schon die danach): Eine von Hand eingestellte hielte das
  Thermostat sonst bis zum nächsten Wechsel. Weiß der Pi nicht, wie spät es ist – nach einem Stromausfall ohne Internet
  –, lässt die App das aus.
- **Kalibrieren** geht in Schritten von 0,2 °C bis ±10 °C: nach dem eigenen Thermometer oder ab 0.5.36 nach einem
  bestimmten Raumfühler. Das Thermostat misst am Heizkörper, und solange der warm ist, ist es dort wärmer als in der
  Raummitte: Es ist zufrieden, und der Raum bleibt zu kühl. Nach dem Kalibrieren zeigt es, wie warm es im Raum ist. Für
  das Thermostat ist es damit auf einmal kälter – danach heizt es womöglich erst einmal kräftig auf. Den Kalibrierlauf
  mit der Shelly Pill gibt es nur für AeroFlow-Heizungen.
- **Warum es auf den Moment ankommt** (ab 0.5.38, „Erst, wenn es passt“): In den Aufzeichnungen zweier SONOFF vom
  20. bis 28.12.2026 zeigten beide am Tag etwa 1 °C zu viel und kurz nach dem Aufheizen bis 1,9 °C. Nachts und am frühen
  Morgen, mit kaltem Heizkörper, war es umgekehrt: Wer um 6 Uhr kalibrierte, hätte das eine um 0,8 °C in die falsche
  Richtung verstellt. An diesen Aufzeichnungen gerechnet lag die Korrektur am 27.12. im Schnitt 0,16 °C neben dem, was
  am Tag gepasst hätte, und nie mehr als 0,4 °C; ohne zu warten im Schnitt 0,5 °C und bis 1,65 °C. Deshalb rechnet die
  App nach „Jetzt kalibrieren“ noch einmal nach. Steht ein SONOFF nicht auf „Gleichmäßig“, dauert es bis zur genauen
  Korrektur immer mindestens eine halbe Stunde: Von selbst sagt es zu selten, wie warm es ist; ab dem Drücken fragt die
  App es alle fünf Minuten.
- **Laufend nachstellen** (ab 0.5.36, ein Häkchen beim Kalibrieren nach einem Raumfühler im selben Raum): Je kälter es
  draußen ist, umso wärmer ist der Heizkörper, und umso mehr zeigt das Thermostat zu viel. Eine feste Korrektur passt
  deshalb nur bei ähnlichem Wetter. Mit dem Häkchen vergleicht die App jede Minute, was Raumfühler und Thermostat
  messen. Passt die Korrektur im Mittel der letzten drei Stunden um 0,3 °C und mehr nicht, stellt sie sie nach:
  höchstens 0,4 °C auf einmal, höchstens einmal in der Stunde, nie über ±4 °C hinaus. Es zählen nur ruhige Minuten:
  derselbe Sollwert seit einer Stunde, kein offenes Fenster, kein Boost, nicht aus, nicht die Absenkung in der Nacht,
  und das Thermostat höchstens 1 °C vom Sollwert weg. Meldet sich der Raumfühler nicht, oder liegt er inzwischen in
  einem anderen Raum, bleibt die Korrektur, wie sie ist; der Grund steht unter „Kalibrierung“. **Nicht mehr
  nachstellen** beendet es, ebenso jedes andere Kalibrieren. Fällt der Pi aus, regelt das Thermostat mit der letzten
  Korrektur weiter.
- **Batterie:** Bei 20 % oder weniger – oder wenn das Thermostat selbst warnt – steht unter *Haustechnik* „Batterie im
  Thermostat bald wechseln“.
- **Erreichbar** ist ein Thermostat, solange es sich in den letzten 2 Stunden gemeldet hat. Nach 30 Minuten Stille
  fragt die App einmal nach seiner Temperatur. Schweigt es länger, einmal die mittlere Taste drücken. Blinkt dann das
  Verbindungszeichen, hat es sein Netz verloren und muss neu angelernt werden – ab 0.5.17 steht dafür **Neu anlernen …**
  bei ihm (*Geräte*); Name, Raum und Einstellungen bleiben. Die Taste schaltet auch zwischen Automatik und Handbetrieb um:
  danach in der App nachsehen (gelernt am 21.12.2026 an einem echten SONOFF).
- Die Uhr der Thermostate stellt Zigbee2MQTT.
- **Regelung** (*Einrichtung › Geräte*, Zeile „Regelung“ mit den Knöpfen „Ab Werk“, „Sanft“, „Stufen“ und
  „Gleichmäßig“). Hat das Thermostat noch nicht gesagt, wie es regelt, fragt die App es danach (höchstens alle 30
  Minuten).
  - **Ab Werk:** Das Thermostat öffnet das Ventil ganz, bis die Temperatur erreicht ist, und schließt es dann ganz.
  - **Sanft** (ab 0.4.9) schaltet seine eigene „smarte Regelung“ ein: Es öffnet das Ventil nur so weit wie nötig – wie
    ein normaler Thermostatkopf.
  - **Stufen** (ab 0.4.11): Es bleibt beim Wechsel zwischen auf und zu, aber sanfter; die Temperatur hält das
    Thermostat weiter selbst. **Stufe** 1–5 legt fest, wie weit das Ventil beim Heizen höchstens aufgeht (20, 40, 60,
    80 oder 100 %). **In Pausen** ist es ganz zu oder bleibt einen Spalt offen (5, 10 oder 15 %). **Spielraum** sagt,
    wie weit die Temperatur unter das Ziel fallen darf, bevor es wieder aufmacht: 1 °C wie ab Werk oder enger 0,6, 0,4
    oder 0,2 °C. Beim ersten Mal stellt die App Stufe 3 (60 %), Pausen 5 % und Spielraum 0,4 °C ein. Welche Werte am
    besten passen, muss man ausprobieren. Mit „Sanft“ gelten die Stufen nicht; wer danach wieder „Stufen“ drückt,
    bekommt die zuletzt eingestellten Werte. „Ab Werk“ stellt 100 %, zu und 1 °C wieder her. Ab 0.5.33 schickt die App
    immer alle drei Werte zusammen, auch wenn sich nur einer ändert: Kommt einer allein, geht das Ventil womöglich erst
    beim nächsten Wechsel zwischen Heizen und Pause weiter auf.
  - **Gleichmäßig** (ab 0.5.7): wie ein normaler Thermostatkopf, der sein Ventil gleich weit offen hält – damit der
    Heizkörper gleichmäßig warm bleibt, statt zwischen weit auf und fast zu zu wechseln. Zwischen 0,5 °C zu kalt und
    0,6 °C zu warm rührt sich das Ventil nicht. Ist es mehr, stellt die App es ein kleines Stück nach (ab 0.5.42): ab
    0,5 °C zu kalt 2 % weiter auf, ab 0,9 °C 3 %; ab 0,6 °C zu warm 1 % weiter zu, ab 1,1 °C 3 %. Dafür fragt sie das
    Thermostat alle 5 Minuten nach der Temperatur.
    Wie weit das Ventil im Grunde offen sein muss, lernt sie: War es zwei ruhige Stunden lang im Schnitt mindestens
    0,3 °C zu kühl, geht es von da an 1 % weiter auf; war es im Schnitt mindestens 0,5 °C zu warm, 1 % weiter zu – außer
    diese kleinere Öffnung war in den letzten 24 Stunden schon einmal zu wenig. Ist es 1 °C zu warm, stellt sie sofort
    weniger und alle 30 Minuten wieder, solange es so bleibt. Geht es mehrmals nacheinander in dieselbe Richtung, werden
    die Schritte größer (2, 3, dann je 5 %). Die passende Öffnung merkt sie sich je eingestellter Temperatur (bis zu 12)
    und nimmt für eine neue die der nächsten. Beim ersten Mal beginnt sie mit der Öffnung, die das Thermostat in den
    letzten drei Stunden im Schnitt hatte, sonst mit 25 %. Unter „Ventil“ und „Gelernt“ steht, wie weit es gerade offen
    ist und was die App gelernt hat; das Protokoll nennt jede Änderung mit ihrem Grund, nur das kleine Nachstellen
    nicht.
    Ganz auf geht das Ventil nur, wenn es 2 °C zu kalt ist (etwa morgens, wenn der Plan hochschaltet), bis es warm ist;
    ganz zu nur, wenn es 2 °C zu warm ist (etwa abends), ausgeschaltet oder das Fenster offen. Das merkt sich die App
    auch über einen Neustart. Wird es dazwischen einmal 1 °C zu kalt, heizt das Thermostat von selbst, bis es warm ist –
    ab 0.5.42 aber nur ein Stück weit offen: 30 %, wo sonst bis 10 % reichen. (Wo schon 3 % reichen, ist es außerdem so
    gut wie zu, solange es 0,6 °C und mehr zu warm ist.)
    **Kommt kein warmes Wasser**, etwa weil die Heizung im Haus nachts absenkt, hilft es nicht, das Ventil weiter zu
    öffnen. Ab 0.5.42 lernt die App dann nichts Falsches: Wird es trotz offenem Ventil immer kälter, oder wird es nach
    dem Aufmachen erst nach mehr als einer halben Stunde wärmer, bleibt die gelernte Öffnung, wie sie war.
    **Fällt der Pi aus** (oder der Stick, oder der Funk), hält das Thermostat die Temperatur ab 0.5.23 allein: In seinen
    Pausen bleibt es so weit offen wie zuletzt, und wird es 1 °C zu kalt, heizt es, bis es warm ist. Sein Heizplan und
    seine Uhr laufen weiter. Man hört dann wieder öfter, wie es auf- und zugeht, bis der Pi wieder da ist. Fällt er am
    Tag aus, macht es dabei ab 0.5.42 nur das Stück weit auf; am nächsten Morgen dauert es dann länger, bis es warm ist.
    Bis 0.5.22 behielt es die zuletzt gesendeten kleinen Öffnungen, zum Beispiel 5 und 0 % – damit wäre es morgens und
    bei Frost womöglich nicht mehr warm geworden.
    Eine andere Regelung beendet „Gleichmäßig“ (auch „sanft“ auf der Seite von Zigbee2MQTT); das Gelernte bleibt für das
    nächste Mal. Während eines Firmware-Updates und solange die App danach zurückstellt, schickt sie nichts.
    **Ab 0.5.33 ruhiger.** Von 0.5.23 bis 0.5.32 schickte die App nur den einen Wert, der sich änderte. Damit ging das
    Ventil zu, aber nicht wieder auf: Es wurde kälter, bis das Thermostat bei 1 °C zu kalt selbst ganz aufmachte – so
    steht es in den Aufzeichnungen zweier echter Thermostate, vier- bis sechsmal am Tag. Jetzt schickt sie immer alle
    drei Werte zusammen. So bekam es ein echtes Thermostat am 23.12.2026 zur Probe: fünfmal eine neue Öffnung für die
    Pausen, bei 23,7 bis 24,3 °C und 24 °C Sollwert – es blieb jedes Mal in seiner Pause, und nach dem Öffnen wurde es
    wieder wärmer.
    **Ab 0.5.42 noch ruhiger.** Vorher ging alles in Schritten von 5 %. An einem echten Heizkörper war das Ventil damit
    abwechselnd zu und 5 % offen, 17- bis 19-mal am Tag (26. bis 28.12.2026). Versuche dort zeigten: 2 % sind so gut wie
    zu, 4 % heizen fast wie 5 % – es kommt auf jedes Prozent an. In gerechneten Räumen nach diesen Aufzeichnungen
    wechselt es mit den neuen Regeln zwischen 9 und 22 Uhr nur noch 3- bis 4-mal zwischen zu und offen, der Motor fährt
    ein gutes Drittel des Weges, und die Temperatur schwankt nicht mehr als vorher. Das ist nur gerechnet und simuliert,
    ebenso der Ausfall des Pi: Ob der echte Motor jedem einzelnen Prozent folgt, zeigt erst ein echtes Thermostat – etwa
    im Ruhe-Vergleich.
- **Ventil** (ab 0.5.7, Zeile „Ventil“ und im [Verlauf](#verlauf-und-kosten), ab 0.5.23 auch unter *Haustechnik* und
  beim Raum): wie weit das Ventil gerade offen ist. Das Thermostat meldet das nicht selbst; die App nimmt die Werte,
  die es bekommen hat: beim Heizen die Öffnung fürs Heizen, sonst die für die Pausen. Bei „Sanft“ findet das
  Thermostat die Öffnung selbst – dann steht dort nichts. Mit „Gleichmäßig“ zählt als „geheizt“, solange das Ventil
  mindestens 3 % offen ist und warmes Wasser durchlassen kann. Bis 0.5.41 zählte es erst ab der gelernten Öffnung: Die
  Heizzeiten werden mit 0.5.42 deshalb länger, ohne dass mehr geheizt wird.
- **Ruhe-Vergleich** (ab 0.5.42, Knopf „Ruhe-Vergleich ›“ unter *Einrichtung › Geräte › Heizungen*): wie ruhig jedes
  Zigbee-Thermostat läuft, sieben Tage nebeneinander; ‹ und › blättern um eine Woche. Er rechnet mit dem
  [Verlauf](#verlauf-und-kosten), auch mit dem von vor dem Update. Für jeden Tag steht dort:
  - **Auf oder zu:** wie oft das Ventil zuging oder wieder auf. 0 ist am besten: Das warme Wasser floss die ganze Zeit.
    Ein Tipp auf die Zahl öffnet den Verlauf dieses Tages.
  - **Motorweg:** wie weit der Motor dabei gefahren ist, in Prozent. 100 % ist einmal von ganz zu bis ganz auf.
  - **Abweichung:** wie weit die Temperatur am Thermostat im Schnitt neben der eingestellten lag.
  - **Gezählt:** wie viele Stunden dafür gelten. Es zählt von 6 bis 22 Uhr, wenn es seit zwei Stunden warm ist: Das
    Aufheizen am Morgen und das Absenken am Abend sollen das Ventil ja bewegen, und nachts liefert die Heizung im Haus
    oft kein warmes Wasser. Nach einer anderen eingestellten Temperatur und nach einem offenen Fenster beginnt das
    Warten neu. Wird es nicht warm, zählt es nach vier Stunden trotzdem. Ist es aus, zählt es nicht.

  „Zu“ heißt, dass kaum noch warmes Wasser durchkommt: beim SONOFF unter 3 %, beim Aqara W600 unter 20 % (war er offen,
  erst unter 15 %). Der W600 meldet seine Öffnung; beim SONOFF gelten die Werte, die es bekommen hat, und bei „Sanft“
  gibt es deshalb nur die Abweichung. Wer zwei Thermostate vergleichen will, hängt sie am besten nacheinander ein paar
  Tage an denselben Heizkörper: Einer, der schon mit wenigen Prozent warm wird, macht es jedem schwer.
- **Firmware einspielen** (ab 0.4.9, Zeile „Firmware“): Liegt bei Zigbee2MQTT eine neue Firmware bereit, spielt der
  Knopf sie über Funk ein. Das dauert 10 bis 100 Minuten; das Thermostat heizt dabei weiter und startet am Ende kurz
  neu. Die Seite zeigt, wie weit es ist. Es geht immer nur ein Thermostat zur Zeit und nur mit mindestens 70 %
  Batterie, wie Zigbee2MQTT es rät.
- **Nach dem Update** (ab 0.4.10): Das echte Thermostat hatte nach seinem Update „sanft“ vergessen und stand auf Aus.
  Deshalb merkt sich die App vor dem Einspielen Regelung (ab 0.4.11 auch die Stufen), Aus/Automatik/Ein, Heizplan,
  Korrektur und Frostschutz – auch was während des Updates in der App eingestellt wird – und stellt alles eine Minute
  nach dem Update wieder ein.
  Klappt das nicht, versucht sie es noch zweimal im Abstand von 5 Minuten; dann steht auf der Seite, was zu prüfen
  ist. Das Protokoll sagt, was das Thermostat nach dem Update gemeldet hat und was die App zurückgestellt hat.

**Aqara W600** (ab 0.5.9): Das Heizkörperthermostat W600 von Aqara (Modell WT-A03E) geht in der App wie ein SONOFF –
mit diesen Unterschieden:

- **Auf Zigbee umstellen:** Ab Werk funkt der W600 über Matter (Thread). Darüber meldet er nicht, wie weit sein Ventil
  offen ist, und er nimmt keinen Raumfühler an. Deshalb kommt er über Zigbee an den Pi. Dafür muss er **zuerst** in der
  Aqara-App umgestellt werden: dort als neues Gerät hinzufügen und „Zigbee“ wählen (dafür braucht es ein Handy mit
  Bluetooth und ein Aqara-Konto). Vorher findet der Pi ihn nicht – auch nicht, wenn man die mittlere Taste 10 Sekunden
  hält: Das löscht nur sein Netz. Danach sucht er ein Zigbee-Netz und wird angelernt wie ein SONOFF (*+ Gerät hinzufügen
  › Thermostat*); wenn nicht, die mittlere Taste 10 Sekunden halten, bis das Verbindungszeichen blinkt. Zeigt er „F1“,
  kennt er sein Ventil noch nicht: an den Heizkörper schrauben und die Taste 3-mal drücken. Den Thread-Stick braucht er
  nicht.
- **Heizplan** (ab 0.5.24 auf dem W600 selbst): „Senden“ im Raum stellt ihn auf „Automatik“ und gleich auf die
  Temperatur, die der Plan jetzt vorsieht. In den Minuten danach überträgt die App ihm den Plan: erst die Temperaturen,
  dann alle sieben Tage als kleines Paket, das er sich wie eine Firmware abholt. So lange schaltet die App nach dem
  Plan. Ist er angekommen, steht unter „Heizpläne“ „auf dem Thermostat“, und der W600 schaltet selbst um – auch wenn der
  Pi aus ist. Klappt es dreimal nicht, sagt die Seite das, und die App schaltet weiter; „Senden“ versucht es noch
  einmal. Ein Plan, der mit einer älteren Version gesendet wurde, bleibt bei der App, bis man wieder „Senden“ drückt.
- **Was auf ihn passt:** höchstens 5 verschiedene Temperaturen (der Frostschutz zwischen den Zeitfenstern zählt mit), 7
  Wechsel am Tag und mindestens 15 Minuten dazwischen. Passt ein Plan nicht, sagt die App warum und stellt selbst zu
  jeder Wechselzeit die Temperatur ein. Ist dann der Pi aus, bleibt der W600 auf der zuletzt eingestellten.
- **Nachgesehen:** Nutzer berichten, dass Zeitpläne beim W600 manchmal ausbleiben. Die App sieht deshalb nach jedem
  Wechsel nach. Hat er nach 3 Minuten nicht umgeschaltet, fragt sie ihn und stellt eine Minute später die Temperatur
  selbst ein; das steht dann in seinem Verlauf.
- **Von Hand und Boost:** Was jemand zwischen zwei Wechseln ändert – am Rad oder in der App –, gilt bis zum nächsten
  Wechsel. Volle Kraft (Boost) stellt 30 °C ein und nach der Boost-Zeit wieder die Temperatur nach Plan oder die von
  vorher (war er aus, wieder Aus). Führt er den Plan selbst, endet sie auch ohne den Pi.
- **Wochenplan ab Werk:** Auf einem neuen W600 läuft schon ein Wochenplan. Solange er läuft, gilt eine Temperatur aus
  der App nur zwei Stunden, dann übernimmt der Wochenplan wieder. Ab 0.5.23 schaltet die App ihn deshalb eine Minute
  nach dem Anlernen aus; bis der Heizplan der App kommt, hält der W600 seine Temperatur. Schaltet jemand ihn danach auf
  der Seite von Zigbee2MQTT wieder ein, bleibt er an, und beim W600 steht „Sein eigener Wochenplan ist eingeschaltet“.
- **Ventil:** Der W600 sagt, wie weit sein Ventil offen ist. Die App fragt ihn alle 5 Minuten danach; die Antwort
  steht unter *Haustechnik* und beim Raum („Ventil 35 % offen“, ab 0.5.23), unter „Ventil“ mit der Uhrzeit der Messung
  und im [Verlauf](#verlauf-und-kosten). Ein Wert gilt 15 Minuten.
- **Regelung** (ab 0.5.36): „Ab Werk“ oder „Gleichmäßig“. Stellen lässt sich sein Ventil nicht, nur fragen, wie weit es
  offen ist; „Sanft“ und „Stufen“ gibt es bei ihm deshalb nicht.
  - **Ab Werk:** Er regelt allein und hält sein Ventil schon von sich aus fast gleich weit offen. In den Aufzeichnungen
    eines echten W600 macht er allerdings je 0,1 °C, die fehlen, nur etwa 0,2 % weiter auf: Einmal blieb es zehn Stunden
    lang 0,5 °C zu kühl.
  - **Gleichmäßig:** Er regelt weiter selbst, und die App hilft in kleinen Schritten nach. War es eine ruhige Stunde
    lang im Schnitt 0,3 °C und mehr zu kühl, nimmt sie 0,2 °C von seiner Temperatur-Korrektur weg: Dann hält er den Raum
    für kühler und macht etwas weiter auf. War es zu warm, umgekehrt. Es ist nie mehr als 1 °C, und nach jeder Änderung
    lässt sie ihn eine halbe Stunde in Ruhe. Was gepasst hat, merkt sie sich je eingestellter Temperatur (bis zu 12).
    Solange er aufheizt oder es 0,5 °C und mehr zu warm ist, nimmt sie weg, was ihn mehr heizen ließe. Wie viel gerade
    nachgestellt ist, steht unter „Regelung“; um so viel zeigt er selbst weniger oder mehr an als die App. Fällt der Pi
    aus, regelt er damit allein weiter. „Ab Werk“ nimmt alles Nachgestellte wieder weg.
- **Regelt nach** („eigenem Fühler“ oder „Raumfühler“): Liegt im selben Raum ein Raumfühler (Shelly Pill oder Zigbee),
  kann der W600 nach ihm regeln statt nach seinem eigenen Fühler am Heizkörper. Die App schickt ihm dann alle 15 Minuten
  den Wert des Raumfühlers, nach einer Änderung um 0,2 °C schon nach 5 Minuten. Sie nimmt nur Werte, die höchstens 10
  Minuten alt sind, bei mehreren Fühlern im Raum den Mittelwert. Kommt 75 Minuten lang kein Wert an, nimmt der W600
  wieder seinen eigenen Fühler, und bei ihm steht „Wert vom Raumfühler kam nicht an“. „eigenem Fühler“ stellt ihn wieder
  auf seinen eigenen Fühler zurück. Nutzer berichten allerdings, dass er mit der Firmware 0.0.0_2848 den Wert des
  Raumfühlers nur anzeigt und weiter nach seinem eigenen Fühler regelt (Zigbee2MQTT #33267, Stand Dezember 2026); ob
  0.0.0_3452 das kann, ist nicht bekannt. Auf eine Korrektur reagiert sein Ventil laut denselben Nutzern: Dann hilft es,
  ihn nach dem Raumfühler zu kalibrieren.
- **Ventil einmessen:** Nach dem Anbau oder wenn er nicht richtig regelt: Der W600 fährt sein Ventil einmal ganz auf
  und zu. Das dauert ein paar Minuten, und er brummt dabei; danach steht dort „eingemessen“. Der echte fing danach am
  28.12.2026 bei 0 % an und öffnete in 45 Minuten nur auf 5 %, obwohl es ihm 2,5 °C zu kühl war. Auf eine neue
  Temperatur dagegen geht er in ein, zwei Minuten auf ein Drittel. Ab 0.5.40 stellt die App sie deshalb neu ein: zehn
  Minuten nach dem Drücken für drei Minuten so niedrig, dass es ihm warm genug ist, dann wieder wie vorher. Das sieht
  man nur an seiner Anzeige; auf der Seite und im Verlauf bleibt die richtige stehen. Stellt in den zehn Minuten jemand
  oder der Plan eine andere ein, ist es nicht nötig; bei offenem Fenster wartet die App.
- **Kalibrieren** geht in Schritten von 0,1 °C bis ±5 °C, ab 0.5.36 auch nach einem bestimmten Raumfühler und mit
  „Laufend nachstellen“ wie bei den SONOFF-Thermostaten – solange er nach seinem eigenen Fühler regelt. Er meldet seine
  Temperatur nur in halben Grad; genauer wird der Vergleich damit nicht. Auch bei ihm kommt es auf den Moment an. Als
  geheizt zählt bei ihm ab 0.5.40 erst, wenn das Ventil mindestens 20 % offen ist: So weit war der echte in fünf Tagen
  immer, wenn er heizte; mit 5 bis 11 % nach dem Einmessen wurde es an ihm noch kälter.
- **Befehle:** Er schläft und fragt nur etwa alle 5 Sekunden nach Neuem; manche Befehle gehen dabei verloren. Die App
  schickt einen Befehl deshalb bis zu dreimal, bis Zigbee2MQTT den neuen Wert meldet; sonst sagt sie, dass er nicht
  geantwortet hat. Einen Wechsel des Plans, der nicht ankam, versucht sie nach 2 Minuten noch einmal.
- **Neue Firmware** (ab 0.5.24): Zigbee2MQTT sieht nur nach, wenn ein Gerät danach fragt. Die App fragt deshalb einmal
  am Tag für den W600 nach; dabei lädt Zigbee2MQTT seine Firmware-Liste von GitHub. Gibt es dort eine neuere als seine,
  steht unter „Firmware“ der Knopf „Firmware einspielen …“ – von selbst wird nichts eingespielt. Eine ältere bietet die
  App nicht an: Am 23.12.2026 stand in der Liste 0.0.0_2848, das gekaufte Gerät kam mit 0.0.0_3452.
- **Neue Firmware mit der Aqara-App** geht auch, wenn die Liste keine hat: mittlere Taste 10 Sekunden halten, in der
  Aqara-App neu hinzufügen und „Thread“ wählen; die Taste wieder 10 Sekunden halten, noch einmal hinzufügen und „Zigbee“
  wählen; danach hier neu anlernen. Wählt man gleich wieder „Zigbee“, bleibt laut Nutzern die alte Version darauf.
- **Nach einem Firmware-Update** stellt die App Korrektur, Frostschutz, Kindersicherung, Fenster-Erkennung, Ein/Aus und
  die Temperatur wieder ein – wie bei den SONOFF. Den Heizplan überträgt sie neu (ab 0.5.24); bis er da ist, schaltet
  sie.
- **Am echten W600 gesehen** (23.12.2026): Nach dem Umstellen mit der Aqara-App war er in 16 Sekunden angelernt. Auf die
  Frage nach dem Ventil antwortet er, und nach einer neuen Temperatur kam die neue Öffnung auch ohne Frage. Das Ventil
  öffnet, der Heizkörper wird warm (Firmware 0.0.0_3452). Beim ersten Heizplan ging ein Befehl verloren; der zweite
  Versuch der App kam nach 24 Sekunden an. Ab Werk lief sein eigener Wochenplan, und der erste Heizplan der App
  schaltete ihn aus. Solange er nach seinem eigenen Fühler regelt, meldet er dessen Wert zusätzlich als 0 °C; die App
  zeigt ab 0.5.23 den richtigen. Mit 0.5.24 kam der Heizplan beim ersten Versuch in 3 Sekunden auf ihm an, und er führt
  ihn seitdem selbst: Zur Wechselzeit schaltete er von allein um, abends um 22 Uhr auf 15 °C und morgens um 6 Uhr auf
  20 °C. Auf die Frage nach neuer Firmware kam „keine da“.
- **Nur simuliert geprüft** (`tests/test_w600.py`): das Nachsehen und der Boost ohne den Pi, das Einspielen einer
  Firmware, dass die App den Wochenplan ab Werk von selbst ausschaltet, Regeln nach dem Raumfühler, „Ventil einmessen“
  mit dem Neu-Einstellen danach und Kalibrieren; ebenso „Gleichmäßig“ und „Laufend nachstellen“
  (`tests/test_korrektur.py`).

### Wird es nicht warm?

Ab 0.5.37 sieht die App jede Minute nach, ob es in den Räumen mit Zigbee-Thermostat auch warm wird, und meldet zweierlei
– auf dem Startbild, unter *Haustechnik* und im Protokoll. **OK** braucht keine PIN.

- **Wird nicht wärmer** (rot): Das Thermostat misst mindestens 1 °C zu wenig, sein Ventil ist seit drei Stunden offen
  (10 % und mehr), und trotzdem ist es keine 0,3 °C wärmer geworden. Dann kommt am Heizkörper wohl kein warmes Wasser
  an: Die Heizung im Haus ist aus, im Heizkörper ist Luft, oder der Stift im Ventil klemmt. Betrifft es mehrere Räume,
  stehen alle in einer Meldung – dann liegt es eher an der Heizung im Haus. Nach **OK** kommt sie erst wieder, wenn es
  zwischendurch warm war oder das Ventil zu.
- **Kühler als eingestellt** (gelb): Das Thermostat ist zufrieden, laut Raumfühler fehlen aber im Schnitt der letzten
  drei Stunden mindestens 0,7 °C. Dann misst es am Heizkörper zu viel und heizt zu wenig; Kalibrieren hilft
  (*Einrichtung › Geräte*), bei wechselndem Wetter mit „Laufend nachstellen“. Dafür braucht der Raum einen Raumfühler.
  Hat er mehrere, gilt der, nach dem das Thermostat zuletzt kalibriert wurde, sonst der wärmste. Nach **OK** meldet die
  App es für diesen Raum erst wieder, wenn sich die Korrektur ändert.
- **Warum erst nach drei Stunden?** In den Aufzeichnungen dreier echter Thermostate vom 18. bis 27.12.2026 kam das warme
  Wasser an Wochenenden und Feiertagen später als der Heizplan. Bis zu 85 Minuten lang wurde es morgens nicht wärmer,
  ohne dass etwas fehlte.
- **Was nicht zählt:** Fenster offen, aus, [inaktiv](#funktionen-der-einrichtung) (ab 0.5.39), Urlaub, volle Kraft und
  ein Thermostat, das sich nicht meldet. Danach geht es von vorn los, ebenso nach einem Neustart der App. „Kühler als
  eingestellt“ entfällt, solange die App „Laufend nachstellt“ oder ein W600 nach dem Raumfühler regelt – ab 0.5.38 auch,
  solange sie mit dem Kalibrieren wartet, bis es passt. AeroFlow-Heizungen haben kein Ventil; für sie gibt es beides
  nicht.
- **Aufs Handy** kommt beides ab 0.5.45, wenn eins [angemeldet](#meldungen-aufs-handy) ist. Sonst erfährt es nur, wer
  auf die Seite sieht.
- **Schnittstelle:** In `GET /api/state` hat jedes Thermostat `cold` (`"offen"`, `"kuehl"` oder `null`); unter `notices`
  stehen `kalt` (alle Räume zusammen) und `kuehl-<Raum>`, beide mit `brief` (Überschrift und kurzer Text für das
  Startbild). Ohne PIN: `POST /api/notices/kalt/ok` und `POST /api/notices/kuehl-<Raum>/ok`.
- **Geprüft** am 27.12.2026 nur an Aufzeichnungen, gerechnet und simuliert: In den Aufzeichnungen dreier echter
  Thermostate (18, 8 und 5 Tage) hätte sich „Wird nicht wärmer“ einmal gemeldet, am Tag, an dem ein W600 angebaut und
  auf 24 °C gestellt wurde. „Kühler als eingestellt“ wäre bei den beiden im selben Raum fast jeden Tag gekommen; dort
  war es wirklich 0,6 bis 1,6 °C zu kühl. Im gerechneten Raum meldet sich ein Ausfall der Heizung am Nachmittag nach
  drei bis knapp fünf Stunden, einer in der Nacht am Vormittag, einmal erst mittags. **Noch nicht geprüft:** ein echter
  Ausfall.

## Netzwerk: alle Geräte in einem Bild

Ab 0.5.28. *Einrichtung › Verbindungen › Netzwerk* zeigt, wie alles zusammenhängt – ähnlich der Heimnetz-Übersicht eines
Routers: links der Pi mit seiner Adresse, von ihm gehen Linien zu den Geräten. Ein Tipp auf ein Gerät öffnet seine Karte
unter *Geräte*.

- **Die Linien:** Durchgezogen ist ein Kabel, gestrichelt ist Funk. Unter der Linie steht, womit das Gerät spricht
  (Zigbee, WLAN, Kabel, Thread), darüber, wie gut der Funk auf diesem Stück ist: **0 heißt kein Empfang, 10 sehr gutes
  Signal, ab 4 reicht es**. Ab 7 ist die Linie grün, ab 4 gelb, darunter rot und gepunktet. Am Kabel steht das Tempo.
- **Ohne Zahl** ist eine Linie, wenn das Gerät nicht sagt, wie gut es empfängt. Das ist bei den AeroFlow-Heizungen, bei
  Kameras und bei Matter-Geräten so.
- **Zigbee:** Was über eine Steckdose oder Lampe funkt, steht hinter ihr. Welchen Weg ein Gerät nimmt, weiß die App erst
  nach **Funknetz prüfen** (der Knopf steht unter dem Bild, siehe [nächster
  Abschnitt](#zigbee-funknetz-prüfen-und-gezielt-anlernen)). Vorher stehen alle Zigbee-Geräte unter „Weg noch nicht
  bekannt“, danach nur die, die keine Station genannt hat oder die sich seither neu verbunden haben.
- **Heimnetz:** Dahinter steht alles, was der Pi über den Router erreicht, dazu der Name des WLANs und die Adresse des
  Routers. **Ob ein Gerät am Router selbst oder an einem Repeater hängt, weiß die App nicht** – das zeigt nur der
  Router. Hat eine Shelly-Steckdose auch Matter, steht sie nur einmal da.
- **Thread:** Matter-Geräte mit eigenem Funknetz. Ob sie über den Thread-Router dieses Pi oder über den eines Apple TV
  oder HomePod gehen, weiß die App nicht.
- **Rot mit „keine Verbindung“** ist, was die App gerade nicht erreicht. Bei Schaltern und Kameras merkt sie das nicht:
  Ein Schalter schläft zwischen zwei Drücken, und mit einer Kamera spricht sie nur, solange jemand das Bild ansieht.
  Bei einer Heizung, die [inaktiv](#funktionen-der-einrichtung) ist (ab 0.5.39), steht nur „inaktiv“.
- **Woher die Zahl im WLAN kommt:** Shelly-Steckdosen und Shelly Pills sagen bei jeder Abfrage, wie stark sie das WLAN
  hören (RSSI in dBm), beim Pi steht es im Linux-Kern. 10 ist ab −50 dBm, 7 ab −67, 4 ab −76, 2 ab −85. WLAN und Zigbee
  messen verschieden; gleich ist, was die Zahl bedeutet.
- **Es kostet keinen Funk:** Das Bild entsteht aus dem, was die App ohnehin weiß. Sie fragt dafür kein Gerät.
- **Geprüft:** auf dem echten Pi am 24.12.2026: Alle 18 Geräte standen an der richtigen Stelle, und die Prüfung des
  Funknetzes war nach 42 Sekunden fertig, obwohl eine Lampe keinen Strom hatte. Sonst nur simuliert, mit
  `tests/test_netzbild.py` und in der Demo in Chromium und WebKit (der Technik von Safari), auf Handy- und Mac-Breite.
  Noch nicht geprüft: auf einem echten iPhone.
- **Schnittstelle** (mit PIN): `GET /api/network` nennt unter `pi` den Pi selbst, unter `zigbee`, `home.devices` und
  `thread` die Geräte und unter `unknown` die mit unbekanntem Weg. Je Gerät: `id`, `name`, `kind`, `room`, `link`
  (`zigbee`, `wifi`, `lan`, `thread`), `score` (0 bis 10), `gone` (warum es nicht erreichbar ist), `note` und `devices`
  (was über dieses Gerät geht).

## Zigbee-Funknetz prüfen und gezielt anlernen

Ab 0.5.17. Ein Zigbee-Gerät mit Batterie (Thermostat, Fühler, Schalter, Bewegungsmelder) funkt entweder direkt zum Pi
oder über eine **Station** in seiner Nähe: eine Zigbee-Steckdose oder eine Zigbee-Lampe – die haben Strom und reichen
Nachrichten weiter. Beim Anlernen sucht es sich eine davon aus und bleibt bei ihr, bis es sie verliert. Hängt ein
Thermostat an einer Lampe, die jemand an der Wand ausschaltet, hat es so lange keine Verbindung.

- **Funknetz prüfen** (*Einrichtung › Verbindungen › Netzwerk*, unter dem Bild; bis 0.5.27 unter *Zigbee-Funk*):
  Zigbee2MQTT fragt den Stick und jede Steckdose und Lampe nacheinander, welche Geräte sie hören. Das dauert bis zu zwei
  Minuten, mit einer Lampe ohne Strom auch länger, und so lange reagieren die Zigbee-Geräte träge oder gar nicht. Darum
  prüft die App nur auf den Knopf, nie von selbst – und nicht, während Geräte gesucht werden oder eine Firmware
  eingespielt wird. Die Seite darf dabei zu.
- **Was dann da steht:** Im [Bild](#netzwerk-alle-geräte-in-einem-bild) hängt jedes Gerät an der Station, über die es
  funkt, und an jeder Linie steht, wie gut der Funk auf diesem Stück ist (bis 0.5.27 war das eine Liste). Steckdosen und
  Lampen suchen sich ihren Weg selbst und wechseln ihn; geht eine vermutlich über eine andere, steht „Weg geschätzt“
  dabei. Wer nicht antwortet, ist rot mit „keine Antwort bei der Prüfung“ (meist eine Lampe ohne Strom). Ein Gerät, das
  keine Station nennt, und eins, das sich seither neu verbunden hat, steht unter „Weg noch nicht bekannt“.
- **Die letzte Prüfung bleibt** (ab 0.5.28), auch wenn die App oder der Pi neu startet oder ein Update kommt. Sie liegt
  in `zigbee-funknetz.json` neben `data.json`. Bis 0.5.27 war sie nach jedem Neustart weg.
- **Von 0 bis 10** (ab 0.5.18): Wie gut der Funk ist, steht als Zahl an jeder Linie – 0 heißt kein Empfang (keine
  Antwort), 10 sehr gut. Ab 4 reicht er, darunter ist er schwach. Unter dem Bild steht das **Ergebnis**: die Zahl der
  schwächsten Verbindung im Netz und welche das ist. Die Zahl kommt aus dem Messwert der Funkchips (LQI, höchstens 255):
  4 ab 40, 7 ab 100, 10 ab 200. Ab 40 nennt die Hilfe von Zigbee2MQTT eine Verbindung brauchbar; der SONOFF MG24 meldet
  niedrigere Werte als sein Vorgänger, und nach SONOFFs Messung kommen Befehle auch damit ohne merkliche Verzögerung an.
  Jeder Chip misst etwas anders, darum taugt die Zahl vor allem zum Vergleichen, etwa vor und nach dem Umstecken. Manche
  Stationen sagen nicht, wie gut sie ein schlafendes Gerät hören; dann steht dort keine Zahl. In 0.5.17 stand statt der
  Zahl „gut“, „mittel“ oder „schwach“, so wie weiter in den Listen unter *Geräte*.
- **Tipps:** Ist der Funk schwach oder hängt ein Gerät mit Batterie an einer Lampe, sagt die Seite, was hilft – eine
  Steckdose näher an die Geräte oder an den Pi stecken oder ein Gerät über eine andere Station anlernen – mit dem Knopf
  **„…“ neu anlernen …** gleich dabei.
- **Anlernen über** (bei **+ Gerät hinzufügen** für Thermostat, Raumfühler, Schalter, Bewegungsmelder und Briefkasten):
  ab Werk „automatisch“. Mit **Ändern** wählt man den Pi selbst, eine Steckdose oder eine Lampe; dann lässt nur diese
  Station neue Geräte herein. Antwortet sie nicht, sagt es die Seite. Am besten ist eine Zigbee-Steckdose in der Nähe
  des Geräts. Lampen und Steckdosen haben diese Wahl nicht: Sie wechseln ihren Weg ohnehin.
- **Neu anlernen …** (an einem Tipp und bei einem Thermostat, das sich nicht mehr meldet): Name, Raum und Einstellungen
  bleiben. Ein SONOFF dreht man zum Anlernen auf „aus“. Darum merkt sich die App bei jeder Suche, wie die Thermostate
  eingestellt sind (Regelung, Modus und Temperatur, Heizplan, Korrektur, Frostschutz), und stellt es an einem neu
  angelernten etwa 20 Sekunden später wieder ein – wie nach einem Firmware-Update, mit bis zu drei Versuchen. Das steht
  beim Thermostat unter *Geräte* und in seinem Verlauf. Einen Schalter koppelt die App beim nächsten Druck neu, und ein
  Raumfühler, der auf 0,2 °C gestellt war, wird es wieder.
- **Geprüft:** Auf dem echten Pi lief die erste Prüfung am 22.12.2026 mit 0.5.17 ohne Fehler, mit 11 Geräten in weniger
  als zwei Minuten. Die SONOFF-Steckdose (S60ZBTPF) nannte für die Geräte, die über sie funken, echte Werte (109 bis
  221), und eine Lampe ohne Strom stand unter „Keine Antwort“. Nur simuliert geprüft – mit erfundenen Netzkarten und
  nachgebauten Geräten (`tests/test_funknetz.py`) und in der Demo – sind die Tipps, **Anlernen über** und **Neu anlernen
  …**. Zwei echte IKEA-Lampen (FLOALT) sagen über die Geräte, die über sie funken, keinen brauchbaren Wert (sie melden
  255); dort steht deshalb keine Zahl. Offen ist, ob sich echte Geräte immer über die gewählte Station anmelden.
- **Schnittstelle** (mit PIN): `POST /api/zigbee/check` startet die Prüfung und antwortet sofort (409, wenn gerade etwas
  anderes läuft); `POST /api/zigbee/search` nimmt neben `on` auch `via`: `"pi"` oder die IEEE-Adresse einer Steckdose oder
  Lampe. In `GET /api/zigbee` steht unter `net.check`: `running`, `seconds`, `error`, `at` und `result` – mit `stations`
  (je Station `id`, `name`, `kind`, `lqi`, `strength`, `score`, `over` und ihre `devices`, ab 0.5.28 auch `via`, die
  Station davor, und `hop`, die Zahl für das Stück bis zu ihr), `silent`, `unknown`, `changed`, `stick_silent`, `worst`
  (die schwächste Verbindung: `score` und `text`) und `tips`; unter `net.search.via` die gewählte Station. Im
  [Protokoll](#protokoll-wenn-etwas-schiefgeht) steht jede Prüfung in einer Zeile mit den gemessenen Zahlen.

## Zigbee-Steckdosen mit Strommessung

Ab 0.4.14. Die AeroFlow meldet keinen Verbrauch. Eine Zigbee-Steckdose mit Strommessung zwischen Wanddose und Heizung
misst, was die Heizung wirklich zieht. Das geht nur bei Heizungen mit Stecker, nicht bei Festanschluss.

- **Welche:** gebaut für die SONOFF S60ZBTPF (16 A, Schuko, etwa 14 €, Stand 25.11.2026). Andere gehen auch, wenn Zigbee2MQTT sie mit
  einem Schalter und einer Leistungsmessung (`power`) kennt; Steckdosenleisten mit mehreren Schaltern nicht.
- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Steckdose“ (bis 0.4.14 unter *Einrichtung › Zigbee*
  mit **Geräte suchen**), an der Steckdose die Taste 5 Sekunden halten. Sie heißt dann „Steckdose“ mit den letzten
  vier Zeichen ihrer Adresse und steht unter *Geräte › Steckdosen* – mit an/aus, Watt, „heute … kWh“ und ihrer
  Heizung. Eine Steckdose ist keine Heizung; bei den Heizungen steht sie nicht.
- **Zuordnen:** im letzten Schritt „Wohin?“ oder später an der Steckdose unter *Geräte › Steckdosen* die Heizung
  wählen (bis 0.4.14 unter *Räume › Strom und Kosten*; ab 0.4.19 bei „Angeschlossen“ erst „Heizung“). Nur AeroFlow-Heizungen, jede Steckdose höchstens bei einer
  Heizung und jede Heizung an höchstens einer Steckdose. Dabei stellt die App die Steckdose so ein, dass sie nach einem
  Stromausfall wieder angeht – sonst bliebe die Heizung kalt. Ist sie gerade nicht zu erreichen, sagt die App das;
  dann die Heizung später noch einmal wählen. Ab 0.4.17 kann eine Steckdose ohne Heizung auch nur einem Raum gehören
  (etwa mit einem anderen Gerät daran) – siehe [Strom der Steckdosen](#strom-der-steckdosen-in-viertelstunden).
- **Messen:** Solange die Heizung heizt und die Steckdose mehr als 50 W durchlässt, merkt sich die App alle
  10 Sekunden den Wert (höchstens die letzte Stunde Heizen, nur im Speicher – nach einem Neustart misst sie neu).
  Nach einer Minute Heizen steht unter der Heizung „Beim Heizen gemessen: etwa … W“ (der mittlere Wert, einzelne
  Ausreißer zählen nicht; zu sehen unter *Verbrauch* › **Strompreis und Leistung einstellen …**). **Übernehmen** trägt
  ihn als Leistung ein; gespeichert ist er erst mit **Speichern**.
- **Ausgeschaltet:** Die Taste der Steckdose schaltet sie aus – dann hat die Heizung keinen Strom. Das steht unter
  *Haustechnik*, mit dem Knopf **Steckdose einschalten** (ohne PIN). Ausschalten kann man sie in der App nur unter
  *Geräte › Steckdosen* › **Schalten** (ab 0.4.18, zum Testen); gehört sie zu einer Heizung, fragt die App vorher nach.
- **Name** (ab 0.4.18): *Geräte › Steckdosen* › Name › **Ändern …**. Der Name einer Zigbee-Steckdose steht nur in der
  App (`data.json`, `plug_names`); ihr Name in Zigbee2MQTT bleibt, wie er ist. Leer gelassen heißt sie wieder
  „Steckdose“ mit den letzten vier Zeichen ihrer Adresse. Wird sie im Zigbee-Netz entfernt, vergisst die App den Namen.
- **Funk:** Eine Steckdose am Strom gibt das Zigbee-Signal weiter; Thermostate weiter weg erreichen den Pi dann
  besser.
- **Bekannt** (Zigbee2MQTT, Stand 25.11.2026): Bei der S60ZBTPF kann der Leistungswert minutenlang hängen bleiben,
  während Strom und Energie weiterlaufen (Issue 33770); dann kommt eine Weile kein neuer Messwert dazu.
- **Nur simuliert geprüft:** Wie oft und wie genau die echte Steckdose meldet, zeigt sich erst am Gerät.
- **Schnittstelle:** `PUT /api/plugs/<Kennung>/heater` (`{"heater": "<Heizung>"}`, `null` für keine; mit PIN, ab
  0.4.15) ordnet eine Steckdose zu; `PUT /api/costs` nimmt dafür weiterhin auch `plugs`
  (`{"<Heizung>": "<IEEE-Adresse>"}`, `""` für keine); `POST /api/heaters/<id>/plug/on` schaltet die Steckdose einer Heizung ein (ohne PIN); in `GET /api/state` stehen
  `plugs` und je Heizung `plug` (mit `id` und `kind`: `zigbee` oder `wifi`). Ab 0.4.18, beide mit PIN und für Zigbee-
  wie WLAN-Steckdosen: `POST /api/plugs/<Kennung>/switch` (`{"on": true}` oder `false`) schaltet,
  `PUT /api/plugs/<Kennung>/name` (`{"name": "…"}`, leer für keinen) benennt um.

## WLAN-Steckdosen mit Strommessung

Ab 0.4.14. Dasselbe wie mit einer [Zigbee-Steckdose](#zigbee-steckdosen-mit-strommessung), nur ohne Zigbee-Stick: eine
Shelly-Steckdose im WLAN. Die App fragt sie direkt im Heimnetz (wie die Pill) – ohne Cloud und ohne Konto.

- **Welche:** gebaut für die **Shelly Plug M Gen3** (S3PL-30110EU, Schuko, 13 A, bis 3.000 W, etwa 10 €, Stand
  26.11.2026); die größte AeroFlow hat 2.450 W. Andere Shelly-Steckdosen ab Generation 2 mit Strommessung gehen auch,
  wenn sie die Leistung der Heizung vertragen (die Plug S Gen3 nur 2.500 W); Steckdosenleisten mit mehreren Schaltern
  nicht. Nicht passend: Tapo, Tuya/Smart Life und Meross – sie lassen sich nicht einfach ohne Cloud lesen. Hat eine
  Steckdose das Matter-Zeichen, geht sie ab 0.5.20 auf diesem Weg: [Matter-Geräte](#matter-geräte).
- **Ins WLAN bringen:** einstecken. Eine neue Steckdose öffnet ein eigenes WLAN, dessen Name mit „Shelly“ beginnt
  (sonst in der ersten Minute die Taste 5 Sekunden halten, bis sie blau blinkt). Mit dem Handy hinein, im Browser
  192.168.33.1 öffnen und das Heim-WLAN eintragen. Kein Passwort für die Steckdose einschalten – dann kann die App sie
  nicht lesen. Danach das Handy zurück ins Heim-WLAN: Solange es im WLAN der Steckdose ist, erreicht es die App nicht
  („Keine Verbindung zur Heizungs-App“). Kommt man zur App zurück oder antwortet sie wieder, sucht sie von selbst noch
  einmal – ebenso bei der Pill.
- **Übernehmen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Steckdose“ (bis 0.4.14 **Steckdosen suchen** unter
  *Geräte › Steckdosen*). Die App fragt jede Adresse im Heimnetz (ein paar Sekunden); bei der Steckdose **Übernehmen**,
  dann ihre Heizung oder ihren Raum wählen. Ab 0.4.17 heißt sie in der App so wie in der Shelly-App (ihr Gerätename);
  hat sie dort keinen, „WLAN-Steckdose“ mit den letzten vier Zeichen ihrer Kennung. Einen neuen Namen aus der Shelly-App
  übernimmt die App beim nächsten Suchen, sonst nach höchstens 10 Minuten (`/shelly`, das auch eine Steckdose mit
  Passwort beantwortet). Suchen und Übernehmen lesen nur. **Löschen** nimmt sie wieder aus der App; die Steckdose selbst
  bleibt, wie sie ist – an oder aus.
- **Name** (ab 0.4.18): *Geräte › Steckdosen* › Name › **Ändern …** schreibt den Namen in die Steckdose
  (`Sys.SetConfig`) – die Shelly-App zeigt ihn dann auch. Leer gelassen löscht ihn dort; dann heißt sie wieder
  „WLAN-Steckdose“ mit den letzten vier Zeichen ihrer Kennung.
- **Zuordnen, Messen, Ausgeschaltet:** wie bei der Zigbee-Steckdose – die Heizung an der Steckdose wählen (*Geräte ›
  Steckdosen*); dabei stellt die App die Steckdose auf „nach Stromausfall an“. „heute … kWh“ rechnet die App aus dem
  Zähler der Steckdose (sein Stand bei der ersten Abfrage des Tages steht in `data.json`).
- **Lesen:** alle 10 Sekunden (`Shelly.GetStatus`); die MAC-Adresse muss passen. Antwortet sie nicht mehr unter ihrer
  Adresse (der Router kann ihr eine neue geben), sucht die App sie höchstens alle 15 Minuten im Heimnetz und merkt sich
  die neue Adresse. Antwortet sie eine Minute lang nicht, steht das bei der Steckdose.
- **Schreiben** nur drei Dinge: `Switch.Set` (**Steckdose einschalten** unter *Haustechnik*; ab 0.4.18 an und aus
  unter *Geräte › Steckdosen* › **Schalten**), `Switch.SetConfig` mit `initial_state: on` (beim Speichern) und ab
  0.4.18 `Sys.SetConfig` mit dem Namen. Vorher prüft die App, dass unter der Adresse wirklich diese Steckdose
  antwortet.
- **Nur simuliert geprüft:** Die Steckdose spielt `tests/fake_shelly.py` so, wie Shellys Dokumentation sie beschreibt.
  Wie die echte Plug M Gen3 antwortet, zeigt sich erst am Gerät. Umbenennen und Ausschalten (ab 0.4.18) sind am
  echten Gerät noch nicht ausprobiert.
- **Schnittstelle:** `POST /api/plugs/discover` sucht, `POST /api/plugs` (`{"plug": "<Kennung>"}`) übernimmt,
  `DELETE /api/plugs/<Kennung>` entfernt, `PUT /api/plugs/<Kennung>/heater` ordnet zu, ab 0.4.18
  `POST /api/plugs/<Kennung>/switch` schaltet und `PUT /api/plugs/<Kennung>/name` benennt um (alle sechs mit PIN);
  die Kennung ist hier `shellyplugmg3-…`.

## Matter-Geräte

Ab 0.5.20 (in Arbeit). Steckdosen und Lampen mit dem Matter-Zeichen lassen sich direkt am Pi anlernen und schalten – im
Heimnetz und über Thread, ohne Cloud und ohne Konto. Dafür braucht der Pi ein Zusatzprogramm, das er auf Knopfdruck lädt.
Zigbee braucht man dafür nicht.

- **Welche:** Steckdosen, auch doppelte, und Lampen – an und aus, dazu Helligkeit, Lichtfarbe und Farbe, soweit die Lampe
  das kann –, auch hinter einer Matter-Bridge. Misst eine Steckdose den Strom, zählt er wie bei jeder anderen Steckdose.
  Andere Matter-Geräte (Fühler, Schalter, Bewegungsmelder, Thermostate) lassen sich anlernen, die App kann damit aber noch
  nichts anfangen; sie sagt es dann. Der Aqara W600 kommt über [Zigbee](#zigbee-thermostate-in-arbeit) an den Pi.
- **Matter-Programm einrichten:** *Einrichtung › Verbindungen › Matter*, **Matter-Programm einrichten …** (mit PIN,
  `POST /api/matter/setup`). Das Programm ist matter-server 1.6.2 aus dem freien Projekt matter.js. Der Pi lädt es mit
  seinen 182 Bausteinen von npmjs.org (etwa 21 MB) und prüft jeden mit der Prüfsumme aus `matter/package-lock.json`;
  Installationsskripte der Bausteine führt er nicht aus. Node.js nimmt er vom Zigbee-Funk; fehlt es, lädt er es von
  nodejs.org (weitere 58 MB). Er braucht ein 64-Bit-System, IPv6 und 700 MB Platz auf der Speicherkarte. Das Programm läuft
  als Dienst `holitherm-matter` unter einem eigenen Benutzer, nie als root, und startet mit dem Pi. Klappt das erste
  Einrichten nicht, räumt der Pi alles wieder weg. Bringt HoLiTherm später eine neuere Version mit, bietet die Seite sie an;
  startet die neue nicht, läuft die alte weiter.
- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Matter-Gerät“ und den Matter-Code eintragen
  (`POST /api/matter/pair`): 11 Ziffern beim QR-Code – auf dem Gerät, in der Anleitung oder auf der Schachtel. Es gehen auch
  die langen Codes mit 21 Ziffern und der Text im QR-Code („MT:…“).
  - Ein Gerät mit **WLAN** zuerst mit der App des Herstellers ins Heim-WLAN bringen. Das WLAN-Passwort gibt HoLiTherm
    nicht weiter.
  - Ein neues Gerät mit **Thread** findet der Pi über sein Bluetooth. Er gibt ihm den Zugang zum Funknetz seines
    Thread-Routers ([unten](#thread-stick-und-router)).
  - Ist es schon in **Apple Home, Google Home oder Alexa**, schaltet man dort beim Gerät den Kopplungsmodus ein und
    nimmt den Code, den diese App zeigt. Danach gehört es zu beiden – auch ein Thread-Gerät, das an einem Apple TV oder
    HomePod hängt (ab 0.5.21, siehe unten).

  Zum Schluss bekommt es wie jedes andere Gerät einen Namen und einen Raum, eine Steckdose auch, was an ihr hängt.
- **Im Alltag** steht es zwischen den anderen Geräten: Lampen auf der Kachel ihres Raums mit „Licht an“, „heller“ und
  „dunkler“, unter „Einstellen ›“ und bei „Licht bei Bewegung“, Steckdosen mit an und aus, Watt und „heute … kWh“. Auch eine
  AeroFlow kann an einer Matter-Steckdose hängen. Drückt man einen [Schalter](#licht-schalter) des Raums, schaltet die App
  die Matter-Lampen mit – nur, solange der Pi läuft; die Zigbee-Lampen schaltet der Schalter weiter selbst.
- **Dieselbe Steckdose auf zwei Wegen:** Manche Steckdosen – zum Beispiel von Shelly – sprechen WLAN und Matter
  gleichzeitig. Ist so eine schon als WLAN-Steckdose in der App, erkennt die App sie an ihrer Geräteadresse (MAC). Schalten
  lässt sie sich dann auf beiden Wegen; ihr Strom zählt nur einmal, bei der WLAN-Steckdose.
- **Thread-Geräte an einem Apple TV oder HomePod** (ab 0.5.21): Sie bleiben in dessen Funknetz, einen eigenen
  Thread-Stick braucht der Pi für sie nicht. Der Apple TV sagt im Heimnetz an, auf welchem Weg man sie erreicht. Linux
  überhört das von sich aus: Bis 0.5.20 fand der Pi solche Geräte, erreichte sie aber nicht. `install.py` ändert das
  beim Einrichten des Matter-Programms und beim Update (`accept_ra_rt_info_max_plen` in
  `/etc/sysctl.d/60-holitherm-matter.conf`, nur für LAN und WLAN). Kümmern sich NetworkManager oder systemd-networkd um
  IPv6, nehmen sie den Weg auch ohne das an. Geprüft ist es in einem Linux wie auf dem Pi, mit einem nachgebauten Apple
  TV und einer nachgebauten Lampe dahinter – **noch nicht mit einem echten Apple TV oder HomePod.**
- **Keine Verbindung:** Antwortet ein Gerät nicht auf einen Befehl, steht es auf „keine Verbindung“, bis es sich wieder
  meldet. Hat eines zehn Minuten nichts gesagt, fragt die App nach.
- **Was das Matter-Programm darf:** Bedienen lässt es sich nur auf dem Pi, von der App (über einen Socket, den nur sie und
  root öffnen dürfen). Im Heimnetz spricht es Matter – verschlüsselt, über einen Port, den es bei jedem Start neu wählt –
  und sucht Geräte über mDNS (UDP 5353). Ins Internet geht es nicht: Die Zertifikate der Hersteller bringt es mit, neue
  Firmware für Geräte lädt es nicht. Die Codes der Geräte und der Schlüssel des Funknetzes stehen nie in „Protokoll
  speichern“.
- **Anhalten und Entfernen:** beides unter *Verbindungen › Matter*. An ihren eigenen Tasten gehen die Geräte weiter.
  Auch nach „Entfernen …“ bleiben die Schlüssel des Matter-Netzes und die angelernten Geräte in
  `/var/lib/holitherm-matter` gespeichert: Neu eingerichtet sind sie wieder da. Die Einstellung für den Weg zu einem
  Apple TV nimmt „Entfernen …“ zurück. Ein einzelnes Gerät meldet **Löschen** unter *Geräte* oder in der Liste
  „Matter-Geräte“ ab (`POST /api/matter/devices/<Nummer>/remove`); in anderen Apps bleibt es. War es dabei nicht zu
  erreichen, muss man es vor dem nächsten Anlernen zurücksetzen. Meldungen: `journalctl -u holitherm-matter`.
- **Geprüft** am 22.12.2026 in einem Linux wie auf dem Pi (Debian 13, 64-Bit-ARM) mit dem echten Matter-Programm, aber
  mit nachgebauten Geräten und nachgebautem Bluetooth: Einrichten, Anlernen im Heimnetz und über Bluetooth, Schalten,
  Geräte ohne Strom, Absturz und Neustart, Wechsel zwischen LAN und WLAN, Update von 0.5.19, Entfernen und neu
  Einrichten. Das nachgebaute Thread-Gerät nahm den Zugang zum Funknetz an, sprach danach aber über das Heimnetz. **Auf
  einem echten Pi 4** läuft das Programm seit dem 22.12.2026 (eingerichtet in 53 Sekunden). Das erste echte Gerät, eine
  Shelly Plug M Gen3 im WLAN, war dort in 8 Sekunden angelernt; sie meldet an oder aus und ihre Leistung, und die App
  erkannte in ihr die WLAN-Steckdose, die sie schon kannte. **Noch nicht geprüft: ein echtes Gerät über Matter schalten,
  ein neues über das Bluetooth des Pi anlernen und Matter über den Thread-Funk.**

### Thread: Stick und Router

Matter-Geräte mit Thread funken nicht im WLAN, sondern in einem eigenen Funknetz. Der Pi spannt es mit einem zweiten Stick
auf; für Matter-Geräte im WLAN oder LAN braucht man beides nicht, auch nicht für Geräte im Funknetz eines Apple TV oder
HomePod.

- **Thread-Stick** (ab 0.5.8): Steckt neben dem Zigbee-Stick ein zweiter SONOFF Dongle Plus MG24, erscheint unter
  *Verbindungen › Matter* (bis 0.5.19 unter „Zigbee-Funk“) der Abschnitt „Thread-Stick“ – erst, wenn Zigbee2MQTT mit
  seinem Stick eingerichtet ist, damit der erste Stick immer der Zigbee-Stick wird. **Als Thread-Stick einrichten …**
  (mit PIN, `POST /api/zigbee/thread`) lädt aus derselben Liste wie beim Zigbee-Stick, der von SONOFF, die neueste
  stabile Thread-Firmware für den Stick („OpenThread RCP“ mit 115200 Baud; am 18.12.2026 ist das 2.4.4), prüft sie
  (Größe und SHA-256) und spielt sie auf dem gleichen Weg auf wie die Zigbee-Firmware: Der Stick kommt von SONOFF mit
  EmberZNet, das ihn in seinen Flash-Modus schickt. Danach fragt der Pi die neue Firmware in ihrer eigenen Sprache
  (Spinel, wie OpenThread sie beschreibt) nach ihrer Version und merkt sich den Stick als Thread-Stick
  (`/var/lib/holitherm-thread/stick.json`). Den Zigbee-Stick fasst das nie an – Zigbee2MQTT läuft in der Zeit weiter –,
  und „Zigbee einrichten“ nimmt den Thread-Stick nicht. **Mit dem echten Stick ausprobiert** am 22.12.2026 (mit 0.5.18):
  Der Pi brachte einen zweiten SONOFF Dongle Plus MG24 in 24 Sekunden von der Zigbee-Firmware 7.4.5 auf die
  Thread-Firmware 2.4.4. Eine neuere Thread-Firmware kann der Pi später nur aufspielen, wenn die Firmware auf dem Stick
  ihren Flash-Modus selbst öffnet; ob SONOFFs 2.4.4 das kann, ist noch nicht ausprobiert. Berichte auf GitHub sagen, sie
  stürze mehrmals am Tag ab oder bleibe hängen – deshalb zählt HoLiTherm die Aussetzer (siehe Thread-Router).
- **Thread-Router** (ab 0.5.19): Er spannt über den Thread-Stick das Funknetz auf, in dem Matter-Geräte mit Thread
  funken, und verbindet es mit dem Heimnetz. Am besten läuft er ein paar Tage, bevor man solche Geräte kauft: An den
  Aussetzern sieht man, ob der Stick zuverlässig funkt.
  - **Einrichten:** *Verbindungen › Matter › Thread-Router*, **Thread-Router einrichten …** (mit PIN,
    `POST /api/zigbee/router`). Das dauert etwa eine halbe Minute und lädt nichts aus dem Internet: Das Programm
    (OpenThread Border Router 2026.11.0) bringt HoLiTherm mit, `install.py` prüft seine Prüfsumme. Es läuft als Dienst
    `holitherm-thread-router` unter dem eigenen Benutzer `holitherm-thread`, nie als root, und startet mit dem Pi. Klappt
    das erste Einrichten nicht, räumt der Pi alles wieder weg und zeigt die Meldungen des Routers.
  - **Funknetz:** Den Schlüssel würfelt der Router; der Name ist „HoLiTherm-“ mit vier Zeichen. Als Funkkanal nimmt er
    von 15, 20 und 25 den, auf dem der Stick am wenigsten hört – nie den von Zigbee. Root behält eine Kopie des Netzes
    (`/var/lib/holitherm-thread/network.json`, nur für root lesbar): Nach dem Entfernen oder mit einem anderen Stick
    kommt dasselbe Netz wieder, und Geräte darin müssten nicht neu angelernt werden. Der Schlüssel steht nie im Status,
    auf der Seite oder in „Protokoll speichern“.
  - **Was sich im Heimnetz ändert:** Der Pi reicht IPv6 zwischen dem Heimnetz und dem Funknetz weiter und sagt den
    Geräten im Heimnetz, dass der Weg ins Funknetz über ihn führt. Einen Weg ins Internet bietet er nicht an. Eigene
    Adressen vergibt er nur, wenn es im Heimnetz sonst keine IPv6-Adressen gibt. **Anhalten** und **Entfernen** machen
    das rückgängig. Hat der Pi LAN und WLAN, nimmt der Router die Verbindung, die steht, zuerst das Kabel; fällt sie aus,
    startet er mit der anderen neu.
  - **Aussetzer:** Die App fragt den Router alle 5 Sekunden, ob sein Funknetz steht. Fehlt es zweimal hintereinander, zählt
    das als Aussetzer; die Seite nennt die Zahl und von den letzten zehn Uhrzeit, Dauer und Grund. Nicht gezählt wird,
    solange der Router angehalten ist oder gerade an ihm gearbeitet wird. „Stick-Fehler“ zählt der Router selbst, seit dem
    letzten Start des Pi: So oft hat der Stick nicht geantwortet oder ist von selbst neu gestartet. Kurze
    Störungen fängt der Router selbst ab, ohne dass das Netz ausfällt. Ist der Stick abgezogen, wartet der Router auf ihn.
  - **Woraus das Programm gebaut ist:** `thread/bauen.sh` baut es aus dem veröffentlichten Quelltext nach, mit denselben
    Paketen Byte für Byte gleich. Die Lizenzen seiner Teile stehen in `thread/LIZENZEN.txt`. Es läuft nur auf 64-Bit-ARM
    (Raspberry Pi mit 64-Bit-System). Meldungen: `journalctl -u holitherm-thread-router`.
  - **Geprüft** in einem Linux wie auf dem Pi (Debian 13, 64-Bit-ARM) mit dem echten Router, aber mit nachgebautem Stick
    und dem simulierten Funk von OpenThread: Einrichten, Abstürze und Hänger des Sticks, Abziehen, Neustart, Entfernen, und
    dass ein Rechner im Heimnetz ein Gerät im Funknetz findet und erreicht. **Mit dem echten Stick** läuft er auf einem
    Pi 4 seit dem 22.12.2026 (eingerichtet in 14 Sekunden, Funkkanal 20). Ein Matter-Gerät hing noch nicht daran, und wie
    zuverlässig der Stick auf Dauer funkt, muss sich erst zeigen.

## Kameras

Ab 0.5.25. HoLiTherm zeigt das **Livebild** von Kameras, die es im Heimnetz als RTSP herausgeben, zum Beispiel der Aqara
G100. Das Bild geht von der Kamera zum Pi und von dort zu dem Gerät, das es gerade zeigt – nicht über eine Cloud. In
ihrer eigenen App und in Apple Home bleibt die Kamera, wie sie ist.

- **Nur ansehen:** Ton, Aufnahmen, Schwenken und Meldungen bei Bewegung gibt es nicht. HoLiTherm speichert kein Bild,
  auch kein einzelnes.
- **Beim Antippen:** Von sich aus holt HoLiTherm kein Bild. Es kommt erst, wenn jemand unter *Video* **Bild ansehen ›**
  antippt (oder in der Einrichtung unter *Geräte › Kameras*). Es geht aus, wenn man es schließt oder die Seite verlässt,
  und spätestens nach 5 Minuten; **Weiter ansehen** holt es wieder. Sieht niemand zu, ist der Pi nicht mit der Kamera
  verbunden. Kam zuletzt kein Bild, steht das auf der Karte der Kamera.
- **Vorschaubild** (ab 0.5.31): Mit diesem Schalter auf der Karte läuft das Livebild dort ohne Antippen, klein und ohne
  die Grenze von 5 Minuten; ein Tipp darauf macht dasselbe Bild groß. Anfangs ist er aus. Er gilt für alle Geräte im
  Haus, und jeder zu Hause darf ihn umlegen, auch ohne PIN. Beim Ausschalten enden die kleinen Bilder überall sofort.
  - Das kleine Bild läuft nur, solange *Video* offen und die Karte zu sehen ist – nicht in einem anderen Tab und nicht
    bei gesperrtem Bildschirm. Einmal in der Stunde holt die Seite es neu, das dauert ein paar Sekunden.
  - Auf einer Seite laufen bis zu vier Kameras zugleich; auf den anderen Karten steht „Zum Ansehen antippen“. Das steht
    auch da, wenn ein Gerät Videos nicht von selbst abspielt, zum Beispiel ein iPhone im Stromsparmodus.
  - Fällt die Kamera aus, steht der Grund auf der Karte, und die Seite versucht es von selbst wieder, spätestens jede
    Minute. Das Protokoll nennt den Ausfall nur einmal in der Stunde.
  - Sehen mehrere Geräte zu, holt der Pi das Bild trotzdem nur einmal von der Kamera. Ein Handy braucht dabei mehr Akku:
    Chrome lässt auf Android den Bildschirm an, solange ein größeres Bild läuft, Safari auf dem iPhone nicht (so steht
    es in den Quelltexten der beiden, ausprobiert ist es nicht).
- **Wer es sieht:** jeder, der HoLiTherm zu Hause öffnet, auch ohne PIN. **Über die
  [Fernhilfe](#fernhilfe-nur-wenn-die-bewohner-es-erlauben) gibt es nie ein Bild**, auch kein Vorschaubild und auch
  nicht in der Einrichtung; hinzufügen und löschen lässt sich eine Kamera auch von dort. Eine Kamera nur mit
  Einverständnis aller aufnehmen, die dort wohnen.
- **Kamera-Programm einrichten:** *Einrichtung › Verbindungen › Kameras*, **Kamera-Programm einrichten …** (mit PIN,
  `POST /api/camera/setup`) – oder gleich beim Hinzufügen der ersten Kamera. Das Programm ist go2rtc 1.11.0. Der Pi lädt
  es von GitHub (etwa 5 MB) und nimmt es nur, wenn die Prüfsumme stimmt. Er braucht ein 64-Bit-System und 50 MB Platz;
  das dauert meist unter einer Minute. Klappt das erste Einrichten nicht, räumt der Pi alles wieder weg. Bringt
  HoLiTherm später eine neuere Version mit, bietet die Seite sie an; startet die neue nicht, läuft die alte weiter.
- **Kamera hinzufügen:** zuerst in der App der Kamera **RTSP** einschalten. Bei der Aqara G100 heißt der Punkt „RTSP“
  oder „RTSP LAN Preview“; fehlt er, dort die Firmware der Kamera aktualisieren. Dann in HoLiTherm *Einrichtung ›
  Geräte* › **+ Gerät hinzufügen** › „Kamera“ und drei Angaben eintragen, die die App der Kamera zeigt: **IP-Adresse**,
  **Benutzername** und **Passwort**. Den Rest findet HoLiTherm ab 0.5.26 selbst: Es sucht das Bild erst dort, wo Aqara
  es hat (Anschluss 8554), dann am üblichen Anschluss 554 dort, wo TP-Link Tapo, Reolink, Hikvision, Dahua, INSTAR und
  eufy es haben. Für andere Kameras lässt sich statt der IP die ganze Adresse eingeben, die ihre App zeigt
  (`rtsp://192.168.178.50:554/…`). HoLiTherm nimmt die Kamera erst auf, wenn ein Bild kommt; sonst sagt es, woran es
  liegt.
- **Feste Adresse:** In der FRITZ!Box bei der Kamera „Diesem Netzwerkgerät immer die gleiche IPv4-Adresse zuweisen“
  ankreuzen, sonst findet HoLiTherm sie eines Tages nicht mehr. Hat sie doch eine neue IP oder ein neues Passwort:
  **Ändern …** neben der Adresse unter *Geräte › Kameras*. Was man dort leer lässt, bleibt, wie es war.
- **Aqara G100:** Sie bietet drei Bilder an (`ch1` mit 1080p, `ch2` mit 720p, `ch3` mit 360p). HoLiTherm nimmt immer das
  mittlere, auch wenn man eine der Adressen einträgt. Nutzer berichten nämlich, dass das große bei manchen G100 nach
  einer Weile nicht mehr kommt und dass die Kamera drei Bilder zugleich nicht schafft (Stand Dezember 2026). Wie groß
  ihr Bild ist, sagt die G100 nicht vorab, sondern erst direkt vor dem ersten Bild. Bis 0.5.26 zeigte Safari es deshalb
  gar nicht und Chrome verzerrt; ab 0.5.27 setzt HoLiTherm die Angabe an die richtige Stelle.
- **Womit man es sieht:** mit einem aktuellen Browser, auf dem iPhone ab iOS 17.1. Die Kamera muss ihr Bild in H.264
  schicken; H.265 geht nicht. Der Pi rechnet das Bild nicht um, er reicht es nur weiter.
- **Wie es abgesichert ist:** Adresse, Name und Passwort stehen nur auf dem Pi, in `kameras.json` neben `data.json`,
  lesbar nur für die App. Die Seite zeigt davon nur die IP-Adresse, und in „Protokoll speichern“ stehen Name und
  Passwort nie. Das Kamera-Programm läuft als Dienst `holitherm-kamera` unter einem eigenen Benutzer. Es kann nichts
  speichern, erreicht nur Adressen im Heimnetz und ist selbst nicht im Netz: Mit ihm spricht nur die App, über einen
  Socket auf dem Pi.
- **Nicht verschlüsselt:** RTSP schickt das Bild offen durchs Heimnetz, und auch HoLiTherm selbst läuft dort ohne
  Verschlüsselung. Davor schützt nur das WLAN-Passwort – Gäste gehören ins Gastnetz.
- **Anhalten und Entfernen:** das Programm unter *Verbindungen › Kameras*; die Kameras bleiben dabei in der App
  gespeichert. Eine einzelne Kamera nimmt **Löschen** unter *Geräte › Kameras* heraus, dann vergisst HoLiTherm ihre
  Adresse und ihr Passwort. Meldungen: `journalctl -u holitherm-kamera`.
- **Geprüft** am 23.12.2026 in einem Linux wie auf dem Pi (Debian 13, 64-Bit-ARM) mit dem echten Kamera-Programm, aber
  mit nachgebauten Kameras: Einrichten, Hinzufügen nur mit der IP (auch an den Stellen der anderen Hersteller), das
  Livebild in Chromium und in WebKit (der Technik von Safari), zwei Zuschauer, ein falsches Passwort, eine Kamera ohne
  Strom, ein Neustart der App mitten im Bild, Anhalten und Entfernen. Auf einem echten Pi 4 war das Kamera-Programm in 6
  Sekunden eingerichtet, und eine **echte Aqara G100** war beim ersten Versuch in der App; mit 0.5.27 läuft ihr Livebild
  auch in Safari auf einem Mac.
  Das **Vorschaubild** am 24.12.2026 genauso, nur mit nachgebauten Kameras: klein, groß und zurück ohne Pause in
  Chromium und WebKit, vier Zuschauer über eine einzige Verbindung zur Kamera, der Ausfall des Kamera-Programms, das
  Ausschalten auf einem anderen Gerät und sechs Kameras auf einer Seite. **Noch nicht geprüft: das Vorschaubild mit
  einer echten Kamera, Kameras anderer Marken, ein echtes iPhone und ein Bild über mehrere Tage.**

## Strom der Steckdosen in Viertelstunden

Ab 0.4.17. Für jede Steckdose mit Strommessung schreibt die App mit, wie viel Strom in jeder Viertelstunde durch sie
geflossen ist – ob an ihr eine Heizung hängt oder ein anderes Gerät.

- **Ansehen:** ein Tipp auf das Gerät unter *Verbrauch* oder *Einrichtung › Geräte › Steckdosen* › **Viertelstunden
  ansehen**: der Tag als Balken, ein Balken je Viertelstunde, darüber Strom, Kosten (mit eingetragenem Strompreis) und
  die höchste Leistung des Tages; mit ‹ › andere Tage; darunter „Viertelstunde für Viertelstunde“ als Tabelle. Ein Tipp
  auf einen Balken zeigt Wh, den Schnitt in W und die höchste gemessene Leistung. Gestreift heißt: keine Werte.
- **Als Tabelle für Excel:** „dieser Tag“ oder „dieser Monat“ lädt eine CSV-Datei mit allen Steckdosen herunter
  (Semikolon und Dezimalkomma, so öffnet sie ein deutsches Excel direkt): Tag, Beginn, Ende, Steckdose, Raum, Heizung,
  Strom (Wh), Höchste Leistung (W).
- **Raum ohne Heizung:** An der Steckdose unter „Raum“ (oder im Schritt „Wohin?“) einen Raum wählen; das geht nur,
  solange keine Heizung gewählt ist – mit Heizung ist ihr Raum der der Heizung. Jede Zeile merkt sich Raum und
  Heizung der Viertelstunde; zieht die Steckdose um, bleiben die alten Zeilen beim alten Raum.
- **Wie gemessen:** aus dem Zähler der Steckdose (Shelly `aenergy.total`, Zigbee `energy`), alle 10 Sekunden gelesen.
  Was zwischen zwei Ablesungen floss, verteilt die App gleichmäßig auf die Zeit dazwischen, auch über
  Viertelstunden-Grenzen. Ohne Zähler: Leistung × Zeit, höchstens 20 Minuten ohne Wert. Ein Zähler, der zurückspringt
  (neu gestartet), zählt von null weiter; ein Sprung, den die Steckdose gar nicht ziehen kann (über 4.000 W), zählt als
  Leistung × Zeit (Zigbee2MQTT hat dafür einen bekannten Fehler). Meldet eine Steckdose sich mehr als 6 Stunden nicht,
  bleibt diese Zeit leer – nichts wird geschätzt. Die höchste Leistung ist der höchste gemessene Wert, bei einer ganz
  gemessenen Viertelstunde mindestens ihr Schnitt.
- **Wo:** `energy/JJJJ-MM.csv` neben `data.json` (auf dem Pi in `/var/lib/holitherm/data/energy/`), eine Datei je
  Monat, etwa 6 KB am Tag je Steckdose. Geschrieben wird alle 15 Minuten; den letzten Zählerstand merkt sich die App
  in `energy/zaehler.json`, damit nach einem Neustart oder Stromausfall nichts doppelt zählt: Was in der Zeit floss,
  kommt mit dem nächsten Zählerstand dazu. Aufgezeichnet wird erst, wenn die Uhrzeit stimmt.
- **Datenschutz:** wie beim Verlauf – die Werte bleiben auf dem Pi und kommen nicht in „Protokoll speichern“.
- **Nur simuliert geprüft:** mit erfundenen Zählerständen (`tests/test_energy.py`) und in der Demo. Wie die echte
  Steckdose ihren Zähler meldet, zeigt sich erst am Gerät.
- **Schnittstelle:** `GET /api/plugs/<Kennung>/energy/JJJJ-MM-TT` (ein Tag in Viertelstunden) und `GET
  /api/energy/JJJJ-MM-TT/JJJJ-MM-TT` (die CSV-Datei, alle Steckdosen, höchstens 366 Tage), beide ab 0.5.29 ohne PIN; mit
  PIN `PUT /api/plugs/<Kennung>/room` (`{"room": "<Raum>"}`, `null` für keinen; nur ohne Heizung).

## Strom: was jedes Gerät braucht

Ab 0.4.19. Der große Tab **Verbrauch** zeigt, was jedes Gerät an einer Steckdose mit Strommessung braucht und kostet –
aus den [Viertelstunden](#strom-der-steckdosen-in-viertelstunden), die die App ohnehin mitschreibt. Ansehen kann das ab
0.5.29 jeder ohne PIN; bis 0.5.28 war es der Tab „Strom“ in der Einrichtung.

- **Was hängt dran:** An jeder Steckdose (*Geräte › Steckdosen* und im Schritt „Wohin?“) steht **Angeschlossen**:
  Heizung, Waschmaschine, Trockner, Kühlschrank, Gefriergerät, Klimaanlage oder Sonstiges (ab Werk). Hängt eine
  AeroFlow daran, ist es eine Heizung; die AeroFlow wählt man darunter bei „Heizung“. Für ein anderes Gerät dort erst
  „– keine –“ wählen. Gespeichert in `data.json` unter `plug_appliances`; „Sonstiges“ wird nicht gespeichert.
- **Tag · Woche · Monat:** oben groß, was alle Geräte zusammen gebraucht haben, darunter je Gerät kWh und „etwa … €“
  (mit eingetragenem Strompreis) und ein Balken, das größte zuerst. Mit ‹ › die Zeit davor und danach. Die Woche geht
  von Montag bis Sonntag. Ein Tipp auf ein Gerät öffnet seine Viertelstunden. Gezählt ist nur, was durch die Steckdosen
  fließt – nicht der ganze Haushalt.
- **Vergleich** (Woche und Monat): mit der Woche bzw. dem Monat davor, „Woche davor 2,4 kWh · 26 % mehr“. Solange die
  Woche oder der Monat noch läuft, nur bis zur gleichen Uhrzeit davor (beim Monat höchstens bis zu dessen Ende). Nur
  wenn die Steckdose beide Male in mindestens 9 von 10 Viertelstunden gemessen hat – eine neue Steckdose oder ein
  Pi, der Tage aus war, gäbe sonst falsche Prozente. Die Summe wird nur verglichen, wenn jedes Gerät verglichen wird.
- **Bereitschaft (Standby):** was ein Gerät auch dann zieht, wenn es nichts tut – der Wert, unter dem es in einem
  Zehntel der Viertelstunden der letzten 7 Tage lag (Durchschnitt der Viertelstunde), erst nach einem Tag Messung.
  Dazu, was das rund um die Uhr im Jahr macht (W × 8,76 kWh, mit Strompreis in €). Nicht bei Heizung, Kühlschrank und
  Gefriergerät – deren niedrigster Wert ist keine Bereitschaft. Die Auflösung ist 0,4 W (0,1 Wh je Viertelstunde).
- **Einstellen:** **Strompreis und Leistung einstellen …** ganz unten (mit PIN). Dort ist auch der Schalter „Strom der
  Steckdosen auch unter „Haustechnik“ zeigen“ (ab Werk aus): Er zeigt dort die Zeile „Strom heute“, die alle Steckdosen
  zählt, die heute gemessen haben, und ab 0.4.20 an jeder Raum-Kachel Watt und kWh ihrer Steckdosen. An und aus stehen
  immer da.
- **Waschmaschine und Trockner** (ab 0.4.20): ihre Durchgänge – siehe
  [Wäschen und Trockengänge](#wäschen-und-trockengänge).
- **Nur simuliert geprüft:** mit erfundenen Zählerständen (`tests/test_power.py`) und in der Demo mit einer
  erfundenen Waschmaschine und einem Trockner (`uebergabe/demo_server.py … strom`). Am echten Gerät noch nicht.
- **Schnittstelle:** ab 0.5.29 ohne PIN `GET /api/power/<day|week|month>/JJJJ-MM-TT` (der Zeitraum mit diesem Tag: je
  Gerät `wh`, `eur`, `before_wh`, `standby_w`, `standby_eur_year`; dazu `total`, `prev`, `next`); mit PIN
  `PUT /api/plugs/<Kennung>/appliance` (`{"appliance": "waschmaschine"}`; `heizung`, `trockner`, `kuehlschrank`,
  `gefriergeraet`, `klimaanlage`, `sonstiges`; 409, wenn eine AeroFlow daran hängt und es keine Heizung sein soll) und
  `PUT /api/costs` (`price_ct`, `show`, `show_power`, `powers`). In `GET /api/state` stehen je Steckdose `appliance` und
  `power_today` (`null`, solange der Schalter aus ist).

## Wäschen und Trockengänge

Ab 0.4.20. Hängt an einer Steckdose mit Strommessung eine Waschmaschine oder ein Trockner (**Angeschlossen**, siehe
[Strom](#strom-was-jedes-gerät-braucht)), erkennt die App an der Leistung, wann das Gerät läuft und wann es fertig
ist. Gerechnet wird mit dem, was die Steckdose bei jeder Abfrage meldet (alle 10 Sekunden; eine Zigbee-Steckdose
meldet nur Änderungen).

- **Läuft:** sobald das Gerät eine Minute lang mehr als 15 W zieht – bei der Waschmaschine reicht eine Minute
  innerhalb von zwei (sie zieht beim Wassereinlass in Stößen). Der Beginn ist da, wo es davor schon mehr als 8 W zog,
  höchstens 15 Minuten zurück.
- **Fertig:** die Waschmaschine nach 5 Minuten unter 8 W, der Trockner nach 3 Minuten ohne Dauerlast – die kurzen
  Stöße des Knitterschutzes (unter einer Minute) zählen nicht. Das Ende ist da, wo die Ruhe begann. Was kürzer als 5
  Minuten lief (etwa nur Abpumpen), zählt nicht.
- **„Fertig“ unter *Haustechnik*:** „Die Waschmaschine ist fertig – seit 10:42.“ (vom Vortag „seit gestern 22:10“) mit
  **OK**, ohne PIN. In den anderen Tabs zeigt eine kleine Zahl an *Haustechnik*, dass dort etwas wartet. Bei zwei
  gleichen Geräten steht der Name der Steckdose dabei. Der Hinweis geht weg mit OK, wenn
  dasselbe Gerät wieder 5 Minuten läuft, oder nach 12 Stunden – nicht schon bei 0 W, weil viele Maschinen sich nach
  dem Ende selbst ausschalten. Hängt an der Steckdose etwas anderes (Angeschlossen geändert, Heizung gewählt,
  Steckdose entfernt), geht er auch.
- **Unter *Verbrauch*:** unter den Geräten je Waschmaschine und Trockner eine Karte „Wäschen“ bzw. „Trockengänge“: wie
  viele im Zeitraum, kWh, „etwa … €“ und im Schnitt je Durchgang, dazu der Zeitraum davor; während eines Durchgangs
  „Läuft gerade – seit 13:21 Uhr, bisher 0,52 kWh“. Darunter jeder Durchgang mit Uhrzeit, Dauer, kWh, € und Heizzeit.
  Ein Tipp öffnet die Leistung Minute für Minute, mit ‹ › zum Durchgang davor und danach. Minuten über 1.000 W sind
  farbig („heizt“) – dann heizt das Gerät das Wasser oder die Luft; wie warm, weiß die App nicht.
- **Grenzen:** Läuft ein Gerät länger als 8 Stunden ohne Pause, passt es nicht zu diesen Regeln – der Durchgang endet
  ohne Hinweis, und ein neuer beginnt erst, wenn es wieder unter 8 W war. Meldet die Steckdose 15 Minuten nichts,
  endet der Durchgang ohne Hinweis. Ist die App nach einem Update oder Stromausfall binnen 5 Minuten wieder da, läuft
  der Durchgang weiter; sonst endet er dort, wo sie ihn zuletzt sah, ohne Hinweis. Die Schwellen sind ein Anfang – ob
  sie zu den echten Geräten passen, muss sich zeigen.
- **Gespeichert** in `data/geraete/`: `durchgaenge-JJJJ.csv` (`beginn`, `ende` in Sekunden seit 1970, `id`, `art`,
  `wh`, `w_max`, `heiz_min`), `kurven-JJJJ-MM.json` (Watt je Minute je Durchgang, etwa 2 KB), `laufend.json` (der
  laufende, jede Minute) und `hinweise.json` (die offenen „fertig“). Ins Protokoll kommt nur, wenn etwas schiefgeht –
  wann gewaschen wird, geht niemanden etwas an.
- **Nur simuliert geprüft:** mit erfundenen Leistungskurven einer Waschmaschine und eines Trockners mit Knitterschutz
  (`tests/test_cycles.py`) und in der Demo (`uebergabe/demo_server.py … strom`: eine Waschmaschine, die gerade läuft,
  und ein Trockner, der vor 25 Minuten fertig wurde). Am echten Gerät noch nicht.
- **Schnittstelle:** `GET /api/state` hat `notices` (`[{id, plug, at, text}]`) und je Steckdose `run` (`{since,
  minutes, wh}` oder `null`); `POST /api/notices/<id>/ok` (ohne PIN); `GET /api/power/…` hat je Gerät `runs`
  (`count`, `wh`, `eur`, `avg_wh`, `before`, `items`, `running`); `GET /api/plugs/<Kennung>/runs/<beginn>` (ab 0.5.29
  ohne PIN) – ein Durchgang Minute für Minute, mit `prev` und `next`.

## Licht: Zigbee-Lampen

Ab 0.4.21, Einstellungen je Lampe ab 0.4.22. Zigbee-Lampen – Philips Hue, IKEA, Innr und andere – hängen direkt am
Zigbee-Stick des Pi, ohne Hue-Bridge und ohne Cloud. Die Lampen brauchen immer Strom: Der Lichtschalter an der Wand
bleibt an, geschaltet wird in der App. Lampen mit Matter gehen ab 0.5.20 auch, siehe [Matter-Geräte](#matter-geräte).

- **Welche:** gebaut für IKEA FLOALT und JETSTRÖM, Innr und Philips Hue. Andere gehen auch, wenn Zigbee2MQTT sie als
  Licht mit an/aus kennt; ein Gerät mit mehreren Lichtern, die es einzeln schaltet, nicht.
- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Lampe“. Die App sagt je Hersteller, wie man die
  Lampe zurücksetzt, damit sie ein neues Netz sucht – Hue: in der Hue-App löschen, ohne Hue-App 5-mal 2 Sekunden aus
  und 8 Sekunden an; FLOALT: 6-mal kurz aus und wieder an; JETSTRÖM: die Reset-Taste am Netzteil; Innr: nach der
  Anleitung von Innr. Im letzten Schritt „Wohin?“ bekommt die Lampe ihren Namen und ihren Raum. Kommen mehrere Lampen in
  einer Suche dazu, zeigt **Blinken lassen** dort, welche gerade gemeint ist (ab 0.5.15).
- **Einrichtung:** *Geräte › Licht* – je Lampe Name, Raum, Schalten, Helligkeit, Lichtfarbe und Farbe (wie unter
  „Einstellen ›“, zum Ausprobieren), **Beim Einschalten** und **Löschen**. Unter „Beim Einschalten“ stehen die
  Helligkeit (10 bis 100 %) und die Lichtfarbe, die die App bei jedem Einschalten einstellt; „wie zuletzt“ lässt die
  Lampe, wie sie war. Das gilt nur, wenn die App einschaltet – nicht beim Lichtschalter an der Wand; eine Lampe, die
  gerade an ist, bleibt, wie sie ist. Name, Raum und „Beim Einschalten“ stehen nur in der App (`data.json`:
  `light_names`, `light_rooms`, `light_colors`, `light_levels`); wird die Lampe im Zigbee-Netz entfernt, vergisst die
  App sie.
- **Einstellen ›** (ab 0.4.22): Unter *Haustechnik* öffnet „Einstellen ›“ am Licht eines Raums ein Fenster mit jeder
  Lampe für sich, ohne PIN. **Helligkeit:** dunkler und heller in Schritten von 10 % und ein Schieberegler von 1 bis
  100 %. **Lichtfarbe:** Knöpfe für Kerzenlicht (2.200 K), warmweiß (2.700 K), neutralweiß (4.000 K), kaltweiß
  (5.000 K) und Tageslicht (6.500 K) – nur, was die Lampe kann – und ein Regler von warm bis kühl über ihren ganzen
  Bereich. **Farbe** (nur Farblampen, etwa Hue White and Color Ambiance): Rot, Orange, Gelb, Grün, Türkis, Blau, Lila
  und Pink. Ist die Lampe aus, schalten Regler und Knöpfe sie mit ein; dunkler und heller gehen nur, wenn sie an ist.
  Den Wert vom Regler bekommt die Lampe, wenn man ihn loslässt.
- **Nachfragen** (ab 0.4.22): IKEA-Lampen sagen ihre Helligkeit erst, wenn man sie fragt. Fehlt der App ein Wert –
  an oder aus, Helligkeit, Lichtfarbe –, fragt sie die Lampe: sofort, nach einer Minute und danach jedes Mal doppelt so
  lange, höchstens etwa alle halbe Stunde. Bis die Antwort da ist, steht bei der Helligkeit „–“, und „heller“ und
  „dunkler“ fehlen. So findet die App auch eine Lampe wieder, die keinen Strom hatte.
- **Schalten:** „Licht einschalten“ schickt allen Lampen des Raums den Befehl zugleich und wartet bis zu 6 Sekunden
  auf ihre Antwort. **heller** und **dunkler** stellen alle eingeschalteten Lampen des Raums auf dieselbe Helligkeit:
  von der Anzeige (dem Mittel der Lampen) auf die nächste Zehnerstufe, die mindestens 5 % entfernt ist – von 55 % also
  auf 60 % bzw. 50 %.
- **Keine Antwort:** Hat eine Lampe keinen Strom (Lichtschalter an der Wand aus), antwortet sie nicht. Die App sagt
  das, und die Lampe steht auf „keine Verbindung“, bis sie sich wieder meldet; „heller“ und „dunkler“ lassen sie so
  lange aus. Antwortet keine Lampe des Raums, kommt eine Fehlermeldung.
- **Ohne Strom erkennen** (ab 0.5.6): Hat eine Lampe 10 Minuten nichts gesagt, fragt die App sie nach ihrem Zustand,
  bei keiner Antwort gleich noch einmal (je bis zu 6 Sekunden). Antwortet sie beide Male nicht, hat sie keinen Strom
  (Lichtschalter an der Wand aus) oder keine Verbindung: Sie steht auf „keine Verbindung“ statt auf ihrem letzten
  Zustand, bis sie sich wieder meldet – bekommt sie wieder Strom, meldet sie sich von selbst. Unter *Einstellen ›* und
  *Geräte › Licht* steht dann „Die Lampe antwortet nicht (zuletzt gemeldet …). Ist der Lichtschalter an der Wand
  an?“, und [Licht bei Bewegung](#licht-bewegungsmelder) hält sie nicht mehr für eingeschaltet. Nicht gefragt wird,
  solange Zigbee2MQTT nicht läuft, Geräte gesucht werden oder eine Firmware eingespielt wird. Grund: Bis 0.5.5 stand
  eine Lampe ohne Strom auf ihrem letzten Zustand – auf dem echten Pi gut zwei Wochen lang auf „an“ (18.12.2026).
- **Schalter:** ab 0.4.23, siehe [Licht: Schalter](#licht-schalter). **Bewegungsmelder:** ab 0.4.24, siehe
  [Licht: Bewegungsmelder](#licht-bewegungsmelder).
- **Protokoll:** Wann jemand das Licht schaltet, steht nur im
  [ausführlichen Protokoll](#protokoll-wenn-etwas-schiefgeht); wenn eine Lampe nicht antwortet, steht es immer drin –
  ab 0.5.6 einmal, bis sie sich wieder meldet, etwa „Licht: … antwortet nicht, still seit 21:05 – ohne Strom
  (Lichtschalter an der Wand aus)?“.
- **Nur simuliert geprüft:** mit nachgebauten Lampen in `tests/fake_mqtt.py` (`tests/test_light.py`) und in der Demo
  (`uebergabe/demo_server.py … licht`). Mit echten Lampen noch nicht.
- **Schnittstelle:** ohne PIN `POST /api/rooms/<Raum>/light` (`{"on": true}` oder `false`), `POST
  /api/rooms/<Raum>/light/dim` (`{"step": 1}` oder `-1`), `POST /api/lights/<IEEE-Adresse>/switch` (`{"on": …}`) und
  `POST /api/lights/<IEEE-Adresse>/set` mit genau einem von `{"brightness": 1–100}`, `{"step": 1}` oder `-1`,
  `{"kelvin": 2700}`, `{"white": "kerze"}` (`"warm"`, `"neutral"`, `"kalt"`, `"tag"`) und `{"hue": "blau"}`
  (`"rot"`, `"orange"`, `"gelb"`, `"gruen"`, `"tuerkis"`, `"lila"`, `"pink"`); mit PIN `PUT
  /api/lights/<IEEE-Adresse>/name` (`{"name": "…"}`, leer für keinen), `…/room` (`{"room": "<Raum>"}`, `null` für
  keinen), `…/color` (`{"color": "warm"}`, die Namen wie bei `white`, oder `""` für wie zuletzt) und `…/level`
  (`{"level": 40}` oder `null` für wie zuletzt). In `GET /api/state` steht `lights`: je Lampe `id`, `name`, `model`,
  `room`, `state`, `brightness` (in %), `kelvin` (`null`, solange sie eine Farbe zeigt), `hue`, `dim`, `kelvins`
  (ihr Bereich), `colors`, `hues` (kann Farben), `color`, `level`, `lost` und `heard`.

## Licht: Schalter

Ab 0.4.23. Funk-Schalter mit Zigbee schalten das Licht eines Raums – auch mehrere Schalter im selben Raum, wie bei
einer Wechselschaltung.

- **Welche:** gebaut für IKEA RODRET, Hue Smart Button und Hue Dimmschalter (beide Generationen). Diese koppelt die
  App direkt mit den Lampen: Jeder Schalter bekommt im Zigbee-Netz eine eigene Gruppe (`schalter-<IEEE-Adresse>`) mit
  den Lampen seines Raums und schaltet sie dann selbst – auch, wenn der Pi aus ist. Andere Schalter, die Zigbee2MQTT
  mit Tastendrücken kennt, schalten über die App (an, aus, umschalten, heller, dunkler) – nur, solange der Pi läuft.
- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Schalter“. Die App sagt je Hersteller, wie der
  Schalter in den Anlern-Modus kommt – RODRET: die kleine Taste unter der hinteren Abdeckung 4-mal drücken; Smart
  Button: die Taste unter der hinteren Abdeckung kurz drücken (10 Sekunden halten setzt ihn zurück); Dimmschalter: die
  Setup-Taste unter der Batterieklappe 10 Sekunden halten. Im letzten Schritt „Wohin?“ bekommt der Schalter seinen
  Namen und seinen Raum.
- **Koppeln:** Ein Schalter schläft, um Batterie zu sparen, und nimmt die Kopplung nur kurz nach einem Tastendruck an.
  Darum koppelt ihn die App beim nächsten Druck; bis dahin – und bei diesem Druck – schaltet die App das Licht. Ein
  anderer Raum oder „kein Licht“ gilt sofort, ohne Druck: Die App ändert nur, welche Lampen in seiner Gruppe sind, und
  die Lampen haben immer Strom. Kommt eine Lampe in einen anderen Raum, wechselt sie mit; eine Lampe, die nicht
  antwortet, kommt später dazu (ab 0.4.30 versucht es die App nach einer Minute wieder, dann alle 5 Minuten, und
  gleich nach einem Neustart von Zigbee; bis dahin steht am Schalter, welche Lampe er noch nicht direkt schaltet –
  mit „Zigbee neu starten“). Wird ein Schalter zurückgesetzt und neu angelernt, koppelt ihn die App beim nächsten
  Druck neu (ab 0.5.17 auch einen, den Zigbee2MQTT noch kennt).
- **Abwechselnd an und aus:** Hue Smart Button und Hue Dimmschalter (2. Generation) senden beim Drücken abwechselnd
  „an“ und „aus“ – sie wissen nicht, ob das Licht gerade brennt. Hat inzwischen die App oder ein anderer Schalter
  geschaltet, geht ein Druck ins Leere. Läuft der Pi, merkt die App das und schaltet um, etwa eine Sekunde später
  (beim Dimmschalter fragt sie dafür die Lampen). Für zwei Schalter im selben Raum passt der IKEA RODRET besser: Er hat
  eigene Tasten für an und aus.
- **Batterie:** Hat ein Schalter 15 % oder weniger, steht unter *Haustechnik* „Die Batterie im Schalter „…“ ist fast
  leer“ mit **OK**. Nach OK kommt die Meldung erst wieder, wenn eine neue Batterie drin war (mindestens 40 %).
- **Einrichtung:** *Geräte › Schalter* (bis 0.4.30 *Geräte › Licht* › „Schalter“) – je Schalter Name, **Schaltet das Licht im Raum**, Zustand
  (gekoppelt, noch nicht gekoppelt, über die App – und warum Koppeln nicht geklappt hat), Batterie, wann zuletzt
  gedrückt, und **Löschen** (kurz vorher eine Taste drücken, damit er wach ist). Name, Raum und Kopplung stehen nur
  in der App (`data.json`: `button_names`, `button_rooms`, `button_bound`, `button_battery_ok`).
- **Nur simuliert geprüft:** mit nachgebauten Schaltern in `tests/fake_mqtt.py` (`tests/test_button.py`) und in der
  Demo (`uebergabe/demo_server.py … licht`). Mit echten Schaltern noch nicht – offen ist vor allem, ob ein gekoppelter
  Schalter dem Pi seine Tastendrücke noch meldet (sonst kann die App einen Druck ins Leere nicht nachholen) und wie
  die echten Schalter abwechseln.
- **Schnittstelle:** mit PIN `PUT /api/buttons/<IEEE-Adresse>/name` (`{"name": "…"}`, leer für keinen) und `…/room`
  (`{"room": "<Raum>"}`, `null` für keinen); ohne PIN `POST /api/notices/batterie-<IEEE-Adresse>/ok`. In `GET
  /api/state` steht `buttons`: je Schalter `id`, `name`, `model`, `kind`, `room`, `direct` (kann direkt gekoppelt
  werden), `coupled`, `missing` (Namen der Lampen seines Raums, die noch nicht in seiner Gruppe sind), `error`,
  `battery`, `pressed` und `heard`.

## Licht: Bewegungsmelder

Ab 0.4.24. Ein Bewegungsmelder mit Zigbee schaltet das Licht seines Raums ein, wenn sich dort jemand bewegt, und
wieder aus, wenn eine Weile nichts mehr los ist – auch mehrere Melder im selben Raum, etwa an beiden Enden des Flurs.

- **Welche:** jeder Melder, den Zigbee2MQTT mit Bewegung ja/nein (`occupancy`) kennt; nachgebaut sind der Hue
  Bewegungsmelder (SML001 und SML003), der IKEA VALLHORN und (ab 0.5.15) der SONOFF SNZB-03P. Was ein Melder sonst noch
  kann – Helligkeit in Lux oder nur hell und dunkel, Temperatur, Empfindlichkeit, ein Licht, das bei Bewegung blinkt –,
  liest die App aus seiner Beschreibung in Zigbee2MQTT.
- **Über den Pi:** Anders als die Schalter koppelt die App einen Melder nicht direkt mit den Lampen – das Licht
  schaltet die App. Ist der Pi aus, geht das Licht bei Bewegung nicht an.
- **Anlernen:** *Einrichtung › Geräte* (oder im Raum) › **+ Gerät hinzufügen** › „Bewegungsmelder“. Hue: die Setup-Taste hinten 3 bis
  5 Sekunden halten, bis das Licht rot blinkt (der ältere SML001: danach noch einmal halten, bis es orange blinkt);
  VALLHORN: die Kopplungstaste 4-mal kurz drücken; SNZB-03P: die Taste 5 Sekunden halten, bis das rote Licht langsam
  blinkt – blinkt nichts, steckt noch der Schutzstreifen an der Batterie (den Deckel mit einer Münze aufdrehen und ihn
  herausziehen). Im letzten Schritt „Wohin?“ bekommt der Melder Name und Raum; der
  Haken „Dort das Licht bei Bewegung einschalten“ (vorgewählt) schaltet es für den Raum ein.
- **Licht bei Bewegung** (je Raum mit Melder, ab Werk aus; ab 0.4.25 in der Raum-Ansicht im Abschnitt „Licht“ –
  unter *Geräte › Sensoren* steht nur noch der Weg dorthin, bis 0.4.30 unter *Geräte › Licht*):
  - **Aus**, wenn sich 1 bis 120 Minuten nichts bewegt hat (ab Werk 10).
  - **Tagsüber** Helligkeit und Lichtfarbe (ab Werk 100 %, neutralweiß), **nachts gedämpft** von–bis (ab Werk 22 bis
    6 Uhr mit 20 %, warmweiß) – jede Lampe nur, soweit sie es kann.
  - **Nur, wenn es dunkel ist** (ab Werk aus): dunkler als 1 bis 2000 Lux (ab Werk 30). Bei brennendem Licht misst der
    Melder mehr – darum nimmt die App, was er zuletzt bei ausgeschaltetem Licht gemessen hat (höchstens 2 Stunden alt;
    bei mehreren Meldern den dunkelsten). Weiß sie es nicht, geht das Licht an.
  - **Melder ohne Lux** (SONOFF SNZB-03P, ab 0.5.15 – vorher hatte „Nur, wenn es dunkel ist“ mit ihm keine Wirkung): Er
    sagt nur „hell“ oder „dunkel“, einmal je Bewegung und erst etwa eine halbe Sekunde nach ihr. Darauf wartet das
    Licht, höchstens 1,5 Sekunden; kommt nichts, geht es an, außer er hat in den letzten 2 Stunden „hell“ gesagt. War es
    in der letzten halben Stunde „dunkel“, geht es ohne Warten an. „Hell“, während eine Lampe brennt, zählt nicht. Ab
    wann es für ihn dunkel ist, steckt im Melder und lässt sich nicht einstellen.
  - **Licht, das jemand von Hand eingeschaltet hat,** bleibt an (ab Werk) oder geht auch aus. Schaltet jemand ein Licht
    von Hand ein, das die Bewegung eingeschaltet hatte, gilt es als von Hand eingeschaltet.
  - **Von Hand ausgeschaltet:** Schaltet jemand das Licht aus (Startbild, Haustechnik, Einrichtung, Schalter oder ein
    Licht, das plötzlich aus ist), schaltet die App es erst nach einer Pause wieder bei Bewegung ein (ab Werk 1 Minute,
    0 bis 30) – so kann man im Dunkeln hinausgehen. Ab 0.4.30 gilt das auch für eine einzelne Lampe, und bewegt sich
    nach der Pause noch jemand, geht das Licht dann an (vorher erst bei der nächsten neuen Bewegung). Bei „sofort“
    bleibt es aus, solange die Bewegung andauert – sonst ließe es sich im Raum gar nicht ausschalten.
  - **Welche Lampen, welche Melder:** ab Werk alle des Raums – auch später dazugekommene; bei mehreren lassen sie
    sich einzeln wählen.
- **Eine Lampe brennt schon** (ab 0.4.30): Bei Bewegung gehen die Lampen an, die aus sind; eine, die schon brennt,
  bleibt, wie sie ist. Bis 0.4.29 schaltete eine Bewegung dann gar nichts (gefunden am 29.11.2026 mit zwei Lampen in
  einem Raum). Eine Lampe ohne Verbindung versucht die App dann nicht – nur, wenn alle aus sind.
- **Jeder Raum für sich** (ab 0.5.16): Auf die Antwort einer Lampe ohne Strom wartet die App bis zu 6 Sekunden. Das hält
  keinen anderen Raum mehr auf – weder bei Bewegung noch bei [Schaltern](#licht-schalter), die über die App schalten. Bis
  0.5.15 kam ein Raum nach dem anderen dran: Auf dem echten Pi ging das Licht im nächsten Raum dadurch 3 Sekunden zu
  spät an (21.12.2026).
- **Was nicht passiert:** Was die App eingeschaltet hat, schaltet sie erst aus, wenn sich die eingestellte Zeit lang
  nichts bewegt hat. Sagt ein Melder „Bewegung“ und
  schweigt dann über eine Stunde, zählt das nicht mehr als Bewegung – sonst bliebe das Licht an, wenn sein „vorbei“
  verloren geht. Welche Lampen die App eingeschaltet hat, merkt sie sich auch über einen Neustart.
- **Einrichtung:** *Geräte › Sensoren* › „Bewegungsmelder“ (bis 0.4.30 *Geräte › Licht*) – je Melder Name, Raum, **Licht bei Bewegung** (an oder aus
  in seinem Raum, ab 0.4.30 mit **Einstellen ›** direkt zu den Einstellungen dort), wann zuletzt Bewegung, Helligkeit,
  Temperatur, Batterie, **Empfindlichkeit** und **blinkt bei Bewegung** (nur, was er kann; er schläft zwischendurch –
  vorher einmal vor ihm bewegen) und **Löschen**. Meldet er sich 6 Stunden nicht, steht das rot dabei. Name, Raum
  und Einstellungen stehen nur in der App (`data.json`: `detector_names`, `detector_rooms`, `detector_battery_ok`,
  `motion_light`, `motion_auto`).
- **Nicht gebaut:** ein Sicherheitsnetz in der Lampe selbst („geht nach 30 Minuten von allein aus“, Zigbee
  `on_time`). Ein normales „an“ hebt es nicht sicher wieder auf – das Licht könnte ausgehen, während jemand da ist.
  Erst nach einem Test mit einer echten Lampe.
- **Geprüft:** mit nachgebauten Meldern in `tests/fake_mqtt.py` (`tests/test_motion.py`) und in der Demo
  (`uebergabe/demo_server.py … licht`). Mit einem echten Hue Bewegungsmelder (SML001) am 29.11.2026: Seine Bewegung
  kommt an, und sind alle Lampen aus, geht das Licht an. Was 0.4.30 ändert (eine Lampe brennt schon, nach der Pause),
  ist nur simuliert geprüft; offen ist auch, wie lange der echte Melder nach der letzten Bewegung „Bewegung“ meldet.
  Mit einem echten SONOFF SNZB-03P (Firmware 2.2.1) am 21.12.2026, noch mit 0.5.14: Er wird erkannt, seine Bewegung
  schaltet das Licht ein, und sein „dunkel“ kam 0,48 Sekunden nach der Bewegung – so spricht auch der nachgebaute. „Nur,
  wenn es dunkel ist“ mit ihm ist nur simuliert geprüft. Dass ab 0.5.16 kein Raum mehr auf einen anderen wartet, hat der
  echte Pi am 21. und 22.12.2026 bei Bewegung gezeigt; bei Schaltern ist es nur simuliert geprüft.
- **Schnittstelle:** mit PIN `PUT /api/detectors/<IEEE-Adresse>/name` (`{"name": "…"}`, leer für keinen), `…/room`
  (`{"room": "<Raum>"}`, `null` für keinen), `…/settings` (`{"sensitivity": "high"}` – einer der Werte in
  `sensitivities` – oder `{"led": true}`) und `PUT /api/rooms/<Raum>/motion` mit einem oder mehreren von `on`,
  `minutes`, `day_level`, `day_color`, `night`, `night_from`, `night_to` (`"22:00"`), `night_level`, `night_color`,
  `dark_only`, `lux`, `hand_off`, `pause`, `lamps` und `detectors` (Listen von IEEE-Adressen, `null` für alle des
  Raums); ohne PIN `POST /api/notices/batterie-<IEEE-Adresse>/ok`. In `GET /api/state` steht `detectors`: je Melder
  `id`, `name`, `model`, `room`, `moving`, `moved`, `lux`, `bright` (`true`/`false`), `measures` (was er misst: `"lux"`,
  `"bright"` für nur hell und dunkel, oder `null`), `temperature`, `battery`, `sensitivity`, `sensitivities`,
  `led`, `led_settable`, `silent` und `heard`; je Raum mit Melder `motion`: die Einstellungen und `auto`, `night_now`,
  `off_at`, `pause_until`, `moving`, `moved` und `detectors`.

## Briefkasten

Ab 0.5.43. Ein Klappensensor mit Zigbee – ein kleiner Sender und ein Magnet, verkauft für Türen und Fenster – merkt,
wenn die Klappe des Briefkastens aufgeht. Dann steht „Post ist da – seit 10:42.“ auf dem
[Startbild](#startbild-das-wichtigste-auf-einen-blick) und unter *Haustechnik*, bis jemand auf **Geleert** tippt.

- **Welcher:** jeder, den Zigbee2MQTT mit offen/zu (`contact`) kennt und der nicht selbst etwas schaltet. Gedacht ist an
  den Shelly BLU Door/Window Outdoor ZB (SBDW-302C), weil er für draußen gemacht ist. **ZB** steht für Zigbee: Den
  gleichen Sensor ohne „ZB“ hört der Pi nicht, er funkt nur über Bluetooth.
- **Anlernen:** *Einrichtung › Geräte* › **+ Gerät hinzufügen** › „Briefkasten“. Shelly: den Schutzstreifen der Batterie
  herausziehen, den Deckel öffnen und die Taste 5-mal kurz drücken; das Licht blinkt dann eine Minute lang alle 2
  Sekunden zweimal. Blinkt es nur einmal, sucht er Bluetooth – noch einmal 5-mal drücken. Klappt es gar nicht: die
  Batterie herausnehmen und wieder einlegen, gleich danach die Taste 30 Sekunden halten, dann wieder 5-mal drücken.
- **Anbringen:** den Magneten an die Klappe, den Sensor daneben an den Kasten. Ist die Klappe zu, müssen beide weniger
  als 1 cm auseinander sein, und die Markierung am Sensor zeigt zum Magneten. Der letzte Schritt („Anbringen und
  ausprobieren“) zeigt, ob das Auf und Zu ankommt. Was man bis **Fertig** ausprobiert, zählt nicht als Post.
- **Kasten aus Metall:** Er lässt den Funk schlecht durch. Kommt nichts an, den Sensor außen oder näher am Schlitz
  anbringen oder in der Nähe eine Zigbee-Steckdose einstecken; sie gibt das Signal weiter.
- **„Post ist da“** gilt ab dem ersten Öffnen. Kommt mindestens zehn Minuten später noch etwas, steht „zuletzt 14:05“
  dabei. Erst leeren, dann **Geleert** tippen: Bewegt sich beim Leeren die Klappe, stünde die Meldung sonst gleich
  wieder da. Bei mehreren Briefkästen steht der Name dabei.
- **Was zählt:** nur der Wechsel von „zu“ zu „offen“. Der Sensor wiederholt sein letztes Wort auch, wenn er nur die
  Batterie meldet oder Zigbee neu startet – das ist keine Post. Geht sein „zu“ im Metallkasten verloren, zählt das
  nächste „offen“ trotzdem, wenn er vorher drei Stunden geschwiegen hat. Selten kann dadurch auch eine Batterie-Meldung
  als Post gelten.
- **Einrichtung:** *Geräte › Sensoren* › „Briefkasten“ – Name, Post, Klappe (offen oder zu, seit wann), Batterie und
  **Löschen** (vorher kurz die Klappe öffnen, dann ist er wach). Bei 15 % Batterie kommt eine Meldung mit **OK**.
  Meldet er sich mehr als einen Tag nicht, steht das rot dabei. Er gehört zu keinem Raum.
- **Grenzen:** Ob es ein Brief ist oder Werbung, weiß der Sensor nicht. Geht die Klappe auf, während die App neu startet
  (etwa bei einem Update), merkt sie es nicht. Für Türen und Fenster ist er noch nicht gedacht: Jeder Klappensensor
  zählt als Briefkasten.
- **Aufs Handy:** ab 0.5.45, auch unterwegs – siehe [Meldungen aufs Handy](#meldungen-aufs-handy).
- **Protokoll und Daten:** Im Protokoll stehen „Klappe auf“, „Klappe zu“, „Post ist da“ und „geleert“. Name und Post
  merkt sich nur die App (`data.json`: `contact_names`, `contact_battery_ok`, `mail`).
- **Geprüft:** simuliert mit nachgebauten Sensoren in `tests/fake_mqtt.py` (`tests/test_briefkasten.py`) und in der Demo
  (`uebergabe/demo_server.py … briefkasten`). Am 30.12.2026 auch mit einem echten Shelly BLU Door/Window Mini ZB
  (SBDW-203C; einen Schutz gegen Regen nennt Shelly für ihn nicht): Er ließ sich anlernen, und jedes Auf und Zu, „Post
  ist da“ und **Geleert** kamen an. **Noch offen:** wie gut er aus einem Metallkasten heraus durchkommt und wie lange
  die Batterie hält.
- **Schnittstelle:** mit PIN `PUT /api/contacts/<IEEE-Adresse>/name` (`{"name": "…"}`, leer für keinen); ohne PIN
  `POST /api/notices/post-<IEEE-Adresse>/ok` (geleert) und `…/batterie-<IEEE-Adresse>/ok`. In `GET /api/state` steht
  `contacts`: je Briefkasten `id`, `name`, `model`, `open`, `moved`, `mail` (`{"at": …, "last": …}` oder `null`),
  `battery`, `battery_low`, `silent` und `heard`.

## Meldungen aufs Handy

Ab 0.5.45. Kommt auf dem [Startbild](#startbild-das-wichtigste-auf-einen-blick) und unter *Haustechnik* ein Hinweis
dazu – „Post ist da“, „Die Waschmaschine ist fertig“, „Wird nicht wärmer“, eine fast leere Batterie –, schickt ihn der
Pi auch aufs Handy. Dort ploppt er auf wie bei einer App, auch unterwegs. Das geht auf iPhone und iPad ab iOS 16.4 und
auf Android, ohne App Store, ohne Konto und ohne laufende Kosten. Der Pi braucht dafür Internet.

- **Anmelden:** *Einrichtung › System › Handy* › **Handy anmelden**, dann den QR-Code mit der Kamera des Handys scannen.
  Am Handy selbst genügt **Dieses Gerät anmelden**. Es muss dabei zu Hause im WLAN sein. Die Seite, die sich öffnet,
  führt durch den Rest. Auf dem iPhone legt man sie zuerst auf den Home-Bildschirm, denn nur von dort lässt Apple
  Meldungen zu. Danach HoLiTherm auf dem Home-Bildschirm öffnen, **Meldungen einschalten** antippen und erlauben. Nach
  etwa zwölf Sekunden kommt „Geschafft!“.
- **Mehrere Handys:** bis zu 20. Ein Code gilt drei Tage lang für alle im Haushalt. **Ändern …** gibt einem Handy einen
  anderen Namen oder schickt ihm nur noch „Post ist da“. Nach **Löschen** kommt dort nichts mehr an.
- **Was kommt:** jeder Hinweis einmal. Was beim Anmelden schon dasteht, kommt nicht. Kommt mindestens zehn Minuten nach
  der letzten Meldung noch Post, meldet er sie wieder, nach **Geleert** sofort. Was länger als eine Stunde weg war,
  zählt als neu.
- **Bestätigen:** Das Symbol auf dem Handy öffnet die Liste der letzten Meldungen. **Bestätigen** lässt eine
  verschwinden, **Alle bestätigen** alle auf einmal. Das räumt nur die Liste auf diesem Handy auf, zum Pi geht nichts
  zurück: In HoLiTherm bleibt ein Hinweis stehen, bis er dort erledigt ist.
- **Ohne Internet** versucht es der Pi weiter, spätestens alle fünf Minuten. Geschickt wird dann, was noch unter
  *Haustechnik* steht. Ist das Handy aus, heben Apple oder Google die Meldung einen Tag lang auf.
- **Klappt es nicht,** steht der Grund beim Handy. **Probe schicken** zeigt sofort, ob Apple oder Google die Meldung
  annehmen. Hat jemand die Meldungen auf dem Handy ausgeschaltet, steht dort „Nimmt keine Meldungen mehr an“: HoLiTherm
  auf dem Handy öffnen und sie wieder einschalten.
- **Kein Alarm:** Ob und wie schnell eine Meldung ankommt, bestimmen Apple, Google und die Einstellungen des Handys,
  etwa „Nicht stören“. Für Rauch oder Wasser reicht das nicht.
- **Wer mitliest:** niemand. Der Pi verschlüsselt jede Meldung für genau dieses Handy (RFC 8291). Apple und Google sehen
  nur, dass eine kommt, wann und von welcher Internetadresse.
- **Warum über holitherm.de:** Browser lassen Meldungen nur von einer Seite mit https zu, die hat der Pi nicht. Deshalb
  gibt es <https://www.holitherm.de/handy/>; ihre Dateien liegen im Ordner `handy/`. Der Pi hängt den Code und seine
  Adresse hinter das „#“, und diesen Teil schickt kein Browser an den Server. Die Anmeldung geht vom Handy geradewegs
  zum Pi. Jede Anmeldung gilt nur für genau diese Adresse: Zieht die Seite um, müssen sich alle Handys neu anmelden.
- **Gespeichert** in `data.json` unter `phones`: der eigene Schlüssel dieses HoLiTherm, offene Codes und je Handy Name,
  Adresse und was es schon weiß. Die [Sicherung](#sicherung) nimmt es mit, nach dem Zurückspielen gehen die Meldungen
  weiter. Im [Protokoll](#protokoll-wenn-etwas-schiefgeht) stehen nur Name, Überschrift und ob es klappte.
- **Geprüft** am 30.12.2026 in der Demo (`uebergabe/demo_server.py … briefkasten handy`) mit gespielter Klappe und einem
  echten Chrome: Die Meldungen gingen über Google und waren in weniger als einer Sekunde da. Dazu Seite und Empfänger in
  WebKit, der Technik von Safari, mit nachgespielter Zustellung, und der Weg von der Anleitung bis „Geschafft!“ im
  iPhone-Simulator von Apple (iOS 27.3), dort mit gespieltem Meldedienst. Auf einem echten iPhone kommen die Meldungen
  seit dem Abend des 30.12.2026 über Apple an. Das Bestätigen (seit dem 31.12.2026) ist in Chrome und in WebKit geprüft.
  **Noch nicht geprüft:** das Bestätigen auf einem echten iPhone und ein echtes Android-Handy.
- **Schnittstelle:** mit PIN `POST /api/phones/invite` (→ `link`, `qr`), `PATCH /api/phones/<Kennung>` (`name`,
  `only_mail`), `DELETE /api/phones/<Kennung>` und `POST /api/phones/<Kennung>/test`. Ohne PIN, aber nur mit gültigem
  Code: `GET /handy/<Code>` (leitet auf die Seite weiter) und `POST /api/phones/join`. In `GET /api/state` steht
  `phones`: je Handy `id`, `name`, `at`, `only_mail`, `last`, `gone` und `trouble`.

## Verlauf und Kosten

Die Heizungen melden keinen Verbrauch und führen keinen Verlauf – weder im Gerät noch in der Cloud (Thermotecs
Data-Act-Infoblatt). Ab 0.4.13 schreibt die App deshalb selbst mit, was sie ohnehin alle 10 Sekunden abfragt; die
Heizungen werden dafür nicht öfter gefragt.

- **Was:** je Heizung, Thermostat und Fühler und je fünf Minuten die Raumtemperatur (Mittel), die eingestellte
  Temperatur und wie viele Sekunden das Gerät geheizt hat, „Fenster offen“ hatte und erreichbar war; bei Fühlern
  Temperatur und Luftfeuchte; bei Thermostaten ab 0.5.7, wie weit das Ventil im Schnitt offen war (laut Einstellung,
  siehe [Ventil](#zigbee-thermostate-in-arbeit) – Zeilen von vorher haben die Spalte nicht und bleiben lesbar).
- **Wo:** `history/JJJJ-MM.csv` neben `data.json` (auf dem Pi in `/var/lib/holitherm/data/history/`), eine Datei je
  Monat, etwa 40 KB am Tag bei vier Geräten. Die App sammelt im Speicher und schreibt alle 15 Minuten – das schont
  die Speicherkarte; bei Stromausfall fehlen höchstens die letzten 15 Minuten. Aufgezeichnet wird erst, wenn die
  Uhrzeit stimmt (der Pi hat keine Batterie-Uhr). Lücken bleiben Lücken, nichts wird aufgefüllt.
- **Strom und Kosten sind eine Schätzung:** Heizdauer × eingetragene Leistung × Strompreis, ohne Grundpreis. Ob die
  Heizung beim Heizen immer die volle Leistung zieht, ist nicht geprüft (die Anleitung nennt als „maximale
  kontinuierliche Wärmeleistung“ teils weniger). Genauer wird es mit einem Zwischenstecker mit Strommessung: einen
  Tag lang nachmessen und die Leistung anpassen – ab 0.4.14 auch mit einer Steckdose mit Strommessung
  ([Zigbee](#zigbee-steckdosen-mit-strommessung) oder [WLAN](#wlan-steckdosen-mit-strommessung)), deren Messung die App
  übernimmt. Eine geänderte Leistung oder ein neuer Preis gilt auch für die
  vergangenen Tage. Thermostate an Wasser-Heizkörpern zählen nur die Heizdauer – die Wärme kommt vom Heizkessel.
- **Ein Raum** zeigt die Temperatur seiner Fühler, wenn sie gemessen haben, sonst die seiner Heizungen; „geheizt“
  ist die Zeit, in der mindestens eine seiner Heizungen geheizt hat. Zieht eine Heizung um, nimmt sie ihren Verlauf
  mit.
- **Eigener Verlauf je Heizung und Thermostat** (ab 0.5.13, nur in der Einrichtung): über „Verlauf ›“ in der Karte
  des Geräts oder einen Tipp auf seinen Namen in der Geräteliste des Raums. Er zeigt die Temperatur, die das Gerät
  selbst misst („am Thermostat“, „an der Heizung“), daneben grün die Fühler seines Raums („Raumfühler“) zum Vergleich,
  das Eingestellte, die Heizzeit und beim Thermostat das Ventil. Dazu kommen die **Schritte**: was die App am Gerät
  eingestellt hat (Temperatur, Modus, Heizplan, Uhr, Regelung, Korrektur, jede neue passende Öffnung von „Gleichmäßig“
  mit ihrem Grund, Einstellungen nach einem Update), was das Gerät selbst gemeldet hat (etwa „Soll 17,0 °C → 21,0 °C“
  durch seinen Heizplan, „Modus Manuell → Automatik“, „Fenster zu → offen“, „Antwortet wieder“) und was nicht geklappt
  hat (rot: „Antwortet nicht“, ein Befehl, der nicht ankam). Sie stehen als Liste unter der Kurve, als kleine Striche
  über den Heiz-Balken, beim Tipp auf die Kurve und als Spalte in „Stunde für Stunde“. Gespeichert werden sie in
  `history/schritte-JJJJ-MM.tsv` (Zeit, Gerät, Art, Text, durch Tabulatoren getrennt), mit den Werten alle 15 Minuten
  und erst, wenn die Uhrzeit stimmt; eine Zeile, die ein Stromausfall abschneidet, wird übersprungen. Schritte gibt es
  erst ab dem Update auf 0.5.13 – davor steht nur das Protokoll. Die Ansicht der Bewohner bleibt, wie sie war.
- **Datenschutz:** Der Verlauf zeigt, wann jemand zu Hause ist. Er bleibt auf dem Pi und kommt nicht in „Protokoll
  speichern“.
- **Noch nicht da** (geplant für 0.4.15): Woche und Monat als Balken, der Vergleich mit Vorwoche und Vormonat, „Als
  Tabelle speichern“ und das Aufräumen (5-Minuten-Werte 13 Monate, Tagessummen unbegrenzt). Bis dahin bleiben alle
  Dateien liegen.
- **Schnittstelle:** `GET /api/rooms/<id>/history/JJJJ-MM-TT` und `GET /api/heaters/<id>/history/JJJJ-MM-TT` (ohne
  PIN, wie *Haustechnik*; bei einer Heizung ab 0.5.13 dazu `room`, `device`, `steps` und je fünf Minuten `fuehler`),
  `PUT /api/costs` (Einrichtung); in `GET /api/state` stehen `costs`, `history` und je Raum und Heizung `today`. Den
  Ruhe-Vergleich der sieben Tage bis zu einem Datum gibt `GET /api/thermostats/calm/JJJJ-MM-TT` (ab 0.5.42, ohne PIN).

## Aussehen: Farbschemas

Unter **Einrichtung › System › Aussehen** (ab 0.5.22) hat die Seite sieben Farbschemas, jedes hell und dunkel:

- **Klar** (ab Werk): ruhige Kacheln, weiß oder dunkelblau. Farbe gibt es nur, wo sie etwas sagt – in den Farben des
  Logos.
- **Kontrast**: Schwarz auf Weiß oder Weiß und Gelb auf Schwarz, jede Fläche mit einem klaren Rand – für schwache Augen.
- **Graustufen**: ganz ohne Farbe. Was an ist, ist kräftig und gefüllt, was aus ist, blass und hohl. Bunt bleiben nur
  die Farbfelder der Lampen und die Auswahl der Raumfarbe, denn sie zeigen echte Farben.
- **Signal**: Schwarz, Weiß und ein einziges Orange – Orange ist, was gerade an ist.
- **Kräftig**: Die Kachel zeigt, wie warm der Raum ist, von Blau (12 °C) über Gelb (19,5 °C) bis Orange (25 °C) – hell
  mit der ganzen Fläche, dunkel mit Rand und Zahl.
- **Nordlicht**: Smaragdgrün und Himbeere, dunkel mit einem Polarlicht hinter dem Kopf der Seite.
- **Glas**: durchscheinende Kacheln über einem Farbverlauf.

**Für alle:** Das Schema gilt für jeden, der die App öffnet; offene Seiten wechseln nach ein paar Sekunden mit. Wählen
kann es nur, wer in die Einrichtung darf (PIN). Gespeichert ist es in `data.json` unter `settings.look`; Schnittstelle:
`PUT /api/look` mit `{"look": "grau"}` (`klar`, `kontrast`, `grau`, `signal`, `kraeftig`, `nordlicht`, `glas`).

**Für jedes Gerät:** Ob hell oder dunkel, stellt jedes Handy oder Tablet für sich ein – „Wie das Gerät“ (ab Werk),
„Hell“ oder „Dunkel“. Das merkt sich sein Browser.

**Lesbar:** In jedem Schema hat Schrift mindestens 7 : 1 Kontrast zu allem, worauf sie stehen kann, Nebentext 4,5 : 1,
Symbole und Ränder 3 : 1 (gerechnet nach WCAG 2). Die Farben in den Diagrammen lassen sich auch mit Rot-, Grün- oder
Blaublindheit unterscheiden, in Graustufen an der Form der Linien und Balken.

Die Farben stehen in `web/looks.css`: ein Block je Schema, hell und dunkel; `web/style.css` benutzt nur ihre Namen. Bis
0.5.21 gab es ein einziges Aussehen, warmes Papier mit pastellfarbenen Kacheln; es ist entfallen. Das
[Startbild](#startbild-das-wichtigste-auf-einen-blick) hat seine eigenen vier Farben (`web/panel.css`), hell und dunkel
gleich.

## Sicherung

Geht die Speicherkarte des Pi kaputt, wäre ohne Sicherung alles weg: Räume, Heizpläne, Verlauf, angelernte Geräte. Ab
0.5.34 legt HoLiTherm deshalb von selbst Sicherungen an, ab 0.5.35 lassen sie sich in der App auch zurückspielen. Alles
dazu steht unter **Einrichtung › System › Sicherung**:

- **Wann:** jede Nacht um 3:10 Uhr. War der Pi da aus, holt er es nach, sobald er zehn Minuten läuft. Dazu eine vor
  jedem Update, eine vor jedem Zurückspielen und eine, wenn jemand **Jetzt sichern** drückt.
- **Welche bleiben:** die der letzten sieben Nächte, davor je eine aus vier Wochen, dazu die drei neuesten von Hand, die
  drei neuesten vor einem Update und die zwei neuesten vor dem Zurückspielen. Es zählt die Anzahl, nicht das Alter: War
  der Pi wochenlang aus, gehen danach nicht alle auf einmal.
- **Darin:** Räume, Heizpläne, Namen, Einstellungen und PIN; die Heizungen mit ihren Tokens; Verlauf, Strom und
  Durchgänge; die Kameras mit ihren Zugangsdaten; die angemeldeten Handys; das Zigbee-Netz mit allen angelernten
  Geräten; das Thread- und das Matter-Netz; das Passwort fürs Heimnetz aus `/etc/default/holitherm`.
- **Nicht darin:** das WLAN und sein Passwort, die Anmeldung bei Tailscale, das Protokoll, das Passwort der Sicherung
  selbst und die Programme. Die lädt ein neuer Pi aus dem Internet.
- **Klappt es nicht** (etwa weil die Speicherkarte voll ist), steht der Grund auf der Seite, und nach drei Tagen auch
  als Hinweis auf dem Startbild und unter *Haustechnik*.
- **Auf Handy oder PC speichern:** Die Sicherungen liegen auf derselben Speicherkarte wie alles andere. Gegen eine
  kaputte Karte hilft nur eine an einem anderen Ort. Dafür einmal **Passwort festlegen …** (mindestens 10 Zeichen), dann
  ab und zu **Sicherung speichern …**: Der Pi legt eine neue an, verschlüsselt sie, und der Browser speichert sie als
  `holitherm-sicherung-<Gerätenummer>-<Datum>-<Uhrzeit>.holitherm`.
- **Das Passwort gut aufheben:** Ohne das Passwort lässt sich die Datei nicht öffnen, auch nicht vom Betreuer. Der Pi
  merkt sich nur einen Schlüssel, den er daraus gemacht hat. Ein anderes setzt nur, wer das bisherige kennt; es gilt für
  die Dateien, die danach entstehen.
- **Passwort vergessen?** Auf dem Pi löschen und dann in der App ein neues festlegen:
  ```bash
  sudo python3 /opt/holitherm/current/install.py --reset-backup-password
  ```
  Die Sicherungen auf dem Pi brauchen kein Passwort. Dateien von vorher öffnet nur das alte.
- **Nur auf dem Pi:** Wer die App ohne Installationsbefehl laufen lässt (Mac, Docker), kopiert den Ordner `data` und die
  Datei `heizungen.conf` selbst an einen anderen Ort.

### Kopie auf einen USB-Stick

Ab 0.5.35 kommt auf Wunsch jede Nacht auch eine Kopie auf einen USB-Stick, der am Pi steckt. Dann liegt sie schon
woanders, wenn die Speicherkarte kaputtgeht, und niemand muss daran denken.

- **Einrichten:** Stick an den Pi stecken, **USB-Stick einrichten …**, in der Liste den richtigen antippen, **Diesen
  nehmen**. Ist noch kein Passwort festgelegt, fragt die App zuerst danach: Die Kopien sind verschlüsselt wie die
  Dateien auf dem Handy. Die erste entsteht sofort.
- **Was darauf kommt:** die Sicherung der Nacht und jede, die **Jetzt sichern** anlegt. Alte Kopien löscht der Pi nach
  derselben Regel wie die auf seiner Speicherkarte. Reicht der Platz nicht, geht die älteste früher.
- **Welche Sticks gehen:** formatiert mit FAT32 oder exFAT, so wie man sie kauft, dazu ext4 (Linux). NTFS geht nicht.
  HoLiTherm formatiert nie einen Stick und lässt alles in Ruhe, was sonst darauf liegt; seine Kopien stehen im Ordner
  `HoLiTherm`. Ein Laufwerk, von dem der Pi selbst startet, steht zwar in der Liste, lässt sich aber nicht wählen.
- **Abziehen** geht jederzeit, nur nicht gerade während gesichert wird: Der Stick ist bloß für den Moment einer Kopie
  angemeldet. Fehlt er, wenn eine fällig ist, holt der Pi sie nach, sobald er wieder steckt; er sieht jede Stunde nach.
- **Klappt es nicht** – der Stick fehlt, ist voll, schreibgeschützt oder kaputt –, steht der Grund auf der Seite, und
  nach drei Tagen auch als Hinweis auf dem Startbild und unter *Haustechnik*. Jede Kopie liest der Pi zur Probe vom
  Stick zurück; so fällt auch einer auf, der nur vorgibt zu speichern.
- **Nicht mehr benutzen** beendet es. Was auf dem Stick liegt, bleibt dort.

### Zurückspielen

Ab 0.5.35 bringt dieselbe Seite eine Sicherung zurück. Es geht mit jeder aus der Liste auf dem Pi (**Zurückspielen …**),
mit einer Datei von Handy oder PC (**Datei auswählen …**) und mit einer Kopie vom USB-Stick (**Vom USB-Stick …**). Für
die beiden letzten braucht es das Passwort, das galt, als sie entstanden. Auch die Sicherungen von 0.5.34 gelten.

1. Die App zeigt, was in der Sicherung steckt – von wann sie ist, wie viele Räume, Heizpläne, Zigbee-Geräte und Kameras
   –, und fragt noch einmal.
2. Der Pi sichert zuerst den jetzigen Stand, dann legt er die Dateien an ihren Platz und startet HoLiTherm neu. Das
   dauert ein bis zwei Minuten, und die Seite lädt danach von selbst neu. Die Heizungen heizen in der Zeit weiter.
3. Auf dem Startbild steht dann, von wann die Sicherung war, bis jemand **OK** tippt.

- **Was weg ist:** alles, was seit der Sicherung dazukam, auch danach angelernte Geräte. Der Stand von vorher bleibt
  aber als eigene Sicherung in der Liste („vor dem Zurückspielen“).
- **Was bleibt, wie es hier ist:** eine PIN und ein Passwort fürs Heimnetz, die an diesem Pi gesetzt sind; wer über die
  [Fernhilfe](#fernhilfe-nur-wenn-die-bewohner-es-erlauben) hereinschauen darf; das WLAN, die Anmeldung bei Tailscale,
  das Passwort der Sicherung und die Wahl des USB-Sticks. Auf demselben Pi bleiben auch Verlauf, Strom und Durchgänge,
  wenn seit der Sicherung nur etwas dazukam.
- **Startet HoLiTherm mit der Sicherung nicht,** holt der Pi von selbst den Stand von vorher zurück und sagt es.
  Dasselbe tut er, wenn unterwegs etwas anderes schiefgeht.
- **Fällt der Strom aus,** beginnt der Pi nach dem nächsten Start noch einmal von vorn und bringt es zu Ende. Nach drei
  Abbrüchen holt er den Stand von vorher zurück.

### Neue Speicherkarte oder neuer Pi

1. Raspberry Pi OS auf die neue Karte bringen und HoLiTherm wie beim ersten Mal
   [installieren](#installation-auf-dem-raspberry-pi).
2. Den Zigbee-Stick und, falls vorhanden, den Thread-Stick an den Pi stecken. Mit demselben Zigbee-Stick bleiben die
   Geräte angelernt. Ein anderer übernimmt das Netz auch; einzelne Geräte können dann aber neu angelernt werden müssen.
3. In der App *Einrichtung › System › Sicherung* öffnen und die Datei oder die Kopie vom USB-Stick zurückspielen.
4. Danach richtet der Pi der Reihe nach die Programme ein, die dazugehören: Zigbee, Thread-Router, Matter, Kameras. Er
   lädt sie aus dem Internet; das kann eine halbe Stunde dauern. Die Karte **Programme** zeigt, wie weit er ist. Klappt
   eines nicht, etwa weil ein Stick noch nicht steckt, macht er mit den anderen weiter; dann **Noch einmal versuchen**
   oder **Weglassen**.
5. Das Passwort der Sicherung und den USB-Stick neu einrichten, bei Bedarf auch die
   [Fernwartung](#fernwartung-tailscale).

**Den alten Pi vorher ausschalten.** Zwei Pis mit denselben Daten würden dieselben Heizungen steuern und einander im
Zigbee-Netz stören.

### Wie die Sicherung abgesichert ist

- **Rechte:** wie beim Update-Knopf. Vieles davon darf die App gar nicht lesen, etwa den Schlüssel des Zigbee-Netzes.
  Sie legt nur eine Anfrage in ihren Datenordner; der Dienst `holitherm-sicherung` (root, ohne Zugang zum Netz) macht
  die Sicherung, liest sie zur Probe bis zum letzten Byte und legt sie nach `/var/lib/holitherm-sicherung`. Den Ordner
  liest nur root. Verweisen (Symlinks) folgt er nicht. Verschlüsselt sind die Sicherungen dort nicht: Wer die
  Speicherkarte in der Hand hat, kommt auch so an alles.
- **Was hereinkommt:** Zurück spielt der Dienst `holitherm-einspielen`. Eine Sicherung kann von überallher kommen,
  deshalb nimmt er nur die Dateien an, die HoLiTherm selbst hineinlegt; steckt irgendetwas anderes darin, lehnt er sie
  ganz ab. Programme kommen nie aus der Sicherung, und aus `/etc/default/holitherm` nur das Passwort fürs Heimnetz. Dass
  die Seite von Zigbee2MQTT ausbleibt und es keine fremden Programmteile lädt, bestimmt ab 0.5.35 sein Dienst und nicht
  mehr seine Einstellungsdatei. Deshalb startet Zigbee2MQTT beim Update auf 0.5.35 einmal neu; Zigbee-Geräte antworten
  dann etwa eine halbe Minute nicht.
- **Wer es darf:** Speichern, Zurückspielen, Passwort und USB-Stick gehören zur Einrichtung. Ohne PIN kann das jeder im
  Heimnetz, auch das erste Passwort festlegen und die Datei mitnehmen – darum lieber eine **PIN festlegen**. Meldungen:
  `journalctl -u holitherm-sicherung -u holitherm-einspielen`.
- **Die Datei** lässt sich notfalls auch ohne HoLiTherm öffnen: eine Zeile `HoLiTherm-Sicherung 1`, eine Zeile JSON
  (Datum, Version, `kdf`, `nonce`, `check`), dann ein `tar.gz`, verschlüsselt mit AES-256-GCM, und die 16 Bytes der
  Prüfsumme, die auch beide Zeilen schützt. Der Schlüssel sind die ersten 32 von 64 Bytes aus scrypt über das Passwort
  mit den Werten unter `kdf`. Das macht `unlock_backup` in `install.py`.
- **Schnittstelle:** `POST /api/backup/make`, `PUT /api/backup/password` mit `password` (und `old`), `POST
  /api/backup/prepare`, danach `GET /api/backup/<id>`. Zurück: `POST /api/backup/upload` (die Datei selbst,
  `application/octet-stream`), `POST /api/backup/open` mit `backup` (Nummer) oder mit `file` und `password` (vom Stick
  dazu `stick`), dann `POST /api/backup/restore` mit `opened`; für die Programme danach `POST /api/backup/again` und
  `POST /api/backup/leave`. USB-Stick: `POST /api/backup/sticks` und `PUT /api/backup/stick` mit `stick` (`null`: keiner
  mehr). Der Stand steht in `/api/state` unter `backup` und `restore`.
- **Geprüft** am 26.12.2026 in einem Linux wie auf dem Pi (Debian 13, 64-Bit-ARM), mit dem echten Matter- und
  Kamera-Programm, aber ohne Zigbee: sichern, Passwort, speichern, eine volle Speicherkarte; zurückspielen aus der
  Liste, aus einer großen Datei und vom USB-Stick, auch in ein leeres HoLiTherm; neunmal war dabei mittendrin der Strom
  weg, und jedes Mal stand danach genau der Stand der Sicherung da; eine Sicherung, mit der HoLiTherm nicht startet. Die
  USB-Sticks waren nachgebaut (FAT32, exFAT und ext4), auch voll, schreibgeschützt und mitten im Schreiben abgezogen.
  Sicherungen angelegt hat seit 0.5.34 auch ein echter Pi mit seinem Zigbee-Netz. **Noch nicht geprüft:** das
  Zurückspielen auf einem echten Pi mit Zigbee-Netz, ein echter USB-Stick, ein anderer Zigbee-Stick und das Speichern
  auf einem echten Handy.

### Sicher speichern: wenn der Strom ausfällt

Ein Pi wird selten heruntergefahren, meist ist einfach der Strom weg. Geschah das bis 0.5.33 kurz nach dem Speichern,
konnten die letzten Änderungen fehlen oder im schlimmsten Fall eine leere Datei dastehen – dann startete die App nicht
mehr. Ab 0.5.34 wartet sie jedes Mal, bis der neue Inhalt wirklich auf der Speicherkarte liegt, und gibt der Datei erst
dann ihren Namen. So rät es Raspberry Pi in [„Making a more resilient file
system“](https://pip.raspberrypi.com/documents/RP-003610-WP).

- **Die Fassung davor** bleibt bei den beiden wichtigsten Dateien liegen: `data.json.vorher` und
  `heizungen.conf.vorher`. Ist eine der beiden beim Start trotzdem beschädigt, nimmt die App die Fassung davor und sagt
  es auf dem Startbild und unter *Haustechnik*, bis jemand **OK** tippt. Die beschädigte Datei liegt dann als `.kaputt`
  daneben, für die Suche nach der Ursache.
- **Verlauf, Strom und Durchgänge:** Was in der letzten Viertelstunde vor dem Ausfall gemessen wurde, kann weiterhin
  fehlen. Eine abgerissene Zeile verdirbt aber keine andere mehr.
- **Volle Speicherkarte:** Die App sagt, dass kein Platz mehr ist, und die Datei bleibt, wie sie war.
- **Geprüft** am 26.12.2026 in einem Linux wie auf dem Pi: Es wurde fünfmal mitten im Schreiben hart neu gestartet.
  Alles, was als gespeichert gemeldet war, stand danach vollständig da; auf die alte Weise fehlten jedes Mal die Zeilen
  im Verlauf. Eine echte Speicherkarte kann sich anders verhalten.

## Protokoll: wenn etwas schiefgeht

Ab Version 0.4.5 schreibt die App mit, was passiert: wann eine Heizung oder ein Fühler nicht antwortet und wann wieder, was in der App
eingestellt wurde (Temperatur, Modus, Heizplan, Uhren, Räume, PIN), was sich an einer Heizung selbst geändert hat (am
Display oder durch den Plan), wie Update, WLAN, Fernwartung und Zigbee laufen, jeden Start – und ob die App vorher
sauber beendet wurde oder etwa der Strom weg war.

- **Protokoll speichern** – ganz unten unter *Haustechnik* (ohne PIN, damit die Bewohner es können) und unter
  *Einrichtung › System › Protokoll*: Die App stellt eine ZIP-Datei zusammen, der Browser speichert sie (meist im
  Ordner „Downloads“). Ist in der Einrichtung eine E-Mail-Adresse eingetragen, bietet die Seite danach an, eine E-Mail
  an sie vorzubereiten – mit Betreff und kurzem Text. Die Datei hängen die Bewohner selbst an; das kann ein Browser
  nicht.
- **In der Datei:** `LIESMICH.txt`; `uebersicht.txt` (Version, Heizungen mit Zustand, Räume, Pläne, Fühler, WLAN,
  Fernwartung, Zigbee, die letzten Warnungen); `app.log` (das Protokoll der App, ältester Eintrag zuerst);
  `system.txt` (nur auf dem Pi: das Journal seiner Dienste aus den letzten 7 Tagen, Kernel, Neustarts, Netz,
  USB-Geräte, Speicherkarte, Temperatur und Unterspannung); `daten.json` (Räume, Pläne, Namen – ohne PIN).
- **Nicht in der Datei:** Tokens der Heizungen, Passwörter (WLAN, App, Mosquitto, Kameras, Sicherung), der Anmelde-Link
  von Tailscale und die Zugänge der [Handys](#meldungen-aufs-handy).
  Sie werden schon beim Schreiben jeder Zeile durch `•••` ersetzt und beim Zusammenstellen noch einmal. **Wohl aber**
  Namen von Räumen und Geräten, Adressen im Heimnetz und WLAN-Namen – darauf weist der Dialog hin.
- **Ausführliches Protokoll** (*Einrichtung › System › Protokoll*), für Fehler, die nur ab und zu auftreten: schreibt
  24 Stunden lang zusätzlich jede Abfrage der Heizungen und Fühler und jeden Aufruf der Seite mit und schaltet sich dann
  von selbst ab, auch wenn die App zwischendurch neu startet.
- **Wo es liegt:** `logs/holitherm.log` neben `data.json` (auf dem Pi in `/var/lib/holitherm/data/logs/`). Ist die
  Datei 2 MB groß, beginnt eine neue; die zehn neuesten bleiben, zusammen höchstens etwa 20 MB. Anderer Ordner:
  `--log-dir` bzw. `HEIZAPP_LOG_DIR`. Jede Zeile beginnt mit Datum, Uhrzeit (mit Millisekunden und Zeitzone), Stufe und
  dem Teil der App. Auf der Konsole bzw. im Journal (`journalctl -u holitherm`) stehen dieselben Meldungen in kurz,
  ohne die ausführlichen.
- **Die Systemprotokolle des Pi** darf die App nicht selbst lesen. Wie beim Update-Knopf legt sie nur eine Anfrage in
  ihren Datenordner; der Dienst `holitherm-logs` (root) sammelt dann genau das oben Genannte. Er ersetzt die
  Geheimnisse, die er auf dem Pi findet (Tokens aus `heizungen.conf`, WLAN-Passwörter von NetworkManager, die
  Passwörter für Mosquitto, `HEIZAPP_PASSWORD`), und alles, was wie eines aussieht. Das Ergebnis kann nur die App
  lesen; sie löscht es, sobald es in der Datei ist. Vom Datenordner nennt er nur Namen und Größen. Ob das Journal
  Neustarts übersteht, steht in `system.txt` („dauerhaft gespeichert“ oder „nur seit dem letzten Start“). Einen
  älteren Pi bringt der Update-Knopf auf diesen Stand; auf dem Mac oder in Docker fehlt dieser Teil, dann steht in
  `system.txt`, warum. Meldungen: `journalctl -u holitherm-logs`.

## Konfiguration: `heizungen.conf`

Heizungen legst du am einfachsten in der App an: Tab „Geräte“ → **+ Gerät hinzufügen** → „Heizung“, bzw. **Bearbeiten**
bei einer Heizung (Name, IP-Adresse, Token; Token entfernen); **Löschen** daneben nimmt sie wieder heraus. Beim
Speichern prüft die App Adresse und Token direkt an der Heizung und schreibt `heizungen.conf` selbst – ohne Neustart.
Ins Token-Feld kann auch der komplette QR-Inhalt (`{"ver":"v1","name":"…","pop":"…",…}`) eingefügt werden; die App nimmt
dann `pop` und prüft, ob die Seriennummer zur IP-Adresse passt.

Die Datei kann weiterhin auch von Hand bearbeitet werden (danach App neu starten).
Eine Heizung pro Zeile – IP-Adresse (oder FRITZ!Box-Name) und Token:

```
192.168.5.81     <24 Zeichen Token>
192.168.5.152                        # ohne Token: nur Anzeige
```

**Token besorgen:** An der Heizung *Einstellungen > Verbindungen > Verbinden* – das Display
zeigt einen QR-Code. Darin steht JSON, der Token ist das Feld `pop` (24 Zeichen). Ein erneutes
Einrichten erzeugt einen neuen Token. Danach in SmartHeat4U koppeln, damit die App des
Herstellers weiter funktioniert.

Tipp: In der FRITZ!Box jeder Heizung eine feste IP-Adresse geben. Die Heizungen heißen dort
`Heat4U-` + erste und letzte drei Ziffern der Seriennummer.

`heizungen.conf` enthält die Tokens → nur für den eigenen Benutzer lesbar (`chmod 600`),
steht in `.gitignore`. Räume, Namen und Heizpläne speichert die App in `data/data.json`. Von beiden bleibt ab 0.5.34 die
Fassung davor liegen, siehe [Sicher speichern](#sicher-speichern-wenn-der-strom-ausfällt).

## Wichtig zu wissen

- **Zwischen den Zeitfenstern** hält die Heizung ihre Frostschutztemperatur (meist 5 °C).
  Eine Absenkung (z. B. nachts 17 °C) braucht ein eigenes Zeitfenster – im Planeditor hilft
  „Lücken füllen mit … °C“.
- Die App schreibt ihre Pläne immer in **Plan 1** der Heizung.
- **Aus** = manueller Modus auf Frostschutztemperatur.
- **Boost** heizt 30 Minuten mit voller Leistung; erneutes Tippen beendet ihn und kehrt zum
  vorherigen Modus zurück – auch zu „Aus“. Wer während des Boosts ausschaltet, bekommt mit „Einschalten“ zurück, was
  davor lief (ab 0.5.32; vorher stand ein W600 danach auf 30 °C).
- Die Heizung speichert keinen Verlauf und meldet keinen Verbrauch – beides führt die App selbst, siehe
  [Verlauf und Kosten](#verlauf-und-kosten).

## Schnittstelle – was am Gerät gemessen wurde (Firmware 00.01.08)

Grundlage ist Thermotecs „Lokale Datenschnittstelle“ (EU Data Act, Ausgabe 04.09.2026).
Einiges verhält sich anders als dort beschrieben:

| Thema | Doku | tatsächlich |
|---|---|---|
| Ressource | `/json` | `/Json` (`/json` → 4.04) |
| Token | „Query-Parameter“ | `?token=<pop>`; `pop=`, falscher Token → 4.01 |
| Lesen | Token nötig | geht **ohne** Token |
| Schreiben | JSON-RPC 2.0 | ohne `"jsonrpc"`-Feld senden, sonst still ignoriert |
| Modus wechseln | `auto_mode_en` usw. | `operating_mode` schreiben (0 Manuell, 1 Plan, 2 Boost); die `…_en`-Felder sind nur Freigaben |
| Zeitfenster | 6 pro Tag | 10 pro Tag, `"HH:MM,HH:MM,<0,1 °C>"`, leer = `"00:00,00:00,0"`, Ende max. 23:59 |
| Überlappende Fenster | – | werden ohne Fehlermeldung verworfen (App prüft vorher und liest zurück) |
| `cmd clear_plan` | löscht Plan | Fehler -31001 → App löscht Fenster einzeln |
| Gerätesuche | Multicast `WHEREIS` | keine Antwort; die App fragt stattdessen jede Adresse einzeln (Lesen geht ohne Token) |

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Die Tests laufen gegen eine simulierte Heizung (`tests/fake_heater.py`), die das oben
beschriebene Verhalten nachbildet – die echten Heizungen werden dabei nicht angesprochen. Die
WLAN-Einrichtung läuft gegen einen nachgebauten NetworkManager (`FakeNM` in `tests/test_install.py`), die
Fernwartung gegen ein nachgebautes Tailscale (`FakeTS`, ebenda) – ohne Download, ohne Tailscale-Konto. Die
Raumfühler und der Kalibrierlauf laufen gegen nachgebaute Shelly Pills (`tests/fake_shelly.py`). Die Zigbee-Programme
werden gegen einen nachgebauten Pi installiert (`FakePi` in `tests/test_zigbee.py`: apt, Mosquitto, Node.js, pnpm,
systemd) – ohne Download; die „Downloads“ sind kleine Archive, die der Test selbst baut, mit echten Prüfsummen. Für das
Anlernen und Steuern gibt es ein nachgebautes Mosquitto und Zigbee2MQTT mit Thermostaten (`tests/fake_mqtt.py`) – ohne
Stick und ohne echtes Thermostat; es prüft und beantwortet Befehle so, wie es die Gerätedefinition des TRV-ZBT in
Zigbee2MQTT vorgibt, und spielt ein Firmware-Update so, wie die Anleitung von Zigbee2MQTT es beschreibt. Wie sich das
echte Thermostat verhält, prüfen die Tests nicht. Das Einsammeln der
Systemprotokolle läuft gegen einen nachgebauten Pi (`FakePi` in `tests/test_logs.py`), dessen Ausgaben erfundene
Passwörter und Tokens enthalten – geprüft wird, dass keines davon in der Datei landet. Freigaben und Update-Knopf
prüfen `tests/test_install.py`, `tests/test_update.py` und `tests/test_freigeben.py` mit Testschlüsseln, die
`ssh-keygen` bei jedem Lauf neu erzeugt (`tests/fake_release.py`), und einem Übungs-Repository mit einem lokalen
„GitHub“ – auch fremde Schlüssel, nachträglich geänderte Freigaben, andere Dateien, ältere Versionen und einen
Schlüssel auf einem USB-Stick. Einen echten Sicherheitsschlüssel ersetzen sie nicht: dass er berührt und seine PIN
eingegeben wurde, prüfen sie nur mit nachgebauten Unterschriften. Verlauf und Kosten laufen mit
erfundenen Uhrzeiten und Werten (`tests/test_history.py`), auch über Monatswechsel und Sommer-/Winterzeit; ab 0.5.13
dazu die Schritte: Datei, Lesen nach einem Neustart, eine abgeschnittene Zeile, eine Speicherkarte, die gerade nicht
schreibt, und die Schritte, die die App an nachgebauten Heizungen und Thermostaten aufschreibt. Die
Steckdosen spielt `tests/fake_mqtt.py` wie eine SONOFF S60ZBTPF (`tests/test_plug.py`), die WLAN-Steckdosen
`tests/fake_shelly.py` wie eine Shelly Plug M Gen3 – auch eine mit Passwort und eine Steckdosenleiste
(`tests/test_wifi_plug.py`); wie oft und wie genau die echten melden, prüfen die Tests nicht. Den Strom in
Viertelstunden prüft `tests/test_energy.py` mit erfundenen Zählerständen – auch Neustart, Lücken, zurückspringende
Zähler und die Datei für Excel. Den *Verbrauch* prüft `tests/test_power.py` mit erfundenen Viertelstunden – eine
laufende Woche mit der Woche davor, ein kürzerer Monat, eine Steckdose, die erst seit gestern misst (kein Vergleich),
Bereitschaft und „Strom heute“. Die Wäschen und Trockengänge prüft `tests/test_cycles.py` mit erfundenen
Leistungskurven – eine Wäsche mit Einweichpause, ein Trockner mit Knitterschutz, Bereitschaft und kurze Stöße, eine
Zigbee-Steckdose, die nur Änderungen meldet, ein Update mitten in der Wäsche, eine Steckdose, die verstummt, ein
Gerät, das nie ruht, und das „fertig“ mit OK. Wie die Waschmaschine oder der Trockner im echten Haushalt Strom ziehen,
prüfen die Tests nicht. Das Licht prüft `tests/test_light.py` mit Lampen, die `tests/fake_mqtt.py` wie eine IKEA
FLOALT, eine Innr und eine Hue nachbaut (ihre Farbbereiche sind erfunden) – auch eine Lampe ohne Strom, eine, die ihre
Helligkeit erst auf Nachfrage sagt, Helligkeit, Lichtfarbe und Farben je Lampe, „Beim Einschalten“ und das Protokoll;
wie schnell und wie zuverlässig echte Lampen antworten, prüfen die Tests nicht. Die Schalter prüft
`tests/test_button.py` mit Schaltern, die `tests/fake_mqtt.py` wie IKEA RODRET, Hue Smart Button, Hue Dimmschalter und
einen SONOFF-Taster nachbaut – Koppeln beim nächsten Druck, ein Raumwechsel ohne Druck, Lampen, die den Raum wechseln,
ein Druck ins Leere, eine Kopplung, die nicht klappt, ein alter Tastendruck nach einem Neustart und die
Batterie-Meldung; wie echte Schalter sich verhalten, prüfen die Tests nicht. Die Bewegungsmelder prüft
`tests/test_motion.py` mit Meldern, die `tests/fake_mqtt.py` wie zwei Hue-Melder, einen IKEA VALLHORN und einen SONOFF
SNZB-03P nachbaut – Licht an und nach der Zeit wieder aus, mehrere Melder in einem Raum, tagsüber und nachts, nur wenn es
dunkel ist (auch mit einem Melder, der erst nach der Bewegung „hell“ oder „dunkel“ sagt: das „hell“ vom eigenen Licht,
ein altes „dunkel“ am Morgen, ein Wort, das verloren geht oder erst nach der Bewegung kommt), eine Lampe ohne Strom, die
keinen anderen Raum aufhält (ebenso bei den Schaltern), von Hand ein- und ausgeschaltet, Pause, ein Neustart, ein
verstummter Melder, Löschen und die Batterie-Meldung; wie ein echter Melder sich verhält, prüfen die Tests nicht.
Den Briefkasten (ab 0.5.43) prüft `tests/test_briefkasten.py` mit Klappensensoren, die `tests/fake_mqtt.py` wie einen
Shelly BLU Door/Window Outdoor ZB, einen SONOFF SNZB-04P und einen Develco WISZB-120 nachbaut – „Post ist da“ und
„Geleert“, ein zweiter Brief, wiederholte und alte Nachrichten (Batterie, Neustart von Zigbee2MQTT und der App), ein
„zu“, das verloren geht, Name, Batterie, ein verstummter Sensor und Löschen; wie sich ein echter verhält, prüfen die
Tests nicht.
Dass die App bei mehreren Geräten aus einer Suche jedes nach Name und Raum fragt, macht die Seite im Browser –
angesehen in der Demo, ohne eigenen Test. Die Zigbee-Raumfühler prüft
`tests/test_climate.py` mit Fühlern, die `tests/fake_mqtt.py` wie einen SONOFF SNZB-02P und einen Aqara-Fühler
nachbaut – Erkennen (ein Melder oder Schalter, der auch Temperatur misst, bleibt, was er ist), Messwerte für Raum, Verlauf und Kalibrierung, ein Fühler, der lange
schweigt und wiederkommt, Batterie-Meldung, Löschen, ein Fühler, der im Zigbee-Netz fehlt, und „Auf 0,2 °C stellen“ (wach, schlafend
und ein Aqara, der es nicht kann); wie oft echte Fühler melden, prüfen die Tests nicht. Was nach dem Anlernen und
nach einem Neustart von Zigbee2MQTT passiert (ab 0.5.2), prüfen `tests/test_zigbee.py` (eine neue Lampe oder Steckdose,
deren Antworten der nachgebaute Stick bis zum Neustart verwirft – auch eine, die danach noch schweigt) und
`tests/test_aftercare.py` (ein Thermostat, das nach dem Neustart schweigt, bis seine Taste gedrückt wird; dazu ein
Raumfühler, ein Bewegungsmelder, ein zweiter Neustart, „OK“ und ein entferntes Gerät); ob echte Geräte sich so
verhalten, prüfen die Tests nicht. „Funknetz prüfen“ und das gezielte Anlernen (ab 0.5.17) prüft
`tests/test_funknetz.py`: mit erfundenen Netzkarten, was die Seite daraus liest und rät – die Zahl von 0 bis 10 und die
schwächste Verbindung (ab 0.5.18), ein Gerät, das zwei Stationen nennen, Werte, die nichts sagen, eine Karte, die keine ist –, und mit dem nachgebauten Zigbee2MQTT eine Lampe ohne Strom,
ein Neustart mitten in der Prüfung, die Suche nur über eine Station, eine Station, die nicht antwortet, und ein Schalter,
ein Fühler und ein Thermostat, die es beim neuen Anlernen schon kennt: Was am Thermostat eingestellt war, kommt danach
zurück, auch wenn es zum Anlernen ausgeschaltet wurde; ab 0.5.28 auch, dass die letzte Prüfung einen Neustart der App
übersteht und eine beschädigte Datei nichts aufhält. Wie ein echtes Netz antwortet, prüfen die Tests nicht. Das Bild
unter „Netzwerk“ (ab 0.5.28) prüft `tests/test_netzbild.py`: mit erfundenen Dateien des Linux-Kerns, womit der Pi im
Heimnetz hängt, die Zahl fürs WLAN, wer hinter wem steht, Geräte ohne Strom, den Moment gleich nach dem Start und einmal
die ganze App mit nachgebauten Geräten von allem etwas. Wie es gezeichnet wird, prüfen die Tests nicht. Das Aufspielen
der Stick-Firmware (ab 0.5.3) prüft `tests/test_stick.py` mit
einem Stick, den `tests/fake_stick.py` auf einer Pseudo-Konsole nachbaut – EmberZNet mit ASH und EZSP, danach der
Gecko-Bootloader mit seinem Menü und XMODEM –, auch einen Stick mit neuerem EZSP, einen, der schon im Flash-Modus
wartet, verlorene Blöcke, ein Aufspielen, das einmal oder zweimal abbricht, eine Datei, die er nicht annimmt, einen
Stick, der schweigt, und einen, den ein anderes Programm belegt. Ab 0.5.4 prüfen sie auch die Firmware-Liste des
Herstellers: die neueste passende Firmware aus einer Liste mit Einträgen für andere Sticks, Geschwindigkeiten und
Firmware-Arten, Beta- und zu neuen Versionen und kaputten Einträgen; eine Liste, die nicht erreichbar oder unlesbar ist;
das Nachsehen zweimal am Tag; und SONOFFs echten Eintrag für den MG24. Die Rahmen auf der Leitung vergleichen die Tests
mit Rahmen aus Protokollen echter Sticks; ob der echte SONOFF-Stick die echte Datei so annimmt, prüfen sie nicht – das
hat der echte Stick am 29.11.2026 gezeigt (7.4.5 → 9.1.1). „Als Thread-Stick einrichten“ (ab 0.5.8) prüft
`tests/test_thread.py` mit zwei nachgebauten Sticks: Der eine bleibt der Zigbee-Stick, der andere bekommt die
Thread-Firmware – von EmberZNet aus (das hat der echte Stick am 22.12.2026 gezeigt), aus dem Flash-Modus und als Ersatz
einer älteren Thread-Firmware; dazu eine
Thread-Firmware, die ihren Flash-Modus nicht öffnet, Abbrüche, eine Datei, die keine Thread-Firmware ist, eine mit
falscher Prüfsumme, ein Stick, der schweigt, und einer, den ein anderes Programm belegt; außerdem, dass der Zigbee-Stick
nie gemeint sein kann und „Zigbee einrichten“ den Thread-Stick nie nimmt. Die Prüfsumme der Spinel-Rahmen vergleichen
sie mit dem Prüfwert aus dem Standard; wie SONOFFs echte Thread-Firmware antwortet, prüfen sie nicht. Den Thread-Router
(ab 0.5.19) prüft `tests/test_thread_router.py`: Das mitgebrachte Programm wird wirklich ausgepackt und mit seiner
Prüfsumme verglichen, aber nicht gestartet; den Router spielt `tests/fake_router.py` mit den Antworten, die der echte in
einem Test-Linux gab. Geprüft werden Einrichten, Starten, Anhalten und Entfernen, der ruhigste Funkkanal, ein anderer
Stick mit dem Netz von früher, ein erstes Einrichten, das misslingt, ein Pi ohne 64-Bit-System, IPv6 oder Netzwerk, ein
Update, dass Schlüssel und Netz nirgends auftauchen, und was als Aussetzer zählt – auch nach einem Neustart der App. Ob
Stick und Funk zuverlässig sind, prüfen die Tests nicht. Matter (ab 0.5.20): `tests/fake_matter.py` spielt das
Matter-Programm mit den Antworten, die das echte in einem Test-Linux gab. `tests/test_websocket.py` prüft die Verbindung
dorthin, auch mit zerteilten und unsinnigen Nachrichten; `tests/test_matter.py`, was die App aus den Angaben eines Geräts
macht, jeden Befehl mit seiner Bestätigung, Geräte ohne Strom, das Anlernen mit allen Gründen, aus denen es misslingt, und
das Entfernen; `tests/test_matter_app.py` Steckdosen und Lampen in der App neben denen mit Zigbee und WLAN, mit Schaltern
und „Licht bei Bewegung“; `tests/test_matter_setup.py` das Einrichten, Aktualisieren und Entfernen auf einem nachgebauten Pi
ohne Download, ab 0.5.21 auch die Einstellung für den Weg zu den Thread-Geräten eines Apple TV. Ein echtes Matter-Gerät,
Bluetooth und Funk prüfen die Tests nicht.
Kameras (ab 0.5.25): `tests/fake_go2rtc.py` spielt das Kamera-Programm mit den Antworten, die das echte in einem
Test-Linux gab. `tests/test_kamera.py` prüft, was die App aus einer Adresse macht und wo sie das Bild sucht, wenn sie
nur die IP bekommt, die Probe beim Hinzufügen mit allen Gründen, aus denen kein Bild kommt, das Livebild und sein Ende,
mehrere Zuschauer, dass über die Fernhilfe keines kommt und dass Name und Passwort nirgends auftauchen; ab 0.5.31 auch
das Vorschaubild: nur mit seinem Schalter, wie viele zugleich, wie lange, und dass es beim Ausschalten überall endet;
`tests/test_kamera_setup.py` das Einrichten, Aktualisieren, Anhalten und Entfernen auf einem nachgebauten Pi ohne
Download; `tests/test_mp4.py`, dass die Angaben zum Bild an der richtigen Stelle stehen, wenn eine Kamera sie erst spät
schickt. Das Abspielen im Browser und eine echte Kamera prüfen die Tests nicht.
„Gleichmäßig“ (ab 0.5.7) prüft `tests/test_valve.py`: die Regeln mit erfundenen Temperaturen, dazu ein gerechneter Raum
(Heizkörper, Wände, Nacht und Morgen), in dem die Öffnung gleichmäßig bleibt statt zwischen 5 und 60 % zu springen, auch
mit einem zu starken Heizkörper und mit einem Thermostat, das die Wärme seines Heizkörpers mitmisst; in der App mit dem
nachgespielten Thermostat – Ein und Aus, ein Thermostat, das nicht antwortet, „sanft“ von anderswo, die Zeit nach einem
Update, der Verlauf und Neustarts, auch während das Ventil zu ist oder aufheizt. Ab 0.5.23 dazu der Ausfall: Im
gerechneten Raum fällt der Pi in der Nacht aus, und draußen wird es 10 °C kälter – das Thermostat hält den Raum allein
auf gut 1 °C genau, und sein Heizplan geht weiter; mit den Werten von früher würde es dort mehr als 3 °C zu kalt.
Außerdem, dass es die sicheren Werte in jedem Augenblick hat und wie die App nach einem Update auf neue umstellt. Das
Auf und Zu der echten entsteht in diesem Raum allerdings auch mit den alten Regeln nicht. Deshalb gibt es ab 0.5.33
einen zweiten, nach den Aufzeichnungen zweier echter Thermostate gerechneten: mit Sonne, Lüften, einem Ventil, das erst
ab ein paar Prozent warmes Wasser durchlässt, und einem Motor, der so kleine Öffnungen nur ungefähr trifft – ab 0.5.42
auch nachts ohne warmes Wasser, am Wochenende bis 7 Uhr. Mit den Schritten von 5 % fließt es dort mindestens 15-mal am
Tag an oder hört auf, mit denen von 1 % höchstens 5-mal, gleich ab welcher Öffnung es fließt. Dazu ein falscher Anfang
(25 statt 3 % und umgekehrt), Abende ohne warmes Wasser, dieselbe Temperatur Tag und Nacht, der Ausfall des Pi am
Nachmittag und ein Wert allein, der das Ventil nur schließt. Auch das nachgespielte Thermostat bewegt sein Ventil so.
Wie sich ein echter Raum mit echtem Heizkörper verhält und ob der echte Motor jedem Prozent folgt, prüfen die Tests
nicht.
Den Ruhe-Vergleich (ab 0.5.42) prüft `tests/test_ruhe.py` mit erfundenen Tagen: was zählt und was nicht – der Morgen,
der Abend, ein offenes Fenster, ein ausgeschaltetes Thermostat, eines, das nicht warm wird, eine Lücke, „Sanft“ –, ab
wann ein W600 offen ist, sieben Tage über einen Monatswechsel, der Tag der Zeitumstellung und das Lesen ohne PIN.
Den Aqara W600 (ab 0.5.9) prüft `tests/test_w600.py` mit einem W600, den `tests/fake_mqtt.py` nach seiner
Gerätedefinition in Zigbee2MQTT nachbaut – auch einem, der Befehle verliert: der Plan, den die App führt (ein Wechsel,
eine Änderung von Hand bis zum nächsten Wechsel, ein Wechsel, der erst beim zweiten Versuch ankommt), Aus und Ein, Boost
und zurück, das Nachfragen nach dem Ventil (auch eine alte Antwort, die nicht zählt) und der Verlauf, der Raumfühler
(wann die App seinen Wert schickt, ein alter Wert, der W600, der zu seinem eigenen Fühler zurückgeht), das Einmessen,
Störungen, die Korrektur in 0,1 °C, die Einstellungen nach einem Update, ein Neustart der App, ein Raum mit SONOFF und
W600 und ein bekanntes Thermostat, das sich als W600 zeigt. Ab 0.5.23 auch einen neuen W600, der ab Werk seinem eigenen
Wochenplan folgt: wann die App ihn ausschaltet, wenn er nicht antwortet, wenn jemand dazwischen „Aus“ drückt, und nach
einem neuen Anlernen. Ab 0.5.24 der Weg des Heizplans auf das Gerät: wie er umgerechnet wird und wann er nicht passt,
was in welcher Nachricht hinausgeht, Fehlschläge und das Aufgeben, ein Plan oder Frostschutz, der sich unterwegs ändert,
ein verlorener Auftrag neben der alten Erfolgsmeldung; dann sein eigenes Umschalten, ein ausgebliebener Wechsel, eine
Änderung von Hand kurz danach, die App war weg, Aus und Ein am Gerät, Boost ohne den Pi, ein Firmware-Update – und die
tägliche Frage nach neuer Firmware. Ob der echte W600 einen Plan so annimmt und danach umschaltet, wie schnell er
antwortet und wie oft er Befehle verliert, prüfen die Tests nicht. Ab 0.5.40 auch das Neu-Einstellen nach dem Einmessen,
mit einem W600, der danach so langsam öffnet wie der echte: wie weit und wie lange die App ihn niedriger stellt, dass
sein Heizplan weiterläuft und eine Änderung von Hand bleibt, was geschieht, wenn in der Zeit jemand etwas anderes
einstellt, der Plan wechselt, ein Fenster aufgeht, ein Befehl verloren geht oder die App neu startet. Ob der echte
danach wirklich gleich weit öffnet, prüfen die Tests nicht.
Das Kalibrieren nach einem bestimmten Raumfühler, „Laufend nachstellen“ und „Gleichmäßig“ beim Aqara W600 (ab 0.5.36)
prüft `tests/test_korrektur.py`: die Regeln mit erfundenen Temperaturen; dazu gerechnete Räume, in denen das Thermostat
umso mehr zu viel zeigt, je wärmer sein Heizkörper ist, und ein W600, der so träge nachregelt wie der echte – mild und
kalt, mit einem knappen und einem reichlichen Heizkörper, und wenn er seine Temperatur erst spät meldet. Dort bekommt er
nur ein paarmal am Tag eine andere Korrektur, auch wenn es nach kalten Tagen mild wird. In der App mit nachgespielten
Geräten: ein Befehl, der verloren geht, ein stummer Raumfühler und einer, der in einen anderen Raum kommt, eine
Korrektur, die jemand anderswo ändert, ein Firmware-Update und ein Neustart. Ob ein echter W600 auf so kleine Änderungen
sein Ventil bewegt, und wie schnell, prüfen die Tests nicht.
Ab 0.5.38 prüft er auch „Erst, wenn es passt“: wann es passt und wann nicht; in gerechneten Räumen, dass die
Korrektur damit besser sitzt als ohne zu warten, wann immer man drückt; in der App mit nachgespielten Geräten das
Drücken zur falschen und zur richtigen Zeit, noch einmal und mit einem anderen Fühler, einen Fühler aus einem anderen
Raum, die Absenkung vorher, einen Tag ohne passenden Moment, das Beenden, einen Befehl, der verloren geht, eine
Korrektur, die das Gerät nicht kann, ein Firmware-Update und den Neustart, auch nachts. Ab 0.5.40 auch ein W600, der
3 °C zu wenig zeigt: Der ausgesuchte Raumfühler sagt, ob es warm ist, nicht ein anderer im selben Raum. Ab 0.5.41 auch
„Jetzt kalibrieren“: dass die Korrektur sofort kommt und in gerechneten Räumen zu jeder Tageszeit genau einmal
nachgerechnet wird; dazu zweimal Drücken, während das Thermostat noch die alte Temperatur zeigt, ein Fühler, der gerade
erst hingelegt wurde, das Beenden und den Neustart. Dass die App an einem echten Thermostat danach die richtige
Korrektur einstellt, prüfen die Tests nicht.
„Wird nicht wärmer“ und „Kühler als eingestellt“ (ab 0.5.37) prüft `tests/test_kalt.py`: die Regeln mit erfundenen
Temperaturen; dazu ein gerechneter Raum mit Heizkörper, mild und kalt, mit „Gleichmäßig“ und ab Werk – solange die
Heizung läuft, meldet sich nichts, bleibt das warme Wasser aus, kommt die Meldung am selben Tag. In der App mit
nachgespielten Geräten: ein Raum und mehrere, zwei Thermostate in einem Raum, „OK“ mit und ohne Neustart, eine andere
Korrektur, welcher Raumfühler gilt, ein stummes Thermostat, ein Firmware-Update und was nicht zählt. Einen echten
Ausfall der Heizung prüfen die Tests nicht.
Was beim Senden der Heizpläne geschieht (ab 0.5.39), prüft `tests/test_senden.py` mit nachgespielten Geräten – AeroFlow,
SONOFF und W600 –: eine von Hand verstellte Temperatur, die Minuten vor einem Wechsel, die fehlende Uhrzeit und ein
verlorener Befehl; „Alle Heizpläne senden“ mit Heizungen, die aus sind oder nicht antworten, und mit einem Plan, der auf
eine nicht passt; und was die Liste danach sagt. „Inaktiv“ prüft `tests/test_inaktiv.py`: dass an so einer Heizung
nichts mehr ankommt, auch nichts von dem, was die App von selbst tut, dass niemand etwas meldet, und wie es danach
weitergeht. Dass ein echtes SONOFF nach dem Senden sofort umschaltet, prüfen die Tests nicht.
Das Aussehen (ab 0.5.22) prüft `tests/test_looks.py`: Die Wahl gilt für alle, übersteht einen Neustart, braucht die PIN,
und ein unbekanntes Schema wird nicht genommen. Dazu liest er `web/looks.css` und rechnet für jedes Schema, hell und
dunkel, den Kontrast von Schrift, Symbolen und Rändern auf jedem Grund, auf dem sie stehen können – auch durch die
durchscheinenden Kacheln von „Glas“ – und wie weit die Farben der Diagramme für farbenblinde Augen auseinanderliegen.
Wie die Seite auf einem echten Handy oder einem alten Tablet aussieht, prüfen die Tests nicht.
Den Aufbau der Seite (ab 0.5.29) prüft `tests/test_page.py`, ohne Browser, nur an den Dateien: die vier großen Tabs, die
der Einrichtung und die Laschen unter „System“, dass es jeden Platz gibt, in den die Seite schreibt, dass jeder Knopf
etwas tut, dass unter „Video“ kein Bild ohne Antippen oder den Schalter „Vorschaubild“ geholt wird, dass **Löschen** bei
jedem Gerät zu sehen ist und immer erst nachfragt (ab 0.5.44) und dass kein Text auf einen Ort verweist, den es nicht
mehr gibt. Dass sich „Verbrauch“ ohne PIN lesen, aber nicht einstellen lässt, prüfen `tests/test_power.py`,
`tests/test_energy.py` und `tests/test_cycles.py`. Was beim Antippen wirklich geschieht, prüfen die Tests nicht.
Das Startbild (ab 0.5.32) prüft `tests/test_start.py`: an, aus und Farbe für alle, über einen Neustart hinweg und nur
mit PIN; die Zeichen der Räume; alle Lampen auf einmal und die vier Tasten, auch mit Lampen, die sich nicht dimmen
lassen oder keinen Strom haben, und neben „Licht bei Bewegung“; „Keine Antwort“ mit seinem **OK**; die Kurve des Stroms.
Dazu liest er `web/panel.js` und `web/panel.css`: dieselben Farben, Tasten und Zeichen wie in der App, der Kontrast der
Schrift in allen vier Farben, nichts, was ein älteres iPad nicht kennt, und kein Funktionsname, den es in den Dateien
der Seite zweimal gibt – daran lag es, dass von 0.4.24 bis 0.5.31 bei „An durch Bewegung · aus um 21:14 Uhr“ die Uhrzeit
fehlte. Wie es auf einem echten Tablet aussieht und sich bedienen lässt, prüfen die Tests nicht.

Die Meldungen aufs Handy (ab 0.5.45) prüft `tests/test_handy.py` mit nachgespielten Handys und einem nachgespielten
Apple – nichts geht ins Internet: das Anmelden mit gültigem, altem und falschem Code; was gemeldet wird und was nicht,
auch nach einem Neustart, nach **Geleert** und bei noch mehr Post; kein Internet, abgelehnte Meldungen und Handys, die
keine mehr annehmen; die PIN; und dass weder Schlüssel noch Codes im Protokoll, in der Schnittstelle oder in der Datei
für den Helfer stehen. Die Verschlüsselung vergleicht er mit den Beispielen der Normen (RFC 8291, RFC 6979) und macht
sie mit dem Schlüssel des Handys wieder auf; den QR-Code liest er in allen Größen zurück. Dazu passen die beiden Seiten
zusammen, die auf holitherm.de (`handy/`) und die zu Hause. Ob ein echtes Handy die Meldung zeigt, prüfen die Tests
nicht.

Sicheres Speichern (ab 0.5.34) prüft `tests/test_files.py`: die Reihenfolge, in der etwas auf die Speicherkarte kommt;
was ein Stromausfall übrig lässt – leere Dateien, Nullen, halbe Zeilen –; eine volle Speicherkarte; die Fassung davor,
der Hinweis dazu und sein **OK**. Die Sicherung prüft `tests/test_backup.py` an einem Ordner, der einen Pi mit
erfundenen Daten spielt, und mit dem echten Teil von `install.py`: was hineinkommt und was nicht, Verweise auf fremde
Dateien, Dateien, die sich gerade ändern, welche Sicherungen bleiben, auch mit einer falschen Uhr, das Verschlüsseln an
veröffentlichten Beispielen, jede Veränderung der Datei, das Passwort, die Nacht, tagelange Fehlschläge und das
Speichern im Browser. Ob eine Speicherkarte hält, was sie dem Pi meldet, prüfen die Tests nicht.

Das Zurückspielen (ab 0.5.35) prüft `tests/test_restore.py`, ebenfalls mit dem echten Teil von `install.py`: aus der
Liste, aus einer Datei und auf einem anderen Pi; was dabei bleibt, wie es hier ist; Dateien, die keine Sicherung sind
oder Fremdes mitbringen; einen Stromausfall nach jedem einzelnen Schritt; den Weg zurück, wenn HoLiTherm nicht startet;
und die Programme, die danach noch fehlen. Die Kopie auf dem USB-Stick prüft `tests/test_usb_stick.py` mit
nachgebildeten Laufwerken (`tests/fake_usb.py`): welche angeboten werden, welche Kopien bleiben, abgezogene, volle,
schreibgeschützte und unehrliche Sticks, der Hinweis nach drei Tagen und die Seite dazu. Einen echten Stick und das
echte Einhängen kennen die Tests nicht.

## Ideen für später

- Paket für das NAS (Docker); automatische Updates (nur freigegebener Versionen).
- Raum-Ansicht, Teil 2: von *Haustechnik* in den Raum (nach PIN); der Strom des Raums (heute, Woche).
- Verbrauch: die Zähler des Hauses – Strom, Gas und Wasser –, optisch gelesen mit einem Lesekopf oder Aufsatz am Zähler.
- Licht: ein Schalter nur für einzelne Lampen eines Raums; das Sicherheitsnetz in der Lampe (`on_time`) nach einem
  Test mit einer echten Lampe.
- Laufend nachstellen nach einem Raumfühler auch für die AeroFlow-Heizungen (bei Thermostaten ab 0.5.36).
- Verlauf und Kosten, Teil 2: Woche und Monat als Balken, Vergleich, „Als Tabelle speichern“, Aufräumen (0.4.15).
- Steckdosen, Teil 2: die gemessenen kWh in Verlauf und Kosten statt der Schätzung.
- Strom, Teil 3: ein Wächter für Kühlschrank und Gefriergerät; später die Spülmaschine (Durchgänge wie bei
  Waschmaschine und Trockner).
- Heizungen zusätzlich in Apple Home einbinden.
- Kameras, Teil 2: auch solche, die ihr Bild nur an Apple Home geben (über HomeKit, zum Beispiel die Aqara E1).
- Matter, Teil 2: Thermostate als Heizungen, Raumfühler, Schalter und Bewegungsmelder (ab 0.5.20 Steckdosen und Lampen).

## Lizenz

Copyright © 2026 antratec

HoLiTherm ist freie Software unter der **GNU General Public License, Version 3**
(siehe [LICENSE](LICENSE)): Sie darf genutzt, verändert und weitergegeben werden – wer eine
veränderte Version weitergibt, muss deren Quellcode ebenfalls unter dieser Lizenz offenlegen.
HoLiTherm wird ohne jede Gewährleistung bereitgestellt.

Die Schrift Atkinson Hyperlegible Next (Braille Institute; lateinischer Teil, von Google Fonts) in `web/fonts/` und
`handy/` steht unter der SIL Open Font License 1.1 (siehe [web/fonts/OFL.txt](web/fonts/OFL.txt)).

Das Programm des Thread-Routers in `thread/` ist der OpenThread Border Router; für seine Teile gelten eigene, freie
Lizenzen, und dort steht auch, wo der Quelltext liegt (siehe [thread/LIZENZEN.txt](thread/LIZENZEN.txt)).

Das Matter-Programm (matter-server und matter.js, Apache License 2.0) gehört nicht zu HoLiTherm: Der Pi lädt es mit seinen
Bausteinen erst beim Einrichten von npmjs.org. In `matter/` steht nur, welche Bausteine das sind, mit ihren Prüfsummen und
Lizenzen.

Das Kamera-Programm (go2rtc, MIT-Lizenz) gehört ebenfalls nicht zu HoLiTherm: Der Pi lädt es erst beim Einrichten von
GitHub.
