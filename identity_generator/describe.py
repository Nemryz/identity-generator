# describe.py I assemble the machine-readable contract of the CLI for agents and scripts, so a caller can discover every flag with its choices and defaults, the supported locales with their capabilities, the identity and export field lists and the JSON Schema from one JSON document instead of parsing --help or reading this source. The document is built from the same parser, generator, exporter and schema objects the tool already uses, so it cannot drift from what the CLI actually accepts.

import argparse

from identity_generator import __version__
from identity_generator.exporter import EXPORT_FIELDS
from identity_generator.generator import (
    DEFAULT_LOCALES,
    get_supported_locales,
    locale_capabilities,
)
from identity_generator.schema import IDENTITY_SCHEMA

_EXPORT_TARGETS = {
    "--json": "<username>_identity.json, one full profile per identity",
    "--csv": "identities.csv, one row per identity without email_token",
    "--jsonl": "identities.jsonl, one compact object per line without email_token",
    "--sqlite": "identities.db, one identities table without email_token",
    "--parquet": "identities.parquet, explicit string schema, needs pyarrow",
    "--clipboard": "plain-text profile on the system clipboard (best effort)",
}


def _option_entry(action: argparse.Action) -> dict:
    # I turn one argparse action into a plain JSON object, keeping the flag strings, the help text, whether a value is required and the choices and default when the parser declares them.
    entry: dict = {
        "flags": list(action.option_strings),
        "dest": action.dest,
        "help": action.help,
        "takes_value": action.nargs != 0,
    }
    if action.choices is not None:
        entry["choices"] = list(action.choices)
    if action.default is not None and action.default != argparse.SUPPRESS:
        entry["default"] = action.default
    if action.metavar:
        entry["metavar"] = (
            list(action.metavar)
            if isinstance(action.metavar, tuple)
            else action.metavar
        )
    return entry


def build_description(parser: argparse.ArgumentParser) -> dict:
    # I build the full discovery document from the live parser and the package metadata, so an agent receives every option, the locale table, the field lists and the schema in one payload.
    options = [
        _option_entry(action)
        for action in parser._actions
        if action.option_strings
    ]
    return {
        "name": parser.prog,
        "version": __version__,
        "description": parser.description,
        "usage": parser.format_usage().strip(),
        "options": options,
        "default_locales": list(DEFAULT_LOCALES),
        "locales": [
            locale_capabilities(locale) for locale in get_supported_locales()
        ],
        "fields": list(IDENTITY_SCHEMA["properties"]),
        "export_fields": list(EXPORT_FIELDS),
        "exports": dict(_EXPORT_TARGETS),
        "schema": IDENTITY_SCHEMA,
    }
