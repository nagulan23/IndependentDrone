from gateway.search import confirm_candidate, search_area
import pytest

AREA = {'north_min': 15, 'north_max': 35, 'east_min': -5, 'east_max': 25}
FAST = {'poll': 0.001, 'settle': 0.001}


class Scene:
    """A drone and its search node, whose state goes through `states` and stays at the last."""

    def __init__(self, states=('searching', 'searching', 'finished'), candidates=()):
        self.states, self.candidates = list(states), list(candidates)
        self.gimbal = []
        self.started = self.flown = None
        self.stopped = False

    async def wait_for_climb(self):
        pass

    async def point_gimbal(self, *args, **kwargs):
        self.gimbal.append(args)

    async def fly_to(self, *args):
        self.flown = args

    async def start_search(self, params):
        self.started = params

    async def stop_search(self):
        self.stopped = True

    async def search_status(self):
        return {'state': self.states.pop(0) if len(self.states) > 1 else self.states[0], 'reason': 'because'}

    async def search_candidates(self):
        return self.candidates

    async def candidate_crop(self, id):
        return id


def search(s, ask=None, **kwargs):
    return search_area(s, s, ask, **{'area': AREA, **FAST, **kwargs})


async def test_points_the_camera_down_starts_the_sweep_and_returns_the_candidates():
    s = Scene(candidates=[{'id': 1, 'north_meters': 27, 'east_meters': 12, 'sightings': 9}])
    r = await search(s, colour='red')
    assert s.gimbal == [(-90, 0)]
    assert s.started == {'colour': 'red', 'area': AREA, 'altitude': 6, 'look': 'down', 'pitch_deg': 35}
    assert r == {'status': 'SEARCH_FINISHED', 'reason': 'because', 'colour': 'red', 'look': 'down', 'candidates': s.candidates}


async def test_a_forward_look_tilts_the_camera_ahead_and_tells_the_drone_how_it_looks():
    s = Scene()
    r = await search(s, colour='red', look='forward', pitch_deg=30)
    assert s.gimbal == [(-30, 0)]
    assert (s.started['look'], s.started['pitch_deg'], r['look']) == ('forward', 30, 'forward')


async def test_the_wiper_swings_the_camera_while_the_drone_sweeps():
    s = Scene()
    await search(s, colour='red', look='wiper')
    assert s.gimbal == [(-35, 0), (-35, 35)]


async def test_an_unknown_look_is_refused_before_anything_moves():
    s = Scene()
    with pytest.raises(ValueError, match='look must be'):
        await search(s, colour='red', look='sideways')
    assert s.gimbal == []


async def test_a_stop_by_the_obstacle_guard_is_reported_with_what_was_found_so_far():
    r = await search(Scene(['searching', 'blocked'], [{'id': 2}]), colour='red')
    assert (r['status'], r['reason'], len(r['candidates'])) == ('SEARCH_BLOCKED', 'because', 1)


async def test_a_failed_sweep_is_an_error():
    with pytest.raises(RuntimeError, match='Search failed: because'):
        await search(Scene(['failed']), colour='red')


async def test_a_search_that_never_ends_is_stopped_and_reported():
    s = Scene(['searching'])
    with pytest.raises(RuntimeError, match='not finished'):
        await search(s, colour='red', timeout=0.03)
    assert s.stopped


async def test_needs_something_to_look_for_before_anything_moves():
    s = Scene()
    with pytest.raises(ValueError, match='what to look for: a target in words, a colour'):
        await search(s)
    assert s.gimbal == []


async def test_confirming_a_candidate_flies_to_its_position():
    s = Scene(candidates=[{'id': 3, 'latitude': 47.4, 'longitude': 8.5, 'north_meters': 27, 'east_meters': 12}])
    r = await confirm_candidate(s, s, 3, 5)
    assert s.flown == (47.4, 8.5, 5)
    assert r == {'status': 'GOING_TO_CANDIDATE', 'id': 3, 'northMeters': 27, 'eastMeters': 12}
    with pytest.raises(RuntimeError, match='No candidate 9; there are 3'):
        await confirm_candidate(s, s, 9)


async def test_a_target_in_words_is_ranked_by_the_vision_model_likeliest_first():
    s = Scene(candidates=[{'id': 1}, {'id': 2}, {'id': 3}, {'id': 4}])
    likelihoods = {1: 0.01, 2: 0.2, 4: 0.95}

    async def ask(image, question, want_box):
        assert 'white van' in question
        if image not in likelihoods:
            raise RuntimeError('model stopped')
        return {'answer': 'yes' if likelihoods[image] >= 0.5 else 'no', 'confidence': 0, 'likelihood': likelihoods[image]}
    r = await search(s, ask, target='white van', colour='white')
    assert s.started['colour'] == 'any'  # the drone does not know white
    assert r['target'] == 'white van'
    assert [c['id'] for c in r['candidates']] == [4, 2, 3, 1]  # 3 could not be judged
    assert [c['vision']['verdict'] for c in r['candidates']] == ['likely', 'possible', 'possible', 'unlikely']
    assert r['candidates'][2]['vision']['error'] == 'model stopped'


async def test_a_colour_the_drone_knows_narrows_a_search_for_a_target():
    s = Scene()
    await search(s, target='toy car', colour='blue')
    assert s.started['colour'] == 'blue'


async def test_progress_shows_the_sweep_then_each_candidate_as_it_is_judged():
    seen = []

    async def ask(image, question, want_box):
        return {'answer': 'no', 'confidence': 1, 'likelihood': 0}
    await search(Scene(candidates=[{'id': 1}, {'id': 2}]), ask, target='van', on_progress=seen.append)
    assert [p['phase'] for p in seen] == ['preparing', 'sweeping', 'sweeping', 'judging', 'judging', 'judging']
    assert ['vision' in c for c in seen[-2]['candidates']] == [True, False]
