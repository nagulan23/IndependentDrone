"""The one place that talks to Ollama on the Mac."""
import asyncio
import os

import httpx


def ollama_host():
    return os.environ.get('OLLAMA_HOST') or 'http://localhost:11434'


async def chat(model, prompt, *, system=None, images=None, format=None, logprobs=False, max_tokens=512, timeout=120.0,
               think=None, context=4096, temperature=0, seed=1):
    """One chat turn. Returns (text, logprobs). `images` are base64 strings."""
    message = {'role': 'user', 'content': prompt}
    if images:
        message['images'] = images
    request = {
        'model': model, 'stream': False,
        'messages': [*([{'role': 'system', 'content': system}] if system else []), message],
        # Some models come with a penalty for repeating themselves, which spoils numbers and JSON.
        'options': {'temperature': temperature, 'seed': seed, 'presence_penalty': 0, 'num_ctx': context, 'num_predict': max_tokens},
    }
    # Models that reason first (Qwen 3, Gemma 4) would spend the token limit thinking and answer
    # nothing. think=False or OLLAMA_THINK=false turns that off; unset leaves each model's own default.
    if think is None and 'OLLAMA_THINK' in os.environ:
        think = os.environ['OLLAMA_THINK'] != 'false'
    if think is not None:
        request['think'] = think
    if format:
        request['format'] = format
    if logprobs:
        request |= {'logprobs': True, 'top_logprobs': 10}
    try:
        async with asyncio.timeout(timeout), httpx.AsyncClient(trust_env=False, timeout=None) as http:
            res = await http.post(f'{ollama_host()}/api/chat', json=request)
    except TimeoutError:
        raise RuntimeError(f'Ollama: no answer in {timeout:g} s') from None
    except httpx.HTTPError as error:
        raise RuntimeError(f'Ollama: not reachable at {ollama_host()} ({error})') from None
    if res.is_error:
        try:
            detail = res.json()['error']
        except (ValueError, KeyError, TypeError):
            detail = res.reason_phrase
        raise RuntimeError(f'Ollama: {detail}')
    data = res.json()
    return data['message']['content'], data.get('logprobs')


async def held_gb(model):
    """The memory a loaded model holds now, with what it keeps of earlier prompts; 0 when it is not loaded."""
    async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
        loaded = (await http.get(f'{ollama_host()}/api/ps')).json().get('models') or []
    return max((m.get('size') or 0 for m in loaded if m.get('name') == model or m.get('model') == model), default=0) / 1e9


async def unload(model):
    async with httpx.AsyncClient(trust_env=False, timeout=30) as http:
        await http.post(f'{ollama_host()}/api/generate', json={'model': model, 'keep_alive': 0})
