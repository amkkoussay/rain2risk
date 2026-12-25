"""Named synthetic training data: ``rain2risk-synthetic-v1``.

Why synthetic, stated plainly: this repo contains no labelled real flood
dataset to train on. ``data/historical/`` holds 8 recorded Tunisian events,
every one a flood (no negative examples) and every one marked
``validation_eligible=0`` with region-centroid coordinates. Training on
that would be fabrication dressed as data, so it is not used.

Instead the model is trained on synthetic cells from a documented
generative process. The label comes from a runoff/drainage mechanism that
is deliberately *not* the heuristic's weighted mean, so beating the
heuristic on held-out synthetic cells shows the model learned structure
the hand-set weights cannot express (thresholds and interactions); it
shows nothing about field accuracy, and nothing here claims otherwise.

Generative process (all draws from ``random.Random(seed)``):

Inputs
  rain_6h_mm      mixture: 45% light Exp(mean 4mm), 35% moderate
                  Gamma(k=2, theta=9), 20% storm Gamma(k=2.2, theta=22),
                  clipped to [0, 180].
  slope_deg       lognormal exp(N(0.9, 0.8)), clipped to [0, 35].
  rel_elevation   Beta(1.8, 1.8) position inside a synthetic grid whose
                  base elevation is one of 0/40/250/900 m with a span of
                  15-400 m; elevation_m = base + rel * span.
  built_up        mixture: 70% Beta(1.6, 3.4) (mostly rural), 30%
                  Beta(5, 2) (urban), clipped to [0, 1].
  water_distance  mixture: 40% Exp(mean 250m) near water, 60%
                  Exp(mean 1600m), clipped to [0, 6000].

Label (latent mechanism, then Bernoulli draw)
  runoff coefficient  C = 0.25 + 0.65 * built_up   (impervious surface sheds)
  effective rain      R = rain_6h_mm * C
  drainage capacity   D = 6 + 26*(1 - exp(-slope/6))      steeper sheds more
                          + 16*rel_elevation              higher sheds more
                          + 10*(1 - exp(-water_dist/800)) farther from
                                                            water sheds more
                          (mm over 6h the cell can absorb/shed)
  antecedent wetness  W ~ N(0, 1), UNOBSERVED: soil already saturated
                      before this rain. No feature sees it; it is the
                      irreducible noise that keeps the task honest.
  logit P(flood) = (R - 0.62*D) / 7 + 0.9*W + 0.6*built_up*flatness
  label ~ Bernoulli(P)

Missingness augmentation (training/validation/test alike, applied after
labelling): each input is masked independently with production-like rates
-- built_up 35% (WorldCover is unavailable in production today), water
15%, slope 10%, elevation 10%, rain 8% -- so the model learns the
missingness indicators instead of only ever seeing complete rows.
"""

import math
import random
from typing import Any

DATASET_NAME = "rain2risk-synthetic-v1"
DEFAULT_SEED = 20261225
DEFAULT_N = 12000

MISSING_RATES = {
    "rain_6h_mm": 0.08,
    "slope_deg": 0.10,
    "rel_elevation": 0.10,
    "built_up": 0.35,
    "water_distance_m": 0.15,
}


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _draw_cell(rng: random.Random) -> dict[str, float]:
    draw = rng.random()
    if draw < 0.45:
        rain = rng.expovariate(1.0 / 4.0)
    elif draw < 0.80:
        rain = rng.gammavariate(2.0, 9.0)
    else:
        rain = rng.gammavariate(2.2, 22.0)
    rain = min(rain, 180.0)

    slope = min(math.exp(rng.gauss(0.9, 0.8)), 35.0)
    rel_elevation = rng.betavariate(1.8, 1.8)
    base_elevation = rng.choice((0.0, 40.0, 250.0, 900.0))
    span = rng.uniform(15.0, 400.0)
    elevation_m = base_elevation + rel_elevation * span

    if rng.random() < 0.70:
        built_up = rng.betavariate(1.6, 3.4)
    else:
        built_up = rng.betavariate(5.0, 2.0)

    if rng.random() < 0.40:
        water_distance = rng.expovariate(1.0 / 250.0)
    else:
        water_distance = rng.expovariate(1.0 / 1600.0)
    water_distance = min(water_distance, 6000.0)

    return {
        "rain_6h_mm": rain,
        "slope_deg": slope,
        "rel_elevation": rel_elevation,
        "elevation_m": elevation_m,
        "built_up": built_up,
        "water_distance_m": water_distance,
    }


def _label_probability(cell: dict[str, float], rng: random.Random) -> float:
    runoff = 0.25 + 0.65 * cell["built_up"]
    effective_rain = cell["rain_6h_mm"] * runoff
    drainage = (
        6.0
        + 26.0 * (1.0 - math.exp(-cell["slope_deg"] / 6.0))
        + 16.0 * cell["rel_elevation"]
        + 10.0 * (1.0 - math.exp(-cell["water_distance_m"] / 800.0))
    )
    wetness = rng.gauss(0.0, 1.0)  # unobserved by design
    flatness = math.exp(-cell["slope_deg"] / 4.0)
    logit = (effective_rain - 0.62 * drainage) / 7.0 + 0.9 * wetness + 0.6 * cell["built_up"] * flatness
    return _sigmoid(logit)


def generate(n: int = DEFAULT_N, seed: int = DEFAULT_SEED,
             apply_missingness: bool = True) -> list[dict[str, Any]]:
    """Generate ``n`` labelled synthetic cells, deterministically.

    Each row: {"raw": {input: value or None}, "label": 0/1,
    "true_probability": float}. ``true_probability`` is kept for analysis
    only; it is never a feature.
    """
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        cell = _draw_cell(rng)
        probability = _label_probability(cell, rng)
        label = 1 if rng.random() < probability else 0
        raw: dict[str, float | None] = dict(cell)
        if apply_missingness:
            for name, rate in MISSING_RATES.items():
                if rng.random() < rate:
                    raw[name] = None
                    if name == "rel_elevation":
                        raw["elevation_m"] = None
        rows.append({"raw": raw, "label": label, "true_probability": probability})
    return rows


def stratified_split(rows: list[dict[str, Any]], seed: int = DEFAULT_SEED,
                     fractions: tuple[float, float, float] = (0.70, 0.15, 0.15),
                     ) -> tuple[list, list, list]:
    """Deterministic stratified train/validation/test split."""
    rng = random.Random(seed + 1)
    by_label: dict[int, list] = {0: [], 1: []}
    for row in rows:
        by_label[row["label"]].append(row)
    splits: tuple[list, list, list] = ([], [], [])
    for label_rows in by_label.values():
        shuffled = list(label_rows)
        rng.shuffle(shuffled)
        n = len(shuffled)
        n_train = int(n * fractions[0])
        n_val = int(n * fractions[1])
        splits[0].extend(shuffled[:n_train])
        splits[1].extend(shuffled[n_train:n_train + n_val])
        splits[2].extend(shuffled[n_train + n_val:])
    for split in splits:
        rng.shuffle(split)
    return splits
