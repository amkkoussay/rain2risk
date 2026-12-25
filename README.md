<p align="center">
  <img src="docs/logo-lockup.png" width="210" alt="Rain2Risk logo — a droplet of topographic contours over a risk grid">
</p>

<h1 align="center">Rain2Risk</h1>

<p align="center"><em>See the rain. Understand the risk.</em></p>

<p align="center">
  <a href="https://rain2risk.vercel.app/"><img src="https://img.shields.io/badge/demo-live-0e7c6e?style=flat-square" alt="Live demo"></a>
  <img src="https://img.shields.io/badge/screening-not_a_warning-c97a1f?style=flat-square" alt="Screening, not a warning">
  <img src="https://img.shields.io/badge/license-MIT-191d1b?style=flat-square" alt="MIT license">
</p>

<p align="center">
  <strong><a href="https://rain2risk.vercel.app/">▶&nbsp;Try the live demo</a></strong>
</p>

---

**Rain2Risk** is a field instrument for rainfall-risk screening. Select any point on Earth and it reads three live data layers into one transparent 0–100 score — a *screening*, not a warning. The fourth layer, land cover (ESA WorldCover), is currently unavailable in production and is shown as **unavailable** instead of guessed. Never a forecast, never an emergency alert. Alongside the heuristic score, a trained model (`backend/ml/`) produces a second, explicitly labelled screening signal — trained on named synthetic data only, because this repo holds no labelled real flood dataset; see the [model card](docs/model-card.md) for exactly what that does and does not mean.

![Rain2Risk brand sheet](docs/brand-sheet.png)

![Rain2Risk demo](docs/demo.gif)

*Recorded on the live site: pick a point on the map, run the screening, and read the score with its data-quality limits printed next to it.*

## The layers

Every score is built from the live sources that respond — no invented values, ever.

| Layer | Source | What it tells us |
|---|---|---|
| **Rainfall** | OpenWeather · next 6 hours | Regional reference input |
| **Terrain** | Open-Meteo elevation | Height and slope of the land |
| **Land cover** | ESA WorldCover — currently unavailable in production | What the surface is made of (shown as unavailable, never guessed) |
| **Local context** | OpenStreetMap | Buildings, water, urban surface nearby |

## The honesty rule

This is the core of the product, and of the brand:

- **Unavailable means unavailable.** A missing layer is shown as a gray dash — never as zero, never as green "safe".
- **A screening, not a warning.** For understanding and planning — not an official flood warning or emergency forecast.
- **Every score shows its reasoning.** Main contributors and data quality ship with each result.

## How it works

1. Click a place on the map (or use your location).
2. The app fetches the available layers for that point.
3. Terrain, cover and context are scored per map cell; rainfall acts as a regional reference.
4. You get a colored risk grid, a 0–100 score for your cell, and the full reasoning behind it.

### Risk scale

| Level | Color | Meaning |
|---|---|---|
| `LOW` | `#2E9E6B` | Low relative risk |
| `MODERATE` | `#C9A227` | Moderate relative risk |
| `HIGH` | `#D97B2B` | High relative risk |
| `VERY HIGH` | `#C23B2E` | Very high relative risk |
| `UNAVAILABLE` | `#8A938C` | Data missing — not a score |

## Methodology

The score is a **heuristic screening index, not a calibrated flood model**. It has never been fitted to recorded flood events, and it must not be read as a probability: a score of 80 does not mean an 80% chance of flooding. It compares places *relative to each other* so a planner can decide where to look closer.

- Five factors, each normalized to 0–100, combined as a weighted mean (`backend/risk/thresholds.py`): **rainfall 40%, slope 20%, elevation 15%, built-up share 15%, distance to water 10%**.
- Rainfall (mm) maps to its factor score by piecewise-linear interpolation: 0→0, 10→15, 25→35, 50→65, 75→85, 100→100.
- Levels: below 25 `LOW`, below 50 `MODERATE`, below 75 `HIGH`, 75 and above `VERY HIGH`.
- A missing layer is **excluded** and the weights renormalize over the available factors — missing data never counts as zero risk (see the honesty rule above).

### The trained model, next to the heuristic

A second producer runs beside the heuristic and is labelled as such in every response (`produced_by: "ml_model"` vs `"heuristic"`):

- Two hand-written, pure-stdlib estimators (`backend/ml/estimators.py` — the project ships no numpy/scikit-learn): logistic regression on engineered features (log-rain, flatness, water proximity, rain×built-up interactions, missingness indicators) and histogram gradient boosting. The shipped model is whichever wins on validation log-loss; currently logistic regression.
- Training data is **synthetic and named as such** (`rain2risk-synthetic-v1`, `backend/ml/dataset.py`): 12,000 cells labelled by a documented runoff/drainage mechanism with unobserved antecedent-wetness noise. The 8 recorded events in `data/historical/` are all floods with no negative examples and are **not** used for training — there is no labelled real dataset here, and pretending otherwise would be fabrication.
- On the held-out synthetic test split (n=1,802), the model scores ROC AUC 0.7907 / log-loss 0.4809 against the heuristic baseline's 0.7708 / 0.5659. That measures fit to the documented generative process, **not field flood accuracy** — the full table, calibration, feature importance and limits are in [`docs/model-card.md`](docs/model-card.md), and `scripts/evaluate_model.py` reproduces the numbers or fails.
- The artefact (`backend/ml/artefact.json`) carries a SHA-256 checksum verified at load; a missing or tampered artefact makes the model path report `unavailable` rather than dressing a heuristic number in an ML label. Missing inputs are reported per prediction (`inputs_missing`), never hidden.

## Privacy & limits

- The API does not store the coordinates you analyze; each score is computed per request and returned.
- The public API has no built-in rate limiting yet. It is a small public demo — please use it gently.

## What was broken and how I fixed it

An honest changelog of the repair pass (October 2026). Each fix has a regression test.

### Bug 1: Every place showed 100/100 risk
**What broke:** The risk score was multiplied by 100 twice, so almost every place showed maximum risk — even with no rain.
**How I fixed it:** The weighted score is now divided by the total weight exactly once. A test asserts zero rain never yields a very-high score.

### Bug 2: Missing data looked like zero risk
**What broke:** Unavailable data rendered as 0 — as if the place were safe. Wrong and dangerous.
**How I fixed it:** Missing layers now render as `UNAVAILABLE`. The score is computed from available factors only, and the UI says so.

### Bug 3: Bad coordinates were accepted
**What broke:** Non-finite values like `NaN` could pass location validation.
**How I fixed it:** Coordinates must now be real, finite numbers — rejected otherwise.

### Bug 4: Wrong distance numbers
**What broke:** Distances used a flat-map formula. The Earth is round.
**How I fixed it:** Distances now use the haversine formula (correct on a sphere).

### Bug 5: Two users could break the cache
**What broke:** Concurrent requests could write to the same temporary cache file.
**How I fixed it:** Each write uses a unique temporary file name.

## Try it yourself

```bash
pip install -r requirements.lock
python backend/main.py
```

Or with Docker:

```bash
docker build -t rain2risk .
docker run -p 8000:8000 -e OPENWEATHER_API_KEY=your-key-here rain2risk
```

Run settings live in files, not code edits: heuristic weights, rainfall
breakpoints, provider timeouts and cache lifetimes are in
[`params.json`](params.json) (validated on load — weights must sum to 1).
Dependencies are pinned in `requirements.lock`. Tests run offline in CI on
every push (`.github/workflows/ci.yml`):

```bash
python -m unittest discover -s tests -v
```

Rainfall needs a free OpenWeather key:

```bash
OPENWEATHER_API_KEY=your-key-here
```

Then open http://127.0.0.1:8000/ in your browser.

## API

- `POST /api/analyze` — send `{"lat": 36.8, "lon": 10.18}`, get the heuristic risk score (`risk`, labelled `produced_by: "heuristic"`), the trained model's labelled signal (`model_risk`, `produced_by: "ml_model"`), the map grid and data quality.
- `GET /api/health` — check that the app is running.

## Project structure

```
rain2risk/
├── frontend/          # The field-journal UI (map, panels, brand assets)
│   └── assets/        # logo-mark.png, logo-lockup.png, favicon.png
├── backend/           # Analysis pipeline: analyze.py → RiskResult
│   └── ml/            # Trained model: dataset, estimators, artefact, inference
├── api/               # Vercel serverless entrypoint (+ static file serving)
├── scripts/           # train_model.py, evaluate_model.py, smoke tests
├── docs/              # model-card.md, brand.md, scan & operations notes
└── tests/             # Regression tests for every fixed bug + the model path
```

## Brand

Rain2Risk has its own visual identity — paper & ink, Fraunces + Plex Mono, the droplet-contour-grid mark. See [`docs/brand.md`](docs/brand.md) for the full guidelines.

## License

MIT — see [LICENSE](LICENSE).
