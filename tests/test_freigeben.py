"""Tests for freigeben.py: a throwaway Git repository with a local „GitHub“ (a bare repository), test keys
made with ssh-keygen. Nothing leaves the temporary folder."""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_release  # noqa: E402
import freigeben  # noqa: E402
import install  # noqa: E402

KEYS = fake_release.key_folder()
SIGNING, OTHER = fake_release.make_key(KEYS, "freigabe"), fake_release.make_key(KEYS, "fremd")


class FreigebenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "gitconfig").write_text("")
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                                           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        quiet = mock.patch.object(freigeben, "SIGN_OUTPUT", subprocess.DEVNULL)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.origin, self.repo = self.tmp / "github.git", self.tmp / "mac"
        self.git_in(self.tmp, "init", "--quiet", "--bare", "-b", "main", str(self.origin))
        self.git_in(self.tmp, "init", "--quiet", "-b", "main", str(self.repo))
        self.git("remote", "add", "origin", str(self.origin))
        (self.repo / "heizapp").mkdir()
        (self.repo / "freigabe").mkdir()
        (self.repo / "run.py").write_text("print('hallo')\n")
        (self.repo / install.RELEASE_KEYS).write_text(fake_release.allowed_signers(SIGNING))
        self.new_version("1.0.0", "Erste Version mit Freigabe")

    def git_in(self, where, *args):
        return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def git(self, *args):
        return self.git_in(self.repo, *args)

    def new_version(self, version, subject, push=True):
        (self.repo / "heizapp" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", subject)
        if push:
            self.git("push", "--quiet", "origin", "main")
        return self.git("rev-parse", "HEAD")

    def freigeben(self, *args, key=SIGNING):
        with redirect_stdout(io.StringIO()) as out:
            code = freigeben.main(["--repo", str(self.repo), "--schluessel", str(key), *args])
        return code, out.getvalue()

    def on_github(self, path):
        return subprocess.run(["git", "-C", str(self.origin), "show", f"main:{path}"], capture_output=True).stdout

    def assert_nothing_released(self, before):
        self.assertEqual(self.git_in(self.origin, "rev-parse", "main"), before)
        self.assertEqual(self.git("status", "--porcelain"), "")   # the release files are put back

    def test_first_release(self):
        version_commit = self.git("rev-parse", "HEAD")
        code, out = self.freigeben("--ja")
        self.assertEqual(code, 0, out)
        self.assertIn("✓ Version 1.0.0 ist freigegeben", out)
        text, sig = self.on_github(install.RELEASE_FILE), self.on_github(install.RELEASE_SIG)
        release = install.parse_release(text.decode())
        self.assertEqual((release["version"], release["commit"], release["text"]),
                         ("1.0.0", version_commit, "Erste Version mit Freigabe"))
        self.assertEqual(set(release["files"]), {"run.py", "heizapp/__init__.py", install.RELEASE_KEYS})
        keys = self.tmp / "schluessel.txt"
        keys.write_text(fake_release.allowed_signers(SIGNING))
        self.assertTrue(install.check_release_signature(text, sig, keys).startswith("SHA256:"))
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Freigabe 1.0.0")
        self.assertEqual(self.git("rev-parse", "HEAD^"), version_commit)   # the release is its own commit on top

    def test_files_are_what_the_pi_unpacks_from_githubs_archive(self):
        code, out = self.freigeben("--ja")
        self.assertEqual(code, 0, out)
        release = install.parse_release(self.on_github(install.RELEASE_FILE).decode())
        archive = self.tmp / "archiv.tar.gz"          # what codeload.github.com delivers for that commit
        self.git("archive", "--format=tar.gz", f"--prefix=HoLiTherm-{release['commit']}/", "-o", str(archive),
                 release["commit"])
        src, commit = install.extract(archive, self.tmp / "entpackt")
        install.check_release_files(src, commit, release)   # raises if anything differs

    def test_next_release_needs_a_newer_version(self):
        self.assertEqual(self.freigeben("--ja")[0], 0)
        before = self.git_in(self.origin, "rev-parse", "main")
        code, out = self.freigeben("--ja")
        self.assertEqual(code, 1)
        self.assertIn("nicht neuer als die schon freigegebene 1.0.0", out)
        self.assert_nothing_released(before)
        self.new_version("1.1.0", "Zweite Version")
        code, out = self.freigeben("--ja")
        self.assertEqual(code, 0, out)
        self.assertIn("bisher freigegeben: 1.0.0", out)
        files = install.parse_release(self.on_github(install.RELEASE_FILE).decode())["files"]
        self.assertIn(install.RELEASE_FILE, files)   # the earlier release is part of the newer version

    def test_new_key_comes_through_a_release_with_a_known_key(self):
        self.assertEqual(self.freigeben("--ja")[0], 0)
        (self.repo / install.RELEASE_KEYS).write_text(fake_release.allowed_signers(SIGNING, OTHER))   # one added
        self.new_version("1.1.0", "Neuer Schlüssel")
        before = self.git_in(self.origin, "rev-parse", "main")
        code, out = self.freigeben("--ja", key=OTHER)   # the Pis on 1.0.0 do not know this key yet
        self.assertEqual(code, 1)
        self.assertIn("nicht mit einem der hinterlegten Schlüssel", out)
        self.assert_nothing_released(before)
        code, out = self.freigeben("--ja")              # with the key they know
        self.assertEqual(code, 0, out)
        code, out = self.freigeben("--pruefen")
        self.assertEqual(code, 0, out)
        self.assertIn("Freigegeben ist Version 1.1.0", out)
        (self.repo / install.RELEASE_KEYS).write_text(fake_release.allowed_signers(OTHER))   # the old one retired
        self.new_version("1.2.0", "Mit dem neuen Schlüssel")
        self.assertEqual(self.freigeben("--ja", key=OTHER)[0], 0)   # the Pis on 1.1.0 know it now
        self.assertEqual(self.freigeben("--pruefen")[0], 0)

    def test_new_version_must_know_the_signing_key(self):
        self.assertEqual(self.freigeben("--ja")[0], 0)
        (self.repo / install.RELEASE_KEYS).write_text(fake_release.allowed_signers(OTHER))   # SIGNING dropped
        self.new_version("1.1.0", "Schlüssel ausgetauscht")
        before = self.git_in(self.origin, "rev-parse", "main")
        code, out = self.freigeben("--ja")   # the Pis on 1.0.0 would take it – and could check nothing after it
        self.assertEqual(code, 1)
        self.assertIn(f"fehlt in {install.RELEASE_KEYS} von Version 1.1.0", out)
        self.assert_nothing_released(before)

    def test_check_finds_a_release_that_would_shut_the_pis_out(self):
        self.assertEqual(self.freigeben("--ja")[0], 0)
        (self.repo / install.RELEASE_KEYS).write_text(fake_release.allowed_signers(OTHER))
        commit = self.new_version("1.1.0", "Von Hand freigegeben")
        body, sig = fake_release.release(SIGNING, "1.1.0", commit, freigeben.archive_files(self.repo, commit))
        (self.repo / install.RELEASE_FILE).write_bytes(body)    # signed by hand, without freigeben.py
        (self.repo / install.RELEASE_SIG).write_bytes(sig)
        self.new_version("1.1.0", "Freigabe von Hand")
        code, out = self.freigeben("--pruefen")
        self.assertEqual(code, 1)
        self.assertIn("kennt den Schlüssel ihrer eigenen Freigabe nicht", out)

    def test_refuses_what_is_not_on_github_or_not_committed(self):
        before = self.git_in(self.origin, "rev-parse", "main")
        (self.repo / "run.py").write_text("print('geändert')\n")
        self.assertIn("nicht committet", self.freigeben("--ja")[1])
        self.git("checkout", "--", "run.py")
        self.new_version("1.1.0", "Nicht gepusht", push=False)
        self.assertIn("anders als auf GitHub", self.freigeben("--ja")[1])
        self.git("checkout", "--quiet", "-b", "test")
        self.assertIn("nur auf main", self.freigeben("--ja")[1])
        self.assertEqual(self.git_in(self.origin, "rev-parse", "main"), before)
        self.assertEqual(self.on_github(install.RELEASE_FILE), b"")

    def test_asks_first(self):
        before = self.git_in(self.origin, "rev-parse", "main")
        with mock.patch("builtins.input", return_value="n"):
            code, out = self.freigeben()
        self.assertEqual(code, 1)
        self.assertIn("Nichts freigegeben", out)
        self.assert_nothing_released(before)
        with mock.patch("builtins.input", return_value="j"):
            self.assertEqual(self.freigeben()[0], 0)

    def test_key_on_a_usb_stick(self):
        stick = self.tmp / "usb-stick"                 # FAT and exFAT show every file as readable by all
        stick.mkdir()
        key = stick / "holitherm_notfall"
        for source, target in ((SIGNING, key), (Path(f"{SIGNING}.pub"), Path(f"{key}.pub"))):
            shutil.copy(source, target)
            target.chmod(0o644)
        code, out = self.freigeben("--ja", key=key)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(p.name for p in stick.iterdir()), ["holitherm_notfall", "holitherm_notfall.pub"])

    def test_failed_signature_releases_nothing(self):
        broken = self.tmp / "kaputt"
        broken.write_text("kein Schlüssel\n")
        broken.chmod(0o600)
        shutil.copy(f"{SIGNING}.pub", f"{broken}.pub")
        before = self.git_in(self.origin, "rev-parse", "main")
        code, out = self.freigeben("--ja", key=broken)
        self.assertEqual(code, 1)
        self.assertIn("Unterschreiben hat nicht geklappt", out)
        self.assert_nothing_released(before)
        self.assertFalse((self.repo / install.RELEASE_FILE).exists())

    def test_security_key_needs_openssh_from_homebrew(self):
        stick = self.tmp / "stick"
        stick.write_text("Schlüsselgriff\n")
        Path(f"{stick}.pub").write_text("sk-ssh-ed25519@openssh.com AAAA Test\n")
        with mock.patch.object(freigeben, "FIDO_KEYGEN", (str(self.tmp / "gibt-es-nicht"),)):
            code, out = self.freigeben("--ja", key=stick)
        self.assertEqual(code, 1)
        self.assertIn("brew install openssh", out)

    def test_check_before_anything_is_released(self):
        code, out = self.freigeben("--pruefen")
        self.assertEqual(code, 1)
        self.assertIn("noch keine Version freigegeben", out)


class ShippedKeysTest(unittest.TestCase):
    """freigabe/schluessel.txt as committed: the keys every Pi trusts once it runs this version."""

    def test_two_valid_keys_for_releases(self):
        text = (freigeben.HERE / install.RELEASE_KEYS).read_text(encoding="utf-8")
        blobs = set()
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            signer, options, kind, data, *_ = line.split()
            self.assertEqual((signer, options), (install.RELEASE_SIGNER, f'namespaces="{install.RELEASE_NAMESPACE}"'))
            self.assertIn(kind, ("ssh-ed25519", "sk-ssh-ed25519@openssh.com"), line)
            blob = base64.b64decode(data, validate=True)
            name, at = install.ssh_string(blob, 0)
            public, at = install.ssh_string(blob, at)
            self.assertEqual((name.decode(), len(public)), (kind, 32), line)
            if kind.startswith("sk-"):
                application, at = install.ssh_string(blob, at)
                self.assertTrue(application.startswith(b"ssh:"), line)
            self.assertEqual(at, len(blob), line)
            blobs.add(blob)
        self.assertGreaterEqual(len(blobs), 2, "Stick und Notfall-Schlüssel – mit nur einem droht Aussperren")


if __name__ == "__main__":
    unittest.main()
