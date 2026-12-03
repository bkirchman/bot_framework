"""Check for video and wake a sleeping console using the controller's IR transmitter."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from typing import Protocol

from framework.interfaces import CaptureSource


_LOG = logging.getLogger(__name__)


class _IRWakeOutput(Protocol):
    def send_ir_wake(self) -> None: ...


def is_console_dark(
    capture: CaptureSource,
    n_frames: int = 3,
    luma_threshold: float = 5.0,
) -> bool:
    """Return whether every sampled frame is dark; capture read failures count as dark.

    The threshold is provisional and should be calibrated against the capture device.
    Frames must be nonempty grayscale or BGR images on the 0-255 scale.
    """
    if not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames < 1:
        raise ValueError("n_frames must be a positive integer")
    if not math.isfinite(luma_threshold) or not 0 < luma_threshold <= 255:
        raise ValueError("luma_threshold must be finite and in (0, 255]")

    for _ in range(n_frames):
        try:
            frame = capture.get_frame().frame
        except RuntimeError as exc:
            _LOG.warning("Capture read failed; counting frame as dark: %s", exc)
            continue
        if frame is None:
            _LOG.warning("Capture returned no frame; counting frame as dark")
            continue
        if frame.size == 0:
            raise ValueError("capture frame must not be empty")
        if len(frame.shape) == 2:
            luma = float(frame.mean())
        elif len(frame.shape) == 3 and frame.shape[2] == 3:
            luma = (
                0.114 * float(frame[..., 0].mean())
                + 0.587 * float(frame[..., 1].mean())
                + 0.299 * float(frame[..., 2].mean())
            )
        else:
            raise ValueError("capture frame must be a grayscale or BGR image")
        if not math.isfinite(luma):
            raise ValueError("capture frame luma must be finite")
        if luma >= luma_threshold:
            return False
    return True


def wake_console(
    capture: CaptureSource,
    output: _IRWakeOutput,
    boot_timeout_s: float,
    *,
    n_frames: int = 3,
    luma_threshold: float = 5.0,
    poll_interval_s: float = 1.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Wake only when video is dark, retrying once after a full boot timeout.

    Every check includes the capture's declared latency in addition to the
    requested samples. Any live frame, including a buffered one, prevents a send.
    Capture failures count as dark, not as confirmation that the console is off.
    """
    if not math.isfinite(boot_timeout_s) or boot_timeout_s <= 0:
        raise ValueError("boot_timeout_s must be positive and finite")
    if not math.isfinite(poll_interval_s) or poll_interval_s <= 0:
        raise ValueError("poll_interval_s must be positive and finite")
    if not isinstance(capture.latency_frames, int) or isinstance(capture.latency_frames, bool) or capture.latency_frames < 0:
        raise ValueError("capture.latency_frames must be a non-negative integer")
    if not isinstance(n_frames, int) or isinstance(n_frames, bool) or n_frames < 1:
        raise ValueError("n_frames must be a positive integer")

    sample_count = n_frames + capture.latency_frames
    if not is_console_dark(capture, sample_count, luma_threshold):
        _LOG.info("Console video is present; not sending IR wake")
        return True

    for attempt in range(2):
        _LOG.info("Console video is dark; sending IR wake (attempt %d of 2)", attempt + 1)
        output.send_ir_wake()
        deadline = clock() + boot_timeout_s
        while True:
            if not is_console_dark(capture, sample_count, luma_threshold):
                _LOG.info("Console video is present")
                return True
            remaining = deadline - clock()
            if remaining <= 0:
                break
            sleep(min(poll_interval_s, remaining))

    _LOG.warning("Console video did not appear after two IR wake attempts")
    return False
