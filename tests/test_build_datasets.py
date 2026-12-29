# Tests for tools/build_datasets.py: the dataset builder only runs when someone refreshes the packaged data, so I exercise its pure parsing, matching and filtering helpers against synthetic GeoNames tables and Overpass-shaped payloads, with no network access and no real zip downloads.

import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_builder():
    # I load the script by path because tools/ is not an importable package.
    spec = importlib.util.spec_from_file_location(
        "build_datasets", REPO_ROOT / "tools" / "build_datasets.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


build_datasets = _load_builder()


def _city_line(**overrides) -> str:
    # I build one tab-separated cities15000 row from the 19 declared columns, letting each test override the cells it cares about.
    values = {
        "geonameid": "1",
        "name": "Madrid",
        "asciiname": "Madrid",
        "alternatenames": "Madrid,Madriz",
        "latitude": "40.4",
        "longitude": "-3.7",
        "feature_class": "P",
        "feature_code": "PPLC",
        "country_code": "ES",
        "cc2": "",
        "admin1_code": "29",
        "admin2_code": "",
        "admin3_code": "",
        "admin4_code": "",
        "population": "3300000",
        "elevation": "",
        "dem": "",
        "timezone": "Europe/Madrid",
        "modification_date": "2024-01-01",
    }
    values.update(overrides)
    return "\t".join(values[field] for field in build_datasets.CITIES_FIELDS)


def _zip_line(**overrides) -> str:
    # I build one tab-separated GeoNames postal code row from the 12 declared columns.
    values = {
        "country_code": "ES",
        "postal_code": "28001",
        "place_name": "Madrid",
        "admin_name1": "Madrid",
        "admin_code1": "MD",
        "admin_name2": "Madrid",
        "admin_code2": "M",
        "admin_name3": "",
        "admin_code3": "",
        "latitude": "40.4",
        "longitude": "-3.7",
        "accuracy": "4",
    }
    values.update(overrides)
    return "\t".join(values[field] for field in build_datasets.ZIP_FIELDS)


def _zip_bytes(members: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _cache_zip(tmp_path: Path, name: str, members: dict[str, str]) -> Path:
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    (cache / name).write_bytes(_zip_bytes(members))
    return cache


@pytest.mark.parametrize(
    ("locale", "name", "expected"),
    [
        ("es_ES", "Calle Mayor", True),
        ("es_ES", "Rue de la Paix", False),
        ("es_ES", "RUE de la Paix", False),
        ("en_US", "Main Street", True),
        ("en_US", "Calle Mayor", False),
        ("fr_FR", "Rue de la Paix", True),
        ("es_ES", "東京都", False),
        ("es_ES", "شارع الملك", False),
        ("es_ES", '"Calle Mayor"', True),
        ("es_ES", "", True),
        ("xx_XX", "Unknown Street", True),
    ],
)
def test_keep_street_filters_foreign_and_non_latin_names(
    locale, name, expected
):
    assert build_datasets._keep_street(locale, name) is expected


def test_normalize_folds_diacritics_case_and_whitespace():
    assert build_datasets._normalize("  Córdoba ") == "cordoba"
    assert build_datasets._normalize("STRASSE") == "strasse"
    assert build_datasets._normalize("Bogotá, D.C.") == "bogota, d.c."


def test_alternate_names_are_deduplicated_and_capped_at_thirty():
    assert build_datasets._alternate_names("") == []
    assert build_datasets._alternate_names("Madrid,Madriz,Madrid") == [
        "madrid",
        "madriz",
    ]
    raw = ",".join(f"name {index}" for index in range(40))
    assert len(build_datasets._alternate_names(raw)) == 30


def test_bbox_cells_split_the_bounding_box_into_a_grid():
    cities = [
        {"latitude": 40.0, "longitude": -4.0},
        {"latitude": 42.0, "longitude": -2.0},
    ]
    cells = build_datasets._bbox_cells(cities)
    assert len(cells) == build_datasets.GRID_ROWS * build_datasets.GRID_COLS
    assert cells[0] == (40.0, -4.0, 41.0, -3.0)
    assert cells[-1] == (41.0, -3.0, 42.0, -2.0)


def test_bbox_cells_is_empty_without_coordinates():
    assert build_datasets._bbox_cells([{"name": "Nowhere"}]) == []


def test_learn_admin_map_maps_unambiguous_zip_regions_to_city_regions():
    codes = {
        "madrid": {"MD": "28001", "": "28001"},
        "toledo": {"TO": "45001", "T": "45001", "": "45001"},
    }
    cities = [
        {"name": "Madrid", "admin1_code": "29"},
        {"name": "Toledo", "admin1_code": "28"},
        {"name": "Missing", "admin1_code": "30"},
    ]
    assert build_datasets._learn_admin_map(codes, cities) == {"MD": "29"}


def test_postcode_for_prefers_the_mapped_region_and_falls_back():
    codes = {"madrid": {"MD": "28001", "M": "28901", "": "28001"}}
    admin_map = {"MD": "29"}
    assert build_datasets._postcode_for(codes, "madrid", "29", admin_map) == "28001"
    assert build_datasets._postcode_for(codes, "madrid", "28", admin_map) == "28001"
    assert build_datasets._postcode_for(codes, "nowhere", "29", admin_map) is None


def test_match_postcode_uses_direct_alternate_and_prefix_matches():
    codes = {
        "madrid": {"MD": "28001", "": "28001"},
        "bogota d.c.": {"BOG": "110111", "": "110111"},
    }
    admin_map = {"MD": "29", "BOG": "XX"}
    direct = build_datasets._match_postcode(
        codes, {"name": "Madrid", "admin1_code": "29"}, admin_map
    )
    assert direct == "28001"
    alternate = build_datasets._match_postcode(
        codes,
        {
            "name": "MadridCity",
            "alternate_names": ["madrid"],
            "admin1_code": "29",
        },
        admin_map,
    )
    assert alternate == "28001"
    prefix = build_datasets._match_postcode(
        codes,
        {"name": "Bogota", "admin1_code": "XX"},
        admin_map,
    )
    assert prefix == "110111"
    short = build_datasets._match_postcode(
        codes, {"name": "Cali", "admin1_code": "XX"}, admin_map
    )
    assert short is None


def test_postcode_member_picks_the_country_table_case_insensitively():
    archive = zipfile.ZipFile(
        io.BytesIO(_zip_bytes({"README.txt": "readme", "es.txt": "table"}))
    )
    assert build_datasets._postcode_member(archive, "ES") == "es.txt"


def test_postcode_member_falls_back_and_raises_when_no_table_exists():
    fallback = zipfile.ZipFile(
        io.BytesIO(_zip_bytes({"README.txt": "readme", "other.txt": "table"}))
    )
    assert build_datasets._postcode_member(fallback, "ES") == "other.txt"
    empty = zipfile.ZipFile(
        io.BytesIO(_zip_bytes({"README.txt": "readme", "NOTES.md": "notes"}))
    )
    with pytest.raises(RuntimeError, match="no postcode table"):
        build_datasets._postcode_member(empty, "ES")


def test_load_cities_parses_filters_sorts_and_truncates(tmp_path):
    table = "\n".join(
        [
            _city_line(name="Small", population="15000", geonameid="2"),
            _city_line(name="Large", population="5000000", geonameid="3"),
            _city_line(name="BadPop", population="not-a-number"),
            _city_line(name="ZeroPop", population="0"),
            _city_line(name="NotACity", feature_class="A"),
            _city_line(name="OtherCountry", country_code="FR"),
            "too\tshort",
        ]
    )
    cache = _cache_zip(
        tmp_path, "cities15000.zip", {"cities15000.txt": table}
    )
    cities = build_datasets.load_cities(None, cache, "ES", max_cities=2)
    assert [city["name"] for city in cities] == ["Large", "Small"]
    assert cities[0]["population"] == 5000000
    assert cities[0]["latitude"] == 40.4
    assert cities[0]["longitude"] == -3.7
    assert cities[0]["admin1_code"] == "29"
    assert cities[0]["alternate_names"] == ["madrid", "madriz"]
    assert "latitude" in cities[0]


def test_load_postcodes_handles_cedex_region_map_and_bad_rows(tmp_path):
    table = "\n".join(
        [
            _zip_line(postal_code="28001"),
            _zip_line(postal_code="28001 CEDEX"),
            _zip_line(postal_code="28901", admin_code1="M"),
            _zip_line(place_name="Getafe", postal_code="28900 CEDEX"),
            _zip_line(place_name="", postal_code="00000"),
            "too\tshort",
        ]
    )
    cache = _cache_zip(tmp_path, "zip_ES.zip", {"ES.txt": table})
    postcodes = build_datasets.load_postcodes(None, cache, "ES")
    assert postcodes["madrid"]["MD"] == "28001"
    assert postcodes["madrid"]["M"] == "28901"
    assert postcodes["madrid"][""] == "28001"
    assert postcodes["getafe"]["MD"] == "28900"
    assert "" not in postcodes


def test_fetch_streets_dedupes_skips_failed_cells_and_caps(monkeypatch, capsys):
    responses = iter([["A", "B", "A"], None, ["C", "B"]])
    seen_cells = []

    def fake_query(_session, bbox, _cc, _mirror):
        seen_cells.append(bbox)
        return next(responses)

    sleeps = []
    monkeypatch.setattr(build_datasets, "_query_cell", fake_query)
    monkeypatch.setattr(build_datasets.time, "sleep", sleeps.append)
    cells = [(0.0, 0.0, 1.0, 1.0), (1.0, 1.0, 2.0, 2.0), (2.0, 2.0, 3.0, 3.0)]
    streets = build_datasets.fetch_streets(
        None, "ES", cells, max_streets=10, mirror="m", sleep=1.0
    )
    assert streets == ["A", "B", "C"]
    assert len(seen_cells) == 3
    assert sleeps == [1.0]
    assert "omitted" in capsys.readouterr().out


def test_fetch_streets_stops_at_the_requested_maximum(monkeypatch):
    def fake_query(_session, _bbox, _cc, _mirror):
        return ["A", "B", "C"]

    monkeypatch.setattr(build_datasets, "_query_cell", fake_query)
    monkeypatch.setattr(build_datasets.time, "sleep", lambda _seconds: None)
    streets = build_datasets.fetch_streets(
        None, "ES", [(0.0, 0.0, 1.0, 1.0)], max_streets=2, mirror="m", sleep=0
    )
    assert streets == ["A", "B"]


def test_build_locale_assembles_cities_postcodes_streets_and_sources(
    tmp_path, monkeypatch
):
    cities = [
        {
            "name": "Madrid",
            "population": 3300000,
            "latitude": 40.4,
            "longitude": -3.7,
            "admin1_code": "29",
            "alternate_names": [],
        }
    ]
    codes = {"madrid": {"MD": "28001", "": "28001"}}
    monkeypatch.setattr(
        build_datasets, "load_cities", lambda *_a, **_k: list(cities)
    )
    monkeypatch.setattr(
        build_datasets, "load_postcodes", lambda *_a, **_k: codes
    )
    monkeypatch.setattr(
        build_datasets,
        "fetch_streets",
        lambda *_a, **_k: ["Calle Mayor", "Rue de la Paix", "東京都"],
    )
    dataset = build_datasets.build_locale(
        None, tmp_path, "es_ES", 300, 250, "m", 0
    )
    assert dataset["locale"] == "es_ES"
    assert dataset["country_code"] == "ES"
    assert dataset["cities"] == [
        {"name": "Madrid", "population": 3300000, "postcode": "28001"}
    ]
    assert dataset["streets"] == ["Calle Mayor"]
    assert set(dataset["sources"]) == {"geonames", "osm"}


def test_build_locale_skip_osm_reuses_the_existing_streets(
    tmp_path, monkeypatch
):
    cities = [
        {
            "name": "Madrid",
            "population": 3300000,
            "latitude": 40.4,
            "longitude": -3.7,
            "admin1_code": "29",
            "alternate_names": [],
        }
    ]
    monkeypatch.setattr(
        build_datasets, "load_cities", lambda *_a, **_k: list(cities)
    )
    monkeypatch.setattr(build_datasets, "load_postcodes", lambda *_a, **_k: {})
    existing_path = tmp_path / "es_ES.json"
    existing_path.write_text(
        json.dumps({"streets": ["Calle Mayor"]}), encoding="utf-8"
    )

    def _poison(*_args, **_kwargs):
        raise AssertionError("Overpass must not be queried with --skip-osm")

    monkeypatch.setattr(build_datasets, "fetch_streets", _poison)
    dataset = build_datasets.build_locale(
        None,
        tmp_path,
        "es_ES",
        300,
        250,
        "m",
        0,
        skip_osm=True,
        existing_path=existing_path,
    )
    assert dataset["streets"] == ["Calle Mayor"]
    assert dataset["cities"][0]["postcode"] is None
