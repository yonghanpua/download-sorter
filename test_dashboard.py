import pytest

import config
import dashboard
import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_JSON", tmp_path / "missing-config.json")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "dashboard.db")
    db.init_db()
    config.load_overrides()
    dashboard.app.config["TESTING"] = True
    return dashboard.app.test_client()


def test_settings_api_rejects_malformed_nested_settings(client, tmp_path):
    response = client.post(
        "/api/settings",
        json={"client_subcategories": {"Manuals": {"keywords": "manual"}}},
    )

    assert response.status_code == 400
    assert db.get_setting("client_subcategories") is None


def test_history_api_rejects_non_integer_pagination(client):
    response = client.get("/api/history?page=invalid")

    assert response.status_code == 400


def test_undo_selected_rejects_non_integer_ids(client):
    response = client.post("/api/undo-selected", json={"ids": [True]})

    assert response.status_code == 400


def test_duplicate_delete_rejects_non_string_paths(client):
    response = client.post("/api/duplicates/delete", json={"paths": [123]})

    assert response.status_code == 400


def test_switching_to_missing_profile_preserves_current_settings(client):
    db.save_setting("notifications_enabled", False)

    response = client.post("/api/profiles/switch", json={"name": "Missing"})

    assert response.status_code == 404
    assert db.get_setting("notifications_enabled") is False


def test_switching_to_invalid_profile_preserves_current_settings(client):
    db.save_setting("notifications_enabled", False)
    db.save_profile("Bad", {"categories": {"Documents": "not-a-list"}})

    response = client.post("/api/profiles/switch", json={"name": "Bad"})

    assert response.status_code == 400
    assert db.get_setting("notifications_enabled") is False
