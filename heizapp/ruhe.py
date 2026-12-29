"""Ruhe-Vergleich (ab 0.5.42): wie ruhig jedes Thermostat läuft, Tag für Tag – aus den Fünf-Minuten-Werten des Verlaufs
(heizapp.history).

Ein guter Thermostatkopf lässt das warme Wasser den ganzen Tag gleichmäßig fließen; ganz zu ist er nur nachts, oder wenn die
Sonne den Raum heizt. Drei Zahlen sagen, wie nah ein Thermostat daran ist:

  Auf oder zu   so oft ging das Ventil zu oder wieder auf (0 ist am besten)
  Motorweg      so weit ist der Motor dabei gefahren, in Prozent: 100 % ist einmal von ganz zu bis ganz auf
  Abweichung    so weit lag die Temperatur am Thermostat im Schnitt neben der eingestellten

Gezählt wird nur von 6 bis 22 Uhr und erst, wenn es seit zwei Stunden warm ist: Das Aufheizen am Morgen und das Absenken am
Abend sollen das Ventil ja bewegen, und nachts liefert die Heizung im Haus oft gar kein warmes Wasser. Nach einer anderen
eingestellten Temperatur und nach einem offenen Fenster beginnt das Warten neu. Wird es nicht warm, zählt es nach vier Stunden
trotzdem – sonst fehlte gerade das Thermostat, das es nicht schafft. Ist es 1 °C zu warm und mehr, weil jemand oder der Plan
die Temperatur heruntergestellt hat, zählt nichts, bis es abgekühlt ist. Ein ausgeschaltetes Thermostat zählt auch nicht. Dass
es aus ist, steht nicht im Verlauf – aber sein Ventil bleibt zu, obwohl es 1 °C zu kalt ist.

„Zu“ heißt: Es kommt kaum noch warmes Wasser durch. Das ist bei jedem anders – beim SONOFF unter 3 % (heizapp.valve.FLOWS), beim
Aqara W600 unter 20 % (heizapp.korrektur.W600_OPENS). War der W600 offen, gilt er erst unter 15 % als zu: So zählt ein Hin und
Her um diese Grenze nicht. Wie weit er offen ist, sagt er alle 5 Minuten; ein SONOFF sagt es nicht, da gelten die Werte, die es
bekommen hat. Was in den fünf Minuten auf und wieder zu ging, fehlt hier wie im Verlauf. Mit „Sanft“ findet das SONOFF seine
Öffnung selbst: Dann gibt es nur die Abweichung.
"""
from __future__ import annotations

from . import korrektur, valve
from .history import SLOT

DAYS = 7                 # days side by side
FROM, UNTIL = 6, 22      # o'clock: what counts of a day
REACHED, COOLED = 3, 10  # 0.1 °C: at most this much too cold and less than this much too warm: it is as warm as set …
SETTLE = 2 * 3600        # … and so many seconds after that it counts
AT_LAST = 4 * 3600       # seconds after which it counts though it did not get warm
OFF = 10                 # 0.1 °C too cold with a closed valve …
OFF_FOR = 3              # … so many entries in a row: switched off – a SONOFF would have opened by itself
ENOUGH = 3600            # seconds that have to count for a day to say anything
SHUT = {False: (valve.FLOWS, valve.FLOWS),   # W600? -> below how many per cent an open valve is closed, from how many on a
        True: (korrektur.W600_OPENS - 5, korrektur.W600_OPENS)}   # closed one is open


def day(rows: dict[int, dict], begin: float, end: float, w600: bool = False) -> dict | None:
    """One thermostat from begin to end (FROM and UNTIL of a day): rows = t -> entry, as heizapp.history has them.
    {hours: that count, changes: closed or opened, way: per cent the motor went – both None if the opening is not known –,
    off_by: °C beside the setpoint on average}. None if not ENOUGH counts."""
    closes, opens = SHUT[bool(w600)]
    soll = warm_since = before = None    # before: how far open it was at the last entry that counts
    begun, counts, idle = begin, False, 0   # since when it is as set now; idle: entries in a row it looks switched off
    is_open = False
    n = known = changes = way = beside = 0
    for t in sorted(t for t in rows if begin <= t < end):
        r = rows[t]
        if not r["da"] or r["ist"] is None or r["soll"] is None:   # it did not answer
            continue
        d, percent = r["soll"] - r["ist"], r["ventil"]   # d > 0: too cold
        idle = idle + 1 if percent == 0 and d >= OFF else 0
        if r["soll"] != soll or r["fenster"] or idle >= OFF_FOR:
            soll, begun, warm_since, counts = r["soll"], t, None, False
        if warm_since is None and -COOLED < d <= REACHED:
            warm_since = t
        counts = counts or (warm_since is not None and t - warm_since >= SETTLE) or (d > 0 and t - begun >= AT_LAST)
        n += counts
        beside += abs(d) * counts
        if percent is None:
            continue
        was_open, is_open = is_open, percent >= (closes if is_open else opens)
        if counts and before is not None:
            way += abs(percent - before)
            changes += is_open != was_open
        known += counts
        before = percent if counts else None
    if n * SLOT < ENOUGH:
        return None
    sure = known * 2 > n
    return {"hours": round(n * SLOT / 3600, 1), "changes": changes if sure else None, "way": way if sure else None,
            "off_by": round(beside / n / 10, 1)}
