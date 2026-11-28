from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True, slots=True)
class BorderedBarResult:
    present: bool
    top_row: int | None
    bottom_row: int | None
    run_length: int | None


@dataclass(frozen=True, slots=True)
class BorderedBarDetector:
    roi: tuple[int, int, int, int]
    edge_threshold: int
    min_run: int
    min_row_gap: int
    max_row_gap: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.roi, tuple)
            or len(self.roi) != 4
            or any(not isinstance(value, int) or isinstance(value, bool) for value in self.roi)
        ):
            raise ValueError("roi must be (x, y, w, h) with integer values")
        x, y, w, h = self.roi
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            raise ValueError("roi must be (x, y, w, h) with non-negative origin and positive size")
        if (
            not isinstance(self.edge_threshold, int)
            or isinstance(self.edge_threshold, bool)
            or not 1 <= self.edge_threshold <= 255
        ):
            raise ValueError("edge_threshold must be an integer in [1, 255]")
        if (
            not isinstance(self.min_run, int)
            or isinstance(self.min_run, bool)
            or not 1 <= self.min_run <= w
        ):
            raise ValueError("min_run must be an integer between 1 and ROI width")
        if not isinstance(self.min_row_gap, int) or isinstance(self.min_row_gap, bool) or self.min_row_gap < 1:
            raise ValueError("min_row_gap must be an integer >= 1")
        if (
            not isinstance(self.max_row_gap, int)
            or isinstance(self.max_row_gap, bool)
            or self.max_row_gap < self.min_row_gap
            or self.max_row_gap >= h
        ):
            raise ValueError("max_row_gap must be an integer >= min_row_gap and < ROI height")

    def detect(self, frame_bgr: Any) -> BorderedBarResult:
        x, y, w, h = self.roi
        if not hasattr(frame_bgr, "shape") or len(frame_bgr.shape) != 3 or frame_bgr.shape[2] != 3:
            raise ValueError("frame must be a BGR image")
        if y + h > frame_bgr.shape[0] or x + w > frame_bgr.shape[1]:
            raise ValueError("roi must be fully within the current frame")

        cv2 = self._import_cv2()
        region = frame_bgr[y : y + h, x : x + w]
        gray = cv2.cvtColor(region.astype(np.float32), cv2.COLOR_BGR2GRAY)
        edge_map = np.abs(gray[1:] - gray[:-1]) > self.edge_threshold

        columns = np.arange(w)
        last_false = np.maximum.accumulate(np.where(edge_map, -1, columns), axis=1)
        run_lengths = np.where(edge_map, columns - last_false, 0).max(axis=1)
        candidate_rows = np.flatnonzero(run_lengths >= self.min_run)
        if candidate_rows.size < 2:
            return BorderedBarResult(False, None, None, None)

        gaps = candidate_rows[None, :] - candidate_rows[:, None]
        pair_runs = np.minimum(run_lengths[candidate_rows, None], run_lengths[None, candidate_rows])
        qualified = (gaps >= self.min_row_gap) & (gaps <= self.max_row_gap)
        scores = np.where(qualified, pair_runs, -1)
        best_score = int(scores.max())
        if best_score < 0:
            return BorderedBarResult(False, None, None, None)

        top_index, bottom_index = np.argwhere(scores == best_score)[0]
        return BorderedBarResult(
            True,
            int(candidate_rows[top_index]),
            int(candidate_rows[bottom_index]),
            best_score,
        )

    @staticmethod
    def _import_cv2() -> Any:
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("OpenCV is required for BorderedBarDetector") from exc
        return cv2
