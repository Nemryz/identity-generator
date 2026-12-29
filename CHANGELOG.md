# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to semantic versioning.

The version lives in `pyproject.toml`. This project does not use git tags, so a release is the state of `main` at the moment of publication plus the version number declared there.

## [Unreleased]

### Added

- The address datasets are validated by identity_generator/dataset_check.py, whose six validators (structure and attribution, city and street volumes, population order, postcode coverage and format, street uniqueness after NFKC plus case-folding normalization) are shared by the test suite and the new `--check-datasets` command, which prints one table row per dataset, lists the locales that fall back to Faker, and exits 1 on any failure.
- A street-uniqueness audit over the eleven packaged datasets found one case-variant duplicate (san luis and San Luis in es_CO), and the lowercase entry was removed so every dataset passes the stricter rule.
- SQLite export through `--sqlite`: identities.db is built in a temporary database with a unique name per run first, inserted through one executemany inside a single transaction, and only replaces the previous file after a clean commit, with one identities table whose columns are all text and whose primary key is the identity id, so concurrent runs never share the staging file. The tabular formats now share one field-list definition that excludes the inbox token.
- Parquet export through `--parquet`: identities.parquet declares one explicit string column per exportable field through pyarrow, imported lazily so the package works without it. The CLI probes the engine before generating the first identity, so a base install exits with code 1 and never leaves the batch in the history without the requested file, and the file is written through a uniquely named temporary sibling so a failing write cannot destroy the previous export. The dev environment installs pyarrow so CI runs the real export tests.
- Guerrillamail as the third real-inbox provider: one request pins the identity's local part onto a fresh session (set_email_user starts the session for that user) and the sid_token it returns reads the mailbox later, with no key and no published per-IP limit.
- The `--email-provider` flag (auto, custom, tempmail, mailtm, guerrilla, offline), which pins one provider for a run instead of walking the chain, falls back to an offline address with a warning when the chosen provider fails, wins over `--email-offline` as the more specific instruction, and reports a friendly error when `custom` has no catch-all domain configured.
- The `--no-history` flag, which skips appending the generated identities to history.json so seeding batches and throwaway runs never grow the history file.
- Generation constraints through `--gender male|female`, `--min-age N` and `--max-age N`, which pin the gendered first name and the inclusive age window of the birth date (defaults remain a random gender and ages 18 to 60). The same options are keyword arguments of generate_identity().
- The `--describe` flag, which prints one JSON document with every option (choices and defaults included), the supported locales with their capabilities, the identity and export field lists and the JSON Schema, so agents and scripts can discover the CLI without parsing --help.
- The `--history --json` combination, which prints the history as a JSON array projected onto the 22 export fields (no email_token) while respecting --limit, for scripts and pipelines.
- The `--delete <uuid>` flag, which removes one identity from history.json under the history lock with the same atomic save, leaving the file untouched and exiting with code 1 when no entry matches. --history and --delete are mutually exclusive.
- Source mode through `--source PATH` (CSV with the standard library, XLSX through the optional `[xlsx]` openpyxl extra), mapping source columns to identity fields with repeatable `--map FIELD=COLUMN`, selecting rows with `--row N` or `--offset N --count N`, seeding each row deterministically from the base seed and its absolute row number, and never writing history.json in source mode. Mapped values are preserved verbatim (outer whitespace only) while full name, age, username, nickname and email local part are derived from them.
- The `--inspect-source` command, which prints an ephemeral JSON report of the source columns, fill counts and inferred types plus every structural or mapped-value issue with its data row (nothing written to disk, with --map validating the mapped rows too and exiting 1 when anything is wrong).
- The `--email-domain DOMAIN` flag, which builds every generated email as `<name><suffix>@DOMAIN` with provider custom and no network call, and yields to a sourced email column when both are present.
- An optional MCP server over stdio (`identity-generator-mcp` console script, installable with the `mcp` extra), exposing describe, list_locales, generate_identity, generate_batch, inspect_source, list_source_rows, generate_from_source, list_history and delete_history as typed tools with schemas derived from their signatures. Tools default to offline email generation and leave history.json untouched unless record_history is true, and the MCP SDK is imported lazily with an exact install hint when missing.
- Gradual mypy strictness (`disallow_untyped_defs`, `warn_return_any`, `strict_equality` and friends) configured in pyproject.toml, with the whole package now annotated.
- Pre-commit hooks that mirror the CI lint exactly (file hygiene, ruff-check, flake8 with the same arguments, mypy through a local hook).
- Gitleaks secret scanning over the full git history on every push and pull request.
- Coverage reporting in CI with an 85% floor on a matrix that now also exercises Python 3.13, and property-based tests for the password, ASCII-transliteration, email local-part and age invariants.

### Changed

- The `email_provider` schema enum now lists every provider the chain can store (custom, tempmail, mailtm, guerrilla, offline); custom was previously storable but missing from the enum.
- The mail.tm token path validates the token shape before returning it instead of handing back whatever the endpoint sent.
- The mypy lint step reads its settings from pyproject.toml, so plain `mypy identity_generator` is enough everywhere.
- Every user-facing message, error and log line is in English: the `--set-key`, `--clear-key` and `--email-keys` output, the email API errors and log lines, the usage counters, the reuse fallback log and the dataset builder progress lines used to be Spanish in an otherwise English CLI.
- `--count 0` is now rejected with a parser error instead of being silently clamped to one identity, and `--min-age` larger than `--max-age` fails before anything is generated.

### Fixed

- The history file, the API key store and the usage counters now stage every save through a uniquely named temporary file in the same directory before the atomic replacement, so two concurrent runs can never share one fixed temporary name and a failed save removes its staging file instead of leaving it behind.

## [1.0.0] - 2026-10-10

The first versioned release. Everything below landed on `main` between the initial commit and this one.

### Added

- Coherent synthetic identities where the locale drives every field at once, across 29 locales.
- Official national documents for ten locales (NIF/DNI, CURP, RUT, NUIP, SSN, NIN, NIR, RVNR, codice fiscale, CPF), each passing the country's own check digit, and null where no provider exists.
- Plausible passport serials per locale, following each country's official letter and digit shape.
- Real address datasets for eleven locales, built from GeoNames and OpenStreetMap, with real cities, real postcodes and real streets.
- Temporary inboxes from tempmail.lol and mail.tm, with a custom catch-all domain taking priority, and an offline mode that touches no network.
- A catch-all domain setup through `domains.json`, so addresses are deliverable to the user's real inbox.
- Provider API keys through `--set-key`, `--email-keys` and `--clear-key`, stored with restricted permissions and never printed in full.
- `--seed` for reproducible runs: the same seed repeats the whole profile, including the password and a whole batch, while ids stay unique.
- `--schema` publishing a JSON Schema 2020-12 of the identity object, which JSON, JSONL and CSV all validate against.
- `--jsonl` for newline-delimited JSON that a pipeline can read while the batch is still running.
- `--list-locales` showing a capability table per locale, including its document, passport shape, address convention and dataset sizes.
- `--verbose` writing structured detail to a log file and stderr.
- A network-marked suite of two tests that exercises the real tempmail.lol and mail.tm contracts, excluded from the default pytest run because it consumes rate limited quota, with every number in the README testing section pinned to the actual pytest collection by a guard.
- An `ATTRIBUTION.md` next to the address datasets, crediting GeoNames and OpenStreetMap inside the wheel itself.

### Changed

- The code moved into the `identity_generator` package, with `main.py` kept at the root as a thin launcher so `python -X utf8 main.py` is unchanged, and an `identity-generator` command once installed.
- The project packages itself through `pyproject.toml` built by hatchling, with the `identity-generator` console script as an entry point and the address datasets travelling inside the wheel.
- Every pull request builds the sdist and the wheel, runs `twine check`, and installs the wheel into a clean venv, where it must generate a real address from the packaged dataset before the change is accepted.
- Publication to PyPI is manual through a `workflow_dispatch` workflow on the `pypi` environment, which builds the package, refuses to republish an existing version, and ships with trusted publishing OIDC instead of a stored token.
- State, secrets and the log moved to a per-user data directory, overridable with `IDENTITY_HOME`, with a one-time migration from the old location.
- Exports now land in the current working directory instead of next to the code.
- The tempmail.lol free-tier rate limit moved from 25 per 5 minutes to 15 per 30 minutes, matching the change the provider made on 7 September 2026.

### Fixed

- Concurrent runs can no longer lose history entries, because the lock is exclusive at the filesystem level rather than in-process.
- A corrupted history or usage file is now backed up and reported instead of being silently reset.
- An interrupted write can no longer leave truncated JSON, since saves are atomic.
- The RUT validation now accepts every serial shape the provider can emit, including the short ones, which the previous regex rejected.
- Reading `pyproject.toml` in the test suite falls back to `tomli` on Python 3.10, where the standard library `tomllib` does not exist yet.

### Security

- Passwords carry roughly 90 bits of entropy worst case, above the NIST 800-63B recommendation, with no ambiguous glyphs.
- API keys are written atomically with owner-only permissions where the platform allows it, and are only ever displayed masked.