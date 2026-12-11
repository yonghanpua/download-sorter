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
