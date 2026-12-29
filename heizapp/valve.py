"""„Gleichmäßig“ (ab 0.5.7): die App hält das Ventil eines SONOFF-Thermostats gleich weit offen – wie ein normaler
Thermostatkopf – und weiß dadurch, wie weit es offen ist. Das Thermostat selbst meldet das nicht (heizapp.trv).

Ab 0.5.23 bleibt es dabei auch ohne den Pi warm. Das Thermostat heizt von selbst, sobald es 1 °C zu kalt ist, bis der
Sollwert erreicht ist. Die App stellt nur, wie weit es in seinen Pausen offen ist – und sie sorgt dafür, dass es fast immer
Pause macht. Fällt der Pi aus (oder der Stick, oder der Funk), hält das Thermostat die Temperatur allein: 1 °C zu kalt –
auf, bis es warm ist, dann wieder so weit offen wie zuletzt. Auch sein Heizplan läuft weiter. Bis 0.5.22 ging es beim Heizen
nur P Prozent weit auf; am 23.12.2026 waren das 5 %. Ohne die App wäre es morgens nicht warm geworden.

Wie weit offen (ab 0.5.42): P Prozent. Zwischen 0,5 °C zu kalt und 0,6 °C zu warm rührt sich das Ventil nicht. Weiter weg
vom Sollwert geht es in kleinen Schritten mit:

  1,1 °C zu warm  →  P − 3 %, bis es nur noch 0,9 °C zu warm ist
  0,6 °C zu warm  →  P − 1 %, bis es nur noch 0,1 °C zu warm ist
  0,5 °C zu kalt  →  P + 2 %, bis es nur noch 0,3 °C zu kalt ist
  0,9 °C zu kalt  →  P + 3 %, bis es nur noch 0,7 °C zu kalt ist

Dafür fragt die App alle 5 Minuten nach der Temperatur; von allein meldet das Thermostat sie erst bei 0,5 °C Unterschied.

Bis 0.5.41 ging alles in Schritten von 5 %. An einem der echten Heizkörper war das Ventil deshalb abwechselnd zu und 5 % offen,
17- bis 19-mal am Tag (26. bis 28.12.2026). Versuche dort am 27.12.: 2 % sind so gut wie zu, 4 % heizen fast wie 5 % – es kommt
auf jedes Prozent an. In gerechneten Räumen, die diesen Aufzeichnungen gleichen, wechselt es jetzt zwischen 9 und 22 Uhr nur
noch 3- bis 4-mal zwischen zu und offen statt 17-mal, der Motor legt ein gutes Drittel des Weges zurück, und die Temperatur
schwankt nicht mehr als vorher.

Welches P passt, lernt die App je Sollwert (die 17 °C der Nacht brauchen weniger als die 22 °C am Tag) und merkt es sich in
data.json; ein Sollwert ohne eigenes P beginnt mit dem des nächstgelegenen:

  zwei ruhige Stunden lang im Schnitt 0,3 °C und mehr zu kühl, und es wird nicht noch kälter   →  P größer
  zwei ruhige Stunden lang im Schnitt 0,5 °C und mehr zu warm    →  P kleiner, aber nicht auf eine Öffnung, die in den
                                                                    letzten 24 Stunden schon einmal zu wenig war
  1 °C zu warm, obwohl der Sollwert seit einer halben Stunde gilt   →  P sofort kleiner, danach jede halbe Stunde wieder
  das Thermostat hat von selbst geheizt, weil es 1 °C zu kalt war, und es wurde bald wärmer   →  danach P größer

Ein Schritt ist 1 % (nach dem Heizen von selbst: 3 %). Geht es innerhalb von sechs Stunden noch einmal in dieselbe Richtung,
werden daraus 2, 3 und dann je 5 % (nach unten höchstens ein Drittel von P): So kommt P auch dann schnell an, wenn es weit
danebenlag. In der ersten halben Stunde nach dem Aufheizen sagt „zu warm“ nichts über P (es schießt übers Ziel hinaus), nach dem
Zumachen „zu kalt“ nichts (es kühlt nach). Wird es dagegen gleich wieder so warm, wie es vor dem Zumachen war, war P zu groß.

Manchmal kommt gar kein warmes Wasser: Die Heizung im Haus senkt nachts ab. An den echten Heizkörpern kam es am Wochenende erst
gegen 7 Uhr statt um 6, und am 28.12.2026 fehlte es abends anderthalb Stunden. Das sagt nichts über P. Darum lernt die App
nichts, solange es trotz offenem Ventil immer kälter wird, und auch nicht, wenn es nach dem Aufmachen länger als eine halbe
Stunde gedauert hat, bis es wärmer wurde (bis 0.5.41 ging P an dem Abend um 5 % herauf und anderthalb Stunden später zurück).

Ganz zu oder ganz auf geht das Ventil nur bei großem Abstand:

  2 °C und mehr zu warm (abends, wenn der Plan herunterschaltet), aus oder Fenster offen   →  „zu“, bis es höchstens
                                                                                              0,3 °C zu warm ist
  2 °C und mehr zu kalt (morgens, wenn der Plan hochschaltet)   →  „heizt auf“, ganz offen, bis es warm ist
  1 bis 2 °C zu kalt (das Thermostat heizt von selbst)          →  „heizt auf“, aber nur so weit wie CAPS: mit einem P bis
                                                                   10 % sind das 30 %. Der Motor läuft kürzer, und es wird
                                                                   fast so schnell warm.

Mit einem P bis 3 % ist es auch sonst zu, wenn es deutlich zu warm ist.

Ruhig ist eine Stunde, wenn der Sollwert blieb, kein Fenster offen war, kein Boost, nicht aus, das Thermostat geantwortet hat –
und die letzte Änderung (von P, vom Sollwert, vom Zustand) eine halbe Stunde her ist: so lange braucht der Raum, bis man sie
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
25.12.2026, zwei Thermostate). Die Regeln selbst sind mit gerechneten Räumen geprüft (tests/test_valve.py).
"""
from __future__ import annotations

FULL = 100
LOWEST, MOST = 1, 95   # per cent P can be; MOST: open in its pauses at most – always less than while it heats
START = 25          # per cent without anything better (the real thermostat needed about a quarter, 17./18.12.2026)
FLOWS = 3           # per cent from which on warm water may come through (27.12.2026: 2 % was like closed, 4 % almost like 5 %)
SPIELRAUM = 1       # °C below the setpoint at which the thermostat opens by itself: the most it takes, as from the factory –
                    # the app keeps it closer than that
LEVELS = ((-9, -11), (-1, -6), (5, 3), (9, 7))   # 0.1 °C too cold from which the valve goes to the next level … and at which
                                                 # it goes back (−1: 0.1 °C too warm)
OPENS = (-3, -1, 0, 2, 3)   # per cent it is open on each level, against P
EVEN = OPENS.index(0)       # the level on which it is open P: between 0.5 °C too cold and 0.6 °C too warm
CAPS = (30, 50, 70, 90, FULL)   # per cent it opens when it heats by itself: the first of them that is …
MORE = 20           # … this much more than P …
COLD = 20           # … but fully from this much too cold on (0.1 °C)
HOT = 20            # 0.1 °C above the setpoint from which it closes … (until 0.5.9: 1 °C)
COOLED = 3          # … until it is at most this much too warm again
OFF_BY = 10         # 0.1 °C too warm while it runs evenly: P goes down at once …
AGAIN = 1800        # … and again after so many seconds while it stays that warm
TOO_COOL = 3        # 0.1 °C: quiet hours this much below the setpoint on average: P up …
FALLS = 2           # … unless it is this much cooler at their end than at their beginning: is there any warm water?
TOO_WARM = 5        # … this much above on average: P down …
TRIED = 24 * 3600   # … but not to an opening that was too little within so many seconds
STEPS = (1, 2, 3, 5)   # per cent P moves by: at first, and each time it goes on in the same direction …
SAME = 6 * 3600     # … within so many seconds
HEATED = 2          # … and with which of them it begins when the thermostat had to heat by itself
QUIET = 2 * 3600    # seconds of the quiet hours
SETTLE = 1800       # seconds after a change before the quiet hours begin
WARMER = 3          # 0.1 °C warmer than at its coldest since the valve opened: warm water is there …
SOON = 1800         # … from the beginning if that took so many seconds at most
GAP_MAX = 300       # seconds between two looks after which the quiet hours start anew (the app stopped, no answer)
KEEP = 12           # setpoints whose P the app keeps at most
WHY = {"warm": "zu warm", "aus": "ausgeschaltet", "fenster": "Fenster offen"}   # why „zu“


def _tenths(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _deg(tenths: float) -> str:
    """5 -> „0,5 °C“, 10 -> „1 °C“."""
    return f"{round(tenths) / 10:g} °C".replace(".", ",")


def _lasted(seconds: float) -> str:
    """„49 Minuten“ – from two hours on „7 Stunden“."""
    return f"{round(seconds / 60)} Minuten" if seconds < 7200 else f"{round(seconds / 3600)} Stunden"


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
    """A whole per cent within LOWEST … MOST."""
    return max(LOWEST, min(MOST, round(percent)))


class Steady:
    """One thermostat in „Gleichmäßig“: look() at every poll with what it shows, opening() says how far it should be open
    in its pauses, heats() how far while it heats by itself. learned: setpoint (0.1 °C) -> P; start: P for a setpoint while
    none has one yet; state: what kept() said before a restart of the app."""

    def __init__(self, learned=None, start: int = START, state=None):
        self.learned: dict[int, int] = learned_from(learned)
        self.start = snap(start) if _tenths(start) is not None else START
        self.phase = "gleich"            # or „auf“ (the thermostat heats up itself), „zu“
        self.why: str | None = None      # with „zu“: warm, aus or fenster
        self.level = EVEN                # how far off the setpoint it is, see LEVELS and OPENS
        self.full = self.boost = False   # with „auf“: fully open, not only as far as a CAP; „volle Kraft“ is on
        if isinstance(state, dict):      # heating up or closed before the restart: so it goes on (ab 0.5.14)
            phase, why = state.get("phase"), state.get("warum")
            if phase == "auf" or (phase == "zu" and why in WHY):
                self.phase, self.why = phase, why if phase == "zu" else None
                self.full = phase == "auf" and state.get("voll") is not False   # until 0.5.41 it was always fully open
        self.setpoint: int | None = None
        self.changed = False             # learned changed: for data.json
        self._last: float | None = None  # time of the last look
        self._since: float | None = None  # since when the state (phase) is what it is
        self._sp_since: float | None = None   # … and the setpoint
        self._came: str | None = None     # the state before (auf or zu – None after the start)
        # with „auf“: since when, and whether out of an even run (None: nobody saw it begin), the lowest temperature since,
        # and when it was WARMER than that
        self._opened: tuple[float, bool] | None = None
        self._lowest, self._warmer = 0, None
        self._moved: float | None = None  # when P last went down because it was OFF_BY too warm
        self._little: dict[int, tuple[int, float]] = {}   # setpoint -> the last P that was too little, and when
        self._run: tuple | None = None    # P moved last: setpoint, which way (1, -1), how often in a row, when
        self._from = 0.0                 # the quiet hours count from here
        self._secs = self._dev = 0.0
        self._first: int | None = None   # how warm it was at their beginning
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
        return max(0, min(MOST, self.p() + (OPENS[self.level] if self.phase == "gleich" else 0)))

    def heats(self) -> int:
        """How far it is to open when the thermostat heats by itself: fully when it is cold (COLD), and in good time before
        that – while it is closed, for the next morning. Else a CAP: so it is as warm, and the motor has less to do."""
        if self.phase == "zu" or self.full or self.boost:
            return FULL
        return next(c for c in CAPS if c >= min(FULL, self.p() + MORE))

    def wide(self) -> str:
        """The same in words: „ganz“ or „30 %“ (offen)."""
        return "ganz" if self.heats() == FULL else f"{self.heats()} %"

    def asks(self) -> bool:
        """Whether the app wants to know how warm it is, not only what the thermostat says by itself: while it runs evenly, and
        while it heats until it has got warmer – that says when the warm water came."""
        return self.phase == "gleich" or (self.phase == "auf" and self._opened is not None and self._warmer is None)

    def may_wait(self, now: float) -> bool:
        """For a thermostat that heats just now with only a few per cent, as until 0.5.22: given more, it would open wide
        until the setpoint, only because of that. Better in its next pause – but it waits an hour at most, and not at all when
        it is cold."""
        self.waiting = now if self.waiting is None else self.waiting
        return self.level < len(LEVELS) and now - self.waiting < 3600

    def warming(self) -> bool:
        """Whether warm water flows in its pause, too: that counts as heating, as it does with an Aqara W600."""
        return self.phase == "gleich" and self.opening() >= FLOWS

    def kept(self) -> dict | None:
        """What data.json keeps of the state, so that a restart neither opens nor closes the valve early: „auf“ (voll: False
        if not fully), or „zu“ with its reason – None while it runs evenly."""
        if self.phase == "gleich":
            return None
        if self.phase == "zu":
            return {"phase": "zu", "warum": self.why}
        return {"phase": "auf"} if self.full else {"phase": "auf", "voll": False}

    def view(self) -> dict:
        """For the page: the state, P now and what was learned (setpoint in °C, P), lowest setpoint first."""
        return {"phase": self.phase, "why": self.why, "p": self.p(),
                "learned": [[s / 10, p] for s, p in sorted(self.learned.items())]}

    # ------------------------------------------------------------------ one look
    def look(self, now: float, temp, setpoint, heating: bool, window: bool = False, off: bool = False,
             boost: bool = False) -> str | None:
        """What the thermostat shows now (temperatures in 0.1 °C); heating: it heats by itself, open as far as heats() says.
        Returns what changed, in words for the log and its Verlauf – None if nothing did. Going from one level to another is
        not worth a word."""
        temp, setpoint = _tenths(temp), _tenths(setpoint)
        if temp is None or setpoint is None:
            return None
        gap = self._last is None or not 0 <= now - self._last <= GAP_MAX
        step = 0.0 if gap else now - self._last
        if gap and self._last is not None:   # no look for a while: these hours do not count
            self._restart(now, max(0.0, self._from - now))
            self._opened = None
        self._last, self.boost = now, boost
        said = None
        if setpoint != self.setpoint:
            first, before = self.setpoint is None, self.p()
            # the first look (the app just started, after an update say): as if it had been so for half an hour
            self.setpoint, self._sp_since = setpoint, now - SETTLE if first else now
            self._restart(now, 0 if first else SETTLE)
            if not first and self.p() != before:
                said = f"Etwa {self.p()} % offen statt {before} % – Sollwert jetzt {_deg(setpoint)}"
        d = setpoint - temp   # > 0: too cold
        self._shift(d)
        phase, why = self._next(d, heating and not boost, window, off)
        if self.phase == "auf":
            self._heats_up(now, d, temp)   # the last time, too: it may be warm at once
        if (phase, why) != (self.phase, self.why):
            return self._turn(now, d, temp, phase, why)
        if self._since is None:
            self._since = now - SETTLE   # the first look: as above
        if phase != "gleich" or boost:   # heating up or closed: how far it is open evenly is said afterwards
            if boost:
                self._restart(now, SETTLE)
            return None
        # 1 °C too warm: P was too big – less at once, and again every half hour while it stays so. Not in the first half hour
        # of a new setpoint (the room follows) or after heating up (it overshoots); getting that warm again right after
        # closing, though, is P's doing at once
        if -d >= OFF_BY and now - self._sp_since >= SETTLE and (now - self._since >= SETTLE or self._came == "zu") \
                and (self._moved is None or now - self._moved >= AGAIN):
            self._moved = now
            if self.p() > LOWEST:
                return self._learn(now, -1, f"{_deg(-d)} zu warm")
        if now < self._from:
            return said
        self._first = temp if self._first is None else self._first
        self._secs += step
        self._dev += d * step
        if self._secs < QUIET:
            return said
        mean, cooler = self._dev / self._secs, self._first - temp
        self._restart(now, 0)
        if mean >= TOO_COOL and cooler < FALLS and self.p() < MOST:
            return self._learn(now, 1, f"im Schnitt {_deg(mean)} zu kühl")
        if mean <= -TOO_WARM and self.p() > self._least(now):
            return self._learn(now, -1, f"im Schnitt {_deg(-mean)} zu warm", least=self._least(now))
        return said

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

    def _turn(self, now: float, d: int, temp: int, phase: str, why: str | None) -> str:
        """Another state: since now, and in words."""
        lately, came = self._since is None or now - self._since < SETTLE, self._came
        was, opened = self.phase, self._opened
        self._came, self._opened = was, None
        self.phase, self.why, self._since = phase, why, now
        self._restart(now, SETTLE)
        if phase == "zu":
            return f"Ventil zu – {_deg(-d)} zu warm" if why == "warm" else f"Ventil zu – {WHY[why]}"
        if phase == "auf":
            self.full = d >= COLD or was == "zu"   # closed: it has its full opening already
            # out of an even run: perhaps P was too small – once it is warm again, the app knows (_warm_again)
            even = was == "gleich" and d > 0 and now - self._sp_since >= SETTLE and not (lately and came in (None, "zu"))
            self._opened, self._lowest, self._warmer = (now, even), temp, None
            return f"Heizt auf, {self.wide()} offen" + (f" – {_deg(d)} zu kalt" if d > 0 else "")
        self.level, self.full = EVEN, False
        self._shift(d)
        return self._warm_again(now, *opened) if was == "auf" and opened else f"Wieder gleichmäßig, etwa {self.p()} % offen"

    def _shift(self, d: int) -> None:
        """The level for so much too cold (0.1 °C, less than 0: too warm)."""
        for i, (up, back) in enumerate(LEVELS):
            if d >= up:
                self.level = max(self.level, i + 1)
            elif d <= back:
                self.level = min(self.level, i)

    def _heats_up(self, now: float, d: int, temp: int) -> None:
        """While it heats by itself: fully open once it is COLD, and how long it takes until it gets warmer."""
        self.full = self.full or d >= COLD
        if self._opened is None:
            return
        self._lowest = min(self._lowest, temp)
        if self._warmer is None and temp >= self._lowest + WARMER:
            self._warmer = now

    def _warm_again(self, now: float, since: float, even: bool) -> str:
        """It has heated up, in words. Out of an even run P was too small – if there was warm water from the beginning."""
        took, old = None if self._warmer is None else self._warmer - since, self.p()
        if took is not None and took > SOON:
            return (f"Wieder gleichmäßig, etwa {old} % offen. Erst nach {_lasted(took)} wurde es wärmer – "
                    "so lange kam wohl kein warmes Wasser")
        if took is not None and even and self._sp_since < since and old < MOST:
            self._learn(now, 1, "", again=HEATED)
            return f"Wieder gleichmäßig, etwa {self.p()} % offen statt {old} %"
        return f"Wieder gleichmäßig, etwa {old} % offen"

    def _learn(self, now: float, way: int, why: str, again: int = 0, least: int = LOWEST) -> str:
        """P for this setpoint from now on: bigger (way 1) or smaller (-1), by STEPS – and that in words. again: it begins with
        this step, least: no smaller than that."""
        old, run = self.p(), self._run
        if run and run[:2] == (self.setpoint, way) and now - run[3] < SAME:
            again = max(again, run[2] + 1)
        self._run = self.setpoint, way, again, now
        step = STEPS[min(again, len(STEPS) - 1)]
        if way < 0:   # the smaller the opening, the more every per cent counts
            step = min(step, max(1, old // 3))
        p = max(least, min(MOST, old + way * step))
        self.learned[self.setpoint] = p
        if p > old:
            self._little[self.setpoint] = old, now
        while len(self.learned) > KEEP:   # the setpoint farthest from this one goes
            del self.learned[max(self.learned, key=lambda s: (abs(s - self.setpoint), s))]
        self.changed = True
        self._restart(now, SETTLE)
        return f"Etwa {p} % offen statt {old} % – {why}"

    def _least(self, now: float) -> int:
        """The smallest P to be tried now: more than what was too little for this setpoint within the last day."""
        little, when = self._little.get(self.setpoint, (0, 0.0))
        return little + 1 if now - when < TRIED else LOWEST

    def _restart(self, now: float, settle: float) -> None:
        self._from = now + settle
        self._secs = self._dev = 0.0
        self._first = None
