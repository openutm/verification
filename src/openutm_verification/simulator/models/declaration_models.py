from __future__ import annotations

from enum import Enum
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pyproj import Geod
from shapely.geometry import Polygon, box

MINIMUM_DIAGONAL_LENGTH_M = 500  # Minimum bounding box diagonal in meters


class FlightDeclaration(BaseModel):
    """Final validated flight declaration model."""

    start_datetime: str
    end_datetime: str
    flight_declaration_geo_json: "FeatureCollection"
    is_priority_flight: bool = False
    min_altitude: float
    max_altitude: float
    model_config = ConfigDict(extra="allow")


class FlightBlenderOperationState(int, Enum):
    """Enumeration for FlightBlender operation state values."""

    NOT_SUBMITTED = 0
    ACCEPTED = 1
    ACTIVATED = 2
    NONCONFORMING = 3
    CONTINGENT = 4
    ENDED = 5
    WITHDRAWN = 6
    CANCELLED = 7
    REJECTED = 8


class TypeOfOperation(int, Enum):
    """Enumeration for type of operation values."""

    UNKNOWN = 0
    VISUAL_LINE_OF_SIGHT = 1
    BEYOND_VISUAL_LINE_OF_SIGHT = 2
    CREWED = 3


class FlightDeclarationViaOperationalIntent(BaseModel):
    """Final validated flight declaration model."""

    start_datetime: str
    end_datetime: str
    operational_intent_volume4ds: list[dict]
    exchange_type: str
    aircraft_id: str
    flight_id: str
    plan_id: str
    flight_state: FlightBlenderOperationState
    flight_approved: bool
    sequence_number: int
    version: str
    purpose: str
    expect_telemetry: bool
    originating_party: str
    contact_url: str
    type_of_operation: TypeOfOperation
    vehicle_id: str
    operator_id: str

    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=True)


class FeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature]

    model_config = ConfigDict(frozen=True)


class Feature(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: PolygonGeometry
    properties: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(frozen=True)


class PolygonGeometry(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[tuple[float, float]]]

    model_config = ConfigDict(frozen=True)


class FlightDeclarationBounds(BaseModel):
    """Validated bounding box (and optional flight parameters) for flight declarations."""

    min_x: float
    max_x: float
    min_y: float
    max_y: float
    min_altitude_m: float | None = None
    max_altitude_m: float | None = None
    time_offset_start_min: float | None = None
    time_offset_end_min: float | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True)

    _geod: ClassVar[Geod] = Geod(ellps="WGS84")

    @model_validator(mode="after")
    def _validate_bounds(self) -> FlightDeclarationBounds:
        if self.min_x >= self.max_x:
            raise ValueError("min_x must be less than max_x")
        if self.min_y >= self.max_y:
            raise ValueError("min_y must be less than max_y")
        if self.diagonal_length_m <= MINIMUM_DIAGONAL_LENGTH_M:
            raise ValueError(f"Bounding box diagonal must exceed {MINIMUM_DIAGONAL_LENGTH_M} meters.")
        if self.min_altitude_m is not None and self.max_altitude_m is not None and self.min_altitude_m > self.max_altitude_m:
            raise ValueError("min_altitude_m must not be greater than max_altitude_m")
        if self.time_offset_start_min is not None and self.time_offset_start_min < 0:
            raise ValueError("time_offset_start_min must not be negative")
        if self.time_offset_end_min is not None and self.time_offset_end_min < 0:
            raise ValueError("time_offset_end_min must not be negative")
        if self.time_offset_start_min is not None and self.time_offset_end_min is not None and self.time_offset_end_min <= self.time_offset_start_min:
            raise ValueError("time_offset_end_min must be greater than time_offset_start_min")
        return self

    @property
    def polygon(self) -> Polygon:
        return box(self.min_x, self.min_y, self.max_x, self.max_y)

    @property
    def diagonal_length_m(self) -> float:
        return self._geod.inv(self.min_x, self.min_y, self.max_x, self.max_y)[2]


class BaseUpdates(BaseModel):
    """Model for base updates in flight declaration generation."""

    start_datetime: str
    end_datetime: str
    flight_declaration_geo_json: "FeatureCollection"
    min_altitude: float
    max_altitude: float


class BaseUpdatesViaOperationalIntent(BaseModel):
    """Model for base updates in flight declaration generation."""

    start_datetime: str
    end_datetime: str
    operational_intent_volume4ds: list[dict[Any, Any]]

    model_config = ConfigDict(arbitrary_types_allowed=True)


class FlightDeclarationOverrides(BaseModel):
    """Model for overrides in flight declaration generation."""

    flight_id: str = "FL123"
    operator_id: str = "OP456"
    # TODO: verify if these fields are needed
    # departure_time: str = "2024-01-01T10:00:00Z"
    # arrival_time: str = "2024-01-01T10:30:00Z"
    # origin: str = "POINT(1.0 2.0)"
    # destination: str = "POINT(3.0 4.0)"

    model_config = ConfigDict(extra="allow")


class FlightDeclarationViaOperationalIntentOverrides(BaseModel):
    """Model for overrides in flight declaration generation."""

    flight_id: str = "FL123"
    operator_id: str = "OP456"
    # TODO: verify if these fields are needed
    # departure_time: str = "2024-01-01T10:00:00Z"
    # arrival_time: str = "2024-01-01T10:30:00Z"
    # origin: str = "POINT(1.0 2.0)"
    # destination: str = "POINT(3.0 4.0)"

    model_config = ConfigDict(extra="allow")
