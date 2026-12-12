from __future__ import annotations

import threading
import time

import pytest

from app.pipeline.progress import CAP, ProgressTicker


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_clock_progress_is_capped_at_95_percent() -> None:
    clock = FakeClock()
    ticker = ProgressTicker(lambda f: None, estimated_s=100, clock=clock)
    with ticker:
        clock.t += 50
        assert ticker.current() == pytest.approx(0.5)
        clock.t += 500  # mult peste estimare
        assert ticker.current() == CAP == 0.95


def test_real_progress_wins_when_ahead_and_is_monotonic() -> None:
    clock = FakeClock()
    ticker = ProgressTicker(lambda f: None, estimated_s=100, clock=clock)
    with ticker:
        clock.t += 10
        ticker.report_real(0.6)
        assert ticker.current() == pytest.approx(0.6)
        ticker.report_real(0.3)  # mai mic: ignorat
        assert ticker.current() == pytest.approx(0.6)
        ticker.report_real(1.0)
        assert ticker.current() == CAP  # nici progresul real nu trece de 95%


def test_without_estimate_only_real_progress_counts() -> None:
    clock = FakeClock()
    ticker = ProgressTicker(lambda f: None, estimated_s=None, clock=clock)
    with ticker:
        clock.t += 10_000
        assert ticker.current() == 0.0
        ticker.report_real(0.25)
        assert ticker.current() == 0.25


def test_thread_calls_on_progress_periodically_below_95() -> None:
    seen: list[float] = []
    with ProgressTicker(seen.append, estimated_s=0.2, interval=0.02):
        time.sleep(0.4)
    assert len(seen) >= 5
    assert seen == sorted(seen)
    assert max(seen) <= 0.95
    assert seen[-1] == pytest.approx(0.95)


def test_thread_stops_and_joins_when_block_raises() -> None:
    seen: list[float] = []
    ticker = ProgressTicker(seen.append, estimated_s=10, interval=0.01)
    with pytest.raises(ValueError, match="transcriere eșuată"), ticker:
        time.sleep(0.05)
        raise ValueError("transcriere eșuată")

    assert ticker._thread is None
    assert not any(t.name == "progress-ticker" for t in threading.enumerate())
    count = len(seen)
    time.sleep(0.05)
    assert len(seen) == count  # niciun apel după ieșire


def test_failing_callback_does_not_kill_thread() -> None:
    calls: list[float] = []

    def flaky(f: float) -> None:
        calls.append(f)
        if len(calls) == 1:
            raise RuntimeError("DB indisponibil")

    with ProgressTicker(flaky, estimated_s=10, interval=0.01):
        time.sleep(0.08)
    assert len(calls) >= 3


def test_no_thread_without_callback() -> None:
    ticker = ProgressTicker(None, estimated_s=10)
    with ticker:
        assert ticker._thread is None
