# Tests for email_api.py: I cover the provider chain, the rate-limit counters, the tokens and the API key store.

import json
import os
import subprocess
from pathlib import Path

import pytest

from identity_generator import email_api
from identity_generator.email_api import (
    _can_use,
    _custom_domains,
    _custom_email,
    _local_part,
    _offline_email,
    _record_usage,
    _usage_count,
    check_inbox,
    get_temp_email,
    usage_summary,
)


class _Resp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


@pytest.fixture
def usage_file(tmp_path, monkeypatch):
    monkeypatch.setattr(email_api, "USAGE_FILE", tmp_path / "email_usage.json")
    return tmp_path / "email_usage.json"


@pytest.fixture
def fake_clock(monkeypatch):
    state = {"now": 1000.0}
    monkeypatch.setattr(email_api.time, "time", lambda: state["now"])
    return state


def _no_network(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("no network")

    monkeypatch.setattr(email_api.requests, "get", boom)
    monkeypatch.setattr(email_api.requests, "post", boom)


def _mailtm_success(monkeypatch, token="tok1"):
    def fake_get(url, **kwargs):
        return _Resp(200, {"hydra:member": [{"domain": "mail.tm"}]})

    def fake_post(url, **kwargs):
        if url.endswith("/accounts"):
            return _Resp(201, {})
        return _Resp(200, {"token": token})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)


def _tempmail_success(monkeypatch, address="carlos_garcia@tmp.com", token="tok2"):
    def fake_get(url, **kwargs):
        raise RuntimeError("mailtm down")

    def fake_post(url, **kwargs):
        return _Resp(200, {"address": address, "token": token})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)


def test_local_part_from_names():
    assert _local_part("Carlos", "García") == "carlos.garcia"


def test_local_part_cjk_falls_back_to_user():
    assert _local_part("太郎", "佐藤") == "user"


@pytest.mark.parametrize(
    "first,last", [("José", "Pérez"), ("Åsa", "Öberg"), ("太郎", "佐藤")]
)
def test_local_part_is_ascii_and_non_empty(first, last):
    part = _local_part(first, last)
    assert part.isascii()
    assert len(part) >= 3


def test_offline_email_uses_local_and_disposable_domain(monkeypatch):
    monkeypatch.setattr(email_api.random, "choice", lambda seq: seq[0])
    assert _offline_email("carlos.garcia") == "carlos.garcia@mailinator.com"


def _with_custom_domains(tmp_path, monkeypatch, content):
    domains_file = tmp_path / "domains.json"
    domains_file.write_text(content, encoding="utf-8")
    monkeypatch.setattr(email_api, "CUSTOM_DOMAINS_FILE", domains_file)
    return domains_file


def test_custom_domains_used_first_without_network(usage_file, tmp_path, monkeypatch):
    _with_custom_domains(
        tmp_path, monkeypatch, '{"domains": ["mail.midominio.com"]}'
    )
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García")
    assert result["provider"] == "custom"
    assert result["token"] is None
    assert result["email"].startswith("carlos.garcia.")
    assert result["email"].endswith("@mail.midominio.com")
    assert _usage_count("custom") == 1


def test_custom_domains_used_in_offline_mode(usage_file, tmp_path, monkeypatch):
    _with_custom_domains(
        tmp_path, monkeypatch, '{"domains": ["mail.midominio.com"]}'
    )
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García", usable=False)
    assert result["provider"] == "custom"
    assert result["email"].endswith("@mail.midominio.com")


def test_custom_domains_missing_file_falls_back_to_chain(
    usage_file, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        email_api, "CUSTOM_DOMAINS_FILE", tmp_path / "no_such_file.json"
    )
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García")
    assert result["provider"] == "offline"
    assert result["email"].startswith("carlos.garcia@")


def test_custom_domains_invalid_file_falls_back_to_chain(
    usage_file, tmp_path, monkeypatch
):
    _with_custom_domains(tmp_path, monkeypatch, "{broken json")
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García")
    assert result["provider"] == "offline"


def test_custom_domains_empty_entries_ignored(tmp_path, monkeypatch):
    domains_file = _with_custom_domains(
        tmp_path, monkeypatch, '{"domains": []}'
    )
    assert _custom_domains() == []
    domains_file.write_text('{"domains": [42, ""]}', encoding="utf-8")
    assert _custom_domains() == []


def test_custom_domains_accepts_utf8_bom(tmp_path, monkeypatch):
    _with_custom_domains(tmp_path, monkeypatch, "\ufeff" '{"domains": ["mail.x.com"]}')
    assert _custom_domains() == ["mail.x.com"]


def test_custom_email_has_numeric_suffix(monkeypatch):
    monkeypatch.setattr(email_api.random, "choices", lambda *a, **k: ["1234"])
    monkeypatch.setattr(email_api.random, "choice", lambda seq: seq[0])
    assert _custom_email("carlos.garcia", ["mail.x.com"]) == (
        "carlos.garcia.1234@mail.x.com"
    )


def test_check_inbox_custom_raises_forwarding_message(usage_file):
    with pytest.raises(ValueError, match="real inbox"):
        check_inbox(
            {
                "email": "x@mail.midominio.com",
                "email_token": None,
                "email_provider": "custom",
            }
        )


def test_usage_summary_hides_custom_when_not_configured(usage_file):
    summary = usage_summary()
    assert "custom" not in summary


def test_usage_summary_shows_custom_when_configured(
    usage_file, tmp_path, monkeypatch
):
    _with_custom_domains(
        tmp_path, monkeypatch, '{"domains": ["mail.midominio.com"]}'
    )
    summary = usage_summary()
    assert "custom" in summary
    assert "offline" in summary


def test_offline_mode_skips_network(usage_file, monkeypatch):
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García", usable=False)
    assert result["token"] is None
    assert result["provider"] == "offline"
    assert result["email"].startswith("carlos.garcia@")
    assert _usage_count("offline") == 1


def test_chain_prefers_tempmail(usage_file, monkeypatch):
    _tempmail_success(monkeypatch)
    result = get_temp_email("Carlos", "García")
    assert result["email"] == "carlos_garcia@tmp.com"
    assert result["token"] == "tok2"
    assert result["provider"] == "tempmail"
    assert _usage_count("tempmail") == 1


def test_chain_falls_back_to_mailtm(usage_file, monkeypatch):
    def fake_get(url, **kwargs):
        return _Resp(200, {"hydra:member": [{"domain": "mail.tm"}]})

    def fake_post(url, **kwargs):
        if "tempmail" in url:
            raise RuntimeError("tempmail down")
        if url.endswith("/accounts"):
            return _Resp(201, {})
        return _Resp(200, {"token": "tok1"})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)

    result = get_temp_email("Carlos", "García")
    assert result["email"] == "carlos.garcia@mail.tm"
    assert result["token"] == "tok1"
    assert result["provider"] == "mailtm"
    assert _usage_count("mailtm") == 1


def test_chain_offline_when_all_providers_down(usage_file, monkeypatch):
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "García")
    assert result["token"] is None
    assert result["provider"] == "offline"
    assert result["email"].startswith("carlos.garcia@")
    assert _usage_count("offline") == 1


def test_mailtm_retries_when_address_taken(usage_file, monkeypatch):
    calls = {"accounts": 0}

    def fake_get(url, **kwargs):
        return _Resp(200, {"hydra:member": [{"domain": "mail.tm"}]})

    def fake_post(url, **kwargs):
        if url.endswith("/accounts"):
            calls["accounts"] += 1
            return _Resp(201 if calls["accounts"] >= 3 else 422, {})
        return _Resp(200, {"token": "tok1"})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)

    result = get_temp_email("Carlos", "García")
    assert result["email"] == "carlos.garcia2@mail.tm"
    assert result["token"] == "tok1"


def test_counters_within_window(usage_file, fake_clock):
    for _ in range(3):
        _record_usage("tempmail")
    assert _usage_count("tempmail") == 3
    assert _can_use("tempmail")


def test_tempmail_skipped_at_limit(usage_file, fake_clock, monkeypatch, caplog):
    limit = email_api.PROVIDER_LIMITS["tempmail"]["max"]
    for _ in range(limit):
        _record_usage("tempmail")
    assert not _can_use("tempmail")

    def fake_get(url, **kwargs):
        raise RuntimeError("mailtm down")

    def fake_post(url, **kwargs):
        raise AssertionError("tempmail must not be called at limit")

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)

    result = get_temp_email("Carlos", "García")
    assert result["token"] is None
    assert result["email"].startswith("carlos.garcia@")
    assert "at the limit" in caplog.text
    assert "mail.tm" in caplog.text


def test_usage_prunes_expired_entries(usage_file, fake_clock):
    _record_usage("tempmail")
    assert _usage_count("tempmail") == 1
    fake_clock["now"] = (
        1000 + email_api.PROVIDER_LIMITS["tempmail"]["window"] + 1
    )
    assert _usage_count("tempmail") == 0


def test_usage_persists_across_runs(usage_file, fake_clock):
    _record_usage("mailtm")
    raw = json.loads(usage_file.read_text(encoding="utf-8"))
    assert "mailtm" in raw
    assert _usage_count("mailtm") == 1


def test_usage_summary_lists_providers(usage_file):
    summary = usage_summary()
    for provider in ("mailtm", "tempmail", "offline"):
        assert provider in summary


def test_check_inbox_tempmail_parses_messages(usage_file, monkeypatch):
    def fake_get(url, **kwargs):
        assert "/v3/inboxes/tok2/emails" in url
        return _Resp(
            200,
            [
                {"from": "no-reply@shop.com", "subject": "Verify", "text": "code 123"},
                {"from": "a@b.com", "subject": "Hi", "text": ""},
            ],
        )

    monkeypatch.setattr(email_api.requests, "get", fake_get)

    messages = check_inbox(
        {"email": "x@tmp.com", "email_token": "tok2", "email_provider": "tempmail"}
    )
    assert len(messages) == 2
    assert messages[0]["from"] == "no-reply@shop.com"
    assert messages[0]["subject"] == "Verify"
    assert messages[0]["text"] == "code 123"
    assert _usage_count("read_tempmail") == 1


def test_check_inbox_tempmail_uses_body_fallback(usage_file, monkeypatch):
    def fake_get(url, **kwargs):
        return _Resp(200, [{"from": "x@y.com", "subject": "S", "body": "html body"}])

    monkeypatch.setattr(email_api.requests, "get", fake_get)

    messages = check_inbox(
        {"email": "x@tmp.com", "email_token": "t", "email_provider": "tempmail"}
    )
    assert messages[0]["text"] == "html body"


def test_check_inbox_mailtm_uses_bearer_and_fetches_bodies(usage_file, monkeypatch):
    seen_headers = {}

    def fake_get(url, **kwargs):
        seen_headers.setdefault(url, kwargs.get("headers", {}))
        if url.endswith("/messages/msg1"):
            return _Resp(200, {"id": "msg1", "text": "full body"})
        return _Resp(
            200,
            {
                "hydra:member": [
                    {
                        "id": "msg1",
                        "from": [{"address": "boss@corp.com"}],
                        "subject": "Welcome",
                    }
                ]
            },
        )

    monkeypatch.setattr(email_api.requests, "get", fake_get)

    messages = check_inbox(
        {"email": "x@mail.tm", "email_token": "mtok", "email_provider": "mailtm"}
    )
    assert len(messages) == 1
    assert messages[0]["from"] == "boss@corp.com"
    assert messages[0]["subject"] == "Welcome"
    assert messages[0]["text"] == "full body"
    assert seen_headers["https://api.mail.tm/messages"]["Authorization"] == "Bearer mtok"
    assert _usage_count("read_mailtm") == 1


def test_check_inbox_offline_identity_raises(usage_file):
    with pytest.raises(ValueError):
        check_inbox(
            {"email": "x@yopmail.com", "email_token": None, "email_provider": "offline"}
        )


def test_check_inbox_unknown_provider_raises(usage_file):
    with pytest.raises(ValueError):
        check_inbox({"email": "x@y.com", "email_token": "t", "email_provider": "old"})


def test_check_inbox_fetch_failure_returns_empty(usage_file, monkeypatch, caplog):
    def boom(*_args, **_kwargs):
        raise RuntimeError("api down")

    monkeypatch.setattr(email_api.requests, "get", boom)

    messages = check_inbox(
        {"email": "x@tmp.com", "email_token": "t", "email_provider": "tempmail"}
    )
    assert messages == []
    assert "could not query" in caplog.text


def test_corrupt_usage_file_is_backed_up_and_reset(usage_file, caplog):
    usage_file.write_text("{broken", encoding="utf-8")
    assert _usage_count("tempmail") == 0
    backups = list(usage_file.parent.glob("email_usage.corrupt.*.bak"))
    assert len(backups) == 1
    assert not usage_file.exists()
    assert "backed up" in caplog.text


def test_non_dict_usage_file_is_backed_up_and_reset(usage_file):
    usage_file.write_text("[1, 2, 3]", encoding="utf-8")
    assert _usage_count("mailtm") == 0
    assert len(list(usage_file.parent.glob("email_usage.corrupt.*.bak"))) == 1


def test_valid_usage_file_is_untouched(usage_file):
    _record_usage("tempmail")
    assert _usage_count("tempmail") == 1
    assert not list(usage_file.parent.glob("email_usage.corrupt.*.bak"))


@pytest.fixture
def keys_file(tmp_path, monkeypatch):
    monkeypatch.setattr(email_api, "KEYS_FILE", tmp_path / "email_keys.json")
    return tmp_path / "email_keys.json"


def test_set_api_key_writes_provider(keys_file):
    email_api.set_api_key("tempmail", "tm.123.abc")
    assert json.loads(keys_file.read_text(encoding="utf-8")) == {
        "tempmail": "tm.123.abc"
    }
    assert email_api.api_key("tempmail") == "tm.123.abc"


def test_set_api_key_normalizes_case_and_whitespace(keys_file):
    email_api.set_api_key("  TempMail ", "  tm.999.zzz  ")
    assert email_api.api_key("tempmail") == "tm.999.zzz"


def test_set_api_key_replaces_previous_value(keys_file):
    email_api.set_api_key("tempmail", "first-key")
    email_api.set_api_key("tempmail", "second-key")
    assert email_api.api_key("tempmail") == "second-key"


def test_set_api_key_rejects_mailtm(keys_file):
    with pytest.raises(ValueError, match="Only tempmail"):
        email_api.set_api_key("mailtm", "whatever")
    assert not keys_file.exists()


def test_set_api_key_rejects_empty_key(keys_file):
    with pytest.raises(ValueError, match="empty"):
        email_api.set_api_key("tempmail", "   ")
    assert not keys_file.exists()


def test_clear_api_key_removes_and_reports(keys_file):
    email_api.set_api_key("tempmail", "tm.123.abc")
    assert email_api.clear_api_key("tempmail") is True
    assert email_api.api_key("tempmail") is None
    assert email_api.clear_api_key("tempmail") is False
    assert json.loads(keys_file.read_text(encoding="utf-8")) == {}


def test_api_key_missing_file_is_none(keys_file):
    assert email_api.load_api_keys() == {}
    assert email_api.api_key("tempmail") is None


def test_corrupt_keys_file_is_backed_up(keys_file, caplog):
    email_api.set_api_key("tempmail", "tm.123.abc")
    keys_file.write_text("{broken", encoding="utf-8")
    assert email_api.load_api_keys() == {}
    assert len(list(keys_file.parent.glob("email_keys.corrupt.*.bak"))) == 1
    assert "backed up" in caplog.text


def test_keys_file_ignores_unknown_providers(keys_file):
    keys_file.write_text(
        json.dumps({"tempmail": "tm.1.a", "mailtm": "nope", "other": "nope"}),
        encoding="utf-8",
    )
    assert email_api.load_api_keys() == {"tempmail": "tm.1.a"}


@pytest.mark.parametrize(
    "key",
    ["tm.1234567890.SECRET", "short", "exactly-8"],
)
def test_mask_api_key_never_reveals_the_secret(key):
    masked = email_api.mask_api_key(key)
    assert key not in masked
    assert set(masked) <= set("*." + key)


def test_keys_summary_masks_stored_key(keys_file):
    email_api.set_api_key("tempmail", "tm.9998887777.MYSECRET")
    summary = email_api.keys_summary()
    assert "MYSECRET" not in summary
    assert "tm.9" in summary
    assert "no key" not in summary


def test_keys_summary_shows_free_tier_without_key(keys_file):
    summary = email_api.keys_summary()
    assert "no key" in summary
    assert str(keys_file) in summary


def test_keys_saves_stage_through_a_unique_temp_file_per_run(keys_file, monkeypatch):
    # I pin the anti-collision rule for the key store too, where every save stages its content in a uniquely named sibling so two runs can never share one temporary file.
    captured = []
    real_replace = os.replace

    def _spy(src, dst):
        captured.append(Path(src))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _spy)
    email_api.set_api_key("tempmail", "tm.1.a")
    email_api.set_api_key("tempmail", "tm.2.b")
    assert len(captured) == 2
    assert captured[0] != captured[1]
    assert captured[0].parent == keys_file.parent
    assert captured[0].name.startswith("email_keys.json.tmp-")


def test_usage_saves_stage_through_a_unique_temp_file_per_run(usage_file, monkeypatch):
    # I pin the same protection for the usage counters, which are written on every inbox creation and every read.
    captured = []
    real_replace = os.replace

    def _spy(src, dst):
        captured.append(Path(src))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _spy)
    _record_usage("offline")
    _record_usage("offline")
    assert len(captured) == 2
    assert captured[0] != captured[1]
    assert captured[0].parent == usage_file.parent
    assert captured[0].name.startswith("email_usage.json.tmp-")


def test_tempmail_request_carries_authorization_header(keys_file):
    seen = {}

    def fake_post(url, **kwargs):
        seen.update(kwargs.get("headers") or {})
        return _Resp(200, {"address": "a@b.com", "token": "tok"})

    monkey = email_api.requests.post
    email_api.requests.post = fake_post
    try:
        email_api.set_api_key("tempmail", "tm.777.SECRETKEY")
        assert email_api.get_temp_email("Ana", "Ruiz", usable=True)["provider"] == (
            "tempmail"
        )
        assert seen["Authorization"] == "Bearer tm.777.SECRETKEY"
    finally:
        email_api.requests.post = monkey


def test_tempmail_request_has_no_authorization_without_key(keys_file):
    seen = {}

    def fake_post(url, **kwargs):
        seen.update(kwargs.get("headers") or {})
        return _Resp(200, {"address": "a@b.com", "token": "tok"})

    monkey = email_api.requests.post
    email_api.requests.post = fake_post
    try:
        email_api.get_temp_email("Ana", "Ruiz", usable=True)
        assert "Authorization" not in seen
    finally:
        email_api.requests.post = monkey


def _guerrilla_success(monkeypatch, address="carlos.garcia@guerrillamailblock.com", token="sid1"):
    # I pin a guerrillamail session response while leaving every other host unreachable, so the chain or a forced call has one working provider to land on.
    def fake_get(url, **kwargs):
        if "guerrillamail" in url:
            return _Resp(200, {"email_addr": address, "sid_token": token})
        raise RuntimeError("down")

    def fake_post(url, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    monkeypatch.setattr(email_api.requests, "post", fake_post)


def test_chain_falls_back_to_guerrilla(usage_file, monkeypatch):
    _guerrilla_success(monkeypatch)
    result = get_temp_email("Carlos", "Garcia")
    assert result["email"] == "carlos.garcia@guerrillamailblock.com"
    assert result["token"] == "sid1"
    assert result["provider"] == "guerrilla"
    assert _usage_count("guerrilla") == 1


def test_guerrilla_creation_failure_returns_none(usage_file, monkeypatch):
    _no_network(monkeypatch)
    assert email_api._guerrilla_email("carlos.garcia") is None


def test_guerrilla_creation_missing_fields_returns_none(usage_file, monkeypatch):
    def fake_get(url, **kwargs):
        return _Resp(200, {"email_addr": "x@guerrillamailblock.com"})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    assert email_api._guerrilla_email("carlos.garcia") is None


def test_guerrilla_read_maps_fields(usage_file, monkeypatch):
    def fake_get(url, **kwargs):
        assert kwargs.get("params", {}).get("f") == "check_email"
        assert kwargs.get("params", {}).get("sid_token") == "sid1"
        return _Resp(
            200,
            {
                "list": [
                    {
                        "mail_from": "no-reply@shop.com",
                        "mail_subject": "Verify",
                        "mail_body": "code 123",
                    }
                ]
            },
        )

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    messages = check_inbox(
        {"email_provider": "guerrilla", "email_token": "sid1"}
    )
    assert messages == [
        {"from": "no-reply@shop.com", "subject": "Verify", "text": "code 123"}
    ]


def test_guerrilla_read_empty_on_http_error(usage_file, monkeypatch):
    _no_network(monkeypatch)
    assert email_api._guerrilla_read("sid1", 10) == []


def test_check_inbox_guerrilla_uses_session_token(usage_file, monkeypatch):
    # I route check_inbox through the provider field, so a guerrilla identity reads with its sid_token and no other API is touched.
    def fake_get(url, **kwargs):
        assert "sid_token=sid9" in url or kwargs.get("params", {}).get(
            "sid_token"
        ) == "sid9"
        return _Resp(200, {"list": []})

    monkeypatch.setattr(email_api.requests, "get", fake_get)
    assert (
        check_inbox({"email_provider": "guerrilla", "email_token": "sid9"})
        == []
    )


def test_forced_provider_pins_guerrilla(usage_file, monkeypatch):
    # I give tempmail a working API and still assert the forced choice wins, because the flag exists precisely to skip the chain.
    _tempmail_success(monkeypatch)
    _guerrilla_success(monkeypatch)
    result = get_temp_email("Carlos", "Garcia", provider="guerrilla")
    assert result["provider"] == "guerrilla"
    assert result["token"] == "sid1"
    assert _usage_count("tempmail") == 0


def test_forced_provider_falls_back_to_offline_on_failure(
    usage_file, monkeypatch
):
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "Garcia", provider="mailtm")
    assert result["provider"] == "offline"
    assert result["token"] is None
    assert result["email"].startswith("carlos.garcia@")
    assert _usage_count("mailtm") == 0
    assert _usage_count("offline") == 1


def test_forced_provider_wins_over_offline_mode(usage_file, monkeypatch):
    # I let an explicit provider beat usable=False, since the flag is the more specific instruction and the help text documents it.
    _tempmail_success(monkeypatch)
    result = get_temp_email(
        "Carlos", "Garcia", usable=False, provider="tempmail"
    )
    assert result["provider"] == "tempmail"
    assert result["token"] == "tok2"


def test_forced_offline_provider_needs_no_network(usage_file, monkeypatch):
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "Garcia", provider="offline")
    assert result["provider"] == "offline"
    assert _usage_count("offline") == 1


def test_forced_custom_without_domains_raises(usage_file, monkeypatch):
    monkeypatch.setattr(
        email_api,
        "CUSTOM_DOMAINS_FILE",
        usage_file.parent / "missing_domains.json",
    )
    with pytest.raises(ValueError):
        get_temp_email("Carlos", "Garcia", provider="custom")


def test_unknown_provider_choice_raises(usage_file):
    with pytest.raises(ValueError):
        get_temp_email("Carlos", "Garcia", provider="nope")


def test_usage_summary_lists_guerrilla(usage_file):
    summary = usage_summary()
    assert "guerrilla" in summary


def test_guerrilla_limit_never_blocks(usage_file):
    # I keep the counter honest but the provider unlimited, because guerrillamail publishes no per-IP cap and the chain must not skip it early.
    for _ in range(30):
        _record_usage("guerrilla")
    assert _can_use("guerrilla")


def test_forced_custom_provider_uses_configured_domains(
    tmp_path, monkeypatch, usage_file
):
    _with_custom_domains(
        tmp_path, monkeypatch, '{"domains": ["mail.midominio.com"]}'
    )
    _no_network(monkeypatch)
    result = get_temp_email("Carlos", "Garcia", provider="custom")
    assert result["provider"] == "custom"
    assert result["token"] is None
    assert result["email"].endswith("@mail.midominio.com")


def test_forced_provider_at_limit_falls_back_to_offline(
    usage_file, monkeypatch, caplog
):
    caplog.set_level("WARNING")
    monkeypatch.setattr(email_api, "_can_use", lambda provider: False)
    monkeypatch.setattr(email_api, "_record_usage", lambda provider: None)
    result = get_temp_email("Carlos", "Garcia", provider="tempmail")
    assert result["provider"] == "offline"
    assert result["token"] is None
    assert "at the limit" in caplog.text


def test_usage_summary_lists_read_counters(usage_file):
    _record_usage("read_tempmail")
    summary = usage_summary()
    assert "read_tempmail" in summary
    assert "reads" in summary


def test_keys_file_non_dict_is_backed_up(keys_file, caplog):
    keys_file.write_text("[1, 2, 3]", encoding="utf-8")
    assert email_api.load_api_keys() == {}
    assert len(list(keys_file.parent.glob("email_keys.corrupt.*.bak"))) == 1
    assert "backed up" in caplog.text


def test_save_keys_failure_cleans_temp_and_preserves_previous(keys_file, monkeypatch):
    email_api.set_api_key("tempmail", "tm.1.a")
    before = keys_file.read_bytes()
    real_replace = os.replace
    calls = {"n": 0}

    def _flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _flaky_replace)
    with pytest.raises(OSError):
        email_api.set_api_key("tempmail", "tm.2.b")
    assert keys_file.read_bytes() == before
    assert list(keys_file.parent.glob("email_keys.json.tmp*")) == []


def test_corrupt_keys_backup_failure_is_swallowed(keys_file, monkeypatch):
    keys_file.write_text("{broken", encoding="utf-8")

    def _boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom)
    assert email_api.load_api_keys() == {}
    assert keys_file.exists()


def test_restrict_permissions_ignores_posix_chmod_failure(tmp_path, monkeypatch):
    target = tmp_path / "keys.json"
    target.write_text("{}", encoding="utf-8")

    def _boom(*_args, **_kwargs):
        raise OSError("denied")

    monkeypatch.setattr(email_api.os, "name", "posix")
    monkeypatch.setattr(email_api.os, "chmod", _boom)
    email_api._restrict_permissions(target)


def test_restrict_permissions_ignores_windows_icacls_failure(tmp_path, monkeypatch):
    target = tmp_path / "keys.json"
    target.write_text("{}", encoding="utf-8")

    def _boom(*_args, **_kwargs):
        raise OSError("icacls missing")

    monkeypatch.setattr(email_api.os, "name", "nt")
    monkeypatch.setenv("USERNAME", "tester")
    monkeypatch.setenv("USERDOMAIN", "EXAMPLE")
    monkeypatch.setattr(subprocess, "run", _boom)
    email_api._restrict_permissions(target)


def test_mailtm_email_stops_on_non_422_account_error(monkeypatch):
    class _Domains:
        def raise_for_status(self):
            pass

        def json(self):
            return {"hydra:member": [{"domain": "mail.tm"}]}

    class _AccountError:
        status_code = 500

        def json(self):
            return {}

    monkeypatch.setattr(email_api.requests, "get", lambda *a, **k: _Domains())
    monkeypatch.setattr(email_api.requests, "post", lambda *a, **k: _AccountError())
    assert email_api._mailtm_email("local") is None


def test_mailtm_token_rejects_non_string_token(monkeypatch):
    class _Resp:
        status_code = 200

        def json(self):
            return {"token": 123}

    monkeypatch.setattr(email_api.requests, "post", lambda *a, **k: _Resp())
    assert email_api._mailtm_token("a@b.com", "pw") is None


def test_mailtm_token_retries_on_request_exception(monkeypatch):
    calls = {"n": 0}

    def _post(*_args, **_kwargs):
        calls["n"] += 1
        raise email_api.requests.ConnectionError("down")

    monkeypatch.setattr(email_api.requests, "post", _post)
    monkeypatch.setattr(email_api.time, "sleep", lambda s: None)
    assert email_api._mailtm_token("a@b.com", "pw") is None
    assert calls["n"] == 3


def test_warn_provider_reports_near_limit(usage_file, caplog):
    caplog.set_level("WARNING")
    for _ in range(12):
        _record_usage("tempmail")
    email_api._warn_provider("tempmail", "mail.tm")
    assert "near the limit" in caplog.text


def test_usage_record_gives_up_and_returns_when_lock_is_held(
    usage_file, monkeypatch
):
    lock = usage_file.with_name(usage_file.name + ".lock")
    lock.write_text("held", encoding="utf-8")
    monkeypatch.setattr(email_api.time, "sleep", lambda s: None)
    _record_usage("offline")
    assert _usage_count("offline") == 0
    assert lock.exists()


def test_usage_record_retries_when_stale_lock_unlink_fails(
    usage_file, monkeypatch
):
    lock = usage_file.with_name(usage_file.name + ".lock")
    lock.write_text("stale", encoding="utf-8")
    monkeypatch.setattr(email_api, "_is_stale_lock", lambda _lock: True)

    def _boom(self, *_args, **_kwargs):
        raise OSError("busy")

    monkeypatch.setattr(Path, "unlink", _boom)
    _record_usage("offline")
    assert _usage_count("offline") == 0


def test_usage_record_failure_cleans_temp_and_raises(usage_file, monkeypatch):
    def _boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError):
        _record_usage("offline")
    assert list(usage_file.parent.glob("email_usage.json.tmp*")) == []


def test_usage_record_ignores_lock_cleanup_failure(usage_file, monkeypatch):
    def _boom(self, *_args, **_kwargs):
        raise OSError("busy")

    monkeypatch.setattr(Path, "unlink", _boom)
    _record_usage("offline")
    assert _usage_count("offline") == 1


def test_corrupt_usage_backup_failure_is_swallowed(usage_file, monkeypatch):
    usage_file.write_text("{broken", encoding="utf-8")

    def _boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom)
    assert _usage_count("offline") == 0
    assert usage_file.exists()


def test_usage_stale_lock_probe_handles_missing_lock(tmp_path):
    assert email_api._is_stale_lock(tmp_path / "missing.lock") is False
