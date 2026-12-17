"""Exercise the Cargo age check without a network connection or the user's cache."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_cargo_age.py"
spec = importlib.util.spec_from_file_location("check_cargo_age", SCRIPT)
age = importlib.util.module_from_spec(spec)
spec.loader.exec_module(age)

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"


def package(name, version, source=REGISTRY):
    return f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = "{source}"\n'


class CargoAge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "registry" / "index"

    def cache(self, path, name, version, registry="test", **fields):
        entry = self.index / f"index.crates.io-{registry}" / ".cache" / path
        entry.parent.mkdir(parents=True, exist_ok=True)
        record = json.dumps({"name": name, "vers": version, **fields})
        entry.write_bytes(f"\x03\x02\0\0\0etag: test\0{version}\0{record}\0".encode())

    def run_check(self, before, after, minutes="4320"):
        (self.root / "before.lock").write_text(before)
        (self.root / "Cargo.lock").write_text(after)
        return subprocess.run(
            [
                sys.executable,
                "-I",
                SCRIPT,
                "before.lock",
                "Cargo.lock",
                "--minutes",
                minutes,
            ],
            cwd=self.root,
            env={**os.environ, "CARGO_HOME": str(self.root)},
            text=True,
            capture_output=True,
            check=False,
        )

    def test_reports_new_direct_and_transitive_versions_only(self):
        before = package("app-lib", "1.0.0") + package("log", "0.3.0")
        after = (
            '[[package]]\nname = "local"\nversion = "0.1.0"\ndependencies = ["app-lib"]\n'
            + package("app-lib", "1.1.0")
            + 'dependencies = ["log 0.4.0"]\n'
            + package("log", "0.3.0")
            + package("log", "0.4.0")
        )
        self.cache("ap/p-/app-lib", "app-lib", "1.1.0", pubtime="2099-01-01T12:00:00Z")
        self.cache("3/l/log", "log", "0.4.0", pubtime="2099-01-02T04:05:06Z")
        result = self.run_check(before, after)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "app-lib@1.1.0 clears 2099-01-04T12:00:00Z",
                "log@0.4.0 clears 2099-01-05T04:05:06Z",
            ],
        )

    def test_old_release_exits_zero(self):
        self.cache("3/l/log", "log", "0.4.0", pubtime="2020-01-01T00:00:00Z")
        result = self.run_check(package("log", "0.3.0"), package("log", "0.4.0"))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_bad_input_exits_two(self):
        lock = package("log", "0.3.0")
        for after, minutes in (("not toml", "4320"), (lock, "0")):
            with self.subTest(after=after, minutes=minutes):
                result = self.run_check(lock, after, minutes)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)

    def test_undated_cache_does_not_hide_a_dated_one(self):
        # Glob order isn't fixed, so put the undated copy in each directory in turn.
        for undated, dated in (("one", "two"), ("two", "one")):
            with self.subTest(undated=undated):
                self.cache("3/l/log", "log", "0.4.0", registry=undated)
                self.cache(
                    "3/l/log",
                    "log",
                    "0.4.0",
                    registry=dated,
                    pubtime="2020-01-01T00:00:00Z",
                )
                result = self.run_check(
                    package("log", "0.3.0"), package("log", "0.4.0")
                )
                self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_accepts_release_at_the_exact_cutoff(self):
        self.cache("2/cc", "cc", "1.0.1", pubtime="2026-12-14T12:00:00Z")
        now = datetime(2026, 12, 17, 12, tzinfo=UTC)
        self.assertEqual(
            age.check({("cc", "1.0.1", REGISTRY)}, self.index, timedelta(days=3), now),
            0,
        )

    def test_missing_dates_and_unknown_versions_fail_together(self):
        self.cache("1/a", "a", "1.0.0")
        self.cache("3/f/foo", "foo", "1.0.0", pubtime="2020-01-01T00:00:00Z")
        result = self.run_check(
            package("foo", "1.0.0"), package("foo", "1.0.1") + package("a", "1.0.0")
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("a@1.0.0: missing pubtime", result.stderr)
        self.assertIn("foo@1.0.1: version missing", result.stderr)

    def test_does_not_use_public_dates_for_a_different_source(self):
        self.cache("3/l/log", "log", "1.0.0", pubtime="2020-01-01T00:00:00Z")
        result = self.run_check(
            package("log", "1.0.0"),
            package("log", "1.0.0", "registry+https://example.org"),
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("log@1.0.0: cannot verify", result.stderr)
