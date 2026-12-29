# identity-generator

[![CI](https://github.com/Nemryz/identity-generator/actions/workflows/ci.yml/badge.svg)](https://github.com/Nemryz/identity-generator/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-725%20passed-brightgreen.svg)](tests)

A command-line tool that produces complete, self-consistent synthetic identities. Every field in a generated profile (name, address, phone, postcode) belongs to the same country and language, so the data reads as coherent rather than a random mix of regional formats. Profiles are saved to a local history file and can be exported as JSON or CSV, or copied to the clipboard.

All data is entirely fictional. No real person is referenced or affected.

## Quick start

    pip install -r requirements.txt
    python -X utf8 main.py --locale es_ES

Reproduce the exact same identity whenever you need it, and export a batch for a database seed:

    python -X utf8 main.py --seed 42 --email-offline --count 100 --csv

No configuration, no database and no API key are needed to get a usable profile, and `--email-offline` keeps the whole run local if you do not want a real inbox created. Docker works too, see the Docker section below.

## Use cases

Registering on services that require personal data when you do not want to share your real information, testing forms and sign-up flows during development, and generating realistic seed data for demos.

## Why not Faker directly?

Faker produces fields. This produces a person that survives a real registration form.

Calling `Faker` yourself gives you independent values, so a profile assembled from several providers can contradict itself: a Spanish name next to a German postcode, or a passport serial in the wrong shape. Here the locale drives every field at once, the official document passes the country's own check digit, the city is a real one with its real postal code, and the address follows the local convention.

| | Faker directly | identity-generator |
|---|---|---|
| Official national document | Provider exists (NIF, SSN, CPF) but nothing validates it | Ten locales with the country's own control letters and check digits, `null` where there is none |
| Address | Plausible string from the locale provider | Real cities, real postcodes and real streets from GeoNames and OpenStreetMap in 11 locales |
| Email | A string that goes nowhere | A real temporary inbox you can read with `--check-inbox`, or offline on request |
| Coherence | Per field, you assemble it | Per profile, the locale drives everything |
| Reproducibility | `Faker.seed()` exists | `--seed` repeats the whole profile including the password, and the batch sequence too |
| Output | Dict you have to serialise | JSON, CSV, JSONL, clipboard, plus a published JSON Schema |
| Shape | A library you code against | A CLI you script, also usable as a library |

Use Faker directly when you want a single value of one kind, when you already have your own coherence layer, or when you need a provider this tool does not wrap. Use this tool when the output has to pass a form that validates the data it receives.

### Other tools worth knowing

These do different jobs and are worth a look if they match yours better:

- [faker-cli](https://github.com/zcaceres/faker-cli): agent-friendly CLI wrapping faker-js, with schema templates, NDJSON and a `--describe` mode for discovery. The right pick if you want faker-js coverage from the shell.
- [fauxdata](https://github.com/aborruso/fauxdata): generate and validate datasets from YAML schemas, with Parquet output and the ability to infer a schema from real data. The right pick when you need column types, constraints and a validation pass over rows of business data.
- [demo-data-simulator](https://github.com/ozbayorcun/demo-data-simulator): agent-inferred demo data for business workflows, with linked entities, lifecycle events and a reproducibility manifest. The right pick for SaaS demos where the relationships between tables matter more than any single row.

## Requirements

Python 3.10 or newer. Install dependencies with:

    pip install -r requirements.txt

To run the automated test suite (see Testing) also install the development dependencies:

    pip install -r requirements-dev.txt

The same thing through the package metadata, which is what you would use if you installed from a checkout:

    pip install -e ".[dev]"

Once the package is installed you get an `identity-generator` command that is equivalent to `python -X utf8 main.py`:

    identity-generator --locale es_ES

Optional extras install the optional engine for each feature: `pip install "identity-generator[parquet]"` for Parquet export, `identity-generator[xlsx]` for XLSX sources and `identity-generator[mcp]` for the MCP server.

## Usage

Generate one identity with a random locale:

    python -X utf8 main.py

Generate with a specific locale:

    python -X utf8 main.py --locale es_ES

Export to a JSON file:

    python -X utf8 main.py --locale en_US --json

Copy the profile to the clipboard:

    python -X utf8 main.py --clipboard

Combine flags:

    python -X utf8 main.py --locale fr_FR --json --clipboard

Show history of all generated identities:

    python -X utf8 main.py --history

Show only the last five entries:

    python -X utf8 main.py --history --limit 5

Print the history as JSON for scripts, projected onto the same 22 export fields (no email_token):

    python -X utf8 main.py --history --json

Remove one identity from history by UUID (exits with code 1 when no entry matches):

    python -X utf8 main.py --delete <uuid>

List every supported locale with what the generator actually produces for it:

    python -X utf8 main.py --list-locales

The output is a table with one row per locale showing the country, the official document (or a dash when the locale has none, which is why those identities carry a null national_id), the passport serial shape, the address convention and the dataset sizes. Locales without a real-address dataset show "Faker fallback" because they take the address from Faker instead.

Validate every address dataset against the quality rules the generator depends on (see Validating the address datasets):

    python -X utf8 main.py --check-datasets

Generate a plausible email without a real inbox (no network calls):

    python -X utf8 main.py --email-offline

Build emails on one explicit catch-all domain without the network (provider custom, no token):

    python -X utf8 main.py --email-domain mail.example.com --locale en_US

Reuse the most recent usable inbox instead of creating a new one:

    python -X utf8 main.py --reuse

Read the inbox of the latest identity (or of a specific UUID):

    python -X utf8 main.py --check-inbox
    python -X utf8 main.py --check-inbox <uuid>

Show email provider usage counters:

    python -X utf8 main.py --email-usage

Store an API key for a provider and inspect the stored ones (masked):

    python -X utf8 main.py --set-key tempmail <your-key>
    python -X utf8 main.py --email-keys
    python -X utf8 main.py --clear-key tempmail

Print the JSON Schema of an identity (for validating exported data or generating clients):

    python -X utf8 main.py --schema

Combined with --json the schema is also written to identity.schema.json. The schema is the machine-readable contract of the output: every field with its type, nullability (national_id is null for locales without an official document) and the guarantees of the generated password. The test suite validates real identities against it, so the schema cannot drift from the code.

Print a machine-readable description of the whole CLI for agents and scripts (options with choices and defaults, supported locales with their capabilities, identity fields, export fields and the JSON Schema) and exit:

    python -X utf8 main.py --describe

Wait N seconds after generating (throttle for script loops):

    python -X utf8 main.py --delay 2

Write debug details to identity-generator.log and stderr:

    python -X utf8 main.py --verbose

Generate 50 identities as CSV rows for database seeding:

    python -X utf8 main.py --count 50 --csv

Batch mode prints one compact line per identity, writes all of them to history and writes identities.csv (overwritten every run, no email_token column). Combine with --delay to stay inside email provider limits, or --email-offline for a fully offline batch. Add --no-history to keep a seeding or throwaway run out of history.json entirely:

Write the same batch as newline-delimited JSON instead, one compact object per line, ready for jq or a data loader:

    python -X utf8 main.py --count 50 --jsonl

The JSONL file is overwritten every run and keeps every identity in a single file, so it can be read incrementally while a longer batch is still running. Like the CSV it omits email_token, which means the records carry 22 of the 23 fields described by the schema (see --schema). Use --json when you need the full identity including the inbox token.

Store the same batch as a queryable SQLite database instead:

    python -X utf8 main.py --count 50 --sqlite

The database identities.db is overwritten every run and holds one identities table with a row per identity, every column as text and the identity id as primary key, carrying the same 22 schema fields the CSV and the JSONL carry (no email_token, which is a credential). The file is built in a uniquely named temporary database first and only replaces the previous one after a clean commit, so concurrent runs never share the staging file and a failed run never destroys a database that was still valid. Query it directly with sqlite3 identities.db "SELECT full_name, email FROM identities".

Write the same batch as a Parquet file for analytics tooling (Pandas, Polars, DuckDB, Spark):

    python -X utf8 main.py --count 50 --parquet

The file identities.parquet is overwritten every run and declares one explicit string column per exportable field (the same 22 fields, no email_token), so the schema is stable instead of inferred from whatever the first record carries, and optional values land as nulls. Parquet needs the optional engine pyarrow, which the package does not install by default. Install it with pip install identity-generator[parquet] and the flag prints exactly that hint when it is missing. The engine is probed before the first identity is generated, so a run without it exits with code 1 and never leaves a generated batch in the history without the requested file, and the file itself is written through a uniquely named temporary sibling that replaces the previous export only after the write completes, so a failing run cannot destroy a file that was still valid.

Reproduce the same identity on every run with a seed:

    python -X utf8 main.py --seed 42 --email-offline

The seed covers the whole profile (name, date of birth, address, national ID, passport, username, nickname and password). Two things stay out of it: the email address when it comes from a live provider (pair the seed with --email-offline and the address repeats as well, making the run fully reproducible) and the id and created_at metadata, which are always unique so history entries never collide. In batch mode the whole sequence is reproducible, and the identities inside one run are still different from each other.

Pin the gender and narrow the age window the birth date is drawn from:

    python -X utf8 main.py --gender female --min-age 25 --max-age 35

The gender defaults to a random choice between male and female, and the birth date lands between 18 and 60 years old unless --min-age and --max-age say otherwise. --count must be at least 1.

Generate identities from the rows of a CSV or XLSX table of real data, mapping its columns to identity fields:

    python -X utf8 main.py --source clientes.xlsx --sheet Clientes --map first_name=Nombre --map last_name=Apellido --map national_id=DNI --email-domain mail.example.com --jsonl

Columns are read as text (outer whitespace trimmed, accents, case and leading zeros preserved) and every unmapped field is generated around the sourced values, so the full name, age, username, nickname and email local part stay coherent with the row. Source mode never writes history.json. CSV delimiters (comma, semicolon, tab) are auto-detected and --delimiter forces one. XLSX needs the optional extra pip install identity-generator[xlsx] and the legacy .xls format must be converted to .xlsx or CSV first.

Inspect a source before generating to see its columns, fill counts, inferred types and issues without writing anything (add --map to validate the mapped rows too):

    python -X utf8 main.py --source clientes.xlsx --inspect-source

Choose one data row with --row N or a slice with --offset N --count N, and pin a deterministic profile per row with --seed N (each row is seeded from the base seed and its absolute data row number):

    python -X utf8 main.py --source clientes.csv --map first_name=Nombre --row 12 --json
    python -X utf8 main.py --source clientes.csv --map first_name=Nombre --offset 0 --count 100 --seed 7 --sqlite

The -X utf8 flag is required on Windows to ensure special characters render correctly in the terminal. On Linux and macOS it is optional.

## Supported locales (selection)

    es_ES   Spain
    es_MX   Mexico
    es_AR   Argentina
    es_CL   Chile
    es_CO   Colombia
    en_US   United States
    en_GB   United Kingdom
    fr_FR   France
    de_DE   Germany
    it_IT   Italy
    pt_BR   Brazil

Run --list-locales to see the full list with the document, passport shape, address convention and dataset sizes of each one.

## Generated fields

    full_name       First and last name matching the locale language.
    date_of_birth   Random date producing an age between 18 and 60.
    age             Calculated from date_of_birth.
    gender          Randomly male or female.
    address         Street address in the locale format. For the 11
                    locales with an address dataset (see Data sources)
                    it combines a real street name with a house number
                    following the local convention ("Calle X 123" in
                    Spain, "123 Main Street" in the US, "Rua X, 123" in
                    Brazil). Other locales use Faker.
    city            For the 11 dataset locales, a real city from the
                    dataset picked weighted by population. Other locales
                    use Faker.
    postcode        Real postal code of the generated city (dataset
                    locales) or a Faker postcode in the locale format.
    country         Derived from the locale code.
    national_id     Official national ID for locales with a Faker
                    provider: DNI/NIF (Spain), CURP (Mexico), RUT (Chile),
                    cédula NUIP (Colombia), SSN (US), National Insurance
                    Number (UK), NIR (France), German pension number
                    (Germany), codice fiscale (Italy), CPF (Brazil).
                    Null for locales without one (e.g. es_AR).
    passport_number Plausible passport serial in the locale's official
                    length/shape (e.g. 9 digits for the US, 3 letters +
                    6 digits for Spain). Always present.
    phone           Phone number in the locale format.
    occupation      Random job title.
    email           Real temporary inbox with an address built from the
                    identity's names (tempmail.lol, then mail.tm, then
                    guerrillamail), or a plausible address on a disposable
                    domain when offline.
    email_token     Inbox token enabling the --check-inbox command.
                    Null when the email has no real inbox. Excluded from
                    the CSV and JSONL exports.
    email_provider  Provider that owns the inbox ("custom", "tempmail",
                    "mailtm", "guerrilla" or "offline"). Tells
                    --check-inbox which API to query.
    username        ASCII-safe string built from the first name and birth year.
    nickname        Short informal handle derived from the first syllable
                    of the first name plus a random suffix.
    password        Random 16-character password with guaranteed uppercase,
                    lowercase, digit and symbol, avoiding ambiguous
                    characters (I, l, 1, O, 0). The four guaranteed class
                    characters plus twelve drawn from the full 64-character
                    pool give roughly 90 bits of entropy worst case, well
                    above the NIST 800-63B recommendation.
    id              UUID v4.
    created_at      ISO 8601 timestamp in UTC.

## Temporary email providers

Emails are created against three free public APIs (no account or API key required), in order:

0. Custom catch-all domain (see below), when configured.
1. tempmail.lol: the inbox token is returned in the same response as the address. Free tier: inbox expires after 1 hour, 15 inboxes per 30 minutes per IP. With a stored API key the limits become per-account, the inbox lasts longer and custom domains are available.
2. mail.tm: custom address, its /token endpoint can lag behind account creation, so the token is best-effort. 8 requests per second per IP.
3. guerrillamail: one request pins the identity's local part onto a fresh session (set_email_user starts the session for that user) and the sid_token it hands back reads the mailbox later. No published per-IP limit, but its domains (`guerrillamailblock.com` among them) are the most widely blocklisted by signup forms, so it sits last in the chain.

When all providers are unreachable or rate-limited, a plausible address on a known disposable domain is produced without an inbox (email_token is null). Use --email-offline to force this mode.

The `--email-provider` flag short-circuits the chain: `--email-provider guerrilla` (or tempmail, mailtm, custom, offline) tries that provider alone, and when it fails the run falls back to an offline address with a warning instead of handing back a different real provider. An explicit provider also wins over `--email-offline`, since the flag is the more specific instruction. `--email-provider custom` raises a friendly error when no catch-all domain is configured in domains.json.

Read operations (--check-inbox) query the inbox with the stored token: tempmail.lol consumes the emails it returns (limit 10 by default), mail.tm and guerrillamail keep them. Identities created before the email_provider field existed cannot be read, so regenerate them.

Usage counters per provider are persisted in email_usage.json (ignored by git) so the chain skips a provider before it rejects the request. A warning is printed to stderr at 80% of a provider's limit. Reads are counted too (read_tempmail / read_mailtm / read_guerrilla, informational, no hard limit).

All API calls use a 5-second timeout, so a provider that stops responding (connection hangs rather than failing) still falls through to the next step of the chain instead of blocking the CLI indefinitely. If email_usage.json is ever corrupted it is backed up to email_usage.corrupt.<timestamp>.bak and the counters restart from zero with a logged warning, mirroring the history.json protection.

## Provider API keys

Only tempmail.lol has paid tiers that accept an API key. mail.tm is permanently free with no keys, so --set-key rejects it instead of silently ignoring the value. A key moves tempmail.lol from per-IP limits to per-account limits, extends the inbox lifespan (10 hours on Plus, 30 on Ultra) and unlocks your own custom domains.

Store it with the command below. The key is written to email_keys.json, which is ignored by git, written atomically and left readable only by your user account on POSIX systems. The file format is the one shown in email_keys.example.json, so you can also create the file by hand:

    {"tempmail": "tm.1234567890.your-key-here"}

Check what is configured, remove it again:

    python -X utf8 main.py --email-keys
    python -X utf8 main.py --clear-key tempmail

The key is never printed in full: --email-keys shows only the first and last four characters (tm.9...e123), and --set-key confirms the file path without echoing the value, so secrets do not leak into scrollback, screenshots or the log file. If email_keys.json is ever corrupted it is backed up to email_keys.corrupt.<timestamp>.bak instead of being silently reset. You can point the tool at a different location with the EMAIL_KEYS_FILE environment variable.

The key is sent as an Authorization bearer header on inbox creation and inbox reads. The local rate counters in email_usage.json still apply, so a key does not remove the throttle: with a Plus or Ultra account you can raise them in PROVIDER_LIMITS (email_api.py) to match your plan.

## Custom catch-all domain

Many services block disposable domains outright. If you own a domain you can make every generated address deliverable with a catch-all rule — no API, no rate limits, nothing to block. This is the recommended setup for regular use.

1. In Cloudflare Email Routing (free) or ImprovMX, add your domain and a catch-all rule that forwards to your real inbox.
2. Copy `domains.example.json` to `domains.json` (ignored by git) and put your domain in it:

       {"domains": ["mail.midominio.com"]}

3. Done. Generated addresses look like `carlos.garcia.4821@mail.midominio.com` and arrive in your inbox. --check-inbox reports that the address is forwarded, since there is no API to read (the messages land in your real mail client).

Without domains.json the tool behaves exactly as before (tempmail.lol, then mail.tm, then guerrillamail, then the offline fallback).

## Where the files live

State, secrets and the log belong to you, so they live in a per-user data directory instead of next to the code, which matters because once the tool is installed with pip the project directory is `site-packages`, where writing a history file would either fail for lack of permissions or pollute every other package in the environment.

| File | Location | Override |
|---|---|---|
| history.json | per-user data directory | `IDENTITY_HISTORY_FILE` |
| email_usage.json | per-user data directory | `EMAIL_USAGE_FILE` |
| email_keys.json | per-user data directory | `EMAIL_KEYS_FILE` |
| domains.json | per-user data directory | `CUSTOM_DOMAINS_FILE` |
| identity-generator.log | per-user data directory | `IDENTITY_LOG_FILE` |
| The whole directory | platform default | `IDENTITY_HOME` |

The per-user directory is `%LOCALAPPDATA%\identity-generator` on Windows, `~/Library/Application Support/identity-generator` on macOS and `$XDG_DATA_HOME/identity-generator` (or `~/.local/share/identity-generator`) on Linux. Nothing here is committed to git. If the tool finds a file in the old location and no file in the new one, it moves it across once and says so in the log, so nobody ends up with two diverging histories.

Exports go somewhere different on purpose: `identities.csv`, `identities.jsonl`, `identities.db`, `identities.parquet`, `identity.schema.json` and the individual JSON files are written to the current working directory, since they are the output you asked for right now and belong where you are standing.

    python -X utf8 main.py --verbose --list-locales > locales.txt

## History

Each generated identity is automatically appended to history.json in the per-user data directory, unless --no-history is passed or the identities come from --source, which never writes history.json. The file is created on first use and there is no automatic limit on the number of entries.

Writes take an exclusive lock file created with O_EXCL, which the operating system guarantees atomically across processes, so two parallel CLI runs cannot lose entries (verified by a two-process test). Saves are atomic too (a uniquely named temporary sibling renamed into place), so an interrupted write never leaves a truncated history and a failed save cleans up its staging file. If the file is corrupted it is backed up to history.corrupt.<timestamp>.bak and the error is logged instead of being silently destroyed. Every user-facing message, error and log line is written in English, matching the rest of the tool.

--history --json prints the entries as a JSON array projected onto the same 22 export fields the other outputs carry (no email_token) while respecting --limit, and --delete <uuid> removes one entry under the same lock and atomic save, exiting with code 1 when no entry matches. The two flags are mutually exclusive.

## Testing

The project ships a fully automated test suite written with pytest, whose default run collects 725 tests across 20 modules plus a separate network suite of 3 tests that only runs when you ask for it, and every number below is exactly what pytest reports when it collects the file:

    tests/test_generator.py  101 tests   identity fields, names, passwords, locale capabilities
    tests/test_datasets.py    66 tests   address dataset schema and quality
    tests/test_dataset_check.py  25 tests   the dataset validators themselves, broken synthetic datasets and structured results
    tests/test_build_datasets.py  26 tests   the dataset builder helpers: zip parsing, postcode matching and street filtering
    tests/test_addresses.py   25 tests   real addresses and postcodes
    tests/test_documents.py   26 tests   official national IDs and passports
    tests/test_email_api.py   85 tests   provider chain, rate limits, tokens and API keys
    tests/test_email_resilience.py  8 tests   provider failures, rate limits and corrupted state
    tests/test_history.py     35 tests   persistence, locking, concurrency
    tests/test_main.py        90 tests   command-line flags, seeded reproducibility, table output
    tests/test_exporter.py    21 tests   JSON, CSV, JSONL, SQLite, schema and clipboard exports
    tests/test_export_sqlite.py  11 tests   the SQLite export itself, queried back with real SQL
    tests/test_export_parquet.py  13 tests   the Parquet export itself, read back through pyarrow
    tests/test_properties.py  24 tests   property-based invariants (Hypothesis)
    tests/test_schema.py      41 tests   the JSON Schema contract and its drift guards
    tests/test_paths.py       12 tests   user data dir resolution, env overrides, legacy migration
    tests/test_applog.py       3 tests   shared logger wiring and idempotency
    tests/test_repo_integrity.py 54 tests   the repo itself: compilation, dependencies, packaging metadata, README claims
    tests/test_mcp_server.py  16 tests   the MCP server tools, schemas, history/source bridge and stdio entry point
    tests/test_source.py      43 tests   CSV and XLSX sources: reading, inspection, mapping and preset profiles
    tests/test_network.py      3 tests   real provider contracts against tempmail.lol, mail.tm and guerrillamail, excluded from the default runs (see The network suite)

Run the whole suite with:

    python -X utf8 -m pytest tests/ -q

The tests are integration-first: they exercise the real filesystem, the real Faker providers and the real address datasets in data/addresses/. The only external interaction that is stubbed is the temporary-email API, so the default runs are fully offline, and the three tests that exercise the real providers live in their own network-marked suite described below. Every feature is covered by at least one test that follows its happy path end to end.

Several tests exist to catch drift rather than to cover a line of code, and they are the ones that keep future changes honest. The schema and the generator are held to each other (every field generate_identity returns must be declared in the JSON Schema and every declared field must come back), the display label of an official document must exist for every locale that has a provider, and the CSV and the JSONL export must carry the same field set, so adding a locale or a field without finishing the surrounding wiring fails the suite with a message naming the offender instead of shipping quietly. Malformed values are fed to the schema on purpose too, which is what proves the constraints actually bite.

Property-based tests (test_properties.py, using Hypothesis) generate random unicode names and sample exotic Faker locales to verify the invariants that directed tests cannot enumerate by hand: every generated identity has non-empty ASCII-safe usernames and emails, valid passport shapes, dataset addresses that always stay inside their locale's data, seeded runs repeat exactly for any seed while their ids stay unique, and identities from randomly sampled locales satisfy the published schema. The properties whose subject is determinism run with derandomize enabled so their examples are stable, and any other failure replays with pytest --hypothesis-seed=<seed> using the seed Hypothesis prints. A real two-process concurrency test verifies that parallel CLI runs never lose history entries (see History).

The network suite lives in tests/test_network.py behind a marker that the default pytest command deselects, so it only runs when someone asks for it with `python -X utf8 -m pytest tests/ -m network` and a real internet connection. It creates a real inbox at tempmail.lol and another at mail.tm and reads both, verifying the status codes, the payload keys and the message shapes that the mocked tests imitate, because a provider contract that changes silently is invisible everywhere else. Each manual run consumes a couple of inbox creations of the tempmail.lol free tier quota of 15 per 30 minutes per IP, so run it sparingly, ideally after touching `identity_generator/email_api.py` or when a user reports a provider error.

Every push and pull request runs the full suite on GitHub Actions (ubuntu-latest and windows-latest, Python 3.10, 3.12 and 3.13), so a broken commit cannot land unnoticed, and the coverage step fails below 85%. A build job additionally creates the sdist and the wheel, runs `twine check`, and installs the wheel into a clean venv, where it must generate a real address from the packaged dataset.

## Docker

Build the image:

    docker build -t identity-generator .

Generate one identity:

    docker run --rm identity-generator --locale en_US

Export to a JSON file and retrieve it on the host:

    docker run --rm -v "%cd%\output:/app/output" identity-generator --locale es_MX --json

On Linux or macOS replace %cd% with $(pwd).

The --clipboard flag does not work inside a container because there is no display or clipboard mechanism available. Use --json and mount a volume instead.

## MCP server

The optional MCP server exposes the generator over stdio for MCP-capable clients such as OpenCode, Claude Desktop, Cursor or VS Code Copilot Chat. Install the extra and launch the console script:

    pip install "identity-generator[mcp]"
    identity-generator-mcp

The same server starts with `python -m identity_generator.mcp_server` from a checkout. It needs no network and stores no state unless a tool asks for it: tools default to offline email and never touch history.json unless `record_history` is true.

Available tools: describe (the same contract as --describe), list_locales, generate_identity, generate_batch, inspect_source, list_source_rows, generate_from_source, list_history and delete_history. The generation tools accept the same constraints as the CLI (locale, gender, min_age, max_age, email_offline, email_domain, seed), while the source tools wrap the CSV/XLSX reader so an agent can inspect a workbook, page its rows and build profiles from mapped columns without running a shell. list_history projects onto the 22 export fields (no email_token) and delete_history removes an entry by UUID.

An example client configuration:

    {"mcpServers": {"identity-generator": {"command": "identity-generator-mcp"}}}

## Source files

The code lives in the `identity_generator` package and the root `main.py` is a launcher that keeps `python -X utf8 main.py` working exactly as before, so the tool runs the same way from a checkout and the same way from an installed copy, where the entry point is the `identity-generator` command.

main.py

    The launcher at the repository root. It only puts the repository on sys.path and hands over to the package, so `python -X utf8 main.py [options]` keeps working and there is a single implementation rather than a second copy to keep in sync.

identity_generator/__init__.py

    The public surface of the package, small on purpose: generate_identity() returns one coherent profile, set_seed() makes a run reproducible, locale_capabilities() describes what a locale yields, and IDENTITY_SCHEMA is the machine-readable contract of the output. Importing the package is enough to generate identities without touching the terminal.

identity_generator/main.py

    Parses command-line arguments using argparse and coordinates all other modules. Handles terminal colour output via colorama so that escape codes work on Windows as well as Unix systems. The stdout encoding is set to UTF-8 at startup so that accented characters print correctly regardless of the system default. Calls setup_logging() at startup, --verbose enables DEBUG detail in the log file and on stderr.

identity_generator/mcp_server.py

    Optional MCP server over stdio (the identity-generator-mcp console script, installable with the mcp extra) that wraps the same functions the CLI uses as nine typed tools: describe, list_locales, generate_identity, generate_batch, inspect_source, list_source_rows, generate_from_source, list_history and delete_history. The MCP SDK is imported lazily with an install hint when missing, tools default to offline email generation and leave history.json untouched unless record_history is true, and the stdlib entry point guards main() behind __main__ so imports never start the server.

identity_generator/paths.py

    Decides where this tool keeps its files, which is the piece that has to change when the tool stops being a checkout. State, secrets and the log resolve to a per-user data directory and exports to the current directory, an environment variable always wins over either, and a file found in the old location is migrated once and logged so nobody ends up with two diverging histories. IDENTITY_HOME moves the whole directory.

identity_generator/applog.py

    Minimal structured logging shared by every module. setup_logging() attaches a file handler (identity-generator.log in the per-user data directory, overridable via IDENTITY_LOG_FILE) and a stderr handler, modules log through get_logger() instead of printing to stderr directly. Outside main.py the loggers are safe to use with no configuration, so tests capture records via pytest's caplog.

identity_generator/generator.py

    Contains the generate_identity function, which creates a Faker instance for the chosen locale and uses it to produce every regional field, and also accepts pinned overrides and an explicit email_domain so sourced values keep the derived fields (full name, age, username, nickname and email local part) coherent. Helper functions handle gendered first names, ASCII-safe username construction, syllable-based nickname derivation, safe calls to Faker providers that may not exist for every locale, and NIST-aligned password generation (16 characters, guaranteed character classes, no ambiguous glyphs) via the operating system secure random source, which the seeded random module replaces when a seed is active.

identity_generator/describe.py

    Assembles the machine-readable contract of the CLI printed by --describe, one JSON document holding every option with its choices and defaults, the supported locales with their capabilities, the identity and export field lists and the JSON Schema. It is built from the live parser, generator, exporter and schema objects, so the description cannot drift from what the CLI actually accepts, and agents or scripts can discover the tool without parsing --help or reading the source.

identity_generator/email_api.py

    Creates a real temporary inbox whose address is built from the identity's names, using the tempmail.lol API first, the mail.tm API as second choice and guerrillamail as third. When a custom catch-all domain is configured in domains.json it is used first: addresses are deliverable to the user's real inbox with no API and no rate limits. The --email-provider choice pins a single provider for one run instead of walking the chain, and falls back to offline when that provider fails. The returned token is stored with the identity so the inbox can be read later with check_inbox(), which fetches received emails for --check-inbox. When all real-inbox providers are unreachable or rate-limited, a plausible address is constructed locally using a hardcoded list of known disposable mail domains. It also owns the API key store (email_keys.json, written atomically with restricted permissions, backed up when corrupted) and injects the stored tempmail.lol key as an Authorization bearer header, while keys are only ever displayed masked. Per-provider usage counters are persisted in email_usage.json to respect rate limits. No API key or account is required.

identity_generator/dataset_check.py

    Validates the real-address datasets the generator consumes, one structured result per check: file structure and the GeoNames and OpenStreetMap attributions, city and street volumes, population strictly positive and sorted descending, postcode coverage and per-country format, and street uniqueness compared after NFKC normalization, whitespace stripping and case folding. The validators are pure functions over the loaded dataset, free of any test framework, so --check-datasets, the test suite and a future diagnostic export run the exact same code, and an unreadable dataset file is reported as a load failure instead of an exception.

identity_generator/history.py

    Reads and writes history.json. Every generated identity is appended to the list on disk (batches via append_many, one locked write). The get_all function accepts an optional limit to return only the most recent entries. get_by_uuid finds an identity by its ID (used by --check-inbox), find_usable_email returns the most recent inbox that can be reused (used by --reuse), and delete removes one entry by UUID under the same lock, leaving the file untouched when nothing matches (used by --delete). If the file is missing or cannot be parsed, all read operations return an empty list. A corrupted file is backed up to history.corrupt.<timestamp>.bak and announced on stderr instead of being silently destroyed.

identity_generator/exporter.py

    Provides the output functions. to_json_file writes the identity dict to a file named after the username. to_csv_file writes every identity as a row in identities.csv (overwritten each run) for database seeding, to_jsonl_file writes one compact JSON object per line to identities.jsonl so streaming consumers can read a batch incrementally, to_sqlite_file builds identities.db in a uniquely named temporary database, inserts the batch through one executemany inside a single transaction, and only then replaces the target file, so concurrent runs never share the staging file and a failed run never destroys a database that was still valid, and to_parquet_file writes identities.parquet with an explicit string schema through pyarrow, imported lazily so its absence is a controlled error naming the optional extra instead of a crash, staged the same way so a failing write cannot destroy the previous export. pyarrow_available lets the CLI refuse a --parquet run before generating anything, so a missing dependency can never leave a batch in the history without the requested file. The tabular formats share one ordered field list that leaves the inbox token out, because a token is a credential and those formats target pipelines and database seeds. to_clipboard formats the profile as a fixed-width plain-text block and copies it to the system clipboard using pyperclip. The plain-text format is intentionally simple so it can be pasted into any field without formatting artefacts.

identity_generator/schema.py

    JSON Schema (draft 2020-12) of the identity object, printed by --schema and written to identity.schema.json when combined with --json. It describes every field with its type, nullability and format, and encodes the password guarantees (four character classes, no ambiguous glyphs). email_token is the single optional field, which is what lets the JSON export and the JSONL records validate against this same schema. The test suite validates generated identities against it so the schema can never drift from the code.

identity_generator/source.py

    Reads external CSV and XLSX tables for --source mode. CSV uses only the standard library (utf-8-sig, delimiter auto-detected among comma, semicolon and tab, --delimiter to force one) while XLSX rides on the optional openpyxl extra through a lazy import with the exact install hint. read_source returns the stripped headers and fitted rows, inspect_source builds the ephemeral JSON report (format, sheets, per-column fill and type counts, issues and the resolved mapping, nothing written to disk), and profiles_from_table / profiles_from_source turn each mapped row into generator presets with a stable per-row seed, so the derived full name, age, username, nickname and email local part stay coherent with the sourced values while unmapped fields are generated as usual.

tools/build_datasets.py

    One-time offline script that builds the address datasets in identity_generator/data/addresses/ from GeoNames and OpenStreetMap data (see Data sources). Caches downloads in the system temp directory, retries across Overpass mirrors, and learns the zip-admin to cities-admin1 mapping so postal codes match the right region. Its parsing, matching and filtering helpers are exercised offline by tests/test_build_datasets.py against synthetic zip tables and Overpass-shaped payloads, so a regression in the builder is caught without touching the network. The datasets are committed to the repository, so the script only needs to run when a refresh is wanted.

identity_generator/data/addresses/

    One JSON file per dataset locale (es_ES, es_MX, es_AR, es_CL, es_CO, en_US, en_GB, fr_FR, de_DE, it_IT, pt_BR), each holding up to 300 cities sorted by population with their postal codes, up to 250 language-filtered street names, and source attribution. Together they weigh under 400 KB.

tests/

    The pytest suite described in Testing, one file per module under test. It exercises the real filesystem, the real Faker providers and the real datasets, and stubs only the temporary-email API so it runs offline. conftest.py points every state, secret and config file at a throwaway directory for each test, so the suite can never write into the real per-user data directory.

requirements.txt

    Runtime dependencies: faker, requests, pyperclip, colorama. requirements-dev.txt adds the test tooling (pytest, hypothesis, jsonschema, pyarrow for the parquet tests, openpyxl for the xlsx source tests, mcp and anyio for the in-memory MCP server tests) and is only needed when running the suite. Both are kept in sync with pyproject.toml by a test, so they can never drift from what the package actually declares.

pyproject.toml

    The package metadata: name, version, dependencies, the `identity-generator` console script and the hatchling build configuration. The version lives here and nowhere else, this project does not use git tags, and a test keeps it equal to __version__ inside the package.

CHANGELOG.md

    What changed in each version, following Keep a Changelog.

CONTRIBUTING.md

    How to set up a development environment, run the suite, work on a branch and open a pull request, plus the steps to add a new locale and the documentation conventions the guards enforce.

CODE_OF_CONDUCT.md

    The behaviour expected from anyone taking part, adapted from the Contributor Covenant v2.1.

## Data sources

The address datasets in identity_generator/data/addresses/ are generated by tools/build_datasets.py from two open data sources, used so that every generated address contains a real city, a real postal code and real street names:

- GeoNames (CC-BY 4.0, <https://www.geonames.org/export/>): the cities15000 dataset (city names, population, coordinates) and the per-country postal code datasets.
- OpenStreetMap (c) OpenStreetMap contributors (ODbL, <https://www.openstreetmap.org/copyright>), queried through the public Overpass API.

Each locale file contains up to 300 cities sorted by population, their postal codes (coverage is 70-98% depending on the country dataset) and up to 250 street names. To regenerate them:

    py -3.13 -X utf8 tools/build_datasets.py

Overpass is rate-limited and occasionally drops queries, so the script caches all downloads in the system temp directory and retries across several public mirrors. Use --skip-osm to refresh only the GeoNames part reusing the streets already on disk, and --sleep to tune the delay between queries.

Dataset gaps: the GeoNames Colombia postal file has no entry for Bogota, and the Mexico file has no standalone "Ciudad de Mexico" entry, so those cities keep a null postal code or a code from a matching region variant. Street names are filtered by language (non-Latin scripts and foreign first words are dropped), but the country grid cells overlap neighbouring countries, so a few cross-border names may remain in the France, Germany, Italy and Brazil datasets. The UK dataset may include some Irish names, since the two are not distinguishable by word lists. The datasets can be refreshed or replaced with a country-polygon (area) Overpass query by editing tools/build_datasets.py.

## Validating the address datasets

The datasets are checked with the same six validators the test suite runs, exposed as a command so they can be verified at any moment without running pytest:

    python -X utf8 main.py --check-datasets

The command prints one row per dataset with the result of each validator (structure and attribution, city volume and shape, population order, postcode coverage, postcode format, street volume and uniqueness), lists the locales that have no dataset and fall back to Faker, and exits with code 1 when any check fails, so it can run in CI or a maintenance script without parsing text. Locales without a dataset are informational, never a failure, and the command exits before any identity generation happens.

The documented minima are at least 100 cities and at least 100 streets per dataset, population strictly positive and sorted descending, postcode coverage of at least 50% of the cities, and every postcode matching the country's declared shape. Street uniqueness compares names after NFKC normalization, outer whitespace stripping and case folding, so two spellings differing only in those details count as one street, while accents, punctuation and abbreviations stay significant because they distinguish real streets. A postcode matching its country's shape is not guaranteed to exist or to belong to its city, which the check treats as format validity, never postal validity.

The validators live in identity_generator/dataset_check.py, free of any test framework, and tests/test_datasets.py calls the same code, so the command and pytest can never disagree about what a valid dataset is.

## Known limitations

The tool is intentionally simple, and two design trade-offs are worth being explicit about.

Synchronous I/O in the main thread. The email creation and inbox-read steps call the provider APIs synchronously, so the terminal blocks while the request is in flight. The impact is bounded: the provider chain falls back on failure, per-provider usage counters skip a provider before it rejects the request, --delay throttles script loops, and --email-offline skips the network entirely. An asynchronous redesign would let the CLI stay responsive, but it would complicate the codebase for little practical gain at this scale.

JSON-file persistence. History, usage data and API keys are stored as plain JSON files (history.json, email_usage.json, email_keys.json), and exports are written as JSON, CSV, JSONL, SQLite or Parquet. This is adequate for personal use and low-volume seeding. Projects that need to store or query tens of thousands of identities should read the exported identities.db or identities.parquet, or migrate the history file itself to SQLite, because history.json is still rewritten in full on every append.

## Possible extensions

The following ideas are starting points for anyone who wants to adapt the tool to their own needs.

Add a profile picture by calling a text-to-avatar or identicon service (DiceBear, UI Avatars) with the generated username as the seed, and save the image alongside the JSON export.

Add a web API mode using Flask or FastAPI so that identities can be requested over HTTP. This is useful when integrating the generator into automated testing pipelines or browser automation scripts.

Add a search command that filters history.json by country, date range, or name substring, which becomes useful once the history grows large.

Add support for custom locale weights so that, for example, Spanish locales are picked more often than others when no --locale flag is provided.

Replace the plain-text clipboard format with a structured template that the user can edit, allowing fields to be reordered or excluded to match a particular registration form layout.

Make email and inbox operations asynchronous so the CLI stays responsive while provider requests are in flight (see Known limitations).

Replace the JSON history file with a portable database such as SQLite for high-volume use (see Known limitations). The export already writes identities.db, but the history file itself is still plain JSON.

Refetch the street datasets with a country-polygon (area) Overpass query instead of grid cells, which would eliminate the residual cross-border street names documented in Data sources.

Generate passport numbers with the official per-country serial algorithms instead of the current plausible formats, once authoritative references for each country's check digits are available.

## Responsible use

This tool generates data that is completely fictional. It is intended for privacy protection during online registrations and for software testing purposes. Using it to impersonate real individuals, commit fraud, bypass legal identity requirements, or engage in any illegal activity is outside the intended scope and is the sole responsibility of the user. The authors provide no warranty and accept no liability for any use of this software.

## License

MIT. See LICENSE for the full text.
