from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Callable

import numpy as np


Profile = tuple[tuple[str, Mapping[str, Any]], ...]


def _cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("OpenCV is required for text preprocessing") from exc
    return cv2


def _grayscale(image: np.ndarray, **params: Any) -> np.ndarray:
    if image.ndim == 2:
        return image.copy()
    return _cv2().cvtColor(image, _cv2().COLOR_BGR2GRAY)


def _channel(image: np.ndarray, *, index: int) -> np.ndarray:
    if image.ndim != 3 or index >= image.shape[2]:
        raise ValueError(f"channel index {index} is not available in image")
    return image[:, :, index].copy()


def _upscale(image: np.ndarray, *, factor: int) -> np.ndarray:
    return _cv2().resize(image, None, fx=factor, fy=factor, interpolation=_cv2().INTER_CUBIC)


def _otsu(image: np.ndarray, *, invert: bool = False) -> np.ndarray:
    if image.ndim != 2 or image.dtype != np.uint8:
        raise ValueError("otsu requires a uint8 grayscale image")
    cv2 = _cv2()
    flag = cv2.THRESH_BINARY_INV if invert else cv2.THRESH_BINARY
    return cv2.threshold(image, 0, 255, flag | cv2.THRESH_OTSU)[1]


def _invert(image: np.ndarray, **params: Any) -> np.ndarray:
    return _cv2().bitwise_not(image)


STEPS: Mapping[str, Callable[..., np.ndarray]] = MappingProxyType({
    "grayscale": _grayscale,
    "channel": _channel,
    "upscale": _upscale,
    "otsu": _otsu,
    "invert": _invert,
})


def validate_profile(profile: Profile) -> Profile:
    if not isinstance(profile, tuple):
        raise ValueError("profile must be an ordered tuple of steps")
    validated = []
    for step in profile:
        if not isinstance(step, tuple) or len(step) != 2:
            raise ValueError("profile steps must be (name, params) tuples")
        name, params = step
        if not isinstance(name, str) or name not in STEPS:
            raise ValueError(f"unknown preprocessing step: {name!r}")
        if not isinstance(params, Mapping):
            raise ValueError(f"parameters for '{name}' must be a mapping")
        required = {"channel": {"index"}, "upscale": {"factor"}}.get(name, set())
        optional = {"otsu": {"invert"}}.get(name, set())
        if not required.issubset(params) or set(params) - required - optional:
            raise ValueError(f"invalid parameters for preprocessing step '{name}'")
        if name == "channel":
            value = params["index"]
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 2:
                raise ValueError("channel index must be an integer between 0 and 2")
        if name == "upscale":
            value = params["factor"]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError("upscale factor must be a positive integer")
        if name == "otsu" and "invert" in params and not isinstance(params["invert"], bool):
            raise ValueError("otsu invert must be a boolean")
        validated.append((name, MappingProxyType(dict(params))))
    return tuple(validated)


def apply_profile(image: np.ndarray, profile: Profile) -> np.ndarray:
    """Apply validated, ordered steps to a uint8 BGR or grayscale image."""
    steps = validate_profile(profile)
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or (
        image.ndim != 2 and not (image.ndim == 3 and image.shape[2] == 3)
    ) or not image.size:
        raise ValueError("image must be a non-empty uint8 BGR or grayscale array")
    result = image
    for name, params in steps:
        result = STEPS[name](result, **params)
    return result
