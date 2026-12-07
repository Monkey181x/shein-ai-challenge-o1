"""Balanced LambdaRank, category alignment, and temporally trained expert routing."""

import numpy as np
import pandas as pd
from lightgbm import LGBMRanker

from .config import TIERS
from .ensemble import LGB

DEFAULT_WEIGHTS = np.array(((0.50, 0.30, 0.20), (0.30, 0.45, 0.25),
                            (0.20, 0.53, 0.27), (0.15, 0.60, 0.25)))


def bucket_keys(items):
    return items["shop_main_cate"].replace("", "ALL")


def fit_ranker(x, items, compact=False):
    group_keys = pd.DataFrame({"batch": items["batch_index"], "main": bucket_keys(items)})
    ordered = group_keys.sort_values(["batch", "main"], kind="stable")
    sizes = ordered.groupby(["batch", "main"], sort=True).size().to_numpy()
    weights = np.repeat(np.clip(1 / np.sqrt(sizes / 100), 0.5, 2), sizes)
    targets = 4 - pd.Categorical(items.loc[ordered.index, "tier"], categories=TIERS).codes
    regularization = {"max_bin": 63} if compact else {}
    ranker = LGBMRanker(objective="lambdarank", label_gain=[0, 1, 3, 7, 15],
                       lambdarank_truncation_level=103, n_estimators=90 if compact else 120,
                       **LGB, **regularization)
    ranker.fit(x.loc[ordered.index], targets, group=sizes, sample_weight=weights, eval_at=(100,))
    return ranker


def align(raw, expected, items, by_category):
    aligned = expected.mean() + expected.std() * (raw - raw.mean()) / (raw.std() + 1e-6)
    if by_category:
        by_main = bucket_keys(items).reset_index(drop=True)
        for _, positions in by_main.groupby(by_main, sort=True).groups.items():
            idx = positions.to_numpy()
            if len(idx) >= 5:
                r, s = raw[idx], expected[idx]
                aligned[idx] = s.mean() + s.std() * (r - r.mean()) / (r.std() + 1e-6)
    return aligned


def merge_ranking(heads, routes, weights):
    return np.clip((heads * weights[routes]).sum(axis=1), 0, 1)


def temporal_rank_score(scores, items, warm, cold_only=False):
    def normalized(scores, gains):
        n = len(gains)
        discount = 1 / np.log2(np.arange(2, min(n, 100) + 2))
        best = np.sort(gains)[::-1][:100] @ discount
        chance = gains.mean() * discount.sum()
        if best <= chance + 1e-9:
            return np.nan
        return ((gains[np.argsort(-scores, kind="stable")][:100] @ discount) - chance) / (best - chance)

    group = bucket_keys(items).reset_index(drop=True)
    count = group.groupby(group, sort=True).transform("size")
    group = group.where(count >= 20, "其他")
    gains = np.asarray([15, 7, 3, 1, 0])[pd.Categorical(items["tier"], categories=TIERS).codes]
    values = [normalized(scores[idx.to_numpy()], gains[idx.to_numpy()])
              for _, idx in group.groupby(group, sort=True).groups.items()]
    expected = np.nanmean(values) if np.isfinite(values).any() else 0.0
    cold = normalized(scores[~warm], gains[~warm]) if (~warm).any() else np.nan
    if cold_only and np.isfinite(cold):
        return cold
    return 0.8 * expected + 0.2 * cold if np.isfinite(cold) else expected


def fit_weights(folds, enable_expert, focus_cold=False):
    weights = DEFAULT_WEIGHTS.copy()
    if not enable_expert:
        weights[:, 0] = 0
        weights /= weights.sum(axis=1, keepdims=True)
    if not folds:
        return weights
    for route in range(4):
        best = -np.inf
        original = weights[route].copy()
        choices = ((0, 0), (0, -0.08), (0, 0.08), (-0.05, 0), (0.05, 0))
        for cold_change, rank_change in choices if enable_expert else choices[:3]:
            candidate = original + np.array([cold_change, -cold_change - rank_change, rank_change])
            if (candidate < 0).any() or (route >= 2 and enable_expert and not 0.15 <= candidate[0] <= 0.20):
                continue
            weight = weights.copy()
            weight[route] = candidate
            metric = np.mean([temporal_rank_score(merge_ranking(heads, routes, weight), items, routes >= 2,
                                                  cold_only=focus_cold and route < 2)
                              for heads, routes, items in folds])
            if metric > best + 1e-12:
                best = metric
                weights[route] = candidate
    return weights
