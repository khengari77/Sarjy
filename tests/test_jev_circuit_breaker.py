"""The Jev circuit breaker that the live UI client (jev_ui.JevUiClient) uses."""

from app.services.jev import JevCircuitBreaker


class FakeClock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def test_circuit_breaker_invariants_are_independent_of_the_client():
    clock = FakeClock()
    breaker = JevCircuitBreaker(clock=clock)
    breaker.record_failure()
    breaker.record_failure()
    assert not breaker.is_open()
    breaker.record_failure()
    assert breaker.is_open()
    clock.advance(299)
    assert breaker.is_open()
    clock.advance(1)
    assert not breaker.is_open()
    breaker.record_failure()
    assert not breaker.is_open()
    breaker.record_success()
    assert breaker.consecutive_failures == 0
