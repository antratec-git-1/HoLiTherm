#!/usr/bin/env python3
"""Eine Version von HoLiTherm für den Update-Knopf freigeben – auf dem Mac, im Ordner des Repositorys:

    python3 freigeben.py                                     # main freigeben: Tipp auf den Stick und PIN
    python3 freigeben.py --schluessel /Volumes/NOTFALL/holitherm_notfall   # mit dem Notfall-Schlüssel
    python3 freigeben.py --pruefen                           # nur prüfen, was gerade freigegeben ist

Schreibt freigabe/freigabe.txt: Version, Commit und den SHA-256 jeder Datei, so wie GitHub sie im Archiv
ausliefert. Dann unterschreibt es die Datei mit ssh-keygen, prüft die Unterschrift genau wie der Pi und
committet und pusht beides. Erst danach bieten die Pis das Update an – was nur gepusht ist, kommt nicht
auf die Pis. Geprüft wird mit den Schlüsseln, die die Pis schon kennen (freigabe/schluessel.txt der
zuletzt freigegebenen Version).

Für den Sicherheitsschlüssel braucht ssh-keygen FIDO. Das ssh-keygen von macOS kann das nicht, OpenSSH
von Homebrew schon (brew install openssh). Sonst nur Python und git.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

import install

HERE = Path(__file__).resolve().parent
DEFAULT_KEY = "~/.ssh/holitherm_freigabe"   # the stick's key handle (ssh-keygen -t ed25519-sk)
FIDO_KEYGEN = ("/opt/homebrew/opt/openssh/bin/ssh-keygen", "/usr/local/opt/openssh/bin/ssh-keygen")
YES = ("j", "ja", "y", "yes")
SIGN_OUTPUT = None   # where ssh-keygen's messages go while signing (the tests silence them)


class Stop(Exception):
    """Nothing was released – the reason, in plain words."""


def say(text: str = "") -> None:
    print(text, flush=True)


def git(repo: Path, *args: str, binary: bool = False):
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Stop(f"git {args[0]} ging nicht: {detail[-1] if detail else res.returncode}")
    return res.stdout if binary else res.stdout.decode("utf-8").strip()


def show(repo: Path, commit: str, path: str) -> bytes | None:
    """A file as it is in commit, None if it is not there."""
    res = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True)
    return res.stdout if res.returncode == 0 else None


def version_at(repo: Path, commit: str) -> str:
    text = (show(repo, commit, "heizapp/__init__.py") or b"").decode("utf-8")
    found = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not found or not install.version_key(found.group(1)):
        raise Stop("In heizapp/__init__.py steht keine gültige Versionsnummer.")
    return found.group(1)


def archive_files(repo: Path, commit: str) -> dict[str, str]:
    """Every file of commit with its SHA-256 – what GitHub's archive of that commit holds (git archive)."""
    data = git(repo, "archive", "--format=tar", commit, binary=True)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                with tar.extractfile(member) as handle:
                    files[member.name] = hashlib.sha256(handle.read()).hexdigest()
    return files


def release_text(version: str, commit: str, text: str, files: dict[str, str], when: str) -> str:
    lines = [install.RELEASE_HEADER, f"version {version}", f"commit {commit}", f"datum {when}",
             f"text {' '.join(text.split())[:160]}"]
    lines += [f"datei {digest} {path}" for path, digest in sorted(files.items())]
    return "\n".join(lines) + "\n"


def keygen_for(key: Path) -> str:
    """ssh-keygen that can sign with key: for a security key OpenSSH from Homebrew."""
    public = Path(f"{key}.pub")
    if public.is_file() and public.read_text(encoding="utf-8", errors="replace").startswith("sk-"):
        for candidate in FIDO_KEYGEN:
            if os.access(candidate, os.X_OK):
                return candidate
        raise Stop("Für den Sicherheitsschlüssel braucht es OpenSSH von Homebrew (brew install openssh) – "
                   "das ssh-keygen von macOS kann keine Sicherheitsschlüssel.")
    found = shutil.which("ssh-keygen")
    if not found:
        raise Stop("ssh-keygen fehlt.")
    return found


def usable_key(key: Path, tmp: Path) -> Path:
    """ssh-keygen refuses a private key that others could read – on a USB stick (FAT, exFAT) every file looks
    like that. Such a key signs from a private copy in tmp; it stays protected by its passphrase."""
    if not key.stat().st_mode & 0o077:
        return key
    copy = tmp / key.name
    for source, target in ((key, copy), (Path(f"{key}.pub"), Path(f"{copy}.pub"))):
        if source.is_file():
            with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                out.write(source.read_bytes())
    return copy


def check(text: bytes, sig: bytes, keys: bytes, keygen: str | None = None) -> str:
    """The same check as on the Pi (install.check_release_signature) against these keys; their fingerprint."""
    searched = install.SSH_KEYGEN_PATH
    if keygen:   # the ssh-keygen that signed, so that a security key is understood here as well
        install.SSH_KEYGEN_PATH = f"{Path(keygen).parent}:{searched}"
    try:
        with tempfile.TemporaryDirectory(prefix="holitherm-freigabe-") as tmp:
            path = Path(tmp, "schluessel.txt")
            path.write_bytes(keys)
            return install.check_release_signature(text, sig, path)
    except install.ReleaseError as exc:
        raise Stop(f"{exc}{f' (ssh-keygen: {exc.detail})' if exc.detail else ''}") from None
    finally:
        install.SSH_KEYGEN_PATH = searched


def put_back(repo: Path) -> None:
    """The release files as they are committed – after a signature that did not work out."""
    for path in (install.RELEASE_FILE, install.RELEASE_SIG):
        if show(repo, "HEAD", path) is None:
            (repo / path).unlink(missing_ok=True)
        else:
            git(repo, "checkout", "--", path)


def trusted_keys(repo: Path, commit: str) -> tuple[dict | None, bytes]:
    """The release before commit (as commit holds it) and the keys the Pis check a release of commit with:
    those of that earlier released version – for the very first release commit's own."""
    before = show(repo, commit, install.RELEASE_FILE)
    previous = install.parse_release(before.decode("utf-8")) if before else None
    keys = show(repo, previous["commit"] if previous else commit, install.RELEASE_KEYS)
    if not keys:
        raise Stop(f"{install.RELEASE_KEYS} fehlt in Version {previous['version'] if previous else commit[:7]} – "
                   "ohne kennen die Pis keinen Schlüssel.")
    return previous, keys


def release(repo: Path, key: Path, yes: bool) -> None:
    key = key.expanduser()
    if not key.is_file():
        raise Stop(f"Den Schlüssel {key} gibt es nicht (Anleitung im README unter „Freigeben“).")
    if git(repo, "status", "--porcelain", "--untracked-files=no"):
        raise Stop("Im Ordner gibt es Änderungen, die nicht committet sind – erst committen und pushen.")
    if git(repo, "rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise Stop("Freigeben geht nur auf main.")
    say("• Frage GitHub nach dem Stand von main …")
    git(repo, "fetch", "--quiet", "origin", "main")
    commit = git(repo, "rev-parse", "HEAD")
    if commit != git(repo, "rev-parse", "origin/main"):
        raise Stop("main ist auf dem Mac anders als auf GitHub – erst pushen (oder holen).")
    version = version_at(repo, commit)
    previous, trusted = trusted_keys(repo, commit)
    if previous and install.version_key(version) <= install.version_key(previous["version"]):
        raise Stop(f"Version {version} ist nicht neuer als die schon freigegebene {previous['version']} – "
                   "erst eine neue Version bauen.")
    files = archive_files(repo, commit)
    subject = git(repo, "log", "-1", "--format=%s", commit, "--", "heizapp/__init__.py") \
        or git(repo, "log", "-1", "--format=%s", commit)
    text = release_text(version, commit, subject, files, datetime.now().astimezone().isoformat(timespec="seconds"))
    keygen = keygen_for(key)

    say(f"  Version {version} ({commit[:7]}): „{subject[:80]}“, {len(files)} Dateien")
    say(f"  bisher freigegeben: {previous['version'] if previous else 'nichts'}")
    if not yes:
        answer = input("Diese Version freigeben? Danach bieten alle Pis das Update an. [j/N] ")
        if answer.strip().lower() not in YES:
            raise Stop("Nichts freigegeben.")

    target, sig_path = repo / install.RELEASE_FILE, repo / install.RELEASE_SIG
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    sig_path.unlink(missing_ok=True)   # ssh-keygen would ask before overwriting
    say("• Unterschreiben – beim Sicherheitsschlüssel: PIN eingeben und auf den Stick tippen, wenn er blinkt")
    try:
        with tempfile.TemporaryDirectory(prefix="holitherm-schluessel-") as tmp:
            signed = subprocess.run([keygen, "-Y", "sign", "-f", str(usable_key(key, Path(tmp))), "-n",
                                     install.RELEASE_NAMESPACE, str(target)], stdout=SIGN_OUTPUT, stderr=SIGN_OUTPUT)
        if signed.returncode or not sig_path.is_file():
            raise Stop("Das Unterschreiben hat nicht geklappt – nichts freigegeben.")
        fingerprint = check(text.encode("utf-8"), sig_path.read_bytes(), trusted, keygen)
        own = show(repo, commit, install.RELEASE_KEYS) or b""
        if own != trusted:   # the Pis check the next release with these – they must know a key you have
            try:
                check(text.encode("utf-8"), sig_path.read_bytes(), own, keygen)
            except Stop:
                raise Stop(f"Der Schlüssel, mit dem du freigibst, fehlt in {install.RELEASE_KEYS} von Version "
                           f"{version} – danach könnten die Pis keine Freigabe mehr prüfen. Nichts freigegeben.") from None
        install.parse_release(text)
    except (Stop, install.InstallError):
        put_back(repo)
        raise
    say(f"• Unterschrift geprüft wie auf dem Pi: {fingerprint}")
    git(repo, "add", install.RELEASE_FILE, install.RELEASE_SIG)
    git(repo, "commit", "--quiet", "-m", f"Freigabe {version}",
        "-m", f"Gibt Version {version} ({commit[:7]}) für den Update-Knopf frei, unterschrieben mit {fingerprint}.")
    say("• Pushe die Freigabe …")
    try:
        git(repo, "push", "--quiet", "origin", "main")
    except Stop as exc:
        raise Stop(f"Die Freigabe ist committet, aber nicht gepusht ({exc}) – bitte „git push“ von Hand.") from None
    say(f"✓ Version {version} ist freigegeben. Die Pis bieten sie bei „Nach Updates suchen“ an.")


def verify(repo: Path) -> None:
    """What GitHub main releases at the moment: signature, version and every file – the signature checked
    with the keys of the version released before (those the Pis have that are up to date)."""
    say("• Frage GitHub nach dem Stand von main …")
    git(repo, "fetch", "--quiet", "origin", "main")
    data, sig = show(repo, "origin/main", install.RELEASE_FILE), show(repo, "origin/main", install.RELEASE_SIG)
    if data is None or sig is None:
        raise Stop("Auf GitHub ist noch keine Version freigegeben.")
    found = install.parse_release(data.decode("utf-8"))
    if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{found['commit']}^{{commit}}"],
                      capture_output=True).returncode:
        raise Stop(f"Den freigegebenen Commit {found['commit'][:7]} gibt es hier nicht.")
    _, keys = trusted_keys(repo, found["commit"])
    keygen = next((k for k in FIDO_KEYGEN if os.access(k, os.X_OK)), None)
    fingerprint = check(data, sig, keys, keygen)
    own = show(repo, found["commit"], install.RELEASE_KEYS) or b""
    if own != keys:
        try:
            check(data, sig, own, keygen)
        except Stop:
            raise Stop(f"Version {found['version']} kennt den Schlüssel ihrer eigenen Freigabe nicht – "
                       "die Pis installieren sie nicht.") from None
    if archive_files(repo, found["commit"]) != found["files"]:
        raise Stop("Die Dateien der Freigabe passen nicht zum Commit.")
    if version_at(repo, found["commit"]) != found["version"]:
        raise Stop("Die Versionsnummer der Freigabe passt nicht zum Commit.")
    say(f"✓ Freigegeben ist Version {found['version']} ({found['commit'][:7]}) vom {found['date']}, "
        f"{len(found['files'])} Dateien, unterschrieben mit {fingerprint}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freigeben.py", description="Eine Version für den Update-Knopf freigeben.")
    parser.add_argument("--schluessel", default=DEFAULT_KEY, help=f"Schlüssel zum Unterschreiben (Standard {DEFAULT_KEY})")
    parser.add_argument("--pruefen", action="store_true", help="nur prüfen, was gerade freigegeben ist")
    parser.add_argument("--ja", action="store_true", help="ohne Rückfrage freigeben")
    parser.add_argument("--repo", default=str(HERE), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    repo = Path(args.repo)
    try:
        if args.pruefen:
            verify(repo)
        else:
            release(repo, Path(args.schluessel), args.ja)
        return 0
    except (Stop, install.InstallError) as exc:
        say(f"✗ {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
