import sys
from types import SimpleNamespace

import config
import db
import main
import tray


def test_tray_command_starts_without_watching(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["main.py", "tray"])
    monkeypatch.setattr(db, "init_db", lambda: None)
    monkeypatch.setattr(config, "load_overrides", lambda: None)
    monkeypatch.setattr(main, "setup_logging", lambda log_dir: None)
    monkeypatch.setitem(sys.modules, "tray", SimpleNamespace(run=lambda **kwargs: calls.append(kwargs)))

    main.main()

    assert calls == [{"start_watcher": False, "dashboard": True}]


def test_tray_run_defaults_to_paused_and_can_start_explicitly(monkeypatch):
    calls = []
    monkeypatch.setattr(tray, "_icon", None)
    monkeypatch.setattr(db, "init_db", lambda: None)
    monkeypatch.setattr(config, "load_overrides", lambda: None)
    monkeypatch.setattr(tray, "setup_logging", lambda log_dir: None)
    monkeypatch.setattr(tray, "_start_cron", lambda: None)
    monkeypatch.setattr(tray, "_start_watcher", lambda: calls.append("watching"))
    monkeypatch.setattr(tray, "Icon", lambda *args: SimpleNamespace(run=lambda: None))

    tray.run(dashboard=False)
    assert calls == []

    tray.run(start_watcher=True, dashboard=False)
    assert calls == ["watching"]
