"""Decide whether odometry samples are live. No ROS imports, so it runs anywhere."""
import math


class OdometryValidator:
    """Pass after enough consecutive valid samples whose timestamps advance."""

    def __init__(self, min_samples=50, min_span_us=2_000_000):
        self.min_samples = min_samples
        self.min_span_us = min_span_us
        self.reset()

    def reset(self):
        self.count = 0
        self.first_us = None
        self.last_us = None

    def add(self, timestamp_us, position):
        """Add a sample and return True once the stream counts as live."""
        if len(position) != 3 or not all(math.isfinite(v) for v in position):
            self.reset()
            return False
        if self.last_us is not None and timestamp_us <= self.last_us:
            self.reset()
        if self.first_us is None:
            self.first_us = timestamp_us
        self.last_us = timestamp_us
        self.count += 1
        return (self.count >= self.min_samples
                and self.last_us - self.first_us >= self.min_span_us)
