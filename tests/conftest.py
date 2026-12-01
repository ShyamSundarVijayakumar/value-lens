"""Every test gets its own empty cache and data folders.

So running the tests never touches your real .cache/ (downloaded data and the
data-source health log) or data/ (your own files).
"""

import pytest

from value_lens import config


@pytest.fixture(autouse=True)
def _private_folders(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
