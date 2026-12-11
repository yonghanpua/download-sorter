import json

import pytest

import config
import dashboard
import db
from sorter import dry_run, sort_file


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in (
        "DOWNLOADS_FOLDER", "DEBOUNCE_SECONDS", "NOTIFICATIONS_ENABLED", "SWEEP_CRON",
        "WATCHED_FOLDERS", "CATEGORIES", "CATEGORY_REGEX_RULES", "CLIENTS", "CLIENT_PROJECTS", "CLIENT_PROJECT_REGEX",
        "CLIENT_SUBCATEGORIES", "IGNORE_LIST", "REGEX_RULES", "EXTENSION_MAP",
        "CLIENT_KEYWORD_MAP", "CLIENT_EXTENSION_MAP", "CLIENT_PROJECT_MAP", "CLIENT_FOLDER_ORDER",
        "CLIENT_FOLDER_DEPTH", "CLIENT_NESTED_FOLDER_ORDER",
    ):
        monkeypatch.setattr(config, name, getattr(config, name))
    monkeypatch.setattr(config, "CONFIG_JSON", tmp_path / "missing-config.json")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "dashboard.db")
    db.init_db()
    config.load_overrides()
    monkeypatch.setitem(dashboard.app.config, "TESTING", True)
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


def test_linked_regex_routes_client_and_survives_reload_and_export(client, tmp_path):
    pattern = r"(?i)^P\d{2}[A-Z]{3}\d+_SG-[a-z]\.(docx|xlsx|pdf)$"
    subcategory = "01. Commercial/Proposals"
    settings = {
        "clients": {"CCC - COKE": ["CCC"]},
        "regex_rules": {pattern: "Other"},
        "client_subcategories": {
            subcategory: {"keywords": ["proposal"], "regex_rules": [pattern]},
            "01. Commercial/Invoices": {"keywords": ["invoice"], "extensions": [".xlsx"]},
        },
    }

    response = client.post("/api/settings", json=settings)
    assert response.status_code == 200
    config.load_overrides()
    assert client.get("/api/settings").get_json()["client_subcategories"][subcategory]["regex_rules"] == [pattern]

    exported = tmp_path / "export.json"
    config.export_json_config(exported)
    assert json.loads(exported.read_text(encoding="utf-8"))["client_subcategories"][subcategory]["regex_rules"] == [pattern]
    for filename in ("P26CCC17_SG-a.docx", "P26CCC17_SG-a.xlsx", "P26CCC28_SG-b.pdf"):
        preview = client.post("/api/test-sort", json={"filename": filename}).get_json()
        assert preview["destination"] == "CCC - COKE\\01. Commercial/Proposals"
        assert "regex" in str(preview["steps"]).lower()
        assert dry_run(filename)["dest"] == "CCC - COKE/01. Commercial/Proposals"

    filename = "P26CCC17_SG-a.xlsx"
    source = tmp_path / filename
    source.write_text("proposal")
    assert sort_file(source, tmp_path) == tmp_path / "CCC - COKE" / "01. Commercial" / "Proposals" / filename
    assert dry_run(filename, {"regex_rules": False})["dest"] == "CCC - COKE/01. Commercial/Invoices"
    assert dry_run("P26CCC17_invoice.xlsx")["dest"] == "CCC - COKE/01. Commercial/Invoices"


def test_project_regex_routes_without_client_keyword_and_persists(client, tmp_path):
    pattern = r"(?i)^CreateInterimViews\.sql$"
    links = {"Client": {"Project": [pattern]}}
    response = client.post("/api/settings", json={
        "clients": {"Client": ["CCC"]},
        "client_projects": {"Client": {"Project": ["P123"]}},
        "client_project_regex": links,
        "client_subcategories": {"Development/SQL/Views": {"keywords": ["views"]}},
        "regex_rules": {pattern: "Other"},
    })
    assert response.status_code == 200
    config.load_overrides()
    assert client.get("/api/settings").get_json()["client_project_regex"] == links
    exported = tmp_path / "export.json"
    config.export_json_config(exported)
    assert json.loads(exported.read_text(encoding="utf-8"))["client_project_regex"] == links
    filename = "CreateInterimViews.sql"
    expected = "Client/Project/Development/SQL/Views"
    assert dry_run(filename)["dest"] == expected
    preview = client.post("/api/test-sort", json={"filename": filename}).get_json()
    assert preview["destination"] == "Client\\Project\\Development/SQL/Views"
    assert "regex" in str(preview["steps"]).lower()
    source = tmp_path / filename
    source.write_text("test")
    assert sort_file(source, tmp_path) == tmp_path / expected / filename
    assert dry_run("CCC_P123_views.sql")["dest"] == expected
    assert dry_run(filename, {"regex_rules": False})["rule"] != "Client Match"
    assert dry_run(filename, {"client_match": False})["dest"] == "Other"
    assert client.post("/api/profiles/create", json={"name": "Copy"}).status_code == 200
    assert client.post("/api/settings", json={"client_project_regex": {}}).status_code == 200
    assert client.post("/api/profiles/switch", json={"name": "Copy"}).status_code == 200
    assert client.get("/api/settings").get_json()["client_project_regex"] == links


def test_matching_only_regex_routes_through_links_and_survives_reload(client, tmp_path):
    pattern = r"(?i)^metalbox.*\.sql$"
    settings = {
        "clients": {"Client": ["CCC"]},
        "client_projects": {"Client": {"Project": []}},
        "client_project_regex": {"Client": {"Project": [pattern]}},
        "client_subcategories": {"Development/SQL": {"regex_rules": [pattern]}},
        "regex_rules": {pattern: ""},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    config.load_overrides()
    assert client.get("/api/settings").get_json()["regex_rules"] == {pattern: ""}
    exported = tmp_path / "export.json"
    config.export_json_config(exported)
    assert json.loads(exported.read_text(encoding="utf-8"))["regex_rules"] == {pattern: ""}
    preview = client.post("/api/test-sort", json={"filename": "Metalbox.sql"}).get_json()
    assert preview["destination"] == "Client\\Project\\Development/SQL"
    source = tmp_path / "Metalbox.sql"
    source.write_text("test")
    assert sort_file(source, tmp_path) == tmp_path / "Client" / "Project" / "Development" / "SQL" / source.name


def test_matching_only_regex_allows_later_standalone_and_extension_fallback(client, tmp_path):
    assert client.post("/api/settings", json={
        "clients": {},
        "regex_rules": {"^report": "", "report.*": "Reports"},
        "categories": {"Documents": [".pdf"]},
    }).status_code == 200
    assert dry_run("report.pdf")["dest"] == "Reports"
    assert client.post("/api/test-sort", json={"filename": "report.pdf"}).get_json()["destination"] == "Reports"
    assert client.post("/api/settings", json={"regex_rules": {"^report": ""}}).status_code == 200
    assert dry_run("report.pdf")["dest"] == "Documents"
    assert dry_run("report.unknown")["skipped"]
    source = tmp_path / "report.unknown"
    source.write_text("test")
    assert sort_file(source, tmp_path) is None
    assert source.exists()
    assert client.post("/api/settings", json={"regex_rules": {"^report": "   "}}).status_code == 400


def test_category_regex_routes_and_survives_reload_export_and_profile(client, tmp_path):
    pattern = r"(?i)^view_"
    links = {"Code/Views": [pattern]}
    settings = {
        "clients": {},
        "categories": {"Code/Views": [], "Documents": [".pdf"]},
        "regex_rules": {pattern: ""},
        "category_regex_rules": links,
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    config.load_overrides()
    assert client.get("/api/settings").get_json()["category_regex_rules"] == links
    export = tmp_path / "export.json"
    config.export_json_config(export)
    assert json.loads(export.read_text(encoding="utf-8"))["category_regex_rules"] == links
    assert dry_run("view_report.pdf")["dest"] == "Code/Views"
    preview = client.post("/api/test-sort", json={"filename": "view_report.pdf"}).get_json()
    assert preview["destination"] == "Code/Views"
    assert "regex" in preview["reason"].lower()
    source = tmp_path / "view_report.pdf"
    source.write_text("test")
    assert sort_file(source, tmp_path) == tmp_path / "Code" / "Views" / source.name
    assert dry_run("view_report.pdf", {"regex_rules": False})["dest"] == "Documents"
    assert dry_run("view_report.pdf", {"extension_categories": False})["skipped"]
    assert dry_run("other.pdf")["dest"] == "Documents"

    assert client.post("/api/profiles/create", json={"name": "Copy"}).status_code == 200
    assert client.post("/api/settings", json={"category_regex_rules": {}}).status_code == 200
    assert client.post("/api/profiles/switch", json={"name": "Copy"}).status_code == 200
    assert client.get("/api/settings").get_json()["category_regex_rules"] == links


def test_category_regex_priority_and_client_subcategory_inheritance(client):
    settings = {
        "clients": {"Client": ["CCC"]},
        "categories": {"Views": [], "Other": [".sql"]},
        "regex_rules": {"view": "", "^view": "Standalone", "direct": ""},
        "category_regex_rules": {"Views": ["view"]},
        "client_subcategories": {
            "Direct": {"regex_rules": ["direct"]},
            "Client Views": {"categories": ["Views"]},
            "SQL": {"categories": ["Other"]},
        },
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert dry_run("view.sql")["dest"] == "Standalone"
    assert dry_run("myview.sql")["dest"] == "Views"
    assert dry_run("CCC_view.sql")["dest"] == "Client/Client Views"
    assert dry_run("CCC_direct_view.sql")["dest"] == "Client/Direct"
    assert dry_run("CCC_view.sql", {"regex_rules": False})["dest"] == "Client/SQL"
    preview = client.post("/api/test-sort", json={"filename": "CCC_view.sql"}).get_json()
    assert preview["destination"] == "Client\\Client Views"
    assert "category regex" in str(preview["steps"]).lower()


def test_category_regex_uses_regex_rule_order(client):
    settings = {
        "clients": {},
        "categories": {"First": [], "Second": []},
        "regex_rules": {"z.*": "", ".*": ""},
        "category_regex_rules": {"First": ["z.*"], "Second": [".*"]},
    }
    assert client.post("/api/settings", data=json.dumps(settings), content_type="application/json").status_code == 200
    config.load_overrides()
    assert dry_run("zebra.unknown")["dest"] == "First"
    assert dry_run("other.unknown")["dest"] == "Second"
    assert client.post("/api/test-sort", json={"filename": "zebra.unknown"}).get_json()["destination"] == "First"


def test_category_regex_references_validated_on_save_reset_and_profile(client):
    settings = {
        "categories": {"Views": [], "SQL": []},
        "regex_rules": {"view": ""},
        "category_regex_rules": {"Views": ["view"]},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert client.post("/api/settings", json={"regex_rules": {}}).status_code == 400
    assert client.post("/api/settings", json={"categories": {"SQL": []}}).status_code == 400
    assert client.post("/api/settings", json={"category_regex_rules": {"Views": ["missing"]}}).status_code == 400
    assert client.post("/api/settings", json={"category_regex_rules": {"Views": ["view"], "SQL": ["view"]}}).status_code == 400
    assert client.post("/api/settings/reset", json={"key": "regex_rules"}).status_code == 400
    db.save_profile("Bad category link", {
        "categories": {"SQL": []}, "regex_rules": {"view": ""},
        "category_regex_rules": {"Views": ["view"]},
    })
    assert client.post("/api/profiles/switch", json={"name": "Bad category link"}).status_code == 400
    assert client.get("/api/settings").get_json()["category_regex_rules"] == settings["category_regex_rules"]


def test_project_regex_ambiguous_and_conflicting_matches_are_skipped(client, tmp_path, caplog):
    pattern = r"(?i)^shared.*\.sql$"
    settings = {
        "clients": {"One": ["ONE"], "Two": ["TWO"]},
        "client_projects": {"One": {"Alpha": ["ALPHA"], "Beta": ["BETA"]}, "Two": {"Gamma": []}},
        "client_project_regex": {"One": {"Alpha": [pattern]}, "Two": {"Gamma": [pattern]}},
        "regex_rules": {pattern: "Other"},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    source = tmp_path / "shared.sql"
    source.write_text("test")
    assert "Ambiguous" in dry_run(source.name)["reason"]
    assert client.post("/api/test-sort", json={"filename": source.name}).get_json()["outcome"] == "skip"
    assert sort_file(source, tmp_path) is None
    assert source.exists()
    assert "Ambiguous" in caplog.text

    assert client.post("/api/settings", json={"client_project_regex": {"One": {"Alpha": [pattern]}}}).status_code == 200
    assert "conflicts" in dry_run("shared_TWO.sql")["reason"]
    assert "conflicts" in dry_run("shared_ONE_BETA.sql")["reason"]
    assert dry_run("shared_ONE_ALPHA.sql")["dest"].startswith("One/Alpha/")
    assert client.post("/api/settings", json={
        "regex_rules": {pattern: "Other", "shared": "Other"},
        "client_project_regex": {"One": {"Alpha": [pattern, "shared"]}},
    }).status_code == 200
    assert dry_run("shared.sql")["dest"].startswith("One/Alpha/")


def test_project_regex_references_validated_for_save_reset_and_profile(client):
    pattern = "abc"
    assert client.post("/api/settings", json={
        "clients": {"Client": ["C"]}, "client_projects": {"Client": {"Project": []}},
        "regex_rules": {pattern: "Other"}, "client_project_regex": {"Client": {"Project": [pattern]}},
    }).status_code == 200
    assert client.post("/api/settings", json={"regex_rules": {}}).status_code == 400
    assert client.post("/api/settings", json={"client_projects": {}}).status_code == 400
    assert client.post("/api/settings/reset", json={"key": "regex_rules"}).status_code == 400
    db.save_profile("Bad", {"client_project_regex": {"Missing": {"Project": [pattern]}}})
    assert client.post("/api/profiles/switch", json={"name": "Bad"}).status_code == 400


def test_client_keyword_has_priority_over_linked_regex(client):
    response = client.post("/api/settings", json={
        "clients": {"Client": ["CCC"]},
        "regex_rules": {"(?i)invoice": "Other"},
        "client_subcategories": {
            "Proposals": {"regex_rules": ["(?i)invoice"]},
            "Invoices": {"keywords": ["invoice"]},
        },
    })
    assert response.status_code == 200
    preview = client.post("/api/test-sort", json={"filename": "CCC_invoice.pdf"}).get_json()
    assert preview["destination"] == "Client\\Invoices"


def test_regex_priority_and_linked_pattern_survive_edit_and_reload(client):
    settings = {
        "clients": {"Client": ["CCC"]},
        "regex_rules": {"z.*": "First", ".*": "Fallback"},
        "client_subcategories": {"Proposals": {"regex_rules": ["z.*"]}},
    }
    assert client.post("/api/settings", data=json.dumps(settings), content_type="application/json").status_code == 200
    assert client.get("/api/settings").get_json()["regex_rule_priority"] == ["z.*", ".*"]
    edited = {
        "regex_rules": {"z.+": "Updated", ".*": "Fallback"},
        "client_subcategories": {"Proposals": {"regex_rules": ["z.+"]}},
    }
    assert client.post("/api/settings", data=json.dumps(edited), content_type="application/json").status_code == 200
    config.load_overrides()
    result = client.get("/api/settings").get_json()
    assert result["regex_rule_priority"] == ["z.+", ".*"]
    assert result["client_subcategories"]["Proposals"]["regex_rules"] == ["z.+"]
    assert dry_run("zebra.sql")["dest"] == "Updated"
    assert dry_run("CCC_zebra.sql")["dest"] == "Client/Proposals"


def test_settings_api_rejects_missing_linked_regex(client):
    response = client.post("/api/settings", json={
        "client_subcategories": {"Proposals": {"regex_rules": ["missing"]}},
        "regex_rules": {},
    })
    assert response.status_code == 400
    assert db.get_setting("client_subcategories") is None


def test_settings_api_rejects_deleting_linked_regex(client):
    settings = {
        "client_subcategories": {"Proposals": {"regex_rules": ["proposal"]}},
        "regex_rules": {"proposal": "Other"},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    response = client.post("/api/settings", json={"regex_rules": {}})
    assert response.status_code == 400
    assert db.get_setting("regex_rules") == settings["regex_rules"]


def test_reset_rejects_removing_linked_regex(client):
    settings = {
        "client_subcategories": {"Proposals": {"regex_rules": ["proposal"]}},
        "regex_rules": {"proposal": "Other"},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    response = client.post("/api/settings/reset", json={"key": "regex_rules"})
    assert response.status_code == 400
    assert db.get_setting("regex_rules") == settings["regex_rules"]


def test_profile_switch_rejects_missing_linked_regex(client):
    db.save_setting("notifications_enabled", False)
    db.save_profile("Bad link", {
        "client_subcategories": {"Proposals": {"regex_rules": ["missing"]}},
        "regex_rules": {},
    })
    response = client.post("/api/profiles/switch", json={"name": "Bad link"})
    assert response.status_code == 400
    assert db.get_setting("notifications_enabled") is False


def test_client_folder_order_numbers_destinations_without_renaming_existing_files(client, tmp_path):
    settings = {
        "clients": {"Client": ["CCC"]},
        "client_subcategories": {
            "01. Commercial/Proposals": {"keywords": ["proposal"]},
            "02. Design/Drawings": {"keywords": ["drawing"]},
        },
        "client_folder_order": ["02. Design", "01. Commercial"],
    }
    old_dir = tmp_path / "Client" / "01. Commercial" / "Proposals"
    old_dir.mkdir(parents=True)
    (old_dir / "old.txt").write_text("existing")

    assert client.post("/api/settings", json=settings).status_code == 200
    config.load_overrides()
    assert client.get("/api/settings").get_json()["client_folder_order"] == settings["client_folder_order"]
    filename = "CCC_proposal.pdf"
    assert dry_run(filename)["dest"] == "Client/02. Commercial/Proposals"
    preview = client.post("/api/test-sort", json={"filename": filename}).get_json()
    assert preview["destination"] == "Client\\02. Commercial/Proposals"
    assert "02. Commercial/Proposals" in str(preview["steps"])
    exported = tmp_path / "export.json"
    config.export_json_config(exported)
    assert json.loads(exported.read_text(encoding="utf-8"))["client_folder_order"] == settings["client_folder_order"]
    source = tmp_path / filename
    source.write_text("new")
    assert sort_file(source, tmp_path) == tmp_path / "Client" / "02. Commercial" / "Proposals" / filename
    assert (old_dir / "old.txt").read_text() == "existing"


def test_client_folder_order_rejects_duplicate_numberless_names(client):
    response = client.post("/api/settings", json={
        "client_subcategories": {
            "01. Commercial/Proposals": {},
            "02. Commercial/Invoices": {},
        },
        "client_folder_order": ["01. Commercial", "02. Commercial"],
    })
    assert response.status_code == 400


def test_client_folder_order_rejects_incomplete_order(client):
    response = client.post("/api/settings", json={
        "client_subcategories": {"Commercial/Proposals": {}, "Design/Drawings": {}},
        "client_folder_order": ["Commercial"],
    })
    assert response.status_code == 400
    assert db.get_setting("client_folder_order") is None


def test_client_folder_order_preserves_matching_priority_and_can_be_disabled(client):
    settings = {
        "clients": {"Client": ["CCC"]},
        "client_subcategories": {
            "Alpha/First": {"keywords": ["shared"]},
            "Zeta/Second": {"keywords": ["shared"]},
        },
        "client_folder_order": ["Alpha", "Zeta"],
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert dry_run("CCC_shared.pdf")["dest"] == "Client/02. Zeta/Second"
    assert client.post("/api/settings", json={"client_folder_order": ["Zeta", "Alpha"]}).status_code == 200
    assert dry_run("CCC_shared.pdf")["dest"] == "Client/01. Zeta/Second"
    assert client.post("/api/settings", json={"client_folder_order": []}).status_code == 200
    assert dry_run("CCC_shared.pdf")["dest"] == "Client/Zeta/Second"


def test_settings_api_exposes_original_subcategory_priority(client):
    settings = {
        "client_subcategories": {"Zeta/Second": {}, "Alpha/First": {}},
    }
    response = client.post("/api/settings", data=json.dumps(settings), content_type="application/json")
    assert response.status_code == 200
    assert client.get("/api/settings").get_json()["client_subcategory_priority"] == ["Zeta/Second", "Alpha/First"]


def test_settings_api_exposes_original_project_priority(client):
    settings = {"client_projects": {"Client": {"Zeta": ["z"], "Alpha": ["a"]}}}
    response = client.post("/api/settings", data=json.dumps(settings), content_type="application/json")
    assert response.status_code == 200
    assert client.get("/api/settings").get_json()["client_project_priority"] == {"Client": ["Zeta", "Alpha"]}


def test_client_folder_order_switches_with_profiles_and_resets(client):
    settings = {
        "client_subcategories": {"Commercial/Proposals": {}, "Design/Drawings": {}},
        "client_folder_order": ["Design", "Commercial"],
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert client.post("/api/profiles/create", json={"name": "Numbered"}).status_code == 200
    assert client.post("/api/settings", json={"client_folder_order": []}).status_code == 200
    assert client.post("/api/profiles/switch", json={"name": "Numbered"}).status_code == 200
    assert config.CLIENT_FOLDER_ORDER == ["Design", "Commercial"]
    assert client.post("/api/settings/reset", json={"key": "client_folder_order"}).status_code == 200
    assert config.CLIENT_FOLDER_ORDER == []


def test_nested_folder_numbering_respects_depth_and_sibling_orders(client, tmp_path):
    settings = {
        "clients": {"Client": ["CCC"]},
        "client_subcategories": {
            "Commercial/Proposals/Draft/First": {"keywords": ["draft"]},
            "Commercial/Proposals/Final/First": {"keywords": ["final"]},
            "Commercial/Invoices": {"keywords": ["invoice"]},
            "Design/Drawings": {"keywords": ["drawing"]},
        },
        "client_folder_order": ["Design", "Commercial"],
        "client_folder_depth": 3,
        "client_nested_folder_order": {
            "Commercial": ["Proposals", "Invoices"],
            "Commercial/Proposals": ["Final", "Draft"],
        },
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    config.load_overrides()
    filename = "CCC_draft.pdf"
    expected = "Client/02. Commercial/01. Proposals/02. Draft/First"
    assert dry_run(filename)["dest"] == expected
    assert client.post("/api/test-sort", json={"filename": filename}).get_json()["destination"] == expected.replace("/", "\\", 1)
    source = tmp_path / filename
    source.write_text("draft")
    assert sort_file(source, tmp_path) == tmp_path.joinpath(*expected.split("/"), filename)
    exported = tmp_path / "export.json"
    config.export_json_config(exported)
    data = json.loads(exported.read_text(encoding="utf-8"))
    assert data["client_folder_depth"] == 3
    assert data["client_nested_folder_order"] == settings["client_nested_folder_order"]
    assert client.post("/api/settings", json={"client_folder_depth": 2}).status_code == 200
    assert dry_run(filename)["dest"] == "Client/02. Commercial/01. Proposals/Draft/First"
    assert client.post("/api/settings", json={"client_folder_order": []}).status_code == 200
    assert dry_run(filename)["dest"] == "Client/Commercial/Proposals/Draft/First"


@pytest.mark.parametrize("depth", [0, -1, True, 1.5, "2", None])
def test_nested_numbering_rejects_invalid_depth(client, depth):
    assert client.post("/api/settings", json={"client_folder_depth": depth}).status_code == 400


def test_nested_numbering_rejects_collisions_only_at_numbered_levels(client):
    settings = {
        "client_subcategories": {"Commercial/01. Proposals": {}, "Commercial/02. Proposals": {}},
        "client_folder_order": ["Commercial"],
        "client_folder_depth": 1,
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert client.post("/api/settings", json={"client_folder_depth": 2}).status_code == 400
    assert config.CLIENT_FOLDER_DEPTH == 1


def test_nested_order_rejects_unknown_or_duplicate_children(client):
    settings = {
        "client_subcategories": {"Commercial/Proposals": {}, "Commercial/Invoices": {}},
        "client_folder_order": ["Commercial"],
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    for order in ({"Commercial": ["Missing"]}, {"Commercial": ["Invoices", "Invoices"]}, {"Missing": []}):
        assert client.post("/api/settings", json={"client_nested_folder_order": order}).status_code == 400


def test_nested_reordering_does_not_change_rule_matching_priority(client):
    settings = {
        "clients": {"Client": ["CCC"]},
        "client_subcategories": {
            "Commercial/Invoices": {"keywords": ["shared"]},
            "Commercial/Proposals": {"keywords": ["shared"]},
        },
        "client_folder_order": ["Commercial"],
        "client_folder_depth": 2,
        "client_nested_folder_order": {"Commercial": ["Invoices", "Proposals"]},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert dry_run("CCC_shared.pdf")["dest"] == "Client/01. Commercial/02. Proposals"
    assert client.post("/api/settings", json={
        "client_nested_folder_order": {"Commercial": ["Proposals", "Invoices"]},
    }).status_code == 200
    assert dry_run("CCC_shared.pdf")["dest"] == "Client/01. Commercial/01. Proposals"


def test_nested_folder_settings_switch_profiles_and_reset(client):
    settings = {
        "client_subcategories": {"Commercial/Invoices": {}, "Commercial/Proposals": {}},
        "client_folder_order": ["Commercial"],
        "client_folder_depth": 2,
        "client_nested_folder_order": {"Commercial": ["Proposals", "Invoices"]},
    }
    assert client.post("/api/settings", json=settings).status_code == 200
    assert client.post("/api/profiles/create", json={"name": "Nested"}).status_code == 200
    assert client.post("/api/settings", json={"client_folder_depth": 1, "client_nested_folder_order": {}}).status_code == 200
    assert client.post("/api/profiles/switch", json={"name": "Nested"}).status_code == 200
    assert config.CLIENT_FOLDER_DEPTH == 2
    assert config.CLIENT_NESTED_FOLDER_ORDER == {"Commercial": ["Proposals", "Invoices"]}
    assert client.post("/api/settings/reset", json={"key": "client_folder_depth"}).status_code == 200
    assert config.CLIENT_FOLDER_DEPTH == 1
