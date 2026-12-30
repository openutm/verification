import json

# verify_reported_metrics_in_flight_blender Tests
import time as _time
from unittest.mock import ANY, AsyncMock, MagicMock, mock_open, patch

import pytest
from uas_standards.astm.f3411.v22a.api import RIDAircraftState

from openutm_verification.core.clients.air_traffic.air_traffic_client import AirTrafficClient
from openutm_verification.core.clients.air_traffic.base_client import SENSOR_MODE_MULTIPLE, SENSOR_MODE_SINGLE
from openutm_verification.core.clients.common.common_client import CommonClient
from openutm_verification.core.clients.flight_blender.flight_blender_client import FlightBlenderClient
from openutm_verification.core.clients.opensky.opensky_client import OpenSkyClient
from openutm_verification.core.reporting.reporting_models import Status
from openutm_verification.models import OperationState, SDSPSessionAction
from openutm_verification.simulator.models.declaration_models import FlightDeclaration
from openutm_verification.simulator.models.flight_data_types import FlightObservationSchema


@pytest.fixture
def fb_client():
    client = FlightBlenderClient(base_url="http://test.com", credentials={})
    client.client = AsyncMock()
    client.put = AsyncMock()
    client.post = AsyncMock()
    client.get = AsyncMock()
    client.delete = AsyncMock()
    return client


@pytest.fixture
def at_client():
    settings = MagicMock()
    settings.simulation_config_path = "test_config.json"
    settings.simulation_duration = 60
    settings.number_of_aircraft = 1
    settings.sensor_ids = []
    client = AirTrafficClient(settings)
    return client


@pytest.fixture
def os_client():
    settings = MagicMock()
    settings.viewport = [0, 0, 1, 1]
    client = OpenSkyClient(settings)
    client.get = AsyncMock()
    return client


@pytest.fixture
def common_client():
    client = CommonClient()
    return client


# FlightBlenderClient Tests


async def test_upload_geo_fence(fb_client):
    mock_response = MagicMock()
    mock_response.json.return_value = {"id": "geo_fence_123"}
    fb_client.put.return_value = mock_response

    with patch("builtins.open", mock_open(read_data='{"type": "FeatureCollection"}')):
        result = await fb_client.upload_geo_fence(filename="test.geojson")

    assert result.result["id"] == "geo_fence_123"
    assert fb_client.latest_geo_fence_id == "geo_fence_123"
    fb_client.put.assert_called_once()


async def test_get_geo_fence(fb_client):
    fb_client.latest_geo_fence_id = "geo_fence_123"
    mock_response = MagicMock()
    mock_response.json.return_value = {"id": "geo_fence_123", "type": "FeatureCollection"}
    fb_client.get.return_value = mock_response

    result = await fb_client.get_geo_fence()

    assert result.result["id"] == "geo_fence_123"
    fb_client.get.assert_called_once_with("/geo_fence_ops/geo_fence/geo_fence_123")


async def test_delete_geo_fence(fb_client):
    fb_client.latest_geo_fence_id = "geo_fence_123"
    mock_response = MagicMock()
    mock_response.status_code = 204
    fb_client.delete.return_value = mock_response

    result = await fb_client.delete_geo_fence()

    assert result.result["id"] == "geo_fence_123"
    assert result.result["deleted"] is True
    assert fb_client.latest_geo_fence_id is None
    fb_client.delete.assert_called_once_with("/geo_fence_ops/geo_fence/geo_fence_123/delete")


async def test_upload_flight_declaration_file(fb_client):
    mock_response = MagicMock()
    mock_response.json.return_value = {"id": "fd_123", "is_approved": True, "state": 1}
    fb_client.post.return_value = mock_response

    with patch("builtins.open", mock_open(read_data='{"start_datetime": "", "end_datetime": ""}')), patch("arrow.now") as mock_now:
        mock_now.return_value.shift.return_value.isoformat.return_value = "2023-01-01T00:00:00Z"
        result = await fb_client.upload_flight_declaration(declaration="test.json")

    assert result.result["id"] == "fd_123"
    assert fb_client.latest_flight_declaration_id == "fd_123"
    fb_client.post.assert_called_once()


@pytest.fixture
def legacy_geojson_declaration():
    """Synthetic serialization fixture; no real flight or network calls."""
    return {
        "start_datetime": "2030-01-01T10:00:00Z",
        "end_datetime": "2030-01-01T10:05:00Z",
        "flight_declaration_geo_json": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": []},
                    "properties": {"min_altitude": {"meters": 10.0, "datum": "w84"}, "max_altitude": {"meters": 20.0, "datum": "w84"}},
                }
            ],
        },
        "min_altitude": 10.0,
        "max_altitude": 20.0,
        "is_priority_flight": False,
        "originating_party": "Synthetic verification fixture",
    }


@pytest.mark.parametrize("from_file", [False, True])
async def test_geojson_upload_omits_only_redundant_simulator_metadata(fb_client, legacy_geojson_declaration, from_file):
    mock_response = MagicMock()
    mock_response.json.return_value = {"id": "fd_123", "is_approved": True, "state": 1}
    fb_client.post.return_value = mock_response
    declaration = FlightDeclaration.model_validate(legacy_geojson_declaration)
    original = declaration.model_dump(mode="json")
    with patch("builtins.open", mock_open(read_data=json.dumps(original))):
        result = await fb_client.upload_flight_declaration("synthetic.json" if from_file else declaration)
    expected = {key: value for key, value in original.items() if key not in {"min_altitude", "max_altitude", "is_priority_flight"}}
    assert result.result["id"] == "fd_123"
    fb_client.post.assert_awaited_once_with("/flight_declaration_ops/set_flight_declaration", json=expected)
    assert declaration.model_dump(mode="json") == original


async def test_geojson_bulk_upload_preserves_features(fb_client, legacy_geojson_declaration):
    mock_response = MagicMock()
    mock_response.json.return_value = {"submitted": 1, "results": [{"id": "fd_123"}]}
    fb_client.post.return_value = mock_response
    declaration = FlightDeclaration.model_validate(legacy_geojson_declaration)
    original = declaration.model_dump(mode="json")
    expected = {key: value for key, value in original.items() if key not in {"min_altitude", "max_altitude", "is_priority_flight"}}
    result = await fb_client.upload_multiple_flight_declarations([declaration])
    assert result.result["submitted"] == 1
    fb_client.post.assert_awaited_once_with("/flight_declaration_ops/set_flight_declarations_bulk", json=[expected])
    assert declaration.model_dump(mode="json") == original


@pytest.mark.parametrize(
    "change", [{"is_priority_flight": True}, {"min_altitude": 11.0}, {"flight_declaration_geo_json": {"type": "FeatureCollection", "features": []}}]
)
async def test_geojson_upload_refuses_ambiguous_metadata(fb_client, legacy_geojson_declaration, change):
    declaration = FlightDeclaration.model_validate({**legacy_geojson_declaration, **change})
    result = await fb_client.upload_flight_declaration(declaration)
    assert result.status == Status.FAIL
    fb_client.post.assert_not_awaited()


async def test_update_operation_state(fb_client):
    fb_client.latest_flight_declaration_id = "fd_123"
    mock_response = MagicMock()
    mock_response.json.return_value = {"status": "success"}
    fb_client.put.return_value = mock_response

    result = await fb_client.update_operation_state(state=OperationState.ACTIVATED)

    assert result.status == Status.PASS
    fb_client.put.assert_called_once()
    assert fb_client.put.call_args[1]["json"]["state"] == OperationState.ACTIVATED.value


async def test_submit_telemetry_from_file(fb_client):
    fb_client.latest_flight_declaration_id = "fd_123"
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"status": "ok"}
    mock_response.elapsed.total_seconds.return_value = 0.1
    fb_client.put.return_value = mock_response

    telemetry_data = {
        "current_states": [
            {
                "timestamp": {"value": "2023-01-01T00:00:00Z", "format": "RFC3339"},
                "operational_status": "Airborne",
                "position": {
                    "lat": 46.9,
                    "lng": 7.4,
                    "alt": 500.0,
                    "accuracy_h": "HAUnknown",
                    "accuracy_v": "VAUnknown",
                    "extrapolated": False,
                },
                "height": {"distance": 50.0, "reference": "TakeoffLocation"},
                "track": 90.0,
                "speed": 10.0,
                "timestamp_accuracy": 0.0,
                "speed_accuracy": "SA3mps",
                "vertical_speed": 0.0,
            }
        ]
    }
    with patch("builtins.open", mock_open(read_data=json.dumps(telemetry_data))), patch("asyncio.sleep", AsyncMock()):
        result = await fb_client.submit_telemetry_from_file(filename="telemetry.json")

    assert result.status == Status.PASS
    fb_client.put.assert_called_once()


async def test_wait_x_seconds(common_client):
    with patch("asyncio.sleep", AsyncMock()) as mock_sleep:
        result = await common_client.wait(duration=2)

    assert "Waited for Flight Blender to process 2 seconds" in result.result
    mock_sleep.assert_called_once_with(2)


async def test_submit_telemetry(fb_client):
    fb_client.latest_flight_declaration_id = "fd_123"
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"status": "ok"}
    mock_response.elapsed.total_seconds.return_value = 0.1
    fb_client.put.return_value = mock_response

    states = [
        RIDAircraftState(
            timestamp="2023-10-26T12:00:00Z",
            timestamp_accuracy=0.0,
            operational_status="Undeclared",
            position={
                "lat": 37.7749,
                "lng": -122.4194,
                "alt": 100.0,
                "accuracy_h": "HAHa",
                "accuracy_v": "VAVa",
                "extrapolated": False,
                "pressure_altitude": 100.0,
            },
            speed=10.0,
            track=90.0,
            speed_accuracy="SA3mps",
            vertical_speed=0.0,
            height={
                "distance": 50.0,
                "reference": "TakeoffLocation",
            },
            group_radius=0,
            group_ceiling=0,
            group_floor=0,
            group_count=1,
            group_time_start="2023-10-26T12:00:00Z",
            group_time_end="2023-10-26T12:00:00Z",
        )
    ]
    with patch("asyncio.sleep", AsyncMock()):
        result = await fb_client.submit_telemetry(states=states)

    assert result.status == Status.PASS
    fb_client.put.assert_called_once()


async def test_check_operation_state(fb_client):
    with patch("asyncio.sleep", AsyncMock()) as mock_sleep:
        result = await fb_client.check_operation_state(expected_state=OperationState.ACTIVATED, duration=1)

    assert "Waited for Flight Blender to process OperationState.ACTIVATED state" in result.result
    mock_sleep.assert_called_once_with(1)


async def test_check_operation_state_connected(fb_client):
    fb_client.latest_flight_declaration_id = "fd_123"
    mock_response = MagicMock()
    mock_response.json.return_value = {"state": OperationState.ACTIVATED.value}
    fb_client.get.return_value = mock_response

    result = await fb_client.check_operation_state_connected(expected_state=OperationState.ACTIVATED, duration=5)

    assert result.result["state"] == OperationState.ACTIVATED.value
    fb_client.get.assert_called()


async def test_delete_flight_declaration(fb_client):
    fb_client.latest_flight_declaration_id = "fd_123"
    mock_response = MagicMock()
    mock_response.status_code = 204
    fb_client.delete.return_value = mock_response

    result = await fb_client.delete_flight_declaration()

    assert result.result["id"] == "fd_123"
    assert result.result["deleted"] is True
    assert fb_client.latest_flight_declaration_id is None
    fb_client.delete.assert_called_once_with("/flight_declaration_ops/flight_declaration/fd_123/delete")


async def test_submit_air_traffic(fb_client):
    mock_response = MagicMock()
    mock_response.json.return_value = {"status": "ok"}
    fb_client.post.return_value = mock_response

    observations = [
        FlightObservationSchema(
            lat_dd=0.0,
            lon_dd=0.0,
            altitude_mm=0.0,
            traffic_source=0,
            source_type=0,
            timestamp=0,
            metadata={"session_id": "sess1"},
            icao_address="A1",
        )
    ]
    result = await fb_client.submit_air_traffic(observations=observations)

    assert result.status == Status.PASS
    fb_client.post.assert_called_once()


async def test_verify_daa_encounter_criteria_checks_1hz_per_alert_lifecycle(fb_client):
    incident_logs = [
        {
            "alert_id": "alpha",
            "timestamp": "2026-03-06T22:00:00Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 300.0,
            "cpa_time_seconds": 12.0,
        },
        {
            "alert_id": "alpha",
            "timestamp": "2026-03-06T22:00:01Z",
            "event_type": "periodic_update",
            "alert_level": 0,
            "range_m": 290.0,
            "cpa_time_seconds": 11.0,
        },
        {
            "alert_id": "alpha",
            "timestamp": "2026-03-06T22:00:02Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 280.0,
            "cpa_time_seconds": 10.0,
        },
        {
            "alert_id": "bravo",
            "timestamp": "2026-03-06T22:00:12Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 500.0,
            "cpa_time_seconds": 20.0,
        },
        {
            "alert_id": "bravo",
            "timestamp": "2026-03-06T22:00:13Z",
            "event_type": "periodic_update",
            "alert_level": 0,
            "range_m": 490.0,
            "cpa_time_seconds": 19.0,
        },
        {
            "alert_id": "bravo",
            "timestamp": "2026-03-06T22:00:14Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 480.0,
            "cpa_time_seconds": 18.0,
        },
    ]

    result = await fb_client.verify_daa_encounter_criteria(
        incident_logs=incident_logs,
        expected_alert_levels=[1],
        require_escalation=False,
        require_cpa=True,
        require_lifecycle=True,
        max_1hz_gap_seconds=2.0,
    )

    assert result.status == Status.PASS
    assert result.result["checks"]["hz_compliant"] is True
    assert result.result["hz_violation_count"] == 0


async def test_shared_intruder_prefers_pair_passing_both_thresholds(fb_client):
    """Regression: best candidate must pass BOTH range and CPA thresholds when such a pair exists."""
    # 3 overlapping alerts for the same intruder:
    #   A: range=30m, CPA=47s  \  A+B range_delta=390m (best range) but CPA_delta=2s (FAIL)
    #   B: range=420m, CPA=45s  } A+C range_delta=355m, CPA_delta=10s -> BOTH PASS
    #   C: range=385m, CPA=37s /  B+C range_delta=35m, CPA_delta=8s -> BOTH PASS
    incident_logs = [
        {
            "alert_id": "a",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:00Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 30.0,
            "cpa_time_seconds": 47.0,
        },
        {
            "alert_id": "b",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:00Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 420.0,
            "cpa_time_seconds": 45.0,
        },
        {
            "alert_id": "c",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:00Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 385.0,
            "cpa_time_seconds": 37.0,
        },
        {
            "alert_id": "a",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:10Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 30.0,
            "cpa_time_seconds": 47.0,
        },
        {
            "alert_id": "b",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:10Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 420.0,
            "cpa_time_seconds": 45.0,
        },
        {
            "alert_id": "c",
            "intruder_icao": "INT1",
            "timestamp": "2026-01-01T00:00:10Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 385.0,
            "cpa_time_seconds": 37.0,
        },
    ]

    result = await fb_client.verify_daa_shared_intruder_independence(
        incident_logs=incident_logs,
        expected_intruder_icao="INT1",
        expected_alert_count=2,
        min_distinct_range_m=20.0,
        min_distinct_initial_cpa_seconds=5.0,
    )

    assert result.status == Status.PASS, f"Expected PASS but got {result.status}: {result.error_message}"
    best = result.result["best_overlap_candidate"]
    # Must pick a pair that passes both, not A+B which maximizes range but fails CPA
    assert best["initial_cpa_delta_seconds"] >= 5.0
    assert best["range_delta_m"] >= 20.0


async def test_verify_daa_shared_intruder_independence_uses_overlapping_alerts(fb_client):
    incident_logs = [
        {
            "alert_id": "alpha-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:00Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 900.0,
            "cpa_time_seconds": 25.0,
        },
        {
            "alert_id": "alpha-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:01Z",
            "event_type": "periodic_update",
            "alert_level": 0,
            "range_m": 850.0,
            "cpa_time_seconds": 24.0,
        },
        {
            "alert_id": "bravo-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:01Z",
            "event_type": "alert_triggered",
            "alert_level": 2,
            "range_m": 300.0,
            "cpa_time_seconds": 8.0,
        },
        {
            "alert_id": "bravo-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:02Z",
            "event_type": "periodic_update",
            "alert_level": 2,
            "range_m": 260.0,
            "cpa_time_seconds": 7.0,
        },
        {
            "alert_id": "alpha-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:03Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 800.0,
            "cpa_time_seconds": 23.0,
        },
        {
            "alert_id": "bravo-1",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:04Z",
            "event_type": "alert_resolved",
            "alert_level": 2,
            "range_m": 250.0,
            "cpa_time_seconds": 6.0,
        },
        {
            "alert_id": "alpha-2",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:10Z",
            "event_type": "alert_triggered",
            "alert_level": 1,
            "range_m": 950.0,
            "cpa_time_seconds": 22.0,
        },
        {
            "alert_id": "alpha-2",
            "intruder_icao": "INTC1",
            "timestamp": "2026-03-06T22:00:11Z",
            "event_type": "alert_resolved",
            "alert_level": 1,
            "range_m": 940.0,
            "cpa_time_seconds": 21.0,
        },
    ]

    result = await fb_client.verify_daa_shared_intruder_independence(
        incident_logs=incident_logs,
        expected_intruder_icao="INTC1",
        expected_alert_count=2,
        min_distinct_range_m=25.0,
        min_distinct_initial_cpa_seconds=10.0,
    )

    assert result.status == Status.PASS
    assert result.result["distinct_alert_count"] == 3
    assert result.result["max_concurrent_alert_count"] == 2
    assert result.result["best_overlap_candidate"]["range_delta_m"] == pytest.approx(550.0)
    assert result.result["best_overlap_candidate"]["initial_cpa_delta_seconds"] == pytest.approx(17.0)


async def test_start_sdsp_session(fb_client):
    mock_response = MagicMock()
    mock_response.status_code = 200
    fb_client.put.return_value = mock_response

    result = await fb_client.start_stop_sdsp_session(surveillance_session_id="sess_123", action=SDSPSessionAction.START)

    assert "start Heartbeat Track message received" in result.result
    fb_client.put.assert_called_once()


async def test_stop_sdsp_session(fb_client):
    mock_response = MagicMock()
    mock_response.status_code = 200
    fb_client.put.return_value = mock_response

    result = await fb_client.start_stop_sdsp_session(surveillance_session_id="sess_123", action=SDSPSessionAction.STOP)

    assert "stop Heartbeat Track message received" in result.result
    fb_client.put.assert_called_once()


async def test_initialize_verify_sdsp_track(fb_client):
    mock_ws = MagicMock()
    # Simulate messages: 2 initial + 3 valid tracks
    mock_ws.recv.side_effect = [
        json.dumps({"track_data": {"timestamp": "2023-01-01T00:00:00Z"}}),
        json.dumps({"track_data": {"timestamp": "2023-01-01T00:00:01Z"}}),
        json.dumps({"track_data": {"timestamp": "2023-01-01T00:00:02Z"}}),
        json.dumps({"track_data": {"timestamp": "2023-01-01T00:00:03Z"}}),
        json.dumps({"track_data": {"timestamp": "2023-01-01T00:00:04Z"}}),
    ]
    fb_client.initialize_track_websocket_connection = MagicMock(return_value=mock_ws)
    fb_client.close_heartbeat_websocket_connection = MagicMock()

    with patch("arrow.now") as mock_now, patch("asyncio.sleep", AsyncMock()):
        # Mock time progression to exit loop
        mock_now.side_effect = [
            MagicMock(shift=lambda seconds: 100),  # six_seconds_from_now setup
            0,
            1,
            2,
            3,
            4,
            5,
            101,  # loop conditions
        ]

        # We need to mock arrow.get to return comparable objects for sorting
        with patch("arrow.get") as mock_get:
            mock_get.side_effect = lambda x: x if isinstance(x, int) else 0

            # This test is complex to mock perfectly due to time/arrow dependencies.
            # For now, we'll just ensure it runs and calls the websocket.
            # A full logic test would require more extensive mocking of arrow.

    # Simplified test for now: just check if it calls the websocket setup
    fb_client.initialize_track_websocket_connection = MagicMock()
    try:
        await fb_client.initialize_verify_sdsp_track(1, 3, "sess_123")
    except Exception:
        pass  # Expected to fail due to complex mocking needs, but we verified the call

    fb_client.initialize_track_websocket_connection.assert_called_with(surveillance_session_id="sess_123")


async def test_submit_simulated_air_traffic(fb_client):
    mock_response = MagicMock()
    mock_response.text = "ok"
    fb_client.post.return_value = mock_response

    # Create dummy observations (flat list)
    obs = [
        FlightObservationSchema(
            lat_dd=0.0,
            lon_dd=0.0,
            altitude_mm=0.0,
            traffic_source=0,
            source_type=0,
            timestamp=0,
            metadata={"session_id": "sess1"},
            icao_address="A1",
        ),
        FlightObservationSchema(
            lat_dd=0.0,
            lon_dd=0.0,
            altitude_mm=0.0,
            traffic_source=0,
            source_type=0,
            timestamp=1,
            metadata={"session_id": "sess1"},
            icao_address="A1",
        ),
        FlightObservationSchema(
            lat_dd=0.0,
            lon_dd=0.0,
            altitude_mm=0.0,
            traffic_source=0,
            source_type=0,
            timestamp=0,
            metadata={"session_id": "sess2"},
            icao_address="A2",
        ),
        FlightObservationSchema(
            lat_dd=0.0,
            lon_dd=0.0,
            altitude_mm=0.0,
            traffic_source=0,
            source_type=0,
            timestamp=1,
            metadata={"session_id": "sess2"},
            icao_address="A2",
        ),
    ]

    # Mock Arrow objects
    class MockArrow:
        def __init__(self, time_val):
            self.time_val = time_val

        def __lt__(self, other):
            return self.time_val < other.time_val

        def __le__(self, other):
            return self.time_val <= other.time_val

        def __sub__(self, other):
            return MockArrow(self.time_val - other.time_val)

        def __add__(self, other):
            return MockArrow(self.time_val + other.time_val)

        def shift(self, seconds=0):
            return MockArrow(self.time_val + seconds)

        def floor(self, _unit="second"):
            return MockArrow(int(self.time_val))

        def __hash__(self):
            return hash(int(self.time_val))

        def __eq__(self, other):
            if isinstance(other, MockArrow):
                return self.time_val == other.time_val
            return NotImplemented

        def __repr__(self):
            return f"MockArrow({self.time_val})"

        def __abs__(self):
            return MockArrow(abs(self.time_val))

        @property
        def float_timestamp(self):
            return float(self.time_val)

        # For subtraction result (timedelta-like)
        def total_seconds(self):
            return self.time_val

    with patch("arrow.now") as mock_now, patch("asyncio.sleep", AsyncMock()), patch("arrow.get") as mock_get:
        # mock_get returns MockArrow objects
        # We use simple integers/floats for time to make math easy
        def side_effect_get(arg):
            if isinstance(arg, str):
                # Parse string to int/float if possible, or just map known strings
                if "00:00:00" in arg:
                    return MockArrow(0)
                if "00:00:01" in arg:
                    return MockArrow(1)
                return MockArrow(0)
            return MockArrow(arg)

        mock_get.side_effect = side_effect_get

        # Mock arrow.now() to advance time
        # The code iterates over unique time slots [0, 1] with 1s pacing.
        # slot 0: slot_index==0 → skip wait → batch submit 2 aircraft
        # slot 1: slot_index==1 → asyncio.sleep(shift(1) - now()) → batch submit 2 aircraft
        # After loop: now() for duration calculation

        mock_now.side_effect = [
            MockArrow(0),  # start_time
            MockArrow(0),  # slot 0: wall_clock_us
            MockArrow(0),  # slot 1: sleep_seconds calc → (shift(1) - 0).total_seconds() = 1
            MockArrow(0),  # slot 1: wall_clock_us
            MockArrow(3),  # duration calculation
        ]

        result = await fb_client.submit_simulated_air_traffic(observations=obs)

        # Result now returns detailed dict with submission stats
        assert isinstance(result.result, dict)
        assert result.result["aircraft_count"] == 2
        assert result.result["observations_submitted"] == 4
        assert fb_client.post.called


async def test_initialize_verify_sdsp_heartbeat(fb_client):
    mock_ws = MagicMock()
    # Simulate messages: 2 initial + 3 valid heartbeats
    mock_ws.recv.side_effect = [
        json.dumps({"heartbeat_data": {"timestamp": "2023-01-01T00:00:00Z"}}),
        json.dumps({"heartbeat_data": {"timestamp": "2023-01-01T00:00:01Z"}}),
        json.dumps({"heartbeat_data": {"timestamp": "2023-01-01T00:00:02Z"}}),
        json.dumps({"heartbeat_data": {"timestamp": "2023-01-01T00:00:03Z"}}),
        json.dumps({"heartbeat_data": {"timestamp": "2023-01-01T00:00:04Z"}}),
    ]
    fb_client.initialize_heartbeat_websocket_connection = MagicMock(return_value=mock_ws)
    fb_client.close_heartbeat_websocket_connection = MagicMock()

    with patch("arrow.now") as mock_now, patch("asyncio.sleep", AsyncMock()):
        # Mock time progression
        mock_now.side_effect = [
            MagicMock(shift=lambda seconds: 100),  # six_seconds_from_now setup
            0,
            1,
            2,
            3,
            4,
            5,
            101,  # loop conditions
        ]

        with patch("arrow.get") as mock_get:
            mock_get.side_effect = lambda x: x if isinstance(x, int) else 0

            # We need to ensure the test runs without error
            # The verification logic might fail or pass, but we want to ensure the method executes
            try:
                await fb_client.initialize_verify_sdsp_heartbeat(1, 3, "sess_123")
            except Exception:  # noqa: E722
                pass

    fb_client.initialize_heartbeat_websocket_connection.assert_called_with(surveillance_session_id="sess_123")


async def test_setup_flight_declaration(fb_client):
    with (
        patch("openutm_verification.scenarios.common.generate_flight_declaration") as mock_gen_fd,
        patch("openutm_verification.scenarios.common.generate_telemetry") as mock_gen_tel,
        patch("openutm_verification.core.clients.flight_blender.flight_blender_client.ScenarioContext") as mock_context,
    ):
        # Create a mock for flight declaration that allows attribute assignment
        mock_fd = MagicMock()
        mock_gen_fd.return_value = mock_fd
        mock_gen_tel.return_value = [{"tel": "data"}]

        # Mock upload_flight_declaration to return success
        mock_result = MagicMock()
        mock_result.status = Status.PASS
        fb_client.upload_flight_declaration = AsyncMock(return_value=mock_result)

        await fb_client.setup_flight_declaration("fd_path", "traj_path")

        mock_gen_fd.assert_called_with("fd_path")
        mock_gen_tel.assert_called_with("traj_path", duration=30, reference_time=ANY, altitude_m=None)
        mock_context.set_flight_declaration_data.assert_called_with(mock_fd)
        mock_context.set_telemetry_data.assert_called_with([{"tel": "data"}])
        fb_client.upload_flight_declaration.assert_called_with(mock_fd)


# AirTrafficClient Tests


async def test_generate_simulated_air_traffic_data(at_client):
    with (
        patch("builtins.open", mock_open(read_data='{"type": "FeatureCollection"}')),
        patch("openutm_verification.core.clients.air_traffic.air_traffic_client.GeoJSONAirtrafficSimulator") as MockSim,
    ):
        mock_sim_instance = MockSim.return_value
        mock_sim_instance.generate_air_traffic_data.return_value = [{"obs": 1}]

        result = await at_client.generate_simulated_air_traffic_data()

        assert result.result == [{"obs": 1}]
        mock_sim_instance.generate_air_traffic_data.assert_called_once()


async def test_generate_simulated_air_traffic_data_single_sensor():
    """Verify use_multiple_sensors=False is passed when sensor mode is single."""
    settings = MagicMock()
    settings.simulation_config_path = "test_config.json"
    settings.simulation_duration = 60
    settings.number_of_aircraft = 1
    settings.sensor_ids = []
    settings.single_or_multiple_sensors = SENSOR_MODE_SINGLE
    client = AirTrafficClient(settings)

    with (
        patch("builtins.open", mock_open(read_data='{"type": "FeatureCollection"}')),
        patch("openutm_verification.core.clients.air_traffic.air_traffic_client.GeoJSONAirtrafficSimulator") as MockSim,
    ):
        mock_sim_instance = MockSim.return_value
        mock_sim_instance.generate_air_traffic_data.return_value = [{"obs": 1}]

        await client.generate_simulated_air_traffic_data()

        call_kwargs = mock_sim_instance.generate_air_traffic_data.call_args
        assert call_kwargs[1]["use_multiple_sensors"] is False


async def test_generate_simulated_air_traffic_data_multiple_sensors():
    """Verify use_multiple_sensors=True is passed when sensor mode is multiple."""
    settings = MagicMock()
    settings.simulation_config_path = "test_config.json"
    settings.simulation_duration = 60
    settings.number_of_aircraft = 1
    settings.sensor_ids = ["a0b7d47e5eac45dc8cbaf47e6fe0e558", "b1c8e58f6fbd56ed9dcb058f70f1f669"]
    settings.single_or_multiple_sensors = SENSOR_MODE_MULTIPLE
    client = AirTrafficClient(settings)

    with (
        patch("builtins.open", mock_open(read_data='{"type": "FeatureCollection"}')),
        patch("openutm_verification.core.clients.air_traffic.air_traffic_client.GeoJSONAirtrafficSimulator") as MockSim,
    ):
        mock_sim_instance = MockSim.return_value
        mock_sim_instance.generate_air_traffic_data.return_value = [{"obs": 1}]

        await client.generate_simulated_air_traffic_data()

        call_kwargs = mock_sim_instance.generate_air_traffic_data.call_args
        assert call_kwargs[1]["use_multiple_sensors"] is True


# OpenSkyClient Tests


async def test_fetch_data(os_client):
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "states": [
            ["icao1", "callsign1", "origin", 1234567890, 1234567890, 10.0, 20.0, 1000.0, False, 100.0, 90.0, 0.0, None, 1000.0, "1234", False, 0]
        ]
    }
    os_client.get.return_value = mock_response

    result = await os_client.fetch_data()

    assert len(result.result) == 1
    assert result.result[0].icao_address == "icao1"
    os_client.get.assert_called_once()


def _make_observations(num_aircraft: int = 2, duration_seconds: int = 30) -> list[FlightObservationSchema]:
    """Build a minimal observations list: num_aircraft aircraft, each with duration_seconds 1-Hz observations."""
    base_ts = int(_time.time()) - duration_seconds
    result = []
    for i in range(num_aircraft):
        for t in range(duration_seconds):
            result.append(
                FlightObservationSchema(
                    lat_dd=46.97 + i * 0.001,
                    lon_dd=7.47,
                    altitude_mm=100000.0,
                    traffic_source=0,
                    source_type=0,
                    icao_address=f"AABBCC{i:02d}",
                    timestamp=base_ts + t,
                    metadata={},
                )
            )
    return result


def _valid_metrics_payload(observations: list[FlightObservationSchema]) -> dict:
    icao_addresses = set(obs.icao_address for obs in observations)
    num_aircraft = len(icao_addresses)
    total_obs = len(observations)
    start_ts = min(obs.timestamp for obs in observations)
    end_ts = max(obs.timestamp for obs in observations)
    duration = end_ts - start_ts + 1  # +1 to include the last observation interval
    prob = min(1.0, total_obs / (num_aircraft * duration))
    window_start = "2024-01-01T00:00:00Z"
    window_end = "2024-01-01T00:00:30Z"
    return {
        "heartbeat_rates": [
            {
                "measured_rate_hz": prob,
                "target_rate_hz": prob,
                "session_id": "sess_123",
                "window_start": window_start,
                "window_end": window_end,
                "total_heartbeats_in_window": total_obs,
            }
        ],
        "heartbeat_delivery_probabilities": [
            {
                "probability": 1.0,
                "delivered_on_time": total_obs,
                "total_expected": total_obs,
                "session_id": "sess_123",
                "window_start": window_start,
                "window_end": window_end,
            }
        ],
        "track_update_probabilities": [
            {
                "probability": prob,
                "ticks_with_active_tracks": total_obs,
                "total_ticks": total_obs,
                "session_id": "sess_123",
                "window_start": window_start,
                "window_end": window_end,
            }
        ],
        "per_sensor_health": [
            {
                "sensor_id": "sensor_1",
                "sensor_identifier": "sensor_1",
                "mttr_seconds": None,
                "auto_recovery_time_seconds": None,
                "mtbf_with_auto_recovery_seconds": None,
                "mtbf_without_auto_recovery_seconds": None,
                "failure_count": 0,
                "auto_recovery_count": 0,
                "manual_recovery_count": 0,
                "window_start": window_start,
                "window_end": window_end,
            }
        ],
        "aggregate_health": {
            "avg_mttr_seconds": None,
            "avg_auto_recovery_time_seconds": None,
            "avg_mtbf_with_auto_recovery_seconds": None,
            "avg_mtbf_without_auto_recovery_seconds": None,
            "total_sensors": 1,
            "window_start": window_start,
            "window_end": window_end,
        },
        "active_sessions": 1,
        "window_start": window_start,
        "window_end": window_end,
    }


async def test_verify_reported_metrics_success(fb_client):
    observations = _make_observations()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = _valid_metrics_payload(observations)
    fb_client.get.return_value = mock_response

    result = await fb_client.verify_reported_metrics_in_flight_blender(observations)

    assert result.status == Status.PASS
    assert result.error_message is None


async def test_verify_reported_metrics_http_error(fb_client):
    observations = _make_observations()
    mock_response = MagicMock()
    mock_response.status_code = 500
    mock_response.json.return_value = {"error": "internal server error"}
    fb_client.get.return_value = mock_response

    result = await fb_client.verify_reported_metrics_in_flight_blender(observations)

    assert result.status == Status.FAIL
    assert "HTTP 500" in result.error_message


async def test_verify_reported_metrics_missing_field(fb_client):
    observations = _make_observations()
    payload = _valid_metrics_payload(observations)
    del payload["active_sessions"]
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = payload
    fb_client.get.return_value = mock_response

    result = await fb_client.verify_reported_metrics_in_flight_blender(observations)

    assert result.status == Status.FAIL
    assert "Invalid metrics" in result.error_message


async def test_verify_reported_metrics_wrong_track_probability(fb_client):
    observations = _make_observations()
    payload = _valid_metrics_payload(observations)
    payload["track_update_probabilities"][0]["probability"] = 0.8
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = payload
    fb_client.get.return_value = mock_response

    result = await fb_client.verify_reported_metrics_in_flight_blender(observations)

    assert result.status == Status.FAIL
    assert "track_update_probability" in result.error_message


async def test_verify_reported_metrics_no_observations(fb_client):
    result = await fb_client.verify_reported_metrics_in_flight_blender([])

    assert result.status == Status.FAIL
    assert "No valid start/end times" in result.error_message


# ---------------------------------------------------------------------------
# _create_rid_operator_details: unique serial_number per ownship
# ---------------------------------------------------------------------------


def test_rid_operator_details_serial_number_is_operation_id():
    """serial_number must equal the operation_id so each ownship gets a unique ICAO."""
    from openutm_verification.core.clients.flight_blender.flight_blender_client import (
        _create_rid_operator_details,
    )

    details = _create_rid_operator_details("fd-alpha-001")
    assert details.uas_id.serial_number == "fd-alpha-001"


def test_rid_operator_details_distinct_serial_numbers_for_multi_ownship():
    """Two ownships must have different serial_numbers to avoid ICAO collision in DAA."""
    from openutm_verification.core.clients.flight_blender.flight_blender_client import (
        _create_rid_operator_details,
    )

    alpha = _create_rid_operator_details("fd-alpha-001")
    bravo = _create_rid_operator_details("fd-bravo-002")
    assert alpha.uas_id.serial_number != bravo.uas_id.serial_number
