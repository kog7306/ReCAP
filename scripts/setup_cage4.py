"""Expose one pinned upstream CAGE4 source checkout in the current virtual environment."""

import argparse
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

UPSTREAM = "https://github.com/cage-challenge/cage-challenge-4.git"
REVISION = "8c3c50ca54b176c2de199847944e8dcc035497e3"
DEFAULT = Path(__file__).resolve().parents[1] / ".deps" / "cage-challenge-4"


def git(folder, *args):
    return subprocess.run(
        ["git", "-C", str(folder), *args],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout.strip()


def verify(folder):
    if not (folder / "CybORG" / "version.txt").is_file():
        raise ValueError(f"Missing CAGE4 source in {folder}")
    if git(folder, "rev-parse", "HEAD") != REVISION:
        raise ValueError(f"Expected CAGE4 revision {REVISION} in {folder}")
    if git(folder, "status", "--porcelain", "--untracked-files=all", "--", "CybORG"):
        raise ValueError("The CAGE4 checkout has local modifications in CybORG.")


def fetch():
    if DEFAULT.exists():
        return DEFAULT
    DEFAULT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEFAULT.parent) as temp:
        work = Path(temp) / "checkout"
        work.mkdir()
        git(work, "init", "--quiet")
        git(work, "fetch", "--depth=1", UPSTREAM, REVISION)
        git(work, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        verify(work)
        work.rename(DEFAULT)
    return DEFAULT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Use an existing pinned Git checkout offline")
    args = parser.parse_args()
    if sys.prefix == sys.base_prefix:
        parser.error("Activate a Python virtual environment before running setup.")
    try:
        root = args.source.resolve(strict=True) if args.source else fetch()
        verify(root)
        if any(c in str(root) for c in "\r\n"):
            raise ValueError("The checkout path contains a line break.")
        target = Path(sysconfig.get_path("purelib")) / "recap_cage4.pth"
        previous = target.read_text(encoding="utf-8").strip() if target.is_file() else None
        if previous is not None and previous != str(root):
            raise ValueError(f"This environment already points at {previous}. Use a fresh venv.")
        if previous is None:
            with tempfile.NamedTemporaryFile(
                mode="w",
                dir=target.parent,
                encoding="utf-8",
                delete=False,
            ) as temporary:
                temporary.write(str(root) + "\n")
            os.replace(temporary.name, target)
        try:
            # Verify resolution in a fresh process, including conflicting installs.
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from importlib.util import find_spec; from pathlib import Path; import sys; "
                    "spec = find_spec('CybORG'); "
                    "sys.exit(0 if spec and spec.origin and Path(spec.origin).resolve() == Path(sys.argv[1]) "
                    "else 'A different CybORG is on sys.path. Use a clean venv and unset PYTHONPATH.')",
                    str(root / "CybORG" / "__init__.py"),
                ],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError):
            # If a conflicting installation wins, leave this venv as we found it.
            if previous is None and target.read_text(encoding="utf-8").strip() == str(root):
                target.unlink()
            raise
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"CAGE4 setup failed. {exc}\n")
    print(f"CAGE4 {REVISION} available from {root}")


if __name__ == "__main__":
    main()
