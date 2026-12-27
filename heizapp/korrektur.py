"""Was die App an der Temperatur-Korrektur eines Thermostats von selbst nachstellt (ab 0.5.36).

Ein Thermostat misst am Heizkörper. Solange der warm ist, ist es dort wärmer als in der Raummitte – umso mehr, je mehr er
heizt. Am 27.12.2026 zeigten zwei SONOFF über den Tag 0,9 und 1,1 °C mehr als der Raumfühler, nach dem Aufheizen am Morgen
1,6 °C: Die Thermostate waren zufrieden, und der Raum blieb zu kühl. Die Korrektur (heizapp.trv und heizapp.w600: temp_corr)
gleicht das aus. Eine feste passt an einem Tag wie diesem, bei Kälte aber nicht mehr: Im gerechneten Raum fehlten mit −1,0 °C
bei 8 °C kälterem Wetter noch 0,6 °C, laufend nachgestellt 0,35 °C.

„Laufend nachstellen“ (Follow) – für ein SONOFF und den Aqara W600, nach einem Raumfühler, den man beim Kalibrieren aussucht:
Jede Minute vergleicht die App, was beide messen. Es zählen nur ruhige Minuten: der Sollwert blieb seit einer Stunde, kein
Fenster offen, kein Boost, nicht aus, und das Thermostat ist höchstens 1 °C vom Sollwert weg. Die Absenkung in der Nacht
(mehr als 2 °C unter dem höchsten Sollwert der letzten 24 Stunden) zählt nicht mit: Da heizt es kaum, und morgens fehlte dann,
was am Tag gepasst hat. Weicht die Korrektur, die im Mittel der letzten drei Stunden gepasst hätte, um 0,3 °C und mehr von der
jetzigen ab, stellt die App sie nach: höchstens 0,4 °C auf einmal, höchstens einmal in der Stunde, nie weiter als 4 °C. Meldet
sich der Raumfühler nicht oder liegt er in einem anderen Raum, bleibt die Korrektur, wie sie ist.

„Gleichmäßig“ beim Aqara W600 (Even): Sein Ventil lässt sich nicht stellen, nur fragen, wie weit es offen ist. Er hält es
schon selbst fast gleich weit offen: in den Aufzeichnungen vom 24. bis 27.12.2026 um 24 % und je 0,1 °C zu kühl nur etwa
0,2 % mehr. Was fehlt, holt er deshalb nicht auf – am 26.12. blieb es zehn Stunden lang 0,5 °C zu kühl. Hier hilft die App
nach: Sie legt eine Kleinigkeit auf seine Korrektur, dann glaubt er, es sei etwas kühler oder wärmer, und öffnet etwas
mehr oder weniger. Nach jeder ruhigen Stunde schaut sie, wie warm es im Schnitt war:

  im Schnitt 0,3 °C und mehr unter dem Sollwert, und das Ventil war offen, aber nicht schon weit   →  0,2 °C kühler
  im Schnitt 0,3 °C und mehr darüber                                                                →  0,2 °C wärmer

Nie mehr als 1 °C. Wie viel passt, merkt sie sich je Sollwert (heizapp.w600.Memo: gleich). Solange er aufheizt (nach einem
höheren Sollwert, bis er das Ventil einmal zumacht, höchstens drei Stunden) oder es 0,5 °C und mehr zu warm ist, nimmt sie weg,
was ihn mehr heizen ließe: Sonst schösse er weiter übers Ziel. Wird es erst damit so warm, war es zu viel, und sie merkt sich
0,2 °C weniger – sonst nähme sie es an milden Tagen nach kalten immer wieder weg und legte es wieder darauf, gerechnet bis zu
48-mal am Tag. Jetzt sind es gerechnet zwei bis fünf Änderungen am Tag.

Kleine Schritte sind Absicht: Nutzer berichten, dass er bei einem plötzlichen Sprung seiner Temperatur ganz aufmacht
(Zigbee2MQTT #33267) – kühler wird es für ihn deshalb um höchstens 0,4 °C auf einmal. Nach jeder Änderung sieht die App eine
halbe Stunde lang nicht hin: Er meldet seine neue Temperatur vielleicht erst später, und bis dahin hielte sie die alte für
wärmer oder kälter, als es ist. Was die App anzeigt und aufzeichnet, ist die Temperatur ohne diese Kleinigkeit.

Die Regeln sind mit gerechneten Räumen geprüft (tests/test_korrektur.py), am echten W600 noch nicht.
"""
from __future__ import annotations

from collections import deque

# „Laufend nachstellen“
WINDOW = 3 * 3600    # seconds over which the app looks how far the thermostat is off …
ENOUGH = 100         # … with at least so many calm looks, one a minute
CALM = 10            # 0.1 °C: a look counts while the thermostat is at most this far from its setpoint …
LOWERED = 20         # … and that at most this far below the highest one of the last DAY seconds (at night it hardly heats)
DAY = 24 * 3600
OFF = 3              # 0.1 °C the correction must be off before it is changed …
STEP = 4             # … by at most this much at once …
AGAIN = 3600         # … and so many seconds apart
SKIP = 600           # seconds after a change that do not count: its next word may still have the old correction
MOST = 40            # 0.1 °C: further the app does not go by itself – the sensor is rather in the wrong place
# „Gleichmäßig“ of the W600
NUDGE = 2            # 0.1 °C it is made to believe more or less, per step …
NUDGE_MOST = 10      # … and altogether
NUDGE_JUMP = 4       # … and cooler by at most this much at once: at a sudden drop it may open its valve wide
NUDGE_OFF = 3        # 0.1 °C off on average over a quiet hour before the app helps
REST = 1800          # seconds after a change of its correction in which the app neither looks nor changes it again: it may
                     # say its new temperature late, and until then the old one looks like another temperature
HEATING = 10         # 0.1 °C too cold with a new setpoint: it heats up, until it closes its valve …
HEATING_MAX = 3 * 3600   # … or for so many seconds
WARM = 5             # 0.1 °C too warm: nothing that makes it heat more, until it is WARM_OVER again
WARM_OVER = 2
WIDE = 60            # per cent: a valve open this far gets no more warmth out of the radiator
HOUR = 3600          # seconds of a quiet hour
SETTLE = 3600        # seconds after a new setpoint (or a window, off, a boost) before one begins
SHUT = 1800          # seconds after which a closed valve means that it does not heat up any more
GAP_MAX = 300        # seconds between two looks after which the hour starts anew (the app stopped, no answer)
KEEP = 12            # setpoints the app keeps a value for at most


def _tenths(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class Follow:
    """„Laufend nachstellen“ of one thermostat. look() once a minute says the correction it should get now – or None."""

    def __init__(self):
        self._needs: deque[tuple[float, float]] = deque()   # (time, the correction with which it had shown the room's value)
        self._skip = self._next = 0.0
        self._top: tuple[int, float] | None = None   # the highest setpoint of the last day, and when it last held
        # for the one who writes it (heizapp.service): a write under way, when to try again, how often it failed in a row
        self.busy, self.retry, self.failed = False, 0.0, 0

    def look(self, now: float, shown: int, corr: int, setpoint: int, room: float, calm: bool, step: int = 1) -> int | None:
        """shown, corr, setpoint: what the thermostat shows, its correction and its setpoint (0.1 °C), room: the room sensor's
        value (°C), calm: nothing has changed for an hour, step: in which steps it takes a correction (0.1 °C)."""
        if self._top is None or setpoint >= self._top[0] or not 0 <= now - self._top[1] <= DAY:
            self._top = setpoint, now
        while self._needs and not 0 <= now - self._needs[0][0] <= WINDOW:
            self._needs.popleft()
        if calm and now >= self._skip and abs(shown - setpoint) <= CALM and setpoint >= self._top[0] - LOWERED:
            self._needs.append((now, room * 10 - shown + corr))
        need = self.need()
        if need is None or now < self._next or abs(need - corr) < OFF:
            return None
        new = corr + max(-STEP, min(STEP, need - corr))
        new = round(max(-MOST, min(MOST, new)) / step) * step
        return new if new != corr else None

    def need(self) -> float | None:
        """The correction that would have fitted on average (0.1 °C) – None with too few calm looks."""
        return sum(x for _, x in self._needs) / len(self._needs) if len(self._needs) >= ENOUGH else None

    def written(self, now: float) -> None:
        """The thermostat has a new correction – the app's or one by hand."""
        self._skip, self._next = now + SKIP, now + AGAIN


def nudges_from(value) -> dict[int, int]:
    """What data.json keeps of „Gleichmäßig“ ({"200": -4, …}: setpoint -> 0.1 °C), checked – anything odd is left out."""
    out = {}
    for key, n in (value.items() if isinstance(value, dict) else ()):
        try:
            setpoint = int(key)
        except (TypeError, ValueError):
            continue
        n = _tenths(n)
        if n is not None and abs(n) <= NUDGE_MOST and 50 <= setpoint <= 300:
            out[setpoint] = n
    return out


class Even:
    """„Gleichmäßig“ of one W600. look() at every poll, nudge: what is to be added to its correction now (0.1 °C; negative:
    it believes it is cooler and heats more)."""

    def __init__(self, learned=None):
        self.learned = nudges_from(learned)
        self.nudge = 0
        self.phase: str | None = None    # „heizt“ (it still heats up), „warm“, „hält“ – None: window, off or boost
        self.changed = False             # learned changed: for data.json
        self._setpoint: int | None = None
        self._heats: float | None = None   # since when it heats up
        self._last: float | None = None
        self._rest = self._from = self._secs = self._dev = self._open = 0.0

    def look(self, now: float, temp, setpoint, opening: int | None, window: bool = False, off: bool = False,
             boost: bool = False) -> str | None:
        """temp: how warm it is without the nudge, setpoint (0.1 °C each), opening: per cent, None if it did not say it.
        Returns in words what was learned – None if nothing was."""
        temp, setpoint = _tenths(temp), _tenths(setpoint)
        if temp is None or setpoint is None or self._resting(now):
            return None
        first = self._last is None
        step = 0.0 if first or not 0 <= now - self._last <= GAP_MAX else now - self._last
        if not first and step == 0.0 and now != self._last:   # no look for a while: this hour does not count
            self._restart(now, 0)
        self._last = now
        if window or off or boost:   # it closes (or opens) by itself: nothing to learn, and what it has stays
            self.phase = self._setpoint = None
            return None
        d, was = setpoint - temp, self.phase   # d > 0: too cold
        if setpoint != self._setpoint:
            was = None
            self._setpoint, self._heats = setpoint, now if d >= HEATING else None
            self._restart(now, 0 if first else SETTLE)   # the app just started: as if it had been so for a while
        if self._heats is not None and (opening == 0 and now - self._heats >= SHUT or -d >= WARM
                                        or not 0 <= now - self._heats < HEATING_MAX):
            self._heats = None
        self.phase = "heizt" if self._heats is not None else \
            "warm" if -d >= WARM or (was == "warm" and -d > WARM_OVER) else "hält"
        known = self.learned.get(setpoint, 0)
        if self.phase == "warm" and was == "hält" and known < 0:   # what it has made it too warm: that was too much
            self._restart(now, 0)
            said = self._learn(min(0, known + NUDGE), f"{_deg(-d)} zu warm")
        else:
            said = self._hour(now, step, d, opening)
        known = self.learned.get(setpoint, 0)
        self.nudge = known if self.phase == "hält" else max(0, known)
        return said

    def towards(self, have: int, now: float) -> int:
        """The nudge it should get now, having this one: no other one while it rests, and cooler only in steps of NUDGE_JUMP."""
        return have if self._resting(now) else max(self.nudge, have - NUDGE_JUMP)

    def written(self, now: float) -> None:
        """Its correction has just changed – by the app or by hand: nothing it shows in the next half hour counts."""
        self._rest = now + REST

    def _resting(self, now: float) -> bool:
        return 0 < self._rest - now <= REST

    def _hour(self, now: float, step: float, d: int, opening: int | None) -> str | None:
        """A quiet hour: was it too cool or too warm on average?"""
        if self.phase == "heizt" or opening is None:
            self._restart(now, 0)
            return None
        if now < self._from:
            return None
        self._secs += step
        self._dev += d * step
        self._open += step if 0 < opening < WIDE else 0.0
        if self._secs < HOUR:
            return None
        mean, share, old = self._dev / self._secs, self._open / self._secs, self.learned.get(self._setpoint, 0)
        new = old
        if mean >= NUDGE_OFF and share >= 0.5:
            new = max(-NUDGE_MOST, old - NUDGE)
        elif mean <= -NUDGE_OFF and (share >= 0.5 or old < 0):   # closed all the time it cannot close further
            new = min(NUDGE_MOST, old + NUDGE)
        self._restart(now, 0)
        if new == old:
            return None
        return self._learn(new, f"eine Stunde lang im Schnitt {_deg(abs(mean))} zu {'kühl' if mean > 0 else 'warm'}")

    def _learn(self, new: int, why: str) -> str:
        self.learned[self._setpoint] = new
        while len(self.learned) > KEEP:   # the setpoint farthest from this one goes
            del self.learned[max(self.learned, key=lambda s: (abs(s - self._setpoint), s))]
        self.changed = True
        return why

    def _restart(self, now: float, settle: float) -> None:
        self._from = max(self._from if settle == 0 and self._from - now <= SETTLE else 0.0, now + settle)
        self._secs = self._dev = self._open = 0.0


def _deg(tenths: float) -> str:
    return f"{round(tenths) / 10:g} °C".replace(".", ",")
