"""„Gleichmäßig“ (ab 0.5.7): die App hält das Ventil eines SONOFF-Thermostats fast gleich weit offen – wie ein normaler
Thermostatkopf – und weiß dadurch, wie weit es offen ist. Das Thermostat selbst meldet das nicht (heizapp.trv).

Ab 0.5.23 bleibt es dabei auch ohne den Pi warm. Das Thermostat hat immer dieselben zwei Werte wie ab Werk: beim Heizen
100 % offen, und es heizt, sobald es 1 °C zu kalt ist. Die App stellt nur, wie weit es in seinen Pausen offen ist – und
sie sorgt dafür, dass es fast immer Pause macht. Fällt der Pi aus (oder der Stick, oder der Funk), hält das Thermostat
die Temperatur allein: 1 °C zu kalt – ganz auf, bis der Sollwert erreicht ist, dann wieder so weit offen wie zuletzt.
Auch sein Heizplan läuft weiter. Bis 0.5.22 bekam es P Prozent beim Heizen und P − 5 % in den Pausen; am 23.12.2026 waren
das 5 und 0 %. Ohne die App wäre es morgens nicht mehr ganz aufgegangen, und schon mit ihr war es am Tag davor über eine
Stunde lang 0,9 °C zu kalt, weil 5 % nicht reichten.

Wie weit offen: P Prozent, sobald es 0,2 °C zu kalt ist, 5 % weniger, sobald es 0,3 °C zu warm ist – dazwischen rührt sich
das Ventil nicht. Wird es trotzdem kälter, geht es weiter auf, bevor das Thermostat selbst ganz aufmacht: bei 0,5 °C um
5 %, bei 0,8 °C um noch einmal 5 %. Dafür fragt die App alle 5 Minuten nach der Temperatur; von allein meldet das
Thermostat sie erst bei 0,5 °C Unterschied. Nach jeder ruhigen Stunde (siehe unten) schaut die App, wie warm es im Schnitt
war:

  im Schnitt 0,3 °C und mehr unter dem Sollwert, und es war meist P oder weiter offen –
  oder die ganze Stunde lang, und es blieb trotzdem darunter                        →  P 5 % höher
  im Schnitt 0,5 °C und mehr darüber, und es war meist weniger offen                →  P 5 % niedriger, außer diese
                                          kleinere Öffnung war in den letzten 24 Stunden schon einmal zu wenig

Bis 0.5.32 ging das Ventil schon beim Sollwert wieder 5 % zu, und P sank schon bei 0,1 °C zu warm. Im gerechneten Raum,
der den Aufzeichnungen vom Dezember 2026 gleicht, bewegt es sich jetzt halb so oft, und im Schnitt ist es 0,2 °C wärmer.

Liegt es bei gleichem Sollwert (seit einer halben Stunde) trotz gleichmäßiger Öffnung 1 °C darüber, war P zu groß: P geht
sofort um 5 % herunter – und nach jeder weiteren halben Stunde noch einmal, solange es so warm bleibt. In der ersten
halben Stunde nach dem Aufheizen sagt „zu warm“ nichts über P (es schießt übers Ziel hinaus). Wird es dagegen gleich
wieder so warm, wie es vor dem Zumachen war (siehe unten), war P zu groß – dann sofort. Genauso andersherum: Macht das
Thermostat von selbst ganz auf, weil es 1 °C zu kalt wurde, war P zu klein und geht um 5 % herauf – nur nicht in der
ersten halben Stunde nach dem Zumachen (es kühlt nach) oder nach einem neuen Sollwert.

Welches P passt, merkt sich die App je Sollwert (die 17 °C der Nacht brauchen weniger als die 22 °C am Tag) in
data.json; ein Sollwert ohne eigenes P beginnt mit dem des nächstgelegenen.

Ganz auf oder ganz zu geht das Ventil nur bei großem Abstand:

  1 °C und mehr zu kalt (morgens, wenn der Plan hochschaltet)   →  „heizt auf“: das Thermostat selbst, bis es warm ist
  2 °C und mehr zu warm (abends, wenn der Plan herunterschaltet), aus oder Fenster offen   →  „zu“: in den Pausen ganz
                                                         zu, bis es höchstens 0,3 °C zu warm ist

Nur mit P = 5 % ist es auch sonst ganz zu, solange es warm genug ist (P − 5).

Eine ruhige Stunde: der Sollwert blieb, kein Fenster offen, kein Boost, nicht aus, das Thermostat hat geantwortet – und
die letzte Änderung (von P, vom Sollwert, vom Zustand) ist eine halbe Stunde her: so lange braucht der Raum, bis man sie
sieht. Beim ersten Blick nach einem Neustart der App (etwa nach einem Update) zählt es, als liefe es schon eine halbe
Stunde so – ein Neustart kostet keinen Schritt. Ab 0.5.14 merkt sich die App in data.json auch, ob es gerade aufheizt
oder zu ist (und warum): Nach einem Neustart geht das Ventil nicht früher auf oder zu als ohne. Am 20.12.2026 öffnete
es nach dem Update wieder, obwohl es noch 0,7 °C zu warm war.

Stellt jemand die Temperatur-Korrektur anders ein – oder die App selbst (heizapp.korrektur, ab 0.5.36) –, springt, was das
Thermostat zeigt, auf einmal. Das sagt nichts über P: Es zählt wie ein neuer Sollwert (shifted).

Am echten Thermostat gesehen: Eine neue Öffnung für die Pausen gilt sofort, auch mitten in einer Pause – aber nur, wenn
alle drei Werte zusammen kommen (heizapp.trv.set_valve; 20.12.2026: 10 %, und nach 20 Minuten war es fast 1 °C wärmer).
Das Thermostat bleibt dabei in seiner Pause: Am 23.12.2026 bekam es mit 100 % und 1 °C Spielraum fünfmal eine neue
Öffnung, bei 23,7 bis 24,3 °C und 24 °C Sollwert – ganz auf ging es in den 55 Minuten nie.

Von 0.5.23 bis 0.5.32 schickte die App nur noch die eine Öffnung, die sich änderte. Damit ging das Ventil zu, aber nicht
wieder auf: Alle 20 Mal, die sie nach „ganz zu“ wieder 5 % wollte, wurde es weiter kälter, auch mit 10 und 15 %, bis das
Thermostat bei 1 °C zu kalt selbst ganz aufmachte – vier- bis sechsmal am Tag, den Morgen nicht mitgezählt (24. und
25.12.2026, zwei Thermostate). Zugegangen war es, weil P wegen 0,1 bis 0,4 °C von 10 auf 5 % sank. In den 22 Zeiten mit
10 % davor blieb es zwischen 0,3 °C zu kalt und 1 °C zu warm. Die Regeln selbst sind mit gerechneten Räumen geprüft
(tests/test_valve.py).
"""
from __future__ import annotations

STEP = 5            # per cent P moves by (after a quiet hour, at once when it is OFF_BY too warm or had to heat up)
LOWEST, FULL = 5, 100
MOST = FULL - STEP  # per cent open in its pauses at most: always less than while it heats
START = 25          # per cent without anything better (the real thermostat needed about a quarter, 17./18.12.2026)
SPIELRAUM = 1       # °C below the setpoint at which the thermostat opens fully by itself: the most it takes, as from the
                    # factory – the app keeps it closer than that
COLDER = ((2, -3), (5, 3), (8, 6))   # 0.1 °C too cold from which the valve is one step further open … and at which it
                                     # goes back (−3: 0.3 °C too warm): P − 5, P, P + 5, P + 10
HOT = 20            # 0.1 °C above the setpoint from which it closes … (until 0.5.9: 1 °C)
COOLED = 3          # … until it is at most this much too warm again
OFF_BY = 10         # 0.1 °C too warm while it runs evenly: P a STEP down at once …
AGAIN = 1800        # … and again after so many seconds while it stays that warm
TOO_COOL = 3        # 0.1 °C: a quiet hour this much below the setpoint on average, mostly at P or more: P up
TOO_WARM = 5        # … this much above on average, mostly below P: P down …
TRIED = 24 * 3600   # … but not to an opening that was too little within so many seconds
BELOW = 1           # 0.1 °C: at P or more the whole hour (WHOLE of it) and still this much below on average: P up
WHOLE = 0.9
HOUR = 3600         # seconds of a quiet hour
SETTLE = 1800       # seconds after a change before a quiet hour starts
GAP_MAX = 300       # seconds between two looks after which the hour starts anew (the app stopped, no answer)
KEEP = 12           # setpoints whose P the app keeps at most
WHY = {"warm": "zu warm", "aus": "ausgeschaltet", "fenster": "Fenster offen"}   # why „zu“


def _tenths(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _deg(tenths: float) -> str:
    """5 -> „0,5 °C“, 10 -> „1 °C“."""
    return f"{round(tenths) / 10:g} °C".replace(".", ",")


def learned_from(value) -> dict[int, int]:
    """What data.json keeps ({"220": 25, …}: setpoint in 0.1 °C -> P), checked – anything odd is left out."""
    out = {}
    for key, p in (value.items() if isinstance(value, dict) else ()):
        try:
            setpoint = int(key)
        except (TypeError, ValueError):
            continue
        p = _tenths(p)
        if p is not None and LOWEST <= p <= FULL and 50 <= setpoint <= 300:
            out[setpoint] = min(MOST, p)
    return out


def snap(percent: float) -> int:
    """To the next step of 5 %, within LOWEST … MOST."""
    return max(LOWEST, min(MOST, int(round(percent / STEP)) * STEP))


class Steady:
    """One thermostat in „Gleichmäßig“: look() at every poll with what it shows, opening() says how far it should be open
    in its pauses. learned: setpoint (0.1 °C) -> P; start: P for a setpoint while none has one yet; state: what kept()
    said before a restart of the app."""

    def __init__(self, learned=None, start: int = START, state=None):
        self.learned: dict[int, int] = learned_from(learned)
        self.start = snap(start) if _tenths(start) is not None else START
        self.phase = "gleich"            # or „auf“ (the thermostat heats up itself), „zu“
        self.why: str | None = None      # with „zu“: warm, aus or fenster
        self.more = 0                    # steps above P − 5: 0 warm enough … 3 the coldest, see COLDER
        if isinstance(state, dict):      # heating up or closed before the restart: so it goes on (ab 0.5.14)
            phase, why = state.get("phase"), state.get("warum")
            if phase == "auf" or (phase == "zu" and why in WHY):
                self.phase, self.why = phase, why if phase == "zu" else None
        self.setpoint: int | None = None
        self.changed = False             # learned changed: for data.json
        self._last: float | None = None  # time of the last look
        self._since: float | None = None  # since when the state (phase) is what it is
        self._sp_since: float | None = None   # … and the setpoint
        self._came: str | None = None     # the state before (auf or zu – None after the start)
        self._moved: float | None = None  # when P last went down because it was OFF_BY too warm
        self._little: dict[int, tuple[int, float]] = {}   # setpoint -> the last P that was too little, and when
        self._from = 0.0                 # the quiet hour counts from here
        self._secs = self._open = self._dev = 0.0
        # for the one who writes the opening (heizapp.service): a write under way, when to try again, how often it
        # failed in a row, when the app asked for the temperature, since when a thermostat that heats is waited for
        self.busy, self.retry, self.failed, self.waiting = False, 0.0, 0, None

    # ------------------------------------------------------------------ what it should have
    def p(self, setpoint: int | None = None) -> int:
        """P for a setpoint (0.1 °C; None: the one it has now)."""
        setpoint = self.setpoint if setpoint is None else setpoint
        if setpoint in self.learned:
            return self.learned[setpoint]
        if self.learned and setpoint is not None:
            return self.learned[min(self.learned, key=lambda s: (abs(s - setpoint), s))]
        return self.start

    def opening(self) -> int:
        """How far the valve is to be open in the thermostat's pauses, in per cent. While it heats up: as far as is right
        once it is warm."""
        if self.phase == "zu":
            return 0
        return max(0, min(MOST, self.p() - STEP + STEP * (self.more if self.phase == "gleich" else 0)))

    def may_wait(self, now: float) -> bool:
        """For a thermostat that heats just now with only a few per cent, as until 0.5.22: given its full opening it would
        open wide until the setpoint, only because of that. Better in its next pause – but it waits an hour at most,
        and not at all when it is cold."""
        self.waiting = now if self.waiting is None else self.waiting
        return self.more < len(COLDER) and now - self.waiting < HOUR

    def warming(self) -> bool:
        """Whether it is open further than once it is warm enough – that counts as heating, as it did until 0.5.22."""
        return self.phase == "gleich" and self.more > 0

    def kept(self) -> dict | None:
        """What data.json keeps of the state, so that a restart neither opens nor closes the valve early: „auf“, or „zu“
        with its reason – None while it runs evenly."""
        if self.phase == "gleich":
            return None
        return {"phase": "zu", "warum": self.why} if self.phase == "zu" else {"phase": "auf"}

    def view(self) -> dict:
        """For the page: the state, P now and what was learned (setpoint in °C, P), lowest setpoint first."""
        return {"phase": self.phase, "why": self.why, "p": self.p(),
                "learned": [[s / 10, p] for s, p in sorted(self.learned.items())]}

    # ------------------------------------------------------------------ one look
    def look(self, now: float, temp, setpoint, heating: bool, window: bool = False, off: bool = False,
             boost: bool = False) -> str | None:
        """What the thermostat shows now (temperatures in 0.1 °C); heating: it heats itself, fully open. Returns what
        changed, in words for the log and its Verlauf – None if nothing did. The small steps by COLDER are not worth
        a word."""
        temp, setpoint = _tenths(temp), _tenths(setpoint)
        if temp is None or setpoint is None:
            return None
        gap = self._last is None or not 0 <= now - self._last <= GAP_MAX
        step = 0.0 if gap else now - self._last
        if gap and self._last is not None:   # no look for a while: this hour does not count
            self._restart(now, max(0.0, self._from - now))
        self._last = now
        said = None
        if setpoint != self.setpoint:
            first, before = self.setpoint is None, self.p()
            # the first look (the app just started, after an update say): as if it had been so for half an hour
            self.setpoint, self._sp_since = setpoint, now - SETTLE if first else now
            self._restart(now, 0 if first else SETTLE)
            if not first and self.p() != before:
                said = f"Etwa {self.p()} % offen statt {before} % – Sollwert jetzt {_deg(setpoint)}"
        d = setpoint - temp   # > 0: too cold
        for i, (colder, back) in enumerate(COLDER):
            if d >= colder:
                self.more = max(self.more, i + 1)
            elif d <= back:
                self.more = min(self.more, i)
        phase, why = self._next(d, heating and not boost, window, off)
        if (phase, why) != (self.phase, self.why):
            return self._turn(now, d, phase, why)
        if self._since is None:
            self._since = now - SETTLE   # the first look: as above
        if self.phase != "gleich" or boost:   # fully open or closed: how far it is open evenly is said afterwards
            if boost:
                self._restart(now, SETTLE)
            return None
        # 1 °C too warm: P was too big – a step down at once, another every half hour while it stays so. Not in the first
        # half hour of a new setpoint (the room follows) or after heating up (it overshoots); getting that warm again
        # right after closing, though, is P's doing at once
        if -d >= OFF_BY and now - self._sp_since >= SETTLE and (now - self._since >= SETTLE or self._came == "zu") \
                and (self._moved is None or now - self._moved >= AGAIN):
            self._moved, old = now, self.p()
            if old > LOWEST:
                return self._learn(now, old - STEP, f"{_deg(-d)} zu warm")
        if now < self._from:
            return said
        self._secs += step
        self._open += step if self.more else 0.0
        self._dev += d * step
        if self._secs < HOUR:
            return said
        mean, share, old = self._dev / self._secs, self._open / self._secs, self.p()
        new = old
        if (mean >= TOO_COOL and share >= 0.5) or (mean >= BELOW and share >= WHOLE):
            new = min(MOST, old + STEP)
        elif mean <= -TOO_WARM and share <= 0.5 and not self._was_little(now, old - STEP):
            new = max(LOWEST, old - STEP)
        if new == old:
            self._restart(now, 0)
            return said
        return self._learn(now, new, f"im Schnitt {_deg(abs(mean))} zu {'kühl' if mean > 0 else 'warm'}")

    def shifted(self, now: float) -> None:
        """Its correction has changed: from now on it shows another temperature. That is no word about P – as with a new
        setpoint, the next half hour does not count."""
        self._sp_since = now
        self._restart(now, SETTLE)

    def _next(self, d: int, heating: bool, window: bool, off: bool) -> tuple[str, str | None]:
        if off:
            return "zu", "aus"
        if window:
            return "zu", "fenster"
        if heating:
            return "auf", None
        if -d >= HOT or (self.phase == "zu" and self.why == "warm" and -d > COOLED):
            return "zu", "warm"
        return "gleich", None

    def _turn(self, now: float, d: int, phase: str, why: str | None) -> str:
        """Another state: since now, and in words. Out of an even run the thermostat only heats up when P was too small."""
        lately, came, old = self._since is None or now - self._since < SETTLE, self._came, self.p()
        was, self._came = self.phase, self.phase
        self.phase, self.why, self._since = phase, why, now
        self._restart(now, SETTLE)
        if phase == "zu":
            return f"Ventil zu – {_deg(-d)} zu warm" if why == "warm" else f"Ventil zu – {WHY[why]}"
        if phase == "gleich":   # from here on: warm just now is P − 5, as the thermostat has it from heating up
            self.more = sum(d >= colder for colder, _ in COLDER)
            return f"Wieder gleichmäßig, etwa {old} % offen"
        text = f"Heizt auf, ganz offen – {_deg(d)} zu kalt" if d > 0 else "Heizt auf, ganz offen"
        if was == "gleich" and d > 0 and now - self._sp_since >= SETTLE and not (lately and came in (None, "zu")) \
                and old < MOST:
            self._learn(now, old + STEP)
            return f"{text}, danach etwa {self.p()} % statt {old} %"
        return text

    def _learn(self, now: float, p: int, why: str = "") -> str:
        """P for this setpoint from now on – and that in words."""
        old, self.learned[self.setpoint] = self.p(), p
        if p > old:
            self._little[self.setpoint] = old, now
        while len(self.learned) > KEEP:   # the setpoint farthest from this one goes
            del self.learned[max(self.learned, key=lambda s: (abs(s - self.setpoint), s))]
        self.changed = True
        self._restart(now, SETTLE)
        return f"Etwa {p} % offen statt {old} % – {why}"

    def _was_little(self, now: float, p: int) -> bool:
        """Whether this P (or more) was too little for the setpoint within the last day: then it is not tried again yet."""
        little, when = self._little.get(self.setpoint, (0, 0.0))
        return p <= little and now - when < TRIED

    def _restart(self, now: float, settle: float) -> None:
        self._from = now + settle
        self._secs = self._open = self._dev = 0.0
