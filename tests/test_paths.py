# Tests for paths.py: user data dir resolution, env overrides, legacy migration and output dir.

from identity_generator import paths


def test_user_data_dir_honors_IDENTITY_HOME(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path / "data"))
    assert paths.user_data_dir() == tmp_path / "data"


def test_output_dir_is_cwd(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert paths.output_dir() == tmp_path


def test_resolve_state_file_env_override(tmp_path, monkeypatch):
    target = tmp_path / "custom.json"
    monkeypatch.setenv("IDENTITY_HISTORY_FILE", str(target))
    assert paths.resolve_state_file("history.json", "IDENTITY_HISTORY_FILE") == target


def test_resolve_state_file_returns_user_data_path(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path / "data"))
    monkeypatch.delenv("IDENTITY_HISTORY_FILE", raising=False)
    result = paths.resolve_state_file("history.json", "IDENTITY_HISTORY_FILE")
    assert result == tmp_path / "data" / "history.json"


def test_legacy_migration_moves_file(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv(paths.HOME_ENV, str(home))
    monkeypatch.delenv("IDENTITY_HISTORY_FILE", raising=False)
    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    legacy_file = legacy_dir / "history.json"
    legacy_file.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(paths, "legacy_project_dir", lambda: legacy_dir)
    result = paths.resolve_state_file("history.json", "IDENTITY_HISTORY_FILE")
    assert result == home / "history.json"
    assert result.exists()
    assert not legacy_file.exists()


def test_ensure_user_data_dir_creates(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path / "newdata"))
    d = paths.ensure_user_data_dir()
    assert d.exists() and d.is_dir()


def test_windows_data_dir_prefers_localappdata_or_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert paths._windows_data_dir() == tmp_path / "local" / paths.APP_NAME
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert paths._windows_data_dir() == tmp_path / "roaming" / paths.APP_NAME
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path / "home")
    assert (
        paths._windows_data_dir()
        == tmp_path / "home" / "AppData" / "Local" / paths.APP_NAME
    )


def test_macos_data_dir_uses_application_support(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path / "home")
    assert (
        paths._macos_data_dir()
        == tmp_path / "home" / "Library" / "Application Support" / paths.APP_NAME
    )


def test_linux_data_dir_follows_xdg_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert paths._linux_data_dir() == tmp_path / "xdg" / paths.APP_NAME
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert (
        paths._linux_data_dir()
        == tmp_path / "home" / ".local" / "share" / paths.APP_NAME
    )


def test_user_data_dir_dispatches_by_platform(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.HOME_ENV, raising=False)
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path / "home")
    if paths.os.name == "nt":
        monkeypatch.setattr(paths.os, "name", "posix")
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    assert (
        paths.user_data_dir()
        == tmp_path / "home" / "Library" / "Application Support" / paths.APP_NAME
    )
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert (
        paths.user_data_dir()
        == tmp_path / "home" / ".local" / "share" / paths.APP_NAME
    )


def test_user_data_dir_uses_the_host_platform_branch(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.HOME_ENV, raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    result = paths.user_data_dir()
    assert result.name == paths.APP_NAME


def test_legacy_migration_failure_keeps_the_legacy_file(
    tmp_path, monkeypatch, caplog
):
    home = tmp_path / "home"
    monkeypatch.setenv(paths.HOME_ENV, str(home))
    monkeypatch.delenv("IDENTITY_HISTORY_FILE", raising=False)
    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    legacy_file = legacy_dir / "history.json"
    legacy_file.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(paths, "legacy_project_dir", lambda: legacy_dir)

    def _boom(*_args, **_kwargs):
        raise OSError("locked")

    monkeypatch.setattr(paths.shutil, "move", _boom)
    result = paths.resolve_state_file("history.json", "IDENTITY_HISTORY_FILE")
    assert result == home / "history.json"
    assert legacy_file.exists()
    assert "could not migrate" in caplog.text
