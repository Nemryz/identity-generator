# mcp_server.py I expose the identity generator to MCP clients over stdio as a thin wrapper around the same functions the CLI uses: describe, list_locales, generate_identity, generate_batch, inspect_source, list_source_rows, generate_from_source, list_history and delete_history. The MCP SDK is optional and imported lazily, so a base install works without it and the missing dependency becomes a controlled error naming the exact extra to install. Tool calls default to offline email generation and leave history.json untouched unless asked, which keeps repeated agent calls local and predictable.

import importlib.util
import re
from typing import Any

from identity_generator import __version__, exporter, history, source
from identity_generator import describe as cli_describe
from identity_generator.generator import (
    generate_identity as generate_identity_core,
)
from identity_generator.generator import (
    get_supported_locales,
    locale_capabilities,
    set_seed,
)
from identity_generator.main import _build_parser

_DOMAIN_SHAPE = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def mcp_available() -> bool:
    # I probe for the optional MCP engine without importing it, so callers can refuse to start the server before touching anything.
    try:
        return importlib.util.find_spec("mcp") is not None
    except (ImportError, ValueError):
        return False


def _load_mcp() -> Any:
    # I import the optional MCP server class lazily and turn its absence into a controlled error naming the exact extra to install.
    try:
        from mcp.server import MCPServer
    except ImportError as exc:
        raise SystemExit(
            "The MCP server requires the optional dependency mcp. "
            "Install it with: pip install identity-generator[mcp]"
        ) from exc
    return MCPServer


def describe() -> dict[str, Any]:
    """Return the machine-readable CLI contract: options, supported locales, identity fields, export fields and the JSON Schema. Call this first to discover capabilities."""
    return cli_describe.build_description(_build_parser())


def list_locales() -> list[dict[str, Any]]:
    """List every supported locale with its country, official document, passport shape, address style and dataset sizes."""
    return [
        locale_capabilities(locale) for locale in get_supported_locales()
    ]


def _profile(
    *,
    locale: str | None,
    gender: str | None,
    min_age: int,
    max_age: int,
    email_offline: bool,
    email_domain: str | None,
    email_provider: str,
    reuse: bool,
) -> dict[str, Any]:
    # I validate the domain shape once and delegate one profile to the core generator, so every MCP tool shares the exact same coherence and error rules as the CLI.
    if email_domain is not None and not _DOMAIN_SHAPE.fullmatch(email_domain):
        raise ValueError(
            "email_domain must be a valid domain name like mail.example.com"
        )
    return generate_identity_core(
        locale=locale,
        email_usable=not email_offline,
        reuse=reuse,
        email_provider=email_provider,
        gender=gender,
        min_age=min_age,
        max_age=max_age,
        email_domain=email_domain,
    )


def generate_identity(
    locale: str | None = None,
    gender: str | None = None,
    min_age: int = 18,
    max_age: int = 60,
    email_offline: bool = True,
    email_domain: str | None = None,
    email_provider: str = "auto",
    reuse: bool = False,
    seed: int | None = None,
    record_history: bool = False,
) -> dict[str, Any]:
    """Generate one coherent synthetic identity. `locale` is a Faker code such as es_ES or en_US; `gender` pins male or female; `min_age` and `max_age` bound the birth date (18-60 by default). `email_offline` defaults to True so the call stays local, set it to False or pass an `email_domain` (custom catch-all address on that domain, no network) to change that. `seed` makes the profile reproducible and `record_history` appends it to history.json when True (off by default)."""
    if seed is not None:
        set_seed(seed)
    try:
        identity = _profile(
            locale=locale,
            gender=gender,
            min_age=min_age,
            max_age=max_age,
            email_offline=email_offline,
            email_domain=email_domain,
            email_provider=email_provider,
            reuse=reuse,
        )
    finally:
        set_seed(None)
    if record_history:
        history.append(identity)
    return identity


def generate_batch(
    count: int = 5,
    locale: str | None = None,
    gender: str | None = None,
    min_age: int = 18,
    max_age: int = 60,
    email_offline: bool = True,
    email_domain: str | None = None,
    email_provider: str = "auto",
    seed: int | None = None,
    record_history: bool = False,
) -> list[dict[str, Any]]:
    """Generate a batch of `count` coherent synthetic identities (at least 1). `seed` reproduces the same sequence while ids and timestamps stay unique. The remaining options behave like generate_identity, and `record_history` appends the whole batch to history.json when True (off by default)."""
    if count < 1:
        raise ValueError("count must be at least 1")
    if seed is not None:
        set_seed(seed)
    identities: list[dict[str, Any]] = []
    try:
        for _ in range(count):
            identities.append(
                _profile(
                    locale=locale,
                    gender=gender,
                    min_age=min_age,
                    max_age=max_age,
                    email_offline=email_offline,
                    email_domain=email_domain,
                    email_provider=email_provider,
                    reuse=False,
                )
            )
    finally:
        set_seed(None)
    if record_history:
        history.append_many(identities)
    return identities


def inspect_source(
    path: str,
    sheet: str | None = None,
    delimiter: str | None = None,
    mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Inspect a CSV or XLSX file and return its ephemeral JSON index: format, sheets, per-column fill and type counts, row count, mapping and every issue (with `mapping` as field -> column, the mapped rows are validated too). Nothing is written to disk."""
    return source.inspect_source(
        path, sheet=sheet, delimiter=delimiter, mapping=mapping
    )


def list_source_rows(
    path: str,
    sheet: str | None = None,
    delimiter: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    """Read one page of data rows from a CSV or XLSX file without mapping or generating anything. Returns format, sheet information, headers, total row_count, the offset and the selected rows. `offset` skips that many 0-based data rows and `limit` (default 20) caps the page."""
    if offset < 0:
        raise ValueError("offset cannot be negative")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    table = source.read_source(path, sheet=sheet, delimiter=delimiter)
    rows: list[list[str]] = table["rows"]
    return {
        "format": table["format"],
        "sheet": table["sheet"],
        "sheets": table["sheets"],
        "delimiter": table["delimiter"],
        "headers": table["headers"],
        "row_count": len(rows),
        "offset": offset,
        "rows": rows[offset: offset + limit],
    }


def generate_from_source(
    path: str,
    mapping: dict[str, str],
    sheet: str | None = None,
    delimiter: str | None = None,
    row: int | None = None,
    offset: int = 0,
    count: int | None = None,
    locale: str | None = None,
    gender: str | None = None,
    min_age: int = 18,
    max_age: int = 60,
    email_offline: bool = True,
    email_domain: str | None = None,
    email_provider: str = "auto",
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Build one identity per selected row of a CSV or XLSX file. `mapping` maps identity fields to source column names (e.g. {"first_name": "Nombre"}); mapped values are kept verbatim while derived fields stay coherent. Select one 1-based data row with `row`, or a slice with `offset` (0-based skip) and `count` (default all remaining rows). `seed` derives a stable per-row seed from the base seed and the absolute row number. History is never written."""
    if email_domain is not None and not _DOMAIN_SHAPE.fullmatch(email_domain):
        raise ValueError(
            "email_domain must be a valid domain name like mail.example.com"
        )
    return source.profiles_from_source(
        path,
        mapping,
        sheet=sheet,
        delimiter=delimiter,
        locale=locale,
        email_usable=not email_offline,
        email_provider=email_provider,
        email_domain=email_domain,
        gender=gender,
        min_age=min_age,
        max_age=max_age,
        seed=seed,
        row=row,
        offset=offset,
        count=count,
    )


def list_history(limit: int | None = 10) -> list[dict[str, Any]]:
    """List the most recent identities from the local history.json projected onto the 22 export fields (email_token excluded), oldest first among the selected entries. `limit` defaults to 10 and None returns every entry."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    entries = history.get_all(limit=limit)
    return [
        {field: entry.get(field) for field in exporter.EXPORT_FIELDS}
        for entry in entries
    ]


def delete_history(identity_id: str) -> dict[str, Any]:
    """Delete the local history entry with the given UUID and report whether an entry was removed as {"deleted": true/false}."""
    return {"deleted": history.delete(identity_id)}


_TOOLS = (
    describe,
    list_locales,
    generate_identity,
    generate_batch,
    inspect_source,
    list_source_rows,
    generate_from_source,
    list_history,
    delete_history,
)


def create_server() -> Any:
    # I build the MCP server and register every tool wrapper, naming the package version so clients can display it.
    server_class = _load_mcp()
    server = server_class(
        "identity-generator",
        instructions=(
            "Coherent synthetic identity generator with CSV/XLSX source "
            "import. Call describe for the full CLI contract, list_locales "
            "for locale capabilities, generate_identity or generate_batch "
            "for synthetic profiles, and inspect_source, list_source_rows "
            "or generate_from_source for real tabular data. Tools default "
            "to offline email and never touch history.json unless asked."
        ),
        version=__version__,
    )
    for tool in _TOOLS:
        server.tool()(tool)
    return server


def main() -> None:
    server = create_server()
    server.run()


if __name__ == "__main__":
    main()
