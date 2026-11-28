"""Optional OCR adapters. EasyOCR is not a framework requirement.

Models must already be installed locally; automatic downloads are disabled.
"""

from __future__ import annotations

from typing import Any

import numpy as np


class EasyOcrEngine:
    def __init__(self, languages: tuple[str, ...] = ("en",), gpu: bool = True) -> None:
        try:
            import easyocr
        except ImportError as exc:
            raise RuntimeError("EasyOCR is optional; install with python -m pip install easyocr") from exc
        self._easyocr = easyocr
        self._languages = languages
        self._gpu = gpu
        self._reader: Any | None = None

    def warmup(self) -> None:
        """Load locally installed models and perform one dummy read at startup."""
        reader = self._easyocr.Reader(list(self._languages), gpu=self._gpu, download_enabled=False)
        reader.readtext(np.zeros((32, 128, 3), dtype=np.uint8), detail=1, allowlist=None)
        self._reader = reader

    def read(self, image: np.ndarray, allowlist: str | None) -> tuple[str, float]:
        if self._reader is None:
            raise RuntimeError("EasyOcrEngine.warmup() must be called before read()")
        results = self._reader.readtext(image, detail=1, allowlist=allowlist)
        if not results:
            return "", 0.0
        boxes = []
        for box, text, confidence in results:
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            boxes.append((min(ys), max(ys), min(xs), str(text), float(confidence)))
        boxes.sort(key=lambda item: (item[0], item[2]))
        lines: list[list[tuple[float, float, float, str, float]]] = []
        for box in boxes:
            if lines and box[0] <= max(item[1] for item in lines[-1]):
                lines[-1].append(box)
            else:
                lines.append([box])
        text = "\n".join(" ".join(item[3] for item in sorted(line, key=lambda item: item[2])) for line in lines)
        return text, sum(box[4] for box in boxes) / len(boxes)
