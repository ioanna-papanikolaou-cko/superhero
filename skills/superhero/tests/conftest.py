import os

# config.py reads these at import: keep the tests off `gh` and personal values.
os.environ.setdefault("SUPERHERO_GITHUB_LOGIN", "test-superhero")
os.environ.setdefault("SUPERHERO_SPACELIFT_PROFILE", "test-profile")

import pytest  # noqa: E402

import prs


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch, tmp_path):
    """Keep every test away from the real ~/.cache/superhero and from values a
    previous test left in the in-process memo."""
    monkeypatch.setenv("SUPERHERO_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("SUPERHERO_REFRESH_REPOS", raising=False)
    prs._REQUIRED.clear()
