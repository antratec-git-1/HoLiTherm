"""„Gleichmäßig“ (ab 0.5.7): die App hält das Ventil eines SONOFF-Thermostats fast gleich weit offen – wie ein normaler
Thermostatkopf – und weiß dadurch, wie weit es offen ist. Das Thermostat selbst meldet das nicht (heizapp.trv).

Das Thermostat regelt weiter selbst wie bei „Stufen“: beim Heizen offen, in den Pausen weniger. Die App stellt beide
Werte aber dicht zusammen: P Prozent beim Heizen, P − 5 % in den Pausen. Sein Auf und Zu bewegt das Ventil dann nur um
5 %, der Heizkörper bleibt gleichmäßig warm. Nach jeder ruhigen Stunde (siehe unten) schaut die App, wie warm es im
Schnitt war:

  im Schnitt 0,3 °C und mehr unter dem Sollwert, und es hat meist geheizt –
  oder es hat die ganze Stunde geheizt und blieb trotzdem darunter          →  P 5 % höher
  im Schnitt 0,1 °C und mehr darüber, und es hat meist Pause gemacht         →  P 5 % niedriger

Liegt es bei gleichem Sollwert (seit einer halben Stunde) trotz gleichmäßiger Öffnung 1 °C daneben, war P zu klein
oder zu groß: P geht sofort um 5 % herauf oder herunter – und nach jeder weiteren halben Stunde noch einmal, solange es
so weit daneben bleibt. In der ersten halben Stunde nach dem Aufheizen sagt „zu warm“ nichts über P (es schießt übers
Ziel hinaus), nach dem Zumachen (siehe unten) „zu kalt“ nichts (es kühlt nach). Wird es dagegen gleich wieder so
warm, wie es vor dem Zumachen war, war P zu groß – dann sofort, sonst ginge es nur zwischen gleichmäßig und zu hin und
her (genauso „zu kalt“ gleich nach dem Aufheizen).

Welches P passt, merkt sich die App je Sollwert (die 17 °C der Nacht brauchen weniger als die 22 °C am Tag) in
data.json; ein Sollwert ohne eigenes P beginnt mit dem des nächstgelegenen.

Ganz auf oder ganz zu geht das Ventil nur bei großem Abstand:

  2 °C und mehr zu kalt (morgens, wenn der Plan hochschaltet)   →  „heizt auf“: beim Heizen ganz auf, bis es fast warm
                                                         ist (0,2 °C unter dem Sollwert) – das Thermostat geht beim
                                                         Sollwert von selbst auf P − 5 % zurück
  2 °C und mehr zu warm (abends, wenn der Plan herunterschaltet), aus oder Fenster offen   →  „zu“: in den Pausen ganz
                                                         zu, bis es höchstens 0,3 °C zu warm ist

Bis 0.5.9 galt beides schon ab 1 °C, und P ging dabei nur manchmal um 5 % herunter. Am echten Thermostat war am
19.12.2026 selbst 15–20 % zu viel: Es wurde 1 °C zu warm, die App machte in den Pausen zu, bei 0,3 °C wieder auf – das
Ventil ging etwa alle 30 bis 45 Minuten zu und wieder auf.

Eine ruhige Stunde: der Sollwert blieb, kein Fenster offen, kein Boost, nicht aus, das Thermostat hat geantwortet – und
die letzte Änderung (von P, vom Sollwert, vom Zustand) ist eine halbe Stunde her: so lange braucht der Raum, bis man sie
sieht. Beim ersten Blick nach einem Neustart der App (etwa nach einem Update) zählt es, als liefe es schon eine halbe
Stunde so – ein Neustart kostet keinen Schritt. Ab 0.5.14 merkt sich die App in data.json auch, ob es gerade aufheizt
oder zu ist (und warum): Nach einem Neustart geht das Ventil nicht früher auf oder zu als ohne. Am 20.12.2026 öffnete
es nach dem Update wieder, obwohl es noch 0,7 °C zu warm war. Fällt der Pi aus, behält das Thermostat die zuletzt
gestellten Werte und regelt nur noch zwischen ihnen.

Welche Werte passen, zeigt erst der echte Heizkörper; geprüft ist das nur mit einem gerechneten Raum (tests/test_valve.py).
"""
from __future__ import annotations

STEP = 5            # per cent P moves by (after a quiet hour, or at once when it is OFF_BY off)
GAP = 5             # per cent less in the pauses than while heating
LOWEST, FULL = 5, 100
START = 25          # per cent without anything better (the real thermostat needed about a quarter, 17./18.12.2026)
SPIELRAUM = 0.2     # °C below the setpoint at which the thermostat heats again – the smallest it takes
COLD = 20           # 0.1 °C below the setpoint from which it „heats up“ (fully open) … (until 0.5.9: 1 °C)
WARM = 2            # … until it is this close again
HOT = 20            # 0.1 °C above the setpoint from which it closes in the pauses … (until 0.5.9: 1 °C)
COOLED = 3          # … until it is at most this much too warm again
OFF_BY = 10         # 0.1 °C off while it runs evenly: P a STEP up or down at once …
AGAIN = 1800        # … and again after so many seconds while it stays that far off
TOO_COOL = 3        # 0.1 °C: a quiet hour this much below the setpoint on average, mostly heating: P up
TOO_WARM = 1        # … this much above on average, mostly pausing: P down
BELOW = 1           # 0.1 °C: heated the whole hour (WHOLE of it) and still this much below on average: P up
WHOLE = 0.9
HOUR = 3600         # seconds of a quiet hour
SETTLE = 1800       # seconds after a change before a quiet hour starts
GAP_MAX = 300       # seconds between two looks after which the hour starts anew (the app stopped, no answer)
KEEP = 12           # setpoints whose P the app keeps at most
PHASES = ("gleich", "auf", "zu")
WHY = {"warm": "zu warm", "aus": "ausgeschaltet", "fenster": "Fenster offen"}   # why „zu“


def _tenths(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _deg(tenths: float) -> str:
    """5 -> „0,5 °C“, 10 -> „1 °C“."""
    return f"{round(tenths) / 10:g} °C".replace(".", ",")


def _whole(value) -> int | None:
    return round(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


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
            out[setpoint] = p
    return out


def snap(percent: float) -> int:
    """To the next step of 5 %, within LOWEST … FULL."""
    return max(LOWEST, min(FULL, int(round(percent / STEP)) * STEP))


def start_from(duty: float | None, heat, idle) -> int:
    """P to start with: as far as the valve was open on average while the thermostat regulated with heat and idle
    (per cent) and heated duty (0 … 1) of the time – START if that is not known."""
    heat, idle = _whole(heat), _whole(idle)
    if duty is None or heat is None or idle is None:
        return START
    return snap(duty * heat + (1 - duty) * idle)


class Steady:
    """One thermostat in „Gleichmäßig“: look() at every poll with what it shows, want() says the positions it should
    have. learned: setpoint (0.1 °C) -> P; start: P for a setpoint while none has one yet; state: what kept() said
    before a restart of the app."""

    def __init__(self, learned=None, start: int = START, state=None):
        self.learned: dict[int, int] = learned_from(learned)
        self.start = snap(start) if _whole(start) is not None else START
        self.phase = "gleich"
        self.why: str | None = None      # with „zu“: warm, aus or fenster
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
        self._moved: float | None = None  # when P last moved because it was OFF_BY off
        self._from = 0.0                 # the quiet hour counts from here
        self._secs = self._heat = self._dev = 0.0
        # for the one who writes the positions (heizapp.service): a write under way, when to try again, whether the
        # last one failed, and why they change (for the log)
        self.busy, self.retry, self.failed, self.said = False, 0.0, False, None

    # ------------------------------------------------------------------ what it should have
    def p(self, setpoint: int | None = None) -> int:
        """P for a setpoint (0.1 °C; None: the one it has now)."""
        setpoint = self.setpoint if setpoint is None else setpoint
        if setpoint in self.learned:
            return self.learned[setpoint]
        if self.learned and setpoint is not None:
            return self.learned[min(self.learned, key=lambda s: (abs(s - setpoint), s))]
        return self.start

    def want(self) -> tuple[int, int]:
        """(per cent while heating, per cent in the pauses)."""
        p = self.p()
        if self.phase == "auf":
            return FULL, max(0, p - GAP)
        if self.phase == "zu":
            return p, 0
        return p, max(0, p - GAP)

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
        """What the thermostat shows now (temperatures in 0.1 °C). Returns why the positions change, in words for the
        log – None if nothing changed."""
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
                said = f"Sollwert jetzt {_deg(setpoint)}"
        d = setpoint - temp   # > 0: too cold
        phase, why = self._next(d, window, off)
        if (phase, why) != (self.phase, self.why):
            self._came, self.phase, self.why, self._since = self.phase, phase, why, now
            self._restart(now, SETTLE)
            return (f"{_deg(d)} zu kalt, heizt auf" if phase == "auf"
                    else f"{_deg(-d)} zu warm" if why == "warm"
                    else WHY.get(why, "") if phase == "zu" else "wieder gleichmäßig")
        if self._since is None:
            self._since = now - SETTLE   # the first look: as above
        if self.phase != "gleich" or boost or window or off:
            if boost:
                self._restart(now, SETTLE)
            return said
        # 1 °C off: P was too small or too big – a step at once, another every half hour while it stays so. Not in the
        # first half hour of a new setpoint (the room follows), and not the other way after heating up (it overshoots)
        # or closing (it cools on); drifting off again the way it came, though, is P's doing at once
        if abs(d) >= OFF_BY and now - self._sp_since >= SETTLE \
                and (now - self._since >= SETTLE or (self._came == "zu") == (d < 0)) \
                and (self._moved is None or now - self._moved >= AGAIN):
            self._moved, old = now, self.p()
            new = min(FULL, old + STEP) if d > 0 else max(LOWEST, old - STEP)
            if new != old:
                self._learn(new)
                self._restart(now, SETTLE)
                return f"{_deg(abs(d))} zu {'kalt' if d > 0 else 'warm'} – {new} % statt {old} %"
        if now < self._from:
            return said
        self._secs += step
        self._heat += step if heating else 0.0
        self._dev += d * step
        if self._secs < HOUR:
            return said
        mean, duty, old = self._dev / self._secs, self._heat / self._secs, self.p()
        new = old
        if (mean >= TOO_COOL and duty >= 0.5) or (mean >= BELOW and duty >= WHOLE):
            new = min(FULL, old + STEP)
        elif mean <= -TOO_WARM and duty <= 0.5:
            new = max(LOWEST, old - STEP)
        if new == old:
            self._restart(now, 0)
            return said
        self._learn(new)
        self._restart(now, SETTLE)
        return f"im Schnitt {_deg(abs(mean))} zu {'kühl' if mean > 0 else 'warm'} (vorher {old} %)"

    def _next(self, d: int, window: bool, off: bool) -> tuple[str, str | None]:
        if off:
            return "zu", "aus"
        if window:
            return "zu", "fenster"
        if self.phase == "auf" and d > WARM:
            return "auf", None
        if self.phase == "zu" and self.why == "warm" and -d > COOLED:
            return "zu", "warm"
        if d >= COLD:
            return "auf", None
        if -d >= HOT:
            return "zu", "warm"
        return "gleich", None

    def _learn(self, p: int) -> None:
        self.learned[self.setpoint] = p
        while len(self.learned) > KEEP:   # the setpoint farthest from this one goes
            del self.learned[max(self.learned, key=lambda s: (abs(s - self.setpoint), s))]
        self.changed = True

    def _restart(self, now: float, settle: float) -> None:
        self._from = now + settle
        self._secs = self._heat = self._dev = 0.0
