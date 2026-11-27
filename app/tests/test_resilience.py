import pytest

from shop.resilience import CircuitBreaker, backoff_delay


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_backoff_grows_exponentially_with_jitter_bounds():
    assert backoff_delay(0, 0.1, rand=lambda: 0.0) == pytest.approx(0.05)
    assert backoff_delay(1, 0.1, rand=lambda: 0.0) == pytest.approx(0.1)
    assert backoff_delay(2, 0.1, rand=lambda: 1.0) == pytest.approx(0.6)


def test_breaker_opens_after_threshold_and_half_opens_after_cooldown():
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=3, reset_after=10, clock=clock)
    for _ in range(2):
        breaker.record_failure()
    assert breaker.state == "closed"
    breaker.record_failure()
    assert breaker.state == "open"
    assert breaker.allow() is False

    clock.now = 10
    assert breaker.state == "half_open"
    assert breaker.allow() is True


def test_half_open_success_closes_and_failure_reopens():
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=1, reset_after=5, clock=clock)
    breaker.record_failure()
    clock.now = 5
    breaker.record_failure()  # trial call failed
    assert breaker.state == "open"

    clock.now = 10
    breaker.record_success()
    assert breaker.state == "closed"


def test_success_resets_the_failure_count():
    breaker = CircuitBreaker(failure_threshold=2)
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.state == "closed"
