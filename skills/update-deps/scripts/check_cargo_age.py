#!/usr/bin/env python3
"""Check newly locked crates against a minimum release age. Python 3.11+, stdlib only."""

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import tomllib

CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"


def locked_packages(path):
    with path.open("rb") as file:
        packages = tomllib.load(file)["package"]
    return {
        (pkg["name"], pkg["version"], pkg["source"])
        for pkg in packages
        if "source" in pkg
    }


def index_path(name):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("invalid crate name")
    name = name.lower()
    if len(name) < 3:
        return Path(str(len(name)), name)
    if len(name) == 3:
        return Path("3", name[0], name)
    return Path(name[:2], name[2:4], name)


def published_at(index, name, version):
    path = index_path(name)
    problem = "version missing from Cargo's local crates.io sparse index"
    for cache in index.glob("index.crates.io-*/.cache"):
        entry = cache / path
        if not entry.is_file():
            continue
        # Cargo's sparse cache separates version labels and index JSON with NULs.
        for record in entry.read_bytes().split(b"\0"):
            if not record.startswith(b"{"):
                continue
            release = json.loads(record)
            if release["vers"] == version and release["name"] == name:
                if not release.get("pubtime"):
                    problem = "missing pubtime in crates.io index"
                    continue
                return datetime.strptime(
                    release["pubtime"], "%Y-%m-%dT%H:%M:%SZ"
                ).replace(tzinfo=UTC)
    raise ValueError(problem)


def check(packages, index, age, now):
    failed = False
    for name, version, source in sorted(packages):
        try:
            if source != CRATES_IO:
                raise ValueError("cannot verify a source other than crates.io")
            eligible = published_at(index, name, version) + age
        except (KeyError, OSError, TypeError, ValueError, OverflowError) as error:
            print(f"{name}@{version}: {error}", file=sys.stderr)
            failed = True
            continue
        if eligible > now:
            print(f"{name}@{version} clears {eligible:%Y-%m-%dT%H:%M:%SZ}")
            failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument(
        "--minutes", type=int, required=True, help="minimum release age in minutes"
    )
    args = parser.parse_args()
    if args.minutes <= 0:
        parser.error("--minutes must be positive")
    try:
        age = timedelta(minutes=args.minutes)
        added = locked_packages(args.after) - locked_packages(args.before)
    except (KeyError, OSError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error))
    cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    return check(added, cargo_home / "registry" / "index", age, datetime.now(UTC))


if __name__ == "__main__":
    sys.exit(main())
