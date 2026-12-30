"""The agent layer (designed; phases 12 to 17 build it): CONTRACT.md, "Agent layer", as code.

Positions are metres north and east of the takeoff point and height above it. Latitude and
longitude never appear here.
"""
from typing import Annotated, Any, Literal, NoReturn, Optional, Protocol, Union, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    top_m: float  # the level of its top above the start
    height_m: float = -1  # how tall it stands: above the ground at its foot; `top_m` when that ground was not seen (-1 asks for that)
    photo: str  # the id of the photo it was seen in
    recess_m: Optional[float] = None  # how much further away its middle is than its edge
    cut_off: bool = False  # its box touches the edge of the picture
    seen_from: list[SeenFrom] = []

    @model_validator(mode='after')
    def _height_is_known(self):
        if self.height_m < 0:
            self.height_m = max(self.top_m, 0.0)
        return self


class Verdict(Message):
    answer: Literal['yes', 'no', 'unsure']
    reason: str


class Check(Message):
    """One close look at a find, asked inside an outline. `verdict` is 'clear' when the model's yes and its own words for the thing both
    fit what was asked for, 'no' when neither does, and 'maybe' otherwise: look again."""
    verdict: Literal['clear', 'maybe', 'no']
    name: str  # what the model says is inside the outline, in its own words
    colour: str
    answer: Literal['yes', 'no', 'unsure']
    reason: str


class Search(Message):
    """What `search` found and why it ended. `things` has the confirmed find first when it ended early."""
    things: list[Sighting]
    unsure: list[Sighting] = []  # finds that stayed a maybe after a closer look: kept, but not an answer
    stopped: Literal['finished', 'early', 'home']  # every view was visited; stopped at a clear match (or "That's it"); the user said come home
    left: int  # views not visited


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
    skill_call_s: float = 240
    programs: int = 8
    photos: int = 60
    questions: int = 4
    flight_time_s: float = 900


class State(Message):
    battery_percent: float
    minutes_left: float
    flying: bool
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

    def take_off(self, height: float) -> None:
        """Leave the ground and climb to `height` metres. Nothing else flies before it."""

    def land(self) -> None:
        """Come down and land where the drone is now. Nothing happens on the ground."""

    def go_to(self, point: Point, face: Optional[Point] = None) -> None:
        """Fly to a point, round what is in the way. With `face`, end with the camera aimed at that place."""

    def move(self, forward: float, right: float, up: float) -> None:
        """A short move in metres from here, relative to where the drone faces."""

    def aim(self, target: Aim) -> None:
        """Turn the drone and tilt the camera towards a target, without flying."""

    def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None:
        """Fly to `distance` metres from a sighting, on its side `bearing` (degrees), `height` metres up, and aim at it."""

    def look(self) -> Photo:
        """Take a photo with what the camera is aimed at."""

    def find(self, what: str, photo: Optional[Photo] = None) -> list[Sighting]:
        """Everything of that description in the photo, or in a new one taken from here; often empty."""

    def look_around(self, what: str, tilt: float = -15) -> list[Sighting]:
        """Turn all the way round on the spot, looking in eight directions, and give everything of that description found, each thing
        once. `tilt` is how far below the horizon the camera looks. Call known(what) after it to have what was found looked at again from several sides."""

    def search(self, what: str, until: Literal['all', 'first', 'mine'] = 'all', views: Optional[list[View]] = None) -> Search:
        """Look for things of that description through `views` (the eight directions on the spot when None), judging each photo while
        the drone moves on. `until` is what counts as done: 'all' looks through every view, for a count or for everything (what is found is
        not yet checked: known(what) does that); 'first' stops at the first thing that is clearly it, for a request for any one; 'mine' is for
        one particular thing, such as the user's own: at a clear match the drone hovers and asks "is this the one?", and goes on from the
        views not yet visited when told to keep looking. A thing that might be it gets a closer look first. `stopped` says why it ended."""

    def judge(self, question: str, about: Union[Photo, Sighting]) -> Verdict:
        """Look closely at a photo or a sighting to answer one yes-or-no question about how it looks."""

    def area(self, sighting: Union[Sighting, Area]) -> Area:
        """The outline on the ground of something large that was found, such as a lawn."""

    def rectangle(self, north_south: str, east_west: str) -> Area:
        """An area from the user's own words, such as rectangle("30 to 10 m south", "5 m west to 12 m east")."""

    def sweep(self, area: Union[Area, Sighting], object_size: float, height: Optional[float] = None) -> list[View]:
        """Views straight down that cover an area, low enough to see an object of that size in metres, or from `height` if
        the user named one. Fly them as they are: lower ones leave gaps."""

    def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
        """`count` views around a target at each of the heights, `distance` metres from it."""

    def known(self, what: Optional[str] = None) -> list[Sighting]:
        """Everything found so far in this mission, each thing once."""

    def distance(self, a: Union[Point, Sighting], b: Union[Point, Sighting]) -> float:
        """The distance in metres along the ground between two places or things, ignoring their heights. Use it, do not work it out."""

    def state(self) -> State:
        """Battery, minutes left, whether it is flying, and where the drone is."""

    def tell_user(self, text: str) -> None:
        """Say something to the user without waiting."""

    def ask_user(self, question: str, options: list[Union[Sighting, str]] = [], wait_s: int = 120) -> Reply:
        """Ask the user and wait. `choice` is the option they picked; both fields are None when nobody answered."""

    def checkpoint(self, why: str) -> NoReturn:
        """End this program, so that a new one can be written with what is known now."""

    def done(self, answer: str, evidence: Union[list[Union[Sighting, Photo, None]], Sighting, Photo, None] = [],
             not_checked: list[Union[View, str]] = []) -> NoReturn:
        """End the mission with the answer to the user, what shows it, and what could not be checked."""


# --- Events and messages to the user ----------------------------------------------------------

EventKind = Literal['found', 'not_found', 'blocked', 'battery_low', 'battery_return', 'surprise', 'user_message',
                    'limit_used', 'checkpoint', 'done', 'error',
                    'told', 'asked', 'answered']  # the last three only for the mission's log, not reasons to plan again
AgentState = Literal['planning', 'rehearsing', 'flying', 'asking', 'redeciding', 'reporting', 'done', 'failed', 'stopped']

# The last two are for requests that ask for no answer, such as "climb to 8 m".
ReportAnswer = Literal['yes', 'no', 'found', 'not found', 'partly', 'could not tell', 'done', 'not done']


class Event(Message):
    at: int  # ms since 1970, like the times the dashboard already gets
    kind: EventKind
    note: str


class Findings(Message):
    """What a program gave to `done`."""
    answer: str
    evidence: list[Union[Sighting, Photo]] = []
    not_checked: list[Union[View, str]] = []


class Call(Message):
    """One skill call of a program."""
    skill: str
    args: dict[str, Any] = {}


class ProgramResult(Message):
    """How a program ended or paused. With `saved` it is paused and can go on from there, also in another process."""
    event: Event
    findings: Optional[Findings] = None  # after `done`
    calls: list[Call] = []
    saved: Optional[str] = None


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


class Picture(Message):
    label: str
    image: str  # a path on the gateway


class AgentMission(Message):
    """The body of AGENT_UPDATE. `request` is the latest: a new command given during the mission replaces it."""
    id: int
    request: str
    state: AgentState
    description: str = ''
    doing: str = ''  # what the drone is at now, in words
    programs: list[ProgramRun] = []
    events: list[Event] = []
    report: Optional[str] = None  # its first line is a ReportAnswer
    pictures: list[Picture] = []  # what shows the report's answer
    started_at: int = 0  # ms since 1970
    ended_at: Optional[int] = None


class MissionReport(Message):
    """GET /api/agent/missions/<id>/report."""
    id: int
    request: str
    state: AgentState
    answer: ReportAnswer
    text: str
    pictures: list[Picture] = []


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
    async def decide(self, summary: str, attempt: int = 0) -> Decision: ...  # attempt: how many were refused before
    async def see(self, image: bytes, question: str, schema: dict[str, Any]) -> Seen: ...
    async def compare(self, wanted: str, seen: str) -> Literal['same', 'could be', 'different']: ...
    # whether a thing described as `seen` is what is looked for
    async def write(self, record: str) -> str: ...
    async def choose(self, question: str, options: list[str], text: str) -> Union[int, Literal['new', 'unclear']]: ...
    # which option the user's words mean, from 1; or that they are a new command, or neither


# --- Drone service and supervisor -------------------------------------------------------------

class TakeOff(Message):
    up: float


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


class Scan(Message):
    """All round the drone, by its lidar: `rows` rings from `lowest` degrees up in steps of `row_step`, each of `columns`
    distances from `first` degrees (positive is right of the nose) in steps of `column_step`, all as the drone leans."""
    position: Point  # the lidar's
    attitude: tuple[float, float, float, float]  # from forward, right, down to north, east, down: w, x, y, z
    turning: float = 0  # degrees a second; while it turns fast the directions are off
    rows: int
    columns: int
    lowest: float
    row_step: float
    first: float
    column_step: float
    ranges_cm: list[int]  # ring by ring; 0 is nothing within 30 m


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

    async def take_off(self, command: TakeOff) -> None: ...
    async def land(self) -> None: ...
    async def fly(self, command: Fly) -> None: ...
    async def move(self, command: Move) -> None: ...
    async def aim(self, command: AimAt) -> None: ...
    async def look(self) -> Look: ...
    async def photo(self, photo_id: str) -> bytes: ...  # JPEG
    async def depth(self, photo_id: str) -> bytes: ...  # PNG, 16 bits, millimetres along the camera's axis, 0 is unknown
    async def scan(self) -> Scan: ...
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
