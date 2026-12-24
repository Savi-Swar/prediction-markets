"""Every test runs with the GIT_* variables removed.

Inside a git hook (pre-push runs the test suite) GIT_DIR and friends point at the real
repository, so a test that runs `git init` or `git commit` in a temp folder would act on the
real repo instead (it set core.bare=true in the shared config twice on 2026-12-24).
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _no_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in list(os.environ):
        if k.startswith("GIT_"):
            monkeypatch.delenv(k)
