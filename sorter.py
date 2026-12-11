import fnmatch
import hashlib
import logging
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path

import config
import db
import notify

log = logging.getLogger("fileSorter")
_destination_lock = threading.Lock()


def is_locked(path: Path) -> bool:
    try:
        os.rename(str(path), str(path))
        return False
    except (PermissionError, OSError):
        return True


def is_temp_file(path: Path) -> bool:
    return path.suffix.lower() in config.TEMP_EXTENSIONS


def is_ignored(path: Path) -> bool:
    name = path.name
    for pattern in config.IGNORE_LIST:
        if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(name.lower(), pattern.lower()):
            return True
    return False


def get_regex_category(path: Path) -> str | None:
    if not config.REGEX_RULES:
        return None
    name = path.name
    for pattern, folder in config.REGEX_RULES.items():
        if folder and re.search(pattern, name):
            return folder
    return None


def match_category_regex(path: Path) -> tuple[str | None, str | None]:
    for pattern in config.REGEX_RULES:
        for category, patterns in config.CATEGORY_REGEX_RULES.items():
            if pattern in patterns and re.search(pattern, path.name):
                return category, pattern
    return None, None


def get_category(path: Path) -> str | None:
    return config.EXTENSION_MAP.get(path.suffix.lower())


def get_client(path: Path) -> str | None:
    name_lower = path.name.lower()
    for client, keywords in config.CLIENTS.items():
        for keyword in keywords:
            if keyword.lower() in name_lower:
                return client
    return None


def get_client_project(path: Path, client: str) -> str | None:
    project_map = config.CLIENT_PROJECT_MAP.get(client, {})
    name_lower = path.stem.lower()
    for keyword, project in project_map.items():
        if keyword in name_lower:
            return project
    return None


def resolve_client_project(path: Path, use_regex: bool = True) -> tuple[str | None, str | None, str | None, str | None]:
    client = get_client(path)
    project = get_client_project(path, client) if client else None
    matches: dict[tuple[str, str], str] = {}
    if use_regex:
        for rule_client, projects in config.CLIENT_PROJECT_REGEX.items():
            for rule_project, patterns in projects.items():
                for pattern in patterns:
                    if re.search(pattern, path.name):
                        matches.setdefault((rule_client, rule_project), pattern)
    if len(matches) > 1:
        targets = ", ".join(f"{cl}/{proj}" for cl, proj in matches)
        return None, None, None, f"Ambiguous project regex matches: {targets}"
    if matches:
        (rule_client, rule_project), pattern = next(iter(matches.items()))
        if client and (client != rule_client or (project and project != rule_project)):
            return None, None, None, f"Project regex conflicts with client/project keyword: {rule_client}/{rule_project}"
        return rule_client, rule_project, f"regex '{pattern}'", None
    if client and project:
        for keyword, target in config.CLIENT_PROJECT_MAP[client].items():
            if target == project and keyword in path.stem.lower():
                return client, project, f"keyword '{keyword}'", None
    return client, project, None, None


def match_client_subcategory(path: Path, use_regex: bool = True) -> tuple[str | None, str | None, str | None]:
    name_lower = path.stem.lower()
    for keyword, subcategory in config.CLIENT_KEYWORD_MAP.items():
        if keyword in name_lower:
            return subcategory, "keyword", keyword
    if use_regex:
        for subcategory, rules in config.CLIENT_SUBCATEGORIES.items():
            for pattern in rules.get("regex_rules", []):
                if pattern in config.REGEX_RULES and re.search(pattern, path.name):
                    return subcategory, "regex", pattern
        for subcategory, rules in config.CLIENT_SUBCATEGORIES.items():
            for category in rules.get("categories", []):
                for pattern in config.CATEGORY_REGEX_RULES.get(category, []):
                    if re.search(pattern, path.name):
                        return subcategory, "category regex", pattern
    subcategory = config.CLIENT_EXTENSION_MAP.get(path.suffix.lower())
    return subcategory, "extension" if subcategory else None, path.suffix.lower() if subcategory else None


def get_client_subcategory(path: Path, use_regex: bool = True) -> str | None:
    return match_client_subcategory(path, use_regex)[0]


def client_subcategory_destination(subcategory: str) -> str:
    if not config.CLIENT_FOLDER_ORDER:
        return subcategory
    parts = subcategory.split("/")
    numbered = [f"{config.CLIENT_FOLDER_ORDER.index(parts[0]) + 1:02d}. {config.client_folder_name(parts[0])}"]
    children = (
        config.client_folder_children(config.CLIENT_SUBCATEGORIES)
        if config.CLIENT_FOLDER_DEPTH > 1 and len(parts) > 1 else {}
    )
    for index, name in enumerate(parts[1:], start=1):
        if index < config.CLIENT_FOLDER_DEPTH:
            parent = "/".join(parts[:index])
            siblings = children[parent]
            ordered = config.CLIENT_NESTED_FOLDER_ORDER.get(parent, [])
            ordered = ordered + [sibling for sibling in siblings if sibling not in ordered]
            name = f"{ordered.index(name) + 1:02d}. {config.client_folder_name(name)}"
        numbered.append(name)
    return "/".join(numbered)


def resolve_duplicate(dest: Path, max_attempts: int = 1000) -> Path:
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    for counter in range(1, max_attempts + 1):
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
    raise OSError(f"Could not find a unique name for {dest.name} after {max_attempts} attempts")


def _move_to_unique_destination(src: Path, dest: Path) -> Path:
    with _destination_lock, _lock_destination_directory(dest.parent):
        final_dest = resolve_duplicate(dest)
        shutil.move(str(src), str(final_dest))
    return final_dest


@contextmanager
def _lock_destination_directory(directory: Path) -> Iterator[None]:
    # Keep one lock file per destination directory so separate app processes coordinate too.
    lock_root = Path(tempfile.gettempdir()) / "fileSorter-move-locks"
    lock_root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(directory.resolve())))).hexdigest()
    lock_path = lock_root / f"{key}.lock"
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


_DUP_RE = re.compile(r"^(.+?) \((\d+)\)(\.[^.]+)?$")


def find_duplicates(base: Path = None) -> list[dict]:
    """Scan sorted subfolders for files with (N) suffixes and group them."""
    if base is None:
        base = config.DOWNLOADS_FOLDER
    groups: dict[str, list[dict]] = {}
    for dirpath, _, filenames in os.walk(base):
        dp = Path(dirpath)
        if dp == base:
            continue
        for name in filenames:
            m = _DUP_RE.match(name)
            if not m:
                continue
            original_stem, _num, ext = m.groups()
            ext = ext or ""
            original_name = original_stem + ext
            key = str(dp / original_name)
            fp = dp / name
            try:
                stat = fp.stat()
            except OSError:
                continue
            if key not in groups:
                orig_path = dp / original_name
                orig_info = None
                if orig_path.exists():
                    try:
                        os_ = orig_path.stat()
                        orig_info = {
                            "path": str(orig_path),
                            "name": original_name,
                            "size": os_.st_size,
                            "modified": os_.st_mtime,
                        }
                    except OSError:
                        pass
                groups[key] = {"original": orig_info, "duplicates": []}
            groups[key]["duplicates"].append({
                "path": str(fp),
                "name": name,
                "size": stat.st_size,
                "modified": stat.st_mtime,
            })
    result = []
    for key, group in groups.items():
        group["duplicates"].sort(key=lambda d: d["name"])
        folder = str(Path(key).parent.relative_to(base))
        result.append({"key": key, "folder": folder, **group})
    result.sort(key=lambda g: g["folder"])
    return result


def dry_run(filename: str, rules: dict = None) -> dict | None:
    """Dry-run: return where a file would be sorted without moving it."""
    if rules is None:
        rules = {"ignore_list": True, "client_match": True,
                 "regex_rules": True, "extension_categories": True}
    path = Path(filename)
    if is_temp_file(path):
        return {"skipped": True, "reason": "Temp file"}
    if path.name.startswith("."):
        return {"skipped": True, "reason": "Dot file"}
    if rules.get("ignore_list", True) and is_ignored(path):
        return {"skipped": True, "reason": "Ignore list"}

    client, project, _, error = (resolve_client_project(path, rules.get("regex_rules", True))
                                  if rules.get("client_match", True) else (None, None, None, None))
    if error:
        return {"skipped": True, "reason": error}

    if client:
        subcategory = get_client_subcategory(path, rules.get("regex_rules", True))
        dest_parts = [client]
        if project:
            dest_parts.append(project)
        if subcategory:
            dest_parts.append(client_subcategory_destination(subcategory))
        return {"category": client, "rule": "Client Match",
                "dest": "/".join(dest_parts), "skipped": False}

    if rules.get("regex_rules", True):
        regex_cat = get_regex_category(path)
    else:
        regex_cat = None
    if regex_cat:
        return {"category": regex_cat, "rule": "Regex Rule",
                "dest": regex_cat, "skipped": False}

    if not rules.get("extension_categories", True):
        return {"skipped": True, "reason": "Extension categories disabled"}
    if rules.get("regex_rules", True):
        cat, _ = match_category_regex(path)
        if cat:
            return {"category": cat, "rule": "Category Regex",
                    "dest": cat, "skipped": False}
    cat = get_category(path)
    if cat is None:
        return {"skipped": True, "reason": "Unknown extension"}
    return {"category": cat, "rule": "Extension",
            "dest": cat, "skipped": False}


def sort_file(path: Path, base: Path = None, rules: dict = None) -> Path | None:
    if base is None:
        base = config.DOWNLOADS_FOLDER
    if rules is None:
        rules = {"ignore_list": True, "client_match": True,
                 "regex_rules": True, "extension_categories": True}
    if not path.is_file():
        return None
    if is_temp_file(path):
        return None
    if path.name.startswith("."):
        return None
    if rules.get("ignore_list", True) and is_ignored(path):
        return None
    if is_locked(path):
        log.debug("Skipped %s: file is open by another process", path.name)
        return None

    client, project, _, error = (resolve_client_project(path, rules.get("regex_rules", True))
                                  if rules.get("client_match", True) else (None, None, None, None))
    if error:
        log.warning("Skipped %s: %s", path.name, error)
        return None
    rule = ""
    if client:
        subcategory = get_client_subcategory(path, rules.get("regex_rules", True))
        client_dir = base / client
        if project:
            client_dir = client_dir / project
        if subcategory:
            dest_dir = client_dir / client_subcategory_destination(subcategory)
        else:
            dest_dir = client_dir
        category = client
        rule = "Client Match"
    else:
        if rules.get("regex_rules", True):
            regex_cat = get_regex_category(path)
        else:
            regex_cat = None
        if regex_cat:
            dest_dir = base / regex_cat
            category = regex_cat
            rule = "Regex Rule"
        else:
            if not rules.get("extension_categories", True):
                return None
            cat, _ = match_category_regex(path) if rules.get("regex_rules", True) else (None, None)
            rule = "Category Regex" if cat else "Extension"
            if not cat:
                cat = get_category(path)
            if cat is None:
                return None
            dest_dir = base / cat
            category = cat

    dest_dir.mkdir(parents=True, exist_ok=True)

    try:
        dest = _move_to_unique_destination(path, dest_dir / path.name)
    except (PermissionError, OSError) as e:
        log.warning("Skipped %s: %s", path.name, e)
        return None

    db.record_move(path, dest, category, rule)
    log.info("Moved: %s -> %s", path.name, dest.relative_to(base))
    return dest


def undo(count: int = 1) -> int:
    records = db.get_pending_undos(count)
    if not records:
        log.info("Nothing to undo")
        return 0

    undone = 0
    for record in records:
        dest = Path(record["dest"])
        src = Path(record["src"])

        if not dest.exists():
            log.warning("Skipped undo: %s no longer exists", dest.name)
            continue

        src.parent.mkdir(parents=True, exist_ok=True)
        try:
            src_final = _move_to_unique_destination(dest, src)
        except (PermissionError, OSError) as e:
            log.warning("Skipped undo %s: %s", dest.name, e)
            continue

        db.mark_undone(record["id"])
        log.info("Undone: %s -> %s", dest.name, src_final)
        undone += 1

    return undone


def undo_selected(move_ids: list[int]) -> int:
    undone = 0
    for move_id in move_ids:
        record = db.get_move(move_id)
        if not record or record["undone"]:
            continue
        dest = Path(record["dest"])
        src = Path(record["src"])

        if not dest.exists():
            log.warning("Skipped undo: %s no longer exists", dest.name)
            continue

        src.parent.mkdir(parents=True, exist_ok=True)
        try:
            src_final = _move_to_unique_destination(dest, src)
        except (PermissionError, OSError) as e:
            log.warning("Skipped undo %s: %s", dest.name, e)
            continue

        db.mark_undone(move_id)
        log.info("Undone: %s -> %s", dest.name, src_final)
        undone += 1

    return undone


def sweep(base: Path = None, output: Path = None, rules: dict = None) -> int:
    if base is None:
        base = config.DOWNLOADS_FOLDER
    if output is None:
        output = base
    count = 0
    for item in list(base.iterdir()):
        if item.is_file():
            if sort_file(item, output, rules):
                count += 1
    if count:
        db.record_sweep(count)
        notify.sweep_complete(count)
    return count
