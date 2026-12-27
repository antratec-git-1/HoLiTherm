"""Wann die App sagt, dass es in einem Raum nicht warm wird (ab 0.5.37).

Am 27.12.2026 blieb ein Raum den ganzen Tag 1 °C zu kühl, und nichts wies darauf hin: Das Thermostat maß am Heizkörper genug
Wärme und hielt sein Ventil fast zu. Seitdem sieht die App jede Minute nach, bei jedem Thermostat (nur sie haben ein Ventil),
und merkt zweierlei:

„Es wird nicht wärmer“ (offen): Das Thermostat misst mindestens 1 °C zu wenig, sein Ventil ist seit drei Stunden offen, und
trotzdem ist es keine 0,3 °C wärmer als am Anfang. Dann kommt am Heizkörper wohl kein warmes Wasser an: Die Heizung im Haus ist
aus, im Heizkörper ist Luft, oder der Stift im Ventil klemmt. Ist es in der letzten Stunde um 0,3 °C wärmer geworden, wartet die
App noch: Vielleicht geht es gerade los.

„Kühler als eingestellt“ (kuehl): Das Thermostat ist zufrieden, laut Raumfühler fehlen aber im Schnitt der letzten drei Stunden
mindestens 0,7 °C, und das Thermostat zeigt mindestens 0,5 °C mehr als der Fühler. Dann hilft Kalibrieren (heizapp.korrektur).

Drei Stunden sind Absicht: In den Aufzeichnungen vom 18. bis 27.12.2026 kam das warme Wasser an Wochenenden und Feiertagen
später als der Heizplan. Bis zu 85 Minuten lang wurde es nicht wärmer, ohne dass etwas fehlte.

Fenster offen, aus, Urlaub und „volle Kraft“ zählen nicht. Danach geht es von vorn los, ebenso nach einem Neustart der App.
"""
from __future__ import annotations

from collections import deque

LONG = 3 * 3600      # seconds: for so long it must have been so
COLD = 10            # 0.1 °C the thermostat measures too little at least …
NEAR = 5             # … and this close to its setpoint it is warm enough
OPEN = 10            # per cent: a valve open this far lets warm water through
RISE = 3             # 0.1 °C: so much warmer means that it does get warmer – than at the beginning …
JUST = 3600          # … or than at any time in these last seconds: it may just have begun to
MISSING = 7          # 0.1 °C that the room sensor misses on average …
MORE = 5             # … while the thermostat shows this much more than the sensor
ENOUGH = 120         # looks with a value of the room sensor within LONG, one a minute
GAP_MAX = 900        # seconds without a word from the thermostat after which it starts anew


class Cold:
    """What is wrong in the room of one thermostat: look() once a minute, then wrong – None, „offen“ or „kuehl“."""

    def __init__(self):
        self.wrong: str | None = None
        self.since: float | None = None   # „offen“: since when it has not got warmer – until it is warm or the valve closed
        self.seen = False                 # someone tapped „OK“ on it – until then, too
        self.room: float | None = None    # „kuehl“: how warm it was in the room on average (°C)
        self._last: float | None = None
        self._cold: deque[tuple[float, int]] = deque()   # too cold with an open valve: (time, measured without correction)
        self._held: tuple[int, int] | None = None        # setpoint and correction for which _looks holds
        self._looks: deque[tuple[float, float, float]] = deque()   # (time, missing in the room, shown too much): 0.1 °C

    def look(self, now: float, temp: int | None, corr: int | None, setpoint: int | None, is_open: bool | None,
             room: float | None = None, off: bool = False) -> None:
        """temp, corr, setpoint: what the thermostat shows, its correction and its setpoint (0.1 °C; None: it says nothing just
        now), is_open: its valve lets warm water through (None: not known just now), room: the room sensor's value (°C), off:
        off, holiday, boost or a window open."""
        if off or self._last is not None and not 0 <= now - self._last <= GAP_MAX:
            self.wrong = self.since = self._last = None
            self.seen = False
            self._cold.clear()
            self._looks.clear()
        if off or temp is None or setpoint is None:
            return
        self._last, corr = now, corr or 0
        if self._in_vain(now, temp, corr, setpoint, is_open):
            self.wrong = "offen"
        else:
            self.wrong = "kuehl" if self._cooler(now, temp, corr, setpoint, room) else None

    def _in_vain(self, now: float, temp: int, corr: int, setpoint: int, is_open: bool | None) -> bool:
        cold = setpoint - temp
        if is_open is False or cold <= NEAR or not self._cold and (not is_open or cold < COLD):
            self._cold.clear()
            self.since, self.seen = None, False
            return False
        measured = temp - corr   # another correction makes it neither warmer nor colder
        self._cold.append((now, measured))
        while len(self._cold) > 1 and now - self._cold[1][0] >= LONG:
            self._cold.popleft()
        begun, first = self._cold[0]
        if now - begun < LONG or measured >= min([first] + [x for t, x in self._cold if now - t <= JUST]) + RISE:
            return False
        self.since = self.since or begun
        return True

    def _cooler(self, now: float, temp: int, corr: int, setpoint: int, room: float | None) -> bool:
        if self._held != (setpoint, corr):
            self._held = setpoint, corr
            self._looks.clear()
        if room is not None:
            self._looks.append((now, setpoint - room * 10, temp - room * 10))
        while self._looks and now - self._looks[0][0] > LONG:
            self._looks.popleft()
        if len(self._looks) < ENOUGH or now - self._looks[0][0] < LONG - GAP_MAX:
            return False
        missing, more = (sum(x[i] for x in self._looks) / len(self._looks) for i in (1, 2))
        self.room = (setpoint - missing) / 10
        if self.wrong == "kuehl":   # it stays a while longer, instead of coming and going
            return missing >= NEAR
        return missing >= MISSING and self._looks[-1][1] >= NEAR and more >= MORE and missing - more <= NEAR
