# CLI tests for main.py: most commands run in process with the history, usage, keys and domains paths pointed at a temporary directory, so the suite needs no subprocess per case and never pollutes the real state files. A handful of subprocess tests keep the real launcher, the environment overrides, the log file and the help output covered end to end.

import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class _Result:
    # I mirror the CompletedProcess attributes the assertions read, so a test can switch between the in-process runner and a real subprocess without touching its checks.
    def __init__(self, returncode: int, stdout: str, stderr: str):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _run(history_file: Path, *args: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "IDENTITY_HISTORY_FILE": str(history_file),
        "EMAIL_USAGE_FILE": str(history_file.parent / "email_usage.json"),
        "CUSTOM_DOMAINS_FILE": str(history_file.parent / "domains.json"),
    }
    return subprocess.run(
        [PYTHON, "-X", "utf8", str(REPO_ROOT / "main.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env=env,
        check=False,
    )


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    # I run the real main() in process against temporary state files and a temporary working directory, capturing stdout and stderr the way a subprocess would, and I reset the seeded generator afterwards so no test leaks its seed into the next one.
    from identity_generator import email_api, generator, history
    from identity_generator import main as main_module

    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(email_api, "USAGE_FILE", tmp_path / "email_usage.json")
    monkeypatch.setattr(email_api, "KEYS_FILE", tmp_path / "email_keys.json")
    monkeypatch.setattr(
        email_api, "CUSTOM_DOMAINS_FILE", tmp_path / "domains.json"
    )
    monkeypatch.setattr(main_module, "setup_logging", lambda verbose=False: None)
    monkeypatch.chdir(tmp_path)

    def _invoke(*args: str) -> _Result:
        monkeypatch.setattr(sys, "argv", ["identity-generator", *args])
        returncode = 0
        try:
            main_module.main()
        except SystemExit as exc:
            returncode = exc.code if isinstance(exc.code, int) else 1
        captured = capsys.readouterr()
        return _Result(returncode, captured.out, captured.err)

    yield _invoke
    generator.set_seed(None)


def _poison_generate(monkeypatch):
    from identity_generator import main as main_module

    def _poison(**_kwargs):
        raise AssertionError("generate_identity must not run here")

    monkeypatch.setattr(main_module, "generate_identity", _poison)


def test_unknown_locale_fails_with_friendly_error(tmp_path):
    result = _run(tmp_path / "history.json", "--locale", "xx_XX")
    assert result.returncode == 2
    assert "unknown locale" in result.stderr
    assert "xx_XX" in result.stderr
    assert "--list-locales" in result.stderr


def test_unknown_locale_in_process_reports_the_parser_error(cli):
    result = cli("--locale", "xx_XX")
    assert result.returncode == 2
    assert "unknown locale" in result.stderr


def test_list_locales_exits_cleanly(cli):
    result = cli("--list-locales")
    assert result.returncode == 0
    assert "es_ES" in result.stdout
    assert "en_US" in result.stdout


def test_faker_only_locale_accepted(cli):
    result = cli("--locale", "en_CA", "--email-offline")
    assert result.returncode == 0
    assert "Generating identity" in result.stdout


def test_generated_identity_goes_to_env_history_file(tmp_path):
    repo_history = REPO_ROOT / "history.json"
    before = (
        repo_history.read_text(encoding="utf-8")
        if repo_history.exists()
        else None
    )
    history_file = tmp_path / "custom_history.json"
    result = _run(history_file, "--locale", "en_US", "--email-offline")
    assert result.returncode == 0
    entries = json.loads(history_file.read_text(encoding="utf-8"))
    assert len(entries) == 1
    assert entries[0]["locale"] == "en_US"
    after = (
        repo_history.read_text(encoding="utf-8")
        if repo_history.exists()
        else None
    )
    assert after == before


def test_email_usage_flag_shows_counters(cli):
    result = cli("--email-usage")
    assert result.returncode == 0
    assert "mailtm" in result.stdout
    assert "tempmail" in result.stdout
    assert "offline" in result.stdout


# --- --history and --limit -----------------------------------------------------------


def _history_entries() -> list[dict]:
    return [
        {
            "id": "11111111-2222-3333-4444-555555555555",
            "full_name": "Ana López",
            "country": "Espana",
            "email": "ana@example.com",
            "created_at": "2026-01-02T03:04:05+00:00",
        },
        {
            "id": "22222222-3333-4444-5555-666666666666",
            "full_name": "Bruno Pérez",
            "country": "Mexico",
            "email": "bruno@example.com",
            "created_at": "2026-02-03T04:05:06+00:00",
        },
    ]


def test_history_flag_prints_the_table_and_total(cli, tmp_path):
    _write_history(tmp_path / "history.json", _history_entries())
    result = cli("--history")
    assert result.returncode == 0
    assert "Full name" in result.stdout
    assert "Ana López" in result.stdout
    assert "Bruno Pérez" in result.stdout
    assert "2026-02-03" in result.stdout
    assert "Total stored: 2" in result.stdout


def test_history_flag_reports_empty_history(cli):
    result = cli("--history")
    assert result.returncode == 0
    assert "No identities in history yet." in result.stdout


def test_history_limit_returns_only_the_most_recent_entries(cli, tmp_path):
    entries = [
        {"id": "1", "full_name": "First", "country": "Espana", "email": "a@x.com"},
        {"id": "2", "full_name": "Second", "country": "Espana", "email": "b@x.com"},
        {"id": "3", "full_name": "Third", "country": "Espana", "email": "c@x.com"},
    ]
    _write_history(tmp_path / "history.json", entries)
    result = cli("--history", "--limit", "1")
    assert result.returncode == 0
    assert "Third" in result.stdout
    assert "First" not in result.stdout
    assert "Second" not in result.stdout
    assert "Total stored: 3" in result.stdout


def test_history_json_prints_an_empty_array(cli):
    result = cli("--history", "--json")
    assert result.returncode == 0
    assert json.loads(result.stdout) == []


def test_history_json_projects_export_fields_without_the_token(cli, tmp_path):
    from identity_generator import exporter

    entries = _history_entries()
    entries[0]["email_token"] = "secret-token"
    _write_history(tmp_path / "history.json", entries)
    result = cli("--history", "--json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert [record["id"] for record in payload] == [
        entry["id"] for entry in entries
    ]
    assert set(payload[0]) == set(exporter.EXPORT_FIELDS)
    assert "email_token" not in payload[0]
    assert "secret-token" not in result.stdout
    assert payload[0]["full_name"] == "Ana López"
    assert payload[0]["national_id"] is None


def test_history_json_respects_the_limit(cli, tmp_path):
    entries = [
        {"id": "1", "full_name": "First", "country": "Espana", "email": "a@x.com"},
        {"id": "2", "full_name": "Second", "country": "Espana", "email": "b@x.com"},
        {"id": "3", "full_name": "Third", "country": "Espana", "email": "c@x.com"},
    ]
    _write_history(tmp_path / "history.json", entries)
    result = cli("--history", "--limit", "1", "--json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert len(payload) == 1
    assert payload[0]["id"] == "3"


def test_delete_flag_removes_the_entry(cli, tmp_path):
    entries = _history_entries()
    _write_history(tmp_path / "history.json", entries)
    result = cli("--delete", entries[0]["id"])
    assert result.returncode == 0
    assert f"Deleted identity {entries[0]['id']}." in result.stdout
    remaining = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert [entry["id"] for entry in remaining] == [entries[1]["id"]]


def test_delete_flag_unknown_uuid_exits_one(cli, tmp_path):
    entries = _history_entries()
    _write_history(tmp_path / "history.json", entries)
    result = cli("--delete", "no-such-uuid")
    assert result.returncode == 1
    assert "No identity found with UUID no-such-uuid." in result.stdout
    remaining = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert len(remaining) == 2


def test_history_and_delete_are_mutually_exclusive(cli):
    result = cli("--history", "--delete", "some-uuid")
    assert result.returncode == 2
    assert "--history and --delete are mutually exclusive" in result.stderr


def _write_history(history_file: Path, entries: list[dict]) -> None:
    history_file.write_text(
        json.dumps(entries, ensure_ascii=False), encoding="utf-8"
    )


def _usable_identity(identity_id="11111111-2222-3333-4444-555555555555"):
    return {
        "id": identity_id,
        "full_name": "Ana López",
        "locale": "es_ES",
        "email": "ana.lopez@tmp.com",
        "email_token": "deadbeef",
        "email_provider": "tempmail",
    }


def _fake_inbox(monkeypatch):
    from identity_generator import email_api

    def _check(identity, limit=10):
        return [{"from": "robot@example.com", "subject": "Code", "text": "1234"}]

    monkeypatch.setattr(email_api, "check_inbox", _check)


def test_check_inbox_latest_uses_stored_token(cli, tmp_path, monkeypatch):
    _write_history(tmp_path / "history.json", [_usable_identity()])
    _fake_inbox(monkeypatch)
    result = cli("--check-inbox")
    assert result.returncode == 0
    assert "Checking inbox" in result.stdout
    assert "ana.lopez@tmp.com" in result.stdout
    assert "Code" in result.stdout


def test_check_inbox_by_uuid(cli, tmp_path, monkeypatch):
    _write_history(
        tmp_path / "history.json",
        [_usable_identity("aaaaaaaa-0000-0000-0000-000000000000")],
    )
    _fake_inbox(monkeypatch)
    result = cli(
        "--check-inbox", "aaaaaaaa-0000-0000-0000-000000000000"
    )
    assert result.returncode == 0
    assert "Checking inbox" in result.stdout


def test_check_inbox_unknown_uuid_reports_not_found(cli, tmp_path):
    _write_history(tmp_path / "history.json", [_usable_identity()])
    result = cli("--check-inbox", "no-such-uuid")
    assert result.returncode == 0
    assert "No identity found" in result.stdout


def test_check_inbox_empty_history_reports_none(cli, tmp_path):
    _write_history(tmp_path / "history.json", [])
    result = cli("--check-inbox")
    assert result.returncode == 0
    assert "No identities in history" in result.stdout


def test_check_inbox_without_messages_reports_empty_inbox(cli, tmp_path, monkeypatch):
    from identity_generator import email_api

    _write_history(tmp_path / "history.json", [_usable_identity()])
    monkeypatch.setattr(email_api, "check_inbox", lambda identity, limit=10: [])
    result = cli("--check-inbox")
    assert result.returncode == 0
    assert "No messages received yet" in result.stdout


def test_check_inbox_explains_offline_identity(cli, tmp_path):
    offline = {
        "id": "33333333-2222-3333-4444-555555555555",
        "full_name": "Off Line",
        "locale": "en_US",
        "email": "off.line@mailinator.com",
        "email_token": None,
        "email_provider": "offline",
    }
    _write_history(tmp_path / "history.json", [offline])
    result = cli("--check-inbox")
    assert result.returncode == 0
    assert "no usable inbox" in result.stdout


def test_reuse_flag_copies_previous_inbox(cli, tmp_path):
    _write_history(tmp_path / "history.json", [_usable_identity()])
    result = cli("--reuse", "--locale", "en_US")
    assert result.returncode == 0
    entries = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert len(entries) == 2
    assert entries[1]["email"] == "ana.lopez@tmp.com"
    assert entries[1]["email_token"] == "deadbeef"
    assert entries[1]["email_provider"] == "tempmail"


def test_delay_flag_prints_throttle_message(cli):
    result = cli("--delay", "0.01", "--locale", "en_US", "--email-offline")
    assert result.returncode == 0
    assert "[throttle]" in result.stdout


def test_batch_count_writes_history_and_csv(cli, tmp_path):
    result = cli(
        "--count",
        "3",
        "--email-offline",
        "--csv",
        "--delay",
        "0.01",
        "--locale",
        "en_US",
    )
    assert result.returncode == 0
    entries = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert len(entries) == 3
    assert "[3/3]" in result.stdout
    assert "Batch complete: 3 identities" in result.stdout
    assert "[throttle]" in result.stdout

    csv_path = tmp_path / "identities.csv"
    assert csv_path.exists()
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3
    assert "email_token" not in rows[0]


def test_gender_flag_pins_the_identity(cli, tmp_path):
    result = cli(
        "--gender", "female", "--email-offline", "--locale", "en_US"
    )
    assert result.returncode == 0
    entries = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert entries[0]["gender"] == "female"


def test_age_flags_bound_the_generated_age(cli, tmp_path):
    result = cli(
        "--min-age",
        "30",
        "--max-age",
        "35",
        "--email-offline",
        "--locale",
        "en_US",
    )
    assert result.returncode == 0
    entries = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert 30 <= entries[0]["age"] <= 35


def test_invalid_age_range_fails_with_friendly_error(cli):
    result = cli("--min-age", "50", "--max-age", "30")
    assert result.returncode == 2
    assert "--max-age must be at least --min-age" in result.stderr


def test_count_zero_is_rejected(cli):
    result = cli("--count", "0")
    assert result.returncode == 2
    assert "--count must be at least 1" in result.stderr


def test_no_history_flag_skips_history_but_still_exports(cli, tmp_path):
    # I skip the history write while still asking for the CSV export, so a seeding batch lands in the file and the history stays untouched.
    result = cli(
        "--count",
        "2",
        "--email-offline",
        "--locale",
        "en_US",
        "--no-history",
        "--csv",
    )
    assert result.returncode == 0
    assert not (tmp_path / "history.json").exists()
    csv_path = tmp_path / "identities.csv"
    assert csv_path.exists()
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2


def test_batch_count_one_prints_full_profile(cli):
    result = cli("--count", "1", "--email-offline", "--locale", "en_US")
    assert result.returncode == 0
    assert "IDENTITY" in result.stdout
    assert "[1/1]" not in result.stdout


def test_log_file_created_on_generation(tmp_path):
    log_file = tmp_path / "app.log"
    env = {
        **os.environ,
        "IDENTITY_HISTORY_FILE": str(tmp_path / "history.json"),
        "EMAIL_USAGE_FILE": str(tmp_path / "email_usage.json"),
        "CUSTOM_DOMAINS_FILE": str(tmp_path / "domains.json"),
        "IDENTITY_LOG_FILE": str(log_file),
    }
    result = subprocess.run(
        [PYTHON, "-X", "utf8", str(REPO_ROOT / "main.py"),
         "--email-offline", "--locale", "en_US"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    assert result.returncode == 0
    assert log_file.exists()

# --- --seed: reproducibility (A1) ----------------------------------------------------


_PROFILE_FIELDS = (
    "Full name",
    "Date of birth",
    "Gender",
    "National ID",
    "Passport",
    "Address",
    "City",
    "Postcode",
    "Phone",
    "Email",
    "Username",
    "Nickname",
    "Password",
)


def _profile(result) -> dict:
    # I pull the printed profile fields back out of the terminal so a reproducibility check needs no file at all and never pollutes the project directory, stripping any ANSI colour codes first.
    values = {}
    for line in result.stdout.splitlines():
        stripped = _ANSI.sub("", line).strip()
        for field in _PROFILE_FIELDS:
            if stripped.startswith(field):
                _, _, value = stripped.partition(field)
                values[field] = value.strip()
    return values


def test_same_seed_reproduces_the_whole_profile(cli):
    # I run the CLI twice with the same seed and compare every printed field, which is the end-to-end proof that a seeded run is reproducible.
    first = cli("--seed", "42", "--email-offline", "--locale", "es_ES")
    second = cli("--seed", "42", "--email-offline", "--locale", "es_ES")
    assert first.returncode == 0 and second.returncode == 0
    profile_first, profile_second = _profile(first), _profile(second)
    assert len(profile_first) == len(_PROFILE_FIELDS)
    assert profile_first == profile_second


def test_different_seeds_produce_different_profiles(cli):
    # I check a different seed moves the profile, so the flag is really seeding something and not being ignored.
    first = cli("--seed", "42", "--email-offline", "--locale", "es_ES")
    second = cli("--seed", "99", "--email-offline", "--locale", "es_ES")
    assert _profile(first) != _profile(second)


def test_unseeded_runs_differ(cli):
    # I check two runs without --seed differ, guarding against the seeding having become unconditional.
    first = cli("--email-offline", "--locale", "es_ES")
    second = cli("--email-offline", "--locale", "es_ES")
    assert _profile(first) != _profile(second)


def _batch_lines(result) -> list[str]:
    # I collect the compact batch lines the CLI prints in batch mode.
    return [
        _ANSI.sub("", line).strip()
        for line in result.stdout.splitlines()
        if line.strip().startswith("[") and "] " in line
    ]


def test_seeded_batch_repeats_the_same_sequence(cli):
    # I check a seeded batch is reproducible as a whole sequence, which is what a fixture file for a test suite needs.
    first = cli("--seed", "7", "--email-offline", "--count", "3")
    second = cli("--seed", "7", "--email-offline", "--count", "3")
    lines_first, lines_second = _batch_lines(first), _batch_lines(second)
    assert len(lines_first) == 3
    assert lines_first == lines_second


def test_seeded_batch_entries_are_distinct(cli):
    # I check the identities inside one seeded run still differ, because reseeding per identity would have collapsed the batch into duplicates.
    result = cli("--seed", "7", "--email-offline", "--count", "5")
    names = {
        line.split("]")[1].split("—")[0].strip()
        for line in _batch_lines(result)
    }
    assert len(names) == 5


def test_seed_and_locale_work_together(cli):
    # I check a seeded run with an explicit locale stays reproducible, since --locale also consumes the seeded random stream.
    first = cli("--seed", "3", "--email-offline", "--locale", "de_DE")
    second = cli("--seed", "3", "--email-offline", "--locale", "de_DE")
    assert _profile(first) == _profile(second)


def test_seed_without_locale_is_reproducible(cli):
    # I check the default random locale is reproducible too, because random.choice draws from the seeded stream and must not break determinism.
    first = cli("--seed", "11", "--email-offline")
    second = cli("--seed", "11", "--email-offline")
    assert _profile(first) == _profile(second)


# --- --schema (A2) -------------------------------------------------------------------


def test_schema_flag_prints_valid_json(tmp_path):
    # I check stdout carries the schema and nothing else, since the flag is meant to be piped into a validator.
    result = _run(tmp_path / "h1.json", "--schema")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["$schema"].endswith("2020-12/schema")
    assert "national_id" in payload["properties"]


def test_schema_flag_exits_without_generating(cli, monkeypatch):
    # I check the flag short-circuits, so asking for the schema never creates an identity or touches the providers.
    _poison_generate(monkeypatch)
    result = cli("--schema")
    assert result.returncode == 0
    assert "Generating identity" not in result.stdout
    assert "IDENTITY" not in result.stdout


def test_schema_flag_documents_the_nullable_fields(cli):
    # I check the published schema admits null for the three fields the generator can leave empty, so a consumer does not read it as a bug.
    result = cli("--schema")
    payload = json.loads(result.stdout)
    for field in ("national_id", "email_token", "email_provider"):
        assert payload["properties"][field]["type"] == ["string", "null"]


# --- --describe: machine-readable discovery for agents -------------------------------


def test_describe_flag_prints_a_machine_readable_contract(cli):
    # I check the describe payload carries every discovery surface an agent needs: the option list, the locale capabilities, the identity and export fields and the schema itself.
    from identity_generator import exporter

    result = cli("--describe")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["name"] == "identity-generator"
    flags = [flag for option in payload["options"] for flag in option["flags"]]
    assert "--locale" in flags
    assert "--describe" in flags
    locale_names = [entry["locale"] for entry in payload["locales"]]
    assert "es_ES" in locale_names
    es_es = next(
        entry for entry in payload["locales"] if entry["locale"] == "es_ES"
    )
    assert es_es["country"] == "Espana"
    assert es_es["cities"] > 0
    assert payload["export_fields"] == list(exporter.EXPORT_FIELDS)
    assert "national_id" in payload["fields"]
    assert "properties" in payload["schema"]


def test_describe_flag_exits_without_generating(cli, monkeypatch):
    # I poison generate_identity, so reaching the generator would fail the test instead of the exit code hiding it.
    _poison_generate(monkeypatch)
    result = cli("--describe")
    assert result.returncode == 0
    assert "Generating identity" not in result.stdout


# --- --list-locales (A4) -------------------------------------------------------------


def test_list_locales_prints_the_capability_table(cli):
    # I check the flag renders the table with its header instead of a bare list of codes.
    result = cli("--list-locales")
    assert result.returncode == 0
    for column in (
        "Locale",
        "Country",
        "Document",
        "Passport",
        "Address",
        "Cities/streets",
    ):
        assert column in result.stdout


def test_list_locales_shows_every_supported_locale(cli):
    # I check no locale disappears from the table, which is the whole point of the command.
    result = cli("--list-locales")
    from identity_generator.generator import get_supported_locales

    for locale in get_supported_locales():
        assert locale in result.stdout


def test_list_locales_shows_documents_and_fallbacks(cli):
    # I check a known document label and the Faker fallback both reach the terminal, which proves the capability values are wired to the table and not only tested in isolation.
    result = cli("--list-locales")
    assert "NIF/DNI" in result.stdout
    assert "Codice fiscale" in result.stdout
    assert "Faker fallback" in result.stdout


def test_email_provider_invalid_choice_fails(cli):
    result = cli("--email-provider", "nope")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


def test_email_provider_offline_writes_the_provider_to_history(cli, tmp_path):
    # I run the forced offline provider through the real entry point and read the history file back, because the provider field is what --check-inbox trusts later.
    result = cli("--email-provider", "offline", "--locale", "es_ES")
    assert result.returncode == 0
    assert "Generating identity" in result.stdout
    identities = json.loads(
        (tmp_path / "history.json").read_text(encoding="utf-8")
    )
    assert identities[-1]["email_provider"] == "offline"
    assert identities[-1]["email_token"] is None


def test_email_provider_custom_without_domains_fails_friendly(cli):
    # I force the custom provider with no catch-all domains configured and expect a readable message, never a traceback.
    result = cli("--email-provider", "custom", "--locale", "es_ES")
    assert result.returncode == 1
    assert "domains.json" in result.stdout
    assert "Traceback" not in result.stderr


# --- API key commands ----------------------------------------------------------------


def test_set_key_command_stores_the_key_without_echoing_it(cli, tmp_path):
    result = cli("--set-key", "tempmail", "tm.1234567890.SECRET")
    assert result.returncode == 0
    assert "Key stored for tempmail" in result.stdout
    assert "SECRET" not in result.stdout
    keys = json.loads(
        (tmp_path / "email_keys.json").read_text(encoding="utf-8")
    )
    assert keys == {"tempmail": "tm.1234567890.SECRET"}


def test_clear_key_command_reports_removed_and_missing(cli, tmp_path):
    cli("--set-key", "tempmail", "tm.1.abc")
    removed = cli("--clear-key", "tempmail")
    assert removed.returncode == 0
    assert "Key for tempmail removed" in removed.stdout
    keys = json.loads(
        (tmp_path / "email_keys.json").read_text(encoding="utf-8")
    )
    assert keys == {}
    missing = cli("--clear-key", "tempmail")
    assert missing.returncode == 0
    assert "No stored key for tempmail" in missing.stdout


def test_email_keys_command_masks_the_stored_key(cli):
    cli("--set-key", "tempmail", "tm.9998887777.MYSECRET")
    result = cli("--email-keys")
    assert result.returncode == 0
    assert "Email API keys" in result.stdout
    assert "MYSECRET" not in result.stdout
    assert "tm.9" in result.stdout


def test_set_key_rejects_an_unknown_provider(cli, tmp_path):
    result = cli("--set-key", "mailtm", "whatever")
    assert result.returncode == 1
    assert "Only tempmail" in result.stdout
    assert not (tmp_path / "email_keys.json").exists()


def test_email_provider_flag_mentions_choices_in_help(tmp_path):
    result = _run(tmp_path / "h1.json", "--help")
    assert result.returncode == 0
    assert "--email-provider" in result.stdout
    for choice in ("auto", "custom", "tempmail", "mailtm", "guerrilla", "offline"):
        assert choice in result.stdout


def test_check_datasets_passes_on_the_packaged_datasets(cli, monkeypatch):
    # I run the command in process against the real packaged datasets, with generate_identity poisoned so reaching it would fail the test instead of the exit code hiding it.
    _poison_generate(monkeypatch)
    result = cli("--check-datasets")
    assert result.returncode == 0
    assert "Dataset validation" in result.stdout
    for locale in ("de_DE", "en_US", "es_CO", "pt_BR"):
        assert locale in result.stdout
    assert "all valid" in result.stdout


def test_check_datasets_exits_one_on_a_broken_dataset(cli, tmp_path, monkeypatch):
    # I point the command at a directory holding an unreadable dataset and expect the identifiable load failure plus exit code 1, never a traceback.
    from identity_generator import main as main_module

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "es_ES.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(main_module, "DATASETS_DIR", broken)
    result = cli("--check-datasets")
    assert result.returncode == 1
    assert "unreadable dataset" in result.stdout


def test_check_datasets_lists_locales_without_a_dataset(
    cli, tmp_path, monkeypatch
):
    # I keep the locales that fall back to Faker visible but clearly informational, so a missing dataset is never mistaken for a broken one.
    from identity_generator import main as main_module

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "es_ES.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(main_module, "DATASETS_DIR", broken)
    result = cli("--check-datasets")
    assert "Faker fallback" in result.stdout
    assert "de_DE" in result.stdout


def test_check_datasets_reports_failing_validators(cli, tmp_path, monkeypatch):
    # I feed the command a parseable dataset that breaks the volume rules, so the report renders the cross mark and the failure count instead of an all-valid row.
    from identity_generator import main as main_module

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "es_ES.json").write_text(
        json.dumps(
            {
                "cities": [],
                "streets": [],
                "sources": {"geonames": "credits", "osm": "credits"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main_module, "DATASETS_DIR", data_dir)
    result = cli("--check-datasets")
    assert result.returncode == 1
    assert "✗" in result.stdout
    assert "validation failure" in result.stdout


def test_check_datasets_without_datasets_directory_fails(cli, tmp_path, monkeypatch):
    from identity_generator import main as main_module

    monkeypatch.setattr(main_module, "DATASETS_DIR", tmp_path / "missing")
    result = cli("--check-datasets")
    assert result.returncode == 1
    assert "No datasets found" in result.stdout


def test_json_flag_exports_one_file_per_identity(cli, tmp_path):
    result = cli(
        "--count",
        "2",
        "--email-offline",
        "--locale",
        "en_US",
        "--json",
    )
    assert result.returncode == 0
    assert result.stdout.count("Exported to:") == 2
    files = sorted(tmp_path.glob("*_identity.json"))
    assert len(files) == 2
    payload = json.loads(files[0].read_text(encoding="utf-8"))
    assert payload["locale"] == "en_US"


def test_jsonl_flag_exports_the_batch(cli, tmp_path):
    result = cli(
        "--count",
        "2",
        "--email-offline",
        "--locale",
        "en_US",
        "--jsonl",
    )
    assert result.returncode == 0
    assert "JSONL written to:" in result.stdout
    lines = (tmp_path / "identities.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lines) == 2
    records = [json.loads(line) for line in lines]
    assert all(record["locale"] == "en_US" for record in records)
    assert "email_token" not in records[0]


def test_schema_json_flag_writes_the_schema_file(cli, tmp_path):
    result = cli("--schema", "--json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert "Schema written to:" in result.stderr
    written = tmp_path / "identity.schema.json"
    assert written.exists()
    assert json.loads(written.read_text(encoding="utf-8")) == payload


def test_clipboard_flag_copies_the_generated_profile(cli, monkeypatch):
    from identity_generator import exporter

    copied = []
    monkeypatch.setattr(exporter, "to_clipboard", copied.append)
    result = cli("--clipboard", "--email-offline", "--locale", "en_US")
    assert result.returncode == 0
    assert "Profile copied to clipboard." in result.stdout
    assert len(copied) == 1
    assert copied[0]["locale"] == "en_US"


def test_clipboard_failure_reports_without_failing_the_run(cli, monkeypatch):
    from identity_generator import exporter

    def _boom(_identity):
        raise RuntimeError("no clipboard available")

    monkeypatch.setattr(exporter, "to_clipboard", _boom)
    result = cli("--clipboard", "--email-offline", "--locale", "en_US")
    assert result.returncode == 0
    assert "Clipboard unavailable: no clipboard available" in result.stdout


def test_sqlite_export_writes_a_queryable_database_in_the_working_directory(
    cli, tmp_path
):
    # I run the flag through the real entry point with the working directory pointed at a temporary folder, because the exports land in the current directory and the database must open with plain SQL afterwards.
    import sqlite3

    result = cli(
        "--email-offline",
        "--locale",
        "es_ES",
        "--sqlite",
    )
    assert result.returncode == 0
    assert "identities.db" in result.stdout
    conn = sqlite3.connect(tmp_path / "identities.db")
    try:
        conn.row_factory = sqlite3.Row
        row = dict(conn.execute("SELECT * FROM identities").fetchone())
        columns = [r[1] for r in conn.execute("PRAGMA table_info(identities)")]
    finally:
        conn.close()
    assert row["email_provider"] == "offline"
    assert "email_token" not in columns
    assert row["country"] == "Espana"


def test_parquet_export_writes_a_readable_file_in_the_working_directory(
    cli, tmp_path
):
    # I run the flag through the real entry point with the working directory pointed at a temporary folder, because the exports land in the current directory and the file must read back with the declared schema afterwards.
    import pyarrow.parquet as pq

    result = cli(
        "--email-offline",
        "--locale",
        "es_ES",
        "--parquet",
    )
    assert result.returncode == 0
    assert "identities.parquet" in result.stdout
    table = pq.read_table(tmp_path / "identities.parquet")
    row = table.to_pylist()[0]
    assert row["email_provider"] == "offline"
    assert "email_token" not in table.column_names
    assert row["country"] == "Espana"


def test_parquet_export_fails_fast_before_generating(cli, monkeypatch):
    # I hide pyarrow the way a base install looks to the import system and expect the friendly install hint before any generation runs, with generate_identity poisoned so reaching it would fail the test instead of silently leaving a batch behind in the history.
    _poison_generate(monkeypatch)
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    result = cli("--count", "50", "--parquet", "--email-offline")
    assert result.returncode == 1
    assert "identity-generator[parquet]" in result.stdout


# --- --source: CSV and XLSX input ----------------------------------------------------


def _write_source_csv(
    tmp_path: Path, text: str, name: str = "personas.csv"
) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_source_csv_generates_profiles_without_writing_history(cli, tmp_path):
    csv_path = _write_source_csv(
        tmp_path,
        "Nombre,Apellido,DNI\n"
        "Ana María,López,00123456Z\n"
        "Bruno,Gómez,99887766X\n",
    )
    result = cli(
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--map",
        "last_name=Apellido",
        "--map",
        "national_id=DNI",
        "--locale",
        "es_ES",
        "--email-offline",
        "--jsonl",
    )
    assert result.returncode == 0
    assert "[2/2]" in result.stdout
    assert "Batch complete: 2 identities" in result.stdout
    assert not (tmp_path / "history.json").exists()
    records = [
        json.loads(line)
        for line in (tmp_path / "identities.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [record["first_name"] for record in records] == [
        "Ana María",
        "Bruno",
    ]
    assert [record["national_id"] for record in records] == [
        "00123456Z",
        "99887766X",
    ]
    assert [record["full_name"] for record in records] == [
        "Ana María López",
        "Bruno Gómez",
    ]
    assert all(
        record["email_provider"] == "offline" for record in records
    )


def test_source_row_prints_full_profile_and_exports_json(cli, tmp_path):
    csv_path = _write_source_csv(
        tmp_path,
        "Nombre,DNI\nAna,00123456Z\nBruno,99887766X\n",
    )
    result = cli(
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--map",
        "national_id=DNI",
        "--row",
        "2",
        "--email-offline",
        "--json",
    )
    assert result.returncode == 0
    assert "IDENTITY" in result.stdout
    files = list(tmp_path.glob("*_identity.json"))
    assert len(files) == 1
    payload = json.loads(files[0].read_text(encoding="utf-8"))
    assert payload["first_name"] == "Bruno"
    assert payload["national_id"] == "99887766X"
    assert not (tmp_path / "history.json").exists()


def test_source_offset_and_count_select_rows(cli, tmp_path):
    csv_path = _write_source_csv(
        tmp_path, "Nombre\nUno\nDos\nTres\n"
    )
    result = cli(
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--offset",
        "1",
        "--count",
        "2",
        "--email-offline",
        "--jsonl",
    )
    assert result.returncode == 0
    assert "[2/2]" in result.stdout
    records = [
        json.loads(line)
        for line in (tmp_path / "identities.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [record["first_name"] for record in records] == ["Dos", "Tres"]


def test_source_inspect_prints_json_report_without_generating(
    cli, tmp_path, monkeypatch
):
    csv_path = _write_source_csv(
        tmp_path,
        "Nombre,Sexo\nAna,female\nLuis,male\n",
    )
    _poison_generate(monkeypatch)
    result = cli("--source", str(csv_path), "--inspect-source")
    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report["valid"] is True
    assert report["row_count"] == 2
    assert report["format"] == "csv"
    assert not (tmp_path / "history.json").exists()


def test_source_inspect_with_map_reports_failing_rows(cli, tmp_path):
    csv_path = _write_source_csv(
        tmp_path, "Nombre,Sexo\nAna,female\nLuis,X\n"
    )
    result = cli(
        "--source",
        str(csv_path),
        "--inspect-source",
        "--map",
        "gender=Sexo",
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["valid"] is False
    assert report["issues"][0]["row"] == 2
    assert report["issues"][0]["field"] == "gender"


def test_source_inspect_rejects_bad_mappings(cli, tmp_path):
    csv_path = _write_source_csv(tmp_path, "Nombre\nAna\n")
    bad_field = cli(
        "--source", str(csv_path), "--inspect-source", "--map", "bogus=Nombre"
    )
    assert bad_field.returncode == 2
    assert "Unknown field in --map" in bad_field.stderr
    bad_column = cli(
        "--source",
        str(csv_path),
        "--inspect-source",
        "--map",
        "first_name=Apellido",
    )
    assert bad_column.returncode == 2
    assert "Available columns: Nombre" in bad_column.stderr


def test_source_xlsx_cli_reads_the_selected_sheet(cli, tmp_path):
    workbook = openpyxl.Workbook()
    clientes = workbook.active
    clientes.title = "Clientes"
    clientes.append(["Nombre"])
    clientes.append(["Ana"])
    otra = workbook.create_sheet(title="Otra")
    otra.append(["X"])
    otra.append(["Y"])
    path = tmp_path / "clientes.xlsx"
    workbook.save(path)
    workbook.close()
    result = cli(
        "--source",
        str(path),
        "--sheet",
        "Clientes",
        "--map",
        "first_name=Nombre",
        "--row",
        "1",
        "--email-offline",
        "--jsonl",
    )
    assert result.returncode == 0
    records = [
        json.loads(line)
        for line in (tmp_path / "identities.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert records[0]["first_name"] == "Ana"


def test_source_xlsx_without_openpyxl_fails_fast_with_hint(
    cli, tmp_path, monkeypatch
):
    path = tmp_path / "book.xlsx"
    path.write_bytes(b"x")
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    result = cli("--source", str(path), "--inspect-source")
    assert result.returncode == 1
    assert "identity-generator[xlsx]" in result.stdout


def test_source_seed_reproduces_the_selected_row_across_invocations(
    cli, tmp_path
):
    csv_path = _write_source_csv(
        tmp_path,
        "Nombre,Apellido\nAna,López\nBruno,Gómez\n",
    )
    common = [
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--map",
        "last_name=Apellido",
        "--email-offline",
        "--seed",
        "7",
    ]
    first = cli(*common, "--row", "2")
    second = cli(*common, "--row", "2")
    assert first.returncode == 0 and second.returncode == 0
    assert _profile(first) == _profile(second)
    other = cli(*common, "--offset", "0", "--count", "1")
    assert _profile(first) != _profile(other)


def test_email_domain_flag_builds_custom_addresses_without_network(
    cli, tmp_path
):
    result = cli("--email-domain", "mail.example.com", "--locale", "en_US")
    assert result.returncode == 0
    entries = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert entries[0]["email"].endswith("@mail.example.com")
    assert entries[0]["email_provider"] == "custom"
    assert entries[0]["email_token"] is None


def test_source_missing_file_reports_friendly_error(cli, tmp_path):
    result = cli("--source", str(tmp_path / "missing.csv"))
    assert result.returncode == 1
    assert "Source file not found" in result.stdout
    assert "Traceback" not in result.stderr


def test_source_inspect_missing_file_reports_friendly_error(cli, tmp_path):
    result = cli(
        "--source", str(tmp_path / "missing.csv"), "--inspect-source"
    )
    assert result.returncode == 1
    assert "Source file not found" in result.stdout


def test_source_invalid_row_value_fails_with_row_number(cli, tmp_path):
    csv_path = _write_source_csv(
        tmp_path, "Nombre,Sexo\nAna,female\nLuis,X\n"
    )
    result = cli(
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--map",
        "gender=Sexo",
        "--email-offline",
    )
    assert result.returncode == 1
    assert "row 2: gender" in result.stdout


def test_source_rejects_unknown_map_field_and_column(cli, tmp_path):
    csv_path = _write_source_csv(tmp_path, "Nombre\nAna\n")
    bad_field = cli("--source", str(csv_path), "--map", "bogus=Nombre")
    assert bad_field.returncode == 2
    assert "Unknown field in --map" in bad_field.stderr
    bad_column = cli(
        "--source", str(csv_path), "--map", "first_name=Apellido"
    )
    assert bad_column.returncode == 2
    assert "Available columns: Nombre" in bad_column.stderr


def test_source_row_conflicts_with_count_and_offset(cli, tmp_path):
    csv_path = _write_source_csv(tmp_path, "Nombre\nAna\nLuis\n")
    result = cli(
        "--source",
        str(csv_path),
        "--map",
        "first_name=Nombre",
        "--row",
        "1",
        "--count",
        "1",
    )
    assert result.returncode == 2
    assert "--row cannot be combined with --count or --offset" in result.stderr


def test_source_invalid_row_and_offset_values(cli, tmp_path):
    csv_path = _write_source_csv(tmp_path, "Nombre\nAna\n")
    row_zero = cli("--source", str(csv_path), "--row", "0")
    assert row_zero.returncode == 2
    assert "--row must be at least 1" in row_zero.stderr
    negative = cli("--source", str(csv_path), "--offset", "-1")
    assert negative.returncode == 2
    assert "--offset cannot be negative" in negative.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--map", "first_name=Nombre"], "--map requires --source"),
        (["--row", "1"], "--row requires --source"),
        (["--offset", "0"], "--offset requires --source"),
        (["--sheet", "S"], "--sheet requires --source"),
        (["--delimiter", ","], "--delimiter requires --source"),
        (["--inspect-source"], "--inspect-source requires --source"),
    ],
)
def test_source_flags_require_source(cli, args, message):
    result = cli(*args)
    assert result.returncode == 2
    assert message in result.stderr


def test_invalid_email_domain_is_rejected(cli):
    result = cli("--email-domain", "not a domain", "--email-offline")
    assert result.returncode == 2
    assert "--email-domain must be a valid domain name" in result.stderr
