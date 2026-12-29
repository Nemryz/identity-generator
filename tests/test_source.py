# Tests for source.py and the generator overrides it feeds: synthetic CSV and XLSX tables exercise format detection, the ephemeral inspection report, column mapping validation and the preset-based profile builder, with openpyxl writing real workbooks in a temporary directory and never touching the network.

import json
import sys
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from identity_generator import generator, source
from identity_generator.generator import _calculate_age, generate_identity


def _write_csv(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding)
    return path


def _write_xlsx(path: Path, sheets: dict[str, list[list[object]]]) -> Path:
    workbook = openpyxl.Workbook()
    first = True
    for name, rows in sheets.items():
        if first:
            worksheet = workbook.active
            worksheet.title = name
            first = False
        else:
            worksheet = workbook.create_sheet(title=name)
        for row in rows:
            worksheet.append(row)
    workbook.save(path)
    workbook.close()
    return path


def _comparable(identity: dict) -> dict:
    return {
        key: value
        for key, value in identity.items()
        if key not in ("id", "created_at")
    }


def _two_row_csv(tmp_path: Path) -> Path:
    return _write_csv(
        tmp_path / "personas.csv",
        "Nombre,Apellido,Sexo,Nacimiento,DNI\n"
        "Ana María,López,female,1994-03-17,00123456Z\n"
        "Bruno,Gómez,male,1985-11-02,99887766X\n",
    )


# --- mapping parsing and cell cleaning ----------------------------------------------


def test_parse_mapping_accepts_repeated_pairs():
    mapping = source.parse_mapping(
        ["first_name=Nombre", "national_id=DNI", "email=Correo"]
    )
    assert mapping == {
        "first_name": "Nombre",
        "national_id": "DNI",
        "email": "Correo",
    }
    assert source.parse_mapping(None) == {}


def test_parse_mapping_rejects_malformed_entry():
    with pytest.raises(source.MappingError, match="FIELD=COLUMN"):
        source.parse_mapping(["first_name"])


def test_parse_mapping_rejects_unknown_field():
    with pytest.raises(source.MappingError, match="Mappable fields"):
        source.parse_mapping(["nickname_does_not_exist=Nombre"])


def test_parse_mapping_rejects_empty_column():
    with pytest.raises(source.MappingError, match="Empty column name"):
        source.parse_mapping(["first_name=  "])


@pytest.mark.parametrize(
    ("field", "raw", "expected"),
    [
        ("first_name", "  Ana María  ", "Ana María"),
        ("national_id", "00123456Z", "00123456Z"),
        ("address", "Calle  Mayor   14", "Calle  Mayor   14"),
        ("gender", " Female ", "female"),
        ("gender", "MALE", "male"),
        ("date_of_birth", "1994-03-17", "1994-03-17"),
        ("locale", "es_ES", "es_ES"),
        ("email", "ana.lopez@example.com", "ana.lopez@example.com"),
    ],
)
def test_clean_value_preserves_values_and_normalizes_validated_fields(
    field, raw, expected
):
    assert source.clean_value(field, raw) == expected


@pytest.mark.parametrize(
    ("field", "raw", "message"),
    [
        ("first_name", "   ", "value is empty"),
        ("gender", "other", "expected male or female"),
        ("date_of_birth", "17/03/1994", "expected YYYY-MM-DD"),
        ("date_of_birth", "2999-01-01", "cannot be in the future"),
        ("locale", "xx_XX", "unknown locale"),
        ("email", "not-an-email", "invalid email"),
    ],
)
def test_clean_value_rejects_invalid_mapped_values(field, raw, message):
    with pytest.raises(ValueError, match=message):
        source.clean_value(field, raw)


def test_validate_mapping_reports_unknown_and_duplicated_columns():
    with pytest.raises(source.MappingError, match="Available columns: Nombre, DNI"):
        source.validate_mapping(
            ["Nombre", "DNI"], {"first_name": "Nombre2"}
        )
    with pytest.raises(source.MappingError, match="appears 2 times"):
        source.validate_mapping(
            ["DNI", "DNI", "Nombre"], {"national_id": "DNI"}
        )


# --- reading CSV and XLSX sources ---------------------------------------------------


def test_read_source_csv_autodetects_semicolon_and_bom(tmp_path):
    path = _write_csv(
        tmp_path / "clientes.csv",
        "Nombre;Apellido;DNI\n"
        " Ana López ;Pérez;00123456Z\n"
        "Bruno;Gómez;99887766X\n",
        encoding="utf-8-sig",
    )
    table = source.read_source(path)
    assert table["format"] == "csv"
    assert table["sheet"] is None
    assert table["sheets"] == []
    assert table["delimiter"] == ";"
    assert table["headers"] == ["Nombre", "Apellido", "DNI"]
    assert table["rows"] == [
        ["Ana López", "Pérez", "00123456Z"],
        ["Bruno", "Gómez", "99887766X"],
    ]


def test_read_source_csv_detects_tsv_and_explicit_delimiter(tmp_path):
    tsv = _write_csv(tmp_path / "datos.tsv", "Nombre\tApellido\nAna\tLópez\n")
    table = source.read_source(tsv)
    assert table["delimiter"] == "\t"
    assert table["headers"] == ["Nombre", "Apellido"]

    piped = _write_csv(tmp_path / "piped.csv", "Nombre|DNI\nAna|123\n")
    table = source.read_source(piped, delimiter="|")
    assert table["delimiter"] == "|"
    assert table["rows"] == [["Ana", "123"]]


def test_read_source_csv_pads_short_rows_and_keeps_extra_cells(tmp_path):
    path = _write_csv(
        tmp_path / "rows.csv", "a,b,c\n1,2\n1,2,3,4\n"
    )
    table = source.read_source(path)
    assert table["rows"][0] == ["1", "2", ""]
    assert table["rows"][1] == ["1", "2", "3", "4"]


def test_read_source_rejects_missing_empty_and_unknown_formats(tmp_path):
    with pytest.raises(source.SourceError, match="not found"):
        source.read_source(tmp_path / "missing.csv")
    empty = _write_csv(tmp_path / "empty.csv", "")
    with pytest.raises(source.SourceError, match="empty"):
        source.read_source(empty)
    legacy = _write_csv(tmp_path / "legacy.xls", "Nombre\nAna\n")
    with pytest.raises(source.SourceError, match="convert legacy.xls to .xlsx or CSV"):
        source.read_source(legacy)
    unknown = _write_csv(tmp_path / "data.json", "{}")
    with pytest.raises(source.SourceError, match="Unsupported source format"):
        source.read_source(unknown)


def test_read_source_csv_rejects_sheet_and_multi_character_delimiter(tmp_path):
    path = _write_csv(tmp_path / "data.csv", "a,b\n1,2\n")
    with pytest.raises(source.SourceError, match="only applies to XLSX"):
        source.read_source(path, sheet="Sheet1")
    with pytest.raises(source.SourceError, match="single character"):
        source.read_source(path, delimiter=";;")


def test_read_source_xlsx_reads_sheets_and_cell_types(tmp_path):
    path = _write_xlsx(
        tmp_path / "clientes.xlsx",
        {
            "Clientes": [
                ["Nombre", "Edad", "Nacimiento", "DNI", "Codigo", "Activo"],
                [
                    "Ana López",
                    32,
                    date(1994, 3, 17),
                    12345678,
                    12345.0,
                    True,
                ],
            ],
            "Otra": [["Solo"]],
        },
    )
    table = source.read_source(path, sheet="Clientes")
    assert table["format"] == "xlsx"
    assert table["sheet"] == "Clientes"
    assert table["sheets"] == ["Clientes", "Otra"]
    assert table["delimiter"] is None
    assert table["headers"] == [
        "Nombre",
        "Edad",
        "Nacimiento",
        "DNI",
        "Codigo",
        "Activo",
    ]
    assert table["rows"] == [
        [
            "Ana López",
            "32",
            "1994-03-17",
            "12345678",
            "12345",
            "TRUE",
        ]
    ]

    default_sheet = source.read_source(path)
    assert default_sheet["sheet"] == "Clientes"
    other = source.read_source(path, sheet="Otra")
    assert other["headers"] == ["Solo"]
    assert other["rows"] == []


def test_read_source_xlsx_rejects_missing_sheet_and_bad_files(tmp_path):
    path = _write_xlsx(
        tmp_path / "book.xlsx", {"Clientes": [["Nombre"], ["Ana"]]}
    )
    with pytest.raises(source.SourceError, match="Available sheets: Clientes"):
        source.read_source(path, sheet="NoExiste")
    with pytest.raises(source.SourceError, match="only applies to CSV"):
        source.read_source(path, delimiter=",")

    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a zip file")
    with pytest.raises(source.SourceError, match="Could not read XLSX"):
        source.read_source(broken)

    empty = _write_xlsx(tmp_path / "empty.xlsx", {"Hoja": []})
    with pytest.raises(source.SourceError, match="Header row is empty"):
        source.read_source(empty)


def test_xlsx_available_probe_and_missing_engine_hint(monkeypatch):
    assert source.xlsx_available() is True
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    assert source.xlsx_available() is False
    with pytest.raises(SystemExit) as excinfo:
        source._load_openpyxl()
    assert "identity-generator[xlsx]" in str(excinfo.value)


def test_cell_to_text_and_row_fitting_helpers():
    from datetime import datetime

    assert source._cell_to_text(None) == ""
    assert (
        source._cell_to_text(datetime.fromisoformat("2020-01-02T00:00:00"))
        == "2020-01-02"
    )
    assert (
        source._cell_to_text(datetime.fromisoformat("2020-01-02T03:04:05"))
        == "2020-01-02T03:04:05"
    )
    assert source._cell_to_text(date(2020, 1, 2)) == "2020-01-02"
    assert source._cell_to_text(12345.0) == "12345"
    assert source._fit_rows([[" a ", "b", "", ""]], 2) == [["a", "b"]]
    assert source._fit_rows([["a"], [""], [" "]], 1) == [["a"]]


def test_read_source_skips_trailing_blank_lines_and_rejects_bad_csv(tmp_path):
    path = _write_csv(tmp_path / "rows.csv", "a,b\n1,2\n\n")
    table = source.read_source(path)
    assert table["rows"] == [["1", "2"]]

    with pytest.raises(source.SourceError, match="not a file"):
        source.read_source(tmp_path)

    invalid = tmp_path / "invalid.csv"
    invalid.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(source.SourceError, match="Could not read CSV source"):
        source.read_source(invalid)


def test_profiles_from_source_rejects_bad_count_and_wraps_generator_errors(
    tmp_path,
):
    path = _write_csv(tmp_path / "rows.csv", "Nombre\nAna\n")
    with pytest.raises(source.SourceError, match="count must be at least 1"):
        source.profiles_from_source(path, {}, count=0)
    with pytest.raises(source.SourceError, match="row 1: Invalid age range"):
        source.profiles_from_source(
            path, {}, email_usable=False, min_age=40, max_age=30
        )


def test_xlsx_available_is_false_when_the_probe_fails(monkeypatch):
    def _boom(_name):
        raise ImportError("broken finder")

    monkeypatch.setattr(source.importlib.util, "find_spec", _boom)
    assert source.xlsx_available() is False


# --- ephemeral inspection report ----------------------------------------------------


def test_inspect_source_reports_columns_stats_and_valid_true(tmp_path):
    path = _write_csv(
        tmp_path / "personas.csv",
        "Nombre,Edad,DNI,Nota\nAna,32,12345678,1.5\nLuis,28,87654321,2.5\n",
    )
    report = source.inspect_source(path)
    assert report["format"] == "csv"
    assert report["source"] == str(path)
    assert report["row_count"] == 2
    assert report["mapping"] == {}
    assert report["issues"] == []
    assert report["valid"] is True
    by_name = {column["name"]: column for column in report["columns"]}
    assert by_name["Nombre"]["non_empty"] == 2
    assert by_name["Nombre"]["types"] == ["text"]
    assert by_name["Edad"]["types"] == ["int"]
    assert by_name["Edad"]["empty"] == 0
    assert by_name["Nota"]["types"] == ["float"]
    assert "Ana" not in json.dumps(report)
    assert sorted(item.name for item in tmp_path.iterdir()) == ["personas.csv"]


def test_inspect_source_reports_structural_issues(tmp_path):
    path = _write_csv(
        tmp_path / "broken.csv",
        "Nombre,,Nombre\nAna,1,2,extra\n",
    )
    report = source.inspect_source(path)
    assert report["valid"] is False
    messages = [issue["message"] for issue in report["issues"]]
    assert "header column 2 is empty" in messages
    assert "duplicate header 'Nombre'" in messages
    assert "row has 4 cells, expected 3" in messages
    assert report["row_count"] == 1


def test_inspect_source_validates_mapped_rows_without_generating(tmp_path):
    path = _write_csv(
        tmp_path / "personas.csv",
        "Nombre,Sexo,Fecha,Email\n"
        "Ana,X,17/03/1994,bad\n"
        "Luis,male,1990-05-05,luis@example.com\n",
    )
    mapping = {
        "first_name": "Nombre",
        "gender": "Sexo",
        "date_of_birth": "Fecha",
        "email": "Email",
    }
    report = source.inspect_source(path, mapping=mapping)
    assert report["valid"] is False
    assert report["mapping"] == mapping
    offending = [issue for issue in report["issues"] if issue["row"] == 1]
    assert {issue["field"] for issue in offending} == {
        "gender",
        "date_of_birth",
        "email",
    }
    assert all(issue["row"] is not None for issue in report["issues"])
    assert sorted(item.name for item in tmp_path.iterdir()) == ["personas.csv"]


# --- profiles from a source ---------------------------------------------------------


def test_profiles_from_source_keeps_exact_values_and_derives_dependents(tmp_path):
    path = _write_csv(
        tmp_path / "personas.csv",
        "Nombre,Apellido,Nacimiento,DNI,Direccion,Ciudad,CP,Pais,Email,Usuario,Sexo,Locale\n"
        "Ana María,López,1994-03-17,X00123456Z,Calle Mayor 14,"
        "Valladolid,47001,Espana,ana.lopez@example.com,analopez,female,es_ES\n",
    )
    mapping = {
        "first_name": "Nombre",
        "last_name": "Apellido",
        "date_of_birth": "Nacimiento",
        "national_id": "DNI",
        "address": "Direccion",
        "city": "Ciudad",
        "postcode": "CP",
        "country": "Pais",
        "email": "Email",
        "username": "Usuario",
        "gender": "Sexo",
        "locale": "Locale",
    }
    [identity] = source.profiles_from_source(path, mapping)
    assert identity["first_name"] == "Ana María"
    assert identity["last_name"] == "López"
    assert identity["full_name"] == "Ana María López"
    assert identity["date_of_birth"] == "1994-03-17"
    assert identity["age"] == _calculate_age(date(1994, 3, 17))
    assert identity["national_id"] == "X00123456Z"
    assert identity["address"] == "Calle Mayor 14"
    assert identity["city"] == "Valladolid"
    assert identity["postcode"] == "47001"
    assert identity["country"] == "Espana"
    assert identity["email"] == "ana.lopez@example.com"
    assert identity["email_token"] is None
    assert identity["email_provider"] is None
    assert identity["username"] == "analopez"
    assert identity["gender"] == "female"
    assert identity["locale"] == "es_ES"
    assert identity["password"]


def test_profiles_from_source_derives_username_and_domain_email_from_names(
    tmp_path,
):
    path = _two_row_csv(tmp_path)
    mapping = {
        "first_name": "Nombre",
        "last_name": "Apellido",
        "date_of_birth": "Nacimiento",
        "gender": "Sexo",
        "national_id": "DNI",
    }
    identities = source.profiles_from_source(
        path, mapping, email_domain="mail.example.com"
    )
    first, second = identities
    assert first["full_name"] == "Ana María López"
    assert first["username"].startswith("anamaria94")
    assert first["nickname"].startswith("ana")
    assert first["email"].endswith("@mail.example.com")
    assert first["email_provider"] == "custom"
    assert first["email_token"] is None
    assert "ana" in first["email"].split("@")[0]
    assert second["gender"] == "male"
    assert second["full_name"] == "Bruno Gómez"
    assert second["username"].startswith("bruno85")


def test_profiles_from_source_offline_email_when_not_mapped(tmp_path):
    path = _two_row_csv(tmp_path)
    identity = source.profiles_from_source(
        path,
        {"first_name": "Nombre"},
        email_usable=False,
        row=1,
    )[0]
    assert identity["email_provider"] == "offline"
    assert identity["email_token"] is None


def test_profiles_from_source_seed_is_stable_per_absolute_row(tmp_path):
    path = _two_row_csv(tmp_path)
    mapping = {"first_name": "Nombre", "last_name": "Apellido"}
    batch = source.profiles_from_source(
        path, mapping, email_usable=False, seed=7
    )
    assert len(batch) == 2
    alone = source.profiles_from_source(
        path, mapping, email_usable=False, seed=7, row=2
    )[0]
    sliced = source.profiles_from_source(
        path, mapping, email_usable=False, seed=7, offset=1, count=1
    )[0]
    assert _comparable(alone) == _comparable(batch[1])
    assert _comparable(sliced) == _comparable(batch[1])
    assert _comparable(batch[0]) != _comparable(batch[1])


def test_profiles_from_source_selects_rows_and_slices(tmp_path):
    path = _write_csv(
        tmp_path / "rows.csv",
        "Nombre\nUno\nDos\nTres\nCuatro\n",
    )
    mapping = {"first_name": "Nombre"}
    assert [
        identity["first_name"]
        for identity in source.profiles_from_source(
            path, mapping, email_usable=False, row=3
        )
    ] == ["Tres"]
    assert [
        identity["first_name"]
        for identity in source.profiles_from_source(
            path, mapping, email_usable=False, offset=1, count=2
        )
    ] == ["Dos", "Tres"]
    assert (
        source.profiles_from_source(
            path, mapping, email_usable=False, offset=10
        )
        == []
    )
    with pytest.raises(source.SourceError, match="out of range"):
        source.profiles_from_source(path, mapping, row=10)
    with pytest.raises(source.SourceError, match="out of range"):
        source.profiles_from_source(path, mapping, row=0)
    with pytest.raises(source.SourceError, match="offset cannot be negative"):
        source.profiles_from_source(path, mapping, offset=-1)


def test_profiles_from_source_invalid_row_value_names_row_and_field(tmp_path):
    path = _write_csv(
        tmp_path / "rows.csv",
        "Nombre,Sexo\nAna,female\nLuis,X\n",
    )
    with pytest.raises(source.SourceError, match=r"row 2: gender .*expected male or female"):
        source.profiles_from_source(
            path, {"first_name": "Nombre", "gender": "Sexo"}
        )


def test_profiles_from_source_maps_locale_column_per_row(tmp_path):
    path = _write_csv(
        tmp_path / "rows.csv",
        "Nombre,Idioma\nAna,es_ES\nJohn,en_US\n",
    )
    identities = source.profiles_from_source(
        path,
        {"first_name": "Nombre", "locale": "Idioma"},
        email_usable=False,
    )
    assert [identity["locale"] for identity in identities] == ["es_ES", "en_US"]
    assert [identity["country"] for identity in identities] == [
        "Espana",
        "United States",
    ]


# --- generator overrides and email domain -------------------------------------------


def test_generate_identity_overrides_reject_unknown_keys_and_bad_values():
    with pytest.raises(ValueError, match="Unknown override field"):
        generate_identity(locale="en_US", overrides={"not_a_field": "x"})
    with pytest.raises(ValueError, match="Invalid date_of_birth"):
        generate_identity(
            locale="en_US", overrides={"date_of_birth": "17/03/1994"}
        )
    with pytest.raises(ValueError, match="is in the future"):
        generate_identity(
            locale="en_US", overrides={"date_of_birth": "2999-01-01"}
        )
    with pytest.raises(ValueError, match="Unknown locale"):
        generate_identity(locale="en_US", overrides={"locale": "xx_XX"})
    with pytest.raises(ValueError, match="Unknown gender"):
        generate_identity(locale="en_US", overrides={"gender": "other"})


def test_generate_identity_email_domain_builds_custom_address(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise AssertionError("provider chain must not run with email_domain")

    monkeypatch.setattr(generator, "get_temp_email", _boom)
    identity = generate_identity(
        locale="en_US", email_domain="mail.example.com"
    )
    assert identity["email"].endswith("@mail.example.com")
    assert identity["email_provider"] == "custom"
    assert identity["email_token"] is None
