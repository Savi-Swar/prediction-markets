"""The frozen-text check fails on an edit and passes on an append."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_prereg_frozen", ROOT / "scripts/check_prereg_frozen.py")
assert spec and spec.loader
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

TEXT = b"# Q9\n\nClaim: x > 0.\n"


@pytest.fixture(autouse=True)
def no_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git hooks export GIT_DIR, GIT_INDEX_FILE, ...; they would point git at the real repo."""
    for k in list(os.environ):
        if k.startswith("GIT_"):
            monkeypatch.delenv(k)


def manifest(tmp: Path, body: bytes) -> None:
    (tmp / "prereg").mkdir(exist_ok=True)
    (tmp / "prereg/q9.md").write_bytes(body)
    sha = hashlib.sha256(TEXT).hexdigest()
    (tmp / "prereg/frozen-manifest.tsv").write_text(f"# pins\nprereg/q9.md\t{len(TEXT)}\t{sha}\tabc\n")


def run(tmp: Path) -> int:
    cwd = os.getcwd()
    os.chdir(tmp)
    try:
        return int(chk.main([]))
    finally:
        os.chdir(cwd)


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (TEXT, True),
        (TEXT + b"\n## Addendum\n", True),
        (TEXT.replace(b"x > 0", b"x < 0"), False),
        (TEXT[:-1], False),
    ],
)
def test_manifest_rule(tmp_path: Path, body: bytes, ok: bool) -> None:
    manifest(tmp_path, body)
    assert (run(tmp_path) == 0) is ok


def test_missing_pinned_file_fails(tmp_path: Path) -> None:
    manifest(tmp_path, TEXT)
    (tmp_path / "prereg/q9.md").unlink()
    assert run(tmp_path) == 1


def test_history_rule_catches_edit_in_later_commit(tmp_path: Path) -> None:
    manifest(tmp_path, TEXT)
    (tmp_path / "prereg/q8.md").write_bytes(b"first\n")  # not in the manifest

    def g(*a: str) -> None:
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    g("init", "-q")
    g("-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
    assert run(tmp_path) == 0
    (tmp_path / "prereg/q8.md").write_bytes(b"first\nappended\n")
    assert run(tmp_path) == 0
    (tmp_path / "prereg/q8.md").write_bytes(b"edited\n")
    g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "b")
    assert run(tmp_path) == 1


def test_repo_manifest_pins_every_question_file() -> None:
    assert run(ROOT) == 0
    pinned = {n for n, _, _ in chk.read_manifest(ROOT / "prereg/frozen-manifest.tsv")}
    files = {p.relative_to(ROOT).as_posix() for p in (ROOT / "prereg").glob("q*")}
    assert files and files <= pinned
