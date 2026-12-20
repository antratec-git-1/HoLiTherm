"""Releases for the tests: throwaway keys made with ssh-keygen and releases signed with them.

Only plain Ed25519 keys – a security key cannot be simulated; its signature is checked by the same
ssh-keygen call, its flags by install.signature_details (see the tests there).
"""
from __future__ import annotations

import atexit
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import freigeben  # noqa: E402
import install  # noqa: E402

KEYGEN = shutil.which("ssh-keygen", path=install.SSH_KEYGEN_PATH)


def key_folder() -> Path:
    """A folder for test keys, removed when the tests end."""
    folder = Path(tempfile.mkdtemp(prefix="holitherm-testschluessel-"))
    atexit.register(shutil.rmtree, folder, True)
    return folder


def make_key(folder: Path, name: str = "freigabe") -> Path:
    """A new key without passphrase; returns the private key file (the public one is next to it, .pub)."""
    folder.mkdir(parents=True, exist_ok=True)
    key = folder / name
    subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", f"Test {name}", "-f", str(key)], check=True)
    return key


def allowed_signers(*keys: Path) -> str:
    """freigabe/schluessel.txt for these keys."""
    lines = ["# Testschlüssel"]
    for key in keys:
        kind, data, *_ = Path(f"{key}.pub").read_text().split()
        lines.append(f'{install.RELEASE_SIGNER} namespaces="{install.RELEASE_NAMESPACE}" {kind} {data} {key.name}')
    return "\n".join(lines) + "\n"


def sign(key: Path, text: bytes, namespace: str = install.RELEASE_NAMESPACE) -> bytes:
    res = subprocess.run([KEYGEN, "-Y", "sign", "-f", str(key), "-n", namespace], input=text, capture_output=True,
                         check=True)
    return res.stdout


def release(key: Path, version: str, commit: str, files: dict[str, str], text: str = "Testversion",
            when: str = "2026-12-19T19:00:00+01:00") -> tuple[bytes, bytes]:
    """A release as freigeben.py writes it, and its signature."""
    body = freigeben.release_text(version, commit, text, files, when).encode()
    return body, sign(key, body)
