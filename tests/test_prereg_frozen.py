"""The frozen-text check: each layer fails on an edit, deletion or unpinned change and passes on
an append that is pinned. Each layer is also tested on its own, so a broken layer cannot hide
behind another one."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_prereg_frozen", ROOT / "scripts/check_prereg_frozen.py")
assert spec and spec.loader
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

TEXT = b"# Q9\n\nClaim: x > 0.\n"
OTHER = b"# Q8\n\nClaim: y > 0.\n"
ADDENDUM = b"\n## Addendum\n"


@pytest.fixture(autouse=True)
def no_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git hooks export GIT_DIR, GIT_INDEX_FILE, ...; they would point git at the real repo."""
    for k in list(os.environ):
        if k.startswith("GIT_"):
            monkeypatch.delenv(k)


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Path]:
    cwd = os.getcwd()
    os.chdir(tmp_path)
    (tmp_path / "prereg").mkdir()
    try:
        yield tmp_path
    finally:
        os.chdir(cwd)


def line(name: str, body: bytes) -> str:
    return f"{name}\t{len(body)}\t{hashlib.sha256(body).hexdigest()}\tabc\n"


def write(repo: Path, files: dict[str, bytes], pins: list[tuple[str, bytes]]) -> None:
    for name, body in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(body)
    (repo / "prereg/frozen-manifest.tsv").write_text("# pins\n" + "".join(line(n, b) for n, b in pins))


def git(repo: Path, *a: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, check=True, capture_output=True
    )


def commit_all(repo: Path, msg: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)


def manifest_bad(repo: Path) -> list[str]:
    bad: list[str] = []
    chk.check_manifest(bad)
    return bad


# ---- manifest layer ----


def test_manifest_accepts_pinned_files(repo: Path) -> None:
    write(
        repo, {"prereg/q9.md": TEXT, "prereg/q8.md": OTHER}, [("prereg/q9.md", TEXT), ("prereg/q8.md", OTHER)]
    )
    assert manifest_bad(repo) == []
    assert chk.main([]) == 0


def test_manifest_flags_bit_flip_in_first_pushed_text(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT.replace(b"x > 0", b"x < 0"), "prereg/q8.md": OTHER},
          [("prereg/q9.md", TEXT), ("prereg/q8.md", OTHER)])  # fmt: skip
    assert any("q9.md: first" in b for b in manifest_bad(repo))


def test_manifest_flags_deleted_file_among_others(repo: Path) -> None:
    write(
        repo, {"prereg/q9.md": TEXT, "prereg/q8.md": OTHER}, [("prereg/q9.md", TEXT), ("prereg/q8.md", OTHER)]
    )
    (repo / "prereg/q8.md").unlink()
    assert manifest_bad(repo) == ["prereg/q8.md: deleted (pinned in manifest)"]


def test_manifest_requires_pin_for_appended_addendum(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT + ADDENDUM}, [("prereg/q9.md", TEXT)])
    assert any("longest pinned version" in b for b in manifest_bad(repo))
    write(
        repo, {"prereg/q9.md": TEXT + ADDENDUM}, [("prereg/q9.md", TEXT), ("prereg/q9.md", TEXT + ADDENDUM)]
    )
    assert manifest_bad(repo) == []


def test_manifest_flags_bit_flip_in_pinned_addendum(repo: Path) -> None:
    flipped = TEXT + ADDENDUM.replace(b"Addendum", b"Addendun")
    write(repo, {"prereg/q9.md": flipped}, [("prereg/q9.md", TEXT), ("prereg/q9.md", TEXT + ADDENDUM)])
    assert any(f"first {len(TEXT + ADDENDUM)} bytes" in b for b in manifest_bad(repo))


def test_manifest_flags_unpinned_row_outside_prereg(repo: Path) -> None:
    csv = b"league,code\nnfl,LA\n"
    write(repo, {"prereg/q9.md": TEXT, "data_static/teams.csv": csv + b"nfl,LAR\n"},
          [("prereg/q9.md", TEXT), ("data_static/teams.csv", csv)])  # fmt: skip
    assert any("teams.csv" in b and "longest pinned" in b for b in manifest_bad(repo))


def test_manifest_flags_file_missing_from_manifest(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT, "prereg/q8.md": OTHER}, [("prereg/q9.md", TEXT)])
    assert manifest_bad(repo) == ["prereg/q8.md: frozen file not in the manifest"]


def test_empty_or_missing_manifest_fails(repo: Path) -> None:
    write(repo, {}, [])
    assert chk.main([]) == 1
    (repo / "prereg/frozen-manifest.tsv").unlink()
    assert manifest_bad(repo) == ["prereg/frozen-manifest.tsv: missing"]
    assert chk.main([]) == 1


# ---- history layer ----


def history_bad(repo: Path) -> list[str]:
    bad: list[str] = []
    chk.check_history(bad)
    return bad


def test_history_flags_edit_in_later_commit(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT}, [("prereg/q9.md", TEXT)])
    git(repo, "init", "-q")
    commit_all(repo, "a")
    (repo / "prereg/q9.md").write_bytes(TEXT + ADDENDUM)
    assert history_bad(repo) == []
    (repo / "prereg/q9.md").write_bytes(b"edited\n")
    commit_all(repo, "b")
    assert len(history_bad(repo)) == 1


def test_history_flags_deleted_file(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT}, [("prereg/q9.md", TEXT)])
    git(repo, "init", "-q")
    commit_all(repo, "a")
    (repo / "prereg/q9.md").unlink()
    assert history_bad(repo) == [f"prereg/q9.md: deleted (committed in {head(repo, 'HEAD')[:12]})"]


def test_history_uses_first_add_not_latest(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT}, [("prereg/q9.md", TEXT)])
    git(repo, "init", "-q")
    commit_all(repo, "add")
    (repo / "prereg/q9.md").unlink()
    commit_all(repo, "delete")
    (repo / "prereg/q9.md").write_bytes(b"rewritten\n")
    commit_all(repo, "re-add")
    assert any("no longer a byte prefix of its version in" in b for b in history_bad(repo))


def test_history_covers_manifest_paths_outside_prereg(repo: Path) -> None:
    csv = b"league,code\nnfl,LA\n"
    write(repo, {"prereg/q9.md": TEXT, "data_static/teams.csv": csv}, [("prereg/q9.md", TEXT)])
    (repo / "prereg/frozen-manifest.tsv").write_text(
        line("prereg/q9.md", TEXT) + line("data_static/teams.csv", b"")
    )
    git(repo, "init", "-q")
    commit_all(repo, "a")
    (repo / "data_static/teams.csv").write_bytes(b"league,code\nnfl,LAR\n")
    assert history_bad(repo) == [
        f"data_static/teams.csv: no longer a byte prefix of its version in {head(repo, 'HEAD')[:12]}"
    ]


def addendum_attack(repo: Path) -> None:
    """Pin an addendum in a second commit, then flip a bit in it and rewrite its manifest line."""
    write(repo, {"prereg/q9.md": TEXT}, [("prereg/q9.md", TEXT)])
    git(repo, "init", "-q")
    commit_all(repo, "freeze")
    write(
        repo, {"prereg/q9.md": TEXT + ADDENDUM}, [("prereg/q9.md", TEXT), ("prereg/q9.md", TEXT + ADDENDUM)]
    )
    commit_all(repo, "addendum")
    flipped = TEXT + ADDENDUM.replace(b"Addendum", b"Addendun")
    write(repo, {"prereg/q9.md": flipped}, [("prereg/q9.md", TEXT), ("prereg/q9.md", flipped)])


def test_history_flags_rewritten_manifest_line(repo: Path) -> None:
    addendum_attack(repo)
    assert manifest_bad(repo) == []  # the manifest alone is fooled
    bad = history_bad(repo)
    assert any(b.startswith("prereg/frozen-manifest.tsv: no longer") for b in bad)
    assert any(b.startswith("prereg/q9.md: no longer") for b in bad)


def test_main_fails_in_full_repo_through_history(repo: Path) -> None:
    addendum_attack(repo)
    assert chk.main([]) == 1


def test_coverage_is_recursive(repo: Path) -> None:
    write(repo, {"prereg/q9.md": TEXT, "prereg/sub/q5.md": OTHER}, [("prereg/q9.md", TEXT)])
    assert manifest_bad(repo) == ["prereg/sub/q5.md: frozen file not in the manifest"]


# ---- refs layer ----


def head(repo: Path, ref: str) -> str:
    return subprocess.run(
        ["git", "rev-parse", ref], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_refs_flag_edit_against_remote_ref(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    remote = tmp_path_factory.mktemp("remote")
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True, capture_output=True)
    write(repo, {"prereg/q9.md": TEXT}, [("prereg/q9.md", TEXT)])
    git(repo, "init", "-q", "-b", "main")
    commit_all(repo, "a")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")
    bad: list[str] = []
    assert chk.check_refs(bad, None) == 2 and bad == []
    (repo / "prereg/q9.md").write_bytes(b"edited\n")
    bad = []
    chk.check_refs(bad, None)
    assert bad == ["prereg/q9.md: no longer a byte prefix of origin/main:prereg/q9.md"]
    bad = []
    chk.check_refs(bad, "origin/main")
    assert len(bad) == 1
    (repo / "prereg/q9.md").unlink()
    bad = []
    chk.check_refs(bad, None)
    assert bad == ["prereg/q9.md: deleted (frozen on origin/main)"]


# ---- the repository itself ----


def test_repo_manifest_pins_every_frozen_file_at_full_length() -> None:
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        bad: list[str] = []
        assert chk.check_manifest(bad) > 0
        assert bad == []
    finally:
        os.chdir(cwd)
