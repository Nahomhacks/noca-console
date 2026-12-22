"""scripts/doctor.py against a throwaway home folder."""
import builtins
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_spec = importlib.util.spec_from_file_location(
    "doctor", Path(__file__).resolve().parents[2] / "scripts/doctor.py")
doctor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doctor)


def snapshot(root):
    return sorted((str(p), p.lstat().st_mode, p.lstat().st_mtime_ns) for p in root.rglob("*"))


class DoctorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.keys = self.home / ".config/noca/keys.env"
        self.keys.parent.mkdir(parents=True)

    def write_keys(self, mode):
        self.keys.write_text("made-up\n")
        os.chmod(self.keys, mode)

    def test_key_file_permissions(self):
        self.assertEqual(doctor.check_key_file(self.keys)[0], doctor.MISSING)
        for mode, want in ((0o600, doctor.OK), (0o400, doctor.OK), (0o644, doctor.MISSING),
                           (0o660, doctor.MISSING), (0o000, doctor.MISSING)):
            with self.subTest(oct(mode)):
                if self.keys.exists():
                    os.chmod(self.keys, 0o600)
                self.write_keys(mode)
                self.assertEqual(doctor.check_key_file(self.keys)[0], want)

    def test_checks_open_nothing_run_nothing_and_change_nothing(self):
        self.write_keys(0o600)
        before = snapshot(self.home)
        forbidden = AssertionError("doctor opened a file or ran a command")
        with mock.patch.object(builtins, "open", side_effect=forbidden), \
                mock.patch.object(io, "open", side_effect=forbidden), \
                mock.patch.object(os, "open", side_effect=forbidden), \
                mock.patch.object(os, "system", side_effect=forbidden), \
                mock.patch("subprocess.Popen", side_effect=forbidden):
            results = doctor.run_checks(self.home, self.home / "repo", path="")
        self.assertEqual(snapshot(self.home), before)
        status = {name: s for s, name, _ in results}
        self.assertEqual(status["API key file"], doctor.OK)
        self.assertEqual(status["noca CLI"], doctor.MISSING)
        self.assertEqual(status["docker"], doctor.MISSING)

    def test_installed_pieces_are_found(self):
        noca = self.home / ".local/bin/noca"
        noca.parent.mkdir(parents=True)
        noca.write_text("#!/bin/sh\n")
        noca.chmod(0o755)
        status = {name: s for s, name, _ in doctor.run_checks(self.home, self.home, path=str(noca.parent))}
        self.assertEqual(status["noca CLI"], doctor.OK)
        self.assertEqual(status["NOCA.app"], doctor.MISSING)


if __name__ == "__main__":
    unittest.main()
