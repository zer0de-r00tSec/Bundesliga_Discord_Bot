"""Gemeinsame Test-Einstellungen."""
import pytest

from app import sprueche
from app.config import Settings, settings

# Feste Test-Werte statt der echten .env (sonst landen z.B. echte Channel-IDs in den Tests)
_TEST_SETTINGS = dict(
    _env_file=None,
    discord_bot_token="test", discord_guild_id=1, discord_ticker_channel_id=100,
    mariadb_user="test", mariadb_password="test",
)


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    """Jeder Test startet mit den Standardwerten aus app/config.py, unabhängig von der lokalen .env."""
    defaults = Settings(**_TEST_SETTINGS)
    for name in Settings.model_fields:
        monkeypatch.setattr(settings, name, getattr(defaults, name))
    yield


@pytest.fixture(autouse=True)
def sprueche_state(tmp_path, monkeypatch):
    """Sprüche-Verlauf pro Test in einem Temp-Ordner (nicht im Projekt)."""
    monkeypatch.setattr(sprueche, "STATE_FILE", tmp_path / "sprueche_verlauf.json")
    monkeypatch.setattr(sprueche, "_state", None)
    yield
