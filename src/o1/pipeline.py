"""Time-windowed model fit and score assembly."""

import numpy as np
import pandas as pd

from .features import StaticFeatures
from .io_utils import read_items
from .models import StaticClassifier, decision_margin, ranking_score
from .config import FINAL_CANDIDATE
from .experiment import Experiment, named_candidate
from .snapshots import SideTables


def fit_static(train):
    if train.empty:
        raise ValueError("No eligible labels for this test batch")
    train = train.sort_index()
    encoder = StaticFeatures().fit(train)
    model = StaticClassifier().fit(encoder.transform(train), train["tier"])
    return encoder, model


def predict_data_dir(data_dir):
    train = read_items(data_dir / "train.csv", labeled=True)
    test = read_items(data_dir / "test.csv")
    if not train.index.intersection(test.index).empty:
        raise ValueError("Training and test IDs overlap")
    parts = []
    side = SideTables(data_dir) if FINAL_CANDIDATE != "m1" else None
    for batch, items in test.sort_index().groupby("batch_index", sort=True):
        prior = train.loc[train["batch_index"] < batch]
        if FINAL_CANDIDATE == "m1":
            encoder, model = fit_static(prior)
            probs = model.probabilities(encoder.transform(items))
            parts.append(pd.DataFrame({
                "score": ranking_score(probs),
                "decision": np.where(decision_margin(probs) >= 0.0, "放行", "驳回"),
            }, index=items.index))
        else:
            candidate = named_candidate(FINAL_CANDIDATE)
            parts.append(Experiment(prior, items, side, [candidate]).predict(candidate)["submission"])
    if not parts:
        return pd.DataFrame(columns=["score", "decision"], index=test.index)
    return pd.concat(parts).reindex(test.index)
