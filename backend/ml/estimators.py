"""Two hand-written estimators, pure standard library.

The project deliberately ships no numpy/scikit-learn (requirements.lock
pins only ``lerc``), so both candidate models are implemented here where a
reviewer can read every step:

- ``LogisticRegression``: standardized features, L2 penalty, mini-batch
  SGD with a decaying step size. Transparent linear baseline.
- ``HistogramGradientBoosting``: gradient boosting on log-loss with
  depth-limited regression trees. Features are binned into quantile
  histograms once (the LightGBM/XGBoost trick) so split search is
  O(bins) per feature instead of O(n log n) per node; leaf values use the
  Newton step sum(g) / (sum(h) + lambda). This is the model that can
  express the drainage-threshold/interaction structure the heuristic's
  weighted mean cannot.

Both serialize to plain JSON-able dicts for the artefact.
"""

import math
import random


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


class LogisticRegression:
    def __init__(self, epochs: int = 60, batch_size: int = 256,
                 learning_rate: float = 0.5, l2: float = 1e-3, seed: int = 7):
        self.epochs = epochs
        self.batch_size = batch_size
        self.learning_rate = learning_rate
        self.l2 = l2
        self.seed = seed
        self.means: list[float] = []
        self.scales: list[float] = []
        self.weights: list[float] = []
        self.bias = 0.0

    def fit(self, X: list[list[float]], y: list[int]) -> "LogisticRegression":
        n, d = len(X), len(X[0])
        self.means = [sum(row[j] for row in X) / n for j in range(d)]
        self.scales = []
        for j in range(d):
            variance = sum((row[j] - self.means[j]) ** 2 for row in X) / n
            self.scales.append(math.sqrt(variance) or 1.0)
        Z = [[(row[j] - self.means[j]) / self.scales[j] for j in range(d)] for row in X]
        self.weights = [0.0] * d
        prevalence = sum(y) / n
        self.bias = math.log(prevalence / (1.0 - prevalence))
        rng = random.Random(self.seed)
        order = list(range(n))
        step = 0
        for _ in range(self.epochs):
            rng.shuffle(order)
            for start in range(0, n, self.batch_size):
                batch = order[start:start + self.batch_size]
                grad_w = [0.0] * d
                grad_b = 0.0
                for i in batch:
                    z = Z[i]
                    logit = self.bias + sum(w * v for w, v in zip(self.weights, z))
                    error = sigmoid(logit) - y[i]
                    for j in range(d):
                        grad_w[j] += error * z[j]
                    grad_b += error
                step += 1
                rate = self.learning_rate / (1.0 + 0.02 * step)
                scale = rate / len(batch)
                for j in range(d):
                    self.weights[j] -= scale * grad_w[j] + rate * self.l2 * self.weights[j]
                self.bias -= scale * grad_b
        return self

    def predict_proba_one(self, x: list[float]) -> float:
        logit = self.bias + sum(
            w * (v - m) / s for w, v, m, s in zip(self.weights, x, self.means, self.scales)
        )
        return sigmoid(logit)

    def to_dict(self) -> dict:
        return {"type": "logistic_regression", "means": self.means,
                "scales": self.scales, "weights": self.weights, "bias": self.bias}

    @classmethod
    def from_dict(cls, data: dict) -> "LogisticRegression":
        model = cls()
        model.means, model.scales = data["means"], data["scales"]
        model.weights, model.bias = data["weights"], data["bias"]
        return model


class _TreeNode:
    __slots__ = ("feature", "bin_threshold", "threshold", "left", "right", "value")

    def __init__(self):
        self.feature = -1
        self.bin_threshold = -1
        self.threshold = 0.0
        self.left = None
        self.right = None
        self.value = 0.0

    def to_dict(self) -> dict:
        if self.feature < 0:
            return {"value": self.value}
        return {"feature": self.feature, "threshold": self.threshold,
                "left": self.left.to_dict(), "right": self.right.to_dict()}


def _tree_predict(node: dict, x: list[float]) -> float:
    while "value" not in node:
        node = node["left"] if x[node["feature"]] <= node["threshold"] else node["right"]
    return node["value"]


class HistogramGradientBoosting:
    """Gradient boosting for binary log-loss over quantile-binned features."""

    def __init__(self, n_trees: int = 300, learning_rate: float = 0.06,
                 max_depth: int = 3, min_leaf: int = 40, l2_leaf: float = 1.0,
                 max_bins: int = 64):
        self.n_trees = n_trees
        self.learning_rate = learning_rate
        self.max_depth = max_depth
        self.min_leaf = min_leaf
        self.l2_leaf = l2_leaf
        self.max_bins = max_bins
        self.bin_edges: list[list[float]] = []
        self.trees: list[dict] = []
        self.init_logit = 0.0
        self.feature_gain: list[float] = []

    def _bin_data(self, X: list[list[float]]) -> list[list[int]]:
        n, d = len(X), len(X[0])
        self.bin_edges = []
        columns = []
        for j in range(d):
            values = sorted(row[j] for row in X)
            edges = []
            for b in range(1, self.max_bins):
                edge = values[min(n - 1, b * n // self.max_bins)]
                if not edges or edge > edges[-1]:
                    edges.append(edge)
            self.bin_edges.append(edges)
            columns.append(edges)
        binned = []
        for row in X:
            out = []
            for j in range(d):
                edges = columns[j]
                lo, hi = 0, len(edges)
                while lo < hi:
                    mid = (lo + hi) // 2
                    if row[j] <= edges[mid]:
                        hi = mid
                    else:
                        lo = mid + 1
                out.append(lo)
            binned.append(out)
        return binned

    def _best_split(self, binned, indices, grad, hess, d):
        """Best (gain, feature, bin_threshold) by histogram scan, or None."""
        total_g = sum(grad[i] for i in indices)
        total_h = sum(hess[i] for i in indices)
        parent = total_g * total_g / (total_h + self.l2_leaf)
        best = None
        for j in range(d):
            n_bins = len(self.bin_edges[j]) + 1
            if n_bins < 2:
                continue
            hist_g = [0.0] * n_bins
            hist_h = [0.0] * n_bins
            hist_n = [0] * n_bins
            for i in indices:
                b = binned[i][j]
                hist_g[b] += grad[i]
                hist_h[b] += hess[i]
                hist_n[b] += 1
            left_g = left_h = 0.0
            left_n = 0
            for b in range(n_bins - 1):
                left_g += hist_g[b]
                left_h += hist_h[b]
                left_n += hist_n[b]
                right_n = len(indices) - left_n
                if left_n < self.min_leaf or right_n < self.min_leaf:
                    continue
                right_g, right_h = total_g - left_g, total_h - left_h
                gain = (left_g * left_g / (left_h + self.l2_leaf)
                        + right_g * right_g / (right_h + self.l2_leaf) - parent)
                if best is None or gain > best[0]:
                    best = (gain, j, b)
        return best

    def _build(self, binned, indices, grad, hess, depth, d) -> _TreeNode:
        node = _TreeNode()
        total_g = sum(grad[i] for i in indices)
        total_h = sum(hess[i] for i in indices)
        node.value = -total_g / (total_h + self.l2_leaf)
        if depth >= self.max_depth or len(indices) < 2 * self.min_leaf:
            return node
        split = self._best_split(binned, indices, grad, hess, d)
        if split is None or split[0] <= 1e-9:
            return node
        gain, feature, bin_threshold = split
        self.feature_gain[feature] += gain
        left_idx = [i for i in indices if binned[i][feature] <= bin_threshold]
        right_idx = [i for i in indices if binned[i][feature] > bin_threshold]
        if not left_idx or not right_idx:
            return node
        node.feature = feature
        node.bin_threshold = bin_threshold
        node.threshold = self.bin_edges[feature][bin_threshold]
        node.left = self._build(binned, left_idx, grad, hess, depth + 1, d)
        node.right = self._build(binned, right_idx, grad, hess, depth + 1, d)
        return node

    def fit(self, X: list[list[float]], y: list[int]) -> "HistogramGradientBoosting":
        n, d = len(X), len(X[0])
        binned = self._bin_data(X)
        prevalence = min(max(sum(y) / n, 1e-6), 1.0 - 1e-6)
        self.init_logit = math.log(prevalence / (1.0 - prevalence))
        self.feature_gain = [0.0] * d
        logits = [self.init_logit] * n
        self.trees = []
        all_indices = list(range(n))
        for _ in range(self.n_trees):
            grad = [sigmoid(logits[i]) - y[i] for i in range(n)]
            hess = [max(sigmoid(logits[i]) * (1.0 - sigmoid(logits[i])), 1e-6) for i in range(n)]
            tree = self._build(binned, all_indices, grad, hess, 0, d)
            tree_dict = tree.to_dict()
            self.trees.append(tree_dict)
            for i in range(n):
                logits[i] += self.learning_rate * _tree_predict(tree_dict, X[i])
        return self

    def predict_proba_one(self, x: list[float]) -> float:
        logit = self.init_logit + self.learning_rate * sum(
            _tree_predict(tree, x) for tree in self.trees
        )
        return sigmoid(logit)

    def to_dict(self) -> dict:
        return {"type": "histogram_gradient_boosting",
                "init_logit": self.init_logit,
                "learning_rate": self.learning_rate,
                "trees": self.trees,
                "feature_gain": self.feature_gain}

    @classmethod
    def from_dict(cls, data: dict) -> "HistogramGradientBoosting":
        model = cls(learning_rate=data["learning_rate"])
        model.init_logit = data["init_logit"]
        model.trees = data["trees"]
        model.feature_gain = data.get("feature_gain", [])
        return model


def estimator_from_dict(data: dict):
    if data["type"] == "logistic_regression":
        return LogisticRegression.from_dict(data)
    if data["type"] == "histogram_gradient_boosting":
        return HistogramGradientBoosting.from_dict(data)
    raise ValueError(f"unknown estimator type: {data['type']!r}")
