"""Gemeinsame Test-Einstellungen."""
import pytest

from app import sprueche


@pytest.fixture(autouse=True)
def sprueche_state(tmp_path, monkeypatch):
    """Sprüche-Verlauf pro Test in einem Temp-Ordner (nicht im Projekt)."""
    monkeypatch.setattr(sprueche, "STATE_FILE", tmp_path / "sprueche_verlauf.json")
    monkeypatch.setattr(sprueche, "_state", None)
    yield
