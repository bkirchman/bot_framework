from __future__ import annotations

import numpy as np
import pytest

from framework.contrib.text import ReadPolicy, ReadStatus, TextReader, TextRegion, TextResult
from framework.interfaces import StampedFrame


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Engine:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.calls: list[tuple[np.ndarray, str | None]] = []
        self.duration = 0.0

    def read(self, image: np.ndarray, allowlist: str | None) -> tuple[str, float]:
        self.calls.append((image.copy(), allowlist))
        self.clock.now += self.duration
        return f"read {len(self.calls)}", 0.75


def frame(frame_id: int, value: int = 0) -> StampedFrame:
    return StampedFrame(frame_id, float(frame_id), np.full((4, 5, 3), value, dtype=np.uint8))


@pytest.fixture
def setup() -> tuple[TextReader, Engine, Clock, list[bool]]:
    clock = Clock()
    engine = Engine(clock)
    suppressed = [False]
    regions = {
        "first": TextRegion("first", (1, 1, 3, 2), (("channel", {"index": 2}),), "abc"),
        "second": TextRegion("second", (0, 0, 2, 2), ()),
    }
    return TextReader(engine, regions, ReadPolicy(2, 30), suppress=lambda: suppressed[0], clock=clock), engine, clock, suppressed


def test_read_cache_changed_and_source_frame(setup: tuple) -> None:
    reader, engine, clock, _ = setup
    first = reader.read(frame(10), "first")
    assert (first.status, first.text, first.confidence, first.frame_id, first.source_frame_id) == (
        ReadStatus.READ, "read 1", 0.75, 10, 10,
    )
    assert engine.calls[0][0].shape == (2, 3)
    assert engine.calls[0][1] == "abc"
    cached = reader.read(frame(11), "first")
    assert (cached.status, cached.frame_id, cached.source_frame_id, cached.latency_ms) == (ReadStatus.CACHED, 11, 10, None)
    assert len(engine.calls) == 1
    clock.now += 0.5
    changed = reader.read(frame(12, 1), "first")
    assert (changed.status, changed.text, changed.frame_id, changed.source_frame_id) == (ReadStatus.READ, "read 2", 12, 12)


def test_rate_limit_is_global_cache_is_per_region(setup: tuple) -> None:
    reader, engine, clock, _ = setup
    assert reader.read(frame(1), "first").status == ReadStatus.READ
    limited = reader.read(frame(2, 1), "first")
    assert (limited.status, limited.text, limited.frame_id, limited.source_frame_id) == (ReadStatus.RATE_LIMITED, "read 1", 2, 1)
    never = reader.read(frame(3), "second")
    assert (never.status, never.text, never.confidence, never.source_frame_id) == (ReadStatus.RATE_LIMITED, None, None, None)
    assert reader.read(frame(4), "first").status == ReadStatus.CACHED
    clock.now = 0.5
    assert reader.read(frame(5, 1), "first").status == ReadStatus.READ
    assert len(engine.calls) == 2


def test_suppression_precedes_crop_and_cache(setup: tuple) -> None:
    reader, engine, _, suppressed = setup
    suppressed[0] = True
    result = reader.read(frame(1), "first")
    assert (result.status, result.text, result.frame_id, result.source_frame_id) == (ReadStatus.SUPPRESSED, None, 1, None)
    with pytest.raises(KeyError):
        reader.read(frame(1), "missing")
    suppressed[0] = False
    assert reader.read(frame(2), "first").status == ReadStatus.READ
    suppressed[0] = True
    result = reader.read(StampedFrame(3, 3.0, np.zeros((1, 1), dtype=np.uint8)), "first")
    assert (result.status, result.text, result.frame_id, result.source_frame_id) == (ReadStatus.SUPPRESSED, "read 1", 3, 2)
    assert len(engine.calls) == 1


def test_latency_budget_and_reset(setup: tuple) -> None:
    reader, engine, _, _ = setup
    engine.duration = 0.04
    result = reader.read(frame(1), "first")
    assert result.latency_ms == pytest.approx(40)
    assert result.over_budget is True
    reader.reset()
    result = reader.read(frame(2), "first")
    assert (result.status, result.source_frame_id) == (ReadStatus.READ, 2)
    assert len(engine.calls) == 2
    reader.reset()
    result = reader.read(frame(3), "second")
    assert result.status == ReadStatus.READ


def test_cache_key_is_processed_pixels_and_rate_limit_does_not_replace_cache(setup: tuple) -> None:
    reader, engine, clock, _ = setup
    initial = frame(1)
    assert reader.read(initial, "first").status == ReadStatus.READ
    changed_blue = frame(2)
    changed_blue.frame[:, :, 0] = 100
    assert reader.read(changed_blue, "first").status == ReadStatus.CACHED
    assert reader.read(frame(3, 1), "first").status == ReadStatus.RATE_LIMITED
    assert reader.read(frame(4), "first").status == ReadStatus.CACHED
    clock.now = 0.5
    assert reader.read(frame(5, 1), "first").status == ReadStatus.READ
    assert len(engine.calls) == 2


def test_budget_boundary_and_regions_are_independent(setup: tuple) -> None:
    reader, engine, clock, _ = setup
    engine.duration = 0.03
    assert not reader.read(frame(1), "first").over_budget
    clock.now = 0.5
    assert reader.read(frame(2), "second").status == ReadStatus.READ
    assert reader.read(frame(3), "first").status == ReadStatus.CACHED
    assert reader.read(frame(4), "second").status == ReadStatus.CACHED


def test_outside_frame(setup: tuple) -> None:
    reader, engine, _, _ = setup
    with pytest.raises(ValueError, match="outside the frame"):
        reader.read(StampedFrame(1, 0, np.zeros((2, 2, 3), dtype=np.uint8)), "first")
    assert not engine.calls


@pytest.mark.parametrize(
    ("name", "roi", "allowlist"),
    [("", (0, 0, 2, 2), None), ("a", (0, 0, 0, 2), None), ("a", (-1, 0, 2, 2), None),
     ("a", (0, 0, 2, True), None), ("a", (0, 0, 2), None), ("a", (0, 0, 2, 2), 5)],
)
def test_invalid_region(name: str, roi: tuple, allowlist: object) -> None:
    with pytest.raises(ValueError):
        TextRegion(name, roi, (), allowlist)


@pytest.mark.parametrize("rate,budget", [(0, 1), (1, 0), (-1, 1), (1, float("inf")), (float("nan"), 1), (True, 1)])
def test_invalid_policy(rate: float, budget: float) -> None:
    with pytest.raises(ValueError):
        ReadPolicy(rate, budget)


def test_invalid_engine_result_is_not_cached(setup: tuple) -> None:
    reader, engine, clock, _ = setup
    valid_read = engine.read
    engine.read = lambda image, allowlist: ("text", float("nan"))
    with pytest.raises(ValueError, match="confidence"):
        reader.read(frame(1), "first")
    engine.read = valid_read
    clock.now = 0.5
    assert reader.read(frame(2), "first").status == ReadStatus.READ


@pytest.fixture
def gated_setup() -> tuple:
    clock = Clock()
    engine = Engine(clock)
    present = [True]
    suppressed = [False]
    regions = {
        "first": TextRegion("first", (0, 0, 2, 2), ()),
        "second": TextRegion("second", (0, 0, 2, 2), ()),
    }
    reader = TextReader(
        engine, regions, ReadPolicy(2, 30), suppress=lambda: suppressed[0],
        clock=clock, gates={"first": lambda: present[0]},
    )
    return reader, engine, clock, present, suppressed


def test_gate_true_matches_ungated_behavior(gated_setup: tuple) -> None:
    reader, engine, _, _, _ = gated_setup
    assert reader.read(frame(1), "first").status == ReadStatus.READ
    result = reader.read(frame(2), "first")
    assert (result.status, result.text, result.source_frame_id) == (ReadStatus.CACHED, "read 1", 1)
    assert len(engine.calls) == 1


def test_gate_false_clears_cache_and_forces_same_pixels_to_be_read_again(gated_setup: tuple) -> None:
    reader, engine, clock, present, _ = gated_setup
    assert reader.read(frame(1), "first").status == ReadStatus.READ
    present[0] = False
    result = reader.read(frame(2), "first")
    assert result == TextResult("first", None, None, 2, ReadStatus.GATED, None, False, None)
    assert len(engine.calls) == 1
    present[0] = True
    clock.now = 0.5
    result = reader.read(frame(3), "first")
    assert (result.status, result.text, result.source_frame_id) == (ReadStatus.READ, "read 2", 3)
    assert len(engine.calls) == 2


def test_gate_false_does_not_consume_rate_limit_slot(gated_setup: tuple) -> None:
    reader, engine, clock, present, _ = gated_setup
    assert reader.read(frame(1), "first").status == ReadStatus.READ
    clock.now = 10.0
    present[0] = False
    assert reader.read(frame(2), "first").status == ReadStatus.GATED
    present[0] = True
    assert reader.read(frame(3), "first").status == ReadStatus.READ
    assert len(engine.calls) == 2


def test_gate_precedes_suppression(gated_setup: tuple) -> None:
    reader, engine, _, present, suppressed = gated_setup
    suppressed[0] = True
    present[0] = False
    assert reader.read(frame(1), "first").status == ReadStatus.GATED
    present[0] = True
    assert reader.read(frame(2), "first").status == ReadStatus.SUPPRESSED
    assert not engine.calls


def test_gate_exception_propagates() -> None:
    clock = Clock()

    def fail() -> bool:
        raise RuntimeError("gate failed")

    reader = TextReader(Engine(clock), {"first": TextRegion("first", (0, 0, 2, 2), ())},
                        ReadPolicy(2, 30), clock=clock, gates={"first": fail})
    with pytest.raises(RuntimeError, match="gate failed"):
        reader.read(frame(1), "first")


@pytest.mark.parametrize("gates", [{"missing": lambda: True}, {"first": False}])
def test_invalid_gates(gates: dict) -> None:
    clock = Clock()
    with pytest.raises(ValueError, match="gate"):
        TextReader(Engine(clock), {"first": TextRegion("first", (0, 0, 2, 2), ())},
                   ReadPolicy(2, 30), gates=gates)


def test_gate_only_invalidates_its_region(gated_setup: tuple) -> None:
    reader, engine, clock, present, _ = gated_setup
    assert reader.read(frame(1), "second").status == ReadStatus.READ
    present[0] = False
    assert reader.read(frame(2), "first").status == ReadStatus.GATED
    assert reader.read(frame(3), "second").status == ReadStatus.CACHED
    clock.now = 0.5
    assert reader.read(frame(4, 1), "second").status == ReadStatus.READ
    assert len(engine.calls) == 2
