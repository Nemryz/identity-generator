# main.py I am the entry point for the identity-generator command-line tool: I parse the arguments, hand the real work over to the generator, history and exporter modules, and print a colour-coded profile to the terminal, where the colours come from colorama so they work on Windows without extra configuration. Run with: python -X utf8 main.py [options]

import argparse
import json
import re
import sys
import time
from pathlib import Path

from colorama import Fore, Style, init

from identity_generator import dataset_check, describe, email_api, exporter, source
from identity_generator import history as hist
from identity_generator.applog import setup_logging
from identity_generator.generator import (
    DATASETS_DIR,
    generate_identity,
    get_supported_locales,
    is_supported_locale,
    locale_capabilities,
    set_seed,
)
from identity_generator.schema import schema_json

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

init(autoreset=True)

_SEP_FULL = "=" * 50
_SEP_HALF = "-" * 50
_DIM = Fore.WHITE + Style.DIM
_LABEL = Fore.CYAN + Style.BRIGHT


def _row(label: str, value: str) -> None:
    # I print a single aligned label-value pair.
    print(f"  {_LABEL}{label:<18}{Style.RESET_ALL} {value}")


def print_identity(identity: dict) -> None:
    # I render a full identity profile to the terminal with colour.
    country = identity.get("country", identity["locale"])
    print(_DIM + _SEP_FULL)
    print(Fore.GREEN + Style.BRIGHT + f"  IDENTITY  —  {country}")
    print(_DIM + _SEP_FULL)
    _row("Full name", identity["full_name"])
    _row(
        "Date of birth",
        f"{identity['date_of_birth']}  ({identity['age']} yrs)",
    )
    _row("Gender", identity["gender"])
    _row("Occupation", identity["occupation"])
    _row("National ID", identity.get("national_id") or "N/A")
    _row("Passport", identity.get("passport_number") or "N/A")
    print(_DIM + _SEP_HALF)
    _row("Address", identity["address"])
    _row("City", identity["city"])
    _row("Postcode", identity["postcode"])
    _row("Country", identity["country"])
    _row("Phone", identity["phone"])
    print(_DIM + _SEP_HALF)
    _row("Email", Fore.YELLOW + identity["email"])
    _row("Username", Fore.YELLOW + identity["username"])
    _row("Nickname", Fore.YELLOW + identity["nickname"])
    _row("Password", Fore.RED + identity["password"])
    print(_DIM + _SEP_FULL)
    _row("ID", _DIM + identity["id"])
    _row("Generated at", _DIM + identity["created_at"])
    print(_DIM + _SEP_FULL)


def print_history(entries: list[dict]) -> None:
    # I render the history list as a plain table to the terminal.
    if not entries:
        print(Fore.YELLOW + "  No identities in history yet.")
        return

    header = (
        f"{'#':<4} {'Full name':<24} {'Country':<18} {'Email':<32} {'Date'}"
    )
    print(_DIM + "-" * len(header))
    print(_LABEL + header)
    print(_DIM + "-" * len(header))
    for i, entry in enumerate(entries, 1):
        created = entry.get("created_at", "")[:10]
        print(
            f"  {i:<3} {entry.get('full_name', ''):<24}"
            f" {entry.get('country', ''):<18}"
            f" {entry.get('email', ''):<32} {created}"
        )
    print(_DIM + "-" * len(header))
    print(f"  Total stored: {hist.count()}")


def _print_inbox(selector: str) -> None:
    # I fetch and render the received emails of one identity's inbox.
    identity: dict | None = None
    if selector == "_latest":
        entries = hist.get_all(limit=1)
        if not entries:
            print(Fore.YELLOW + "  No identities in history yet.")
            return
        identity = entries[-1]
    else:
        identity = hist.get_by_uuid(selector)
        if identity is None:
            print(Fore.RED + f"  No identity found with UUID {selector}.")
            return
    assert identity is not None

    print(_DIM + "\n  Checking inbox for " + Fore.YELLOW + identity.get("email", ""))
    print(_DIM + "  (emails are consumed when read from tempmail.lol)\n")
    try:
        messages = email_api.check_inbox(identity)
    except ValueError as exc:
        print(Fore.YELLOW + f"  {exc}")
        return
    if not messages:
        print(Fore.YELLOW + "  No messages received yet (or inbox unavailable).")
        return
    for i, msg in enumerate(messages, 1):
        print(f"  {i}. {_LABEL}{msg['subject']}")
        print(f"     from: {msg['from']}")
        body = msg["text"].strip()[:200]
        if body:
            print(f"     {body}")
        print()


def _print_locale_table() -> None:
    # I print one aligned row per supported locale showing what the generator really produces for it (country, official document, passport shape, address convention and dataset sizes), marking with a dash the locales that have no official document or no real-address dataset.
    widths = (8, 16, 15, 22, 16, 16)
    header = (
        "  "
        + f"{'Locale':<8}{'Country':<16}{'Document':<15}"
        + f"{'Passport':<22}{'Address':<16}{'Cities/streets':<16}"
    )
    print(_DIM + header)
    print(_DIM + "-" * (sum(widths) + 2))
    for locale in get_supported_locales():
        caps = locale_capabilities(locale)
        dataset = (
            f"{caps['cities']} / {caps['streets']}"
            if caps["cities"] is not None
            else "-"
        )
        print(
            f"  {caps['locale']:<8}{caps['country']:<16}"
            f"{caps['national_id'] or '-':<15}{caps['passport']:<22}"
            f"{caps['address_style']:<16}{dataset:<16}"
        )


_CHECK_COLUMNS = (
    "schema",
    "cities",
    "population_order",
    "postcode_coverage",
    "postcode_format",
    "streets",
)
_CHECK_HEADERS = ("Schema", "Cities", "Order", "Cover", "Format", "Streets")


def _print_dataset_report(reports: dict) -> int:
    # I render the structured dataset results as one aligned table row per locale plus the failure details underneath, and return the number of failing validators so main() can choose the exit code.
    print(_LABEL + "\n  Dataset validation\n")
    header = "  " + f"{'Locale':<10}" + "".join(
        f"{name:<10}" for name in _CHECK_HEADERS
    )
    print(_DIM + header)
    print(_DIM + "-" * (len(header) - 2))
    failures = 0
    for locale in sorted(reports):
        by_validator = {result.validator: result for result in reports[locale]}
        cells = []
        for column in _CHECK_COLUMNS:
            result = by_validator.get(column)
            if result is None:
                cells.append("?")
            elif result.passed:
                cells.append("✓")
            else:
                cells.append("✗")
        failures += sum(1 for result in reports[locale] if not result.passed)
        print(
            f"  {locale:<10}"
            + "".join(f"{cell:<10}" for cell in cells)
        )
    print()
    for locale in sorted(reports):
        for result in reports[locale]:
            if not result.passed:
                print(Fore.RED + f"  {result.message}")
    return failures


def _check_datasets_action() -> int:
    # I validate every dataset file the package ships, report the locales without a dataset as information instead of failure, and map the report onto the exit code so scripts and CI can trust it.
    reports = dataset_check.check_directory(DATASETS_DIR)
    if not reports:
        print(Fore.YELLOW + f"  No datasets found in {DATASETS_DIR}")
        return 1
    failures = _print_dataset_report(reports)
    without = sorted(set(get_supported_locales()) - set(reports))
    if without:
        print(
            _DIM
            + f"\n  Locales without a dataset (Faker fallback): {', '.join(without)}"
        )
    if failures:
        print(Fore.RED + f"\n  {failures} validation failure(s)")
        return 1
    print(Fore.GREEN + f"\n  {len(reports)} datasets checked, all valid")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    # I define and return the CLI argument parser.
    parser = argparse.ArgumentParser(
        prog="identity-generator",
        description=(
            "Generate coherent synthetic identities"
            " for privacy-conscious registrations."
        ),
    )
    parser.add_argument(
        "--locale",
        metavar="LOCALE",
        help=(
            "Faker locale code (e.g. es_ES, en_US, fr_FR). "
            "Defaults to a random choice among es_ES, es_MX, en_US."
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="export_json",
        help=(
            "Export the identity to a JSON file in the project directory. "
            "Combined with --history, print the history as a JSON array of "
            "exportable fields instead of a table."
        ),
    )
    parser.add_argument(
        "--csv",
        action="store_true",
        help="Export the generated identities to identities.csv.",
    )
    parser.add_argument(
        "--jsonl",
        action="store_true",
        dest="export_jsonl",
        help=(
            "Export the generated identities to identities.jsonl, one "
            "compact JSON object per line for data pipelines."
        ),
    )
    parser.add_argument(
        "--sqlite",
        action="store_true",
        help=(
            "Export the generated identities to identities.db, a SQLite "
            "database with one row per identity (overwritten every run, "
            "no email_token column)."
        ),
    )
    parser.add_argument(
        "--parquet",
        action="store_true",
        help=(
            "Export the generated identities to identities.parquet with an "
            "explicit string schema (requires the optional pyarrow "
            "dependency, install with pip install "
            "identity-generator[parquet])."
        ),
    )
    parser.add_argument(
        "--count",
        type=int,
        metavar="N",
        default=None,
        help=(
            "Generate N identities in one run (at least 1; default 1). With "
            "--source it limits the number of source rows to emit and "
            "defaults to every remaining row. Batch mode prints one compact "
            "line per identity instead of the full profile."
        ),
    )
    parser.add_argument(
        "--source",
        metavar="PATH",
        default=None,
        help=(
            "Generate identities from the rows of a CSV or XLSX file instead "
            "of random profiles, mapping columns with --map. Source mode "
            "never writes history.json."
        ),
    )
    parser.add_argument(
        "--sheet",
        metavar="NAME",
        default=None,
        help="Worksheet name for an XLSX source (default: the first sheet).",
    )
    parser.add_argument(
        "--inspect-source",
        action="store_true",
        dest="inspect_source",
        help=(
            "Inspect the source file and print a JSON report (columns, fills, "
            "types, issues, with --map validating the mapped rows) without "
            "writing any file or generating identities."
        ),
    )
    parser.add_argument(
        "--map",
        action="append",
        metavar="FIELD=COLUMN",
        default=None,
        help=(
            "Map an identity field to a source column (repeatable, e.g. "
            "--map first_name=Nombre --map national_id=DNI)."
        ),
    )
    parser.add_argument(
        "--row",
        type=int,
        metavar="N",
        default=None,
        help="With --source, generate only the 1-based data row N.",
    )
    parser.add_argument(
        "--offset",
        type=int,
        metavar="N",
        default=None,
        help="With --source, skip the first N data rows.",
    )
    parser.add_argument(
        "--delimiter",
        metavar="CHAR",
        default=None,
        help=(
            "With a CSV source, force the field delimiter instead of "
            "auto-detecting comma, semicolon or tab."
        ),
    )
    parser.add_argument(
        "--email-domain",
        metavar="DOMAIN",
        default=None,
        help=(
            "Build every generated email as <name><suffix>@DOMAIN (provider "
            "custom, no network) instead of using the provider chain or "
            "domains.json; a sourced email column wins."
        ),
    )
    parser.add_argument(
        "--clipboard",
        action="store_true",
        help="Copy the formatted profile to the system clipboard.",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help=(
            "Display the history of previously generated identities. "
            "Combined with --json it prints a JSON array instead."
        ),
    )
    parser.add_argument(
        "--delete",
        metavar="UUID",
        default=None,
        help=(
            "Remove the identity with the given UUID from history.json and "
            "exit with code 1 when no entry matches."
        ),
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        dest="no_history",
        help=(
            "Do not append the generated identities to history.json, so "
            "batch seeding and throwaway profiles never grow the history file."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        metavar="N",
        default=None,
        help="When showing history, limit output to the last N entries.",
    )
    parser.add_argument(
        "--list-locales",
        action="store_true",
        dest="list_locales",
        help=(
            "Print every supported locale with its country, official "
            "document, passport shape, address convention and dataset "
            "sizes, then exit."
        ),
    )
    parser.add_argument(
        "--check-datasets",
        action="store_true",
        dest="check_datasets",
        help=(
            "Validate every address dataset (structure, attribution, "
            "volumes, population order, postcode coverage and format, "
            "street uniqueness) and exit with code 1 on any failure."
        ),
    )
    parser.add_argument(
        "--email-offline",
        action="store_true",
        dest="email_offline",
        help=(
            "Generate a plausible email address without a real inbox "
            "(no network calls, no token)."
        ),
    )
    parser.add_argument(
        "--email-provider",
        choices=["auto", "custom", "tempmail", "mailtm", "guerrilla", "offline"],
        default="auto",
        dest="email_provider",
        help=(
            "Pin the inbox provider instead of walking the automatic chain "
            "(custom catch-all, tempmail.lol, mail.tm, guerrillamail, "
            "offline). An explicit provider wins over --email-offline and "
            "falls back to an offline address when it fails; 'auto' is the "
            "default chain."
        ),
    )
    parser.add_argument(
        "--email-usage",
        action="store_true",
        dest="email_usage",
        help="Show email provider usage counters and exit.",
    )
    parser.add_argument(
        "--set-key",
        nargs=2,
        metavar=("PROVIDER", "KEY"),
        dest="set_key",
        help=(
            "Store the API key for a provider (tempmail) and exit. "
            "The key is saved to email_keys.json, which is ignored by git."
        ),
    )
    parser.add_argument(
        "--clear-key",
        nargs=1,
        metavar="PROVIDER",
        dest="clear_key",
        help="Remove the stored API key for a provider and exit.",
    )
    parser.add_argument(
        "--email-keys",
        action="store_true",
        dest="email_keys",
        help="Show which providers have an API key configured (masked) and exit.",
    )
    parser.add_argument(
        "--check-inbox",
        nargs="?",
        const="_latest",
        metavar="UUID",
        dest="check_inbox",
        help=(
            "Read the inbox of the latest identity (or of the UUID given) "
            "and print received emails."
        ),
    )
    parser.add_argument(
        "--reuse",
        action="store_true",
        help=(
            "Reuse the most recent usable inbox from history instead of "
            "creating a new email (no network calls, no provider usage)."
        ),
    )
    parser.add_argument(
        "--delay",
        type=float,
        metavar="SECONDS",
        default=None,
        help="Wait SECONDS after generating (throttle for script loops).",
    )
    parser.add_argument(
        "--gender",
        choices=["male", "female"],
        default=None,
        help=(
            "Pin the identity gender and therefore the gendered first name. "
            "Defaults to a random choice between male and female."
        ),
    )
    parser.add_argument(
        "--min-age",
        type=int,
        metavar="N",
        default=18,
        dest="min_age",
        help="Minimum age for the birth date (default: 18).",
    )
    parser.add_argument(
        "--max-age",
        type=int,
        metavar="N",
        default=60,
        dest="max_age",
        help="Maximum age for the birth date (default: 60).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        metavar="N",
        default=None,
        help=(
            "Seed the random generators so the same N reproduces the same "
            "profile (pair it with --email-offline, the email provider is "
            "not deterministic)."
        ),
    )
    parser.add_argument(
        "--schema",
        action="store_true",
        help=(
            "Print the JSON Schema of an identity and exit. "
            "Combined with --json it is also written to identity.schema.json."
        ),
    )
    parser.add_argument(
        "--describe",
        action="store_true",
        help=(
            "Print a machine-readable JSON description of the CLI (options, "
            "locales with capabilities, identity fields, export fields and "
            "the JSON Schema) and exit. Intended for agents and scripts."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Write debug details to the log file and stderr.",
    )
    return parser


def main() -> None:
    # I parse the arguments and execute the action they ask for.
    parser = _build_parser()
    args = parser.parse_args()

    setup_logging(verbose=args.verbose)

    set_seed(args.seed)

    if args.locale and not is_supported_locale(args.locale):
        parser.error(
            f"unknown locale: {args.locale!r}. "
            "Run --list-locales to see the supported codes."
        )

    if args.count is not None and args.count < 1:
        parser.error("--count must be at least 1")

    if args.min_age < 0 or args.max_age < args.min_age:
        parser.error(
            "--max-age must be at least --min-age, and both must be non-negative"
        )

    if args.history and args.delete:
        parser.error("--history and --delete are mutually exclusive")

    if not args.source:
        if args.map:
            parser.error("--map requires --source")
        if args.row is not None:
            parser.error("--row requires --source")
        if args.offset is not None:
            parser.error("--offset requires --source")
        if args.sheet is not None:
            parser.error("--sheet requires --source")
        if args.delimiter is not None:
            parser.error("--delimiter requires --source")
        if args.inspect_source:
            parser.error("--inspect-source requires --source")
    else:
        if args.row is not None and (
            args.count is not None or args.offset is not None
        ):
            parser.error("--row cannot be combined with --count or --offset")
        if args.row is not None and args.row < 1:
            parser.error("--row must be at least 1")
        if args.offset is not None and args.offset < 0:
            parser.error("--offset cannot be negative")

    if args.email_domain is not None and not re.fullmatch(
        r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", args.email_domain
    ):
        parser.error(
            "--email-domain must be a valid domain name like mail.example.com"
        )

    if args.list_locales:
        print(Fore.GREEN + Style.BRIGHT + "\n  Supported locales:\n")
        _print_locale_table()
        print()
        sys.exit(0)

    if args.check_datasets:
        sys.exit(_check_datasets_action())

    if args.schema:
        print(schema_json())
        if args.export_json:
            path = exporter.to_schema_file()
            print(f"Schema written to: {path}", file=sys.stderr)
        sys.exit(0)

    if args.describe:
        print(
            json.dumps(
                describe.build_description(parser),
                indent=2,
                ensure_ascii=False,
            )
        )
        sys.exit(0)

    if args.history:
        entries = hist.get_all(limit=args.limit)
        if args.export_json:
            records = [
                {
                    field: entry.get(field)
                    for field in exporter.EXPORT_FIELDS
                }
                for entry in entries
            ]
            print(json.dumps(records, ensure_ascii=False, indent=2))
        else:
            print_history(entries)
        sys.exit(0)

    if args.delete:
        if hist.delete(args.delete):
            print(Fore.GREEN + f"\n  Deleted identity {args.delete}.\n")
            sys.exit(0)
        print(
            Fore.YELLOW
            + f"\n  No identity found with UUID {args.delete}.\n"
        )
        sys.exit(1)

    if args.email_usage:
        print(_LABEL + "\n  Email provider usage:\n")
        print(email_api.usage_summary())
        print()
        sys.exit(0)

    if args.set_key:
        provider, key = args.set_key
        try:
            email_api.set_api_key(provider, key)
        except ValueError as exc:
            print(Fore.RED + f"  {exc}")
            sys.exit(1)
        print(
            Fore.GREEN
            + f"\n  Key stored for {provider.lower()} in "
            + f"{email_api.KEYS_FILE}"
        )
        print(_DIM + "  (shown only partially, never printed in full)\n")
        sys.exit(0)

    if args.clear_key:
        provider = args.clear_key[0]
        if email_api.clear_api_key(provider):
            print(
                Fore.GREEN + f"\n  Key for {provider.lower()} removed.\n"
            )
        else:
            print(Fore.YELLOW + f"\n  No stored key for {provider}.\n")
        sys.exit(0)

    if args.email_keys:
        print(_LABEL + "\n  Email API keys:\n")
        print(email_api.keys_summary())
        print()
        sys.exit(0)

    if args.check_inbox:
        _print_inbox(args.check_inbox)
        sys.exit(0)

    # A requested export or source reader that cannot complete must refuse before the first identity exists, so a run can never leave a generated batch behind in the history without the file or read the user asked for, and the engines whose modules are always present (the stdlib SQLite module and the plain file writes) need no probe here.
    if args.parquet and not exporter.pyarrow_available():
        print(
            Fore.RED
            + "\n  Parquet export needs the optional dependency pyarrow, which is not installed."
        )
        print(
            Fore.RED
            + "  Install it with: pip install identity-generator[parquet]"
        )
        sys.exit(1)

    if (
        args.source
        and Path(args.source).suffix.lower() == ".xlsx"
        and not source.xlsx_available()
    ):
        print(
            Fore.RED
            + "\n  Reading XLSX sources needs the optional dependency openpyxl, which is not installed."
        )
        print(
            Fore.RED
            + "  Install it with: pip install identity-generator[xlsx]"
        )
        sys.exit(1)

    if args.inspect_source:
        try:
            mapping = source.parse_mapping(args.map)
        except source.MappingError as exc:
            parser.error(str(exc))
        try:
            report = source.inspect_source(
                Path(args.source),
                sheet=args.sheet,
                delimiter=args.delimiter,
                mapping=mapping,
            )
        except source.MappingError as exc:
            parser.error(str(exc))
        except source.SourceError as exc:
            print(Fore.RED + f"  {exc}")
            sys.exit(1)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        sys.exit(0 if report["valid"] else 1)

    print(_DIM + "\n  Generating identity...\n")
    if args.source:
        try:
            mapping = source.parse_mapping(args.map)
        except source.MappingError as exc:
            parser.error(str(exc))
        try:
            identities = source.profiles_from_source(
                Path(args.source),
                mapping,
                sheet=args.sheet,
                delimiter=args.delimiter,
                locale=args.locale,
                email_usable=not args.email_offline,
                reuse=args.reuse,
                email_provider=args.email_provider,
                email_domain=args.email_domain,
                gender=args.gender,
                min_age=args.min_age,
                max_age=args.max_age,
                seed=args.seed,
                row=args.row,
                offset=args.offset if args.offset is not None else 0,
                count=args.count,
            )
        except source.MappingError as exc:
            parser.error(str(exc))
        except source.SourceError as exc:
            print(Fore.RED + f"  {exc}")
            sys.exit(1)
        if len(identities) == 1:
            print_identity(identities[0])
        else:
            for i, identity in enumerate(identities, 1):
                print(
                    f"  [{i}/{len(identities)}] {identity['full_name']}"
                    f" — {identity['country']} — {identity['email']}"
                )
    else:
        count = args.count if args.count is not None else 1
        identities = []
        for i in range(count):
            try:
                identity = generate_identity(
                    locale=args.locale,
                    email_usable=not args.email_offline,
                    reuse=args.reuse,
                    email_provider=args.email_provider,
                    gender=args.gender,
                    min_age=args.min_age,
                    max_age=args.max_age,
                    email_domain=args.email_domain,
                )
            except ValueError as exc:
                print(Fore.RED + f"  {exc}")
                sys.exit(1)
            identities.append(identity)
            if count == 1:
                print_identity(identity)
            else:
                print(
                    f"  [{i + 1}/{count}] {identity['full_name']}"
                    f" — {identity['country']} — {identity['email']}"
                )
            if i < count - 1 and args.delay:
                print(_DIM + f"  [throttle] waiting {args.delay}s...")
                time.sleep(args.delay)

    if not args.no_history and not args.source:
        hist.append_many(identities)
    if len(identities) > 1:
        print(
            Fore.GREEN
            + f"\n  Batch complete: {len(identities)} identities"
        )

    if args.export_json:
        for identity in identities:
            path = exporter.to_json_file(identity)
            print(Fore.GREEN + f"\n  Exported to: {path}")

    if args.csv:
        path = exporter.to_csv_file(identities)
        print(Fore.GREEN + f"\n  CSV written to: {path}")

    if args.export_jsonl:
        path = exporter.to_jsonl_file(identities)
        print(Fore.GREEN + f"\n  JSONL written to: {path}")

    if args.sqlite:
        path = exporter.to_sqlite_file(identities)
        print(Fore.GREEN + f"\n  SQLite database written to: {path}")

    if args.parquet:
        path = exporter.to_parquet_file(identities)
        print(Fore.GREEN + f"\n  Parquet file written to: {path}")

    if args.clipboard:
        try:
            exporter.to_clipboard(identities[-1])
            print(Fore.GREEN + "\n  Profile copied to clipboard.")
        except Exception as exc:  # noqa: BLE001 - pyperclip raises various types depending on OS
            print(Fore.RED + f"\n  Clipboard unavailable: {exc}")

    if len(identities) == 1 and args.delay:
        print(_DIM + f"\n  [throttle] waiting {args.delay}s...")
        time.sleep(args.delay)

    print()


if __name__ == "__main__":
    main()
