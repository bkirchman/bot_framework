from __future__ import annotations

import json
import socket
from collections.abc import Callable

import numpy as np
import pytest

from framework.contrib.hardware.console_power import is_console_dark, wake_console
from framework.contrib.hardware.udp_xbox import UDPXboxOutput
from framework.interfaces import CaptureSource, StampedFrame


class FakeCapture(CaptureSource):
    def __init__(self, read: Callable[[], object], latency_frames: int = 0) -> None:
        self.read = read
        self._latency_frames = latency_frames
        self.reads = 0

    @property
    def latency_frames(self) -> int:
        return self._latency_frames

    @property
    def fps(self) -> float:
        return 60.0

    def get_frame(self) -> StampedFrame:
        self.reads += 1
        return StampedFrame(self.reads, 0.0, self.read())

    def flush(self) -> None:
        pass


class FakeOutput:
    def __init__(self) -> None:
        self.sends = 0

    def send_ir_wake(self) -> None:
        self.sends += 1


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def image(value: int) -> np.ndarray:
    return np.full((2, 2, 3), value, dtype=np.uint8)


def run_wake(capture: FakeCapture, output: FakeOutput, clock: FakeClock) -> bool:
    return wake_console(
        capture, output, 2.0, n_frames=1, poll_interval_s=1.0,
        clock=clock.clock, sleep=clock.sleep,
    )


def test_send_ir_wake_uses_firmware_packet() -> None:
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1.0)
    host, port = receiver.getsockname()
    output = UDPXboxOutput(udp_ip=host, udp_port=port)
    try:
        output.send_ir_wake()
        data, _ = receiver.recvfrom(1024)
        assert json.loads(data) == {"ir_wake": 1, "seq": 1, "resp": 0}
    finally:
        output.close()
        receiver.close()


def test_already_on_never_sends() -> None:
    output, clock = FakeOutput(), FakeClock()
    assert run_wake(FakeCapture(lambda: image(20)), output, clock)
    assert output.sends == 0
    assert clock.sleeps == []


def test_wake_success() -> None:
    output, clock = FakeOutput(), FakeClock()
    capture = FakeCapture(lambda: image(20 if output.sends and clock.now >= 1 else 0))
    assert run_wake(capture, output, clock)
    assert output.sends == 1
    assert clock.now == 1


def test_wake_retry_after_timeout() -> None:
    output, clock = FakeOutput(), FakeClock()
    capture = FakeCapture(lambda: image(20 if output.sends == 2 else 0))
    assert run_wake(capture, output, clock)
    assert output.sends == 2
    assert clock.now == 2


def test_never_wakes_after_one_retry() -> None:
    output, clock = FakeOutput(), FakeClock()
    assert not run_wake(FakeCapture(lambda: image(0)), output, clock)
    assert output.sends == 2
    assert clock.now == 4


def test_failed_capture_read_counts_as_dark(caplog: pytest.LogCaptureFixture) -> None:
    def fail() -> object:
        raise RuntimeError("read failed")

    assert is_console_dark(FakeCapture(fail), 2, 5)
    assert "read failed" in caplog.text


def test_one_live_frame_among_dark_frames_is_not_dark() -> None:
    frames = iter([image(0), image(20), image(0)])
    assert not is_console_dark(FakeCapture(lambda: next(frames)), 3, 5)


def test_luma_is_weighted_bgr_and_threshold_is_inclusive() -> None:
    blue = np.array([[[100, 0, 0]]], dtype=np.uint8)
    capture = FakeCapture(lambda: blue)
    assert is_console_dark(capture, 1, 12)
    assert not is_console_dark(capture, 1, 11)
    assert not is_console_dark(FakeCapture(lambda: image(5)), 1, 5)


def test_latency_frames_are_checked_before_sending() -> None:
    frames = iter([image(0), image(0), image(20)])
    capture = FakeCapture(lambda: next(frames), latency_frames=2)
    output, clock = FakeOutput(), FakeClock()
    assert run_wake(capture, output, clock)
    assert capture.reads == 3
    assert output.sends == 0


def test_live_frame_at_timeout_prevents_retry() -> None:
    output, clock = FakeOutput(), FakeClock()
    capture = FakeCapture(lambda: image(20 if clock.now >= 2 else 0), latency_frames=2)
    assert run_wake(capture, output, clock)
    assert output.sends == 1


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"n_frames": 0}, "n_frames"),
        ({"luma_threshold": float("nan")}, "luma_threshold"),
        ({"poll_interval_s": 0}, "poll_interval_s"),
    ],
)
def test_invalid_options_do_not_send(kwargs: dict[str, float], message: str) -> None:
    output = FakeOutput()
    with pytest.raises(ValueError, match=message):
        wake_console(FakeCapture(lambda: image(0)), output, 2, **kwargs)
    assert output.sends == 0
