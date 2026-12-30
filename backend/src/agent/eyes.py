"""The skills that see: look, find, judge and known (CONTRACT.md, "Skills")."""
import asyncio
from io import BytesIO
import heapq

from contracts.agent import Check, DroneService, ModelClient, Photo, Seen, Sighting, TooDark, Verdict
import numpy as np
from PIL import Image, ImageDraw

from .check import fits, result, words
from .sight import measure, read_depth, Sightings, without_repeats
from .views import yes_or_no

DARK = 20            # mean brightness, of 255, below which nothing can be made out
GRID = 1000          # the model gives boxes on a 0 to 1000 grid over the picture
CROP_PX = 768        # the long side of the picture `judge` sends
CROP_MARGIN = .35    # of the thing's size, kept around it on each side

BOXES = {
    'type': 'object', 'required': ['objects'],
    'properties': {'objects': {'type': 'array', 'maxItems': 12, 'items': {
        'type': 'object', 'required': ['bbox_2d', 'label'],
        'properties': {'bbox_2d': {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 4, 'maxItems': 4},
                       'label': {'type': 'string', 'maxLength': 60}}}}},  # without a label it stops at the first
}
ANSWER = {
    'type': 'object', 'required': ['reason', 'answer'],
    'properties': {'reason': {'type': 'string', 'maxLength': 300}, 'answer': {'type': 'string', 'enum': ['yes', 'no', 'unsure']}},
}
OUTLINE = (255, 20, 147)  # pink: no thing of the scenes is that colour
OUTLINE_PX = 4
LOOK = {
    'type': 'object', 'required': ['name', 'colour', 'reason', 'answer'],
    'properties': {'name': {'type': 'string', 'maxLength': 60}, 'colour': {'type': 'string', 'maxLength': 40},
                   'reason': {'type': 'string', 'maxLength': 200}, 'answer': {'type': 'string', 'enum': ['yes', 'no', 'unsure']}},
}
# The model says what it sees before it says whether that is the thing asked for: it was fooled by the second when asked first.
LOOK_AT = ('This picture is part of a photo from a drone{size}. Look only at what is inside the pink outline, and answer in JSON: '
           '"name": what it is, in a few words, without guessing what it should be; "colour": its main colour; '
           '"reason": one short sentence; "answer": is it "{what}"? yes, no, or unsure if it cannot be told.')
FIND = ('Detect all instances of "{what}". Report bbox coordinates in JSON: '
        '{{"objects": [{{"bbox_2d": [x1, y1, x2, y2], "label": "short description"}}]}}. An empty list if there are none.')
JUDGE = ('{question}\nThis is part of a photo from a drone{facts}. Look closely; say only what the picture and the measurements show. '
         'First give the reason in one short sentence, then the answer: yes, no, or unsure if it cannot be told.')


def facts(s: Sighting):
    """What was measured, in words, for a model that never sees the depth image."""
    return f', cut out around "{s.label}"{measured(s)}'


def measured(s: Sighting):
    text = f'. Measured: {s.size_m:.1f} m across'
    if s.recess_m is not None:
        text += (f'; its middle is {s.recess_m:.1f} m farther away than its edge, so one can see into or through it'
                 if s.recess_m > .3 else '; its middle is not farther away than its edge, so it is closed or solid, not a hole')
    return text


class Turns:
    """The model answers one question at a time; of those waiting, the lowest priority number goes first, and of equal ones the first to ask.
    A find's check is 0 and a photo's boxes 1, so that a check is not held up by the photos that were taken after its find."""

    def __init__(self):
        self.busy, self.waiting, self.count = False, [], 0

    def __call__(self, priority: int = 1):
        return _Turn(self, priority)

    async def acquire(self, priority: int):
        if not self.busy and not self.waiting:
            self.busy = True
            return
        self.count += 1
        turn = asyncio.get_running_loop().create_future()
        heapq.heappush(self.waiting, (priority, self.count, turn))
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.release()  # the turn had been given already
            raise

    def release(self):
        while self.waiting:
            _, _, turn = heapq.heappop(self.waiting)
            if not turn.cancelled():
                turn.set_result(None)  # the model stays busy: it is this one's turn
                return
        self.busy = False


class _Turn:
    def __init__(self, turns: Turns, priority: int):
        self.turns, self.priority = turns, priority

    async def __aenter__(self):
        await self.turns.acquire(self.priority)

    async def __aexit__(self, *error):
        self.turns.release()


class Eyes:

    def __init__(self, drone: DroneService, model: ModelClient):
        self.drone, self.model = drone, model
        self.sightings = Sightings()
        self.model_turn = Turns()  # the model answers one question at a time, whoever asks
        self.looks, self.pictures, self.depths = {}, {}, {}  # by photo id
        self.compared = {}  # (what was asked for, what it was called): how the model compared them
        self.unmeasured = []  # (box, look) of what the last find saw but has no distance for, such as what is beyond the depth camera

    async def look(self) -> Photo:
        look = await self.drone.look()
        self.pictures[look.photo_id] = await self.drone.photo(look.photo_id)
        self.depths[look.photo_id] = read_depth(await self.drone.depth(look.photo_id))
        self.looks[look.photo_id] = look
        return Photo(id=look.photo_id, taken_at=look.taken_at, position=look.position, heading=look.heading, tilt=look.tilt,
                     width=look.width, height=look.height)

    async def find(self, what: str, photo: Photo | None = None) -> list[Sighting]:
        self.unmeasured = []
        photo = photo or await self.look()
        return self._place(what, photo, await self._boxes(what, photo))

    async def _boxes(self, what: str, photo: Photo) -> Seen:
        """What the model sees in a photo: the slow part of `find`, which needs no drone and changes nothing."""
        if np.asarray(Image.open(BytesIO(self.pictures[photo.id])).convert('L')).mean() < DARK:
            raise TooDark('the photo is too dark to see anything')
        async with self.model_turn(1):
            return await self.model.see(self.pictures[photo.id], FIND.format(what=what), BOXES)

    def _place(self, what: str, photo: Photo, seen: Seen) -> list[Sighting]:
        """What the boxes of `_boxes` are, where: measured with the photo's depth and merged with what was found before."""
        look = self.looks[photo.id]
        sure = {}
        for thing, likely in zip(seen.answer['objects'], seen.likelihoods):
            x1, y1, x2, y2 = (min(max(v, 0), GRID) / GRID for v in thing['bbox_2d'])
            box = (round(x1 * look.width), round(y1 * look.height), round(x2 * look.width), round(y2 * look.height))
            if box[2] - box[0] >= 4 and box[3] - box[1] >= 4:
                sure[box] = likely
        found = [(box, measure(look, self.depths[photo.id], box), sure[box]) for box in without_repeats(sure)]
        self.unmeasured = [(box, look) for box, measured, _ in found if not measured]
        return self.sightings.add(what, look, [f for f in found if f[1]])

    async def judge(self, question: str, about: Photo | Sighting) -> Verdict:
        yes_or_no(question)
        if isinstance(about, Photo):
            picture, measured = self.pictures[about.id], ''
        else:
            picture, measured = self._close_up(about), facts(about)
        async with self.model_turn(0):
            seen = await self.model.see(picture, JUDGE.format(question=question, facts=measured), ANSWER)
        return Verdict.model_validate(seen.answer)

    async def check(self, what: str, about: Sighting, seen: dict | None = None) -> Check:
        """What is inside the outline of this find, or of a measurement `seen` of it, and whether it is `what`: one look, and a short
        question about words when those do not settle it. See `check.judged` for how far the answer is trusted."""
        async with self.model_turn(0):
            return await self._looked_at(what, about, seen)

    async def _looked_at(self, what: str, about: Sighting, seen: dict | None) -> Check:
        said = (await self.model.see(self._close_up(about, seen, outline=True), LOOK_AT.format(what=what, size=measured(about)), LOOK)).answer
        meaning = ''
        if said['answer'] != 'unsure' and words(what) and not fits(what, said['name'], said['colour']):
            pair = what, f"{said['name']}, {said['colour']}".lower()
            if pair not in self.compared:
                self.compared[pair] = await self.model.compare(*pair)
            meaning = self.compared[pair]
        return result(what, said, meaning, about.size_m)

    def _close_up(self, s: Sighting, seen: dict | None = None, outline: bool = False):
        """The picture of a sighting that shows it best, or the one of a measurement `seen` of it."""
        shown = seen or self.sightings.best(s.id)  # the photo and the box of one measurement: a snapshot's own photo can be an older one than the box
        x1, y1, x2, y2 = shown['box']
        photo = Image.open(BytesIO(self.pictures[shown['photo']]))
        margin = max(CROP_MARGIN * max(x2 - x1, y2 - y1), 24)
        left, top = max(0, x1 - margin), max(0, y1 - margin)
        crop = photo.crop((left, top, min(photo.width, x2 + margin), min(photo.height, y2 + margin)))
        scale = CROP_PX / max(crop.size)
        crop = crop.resize([max(1, round(v * scale)) for v in crop.size], Image.LANCZOS)
        if outline:  # drawn after the resize, so that it keeps its thickness
            ImageDraw.Draw(crop).rectangle([(x1 - left) * scale, (y1 - top) * scale, (x2 - left) * scale, (y2 - top) * scale],
                                           outline=OUTLINE, width=OUTLINE_PX)
        out = BytesIO()
        crop.save(out, 'JPEG', quality=92)
        return out.getvalue()

    def known(self, what: str | None = None) -> list[Sighting]:
        return self.sightings.known(what)
