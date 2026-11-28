from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import numpy as np
import pytest

from framework.contrib.detection import BorderedBarDetector, BorderedBarResult


ROI = (4, 6, 48, 40)


def make_detector() -> BorderedBarDetector:
    return BorderedBarDetector(
        roi=ROI,
        edge_threshold=20,
        min_run=12,
        min_row_gap=8,
        max_row_gap=24,
    )


def make_frame() -> np.ndarray:
    rng = np.random.default_rng(42)
    gray = rng.integers(0, 8, size=(55, 60), dtype=np.uint8)
    return np.repeat(gray[:, :, None], 3, axis=2)


def add_bar(
    frame: np.ndarray,
    top_row: int,
    bottom_row: int,
    run: int = ROI[2],
) -> None:
    x, y, _, _ = ROI
    frame[y + top_row + 1 : y + bottom_row + 1, x : x + run] = 180


def add_step_edge(frame: np.ndarray, row: int, run: int = ROI[2]) -> None:
    x, y, _, h = ROI
    frame[y + row + 1 : y + h, x : x + run] = (
        255 - frame[y + row + 1 : y + h, x : x + run]
    )


def test_bordered_bar_finds_two_borders_over_noisy_background() -> None:
    frame = make_frame()
    add_bar(frame, 7, 25)

    result = make_detector().detect(frame)

    assert result == BorderedBarResult(True, 7, 25, ROI[2])


def test_bordered_bar_is_absent_on_noisy_background() -> None:
    assert make_detector().detect(make_frame()) == BorderedBarResult(False, None, None, None)


def test_bordered_bar_requires_two_edge_rows() -> None:
    frame = make_frame()
    add_step_edge(frame, 10)

    assert make_detector().detect(frame) == BorderedBarResult(False, None, None, None)


@pytest.mark.parametrize(("gap", "expected"), [(7, False), (25, False), (8, True), (24, True)])
def test_bordered_bar_enforces_row_gap_bounds(gap: int, expected: bool) -> None:
    frame = make_frame()
    add_bar(frame, 5, 5 + gap)

    assert make_detector().detect(frame).present is expected


def test_bordered_bar_ignores_runs_shorter_than_minimum() -> None:
    frame = make_frame()
    add_bar(frame, 5, 15, run=11)

    assert make_detector().detect(frame) == BorderedBarResult(False, None, None, None)


def test_bordered_bar_detects_roi_at_frame_edge() -> None:
    roi = (10, 5, 20, 20)
    frame = np.zeros((25, 30, 3), dtype=np.uint8)
    detector = BorderedBarDetector(roi, 20, 10, 5, 15)
    frame[6:16, 10:30] = 180

    assert detector.detect(frame) == BorderedBarResult(True, 0, 10, 20)


def test_bordered_bar_tie_breaks_by_lowest_top_row() -> None:
    frame = np.zeros((55, 60, 3), dtype=np.uint8)
    add_step_edge(frame, 5)
    add_step_edge(frame, 15)
    add_step_edge(frame, 25)

    result = make_detector().detect(frame)

    assert result == BorderedBarResult(True, 5, 15, ROI[2])


def test_bordered_bar_selects_pair_with_largest_minimum_run() -> None:
    frame = np.zeros((55, 60, 3), dtype=np.uint8)
    add_step_edge(frame, 5, run=20)
    add_step_edge(frame, 15, run=12)
    add_step_edge(frame, 25, run=30)

    assert make_detector().detect(frame) == BorderedBarResult(True, 5, 25, 20)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"roi": (-1, 0, 48, 40)}, "roi"),
        ({"roi": (0, 0, 0, 40)}, "roi"),
        ({"roi": (0, 0, 48.5, 40)}, "roi"),
        ({"roi": (0, 0, True, 40)}, "roi"),
        ({"roi": [0, 0, 48, 40]}, "roi"),
        ({"edge_threshold": 0}, "edge_threshold"),
        ({"edge_threshold": 256}, "edge_threshold"),
        ({"edge_threshold": True}, "edge_threshold"),
        ({"edge_threshold": 20.5}, "edge_threshold"),
        ({"min_run": 0}, "min_run"),
        ({"min_run": ROI[2] + 1}, "min_run"),
        ({"min_run": True}, "min_run"),
        ({"min_run": 12.5}, "min_run"),
        ({"min_row_gap": 0}, "min_row_gap"),
        ({"min_row_gap": True}, "min_row_gap"),
        ({"min_row_gap": 2.5}, "min_row_gap"),
        ({"max_row_gap": 7}, "max_row_gap"),
        ({"max_row_gap": ROI[3]}, "max_row_gap"),
        ({"max_row_gap": True}, "max_row_gap"),
        ({"max_row_gap": 10.5}, "max_row_gap"),
    ],
)
def test_bordered_bar_rejects_invalid_configuration(changes: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(make_detector(), **changes)


@pytest.mark.parametrize("shape", [(55, 60), (55, 60, 4)])
def test_bordered_bar_rejects_non_bgr_input(shape: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="frame must be a BGR image"):
        make_detector().detect(np.zeros(shape, dtype=np.uint8))


def test_bordered_bar_rejects_wrong_size_input() -> None:
    with pytest.raises(ValueError, match="roi must be fully within"):
        make_detector().detect(np.zeros((45, 50, 3), dtype=np.uint8))


def test_bordered_bar_is_stateless() -> None:
    detector = make_detector()
    frame = make_frame()
    add_bar(frame, 7, 25)

    assert detector.detect(frame).present
    assert detector.detect(make_frame()) == BorderedBarResult(False, None, None, None)


def test_bordered_bar_result_is_frozen_and_has_slots() -> None:
    result = BorderedBarResult(False, None, None, None)
    with pytest.raises(FrozenInstanceError):
        result.present = True
    assert not hasattr(result, "__dict__")
