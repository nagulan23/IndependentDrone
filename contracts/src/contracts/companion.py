"""What the nodes on the drone's computer answer over HTTP (ports 8090 to 8094)."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from .gateway import Candidate


class _Report(BaseModel):
    """A node may say more than is read here."""
    model_config = ConfigDict(extra='allow')
    age_ms: int


class Measurement(_Report):
    detected: bool = False
    stable: bool = False
    estimated_height_meters: Optional[float] = None
    distance_meters: Optional[float] = None
    confidence: Optional[float] = None
    reason: Optional[str] = None


class Pad(_Report):
    detected: bool
    north_meters: Optional[float] = None
    east_meters: Optional[float] = None
    height_meters: Optional[float] = None


class Car(_Report):
    detected: bool
    stable: bool = False
    north_meters: Optional[float] = None
    east_meters: Optional[float] = None
    distance_meters: Optional[float] = None
    gimbal_pitch_degrees: Optional[float] = None
    gimbal_yaw_degrees: Optional[float] = None
    reason: Optional[str] = None


class Guard(_Report):
    """`state` is clear, blocked, or waiting for the lidar."""
    state: str
    nearest_meters: Optional[float] = None
    speed: Optional[float] = None
    stopping: bool = False
    blocked: Optional[dict] = None
    stop_distance_meters: Optional[float] = None


class SearchStatus(BaseModel):
    model_config = ConfigDict(extra='allow')
    state: Literal['idle', 'searching', 'finished', 'blocked', 'failed', 'stopped']
    reason: Optional[str] = None
    waypoint: Optional[int] = None
    waypoints: Optional[int] = None
    candidates: Optional[int] = None  # how many so far
    pictures: Optional[int] = None


class Candidates(BaseModel):
    candidates: list[Candidate]
