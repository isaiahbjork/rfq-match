"""Confidence for a pick, from how strongly the signals agree, calibrated on labeled RFQs.

A small logistic regression over nine signals (part-number hit, description coverage, missing sizes,
the lead over the next different part, whether the picker agreed with retrieval, whether every field
was found in the source...) is fit on the "tune" split. The auto-accept threshold is the lowest
confidence at which the tune split's accepted picks are at least 99% correct. Everything below it goes
to a person. The README's numbers are measured on the "test" split, which neither step saw.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

FEATURES = (
    "pn_exact",
    "pn_fuzzy",
    "coverage",
    "precision",
    "missing_numbers",
    "margin",
    "agrees",
    "grounded",
    "has_pn",
)
TARGET_PRECISION = 0.99


@dataclass
class Calibration:
    config: str  # which extractor and picker produced the signals
    weights: list[float]
    bias: float
    mean: list[float]
    scale: list[float]
    threshold: float
    tune_lines: int
    tune_precision: float  # of the picks at or above the threshold
    tune_accepted: float  # share of picked lines at or above the threshold

    def score(self, x: dict[str, float]) -> float:
        v = (np.array([x[f] for f in FEATURES]) - np.array(self.mean)) / np.array(self.scale)
        return float(1 / (1 + np.exp(-(v @ np.array(self.weights) + self.bias))))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=1) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Calibration:
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def fit(config: str, xs: list[dict[str, float]], ys: list[bool], l2: float = 0.5, steps: int = 4000) -> Calibration:
    if len(xs) < 20 or len(set(ys)) < 2:
        raise ValueError(f"need at least 20 labeled picks with both right and wrong ones to calibrate, got {len(xs)}")
    X = np.array([[x[f] for f in FEATURES] for x in xs], dtype=float)
    y = np.array(ys, dtype=float)
    mean, scale = X.mean(axis=0), X.std(axis=0)
    scale[scale == 0] = 1.0
    Z = (X - mean) / scale
    w, b = np.zeros(Z.shape[1]), 0.0
    for _ in range(steps):  # plain gradient descent: nine features, a few hundred lines
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        w -= 0.1 * (Z.T @ (p - y) / len(y) + l2 * w / len(y))
        b -= 0.1 * float(np.mean(p - y))
    probs = 1 / (1 + np.exp(-(Z @ w + b)))
    threshold, precision, accepted = pick_threshold(probs.tolist(), ys)
    return Calibration(
        config,
        [round(float(v), 5) for v in w],
        round(b, 5),
        mean.round(5).tolist(),
        scale.round(5).tolist(),
        threshold,
        len(ys),
        precision,
        accepted,
    )


def pick_threshold(
    scores: list[float], correct: list[bool], target: float = TARGET_PRECISION
) -> tuple[float, float, float]:
    """The lowest score whose accepted set (score >= it) is at least `target` correct."""
    order = sorted(zip(scores, correct, strict=True), key=lambda t: -t[0])
    best = (1.01, 1.0, 0.0)
    right = 0
    for i, (s, ok) in enumerate(order, start=1):
        right += ok
        nxt = order[i][0] if i < len(order) else -1.0
        if nxt == s:
            continue  # accept all lines with the same score together
        if right / i >= target:
            best = (round(s, 4), round(right / i, 4), round(i / len(order), 4))
    return best
