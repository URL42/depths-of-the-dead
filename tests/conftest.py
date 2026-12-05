"""Every test runs with HOME pointed at its own temp folder, so nothing a
test does can ever reach your real score, settings, save or recap files."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
