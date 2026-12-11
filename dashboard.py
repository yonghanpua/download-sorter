"""Live web dashboard for fileSorter — Flask app with controls, charts, and settings."""

import logging
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path

from croniter import croniter
from flask import Flask, jsonify, render_template, request

import config
import db
from main import DailyLogHandler
from sorter import (sweep, undo, undo_selected, find_duplicates,
                     is_temp_file, is_ignored, get_regex_category, match_category_regex, resolve_client_project,
                     get_category, match_client_subcategory, client_subcategory_destination)

LOG_DIR = Path(__file__).parent / "logs"
log = logging.getLogger("fileSorter")

app = Flask(__name__)

TASK_NAME = "FileSorter-Watch"


def _tray_available() -> bool:
    try:
        import tray
        return True
    except ImportError:
        return False


def _is_task_running() -> bool:
    if _tray_available():
        import tray
        return tray.is_watching()
    try:
        result = subprocess.run(
            ["powershell", "-Command",
             f"(Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction Stop).State"],
            capture_output=True, text=True, timeout=5,
        )
        return result.stdout.strip() == "Running"
    except Exception:
        return False


def _start_task():
    if _tray_available():
        import tray
        tray._start_watcher()
        return
    subprocess.run(
        ["powershell", "-Command", f"Start-ScheduledTask -TaskName '{TASK_NAME}'"],
        capture_output=True, timeout=5,
    )


def _stop_task():
    if _tray_available():
        import tray
        tray._stop_watcher()
        return
    subprocess.run(
        ["powershell", "-Command", f"Stop-ScheduledTask -TaskName '{TASK_NAME}'"],
        capture_output=True, timeout=5,
    )
    subprocess.run(
        ["powershell", "-Command",
         "Get-Process -Name pythonw -ErrorAction SilentlyContinue | Stop-Process -Force"],
        capture_output=True, timeout=5,
    )


# --- Shared CSS ---

SHARED_CSS = r"""
:root {
    --bg: #000000; --card: #111111; --text: #e4e4e7;
    --muted: #a1a1aa; --border: #27272a;
    --primary: #2563eb; --success: #16a34a;
    --warning: #ea580c; --danger: #dc2626; --info: #0891b2;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
    font-family: Segoe UI, system-ui, sans-serif;
    background: var(--bg); color: var(--text);
    padding: 24px; max-width: 1200px; margin: 0 auto;
}
h1 { font-size: 24px; margin-bottom: 4px; }
.header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 12px; }
.header-left h1 { margin-bottom: 2px; }
.subtitle { color: var(--muted); font-size: 13px; }
.controls { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.btn {
    padding: 8px 18px; border: 1px solid transparent; border-radius: 8px; cursor: pointer;
    font-family: inherit; font-size: 13px; font-weight: 600; color: white;
    display: inline-flex; align-items: center; justify-content: center;
    line-height: 1; text-decoration: none; transition: opacity 0.2s;
}
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
.btn-success { background: var(--success); }
.btn-warning { background: var(--warning); }
.btn-danger { background: var(--danger); }
.btn-sm { padding: 5px 12px; font-size: 12px; }
.btn-outline {
    background: transparent; border: 1px solid var(--border); color: var(--text);
}
.btn-outline:hover { border-color: var(--primary); color: var(--primary); }
.chart-card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px; margin-bottom: 16px;
}
.chart-card h3 { font-size: 13px; color: var(--muted); margin-bottom: 10px; }
.section-header {
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 10px; flex-wrap: wrap; gap: 8px;
}
.section-header h3 { margin-bottom: 0; }
table { width: 100%; border-collapse: collapse; font-size: 12px; table-layout: fixed; }
.history-table-wrap { height: 540px; overflow-y: auto; }
th {
    text-align: left; color: var(--muted); font-weight: 600;
    padding: 6px 10px; border-bottom: 2px solid var(--border);
    position: sticky; top: 0; background: var(--card); z-index: 1;
}
td { padding: 6px 10px; border-bottom: 1px solid var(--border); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
tr:hover { background: var(--bg); }
.badge {
    display: inline-block; padding: 2px 8px; border-radius: 10px;
    font-size: 11px; font-weight: 600; background: #1e293b; color: #93c5fd;
}
.toast {
    position: fixed; bottom: 70px; right: 24px; padding: 12px 20px;
    background: var(--card); border: 1px solid var(--border);
    border-radius: 10px; font-size: 13px; font-weight: 600;
    box-shadow: 0 4px 12px rgba(0,0,0,0.15);
    transform: translateY(80px); opacity: 0; transition: all 0.3s;
    z-index: 100;
}
.toast.show { transform: translateY(0); opacity: 1; }
.footer { text-align: center; color: var(--muted); font-size: 11px; margin-top: 20px; }
a { color: var(--primary); text-decoration: none; }
a:hover { text-decoration: underline; }
"""


# --- API routes ---

@app.route("/")
def index():
    return render_template("dashboard.html", css=SHARED_CSS)


@app.route("/settings")
def settings_page():
    return render_template("settings.html", css=SHARED_CSS)


def _json_object(allow_empty: bool = False) -> dict | None:
    data = request.get_json(silent=True)
    if data is None and allow_empty and not request.get_data(cache=True):
        return {}
    return data if isinstance(data, dict) else None


@app.route("/api/stats")
def api_stats():
    date_filter = request.args.get("date") or None
    category_filter = request.args.get("category") or None
    data = db.get_stats(date_filter, category_filter)
    data["watching"] = _is_task_running()
    return jsonify(data)


@app.route("/api/history")
def api_history():
    date_filter = request.args.get("date") or None
    category_filter = request.args.get("category") or None
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(200, max(1, int(request.args.get("per_page", 50))))
    except ValueError:
        return jsonify({"ok": False, "error": "page and per_page must be integers"}), 400
    result = db.get_history(date_filter, page, per_page, category_filter)
    for item in result["items"]:
        dest = Path(item["dest"])
        item["file"] = Path(item["src"]).name
        try:
            item["dest_display"] = str(dest.relative_to(config.DOWNLOADS_FOLDER))
        except ValueError:
            item["dest_display"] = str(dest)
        item["exists"] = dest.exists()
    return jsonify(result)


@app.route("/api/sweep", methods=["POST"])
def api_sweep():
    data = _json_object(allow_empty=True)
    if data is None:
        return jsonify({"ok": False, "error": "Request body must be a JSON object"}), 400
    rules = data.get("rules")
    count = sweep(config.DOWNLOADS_FOLDER, rules=rules)
    return jsonify({"ok": True, "count": count})


@app.route("/api/sweep-dry-run", methods=["POST"])
def api_sweep_dry_run():
    from sorter import dry_run
    data = _json_object(allow_empty=True)
    if data is None:
        return jsonify({"ok": False, "error": "Request body must be a JSON object"}), 400
    rules = data.get("rules")
    results = []
    would_sort = 0
    for item in config.DOWNLOADS_FOLDER.iterdir():
        if item.is_file():
            r = dry_run(item.name, rules)
            if r and not r.get("skipped"):
                results.append({"file": item.name, "dest": r["dest"], "rule": r["rule"], "skipped": False})
                would_sort += 1
            elif r and r.get("skipped"):
                results.append({"file": item.name, "reason": r["reason"], "skipped": True})
    return jsonify({"results": results, "would_sort": would_sort})


@app.route("/api/duplicates")
def api_duplicates():
    from datetime import datetime as dt
    folder = request.args.get("folder")
    base = Path(folder) if folder else None
    groups = find_duplicates(base)
    for g in groups:
        if g["original"]:
            g["original"]["modified"] = dt.fromtimestamp(
                g["original"]["modified"]).strftime("%Y-%m-%d %H:%M")
        for d in g["duplicates"]:
            d["modified"] = dt.fromtimestamp(
                d["modified"]).strftime("%Y-%m-%d %H:%M")
    return jsonify(groups)


@app.route("/api/duplicates/delete", methods=["POST"])
def api_duplicates_delete():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("paths"), list):
        return jsonify({"ok": False, "error": "paths must be a list"}), 400
    paths = data["paths"]
    if not all(isinstance(path, str) for path in paths):
        return jsonify({"ok": False, "error": "paths must contain strings"}), 400
    allowed = [Path(wf.get("output") or wf["path"])
               for wf in config.WATCHED_FOLDERS]
    deleted = 0
    errors = []
    for p in paths:
        fp = Path(p)
        if not fp.exists():
            errors.append(f"{fp.name}: file not found")
            continue
        if not any(fp.is_relative_to(a) for a in allowed):
            errors.append(f"{fp.name}: outside watched folders")
            continue
        try:
            fp.unlink()
            deleted += 1
        except OSError as e:
            errors.append(f"{fp.name}: {e}")
    return jsonify({"ok": True, "deleted": deleted, "errors": errors})


@app.route("/api/undo", methods=["POST"])
def api_undo():
    undone = undo(1)
    return jsonify({"ok": True, "undone": undone})


@app.route("/api/undo-all", methods=["POST"])
def api_undo_all():
    pending = db.get_pending_undos()
    undone = undo(len(pending))
    return jsonify({"ok": True, "undone": undone})


@app.route("/api/undo-selected", methods=["POST"])
def api_undo_selected():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
        return jsonify({"ok": False, "error": "ids must be a list"}), 400
    ids = data["ids"]
    if not all(isinstance(move_id, int) and not isinstance(move_id, bool) and move_id > 0
               for move_id in ids):
        return jsonify({"ok": False, "error": "ids must contain positive integers"}), 400
    undone = undo_selected(ids)
    return jsonify({"ok": True, "undone": undone})


@app.route("/api/timeline")
def api_timeline():
    category_filter = request.args.get("category") or None
    rows = db.get_timeline(category_filter)
    return jsonify(rows)


@app.route("/api/undo-range", methods=["POST"])
def api_undo_range():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "Request body must be a JSON object"}), 400
    start = data.get("start")
    end = data.get("end")
    if not isinstance(start, str) or not start or not isinstance(end, str) or not end:
        return jsonify({"ok": False, "error": "start and end required"}), 400
    ids = db.get_moves_in_range(start, end)
    undone = undo_selected(ids)
    return jsonify({"ok": True, "undone": undone, "total": len(ids)})


@app.route("/api/watcher", methods=["POST"])
def api_watcher():
    if _is_task_running():
        _stop_task()
        return jsonify({"ok": True, "watching": False})
    _start_task()
    return jsonify({"ok": True, "watching": _is_task_running()})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    return jsonify({
        "downloads_folder": str(config.DOWNLOADS_FOLDER),
        "debounce_seconds": config.DEBOUNCE_SECONDS,
        "categories": {k: sorted(v) for k, v in config.CATEGORIES.items()},
        "category_regex_rules": config.CATEGORY_REGEX_RULES,
        "clients": config.CLIENTS,
        "client_projects": config.CLIENT_PROJECTS,
        "client_project_regex": config.CLIENT_PROJECT_REGEX,
        "client_project_priority": {
            client: list(projects) for client, projects in config.CLIENT_PROJECTS.items()
        },
        "client_folder_order": config.CLIENT_FOLDER_ORDER,
        "client_folder_depth": config.CLIENT_FOLDER_DEPTH,
        "client_nested_folder_order": config.CLIENT_NESTED_FOLDER_ORDER,
        "client_subcategory_priority": list(config.CLIENT_SUBCATEGORIES),
        "client_subcategories": {
            k: {
                "keywords": v["keywords"],
                "extensions": sorted(v.get("extensions", set())),
                "categories": list(v.get("categories", [])),
                "regex_rules": list(v.get("regex_rules", [])),
            }
            for k, v in config.CLIENT_SUBCATEGORIES.items()
        },
        "ignore_list": config.IGNORE_LIST,
        "regex_rules": config.REGEX_RULES,
        "regex_rule_priority": list(config.REGEX_RULES),
        "notifications_enabled": config.NOTIFICATIONS_ENABLED,
        "sweep_cron": config.SWEEP_CRON,
        "watched_folders": config.WATCHED_FOLDERS,
    })


def _validate_settings(data: dict) -> str | None:
    try:
        config.validate_overrides(data)
    except ValueError as e:
        return str(e)
    return None


@app.route("/api/settings", methods=["POST"])
def api_save_settings():
    data = _json_object()
    if data is None:
        return jsonify({"ok": False, "error": "Request body must be a JSON object"}), 400
    error = _validate_settings(data)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    try:
        config.validate_regex_references(
            data.get("client_subcategories", config.CLIENT_SUBCATEGORIES),
            data.get("regex_rules", config.REGEX_RULES),
        )
        config.validate_project_regex_references(
            data.get("client_project_regex", config.CLIENT_PROJECT_REGEX),
            data.get("clients", config.CLIENTS),
            data.get("client_projects", config.CLIENT_PROJECTS),
            data.get("regex_rules", config.REGEX_RULES),
        )
        config.validate_category_regex_references(
            data.get("category_regex_rules", config.CATEGORY_REGEX_RULES),
            data.get("categories", config.CATEGORIES),
            data.get("regex_rules", config.REGEX_RULES),
        )
        config.validate_client_folder_order(
            data.get("client_subcategories", config.CLIENT_SUBCATEGORIES),
            data.get("client_folder_order", config.CLIENT_FOLDER_ORDER),
        )
        config.validate_nested_client_folder_order(
            data.get("client_subcategories", config.CLIENT_SUBCATEGORIES),
            data.get("client_nested_folder_order", config.CLIENT_NESTED_FOLDER_ORDER),
            data.get("client_folder_depth", config.CLIENT_FOLDER_DEPTH),
            bool(data.get("client_folder_order", config.CLIENT_FOLDER_ORDER)),
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    setting_keys = ("categories", "category_regex_rules", "clients", "client_projects", "client_project_regex", "client_folder_order",
                    "client_folder_depth", "client_nested_folder_order",
                    "client_subcategories", "ignore_list", "regex_rules",
                    "downloads_folder", "debounce_seconds",
                    "notifications_enabled", "sweep_cron", "watched_folders")
    for key in setting_keys:
        if key in data:
            db.save_setting(key, data[key])
    config.load_overrides()
    active = db.get_setting("active_profile") or "Default"
    profile_data = {k: data[k] for k in setting_keys if k in data}
    db.save_profile(active, profile_data)
    return jsonify({"ok": True})


@app.route("/api/profiles")
def api_list_profiles():
    profiles = db.list_profiles()
    active = db.get_setting("active_profile") or "Default"
    return jsonify({"profiles": profiles, "active": active})


@app.route("/api/profiles/create", methods=["POST"])
def api_create_profile():
    data = _json_object()
    if data is None or not isinstance(data.get("name", ""), str):
        return jsonify({"ok": False, "error": "Name required"}), 400
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Name required"}), 400
    existing = db.list_profiles()
    if name in existing:
        return jsonify({"ok": False, "error": "Profile already exists"}), 400
    current_settings = db.get_all_settings()
    current_settings.pop("active_profile", None)
    db.save_profile(name, current_settings)
    return jsonify({"ok": True})


@app.route("/api/profiles/switch", methods=["POST"])
def api_switch_profile():
    data = _json_object()
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return jsonify({"ok": False, "error": "Name required"}), 400
    name = data["name"].strip()
    if not name:
        return jsonify({"ok": False, "error": "Name required"}), 400
    target = db.get_profile(name)
    if target is None:
        return jsonify({"ok": False, "error": "Profile not found"}), 404
    try:
        config.validate_overrides(target)
        config.validate_layered_regex_references(target)
    except ValueError as e:
        return jsonify({"ok": False, "error": f"Profile settings are invalid: {e}"}), 400
    active = db.get_setting("active_profile") or "Default"
    current_settings = db.get_all_settings()
    current_settings.pop("active_profile", None)
    db.save_profile(active, current_settings)
    setting_keys = ("categories", "category_regex_rules", "clients", "client_projects", "client_project_regex", "client_folder_order",
                    "client_folder_depth", "client_nested_folder_order",
                    "client_subcategories", "ignore_list", "regex_rules",
                    "downloads_folder", "debounce_seconds",
                    "notifications_enabled", "sweep_cron", "watched_folders")
    for k in setting_keys:
        db.delete_setting(k)
    if target:
        for k, v in target.items():
            if k in setting_keys:
                db.save_setting(k, v)
    db.save_setting("active_profile", name)
    config.load_overrides()
    return jsonify({"ok": True})


@app.route("/api/profiles/rename", methods=["POST"])
def api_rename_profile():
    data = _json_object()
    if data is None or not isinstance(data.get("old", ""), str) or not isinstance(data.get("new", ""), str):
        return jsonify({"ok": False, "error": "Names required"}), 400
    old = data.get("old", "").strip()
    new = data.get("new", "").strip()
    if not old or not new:
        return jsonify({"ok": False, "error": "Names required"}), 400
    if not db.rename_profile(old, new):
        return jsonify({"ok": False, "error": "Target name already exists"}), 400
    active = db.get_setting("active_profile") or "Default"
    if active == old:
        db.save_setting("active_profile", new)
    return jsonify({"ok": True})


@app.route("/api/profiles/delete", methods=["POST"])
def api_delete_profile():
    data = _json_object()
    if data is None or not isinstance(data.get("name", ""), str):
        return jsonify({"ok": False, "error": "Name required"}), 400
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Name required"}), 400
    active = db.get_setting("active_profile") or "Default"
    if name == active:
        return jsonify({"ok": False, "error": "Cannot delete the active profile"}), 400
    db.delete_profile(name)
    return jsonify({"ok": True})


@app.route("/api/settings/reset", methods=["POST"])
def api_reset_settings():
    data = _json_object()
    if data is None:
        return jsonify({"ok": False, "error": "Request body must be a JSON object"}), 400
    key = data.get("key")
    if key is not None and not isinstance(key, str):
        return jsonify({"ok": False, "error": "key must be a string"}), 400
    setting_keys = ("categories", "category_regex_rules", "clients", "client_projects", "client_project_regex", "client_folder_order",
                    "client_folder_depth", "client_nested_folder_order",
                    "client_subcategories", "ignore_list", "regex_rules",
                    "downloads_folder", "debounce_seconds",
                    "notifications_enabled", "sweep_cron", "watched_folders")
    remaining = db.get_all_settings()
    for setting in (key,) if key else setting_keys:
        remaining.pop(setting, None)
    try:
        config.validate_layered_regex_references(remaining)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if key:
        db.delete_setting(key)
    else:
        for k in setting_keys:
            db.delete_setting(k)
    config.load_overrides()
    return jsonify({"ok": True})


@app.route("/api/export-config", methods=["POST"])
def api_export_config():
    path = config.export_json_config()
    return jsonify({"ok": True, "path": str(path)})


@app.route("/api/test-sort", methods=["POST"])
def api_test_sort():
    data = _json_object()
    if data is None or not isinstance(data.get("filename", ""), str):
        return jsonify({"error": "filename must be a string"}), 400
    filename = data.get("filename", "").strip()
    if not filename:
        return jsonify({"error": "No filename provided"}), 400

    path = Path(filename)
    steps = []
    result = {"filename": filename, "steps": steps}

    if is_temp_file(path):
        steps.append({"step": 1, "name": "Temp File", "matched": True,
                       "detail": f"Extension '{path.suffix}' is a temp file"})
        result["outcome"] = "skip"
        result["reason"] = "Temp file — skipped"
        return jsonify(result)
    steps.append({"step": 1, "name": "Temp File", "matched": False})

    if path.name.startswith("."):
        steps.append({"step": 2, "name": "Dotfile", "matched": True,
                       "detail": "Filename starts with '.'"})
        result["outcome"] = "skip"
        result["reason"] = "Dotfile — skipped"
        return jsonify(result)
    steps.append({"step": 2, "name": "Dotfile", "matched": False})

    if is_ignored(path):
        steps.append({"step": 3, "name": "Ignore List", "matched": True,
                       "detail": f"'{path.name}' matches an ignore pattern"})
        result["outcome"] = "skip"
        result["reason"] = "Ignore list — skipped"
        return jsonify(result)
    steps.append({"step": 3, "name": "Ignore List", "matched": False})

    client, project, project_reason, error = resolve_client_project(path)
    if error:
        steps.append({"step": 4, "name": "Client Match", "matched": False, "detail": error})
        result["outcome"] = "skip"
        result["reason"] = error
        return jsonify(result)
    if client:
        subcat, match_type, match_value = match_client_subcategory(path)
        subcat_reason = f"{match_type} '{match_value}'" if subcat else ""
        linked_cat = None
        if match_type == "extension":
            ext_lower = path.suffix.lower()
            if subcat:
                rules = config.CLIENT_SUBCATEGORIES.get(subcat, {})
                if ext_lower not in rules.get("extensions", set()):
                    for cat_ref in rules.get("categories", []):
                        if cat_ref in config.CATEGORIES and ext_lower in config.CATEGORIES[cat_ref]:
                            linked_cat = cat_ref
                            break
        parts = [client]
        if project:
            parts.append(project)
        if subcat:
            parts.append(client_subcategory_destination(subcat))
        dest = "\\".join(parts)
        detail = f"Client '{client}'"
        if project:
            detail += f" → project '{project}' (matched by {project_reason})"
        if subcat:
            detail += f" → {client_subcategory_destination(subcat)} (matched by {subcat_reason})"
        elif not project:
            detail += " → client root (no project or sub-category match)"
        steps.append({"step": 4, "name": "Client Match", "matched": True,
                       "detail": detail})
        if linked_cat:
            steps.append({"step": 6, "name": "Extension", "matched": False,
                           "linked": True,
                           "detail": f"Linked via '{linked_cat}'"})
        result["outcome"] = "sort"
        result["reason"] = f"Client match — sorted to {dest}"
        result["destination"] = dest
        return jsonify(result)
    steps.append({"step": 4, "name": "Client Match", "matched": False})

    regex_cat = get_regex_category(path)
    if regex_cat:
        steps.append({"step": 5, "name": "Regex Rules", "matched": True,
                       "detail": f"Matched regex rule → '{regex_cat}'"})
        result["outcome"] = "sort"
        result["reason"] = f"Regex match — sorted to {regex_cat}"
        result["destination"] = regex_cat
        return jsonify(result)
    steps.append({"step": 5, "name": "Regex Rules", "matched": False})

    category, pattern = match_category_regex(path)
    if category:
        steps.append({"step": 6, "name": "File Category Regex", "matched": True,
                       "detail": f"Regex '{pattern}' → '{category}'"})
        result["outcome"] = "sort"
        result["reason"] = f"Category regex match — sorted to {category}"
        result["destination"] = category
        return jsonify(result)

    cat = get_category(path)
    if cat:
        steps.append({"step": 6, "name": "Extension", "matched": True,
                       "detail": f"'{path.suffix}' → {cat}"})
        result["outcome"] = "sort"
        result["reason"] = f"Extension match — sorted to {cat}"
        result["destination"] = cat
        return jsonify(result)
    steps.append({"step": 6, "name": "Extension", "matched": False})

    steps.append({"step": 7, "name": "Unknown", "matched": True,
                   "detail": f"No rule matches '{path.suffix or '(no extension)'}'"})
    result["outcome"] = "skip"
    result["reason"] = "Unknown extension — left in place"
    return jsonify(result)


@app.route("/api/cron-preview", methods=["POST"])
def api_cron_preview():
    data = _json_object()
    if data is None or not isinstance(data.get("expression", ""), str):
        return jsonify({"valid": False, "error": "expression must be a string"}), 400
    expr = data.get("expression", "").strip()
    if not expr:
        return jsonify({"valid": True, "next": None})
    try:
        cron = croniter(expr, datetime.now())
        upcoming = [cron.get_next(datetime).strftime("%Y-%m-%d %H:%M") for _ in range(3)]
        return jsonify({"valid": True, "next": upcoming})
    except (ValueError, KeyError):
        return jsonify({"valid": False, "error": "Invalid cron expression"})



def main():
    log_dir = Path(__file__).parent / "logs"
    fmt = logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    file_handler = DailyLogHandler(log_dir)
    file_handler.setFormatter(fmt)
    logger = logging.getLogger("fileSorter")
    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.addHandler(logging.StreamHandler())

    db.init_db()
    config.load_overrides()

    print("Dashboard running at http://localhost:5000")
    webbrowser.open("http://localhost:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)


if __name__ == "__main__":
    main()
