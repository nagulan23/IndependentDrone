from drone_companion.odometry_validation import OdometryValidator

NAN = float('nan')


def feed(samples):
    v = OdometryValidator(min_samples=5, min_span_us=400)
    return [v.add(t, p) for t, p in samples]


def test_live_stream_passes():
    assert feed([(i * 100, [0.0, 0.0, 0.0]) for i in range(5)])[-1]


def test_frozen_timestamp_fails():
    assert not any(feed([(100, [0.0, 0.0, 0.0])] * 20))


def test_non_finite_position_fails():
    assert not any(feed([(i * 100, [0.0, NAN, 0.0]) for i in range(20)]))


def test_too_short_a_span_fails():
    assert not any(feed([(i, [0.0, 0.0, 0.0]) for i in range(20)]))


def test_bad_sample_restarts_the_count():
    samples = [(i * 100, [0.0, 0.0, 0.0]) for i in range(8)]
    samples[4] = (400, [NAN, 0.0, 0.0])
    assert not any(feed(samples))
