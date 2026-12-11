from concurrent.futures import ThreadPoolExecutor

import pytest

import config
import db
import sorter
from sorter import (
    get_category,
    get_client,
    get_client_project,
    get_client_subcategory,
    get_regex_category,
    is_ignored,
    is_temp_file,
    resolve_duplicate,
    sort_file,
    sweep,
    dry_run,
    find_duplicates,
    undo,
    undo_selected,
)


@pytest.fixture(autouse=True)
def _temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()


# --- is_ignored ---

class TestIsIgnored:
    def test_exact_match(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["desktop.ini"])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/desktop.ini")) is True

    def test_glob_wildcard(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["*.bak"])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/data.bak")) is True

    def test_prefix_wildcard(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["temp_*"])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/temp_notes.txt")) is True

    def test_case_insensitive(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["Thumbs.db"])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/thumbs.db")) is True

    def test_no_match(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["desktop.ini"])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/report.pdf")) is False

    def test_empty_list(self, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", [])
        from pathlib import Path
        assert is_ignored(Path("C:/Downloads/anything.txt")) is False

    def test_sort_file_skips_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "IGNORE_LIST", ["desktop.ini"])
        f = tmp_path / "desktop.ini"
        f.write_text("test")
        assert sort_file(f, tmp_path) is None
        assert f.exists()


# --- get_regex_category ---

class TestGetRegexCategory:
    def test_matches_pattern(self, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {r"^INV-\d+": "Invoices"})
        from pathlib import Path
        assert get_regex_category(Path("C:/Downloads/INV-2024-001.pdf")) == "Invoices"

    def test_no_match(self, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {r"^INV-\d+": "Invoices"})
        from pathlib import Path
        assert get_regex_category(Path("C:/Downloads/report.pdf")) is None

    def test_empty_rules(self, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {})
        from pathlib import Path
        assert get_regex_category(Path("C:/Downloads/anything.pdf")) is None

    def test_case_insensitive_flag_in_pattern(self, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {r"(?i)screenshot": "Screenshots"})
        from pathlib import Path
        assert get_regex_category(Path("C:/Downloads/Screenshot_2024.png")) == "Screenshots"

    def test_sort_file_uses_regex(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {r"^INV-\d+": "Invoices"})
        f = tmp_path / "INV-2024-001.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "Invoices" / "INV-2024-001.pdf"
        assert result.exists()

    def test_client_takes_priority_over_regex(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {r"report": "Reports"})
        f = tmp_path / "AKSS_report.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert "AKSS" in str(result)


# --- is_temp_file ---

class TestIsTempFile:
    def test_crdownload(self, tmp_path):
        assert is_temp_file(tmp_path / "file.crdownload") is True

    def test_part(self, tmp_path):
        assert is_temp_file(tmp_path / "file.part") is True

    def test_tmp(self, tmp_path):
        assert is_temp_file(tmp_path / "file.tmp") is True

    def test_normal_file(self, tmp_path):
        assert is_temp_file(tmp_path / "file.pdf") is False

    def test_case_insensitive(self, tmp_path):
        assert is_temp_file(tmp_path / "file.CRDOWNLOAD") is True


# --- get_category ---

class TestGetCategory:
    def test_pdf_is_documents(self, tmp_path):
        assert get_category(tmp_path / "file.pdf") == "Documents/PDFs"

    def test_jpg_is_images(self, tmp_path):
        assert get_category(tmp_path / "file.jpg") == "Images/Photos"

    def test_mp4_is_media(self, tmp_path):
        assert get_category(tmp_path / "file.mp4") == "Media/Video"

    def test_zip_is_archives(self, tmp_path):
        assert get_category(tmp_path / "file.zip") == "Archives"

    def test_exe_is_installers(self, tmp_path):
        assert get_category(tmp_path / "file.exe") == "Installers"

    def test_py_is_code(self, tmp_path):
        assert get_category(tmp_path / "file.py") == "Code/Scripts"

    def test_ttf_is_fonts(self, tmp_path):
        assert get_category(tmp_path / "file.ttf") == "Fonts"

    def test_3mf_is_3d_prints(self, tmp_path):
        assert get_category(tmp_path / "file.3mf") == "3D Prints"

    def test_unknown_extension(self, tmp_path):
        assert get_category(tmp_path / "file.xyz") is None

    def test_case_insensitive(self, tmp_path):
        assert get_category(tmp_path / "file.PDF") == "Documents/PDFs"


# --- get_client ---

class TestGetClient:
    def test_matches_keyword(self, tmp_path):
        assert get_client(tmp_path / "AKSS_report.pdf") == "AKSS"

    def test_matches_alternate_keyword(self, tmp_path):
        assert get_client(tmp_path / "AKS24_data.csv") == "AKSS"

    def test_case_insensitive(self, tmp_path):
        assert get_client(tmp_path / "akss_notes.txt") == "AKSS"

    def test_no_match(self, tmp_path):
        assert get_client(tmp_path / "random_file.pdf") is None

    def test_keyword_anywhere_in_name(self, tmp_path):
        assert get_client(tmp_path / "project_AKSS_v2.docx") == "AKSS"


# --- get_client_subcategory ---

class TestGetClientSubcategory:
    def test_keyword_proposal(self, tmp_path):
        assert get_client_subcategory(tmp_path / "AKSS_proposal.txt") == "01. Commercial/Proposals"

    def test_keyword_dev(self, tmp_path):
        assert get_client_subcategory(tmp_path / "AKSS_dev_report.pdf") == "04. Development/Source"

    def test_keyword_manual(self, tmp_path):
        assert get_client_subcategory(tmp_path / "AKSS_manual.pdf") == "03. Documentation/Manuals"

    def test_keyword_wins_over_extension(self, tmp_path):
        result = get_client_subcategory(tmp_path / "AKSS_dev_report.pdf")
        assert result == "04. Development/Source"

    def test_extension_fallback(self, tmp_path):
        result = get_client_subcategory(tmp_path / "AKSS_summary.pdf")
        assert result == "01. Commercial/Contracts"

    def test_no_match(self, tmp_path):
        assert get_client_subcategory(tmp_path / "AKSS_data.xyz") is None


# --- get_client_project ---

class TestGetClientProject:
    def test_matches_keyword(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        assert get_client_project(tmp_path / "AKSS_alpha_report.pdf", "AKSS") == "Project Alpha"

    def test_no_match(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        assert get_client_project(tmp_path / "AKSS_report.pdf", "AKSS") is None

    def test_no_projects_for_client(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {})
        assert get_client_project(tmp_path / "AKSS_alpha.pdf", "AKSS") is None

    def test_case_insensitive(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        assert get_client_project(tmp_path / "AKSS_ALPHA_report.pdf", "AKSS") == "Project Alpha"


# --- resolve_duplicate ---

class TestResolveDuplicate:
    def test_no_conflict(self, tmp_path):
        dest = tmp_path / "file.pdf"
        assert resolve_duplicate(dest) == dest

    def test_first_duplicate(self, tmp_path):
        (tmp_path / "file.pdf").touch()
        result = resolve_duplicate(tmp_path / "file.pdf")
        assert result == tmp_path / "file (1).pdf"

    def test_multiple_duplicates(self, tmp_path):
        (tmp_path / "file.pdf").touch()
        (tmp_path / "file (1).pdf").touch()
        (tmp_path / "file (2).pdf").touch()
        result = resolve_duplicate(tmp_path / "file.pdf")
        assert result == tmp_path / "file (3).pdf"


# --- sort_file ---

class TestSortFile:
    def test_sorts_by_extension(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "Documents" / "PDFs" / "report.pdf"
        assert result.exists()
        assert not f.exists()

    def test_skips_temp_file(self, tmp_path):
        f = tmp_path / "download.crdownload"
        f.write_text("test")
        assert sort_file(f, tmp_path) is None
        assert f.exists()

    def test_skips_dotfile(self, tmp_path):
        f = tmp_path / ".hidden"
        f.write_text("test")
        assert sort_file(f, tmp_path) is None

    def test_skips_unknown_extension(self, tmp_path):
        f = tmp_path / "data.xyz"
        f.write_text("test")
        assert sort_file(f, tmp_path) is None
        assert f.exists()

    def test_skips_locked_file(self, tmp_path):
        f = tmp_path / "open_doc.pptx"
        f.write_text("test")
        fh = open(f, "r+b")
        try:
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            assert sort_file(f, tmp_path) is None
            assert f.exists()
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except (ImportError, OSError):
            pytest.skip("msvcrt locking not available")
        finally:
            fh.close()

    def test_handles_duplicate(self, tmp_path):
        docs = tmp_path / "Documents" / "PDFs"
        docs.mkdir(parents=True)
        (docs / "report.pdf").write_text("original")
        f = tmp_path / "report.pdf"
        f.write_text("new")
        result = sort_file(f, tmp_path)
        assert result == docs / "report (1).pdf"
        assert result.exists()

    def test_skips_nonexistent_file(self, tmp_path):
        assert sort_file(tmp_path / "gone.pdf", tmp_path) is None

    def test_client_sorting(self, tmp_path):
        f = tmp_path / "AKSS_summary.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "01. Commercial" / "Contracts" / "AKSS_summary.pdf"
        assert result.exists()

    def test_client_keyword_priority(self, tmp_path):
        f = tmp_path / "AKSS_dev_notes.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "04. Development" / "Source" / "AKSS_dev_notes.pdf"

    def test_client_no_subcategory(self, tmp_path):
        f = tmp_path / "AKSS_data.xyz"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "AKSS_data.xyz"

    def test_creates_subdirectories(self, tmp_path):
        f = tmp_path / "AKSS_proposal.docx"
        f.write_text("test")
        sort_file(f, tmp_path)
        assert (tmp_path / "AKSS" / "01. Commercial" / "Proposals").is_dir()

    def test_client_with_project_and_subcategory(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        f = tmp_path / "AKSS_alpha_proposal.pptx"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "Project Alpha" / "01. Commercial" / "Proposals" / "AKSS_alpha_proposal.pptx"
        assert result.exists()

    def test_client_with_project_no_subcategory(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        f = tmp_path / "AKSS_alpha_data.xyz"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "Project Alpha" / "AKSS_alpha_data.xyz"
        assert result.exists()

    def test_client_no_project_still_works(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "CLIENT_PROJECT_MAP", {
            "AKSS": {"alpha": "Project Alpha"}
        })
        f = tmp_path / "AKSS_summary.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "01. Commercial" / "Contracts" / "AKSS_summary.pdf"
        assert result.exists()

    def test_client_data_reporting(self, tmp_path):
        f = tmp_path / "AKSS_dashboard_v2.pbix"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "05. Data & Reporting" / "Dashboards" / "AKSS_dashboard_v2.pbix"

    def test_client_design(self, tmp_path):
        f = tmp_path / "AKSS_system.vsdx"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "06. Design" / "Drawings" / "AKSS_system.vsdx"

    def test_client_design_keyword(self, tmp_path):
        f = tmp_path / "AKSS_architecture_overview.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "06. Design" / "Architecture" / "AKSS_architecture_overview.pdf"

    def test_client_testing(self, tmp_path):
        f = tmp_path / "AKSS_testplan_v1.docx"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "07. Testing & Commissioning" / "Test Plans" / "AKSS_testplan_v1.docx"

    def test_client_handover(self, tmp_path):
        f = tmp_path / "AKSS_handover_pack.pdf"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "08. Handover" / "As-Builts" / "AKSS_handover_pack.pdf"

    def test_client_support(self, tmp_path):
        f = tmp_path / "AKSS_incident_001.docx"
        f.write_text("test")
        result = sort_file(f, tmp_path)
        assert result == tmp_path / "AKSS" / "09. Support" / "Incidents" / "AKSS_incident_001.docx"

    def test_records_to_database(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        records = db.get_pending_undos()
        assert len(records) == 1
        assert records[0]["category"] == "Documents/PDFs"

    def test_concurrent_duplicate_names_are_preserved(self, tmp_path):
        output = tmp_path / "sorted"
        sources = []
        for index in range(8):
            source_dir = tmp_path / f"source-{index}"
            source_dir.mkdir()
            source = source_dir / "report.pdf"
            source.write_text(str(index))
            sources.append(source)

        with ThreadPoolExecutor(max_workers=len(sources)) as executor:
            results = list(executor.map(lambda source: sort_file(source, output), sources))

        destinations = [result for result in results if result]
        assert len(destinations) == len(sources)
        assert len(set(destinations)) == len(sources)
        assert {dest.read_text() for dest in destinations} == {str(index) for index in range(8)}


# --- sweep ---

class TestSweep:
    def test_sorts_multiple_files(self, tmp_path):
        (tmp_path / "photo.jpg").write_text("img")
        (tmp_path / "report.pdf").write_text("doc")
        (tmp_path / "app.exe").write_text("exe")
        count = sweep(tmp_path)
        assert count == 3
        assert (tmp_path / "Images" / "Photos" / "photo.jpg").exists()
        assert (tmp_path / "Documents" / "PDFs" / "report.pdf").exists()
        assert (tmp_path / "Installers" / "app.exe").exists()

    def test_skips_directories(self, tmp_path):
        (tmp_path / "subfolder").mkdir()
        (tmp_path / "file.pdf").write_text("test")
        count = sweep(tmp_path)
        assert count == 1
        assert (tmp_path / "subfolder").is_dir()

    def test_empty_folder(self, tmp_path):
        assert sweep(tmp_path) == 0

    def test_skips_unknown_and_temp(self, tmp_path):
        (tmp_path / "data.xyz").write_text("unknown")
        (tmp_path / "download.crdownload").write_text("temp")
        (tmp_path / "report.pdf").write_text("doc")
        count = sweep(tmp_path)
        assert count == 1
        assert (tmp_path / "data.xyz").exists()
        assert (tmp_path / "download.crdownload").exists()

    def test_records_sweep_event(self, tmp_path):
        (tmp_path / "photo.jpg").write_text("img")
        sweep(tmp_path)
        stats = db.get_stats()
        assert stats["total_sweeps"] == 1

    def test_sweep_with_output_destination(self, tmp_path):
        source = tmp_path / "watch"
        dest = tmp_path / "sorted"
        source.mkdir()
        dest.mkdir()
        (source / "photo.jpg").write_text("img")
        (source / "report.pdf").write_text("doc")
        count = sweep(source, dest)
        assert count == 2
        assert (dest / "Images" / "Photos" / "photo.jpg").exists()
        assert (dest / "Documents" / "PDFs" / "report.pdf").exists()
        assert not (source / "photo.jpg").exists()
        assert not (source / "report.pdf").exists()


# --- test_sort (dry run) ---

class TestTestSort:
    def test_extension_match(self):
        result = dry_run("photo.jpg")
        assert result["skipped"] is False
        assert result["rule"] == "Extension"
        assert result["category"] == "Images/Photos"
        assert "Images" in result["dest"]

    def test_unknown_extension(self):
        result = dry_run("mystery.xyz123")
        assert result["skipped"] is True
        assert result["reason"] == "Unknown extension"

    def test_temp_file(self):
        result = dry_run("download.crdownload")
        assert result["skipped"] is True
        assert result["reason"] == "Temp file"

    def test_dotfile(self):
        result = dry_run(".gitignore")
        assert result["skipped"] is True
        assert result["reason"] == "Dot file"

    def test_client_match(self):
        result = dry_run("AKSS_invoice_2024.pdf")
        assert result["skipped"] is False
        assert result["rule"] == "Client Match"
        assert result["category"] == "AKSS"

    def test_regex_match(self, monkeypatch):
        monkeypatch.setattr(config, "REGEX_RULES", {"^INV-\\d+": "Invoices"})
        result = dry_run("INV-1234.pdf")
        assert result["skipped"] is False
        assert result["rule"] == "Regex Rule"
        assert result["category"] == "Invoices"

    def test_rules_disable_client(self):
        result = dry_run("AKSS_report.pdf", rules={
            "ignore_list": True, "client_match": False,
            "regex_rules": True, "extension_categories": True
        })
        assert result["rule"] == "Extension"


# --- find_duplicates ---

class TestFindDuplicates:
    def test_finds_numbered_copies(self, tmp_path):
        sub = tmp_path / "Images"
        sub.mkdir()
        (sub / "photo.jpg").write_text("original")
        (sub / "photo (1).jpg").write_text("copy1")
        (sub / "photo (2).jpg").write_text("copy2")
        groups = find_duplicates(tmp_path)
        assert len(groups) == 1
        assert groups[0]["original"]["name"] == "photo.jpg"
        assert len(groups[0]["duplicates"]) == 2

    def test_no_duplicates(self, tmp_path):
        sub = tmp_path / "Documents"
        sub.mkdir()
        (sub / "report.pdf").write_text("doc")
        groups = find_duplicates(tmp_path)
        assert len(groups) == 0

    def test_copy_without_original(self, tmp_path):
        sub = tmp_path / "Archives"
        sub.mkdir()
        (sub / "data (1).zip").write_text("copy")
        groups = find_duplicates(tmp_path)
        assert len(groups) == 1
        assert groups[0]["original"] is None
        assert len(groups[0]["duplicates"]) == 1

    def test_ignores_top_level_files(self, tmp_path):
        (tmp_path / "file (1).txt").write_text("top level")
        groups = find_duplicates(tmp_path)
        assert len(groups) == 0


# --- undo ---

class TestUndo:
    def test_undo_last_move(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        assert (tmp_path / "Documents" / "PDFs" / "report.pdf").exists()
        assert not f.exists()

        undone = undo(1)
        assert undone == 1
        assert f.exists()
        assert not (tmp_path / "Documents" / "PDFs" / "report.pdf").exists()

    def test_undo_multiple(self, tmp_path):
        f1 = tmp_path / "photo.jpg"
        f2 = tmp_path / "report.pdf"
        f1.write_text("img")
        f2.write_text("doc")
        sort_file(f1, tmp_path)
        sort_file(f2, tmp_path)

        undone = undo(2)
        assert undone == 2
        assert f1.exists()
        assert f2.exists()

    def test_undo_all(self, tmp_path):
        for name in ["a.pdf", "b.jpg", "c.exe"]:
            f = tmp_path / name
            f.write_text("test")
            sort_file(f, tmp_path)

        undone = undo(100)
        assert undone == 3
        assert (tmp_path / "a.pdf").exists()
        assert (tmp_path / "b.jpg").exists()
        assert (tmp_path / "c.exe").exists()

    def test_undo_empty_history(self, tmp_path):
        assert undo(1) == 0

    def test_undo_missing_file(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        (tmp_path / "Documents" / "PDFs" / "report.pdf").unlink()

        undone = undo(1)
        assert undone == 0

    def test_undo_marks_record_undone(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        assert len(db.get_pending_undos()) == 1

        undo(1)
        assert len(db.get_pending_undos()) == 0


# --- undo_selected ---

class TestUndoSelected:
    def test_undo_specific_files(self, tmp_path):
        f1 = tmp_path / "a.pdf"
        f2 = tmp_path / "b.jpg"
        f3 = tmp_path / "c.exe"
        f1.write_text("a")
        f2.write_text("b")
        f3.write_text("c")
        sort_file(f1, tmp_path)
        sort_file(f2, tmp_path)
        sort_file(f3, tmp_path)

        records = db.get_pending_undos()
        mid_id = records[1]["id"]
        undone = undo_selected([mid_id])
        assert undone == 1
        assert len(db.get_pending_undos()) == 2

    def test_skip_already_undone(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        records = db.get_pending_undos()
        move_id = records[0]["id"]
        undo_selected([move_id])
        assert undo_selected([move_id]) == 0

    def test_skip_missing_file(self, tmp_path):
        f = tmp_path / "report.pdf"
        f.write_text("test")
        sort_file(f, tmp_path)
        (tmp_path / "Documents" / "PDFs" / "report.pdf").unlink()
        records = db.get_pending_undos()
        assert undo_selected([records[0]["id"]]) == 0


class TestProfiles:
    def test_create_and_list(self):
        assert db.list_profiles() == []
        db.save_profile("Alice", {"categories": {"Docs": [".pdf"]}})
        assert db.list_profiles() == ["Alice"]

    def test_get_profile(self):
        db.save_profile("Bob", {"ignore_list": ["*.tmp"]})
        p = db.get_profile("Bob")
        assert p == {"ignore_list": ["*.tmp"]}

    def test_get_missing_profile(self):
        assert db.get_profile("Nobody") is None

    def test_rename_profile(self):
        db.save_profile("Old", {"x": 1})
        assert db.rename_profile("Old", "New")
        assert db.get_profile("New") == {"x": 1}
        assert db.get_profile("Old") is None

    def test_rename_conflict(self):
        db.save_profile("A", {"x": 1})
        db.save_profile("B", {"x": 2})
        assert not db.rename_profile("A", "B")

    def test_delete_profile(self):
        db.save_profile("Gone", {"x": 1})
        db.delete_profile("Gone")
        assert db.get_profile("Gone") is None

    def test_overwrite_profile(self):
        db.save_profile("Up", {"v": 1})
        db.save_profile("Up", {"v": 2})
        assert db.get_profile("Up") == {"v": 2}
