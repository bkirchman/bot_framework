from __future__ import annotations

import importlib.util
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from framework.contrib.text import EasyOcrEngine


@pytest.mark.skipif(importlib.util.find_spec("easyocr") is not None, reason="easyocr is installed")
def test_missing_easyocr_has_install_hint() -> None:
    with pytest.raises(RuntimeError, match="python -m pip install easyocr"):
        EasyOcrEngine()


def test_missing_easyocr_error_with_fake_import(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "easyocr":
            raise ImportError("not installed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match="python -m pip install easyocr"):
        EasyOcrEngine()


def test_easyocr_lazy_warmup_and_reading_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    class FakeReader:
        def __init__(self, languages, *, gpu, download_enabled):
            assert languages == ["en"]
            assert gpu is True
            assert download_enabled is False

        def readtext(self, image, *, detail, allowlist):
            calls.append((image.shape, detail, allowlist))
            if len(calls) == 1:
                return []
            return [
                ([[40, 20], [50, 20], [50, 30], [40, 30]], "D", 0.4),
                ([[30, 0], [40, 0], [40, 10], [30, 10]], "B", 0.8),
                ([[0, 20], [10, 20], [10, 30], [0, 30]], "C", 0.6),
                ([[0, 1], [10, 1], [10, 9], [0, 9]], "A", 1.0),
            ]

    monkeypatch.setitem(sys.modules, "easyocr", SimpleNamespace(Reader=FakeReader))
    engine = EasyOcrEngine()
    with pytest.raises(RuntimeError, match="warmup"):
        engine.read(np.zeros((1, 1, 3), dtype=np.uint8), None)
    engine.warmup()
    text, confidence = engine.read(np.zeros((10, 10, 3), dtype=np.uint8), "ABC")
    assert text == "A B\nC D"
    assert confidence == pytest.approx(0.7)
    assert calls[-1] == ((10, 10, 3), 1, "ABC")
