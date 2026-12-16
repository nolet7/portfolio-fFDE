import unittest

from app.ratelimit import RateLimiter


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class RateLimiterTests(unittest.TestCase):
    def test_bucket_refills_over_time(self):
        clock = Clock()
        limiter = RateLimiter(60, clock=clock)
        self.assertTrue(all(limiter.check("a") == 0 for _ in range(60)))
        self.assertEqual(limiter.check("a"), 1)
        self.assertEqual(limiter.check("b"), 0)
        clock.now += 1.0
        self.assertEqual(limiter.check("a"), 0)

    def test_stale_keys_are_evicted(self):
        clock = Clock()
        limiter = RateLimiter(60, clock=clock, max_keys=2)
        limiter.check("a")
        limiter.check("b")
        clock.now += 120
        limiter.check("c")
        self.assertEqual(set(limiter._buckets), {"c"})


if __name__ == "__main__":
    unittest.main()
