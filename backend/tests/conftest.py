"""Shared pytest isolation fixtures preventing tests from touching persistent local data."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_localappdata_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Redirect LOCALAPPDATA per test so tests never touch persistent runtime data."""
    isolated_appdata: Path = tmp_path_factory.mktemp("appdata")
    monkeypatch.setenv("LOCALAPPDATA", str(isolated_appdata))
