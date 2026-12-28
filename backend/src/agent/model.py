"""The one local model (CONTRACT.md, "Model interface"). `see` is built; `decide` and `write` come with phases 15 and 16."""
import base64
import json
import math
import os
import time

from contracts.agent import Seen
from gateway.ollama import chat

# Enough for a photo (about 900 tokens), the question and the answer. The 4B takes 4.3 GB with it and 7.2 GB with 8192,
# which made the Mac swap until the VM froze.
CONTEXT = 4096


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

    async def see(self, image: bytes, question: str, schema: dict) -> Seen:
        """One picture and one question; the answer is JSON that matches the schema."""
        began = time.monotonic()
        text, logprobs = await chat(self.name, question, images=[base64.b64encode(image).decode()], format=schema,
                                    max_tokens=700, think=False, context=CONTEXT, logprobs=True)
        self.seconds.append(time.monotonic() - began)
        try:
            return Seen(answer=json.loads(text), likelihoods=likelihoods(logprobs))
        except ValueError:
            raise RuntimeError(f'{self.name} did not finish its answer: {text[-80:]!r}') from None
