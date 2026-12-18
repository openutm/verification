from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import arrow
from loguru import logger
from shapely.geometry import Polygon
from uas_standards.astm.f3548.v21.api import (
    Altitude,
    LatLngPoint,
    Time,
    Volume3D,
    Volume4D,
)
from uas_standards.astm.f3548.v21.api import Polygon as ASTMPolygon

from openutm_verification.simulator.models.declaration_models import (
    BaseUpdates,
    BaseUpdatesViaOperationalIntent,
    Feature,
    FeatureCollection,
    FlightDeclaration,
    FlightDeclarationBounds,
    FlightDeclarationOverrides,
    FlightDeclarationViaOperationalIntent,
    FlightDeclarationViaOperationalIntentOverrides,
    PolygonGeometry,
)
from openutm_verification.utils.paths import relative_path

START_TIME_OFFSET_S = 5  # Seconds from now for flight start
END_TIME_OFFSET_S = 4 * 60  # Seconds from now for flight end

MIN_ALTITUDE_M = 0
MAX_ALTITUDE_M = 120

DEFAULT_MIN_ALTITUDE_M = 50  # Fallback min altitude when not specified by config or template
DEFAULT_MAX_ALTITUDE_M = 120  # Fallback max altitude when not specified by config or template

DEFAULT_TEMPLATE_PATH: Final[Path] = Path(__file__).resolve().parent.parent / "assets" / "simulator_templates" / "flight_declaration_template.json"
OPERATIONAL_INTENT_TEMPLATE_PATH: Final[Path] = (
    Path(__file__).resolve().parent.parent / "assets" / "simulator_templates" / "flight_declaration_via_operational_intent_template.json"
)
BOUNDS_FILE_PATH: Final[Path] = Path(__file__).resolve().parents[3] / "config" / "bern" / "flight_declaration.json"


class FlightDeclarationGenerator:
    """Simplified generator for flight declarations."""

    def __init__(
        self,
        *,
        template_path: Path = DEFAULT_TEMPLATE_PATH,
        operational_intent_template_path: Path = OPERATIONAL_INTENT_TEMPLATE_PATH,
        bounds_path: Path = BOUNDS_FILE_PATH,
    ):
        self.bounds = self._load_bounds(bounds_path)
        self.template = self._load_template(template_path)
        self.flight_declaration_via_operational_intent_template = self._load_flight_declaration_via_operational_intent_template(
            operational_intent_template_path
        )

    @staticmethod
    def _validate_flight_declaration_via_operational_intent_template_path(
        operational_intent_template_path: Path,
    ) -> Path:
        if not operational_intent_template_path.is_file():
            raise FileNotFoundError(f"Operational Intent Template not found: {operational_intent_template_path}")
        return operational_intent_template_path

    @staticmethod
    def _validate_template_path(template_path: Path) -> Path:
        if not template_path.is_file():
            raise FileNotFoundError(f"Template not found: {template_path}")
        return template_path

    def _load_flight_declaration_via_operational_intent_template(self, template_path: Path) -> dict[str, Any]:
        """Load template as raw dict."""
        path = self._validate_flight_declaration_via_operational_intent_template_path(template_path)
        logger.debug(f"Loading flight declaration template from {relative_path(path)}")
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _load_template(self, template_path: Path) -> dict[str, Any]:
        """Load template as raw dict."""
        path = self._validate_template_path(template_path)
        logger.debug(f"Loading flight declaration template from {relative_path(path)}")
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _load_bounds(self, bounds_path: Path) -> FlightDeclarationBounds:
        """Load bounds from sample file."""
        logger.debug(f"Loading flight declaration bounds from {relative_path(bounds_path)}")
        with bounds_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return FlightDeclarationBounds(
            min_x=data["minx"],
            max_x=data["maxx"],
            min_y=data["miny"],
            max_y=data["maxy"],
            min_altitude_m=data.get("min_altitude_m"),
            max_altitude_m=data.get("max_altitude_m"),
            time_offset_start_min=data.get("time_offset_start_min"),
            time_offset_end_min=data.get("time_offset_end_min"),
        )

    def _resolve_time_offsets_s(self) -> tuple[float, float]:
        """Resolve flight start/end offsets in seconds.

        Precedence per field: bounds/config file ``time_offset_*_min`` > template
        ``time_offset_*_min`` > module defaults (``START_TIME_OFFSET_S`` /
        ``END_TIME_OFFSET_S``).
        """
        start_offset_min = self.bounds.time_offset_start_min
        if start_offset_min is None:
            start_offset_min = self.template.get("time_offset_start_min")
        end_offset_min = self.bounds.time_offset_end_min
        if end_offset_min is None:
            end_offset_min = self.template.get("time_offset_end_min")

        start_offset_s = START_TIME_OFFSET_S if start_offset_min is None else float(start_offset_min) * 60
        end_offset_s = END_TIME_OFFSET_S if end_offset_min is None else float(end_offset_min) * 60

        if end_offset_s <= start_offset_s:
            raise ValueError(f"Flight declaration end time offset ({end_offset_s}s) must be greater than start time offset ({start_offset_s}s)")
        logger.debug(f"Resolved flight declaration time offsets: start={start_offset_s}s, end={end_offset_s}s")
        return start_offset_s, end_offset_s

    def _resolve_altitudes_m(self) -> tuple[float, float]:
        """Resolve min/max altitude in meters, preferring the bounds/config file over the template."""
        min_altitude_m = self.bounds.min_altitude_m
        if min_altitude_m is None:
            min_altitude_m = self.template.get("min_altitude_m", DEFAULT_MIN_ALTITUDE_M)
        max_altitude_m = self.bounds.max_altitude_m
        if max_altitude_m is None:
            max_altitude_m = self.template.get("max_altitude_m", DEFAULT_MAX_ALTITUDE_M)
        return float(min_altitude_m), float(max_altitude_m)

    @staticmethod
    def _normalize_coordinates(polygon: Polygon) -> list[list[tuple[float, float]]]:
        coords = [[(float(x), float(y)) for x, y in polygon.exterior.coords]]
        for interior in polygon.interiors:
            coords.append([(float(x), float(y)) for x, y in interior.coords])
        return coords

    def _build_geojson_bbox(self, bbox: Polygon, min_altitude: float = MIN_ALTITUDE_M, max_altitude: float = MAX_ALTITUDE_M) -> FeatureCollection:
        coordinates = self._normalize_coordinates(bbox)
        geometry = PolygonGeometry(coordinates=coordinates)
        # TODO: verify if this should be somewhere else
        # Add required properties for Flight Blender API
        properties = {
            "min_altitude": {"meters": min_altitude, "datum": "w84"},
            "max_altitude": {"meters": max_altitude, "datum": "w84"},
        }
        feature = Feature(geometry=geometry, properties=properties)
        return FeatureCollection(features=[feature])

    def generate(self) -> FlightDeclaration:
        """Generate validated flight declaration as pydantic model."""
        bbox = self.bounds.polygon
        logger.info(f"Diagonal: {self.bounds.diagonal_length_m:.2f} m")

        # Check if there is a time offset specified in the config file or template
        start_time_offset_s, end_time_offset_s = self._resolve_time_offsets_s()
        now = arrow.utcnow()

        # Check if there is a altitude offset specified in the config file or template
        min_altitude_m, max_altitude_m = self._resolve_altitudes_m()

        base_updates = BaseUpdates(
            start_datetime=now.shift(seconds=start_time_offset_s).isoformat(),
            end_datetime=now.shift(seconds=end_time_offset_s).isoformat(),
            flight_declaration_geo_json=self._build_geojson_bbox(bbox=bbox, min_altitude=min_altitude_m, max_altitude=max_altitude_m),
            min_altitude=min_altitude_m,
            max_altitude=max_altitude_m,
        )

        final_payload = self.template.copy()
        final_payload.update(base_updates.model_dump())
        final_payload.update(FlightDeclarationOverrides().model_dump())

        # Validate and return as FlightDeclaration model
        return FlightDeclaration.model_validate(final_payload)

    def _build_volume4d_operational_intent(
        self,
        bbox: Polygon,
        start_time_offset_s: float = START_TIME_OFFSET_S,
        end_time_offset_s: float = END_TIME_OFFSET_S,
    ) -> list[dict[str, Any]]:
        coordinates = self._normalize_coordinates(bbox)
        geometry = PolygonGeometry(coordinates=coordinates)
        all_vertices = []
        WGS84_OFFSET = 200  # between the WGS1984 ellipsoid and terrain surface
        for polygon in geometry.coordinates:
            for lat_lng in polygon:
                all_vertices.append(LatLngPoint(lat=lat_lng[1], lng=lat_lng[0]))
        polygon = ASTMPolygon(vertices=all_vertices)
        volume3d = Volume3D(
            outline_polygon=polygon,
            altitude_lower=Altitude(value=WGS84_OFFSET + 50, reference="w84", units="m"),
            altitude_upper=Altitude(value=WGS84_OFFSET + 120, reference="w84", units="m"),
        )
        start_time = Time(
            value=arrow.utcnow().shift(seconds=start_time_offset_s).timestamp(),
            format="RFC3339",
        )
        end_time = Time(
            value=arrow.utcnow().shift(seconds=end_time_offset_s).timestamp(),
            format="RFC3339",
        )
        volume4d = Volume4D(volume=volume3d, time_start=start_time, time_end=end_time)

        return [json.loads(json.dumps(volume4d))]

    def generate_via_operational_intent(self) -> FlightDeclarationViaOperationalIntent:
        """Generate validated flight declaration via operational intent as pydantic model."""
        bbox = self.bounds.polygon
        logger.info(f"Diagonal: {self.bounds.diagonal_length_m:.2f} m")
        start_time_offset_s, end_time_offset_s = self._resolve_time_offsets_s()
        _volume4ds = self._build_volume4d_operational_intent(bbox, start_time_offset_s=start_time_offset_s, end_time_offset_s=end_time_offset_s)
        now = arrow.utcnow()

        base_updates = BaseUpdatesViaOperationalIntent(
            start_datetime=now.shift(seconds=start_time_offset_s).isoformat(),
            end_datetime=now.shift(seconds=end_time_offset_s).isoformat(),
            operational_intent_volume4ds=_volume4ds,
        )

        final_payload = self.flight_declaration_via_operational_intent_template.copy()
        final_payload.update(base_updates.model_dump())
        final_payload.update(FlightDeclarationViaOperationalIntentOverrides().model_dump())

        return FlightDeclarationViaOperationalIntent.model_validate(final_payload)

    def get_flight_declaration_model(self) -> FlightDeclaration:
        """Helper function to get output as FlightDeclaration model."""
        return self.generate()

    def get_flight_declaration_dict(self) -> dict[str, Any]:
        """Helper function to get output as dictionary."""
        return self.generate().model_dump(mode="json")


if __name__ == "__main__":
    generator = FlightDeclarationGenerator(template_path=DEFAULT_TEMPLATE_PATH, bounds_path=BOUNDS_FILE_PATH)
    sample = generator.generate()
    print(json.dumps(sample.model_dump(), indent=2))
