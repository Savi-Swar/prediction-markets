"""Fail if any frozen pre-registration file was edited instead of appended to.

Three independent checks, all byte-prefix rules (corrections go in dated addenda):

1. Manifest: every line of prereg/frozen-manifest.tsv pins a file's first-pushed version
   (path, byte length, sha256). The file's first <length> bytes must hash to that sha256.
   Needs no git history, so it holds in any checkout.
2. History: for every file under prereg/ and every manifest path, the version in the first
   commit of HEAD's history that added it must be a byte prefix of the working-tree file.
   Skipped (and said so) outside a git repository or in a shallow clone.
3. Refs: as 2, against each remote ref already contained in HEAD (or --base).
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

MANIFEST = Path("prereg/frozen-manifest.tsv")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def read_manifest(path: Path = MANIFEST) -> list[tuple[str, int, str]]:
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, length, sha, *_ = line.split("\t")
        rows.append((name, int(length), sha))
    return rows


def check_manifest(bad: list[str]) -> int:
    if not MANIFEST.exists():
        bad.append(f"{MANIFEST}: missing")
        return 0
    n = 0
    for name, length, sha in read_manifest():
        p = Path(name)
        if not p.exists():
            bad.append(f"{name}: deleted (pinned in manifest)")
            continue
        head = p.read_bytes()[:length]
        if len(head) < length or hashlib.sha256(head).hexdigest() != sha:
            bad.append(f"{name}: first {length} bytes no longer match the pinned sha256 {sha[:12]}")
        n += 1
    return n


def in_full_repo() -> bool:
    try:
        return git("rev-parse", "--is-shallow-repository").strip() == "false"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def tracked_paths() -> list[str]:
    names = set(git("ls-files", "--", "prereg/").split())
    if MANIFEST.exists():
        names |= {n for n, _, _ in read_manifest()}
    return sorted(names)


def check_history(bad: list[str]) -> int:
    n = 0
    for name in tracked_paths():
        first = git("log", "--diff-filter=A", "--format=%H", "--reverse", "--", name).split()
        if not first:
            continue  # not committed yet
        frozen = git_bytes("show", f"{first[0]}:{name}")
        p = Path(name)
        if not p.exists():
            bad.append(f"{name}: deleted (first committed in {first[0][:12]})")
        elif not p.read_bytes().startswith(frozen):
            bad.append(f"{name}: no longer a byte prefix of its first committed version ({first[0][:12]})")
        n += 1
    return n


def refs_to_check(base: str | None) -> list[str]:
    if base:
        return [base]
    out = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin")
    refs = [r for r in out.split() if r not in ("origin/HEAD", "origin")]
    return [
        r for r in refs if subprocess.run(["git", "merge-base", "--is-ancestor", r, "HEAD"]).returncode == 0
    ]


def check_refs(bad: list[str], base: str | None) -> int:
    n = 0
    for ref in refs_to_check(base):
        try:
            names = git("ls-tree", "-r", "--name-only", ref, "--", "prereg/").split()
        except subprocess.CalledProcessError:
            continue
        for name in names:
            frozen = git_bytes("show", f"{ref}:{name}")
            p = Path(name)
            if not p.exists():
                bad.append(f"{name}: deleted (frozen on {ref})")
            elif not p.read_bytes().startswith(frozen):
                bad.append(f"{name}: no longer a byte prefix of {ref}:{name}")
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None, help="ref holding frozen versions (default: contained remotes)")
    args = ap.parse_args(argv)
    bad: list[str] = []
    n_manifest = check_manifest(bad)
    if in_full_repo():
        n_history = check_history(bad)
        n_refs = check_refs(bad, args.base)
        detail = f"{n_manifest} pinned, {n_history} first-committed, {n_refs} on remote refs"
    else:
        detail = f"{n_manifest} pinned; history and ref checks skipped (no full git history)"
    if bad:
        print("pre-registration frozen-text check FAILED:", *bad, sep="\n  ")
        return 1
    if n_manifest == 0:
        print("pre-registration frozen-text check FAILED: manifest pins nothing")
        return 1
    print(f"pre-registration frozen-text check ok ({detail})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
