"""The saved photos of test_photos/, what each shows, and how well a model tells them apart."""
from pathlib import Path

FOLDER = Path(__file__).parent.parent / 'test_photos'
THINGS = {
    'van_side': 'white van', 'van_above': 'white van', 'red_car_side': 'red car', 'red_car_above': 'red car',
    'person_above': 'person',
}
DOORS = {'house_open_door': True, 'house_closed_door': False}


def photo(name):
    return (FOLDER / f'{name}.jpg').read_bytes()


def questions():
    """(photo, question, what it is about, right answer): every description asked about every photo of its group."""
    targets = list(dict.fromkeys(THINGS.values()))
    for name, shows in THINGS.items():
        for target in targets:
            yield (name, f'Seen from a drone: is the main object in this picture a {target}?', target,
                   'yes' if target == shows else 'no')
    for name, is_open in DOORS.items():
        yield name, 'Is there an open door in this picture?', 'open door', 'yes' if is_open else 'no'


def ranking(answers):
    """From (about, right answer, likelihood): (about, lowest right photo, highest wrong photo, clearly first)."""
    for about in dict.fromkeys(a[0] for a in answers):
        low = min(likelihood for a, right, likelihood in answers if a == about and right == 'yes')
        high = max(likelihood for a, right, likelihood in answers if a == about and right == 'no')
        yield about, low, high, low >= 3 * high and low > 0.05
