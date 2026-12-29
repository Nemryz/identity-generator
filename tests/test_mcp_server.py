# Tests for mcp_server.py: I drive the real MCP SDK in memory so every registered tool is exercised through the actual list_tools/call_tool protocol, and one stdio subprocess checks the module entry point end to end. Source and history tools run against temporary files isolated by conftest.

import json
import sys
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters

from identity_generator import exporter, history, mcp_server, source
from identity_generator.generator import get_supported_locales
from identity_generator.schema import IDENTITY_SCHEMA

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "describe",
    "list_locales",
    "generate_identity",
    "generate_batch",
    "inspect_source",
    "list_source_rows",
    "generate_from_source",
    "list_history",
    "delete_history",
}


def _call_tool(name: str, arguments: dict | None = None):
    async def _run():
        server = mcp_server.create_server()
        async with Client(server, raise_exceptions=True) as client:
            return await client.call_tool(name, arguments or {})

    return anyio.run(_run)


def _payload(result):
    data = result.structured_content
    if isinstance(data, dict) and set(data) == {"result"}:
        return data["result"]
    return data


def _comparable(identity: dict) -> dict:
    return {
        key: value
        for key, value in identity.items()
        if key not in ("id", "created_at")
    }


def _write_csv(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "personas.csv"
    path.write_text(text, encoding="utf-8")
    return path


# --- dependency probe and server wiring ---------------------------------------------


def test_mcp_available_and_missing_dependency_hint(monkeypatch):
    assert mcp_server.mcp_available() is True
    monkeypatch.setitem(sys.modules, "mcp", None)
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert mcp_server.mcp_available() is False
    with pytest.raises(SystemExit) as excinfo:
        mcp_server._load_mcp()
    assert "identity-generator[mcp]" in str(excinfo.value)


def test_mcp_available_is_false_when_the_probe_fails(monkeypatch):
    def _boom(_name):
        raise ImportError("broken finder")

    monkeypatch.setattr(mcp_server.importlib.util, "find_spec", _boom)
    assert mcp_server.mcp_available() is False


def test_server_lists_the_documented_tools_with_schemas():
    async def _run():
        server = mcp_server.create_server()
        async with Client(server, raise_exceptions=True) as client:
            return await client.list_tools()

    listed = anyio.run(_run)
    names = [tool.name for tool in listed.tools]
    assert set(names) == EXPECTED_TOOLS
    assert len(names) == len(EXPECTED_TOOLS)
    for tool in listed.tools:
        assert tool.description
    schemas = {tool.name: tool.input_schema for tool in listed.tools}
    assert schemas["inspect_source"]["required"] == ["path"]
    assert schemas["list_source_rows"]["required"] == ["path"]
    assert schemas["generate_from_source"]["required"] == ["path", "mapping"]
    assert schemas["delete_history"]["required"] == ["identity_id"]
    assert "email_offline" in schemas["generate_identity"]["properties"]
    assert "mapping" in schemas["inspect_source"]["properties"]


def test_main_starts_the_stdio_server(monkeypatch):
    calls = []

    class _FakeServer:
        def run(self, transport="stdio"):
            calls.append(transport)

    monkeypatch.setattr(
        mcp_server, "create_server", lambda: _FakeServer()
    )
    mcp_server.main()
    assert calls == ["stdio"]


def test_stdio_entrypoint_answers_list_tools():
    # I spawn the real stdio server through the SDK client, so the console entry point path and the JSON-RPC transport are covered end to end.
    params = StdioServerParameters(
        command=sys.executable,
        args=["-X", "utf8", "-m", "identity_generator.mcp_server"],
        cwd=str(REPO_ROOT),
    )

    async def _run():
        async with Client(params, raise_exceptions=True) as client:
            return await client.list_tools()

    listed = anyio.run(_run)
    assert EXPECTED_TOOLS <= {tool.name for tool in listed.tools}


# --- discovery tools ----------------------------------------------------------------


def test_describe_tool_matches_the_cli_contract():
    payload = _payload(_call_tool("describe"))
    assert payload["schema"] == IDENTITY_SCHEMA
    assert payload["export_fields"] == list(exporter.EXPORT_FIELDS)
    flags = [
        flag for option in payload["options"] for flag in option["flags"]
    ]
    assert "--source" in flags
    assert "--describe" in flags
    assert any(
        locale["locale"] == "es_ES" for locale in payload["locales"]
    )


def test_list_locales_tool_returns_capabilities():
    payload = _payload(_call_tool("list_locales"))
    assert len(payload) == len(get_supported_locales())
    by_locale = {entry["locale"]: entry for entry in payload}
    assert by_locale["es_ES"]["country"] == "Espana"
    assert by_locale["es_ES"]["cities"] > 0
    assert by_locale["ja_JP"]["address_style"] == "Faker fallback"


# --- generation tools ---------------------------------------------------------------


def test_generate_identity_tool_stays_offline_and_reproducible():
    first = _payload(
        _call_tool(
            "generate_identity", {"seed": 42, "locale": "en_US"}
        )
    )
    second = _payload(
        _call_tool(
            "generate_identity", {"seed": 42, "locale": "en_US"}
        )
    )
    assert _comparable(first) == _comparable(second)
    assert first["email_provider"] == "offline"
    assert first["email_token"] is None
    assert first["gender"] in ("male", "female")
    assert 18 <= first["age"] <= 60
    assert history.count() == 0


def test_generate_identity_tool_constraints_and_email_domain():
    payload = _payload(
        _call_tool(
            "generate_identity",
            {
                "locale": "en_US",
                "gender": "female",
                "min_age": 25,
                "max_age": 35,
                "email_domain": "mail.example.com",
                "seed": 3,
            },
        )
    )
    assert payload["gender"] == "female"
    assert 25 <= payload["age"] <= 35
    assert payload["email"].endswith("@mail.example.com")
    assert payload["email_provider"] == "custom"
    assert payload["email_token"] is None


def test_generate_identity_tool_record_history_flag():
    default = _payload(
        _call_tool("generate_identity", {"locale": "en_US", "seed": 1})
    )
    assert history.count() == 0
    recorded = _payload(
        _call_tool(
            "generate_identity",
            {"locale": "en_US", "seed": 1, "record_history": True},
        )
    )
    assert history.count() == 1
    assert history.get_all()[0]["id"] == recorded["id"]
    assert default["id"] != recorded["id"]


def test_generate_batch_tool_returns_profiles_and_records_history():
    payload = _payload(
        _call_tool(
            "generate_batch",
            {"count": 3, "locale": "en_US", "seed": 7},
        )
    )
    assert len(payload) == 3
    assert len({entry["id"] for entry in payload}) == 3
    assert history.count() == 0
    replay = _payload(
        _call_tool(
            "generate_batch",
            {
                "count": 2,
                "locale": "en_US",
                "seed": 7,
                "record_history": True,
            },
        )
    )
    assert [_comparable(item) for item in replay] == [
        _comparable(item) for item in payload[:2]
    ]
    assert history.count() == 2


def test_generation_tools_validate_arguments():
    with pytest.raises(ValueError, match="count must be at least 1"):
        mcp_server.generate_batch(count=0)
    with pytest.raises(ValueError, match="Unknown gender"):
        mcp_server.generate_identity(gender="other")
    with pytest.raises(ValueError, match="email_domain must be a valid domain"):
        mcp_server.generate_identity(email_domain="bad domain")
    with pytest.raises(ValueError, match="limit must be at least 1"):
        mcp_server.list_history(limit=0)


# --- source tools -------------------------------------------------------------------


def test_source_tools_inspect_list_and_generate(tmp_path):
    path = _write_csv(
        tmp_path,
        "Nombre,Apellido,Email\n"
        "Ana María,López,ana@example.com\n"
        "Bruno,Gómez,bruno@example.com\n",
    )
    report = _payload(
        _call_tool(
            "inspect_source",
            {
                "path": str(path),
                "mapping": {"first_name": "Nombre"},
            },
        )
    )
    assert report["valid"] is True
    assert report["row_count"] == 2
    assert [column["name"] for column in report["columns"]] == [
        "Nombre",
        "Apellido",
        "Email",
    ]

    page = _payload(
        _call_tool(
            "list_source_rows",
            {"path": str(path), "offset": 1, "limit": 1},
        )
    )
    assert page["headers"] == ["Nombre", "Apellido", "Email"]
    assert page["row_count"] == 2
    assert page["offset"] == 1
    assert page["rows"] == [["Bruno", "Gómez", "bruno@example.com"]]

    generated = _payload(
        _call_tool(
            "generate_from_source",
            {
                "path": str(path),
                "mapping": {
                    "first_name": "Nombre",
                    "last_name": "Apellido",
                    "email": "Email",
                },
                "row": 1,
            },
        )
    )
    assert len(generated) == 1
    assert generated[0]["first_name"] == "Ana María"
    assert generated[0]["full_name"] == "Ana María López"
    assert generated[0]["email"] == "ana@example.com"
    assert generated[0]["email_provider"] is None
    assert generated[0]["email_token"] is None
    assert history.count() == 0

    sliced = _payload(
        _call_tool(
            "generate_from_source",
            {
                "path": str(path),
                "mapping": {"first_name": "Nombre"},
                "offset": 1,
                "count": 1,
            },
        )
    )
    assert [entry["first_name"] for entry in sliced] == ["Bruno"]


def test_source_tools_validate_arguments(tmp_path):
    missing = tmp_path / "missing.csv"
    with pytest.raises(source.SourceError, match="not found"):
        mcp_server.inspect_source(str(missing))
    path = _write_csv(tmp_path, "Nombre\nAna\n")
    with pytest.raises(ValueError, match="offset cannot be negative"):
        mcp_server.list_source_rows(str(path), offset=-1)
    with pytest.raises(ValueError, match="limit must be at least 1"):
        mcp_server.list_source_rows(str(path), limit=0)
    with pytest.raises(source.MappingError, match="Available columns"):
        mcp_server.generate_from_source(
            str(path), {"first_name": "Missing"}
        )
    with pytest.raises(ValueError, match="email_domain must be a valid domain"):
        mcp_server.generate_from_source(
            str(path), {}, email_domain="bad domain"
        )


# --- history tools ------------------------------------------------------------------


def test_history_tools_list_projects_fields_and_delete():
    created = mcp_server.generate_identity(
        locale="en_US", seed=5, record_history=True
    )
    listed = _payload(_call_tool("list_history", {}))
    assert len(listed) == 1
    assert set(listed[0]) == set(exporter.EXPORT_FIELDS)
    assert "email_token" not in listed[0]
    assert listed[0]["id"] == created["id"]

    deleted = _payload(
        _call_tool("delete_history", {"identity_id": created["id"]})
    )
    assert deleted == {"deleted": True}
    assert _payload(_call_tool("list_history", {})) == []
    missing = _payload(
        _call_tool("delete_history", {"identity_id": created["id"]})
    )
    assert missing == {"deleted": False}


def test_history_list_limit_returns_the_most_recent_entries():
    entries = [{"id": f"id-{index}", "full_name": f"User {index}"} for index in range(3)]
    for entry in entries:
        history.append(entry)
    listed = _payload(_call_tool("list_history", {"limit": 2}))
    assert [entry["id"] for entry in listed] == ["id-1", "id-2"]
    assert json.loads(json.dumps(listed)) == listed
