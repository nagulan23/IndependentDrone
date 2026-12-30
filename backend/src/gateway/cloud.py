"""The one place that talks to models in the cloud: free plans with an OpenAI-style chat endpoint.

A cloud model is named "provider/model", such as `gemini/gemini-3.8-flash`; any other name is Ollama's. The key comes from
the environment (`backend/.env`, never in git). A free plan allows few calls a minute, so a refused call waits as long as
the provider says and is sent again; one that is out of calls for the day fails at once.
"""
import asyncio
from dataclasses import dataclass, field
import os
import re
import time

import httpx


@dataclass(frozen=True)
class Provider:
    url: str
    key: str  # the environment variable with the API key
    more: dict = field(default_factory=dict)  # what this provider's requests need besides the usual
    thinking_tokens: int = 0  # room on top of the answer, where thinking cannot be turned off and counts as output


PROVIDERS = {
    'gemini': Provider('https://generativelanguage.googleapis.com/v1beta/openai', 'GEMINI_API_KEY', {'reasoning_effort': 'low'}, 4000),
    'groq': Provider('https://api.groq.com/openai/v1', 'GROQ_API_KEY', {'reasoning_effort': 'none'}),
    'openrouter': Provider('https://openrouter.ai/api/v1', 'OPENROUTER_API_KEY', {'reasoning': {'effort': 'low'}}, 4000),
    'mistral': Provider('https://api.mistral.ai/v1', 'MISTRAL_API_KEY'),
}
ALWAYS_THINKS = {'openai/gpt-oss': ({'reasoning_effort': 'low'}, 1500)}  # models that refuse 'none': (more, thinking_tokens)
BUSY = {429, 500, 502, 503, 504}
LONGEST_WAIT_S = 65  # a limit per minute is over by then; a longer one is a limit per day
FIRST_WAIT_S = 2  # when the provider does not say how long, doubled each time
waits = []  # (model, HTTP status, seconds) of every call that had to wait


def is_cloud(model):
    return model.partition('/')[0] in PROVIDERS and '/' in model


def wait_of(res, tries):
    """How long the provider asks to wait: its header, or the words of its error ("retryDelay": "37s", "try again in 1m2.5s")."""
    try:
        return float(res.headers['retry-after'])
    except (KeyError, ValueError):
        pass
    if said := re.search(r'(?:retryDelay"?:\s*"?|(?:try again|retry) in )(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)(ms|s))?', res.text):
        hours, minutes, seconds, unit = said.groups()
        if hours or minutes or seconds:
            return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0) / (1000 if unit == 'ms' else 1)
    return FIRST_WAIT_S * 2 ** tries


def reason(res):
    """The provider's own words for an error, short."""
    try:
        data = res.json()
        data = data[0] if isinstance(data, list) else data
        said = data.get('error', data)
        said = said.get('message', said) if isinstance(said, dict) else said
    except (ValueError, AttributeError, IndexError):
        said = res.text or res.reason_phrase
    return re.sub(r'\s+', ' ', str(said))[:300]


async def chat(model, prompt, *, system=None, images=None, format=None, max_tokens=512, timeout=120.0, temperature=0):
    """One chat turn. Returns the text. `images` are base64 strings of JPEGs, `format` a JSON schema."""
    name, _, wanted = model.partition('/')
    provider = PROVIDERS[name]
    key = (os.environ.get(provider.key) or '').strip()
    if not key:
        raise RuntimeError(f'{name}: no API key; put {provider.key} into backend/.env')
    more, thinking = next((own for start, own in ALWAYS_THINKS.items() if name == 'groq' and wanted.startswith(start)),
                          (provider.more, provider.thinking_tokens))
    content = prompt if not images else [
        {'type': 'text', 'text': prompt},
        *({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{image}'}} for image in images)]
    request = {
        'model': wanted, 'temperature': temperature, 'max_tokens': max_tokens + thinking, **more,
        'messages': [*([{'role': 'system', 'content': system}] if system else []), {'role': 'user', 'content': content}],
    }
    if format:
        request['response_format'] = {'type': 'json_schema', 'json_schema': {'name': 'answer', 'schema': format}}
    began, tries = time.monotonic(), 0
    async with httpx.AsyncClient(timeout=timeout) as http:
        while True:
            try:
                res = await http.post(f'{provider.url}/chat/completions', json=request, headers={'Authorization': f'Bearer {key}'})
            except httpx.TimeoutException:
                raise RuntimeError(f'{name}: no answer in {timeout:g} s') from None
            except httpx.HTTPError as error:
                raise RuntimeError(f'{name}: not reachable ({type(error).__name__})') from None
            if res.status_code not in BUSY:
                break
            wait = wait_of(res, tries)
            if wait > LONGEST_WAIT_S or time.monotonic() - began + wait > timeout:
                raise RuntimeError(f'{name}: HTTP {res.status_code}, no more calls for now: {reason(res)}')
            waits.append((model, res.status_code, wait))
            await asyncio.sleep(wait)
            tries += 1
    if res.is_error:
        raise RuntimeError(f'{name}: HTTP {res.status_code}: {reason(res)}')
    try:
        text = res.json()['choices'][0]['message'].get('content')
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError(f'{name}: an answer without a message: {reason(res)}') from None  # OpenRouter sends errors with HTTP 200
    if not text:
        raise RuntimeError(f'{name}: an empty answer')
    return text
