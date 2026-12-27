"""The one place that talks to Ollama on the Mac."""
import asyncio
import os

import httpx


def ollama_host():
    return os.environ.get('OLLAMA_HOST') or 'http://localhost:11434'


async def chat(model, prompt, *, system=None, images=None, format=None, logprobs=False, max_tokens=512, timeout=120.0):
    """One chat turn. Returns (text, logprobs). `images` are base64 strings."""
    message = {'role': 'user', 'content': prompt}
    if images:
        message['images'] = images
    request = {
        'model': model, 'stream': False,
        'messages': [*([{'role': 'system', 'content': system}] if system else []), message],
        'options': {'temperature': 0, 'seed': 1, 'num_ctx': 4096, 'num_predict': max_tokens},
    }
    # Models that reason first (Qwen 3, Gemma 4) would spend the token limit thinking and answer
    # nothing. OLLAMA_THINK=false turns that off; unset leaves each model's own default.
    think = os.environ.get('OLLAMA_THINK')
    if think is not None:
        request['think'] = think != 'false'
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
