from __future__ import annotations

import numpy as np
import pytest

from framework.contrib.text import TextRegion, apply_profile


@pytest.mark.parametrize(
    "profile",
    [
        (("unknown", {}),),
        (("grayscale", {"foo": 1}),),
        (("channel", {}),),
        (("channel", {"index": -1}),),
        (("channel", {"index": 3}),),
        (("channel", {"index": True}),),
        (("upscale", {"factor": 0}),),
        (("upscale", {"factor": 1.5}),),
        (("otsu", {"invert": 1}),),
        (("invert", None),),
        (("bad",),),
    ],
)
def test_invalid_profile_rejected_on_region_construction(profile: tuple) -> None:
    with pytest.raises(ValueError):
        TextRegion("example", (0, 0, 3, 3), profile)


def test_preprocess_steps_and_order() -> None:
    image = np.zeros((2, 3, 3), dtype=np.uint8)
    image[0, 1, 2] = 255
    gray = apply_profile(image, (("grayscale", {}),))
    assert gray.shape == (2, 3) and gray.dtype == np.uint8
    red = apply_profile(image, (("channel", {"index": 2}),))
    assert red[0, 1] == 255 and red[0, 0] == 0
    enlarged = apply_profile(image, (("grayscale", {}), ("upscale", {"factor": 3})))
    assert enlarged.shape == (6, 9) and enlarged.dtype == np.uint8
    thresholded = apply_profile(image, (("channel", {"index": 2}), ("otsu", {})))
    inverted = apply_profile(image, (("channel", {"index": 2}), ("otsu", {"invert": True})))
    assert set(np.unique(thresholded)) == {0, 255}
    np.testing.assert_array_equal(inverted, 255 - thresholded)
    np.testing.assert_array_equal(apply_profile(gray, (("invert", {}),)), 255 - gray)
    np.testing.assert_array_equal(apply_profile(gray, (("grayscale", {}),)), gray)


def test_invalid_image_and_incompatible_step() -> None:
    with pytest.raises(ValueError, match="uint8"):
        apply_profile(np.zeros((2, 2), dtype=np.float32), ())
    with pytest.raises(ValueError, match="channel"):
        apply_profile(np.zeros((2, 2), dtype=np.uint8), (("channel", {"index": 2}),))
    with pytest.raises(ValueError, match="grayscale"):
        apply_profile(np.zeros((2, 2, 3), dtype=np.uint8), (("otsu", {}),))


def test_profile_is_defensively_copied() -> None:
    params = {"factor": 2}
    region = TextRegion("test", (0, 0, 2, 2), (("upscale", params),))
    params["factor"] = 0
    assert apply_profile(np.zeros((2, 2), dtype=np.uint8), region.profile).shape == (4, 4)
    with pytest.raises(TypeError):
        region.profile[0][1]["factor"] = 3
