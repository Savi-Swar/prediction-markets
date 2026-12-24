"""Fail if any pushed pre-registration file was edited instead of appended to.

Rule: every file under prereg/ that exists on the base ref (default: origin/main, and any
remote branch that already carries it) must be a byte prefix of the working-tree file.
Corrections go in a dated addendum file or appended text, never in edits.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def refs_to_check(base: str | None) -> list[str]:
    if base:
        return [base]
    try:
        out = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin")
    except subprocess.CalledProcessError:
        return []
    refs = [r for r in out.split() if r not in ("origin/HEAD", "origin")]
    # Only refs already contained in HEAD: a pushed prereg must survive in every descendant.
    return [
        r for r in refs if subprocess.run(["git", "merge-base", "--is-ancestor", r, "HEAD"]).returncode == 0
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None, help="ref holding the frozen versions")
    args = ap.parse_args()
    bad = []
    checked = 0
    for ref in refs_to_check(args.base):
        try:
            names = git("ls-tree", "-r", "--name-only", ref, "--", "prereg/").split()
        except subprocess.CalledProcessError:
            continue
        for name in names:
            frozen = git_bytes("show", f"{ref}:{name}")
            p = Path(name)
            if not p.exists():
                bad.append(f"{name}: deleted (frozen on {ref})")
                continue
            if not p.read_bytes().startswith(frozen):
                bad.append(f"{name}: no longer a byte prefix of {ref}:{name}")
            checked += 1
    if bad:
        print("pre-registration frozen-text check FAILED:", *bad, sep="\n  ")
        return 1
    print(f"pre-registration frozen-text check ok ({checked} file versions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
