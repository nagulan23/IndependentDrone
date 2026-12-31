"""The model that plans and sees (CONTRACT.md, "Model interface"): a local one from Ollama, or one in the cloud."""
import base64
import json
import math
import os
import re
import time

from contracts.agent import Decision, Seen
from gateway import cloud
from gateway.ollama import chat, held_gb, unload
import httpx

from .answers import CHOOSE, CHOOSE_SCHEMA, COMPARE, COMPARE_SCHEMA, compared, meant
from .report import WRITE
from .writing import instructions, read_answer

# Enough for a photo (about 900 tokens), the question and the answer. The 4B takes 4.3 GB with it and 7.2 GB with 8192,
# which made the Mac swap until the VM froze.
CONTEXT = 4096
PROGRAM_TOKENS = 750
AGAIN = .7  # the temperature after a refused program; Qwen's model card gives it for answers without thinking
# Ollama's MLX runner keeps the state of earlier prompts: 25 programs took it from 4 to 12 GB, on a Mac of 16 GB that also
# runs the VM. Above this it is unloaded after an answer, and the next call loads it again (about 4 s).
MOST_GB = 6.5
CLOUD_PROGRAM_TOKENS = 1500  # no small context to share there
# The local model was trained to give boxes this way; others have to be told.
GRID_NOTE = ('\nbbox_2d is [x1, y1, x2, y2]: x from the left and y from the top, as whole numbers from 0 to 1000, where 1000 is the '
             'full width or the full height of the picture.')
# Google's models were trained on another name and order, and mix the two up when asked for ours.
GOOGLES = re.compile(r'\b(gemini|gemma)', re.I)
GOOGLE_NOTE = '\nbox_2d is [ymin, xmin, ymax, xmax], as whole numbers from 0 to 1000.'
JSON_NOTE = '\nAnswer only with JSON that matches this schema: {schema}'
CLOUD_LIKELIHOOD = .9  # of each box: these providers give no token probabilities, so all boxes count the same


def agent_model():
    return os.environ.get('AGENT_MODEL') or 'qwen3.5:4b'


def bare_json(text):
    """Some models put ``` around it."""
    found = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    return found[1] if found else text


def in_googles_words(text):
    return text.replace('[x1, y1, x2, y2]', '[ymin, xmin, ymax, xmax]').replace('bbox_2d', 'box_2d')


def from_googles_words(answer):
    """The answer with its boxes as ours: the name, and x before y."""
    for thing in answer.get('objects') or [] if isinstance(answer, dict) else []:
        if isinstance(thing, dict) and isinstance(box := thing.pop('box_2d', None), list) and len(box) == 4:
            thing['bbox_2d'] = [box[1], box[0], box[3], box[2]]
    return answer


def check(answer, schema):
    """The parts of a schema that the callers count on: the names, the boxes of four numbers and the allowed words."""
    if not isinstance(answer, dict) or any(name not in answer for name in schema['required']):
        raise ValueError(f'not an object with {", ".join(schema["required"])}')
    for thing in answer.get('objects', []):
        box = thing.get('bbox_2d') if isinstance(thing, dict) else None
        if not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (int, float)) for v in box):
            raise ValueError('a box is not four numbers')
    for name, rule in schema['properties'].items():
        if 'enum' in rule and answer[name] not in rule['enum']:
            raise ValueError(f'{name} is none of {", ".join(rule["enum"])}')


def likelihoods(logprobs):
    """For each object in the answer's list: the chance of one more against the end of the list, where it began."""
    out, depth = [], 0
    for token in logprobs or []:
        if depth and '{' in token['token']:
            tops = [(t['token'], math.exp(t['logprob'])) for t in token.get('top_logprobs') or []]
            more, end = sum(p for t, p in tops if '{' in t), sum(p for t, p in tops if ']' in t and '{' not in t)
            out.append(round(more / (more + end), 4) if more + end else 0.0)
        depth += '{' in token['token']
    return out


class LocalModel:
    """`name` does everything; without one, AGENT_VISION_MODEL sees and AGENT_MODEL does the rest (and sees, when only it is set)."""

    def __init__(self, name=None):
        self.name = name or agent_model()
        self.eyes = name or os.environ.get('AGENT_VISION_MODEL') or self.name
        self.seconds = []  # how long each call took, without waiting for a free plan's limit

    async def _stay_small(self, name):
        try:
            if await held_gb(name) > MOST_GB:
                await unload(name)
        except (httpx.HTTPError, ValueError):
            pass  # the answer is there; the next call says if Ollama is gone

    async def _chat(self, name, prompt, *, seed=1, logprobs=False, **options):
        began, waited = time.monotonic(), len(cloud.waits)
        if cloud.is_cloud(name):
            text, found = await cloud.chat(name, prompt, **options), None
        else:
            text, found = await chat(name, prompt, think=False, context=CONTEXT, seed=seed, logprobs=logprobs, **options)
        self.seconds.append(time.monotonic() - began - sum(wait for *_, wait in cloud.waits[waited:]))
        if not cloud.is_cloud(name):
            await self._stay_small(name)
        return text, found

    async def warm(self) -> None:
        """Loads the local model that sees, so that the first photo of a flight is not judged by a model that is still loading (which once
        took the Mac so long that the drone lost contact and went home). Nothing for a cloud model; any failure is the next call's to report."""
        if cloud.is_cloud(self.eyes):
            return
        try:
            await self._chat(self.eyes, 'ok', max_tokens=1)
        except Exception:
            pass

    async def decide(self, summary: str, attempt: int = 0) -> Decision:
        """A program for a request, with the words that go with it. The first is the likeliest; after a refused one it is
        drawn with some chance, or the same mistake comes back word for word. Raises ValueError when the answer has no program."""
        text, _ = await self._chat(self.name, summary, system=instructions(summary), temperature=AGAIN if attempt else 0, seed=1 + attempt,
                                   max_tokens=CLOUD_PROGRAM_TOKENS if cloud.is_cloud(self.name) else PROGRAM_TOKENS)
        return read_answer(text)

    async def see(self, image: bytes, question: str, schema: dict) -> Seen:
        """One picture and one question; the answer is JSON that matches the schema."""
        far, boxes, wanted = cloud.is_cloud(self.eyes), 'objects' in schema['properties'], schema
        google = far and boxes and bool(GOOGLES.search(self.eyes.partition('/')[2]))
        if google:
            question, wanted = in_googles_words(question) + GOOGLE_NOTE, json.loads(in_googles_words(json.dumps(schema)))
        elif far and boxes:
            question += GRID_NOTE
        if far:
            question += JSON_NOTE.format(schema=json.dumps(wanted))
        text, logprobs = await self._chat(self.eyes, question, images=[base64.b64encode(image).decode()], format=wanted,
                                          max_tokens=700, logprobs=True)
        try:
            answer = json.loads(bare_json(text) if far else text)
            if google:
                answer = from_googles_words(answer)
            if far:  # not every provider holds the model to the schema
                check(answer, schema)
        except ValueError as error:
            raise RuntimeError(f'{self.eyes} did not finish its answer ({error}): {text[-80:]!r}') from None
        return Seen(answer=answer, likelihoods=[CLOUD_LIKELIHOOD] * len(answer.get('objects', [])) if far else likelihoods(logprobs))

    async def compare(self, wanted: str, seen: str) -> str:
        """Whether a thing described as `seen` is what is looked for: 'same', 'could be' or 'different'. No picture; the model that sees."""
        return compared(bare_json((await self._chat(self.eyes, COMPARE.format(wanted=wanted, seen=seen), format=COMPARE_SCHEMA, max_tokens=30))[0]))

    async def _say(self, prompt, **options):
        return (await self._chat(self.name, prompt, **options))[0]

    async def write(self, record: str) -> str:
        """The report of a mission, from its record; its first line is the answer in a word or two."""
        return await self._say(record, system=WRITE, max_tokens=250)

    async def choose(self, question: str, options: list[str], text: str) -> int | str:
        """Which option the user's words mean, from 1; 'new' for a new command, 'unclear' for neither."""
        return meant(await self._say(CHOOSE.format(question=question, text=text, options='\n'.join(
            f'{n}. {o}' for n, o in enumerate(options, 1))), format=CHOOSE_SCHEMA(len(options)), max_tokens=30))
