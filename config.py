import copy
import json
import logging
import re
import sqlite3
from pathlib import Path

from croniter import croniter

CONFIG_JSON = Path(__file__).parent / "config.json"

DOWNLOADS_FOLDER = Path.home() / "Downloads"

DEBOUNCE_SECONDS = 3
NOTIFICATIONS_ENABLED = True
SWEEP_CRON = ""

WATCHED_FOLDERS: list[dict] = [
    {
        "path": str(Path.home() / "Downloads"),
        "output": "",
        "enabled": True,
        "rules": {
            "ignore_list": True,
            "client_match": True,
            "regex_rules": True,
            "extension_categories": True,
        },
    },
]

TEMP_EXTENSIONS = {
    ".crdownload", ".part", ".tmp", ".download", ".partial",
    ".opdownload", ".aria2",
}

# --- Ignore list ---
IGNORE_LIST: list[str] = [
    "desktop.ini",
    "Thumbs.db",
    ".DS_Store",
]

# --- Regex rules (optional) ---
REGEX_RULES: dict[str, str] = {
    # r"^INV-\d{4}-\d+": "Invoices",
    # r"^RPT-\d+": "Reports",
    # r"^IMG_\d{8}": "Camera Photos",
    # r"(?i)screenshot": "Screenshots",
}

CATEGORIES = {
    "Documents/PDFs": {".pdf"},
    "Documents/Word": {".doc", ".docx", ".odt", ".rtf"},
    "Documents/Spreadsheets": {".xls", ".xlsx", ".ods", ".csv", ".xlsm", ".xlam"},
    "Documents/Presentations": {".ppt", ".pptx", ".odp"},
    "Documents/Text": {".txt", ".md"},
    "Documents/eBooks": {".epub", ".mobi"},
    "Images/Photos": {
        ".jpg", ".jpeg", ".png", ".heic", ".heif", ".raw", ".jfif",
    },
    "Images/Graphics": {
        ".gif", ".bmp", ".webp", ".avif", ".jxl", ".tiff", ".tif",
    },
    "Images/Vector": {".svg", ".ai"},
    "Images/Design": {".psd", ".ico"},
    "Media/Video": {
        ".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".m4v",
        ".webm", ".3gp",
    },
    "Media/Audio": {
        ".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a",
    },
    "Archives": {
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
        ".iso", ".dmg", ".cab",
    },
    "Installers": {
        ".exe", ".msi", ".msix", ".appx", ".deb", ".rpm",
    },
    "Code/Web": {".html", ".css", ".js", ".ts", ".json", ".xml"},
    "Code/Scripts": {".py", ".sh", ".bat", ".ps1", ".rb", ".php", ".vbs"},
    "Code/Compiled": {
        ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
        ".sln", ".csproj",
    },
    "Code/Data": {".yaml", ".yml", ".sql"},
    "Data/Power BI": {".pbix", ".pbit"},
    "Data/Database": {".bak", ".dacpac", ".bacpac"},
    "Design": {".vsdx", ".vsd", ".drawio", ".dwg", ".dxf"},
    "Ignition": {".gwbk"},
    "Fonts": {
        ".ttf", ".otf", ".woff", ".woff2", ".eot",
    },
    "3D Prints": {
        ".3mf", ".stl", ".step", ".obj", ".gcode",
    },
}

# --- Client-based sorting ---
CLIENTS: dict[str, list[str]] = {
    "AKSS": ["AKSS", "AKS24"],
}

CLIENT_PROJECTS: dict[str, dict[str, list[str]]] = {}
CLIENT_PROJECT_REGEX: dict[str, dict[str, list[str]]] = {}
CATEGORY_REGEX_RULES: dict[str, list[str]] = {}
CLIENT_FOLDER_ORDER: list[str] = []
CLIENT_FOLDER_DEPTH = 1
CLIENT_NESTED_FOLDER_ORDER: dict[str, list[str]] = {}

CLIENT_SUBCATEGORIES: dict[str, dict] = {
    "01. Commercial/Proposals": {
        "keywords": ["proposal", "quote", "tender", "bid", "rfq"],
        "extensions": {".ppt", ".pptx"},
    },
    "01. Commercial/Contracts": {
        "keywords": ["contract", "agreement", "nda"],
        "extensions": {".pdf"},
    },
    "01. Commercial/Change Orders": {
        "keywords": ["changeorder", "variation", "amendment"],
        "extensions": set(),
    },
    "01. Commercial/Invoices": {
        "keywords": ["invoice", "payment", "billing", "claim"],
        "extensions": {".xlsx", ".xls"},
    },
    "02. Correspondence/Meeting Minutes": {
        "keywords": ["minutes", "mom", "meeting", "agenda"],
        "extensions": set(),
    },
    "02. Correspondence/Transmittals": {
        "keywords": ["transmittal", "letter", "memo", "correspondence"],
        "extensions": {".doc", ".docx"},
    },
    "03. Documentation/Manuals": {
        "keywords": ["manual", "guide", "sop", "procedure"],
        "extensions": {".txt", ".md", ".rtf", ".epub"},
    },
    "03. Documentation/Specs": {
        "keywords": ["spec", "requirement", "datasheet", "documentation"],
        "extensions": {".csv"},
    },
    "04. Development/Source": {
        "keywords": ["dev", "source", "code", "script"],
        "extensions": set(),
        "categories": ["Code/Web", "Code/Scripts", "Code/Compiled", "Code/Data"],
    },
    "04. Development/Builds": {
        "keywords": ["deploy", "build", "release", "backup"],
        "extensions": set(),
        "categories": ["Archives"],
    },
    "05. Data & Reporting/Dashboards": {
        "keywords": ["powerbi", "dashboard"],
        "extensions": set(),
        "categories": ["Data/Power BI"],
    },
    "05. Data & Reporting/Reports": {
        "keywords": ["report", "analytics"],
        "extensions": set(),
    },
    "06. Design/Drawings": {
        "keywords": ["design", "diagram", "taglist"],
        "extensions": set(),
        "categories": ["Design"],
    },
    "06. Design/Architecture": {
        "keywords": ["architecture"],
        "extensions": set(),
    },
    "07. Testing & Commissioning/Test Plans": {
        "keywords": ["testplan", "testcase"],
        "extensions": set(),
    },
    "07. Testing & Commissioning/Commissioning": {
        "keywords": ["commissioning", "acceptance", "punchlist", "snag"],
        "extensions": set(),
    },
    "08. Handover/As-Builts": {
        "keywords": ["handover", "asbuilt", "as-built"],
        "extensions": set(),
    },
    "08. Handover/Training": {
        "keywords": ["training"],
        "extensions": set(),
    },
    "09. Support/Incidents": {
        "keywords": ["incident", "rootcause"],
        "extensions": set(),
    },
    "09. Support/Tickets": {
        "keywords": ["support", "ticket"],
        "extensions": set(),
    },
}

# --- Derived maps (auto-built) ---

EXTENSION_MAP: dict[str, str] = {}
CLIENT_KEYWORD_MAP: dict[str, str] = {}
CLIENT_EXTENSION_MAP: dict[str, str] = {}
CLIENT_PROJECT_MAP: dict[str, dict[str, str]] = {}


def _rebuild_maps():
    global EXTENSION_MAP, CLIENT_KEYWORD_MAP, CLIENT_EXTENSION_MAP, CLIENT_PROJECT_MAP
    EXTENSION_MAP = {}
    for cat, exts in CATEGORIES.items():
        for ext in exts:
            EXTENSION_MAP[ext] = cat
    CLIENT_KEYWORD_MAP = {}
    for subcat, rules in CLIENT_SUBCATEGORIES.items():
        for kw in rules.get("keywords", []):
            CLIENT_KEYWORD_MAP[kw.lower()] = subcat
        for pattern in rules.get("regex_rules", []):
            if pattern not in REGEX_RULES:
                logging.getLogger("fileSorter").warning(
                    "Client sub-category %s references a missing regex rule: %s", subcat, pattern
                )
    CLIENT_EXTENSION_MAP = {}
    for subcat, rules in CLIENT_SUBCATEGORIES.items():
        exts = set(rules.get("extensions", set()))
        for cat_ref in rules.get("categories", []):
            if cat_ref in CATEGORIES:
                exts |= CATEGORIES[cat_ref]
        for ext in exts:
            CLIENT_EXTENSION_MAP[ext] = subcat
    CLIENT_PROJECT_MAP = {}
    for client, projects in CLIENT_PROJECTS.items():
        kw_map = {}
        for proj_name, keywords in projects.items():
            for kw in keywords:
                kw_map[kw.lower()] = proj_name
        CLIENT_PROJECT_MAP[client] = kw_map


_rebuild_maps()

# Snapshot defaults for reset
_DEFAULTS = {
    "downloads_folder": str(DOWNLOADS_FOLDER),
    "debounce_seconds": DEBOUNCE_SECONDS,
    "notifications_enabled": NOTIFICATIONS_ENABLED,
    "sweep_cron": SWEEP_CRON,
    "watched_folders": copy.deepcopy(WATCHED_FOLDERS),
    "categories": {k: sorted(v) for k, v in CATEGORIES.items()},
    "category_regex_rules": copy.deepcopy(CATEGORY_REGEX_RULES),
    "clients": copy.deepcopy(CLIENTS),
    "client_projects": copy.deepcopy(CLIENT_PROJECTS),
    "client_project_regex": copy.deepcopy(CLIENT_PROJECT_REGEX),
    "client_folder_order": list(CLIENT_FOLDER_ORDER),
    "client_folder_depth": CLIENT_FOLDER_DEPTH,
    "client_nested_folder_order": copy.deepcopy(CLIENT_NESTED_FOLDER_ORDER),
    "client_subcategories": {
        k: {
            "keywords": list(v["keywords"]),
            "extensions": sorted(v.get("extensions", set())),
            "categories": list(v.get("categories", [])),
            "regex_rules": list(v.get("regex_rules", [])),
        }
        for k, v in CLIENT_SUBCATEGORIES.items()
    },
    "ignore_list": list(IGNORE_LIST),
    "regex_rules": dict(REGEX_RULES),
}


def _load_json_config() -> dict:
    """Load config.json if it exists, return empty dict otherwise."""
    log = logging.getLogger("fileSorter")
    if not CONFIG_JSON.is_file():
        return {}
    try:
        data = json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        log.warning("config.json has invalid JSON, skipping: %s", e)
        return {}
    except OSError as e:
        log.warning("Could not read config.json: %s", e)
        return {}
    if not isinstance(data, dict):
        log.warning("config.json must be a JSON object, skipping")
        return {}
    try:
        validate_overrides(data)
    except ValueError as e:
        log.warning("config.json has invalid settings, skipping: %s", e)
        return {}
    _auto_fix_paths(data, log)
    return data


def _auto_fix_paths(data: dict, log):
    """Replace paths from another PC's home dir with the local home dir."""
    local_home = str(Path.home())
    local_downloads = str(Path.home() / "Downloads")

    def fix_path(original: str, label: str) -> str:
        p = Path(original)
        if p.is_dir():
            return original
        # Try substituting the home directory portion
        try:
            parts = Path(original).parts
            # Windows paths: C:\Users\<username>\...
            if len(parts) >= 4 and parts[1].lower() == "users":
                relative = str(Path(*parts[3:]))
                candidate = Path(local_home) / relative
                if candidate.is_dir():
                    log.info("config.json: %s auto-fixed: %s -> %s", label, original, candidate)
                    return str(candidate)
        except (ValueError, IndexError):
            pass
        log.warning("config.json: %s does not exist: %s — update via dashboard", label, original)
        return original

    if "downloads_folder" in data:
        data["downloads_folder"] = fix_path(data["downloads_folder"], "downloads_folder")
    if "watched_folders" in data:
        for i, wf in enumerate(data["watched_folders"]):
            if isinstance(wf, dict) and "path" in wf:
                wf["path"] = fix_path(wf["path"], f"watched_folders[{i}].path")
            if isinstance(wf, dict) and wf.get("output"):
                wf["output"] = fix_path(wf["output"], f"watched_folders[{i}].output")


def export_json_config(path: Path = None) -> Path:
    """Export current settings to config.json (or a custom path)."""
    target = path or CONFIG_JSON
    data = {
        "downloads_folder": str(DOWNLOADS_FOLDER),
        "debounce_seconds": DEBOUNCE_SECONDS,
        "notifications_enabled": NOTIFICATIONS_ENABLED,
        "sweep_cron": SWEEP_CRON,
        "watched_folders": copy.deepcopy(WATCHED_FOLDERS),
        "categories": {k: sorted(v) for k, v in CATEGORIES.items()},
        "category_regex_rules": copy.deepcopy(CATEGORY_REGEX_RULES),
        "clients": copy.deepcopy(CLIENTS),
        "client_projects": copy.deepcopy(CLIENT_PROJECTS),
        "client_project_regex": copy.deepcopy(CLIENT_PROJECT_REGEX),
        "client_folder_order": list(CLIENT_FOLDER_ORDER),
        "client_folder_depth": CLIENT_FOLDER_DEPTH,
        "client_nested_folder_order": copy.deepcopy(CLIENT_NESTED_FOLDER_ORDER),
        "client_subcategories": {
            k: {
                "keywords": list(v["keywords"]),
                "extensions": sorted(v.get("extensions", set())),
                "categories": list(v.get("categories", [])),
                "regex_rules": list(v.get("regex_rules", [])),
            }
            for k, v in CLIENT_SUBCATEGORIES.items()
        },
        "ignore_list": list(IGNORE_LIST),
        "regex_rules": dict(REGEX_RULES),
    }
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def _apply_overrides(overrides: dict):
    """Apply a dict of setting overrides to the module globals."""
    global DOWNLOADS_FOLDER, DEBOUNCE_SECONDS, NOTIFICATIONS_ENABLED, SWEEP_CRON
    global CATEGORIES, CATEGORY_REGEX_RULES, CLIENTS, CLIENT_PROJECTS, CLIENT_PROJECT_REGEX, CLIENT_SUBCATEGORIES
    global IGNORE_LIST, REGEX_RULES, WATCHED_FOLDERS, CLIENT_FOLDER_ORDER
    global CLIENT_FOLDER_DEPTH, CLIENT_NESTED_FOLDER_ORDER

    validate_overrides(overrides)

    if "downloads_folder" in overrides:
        DOWNLOADS_FOLDER = Path(overrides["downloads_folder"])
    if "debounce_seconds" in overrides:
        DEBOUNCE_SECONDS = overrides["debounce_seconds"]
    if "notifications_enabled" in overrides:
        NOTIFICATIONS_ENABLED = overrides["notifications_enabled"]
    if "sweep_cron" in overrides:
        SWEEP_CRON = overrides["sweep_cron"]
    if "categories" in overrides:
        CATEGORIES = {k: set(v) for k, v in overrides["categories"].items()}
    if "category_regex_rules" in overrides:
        CATEGORY_REGEX_RULES = copy.deepcopy(overrides["category_regex_rules"])
    if "clients" in overrides:
        CLIENTS = overrides["clients"]
    if "client_projects" in overrides:
        CLIENT_PROJECTS = overrides["client_projects"]
    if "client_project_regex" in overrides:
        CLIENT_PROJECT_REGEX = copy.deepcopy(overrides["client_project_regex"])
    if "client_folder_order" in overrides:
        CLIENT_FOLDER_ORDER = list(overrides["client_folder_order"])
    if "client_folder_depth" in overrides:
        CLIENT_FOLDER_DEPTH = overrides["client_folder_depth"]
    if "client_nested_folder_order" in overrides:
        CLIENT_NESTED_FOLDER_ORDER = copy.deepcopy(overrides["client_nested_folder_order"])
    if "client_subcategories" in overrides:
        CLIENT_SUBCATEGORIES = {
            k: {
                "keywords": v.get("keywords", []),
                "extensions": set(v.get("extensions", [])),
                "categories": list(v.get("categories", [])),
                "regex_rules": list(v.get("regex_rules", [])),
            }
            for k, v in overrides["client_subcategories"].items()
        }
    if "ignore_list" in overrides:
        IGNORE_LIST = overrides["ignore_list"]
    if "regex_rules" in overrides:
        REGEX_RULES = overrides["regex_rules"]
    if "watched_folders" in overrides:
        WATCHED_FOLDERS = overrides["watched_folders"]


def validate_overrides(overrides: dict) -> None:
    """Raise ValueError if any recognized setting has an invalid shape or value."""
    if not isinstance(overrides, dict):
        raise ValueError("settings must be an object")

    def require_string(value, label, allow_empty=False):
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise ValueError(f"{label} must be a {'string' if allow_empty else 'non-empty string'}")

    def require_string_list(value, label):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError(f"{label} must be a list of strings")

    if "downloads_folder" in overrides:
        require_string(overrides["downloads_folder"], "downloads_folder")
    if "debounce_seconds" in overrides:
        value = overrides["debounce_seconds"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 60:
            raise ValueError("debounce_seconds must be a number between 1 and 60")
    if "notifications_enabled" in overrides and not isinstance(overrides["notifications_enabled"], bool):
        raise ValueError("notifications_enabled must be a boolean")
    if "sweep_cron" in overrides:
        value = overrides["sweep_cron"]
        require_string(value, "sweep_cron", allow_empty=True)
        if value.strip():
            try:
                croniter(value.strip())
            except (ValueError, KeyError) as e:
                raise ValueError(f"sweep_cron is not a valid cron expression: {value}") from e
    if "categories" in overrides:
        categories = overrides["categories"]
        if not isinstance(categories, dict):
            raise ValueError("categories must be an object")
        for name, extensions in categories.items():
            require_string(name, "category name")
            require_string_list(extensions, f"categories['{name}']")
    if "category_regex_rules" in overrides:
        links = overrides["category_regex_rules"]
        if not isinstance(links, dict):
            raise ValueError("category_regex_rules must be an object")
        for name, patterns in links.items():
            require_string(name, "category name")
            require_string_list(patterns, f"category_regex_rules['{name}']")
    if "clients" in overrides:
        clients = overrides["clients"]
        if not isinstance(clients, dict):
            raise ValueError("clients must be an object")
        for name, keywords in clients.items():
            require_string(name, "client name")
            require_string_list(keywords, f"clients['{name}']")
    if "client_projects" in overrides:
        projects = overrides["client_projects"]
        if not isinstance(projects, dict):
            raise ValueError("client_projects must be an object")
        for client, client_projects in projects.items():
            require_string(client, "client name")
            if not isinstance(client_projects, dict):
                raise ValueError(f"client_projects['{client}'] must be an object")
            for name, keywords in client_projects.items():
                require_string(name, "project name")
                require_string_list(keywords, f"client_projects['{client}']['{name}']")
    if "client_project_regex" in overrides:
        project_regex = overrides["client_project_regex"]
        if not isinstance(project_regex, dict):
            raise ValueError("client_project_regex must be an object")
        for client, projects in project_regex.items():
            require_string(client, "client name")
            if not isinstance(projects, dict):
                raise ValueError(f"client_project_regex['{client}'] must be an object")
            for name, patterns in projects.items():
                require_string(name, "project name")
                require_string_list(patterns, f"client_project_regex['{client}']['{name}']")
    if "client_folder_order" in overrides:
        order = overrides["client_folder_order"]
        require_string_list(order, "client_folder_order")
        if any(not name.strip() for name in order) or len(set(order)) != len(order):
            raise ValueError("client_folder_order must contain unique non-empty folder names")
    if "client_folder_depth" in overrides:
        depth = overrides["client_folder_depth"]
        if isinstance(depth, bool) or not isinstance(depth, int) or depth < 1:
            raise ValueError("client_folder_depth must be a positive integer")
    if "client_nested_folder_order" in overrides:
        nested = overrides["client_nested_folder_order"]
        if not isinstance(nested, dict):
            raise ValueError("client_nested_folder_order must be an object")
        for parent, children in nested.items():
            require_string(parent, "client nested folder parent")
            require_string_list(children, f"client_nested_folder_order['{parent}']")
            if any(not child.strip() or "/" in child for child in children) or len(set(children)) != len(children):
                raise ValueError(f"client_nested_folder_order['{parent}'] must contain unique folder names")
    if "client_subcategories" in overrides:
        subcategories = overrides["client_subcategories"]
        if not isinstance(subcategories, dict):
            raise ValueError("client_subcategories must be an object")
        for name, rules in subcategories.items():
            require_string(name, "client sub-category name")
            if not isinstance(rules, dict):
                raise ValueError(f"client_subcategories['{name}'] must be an object")
            for key in ("keywords", "extensions", "categories", "regex_rules"):
                if key in rules:
                    require_string_list(rules[key], f"client_subcategories['{name}']['{key}']")
            for pattern in rules.get("regex_rules", []):
                try:
                    re.compile(pattern)
                except re.error as e:
                    raise ValueError(f"client_subcategories['{name}'] has invalid regex '{pattern}': {e}") from e
    if "ignore_list" in overrides:
        require_string_list(overrides["ignore_list"], "ignore_list")
    if "regex_rules" in overrides:
        rules = overrides["regex_rules"]
        if not isinstance(rules, dict):
            raise ValueError("regex_rules must be an object")
        for pattern, folder in rules.items():
            require_string(pattern, "regex pattern", allow_empty=True)
            require_string(folder, f"regex_rules['{pattern}']", allow_empty=True)
            if folder and not folder.strip():
                raise ValueError(f"regex_rules['{pattern}'] folder must be empty or non-blank")
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"regex_rules has invalid pattern '{pattern}': {e}") from e
    if "watched_folders" in overrides:
        folders = overrides["watched_folders"]
        if not isinstance(folders, list):
            raise ValueError("watched_folders must be a list")
        rule_keys = {"ignore_list", "client_match", "regex_rules", "extension_categories"}
        for i, folder in enumerate(folders):
            if not isinstance(folder, dict):
                raise ValueError(f"watched_folders[{i}] must be an object")
            require_string(folder.get("path"), f"watched_folders[{i}].path")
            if "output" in folder:
                require_string(folder["output"], f"watched_folders[{i}].output", allow_empty=True)
            if "enabled" in folder and not isinstance(folder["enabled"], bool):
                raise ValueError(f"watched_folders[{i}].enabled must be a boolean")
            if "rules" in folder:
                rules = folder["rules"]
                if not isinstance(rules, dict) or set(rules) - rule_keys:
                    raise ValueError(f"watched_folders[{i}].rules has invalid keys")
                if not all(isinstance(value, bool) for value in rules.values()):
                    raise ValueError(f"watched_folders[{i}].rules values must be booleans")
    if "active_profile" in overrides:
        require_string(overrides["active_profile"], "active_profile")


def validate_regex_references(subcategories: dict, regex_rules: dict) -> None:
    for name, rules in subcategories.items():
        for pattern in rules.get("regex_rules", []):
            if pattern not in regex_rules:
                raise ValueError(f"client_subcategories['{name}'] references missing regex rule '{pattern}'")


def validate_project_regex_references(project_regex: dict, clients: dict, projects: dict, regex_rules: dict) -> None:
    for client, entries in project_regex.items():
        if client not in clients:
            raise ValueError(f"client_project_regex references unknown client '{client}'")
        for project, patterns in entries.items():
            if project not in projects.get(client, {}):
                raise ValueError(f"client_project_regex references unknown project '{client}/{project}'")
            for pattern in patterns:
                if pattern not in regex_rules:
                    raise ValueError(f"client_project_regex['{client}']['{project}'] references missing regex rule '{pattern}'")


def validate_category_regex_references(links: dict, categories: dict, regex_rules: dict) -> None:
    owners: dict[str, str] = {}
    for category, patterns in links.items():
        if category not in categories:
            raise ValueError(f"category_regex_rules references unknown category '{category}'")
        for pattern in patterns:
            if pattern not in regex_rules:
                raise ValueError(f"category_regex_rules['{category}'] references missing regex rule '{pattern}'")
            if pattern in owners and owners[pattern] != category:
                raise ValueError(f"Regex rule '{pattern}' is linked to multiple file categories")
            owners[pattern] = category


def client_folder_name(name: str) -> str:
    return re.sub(r"^\d+\.\s+", "", name)


def validate_client_folder_order(subcategories: dict, order: list[str]) -> None:
    if not order:
        return
    folders = {name.split("/", 1)[0] for name in subcategories}
    if set(order) != folders:
        raise ValueError("client_folder_order must include each client sub-category folder exactly once")
    labels = [client_folder_name(name).casefold() for name in order]
    if any(not name.strip() for name in labels) or len(set(labels)) != len(labels):
        raise ValueError("Client folder names must be distinct after removing numeric prefixes")


def client_folder_children(subcategories: dict) -> dict[str, list[str]]:
    children: dict[str, list[str]] = {}
    for path in subcategories:
        parts = path.split("/")
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            siblings = children.setdefault(parent, [])
            if parts[index] not in siblings:
                siblings.append(parts[index])
    return children


def validate_nested_client_folder_order(
    subcategories: dict, nested: dict[str, list[str]], depth: int, enabled: bool
) -> None:
    children = client_folder_children(subcategories)
    for parent, order in nested.items():
        if parent not in children or any(name not in children[parent] for name in order):
            raise ValueError(f"client_nested_folder_order['{parent}'] contains unknown folders")
    if enabled:
        for parent, siblings in children.items():
            if len(parent.split("/")) >= depth:
                continue
            labels = [client_folder_name(name).casefold() for name in siblings]
            if any(not name.strip() for name in labels) or len(set(labels)) != len(labels):
                raise ValueError(f"Folders under '{parent}' must be distinct after removing numeric prefixes")


def validate_layered_regex_references(overrides: dict) -> None:
    json_settings = _load_json_config()
    subcategories = overrides.get(
        "client_subcategories",
        json_settings.get("client_subcategories", _DEFAULTS["client_subcategories"]),
    )
    regex_rules = overrides.get(
        "regex_rules", json_settings.get("regex_rules", _DEFAULTS["regex_rules"])
    )
    validate_regex_references(subcategories, regex_rules)
    project_regex = overrides.get(
        "client_project_regex", json_settings.get("client_project_regex", _DEFAULTS["client_project_regex"])
    )
    clients = overrides.get("clients", json_settings.get("clients", _DEFAULTS["clients"]))
    projects = overrides.get("client_projects", json_settings.get("client_projects", _DEFAULTS["client_projects"]))
    validate_project_regex_references(project_regex, clients, projects, regex_rules)
    categories = overrides.get("categories", json_settings.get("categories", _DEFAULTS["categories"]))
    category_regex = overrides.get(
        "category_regex_rules", json_settings.get("category_regex_rules", _DEFAULTS["category_regex_rules"])
    )
    validate_category_regex_references(category_regex, categories, regex_rules)
    order = overrides.get(
        "client_folder_order", json_settings.get("client_folder_order", _DEFAULTS["client_folder_order"])
    )
    validate_client_folder_order(subcategories, order)
    nested = overrides.get(
        "client_nested_folder_order",
        json_settings.get("client_nested_folder_order", _DEFAULTS["client_nested_folder_order"]),
    )
    depth = overrides.get(
        "client_folder_depth", json_settings.get("client_folder_depth", _DEFAULTS["client_folder_depth"])
    )
    validate_nested_client_folder_order(subcategories, nested, depth, bool(order))


def load_overrides():
    """Reset to code defaults, then apply config.json, then DB overrides."""
    global DOWNLOADS_FOLDER, DEBOUNCE_SECONDS, NOTIFICATIONS_ENABLED, SWEEP_CRON
    global CATEGORIES, CATEGORY_REGEX_RULES, CLIENTS, CLIENT_PROJECTS, CLIENT_PROJECT_REGEX, CLIENT_SUBCATEGORIES
    global IGNORE_LIST, REGEX_RULES, WATCHED_FOLDERS, CLIENT_FOLDER_ORDER
    global CLIENT_FOLDER_DEPTH, CLIENT_NESTED_FOLDER_ORDER

    DOWNLOADS_FOLDER = Path(_DEFAULTS["downloads_folder"])
    DEBOUNCE_SECONDS = _DEFAULTS["debounce_seconds"]
    NOTIFICATIONS_ENABLED = _DEFAULTS["notifications_enabled"]
    SWEEP_CRON = _DEFAULTS["sweep_cron"]
    CATEGORIES = {k: set(v) for k, v in _DEFAULTS["categories"].items()}
    CATEGORY_REGEX_RULES = copy.deepcopy(_DEFAULTS["category_regex_rules"])
    CLIENTS = copy.deepcopy(_DEFAULTS["clients"])
    CLIENT_PROJECTS = copy.deepcopy(_DEFAULTS["client_projects"])
    CLIENT_PROJECT_REGEX = copy.deepcopy(_DEFAULTS["client_project_regex"])
    CLIENT_FOLDER_ORDER = list(_DEFAULTS["client_folder_order"])
    CLIENT_FOLDER_DEPTH = _DEFAULTS["client_folder_depth"]
    CLIENT_NESTED_FOLDER_ORDER = copy.deepcopy(_DEFAULTS["client_nested_folder_order"])
    CLIENT_SUBCATEGORIES = {
        k: {
            "keywords": list(v["keywords"]),
            "extensions": set(v.get("extensions", [])),
            "categories": list(v.get("categories", [])),
            "regex_rules": list(v.get("regex_rules", [])),
        }
        for k, v in _DEFAULTS["client_subcategories"].items()
    }
    IGNORE_LIST = list(_DEFAULTS["ignore_list"])
    REGEX_RULES = dict(_DEFAULTS["regex_rules"])
    WATCHED_FOLDERS = copy.deepcopy(_DEFAULTS["watched_folders"])

    _apply_overrides(_load_json_config())

    try:
        import db
        db_overrides = db.get_all_settings()
    except (ImportError, OSError, sqlite3.Error, json.JSONDecodeError) as e:
        logging.getLogger("fileSorter").warning("Could not load database settings: %s", e)
    else:
        try:
            _apply_overrides(db_overrides)
        except ValueError as e:
            logging.getLogger("fileSorter").warning("Database settings are invalid, skipping: %s", e)

    validate_client_folder_order(CLIENT_SUBCATEGORIES, CLIENT_FOLDER_ORDER)
    validate_nested_client_folder_order(
        CLIENT_SUBCATEGORIES, CLIENT_NESTED_FOLDER_ORDER, CLIENT_FOLDER_DEPTH, bool(CLIENT_FOLDER_ORDER)
    )
    validate_project_regex_references(CLIENT_PROJECT_REGEX, CLIENTS, CLIENT_PROJECTS, REGEX_RULES)
    validate_category_regex_references(CATEGORY_REGEX_RULES, CATEGORIES, REGEX_RULES)
    _rebuild_maps()
