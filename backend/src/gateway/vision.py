"""Ask the vision model on the Mac a yes/no question about one picture."""
import base64
import json
import math
import os
import re
import struct

from .ollama import chat


class BadQuestion(Exception):
    """The caller sent something unusable, as opposed to the model failing."""


def vision_model():
    return os.environ.get('VISION_MODEL') or 'qwen3-vl:8b-instruct'


def image_size(data):
    """(width, height) from a JPEG or PNG header, or None when it is neither."""
    if len(data) > 24 and data[:4] == b'\x89PNG':
        return struct.unpack('>II', data[16:24])
    if data[:2] != b'\xff\xd8':
        return None
    at = 2
    while at + 9 < len(data) and data[at] == 0xff:
        marker = data[at + 1]
        if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            height, width = struct.unpack('>HH', data[at + 5:at + 9])
            return width, height
        at += 2 + int.from_bytes(data[at + 2:at + 4], 'big')
    return None


def read_answer(logprobs):
    """How likely the model's first word was yes against no: {answer, confidence, likelihood}.

    likelihood is always the chance of yes, so it can rank pictures; confidence is the chance of
    the answer given. The model is cautious: a right description of an odd-looking thing may
    get 0.2, and a wrong one 0.00.
    """
    chance = {'yes': 0.0, 'no': 0.0}
    for top in (logprobs[0].get('top_logprobs') or []) if logprobs else []:
        word = top['token'].strip().lower()
        if word in chance:
            chance[word] += math.exp(top['logprob'])
    total = chance['yes'] + chance['no']
    if total < 0.5:
        return {'answer': 'unsure', 'confidence': 0, 'likelihood': 0}
    likelihood = round(chance['yes'] / total, 4)
    return {'answer': 'yes' if chance['yes'] >= chance['no'] else 'no',
            'confidence': round(max(likelihood, 1 - likelihood), 4), 'likelihood': likelihood}


BOX_FORMAT = {
    'type': 'object',
    'required': ['bbox_2d'],
    'properties': {'bbox_2d': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4}},
}

# Ollama resizes a picture before Qwen2.5-VL sees it: sides become multiples of 28 pixels, with
# at least 1024 and at most 4096 tiles of 28 x 28 in all. The lower limit was confirmed with a
# known box in a 640 x 480 photo; the upper one is the runner's default and is untested.
TILE = 28
MIN_AREA, MAX_AREA = 1024 * TILE * TILE, 4096 * TILE * TILE


def nearest(value):
    return math.floor(value + 0.5)


def model_size(width, height):
    """The size of the picture as the model sees it."""
    w, h = nearest(width / TILE) * TILE, nearest(height / TILE) * TILE
    if MIN_AREA <= w * h <= MAX_AREA:
        return w, h
    area, whole = (MIN_AREA, math.ceil) if w * h < MIN_AREA else (MAX_AREA, math.floor)
    scale = math.sqrt(area / (width * height))
    return whole(width * scale / TILE) * TILE, whole(height * scale / TILE) * TILE


def read_box(text, size, grid=False):
    """The box in pixels of the original picture; empty or nonsense is None.

    Qwen2.5-VL answers in pixels of the resized picture and Qwen3-VL on a 0 to 1000 grid over the
    whole picture; scale back either way.
    """
    width, height = size
    seen_width, seen_height = (1000, 1000) if grid else model_size(width, height)

    def place(value, seen, full):
        return nearest(min(max(float(value) * full / seen, 0), full))

    try:
        x1, y1, x2, y2 = json.loads(text)['bbox_2d']
        left, right = place(x1, seen_width, width), place(x2, seen_width, width)
        top, bottom = place(y1, seen_height, height), place(y2, seen_height, height)
    except (ValueError, KeyError, TypeError):
        return None
    if right - left < 2 or bottom - top < 2:
        return None
    return {'x': left, 'y': top, 'width': right - left, 'height': bottom - top}


async def ask_vision(image, question, want_box=True):
    """`image` is the bytes of a JPEG or PNG, `question` one that yes or no answers.

    Returns {answer, confidence, likelihood, box, model}.
    """
    size = image_size(image)
    if not size:
        raise BadQuestion('image must be a JPEG or PNG')
    question = question.strip()
    if not question:
        raise BadQuestion('question is required')
    model = vision_model()
    images = [base64.b64encode(image).decode()]
    _, logprobs = await chat(
        model, f'{question}\nAnswer with one word, yes or no.', images=images, logprobs=True, max_tokens=4)
    answer = read_answer(logprobs)
    box = None
    if want_box and answer['answer'] == 'yes':
        text, _ = await chat(
            model, f'The answer to "{question}" is yes. Locate the object that shows it and give its bounding box '
                   'as JSON: {"bbox_2d": [x1, y1, x2, y2]}',
            images=images, format=BOX_FORMAT, max_tokens=60)
        box = read_box(text, size, grid=bool(re.search('qwen3-vl', model, re.I)))
    return {**answer, 'box': box, 'model': model}
