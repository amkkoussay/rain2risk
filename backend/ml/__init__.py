"""Trained-model path for Rain2Risk, alongside (never replacing) the heuristic.

Everything here is hand-written pure standard-library Python: the project
ships no numpy/scikit-learn (see requirements.lock), so the estimators,
feature engineering, metrics and training loop are implemented in this
package where a reviewer can read them end to end.

Honesty contract, same as the rest of the app:
- The model is trained on a *named synthetic* dataset (see dataset.py and
  docs/model-card.md). There is no labelled real flood dataset in this repo:
  data/historical/ holds 8 recorded events, all positive and all marked
  validation_eligible=0, which cannot train or validate a classifier.
- Its output is therefore a screening signal in synthetic-label space,
  never a field flood probability, and the API labels which producer
  (heuristic or model) made each number.
"""
