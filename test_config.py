import logging

import pytest

import config
import db


def test_validate_overrides_rejects_malformed_nested_settings():
    with pytest.raises(ValueError, match="keywords"):
        config.validate_overrides({
            "client_subcategories": {
                "Documentation/Manuals": {"keywords": "manual"},
            },
        })


def test_default_settings_pass_validation():
    config.validate_overrides(config._DEFAULTS)


def test_sweep_schedule_is_disabled_by_default_but_saved_setting_is_preserved(monkeypatch):
    monkeypatch.setattr(config, "SWEEP_CRON", config.SWEEP_CRON)
    monkeypatch.setattr(config, "_load_json_config", lambda: {})
    monkeypatch.setattr(db, "get_all_settings", lambda: {})

    config.load_overrides()
    assert config.SWEEP_CRON == ""

    monkeypatch.setattr(db, "get_all_settings", lambda: {"sweep_cron": "0 2 * * *"})
    config.load_overrides()
    assert config.SWEEP_CRON == "0 2 * * *"


def test_load_overrides_skips_invalid_database_settings(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(config, "CONFIG_JSON", tmp_path / "missing-config.json")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "settings.db")
    db.init_db()
    db.save_setting("client_projects", {"AKSS": "not-an-object"})

    with caplog.at_level(logging.WARNING, logger="fileSorter"):
        config.load_overrides()

    assert config.CLIENT_PROJECTS == {}
    assert "Database settings are invalid, skipping" in caplog.text


def test_load_overrides_skips_invalid_json_configuration(tmp_path, monkeypatch, caplog):
    config_path = tmp_path / "config.json"
    config_path.write_text('{"categories": {"Documents": "not-a-list"}}', encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_JSON", config_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "settings.db")
    db.init_db()

    with caplog.at_level(logging.WARNING, logger="fileSorter"):
        config.load_overrides()

    assert config.CATEGORIES["Documents/PDFs"] == {".pdf"}
    assert "config.json has invalid settings" in caplog.text
