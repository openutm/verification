"""Tests for the BlueSky YAML scenario definition feature (issue #78)."""

from __future__ import annotations

import copy
import json
import tempfile
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml
from openutm_verification.core.clients.air_traffic.base_client import BlueSkyAirTrafficSettings
from openutm_verification.core.reporting.reporting_models import Status
from pydantic import ValidationError

from openutm_verification.core.clients.air_traffic import blue_sky_client
from openutm_verification.core.clients.air_traffic.bluesky_scenario import (
    BlueSkyAircraft,
    BlueSkyArea,
    BlueSkyScenarioDefinition,
    load_bluesky_scenario,
    resolve_scn_path,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

MINIMAL_SCENARIO_DATA: dict = {
    "name": "Test Scenario",
    "aircraft": [
        {
            "callsign": "AC001",
            "type": "C172",
            "lat": 53.5200,
            "lon": -113.5500,
            "heading": 270,
            "altitude_ft": 400,
            "speed_kts": 87,
        }
    ],
}

FULL_SCENARIO_DATA: dict = {
    "name": "A1 Head-On Approach",
    "description": "ASTM F3442 Category A1 scenario",
    "display": {
        "pan": [53.5200, -113.5750],
        "trails": True,
        "reso": False,
        "rtf": 10,
    },
    "areas": [
        {
            "name": "EDM_A1_BOX",
            "color": [0, 255, 0],
            "bounds": [
                [53.5100, -113.6100],
                [53.5100, -113.5400],
                [53.5300, -113.5400],
                [53.5300, -113.6100],
            ],
        }
    ],
    "aircraft": [
        {
            "callsign": "INTA1",
            "type": "C172",
            "lat": 53.5200,
            "lon": -113.5500,
            "heading": 270,
            "altitude_ft": 400,
            "speed_kts": 87,
            "start_time": "00:00:00.00",
            "waypoints": [
                [53.5200, -113.5750],
                [53.5200, -113.6000],
            ],
        }
    ],
    "hold_time": "00:02:00.00",
}


# ---------------------------------------------------------------------------
# Model validation tests
# ---------------------------------------------------------------------------


class TestBlueSkyArea:
    def test_valid_area(self) -> None:
        area = BlueSkyArea(
            name="BOX",
            bounds=[[53.0, -113.0], [53.0, -112.0], [54.0, -112.0]],
        )
        assert area.name == "BOX"
        assert area.color == [0, 255, 0]

    def test_invalid_color_channel(self) -> None:
        with pytest.raises(ValueError, match="Color channel value"):
            BlueSkyArea(
                name="BOX",
                bounds=[[53.0, -113.0], [53.0, -112.0], [54.0, -112.0]],
                color=[0, 256, 0],
            )

    def test_too_few_bounds(self) -> None:
        with pytest.raises(ValueError):
            BlueSkyArea(name="BOX", bounds=[[53.0, -113.0], [53.0, -112.0]])


class TestBlueSkyAircraft:
    def test_callsign_uppercased(self) -> None:
        ac = BlueSkyAircraft(
            callsign="ac001",
            type="C172",
            lat=53.0,
            lon=-113.0,
            heading=270,
            altitude_ft=400,
            speed_kts=87,
        )
        assert ac.callsign == "AC001"

    def test_invalid_time_format(self) -> None:
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyAircraft(
                callsign="AC001",
                type="C172",
                lat=53.0,
                lon=-113.0,
                heading=270,
                altitude_ft=400,
                speed_kts=87,
                start_time="invalid",
            )

    def test_start_time_out_of_range_minutes_rejected(self) -> None:
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyAircraft(
                callsign="AC001",
                type="C172",
                lat=53.0,
                lon=-113.0,
                heading=270,
                altitude_ft=400,
                speed_kts=87,
                start_time="00:99:00.00",  # minutes out of range
            )

    def test_start_time_out_of_range_seconds_rejected(self) -> None:
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyAircraft(
                callsign="AC001",
                type="C172",
                lat=53.0,
                lon=-113.0,
                heading=270,
                altitude_ft=400,
                speed_kts=87,
                start_time="00:00:60.00",  # seconds out of range
            )

    def test_start_time_non_numeric_rejected(self) -> None:
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyAircraft(
                callsign="AC001",
                type="C172",
                lat=53.0,
                lon=-113.0,
                heading=270,
                altitude_ft=400,
                speed_kts=87,
                start_time="00:00:xx.00",
            )

    def test_heading_out_of_range(self) -> None:
        with pytest.raises(ValueError):
            BlueSkyAircraft(
                callsign="AC001",
                type="C172",
                lat=53.0,
                lon=-113.0,
                heading=400,  # > 360
                altitude_ft=400,
                speed_kts=87,
            )


class TestBlueSkyScenarioDefinition:
    def test_minimal_valid(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        assert scenario.name == "Test Scenario"
        assert len(scenario.aircraft) == 1
        assert scenario.hold_time == "00:02:00.00"

    def test_full_valid(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(FULL_SCENARIO_DATA)
        assert scenario.name == "A1 Head-On Approach"
        assert len(scenario.areas) == 1
        assert scenario.display.pan == [53.5200, -113.5750]

    def test_duplicate_callsigns_rejected(self) -> None:
        data = {
            "name": "Dup",
            "aircraft": [
                {"callsign": "AC001", "type": "C172", "lat": 53.0, "lon": -113.0, "heading": 0, "altitude_ft": 400, "speed_kts": 87},
                {"callsign": "AC001", "type": "B744", "lat": 54.0, "lon": -114.0, "heading": 0, "altitude_ft": 400, "speed_kts": 200},
            ],
        }
        with pytest.raises(ValueError, match="Duplicate aircraft callsign"):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_no_aircraft_rejected(self) -> None:
        with pytest.raises(ValueError):
            BlueSkyScenarioDefinition.model_validate({"name": "Empty", "aircraft": []})

    def test_hold_time_out_of_range_minutes_rejected(self) -> None:
        data = dict(MINIMAL_SCENARIO_DATA)
        data["hold_time"] = "00:99:00.00"  # minutes out of range
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_hold_time_invalid_format_rejected(self) -> None:
        data = dict(MINIMAL_SCENARIO_DATA)
        data["hold_time"] = "2minutes"
        with pytest.raises(ValueError, match="HH:MM:SS.SS"):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_extra_fields_rejected(self) -> None:
        data = dict(MINIMAL_SCENARIO_DATA)
        data["unknown_field"] = "typo_value"
        with pytest.raises(ValueError):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_extra_fields_in_aircraft_rejected(self) -> None:
        data = {
            "name": "Test",
            "aircraft": [
                {
                    "callsign": "AC001",
                    "type": "C172",
                    "lat": 53.0,
                    "lon": -113.0,
                    "heading": 270,
                    "altitude_ft": 400,
                    "speed_kts": 87,
                    "typo_field": "oops",
                }
            ],
        }
        with pytest.raises(ValueError):
            BlueSkyScenarioDefinition.model_validate(data)


# ---------------------------------------------------------------------------
# SCN rendering tests
# ---------------------------------------------------------------------------


class TestToScn:
    def test_minimal_scn_contains_cre_and_hold(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert "CRE AC001,C172" in scn
        assert "HOLD" in scn

    def test_waypoints_rendered(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(FULL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert "INTA1 ADDWPT 53.5200,-113.5750" in scn
        assert "INTA1 ADDWPT 53.5200,-113.6000" in scn

    def test_poly_area_rendered(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(FULL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert "POLY EDM_A1_BOX" in scn
        assert "COLOR EDM_A1_BOX 0,255,0" in scn

    def test_display_settings_rendered(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(FULL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert "TRAILS ON" in scn
        assert "RESO OFF" in scn
        assert "RTF 10" in scn
        assert "PAN 53.5200,-113.5750" in scn

    def test_header_comment(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(FULL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert scn.startswith("# A1 Head-On Approach")

    def test_staggered_start_time(self) -> None:
        data = {
            "name": "Staggered",
            "aircraft": [
                {
                    "callsign": "INTB1",
                    "type": "B206",
                    "lat": 53.52,
                    "lon": -113.55,
                    "heading": 0,
                    "altitude_ft": 492,
                    "speed_kts": 78,
                    "start_time": "00:00:20.00",
                }
            ],
        }
        scn = BlueSkyScenarioDefinition.model_validate(data).to_scn()
        assert "00:00:20.00>CRE INTB1,B206" in scn

    def test_cre_command_integer_formatting(self) -> None:
        """Whole-number heading/altitude/speed must not render as floats (e.g. 270 not 270.0)."""
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        scn = scenario.to_scn()
        # Should contain integer values, not float representations
        assert "CRE AC001,C172,53.5200,-113.5500,270,400,87" in scn
        assert "270.0" not in scn
        assert "400.0" not in scn
        assert "87.0" not in scn

    def test_cre_command_coord_precision(self) -> None:
        """Lat/lon in CRE command must use 4 decimal places."""
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        scn = scenario.to_scn()
        assert "53.5200,-113.5500" in scn

    def test_write_scn_creates_file(self, tmp_path: Path) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        dest = tmp_path / "out.scn"
        returned = scenario.write_scn(dest)
        assert returned == dest
        assert dest.exists()
        assert "CRE AC001" in dest.read_text()

    def test_write_temp_scn(self) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        tmp = scenario.write_temp_scn()
        p = Path(tmp)
        try:
            assert p.exists()
            assert p.suffix == ".scn"
            assert "CRE AC001" in p.read_text()
        finally:
            p.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# load_bluesky_scenario tests
# ---------------------------------------------------------------------------


class TestLoadBlueSkyScenario:
    def test_load_yaml_file(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.yaml"
        f.write_text(yaml.dump(FULL_SCENARIO_DATA))
        loaded = load_bluesky_scenario(f)
        assert loaded.name == "A1 Head-On Approach"

    def test_load_yml_extension(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.yml"
        f.write_text(yaml.dump(MINIMAL_SCENARIO_DATA))
        loaded = load_bluesky_scenario(f)
        assert loaded.name == "Test Scenario"

    def test_load_json_file(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.json"
        f.write_text(json.dumps(FULL_SCENARIO_DATA))
        loaded = load_bluesky_scenario(f)
        assert loaded.name == "A1 Head-On Approach"

    @pytest.mark.parametrize(
        ("extension", "content"),
        [
            ("json", '{"name":"first","name":"second"}'),
            ("json", '{"outer":{"key":1,"key":2}}'),
            ("yaml", "name: first\nname: second\n"),
            ("yaml", "outer:\n  key: 1\n  key: 2\n"),
        ],
    )
    def test_duplicate_mapping_keys_rejected(self, tmp_path: Path, extension: str, content: str) -> None:
        source = tmp_path / f"input.{extension}"
        source.write_text(content)
        with pytest.raises(ValueError, match="Duplicate structured mapping key"):
            load_bluesky_scenario(source)

    def test_yaml_merge_key_rejected(self, tmp_path: Path) -> None:
        source = tmp_path / "input.yaml"
        source.write_text("base: &base {key: first}\nouter: {<<: *base, key: second}\n")
        with pytest.raises(ValueError, match="YAML merge keys are not supported"):
            load_bluesky_scenario(source)

    def test_unsupported_extension_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.txt"
        f.write_text("content")
        with pytest.raises(ValueError, match="Unsupported file extension"):
            load_bluesky_scenario(f)

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_bluesky_scenario(tmp_path / "nonexistent.yaml")


# ---------------------------------------------------------------------------
# resolve_scn_path tests
# ---------------------------------------------------------------------------


class TestResolveScnPath:
    def test_scn_file_passthrough(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.scn"
        f.write_text("00:00:00.00>CRE AC001")
        path, is_temp = resolve_scn_path(str(f))
        assert path == str(f)
        assert is_temp is False

    def test_yaml_file_creates_temp_scn(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.yaml"
        f.write_text(yaml.dump(MINIMAL_SCENARIO_DATA))
        path, is_temp = resolve_scn_path(str(f))
        p = Path(path)
        try:
            assert p.suffix == ".scn"
            assert is_temp is True
            assert p.exists()
            assert "CRE AC001" in p.read_text()
        finally:
            p.unlink(missing_ok=True)

    def test_json_file_creates_temp_scn(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.json"
        f.write_text(json.dumps(MINIMAL_SCENARIO_DATA))
        path, is_temp = resolve_scn_path(str(f))
        p = Path(path)
        try:
            assert p.suffix == ".scn"
            assert is_temp is True
        finally:
            p.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Input rejection and safe serialization
# ---------------------------------------------------------------------------


def _full_data_with(path: tuple[str | int, ...], value: object) -> dict:
    """Return a copy of FULL_SCENARIO_DATA with the value at *path* replaced."""
    data = copy.deepcopy(FULL_SCENARIO_DATA)
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return data


def _assert_rejected_at(path: tuple[str | int, ...], value: object) -> None:
    """Assert that validation fails, and fails because of the field at *path*."""
    with pytest.raises(ValidationError) as exc_info:
        BlueSkyScenarioDefinition.model_validate(_full_data_with(path, value))
    assert any(err["loc"][: len(path)] == path for err in exc_info.value.errors())


class TestInputRejection:
    @pytest.mark.parametrize("path", [("aircraft", 0, "callsign"), ("aircraft", 0, "type"), ("areas", 0, "name")])
    @pytest.mark.parametrize("value", ["", "A B", "A,B", "A>B", "A\nB", "AB\n", "A\rB", "A\x00B", "A B", "ÉA", "-AB", "A" * 33])
    def test_unsafe_identifiers_rejected(self, path: tuple[str | int, ...], value: str) -> None:
        _assert_rejected_at(path, value)

    @pytest.mark.parametrize("path", [("aircraft", 0, "start_time"), ("hold_time",)])
    @pytest.mark.parametrize("value", ["00:00:00.00\n", "\n00:00:00.00", "00:00:00.00>X", "٠٠:00:00.00", "00:00:00.0٠"])
    def test_unsafe_times_rejected(self, path: tuple[str | int, ...], value: str) -> None:
        _assert_rejected_at(path, value)

    @pytest.mark.parametrize("value", ["a\nb", "a\rb", "a\x00b", "a\x1bb", "a\x85b", "a b", "a‮b"])
    def test_unsafe_name_rejected(self, value: str) -> None:
        _assert_rejected_at(("name",), value)

    @pytest.mark.parametrize("value", ["a\rb", "a\x00b", "a\x0bb", "a\x85b", "a b"])
    def test_unsafe_description_rejected(self, value: str) -> None:
        _assert_rejected_at(("description",), value)

    @pytest.mark.parametrize(
        "path",
        [
            ("aircraft", 0, "lat"),
            ("aircraft", 0, "lon"),
            ("aircraft", 0, "heading"),
            ("aircraft", 0, "altitude_ft"),
            ("aircraft", 0, "speed_kts"),
            ("aircraft", 0, "waypoints", 0, 0),
            ("areas", 0, "bounds", 0, 1),
            ("areas", 0, "color", 0),
            ("display", "pan", 0),
            ("display", "rtf"),
        ],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "1"])
    def test_ambiguous_or_non_finite_numbers_rejected(self, path: tuple[str | int, ...], value: object) -> None:
        _assert_rejected_at(path, value)

    def test_json_nan_rejected(self, tmp_path: Path) -> None:
        f = tmp_path / "scenario.json"
        f.write_text(json.dumps(_full_data_with(("aircraft", 0, "altitude_ft"), float("nan"))))
        with pytest.raises(ValidationError):
            load_bluesky_scenario(f)

    def test_multiline_description_stays_commented(self) -> None:
        data = _full_data_with(("description",), "first\r\nsecond\n\nthird")
        lines = BlueSkyScenarioDefinition.model_validate(data).to_scn().splitlines()
        assert lines[1:5] == ["# first", "# second", "# ", "# third"]

    def test_small_number_has_no_exponent(self) -> None:
        data = _full_data_with(("aircraft", 0, "altitude_ft"), 0.00001)
        scn = BlueSkyScenarioDefinition.model_validate(data).to_scn()
        assert ",0.00001," in scn
        assert "e-05" not in scn


class TestIdentifierAmbiguity:
    def test_grammar_was_verified_for_installed_parser(self) -> None:
        """On upgrade, re-check the grammar in the bluesky_scenario docstring before changing this version."""
        assert version("bluesky-simulator") == "1.1.0"

    @pytest.mark.parametrize("value", ["HOLD", "hold", "Hold", " hold ", "PLUG-IN", "Q", "ABC", "A_B"])
    def test_callsign_without_digit_rejected(self, value: str) -> None:
        _assert_rejected_at(("aircraft", 0, "callsign"), value)

    @pytest.mark.parametrize("path", [("aircraft", 0, "callsign"), ("areas", 0, "name")])
    @pytest.mark.parametrize("value", ["1", "123", "1E5", "1A", "_A1", "A1;B", "A1#", "A1\\", "'A1'", '"A1"', "*", "?", "%0", "A１"])
    def test_numeric_prefix_or_parser_token_rejected(self, path: tuple[str | int, ...], value: str) -> None:
        _assert_rejected_at(path, value)

    @pytest.mark.parametrize("value", ["LIST", "list", "List"])
    def test_area_keyword_rejected(self, value: str) -> None:
        _assert_rejected_at(("areas", 0, "name"), value)

    def test_area_name_uppercased(self) -> None:
        scn = BlueSkyScenarioDefinition.model_validate(_full_data_with(("areas", 0, "name"), "box_a")).to_scn()
        assert ">POLY BOX_A " in scn
        assert ">COLOR BOX_A " in scn

    def test_area_names_differing_only_in_case_rejected(self) -> None:
        data = copy.deepcopy(FULL_SCENARIO_DATA)
        data["areas"].append({**data["areas"][0], "name": "edm_a1_box"})
        with pytest.raises(ValidationError, match="Duplicate area name"):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_callsigns_differing_only_in_case_rejected(self) -> None:
        data = copy.deepcopy(FULL_SCENARIO_DATA)
        data["aircraft"].append({**data["aircraft"][0], "callsign": "inta1"})
        with pytest.raises(ValidationError, match="Duplicate aircraft callsign"):
            BlueSkyScenarioDefinition.model_validate(data)

    def test_area_name_equal_to_callsign_rejected(self) -> None:
        with pytest.raises(ValidationError, match="also an aircraft callsign"):
            BlueSkyScenarioDefinition.model_validate(_full_data_with(("areas", 0, "name"), "inta1"))

    def test_changed_model_is_revalidated_before_writing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        scenario.aircraft[0].callsign = "HOLD"
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        existing = tmp_path / "existing.scn"
        existing.write_text("unchanged")

        with pytest.raises(ValidationError):
            scenario.write_temp_scn()
        with pytest.raises(ValidationError):
            scenario.write_scn(tmp_path / "new" / "out.scn")
        with pytest.raises(ValidationError):
            scenario.write_scn(existing)

        assert list(tmp_path.iterdir()) == [existing]
        assert existing.read_text() == "unchanged"

    def test_ambiguous_file_creates_no_temp_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        source = tmp_path / "scenario.json"
        source.write_text(json.dumps(_full_data_with(("aircraft", 0, "callsign"), "hold")))
        temp_dir = tmp_path / "tmp"
        temp_dir.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temp_dir))
        with pytest.raises(ValidationError):
            resolve_scn_path(str(source))
        assert list(temp_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# Temporary file cleanup
# ---------------------------------------------------------------------------


class TestTempFileCleanup:
    def test_write_failure_removes_temp_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        scenario = BlueSkyScenarioDefinition.model_validate(MINIMAL_SCENARIO_DATA)
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        with patch.object(Path, "write_text", side_effect=OSError("disk full")) as write_text:
            with pytest.raises(OSError, match="disk full"):
                scenario.write_temp_scn()
        write_text.assert_called_once()
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method_name",
        ["generate_bluesky_sim_air_traffic_data", "generate_bluesky_sim_air_traffic_data_with_sensor_latency_issues"],
    )
    async def test_invalid_sensor_id_leaves_no_temp_file(self, method_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings are validated before any temporary file is created; the simulator is never started."""
        source = tmp_path / "scenario.yaml"
        source.write_text(yaml.dump(MINIMAL_SCENARIO_DATA))
        temp_dir = tmp_path / "tmp"
        temp_dir.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temp_dir))
        settings = BlueSkyAirTrafficSettings(simulation_config_path=str(source), sensor_ids=["not-a-uuid"])

        with patch.object(blue_sky_client, "bs") as mock_bs:
            result = await getattr(blue_sky_client.BlueSkyClient, method_name)(SimpleNamespace(settings=settings))

        assert result.status == Status.FAIL
        assert "badly formed" in result.error_message
        mock_bs.init.assert_not_called()
        assert list(temp_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# Integration: round-trip YAML -> .scn for the bundled example files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "yaml_path",
    [
        Path(__file__).parent.parent / "config" / "edmonton" / "bluesky_a1_head_on.yaml",
        Path(__file__).parent.parent / "config" / "edmonton" / "bluesky_b2_staggered.yaml",
    ],
    ids=["a1_head_on", "b2_staggered"],
)
def test_bundled_yaml_examples_round_trip(yaml_path: Path) -> None:
    """Ensure the bundled YAML example files parse and render without errors."""
    assert yaml_path.exists(), f"Example YAML file not found: {yaml_path}"
    scenario = load_bluesky_scenario(yaml_path)
    scn_text = scenario.to_scn()
    # At minimum, every aircraft callsign must appear in the rendered file
    for ac in scenario.aircraft:
        assert ac.callsign in scn_text
    assert "HOLD" in scn_text
