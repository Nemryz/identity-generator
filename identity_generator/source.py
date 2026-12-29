# source.py I read external CSV and XLSX tables so the CLI can generate identities from real rows instead of inventing every field: I detect the format from the extension, read the header and rows into plain strings without normalizing accents or case (only outer whitespace is trimmed), and expose an ephemeral inspection report plus a preset-based profile builder that hands the mapped values to the generator so every derived field stays coherent with them. XLSX support rides on the optional openpyxl dependency, imported lazily and reported with the exact install hint, while CSV needs only the standard library. Nothing here writes to disk: the inspection index is a JSON-ready dict returned in memory, and the row selection keeps each row's absolute number so seeds and error messages refer to the file.

import csv
import hashlib
import importlib.util
import re
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

from identity_generator.generator import (
    PRESET_FIELDS,
    generate_identity,
    is_supported_locale,
    set_seed,
)

_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+$")


class SourceError(ValueError):
    # I flag a problem with the source file itself (missing path, bad format, invalid row value) so the CLI reports it and exits with code 1.
    pass


class MappingError(ValueError):
    # I flag a bad --map declaration (malformed entry, unknown field, missing or duplicated column) so the CLI reports it as a usage error and exits with code 2.
    pass


def xlsx_available() -> bool:
    # I probe for the optional xlsx engine without importing it, so the CLI can refuse an XLSX source before reading anything while the reader itself still loads the real module lazily.
    try:
        return importlib.util.find_spec("openpyxl") is not None
    except (ImportError, ValueError):
        return False


def _load_openpyxl() -> Any:
    # I import the optional xlsx engine lazily and turn its absence into a controlled error naming the exact extra to install instead of a traceback.
    try:
        import openpyxl
    except ImportError as exc:
        raise SystemExit(
            "Reading XLSX sources requires the optional dependency openpyxl. "
            "Install it with: pip install identity-generator[xlsx]"
        ) from exc
    return openpyxl


def _cell_to_text(value: Any) -> str:
    # I render one spreadsheet cell as text, keeping whole numbers without a trailing .0, dates as ISO days and booleans as TRUE/FALSE so a spreadsheet does not mangle identifiers.
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        if value.time() == time(0, 0):
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _fit_rows(rows: list[list[str]], width: int) -> list[list[str]]:
    # I trim outer whitespace from every cell, pad short rows with empty strings to the header width while keeping extra cells so the inspector can flag them, and drop trailing all-empty rows.
    fitted: list[list[str]] = []
    for row in rows:
        cells = [cell.strip() for cell in row]
        while len(cells) > width and cells[-1] == "":
            cells.pop()
        if len(cells) < width:
            cells.extend([""] * (width - len(cells)))
        fitted.append(cells)
    while fitted and all(cell == "" for cell in fitted[-1]):
        fitted.pop()
    return fitted


def _read_csv(
    path: Path, delimiter: str | None, default_tsv: bool = False
) -> dict[str, Any]:
    # I read a CSV or TSV file with utf-8-sig (so an Excel BOM disappears), auto-detecting the delimiter from the header line when none is forced, and return the stripped headers with rows fitted to their width.
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            first_line = handle.readline()
            if not first_line.strip():
                raise SourceError(f"Source file is empty: {path.name}")
            chosen = delimiter
            if chosen is None:
                if default_tsv or "\t" in first_line:
                    chosen = "\t"
                elif ";" in first_line and "," not in first_line:
                    chosen = ";"
                else:
                    chosen = ","
            handle.seek(0)
            raw_rows = list(csv.reader(handle, delimiter=chosen))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise SourceError(f"Could not read CSV source {path.name}: {exc}") from exc
    if not raw_rows:
        raise SourceError(f"Source file is empty: {path.name}")
    headers = [cell.strip() for cell in raw_rows[0]]
    rows = _fit_rows(raw_rows[1:], len(headers))
    return {
        "format": "csv",
        "sheet": None,
        "sheets": [],
        "delimiter": chosen,
        "headers": headers,
        "rows": rows,
    }


def _read_xlsx(path: Path, sheet: str | None) -> dict[str, Any]:
    # I read one worksheet of an XLSX workbook in read_only streaming mode, converting every cell to text and returning the headers, the fitted rows and the list of available sheet names.
    openpyxl = _load_openpyxl()
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise SourceError(f"Could not read XLSX source {path.name}: {exc}") from exc
    try:
        sheets = list(workbook.sheetnames)
        if not sheets:
            raise SourceError(f"Workbook has no sheets: {path.name}")
        if sheet is None:
            chosen = sheets[0]
        elif sheet in sheets:
            chosen = sheet
        else:
            raise SourceError(
                f"Sheet {sheet!r} not found in {path.name}. "
                f"Available sheets: {', '.join(sheets)}"
            )
        worksheet = workbook[chosen]
        raw_rows = [
            [_cell_to_text(value) for value in row]
            for row in worksheet.iter_rows(values_only=True)
        ]
    finally:
        workbook.close()
    if not raw_rows or not any(cell.strip() for cell in raw_rows[0]):
        raise SourceError(f"Header row is empty in sheet {chosen!r} of {path.name}")
    headers = [cell.strip() for cell in raw_rows[0]]
    rows = _fit_rows(raw_rows[1:], len(headers))
    return {
        "format": "xlsx",
        "sheet": chosen,
        "sheets": sheets,
        "delimiter": None,
        "headers": headers,
        "rows": rows,
    }


def read_source(
    source: Path | str,
    sheet: str | None = None,
    delimiter: str | None = None,
) -> dict[str, Any]:
    # I resolve the source path, choose the reader from the extension and return the format, sheet information, headers and fitted rows, refusing unsupported extensions and .xls with a clear message.
    path = Path(source)
    if not path.exists():
        raise SourceError(f"Source file not found: {path}")
    if not path.is_file():
        raise SourceError(f"Source path is not a file: {path}")
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise SourceError(
            f"Unsupported source format .xls: convert {path.name} to .xlsx or CSV."
        )
    if suffix in (".csv", ".tsv"):
        if sheet is not None:
            raise SourceError("--sheet only applies to XLSX sources.")
        if delimiter is not None and len(delimiter) != 1:
            raise SourceError("--delimiter must be a single character.")
        return _read_csv(path, delimiter, default_tsv=suffix == ".tsv")
    if suffix == ".xlsx":
        if delimiter is not None:
            raise SourceError("--delimiter only applies to CSV sources.")
        return _read_xlsx(path, sheet)
    raise SourceError(
        f"Unsupported source format {suffix or '(none)'}: "
        "use a .csv or .xlsx file."
    )


def parse_mapping(items: list[str] | None) -> dict[str, str]:
    # I turn the repeated --map FIELD=COLUMN options into a field-to-column dict, rejecting malformed entries, unknown identity fields and empty column names with a mapping error.
    mapping: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise MappingError(f"Invalid --map {item!r}: expected FIELD=COLUMN.")
        field, _, column = item.partition("=")
        field = field.strip()
        column = column.strip()
        if field not in PRESET_FIELDS:
            raise MappingError(
                f"Unknown field in --map: {field!r}. "
                f"Mappable fields: {', '.join(PRESET_FIELDS)}."
            )
        if not column:
            raise MappingError(
                f"Empty column name in --map for field {field!r}."
            )
        mapping[field] = column
    return mapping


def validate_mapping(headers: list[str], mapping: dict[str, str]) -> None:
    # I check every mapped column exists exactly once in the header, naming the column and the available headers when it does not.
    for field, column in mapping.items():
        count = headers.count(column)
        if count == 0:
            raise MappingError(
                f"Column {column!r} for field {field!r} is not in the header. "
                f"Available columns: {', '.join(headers)}."
            )
        if count > 1:
            raise MappingError(
                f"Column {column!r} for field {field!r} appears {count} times "
                "in the header; rename it or map a unique column."
            )


def clean_value(field: str, raw: str) -> str:
    # I validate and lightly normalize one source cell for a mapped field: outer whitespace is trimmed, gender and locale are checked, dates must be ISO YYYY-MM-DD and not in the future and emails must look like addresses, while every other value survives verbatim.
    value = raw.strip()
    if not value:
        raise ValueError("value is empty")
    if field == "gender":
        lowered = value.lower()
        if lowered not in ("male", "female"):
            raise ValueError(f"expected male or female, got {value!r}")
        return lowered
    if field == "date_of_birth":
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"expected YYYY-MM-DD, got {value!r}") from exc
        if parsed > datetime.now(timezone.utc).date():
            raise ValueError(f"cannot be in the future, got {value!r}")
        return parsed.isoformat()
    if field == "locale":
        if not is_supported_locale(value):
            raise ValueError(f"unknown locale {value!r}")
        return value
    if field == "email":
        if not _EMAIL_SHAPE.match(value):
            raise ValueError(f"invalid email {value!r}")
        return value
    return value


def _value_type(value: str) -> str:
    # I classify a non-empty cell as int, float, date or text for the inspection summary.
    if re.fullmatch(r"[+-]?\d+", value):
        return "int"
    try:
        float(value)
    except ValueError:
        pass
    else:
        return "float"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return "date"
    return "text"


def inspect_source(
    source: Path | str,
    sheet: str | None = None,
    delimiter: str | None = None,
    mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    # I read the source once and return the ephemeral inspection report: format, sheet information, per-column fill and type counts, the resolved mapping and every structural or mapped-value issue with its 1-based data row, never writing a file.
    table = read_source(source, sheet=sheet, delimiter=delimiter)
    headers: list[str] = table["headers"]
    rows: list[list[str]] = table["rows"]
    resolved = dict(mapping or {})
    if resolved:
        validate_mapping(headers, resolved)
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, header in enumerate(headers, 1):
        if not header:
            issues.append(
                {
                    "row": None,
                    "field": None,
                    "message": f"header column {index} is empty",
                }
            )
        elif header in seen:
            issues.append(
                {
                    "row": None,
                    "field": None,
                    "message": f"duplicate header {header!r}",
                }
            )
        seen.add(header)
    for row_number, row in enumerate(rows, 1):
        if len(row) != len(headers):
            issues.append(
                {
                    "row": row_number,
                    "field": None,
                    "message": (
                        f"row has {len(row)} cells, expected {len(headers)}"
                    ),
                }
            )
        for field, column in resolved.items():
            column_index = headers.index(column)
            raw = row[column_index] if column_index < len(row) else ""
            try:
                clean_value(field, raw)
            except ValueError as exc:
                issues.append(
                    {"row": row_number, "field": field, "message": str(exc)}
                )
    columns: list[dict[str, Any]] = []
    for index, header in enumerate(headers):
        values = [row[index] if index < len(row) else "" for row in rows]
        non_empty = [value for value in values if value]
        columns.append(
            {
                "name": header,
                "non_empty": len(non_empty),
                "empty": len(values) - len(non_empty),
                "types": sorted({_value_type(value) for value in non_empty}),
            }
        )
    return {
        "source": str(source),
        "format": table["format"],
        "sheet": table["sheet"],
        "sheets": table["sheets"],
        "delimiter": table["delimiter"],
        "columns": columns,
        "row_count": len(rows),
        "mapping": resolved,
        "issues": issues,
        "valid": not issues,
    }


def _select_rows(
    rows: list[list[str]],
    row: int | None,
    offset: int,
    count: int | None,
) -> list[tuple[int, list[str]]]:
    # I pick the requested 1-based data rows, either one exact row or the slice after offset limited by count, keeping each row's original number so seeds and error messages refer to the file.
    numbered = list(enumerate(rows, 1))
    if row is not None:
        if row < 1 or row > len(rows):
            raise SourceError(
                f"row {row} is out of range "
                f"(the source has {len(rows)} data rows)"
            )
        return [numbered[row - 1]]
    if offset < 0:
        raise SourceError("offset cannot be negative")
    if count is not None and count < 1:
        raise SourceError("count must be at least 1")
    selected = numbered[offset:]
    if count is not None:
        selected = selected[:count]
    return selected


def _row_seed(seed: int, row_number: int) -> int:
    # I derive a stable per-row seed from the base seed and the absolute data row number, so any row produces the same profile whether it is requested alone or inside a batch slice.
    digest = hashlib.sha256(f"{seed}:{row_number}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def profiles_from_table(
    table: dict[str, Any],
    mapping: dict[str, str],
    *,
    locale: str | None = None,
    email_usable: bool = True,
    reuse: bool = False,
    email_provider: str = "auto",
    email_domain: str | None = None,
    gender: str | None = None,
    min_age: int = 18,
    max_age: int = 60,
    seed: int | None = None,
    row: int | None = None,
    offset: int = 0,
    count: int | None = None,
) -> list[dict]:
    # I build one identity per selected row with the mapped cells pinned as generator presets, so names, document, date of birth and the derived username, nickname and email all stay coherent with the source, and a base seed is mixed with each row's absolute number for reproducibility.
    headers: list[str] = table["headers"]
    rows: list[list[str]] = table["rows"]
    validate_mapping(headers, mapping)
    selected = _select_rows(rows, row=row, offset=offset, count=count)
    if seed is None:
        set_seed(None)
    identities: list[dict] = []
    for row_number, row_values in selected:
        preset: dict[str, str] = {}
        for field, column in mapping.items():
            index = headers.index(column)
            raw = row_values[index] if index < len(row_values) else ""
            try:
                preset[field] = clean_value(field, raw)
            except ValueError as exc:
                raise SourceError(
                    f"row {row_number}: {field} (column {column!r}): {exc}"
                ) from exc
        if seed is not None:
            set_seed(_row_seed(seed, row_number))
        try:
            identity = generate_identity(
                locale=locale,
                email_usable=email_usable,
                reuse=reuse,
                email_provider=email_provider,
                gender=gender,
                min_age=min_age,
                max_age=max_age,
                email_domain=email_domain,
                overrides=preset,
            )
        except ValueError as exc:
            raise SourceError(f"row {row_number}: {exc}") from exc
        identities.append(identity)
    return identities


def profiles_from_source(
    source: Path | str,
    mapping: dict[str, str],
    *,
    sheet: str | None = None,
    delimiter: str | None = None,
    locale: str | None = None,
    email_usable: bool = True,
    reuse: bool = False,
    email_provider: str = "auto",
    email_domain: str | None = None,
    gender: str | None = None,
    min_age: int = 18,
    max_age: int = 60,
    seed: int | None = None,
    row: int | None = None,
    offset: int = 0,
    count: int | None = None,
) -> list[dict]:
    # I read the source file and build one profile per selected row in a single call for library consumers and the CLI.
    table = read_source(source, sheet=sheet, delimiter=delimiter)
    return profiles_from_table(
        table,
        mapping,
        locale=locale,
        email_usable=email_usable,
        reuse=reuse,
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
