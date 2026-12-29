"""HTTP and WebSocket messages between the dashboard and the Mac backend. Names are as on the wire."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer

Look = Literal['down', 'forward', 'wiper']


class SearchArea(BaseModel):
    """Metres north and east of the start; south and west are negative."""
    north_min: float
    north_max: float
    east_min: float
    east_max: float


# Requests. A field left out, or null, takes the default.

class ConnectRequest(BaseModel):
    timeoutMs: Optional[float] = None


class TakeoffRequest(BaseModel):
    altitude: Optional[float] = None


class FlyToRequest(BaseModel):
    latitude: float
    longitude: float
    altitude: Optional[float] = None
    yaw: Optional[float] = None


class MeasureRequest(BaseModel):
    target: Optional[str] = None


class AskRequest(BaseModel):
    image: str  # base64 JPEG or PNG, with or without a data: prefix
    question: str
    box: bool = True


class SearchRequest(BaseModel):
    target: Optional[str] = None
    colour: Optional[str] = None
    area: Optional[SearchArea] = None
    altitude: Optional[float] = None
    look: Optional[str] = None
    pitch_deg: Optional[float] = None


class ConfirmRequest(BaseModel):
    id: int
    altitude: Optional[float] = None


class GimbalRequest(BaseModel):
    model_config = ConfigDict(strict=True)
    pitch: float
    yaw: float = 0


class HoverRequest(BaseModel):
    altitude: Optional[float] = None
    followSeconds: Optional[float] = None


class DispatchRequest(BaseModel):
    prompt: str


class VideoOffer(BaseModel):
    type: Literal['offer']
    sdp: str
    camera: Optional[str] = None


# Answers and messages.

class Error(BaseModel):
    error: str


class Health(BaseModel):
    status: Literal['ok'] = 'ok'
    service: str
    droneConnected: bool


class Telemetry(BaseModel):
    """While `connected` is false the other values are old."""
    latitude: float = 0
    longitude: float = 0
    relativeAltitudeMeters: float = 0
    batteryRemainingPercent: Optional[int] = None
    flightMode: str = 'UNKNOWN'
    isArmed: bool = False
    groundSpeedMetersPerSecond: float = 0
    headingDegrees: Optional[float] = None
    connected: bool = False


class Box(BaseModel):
    x: int
    y: int
    width: int
    height: int


class VisionAnswer(BaseModel):
    """`likelihood` is the chance of yes; `confidence` the chance of the answer given."""
    answer: Literal['yes', 'no', 'unsure']
    confidence: float
    likelihood: float


class AskAnswer(VisionAnswer):
    box: Optional[Box] = None
    model: str


class _LeavesOutNone(BaseModel):
    """Fields named in `_optional` are left out of the message when there is nothing to say."""
    _optional: tuple = ()

    @model_serializer(mode='wrap')
    def _leave_out(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        return {k: v for k, v in data.items() if v is not None or k not in self._optional}


class Judgement(VisionAnswer, _LeavesOutNone):
    _optional: tuple = ('error',)
    verdict: Literal['likely', 'possible', 'unlikely']
    error: Optional[str] = None


class Candidate(_LeavesOutNone):
    """Something a sweep found. `vision` is there once the vision model has looked at it, `views` and `size_m` once the drone
    has looked at it again from that many sides; its place is then that of the whole thing."""
    _optional: tuple = ('vision', 'views', 'size_m')
    id: int
    north_meters: float
    east_meters: float
    latitude: float
    longitude: float
    sightings: int
    frame: str
    crop: str
    vision: Optional[Judgement] = None
    views: Optional[int] = None
    size_m: Optional[float] = None


class StepResult(BaseModel):
    """What an endpoint that flies the drone answers; the other fields depend on `status`."""
    model_config = ConfigDict(extra='allow')
    status: str


class SearchResult(_LeavesOutNone):
    _optional: tuple = ('target',)
    status: Literal['SEARCH_FINISHED', 'SEARCH_BLOCKED', 'SEARCH_STOPPED']
    reason: Optional[str] = None
    target: Optional[str] = None
    colour: str
    look: Look
    candidates: list[Candidate]


class Action(BaseModel):
    """One step of a plan: a tool and its arguments."""
    tool: str
    args: dict[str, Any] = {}


class DispatchAnswer(BaseModel):
    success: bool
    message: str
    prompt: str
    actions: list[Action]
    results: list[Any]


MissionState = Literal['planning', 'running', 'done', 'failed', 'stopped']
StepState = Literal['waiting', 'running', 'done', 'failed', 'stopped']


class Step(Action):
    state: StepState = 'waiting'
    progress: Optional[dict[str, Any]] = None
    result: Any = None


class Mission(BaseModel):
    id: int
    prompt: str
    state: MissionState = 'planning'
    steps: list[Step] = []
    error: Optional[str] = None
    startedAt: int  # ms since 1970, as all times here
    endedAt: Optional[int] = None


class Search(BaseModel):
    """The last search; `state` is a phase, then the search's status, or failed or stopped."""
    missionId: int
    startedAt: int
    target: Optional[str] = None
    state: str
    candidates: list[dict[str, Any]] = []


class MissionSnapshot(BaseModel):
    mission: Optional[Mission] = None
    search: Optional[Search] = None


class Connected(BaseModel):
    type: Literal['CONNECTED'] = 'CONNECTED'
    message: str


class TelemetryUpdate(BaseModel):
    type: Literal['TELEMETRY_UPDATE'] = 'TELEMETRY_UPDATE'
    data: Telemetry
    timestamp: int


class MissionUpdate(BaseModel):
    type: Literal['MISSION_UPDATE'] = 'MISSION_UPDATE'
    data: MissionSnapshot
    timestamp: int


SocketMessage = Union[Connected, TelemetryUpdate, MissionUpdate]
