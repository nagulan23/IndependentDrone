"""The one local model (CONTRACT.md, "Model interface")."""
import base64
import json
import math
import os
import time

from contracts.agent import Decision, Seen
from gateway.ollama import chat, held_gb, unload
import httpx

from .answers import CHOOSE, CHOOSE_SCHEMA, meant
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


def agent_model():
    return os.environ.get('AGENT_MODEL') or 'qwen3.5:4b'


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

    def __init__(self, name=None):
        self.name = name or agent_model()
        self.seconds = []  # how long each call took

    async def _stay_small(self):
        try:
            if await held_gb(self.name) > MOST_GB:
                await unload(self.name)
        except (httpx.HTTPError, ValueError):
            pass  # the answer is there; the next call says if Ollama is gone

    async def decide(self, summary: str, attempt: int = 0) -> Decision:
        """A program for a request, with the words that go with it. The first is the likeliest; after a refused one it is
        drawn with some chance, or the same mistake comes back word for word. Raises ValueError when the answer has no program."""
        began = time.monotonic()
        text, _ = await chat(self.name, summary, system=instructions(summary), max_tokens=PROGRAM_TOKENS, think=False, context=CONTEXT,
                             temperature=AGAIN if attempt else 0, seed=1 + attempt)
        self.seconds.append(time.monotonic() - began)
        await self._stay_small()
        return read_answer(text)

    async def see(self, image: bytes, question: str, schema: dict) -> Seen:
        """One picture and one question; the answer is JSON that matches the schema."""
        began = time.monotonic()
        text, logprobs = await chat(self.name, question, images=[base64.b64encode(image).decode()], format=schema,
                                    max_tokens=700, think=False, context=CONTEXT, logprobs=True)
        self.seconds.append(time.monotonic() - began)
        await self._stay_small()
        try:
            return Seen(answer=json.loads(text), likelihoods=likelihoods(logprobs))
        except ValueError:
            raise RuntimeError(f'{self.name} did not finish its answer: {text[-80:]!r}') from None

    async def _say(self, prompt, **options):
        began = time.monotonic()
        text, _ = await chat(self.name, prompt, think=False, context=CONTEXT, **options)
        self.seconds.append(time.monotonic() - began)
        await self._stay_small()
        return text

    async def write(self, record: str) -> str:
        """The report of a mission, from its record; its first line is the answer in a word or two."""
        return await self._say(record, system=WRITE, max_tokens=250)

    async def choose(self, question: str, options: list[str], text: str) -> int | str:
        """Which option the user's words mean, from 1; 'new' for a new command, 'unclear' for neither."""
        return meant(await self._say(CHOOSE.format(question=question, text=text, options='\n'.join(
            f'{n}. {o}' for n, o in enumerate(options, 1))), format=CHOOSE_SCHEMA(len(options)), max_tokens=30))
