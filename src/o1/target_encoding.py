"""Empirical Bayes moments fitted only on strictly earlier labeled batches."""

import numpy as np
import pandas as pd

from .config import TIERS

SPEC = (
    ("main_mode", ("shop_main_cate", "fulfillment_mode"), 20, None),
    ("cate", ("cate_code",), 15, "main_mode"),
    ("region_mode", ("supplier_region", "fulfillment_mode"), 20, None),
    ("supplier", ("supplier_id",), 10, "region_mode"),
    ("shop", ("shop_id",), 8, "main_mode"),
)
MOMENTS = ("p_sa", "p_cd", "gain", "utility")
SHOP_ENCODINGS = tuple(f"te_shop_{name}" for name in (*MOMENTS, "count_share"))
MATRIX = np.array([[1, 0, 15, 12], [1, 0, 7, 8], [0, 0, 3, 0], [0, 1, 1, -3], [0, 1, 0, -4]])
NAMES = [f"te_{prefix}_{name}" for prefix, _, _, _ in SPEC for name in (*MOMENTS, "count_share")]


def encode(prior, target):
    out = pd.DataFrame(np.nan, index=target.index, columns=[*NAMES, "is_cold_shop_train"])
    if prior.empty:
        return out
    labels = pd.Categorical(prior["tier"], categories=TIERS).codes
    values = pd.DataFrame(MATRIX[labels], index=prior.index, columns=MOMENTS)
    global_mean = values.to_numpy().mean(axis=0)
    values["count"] = 1
    references = {}
    for prefix, fields, strength, parent in SPEC:
        group = values.groupby([prior[field] for field in fields], sort=True).sum()
        index = (pd.MultiIndex.from_frame(target[list(fields)]) if len(fields) > 1
                 else target[fields[0]])
        seen = group.reindex(index).fillna(0).to_numpy()
        count = seen[:, 4]
        weight = references[parent] if parent else global_mean
        smoothed = (seen[:, :4] + strength * weight) / (count[:, None] + strength)
        references[prefix] = smoothed
        for num, name in enumerate(MOMENTS):
            out[f"te_{prefix}_{name}"] = smoothed[:, num]
        out[f"te_{prefix}_count_share"] = count / len(prior)
    warm = set(prior["shop_id"])
    out["is_cold_shop_train"] = (~target["shop_id"].isin(warm)).astype(float)
    return out


def target_features(train, items):
    return pd.concat([
        encode(train.loc[train["batch_index"] < batch], rows)
        for batch, rows in items.groupby("batch_index", sort=True)
    ])
