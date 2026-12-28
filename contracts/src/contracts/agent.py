"""The agent layer (designed; phases 12 to 17 build it): CONTRACT.md, "Agent layer", as code.

Positions are metres north and east of the takeoff point and height above it. Latitude and
longitude never appear here.
"""
from typing import Annotated, Any, Literal, NoReturn, Optional, Protocol, Union, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    """A field the other side does not know is an error, so the two cannot drift apart unseen."""
    model_config = ConfigDict(extra='forbid')


# --- What the skills work with ----------------------------------------------------------------

Bearing = Annotated[float, Field(ge=0, lt=360)]  # degrees, 0 is north, clockwise


class Point(Message):
    north: float
    east: float
    up: float


class Heading(Message):
    degrees: Bearing


class Tilt(Message):
    degrees: Annotated[float, Field(ge=-90, le=90)]  # negative looks below the horizon


class View(Message):
    """A place to fly to and what to look at from there."""
    point: Point
    aim: Point


class SeenFrom(Message):
    bearing: Bearing
    height: float


class Photo(Message):
    """The JPEG and the depth image stay with the skill runtime."""
    id: str
    taken_at: float  # seconds since 1970
    position: Point  # the camera's
    heading: Bearing
    tilt: float
    width: int
    height: int


class Sighting(Message):
    id: int
    label: str
    confidence: Annotated[float, Field(ge=0, le=1)]
    north: float
    east: float
    up: float
    size_m: float
    top_m: float
    photo: str  # the id of the photo it was seen in
    recess_m: Optional[float] = None  # how much further away its middle is than its edge
    cut_off: bool = False  # its box touches the edge of the picture
    seen_from: list[SeenFrom] = []


class Verdict(Message):
    answer: Literal['yes', 'no', 'unsure']
    reason: str


class Area(Message):
    outline: Annotated[list[Point], Field(min_length=3)]


class Reply(Message):
    """Both empty when the user did not answer."""
    text: Optional[str] = None
    choice: Union[Sighting, str, None] = None


# --- Limits -----------------------------------------------------------------------------------

class Limits(Message):
    """The limits file on the VM. Only the supervisor reads it; no program or model can change it."""
    height_min_m: float = 1.5
    height_max_m: float = 30
    home_radius_m: float = 80
    geofence: Annotated[list[tuple[float, float]], Field(min_length=3)]  # (north, east) corners
    speed_mps: float = 5
    speed_near_mps: float = 1
    near_m: float = 5
    obstacle_stop_m: float = 2
    battery_reserve_points: float = 25
    link_silence_s: float = 5
    mission_time_s: float = 900


class Budgets(Message):
    """What one program or mission may use up; set by the mission manager."""
    program_compute_s: float = 2
    program_memory_mb: int = 32
    skill_calls: int = 150
    skill_call_s: float = 90
    programs: int = 8
    photos: int = 60
    questions: int = 4
    flight_time_s: float = 900


class State(Message):
    battery_percent: float
    minutes_left: float
    position: Point
    limits: Limits


# --- Skills -----------------------------------------------------------------------------------

class SkillError(Exception):
    """A skill could not finish. A program that does not catch it hands control back to the model."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Blocked(SkillError):
    pass


class LimitReached(SkillError):
    pass


class TooDark(SkillError):
    pass


class Lost(SkillError):
    pass


Aim = Union[Point, Sighting, Heading, Tilt, tuple[float, float]]  # the pair is (heading, tilt)


@runtime_checkable
class Skills(Protocol):
    """What a program can call. `checkpoint` and `done` end the program."""

    def go_to(self, point: Point, face: Optional[Point] = None) -> None: ...
    def move(self, forward: float, right: float, up: float) -> None: ...
    def aim(self, target: Aim) -> None: ...
    def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None: ...
    def look(self) -> Photo: ...
    def find(self, what: str, photo: Optional[Photo] = None) -> list[Sighting]: ...
    def judge(self, question: str, about: Union[Photo, Sighting]) -> Verdict: ...
    def area(self, sighting: Sighting) -> Area: ...
    def sweep(self, area: Area, object_size: float) -> list[View]: ...
    def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]: ...
    def known(self, what: Optional[str] = None) -> list[Sighting]: ...
    def state(self) -> State: ...
    def tell_user(self, text: str) -> None: ...
    def ask_user(self, question: str, options: list[Union[Sighting, str]] = [], wait_s: int = 120) -> Reply: ...
    def checkpoint(self, why: str) -> NoReturn: ...
    def done(self, answer: str, evidence: list[Sighting], not_checked: list[Union[View, str]]) -> NoReturn: ...


# --- Events and messages to the user ----------------------------------------------------------

EventKind = Literal['found', 'not_found', 'blocked', 'battery_low', 'battery_return', 'surprise', 'user_message',
                    'limit_used', 'checkpoint', 'done', 'error']
AgentState = Literal['planning', 'rehearsing', 'flying', 'asking', 'redeciding', 'reporting', 'done', 'failed', 'stopped']


class Event(Message):
    at: int  # ms since 1970, like the times the dashboard already gets
    kind: EventKind
    note: str


class ProgramRun(Message):
    n: int
    state: Literal['running', 'done', 'failed', 'stopped']


class MissionRequest(Message):
    request: Annotated[str, Field(min_length=1)]


class MissionStarted(Message):
    id: int


class UserReply(Message):
    id: int
    text: str


class AgentMission(Message):
    """The body of AGENT_UPDATE."""
    id: int
    request: str
    state: AgentState
    description: str = ''
    programs: list[ProgramRun] = []
    events: list[Event] = []
    report: Optional[str] = None


class Option(Message):
    n: int
    label: str
    image: Optional[str] = None


class Question(Message):
    """The body of ASK."""
    id: int
    question: str
    options: list[Option] = []
    wait_s: int = 120


class AgentUpdate(Message):
    type: Literal['AGENT_UPDATE'] = 'AGENT_UPDATE'
    data: AgentMission
    timestamp: int


class Ask(Message):
    type: Literal['ASK'] = 'ASK'
    data: Question
    timestamp: int


@runtime_checkable
class MissionManager(Protocol):
    """What the gateway needs. `on_message` gets each AgentUpdate and Ask as it happens."""

    async def start(self, request: MissionRequest) -> MissionStarted: ...
    async def reply(self, reply: UserReply) -> None: ...
    async def stop(self, reason: str) -> None: ...


# --- Model ------------------------------------------------------------------------------------

class Decision(Message):
    description: str
    program: str


class Seen(Message):
    """What the model answered about a picture. `likelihoods` has one number for each object of the answer's list: how
    likely the model found it that there is one (more), from its token probabilities, not a number it wrote."""
    answer: dict[str, Any]
    likelihoods: list[Annotated[float, Field(ge=0, le=1)]] = []


@runtime_checkable
class ModelClient(Protocol):
    async def decide(self, summary: str) -> Decision: ...
    async def see(self, image: bytes, question: str, schema: dict[str, Any]) -> Seen: ...
    async def write(self, record: str) -> str: ...


# --- Drone service and supervisor -------------------------------------------------------------

class Fly(Message):
    point: Point
    face: Optional[Point] = None


class Move(Message):
    forward: float = 0
    right: float = 0
    up: float = 0


class AimAt(Message):
    """Null leaves that axis as it is."""
    heading: Optional[Bearing] = None
    tilt: Optional[float] = None


class Look(Message):
    """A photo and the camera's place when it was taken; the files are fetched by its id."""
    photo_id: str
    taken_at: float
    position: Point  # the camera's, not the drone's centre
    heading: Bearing
    tilt: float
    width: int
    height: int
    focal_px: float


class ServiceError(Message):
    error: Literal['Blocked', 'LimitReached', 'Lost']
    reason: str


class SupervisorState(Message):
    state: Literal['clear', 'blocked', 'returning']
    nearest_m: Optional[float] = None
    limits: Limits
    age_ms: int


@runtime_checkable
class DroneService(Protocol):
    """Raises Blocked, LimitReached or Lost; over HTTP that is a ServiceError."""

    async def fly(self, command: Fly) -> None: ...
    async def move(self, command: Move) -> None: ...
    async def aim(self, command: AimAt) -> None: ...
    async def look(self) -> Look: ...
    async def photo(self, photo_id: str) -> bytes: ...  # JPEG
    async def depth(self, photo_id: str) -> bytes: ...  # PNG, 16 bits, millimetres along the camera's axis, 0 is unknown
    async def state(self) -> State: ...


@runtime_checkable
class Supervisor(Protocol):
    async def allow(self, target: Point) -> Point: ...  # the target, trimmed; or raises
    async def state(self) -> SupervisorState: ...


# --- Test truth -------------------------------------------------------------------------------

class TrueThing(BaseModel):
    """Whatever else a world records about a thing (ripe, open, colour) is kept."""
    model_config = ConfigDict(extra='allow')
    label: str
    north: float
    east: float
    up: float = 0


class Truth(Message):
    """One world variant's true answer. Only the scorer reads it."""
    world: str
    variant: str
    objects: list[TrueThing] = []
    openings: list[TrueThing] = []
    cars: list[TrueThing] = []


ReportAnswer = Literal['yes', 'no', 'found', 'not found', 'partly', 'could not tell']
