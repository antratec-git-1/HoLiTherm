"""Sicher speichern: Nach einem Stromausfall ist jede Datei ganz – entweder wie vorher oder wie danach.

write() schreibt in eine neue Datei daneben und wartet, bis ihr Inhalt wirklich auf der Speicherkarte liegt (fsync). Erst dann
bekommt sie den richtigen Namen, und auch darauf wartet es. So rät es Raspberry Pi in „Making a more resilient file system“.
Ohne das Warten kann nach einem Stromausfall eine leere Datei dastehen: Linux legt den neuen Namen oft früher ab als den
Inhalt.

write(…, before=True) hebt außerdem die Fassung davor auf, als <Name>.vorher. load() nimmt sie, wenn die Datei selbst fehlt
oder beschädigt ist. Die beschädigte bleibt als <Name>.kaputt liegen, für die Suche nach der Ursache.

append() hängt Zeilen an (Verlauf, Strom, Durchgänge) und wartet ebenso. rows() und lines() lesen sie wieder. Was ein
Stromausfall mitten in einer Zeile übrig ließ, verdirbt keine andere. Geht das Anhängen schief (Speicherkarte voll), steht
nichts davon in der Datei: So zählt beim nächsten Versuch nichts doppelt.

Anfragen an die Dienste des Pi (wifi-request.json und so weiter) gehen nicht hierüber: Nach einem Stromausfall gelten sie
ohnehin nicht mehr.
"""
from __future__ import annotations

import contextlib
import csv
import io
import logging
import os
import re
import secrets
from typing import Callable, Iterable, Iterator, TypeVar

BEFORE = ".vorher"    # the version before: data.json.vorher
BROKEN = ".kaputt"    # a damaged file, put aside: data.json.kaputt
SPARE = re.compile(r"\..+\.[0-9a-f]{8}\.tmp")   # a new file that has not got its name yet
T = TypeVar("T")
log = logging.getLogger(__name__)


def write(path: str | os.PathLike, data: str | bytes, before: bool = False) -> None:
    """The whole file anew (0600), really on the disk when this returns. before: keep the version it replaces, for load().
    OSError: it did not work, and the file is as it was."""
    path = os.fspath(path)
    spare = _spare(path)
    try:
        fd = os.open(spare, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)
            fh.flush()
            os.fsync(fh.fileno())
        if before:
            _keep(path)
        os.replace(spare, path)
    except BaseException:
        _drop(spare)
        raise
    _settle(path)


def append(path: str | os.PathLike, text: str, head: str = "") -> None:
    """Lines at the end of a file, really on the disk when this returns. head: what a new file begins with. A line that a
    power cut tore off gets its line break first: so it spoils no other. OSError: nothing of it is in the file."""
    path = os.fspath(path)
    with open(path, "ab+", buffering=0) as fh:   # reads anywhere, writes only at the end – and at once
        size = fh.seek(0, os.SEEK_END)
        if size:
            fh.seek(size - 1)
        torn = size and fh.read(1) != b"\n"
        rest = memoryview((("\n" if torn else "" if size else head) + text).encode("utf-8"))
        try:
            while rest:   # a full disk takes a part of it before it says so
                rest = rest[fh.write(rest):]
            os.fsync(fh.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                fh.truncate(size)
            raise
    if not size:
        _settle(path)


def load(path: str | os.PathLike, parse: Callable[[str], T]) -> tuple[T | None, str | None]:
    """parse(content) of a file kept with write(…, before=True), and what had to be done for it: None – nothing, or there is
    no such file yet (then the content is None, too) –, "vorher" – the file is damaged (parse raises ValueError) or gone,
    this is the version before it –, "nichts" – that one is no better. A file the app may not read, or a folder of that name:
    nothing is damaged – PermissionError and IsADirectoryError go to the caller."""
    path = os.fspath(path)
    damaged = False
    for name in (path, path + BEFORE):
        try:
            with open(name, encoding="utf-8") as fh:
                value = parse(fh.read())
        except FileNotFoundError:
            continue
        except (PermissionError, IsADirectoryError):
            raise
        except (OSError, ValueError) as exc:   # not UTF-8 and not JSON are ValueErrors
            damaged = True
            log.error("%s ist beschädigt (%s) – sie liegt jetzt als %s%s daneben", name, exc, os.path.basename(name), BROKEN)
            try:
                os.replace(name, name + BROKEN)   # not into the version before, with the next write()
            except OSError as why:
                log.error("%s lässt sich nicht beiseitelegen (%s)", name, why)
            continue
        if name == path:
            return value, None
        log.warning("Statt %s gilt die Fassung davor", path)
        return value, "vorher"
    return None, "nichts" if damaged else None


def lines(path: str | os.PathLike) -> Iterator[str]:
    """The lines of a file one by one, as they stand there – without the ones with zeros in them, which a power cut can leave
    behind. OSError as from open()."""
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for line in fh:
            if "\0" not in line:
                yield line


def rows(path: str | os.PathLike) -> Iterator[list[str]]:
    """lines() of a CSV file, cell by cell. OSError as from open()."""
    reader = csv.reader(lines(path))
    while True:
        try:
            yield from reader
            return
        except csv.Error:   # not one of ours: a "line" without end – go on with the next one
            pass


def table(values: Iterable[Iterable]) -> str:
    """Rows of values as lines of a CSV file, for append()."""
    out = io.StringIO()
    csv.writer(out).writerows(values)
    return out.getvalue()


def tidy(folder: str | os.PathLike, name: str = "") -> None:
    """At the start of the app: away with new files (or with those of one name) that never got their name, because the power
    went first."""
    with contextlib.suppress(OSError):   # there is no such folder yet
        for spare in os.listdir(folder):
            if SPARE.fullmatch(spare) and spare.startswith(f".{name}"):
                _drop(os.path.join(folder, spare))


# ---------------------------------------------------------------------- inside
def _spare(path: str) -> str:
    folder, name = os.path.split(path)
    return os.path.join(folder, f".{name}.{secrets.token_hex(4)}.tmp")


def _drop(path: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path)


def _keep(path: str) -> None:
    """path is about to be replaced: from now on this version is the one before."""
    spare = _spare(path)
    try:
        os.link(path, spare)   # a second name for the same content: at no moment is there no such file
    except FileNotFoundError:   # the very first version
        return
    except OSError:   # no second names here (an exFAT stick, a network drive): a copy
        with open(path, "rb") as fh:
            content = fh.read()
        write(path + BEFORE, content)
        return
    try:
        os.replace(spare, path + BEFORE)
    finally:
        _drop(spare)   # still there if both already were the same file (the power went right here last time)


def _settle(path: str) -> None:
    """Until the new name is on the disk, too."""
    try:
        fd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:   # a network drive that cannot do it
        pass
    finally:
        os.close(fd)
