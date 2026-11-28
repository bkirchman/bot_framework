from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

import numpy as np

from framework.interfaces import StampedFrame
from .preprocess import Profile, apply_profile, validate_profile


class TextEngine(Protocol):
    """Read lines in top-to-bottom, left-to-right order with mean confidence in [0, 1]."""

    def read(self, image: np.ndarray, allowlist: str | None) -> tuple[str, float]:
        ...


@dataclass(frozen=True, slots=True)
class TextRegion:
    name: str
    roi: tuple[int, int, int, int]
    profile: Profile
    allowlist: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("region name must be a non-empty string")
        if not isinstance(self.roi, tuple) or len(self.roi) != 4 or any(
            not isinstance(value, int) or isinstance(value, bool) for value in self.roi
        ):
            raise ValueError("roi must be a tuple of four integers")
        x, y, w, h = self.roi
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            raise ValueError("roi must have a non-negative origin and positive size")
        if self.allowlist is not None and not isinstance(self.allowlist, str):
            raise ValueError("allowlist must be a string or None")
        object.__setattr__(self, "profile", validate_profile(self.profile))


@dataclass(frozen=True, slots=True)
class ReadPolicy:
    max_reads_per_second: float
    stall_budget_ms: float

    def __post_init__(self) -> None:
        for name in ("max_reads_per_second", "stall_budget_ms"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a finite positive number")


class ReadStatus(str, Enum):
    """GATED means the presence gate reported absent; do not reuse older text.

    GATED results have None text, confidence and source_frame_id.
    """

    READ = "READ"
    CACHED = "CACHED"
    SUPPRESSED = "SUPPRESSED"
    RATE_LIMITED = "RATE_LIMITED"
    GATED = "GATED"


@dataclass(frozen=True, slots=True)
class TextResult:
    """frame_id is the requested frame; source_frame_id identifies the actual read.

    Callers must account for capture and action latency when using text: for
    example, three capture frames plus three action frames means at least six
    frames of staleness even for a fresh read.

    GATED means the presence gate reported absent: text, confidence and
    source_frame_id are None, and consumers must not reuse older text.
    """

    region: str
    text: str | None
    confidence: float | None
    frame_id: int
    status: ReadStatus
    latency_ms: float | None
    over_budget: bool
    source_frame_id: int | None


@dataclass(frozen=True, slots=True)
class _Cached:
    digest: bytes
    text: str
    confidence: float
    frame_id: int


class TextReader:
    """Synchronous and not thread-safe; callers must account for capture and action latency.

    Cached text originates at source_frame_id, which may precede the requested
    frame_id. External capture and action latency makes it older still.
    A GATED result means the region's presence gate reported absent. Its text,
    confidence and source_frame_id are None; do not reuse older text.
    """

    def __init__(
        self, engine: TextEngine, regions: Mapping[str, TextRegion], policy: ReadPolicy, *,
        suppress: Callable[[], bool] | None = None, clock: Callable[[], float] = time.perf_counter,
        gates: Mapping[str, Callable[[], bool]] | None = None,
    ) -> None:
        for name, region in regions.items():
            if not isinstance(region, TextRegion) or name != region.name:
                raise ValueError("region mapping keys must match TextRegion names")
        if gates is not None:
            for name, gate in gates.items():
                if name not in regions:
                    raise ValueError(f"gate references unknown region '{name}'")
                if not callable(gate):
                    raise ValueError(f"gate for region '{name}' must be callable")
        self._engine = engine
        self._regions = dict(regions)
        self._policy = policy
        self._suppress = suppress
        self._clock = clock
        self._gates = dict(gates) if gates is not None else {}
        self.reset()

    def reset(self) -> None:
        self._cache: dict[str, _Cached] = {}
        self._last_read_at: float | None = None

    def read(self, frame: StampedFrame, region_name: str) -> TextResult:
        region = self._regions[region_name]
        gate = self._gates.get(region_name)
        if gate is not None and not gate():
            self._cache.pop(region_name, None)
            return TextResult(region_name, None, None, frame.frame_id, ReadStatus.GATED, None, False, None)
        cached = self._cache.get(region_name)

        def previous(status: ReadStatus) -> TextResult:
            return TextResult(region_name, cached.text if cached else None, cached.confidence if cached else None,
                              frame.frame_id, status, None, False, cached.frame_id if cached else None)

        if self._suppress is not None and self._suppress():
            return previous(ReadStatus.SUPPRESSED)
        image = frame.frame
        x, y, w, h = region.roi
        if not isinstance(image, np.ndarray) or image.ndim not in (2, 3) or y + h > image.shape[0] or x + w > image.shape[1]:
            raise ValueError(f"region '{region_name}' ROI {region.roi} is outside the frame or frame is invalid")
        processed = apply_profile(image[y:y + h, x:x + w], region.profile)
        digest = hashlib.blake2b()
        digest.update(str(processed.shape).encode("ascii"))
        digest.update(processed.dtype.str.encode("ascii"))
        digest.update(processed.tobytes())
        image_hash = digest.digest()
        if cached is not None and image_hash == cached.digest:
            return previous(ReadStatus.CACHED)
        start = self._clock()
        if self._last_read_at is not None and start - self._last_read_at < 1 / self._policy.max_reads_per_second:
            return previous(ReadStatus.RATE_LIMITED)
        self._last_read_at = start
        text, confidence = self._engine.read(processed, region.allowlist)
        latency_ms = (self._clock() - start) * 1000
        if not isinstance(text, str) or isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("text engine must return a string and finite confidence between 0 and 1")
        self._cache[region_name] = _Cached(image_hash, text, confidence, frame.frame_id)
        return TextResult(region_name, text, confidence, frame.frame_id, ReadStatus.READ, latency_ms,
                          latency_ms > self._policy.stall_budget_ms, frame.frame_id)
