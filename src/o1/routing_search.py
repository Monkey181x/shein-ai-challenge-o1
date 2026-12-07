"""Four-route expected gain blend for the lightweight masked expert."""

import numpy as np
import pandas as pd

from .config import GAIN, TIERS

PURE_WEIGHTS = (0.50, 0.65, 0.75, 0.85)
DISCOUNT = 1 / np.log2(np.arange(2, 102))


def blend_expert(expected, expert, routes, pure_weight):
    shares = np.asarray((pure_weight, 0.30, 0.20, 0.15))[routes]
    return np.clip((1 - shares) * expected + shares * expert, 0, 1)


def cold_ndcg(scores, items, routes):
    selected = (routes < 2) & items["shop_id"].ne("").to_numpy()
    if not selected.any():
        return None
    indices = pd.Categorical(items.loc[selected, "tier"], categories=TIERS).codes
    gains = np.asarray(GAIN)[indices]
    discounts = DISCOUNT[:len(gains)]
    best = np.sort(gains)[::-1][:100] @ discounts
    chance = gains.mean() * discounts.sum()
    if best <= 0 or chance / best >= 1 - 1e-9:
        return 0.0
    order = np.argsort(-np.round(scores[selected], 8), kind="stable")[:100]
    return float((gains[order] @ discounts - chance) / (best - chance))


def tune_pure_weight(folds):
    metrics = []
    for share in PURE_WEIGHTS:
        scores = [cold_ndcg(blend_expert(expected, expert, routes, share), items, routes)
                  for expected, expert, routes, items in folds]
        usable = [value for value in scores if value is not None]
        metrics.append(float(np.mean(usable)) if usable else 0.0)
    return PURE_WEIGHTS[np.argmax(metrics)], list(zip(PURE_WEIGHTS, metrics))
